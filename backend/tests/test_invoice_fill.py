"""Filling invoices from extracted documents (the merge rules)."""

from datetime import date, datetime, timezone

from app.core.invoice_fill import SourceDoc, build_proposals, names_match, period_label

HI = 0.95
LO = 0.4


def doc(doc_type, values, conf=None, day=1, id_=None):
    conf = conf or {}
    return SourceDoc(id=id_ or doc_type, doc_type=doc_type, uploaded_at=datetime(2026, 10, day, tzinfo=timezone.utc), values=values, confidence=conf)


def all_hi(values, prefix=""):
    """Confidence map with every leaf of `values` confident."""
    out = {}
    if isinstance(values, dict):
        for k, v in values.items():
            out |= all_hi(v, f"{prefix}{k}.")
    elif isinstance(values, list):
        for i, v in enumerate(values):
            out |= all_hi(v, f"{prefix}{i}.")
    else:
        out[prefix[:-1]] = HI
    return out


MSA = {"document_type": "msa", "bill_to": {"name": "SOFTCOM SYSTEMS INC"},
       "invoicing": {"frequency": "monthly", "separate_invoice_per": "consultant"}}
PO = {"document_type": "po", "currency": "USD", "payment_terms_days": 35, "bill_to": {"name": "Softcom Systems, Inc."},
      "resources": [{"name": "Syed Muhammad Asim", "role": "Project Manager", "rate": "70.00", "rate_unit": "hour",
                     "start_date": "2020-09-03", "end_client": "Experis/NEC"}]}
TS = {"document_type": "timesheet", "timesheets": [
    {"name": "Syed M. Asim", "period_start": "2026-10-01", "period_end": "2026-10-31", "regular_hours": 168,
     "overtime_hours": 6, "days_worked": 21, "leave_days": 1, "approved": True}]}


def softcom_docs(ts=TS):
    return [doc("msa", MSA, all_hi(MSA), 1), doc("po", PO, all_hi(PO), 2), doc("timesheet", ts, all_hi(ts), 3)]


def test_msa_po_timesheet_fill_one_invoice():
    r = build_proposals(softcom_docs(), "Softcom Systems, Inc.", today=date(2026, 11, 3))
    assert r["customer_match"] == "match"
    assert r["split"] == "consultant"
    [p] = r["proposals"]
    assert p["label"] == "Syed Muhammad Asim"  # PO spelling wins over "Syed M. Asim"
    assert p["currency"] == "USD" and p["payment_terms_days"] == 35
    assert p["summary"] == "Syed Muhammad Asim — October 2026"
    main, ot = p["lines"]
    assert main["name"] == "Syed Muhammad Asim"
    assert main["quantity"] == "168" and main["unit_price"] == "70.00"
    assert "Project Manager" in main["description"] and "Experis/NEC" in main["description"]
    assert "168 hrs @ 70.00/hr" in main["description"]
    assert ot["quantity"] == "6" and ot["unit_price"] == "70.00"
    # No PO number anywhere, and no OT rate stated -> those two need a look; nothing else.
    assert p["review_fields"] == ["lines.1.unit_price", "reference"]


def test_without_timesheet_quantity_is_left_for_the_user():
    docs = [doc("msa", MSA, all_hi(MSA)), doc("po", PO, all_hi(PO))]
    r = build_proposals(docs, "Softcom Systems, Inc.", today=date(2026, 11, 3))
    [p] = r["proposals"]
    assert p["lines"][0]["quantity"] is None
    assert "lines.0.quantity" in p["review_fields"]
    assert p["summary"] == "Syed Muhammad Asim — October 2026"  # previous month
    assert any("No timesheet" in n for n in r["notes"])


def test_customer_mismatch_is_flagged():
    r = build_proposals(softcom_docs(), "ABC Technologies Pvt Ltd")
    assert r["customer_match"] == "mismatch"
    assert "customer" in r["proposals"][0]["review_fields"]


