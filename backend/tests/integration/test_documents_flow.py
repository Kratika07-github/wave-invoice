"""From-documents flow through the real API + PostgreSQL (LLM faked)."""
from decimal import Decimal as D
from pathlib import Path

import fake_llm
from app.core import llm

BL = "Brightline Technologies Inc."
SOW = "Brightline_SOW_Arjun_Kavya.pdf"
TS_A = "Timesheet_Arjun_Mehta_Oct2026.xlsx"
TS_K = "Timesheet_Kavya_Rao_Oct2026.xlsx"
TS_KL = "Timesheet_Kavya_Rao_Oct2026_with_leave.xlsx"


def docs(api, c):
    return api.get(f"/customers/{c}/documents").json()


def fill(api, c, ids=None):
    r = api.post(f"/customers/{c}/documents/fill-invoice", json={"document_ids": ids} if ids is not None else {})
    assert r.status_code == 200, r.text
    return r.json()


def save_proposal(api, c, p, issue="2026-11-02"):
    """What the editor does when the user saves a filled invoice."""
    lines = [{"name": l["name"], "description": l["description"] or "", "quantity": l["quantity"] or "0",
              "unit_price": l["unit_price"] or "0", "unit": l.get("unit")} for l in p["lines"]]
    days = p["payment_terms_days"] or 0
    due = (D(0) and issue) or issue
    import datetime as dt
    due = (dt.date.fromisoformat(issue) + dt.timedelta(days=days)).isoformat()
    body = {"customer_id": c, "issue_date": issue, "due_date": due, "po_number": p["reference"], "summary": p["summary"],
            "currency": p["currency"], "line_items": lines, "review_fields": p["review_fields"],
            "column_settings": {**p["columns"]}, "fill_source": {"proposal_label": p["label"]}}
    if p["currency"] != "INR":
        body["exchange_rate"] = "88.5"
    return api.post("/invoices", json=body)


# ---------------------------------------------------------------- upload + processing

def test_upload_extracts_all_formats(api):
    c = api.customer(BL)
    res = api.upload(c, SOW, TS_A, TS_K)
    assert len(res["uploaded"]) == 3 and res["rejected"] == []
    d = {x["original_filename"]: x for x in docs(api, c)}
    assert all(x["status"] == "extracted" for x in d.values()), [(k, v["status"], v.get("error")) for k, v in d.items()]
    assert d[SOW]["doc_type"] == "sow" and d[TS_A]["doc_type"] == "timesheet"


def test_rejects_bad_files(api):
    c = api.customer(BL)
    files = [("files", ("old.doc", b"x" * 10)), ("files", ("virus.exe", b"MZ")), ("files", ("empty.pdf", b"")),
             ("files", ("notes.txt", b"Rate: $50 per hour"))]
    r = api.post(f"/customers/{c}/documents", files=files)
    assert r.status_code == 201, r.text
    j = r.json()
    assert {x["filename"] for x in j["rejected"]} == {"old.doc", "virus.exe", "empty.pdf"}
    assert len(j["uploaded"]) == 1


def test_too_many_files(api):
    c = api.customer(BL)
    files = [("files", (f"t{i}.txt", b"hello")) for i in range(21)]
    assert api.post(f"/customers/{c}/documents", files=files).status_code == 400


def test_corrupt_pdf_fails_cleanly(api):
    c = api.customer(BL)
    r = api.post(f"/customers/{c}/documents", files=[("files", ("broken.pdf", b"%PDF-1.4 garbage not a pdf"))])
    assert r.status_code == 201
    d = docs(api, c)[0]
    assert d["status"] in ("failed", "scanned") and d["error"]


def test_ai_off_stops_at_text_ready(api, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "groq_api_key", "")
    c = api.customer(BL)
    api.upload(c, TS_A)
    d = docs(api, c)[0]
    assert d["status"] == "text_ready"
    r = fill(api, c)
    assert r["proposals"] == [] or all(not p["lines"] for p in r["proposals"])


