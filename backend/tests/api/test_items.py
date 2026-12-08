"""Inputs, cost items, benefit items, assumptions: CRUD, validation, review, bulk save."""
from __future__ import annotations

import pytest
from sqlalchemy import text

from tests.api.helpers import benefit, codes, fixed_cost, make_case, variable_cost, volume_input

pytestmark = pytest.mark.db

ITEM_FACTORY = {"inputs": volume_input, "cost-items": fixed_cost, "benefit-items": benefit}


@pytest.fixture()
def case(app_client):
    return make_case(app_client)


def url(case, coll, item=None):
    return f"/api/business-cases/{case['id']}/{coll}" + (f"/{item}" if item else "")


def revision(client, case):
    return client.get(f"/api/business-cases/{case['id']}").json()["revision"]


# ------------------------------------------------------------------ documented examples
def test_create_fixed_cost_example_from_api_design(app_client, case):
    r = app_client.post(url(case, "cost-items"), json=fixed_cost(1))
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["source_type"] == "user" and item["status"] == "accepted" and item["revision"] == 2 and item["user_edited"] is False
    assert (item["amount"], item["annual_escalation_rate"], item["cost_method"], item["volume_ramp_months"]) == ("3000.00", "0.050000", "fixed", 0)
    assert item["case_id"] == case["id"] and item["import_item_id"] is None and item["agent_run_id"] is None and item["source_refs"] == []
    assert r.headers["Location"].endswith(item["id"])


def test_create_variable_cost_example_from_api_design(app_client, case):
    app_client.post(url(case, "inputs"), json=volume_input(1))
    r = app_client.post(url(case, "cost-items"), json=variable_cost(2, source_refs=[{"type": "case_input", "id": "abc"}]))
    assert r.status_code == 201, r.text
    assert r.json()["unit_cost"] == "0.3500" and r.json()["volume_input_key"] == "monthly_volume" and r.json()["volume_ramp_months"] == 3


def test_create_one_time_variable_cost(app_client, case):
    body = {"name": "Migration", "cost_type": "one_time", "cost_method": "volume_x_unit", "category": "data_preparation", "unit_cost": "0.1",
            "quantity": "50000", "expected_revision": 1}
    assert app_client.post(url(case, "cost-items"), json=body).status_code == 201


def test_create_benefit_example_from_api_design(app_client, case):
    r = app_client.post(url(case, "benefit-items"), json=benefit(1))
    assert r.status_code == 201, r.text
    b = r.json()
    assert (b["calc_method"], b["realisation_rate"], b["quantity_saved_per_unit"], b["value_per_unit"], b["include_in_roi"]) == (
        "time_x_rate", "0.700000", "15.0000", "40.0000", True)


def test_create_input_assumption_and_fixed_monthly_benefit(app_client, case):
    assert app_client.post(url(case, "inputs"), json=volume_input(1)).status_code == 201
    r = app_client.post(url(case, "assumptions"), json={"statement": "Volume stays flat", "category": "volume", "impact_level": "medium", "expected_revision": 2})
    assert r.status_code == 201 and r.json()["validated"] is False
    r = app_client.post(url(case, "benefit-items"), json={"name": "Licence saving", "benefit_type": "cost_reduction", "calc_method": "fixed_monthly",
                                                           "fixed_monthly_amount": "1000", "expected_revision": 3})
    assert r.status_code == 201 and r.json()["fixed_monthly_amount"] == "1000.00" and r.json()["realisation_rate"] == "1.000000"


