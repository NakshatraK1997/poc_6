"""One agent run: snapshot -> LLM (structured, one retry) -> persisted in agent_runs.

Three steps so the orchestrator can run the two modellers in parallel without sharing a database session:
  prepare()   builds and stores the input snapshot, marks the run running      (database)
  call_llm()  prompt, model call, validation, retry                             (no database, thread safe)
  finish()    stores output or error                                            (database)
No step writes to the case model. Proposals reach rows only through proposal_service.apply_runs.
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agents import REGISTRY
from app.config import Settings
from app.errors import ApiError, not_found
from app.models.orm import AgentRun, BusinessCase
from app.services import agent_context as ctx
from app.services.common import record_event
from app.services.llm import LLMClient
from app.services.structured import AgentError, AgentOutputError, StructuredResult, run_structured

log = logging.getLogger("poc6.agents")
MAX_ERROR = 2000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_run(session: Session, case_id: uuid.UUID, agent: str, pipeline_run_id: uuid.UUID | None = None) -> AgentRun:
    run = AgentRun(case_id=case_id, agent=agent, status="queued", pipeline_run_id=pipeline_run_id, attempt_count=1,
                   prompt_version=REGISTRY[agent].prompt_version, proposals_applied=False)
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def get_run(session: Session, run_id: uuid.UUID) -> AgentRun:
    run = session.get(AgentRun, run_id)
    if run is None:
        raise not_found("Agent run")
    return run


def _error_text(code: str, message: str) -> str:
    return f"{code}: {message}"[:MAX_ERROR]


def _fail(session_factory: sessionmaker, run_id: uuid.UUID, code: str, message: str, *, raw: str | None = None, usage=None, attempts: int | None = None) -> None:
    with session_factory() as s:
        run = s.get(AgentRun, run_id)
        if run is None or run.status in ("succeeded", "cancelled"):
            return
        run.status, run.error, run.finished_at = "failed", _error_text(code, message), _now()
        if raw is not None:
            run.raw_output = raw
        if usage is not None:
            run.provider, run.model, run.prompt_tokens, run.completion_tokens = usage.provider, usage.model, usage.prompt_tokens, usage.completion_tokens
        if attempts is not None:
            run.attempt_count = attempts
        case = s.get(BusinessCase, run.case_id)
        if case is not None:
            record_event(s, case, "agent.run_failed", None, "agent_run", run.id, after={"agent": run.agent, "error_code": code})
        s.commit()


def prepare(session_factory: sessionmaker, settings: Settings, run_id: uuid.UUID) -> dict[str, Any] | None:
    """Build the snapshot. Returns it, or None after marking the run failed (prerequisite missing, input too large, ...)."""
    with session_factory() as s0:
        run0 = get_run(s0, run_id)
        case_id, agent = run0.case_id, run0.agent
    with session_factory() as s:  # fresh session: build_snapshot must issue the first statement (REPEATABLE READ)
        try:
            snapshot, revision = ctx.build_snapshot(s, case_id, agent, settings)
        except ApiError as exc:
            s.rollback()
            code, msg = exc.code, exc.message
        except AgentError as exc:
            s.rollback()
            code, msg = exc.code, str(exc)
        else:
            run = get_run(s, run_id)
            run.input_snapshot, run.input_hash, run.case_revision = snapshot, ctx.snapshot_hash(snapshot), revision
            run.status, run.started_at, run.prompt_version = "running", _now(), REGISTRY[run.agent].prompt_version
            s.commit()
            return snapshot
    _fail(session_factory, run_id, code, msg)
    return None


def call_llm(llm: LLMClient, agent_name: str, snapshot: dict[str, Any], settings: Settings, *, clock=time.monotonic) -> StructuredResult:
    agent = REGISTRY[agent_name]
    return run_structured(llm, agent.system_prompt(), agent.user_prompt(snapshot), agent.output_model,
                          lambda out: agent.validate(out, snapshot), deadline=clock() + settings.agent_run_timeout_seconds, clock=clock)


def _stored_output(s: Session, run: AgentRun, result: StructuredResult) -> dict[str, Any]:
    out = result.output.model_dump(mode="json")
    if run.agent != "output_builder":
        return out
    # Output Builder: keep the validated narrative (with placeholders) and a resolved draft filled from the stored analysis.
    case = s.get(BusinessCase, run.case_id)
    from app.services import analysis_service as an

    analysis = an.get_analysis(s, uuid.UUID(run.input_snapshot["analysis_run_id"]), run.case_id)
    values = ctx.placeholder_values(s, case, analysis)
    r = lambda t: ctx.resolve(t, values)  # noqa: E731
    resolved = {
        "sections": [{"key": x["key"], "title": x["title"], "paragraphs": [r(p) for p in x["paragraphs"]], "bullets": [r(b) for b in x["bullets"]]}
                     for x in out["sections"]],
        "recommendation": {"verdict": out["recommendation"]["verdict"], "conditions": [r(c) for c in out["recommendation"]["conditions"]],
                           "rationale": r(out["recommendation"]["rationale"])},
        "limitations": [r(x) for x in out["limitations"]]}
    return {"narrative": out, "resolved": resolved, "placeholder_values": {k: values[k] for k in out["placeholders_used"]},
            "analysis_id": str(analysis.id), "case_revision": run.case_revision, "status": "draft"}


def finish(session_factory: sessionmaker, run_id: uuid.UUID, result: StructuredResult | None, error: Exception | None) -> None:
    if error is not None:
        if isinstance(error, AgentOutputError):
            _fail(session_factory, run_id, error.code, str(error), raw=error.raw_output, usage=error.usage, attempts=error.attempts)
        elif isinstance(error, AgentError):
            _fail(session_factory, run_id, error.code, str(error))
        else:
            log.error("agent run %s crashed: %s", run_id, type(error).__name__)
            _fail(session_factory, run_id, "internal_error", f"unexpected {type(error).__name__}")
        return
    assert result is not None
    with session_factory() as s:
        run = get_run(s, run_id)
        if run.status != "running":
            return  # swept as interrupted or cancelled while the model was answering: do not resurrect it
        try:
            run.output = _stored_output(s, run, result)
        except Exception as exc:  # noqa: BLE001 - never leave a run 'running'
            s.rollback()
            log.error("agent run %s post-processing failed: %s", run_id, type(exc).__name__)
            _fail(session_factory, run_id, "internal_error", f"could not store the output ({type(exc).__name__})")
            return
        u = result.usage
        run.status, run.finished_at, run.error, run.raw_output = "succeeded", _now(), None, None
        run.attempt_count, run.provider, run.model, run.prompt_tokens, run.completion_tokens = result.attempts, u.provider, u.model, u.prompt_tokens, u.completion_tokens
        case = s.get(BusinessCase, run.case_id)
        record_event(s, case, "agent.run_succeeded", None, "agent_run", run.id, after={"agent": run.agent, "attempts": result.attempts})
        s.commit()


def execute_run(session_factory: sessionmaker, llm: LLMClient, settings: Settings, run_id: uuid.UUID) -> AgentRun:
    snapshot = prepare(session_factory, settings, run_id)
    if snapshot is not None:
        with session_factory() as s:
            agent = get_run(s, run_id).agent
        try:
            finish(session_factory, run_id, call_llm(llm, agent, snapshot, settings), None)
        except Exception as exc:  # noqa: BLE001 - recorded on the run
            finish(session_factory, run_id, None, exc)
    with session_factory() as s:
        return get_run(s, run_id)


def sweep_interrupted(session_factory: sessionmaker) -> int:
    """Startup safety (agent-design.md section 8): runs left running/queued by a previous process are marked failed."""
    from app.models.orm import PipelineRun

    n = 0
    with session_factory() as s:
        for run in s.execute(select(AgentRun).where(AgentRun.status.in_(("queued", "running")))).scalars():
            run.status, run.error, run.finished_at = "failed", "interrupted: the server restarted while the run was active", _now()
            n += 1
        for p in s.execute(select(PipelineRun).where(PipelineRun.status.in_(("queued", "running")))).scalars():
            p.status, p.error, p.finished_at = "failed", "interrupted: the server restarted while the pipeline was running", _now()
            n += 1
        s.commit()
    return n
