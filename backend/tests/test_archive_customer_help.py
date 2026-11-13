"""Chat: asking how to archive / restore a customer opens the customer guide."""
from app.assistant.howto import TASKS


def guide(q: str):
    return next((slug for slug, rule in TASKS if rule.search(q.lower())), None)


def test_archive_and_restore_customer_questions():
    for q in ("customer archive kaise kare", "how to restore a customer", "archived customer wapas lana", "make a client inactive"):
        assert guide(q) == "customer-delete", q
    assert guide("restore invoice INV-0003") == "archive"
    assert guide("delete customer softcom") == "customer-delete"
