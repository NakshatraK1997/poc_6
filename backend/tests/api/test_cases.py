"""Business case endpoints, revisions, errors."""
from __future__ import annotations

import pytest
from sqlalchemy import text

from tests.api.helpers import benefit, codes, fixed_cost, make_case, volume_input

pytestmark = pytest.mark.db


def test_create_case_defaults_and_three_default_scenarios(app_client, db_engine):
    r = app_client.post("/api/business-cases", json={"title": "Invoice automation", "mode": "independent"})
    assert r.status_code == 201
    case = r.json()
    assert case["status"] == "draft" and case["revision"] == 1 and case["horizon_months"] == 36 and case["discount_rate_annual"] is None
    assert case["currency"] == "EUR"  # DEFAULT_CURRENCY comes from the environment, not from code
    assert case["analysis_stale"] is False and case["open_issues"] is None
    assert r.headers["Location"].endswith(case["id"]) and r.headers["X-Case-Revision"] == "1"
    detail = app_client.get(f"/api/business-cases/{case['id']}?include=scenarios").json()
    by_kind = {s["kind"]: s for s in detail["scenarios"]}
    assert set(by_kind) == {"worst", "expected", "best"}
    assert by_kind["expected"]["adjustments"] == []
    assert {(a["parameter"], a["value"]) for a in by_kind["worst"]["adjustments"]} == {
        ("benefit_multiplier", "0.600000"), ("cost_multiplier", "1.200000"), ("delay_months", "2.000000")}
    assert {(a["parameter"], a["value"]) for a in by_kind["best"]["adjustments"]} == {("benefit_multiplier", "1.200000"), ("cost_multiplier", "0.900000")}
    assert all(a["target_type"] == "global" for s in by_kind.values() for a in s["adjustments"])
    with db_engine.begin() as c:
        assert c.execute(text("select event_type from poc6.case_events where case_id=:i"), {"i": case["id"]}).scalars().all() == ["case.created"]


def test_create_case_with_explicit_values(app_client):
    case = make_case(app_client, currency="GBP", horizon_months=24, discount_rate_annual="0.08", company_name="Acme", industry="Logistics",
                     use_case_title="Triage", use_case_description="d")
    assert (case["currency"], case["horizon_months"], case["discount_rate_annual"]) == ("GBP", 24, "0.080000")


@pytest.mark.parametrize("body,code", [
    ({"mode": "independent"}, "field.required"),
    ({"title": "", "mode": "independent"}, "value.too_short"),
    ({"title": "x" * 201, "mode": "independent"}, "value.too_long"),
    ({"title": "bad\u0007", "mode": "independent"}, "value.invalid"),
    ({"title": "t", "mode": "hybrid"}, "enum.invalid"),
    ({"title": "t", "mode": "independent", "currency": "eur"}, "value.invalid_format"),
    ({"title": "t", "mode": "independent", "currency": "EURO"}, "value.invalid_format"),
    ({"title": "t", "mode": "independent", "horizon_months": 11}, "value.out_of_range"),
    ({"title": "t", "mode": "independent", "horizon_months": 61}, "value.out_of_range"),
    ({"title": "t", "mode": "independent", "horizon_months": "36"}, "value.invalid"),
    ({"title": "t", "mode": "independent", "discount_rate_annual": "1.01"}, "value.out_of_range"),
    ({"title": "t", "mode": "independent", "discount_rate_annual": "-0.1"}, "value.out_of_range"),
    ({"title": "t", "mode": "independent", "discount_rate_annual": "0.1234567"}, "value.out_of_range"),
    ({"title": "t", "mode": "independent", "use_case_description": "x" * 4001}, "value.too_long"),
    ({"title": "t", "mode": "independent", "status": "approved"}, "field.unknown"),
    ({"title": "t", "mode": "independent", "revision": 9}, "field.unknown"),
    ({"title": "t", "mode": "independent", "id": "00000000-0000-0000-0000-000000000000"}, "field.unknown"),
])
def test_create_case_validation(app_client, body, code):
    r = app_client.post("/api/business-cases", json=body)
    assert r.status_code == 422, r.text
    assert code in codes(r)
    issue = r.json()["detail"]["issues"][0]
    assert issue["severity"] == "error" and "path" in issue and "message" in issue


@pytest.mark.parametrize("boundary", [{"horizon_months": 12}, {"horizon_months": 60}, {"discount_rate_annual": "0"}, {"discount_rate_annual": "1"},
                                      {"title": "x" * 200}])
def test_create_case_boundaries_accepted(app_client, boundary):
    assert app_client.post("/api/business-cases", json={"title": "t", "mode": "integrated"} | boundary).status_code == 201