def test_low_confidence_and_conflicts_are_flagged():
    po_conf = all_hi(PO) | {"payment_terms_days": LO}
    sow = {"document_type": "sow", "currency": "USD",
           "resources": [{"name": "Syed Muhammad Asim", "rate": "75.00", "rate_unit": "hour"}]}
    docs = [doc("msa", MSA, all_hi(MSA)), doc("po", PO, po_conf), doc("sow", sow, all_hi(sow)), doc("timesheet", TS, all_hi(TS))]
    [p] = build_proposals(docs, "Softcom Systems, Inc.")["proposals"]
    assert p["lines"][0]["unit_price"] == "70.00"  # PO outranks SOW
    assert "lines.0.unit_price" in p["review_fields"]  # but they disagree
    assert "terms" in p["review_fields"]  # low confidence


def test_split_per_consultant_and_combined():
    po2 = {"resources": PO["resources"] + [{"name": "Priya Nair", "role": "QA", "rate": "8000", "rate_unit": "day"}],
           "currency": "USD", "payment_terms_days": 35}
    ts2 = {"timesheets": TS["timesheets"] + [
        {"name": "Priya Nair", "period_start": "2026-10-01", "period_end": "2026-10-31", "days_worked": 20}]}
    docs = [doc("msa", MSA, all_hi(MSA)), doc("po", po2, all_hi(po2)), doc("timesheet", ts2, all_hi(ts2))]
    r = build_proposals(docs, "Softcom Systems, Inc.")
    assert [p["label"] for p in r["proposals"]] == ["Syed Muhammad Asim", "Priya Nair"]
    assert r["proposals"][1]["lines"][0]["quantity"] == "20"

    combined = {"invoicing": {"separate_invoice_per": "none"}}
    docs = [doc("msa", combined, all_hi(combined)), doc("po", po2, all_hi(po2)), doc("timesheet", ts2, all_hi(ts2))]
    [p] = build_proposals(docs, "Softcom Systems, Inc.")["proposals"]
    assert p["summary"] == "Consulting services — October 2026"
    assert [ln["name"] for ln in p["lines"]] == ["Syed Muhammad Asim", "Syed Muhammad Asim — overtime", "Priya Nair"]


def test_unknown_split_with_two_pos_splits_by_po():
    po_a = {"po_number": "4520", "resources": [{"name": "A One", "rate": 10, "rate_unit": "hour", "po_number": "4520"}]}
    po_b = {"po_number": "4600", "resources": [{"name": "B Two", "rate": 20, "rate_unit": "hour", "po_number": "4600"}]}
    ts = {"timesheets": [{"name": "A One", "period_start": "2026-10-01", "period_end": "2026-10-31", "regular_hours": 10},
                         {"name": "B Two", "period_start": "2026-10-01", "period_end": "2026-10-31", "regular_hours": 5}]}
    docs = [doc("po", po_a, all_hi(po_a), 1, "a"), doc("po", po_b, all_hi(po_b), 2, "b"), doc("timesheet", ts, all_hi(ts))]
    r = build_proposals(docs, "X")
    assert sorted((p["label"], p["reference"]) for p in r["proposals"]) == [("PO 4520", "4520"), ("PO 4600", "4600")]


def test_monthly_rate_with_leave_is_prorated_and_flagged():
    po = {"resources": [{"name": "Priya Nair", "rate": "185000", "rate_unit": "month"}], "currency": "INR"}
    ts = {"timesheets": [{"name": "Priya Nair", "period_start": "2026-10-01", "period_end": "2026-10-31",
                          "days_worked": 20, "leave_days": 2}]}
    [p] = build_proposals([doc("po", po, all_hi(po)), doc("timesheet", ts, all_hi(ts))], "X")["proposals"]
    line = p["lines"][0]
    assert line["quantity"] == "0.91" and line["unit_price"] == "185000.00"
    assert "lines.0.quantity" in p["review_fields"]


