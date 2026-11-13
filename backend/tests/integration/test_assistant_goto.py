"""Chat: asking it to DO something it doesn't do itself gives a button straight
to where that's done (like the search box). Questions about data are unchanged."""
from test_assistant import ask, world


def hrefs(r):
    return [b.get("href") for b in r["reply"]["buttons"] if b.get("href")]


def test_write_requests_get_a_button_to_the_place(api):
    w = world(api)
    cases = {
        "create invoice": "/sales/invoices/new",
        "invoice banao": "/sales/invoices/new",
        "new estimate banao": "/sales/estimates/new",
        "add customer": "/sales/customers?new=1",
        "mailbox connect karo": "/sales/bill-from-timesheets?mail=connect",
        "gmail connect karna hai": "/sales/bill-from-timesheets?mail=connect",
        "check mail now": "/sales/bill-from-timesheets?mail=settings",
        "timesheet upload karni hai": "/sales/bill-from-timesheets",
        "documents upload karo": "/sales/documents",
        "record payment": "/sales/invoices?tab=unpaid",
        "send invoice": "/sales/invoices?tab=draft",
    }
    for q, href in cases.items():
        r = ask(api, q)
        assert hrefs(r)[0] == href, (q, hrefs(r), r["intent"])
    r = ask(api, "plain co ke liye invoice banao")
    assert hrefs(r)[0] == f"/sales/invoices/new?customer={w['plain']}" and "Plain Co" in r["reply"]["buttons"][0]["label"]
    r = ask(api, "edit customer softcom")
    assert hrefs(r)[0] == f"/sales/customers/{w['softcom']}"
    no = w["plain_invoice"]["invoice_number"]
    r = ask(api, f"edit {no}")
    assert hrefs(r)[0] == f"/sales/invoices/{w['plain_invoice']['id']}"
    r = ask(api, "how do I set up an app password")
    assert "/sales/bill-from-timesheets?mail=guide" in hrefs(r)


def test_questions_about_data_are_not_turned_into_buttons(api):
    world(api)
    for q, intent in [("kaunsa mailbox connected hai", "email_intake"), ("AI ne kaunse invoice banaye", "approval_pending"),
                      ("kaunse documents upload hue", "documents"), ("overdue invoices list karo", "overdue_invoices")]:
        assert ask(api, q)["intent"] == intent, q
    assert ask(api, "invoice kaise banaye")["intent"] == "help"
