"""Invoice maths and numbering. Pure functions — no DB access except the two
thin generate_* wrappers at the bottom."""

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # keeps this module importable (and testable) without SQLAlchemy
    from sqlalchemy.orm import Session

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _q(v) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------
# Totals
# --------------------------------------------------------------------------


@dataclass
class TaxRate:
    key: object  # anything that identifies the tax (e.g. the SalesTax id)
    rate: Decimal  # percent, e.g. Decimal("18")


@dataclass
class LineInput:
    quantity: Decimal
    unit_price: Decimal
    taxes: list[TaxRate] = field(default_factory=list)


@dataclass
class LineResult:
    amount: Decimal  # quantity x price, before discount and tax
    discount_share: Decimal  # part of the invoice discount allocated to this line
    taxes: list[tuple[object, Decimal]]  # (tax key, tax amount)


@dataclass
class InvoiceTotals:
    lines: list[LineResult]
    subtotal: Decimal
    discount_amount: Decimal
    tax_total: Decimal
    total: Decimal


def calculate_line_total(quantity: Decimal, unit_price: Decimal) -> Decimal:
    return _q(Decimal(quantity) * Decimal(unit_price))


def discount_from(subtotal: Decimal, discount_type: str | None, discount_value: Decimal) -> Decimal:
    """Money value of the discount, capped so the total never goes negative."""
    value = Decimal(discount_value or 0)
    if value <= 0 or subtotal <= 0:
        return ZERO
    if discount_type == "percent":
        return _q(subtotal * min(value, Decimal(100)) / 100)
    return _q(min(value, subtotal))


def calculate_totals(
    lines: list[LineInput], discount_type: str | None = None, discount_value: Decimal = ZERO
) -> InvoiceTotals:
    """Subtotal -> discount -> tax -> total, the way Wave presents it.

    The discount is spread across lines in proportion to their amounts and
    tax is charged on what's left of each line, so a discount also lowers
    the tax (as it should — you can't charge GST on money you didn't bill).
    Each line's tax is rounded to the paisa/cent; the last line absorbs any
    rounding left over from the discount split so it adds up exactly.
    """
    amounts = [calculate_line_total(ln.quantity, ln.unit_price) for ln in lines]
    subtotal = _q(sum(amounts, ZERO))
    discount = discount_from(subtotal, discount_type, discount_value)

    shares = [ZERO for _ in lines]
    if discount > 0:
        positive = [i for i, a in enumerate(amounts) if a > 0]
        allocated = ZERO
        for n, i in enumerate(positive):
            if n == len(positive) - 1:
                shares[i] = discount - allocated
            else:
                shares[i] = _q(discount * amounts[i] / subtotal)
                allocated += shares[i]

    results = []
    tax_total = ZERO
    for ln, amount, share in zip(lines, amounts, shares):
        taxable = amount - share
        line_taxes = [(t.key, _q(taxable * Decimal(t.rate) / 100)) for t in ln.taxes]
        tax_total += sum((amt for _, amt in line_taxes), ZERO)
        results.append(LineResult(amount=amount, discount_share=share, taxes=line_taxes))

    tax_total = _q(tax_total)
    return InvoiceTotals(
        lines=results,
        subtotal=subtotal,
        discount_amount=discount,
        tax_total=tax_total,
        total=_q(subtotal - discount + tax_total),
    )


def calculate_invoice_totals(line_totals: list[Decimal], discount_amount: Decimal) -> tuple[Decimal, Decimal]:
    """Legacy helper (estimates, bills, recurring): (subtotal, total) with a
    fixed-amount discount and no tax."""
    subtotal = _q(sum(line_totals, ZERO))
    total = subtotal - discount_from(subtotal, "amount", discount_amount)
    return subtotal, _q(total)


# --------------------------------------------------------------------------
# Numbering
# --------------------------------------------------------------------------

_TRAILING_DIGITS = re.compile(r"^(.*?)(\d+)$")


def next_number(existing: list[str], default_prefix: str, width: int = 4) -> str:
    """Next document number after the highest one in use, keeping its prefix
    and zero-padding: ["INV-0009", "INV-0010"] -> "INV-0011", ["7"] -> "8".

    Replaces the old COUNT(*)+1 approach, which reused numbers after a draft
    was deleted. Skips anything already taken (case-insensitive)."""
    taken = {e.strip().lower() for e in existing if e}
    best: tuple[int, str, int] | None = None
    for raw in existing:
        m = _TRAILING_DIGITS.match((raw or "").strip())
        if m:
            num = int(m.group(2))
            if best is None or num > best[0]:
                best = (num, m.group(1), len(m.group(2)))

    if best is None:
        num, prefix, w = 0, default_prefix, width
    else:
        num, prefix, w = best

    while True:
        num += 1
        candidate = f"{prefix}{num:0{w}d}"
        if candidate.lower() not in taken:
            return candidate


def generate_invoice_number(db: "Session", business_id) -> str:
    from app.models.invoice import Invoice

    # Archived invoices keep their numbers (they can be restored).
    rows = (db.query(Invoice.invoice_number).filter(Invoice.business_id == business_id)
            .execution_options(include_archived=True).all())
    return next_number([r[0] for r in rows], "INV-")
