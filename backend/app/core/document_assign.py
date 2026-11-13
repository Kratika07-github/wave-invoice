"""File an MSA / SOW / PO uploaded on the Documents page under its customer.

A contract names two companies: the vendor (us) and the customer who pays
(the "bill to"). After extraction:

  - the bill-to matches exactly one customer (name, a name learned earlier,
    or the email domain)            -> filed there               "assigned"
  - it matches none, and the AI is sure of the name -> offer to create it
                                                                 "new_customer"
  - anything unclear (several matches, unsure name, the bill-to is
    our own name, no bill-to)       -> the user picks            "needs_input"

Nothing is guessed: unclear documents wait for the user.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.core.document_extract import REVIEW_THRESHOLD
from app.core.invoice_fill import names_match

if TYPE_CHECKING:  # the matching itself (classify) needs no database
    from sqlalchemy.orm import Session

    from app.models.business import Business
    from app.models.customer import Customer
    from app.models.customer_document import CustomerDocument

FREE_MAIL = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com", "live.com", "msn.com",
    "icloud.com", "me.com", "aol.com", "proton.me", "protonmail.com", "rediffmail.com", "zoho.com", "gmx.com",
}
MAX_ALIASES = 20
MAX_DOCUMENTS_PER_CUSTOMER = 200  # same cap as the customer's Documents tab

# Words that don't tell two companies apart.
_COMPANY_NOISE = {"inc", "incorporated", "llc", "llp", "lp", "ltd", "limited", "pvt", "private", "corp", "corporation",
                  "co", "company", "plc", "gmbh", "the", "and", "of"}


def company_key(name: str | None) -> frozenset[str]:
    """Words of a company name, ignoring case, punctuation and legal suffixes:
    "PCB Apps, LLC" == "pcb apps llc" == "Apps PCB Inc." but not "PCB Apps Global"."""
    import re

    words = re.sub(r"[^a-z0-9&]+", " ", str(name or "").lower()).split()
    return frozenset(w for w in words if w not in _COMPANY_NOISE)


def same_company(a: str | None, b: str | None) -> bool:
    ka, kb = company_key(a), company_key(b)
    return bool(ka) and ka == kb


@dataclass
class CustomerKey:
    id: str
    label: str
    names: list[str] = field(default_factory=list)
    domain: str | None = None
    archived: bool = False  # hidden from lists; a document for it asks before filing


def email_domain(email: str | None) -> str | None:
    if not email or "@" not in str(email):
        return None
    d = str(email).rsplit("@", 1)[1].strip().lower().rstrip(".>")
    return None if not d or d in FREE_MAIL else d


def own_names(business: Business) -> list[str]:
    return [n for n in [business.name, *(business.other_names or [])] if n and str(n).strip()]


def customer_keys(customers: list[Customer]) -> list[CustomerKey]:
    return [
        CustomerKey(
            id=str(c.id),
            label=c.company or c.name,
            names=[n for n in (c.company, c.name, *(c.aliases or [])) if n],
            domain=email_domain(c.email),
            archived=getattr(c, "archived_at", None) is not None,
        )
        for c in customers
    ]


def _get(values: dict, path: str):
    node = values
    for part in path.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def classify(values: dict, confidence: dict, doc_type: str, customers: list[CustomerKey], own: list[str]) -> dict:
    """Where this document belongs. Pure: no database.
    An archived customer is never filed into automatically and never gets a
    "new customer" twin: a document for it waits with state "archived" (the
    user restores it, or saves the document there as it is)."""
    live = [c for c in customers if not c.archived]
    result = _classify(values, confidence, doc_type, live, own)
    archived = [c for c in customers if c.archived]
    name, swapped = result.pop("_name", None), result.pop("swapped", False)
    if result["state"] == "assigned" or not archived or swapped:
        return result
    domain = email_domain(_get(values, "bill_to.email") or _get(values, "invoicing.send_to_email"))
    by_name = [c for c in archived if name and any(same_company(name, n) for n in c.names)]
    by_mail = [c for c in archived if domain and c.domain == domain] if doc_type != "timesheet" else []
    hit = by_name if len(by_name) == 1 else (by_mail if not by_name and len(by_mail) == 1 else [])
    if hit:
        c = hit[0]
        result.update(state="archived", reason=f"This is for {c.label}, which is archived.", suggestions=[c.id],
                      new_customer=None, archived={"id": c.id, "name": c.label})
    return result


def _classify(values: dict, confidence: dict, doc_type: str, customers: list[CustomerKey], own: list[str]) -> dict:
    bill_to = _get(values, "bill_to.name")
    vendor = _get(values, "vendor.name")
    email = _get(values, "bill_to.email") or _get(values, "invoicing.send_to_email")
    address = _get(values, "bill_to.address")
    phone = _get(values, "bill_to.phone")
    contact = _get(values, "bill_to.contact_name")
    sure = float(confidence.get("bill_to.name", 0)) >= REVIEW_THRESHOLD

    def is_own(name) -> bool:
        return bool(name) and any(same_company(str(name), o) for o in own)

    out: dict = {"bill_to": str(bill_to) if bill_to else None, "suggestions": [], "new_customer": None}
    name = str(bill_to) if bill_to else None
    swapped = False
    if name and is_own(name):
        # The AI read us as the customer: the other party is the likely one.
        swapped = True
        name = str(vendor) if vendor and not is_own(vendor) else None

    # Filed automatically only on the same name (or a name learned before);
    # a near match ("Wipro Infrastructure Technologies" vs "Wipro
    # Technologies") is only a suggestion.
    by_name = [c.id for c in customers if name and any(same_company(name, n) for n in c.names)]
    near = [c.id for c in customers if name and c.id not in by_name and any(names_match(name, n) for n in c.names)]
    domain = email_domain(email)
    by_mail = [c.id for c in customers if domain and c.domain == domain]

    def done(state: str, reason: str, suggestions: list[str] | None = None) -> dict:
        out.update(state=state, reason=reason, suggestions=suggestions or [], _name=name, swapped=swapped)
        return out

    timesheet = doc_type == "timesheet"
    if timesheet:
        # Still filed if it clearly matches, but timesheets belong on Bill from Timesheets.
        out["note"] = "This looks like a timesheet. Upload timesheets on Bill from Timesheets."

    if swapped:
        return done("needs_input", "The document names your own company as the customer. Pick the right customer.", by_name or by_mail)
    if len(by_name) == 1:
        return done("assigned", f'Bills "{name}"', by_name)
    if len(by_name) > 1:
        both = [c for c in by_name if c in by_mail]
        if len(both) == 1:
            return done("assigned", f'Bills "{name}" ({domain})', both)
        return done("needs_input", f'"{name}" matches more than one customer.', by_name)
    if len(by_mail) == 1 and not timesheet:
        return done("assigned", f"Invoices go to an {domain} email address", by_mail)
    if near:
        return done("needs_input", f'"{name}" is close to an existing customer\'s name. Is it the same company?',
                    near + [c for c in by_mail if c not in near])
    if name and not timesheet:
        out["new_customer"] = {
            "company": name[:255],
            "name": str(contact)[:255] if contact else "Accounts Payable",
            "email": str(email)[:255] if email else None,
            "phone": str(phone)[:50] if phone else None,
            "billing_address": str(address)[:500] if address else None,
        }
        if sure:
            return done("new_customer", f'"{name}" isn\'t one of your customers yet.')
        return done("needs_input", f'The customer looks like "{name}", but the AI isn\'t sure.', by_mail)
    if timesheet:
        return done("needs_input", out["note"], by_mail)
    return done("needs_input", "Couldn't find who this document bills.", by_mail)


def assign_inbox_document(db: Session, doc: CustomerDocument) -> None:
    """Run after extraction for a Documents-page upload that has no customer yet."""
    from app.models.business import Business
    from app.models.customer import Customer
    if doc.customer_id is not None:
        return
    business = db.get(Business, doc.business_id)
    customers = db.query(Customer).filter(Customer.business_id == doc.business_id).all()
    result = classify(doc.extracted_data or {}, doc.field_confidence or {}, doc.doc_type,
                      customer_keys(customers), own_names(business) if business else [])
    if result["state"] == "assigned":
        from app.models.customer_document import CustomerDocument

        target = uuid.UUID(result["suggestions"][0])
        count = db.query(CustomerDocument).filter(CustomerDocument.customer_id == target).count()
        if count >= MAX_DOCUMENTS_PER_CUSTOMER:
            result.update(state="needs_input",
                          reason=f"This customer already has {MAX_DOCUMENTS_PER_CUSTOMER} documents. Delete some first.")
        else:
            doc.customer_id = target
    doc.assignment = result


def customer_name_in(doc: CustomerDocument, own: list[str]) -> str | None:
    """The customer's name as this document writes it: the bill-to, or the
    vendor when the AI read us as the bill-to. None if it's one of ours."""
    values = doc.extracted_data or {}
    bill_to = _get(values, "bill_to.name") or (doc.assignment or {}).get("bill_to")
    vendor = _get(values, "vendor.name")
    for name in (bill_to, vendor):
        if name and not any(same_company(str(name), o) for o in own):
            return str(name)
    return None


