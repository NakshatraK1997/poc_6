"""POC 4 adapter against mocked responses: mapping inputs, retries, unavailable service, invalid responses. No database needed."""
import httpx
import pytest

from app.adapters.poc4 import Poc4Client
from app.errors import ApiError
from app.services import import_service as svc
from tests.stage4.poc4_fixtures import AID, DID, FakePoc4


def test_fetch_reads_the_three_documented_endpoints_with_get_only():
    fake = FakePoc4()
    snap = fake.client().fetch(AID)
    assert [p for _, p in fake.calls] == [f"/api/analyses/{AID}", f"/api/analyses/{AID}/stage3", f"/api/analyses/{AID}/stage4"]
    assert fake.methods == {"GET"}  # POC 4 data can never be modified from POC 6
    assert snap.analysis.process.title == "Supplier invoice handling" and len(snap.findings) == 1 and len(snap.opportunities) == 2
    assert snap.simulation.inputs.monthly_volume == 2000 and snap.source_version == "fp123" and snap.stale is False
    assert set(snap.raw) == {"analysis", "stage3", "stage4"}


def test_documents_listing_marks_which_have_an_analysis():
    fake = FakePoc4()
    docs = fake.client().list_documents()
    assert docs == [{"document_id": DID, "filename": "invoice-sop.pdf", "status": "ready", "created_at": "2026-01-01T09:00:00Z", "analysis_id": AID}]
    fake.set(f"/api/documents/{DID}/analysis", (404, {"detail": "No analysis for this document"}))
    assert fake.client().list_documents()[0]["analysis_id"] is None


def test_transient_failures_are_retried_with_backoff_then_succeed():
    fake = FakePoc4().set(f"/api/analyses/{AID}", [(503, {"detail": "down"}), (502, {"detail": "bad gateway"}), (200, FakePoc4().routes[f"/api/analyses/{AID}"])])
    snap = fake.client().fetch(AID)
    assert snap.analysis.id == AID
    assert fake.sleeps == [0.1, 0.2]  # exponential back-off, injected sleep so the test is instant
    assert sum(1 for _, p in fake.calls if p == f"/api/analyses/{AID}") == 3


def test_timeouts_and_connection_errors_are_retried_then_reported_as_unavailable():
    fake = FakePoc4().set(f"/api/analyses/{AID}", [httpx.ConnectTimeout("t"), httpx.ConnectError("c")])
    with pytest.raises(ApiError) as e:
        fake.client(retries=2).fetch(AID)
    assert e.value.status == 503 and e.value.code == "source_unavailable"
    assert len([1 for _, p in fake.calls if p == f"/api/analyses/{AID}"]) == 3  # first attempt + 2 retries


def test_persistent_5xx_is_unavailable():
    fake = FakePoc4().set(f"/api/analyses/{AID}", (500, {"detail": "boom"}))
    with pytest.raises(ApiError) as e:
        fake.client(retries=1).fetch(AID)
    assert (e.value.status, e.value.code) == (503, "source_unavailable")


def test_no_retry_for_client_errors():
    fake = FakePoc4().set(f"/api/analyses/{AID}", (422, {"detail": "bad"}))
    with pytest.raises(ApiError) as e:
        fake.client().fetch(AID)
    assert (e.value.status, e.value.code) == (502, "source_contract_mismatch") and fake.sleeps == []


def test_unknown_analysis_is_404():
    fake = FakePoc4()
    with pytest.raises(ApiError) as e:
        fake.client().fetch("00000000-0000-0000-0000-000000000000")
    assert e.value.status == 404


def test_missing_stages_are_none_not_errors():
    fake = FakePoc4().set(f"/api/analyses/{AID}/stage3", (404, {"detail": "Stage 3 has not been run"})).set(f"/api/analyses/{AID}/stage4", (404, {"detail": "x"}))
    snap = fake.client().fetch(AID)
    assert snap.findings is None and snap.opportunities is None and snap.simulation is None
    _, warnings = svc.build_items(snap)
    assert {"stage3_missing", "simulation_missing"} <= {w["code"] for w in warnings}


