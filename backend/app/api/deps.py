import uuid

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from app.db.sa.orm import Session

from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.business import Business, BusinessMember, BusinessRole
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

# Viewers can't change anything; these POSTs only read or mark things as seen.
VIEWER_POSTS = ("/activity/opened", "/read", "/read-all", "/assistant/ask")
MANAGERS = (BusinessRole.OWNER, BusinessRole.ADMIN)


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    user_id = decode_access_token(token)
    if user_id is None:
        raise credentials_exception

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise credentials_exception
    if user.is_active is False:
        # paused by the platform admin: signed out everywhere
        raise credentials_exception
    # All Activity: what this request changes was done by this person.
    from app.core.activity import set_actor

    set_actor(db, "you", user.id)
    return user


def role_of(member: BusinessMember | None) -> BusinessRole | None:
    if member is None:
        return None
    r = member.role
    try:
        r = BusinessRole(r.value if isinstance(r, BusinessRole) else r)
    except ValueError:
        return BusinessRole.VIEWER
    return BusinessRole.ACCOUNTANT if r == BusinessRole.EMPLOYEE else r


def get_current_business(
    business_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Business:
    """Verifies the current user is a member of the business_id in the URL path.

    Every Phase 1+ resource (customers, products, later invoices/projects) is
    scoped under /api/businesses/{business_id}/... and uses this dependency
    so a user can never read or write another business's data.

    Also: a business paused by the platform admin can't be opened, and a
    Viewer can only read (every change is refused here, in one place).
    """
    member = (
        db.query(BusinessMember)
        .filter(BusinessMember.business_id == business_id, BusinessMember.user_id == current_user.id)
        .first()
    )
    business = db.query(Business).filter(Business.id == business_id).first() if member else None
    if business is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Business not found or you do not have access to it",
        )
    role = role_of(member)
    db.info["member_role"] = role
    if business.suspended_at is not None:
        raise HTTPException(status_code=403, detail="This business has been paused. Contact support to restore it.")
    if role == BusinessRole.VIEWER and request.method not in ("GET", "HEAD", "OPTIONS") \
            and not request.url.path.rstrip("/").endswith(VIEWER_POSTS):
        raise HTTPException(status_code=403,
                            detail="You have view-only access here. Ask an Owner or Admin to change your role.")
    return business


def get_managed_business(
    db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> Business:
    """Settings -> Team: Owners and Admins only."""
    if db.info.get("member_role") not in MANAGERS:
        raise HTTPException(status_code=403, detail="Only the Owner or an Admin can manage the team.")
    return business


def get_platform_admin(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_platform_admin:
        raise HTTPException(status_code=404, detail="Not found")
    return current_user
