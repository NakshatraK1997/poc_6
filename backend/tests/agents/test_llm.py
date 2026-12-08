"""LLM provider layer: configuration, wire formats, timeouts, rate limits, fallback. httpx.MockTransport only - no network."""
from __future__ import annotations

import httpx
import pytest

from app.config import Settings
from app.services.llm import (
    AnthropicProvider, FallbackLLM, LLMNotConfiguredError, LLMResponse, LLMUnavailableError, OpenAICompatibleProvider, ProviderError, build_llm,
)

SECRET = "sk-test-secret-value"


def settings(**env) -> Settings:
    base = {"database_url": "postgresql://u:p@localhost/db", "api_key": "k" * 20, "default_currency": "EUR"}
    return Settings(_env_file=None, **(base | env))


def client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def openai(handler, **kw):
    return OpenAICompatibleProvider("primary", "https://llm.example/v1", SECRET, "model-x", timeout=5, max_tokens=100, temperature=0, json_mode=True,
                                    client=client(handler), **kw)


def test_not_configured_is_a_clear_error():
    with pytest.raises(LLMNotConfiguredError, match="LLM_PRIMARY_TYPE"):
        build_llm(settings())


def test_partly_configured_slot_names_the_missing_variables():
    with pytest.raises(LLMNotConfiguredError, match="LLM_PRIMARY_MODEL"):
        build_llm(settings(llm_primary_type="anthropic", llm_primary_base_url="https://x", llm_primary_api_key="k"))


def test_unknown_type_rejected():
    with pytest.raises(LLMNotConfiguredError, match="TYPE"):
        build_llm(settings(llm_primary_type="mystery", llm_primary_base_url="https://x", llm_primary_api_key="k", llm_primary_model="m"))


def test_nothing_is_hardcoded_defaults_are_empty():
    s = settings()
    assert s.llm_primary_model is None and s.llm_primary_base_url is None and s.llm_primary_api_key is None


def test_secret_is_not_in_settings_repr():
    s = settings(llm_primary_api_key=SECRET)
    assert SECRET not in repr(s) and SECRET not in str(s.model_dump())


def test_openai_compatible_request_and_response():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"], seen["auth"], seen["json"] = str(request.url), request.headers["authorization"], __import__("json").loads(request.content)
        return httpx.Response(200, json={"model": "model-x", "choices": [{"message": {"content": '{"a":1}'}}], "usage": {"prompt_tokens": 5, "completion_tokens": 7}})

    r = openai(handler).complete("sys", "usr")
    assert r == LLMResponse('{"a":1}', "primary", "model-x", 5, 7)
    assert seen["url"] == "https://llm.example/v1/chat/completions" and seen["auth"] == f"Bearer {SECRET}"
    assert seen["json"]["response_format"] == {"type": "json_object"} and seen["json"]["messages"][0] == {"role": "system", "content": "sys"}


def test_anthropic_request_and_response():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"], seen["key"], seen["json"] = str(request.url), request.headers["x-api-key"], __import__("json").loads(request.content)
        return httpx.Response(200, json={"model": "m", "content": [{"type": "text", "text": '{"b":2}'}], "usage": {"input_tokens": 3, "output_tokens": 4}})

    p = AnthropicProvider("primary", "https://anthropic.example", SECRET, "m", timeout=5, max_tokens=100, temperature=0, client=client(handler))
    r = p.complete("sys", "usr")
    assert (r.text, r.prompt_tokens, r.completion_tokens) == ('{"b":2}', 3, 4)
    assert seen["url"] == "https://anthropic.example/v1/messages" and seen["key"] == SECRET and seen["json"]["system"] == "sys"


@pytest.mark.parametrize("status,kind", [(503, "unavailable"), (500, "unavailable"), (400, "error"), (401, "error"), (429, "rate_limit")])
def test_http_failures_map_to_kinds_without_leaking_secrets(status, kind):
    with pytest.raises(ProviderError) as e:
        openai(lambda r: httpx.Response(status, text=f"boom {SECRET}")).complete("s", "u")
    assert e.value.kind == kind and SECRET not in str(e.value)


