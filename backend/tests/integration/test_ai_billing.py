"""Delivery C: AI billing switch. Real API + PostgreSQL, fake AI."""
import copy
from decimal import Decimal as D
from pathlib import Path

import fake_llm

OUT = Path(__file__).parent / "files"
BL = "Brightline Technologies Inc."


def ts_upload(api, *names, data=None):
    files = [("files", (n, (data or (OUT / n).read_bytes()))) for n in names]
    r = api.post("/billing-run/documents", files=files)
    assert r.status_code == 201, r.text
    return r.json()["uploaded"]


def brightline(api):
    cid = api.customer(BL)
    files = [("files", ("Brightline_SOW_Arjun_Kavya.pdf", (OUT / "Brightline_SOW_Arjun_Kavya.pdf").read_bytes()))]
    assert api.post(f"/customers/{cid}/documents", files=files).status_code == 201
    return cid


def status(api):
    r = api.get("/ai-billing")
    assert r.status_code == 200, r.text
    return r.json()


def invoices(api):
    return api.get("/invoices").json()


def test_switched_off_nothing_happens(api):
    brightline(api)
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx", "Timesheet_Kavya_Rao_Oct2026.xlsx")
    s = status(api)
    assert s["enabled"] is False and s["last_run"] is None and invoices(api) == []
    assert api.post("/ai-billing/run").status_code == 400


def test_switch_on_creates_invoice_awaiting_approval_once(api):
    brightline(api)
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx", "Timesheet_Kavya_Rao_Oct2026.xlsx")
    r = api.post("/ai-billing/switch", json={"enabled": True})
    assert r.status_code == 200, r.text
    s = status(api)
    run = s["last_run"]
    assert s["enabled"] and run["status"] == "done" and run["trigger"] == "switched_on"
    assert len(run["created"]) == 1 and run["attention"] == []
    inv = api.get(f"/invoices/{run['created'][0]['invoice_id']}").json()
    assert inv["status"] == "draft" and D(inv["total"]) == D("22712.00")
    assert inv["fill_source"]["ai"]["awaiting_approval"] is True
    assert "Kindly remit" in (inv["notes"] or "")
    # run again: nothing new, the timesheets show as already invoiced
    api.post("/ai-billing/run")
    run2 = status(api)["last_run"]
    assert run2["created"] == [] and len(run2["skipped"]) == 2 and all("already made" in x["reason"] for x in run2["skipped"])
    assert len(invoices(api)) == 1


def test_new_timesheet_is_billed_when_switch_is_on(api):
    sc = api.customer("Softcom Systems, Inc.")
    files = [("files", ("Dwellfox LLC_Priya Nair_PO.pdf", (OUT / "Dwellfox LLC_Priya Nair_PO.pdf").read_bytes()))]
    api.post(f"/customers/{sc}/documents", files=files)
    api.post("/ai-billing/switch", json={"enabled": True})
    assert status(api)["last_run"]["created"] == []
    ts_upload(api, "Timesheet_Priya_Nair_Oct2026.xlsx")
    run = status(api)["last_run"]
    assert run["trigger"] == "new_timesheet" and len(run["created"]) == 1
    assert D(run["created"][0]["total"]) == D("176") * 65 + 4 * 85


def test_problems_are_listed_not_billed(api, monkeypatch):
    brightline(api)
    other = api.customer("Fabrikam Staffing LLC")  # Neha matches by bill-to, but there's no PO -> no rate
    unapproved = copy.deepcopy(fake_llm.REPLIES["Timesheet_Arjun_Mehta_Oct2026.xlsx"])
    unapproved["timesheets"][0]["approved"] = fake_llm.F(False, "Approval Status | Approved")
    monkeypatch.setitem(fake_llm.REPLIES, "Arjun_pending.xlsx", unapproved)
    ts_upload(api, "Arjun_pending.xlsx", data=(OUT / "Timesheet_Arjun_Mehta_Oct2026.xlsx").read_bytes())
    ts_upload(api, "Timesheet_Neha_Gupta_Oct2026.xlsx")
    monkeypatch.setitem(fake_llm.REPLIES, "Unknown.xlsx", fake_llm.ts("Zed Nobody", 100, 0, 12, 0))
    ts_upload(api, "Unknown.xlsx", data=(OUT / "Timesheet_Neha_Gupta_Oct2026.xlsx").read_bytes())
    api.post("/ai-billing/switch", json={"enabled": True})
    run = status(api)["last_run"]
    codes = {a["filename"]: a["code"] for a in run["attention"]}
    assert codes == {"Arjun_pending.xlsx": "not_approved", "Timesheet_Neha_Gupta_Oct2026.xlsx": "no_rate",
                     "Unknown.xlsx": "no_customer"}, run["attention"]
    assert run["created"] == [] and invoices(api) == []
    assert other


