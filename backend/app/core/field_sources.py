"""Where each invoice value came from: the document, the line in it, and
whether it has been checked.

Used by "See Invoice Details" on the Documents page (By Customer) and by the
"from PO / MSA / Timesheet" labels after "Fill This Invoice". Nothing new is
read or sent anywhere: the quotes were saved when the document was read
(extracted_data["evidence"]) and the text is the document's own text.
"""

from __future__ import annotations

import re
from datetime import date

from app.core.document_extract import REVIEW_THRESHOLD
from app.core.invoice_fill import (
    DOC_LABEL,
    Fact,
    SourceDoc,
    _fold_overtime_rows,
    _get,
    _latest_timesheet,
    _money,
    _qty,
    _same,
    _ts_range,
    all_facts,
    gather_consultants,
    period_label,
)
from app.models.customer_document import CustomerDocument

UNIT_WORD = {"hour": "hour", "day": "day", "week": "week", "month": "month", "fixed": "fixed"}
_MANUAL = "__entered_by_hand__"


def source_doc(d: CustomerDocument) -> SourceDoc:
    """The fill's view of a document, knowing which fields the user checked."""
    edits = {k: v for k, v in (d.user_edits or {}).items() if k != _MANUAL and isinstance(v, dict)}
    return SourceDoc(
        id=str(d.id),
        doc_type=d.doc_type,
        uploaded_at=d.uploaded_at,
        values=d.extracted_data or {},
        confidence=d.field_confidence or {},
        confirmed=frozenset(p for p, e in edits.items() if e.get("value") is not None),
    )


# ---------------------------------------------------------------- the line in the document


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _snippet(text: str | None, quote: str | None, value, near: str | None = None) -> tuple[list[str], int | None]:
    """A few lines of the document around where the value is written, and
    which of them to highlight. `near`: the person's name, so a quote that
    appears on several rows is shown on that person's row."""
    if not text:
        return ([quote] if quote else []), (0 if quote else None)
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    norm = [_norm(ln) for ln in lines]
    needles = []
    if quote and len(_norm(quote)) >= 3:
        needles.append(_norm(quote))
    v = str(value).strip() if value is not None else ""
    if len(v) >= 4 and not re.fullmatch(r"[\d.,]+", v):
        needles.append(_norm(v))
    who = _norm(near) if near else ""

    def window(i: int) -> tuple[list[str], int]:
        lo, hi = max(0, i - 2), min(len(lines), i + 3)
        return [ln[:160] for ln in lines[lo:hi]], i - lo

    for needle in needles:
        hits = [i for i, ln in enumerate(norm) if needle in ln]
        if not hits and len(needle) > 12:  # the quote runs onto the next line
            hits = [i for i in range(len(norm) - 1) if needle in norm[i] + " " + norm[i + 1]]
        if hits:
            mine = [i for i in hits if who and who in norm[i]]
            return window((mine or hits)[0])
    return ([quote] if quote else []), (0 if quote else None)


def describe(refs: list[list[str]], docs: dict[str, CustomerDocument], snippets: bool = True) -> list[dict]:
    """[[document id, path], ...] -> what the source panel shows."""
    out = []
    for doc_id, path in refs:
        d = docs.get(doc_id)
        if not isinstance(d, CustomerDocument):
            continue
        values = d.extracted_data or {}
        value = _get(values, path)
        quote = (values.get("evidence") or {}).get(path)
        e = (d.user_edits or {}).get(path) if isinstance(d.user_edits, dict) else None
        e = e if isinstance(e, dict) else None
        conf = (d.field_confidence or {}).get(path)
        m = re.match(r"(resources|timesheets)\.(\d+)\.", path)
        near = _get(values, f"{m.group(1)}.{m.group(2)}.name") if m else None
        lines, hi = (_snippet(d.text_content, None if (e and not e.get("confirmed")) else quote, value, near)
                     if snippets else ([], None))
        out.append({
            "doc_id": doc_id,
            "customer_id": str(d.customer_id) if d.customer_id else None,
            "filename": d.original_filename,
            "doc_type": d.doc_type,
            "type_label": DOC_LABEL.get(d.doc_type, "Document"),
            "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None,
            "content_type": d.content_type,
            "path": path,
            "value": value if not hasattr(value, "quantize") else str(value),
            "lines": lines,
            "highlight": hi,
            "entered_by_you": bool(e and not e.get("confirmed")),
            "confirmed": bool(e and e.get("confirmed")),
            "review": e is None and conf is not None and float(conf) < REVIEW_THRESHOLD,
        })
    return out


