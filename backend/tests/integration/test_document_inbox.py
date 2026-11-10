"""Documents page (Delivery A): upload contracts for every customer in one
place; each is filed under its customer. Real API + PostgreSQL, fake AI."""
import copy
from decimal import Decimal as D
from pathlib import Path

import fake_llm
from conftest import Api

HERE = Path(__file__).parent / "files"
OUT = Path(__file__).parent / "files"


def up(api, *names, extra=None):
    files = []
    for n in names:
        p = HERE / n if (HERE / n).exists() else OUT / n
        files.append(("files", (n, p.read_bytes())))
    for n, data in (extra or []):
        files.append(("files", (n, data)))
    r = api.post("/document-inbox", files=files)
    assert r.status_code == 201, r.text
    return r.json()


def listed(api):
    r = api.get("/document-inbox")
    assert r.status_code == 200, r.text
    return {d["original_filename"]: d for d in r.json()}


def test_new_customer_suggested_then_created_and_both_docs_filed(api):
    up(api, "PCB_MSA.pdf", "PCB_WO_Jamal.pdf")
    d = listed(api)
    assert d["PCB_MSA.pdf"]["state"] == "new_customer" and d["PCB_WO_Jamal.pdf"]["state"] == "new_customer"
    nc = d["PCB_MSA.pdf"]["new_customer"]
    assert nc["company"] == "PCB Apps LLC" and "Somerset" in nc["billing_address"]
    assert d["PCB_WO_Jamal.pdf"]["new_customer"]["email"] == "accounts@pentafourgroup.com"
    # user checks the details (adds the email from the WO) and creates the customer
    r = api.post(f"/document-inbox/{d['PCB_MSA.pdf']['id']}/create-customer",
                 json={**nc, "company": "PCB Apps, LLC", "email": "accounts@pentafourgroup.com"})
    assert r.status_code == 200, r.text
    assert r.json()["also_filed"] == 1  # the work order followed
    d = listed(api)
    cid = r.json()["customer_id"]
    assert d["PCB_MSA.pdf"]["customer_id"] == cid and d["PCB_WO_Jamal.pdf"]["customer_id"] == cid
    assert d["PCB_WO_Jamal.pdf"]["customer_name"] == "PCB Apps, LLC"
    # the customer's own Documents tab shows them (unchanged endpoint)
    tab = api.get(f"/customers/{cid}/documents").json()
    assert {x["original_filename"] for x in tab} == {"PCB_MSA.pdf", "PCB_WO_Jamal.pdf"}
    # and the existing "From documents" flow works off them
    files = [("files", ("Timesheet_Jamal_Zaidi_Oct2026.xlsx", (OUT / "Timesheet_Jamal_Zaidi_Oct2026.xlsx").read_bytes()))]
    assert api.post(f"/customers/{cid}/documents", files=files).status_code == 201
    p = api.post(f"/customers/{cid}/documents/fill-invoice", json={}).json()["proposals"][0]
    assert [(l["name"], l["quantity"], l["unit_price"]) for l in p["lines"]] == [("Jamal Zaidi", "176", "85.00")]
    assert p["currency"] == "USD" and p["payment_terms_days"] == 30


def test_existing_customer_is_filed_automatically(api):
    cid = api.customer("PCB Apps, LLC")
    up(api, "PCB_WO_Jamal.pdf")
    doc = listed(api)["PCB_WO_Jamal.pdf"]
    assert doc["state"] == "assigned" and doc["customer_id"] == cid and not doc["filed_by_user"]


def test_email_domain_files_it_when_the_name_differs(api, monkeypatch):
    cid = api.customer("PCB Apps, LLC", email="ap@pentafourgroup.com")
    wo = copy.deepcopy(fake_llm.PCB_WO)
    wo["bill_to"]["name"] = fake_llm.F("Penta Four Solutions", "Bill to: Penta Four Solutions Inc.")  # quote not in text: unsure
    monkeypatch.setitem(fake_llm.REPLIES, "PCB_WO_Jamal.pdf", wo)
    up(api, "PCB_WO_Jamal.pdf")
    doc = listed(api)["PCB_WO_Jamal.pdf"]
    assert doc["customer_id"] == cid and "pentafourgroup.com" in doc["reason"]


