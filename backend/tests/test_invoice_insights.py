"""Run with: python tests/test_invoice_insights.py"""
import sys
from datetime import date
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.invoice_insights import OpenInvoice, PaidInvoice, summarise  # noqa: E402

TODAY = date(2026, 10, 27)


def test_summary():
    open_ = [
        OpenInvoice(date(2026, 10, 1), D("100")),   # overdue
        OpenInvoice(date(2026, 10, 26), D("50")),   # overdue (1 day)
        OpenInvoice(TODAY, D("10")),                # due today -> next 30
        OpenInvoice(date(2026, 11, 26), D("20")),   # day 30 -> next 30
        OpenInvoice(date(2026, 11, 27), D("999")),  # day 31 -> neither
        OpenInvoice(date(2026, 9, 1), D("0")),      # nothing due -> ignored
    ]
    paid = [
        PaidInvoice(date(2026, 9, 1), date(2026, 9, 11)),   # 10 days
        PaidInvoice(date(2026, 8, 1), date(2026, 8, 21)),   # 20 days
        PaidInvoice(date(2025, 1, 1), date(2025, 3, 1)),    # older than 12 months -> ignored
    ]
    s = summarise(open_, paid, TODAY)
    assert s.overdue == D("150.00") and s.overdue_count == 2
    assert s.due_next_30_days == D("30.00") and s.due_next_30_days_count == 2
    assert s.average_days_to_pay == 15


def test_empty():
    s = summarise([], [], TODAY)
    assert s.overdue == D("0.00") and s.average_days_to_pay is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
