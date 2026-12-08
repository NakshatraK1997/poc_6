"""Stage 4 fixtures: the app gets a scripted FakeLLM (Stage 3 pattern) and a FakePoc4 served through httpx.MockTransport."""
from __future__ import annotations

import pytest

from tests.agents.conftest import FakeLLM
from tests.conftest import TEST_API_KEY, TEST_CURRENCY
from tests.stage4.poc4_fixtures import FakePoc4


@pytest.fixture()
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture()
def poc4() -> FakePoc4:
    return FakePoc4()


@pytest.fixture()
def client(db_engine, fake_llm, poc4, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("DATABASE_URL", str(db_engine.url.render_as_string(hide_password=False)))
    monkeypatch.setenv("API_KEY", TEST_API_KEY)
    monkeypatch.setenv("DEFAULT_CURRENCY", TEST_CURRENCY)
    monkeypatch.setenv("DB_SCHEMA", "poc6")
    for name in [n for n in __import__("os").environ if n.startswith(("LLM_", "AGENT_", "BENEFIT_", "POC4_"))]:
        monkeypatch.delenv(name)
    get_settings.cache_clear()
    app = create_app(engine=db_engine, llm=fake_llm, poc4=poc4.client())
    with TestClient(app, headers={"X-API-Key": TEST_API_KEY}) as c:
        c.app_ = app
        yield c
    get_settings.cache_clear()


@pytest.fixture()
def bare_client(db_engine, monkeypatch):
    """App with neither an LLM nor a POC 4 URL configured: both integrations must fail gracefully."""
    from fastapi.testclient import TestClient

    from app.config import Settings, get_settings
    from app.main import create_app

    monkeypatch.setenv("DATABASE_URL", str(db_engine.url.render_as_string(hide_password=False)))
    monkeypatch.setenv("API_KEY", TEST_API_KEY)
    monkeypatch.setenv("DEFAULT_CURRENCY", TEST_CURRENCY)
    for name in [n for n in __import__("os").environ if n.startswith(("LLM_", "POC4_"))]:
        monkeypatch.delenv(name)
    get_settings.cache_clear()
    app = create_app(engine=db_engine, settings=Settings(_env_file=None))
    with TestClient(app, headers={"X-API-Key": TEST_API_KEY}) as c:
        yield c
    get_settings.cache_clear()
