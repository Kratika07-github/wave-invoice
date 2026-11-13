"""Dashboard ("Insights for you") endpoints. All money is in the business's
home currency (invoices in other currencies are converted with their exchange rate).

Interim data source — read directly from documents until the accounting
ledger exists:
  * Income   = invoices that are not draft/cancelled, dated by issue date
  * Expenses = bills that are not draft/cancelled (by issue date)
               + standalone receipts with an amount (not attached to a bill)
  * Inflow   = invoice payments, by payment date
  * Outflow  = bill payments, by payment date + standalone receipts
  * Overdue / aging = open invoices and bills by due date (computed from
    dates, not from the stored 'overdue' status, which only updates when
    the reminders job runs)

When the ledger is built, swap the _load_* helpers below to read journal
lines instead. Response shapes stay the same.
"""

import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core import dashboard_calc as calc
from app.db.session import get_db
from app.models.bill import Bill, BillStatus
from app.models.bill_payment import BillPayment
from app.models.business import Business
from app.models.customer import Customer
from app.models.invoice import Invoice, InvoiceStatus
from app.models.payment import Payment
from app.models.receipt import Receipt
from app.models.vendor import Vendor
from app.schemas.dashboard import (
    AgingOut,
    CashFlowMonthOut,
    CashFlowOut,
    ExpensesBreakdownOut,
    ExpenseSliceOut,
    NetIncomeOut,
    NetIncomePeriodOut,
    OverdueItemOut,
    OverdueOut,
    PayableOwingOut,
    ProfitLossMonthOut,
    ProfitLossOut,
)

router = APIRouter(prefix="/api/businesses/{business_id}/dashboard", tags=["dashboard"])

_EXCLUDED_INVOICE_STATUSES = (InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED, InvoiceStatus.VOID)
_EXCLUDED_BILL_STATUSES = (BillStatus.DRAFT, BillStatus.CANCELLED)
_OPEN_INVOICE_STATUSES = (
    InvoiceStatus.SENT,
    InvoiceStatus.VIEWED,
    InvoiceStatus.PARTIALLY_PAID,
    InvoiceStatus.OVERDUE,
)
_OPEN_BILL_STATUSES = (BillStatus.UNPAID, BillStatus.PARTIALLY_PAID, BillStatus.OVERDUE)


def _check(value: str, allowed: tuple[str, ...], name: str) -> str:
    if value not in allowed:
        raise HTTPException(status_code=400, detail=f"{name} must be one of: {', '.join(allowed)}")
    return value


# --------------------------------------------------------------------------
# Loaders — the only part that changes when the ledger arrives
# --------------------------------------------------------------------------


def _load_income(db: Session, business_id: uuid.UUID, start: date, end: date) -> list[tuple[date, Decimal]]:
    rows = (
        db.query(Invoice.issue_date, Invoice.total, Invoice.exchange_rate)
        .filter(
            Invoice.business_id == business_id,
            Invoice.status.notin_(_EXCLUDED_INVOICE_STATUSES),
            Invoice.issue_date >= start,
            Invoice.issue_date <= end,
        )
        .all()
    )
    # Foreign-currency invoices are converted to the business's home currency.
    return [(d, _base(t, r)) for d, t, r in rows]


def _base(amount, rate) -> Decimal:
    return (Decimal(amount) * Decimal(rate or 1)).quantize(Decimal("0.01"))


def _load_standalone_receipts(
    db: Session, business_id: uuid.UUID, start: date, end: date
) -> list[tuple[date, Decimal, str | None]]:
    rows = (
        db.query(Receipt.receipt_date, Receipt.uploaded_at, Receipt.amount, Receipt.vendor_name)
        .filter(
            Receipt.business_id == business_id,
            Receipt.bill_id.is_(None),
            Receipt.amount.isnot(None),
        )
        .all()
    )
    out = []
    for receipt_date, uploaded_at, amount, vendor_name in rows:
        d = receipt_date or uploaded_at.date()
        if start <= d <= end:
            out.append((d, Decimal(amount), vendor_name))
    return out