@pytest.mark.parametrize("bad", [
    {"id": AID},                                           # no process
    {"id": AID, "process": {"title": "t", "steps": "nope"}},  # steps not a list
    [],                                                    # not an object
])
def test_unexpected_shapes_are_contract_mismatches(bad):
    fake = FakePoc4().set(f"/api/analyses/{AID}", bad)
    with pytest.raises(ApiError) as e:
        fake.client().fetch(AID)
    assert (e.value.status, e.value.code) == (502, "source_contract_mismatch")


def test_non_json_body_is_a_contract_mismatch():
    fake = FakePoc4().set(f"/api/analyses/{AID}", (200, "<html>maintenance</html>"))
    with pytest.raises(ApiError) as e:
        fake.client().fetch(AID)
    assert e.value.code == "source_contract_mismatch"


def test_stage3_with_malformed_finding_is_a_contract_mismatch():
    s3 = FakePoc4().edit(f"/api/analyses/{AID}/stage3")
    del s3["bottlenecks"]["findings"][0]["title"]
    with pytest.raises(ApiError) as e:
        FakePoc4().set(f"/api/analyses/{AID}/stage3", s3).client().fetch(AID)
    assert e.value.code == "source_contract_mismatch"


def test_unconfigured_base_url_is_unavailable_without_any_request():
    fake = FakePoc4()
    c = Poc4Client(None, client=httpx.Client(transport=httpx.MockTransport(fake._handle)))
    assert c.configured is False and c.ping() is False
    with pytest.raises(ApiError) as e:
        c.fetch(AID)
    assert e.value.code == "source_unavailable" and fake.calls == []


# ------------------------------------------------------------------ mapping (pure)
def items_of(fake=None):
    return svc.build_items((fake or FakePoc4()).client().fetch(AID))


def test_mapping_keeps_source_paths_and_never_creates_amounts():
    items, warnings = items_of()
    by_type = {}
    for it in items:
        by_type.setdefault(it["entity_type"], []).append(it)
    assert [i["source_path"] for i in by_type["process_step"]] == ["process.steps[0]", "process.steps[1]", "process.steps[2]"]
    assert "Stated duration (free text from the SOP, not converted): 2 days" in by_type["process_step"][0]["mapped_value"]["value_text"]
    assert "value_numeric" not in by_type["process_step"][0]["mapped_value"]  # durations are never turned into numbers
    (opp,) = by_type["opportunity"]  # only the accepted opportunity (o2 is pending in POC 4)
    assert opp["source_entity_id"] == "o1" and opp["target_kind"] == "benefit_item" and opp["is_ai_estimate"]
    assert set(opp["mapped_value"]) == {"name", "benefit_type", "calc_method", "rationale", "evidence_type", "confidence"}  # no amount, no rate, no volume
    assert "not a quantified saving" in opp["mapped_value"]["rationale"]
    assert opp["original_value"]["expected_benefit"] == "Much faster handling and fewer errors"  # provenance keeps the source text
    assert {w["code"] for w in warnings} == {"ai_estimates"}


def test_mapping_simulation_inputs_scenarios_and_context_only_savings():
    items, _ = items_of()
    inputs = {i["mapped_value"]["key"]: i for i in items if i["entity_type"] == "simulation_input"}
    assert inputs["monthly_volume"]["mapped_value"]["unit"] == "cases/month" and inputs["monthly_volume"]["mapped_value"]["value_numeric"] == "2000"
    assert set(inputs) == {"monthly_volume", "minutes_per_case", "effort_minutes_per_case", "loaded_hourly_rate"}
    scen = [i for i in items if i["target_kind"] == "assumption"]
    assert [s["source_entity_id"] for s in scen] == ["conservative", "expected", "optimistic"] and all(s["is_ai_estimate"] for s in scen)
    expected = next(s for s in scen if s["source_entity_id"] == "expected")
    assert "35% reduction in process time" in expected["mapped_value"]["statement"] and "not a confirmed saving" in expected["mapped_value"]["statement"]
    ctx_only = [i for i in items if i["target_kind"] == "context_only"]
    assert len(ctx_only) == 3 and ctx_only[0]["source_path"].endswith("savings.monthly_cost_saved")


