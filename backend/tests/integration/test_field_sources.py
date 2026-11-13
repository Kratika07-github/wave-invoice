"""Where each invoice value came from: "See Invoice Details" (Documents ->
By Customer) and the "from PO / SOW / Timesheet" labels after Fill This Invoice."""

import fake_llm

BL = "Brightline Technologies Inc."
SOW = "Brightline_SOW_Arjun_Kavya.pdf"
TS_A = "Timesheet_Arjun_Mehta_Oct2026.xlsx"


def details(api, c):
    r = api.get(f"/document-inbox/invoice-details/{c}")
    assert r.status_code == 200, r.text
    return r.json()


def field(info, key, person=None):
    rows = info["top"] if person is None else next(p for p in info["consultants"] if p["name"] == person)["fields"]
    return next(f for f in rows if f["key"] == key)


def test_details_before_timesheet_wait_for_hours(api):
    c = api.customer(BL)
    api.upload(c, SOW)
    info = details(api, c)
    assert info["waiting_timesheet"] is True
    assert field(info, "hours", "Arjun Mehta")["status"] == "waiting"
    rate = field(info, "rate", "Arjun Mehta")
    assert rate["from"] == "from SOW" and rate["status"] == "ok" and rate["value"] == "USD 72.00 / hour"
    src = rate["sources"][0]
    assert src["filename"] == SOW and src["path"] == "resources.0.rate"
    assert "$72.00 per hour" in src["lines"][src["highlight"]]
    assert field(info, "terms")["value"] == "Net 30" and field(info, "bill_to")["from"] == "from SOW"


def test_details_with_timesheet_and_by_customer(api):
    c = api.customer(BL)
    api.upload(c, SOW, TS_A)
    info = details(api, c)
    hours = field(info, "hours", "Arjun Mehta")
    assert hours["status"] == "ok" and hours["from"] == "from Timesheet" and hours["value"] == "176 hrs · October 2026 + 6 OT hrs"
    groups = api.get("/document-inbox/by-customer").json()
    [g] = [g for g in groups if g["customer_id"] == c]
    assert {d["original_filename"] for d in g["documents"]} == {SOW, TS_A}
    assert g["to_check"] == info["to_check"] and g["latest_timesheet"] == "October 2026"


def test_looks_right_marks_field_checked(api, monkeypatch):
    bad = dict(fake_llm.BRIGHTLINE_SOW)
    bad["payment_terms_days"] = fake_llm.F(45, "Payment within 45 days")  # quote not in the document
    monkeypatch.setitem(fake_llm.REPLIES, SOW, bad)
    c = api.customer(BL)
    api.upload(c, SOW)
    terms = field(details(api, c), "terms")
    assert terms["status"] == "check"
    src = terms["sources"][0]
    r = api.patch(f"/document-inbox/{src['doc_id']}/details", json={"changes": {src["path"]: src["value"]}})
    assert r.status_code == 200, r.text
    terms = field(details(api, c), "terms")
    assert terms["status"] == "ok" and terms["sources"][0]["confirmed"] is True


def test_fill_returns_sources_for_labels(api):
    c = api.customer(BL)
    api.upload(c, SOW, TS_A)
    r = api.post(f"/customers/{c}/documents/fill-invoice", json={})
    assert r.status_code == 200, r.text
    p = r.json()["proposals"][0]
    assert p["sources"]["reference"][0]["type_label"] == "SOW"
    assert p["sources"]["lines.0.quantity"][0]["type_label"] == "Timesheet"
    rate = p["sources"]["lines.0.unit_price"][0]
    assert rate["filename"] == SOW and rate["lines"]


def test_other_business_cannot_see_details(client, api):
    from conftest import Api
    c = api.customer(BL)
    api.upload(c, SOW)
    other = Api(client)
    assert other.get(f"/document-inbox/invoice-details/{c}").status_code == 404
    assert all(g["customer_id"] != c for g in other.get("/document-inbox/by-customer").json())


def test_po_row_shows_the_po_the_invoice_will_use(api):
    c = api.customer(BL)
    api.upload(c, SOW)
    po = field(details(api, c), "po_number")
    assert po["value"] == "BL-PO-4471" and po["targets"][0][1] == "po_number"
    doc_id = po["targets"][0][0]
    # A consultant's own PO (typed in Billing Details) is what the invoice carries.
    r = api.patch(f"/document-inbox/{doc_id}/details", json={"changes": {"resources.0.po_number": "BL-PO-9999"}})
    assert r.status_code == 200, r.text
    info = details(api, c)
    po = field(info, "po_number")
    assert po["value"] == "BL-PO-9999" and po["targets"] == [[doc_id, "resources.0.po_number"]]
    assert all(f["key"] != "po_number" for p in info["consultants"] for f in p["fields"])
    fill = api.post(f"/customers/{c}/documents/fill-invoice", json={}).json()
    assert fill["proposals"][0]["reference"] == "BL-PO-9999"


def test_edit_saves_to_the_source_field(api):
    c = api.customer(BL)
    api.upload(c, SOW)
    terms = field(details(api, c), "terms")
    assert terms["raw"] == "30" and terms["kind"] == "days"
    [[doc_id, path]] = terms["targets"]
    r = api.patch(f"/document-inbox/{doc_id}/details", json={"changes": {path: "45"}})
    assert r.status_code == 200, r.text
    terms = field(details(api, c), "terms")
    assert terms["value"] == "Net 45" and terms["status"] == "ok" and terms["sources"][0]["entered_by_you"] is True
    rate = field(details(api, c), "rate", "Arjun Mehta")
    assert rate["raw"] == "72.00" and rate["kind"] == "money" and rate["targets"] == [[doc_id, "resources.0.rate"]]
