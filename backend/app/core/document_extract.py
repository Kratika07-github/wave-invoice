"""Pull billing facts out of a customer document's text with an LLM, and
score how sure we are about each one.

The model answers every field as {"v": value, "q": "exact words from the
document"}. Confidence is then computed by *us*, not taken from the model:

  * is the quote really in the document?          (no  -> low)
  * does the value actually appear in the quote?  (no  -> low)
  * does the value pass a sanity check?           (no  -> low)
  * was the text read from a scan by AI?           (yes -> a bit lower)

Anything under REVIEW_THRESHOLD gets "Review it once" in the invoice later.
Values are stored plain in `extracted_data`; scores go in `field_confidence`
keyed by a dotted path like "resources.0.rate".
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from app.core import llm

SCHEMA_VERSION = 1
REVIEW_THRESHOLD = 0.75
MAX_LLM_CHARS = 90_000  # ~25k tokens; well inside the 131k context

DOC_TYPES = {"msa", "sow", "po", "timesheet", "rate_card", "other"}
RATE_UNITS = {"hour", "day", "week", "month", "fixed"}
FREQUENCIES = {"weekly", "biweekly", "semi_monthly", "monthly", "milestone", "other"}
SPLITS = {"consultant", "po", "none"}

# ---------------------------------------------------------------- prompts

SYSTEM_PROMPT = """You extract billing facts from IT-staffing documents (MSA, SOW / work order,
purchase order, timesheet, rate card) so a vendor can invoice its client.

Return ONE JSON object, no prose. Every fact is an object {"v": value, "q": quote}:
- "v" is the value, normalised as described below.
- "q" is the shortest EXACT text copied from the document that shows the value
  (max ~120 characters). Copy it character for character.
If a fact is not stated in the document, leave the key out. Never guess or use
outside knowledge. If the document says terms are "as per the Purchase Order"
(or similar), leave that fact out.

Normalise values:
- dates: "YYYY-MM-DD"
- money and numbers: plain numbers, no symbols or commas (1,85,000.00 -> 185000)
- phone numbers are NOT numbers to clean: copy them exactly as written, with
  "+", spaces, brackets and dashes ("+1 (781) 555-0172" stays as it is)
- currency: ISO code (USD, INR, EUR, GBP, CAD, AUD...); "$" alone means USD
- payment_terms_days: integer days ("Net 35" -> 35)
- rate_unit / overtime_rate_unit: one of hour, day, week, month, fixed
- invoicing.frequency: one of weekly, biweekly, semi_monthly, monthly, milestone, other
- invoicing.separate_invoice_per: "consultant" if the document SAYS each
  consultant/resource needs its own invoice, "po" if it SAYS one invoice per
  purchase order, "none" if it SAYS invoices are combined/consolidated.
  Only set this when the document states it in words; "invoice monthly" alone
  says nothing about splitting, so leave it out.
- booleans: true / false

"bill_to" is the party that RECEIVES and PAYS the invoices (the client or prime
vendor), not the party sending them. "vendor" is the party sending invoices.
bill_to is always a COMPANY, never a consultant / candidate / employee. In a PO
it is normally the company that ISSUED the PO. bill_to.email / phone /
contact_name: how that company is reached for invoices (accounts payable /
billing contact, e.g. "Accounts Payable", "Rachel Kim, AP Manager"); never a
consultant's or a project manager's details.