# ------------------------------------------------------------------ field limits (financial-model.md 9.3)
COST_BAD = [
    ({"amount": "-0.01"}, "value.out_of_range"), ({"amount": "1000000000000.01"}, "value.out_of_range"), ({"amount": "10.001"}, "value.out_of_range"),
    ({"amount": "abc"}, "value.invalid"), ({"amount": "NaN"}, "value.out_of_range"),
    ({"annual_escalation_rate": "1.000001"}, "value.out_of_range"), ({"annual_escalation_rate": "-0.01"}, "value.out_of_range"),
    ({"start_month": 61}, "value.out_of_range"), ({"start_month": -1}, "value.out_of_range"), ({"start_month": "1"}, "value.invalid"),
    ({"start_month": 1.5}, "value.invalid"),
    ({"end_month": 0, "start_month": 1}, "value.out_of_range"), ({"end_month": 61}, "value.out_of_range"),
    ({"volume_ramp_months": 37}, "value.out_of_range"),
    ({"name": ""}, "value.too_short"), ({"name": "x" * 201}, "value.too_long"), ({"name": "a\nb"}, "value.invalid"),
    ({"rationale": "x" * 4001}, "value.too_long"), ({"unit_label": "x" * 101}, "value.too_long"),
    ({"cost_type": "monthly"}, "enum.invalid"), ({"cost_method": "magic"}, "enum.invalid"), ({"category": "bogus"}, "enum.invalid"),
    ({"frequency": "weekly"}, "enum.invalid"), ({"confidence": "certain"}, "enum.invalid"), ({"evidence_type": "guess"}, "enum.invalid"),
    ({"volume_input_key": "Bad Key"}, "value.invalid_format"),
    ({"uncertainty_low_rate": "0.8"}, "value.out_of_range"),
    ({"uncertainty_low_rate": "1.1", "uncertainty_high_rate": "1.2"}, "value.out_of_range"),
    ({"uncertainty_low_rate": "0.8", "uncertainty_high_rate": "5.1"}, "value.out_of_range"),
    ({"uncertainty_low_rate": "0", "uncertainty_high_rate": "2"}, "value.out_of_range"),
    ({"source_refs": [{"type": "user_note"}] * 21}, "limit.exceeded"), ({"source_refs": [{"type": "bogus"}]}, "enum.invalid"),
    ({"source_refs": [{"type": "document", "quote": "x" * 501}]}, "value.too_long"),
    ({"source_refs": [{"type": "document", "label": "x" * 200, "path": "y" * 500, "quote": "z" * 400}]}, "value.invalid"),
    ({"evidence_type": "document_supported"}, "evidence.source_required"),
    ({"unknown_field": 1}, "field.unknown"), ({"status": "proposed"}, "field.unknown"), ({"source_type": "agent"}, "field.unknown"),
    ({"user_edited": True}, "field.unknown"),
]


@pytest.mark.parametrize("override,code", COST_BAD)
def test_cost_item_field_validation(app_client, case, override, code):
    r = app_client.post(url(case, "cost-items"), json=fixed_cost(1, **override))
    assert r.status_code == 422, r.text
    assert code in codes(r), r.json()
    assert revision(app_client, case) == 1  # nothing written, revision unchanged


COST_RULES = [
    ({"cost_type": "recurring", "frequency": None}, "cost.frequency_required"),
    ({"cost_type": "one_time", "frequency": "monthly"}, "cost.frequency_not_allowed"),
    ({"cost_type": "one_time", "frequency": None, "end_month": 5}, "cost.end_month_not_allowed"),
    ({"amount": None}, "cost.amount_required"),
    ({"unit_cost": "1"}, "cost.fixed_has_variable_fields"), ({"quantity": "1"}, "cost.fixed_has_variable_fields"),
    ({"volume_per_month": "1"}, "cost.fixed_has_variable_fields"), ({"volume_input_key": "monthly_volume"}, "cost.fixed_has_variable_fields"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": None, "volume_per_month": "5"}, "cost.unit_cost_required"),
    ({"cost_method": "volume_x_unit", "unit_cost": "1", "volume_per_month": "5"}, "cost.variable_has_amount"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": "1", "volume_per_month": "5", "frequency": "quarterly"}, "cost.variable_frequency"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": "1", "volume_per_month": "5", "quantity": "2"}, "cost.recurring_has_quantity"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": "1"}, "cost.volume_required"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": "1", "cost_type": "one_time", "frequency": None}, "cost.quantity_required"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": "1", "cost_type": "one_time", "frequency": None, "quantity": "5", "volume_per_month": "2"}, "cost.one_time_has_volume"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": "1", "cost_type": "one_time", "frequency": None, "quantity": "5", "volume_ramp_months": 2}, "cost.one_time_has_ramp"),
]


