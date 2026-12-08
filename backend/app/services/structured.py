"""Structured agent calls: JSON object -> Pydantic model -> semantic validators, one retry with the problems fed back.

agent-design.md section 1 rule 1: an invalid answer is retried ONCE with the validation errors; a second failure is an
AgentOutputError (the run fails, HTTP 502 semantics, the case is unchanged). Provider failures never consume the retry.
"""
from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.services.llm import LLMClient, LLMUnavailableError

M = TypeVar("M", bound=BaseModel)
MAX_ISSUES_FED_BACK = 20
RAW_OUTPUT_LIMIT = 20000


class AgentError(Exception):
    """A failed agent run. `code` is stored in agent_runs.error as '<code>: <message>'."""
    code = "agent_error"
    http_status = 502

    def __init__(self, message: str) -> None:
        super().__init__(message)


class AgentOutputError(AgentError):
    code = "invalid_output"

    def __init__(self, issues: list[str], raw_output: str | None, attempts: int, usage: "Usage") -> None:
        self.issues, self.raw_output, self.attempts, self.usage = issues, raw_output, attempts, usage
        super().__init__(f"the model returned invalid output twice: {'; '.join(issues[:5])}")


class AgentProviderError(AgentError):
    code = "provider_unavailable"
    http_status = 503

    def __init__(self, kind: str, message: str) -> None:
        self.code = {"timeout": "provider_timeout", "rate_limit": "provider_rate_limited"}.get(kind, "provider_unavailable")
        super().__init__(message)


class AgentTimeoutError(AgentError):
    code = "agent_timeout"
    http_status = 504


class AgentInputError(AgentError):
    code = "input_too_large"
    http_status = 422


@dataclass
class Usage:
    provider: str | None = None
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None

    def add(self, response) -> None:
        self.provider, self.model = response.provider, response.model
        for field in ("prompt_tokens", "completion_tokens"):
            value = getattr(response, field)
            if value is not None:
                setattr(self, field, (getattr(self, field) or 0) + value)


@dataclass
class StructuredResult:
    output: Any
    attempts: int
    usage: Usage
    raw_output: str


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


def parse_json_object(text: str) -> dict:
    """Parse a model answer into a JSON object (numbers as Decimal, so no float ever enters the system)."""
    candidate = text.strip()
    fenced = _FENCE.match(candidate)
    if fenced:
        candidate = fenced.group(1)
    if not candidate.startswith("{") and "{" in candidate and "}" in candidate:
        candidate = candidate[candidate.index("{"): candidate.rindex("}") + 1]  # tolerate prose around the object
    try:
        value = json.loads(candidate, parse_float=Decimal)
    except ValueError as exc:
        raise ValueError(f"the answer is not valid JSON ({exc.__class__.__name__} at position {getattr(exc, 'pos', '?')})") from None
    if not isinstance(value, dict):
        raise ValueError("the answer must be one JSON object")
    return value


def _pydantic_issues(exc: ValidationError) -> list[str]:
    out = []
    for e in exc.errors(include_url=False, include_input=False, include_context=False):
        loc = ".".join(str(p) for p in e["loc"]) or "(root)"
        out.append(f"{loc}: {e['msg']}")
    return out


def run_structured(llm: LLMClient, system: str, user: str, output_model: type[M],
                   validate: Callable[[M], list[str]] | None = None, *, max_attempts: int = 2,
                   deadline: float | None = None, clock: Callable[[], float] = time.monotonic) -> StructuredResult:
    usage = Usage()
    issues: list[str] = []
    raw = ""
    for attempt in range(1, max_attempts + 1):
        if deadline is not None and clock() > deadline:
            raise AgentTimeoutError("the agent run exceeded its time limit")
        prompt = user if not issues else (
            user + "\n\nYour previous answer was rejected for these reasons:\n"
            + "\n".join(f"- {i[:300]}" for i in issues[:MAX_ISSUES_FED_BACK])
            + "\nReturn the complete corrected JSON object only.")
        try:
            response = llm.complete_json(system, prompt)
        except LLMUnavailableError as exc:
            raise AgentProviderError(exc.kind, str(exc)) from exc
        usage.add(response)
        raw = response.text
        try:
            output = output_model.model_validate(parse_json_object(raw))
            issues = validate(output) if validate else []
        except ValidationError as exc:
            issues = _pydantic_issues(exc)
        except ValueError as exc:
            issues = [str(exc)]
        else:
            if not issues:
                return StructuredResult(output, attempt, usage, raw)
    raise AgentOutputError(issues, raw[:RAW_OUTPUT_LIMIT], max_attempts, usage)
