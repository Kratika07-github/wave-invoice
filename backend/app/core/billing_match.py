"""Which customer does a timesheet belong to?

Month-end timesheets are uploaded without picking a customer. Each one is
matched by the consultant names in it: whoever has those consultants in their
PO / SOW (already uploaded on the customer's Documents tab) is the customer.
A company name on the timesheet (bill-to / client) breaks ties.

Pure functions; the database side lives in app/api/billing_runs.py.
"""

from __future__ import annotations

from app.core.invoice_fill import SourceDoc, names_match


def consultant_names(values: dict) -> list[str]:
    names: list[str] = []
    for key in ("timesheets", "resources"):
        for row in values.get(key) or []:
            n = row.get("name") if isinstance(row, dict) else None
            if n and not any(names_match(n, x) for x in names):
                names.append(str(n))
    return names


def company_names(values: dict) -> list[str]:
    out = []
    bill_to = (values.get("bill_to") or {}).get("name")
    if bill_to:
        out.append(str(bill_to))
    for row in values.get("resources") or []:
        if isinstance(row, dict) and row.get("end_client"):
            out.append(str(row["end_client"]))
    return out


def match_customer(
    values: dict,
    customers: dict[str, list[str]],
    docs_by_customer: dict[str, list[SourceDoc]],
) -> tuple[str | None, list[str]]:
    """(the customer id if exactly one fits, every candidate id).

    customers: id -> names to compare with (company, contact name)
    docs_by_customer: id -> that customer's extracted documents (not timesheets)
    """
    people = consultant_names(values)
    by_people = []
    for cid, docs in docs_by_customer.items():
        known = [r.get("name") for d in docs for r in (d.values.get("resources") or []) if isinstance(r, dict) and r.get("name")]
        if any(names_match(p, k) for p in people for k in known):
            by_people.append(cid)

    companies = company_names(values)
    by_company = [cid for cid, names in customers.items() if any(names_match(c, n) for c in companies for n in names if n)]

    if len(by_people) == 1:
        return by_people[0], by_people
    if len(by_people) > 1:
        both = [c for c in by_people if c in by_company]
        return (both[0] if len(both) == 1 else None), by_people
    if len(by_company) == 1:
        return by_company[0], by_company
    return None, by_company
