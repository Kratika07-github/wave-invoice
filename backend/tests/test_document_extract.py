"""AI extraction: normalising the model's JSON and scoring confidence.
The LLM is never called here — replies are canned."""

import json

from app.core import document_extract as dx
from app.core import llm

PO_TEXT = """Purchase Order
Softcom Systems, Inc., is pleased to confirm the acceptance of the Software Professional Named
below, for on-site software consulting services:
Name : Syed Muhammad Asim
Target Start Date: September 3rd, 2020 (Tentative, Subject to BGV completion)
Client Name : Experis/NEC
Location : Arlington, VA/Remote
Rate : $70.00 per hour
Duration : 6 months + extendible with client approval
Payment Terms : Net 35 days
Role : Project Manager
Invoicing: Vendor will invoice SOFTCOM once in every month (from the first day till the last day of
the month) with Client approved/signed Time Sheets.
Note: For all invoicing, timesheets and accounting related matters please email accounts-
dept@softcomsystems.com"""


def F(v, q):
    return {"v": v, "q": q}


GOOD_REPLY = {
    "document_type": F("po", "Purchase Order"),
    "bill_to": {"name": F("Softcom Systems, Inc.", "Softcom Systems, Inc., is pleased")},
    "currency": F("USD", "Rate : $70.00 per hour"),
    "payment_terms_days": F(35, "Payment Terms : Net 35 days"),
    "invoicing": {
        "frequency": F("monthly", "invoice SOFTCOM once in every month"),
        "send_to_email": F("accounts-dept@softcomsystems.com", "accounts-\ndept@softcomsystems.com"),
    },
    "resources": [
        {
            "name": F("Syed Muhammad Asim", "Name : Syed Muhammad Asim"),
            "role": F("Project Manager", "Role : Project Manager"),
            "rate": F("70.00", "Rate : $70.00 per hour"),
            "rate_unit": F("hourly", "per hour"),
            "start_date": F("2020-09-03", "Target Start Date: September 3rd, 2020"),
            "end_client": F("Experis/NEC", "Client Name : Experis/NEC"),
        }
    ],
}


def test_good_reply_is_all_high_confidence():
    values, conf = dx.normalise(GOOD_REPLY, PO_TEXT)
    r = values["resources"][0]
    assert r["rate"] == "70.00"
    assert r["rate_unit"] == "hour"  # "hourly" normalised
    assert values["payment_terms_days"] == 35
    assert values["currency"] == "USD"
    assert values["document_type"] == "po"
    assert dx.low_confidence_paths(conf) == []
    # quotes are kept as evidence, server-side
    assert values["evidence"]["resources.0.rate"] == "Rate : $70.00 per hour"


def test_invented_quote_is_low():
    reply = {"payment_terms_days": F(45, "Payment within 45 days of invoice")}
    _, conf = dx.normalise(reply, PO_TEXT)
    assert conf["payment_terms_days"] < dx.REVIEW_THRESHOLD


def test_value_not_in_quote_is_low():
    # quote is real but says 35, value says 30
    reply = {"payment_terms_days": F(30, "Payment Terms : Net 35 days")}
    _, conf = dx.normalise(reply, PO_TEXT)
    assert conf["payment_terms_days"] < dx.REVIEW_THRESHOLD


def test_missing_quote_is_low():
    _, conf = dx.normalise({"po_number": {"v": "PO-1"}}, PO_TEXT)
    assert conf["po_number"] < dx.REVIEW_THRESHOLD


def test_bad_values_are_low_or_dropped():
    reply = {
        "currency": F("Dollars", "Rate : $70.00 per hour"),
        "resources": [{"name": F("Syed Muhammad Asim", "Name : Syed Muhammad Asim"), "rate": F("abc", "Rate")}],
        "timesheets": [
            {
                "name": F("Syed Muhammad Asim", "Syed Muhammad Asim"),
                "period_start": F("2020-10-01", "2020"),
                "period_end": F("2020-10-03", "2020"),
                "regular_hours": F(200, "200"),
            }
        ],
    }
    values, conf = dx.normalise(reply, PO_TEXT + "\n200")
    assert conf["currency"] < dx.REVIEW_THRESHOLD  # not an ISO code
    assert "rate" not in values["resources"][0]  # unparseable number dropped
    assert conf["timesheets.0.regular_hours"] < dx.REVIEW_THRESHOLD  # 200 h in 3 days


def test_rate_without_unit_is_low():
    reply = {"resources": [{"name": F("Syed Muhammad Asim", "Syed Muhammad Asim"), "rate": F(70, "Rate : $70.00 per hour")}]}
    _, conf = dx.normalise(reply, PO_TEXT)
    assert conf["resources.0.rate"] < dx.REVIEW_THRESHOLD


