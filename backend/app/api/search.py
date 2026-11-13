"""Search box in the top bar: customers, invoices, estimates, documents,
consultants, payments and timesheets matching what's typed, a few of each,
for jumping straight to them.

Plain database search (no AI): customer name / company / email / other names,
invoice and estimate numbers ("0012" finds INV-0012), PO numbers, document
file names, consultant names (from documents already read), payment
references and amounts, timesheet people and months. Invoices in the Archive
(deleted drafts) are found too and open there. Only this business's records.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from difflib import SequenceMatcher, get_close_matches
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Query
from sqlalchemy import String, and_, cast, false, or_, true
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.db.session import get_db
from app.models.ai_run import AiRun
from app.models.business import Business
from app.models.customer import Customer
from app.models.customer_document import CustomerDocument
from app.models.estimate import Estimate
from app.models.invoice import Invoice, InvoiceLineItem, InvoiceLineItemTax, InvoiceStatus
from app.models.invoice_email import InvoiceEmail
from app.models.notification import Notification
from app.models.payment import Payment
from app.models.reminder import ReminderLog, ReminderRule
from app.models.sales_tax import SalesTax

router = APIRouter(prefix="/api/businesses/{business_id}/search", tags=["search"])

PER_GROUP = 5
DOC_LABEL = {"msa": "MSA", "po": "PO", "sow": "SOW", "rate_card": "Rate card", "other": "Document"}
_UNPAID = {InvoiceStatus.SENT, InvoiceStatus.VIEWED, InvoiceStatus.PARTIALLY_PAID}


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _money(amount, currency: str) -> dict:
    return {"amount": str(amount), "currency": currency}


_APPROVAL_WORDS = re.compile(r"\b(approv\w*|pending|waiting|to approve|ai invoices?|ai bill\w*)\b")
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_UNITS = {"hour": "hr", "day": "day", "week": "week", "month": "month", "fixed": "fixed"}


def _words(q: str) -> list[str]:
    return [w for w in re.split(r"\s+", q.lower()) if w]


def _all_in(words: list[str], hay: str) -> bool:
    return all(w in hay for w in words)


_SCALE = {"k": Decimal(1000), "thousand": Decimal(1000), "hazar": Decimal(1000), "hazaar": Decimal(1000),
          "l": Decimal(100000), "lakh": Decimal(100000), "lac": Decimal(100000), "lakhs": Decimal(100000),
          "cr": Decimal(10000000), "crore": Decimal(10000000), "m": Decimal(1000000), "million": Decimal(1000000)}


def _amount_text(q: str) -> tuple[str, Decimal | None] | None:
    """What was typed as an amount: ("5440", None) for "5,440" / "$5440" / "₹5440" / "INR 5440",
    or ("", 185000) for "1.85 lakh" / "5k" (a scaled amount, matched exactly). None if not an amount."""
    t = re.sub(r"^(usd|inr|eur|gbp|cad|aud|rs\.?)\s*", "", q.strip().lower())
    t = re.sub(r"\s*(usd|inr|eur|gbp|cad|aud|rs|rupees?|dollars?)$", "", t)
    t = t.lstrip("$₹€£").replace(",", "").strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(k|thousand|hazar|hazaar|l|lakh|lakhs|lac|cr|crore|m|million)", t)
    if m:
        try:
            return "", (Decimal(m.group(1)) * _SCALE[m.group(2)]).quantize(Decimal("0.01"))
        except InvalidOperation:
            return None
    if re.fullmatch(r"\d+(\.\d{0,2})?", t):
        return t, None
    return None


def _amount(q: str) -> Decimal | None:
    """ "5440", "5,440.00", "$5440", "₹1,85,000", "1.85 lakh", "5k" -> the number; otherwise None."""
    got = _amount_text(q)
    if not got:
        return None
    text, scaled = got
    if scaled is not None:
        return scaled
    try:
        return Decimal(text.rstrip("."))
    except InvalidOperation:
        return None


def _amount_match(col, q: str):
    """The amount typed: the exact amount, or (3+ digits) amounts that start with it while
    typing ("544" finds 5,440.00 and 5,445.50). False when what's typed isn't an amount."""
    got = _amount_text(q)
    amount = _amount(q)
    if not got or amount is None:
        return false()
    text, scaled = got
    exact = col == amount
    digits = text.split(".")[0]
    if scaled is not None or len(digits) < 3 or digits.startswith("0"):
        return exact
    return or_(exact, cast(col, String).like(text + "%"))


def _awaiting(i: Invoice) -> bool:
    return i.status == InvoiceStatus.DRAFT and bool(((i.fill_source or {}).get("ai") or {}).get("awaiting_approval"))


def _period(t: dict) -> str:
    """ "Oct 2026" (or "1 Oct – 15 Oct 2026") from a timesheet entry's dates."""
    a, b = str(t.get("period_start") or ""), str(t.get("period_end") or "")
    try:
        da = date.fromisoformat(a[:10]) if a else None
        db_ = date.fromisoformat(b[:10]) if b else None
    except ValueError:
        return ""
    d = db_ or da
    if not d:
        return ""
    if da and db_ and (da.month != db_.month or da.day != 1):
        return f"{da.day} {_MONTHS[da.month - 1].title()} – {db_.day} {_MONTHS[db_.month - 1].title()} {db_.year}"
    return f"{_MONTHS[d.month - 1].title()} {d.year}"


