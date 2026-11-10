"""Has this billing period already been invoiced? Used by "From documents"
and "Bill from Timesheets" so the same hours aren't billed twice."""

from __future__ import annotations

import re
import uuid
from contextlib import contextmanager
from datetime import date

from sqlalchemy.orm import Session

from app.models.invoice import Invoice, InvoiceStatus


@contextmanager
def business_billing_lock(business_id: uuid.UUID):
    """One invoice-creating pass per business at a time (Bill from Timesheets
    and AI billing), across requests and processes: a Postgres advisory lock
    on its own connection, held until the block ends."""
    from sqlalchemy import text

    from app.db.session import engine

    key = business_id.int & 0x7FFFFFFFFFFFFFFF
    conn = engine.connect()
    try:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": key})
        conn.commit()
        yield
    finally:
        try:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
            conn.commit()
        finally:
            conn.close()


# an overtime line: "Overtime – X" (older invoices) or "X — overtime"
_OT = re.compile(r"^overtime\s*[–—-]\s*|\s*[–—-]\s*overtime$", re.IGNORECASE)


def person_of(name: str) -> str:
    """The consultant a line is for: "X — overtime" and "Overtime – X" are both X."""
    return _OT.sub("", str(name or "")).strip()


def _people(names) -> set[str]:
    """Consultant names on the lines (an overtime line counts as its person)."""
    return {" ".join(person_of(n).lower().split()) for n in names if str(n or "").strip()}


def overlapping_invoice(db: Session, business_id: uuid.UUID, customer_id: uuid.UUID | str, label: str,
                        period_start: str | None, period_end: str | None,
                        line_names: list[str] | None = None,
                        exclude_id: uuid.UUID | None = None) -> Invoice | None:
    """A non-cancelled invoice for this customer, filled from documents, whose
    billing period overlaps this one and that bills the same consultant / PO
    (same proposal label, or a consultant name on both)."""
    if not period_end:
        return None
    try:
        start, end = date.fromisoformat(period_start or period_end), date.fromisoformat(period_end)
    except ValueError:
        return None
    people = _people(line_names or [])
    q = db.query(Invoice).filter(
        Invoice.business_id == business_id,
        Invoice.customer_id == (customer_id if isinstance(customer_id, uuid.UUID) else uuid.UUID(customer_id)),
        Invoice.status != InvoiceStatus.CANCELLED,
        Invoice.fill_source["period_end"].astext.isnot(None),
    )
    if exclude_id is not None:
        q = q.filter(Invoice.id != exclude_id)
    for inv in q.order_by(Invoice.created_at).all():
        src = inv.fill_source or {}
        try:
            e = date.fromisoformat(src["period_end"])
            s = date.fromisoformat(src.get("period_start") or src["period_end"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (s <= end and start <= e):
            continue
        same_label = src.get("proposal_label") == label
        theirs = _people(ln.get("name") for ln in ((src.get("values") or {}).get("lines") or []) if isinstance(ln, dict))
        theirs |= _people(li.name for li in inv.line_items)
        if same_label or (people and people & theirs):
            return inv
    return None
