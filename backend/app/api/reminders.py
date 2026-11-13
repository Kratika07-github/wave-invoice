import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core.notification_checks import run_if_due
from app.core.reminder_calc import mark_overdue_invoices, send_due_reminders
from app.db.session import get_db
from app.models.business import Business
from app.models.notification import Notification, NotificationEvent
from app.models.reminder import ReminderRule
from app.schemas.notification import NotificationOut, NotificationPage
from app.schemas.reminder import ReminderRuleCreate, ReminderRuleOut, ReminderRuleUpdate, ReminderRunResultOut

router = APIRouter(prefix="/api/businesses/{business_id}", tags=["reminders"])


def _get_rule_or_404(db: Session, business_id: uuid.UUID, rule_id: uuid.UUID) -> ReminderRule:
    rule = db.query(ReminderRule).filter(ReminderRule.id == rule_id, ReminderRule.business_id == business_id).first()
    if rule is None:
        raise HTTPException(status_code=404, detail="Reminder rule not found")
    return rule


@router.post("/reminder-rules", response_model=ReminderRuleOut, status_code=201)
def create_reminder_rule(
    payload: ReminderRuleCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> ReminderRule:
    rule = ReminderRule(business_id=business.id, **payload.model_dump())
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return rule


@router.get("/reminder-rules", response_model=list[ReminderRuleOut])
def list_reminder_rules(
    db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> list[ReminderRule]:
    return (
        db.query(ReminderRule)
        .filter(ReminderRule.business_id == business.id)
        .order_by(ReminderRule.offset_days)
        .all()
    )


@router.patch("/reminder-rules/{rule_id}", response_model=ReminderRuleOut)
def update_reminder_rule(
    rule_id: uuid.UUID,
    payload: ReminderRuleUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> ReminderRule:
    rule = _get_rule_or_404(db, business.id, rule_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)
    db.commit()
    db.refresh(rule)
    return rule


@router.delete("/reminder-rules/{rule_id}", status_code=204)
def delete_reminder_rule(
    rule_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    rule = _get_rule_or_404(db, business.id, rule_id)
    db.delete(rule)
    db.commit()


@router.post("/reminders/run-due", response_model=ReminderRunResultOut)
def run_due_reminders(
    db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> ReminderRunResultOut:
    """Manually triggers what a scheduler (Phase 8) would run daily: mark
    newly-overdue invoices, then send any reminder whose offset has arrived
    and hasn't already been logged for that invoice+rule pair."""
    overdue = mark_overdue_invoices(db, business.id)
    db.commit()
    sent = send_due_reminders(db, business.id)
    return ReminderRunResultOut(reminders_sent=len(sent), invoices_marked_overdue=len(overdue))


@router.get("/notifications", response_model=list[NotificationOut])
def list_notifications(
    db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> list[Notification]:
    run_if_due(db, business, date.today())  # noqa: DTZ011 — the day's checks, once
    return (
        db.query(Notification)
        .filter(Notification.business_id == business.id)
        .order_by(Notification.created_at.desc())
        .limit(200)
        .all()
    )


# kinds the bell / page can filter by
GROUPS: dict[str, tuple[NotificationEvent, ...]] = {
    "invoices": (NotificationEvent.INVOICE_VIEWED, NotificationEvent.INVOICE_OVERDUE, NotificationEvent.INVOICE_DUE_SOON,
                 NotificationEvent.INVOICE_APPROVED, NotificationEvent.INVOICE_REJECTED, NotificationEvent.INVOICE_SENT,
                 NotificationEvent.INVOICE_CANCELLED, NotificationEvent.INVOICE_VOIDED, NotificationEvent.REMINDER_SENT,
                 NotificationEvent.INVOICE_EMAILED, NotificationEvent.INVOICE_EMAIL_FAILED),
    "payments": (NotificationEvent.INVOICE_PAID, NotificationEvent.INVOICE_PARTIALLY_PAID),
    "ai": (NotificationEvent.AI_INVOICE_READY, NotificationEvent.AI_NEEDS_YOU, NotificationEvent.AI_BILLING_FAILED),
    "timesheets": (NotificationEvent.TIMESHEET_RECEIVED, NotificationEvent.TIMESHEET_NEEDS_INPUT,
                   NotificationEvent.TIMESHEETS_MISSING, NotificationEvent.EMAIL_FILE_NOT_TAKEN,
                   NotificationEvent.MAILBOX_ERROR),
    "contracts": (NotificationEvent.CONTRACT_EXPIRING,),
}


@router.get("/notifications/feed", response_model=NotificationPage)
def notification_feed(
    group: str | None = Query(default=None, description="invoices | payments | ai | timesheets | contracts"),
    unread_only: bool = False,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> NotificationPage:
    """The bell and the Notifications page: newest first, with the unread count."""
    run_if_due(db, business, date.today())  # noqa: DTZ011
    base = db.query(Notification).filter(Notification.business_id == business.id)
    unread = base.filter(Notification.read_at.is_(None)).count()
    q = base
    if group in GROUPS:
        q = q.filter(Notification.event.in_(GROUPS[group]))
    if unread_only:
        q = q.filter(Notification.read_at.is_(None))
    total = q.count()
    items = q.order_by(Notification.created_at.desc(), Notification.id).offset(offset).limit(limit).all()
    return NotificationPage(items=[NotificationOut.model_validate(n) for n in items], unread=unread, total=total)


@router.post("/notifications/{notification_id}/read", response_model=NotificationOut)
def read_notification(
    notification_id: uuid.UUID, db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> Notification:
    n = db.query(Notification).filter(Notification.id == notification_id, Notification.business_id == business.id).first()
    if n is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    if n.read_at is None:
        n.read_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(n)
    return n


@router.post("/notifications/read-all")
def read_all_notifications(db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    n = (db.query(Notification)
         .filter(Notification.business_id == business.id, Notification.read_at.is_(None))
         .update({Notification.read_at: datetime.now(timezone.utc)}, synchronize_session=False))
    db.commit()
    return {"marked": n}


# ---------------------------------------------------------------- payment reminders (emailed by themselves)


class ReminderSettingsIn(BaseModel):
    enabled: bool
    from_id: str | None = Field(default=None, max_length=64)
    cc: str = Field(default="", max_length=500)
    rules: dict[int, bool] = Field(default_factory=dict)  # {offset_days: on}


@router.get("/payment-reminders")
def get_payment_reminders(db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    from app.core import payment_reminders as PR

    return PR.settings_view(db, business)


@router.patch("/payment-reminders")
def save_payment_reminders(payload: ReminderSettingsIn, db: Session = Depends(get_db),
                           business: Business = Depends(get_current_business)) -> dict:
    from app.core import invoice_email as IE
    from app.core import payment_reminders as PR

    try:
        return PR.save_settings(db, business, enabled=payload.enabled, from_id=payload.from_id, cc=payload.cc,
                                on=payload.rules, today=PR.local_now().date())
    except IE.EmailError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/payment-reminders/run")
def run_payment_reminders(db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    """Send the reminders that are due today now (they also go by themselves once a day)."""
    from app.core import payment_reminders as PR

    if not business.reminders_enabled:
        raise HTTPException(status_code=400, detail="Switch payment reminders on first.")
    return PR.run(db, business, PR.local_now().date())