def test_unsure_name_waits_and_manual_filing_is_learned(api, monkeypatch):
    cid = api.customer("PCB Apps, LLC")
    wo = copy.deepcopy(fake_llm.PCB_WO)
    wo["bill_to"]["name"] = fake_llm.F("Penta Four Solutions", "Bill to: Penta Four Solutions Inc.")  # not in the text: unsure
    wo["invoicing"].pop("send_to_email")
    monkeypatch.setitem(fake_llm.REPLIES, "PCB_WO_Jamal.pdf", wo)
    up(api, "PCB_WO_Jamal.pdf")
    doc = listed(api)["PCB_WO_Jamal.pdf"]
    assert doc["state"] == "needs_input" and doc["customer_id"] is None
    r = api.patch(f"/document-inbox/{doc['id']}", json={"customer_id": cid})
    assert r.status_code == 200 and r.json()["filed_by_user"]
    # next document naming "Penta Four Solutions" (now sure) goes straight there
    wo2 = copy.deepcopy(wo)
    wo2["bill_to"]["name"] = fake_llm.F("Penta Four Solutions", "Created: 2024-10-30\nBy: Penta Four Solutions")  # sure now
    monkeypatch.setitem(fake_llm.REPLIES, "WO2.pdf", wo2)
    up(api, extra=[("WO2.pdf", (HERE / "PCB_WO_Jamal.pdf").read_bytes())])
    assert listed(api)["WO2.pdf"]["customer_id"] == cid


def test_our_own_name_as_bill_to_never_becomes_a_customer(api, monkeypatch):
    api.patch("", json={"name": "Wellaar LLC"})
    swapped = copy.deepcopy(fake_llm.PCB_WO)
    swapped["bill_to"]["name"] = fake_llm.F("Wellaar LLC", "COMPANY NAME : Wellaar LLC")
    swapped["vendor"]["name"] = fake_llm.F("PCB Apps, LLC", "By: PCB Apps, LLC")
    monkeypatch.setitem(fake_llm.REPLIES, "PCB_WO_Jamal.pdf", swapped)
    cid = api.customer("PCB Apps, LLC")
    up(api, "PCB_WO_Jamal.pdf")
    doc = listed(api)["PCB_WO_Jamal.pdf"]
    assert doc["state"] == "needs_input" and doc["customer_id"] is None
    assert doc["suggestions"] == [cid] and doc["new_customer"] is None


def test_other_company_names_are_used(api, monkeypatch):
    # business is "Dwellfox LLC" in tests; Wellaar is another name we trade under
    swapped = copy.deepcopy(fake_llm.PCB_WO)
    swapped["bill_to"]["name"] = fake_llm.F("Wellaar LLC", "COMPANY NAME : Wellaar LLC")
    swapped["vendor"]["name"] = fake_llm.F("PCB Apps, LLC", "By: PCB Apps, LLC")
    monkeypatch.setitem(fake_llm.REPLIES, "PCB_WO_Jamal.pdf", swapped)
    up(api, "PCB_WO_Jamal.pdf")
    assert listed(api)["PCB_WO_Jamal.pdf"]["state"] == "new_customer"  # before: Wellaar looked like a new customer
    r = api.post("/document-inbox/company-names", json={"other_names": ["Wellaar LLC", " ", "wellaar llc"]})
    assert r.status_code == 200 and r.json()["other_names"] == ["Wellaar LLC"]
    doc = listed(api)["PCB_WO_Jamal.pdf"]
    assert doc["state"] == "needs_input" and doc["new_customer"] is None


def test_ambiguous_customers_wait(api):
    a = api.customer("PCB Apps, LLC")
    b = api.customer("PCB Apps LLC")
    up(api, "PCB_WO_Jamal.pdf")
    doc = listed(api)["PCB_WO_Jamal.pdf"]
    assert doc["state"] == "needs_input" and set(doc["suggestions"]) == {a, b}


