"""Filing Documents-page uploads under the right customer (pure part)."""

from app.core.document_assign import CustomerKey, classify, email_domain

HI = {"bill_to.name": 0.95}
LO = {"bill_to.name": 0.5}
PCB = CustomerKey(id="c1", label="PCB Apps, LLC", names=["PCB Apps, LLC", "Accounts Payable"], domain="pentafourgroup.com")
KF = CustomerKey(id="c2", label="Kforce Inc.", names=["Kforce Inc."], domain=None)
OWN = ["Wellaar LLC"]


def v(bill_to=None, vendor=None, email=None, address=None):
    out = {}
    if bill_to or email or address:
        out["bill_to"] = {k: x for k, x in (("name", bill_to), ("email", email), ("address", address)) if x}
    if vendor:
        out["vendor"] = {"name": vendor}
    return out


def test_name_match_files_it():
    r = classify(v("PCB Apps LLC", "Wellaar LLC"), HI, "msa", [PCB, KF], OWN)
    assert (r["state"], r["suggestions"]) == ("assigned", ["c1"])


def test_unknown_but_sure_is_a_new_customer_with_details():
    r = classify(v("Rimini Street Inc.", "Wellaar LLC", "ap@riministreet.com", "1700 S Pavilion Center Dr"), HI, "po", [PCB, KF], OWN)
    assert r["state"] == "new_customer"
    assert r["new_customer"] == {"company": "Rimini Street Inc.", "name": "Accounts Payable",
                                 "email": "ap@riministreet.com", "phone": None, "billing_address": "1700 S Pavilion Center Dr"}


def test_unsure_name_waits():
    assert classify(v("Rimini Street"), LO, "po", [PCB], OWN)["state"] == "needs_input"


def test_email_domain_beats_unknown_name_but_not_free_mail():
    assert classify(v("Penta Four", email="x@pentafourgroup.com"), LO, "sow", [PCB], OWN)["suggestions"] == ["c1"]
    assert email_domain("someone@gmail.com") is None


def test_own_name_as_bill_to_is_never_filed_or_created():
    r = classify(v("Wellaar LLC", "PCB Apps, LLC"), HI, "sow", [PCB, KF], OWN)
    assert r["state"] == "needs_input" and r["suggestions"] == ["c1"] and r["new_customer"] is None


def test_two_matching_customers_wait_unless_email_decides():
    twin = CustomerKey(id="c3", label="PCB Apps LLC", names=["PCB Apps LLC"], domain="other.com")
    r = classify(v("PCB Apps LLC"), HI, "msa", [PCB, twin], OWN)
    assert r["state"] == "needs_input" and set(r["suggestions"]) == {"c1", "c3"}
    r = classify(v("PCB Apps LLC", email="ap@pentafourgroup.com"), HI, "msa", [PCB, twin], OWN)
    assert (r["state"], r["suggestions"]) == ("assigned", ["c1"])


def test_learned_alias_matches():
    pcb = CustomerKey(id="c1", label="PCB Apps, LLC", names=["PCB Apps, LLC", "Penta Four Solutions"])
    assert classify(v("Penta Four Solutions"), HI, "po", [pcb], OWN)["state"] == "assigned"


def test_timesheet_is_not_offered_as_a_new_customer():
    r = classify(v("Some New Client"), HI, "timesheet", [PCB], OWN)
    assert r["state"] == "needs_input" and r["new_customer"] is None and "Bill from Timesheets" in r["note"]


def test_nothing_found():
    r = classify({}, {}, "msa", [PCB], OWN)
    assert r["state"] == "needs_input" and r["suggestions"] == []


def test_near_names_are_only_suggestions():
    wipro = CustomerKey(id="w", label="Wipro Technologies", names=["Wipro Technologies"])
    r = classify(v("Wipro Infrastructure Technologies"), HI, "msa", [wipro], OWN)
    assert r["state"] == "needs_input" and r["suggestions"] == ["w"]
    acc = CustomerKey(id="a", label="Accenture Solutions Pvt Ltd", names=["Accenture Solutions Pvt Ltd"])
    assert classify(v("Accenture Federal Solutions"), HI, "po", [acc], OWN)["state"] == "needs_input"
    # legal suffixes and punctuation don't matter
    assert classify(v("Accenture Solutions Private Limited"), HI, "po", [acc], OWN)["state"] == "assigned"


def test_own_name_check_is_exact_too():
    r = classify(v("Ziventra Digital Technologies"), HI, "msa", [], ["Ziventra Technologies"])
    assert r["state"] == "new_customer"
    r = classify(v("Wellaar, Inc.", "PCB Apps, LLC"), HI, "msa", [PCB], OWN)
    assert r["state"] == "needs_input" and r["new_customer"] is None


def test_archived_customer_is_matched_but_never_filed_or_duplicated():
    gone = CustomerKey(id="c9", label="Rimini Street Inc.", names=["Rimini Street Inc."], domain="riministreet.com", archived=True)
    r = classify(v("Rimini Street Inc.", "Wellaar LLC"), HI, "po", [PCB, gone], OWN)
    assert r["state"] == "archived" and r["suggestions"] == ["c9"] and r["new_customer"] is None
    assert r["archived"] == {"id": "c9", "name": "Rimini Street Inc."} and "_name" not in r and "swapped" not in r
    r = classify(v("RS Holdings", email="ap@riministreet.com"), HI, "po", [PCB, gone], OWN)
    assert r["state"] == "archived"
    # a live customer with the same name wins
    live = CustomerKey(id="c8", label="Rimini Street Inc.", names=["Rimini Street Inc."])
    assert classify(v("Rimini Street Inc."), HI, "po", [live, gone], OWN)["suggestions"] == ["c8"]
    # no archived customers: unchanged
    r = classify(v("PCB Apps LLC", "Wellaar LLC"), HI, "msa", [PCB, KF], OWN)
    assert r["state"] == "assigned" and "_name" not in r