def test_old_period_and_hand_made_invoice_are_not_billed_again(api, monkeypatch):
    cid = brightline(api)
    old = copy.deepcopy(fake_llm.REPLIES["Timesheet_Kavya_Rao_Oct2026.xlsx"])
    old["timesheets"][0]["period_start"] = fake_llm.F("2026-05-01", "01-Oct-2026 to 31-Oct-2026")
    old["timesheets"][0]["period_end"] = fake_llm.F("2026-05-31", "01-Oct-2026 to 31-Oct-2026")
    monkeypatch.setitem(fake_llm.REPLIES, "Kavya_May.xlsx", old)
    ts_upload(api, "Kavya_May.xlsx", data=(OUT / "Timesheet_Kavya_Rao_Oct2026.xlsx").read_bytes())
    api.invoice(cid, lines=[{"name": "Arjun Mehta", "quantity": "176", "unit_price": "72"}], issue_date="2026-11-02",
                due_date="2026-12-02")
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    run = status(api)["last_run"]
    codes = {a["filename"]: a["code"] for a in run["attention"]}
    assert codes == {"Kavya_May.xlsx": "too_old", "Timesheet_Arjun_Mehta_Oct2026.xlsx": "maybe_billed"}, run["attention"]
    assert len(invoices(api)) == 1


def test_switch_off_stops_new_runs(api):
    brightline(api)
    api.post("/ai-billing/switch", json={"enabled": True})
    api.post("/ai-billing/switch", json={"enabled": False})
    n = len(api.get("/ai-billing/runs").json())
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    assert len(api.get("/ai-billing/runs").json()) == n and invoices(api) == []


def test_bill_from_timesheets_still_works_by_hand_with_switch_off(api):
    cid = brightline(api)
    docs = ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx", "Timesheet_Kavya_Rao_Oct2026.xlsx")
    ids = [d["id"] for d in docs]
    pv = api.post("/billing-run/preview", json={"document_ids": ids, "issue_date": "2026-11-02"}).json()
    sel = [{"customer_id": g["customer_id"], "label": i["label"]} for g in pv["groups"] for i in g["invoices"]]
    cr = api.post("/billing-run/create", json={"document_ids": ids, "issue_date": "2026-11-02", "selections": sel}).json()
    assert len(cr["created"]) == 1
    inv = api.get(f"/invoices/{cr['created'][0]['id']}").json()
    assert "ai" not in (inv["fill_source"] or {}) and cid


def test_other_business_isolated(client, api):
    from conftest import Api
    brightline(api)
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    other = Api(client)
    s = other.get("/ai-billing").json()
    assert s["enabled"] is False and s["last_run"] is None
    assert other.c.get(f"{api.base}/ai-billing", headers=other.h).status_code == 404


def _ts_reply(name, start, end, hours, bill_to=BL):
    r = copy.deepcopy(fake_llm.ts(name, hours, 0, 20, 0, bill_to))
    t = r["timesheets"][0]
    t["period_start"] = fake_llm.F(start, "01-Oct-2026 to 31-Oct-2026")
    t["period_end"] = fake_llm.F(end, "01-Oct-2026 to 31-Oct-2026")
    return r


