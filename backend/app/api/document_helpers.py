"""Line-item, tax and currency logic shared by invoices and estimates.

Both documents have the same shape — lines with a name, description,
quantity, price and tax snapshots; a discount; a currency and exchange rate —
so the code that builds and totals them lives here once.
"""

import uuid
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.invoice_calc import LineInput, TaxRate, calculate_totals
from app.models.business import Business
from app.models.sales_tax import SalesTax


def resolve_taxes(db: Session, business_id: uuid.UUID, items) -> dict:
    """Map of tax id -> SalesTax for every tax referenced by the lines."""
    ids = {tid for item in items for tid in item.tax_ids}
    if not ids:
        return {}
    taxes = db.query(SalesTax).filter(SalesTax.business_id == business_id, SalesTax.id.in_(ids)).all()
    found = {t.id: t for t in taxes}
    if len(found) != len(ids):
        raise HTTPException(status_code=400, detail="One or more selected taxes don't exist for this business")
    return found


def resolve_currency(business: Business, currency: str | None, rate: Decimal | None) -> tuple[str, Decimal]:
    code = currency or business.currency or "INR"
    if code == (business.currency or "INR"):
        return code, Decimal("1")
    if rate is None:
        raise HTTPException(
            status_code=400,
            detail=f"Enter an exchange rate: how much 1 {code} is worth in {business.currency}",
        )
    return code, rate


def build_lines(items, taxes_by_id: dict, line_cls, tax_cls) -> list:
    """New line rows (of line_cls) with tax snapshots (tax_cls). Amounts are
    filled in by recalculate()."""
    lines = []
    for idx, item in enumerate(items):
        line = line_cls(
            product_service_id=item.product_service_id,
            name=(item.name or "").strip() or None,
            description=item.description.strip(),
            quantity=item.quantity,
            unit_price=item.unit_price,
            unit=getattr(item, "unit", None),
            line_total=Decimal("0"),
            sort_order=idx,
        )
        seen = set()
        for tid in item.tax_ids:
            if tid in seen:
                continue
            seen.add(tid)
            t = taxes_by_id[tid]
            line.taxes.append(
                tax_cls(
                    sales_tax_id=t.id,
                    name=t.name,
                    abbreviation=t.abbreviation,
                    tax_number=t.tax_number if t.show_tax_number else None,
                    rate=t.rate,
                    amount=Decimal("0"),
                )
            )
        lines.append(line)
    return lines


def copy_lines(source_lines, line_cls, tax_cls) -> list:
    """Copies lines (with their tax snapshots) onto another document type —
    used by duplicate and estimate -> invoice conversion."""
    out = []
    for li in source_lines:
        copy = line_cls(
            product_service_id=li.product_service_id,
            name=li.name,
            description=li.description,
            quantity=li.quantity,
            unit_price=li.unit_price,
            unit=getattr(li, "unit", None),
            line_total=li.line_total,
            sort_order=li.sort_order,
        )
        for t in li.taxes:
            copy.taxes.append(
                tax_cls(
                    sales_tax_id=t.sales_tax_id,
                    name=t.name,
                    abbreviation=t.abbreviation,
                    tax_number=t.tax_number,
                    rate=t.rate,
                    amount=t.amount,
                )
            )
        out.append(copy)
    return out


def recalculate(doc) -> None:
    """Recomputes every line amount, tax amount and the document totals from
    its lines, tax snapshots and discount settings."""
    lines = list(doc.line_items)
    totals = calculate_totals(
        [
            LineInput(li.quantity, li.unit_price, [TaxRate(i, t.rate) for i, t in enumerate(li.taxes)])
            for li in lines
        ],
        doc.discount_type,
        doc.discount_value or Decimal("0"),
    )
    for li, result in zip(lines, totals.lines):
        li.line_total = result.amount
        for idx, amount in result.taxes:
            li.taxes[idx].amount = amount
    doc.subtotal = totals.subtotal
    doc.discount_amount = totals.discount_amount
    doc.tax_total = totals.tax_total
    doc.total = totals.total


def apply_discount_update(doc, data: dict) -> None:
    """Applies discount fields from a PATCH payload (exclude_unset dict)."""
    if "discount_type" in data or "discount_value" in data:
        dtype = data["discount_type"] if "discount_type" in data else doc.discount_type
        dvalue = data.get("discount_value")
        if dtype is None:
            doc.discount_type, doc.discount_value = None, Decimal("0")
        else:
            doc.discount_type = dtype
            doc.discount_value = dvalue if dvalue is not None else doc.discount_value
    elif data.get("discount_amount") is not None:  # older clients: fixed amount
        amount = data["discount_amount"]
        doc.discount_type = "amount" if amount > 0 else None
        doc.discount_value = amount


def tax_breakdown(doc) -> list[dict]:
    """Tax totals grouped by tax (name + rate), for the totals block."""
    groups: dict[tuple, dict] = {}
    for li in doc.line_items:
        for t in li.taxes:
            key = (t.sales_tax_id, t.name, t.rate)
            g = groups.setdefault(
                key,
                {
                    "sales_tax_id": t.sales_tax_id,
                    "name": t.name,
                    "abbreviation": t.abbreviation,
                    "rate": t.rate,
                    "tax_number": t.tax_number,
                    "amount": Decimal("0.00"),
                },
            )
            g["amount"] += t.amount
    return list(groups.values())
