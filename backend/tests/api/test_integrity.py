"""Cross-case integrity enforced by the service layer (database-design.md section 4), and concurrency."""
from __future__ import annotations

import threading
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.errors import ApiError
from app.services import item_service, scenario_service
from app.services.item_service import KINDS
from tests.api.helpers import benefit, codes, fixed_cost, make_case, volume_input

pytestmark = pytest.mark.db


@pytest.fixture()
def two_cases(app_client):
    return make_case(app_client, title="A"), make_case(app_client, title="B")


def u(case, coll, item=None):
    return f"/api/business-cases/{case['id']}/{coll}" + (f"/{item}" if item else "")


def raw(db_engine, sql, **p):
    with db_engine.begin() as c:
        return c.execute(text(sql), p).scalar()


# ------------------------------------------------------------------ API: items never cross cases
@pytest.mark.parametrize("coll,factory", [("inputs", volume_input), ("cost-items", fixed_cost), ("benefit-items", benefit)])
def test_an_item_is_invisible_and_immutable_through_another_case(app_client, two_cases, coll, factory):
    a, b = two_cases
    item = app_client.post(u(a, coll), json=factory(1)).json()
    assert app_client.get(u(b, coll, item["id"])).status_code == 404
    assert app_client.patch(u(b, coll, item["id"]), json={"expected_revision": 1, "status": "rejected"}).status_code == 404
    assert app_client.delete(u(b, coll, item["id"]) + "?expected_revision=1").status_code == 404
    assert app_client.get(u(b, coll)).json()["items"] == []
    assert app_client.get(u(a, coll, item["id"])).status_code == 200
    assert app_client.get(f"/api/business-cases/{b['id']}").json()["revision"] == 1  # the failed attempts did not touch case B


def test_assumption_link_must_point_into_the_same_case(app_client, two_cases):
    a, b = two_cases
    cost_a = app_client.post(u(a, "cost-items"), json=fixed_cost(1)).json()
    ok = app_client.post(u(a, "assumptions"), json={"statement": "linked", "linked_entity_type": "cost_item", "linked_entity_id": cost_a["id"], "expected_revision": 2})
    assert ok.status_code == 201
    bad = app_client.post(u(b, "assumptions"), json={"statement": "stolen", "linked_entity_type": "cost_item", "linked_entity_id": cost_a["id"], "expected_revision": 1})
    assert bad.status_code == 422 and "reference.cross_case" in codes(bad)
    assert bad.json()["detail"]["issues"][0]["path"] == "linked_entity_id"
    ghost = app_client.post(u(a, "assumptions"), json={"statement": "ghost", "linked_entity_type": "benefit_item", "linked_entity_id": str(uuid.uuid4()), "expected_revision": 3})
    assert ghost.status_code == 422 and "reference.cross_case" in codes(ghost)  # same answer: other-case ids cannot be probed
    assert app_client.get(u(b, "assumptions")).json()["items"] == []


@pytest.mark.parametrize("entity,coll,factory", [("cost_item", "cost-items", fixed_cost), ("benefit_item", "benefit-items", benefit), ("case_input", "inputs", volume_input)])
def test_every_link_type_is_checked(app_client, two_cases, entity, coll, factory):
    a, b = two_cases
    target = app_client.post(u(a, coll), json=factory(1)).json()
    r = app_client.post(u(b, "assumptions"), json={"statement": "x", "linked_entity_type": entity, "linked_entity_id": target["id"], "expected_revision": 1})
    assert r.status_code == 422 and "reference.cross_case" in codes(r)


def test_link_to_a_scenario_of_the_same_case_is_allowed_but_not_of_another(app_client, two_cases):
    a, b = two_cases
    sid = app_client.get(f"/api/business-cases/{a['id']}?include=scenarios").json()["scenarios"][0]["id"]
    assert app_client.post(u(a, "assumptions"), json={"statement": "s", "linked_entity_type": "scenario", "linked_entity_id": sid, "expected_revision": 1}).status_code == 201
    assert app_client.post(u(b, "assumptions"), json={"statement": "s", "linked_entity_type": "scenario", "linked_entity_id": sid, "expected_revision": 1}).status_code == 422