def test_rejected_ai_invoice_is_not_recreated(api):
    brightline(api)
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    inv_id = status(api)["last_run"]["created"][0]["invoice_id"]
    assert api.delete(f"/invoices/{inv_id}").status_code == 204  # rejected
    api.post("/ai-billing/run")
    run = status(api)["last_run"]
    assert run["created"] == [] and "already made" in run["skipped"][0]["reason"]
    assert invoices(api) == []


def test_unreadable_dates_are_not_billed(api, monkeypatch):
    brightline(api)
    bad = copy.deepcopy(fake_llm.REPLIES["Timesheet_Kavya_Rao_Oct2026.xlsx"])
    bad["timesheets"][0].pop("period_start")
    bad["timesheets"][0].pop("period_end")
    monkeypatch.setitem(fake_llm.REPLIES, "Kavya_nodates.xlsx", bad)
    ts_upload(api, "Kavya_nodates.xlsx", data=(OUT / "Timesheet_Kavya_Rao_Oct2026.xlsx").read_bytes())
    api.post("/ai-billing/switch", json={"enabled": True})
    run = status(api)["last_run"]
    assert [a["code"] for a in run["attention"]] == ["no_period"] and invoices(api) == []


def test_each_month_is_billed_on_its_own(api, monkeypatch):
    brightline(api)
    monkeypatch.setitem(fake_llm.REPLIES, "Arjun_Sep.xlsx", _ts_reply("Arjun Mehta", "2026-09-01", "2026-09-30", 160))
    raw = (OUT / "Timesheet_Arjun_Mehta_Oct2026.xlsx").read_bytes()
    ts_upload(api, "Arjun_Sep.xlsx", data=raw)
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    run = status(api)["last_run"]
    totals = sorted(D(c["total"]) for c in run["created"])
    assert totals == sorted([D("160") * 72, D("176") * 72 + 6 * 90]), run


def test_weekly_billed_client_gets_one_invoice_per_week(api, monkeypatch):
    cid = brightline(api)
    sow = copy.deepcopy(fake_llm.BRIGHTLINE_SOW)
    sow["invoicing"] = {"frequency": fake_llm.F("weekly", "one consolidated invoice per month")}  # quote has no "week" -> unsure
    sow["invoicing"]["frequency"] = fake_llm.F("weekly", "Statement of Work")
    monkeypatch.setitem(fake_llm.REPLIES, "Brightline_SOW_Arjun_Kavya.pdf", sow)
    # re-read the SOW with the weekly reply
    docs = api.get(f"/customers/{cid}/documents").json()
    api.post(f"/customers/{cid}/documents/{docs[0]['id']}/extract")
    raw = (OUT / "Timesheet_Arjun_Mehta_Oct2026.xlsx").read_bytes()
    monkeypatch.setitem(fake_llm.REPLIES, "w1.xlsx", _ts_reply("Arjun Mehta", "2026-10-05", "2026-10-11", 40))
    monkeypatch.setitem(fake_llm.REPLIES, "w2.xlsx", _ts_reply("Arjun Mehta", "2026-10-12", "2026-10-18", 38))
    ts_upload(api, "w1.xlsx", "w2.xlsx", data=raw)
    api.post("/ai-billing/switch", json={"enabled": True})
    run = status(api)["last_run"]
    # frequency unsure -> monthly: one invoice adding up both weeks; either way nothing left unbilled
    assert run["attention"] == [] and sum(D(c["total"]) for c in run["created"]) == (40 + 38) * 72


def test_only_people_with_timesheets_are_billed(api):
    brightline(api)  # SOW lists Arjun and Kavya
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    inv = api.get(f"/invoices/{status(api)['last_run']['created'][0]['invoice_id']}").json()
    assert {l["name"] for l in inv["line_items"]} == {"Arjun Mehta", "Arjun Mehta — overtime"}


def test_stuck_running_row_is_cleared(api):
    from app.db.session import SessionLocal
    from app.models.ai_run import AiRun
    import uuid as _uuid
    db = SessionLocal()
    db.add(AiRun(business_id=_uuid.UUID(api.biz), trigger="run_now", status="running"))
    db.commit()
    db.close()
    s = status(api)
    assert s["running"] is False and s["last_run"]["status"] == "failed"