@pytest.mark.parametrize("override,code", COST_RULES)
def test_cost_item_cross_field_rules(app_client, case, override, code):
    body = fixed_cost(1, **override)
    if "volume_input_key" in override or "volume_per_month" in override or override.get("cost_method") == "volume_x_unit":
        pass
    r = app_client.post(url(case, "cost-items"), json=body)
    assert r.status_code == 422 and code in codes(r), r.text


def test_cost_boundary_values_are_accepted(app_client, case):
    r = app_client.post(url(case, "cost-items"), json=fixed_cost(1, amount="1000000000000.00", annual_escalation_rate="1", start_month=60, end_month=60,
                                                                   volume_ramp_months=36, uncertainty_low_rate="1", uncertainty_high_rate="1"))
    assert r.status_code == 201, r.text
    r = app_client.post(url(case, "cost-items"), json=fixed_cost(2, amount="0", annual_escalation_rate="0", start_month=0, name="x" * 200,
                                                                   uncertainty_low_rate="0.000001", uncertainty_high_rate="5"))
    assert r.status_code == 201, r.text


BENEFIT_BAD = [
    ({"realisation_rate": "1.01"}, "value.out_of_range"), ({"realisation_rate": "-0.1"}, "value.out_of_range"),
    ({"start_month": 0}, "value.out_of_range"), ({"start_month": 61}, "value.out_of_range"), ({"ramp_months": 37}, "value.out_of_range"),
    ({"start_month": 5, "end_month": 4}, "value.out_of_range"),
    ({"quantity_saved_per_unit": "1000000.01"}, "value.out_of_range"), ({"quantity_saved_per_unit": "-1"}, "value.out_of_range"),
    ({"value_per_unit": "1000000000.01"}, "value.out_of_range"), ({"volume_input_key": None, "volume_per_month": "1000000000.01"}, "value.out_of_range"),
    ({"benefit_type": "bogus"}, "enum.invalid"), ({"calc_method": "bogus"}, "enum.invalid"), ({"include_in_roi": "maybe"}, "value.invalid"),
    ({"volume_input_key": None}, "benefit.missing_volume"), ({"quantity_saved_per_unit": None}, "benefit.missing_quantity"),
    ({"value_per_unit": None}, "benefit.missing_value"),
    ({"calc_method": "fixed_monthly"}, "benefit.missing_amount"),
    ({"calc_method": "fixed_monthly", "fixed_monthly_amount": "1000000000000.01"}, "value.out_of_range"),
    ({"uncertainty_high_rate": "2"}, "value.out_of_range"),
]


@pytest.mark.parametrize("override,code", BENEFIT_BAD)
def test_benefit_validation(app_client, case, override, code):
    r = app_client.post(url(case, "benefit-items"), json=benefit(1, **override))
    assert r.status_code == 422 and code in codes(r), r.text


def test_benefit_boundaries_accepted(app_client, case):
    r = app_client.post(url(case, "benefit-items"), json=benefit(1, realisation_rate="1", start_month=60, ramp_months=36, quantity_saved_per_unit="1000000",
                                                                   value_per_unit="1000000000", end_month=60))
    assert r.status_code == 201, r.text


INPUT_BAD = [
    ({"key": "Monthly"}, "value.invalid_format"), ({"key": "1abc"}, "value.invalid_format"), ({"key": "a" * 64}, "value.invalid_format"),
    ({"key": "has space"}, "value.invalid_format"), ({"category": "bogus"}, "enum.invalid"), ({"label": ""}, "value.too_short"),
    ({"value_numeric": None}, "input.value_required"), ({"value_numeric": "-1"}, "value.out_of_range"),
    ({"value_numeric": "1000000000.01"}, "value.out_of_range"), ({"category": "current_cost", "value_numeric": "-5"}, "value.out_of_range"),
    ({"unit": "x" * 101}, "value.too_long"), ({"notes": "x" * 4001}, "value.too_long"),
]


