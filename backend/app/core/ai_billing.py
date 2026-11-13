"""AI billing: turn timesheets into draft invoices awaiting approval.

When the switch is on, a run goes through the business's timesheets (the ones
uploaded on Bill from Timesheets or a customer's tab) and, for each one that's
ready, builds the invoice with the same engine as Bill from Timesheets (the
customer's MSA / SOW / PO give rates, terms, PO number...).

AI mode is stricter than Bill from Timesheets. A timesheet is only billed if:
  - it's filed under a customer
  - it isn't marked "not approved" (MSAs bill client-approved hours only)
  - its period ended in the last 90 days
  - it doesn't look like it's already on a hand-made invoice
  - every line has hours and a rate
  - the period isn't already invoiced (same check as Bill from Timesheets)
Everything else is listed for the user ("needs your input") with the reason.

Created invoices are ordinary drafts; fill_source["ai"] marks them as
awaiting approval (the approval screen comes with the Invoices page).
"""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

MAX_AGE_DAYS = 90  # periods that ended longer ago are left to the user
LOOKBACK_UPLOAD_DAYS = 180  # timesheets uploaded longer ago aren't looked at
MANUAL_WINDOW_DAYS = 45  # a hand-made invoice up to this long after the period may already bill it

_locks: dict[uuid.UUID, threading.Lock] = {}
_pending: set[uuid.UUID] = set()
_guard = threading.Lock()


