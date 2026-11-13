"""All Activity: a record of everything done in a business.

Nothing calls this from the endpoints. Every committed change to the tracked
tables is noticed here (SQLAlchemy session events) and written to
activity_log after the commit, so:
  * a change that fails or is rolled back leaves no entry;
  * if writing the log ever fails, the user's own action is already saved
    (the log is written in its own small transaction, errors only logged);
  * all the changes of one save (an invoice and its lines, flushed in steps)
    become one entry.

Who did it comes from session.info["actor"]: set to the signed-in person by
get_current_user, and to "ai" / "mail" / "system" by the background jobs
(see `background_session`). Secrets (passwords, keys) are never written:
only that they changed.
"""

from __future__ import annotations

import enum
import logging
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import event, inspect, insert
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

PENDING = "activity_pending"

AREAS = ("invoices", "payments", "customers", "documents", "estimates", "products", "purchases", "ai", "settings", "account")
ACTORS = ("you", "ai", "mail", "system")


def set_actor(db: Session, kind: str, user_id=None) -> None:
    db.info["actor"] = {"kind": kind, "user_id": str(user_id) if user_id else None}


def background_session(kind: str) -> Session:
    """A session for a background job, with who's doing it ("ai", "mail", "system")."""
    from app.db.session import SessionLocal

    db = SessionLocal()
    set_actor(db, kind)
    return db


def record(db: Session, business_id, area: str, entity: str, title: str, *, label: str | None = None,
           link: str | None = None, entity_id=None, changes: list | None = None) -> None:
    """Add an entry by hand (something with no table change, e.g. signing in).
    Written with the next commit, like the automatic ones."""
    _queue(db, {"business_id": business_id, "area": area, "entity": entity, "entity_id": entity_id,
                "title": title, "label": label, "link": link, "changes": changes or None})


# ---------------------------------------------------------------- values


def fmt(v) -> str:
    if v is None or v == "":
        return "—"
    if isinstance(v, bool):
        return "On" if v else "Off"
    if isinstance(v, enum.Enum):
        return str(v.value).replace("_", " ")
    if isinstance(v, Decimal):
        q = v.quantize(Decimal("0.01")) if v == v.quantize(Decimal("0.01")) else v.normalize()
        return f"{q:,}"
    if isinstance(v, datetime):
        return v.strftime("%-d %b %Y, %-I:%M %p")
    if isinstance(v, date):
        return v.strftime("%-d %b %Y")
    if isinstance(v, (list, tuple)):
        return ", ".join(fmt(x) for x in v) or "—"
    if isinstance(v, dict):
        return "(updated)"
    s = " ".join(str(v).split())
    return s if len(s) <= 120 else s[:117] + "…"


def _qty(v) -> str:
    try:
        d = Decimal(str(v))
    except Exception:  # noqa: BLE001
        return fmt(v)
    return f"{d.normalize():f}" if d == d.to_integral() else f"{d.normalize():f}"


def _money(cur: str | None, amount) -> str:
    try:
        return f"{cur or ''} {Decimal(str(amount)):,.2f}".strip()
    except Exception:  # noqa: BLE001
        return fmt(amount)


def _status(v) -> str:
    v = v.value if isinstance(v, enum.Enum) else v
    return str(v or "").replace("_", " ")


def _diff(obj, ignore: set[str], labels: dict[str, str], secret: set[str] = frozenset()) -> list[list[str]]:
    """[[field label, old, new], ...] for the columns that really changed."""
    out = []
    state = inspect(obj)
    for attr in state.mapper.column_attrs:
        key = attr.key
        if key in ignore or key == "id":
            continue
        h = state.attrs[key].history
        if not h.has_changes():
            continue
        old = h.deleted[0] if h.deleted else None
        new = h.added[0] if h.added else None
        if old == new or (old in (None, "") and new in (None, "")):
            continue
        if isinstance(old, (dict, list)) or isinstance(new, (dict, list)):
            if old == new:
                continue
        label = labels.get(key, key.replace("_", " ").capitalize())
        if key in secret:
            out.append([label, "", "changed"])
        else:
            out.append([label, fmt(old), fmt(new)])
    return out


def _changed(obj, key: str):
    h = inspect(obj).attrs[key].history
    if not h.has_changes():
        return None
    old = h.deleted[0] if h.deleted else None
    new = h.added[0] if h.added else None
    return None if old == new else (old, new)


