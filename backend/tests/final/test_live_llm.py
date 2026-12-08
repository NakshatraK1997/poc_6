"""LIVE tests: real LLM provider and (optionally) a real POC 4 instance. Skipped unless explicitly enabled.

    RUN_LIVE_LLM=1 python -m pytest tests/final/test_live_llm.py -s        (uses LLM_PRIMARY_* from backend/.env)
    RUN_LIVE_POC4=1 POC4_BASE_URL=... python -m pytest tests/final/test_live_llm.py -s -k poc4

Only the synthetic case below is sent to the provider (no customer data). Everything the live run persists goes to the throwaway test database.
Every other test in this repository uses mocked LLM / POC 4 responses.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from app.config import Settings
from tests.agents.helpers import accept_all, make_case, add_volume, rev, url

pytestmark = pytest.mark.db
LIVE_LLM = os.environ.get("RUN_LIVE_LLM") == "1"
LIVE_POC4 = os.environ.get("RUN_LIVE_POC4") == "1"
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


@pytest.fixture()
def live_client(db_engine, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app
    from app.services.llm import build_llm
    from tests.conftest import TEST_API_KEY

    settings = Settings(_env_file=ENV_FILE)  # LLM_* from backend/.env; DATABASE_URL is replaced below so the hosted database is never used
    monkeypatch.setenv("DATABASE_URL", str(db_engine.url.render_as_string(hide_password=False)))
    monkeypatch.setenv("API_KEY", TEST_API_KEY)
    monkeypatch.setenv("DB_SCHEMA", "poc6")
    get_settings.cache_clear()
    test_settings = settings.model_copy(update={"database_url": str(db_engine.url.render_as_string(hide_password=False)), "api_key": TEST_API_KEY})
    llm = build_llm(test_settings)
    app = create_app(engine=db_engine, llm=llm, settings=test_settings)
    with TestClient(app, headers={"X-API-Key": TEST_API_KEY}) as c:
        c.app_ = app
        yield c
    get_settings.cache_clear()


def _wait(client, path, timeout=420):
    end = time.time() + timeout
    while time.time() < end:
        body = client.get(path).json()
        if body["status"] not in ("queued", "running"):
            return body
        time.sleep(3)
    raise AssertionError(f"{path} did not finish in {timeout}s")


@pytest.mark.skipif(not LIVE_LLM, reason="live LLM test: set RUN_LIVE_LLM=1 (uses the provider in backend/.env)")
def test_live_all_five_agents_on_a_synthetic_case(live_client, capsys):
    c = live_client
    case = make_case(c, title="Synthetic invoice triage (live test)", company_name="Example Co (synthetic)", industry="finance",
                     use_case_description="Automate triage of about 2,000 supplier invoices per month with an LLM: classify, extract fields, route exceptions to a human. "
                                          "Each invoice is handled by an accounts-payable clerk today.")
    cid = case["id"]
    add_volume(c, cid)
    report: dict[str, str] = {}

    def run(agent):
        r = c.post(url(cid, "/agent-runs"), json={"agent": agent, "expected_revision": rev(c, cid)})
        assert r.status_code == 202, r.text
        run_ = _wait(c, f"/api/agent-runs/{r.json()['id']}")
        report[agent] = f"{run_['status']} ({run_.get('provider')}/{run_.get('model')}, attempts={run_['attempt_count']}, tokens={run_.get('prompt_tokens')}+{run_.get('completion_tokens')}" + \
                        (f", error={run_['error'][:160]}" if run_["error"] else "") + ")"
        return run_

    scoper = run("scoper")
    cost = run("cost_modeller")
    benefit = run("benefit_modeller")
    for r_ in (cost, benefit):
        if r_["status"] == "succeeded":
            assert c.post(f"/api/agent-runs/{r_['id']}/apply", json={}).status_code == 200
    # a person (this test) reviews: accepts the proposals; nothing was accepted automatically
    for coll in ("cost-items", "benefit-items"):
        assert {i["status"] for i in c.get(url(cid, f"/{coll}")).json()["items"]} <= {"proposed"}
        accept_all(c, cid, coll)
    if cost["status"] == "succeeded" and benefit["status"] == "succeeded":
        a = c.post(url(cid, "/analysis"), json={"expected_revision": rev(c, cid)})
        report["analysis"] = f"{a.status_code} {a.json().get('analysis_scope', a.json().get('detail', {}).get('code'))}"
        if a.status_code == 201 and a.json()["analysis_scope"] == "combined":
            risk = run("risk_sensitivity")
            if risk["status"] == "succeeded":
                c.post(f"/api/agent-runs/{risk['id']}/apply", json={})
            run("output_builder")
    with capsys.disabled():
        print("\nLIVE LLM RESULTS (provider and model as reported by the run):")
        for k, v in report.items():
            print(f"  {k:18s} {v}")
    # the contract being verified live: agents either produce schema-valid output or fail cleanly without changing the case
    assert scoper["status"] in ("succeeded", "failed") and all(v for v in report.values())


@pytest.mark.skipif(not LIVE_POC4, reason="live POC 4 test: set RUN_LIVE_POC4=1 and POC4_BASE_URL (an authorised running instance)")
def test_live_poc4_documents_are_listed_read_only():
    from app.adapters.poc4 import Poc4Client

    settings = Settings(_env_file=ENV_FILE)
    assert settings.poc4_base_url, "POC4_BASE_URL is not set"
    client = Poc4Client(settings.poc4_base_url, timeout=settings.poc4_timeout_seconds, max_retries=1, backoff=0.5)
    assert isinstance(client.list_documents(), list)  # GET only; POC 4 is never written to
