"""New Customer -> "Fill from documents": upload, read, preview, create; the
documents are filed under the new customer (and show on the Documents page).
Real API + PostgreSQL, fake AI, real PDF files."""
import io

import fake_llm
from fake_llm import F
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


def pdf(*lines: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = 800
    for line in lines:
        c.drawString(40, y, line)
        y -= 18
    c.save()
    return buf.getvalue()


MSA_TEXT = ("MASTER SERVICE AGREEMENT", "between Brightline Technologies Inc. with offices at 1200 Lamar Blvd, Austin, TX 78701",
            "and Dwellfox LLC (Vendor)")
PO_TEXT = ("PURCHASE ORDER No. BL-PO-4471", "Bill To: Brightline Technologies Inc.", "4100 Congress Ave, Suite 900, Austin, TX 78745",
           "Send invoices to: ap@brightlinetech.com", "AP Contact: Rachel Kim", "Phone: +1 (512) 555-0148",
           "Consultant: Arjun Mehta  Rate: USD 72 per hour", "End Client: Northwind Bank", "Payment Terms: Net 30")
MSA = {"document_type": F("msa", "MASTER SERVICE AGREEMENT"),
       "bill_to": {"name": F("Brightline Technologies Inc.", "between Brightline Technologies Inc."),
                   "address": F("1200 Lamar Blvd, Austin, TX 78701", "1200 Lamar Blvd, Austin, TX 78701")},
       "vendor": {"name": F("Dwellfox LLC", "Dwellfox LLC (Vendor)")}}
PO = {"document_type": F("po", "PURCHASE ORDER"),
      "bill_to": {"name": F("Brightline Technologies Inc.", "Bill To: Brightline Technologies Inc."),
                  "address": F("4100 Congress Ave, Suite 900, Austin, TX 78745", "4100 Congress Ave, Suite 900, Austin, TX 78745"),
                  "contact_name": F("Rachel Kim", "AP Contact: Rachel Kim"), "phone": F("+1 (512) 555-0148", "+1 (512) 555-0148")},
      "invoicing": {"send_to_email": F("ap@brightlinetech.com", "ap@brightlinetech.com")},
      "po_number": F("BL-PO-4471", "BL-PO-4471"), "currency": F("USD", "USD 72 per hour"), "payment_terms_days": F(30, "Net 30"),
      "resources": [{"name": F("Arjun Mehta", "Consultant: Arjun Mehta"), "kind": F("person", "Arjun Mehta"),
                     "rate": F("72", "USD 72 per hour"), "rate_unit": F("hour", "72 per hour"),
                     "end_client": F("Northwind Bank", "End Client: Northwind Bank")}]}


def upload(api, monkeypatch, docs: dict) -> list[str]:
    for name, (text, reply) in docs.items():
        monkeypatch.setitem(fake_llm.REPLIES, name, reply)
    r = api.post("/document-inbox", files=[("files", (n, pdf(*t))) for n, (t, _) in docs.items()])
    assert r.status_code == 201, r.text
    return [d["id"] for d in r.json()["uploaded"]]


def draft(api, ids):
    r = api.post("/document-inbox/customer-draft", json={"document_ids": ids})
    assert r.status_code == 200, r.text
    return r.json()


def test_fill_from_msa_and_po_then_create(api, monkeypatch):
    ids = upload(api, monkeypatch, {"BL_MSA.pdf": (MSA_TEXT, MSA), "BL_PO.pdf": (PO_TEXT, PO)})
    d = draft(api, ids)
    assert d["state"] == "ready" and {x["doc_type"] for x in d["documents"]} == {"msa", "po"}
    f = d["fields"]
    assert f["company"] == {**f["company"], "value": "Brightline Technologies Inc.", "source": "MSA"}
    assert f["email"]["value"] == "ap@brightlinetech.com" and f["phone"]["value"] == "+1 (512) 555-0148"
    assert f["name"]["value"] == "Rachel Kim" and f["billing_address"]["value"].startswith("4100 Congress")
    assert "different address" in f["billing_address"]["warning"]
    assert [c["company"] for c in d["choices"]] == ["Brightline Technologies Inc.", "Northwind Bank"]
    assert d["existing"] is None and d["also_found"]["po_number"] == "BL-PO-4471"

    body = {"document_ids": ids, "company": f["company"]["value"], "name": f["name"]["value"], "email": f["email"]["value"],
            "phone": f["phone"]["value"], "billing_address": f["billing_address"]["value"]}
    r = api.post("/document-inbox/create-customer-from-documents", json=body)
    assert r.status_code == 200, r.text
    cid = r.json()["customer_id"]
    c = api.get(f"/customers/{cid}").json()
    assert c["company"] == "Brightline Technologies Inc." and c["phone"] == "+1 (512) 555-0148" and c["email"] == "ap@brightlinetech.com"
    # filed under the customer: on its Documents tab and on the Documents page
    tab = api.get(f"/customers/{cid}/documents").json()
    tab = tab.get("documents", tab) if isinstance(tab, dict) else tab
    assert {x["original_filename"] for x in tab} == {"BL_MSA.pdf", "BL_PO.pdf"}
    page = {x["original_filename"]: x for x in api.get("/document-inbox").json()}
    assert page["BL_PO.pdf"]["customer_id"] == cid and page["BL_PO.pdf"]["state"] == "assigned"
    # the same company again: no duplicate
    r = api.post("/document-inbox/create-customer-from-documents", json=body)
    assert r.status_code == 409 and "already a customer" in r.json()["detail"]
    # a later document for them is filed by itself, and the draft says "already a customer"
    ids2 = upload(api, monkeypatch, {"BL_PO_2.pdf": (PO_TEXT, PO)})
    d2 = draft(api, ids2)
    assert d2["existing"] == {"id": cid, "name": "Brightline Technologies Inc.", "archived": False}
    assert {x["original_filename"]: x for x in api.get("/document-inbox").json()}["BL_PO_2.pdf"]["customer_id"] == cid


def test_waiting_documents_for_the_same_company_are_filed_too(api, monkeypatch):
    waiting = upload(api, monkeypatch, {"BL_MSA_waiting.pdf": (MSA_TEXT, MSA)})
    assert {x["original_filename"]: x for x in api.get("/document-inbox").json()}["BL_MSA_waiting.pdf"]["state"] == "new_customer"
    ids = upload(api, monkeypatch, {"BL_PO_new.pdf": (PO_TEXT, PO)})
    r = api.post("/document-inbox/create-customer-from-documents",
                 json={"document_ids": ids, "company": "Brightline Technologies Inc.", "name": "Rachel Kim"})
    assert r.status_code == 200 and r.json()["also_filed"] >= 1
    page = {x["original_filename"]: x for x in api.get("/document-inbox").json()}
    assert page["BL_MSA_waiting.pdf"]["customer_id"] == r.json()["customer_id"]


def test_consultant_end_client_and_own_company_checks(api, monkeypatch):
    person = {**PO, "bill_to": {"name": F("Arjun Mehta", "Consultant: Arjun Mehta")}}
    d = draft(api, upload(api, monkeypatch, {"P1.pdf": (PO_TEXT, person)}))
    assert "consultant" in d["fields"]["company"]["warning"]
    only_end = {"document_type": F("po", "PURCHASE ORDER"), "resources": PO["resources"]}
    d = draft(api, upload(api, monkeypatch, {"P2.pdf": (PO_TEXT, only_end)}))
    assert d["fields"]["company"]["value"] is None and "end client" in d["fields"]["company"]["warning"]
    assert d["choices"][0]["company"] == "Northwind Bank"
    own = {"document_type": F("po", "PURCHASE ORDER"), "bill_to": {"name": F("Dwellfox LLC", "Dwellfox LLC (Vendor)")}}
    d = draft(api, upload(api, monkeypatch, {"P3.pdf": (MSA_TEXT, own)}))
    assert d["fields"]["company"]["value"] is None and "own company" in d["fields"]["company"]["warning"]
    r = api.post("/document-inbox/create-customer-from-documents",
                 json={"document_ids": [d["documents"][0]["id"]], "company": "Dwellfox LLC", "name": "AP"})
    assert r.status_code == 400 and "own company" in r.json()["detail"]


def test_ai_off_documents_leave_the_form_to_fill(api, monkeypatch):
    from app.core import llm
    monkeypatch.setattr(llm, "is_enabled", lambda: False)
    ids = upload(api, monkeypatch, {"OFF.pdf": (MSA_TEXT, MSA)})
    d = draft(api, ids)
    assert d["state"] == "ready" and d["documents"][0]["status"] != "extracted"
    assert "fill in the details yourself" in d["note"] and d["fields"]["company"]["value"] is None


def test_documents_of_another_business_are_refused(client, api, monkeypatch):
    from conftest import Api
    ids = upload(api, monkeypatch, {"MINE.pdf": (MSA_TEXT, MSA)})
    other = Api(client)
    assert other.post("/document-inbox/customer-draft", json={"document_ids": ids}).status_code == 404
    assert other.post("/document-inbox/create-customer-from-documents",
                      json={"document_ids": ids, "company": "X Corp", "name": "AP"}).status_code == 404