def label_for(refs: list[dict]) -> str:
    """'from PO', 'from PO, MSA'."""
    names: list[str] = []
    for r in refs:
        if r["type_label"] not in names:
            names.append(r["type_label"])
    return "from " + ", ".join(names) if names else ""


def describe_fill(result: dict, docs: list[CustomerDocument]) -> None:
    """Turn each proposal's raw source refs into what the editor labels need."""
    by_id = {str(d.id): d for d in docs}
    for p in result.get("proposals", []):
        raw = p.get("sources") or {}
        p["sources"] = {k: describe(v, by_id) for k, v in raw.items()}
        p["sources"] = {k: v for k, v in p["sources"].items() if v}


# ---------------------------------------------------------------- See Invoice Details


def _status(facts: list[Fact], best: Fact | None, refs: list[dict]) -> tuple[str, str | None]:
    if best is None:
        return "missing", None
    disagree = [f for f in facts[1:] if not _same(f.value, best.value)]
    note = None
    if disagree:
        seen: list[str] = []
        for f in disagree:
            t = f"{DOC_LABEL.get(f.doc.doc_type, 'another document')} says {f.value}"
            if t not in seen:
                seen.append(t)
        note = "; ".join(seen[:2])
    first = refs[0] if refs else None
    if first and (first["confirmed"] or first["entered_by_you"]):
        return "ok", note
    if disagree or not best.confident:
        return "check", note
    return "ok", note


def _raw(v) -> str | None:
    if v is None:
        return None
    if hasattr(v, "quantize"):
        return format(v.normalize(), "f") if v == v.to_integral() else str(v)
    return str(v)


def _field(key: str, label: str, facts: list[Fact], docs: dict[str, CustomerDocument], show=None,
           kind: str = "text", missing_at: list[list[str]] | None = None) -> dict:
    """One row of Invoice Details. `targets` is where "Edit" saves it: the
    document field the value comes from (or, when no document says it, the
    main contract's field). Empty when it can't be edited from here (a sum of
    several timesheets)."""
    best = facts[0] if facts else None
    refs = describe(best.refs, docs, docs.get("__snippets__", True)) if best else []  # type: ignore[arg-type]
    status, note = _status(facts, best, refs)
    value = show(best) if (best and show) else (str(best.value) if best else None)
    if best:
        targets = best.refs if len(best.refs) == 1 else []
    else:
        targets = missing_at or []
    return {"key": key, "label": label, "value": value, "status": status, "note": note,
            "from": label_for(refs), "sources": refs, "kind": kind,
            "raw": _raw(best.value) if best else None, "targets": targets}


def _merge(fields: list[dict]) -> dict:
    """The same value from several rows (each consultant's PO number): one row,
    saved to all of them when edited."""
    out = dict(fields[0])
    seen: set = set()
    out["sources"] = [r for f in fields for r in f["sources"]
                      if (r["doc_id"], r["path"]) not in seen and not seen.add((r["doc_id"], r["path"]))]
    out["targets"] = [t for f in fields for t in f["targets"]] if all(f["targets"] for f in fields) else []
    out["status"] = "check" if any(f["status"] == "check" for f in fields) else "ok"
    out["note"] = next((f["note"] for f in fields if f["note"]), None)
    out["from"] = label_for(out["sources"])
    return out


def _terms(f: Fact) -> str:
    try:
        n = int(f.value)
    except (TypeError, ValueError):
        return str(f.value)
    return "Due on receipt" if n == 0 else f"Net {n}"