def _iso(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def run_ai_billing(business_id: uuid.UUID, trigger: str) -> None:
    """Run now, or (if a run is already going for this business) once more
    right after it. Opens its own database session."""
    with _guard:
        lock = _locks.setdefault(business_id, threading.Lock())
    while True:
        if not lock.acquire(blocking=False):
            with _guard:
                _pending.add(business_id)
            # the running pass may have finished meanwhile: try once more
            if not lock.acquire(blocking=False):
                return
        try:
            while True:
                with _guard:
                    _pending.discard(business_id)
                _run_once(business_id, trigger)
                with _guard:
                    if business_id not in _pending:
                        break
                trigger = "new_timesheet"
        finally:
            lock.release()
        with _guard:  # a request that arrived while releasing
            if business_id not in _pending:
                return
        trigger = "new_timesheet"


def is_running(business_id: uuid.UUID) -> bool:
    lock = _locks.get(business_id)
    return bool(lock and lock.locked())


def maybe_run_after_timesheet(doc_id: uuid.UUID) -> None:
    """Called by the extraction pipeline: once the last timesheet of an upload
    has been read, run AI billing if it's switched on."""
    from app.core.activity import background_session
    from app.models.business import Business
    from app.models.customer_document import CustomerDocument

    db = background_session("ai")
    try:
        doc = db.get(CustomerDocument, doc_id)
        if doc is None or doc.doc_type != "timesheet":
            return
        business = db.get(Business, doc.business_id)
        if business is None or not business.ai_billing_enabled:
            return
        busy = reading_timesheets(db, business.id).first()
        business_id = business.id
    finally:
        db.close()
    if busy is None:
        run_ai_billing(business_id, "new_timesheet")


STUCK_AFTER = timedelta(minutes=15)  # a document "being read" for longer has stalled (e.g. a restart)


def reading_timesheets(db: Session, business_id: uuid.UUID):
    """Timesheets of this business still being read (recently: stalled ones don't count)."""
    from app.models.customer_document import CustomerDocument

    since = datetime.now(timezone.utc) - STUCK_AFTER
    return db.query(CustomerDocument.id).filter(
        CustomerDocument.business_id == business_id, CustomerDocument.doc_type == "timesheet",
        CustomerDocument.status.in_(("processing", "extracting")), CustomerDocument.updated_at >= since,
    )


def _run_once(business_id: uuid.UUID, trigger: str) -> None:
    from app.core.activity import background_session
    from app.models.ai_run import AiRun
    from app.models.business import Business

    db = background_session("ai")
    run = None
    try:
        business = db.get(Business, business_id)
        if business is None or not business.ai_billing_enabled:
            return
        run = AiRun(business_id=business_id, trigger=trigger, status="running")
        db.add(run)
        db.commit()
        created, attention, skipped = bill(db, business, date.today(), run_id=run.id)  # noqa: DTZ011 — local invoice date
        run = db.get(AiRun, run.id)
        run.created, run.attention, run.skipped = created, attention, skipped
        run.status, run.finished_at = "done", datetime.now(timezone.utc)
        db.commit()
        _notify_run(db, business_id, run.id, created, attention)
    except Exception as exc:  # noqa: BLE001
        log.exception("AI billing failed for %s", business_id)
        db.rollback()
        if run is not None:
            r = db.get(AiRun, run.id)
            if r is not None:
                r.status, r.error, r.finished_at = "failed", str(exc)[:500], datetime.now(timezone.utc)
                db.commit()
                from app.core.notify import BILL_PAGE, notify
                from app.models.notification import NotificationEvent as E

                notify(db, business_id, E.AI_BILLING_FAILED, f"AI billing couldn't finish: {str(exc)[:200]}",
                       link=BILL_PAGE, key=f"ai_failed:{date.today().isoformat()}", commit=True)  # noqa: DTZ011
    finally:
        db.close()


def _notify_run(db: Session, business_id, run_id, created: list, attention: list) -> None:
    """The bell: invoices the AI made (waiting for approval) and timesheets it couldn't bill."""
    from app.core.notify import BILL_PAGE, money, notify
    from app.models.notification import NotificationEvent as E

    for c in created:
        what = f"{c.get('number')} for {c.get('title')} ({money(c.get('total'), c.get('currency'))})"
        review = c.get("review_count") or 0
        tail = f" · {review} field{'s' if review != 1 else ''} to review" if review else ""
        if c.get("updated"):
            notify(db, business_id, E.AI_INVOICE_READY, f"AI updated {what}: check it again before approving{tail}",
                   invoice_id=c.get("invoice_id"), key=f"ai_updated:{c.get('invoice_id')}:{run_id}")
        else:
            notify(db, business_id, E.AI_INVOICE_READY, f"AI made {what}, waiting for your approval{tail}",
                   invoice_id=c.get("invoice_id"), key=f"ai_made:{c.get('invoice_id')}")
    for a in attention:
        name = a.get("filename") or "A timesheet"
        if a.get("code") == "no_customer":  # same key as when it was read: told once
            notify(db, business_id, E.TIMESHEET_NEEDS_INPUT, f"{name}: pick its customer on Bill From Timesheets",
                   link=BILL_PAGE, key=f"ts_input:{a.get('doc_id')}")
        else:
            notify(db, business_id, E.AI_NEEDS_YOU, f"AI couldn't bill {name}: {a.get('reason') or ''}".strip(),
                   link=BILL_PAGE, key=f"ai_attention:{a.get('doc_id')}:{a.get('code') or ''}")
    db.commit()


def _handled_by_ai(db: Session, business_id: uuid.UUID) -> dict[str, str]:
    """Timesheets an earlier run already turned into an invoice: doc id -> invoice number.
    Kept even if that invoice was later cancelled or deleted (= rejected)."""
    from app.models.ai_run import AiRun

    out: dict[str, str] = {}
    for (created,) in db.query(AiRun.created).filter(AiRun.business_id == business_id, AiRun.created.isnot(None)):
        for c in created or []:
            for d in c.get("doc_ids") or []:
                out.setdefault(d, c.get("number") or "an invoice")
    return out


def _month_of(start: date, end: date) -> tuple[int, int]:
    from app.core.invoice_fill import _main_month

    return _main_month(start, end)


def bill(db: Session, business, today: date, run_id=None) -> tuple[list, list, list]:
    """One pass. Returns (created, attention, skipped)."""
    from app.api import billing_runs
    from app.core.invoice_fill import names_match
    from app.models.customer import Customer
    from app.models.customer_document import CustomerDocument
    from app.models.invoice import Invoice, InvoiceStatus

    names = {str(c.id): c.company or c.name for c in db.query(Customer).filter(Customer.business_id == business.id)}
    since = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_UPLOAD_DAYS)
    sheets = (
        db.query(CustomerDocument)
        .filter(CustomerDocument.business_id == business.id, CustomerDocument.doc_type == "timesheet",
                CustomerDocument.status == "extracted", CustomerDocument.uploaded_at >= since)
        .order_by(CustomerDocument.uploaded_at)
        .all()
    )
    handled = _handled_by_ai(db, business.id)
    created: list[dict] = []
    attention: list[dict] = []
    skipped: list[dict] = []

    def note(target: list, d, code: str | None, reason: str) -> None:
        item = {"doc_id": str(d.id), "filename": d.original_filename,
                "customer": names.get(str(d.customer_id)) if d.customer_id else None, "reason": reason}
        if code:
            item["code"] = code
        target.append(item)

    # customer id -> billing month -> timesheets ready to bill
    ready: dict[str, dict[tuple[int, int], list]] = {}
    for d in sheets:
        if str(d.id) in handled:
            note(skipped, d, None, f"The AI already made {handled[str(d.id)]} for this timesheet. "
                                   "To bill it again, use Bill from Timesheets.")
            continue
        rows = [r for r in (d.extracted_data or {}).get("timesheets") or [] if isinstance(r, dict)]
        people = [str(r["name"]) for r in rows if r.get("name")]
        if d.customer_id is None:
            note(attention, d, "no_customer", "Couldn't tell which customer this timesheet is for. Pick one on Bill from Timesheets.")
            continue
        if not rows or not people:
            note(attention, d, "not_created", "No people or hours were found in this timesheet. Check its Billing details.")
            continue
        unapproved = [str(r.get("name") or "Someone") for r in rows if r.get("approved") is False]
        if unapproved:
            note(attention, d, "not_approved",
                 f"{', '.join(unapproved)}: the timesheet isn't approved. Only approved hours are billed.")
            continue
        periods = [(_iso(r.get("period_start")), _iso(r.get("period_end"))) for r in rows]
        if any(s is None or e is None or s > e for s, e in periods):
            note(attention, d, "no_period",
                 "The timesheet's dates (from / to) couldn't be read. Fix them in Billing details.")
            continue
        months = {_month_of(s, e) for s, e in periods}
        if len(months) > 1:
            note(attention, d, "not_created", "This file has timesheets for more than one month. Bill it on Bill from Timesheets.")
            continue
        end = max(e for _, e in periods)
        if end < today - timedelta(days=MAX_AGE_DAYS):
            note(attention, d, "too_old",
                 f"The period ended on {end:%d %b %Y}, more than {MAX_AGE_DAYS} days ago. Bill it yourself if it's still due.")
            continue
        # An invoice without a billing period on record (made by hand) for the
        # same person issued around the end of this period? The overlap check can't see those.
        lo, hi = end - timedelta(days=7), end + timedelta(days=MANUAL_WINDOW_DAYS)
        hand = [
            inv for inv in db.query(Invoice)
            .filter(Invoice.business_id == business.id, Invoice.customer_id == d.customer_id,
                    Invoice.status != InvoiceStatus.CANCELLED, Invoice.issue_date >= lo, Invoice.issue_date <= hi)
            .all()
            if not (inv.fill_source or {}).get("period_end")  # JSON null or no period: not tracked
        ]
        match = next((inv for inv in hand if any(names_match(str(li.name or ""), p) or p.lower() in (li.description or "").lower()
                                                 for li in inv.line_items for p in people)), None)
        if match is not None:
            note(attention, d, "maybe_billed",
                 f"{match.invoice_number} (made by hand) may already bill {', '.join(people)} for this period. Check it.")
            continue
        ready.setdefault(str(d.customer_id), {}).setdefault(months.pop(), []).append(d)

    # One pass per customer per month: each month is billed on its own.
    for _cid, by_month in ready.items():
        for _month, group_docs in sorted(by_month.items()):
            remaining = list(group_docs)
            while remaining:  # weekly-billed clients: one week per pass, newest first
                db.refresh(business)
                if not business.ai_billing_enabled:
                    return created, attention, skipped  # switched off meanwhile
                covered = _bill_group(db, business, today, remaining, billing_runs, note, created, attention, skipped, run_id)
                left = [d for d in remaining if str(d.id) not in covered]
                if len(left) == len(remaining):
                    for d in left:
                        note(attention, d, "not_created", "Couldn't make an invoice from this timesheet. Try Bill from Timesheets.")
                    break
                remaining = left
    return created, attention, skipped


