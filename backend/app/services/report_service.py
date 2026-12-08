"""Business case reports (api-design.md section 10, requirements FR-26..FR-27).

Lifecycle (reports.status): queued -> generating (stage narrative -> validating -> rendering) -> draft -> final;
draft/final -> superseded by a newer report; any step -> failed (a failed report never exposes partial content).

No figure is ever produced here. Every number in a report is a stored engine result, an accepted model row, or a case setting, and carries
a `ref` {type, id, field} to the row it came from. Before a report may become `draft` its figures are re-read from the database and compared
(`verify_content`); the narrative may only contain figures through {{placeholders}} that resolve to engine results (Stage 3 Output Builder).
Nothing in this module calls the engine or does financial arithmetic; it formats stored values.
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.agents.figures import find_literal_figures, placeholders_in
from app.config import Settings
from app.errors import ApiError, conflict, not_found, unprocessable
from app.models.orm import (
    AgentRun, Assumption, BenefitItem, BusinessCase, CaseEvent, CaseInput, CostItem, PipelineRun, Report, Risk, Scenario, ScenarioAdjustment,
    ScenarioResult, SensitivityResult,
)
from app.services import agent_context as ctx
from app.services import agent_service, analysis_service as an
from app.services.common import get_case, jsonable, lock_case, record_event
from app.services.llm import LLMClient

log = logging.getLogger("poc6.reports")
SUPPORTED_FORMATS = ("json", "md", "pptx", "xlsx", "docx")
DEFAULT_FORMATS = ("json", "md")  # office files are produced only on request
REPORT_SCHEMA_VERSION = "1"
TERMINAL_OK = ("draft", "final", "superseded")
ACTIVE = ("queued", "generating")
MAX_ERROR = 2000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def content_hash(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()).hexdigest()


class ReportFailure(Exception):
    """Aborts generation with a report error code (stored as '<code>: <message>')."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


# ------------------------------------------------------------------ request / read
def _formats(formats: list[str] | None) -> list[str]:
    wanted = list(dict.fromkeys(formats or list(DEFAULT_FORMATS)))
    bad = [f for f in wanted if f not in SUPPORTED_FORMATS]
    if bad:
        raise unprocessable("format_unavailable", f"format(s) not available: {', '.join(bad)}; supported: {', '.join(SUPPORTED_FORMATS)}", "formats")
    if not wanted:
        raise unprocessable("field.required", "at least one format is required", "formats")
    return wanted


def _prereqs(session: Session, case, action: str):
    if case.status == "archived":
        raise conflict("case_archived", "The case is archived")
    analysis = an.require_fresh_complete(session, case, action)  # 409 prerequisite_missing | scope_incomplete | stale_analysis
    check = an.validate_model(session, case)
    if not check["ok"]:
        raise ApiError(422, "validation_failed", "The model has validation errors", [i for i in check["issues"] if i["severity"] == "error"])
    if session.execute(select(PipelineRun.id).where(PipelineRun.case_id == case.id, PipelineRun.status.in_(("queued", "running")))).first():
        raise conflict("pipeline_running", "A pipeline is running for this case")
    return analysis


def request_report(session: Session, case_id: uuid.UUID, *, formats: list[str] | None, include_narrative: bool, expected_revision: int | None,
                   actor: str | None) -> Report:
    case = lock_case(session, case_id)  # serialises concurrent requests, so 'one active report per case' cannot be raced
    if expected_revision is not None:
        from app.services.common import require_revision

        require_revision(case, expected_revision)
    wanted = _formats(formats)
    analysis = _prereqs(session, case, "generate a report")
    if session.execute(select(Report.id).where(Report.case_id == case_id, Report.status.in_(ACTIVE))).first():
        raise conflict("report_in_progress", "A report is already being generated for this case")
    version = (session.execute(select(func.max(Report.version_no)).where(Report.case_id == case_id)).scalar() or 0) + 1
    report = Report(case_id=case_id, analysis_id=analysis.id, case_revision=case.revision, version_no=version, status="queued", generated_by=actor)
    session.add(report)
    session.flush()
    record_event(session, case, "report.requested", actor, "report", report.id,
                 after={"version_no": version, "formats": wanted, "include_narrative": include_narrative})
    session.commit()
    session.refresh(report)
    return report


