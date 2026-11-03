import io
from decimal import Decimal
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.schemas.statement import StatementOut

# Built-in PDF fonts have no rupee glyph, so amounts use "Rs." in the PDF.
CURRENCY = "Rs."

HEADER_BG = colors.HexColor("#1e293b")
MUTED = colors.HexColor("#64748b")
LINE = colors.HexColor("#cbd5e1")
SOFT_BG = colors.HexColor("#f1f5f9")


def _money(v: Decimal) -> str:
    sign = "-" if v < 0 else ""
    return f"{sign}{CURRENCY} {abs(v):,.2f}"


def _d(v) -> str:
    return v.strftime("%d %b %Y") if v else ""


def _p(text: str | None, style) -> Paragraph:
    return Paragraph(escape(text or ""), style)


def _party_block(party, styles, heading: str | None = None) -> list:
    out = []
    if heading:
        out.append(Paragraph(f"<font color='#64748b'>{heading}</font>", styles["Small"]))
    out.append(Paragraph(f"<b>{escape(party.company or party.name)}</b>", styles["Body"]))
    if party.company and party.name != party.company:
        out.append(_p(party.name, styles["Body"]))
    for extra in (party.address, party.email, party.phone):
        if extra:
            out.append(_p(extra, styles["Body"]))
    return out


def generate_statement_pdf(st: StatementOut) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, topMargin=18 * mm, bottomMargin=18 * mm, leftMargin=18 * mm, rightMargin=18 * mm,
        title=f"Statement - {st.customer.company or st.customer.name}",
    )
    width = A4[0] - 36 * mm
    base = getSampleStyleSheet()
    styles = {
        "Title": ParagraphStyle("T", parent=base["Title"], alignment=TA_RIGHT, fontSize=20, spaceAfter=2),
        "Body": ParagraphStyle("B", parent=base["Normal"], fontSize=9.5, leading=13),
        "Small": ParagraphStyle("S", parent=base["Normal"], fontSize=8.5, leading=11),
        "Right": ParagraphStyle("R", parent=base["Normal"], fontSize=9.5, leading=13, alignment=TA_RIGHT),
    }
    el: list = []

    title = "Statement of Account" if st.type == "activity" else "Outstanding Invoices"
    subtitle = (
        f"{_d(st.start)} to {_d(st.end)}" if st.type == "activity" else f"As of {_d(st.statement_date)}"
    )
    header = Table(
        [[_party_block(st.business, styles), [Paragraph(title, styles["Title"]), _p(subtitle, styles["Right"])]]],
        colWidths=[width * 0.55, width * 0.45],
    )
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    el += [header, Spacer(1, 8 * mm)]

    summary_rows = [["Statement date", _d(st.statement_date)]]
    if st.type == "activity" and st.activity_summary:
        s = st.activity_summary
        summary_rows += [
            [f"Opening balance on {_d(st.start)}", _money(s.opening_balance)],
            ["Invoiced", _money(s.invoiced)],
            ["Payments", _money(-s.paid)],
            [f"Balance due on {_d(st.end)}", _money(s.closing_balance)],
        ]
    elif st.outstanding_summary:
        s = st.outstanding_summary
        summary_rows += [
            ["Overdue", _money(s.overdue)],
            ["Not yet due", _money(s.not_yet_due)],
            ["Amount due", _money(s.total_due)],
        ]
    summary = Table(summary_rows, colWidths=[width * 0.28, width * 0.17])
    summary.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("TEXTCOLOR", (0, 0), (0, -1), MUTED),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("TEXTCOLOR", (0, -1), (0, -1), colors.black),
        ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black),
        ("BACKGROUND", (0, 0), (-1, -1), SOFT_BG),
        ("BOX", (0, 0), (-1, -1), 0.5, LINE),
    ]))
    top = Table(
        [[_party_block(st.customer, styles, heading="BILL TO"), summary]],
        colWidths=[width * 0.55, width * 0.45],
    )
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    el += [top, Spacer(1, 8 * mm)]

    if st.type == "activity":
        data = [["Date", "Details", "Amount", "Balance"]]
        data.append([_d(st.start), "Opening balance", "", _money(st.activity_summary.opening_balance)])
        for ln in st.activity_lines:
            details = ln.description + (f"  (due {_d(ln.due_date)})" if ln.due_date else "")
            data.append([_d(ln.date), _p(details, styles["Body"]), _money(ln.amount), _money(ln.balance)])
        data.append(["", "Balance due", "", _money(st.activity_summary.closing_balance)])
        col_widths = [width * 0.16, width * 0.48, width * 0.18, width * 0.18]
    else:
        data = [["Invoice #", "Invoice date", "Due date", "Total", "Paid", "Due"]]
        for ln in st.outstanding_lines:
            due = _d(ln.due_date) + (f"\n{ln.days_overdue} days overdue" if ln.days_overdue > 0 else "")
            data.append([ln.invoice_number, _d(ln.issue_date), due, _money(ln.total), _money(ln.amount_paid), _money(ln.amount_due)])
        data.append(["", "", "", "", "Amount due", _money(st.outstanding_summary.total_due)])
        col_widths = [width * 0.14, width * 0.15, width * 0.19, width * 0.18, width * 0.16, width * 0.18]

    table = Table(data, colWidths=col_widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (-3 if st.type == "outstanding" else -2, 0), (-1, -1), "RIGHT"),
        ("LINEBELOW", (0, 1), (-1, -2), 0.4, LINE),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("LINEABOVE", (0, -1), (-1, -1), 1, colors.black),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    el.append(table)

    if (st.type == "activity" and not st.activity_lines) or (st.type == "outstanding" and not st.outstanding_lines):
        el += [Spacer(1, 4 * mm), _p(
            "No activity in this period." if st.type == "activity" else "No outstanding invoices — this account is fully paid.",
            styles["Small"],
        )]

    doc.build(el)
    return buffer.getvalue()