def _missing_reason(db, group: dict, inv: dict) -> str:
    """Why an invoice can't be made, in plain words: no contract at all, no
    rate for some people, or no hours."""
    from app.models.customer_document import CustomerDocument

    from app.core.billed_periods import person_of as person

    has_contract = (
        db.query(CustomerDocument.id)
        .filter(CustomerDocument.customer_id == uuid.UUID(group["customer_id"]), CustomerDocument.doc_type != "timesheet",
                CustomerDocument.status == "extracted")
        .first()
    )
    if has_contract is None:
        return (f"{group['customer_name']} has no MSA / SOW / PO on Documents yet, so there's no rate. "
                "Upload it there, then press Run now.")
    no_rate = list(dict.fromkeys(person(ln["name"]) for ln in inv["lines"] if not ln.get("unit_price")))
    no_hours = list(dict.fromkeys(person(ln["name"]) for ln in inv["lines"] if ln.get("unit_price") and not ln.get("quantity")))
    parts = []
    if no_rate:
        parts.append(f"No rate found for {', '.join(no_rate)} in {group['customer_name']}'s documents. "
                     "Add it in the PO / SOW's Billing details, or upload their PO / SOW.")
    if no_hours:
        parts.append(f"No hours found for {', '.join(no_hours)}. Check the timesheet's Billing details.")
    return " ".join(parts) or "Nothing to bill on this timesheet."


