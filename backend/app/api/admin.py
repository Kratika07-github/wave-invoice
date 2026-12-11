"""Platform admin (/admin): the whole app at a glance, for the people in
PLATFORM_ADMIN_EMAILS. Counts and status only: no invoice amounts, customer
names or documents of any business. Every admin action is logged."""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from app.db.sa import func
from app.db.sa.orm import Session

from app.api.deps import get_platform_admin
from app.db.session import get_db
from app.models.activity_log import ActivityLog
from app.models.ai_run import AiRun
from app.models.business import Business, BusinessMember, BusinessRole
from app.models.email_intake import EmailMailbox
from app.models.invoice import Invoice
from app.models.team import PlatformEvent, platform_event
from app.models.user import User

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def _month_start() -> datetime:
    n = _now()
    return datetime(n.year, n.month, 1, tzinfo=timezone.utc)


def _drafts(runs) -> int:
    return sum(len(r.created or []) for r in runs)


@router.get("/overview")
def overview(db: Session = Depends(get_db), admin: User = Depends(get_platform_admin)) -> dict:
    now, month = _now(), _month_start()
    users = db.query(User.id, User.created_at, User.last_login_at).all()
    week_ago = now - timedelta(days=7)
    active = {uid for uid, _, last in users if last and _aware(last) >= week_ago}
    active |= {uid for (uid,) in db.query(ActivityLog.user_id).filter(
        ActivityLog.area == "account", ActivityLog.title == "signed in", ActivityLog.at >= week_ago).distinct()
        if uid}
    members = db.query(BusinessMember.business_id, func.count(BusinessMember.id)).group_by(BusinessMember.business_id).all()
    # sign-ups per week, the last 10 weeks (oldest first)
    start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(weeks=9)
    weeks = []
    for i in range(10):
        lo = start + timedelta(weeks=i)
        hi = lo + timedelta(weeks=1)
        weeks.append({"week_of": lo.date().isoformat(),
                      "count": sum(1 for _, c, _ in users if c and lo <= _aware(c) < hi)})
    return {
        "accounts": len(users),
        "accounts_this_month": sum(1 for _, c, _ in users if c and _aware(c) >= month),
        "businesses": db.query(Business).count(),
        "team_businesses": sum(1 for _, n in members if n > 1),
        "active_week": len(active),
        "ai_drafts_month": _drafts(db.query(AiRun).filter(AiRun.started_at >= month).all()),
        "mailbox_errors": db.query(EmailMailbox).filter(EmailMailbox.enabled.is_(True),
                                                        EmailMailbox.last_error.isnot(None)).count(),
        "signups_by_week": weeks,
    }


@router.get("/businesses")
def businesses(db: Session = Depends(get_db), admin: User = Depends(get_platform_admin)) -> list[dict]:
    rows = db.query(Business).order_by(Business.created_at.desc()).all()
    members = db.query(BusinessMember).all()
    users = {u.id: u for u in db.query(User).all()}
    count: dict = {}
    owner: dict = {}
    for m in members:
        count[m.business_id] = count.get(m.business_id, 0) + 1
        if getattr(m.role, "value", m.role) == BusinessRole.OWNER.value and m.business_id not in owner:
            owner[m.business_id] = users.get(m.user_id)
    invoices = dict(db.query(Invoice.business_id, func.count(Invoice.id)).group_by(Invoice.business_id).all())
    drafts: dict = {}
    for r in db.query(AiRun).all():
        drafts[r.business_id] = drafts.get(r.business_id, 0) + len(r.created or [])
    boxes: dict = {}  # a business's mailboxes: the worst one shows (error > connected > off)
    rank = {"error": 3, "connected": 2, "off": 1}
    for b in db.query(EmailMailbox).all():
        state = "error" if (b.enabled and b.last_error) else ("connected" if b.enabled else "off")
        if rank[state] > rank.get(boxes.get(b.business_id), 0):
            boxes[b.business_id] = state
    last = dict(db.query(ActivityLog.business_id, func.max(ActivityLog.at))
                .filter(ActivityLog.actor == "you").group_by(ActivityLog.business_id).all())
    new_since = _now() - timedelta(days=7)
    out = []
    for b in rows:
        o = owner.get(b.id)
        status = "suspended" if b.suspended_at else ("new" if b.created_at and _aware(b.created_at) >= new_since else "active")
        out.append({
            "id": str(b.id), "name": b.name, "owner_email": o.email if o else None,
            "owner_name": (o.full_name or o.email) if o else None, "created_at": b.created_at,
            "members": count.get(b.id, 0), "invoices": invoices.get(b.id, 0), "ai_drafts": drafts.get(b.id, 0),
            "mailbox": {"error": "Login error", "connected": "Connected", "off": "Switched off"}.get(boxes.get(b.id), "Not set"),
            "mailbox_state": boxes.get(b.id, "none"), "last_active_at": last.get(b.id), "status": status,
        })
    return out