JSON shape (include only what is present):
{
  "document_type": {"v": "msa|sow|po|timesheet|rate_card|other", "q": "..."},
  "bill_to": {"name": F, "address": F, "email": F, "phone": F, "contact_name": F, "tax_id": F},
  "vendor": {"name": F},
  "agreement_date": F, "valid_from": F, "valid_to": F,
  "po_number": F,
  "currency": F,
  "payment_terms_days": F,
  "invoicing": {"frequency": F, "separate_invoice_per": F, "send_to_email": F, "requirements": F},
  "tax": {"rate_percent": F, "note": F},
  "invoice_format": {"items_label": F, "quantity_label": F, "rate_label": F, "amount_label": F},
  "resources": [{"name": F, "kind": F, "role": F, "rate": F, "rate_unit": F,
                 "overtime_rate": F, "overtime_rate_unit": F,
                 "start_date": F, "end_date": F, "po_number": F,
                 "end_client": F, "location": F}],
  "timesheets": [{"name": F, "period_start": F, "period_end": F,
                  "regular_hours": F, "overtime_hours": F,
                  "days_worked": F, "leave_days": F,
                  "approved": F, "approved_by": F}]
}
where F = {"v": ..., "q": "..."}.
"resources" = people billed (consultants / candidates) and their rates, or
services billed as line items (e.g. "Annual support", "Implementation phase 1").
resources[].kind: "person" for a named consultant / candidate, "service" for a
service, product, fee or milestone.
"invoice_format": ONLY if the document says what the invoice lines must show,
or shows a billing table with column headings, copy those headings exactly:
items_label (the "what" column, e.g. "Resource Name"), quantity_label (e.g.
"Hours Worked"), rate_label (e.g. "Bill Rate"), amount_label (e.g. "Total").
Leave invoice_format out when the document doesn't name such headings.
"end_client" = the company where the consultant actually works, often written
as "Client", "Client Name" or "End client" in a PO / SOW (it can differ from
bill_to, e.g. bill_to = a prime vendor, end_client = its client).
"timesheets" = one entry per person per period with TOTAL hours for that period
(add up daily or weekly rows yourself; the quote can be the total row or the
person's name)."""

VISION_PROMPT = """Transcribe every piece of text on these document pages exactly as written.
- Keep the reading order. Start each page with "--- Page N ---".
- Write table rows one per line, with " | " between cells; keep column headers.
- Write [signature] for signatures, [stamp] for stamps, [illegible] for text you cannot read.
- Do not summarise, translate or add anything. Output only the transcription."""


def build_user_prompt(text: str, filename: str, doc_type_hint: str) -> str:
    body = text[:MAX_LLM_CHARS]
    note = "\n[... document truncated ...]" if len(text) > MAX_LLM_CHARS else ""
    return (
        f"File name: {filename}\n"
        f"The user filed this as: {doc_type_hint}\n\n"
        f"DOCUMENT TEXT START\n{body}{note}\nDOCUMENT TEXT END"
    )


# ---------------------------------------------------------------- run


def extract(text: str, filename: str, doc_type_hint: str, source: str = "text") -> tuple[dict, dict]:
    """Call the LLM and return (values, confidence)."""
    raw = llm.complete_json(SYSTEM_PROMPT, build_user_prompt(text, filename, doc_type_hint))
    return normalise(raw, text, source)


def transcribe_scan(images: list[bytes], first_page: int = 1) -> str:
    """Read scanned page images in groups of 3 (Groq's per-request limit)."""
    parts = []
    for start in range(0, len(images), 3):
        batch = images[start : start + 3]
        n = first_page + start
        prompt = VISION_PROMPT + f"\nThese are pages {n} to {n + len(batch) - 1}."
        parts.append(llm.read_images(prompt, batch))
    return "\n\n".join(p.strip() for p in parts if p.strip())


# ---------------------------------------------------------------- normalise + score

# field path suffix -> kind of value
_KINDS = {
    "document_type": "doc_type",
    "agreement_date": "date", "valid_from": "date", "valid_to": "date",
    "start_date": "date", "end_date": "date", "period_start": "date", "period_end": "date",
    "currency": "currency",
    "payment_terms_days": "days",
    "rate": "money", "overtime_rate": "money", "rate_percent": "percent",
    "rate_unit": "rate_unit", "overtime_rate_unit": "rate_unit",
    "frequency": "frequency", "separate_invoice_per": "split", "kind": "res_kind",
    "regular_hours": "hours", "overtime_hours": "hours",
    "days_worked": "day_count", "leave_days": "day_count",
    "approved": "bool",
    "email": "email", "send_to_email": "email",
}
# Kinds whose value is derived from the wording, so it won't appear verbatim.
_DERIVED = {"doc_type", "rate_unit", "frequency", "split", "bool", "currency", "res_kind"}

_SECTIONS = {
    "bill_to": ("name", "address", "email", "phone", "contact_name", "tax_id"),
    "vendor": ("name",),
    "invoicing": ("frequency", "separate_invoice_per", "send_to_email", "requirements"),
    "tax": ("rate_percent", "note"),
    "invoice_format": ("items_label", "quantity_label", "rate_label", "amount_label"),
}
_TOP = ("document_type", "agreement_date", "valid_from", "valid_to", "po_number", "currency", "payment_terms_days")
_LISTS = {
    "resources": ("name", "kind", "role", "rate", "rate_unit", "overtime_rate", "overtime_rate_unit",
                  "start_date", "end_date", "po_number", "end_client", "location"),
    "timesheets": ("name", "period_start", "period_end", "regular_hours", "overtime_hours",
                   "days_worked", "leave_days", "approved", "approved_by"),
}
MAX_LIST_ITEMS = 50


def normalise(raw: dict, text: str, source: str = "text") -> tuple[dict, dict]:
    """Clean the model's JSON into plain values + per-field confidence."""
    haystack = _norm(text)
    values: dict = {"schema": SCHEMA_VERSION}
    conf: dict[str, float] = {}
    evidence: dict[str, str] = {}

    def take(node, path: str, key: str):
        kind = _KINDS.get(key, "text")
        value, quote = _unwrap(node)
        if value is None:
            return None
        value, valid = _coerce(kind, value)
        if value is None:
            return None
        if key == "phone":
            value = _phone_as_written(value, quote, text)
        conf[path] = round(_score(kind, value, quote, haystack, valid, source), 2)
        if quote:
            evidence[path] = quote[:200]
        return value

    for key in _TOP:
        if key in raw:
            v = take(raw[key], key, key)
            if v is not None:
                values[key] = v

    for section, keys in _SECTIONS.items():
        node = raw.get(section)
        if not isinstance(node, dict):
            continue
        out = {}
        for key in keys:
            if key in node:
                v = take(node[key], f"{section}.{key}", key)
                if v is not None:
                    out[key] = v
        if out:
            values[section] = out

    for section, keys in _LISTS.items():
        items = raw.get(section)
        if not isinstance(items, list):
            continue
        out_list = []
        for item in items[:MAX_LIST_ITEMS]:
            if not isinstance(item, dict):
                continue
            idx = len(out_list)
            row = {}
            for key in keys:
                if key in item:
                    v = take(item[key], f"{section}.{idx}.{key}", key)
                    if v is not None:
                        row[key] = v
            if row:
                out_list.append(row)
            else:
                # drop scores recorded for an empty row
                for p in [p for p in conf if p.startswith(f"{section}.{idx}.")]:
                    conf.pop(p)
        if out_list:
            values[section] = out_list

    _cross_checks(values, conf)
    values["evidence"] = evidence
    return values, conf


def low_confidence_paths(conf: dict) -> list[str]:
    return sorted(p for p, s in conf.items() if s < REVIEW_THRESHOLD)


def _unwrap(node) -> tuple[object, str]:
    """{"v": x, "q": "..."} -> (x, "..."); tolerate a bare value too."""
    if isinstance(node, dict):
        value = node.get("v", node.get("value"))
        quote = node.get("q", node.get("quote")) or ""
        return value, str(quote).strip()
    return node, ""


def _norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("–", "-").replace("—", "-")
    # Table cells: a quote of a table row comes as "Rohan Verma | Senior React Developer | ..."
    # while the PDF text has "Rohan Verma Senior React Developer ...": the "|" is just a gap.
    s = s.replace("|", " ").replace("\t", " ")
    # Re-join words split across a line break: "accounts-\ndept@x.com" -> "accounts-dept@x.com"
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1-\2", s)
    return re.sub(r"\s+", " ", s).strip()


def _quote_match(quote: str, haystack: str) -> float:
    """1.0 exact, 0.7 most words present nearby, 0 otherwise."""
    q = _norm(quote)
    if not q:
        return 0.0
    if q in haystack:
        return 1.0
    if _header_and_cell(q, haystack):
        return 1.0
    words = [w for w in re.findall(r"[a-z0-9$%.@/-]+", q) if len(w) > 1]
    if not words:
        return 0.0
    hits = sum(1 for w in words if w in haystack)
    return 0.7 if hits / len(words) >= 0.8 else 0.0


def _header_and_cell(q: str, haystack: str) -> bool:
    """A table value quoted with its column header: "Bill Rate USD 68.00 per hour"
    when the PDF text has the header row ("... Bill Rate Overtime Rate") and,
    below it, the row ("... USD 68.00 per hour ..."). Both parts must be in
    the text word for word, the header first."""
    words = q.split(" ")
    if len(words) < 2:
        return False
    for i in range(1, len(words)):
        head, cell = " ".join(words[:i]), " ".join(words[i:])
        if len(head) < 3 or len(cell) < 3:
            continue
        at = haystack.find(head)
        if at != -1 and haystack.find(cell, at + len(head)) != -1:
            return True
    return False


def _digits(s: str) -> str:
    return re.sub(r"[^0-9]", "", s)


# Words a quote must contain before a derived value is trusted. Stops the
# model "deciding" e.g. a combined invoice from a line that only says "monthly".
_DERIVED_EVIDENCE = {
    ("split", "consultant"): r"each|every|per|separate|individual",
    ("split", "po"): r"each|per|separate|purchase order|\bpo\b",
    ("split", "none"): r"consolidat|combin|single|one invoice|all consultants",
    ("frequency", "weekly"): r"week",
    ("frequency", "biweekly"): r"bi-?weekly|two weeks|2 weeks|fortnight",
    ("frequency", "semi_monthly"): r"semi-?monthly|twice a month|15th",
    ("frequency", "monthly"): r"month",
    ("frequency", "milestone"): r"milestone",
    # A unit or currency must be visible in its quote too (a "per hour" quote
    # can't back a monthly rate; a "$" quote can't back EUR).
    ("rate_unit", "hour"): r"hour|\bhr|\bhrs\b|/\s*h\b|\bph\b",
    ("rate_unit", "day"): r"\bday|daily|per diem|/\s*d\b",
    ("rate_unit", "week"): r"week|/\s*wk",
    ("rate_unit", "month"): r"month|/\s*mo\b|\bp\.?\s?m\b|\bpm\b|\bmth\b|\bmo\b",
    ("rate_unit", "fixed"): r"fixed|lump|flat|one[- ]time|total|milestone|annual|per year|yearly|/\s*yr",
    ("currency", "USD"): r"(?<![a-z])(?<!cad )(?<!aud )(?<!cad)(?<!aud)\$|\busd\b|\bus\$|us dollar",
    ("currency", "INR"): r"₹|\binr\b|\brs\b|rupee|lakh|crore",
    ("currency", "EUR"): r"€|\beur\b|\beuros?\b",
    ("currency", "GBP"): r"£|\bgbp\b|\bpounds?\b|sterling",
    ("currency", "CAD"): r"\bcad\b|canadian|\bc\$",
    ("currency", "AUD"): r"\baud\b|australian|\ba\$",
}


_UNIT_TIED = {
    "hour": r"(per|/|an?)\s*(hour|hr)|hourly rate|\bhourly\b",
    "day": r"(per|/|a)\s*day|daily rate|per diem",
    "week": r"(per|/|a)\s*(week|wk)|weekly rate",
    "month": r"(per|/|a)\s*(month|mth|mo)\b|monthly (rate|fee)|\bp\.?\s?m\b",
    "fixed": r"fixed|lump|flat|one[- ]time",
}


def _value_in_quote(kind: str, value, quote: str) -> bool:
    q = _norm(quote)
    pattern = _DERIVED_EVIDENCE.get((kind, value))
    if kind == "rate_unit" and pattern:
        named = [u for u in RATE_UNITS if re.search(_DERIVED_EVIDENCE[(kind, u)], q)
                 and (u != "fixed" or value == "fixed")]  # "fixed monthly fee" is still monthly
        if value not in named:
            return False
        # "Rate $70/hr, invoiced monthly" names two units: only the one tied to the rate counts
        return len(named) == 1 or re.search(_UNIT_TIED[value], q) is not None
    if pattern:
        return re.search(pattern, q) is not None
    if kind in _DERIVED:
        return True
    if kind in {"money", "hours", "days", "day_count", "percent"}:
        d = Decimal(str(value))
        if d == 0:  # "Overtime Hours | 0", "Leave: nil", "OT: -"
            return re.search(r"(?<![\d.,:])0+(?:\.0+)?(?![\d.,:])", q) is not None or re.search(r"\b(nil|none)\b|\|\s*-\s*$|:\s*-\s*$", q) is not None
        # Compare whole-number digits: 70.00 vs "$70 per hour", 185000 vs "1,85,000".
        plain = _digits(str(int(d))) if d >= 1 else _digits(f"{d.normalize():f}")
        return plain != "" and plain in _digits(q)
    if kind == "date":
        found = _dates_in(q)
        if value in found:
            return True
        if found:
            # A range like "Oct 1 - Oct 31, 2026" or "01/10 - 31/10/2026" writes
            # the year once: same month as a full date there, and the day is in it.
            day = int(value[8:10])
            same_month = any(f[:7] == value[:7] for f in found)
            return same_month and any(int(n) == day for n in re.findall(r"(?<!\d)\d{1,2}(?!\d)", q))
        year = value[:4]
        return year in q or year[2:] in _digits(q)
    words = [w for w in re.findall(r"[a-z0-9@.]+", _norm(str(value))) if len(w) > 1]
    if not words:
        return True
    return sum(1 for w in words if w in q) / len(words) >= 0.6


_MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DATE_PATTERNS = (
    r"\b\d{4}-\d{1,2}-\d{1,2}\b",
    r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b",
    rf"\b{_MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b",
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?[\s-]+(?:of\s+)?{_MONTHS}[\s,-]+\d{{2,4}}\b",
)


def _dates_in(q: str) -> set[str]:
    """Every date written in a quote, as YYYY-MM-DD. "03/04/2026" could be
    either day or month first, so both readings count."""
    try:
        from dateutil import parser
    except ImportError:
        return set()
    out: set[str] = set()
    for pattern in _DATE_PATTERNS:
        for m in re.finditer(pattern, q):
            text = m.group(0)
            for dayfirst in (False, True):
                try:
                    out.add(parser.parse(text, dayfirst=dayfirst, fuzzy=True).date().isoformat())
                except (ValueError, OverflowError):
                    continue
    return out


def _score(kind: str, value, quote: str, haystack: str, valid: bool, source: str) -> float:
    match = _quote_match(quote, haystack)
    score = {1.0: 0.95, 0.7: 0.7}.get(match, 0.4)
    if match and not _value_in_quote(kind, value, quote):
        score = min(score, 0.5)
    if not valid:
        score = min(score, 0.3)
    if source != "text":
        score *= 0.9  # read from a scan: one more place for mistakes
    return score


# ---------------------------------------------------------------- coercion

_CURRENCY_SYMBOLS = {"$": "USD", "₹": "INR", "rs": "INR", "inr": "INR", "€": "EUR", "£": "GBP"}


def _num(value) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    s = re.sub(r"[^\d.\-]", "", str(value).replace(",", ""))
    try:
        return Decimal(s) if s not in {"", ".", "-"} else None
    except InvalidOperation:
        return None


def _date(value) -> str | None:
    s = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        try:
            date.fromisoformat(s)
            return s
        except ValueError:
            return None
    try:
        from dateutil import parser

        return parser.parse(s, dayfirst=False, fuzzy=True).date().isoformat()
    except (ValueError, OverflowError, ImportError):
        return None


_PHONE_TEXT = re.compile(r"\+?\(?\d[\d\s().\-/]{5,}\d")


def _phone_as_written(value, quote: str | None, text: str) -> str:
    """A phone number the way the document writes it: when the model dropped the
    "+", brackets or dashes ("1 781 555 0172"), take the same digits as written in
    the document (or the quote): "+1 (781) 555-0172"."""
    digits = re.sub(r"\D", "", str(value))
    if len(digits) < 6:
        return str(value)
    for source in (text or "", quote or ""):
        for m in _PHONE_TEXT.finditer(source):
            if re.sub(r"\D", "", m.group(0)) == digits:
                return m.group(0).strip()
    return str(value)


def _coerce(kind: str, value) -> tuple[object, bool]:
    """Return (clean value, passes sanity check). (None, _) drops the field."""
    if isinstance(value, str) and not value.strip():
        return None, False
    if kind == "text":
        return str(value).strip()[:500], True
    if kind == "email":
        s = str(value).strip()
        return s, bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", s, flags=re.IGNORECASE))
    if kind == "date":
        d = _date(value)
        if d is None:
            return str(value)[:40], False
        return d, 1990 <= int(d[:4]) <= 2100
    if kind == "currency":
        s = str(value).strip()
        s = _CURRENCY_SYMBOLS.get(s.lower(), s.upper())
        return s, bool(re.fullmatch(r"[A-Z]{3}", s))
    if kind in {"money", "hours", "days", "day_count", "percent"}:
        n = _num(value)
        if n is None:
            return None, False
        limits = {"money": (0, 10**9), "hours": (0, 400), "days": (0, 180), "day_count": (0, 31), "percent": (0, 50)}
        lo, hi = limits[kind]
        ok = lo <= n <= hi and not (kind == "money" and n == 0)
        if kind == "days":
            return int(n), ok and n == n.to_integral()
        return float(n) if kind != "money" else str(n.quantize(Decimal("0.01"))), ok
    if kind == "bool":
        if isinstance(value, bool):
            return value, True
        s = str(value).strip().lower()
        return (s in {"true", "yes", "y", "approved", "1"}), s in {"true", "false", "yes", "no", "y", "n", "approved", "1", "0"}
    enums = {"doc_type": DOC_TYPES, "rate_unit": RATE_UNITS, "frequency": FREQUENCIES, "split": SPLITS,
             "res_kind": {"person", "service"}}
    if kind in enums:
        s = str(value).strip().lower().replace("-", "_").replace(" ", "_")
        s = {"hourly": "hour", "daily": "day", "weekly_rate": "week", "monthly": "month",
             "per_hour": "hour", "per_day": "day", "per_month": "month"}.get(s, s) if kind == "rate_unit" else s
        return s, s in enums[kind]
    return value, True


def _cross_checks(values: dict, conf: dict) -> None:
    """Checks that need more than one field."""
    for i, r in enumerate(values.get("resources", [])):
        # A rate without a unit (or the reverse) can't be billed safely.
        if "rate" in r and "rate_unit" not in r:
            conf[f"resources.{i}.rate"] = min(conf.get(f"resources.{i}.rate", 1), 0.5)
        if "start_date" in r and "end_date" in r and r["end_date"] < r["start_date"]:
            conf[f"resources.{i}.end_date"] = min(conf.get(f"resources.{i}.end_date", 1), 0.3)
    for i, t in enumerate(values.get("timesheets", [])):
        if "period_start" in t and "period_end" in t:
            if t["period_end"] < t["period_start"]:
                conf[f"timesheets.{i}.period_end"] = 0.3
            else:
                days = (date.fromisoformat(t["period_end"]) - date.fromisoformat(t["period_start"])).days + 1
                for key, per_day in (("regular_hours", 16), ("overtime_hours", 12)):
                    if key in t and t[key] > days * per_day:
                        conf[f"timesheets.{i}.{key}"] = 0.3
    if values.get("valid_from") and values.get("valid_to") and values["valid_to"] < values["valid_from"]:
        conf["valid_to"] = 0.3
