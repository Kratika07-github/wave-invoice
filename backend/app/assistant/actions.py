"""Phase 3: things the assistant can DO, always as preview -> Confirm / Cancel.

  * approve  an AI invoice (or all ready ones, of one customer or everyone):
             marked Sent, exactly like "Approve & send" in the app (no email);
  * reject   an AI invoice: it moves to the Archive and AI won't make it again;
  * payment  record a payment on an invoice (amount, date, method);
  * restore  an invoice from the Archive (to the Restored tab);
  * check_mail  read the connected mailboxes now (changes nothing of yours,
             so it runs straight away);
  * mark_sent  a (non-AI) draft -> Sent (status only: the app sends no email);
  * cancel_invoice  "void / cancel INV-x": switched off, chat shows how to void it in the app (needs a reason);
  * archive  move an invoice to the Archive ("delete" in the app; restorable);
  * take_file  take a file from an email that wasn't taken ("Take this file");
  * create_customer  add a customer: name (+ email / phone if given), the
             rest (address, documents) on the customer page.
Reminders: they're emailed by themselves (Invoices → Payment Reminders), not from chat; chat says so
yet, so a request for them gets an honest answer instead of an action.

How it works:
  1. A typed request (or a button) builds a PREVIEW. Everything that will be
     done is worked out and checked now, stored as a "pending" row in
     assistant_action_log, and shown with [Confirm] [Cancel].
  2. Confirm runs it once, through the same code as the app's own buttons
     (app/api/ai_billing.py, payments.py, invoices.py, email_intake.py), so the
     same checks apply. Anything that changed since the preview (approved in
     the app meanwhile, AI billing updated the invoice, already paid...) is
     refused with the app's own message. Previews expire after 15 minutes.
  3. The row keeps who confirmed it, when, and the result.
Nothing here can delete permanently, send email, or edit an invoice's lines.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy.orm import Session

from app.assistant import data as D
from app.assistant.matcher import help_topics
from app.assistant import replies as R
from app.models.business import Business
from app.models.invoice import Invoice, InvoiceStatus
from app.models.payment import PaymentMethod

EXPIRE_AFTER = timedelta(minutes=15)
KINDS = ("approve", "reject", "payment", "restore", "check_mail", "mark_sent", "cancel_invoice", "archive", "take_file",
         "create_customer")
INTENT = {k: f"action_{k}" for k in KINDS}  # what the chat reports as the intent

# Switched off in chat for now (user's call, 5 Nov 2026: "baad mei dekhenge"). The code stays;
# asking for one of these gets where to do it in the app instead. Empty this set to switch them back on.
OFF = {"payment", "check_mail", "take_file", "create_customer", "cancel_invoice"}  # void needs a reason: done in the app


def off_reply(kind: str, invoice: dict | None = None) -> dict:
    """What chat says for an action that's switched off: where to do it in the app."""
    open_inv = [R.link_button(f"Open {invoice['number']}", f"/sales/invoices/{invoice['id']}")] if invoice else []
    steps = {t.slug: t.answer for t in help_topics()}
    if kind == "payment":
        return {"text": "Recording a payment from chat is switched off for now. Here's how to do it in the app:\n\n"
                        + steps.get("record-payment", "Open the invoice and use **Record A Payment** there."),
                "items": [], "buttons": open_inv + [R.link_button("Open Invoices", "/sales/invoices"),
                                                    R.ask_button("How do I record a payment?", "help", topic="record-payment")]}
    if kind in ("check_mail", "take_file"):
        what = "Checking mail" if kind == "check_mail" else "Taking a file from email"
        return {"text": f"{what} from chat is switched off for now. Do it on **Bill From Timesheets → Timesheets By Email** "
                        "(**Check now**). The app also checks the mailboxes by itself.",
                "items": [], "buttons": [R.link_button("Open Bill From Timesheets", "/sales/bill-from-timesheets"),
                                         R.ask_button("What came in by email?", "email_intake")]}
    if kind == "create_customer":
        return {"text": "Adding a customer from chat is switched off for now. Here's how to do it in the app:\n\n"
                        + steps.get("customer-add", "Use **Customers → New Customer**."),
                "items": [], "buttons": [R.link_button("Open Customers", "/sales/customers"),
                                         R.ask_button("Edit A Customer", "help", topic="customer-edit")]}
    if kind == "cancel_invoice":
        return {"text": "Voiding an invoice isn't done from chat: it needs a reason and can't be undone. "
                        "Here's how to do it in the app:\n\n"
                        + steps.get("cancel-invoice", "Open the invoice and use **Void Invoice**."),
                "items": [], "buttons": open_inv + [R.link_button("Open Invoices", "/sales/invoices"),
                                                    R.ask_button("Delete vs Void", "help", topic="archive")]}
    return R.clarify("I can't do that from chat yet.", [])