def test_rate_limit_error_then_retry(api):
    c = api.customer(BL)
    fake_llm.FAIL.append(llm.LLMError("Groq is busy (rate limit). Try again in a minute."))
    api.upload(c, TS_A)
    d = docs(api, c)[0]
    assert d["status"] == "text_ready" and "rate limit" in (d["error"] or "")
    r = api.post(f"/customers/{c}/documents/{d['id']}/extract")
    assert r.status_code in (200, 202), r.text
    d = docs(api, c)[0]
    assert d["status"] == "extracted" and not d["error"]


# ---------------------------------------------------------------- fill scenarios

def test_mixed_hourly_monthly_one_invoice(api):
    c = api.customer(BL)
    api.upload(c, SOW, TS_A, TS_K)
    r = fill(api, c)
    assert r["customer_match"] == "match" and r["split"] == "none"
    [p] = r["proposals"]
    assert p["currency"] == "USD" and p["payment_terms_days"] == 30 and p["reference"] == "BL-PO-4471"
    got = [(l["name"], l["quantity"], l["unit"], l["unit_price"]) for l in p["lines"]]
    assert got == [("Arjun Mehta", "176", "hour", "72.00"), ("Arjun Mehta — overtime", "6", "hour", "90.00"),
                   ("Kavya Rao", "1", "month", "9500.00")], got
    assert p["columns"]["items_label"] == "Consultant" and p["columns"]["units_label"] == "Qty"
    assert p["review_fields"] == []
    saved = save_proposal(api, c, p)
    assert saved.status_code == 201, saved.text
    assert D(saved.json()["total"]) == D("22712.00")


def test_monthly_with_leave_is_prorated_and_flagged(api):
    c = api.customer(BL)
    api.upload(c, SOW, TS_A, TS_KL)
    [p] = fill(api, c)["proposals"]
    k = [l for l in p["lines"] if l["name"] == "Kavya Rao"][0]
    assert k["quantity"] == "0.91" and "20 of 22 days" in k["description"]
    assert "lines.2.quantity" in p["review_fields"]
    saved = save_proposal(api, c, p).json()
    assert D(saved["total"]) == D("21857.00")


def test_selecting_subset_of_documents(api):
    c = api.customer(BL)
    res = api.upload(c, SOW, TS_A, TS_K)
    ids = {d["original_filename"]: d["id"] for d in res["uploaded"]}
    [p] = fill(api, c, [ids[SOW], ids[TS_A]])["proposals"]
    assert [l["name"] for l in p["lines"]] == ["Arjun Mehta", "Arjun Mehta — overtime"]


def test_no_timesheet_leaves_hours_empty(api):
    c = api.customer(BL)
    api.upload(c, SOW)
    r = fill(api, c)
    assert any("No timesheet" in n for n in r["notes"])
    p = r["proposals"][0]
    arjun = [l for l in p["lines"] if l["name"] == "Arjun Mehta"][0]
    assert arjun["quantity"] in (None, "") and any(f.endswith("quantity") for f in p["review_fields"])


def test_wrong_customer_is_flagged(api):
    c = api.customer("Kforce Inc.")
    api.upload(c, SOW, TS_A)
    r = fill(api, c)
    assert r["customer_match"] != "match"
    assert any("Brightline" in n for n in r["notes"])


def test_newest_timesheet_period_wins(api):
    c = api.customer(BL)
    api.upload(c, SOW, TS_K)
    api.upload(c, TS_KL)  # same period, uploaded later -> replaces the older numbers
    [p] = fill(api, c)["proposals"]
    k = [l for l in p["lines"] if l["name"] == "Kavya Rao"][0]
    assert k["quantity"] == "0.91"