def _get(db: Session, model, id_):
    if id_ is None:
        return None
    with db.no_autoflush:
        return db.get(model, id_, execution_options={"include_archived": True})


# ---------------------------------------------------------------- per table

DOC_TYPE = {"msa": "MSA", "sow": "SOW", "po": "PO", "rate_card": "rate card", "timesheet": "timesheet", "other": "document"}
DOC_FIELD = {
    "rate": "rate", "overtime_rate": "overtime rate", "rate_unit": "rate unit", "po_number": "PO number",
    "end_client": "end client", "start_date": "start date", "end_date": "end date", "role": "role", "name": "name",
    "regular_hours": "hours", "overtime_hours": "overtime hours", "days_worked": "days worked", "leave_days": "leave days",
    "period_start": "period start", "period_end": "period end", "kind": "person or service",
}
TOP_FIELD = {
    "po_number": "PO number", "currency": "Currency", "payment_terms_days": "Payment terms (days)",
    "bill_to.name": "Bill to", "bill_to.email": "Bill-to email", "bill_to.address": "Bill-to address",
    "invoicing.send_to_email": "Send invoices to", "end_client": "End client", "effective_date": "Start date",
    "expiry_date": "End date",
}


def _doc_field(values: dict, path: str) -> str:
    parts = path.split(".")
    if len(parts) == 3 and parts[0] in ("resources", "timesheets") and parts[1].isdigit():
        rows = values.get(parts[0]) or []
        i = int(parts[1])
        who = rows[i].get("name") if i < len(rows) and isinstance(rows[i], dict) else None
        f = DOC_FIELD.get(parts[2], parts[2].replace("_", " "))
        return f"{who}'s {f}" if who else f.capitalize()
    return TOP_FIELD.get(path, path.replace("_", " ").replace(".", " → ").capitalize())


class _Ctx:
    """What one flush is about to describe."""

    def __init__(self, db: Session, actor: str):
        self.db = db
        self.actor = actor
        self.emailed: set = set()  # invoices with an email in this flush (no separate "marked sent")


def _invoice_ref(db, inv) -> tuple[str, str]:
    return (inv.invoice_number or "an invoice"), f"/sales/invoices/{inv.id}"


def _customer_name(db, cid) -> str:
    from app.models.customer import Customer

    c = _get(db, Customer, cid)
    return (c.company or c.name) if c else "a customer"


INVOICE_IGNORE = {"updated_at", "created_at", "subtotal", "tax_total", "discount_amount", "amount_paid", "review_fields",
                  "fill_source", "column_settings", "restored_at", "voided_at", "voided_by", "void_note", "void_reason",
                  "status", "deleted_at", "reminders_paused", "business_id"}
INVOICE_LABELS = {"invoice_number": "Invoice number", "po_number": "P.O./S.O. number", "customer_id": "Customer",
                  "issue_date": "Invoice date", "due_date": "Payment due", "payment_terms": "Payment terms",
                  "exchange_rate": "Exchange rate", "discount_type": "Discount type", "discount_value": "Discount"}


