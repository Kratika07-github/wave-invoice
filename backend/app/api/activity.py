"""Notifications -> All Activity: everything done in this business.

Read only. Entries come from activity_log (written automatically, see
app/core/activity.py) plus the things that happen outside the app, which are
already notifications (a customer viewed an invoice, an invoice is overdue,
a contract is ending...): those are read from the notifications, not copied.
"""

import uuid
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from app.db.sa.orm import Session

from app.api.deps import get_current_business, get_current_user
from app.core import activity
from app.db.session import get_db
from app.models.activity_log import ActivityLog
from app.models.business import Business
from app.models.notification import Notification, NotificationEvent
from app.models.user import User

router = APIRouter(prefix="/api/businesses/{business_id}/activity", tags=["activity"])

ACTOR_NAME = {"ai": "AI", "mail": "Mailbox", "system": "System", "customer": "Customer"}

# Notifications that are things happening outside the app: (who, area).
OUTSIDE = {
    NotificationEvent.INVOICE_VIEWED: ("customer", "invoices"),
    NotificationEvent.INVOICE_OVERDUE: ("system", "invoices"),
    NotificationEvent.INVOICE_DUE_SOON: ("system", "invoices"),
    NotificationEvent.CONTRACT_EXPIRING: ("system", "documents"),
    NotificationEvent.TIMESHEETS_MISSING: ("system", "documents"),
    NotificationEvent.EMAIL_FILE_NOT_TAKEN: ("mail", "documents"),
    NotificationEvent.MAILBOX_ERROR: ("system", "settings"),
}

MAX = 100


def _start(d: date | None):
    return datetime.combine(d, time.min, tzinfo=timezone.utc) if d else None


@router.get("")
def list_activity(
    who: str = "",
    user: uuid.UUID | None = None,
    area: str = "",
    q: str = "",
    since: date | None = None,
    until: date | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=MAX),
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
    me: User = Depends(get_current_user),
) -> dict:
    lo, hi = _start(since), _start(until + timedelta(days=1)) if until else None
    want = offset + limit + 1
    term = f"%{q.strip()}%" if q.strip() else None

    rows = db.query(ActivityLog).filter(ActivityLog.business_id == business.id)
    if who:
        rows = rows.filter(ActivityLog.actor == who)
    if user:  # one person's actions (Settings -> Team -> a member)
        rows = rows.filter(ActivityLog.actor == "you", ActivityLog.user_id == user)
    if area:
        rows = rows.filter(ActivityLog.area == area)
    if lo:
        rows = rows.filter(ActivityLog.at >= lo)
    if hi:
        rows = rows.filter(ActivityLog.at < hi)
    if term:
        rows = rows.filter(ActivityLog.title.ilike(term))
    logged = rows.order_by(ActivityLog.at.desc()).limit(want).all()

    events = [] if user else [e for e, (w, a) in OUTSIDE.items() if (not who or who == w) and (not area or area == a)]
    outside = []
    if events:
        nq = db.query(Notification).filter(Notification.business_id == business.id, Notification.event.in_(events))
        if lo:
            nq = nq.filter(Notification.created_at >= lo)
        if hi:
            nq = nq.filter(Notification.created_at < hi)
        if term:
            nq = nq.filter(Notification.message.ilike(term))
        outside = nq.order_by(Notification.created_at.desc()).limit(want).all()

    names = {}
    ids = {r.user_id for r in logged if r.user_id and r.user_id != me.id}
    if ids:
        names = {u.id: (u.full_name or u.email) for u in db.query(User).filter(User.id.in_(ids))}

    items = []
    for r in logged:
        if r.actor == "you":
            name = "You" if r.user_id == me.id or r.user_id is None else names.get(r.user_id, "Someone")
        else:
            name = ACTOR_NAME.get(r.actor, r.actor.capitalize())
        items.append({"id": str(r.id), "at": r.at, "actor": r.actor, "actor_name": name,
                      "text": f"{name} {r.title}", "label": r.label, "link": r.link, "area": r.area,
                      "changes": r.changes or []})
    for n in outside:
        w, a = OUTSIDE[n.event]
        items.append({"id": f"n-{n.id}", "at": n.created_at, "actor": w, "actor_name": ACTOR_NAME[w],
                      "text": n.message, "label": None,
                      "link": n.link or (f"/sales/invoices/{n.invoice_id}" if n.invoice_id else None),
                      "area": a, "changes": []})
    items.sort(key=lambda x: x["at"], reverse=True)
    page = items[offset:offset + limit]
    return {"items": page, "has_more": len(items) > offset + limit}


@router.post("/opened", status_code=204)
def opened(db: Session = Depends(get_db), business: Business = Depends(get_current_business),
           me: User = Depends(get_current_user)) -> None:
    """The business was opened from the business switcher."""
    activity.record(db, business.id, "account", "business", f"opened {business.name}", label=business.name)
    db.commit()