def test_delete_document_removes_it_from_fill(api):
    c = api.customer(BL)
    res = api.upload(c, SOW, TS_A)
    ts = [d for d in res["uploaded"] if d["original_filename"] == TS_A][0]
    assert api.delete(f"/customers/{c}/documents/{ts['id']}").status_code == 204
    r = fill(api, c)
    assert any("No timesheet" in n for n in r["notes"])


def test_low_confidence_quote_is_flagged(api, monkeypatch):
    bad = dict(fake_llm.BRIGHTLINE_SOW)
    bad["payment_terms_days"] = fake_llm.F(45, "Payment within 45 days")  # quote not in the document
    monkeypatch.setitem(fake_llm.REPLIES, SOW, bad)
    c = api.customer(BL)
    api.upload(c, SOW, TS_A, TS_K)
    [p] = fill(api, c)["proposals"]
    assert "terms" in " ".join(p["review_fields"]) or "end_date" in " ".join(p["review_fields"])


def test_hallucinated_rate_is_flagged(api, monkeypatch):
    import copy
    bad = copy.deepcopy(fake_llm.BRIGHTLINE_SOW)
    bad["resources"][0]["rate"] = fake_llm.F("75.00", "$72.00 per hour")  # value not in its own quote
    monkeypatch.setitem(fake_llm.REPLIES, SOW, bad)
    c = api.customer(BL)
    api.upload(c, SOW, TS_A, TS_K)
    [p] = fill(api, c)["proposals"]
    assert "lines.0.unit_price" in p["review_fields"]


def test_extraction_view_hides_quotes(api):
    c = api.customer(BL)
    d = api.upload(c, SOW)["uploaded"][0]
    r = api.get(f"/customers/{c}/documents/{d['id']}/extraction")
    assert r.status_code == 200 and "evidence" not in r.json().get("data", r.json())


def test_change_doc_type(api):
    c = api.customer(BL)
    d = api.upload(c, SOW)["uploaded"][0]
    r = api.patch(f"/customers/{c}/documents/{d['id']}", json={"doc_type": "po"})
    assert r.status_code == 200 and r.json()["doc_type"] == "po"


def test_delete_customer_with_documents(api):
    c = api.customer(BL)
    api.upload(c, SOW)
    assert api.delete(f"/customers/{c}").status_code in (200, 204)


def test_other_business_cannot_fill(client, api):
    from conftest import Api
    c = api.customer(BL)
    api.upload(c, SOW)
    other = Api(client)
    r = other.post(f"/customers/{c}/documents/fill-invoice", json={})
    assert r.status_code == 404


# ---------------------------------------------------------------- bill from timesheets

def bulk(api, *names):
    files = [("files", (n, open(str(Path(__file__).parent / "files") + "/" + n, "rb").read())) for n in names]
    r = api.post("/billing-run/documents", files=files)
    assert r.status_code == 201, r.text
    ids = ",".join(d["id"] for d in r.json()["uploaded"])
    return api.get("/billing-run/documents", params={"ids": ids}).json()