@pytest.mark.parametrize("override,code", INPUT_BAD)
def test_input_validation(app_client, case, override, code):
    r = app_client.post(url(case, "inputs"), json=volume_input(1, **override))
    assert r.status_code == 422 and code in codes(r), r.text


def test_input_text_value_and_negative_numbers_outside_volume_categories(app_client, case):
    assert app_client.post(url(case, "inputs"), json={"category": "scope", "key": "scope_note", "label": "S", "value_text": "text", "expected_revision": 1}).status_code == 201
    r = app_client.post(url(case, "inputs"), json={"category": "other", "key": "delta", "label": "D", "value_numeric": "-5", "expected_revision": 2})
    assert r.status_code == 201


def test_duplicate_input_key_is_a_409_but_rejected_rows_do_not_count(app_client, case):
    first = app_client.post(url(case, "inputs"), json=volume_input(1)).json()
    dup = app_client.post(url(case, "inputs"), json=volume_input(2))
    assert dup.status_code == 409 and dup.json()["detail"]["code"] == "input.duplicate_key"
    assert revision(app_client, case) == 2
    app_client.patch(url(case, "inputs", first["id"]), json={"status": "rejected", "expected_revision": 2})
    assert app_client.post(url(case, "inputs"), json=volume_input(3)).status_code == 201
    r = app_client.patch(url(case, "inputs", first["id"]), json={"status": "accepted", "expected_revision": 4})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "input.duplicate_key"


@pytest.mark.parametrize("override,code", [
    ({"statement": ""}, "value.too_short"), ({"statement": "x" * 4001}, "value.too_long"), ({"category": "bogus"}, "enum.invalid"),
    ({"impact_level": "extreme"}, "enum.invalid"), ({"linked_entity_type": "cost_item"}, "assumption.link_incomplete"),
    ({"linked_entity_id": "00000000-0000-0000-0000-000000000001"}, "assumption.link_incomplete"), ({"linked_entity_type": "risk", "linked_entity_id": "00000000-0000-0000-0000-000000000001"}, "enum.invalid"),
])
def test_assumption_validation(app_client, case, override, code):
    r = app_client.post(url(case, "assumptions"), json={"statement": "s", "expected_revision": 1} | override)
    assert r.status_code == 422 and code in codes(r), r.text


def test_multiple_problems_are_all_reported(app_client, case):
    r = app_client.post(url(case, "cost-items"), json=fixed_cost(1, amount="-1", start_month=99, name=""))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "validation_failed"
    assert {i["path"] for i in r.json()["detail"]["issues"]} >= {"amount", "start_month", "name"}


# ------------------------------------------------------------------ list / get / patch / delete
def test_list_filters_and_get_one(app_client, case):
    a = app_client.post(url(case, "cost-items"), json=fixed_cost(1, name="A")).json()
    app_client.post(url(case, "cost-items"), json=fixed_cost(2, name="B"))
    lst = app_client.get(url(case, "cost-items")).json()
    assert [i["name"] for i in lst["items"]] == ["A", "B"] and lst["next_cursor"] is None
    assert app_client.get(url(case, "cost-items") + "?source_type=agent").json()["items"] == []
    assert len(app_client.get(url(case, "cost-items") + "?status=accepted&limit=1").json()["items"]) == 1
    assert app_client.get(url(case, "cost-items", a["id"])).json()["name"] == "A"
    assert app_client.get(url(case, "cost-items") + "?status=bogus").status_code == 422
    assert app_client.get(url(case, "cost-items", "00000000-0000-0000-0000-000000000000")).status_code == 404