# ------------------------------------------------------------------ what was asked
# Matched on the question in lower case (spellings NOT folded: "approved invoices"
# is a list, "approve INV-0012" is an action), with invoice numbers as "invoiceref".
_DO = r"(karo|kar do|kardo|kr do|krdo|kro|kar dijiye|kar dena|kar de|kardena|please|pls|plz|now|abhi|jaldi)"
_LIST = r"\b(wali|wale|waali|waale|wala|kitni|kitne|kitna|kaunsi|kaunse|konsi|konse|kon si|which|list|show|dikhao|batao|bata|pending|waiting|for approval|to approve|approval|approved|kya hai|kaha|kahan|what|hui|hua|ho gayi|ho gaya|hogayi|hogaya|kya|did|was|has|is it)\b"
_ALL = r"\b(all|sab|sabhi|saari|sari|saare|sare|every|ready)\b"
_ACTION = {
    "approve": [rf"\bapprove\b.*(\binvoiceref\b|\b{_DO}\b|{_ALL})", rf"\binvoiceref\b.*\bapprove\b", r"^approve\b"],
    "reject": [rf"\breject\b.*(\binvoiceref\b|\b{_DO}\b)", rf"\binvoiceref\b.*\breject\b", r"^reject\b"],
    "restore": [rf"\b(restore|unarchive)\b.*(\binvoiceref\b|\b{_DO}\b)", rf"\binvoiceref\b.*\b(restore|unarchive)\b",
                r"^(restore|unarchive)\b", r"\binvoiceref\b.*\b(wapas|vapas) (lao|la do|le aao|laao|kar do|karo)\b",
                r"\barchive se (wapas|vapas|nikalo|nikal do|bahar)\b"],
    "payment": [r"\b(record|add|darj|enter|daalo|dalo|daal do|log)\b.*\bpayments?\b", r"\bpayments?\b.*\b(record|add|darj|enter|daalo|dalo|daal do)\b",
                r"\bmark\b.*\b(as )?(fully )?paid\b", r"\binvoiceref\b.*\bpaid (ho gay[ai]|hogay[ai]|kar do|karo|mark)\b",
                r"\binvoiceref\b.*\b(payment|paisa|paise|amount|money)\b.*\b(aa gay[ai]|aagay[ai]|aaya|aayi|mil gay[ai]|received|receive (hua|ho gaya)|got)\b",
                r"\b(payment|paisa|paise|money)\b.*\b(aa gay[ai]|aagay[ai]|aaya|aayi|mil gay[ai]|received|got)\b.*\binvoiceref\b",
                r"\breceived\b.*\bpayment\b.*\binvoiceref\b", r"\bgot (a )?payment\b.*\binvoiceref\b"],
    "cancel_invoice": [r"\bmark\b.*\b(as )?(cancel|cancelled|canceled|void)\b", rf"\b(cancel|void)\b.*\binvoiceref\b",
               rf"\binvoiceref\b.*\b(cancel|void)\b.*\b{_DO}\b", rf"\binvoiceref\b.*\b(cancel|void) (karo|kar do|kardo|kr do)\b",
               r"\bstatus\b.*\b(to|as|ko) (cancel|cancelled|canceled)\b",
               # "cancel invoice of softcom", "softcom ka invoice cancel karo", "cancel it"
               r"^(please |pls |yes |haan |ok )?(cancel|void)\b.*\b(invoices?|bills?)\b",
               r"\b(cancel|void)\b.*\b(invoices?|bills?)\b.*\b(karo|kar do|kardo|kr do)\b",
               r"\b(invoices?|bills?)\b.*\b(cancel|void) (karo|kar do|kardo|kr do)\b",
               r"^(yes |haan |ok )?(cancel|void) (it|this|that|this one|isko|usko)\b"],
    "mark_sent": [r"\bmark\b.*\b(as )?sent\b", r"\binvoiceref\b.*\bsent (mark )?(karo|kar do|kardo|kr do)\b",
                  r"\bstatus\b.*\b(to|as|ko) sent\b"],
    "archive": [rf"\b(delete|remove|hata do|hatao|archive)\b.*\binvoiceref\b", rf"\binvoiceref\b.*\b(delete|remove|hata do|hatao|archive)\b",
                r"\bmove\b.*\bto (the )?archive\b", r"\barchive (me|mein|main) (daalo|dalo|daal do|dal do|bhejo|bhej do|rakho)\b",
                rf"\b(delete|archive)\b.*\b{_DO}\b",
                # "delete invoice of softcom", "softcom ka bill delete karo", "yes delete it"
                r"^(please |pls |yes |haan |ok )?(delete|remove|archive)\b.*\b(invoices?|bills?)\b",
                r"\b(delete|remove|archive)\b.*\b(invoices?|bills?)\b.*\b(karo|kar do|kardo|kr do)\b",
                r"\b(invoices?|bills?)\b.*\b(delete|hata|archive) (karo|kar do|kardo|kr do|do)\b",
                r"\b(delete|remove|archive|hata do) (it|this|that|this one|isko|usko|ise|use)\b"],
    "take_file": [r"\b(mail|email)\b.*\b(file|timesheet|attachment|document)\b.*\b(le lo|lelo|take|import|uthao|add (karo|kar do|kardo)|le aao)\b",
                  r"\b(take|import)\b.*\b(file|timesheet|attachment)\b.*\b(mail|email)\b", r"^take (this|that|the|it|file)\b",
                  r"\btake (this|that|the) file\b"],
    "create_customer": [r"^(please |pls )?(add|create|make)( a| an)?( new)? (customer|client)\b", r"^(new|naya) (customer|client)\b",
                        r"\b(customer|client) (add|create|bana|jodo) (karo|kar do|kardo|do)\b",
                        r"\bnaam (ka|se|wala) (naya )?(customer|client)\b.*\b(banao|bana do|add karo|add kar do|jodo|create karo)\b",
                        r"\b(naya|new) (customer|client)\b.*\b(banao|bana do|add karo|add kar do|jodo|create karo)\b",
                        r"\b(want|need|wanna|chahta|chahti|can you|could you|help me)\b.*\b(add|create|make)\b.*\b(customer|client)\b",
                        r"\b(customer|client)\b.*\b(add|create|banana|jodna) (karna|krna) (hai|h|chahta|chahti)\b",
                        r"\b(add|create)\b( a| an)?( new)? (customer|client) (karna|krna) (hai|h)\b"],
    "check_mail": [r"^(please |pls |abhi )?(check|refresh|fetch|sync|pull|read) (my |the |new |all |our )?(mail|mails|email|emails|inbox|mailbox)",
                   r"\b(mail|mails|email|emails|inbox|mailbox)\b.*\b(check|refresh|fetch|sync) (karo|kar do|kardo|kr do|krdo|kar lo|now)\b",
                   r"\b(check|refresh|sync) (the )?(mail|mails|email|emails|inbox|mailbox)\b.*\b(now|abhi|karo|kar do)\b",
                   r"\bnaye (mail|email)\b.*\b(check|dekho|lao|le aao) (karo|kar do|lo)?\b"],
}
_NOT_ACTION = {
    "approve": _LIST, "reject": r"\b(wali|wale|kitni|kitne|kaunsi|which|list|show|dikhao|rejected|kya|hui|hua|did|was)\b",
    "restore": r"\b(wali|wale|kitni|kitne|kaunsi|which|list|show|dikhao|restored|kya|hui|hua|did|was|kaise)\b",
    "payment": r"\b(kitna|kitni|kitne|which|list|show|dikhao|total|is mahine|this month|this week|kab|when|how much)\b",
    "cancel_invoice": r"\b(wali|wale|kitni|kitne|kaunsi|kaunse|konse|konsi|which|list|show|dikhao|kya|hui|hua|did|was|kaise|how)\b",
    "mark_sent": r"\b(wali|wale|kitni|kitne|kaunsi|which|list|show|dikhao|kya|hui|hua|did|was|kaise|how)\b",
    "archive": r"\b(wali|wale|kitni|kitne|kaunsi|which|list|show|dikhao|kya|hui|hua|did|was|kaise|how|archived|deleted|kaunse|konse|konsi|kaun se|kon se)\b"
               r"|\barchive (me|mein|main)\b(?! (daalo|dalo|daal do|dal do|bhejo|bhej do|rakho))",  # "archive me kaunse bills hai" = a question; "permanently": answered by the preview
    "take_file": r"\b(kitni|kitne|kaunsi|which|list|show|dikhao|kya aaya|did|was|kaise|how)\b",
    "create_customer": r"\b(kaise|how|kitne|kitni|which|list|show|dikhao|kaun|details of)\b",
    "check_mail": r"\b(kya|hua|ho raha|ho rahi|what came|which|kaunse|kitne|kitni|how many|last checked|kab|did|was|is it|na)\b",
}
YES = re.compile(r"^(yes|yes please|yep|yeah|haan|han|ha|haa|hanji|haan ji|ji|ji haan|ok|okay|ok karo|confirm|confirm karo|do it|kar do|karo|go ahead|sure|theek hai|thik hai|done)$")
NO = re.compile(r"^(no|nope|nahi|nahin|nhi|na|mat karo|cancel|cancel karo|cancel it|cancel this|cancel that|don't do it|dont do it|rehne do|rahne do|stop|leave it|chhodo|chodo|don't|dont)$")


