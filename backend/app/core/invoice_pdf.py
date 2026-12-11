import io
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

# The built-in PDF fonts can draw these symbols; other currencies (₹ included)
# are shown with their ISO code instead, e.g. "INR 1,000.00".
_PDF_SYMBOLS = {"USD": "$", "CAD": "$", "AUD": "$", "NZD": "$", "SGD": "$", "EUR": "€", "GBP": "£", "JPY": "¥"}

_DEFAULT_COLUMNS = {
    "items_label": "Items",
    "units_label": "Quantity",
    "price_label": "Price",
    "amount_label": "Amount",
    "hide_item_name": False,
    "hide_item_description": False,
    "hide_units": False,
    "hide_price": False,
    "hide_amount": False,
}

DARK = colors.HexColor("#1e293b")
MUTED = colors.HexColor("#64748b")
LINE = colors.HexColor("#cbd5e1")


def money(value: Decimal, currency: str) -> str:
    v = Decimal(value)
    sign = "-" if v < 0 else ""
    symbol = _PDF_SYMBOLS.get(currency)
    body = f"{abs(v):,.2f}"
    return f"{sign}{symbol}{body}" if symbol else f"{sign}{currency} {body}"


UNIT_TEXT = {"hour": ("hr", "hrs"), "day": ("day", "days"), "week": ("week", "weeks"), "month": ("month", "months")}


def _unit_words(li) -> tuple[str, str] | None:
    return UNIT_TEXT.get(getattr(li, "unit", None) or "")


def _qty(v: Decimal) -> str:
    v = Decimal(v)
    return f"{v:,.2f}".rstrip("0").rstrip(".") if v != v.to_integral() else f"{int(v):,}"


def _p(text: str | None, style) -> Paragraph:
    return Paragraph(escape(text or "").replace("\n", "<br/>"), style)


def _logo(path: str | None):
    if not path or not Path(path).exists():
        return None
    try:
        img = Image(path)
        ratio = min(60 * mm / img.imageWidth, 30 * mm / img.imageHeight, 1)
        img.drawWidth, img.drawHeight = img.imageWidth * ratio, img.imageHeight * ratio
        img.hAlign = "LEFT"
        return img
    except Exception:  # unreadable image — just skip the logo
        return None


def generate_invoice_pdf(invoice, business, customer) -> bytes:
    return _render(invoice, business, customer, kind="invoice")


def generate_estimate_pdf(estimate, business, customer) -> bytes:
    return _render(estimate, business, customer, kind="estimate")


