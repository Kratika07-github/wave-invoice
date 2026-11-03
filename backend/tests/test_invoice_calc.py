"""Run with: python tests/test_invoice_calc.py"""
import sys
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.invoice_calc import LineInput, TaxRate, calculate_totals, discount_from, next_number  # noqa: E402

GST18 = TaxRate("gst18", D("18"))
GST5 = TaxRate("gst5", D("5"))


def test_no_tax_no_discount():
    t = calculate_totals([LineInput(D("2"), D("1500")), LineInput(D("1"), D("999.99"))])
    assert (t.subtotal, t.discount_amount, t.tax_total, t.total) == (D("3999.99"), D("0.00"), D("0.00"), D("3999.99"))


def test_tax_per_line():
    t = calculate_totals([LineInput(D("1"), D("10000"), [GST18]), LineInput(D("3"), D("100"), [GST5])])
    assert t.subtotal == D("10300.00")
    assert t.lines[0].taxes == [("gst18", D("1800.00"))]
    assert t.lines[1].taxes == [("gst5", D("15.00"))]
    assert t.tax_total == D("1815.00") and t.total == D("12115.00")


def test_multiple_taxes_on_one_line():
    t = calculate_totals([LineInput(D("1"), D("1000"), [TaxRate("cgst", D("9")), TaxRate("sgst", D("9"))])])
    assert t.tax_total == D("180.00") and t.total == D("1180.00")


def test_percent_discount_reduces_tax():
    # 10% off 10,000 = 1,000; GST 18% on 9,000 = 1,620
    t = calculate_totals([LineInput(D("1"), D("10000"), [GST18])], "percent", D("10"))
    assert t.discount_amount == D("1000.00") and t.tax_total == D("1620.00") and t.total == D("10620.00")


def test_amount_discount_split_across_lines():
    # 300 off; lines 1000 (taxed 18%) and 2000 (untaxed) -> shares 100 / 200
    t = calculate_totals([LineInput(D("1"), D("1000"), [GST18]), LineInput(D("1"), D("2000"))], "amount", D("300"))
    assert [ln.discount_share for ln in t.lines] == [D("100.00"), D("200.00")]
    assert t.tax_total == D("162.00") and t.total == D("2862.00")


def test_discount_split_rounding_adds_up():
    lines = [LineInput(D("1"), D("33.33")), LineInput(D("1"), D("33.33")), LineInput(D("1"), D("33.34"))]
    t = calculate_totals(lines, "amount", D("10"))
    assert sum(ln.discount_share for ln in t.lines) == D("10.00") and t.total == D("90.00")


def test_discount_caps():
    assert discount_from(D("500"), "amount", D("800")) == D("500.00")
    assert discount_from(D("500"), "percent", D("150")) == D("500.00")
    assert discount_from(D("0"), "percent", D("10")) == D("0.00")
    assert discount_from(D("500"), None, D("0")) == D("0.00")


def test_zero_price_lines_with_discount():
    t = calculate_totals([LineInput(D("1"), D("0")), LineInput(D("1"), D("100"), [GST18])], "amount", D("10"))
    assert t.lines[0].discount_share == D("0.00") and t.lines[1].discount_share == D("10.00")
    assert t.total == D("106.20")


def test_next_number():
    assert next_number([], "INV-") == "INV-0001"
    assert next_number(["INV-0009", "INV-0010", "INV-0003"], "INV-") == "INV-0011"
    assert next_number(["1", "2", "7"], "INV-") == "8"
    assert next_number(["INV-0001", "INV-0003"], "INV-") == "INV-0004"   # deleted draft no longer causes duplicates
    assert next_number(["A-99", "custom"], "INV-") == "A-100"
    assert next_number(["2026/12", "2026/13"], "INV-") == "2026/14"
    assert next_number(["X-9", "x-10"], "INV-") == "x-11"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