def _invoice(c: _Ctx, obj, op: str) -> list[dict]:
    label, link = _invoice_ref(c.db, obj)
    base = {"area": "invoices", "entity": "invoice", "entity_id": obj.id, "label": label, "link": link}
    if op == "new":
        return [{**base, "title": f"created invoice {label} for {_customer_name(c.db, obj.customer_id)} · "
                                  f"{_money(obj.currency, obj.total or 0)}"}]
    if op == "deleted":
        return [{**base, "title": f"deleted invoice {label}", "link": None}]
    out = []
    ai = (obj.fill_source or {}).get("ai") or {}
    st = _changed(obj, "status")
    if st:
        new = _status(st[1])
        if new == "void":
            why = obj.void_reason and f" ({obj.void_reason.replace('_', ' ')})" or ""
            out.append({**base, "title": f"voided invoice {label}{why}"})
        elif new == "sent" and _status(st[0]) == "draft" and obj.id not in c.emailed:
            fs = _changed(obj, "fill_source")
            was_waiting = fs and (((fs[0] or {}).get("ai") or {}).get("awaiting_approval"))
            out.append({**base, "title": f"approved AI invoice {label}" if was_waiting else f"marked invoice {label} as sent"})
        elif new == "draft" and _status(st[0]) != "draft":
            out.append({**base, "title": f"moved invoice {label} back to draft"})
    dl = _changed(obj, "deleted_at")
    if dl:
        if dl[1] is not None:
            out.append({**base, "title": (f"rejected AI invoice {label}" if ai.get("rejected") or ai.get("awaiting_approval")
                                          else f"archived invoice {label}")})
        else:
            out.append({**base, "title": f"restored invoice {label} from the archive"})
    rp = _changed(obj, "reminders_paused")
    if rp:
        out.append({**base, "title": f"{'paused' if rp[1] else 'turned back on'} payment reminders for {label}"})
    diff = _diff(obj, INVOICE_IGNORE, INVOICE_LABELS)
    for row in diff:
        if row[0] == "Customer":
            row[1:] = [_customer_name(c.db, inspect(obj).attrs["customer_id"].history.deleted[0])
                       if inspect(obj).attrs["customer_id"].history.deleted else "—", _customer_name(c.db, obj.customer_id)]
    if diff:
        out.append({**base, "title": f"edited invoice {label}", "changes": diff, "_merge": True})
    return out


def _estimate(c: _Ctx, obj, op: str) -> list[dict]:
    label = obj.estimate_number or "an estimate"
    base = {"area": "estimates", "entity": "estimate", "entity_id": obj.id, "label": label, "link": f"/sales/estimates/{obj.id}"}
    if op == "new":
        return [{**base, "title": f"created estimate {label} for {_customer_name(c.db, obj.customer_id)} · "
                                  f"{_money(obj.currency, obj.total or 0)}"}]
    if op == "deleted":
        return [{**base, "title": f"deleted estimate {label}", "link": None}]
    out = []
    st = _changed(obj, "status")
    if st:
        out.append({**base, "title": f"marked estimate {label} as {_status(st[1])}"})
    cv = _changed(obj, "converted_invoice_id")
    if cv and cv[1]:
        out.append({**base, "title": f"converted estimate {label} to an invoice"})
    diff = _diff(obj, INVOICE_IGNORE | {"converted_invoice_id"}, {**INVOICE_LABELS, "estimate_number": "Estimate number",
                                                                    "expiry_date": "Valid until"})
    if diff:
        out.append({**base, "title": f"edited estimate {label}", "changes": diff, "_merge": True})
    return out


def _payment(c: _Ctx, obj, op: str) -> list[dict]:
    from app.models.invoice import Invoice

    inv = _get(c.db, Invoice, obj.invoice_id)
    label, link = _invoice_ref(c.db, inv) if inv else ("an invoice", None)
    amount = _money(inv.currency if inv else None, obj.amount)
    base = {"area": "payments", "entity": "payment", "entity_id": obj.id, "label": label, "link": link}
    method = _status(obj.method)
    if op == "new":
        return [{**base, "title": f"recorded a payment of {amount} on {label}" + (f" ({method})" if method else "")}]
    if op == "deleted":
        return [{**base, "title": f"deleted the payment of {amount} on {label}"}]
    diff = _diff(obj, {"created_at", "business_id", "invoice_id"}, {"payment_date": "Date", "method": "Method"})
    return [{**base, "title": f"edited the payment on {label}", "changes": diff, "_merge": True}] if diff else []


def _customer(c: _Ctx, obj, op: str) -> list[dict]:
    label = obj.company or obj.name or "a customer"
    base = {"area": "customers", "entity": "customer", "entity_id": obj.id, "label": label, "link": f"/sales/customers/{obj.id}"}
    if op == "new":
        return [{**base, "title": f"added customer {label}"}]
    if op == "deleted":
        return [{**base, "title": f"deleted customer {label}", "link": None}]
    out = []
    ar = _changed(obj, "archived_at")
    if ar:
        out.append({**base, "title": f"{'archived' if ar[1] else 'restored'} customer {label}"})
    diff = _diff(obj, {"created_at", "archived_at", "invoice_columns", "business_id"},
                 {"company": "Company", "name": "Contact name", "billing_address": "Address", "aliases": "Other names"})
    if diff:
        out.append({**base, "title": f"edited customer {label}", "changes": diff, "_merge": True})
    return out