def _load_expenses(
    db: Session, business_id: uuid.UUID, start: date, end: date
) -> list[tuple[date, Decimal, str | None]]:
    """(date, amount, vendor label) for bills + standalone receipts."""
    bill_rows = (
        db.query(Bill.issue_date, Bill.total, Vendor.name, Vendor.company)
        .join(Vendor, Vendor.id == Bill.vendor_id)
        .filter(
            Bill.business_id == business_id,
            Bill.status.notin_(_EXCLUDED_BILL_STATUSES),
            Bill.issue_date >= start,
            Bill.issue_date <= end,
        )
        .all()
    )
    out = [(d, Decimal(total), company or name) for d, total, name, company in bill_rows]
    out.extend(_load_standalone_receipts(db, business_id, start, end))
    return out


def _load_inflow(db: Session, business_id: uuid.UUID, start: date, end: date) -> list[tuple[date, Decimal]]:
    rows = (
        db.query(Payment.payment_date, Payment.amount, Invoice.exchange_rate)
        .join(Invoice, Invoice.id == Payment.invoice_id)
        .filter(Payment.business_id == business_id, Payment.payment_date >= start, Payment.payment_date <= end)
        .all()
    )
    return [(d, _base(a, r)) for d, a, r in rows]


def _load_outflow(db: Session, business_id: uuid.UUID, start: date, end: date) -> list[tuple[date, Decimal]]:
    rows = (
        db.query(BillPayment.payment_date, BillPayment.amount)
        .filter(
            BillPayment.business_id == business_id,
            BillPayment.payment_date >= start,
            BillPayment.payment_date <= end,
        )
        .all()
    )
    out = [(d, Decimal(a)) for d, a in rows]
    out.extend((d, amt) for d, amt, _ in _load_standalone_receipts(db, business_id, start, end))
    return out


def _open_invoices(db: Session, business_id: uuid.UUID):
    return (
        db.query(Invoice, Customer.name, Customer.company)
        .join(Customer, Customer.id == Invoice.customer_id)
        .filter(Invoice.business_id == business_id, Invoice.status.in_(_OPEN_INVOICE_STATUSES))
        .all()
    )


def _open_bills(db: Session, business_id: uuid.UUID):
    return (
        db.query(Bill, Vendor.name, Vendor.company)
        .join(Vendor, Vendor.id == Bill.vendor_id)
        .filter(Bill.business_id == business_id, Bill.status.in_(_OPEN_BILL_STATUSES))
        .all()
    )


# --------------------------------------------------------------------------
# Endpoints
# --------------------------------------------------------------------------


