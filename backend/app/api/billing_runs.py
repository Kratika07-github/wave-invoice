"""Bill from timesheets: drop every timesheet of the month in one place, let
each be matched to its customer, preview the invoices, create them as drafts.

    POST   /billing-run/documents          upload timesheets (no customer yet)
    GET    /billing-run/documents?ids=…    their status + matched customer
    PATCH  /billing-run/documents/{id}     pick the customer by hand
    DELETE /billing-run/documents/{id}     remove one that isn't assigned yet
    POST   /billing-run/preview            the invoices that would be created
    POST   /billing-run/create             create the chosen ones as drafts

Uploaded timesheets are ordinary customer documents: once matched they show
on that customer's Documents tab. Reading and extraction use the same
background pipeline; a successful extraction triggers `auto_assign`.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.api.invoices import new_invoice
from app.core.billed_periods import business_billing_lock, overlapping_invoice
from app.core.billing_assign import source_doc as _source
from app.core.billing_assign import suggest_customer
from app.core.document_pipeline import process_document
from app.core.document_text import unsupported_reason
from app.core.file_storage import delete_file, save_file
from app.core.fx_rates import FxError, get_rate
from app.core.invoice_defaults import default_invoice_notes
from app.core.invoice_fill import build_proposals
from app.db.session import get_db
from app.models.business import Business
from app.models.customer import Customer
from app.models.customer_document import CustomerDocument
from app.schemas.invoice import InvoiceCreate

router = APIRouter(prefix="/api/businesses/{business_id}/billing-run", tags=["billing-run"])

MAX_FILES = 50
MAX_BYTES = 25 * 1024 * 1024
EMAIL_DAYS = 14  # emailed timesheets stay listed on the page this long
TERMS = {0: "on_receipt", 15: "net_15", 30: "net_30", 45: "net_45", 60: "net_60", 90: "net_90"}
DEFAULT_COLUMNS = {
    "items_label": "Consultant", "units_label": "Hours", "price_label": "Rate", "amount_label": "Amount",
    "hide_item_name": False, "hide_item_description": False, "hide_units": False, "hide_price": False, "hide_amount": False,
}


# ---------------------------------------------------------------- helpers


def _doc_or_404(db: Session, business_id: uuid.UUID, doc_id: uuid.UUID) -> CustomerDocument:
    doc = db.query(CustomerDocument).filter(CustomerDocument.id == doc_id, CustomerDocument.business_id == business_id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


def _doc_out(db: Session, business_id: uuid.UUID, d: CustomerDocument, names: dict[str, str]) -> dict:
    suggestions: list[str] = []
    if d.customer_id is None and d.status == "extracted":
        _, suggestions = suggest_customer(db, d)
    return {
        "id": str(d.id),
        "original_filename": d.original_filename,
        "status": d.status,
        "error": d.error,
        "doc_type": d.doc_type,
        "customer_id": str(d.customer_id) if d.customer_id else None,
        "customer_name": names.get(str(d.customer_id)) if d.customer_id else None,
        "suggested_customer_ids": suggestions,
        "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None,
        "source": d.upload_source,
        "email_from": (d.source_detail or {}).get("from") if d.upload_source == "email" else None,
    }


def _name_map(db: Session, business_id: uuid.UUID) -> dict[str, str]:
    return {str(c.id): c.company or c.name for c in db.query(Customer).filter(Customer.business_id == business_id)}


def _money(v) -> Decimal:
    try:
        return Decimal(str(v)) if v not in (None, "") else Decimal(0)
    except Exception:  # noqa: BLE001
        return Decimal(0)


def _existing_invoice(db: Session, business_id: uuid.UUID, customer_id: str, proposal: dict, exclude_id=None):
    return overlapping_invoice(db, business_id, customer_id, proposal["label"], proposal.get("period_start"),
                               proposal.get("period_end"), [ln["name"] for ln in proposal["lines"]],
                               exclude_id=exclude_id)


def _build(db: Session, business: Business, doc_ids: list[uuid.UUID], issue: date) -> dict:
    """Proposals per customer for the chosen timesheets."""
    names = _name_map(db, business.id)
    sheets = (
        db.query(CustomerDocument)
        .filter(CustomerDocument.business_id == business.id, CustomerDocument.id.in_(doc_ids))
        .all()
    ) if doc_ids else []
    unmatched = [_doc_out(db, business.id, d, names) for d in sheets if d.customer_id is None or d.status != "extracted"]
    by_customer: dict[str, list[CustomerDocument]] = {}
    for d in sheets:
        if d.customer_id is not None and d.status == "extracted":
            by_customer.setdefault(str(d.customer_id), []).append(d)

    groups = []
    for cid, chosen in by_customer.items():
        refs = (
            db.query(CustomerDocument)
            .filter(
                CustomerDocument.customer_id == uuid.UUID(cid),
                CustomerDocument.status == "extracted",
                CustomerDocument.doc_type != "timesheet",
            )
            .all()
        )
        docs = [_source(d) for d in refs] + [_source(d) for d in chosen]
        result = build_proposals(docs, customer_name=names.get(cid, ""), today=issue)
        invoices = []
        for p in result["proposals"]:
            total = sum((_money(ln["quantity"]) * _money(ln["unit_price"]) for ln in p["lines"]), Decimal(0))
            dup = _existing_invoice(db, business.id, cid, p)
            invoices.append({
                **p,
                "total": str(total.quantize(Decimal("0.01"))),
                "currency": p["currency"] or business.currency,
                "existing_invoice": {"id": str(dup.id), "number": dup.invoice_number} if dup else None,
            })
        groups.append({
            "customer_id": cid,
            "customer_name": names.get(cid, "Customer"),
            "split": result["split"],
            "period_start": result.get("period_start"),
            "period_end": result.get("period_end"),
            "notes": result["notes"],
            "document_ids": [d.id for d in docs],
            "invoices": invoices,
        })
    groups.sort(key=lambda g: g["customer_name"].lower())

    foreign = sorted({inv["currency"] for g in groups for inv in g["invoices"] if inv["currency"] != business.currency})
    rates = {}
    for code in foreign:
        try:
            fx = get_rate(code, business.currency, issue)
            rates[code] = {"rate": str(fx.rate.normalize()), "rate_date": fx.rate_date.isoformat(), "error": None}
        except FxError as exc:
            rates[code] = {"rate": None, "rate_date": None, "error": str(exc)}
    return {"issue_date": issue.isoformat(), "home_currency": business.currency, "groups": groups,
            "unmatched": unmatched, "rates": rates}


# ---------------------------------------------------------------- routes


@router.post("/documents", status_code=201)
async def upload_timesheets(
    background: BackgroundTasks,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> dict:
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"Upload at most {MAX_FILES} files at a time")
    created, rejected = [], []
    for upload in files:
        name = (upload.filename or "timesheet")[:255]
        reason = unsupported_reason(name)
        contents = b"" if reason else await upload.read()
        if not reason and not contents:
            reason = "The file is empty"
        if not reason and len(contents) > MAX_BYTES:
            reason = "Files can be at most 25 MB"
        if reason:
            rejected.append({"filename": name, "reason": reason})
            continue
        doc = CustomerDocument(
            business_id=business.id,
            customer_id=None,
            doc_type="timesheet",
            status="processing",
            file_path=save_file("customer-documents", business.id, name, contents),
            original_filename=name,
            content_type=upload.content_type,
            size_bytes=len(contents),
        )
        db.add(doc)
        created.append(doc)
    db.commit()
    names = _name_map(db, business.id)
    out = []
    for doc in created:
        db.refresh(doc)
        background.add_task(process_document, doc.id)
        out.append(_doc_out(db, business.id, doc, names))
    return {"uploaded": out, "rejected": rejected}


@router.get("/documents")
def list_timesheets(ids: str = "", db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> list[dict]:
    """The given documents, plus any timesheet still waiting for a customer,
    plus timesheets that came by email in the last 14 days."""
    wanted = []
    for part in ids.split(","):
        try:
            wanted.append(uuid.UUID(part.strip()))
        except ValueError:
            continue
    q = db.query(CustomerDocument).filter(CustomerDocument.business_id == business.id)
    docs = q.filter(CustomerDocument.id.in_(wanted)).all() if wanted else []
    # Documents-page uploads (MSA / SOW / PO) waiting for a customer aren't timesheets.
    waiting = q.filter(CustomerDocument.customer_id.is_(None),
                       or_(CustomerDocument.upload_source.is_(None), CustomerDocument.upload_source != "inbox")).all()
    # (an emailed MSA / SOW / PO on its way to the Documents page isn't one either)
    waiting = [d for d in waiting if not (d.upload_source == "email" and d.doc_type != "timesheet")]
    emailed = q.filter(CustomerDocument.upload_source == "email", CustomerDocument.doc_type == "timesheet",
                       CustomerDocument.uploaded_at >= datetime.now(timezone.utc) - timedelta(days=EMAIL_DAYS)).all()
    seen = {d.id for d in docs}
    for d in waiting + emailed:
        if d.id not in seen:
            seen.add(d.id)
            docs.append(d)
    docs.sort(key=lambda d: d.uploaded_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    names = _name_map(db, business.id)
    return [_doc_out(db, business.id, d, names) for d in docs]


class AssignIn(BaseModel):
    customer_id: uuid.UUID


@router.patch("/documents/{doc_id}")
def assign_timesheet(doc_id: uuid.UUID, payload: AssignIn, db: Session = Depends(get_db),
                     business: Business = Depends(get_current_business)) -> dict:
    doc = _doc_or_404(db, business.id, doc_id)
    customer = db.query(Customer).filter(Customer.id == payload.customer_id, Customer.business_id == business.id).first()
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    if customer.archived_at is not None and customer.id != doc.customer_id:
        raise HTTPException(status_code=400, detail=f"{customer.company or customer.name} is archived. Restore it on its page first.")
    doc.customer_id = customer.id
    db.commit()
    db.refresh(doc)
    return _doc_out(db, business.id, doc, _name_map(db, business.id))


@router.delete("/documents/{doc_id}", status_code=204)
def delete_timesheet(doc_id: uuid.UUID, db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> None:
    doc = _doc_or_404(db, business.id, doc_id)
    # Any timesheet can go from here, matched to a customer or not (other
    # documents are deleted on the Documents page).
    if doc.customer_id is not None and doc.doc_type != "timesheet":
        raise HTTPException(status_code=400, detail="This isn't a timesheet. Delete it from the Documents page.")
    delete_file(doc.file_path)
    db.delete(doc)
    db.commit()


class PreviewIn(BaseModel):
    document_ids: list[uuid.UUID] = Field(max_length=200)
    issue_date: date | None = None


@router.post("/preview")
def preview(payload: PreviewIn, db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    return _build(db, business, payload.document_ids, payload.issue_date or date.today())  # noqa: DTZ011


class Pick(BaseModel):
    customer_id: uuid.UUID
    label: str


class CreateIn(PreviewIn):
    selections: list[Pick] = Field(min_length=1, max_length=200)
    rates: dict[str, Decimal] = {}


@router.post("/create")
def create(payload: CreateIn, db: Session = Depends(get_db), business: Business = Depends(get_current_business)) -> dict:
    """Create the chosen invoices as drafts. Each one is saved on its own, so
    one failure doesn't stop the rest. Everything is recomputed here; the
    browser only says which invoices to create."""
    # One creating pass per business at a time (AI billing uses this too), so
    # the "already invoiced" check can't be raced.
    with business_billing_lock(business.id):
        return _create(payload, db, business)


def create_locked(payload: CreateIn, db: Session, business: Business, ai: dict | None = None, on_created=None,
                  ignore_existing: dict | None = None) -> dict:
    """For AI billing: same as create, but each invoice is saved already
    marked `ai`, and on_created(invoice, title) runs before its commit.
    ignore_existing: {(customer_id, label): invoice id} an overlap with which
    doesn't count (a combined invoice already sent; these are other people)."""
    with business_billing_lock(business.id):
        return _create(payload, db, business, ai=ai, on_created=on_created, ignore_existing=ignore_existing)


