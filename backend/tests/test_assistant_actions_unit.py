"""Phase 3: telling an action request apart from a question, and reading a payment."""
from decimal import Decimal

import pytest

from app.assistant.actions import detect, is_no, is_yes, payment_amount, payment_method
from app.models.payment import PaymentMethod


@pytest.mark.parametrize("q,kind", [
    ("INV-0012 approve kar do", "approve"), ("approve INV-12", "approve"), ("can you approve inv-0004?", "approve"),
    ("saari ready invoices approve karo", "approve"), ("approve all ready invoices for softcom", "approve"),
    ("INV-0004 ko approve karna hai", "approve"),
    ("INV-4 reject karo", "reject"), ("reject INV-0007", "reject"),
    ("restore INV-9", "restore"), ("INV-0009 ko archive se wapas lao", "restore"),
    ("INV-0004 ka 50000 payment aa gaya", "payment"), ("record payment for inv-4", "payment"),
    ("mark INV-3 as paid", "payment"), ("INV-3 paid ho gaya", "payment"),
    ("check mail now", "check_mail"), ("mail check karo", "check_mail"), ("refresh inbox", "check_mail"),
    ("mark the status of invoice that is sent as cancelled", "cancel_invoice"), ("INV-0001 cancel kar do", "cancel_invoice"),
    ("cancel INV-4", "cancel_invoice"), ("mark INV-5 as sent", "mark_sent"), ("INV-5 sent mark kar do", "mark_sent"),
    ("delete INV-0004", "archive"), ("INV-4 archive kar do", "archive"), ("move INV-4 to the archive", "archive"),
    ("priya ka email wala timesheet le lo", "take_file"), ("take the file from email", "take_file"),
    ("delete invoice of softcom systems", "archive"), ("delete the softcom invoice", "archive"), ("yes delete it", "archive"),
    ("softcom ka bill delete karo", "archive"), ("INV-4 archive me daalo", "archive"), ("cancel invoice of softcom", "cancel_invoice"), ("cancel it", "cancel_invoice"),
])
def test_requests(q, kind):
    assert detect(q) == kind


@pytest.mark.parametrize("q", [
    "approve wali invoices", "approved invoices", "invoices waiting for approval", "INV-0004 approve hui kya",
    "rejected invoices", "restored invoices", "INV-9 restore hua kya", "payments received this month",
    "kitna payment aaya", "mail check hua kya", "mail sync ho raha hai na", "email se kya aaya",
    "softcom ki overdue invoices", "INV-0004 ka status", "cancelled invoices", "INV-4 cancel hui kya", "sent invoices",
    "archive me kya hai", "email se kya aaya", "send reminder to plain co", "deleted invoices", "how to delete an invoice", "archive me kaunse bills hai",
])
def test_questions(q):
    assert detect(q) is None


def test_payment_amount_and_method():
    assert payment_amount("<invoice> ka 50000 payment aa gaya") == Decimal("50000")
    assert payment_amount("<invoice> ka 1 50 000 aaya") == Decimal("150000")
    assert payment_amount("12k received for <invoice>") == Decimal("12000")
    assert payment_amount("1.5 lakh aaya") == Decimal("150000")
    assert payment_amount("record payment for <invoice>") is None
    assert payment_method("upi se aaya") == PaymentMethod.UPI
    assert payment_method("neft kiya") == PaymentMethod.BANK_TRANSFER
    assert payment_method("50000 aa gaya") == PaymentMethod.BANK_TRANSFER  # default


def test_reminder_requests():
    from app.assistant.actions import wants_reminders
    assert wants_reminders("send reminder to plain co") and wants_reminders("reminders bhej do")
    assert not wants_reminders("reminder kab jayega") and not wants_reminders("how do reminders work")


def test_customer_fields():
    from app.assistant.actions import customer_fields
    assert customer_fields("add customer Acme Corp, email billing@acme.com, phone +91 98765 43210") == {
        "name": "Acme Corp", "email": "billing@acme.com", "phone": "+91 98765 43210"}
    assert customer_fields("Acme Corp naam ka customer banao")["name"] == "Acme Corp"
    assert customer_fields("customer add karo: Nova Tech")["name"] == "Nova Tech"
    assert customer_fields("new client Orbit Systems Pvt Ltd with email ap@orbit.in") == {
        "name": "Orbit Systems Pvt Ltd", "email": "ap@orbit.in", "phone": None}
    assert customer_fields("add customer")["name"] is None
    assert detect("i want to add customer") == "create_customer" and customer_fields("i want to add customer")["name"] is None
    assert detect("customer add karna hai") == "create_customer" and customer_fields("customer add karna hai")["name"] is None
    assert detect("add customer Acme Corp") == "create_customer" and detect("how to add a customer") is None


def test_yes_no():
    assert is_yes("haan") and is_yes("Yes!") and is_yes("ok") and is_yes("confirm")
    assert is_no("nahi") and is_no("cancel") and is_no("rehne do") and is_no("cancel it")
    assert not is_yes("haan softcom ki invoices dikhao") and not is_no("nahi aaya payment")
