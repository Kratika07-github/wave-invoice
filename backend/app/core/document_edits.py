"""Corrections the user makes to what the AI read from a document
("Billing details" on the Documents page).

An edit replaces the value in extracted_data, marks it fully confident (the
user checked it) and is remembered in user_edits with the AI's original value,
so it can be undone and survives a re-extraction:

    user_edits = {"resources.0.rate": {"value": "85.00", "ai_value": "58.00", "ai_confidence": 0.5,
                  "row_ai_name": "Jamal Zaidi", "row_name": "Jamal Zaidi", "added": false, "at": "..."}}

Rows (consultants / timesheet people) are identified by person, not position:
"row_ai_name" is the name the AI gave that row, "added" marks a row the user
added by hand ("row_name" is its name). After a re-extraction each row's edits
go back to the same person even if the AI lists people in another order.

Typing the AI's own value = "Looks right": the field is confirmed (no longer
flagged) until the AI reads something different.

Invoices are built from extracted_data, so every invoice made from this
document afterwards uses the corrected value. Pure functions, no database.
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone

from app.core.document_extract import _KINDS, REVIEW_THRESHOLD, _coerce

# The fields that matter for an invoice, in the order they're shown.
TOP_FIELDS = (
    "bill_to.name", "bill_to.email", "bill_to.address", "invoicing.send_to_email", "po_number", "currency",
    "payment_terms_days", "invoicing.separate_invoice_per", "invoicing.frequency",
)
RESOURCE_FIELDS = ("name", "role", "kind", "rate", "rate_unit", "overtime_rate", "start_date", "end_date",
                   "po_number", "end_client")
TIMESHEET_FIELDS = ("name", "period_start", "period_end", "regular_hours", "overtime_hours", "days_worked",
                    "leave_days", "approved")
LISTS = {"resources": RESOURCE_FIELDS, "timesheets": TIMESHEET_FIELDS}
MAX_ROWS = 50
_ROW_META = ("row_ai_name", "row_name", "added")


class EditError(ValueError):
    pass


def _kind(path: str) -> str:
    return _KINDS.get(path.rsplit(".", 1)[-1], "text")


def parse_path(path: str) -> tuple[str, int | None, str]:
    """"po_number" -> ("po_number", None, ""); "resources.2.rate" -> ("resources", 2, "rate")."""
    if path in TOP_FIELDS:
        return path, None, ""
    parts = path.split(".")
    if len(parts) == 3 and parts[0] in LISTS and parts[1].isdigit() and parts[2] in LISTS[parts[0]]:
        return parts[0], int(parts[1]), parts[2]
    raise EditError(f"{path} can't be edited here")


def _get(values: dict, path: str):
    node = values
    for part in path.split("."):
        if isinstance(node, list):
            if not part.isdigit() or int(part) >= len(node):
                return None
            node = node[int(part)]
        elif isinstance(node, dict):
            node = node.get(part)
        else:
            return None
    return node


def _set(values: dict, path: str, value) -> None:
    section, index, key = parse_path(path)
    if index is None:
        node = values
        parts = path.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        if value is None:
            node.pop(parts[-1], None)
        else:
            node[parts[-1]] = value
        return
    rows = values.setdefault(section, [])
    if index > len(rows) or index >= MAX_ROWS:
        raise EditError("Add the rows in order")
    if index == len(rows):
        rows.append({})
    if value is None:
        rows[index].pop(key, None)
    else:
        rows[index][key] = value


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def clean(path: str, raw) -> object:
    """The value as the invoice engine expects it, or EditError."""
    parse_path(path)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    value, ok = _coerce(_kind(path), raw)
    if value is None or not ok:
        raise EditError(f"{_label(path)}: \"{raw}\" isn't a valid value")
    return value


def _label(path: str) -> str:
    return path.rsplit(".", 1)[-1].replace("_", " ").capitalize()


def _order(path: str) -> tuple:
    section, index, key = parse_path(path)
    return (index is not None, section, index or 0, key != "name", key)


def apply_changes(values: dict, conf: dict, edits: dict, changes: dict) -> tuple[dict, dict, dict]:
    """New (values, confidence, user_edits) with the user's changes applied.
    A change of None (or "") clears the field."""
    values, conf, edits = copy.deepcopy(values or {}), dict(conf or {}), copy.deepcopy(edits or {})
    now = datetime.now(timezone.utc).isoformat()
    before = copy.deepcopy(values)
    touched_rows: set[tuple[str, int]] = set()
    for path in sorted(changes, key=_order):  # rows in order, a row's name first
        raw = changes[path]
        section, index, _ = parse_path(path)
        old = _get(values, path)
        if old is not None and raw is not None and _text(raw).strip() == _text(old):
            value = old  # "Looks right": keep the AI's value as it is
        else:
            value = clean(path, raw)
        if path not in edits:
            edits[path] = {"ai_value": old, "ai_confidence": conf.get(path)}
        _set(values, path, value)
        edits[path].update(value=value, at=now)
        if index is not None:
            touched_rows.add((section, index))
    # Who each touched row is: the AI's name for it, or a row added by hand.
    for section, index in touched_rows:
        ai_rows = before.get(section) or []
        prefix = f"{section}.{index}."
        sibling = next((e for p, e in edits.items() if p.startswith(prefix) and "added" in e), None)
        if sibling:
            meta = {k: sibling.get(k) for k in _ROW_META}
        else:
            added = index >= len(ai_rows)
            meta = {"added": added, "row_ai_name": None if added else (ai_rows[index] or {}).get("name")}
        meta["row_name"] = (values[section][index] or {}).get("name")
        for p, e in edits.items():
            if p.startswith(prefix):
                e.update(meta)
    for path in changes:
        e = edits.get(path)
        if e is None:
            continue
        e["confirmed"] = e["value"] is not None and e["value"] == e["ai_value"]
        if e["value"] is None:
            conf.pop(path, None)
        else:
            conf[path] = 1.0
    return values, conf, edits


def _drop_row(values: dict, conf: dict, edits: dict, section: str, index: int) -> dict:
    """Remove a row the user added and shift the later rows' paths."""
    del values[section][index]
    if not values[section]:
        values.pop(section)

    def shift(path: str) -> str | None:
        parts = path.split(".")
        if len(parts) != 3 or parts[0] != section or not parts[1].isdigit():
            return path
        i = int(parts[1])
        if i == index:
            return None
        return f"{section}.{i - 1}.{parts[2]}" if i > index else path

    new_edits = {}
    for p, e in edits.items():
        q = shift(p)
        if q:
            new_edits[q] = e
    for p in list(conf):
        c = conf.pop(p)
        q = shift(p)
        if q:
            conf[q] = c
    return new_edits


