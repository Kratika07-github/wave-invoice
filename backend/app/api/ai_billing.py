"""AI billing switch and status (the "AI" tab on Create invoice)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_business, get_current_user
from app.core.ai_billing import is_running, reading_timesheets, run_ai_billing
from app.db.session import get_db
from app.models.ai_run import AiRun
from app.models.business import Business
from app.models.customer_document import CustomerDocument
from app.models.invoice import Invoice, InvoiceStatus
from app.models.user import User

router = APIRouter(prefix="/api/businesses/{business_id}/ai-billing", tags=["ai-billing"])


def _run_out(r: AiRun | None) -> dict | None:
    if r is None:
        return None
    return {
        "id": str(r.id),
        "trigger": r.trigger,
        "status": r.status,
        "error": r.error,
        "created": r.created or [],
        "attention": r.attention or [],
        "skipped": r.skipped or [],
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
    }


def _status(db: Session, business: Business) -> dict:
    running = is_running(business.id)
    last = db.query(AiRun).filter(AiRun.business_id == business.id).order_by(AiRun.started_at.desc()).first()
    if last is not None and last.status == "running" and not running:
        # Nothing is running in this server: the run was cut off (e.g. a restart).
        last.status, last.error = "failed", "The run was interrupted. Press Run now to try again."
        last.finished_at = datetime.now(timezone.utc)
        db.commit()
    reading = reading_timesheets(db, business.id).count()
    return {
        "enabled": bool(business.ai_billing_enabled),
        "running": running,
        "timesheets_reading": reading,
        "last_run": _run_out(last),
    }


@router.get("")
def status(db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    return _status(db, business)


class SwitchIn(BaseModel):
    enabled: bool


@router.post("/switch")
def switch(payload: SwitchIn, background: BackgroundTasks, db: Session = Depends(get_db),
           business: Business = Depends(get_current_business)) -> dict:
    """Turn AI billing on (starts a run straight away) or off."""
    was = bool(business.ai_billing_enabled)
    business.ai_billing_enabled = payload.enabled
    db.commit()
    if payload.enabled and not was:
        background.add_task(run_ai_billing, business.id, "switched_on")
    return {**_status(db, business), "running": payload.enabled and not was or is_running(business.id)}


@router.post("/run")
def run_now(background: BackgroundTasks, db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    if not business.ai_billing_enabled:
        raise HTTPException(status_code=400, detail="Switch AI billing on first.")
    background.add_task(run_ai_billing, business.id, "run_now")
    return {**_status(db, business), "running": True}


@router.get("/runs")
def runs(limit: int = 10, db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> list[dict]:
    rows = (
        db.query(AiRun).filter(AiRun.business_id == business.id).order_by(AiRun.started_at.desc())
        .limit(max(1, min(limit, 50))).all()
    )
    return [_run_out(r) for r in rows]


# ------------------------------------------------------------------ approval


def _awaiting(db: Session, business_id) -> list[Invoice]:
    rows = (
        db.query(Invoice)
        .filter(Invoice.business_id == business_id, Invoice.status == InvoiceStatus.DRAFT, Invoice.fill_source.isnot(None))
        .all()
    )
    return [i for i in rows if ((i.fill_source or {}).get("ai") or {}).get("awaiting_approval")]


@router.get("/pending")
def pending(db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    """For the banner on the Invoices page."""
    rows = _awaiting(db, business.id)
    totals: dict[str, Decimal] = {}
    for i in rows:
        totals[i.currency] = totals.get(i.currency, Decimal(0)) + Decimal(i.total)
    return {
        "count": len(rows),
        "needs_review": sum(1 for i in rows if i.review_fields),
        "ready": sum(1 for i in rows if not i.review_fields),
        # "Approve N ready" approves exactly these (never one made after the banner was shown).
        "ready_ids": [str(i.id) for i in rows if not i.review_fields],
        "totals": [{"currency": c, "total": str(t.quantize(Decimal("0.01")))} for c, t in sorted(totals.items())],
    }


class ApproveIn(BaseModel):
    invoice_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    # {invoice id: fill_source.filled_at the user was looking at}: refused if AI
    # billing changed the invoice since (e.g. added a consultant's timesheet)
    seen: dict[str, str] | None = None


@router.post("/approve")
def approve(payload: ApproveIn, db: Session = Depends(get_db), business: Business = Depends(get_current_business),
            user: User = Depends(get_current_user)) -> dict:
    rows = _awaiting(db, business.id)
    wanted = {str(x) for x in payload.invoice_ids}
    # Locked: AI billing can't change them while they're being approved.
    chosen = (db.query(Invoice).filter(Invoice.id.in_([uuid.UUID(x) for x in wanted]),
                                       Invoice.business_id == business.id).with_for_update().all())
    chosen = [i for i in chosen if i.status == InvoiceStatus.DRAFT
              and ((i.fill_source or {}).get("ai") or {}).get("awaiting_approval")]
    if len(chosen) != len(wanted):
        raise HTTPException(status_code=404, detail="Some of these invoices aren't waiting for approval")
    for i in chosen:
        seen = (payload.seen or {}).get(str(i.id))
        if seen is not None and seen != (i.fill_source or {}).get("filled_at"):
            db.rollback()
            raise HTTPException(status_code=409, detail=f"{i.invoice_number} was just updated by AI billing. "
                                                        "Check it again before approving.")
    stamp = datetime.now(timezone.utc).isoformat()
    for i in chosen:
        src = dict(i.fill_source or {})
        src["ai"] = {**(src.get("ai") or {}), "awaiting_approval": False, "approved_at": stamp, "approved_by": user.email}
        i.fill_source = src
        i.status = InvoiceStatus.SENT  # approving = the invoice is final and goes out
    from app.core.notify import notify
    from app.models.notification import NotificationEvent as E

    for i in chosen:
        notify(db, business.id, E.INVOICE_APPROVED, f"{i.invoice_number} approved by {user.email}", invoice_id=i.id)
    db.commit()
    return {"approved": [i.invoice_number for i in chosen], "still_waiting": len(rows) - len(chosen)}


class RejectIn(BaseModel):
    invoice_id: uuid.UUID


@router.post("/reject")
def reject(payload: RejectIn, db: Session = Depends(get_db), business: Business = Depends(get_current_business),
           user: User = Depends(get_current_user)) -> dict:
    """Reject an AI invoice: it moves to the Archive, where it can be restored
    or deleted permanently. The AI won't make it again (its timesheets are
    remembered); bill them by hand if needed."""
    inv = next((i for i in _awaiting(db, business.id) if i.id == payload.invoice_id), None)
    if inv is None:
        raise HTTPException(status_code=404, detail="This invoice isn't waiting for approval")
    from app.models.estimate import Estimate

    db.query(Estimate).filter(Estimate.converted_invoice_id == inv.id).update(
        {Estimate.converted_invoice_id: None}, synchronize_session=False)
    inv.deleted_at = datetime.now(timezone.utc)  # rejected: to the Archive
    inv.restored_at = None
    from app.core.notify import notify
    from app.models.notification import NotificationEvent as E

    notify(db, business.id, E.INVOICE_REJECTED, f"{inv.invoice_number} rejected by {user.email} (moved to the Archive)",
           invoice_id=inv.id)
    db.commit()
    return {"rejected": inv.invoice_number}


@router.get("/invoices/{invoice_id}/sources")
def sources(invoice_id: uuid.UUID, db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> list[dict]:
    """The documents an AI (or documents-filled) invoice was made from."""
    inv = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.business_id == business.id).first()
    if inv is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    ids = []
    for x in (inv.fill_source or {}).get("document_ids") or []:
        try:
            ids.append(uuid.UUID(str(x)))
        except ValueError:
            continue
    docs = (
        db.query(CustomerDocument)
        .filter(CustomerDocument.business_id == business.id, CustomerDocument.id.in_(ids))
        .all()
    ) if ids else []
    order = {d: i for i, d in enumerate(ids)}
    docs.sort(key=lambda d: (d.doc_type == "timesheet", order.get(d.id, 0)))
    return [{"id": str(d.id), "filename": d.original_filename, "doc_type": d.doc_type,
             "customer_id": str(d.customer_id) if d.customer_id else None} for d in docs]
