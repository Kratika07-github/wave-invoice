"""Customer statements (Sales & Payments > Customer Statements).

GET /api/businesses/{business_id}/customers/{customer_id}/statement
    ?type=outstanding                       -> unpaid invoices right now
    ?type=activity&start=YYYY-MM-DD&end=... -> account activity in a range
GET .../statement/pdf  (same query params)  -> the same statement as a PDF

Statements are generated on the fly from invoices and payments; nothing is
stored, so a statement always reflects the latest numbers.
"""

import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core import statement_calc as sc
from app.core.statement_pdf import generate_statement_pdf
from app.db.session import get_db
from app.models.business import Business
from app.models.customer import Customer
from app.models.invoice import Invoice, InvoiceStatus
from app.models.payment import Payment
from app.schemas.statement import (
    ActivityLineOut,
    ActivitySummaryOut,
    OutstandingLineOut,
    OutstandingSummaryOut,
    StatementOut,
    StatementPartyOut,
)

router = APIRouter(
    prefix="/api/businesses/{business_id}/customers/{customer_id}/statement", tags=["customer-statements"]
)

# Drafts were never sent and cancelled invoices are void — neither belongs on
# a statement (see statement_calc.py).
_EXCLUDED = (InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED, InvoiceStatus.VOID)


def _build(
    db: Session,
    business: Business,
    customer_id: uuid.UUID,
    type: str,
    start: date | None,
    end: date | None,
) -> StatementOut:
    if type not in sc.STATEMENT_TYPES:
        raise HTTPException(status_code=400, detail="type must be 'outstanding' or 'activity'")

    customer = (
        db.query(Customer).filter(Customer.id == customer_id, Customer.business_id == business.id).first()
    )
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")

    invoices = (
        db.query(Invoice)
        .filter(
            Invoice.business_id == business.id,
            Invoice.customer_id == customer.id,
            Invoice.status.notin_(_EXCLUDED),
        )
        .all()
    )
    invoice_rows = [
        sc.InvoiceRow(
            id=inv.id,
            number=inv.invoice_number,
            issue_date=inv.issue_date,
            due_date=inv.due_date,
            total=inv.total,
            amount_paid=inv.amount_paid,
        )
        for inv in invoices
    ]

    today = date.today()
    statement = StatementOut(
        type=type,
        statement_date=today,
        business=StatementPartyOut(
            name=business.name, email=business.email, phone=business.phone, address=business.address
        ),
        customer=StatementPartyOut(
            name=customer.name,
            company=customer.company,
            email=customer.email,
            phone=customer.phone,
            address=customer.billing_address,
        ),
        customer_id=customer.id,
        amount_due=sc.ZERO,
    )

    if type == sc.TYPE_OUTSTANDING:
        result = sc.build_outstanding(invoice_rows, today)
        statement.amount_due = result.total_due
        statement.outstanding_summary = OutstandingSummaryOut(
            total_invoiced=result.total_invoiced,
            total_paid=result.total_paid,
            total_due=result.total_due,
            overdue=result.overdue,
            not_yet_due=result.not_yet_due,
        )
        statement.outstanding_lines = [
            OutstandingLineOut(
                invoice_id=ln.invoice.id,
                invoice_number=ln.invoice.number,
                issue_date=ln.invoice.issue_date,
                due_date=ln.invoice.due_date,
                total=ln.invoice.total,
                amount_paid=ln.invoice.amount_paid,
                amount_due=ln.invoice.amount_due,
                days_overdue=ln.days_overdue,
            )
            for ln in result.lines
        ]
        return statement

    # Account activity
    if start is None or end is None:
        raise HTTPException(status_code=400, detail="start and end dates are required for an activity statement")
    if start > end:
        raise HTTPException(status_code=400, detail="start date must be on or before end date")

    numbers = {inv.id: inv.invoice_number for inv in invoices}
    payments = []
    if numbers:
        payments = (
            db.query(Payment)
            .filter(Payment.business_id == business.id, Payment.invoice_id.in_(list(numbers)))
            .all()
        )
    payment_rows = [
        sc.PaymentRow(
            id=p.id,
            invoice_id=p.invoice_id,
            invoice_number=numbers[p.invoice_id],
            payment_date=p.payment_date,
            amount=p.amount,
            method=p.method.value,
        )
        for p in payments
    ]

    result = sc.build_activity(invoice_rows, payment_rows, start, end)
    statement.start = start
    statement.end = end
    statement.amount_due = result.closing_balance
    statement.activity_summary = ActivitySummaryOut(
        opening_balance=result.opening_balance,
        invoiced=result.invoiced,
        paid=result.paid,
        closing_balance=result.closing_balance,
    )
    statement.activity_lines = [
        ActivityLineOut(
            date=ln.date,
            kind=ln.kind,
            invoice_id=ln.reference_id,
            description=ln.description,
            due_date=ln.due_date,
            amount=ln.amount,
            balance=ln.balance,
        )
        for ln in result.lines
    ]
    return statement


@router.get("", response_model=StatementOut)
def get_statement(
    customer_id: uuid.UUID,
    type: str = sc.TYPE_OUTSTANDING,
    start: date | None = None,
    end: date | None = None,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> StatementOut:
    return _build(db, business, customer_id, type, start, end)


@router.get("/pdf")
def get_statement_pdf(
    customer_id: uuid.UUID,
    type: str = sc.TYPE_OUTSTANDING,
    start: date | None = None,
    end: date | None = None,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Response:
    statement = _build(db, business, customer_id, type, start, end)
    pdf = generate_statement_pdf(statement)
    safe_name = "".join(c for c in (statement.customer.company or statement.customer.name) if c.isalnum() or c in " -_").strip()
    filename = f"Statement - {safe_name or 'customer'} - {statement.statement_date.isoformat()}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )
