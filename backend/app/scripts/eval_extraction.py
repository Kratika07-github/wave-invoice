"""Measure how accurate AI extraction is on the sample documents.

    cd backend && source venv/bin/activate
    python -m app.scripts.eval_extraction ~/Downloads

Reads every sample file it knows (below) from that folder, runs the real
extraction (your GROQ_API_KEY from backend/.env), and compares each field with
the right answer. Files it doesn't find are skipped.

Each field lands in one of these buckets:
  correct            right value, no review needed
  correct, flagged   right value, but marked "Review it once" (extra check)
  WRONG, flagged     wrong value, but marked "Review it once" (caught)
  WRONG, unflagged   wrong value and NOT marked (the dangerous one)
  missing            the AI didn't return the field
Only use dummy / masked documents: their text is sent to the AI provider.
"""

from __future__ import annotations

import sys
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.core import document_extract, llm
from app.core.document_images import page_images
from app.core.document_text import extract_text, guess_doc_type


def _ts(name, start, end, reg, ot, days, leave):
    return {f"timesheets[{name}].period_start": start, f"timesheets[{name}].period_end": end,
            f"timesheets[{name}].regular_hours": reg, f"timesheets[{name}].overtime_hours": ot,
            f"timesheets[{name}].days_worked": days, f"timesheets[{name}].leave_days": leave,
            "document_type": "timesheet"}


# file name -> {field: right answer}. resources[...] / timesheets[...] are
# found by person name, so the order the AI lists them in doesn't matter.
GOLDEN: dict[str, dict] = {
    "Brightline_SOW_Arjun_Kavya.pdf": {
        "document_type": "sow", "bill_to.name": "Brightline Technologies Inc.", "po_number": "BL-PO-4471",
        "currency": "USD", "payment_terms_days": 30, "invoicing.separate_invoice_per": "none",
        "resources[Arjun Mehta].rate": "72.00", "resources[Arjun Mehta].rate_unit": "hour",
        "resources[Arjun Mehta].overtime_rate": "90.00", "resources[Arjun Mehta].start_date": "2026-09-01",
        "resources[Arjun Mehta].end_client": "Harbor Logistics Group",
        "resources[Kavya Rao].rate": "9500.00", "resources[Kavya Rao].rate_unit": "month",
        "resources[Kavya Rao].role": "Project Manager",
    },
    "Dwellfox LLC_Priya Nair_PO.pdf": {
        "document_type": "po", "bill_to.name": "Softcom Systems, Inc.", "po_number": "PO-SS-2026-118",
        "currency": "USD", "payment_terms_days": 35,
        "resources[Priya Nair].rate": "65.00", "resources[Priya Nair].rate_unit": "hour",
        "resources[Priya Nair].overtime_rate": "85.00", "resources[Priya Nair].start_date": "2026-08-03",
        "resources[Priya Nair].end_client": "Northwind Health Systems", "resources[Priya Nair].role": "QA Lead",
    },
    "MSA__WO_Procastle_Corp_LLC_part_2_-_signed.pdf": {
        "bill_to.name": "Kforce Inc.", "currency": "USD",
        "resources[Mohammed Waseem].rate": "70.00", "resources[Mohammed Waseem].rate_unit": "hour",
        "resources[Mohammed Waseem].start_date": "2024-02-19", "resources[Mohammed Waseem].end_date": "2024-05-17",
        "resources[Mohammed Waseem].role": "Workday Configuration",
    },
    "Timesheet_Arjun_Mehta_Oct2026.xlsx": _ts("Arjun Mehta", "2026-10-01", "2026-10-31", 176, 6, 22, 0),
    "Timesheet_Kavya_Rao_Oct2026.xlsx": _ts("Kavya Rao", "2026-10-01", "2026-10-31", 176, 0, 22, 0),
    "Timesheet_Kavya_Rao_Oct2026_with_leave.xlsx": _ts("Kavya Rao", "2026-10-01", "2026-10-31", 160, 0, 20, 2),
    "Timesheet_Priya_Nair_Oct2026.xlsx": _ts("Priya Nair", "2026-10-01", "2026-10-31", 176, 4, 22, 0),
    "Timesheet_Neha_Gupta_Oct2026.xlsx": _ts("Neha Gupta", "2026-10-01", "2026-10-31", 168, 0, 21, 1),
    "Timesheet_Syed_Muhammad_Asim_Oct2026.xlsx": _ts("Syed Muhammad Asim", "2026-10-01", "2026-10-31", 168, 6, 21, 1),
    "Timesheet_Mohammed_Waseem_Oct2026.xlsx": _ts("Mohammed Waseem", "2026-10-01", "2026-10-31", 168, 0, 21, 1),
}