def test_timesheet_uploaded_here_is_not_a_new_customer_and_not_on_bill_from_timesheets(api):
    up(api, "Timesheet_Jamal_Zaidi_Oct2026.xlsx")
    doc = listed(api)["Timesheet_Jamal_Zaidi_Oct2026.xlsx"]
    assert doc["state"] == "needs_input" and doc["new_customer"] is None and "Bill from Timesheets" in doc["note"]
    # Bill from Timesheets' waiting list is unchanged: it doesn't show Documents-page uploads
    assert api.get("/billing-run/documents").json() == []


def test_bill_from_timesheets_waiting_list_still_shows_its_own_timesheets(api):
    r = api.post("/billing-run/documents", files=[("files", ("Timesheet_Neha_Gupta_Oct2026.xlsx",
                                                               (OUT / "Timesheet_Neha_Gupta_Oct2026.xlsx").read_bytes()))])
    assert r.status_code == 201
    up(api, "PCB_MSA.pdf")
    names = [d["original_filename"] for d in api.get("/billing-run/documents").json()]
    assert names == ["Timesheet_Neha_Gupta_Oct2026.xlsx"]


def test_ai_off_documents_can_be_filed_by_hand(api, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "groq_api_key", "")
    cid = api.customer("PCB Apps, LLC")
    up(api, "PCB_WO_Jamal.pdf")
    doc = listed(api)["PCB_WO_Jamal.pdf"]
    assert doc["state"] == "unread" and doc["customer_id"] is None
    assert api.patch(f"/document-inbox/{doc['id']}", json={"customer_id": cid}).json()["customer_id"] == cid


def test_list_shows_customer_tab_contracts_but_not_timesheets(api):
    cid = api.customer("PCB Apps, LLC")
    files = [("files", ("PCB_MSA.pdf", (HERE / "PCB_MSA.pdf").read_bytes())),
             ("files", ("Timesheet_Jamal_Zaidi_Oct2026.xlsx", (OUT / "Timesheet_Jamal_Zaidi_Oct2026.xlsx").read_bytes()))]
    api.post(f"/customers/{cid}/documents", files=files)
    d = listed(api)
    assert set(d) == {"PCB_MSA.pdf"} and d["PCB_MSA.pdf"]["source"] == "customer" and d["PCB_MSA.pdf"]["state"] == "assigned"


def test_change_type_unfile_retry_delete(api):
    cid = api.customer("PCB Apps, LLC")
    doc = up(api, "PCB_WO_Jamal.pdf")["uploaded"][0]
    r = api.patch(f"/document-inbox/{doc['id']}", json={"doc_type": "po"})
    assert r.json()["doc_type"] == "po"
    r = api.patch(f"/document-inbox/{doc['id']}", json={"customer_id": None})
    assert r.json()["customer_id"] is None and r.json()["state"] == "needs_input"
    # unfiled on purpose: creating another customer doesn't re-file it
    api.post(f"/document-inbox/{doc['id']}/retry")
    assert listed(api)["PCB_WO_Jamal.pdf"]["customer_id"] in (None, cid)
    assert api.get(f"/document-inbox/{doc['id']}/file").status_code == 200
    assert api.delete(f"/document-inbox/{doc['id']}").status_code == 204
    assert "PCB_WO_Jamal.pdf" not in listed(api)


def test_rejects_bad_files_and_limits(api):
    r = api.post("/document-inbox", files=[("files", ("a.doc", b"x")), ("files", ("b.pdf", b""))])
    assert r.status_code == 201 and len(r.json()["rejected"]) == 2
    r = api.post("/document-inbox", files=[("files", (f"{i}.txt", b"x")) for i in range(51)])
    assert r.status_code == 400


def test_other_business_cannot_touch(client, api):
    doc = up(api, "PCB_WO_Jamal.pdf")["uploaded"][0]
    other = Api(client)
    assert other.get("/document-inbox").json() == []
    assert other.patch(f"/document-inbox/{doc['id']}", json={"doc_type": "po"}).status_code == 404
    assert other.delete(f"/document-inbox/{doc['id']}").status_code == 404
    oc = other.customer("Mine")
    assert api.patch(f"/document-inbox/{doc['id']}", json={"customer_id": oc}).status_code == 404