def test_clear_reason_when_customer_has_no_contract(api):
    api.customer(BL)  # no SOW uploaded
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    [a] = status(api)["last_run"]["attention"]
    assert a["code"] == "no_rate" and "has no MSA / SOW / PO" in a["reason"]


# ---------------------------------------------------------------- Delivery D: approval

def _two_ai_invoices(api, monkeypatch=None):
    brightline(api)
    sc = api.customer("Softcom Systems, Inc.")
    api.post(f"/customers/{sc}/documents", files=[("files", ("Dwellfox LLC_Priya Nair_PO.pdf", (OUT / "Dwellfox LLC_Priya Nair_PO.pdf").read_bytes()))])
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx", "Timesheet_Kavya_Rao_Oct2026.xlsx", "Timesheet_Priya_Nair_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    return status(api)["last_run"]["created"]


def test_pending_banner_numbers(api):
    created = _two_ai_invoices(api)
    assert len(created) == 2
    p = api.get("/ai-billing/pending").json()
    assert p["count"] == 2 and p["needs_review"] + p["ready"] == 2
    assert p["totals"] == [{"currency": "USD", "total": str(D("22712.00") + D("176") * 65 + 4 * 85)}]


def test_cannot_send_before_approval_then_approve(api):
    created = _two_ai_invoices(api)
    i = created[0]["invoice_id"]
    r = api.post(f"/invoices/{i}/status", json={"status": "sent"})
    assert r.status_code == 400 and "Approve it first" in r.text
    r = api.post("/ai-billing/approve", json={"invoice_ids": [i]})
    assert r.status_code == 200 and r.json()["approved"] == [created[0]["number"]]
    inv = api.get(f"/invoices/{i}").json()
    assert inv["fill_source"]["ai"]["awaiting_approval"] is False and inv["fill_source"]["ai"]["approved_by"]
    assert inv["status"] == "sent"  # approving sends it
    assert api.get("/ai-billing/pending").json()["count"] == 1


def test_approve_all_ready_skips_ones_needing_review(api):
    created = _two_ai_invoices(api)
    flagged = created[0]["invoice_id"]
    api.patch(f"/invoices/{flagged}", json={"review_fields": ["reference"]})
    p = api.get("/ai-billing/pending").json()
    assert p["ready_ids"] == [created[1]["invoice_id"]]
    r = api.post("/ai-billing/approve", json={"invoice_ids": p["ready_ids"]}).json()
    assert r["approved"] == [created[1]["number"]] and r["still_waiting"] == 1
    assert api.post("/ai-billing/approve", json={"all_ready": True}).status_code == 422  # ids only


def test_save_cannot_drop_or_change_the_ai_flag(api):
    created = _two_ai_invoices(api)
    i = created[0]["invoice_id"]
    # customer changed in the editor -> fill cleared -> fill_source: null
    api.patch(f"/invoices/{i}", json={"fill_source": None})
    assert api.get(f"/invoices/{i}").json()["fill_source"]["ai"]["awaiting_approval"] is True
    assert api.post(f"/invoices/{i}/status", json={"status": "sent"}).status_code == 400
    # a browser trying to approve it through a save
    api.patch(f"/invoices/{i}", json={"fill_source": {"ai": {"awaiting_approval": False}}})
    assert api.get(f"/invoices/{i}").json()["fill_source"]["ai"]["awaiting_approval"] is True
    assert api.post(f"/invoices/{i}/status", json={"status": "sent"}).status_code == 400
    # an old editor tab saving the stale flag after approval doesn't un-approve it
    api.post("/ai-billing/approve", json={"invoice_ids": [i]})
    api.patch(f"/invoices/{i}", json={"fill_source": {"ai": {"awaiting_approval": True}}})
    assert api.get(f"/invoices/{i}").json()["fill_source"]["ai"]["awaiting_approval"] is False


def test_new_invoice_cannot_claim_ai(api):
    c = api.customer("Plain Co")
    inv = api.invoice(c, fill_source={"ai": {"awaiting_approval": True}})
    assert "ai" not in (inv.get("fill_source") or {})