def _document(c: _Ctx, obj, op: str) -> list[dict]:
    name = obj.original_filename or "a document"
    kind = DOC_TYPE.get(obj.doc_type or "", "document")
    link = f"/sales/customers/{obj.customer_id}?tab=documents" if obj.customer_id else "/sales/documents"
    base = {"area": "documents", "entity": "document", "entity_id": obj.id, "label": name, "link": link}
    if op == "new":
        src = obj.source_detail or {}
        if obj.upload_source == "email" or src.get("via") == "email":
            who = src.get("from")
            return [{**base, "title": f"brought in {name}" + (f" from {who}" if who else "") + " by email"}]
        return [{**base, "title": f"uploaded {name}"}]
    if op == "deleted":
        return [{**base, "title": f"deleted {kind} {name}", "link": None}]
    out = []
    st = _changed(obj, "status")
    if st and st[1] == "extracted" and st[0] != "extracted":
        out.append({**base, "title": f"read {kind} {name}"})
    elif st and st[1] == "failed":
        out.append({**base, "title": f"couldn't read {name}" + (f": {fmt(obj.error)}" if obj.error else "")})
    cu = _changed(obj, "customer_id")
    if cu:
        if cu[1]:
            out.append({**base, "title": f"filed {name} under {_customer_name(c.db, cu[1])}"})
        else:
            out.append({**base, "title": f"took {name} off {_customer_name(c.db, cu[0])}"})
    ty = _changed(obj, "doc_type")
    if ty and ty[0] and ty[1] and not (st and st[1] == "extracted"):  # read as a SOW: said by "read SOW …"
        out.append({**base, "title": f"changed the type of {name} to {DOC_TYPE.get(ty[1], ty[1])}"})
    ed = _changed(obj, "user_edits")
    if ed:
        out.extend(_document_edits(base, name, obj.extracted_data or {}, ed[0] or {}, ed[1] or {}))
    return out


def _document_edits(base: dict, name: str, values: dict, old: dict, new: dict) -> list[dict]:
    """Billing Details / Invoice Details edits and "Looks Right" clicks."""
    changed, checked = [], []
    for path in sorted(set(old) | set(new)):
        if path.startswith("__"):
            continue
        o, n = old.get(path), new.get(path)
        if o == n:
            continue
        label = _doc_field(values, path)
        if n is None:  # undone: back to what was read
            ai = (o or {}).get("ai_value")
            changed.append([label, fmt((o or {}).get("value")), f"{fmt(ai)} (as read)"])
        elif n.get("confirmed"):
            checked.append([label, "", f"{fmt(n.get('value'))} ✓"])
        else:
            before = (o or {}).get("value") if o else n.get("ai_value")
            changed.append([label, fmt(before), fmt(n.get("value"))])
    out = []
    if changed:
        what = changed[0][0] if len(changed) == 1 else f"{len(changed)} fields"
        out.append({**base, "title": f"changed {what} on {name}", "changes": changed})
    if checked:
        what = checked[0][0] if len(checked) == 1 else f"{len(checked)} fields"
        out.append({**base, "title": f"checked {what} on {name} (Looks Right)", "changes": checked})
    return out


def _simple(area: str, entity: str, noun: str, labelof, linkof, ignore: set[str], labels: dict | None = None,
            secret: set[str] = frozenset()):
    def handler(c: _Ctx, obj, op: str) -> list[dict]:
        label = labelof(obj) or noun
        base = {"area": area, "entity": entity, "entity_id": obj.id, "label": label, "link": linkof(obj)}
        if op == "new":
            return [{**base, "title": f"added {noun} {label}"}]
        if op == "deleted":
            return [{**base, "title": f"deleted {noun} {label}", "link": None}]
        diff = _diff(obj, ignore | {"created_at", "updated_at", "business_id"}, labels or {}, secret)
        return [{**base, "title": f"edited {noun} {label}", "changes": diff, "_merge": True}] if diff else []
    return handler