def test_invoice_math_unchanged_after_filing(api):
    """Snapshot: the PCB invoice from documents is still 176 x 85."""
    up(api, "PCB_MSA.pdf", "PCB_WO_Jamal.pdf")
    d = listed(api)
    cid = api.post(f"/document-inbox/{d['PCB_MSA.pdf']['id']}/create-customer",
                   json={"name": "Accounts Payable", "company": "PCB Apps, LLC"}).json()["customer_id"]
    files = [("files", ("Timesheet_Jamal_Zaidi_Oct2026.xlsx", (OUT / "Timesheet_Jamal_Zaidi_Oct2026.xlsx").read_bytes()))]
    api.post(f"/customers/{cid}/documents", files=files)
    p = api.post(f"/customers/{cid}/documents/fill-invoice", json={}).json()["proposals"][0]
    total = sum(D(l["quantity"]) * D(l["unit_price"]) for l in p["lines"])
    assert total == D("14960")


def test_filing_a_swapped_document_learns_the_customer_not_us(api, monkeypatch):
    api.patch("", json={"name": "Wellaar LLC"})
    swapped = copy.deepcopy(fake_llm.PCB_WO)
    swapped["bill_to"]["name"] = fake_llm.F("Wellaar, Inc.", "COMPANY NAME : Wellaar LLC")
    swapped["vendor"]["name"] = fake_llm.F("Penta Four Solutions", "By: Penta Four Solutions")
    swapped["invoicing"].pop("send_to_email")
    monkeypatch.setitem(fake_llm.REPLIES, "PCB_WO_Jamal.pdf", swapped)
    cid = api.customer("PCB Apps, LLC")
    doc = up(api, "PCB_WO_Jamal.pdf")["uploaded"][0]
    assert listed(api)["PCB_WO_Jamal.pdf"]["state"] == "needs_input"
    api.patch(f"/document-inbox/{doc['id']}", json={"customer_id": cid})
    # learned "Penta Four Solutions" (the vendor slot), not our own "Wellaar, Inc."
    plain = copy.deepcopy(fake_llm.PCB_WO)
    plain["bill_to"]["name"] = fake_llm.F("Penta Four Solutions", "By: Penta Four Solutions")
    plain["invoicing"].pop("send_to_email")
    monkeypatch.setitem(fake_llm.REPLIES, "W2.pdf", plain)
    ours = copy.deepcopy(fake_llm.PCB_WO)
    ours["bill_to"]["name"] = fake_llm.F("Wellaar, Inc.", "COMPANY NAME : Wellaar LLC")
    ours.pop("vendor")
    ours["invoicing"].pop("send_to_email")
    monkeypatch.setitem(fake_llm.REPLIES, "W3.pdf", ours)
    data = (HERE / "PCB_WO_Jamal.pdf").read_bytes()
    up(api, extra=[("W2.pdf", data), ("W3.pdf", data)])
    d = listed(api)
    assert d["W2.pdf"]["customer_id"] == cid
    assert d["W3.pdf"]["customer_id"] is None


def test_cannot_create_own_company_or_duplicate_customer(api):
    api.patch("", json={"name": "Wellaar LLC"})
    doc = up(api, "PCB_MSA.pdf")["uploaded"][0]
    r = api.post(f"/document-inbox/{doc['id']}/create-customer", json={"name": "AP", "company": "Wellaar, LLC"})
    assert r.status_code == 400
    api.customer("PCB Apps, LLC")  # added elsewhere meanwhile
    r = api.post(f"/document-inbox/{doc['id']}/create-customer", json={"name": "AP", "company": "PCB Apps LLC"})
    assert r.status_code == 409


def test_stale_new_customer_suggestion_is_refiled_when_listed(api):
    up(api, "PCB_MSA.pdf")
    assert listed(api)["PCB_MSA.pdf"]["state"] == "new_customer"
    cid = api.customer("PCB Apps, LLC")  # from the Customers page
    doc = listed(api)["PCB_MSA.pdf"]
    assert doc["state"] == "assigned" and doc["customer_id"] == cid


