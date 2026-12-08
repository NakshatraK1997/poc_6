"""Fixtures for the Stage 3 tests. No live LLM credentials are ever needed: the app gets a scripted FakeLLM."""
from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable

import pytest

from app.services.llm import LLMResponse
from tests.conftest import TEST_API_KEY, TEST_CURRENCY


class FakeLLM:
    """Dispatches on the 'AGENT: <name>' first line of the system prompt. Each agent has a queue of scripted replies:
    a dict (sent as JSON), a str (sent as is), an Exception (raised) or a callable(user_prompt) returning dict/str."""

    def __init__(self) -> None:
        self.queues: dict[str, list] = {}
        self.calls: list[tuple[str, str, str]] = []  # (agent, system, user)
        self._lock = threading.Lock()

    def script(self, agent: str, *replies) -> "FakeLLM":
        self.queues.setdefault(agent, []).extend(replies)
        return self

    def count(self, agent: str) -> int:
        return sum(1 for a, _, _ in self.calls if a == agent)

    def complete_json(self, system: str, user: str) -> LLMResponse:
        agent = re.match(r"AGENT: (\w+)", system).group(1)
        with self._lock:
            self.calls.append((agent, system, user))
            queue = self.queues.get(agent)
            assert queue, f"unexpected LLM call for agent {agent}"
            reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            reply = reply(user)
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return LLMResponse(text, "fake", "fake-model", 10, 20)


def snapshot_of(user_prompt: str) -> dict:
    return json.loads(user_prompt.split("<<<DATA\n", 1)[1].rsplit("\nDATA>>>", 1)[0])


@pytest.fixture()
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture()
def client(db_engine, fake_llm, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("DATABASE_URL", str(db_engine.url.render_as_string(hide_password=False)))
    monkeypatch.setenv("API_KEY", TEST_API_KEY)
    monkeypatch.setenv("DEFAULT_CURRENCY", TEST_CURRENCY)
    monkeypatch.setenv("DB_SCHEMA", "poc6")
    for name in [n for n in __import__("os").environ if n.startswith(("LLM_", "AGENT_", "BENEFIT_"))]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("ALLOW_DEMO_AUTO_ACCEPT", "true")  # Stage 3 tests exercise the demo auto_accept option; the final-stage tests prove it is off by default
    get_settings.cache_clear()
    app = create_app(engine=db_engine, llm=fake_llm)
    with TestClient(app, headers={"X-API-Key": TEST_API_KEY}) as c:
        c.app_ = app
        yield c
    get_settings.cache_clear()


@pytest.fixture()
def unconfigured_client(db_engine, monkeypatch):
    """App without an injected LLM and without LLM_* settings: agent endpoints must answer 503 llm_not_configured."""
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("DATABASE_URL", str(db_engine.url.render_as_string(hide_password=False)))
    monkeypatch.setenv("API_KEY", TEST_API_KEY)
    monkeypatch.setenv("DEFAULT_CURRENCY", TEST_CURRENCY)
    for name in [n for n in __import__("os").environ if n.startswith("LLM_")]:
        monkeypatch.delenv(name)
    from app.config import Settings

    get_settings.cache_clear()
    app = create_app(engine=db_engine, settings=Settings(_env_file=None))
    with TestClient(app, headers={"X-API-Key": TEST_API_KEY}) as c:
        yield c
    get_settings.cache_clear()