def _requested_options(session: Session, report: Report) -> dict[str, Any]:
    ev = session.execute(select(CaseEvent).where(CaseEvent.case_id == report.case_id, CaseEvent.entity_id == report.id,
                                                 CaseEvent.event_type == "report.requested").order_by(CaseEvent.id.desc())).scalars().first()
    after = ((ev.diff or {}).get("after") or {}) if ev else {}
    return {"formats": after.get("formats") or list(DEFAULT_FORMATS), "include_narrative": bool(after.get("include_narrative", True))}


def get_report(session: Session, report_id: uuid.UUID) -> Report:
    r = session.get(Report, report_id)
    if r is None:
        raise not_found("Report")
    return r


def report_out(session: Session, r: Report, with_content: bool = True) -> dict[str, Any]:
    case = session.get(BusinessCase, r.case_id)
    out = {"id": r.id, "case_id": r.case_id, "version_no": r.version_no, "status": r.status, "stage": r.stage, "error": r.error,
           "case_revision": r.case_revision, "analysis_id": r.analysis_id, "agent_run_id": r.agent_run_id, "formats_generated": r.formats_generated or [],
           "content_hash": r.content_hash, "started_at": r.started_at, "finished_at": r.finished_at, "created_at": r.created_at,
           "generated_by": r.generated_by, "case_changed": case is not None and case.revision != r.case_revision,
           "status_url": f"/api/reports/{r.id}"}
    if with_content and r.status in TERMINAL_OK:
        out["content"] = r.content
    return jsonable(out)


def list_reports(session: Session, case_id: uuid.UUID) -> list[dict[str, Any]]:
    get_case(session, case_id)
    rows = session.execute(select(Report).where(Report.case_id == case_id).order_by(Report.version_no.desc())).scalars().all()
    return [report_out(session, r, with_content=False) for r in rows]


# ------------------------------------------------------------------ content
def _money(v: Decimal, cur: str) -> str:
    return ctx._money(v, cur)


def _pct(v: Decimal) -> str:
    return f"{(v * 100).quantize(Decimal('0.1'))}%"


def _cell(display: str, raw: Decimal | str | None, rtype: str, rid: Any, field: str) -> dict[str, Any]:
    return {"display": display, "raw": None if raw is None else str(raw), "ref": {"type": rtype, "id": str(rid), "field": field}}


def _sr_cells(r: ScenarioResult, cur: str) -> dict[str, dict]:
    c = lambda f, disp: _cell(disp, getattr(r, f), "scenario_result", r.id, f)  # noqa: E731
    payback = {"reached": f"{r.payback_months} months", "immediate": "immediate (no upfront outlay)", "not_reached": "not reached within the horizon",
               "no_benefit": "not applicable (no benefits modelled)"}[r.payback_status]
    return {
        "initial_investment": c("initial_investment", _money(r.initial_investment, cur)),
        "total_recurring_costs": c("total_recurring_costs", _money(r.total_recurring_costs, cur)),
        "total_costs": c("total_costs", _money(r.total_costs, cur)),
        "total_benefits": c("total_benefits", _money(r.total_benefits, cur)),
        "capacity_benefits": c("capacity_benefits", _money(r.capacity_benefits, cur)),
        "net_benefit": c("net_benefit", _money(r.net_benefit, cur)),
        "roi": c("roi", "n/a" if r.roi is None else _pct(r.roi)),
        "npv": c("npv", "Not calculated (no discount rate set on the case)" if r.npv is None else _money(r.npv, cur)),
        "payback": _cell(payback, r.payback_months, "scenario_result", r.id, "payback_months")}


def _item_params(row: Any, fields: tuple[tuple[str, str], ...], cur: str) -> list[str | dict]:
    out: list[str | dict] = []
    for f, kind in fields:
        v = getattr(row, f)
        if v is None:
            out.append("—")
            continue
        disp = _money(v, cur) if kind == "money" else (_pct(v) if kind == "pct" else format(v.normalize(), "f") if isinstance(v, Decimal) else str(v))
        rtype = "cost_item" if isinstance(row, CostItem) else "benefit_item"
        out.append(_cell(disp, v, rtype, row.id, f) if isinstance(v, Decimal) else disp)
    return out


def _accepted(session: Session, model, case_id):
    return session.execute(select(model).where(model.case_id == case_id, model.status == "accepted").order_by(model.created_at, model.id)).scalars().all()


