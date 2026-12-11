"""Settings -> Team: who is in a business, with what role, and invites.

Roles (see BusinessRole): Owner, Admin, Accountant, Viewer. Only the Owner
and Admins see or change the team; only the Owner can make someone an Admin
or change an Admin. Nobody can change or remove the Owner, or themselves.

Invites need no email server: the Owner / Admin copies the invite link and
sends it however they like. Someone who already has an account is added
straight away; a new person joins when they sign up with that email (from
the link or not)."""

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, field_validator
from app.db.sa import func
from app.db.sa.orm import Session

from app.api.deps import get_current_user, get_managed_business, role_of
from app.core import activity
from app.db.session import get_db
from app.models.activity_log import ActivityLog
from app.models.business import Business, BusinessMember, BusinessRole
from app.models.team import INVITE_DAYS, BusinessInvite, platform_event
from app.models.user import User

router = APIRouter(prefix="/api/businesses/{business_id}/team", tags=["team"])
invites_router = APIRouter(prefix="/api/invites", tags=["team"])

LABEL = {"owner": "Owner", "admin": "Admin", "accountant": "Accountant", "viewer": "Viewer", "employee": "Accountant"}
GIVEABLE = ("admin", "accountant", "viewer")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def _role_value(r) -> str:
    return getattr(r, "value", r) or ""


class InviteIn(BaseModel):
    email: EmailStr
    role: str = "accountant"

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.strip().lower()


class RoleIn(BaseModel):
    role: str


def _my_role(db: Session) -> str:
    return _role_value(db.info.get("member_role"))


def _check_giveable(db: Session, role: str) -> None:
    if role not in GIVEABLE:
        raise HTTPException(status_code=422, detail="Pick Admin, Accountant or Viewer")
    if role == "admin" and _my_role(db) != "owner":
        raise HTTPException(status_code=403, detail="Only the Owner can make someone an Admin.")


def _name(u: User | None, email: str = "") -> str:
    return (u.full_name or u.email) if u else email


# ---------------------------------------------------------------- joining


def _join(db: Session, user: User, invite: BusinessInvite) -> str | None:
    """Adds the person to the invite's business. Returns its name (None if gone)."""
    business = db.query(Business).filter(Business.id == invite.business_id).first()
    invite.accepted_at = _now()
    if business is None:
        return None
    have = db.query(BusinessMember).filter(BusinessMember.business_id == business.id,
                                           BusinessMember.user_id == user.id).first()
    if have is None:
        db.add(BusinessMember(user_id=user.id, business_id=business.id, role=BusinessRole(_role_value(invite.role))))
        activity.set_actor(db, "you", user.id)
        activity.record(db, business.id, "settings", "team",
                        f"joined {business.name} as {LABEL.get(_role_value(invite.role), 'member')}", label=business.name)
    return business.name


def accept_invites_for(db: Session, user: User) -> str:
    """Every open invite for this person's email: joined now (sign-up / sign-in)."""
    names = []
    for inv in db.query(BusinessInvite).filter(BusinessInvite.email == (user.email or "").lower(),
                                               BusinessInvite.accepted_at.is_(None)).all():
        if _aware(inv.expires_at) and _aware(inv.expires_at) < _now():
            continue
        n = _join(db, user, inv)
        if n:
            names.append(n)
    return ", ".join(names)


@invites_router.get("/{token}")
def invite_info(token: str, db: Session = Depends(get_db)) -> dict:
    """The invite link's page (no sign-in needed): who invited you, to what."""
    inv = db.query(BusinessInvite).filter(BusinessInvite.token == token).first()
    if inv is None:
        raise HTTPException(status_code=404, detail="This invite link isn't valid. Ask for a new one.")
    business = db.query(Business).filter(Business.id == inv.business_id).first()
    by = db.query(User).filter(User.id == inv.invited_by).first() if inv.invited_by else None
    has_account = db.query(User.id).filter(func.lower(User.email) == inv.email).first() is not None
    return {
        "business_name": business.name if business else "a business",
        "email": inv.email,
        "role": _role_value(inv.role),
        "role_label": LABEL.get(_role_value(inv.role), "Member"),
        "invited_by": _name(by),
        "has_account": has_account,
        "accepted": inv.accepted_at is not None,
        "expired": inv.accepted_at is None and _aware(inv.expires_at) < _now(),
    }


