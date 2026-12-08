from __future__ import annotations

from decimal import Decimal

import pytest

HEAD = {"X-Actor": "analyst-a"}


def row(**over):
    body = {"library": "dev_rate_card", "name": "Senior ML engineer", "unit": "per day", "currency": "EUR", "value_low": "500", "value_expected": "600",
            "value_high": "750", "source_name": "Internal rate card FY test", "source_reference": "sheet 2", "assumptions": "Blended onshore rate, excludes travel",
            "confidence": "medium"}
    return body | over


def test_libraries_ship_empty_and_list_all_eight(client):
    libs = client.get("/api/reference-data/libraries").json()
    assert {i["library"] for i in libs["items"]} == {"dev_rate_card", "cloud_pricing", "llm_pricing", "support_maintenance", "productivity_benchmark",
                                                    "time_saving", "error_reduction", "revenue_improvement"}
    assert all(i["active"] == 0 for i in libs["items"])
    assert client.get("/api/reference-data").json() == {"items": [], "total": 0}  # nothing is seeded


def test_create_get_list_and_filter(client):
    r = client.post("/api/reference-data", json=row(), headers=HEAD)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["verification_status"] == "unverified" and body["created_by"] == "analyst-a" and body["agent"] == "cost_modeller"
    assert Decimal(body["value_expected"]) == Decimal("600")
    assert client.get(f"/api/reference-data/{body['id']}").json()["name"] == "Senior ML engineer"
    client.post("/api/reference-data", json=row(library="time_saving", name="Invoice keying", unit="minutes per unit", currency=None, value_low="2",
                                                value_expected="3", value_high="4", industry="Finance"))
    assert client.get("/api/reference-data?library=time_saving").json()["total"] == 1
    assert client.get("/api/reference-data?industry=finance").json()["total"] == 1
    assert client.get("/api/reference-data?q=senior").json()["total"] == 1


@pytest.mark.parametrize("over,code", [
    ({"value_low": "700"}, "range.invalid"),
    ({"value_high": "100"}, "range.invalid"),
    ({"currency": None}, "currency.required"),
    ({"library": "llm_pricing"}, "attributes.token_direction"),
])
def test_validation_rules(client, over, code):
    r = client.post("/api/reference-data", json=row(**over))
    assert r.status_code == 422 and code in {i["code"] for i in r.json()["detail"]["issues"]} | {r.json()["detail"]["code"]}


@pytest.mark.parametrize("missing", ["source_name", "assumptions", "confidence", "unit", "value_low", "value_high"])
def test_source_assumptions_confidence_and_range_are_mandatory(client, missing):
    body = row()
    body.pop(missing)
    assert client.post("/api/reference-data", json=body).status_code == 422


def test_unknown_field_and_blank_source_are_rejected(client):
    assert client.post("/api/reference-data", json=row(verification_status="verified")).status_code == 422
    assert client.post("/api/reference-data", json=row(source_name="")).status_code == 422
    assert client.post("/api/reference-data", json=row(assumptions="")).status_code == 422


def test_verification_needs_a_named_actor_and_is_reset_by_material_edits(client):
    rid = client.post("/api/reference-data", json=row()).json()["id"]
    assert client.post(f"/api/reference-data/{rid}/verification", json={"verified": True}).status_code == 422  # no X-Actor
    v = client.post(f"/api/reference-data/{rid}/verification", json={"verified": True}, headers={"X-Actor": "checker"}).json()
    assert v["verification_status"] == "verified" and v["verified_by"] == "checker" and v["verified_by_is_unverified_actor"] is True
    # an edit of a value or source invalidates the check
    p = client.patch(f"/api/reference-data/{rid}", json={"value_expected": "610", "value_high": "760"}, headers=HEAD).json()
    assert p["verification_status"] == "unverified" and p["verified_by"] is None
    client.post(f"/api/reference-data/{rid}/verification", json={"verified": True}, headers={"X-Actor": "checker"})
    p = client.patch(f"/api/reference-data/{rid}", json={"active": False}, headers=HEAD).json()  # retiring is not a material change
    assert p["verification_status"] == "verified" and p["active"] is False


def test_patch_revalidates_the_merged_row_and_rejects_nulls(client):
    rid = client.post("/api/reference-data", json=row()).json()["id"]
    assert client.patch(f"/api/reference-data/{rid}", json={"value_low": "9999"}).status_code == 422
    assert client.patch(f"/api/reference-data/{rid}", json={"source_name": None}).status_code == 422
    assert client.patch("/api/reference-data/00000000-0000-0000-0000-000000000000", json={"name": "x"}).status_code == 404


