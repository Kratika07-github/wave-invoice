"""Read-only data for the assistant: one function per question type.

Every function is scoped to one business, returns plain dicts (no ORM
objects), keeps lists short (TOP_N) and does the sums here, so the reply
templates only have to word them.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session, selectinload

from app.core.dashboard_calc import aging_bucket
from app.core.invoice_fill import names_match
from app.models.ai_run import AiRun
from app.models.business import Business
from app.models.customer import Customer
from app.models.customer_document import CustomerDocument
from app.models.email_intake import EmailIntake, EmailMailbox, EmailMessage
from app.models.invoice import Invoice, InvoiceLineItem, InvoiceStatus
from app.models.payment import Payment

TOP_N = 10
OPEN = {InvoiceStatus.SENT, InvoiceStatus.VIEWED, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.OVERDUE}
CONTRACT_TYPES = {"msa", "sow", "po", "rate_card", "other"}

_SYMBOLS = {"USD": "$", "CAD": "C$", "AUD": "A$", "NZD": "NZ$", "SGD": "S$", "EUR": "€", "GBP": "£", "INR": "₹", "JPY": "¥"}


def num(v) -> str:
    """176.0 -> "176", 7.50 -> "7.5"."""
    d = Decimal(v or 0)
    t = format(d.quantize(Decimal("0.01")).normalize(), "f")
    return t if "." not in t else t.rstrip("0").rstrip(".")


def money(value, currency: str | None) -> str:
    v = Decimal(value or 0)
    cur = (currency or "").upper()
    sym = _SYMBOLS.get(cur)
    body = f"{abs(v):,.2f}"
    sign = "-" if v < 0 else ""
    return f"{sign}{sym}{body}" if sym else f"{sign}{cur} {body}".strip()


def money_totals(totals: dict[str, Decimal]) -> str:
    """{"USD": 10, "INR": 5} -> "$10.00 + ₹5.00" (biggest first)."""
    parts = [money(v, c) for c, v in sorted(totals.items(), key=lambda kv: -kv[1]) if v]
    return " + ".join(parts) if parts else money(0, None).strip() or "0.00"


def nice_date(d: date | datetime | str | None) -> str:
    if d is None:
        return "—"
    if isinstance(d, str):
        try:
            d = date.fromisoformat(d[:10])
        except ValueError:
            return d
    if isinstance(d, datetime):
        d = d.date()
    return f"{d.day} {d.strftime('%b %Y')}"


def month_label(month: tuple[int, int] | None) -> str:
    if not month:
        return ""
    return date(month[0], month[1], 1).strftime("%B %Y")


def month_bounds(month: tuple[int, int]) -> tuple[date, date]:
    y, m = month
    start = date(y, m, 1)
    end = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return start, end


# ---------------------------------------------------------------- lookups


def customer_names(db: Session, business_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = db.query(Customer.id, Customer.name, Customer.company).filter(Customer.business_id == business_id).all()
    return {cid: (company or name or "").strip() for cid, name, company in rows}


def customer_aliases(db: Session, business_id: uuid.UUID) -> list[tuple[uuid.UUID, list[str]]]:
    """Every customer with the names it can be called by."""
    out = []
    for c in db.query(Customer).filter(Customer.business_id == business_id).all():
        names = [n for n in [c.company, c.name, *(c.aliases or [])] if n and str(n).strip()]
        out.append((c.id, [str(n).strip() for n in names]))
    return out


def _docs(db: Session, business_id: uuid.UUID, types: set[str] | None = None, customer_id=None) -> list[CustomerDocument]:
    q = db.query(CustomerDocument).filter(CustomerDocument.business_id == business_id)
    if customer_id is not None:
        q = q.filter(CustomerDocument.customer_id == customer_id)
    if types:
        q = q.filter(CustomerDocument.doc_type.in_(sorted(types)))
    return q.order_by(CustomerDocument.uploaded_at.desc()).all()


def _v(x):
    """Extracted values are stored plain; tolerate {"v": ...} too."""
    if isinstance(x, dict) and "v" in x:
        return x.get("v")
    return x


def known_people(db: Session, business_id: uuid.UUID) -> dict[str, set]:
    """Consultant names seen in contracts and timesheets -> customer ids."""
    people: dict[str, set] = {}

    def add(name, cid):
        name = str(name or "").strip()
        if len(name) < 2:
            return
        for k in people:
            if names_match(k, name):
                people[k].add(cid)
                return
        people[name] = {cid}

    for d in _docs(db, business_id):
        data = d.extracted_data or {}
        for r in data.get("resources") or []:
            if _v(r.get("kind")) in (None, "person"):
                add(_v(r.get("name")), d.customer_id)
        for t in data.get("timesheets") or []:
            add(_v(t.get("name")), d.customer_id)
    return people


# ---------------------------------------------------------------- invoices


def _awaiting(inv: Invoice) -> bool:
    return inv.status == InvoiceStatus.DRAFT and bool(((inv.fill_source or {}).get("ai") or {}).get("awaiting_approval"))


def shown_status(inv: Invoice, today: date) -> str:
    if _awaiting(inv):
        return "to_approve"
    if inv.status in OPEN and inv.due_date and inv.due_date < today:
        return "overdue"
    return inv.status.value


STATUS_TEXT = {
    "to_approve": "To approve", "draft": "Draft", "sent": "Sent", "viewed": "Viewed", "partially_paid": "Partially paid",
    "overdue": "Overdue", "paid": "Paid", "cancelled": "Void", "void": "Void",
}


def _due(inv: Invoice) -> Decimal:
    return Decimal(inv.total or 0) - Decimal(inv.amount_paid or 0)


def _row(inv: Invoice, names: dict, today: date) -> dict:
    st = shown_status(inv, today)
    row = {
        "id": str(inv.id), "number": inv.invoice_number, "customer": names.get(inv.customer_id, "—"),
        "status": st, "status_text": STATUS_TEXT.get(st, st), "issue_date": nice_date(inv.issue_date),
        "due_date": nice_date(inv.due_date), "total": money(inv.total, inv.currency),
        "amount_due": money(_due(inv), inv.currency), "currency": inv.currency,
    }
    if st == "overdue":
        row["days_late"] = (today - inv.due_date).days
    return row


def _plain(s: str | None) -> str:
    """"PO-SS 2026/118" -> "poss2026118": how the Invoices page search compares text."""
    return re.sub(r"[\s,$₹#/-]", "", (s or "").lower())


def _matches_amount(inv: Invoice, amount: Decimal | None) -> bool:
    return amount is None or any(abs(Decimal(v or 0) - amount) < Decimal("0.5") for v in (inv.total, _due(inv)))


def invoices(db: Session, business: Business, today: date, status: str | None = None, customer_id=None,
             month: tuple[int, int] | None = None, person: str | None = None, start: date | None = None,
             end: date | None = None, po: str | None = None, amount: Decimal | None = None,
             work_month: bool = False) -> dict:
    """Like the Invoices page filters: customer, status / tab, issue date (month, one day or a range),
    and search by consultant, PO number or amount. work_month: `month` is the month the work was
    done in (the invoice's billing period), not the invoice date."""
    q = db.query(Invoice).filter(Invoice.business_id == business.id)
    if status == "void":  # void invoices are kept in the Archive
        q = q.filter(Invoice.status == InvoiceStatus.VOID).execution_options(include_archived=True)
    if customer_id is not None:
        q = q.filter(Invoice.customer_id == customer_id)
    if month and work_month:
        q = q.filter(Invoice.fill_source.isnot(None))
    elif month:
        m_start, m_end = month_bounds(month)
        q = q.filter(Invoice.issue_date >= m_start, Invoice.issue_date <= m_end)
    if start:
        q = q.filter(Invoice.issue_date >= start)
    if end:
        q = q.filter(Invoice.issue_date <= end)
    if person:
        q = q.options(selectinload(Invoice.line_items))
    rows = q.all()
    if month and work_month:
        rows = [i for i in rows if _overlaps(_iso((i.fill_source or {}).get("period_start")),
                                             _iso((i.fill_source or {}).get("period_end")), month)]
    if person:
        rows = [i for i in rows if any(li.name and names_match(li.name, person) for li in i.line_items)]
    if po:
        rows = [i for i in rows if _plain(po) in _plain(i.po_number)]
    if amount is not None:
        rows = [i for i in rows if _matches_amount(i, amount)]
    if status == "unpaid":
        rows = [i for i in rows if i.status in OPEN and not _awaiting(i)]
    elif status == "draft":  # like the Draft tab: AI invoices waiting for approval are drafts too
        rows = [i for i in rows if i.status == InvoiceStatus.DRAFT]
    elif status == "restored":  # like the Restored tab: brought back from the Archive
        rows = sorted((i for i in rows if i.restored_at), key=lambda i: i.restored_at, reverse=True)
    elif status:
        rows = [i for i in rows if shown_status(i, today) == status]
    if status in ("overdue", "unpaid"):
        rows.sort(key=lambda i: i.due_date)
    elif status != "restored":
        rows.sort(key=lambda i: (i.issue_date, i.invoice_number), reverse=True)
    names = customer_names(db, business.id)
    totals: dict[str, Decimal] = defaultdict(Decimal)
    due: dict[str, Decimal] = defaultdict(Decimal)
    for i in rows:
        totals[i.currency] += Decimal(i.total or 0)
        if i.status in OPEN:
            due[i.currency] += _due(i)
    return {"count": len(rows), "rows": [_row(i, names, today) for i in rows[:TOP_N]], "total": money_totals(totals),
            "due": money_totals(due), "more": max(0, len(rows) - TOP_N)}


def archived(db: Session, business: Business, today: date, customer_id=None, start: date | None = None,
             end: date | None = None, status: str | None = None) -> dict:
    q = (db.query(Invoice).filter(Invoice.business_id == business.id, Invoice.deleted_at.isnot(None))
         .execution_options(include_archived=True))
    if customer_id is not None:
        q = q.filter(Invoice.customer_id == customer_id)
    if start:
        q = q.filter(Invoice.issue_date >= start)
    if end:
        q = q.filter(Invoice.issue_date <= end)
    rows = q.order_by(Invoice.deleted_at.desc()).all()
    if status in STATUS_TEXT:  # the Archive tab's status filter uses the stored status
        rows = [i for i in rows if i.status.value == status]
    names = customer_names(db, business.id)
    out = []
    for i in rows[:TOP_N]:
        r = _row(i, names, today)
        r["archived_on"] = nice_date(i.deleted_at)
        r["made_by_ai"] = bool((i.fill_source or {}).get("ai"))
        out.append(r)
    return {"count": len(rows), "rows": out, "more": max(0, len(rows) - TOP_N)}


def find_invoice(db: Session, business: Business, number: str) -> Invoice | None:
    """By number, archived ones too ("INV-4", "inv 0004", "4" all find INV-0004)."""
    digits = "".join(ch for ch in number if ch.isdigit())
    rows = (db.query(Invoice).filter(Invoice.business_id == business.id)
            .execution_options(include_archived=True).all())
    for i in rows:
        if i.invoice_number.lower() == number.lower():
            return i
    if digits:
        for i in rows:
            d2 = "".join(ch for ch in i.invoice_number if ch.isdigit())
            if d2 and int(d2) == int(digits):
                return i
    return None


def invoice_detail(db: Session, business: Business, today: date, number: str) -> dict | None:
    inv = find_invoice(db, business, number)
    if inv is None:
        return None
    names = customer_names(db, business.id)
    row = _row(inv, names, today)
    lines = (db.query(InvoiceLineItem).filter(InvoiceLineItem.invoice_id == inv.id)
             .order_by(InvoiceLineItem.sort_order).all())
    pays = db.query(Payment).filter(Payment.invoice_id == inv.id).order_by(Payment.payment_date).all()
    fs = inv.fill_source or {}
    ai = fs.get("ai") or {}
    row.update({
        "po_number": inv.po_number or None,
        "archived": inv.deleted_at is not None,
        "lines": [{"name": li.name or li.description or "Item", "qty": num(li.quantity),
                   "unit": li.unit, "rate": money(li.unit_price, inv.currency), "amount": money(li.line_total, inv.currency)}
                  for li in lines[:TOP_N]],
        "payments": [{"date": nice_date(p.payment_date), "amount": money(p.amount, inv.currency),
                      "method": p.method.value.replace("_", " ")} for p in pays],
        "paid": money(inv.amount_paid, inv.currency),
        "made_by_ai": bool(ai),
        "ai_note": ai.get("note"),
        "review_count": len(inv.review_fields or []),
        "period": _period_text(fs.get("period_start"), fs.get("period_end")),
    })
    return row


def _period_text(start, end) -> str | None:
    if not start or not end:
        return None
    return f"{nice_date(start)} – {nice_date(end)}"


def invoice_sources(db: Session, business: Business, today: date, number: str) -> dict | None:
    inv = find_invoice(db, business, number)
    if inv is None:
        return None
    fs = inv.fill_source or {}
    ids = []
    for x in fs.get("document_ids") or []:
        try:
            ids.append(uuid.UUID(str(x)))
        except ValueError:
            continue
    docs = (db.query(CustomerDocument).filter(CustomerDocument.business_id == business.id, CustomerDocument.id.in_(ids)).all()
            if ids else [])
    ai = fs.get("ai") or {}
    return {
        "number": inv.invoice_number, "id": str(inv.id),
        "docs": [{"filename": d.original_filename, "type": d.doc_type} for d in docs],
        "made_by_ai": bool(ai), "ai_note": ai.get("note"), "review_count": len(inv.review_fields or []),
        "manual": not fs,
    }


# ---------------------------------------------------------------- timesheets


def _iso(v) -> date | None:
    try:
        return date.fromisoformat(str(_v(v))[:10]) if _v(v) else None
    except ValueError:
        return None


def _num(v) -> Decimal:
    try:
        return Decimal(str(_v(v)))
    except Exception:  # noqa: BLE001 - extracted values can be anything
        return Decimal(0)


def _overlaps(start: date | None, end: date | None, month: tuple[int, int]) -> bool:
    if not start and not end:
        return False
    m0, m1 = month_bounds(month)
    s, e = start or end, end or start
    return s <= m1 and e >= m0


def _billed_docs(db: Session, business_id) -> dict[str, tuple[str, str]]:
    """Timesheet doc id -> (invoice number, invoice id) for live invoices made from it."""
    out: dict[str, tuple[str, str]] = {}
    for inv in db.query(Invoice).filter(Invoice.business_id == business_id, Invoice.fill_source.isnot(None)).all():
        for x in (inv.fill_source or {}).get("document_ids") or []:
            out.setdefault(str(x), (inv.invoice_number, str(inv.id)))
    return out


def _ai_notes(db: Session, business_id) -> dict[str, str]:
    """Doc id -> the latest AI billing reason it wasn't billed (newest run wins)."""
    out: dict[str, str] = {}
    runs = (db.query(AiRun).filter(AiRun.business_id == business_id).order_by(AiRun.started_at.desc()).limit(20).all())
    for run in runs:
        for item in (run.attention or []) + (run.skipped or []):
            if item.get("doc_id") and item["doc_id"] not in out:
                out[item["doc_id"]] = item.get("reason") or ""
    return out


@dataclass
class SheetRow:
    doc: CustomerDocument
    person: str
    start: date | None
    end: date | None
    hours: Decimal
    ot: Decimal
    approved: object


def _sheet_rows(db: Session, business_id) -> list[SheetRow]:
    out = []
    for d in _docs(db, business_id, {"timesheet"}):
        for t in (d.extracted_data or {}).get("timesheets") or []:
            out.append(SheetRow(d, str(_v(t.get("name")) or "Someone"), _iso(t.get("period_start")), _iso(t.get("period_end")),
                                _num(t.get("regular_hours")), _num(t.get("overtime_hours")), _v(t.get("approved"))))
    return out


def timesheets(db: Session, business: Business, today: date, month: tuple[int, int] | None = None,
               customer_id=None, person: str | None = None) -> dict:
    names = customer_names(db, business.id)
    billed = _billed_docs(db, business.id)
    notes = _ai_notes(db, business.id)
    rows = []
    for r in _sheet_rows(db, business.id):
        if month and not _overlaps(r.start, r.end, month):
            continue
        if customer_id is not None and r.doc.customer_id != customer_id:
            continue
        if person and not names_match(r.person, person):
            continue
        b = billed.get(str(r.doc.id))
        rows.append({
            "person": r.person, "customer": names.get(r.doc.customer_id, "no customer yet"),
            "period": _period_text(r.start, r.end) or "dates not found",
            "hours": num(r.hours), "ot": num(r.ot) if r.ot else None,
            "file": r.doc.original_filename, "by_email": r.doc.upload_source == "email",
            "invoice": b[0] if b else None, "invoice_id": b[1] if b else None,
            "note": None if b else notes.get(str(r.doc.id)),
        })
    # documents still being read / not read show up too (no rows yet)
    pending = []
    for d in _docs(db, business.id, {"timesheet"}, customer_id):
        if not (d.extracted_data or {}).get("timesheets") and d.status in ("processing", "extracting", "text_ready", "failed"):
            pending.append({"file": d.original_filename, "status": d.status, "error": d.error})
    return {"count": len(rows), "rows": rows[:TOP_N], "more": max(0, len(rows) - TOP_N), "pending": pending[:TOP_N]}


def timesheets_missing(db: Session, business: Business, today: date, month: tuple[int, int], customer_id=None) -> dict:
    """People expected to send a timesheet for `month` who haven't: anyone with a
    timesheet in the month before, or an active person in a contract."""
    names = customer_names(db, business.id)
    prev = (month[0] - (month[1] == 1), 12 if month[1] == 1 else month[1] - 1)
    sheets = _sheet_rows(db, business.id)
    got = [r.person for r in sheets if _overlaps(r.start, r.end, month)]
    expected: dict[str, object] = {}
    for r in sheets:
        if _overlaps(r.start, r.end, prev):
            expected.setdefault(r.person, r.doc.customer_id)
    m0, _ = month_bounds(month)
    for d in _docs(db, business.id, CONTRACT_TYPES):
        for res in (d.extracted_data or {}).get("resources") or []:
            if _v(res.get("kind")) not in (None, "person"):
                continue
            end = _iso(res.get("end_date"))
            if end and end < m0:
                continue
            n = _v(res.get("name"))
            if n:
                expected.setdefault(str(n), d.customer_id)
    missing = []
    for p, cid in expected.items():
        if customer_id is not None and cid != customer_id:
            continue
        if any(names_match(p, g) for g in got):
            continue
        if any(names_match(p, m["person"]) for m in missing):
            continue
        missing.append({"person": p, "customer": names.get(cid, "—")})
    return {"month": month_label(month), "rows": missing[:TOP_N], "count": len(missing), "received": len(got)}


def needs_input(db: Session, business: Business, today: date) -> dict:
    """Timesheets the app couldn't bill on its own."""
    names = customer_names(db, business.id)
    billed = _billed_docs(db, business.id)
    notes = _ai_notes(db, business.id)
    rows = []
    for d in _docs(db, business.id, {"timesheet"}):
        if str(d.id) in billed:
            continue
        reason = None
        if d.customer_id is None:
            reason = "Customer not chosen yet."
        elif d.status == "failed":
            reason = d.error or "The file couldn't be read."
        elif d.status == "text_ready":
            reason = d.error or "Billing details weren't pulled out (AI extraction)."
        elif str(d.id) in notes and notes[str(d.id)] and "already made" not in notes[str(d.id)].lower():
            reason = notes[str(d.id)]
        if reason:
            rows.append({"file": d.original_filename, "customer": names.get(d.customer_id, "—"), "reason": reason})
    return {"count": len(rows), "rows": rows[:TOP_N], "more": max(0, len(rows) - TOP_N)}


def customers_overview(db: Session, business: Business, today: date) -> dict:
    """Every customer with what they still owe, biggest first."""
    custs = db.query(Customer).filter(Customer.business_id == business.id).all()
    owed: dict = defaultdict(lambda: defaultdict(Decimal))
    open_n: dict = defaultdict(int)
    late: set = set()
    for i in db.query(Invoice).filter(Invoice.business_id == business.id, Invoice.status.in_(OPEN)).all():
        owed[i.customer_id][i.currency] += _due(i)
        open_n[i.customer_id] += 1
        if i.due_date and i.due_date < today:
            late.add(i.customer_id)
    # archived customers are left out, unless they still owe money
    custs = [c for c in custs if c.archived_at is None or c.id in owed]
    rows = [{"id": str(c.id), "name": (c.company or c.name or "").strip() + (" (archived)" if c.archived_at else ""),
             "open": open_n.get(c.id, 0),
             "due": money_totals(owed[c.id]) if c.id in owed else None, "late": c.id in late,
             "_sort": -sum(owed[c.id].values()) if c.id in owed else 0} for c in custs]
    rows.sort(key=lambda r: (r["_sort"], r["name"].lower()))
    for r in rows:
        r.pop("_sort")
    return {"count": len(rows), "rows": rows[:TOP_N], "more": max(0, len(rows) - TOP_N),
            "owing": sum(1 for r in rows if r["due"])}


def customer_profile(db: Session, business: Business, today: date, customer_id) -> dict | None:
    """Contact details + invoices / documents at a glance for one customer."""
    c = db.query(Customer).filter(Customer.business_id == business.id, Customer.id == customer_id).first()
    if c is None:
        return None
    invs = db.query(Invoice).filter(Invoice.business_id == business.id, Invoice.customer_id == c.id).all()
    due: dict[str, Decimal] = defaultdict(Decimal)
    late: dict[str, Decimal] = defaultdict(Decimal)
    open_n = 0
    to_approve = sum(1 for i in invs if _awaiting(i))
    drafts = sum(1 for i in invs if i.status == InvoiceStatus.DRAFT and not _awaiting(i))
    for i in invs:
        if i.status in OPEN:
            open_n += 1
            due[i.currency] += _due(i)
            if i.due_date and i.due_date < today:
                late[i.currency] += _due(i)
    last = max(invs, key=lambda i: (i.issue_date, i.invoice_number), default=None)
    docs: dict[str, int] = defaultdict(int)
    for d in _docs(db, business.id, None, c.id):
        docs[d.doc_type] += 1
    order = ["timesheet", "po", "sow", "msa", "rate_card", "other"]
    return {
        "id": str(c.id), "name": (c.company or c.name or "").strip(),
        "contact": c.name if c.company and c.name and c.name.strip() != c.company.strip() else None,
        "email": c.email, "phone": c.phone, "address": " ".join((c.billing_address or "").split()) or None,
        "invoices": len(invs), "open": open_n, "to_approve": to_approve, "drafts": drafts, "due": money_totals(due) if any(due.values()) else None,
        "overdue": money_totals(late) if any(late.values()) else None,
        "last_invoice": last.invoice_number if last else None, "last_date": nice_date(last.issue_date) if last else None,
        "last_id": str(last.id) if last else None,
        "docs": [(t, docs[t]) for t in order if docs.get(t)],
    }


def document_names(db: Session, business_id, types: set[str] | None = None,
                   customer_id=None) -> list[tuple[uuid.UUID, str]]:
    q = db.query(CustomerDocument.id, CustomerDocument.original_filename).filter(CustomerDocument.business_id == business_id)
    if types:
        q = q.filter(CustomerDocument.doc_type.in_(types))
    if customer_id is not None:
        q = q.filter(CustomerDocument.customer_id == customer_id)
    return [(i, n) for i, n in q.order_by(CustomerDocument.uploaded_at.desc()).all()]


RATE_UNIT_TEXT = {"hour": "/hr", "day": "/day", "week": "/week", "month": "/month", "fixed": " fixed"}


def _when(v) -> str | None:
    d = _iso(_v(v))
    return nice_date(d) if d else None


def _span(start: str | None, end: str | None) -> str | None:
    if start and end:
        return f"{start} to {end}"
    if start:
        return f"from {start}"
    return f"until {end}" if end else None


def document_detail(db: Session, business: Business, today: date, doc_id) -> dict | None:
    """What one uploaded file says, from what was read out of it (no AI here)."""
    d = db.query(CustomerDocument).filter(CustomerDocument.business_id == business.id, CustomerDocument.id == doc_id).first()
    if d is None:
        return None
    names = customer_names(db, business.id)
    label, tone = _doc_state(d)
    data = d.extracted_data or {}
    cur = _v(data.get("currency"))
    facts: list[tuple[str, str]] = []

    def add(name, value):
        if value not in (None, "", []):
            facts.append((name, str(value)))

    add("Bill to", _v((data.get("bill_to") or {}).get("name")))
    add("Vendor", _v((data.get("vendor") or {}).get("name")))
    add("PO number", _v(data.get("po_number")))
    # a PO's "agreement date" is usually the master agreement it falls under, not the PO's own date
    add("Under agreement dated" if d.doc_type == "po" else "Agreement date", _when(data.get("agreement_date")))
    add("Valid", _span(_when(data.get("valid_from")), _when(data.get("valid_to"))))
    add("Currency", cur)
    terms = _v(data.get("payment_terms_days"))
    add("Payment terms", f"Net {terms}" if terms not in (None, "") else None)
    inv = data.get("invoicing") or {}
    add("Invoicing", FREQ_TEXT.get(str(_v(inv.get("frequency"))), _v(inv.get("frequency"))))
    add("Invoices", SPLIT_TEXT.get(str(_v(inv.get("separate_invoice_per"))), None))
    add("Send invoices to", _v(inv.get("send_to_email")))
    add("Invoice must have", _v(inv.get("requirements")))
    tax = _v((data.get("tax") or {}).get("rate_percent"))
    add("Tax", f"{num(tax)}%" if tax not in (None, "") else None)
    people = []
    for r in data.get("resources") or []:
        rate = _v(r.get("rate"))
        bits = [_v(r.get("role"))]
        if rate not in (None, ""):
            bits.append(money(rate, cur) + RATE_UNIT_TEXT.get(str(_v(r.get("rate_unit"))), ""))
        ot = _v(r.get("overtime_rate"))
        if ot not in (None, ""):
            bits.append(f"OT {money(ot, cur)}" + RATE_UNIT_TEXT.get(str(_v(r.get("overtime_rate_unit"))), ""))
        bits.append(_span(_when(r.get("start_date")), _when(r.get("end_date"))))
        if _v(r.get("end_client")):
            bits.append(f"client {_v(r.get('end_client'))}")
        if _v(r.get("location")):
            bits.append(str(_v(r.get("location"))))
        if _v(r.get("po_number")):
            bits.append(f"PO {_v(r.get('po_number'))}")
        people.append({"name": _v(r.get("name")) or "Unnamed", "detail": " · ".join(b for b in bits if b)})
    sheets = []
    for t in data.get("timesheets") or []:
        reg, ot = _v(t.get("regular_hours")), _v(t.get("overtime_hours"))
        hrs = f"{num(reg)} hrs" if reg not in (None, "") else ""
        if ot not in (None, "", 0, "0"):
            hrs += f" + {num(ot)} OT"
        period = _period_text(_iso(_v(t.get("period_start"))), _iso(_v(t.get("period_end"))))
        approved = _v(t.get("approved"))
        sheets.append({"name": _v(t.get("name")) or "Unnamed", "detail": " · ".join(
            b for b in (period, "approved" if approved is True else ("not approved" if approved is False else None)) if b),
            "hours": hrs})
    return {"id": str(d.id), "file": d.original_filename, "type": DOC_TYPE_TEXT.get(d.doc_type, d.doc_type),
            "customer": names.get(d.customer_id), "customer_id": str(d.customer_id) if d.customer_id else None,
            "uploaded": nice_date(d.uploaded_at), "state": label, "tone": tone, "error": d.error,
            "read": bool(data), "facts": facts, "people": people, "sheets": sheets}


DOC_TYPE_TEXT = {"timesheet": "Timesheet", "po": "PO", "msa": "MSA", "sow": "SOW", "rate_card": "Rate card", "other": "Other"}
DOC_TYPE_ONE = {"timesheet": "timesheet", "po": "PO", "msa": "MSA", "sow": "SOW", "rate_card": "rate card", "other": "other file"}
DOC_TYPE_PLURAL = {"timesheet": "timesheets", "po": "POs", "msa": "MSAs", "sow": "SOWs", "rate_card": "rate cards",
                   "other": "other files"}


def _doc_state(d: CustomerDocument) -> tuple[str, str]:
    """(label, tone) for a document's status, in plain words."""
    if d.status in ("processing", "extracting"):
        return "Being read", "blue"
    if d.status == "failed":
        return "Couldn't read", "red"
    if d.customer_id is None:
        return "No customer yet", "amber"
    if d.status == "text_ready" or (d.status == "scanned" and not d.extracted_data):
        return "Details not pulled out", "amber"
    return "Ready", "green"


def documents(db: Session, business: Business, today: date, customer_id=None, kind: str | None = None) -> dict:
    """Uploaded documents (timesheets, POs, MSAs, SOWs...), newest first.
    kind: "timesheet" / "contract" (everything but timesheets) / None (all)."""
    names = customer_names(db, business.id)
    types = {"timesheet"} if kind == "timesheet" else (CONTRACT_TYPES if kind == "contract" else None)
    docs = _docs(db, business.id, types, customer_id)
    by_type: dict[str, int] = defaultdict(int)
    attention = 0
    rows = []
    for d in docs:
        by_type[d.doc_type] += 1
        label, tone = _doc_state(d)
        if tone in ("red", "amber"):
            attention += 1
        rows.append({"file": d.original_filename, "customer": names.get(d.customer_id, "No customer"),
                     "customer_id": str(d.customer_id) if d.customer_id else None,
                     "type": DOC_TYPE_TEXT.get(d.doc_type, d.doc_type), "uploaded": nice_date(d.uploaded_at),
                     "state": label, "tone": tone})
    order = ["timesheet", "po", "sow", "msa", "rate_card", "other"]
    counts = [(t, by_type[t]) for t in order if by_type.get(t)]
    return {"count": len(docs), "counts": counts, "attention": attention, "rows": rows[:TOP_N],
            "more": max(0, len(docs) - TOP_N)}


def why_not_billed(db: Session, business: Business, today: date, person: str | None = None, customer_id=None,
                   month: tuple[int, int] | None = None) -> dict:
    names = customer_names(db, business.id)
    billed = _billed_docs(db, business.id)
    notes = _ai_notes(db, business.id)
    rows = []
    seen_docs = set()
    for r in _sheet_rows(db, business.id):
        if person and not names_match(r.person, person):
            continue
        if customer_id is not None and r.doc.customer_id != customer_id:
            continue
        if month and not _overlaps(r.start, r.end, month):
            continue
        b = billed.get(str(r.doc.id))
        if b:
            inv = db.get(Invoice, uuid.UUID(b[1]))
            st = shown_status(inv, today) if inv else None
            rows.append({"person": r.person, "period": _period_text(r.start, r.end), "billed": True, "invoice": b[0],
                         "invoice_id": b[1], "status_text": STATUS_TEXT.get(st or "", st)})
        else:
            reason = notes.get(str(r.doc.id))
            if not reason:
                if r.doc.customer_id is None:
                    reason = "Customer isn't chosen for this timesheet yet. Pick it on Bill From Timesheets."
                elif not business.ai_billing_enabled:
                    reason = "AI billing is off, so no invoice is made automatically. Turn it on or make the invoice yourself (Create An Invoice → From Documents)."
                elif r.approved is False:
                    reason = "The timesheet isn't marked approved."
                else:
                    reason = "AI billing hasn't run on it yet."
            if "already made" in reason.lower():
                reason += " (That invoice was rejected or deleted; make a new one from Create An Invoice → From Documents.)"
            rows.append({"person": r.person, "customer": names.get(r.doc.customer_id, "—"),
                         "period": _period_text(r.start, r.end), "billed": False, "reason": reason})
        seen_docs.add(r.doc.id)
    return {"rows": rows[:TOP_N], "count": len(rows)}


def hours_worked(db: Session, business: Business, today: date, person: str | None, month: tuple[int, int] | None,
                 customer_id=None) -> dict:
    names = customer_names(db, business.id)
    per: dict[str, dict] = {}
    for r in _sheet_rows(db, business.id):
        if person and not names_match(r.person, person):
            continue
        if customer_id is not None and r.doc.customer_id != customer_id:
            continue
        if month and not _overlaps(r.start, r.end, month):
            continue
        key = next((k for k in per if names_match(k, r.person)), r.person)
        p = per.setdefault(key, {"person": key, "customer": names.get(r.doc.customer_id, "—"), "hours": Decimal(0),
                                 "ot": Decimal(0), "days": 0, "periods": []})
        p["hours"] += r.hours
        p["ot"] += r.ot
        p["periods"].append(_period_text(r.start, r.end))
    rows = [{**p, "hours": num(p["hours"]), "ot": num(p["ot"])} for p in per.values()]
    rows.sort(key=lambda p: p["person"].lower())
    return {"rows": rows[:TOP_N], "count": len(rows), "month": month_label(month)}


def email_intake(db: Session, business: Business, today: date) -> dict:
    boxes = []
    for m in db.query(EmailMailbox).filter(EmailMailbox.business_id == business.id).all():
        boxes.append({"address": m.address, "enabled": m.enabled, "last_checked": nice_date(m.last_checked_at),
                      "error": m.last_error})
    intake = db.query(EmailIntake).filter(EmailIntake.business_id == business.id).first()
    since = datetime.now(timezone.utc) - timedelta(days=7)
    msgs = (db.query(EmailMessage).filter(EmailMessage.business_id == business.id, EmailMessage.created_at >= since)
            .order_by(EmailMessage.created_at.desc()).all())
    counts: dict[str, int] = defaultdict(int)
    not_taken = []
    for m in msgs:
        counts[m.status] += 1
        if m.status in ("not_taken", "ignored", "failed"):
            not_taken.append({"from": m.sender or "unknown", "subject": m.subject or "(no subject)",
                              "reason": m.reason or "Not taken.", "date": nice_date(m.received_at or m.created_at)})
    taken_files = sum(1 for m in msgs if m.status == "taken" for f in (m.files or []) if f.get("result") == "taken")
    return {"on": bool(intake and intake.enabled), "boxes": boxes, "counts": dict(counts), "files_taken": taken_files,
            "not_taken": not_taken[:TOP_N], "total": len(msgs)}


# ---------------------------------------------------------------- money


def receivables(db: Session, business: Business, today: date, customer_id=None) -> dict:
    q = db.query(Invoice).filter(Invoice.business_id == business.id, Invoice.status.in_(OPEN))
    if customer_id is not None:
        q = q.filter(Invoice.customer_id == customer_id)
    rows = q.all()
    names = customer_names(db, business.id)
    total: dict[str, Decimal] = defaultdict(Decimal)
    overdue: dict[str, Decimal] = defaultdict(Decimal)
    by_cust: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for i in rows:
        d = _due(i)
        total[i.currency] += d
        if i.due_date < today:
            overdue[i.currency] += d
        by_cust[names.get(i.customer_id, "—")][i.currency] += d
    custs = sorted(by_cust.items(), key=lambda kv: -sum(kv[1].values()))
    return {"count": len(rows), "total": money_totals(total), "overdue": money_totals(overdue),
            "has_overdue": any(overdue.values()),
            "by_customer": [{"customer": c, "due": money_totals(t)} for c, t in custs[:TOP_N]]}


AGING_TEXT = {"coming_due": "Not due yet", "overdue_1_30": "1–30 days late", "overdue_31_60": "31–60 days late",
              "overdue_61_90": "61–90 days late", "overdue_over_90": "Over 90 days late"}


def aging(db: Session, business: Business, today: date, customer_id=None) -> dict:
    q = db.query(Invoice).filter(Invoice.business_id == business.id, Invoice.status.in_(OPEN))
    if customer_id is not None:
        q = q.filter(Invoice.customer_id == customer_id)
    buckets: dict[str, dict[str, Decimal]] = {k: defaultdict(Decimal) for k in AGING_TEXT}
    counts = {k: 0 for k in AGING_TEXT}
    for i in q.all():
        b = aging_bucket(i.due_date, today)
        buckets[b][i.currency] += _due(i)
        counts[b] += 1
    return {"rows": [{"bucket": AGING_TEXT[k], "amount": money_totals(buckets[k]), "count": counts[k]}
                     for k in AGING_TEXT if counts[k]]}


def payments_received(db: Session, business: Business, today: date, start: date, end: date, customer_id=None) -> dict:
    q = (db.query(Payment, Invoice).join(Invoice, Invoice.id == Payment.invoice_id)
         .filter(Payment.business_id == business.id, Payment.payment_date >= start, Payment.payment_date <= end))
    if customer_id is not None:
        q = q.filter(Invoice.customer_id == customer_id)
    rows = q.order_by(Payment.payment_date.desc()).all()
    names = customer_names(db, business.id)
    total: dict[str, Decimal] = defaultdict(Decimal)
    out = []
    for p, inv in rows:
        total[inv.currency] += Decimal(p.amount)
        out.append({"date": nice_date(p.payment_date), "amount": money(p.amount, inv.currency), "number": inv.invoice_number,
                    "id": str(inv.id), "customer": names.get(inv.customer_id, "—")})
    return {"count": len(rows), "rows": out[:TOP_N], "total": money_totals(total), "more": max(0, len(rows) - TOP_N)}


def month_summary(db: Session, business: Business, today: date, month: tuple[int, int], customer_id=None) -> dict:
    start, end = month_bounds(month)
    q = (db.query(Invoice).options(selectinload(Invoice.line_items))
         .filter(Invoice.business_id == business.id, Invoice.issue_date >= start, Invoice.issue_date <= end))
    if customer_id is not None:
        q = q.filter(Invoice.customer_id == customer_id)
    names = customer_names(db, business.id)
    total: dict[str, Decimal] = defaultdict(Decimal)
    by_cust: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    by_person: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    billed = drafts = 0
    draft_total: dict[str, Decimal] = defaultdict(Decimal)
    for i in q.all():
        if i.status in (InvoiceStatus.CANCELLED, InvoiceStatus.VOID):
            continue
        if i.status == InvoiceStatus.DRAFT:
            drafts += 1
            draft_total[i.currency] += Decimal(i.total or 0)
            continue
        billed += 1
        total[i.currency] += Decimal(i.total or 0)
        by_cust[names.get(i.customer_id, "—")][i.currency] += Decimal(i.total or 0)
        for li in i.line_items:
            if li.name:
                by_person[li.name][i.currency] += Decimal(li.line_total or 0)

    def top(d):
        return [{"name": k, "amount": money_totals(v)} for k, v in sorted(d.items(), key=lambda kv: -sum(kv[1].values()))[:TOP_N]]

    return {"month": month_label(month), "count": billed, "total": money_totals(total), "by_customer": top(by_cust),
            "by_person": top(by_person), "drafts": drafts, "draft_total": money_totals(draft_total)}


# ---------------------------------------------------------------- contracts

UNIT_WORD = {"hour": "hr", "day": "day", "week": "week", "month": "month", "fixed": "fixed"}


def consultant_rate(db: Session, business: Business, today: date, person: str) -> dict:
    names = customer_names(db, business.id)
    rows = []
    for d in _docs(db, business.id, CONTRACT_TYPES):
        data = d.extracted_data or {}
        cur = _v(data.get("currency")) or business.currency
        for r in data.get("resources") or []:
            n = _v(r.get("name"))
            if not n or not names_match(str(n), person):
                continue
            rate = _v(r.get("rate"))
            ot = _v(r.get("overtime_rate"))
            unit = UNIT_WORD.get(_v(r.get("rate_unit")) or "hour", _v(r.get("rate_unit")) or "hr")
            rows.append({
                "person": str(n), "customer": names.get(d.customer_id, "—"),
                "rate": f"{money(rate, cur)}/{unit}" if rate is not None else None,
                "ot": f"{money(ot, cur)}/{UNIT_WORD.get(_v(r.get('overtime_rate_unit')) or 'hour', 'hr')}" if ot is not None else None,
                "po": _v(r.get("po_number")) or _v(data.get("po_number")), "end_date": nice_date(_iso(r.get("end_date"))) if _iso(r.get("end_date")) else None,
                "role": _v(r.get("role")), "file": d.original_filename,
            })
    if not rows:  # fall back to the latest invoice line for that person
        for li, inv in (db.query(InvoiceLineItem, Invoice).join(Invoice, Invoice.id == InvoiceLineItem.invoice_id)
                        .filter(Invoice.business_id == business.id).order_by(Invoice.issue_date.desc()).all()):
            if li.name and names_match(li.name, person):
                rows.append({"person": li.name, "customer": names.get(inv.customer_id, "—"),
                             "rate": f"{money(li.unit_price, inv.currency)}/{UNIT_WORD.get(li.unit or 'hour', 'hr')}",
                             "ot": None, "po": inv.po_number, "end_date": None, "role": None,
                             "file": None, "from_invoice": inv.invoice_number})
                break
    return {"rows": rows[:TOP_N], "count": len(rows)}


SPLIT_TEXT = {"consultant": "one invoice per consultant", "po": "one invoice per PO", "none": "one combined invoice for everyone"}
FREQ_TEXT = {"weekly": "weekly", "biweekly": "every 2 weeks", "semi_monthly": "twice a month", "monthly": "monthly",
             "milestone": "on milestones"}


def customer_terms(db: Session, business: Business, today: date, customer_id) -> dict:
    names = customer_names(db, business.id)
    facts: dict[str, object] = {}
    pos: list[str] = []
    files = []
    for d in _docs(db, business.id, CONTRACT_TYPES, customer_id):
        data = d.extracted_data or {}
        if not data:
            continue
        files.append(d.original_filename)
        inv = data.get("invoicing") or {}
        for key, val in (("terms_days", _v(data.get("payment_terms_days"))), ("currency", _v(data.get("currency"))),
                         ("split", _v(inv.get("separate_invoice_per"))), ("frequency", _v(inv.get("frequency"))),
                         ("send_to", _v(inv.get("send_to_email"))), ("requirements", _v(inv.get("requirements"))),
                         ("valid_to", _v(data.get("valid_to")))):
            if val not in (None, "") and key not in facts:
                facts[key] = val
        po = _v(data.get("po_number"))
        if po and po not in pos:
            pos.append(str(po))
        for r in data.get("resources") or []:
            p = _v(r.get("po_number"))
            if p and p not in pos:
                pos.append(str(p))
    last = (db.query(Invoice).filter(Invoice.business_id == business.id, Invoice.customer_id == customer_id)
            .order_by(Invoice.issue_date.desc()).first())
    return {
        "customer": names.get(customer_id, "—"), "files": files[:5],
        "terms": f"Net {facts['terms_days']}" if facts.get("terms_days") not in (None, "") else None,
        "currency": facts.get("currency"), "split": SPLIT_TEXT.get(str(facts.get("split")), None),
        "frequency": FREQ_TEXT.get(str(facts.get("frequency")), facts.get("frequency")),
        "send_to": facts.get("send_to"), "requirements": facts.get("requirements"),
        "valid_to": nice_date(facts["valid_to"]) if facts.get("valid_to") else None,
        "pos": pos[:5], "last_invoice": last.invoice_number if last else None,
        "last_terms": (last.payment_terms or "").replace("_", " ") if last and last.payment_terms else None,
    }


def contract_expiry(db: Session, business: Business, today: date, days: int = 60, customer_id=None) -> dict:
    names = customer_names(db, business.id)
    soon, past = [], []
    horizon = today + timedelta(days=days)
    for d in _docs(db, business.id, CONTRACT_TYPES, customer_id):
        data = d.extracted_data or {}
        items = []
        vt = _iso(data.get("valid_to"))
        if vt:
            items.append((vt, f"{(_v(data.get('document_type')) or d.doc_type or 'contract').upper()} ({d.original_filename})"))
        for r in data.get("resources") or []:
            e = _iso(r.get("end_date"))
            if e and _v(r.get("name")):
                items.append((e, f"{_v(r.get('name'))}'s assignment"))
        for when, what in items:
            row = {"what": what, "customer": names.get(d.customer_id, "—"), "date": nice_date(when), "days": (when - today).days}
            if today <= when <= horizon:
                soon.append(row)
            elif today - timedelta(days=30) <= when < today:
                past.append(row)
    soon.sort(key=lambda r: r["days"])
    past.sort(key=lambda r: r["days"], reverse=True)
    return {"soon": soon[:TOP_N], "past": past[:TOP_N], "days": days}


def ai_billing_on(business: Business) -> bool:
    return bool(business.ai_billing_enabled)


# ---------------------------------------------------------------- dashboard, AI billing, PDF


def dashboard_overview(db: Session, business: Business, today: date) -> dict:
    """The Dashboard's numbers, from the Dashboard's own code (home currency)."""
    from app.api import dashboard as dash  # noqa: PLC0415
    from app.core import dashboard_calc as calc  # noqa: PLC0415
    cur = business.currency
    ni = dash.net_income(calc.COMPARE_FISCAL_YEAR, db, business)
    cf = dash.cash_flow(calc.PERIOD_LAST_12_MONTHS, db, business)
    pl = dash.profit_loss(calc.PERIOD_LAST_12_MONTHS, db, business)
    ex = dash.expenses_breakdown(calc.PERIOD_CURRENT_FISCAL_YEAR, db, business)
    po = dash.payable_owing(db, business)

    def aging_total(a) -> Decimal:
        return sum((Decimal(getattr(a, k)) for k in ("coming_due", "overdue_1_30", "overdue_31_60", "overdue_61_90",
                                                     "overdue_over_90")), Decimal(0))

    def overdue(a) -> Decimal:
        return sum((Decimal(getattr(a, k)) for k in ("overdue_1_30", "overdue_31_60", "overdue_61_90", "overdue_over_90")),
                   Decimal(0))

    owed, owe = po.invoices_payable_to_you, po.bills_you_owe
    return {
        "currency": cur,
        "fy": (ni.current.start, ni.current.end), "prev_fy": (ni.previous.start, ni.previous.end),
        "income": money(ni.current.income, cur), "expenses": money(ni.current.expenses, cur),
        "net": money(ni.current.net_income, cur), "net_value": Decimal(ni.current.net_income),
        "prev_net": money(ni.previous.net_income, cur),
        "cf_start": cf.start, "cf_end": cf.end, "inflow": money(cf.total_inflow, cur), "outflow": money(cf.total_outflow, cur),
        "cf_net": money(Decimal(cf.total_inflow) - Decimal(cf.total_outflow), cur),
        "pl_income": money(pl.total_income, cur), "pl_expenses": money(pl.total_expenses, cur),
        "pl_profit": money(Decimal(pl.total_income) - Decimal(pl.total_expenses), cur),
        "owed_total": money(aging_total(owed), cur), "owed_overdue": money(overdue(owed), cur),
        "owe_total": money(aging_total(owe), cur), "owe_overdue": money(overdue(owe), cur),
        "top_expenses": [(sl.label, money(sl.amount, cur), f"{Decimal(sl.percent):.0f}%") for sl in (ex.slices or [])[:5]],
        "fy_expenses": money(ex.total, cur), "fy_expenses_value": Decimal(ex.total),
        "has_data": bool(ni.has_data or cf.has_data or pl.has_data),
    }


def ai_billing_status(db: Session, business: Business, today: date) -> dict:
    """AI billing on/off and its last run, from the AI billing page's own code."""
    from app.api.ai_billing import _status  # noqa: PLC0415
    st = _status(db, business)
    last = st.get("last_run") or None
    waiting = [i for i in db.query(Invoice).filter(Invoice.business_id == business.id, Invoice.status == InvoiceStatus.DRAFT,
                                                   Invoice.fill_source.isnot(None)).all() if _awaiting(i)]
    out = {"enabled": st["enabled"], "running": st["running"], "reading": st["timesheets_reading"],
           "waiting": len(waiting), "last": None}
    if last:
        out["last"] = {
            "when": nice_date(last.get("finished_at") or last.get("started_at")),
            "time": (last.get("finished_at") or last.get("started_at") or "")[11:16],
            "status": last.get("status"), "error": last.get("error"),
            "trigger": {"switched_on": "when it was switched on", "run_now": "Run now",
                        "new_timesheet": "new timesheets came in"}.get(last.get("trigger") or "", last.get("trigger") or ""),
            "created": [{"number": c.get("number"), "title": c.get("title"), "id": c.get("invoice_id"),
                         "total": money(c.get("total"), c.get("currency")), "review": c.get("review_count") or 0}
                        for c in last.get("created") or []],
            "attention": [{"file": a.get("filename"), "reason": a.get("reason")} for a in last.get("attention") or []],
            "skipped": [{"file": a.get("filename"), "reason": a.get("reason")} for a in last.get("skipped") or []],
        }
    return out


def invoice_pdf(db: Session, business: Business, today: date, number: str) -> dict | None:
    inv = find_invoice(db, business, number)
    if inv is None:
        return None
    names = customer_names(db, business.id)
    return {"id": str(inv.id), "number": inv.invoice_number, "customer": names.get(inv.customer_id, "—"),
            "total": money(inv.total, inv.currency), "archived": inv.deleted_at is not None,
            "status_text": STATUS_TEXT.get(shown_status(inv, today), inv.status.value)}


def dashboard_card(db: Session, business: Business, today: date, card: str, period: str | None = None,
                   compare: str | None = None) -> dict:
    """One Dashboard card, from the Dashboard's own code: "pl", "cash", "net", "expenses" or "owe"."""
    from app.api import dashboard as dash  # noqa: PLC0415
    from app.core import dashboard_calc as calc  # noqa: PLC0415
    cur = business.currency
    out: dict = {"card": card, "currency": cur}
    if card in ("pl", "cash", "expenses"):
        period = period or (calc.PERIOD_CURRENT_FISCAL_YEAR if card == "expenses" else calc.PERIOD_LAST_12_MONTHS)
        out["period"] = period
    if card == "pl":
        r = dash.profit_loss(period, db, business)
        out.update(start=r.start, end=r.end, has_data=r.has_data, income=money(r.total_income, cur),
                   expenses=money(r.total_expenses, cur), result_value=Decimal(r.total_income) - Decimal(r.total_expenses),
                   months=[{"month": m.month, "income": money(m.income, cur), "expenses": money(m.expenses, cur),
                            "value": Decimal(m.income) - Decimal(m.expenses)} for m in r.months])
        out["result"] = money(out["result_value"], cur)
    elif card == "cash":
        r = dash.cash_flow(period, db, business)
        net = Decimal(r.total_inflow) - Decimal(r.total_outflow)
        out.update(start=r.start, end=r.end, has_data=r.has_data, inflow=money(r.total_inflow, cur),
                   outflow=money(r.total_outflow, cur), result=money(net, cur), result_value=net,
                   months=[{"month": m.month, "inflow": money(m.inflow, cur), "outflow": money(m.outflow, cur),
                            "value": Decimal(m.net)} for m in r.months])
    elif card == "expenses":
        r = dash.expenses_breakdown(period, db, business)
        out.update(start=r.start, end=r.end, has_data=r.has_data, total=money(r.total, cur),
                   slices=[(sl.label, money(sl.amount, cur), f"{Decimal(sl.percent):.0f}%") for sl in r.slices or []])
    elif card == "net":
        compare = compare or calc.COMPARE_FISCAL_YEAR
        r = dash.net_income(compare, db, business)
        out["compare"] = compare
        out["has_data"] = r.has_data
        for key, per in (("current", r.current), ("previous", r.previous)):
            out[key] = {"start": per.start, "end": per.end, "income": money(per.income, cur),
                        "expenses": money(per.expenses, cur), "net": money(per.net_income, cur),
                        "value": Decimal(per.net_income)}
    elif card == "owe":
        r = dash.payable_owing(db, business)
        names = (("coming_due", "Not due yet"), ("overdue_1_30", "1–30 days overdue"), ("overdue_31_60", "31–60 days overdue"),
                 ("overdue_61_90", "61–90 days overdue"), ("overdue_over_90", "Over 90 days overdue"))
        for key, a in (("owed", r.invoices_payable_to_you), ("owe", r.bills_you_owe)):
            total = sum((Decimal(getattr(a, k)) for k, _ in names), Decimal(0))
            out[key] = {"total": money(total, cur), "value": total,
                        "buckets": [(label, money(getattr(a, k), cur)) for k, label in names if Decimal(getattr(a, k))]}
        out["has_data"] = True
    return out
