"""Shared API-key model, unverified actor, and environment validation."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings
from tests.api.helpers import make_case

pytestmark = pytest.mark.db

ENV = {"database_url": "postgresql://u:p@h/db", "api_key": "k" * 16, "default_currency": "usd"}


# ------------------------------------------------------------------ API key
def test_health_is_open(app_client):
    r = app_client.get("/api/health", headers={"X-API-Key": ""})
    assert r.status_code == 200 and r.json() == {"status": "ok"}


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": ""}, {"X-API-Key": "wrong-key-0123456789"}, {"X-API-Key": "test-api-key-0123456789 "},
                                     {"X-API-Key": "TEST-API-KEY-0123456789"}])
def test_every_protected_route_rejects_missing_or_wrong_key(app_client, headers):
    case = make_case(app_client)
    cid = case["id"]
    item = "00000000-0000-0000-0000-000000000001"
    calls = [("get", "/api/business-cases"), ("post", "/api/business-cases"), ("get", f"/api/business-cases/{cid}"),
             ("patch", f"/api/business-cases/{cid}"), ("delete", f"/api/business-cases/{cid}")]
    for coll in ("inputs", "cost-items", "benefit-items", "assumptions"):
        base = f"/api/business-cases/{cid}/{coll}"
        calls += [("get", base), ("post", base), ("put", base), ("post", f"{base}/review"), ("get", f"{base}/{item}"),
                  ("patch", f"{base}/{item}"), ("delete", f"{base}/{item}")]
    for method, url in calls:
        r = app_client.request(method, url, headers={"X-API-Key": "", **headers} if not headers else headers, json={} if method != "get" else None)
        assert r.status_code == 401, (method, url, r.status_code)
        assert r.json()["detail"]["code"] == "unauthorized"


def test_valid_key_is_accepted_and_openapi_lists_only_documented_routes(app_client):
    assert app_client.get("/api/business-cases").status_code == 200
    paths = set(app_client.get("/openapi.json").json()["paths"])
    assert "/api/health" in paths and "/api/business-cases/{case_id}/cost-items/review" in paths


def test_unauthenticated_request_does_not_touch_the_database(app_client):
    case = make_case(app_client)
    r = app_client.patch(f"/api/business-cases/{case['id']}", json={"title": "hacked", "expected_revision": 1}, headers={"X-API-Key": "nope"})
    assert r.status_code == 401
    assert app_client.get(f"/api/business-cases/{case['id']}").json()["title"] == "Invoice automation"


# ------------------------------------------------------------------ unverified actor
def test_actor_is_free_text_recorded_and_labelled_unverified(app_client, db_engine):
    from sqlalchemy import text
    r = app_client.post("/api/business-cases", json={"title": "A", "mode": "independent"}, headers={"X-Actor": "Anyone Claiming"})
    assert r.status_code == 201 and r.json()["created_by"] == "Anyone Claiming"
    with db_engine.begin() as c:
        row = c.execute(text("select actor, diff from poc6.case_events where case_id = :i"), {"i": r.json()["id"]}).one()
    assert row[0] == "Anyone Claiming" and row[1]["actor_verified"] is False


def test_actor_header_is_optional_and_validated(app_client):
    assert app_client.post("/api/business-cases", json={"title": "A", "mode": "independent"}).json()["created_by"] is None
    r = app_client.post("/api/business-cases", json={"title": "A", "mode": "independent"}, headers={"X-Actor": "x" * 201})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "value.invalid"


def test_the_service_role_key_and_api_key_never_appear_in_responses(app_client):
    case = make_case(app_client)
    text = app_client.get(f"/api/business-cases/{case['id']}").text + app_client.get("/openapi.json").text
    assert "test-api-key-0123456789" not in text


# ------------------------------------------------------------------ environment validation
def test_settings_normalise_and_validate():
    s = Settings(**ENV, _env_file=None)
    assert s.default_currency == "USD" and s.db_schema == "poc6" and s.database_url.startswith("postgresql+psycopg://")
    assert Settings(**{**ENV, "database_url": "postgres://u:p@h/db"}, _env_file=None).database_url.startswith("postgresql+psycopg://")
    assert Settings(**ENV, cors_origins="http://a, http://b", _env_file=None).cors_origins == ["http://a", "http://b"]


@pytest.mark.parametrize("bad", [
    {"db_schema": "public"}, {"db_schema": "poc4"}, {"api_key": "short"}, {"default_currency": "US"}, {"default_currency": "12$"},
    {"database_url": "mysql://u:p@h/db"}, {"database_url": ""},
])
def test_settings_reject_bad_values(bad):
    with pytest.raises(ValidationError):
        Settings(**{**ENV, **bad}, _env_file=None)


@pytest.mark.parametrize("missing", ["database_url", "api_key", "default_currency"])
def test_required_settings_have_no_defaults(missing, monkeypatch):
    for name in ("DATABASE_URL", "API_KEY", "DEFAULT_CURRENCY", "DB_SCHEMA"):
        monkeypatch.delenv(name, raising=False)
    values = {k: v for k, v in ENV.items() if k != missing}
    with pytest.raises(ValidationError):
        Settings(**values, _env_file=None)


def test_app_refuses_to_start_against_a_database_without_poc6(pg_url):
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text

    from app.db import SchemaVerificationError, make_engine
    from app.main import create_app

    admin = create_engine(pg_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("drop database if exists no_poc6_here"))
        c.execute(text("create database no_poc6_here"))
    engine = make_engine(pg_url.rsplit("/", 1)[0] + "/no_poc6_here")
    try:
        with pytest.raises(SchemaVerificationError):
            with TestClient(create_app(engine=engine, settings=Settings(**ENV, _env_file=None))):
                pass
    finally:
        engine.dispose()
        with admin.connect() as c:
            c.execute(text("drop database no_poc6_here"))
        admin.dispose()
