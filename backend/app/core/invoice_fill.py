"""Turn a customer's extracted documents into ready-to-review invoice drafts.

Pure functions (no DB) so the rules are easy to test:

* Each fact comes from the most specific document that states it:
  timesheet > PO > SOW / work order > rate card > MSA > other, newest first.
* A fact is flagged "Review it once" when the winning value had low
  confidence, when another document says something different, or when it's
  missing but needed (quantity, price).
* Consultants are matched across documents by name (fuzzy), so the PO's
  "Syed Muhammad Asim" and the timesheet's "Syed M. Asim" are one person.
* Invoices are split the way the documents say: one per consultant, one per
  PO, or a single combined invoice. With no rule, consultants on different POs
  still get separate invoices (an invoice carries one PO number).

Paths in `review` use the invoice editor's names: "customer", "reference",
"currency", "terms", "summary", "lines.<i>.name|quantity|unit_price".
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from difflib import SequenceMatcher

from app.core.document_extract import REVIEW_THRESHOLD

RANK = {"timesheet": 5, "po": 4, "sow": 3, "rate_card": 2, "msa": 1, "other": 0}
UNIT_LABEL = {"hour": "hr", "day": "day", "week": "week", "month": "month", "fixed": "fixed"}


@dataclass
class SourceDoc:
    id: str
    doc_type: str
    uploaded_at: datetime
    values: dict
    confidence: dict
    # Paths the user checked ("Looks right") or typed in Billing details.
    confirmed: frozenset = frozenset()
    # Overtime rows folded into their person: new path -> the stored path(s).
    origin: dict = field(default_factory=dict)

    @property
    def rank(self) -> tuple:
        return (RANK.get(self.doc_type, 0), self.uploaded_at)


@dataclass
class Fact:
    value: object
    doc: SourceDoc
    path: str
    confident: bool

    @property
    def refs(self) -> list[list[str]]:
        """Where this value is written: [[document id, stored path], ...]."""
        return [[self.doc.id, p] for p in self.doc.origin.get(self.path, [self.path])]

    @property
    def settled(self) -> bool:
        """The user checked or typed this value, so other documents saying
        something else no longer ask for a look."""
        return any(p in self.doc.confirmed for _, p in self.refs)


def _refs(facts) -> list[list[str]]:
    out: list[list[str]] = []
    for f in facts:
        if f is not None:
            out.extend(r for r in f.refs if r not in out)
    return out


def _others(facts: list[Fact], best: Fact) -> str | None:
    """What the other documents say, when they disagree: 'SOW says 80.00'."""
    seen: list[str] = []
    for f in facts:
        if f is best or _same(f.value, best.value):
            continue
        t = f"{DOC_LABEL.get(f.doc.doc_type, 'another document')} says {f.value}"
        if t not in seen:
            seen.append(t)
    return "; ".join(seen[:2]) or None


DOC_LABEL = {"timesheet": "Timesheet", "po": "PO", "sow": "SOW", "rate_card": "Rate card", "msa": "MSA", "other": "Document"}


@dataclass
class Line:
    name: str
    description: str
    quantity: str | None
    unit_price: str | None
    review: set[str] = field(default_factory=set)
    consultant: str | None = None
    unit: str | None = None  # hour / day / week / month / fixed
    kind: str | None = None  # "person" (a consultant) or "service"
    # name / quantity / unit_price / po -> [[document id, path], ...]
    sources: dict = field(default_factory=dict)
    notes: dict = field(default_factory=dict)  # field -> "SOW says 80.00"


@dataclass
class Proposal:
    label: str
    reference: str | None = None
    currency: str | None = None
    payment_terms_days: int | None = None
    summary: str | None = None
    lines: list[Line] = field(default_factory=list)
    review: set[str] = field(default_factory=set)
    client_labels: dict | None = None  # headings the client's documents ask for
    period_start: date | None = None  # this invoice's own billing period
    period_end: date | None = None
    combined: bool = False  # one invoice for all the customer's consultants (not per consultant / PO)
    sources: dict = field(default_factory=dict)  # "reference" / "currency" / "terms" / "customer" -> refs
    notes: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        review = set(self.review)
        lines = []
        sources = {k: v for k, v in self.sources.items() if v}
        notes = dict(self.notes)
        for i, ln in enumerate(self.lines):
            review |= {f"lines.{i}.{k}" for k in ln.review}
            sources.update({f"lines.{i}.{k}": v for k, v in ln.sources.items() if v and k != "po"})
            notes.update({f"lines.{i}.{k}": v for k, v in ln.notes.items() if v})
            lines.append({"name": ln.name, "description": ln.description, "quantity": ln.quantity,
                          "unit_price": ln.unit_price, "unit": ln.unit, "kind": ln.kind})
        return {
            "label": self.label,
            "reference": self.reference,
            "currency": self.currency,
            "payment_terms_days": self.payment_terms_days,
            "summary": self.summary,
            "lines": lines,
            "review_fields": sorted(review),
            "columns": {**column_labels([ln.unit for ln in self.lines], [ln.kind for ln in self.lines]),
                        **(self.client_labels or {})},
            "columns_source": "document" if self.client_labels else "auto",
            "period_start": self.period_start.isoformat() if self.period_start else None,
            "period_end": self.period_end.isoformat() if self.period_end else None,
            "combined": self.combined,
            "sources": sources,
            "source_notes": notes,
        }


# ---------------------------------------------------------------- helpers


def _confident(doc: SourceDoc, path: str) -> bool:
    return float(doc.confidence.get(path, 0)) >= REVIEW_THRESHOLD


def _get(values: dict, path: str):
    node: object = values
    for part in path.split("."):
        if isinstance(node, dict):
            node = node.get(part)
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return None
    return node


def _same(a, b) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return _norm_text(a) == _norm_text(b)
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except Exception:  # noqa: BLE001
        return a == b


def all_facts(docs: list[SourceDoc], path: str) -> list[Fact]:
    """Every document's value for a top-level path, most specific first."""
    facts = [Fact(v, d, path, _confident(d, path)) for d in docs if (v := _get(d.values, path)) is not None]
    facts.sort(key=lambda f: f.doc.rank, reverse=True)
    return facts