def test_newest_timesheet_period_wins():
    old = {"timesheets": [{"name": "Syed Muhammad Asim", "period_start": "2026-09-01", "period_end": "2026-09-30", "regular_hours": 150}]}
    docs = softcom_docs() + [doc("timesheet", old, all_hi(old), 9, "old")]
    [p] = build_proposals(docs, "Softcom Systems, Inc.")["proposals"]
    assert p["lines"][0]["quantity"] == "168"


def test_no_documents():
    r = build_proposals([], "X")
    assert r["proposals"] == []


def test_names_and_periods():
    assert names_match("Syed M. Asim", "Syed Muhammad Asim")
    assert names_match("SOFTCOM SYSTEMS INC", "Softcom Systems, Inc.")
    assert names_match("Asim, Syed Muhammad", "Syed Muhammad Asim")
    assert not names_match("Priya Nair", "Priya Sharma")
    assert not names_match("Softcom Systems", "ABC Technologies Pvt Ltd")
    assert period_label(date(2026, 10, 1), date(2026, 10, 31)) == "October 2026"
    assert period_label(date(2026, 10, 1), date(2026, 10, 15)) == "1 Oct – 15 Oct 2026"


def test_headings_follow_the_lines():
    from app.core.invoice_fill import column_labels, guess_kind

    assert column_labels([None, ""]) == {"items_label": "Items", "units_label": "Quantity", "price_label": "Price", "amount_label": "Amount"}
    assert column_labels(["hour", "hour"], ["person", "person"])["items_label"] == "Consultant"
    h = column_labels(["month"], ["person"])
    assert (h["units_label"], h["price_label"]) == ("Months", "Monthly rate")
    assert column_labels(["fixed"], ["service"]) == {"items_label": "Service", "units_label": "Qty", "price_label": "Price", "amount_label": "Amount"}
    mixed = column_labels(["hour", "month"], ["person", "service"])
    assert (mixed["items_label"], mixed["units_label"], mixed["price_label"]) == ("Description", "Qty", "Rate")
    assert guess_kind("Syed Muhammad Asim", None) == "person"
    assert guess_kind("Annual support retainer", None) == "service"
    assert guess_kind("Implementation phase 1", None) == "service"


def test_proposal_headings_auto_and_from_client():
    r = build_proposals(softcom_docs(), "Softcom Systems, Inc.")
    p = r["proposals"][0]
    assert p["columns_source"] == "auto"
    assert (p["columns"]["items_label"], p["columns"]["units_label"]) == ("Consultant", "Hours")
    assert p["lines"][0]["kind"] == "person"

    fmt = {"invoice_format": {"items_label": "Resource Name", "quantity_label": "Hours Worked", "rate_label": "Bill Rate"}}
    docs = softcom_docs() + [doc("sow", fmt, all_hi(fmt), 4, "fmt")]
    p = build_proposals(docs, "Softcom Systems, Inc.")["proposals"][0]
    assert p["columns_source"] == "document"
    assert (p["columns"]["items_label"], p["columns"]["units_label"], p["columns"]["price_label"]) == ("Resource Name", "Hours Worked", "Bill Rate")

    low = all_hi(fmt) | {"invoice_format.items_label": LO, "invoice_format.quantity_label": LO, "invoice_format.rate_label": LO}
    p = build_proposals(softcom_docs() + [doc("sow", fmt, low, 4, "fmt")], "Softcom Systems, Inc.")["proposals"][0]
    assert p["columns_source"] == "auto"  # unsure headings are not used


# ---------------------------------------------------------------- timesheet periods


def _po(res, freq=None):
    v = {"document_type": "po", "currency": "USD", "payment_terms_days": 30, "bill_to": {"name": "Acme Corp"}, "resources": res}
    if freq:
        v["invoicing"] = {"frequency": freq}
    return doc("po", v, all_hi(v), 1, "po")


def _ts(name, start, end, hours, day, id_, **extra):
    v = {"document_type": "timesheet", "timesheets": [{"name": name, "period_start": start, "period_end": end,
                                                        "regular_hours": hours, "approved": True, **extra}]}
    return doc("timesheet", v, all_hi(v), day, id_)


