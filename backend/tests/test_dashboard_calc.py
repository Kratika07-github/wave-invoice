"""Run with: python -m pytest tests/  (or: python tests/test_dashboard_calc.py)"""
import sys
from datetime import date
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import dashboard_calc as c  # noqa: E402

TODAY = date(2026, 10, 27)


def test_fiscal_year_start():
    assert c.fiscal_year_start(TODAY) == date(2026, 4, 1)
    assert c.fiscal_year_start(date(2026, 2, 10)) == date(2025, 4, 1)
    assert c.fiscal_year_start(date(2026, 4, 1)) == date(2026, 4, 1)


def test_period_bounds():
    assert c.period_bounds(c.PERIOD_LAST_12_MONTHS, TODAY) == (date(2025, 11, 1), TODAY)
    assert c.period_bounds(c.PERIOD_CURRENT_FISCAL_YEAR, TODAY) == (date(2026, 4, 1), date(2027, 3, 31))
    assert c.period_bounds(c.PERIOD_PREVIOUS_FISCAL_YEAR, TODAY) == (date(2025, 4, 1), date(2026, 3, 31))
    assert len(c.months_between(*c.period_bounds(c.PERIOD_LAST_12_MONTHS, TODAY))) == 12
    assert len(c.months_between(*c.period_bounds(c.PERIOD_CURRENT_FISCAL_YEAR, TODAY))) == 12


def test_comparison_bounds():
    prev, cur = c.comparison_bounds(c.COMPARE_FISCAL_YEAR, TODAY)
    assert cur == (date(2026, 4, 1), date(2027, 3, 31)) and prev == (date(2025, 4, 1), date(2026, 3, 31))
    prev, cur = c.comparison_bounds(c.COMPARE_FISCAL_QUARTER, TODAY)  # Q3 of FY = Oct-Dec
    assert cur == (date(2026, 10, 1), date(2026, 12, 31)) and prev == (date(2026, 7, 1), date(2026, 9, 30))
    prev, cur = c.comparison_bounds(c.COMPARE_FISCAL_QUARTER, date(2026, 2, 5))  # Q4 = Jan-Mar
    assert cur == (date(2026, 1, 1), date(2026, 3, 31))
    prev, cur = c.comparison_bounds(c.COMPARE_MONTH, date(2026, 3, 31))
    assert cur == (date(2026, 3, 1), date(2026, 3, 31)) and prev == (date(2026, 2, 1), date(2026, 2, 28))


def test_monthly_totals_and_sum():
    months = c.months_between(date(2026, 8, 1), date(2026, 10, 27))
    rows = [(date(2026, 8, 5), D("100")), (date(2026, 8, 31), D("50.5")), (date(2026, 10, 1), D("20")),
            (date(2026, 7, 31), D("999"))]
    assert c.monthly_totals(rows, months) == [D("150.50"), D("0.00"), D("20.00")]
    assert c.sum_in_range(rows, date(2026, 8, 1), date(2026, 8, 31)) == D("150.50")


def test_aging():
    items = [(date(2026, 11, 5), D("100")),   # coming due
             (TODAY, D("10")),                # due today -> coming due
             (date(2026, 10, 26), D("1")),    # 1 day late
             (date(2026, 9, 27), D("2")),     # 30 days
             (date(2026, 9, 26), D("3")),     # 31 days
             (date(2026, 7, 29), D("4")),     # 90 days
             (date(2026, 7, 28), D("5")),     # 91 days
             (date(2026, 1, 1), D("0"))]      # fully paid -> ignored
    a = c.aging_summary(items, TODAY)
    assert a == {"coming_due": D("110.00"), "overdue_1_30": D("3.00"), "overdue_31_60": D("3.00"),
                 "overdue_61_90": D("4.00"), "overdue_over_90": D("5.00")}


def test_breakdown():
    rows = [("A", D("50")), ("B", D("20")), ("C", D("10")), ("D", D("8")), ("E", D("6")),
            ("F", D("4")), (None, D("2")), ("", D("0")), ("A", D("0"))]
    s = c.breakdown(rows)
    assert [x.label for x in s] == ["A", "B", "C", "D", "E", "Other"]
    assert sum(x.percent for x in s) == 100
    assert s[-1].amount == D("6.00")  # F + Uncategorized
    thirds = c.breakdown([("x", D("1")), ("y", D("1")), ("z", D("1"))])
    assert sum(x.percent for x in thirds) == 100
    assert c.breakdown([]) == []


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