@invites_router.post("/{token}/accept")
def accept_invite(token: str, db: Session = Depends(get_db), me: User = Depends(get_current_user)) -> dict:
    inv = db.query(BusinessInvite).filter(BusinessInvite.token == token).first()
    if inv is None:
        raise HTTPException(status_code=404, detail="This invite link isn't valid. Ask for a new one.")
    if inv.email != (me.email or "").lower():
        raise HTTPException(status_code=403, detail=f"This invite is for {inv.email}. Sign in with that email to accept it.")
    if inv.accepted_at is None and _aware(inv.expires_at) < _now():
        raise HTTPException(status_code=410, detail="This invite has expired. Ask for a new one.")
    if inv.accepted_at is None:
        _join(db, me, inv)
        db.commit()
    return {"business_id": str(inv.business_id)}


# ---------------------------------------------------------------- the team page


@router.get("")
def team(db: Session = Depends(get_db), business: Business = Depends(get_managed_business),
         me: User = Depends(get_current_user)) -> dict:
    members = db.query(BusinessMember).filter(BusinessMember.business_id == business.id).all()
    users = {u.id: u for u in db.query(User).filter(User.id.in_([m.user_id for m in members]))} if members else {}
    out = []
    for m in members:
        u = users.get(m.user_id)
        if u is None:
            continue
        last = (db.query(ActivityLog.at).filter(ActivityLog.business_id == business.id, ActivityLog.user_id == u.id)
                .order_by(ActivityLog.at.desc()).first())
        role = _role_value(role_of(m))
        out.append({
            "user_id": str(u.id), "name": u.full_name or "", "email": u.email, "role": role,
            "role_label": LABEL.get(role, role), "is_you": u.id == me.id, "active": u.is_active is not False,
            "joined_at": m.joined_at or (business.created_at if role == "owner" else None),
            "last_active_at": last[0] if last else None,
        })
    order = {"owner": 0, "admin": 1, "accountant": 2, "viewer": 3}
    out.sort(key=lambda r: (order.get(r["role"], 9), (r["name"] or r["email"]).lower()))
    invites = (db.query(BusinessInvite)
               .filter(BusinessInvite.business_id == business.id, BusinessInvite.accepted_at.is_(None))
               .order_by(BusinessInvite.created_at.desc()).all())
    return {
        "my_role": _my_role(db),
        "members": out,
        "invites": [_invite_out(i) for i in invites],
    }


def _invite_out(i: BusinessInvite) -> dict:
    role = _role_value(i.role)
    return {"id": str(i.id), "email": i.email, "role": role, "role_label": LABEL.get(role, role),
            "token": i.token, "created_at": i.created_at, "expires_at": i.expires_at,
            "expired": _aware(i.expires_at) < _now()}


@router.post("/invites", status_code=201)
def invite(payload: InviteIn, db: Session = Depends(get_db), business: Business = Depends(get_managed_business),
           me: User = Depends(get_current_user)) -> dict:
    _check_giveable(db, payload.role)
    existing = db.query(User).filter(func.lower(User.email) == payload.email).first()
    if existing is not None and db.query(BusinessMember).filter(
            BusinessMember.business_id == business.id, BusinessMember.user_id == existing.id).first():
        raise HTTPException(status_code=409, detail=f"{payload.email} is already in this business.")
    open_ = db.query(BusinessInvite).filter(BusinessInvite.business_id == business.id,
                                            BusinessInvite.email == payload.email,
                                            BusinessInvite.accepted_at.is_(None)).first()
    if open_ is not None:
        db.delete(open_)  # a new invite replaces the old one (new role, new link)
        db.flush()
    inv = BusinessInvite(business_id=business.id, email=payload.email, role=BusinessRole(payload.role),
                         token=secrets.token_urlsafe(24), invited_by=me.id)
    db.add(inv)
    label = LABEL[payload.role]
    activity.record(db, business.id, "settings", "team", f"invited {payload.email} as {label}")
    platform_event(db, "invite", f"{business.name} invited 1 member", user_id=me.id, business_id=business.id)
    added = False
    if existing is not None:  # already has an account: in the team now
        db.flush()
        _join(db, existing, inv)
        activity.set_actor(db, "you", me.id)
        added = True
    db.commit()
    return {"added": added, "invite": None if added else _invite_out(inv)}


def _open_invite(db: Session, business: Business, invite_id: uuid.UUID) -> BusinessInvite:
    inv = db.query(BusinessInvite).filter(BusinessInvite.id == invite_id, BusinessInvite.business_id == business.id,
                                          BusinessInvite.accepted_at.is_(None)).first()
    if inv is None:
        raise HTTPException(status_code=404, detail="Invite not found (it may have been accepted).")
    return inv