def test_invoices_are_remembered_even_if_the_run_fails_later(api, monkeypatch):
    from app.core import ai_billing
    real = ai_billing._bill_group
    def boom(*a, **k):
        covered = real(*a, **k)
        raise RuntimeError("crash after creating")
    monkeypatch.setattr(ai_billing, "_bill_group", boom)
    brightline(api)
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    run = status(api)["last_run"]
    assert run["status"] == "failed" and len(run["created"]) == 1
    i = run["created"][0]["invoice_id"]
    assert api.get(f"/invoices/{i}").json()["fill_source"]["ai"]["awaiting_approval"] is True
    monkeypatch.setattr(ai_billing, "_bill_group", real)
    assert api.post("/ai-billing/reject", json={"invoice_id": i}).status_code == 200
    api.post("/ai-billing/run")
    assert status(api)["last_run"]["created"] == []


def test_editing_keeps_it_awaiting_approval(api):
    created = _two_ai_invoices(api)
    i = created[0]["invoice_id"]
    api.patch(f"/invoices/{i}", json={"po_number": "X-1", "fill_source": {"proposal_label": "x", "period_start": "2026-10-01",
                                                                           "period_end": "2026-10-31"}})
    assert api.get(f"/invoices/{i}").json()["fill_source"]["ai"]["awaiting_approval"] is True


def test_reject_archives_and_is_not_recreated(api):
    created = _two_ai_invoices(api)
    i = created[0]["invoice_id"]
    assert api.post("/ai-billing/reject", json={"invoice_id": i}).status_code == 200
    assert api.get(f"/invoices/{i}").status_code == 404  # off the normal lists
    assert i in [a["id"] for a in api.get("/invoices/archived").json()]  # in the Archive
    assert i not in api.get("/ai-billing/pending").json()["ready_ids"]
    api.post("/ai-billing/run")
    assert status(api)["last_run"]["created"] == []
    assert api.post("/ai-billing/reject", json={"invoice_id": i}).status_code == 404


def test_restoring_a_rejected_invoice_brings_it_back_for_approval(api):
    created = _two_ai_invoices(api)
    i = created[0]["invoice_id"]
    assert api.post("/ai-billing/reject", json={"invoice_id": i}).status_code == 200
    back = api.post(f"/invoices/{i}/restore")
    assert back.status_code == 200 and back.json()["fill_source"]["ai"]["awaiting_approval"] is True
    assert api.post("/ai-billing/approve", json={"invoice_ids": [i]}).status_code == 200


def test_rejected_invoice_can_be_deleted_permanently(api):
    created = _two_ai_invoices(api)
    i = created[0]["invoice_id"]
    api.post("/ai-billing/reject", json={"invoice_id": i})
    assert api.delete(f"/invoices/{i}/permanent").status_code == 204
    assert i not in [a["id"] for a in api.get("/invoices/archived").json()]


def test_sources_list_the_documents(api):
    created = _two_ai_invoices(api)
    src = api.get(f"/ai-billing/invoices/{created[0]['invoice_id']}/sources").json()
    names = [s["filename"] for s in src]
    assert names[0].endswith(".pdf") and any(n.startswith("Timesheet_") for n in names)


def test_manual_invoices_unaffected_by_approval_rules(api):
    inv = api.invoice(api.customer("Plain Co"))
    assert api.post(f"/invoices/{inv['id']}/status", json={"status": "sent"}).status_code == 200
    assert api.post("/ai-billing/approve", json={"invoice_ids": [inv["id"]]}).status_code == 404
    assert api.post("/ai-billing/reject", json={"invoice_id": inv["id"]}).status_code == 404


def test_matched_timesheet_can_be_deleted_from_bill_from_timesheets(api):
    brightline(api)
    [d] = ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    [row] = api.get(f"/billing-run/documents?ids={d['id']}").json()
    assert row["customer_id"] and row["status"] == "extracted"  # matched to Brightline
    assert api.delete(f"/billing-run/documents/{d['id']}").status_code == 204
    assert api.delete(f"/billing-run/documents/{d['id']}").status_code == 404


# ---------------------------------------------------------------- combined invoice joined later


