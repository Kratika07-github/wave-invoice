"""Pure calculations for the summary strip on the Invoices page."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

ZERO = Decimal("0.00")


@dataclass
class OpenInvoice:
    due_date: date
    amount_due: Decimal


@dataclass
class PaidInvoice:
    issue_date: date
    paid_date: date  # date of the payment that settled it in full


@dataclass
class InvoiceSummary:
    overdue: Decimal
    overdue_count: int
    due_next_30_days: Decimal
    due_next_30_days_count: int
    average_days_to_pay: int | None  # None when nothing has been paid yet


def summarise(open_invoices: list[OpenInvoice], paid: list[PaidInvoice], today: date) -> InvoiceSummary:
    """Overdue = open invoices past their due date. Due within 30 days =
    open invoices due from today through today+30. Average time to get paid
    = mean days from issue date to the final payment, over invoices fully
    paid in the last 12 months."""
    horizon = today + timedelta(days=30)
    overdue = [i for i in open_invoices if i.amount_due > 0 and i.due_date < today]
    upcoming = [i for i in open_invoices if i.amount_due > 0 and today <= i.due_date <= horizon]

    since = today - timedelta(days=365)
    durations = [max(0, (p.paid_date - p.issue_date).days) for p in paid if p.paid_date >= since]
    average = round(sum(durations) / len(durations)) if durations else None

    return InvoiceSummary(
        overdue=sum((i.amount_due for i in overdue), ZERO).quantize(Decimal("0.01")),
        overdue_count=len(overdue),
        due_next_30_days=sum((i.amount_due for i in upcoming), ZERO).quantize(Decimal("0.01")),
        due_next_30_days_count=len(upcoming),
        average_days_to_pay=average,
    )