def test_bulk_auto_match_preview_create_and_duplicate_guard(api):
    bl = api.customer(BL)
    api.upload(bl, SOW)
    sc = api.customer("Softcom Systems, Inc.")
    api.upload(sc, "Dwellfox LLC_Priya Nair_PO.pdf")
    items = bulk(api, TS_A, TS_K, "Timesheet_Priya_Nair_Oct2026.xlsx", "Timesheet_Neha_Gupta_Oct2026.xlsx")
    by = {d["original_filename"]: d for d in items}
    assert by[TS_A]["customer_id"] == bl and by[TS_K]["customer_id"] == bl
    assert by["Timesheet_Priya_Nair_Oct2026.xlsx"]["customer_id"] == sc
    assert by["Timesheet_Neha_Gupta_Oct2026.xlsx"]["customer_id"] is None
    ids = [d["id"] for d in items]
    pv = api.post("/billing-run/preview", json={"document_ids": ids, "issue_date": "2026-11-02"})
    assert pv.status_code == 200, pv.text
    pv = pv.json()
    groups = {g["customer_name"]: g for g in pv["groups"]}
    assert len(groups[BL]["invoices"]) == 1 and len(groups["Softcom Systems, Inc."]["invoices"]) == 1
    assert pv["rates"]["USD"]["rate"] == "88.5"
    assert len(pv["unmatched"]) == 1
    sel = [{"customer_id": g["customer_id"], "label": i["label"]} for g in pv["groups"] for i in g["invoices"]]
    cr = api.post("/billing-run/create", json={"document_ids": ids, "issue_date": "2026-11-02", "selections": sel})
    assert cr.status_code == 200, cr.text
    cr = cr.json()
    assert len(cr["created"]) == 2 and cr["failed"] == [], cr
    totals = sorted(D(x["total"]) for x in cr["created"])
    assert totals == sorted([D("22712.00"), D("176") * 65 + 4 * 85])
    inv = api.get(f"/invoices/{cr['created'][0]['id']}").json()
    assert inv["notes"] and "Kindly remit" in inv["notes"]
    assert D(inv["exchange_rate"]) == D("88.5")
    # running it again must not create duplicates
    again = api.post("/billing-run/create", json={"document_ids": ids, "issue_date": "2026-11-02", "selections": sel}).json()
    assert again["created"] == [] and all("Already invoiced" in f["reason"] for f in again["failed"])


def test_bulk_manual_assign_unmatched(api):
    fab = api.customer("Fabrikam Staffing LLC")
    items = bulk(api, "Timesheet_Neha_Gupta_Oct2026.xlsx")
    neha = items[0]
    # bill_to on the timesheet names Fabrikam -> may already match by company
    if neha["customer_id"] is None:
        r = api.patch(f"/billing-run/documents/{neha['id']}", json={"customer_id": fab})
        assert r.status_code == 200, r.text
    pv = api.post("/billing-run/preview", json={"document_ids": [neha["id"]], "issue_date": "2026-11-02"}).json()
    g = pv["groups"][0]
    # no PO / rate for Neha -> invoice has hours but the rate needs a look
    inv = g["invoices"][0]
    assert inv["lines"][0]["quantity"] == "168"
    assert any("unit_price" in f for f in inv["review_fields"])


def test_bulk_fx_down_reports_failure(api, monkeypatch):
    import conftest
    bl = api.customer(BL)
    api.upload(bl, SOW)
    items = bulk(api, TS_A)
    conftest.FX_DOWN.append(1)
    try:
        ids = [d["id"] for d in items]
        pv = api.post("/billing-run/preview", json={"document_ids": ids, "issue_date": "2026-11-02"}).json()
        assert pv["rates"]["USD"]["rate"] is None and pv["rates"]["USD"]["error"]
        sel = [{"customer_id": g["customer_id"], "label": i["label"]} for g in pv["groups"] for i in g["invoices"]]
        cr = api.post("/billing-run/create", json={"document_ids": ids, "issue_date": "2026-11-02", "selections": sel}).json()
        assert cr["created"] == [] and "exchange rate" in cr["failed"][0]["reason"]
        cr = api.post("/billing-run/create", json={"document_ids": ids, "issue_date": "2026-11-02", "selections": sel,
                                                   "rates": {"USD": "88"}}).json()
        assert len(cr["created"]) == 1
    finally:
        conftest.FX_DOWN.clear()


