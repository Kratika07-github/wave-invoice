"""Pick names, months, invoice numbers, statuses and periods out of a question.

Each one found is replaced by a placeholder (<customer>, <person>, <month>,
<invoice>, <period>) so the intent matcher sees "<customer> ki overdue
invoices" whichever customer was named.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from datetime import date, timedelta
from difflib import SequenceMatcher

from app.assistant.normalize import normalize

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4, "may": 5,
    "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}

# Words that are never part of a name we try to match.
STOP = {
    "invoice", "bill", "billing", "timesheet", "rate", "payment", "the", "ka", "ki", "ke", "ko", "se", "me", "mein",
    "hai", "kya", "kitna", "kaunse", "and", "aur", "of", "for", "to", "in", "is", "on", "a", "an", "my", "show",
    "dikhao", "batao", "please", "customer", "client", "consultant", "status", "list", "all", "sab", "abhi", "tak",
    "month", "mahine", "date", "due", "paid", "draft", "sent", "overdue", "po", "hours", "kab", "kyun", "nahi",
    "bana", "aaya", "aayi", "kiska", "uska", "iska", "uski", "iski", "total", "amount", "contract", "terms", "pending",
    "last", "this", "next", "pichle", "agle", "new", "old", "inc", "llc", "ltd", "pvt", "co", "corp", "solutions",
    "systems", "technologies", "technology", "tech", "apps", "services", "group", "limited", "india", "global",
    "approve", "reject", "archive", "restore", "email", "mail", "wala", "wali", "wale", "kar", "karo", "do",
}

STATUS_WORDS = [
    # (normalize() turns "restored" into "restore"; "restore karo" is an action, caught before this matters)
    ("restored", r"\brestore\b(?! (karo|kar do|kardo|it|kaise|kare|karna))|\bwapas (aayi|aaye|aai|laayi|layi|lai)\b|\bwapas aa gayi\b"),
    ("partially_paid", r"\bpartial(ly)?( paid)?\b|\bpart paid\b|\bthoda paid\b"),
    ("to_approve", r"\b(to approve|approval pending|awaiting approval|approve (karna|krna|baaki))\b"),
    ("overdue", r"\boverdue\b|\blate\b|\bdue nikal|\bpast due\b"),
    ("unpaid", r"\bunpaid\b|\bnot paid\b|\bpaid nahi\b|\bpending payment\b|\bopen\b|\boutstanding\b"),
    ("paid", r"\bpaid\b|\bclear ho gay|\bmil gay"),
    ("draft", r"\bdrafts?\b"),
    ("sent", r"\bsent\b|\bbheji\b|\bbhej di"),
    ("viewed", r"\bviewed\b|\bdekh li"),
    ("void", r"\b(void|voided|cancel(l)?ed)\b"),
]


@dataclass
class Slots:
    invoice: str | None = None
    month: tuple[int, int] | None = None
    period: tuple[date, date, str] | None = None  # start, end, label
    status: str | None = None
    customer_id: object = None
    customer: str | None = None
    customer_options: list[tuple[object, str]] = field(default_factory=list)  # when a name matched more than one
    person: str | None = None
    person_options: list[str] = field(default_factory=list)
    days: int | None = None
    po: str | None = None  # a PO number to look for ("PO-SS-2026-118 wali invoice")
    amount: Decimal | None = None  # an amount to look for ("11780 wali invoice")
    document_id: object = None  # an uploaded file named in the question
    document: str | None = None
    document_options: list[tuple[object, str]] = field(default_factory=list)
    text: str = ""  # the question with placeholders

    def as_dict(self) -> dict:
        return {k: v for k, v in {
            "invoice": self.invoice, "month": list(self.month) if self.month else None,
            "status": self.status, "customer_id": str(self.customer_id) if self.customer_id else None,
            "customer": self.customer, "person": self.person, "days": self.days,
            "period": [self.period[0].isoformat(), self.period[1].isoformat(), self.period[2]] if self.period else None,
        }.items() if v is not None}


def _shift(month: tuple[int, int], n: int) -> tuple[int, int]:
    i = month[0] * 12 + (month[1] - 1) + n
    return i // 12, i % 12 + 1


def _month_end(m: tuple[int, int]) -> date:
    y, mo = _shift(m, 1)
    return date(y, mo, 1) - timedelta(days=1)


_ORD = r"(?:st|nd|rd|th)?"


def _mname() -> str:
    return "|".join(sorted(MONTHS, key=len, reverse=True))


def _date_tokens(t: str) -> list[tuple[int, int, int | None, int, int | None]]:
    """Every date written in the text: (start, end, year or None, month, day)."""
    names = _mname()
    pats = [
        (rf"\b(20\d\d)-(\d{{1,2}})-(\d{{1,2}})\b", ("y", "m", "d")),
        (rf"\b(\d{{1,2}})[/-](\d{{1,2}})(?:[/-](20\d\d|\d\d))?\b(?![/-]?\d)", ("d", "m", "y")),
        (rf"\b(\d{{1,2}}){_ORD}\s(?:of\s)?({names})\b(?:\s*,?\s*(20\d\d))?", ("d", "mn", "y")),
        (rf"\b({names})\s(\d{{1,2}}){_ORD}\b(?!\d)(?:\s*,?\s*(20\d\d))?", ("mn", "d", "y")),
    ]
    found = []
    for pat, order in pats:
        for m in re.finditer(pat, t):
            if any(not (m.end() <= a or m.start() >= b) for a, b, *_ in found):
                continue
            v = dict(zip(order, m.groups()))
            mo = MONTHS[v["mn"]] if "mn" in v else int(v["m"])
            day = int(v["d"])
            yr = v.get("y")
            yr = (int(yr) + 2000 if len(yr) == 2 else int(yr)) if yr else None
            if 1 <= mo <= 12 and 1 <= day <= 31:
                found.append((m.start(), m.end(), yr, mo, day))
    return sorted(found)


def _to_date(yr: int | None, mo: int, day: int, today: date, not_after: date | None = None) -> date | None:
    limit = not_after or today
    for y in ([yr] if yr else [limit.year, limit.year - 1]):
        try:
            d = date(y, mo, day)
        except ValueError:
            continue
        if yr or d <= limit:
            return d
    return None


def _nice(d: date) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


def find_dates(text: str, today: date) -> tuple[tuple[date, date, str] | None, str]:
    """A day ("2 nov", "31/10") or a range ("2 nov se 7 nov", "from 1 oct to 15 oct") -> (start, end, label)."""
    toks = _date_tokens(text)
    if not toks:
        return None, text
    t = text
    if len(toks) >= 2:
        (a1, b1, y1, m1, d1), (a2, b2, y2, m2, d2) = toks[0], toks[1]
        if re.fullmatch(r"\s*(se|to|till|until|upto|and|-|–)\s*", t[b1:a2]):
            start = _to_date(y1 or y2, m1, d1, today)  # the latest start that has begun
            end = None
            if start:
                try:
                    end = date(y2 or start.year, m2, d2)
                    if end < start and not y2:  # "25 dec se 5 jan"
                        end = date(start.year + 1, m2, d2)
                except ValueError:
                    end = None
            if start and end:
                if start > end:
                    start, end = end, start
                t = t[:a1] + " <month> " + t[b2:]
                t = re.sub(r"\b(from|between)\s+<month>", "<month>", t)
                t = re.sub(r"<month>\s+tak\b", "<month>", t)
                return (start, end, f"from {_nice(start)} to {_nice(end)}"), t
    a, b, y, mo, d = toks[0]
    day = _to_date(y, mo, d, today)
    if not day:
        return None, text
    return (day, day, f"on {_nice(day)}"), t[:a] + " <month> " + t[b:]


def find_po(text: str) -> tuple[str | None, str]:
    """A PO number to look for in invoices -> (po, text)."""
    po = None
    t = text
    m = re.search(r"\bpo(?:\s*(?:no|number|num))?\s*[:#]?\s*([a-z0-9][a-z0-9/-]*\d[a-z0-9/-]*)", t) \
        or re.search(r"\b(po-[a-z0-9/-]*\d[a-z0-9/-]*)", t)
    if m:
        po = m.group(1)
        t = t[:m.start()] + " " + t[m.end():]
    return po, re.sub(r"\s+", " ", t).strip()


def find_amount(text: str) -> tuple[Decimal | None, str]:
    """An amount to look for in invoices ("11780 wali invoice", "of ₹11,780") -> (amount, text)."""
    t = text
    amount = None
    num = r"(\d{1,3}(?:[ ,]\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    m = re.search(rf"(?:₹|\$|\brs\.?|\binr|\busd)\s?{num}", t) \
        or re.search(rf"\b(?:amount|worth|total)\s(?:of\s)?{num}", t) \
        or re.search(rf"\b{num}(?=\s(?:wali|wala|waali|wale|ka|ki|ke)\s(?:invoice|bill))", t)
    if m:
        try:
            v = Decimal(m.group(1).replace(" ", "").replace(",", ""))
        except Exception:  # noqa: BLE001
            v = None
        if v is not None and v >= 100:
            amount = v
            t = t[:m.start()] + " " + t[m.end():]
    return amount, re.sub(r"\s+", " ", t).strip()


def find_months(text: str, today: date) -> tuple[tuple[int, int] | None, tuple[date, date, str] | None, str]:
    """(month, period, text with placeholders)."""
    this = (today.year, today.month)
    t = text
    month = None
    period = None
    rel = [
        (r"\b(is|this|current|chalu) (mahine|month)\b|\bthis months?\b", this),
        (r"\b(pichle|last|previous|prev) (mahine|month)\b|\blast months?\b", _shift(this, -1)),
        (r"\b(agle|next) (mahine|month)\b", _shift(this, 1)),
    ]
    for pat, m in rel:
        if re.search(pat, t):
            month = m
            t = re.sub(pat, " <month> ", t)
            break
    if month is None:
        m = re.search(r"\b(20\d\d)[-/](\d{1,2})\b", t) or None
        if m and 1 <= int(m.group(2)) <= 12:
            month = (int(m.group(1)), int(m.group(2)))
            t = t[:m.start()] + " <month> " + t[m.end():]
    if month is None:
        m = re.search(r"\b(\d{1,2})[-/](20\d\d)\b", t)
        if m and 1 <= int(m.group(1)) <= 12:
            month = (int(m.group(2)), int(m.group(1)))
            t = t[:m.start()] + " <month> " + t[m.end():]
    if month is None:
        names = "|".join(sorted(MONTHS, key=len, reverse=True))
        m = re.search(rf"\b({names})\b(?:\s*,?\s*(20\d\d|'?\d\d))?", t)
        if m and not (m.group(1) == "may" and not m.group(2) and re.search(r"\bmay (i|be|have)\b", t)) \
                and not (m.group(1) in ("mar", "dec") and not m.group(2) and len(t.split()) > 3 and False):
            mo = MONTHS[m.group(1)]
            yr = m.group(2)
            if yr:
                yr = int(yr.strip("'"))
                yr = yr + 2000 if yr < 100 else yr
            else:  # a month name alone means the latest one that has started
                yr = today.year if mo <= today.month else today.year - 1
            month = (yr, mo)
            t = t[:m.start()] + " <month> " + t[m.end():]
    if month:
        period = (date(month[0], month[1], 1), _month_end(month), "month")
    # short periods (payments "is hafte", "aaj")
    weekday = today.weekday()
    for pat, start, end, label in [
        (r"\b(aaj|today)\b", today, today, "today"),
        (r"\b(kal|yesterday)\b", today - timedelta(days=1), today - timedelta(days=1), "yesterday"),
        (r"\b(is|this) (hafte|week)\b|\bthis week\b", today - timedelta(days=weekday), today, "this week"),
        (r"\b(pichle|last|previous) (hafte|week)\b", today - timedelta(days=weekday + 7), today - timedelta(days=weekday + 1), "last week"),
        (r"\b(is|this) (saal|year)\b", date(today.year, 1, 1), today, "this year"),
    ]:
        if re.search(pat, t):
            period = (start, end, label)
            t = re.sub(pat, " <period> ", t)
            break
    return month, period, t


def find_invoice(text: str) -> tuple[str | None, str]:
    m = re.search(r"\binv(?:oice)?\s*[-#:]?\s*(?:no\.?|number|num)?\s*[-#:]?\s*(\d{1,7})\b", text) \
        or re.search(r"#\s*(\d{1,7})\b", text)
    if not m:
        return None, text
    return f"INV-{int(m.group(1)):04d}", text[:m.start()] + " <invoice> " + text[m.end():]


def _key(name: str) -> list[str]:
    return [w for w in normalize(name).split() if w not in STOP and len(w) >= 2]


def _word_hit(word: str, toks: list[str]) -> bool:
    if word in toks:
        return True
    if len(word) < 5:
        return False
    return any(len(t) >= 4 and SequenceMatcher(None, word, t).ratio() >= 0.84 for t in toks)


def _match_names(toks: list[str], names: list[str]) -> list[tuple[str, float]]:
    """Names whose distinctive words appear in the question, with a score."""
    out = []
    for n in names:
        key = _key(n)
        if not key:
            continue
        hits = [w for w in key if _word_hit(w, toks)]
        if not hits:
            continue
        # the first distinctive word must be there (avoid "systems" style matches)
        if key[0] not in hits and not (len(key) > 1 and key[-1] in hits and len(key[-1]) >= 4):
            continue
        out.append((n, len(hits) / len(key) + 0.01 * len(" ".join(hits))))
    out.sort(key=lambda x: -x[1])
    return out


def _replace(text: str, name: str, placeholder: str) -> str:
    """Put `placeholder` where the name was said (dropping all its words)."""
    key = _key(name)
    all_words = set(normalize(name).split())
    toks = text.split()
    out, placed = [], False
    for tok in toks:
        is_name = tok in all_words or (not tok.startswith("<") and _word_hit(tok, key) and any(_word_hit(k, [tok]) for k in key))
        if is_name:
            if not placed:
                out.append(placeholder)
                placed = True
            continue
        out.append(tok)
    if not placed:
        out.append(placeholder)
    return " ".join(out)


# Words in file names that don't tell one file from another.
_DOC_STOP = {"pdf", "docx", "doc", "xlsx", "xls", "csv", "png", "jpg", "jpeg", "txt", "signed", "copy", "final", "the",
             "and", "of", "part", "document", "documents", "file", "llc", "inc", "ltd", "pvt", "corp", "co", "c2c", "v1", "v2"}


def _doc_words(name: str) -> list[str]:
    stem = name.rsplit(".", 1)[0].lower()
    return [w for w in re.split(r"[^a-z0-9]+", stem) if len(w) >= 2 and w not in _DOC_STOP and not w.isdigit()]


def find_document(text: str, documents) -> tuple[list[tuple[object, str]], str]:
    """Uploaded files the question names ("dwellfox llc_priya nair_po document") -> (best matches, text).
    A file counts when most of its distinctive words (at least two) are in the question."""
    qwords = set(re.split(r"[^a-z0-9]+", text.lower()))
    # "explain / details / summary" make a looser match fine ("brightline sow details")
    need = 0.5 if re.search(r"\b(explain|details?|summary|samjhao|kya likha|what is in|what is there|andar)\b", text) else 0.6
    scored = []
    for doc_id, name in documents or ():
        words = _doc_words(name)
        hits = [w for w in words if w in qwords]
        if words and len(hits) >= min(2, len(words)) and len(hits) / len(words) >= need:
            scored.append((len(hits) / len(words) + 0.01 * len(hits), doc_id, name, set(hits)))
    if not scored:
        return [], text
    scored.sort(key=lambda x: -x[0])
    best = [x for x in scored if x[0] >= scored[0][0] - 0.001]
    used = set().union(*(x[3] for x in best)) | _DOC_STOP
    out, placed = [], False
    for tok in text.split():
        parts = [p for p in re.split(r"[^a-z0-9]+", tok) if p]
        if parts and all(p in used for p in parts):
            if not placed:
                out.append("<document>")
                placed = True
            continue
        out.append(tok)
    return [(x[1], x[2]) for x in best[:5]], " ".join(out)


def extract(question: str, today: date, customers: list[tuple[object, list[str]]], people: list[str],
            documents=()) -> Slots:
    s = Slots()
    t = normalize(question)
    docs, t = find_document(t, documents)  # first: file names contain customer and consultant names
    if len(docs) == 1:
        s.document_id, s.document = docs[0]
    elif docs:
        s.document_options = docs
    s.invoice, t = find_invoice(t)
    s.po, t = find_po(t)
    day_range, t = find_dates(t, today)
    s.month, s.period, t = find_months(t, today)
    s.amount, t = find_amount(t)
    if day_range:  # a day or a date range wins over a month name nearby
        s.period, s.month = day_range, None
    m = re.search(r"\b(\d{1,3})\s*(din|days?)\b", t)
    if m:
        s.days = int(m.group(1))
    for name, pat in STATUS_WORDS:
        if re.search(pat, t):
            s.status = name
            break
    toks = t.split()
    # customers
    cust_names = {n: cid for cid, names in customers for n in names}
    hits = _match_names(toks, list(cust_names))
    if hits:
        best = hits[0][1]
        ids = []
        for n, sc in hits:
            if sc >= best - 0.05 and cust_names[n] not in [i for i, _ in ids]:
                ids.append((cust_names[n], n))
        if len(ids) == 1:
            s.customer_id, s.customer = ids[0]
        else:
            s.customer_options = ids[:5]
        t = _replace(t, hits[0][0], "<customer>")
        toks = t.split()
    # people
    p_hits = _match_names(toks, people)
    if p_hits:
        best = p_hits[0][1]
        top = [n for n, sc in p_hits if sc >= best - 0.05]
        if len(top) == 1:
            s.person = top[0]
        else:
            s.person_options = top[:5]
        t = _replace(t, p_hits[0][0], "<person>")
    s.text = re.sub(r"\s+", " ", t).strip()
    return s
