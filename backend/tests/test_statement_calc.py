"""Run with: python tests/test_statement_calc.py"""
import sys
import uuid
from datetime import date
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import statement_calc as sc  # noqa: E402

TODAY = date(2026, 10, 27)


def inv(num, issued, due, total, paid="0"):
    return sc.InvoiceRow(uuid.uuid4(), num, issued, due, D(total), D(paid))


def pay(invoice, d, amount, method="upi"):
    return sc.PaymentRow(uuid.uuid4(), invoice.id, invoice.number, d, D(amount), method)


A = inv("INV-0001", date(2026, 8, 1), date(2026, 8, 31), "50000", "50000")   # fully paid
B = inv("INV-0002", date(2026, 9, 1), date(2026, 9, 30), "30000", "10000")   # partial, overdue 27d
C = inv("INV-0003", date(2026, 10, 10), date(2026, 11, 9), "20000")          # not yet due
D_ = inv("INV-0004", date(2026, 10, 1), TODAY, "5000")                       # due today -> not overdue


def test_outstanding():
    st = sc.build_outstanding([A, B, C, D_], TODAY)
    assert [ln.invoice.number for ln in st.lines] == ["INV-0002", "INV-0004", "INV-0003"]
    assert st.lines[0].days_overdue == 27 and st.lines[1].days_overdue == 0
    assert st.overdue == D("20000.00")
    assert st.not_yet_due == D("25000.00")
    assert st.total_due == D("45000.00")
    assert sc.build_outstanding([A], TODAY).lines == []


def test_activity():
    payments = [pay(A, date(2026, 8, 20), "50000"), pay(B, date(2026, 10, 5), "10000", "bank_transfer")]
    st = sc.build_activity([A, B, C, D_], payments, date(2026, 9, 1), date(2026, 10, 31))
    # Before Sep 1: invoiced 50000, paid 50000 -> opening 0
    assert st.opening_balance == D("0.00")
    assert [ln.description for ln in st.lines] == [
        "Invoice INV-0002",
        "Invoice INV-0004",
        "Payment on invoice INV-0002 (Bank transfer)",
        "Invoice INV-0003",
    ]
    assert [ln.balance for ln in st.lines] == [D("30000.00"), D("35000.00"), D("25000.00"), D("45000.00")]
    assert st.invoiced == D("55000.00") and st.paid == D("10000.00")
    assert st.closing_balance == D("45000.00")


def test_activity_opening_balance_and_same_day_order():
    payments = [pay(A, date(2026, 8, 1), "20000")]
    st = sc.build_activity([A], payments, date(2026, 8, 1), date(2026, 8, 1))
    assert st.lines[0].kind == "invoice" and st.lines[1].kind == "payment"
    assert st.closing_balance == D("30000.00")
    later = sc.build_activity([A], payments, date(2026, 9, 1), date(2026, 9, 30))
    assert later.opening_balance == D("30000.00") and later.lines == [] and later.closing_balance == D("30000.00")


def test_bad_range():
    try:
        sc.build_activity([], [], date(2026, 2, 1), date(2026, 1, 1))
        raise AssertionError("expected ValueError")
    except ValueError:
        pass


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
