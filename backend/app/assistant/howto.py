"""Which guide a "how do I…" / "I want to…" about an app task means.

The fuzzy guide matcher (matcher.score_help) is good for open questions, but
short task wordings ("delete customer", "edit INV-0003", "payment galat ho
gaya") need a firmer rule: a verb + what it's done to. These rules run first;
the fuzzy matcher is the fallback.

Follow-ups after a guide: "aur delete kaise kare?" right after "Add a customer"
means deleting a customer, so the guide's area ("customer") is added to a short
follow-up before the rules run again.
"""

from __future__ import annotations

import re

V_DEL = r"(delete|deleting|remove|removing|hatao|hata do|hatana|hatani|hatane|hatau|hataun|hataye|hataiye|mitao|mita do|mitau|undo|reverse|nikalo|nikal do)"
V_EDIT = (r"(edit|editing|change|changing|update|updating|modify|correct|fix|badal|badlo|badalna|badalni|badle|sudhar|sudharna|"
          r"theek kar|thik kar|galat)")
V_ADD = r"(add|adding|create|creating|new|naya|nayi|banao|banana|banaye|banau|bana do|jodo|jodna|jode)"
CUST = r"(customers?|clients?|grahak)"
INV = r"(invoices?|bills?|invoiceref)"
PAY = r"(payments?(?! terms?| term| due| status| received| aaya| aya| kab)|paisa entry|payment entry)"

# (guide slug, rule). Order matters: the first rule that matches wins.
TASKS: list[tuple[str, re.Pattern]] = [(slug, re.compile(rx)) for slug, rx in [
    ("delete-payment", rf"\b{V_DEL}\b.*\b{PAY}\b|\b{PAY}\b.*\b({V_DEL}|galat|wrong|mistake|galti)\b"
                       rf"|\b(galat|wrong|galti|mistake|mistakenly|accidentally|by mistake)\b.*\b{PAY}\b"),
    ("payment-reminders", r"\breminders?\b"),
    ("customer-delete", rf"\b{V_DEL}\b.*\b{CUST}\b|\b{CUST}\b.*\b{V_DEL}\b"
                        rf"|\b(archive\w*|unarchive\w*|inactive|restore\w*)\b.*\b{CUST}\b|\b{CUST}\b.*\b(archive\w*|unarchive\w*|inactive|restore\w*)\b"),
    ("customer-edit", rf"\b{V_EDIT}\w*\b.*\b{CUST}\b|\b{CUST}\b.*\b{V_EDIT}\w*\b"),
    ("customer-add", rf"\b{V_ADD}\b.*\b{CUST}\b|\b{CUST}\b.*\b{V_ADD}\b"),
    ("invoice-duplicate", rf"\b(duplicate|duplicating|clone)\b|\bcopy\b.*\b{INV}\b(?!.*\b(send|bhejo|bhej|pdf|mail|email|download)\b)"
                          rf"|\b{INV} ki copy (bana|banao|banani|banana)|\bsame invoice dobara\b"),
    ("cancel-invoice", rf"\b(cancel|cancell?ed|cancell?ing|void)\b.*\b{INV}\b|\b{INV}\b.*\b(cancel|cancell?ed|void)\b"
                       r"|\bcancel\w* (karne|karu|karun|kare)\b|\bcancel vs\b"
                       r"|\bcancel\w*\b.*\b(delete|archive)\w*\b|\b(delete|archive)\w*\b.*\bcancel\w*\b"
                       r"|\bvoid\w*\b|\b(galat|wrong)\b.*\bwapas\b.*\b(lena|leni|le lo|lu|lun|loon)\b"
                       rf"|\bsent\b.*\b{V_DEL}\b|\b{V_DEL}\b.*\bsent\b"),
    ("mark-sent", r"\bmark\w*\b.*\bsent\b|\bsent\b.*\bmark\b|\b(draft se sent|sent status|sent kaise)\b|\bstatus (kaise )?(badle|badlu|change)\b"),
    ("send-invoice", rf"^(?!.*\breminders?\b).*(\b(send|sending|bhej\w*|share|email karu|mail karu)\b.*\b{INV}\b|\b{INV}\b.*\b(send|bhej\w*|share|email|mail)\b)"),
    ("invoice-edit", rf"\b{V_EDIT}\w*\b.*\b{INV}\b|\b{INV}\b.*\b{V_EDIT}\w*\b|\b(add|jodo) (a )?(line|item|row)\b"),
    ("record-payment", rf"\b(record|add|enter|daalo|dalo|entry)\b.*\b{PAY}\b|\b{PAY}\b.*\b(record|add|entry|daalna|dalna)\b"),
    ("archive", rf"\b{V_DEL}\b.*\b{INV}\b|\b{INV}\b.*\b{V_DEL}\b|\brestore\b"),
]]

