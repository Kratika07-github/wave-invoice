"""Guides for app tasks: customers (add / edit / delete), invoice edit / duplicate /
mark sent / cancel, removing a wrong payment; and follow-ups between guides."""
import pytest

from test_assistant import ask, world

HOW = [
    # customer-add
    ("how do I add a customer", "customer-add"), ("customer kaise add kare", "customer-add"),
    ("naya customer kaise banaye", "customer-add"), ("how can i create a new client", "customer-add"),
    ("customer add karne ka tarika", "customer-add"),
    # customer-edit
    ("how to edit a customer", "customer-edit"), ("customer ki details kaise badle", "customer-edit"),
    ("how do I change a customer's email", "customer-edit"), ("customer ka address kaise update kare", "customer-edit"),
    ("customer ka phone number kaise change kare", "customer-edit"),
    # customer-delete
    ("how do I delete a customer", "customer-delete"), ("customer kaise delete kare", "customer-delete"),
    ("how to remove a client", "customer-delete"), ("customer delete kyu nahi ho raha", "customer-delete"),
    # invoice-edit
    ("how do I edit an invoice", "invoice-edit"), ("invoice kaise edit kare", "invoice-edit"),
    ("how to change the amount on an invoice", "invoice-edit"), ("invoice me line kaise add kare", "invoice-edit"),
    ("INV-0003 kaise edit kare", "invoice-edit"), ("invoice ki date kaise badle", "invoice-edit"),
    # invoice-duplicate
    ("how do I duplicate an invoice", "invoice-duplicate"), ("invoice ki copy kaise banaye", "invoice-duplicate"),
    ("how to copy an invoice", "invoice-duplicate"),
    # mark-sent
    ("how do I mark an invoice as sent", "mark-sent"), ("invoice ko sent kaise kare", "mark-sent"),
    ("draft se sent kaise kare", "mark-sent"), ("invoice ka status kaise badle", "mark-sent"),
    # cancel-invoice
    ("how do I cancel an invoice", "cancel-invoice"), ("invoice cancel kaise kare", "cancel-invoice"),
    ("cancel karne se kya hota hai", "cancel-invoice"), ("how to void an invoice", "cancel-invoice"),
    # delete-payment
    ("how do I delete a payment", "delete-payment"), ("payment galat record ho gaya kya karu", "delete-payment"),
    ("how to remove a wrong payment", "delete-payment"), ("payment kaise hatau", "delete-payment"),
    # more wordings people use
    ("customer ka email galat hai kaise theek karu", "customer-edit"), ("kya main paid invoice edit kar sakta hu", "invoice-edit"),
    ("how can i make a copy of last month's invoice", "invoice-duplicate"), ("galti se payment add ho gaya", "delete-payment"),
    ("can I undo a cancelled invoice", "cancel-invoice"), ("cancelled invoice wapas kaise laye", "cancel-invoice"),
    ("delete karne aur cancel karne me kya fark hai", "cancel-invoice"), ("what happens if i cancel an invoice", "cancel-invoice"),
    ("how to add new client", "customer-add"), ("customer ka billing address kahan change hota hai", "customer-edit"),
    ("invoice me hours galat hai kaise change karu", "invoice-edit"), ("duplicate invoice kaise banti hai", "invoice-duplicate"),
    ("how to send invoice to customer", "send-invoice"), ("invoice email kaise bheje", "send-invoice"),
    ("how do payment reminders work", "payment-reminders"), ("reminder mail kab jayenge", "payment-reminders"),
    ("reminder kaise band kare", "payment-reminders"),
    # existing guides still win for their own questions
    ("how to record payment", "record-payment"), ("payment kaise add kare", "record-payment"),
    ("how do I delete an invoice", "archive"), ("restore kaise kare", "archive"),
    ("sent invoice delete kaise kare", "cancel-invoice"), ("void kaise kare", "cancel-invoice"),
    ("galat invoice bhej di wapas kaise lu", "cancel-invoice"), ("what does void mean", "cancel-invoice"),
    ("how to create invoice", "create-invoice"), ("app password kya hai", "app-password"),
]


@pytest.mark.parametrize("q,slug", HOW)
def test_how_questions_get_the_right_guide(api, q, slug):
    r = ask(api, q)
    assert r["intent"] == "help" and r["state"].get("help_topic") == slug, (q, r["intent"], r["state"].get("help_topic"), r["reply"]["text"][:60])