def _business(c: _Ctx, obj, op: str) -> list[dict]:
    base = {"area": "settings", "entity": "business", "entity_id": obj.id, "label": obj.name,
            "link": "/sales/invoices/new?business=1", "business_id": obj.id}
    if op == "new":
        return [{**base, "title": f"created the business {obj.name}"}]
    if op == "deleted":
        return []
    out = []
    if _changed(obj, "logo_url"):
        out.append({**base, "title": "changed the business logo"})
    labels = {"name": "Business name", "other_names": "Your company's other names", "ai_billing_enabled": "AI billing",
              "invoice_email_from": "Send invoices from", "reminders_enabled": "Payment reminders",
              "reminders_from": "Send reminders from", "reminders_cc": "Reminders CC", "currency": "Home currency"}
    diff = _diff(obj, {"created_at", "logo_url", "notifications_checked_on", "reminders_started_on", "reminders_last_run"}, labels)
    if len(diff) == 1 and diff[0][2] in ("On", "Off"):
        out.append({**base, "title": f"turned {diff[0][2].lower()} {diff[0][0]}"})
    elif diff:
        out.append({**base, "title": "changed the business settings" if len(diff) > 1 else f"changed {diff[0][0]}",
                    "changes": diff, "_merge": True})
    return out


def _mailbox(c: _Ctx, obj, op: str) -> list[dict]:
    addr = obj.address
    base = {"area": "settings", "entity": "mailbox", "entity_id": obj.id, "label": addr,
            "link": "/sales/bill-from-timesheets?mail=settings"}
    if op == "new":
        return [{**base, "title": f"connected the mailbox {addr}"}]
    if op == "deleted":
        return [{**base, "title": f"disconnected the mailbox {addr}", "link": None}]
    out = []
    if _changed(obj, "password_enc"):
        out.append({**base, "title": f"changed the app password of {addr}"})
    en = _changed(obj, "enabled")
    if en:
        out.append({**base, "title": f"turned {'on' if en[1] else 'off'} the mailbox {addr}"})
    diff = _diff(obj, {"password_enc", "enabled", "uid_validity", "last_uid", "last_checked_at", "last_error", "mailbox",
                       "connected_at", "created_at", "business_id"}, {"host": "Server", "folder": "Folder"})
    if diff:
        out.append({**base, "title": f"edited the mailbox {addr}", "changes": diff, "_merge": True})
    return out


def _intake(c: _Ctx, obj, op: str) -> list[dict]:
    base = {"area": "settings", "entity": "email_intake", "entity_id": obj.id, "label": None,
            "link": "/sales/bill-from-timesheets?mail=settings"}
    if op != "dirty":
        return []
    out = []
    en = _changed(obj, "enabled")
    if en:
        out.append({**base, "title": f"turned {'on' if en[1] else 'off'} taking timesheets from email"})
    if _changed(obj, "imap_password_enc"):
        out.append({**base, "title": "changed the mailbox app password"})
    diff = _diff(obj, {"enabled", "imap_password_enc", "uid_validity", "last_uid", "last_checked_at", "last_error", "mailbox",
                       "connected_at", "business_id"},
                 {"allowed_senders": "Take emails only from", "include_documents": "Also take PO / SOW / MSA",
                  "poll_minutes": "Check every (minutes)", "imap_host": "Server", "imap_user": "Mailbox", "imap_folder": "Folder"})
    if diff:
        out.append({**base, "title": "changed the email settings for timesheets", "changes": diff, "_merge": True})
    return out


def _invoice_email(c: _Ctx, obj, op: str) -> list[dict]:
    if op != "new":
        return []
    from app.models.invoice import Invoice

    inv = _get(c.db, Invoice, obj.invoice_id)
    label, link = _invoice_ref(c.db, inv) if inv else ("an invoice", None)
    base = {"area": "invoices", "entity": "invoice", "entity_id": obj.invoice_id, "label": label, "link": link}
    to = fmt(obj.to)
    if obj.status == "failed":
        return [{**base, "title": f"couldn't email invoice {label} to {to}" + (f": {fmt(obj.error)}" if obj.error else "")}]
    return [{**base, "title": f"emailed invoice {label} to {to}"}]


def _reminder_sent(c: _Ctx, obj, op: str) -> list[dict]:
    if op != "new":
        return []
    from app.models.invoice import Invoice

    inv = _get(c.db, Invoice, obj.invoice_id)
    label, link = _invoice_ref(c.db, inv) if inv else ("an invoice", None)
    st = _status(getattr(obj, "status", "sent"))
    title = (f"sent a payment reminder for {label}" if st in ("sent", "") else f"couldn't send the payment reminder for {label}")
    return [{"area": "invoices", "entity": "invoice", "entity_id": obj.invoice_id, "label": label, "link": link, "title": title}]