def test_scan_source_lowers_partial_matches_only():
    _values, conf = dx.normalise(GOOD_REPLY, PO_TEXT, source="ai_vision")
    assert dx.low_confidence_paths(conf) == []  # exact quotes still pass
    assert all(s < 0.95 for s in conf.values())


def test_indian_number_format_and_dates():
    text = "Monthly rate: Rs. 1,85,000 per month effective 01/07/2026"
    reply = {
        "currency": F("INR", "Rs. 1,85,000"),
        "resources": [{"rate": F(185000, "Rs. 1,85,000 per month"), "rate_unit": F("month", "per month"),
                       "start_date": F("July 1, 2026", "effective 01/07/2026")}],
    }
    values, conf = dx.normalise(reply, text)
    r = values["resources"][0]
    assert r["rate"] == "185000.00"
    assert r["start_date"] == "2026-07-01"
    assert dx.low_confidence_paths(conf) == []


def test_bare_values_and_junk_are_tolerated():
    values, _conf = dx.normalise({"po_number": "4520", "resources": ["junk", {}], "bill_to": "x"}, "PO 4520")
    assert values["po_number"] == "4520"
    assert "resources" not in values and "bill_to" not in values


def test_extract_calls_llm(monkeypatch):
    seen = {}

    def fake(system, user, max_tokens=6000):
        seen["user"] = user
        return GOOD_REPLY

    monkeypatch.setattr(llm, "complete_json", fake)
    values, _conf = dx.extract(PO_TEXT, "po.pdf", "po")
    assert "File name: po.pdf" in seen["user"] and "Net 35" in seen["user"]
    assert values["resources"][0]["name"] == "Syed Muhammad Asim"


def test_transcribe_scan_batches_of_three(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "read_images", lambda prompt, imgs: calls.append(len(imgs)) or f"text{len(calls)}")
    out = dx.transcribe_scan([b"x"] * 7)
    assert calls == [3, 3, 1]
    assert out == "text1\n\ntext2\n\ntext3"


# ---------------------------------------------------------------- llm client


def test_parse_json_variants():
    assert llm.parse_json('{"a": 1}') == {"a": 1}
    assert llm.parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert llm.parse_json('Here you go: {"a": {"b": 2}} done') == {"a": {"b": 2}}


def _settings(monkeypatch, **kw):
    for k, v in {"llm_provider": "groq", "groq_api_key": "gsk_test", "groq_model": "openai/gpt-oss-120b",
                 "groq_vision_model": "qwen/qwen3.8-27b", "llm_timeout_seconds": 5, **kw}.items():
        monkeypatch.setattr(llm.settings, k, v, raising=False)


def test_complete_json_retries_rate_limit(monkeypatch):
    _settings(monkeypatch)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    replies = [
        llm._Response(429, {"retry-after": "1"}, json.dumps({"error": {"message": "rate limit"}})),
        llm._Response(200, {}, json.dumps({"choices": [{"message": {"content": '{"ok": true}'}}]})),
    ]
    sent = []
    monkeypatch.setattr(llm, "_post", lambda url, h, p, t: sent.append(p) or replies.pop(0))
    assert llm.complete_json("sys", "user") == {"ok": True}
    assert len(sent) == 2
    assert sent[0]["response_format"] == {"type": "json_object"}
    assert sent[0]["reasoning_effort"] == "low"


def test_friendly_errors(monkeypatch):
    _settings(monkeypatch)
    monkeypatch.setattr(llm, "_post", lambda *a: llm._Response(404, {}, json.dumps({"error": {"message": "The model `x` does not exist"}})))
    try:
        llm.complete_json("s", "u")
        raise AssertionError("should fail")
    except llm.LLMError as exc:
        assert "isn't available" in str(exc)
    monkeypatch.setattr(llm, "_post", lambda *a: llm._Response(401, {}, "{}"))
    try:
        llm.complete_json("s", "u")
        raise AssertionError("should fail")
    except llm.LLMError as exc:
        assert "API key is invalid" in str(exc)


def test_disabled_without_key(monkeypatch):
    _settings(monkeypatch, groq_api_key="")
    assert not llm.is_enabled() and not llm.vision_enabled()
    assert llm.describe()["enabled"] is False


def test_read_images_payload(monkeypatch):
    _settings(monkeypatch)
    sent = []
    monkeypatch.setattr(llm, "_post", lambda url, h, p, t: sent.append(p) or llm._Response(
        200, {}, json.dumps({"choices": [{"message": {"content": "<think>hmm</think>Page text"}}]})))
    assert llm.read_images("read", [b"img1", b"img2"]) == "Page text"
    content = sent[0]["messages"][0]["content"]
    assert sent[0]["model"] == "qwen/qwen3.8-27b"
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert len(content) == 3


