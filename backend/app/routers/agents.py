"""Agent execution endpoints (api-design.md section 6). Runs are asynchronous: 202 + polling."""
# NOTE: no `from __future__ import annotations`: FastAPI resolves the request models at import time.
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select

from app.errors import ApiError, conflict, not_found
from app.models import enums as E
from app.models.orm import AgentRun, PipelineRun
from app.models.schemas import LongText, Revision
from app.routers.deps import Actor, DbSession, IfMatch, Llm, optional_revision, set_revision_header
from app.services import agent_service, analysis_service as an, pipeline_service as pipes, proposal_service as proposals
from app.services.common import decode_cursor, get_case, jsonable, lock_case, page, require_editable, require_revision, resolve_revision

router = APIRouter(tags=["agents"])
AgentName = Literal[E.AGENTS]  # type: ignore[valid-type]
IdemKey = Annotated[str | None, Header(alias="Idempotency-Key", max_length=200)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PipelineOptions(_Strict):
    auto_accept: bool = False  # demo only: proposals are accepted without human review
    pause_after_scoper: bool = True


class PipelineStart(_Strict):
    agents: Annotated[list[AgentName], Field(min_length=1, max_length=5)] | None = None
    from_agent: AgentName | None = None
    options: PipelineOptions = Field(default_factory=PipelineOptions)
    expected_revision: Revision | None = None


class AgentRunStart(_Strict):
    agent: AgentName
    expected_revision: Revision | None = None


class ApplyBody(_Strict):
    auto_accept: bool = False
    force: bool = False
    expected_revision: Revision | None = None
    confirm_scope: bool = False  # Scoper runs only: write scope_summary / out_of_scope to the case
    overwrite_scope: bool = False
    scope_summary: Annotated[str, StringConstraints(max_length=4000)] | None = None
    out_of_scope: Annotated[str, StringConstraints(max_length=4000)] | None = None


class ResumeBody(_Strict):
    expected_revision: Revision | None = None
    overwrite_scope: bool = False
    scope_summary: Annotated[str, StringConstraints(max_length=4000)] | None = None
    out_of_scope: Annotated[str, StringConstraints(max_length=4000)] | None = None


def _refuse_auto_accept(request: Request, wanted: bool) -> None:
    """AI proposals need a human decision. auto_accept works only when the operator enabled ALLOW_DEMO_AUTO_ACCEPT (demos and tests)."""
    if wanted and not request.app.state.settings.allow_demo_auto_accept:
        raise ApiError(403, "auto_accept_disabled", "AI proposals are never accepted automatically; review and accept them individually")


def _accepted(kind: str, rid, status: str) -> JSONResponse:
    url = f"/api/{kind}/{rid}"
    return JSONResponse({"id": str(rid), "status": status, "status_url": url}, status_code=202, headers={"Location": url, "Retry-After": "3"})


def _run_out(r: AgentRun, full: bool = True) -> dict:
    d = {"id": r.id, "case_id": r.case_id, "pipeline_run_id": r.pipeline_run_id, "agent": r.agent, "status": r.status,
         "attempt_count": r.attempt_count, "proposals_applied": r.proposals_applied, "provider": r.provider, "model": r.model,
         "prompt_tokens": r.prompt_tokens, "completion_tokens": r.completion_tokens, "case_revision": r.case_revision,
         "prompt_version": r.prompt_version, "error": r.error, "started_at": r.started_at, "finished_at": r.finished_at,
         "created_at": r.created_at, "input_hash": r.input_hash}
    if full:
        d |= {"input_snapshot": r.input_snapshot, "output": r.output, "raw_output": r.raw_output}
    return jsonable(d)


# ------------------------------------------------------------------ pipelines
@router.post("/business-cases/{case_id}/pipeline-runs", status_code=202)
def start_pipeline(case_id: uuid.UUID, body: PipelineStart, request: Request, session: DbSession, actor: Actor, llm: Llm,
                   background: BackgroundTasks, if_match: IfMatch = None, idempotency_key: IdemKey = None):
    _refuse_auto_accept(request, body.options.auto_accept)
    cache = request.app.state.idempotency
    fp = cache.fingerprint(str(case_id), body.model_dump())
    if (hit := cache.lookup(idempotency_key, fp)) is not None:
        return _accepted("pipeline-runs", hit, "queued")
    expected = resolve_revision(body.expected_revision, if_match)
    run = pipes.create_pipeline(session, case_id, agents=body.agents, from_agent=body.from_agent, auto_accept=body.options.auto_accept,
                                pause_after_scoper=body.options.pause_after_scoper, expected_revision=expected, actor=actor)
    cache.store(idempotency_key, fp, run.id)
    background.add_task(pipes.run_in_background, request.app.state.session_factory, llm, request.app.state.settings, run.id)
    return _accepted("pipeline-runs", run.id, run.status)


@router.get("/business-cases/{case_id}/pipeline-runs")
def list_pipelines(case_id: uuid.UUID, session: DbSession, limit: Annotated[int, Query(ge=1, le=100)] = 50, cursor: str | None = None):
    get_case(session, case_id)
    offset = decode_cursor(cursor)
    rows = session.execute(select(PipelineRun).where(PipelineRun.case_id == case_id).order_by(PipelineRun.created_at.desc(), PipelineRun.id)
                           .offset(offset).limit(limit + 1)).scalars().all()
    items, nxt = page(list(rows), limit, offset)
    return {"items": [jsonable(pipes.pipeline_out(session, p)) for p in items], "next_cursor": nxt}


@router.get("/pipeline-runs/{run_id}")
def get_pipeline(run_id: uuid.UUID, session: DbSession, response: Response):
    p = session.get(PipelineRun, run_id)
    if p is None:
        raise not_found("Pipeline run")
    if p.status in ("queued", "running"):
        response.headers["Retry-After"] = "3"
    return jsonable(pipes.pipeline_out(session, p))


@router.post("/pipeline-runs/{run_id}/resume", status_code=202)
def resume_pipeline(run_id: uuid.UUID, body: ResumeBody, request: Request, session: DbSession, actor: Actor, llm: Llm,
                    background: BackgroundTasks, if_match: IfMatch = None):
    expected = optional_revision(body.expected_revision, if_match)
    run = pipes.resume(session, run_id, expected_revision=expected, actor=actor, overwrite_scope=body.overwrite_scope,
                       scope_summary=body.scope_summary, out_of_scope=body.out_of_scope)
    background.add_task(pipes.run_in_background, request.app.state.session_factory, llm, request.app.state.settings, run.id)
    return _accepted("pipeline-runs", run.id, run.status)


@router.post("/pipeline-runs/{run_id}/retry", status_code=202)
def retry_pipeline(run_id: uuid.UUID, body: ResumeBody, request: Request, session: DbSession, actor: Actor, llm: Llm, background: BackgroundTasks,
                   if_match: IfMatch = None):
    """Start a new pipeline at the step that failed (or was cancelled). The failed run and its agent runs stay as history."""
    expected = resolve_revision(body.expected_revision, if_match)
    run = pipes.retry(session, run_id, expected_revision=expected, actor=actor)
    background.add_task(pipes.run_in_background, request.app.state.session_factory, llm, request.app.state.settings, run.id)
    return _accepted("pipeline-runs", run.id, run.status)


@router.post("/pipeline-runs/{run_id}/cancel")
def cancel_pipeline(run_id: uuid.UUID, session: DbSession, actor: Actor):
    return jsonable(pipes.pipeline_out(session, pipes.cancel(session, run_id, actor)))


# ------------------------------------------------------------------ single agent runs
@router.post("/business-cases/{case_id}/agent-runs", status_code=202)
def start_agent_run(case_id: uuid.UUID, body: AgentRunStart, request: Request, session: DbSession, actor: Actor, llm: Llm,
                    background: BackgroundTasks, if_match: IfMatch = None, idempotency_key: IdemKey = None):
    cache = request.app.state.idempotency
    fp = cache.fingerprint(str(case_id), body.model_dump())
    if (hit := cache.lookup(idempotency_key, fp)) is not None:
        return _accepted("agent-runs", hit, "queued")
    expected = resolve_revision(body.expected_revision, if_match)
    case = lock_case(session, case_id)
    require_revision(case, expected)
    require_editable(case)
    if session.execute(select(PipelineRun.id).where(PipelineRun.case_id == case_id, PipelineRun.status.in_(("queued", "running")))).first():
        raise conflict("pipeline_running", "A pipeline is running for this case")
    if body.agent in ("risk_sensitivity", "output_builder"):  # scope gating: combined scope and a fresh analysis (409 otherwise)
        an.require_fresh_complete(session, case, f"run the {body.agent} agent")
    session.commit()
    run = agent_service.create_run(session, case_id, body.agent)
    cache.store(idempotency_key, fp, run.id)
    background.add_task(agent_service.execute_run, request.app.state.session_factory, llm, request.app.state.settings, run.id)
    return _accepted("agent-runs", run.id, run.status)


@router.get("/business-cases/{case_id}/agent-runs")
def list_agent_runs(case_id: uuid.UUID, session: DbSession, agent: AgentName | None = None,
                    limit: Annotated[int, Query(ge=1, le=100)] = 50, cursor: str | None = None):
    get_case(session, case_id)
    offset = decode_cursor(cursor)
    stmt = select(AgentRun).where(AgentRun.case_id == case_id)
    if agent:
        stmt = stmt.where(AgentRun.agent == agent)
    rows = session.execute(stmt.order_by(AgentRun.created_at.desc(), AgentRun.id).offset(offset).limit(limit + 1)).scalars().all()
    items, nxt = page(list(rows), limit, offset)
    return {"items": [_run_out(r, full=False) for r in items], "next_cursor": nxt}


@router.get("/agent-runs/{run_id}")
def get_agent_run(run_id: uuid.UUID, session: DbSession, response: Response):
    run = agent_service.get_run(session, run_id)
    if run.status in ("queued", "running"):
        response.headers["Retry-After"] = "3"
    return _run_out(run)


@router.post("/agent-runs/{run_id}/apply")
def apply_agent_run(run_id: uuid.UUID, body: ApplyBody, request: Request, session: DbSession, actor: Actor, response: Response, if_match: IfMatch = None):
    _refuse_auto_accept(request, body.auto_accept)
    run = agent_service.get_run(session, run_id)
    expected = optional_revision(body.expected_revision, if_match)
    result = proposals.apply_runs(session, run.case_id, [run_id], actor=actor, auto_accept=body.auto_accept, force=body.force,
                                  expected_revision=expected, confirm_scope=body.confirm_scope, overwrite_scope=body.overwrite_scope,
                                  scope_summary=body.scope_summary, out_of_scope=body.out_of_scope)
    set_revision_header(response, result["revision"])
    return result
