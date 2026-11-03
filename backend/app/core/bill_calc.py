
from sqlalchemy.orm import Session

from app.core.invoice_calc import next_number

from app.models.bill import Bill

# Reuses calculate_line_total / calculate_invoice_totals from invoice_calc.py
# rather than duplicating — the arithmetic (qty*price, subtotal minus
# discount) is identical for bills and invoices. Only numbering differs.


def generate_bill_number(db: Session, business_id) -> str:
    """Next number after the highest in use (see invoice_calc.next_number) —
    no longer COUNT(*)+1, which reused numbers after a draft was deleted."""
    rows = db.query(Bill.bill_number).filter(Bill.business_id == business_id).all()
    return next_number([r[0] for r in rows], "BILL-")
