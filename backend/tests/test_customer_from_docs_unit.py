"""New Customer -> "Fill from documents": which document each field comes from,
and the checks (own company, consultant, end client, existing customer)."""
from app.core.customer_from_docs import build, looks_like_person
from app.core.document_assign import CustomerKey

OWN = ["Dwellfox LLC"]


def F(v): return {"v": v, "q": str(v)}


def doc(kind, values, sure=True, name=None):
    conf = {}

    def walk(node, prefix=""):
        for k, v in node.items():
            if isinstance(v, dict) and "v" in v:
                conf[prefix + k] = 0.95 if sure else 0.4
            elif isinstance(v, dict):
                walk(v, prefix + k + ".")
            elif isinstance(v, list):
                for i, row in enumerate(v):
                    walk(row, f"{prefix}{k}.{i}.")
    walk(values)
    plain = _plain(values)
    return {"id": kind, "filename": name or f"{kind}.pdf", "doc_type": kind, "values": plain, "confidence": conf}


def _plain(node):
    if isinstance(node, dict):
        return node["v"] if "v" in node and "q" in node else {k: _plain(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_plain(x) for x in node]
    return node


MSA = {"bill_to": {"name": F("Brightline Technologies Inc."), "address": F("1200 Lamar Blvd, Austin, TX 78701")},
       "vendor": {"name": F("Dwellfox LLC")}}
PO = {"bill_to": {"name": F("Brightline Technologies, Inc"), "address": F("4100 Congress Ave, Suite 900, Austin, TX 78745"),
                  "email": F("billing@brightlinetech.com"), "phone": F("+1 (512) 555-0148"), "contact_name": F("Rachel Kim, AP Manager")},
      "invoicing": {"send_to_email": F("ap@brightlinetech.com")},
      "po_number": F("BL-PO-4471"), "currency": F("USD"), "payment_terms_days": F(30),
      "resources": [{"name": F("Arjun Mehta"), "rate": F("72"), "rate_unit": F("hour"), "end_client": F("Northwind Bank")}]}


def test_msa_and_po_merged_each_field_from_the_right_document():
    out = build([doc("po", PO), doc("msa", MSA)], OWN, [])
    f = out["fields"]
    assert f["company"]["value"] == "Brightline Technologies Inc." and f["company"]["source"] == "MSA"
    assert f["email"]["value"] == "ap@brightlinetech.com" and "Send invoices to" in f["email"]["source"]
    assert f["phone"]["value"] == "+1 (512) 555-0148" and f["phone"]["source"] == "PO"
    assert f["name"]["value"] == "Rachel Kim, AP Manager"
    assert f["billing_address"]["value"].startswith("4100 Congress Ave") and f["billing_address"]["source"] == "PO"
    assert "MSA has a different address" in f["billing_address"]["warning"]
    assert f["company"]["warning"] is None and out["existing"] is None
    # prime vendor vs end client: the bill-to is the default choice
    assert [c["company"] for c in out["choices"]] == ["Brightline Technologies Inc.", "Northwind Bank"]
    assert out["choices"][0]["default"] is True and out["choices"][0]["role"] == "sent the PO (bill-to)"
    # named only in an SOW / MSA: not "sent the MSA"
    sow = {**MSA, "resources": PO["resources"]}
    assert build([doc("sow", sow)], OWN, [])["choices"][0]["role"] == "the client in your documents (bill-to)"
    a = out["also_found"]
    assert a["payment_terms_days"] == 30 and a["currency"] == "USD" and a["po_number"] == "BL-PO-4471"
    assert a["consultants"][0]["name"] == "Arjun Mehta" and a["end_client"] == "Northwind Bank"


def test_one_document_is_enough_and_contact_defaults():
    out = build([doc("sow", {"bill_to": {"name": F("Plain Co")}})], OWN, [])
    assert out["fields"]["company"]["value"] == "Plain Co"
    assert out["fields"]["name"]["value"] == "Accounts Payable" and out["fields"]["email"]["value"] is None
    assert out["review_count"] == 0


def test_unsure_values_are_flagged():
    out = build([doc("po", PO, sure=False)], OWN, [])
    assert all(out["fields"][k]["warning"] for k in ("company", "email", "phone"))
    assert out["review_count"] >= 3


def test_consultant_as_bill_to_is_flagged():
    po = {**PO, "bill_to": {"name": F("Arjun Mehta")}}
    out = build([doc("po", po)], OWN, [])
    assert "consultant" in out["fields"]["company"]["warning"]
    assert looks_like_person("Arjun Mehta", ["Arjun Mehta"]) and not looks_like_person("Acme Widgets", ["Arjun Mehta"])


def test_consultant_as_contact_is_flagged():
    po = {**PO, "bill_to": {**PO["bill_to"], "contact_name": F("Arjun Mehta")}}
    out = build([doc("po", po)], OWN, [])
    assert "consultant" in out["fields"]["name"]["warning"]


def test_only_end_client_named_is_not_filled():
    sow = {"resources": [{"name": F("Arjun Mehta"), "end_client": F("Northwind Bank")}]}
    out = build([doc("sow", sow)], OWN, [])
    assert out["fields"]["company"]["value"] is None and "only name the end client" in out["fields"]["company"]["warning"]
    assert out["choices"] == [{"company": "Northwind Bank", "role": "end client (where the consultant works)", "default": False}]


def test_our_own_company_is_never_the_customer():
    po = {"bill_to": {"name": F("Dwellfox LLC")}, "vendor": {"name": F("Brightline Technologies Inc.")}}
    out = build([doc("po", po)], OWN, [])
    assert out["fields"]["company"]["value"] is None and "your own company" in out["fields"]["company"]["warning"]
    # another document names the real customer: that one is used
    out = build([doc("po", po), doc("msa", MSA)], OWN, [])
    assert out["fields"]["company"]["value"] == "Brightline Technologies Inc."


def test_documents_naming_different_companies_warn_and_dont_mix_details():
    other = {"bill_to": {"name": F("Softcom Systems, Inc."), "email": F("ap@softcom.example"), "phone": F("555-0000")}}
    out = build([doc("msa", MSA), doc("po", other)], OWN, [])
    f = out["fields"]
    assert f["company"]["value"] == "Brightline Technologies Inc." and "Softcom" in f["company"]["warning"]
    assert f["email"]["value"] is None and f["phone"]["value"] is None  # Softcom's details aren't Brightline's


def test_existing_customer_by_name_or_email_domain():
    keys = [CustomerKey(id="c1", label="Brightline Technologies Inc.", names=["Brightline Technologies Inc."]),
            CustomerKey(id="c2", label="Softcom", names=["Softcom Systems"], domain="brightlinetech.com")]
    assert build([doc("msa", MSA)], OWN, keys)["existing"] == {"id": "c1", "name": "Brightline Technologies Inc.", "archived": False}
    renamed = {**PO, "bill_to": {**PO["bill_to"], "name": F("BL Tech Holdings")}}
    assert build([doc("po", renamed)], OWN, keys[1:])["existing"]["id"] == "c2"


def test_nothing_found():
    out = build([doc("other", {})], OWN, [])
    assert out["fields"]["company"]["value"] is None and "Couldn't find" in out["fields"]["company"]["warning"]


def test_phone_is_kept_as_written_in_the_document():
    from app.core.document_extract import normalise
    raw = {"document_type": {"v": "po", "q": "PURCHASE ORDER"},
           "bill_to": {"name": {"v": "Northstar", "q": "Northstar"}, "phone": {"v": "1 781 555 0172", "q": "1 781 555 0172"}}}
    v, _ = normalise(raw, "PURCHASE ORDER Bill To Northstar Phone: +1 (781) 555-0172", "text")
    assert v["bill_to"]["phone"] == "+1 (781) 555-0172"
    raw["bill_to"]["phone"] = {"v": "609-333-9000", "q": "609-333-9000"}
    v, _ = normalise(raw, "Phone 609-333-9000", "text")
    assert v["bill_to"]["phone"] == "609-333-9000"


def test_table_row_quotes_with_cell_separators_match_the_pdf_text():
    from app.core.document_extract import normalise
    text = "Consultant Name Role Bill Rate\nRohan Verma Senior React Developer USD 68.00 per hour USD 85.00 per hour"
    raw = {"document_type": {"v": "po", "q": "Consultant Name"},
           "resources": [{"name": {"v": "Rohan Verma", "q": "Rohan Verma | Senior React Developer | USD 68.00 per hour"},
                          "role": {"v": "Senior React Developer", "q": "Rohan Verma | Senior React Developer"},
                          "rate": {"v": "68.00", "q": "Rohan Verma | Senior React Developer | USD 68.00 per hour"},
                          "rate_unit": {"v": "hour", "q": "USD 68.00 per hour"},
                          "overtime_rate": {"v": "85.00", "q": "USD 68.00 per hour | USD 85.00 per hour"}}]}
    _, conf = normalise(raw, text, "text")
    assert all(conf[f"resources.0.{k}"] >= 0.9 for k in ("name", "role", "rate", "overtime_rate")), conf


def test_table_quotes_with_the_column_header_match_the_pdf_text():
    """The AI often quotes a table cell with its column header ("Bill Rate USD
    68.00 per hour"): the header row and the value row are separate lines in the PDF."""
    from app.core.document_extract import normalise
    text = ("Consultant and Rates\nConsultant Name Role Bill Rate Overtime Rate\n"
            "Rohan Verma Senior React Developer USD 68.00 per hour USD 85.00 per hour\nTerms")
    raw = {"document_type": {"v": "po", "q": "Consultant and Rates"},
           "resources": [{"name": {"v": "Rohan Verma", "q": "Consultant Name Rohan Verma"},
                          "role": {"v": "Senior React Developer", "q": "Role Senior React Developer"},
                          "rate": {"v": "68.00", "q": "Bill Rate USD 68.00 per hour"},
                          "rate_unit": {"v": "hour", "q": "Bill Rate USD 68.00 per hour"},
                          "overtime_rate": {"v": "85.00", "q": "Overtime Rate USD 85.00 per hour"},
                          "overtime_rate_unit": {"v": "hour", "q": "Overtime Rate USD 85.00 per hour"}}]}
    _, conf = normalise(raw, text, "text")
    assert all(conf[f"resources.0.{k}"] >= 0.9 for k in
               ("name", "role", "rate", "rate_unit", "overtime_rate", "overtime_rate_unit")), conf
    # still not trusted: words that aren't in the text, or the value row above its header
    raw["resources"][0]["rate"]["q"] = "Bill Rate USD 99.00 per hour"
    raw["resources"][0]["role"]["q"] = "Senior React Developer Bill Rate"
    _, conf = normalise(raw, text, "text")
    assert conf["resources.0.rate"] < 0.75 and conf["resources.0.role"] < 0.9
