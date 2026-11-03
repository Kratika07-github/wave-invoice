"""Billing details: the user's corrections to what the AI read."""

import pytest

from app.core import document_edits as de

VALUES = {"bill_to": {"name": "PCB Apps LLC"}, "currency": "USD",
          "resources": [{"name": "Jamal Zaidi", "rate": "58.00", "rate_unit": "hour"}]}
CONF = {"bill_to.name": 0.95, "currency": 0.95, "resources.0.name": 0.95, "resources.0.rate": 0.5,
        "resources.0.rate_unit": 0.95}


def test_edit_sets_value_full_confidence_and_remembers_ai_value():
    v, c, e = de.apply_changes(VALUES, CONF, {}, {"resources.0.rate": "$85", "po_number": "PO-77"})
    assert v["resources"][0]["rate"] == "85.00" and v["po_number"] == "PO-77"
    assert c["resources.0.rate"] == 1.0 and c["po_number"] == 1.0
    assert e["resources.0.rate"]["ai_value"] == "58.00" and e["resources.0.rate"]["row_name"] == "Jamal Zaidi"
    assert e["po_number"]["ai_value"] is None
    assert VALUES["resources"][0]["rate"] == "58.00"  # input untouched


def test_invalid_values_are_refused():
    for path, raw in (("resources.0.rate", "abc"), ("payment_terms_days", "thirty"), ("resources.0.rate_unit", "yearly"),
                      ("resources.0.start_date", "not a date"), ("currency", "dollars")):
        with pytest.raises(de.EditError):
            de.apply_changes(VALUES, CONF, {}, {path: raw})
    with pytest.raises(de.EditError):
        de.apply_changes(VALUES, CONF, {}, {"evidence.x": "1"})
    with pytest.raises(de.EditError):
        de.apply_changes(VALUES, CONF, {}, {"resources.5.rate": "10"})  # rows are added in order


def test_clear_add_row_and_undo():
    v, c, e = de.apply_changes(VALUES, CONF, {}, {"currency": "", "resources.1.name": "Neha Gupta", "resources.1.rate": "60",
                                                  "resources.1.rate_unit": "hour"})
    assert "currency" not in v and "currency" not in c
    assert v["resources"][1] == {"name": "Neha Gupta", "rate": "60.00", "rate_unit": "hour"}
    v, c, e = de.undo(v, c, e, ["currency"])
    assert v["currency"] == "USD" and c["currency"] == 0.95 and "currency" not in e


def test_confirming_the_ai_value_clears_the_flag():
    v, c, e = de.apply_changes(VALUES, CONF, {}, {"resources.0.rate": "58"})
    row = {f["path"]: f for f in de.details(v, c, e)["resources"][0]}
    assert row["resources.0.rate"]["confirmed"] and not row["resources.0.rate"]["edited"] and not row["resources.0.rate"]["review"]
    v, c, e = de.apply_changes(VALUES, CONF, {}, {"resources.0.rate": "85"})
    v, c, e = de.apply_changes(v, c, e, {"resources.0.rate": "58"})  # changed back
    assert e["resources.0.rate"]["confirmed"]


def test_edits_survive_a_new_reading_even_if_rows_move():
    _, _, e = de.apply_changes(VALUES, CONF, {}, {"resources.0.rate": "85", "po_number": "PO-77"})
    fresh = {"resources": [{"name": "Neha Gupta", "rate": "60.00"}, {"name": "Jamal Zaidi", "rate": "59.00"}]}
    v, c, e2 = de.reapply(fresh, {"resources.1.rate": 0.9}, e)
    assert v["resources"][1]["rate"] == "85.00" and v["po_number"] == "PO-77" and v["resources"][0]["rate"] == "60.00"
    assert e2["resources.1.rate"]["ai_value"] == "59.00" and c["resources.1.rate"] == 1.0


def test_details_lists_all_fields_and_flags_unsure_ones():
    d = de.details(VALUES, CONF, {})
    top = {f["path"]: f for f in d["top"]}
    assert top["po_number"]["value"] is None and not top["po_number"]["review"]
    row = {f["path"]: f for f in d["resources"][0]}
    assert row["resources.0.rate"]["review"] and de.review_count(VALUES, CONF, {}) == 1
    v, c, e = de.apply_changes(VALUES, CONF, {}, {"resources.0.rate": "58"})
    assert de.review_count(v, c, e) == 0