def test_retries_without_optional_params_on_400(monkeypatch):
    _settings(monkeypatch)
    sent = []

    def fake(url, h, p, t):
        sent.append(dict(p))
        if "response_format" in p:
            return llm._Response(400, {}, json.dumps({"error": {"message": "response_format not supported"}}))
        return llm._Response(200, {}, json.dumps({"choices": [{"message": {"content": '{"a": 1}'}}]}))

    monkeypatch.setattr(llm, "_post", fake)
    assert llm.complete_json("s", "u") == {"a": 1}
    assert "response_format" not in sent[-1] and "reasoning_effort" not in sent[-1]


def test_sends_a_user_agent(monkeypatch):
    """Groq's Cloudflare rejects urllib's default UA with 403 / 1010."""
    captured = {}

    class FakeResp:
        status = 200
        headers: dict = {}  # noqa: RUF012

        def read(self):
            return b'{"choices": [{"message": {"content": "{}"}}]}'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout):
        captured.update({k.lower(): v for k, v in req.header_items()})
        return FakeResp()

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    llm._post("https://example.invalid", {"Authorization": "Bearer x"}, {}, 5)
    assert captured["user-agent"].startswith("wave-invoice-app")
    assert captured["authorization"] == "Bearer x"


def test_split_needs_wording():
    # The PO only says "invoice ... once in every month": that is not a split rule.
    guessed = {"invoicing": {"separate_invoice_per": F("none", "Vendor will invoice SOFTCOM once in every month"),
                             "frequency": F("monthly", "Vendor will invoice SOFTCOM once in every month")}}
    _, conf = dx.normalise(guessed, PO_TEXT)
    assert conf["invoicing.separate_invoice_per"] < dx.REVIEW_THRESHOLD
    assert conf["invoicing.frequency"] >= dx.REVIEW_THRESHOLD

    msa = "b) Vendor shall submit invoices for each Consultant, along with timesheet"
    stated = {"invoicing": {"separate_invoice_per": F("consultant", "Vendor shall submit invoices for each Consultant")}}
    _, conf = dx.normalise(stated, msa)
    assert conf["invoicing.separate_invoice_per"] >= dx.REVIEW_THRESHOLD


def test_email_split_across_lines_is_found():
    reply = {"invoicing": {"send_to_email": F("accounts-dept@softcomsystems.com", "accounts-dept@softcomsystems.com")}}
    _, conf = dx.normalise(reply, PO_TEXT)  # PO_TEXT has "accounts-\ndept@softcomsystems.com"
    assert conf["invoicing.send_to_email"] >= dx.REVIEW_THRESHOLD


def test_invoice_format_and_kind():
    text = "Invoice lines must show: Resource Name | Hours Worked | Bill Rate\nName : Syed Muhammad Asim"
    reply = {"invoice_format": {"items_label": F("Resource Name", "Resource Name | Hours Worked"),
                                "quantity_label": F("Hours Worked", "Hours Worked"),
                                "rate_label": F("Bill Rate", "Bill Rate")},
             "resources": [{"name": F("Syed Muhammad Asim", "Name : Syed Muhammad Asim"), "kind": F("Person", "Name : Syed")}]}
    values, conf = dx.normalise(reply, text)
    assert values["invoice_format"]["quantity_label"] == "Hours Worked"
    assert values["resources"][0]["kind"] == "person"
    assert dx.low_confidence_paths(conf) == []
    _, conf = dx.normalise({"invoice_format": {"rate_label": F("Bill Rate", "Billing rate per hour")}}, text)
    assert conf["invoice_format.rate_label"] < dx.REVIEW_THRESHOLD  # quote isn't in the document


SOW_TEXT = """Timesheet Period | 01-Oct-2026 to 31-Oct-2026
Arjun Mehta Senior Java Developer Sep 1, 2026 Hourly $72.00 per hour
Kavya Rao Project Manager Sep 1, 2026 Monthly (fixed) $9,500.00 per month
Fee: INR 1,85,000.00 per month for annual support
Estimated Start Date 02/19/2024 Billing: 20/10/2026 to 19/11/2026"""


def _conf(reply):
    return dx.normalise(reply, SOW_TEXT)[1]


