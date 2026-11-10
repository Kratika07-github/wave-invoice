"""Chat page context (Phase 4): which wordings mean "the invoice / customer on this page"."""
from app.assistant import page as P


def test_this_invoice_wordings():
    for q in ("iski pdf do", "isko approve karo", "ye kab due hai", "this invoice status", "is bill ka amount",
              "this one", "iska status kya hai"):
        assert P.means_this_invoice(q), q
    for q in ("overdue invoices", "this month payments", "ye sab invoices dikhao", "is mahine ka revenue",
              "approve all", "list of bills"):
        assert not P.means_this_invoice(q), q


def test_this_customer_wordings():
    assert P.THIS_CUSTOMER.search("is customer ki invoice")
    assert P.THIS_CUSTOMER.search("this client ka payment terms")
    assert not P.THIS_CUSTOMER.search("customer list")


def test_no_page_sent_changes_nothing():
    st = {"invoice": "INV-0003"}
    assert P.apply(None, None, st, None) is st


def test_same_page_changes_nothing():
    st = {"page": "/sales/invoices", "invoice": "INV-0003"}
    assert P.apply(None, None, st, "/sales/invoices") is st


def test_leaving_a_page_forgets_only_what_it_put_there():
    st = {"page": "/sales/invoices/x", "page_invoice": "INV-0004", "invoice": "INV-0004", "intent": "invoice_detail"}
    out = P.apply(None, None, st, "/")
    assert out == {"page": "/", "intent": "invoice_detail"}
    st = {"page": "/sales/invoices/x", "page_invoice": "INV-0004", "invoice": "INV-0002"}  # chat moved on
    assert P.apply(None, None, st, "/")["invoice"] == "INV-0002"


def test_keep_carries_page_keys():
    old = {"page": "/", "page_invoice": "INV-1", "invoice": "INV-1"}
    assert P.keep(old, {"intent": "x"}) == {"intent": "x", "page": "/", "page_invoice": "INV-1"}
    assert P.on_open_invoice(old) == "INV-1"
    assert P.on_open_invoice({**old, "invoice": "INV-2"}) is None