def _attachment(kind: str):
    def handler(c: _Ctx, obj, op: str) -> list[dict]:
        if op == "dirty":
            return []
        if kind == "invoice":
            from app.models.invoice import Invoice
            parent = _get(c.db, Invoice, obj.invoice_id)
            label, link = _invoice_ref(c.db, parent) if parent else ("an invoice", None)
        else:
            from app.models.estimate import Estimate
            parent = _get(c.db, Estimate, obj.estimate_id)
            label = parent.estimate_number if parent else "an estimate"
            link = f"/sales/estimates/{parent.id}" if parent else None
        verb = f"attached {obj.original_filename} to" if op == "new" else f"removed the attachment {obj.original_filename} from"
        return [{"area": "invoices" if kind == "invoice" else "estimates", "entity": kind,
                 "entity_id": parent.id if parent else None, "label": label, "link": link, "title": f"{verb} {label}"}]
    return handler


def _ai_run(c: _Ctx, obj, op: str) -> list[dict]:
    if op != "dirty":
        return []
    st = _changed(obj, "status")
    if not st:
        return []
    base = {"area": "ai", "entity": "ai_run", "entity_id": obj.id, "label": None, "link": "/sales/invoices?tab=ai"}
    if st[1] == "failed":
        return [{**base, "title": "couldn't finish a billing run" + (f": {fmt(obj.error)}" if obj.error else "")}]
    if st[1] != "done":
        return []
    made, need = len(obj.created or []), len(obj.attention or [])
    if not made and not need:
        return []
    bits = []
    if made:
        bits.append(f"made {made} invoice{'s' if made != 1 else ''} to approve")
    if need:
        bits.append(f"{need} timesheet{'s' if need != 1 else ''} need{'s' if need == 1 else ''} you")
    return [{**base, "title": "finished a billing run: " + ", ".join(bits)}]


def _handlers() -> dict:
    from app.models.bill import Bill
    from app.models.business import Business
    from app.models.customer import Customer
    from app.models.customer_document import CustomerDocument
    from app.models.email_intake import EmailIntake, EmailMailbox
    from app.models.estimate import Estimate
    from app.models.invoice import Invoice
    from app.models.invoice_attachment import EstimateAttachment, InvoiceAttachment
    from app.models.invoice_email import InvoiceEmail
    from app.models.payment import Payment
    from app.models.product_service import ProductService
    from app.models.reminder import ReminderLog, ReminderRule
    from app.models.sales_tax import SalesTax
    from app.models.vendor import Vendor
    from app.models.ai_run import AiRun

    return {
        Invoice: _invoice,
        Estimate: _estimate,
        Payment: _payment,
        Customer: _customer,
        CustomerDocument: _document,
        Business: _business,
        EmailMailbox: _mailbox,
        EmailIntake: _intake,
        InvoiceEmail: _invoice_email,
        ReminderLog: _reminder_sent,
        InvoiceAttachment: _attachment("invoice"),
        EstimateAttachment: _attachment("estimate"),
        AiRun: _ai_run,
        ProductService: _simple("products", "product", "product/service", lambda o: o.name,
                                lambda o: "/sales/products-services", set(),
                                {"default_price": "Price", "income_category": "Income category"}),
        SalesTax: _simple("products", "sales_tax", "sales tax", lambda o: o.name, lambda o: None, set(),
                          {"tax_number": "Tax number", "show_tax_number": "Show tax number on invoices"}),
        ReminderRule: _simple("settings", "reminder_rule", "payment reminder", lambda o: o.label or f"{o.offset_days} days",
                              lambda o: "/sales/invoices?reminders=1", set(), {"offset_days": "Days"}),
        Vendor: _simple("purchases", "vendor", "vendor", lambda o: o.company or o.name, lambda o: "/purchases/vendors", set(),
                        {"billing_address": "Address"}),
        Bill: _simple("purchases", "bill", "bill", lambda o: o.bill_number, lambda o: f"/purchases/bills/{o.id}",
                      {"subtotal", "discount_amount", "amount_paid"}),
    }


