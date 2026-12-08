"""Agent orchestration (agent-design.md section 8, workflows.md section 5).

    Scoper -> [review scope] -> Cost + Benefit Modeller -> [review items] -> engine -> Risk & Sensitivity
           -> [review risks and scenarios] -> engine (all accepted scenarios + sensitivity) -> Output Builder

The pipeline is a small persisted state machine: pipeline_runs.options.state holds the ordered plan, the position and what
the run is waiting for, so a run can pause for a human and be resumed (or fail and be restarted) without in-memory state.
Every step re-reads the database; agents never write accepted rows; the engine is the only source of financial figures.
"""
from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agents import PIPELINE_ORDER
from app.config import Settings
from app.errors import ApiError, conflict, not_found, unprocessable
from app.finance import COMBINED, EMPTY, EngineValidationError, FinanceError
from app.finance.types import DriverSpec, SensitivityConfig
from app.models.orm import AgentRun, BenefitItem, BusinessCase, CostItem, PipelineRun
from app.services import agent_service, analysis_service as an, proposal_service as proposals
from app.services.common import lock_case, record_event, require_editable, require_revision
from app.services.llm import LLMClient
from app.services.structured import AgentError

log = logging.getLogger("poc6.pipeline")
ACTIVE = ("queued", "running", "awaiting_review")
TERMINAL = ("succeeded", "failed", "cancelled")
BLOCKED_ON_PARTIAL = ["risk_sensitivity", "output_builder"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def build_plan(agents: list[str], from_agent: str | None) -> list[str]:
    """Ordered steps: agent names plus the engine steps 'analysis' (expected case on accepted items, before the Risk agent / Output
    Builder) and 'scenario_analysis' (after the Risk agent: all accepted scenarios and the chosen sensitivity drivers)."""
    chosen = [a for a in PIPELINE_ORDER if a in agents]
    if from_agent:
        chosen = [a for a in chosen if PIPELINE_ORDER.index(a) >= PIPELINE_ORDER.index(from_agent)]
    mods = [a for a in chosen if a in ("cost_modeller", "benefit_modeller")]
    plan: list[str] = []
    for a in chosen:
        if a == "scoper":
            plan.append("scoper")
        elif a in mods:
            if not any(step in plan for step in ("modellers", "cost_modeller", "benefit_modeller")):
                plan += ["modellers" if len(mods) == 2 else mods[0], "analysis"]
        elif a == "risk_sensitivity":
            if "analysis" not in plan:
                plan.append("analysis")
            plan += ["risk_sensitivity", "scenario_analysis"]
        else:  # output_builder
            if "analysis" not in plan and "scenario_analysis" not in plan:
                plan.append("analysis")
            plan.append("output_builder")
    return plan


# ------------------------------------------------------------------ creation (HTTP request thread)
def create_pipeline(session: Session, case_id: uuid.UUID, *, agents: list[str] | None, from_agent: str | None, auto_accept: bool,
                    pause_after_scoper: bool, expected_revision: int, actor: str | None) -> PipelineRun:
    case = lock_case(session, case_id)
    require_revision(case, expected_revision)
    require_editable(case)
    if session.execute(select(PipelineRun.id).where(PipelineRun.case_id == case_id, PipelineRun.status.in_(ACTIVE))).first():
        raise conflict("pipeline_running", "A pipeline is already active for this case; wait for it, resume it or cancel it")
    requested = list(agents) if agents else list(PIPELINE_ORDER)
    plan = build_plan(requested, from_agent)
    if not plan:
        raise unprocessable("agents.empty", "no agents to run", "agents")
    needs_complete = {"risk_sensitivity", "output_builder"} & set(requested)
    if plan[0] == "analysis":  # starting after the modelling steps: the model must already be analysable
        report = an.validate_model(session, case)
        if not report["ok"]:
            if report["scope"] == EMPTY:
                raise ApiError(422, "model.empty", "No accepted cost or benefit items: nothing to analyse", report["issues"])
            raise ApiError(422, "validation_failed", "The model has validation errors", report["issues"])
        if needs_complete and report["scope"] != COMBINED:
            from app.finance import ensure_complete

            ensure_complete(report["scope"], "run the Risk & Sensitivity Analyst or Output Builder")
    state = {"plan": plan, "pos": 0, "awaiting": None, "message": None, "sensitivity_drivers": None, "warnings": [],
             "analysis_id": None, "blocked_agents": []}
    run = PipelineRun(case_id=case_id, status="queued", agents_requested=requested, case_revision_at_start=case.revision, requested_by=actor,
                      options={"auto_accept": auto_accept, "pause_after_scoper": pause_after_scoper, "from_agent": from_agent, "state": state})
    session.add(run)
    session.flush()
    record_event(session, case, "pipeline.created", actor, "pipeline_run", run.id, after={"plan": plan, "auto_accept": auto_accept})
    session.commit()
    session.refresh(run)
    return run


# ------------------------------------------------------------------ state helpers
class _Stop(Exception):
    """Cancelled while running: stop quietly."""


class Driver:
    def __init__(self, session_factory: sessionmaker, llm: LLMClient, settings: Settings, pipeline_id: uuid.UUID) -> None:
        self.sf, self.llm, self.settings, self.pid = session_factory, llm, settings, pipeline_id

    # -- persistence
    def _load(self, s: Session) -> PipelineRun:
        p = s.get(PipelineRun, self.pid)
        if p is None:
            raise not_found("Pipeline run")
        return p

    def _update(self, **changes: Any) -> dict:
        """Apply changes to status/error and to options.state; refuses to touch a cancelled run."""
        with self.sf() as s:
            p = self._load(s)
            if p.status == "cancelled":
                raise _Stop()
            state = dict(p.options["state"])
            for key in ("status", "error", "finished_at", "started_at"):
                if key in changes:
                    setattr(p, key, changes.pop(key))
            state.update(changes)
            p.options = {**p.options, "state": state}
            s.commit()
            return state

    def _fail(self, code: str, message: str) -> None:
        try:
            self._update(status="failed", error=f"{code}: {message}"[:2000], finished_at=_now(), awaiting=None)
        except _Stop:
            pass

    def _pause(self, awaiting: str, message: str, **extra: Any) -> None:
        self._update(status="awaiting_review", awaiting=awaiting, message=message, **extra)

    # -- the loop
    def run(self) -> None:
        try:
            with self.sf() as s:
                p = self._load(s)
                if p.status in TERMINAL:
                    return
                opts = p.options
            self._update(status="running", **({"started_at": _now()} if p.started_at is None else {}))
            while True:
                with self.sf() as s:
                    p = self._load(s)
                    if p.status == "cancelled":
                        return
                    state, opts = p.options["state"], p.options
                step = state["plan"][state["pos"]] if state["pos"] < len(state["plan"]) else None
                if step is None:
                    self._update(status="succeeded", finished_at=_now(), awaiting=None, message=None)
                    return
                if not getattr(self, f"_step_{step}")(opts, state):
                    return  # paused or failed
        except _Stop:
            return
        except Exception as exc:  # noqa: BLE001 - a crash must never leave the run 'running'
            log.error("pipeline %s crashed: %s", self.pid, type(exc).__name__)
            self._fail("internal_error", f"unexpected {type(exc).__name__}")

    def _advance(self, state: dict, **extra: Any) -> None:
        self._update(pos=state["pos"] + 1, awaiting=None, message=None, **extra)

    # -- agent plumbing
    def _new_run(self, agent: str) -> uuid.UUID:
        with self.sf() as s:
            case_id = self._load(s).case_id
            return agent_service.create_run(s, case_id, agent, self.pid).id

    def _single(self, agent: str) -> AgentRun | None:
        """Run one agent to completion. Returns the succeeded run, or None after failing the pipeline."""
        run = agent_service.execute_run(self.sf, self.llm, self.settings, self._new_run(agent))
        if run.status != "succeeded":
            self._fail("agent_failed", f"{agent} failed - {run.error}")
            return None
        return run

    def _apply(self, run_ids: list[uuid.UUID], opts: dict, **kw: Any) -> dict | None:
        with self.sf() as s:
            case_id = self._load(s).case_id
            try:
                return proposals.apply_runs(s, case_id, run_ids, actor=None, auto_accept=opts["auto_accept"], **kw)
            except ApiError as exc:
                s.rollback()
                self._fail(exc.code, exc.message)
                return None

    # -- steps: each returns True to continue, False when the run paused or failed
    def _step_scoper(self, opts: dict, state: dict) -> bool:
        run = self._single("scoper")
        if run is None:
            return False
        if self._apply([run.id], opts) is None:
            return False
        questions = run.output.get("clarifying_questions") or []
        if opts["pause_after_scoper"] or questions:
            why = "the Scoper asked clarifying questions" if questions else "confirm the scope"
            self._pause("scope_review", f"Review the Scoper output: {why}, then resume.", pos=state["pos"] + 1, scoper_run_id=str(run.id))
            return False
        self._advance(state, scoper_run_id=str(run.id))
        return True

    def _step_modellers(self, opts: dict, state: dict) -> bool:
        return self._modellers(opts, state, ["cost_modeller", "benefit_modeller"])

    def _step_cost_modeller(self, opts: dict, state: dict) -> bool:
        return self._modellers(opts, state, ["cost_modeller"])

    def _step_benefit_modeller(self, opts: dict, state: dict) -> bool:
        return self._modellers(opts, state, ["benefit_modeller"])

    def _modellers(self, opts: dict, state: dict, agents: list[str]) -> bool:
        run_ids = {a: self._new_run(a) for a in agents}
        snapshots = {a: agent_service.prepare(self.sf, self.settings, rid) for a, rid in run_ids.items()}  # same revision for both
        results: dict[str, Any] = {}

        def call(agent: str):
            try:
                return agent_service.call_llm(self.llm, agent, snapshots[agent], self.settings), None
            except Exception as exc:  # noqa: BLE001 - recorded on the run
                return None, exc

        live = [a for a in agents if snapshots[a] is not None]
        if self.settings.agent_parallel and len(live) > 1:
            with ThreadPoolExecutor(max_workers=len(live)) as pool:
                results = dict(zip(live, pool.map(call, live)))
        else:
            results = {a: call(a) for a in live}
        for a in live:
            agent_service.finish(self.sf, run_ids[a], *results[a])
        with self.sf() as s:
            runs = {a: s.get(AgentRun, rid) for a, rid in run_ids.items()}
        failed = [f"{a}: {r.error}" for a, r in runs.items() if r.status != "succeeded"]
        if failed:  # nothing is written to the case for a failed step; succeeded runs stay available for a manual apply
            self._fail("agent_failed", "; ".join(failed))
            return False
        if self._update_check_cancel() is None:
            return False
        if self._apply([r.id for r in runs.values()], opts) is None:
            return False
        if opts["auto_accept"]:
            self._advance(state)
            return True
        self._pause("item_review", "Review the proposed cost and benefit items (accept or reject), then resume.", pos=state["pos"] + 1)
        return False

    def _update_check_cancel(self) -> dict | None:
        try:
            return self._update()
        except _Stop:
            return None

    def _step_analysis(self, opts: dict, state: dict) -> bool:
        with self.sf() as s:
            case = s.get(BusinessCase, self._load(s).case_id)
            scope = an.scope_of(s, case)
        if scope == EMPTY:
            self._fail("model.empty", "No accepted cost or benefit items: nothing to analyse. Accept proposals or add items, then start again.")
            return False
        analysis = self._run_engine(None)
        if analysis is None:
            return False
        if scope != COMBINED:
            self._pause("item_review", f"Preliminary {scope} analysis stored. Add the missing side (accepted costs and benefits counted in ROI), then resume.",
                        analysis_id=str(analysis.id), blocked_agents=BLOCKED_ON_PARTIAL)
            return False
        self._advance(state, analysis_id=str(analysis.id), blocked_agents=[])
        return True

    def _run_engine(self, drivers: list[dict] | None) -> Any:
        cfg = None if not drivers else SensitivityConfig(drivers=tuple(DriverSpec(d["driver_type"], d["parameter"], d.get("driver_id")) for d in drivers))
        with self.sf() as s:
            case_id = self._load(s).case_id
            try:
                return an.run_analysis(s, case_id, expected_revision=None, actor=None, sensitivity=cfg)
            except EngineValidationError as exc:
                s.rollback()
                if cfg is not None and all(i.code == "sensitivity.invalid_driver" for i in exc.issues):
                    return "retry"
                self._fail("validation_failed", str(exc))
            except (FinanceError, ApiError) as exc:
                s.rollback()
                self._fail(getattr(exc, "code", "analysis_failed"), str(exc))
        return None

    def _step_risk_sensitivity(self, opts: dict, state: dict) -> bool:
        run = self._single("risk_sensitivity")
        if run is None:
            return False
        out = run.output
        drivers = [{"driver_type": d["driver_type"], "driver_id": d.get("driver_id"), "parameter": d["parameter"]} for d in out["sensitivity_drivers"]]
        result = self._apply([run.id], opts)
        if result is None:
            return False
        proposed = (not opts["auto_accept"]) and (result["created"].get("risks", 0) + result["created"].get("scenarios", 0) > 0)
        if proposed:
            self._pause("risk_review", "Review the proposed risks and scenarios (accept or reject), then resume.", pos=state["pos"] + 1,
                        sensitivity_drivers=drivers, risk_run_id=str(run.id))
            return False
        self._advance(state, sensitivity_drivers=drivers, risk_run_id=str(run.id))
        return True

    def _step_scenario_analysis(self, opts: dict, state: dict) -> bool:
        analysis = self._run_engine(state.get("sensitivity_drivers"))
        warnings = list(state.get("warnings") or [])
        if analysis == "retry":
            warnings.append("sensitivity drivers chosen by the Risk agent no longer apply to the accepted items; the default selection was used")
            analysis = self._run_engine(None)
        if analysis is None or analysis == "retry":
            return False
        with self.sf() as s:
            warnings += self._ordering_warnings(s, analysis)
        self._advance(state, analysis_id=str(analysis.id), warnings=warnings)
        return True

    @staticmethod
    def _ordering_warnings(s: Session, analysis: Any) -> list[str]:
        """Engine results are compared, never recalculated: accepted AI worst/best scenarios must order around the expected case."""
        net = {r.scenario_name: r.net_benefit for r in an.scenario_results(s, analysis.id)}
        exp = next((r.net_benefit for r in an.scenario_results(s, analysis.id) if r.scenario_kind == "expected"), None)
        out = []
        if exp is not None:
            if "AI worst case" in net and net["AI worst case"] > exp:
                out.append("scenario.ordering: the accepted AI worst case has a higher net benefit than the expected case")
            if "AI best case" in net and net["AI best case"] < exp:
                out.append("scenario.ordering: the accepted AI best case has a lower net benefit than the expected case")
        return out

    def _step_output_builder(self, opts: dict, state: dict) -> bool:
        run = self._single("output_builder")
        if run is None:
            return False
        self._advance(state, output_run_id=str(run.id))
        return True


# ------------------------------------------------------------------ resume / cancel (HTTP request thread)
def resume(session: Session, pipeline_id: uuid.UUID, *, expected_revision: int | None, actor: str | None, overwrite_scope: bool = False,
           scope_summary: str | None = None, out_of_scope: str | None = None) -> PipelineRun:
    p = session.execute(select(PipelineRun).where(PipelineRun.id == pipeline_id).with_for_update()).scalar_one_or_none()
    if p is None:
        raise not_found("Pipeline run")
    if p.status != "awaiting_review":
        raise conflict("not_awaiting_review", f"The pipeline is {p.status}; only an awaiting_review pipeline can be resumed")
    case = lock_case(session, p.case_id)
    if expected_revision is not None:
        require_revision(case, expected_revision)
    require_editable(case)
    state = dict(p.options["state"])
    awaiting = state["awaiting"]
    session.commit()  # release the case lock before apply_runs takes it again
    if awaiting == "scope_review" and state.get("scoper_run_id"):
        proposals.apply_runs(session, p.case_id, [uuid.UUID(state["scoper_run_id"])], actor=actor, confirm_scope=True,
                             overwrite_scope=overwrite_scope, scope_summary=scope_summary, out_of_scope=out_of_scope, auto_accept=False)
    elif awaiting == "item_review":
        case = session.get(BusinessCase, p.case_id)
        has_items = session.execute(select(CostItem.id).where(CostItem.case_id == p.case_id, CostItem.status == "accepted")).first() or \
            session.execute(select(BenefitItem.id).where(BenefitItem.case_id == p.case_id, BenefitItem.status == "accepted")).first()
        if has_items:
            proposals.advance_status(case, "modelled")
            session.commit()
    p = session.execute(select(PipelineRun).where(PipelineRun.id == pipeline_id).with_for_update()).scalar_one()
    if p.status != "awaiting_review":
        raise conflict("not_awaiting_review", f"The pipeline is {p.status}")
    p.status = "running"
    p.options = {**p.options, "state": {**p.options["state"], "awaiting": None, "message": None}}
    session.commit()
    session.refresh(p)
    return p


_RETRY_FROM = {"scoper": "scoper", "modellers": "cost_modeller", "cost_modeller": "cost_modeller", "benefit_modeller": "benefit_modeller",
               "risk_sensitivity": "risk_sensitivity", "scenario_analysis": "risk_sensitivity", "output_builder": "output_builder"}


def retry(session: Session, pipeline_id: uuid.UUID, *, expected_revision: int, actor: str | None) -> PipelineRun:
    """Re-run a failed or cancelled pipeline from the step it stopped at. Proposals already accepted are kept; nothing is auto-accepted."""
    p = session.get(PipelineRun, pipeline_id)
    if p is None:
        raise not_found("Pipeline run")
    if p.status not in ("failed", "cancelled"):
        raise conflict("not_retryable", f"Only a failed or cancelled pipeline can be retried (status is {p.status})")
    state = p.options["state"]
    plan, pos = state["plan"], min(state["pos"], len(state["plan"]) - 1)
    step = plan[pos]
    requested = list(p.agents_requested or PIPELINE_ORDER)
    if step == "analysis":
        later = [a for a in PIPELINE_ORDER if a in requested and a in ("risk_sensitivity", "output_builder")]
        from_agent = later[0] if later else "cost_modeller"
    else:
        from_agent = _RETRY_FROM[step]
    return create_pipeline(session, p.case_id, agents=requested, from_agent=from_agent, auto_accept=False, pause_after_scoper=bool(p.options.get("pause_after_scoper", True)),
                           expected_revision=expected_revision, actor=actor)


def cancel(session: Session, pipeline_id: uuid.UUID, actor: str | None) -> PipelineRun:
    p = session.execute(select(PipelineRun).where(PipelineRun.id == pipeline_id).with_for_update()).scalar_one_or_none()
    if p is None:
        raise not_found("Pipeline run")
    if p.status in TERMINAL:
        raise conflict("pipeline_finished", f"The pipeline is already {p.status}")
    p.status, p.finished_at = "cancelled", _now()  # cooperative: a running step finishes, the next one never starts
    p.options = {**p.options, "state": {**p.options["state"], "awaiting": None}}
    session.commit()
    session.refresh(p)
    return p


def run_in_background(session_factory: sessionmaker, llm: LLMClient, settings: Settings, pipeline_id: uuid.UUID) -> None:
    Driver(session_factory, llm, settings, pipeline_id).run()


# ------------------------------------------------------------------ views
def pipeline_out(session: Session, p: PipelineRun) -> dict[str, Any]:
    state = p.options["state"]
    runs = session.execute(select(AgentRun).where(AgentRun.pipeline_run_id == p.id).order_by(AgentRun.created_at, AgentRun.id)).scalars().all()
    return {
        "id": p.id, "case_id": p.case_id, "status": p.status, "awaiting": state.get("awaiting"), "message": state.get("message"),
        "error": p.error, "plan": state["plan"], "position": state["pos"], "agents_requested": p.agents_requested,
        "options": {k: p.options.get(k) for k in ("auto_accept", "pause_after_scoper", "from_agent")},
        "agents": [{"agent": r.agent, "status": r.status, "agent_run_id": r.id, "started_at": r.started_at, "finished_at": r.finished_at,
                    "error": r.error} for r in runs],
        "analysis_id": state.get("analysis_id"), "blocked_agents": state.get("blocked_agents") or [], "warnings": state.get("warnings") or [],
        "case_revision_at_start": p.case_revision_at_start, "started_at": p.started_at, "finished_at": p.finished_at, "created_at": p.created_at,
    }
