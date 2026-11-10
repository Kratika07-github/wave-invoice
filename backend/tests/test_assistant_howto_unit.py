"""Which guide a task wording means (app/assistant/howto.py)."""
import pytest

from app.assistant import howto as H


@pytest.mark.parametrize("q,slug", [
    ("delete customer softcom", "customer-delete"), ("customer kaise add kare", "customer-add"),
    ("customer ka email change karna hai", "customer-edit"), ("edit INV-0003", "invoice-edit"),
    ("duplicate INV-0003", "invoice-duplicate"), ("how do I mark an invoice as sent", "mark-sent"),
    ("invoice cancel kaise kare", "cancel-invoice"), ("payment galat record ho gaya", "delete-payment"),
    ("how to record payment", "record-payment"), ("how do I delete an invoice", "archive"),
    ("invoice email kaise bheje", "send-invoice"), ("reminder mail kab jayenge", "payment-reminders"),
])
def test_task_guide(q, slug):
    assert H.task_guide(q) == slug


@pytest.mark.parametrize("q", ["softcom ki invoices", "payment terms kya hai", "payments received this month",
                               "overdue invoices", "customer details"])
def test_not_a_task(q):
    assert H.task_guide(q) is None


def test_invoice_of_a_customer_is_about_the_invoice():
    assert H.task_guide("delete invoice of softcom", "delete invoice of <customer>") == "archive"
    assert H.task_guide("edit softcom details", "edit <customer> details") == "customer-edit"


def test_follow_ups():
    assert H.follow_up_guide("aur delete kaise kare?", "customer-add") == "customer-delete"
    assert H.follow_up_guide("and edit?", "customer-delete") == "customer-edit"
    assert H.follow_up_guide("aur cancel?", "invoice-edit") == "cancel-invoice"
    assert H.follow_up_guide("overdue invoices", "customer-add") is None
    assert H.follow_up_guide("ok thanks", "customer-add") is None
    assert H.follow_up_guide("aur delete?", None) is None
