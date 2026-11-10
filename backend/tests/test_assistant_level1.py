"""Assistant Level 1 (no database): names / months / invoice numbers are
picked out, and common questions map to the right intent."""
from datetime import date

from app.assistant.matcher import help_topics, is_how_question, score_help, score_intents
from app.assistant.normalize import normalize
from app.assistant.slots import extract

TODAY = date(2026, 11, 4)
CUSTOMERS = [("c1", ["Softcom Systems, Inc."]), ("c2", ["Brightline Technologies Inc."]), ("c3", ["PCB Apps, LLC"])]
PEOPLE = ["Priya Nair", "Arjun Mehta", "Kavya Rao", "Jamal Zaidi"]


def ex(q):
    return extract(q, TODAY, CUSTOMERS, PEOPLE)


def test_slots():
    s = ex("softcomm ki overdue invoices")  # typo still matches
    assert s.customer_id == "c1" and s.status == "overdue" and "<customer>" in s.text
    assert ex("INV-4 dikhao").invoice == "INV-0004"
    assert ex("invoice #12").invoice == "INV-0012"
    assert ex("October mein kitna bill hua").month == (2026, 10)
    assert ex("pichle mahine ki timesheets").month == (2026, 10)
    assert ex("is mahine ka billing").month == (2026, 11)
    assert ex("dec 2025 ki invoices").month == (2025, 12)
    assert ex("jamal ka bill kyun nahi bana").person == "Jamal Zaidi"
    assert ex("priya nair ne kitne ghante").person == "Priya Nair"
    assert ex("is hafte kitna paisa aaya").period[2] == "this week"
    assert ex("60 din se purana").days == 60


def top(q):
    return score_intents(ex(q).text)[0].name


def test_common_questions():
    cases = {
        "overdue invoices dikhao": "overdue_invoices", "kaunsi invoice approve karni hai": "approval_pending",
        "softcom ki invoices": "invoice_list", "archive mein kya hai": "archived_invoices",
        "INV-0004 ka status": "invoice_detail", "kiski timesheet nahi aayi": "timesheets_missing",
        "jamal ka bill kyun nahi bana": "why_not_billed", "priya ne kitne ghante kaam kiya": "hours_worked",
        "kitna paisa aana baaki hai": "receivables", "october mein kitna bill hua": "month_summary",
        "priya ka rate kya hai": "consultant_rate", "softcom ke payment terms": "customer_terms",
        "kiska contract khatam ho raha hai": "contract_expiry", "mail se kya aaya": "email_intake",
    }
    for q, want in cases.items():
        assert top(q) == want, (q, top(q))


def test_help():
    assert len(help_topics()) >= 20
    assert is_how_question(normalize("gmail app password kaise banaye"))
    assert not is_how_question(normalize("priya ka rate kya hai"), has_slots=True)
    assert score_help(normalize("gmail app password kaise banaye"))[0][0].slug == "app-password"
    assert score_help(normalize("reject karne se kya hota hai"))[0][0].slug == "reject"


def test_month_summary_buttons():
    from app.assistant.replies import summary_reply
    nothing_sent = {"count": 0, "drafts": 2, "draft_total": "$10.00", "month": "November 2026", "total": "$0.00",
                    "by_person": [], "by_customer": []}
    labels = [b["label"] for b in summary_reply(nothing_sent, None, False)["buttons"]]
    assert "By consultant" not in labels  # nothing sent: nothing to split
    sent = {**nothing_sent, "count": 1, "total": "$5.00", "by_customer": [{"name": "Softcom", "amount": "$5.00"}]}
    assert summary_reply(sent, None, False)["buttons"][0]["label"] == "By consultant"


def test_documents_question():
    assert top("tell me which documents are present") == "documents"
    assert top("kaunse PO upload hue") == "documents"
    assert top("INV-0004 kis timesheet se bani") == "invoice_sources"


def test_customer_question():
    assert top("tell me about customer details") == "customer_details"
    assert top("softcom ki details") == "customer_details"
    assert top("softcom ke payment terms") == "customer_terms"


def test_dates_and_search_slots():
    s = ex("2 nov se 7 nov tak ki invoices")
    assert s.period[:2] == (date(2026, 11, 2), date(2026, 11, 7)) and s.month is None
    s = ex("31 oct ki invoices")
    assert s.period[:2] == (date(2026, 10, 31), date(2026, 10, 31))
    assert ex("invoices from 1 oct to 15 oct").period[:2] == (date(2026, 10, 1), date(2026, 10, 15))
    assert ex("november ki invoices").month == (2026, 11)  # a whole month stays a month
    assert ex("PO-SS-2026-118 wali invoice").po == "po-ss-2026-118"
    assert str(ex("11780 wali invoice").amount) == "11780"
    assert ex("december 2025 ki invoices").amount is None
    assert ex("60 din se purane").days == 60


def test_find_a_named_document():
    docs = [(1, "Dwellfox LLC_Priya Nair_PO.pdf"), (2, "Timesheet_Priya_Nair_Oct2026.xlsx"), (3, "Brightline_SOW_Arjun_Kavya.pdf")]
    s = extract("explain me what is there in dwellfox llc_priya nair_po document", TODAY, CUSTOMERS, PEOPLE, docs)
    assert s.document_id == 1 and "<document>" in s.text and s.person is None
    assert extract("brightline sow details", TODAY, CUSTOMERS, PEOPLE, docs).document_id == 3
    assert extract("priya ka rate kya hai", TODAY, CUSTOMERS, PEOPLE, docs).document_id is None