def _close(a: str, b: str) -> bool:
    """A typo away: "nortstar" ~ "northstar", "kavia" ~ "kavya"."""
    if len(a) < 4:
        return False
    return SequenceMatcher(None, a, b).ratio() >= 0.8 or SequenceMatcher(None, a, b[: len(a) + 1]).ratio() >= 0.85


def _fuzzy(words: list[str], text: str) -> bool:
    """Every typed word is the start of a word in text, or close to one (spelling mistakes)."""
    tw = re.findall(r"[a-z0-9@.]+", text.lower())
    return bool(words) and all(any(w.startswith(qw) or _close(qw, w) for w in tw) for qw in words)


# "overdue", "north unpaid", "archived invoices": a filtered invoice list
_STATUS_WORDS = {
    "overdue": "overdue", "late": "overdue",
    "unpaid": "unpaid", "outstanding": "unpaid", "receivable": "unpaid", "receivables": "unpaid",
    "draft": "draft", "drafts": "draft",
    "paid": "paid", "sent": "sent", "viewed": "viewed",
    "partial": "partially_paid", "partially": "partially_paid",
    "void": "void", "voided": "void", "cancelled": "void", "canceled": "void",
    "archived": "archived", "archive": "archived", "deleted": "archived",
}
_FILLER = {"invoice", "invoices", "inv", "bill", "bills", "ke", "ki", "ka", "all", "show", "list", "of", "for", "wale", "wali"}
STATUS_LABEL = {"overdue": "Overdue", "unpaid": "Unpaid", "draft": "Draft", "paid": "Paid", "sent": "Sent", "viewed": "Viewed",
                "partially_paid": "Partially paid", "void": "Void", "archived": "Archived (deleted drafts)"}


def _status_query(q: str) -> tuple[str | None, str]:
    """("overdue", "north") from "north overdue invoices"; (None, q) when no status word."""
    toks = q.lower().split()
    status = None
    for t in toks:
        if t in _STATUS_WORDS and (status is None or status == "paid"):
            status = _STATUS_WORDS[t]  # "partially paid" -> partially_paid, not paid
    if status is None:
        return None, q
    rest = [t for t in toks if t not in _STATUS_WORDS and t not in _FILLER]
    return status, " ".join(rest)


# dates: "november", "nov 2026", "last month", "pichle mahine", "this week", "today", "3 nov", "03/11/2026"
_MONTH_NAMES = {**{m: i + 1 for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                                  "september", "october", "november", "december"])},
                **{m: i + 1 for i, m in enumerate(_MONTHS)}, "sept": 9}
_RELATIVE = [
    (r"\b(this|is|current) (month|mahine|mahina)\b", "this_month"),
    (r"\b(last|previous|pichle|pichla|pichhle) (month|mahine|mahina)\b", "last_month"),
    (r"\b(this|is) (week|hafte|hafta)\b", "this_week"),
    (r"\b(last|previous|pichle|pichla|pichhle) (week|hafte|hafta)\b", "last_week"),
    (r"\b(this|is) (year|saal)\b", "this_year"),
    (r"\b(last|previous|pichle|pichla|pichhle) (year|saal)\b", "last_year"),
    (r"\b(today|aaj)\b", "today"),
    (r"\byesterday\b", "yesterday"),
]