def _norm_name(s: str) -> str:
    return " ".join("".join(ch for ch in s.lower() if ch.isalnum() or ch == " ").split())


def _lookup(values: dict, conf: dict, field: str):
    """(value, confidence path) for a golden field, or (None, None)."""
    if "[" in field:
        section, rest = field.split("[", 1)
        who, key = rest.split("].", 1)
        for i, item in enumerate(values.get(section) or []):
            name = _norm_name(str(item.get("name", "")))
            want = _norm_name(who)
            if name == want or set(name.split()) == set(want.split()):
                path = f"{section}.{i}.{key}"
                return item.get(key), path
        return None, None
    node = values
    for part in field.split("."):
        if not isinstance(node, dict) or part not in node:
            return None, None
        node = node[part]
    return node, field


def _same(got, want) -> bool:
    if got is None:
        return False
    try:
        return Decimal(str(got)) == Decimal(str(want))
    except (InvalidOperation, ValueError):
        pass
    g, w = _norm_name(str(got)), _norm_name(str(want))
    return g == w or (len(w) > 3 and (w in g or g in w))


def main(folder: str) -> None:
    root = Path(folder).expanduser()
    if not llm.is_enabled():
        sys.exit("Add GROQ_API_KEY to backend/.env first.")
    buckets = {"correct": 0, "correct, flagged": 0, "WRONG, flagged": 0, "WRONG, unflagged": 0, "missing": 0}
    problems: list[str] = []
    files = 0
    for name, golden in GOLDEN.items():
        path = root / name
        if not path.exists():
            continue
        files += 1
        result = extract_text(path, name)
        text, source = result.text, "text"
        if result.status == "scanned" and llm.vision_enabled():
            images, _ = page_images(path, name)
            text, source = document_extract.transcribe_scan(images), "ai_vision"
        if not text:
            print(f"{name}: couldn't read the file ({result.error})")
            continue
        try:
            values, conf = document_extract.extract(text, name, guess_doc_type(name, text), source=source)
        except llm.LLMError as exc:
            print(f"{name}: AI error: {exc}")
            continue
        right = 0
        for field, want in golden.items():
            got, cpath = _lookup(values, conf, field)
            flagged = cpath is None or conf.get(cpath, 0) < document_extract.REVIEW_THRESHOLD
            if got is None:
                bucket = "missing"
            elif _same(got, want):
                bucket = "correct, flagged" if flagged else "correct"
            else:
                bucket = "WRONG, flagged" if flagged else "WRONG, unflagged"
            buckets[bucket] += 1
            right += bucket.startswith("correct")
            if bucket != "correct":
                problems.append(f"  {name} · {field}: got {got!r}, expected {want!r} -> {bucket}")
        print(f"{name}: {right}/{len(golden)} fields right")
        time.sleep(1)  # be gentle with the free-tier rate limit
    total = sum(buckets.values())
    if not total:
        sys.exit(f"None of the sample files were found in {root}")
    print(f"\n{files} files, {total} fields")
    for k, v in buckets.items():
        print(f"  {k:<18} {v:>4}  ({v * 100 / total:.0f}%)")
    right = buckets["correct"] + buckets["correct, flagged"]
    print(f"\nAccuracy: {right * 100 / total:.1f}% of fields right")
    wrong = buckets["WRONG, flagged"] + buckets["WRONG, unflagged"]
    if wrong:
        print(f"Wrong values caught by 'Review it once': {buckets['WRONG, flagged']} of {wrong}")
    if problems:
        print("\nDetails:")
        print("\n".join(problems))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "~/Downloads")