def build_content(session: Session, case: BusinessCase, analysis, narrative: dict | None, report: Report) -> dict[str, Any]:
    """Structured report. `narrative` is the Output Builder run output (None when the report is built without a narrative)."""
    cur = case.currency
    results = an.scenario_results(session, analysis.id)
    by_kind = {r.scenario_kind: r for r in results if r.scenario_kind in ("worst", "expected", "best")}
    expected = by_kind.get("expected")
    if expected is None:
        raise ReportFailure("missing_expected_scenario", "the analysis has no expected scenario result")
    res = narrative["resolved"] if narrative else None
    nar = {s["key"]: s for s in res["sections"]} if res else {}

    def narr(key: str) -> dict:
        s = nar.get(key)
        return {"paragraphs": list(s["paragraphs"]), "bullets": list(s["bullets"])} if s else {"paragraphs": [], "bullets": []}

    def section(key: str, title: str, *, narrative_key: str | None = None, paragraphs: list[str] | None = None, bullets: list[str] | None = None,
                tables: list[dict] | None = None) -> dict:
        n = narr(narrative_key) if narrative_key else {"paragraphs": [], "bullets": []}
        return {"key": key, "title": title, "paragraphs": [*(paragraphs or []), *n["paragraphs"]], "bullets": [*(bullets or []), *n["bullets"]],
                "tables": tables or [], "from_narrative": bool(narrative_key and narrative_key in nar)}

    ex = _sr_cells(expected, cur)
    sections: list[dict] = []

    sections.append(section("executive_summary", "Executive summary", narrative_key="executive_summary", tables=[{
        "title": "Headline results (expected case)", "columns": ["Measure", "Value"],
        "rows": [["Return on investment (ROI)", ex["roi"]], ["Net present value (NPV)", ex["npv"]], ["Payback period", ex["payback"]],
                 ["Net benefit over the horizon", ex["net_benefit"]], ["Total costs", ex["total_costs"]], ["Total benefits", ex["total_benefits"]]]}]))

    sections.append(section("problem_statement", "Problem statement", narrative_key="objectives",
                            paragraphs=[case.use_case_description] if case.use_case_description else ["No problem description has been entered for this case."]))

    scope_bits = [p for p in (case.scope_summary and f"In scope: {case.scope_summary}", case.out_of_scope and f"Out of scope: {case.out_of_scope}") if p]
    sections.append(section("proposed_solution", "Proposed solution", narrative_key="scope",
                            paragraphs=[case.use_case_title] if case.use_case_title else [], bullets=scope_bits))

    cost_rows = [[c.name, c.category.replace("_", " "), c.cost_type.replace("_", " "), c.frequency or "once",
                  *_item_params(c, (("amount", "money"), ("unit_cost", "money"), ("quantity", "plain")), cur)] for c in _accepted(session, CostItem, case.id)]
    sections.append(section("implementation_costs", "Implementation costs", narrative_key="costs", tables=[
        {"title": "Accepted cost items", "columns": ["Item", "Category", "Type", "Frequency", "Amount", "Unit cost", "Quantity"], "rows": cost_rows},
        {"title": "Cost totals (expected case)", "columns": ["Measure", "Value"],
         "rows": [["Initial investment", ex["initial_investment"]], ["Recurring costs over the horizon", ex["total_recurring_costs"]], ["Total costs", ex["total_costs"]]]}]))

    ben_rows = [[b.name, b.benefit_type.replace("_", " "), b.calc_method.replace("_", " "),
                 *_item_params(b, (("quantity_saved_per_unit", "plain"), ("value_per_unit", "money"), ("fixed_monthly_amount", "money"), ("realisation_rate", "pct")), cur),
                 "included in ROI" if b.include_in_roi else "capacity only"] for b in _accepted(session, BenefitItem, case.id)]
    sections.append(section("benefits", "Benefits", narrative_key="benefits", tables=[
        {"title": "Accepted benefit items", "columns": ["Item", "Type", "Method", "Quantity saved per unit", "Value per unit", "Fixed monthly amount", "Realisation rate", "Treatment"], "rows": ben_rows},
        {"title": "Benefit totals (expected case)", "columns": ["Measure", "Value"],
         "rows": [["Total benefits", ex["total_benefits"]], ["Capacity benefits (not in ROI)", ex["capacity_benefits"]]]}]))

    sc_rows = [[r.scenario_name, r.scenario_kind, c["total_costs"], c["total_benefits"], c["net_benefit"], c["roi"], c["npv"], c["payback"]]
               for r in results for c in [_sr_cells(r, cur)]]
    annual = [[f"Year {a['year']}", _cell(_money(Decimal(a["costs"]), cur), a["costs"], "scenario_result_annual", f"{expected.id}:{a['year']}", "costs"),
               _cell(_money(Decimal(a["benefits"]), cur), a["benefits"], "scenario_result_annual", f"{expected.id}:{a['year']}", "benefits"),
               _cell(_money(Decimal(a["net"]), cur), a["net"], "scenario_result_annual", f"{expected.id}:{a['year']}", "net"),
               _cell(_money(Decimal(a["cumulative"]), cur), a["cumulative"], "scenario_result_annual", f"{expected.id}:{a['year']}", "cumulative")]
              for a in expected.annual_summary]
    sections.append(section("financial_summary", "ROI, NPV and payback", tables=[
        {"title": "Results by scenario", "columns": ["Scenario", "Kind", "Total costs", "Total benefits", "Net benefit", "ROI", "NPV", "Payback"], "rows": sc_rows},
        {"title": "Expected case by year (year 1 costs include the initial investment)", "columns": ["Year", "Costs", "Benefits", "Net", "Cumulative"], "rows": annual}],
        paragraphs=[f"Calculated by the deterministic financial engine {analysis.engine_version} over {case.horizon_months} months in {cur}."]))

    scen = session.execute(select(Scenario).where(Scenario.case_id == case.id, Scenario.status == "accepted").order_by(Scenario.created_at, Scenario.id)).scalars().all()
    scen_lines = []
    for s in scen:
        adj = session.execute(select(ScenarioAdjustment).where(ScenarioAdjustment.scenario_id == s.id).order_by(ScenarioAdjustment.parameter)).scalars().all()
        desc = "; ".join(f"{a.parameter.replace('_', ' ')} {a.value.normalize():f}" for a in adj) or "no adjustments (base assumptions)"
        scen_lines.append(f"{s.name} ({s.kind}): {desc}" + (f" - {s.rationale}" if s.rationale else ""))
    sections.append(section("scenarios", "Scenarios", narrative_key="scenarios", bullets=scen_lines))

    sens = an.sensitivity_rows(session, analysis.id)
    sens_rows = [[str(s.rank or ""), s.driver_label, s.parameter.replace("_", " "),
                  _cell(_money(s.net_benefit_low, cur), s.net_benefit_low, "sensitivity_result", s.id, "net_benefit_low"),
                  _cell(_money(s.net_benefit_high, cur), s.net_benefit_high, "sensitivity_result", s.id, "net_benefit_high")] for s in sens]
    sections.append(section("sensitivity", "Sensitivity analysis", narrative_key="sensitivity",
                            paragraphs=[] if sens else ["No sensitivity results are stored for this analysis."],
                            tables=[{"title": "Drivers ranked by effect on net benefit", "columns": ["Rank", "Driver", "Parameter", "Net benefit (low)", "Net benefit (high)"], "rows": sens_rows}] if sens else []))

    risks = _accepted(session, Risk, case.id)
    sections.append(section("risks", "Risks", narrative_key="risks", paragraphs=[] if risks else ["No accepted risks are recorded for this case."], tables=[
        {"title": "Accepted risks", "columns": ["Risk", "Category", "Likelihood", "Impact", "Mitigation"],
         "rows": [[r.title, r.category or "—", r.likelihood or "—", r.impact or "—", r.mitigation or "—"] for r in risks]}] if risks else []))

    assumptions = _accepted(session, Assumption, case.id)
    sections.append(section("assumptions", "Assumptions", narrative_key="assumptions", paragraphs=[] if assumptions else ["No accepted assumptions are recorded for this case."],
                            bullets=[f"{a.statement} ({'validated' if a.validated else 'not validated'}{', ' + a.impact_level + ' impact' if a.impact_level else ''})" for a in assumptions]))

    from app.exports.context import range_text, source_text
    from app.models.orm import ReferenceData

    refs = {str(r.id): r for r in session.execute(select(ReferenceData)).scalars()}
    trace_rows = [[x.name, "cost" if isinstance(x, CostItem) else "benefit", (x.evidence_type or "not recorded").replace("_", " "), x.confidence or "not recorded",
                   range_text(x), source_text(x, refs), x.rationale or "not recorded"] for x in (*_accepted(session, CostItem, case.id), *_accepted(session, BenefitItem, case.id))]
    sections.append(section("traceability", "Sources, evidence and estimation ranges", paragraphs=[] if trace_rows else ["No accepted cost or benefit items."], tables=[
        {"title": "Evidence behind each accepted item (ranges are multipliers of the expected value)",
         "columns": ["Item", "Kind", "Evidence", "Confidence", "Estimation range", "Sources", "Assumptions / rationale"], "rows": trace_rows}] if trace_rows else []))

    rec = res["recommendation"] if res else None
    sections.append({"key": "recommendation", "title": "Recommendation", "from_narrative": bool(rec), "tables": [],
                     "paragraphs": ([rec["rationale"]] if rec else ["No narrative was generated for this report, so no recommendation is given."]) + narr("recommendation")["paragraphs"],
                     "bullets": ([f"Condition: {c}" for c in rec["conditions"]] if rec else []) + narr("recommendation")["bullets"]})

    pending = {label: session.execute(select(func.count()).select_from(model).where(model.case_id == case.id, model.status == "proposed")).scalar_one()
               for label, model in (("cost items", CostItem), ("benefit items", BenefitItem), ("assumptions", Assumption), ("risks", Risk), ("scenarios", Scenario))}
    limits = list(res["limitations"]) if res else []
    limits += [f"{n} {label} are still proposals and are not included in these results." for label, n in pending.items() if n]
    limits += [f"Engine warning: {w['message']}" for w in analysis.warnings]
    sections.append({"key": "limitations", "title": "Limitations", "paragraphs": [] if limits else ["No limitations were flagged."], "bullets": limits, "tables": [], "from_narrative": bool(res)})

    imported = session.execute(select(CaseInput.id).where(CaseInput.case_id == case.id, CaseInput.source_type == "import")).all()
    imp_rows = _imports_used(session, case.id)
    runs = session.execute(select(AgentRun).where(AgentRun.case_id == case.id, AgentRun.status == "succeeded").order_by(AgentRun.created_at)).scalars().all()
    src_bullets = [f"POC 4 import {i['id']}: analysis {i['analysis_id']}, status {i['status']}" for i in imp_rows]
    if imp_rows:
        src_bullets.append("Values imported from POC 4 are AI-generated estimates; they count only after a user accepted them.")
    src_bullets += [f"AI agent run: {r.agent} ({r.provider or 'unknown provider'} / {r.model or 'unknown model'}, prompt {r.prompt_version})" for r in runs]
    sections.append({"key": "data_sources", "title": "Data sources", "paragraphs": [] if src_bullets else ["All values were entered by users."], "bullets": src_bullets,
                     "tables": [], "from_narrative": False, "imported_inputs": len(imported)})

    sections.append({"key": "approval", "title": "Approval status", "paragraphs": [f"Case status at generation: {case.status.replace('_', ' ')}."], "bullets": [], "tables": [], "from_narrative": False})

    return {
        "schema_version": REPORT_SCHEMA_VERSION, "title": case.title, "generated_at": _now().isoformat(), "report_version": report.version_no,
        "case": {"id": str(case.id), "title": case.title, "company_name": case.company_name, "industry": case.industry, "currency": cur,
                 "horizon_months": case.horizon_months, "revision": case.revision, "status": case.status},
        "analysis": {"id": str(analysis.id), "engine_version": analysis.engine_version, "analysis_scope": analysis.analysis_scope, "input_hash": analysis.input_hash,
                     "case_revision": analysis.case_revision},
        "narrative": None if narrative is None else {
            "agent_run_id": narrative.get("agent_run_id"), "verdict": res["recommendation"]["verdict"],
            "placeholders_used": sorted(narrative["placeholder_values"]), "placeholder_values": narrative["placeholder_values"]},
        "sections": sections,
    }