@router.get("/users")
def users(db: Session = Depends(get_db), admin: User = Depends(get_platform_admin)) -> list[dict]:
    per: dict = {}
    for m in db.query(BusinessMember).all():
        per[m.user_id] = per.get(m.user_id, 0) + 1
    out = []
    for u in db.query(User).order_by(User.created_at.desc()).all():
        out.append({"id": str(u.id), "email": u.email, "name": u.full_name or "", "created_at": u.created_at,
                    "last_login_at": u.last_login_at, "businesses": per.get(u.id, 0),
                    "active": u.is_active is not False, "is_platform_admin": u.is_platform_admin,
                    "is_you": u.id == admin.id})
    return out


@router.get("/events")
def events(limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db),
           admin: User = Depends(get_platform_admin)) -> list[dict]:
    rows = db.query(PlatformEvent).order_by(PlatformEvent.at.desc()).limit(limit).all()
    return [{"id": str(e.id), "at": e.at, "kind": e.kind, "text": e.text} for e in rows]


def _business(db: Session, business_id: uuid.UUID) -> Business:
    b = db.query(Business).filter(Business.id == business_id).first()
    if b is None:
        raise HTTPException(status_code=404, detail="Business not found")
    return b


def _user(db: Session, user_id: uuid.UUID, admin: User) -> User:
    u = db.query(User).filter(User.id == user_id).first()
    if u is None:
        raise HTTPException(status_code=404, detail="Account not found")
    if u.id == admin.id or u.is_platform_admin:
        raise HTTPException(status_code=403, detail="A platform admin's account can't be paused here.")
    return u


@router.post("/businesses/{business_id}/suspend")
def suspend_business(business_id: uuid.UUID, db: Session = Depends(get_db),
                     admin: User = Depends(get_platform_admin)) -> dict:
    b = _business(db, business_id)
    if b.suspended_at is None:
        b.suspended_at = _now()
        platform_event(db, "admin", f"{admin.email} paused the business {b.name}", user_id=admin.id, business_id=b.id)
        db.commit()
    return {"id": str(b.id), "status": "suspended"}


@router.post("/businesses/{business_id}/restore")
def restore_business(business_id: uuid.UUID, db: Session = Depends(get_db),
                     admin: User = Depends(get_platform_admin)) -> dict:
    b = _business(db, business_id)
    if b.suspended_at is not None:
        b.suspended_at = None
        platform_event(db, "admin", f"{admin.email} restored the business {b.name}", user_id=admin.id, business_id=b.id)
        db.commit()
    return {"id": str(b.id), "status": "active"}


@router.post("/users/{user_id}/suspend")
def suspend_user(user_id: uuid.UUID, db: Session = Depends(get_db), admin: User = Depends(get_platform_admin)) -> dict:
    u = _user(db, user_id, admin)
    if u.is_active is not False:
        u.is_active = False
        platform_event(db, "admin", f"{admin.email} paused the account {u.email}", user_id=admin.id)
        db.commit()
    return {"id": str(u.id), "active": False}


@router.post("/users/{user_id}/restore")
def restore_user(user_id: uuid.UUID, db: Session = Depends(get_db), admin: User = Depends(get_platform_admin)) -> dict:
    u = _user(db, user_id, admin)
    if u.is_active is False:
        u.is_active = True
        platform_event(db, "admin", f"{admin.email} restored the account {u.email}", user_id=admin.id)
        db.commit()
    return {"id": str(u.id), "active": True}