def _bill_group(db, business, today, group_docs, billing_runs, note, created, attention, skipped, run_id=None) -> set[str]:
    """Bill one customer's timesheets for one month. Returns the ids of the
    timesheets dealt with (billed, skipped or listed for the user)."""
    covered: set[str] = set()

    def in_period(d, inv) -> bool:
        ps, pe = _iso(inv.get("period_start")), _iso(inv.get("period_end"))
        if not ps or not pe:
            return True
        rows = [r for r in (d.extracted_data or {}).get("timesheets") or [] if isinstance(r, dict)]
        return any((s := _iso(r.get("period_start"))) and (e := _iso(r.get("period_end"))) and s <= pe and ps <= e for r in rows)

    by_id = {str(d.id): d for d in group_docs}
    ids = [d.id for d in group_docs]
    plan = billing_runs._build(db, business, ids, today)
    selections, titles = [], {}
    sent_before: dict[str, str] = {}  # title -> number of this month's combined invoice already sent
    ignore: dict = {}  # (customer_id, label) -> id of that sent invoice (not an "already invoiced")
    for g in plan["groups"]:
        group_sheets = [by_id[str(x)] for x in g["document_ids"] if str(x) in by_id]
        for inv in g["invoices"]:
            sheets = [d for d in group_sheets if in_period(d, inv)]
            covered.update(str(d.id) for d in sheets)
            title = f'{g["customer_name"]} · {inv["label"]}'
            if inv.get("combined") and sheets:
                # One invoice for all of this customer's consultants: join the one
                # for this month that is still waiting for approval, if there is one.
                outcome = _join_combined(db, business, g, inv, sheets, billing_runs, note, created, attention, run_id)
                if outcome == "done":
                    continue
                if outcome:
                    # That month's invoice was already sent, without these people:
                    # a separate invoice is made, with a note.
                    sent = outcome[1]
                    sent_before[title] = sent.invoice_number
                    ignore[(g["customer_id"], inv["label"])] = str(sent.id)
                    ex = inv["existing_invoice"]
                    if ex and ex["id"] == str(sent.id):
                        other = billing_runs._existing_invoice(db, business.id, g["customer_id"], inv, exclude_id=sent.id)
                        inv = {**inv, "existing_invoice": {"id": str(other.id), "number": other.invoice_number}
                               if other else None}
            if inv["existing_invoice"]:
                for d in sheets:
                    note(skipped, d, None, f'Already invoiced ({inv["existing_invoice"]["number"]})')
                continue
            missing = [ln["name"] for ln in inv["lines"] if not ln.get("unit_price") or not ln.get("quantity")]
            if not inv["lines"] or missing:
                reason = _missing_reason(db, g, inv)
                for d in sheets:
                    note(attention, d, "no_rate", reason)
                continue
            # Only the people on these timesheets may be billed (never a PO's other consultants).
            on_sheets = {str(r.get("name")) for d in sheets for r in (d.extracted_data or {}).get("timesheets") or []
                         if isinstance(r, dict) and r.get("name")}
            from app.core.invoice_fill import _ot_base, names_match

            on_sheets = {_ot_base(p) or p for p in on_sheets}
            extra = [ln["name"] for ln in inv["lines"]
                     if not any(names_match(_ot_base(ln["name"]) or ln["name"], p) for p in on_sheets)]
            if extra:
                for d in sheets:
                    note(attention, d, "not_created", f"{title}: would bill {', '.join(extra)} without a timesheet. Check it.")
                continue
            selections.append({"customer_id": g["customer_id"], "label": inv["label"]})
            titles[title] = sheets
    if not selections:
        return covered
    from app.models.ai_run import AiRun

    def on_created(inv, title: str) -> None:
        # Saved in the invoice's own commit: the invoice is born marked "awaiting
        # approval", and its timesheets are remembered even if this run fails later
        # (so rejecting it never makes the AI bill them again).
        item = {"invoice_id": str(inv.id), "number": inv.invoice_number, "title": title, "total": str(inv.total),
                "currency": inv.currency, "review_count": len(inv.review_fields or []),
                "doc_ids": [str(d.id) for d in titles.get(title, [])]}
        if title in sent_before:
            # The contract wants one invoice a month, but that one has gone out already.
            msg = f"{sent_before[title]} for this month was already sent, so this is a separate invoice. Check it with the client."
            fs = dict(inv.fill_source or {})
            fs["ai"] = {**(fs.get("ai") or {}), "note": msg}
            inv.fill_source = fs
            item["note"] = msg
        created.append(item)
        run = db.get(AiRun, run_id) if run_id else None
        if run is not None:
            run.created = [dict(c) for c in created]

    result = billing_runs.create_locked(
        billing_runs.CreateIn(document_ids=ids, issue_date=today, selections=selections), db, business,
        ai={"awaiting_approval": True, "created_at": datetime.now(timezone.utc).isoformat()}, on_created=on_created,
        ignore_existing=ignore or None,
    )
    for f in result["failed"]:
        for d in titles.get(f["title"], []):
            code = None if f["reason"].startswith("Already invoiced") else "not_created"
            note(skipped if code is None else attention, d, code, f'{f["title"]}: {f["reason"]}')
    return covered