def test_out_of_range_percentage_becomes_an_item_error_not_a_failed_import():
    sim = FakePoc4().edit(f"/api/analyses/{AID}/stage4")
    sim["simulation"]["scenarios"][1]["time_reduction_pct"] = 150
    items, _ = items_of(FakePoc4().set(f"/api/analyses/{AID}/stage4", sim))
    bad = next(i for i in items if i["source_entity_id"] == "expected" and i["target_kind"] == "assumption")
    assert bad["validation_status"] == "error" and "between 0 and 100" in bad["validation_messages"][0]


def test_stale_and_no_volume_warnings():
    sim = FakePoc4().edit(f"/api/analyses/{AID}/stage4")
    sim["stale"] = True
    sim["simulation"]["inputs"]["monthly_volume"] = None
    _, warnings = items_of(FakePoc4().set(f"/api/analyses/{AID}/stage4", sim))
    assert {"stale", "no_volume_inputs"} <= {w["code"] for w in warnings}


def test_no_accepted_opportunities_warning():
    s3 = FakePoc4().edit(f"/api/analyses/{AID}/stage3")
    s3["opportunities"]["opportunities"][0]["status"] = "rejected"
    items, warnings = items_of(FakePoc4().set(f"/api/analyses/{AID}/stage3", s3))
    assert "no_accepted_opportunities" in {w["code"] for w in warnings} and not [i for i in items if i["entity_type"] == "opportunity"]


def test_include_limits_what_is_mapped():
    snap = FakePoc4().client().fetch(AID)
    items, _ = svc.build_items(snap, ("process",))
    assert {i["entity_type"] for i in items} == {"process_step"}


# ------------------------------------------------------------------ configuration
def test_poc4_url_comes_from_the_environment_and_is_validated(monkeypatch):
    from pydantic import ValidationError

    from app.config import Settings

    base = {"DATABASE_URL": "postgresql://u:p@h:5432/d", "API_KEY": "k" * 20, "DEFAULT_CURRENCY": "EUR"}
    for name in ("POC4_BASE_URL", "POC4_TIMEOUT_SECONDS", "POC4_MAX_RETRIES", "POC4_RETRY_BACKOFF_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    for k, v in base.items():
        monkeypatch.setenv(k, v)
    assert Settings(_env_file=None).poc4_base_url is None  # no built-in URL
    monkeypatch.setenv("POC4_BASE_URL", "https://poc4.example.internal/")
    monkeypatch.setenv("POC4_MAX_RETRIES", "4")
    s = Settings(_env_file=None)
    assert s.poc4_base_url == "https://poc4.example.internal" and s.poc4_max_retries == 4
    monkeypatch.setenv("POC4_BASE_URL", "poc4.example.internal")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
    monkeypatch.setenv("POC4_BASE_URL", "")
    assert Settings(_env_file=None).poc4_base_url is None


def test_ids_cannot_steer_requests_to_other_poc4_routes():
    fake = FakePoc4()
    for bad in ("../documents", "a/b", "a%2Fb", "x?y=1", "", "a b", "x" * 101):
        with pytest.raises(ApiError) as e:
            fake.client().fetch(bad)
        assert e.value.status == 422, bad
    assert fake.calls == []
    fake.set("/api/documents", [{"id": "../../etc", "filename": "x"}])
    with pytest.raises(ApiError) as e:
        fake.client().list_documents()
    assert e.value.code == "source_contract_mismatch" and fake.calls == [("GET", "/api/documents")]