def test_patch_merges_and_revalidates_the_whole_row(app_client, case):
    item = app_client.post(url(case, "cost-items"), json=fixed_cost(1)).json()
    r = app_client.patch(url(case, "cost-items", item["id"]), json={"amount": "3500", "expected_revision": 2})
    assert r.status_code == 200 and r.json()["amount"] == "3500.00" and r.json()["revision"] == 3 and r.json()["name"] == item["name"]
    # turning a fixed cost into a recurring variable one without the needed fields fails on the merged row
    r = app_client.patch(url(case, "cost-items", item["id"]), json={"cost_method": "volume_x_unit", "expected_revision": 3})
    assert r.status_code == 422 and "cost.unit_cost_required" in codes(r)
    # explicit null clears an optional field; null on a required one is rejected
    assert app_client.patch(url(case, "cost-items", item["id"]), json={"confidence": None, "expected_revision": 3}).json()["confidence"] is None
    assert app_client.patch(url(case, "cost-items", item["id"]), json={"name": None, "expected_revision": 4}).status_code == 422
    assert app_client.patch(url(case, "cost-items", item["id"]), json={"amount": "-1", "expected_revision": 4}).status_code == 422
    assert app_client.patch(url(case, "cost-items", item["id"]), json={"unknown": 1, "expected_revision": 4}).status_code == 422
    assert app_client.patch(url(case, "cost-items", item["id"]), json={"status": "proposed", "expected_revision": 4}).status_code == 422
    assert revision(app_client, case) == 4


def test_patch_noop_keeps_revision_and_conflicts_are_detected(app_client, case):
    item = app_client.post(url(case, "cost-items"), json=fixed_cost(1)).json()
    r = app_client.patch(url(case, "cost-items", item["id"]), json={"amount": "3000.00", "expected_revision": 2})
    assert r.status_code == 200 and r.json()["revision"] == 2
    r = app_client.patch(url(case, "cost-items", item["id"]), json={"amount": "1", "expected_revision": 1})
    assert r.status_code == 409 and r.json()["detail"]["current_revision"] == 2
    assert app_client.patch(url(case, "cost-items", item["id"]), json={"amount": "1"}).json()["detail"]["code"] == "revision.required"


def test_stale_write_after_another_writer(app_client, case):
    app_client.post(url(case, "cost-items"), json=fixed_cost(1, name="first"))
    r = app_client.post(url(case, "cost-items"), json=fixed_cost(1, name="second"))  # still using revision 1
    assert r.status_code == 409 and r.json()["detail"]["code"] == "revision_conflict"
    assert len(app_client.get(url(case, "cost-items")).json()["items"]) == 1


def test_delete_item(app_client, case):
    item = app_client.post(url(case, "cost-items"), json=fixed_cost(1)).json()
    assert app_client.delete(url(case, "cost-items", item["id"])).json()["detail"]["code"] == "revision.required"
    r = app_client.delete(url(case, "cost-items", item["id"]) + "?expected_revision=2")
    assert r.status_code == 204 and r.headers["X-Case-Revision"] == "3"
    assert app_client.get(url(case, "cost-items", item["id"])).status_code == 404
    assert app_client.delete(url(case, "cost-items", item["id"]) + "?expected_revision=3").status_code == 404
    assert app_client.delete(url(case, "cost-items", item["id"]), headers={"If-Match": "3"}).status_code == 404


def test_item_count_limits(app_client, db_engine, case):
    with db_engine.begin() as c:  # fill the case directly; the API limit is 100 assumptions per case
        c.execute(text("insert into poc6.assumptions (case_id, statement, source_type) select :c, 'a' || g, 'user' from generate_series(1, 100) g"), {"c": case["id"]})
    r = app_client.post(url(case, "assumptions"), json={"statement": "one too many", "expected_revision": 1})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "limit.exceeded"