# ---------------------------------------------------------------- combined invoices


def _month_key(start, end):
    a, b = _iso(start), _iso(end)
    return _month_of(a, b) if a and b and a <= b else None


def _same_month(fs: dict, inv: dict) -> bool:
    """The draft and the new proposal bill the same calendar month."""
    m = _month_key(fs.get("period_start"), fs.get("period_end"))
    return m is not None and m == _month_key(inv.get("period_start"), inv.get("period_end"))


def _is_combined(fs: dict) -> bool:
    return bool(fs.get("combined"))


def _edited_by_user(invoice) -> bool:
    """The draft differs from what AI billing filled in: lines (name, text,
    hours, rate), taxes, discount, PO number, summary or currency."""
    from decimal import Decimal, InvalidOperation

    def num(v, places: str) -> Decimal:
        try:
            return Decimal(str(v if v not in (None, "") else "0")).quantize(Decimal(places))
        except InvalidOperation:
            return Decimal("-1")

    values = (invoice.fill_source or {}).get("values") or {}
    filled = values.get("lines") or []
    want = sorted((str(ln.get("name") or ""), str(ln.get("description") or ""), num(ln.get("quantity"), "0.0001"),
                   num(ln.get("unit_price"), "0.01")) for ln in filled)
    have = sorted((str(li.name or ""), str(li.description or ""), num(li.quantity, "0.0001"), num(li.unit_price, "0.01"))
                  for li in invoice.line_items)
    if want != have:
        return True
    if any(li.taxes for li in invoice.line_items) or num(invoice.discount_value, "0.0001") != 0:
        return True
    if (invoice.po_number or "") != (values.get("reference") or ""):
        return True
    if (invoice.summary or "") != (values.get("summary") or ""):
        return True
    return bool(values.get("currency")) and invoice.currency != values.get("currency")