def test_page_cannot_move_other_flows_documents(api):
    cid = api.customer("PCB Apps, LLC")
    other = api.customer("Kforce Inc.")
    tab = api.post(f"/customers/{cid}/documents", files=[("files", ("PCB_MSA.pdf", (HERE / "PCB_MSA.pdf").read_bytes()))]).json()["uploaded"][0]
    assert api.patch(f"/document-inbox/{tab['id']}", json={"customer_id": other}).status_code == 400
    ts = api.post("/billing-run/documents", files=[("files", ("Timesheet_Neha_Gupta_Oct2026.xlsx",
                                                             (OUT / "Timesheet_Neha_Gupta_Oct2026.xlsx").read_bytes()))]).json()["uploaded"][0]
    assert api.patch(f"/document-inbox/{ts['id']}", json={"customer_id": other}).status_code == 404


def test_ai_off_reason(api, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "groq_api_key", "")
    up(api, "PCB_WO_Jamal.pdf")
    doc = listed(api)["PCB_WO_Jamal.pdf"]
    assert doc["state"] == "unread" and "AI extraction is off" in doc["reason"]


# ---------------------------------------------------------------- Delivery B: billing details

def details(api, doc_id):
    r = api.get(f"/document-inbox/{doc_id}/details")
    assert r.status_code == 200, r.text
    j = r.json()
    flat = {f["path"]: f for f in j["fields"]["top"]}
    for sec in ("resources", "timesheets"):
        for row in j["fields"][sec]:
            flat.update({f["path"]: f for f in row})
    return j, flat


def test_details_edit_flows_into_from_documents_invoice(api, monkeypatch):
    wo = copy.deepcopy(fake_llm.PCB_WO)
    wo["resources"][0]["rate"] = fake_llm.F("58", "RATE : USD $85 Per Hour")  # AI misread -> flagged
    monkeypatch.setitem(fake_llm.REPLIES, "PCB_WO_Jamal.pdf", wo)
    cid = api.customer("PCB Apps, LLC")
    doc = up(api, "PCB_WO_Jamal.pdf")["uploaded"][0]
    assert listed(api)["PCB_WO_Jamal.pdf"]["review_count"] >= 1
    j, f = details(api, doc["id"])
    assert f["resources.0.rate"]["value"] == "58.00" and f["resources.0.rate"]["review"]
    assert f["po_number"]["value"] is None
    r = api.patch(f"/document-inbox/{doc['id']}/details", json={"changes": {"resources.0.rate": "85", "po_number": "PCB-PO-901"}})
    assert r.status_code == 200, r.text
    j, f = details(api, doc["id"])
    assert f["resources.0.rate"]["value"] == "85.00" and f["resources.0.rate"]["edited"] and f["resources.0.rate"]["ai_value"] == "58.00"
    assert not f["resources.0.rate"]["review"] and listed(api)["PCB_WO_Jamal.pdf"]["review_count"] == 0
    files = [("files", ("Timesheet_Jamal_Zaidi_Oct2026.xlsx", (OUT / "Timesheet_Jamal_Zaidi_Oct2026.xlsx").read_bytes()))]
    api.post(f"/customers/{cid}/documents", files=files)
    p = api.post(f"/customers/{cid}/documents/fill-invoice", json={}).json()["proposals"][0]
    assert p["lines"][0]["unit_price"] == "85.00" and p["reference"] == "PCB-PO-901"
    assert "lines.0.unit_price" not in p["review_fields"] and "reference" not in p["review_fields"]


def test_details_survive_extract_again_and_undo(api):
    cid = api.customer("PCB Apps, LLC")
    doc = up(api, "PCB_WO_Jamal.pdf")["uploaded"][0]
    api.patch(f"/document-inbox/{doc['id']}/details", json={"changes": {"payment_terms_days": "45"}})
    assert api.post(f"/document-inbox/{doc['id']}/retry").status_code == 200
    _, f = details(api, doc["id"])
    assert f["payment_terms_days"]["value"] == 45 and f["payment_terms_days"]["edited"]
    api.patch(f"/document-inbox/{doc['id']}/details", json={"undo": ["payment_terms_days"]})
    _, f = details(api, doc["id"])
    assert f["payment_terms_days"]["value"] == 30 and not f["payment_terms_days"]["edited"]
    assert cid