@router.post("/invites/{invite_id}/renew")
def renew_invite(invite_id: uuid.UUID, db: Session = Depends(get_db),
                 business: Business = Depends(get_managed_business)) -> dict:
    """A fresh link, valid for another 7 days (the old link stops working)."""
    inv = _open_invite(db, business, invite_id)
    inv.token = secrets.token_urlsafe(24)
    inv.expires_at = _now() + timedelta(days=INVITE_DAYS)
    db.commit()
    return _invite_out(inv)


@router.delete("/invites/{invite_id}", status_code=204)
def cancel_invite(invite_id: uuid.UUID, db: Session = Depends(get_db),
                  business: Business = Depends(get_managed_business)) -> None:
    inv = _open_invite(db, business, invite_id)
    activity.record(db, business.id, "settings", "team", f"cancelled the invite for {inv.email}")
    db.delete(inv)
    db.commit()


def _member(db: Session, business: Business, user_id: uuid.UUID, me: User) -> tuple[BusinessMember, User]:
    m = db.query(BusinessMember).filter(BusinessMember.business_id == business.id,
                                        BusinessMember.user_id == user_id).first()
    u = db.query(User).filter(User.id == user_id).first() if m else None
    if m is None or u is None:
        raise HTTPException(status_code=404, detail="This person isn't in the business.")
    return m, u


def _may_change(db: Session, m: BusinessMember, me: User) -> None:
    if m.user_id == me.id:
        raise HTTPException(status_code=403, detail="You can't change your own role.")
    role = _role_value(role_of(m))
    if role == "owner":
        raise HTTPException(status_code=403, detail="The Owner's role can't be changed.")
    if role == "admin" and _my_role(db) != "owner":
        raise HTTPException(status_code=403, detail="Only the Owner can change an Admin.")


@router.patch("/members/{user_id}")
def change_role(user_id: uuid.UUID, payload: RoleIn, db: Session = Depends(get_db),
                business: Business = Depends(get_managed_business), me: User = Depends(get_current_user)) -> dict:
    m, u = _member(db, business, user_id, me)
    _may_change(db, m, me)
    _check_giveable(db, payload.role)
    old = LABEL.get(_role_value(role_of(m)), "")
    if _role_value(role_of(m)) != payload.role:
        m.role = BusinessRole(payload.role)
        activity.record(db, business.id, "settings", "team", f"changed {_name(u)}'s role",
                        changes=[["Role", old, LABEL[payload.role]]])
        db.commit()
    return {"user_id": str(u.id), "role": payload.role, "role_label": LABEL[payload.role]}


@router.delete("/members/{user_id}", status_code=204)
def remove_member(user_id: uuid.UUID, db: Session = Depends(get_db),
                  business: Business = Depends(get_managed_business), me: User = Depends(get_current_user)) -> None:
    m, u = _member(db, business, user_id, me)
    if m.user_id == me.id:
        raise HTTPException(status_code=403, detail="You can't remove yourself.")
    _may_change(db, m, me)
    activity.record(db, business.id, "settings", "team", f"removed {_name(u)} from the team")
    db.delete(m)
    db.commit()


@router.get("/members/{user_id}")
def member(user_id: uuid.UUID, db: Session = Depends(get_db), business: Business = Depends(get_managed_business),
           me: User = Depends(get_current_user)) -> dict:
    """The person's page: who they are and what they did in the last 7 days."""
    m, u = _member(db, business, user_id, me)
    since = _now() - timedelta(days=7)
    rows = (db.query(ActivityLog).filter(ActivityLog.business_id == business.id, ActivityLog.user_id == u.id,
                                         ActivityLog.at >= since).all())
    counts: dict[str, int] = {}
    signins = failed = 0
    for r in rows:
        if r.area == "account":
            if r.title.startswith("tried to sign in"):
                failed += 1
            elif r.title == "signed in":
                signins += 1
            continue
        counts[r.area] = counts.get(r.area, 0) + 1
    role = _role_value(role_of(m))
    return {
        "user_id": str(u.id), "name": u.full_name or "", "email": u.email, "role": role,
        "role_label": LABEL.get(role, role), "is_you": u.id == me.id,
        "joined_at": m.joined_at or (business.created_at if role == "owner" else None),
        "week": {"changes": sum(counts.values()), "by_area": counts, "signins": signins, "failed_signins": failed},
    }
