"""Write tasks chat doesn't do itself ("create invoice", "mailbox connect karo",
"INV-0003 bhejo"): a button straight to the place in the app where it's done,
the same places the search box opens.

Only ever ADDS buttons to the replies chat already gives for these requests
(the "I can't do that from chat" / "switched off" answers); it never changes
which answer is chosen. Pure: no database.
"""

from __future__ import annotations

import re

from app.assistant import replies as R

# (pattern on the lower-case question, label, link). First match wins.
# {customer} in a link is filled when the question named a customer.
_TASKS: list[tuple[re.Pattern, str, str]] = [(re.compile(p), label, href) for p, label, href in [
    # mail / timesheets
    (r"\b(connect|add|jodo|link|lagao|setup|set up)\b.*\b(mail|email|gmail|mailbox|inbox)\b"
     r"|\b(mail|email|gmail|mailbox|inbox)\b.*\b(connect|jodo|link|lagao|setup|set up)\b",
     "Connect A Mailbox", "/sales/bill-from-timesheets?mail=connect"),
    (r"\bapp ?password\b", "App Password Guide", "/sales/bill-from-timesheets?mail=guide"),
    (r"\b(check|refresh|fetch|sync|read|take|le lo|lelo|import|uthao)\b.*\b(mail|mails|email|emails|inbox|mailbox)\b"
     r"|\b(mail|email|inbox|mailbox)\b.*\b(check|refresh|fetch|sync|take|le lo|lelo|import|uthao)\b",
     "Mailbox Connection", "/sales/bill-from-timesheets?mail=settings"),
    (r"\b(upload|add|daalo|dalo|jodo)\b.*\btimesheets?\b|\btimesheets?\b.*\b(upload|add|daalo|dalo|jodo)\b",
     "Bill From Timesheets", "/sales/bill-from-timesheets"),
    (r"\b(upload|add|daalo|dalo)\b.*\b(document|documents|msa|sow|po|contract)\b"
     r"|\b(document|documents|msa|sow|po|contract)\b.*\b(upload|daalo|dalo)\b",
     "Documents", "/sales/documents"),
    # invoices
    (r"\breminders?\b", "Payment Reminders", "/sales/invoices?reminders=1"),
    (r"\b(approve|reject)\w*\b", "AI Invoices To Approve", "/sales/invoices?tab=ai"),
    (r"\b(restore|unarchive)\w*\b", "Invoice Archive", "/sales/invoices?tab=archive"),
    (r"\b(estimate|quote|quotation)\b", "Create An Estimate", "/sales/estimates/new"),
    (r"\b(vendor|purchase|expense) bill\b", "Create A Bill", "/purchases/bills/new"),
    (r"\b(create|new|naya|nayi|banao|bana do|banana|make|add)\b.*\b(invoice|bill)\b"
     r"|\b(invoice|bill)\b.*\b(create|banao|bana do|banana|make)\b",
     "Create An Invoice", "/sales/invoices/new{customer}"),
    (r"\b(record|add|enter|daalo|dalo)\b.*\bpayments?\b|\bpayments?\b.*\b(record|daalo|dalo)\b|\bmark\b.*\bpaid\b",
     "Unpaid Invoices", "/sales/invoices?tab=unpaid"),
    (r"\b(send|bhejo|bhej do|email karo|mail karo)\b|\bmark\b.*\bsent\b", "Draft Invoices", "/sales/invoices?tab=draft"),
    (r"\b(add|create|new|naya)\b.*\b(customer|client)\b|\b(customer|client)\b.*\b(add|banao|jodo)\b",
     "New Customer", "/sales/customers?new=1"),
]]


# Asking chat to DO one of these (not "how"/"which"): answered with the button.
# Kept narrow (a doing word with what it's done to) so questions about data
# ("kaunse invoices bane", "mailbox connected hai?") never land here.
_DO_WORDS = r"(banao|bana do|bana de|banana hai|banani hai|banana|bnao|create|make)"
WRITE_REQUEST = re.compile(
    rf"\b(invoice|bill|estimate|quote|quotation)\b.*\b{_DO_WORDS}\b"
    r"|^(please |pls )?(create|make|new|naya|nayi|ek)\b.*\b(invoice|bill|estimate|quote|quotation)\b"
    r"|\b(connect|jodo|link|lagao)\b.*\b(mail|email|gmail|mailbox|inbox|yahoo|zoho)\b"
    r"|\b(mail|email|gmail|mailbox|inbox)\b.*\b(connect|jodo|link|lagao)\b"
    r"|\b(upload|daalo|dalo)\b.*\b(timesheets?|documents?|msa|sow|po|contract)\b"
    r"|\b(timesheets?|documents?|msa|sow|po|contract)\b.*\b(upload|daalo|dalo)\b"
)


def write_request(question: str) -> bool:
    return bool(WRITE_REQUEST.search((question or "").lower()))


def write_reply(question: str, customer_id=None, customer: str | None = None) -> dict | None:
    buttons = task_buttons(question, customer_id, customer)
    if not buttons:
        return None
    return {"text": "That's done in the app. Open it here:", "items": [], "buttons": buttons}


def task_buttons(question: str, customer_id=None, customer: str | None = None,
                 invoice: dict | None = None) -> list[dict]:
    """The place to do what was asked: that invoice / customer if one was
    named, then the page for the task. [] when nothing fits."""
    q = (question or "").lower()
    out: list[dict] = []
    if invoice:
        out.append(R.link_button(f"Open {invoice['number']}", f"/sales/invoices/{invoice['id']}"))
    for rx, label, href in _TASKS:
        if rx.search(q):
            if label == "Create An Invoice" and customer_id:
                out.append(R.link_button(f"Create An Invoice For {customer}" if customer else label,
                                         href.format(customer=f"?customer={customer_id}")))
            elif invoice and label in ("Unpaid Invoices", "Draft Invoices"):
                pass  # that invoice's page is where it's done
            else:
                out.append(R.link_button(label, href.format(customer="")))
            break
    if customer_id and customer and not any(b["href"].startswith("/sales/invoices/new") for b in out):
        out.append(R.link_button(f"Open {customer}", f"/sales/customers/{customer_id}"))
    return out


def add_buttons(reply: dict, buttons: list[dict]) -> dict:
    """Put these first on a reply, without repeating a link it already has."""
    have = {b.get("href") for b in reply.get("buttons") or [] if b.get("href")}
    new = [b for b in buttons if b["href"] not in have]
    seen: set[str] = set()
    new = [b for b in new if not (b["href"] in seen or seen.add(b["href"]))]
    reply["buttons"] = new + list(reply.get("buttons") or [])
    return reply