def test_patch_and_bulk_put_also_enforce_the_link_rule(app_client, two_cases):
    a, b = two_cases
    cost_a = app_client.post(u(a, "cost-items"), json=fixed_cost(1)).json()
    mine = app_client.post(u(b, "assumptions"), json={"statement": "mine", "expected_revision": 1}).json()
    r = app_client.patch(u(b, "assumptions", mine["id"]), json={"linked_entity_type": "cost_item", "linked_entity_id": cost_a["id"], "expected_revision": 2})
    assert r.status_code == 422 and "reference.cross_case" in codes(r)
    r = app_client.put(u(b, "assumptions"), json={"items": [{"id": mine["id"], "statement": "mine", "linked_entity_type": "cost_item", "linked_entity_id": cost_a["id"]}], "expected_revision": 2})
    assert r.status_code == 422 and r.json()["detail"]["issues"][0]["path"] == "items[0].linked_entity_id"
    assert app_client.get(u(b, "assumptions", mine["id"])).json()["linked_entity_id"] is None


def test_bulk_put_cannot_update_a_row_of_another_case(app_client, two_cases):
    a, b = two_cases
    cost_a = app_client.post(u(a, "cost-items"), json=fixed_cost(1, name="A's")).json()
    r = app_client.put(u(b, "cost-items"), json={"items": [{"id": cost_a["id"], "name": "Hijacked", "cost_type": "one_time", "category": "other", "amount": "1"}], "expected_revision": 1})
    assert r.status_code == 422 and "reference.cross_case" in codes(r)
    assert app_client.get(u(a, "cost-items", cost_a["id"])).json()["name"] == "A's"


def test_source_refs_may_not_point_at_another_cases_rows(app_client, two_cases, db_engine):
    a, b = two_cases
    inp_a = app_client.post(u(a, "inputs"), json=volume_input(1)).json()
    own = app_client.post(u(a, "cost-items"), json=fixed_cost(2, source_refs=[{"type": "case_input", "id": inp_a["id"]}]))
    assert own.status_code == 201
    foreign = app_client.post(u(b, "cost-items"), json=fixed_cost(1, source_refs=[{"type": "case_input", "id": inp_a["id"]}]))
    assert foreign.status_code == 422 and "reference.cross_case" in codes(foreign)
    assert foreign.json()["detail"]["issues"][0]["path"] == "source_refs[0].id"
    # a reference to something that exists nowhere is left to validation (source.dangling), as is free text
    assert app_client.post(u(b, "cost-items"), json=fixed_cost(1, source_refs=[{"type": "case_input", "id": str(uuid.uuid4())}, {"type": "document", "id": "contract.pdf"}])).status_code == 201


# ------------------------------------------------------------------ service level: provenance ids
def _session(db_engine):
    return sessionmaker(bind=db_engine, expire_on_commit=False, autoflush=False)()


def _agent_run(db_engine, case_id):
    return raw(db_engine, "insert into poc6.agent_runs (case_id, agent, status) values (:c, 'cost_modeller', 'succeeded') returning id", c=case_id)


def _import_item(db_engine, case_id):
    imp = raw(db_engine, "insert into poc6.poc_imports (case_id, source_system, source_ref, snapshot, snapshot_hash, status) "
                         "values (:c, 'poc4', '{}', '{}', 'h', 'imported') returning id", c=case_id)
    return raw(db_engine, "insert into poc6.poc_import_items (import_id, entity_type, original_value, mapped_value, current_value) "
                          "values (:i, 'opportunity', '1', '1', '1') returning id", i=imp)


COST = {"name": "Proposed", "cost_type": "one_time", "category": "other", "amount": "10"}


