"""Does an emailed attachment look like a timesheet? Decided here, on this
machine, BEFORE anything is sent to the AI, so that when a whole inbox is
read only likely timesheets reach Groq.

Signals, strongest first (any one is enough):
  1. the file's own text (Excel / CSV / Word / PDF read locally) says so:
     timesheet words, or hours next to dates / weekdays
  2. it names one of your consultants (from your POs / SOWs / earlier timesheets)
  3. the file name says so ("Timesheet_Oct", "TS_Priya", "hours.xlsx")
  4. the subject or the email text says so ("Please find my timesheet"),
     unless the file name clearly says it's something else (an invoice, a payslip)
  5. a photo / scan (no text to read here): taken when the email or name says
     timesheet, it names a consultant, or the sender has sent timesheets
     before or writes from one of your customers' domains

Anything not taken is listed (with "Take this file"), never silently lost.
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

# "timesheet", "time sheet", "time-sheet", "timecard", "time report", "hours worked", "attendance" ...
_WORDS = re.compile(
    r"time[\s_\-]?sheets?|time[\s_\-]?cards?|time[\s_\-]?reports?|time[\s_\-]?logs?|hours?[\s_\-]?(?:worked|sheet|report|log|summary)"
    r"|billable[\s_\-]?hours|work(?:ed)?[\s_\-]?hours|attendance|monthly[\s_\-]?hours|weekly[\s_\-]?hours|t\s?/\s?s\b",
    re.IGNORECASE,
)
# In a file name only: "TS_Oct", "Priya-TS", "hrs"
_NAME_SHORT = re.compile(r"(?:^|[\s_\-.(])(?:ts|hrs|hours)(?:$|[\s_\-.)\d])", re.IGNORECASE)
# File names that are clearly something else
_OTHER = re.compile(
    r"invoice|inv[\s_\-]?\d|receipt|payslip|pay[\s_\-]?slip|salary|bank|statement|offer[\s_\-]?letter|resume|\bcv\b"
    r"|agreement|contract|\bnda\b|\bmsa\b|\bsow\b|purchase[\s_\-]?order|\bpo[\s_\-]?\d|tax|form[\s_\-]?16|w[\s_\-]?9|aadhaar|pan[\s_\-]?card"
    r"|passport|ticket|boarding|itinerary|menu|brochure|newsletter|presentation|deck",
    re.IGNORECASE,
)
# Contracts / orders / agreements name consultants and rates too, but aren't timesheets.
_CONTRACT = re.compile(
    r"statement\s+of\s+work|purchase\s+order|master\s+(?:service|services|subcontract\w*)\s+agreement"
    r"|terms\s+and\s+conditions|this\s+agreement|hereby\s+agree|in\s+witness\s+whereof|indemnif"
    # invoices / bills: they quote hours and "approved timesheets" too
    r"|invoice\s*(?:number|no\.?|#)|amount\s+due|balance\s+due|sub\s?total",
    re.IGNORECASE,
)
_HOURS = re.compile(r"\bhours?\b|\bhrs?\b|\bregular\b|\bovertime\b|\bOT\b|\bdays?\s+worked\b", re.IGNORECASE)
_DATE = re.compile(
    r"\b\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b"
    r"|\b\d{1,2}[\s\-](?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s\-,]*\d{0,4}\b"
    r"|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}\b",
    re.IGNORECASE,
)
_WEEKDAY = re.compile(r"\b(?:mon|tue|wed|thu|fri|sat|sun)(?:day|sday|nesday|rsday|urday)?\b", re.IGNORECASE)
_TEXT_EXT = {"xlsx", "xlsm", "csv", "tsv", "txt", "docx", "pdf"}
_IMAGE_EXT = {"jpg", "jpeg", "png", "heic", "webp", "tif", "tiff", "gif", "bmp"}


@dataclass
class Context:
    """What is known about the email and the business, for every attachment of one email."""
    subject: str = ""
    body: str = ""
    sender: str = ""
    people: set[str] = field(default_factory=set)  # consultant names, lower case
    known_senders: set[str] = field(default_factory=set)  # sent a timesheet before
    customer_domains: set[str] = field(default_factory=set)


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _mentions_person(text: str, people: set[str]) -> str | None:
    low = " ".join(text.lower().split())
    for p in people:
        if p and p in low:
            return p
    return None


def local_text(filename: str, data: bytes) -> str:
    """The file's text, read on this machine (no AI). Empty for photos / scans."""
    from app.core.document_text import extract_text

    ext = _ext(filename)
    if ext not in _TEXT_EXT:
        return ""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"file.{ext}"
        path.write_bytes(data)
        try:
            result = extract_text(path, filename)
        except Exception:  # noqa: BLE001 — unreadable here: decided by the other signals
            return ""
    return (result.text or "")[:60000]


