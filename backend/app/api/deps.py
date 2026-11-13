import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.business import Business, BusinessMember
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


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
    # All Activity: what this request changes was done by this person.
    from app.core.activity import set_actor

    set_actor(db, "you", user.id)
    return user
def get_current_business(
    business_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Business:
    """Verifies the current user is a member of the business_id in the URL path.

    Every Phase 1+ resource (customers, products, later invoices/projects) is
    scoped under /api/businesses/{business_id}/... and uses this dependency
    so a user can never read or write another business's data.
    """
    business = (
        db.query(Business)
        .join(BusinessMember, BusinessMember.business_id == Business.id)
        .filter(Business.id == business_id, BusinessMember.user_id == current_user.id)
        .first()
    )
    if business is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Business not found or you do not have access to it",
        )
    return business