def test_agent_run_must_belong_to_the_same_case(app_client, db_engine, two_cases):
    a, b = two_cases
    run_a = _agent_run(db_engine, a["id"])
    s = _session(db_engine)
    try:
        row = item_service.create_item(s, KINDS["cost-items"], uuid.UUID(a["id"]), COST, expected_revision=1, actor=None, source_type="agent", status="proposed", agent_run_id=run_a)
        assert row.agent_run_id == run_a and row.source_type == "agent" and row.status == "proposed"
        with pytest.raises(ApiError) as err:
            item_service.create_item(s, KINDS["cost-items"], uuid.UUID(b["id"]), COST, expected_revision=1, actor=None, source_type="agent", status="proposed", agent_run_id=run_a)
        assert err.value.status == 422 and err.value.code == "reference.cross_case" and err.value.issues[0]["path"] == "agent_run_id"
        with pytest.raises(ApiError):
            item_service.create_item(s, KINDS["cost-items"], uuid.UUID(b["id"]), COST, expected_revision=1, actor=None, source_type="agent", status="proposed", agent_run_id=uuid.uuid4())
    finally:
        s.close()
    assert raw(db_engine, "select count(*) from poc6.cost_items where case_id = :c", c=b["id"]) == 0
    assert app_client.get(f"/api/business-cases/{b['id']}").json()["revision"] == 1


def test_import_item_must_belong_to_the_same_case(app_client, db_engine, two_cases):
    a, b = two_cases
    item_a = _import_item(db_engine, a["id"])
    s = _session(db_engine)
    try:
        ok = item_service.create_item(s, KINDS["benefit-items"], uuid.UUID(a["id"]), {"name": "from import", "benefit_type": "other", "calc_method": "fixed_monthly"},
                                      expected_revision=1, actor=None, source_type="import", status="proposed", import_item_id=item_a)
        assert ok.import_item_id == item_a  # incomplete proposals are allowed
        with pytest.raises(ApiError) as err:
            item_service.create_item(s, KINDS["benefit-items"], uuid.UUID(b["id"]), {"name": "x", "benefit_type": "other", "calc_method": "fixed_monthly"},
                                     expected_revision=1, actor=None, source_type="import", status="proposed", import_item_id=item_a)
        assert err.value.code == "reference.cross_case" and err.value.issues[0]["path"] == "import_item_id"
    finally:
        s.close()


def test_source_ref_import_item_from_another_case_is_rejected(app_client, db_engine, two_cases):
    a, b = two_cases
    item_a = _import_item(db_engine, a["id"])
    r = app_client.post(u(b, "cost-items"), json=fixed_cost(1, source_refs=[{"type": "import_item", "id": str(item_a), "system": "poc4"}]))
    assert r.status_code == 422 and "reference.cross_case" in codes(r)
    assert app_client.post(u(a, "cost-items"), json=fixed_cost(1, source_refs=[{"type": "import_item", "id": str(item_a), "system": "poc4"}])).status_code == 201


def test_proposals_can_be_incomplete_but_the_api_default_is_accepted_and_complete(app_client, db_engine, two_cases):
    a, _ = two_cases
    s = _session(db_engine)
    try:
        row = item_service.create_item(s, KINDS["cost-items"], uuid.UUID(a["id"]), {"name": "Draft", "cost_type": "one_time", "category": "other"},
                                       expected_revision=1, actor=None, source_type="agent", status="proposed")
        assert row.amount is None
    finally:
        s.close()
    r = app_client.post(u(a, "cost-items"), json={"name": "Draft", "cost_type": "one_time", "category": "other", "expected_revision": 2})
    assert r.status_code == 422 and "cost.amount_required" in codes(r)


# ------------------------------------------------------------------ scenario adjustments
def _scenario(db_engine, case_id, kind):
    return raw(db_engine, "select id from poc6.scenarios where case_id = :c and kind = :k", c=case_id, k=kind)


def test_adjustment_targets_must_belong_to_the_same_case(app_client, db_engine, two_cases):
    a, b = two_cases
    cost_a = app_client.post(u(a, "cost-items"), json=fixed_cost(1)).json()
    ben_b = app_client.post(u(b, "benefit-items"), json=benefit(1)).json()
    s = _session(db_engine)
    try:
        worst_a = _scenario(db_engine, a["id"], "worst")
        rows = scenario_service.replace_adjustments(s, uuid.UUID(a["id"]), worst_a, [
            {"target_type": "cost_item", "target_id": uuid.UUID(cost_a["id"]), "parameter": "cost_multiplier", "value": Decimal("1.5")}])
        s.commit()
        assert len(rows) == 1
        for bad in ({"target_type": "benefit_item", "target_id": uuid.UUID(ben_b["id"]), "parameter": "benefit_multiplier", "value": Decimal("0.5")},
                    {"target_type": "cost_item", "target_id": uuid.uuid4(), "parameter": "cost_multiplier", "value": Decimal("1")}):
            with pytest.raises(ApiError) as err:
                scenario_service.replace_adjustments(s, uuid.UUID(a["id"]), worst_a, [bad])
            s.rollback()
            assert err.value.code == "reference.cross_case" and err.value.issues[0]["path"] == "adjustments[0].target_id"
        # the failed attempts did not disturb the stored adjustments
        assert raw(db_engine, "select count(*) from poc6.scenario_adjustments where scenario_id = :s", s=worst_a) == 1
        # a scenario of another case cannot be reached with this case id
        with pytest.raises(ApiError) as err:
            scenario_service.replace_adjustments(s, uuid.UUID(b["id"]), worst_a, [])
        assert err.value.status == 404
    finally:
        s.close()