def _plain_text(question: str) -> str:
    t = (question or "").lower().replace("’", "'")
    t = re.sub(r"\binv[\s#:-]*\d+\b|#\s?\d+\b", " invoiceref ", t)
    t = re.sub(r"[^\w\s₹$.,'-]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def detect(question: str) -> str | None:
    """Which action the question asks for, or None (a question, not a request)."""
    t = _plain_text(question)
    for kind in ("create_customer", "payment", "reject", "restore", "cancel_invoice", "mark_sent", "archive", "approve", "take_file", "check_mail"):
        if any(re.search(p, t) for p in _ACTION[kind]) and not re.search(_NOT_ACTION[kind], t.replace("invoiceref", "")):
            return kind
    return None


THAT = re.compile(r"\b(that|this|it|isko|usko|ise|use|iski|uski|ye wali|wo wali|woh wali|same|wahi|vahi)\b")


def refers_back(question: str) -> bool:
    """"restore that invoice", "isko approve karo": the invoice the chat was just about."""
    return bool(THAT.search(_plain_text(question)))


REMINDER = re.compile(r"\breminders?\b.*\b(bhejo|bhej do|send|bhejna|run|chalao)\b|\b(send|bhejo|bhej do|run)\b.*\breminders?\b")


def wants_reminders(question: str) -> bool:
    t = _plain_text(question)
    return bool(REMINDER.search(t)) and not re.search(r"\b(kaise|how|kab|when|did|was|hua|kitne|which)\b", t)


def reminders_reply(db: Session | None = None, business: Business | None = None) -> dict:
    """Payment reminders go by themselves (Invoices → Payment Reminders); chat doesn't send them."""
    buttons = [R.ask_button("Overdue Invoices", "overdue_invoices"), R.link_button("Payment Reminders", "/sales/invoices?reminders=1")]
    view = None
    if db is not None and business is not None:
        try:
            from app.core import payment_reminders as PR

            view = PR.settings_view(db, business)
        except Exception:  # noqa: BLE001
            view = None
    if view and view["enabled"]:
        which = ", ".join(r["label"].lower() for r in view["rules"] if r["enabled"])
        sender = next((s["address"] for s in view["senders"] if s["id"] == view["from_id"]), "the connected mailbox")
        text = (f"Payment reminders are **on**: they're emailed by themselves every day after {view['send_hour']}:00 "
                f"from {sender} ({which}), with the invoice attached. You don't need to send them from chat. "
                "To stop them for one invoice, open it and press Pause Reminders.")
    else:
        text = ("Payment reminders are **off**. Switch them on in **Invoices → Payment Reminders**: pick the days "
                "and the mailbox, and they're emailed by themselves every day, invoice attached. To email one invoice now, "
                "open it and press **Send By Email**.")
    return {"text": text, "items": [], "buttons": buttons}


def is_yes(text: str) -> bool:
    return bool(YES.match(_plain_text(text).strip(" .")))


def is_no(text: str) -> bool:
    return bool(NO.match(_plain_text(text).strip(" .")))


# ------------------------------------------------------------------ helpers
_METHODS = [(PaymentMethod.UPI, r"\bupi|gpay|google pay|phonepe|paytm\b"), (PaymentMethod.CASH, r"\bcash|nakad\b"),
            (PaymentMethod.CARD, r"\bcard|credit card|debit card\b"),
            (PaymentMethod.BANK_TRANSFER, r"\bbank|neft|rtgs|imps|wire|ach|transfer|swift\b"),
            (PaymentMethod.OTHER, r"\bcheque|check no|cheque no|dd|demand draft|paypal|other\b")]
METHOD_TEXT = {PaymentMethod.UPI: "UPI", PaymentMethod.CASH: "Cash", PaymentMethod.CARD: "Card",
               PaymentMethod.BANK_TRANSFER: "Bank transfer", PaymentMethod.OTHER: "Other"}


def payment_method(question: str) -> PaymentMethod:
    t = (question or "").lower()
    for m, pat in _METHODS:
        if re.search(pat, t):
            return m
    return PaymentMethod.BANK_TRANSFER


def payment_amount(text: str) -> Decimal | None:
    """The amount in a payment request ("50000", "50,000", "₹1.5 lakh", "12k"). `text` has
    invoice numbers and dates already taken out (placeholders)."""
    t = re.sub(r"<[^>]+>", " ", text or "")
    m = re.search(r"(?:₹|\brs\.?|\binr|\$|\busd)?\s?(\d{1,3}(?:[ ,]\d{2})*[ ,]\d{3}(?:\.\d+)?|\d+(?:\.\d+)?)\s?(k|lakh|lac|lakhs|l)?\b", t)
    if not m:
        return None
    try:
        v = Decimal(m.group(1).replace(",", "").replace(" ", ""))
    except InvalidOperation:
        return None
    mult = {"k": 1000, "lakh": 100000, "lac": 100000, "lakhs": 100000, "l": 100000}.get(m.group(2) or "", 1)
    v = v * mult
    return v if v > 0 else None


def _new(db: Session, business: Business, kind: str, params: dict, summary: str, question: str | None):
    from app.models.assistant_action import AssistantAction  # noqa: PLC0415
    row = AssistantAction(business_id=business.id, action=kind, params=params, summary=summary[:500],
                          question=(question or "")[:500] or None, status="pending")
    db.add(row)
    db.commit()
    return row


def _confirm_buttons(row, label: str = "Confirm", danger: bool = False) -> list[dict]:
    return [{"label": label, "ask": {"intent": "action_confirm", "slots": {"action_id": str(row.id)}},
             "style": "danger" if danger else "primary"},
            {"label": "Cancel", "ask": {"intent": "action_cancel", "slots": {"action_id": str(row.id)}}, "style": "quiet"}]


def _item(inv: Invoice, names: dict, today: date, extra: str | None = None) -> dict:
    r = D._row(inv, names, today)
    sub = r["customer"] + (f" · {extra}" if extra else f" · due {r['due_date']}")
    return {"title": r["number"], "subtitle": sub, "right": r["total"], "href": f"/sales/invoices/{r['id']}",
            "tag": {"text": r["status_text"], "tone": R.STATUS_TONE.get(r["status"], "gray")}}


def _consultants(inv: Invoice) -> str | None:
    names = []
    for li in getattr(inv, "line_items", []) or []:
        n = re.split(r"\s[-–—]\s|\s\(", li.name or "")[0].strip()
        n = re.sub(r"^(overtime|ot)\s*[-–—:]?\s*", "", n, flags=re.I).strip()
        if n and n not in names:
            names.append(n)
    return ", ".join(names[:3]) if names else None


def _find(db: Session, business: Business, number: str | None) -> Invoice | None:
    return D.find_invoice(db, business, number) if number else None


def _pick(text: str, kind: str, options: list[Invoice], names: dict, today: date, extra: list[dict] | None = None) -> dict:
    return {"text": text, "items": [],
            "buttons": [R.ask_button(f"{i.invoice_number} · {names.get(i.customer_id, '—')}", INTENT[kind], invoice=i.invoice_number)
                        for i in options[:5]] + (extra or [])}


def _awaiting(db: Session, business: Business, customer_id=None) -> list[Invoice]:
    q = db.query(Invoice).filter(Invoice.business_id == business.id, Invoice.status == InvoiceStatus.DRAFT,
                                 Invoice.fill_source.isnot(None))
    if customer_id is not None:
        q = q.filter(Invoice.customer_id == customer_id)
    rows = [i for i in q.all() if D._awaiting(i)]
    rows.sort(key=lambda i: i.invoice_number)
    return rows


def _done_text(kind: str) -> str:
    return {"approve": "approve", "reject": "reject", "payment": "record that payment", "restore": "restore",
            "check_mail": "check mail", "mark_sent": "mark it as sent", "cancel_invoice": "cancel it",
            "archive": "move it to the Archive", "take_file": "take that file", "create_customer": "add that customer"}[kind]


# ------------------------------------------------------------------ previews
def preview(db: Session, business: Business, today: date, kind: str, slots, question: str | None = None,
            all_ready: bool = False, extra: dict | None = None) -> dict:
    """The reply for an action request: a preview with Confirm / Cancel, or a
    question (which invoice?), or why it can't be done."""
    names = D.customer_names(db, business.id)
    inv = _find(db, business, slots.invoice)
    if slots.invoice and inv is None:
        return R.clarify(f"I couldn't find invoice {slots.invoice}. Check the number (e.g. INV-0004).", [])
    if kind == "approve":
        return _preview_approve(db, business, today, slots, inv, names, question, all_ready)
    if kind == "reject":
        return _preview_reject(db, business, today, inv, names, question)
    if kind == "payment":
        return _preview_payment(db, business, today, slots, inv, names, question)
    if kind == "restore":
        return _preview_restore(db, business, today, slots, inv, names, question)
    if kind == "mark_sent":
        return _preview_mark_sent(db, business, today, slots, inv, names, question)
    if kind == "cancel_invoice":
        return _preview_cancel(db, business, today, slots, inv, names, question)
    if kind == "archive":
        return _preview_archive(db, business, today, slots, inv, names, question)
    if kind == "take_file":
        return _preview_take_file(db, business, today, slots, names, question, extra or {})
    if kind == "create_customer":
        return _preview_create_customer(db, business, question or "")
    if kind == "cancel_invoice":
        return {"text": "Voiding an invoice isn't done from chat: it needs a reason and can't be undone. "
                        "Here's how to do it in the app:\n\n"
                        + steps.get("cancel-invoice", "Open the invoice and use **Void Invoice**."),
                "items": [], "buttons": open_inv + [R.link_button("Open Invoices", "/sales/invoices"),
                                                    R.ask_button("Delete vs Void", "help", topic="archive")]}
    return R.clarify("I can't do that from chat yet.", [])


def _preview_approve(db, business, today, slots, inv, names, question, all_ready) -> dict:
    if inv is not None:
        if not D._awaiting(inv):
            st = D.STATUS_TEXT.get(D.shown_status(inv, today), inv.status.value)
            return R.clarify(f"{inv.invoice_number} isn't waiting for approval (it's {st}). Only invoices made by "
                             "AI billing need approving.", [R.link_button(f"Open {inv.invoice_number}", f"/sales/invoices/{inv.id}")])
        rows, skipped = [inv], []
    else:
        waiting = _awaiting(db, business, slots.customer_id)
        who = f" for {slots.customer}" if slots.customer_id else ""
        if not waiting:
            return R.clarify(f"No AI invoices are waiting for approval{who}.", [])
        all_ready = all_ready or bool(re.search(_ALL, _plain_text(question or "")))
        if len(waiting) == 1 and not all_ready:  # only one it can be: show its preview (still needs Confirm)
            return _preview_approve(db, business, today, slots, waiting[0], names, question, False)
        if not all_ready:
            ready = [i for i in waiting if not (i.review_fields or [])]
            extra = [R.ask_button(f"Approve All Ready ({len(ready)})", "action_approve", all="1",
                                  customer_id=str(slots.customer_id) if slots.customer_id else None)] if len(ready) > 1 else []
            return _pick(f"Which invoice should I approve{who}? {R._plural(len(waiting), 'invoice')} "
                         f"{'is' if len(waiting) == 1 else 'are'} waiting:", "approve", waiting, names, today, extra)
        rows = [i for i in waiting if not (i.review_fields or [])]
        skipped = [i for i in waiting if i.review_fields or []]
        if not rows:
            return R.clarify(f"All {R._plural(len(waiting), 'invoice')} waiting{who} still have details marked "
                             "\"Review it once\", so I won't approve them in one go. Open them to check first:",
                             [R.link_button(f"Open {i.invoice_number}", f"/sales/invoices/{i.id}") for i in waiting[:4]])
    totals: dict[str, Decimal] = {}
    for i in rows:
        totals[i.currency] = totals.get(i.currency, Decimal(0)) + Decimal(i.total)
    params = {"invoice_ids": [str(i.id) for i in rows], "numbers": [i.invoice_number for i in rows],
              "seen": {str(i.id): (i.fill_source or {}).get("filled_at") for i in rows if (i.fill_source or {}).get("filled_at")}}
    one = rows[0] if len(rows) == 1 else None
    summary = (f"Approve {one.invoice_number} ({names.get(one.customer_id, '—')}, {D.money(one.total, one.currency)})" if one
               else f"Approve {len(rows)} invoices ({D.money_totals(totals)})")
    row = _new(db, business, "approve", params, summary, question)
    lines = [f"**{summary}?**", "Approved invoices are marked **Sent**, same as \"Approve & send\" in the app."]
    review = len(one.review_fields or []) if one else 0
    if review:
        lines.append(f"⚠️ {R._plural(review, 'detail is', 'details are')} still marked \"Review it once\". "
                     "Open the invoice to check, or confirm to approve anyway.")
    if skipped:
        lines.append(f"Not included: {', '.join(i.invoice_number for i in skipped[:5])} "
                     "(details still marked \"Review it once\"; open them to check first).")
    items = [_item(i, names, today, _consultants(i)) for i in rows[:10]]
    return {"text": "\n".join(lines) + R._more(max(0, len(rows) - 10)), "items": items,
            "buttons": _confirm_buttons(row, "Approve" if one else f"Approve {len(rows)}"), "pending": str(row.id)}


def _preview_reject(db, business, today, inv, names, question) -> dict:
    if inv is None:
        waiting = _awaiting(db, business)
        if not waiting:
            return R.clarify("No AI invoices are waiting for approval, so there's nothing to reject.", [])
        if len(waiting) > 1:
            return _pick("Which invoice should I reject?", "reject", waiting, names, today)
        inv = waiting[0]  # only one it can be: show its preview (still needs Confirm)
    if not D._awaiting(inv):
        return R.clarify(f"Only AI invoices waiting for approval can be rejected from chat, and {inv.invoice_number} "
                         "isn't one. To remove another invoice, delete it in the app (it goes to the Archive).",
                         [R.link_button(f"Open {inv.invoice_number}", f"/sales/invoices/{inv.id}")])
    summary = f"Reject {inv.invoice_number} ({names.get(inv.customer_id, '—')}, {D.money(inv.total, inv.currency)})"
    row = _new(db, business, "reject", {"invoice_id": str(inv.id), "number": inv.invoice_number}, summary, question)
    text = (f"**{summary}?**\nIt moves to the **Archive** (you can restore it from there), and AI billing won't make "
            "it again for these timesheets.")
    return {"text": text, "items": [_item(inv, names, today, _consultants(inv))],
            "buttons": _confirm_buttons(row, "Reject", danger=True), "pending": str(row.id)}


def _payable(inv: Invoice) -> bool:
    return inv.deleted_at is None and inv.status not in (InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED, InvoiceStatus.VOID,
                                                          InvoiceStatus.PAID) \
        and D._due(inv) > 0


def _preview_payment(db, business, today, slots, inv, names, question) -> dict:
    if inv is None:
        q = db.query(Invoice).filter(Invoice.business_id == business.id)
        if slots.customer_id is not None:
            q = q.filter(Invoice.customer_id == slots.customer_id)
        open_ = sorted([i for i in q.all() if _payable(i)], key=lambda i: (i.due_date or today, i.invoice_number))
        if not open_:
            who = f" for {slots.customer}" if slots.customer_id else ""
            return R.clarify(f"There are no unpaid invoices{who} to record a payment on.", [])
        if len(open_) == 1:
            return _preview_payment(db, business, today, slots, open_[0], names, question)
        return {"text": "Which invoice is the payment for? Type its number (e.g. \"INV-0004 ka 50000 payment aa gaya\") or pick one:",
                "items": [], "buttons": [R.ask_button(f"{i.invoice_number} · {D.money(D._due(i), i.currency)} due",
                                                      "action_payment", invoice=i.invoice_number,
                                                      amount=str(slots.amount) if slots.amount else None) for i in open_[:5]]}
    link = [R.link_button(f"Open {inv.invoice_number}", f"/sales/invoices/{inv.id}")]
    if inv.deleted_at is not None:
        return R.clarify(f"{inv.invoice_number} is in the Archive. Restore it first to record a payment.", link)
    if inv.status == InvoiceStatus.DRAFT:
        return R.clarify(f"{inv.invoice_number} is still a draft. A payment can be recorded once it's approved / sent.", link)
    if inv.status in (InvoiceStatus.CANCELLED, InvoiceStatus.VOID):
        return R.clarify(f"{inv.invoice_number} is void, so a payment can't be recorded on it.", link)
    due = D._due(inv)
    if due <= 0:
        return R.clarify(f"{inv.invoice_number} is already fully paid.", link)
    amount = slots.amount
    if amount is None:
        amount = payment_amount(slots.text)
    full = bool(re.search(r"\b(full|poora|pura|puri|poori|complete|fully|entire|baaki|balance)\b", (question or "").lower()))
    if amount is None or full:
        amount = due
    amount = amount.quantize(Decimal("0.01"))
    if amount > due:
        return R.clarify(f"{D.money(amount, inv.currency)} is more than what's due on {inv.invoice_number} "
                         f"({D.money(due, inv.currency)}). Check the amount and ask again.", link)
    when = slots.period[0] if slots.period and slots.period[0] == slots.period[1] else today
    if when > today:
        return R.clarify("The payment date can't be in the future.", [])
    method = payment_method(question or "")
    after = due - amount
    becomes = "Paid" if after <= 0 else "Partially paid"
    summary = f"Record {D.money(amount, inv.currency)} on {inv.invoice_number} ({names.get(inv.customer_id, '—')})"
    params = {"invoice_id": str(inv.id), "number": inv.invoice_number, "amount": str(amount),
              "date": when.isoformat(), "method": method.value}
    row = _new(db, business, "payment", params, summary, question)
    text = (f"**{summary}?**\nDate: **{D.nice_date(when)}** · Method: **{METHOD_TEXT[method]}**\n"
            f"Due now {D.money(due, inv.currency)} → after this {D.money(after, inv.currency)}, so it becomes **{becomes}**."
            + ("" if slots.amount or payment_amount(slots.text) else "\n(No amount given, so this is the full amount due. "
               "For a different amount, type it, e.g. \"" + inv.invoice_number + " ka 20000 payment aa gaya\".)"))
    return {"text": text, "items": [_item(inv, names, today)], "buttons": _confirm_buttons(row, "Record Payment"),
            "pending": str(row.id)}


def _preview_restore(db, business, today, slots, inv, names, question) -> dict:
    if inv is None:
        arch = D.archived(db, business, today, slots.customer_id)
        if arch["count"] == 0:
            return R.clarify("The Archive is empty, so there's nothing to restore.", [])
        if arch["count"] == 1:  # only one it can be: show its preview (still needs Confirm)
            return _preview_restore(db, business, today, slots, D.find_invoice(db, business, arch["rows"][0]["number"]),
                                    names, question)
        return {"text": "Which invoice should I restore from the Archive?", "items": [],
                "buttons": [R.ask_button(f"{r['number']} · {r['customer']}", "action_restore", invoice=r["number"])
                            for r in arch["rows"][:5]]}
    if inv.deleted_at is None:
        return R.clarify(f"{inv.invoice_number} isn't in the Archive, so there's nothing to restore.",
                         [R.link_button(f"Open {inv.invoice_number}", f"/sales/invoices/{inv.id}")])
    summary = f"Restore {inv.invoice_number} ({names.get(inv.customer_id, '—')}, {D.money(inv.total, inv.currency)})"
    row = _new(db, business, "restore", {"invoice_id": str(inv.id), "number": inv.invoice_number}, summary, question)
    text = f"**{summary} from the Archive?**\nIt comes back exactly as it was and shows in the **Restored** tab."
    return {"text": text, "items": [_item(inv, names, today, f"archived {D.nice_date(inv.deleted_at)}")],
            "buttons": _confirm_buttons(row, "Restore"), "pending": str(row.id)}


def _live(db: Session, business: Business, customer_id=None) -> list[Invoice]:
    """Invoices not in the Archive (newest number first)."""
    q = db.query(Invoice).filter(Invoice.business_id == business.id)
    if customer_id is not None:
        q = q.filter(Invoice.customer_id == customer_id)
    return sorted(q.all(), key=lambda i: i.invoice_number, reverse=True)


def _status_text(inv: Invoice, today: date) -> str:
    return D.STATUS_TEXT.get(D.shown_status(inv, today), inv.status.value)


def _choose(db, business, today, slots, kind: str, fits, names, none_text: str, ask_text: str):
    """No invoice named: the one it can be, or a question listing the ones it can be."""
    rows = [i for i in _live(db, business, slots.customer_id) if fits(i)]
    if slots.status:  # "mark the invoice that is sent as cancelled"
        rows = [i for i in rows if D.shown_status(i, today) == slots.status or i.status.value == slots.status] or rows
    if not rows:
        return None, R.clarify(none_text + (f" for {slots.customer}" if slots.customer_id else "") + ".", [])
    if len(rows) == 1:
        return rows[0], None
    return None, _pick(ask_text, kind, rows, names, today)


def _preview_mark_sent(db, business, today, slots, inv, names, question) -> dict:
    if inv is None:
        inv, ask = _choose(db, business, today, slots, "mark_sent",
                           lambda i: i.status == InvoiceStatus.DRAFT, names,
                           "There are no draft invoices to mark as sent", "Which draft should I mark as sent?")
        if ask:
            return ask
    link = [R.link_button(f"Open {inv.invoice_number}", f"/sales/invoices/{inv.id}")]
    if inv.deleted_at is not None:
        return R.clarify(f"{inv.invoice_number} is in the Archive. Restore it first.", link)
    if D._awaiting(inv):
        return R.clarify(f"{inv.invoice_number} was made by AI billing, so it's approved instead (that marks it Sent).",
                         [R.ask_button(f"Approve {inv.invoice_number}", "action_approve", invoice=inv.invoice_number)] + link)
    if inv.status != InvoiceStatus.DRAFT:
        return R.clarify(f"{inv.invoice_number} isn't a draft (it's {_status_text(inv, today)}), so it can't be marked as sent.", link)
    summary = f"Mark {inv.invoice_number} ({names.get(inv.customer_id, '—')}, {D.money(inv.total, inv.currency)}) as Sent"
    row = _new(db, business, "mark_sent", {"invoice_id": str(inv.id), "number": inv.invoice_number}, summary, question)
    text = (f"**{summary}?**\nThis only changes its status to **Sent** (it then counts as money to collect). "
            "It doesn't email it: to email it, open it and press **Send By Email**.")
    return {"text": text, "items": [_item(inv, names, today)], "buttons": _confirm_buttons(row, "Mark As Sent"),
            "pending": str(row.id)}


_CANCELLABLE = (InvoiceStatus.DRAFT, InvoiceStatus.SENT, InvoiceStatus.VIEWED, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.OVERDUE)


def _preview_cancel(db, business, today, slots, inv, names, question) -> dict:
    if inv is None:
        inv, ask = _choose(db, business, today, slots, "cancel_invoice", lambda i: i.status in _CANCELLABLE, names,
                           "There are no invoices that can be cancelled", "Which invoice should I cancel?")
        if ask:
            return ask
    link = [R.link_button(f"Open {inv.invoice_number}", f"/sales/invoices/{inv.id}")]
    if inv.deleted_at is not None:
        return R.clarify(f"{inv.invoice_number} is in the Archive. Restore it first.", link)
    if inv.status not in _CANCELLABLE:
        return R.clarify(f"{inv.invoice_number} is {_status_text(inv, today)}, so it can't be cancelled.", link)
    if D._awaiting(inv):
        return R.clarify(f"{inv.invoice_number} was made by AI billing and is waiting for approval. Reject it instead "
                         "(it goes to the Archive and can be restored).",
                         [R.ask_button(f"Reject {inv.invoice_number}", "action_reject", invoice=inv.invoice_number)] + link)
    summary = f"Cancel {inv.invoice_number} ({names.get(inv.customer_id, '—')}, {D.money(inv.total, inv.currency)})"
    row = _new(db, business, "cancel_invoice", {"invoice_id": str(inv.id), "number": inv.invoice_number}, summary, question)
    paid = Decimal(inv.amount_paid or 0)
    text = (f"**{summary}?**\nIts status becomes **Cancelled**: it stays in your list but no longer counts as money to collect."
            + (f" The {D.money(paid, inv.currency)} already recorded stays recorded." if paid > 0 else "")
            + "\n⚠️ This can't be undone: a cancelled invoice can't be changed back. To just remove it for now, "
              "move it to the Archive instead.")
    buttons = _confirm_buttons(row, "Cancel Invoice", danger=True)
    buttons[1]["label"] = "Keep It"
    if paid == 0:
        buttons.append(R.ask_button("Move To Archive Instead", "action_archive", invoice=inv.invoice_number))
    return {"text": text, "items": [_item(inv, names, today)], "buttons": buttons, "pending": str(row.id)}


def _has_payments(db, inv: Invoice) -> bool:
    from app.models.payment import Payment  # noqa: PLC0415
    return Decimal(inv.amount_paid or 0) != 0 or db.query(Payment.id).filter(Payment.invoice_id == inv.id).first() is not None


def _preview_archive(db, business, today, slots, inv, names, question) -> dict:
    if re.search(r"\b(permanent|permanently|forever|hamesha)\b", (question or "").lower()):
        return R.clarify("Deleting for good can only be done in the app (Archive tab), so it can't happen by mistake from chat.",
                         [R.link_button("Open Invoices", "/sales/invoices")])
    if inv is None:
        inv, ask = _choose(db, business, today, slots, "archive",
                           lambda i: i.status == InvoiceStatus.DRAFT, names,
                           "There are no draft invoices to delete (only drafts can be deleted; a sent invoice is voided in the app)",
                           "Which draft should I move to the Archive?")
        if ask:
            return ask
    link = [R.link_button(f"Open {inv.invoice_number}", f"/sales/invoices/{inv.id}")]
    if inv.deleted_at is not None:
        return R.clarify(f"{inv.invoice_number} is already in the Archive.", link)
    if inv.status != InvoiceStatus.DRAFT:
        return R.clarify(f"{inv.invoice_number} was sent ({_status_text(inv, today)}), so it isn't deleted: a sent invoice is "
                         "**voided** instead (with a reason) and kept in the Archive for your records. Do it in the app: open it, "
                         "press **Void Invoice**.",
                         [R.ask_button("How do I void an invoice?", "help", topic="cancel-invoice")] + link)
    if D._awaiting(inv):
        return R.clarify(f"{inv.invoice_number} was made by AI billing and is waiting for approval: reject it instead "
                         "(that moves it to the Archive and AI billing won't make it again).",
                         [R.ask_button(f"Reject {inv.invoice_number}", "action_reject", invoice=inv.invoice_number)] + link)
    summary = f"Move {inv.invoice_number} ({names.get(inv.customer_id, '—')}, {D.money(inv.total, inv.currency)}) to the Archive"
    row = _new(db, business, "archive", {"invoice_id": str(inv.id), "number": inv.invoice_number}, summary, question)
    text = (f"**{summary}?**\nSame as Delete in the app: it leaves your invoice list and totals, and can be restored "
            "from the Archive any time.")
    return {"text": text, "items": [_item(inv, names, today)], "buttons": _confirm_buttons(row, "Move To Archive", danger=True),
            "pending": str(row.id)}


def _takeable(db, business) -> list[tuple]:
    """(email row, file index, file name) for files from email that weren't taken but can be."""
    from app.models.email_intake import EmailMessage  # noqa: PLC0415
    out = []
    rows = (db.query(EmailMessage).filter(EmailMessage.business_id == business.id)
            .order_by(EmailMessage.created_at.desc()).limit(200).all())
    for m in rows:
        for i, f in enumerate(m.files or []):
            if f.get("take") and f.get("result") != "taken":
                out.append((m, i, f.get("filename") or f"file {i + 1}"))
    return out


def _preview_take_file(db, business, today, slots, names, question, extra) -> dict:
    files = _takeable(db, business)
    if extra.get("message_id") is not None:
        files = [x for x in files if str(x[0].id) == str(extra["message_id"]) and str(x[1]) == str(extra.get("file_index"))]
        if not files:
            return R.clarify("That file can't be taken any more (it may have been taken already).", [])
    elif slots.person or slots.customer:
        words = [w for w in re.split(r"\W+", (slots.person or slots.customer or "").lower()) if len(w) > 2]
        hit = [x for x in files if any(w in f"{x[2]} {x[0].sender or ''} {x[0].subject or ''}".lower() for w in words)]
        files = hit or files
    if not files:
        return R.clarify("There are no files from email waiting to be taken.", [R.ask_button("Files From Email", "email_intake")])
    if len(files) > 1:
        return {"text": "Which file should I take?", "items": [],
                "buttons": [{"label": f"{name} · {m.sender or 'unknown'}"[:60],
                             "ask": {"intent": "action_take_file", "slots": {"message_id": str(m.id), "file_index": i}}}
                            for m, i, name in files[:5]]}
    m, i, name = files[0]
    why = (m.files[i] or {}).get("reason")
    summary = f"Take {name} from the email"
    row = _new(db, business, "take_file", {"message_id": str(m.id), "index": i, "filename": name}, summary, question)
    text = (f"**Take {name}?**\nFrom {m.sender or 'unknown'} · \"{m.subject or '(no subject)'}\" · {D.nice_date(m.received_at or m.created_at)}\n"
            + (f"It wasn't taken because: {why}\n" if why else "")
            + "Taking it reads it like any uploaded timesheet; AI billing makes the invoice if it's ready.")
    return {"text": text, "items": [], "buttons": _confirm_buttons(row, "Take File"), "pending": str(row.id)}


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<![\w@])\+?\d[\d\s()-]{7,}\d")
_FILLER = (r"(please|pls|naam|named|called|name|is|ka|ki|ke|ek|a|an|the|new|naya|customer|client|add|create|karo|kar do|kardo|"
           r"banao|bana do|jodo|with|and|aur|for|me|mein|karna|krna|hai|h|chahiye|chahta|chahti|i|want|to|need|:|-)")