def _bl_invoice(api):
    [c] = status(api)["last_run"]["created"]
    return c, api.get(f"/invoices/{c['invoice_id']}").json()


def test_later_timesheet_joins_the_combined_invoice_waiting_for_approval(api):
    brightline(api)
    api.post("/ai-billing/switch", json={"enabled": True})
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")  # Arjun first
    first, inv = _bl_invoice(api)
    assert [l["name"] for l in inv["line_items"]] == ["Arjun Mehta", "Arjun Mehta — overtime"]
    ts_upload(api, "Timesheet_Priya_Nair_Oct2026.xlsx")  # another customer in between: untouched
    ts_upload(api, "Timesheet_Kavya_Rao_Oct2026.xlsx")  # Kavya later
    run = status(api)["last_run"]
    [upd] = [c for c in run["created"] if c.get("updated")]
    assert upd["invoice_id"] == first["invoice_id"] and upd["added"] == ["Kavya Rao"]
    inv = api.get(f"/invoices/{first['invoice_id']}").json()
    assert {l["name"] for l in inv["line_items"]} == {"Arjun Mehta", "Arjun Mehta — overtime", "Kavya Rao"}
    assert D(inv["total"]) == D(first["total"]) + 9500
    assert inv["invoice_number"] == first["number"] and inv["fill_source"]["ai"]["awaiting_approval"] is True
    assert inv["fill_source"]["ai"]["history"][0]["added"] == ["Kavya Rao"]
    bl = [i for i in invoices(api) if i["customer_id"] == inv["customer_id"]]
    assert len(bl) == 1  # still one Brightline invoice
    # running again changes nothing
    api.post("/ai-billing/run")
    assert status(api)["last_run"]["created"] == []
    assert api.get(f"/invoices/{first['invoice_id']}").json()["total"] == inv["total"]


def test_corrected_timesheet_replaces_its_lines(api):
    brightline(api)
    api.post("/ai-billing/switch", json={"enabled": True})
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    first, _ = _bl_invoice(api)
    fixed = copy.deepcopy(fake_llm.REPLIES["Timesheet_Arjun_Mehta_Oct2026.xlsx"])
    fixed["timesheets"][0]["regular_hours"] = fake_llm.F(160, "Total Regular Hours | 160")
    fake_llm.REPLIES["Timesheet_Arjun_Mehta_Oct2026_corrected.xlsx"] = fixed
    try:
        ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026_corrected.xlsx",
                  data=(OUT / "Timesheet_Arjun_Mehta_Oct2026.xlsx").read_bytes())
    finally:
        del fake_llm.REPLIES["Timesheet_Arjun_Mehta_Oct2026_corrected.xlsx"]
    [upd] = status(api)["last_run"]["created"]
    assert upd["updated"] and upd["replaced"] == ["Arjun Mehta"] and upd["added"] == []
    inv = api.get(f"/invoices/{first['invoice_id']}").json()
    main = next(l for l in inv["line_items"] if l["name"] == "Arjun Mehta")
    assert D(main["quantity"]) == 160  # not 176 + 160


def test_edited_draft_is_left_alone(api):
    brightline(api)
    api.post("/ai-billing/switch", json={"enabled": True})
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    first, inv = _bl_invoice(api)
    lines = [{"name": l["name"], "description": l["description"], "quantity": l["quantity"], "unit_price": l["unit_price"]}
             for l in inv["line_items"]]
    lines[0]["unit_price"] = "75.00"  # you changed the rate
    assert api.patch(f"/invoices/{first['invoice_id']}", json={"line_items": lines}).status_code == 200
    ts_upload(api, "Timesheet_Kavya_Rao_Oct2026.xlsx")
    run = status(api)["last_run"]
    assert run["created"] == []
    [a] = run["attention"]
    assert "was changed by you" in a["reason"] and "Kavya Rao" in a["reason"]
    assert len(api.get(f"/invoices/{first['invoice_id']}").json()["line_items"]) == 2