def test_renamed_row_stays_with_the_same_person_after_rereading():
    _, _, e = de.apply_changes(VALUES, CONF, {}, {"resources.0.name": "Jamal Zaidy", "resources.0.rate": "85"})
    fresh = {"resources": [{"name": "Bob Smith", "rate": "40.00"}, {"name": "Jamal Zaidi", "rate": "58.00"}]}
    v, _, e2 = de.reapply(fresh, {}, e)
    assert v["resources"][0] == {"name": "Bob Smith", "rate": "40.00"}
    assert v["resources"][1]["name"] == "Jamal Zaidy" and v["resources"][1]["rate"] == "85.00"
    assert len(v["resources"]) == 2 and set(e2) == {"resources.1.name", "resources.1.rate"}


def test_added_row_survives_rereading_whatever_the_typing_order():
    # rate typed before the name; the AI later lists someone else at that index
    _, _, e = de.apply_changes(VALUES, CONF, {}, {"resources.1.rate": "60", "resources.1.rate_unit": "hour",
                                                  "resources.1.name": "New Guy"})
    fresh = {"resources": [{"name": "Jamal Zaidi"}, {"name": "Carol King", "rate": "70.00"}]}
    v, _, _ = de.reapply(fresh, {}, e)
    names = [r["name"] for r in v["resources"]]
    assert names == ["Jamal Zaidi", "Carol King", "New Guy"] and v["resources"][2]["rate"] == "60.00"
    assert v["resources"][1]["rate"] == "70.00"
    fewer = {"resources": [{"name": "Jamal Zaidi"}]}
    v, _, _ = de.reapply({"resources": []}, {}, e)
    assert [r["name"] for r in v["resources"]] == ["New Guy"]
    assert fewer  # noqa


def test_rows_typed_out_of_order_are_accepted():
    v, _, _ = de.apply_changes(VALUES, CONF, {}, {"resources.2.name": "C", "resources.1.name": "B"})
    assert [r["name"] for r in v["resources"]] == ["Jamal Zaidi", "B", "C"]


def test_confirmation_drops_when_the_ai_reads_something_new():
    _, _, e = de.apply_changes(VALUES, CONF, {}, {"resources.0.rate": "58"})
    v, c, e2 = de.reapply({"resources": [{"name": "Jamal Zaidi", "rate": "85.00"}]}, {"resources.0.rate": 0.95}, e)
    assert v["resources"][0]["rate"] == "85.00" and e2 == {} and c["resources.0.rate"] == 0.95


def test_ambiguous_names_are_not_guessed_on_rereading():
    two = {"resources": [{"name": "Anil Shah", "rate": "50"}]}
    _, _, e = de.apply_changes(two, {}, {}, {"resources.0.rate": "55"})
    fresh = {"resources": [{"name": "A. Shah", "rate": "40.00"}, {"name": "Amit Shah", "rate": "45.00"}]}
    v, _, _ = de.reapply(fresh, {}, e)
    assert v["resources"][0]["rate"] == "40.00" and v["resources"][1]["rate"] == "45.00"
    assert v["resources"][2] == {"name": "Anil Shah", "rate": "55.00"}


def test_undo_removes_an_emptied_added_row_and_looks_right_skips_checks():
    v, c, e = de.apply_changes(VALUES, CONF, {}, {"resources.1.name": "X", "resources.2.name": "Y"})
    v, c, e = de.undo(v, c, e, ["resources.1.name"])
    assert [r["name"] for r in v["resources"]] == ["Jamal Zaidi", "Y"] and "resources.1.name" in e
    odd = {"resources": [{"name": "Z", "rate": "0.00"}]}  # fails the money check, but "Looks right" keeps it
    v, c, e = de.apply_changes(odd, {"resources.0.rate": 0.3}, {}, {"resources.0.rate": "0.00"})
    assert e["resources.0.rate"]["confirmed"]
