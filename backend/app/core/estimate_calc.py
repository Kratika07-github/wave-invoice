from sqlalchemy.orm import Session

from app.core.invoice_calc import next_number

from app.models.estimate import Estimate

# calculate_line_total and calculate_invoice_totals are intentionally reused
# from invoice_calc.py rather than duplicated — the math (qty*price, subtotal
# minus discount) is identical for estimates and invoices. Only the sequence
# numbering differs, since estimates and invoices number independently
# (EST-0001, EST-0002... vs INV-0001, INV-0002...).


def generate_estimate_number(db: Session, business_id) -> str:
    """Next number after the highest in use (see invoice_calc.next_number) —
    no longer COUNT(*)+1, which reused numbers after a draft was deleted."""
    rows = db.query(Estimate.estimate_number).filter(Estimate.business_id == business_id).all()
    return next_number([r[0] for r in rows], "EST-")