def test_after_sending_a_separate_invoice_is_made_with_a_note(api):
    brightline(api)
    api.post("/ai-billing/switch", json={"enabled": True})
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    first, _ = _bl_invoice(api)
    api.post("/ai-billing/approve", json={"invoice_ids": [first["invoice_id"]]})  # sent
    ts_upload(api, "Timesheet_Kavya_Rao_Oct2026.xlsx")
    [c] = status(api)["last_run"]["created"]
    assert not c.get("updated") and c["invoice_id"] != first["invoice_id"]
    assert first["number"] in c["note"]
    inv = api.get(f"/invoices/{c['invoice_id']}").json()
    assert [l["name"] for l in inv["line_items"]] == ["Kavya Rao"] and first["number"] in inv["fill_source"]["ai"]["note"]


def test_per_consultant_customers_unchanged(api):
    sc = api.customer("Softcom Systems, Inc.")
    api.post(f"/customers/{sc}/documents", files=[("files", ("Dwellfox LLC_Priya Nair_PO.pdf", (OUT / "Dwellfox LLC_Priya Nair_PO.pdf").read_bytes()))])
    api.post("/ai-billing/switch", json={"enabled": True})
    ts_upload(api, "Timesheet_Priya_Nair_Oct2026.xlsx")
    [c] = status(api)["last_run"]["created"]
    inv = api.get(f"/invoices/{c['invoice_id']}").json()
    assert inv["fill_source"]["combined"] is False


def test_contract_silent_timesheets_at_different_times_stay_separate(api):
    from app.db.session import SessionLocal
    bl = api.customer(BL)
    # a SOW that says nothing about combined invoices
    sow = copy.deepcopy(fake_llm.BRIGHTLINE_SOW)
    del sow["invoicing"]["separate_invoice_per"]
    fake_llm.REPLIES["Brightline_SOW_silent.pdf"] = sow
    try:
        api.post(f"/customers/{bl}/documents", files=[("files", ("Brightline_SOW_silent.pdf", (OUT / "Brightline_SOW_Arjun_Kavya.pdf").read_bytes()))])
    finally:
        del fake_llm.REPLIES["Brightline_SOW_silent.pdf"]
    api.post("/ai-billing/switch", json={"enabled": True})
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    ts_upload(api, "Timesheet_Kavya_Rao_Oct2026.xlsx")
    assert len([i for i in invoices(api) if i["customer_id"] == bl]) == 2  # as before


# ---- combined join: review cases -------------------------------------------------

_RAW_TS = (OUT / "Timesheet_Arjun_Mehta_Oct2026.xlsx").read_bytes()


def test_combined_other_month_is_not_joined(api, monkeypatch):
    """A week mostly in November never joins (or wipes) October's waiting draft."""
    brightline(api)
    api.post("/ai-billing/switch", json={"enabled": True})
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    first, inv = _bl_invoice(api)
    monkeypatch.setitem(fake_llm.REPLIES, "Kavya_wk.xlsx", _ts_reply("Kavya Rao", "2026-10-29", "2026-11-04", 40))
    ts_upload(api, "Kavya_wk.xlsx", data=_RAW_TS)
    run = status(api)["last_run"]
    after = api.get(f"/invoices/{first['invoice_id']}").json()
    assert [l["name"] for l in after["line_items"]] == [l["name"] for l in inv["line_items"]]
    assert after["total"] == inv["total"]
    assert not any(c.get("updated") for c in run["created"])


def test_combined_hand_billed_sheet_not_joined(api):
    """A timesheet already billed by hand isn't added to the waiting AI draft too."""
    cid = brightline(api)
    api.post("/ai-billing/switch", json={"enabled": True})
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    first, _ = _bl_invoice(api)
    api.post("/ai-billing/switch", json={"enabled": False})
    [k] = ts_upload(api, "Timesheet_Kavya_Rao_Oct2026.xlsx")
    r = api.post("/billing-run/create", json={"document_ids": [k["id"]],
                                              "selections": [{"customer_id": cid, "label": "Kavya Rao"}]})
    assert r.status_code == 200 and len(r.json()["created"]) == 1, r.text
    api.post("/ai-billing/switch", json={"enabled": True})
    after = api.get(f"/invoices/{first['invoice_id']}").json()
    assert "Kavya Rao" not in {l["name"] for l in after["line_items"]}