# Line items: shown on their invoice / estimate ("edited invoice INV-0014: Arjun Mehta · quantity 168 → 176").
def _line_parents() -> dict:
    from app.models.estimate import Estimate, EstimateLineItem
    from app.models.invoice import Invoice, InvoiceLineItem

    return {InvoiceLineItem: (Invoice, "invoice_id"), EstimateLineItem: (Estimate, "estimate_id")}


_HANDLERS: dict | None = None
_LINES: dict | None = None


# ---------------------------------------------------------------- session events


def _actor(db: Session) -> dict:
    return db.info.get("actor") or {"kind": "system", "user_id": None}


def _queue(db: Session, entry: dict) -> None:
    a = _actor(db)
    entry.setdefault("actor", a["kind"])
    entry.setdefault("user_id", a.get("user_id"))
    entry.setdefault("at", datetime.now(timezone.utc))
    db.info.setdefault(PENDING, []).append(entry)


def _line_snapshot(obj) -> dict:
    return {"name": obj.name or "Item", "quantity": obj.quantity, "unit_price": obj.unit_price,
            "description": obj.description}


def _after_flush(db: Session, flush_context) -> None:
    global _HANDLERS, _LINES
    try:
        if _HANDLERS is None:
            _HANDLERS, _LINES = _handlers(), _line_parents()
        c = _Ctx(db, _actor(db)["kind"])
        from app.models.invoice_email import InvoiceEmail

        c.emailed = {o.invoice_id for o in db.new if isinstance(o, InvoiceEmail)}
        lines = db.info.setdefault("activity_lines", {})
        new_ids = db.info.setdefault("activity_new", set())
        for op, objs in (("new", list(db.new)), ("dirty", list(db.dirty)), ("deleted", list(db.deleted))):
            for obj in objs:
                cls = type(obj)
                if cls in _LINES:
                    if op == "deleted":
                        continue  # see _line_deleted (also catches lines removed from the list)
                    slot = _line_slot(db, obj, lookup=True)
                    if slot is None:
                        continue
                    if op == "new":
                        slot["added"].append(_line_snapshot(obj))
                    else:
                        diff = _diff(obj, {"line_total", "sort_order", "product_service_id", "invoice_id", "estimate_id"},
                                     {"unit_price": "rate"})
                        for r in diff:
                            if r[0] == "Quantity":
                                h = inspect(obj).attrs["quantity"].history
                                r[1:] = [_qty(h.deleted[0]) if h.deleted else "—", _qty(obj.quantity)]
                            slot["changed"].append([f"{obj.name or 'Item'} · {r[0].lower()}", r[1], r[2]])
                    continue
                handler = _HANDLERS.get(cls)
                if handler is None:
                    continue
                if op == "dirty" and not db.is_modified(obj, include_collections=False):
                    continue
                if op == "new":
                    new_ids.add(getattr(obj, "id", None))
                for e in handler(c, obj, op):
                    e.setdefault("business_id", getattr(obj, "business_id", None))
                    _queue(db, e)
    except Exception:  # noqa: BLE001 - the log must never stop the user's own save
        log.exception("activity: couldn't describe a change")


def _parent_info(p) -> dict:
    is_inv = hasattr(p, "invoice_number")
    return {"id": p.id, "business_id": p.business_id, "is_inv": is_inv,
            "label": (p.invoice_number if is_inv else p.estimate_number) or ""}


def _line_slot(db: Session, obj, lookup: bool):
    parent_cls, fk = _LINES[type(obj)]
    pid = getattr(obj, fk, None)
    if pid is None:
        return None
    slot = db.info.setdefault("activity_lines", {}).setdefault(
        (parent_cls.__name__, pid), {"removed": [], "added": [], "changed": []})
    if "parent" not in slot:
        p = db.identity_map.get((parent_cls, (pid,), None))
        if p is None and lookup:
            p = _get(db, parent_cls, pid)
        if p is not None:
            slot["parent"] = _parent_info(p)
    return slot


def _line_deleted(db: Session, obj) -> None:
    """A line removed (deleted, or dropped from its invoice's list)."""
    global _HANDLERS, _LINES
    try:
        if _LINES is None:
            _HANDLERS, _LINES = _handlers(), _line_parents()
        if type(obj) not in _LINES:
            return
        slot = _line_slot(db, obj, lookup=False)
        if slot is not None:
            slot["removed"].append(_line_snapshot(obj))
    except Exception:  # noqa: BLE001
        log.exception("activity: couldn't note a removed line")