def test_timeout_and_connection_errors():
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    def refused(request):
        raise httpx.ConnectError("no route", request=request)

    with pytest.raises(ProviderError) as e:
        openai(timeout).complete("s", "u")
    assert e.value.kind == "timeout"
    with pytest.raises(ProviderError) as e:
        openai(refused).complete("s", "u")
    assert e.value.kind == "unavailable"


@pytest.mark.parametrize("body", ["not json", "[1]", '{"choices": []}', '{"choices":[{"message":{}}]}'])
def test_malformed_provider_bodies(body):
    # {"message": {}} has no content key -> error; "choices": [] -> error
    with pytest.raises(ProviderError) as e:
        openai(lambda r: httpx.Response(200, text=body)).complete("s", "u")
    assert e.value.kind == "error"


class Scripted:
    def __init__(self, name, *results):
        self.name, self.model, self.results, self.calls = name, "m", list(results), 0

    def complete(self, system, user):
        self.calls += 1
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return LLMResponse(r, self.name, "m")


def test_fallback_used_when_primary_unavailable():
    primary = Scripted("primary", ProviderError("primary", "unavailable", "down"))
    fallback = Scripted("fallback", "ok")
    assert FallbackLLM([primary, fallback]).complete_json("s", "u").provider == "fallback"


def test_rate_limit_waits_retry_after_then_succeeds():
    sleeps = []
    primary = Scripted("primary", ProviderError("primary", "rate_limit", "slow down", 2.0), "ok")
    r = FallbackLLM([primary], max_wait=30, sleep=sleeps.append).complete_json("s", "u")
    assert r.text == "ok" and sleeps == [2.0] and primary.calls == 2


def test_rate_limit_longer_than_cap_goes_to_fallback_without_waiting():
    sleeps = []
    primary = Scripted("primary", ProviderError("primary", "rate_limit", "slow", 120.0))
    r = FallbackLLM([primary, Scripted("fallback", "ok")], max_wait=30, sleep=sleeps.append).complete_json("s", "u")
    assert r.provider == "fallback" and sleeps == []


def test_all_providers_failing_raises_with_last_kind():
    p = Scripted("primary", ProviderError("primary", "timeout", "t"))
    f = Scripted("fallback", ProviderError("fallback", "unavailable", "u"))
    with pytest.raises(LLMUnavailableError) as e:
        FallbackLLM([p, f]).complete_json("s", "u")
    assert e.value.kind == "unavailable" and len(e.value.errors) == 2


def test_build_llm_from_settings_uses_fallback_slot():
    s = settings(llm_primary_type="openai_compatible", llm_primary_base_url="https://p.example/v1", llm_primary_api_key="a", llm_primary_model="m1",
                 llm_fallback_type="anthropic", llm_fallback_base_url="https://f.example", llm_fallback_api_key="b", llm_fallback_model="m2")
    llm = build_llm(s)
    assert [p.name for p in llm._providers] == ["primary", "fallback"] and [p.model for p in llm._providers] == ["m1", "m2"]


def test_anthropic_workspace_header_is_sent_only_when_configured():
    seen = []

    def handler(request):
        seen.append(request.headers.get("anthropic-workspace-id"))
        return httpx.Response(200, json={"content": [{"type": "text", "text": "{}"}], "usage": {}})

    for ws in (None, "wrkspc_fictional"):
        AnthropicProvider("primary", "https://a.example", SECRET, "m", timeout=5, max_tokens=100, temperature=0, workspace_id=ws, client=client(handler)).complete("s", "u")
    assert seen == [None, "wrkspc_fictional"]


def test_reasoning_effort_is_sent_only_when_configured():
    seen = []

    def handler(request):
        import json as _j
        seen.append(_j.loads(request.content).get("reasoning_effort"))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}], "usage": {}})

    for eff in (None, "low"):
        OpenAICompatibleProvider("primary", "https://o.example/v1", SECRET, "m", timeout=5, max_tokens=100, temperature=0, json_mode=True, reasoning_effort=eff, client=client(handler)).complete("s", "u")
    assert seen == [None, "low"]
