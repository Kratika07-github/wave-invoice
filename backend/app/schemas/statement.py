import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class StatementPartyOut(BaseModel):
    name: str
    company: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None


class OutstandingLineOut(BaseModel):
    invoice_id: uuid.UUID
    invoice_number: str
    issue_date: date
    due_date: date
    total: Decimal
    amount_paid: Decimal
    amount_due: Decimal
    days_overdue: int


class OutstandingSummaryOut(BaseModel):
    total_invoiced: Decimal
    total_paid: Decimal
    total_due: Decimal
    overdue: Decimal
    not_yet_due: Decimal


class ActivityLineOut(BaseModel):
    date: date
    kind: str  # "invoice" | "payment"
    invoice_id: uuid.UUID
    description: str
    due_date: date | None = None
    amount: Decimal
    balance: Decimal


class ActivitySummaryOut(BaseModel):
    opening_balance: Decimal
    invoiced: Decimal
    paid: Decimal
    closing_balance: Decimal


class StatementOut(BaseModel):
    type: str  # "outstanding" | "activity"
    statement_date: date
    start: date | None = None  # activity only
    end: date | None = None  # activity only
    business: StatementPartyOut
    customer: StatementPartyOut
    customer_id: uuid.UUID
    amount_due: Decimal  # the headline number on the statement

    outstanding_lines: list[OutstandingLineOut] = []
    outstanding_summary: OutstandingSummaryOut | None = None

    activity_lines: list[ActivityLineOut] = []
    activity_summary: ActivitySummaryOut | None = None
