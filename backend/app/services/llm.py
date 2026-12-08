"""Provider-agnostic LLM client with a primary and an optional fallback provider.

Two wire formats are supported, both over httpx (no provider SDK is imported):
  openai_compatible  POST <base_url>/chat/completions   (OpenAI, OpenRouter, Ollama, vLLM, ...)
  anthropic          POST <base_url>/v1/messages

Provider, model, base URL and key come only from settings (LLM_PRIMARY_* / LLM_FALLBACK_*). Failures are mapped to
ProviderError(kind): not_configured | rate_limit | timeout | unavailable | error. Error messages never contain keys,
prompts or response bodies, so they are safe to store in agent_runs.error.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.config import Settings

log = logging.getLogger("poc6.llm")

ANTHROPIC_API_VERSION = "2023-06-01"  # protocol constant of the Anthropic Messages API, not a model or URL
TYPES = ("openai_compatible", "anthropic")


class LLMNotConfiguredError(Exception):
    """No usable provider is configured (HTTP 503 llm_not_configured)."""


class ProviderError(Exception):
    def __init__(self, provider: str, kind: str, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.provider, self.kind, self.retry_after = provider, kind, retry_after


class LLMUnavailableError(Exception):
    """Every configured provider failed. `kind` is the kind of the last failure (timeout, unavailable, rate_limit, error)."""

    def __init__(self, errors: list[ProviderError]) -> None:
        self.errors = errors
        self.kind = errors[-1].kind if errors else "unavailable"
        super().__init__("AI providers unavailable - " + "; ".join(f"{e.provider} ({e.kind}: {e})" for e in errors))


@dataclass(frozen=True)
class LLMResponse:
    text: str
    provider: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLMClient(Protocol):
    """What the agent layer needs. Tests provide a fake implementing this protocol."""

    def complete_json(self, system: str, user: str) -> LLMResponse: ...


class Provider(Protocol):
    name: str
    model: str

    def complete(self, system: str, user: str) -> LLMResponse: ...


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _reason(res: httpx.Response) -> str:
    """The provider's own explanation of a 4xx (for example 'model not found'), shortened. Error bodies never echo the request's API key."""
    try:
        err = res.json().get("error")
        msg = err.get("message") if isinstance(err, dict) else err
    except (ValueError, AttributeError):
        return ""
    return f": {str(msg)[:200]}" if msg else ""


def _post(name: str, client: httpx.Client, url: str, headers: dict, payload: dict) -> dict:
    try:
        res = client.post(url, headers=headers, json=payload)
    except httpx.TimeoutException as exc:
        raise ProviderError(name, "timeout", "request timed out") from exc
    except httpx.TransportError as exc:
        raise ProviderError(name, "unavailable", "could not connect") from exc
    if res.status_code == 429:
        try:
            wait: float | None = float(res.headers.get("retry-after", ""))
        except ValueError:
            wait = None
        raise ProviderError(name, "rate_limit", f"rate limit reached{_reason(res)}", wait)
    if res.status_code in (500, 502, 503, 504, 529):
        raise ProviderError(name, "unavailable", f"HTTP {res.status_code}")
    if res.status_code >= 400:
        raise ProviderError(name, "error", f"HTTP {res.status_code}{_reason(res)}")
    try:
        body = res.json()
    except ValueError as exc:
        raise ProviderError(name, "error", "response was not JSON") from exc
    if not isinstance(body, dict):
        raise ProviderError(name, "error", "unexpected response shape")
    return body


class OpenAICompatibleProvider:
    def __init__(self, name: str, base_url: str, api_key: str, model: str, *, timeout: float, max_tokens: int,
                 temperature: float, json_mode: bool, reasoning_effort: str | None = None, client: httpx.Client | None = None) -> None:
        self.name, self.model = name, model
        self._reasoning_effort = reasoning_effort
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._key, self._max_tokens, self._temperature, self._json_mode = api_key, max_tokens, temperature, json_mode
        self._client = client or httpx.Client(timeout=timeout)

    def complete(self, system: str, user: str) -> LLMResponse:
        payload: dict[str, Any] = {"model": self.model, "temperature": self._temperature, "max_tokens": self._max_tokens,
                                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if self._json_mode:
            payload["response_format"] = {"type": "json_object"}
        if self._reasoning_effort:
            payload["reasoning_effort"] = self._reasoning_effort
        body = _post(self.name, self._client, self._url, {"Authorization": f"Bearer {self._key}"}, payload)
        try:
            text = body["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(self.name, "error", "response had no message content") from exc
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        return LLMResponse(str(text), self.name, str(body.get("model") or self.model),
                           _int_or_none(usage.get("prompt_tokens")), _int_or_none(usage.get("completion_tokens")))


class AnthropicProvider:
    def __init__(self, name: str, base_url: str, api_key: str, model: str, *, timeout: float, max_tokens: int,
                 temperature: float, workspace_id: str | None = None, client: httpx.Client | None = None) -> None:
        self.name, self.model = name, model
        self._workspace_id = workspace_id
        self._url = base_url.rstrip("/") + "/v1/messages"
        self._key, self._max_tokens, self._temperature = api_key, max_tokens, temperature
        self._client = client or httpx.Client(timeout=timeout)

    def complete(self, system: str, user: str) -> LLMResponse:
        payload: dict[str, Any] = {"model": self.model, "max_tokens": self._max_tokens, "system": system, "messages": [{"role": "user", "content": user}]}
        if self._temperature:  # newer Claude models reject `temperature` (HTTP 400 "deprecated"), so the default 0 is simply not sent
            payload["temperature"] = self._temperature
        headers = {"x-api-key": self._key, "anthropic-version": ANTHROPIC_API_VERSION}
        if self._workspace_id:
            headers["anthropic-workspace-id"] = self._workspace_id
        body = _post(self.name, self._client, self._url, headers, payload)
        try:
            text = "".join(part.get("text", "") for part in body["content"] if isinstance(part, dict) and part.get("type") == "text")
        except (KeyError, TypeError) as exc:
            raise ProviderError(self.name, "error", "response had no text content") from exc
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        return LLMResponse(text, self.name, str(body.get("model") or self.model),
                           _int_or_none(usage.get("input_tokens")), _int_or_none(usage.get("output_tokens")))


class FallbackLLM:
    """Tries the providers in order. A rate limit is waited out (at most twice, at most `max_wait` seconds each) before the
    next provider is used; timeouts, outages and other errors go straight to the next provider."""

    def __init__(self, providers: list[Provider], *, max_wait: float = 30.0, sleep: Callable[[float], None] = time.sleep) -> None:
        if not providers:
            raise LLMNotConfiguredError("no LLM provider configured")
        self._providers, self._max_wait, self._sleep = providers, max_wait, sleep

    def complete_json(self, system: str, user: str) -> LLMResponse:
        errors: list[ProviderError] = []
        for provider in self._providers:
            for attempt in (1, 2, 3):
                try:
                    return provider.complete(system, user)
                except ProviderError as exc:
                    errors.append(exc)
                    log.warning("llm provider %s failed: %s", exc.provider, exc.kind)
                    if exc.kind == "rate_limit" and attempt < 3 and exc.retry_after is not None and exc.retry_after <= self._max_wait:
                        self._sleep(exc.retry_after)
                        continue
                    break
        raise LLMUnavailableError(errors)


def _slot(settings: Settings, slot: str) -> dict[str, Any] | None:
    get = lambda f: getattr(settings, f"llm_{slot}_{f}")  # noqa: E731
    values = {f: get(f) for f in ("type", "base_url", "api_key", "model")}
    if not any(values.values()):
        return None
    missing = [f"LLM_{slot.upper()}_{f.upper()}" for f, v in values.items() if not v]
    if missing:
        raise LLMNotConfiguredError(f"LLM_{slot.upper()} is partly configured; missing {', '.join(missing)}")
    if values["type"] not in TYPES:
        raise LLMNotConfiguredError(f"LLM_{slot.upper()}_TYPE must be one of {', '.join(TYPES)}")
    return values | {"json_mode": get("json_mode"), "workspace_id": get("workspace_id"), "reasoning_effort": get("reasoning_effort")}


def build_llm(settings: Settings, *, client: httpx.Client | None = None, sleep: Callable[[float], None] = time.sleep) -> FallbackLLM:
    """Build the client from settings. Raises LLMNotConfiguredError when no primary provider is configured or a slot is incomplete."""
    primary, fallback = _slot(settings, "primary"), _slot(settings, "fallback")
    if primary is None:
        raise LLMNotConfiguredError("No LLM provider is configured: set LLM_PRIMARY_TYPE, LLM_PRIMARY_BASE_URL, LLM_PRIMARY_API_KEY and LLM_PRIMARY_MODEL")
    providers: list[Provider] = []
    for name, slot in (("primary", primary), ("fallback", fallback)):
        if slot is None:
            continue
        common = dict(timeout=settings.llm_timeout_seconds, max_tokens=settings.llm_max_output_tokens, temperature=settings.llm_temperature, client=client)
        key = slot["api_key"].get_secret_value()
        if slot["type"] == "anthropic":
            providers.append(AnthropicProvider(name, slot["base_url"], key, slot["model"], workspace_id=slot["workspace_id"] or None, **common))
        else:
            providers.append(OpenAICompatibleProvider(name, slot["base_url"], key, slot["model"], json_mode=slot["json_mode"], reasoning_effort=slot["reasoning_effort"] or None, **common))
    return FallbackLLM(providers, max_wait=settings.llm_rate_limit_max_wait_seconds, sleep=sleep)