def _text_says_timesheet(text: str) -> str | None:
    if not text:
        return None
    head = text[:20000]
    contract = bool(_CONTRACT.search(head))
    # A contract mentions "timesheets" too ("invoice with approved timesheets"):
    # then only a title near the top counts.
    if _WORDS.search(head[:150] if contract else head):
        return "the file says it's a timesheet"
    if _HOURS.search(head) and not contract:
        # rows of days: at least 5 lines that carry a date or a weekday
        day_lines = sum(1 for line in head.splitlines() if _DATE.search(line) or _WEEKDAY.search(line))
        if day_lines >= 5:
            return "the file lists hours by date"
    return None


def looks_like_timesheet(filename: str, data: bytes, ctx: Context, text: str | None = None) -> tuple[bool, str]:
    """(take it?, why). `text` can be passed if already read."""
    name = filename or ""
    text = local_text(name, data) if text is None else text
    other_name = bool(_OTHER.search(Path(name).stem))

    why = _text_says_timesheet(text)
    if why:
        return True, why
    contract = bool(_CONTRACT.search(text[:20000]))
    person = None if contract else _mentions_person(text, ctx.people)
    if person:
        return True, f"it names {person.title()}"
    if not other_name and (_WORDS.search(name) or _NAME_SHORT.search(Path(name).stem)):
        return True, "the file name says it's a timesheet"

    mail_words = bool(_WORDS.search(ctx.subject) or _WORDS.search(ctx.body[:5000]))
    mail_person = _mentions_person(f"{ctx.subject} {ctx.body[:5000]}", ctx.people)
    readable = bool(text.strip())
    if readable:
        # The file was read and says nothing about hours: only the email vouches for it.
        if (mail_words or mail_person) and not other_name and not contract and _HOURS.search(text[:20000]):
            return True, "the email says it's a timesheet and the file has hours"
        if contract:
            return False, "Looks like a contract, PO, SOW or invoice, not a timesheet."
        return False, "Doesn't look like a timesheet (no timesheet words, hours by date or consultant name in it)."

    # A photo / scan / old format: nothing to read here.
    is_image = _ext(name) in _IMAGE_EXT or _ext(name) == "pdf"
    if other_name:
        return False, "The file name says it's something else, not a timesheet."
    if mail_words or mail_person:
        return True, "the email says it's a timesheet"
    domain = ctx.sender.rpartition("@")[2]
    if is_image and (ctx.sender in ctx.known_senders or (domain and domain in ctx.customer_domains)):
        return True, "a scan / photo from someone who sends you timesheets"
    return False, "A photo or scan with nothing saying it's a timesheet."


def business_context(db, business_id) -> dict:
    """Consultant names, senders who sent timesheets before, customers' email domains."""
    from app.core.document_assign import FREE_MAIL
    from app.models.customer import Customer
    from app.models.customer_document import CustomerDocument
    from app.models.email_intake import EmailMessage

    people: set[str] = set()
    for (data,) in db.query(CustomerDocument.extracted_data).filter(
            CustomerDocument.business_id == business_id, CustomerDocument.extracted_data.isnot(None)):
        for key in ("resources", "timesheets"):
            for row in (data or {}).get(key) or []:
                n = row.get("name") if isinstance(row, dict) else None
                n = " ".join(str(n or "").lower().split())
                if len(n) >= 5 and " " in n:
                    people.add(n)
    senders = {s for (s,) in db.query(EmailMessage.sender).filter(
        EmailMessage.business_id == business_id, EmailMessage.status == "taken") if s}
    domains = set()
    for (mail,) in db.query(Customer.email).filter(Customer.business_id == business_id):
        d = str(mail or "").rpartition("@")[2].strip().lower()
        if d and d not in FREE_MAIL:
            domains.add(d)
    return {"people": people, "known_senders": senders, "customer_domains": domains}


def body_text(msg) -> str:
    """The email's own text (plain, or HTML stripped), for timesheet words."""
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
        text = part.get_content() if part is not None else ""
    except Exception:  # noqa: BLE001
        return ""
    if part is not None and part.get_content_type() == "text/html":
        text = re.sub(r"<[^>]+>", " ", text)
    return str(text)[:20000]