def _imports_used(session: Session, case_id: uuid.UUID) -> list[dict]:
    from sqlalchemy import text

    rows = session.execute(text("select id, status, source_ref->>'analysis_id' as analysis_id from poc6.poc_imports where case_id = :c and status = 'applied' order by created_at"),
                           {"c": case_id}).all()
    return [{"id": str(r.id), "status": r.status, "analysis_id": r.analysis_id} for r in rows]


# ------------------------------------------------------------------ figure traceability
_REF_MODELS = {"scenario_result": ScenarioResult, "sensitivity_result": SensitivityResult, "cost_item": CostItem, "benefit_item": BenefitItem}


def _walk_cells(content: dict):
    for s in content["sections"]:
        for t in s.get("tables", []):
            for row in t["rows"]:
                for cell in row:
                    if isinstance(cell, dict) and "ref" in cell:
                        yield s["key"], cell


def verify_content(session: Session, case: BusinessCase, analysis, narrative: dict | None, content: dict) -> list[str]:
    """Every figure must equal the stored row it points to; narrative figures must be engine placeholders. Returns problems (empty = ok)."""
    problems: list[str] = []
    for key, cell in _walk_cells(content):
        ref, raw = cell["ref"], cell["raw"]
        if ref["type"] == "scenario_result_annual":
            rid, year = ref["id"].split(":")
            sr = session.get(ScenarioResult, uuid.UUID(rid))
            entry = next((a for a in (sr.annual_summary if sr else []) if str(a["year"]) == year), None)
            stored = None if entry is None else entry.get(ref["field"])
            ok = sr is not None and sr.analysis_id == analysis.id and stored is not None and raw is not None and Decimal(str(stored)) == Decimal(raw)
        else:
            model = _REF_MODELS.get(ref["type"])
            row = session.get(model, uuid.UUID(ref["id"])) if model else None
            if row is not None and ref["type"] in ("scenario_result", "sensitivity_result"):
                belongs = row.analysis_id == analysis.id
            else:
                belongs = row is not None and getattr(row, "case_id", None) == case.id
            stored = getattr(row, ref["field"], None) if row is not None else None
            ok = row is not None and belongs and ((stored is None and raw is None) or (stored is not None and raw is not None and Decimal(str(stored)) == Decimal(raw)))
        if not ok:
            problems.append(f"section {key}: figure '{cell['display']}' does not match {ref['type']} {ref['id']} field {ref['field']}")
    if narrative is not None:
        truth = ctx.placeholder_values(session, case, analysis)
        used = narrative["narrative"]["placeholders_used"]
        for name in used:
            if narrative["placeholder_values"].get(name) != truth.get(name):
                problems.append(f"narrative placeholder {name} no longer matches the engine result")
        for s in narrative["narrative"]["sections"]:
            for t in (*s["paragraphs"], *s["bullets"]):
                if find_literal_figures(t, case.currency):
                    problems.append(f"narrative section {s['key']} contains a literal figure")
        r = narrative["narrative"]["recommendation"]
        for t in (r["rationale"], *r["conditions"], *narrative["narrative"]["limitations"]):
            if find_literal_figures(t, case.currency):
                problems.append("narrative recommendation/limitations contain a literal figure")
        for t in _resolved_texts(narrative["resolved"]):
            if placeholders_in(t):
                problems.append("narrative still contains an unresolved placeholder")
        # the stored resolved text must be exactly the narrative with engine values filled in (nothing edited in between)
        for orig, res in zip(narrative["narrative"]["sections"], narrative["resolved"]["sections"]):
            for a, b in zip((*orig["paragraphs"], *orig["bullets"]), (*res["paragraphs"], *res["bullets"])):
                if ctx.resolve(a, truth) != b:
                    problems.append(f"narrative section {orig['key']} differs from the engine-resolved text")
    return list(dict.fromkeys(problems))


