import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class OverdueItemOut(BaseModel):
    id: uuid.UUID
    kind: str  # "invoice" | "bill"
    number: str
    contact_name: str
    due_date: date
    days_overdue: int
    amount_due: Decimal


class OverdueOut(BaseModel):
    invoices: list[OverdueItemOut]
    bills: list[OverdueItemOut]
    invoice_count: int
    bill_count: int
    invoice_total: Decimal
    bill_total: Decimal


class CashFlowMonthOut(BaseModel):
    month: date  # first day of the month
    inflow: Decimal
    outflow: Decimal
    net: Decimal


class CashFlowOut(BaseModel):
    period: str
    start: date
    end: date
    months: list[CashFlowMonthOut]
    total_inflow: Decimal
    total_outflow: Decimal
    has_data: bool


class ProfitLossMonthOut(BaseModel):
    month: date
    income: Decimal
    expenses: Decimal


class ProfitLossOut(BaseModel):
    period: str
    start: date
    end: date
    months: list[ProfitLossMonthOut]
    total_income: Decimal
    total_expenses: Decimal
    has_data: bool


class ExpenseSliceOut(BaseModel):
    label: str
    amount: Decimal
    percent: Decimal


class ExpensesBreakdownOut(BaseModel):
    period: str
    start: date
    end: date
    group_by: str  # "vendor" until expense categories exist
    slices: list[ExpenseSliceOut]
    total: Decimal
    has_data: bool


class NetIncomePeriodOut(BaseModel):
    start: date
    end: date
    income: Decimal
    expenses: Decimal
    net_income: Decimal


class NetIncomeOut(BaseModel):
    compare_by: str
    previous: NetIncomePeriodOut
    current: NetIncomePeriodOut
    has_data: bool


class AgingOut(BaseModel):
    coming_due: Decimal
    overdue_1_30: Decimal
    overdue_31_60: Decimal
    overdue_61_90: Decimal
    overdue_over_90: Decimal


class PayableOwingOut(BaseModel):
    invoices_payable_to_you: AgingOut
    bills_you_owe: AgingOut
