"""Matching month-end timesheets to customers."""

from datetime import datetime, timezone

from app.core.billing_match import consultant_names, match_customer
from app.core.invoice_fill import SourceDoc


def po(name, *people):
    return SourceDoc(id=name, doc_type="po", uploaded_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
                     values={"resources": [{"name": p} for p in people]}, confidence={})


CUSTOMERS = {"softcom": ["Softcom Systems, Inc.", "Venkat"], "abc": ["ABC Technologies Pvt Ltd", "Rahul Mehta"]}
DOCS = {"softcom": [po("s", "Syed Muhammad Asim", "Priya Nair")], "abc": [po("a", "Rahul Verma", "Amit Shah")]}


def ts(*names, bill_to=None):
    v = {"timesheets": [{"name": n} for n in names]}
    if bill_to:
        v["bill_to"] = {"name": bill_to}
    return v


def test_matched_by_consultant():
    assert match_customer(ts("Syed M. Asim"), CUSTOMERS, DOCS) == ("softcom", ["softcom"])
    assert match_customer(ts("Rahul Verma", "Amit Shah"), CUSTOMERS, DOCS)[0] == "abc"


def test_unknown_consultant_falls_back_to_company_name():
    assert match_customer(ts("Neha Gupta", bill_to="SOFTCOM SYSTEMS INC"), CUSTOMERS, DOCS)[0] == "softcom"
    assert match_customer(ts("Neha Gupta"), CUSTOMERS, DOCS) == (None, [])


def test_consultant_at_two_customers_needs_company_or_user():
    docs = {**DOCS, "abc": DOCS["abc"] + [po("a2", "Priya Nair")]}
    chosen, candidates = match_customer(ts("Priya Nair"), CUSTOMERS, docs)
    assert chosen is None and sorted(candidates) == ["abc", "softcom"]
    assert match_customer(ts("Priya Nair", bill_to="ABC Technologies"), CUSTOMERS, docs)[0] == "abc"


def test_names_deduplicated():
    assert consultant_names({"timesheets": [{"name": "Syed M. Asim"}], "resources": [{"name": "Syed Muhammad Asim"}]}) == ["Syed M. Asim"]