# ------------------------------------------------------------------ provenance
def test_user_created_rows_have_user_provenance_and_edit_flag_logic(app_client, db_engine, case):
    item = app_client.post(url(case, "cost-items"), json=fixed_cost(1)).json()
    app_client.patch(url(case, "cost-items", item["id"]), json={"amount": "1", "expected_revision": 2})
    assert app_client.get(url(case, "cost-items", item["id"])).json()["user_edited"] is False  # user-created rows are not "edited imports"
    with db_engine.begin() as c:
        c.execute(text("update poc6.cost_items set source_type='agent', status='proposed' where id=:i"), {"i": item["id"]})
    r = app_client.patch(url(case, "cost-items", item["id"]), json={"amount": "2", "expected_revision": 3})
    assert r.json()["user_edited"] is True and r.json()["status"] == "proposed" and r.json()["source_type"] == "agent"
    # a review decision alone is not an edit of the value
    with db_engine.begin() as c:
        c.execute(text("update poc6.cost_items set user_edited=false where id=:i"), {"i": item["id"]})
    r = app_client.patch(url(case, "cost-items", item["id"]), json={"status": "accepted", "expected_revision": 4})
    assert r.json()["status"] == "accepted" and r.json()["user_edited"] is False


# ------------------------------------------------------------------ review
def _proposal(db_engine, case, table="cost_items", **cols):
    base = {"case_id": case["id"], "name": "Proposed", "cost_type": "one_time", "category": "other", "source_type": "agent", "status": "proposed"}
    base |= cols
    with db_engine.begin() as c:
        return str(c.execute(text(f"insert into poc6.{table} ({', '.join(base)}) values ({', '.join(':' + k for k in base)}) returning id"), base).scalar())


def test_review_accepts_and_rejects_proposals(app_client, db_engine, case):
    a = _proposal(db_engine, case, amount=100)
    b = _proposal(db_engine, case, amount=200, name="B")
    r = app_client.post(url(case, "cost-items") + "/review", json={"decisions": [{"id": a, "status": "accepted"}, {"id": b, "status": "rejected"}], "expected_revision": 1})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [i["status"] for i in body["items"]] == ["accepted", "rejected"] and body["revision"] == 2
    again = app_client.post(url(case, "cost-items") + "/review", json={"decisions": [{"id": a, "status": "accepted"}], "expected_revision": 2})
    assert again.json()["revision"] == 2  # already accepted: nothing changed, no bump


def test_review_cannot_accept_an_incomplete_proposal_and_is_atomic(app_client, db_engine, case):
    ok = _proposal(db_engine, case, amount=100)
    incomplete = _proposal(db_engine, case, name="No amount")
    r = app_client.post(url(case, "cost-items") + "/review",
                        json={"decisions": [{"id": ok, "status": "accepted"}, {"id": incomplete, "status": "accepted"}], "expected_revision": 1})
    assert r.status_code == 422 and "cost.amount_required" in codes(r)
    assert any(i["path"].startswith("decisions[1].") for i in r.json()["detail"]["issues"])
    assert app_client.get(url(case, "cost-items", ok)).json()["status"] == "proposed"  # nothing applied
    assert app_client.post(url(case, "cost-items") + "/review", json={"decisions": [{"id": incomplete, "status": "rejected"}], "expected_revision": 1}).status_code == 200


def test_review_validation_and_foreign_ids(app_client, db_engine, case):
    other = make_case(app_client, title="Other")
    foreign = _proposal(db_engine, other, amount=1)
    r = app_client.post(url(case, "cost-items") + "/review", json={"decisions": [{"id": foreign, "status": "accepted"}], "expected_revision": 1})
    assert r.status_code == 422 and "reference.cross_case" in codes(r)
    assert app_client.get(url(other, "cost-items", foreign)).json()["status"] == "proposed"
    for body in ({"decisions": [], "expected_revision": 1}, {"decisions": [{"id": foreign, "status": "proposed"}], "expected_revision": 1},
                 {"decisions": [{"id": "nope", "status": "accepted"}], "expected_revision": 1}, {"expected_revision": 1}):
        assert app_client.post(url(case, "cost-items") + "/review", json=body).status_code == 422
    assert app_client.post(url(case, "cost-items") + "/review", json={"decisions": [{"id": foreign, "status": "accepted"}]}).json()["detail"]["code"] == "revision.required"