def _lines_and_snapshot(db: Session, g: dict, inv: dict, currency: str, terms: str, due: date) -> tuple[list, dict, dict]:
    """Invoice lines, the fill snapshot (what was filled from which documents)
    and the column headings, for one proposed invoice."""
    lines = [
        {"name": ln["name"], "description": ln["description"] or "",
         "quantity": ln["quantity"] or "0", "unit_price": ln["unit_price"] or "0",
         "unit": ln.get("unit")}
        for ln in inv["lines"]
    ]
    # The customer's own headings (saved from Edit columns) win.
    cust = db.get(Customer, uuid.UUID(g["customer_id"]))
    columns = {**DEFAULT_COLUMNS, **(inv.get("columns") or {}), **((cust.invoice_columns if cust else None) or {})}
    snapshot = {
        "document_ids": [str(x) for x in g["document_ids"]],
        "filled_at": datetime.now(timezone.utc).isoformat(),
        "proposal_label": inv["label"],
        "combined": bool(inv.get("combined")),
        "period_start": inv.get("period_start") or g["period_start"],
        "period_end": inv.get("period_end") or g["period_end"],
        "values": {
            "reference": inv["reference"] or "",
            "currency": currency,
            "terms": terms,
            "end_date": due.isoformat(),
            "summary": inv["summary"] or "",
            "lines": [
                {"name": ln["name"], "description": ln["description"],
                 "quantity": str(Decimal(ln["quantity"]).normalize()) if ln["quantity"] not in ("0", "") else "",
                 "unit_price": f'{Decimal(ln["unit_price"]):.2f}'}
                for ln in lines
            ],
        },
    }
    return lines, snapshot, columns


