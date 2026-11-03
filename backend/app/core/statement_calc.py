"""Customer statement calculations (pure functions, no DB).

Two statement types, matching Wave:

* Outstanding invoices — every unpaid / partially-paid invoice the customer
  has right now, split into overdue vs not-yet-due. No date range.
* Account activity — everything that happened on the customer's account in
  a date range: an opening balance, each invoice (+) and payment (-) in date
  order with a running balance, and a closing balance.

Only invoices that were actually issued count: drafts were never sent and
cancelled invoices are void, so both are left out (along with any payments
recorded against them) — otherwise balances wouldn't add up.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

ZERO = Decimal("0.00")

TYPE_OUTSTANDING = "outstanding"
TYPE_ACTIVITY = "activity"
STATEMENT_TYPES = (TYPE_OUTSTANDING, TYPE_ACTIVITY)


def _q(v) -> Decimal:
    return Decimal(v).quantize(Decimal("0.01"))


@dataclass
class InvoiceRow:
    id: uuid.UUID
    number: str
    issue_date: date
    due_date: date
    total: Decimal
    amount_paid: Decimal

    @property
    def amount_due(self) -> Decimal:
        return _q(self.total - self.amount_paid)


@dataclass
class PaymentRow:
    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str
    payment_date: date
    amount: Decimal
    method: str


# --------------------------------------------------------------------------
# Outstanding invoices
# --------------------------------------------------------------------------


@dataclass
class OutstandingLine:
    invoice: InvoiceRow
    days_overdue: int  # 0 when not yet due

    @property
    def is_overdue(self) -> bool:
        return self.days_overdue > 0


@dataclass
class OutstandingStatement:
    lines: list[OutstandingLine]
    total_invoiced: Decimal
    total_paid: Decimal
    total_due: Decimal
    overdue: Decimal
    not_yet_due: Decimal


def build_outstanding(invoices: list[InvoiceRow], today: date) -> OutstandingStatement:
    open_invoices = [inv for inv in invoices if inv.amount_due > 0]
    open_invoices.sort(key=lambda inv: (inv.due_date, inv.number))

    lines = [OutstandingLine(inv, max(0, (today - inv.due_date).days)) for inv in open_invoices]
    overdue = sum((ln.invoice.amount_due for ln in lines if ln.is_overdue), ZERO)
    not_yet_due = sum((ln.invoice.amount_due for ln in lines if not ln.is_overdue), ZERO)

    return OutstandingStatement(
        lines=lines,
        total_invoiced=_q(sum((ln.invoice.total for ln in lines), ZERO)),
        total_paid=_q(sum((ln.invoice.amount_paid for ln in lines), ZERO)),
        total_due=_q(overdue + not_yet_due),
        overdue=_q(overdue),
        not_yet_due=_q(not_yet_due),
    )


# --------------------------------------------------------------------------
# Account activity
# --------------------------------------------------------------------------


@dataclass
class ActivityLine:
    date: date
    kind: str  # "invoice" | "payment"
    reference_id: uuid.UUID  # invoice id (for payments: the invoice paid)
    description: str
    amount: Decimal  # + for invoices, - for payments
    balance: Decimal  # running balance after this line
    due_date: date | None = None


@dataclass
class ActivityStatement:
    start: date
    end: date
    opening_balance: Decimal
    invoiced: Decimal
    paid: Decimal
    closing_balance: Decimal
    lines: list[ActivityLine] = field(default_factory=list)


_METHOD_LABELS = {
    "cash": "Cash",
    "bank_transfer": "Bank transfer",
    "card": "Card",
    "upi": "UPI",
    "other": "Other",
}


def build_activity(
    invoices: list[InvoiceRow], payments: list[PaymentRow], start: date, end: date
) -> ActivityStatement:
    if start > end:
        raise ValueError("Start date must be on or before end date")

    opening = sum((inv.total for inv in invoices if inv.issue_date < start), ZERO) - sum(
        (p.amount for p in payments if p.payment_date < start), ZERO
    )

    events: list[tuple[date, int, str, ActivityLine]] = []
    for inv in invoices:
        if start <= inv.issue_date <= end:
            line = ActivityLine(
                date=inv.issue_date,
                kind="invoice",
                reference_id=inv.id,
                description=f"Invoice {inv.number}",
                amount=_q(inv.total),
                balance=ZERO,
                due_date=inv.due_date,
            )
            # Same-day ordering: invoices before payments, then by number.
            events.append((inv.issue_date, 0, inv.number, line))
    for p in payments:
        if start <= p.payment_date <= end:
            method = _METHOD_LABELS.get(p.method, p.method)
            line = ActivityLine(
                date=p.payment_date,
                kind="payment",
                reference_id=p.invoice_id,
                description=f"Payment on invoice {p.invoice_number} ({method})",
                amount=_q(-p.amount),
                balance=ZERO,
            )
            events.append((p.payment_date, 1, p.invoice_number, line))

    events.sort(key=lambda e: (e[0], e[1], e[2]))

    balance = _q(opening)
    lines = []
    for _, _, _, line in events:
        balance = _q(balance + line.amount)
        line.balance = balance
        lines.append(line)

    invoiced = _q(sum((ln.amount for ln in lines if ln.kind == "invoice"), ZERO))
    paid = _q(-sum((ln.amount for ln in lines if ln.kind == "payment"), ZERO))
    return ActivityStatement(
        start=start,
        end=end,
        opening_balance=_q(opening),
        invoiced=invoiced,
        paid=paid,
        closing_balance=_q(opening + invoiced - paid),
        lines=lines,
    )