def test_unit_and_currency_must_show_in_their_quote():
    assert _conf({"resources": [{"name": F("Arjun Mehta", "Arjun Mehta"), "rate_unit": F("hour", "$72.00 per hour")}]})["resources.0.rate_unit"] >= dx.REVIEW_THRESHOLD
    assert _conf({"resources": [{"name": F("Arjun Mehta", "Arjun Mehta"), "rate_unit": F("month", "$72.00 per hour")}]})["resources.0.rate_unit"] < dx.REVIEW_THRESHOLD
    assert _conf({"currency": F("USD", "$72.00 per hour")})["currency"] >= dx.REVIEW_THRESHOLD
    assert _conf({"currency": F("INR", "INR 1,85,000.00 per month")})["currency"] >= dx.REVIEW_THRESHOLD
    assert _conf({"currency": F("EUR", "$72.00 per hour")})["currency"] < dx.REVIEW_THRESHOLD


def test_date_must_match_the_date_in_its_quote():
    ok = [("2026-09-01", "Sep 1, 2026"), ("2024-02-19", "Estimated Start Date 02/19/2024"),
          ("2026-10-20", "Billing: 20/10/2026"), ("2026-10-01", "01-Oct-2026 to 31-Oct-2026"), ("2026-10-31", "01-Oct-2026 to 31-Oct-2026")]
    for value, quote in ok:
        c = _conf({"timesheets": [{"name": F("Arjun Mehta", "Arjun Mehta"), "period_start": F(value, quote)}]})
        assert c["timesheets.0.period_start"] >= dx.REVIEW_THRESHOLD, (value, quote)
    for value, quote in [("2026-09-11", "Sep 1, 2026"), ("2026-10-30", "01-Oct-2026 to 31-Oct-2026")]:
        c = _conf({"timesheets": [{"name": F("Arjun Mehta", "Arjun Mehta"), "period_start": F(value, quote)}]})
        assert c["timesheets.0.period_start"] < dx.REVIEW_THRESHOLD, (value, quote)


def test_indian_number_format_and_thousands():
    c = _conf({"resources": [{"name": F("Annual support", "annual support"), "rate": F("185000", "INR 1,85,000.00 per month"),
                              "rate_unit": F("month", "per month")}]})
    assert c["resources.0.rate"] >= dx.REVIEW_THRESHOLD


def test_zero_hours_are_not_flagged():
    text = "Total Regular Hours | 176\nTotal Overtime Hours | 0\nLeave Days | 0"
    _, conf = dx.normalise({"timesheets": [{"name": F("A B", "Total"), "overtime_hours": F(0, "Total Overtime Hours | 0"),
                                            "leave_days": F(0, "Leave Days | 0"), "regular_hours": F(0, "Total Regular Hours | 176")}]}, text)
    assert conf["timesheets.0.overtime_hours"] >= dx.REVIEW_THRESHOLD
    assert conf["timesheets.0.leave_days"] >= dx.REVIEW_THRESHOLD
    assert conf["timesheets.0.regular_hours"] < dx.REVIEW_THRESHOLD  # 0 isn't what that line says
    _, conf = dx.normalise({"timesheets": [{"name": F("A B", "x"), "regular_hours": F(0, "Hours | 160")}]}, "Hours | 160")
    assert conf["timesheets.0.regular_hours"] < dx.REVIEW_THRESHOLD


def test_scoring_edge_cases_from_review():
    def ok(reply, path, text):
        return dx.normalise(reply, text)[1][path] >= dx.REVIEW_THRESHOLD
    ts = lambda key, v, q: {"timesheets": [{"name": F("A B", "x"), key: F(v, q)}]}  # noqa: E731
    assert not ok(ts("overtime_hours", 0, "Employee No. 4471 OT Hours 6"), "timesheets.0.overtime_hours", "Employee No. 4471 OT Hours 6")
    assert not ok(ts("overtime_hours", 0, "10:00 AM - 6:00 PM"), "timesheets.0.overtime_hours", "10:00 AM - 6:00 PM")
    for q in ("Period: Oct 1 - Oct 31, 2026", "1-31 October 2026", "01/10 - 31/10/2026"):
        assert ok(ts("period_start", "2026-10-01", q), "timesheets.0.period_start", q), q
    for q, cur in (("CAD $95/hr", "USD"), ("Internal audit fee $50", "AUD"), ("Europe office $10", "EUR")):
        assert not ok({"currency": F(cur, q)}, "currency", q), (q, cur)
    q = "Rate $70/hr, invoiced monthly"
    unit = lambda u: {"resources": [{"name": F("A B", "x"), "rate_unit": F(u, q)}]}  # noqa: E731
    assert ok(unit("hour"), "resources.0.rate_unit", q) and not ok(unit("month"), "resources.0.rate_unit", q)
    q2 = "$4,000 per mth"
    assert ok({"resources": [{"name": F("A B", "x"), "rate_unit": F("month", q2)}]}, "resources.0.rate_unit", q2)