def is_own_name(name: str | None, own: list[str]) -> bool:
    return bool(name) and any(same_company(name, o) for o in own)


def learn_alias(customer: Customer, name: str | None, own: list[str] | None = None) -> None:
    """Remember another name this customer appears under (never one of ours)."""
    if not name or not str(name).strip() or is_own_name(str(name), own or []):
        return
    name = str(name).strip()[:255]
    known = [n for n in (customer.company, customer.name, *(customer.aliases or [])) if n]
    if any(same_company(name, k) for k in known):
        return
    customer.aliases = [*(customer.aliases or []), name][-MAX_ALIASES:]


def refile_waiting(db: Session, business_id: uuid.UUID) -> int:
    """Try again for every Documents-page upload still waiting for a customer
    (after a customer was created or the company names changed)."""
    from app.models.customer_document import CustomerDocument
    waiting = (
        db.query(CustomerDocument)
        .filter(
            CustomerDocument.business_id == business_id,
            CustomerDocument.upload_source == "inbox",
            CustomerDocument.customer_id.is_(None),
            CustomerDocument.status == "extracted",
        )
        .all()
    )
    filed = 0
    for d in waiting:
        if (d.assignment or {}).get("unfiled"):
            continue  # the user took it out of a customer on purpose
        assign_inbox_document(db, d)
        filed += d.customer_id is not None
    return filed