def customer_fields(question: str) -> dict:
    """"add customer Acme Corp, email billing@acme.com, phone +91 98..." -> name / email / phone."""
    q = question.strip()
    email = (_EMAIL.search(q) or [None])[0]
    phone = None
    m = _PHONE.search(_EMAIL.sub(" ", q))
    if m:
        phone = re.sub(r"\s+", " ", m.group(0)).strip()
    t = _EMAIL.sub(" ", q)
    if phone:
        t = t.replace(m.group(0), " ")
    t = re.sub(r"\b(email|e-mail|mail|phone|mobile|contact|number|no\.?|id)\b\s*[:=-]?", ",", t, flags=re.I)
    hin = re.search(r"^(?:ek\s+)?(.+?)\s+naam\s+(?:ka|se|wala)\s+(?:naya\s+)?(?:customer|client)\b", t, re.I)
    if hin:
        name = hin.group(1)
    else:
        m2 = re.search(r"\b(?:customer|client)\b(.*)", t, re.I)
        name = m2.group(1) if m2 else ""
        name = re.split(r",|;|\s+with\s+|\s+-\s+", name)[0]
    words = name.strip(" :,.-").split()
    while words and re.fullmatch(_FILLER, words[0].strip(":,.-") or ":", re.I):
        words.pop(0)
    while words and re.fullmatch(_FILLER, words[-1].strip(":,.-") or ":", re.I):
        words.pop()
    name = " ".join(words).strip(" :,.-")
    return {"name": name[:120] or None, "email": email, "phone": phone}


