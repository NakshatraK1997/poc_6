"""Structured calls: parsing, schema validation, the single retry, failure kinds."""
from __future__ import annotations

import json
from decimal import Decimal

import pytest

from app.models.agent_io import CostModellerOutput, ScoperOutput
from app.services.llm import LLMResponse, LLMUnavailableError, ProviderError
from app.services.structured import AgentOutputError, AgentProviderError, AgentTimeoutError, parse_json_object, run_structured
from tests.agents.conftest import FakeLLM
from tests.agents.helpers import cost_out, scoper_out


def call(llm, validate=None, model=ScoperOutput, **kw):
    return run_structured(llm, "AGENT: scoper (prompt x)\nrules", "user", model, validate, **kw)


def test_valid_first_time():
    r = call(FakeLLM().script("scoper", scoper_out()))
    assert r.attempts == 1 and r.output.scope_summary and r.usage.prompt_tokens == 10


def test_fenced_json_and_prose_are_tolerated_and_numbers_are_decimal():
    assert parse_json_object('```json\n{"a": 1.5}\n```') == {"a": Decimal("1.5")}
    assert parse_json_object('Here you go: {"a": 1} thanks') == {"a": 1}
    assert isinstance(parse_json_object('{"x": 0.1}')["x"], Decimal)


@pytest.mark.parametrize("text", ["", "no json at all", "[1,2]", '{"a": '])
def test_unparseable_answers_rejected(text):
    with pytest.raises(ValueError):
        parse_json_object(text)


def test_invalid_then_valid_uses_the_retry_and_feeds_back_the_problem():
    llm = FakeLLM().script("scoper", {"scope_summary": "only this"}, scoper_out())
    r = call(llm)
    assert r.attempts == 2 and llm.count("scoper") == 2
    assert "rejected" in llm.calls[1][2] and "use_case_statement" in llm.calls[1][2]  # error fed back, with the field name
    assert r.usage.prompt_tokens == 20  # tokens of both attempts


def test_invalid_twice_fails_without_a_third_call():
    llm = FakeLLM().script("scoper", "garbage", "still garbage")
    with pytest.raises(AgentOutputError) as e:
        call(llm)
    assert llm.count("scoper") == 2 and e.value.attempts == 2 and e.value.raw_output == "still garbage" and e.value.code == "invalid_output"


def test_semantic_validator_problems_trigger_the_retry():
    llm = FakeLLM().script("scoper", scoper_out(), scoper_out(scope_summary="fixed"))
    r = call(llm, lambda out: ["scope_summary: must say fixed"] if out.scope_summary != "fixed" else [])
    assert r.output.scope_summary == "fixed" and r.attempts == 2


def test_unknown_fields_such_as_totals_are_rejected():
    bad = cost_out()
    bad["total_cost"] = "264000"  # agents must never output totals
    llm = FakeLLM().script("scoper", bad, bad)
    with pytest.raises(AgentOutputError) as e:
        call(llm, model=CostModellerOutput)
    assert any("total_cost" in i for i in e.value.issues)


def test_out_of_range_value_rejected_by_schema():
    bad = cost_out()
    bad["cost_items"][0]["amount"] = "-5"
    with pytest.raises(AgentOutputError):
        call(FakeLLM().script("scoper", bad, bad), model=CostModellerOutput)


def test_provider_failure_is_not_retried_and_maps_the_kind():
    llm = FakeLLM().script("scoper", LLMUnavailableError([ProviderError("p", "timeout", "t")]))
    with pytest.raises(AgentProviderError) as e:
        call(llm)
    assert e.value.code == "provider_timeout" and llm.count("scoper") == 1


def test_deadline_between_attempts_raises_timeout():
    now = iter([0, 100, 200])
    llm = FakeLLM().script("scoper", "bad", scoper_out())
    with pytest.raises(AgentTimeoutError):
        call(llm, deadline=50, clock=lambda: next(now))


def test_json_roundtrip_of_output_is_serialisable():
    r = call(FakeLLM().script("scoper", scoper_out()))
    json.dumps(r.output.model_dump(mode="json"))
