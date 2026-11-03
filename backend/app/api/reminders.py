import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core.reminder_calc import mark_overdue_invoices, send_due_reminders
from app.db.session import get_db
from app.models.business import Business
from app.models.notification import Notification
from app.models.reminder import ReminderRule
from app.schemas.notification import NotificationOut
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
    return (
        db.query(Notification)
        .filter(Notification.business_id == business.id)
        .order_by(Notification.created_at.desc())
        .limit(200)
        .all()
    )