# The app's "Add customer" form: Name (required), Company, Email, Phone, Billing Address.
# Chat asks them one by one (anything already typed is kept), then shows a preview.
CUSTOMER_FORM = [
    ("name", "What's the customer's **name**?", False),
    ("company", "**Company** name? (optional)", True),
    ("email", "**Email** address? (optional; where invoices go)", True),
    ("phone", "**Phone** number? (optional)", True),
    ("billing_address", "**Billing address**? (optional; shown on invoices)", True),
]
FORM_KEY = "form"  # in the chat state: the form being filled


def _form_ask(form: dict, note: str | None = None) -> dict:
    key = form["ask"]
    prompt = next(q for k, q, _ in CUSTOMER_FORM if k == key)
    optional = next(o for k, _, o in CUSTOMER_FORM if k == key)
    head = "Let's add a customer. " if key == "name" and not any(form["data"].values()) else ""
    buttons = ([{"label": "Skip", "ask": {"intent": "form_skip", "slots": {}}, "style": "quiet"}] if optional else []) + \
              [{"label": "Cancel", "ask": {"intent": "form_cancel", "slots": {}}, "style": "quiet"}]
    return {"text": (note + "\n" if note else "") + head + prompt, "items": [], "buttons": buttons}


def _next_field(data: dict) -> str | None:
    return next((k for k, _, _ in CUSTOMER_FORM if k not in data), None)