def test_malformed_json_is_a_422_with_the_standard_shape(app_client):
    r = app_client.post("/api/business-cases", content="{not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 422 and "code" in r.json()["detail"]


def test_get_case_aggregate_counts_and_unknown_id(app_client):
    case = make_case(app_client)
    app_client.post(f"/api/business-cases/{case['id']}/inputs", json=volume_input(1))
    got = app_client.get(f"/api/business-cases/{case['id']}").json()
    assert got["counts"] == {"inputs": 1, "costs": 0, "benefits": 0, "assumptions": 0} and got["revision"] == 2
    assert app_client.get("/api/business-cases/00000000-0000-0000-0000-000000000000").status_code == 404
    r = app_client.get("/api/business-cases/not-a-uuid")
    assert r.status_code == 422


def test_include_collections_and_unsupported_includes(app_client):
    case = make_case(app_client)
    app_client.post(f"/api/business-cases/{case['id']}/inputs", json=volume_input(1))
    app_client.post(f"/api/business-cases/{case['id']}/cost-items", json=fixed_cost(2))
    got = app_client.get(f"/api/business-cases/{case['id']}?include=inputs,costs,benefits,assumptions").json()
    assert len(got["inputs"]) == 1 and len(got["costs"]) == 1 and got["benefits"] == [] and got["assumptions"] == []
    assert got["costs"][0]["amount"] == "3000.00" and isinstance(got["costs"][0]["amount"], str)
    r = app_client.get(f"/api/business-cases/{case['id']}?include=analysis")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "include.not_available"
    assert app_client.get(f"/api/business-cases/{case['id']}?include=bogus").json()["detail"]["code"] == "include.unknown"


def test_list_filters_search_and_pagination(app_client):
    a = make_case(app_client, title="Alpha invoices", mode="independent")
    b = make_case(app_client, title="Beta onboarding", mode="integrated")
    make_case(app_client, title="100%_sure", mode="independent")
    ids = lambda r: {i["id"] for i in r.json()["items"]}  # noqa: E731
    assert ids(app_client.get("/api/business-cases?mode=integrated")) == {b["id"]}
    assert ids(app_client.get("/api/business-cases?q=ALPHA")) == {a["id"]}
    assert len(app_client.get("/api/business-cases?q=%25").json()["items"]) == 1  # '%' is literal, not a wildcard
    assert app_client.get("/api/business-cases?status=archived").json()["items"] == []
    first = app_client.get("/api/business-cases?limit=2").json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = app_client.get(f"/api/business-cases?limit=2&cursor={first['next_cursor']}").json()
    assert len(second["items"]) == 1 and second["next_cursor"] is None
    assert not ids(app_client.get("/api/business-cases?limit=2")) & {i["id"] for i in second["items"]}
    summary = first["items"][0]
    assert set(summary) == {"id", "title", "mode", "status", "revision", "currency", "updated_at", "headline"} and summary["headline"] is None
    assert app_client.get("/api/business-cases?limit=0").status_code == 422
    assert app_client.get("/api/business-cases?limit=201").status_code == 422
    assert codes(app_client.get("/api/business-cases?cursor=garbage")) == {"cursor.invalid"}
    assert app_client.get("/api/business-cases?status=bogus").status_code == 422


# ------------------------------------------------------------------ PATCH, revisions
def test_patch_case_bumps_revision_and_validates(app_client):
    case = make_case(app_client)
    r = app_client.patch(f"/api/business-cases/{case['id']}", json={"title": "New", "horizon_months": 48, "expected_revision": 1})
    assert r.status_code == 200 and r.json()["revision"] == 2 and r.json()["title"] == "New" and r.headers["X-Case-Revision"] == "2"
    for body, code in [({"horizon_months": 5}, "value.out_of_range"), ({"title": None}, "field.required"), ({"status": "approved"}, "enum.invalid"),
                       ({"status": "analysed"}, "enum.invalid"), ({"revision": 7}, "field.unknown")]:
        r = app_client.patch(f"/api/business-cases/{case['id']}", json=body | {"expected_revision": 2})
        assert r.status_code == 422 and code in codes(r), (body, r.text)
    assert app_client.get(f"/api/business-cases/{case['id']}").json()["revision"] == 2


def test_patch_without_changes_does_not_bump_revision(app_client):
    case = make_case(app_client)
    r = app_client.patch(f"/api/business-cases/{case['id']}", json={"title": case["title"], "expected_revision": 1})
    assert r.status_code == 200 and r.json()["revision"] == 1


def test_revision_conflict_and_requirement(app_client):
    case = make_case(app_client)
    url = f"/api/business-cases/{case['id']}"
    r = app_client.patch(url, json={"title": "X", "expected_revision": 5})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "revision_conflict" and r.json()["detail"]["current_revision"] == 1
    assert app_client.patch(url, json={"title": "X"}).json()["detail"]["code"] == "revision.required"
    assert app_client.patch(url, json={"title": "X", "expected_revision": 0}).status_code == 422


def test_if_match_header_is_an_alternative(app_client):
    case = make_case(app_client)
    url = f"/api/business-cases/{case['id']}"
    assert app_client.patch(url, json={"title": "X"}, headers={"If-Match": '"1"'}).status_code == 200
    assert app_client.patch(url, json={"title": "Y"}, headers={"If-Match": "W/2"}).status_code == 200
    assert app_client.patch(url, json={"title": "Z"}, headers={"If-Match": "1"}).status_code == 409
    assert app_client.patch(url, json={"title": "Z"}, headers={"If-Match": "abc"}).json()["detail"]["code"] == "revision.invalid"
    r = app_client.patch(url, json={"title": "Z", "expected_revision": 3}, headers={"If-Match": "2"})
    assert r.json()["detail"]["code"] == "revision.ambiguous"


# ------------------------------------------------------------------ archive / delete
def test_delete_archives_by_default_and_blocks_edits(app_client):
    case = make_case(app_client)
    url = f"/api/business-cases/{case['id']}"
    assert app_client.delete(url).json()["detail"]["code"] == "revision.required"
    r = app_client.delete(f"{url}?expected_revision=1")
    assert r.status_code == 204 and r.headers["X-Case-Revision"] == "2"
    got = app_client.get(url).json()
    assert got["status"] == "archived" and got["revision"] == 2
    assert app_client.get("/api/business-cases?status=archived").json()["items"][0]["id"] == case["id"]
    r = app_client.patch(url, json={"title": "X", "expected_revision": 2})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "case_archived"
    r = app_client.post(f"{url}/cost-items", json=fixed_cost(2))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "case_archived"
    assert app_client.delete(f"{url}?expected_revision=2").status_code == 204  # archiving again is a no-op
    assert app_client.get(url).json()["revision"] == 2


def test_archive_via_patch_status(app_client):
    case = make_case(app_client)
    r = app_client.patch(f"/api/business-cases/{case['id']}", json={"status": "archived", "expected_revision": 1})
    assert r.status_code == 200 and r.json()["status"] == "archived" and r.json()["revision"] == 2


def test_hard_delete_cascades_to_everything(app_client, db_engine):
    case = make_case(app_client)
    cid = case["id"]
    app_client.post(f"/api/business-cases/{cid}/inputs", json=volume_input(1))
    app_client.post(f"/api/business-cases/{cid}/cost-items", json=fixed_cost(2))
    app_client.post(f"/api/business-cases/{cid}/benefit-items", json=benefit(3))
    app_client.post(f"/api/business-cases/{cid}/assumptions", json={"statement": "s", "expected_revision": 4})
    r = app_client.delete(f"/api/business-cases/{cid}?hard=true&expected_revision=5")
    assert r.status_code == 204
    assert app_client.get(f"/api/business-cases/{cid}").status_code == 404
    with db_engine.begin() as c:
        for t in ("case_inputs", "cost_items", "benefit_items", "assumptions", "scenarios", "case_events"):
            assert c.execute(text(f"select count(*) from poc6.{t} where case_id = :i"), {"i": cid}).scalar() == 0
        assert c.execute(text("select count(*) from poc6.scenario_adjustments sa left join poc6.scenarios s on s.id = sa.scenario_id where s.id is null")).scalar() == 0


def test_hard_delete_needs_the_current_revision(app_client):
    case = make_case(app_client)
    r = app_client.delete(f"/api/business-cases/{case['id']}?hard=true&expected_revision=9")
    assert r.status_code == 409
    assert app_client.get(f"/api/business-cases/{case['id']}").status_code == 200


def test_unknown_case_returns_404_for_mutations(app_client):
    ghost = "00000000-0000-0000-0000-000000000000"
    assert app_client.patch(f"/api/business-cases/{ghost}", json={"title": "x", "expected_revision": 1}).status_code == 404
    assert app_client.delete(f"/api/business-cases/{ghost}?expected_revision=1").status_code == 404
    assert app_client.post(f"/api/business-cases/{ghost}/cost-items", json=fixed_cost(1)).status_code == 404


def test_audit_trail_records_changes(app_client, db_engine):
    case = make_case(app_client)
    app_client.patch(f"/api/business-cases/{case['id']}", json={"title": "Renamed", "expected_revision": 1}, headers={"X-Actor": "Sam"})
    with db_engine.begin() as c:
        rows = c.execute(text("select event_type, revision, actor, diff from poc6.case_events where case_id=:i order by id"), {"i": case["id"]}).all()
    assert [r[0] for r in rows] == ["case.created", "case.updated"] and [r[1] for r in rows] == [1, 2]
    assert rows[1][2] == "Sam" and rows[1][3]["before"] == {"title": "Invoice automation"} and rows[1][3]["after"] == {"title": "Renamed"}