def invoice_details(docs: list[CustomerDocument], currency_default: str | None = None, snippets: bool = True) -> dict:
    """Every invoice field for one customer, with the document it comes from."""
    extracted = [d for d in docs if d.status == "extracted"]
    by_id: dict = {str(d.id): d for d in extracted}
    by_id["__snippets__"] = snippets
    src = [_fold_overtime_rows(source_doc(d)) for d in extracted]
    contract = [s for s in src if s.doc_type != "timesheet"]
    sheets = [s for s in src if s.doc_type == "timesheet"]

    currency_facts = all_facts(src, "currency")
    cur = str(currency_facts[0].value) if currency_facts else (currency_default or "")

    # Where a value no document states is saved when typed in: the main contract.
    main = max(contract, key=lambda s: s.rank).id if contract else None

    def at(path: str) -> list[list[str]]:
        return [[main, path]] if main else []

    send_to = all_facts(src, "invoicing.send_to_email") or all_facts(src, "bill_to.email")
    consultants = gather_consultants(src)
    # The PO number the invoice will carry: each consultant's own PO wins over
    # the document's general one (as when the invoice is filled).
    own_po = {c.name: c.resource_facts("po_number") for c in consultants}
    po_values = {str(f[0].value) for f in own_po.values() if f}
    po_row = None
    if not po_values:
        po_row = _field("po_number", "PO Number", all_facts(src, "po_number"), by_id, missing_at=at("po_number"))
    elif len(po_values) == 1:
        po_row = _merge([_field("po_number", "PO Number", f, by_id) for f in own_po.values() if f])
    top = [
        _field("bill_to", "Bill To", all_facts(src, "bill_to.name"), by_id, missing_at=at("bill_to.name")),
        _field("send_to", "Send To", send_to, by_id, kind="email", missing_at=at("invoicing.send_to_email")),
        *([po_row] if po_row else []),
        _field("currency", "Currency", currency_facts, by_id, kind="currency", missing_at=at("currency")),
        _field("terms", "Payment Terms", all_facts(src, "payment_terms_days"), by_id, _terms, kind="days",
               missing_at=at("payment_terms_days")),
    ]

    people = []
    for c in consultants:
        unit_facts = c.resource_facts("rate_unit")
        unit = str(unit_facts[0].value) if unit_facts else None

        def money(f: Fact, unit=unit) -> str:
            m = _money(f.value) or str(f.value)
            per = UNIT_WORD.get(unit or "")
            return f"{cur} {m}".strip() + (f" / {per}" if per and per != "fixed" else "")

        fields = []
        rate = c.resource_facts("rate")
        row = c.resources[0] if c.resources else None
        here = [[row[0].id, f"resources.{row[1]}.rate"]] if row else []
        fields.append(_field("rate", "Rate", rate, by_id, money, kind="money", missing_at=here))
        ot = c.resource_facts("overtime_rate")
        if ot:
            fields.append(_field("overtime_rate", "Overtime Rate", ot, by_id, lambda f: money(f, "hour"), kind="money"))
        client = c.resource_facts("end_client")
        if client:
            fields.append(_field("end_client", "End Client", client, by_id))
        po = own_po.get(c.name)
        if po and len(po_values) > 1:  # different POs: each consultant shows their own
            fields.append(_field("po_number", "PO Number", po, by_id))
        lt = _latest_timesheet(c)
        if lt is None:
            fields.append({"key": "hours", "label": "Hours", "value": None, "status": "waiting", "note": None,
                           "from": "", "sources": [], "kind": "number", "raw": None, "targets": []})
        else:
            d, i, t = lt
            key = "regular_hours" if t.get("regular_hours") is not None else "days_worked"
            path = f"timesheets.{i}.{key}"
            v = t.get(key)
            fact = Fact(v, d, path, float(d.confidence.get(path, 0)) >= REVIEW_THRESHOLD) if v is not None else None
            start, end = _ts_range(t)
            when = period_label(start, end)
            word = "hrs" if key == "regular_hours" else "days"
            f = _field("hours", "Hours" if key == "regular_hours" else "Days Worked", [fact] if fact else [], by_id,
                       lambda f: f"{_qty(f.value)} {word}" + (f" · {when}" if when else ""), kind="number")
            if t.get("overtime_hours"):
                f["value"] = (f["value"] or "") + f" + {_qty(t['overtime_hours'])} OT hrs"
            f["period_end"] = end.isoformat() if isinstance(end, date) else None
            fields.append(f)
        role = c.resource_facts("role")
        people.append({"name": c.name, "role": str(role[0].value) if role else None, "fields": fields})

    flat = top + [f for p in people for f in p["fields"]]
    to_check = sum(1 for f in flat if f["status"] == "check")
    latest = None
    for s in sheets:
        for t in s.values.get("timesheets") or []:
            _, end = _ts_range(t) if isinstance(t, dict) else (None, None)
            if end and (latest is None or end > latest[1]):
                latest = (_ts_range(t)[0], end)
    return {
        "top": top,
        "consultants": people,
        "to_check": to_check,
        "checked": sum(1 for f in flat if f["status"] == "ok"),
        "total": sum(1 for f in flat if f["status"] in ("ok", "check")),
        "waiting_timesheet": any(f["status"] == "waiting" for f in flat) or not sheets,
        "latest_timesheet": period_label(*latest) if latest else None,
        "has_contract": bool(contract),
    }