AMIT = [{"name": "Amit Shah", "rate": "60", "rate_unit": "hour"}]
WEEKS = [("2026-10-05", "2026-10-11", 40), ("2026-10-12", "2026-10-18", 40), ("2026-10-19", "2026-10-25", 38)]


def _lines(r):
    return [(ln["name"], ln["quantity"]) for p in r["proposals"] for ln in p["lines"]]


def test_weekly_timesheets_are_added_up_for_monthly_invoicing():
    docs = [_po(AMIT)] + [_ts("Amit Shah", a, b, h, 2 + i, f"w{i}") for i, (a, b, h) in enumerate(WEEKS)]
    r = build_proposals(docs, "Acme Corp")
    assert _lines(r) == [("Amit Shah", "118")]
    assert (r["period_start"], r["period_end"]) == ("2026-10-05", "2026-10-25")
    assert any("Added up 3 timesheets" in n for n in r["notes"])


def test_week_running_into_next_month_counts_for_its_main_month_and_is_flagged():
    docs = [_po(AMIT)] + [_ts("Amit Shah", a, b, h, 2 + i, f"w{i}") for i, (a, b, h) in enumerate(WEEKS)]
    docs.append(_ts("Amit Shah", "2026-10-26", "2026-11-01", 40, 9, "w4"))
    r = build_proposals(docs, "Acme Corp")
    assert _lines(r) == [("Amit Shah", "158")]
    assert "lines.0.quantity" in r["proposals"][0]["review_fields"]


def test_weekly_invoicing_bills_only_the_newest_week():
    docs = [_po(AMIT, "weekly")] + [_ts("Amit Shah", a, b, h, 2 + i, f"w{i}") for i, (a, b, h) in enumerate(WEEKS)]
    assert _lines(build_proposals(docs, "Acme Corp")) == [("Amit Shah", "38")]


def test_reuploaded_week_replaces_the_old_one_and_monthly_sheet_wins_over_its_weeks():
    docs = [_po(AMIT), _ts("Amit Shah", "2026-10-05", "2026-10-11", 40, 2, "a"),
            _ts("Amit Shah", "2026-10-05", "2026-10-11", 36, 3, "b"), _ts("Amit Shah", "2026-10-12", "2026-10-18", 40, 4, "c")]
    assert _lines(build_proposals(docs, "Acme Corp")) == [("Amit Shah", "76")]
    docs = [_po(AMIT), _ts("Amit Shah", "2026-10-01", "2026-10-31", 168, 2, "m"), _ts("Amit Shah", "2026-10-12", "2026-10-18", 40, 3, "w")]
    assert _lines(build_proposals(docs, "Acme Corp")) == [("Amit Shah", "168")]


def test_last_months_sheet_is_not_added_to_this_month():
    docs = [_po(AMIT), _ts("Amit Shah", "2026-09-01", "2026-09-30", 150, 2, "s"), _ts("Amit Shah", "2026-10-01", "2026-10-31", 160, 3, "o")]
    assert _lines(build_proposals(docs, "Acme Corp")) == [("Amit Shah", "160")]


def test_timesheet_without_rate_keeps_hours():
    r = build_proposals([_ts("Neha Gupta", "2026-10-01", "2026-10-31", 168, 2, "n")], "Acme Corp")
    [ln] = r["proposals"][0]["lines"]
    assert (ln["quantity"], ln["unit"], ln["unit_price"]) == ("168", "hour", None)
    assert {"lines.0.quantity", "lines.0.unit_price"} <= set(r["proposals"][0]["review_fields"])
    assert any("No rate found for Neha Gupta" in n for n in r["notes"])


