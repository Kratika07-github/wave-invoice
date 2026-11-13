"""New Customer -> "Fill from documents": the customer's details from one or
more of their documents (MSA / PO / SOW ...), for the user to check and save.

Each field comes from the document best placed to say it:
  company          MSA (legal name) > PO > SOW > other
  billing address  PO (where invoices go) > MSA > SOW > other
  email            "send invoices to" (any) > bill-to email: PO > MSA > SOW
  phone, contact   PO > MSA > SOW > other
A field gets a warning (shown yellow) when the AI wasn't sure, when documents
disagree, or when something looks wrong (our own company, a consultant's name,
only the end client named). Pure functions: no database.
"""

from __future__ import annotations

import re

from app.core.document_assign import CustomerKey, email_domain, same_company
from app.core.document_extract import REVIEW_THRESHOLD
from app.core.invoice_fill import names_match

TYPE_LABEL = {"msa": "MSA", "po": "PO", "sow": "SOW", "rate_card": "Rate card", "timesheet": "Timesheet", "other": "Document"}
ORDER = {
    "company": ("msa", "po", "sow", "rate_card", "other"),
    "billing_address": ("po", "msa", "sow", "rate_card", "other"),
    "email": ("po", "msa", "sow", "rate_card", "other"),
    "phone": ("po", "msa", "sow", "rate_card", "other"),
    "name": ("po", "msa", "sow", "rate_card", "other"),
}


def _get(values: dict, path: str):
    node = values
    for part in path.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def _sure(doc: dict, path: str) -> bool:
    return float((doc.get("confidence") or {}).get(path, 0)) >= REVIEW_THRESHOLD


def _label(doc: dict) -> str:
    return TYPE_LABEL.get(doc.get("doc_type") or "other", "Document")


def _ranked(docs: list[dict], field: str) -> list[dict]:
    order = ORDER[field]
    return sorted(docs, key=lambda d: order.index(d.get("doc_type")) if d.get("doc_type") in order else len(order))


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def looks_like_person(name: str | None, consultants: list[str]) -> bool:
    """One of the consultants / candidates named on the documents (never a customer)."""
    return bool(name) and any(names_match(str(name), c) for c in consultants if c)