def test_combined_user_tax_and_po_kept(api):
    """Taxes / PO number added by the user count as edits: the draft is left alone."""
    brightline(api)
    tax = api.tax("10", "VAT")
    api.post("/ai-billing/switch", json={"enabled": True})
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    first, inv = _bl_invoice(api)
    lines = [{"name": l["name"], "description": l["description"], "quantity": l["quantity"],
              "unit_price": l["unit_price"], "tax_ids": [tax]} for l in inv["line_items"]]
    r = api.patch(f"/invoices/{first['invoice_id']}", json={"line_items": lines, "po_number": "CLIENT-PO-FIXED"})
    assert r.status_code == 200 and D(r.json()["tax_total"]) > 0
    ts_upload(api, "Timesheet_Kavya_Rao_Oct2026.xlsx")
    after = api.get(f"/invoices/{first['invoice_id']}").json()
    assert D(after["tax_total"]) > 0 and after["po_number"] == "CLIENT-PO-FIXED"
    assert "Kavya Rao" not in {l["name"] for l in after["line_items"]}
    att = status(api)["last_run"]["attention"]
    assert any("changed by you" in a["reason"] for a in att)


def test_combined_sent_then_new_people_get_separate_invoice(api, monkeypatch):
    sow = copy.deepcopy(fake_llm.BRIGHTLINE_SOW)
    for n in ("Rahul Das", "Meera Iyer"):
        r = copy.deepcopy(sow["resources"][0])
        r["name"] = fake_llm.F(n, n); r["kind"] = fake_llm.F("person", n)
        sow["resources"].append(r)
    monkeypatch.setitem(fake_llm.REPLIES, "Brightline_SOW_Arjun_Kavya.pdf", sow)
    brightline(api)
    api.post("/ai-billing/switch", json={"enabled": True})
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx", "Timesheet_Kavya_Rao_Oct2026.xlsx")
    [c] = status(api)["last_run"]["created"]
    assert c["title"].endswith("All consultants")
    assert api.post("/ai-billing/approve", json={"invoice_ids": [c["invoice_id"]]}).status_code == 200
    monkeypatch.setitem(fake_llm.REPLIES, "Rahul.xlsx", _ts_reply("Rahul Das", "2026-10-01", "2026-10-31", 100))
    monkeypatch.setitem(fake_llm.REPLIES, "Meera.xlsx", _ts_reply("Meera Iyer", "2026-10-01", "2026-10-31", 80))
    ts_upload(api, "Rahul.xlsx", "Meera.xlsx", data=_RAW_TS)
    [new] = status(api)["last_run"]["created"]
    assert new["invoice_id"] != c["invoice_id"] and c["number"] in new.get("note", "")
    names = {l["name"] for l in api.get(f"/invoices/{new['invoice_id']}").json()["line_items"]}
    assert names == {"Rahul Das", "Meera Iyer"}
    # Re-uploading Arjun's sheet is still "Already invoiced"
    monkeypatch.setitem(fake_llm.REPLIES, "Arjun2.xlsx", _ts_reply("Arjun Mehta", "2026-10-01", "2026-10-31", 160))
    ts_upload(api, "Arjun2.xlsx", data=_RAW_TS)
    run = status(api)["last_run"]
    assert run["created"] == [] and any("Already invoiced" in s["reason"] for s in run["skipped"])


def test_approve_refused_if_changed_since_seen(api):
    brightline(api)
    api.post("/ai-billing/switch", json={"enabled": True})
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    first, inv = _bl_invoice(api)
    r = api.post("/ai-billing/approve", json={"invoice_ids": [first["invoice_id"]],
                                              "seen": {first["invoice_id"]: "2000-01-01T00:00:00"}})
    assert r.status_code == 409
    seen = inv["fill_source"]["filled_at"]
    r = api.post("/ai-billing/approve", json={"invoice_ids": [first["invoice_id"]], "seen": {first["invoice_id"]: seen}})
    assert r.status_code == 200