# a guide's area: what a bare follow-up after it is about
AREA = {"customer-add": "customer", "customer-edit": "customer", "customer-delete": "customer",
        "customer-documents": "customer", "billing-details": "customer",
        "invoice-edit": "invoice", "invoice-duplicate": "invoice", "mark-sent": "invoice", "cancel-invoice": "invoice",
        "archive": "invoice", "create-invoice": "invoice", "invoice-status": "invoice", "invoice-from-documents": "invoice",
        "approve": "invoice", "reject": "invoice", "record-payment": "payment", "delete-payment": "payment",
        "send-invoice": "invoice", "payment-reminders": "invoice"}

# guides for tasks chat can't do itself: asked as a request ("delete customer softcom"), the guide is the answer
GUIDE_ONLY = {"customer-delete", "customer-edit", "invoice-edit", "invoice-duplicate", "delete-payment", "cancel-invoice"}

# asking about data ("which invoices were changed?"), not how to do a task
_QUESTION = re.compile(r"\b(which|kaunse|kaunsi|konse|konsi|kitne|kitni|how many|list|show|dikhao|kab|when|did|was|were|hua|hui|kya hua)\b")

_FOLLOW = re.compile(r"^(aur|and|or|what about|how about|toh|to|phir|also|then|uske baad|iske baad)\b")


def _plain(text: str) -> str:
    t = (text or "").lower().replace("’", "'")
    t = re.sub(r"\binv[\s#:-]*\d+\b|#\s?\d+\b", " invoiceref ", t)
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']+", " ", t)).strip()


def task_guide(text: str, slotted: str | None = None) -> str | None:
    """The guide a task wording asks about, or None. `slotted`: the question with
    <customer> / <invoice> placeholders, so "edit softcom details" counts as a customer."""
    t = _plain(text)
    if slotted:
        t += " " + _plain(slotted.replace("<customer>", "customer").replace("<invoice>", "invoiceref"))
    about_invoice = bool(re.search(rf"\b{INV}\b", t))
    for slug, rx in TASKS:
        if slug.startswith("customer-") and about_invoice:
            continue  # "delete invoice of softcom": the invoice, not the customer
        if slug == "invoice-edit" and re.search(r"\bstatus\b", t):
            continue  # "change the status of INV-0004 to draft": not editing the invoice
        if rx.search(t):
            return slug
    return None


# "can I…", "kya main … sakta hu", "what happens if…", "kya fark hai": asking how something works
_ASKS_HOW = re.compile(r"\b(can i|can we|could i|can it|sakta|sakti|sakte|possible|allowed|what happens|kya hoga|kya hota|"
                       r"fark|farak|difference|vs|versus|kahan|kaha|where|when will|kab (ja|aa|jaa|bhej)\w*)\b")


def asks_how(text: str) -> bool:
    return bool(_ASKS_HOW.search(_plain(text)))


def is_data_question(text: str) -> bool:
    t = _plain(text)
    # "cancelled invoices", "void invoices of softcom": a list, not "how do I void"
    return bool(_QUESTION.search(t) or re.search(rf"\b(cancell?ed|voided|void) {INV}\b", t))


def follow_up_guide(text: str, last_guide: str | None) -> str | None:
    """After a guide: a short follow-up ("aur delete?", "and edit kaise kare") about the same area."""
    area = AREA.get(last_guide or "")
    t = _plain(text)
    if not area or len(t.split()) > 6 or not (_FOLLOW.search(t) or len(t.split()) <= 3):
        return None
    if re.search(rf"\b{CUST}\b|\b{INV}\b|\b{PAY}\b", t):  # it names what it's about: no need to borrow
        return None
    slug = task_guide(f"{t} {area}")
    return slug if slug and slug != last_guide else None