# ------------------------------------------------------------------ bulk PUT
def test_bulk_put_upserts_atomically_with_one_revision_bump(app_client, case):
    existing = app_client.post(url(case, "cost-items"), json=fixed_cost(1, name="Keep")).json()
    items = [{"id": existing["id"], "name": "Renamed", "cost_type": "recurring", "category": "licence", "amount": "10", "frequency": "monthly", "start_month": 1},
             {"name": "New", "cost_type": "one_time", "category": "other", "amount": "5"}]
    r = app_client.put(url(case, "cost-items"), json={"items": items, "expected_revision": 2})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["revision"] == 3 and [i["name"] for i in body["items"]] == ["Renamed", "New"]
    assert body["items"][0]["annual_escalation_rate"] == "0.000000"  # PUT replaces: unsent fields return to defaults
    assert len(app_client.get(url(case, "cost-items")).json()["items"]) == 2


def test_bulk_put_is_all_or_nothing(app_client, case):
    good = {"name": "Good", "cost_type": "one_time", "category": "other", "amount": "5"}
    bad = {"name": "Bad", "cost_type": "one_time", "category": "other", "amount": "-5"}
    r = app_client.put(url(case, "cost-items"), json={"items": [good, bad], "expected_revision": 1})
    assert r.status_code == 422 and r.json()["detail"]["issues"][0]["path"].startswith("items[1].")
    assert app_client.get(url(case, "cost-items")).json()["items"] == [] and revision(app_client, case) == 1
    r = app_client.put(url(case, "cost-items"), json={"items": [good, {**good, "id": "00000000-0000-0000-0000-000000000001"}], "expected_revision": 1})
    assert r.status_code == 422 and "reference.cross_case" in codes(r) and app_client.get(url(case, "cost-items")).json()["items"] == []


def test_bulk_put_for_inputs_conflict_and_limits(app_client, case):
    r = app_client.put(url(case, "inputs"), json={"items": [volume_input(1) | {"expected_revision": None}, volume_input(1, key="other_volume") | {"expected_revision": None}], "expected_revision": 1})
    assert r.status_code == 422  # expected_revision is not allowed inside an item
    plain = lambda **o: {k: v for k, v in volume_input(1, **o).items() if k != "expected_revision"}  # noqa: E731
    r = app_client.put(url(case, "inputs"), json={"items": [plain(), plain(key="other_volume")], "expected_revision": 1})
    assert r.status_code == 200 and r.json()["revision"] == 2
    assert app_client.put(url(case, "inputs"), json={"items": [plain(key="third"), plain(key="third")], "expected_revision": 2}).status_code == 409
    assert len(app_client.get(url(case, "inputs")).json()["items"]) == 2
    too_many = [plain(key=f"k{i}") for i in range(201)]
    assert "limit.exceeded" in codes(app_client.put(url(case, "inputs"), json={"items": too_many, "expected_revision": 2}))
    assert app_client.put(url(case, "inputs"), json={"items": [], "expected_revision": 9}).status_code == 409


def test_every_mutation_is_audited(app_client, db_engine, case):
    item = app_client.post(url(case, "cost-items"), json=fixed_cost(1), headers={"X-Actor": "Pat"}).json()
    app_client.patch(url(case, "cost-items", item["id"]), json={"amount": "9", "expected_revision": 2})
    app_client.delete(url(case, "cost-items", item["id"]) + "?expected_revision=3")
    with db_engine.begin() as c:
        rows = c.execute(text("select event_type, entity_type, revision, actor from poc6.case_events where case_id=:i order by id"), {"i": case["id"]}).all()
    assert [(r[0], r[1], r[2]) for r in rows] == [("case.created", "business_case", 1), ("item.created", "cost_item", 2), ("item.updated", "cost_item", 3), ("item.deleted", "cost_item", 4)]
    assert rows[1][3] == "Pat"
