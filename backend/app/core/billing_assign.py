"""File month-end timesheets under the right customer (database side of
app/core/billing_match.py). Used by the extraction pipeline and by the
"Bill from timesheets" routes."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.billing_match import match_customer
from app.core.invoice_fill import SourceDoc
from app.models.customer import Customer
from app.models.customer_document import CustomerDocument


def source_doc(d: CustomerDocument) -> SourceDoc:
    return SourceDoc(id=str(d.id), doc_type=d.doc_type, uploaded_at=d.uploaded_at,
                     values=d.extracted_data or {}, confidence=d.field_confidence or {})


def reference_docs(db: Session, business_id: uuid.UUID) -> dict[str, list[SourceDoc]]:
    """Every customer's extracted MSA / PO / SOW / rate card (not timesheets)."""
    out: dict[str, list[SourceDoc]] = {}
    rows = (
        db.query(CustomerDocument)
        .filter(
            CustomerDocument.business_id == business_id,
            CustomerDocument.customer_id.isnot(None),
            CustomerDocument.status == "extracted",
            CustomerDocument.doc_type != "timesheet",
        )
        .all()
    )
    for d in rows:
        out.setdefault(str(d.customer_id), []).append(source_doc(d))
    return out


def suggest_customer(db: Session, doc: CustomerDocument) -> tuple[str | None, list[str]]:
    customers = {
        str(c.id): [x for x in (c.company, c.name) if x]
        for c in db.query(Customer).filter(Customer.business_id == doc.business_id, Customer.archived_at.is_(None))
    }
    return match_customer(doc.extracted_data or {}, customers, reference_docs(db, doc.business_id))


def auto_assign(db: Session, doc: CustomerDocument) -> None:
    """After extraction: file an unassigned timesheet under its customer when
    exactly one customer fits. Otherwise the user picks one."""
    if doc.customer_id is not None or not doc.extracted_data:
        return
    chosen, _ = suggest_customer(db, doc)
    if chosen:
        doc.customer_id = uuid.UUID(chosen)
        db.commit()