def _existing_customer(db, business, name: str):
    from app.models.customer import Customer  # noqa: PLC0415
    n = name.strip().lower()
    return next((c for c in db.query(Customer).filter(Customer.business_id == business.id).all()
                 if n in {(c.name or "").strip().lower(), (c.company or "").strip().lower()}), None)


def _preview_create_customer(db, business, question: str) -> dict:
    """Start the form, keeping whatever the request already said (name / email / phone)."""
    f = customer_fields(question)
    data = {k: v for k, v in f.items() if v}
    if data.get("name") and _existing_customer(db, business, data["name"]):
        same = _existing_customer(db, business, data["name"])
        return R.clarify(f"{data['name']} is already a customer{' (archived: restore it on its page)' if same.archived_at else ''}, "
                         "so I didn't add it again.",
                         [R.link_button(f"Open {data['name']}", f"/sales/customers/{same.id}"),
                          R.ask_button("Customer Details", "customer_details", customer_id=str(same.id))])
    form = {"kind": "create_customer", "data": data, "ask": _next_field(data), "question": (question or "")[:300]}
    return {**_form_ask(form), "form": form}


_FORM_CANCEL = re.compile(r"^(cancel|cancel it|cancel karo|stop|rehne do|rahne do|chhodo|chodo|leave it|nevermind|never mind|mat karo)$")
_FORM_SKIP = re.compile(r"^(skip|no|nahi|nahin|nhi|na|none|nil|n/?a|-|nothing|not now|baad me|baad mein|later|pata nahi|don't know|dont know)$")