def test_new_guides_read_well(api):
    r = ask(api, "how do I add a customer")
    t = r["reply"]["text"]
    assert t.startswith("**Add a customer**") and "New Customer" in t and "Create Customer" in t
    assert any(b.get("href") == "/sales/customers" for b in r["reply"]["buttons"])
    assert {b["ask"]["slots"]["topic"] for b in r["reply"]["buttons"] if b.get("ask")} >= {"customer-edit"}
    t = ask(api, "how do I delete a customer")["reply"]["text"]
    assert "Delete Customer" in t and "can't be deleted" in t
    t = ask(api, "how do I cancel an invoice")["reply"]["text"]
    assert "can't be undone" in t and "Void Invoice" in t and "Duplicate" in t
    t = ask(api, "how do I delete a payment")["reply"]["text"]
    assert "no button to remove a recorded payment" in t


REQUESTS = [("delete customer softcom", "customer-delete"), ("remove this client", "customer-delete"),
            ("edit customer softcom", "customer-edit"), ("customer ka email change karna hai", "customer-edit"),
            ("change softcom's address", None),  # no "customer" word: not a guide request (answered otherwise)
            ("edit INV-0003", "invoice-edit"), ("INV-0003 me rate galat hai", "invoice-edit"),
            ("duplicate INV-0003", "invoice-duplicate"), ("copy invoice INV-0003", "invoice-duplicate"),
            ("delete payment of INV-0003", "delete-payment"), ("payment galat record ho gaya", "delete-payment"),
            ("remove the payment", "delete-payment"), ("I want to edit softcom details", "customer-edit"),
            ("customer hatana hai", "customer-delete"), ("client ki details update karni hai", "customer-edit"),
            ("i entered the wrong payment amount", "delete-payment")]


@pytest.mark.parametrize("q,slug", REQUESTS)
def test_requests_chat_cant_do_get_the_guide(api, q, slug):
    world(api)
    before = api.get("/invoices").json()
    r = ask(api, q)
    if slug:
        assert r["intent"] == "help" and r["state"].get("help_topic") == slug, (q, r["intent"], r["reply"]["text"][:80])
        assert r["reply"]["text"].startswith("I can't do that from chat")
    assert api.get("/invoices").json() == before


def test_follow_ups_between_guides(api):
    r = ask(api, "how do I add a customer")
    r = ask(api, "aur delete kaise kare?", state=r["state"])
    assert r["state"]["help_topic"] == "customer-delete", r["reply"]["text"][:60]
    r = ask(api, "and edit?", state=r["state"])
    assert r["state"]["help_topic"] == "customer-edit"
    r = ask(api, "how do I edit an invoice")
    r = ask(api, "aur duplicate kaise kare", state=r["state"])
    assert r["state"]["help_topic"] == "invoice-duplicate"
    r = ask(api, "and cancel?", state=r["state"])
    assert r["state"]["help_topic"] == "cancel-invoice"
    r = ask(api, "aur delete?", state=r["state"])
    assert r["state"]["help_topic"] == "archive"
    r = ask(api, "how to record payment")
    r = ask(api, "aur delete kaise kare", state=r["state"])
    assert r["state"]["help_topic"] == "delete-payment"


def test_guides_dont_hijack_questions_or_actions(api):
    w = world(api)
    for q, want in [("softcom ki invoices", "invoice_list"), ("which customers owe me money", None),
                    ("softcom ke payment terms", "customer_terms"), ("payments received this month", "payments_received"),
                    ("customer details of softcom", "customer_details"), ("overdue invoices", "overdue_invoices"),
                    ("payment terms galat hai", None)]:
        r = ask(api, q)
        assert r["intent"] != "help" or q == "payment terms galat hai", (q, r["intent"], r["state"].get("help_topic"))
        if want:
            assert r["intent"] == want, (q, r["intent"])
    # after a guide, a normal question is answered normally
    r = ask(api, "how do I add a customer")
    r = ask(api, "overdue invoices", state=r["state"])
    assert r["intent"] == "overdue_invoices"
    r = ask(api, "how do I add a customer")
    r = ask(api, "softcom ki invoices", state=r["state"])
    assert r["intent"] == "invoice_list"
    # actions chat does still run as actions
    no = w["plain_invoice"]["invoice_number"]
    r = ask(api, f"cancel {no}")  # voiding needs a reason: chat shows how, in the app
    assert "Void Invoice" in r["reply"]["text"] and r["state"].get("help_topic") == "cancel-invoice"
    assert ask(api, f"delete {no}")["intent"] == "action_archive"
    assert ask(api, "delete invoice of softcom systems")["intent"] == "action_archive"
    r = ask(api, "softcom ka email galat hai kaise theek karu")
    assert r["state"].get("help_topic") == "customer-edit"