def _people_of(sheets) -> set[str]:
    from app.core.invoice_fill import _ot_base

    out = set()
    for d in sheets:
        for r in (d.extracted_data or {}).get("timesheets") or []:
            if isinstance(r, dict) and r.get("name"):
                n = str(r["name"])
                out.add(_ot_base(n) or n)
    return out


def _line_people(lines) -> set[str]:
    from app.core.invoice_fill import _ot_base

    return {(_ot_base(str(n)) or str(n)) for n in lines if n}


def _join_combined(db, business, g, inv, sheets, billing_runs, note, created, attention, run_id):
    """A customer whose documents say "one invoice for all consultants".
      - this month's AI invoice is still waiting for approval -> the new
        timesheets are added to it (a corrected one replaces that person's
        lines) and "done" is returned;
      - this month's invoice was already sent and the new people aren't on it ->
        ("sent", invoice) is returned: a separate invoice is made, with a note;
      - otherwise None: billed exactly as before (incl. "Already invoiced")."""
    from app.core.billed_periods import business_billing_lock, overlapping_invoice
    from app.core.invoice_fill import names_match
    from app.models.ai_run import AiRun
    from app.models.customer_document import CustomerDocument
    from app.models.invoice import Invoice, InvoiceStatus

    customer_id = uuid.UUID(g["customer_id"])
    new_people = _people_of(sheets)
    names = ", ".join(sorted(new_people)) or "the new timesheet"
    lines_of = [ln["name"] for ln in inv["lines"]]

    def candidates():
        return [
            i for i in db.query(Invoice).filter(Invoice.business_id == business.id, Invoice.customer_id == customer_id,
                                                Invoice.status != InvoiceStatus.CANCELLED, Invoice.fill_source.isnot(None))
            if (i.fill_source or {}).get("ai") and _is_combined(i.fill_source or {}) and _same_month(i.fill_source or {}, inv)
        ]

    def waiting_of(rows):
        return [i for i in rows if i.status == InvoiceStatus.DRAFT and (i.fill_source.get("ai") or {}).get("awaiting_approval")]

    def needs_input(text: str) -> str:
        for d in sheets:
            note(attention, d, "not_created", text)
        return "done"

    rows = candidates()
    if not waiting_of(rows):
        sent = next((i for i in rows if i.status != InvoiceStatus.DRAFT), None)
        if sent is None:
            return None
        on_sent = _line_people(li.name for li in sent.line_items)
        if any(names_match(p, q) for p in new_people for q in on_sent):
            return None  # someone already billed there: "Already invoiced" as usual
        if overlapping_invoice(db, business.id, customer_id, inv["label"], inv.get("period_start"), inv.get("period_end"),
                               lines_of, exclude_id=sent.id):
            return None  # billed elsewhere too (e.g. by hand): "Already invoiced" as usual
        return ("sent", sent)

    with business_billing_lock(business.id):
        rows = candidates()
        targets = waiting_of(rows)
        if not targets:
            return None
        # Locked: an approval can't slip in between the checks and the change.
        target = (db.query(Invoice).filter(Invoice.id == targets[0].id).with_for_update().populate_existing().one())
        if target.status != InvoiceStatus.DRAFT or not ((target.fill_source or {}).get("ai") or {}).get("awaiting_approval"):
            return None
        # Hours already billed on another invoice (e.g. by hand): as before, "Already invoiced".
        if overlapping_invoice(db, business.id, customer_id, inv["label"], inv.get("period_start"), inv.get("period_end"),
                               lines_of, exclude_id=target.id):
            return None
        if _edited_by_user(target):
            return needs_input(f"{target.invoice_number} (waiting for approval) was changed by you, so {names} wasn't "
                               f"added to it. Add it by hand, or reject {target.invoice_number} so it is made again "
                               "with everyone.")
        # Every timesheet the invoice was made from, plus the new ones.
        old_ids = [str(x) for x in (target.fill_source or {}).get("document_ids") or []]
        docs = (db.query(CustomerDocument).filter(CustomerDocument.id.in_([uuid.UUID(x) for x in old_ids])).all()
                if old_ids else [])
        if len(docs) != len(old_ids):
            return needs_input(f"A document {target.invoice_number} was made from has been deleted, so {names} wasn't "
                               f"added to it. Add it by hand, or reject {target.invoice_number} so it is made again.")
        old_sheets = [d for d in docs if d.doc_type == "timesheet"]
        union = [d.id for d in old_sheets] + [d.id for d in sheets if d.id not in {o.id for o in old_sheets}]
        plan = billing_runs._build(db, business, union, target.issue_date)
        g2 = next((x for x in plan["groups"] if x["customer_id"] == str(customer_id)), None)
        inv2 = next((x for x in (g2 or {}).get("invoices") or []
                     if x.get("combined") and _same_month(target.fill_source or {}, x)), None)
        before_lines = _line_people(li.name for li in target.line_items)
        problem = None
        if inv2 is None or not inv2["lines"]:
            problem = "couldn't be worked out"
        elif any(not ln.get("unit_price") or not ln.get("quantity") for ln in inv2["lines"]):
            problem = "has no rate or hours for someone"
        else:
            from app.core.invoice_fill import _ot_base

            after = _line_people(ln["name"] for ln in inv2["lines"])
            on_sheets = _people_of(old_sheets + list(sheets))
            if any(not any(names_match(_ot_base(ln["name"]) or ln["name"], p) for p in on_sheets) for ln in inv2["lines"]):
                problem = "would bill someone without a timesheet"
            elif any(not any(names_match(b, a) for a in after) for b in before_lines):
                problem = "would drop someone already on it"  # never lose hours already on the draft
            elif overlapping_invoice(db, business.id, customer_id, inv2["label"], inv2.get("period_start"),
                                     inv2.get("period_end"), [ln["name"] for ln in inv2["lines"]], exclude_id=target.id):
                problem = "would bill hours already on another invoice"
        if problem:
            return needs_input(f"{target.invoice_number} with {names} added {problem}. "
                               f"Check it, or bill {names} on Bill from Timesheets.")

        old_people = _people_of(old_sheets)
        added = sorted(p for p in new_people if not any(names_match(p, b) for b in old_people))
        replaced = sorted(p for p in new_people if any(names_match(p, b) for b in old_people))
        ai = dict((target.fill_source or {}).get("ai") or {})
        try:
            saved = billing_runs.refill_invoice(db, business, target, g2, inv2)
        except Exception as exc:  # noqa: BLE001 — one invoice never stops the run
            log.warning("couldn't add timesheets to %s: %s", target.invoice_number, exc)
            db.rollback()
            return needs_input(f"Couldn't add {names} to {target.invoice_number}. Add it by hand, or reject "
                               f"{target.invoice_number} so it is made again.")
        history = list(ai.get("history") or [])
        history.append({"at": datetime.now(timezone.utc).isoformat(), "added": added, "replaced": replaced,
                        "doc_ids": [str(d.id) for d in sheets]})
        fs = dict(saved.fill_source or {})
        fs["ai"] = {**ai, "history": history}
        saved.fill_source = fs
        item = {"invoice_id": str(saved.id), "number": saved.invoice_number,
                "title": f'{g["customer_name"]} · {inv2["label"]}', "total": str(saved.total),
                "currency": saved.currency, "review_count": len(saved.review_fields or []),
                "doc_ids": [str(d.id) for d in sheets], "updated": True, "added": added, "replaced": replaced}
        created.append(item)
        run = db.get(AiRun, run_id) if run_id else None
        if run is not None:
            run.created = [dict(c) for c in created]
        db.commit()
    return "done"