def _render(invoice, business, customer, kind: str) -> bytes:
    """Renders an invoice or estimate the way the editor lays it out: logo,
    title and summary, business details, bill-to and document meta, the items
    table (honouring Edit columns), totals with taxes and discount, notes and
    footer. (The variable is called `invoice` but works for both.)"""
    is_invoice = kind == "invoice"
    cur = invoice.currency or "INR"
    default_title = "Invoice" if is_invoice else "Estimate"
    number = invoice.invoice_number if is_invoice else invoice.estimate_number
    reference = invoice.po_number if is_invoice else invoice.customer_ref
    headline = invoice.amount_due if is_invoice else invoice.total
    cols = {**_DEFAULT_COLUMNS, **(invoice.column_settings or {})}

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, topMargin=16 * mm, bottomMargin=16 * mm, leftMargin=16 * mm, rightMargin=16 * mm,
        title=f"{invoice.title or default_title} {number}",
    )
    width = A4[0] - 32 * mm
    base = getSampleStyleSheet()
    st = {
        "body": ParagraphStyle("body", parent=base["Normal"], fontSize=9.5, leading=13),
        "small": ParagraphStyle("small", parent=base["Normal"], fontSize=8.5, leading=11, textColor=MUTED),
        "right": ParagraphStyle("right", parent=base["Normal"], fontSize=9.5, leading=13, alignment=TA_RIGHT),
        "title": ParagraphStyle("title", parent=base["Title"], fontSize=22, leading=26, alignment=TA_RIGHT, spaceAfter=2),
        "summary": ParagraphStyle("summary", parent=base["Normal"], fontSize=10, leading=13, alignment=TA_RIGHT, textColor=MUTED),
        "center": ParagraphStyle("center", parent=base["Normal"], fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=MUTED),
    }
    el: list = []

    # Header: logo left; title, summary and business details right
    right = [Paragraph(escape(invoice.title or default_title), st["title"])]
    if invoice.summary:
        right.append(_p(invoice.summary, st["summary"]))
    right.append(Spacer(1, 3 * mm))
    right.append(Paragraph(f"<b>{escape(business.name)}</b>", st["right"]))
    for line in (business.address, business.phone, business.email):
        if line:
            right.append(_p(line, st["right"]))
    if getattr(business, "gstin", None):
        right.append(_p(f"GSTIN: {business.gstin}", st["right"]))
    header = Table([[_logo(getattr(business, "logo_url", None)) or "", right]], colWidths=[width * 0.45, width * 0.55])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    el += [header, Spacer(1, 6 * mm)]

    # Bill to + invoice meta
    bill = [Paragraph("<font color='#64748b'>BILL TO</font>", st["small"])]
    if customer:
        bill.append(Paragraph(f"<b>{escape(customer.company or customer.name)}</b>", st["body"]))
        if customer.company and customer.name != customer.company:
            bill.append(_p(customer.name, st["body"]))
        for line in (customer.billing_address, customer.phone, customer.email):
            if line:
                bill.append(_p(line, st["body"]))
    meta_rows = [["Invoice Number:" if is_invoice else "Estimate Number:", number]]
    if reference:
        meta_rows.append(["P.O./S.O. Number:" if is_invoice else "Customer Ref:", reference])
    meta_rows.append(["Invoice Date:" if is_invoice else "Date:", invoice.issue_date.strftime("%B %d, %Y")])
    end_date = invoice.due_date if is_invoice else invoice.expiry_date
    if end_date:
        meta_rows.append(["Payment Due:" if is_invoice else "Valid Until:", end_date.strftime("%B %d, %Y")])
    meta_rows.append([f"Amount Due ({cur}):" if is_invoice else f"Grand Total ({cur}):", money(headline, cur)])
    meta = Table(meta_rows, colWidths=[width * 0.25, width * 0.22])
    meta.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f1f5f9")),
        ("FONTNAME", (1, -1), (1, -1), "Helvetica-Bold"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    top = Table([[bill, meta]], colWidths=[width * 0.53, width * 0.47])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    el += [top, Spacer(1, 8 * mm)]

    # Items table, honouring "Edit columns"
    show_units, show_price, show_amount = not cols["hide_units"], not cols["hide_price"], not cols["hide_amount"]
    head = [cols["items_label"]]
    if show_units:
        head.append(cols["units_label"])
    if show_price:
        head.append(cols["price_label"])
    if show_amount:
        head.append(cols["amount_label"])
    data = [head]
    for li in invoice.line_items:
        parts = []
        if li.name and not cols["hide_item_name"]:
            parts.append(f"<b>{escape(li.name)}</b>")
        if li.description and not cols["hide_item_description"]:
            parts.append(f"<font color='#475569'>{escape(li.description).replace(chr(10), '<br/>')}</font>")
        if li.taxes:
            parts.append(
                "<font size='8' color='#64748b'>"
                + escape(", ".join(f"{t.abbreviation} {Decimal(t.rate).normalize():f}%" for t in li.taxes))
                + "</font>"
            )
        row = [Paragraph("<br/>".join(parts) or "&nbsp;", st["body"])]
        words = _unit_words(li)
        if show_units:
            q = _qty(li.quantity)
            row.append(f"{q} {words[0] if Decimal(li.quantity) == 1 else words[1]}" if words else q)
        if show_price:
            row.append(f"{money(li.unit_price, cur)}/{words[0]}" if words else money(li.unit_price, cur))
        if show_amount:
            row.append(money(li.line_total, cur))
        data.append(row)
    n_num = len(head) - 1
    item_w = width - n_num * 30 * mm
    items = Table(data, colWidths=[item_w] + [30 * mm] * n_num, repeatRows=1)
    items.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), DARK),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    el += [items, Spacer(1, 4 * mm)]

    # Totals
    rows = [["Subtotal:", money(invoice.subtotal, cur)]]
    if invoice.discount_amount and Decimal(invoice.discount_amount) > 0:
        label = "Discount"
        if invoice.discount_type == "percent":
            label += f" ({Decimal(invoice.discount_value).normalize():f}%)"
        rows.append([f"{label}:", money(-Decimal(invoice.discount_amount), cur)])
    for t in invoice.tax_breakdown:
        name = f"{t['abbreviation']} {Decimal(t['rate']).normalize():f}%"
        if t.get("tax_number"):
            name += f" ({t['tax_number']})"
        rows.append([f"{name}:", money(t["amount"], cur)])
    total_idx = len(rows)
    rows.append([f"Total ({cur}):", money(invoice.total, cur)])
    if is_invoice:
        if invoice.amount_paid and Decimal(invoice.amount_paid) > 0:
            rows.append(["Amount paid:", money(-Decimal(invoice.amount_paid), cur)])
        rows.append([f"Amount Due ({cur}):", money(invoice.amount_due, cur)])
    totals = Table(rows, colWidths=[width - 38 * mm, 38 * mm])
    totals.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("FONTNAME", (0, total_idx), (-1, total_idx), "Helvetica-Bold"),
        ("LINEABOVE", (1, total_idx), (1, total_idx), 0.8, colors.black),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, -1), (-1, -1), 11),
        ("LINEABOVE", (1, -1), (1, -1), 0.8, colors.black),
    ]))
    el.append(totals)

    if invoice.notes:
        el += [Spacer(1, 8 * mm), Paragraph("<b>Notes / Terms</b>", st["body"]), _p(invoice.notes, st["body"])]
    if invoice.footer:
        el += [Spacer(1, 10 * mm), _p(invoice.footer, st["center"])]

    void = is_invoice and getattr(getattr(invoice, "status", None), "value", None) == "void"
    if void:
        doc.build(el, onFirstPage=_void_stamp, onLaterPages=_void_stamp)
    else:
        doc.build(el)
    return buffer.getvalue()


def _void_stamp(canvas, doc) -> None:
    """A big faint VOID across the page: the invoice was taken back (kept for the records)."""
    canvas.saveState()
    canvas.setFillColor(colors.Color(0.86, 0.15, 0.15, alpha=0.18))
    canvas.setStrokeColor(colors.Color(0.86, 0.15, 0.15, alpha=0.3))
    canvas.translate(A4[0] / 2, A4[1] / 2)
    canvas.rotate(28)
    canvas.setFont("Helvetica-Bold", 120)
    canvas.drawCentredString(0, -40, "VOID")
    canvas.setLineWidth(5)
    canvas.roundRect(-200, -75, 400, 140, 18, stroke=1, fill=0)
    canvas.restoreState()