def pick(docs: list[SourceDoc], path: str) -> tuple[Fact | None, bool]:
    """Best fact for a top-level path, and whether documents disagree."""
    facts = all_facts(docs, path)
    if not facts:
        return None, False
    best = facts[0]
    conflict = any(not _same(f.value, best.value) for f in facts[1:]) and not best.settled
    return best, conflict


def _norm_text(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


_NAME_NOISE = {"mr", "mrs", "ms", "dr", "inc", "llc", "ltd", "pvt", "private", "limited", "corp", "corporation", "co", "the"}


def _name_key(s: str) -> list[str]:
    return [w for w in _norm_text(s).split() if w not in _NAME_NOISE]


def names_match(a: str, b: str) -> bool:
    """Same person/company? Handles case, punctuation, initials, word order."""
    wa, wb = _name_key(a), _name_key(b)
    if not wa or not wb:
        return False
    if wa == wb or sorted(wa) == sorted(wb):
        return True
    # "Syed M. Asim" vs "Syed Muhammad Asim": first and last words equal and
    # the middle ones agree on their first letter.
    if wa[0] == wb[0] and wa[-1] == wb[-1]:
        mid_a, mid_b = wa[1:-1], wb[1:-1]
        if not mid_a or not mid_b or all(x[0] == y[0] for x, y in zip(mid_a, mid_b, strict=False)):
            return True
    # "M. Waseem" / "Waseem, M." vs "Mohammed Waseem": same words in some
    # order, where a single letter may stand for a word starting with it.
    if len(wa) == len(wb) <= 4 and _initials_match(wa, wb):
        return True
    return SequenceMatcher(None, " ".join(wa), " ".join(wb)).ratio() >= 0.88


def _initials_match(wa: list[str], wb: list[str]) -> bool:
    from itertools import permutations

    def same(x: str, y: str) -> bool:
        return x == y or (len(x) == 1 and y.startswith(x)) or (len(y) == 1 and x.startswith(y))

    for perm in permutations(wb):
        pairs = list(zip(wa, perm, strict=True))
        if all(same(x, y) for x, y in pairs) and any(x == y and len(x) > 1 for x, y in pairs):
            return True
    return False


def _money(v) -> str | None:
    try:
        return str(Decimal(str(v)).quantize(Decimal("0.01"), ROUND_HALF_UP))
    except Exception:  # noqa: BLE001
        return None


def _qty(v) -> str:
    d = Decimal(str(v)).quantize(Decimal("0.01"), ROUND_HALF_UP).normalize()
    return f"{d:f}"


def _iso(d) -> date | None:
    try:
        return date.fromisoformat(str(d)[:10])
    except ValueError:
        return None


def period_label(start: date | None, end: date | None) -> str | None:
    if not start or not end:
        return None
    if start.day == 1 and end == date(start.year, start.month, calendar.monthrange(start.year, start.month)[1]):
        return start.strftime("%B %Y")
    if start.year == end.year:
        return f"{start.day} {start:%b} – {end.day} {end:%b %Y}"
    return f"{start.day} {start:%b %Y} – {end.day} {end:%b %Y}"


def previous_month(today: date) -> tuple[date, date]:
    first_this = today.replace(day=1)
    end = first_this - timedelta(days=1)
    return end.replace(day=1), end


_COLUMNS = {
    "hour": ("Hours", "Rate"),
    "day": ("Days", "Daily rate"),
    "week": ("Weeks", "Weekly rate"),
    "month": ("Months", "Monthly rate"),
    "fixed": ("Qty", "Price"),
}


def column_labels(units: list[str | None], kinds: list[str | None] | None = None) -> dict:
    """Headings that fit the lines (same rules as autoHeadings in the editor):

    no units at all      -> Items · Quantity · Price
    all people           -> Consultant · …   all services -> Service · …
    people + services    -> Description · …
    one unit for all     -> Hours / Rate, Days / Daily rate, Months / Monthly rate, Qty / Price (fixed)
    a mix of units       -> Qty / Rate
    """
    kinds = kinds or [None] * len(units)
    unit_set = {u or "" for u in units}
    if not units or unit_set == {""}:
        return {"items_label": "Items", "units_label": "Quantity", "price_label": "Price", "amount_label": "Amount"}
    kind_set = {k or "" for k in kinds}
    if kind_set == {"person"}:
        items = "Consultant"
    elif "person" in kind_set:
        items = "Description"
    else:
        items = "Service"
    only = next(iter(unit_set)) if len(unit_set) == 1 else None
    units_label, price_label = _COLUMNS.get(only, ("Qty", "Rate"))
    return {"items_label": items, "units_label": units_label, "price_label": price_label, "amount_label": "Amount"}


_SERVICE_WORDS = ("service", "support", "licen", "hosting", "implementation", "phase", "milestone",
                  "retainer", "fee", "project", "subscription", "maintenance", "setup", "training")


def guess_kind(name: str, role: str | None) -> str:
    """Person or service, when the document doesn't say."""
    low = name.lower()
    if any(w in low for w in _SERVICE_WORDS) or any(ch.isdigit() for ch in name):
        return "service"
    words = [w for w in name.replace(".", " ").split() if w]
    if role or (1 < len(words) <= 4 and all(w[:1].isupper() for w in words)):
        return "person"
    return "service"


# ---------------------------------------------------------------- overtime rows

# "Priya Nair — overtime", "Priya Nair (OT)", "Overtime - Priya Nair": a row that
# is really the overtime part of someone, not another person.
_OT_WORD = re.compile(r"\b(?:overtime|over[\s-]?time|o/t|ot)\b", re.IGNORECASE)


def _ot_base(name: object) -> str | None:
    """The person an overtime-named row belongs to, or None for a normal row."""
    if not isinstance(name, str) or not _OT_WORD.search(name):
        return None
    base = _OT_WORD.sub(" ", name)
    base = re.sub(r"[()\[\]:,]", " ", base)
    base = re.sub(r"\s*[–—-]\s*$|^\s*[–—-]\s*", "", base.strip())
    base = re.sub(r"\s+", " ", base).strip(" -–—")
    return base or None


def _fold_overtime_rows(doc: SourceDoc) -> SourceDoc:
    """Turn overtime-named rows into the overtime of the person they belong to:
    a PO row's rate becomes that person's overtime rate, a timesheet row's
    hours become their overtime hours. Row positions stay the same (folded
    rows are emptied), so the confidence paths keep pointing at the right rows."""
    values, conf = doc.values, doc.confidence
    origin = dict(doc.origin)
    changed = False
    for section, amount_key, target_key in (("resources", "rate", "overtime_rate"), ("timesheets", "regular_hours", "overtime_hours")):
        rows = values.get(section)
        if not isinstance(rows, list) or not any(isinstance(r, dict) and _ot_base(r.get("name")) for r in rows):
            continue
        if not changed:
            values, conf, changed = {**values}, dict(conf), True
        rows = [dict(r) if isinstance(r, dict) else r for r in rows]
        for i, r in enumerate(rows):
            base = _ot_base(r.get("name")) if isinstance(r, dict) else None
            if not base:
                continue
            amount = r.get(target_key) if r.get(target_key) is not None else r.get(amount_key)
            src = f"{section}.{i}.{target_key if r.get(target_key) is not None else amount_key}"
            owner = next((j for j, o in enumerate(rows) if j != i and isinstance(o, dict) and o.get("name")
                          and not _ot_base(o.get("name")) and names_match(str(o["name"]), base)), None)
            if owner is not None:
                o = rows[owner]
                dest = f"{section}.{owner}.{target_key}"
                if amount is not None and section == "timesheets" and o.get(target_key):
                    o[target_key] = Decimal(str(o[target_key])) + Decimal(str(amount))  # both: add up
                    conf[dest] = min(conf.get(src, 0), conf.get(dest, 0))
                    origin[dest] = [*origin.get(dest, [dest]), src]
                elif amount is not None and o.get(target_key) is None:
                    o[target_key] = amount
                    conf[dest] = conf.get(src, 0)
                    origin[dest] = [src]
                rows[i] = {}  # folded into its owner
            else:
                # The person's main row is in another document: keep this row
                # under their name, carrying only the overtime part.
                keep = {k: v for k, v in r.items() if k not in (amount_key, target_key, "rate_unit")}
                rows[i] = {**keep, "name": base, target_key: amount}
                conf[f"{section}.{i}.{target_key}"] = conf.get(src, 0)
                if src != f"{section}.{i}.{target_key}":
                    origin[f"{section}.{i}.{target_key}"] = [src]
                conf.pop(f"{section}.{i}.{amount_key}", None)
        values[section] = rows
    if not changed:
        return doc
    return SourceDoc(id=doc.id, doc_type=doc.doc_type, uploaded_at=doc.uploaded_at, values=values, confidence=conf,
                     confirmed=doc.confirmed, origin=origin)


# ---------------------------------------------------------------- consultants


@dataclass
class Consultant:
    name: str
    resources: list[tuple[SourceDoc, int]] = field(default_factory=list)  # (doc, index into resources)
    timesheets: list[tuple[SourceDoc, int]] = field(default_factory=list)

    def resource_facts(self, key: str) -> list[Fact]:
        facts = []
        for doc, i in self.resources:
            v = _get(doc.values, f"resources.{i}.{key}")
            if v is not None:
                path = f"resources.{i}.{key}"
                facts.append(Fact(v, doc, path, _confident(doc, path)))
        facts.sort(key=lambda f: f.doc.rank, reverse=True)
        return facts

    def best_resource_fact(self, key: str) -> tuple[Fact | None, bool]:
        facts = self.resource_facts(key)
        if not facts:
            return None, False
        best = facts[0]
        return best, any(not _same(f.value, best.value) for f in facts[1:]) and not best.settled


def gather_consultants(docs: list[SourceDoc]) -> list[Consultant]:
    people: list[Consultant] = []

    def find(name: str) -> Consultant:
        hits = [p for p in people if names_match(p.name, name)]
        if len(hits) == 1:
            return hits[0]
        exact = [p for p in hits if _name_key(p.name) == _name_key(name)]
        if len(exact) == 1:
            return exact[0]
        # no match, or "A. Shah" could be Amit Shah or Anil Shah: keep apart
        p = Consultant(name=name)
        people.append(p)
        return p

    # Resources first, most specific document first, so its spelling wins.
    for doc in sorted(docs, key=lambda d: d.rank, reverse=True):
        for i, r in enumerate(doc.values.get("resources") or []):
            if r.get("name"):
                find(r["name"]).resources.append((doc, i))
    # Full names before abbreviated ones ("A. Shah"), so an abbreviation can
    # only join a person who is already known, never collect others.
    sheets = [(doc, i, t["name"]) for doc in sorted(docs, key=lambda d: d.rank, reverse=True)
              for i, t in enumerate(doc.values.get("timesheets") or []) if t.get("name")]
    sheets.sort(key=lambda x: any(len(w) == 1 for w in _name_key(x[2])))
    for doc, i, name in sheets:
        find(name).timesheets.append((doc, i))
    return people


def _latest_timesheet(c: Consultant) -> tuple[SourceDoc, int, dict] | None:
    best = None
    for doc, i in c.timesheets:
        t = doc.values["timesheets"][i]
        key = (str(t.get("period_end") or ""), doc.uploaded_at)
        if best is None or key > best[0]:
            best = (key, doc, i, t)
    return None if best is None else best[1:]


def _ts_range(t: dict) -> tuple[date | None, date | None]:
    end = _iso(t.get("period_end"))
    start = _iso(t.get("period_start")) or (end.replace(day=1) if end else None)
    return start, end


def _main_month(start: date, end: date) -> tuple[int, int]:
    """The calendar month holding most days of a period (ties: the later month)."""
    days: dict[tuple[int, int], int] = {}
    d = start
    while d <= end and len(days) < 3:
        days[(d.year, d.month)] = days.get((d.year, d.month), 0) + 1
        d += timedelta(days=1)
    return max(days, key=lambda k: (days[k], k))


_SUM_KEYS = ("regular_hours", "overtime_hours", "days_worked", "leave_days")


def _month_timesheets(c: Consultant, month: tuple[int, int]) -> list[tuple[SourceDoc, int, dict]]:
    """This person's timesheets for one billing month: weekly / bi-weekly
    sheets are all kept (to be added up); the same period uploaded twice
    counts once (newest upload wins); a sheet inside another one's period
    (a weekly sheet next to the monthly one) is dropped."""
    picked: dict[tuple, tuple[SourceDoc, int, dict]] = {}
    for doc, i in c.timesheets:
        t = doc.values["timesheets"][i]
        start, end = _ts_range(t)
        if not end or not start or start > end or _main_month(start, end) != month:
            continue
        key = (start, end)
        if key not in picked or doc.uploaded_at > picked[key][0].uploaded_at:
            picked[key] = (doc, i, t)
    keys = list(picked)
    keep = [k for k in keys if not any(o != k and o[0] <= k[0] and k[1] <= o[1] for o in keys)]
    return [picked[k] for k in sorted(keep)]


def _combine(parts: list[tuple[SourceDoc, int, dict]]) -> dict:
    if len(parts) == 1:
        return parts[0][2]
    out: dict = {"name": parts[0][2].get("name")}
    for key in _SUM_KEYS:
        vals = [p[2].get(key) for p in parts]
        if all(v is None for v in vals):
            continue
        try:
            out[key] = sum((Decimal(str(v)) for v in vals if v is not None), Decimal(0))
        except Exception:  # noqa: BLE001
            continue
    starts = [s for p in parts if (s := _ts_range(p[2])[0])]
    ends = [e for p in parts if (e := _ts_range(p[2])[1])]
    out["period_start"] = min(starts).isoformat() if starts else None
    out["period_end"] = max(ends).isoformat() if ends else None
    return out


# ---------------------------------------------------------------- build


def build_proposals(docs: list[SourceDoc], customer_name: str, today: date | None = None) -> dict:
    """Everything the "From documents" tab needs to fill one or more invoices."""
    today = today or datetime.now(timezone.utc).date()
    docs = [_fold_overtime_rows(d) for d in docs]
    notes: list[str] = []
    if not docs:
        return {"proposals": [], "split": None, "customer_match": "unknown", "documents_named": None,
                "notes": ["No extracted documents to fill from."]}

    # Customer check: do the documents bill this customer?
    bill_to, _ = pick(docs, "bill_to.name")
    if bill_to is None:
        customer_match = "unknown"
    elif names_match(str(bill_to.value), customer_name):
        customer_match = "match"
    else:
        customer_match = "mismatch"
        notes.append(f'The documents bill "{bill_to.value}", not "{customer_name}".')

    currency, currency_conflict = pick(docs, "currency")
    terms, terms_conflict = pick(docs, "payment_terms_days")
    po, po_conflict = pick(docs, "po_number")
    split_fact, _ = pick(docs, "invoicing.separate_invoice_per")
    split = split_fact.value if split_fact and split_fact.confident else None

    people = gather_consultants(docs)

    # Billing period. Monthly invoicing (or not stated): the month of the
    # newest timesheet, adding up weekly / bi-weekly sheets in that month.
    # Weekly / bi-weekly / semi-monthly invoicing: just the newest period.
    freq_fact, _ = pick(docs, "invoicing.frequency")
    by_month = not (freq_fact and str(freq_fact.value) in ("weekly", "biweekly", "semi_monthly"))
    latest = [lt for c in people if (lt := _latest_timesheet(c))]
    ends = [e for _, _, t in latest if (e := _iso(t.get("period_end")))]
    sheets: dict[str, list[tuple[SourceDoc, int, dict]]] = {}
    if ends:
        newest = max(latest, key=lambda lt: (_iso(lt[2].get("period_end")) or date.min, lt[0].uploaded_at))
        n_start, n_end = _ts_range(newest[2])
        if by_month and n_start and n_end and n_start <= n_end:
            month = _main_month(n_start, n_end)
            for c in people:
                parts = _month_timesheets(c, month)
                if parts:
                    sheets[c.name] = parts
        else:
            for c in people:
                lt = _latest_timesheet(c)
                if lt and _iso(lt[2].get("period_end")) == max(ends):
                    sheets[c.name] = [lt]
        ranges = [_ts_range(t) for parts in sheets.values() for _, _, t in parts]
        period_end = max(e for _, e in ranges if e)
        starts = [s for s, _ in ranges if s]
        period_start = min(starts) if starts else period_end.replace(day=1)
        added_up = [name for name, parts in sheets.items() if len(parts) > 1]
        if added_up:
            notes.append(f"Added up {sum(len(sheets[n]) for n in added_up)} timesheets for {', '.join(added_up)} "
                         f"({period_label(period_start, period_end)}). Untick any you've already billed.")
    else:
        period_start, period_end = previous_month(today)
        notes.append("No timesheet found, so quantities are left for you to enter.")

    # Who to bill: people with a timesheet for this period; with no timesheets,
    # everyone whose engagement covers the period.
    billable: list[tuple[Consultant, dict | None, list[tuple[SourceDoc, int]]]] = []
    for c in people:
        if ends:
            if c.name in sheets:
                parts = sheets[c.name]
                billable.append((c, _combine(parts), [(d, i) for d, i, _ in parts]))
        else:
            start, _ = c.best_resource_fact("start_date")
            end, _ = c.best_resource_fact("end_date")
            s = _iso(start.value) if start else None
            e = _iso(end.value) if end else None
            if (s is None or s <= period_end) and (e is None or e >= period_start):
                billable.append((c, None, []))

    lines_by_person: list[tuple[Consultant, list[Line], str | None]] = []
    own_period: dict[str, tuple[date, date]] = {}
    for c, ts, ts_parts in billable:
        ranges = [_ts_range(d.values["timesheets"][i]) for d, i in ts_parts]
        ps = min((r[0] for r in ranges if r[0]), default=period_start)
        pe = max((r[1] for r in ranges if r[1]), default=period_end)
        own_period[c.name] = (ps, pe)
        lines_by_person.append((c, *_lines_for(c, ts, ts_parts, ps, pe)))

    # Group into invoices.
    groups: dict[str, list[tuple[Consultant, list[Line], str | None]]] = {}
    if split == "consultant":
        for item in lines_by_person:
            groups.setdefault(item[0].name, []).append(item)
    elif split == "po" or (split is None and len({p for _, _, p in lines_by_person if p}) > 1):
        for item in lines_by_person:
            groups.setdefault(item[2] or (str(po.value) if po else "—"), []).append(item)
    else:
        groups["all"] = lines_by_person

    # Headings the client's documents ask for (only when stated clearly).
    client_labels = {}
    for path, key in (("invoice_format.items_label", "items_label"), ("invoice_format.quantity_label", "units_label"),
                      ("invoice_format.rate_label", "price_label"), ("invoice_format.amount_label", "amount_label")):
        f, _ = pick(docs, path)
        if f is not None and f.confident:
            client_labels[key] = str(f.value)[:40]

    proposals = []
    for key, items in groups.items():
        g_start = min((own_period[c.name][0] for c, _, _ in items), default=period_start)
        g_end = max((own_period[c.name][1] for c, _, _ in items), default=period_end)
        period_text = period_label(g_start, g_end)
        if key == "all":
            label = "All consultants" if len(items) != 1 else items[0][0].name
        elif split == "consultant":
            label = items[0][0].name
        else:
            label = f"PO {key}"
        # combined: the documents say clearly "one invoice for all consultants"
        # (not just "nothing said"); AI billing then adds later timesheets to it.
        p = Proposal(label=label, client_labels=client_labels or None, period_start=g_start, period_end=g_end,
                     combined=key == "all" and split == "none")
        p.sources = {"customer": _refs([bill_to]), "currency": _refs([currency]), "terms": _refs([terms])}
        p.notes = {"currency": _others(all_facts(docs, "currency"), currency) if currency_conflict else None,
                   "terms": _others(all_facts(docs, "payment_terms_days"), terms) if terms_conflict else None}
        # Reference: the group's PO, else the documents' PO.
        group_pos = {x for _, _, x in items if x}
        if len(group_pos) == 1:
            p.reference = group_pos.pop()
            p.sources["reference"] = _refs_list(ln.sources.get("po") for _, lines, x in items if x == p.reference for ln in lines[:1])
        elif po is not None:
            p.sources["reference"] = _refs([po])
            if po_conflict:
                p.notes["reference"] = _others(all_facts(docs, "po_number"), po)
            p.reference = str(po.value)
            if not po.confident or po_conflict:
                p.review.add("reference")
        else:
            p.review.add("reference")
        if currency is not None:
            p.currency = str(currency.value)
            if not currency.confident or currency_conflict:
                p.review.add("currency")
        else:
            p.review.add("currency")
        if terms is not None:
            p.payment_terms_days = int(terms.value)
            if not terms.confident or terms_conflict:
                p.review.add("terms")
        else:
            p.review.add("terms")
        who = items[0][0].name if len(items) == 1 else "Consulting services"
        p.summary = f"{who} — {period_text}" if period_text else who
        for _, lines, _ in items:
            p.lines.extend(lines)
        if not p.lines:
            p.review.add("lines")
        if customer_match == "mismatch":
            p.review.add("customer")
        proposals.append(p)

    if not people:
        notes.append("No consultants or rates were found in the documents.")
    else:
        no_rate = [c.name for c in people if c.best_resource_fact("rate")[0] is None
                   and any(c.name == ln.consultant for p in proposals for ln in p.lines)]
        if no_rate:
            notes.append(f"No rate found for {', '.join(no_rate)}. Upload their PO / SOW or enter the rate.")

    return {
        "proposals": [p.as_dict() for p in proposals],
        "split": split,
        "customer_match": customer_match,
        "documents_named": str(bill_to.value) if bill_to else None,
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "notes": notes,
    }


def _refs_list(groups) -> list[list[str]]:
    out: list[list[str]] = []
    for g in groups:
        out.extend(r for r in (g or []) if r not in out)
    return out


def _lines_for(c: Consultant, ts: dict | None, ts_parts: list[tuple[SourceDoc, int]],
               period_start: date, period_end: date) -> tuple[list[Line], str | None]:
    """The invoice line(s) for one consultant, plus their PO number."""
    rate, rate_conflict = c.best_resource_fact("rate")
    unit_fact, _ = c.best_resource_fact("rate_unit")
    ot_rate, _ = c.best_resource_fact("overtime_rate")
    role, _ = c.best_resource_fact("role")
    kind_fact, _ = c.best_resource_fact("kind")
    kind = str(kind_fact.value) if kind_fact else guess_kind(c.name, str(role.value) if role else None)
    client, _ = c.best_resource_fact("end_client")
    po, _ = c.best_resource_fact("po_number")
    unit = str(unit_fact.value) if unit_fact else None

    def ts_ok(key: str) -> bool:
        # Every sheet behind the number must be confident. When weekly sheets
        # are added up, one that runs into another month can't be split by
        # day, so the total needs a look.
        if not ts_parts:
            return False
        if len(ts_parts) > 1:
            ranges = [_ts_range(d.values["timesheets"][i]) for d, i in ts_parts]
            for start, end in ranges:
                if start and end and (start.year, start.month) != (end.year, end.month):
                    return False
            # (3) two sheets sharing days (e.g. 1-15 and 2-16): hours may be counted twice
            ranges = sorted(r for r in ranges if r[0] and r[1])
            if any(b[0] <= a[1] for a, b in zip(ranges, ranges[1:])):
                return False
        return all(_confident(d, f"timesheets.{i}.{key}") for d, i in ts_parts)

    review: set[str] = set()
    price = _money(rate.value) if rate else None
    if price is None or not rate.confident or rate_conflict or unit is None:
        review.add("unit_price")

    hours = ts.get("regular_hours") if ts else None
    days = ts.get("days_worked") if ts else None
    leave = ts.get("leave_days") if ts else None
    qty: str | None = None
    basis = ""
    if unit == "hour" and hours is not None:
        qty, basis = _qty(hours), f"{_qty(hours)} hrs"
        if not ts_ok("regular_hours"):
            review.add("quantity")
    elif unit == "day" and days is not None:
        qty, basis = _qty(days), f"{_qty(days)} days"
        if not ts_ok("days_worked"):
            review.add("quantity")
    elif unit == "week" and days is not None:
        weeks = Decimal(str(days)) / Decimal(5)
        qty, basis = _qty(weeks), f"{_qty(days)} days = {_qty(weeks)} weeks"
        review.add("quantity")  # assumes a 5-day week
    elif unit == "month":
        if days is not None and leave:
            qty = _qty(Decimal(str(days)) / (Decimal(str(days)) + Decimal(str(leave))))
            basis = f"{_qty(days)} of {_qty(Decimal(str(days)) + Decimal(str(leave)))} days"
            review.add("quantity")  # leave policy decides if this is right
        else:
            qty, basis = "1", "1 month"
    elif unit == "fixed":
        qty = "1"
    elif unit is None and rate is None and hours is not None:
        # Only a timesheet, no PO / SOW rate: keep its hours and bill them
        # hourly, but both the unit and the missing rate need a look.
        qty, basis, unit = _qty(hours), f"{_qty(hours)} hrs", "hour"
        review.add("quantity")
    else:
        review.add("quantity")

    rate_text = f" @ {price}/{UNIT_LABEL.get(unit or '', unit or '?')}" if price else ""
    period_text = period_label(period_start, period_end)
    desc_parts = [x for x in (str(role.value) if role else None, str(client.value) if client else None) if x]
    if period_text:
        desc_parts.append(period_text + (f" ({basis}{rate_text})" if basis else ""))
    description = " · ".join(desc_parts)
    lines = [Line(name=c.name, description=description, quantity=qty, unit_price=price, review=review, consultant=c.name, unit=unit, kind=kind)]
    name_facts = c.resource_facts("name")
    ts_key = {"hour": "regular_hours", "day": "days_worked", "week": "days_worked"}.get(unit or "", "regular_hours")
    if unit == "month" and not (days is not None and leave):
        qty_refs = _refs([unit_fact])
    else:
        qty_refs = [[d.id, p] for d, i in ts_parts for p in d.origin.get(f"timesheets.{i}.{ts_key}", [f"timesheets.{i}.{ts_key}"])
                    if _get(d.values, f"timesheets.{i}.{ts_key}") is not None] if qty is not None else []
    lines[0].sources = {
        "name": _refs(name_facts[:1]) or [[d.id, f"timesheets.{i}.name"] for d, i in ts_parts[:1]],
        "quantity": qty_refs,
        "unit_price": _refs([rate]),
        "po": _refs([po]),
    }
    if rate_conflict and rate is not None:
        lines[0].notes["unit_price"] = _others(c.resource_facts("rate"), rate)

    ot_hours = ts.get("overtime_hours") if ts else None
    if ot_hours:
        ot_review: set[str] = set()
        ot_price = _money(ot_rate.value) if ot_rate else price
        if ot_rate is None or not ot_rate.confident:
            ot_review.add("unit_price")  # no OT rate stated: billed at the normal rate
        if not ts_ok("overtime_hours"):
            ot_review.add("quantity")
        ot_refs = [[d.id, p] for d, i in ts_parts for p in d.origin.get(f"timesheets.{i}.overtime_hours", [f"timesheets.{i}.overtime_hours"])
                   if _get(d.values, f"timesheets.{i}.overtime_hours") is not None]
        lines.append(Line(
            sources={"name": lines[0].sources["name"], "quantity": ot_refs, "unit_price": _refs([ot_rate or rate])},
            name=f"{c.name} — overtime",
            description=f"Overtime · {period_text} ({_qty(ot_hours)} hrs)" if period_text else "Overtime",
            quantity=_qty(ot_hours),
            unit_price=ot_price,
            review=ot_review,
            consultant=c.name,
            unit="hour",
            kind=kind,
        ))
    return lines, (str(po.value) if po else None)
