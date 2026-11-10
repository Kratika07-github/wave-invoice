"""Page context (Phase 4 of the chatbot): the chat knows which page is open.

The app sends the page's path with every message ("/sales/invoices/<id>",
"/sales/customers/<id>"). When the person opens a new page, the invoice or
customer on it becomes what the chat is "talking about", so on an invoice page
"isko approve karo", "iski pdf", "ye kab due hai" mean that invoice, and on a
customer page "is customer ke invoices" means that customer. Once the chat moves
on to another invoice ("INV-0003 dikhao"), that one wins until the page changes.

Ids from the path are always looked up inside the signed-in business, so a
made-up path can't reach anyone else's data. Nothing is shown on screen.
"""

from __future__ import annotations

import re
import uuid

from sqlalchemy.orm import Session

from app.assistant import data as D
from app.models.business import Business
from app.models.invoice import Invoice

# kept in the chat state (survive every answer)
KEYS = ("page", "page_invoice", "page_customer_id", "page_customer")
_UUID = r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
_INVOICE = re.compile(rf"^/sales/invoices/{_UUID}(?:/edit)?/?$")
_CUSTOMER = re.compile(rf"^/sales/customers/{_UUID}/?$")

# "ye invoice", "this bill", "isko", "iski pdf", "ye kab due hai"
THIS = re.compile(r"\b(this|ye|yeh|is|iss|current) (invoice|bill)\b|\b(isko|iska|iski|iske|isme|isse|issko|isska|isski|isske)\b"
                  r"|\bthis one\b|^(ye|yeh|this|it)\b(?! (month|mahine|mahina|week|hafte|hafta|year|saal|quarter|fy))")
_MANY = re.compile(r"\b(invoices|bills|sab|sabhi|all|list)\b")  # about many invoices, not the one on the page
_ALL = re.compile(r"\b(all|sab|sabhi|saari|saare|sare|sari|every|bulk)\b")


def _invoice_number(db: Session, business: Business, inv_id: str) -> str | None:
    row = (db.query(Invoice.invoice_number)
           .filter(Invoice.business_id == business.id, Invoice.id == uuid.UUID(inv_id))
           .execution_options(include_archived=True).first())
    return row[0] if row else None


def apply(db: Session, business: Business, state: dict, path: str | None) -> dict:
    """The chat state with the open page's invoice / customer in it (changes only when the page changes)."""
    if path is None:  # an older app that doesn't send the page: nothing changes
        return state
    path = path.split("?")[0].split("#")[0][:200]
    if state.get("page") == path:
        return state
    st = dict(state)
    # leaving a page: forget what only that page put in the chat's memory
    if st.get("page_invoice") and st.get("invoice") == st["page_invoice"]:
        st.pop("invoice", None)
    if st.get("page_customer_id") and st.get("customer_id") == st["page_customer_id"]:
        st.pop("customer_id", None)
        st.pop("customer", None)
    for k in KEYS:
        st.pop(k, None)
    st["page"] = path
    m = _INVOICE.match(path)
    if m:
        number = _invoice_number(db, business, m.group(1))
        if number:
            st["page_invoice"] = st["invoice"] = number
        return st
    m = _CUSTOMER.match(path)
    if m:
        cid = uuid.UUID(m.group(1))
        name = D.customer_names(db, business.id).get(cid)
        if name:
            st["page_customer_id"] = st["customer_id"] = str(cid)
            st["page_customer"] = st["customer"] = name
    return st


def keep(old: dict, new: dict) -> dict:
    """Carry the page keys over into the state an answer returns."""
    out = dict(new or {})
    for k in KEYS:
        if k in old and k not in out:
            out[k] = old[k]
    return out


def on_open_invoice(state: dict) -> str | None:
    """The invoice on the open page, while the chat is still about it."""
    inv = state.get("page_invoice")
    return inv if inv and state.get("invoice") == inv else None


THIS_CUSTOMER = re.compile(r"\b(this|is|iss|ye|yeh|current|in|inn) (customer|client|company)\b")


def on_open_customer(state: dict) -> tuple[str, str] | None:
    """(id, name) of the customer on the open page, while the chat is still about them."""
    cid = state.get("page_customer_id")
    return (cid, state.get("page_customer")) if cid and state.get("customer_id") == cid else None


def means_this_invoice(text: str) -> bool:
    t = (text or "").lower()
    return bool(THIS.search(t)) and not _MANY.search(t)


def wants_all(text: str) -> bool:
    return bool(_ALL.search((text or "").lower()))