def test_duplicate_active_rows_conflict_but_retired_ones_do_not(client):
    first = client.post("/api/reference-data", json=row()).json()
    dup = client.post("/api/reference-data", json=row())
    assert dup.status_code == 409 and dup.json()["detail"]["code"] == "reference.duplicate"
    client.patch(f"/api/reference-data/{first['id']}", json={"active": False})
    assert client.post("/api/reference-data", json=row(value_expected="650")).status_code == 201


def test_bulk_import_is_all_or_nothing(client):
    good, bad = row(name="A"), row(name="B", value_low="900")
    r = client.post("/api/reference-data/import", json={"items": [good, bad]})
    assert r.status_code == 422
    assert client.get("/api/reference-data").json()["total"] == 0
    ok = client.post("/api/reference-data/import", json={"items": [good, row(name="B")]})
    assert ok.status_code == 201 and ok.json()["created"] == 2
    dup = client.post("/api/reference-data/import", json={"items": [row(name="C"), row(name="A")]})
    assert dup.status_code == 409 and client.get("/api/reference-data").json()["total"] == 2


def test_reference_routes_need_the_api_key(client):
    assert client.get("/api/reference-data", headers={"X-API-Key": "wrong"}).status_code == 401


# ------------------------------------------------------------------ calculator
def llm_row(direction, name, price):
    return row(library="llm_pricing", name=name, unit="per 1M tokens", value_low=str(Decimal(price) * Decimal("0.9")), value_expected=price,
               value_high=str(Decimal(price) * Decimal("1.1")), attributes={"token_direction": direction, "provider": "test", "model": "m"},
               source_name="Provider price page (test value)")


def test_llm_calculator_is_exact_decimal_arithmetic(client):
    r = client.post("/api/calculators/llm-usage", json={"input_tokens_per_request": "1200", "output_tokens_per_request": "400", "requests_per_month": "2000",
                                                        "input_price_per_million": "3.00", "output_price_per_million": "15.00"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert Decimal(b["cost_per_request"]) == Decimal("0.0096")  # 1200*3/1e6 + 400*15/1e6
    assert Decimal(b["estimated_monthly_cost"]) == Decimal("19.2")
    assert Decimal(b["cost_per_1000_requests"]) == Decimal("9.6")
    assert "not a client price commitment" in b["note"]


def test_llm_calculator_warns_when_four_decimals_lose_precision(client):
    r = client.post("/api/calculators/llm-usage", json={"input_tokens_per_request": "100", "output_tokens_per_request": "10",
                                                        "input_price_per_million": "0.15", "output_price_per_million": "0.60"}).json()
    assert Decimal(r["cost_per_request"]) == Decimal("0.000021") and any("1,000 requests" in w for w in r["warnings"])


def test_llm_calculator_cached_tokens(client):
    r = client.post("/api/calculators/llm-usage", json={"input_tokens_per_request": "1000", "cached_input_tokens_per_request": "400", "output_tokens_per_request": "0",
                                                        "input_price_per_million": "10", "output_price_per_million": "0", "cached_input_price_per_million": "1"}).json()
    assert Decimal(r["cost_per_request"]) == Decimal("0.0064")
    bad = client.post("/api/calculators/llm-usage", json={"input_tokens_per_request": "10", "cached_input_tokens_per_request": "11", "output_tokens_per_request": "0",
                                                          "input_price_per_million": "1", "output_price_per_million": "1", "cached_input_price_per_million": "1"})
    assert bad.status_code == 422


def test_llm_calculator_uses_reference_rows_and_reports_their_status(client):
    i = client.post("/api/reference-data", json=llm_row("input", "model m input", "3")).json()["id"]
    o = client.post("/api/reference-data", json=llm_row("output", "model m output", "15")).json()["id"]
    r = client.post("/api/calculators/llm-usage", json={"input_tokens_per_request": "1000", "output_tokens_per_request": "1000",
                                                        "input_price_reference_id": i, "output_price_reference_id": o}).json()
    assert Decimal(r["cost_per_request"]) == Decimal("0.018") and r["currency"] == "EUR"
    assert [s["id"] for s in r["price_sources"]] == [i, o] and any("unverified" in w for w in r["warnings"])
    wrong = client.post("/api/calculators/llm-usage", json={"input_tokens_per_request": "1", "output_tokens_per_request": "1",
                                                            "input_price_reference_id": o, "output_price_reference_id": o})
    assert wrong.status_code == 422 and wrong.json()["detail"]["code"] == "reference.mismatch"
    assert client.post("/api/calculators/llm-usage", json={"input_tokens_per_request": "1", "output_tokens_per_request": "1"}).status_code == 422