def refill_invoice(db: Session, business: Business, invoice, g: dict, inv: dict):
    """AI billing: replace a draft's lines with a newer proposal for the same
    invoice (another consultant's timesheet joined a combined invoice, or a
    corrected timesheet came in). Number, dates and terms stay."""
    from app.api.invoices import update_invoice
    from app.schemas.invoice import InvoiceUpdate

    lines, snapshot, _ = _lines_and_snapshot(db, g, inv, invoice.currency, invoice.payment_terms or "custom",
                                             invoice.due_date)
    payload = InvoiceUpdate(line_items=lines, review_fields=inv["review_fields"], fill_source=snapshot,
                            po_number=inv["reference"], summary=inv["summary"])
    return update_invoice(invoice_id=invoice.id, payload=payload, db=db, business=business)


def _create(payload: CreateIn, db: Session, business: Business, ai: dict | None = None, on_created=None,
            ignore_existing: dict | None = None) -> dict:
    issue = payload.issue_date or date.today()  # noqa: DTZ011
    plan = _build(db, business, payload.document_ids, issue)
    wanted = {(str(s.customer_id), s.label) for s in payload.selections}
    created, failed = [], []
    for g in plan["groups"]:
        for inv in g["invoices"]:
            key = (g["customer_id"], inv["label"])
            if key not in wanted:
                continue
            title = f'{g["customer_name"]} · {inv["label"]}'
            existing = inv["existing_invoice"]
            skip_id = (ignore_existing or {}).get(key)
            if existing and skip_id and existing["id"] == str(skip_id):
                other = _existing_invoice(db, business.id, g["customer_id"], inv, exclude_id=skip_id)
                existing = {"id": str(other.id), "number": other.invoice_number} if other else None
            if existing:
                failed.append({"title": title, "reason": f'Already invoiced ({existing["number"]})'})
                continue
            if not inv["lines"]:
                failed.append({"title": title, "reason": "Nothing to bill"})
                continue
            currency = inv["currency"]
            rate = None
            if currency != business.currency:
                rate = payload.rates.get(currency)
                if rate is None and plan["rates"].get(currency, {}).get("rate"):
                    rate = Decimal(plan["rates"][currency]["rate"])
                if not rate or rate <= 0:
                    failed.append({"title": title, "reason": f"No {currency} exchange rate. Enter it and try again."})
                    continue
            days = inv["payment_terms_days"]
            due = issue + timedelta(days=days or 0)
            terms = TERMS.get(days, "custom") if days is not None else "on_receipt"
            lines, snapshot, columns = _lines_and_snapshot(db, g, inv, currency, terms, due)
            try:
                body = InvoiceCreate(
                    customer_id=uuid.UUID(g["customer_id"]),
                    issue_date=issue,
                    due_date=due,
                    po_number=inv["reference"],
                    summary=inv["summary"],
                    payment_terms=terms,
                    currency=currency,
                    exchange_rate=rate,
                    column_settings=columns,
                    review_fields=inv["review_fields"],
                    fill_source=snapshot,
                    line_items=lines,
                    notes=default_invoice_notes(business.email),
                )
                saved = new_invoice(body, db, business, ai=ai, on_created=(lambda i, t=title: on_created(i, t)) if on_created else None)
                created.append({"id": str(saved.id), "number": saved.invoice_number, "title": title,
                                "total": str(saved.total), "currency": saved.currency,
                                "review_count": len(inv["review_fields"])})
            except HTTPException as exc:
                db.rollback()
                failed.append({"title": title, "reason": str(exc.detail)})
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                failed.append({"title": title, "reason": str(exc)[:200]})
    return {"created": created, "failed": failed}