def test_bulk_overlapping_period_is_not_billed_twice(api, monkeypatch):
    """Week 1 billed on its own; later the monthly run adds up weeks 1-3 -> blocked."""
    import copy
    wk = {}
    for n, (a, b, h) in enumerate([("2026-10-05", "2026-10-11", 40), ("2026-10-12", "2026-10-18", 40), ("2026-10-19", "2026-10-25", 38)]):
        r = copy.deepcopy(fake_llm.ts("Arjun Mehta", h, 0, 5, 0, BL))
        t = r["timesheets"][0]
        t["period_start"] = fake_llm.F(a, "01-Oct-2026 to 31-Oct-2026")
        t["period_end"] = fake_llm.F(b, "01-Oct-2026 to 31-Oct-2026")
        t["regular_hours"] = fake_llm.F(h, f"Total Regular Hours | {h}")
        name = f"week{n}.xlsx"
        wk[name] = r
    for k, v in wk.items():
        monkeypatch.setitem(fake_llm.REPLIES, k, v)
    bl = api.customer(BL)
    api.upload(bl, SOW)
    src = open(str(Path(__file__).parent / "files") + "/" + TS_A, "rb").read()

    def up(*names):
        r = api.post("/billing-run/documents", files=[("files", (n, src)) for n in names])
        return [d["id"] for d in r.json()["uploaded"]]

    w1 = up("week0.xlsx")
    pv = api.post("/billing-run/preview", json={"document_ids": w1, "issue_date": "2026-10-12"}).json()
    sel = [{"customer_id": g["customer_id"], "label": i["label"]} for g in pv["groups"] for i in g["invoices"]]
    cr = api.post("/billing-run/create", json={"document_ids": w1, "issue_date": "2026-10-12", "selections": sel}).json()
    assert len(cr["created"]) == 1
    rest = up("week1.xlsx", "week2.xlsx")
    pv = api.post("/billing-run/preview", json={"document_ids": w1 + rest, "issue_date": "2026-11-02"}).json()
    inv = pv["groups"][0]["invoices"][0]
    assert inv["existing_invoice"] is not None  # overlaps the week already billed
    pv = api.post("/billing-run/preview", json={"document_ids": rest, "issue_date": "2026-11-02"}).json()
    inv = pv["groups"][0]["invoices"][0]
    assert inv["existing_invoice"] is None and inv["lines"][0]["quantity"] == "78"


def test_editor_fill_warns_when_period_already_invoiced(api):
    c = api.customer(BL)
    api.upload(c, SOW, TS_A, TS_K)
    r = fill(api, c)
    p = r["proposals"][0]
    assert p["existing_invoice"] is None
    body = save_proposal(api, c, p).json()
    # the editor saves the billing period with the invoice
    api.patch(f"/invoices/{body['id']}", json={"fill_source": {"proposal_label": p["label"], "period_start": r["period_start"],
                                                                 "period_end": r["period_end"]}})
    again = fill(api, c)["proposals"][0]
    assert again["existing_invoice"]["number"] == body["invoice_number"]
    # refilling that same invoice doesn't warn about itself
    self_fill = api.post(f"/customers/{c}/documents/fill-invoice", json={"invoice_id": body["id"]}).json()
    assert self_fill["proposals"][0]["existing_invoice"] is None
    # void invoices don't count (the hours can be billed again)
    api.post(f"/invoices/{body['id']}/status", json={"status": "sent"})
    api.post(f"/invoices/{body['id']}/void", json={"reason": "wrong_details"})
    assert fill(api, c)["proposals"][0]["existing_invoice"] is None


def test_consultant_billed_alone_then_in_group_is_caught(api):
    c = api.customer(BL)
    res = api.upload(c, SOW, TS_A, TS_K)
    ids = {d["original_filename"]: d["id"] for d in res["uploaded"]}
    r = fill(api, c, [ids[SOW], ids[TS_A]])
    p = r["proposals"][0]
    assert p["label"] == "Arjun Mehta"
    body = save_proposal(api, c, p).json()
    api.patch(f"/invoices/{body['id']}", json={"fill_source": {"proposal_label": p["label"], "period_start": p["period_start"],
                                                                 "period_end": p["period_end"]}})
    both = fill(api, c)["proposals"][0]
    assert both["label"] == "All consultants"
    assert both["existing_invoice"]["number"] == body["invoice_number"]  # Arjun's hours are already on it