def is_form_cancel(text: str) -> bool:
    return bool(_FORM_CANCEL.match(_plain_text(text).strip(" .")))


def form_step(db, business, form: dict, answer: str | None, skip: bool = False) -> tuple[dict, dict | None, str | None]:
    """One answer to the customer form -> (reply, form still open or None, pending action id or None)."""
    key = form["ask"]
    data = dict(form.get("data") or {})
    if answer and _FORM_SKIP.match(_plain_text(answer).strip(" .")):
        skip = True  # "no", "nahi", "skip" to an optional question
    value = None if skip else (answer or "").strip()
    if key == "name":
        if not value:
            return _form_ask(form, "The name is needed to add a customer."), form, None
        same = _existing_customer(db, business, value)
        if same is not None:
            note = " (archived: restore it on its page)" if same.archived_at else ""
            return (_form_ask(form, f"**{value}** is already a customer{note}. Type a different name, or Cancel."), form, None)
        value = value[:120]
    elif key == "email" and value:
        m = _EMAIL.fullmatch(value.strip(" .,")) if value else None
        if not m:
            return _form_ask(form, f"\"{value}\" doesn't look like an email address. Type it again, or Skip."), form, None
        value = m.group(0)
    elif value:
        value = value[:300 if key == "billing_address" else 120]
    data[key] = value or None
    nxt = _next_field(data)
    if nxt:
        form = {**form, "data": data, "ask": nxt}
        return _form_ask(form), form, None
    # all asked: the preview
    summary = f"Add customer {data['name']}"
    row = _new(db, business, "create_customer", data, summary, form.get("question"))
    shown = [("Name", data.get("name")), ("Company", data.get("company")), ("Email", data.get("email")),
             ("Phone", data.get("phone")), ("Billing address", data.get("billing_address"))]
    items = [{"title": label, "subtitle": "", "right": v or "—", "href": None} for label, v in shown]
    text = f"**{summary}?**\nYou can add PO / SOW and other documents on the customer page afterwards."
    return {"text": text, "items": items, "buttons": _confirm_buttons(row, "Add Customer")}, None, str(row.id)


# ------------------------------------------------------------------ doing it
def _http_error(exc: HTTPException) -> str:
    d = exc.detail
    return d if isinstance(d, str) else "The app refused this."


def check_mail(db: Session, business: Business, user_email: str, background: BackgroundTasks, question: str | None) -> dict:
    """Read the mailboxes now: changes nothing of the user's, so no confirmation."""
    from app.api.email_intake import check_now  # noqa: PLC0415
    row = _new(db, business, "check_mail", {}, "Check mail now", question)
    try:
        res = check_now(background, db, business)
    except HTTPException as exc:
        return _finish(db, row, user_email, "failed", _http_error(exc),
                       {"text": f"I couldn't check mail: {_http_error(exc)}", "items": [],
                        "buttons": [R.link_button("Open Bill from Timesheets", "/sales/bill-from-timesheets")]})
    n, m = int(res.get("new_files") or 0), int(res.get("new_messages") or 0)
    text = (f"Checked mail: **{R._plural(n, 'new file')}** from {R._plural(m, 'new email')}. "
            "They're being read now; AI billing makes invoices from timesheets that are ready."
            if n else "Checked mail: no new timesheets or documents.")
    return _finish(db, row, user_email, "done", text,
                   {"text": text, "items": [], "changed": True,
                    "buttons": [R.ask_button("Files From Email", "email_intake")]})


def _finish(db: Session, row, user_email: str | None, status: str, result: str, reply: dict) -> dict:
    row.status, row.result = status, (result or "")[:1000]
    row.done_at, row.done_by = datetime.now(timezone.utc), user_email
    db.commit()
    return reply