def test_initials_match_one_person_but_not_two():
    docs = [_po([{"name": "Mohammed Waseem", "rate": "70", "rate_unit": "hour"}]), _ts("Waseem, M.", "2026-10-01", "2026-10-31", 168, 2, "t")]
    r = build_proposals(docs, "Acme Corp")
    assert _lines(r) == [("Mohammed Waseem", "168")] and r["proposals"][0]["lines"][0]["unit_price"] == "70.00"
    two = [{"name": "Amit Shah", "rate": "60", "rate_unit": "hour"}, {"name": "Anil Shah", "rate": "70", "rate_unit": "hour"}]
    r = build_proposals([_po(two), _ts("A. Shah", "2026-10-01", "2026-10-31", 168, 2, "t")], "Acme Corp")
    assert r["proposals"][0]["lines"][0]["unit_price"] is None  # not guessed
    assert not names_match("Amita Shahani", "Amit Shah")


def test_weekly_rate_from_days_worked():
    docs = [_po([{"name": "Amit Shah", "rate": "2400", "rate_unit": "week"}]),
            _ts("Amit Shah", "2026-10-01", "2026-10-31", 168, 2, "t", days_worked=21)]
    p = build_proposals(docs, "Acme Corp")["proposals"][0]
    assert p["lines"][0]["quantity"] == "4.2" and "lines.0.quantity" in p["review_fields"]


def test_abbreviated_name_never_collects_other_people():
    docs = [_ts("Amit Shah", "2026-10-01", "2026-10-31", 100, 3, "a"), _ts("Anil Shah", "2026-10-01", "2026-10-31", 80, 4, "b"),
            _ts("A. Shah", "2026-10-01", "2026-10-31", 160, 5, "c")]
    got = sorted(_lines(build_proposals(docs, "Acme Corp")))
    assert got == [("A. Shah", "160"), ("Amit Shah", "100"), ("Anil Shah", "80")]


def test_rate_without_unit_is_not_billed_as_hours():
    po = _po([{"name": "Kavya Rao", "rate": "9500"}])
    p = build_proposals([po, _ts("Kavya Rao", "2026-10-01", "2026-10-31", 176, 2, "t")], "Acme Corp")["proposals"][0]
    ln = p["lines"][0]
    assert ln["quantity"] is None and {"lines.0.quantity", "lines.0.unit_price"} <= set(p["review_fields"])


def test_partly_overlapping_sheets_are_flagged():
    docs = [_po(AMIT), _ts("Amit Shah", "2026-10-01", "2026-10-15", 80, 2, "a"), _ts("Amit Shah", "2026-10-02", "2026-10-16", 80, 3, "b")]
    p = build_proposals(docs, "Acme Corp")["proposals"][0]
    assert "lines.0.quantity" in p["review_fields"]


def test_each_invoice_has_its_own_period():
    v = {"document_type": "po", "currency": "USD", "bill_to": {"name": "Acme Corp"},
         "invoicing": {"separate_invoice_per": "consultant"},
         "resources": [{"name": "Amit Shah", "rate": "60", "rate_unit": "hour"}, {"name": "Riya Sen", "rate": "50", "rate_unit": "hour"}]}
    docs = [doc("po", v, all_hi(v), 1, "po"), _ts("Amit Shah", "2026-10-01", "2026-10-31", 160, 2, "a"),
            _ts("Riya Sen", "2026-09-28", "2026-10-04", 40, 3, "r")]
    r = build_proposals(docs, "Acme Corp")
    by = {p["label"]: p for p in r["proposals"]}
    assert (by["Amit Shah"]["period_start"], by["Amit Shah"]["period_end"]) == ("2026-10-01", "2026-10-31")
    assert (by["Riya Sen"]["period_start"], by["Riya Sen"]["period_end"]) == ("2026-09-28", "2026-10-04")


def _priya(rows_po, ts_doc):
    r = build_proposals([_po(rows_po, "monthly"), ts_doc], "Acme Corp")
    return [(ln["name"], ln["quantity"], ln["unit_price"]) for p in r["proposals"] for ln in p["lines"]]


PRIYA_OT = [("Priya Nair", "168", "65.00"), ("Priya Nair — overtime", "4", "85.00")]