def undo(values: dict, conf: dict, edits: dict, paths: list[str]) -> tuple[dict, dict, dict]:
    """Put back what the AI read for these fields. A row the user added
    disappears once nothing is left in it."""
    values, conf, edits = copy.deepcopy(values or {}), dict(conf or {}), copy.deepcopy(edits or {})
    valid = []
    for p in set(paths):
        try:
            valid.append((_order(p), p))
        except EditError:
            continue
    for _, path in sorted(valid, reverse=True):  # later rows first: removals don't shift the rest
        e = edits.pop(path, None)
        if e is None:
            continue
        _set(values, path, e.get("ai_value"))
        if e.get("ai_value") is None or e.get("ai_confidence") is None:
            conf.pop(path, None)
        else:
            conf[path] = e["ai_confidence"]
        section, index, _ = parse_path(path)
        if index is not None and e.get("added") and not (values.get(section) or [{}])[index]:
            edits = _drop_row(values, conf, edits, section, index)
    return values, conf, edits


def _find_row(rows: list[dict], name: str | None, taken: set[int]) -> int | None:
    """Index of this person in a new reading: same name, or one clear near match."""
    if not name:
        return None
    from app.core.invoice_fill import _name_key, names_match

    free = [i for i in range(len(rows)) if i not in taken and rows[i].get("name")]
    exact = [i for i in free if sorted(_name_key(str(rows[i]["name"]))) == sorted(_name_key(name))]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    if any(len(w) == 1 for w in _name_key(name)):
        return None  # "A. Shah" could be anyone called Shah: don't guess
    near = [i for i in free if not any(len(w) == 1 for w in _name_key(str(rows[i]["name"])))
            and names_match(str(rows[i]["name"]), name)]
    return near[0] if len(near) == 1 else None