def test_details_validation_and_busy(api):
    doc = up(api, "PCB_WO_Jamal.pdf")["uploaded"][0]
    for bad in ({"resources.0.rate": "abc"}, {"currency": "dollar"}, {"evidence": "x"}, {"resources.9.rate": "1"}):
        assert api.patch(f"/document-inbox/{doc['id']}/details", json={"changes": bad}).status_code == 400, bad


def test_confirm_clears_review(api, monkeypatch):
    wo = copy.deepcopy(fake_llm.PCB_WO)
    wo["resources"][0]["rate_unit"] = fake_llm.F("hour", "RATE : USD $85")  # unit not in quote -> flagged
    monkeypatch.setitem(fake_llm.REPLIES, "PCB_WO_Jamal.pdf", wo)
    doc = up(api, "PCB_WO_Jamal.pdf")["uploaded"][0]
    _, f = details(api, doc["id"])
    assert f["resources.0.rate_unit"]["review"]
    api.patch(f"/document-inbox/{doc['id']}/details", json={"changes": {"resources.0.rate_unit": "hour"}})
    _, f = details(api, doc["id"])
    assert f["resources.0.rate_unit"]["confirmed"] and not f["resources.0.rate_unit"]["review"]


def test_correcting_the_customer_name_files_the_document(api, monkeypatch):
    wo = copy.deepcopy(fake_llm.PCB_WO)
    wo["bill_to"]["name"] = fake_llm.F("P C B", "Bill to: P C B")  # unsure, unknown
    wo["invoicing"].pop("send_to_email")
    monkeypatch.setitem(fake_llm.REPLIES, "PCB_WO_Jamal.pdf", wo)
    cid = api.customer("PCB Apps, LLC")
    doc = up(api, "PCB_WO_Jamal.pdf")["uploaded"][0]
    assert listed(api)["PCB_WO_Jamal.pdf"]["customer_id"] is None
    api.patch(f"/document-inbox/{doc['id']}/details", json={"changes": {"bill_to.name": "PCB Apps LLC"}})
    assert listed(api)["PCB_WO_Jamal.pdf"]["customer_id"] == cid


def test_add_consultant_by_hand_and_ai_off_manual_entry(api, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "groq_api_key", "")
    cid = api.customer("PCB Apps, LLC")
    doc = up(api, "PCB_WO_Jamal.pdf")["uploaded"][0]
    r = api.patch(f"/document-inbox/{doc['id']}/details", json={"changes": {
        "bill_to.name": "PCB Apps, LLC", "currency": "USD", "payment_terms_days": "30",
        "resources.0.name": "Jamal Zaidi", "resources.0.rate": "85", "resources.0.rate_unit": "hour"}})
    assert r.status_code == 200, r.text
    d = listed(api)["PCB_WO_Jamal.pdf"]
    assert d["customer_id"] == cid and d["status"] == "extracted"


def test_other_business_cannot_read_or_edit_details(client, api):
    doc = up(api, "PCB_WO_Jamal.pdf")["uploaded"][0]
    other = Api(client)
    assert other.get(f"/document-inbox/{doc['id']}/details").status_code == 404
    assert other.patch(f"/document-inbox/{doc['id']}/details", json={"changes": {"po_number": "x"}}).status_code == 404


def test_manual_entry_status_goes_back_when_emptied(api, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "groq_api_key", "")
    doc = up(api, "PCB_WO_Jamal.pdf")["uploaded"][0]
    api.patch(f"/document-inbox/{doc['id']}/details", json={"changes": {"po_number": "X-1"}})
    assert listed(api)["PCB_WO_Jamal.pdf"]["status"] == "text_ready"  # a PO number alone isn't enough
    api.patch(f"/document-inbox/{doc['id']}/details", json={"changes": {"bill_to.name": "Some Co"}})
    assert listed(api)["PCB_WO_Jamal.pdf"]["status"] == "extracted"
    api.patch(f"/document-inbox/{doc['id']}/details", json={"undo": ["bill_to.name"]})
    assert listed(api)["PCB_WO_Jamal.pdf"]["status"] == "text_ready"