def _load(db: Session, business: Business, action_id):
    from app.models.assistant_action import AssistantAction  # noqa: PLC0415
    try:
        aid = uuid.UUID(str(action_id))
    except (ValueError, TypeError):
        return None
    return (db.query(AssistantAction).filter(AssistantAction.id == aid, AssistantAction.business_id == business.id)
            .with_for_update().first())


def cancel(db: Session, business: Business, user_email: str, action_id) -> dict:
    row = _load(db, business, action_id)
    if row is None:
        return {"text": "I couldn't find that request.", "items": [], "buttons": []}
    if row.status != "pending":
        db.rollback()
        return _already(row)
    if row.action in OFF:  # a preview made before it was switched off
        return _finish(db, row, user.email, "cancelled", "Switched off in chat", off_reply(row.action))
    return _finish(db, row, user_email, "cancelled", "Cancelled", {"text": "Okay, cancelled. Nothing was changed.",
                                                                   "items": [], "buttons": []})


def _already(row) -> dict:
    t = {"done": "That's already done.", "running": "That's being done right now.", "cancelled": "That was cancelled, so nothing was changed.",
         "failed": "That didn't go through earlier, so nothing was changed. Ask again to see a fresh preview.",
         "expired": "That preview expired, so nothing was changed. Ask again to see a fresh one."}.get(row.status, "Nothing to do.")
    return {"text": t, "items": [], "buttons": []}


def confirm(db: Session, business: Business, user, action_id, background: BackgroundTasks) -> dict:
    """Run a previewed action once. Uses the app's own endpoint code, so the same checks apply."""
    row = _load(db, business, action_id)
    if row is None:
        return {"text": "I couldn't find that request.", "items": [], "buttons": []}
    if row.status != "pending":
        db.rollback()
        return _already(row)
    if row.action in OFF:  # a preview made before it was switched off
        return _finish(db, row, user.email, "cancelled", "Switched off in chat", off_reply(row.action))
    created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - created > EXPIRE_AFTER:
        return _finish(db, row, user.email, "expired", "Expired",
                       {"text": "That preview is more than 15 minutes old, so I didn't do it (things may have changed). "
                                "Ask again to see a fresh preview.", "items": [], "buttons": []})
    p = dict(row.params or {})
    row.status = "running"  # a second click while this runs gets "already being done"
    db.commit()
    try:
        if row.action == "approve":
            from app.api.ai_billing import ApproveIn, approve  # noqa: PLC0415
            res = approve(ApproveIn(invoice_ids=[uuid.UUID(x) for x in p["invoice_ids"]], seen=p.get("seen") or None),
                          db, business, user)
            nums = res.get("approved") or p.get("numbers") or []
            text = (f"Done: **{', '.join(nums)}** approved and marked **Sent**." if len(nums) <= 3
                    else f"Done: **{len(nums)} invoices** approved and marked **Sent**.")
            left = int(res.get("still_waiting") or 0)
            if left:
                text += f" {R._plural(left, 'invoice')} still waiting for approval."
            buttons = ([R.link_button(f"Open {nums[0]}", f"/sales/invoices/{p['invoice_ids'][0]}")] if len(nums) == 1 else []) + \
                      ([R.ask_button("Invoices To Approve", "approval_pending")] if left else [])
        elif row.action == "reject":
            from app.api.ai_billing import RejectIn, reject  # noqa: PLC0415
            res = reject(RejectIn(invoice_id=uuid.UUID(p["invoice_id"])), db, business, user)
            text = f"Done: **{res.get('rejected', p['number'])}** rejected and moved to the **Archive**."
            buttons = [R.ask_button("Undo (Restore)", "action_restore", invoice=p["number"])]
        elif row.action == "payment":
            from app.api.payments import create_payment  # noqa: PLC0415
            from app.schemas.payment import PaymentCreate  # noqa: PLC0415
            create_payment(uuid.UUID(p["invoice_id"]),
                           PaymentCreate(amount=Decimal(p["amount"]), payment_date=date.fromisoformat(p["date"]),
                                         method=PaymentMethod(p["method"]), notes="Recorded from chat"),
                           db, business)
            inv = db.query(Invoice).filter(Invoice.id == uuid.UUID(p["invoice_id"])).first()
            due = D._due(inv) if inv else Decimal(0)
            st = "fully **Paid**" if due <= 0 else f"**Partially paid** ({D.money(due, inv.currency)} still due)"
            text = f"Done: payment of **{D.money(p['amount'], inv.currency if inv else None)}** recorded on **{p['number']}**. It's now {st}."
            buttons = [R.link_button(f"Open {p['number']}", f"/sales/invoices/{p['invoice_id']}")]
        elif row.action == "restore":
            from app.api.invoices import restore_invoice  # noqa: PLC0415
            restore_invoice(uuid.UUID(p["invoice_id"]), db, business)
            text = f"Done: **{p['number']}** restored. It's in the **Restored** tab."
            buttons = [R.link_button(f"Open {p['number']}", f"/sales/invoices/{p['invoice_id']}")]
        elif row.action == "mark_sent":
            from app.api.invoices import update_invoice_status  # noqa: PLC0415
            from app.schemas.invoice import InvoiceStatusUpdate  # noqa: PLC0415
            update_invoice_status(uuid.UUID(p["invoice_id"]), InvoiceStatusUpdate(status=InvoiceStatus.SENT), db, business, user)
            text = f"Done: **{p['number']}** is now **Sent**."
            buttons = [R.link_button(f"Open {p['number']}", f"/sales/invoices/{p['invoice_id']}")]
        elif row.action == "archive":
            from app.api.invoices import delete_invoice  # noqa: PLC0415
            delete_invoice(uuid.UUID(p["invoice_id"]), db, business)
            text = f"Done: **{p['number']}** moved to the **Archive**."
            buttons = [R.ask_button("Undo (Restore)", "action_restore", invoice=p["number"])]
        elif row.action == "create_customer":
            from pydantic import ValidationError  # noqa: PLC0415

            from app.api.customers import create_customer  # noqa: PLC0415
            from app.schemas.customer import CustomerCreate  # noqa: PLC0415
            try:
                payload = CustomerCreate(name=p["name"], company=p.get("company"), email=p.get("email"),
                                         phone=p.get("phone"), billing_address=p.get("billing_address"))
            except ValidationError:
                raise HTTPException(status_code=400, detail="That email address doesn't look right. Ask again with a correct one.")
            c = create_customer(payload, db, business)
            text = f"Done: **{p['name']}** added as a customer."
            buttons = [R.link_button(f"Open {p['name']}", f"/sales/customers/{c.id}")]
        elif row.action == "take_file":
            from app.api.email_intake import take_file  # noqa: PLC0415
            take_file(uuid.UUID(p["message_id"]), int(p["index"]), background, db, business)
            text = (f"Done: **{p['filename']}** taken. It's being read now; AI billing makes the invoice if it's ready.")
            buttons = [R.ask_button("Files From Email", "email_intake"), R.link_button("Open Bill from Timesheets", "/sales/bill-from-timesheets")]
        else:
            db.rollback()
            return {"text": "I can't do that from chat.", "items": [], "buttons": []}
    except HTTPException as exc:
        db.rollback()
        row = _load(db, business, action_id)
        msg = _http_error(exc)
        return _finish(db, row, user.email, "failed", msg,
                       {"text": f"I couldn't {_done_text(row.action)}: {msg}\nNothing was changed.", "items": [], "buttons": [],
                        "changed": True})
    row = _load(db, business, action_id) or row  # the app's code committed; take the row again
    return _finish(db, row, user.email, "done", text, {"text": text, "items": [], "buttons": buttons, "changed": True})