def test_overtime_row_in_po_is_the_overtime_rate_not_another_person():
    for label in ("Priya Nair — overtime", "Priya Nair (OT)", "Overtime - Priya Nair"):
        rows = [{"name": "Priya Nair", "rate": "65", "rate_unit": "hour"}, {"name": label, "rate": "85", "rate_unit": "hour"}]
        assert _priya(rows, _ts("Priya Nair", "2026-10-01", "2026-10-31", 168, 3, "t", overtime_hours=4)) == PRIYA_OT


def test_overtime_row_in_timesheet_is_overtime_hours():
    v = {"document_type": "timesheet", "timesheets": [
        {"name": "Priya Nair", "period_start": "2026-10-01", "period_end": "2026-10-31", "regular_hours": 168, "approved": True},
        {"name": "Priya Nair - Overtime", "period_start": "2026-10-01", "period_end": "2026-10-31", "regular_hours": 4, "approved": True}]}
    rows = [{"name": "Priya Nair", "rate": "65", "rate_unit": "hour", "overtime_rate": "85"}]
    assert _priya(rows, doc("timesheet", v, all_hi(v), 3, "t")) == PRIYA_OT


def test_names_with_ot_letters_are_not_overtime():
    from app.core.invoice_fill import _ot_base
    assert _ot_base("Scott Otto") is None and _ot_base("Priya Nair") is None


# ---------------------------------------------------------------- where each value came from


def test_sources_point_at_each_documents_field():
    r = build_proposals(softcom_docs(), "Softcom Systems, Inc.", today=date(2026, 11, 3))
    src = r["proposals"][0]["sources"]
    assert src["currency"] == [["po", "currency"]] and src["terms"] == [["po", "payment_terms_days"]]
    assert src["customer"] == [["po", "bill_to.name"]]
    assert src["lines.0.unit_price"] == [["po", "resources.0.rate"]]
    assert src["lines.0.quantity"] == [["timesheet", "timesheets.0.regular_hours"]]
    assert src["lines.1.quantity"] == [["timesheet", "timesheets.0.overtime_hours"]]
    assert src["lines.0.name"] == [["po", "resources.0.name"]]
    assert "reference" not in src  # no PO number in any document


def test_disagreeing_rate_names_the_other_document_until_checked():
    po = {"resources": [{"name": "Rohan Verma", "rate": "85.00", "rate_unit": "hour"}], "currency": "USD"}
    sow = {"resources": [{"name": "Rohan Verma", "rate": "80.00", "rate_unit": "hour"}]}
    docs = [doc("sow", sow, all_hi(sow), 1), doc("po", po, all_hi(po), 2)]
    p = build_proposals(docs, "X", today=date(2026, 11, 3))["proposals"][0]
    assert "lines.0.unit_price" in p["review_fields"]
    assert p["source_notes"]["lines.0.unit_price"] == "SOW says 80.00"
    # "Looks right" on the PO's rate: the SOW no longer asks for a look.
    checked = SourceDoc(id="po", doc_type="po", uploaded_at=docs[1].uploaded_at, values=po, confidence=all_hi(po),
                        confirmed=frozenset({"resources.0.rate"}))
    p = build_proposals([docs[0], checked], "X", today=date(2026, 11, 3))["proposals"][0]
    assert "lines.0.unit_price" not in p["review_fields"]


def test_folded_overtime_row_points_at_its_own_row():
    po = {"resources": [{"name": "Priya Nair", "rate": "60.00", "rate_unit": "hour"},
                        {"name": "Priya Nair — overtime", "rate": "75.00", "rate_unit": "hour"}]}
    ts = {"timesheets": [{"name": "Priya Nair", "period_start": "2026-10-01", "period_end": "2026-10-31",
                          "regular_hours": 160, "overtime_hours": 4}]}
    r = build_proposals([doc("po", po, all_hi(po), 1), doc("timesheet", ts, all_hi(ts), 2)], "X", today=date(2026, 11, 3))
    src = r["proposals"][0]["sources"]
    assert src["lines.1.unit_price"] == [["po", "resources.1.rate"]]