@router.get("/overdue", response_model=OverdueOut)
def overdue(
    limit: int = Query(default=5, ge=1, le=50),
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> OverdueOut:
    today = date.today()

    invoices = []
    for inv, name, company in _open_invoices(db, business.id):
        if inv.due_date < today and inv.amount_due > 0:
            invoices.append(
                OverdueItemOut(
                    id=inv.id,
                    kind="invoice",
                    number=inv.invoice_number,
                    contact_name=company or name,
                    due_date=inv.due_date,
                    days_overdue=(today - inv.due_date).days,
                    amount_due=_base(inv.amount_due, inv.exchange_rate),
                )
            )

    bills = []
    for bill, name, company in _open_bills(db, business.id):
        if bill.due_date < today and bill.amount_due > 0:
            bills.append(
                OverdueItemOut(
                    id=bill.id,
                    kind="bill",
                    number=bill.bill_number,
                    contact_name=company or name,
                    due_date=bill.due_date,
                    days_overdue=(today - bill.due_date).days,
                    amount_due=bill.amount_due,
                )
            )

    invoices.sort(key=lambda i: i.days_overdue, reverse=True)
    bills.sort(key=lambda b: b.days_overdue, reverse=True)
    return OverdueOut(
        invoices=invoices[:limit],
        bills=bills[:limit],
        invoice_count=len(invoices),
        bill_count=len(bills),
        invoice_total=sum((i.amount_due for i in invoices), calc.ZERO),
        bill_total=sum((b.amount_due for b in bills), calc.ZERO),
    )


@router.get("/cash-flow", response_model=CashFlowOut)
def cash_flow(
    period: str = calc.PERIOD_LAST_12_MONTHS,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> CashFlowOut:
    _check(period, calc.PERIODS, "period")
    start, end = calc.period_bounds(period, date.today())
    months = calc.months_between(start, end)

    inflow = calc.monthly_totals(_load_inflow(db, business.id, start, end), months)
    outflow = calc.monthly_totals(_load_outflow(db, business.id, start, end), months)

    return CashFlowOut(
        period=period,
        start=start,
        end=end,
        months=[
            CashFlowMonthOut(month=m, inflow=i, outflow=o, net=i - o)
            for m, i, o in zip(months, inflow, outflow)
        ],
        total_inflow=sum(inflow, calc.ZERO),
        total_outflow=sum(outflow, calc.ZERO),
        has_data=any(v > 0 for v in inflow + outflow),
    )


@router.get("/profit-loss", response_model=ProfitLossOut)
def profit_loss(
    period: str = calc.PERIOD_LAST_12_MONTHS,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> ProfitLossOut:
    _check(period, calc.PERIODS, "period")
    start, end = calc.period_bounds(period, date.today())
    months = calc.months_between(start, end)

    income = calc.monthly_totals(_load_income(db, business.id, start, end), months)
    expenses = calc.monthly_totals(
        [(d, amt) for d, amt, _ in _load_expenses(db, business.id, start, end)], months
    )

    return ProfitLossOut(
        period=period,
        start=start,
        end=end,
        months=[ProfitLossMonthOut(month=m, income=i, expenses=e) for m, i, e in zip(months, income, expenses)],
        total_income=sum(income, calc.ZERO),
        total_expenses=sum(expenses, calc.ZERO),
        has_data=any(v > 0 for v in income + expenses),
    )


@router.get("/expenses-breakdown", response_model=ExpensesBreakdownOut)
def expenses_breakdown(
    period: str = calc.PERIOD_CURRENT_FISCAL_YEAR,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> ExpensesBreakdownOut:
    _check(period, calc.PERIODS, "period")
    start, end = calc.period_bounds(period, date.today())

    rows = [(label, amt) for _, amt, label in _load_expenses(db, business.id, start, end)]
    slices = calc.breakdown(rows)

    return ExpensesBreakdownOut(
        period=period,
        start=start,
        end=end,
        group_by="vendor",
        slices=[ExpenseSliceOut(label=s.label, amount=s.amount, percent=s.percent) for s in slices],
        total=sum((s.amount for s in slices), calc.ZERO),
        has_data=bool(slices),
    )


@router.get("/net-income", response_model=NetIncomeOut)
def net_income(
    compare_by: str = calc.COMPARE_FISCAL_YEAR,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> NetIncomeOut:
    _check(compare_by, calc.COMPARISONS, "compare_by")
    (prev_start, prev_end), (cur_start, cur_end) = calc.comparison_bounds(compare_by, date.today())

    income_rows = _load_income(db, business.id, prev_start, cur_end)
    expense_rows = [(d, amt) for d, amt, _ in _load_expenses(db, business.id, prev_start, cur_end)]

    def summarise(start: date, end: date) -> NetIncomePeriodOut:
        income = calc.sum_in_range(income_rows, start, end)
        expenses = calc.sum_in_range(expense_rows, start, end)
        return NetIncomePeriodOut(
            start=start, end=end, income=income, expenses=expenses, net_income=income - expenses
        )

    previous = summarise(prev_start, prev_end)
    current = summarise(cur_start, cur_end)
    return NetIncomeOut(
        compare_by=compare_by,
        previous=previous,
        current=current,
        has_data=any(v > 0 for v in (previous.income, previous.expenses, current.income, current.expenses)),
    )


@router.get("/payable-owing", response_model=PayableOwingOut)
def payable_owing(
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> PayableOwingOut:
    today = date.today()
    receivable = calc.aging_summary(
        [(inv.due_date, _base(inv.amount_due, inv.exchange_rate)) for inv, _, _ in _open_invoices(db, business.id)],
        today,
    )
    payable = calc.aging_summary([(b.due_date, b.amount_due) for b, _, _ in _open_bills(db, business.id)], today)
    return PayableOwingOut(invoices_payable_to_you=AgingOut(**receivable), bills_you_owe=AgingOut(**payable))
