import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.security import OAuth2PasswordRequestForm
from app.db.sa import func
from app.db.sa.orm import Session

from app.api.deps import get_current_user
from app.core.file_storage import IMAGE_TYPES
from app.core.security import create_access_token, hash_password, verify_password
from app.db.session import get_db
from app.api.team import accept_invites_for
from app.models.team import platform_event
from app.models.user import User
from app.schemas.user import Token, UserCreate, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])
MAX_PHOTO_BYTES = 2 * 1024 * 1024  # the app shrinks photos to 256 px before sending (~20 KB)


# Wrong passwords: after 5 in 15 minutes, that email can't sign in for 15 minutes.
# Kept in memory (one server), so a restart clears it.
MAX_TRIES = 5
LOCK_SECONDS = 15 * 60
_fails: dict[str, list[float]] = {}


def _recent_fails(email: str) -> list[float]:
    now = time.monotonic()
    fails = [t for t in _fails.get(email, []) if now - t < LOCK_SECONDS]
    if fails:
        _fails[email] = fails
    else:
        _fails.pop(email, None)
    return fails


def _find_user(db: Session, email: str) -> User | None:
    email = (email or "").strip()
    user = db.query(User).filter(User.email == email).first()
    if user is None and email:
        user = db.query(User).filter(func.lower(User.email) == email.lower()).first()
    return user


@router.post("/signup", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def signup(payload: UserCreate, db: Session = Depends(get_db)) -> User:
    if _find_user(db, payload.email):
        raise HTTPException(status_code=400, detail="Email already registered")

    user = User(
        email=payload.email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
    )
    db.add(user)
    db.flush()
    joined = accept_invites_for(db, user)  # invited to a team: joins it now
    platform_event(db, "signup", f"New sign-up: {user.email}" + (f" (joined {joined})" if joined else ""),
                   user_id=user.id)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=Token)
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)) -> Token:
    key = (form_data.username or "").strip().lower()
    if len(_recent_fails(key)) >= MAX_TRIES:
        raise HTTPException(status_code=429, detail="Too many wrong passwords. Try again in 15 minutes.")
    user = _find_user(db, form_data.username)
    if not user or not verify_password(form_data.password, user.hashed_password):
        _wrong_password(db, key, user)
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    if user.is_active is False:
        raise HTTPException(status_code=403, detail="This account has been paused. Contact support to restore it.")

    _fails.pop(key, None)
    access_token = create_access_token(subject=str(user.id))
    user.last_login_at = datetime.now(timezone.utc)
    try:
        accept_invites_for(db, user)  # invited while they already had an account
        db.commit()
    except Exception:  # noqa: BLE001 - signing in must never fail because of this
        db.rollback()
    _signed_in(db, user)
    return Token(access_token=access_token)


def _wrong_password(db: Session, key: str, user: User | None) -> None:
    _fails.setdefault(key, []).append(time.monotonic())
    if user is None:
        return
    try:
        from app.core import activity
        from app.models.business import BusinessMember

        activity.set_actor(db, "you", user.id)
        for (bid,) in db.query(BusinessMember.business_id).filter(BusinessMember.user_id == user.id):
            activity.record(db, bid, "account", "account", "tried to sign in with a wrong password")
        if len(_fails[key]) == MAX_TRIES:
            platform_event(db, "signin_blocked", f"{MAX_TRIES} wrong passwords for {user.email}, sign-in paused 15 min",
                           user_id=user.id)
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()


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