def reapply(values: dict, conf: dict, edits: dict) -> tuple[dict, dict, dict]:
    """After the AI reads the document again: keep the user's corrections,
    each on the same person as before. A confirmation ("Looks right") is
    dropped when the AI now reads something different."""
    if not edits:
        return values, conf, edits
    values, conf = copy.deepcopy(values), dict(conf)
    kept: dict = {}
    groups: dict[tuple[str, int], dict[str, dict]] = {}
    for path, e in edits.items():
        try:
            section, index, key = parse_path(path)
        except EditError:
            continue
        if index is None:
            _reapply_one(values, conf, kept, path, e)
        else:
            groups.setdefault((section, index), {})[key] = e
    for section in LISTS:
        rows = values.get(section) or []
        taken: set[int] = set()
        for (sec, _), row_edits in sorted(groups.items()):
            if sec != section:
                continue
            meta = next(iter(row_edits.values()))
            who = meta.get("row_name") if meta.get("added") else meta.get("row_ai_name")
            hit = _find_row(rows, who, taken)
            if hit is None and not meta.get("added") and meta.get("row_name") != who:
                hit = _find_row(rows, meta.get("row_name"), taken)
            if hit is None:
                if len(rows) >= MAX_ROWS:
                    continue
                name = meta.get("row_name") or who
                rows.append({"name": name} if name else {})
                hit = len(rows) - 1
                if name and "name" not in row_edits:
                    conf[f"{section}.{hit}.name"] = 1.0
            taken.add(hit)
            values[section] = rows
            for key, e in row_edits.items():
                _reapply_one(values, conf, kept, f"{section}.{hit}.{key}", e)
    return values, conf, kept


def _reapply_one(values: dict, conf: dict, kept: dict, target: str, e: dict) -> None:
    new_ai, new_conf = _get(values, target), conf.get(target)
    if e.get("confirmed") and new_ai != e.get("value"):
        return  # the AI now reads something else: show that, flagged as usual
    try:
        _set(values, target, e.get("value"))
    except EditError:
        return
    if e.get("value") is None:
        conf.pop(target, None)
    else:
        conf[target] = 1.0
    kept[target] = {**e, "ai_value": new_ai, "ai_confidence": new_conf}


def has_billing_content(values: dict) -> bool:
    """Enough for an invoice to use: a customer name, or a named row."""
    if _get(values or {}, "bill_to.name"):
        return True
    return any(isinstance(r, dict) and r.get("name") for s in LISTS for r in (values or {}).get(s) or [])


def details(values: dict, conf: dict, edits: dict) -> dict:
    """What the Billing details card shows: every invoice field (blank when
    the document doesn't say), whether it needs a look, and what was edited."""
    values, conf, edits = values or {}, conf or {}, edits or {}

    def field(path: str) -> dict:
        v = _get(values, path)
        c = conf.get(path)
        e = edits.get(path)
        return {
            "path": path,
            "value": v,
            "review": e is None and v is not None and c is not None and float(c) < REVIEW_THRESHOLD,
            "edited": e is not None and not e.get("confirmed"),
            "confirmed": e is not None and bool(e.get("confirmed")),
            "ai_value": e.get("ai_value") if e else None,
        }

    out = {"top": [field(p) for p in TOP_FIELDS], "resources": [], "timesheets": []}
    for section, keys in LISTS.items():
        for i, _row in enumerate((values.get(section) or [])[:MAX_ROWS]):
            out[section].append([field(f"{section}.{i}.{k}") for k in keys])
    return out


def review_count(values: dict, conf: dict, edits: dict) -> int:
    d = details(values, conf, edits)
    flat = d["top"] + [f for rows in (d["resources"], d["timesheets"]) for row in rows for f in row]
    return sum(1 for f in flat if f["review"])