def build(docs: list[dict], own: list[str], customers: list[CustomerKey]) -> dict:
    """docs: [{id, filename, doc_type, values, confidence}] (read ones only).
    Returns the form (value + source + warning per field), the companies to
    choose between, an existing customer it matches, and what else was found."""
    def is_own(name) -> bool:
        return bool(name) and any(same_company(str(name), o) for o in own)

    consultants = [str(_get(r, "name")) for d in docs for r in (d["values"].get("resources") or [])
                   if isinstance(r, dict) and _get(r, "name")]
    consultants += [str(_get(t, "name")) for d in docs for t in (d["values"].get("timesheets") or [])
                    if isinstance(t, dict) and _get(t, "name")]

    fields: dict[str, dict] = {k: {"value": None, "source": None, "warning": None}
                               for k in ("company", "name", "email", "phone", "billing_address")}

    def put(key: str, value, doc: dict, path: str, note: str | None = None) -> None:
        fields[key] = {"value": str(value).strip()[:500 if key == "billing_address" else 255], "source": f"{_label(doc)}"
                       + (f" ({note})" if note else ""), "source_file": doc["filename"],
                       "warning": None if _sure(doc, path) else "The AI wasn't sure about this. Check it."}

    # ---- company (who gets the invoice)
    names = [(d, str(n)) for d in _ranked(docs, "company") if (n := _get(d["values"], "bill_to.name")) and not is_own(n)]
    own_named = [d for d in docs if is_own(_get(d["values"], "bill_to.name"))]
    end_clients = []
    for d in docs:
        for r in d["values"].get("resources") or []:
            ec = _get(r, "end_client") if isinstance(r, dict) else None
            if ec and not is_own(ec) and not any(same_company(str(ec), e) for e in end_clients):
                end_clients.append(str(ec))
    choices: list[dict] = []
    if names:
        d, n = names[0]
        put("company", n, d, "bill_to.name")
        others = [o for _, o in names[1:] if not same_company(o, n)]
        if others:
            fields["company"]["warning"] = f'Another document names "{others[0]}". Check which company you invoice.'
        if looks_like_person(n, consultants):
            fields["company"]["warning"] = "This looks like a consultant, not a company. Enter the company you invoice."
        ends = [e for e in end_clients if not same_company(e, n)]
        if ends:
            sent_po = any(x.get("doc_type") == "po" and same_company(str(_get(x["values"], "bill_to.name") or ""), n) for x in docs)
            role = "sent the PO (bill-to)" if sent_po else "the client in your documents (bill-to)"
            choices = [{"company": n, "role": role, "default": True},
                       *({"company": e, "role": "end client (where the consultant works)", "default": False} for e in ends[:2])]
    elif end_clients:
        fields["company"]["warning"] = (f'The documents only name the end client ("{end_clients[0]}"), not who pays the invoices. '
                                        "Enter the company you invoice.")
        choices = [{"company": e, "role": "end client (where the consultant works)", "default": False} for e in end_clients[:2]]
    elif own_named:
        fields["company"]["warning"] = "The documents name your own company as the customer. Enter the company you invoice."
    else:
        fields["company"]["warning"] = "Couldn't find who the documents bill. Enter the company."
    company = fields["company"]["value"]

    # the other fields: only from documents that bill this company
    def same_party(d: dict) -> bool:
        n = _get(d["values"], "bill_to.name")
        return not company or not n or same_company(str(n), company)

    parties = [d for d in docs if same_party(d)]

    # ---- email: "send invoices to" first
    for d in _ranked(parties, "email"):
        if (e := _get(d["values"], "invoicing.send_to_email")):
            put("email", e, d, "invoicing.send_to_email", "“Send invoices to”")
            break
    else:
        for d in _ranked(parties, "email"):
            if (e := _get(d["values"], "bill_to.email")):
                put("email", e, d, "bill_to.email")
                break
    for key, path in (("phone", "bill_to.phone"), ("name", "bill_to.contact_name"), ("billing_address", "bill_to.address")):
        found = [(d, v) for d in _ranked(parties, key) if (v := _get(d["values"], path))]
        if found:
            d, v = found[0]
            put(key, v, d, path)
            diff = [(o, w) for o, w in found[1:] if _norm(w) != _norm(v)]
            if key == "billing_address" and diff:
                o, w = diff[0]
                short = re.sub(r"\s+", " ", str(w)).strip()[:80]
                fields[key]["warning"] = (f"The {_label(o)} has a different address ({short}). "
                                          f"The {_label(d)}'s is used: change it if needed.")
            if key == "name" and looks_like_person(v, consultants):
                fields[key]["warning"] = "This is a consultant on the documents, not the billing contact."
    if not fields["name"]["value"] and company:
        fields["name"] = {"value": "Accounts Payable", "source": None, "warning": None}

    # ---- already a customer?
    existing = None
    if company:
        dom = email_domain(fields["email"]["value"])
        for c in customers:
            if any(same_company(company, n) for n in c.names) or (dom and c.domain == dom):
                existing = {"id": c.id, "name": c.label, "archived": c.archived}
                break

    # ---- also found (used later on invoices)
    def first(path: str):
        for d in _ranked(parties, "email"):
            if (v := _get(d["values"], path)) is not None:
                return v
        return None

    people = []
    for d in parties:
        for r in d["values"].get("resources") or []:
            if isinstance(r, dict) and _get(r, "name") and not any(names_match(str(_get(r, "name")), p["name"]) for p in people):
                people.append({"name": str(_get(r, "name")), "rate": _get(r, "rate"), "unit": _get(r, "rate_unit")})
    also = {"payment_terms_days": first("payment_terms_days"), "currency": first("currency"), "po_number": first("po_number"),
            "consultants": people[:6], "more_consultants": max(0, len(people) - 6), "end_client": end_clients[0] if end_clients else None}

    review = sum(1 for f in fields.values() if f.get("warning"))
    return {"fields": fields, "choices": choices, "existing": existing, "also_found": also, "review_count": review}