def _month_range(y: int, m: int) -> tuple[date, date]:
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def _date_query(text: str, today: date) -> tuple[date, date, str, str] | None:
    """(start, end, label, the rest of the text) for a date or period in what's typed; None if there's none."""
    t = " " + text.lower() + " "
    for rx, kind in _RELATIVE:
        m = re.search(rx, t)
        if not m:
            continue
        rest = (t[: m.start()] + " " + t[m.end():]).strip()
        if kind == "this_month":
            a, b = _month_range(today.year, today.month)
            return a, b, "This month", rest
        if kind == "last_month":
            y, mo = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
            a, b = _month_range(y, mo)
            return a, b, f"{calendar.month_name[mo]} {y}", rest
        if kind == "this_week":
            a = today - timedelta(days=today.weekday())
            return a, a + timedelta(days=6), "This week", rest
        if kind == "last_week":
            a = today - timedelta(days=today.weekday() + 7)
            return a, a + timedelta(days=6), "Last week", rest
        if kind == "this_year":
            return date(today.year, 1, 1), date(today.year, 12, 31), str(today.year), rest
        if kind == "last_year":
            return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31), str(today.year - 1), rest
        if kind == "today":
            return today, today, "Today", rest
        if kind == "yesterday":
            d = today - timedelta(days=1)
            return d, d, "Yesterday", rest
    # an exact date: 2026-11-03, 03/11/2026 (day first), 3 nov [2026], nov 3 [2026]
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", t)
    day = None
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        day = (y, mo, d)
    else:
        m = re.search(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b", t)
        if m:
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            day = (y + 2000 if y < 100 else y, mo, d)
    if day:
        try:
            d = date(*day)
        except ValueError:
            return None
        return d, d, d.strftime("%-d %b %Y"), (t[: m.start()] + " " + t[m.end():]).strip()
    toks = t.split()
    for i, tok in enumerate(toks):
        mo = _MONTH_NAMES.get(tok)
        if not mo:
            continue
        used = {i}
        year = dd = None
        for j in (i + 1, i - 1, i + 2):
            if 0 <= j < len(toks) and j not in used:
                if re.fullmatch(r"20\d\d", toks[j]) and year is None:
                    year = int(toks[j]); used.add(j)
                elif re.fullmatch(r"\d{1,2}(st|nd|rd|th)?", toks[j]) and dd is None and j in (i - 1, i + 1):
                    dd = int(re.sub(r"\D", "", toks[j])); used.add(j)
        if year is None:  # "december" in November: the last one, not next year's
            year = today.year if mo <= today.month else today.year - 1
        rest = " ".join(x for k, x in enumerate(toks) if k not in used)
        if dd:
            try:
                d = date(year, mo, dd)
            except ValueError:
                return None
            return d, d, d.strftime("%-d %b %Y"), rest
        a, b = _month_range(year, mo)
        return a, b, f"{calendar.month_name[mo]} {year}", rest
    return None


def _snippet(text: str, q: str, width: int = 34) -> str:
    """ "…Q4 milestone 2 for Phoenix…" around where q is in text."""
    flat = " ".join(str(text).split())
    at = flat.lower().find(q.lower())
    if at < 0:
        return flat[: width * 2] + ("…" if len(flat) > width * 2 else "")
    a, b = max(0, at - width), min(len(flat), at + len(q) + width)
    return ("…" if a else "") + flat[a:b] + ("…" if b < len(flat) else "")


def _digits(s: str | None) -> str:
    return re.sub(r"\D", "", s or "")


# words the search understands; a typo of one is read as it ("novmber", "overdeu", "unpiad")
_DOC_TYPES = {"msa": "msa", "msas": "msa", "sow": "sow", "sows": "sow", "po": "po", "pos": "po",
              "ratecard": "rate_card", "ratecards": "rate_card"}
_DOC_PHRASES = [(r"\bpurchase orders?\b", "po"), (r"\bstatements? of work\b", "sow"), (r"\brate cards?\b", "rate_card"),
                (r"\bmaster (services? )?agreements?\b", "msa")]
_EMAIL_WORDS = {"email", "emails", "mail", "mails", "reminder", "reminders"}
_HISTORY_WORDS = {"history", "sent", "log", "logs", "bheja", "bheje", "gaya", "gaye", "kab", "when", "failed", "delivered", "gayi"}
_AI_RUN = re.compile(r"\bai\b.*\b(runs?|history|log|logs|banaye|banaya|created|made|kya banaya)\b|\b(billing|ai) runs?\b")
_HOURS = re.compile(r"\b(\d+(?:\.\d+)?)\s*(hours|hour|hrs|hr|h|ghante|ghanta)\b")
_CURRENCIES = {"usd", "inr", "eur", "gbp", "cad", "aud", "sgd", "aed", "jpy", "chf", "nzd", "zar"}


def _vocab(extra: set[str]) -> list[str]:
    words = set(_STATUS_WORDS) | _FILLER | set(_MONTH_NAMES) | set(_DOC_TYPES) | _EMAIL_WORDS | _HISTORY_WORDS | _CURRENCIES | {
        "this", "last", "month", "week", "year", "today", "yesterday", "pichle", "mahine", "hafte", "saal",
        "hours", "invoices", "invoice", "documents", "document", "timesheet", "timesheets", "payments", "payment",
        "consultant", "customer", "customers", "notification", "notifications", "approval", "pending", "billing", "runs"}
    return sorted(w for w in words | extra if len(w) >= 3)


def _fix_typos(q: str, vocab: list[str], keep: set[str]) -> str:
    """Each word that isn't a known word, a name in the data or a number, but is one typo away from a
    known word, is read as that word. Names ("softcom", "rohan") are never changed."""
    out = []
    for t in q.split():
        lo = t.lower()
        if len(lo) < 4 or lo in vocab or any(k.startswith(lo) for k in keep) or re.search(r"\d", lo):
            out.append(t)
            continue
        best = get_close_matches(lo, vocab, n=1, cutoff=0.8)
        out.append(best[0] if best else t)
    return " ".join(out)


def _invoice_status(i: Invoice, today: date) -> str:
    if i.deleted_at is not None and i.status != InvoiceStatus.VOID:
        return "archived"  # a deleted draft, in the Archive
    if _awaiting(i):
        return "to_approve"
    s = i.status.value
    if i.status in _UNPAID and i.due_date and i.due_date < today:
        return "overdue"
    return s


@router.get("")
def search(
    q: str = Query(default="", max_length=100),
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> dict:
    q = " ".join(q.split())
    empty = {"query": q, "customers": [], "invoices": [], "estimates": [], "documents": [], "consultants": [],
             "payments": [], "timesheets": [], "notifications": [], "emails": [], "ai_runs": [],
             "awaiting_approval": None, "invoice_filter": None, "corrected": None}
    if len(q) < 2:
        return empty
    today = date.today()  # noqa: DTZ011

    customers = db.query(Customer).filter(Customer.business_id == business.id).all()
    names = {c.id: (c.company or c.name or "").strip() for c in customers}

    # spelling mistakes in the words search understands ("novmber", "overdeu", "unpiad")
    taxes = db.query(SalesTax).filter(SalesTax.business_id == business.id).all()
    tax_words = {w.lower() for t in taxes for w in (t.abbreviation, t.name) if w} | {"gst", "igst", "cgst", "sgst", "vat", "tax"}
    keep = {w.lower() for c in customers for f in (c.company, c.name, *(c.aliases or [])) if f for w in re.findall(r"[A-Za-z0-9]+", f)}
    typed = q
    q = _fix_typos(q, _vocab(tax_words), keep)
    corrected = q if q.lower() != typed.lower() else None
    like = _like(q)

    # sent emails / reminders ("INV-0012 email", "emails sent", "reminders sent last week"): "sent" here isn't a status
    qtoks = set(q.lower().split())
    email_mode = bool(qtoks & _EMAIL_WORDS) and bool(qtoks & _HISTORY_WORDS or re.search(r"\d", q))
    status, cq = (None, q) if email_mode else _status_query(q)
    period = _date_query(cq, today)
    if period:  # "north november", "paid last month": the rest names the customer
        cq = " ".join(t for t in period[3].split() if t not in _FILLER)

    # document type ("sow", "north msa", "purchase orders")
    doc_type = None
    low = " " + cq.lower() + " "
    for rx, dt in _DOC_PHRASES:
        if re.search(rx, low):
            doc_type, low = dt, re.sub(rx, " ", low)
            break
    toks = low.split()
    if doc_type is None:
        for t in toks:
            if t in _DOC_TYPES:
                doc_type = _DOC_TYPES[t]
                break
    # currency / tax ("usd invoices", "gst wale invoices")
    currency = next((t.upper() for t in toks if t in _CURRENCIES), None)
    tax = next((t for t in toks if t in tax_words), None)
    hours = _HOURS.search(cq.lower())
    strip = set(_DOC_TYPES) | _CURRENCIES | tax_words | (_EMAIL_WORDS | _HISTORY_WORDS if email_mode else set()) | {
        "documents", "document", "docs", "wale", "wali", "with", "in", "ke", "ki", "ka", "invoices", "invoice"}
    rest = [t for t in toks if t not in strip]
    if doc_type or currency or tax or email_mode:
        cq = " ".join(rest)
    if hours:
        cq = _HOURS.sub(" ", cq.lower()).strip()
    ql = cq.lower()
    qwords = _words(cq)

    def fields(c: Customer) -> list[str]:
        return [str(x) for x in (c.company, c.name, c.email, c.billing_address, *(c.aliases or [])) if x]

    # a phone number, as written or just digits ("781 555 0172", "5550172")
    phone_digits = _digits(cq) if re.fullmatch(r"[+\d\s().-]+", cq or "") and len(_digits(cq)) >= 5 else ""
    by_phone = {c.id for c in customers if phone_digits and phone_digits in _digits(c.phone)}
    hits = [c for c in customers if ql and (c.id in by_phone or any(ql in f.lower() for f in fields(c)))]
    if ql and not hits:  # nothing as typed: allow spelling mistakes ("nortstar")
        hits = [c for c in customers if any(_fuzzy(qwords, f) for f in fields(c))]
    # names that start with what's typed first, then live before archived, then A-Z
    hits.sort(key=lambda c: (not names[c.id].lower().startswith(ql), c.archived_at is not None, names[c.id].lower()))
    matched_ids = [c.id for c in hits]

    def cust_sub(c: Customer) -> str:
        if c.id in by_phone:
            return f"Phone {c.phone}"
        if ql and c.billing_address and ql in c.billing_address.lower() and not any(
                ql in str(x).lower() for x in (c.company, c.name, c.email, *(c.aliases or [])) if x):
            return "Address: " + _snippet(c.billing_address, cq)
        return " · ".join(x for x in (c.name if c.company and c.name != c.company else None, c.email) if x)

    out_customers = [{
        "id": str(c.id), "name": names[c.id], "sub": cust_sub(c),
        "archived": c.archived_at is not None, "url": f"/sales/customers/{c.id}",
    } for c in hits[:PER_GROUP]]

    # a status word ("overdue", "north unpaid"): that list of invoices, plus a link to it
    invoice_filter = None
    amount = _amount(q)
    def taxed(i: Invoice) -> bool:
        return any((x.abbreviation or "").lower() == tax or tax in (x.name or "").lower() or tax == "tax"
                   for li in i.line_items for x in li.taxes)

    list_mode = (status or period or currency or tax) and not doc_type and not email_mode and not hours
    if list_mode and (not cq or matched_ids):
        rows = (db.query(Invoice).filter(Invoice.business_id == business.id,
                                         Invoice.customer_id.in_(matched_ids) if cq else true())
                .execution_options(include_archived=True).all())

        def has(i: Invoice) -> bool:
            if period and not (period[0] <= i.issue_date <= period[1]):
                return False
            if currency and (i.currency or "").upper() != currency:
                return False
            if tax and not taxed(i):
                return False
            st = _invoice_status(i, today)
            if not status:  # a date alone: the invoices of that period (not deleted drafts)
                return i.deleted_at is None
            if status == "unpaid":
                return st in ("sent", "viewed", "partially_paid", "overdue") and i.amount_due > 0
            if status == "draft":
                return i.status == InvoiceStatus.DRAFT and i.deleted_at is None
            return st == status

        rows = [i for i in rows if has(i)]
        owed = status in ("unpaid", "overdue", "partially_paid", "sent", "viewed")
        rows.sort(key=lambda i: (i.due_date or today) if owed else today)
        if not owed:
            rows.sort(key=lambda i: (i.issue_date, i.invoice_number), reverse=True)
        totals: dict[str, Decimal] = {}
        for i in rows:
            totals[i.currency] = totals.get(i.currency, Decimal("0")) + (i.amount_due if owed else i.total)
        one = matched_ids[0] if cq and len(matched_ids) == 1 else None
        tab = ({"unpaid": "tab=unpaid", "archived": "tab=archive", "void": "tab=archive&status=void", "draft": "tab=draft"}.get(
            status, f"status={status}") if status else "tab=all")
        who = names.get(one) if one else (cq or None)
        what = " ".join(x for x in (STATUS_LABEL[status] if status else None, currency, "invoices") if x)
        what = what[0].upper() + what[1:]
        title = " · ".join(x for x in (what + (f" with {tax.upper()}" if tax and tax != "tax" else " with tax" if tax else ""),
                                       period[2] if period else None, who) if x)
        invoice_filter = {
            "status": status, "label": STATUS_LABEL[status] if status else "All", "count": len(rows),
            "customer": who, "period": period[2] if period else None,
            "from": period[0].isoformat() if period else None, "to": period[1].isoformat() if period else None,
            "title": f"{title} ({len(rows)})",
            "totals": [{"currency": c, "amount": str(a.quantize(Decimal("0.01")))} for c, a in sorted(totals.items())],
            "owed": owed,
            "url": f"/sales/invoices?{tab}" + (f"&customer={one}" if one else "")
                   + (f"&from={period[0].isoformat()}&to={period[1].isoformat()}" if period else "")
                   + (f"&currency={currency}" if currency else "") + (f"&tax={tax.upper()}" if tax and tax != "tax" else ""),
        }
        invoices = rows[:PER_GROUP]
    else:
        # number, PO, the customer, the amount, or a line ("React Developer"). Void and archived ones too.
        by_customer = Invoice.customer_id.in_(matched_ids) if matched_ids else false()
        by_line = Invoice.id.in_(
            db.query(InvoiceLineItem.invoice_id).filter(or_(InvoiceLineItem.name.ilike(like, escape="\\"),
                                                            InvoiceLineItem.description.ilike(like, escape="\\"))))
        by_amount = or_(_amount_match(Invoice.total, q), _amount_match(Invoice.total - Invoice.amount_paid, q))
        exact_first = (or_(Invoice.total == amount, Invoice.total - Invoice.amount_paid == amount).desc()
                       if amount is not None else Invoice.issue_date.desc())
        # what was written on it: notes, the subheading, the footer, the title; or the terms ("net 30")
        by_text = or_(*(col.ilike(like, escape="\\") for col in (Invoice.notes, Invoice.summary, Invoice.footer, Invoice.title)))
        tm = re.fullmatch(r"(?:net\s*(\d+)|due on receipt|on receipt)(?:\s+(?:terms|invoices?))?", q.lower())
        by_terms = (Invoice.payment_terms == (f"net_{tm.group(1)}" if tm.group(1) else "on_receipt")) if tm else false()
        invoices = (
            db.query(Invoice)
            .filter(Invoice.business_id == business.id,
                    or_(Invoice.invoice_number.ilike(like, escape="\\"), Invoice.po_number.ilike(like, escape="\\"),
                        by_customer, by_line, by_amount, by_text, by_terms))
            .execution_options(include_archived=True)
            .order_by(exact_first, Invoice.issue_date.desc(), Invoice.invoice_number.desc())
            .limit(PER_GROUP)
            .all()
        )

    def line_hit(i: Invoice) -> str | None:
        if ql in (i.invoice_number or "").lower() or ql in (i.po_number or "").lower() or i.customer_id in matched_ids:
            return None
        for li in i.line_items:
            for t in (li.name, li.description):
                if t and q.lower() in t.lower():
                    return t.strip()[:80]
        return None

    def text_hit(i: Invoice) -> str | None:
        """Where q was found in what was written on the invoice: "Notes: …milestone 2…"."""
        if ql in (i.invoice_number or "").lower() or ql in (i.po_number or "").lower() or i.customer_id in matched_ids:
            return None
        for label, t in (("Subheading", i.summary), ("Notes", i.notes), ("Footer", i.footer), ("Title", i.title)):
            if t and q.lower() in t.lower():
                return f"{label}: {_snippet(t, q)}"
        return None

    out_invoices = [{
        "id": str(i.id), "number": i.invoice_number, "customer": names.get(i.customer_id, ""),
        "status": _invoice_status(i, today), "due_date": i.due_date.isoformat() if i.due_date else None,
        "po_number": i.po_number, "void_reason": i.void_reason_label if i.status == InvoiceStatus.VOID else None,
        "line": None if (status or period) else line_hit(i),
        "found": None if (status or period) else text_hit(i), "amount_due": str(i.amount_due),
        **_money(i.total, i.currency),
        "url": (f"/sales/invoices?tab=archive&q={i.invoice_number}"
                if i.deleted_at is not None and i.status != InvoiceStatus.VOID else f"/sales/invoices/{i.id}"),
    } for i in invoices]

    by_customer = Estimate.customer_id.in_(matched_ids) if matched_ids else false()
    estimates = (
        db.query(Estimate)
        .filter(Estimate.business_id == business.id,
                or_(Estimate.estimate_number.ilike(like, escape="\\"), Estimate.customer_ref.ilike(like, escape="\\"), by_customer,
                    _amount_match(Estimate.total, q)))
        .order_by((Estimate.total == amount).desc() if amount is not None else Estimate.issue_date.desc(),
                  Estimate.issue_date.desc(), Estimate.estimate_number.desc())
        .limit(PER_GROUP)
        .all()
    )
    out_estimates = [{
        "id": str(e.id), "number": e.estimate_number, "customer": names.get(e.customer_id, ""),
        "status": e.status.value, "expiry_date": e.expiry_date.isoformat() if e.expiry_date else None,
        **_money(e.total, e.currency), "url": f"/sales/estimates/{e.id}",
    } for e in estimates]

    words = _words(q)
    read = (db.query(CustomerDocument)
            .filter(CustomerDocument.business_id == business.id, CustomerDocument.status == "extracted",
                    CustomerDocument.doc_type != "timesheet",
                    or_(CustomerDocument.customer_id.isnot(None), CustomerDocument.upload_source == "inbox"))
            .order_by(CustomerDocument.uploaded_at.desc()).all())

    # contract documents (timesheets live on Bill From Timesheets): file name, PO, the customer,
    # the type ("sow", "north msa"), the end client, or a start / end date in a period ("ending april 2027")
    def doc_out(d: CustomerDocument, note: str | None = None) -> dict:
        who = names.get(d.customer_id) if d.customer_id else None
        return {"id": str(d.id), "filename": d.original_filename, "doc_type": d.doc_type,
                "sub": " · ".join(x for x in (DOC_LABEL.get(d.doc_type, "Document"), who or "Not filed yet", note) if x),
                "url": f"/sales/customers/{d.customer_id}?tab=documents" if d.customer_id else "/sales/documents"}

    found: dict[str, dict] = {}
    if doc_type and period:
        pass  # the type in that period: found below, with the date that matched
    elif doc_type:
        for d in (db.query(CustomerDocument)
                  .filter(CustomerDocument.business_id == business.id, CustomerDocument.doc_type == doc_type,
                          or_(CustomerDocument.customer_id.isnot(None), CustomerDocument.upload_source == "inbox"),
                          CustomerDocument.customer_id.in_(matched_ids) if cq else true())
                  .order_by(CustomerDocument.uploaded_at.desc()).limit(PER_GROUP)):
            found.setdefault(str(d.id), doc_out(d))
    else:
        by_customer = CustomerDocument.customer_id.in_(matched_ids) if matched_ids else false()
        for d in (db.query(CustomerDocument)
                  .filter(CustomerDocument.business_id == business.id, CustomerDocument.doc_type != "timesheet",
                          or_(CustomerDocument.customer_id.isnot(None), CustomerDocument.upload_source == "inbox"),
                          or_(CustomerDocument.original_filename.ilike(like, escape="\\"),
                              cast(CustomerDocument.extracted_data["po_number"], String).ilike(like, escape="\\"), by_customer))
                  .order_by(CustomerDocument.uploaded_at.desc()).limit(PER_GROUP)):
            found.setdefault(str(d.id), doc_out(d))
    ewords = _words(cq) if (doc_type or period) else words
    for d in read:
        if len(found) >= PER_GROUP * 2:
            break
        values = d.extracted_data or {}
        rows_ = [r for r in values.get("resources") or [] if isinstance(r, dict)]
        if ewords and not period:  # the end client ("lakeview")
            for ec in {str(r.get("end_client")).strip() for r in rows_ if r.get("end_client")}:
                if _all_in(ewords, ec.lower()) or _fuzzy(ewords, ec):
                    if not doc_type or d.doc_type == doc_type:
                        found.setdefault(str(d.id), doc_out(d, f"End client: {ec}"))
        if period:  # a contract date in the period
            if cq and d.customer_id not in matched_ids:
                continue
            if doc_type and d.doc_type != doc_type:
                continue
            dates = [("Signed", values.get("agreement_date")), ("Starts", values.get("valid_from")), ("Ends", values.get("valid_to"))]
            dates += [(lab, r.get(k)) for r in rows_ for lab, k in (("Starts", "start_date"), ("Ends", "end_date"))]
            for lab, v in dates:
                try:
                    dv = date.fromisoformat(str(v)[:10]) if v else None
                except ValueError:
                    dv = None
                if dv and period[0] <= dv <= period[1]:
                    found.setdefault(str(d.id), doc_out(d, f"{lab} {dv.strftime('%-d %b %Y')}"))
                    break
    out_docs = list(found.values())[:PER_GROUP]

    # consultants named on documents already read (PO / SOW / MSA / rate card)
    people: dict[tuple, dict] = {}
    for d in read:
        values = d.extracted_data or {}
        for r in values.get("resources") or []:
            if not isinstance(r, dict) or not r.get("name") or str(r.get("kind") or "person") != "person":
                continue
            name = str(r["name"]).strip()
            if not (_all_in(words, name.lower()) or _fuzzy(words, name)):
                continue
            key = (name.lower(), d.customer_id)
            if key in people:
                continue  # newest document first
            rate, unit = r.get("rate"), _UNITS.get(str(r.get("rate_unit") or ""), "")
            cur = values.get("currency") or ""
            rate_txt = f"{cur} {rate}/{unit}".strip() if rate not in (None, "") and unit and unit != "fixed" else (
                f"{cur} {rate}".strip() if rate not in (None, "") else "")
            who = names.get(d.customer_id) if d.customer_id else None
            people[key] = {
                "id": f"{d.id}:{len(people)}", "name": name,
                "sub": " · ".join(x for x in (str(r.get("role") or "").strip() or None, rate_txt or None,
                                              f"{DOC_LABEL.get(d.doc_type, 'Document')} of {who}" if who else d.original_filename) if x),
                "customer": who, "end_client": r.get("end_client"),
                "url": f"/sales/customers/{d.customer_id}?tab=documents" if d.customer_id else "/sales/documents",
            }
    out_people = list(people.values())[:PER_GROUP]

    # payments: reference / note, or the amount; with a date ("paid last month"), the payments received then
    pay_where = (and_(Payment.payment_date >= period[0], Payment.payment_date <= period[1],
                      Invoice.customer_id.in_(matched_ids) if cq else true())
                 if period and (not cq or matched_ids) else
                 or_(Payment.reference.ilike(like, escape="\\"), Payment.notes.ilike(like, escape="\\"),
                     _amount_match(Payment.amount, q)))
    pay_q = (db.query(Payment, Invoice).join(Invoice, Invoice.id == Payment.invoice_id)
             .filter(Payment.business_id == business.id, pay_where)
             .execution_options(include_archived=True)
             .order_by((Payment.amount == amount).desc() if amount is not None else Payment.payment_date.desc(),
                       Payment.payment_date.desc()).limit(PER_GROUP).all())
    out_payments = [{
        "id": str(pm.id), "amount": str(pm.amount), "currency": inv.currency, "date": pm.payment_date.isoformat(),
        "method": pm.method.value, "reference": pm.reference, "invoice_number": inv.invoice_number,
        "customer": names.get(inv.customer_id, ""), "url": f"/sales/invoices/{inv.id}",
    } for pm, inv in pay_q]

    # timesheets: the people on them, the month, the file name ("kavya oct"), the hours ("160 hours")
    want_hours = Decimal(hours.group(1)) if hours else None
    ts_words = _words(_HOURS.sub(" ", q.lower())) if hours else words

    def num(v) -> Decimal | None:
        try:
            return Decimal(str(v)) if v not in (None, "") else None
        except InvalidOperation:
            return None

    out_ts = []
    for d in (db.query(CustomerDocument)
              .filter(CustomerDocument.business_id == business.id, CustomerDocument.doc_type == "timesheet")
              .order_by(CustomerDocument.uploaded_at.desc()).limit(500)):
        entries = [t for t in ((d.extracted_data or {}).get("timesheets") or []) if isinstance(t, dict)]
        who_on = sorted({str(t.get("name")).strip() for t in entries if t.get("name")})
        periods = sorted({p for p in (_period(t) for t in entries) if p})
        hay = " ".join([d.original_filename, *who_on, *periods, names.get(d.customer_id, "") if d.customer_id else ""]).lower()
        hrs = None
        if want_hours is not None:
            for t in entries:
                reg, ot = num(t.get("regular_hours")), num(t.get("overtime_hours"))
                if want_hours in {x for x in (reg, ot, (reg or 0) + (ot or 0) if reg is not None or ot is not None else None) if x is not None}:
                    tot = (reg or 0) + (ot or 0)
                    hrs = f"{tot.normalize():f} hrs" + (f" ({ot.normalize():f} overtime)" if ot else "")
                    break
            if hrs is None:
                continue
        if ts_words and not (_all_in(ts_words, hay) or _fuzzy(ts_words, hay)):
            continue
        if not ts_words and want_hours is None:
            continue
        out_ts.append({
            "id": str(d.id), "filename": d.original_filename,
            "sub": " · ".join(x for x in (", ".join(who_on[:3]) or None, ", ".join(periods[:2]) or None, hrs,
                                          names.get(d.customer_id) if d.customer_id else "Customer not picked yet") if x),
            "url": "/sales/bill-from-timesheets",
        })
        if len(out_ts) >= PER_GROUP:
            break

    # "approval" / "pending": the AI invoices waiting for you
    awaiting = None
    if _APPROVAL_WORDS.search(q.lower()):
        awaiting = sum(1 for i in db.query(Invoice).filter(Invoice.business_id == business.id,
                                                           Invoice.status == InvoiceStatus.DRAFT).all() if _awaiting(i))

    # sent emails and reminders: "INV-0012 email", "reminders sent", "north emails last month"
    out_emails = []
    if email_mode:
        num_m = re.search(r"(?:inv-?)?0*(\d+)", cq.lower())
        inv_filter = []
        if cq and matched_ids:
            inv_filter.append(Invoice.customer_id.in_(matched_ids))
        elif num_m:
            inv_filter.append(Invoice.invoice_number.ilike(f"%{num_m.group(1)}", escape="\\"))
        elif cq:
            inv_filter.append(false())
        want_reminders = bool(re.search(r"\breminders?\b", q.lower()))
        want_emails = bool(re.search(r"\b(emails?|mails?)\b", q.lower())) or not want_reminders
        events = []
        if want_emails:
            qe = (db.query(InvoiceEmail, Invoice).join(Invoice, Invoice.id == InvoiceEmail.invoice_id)
                  .filter(InvoiceEmail.business_id == business.id, *inv_filter).execution_options(include_archived=True))
            if period:
                qe = qe.filter(InvoiceEmail.sent_at >= period[0], InvoiceEmail.sent_at < period[1] + timedelta(days=1))
            for e, inv in qe.order_by(InvoiceEmail.sent_at.desc()).limit(PER_GROUP).all():
                to = ", ".join(e.to or [])
                events.append((e.sent_at, {
                    "id": f"e:{e.id}",
                    "title": f"{inv.invoice_number} emailed to {to}" if e.status == "sent" else f"{inv.invoice_number}: email to {to} failed",
                    "at": e.sent_at.isoformat(), "status": e.status, "kind": "email",
                    "sub": names.get(inv.customer_id, ""), "url": f"/sales/invoices/{inv.id}"}))
        if want_reminders:
            qr = (db.query(ReminderLog, Invoice, ReminderRule).join(Invoice, Invoice.id == ReminderLog.invoice_id)
                  .join(ReminderRule, ReminderRule.id == ReminderLog.reminder_rule_id)
                  .filter(ReminderLog.business_id == business.id, *inv_filter).execution_options(include_archived=True))
            if period:
                qr = qr.filter(ReminderLog.sent_at >= period[0], ReminderLog.sent_at < period[1] + timedelta(days=1))
            for r, inv, rule in qr.order_by(ReminderLog.sent_at.desc()).limit(PER_GROUP).all():
                events.append((r.sent_at, {
                    "id": f"r:{r.id}",
                    "title": f"Reminder for {inv.invoice_number}" + (f" ({rule.label})" if rule.label else ""),
                    "at": r.sent_at.isoformat(), "status": r.status, "kind": "reminder",
                    "sub": names.get(inv.customer_id, ""), "url": f"/sales/invoices/{inv.id}"}))
        out_emails = [e for _, e in sorted(events, key=lambda x: x[0], reverse=True)][:PER_GROUP]

    # AI billing runs: "ai runs", "ai history", "AI ne kya banaya"
    out_runs = []
    if _AI_RUN.search(q.lower()):
        qa = db.query(AiRun).filter(AiRun.business_id == business.id)
        if period:
            qa = qa.filter(AiRun.started_at >= period[0], AiRun.started_at < period[1] + timedelta(days=1))
        for r in qa.order_by(AiRun.started_at.desc()).limit(PER_GROUP).all():
            made, att, skip = r.created or [], r.attention or [], r.skipped or []
            if r.status == "failed":
                title = "AI run failed" + (f": {r.error[:80]}" if r.error else "")
            elif r.status == "running":
                title = "AI run in progress"
            else:
                title = f"AI run · {len(made)} invoice{'s' if len(made) != 1 else ''} created"
            nums = ", ".join(str(m.get("number")) for m in made[:3] if m.get("number"))
            out_runs.append({
                "id": str(r.id), "title": title, "at": r.started_at.isoformat(), "status": r.status,
                "sub": " · ".join(x for x in (nums or None, f"{len(att)} need you" if att else None,
                                              f"{len(skip)} already billed" if skip else None) if x),
                "url": (f"/sales/invoices/{made[0]['invoice_id']}" if len(made) == 1 and made[0].get("invoice_id")
                        else "/sales/invoices/new?mode=ai"),
            })

    # notifications: what the app told you ("failed", "couldn't be read", "INV-0012 was voided")
    notes_q = (db.query(Notification)
               .filter(Notification.business_id == business.id,
                       and_(*(Notification.message.ilike(_like(w), escape="\\") for w in words)) if words else false())
               .order_by(Notification.created_at.desc()).limit(PER_GROUP).all())
    out_notes = [{"id": str(n.id), "message": n.message, "at": n.created_at.isoformat(), "read": n.read_at is not None,
                  "url": n.link or "/notifications"} for n in notes_q]

    return {"query": q, "customers": out_customers, "invoices": out_invoices, "estimates": out_estimates,
            "documents": out_docs, "consultants": out_people, "payments": out_payments, "timesheets": out_ts,
            "notifications": out_notes, "emails": out_emails, "ai_runs": out_runs,
            "awaiting_approval": awaiting, "invoice_filter": invoice_filter, "corrected": corrected}
