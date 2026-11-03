"""Pure calculation helpers for the dashboard.

Everything here works on plain Python values (dates, Decimals, tuples) so it
can be unit-tested without a database. app/api/dashboard.py does the DB
queries and hands the rows to these functions.

Interim data source: until the accounting ledger exists, the dashboard reads
straight from invoices, invoice payments, bills, bill payments and standalone
receipts. When the ledger lands, only app/api/dashboard.py's loaders need to
change — the shapes these functions return stay the same, so the frontend
won't have to.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from dateutil.relativedelta import relativedelta

ZERO = Decimal("0.00")

# India's financial year runs April -> March. Move this onto the Business
# model (a settings field) once business settings exist.
DEFAULT_FISCAL_YEAR_START_MONTH = 4

PERIOD_LAST_12_MONTHS = "last_12_months"
PERIOD_CURRENT_FISCAL_YEAR = "current_fiscal_year"
PERIOD_PREVIOUS_FISCAL_YEAR = "previous_fiscal_year"
PERIODS = (PERIOD_LAST_12_MONTHS, PERIOD_CURRENT_FISCAL_YEAR, PERIOD_PREVIOUS_FISCAL_YEAR)

COMPARE_FISCAL_YEAR = "fiscal_year"
COMPARE_FISCAL_QUARTER = "fiscal_quarter"
COMPARE_MONTH = "month"
COMPARISONS = (COMPARE_FISCAL_YEAR, COMPARE_FISCAL_QUARTER, COMPARE_MONTH)


def _q(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"))


# --------------------------------------------------------------------------
# Periods
# --------------------------------------------------------------------------


def fiscal_year_start(today: date, start_month: int = DEFAULT_FISCAL_YEAR_START_MONTH) -> date:
    """First day of the fiscal year containing `today`."""
    year = today.year if today.month >= start_month else today.year - 1
    return date(year, start_month, 1)


def period_bounds(
    period: str, today: date, start_month: int = DEFAULT_FISCAL_YEAR_START_MONTH
) -> tuple[date, date]:
    """Inclusive (start, end) dates for a named period."""
    if period == PERIOD_LAST_12_MONTHS:
        # Current month plus the 11 before it — e.g. Nov '25 .. Oct '26.
        start = date(today.year, today.month, 1) - relativedelta(months=11)
        return start, today
    fy_start = fiscal_year_start(today, start_month)
    if period == PERIOD_CURRENT_FISCAL_YEAR:
        return fy_start, fy_start + relativedelta(years=1) - timedelta(days=1)
    if period == PERIOD_PREVIOUS_FISCAL_YEAR:
        prev = fy_start - relativedelta(years=1)
        return prev, fy_start - timedelta(days=1)
    raise ValueError(f"Unknown period: {period}")


def months_between(start: date, end: date) -> list[date]:
    """First-of-month dates covering start..end inclusive."""
    months = []
    cursor = date(start.year, start.month, 1)
    while cursor <= end:
        months.append(cursor)
        cursor += relativedelta(months=1)
    return months


def comparison_bounds(
    compare_by: str, today: date, start_month: int = DEFAULT_FISCAL_YEAR_START_MONTH
) -> tuple[tuple[date, date], tuple[date, date]]:
    """((previous_start, previous_end), (current_start, current_end)).

    The current period runs to its natural end (not just to today), matching
    how a P&L for 'this fiscal year' is normally read.
    """
    if compare_by == COMPARE_FISCAL_YEAR:
        cur_start = fiscal_year_start(today, start_month)
        length = relativedelta(years=1)
    elif compare_by == COMPARE_FISCAL_QUARTER:
        fy = fiscal_year_start(today, start_month)
        months_in = (today.year - fy.year) * 12 + today.month - fy.month
        cur_start = fy + relativedelta(months=(months_in // 3) * 3)
        length = relativedelta(months=3)
    elif compare_by == COMPARE_MONTH:
        cur_start = date(today.year, today.month, 1)
        length = relativedelta(months=1)
    else:
        raise ValueError(f"Unknown comparison: {compare_by}")

    cur_end = cur_start + length - timedelta(days=1)
    prev_start = cur_start - length
    prev_end = cur_start - timedelta(days=1)
    return (prev_start, prev_end), (cur_start, cur_end)


# --------------------------------------------------------------------------
# Aggregations
# --------------------------------------------------------------------------


def sum_in_range(rows: list[tuple[date, Decimal]], start: date, end: date) -> Decimal:
    return _q(sum((amt for d, amt in rows if start <= d <= end), ZERO))


def monthly_totals(rows: list[tuple[date, Decimal]], months: list[date]) -> list[Decimal]:
    """Sums (date, amount) rows into the given month buckets. Rows outside
    the months are ignored."""
    index = {(m.year, m.month): i for i, m in enumerate(months)}
    totals = [ZERO for _ in months]
    for d, amount in rows:
        i = index.get((d.year, d.month))
        if i is not None:
            totals[i] += Decimal(amount)
    return [_q(t) for t in totals]


AGING_BUCKETS = ("coming_due", "overdue_1_30", "overdue_31_60", "overdue_61_90", "overdue_over_90")


def aging_bucket(due_date: date, today: date) -> str:
    days_late = (today - due_date).days
    if days_late <= 0:
        return "coming_due"
    if days_late <= 30:
        return "overdue_1_30"
    if days_late <= 60:
        return "overdue_31_60"
    if days_late <= 90:
        return "overdue_61_90"
    return "overdue_over_90"


def aging_summary(open_items: list[tuple[date, Decimal]], today: date) -> dict[str, Decimal]:
    """open_items: (due_date, amount_still_due). Returns a total per bucket."""
    totals = {bucket: ZERO for bucket in AGING_BUCKETS}
    for due_date, amount_due in open_items:
        if amount_due > 0:
            totals[aging_bucket(due_date, today)] += Decimal(amount_due)
    return {k: _q(v) for k, v in totals.items()}


@dataclass
class BreakdownSlice:
    label: str
    amount: Decimal
    percent: Decimal


def breakdown(rows: list[tuple[str | None, Decimal]], top_n: int = 5) -> list[BreakdownSlice]:
    """Groups (label, amount) rows, keeps the top_n largest groups and folds
    the rest into 'Other'. Missing labels become 'Uncategorized'. Percentages
    are rounded to whole numbers and adjusted so they add up to exactly 100."""
    grouped: dict[str, Decimal] = {}
    for label, amount in rows:
        if amount is None or amount <= 0:
            continue
        key = (label or "").strip() or "Uncategorized"
        grouped[key] = grouped.get(key, ZERO) + Decimal(amount)

    total = sum(grouped.values(), ZERO)
    if total <= 0:
        return []

    ordered = sorted(grouped.items(), key=lambda kv: (-kv[1], kv[0]))
    top = ordered[:top_n]
    rest = ordered[top_n:]
    if rest:
        top.append(("Other", sum((amt for _, amt in rest), ZERO)))

    # Largest-remainder rounding so the whole-number percents sum to 100.
    raw = [(label, amt, amt * 100 / total) for label, amt in top]
    floors = [int(p) for _, _, p in raw]
    shortfall = 100 - sum(floors)
    by_remainder = sorted(range(len(raw)), key=lambda i: raw[i][2] - floors[i], reverse=True)
    for i in by_remainder[:shortfall]:
        floors[i] += 1

    return [
        BreakdownSlice(label=label, amount=_q(amt), percent=Decimal(floors[i]))
        for i, (label, amt, _) in enumerate(raw)
    ]