def _resolved_texts(resolved: dict):
    for s in resolved["sections"]:
        yield from (*s["paragraphs"], *s["bullets"])
    yield resolved["recommendation"]["rationale"]
    yield from resolved["recommendation"]["conditions"]
    yield from resolved["limitations"]


# ------------------------------------------------------------------ rendering
def _cell_text(cell: Any) -> str:
    return str(cell["display"]) if isinstance(cell, dict) else str(cell)


def render_markdown(content: dict) -> str:
    out = [f"# {content['title']}", "", f"*Business case report v{content['report_version']} - generated {content['generated_at']} - "
           f"currency {content['case']['currency']} - analysis {content['analysis']['id']}*", ""]
    for s in content["sections"]:
        out += [f"## {s['title']}", ""]
        out += [p + "\n" for p in s["paragraphs"]]
        out += [f"- {b}" for b in s["bullets"]] + ([""] if s["bullets"] else [])
        for t in s["tables"]:
            out += [f"**{t['title']}**", "", "| " + " | ".join(t["columns"]) + " |", "|" + "---|" * len(t["columns"])]
            out += ["| " + " | ".join(_cell_text(c).replace("|", "\\|").replace("\n", " ") for c in row) + " |" for row in t["rows"]]
            out.append("")
    out += ["---", "All financial figures are results of the deterministic financial engine or accepted model inputs; estimates imported from POC 4 or proposed by AI count only once accepted by a user."]
    return "\n".join(out) + "\n"