@pytest.mark.parametrize("adj,code", [
    ({"target_type": "global", "parameter": "cost_multiplier", "value": Decimal("0")}, "value.out_of_range"),
    ({"target_type": "global", "parameter": "cost_multiplier", "value": Decimal("5.000001")}, "value.out_of_range"),
    ({"target_type": "global", "parameter": "delay_months", "value": Decimal("25")}, "value.out_of_range"),
    ({"target_type": "global", "parameter": "delay_months", "value": Decimal("1.5")}, "value.out_of_range"),
    ({"target_type": "global", "parameter": "nonsense", "value": Decimal("1")}, "enum.invalid"),
    ({"target_type": "everything", "parameter": "cost_multiplier", "value": Decimal("1")}, "enum.invalid"),
    ({"target_type": "cost_category", "parameter": "benefit_multiplier", "target_key": "licence", "value": Decimal("1")}, "scenario.invalid_target"),
])
def test_adjustment_bounds_and_shape(app_client, db_engine, two_cases, adj, code):
    a, _ = two_cases
    s = _session(db_engine)
    try:
        with pytest.raises(ApiError) as err:
            scenario_service.replace_adjustments(s, uuid.UUID(a["id"]), _scenario(db_engine, a["id"], "worst"), [adj])
        assert err.value.code == code
    finally:
        s.close()


def test_expected_scenario_cannot_receive_adjustments(app_client, db_engine, two_cases):
    a, _ = two_cases
    s = _session(db_engine)
    try:
        with pytest.raises(ApiError) as err:
            scenario_service.replace_adjustments(s, uuid.UUID(a["id"]), _scenario(db_engine, a["id"], "expected"),
                                                 [{"target_type": "global", "parameter": "cost_multiplier", "value": Decimal("1.1")}])
        assert err.value.code == "scenario.expected_adjusted"
        assert scenario_service.replace_adjustments(s, uuid.UUID(a["id"]), _scenario(db_engine, a["id"], "expected"), []) == []
    finally:
        s.close()


# ------------------------------------------------------------------ concurrency
def test_concurrent_writers_with_the_same_revision_only_one_wins(app_client, two_cases):
    a, _ = two_cases
    results: list[int] = []
    barrier = threading.Barrier(6)

    def write(i: int) -> None:
        barrier.wait()
        r = app_client.post(u(a, "cost-items"), json=fixed_cost(1, name=f"c{i}"))
        results.append(r.status_code)

    threads = [threading.Thread(target=write, args=(i,)) for i in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == [201, 409, 409, 409, 409, 409]
    assert len(app_client.get(u(a, "cost-items")).json()["items"]) == 1
    assert app_client.get(f"/api/business-cases/{a['id']}").json()["revision"] == 2


def test_concurrent_writers_that_retry_all_succeed_with_unique_revisions(app_client, two_cases):
    a, _ = two_cases
    revisions: list[int] = []
    lock = threading.Lock()

    def write(i: int) -> None:
        for _ in range(30):
            rev = app_client.get(f"/api/business-cases/{a['id']}").json()["revision"]
            r = app_client.post(u(a, "assumptions"), json={"statement": f"s{i}", "expected_revision": rev})
            if r.status_code == 201:
                with lock:
                    revisions.append(r.json()["revision"])
                return

    threads = [threading.Thread(target=write, args=(i,)) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(revisions) == [2, 3, 4, 5]  # no revision was issued twice
