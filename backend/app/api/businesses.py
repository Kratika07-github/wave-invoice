import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from app.db.sa import func
from app.db.sa.orm import Session

from app.api.deps import get_current_business, get_current_user, role_of
from app.core.file_storage import IMAGE_TYPES, delete_file, save_file
from app.db.session import get_db
from app.models.business import Business, BusinessMember, BusinessRole
from app.models.team import platform_event
from app.models.user import User
from app.schemas.business import BusinessCreate, BusinessOut, BusinessUpdate

router = APIRouter(prefix="/api/businesses", tags=["businesses"])

MAX_LOGO_BYTES = 5 * 1024 * 1024


@router.post("", response_model=BusinessOut, status_code=201)
def create_business(
    payload: BusinessCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BusinessOut:
    # Several businesses on one login: two with the same name would be easy to mix up.
    name = payload.name.strip()
    same = (
        db.query(Business.id)
        .join(BusinessMember, BusinessMember.business_id == Business.id)
        .filter(BusinessMember.user_id == current_user.id, func.lower(Business.name) == name.lower())
        .first()
    )
    if same:
        raise HTTPException(status_code=409, detail=f"You already have a business called {name}.")
    data = _clean({**payload.model_dump(), "name": name})
    business = Business(**data)
    db.add(business)
    db.flush()  # get business.id before commit

    membership = BusinessMember(user_id=current_user.id, business_id=business.id, role=BusinessRole.OWNER)
    db.add(membership)
    platform_event(db, "business", f"New business: {name} ({current_user.email})",
                   user_id=current_user.id, business_id=business.id)
    db.commit()
    db.refresh(business)
    return _out(business, BusinessRole.OWNER)


def _clean(data: dict) -> dict:
    """Empty boxes are saved as nothing; GSTIN in capitals without spaces."""
    for k in ("address", "email", "phone", "gstin", "country"):
        if k in data and isinstance(data[k], str):
            data[k] = data[k].strip() or None
    if data.get("gstin"):
        data["gstin"] = data["gstin"].replace(" ", "").upper()
    return data


def _out(business: Business, role) -> BusinessOut:
    out = BusinessOut.model_validate(business)
    out.my_role = getattr(role, "value", role)
    return out


@router.get("", response_model=list[BusinessOut])
def list_my_businesses(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> list[BusinessOut]:
    rows = (
        db.query(Business)
        .join(BusinessMember, BusinessMember.business_id == Business.id)
        .filter(BusinessMember.user_id == current_user.id)
        .order_by(Business.created_at, Business.id)  # the first one made stays first
        .all()
    )
    roles = {m.business_id: role_of(m) for m in db.query(BusinessMember).filter(BusinessMember.user_id == current_user.id)}
    return [_out(b, roles.get(b.id)) for b in rows]


@router.patch("/{business_id}", response_model=BusinessOut)
def update_business(
    payload: BusinessUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> BusinessOut:
    for field, value in _clean(payload.model_dump(exclude_unset=True)).items():
        if field in ("name", "currency") and value is None:
            continue
        setattr(business, field, value)
    db.commit()
    db.refresh(business)
    return _out(business, db.info.get("member_role"))


@router.post("/{business_id}/logo", response_model=BusinessOut)
async def upload_logo(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> BusinessOut:
    if file.content_type not in IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="Upload a JPG, PNG, GIF or WebP image")
    contents = await file.read()
    if len(contents) > MAX_LOGO_BYTES:
        raise HTTPException(status_code=400, detail="Logo must be 5 MB or smaller")
    old = business.logo_url
    business.logo_url = save_file("logos", business.id, file.filename, contents)
    db.commit()
    delete_file(old)
    db.refresh(business)
    return _out(business, db.info.get("member_role"))


@router.delete("/{business_id}/logo", response_model=BusinessOut)
def delete_logo(
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> BusinessOut:
    delete_file(business.logo_url)
    business.logo_url = None
    db.commit()
    db.refresh(business)
    return _out(business, db.info.get("member_role"))


@router.get("/{business_id}/logo")
def get_logo(business_id: uuid.UUID, db: Session = Depends(get_db)) -> FileResponse:
    """Public on purpose: <img> tags can't send a login token, and a logo
    isn't secret (it's printed on every invoice). The business id is an
    unguessable UUID."""
    business = db.query(Business).filter(Business.id == business_id).first()
    if business is None or not business.logo_url:
        raise HTTPException(status_code=404, detail="No logo")
    if not Path(business.logo_url).is_file():
        # Gone with a server restart (no permanent disk): forget it, so the
        # app offers to upload the logo again instead of a broken image.
        business.logo_url = None
        db.commit()
        raise HTTPException(status_code=404, detail="No logo")
    return FileResponse(business.logo_url, headers={"Cache-Control": "no-cache"})