def _finish(db: Session) -> list[dict]:
    """Merge the pending entries of one transaction into what gets written."""
    pending = db.info.pop(PENDING, [])
    lines = db.info.pop("activity_lines", {})
    new_ids = db.info.pop("activity_new", set())
    # Line changes -> on their invoice / estimate (not when it was just created).
    for (_, pid), slot in lines.items():
        p = slot.get("parent")
        if p is None or pid in new_ids:
            continue
        is_inv, label = p["is_inv"], p["label"]
        rows = list(slot["changed"])
        removed = {r["name"]: r for r in slot["removed"]}
        for a in slot["added"]:
            r = removed.pop(a["name"], None)
            if r is None:
                rows.append(["Added item", "", a["name"]])
                continue
            for k, word in (("quantity", "quantity"), ("unit_price", "rate"), ("description", "description")):
                show = _qty if k == "quantity" else fmt
                if show(r[k]) != show(a[k]):
                    rows.append([f"{a['name']} · {word}", show(r[k]), show(a[k])])
        rows.extend(["Removed item", r["name"], ""] for r in removed.values())
        if not rows:
            continue
        entry = {"area": "invoices" if is_inv else "estimates", "entity": "invoice" if is_inv else "estimate",
                 "entity_id": p["id"], "label": label, "business_id": p["business_id"],
                 "link": f"/sales/{'invoices' if is_inv else 'estimates'}/{p['id']}",
                 "title": f"edited {'invoice' if is_inv else 'estimate'} {label}", "changes": rows, "_merge": True}
        a = _actor(db)
        entry.update(actor=a["kind"], user_id=a.get("user_id"), at=datetime.now(timezone.utc))
        pending.append(entry)
    # One "edited X" per item per save, with all its changes.
    out: list[dict] = []
    merged: dict = {}
    for e in pending:
        if e.get("business_id") is None:
            continue
        if e.pop("_merge", False):
            key = (e["entity"], str(e.get("entity_id")), e["title"].split(" ")[0])
            if key in merged:
                have = merged[key]["changes"]
                for row in e.get("changes") or []:
                    if row not in have:
                        have.append(row)
                continue
            e["changes"] = list(e.get("changes") or [])
            merged[key] = e
        out.append(e)
    # Emailing an invoice also marks it sent: "emailed …" says both.
    emailed = {str(e.get("entity_id")) for e in out if e["title"].startswith("emailed invoice ")}
    out = [e for e in out if not (e["title"].startswith("marked invoice ") and e["title"].endswith(" as sent")
                                  and str(e.get("entity_id")) in emailed)]
    # An item made in this save: its own "created" is enough.
    out = [e for e in out if not (e["title"].startswith("edited ") and e.get("entity_id") in new_ids)]
    return out


def _after_commit(db: Session) -> None:
    try:
        rows = _finish(db)
    except Exception:  # noqa: BLE001
        log.exception("activity: couldn't merge changes")
        return
    if not rows:
        return
    from app.models.activity_log import ActivityLog

    values = []
    for e in rows:
        values.append({
            "id": uuid.uuid4(), "business_id": e["business_id"], "at": e["at"], "actor": e["actor"],
            "user_id": uuid.UUID(e["user_id"]) if e.get("user_id") else None, "area": e["area"], "entity": e["entity"],
            "entity_id": str(e["entity_id"]) if e.get("entity_id") is not None else None,
            "title": e["title"][:500], "label": (e.get("label") or None) and str(e["label"])[:255],
            "link": e.get("link"), "changes": e.get("changes") or None,
        })
    try:
        with db.get_bind().begin() as conn:
            conn.execute(insert(ActivityLog.__table__), values)
    except Exception:  # noqa: BLE001
        log.exception("activity: couldn't write %d entries", len(values))


def _after_rollback(db: Session) -> None:
    for k in (PENDING, "activity_lines", "activity_new"):
        db.info.pop(k, None)


_registered = False


def register() -> None:
    """Listen to every session (called once at startup)."""
    global _registered
    if _registered:
        return
    event.listen(Session, "after_flush", _after_flush)
    event.listen(Session, "after_commit", _after_commit)
    event.listen(Session, "after_rollback", _after_rollback)
    event.listen(Session, "persistent_to_deleted", _line_deleted)
    _registered = True
