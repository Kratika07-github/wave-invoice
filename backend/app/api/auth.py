from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.file_storage import IMAGE_TYPES
from app.core.security import create_access_token, hash_password, verify_password
from app.db.session import get_db
from app.models.user import User
from app.schemas.user import Token, UserCreate, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])
MAX_PHOTO_BYTES = 2 * 1024 * 1024  # the app shrinks photos to 256 px before sending (~20 KB)


@router.post("/signup", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def signup(payload: UserCreate, db: Session = Depends(get_db)) -> User:
    existing = db.query(User).filter(User.email == payload.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    user = User(
        email=payload.email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=Token)
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)) -> Token:
    user = db.query(User).filter(User.email == form_data.username).first()
    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    access_token = create_access_token(subject=str(user.id))
    _signed_in(db, user)
    return Token(access_token=access_token)


def _signed_in(db: Session, user: User) -> None:
    """All Activity: "You signed in", in each of this person's businesses."""
    try:
        from app.core import activity
        from app.models.business import BusinessMember

        activity.set_actor(db, "you", user.id)
        for (bid,) in db.query(BusinessMember.business_id).filter(BusinessMember.user_id == user.id):
            activity.record(db, bid, "account", "account", "signed in")
        db.commit()
    except Exception:  # noqa: BLE001 - signing in must never fail because of the log
        db.rollback()


@router.get("/me", response_model=UserOut)
def read_current_user(current_user: User = Depends(get_current_user)) -> User:
    return current_user


@router.post("/me/photo", response_model=UserOut)
async def upload_photo(file: UploadFile = File(...), db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)) -> User:
    """Your profile photo (shown on the account button). Replaces the old one."""
    if file.content_type not in IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="Upload a JPG, PNG, GIF or WebP image")
    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="The image is empty")
    if len(contents) > MAX_PHOTO_BYTES:
        raise HTTPException(status_code=400, detail="Photo must be 2 MB or smaller")
    current_user.photo = contents
    current_user.photo_type = file.content_type
    current_user.photo_updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(current_user)
    return current_user


@router.delete("/me/photo", response_model=UserOut)
def delete_photo(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> User:
    current_user.photo = None
    current_user.photo_type = None
    current_user.photo_updated_at = None
    db.commit()
    db.refresh(current_user)
    return current_user


@router.get("/me/photo")
def get_photo(current_user: User = Depends(get_current_user)) -> Response:
    """Your own photo only (needs your sign-in), so nobody else can load it."""
    if not current_user.has_photo or not current_user.photo:
        raise HTTPException(status_code=404, detail="No photo")
    return Response(current_user.photo, media_type=current_user.photo_type or "image/jpeg",
                    headers={"Cache-Control": "private, max-age=86400"})