OFFICE_MEDIA = {"pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}

DOCX_MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def render(content: dict, fmt: str, *, session: Session | None = None, report: Report | None = None) -> tuple[bytes, str]:
    if fmt in OFFICE_MEDIA:
        if session is None or report is None:
            raise ReportFailure("render_context_missing", f"{fmt} export needs the stored analysis")
        from app.exports import context as export_context

        ctx = export_context.load(session, report)
        if fmt == "pptx":
            from app.exports.pptx_export import build_deck

            return build_deck(ctx), OFFICE_MEDIA[fmt]
        from app.exports.xlsx_export import build_workbook

        return build_workbook(ctx), OFFICE_MEDIA[fmt]
    if fmt == "docx":
        from app.exports.docx_export import build_document

        review = None
        if session is not None and report is not None:
            from app.services.review_service import review_status

            review = review_status(session, report.case_id)
        return build_document(content, final=bool(report is not None and report.status == "final"), review=review), DOCX_MEDIA
    if fmt == "json":
        return json.dumps(content, indent=2, ensure_ascii=False).encode("utf-8"), "application/json"
    if fmt == "md":
        return render_markdown(content).encode("utf-8"), "text/markdown; charset=utf-8"
    raise unprocessable("format_unavailable", f"format '{fmt}' is not available", "format")


def download(session: Session, report_id: uuid.UUID, fmt: str) -> tuple[bytes, str, str]:
    r = get_report(session, report_id)
    if r.status in ACTIVE:
        raise conflict("report_not_ready", "The report is still being generated")
    if r.status == "failed":
        raise conflict("report_failed", f"The report failed: {r.error}")
    if fmt not in (r.formats_generated or []):
        raise unprocessable("format_not_generated", f"format '{fmt}' was not generated for this report (generated: {', '.join(r.formats_generated or []) or 'none'})", "format")
    body, media = render(r.content, fmt, session=session, report=r)
    return body, media, f"business-case-report-v{r.version_no}.{fmt}"


# ------------------------------------------------------------------ generation
def _set(session_factory: sessionmaker, report_id: uuid.UUID, **values: Any) -> None:
    with session_factory() as s:
        s.execute(update(Report).where(Report.id == report_id).values(**values))
        s.commit()


def _fail(session_factory: sessionmaker, report_id: uuid.UUID, code: str, message: str) -> None:
    with session_factory() as s:
        r = s.get(Report, report_id)
        if r is None or r.status in ("draft", "final", "superseded"):
            return
        r.status, r.stage, r.error, r.finished_at = "failed", None, f"{code}: {message}"[:MAX_ERROR], _now()
        r.content, r.content_hash, r.formats_generated = None, None, None  # a failed report never exposes partial content
        case = s.get(BusinessCase, r.case_id)
        if case is not None:
            record_event(s, case, "report.failed", None, "report", r.id, after={"error_code": code})
        s.commit()


def _narrative_from_run(session_factory: sessionmaker, llm: LLMClient, settings: Settings, report_id: uuid.UUID, case_id: uuid.UUID) -> dict:
    with session_factory() as s:
        run = agent_service.create_run(s, case_id, "output_builder")
        run_id = run.id
    _set(session_factory, report_id, agent_run_id=run_id)
    run = agent_service.execute_run(session_factory, llm, settings, run_id)  # the Stage 3 Output Builder, unchanged
    if run.status != "succeeded" or not run.output:
        code, _, msg = (run.error or "failed: no output").partition(": ")
        code = {"invalid_output": "narrative_invalid_output"}.get(code, code if code.startswith("provider_") else "narrative_failed")
        raise ReportFailure(code, msg or run.error or "the Output Builder did not produce a narrative")
    return {**run.output, "agent_run_id": str(run.id), "_case_revision": run.case_revision}


def generate(session_factory: sessionmaker, llm: LLMClient | None, settings: Settings, report_id: uuid.UUID) -> None:
    """Background job: queued -> generating -> draft | failed. Never raises."""
    try:
        with session_factory() as s:
            r = s.get(Report, report_id)
            if r is None or r.status != "queued":
                return
            options = _requested_options(s, r)
            case_id, analysis_id, revision = r.case_id, r.analysis_id, r.case_revision
            r.status, r.stage, r.started_at, r.error = "generating", "narrative", _now(), None
            s.commit()

        narrative = None
        if options["include_narrative"]:
            if llm is None:
                raise ReportFailure("provider_unavailable", "no language model is available for the narrative")
            narrative = _narrative_from_run(session_factory, llm, settings, report_id, case_id)
            if narrative["analysis_id"] != str(analysis_id) or narrative["_case_revision"] != revision:
                raise ReportFailure("case_changed", "the case or analysis changed while the narrative was being written; generate the report again")

        _set(session_factory, report_id, stage="validating")
        with session_factory() as s:
            case = s.get(BusinessCase, case_id)
            report = s.get(Report, report_id)
            analysis = an.get_analysis(s, analysis_id, case_id)
            if case.revision != revision:
                raise ReportFailure("case_changed", "the case changed after the report was requested; generate the report again")
            content = build_content(s, case, analysis, narrative, report)
            problems = verify_content(s, case, analysis, narrative, content)
            if problems:
                code = "placeholder_unresolved" if any("placeholder" in p for p in problems) else "figure_untraceable"
                raise ReportFailure(code, "; ".join(problems[:5]))
            report.stage = "rendering"
            s.flush()
            for fmt in options["formats"]:
                report.content = content  # the office exporters read the stored analysis through the report
                render(content, fmt, session=s, report=report)  # fail now, not at download time
            report.content, report.content_hash, report.formats_generated = content, content_hash(content), list(options["formats"])
            report.status, report.stage, report.error, report.finished_at = "draft", None, None, _now()
            newer = report
            s.execute(update(Report).where(Report.case_id == case_id, Report.id != report_id, Report.status.in_(("draft", "final")),
                                           (Report.case_revision < newer.case_revision) | ((Report.status == "draft") & (Report.version_no < newer.version_no)))
                      .values(status="superseded"))
            record_event(s, case, "report.generated", report.generated_by, "report", report.id,
                         after={"version_no": report.version_no, "analysis_id": str(analysis_id), "content_hash": report.content_hash, "formats": options["formats"]})
            s.commit()
    except ReportFailure as exc:
        _fail(session_factory, report_id, exc.code, exc.message)
    except Exception as exc:  # noqa: BLE001 - recorded on the report, never lost
        log.error("report %s crashed: %s", report_id, type(exc).__name__)
        _fail(session_factory, report_id, "internal_error", f"unexpected {type(exc).__name__}")


# ------------------------------------------------------------------ retry / finalise / sweep
def retry_report(session: Session, report_id: uuid.UUID, *, actor: str | None) -> Report:
    r = get_report(session, report_id)
    case = lock_case(session, r.case_id)
    session.refresh(r)
    if r.status != "failed":
        raise conflict("report_not_failed", f"Only a failed report can be retried (status is {r.status})")
    analysis = _prereqs(session, case, "retry the report")
    if session.execute(select(Report.id).where(Report.case_id == r.case_id, Report.status.in_(ACTIVE))).first():
        raise conflict("report_in_progress", "A report is already being generated for this case")
    # the case may have changed since the failure: the retry reports on the current analysis and revision, keeping the same version number
    r.status, r.stage, r.error, r.started_at, r.finished_at = "queued", None, None, None, None
    r.analysis_id, r.case_revision, r.agent_run_id = analysis.id, case.revision, None
    record_event(session, case, "report.retried", actor, "report", r.id, after={"version_no": r.version_no})
    opts = _requested_options(session, r)
    record_event(session, case, "report.requested", actor, "report", r.id, after={"version_no": r.version_no, **opts})
    session.commit()
    session.refresh(r)
    return r


def finalize_report(session: Session, report_id: uuid.UUID, *, actor: str | None) -> Report:
    r = get_report(session, report_id)
    case = lock_case(session, r.case_id)
    session.refresh(r)
    if r.status != "draft":
        raise conflict("report_not_draft", f"Only a draft report can be finalised (status is {r.status})")
    if case.status != "approved":
        raise conflict("approval_required", f"A report can only be finalised for an approved case (case status is {case.status})")
    if r.case_revision != case.revision:
        raise conflict("stale_report", "The case changed after this report was generated; generate a new report")
    current = an.current_analysis(session, case.id)
    if current is None or current.id != r.analysis_id:
        raise conflict("stale_analysis", "The report is not based on the current analysis; generate a new report")
    r.status = "final"
    record_event(session, case, "report.finalised", actor, "report", r.id, after={"version_no": r.version_no, "content_hash": r.content_hash})
    session.commit()
    session.refresh(r)
    return r


def sweep_interrupted(session_factory: sessionmaker) -> int:
    """Startup safety (api-design.md section 10): reports left queued/generating by a previous process are marked failed."""
    with session_factory() as s:
        n = s.execute(update(Report).where(Report.status.in_(ACTIVE)).values(
            status="failed", stage=None, error="interrupted: the server restarted while the report was being generated", finished_at=_now())).rowcount
        s.commit()
    return n or 0
