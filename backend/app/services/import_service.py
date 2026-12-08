"""POC 4 import: preview, snapshot, per-item review, apply, trace (api-design.md section 5, database-design.md section 6).

Principles (each is covered by tests):
  * POC 4 is only read. Its data is copied into `poc_imports.snapshot`; later POC 4 changes never alter a saved import.
  * POC 4 numbers are AI estimates, never confirmed savings: scenario percentages become *proposed* assumptions that say so,
    opportunities become *proposed* benefits WITHOUT amounts (POC 4 'expected_benefit' is qualitative text), and POC 4's own
    monthly_cost_saved is kept as context only and never reaches a model row.
  * Nothing reaches the case model until the user accepts an item and applies the import. Every created row carries
    source_type='import', import_item_id and a source_refs entry, so the origin is traceable (trace endpoint).
  * Applying never overwrites or deletes an existing row; a clashing input key is skipped and reported.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.adapters.poc4 import P4Snapshot, Poc4Client
from app.errors import ApiError, conflict, not_found, unprocessable
from app.models import enums as E
from app.models.orm import Risk
from app.services import integrity, item_service
from app.services.common import bump, jsonable, lock_case, record_event, require_editable, require_revision
from app.services.item_service import KINDS

INCLUDE_ALL = ("process", "bottlenecks", "opportunities", "simulation")
TARGET_PATHS = {"case_input": "inputs", "benefit_item": "benefit-items", "assumption": "assumptions"}
TARGET_ENTITY = {"case_input": "case_input", "benefit_item": "benefit_item", "assumption": "assumption", "risk": "risk"}
AI_LABEL = "POC 4 AI-generated estimate - not a confirmed saving"


def _hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _j(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _num(value: float | None) -> str | None:
    return None if value is None else format(Decimal(str(value)).normalize(), "f")


def _clip(value: str | None, n: int) -> str | None:
    return None if value is None else value[:n]


# ------------------------------------------------------------------ mapping (pure)
def _item(entity: str, entity_id: str | None, path: str, target: str, original: Any, mapped: dict, *, ai: bool = False,
          status: str = "ok", messages: list[str] | None = None) -> dict[str, Any]:
    return {"entity_type": entity, "source_entity_id": entity_id, "source_path": path, "target_kind": target, "original_value": original,
            "mapped_value": mapped, "current_value": mapped, "user_edited": False, "decision": "pending",
            "validation_status": status, "validation_messages": messages or [], "is_ai_estimate": ai}


def build_items(snap: P4Snapshot, include: tuple[str, ...] = INCLUDE_ALL) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Canonical import items and warnings from a POC 4 snapshot. Pure: no database, no arithmetic on money."""
    items: list[dict[str, Any]] = []
    warnings: list[dict[str, str]] = []
    raw = snap.raw

    if "process" in include:
        for i, step in enumerate(snap.analysis.process.steps):
            lines = [f"Step: {step.name}"]
            if step.role:
                lines.append(f"Role: {step.role}")
            if step.duration:
                lines.append(f"Stated duration (free text from the SOP, not converted): {step.duration}")
            if step.description:
                lines.append(step.description)
            items.append(_item("process_step", step.id, f"process.steps[{i}]", "case_input", raw["analysis"]["process"]["steps"][i],
                               {"category": "process", "key": f"process_step_{i + 1:02d}", "label": _clip(step.name, 200) or step.id,
                                "value_text": _clip("\n".join(lines), 4000), "unit": None, "notes": None}))

    if "bottlenecks" in include:
        if snap.findings is None:
            warnings.append({"code": "stage3_missing", "message": "POC 4 has no bottleneck analysis (Stage 3) for this analysis"})
        for i, f in enumerate(snap.findings or []):
            level = f.severity if f.severity in E.IMPACT_LEVELS else None
            desc = f.description + (f"\nImpact: {f.impact}" if f.impact else "") + (f"\nEvidence: {f.evidence}" if f.evidence else "")
            items.append(_item("bottleneck", f.id, f"bottlenecks.findings[{i}]", "risk", f.model_dump(mode="json"),
                               {"title": _clip(f.title, 200), "description": _clip(desc, 4000), "category": "other", "likelihood": None,
                                "impact": level, "mitigation": None}, ai=f.evidence_type == "ai_inferred"))

    if "opportunities" in include:
        accepted = [(i, o) for i, o in enumerate(snap.opportunities or []) if o.status == "accepted"]
        if snap.opportunities is not None and not accepted:
            warnings.append({"code": "no_accepted_opportunities", "message": "No POC 4 opportunity is accepted; only accepted ones are imported"})
        elif snap.opportunities is None and snap.findings is not None:
            warnings.append({"code": "stage3_missing", "message": "POC 4 has no recommendations (Stage 3) for this analysis"})
        for i, o in accepted:
            rationale = o.description + (f"\nPOC 4 qualitative expected benefit (text only, not a quantified saving): {o.expected_benefit}" if o.expected_benefit else "")
            items.append(_item("opportunity", o.id, f"opportunities.opportunities[{i}]", "benefit_item", o.model_dump(mode="json"),
                               {"name": _clip(o.title, 200), "benefit_type": "other", "calc_method": "time_x_rate", "rationale": _clip(rationale, 4000),
                                "evidence_type": "ai_inferred", "confidence": None}, ai=True))

    if "simulation" in include:
        sim = snap.simulation
        if sim is None:
            warnings.append({"code": "simulation_missing", "message": "POC 4 has no simulation (Stage 4) for this analysis"})
        else:
            inputs = [("monthly_volume", "monthly_volume", "volume", "cases/month", "Monthly volume (from POC 4 simulation inputs)", sim.inputs.monthly_volume),
                      ("time_minutes_per_case", "minutes_per_case", "process", "minutes/case", "Minutes per case (from POC 4 simulation inputs)", sim.inputs.time_minutes_per_case),
                      ("effort_minutes_per_case", "effort_minutes_per_case", "process", "minutes/case", "Effort minutes per case (from POC 4 simulation inputs)", sim.inputs.effort_minutes_per_case),
                      ("labour_cost_per_hour", "loaded_hourly_rate", "current_cost", "per hour", "Labour cost per hour (from POC 4 simulation inputs)", sim.inputs.labour_cost_per_hour)]
            for src, key, category, unit, lab, value in inputs:
                if value is not None:
                    items.append(_item("simulation_input", src, f"simulation.inputs.{src}", "case_input", {src: value},
                                       {"category": category, "key": key, "label": lab, "value_numeric": _num(value), "value_text": None, "unit": unit, "notes": None}))
            if sim.inputs.monthly_volume is None:
                warnings.append({"code": "no_volume_inputs", "message": "POC 4 gave no monthly volume; benefit amounts need a volume entered in POC 6"})
            for i, sc in enumerate(sim.scenarios):
                msgs, status = [], "ok"
                for fld in ("time_reduction_pct", "effort_reduction_pct"):
                    v = getattr(sc, fld)
                    if v is not None and not (0 <= v <= 100):
                        status = "error"
                        msgs.append(f"{fld} must be between 0 and 100 (got {v})")
                parts = [f"{AI_LABEL}. POC 4 '{sc.scenario}' scenario"]
                if sc.time_reduction_pct is not None:
                    parts.append(f"assumes a {_num(sc.time_reduction_pct)}% reduction in process time per case")
                if sc.effort_reduction_pct is not None:
                    parts.append(f"and a {_num(sc.effort_reduction_pct)}% reduction in effort per case")
                statement = " ".join(parts) + "." + (f" {sc.summary}" if sc.summary else "") + (f" Confidence: {sc.confidence}." if sc.confidence else "")
                base = f"simulation.scenarios[{i}]"
                items.append(_item("simulation_scenario", sc.scenario, base, "assumption", sc.model_dump(mode="json"),
                                   {"statement": _clip(statement, 4000), "category": "benefit", "impact_level": None}, ai=True, status=status, messages=msgs))
                if sc.savings and sc.savings.monthly_cost_saved is not None:
                    items.append(_item("simulation_scenario", sc.scenario, f"{base}.savings.monthly_cost_saved", "context_only",
                                       {"monthly_cost_saved": sc.savings.monthly_cost_saved},
                                       {"label": f"POC 4 '{sc.scenario}' monthly cost saved (estimate, shown for reference only)",
                                        "monthly_cost_saved": _num(sc.savings.monthly_cost_saved)}, ai=True))
            if snap.stale:
                warnings.append({"code": "stale", "message": "POC 4 marks its simulation as stale: recommendations changed after it was produced"})
            if any(x["is_ai_estimate"] for x in items):
                warnings.append({"code": "ai_estimates", "message": f"{AI_LABEL}; imported estimates stay proposals until you accept them"})
    if "ai_estimates" not in {w["code"] for w in warnings} and any(x["is_ai_estimate"] for x in items):
        warnings.append({"code": "ai_estimates", "message": f"{AI_LABEL}; imported estimates stay proposals until you accept them"})
    return items, warnings


# ------------------------------------------------------------------ validation of one item (uses the normal row rules)
def _validate_risk(value: dict) -> list[dict]:
    out = []
    t = (value.get("title") or "").strip()
    if not t or len(t) > 200:
        out.append({"severity": "error", "code": "value.invalid", "path": "title", "message": "title must be 1-200 characters"})
    if not (value.get("description") or "").strip():
        out.append({"severity": "error", "code": "value.invalid", "path": "description", "message": "description is required"})
    for f in ("likelihood", "impact"):
        if value.get(f) is not None and value[f] not in E.IMPACT_LEVELS:
            out.append({"severity": "error", "code": "enum.invalid", "path": f, "message": f"{f} must be low, medium or high"})
    return out


def validate_item(session: Session, case_id: uuid.UUID, item: dict[str, Any]) -> tuple[str, list[str]]:
    """('ok'|'warning'|'error', messages) for the item's current value. Rules are those of the normal item API."""
    status, messages = "ok", []
    target, value = item["target_kind"], item["current_value"]
    issues: list[dict] = []
    if target in TARGET_PATHS:
        kind = KINDS[TARGET_PATHS[target]]
        try:
            item_service.validate_row(kind, dict(value), "proposed")
        except ApiError as exc:
            issues = exc.issues or [{"message": exc.message, "path": ""}]
        if not issues and target == "case_input":
            clash = session.execute(text("select 1 from poc6.case_inputs where case_id = :c and key = :k and status <> 'rejected'"),
                                    {"c": case_id, "k": value.get("key")}).scalar()
            if clash:
                status = "warning" if status == "ok" else status
                messages.append(f"An input with key '{value.get('key')}' already exists in this case: this item will be skipped on apply")
    elif target == "risk":
        issues = _validate_risk(value)
    for i in issues:
        status = "error"
        messages.append(f"{i.get('path') or 'value'}: {i.get('message')}")
    return status, messages


def _check_scenario_ranges(item: dict) -> tuple[str, list[str]]:
    """Range checks that are part of the mapping (percentages 0-100) and must survive re-validation after an edit."""
    if item["entity_type"] != "simulation_scenario" or item["target_kind"] != "assumption":
        return "ok", []
    msgs = []
    orig = item["original_value"]
    for fld in ("time_reduction_pct", "effort_reduction_pct"):
        v = orig.get(fld)
        if v is not None and not (0 <= v <= 100):
            msgs.append(f"{fld} must be between 0 and 100 (got {v}); fix it in POC 4 and refresh, or reject this item")
    return ("error" if msgs else "ok"), msgs


def full_validate(session: Session, case_id: uuid.UUID, item: dict[str, Any]) -> tuple[str, list[str]]:
    status, messages = validate_item(session, case_id, item)
    s2, m2 = _check_scenario_ranges(item)
    order = {"ok": 0, "warning": 1, "error": 2}
    return (status if order[status] >= order[s2] else s2), messages + m2


# ------------------------------------------------------------------ preview / save
def _normalise_include(include: list[str] | None) -> tuple[str, ...]:
    inc = tuple(include) if include else INCLUDE_ALL
    bad = [i for i in inc if i not in INCLUDE_ALL]
    if bad:
        raise unprocessable("include.unknown", f"unknown include: {', '.join(bad)}", "include")
    return inc


def preview(client: Poc4Client, analysis_id: str, include: list[str] | None = None) -> dict[str, Any]:
    """Nothing is saved."""
    snap = client.fetch(analysis_id)
    items, warnings = build_items(snap, _normalise_include(include))
    return {"source_system": "poc4", "analysis_id": analysis_id, "document_id": snap.analysis.document_id, "source_version": snap.source_version,
            "source_stale": snap.stale, "process": {"title": snap.analysis.process.title, "summary": snap.analysis.process.summary},
            "items": [{k: v for k, v in it.items() if not k.startswith("_")} for it in items], "warnings": warnings}


def _item_row(r: Any) -> dict[str, Any]:
    d = dict(r._mapping)
    return jsonable(d)


_ITEM_COLS = ("id, import_id, entity_type, source_entity_id, source_path, target_kind, target_id, original_value, mapped_value, current_value, "
              "user_edited, decision, validation_status, validation_messages, is_ai_estimate, created_at, updated_at")
_IMPORT_COLS = ("id, case_id, source_system, source_ref, source_version, source_stale, snapshot_hash, status, validation_report, "
                "supersedes_import_id, imported_by, created_at, applied_at")


def save_import(session: Session, client: Poc4Client, case_id: uuid.UUID, *, source_system: str, source_ref: dict, include: list[str] | None,
                expected_revision: int | None, actor: str | None) -> dict[str, Any]:
    if source_system != "poc4":
        raise unprocessable("source.unsupported", "only source_system 'poc4' is supported", "source_system")
    analysis_id = str(source_ref.get("analysis_id") or "").strip()
    if not analysis_id:
        raise unprocessable("field.required", "source_ref.analysis_id is required", "source_ref.analysis_id")
    inc = _normalise_include(include)
    snap = client.fetch(analysis_id)  # outside any lock: a slow POC 4 must not hold the case row
    case = lock_case(session, case_id)
    if expected_revision is not None:
        require_revision(case, expected_revision)
    require_editable(case)
    items, warnings = build_items(snap, inc)
    import_id = uuid.uuid4()
    summary = {"ok": 0, "warning": 0, "error": 0}
    stored: list[dict] = []
    for it in items:
        it["validation_status"], it["validation_messages"] = full_validate(session, case_id, it)
        summary[it["validation_status"]] += 1
        stored.append(it)
    report = {"summary": summary, "warnings": warnings}
    session.execute(text(
        "insert into poc6.poc_imports (id, case_id, source_system, source_ref, source_version, source_stale, snapshot, snapshot_hash, status, "
        "validation_report, imported_by) values (:id, :c, 'poc4', cast(:ref as jsonb), :ver, :stale, cast(:snap as jsonb), :h, 'imported', "
        "cast(:rep as jsonb), :actor)"),
        {"id": import_id, "c": case_id, "ref": _j({"analysis_id": analysis_id, "document_id": snap.analysis.document_id, "include": list(inc)}),
         "ver": snap.source_version, "stale": snap.stale, "snap": _j(snap.raw), "h": _hash(snap.raw), "rep": _j(report), "actor": actor})
    for it in stored:
        session.execute(text(
            "insert into poc6.poc_import_items (import_id, entity_type, source_entity_id, source_path, target_kind, original_value, mapped_value, "
            "current_value, validation_status, validation_messages, is_ai_estimate, created_at) values (:i, :e, :sid, :sp, :tk, cast(:o as jsonb), "
            "cast(:m as jsonb), cast(:cv as jsonb), :vs, cast(:vm as jsonb), :ai, clock_timestamp())"),
            {"i": import_id, "e": it["entity_type"], "sid": it["source_entity_id"], "sp": it["source_path"], "tk": it["target_kind"],
             "o": _j(it["original_value"]), "m": _j(it["mapped_value"]), "cv": _j(it["current_value"]), "vs": it["validation_status"],
             "vm": _j(it["validation_messages"]), "ai": it["is_ai_estimate"]})
    record_event(session, case, "import.saved", actor, "poc_import", import_id,
                 after={"source_system": "poc4", "analysis_id": analysis_id, "items": len(stored), "validation": summary})
    session.commit()
    return get_import(session, case_id, import_id)


# ------------------------------------------------------------------ reads
def _load_import(session: Session, case_id: uuid.UUID, import_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(text(f"select {_IMPORT_COLS} from poc6.poc_imports where id = :i and case_id = :c"), {"i": import_id, "c": case_id}).first()
    if row is None:
        raise not_found("Import")
    return _item_row(row)


def _items(session: Session, import_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.execute(text(f"select {_ITEM_COLS} from poc6.poc_import_items where import_id = :i order by created_at, id"), {"i": import_id}).all()
    return [_item_row(r) for r in rows]


def get_import(session: Session, case_id: uuid.UUID, import_id: uuid.UUID) -> dict[str, Any]:
    imp = _load_import(session, case_id, import_id)
    items = _items(session, import_id)
    imp["items"] = items
    imp["counts"] = {"items": len(items), "accepted": sum(i["decision"] == "accepted" for i in items),
                     "rejected": sum(i["decision"] == "rejected" for i in items), "pending": sum(i["decision"] == "pending" for i in items),
                     "errors": sum(i["validation_status"] == "error" for i in items)}
    return imp


def list_imports(session: Session, case_id: uuid.UUID) -> list[dict[str, Any]]:
    from app.services.common import get_case

    get_case(session, case_id)
    rows = session.execute(text(f"select {_IMPORT_COLS} from poc6.poc_imports where case_id = :c order by created_at desc, id"), {"c": case_id}).all()
    out = []
    for r in rows:
        imp = _item_row(r)
        n = session.execute(text("select count(*) from poc6.poc_import_items where import_id = :i"), {"i": imp["id"]}).scalar_one()
        imp["item_count"] = n
        out.append(imp)
    return out


# ------------------------------------------------------------------ review (accept / reject / edit)
def review_item(session: Session, case_id: uuid.UUID, import_id: uuid.UUID, item_id: uuid.UUID, *, current_value: dict | None,
                decision: str | None, actor: str | None) -> dict[str, Any]:
    case = lock_case(session, case_id)
    require_editable(case)
    imp = _load_import(session, case_id, import_id)
    if imp["status"] != "imported":
        raise conflict("import_not_open", f"The import is {imp['status']} and can no longer be reviewed")
    row = session.execute(text(f"select {_ITEM_COLS} from poc6.poc_import_items where id = :i and import_id = :imp for update"),
                          {"i": item_id, "imp": import_id}).first()
    if row is None:
        raise not_found("Import item")
    item = _item_row(row)
    if current_value is None and decision is None:
        raise unprocessable("field.required", "send current_value and/or decision", "decision")
    if current_value is not None:
        if item["target_kind"] == "context_only":
            raise unprocessable("item.read_only", "context-only items cannot be edited", "current_value")
        unknown = sorted(set(current_value) - set(item["mapped_value"]))
        if unknown:
            raise unprocessable("field.unknown", f"cannot edit: {', '.join(unknown)}", "current_value")
        merged = {**item["current_value"], **current_value}
        if merged != item["current_value"]:
            item["current_value"], item["user_edited"] = merged, True
    if decision is not None:
        item["decision"] = decision
    item["validation_status"], item["validation_messages"] = full_validate(session, case_id, item)
    # Accepting an item that has errors is allowed (the user can fix it next); apply refuses until it is fixed or rejected.
    session.execute(text("update poc6.poc_import_items set current_value = cast(:cv as jsonb), user_edited = :ue, decision = :d, "
                         "validation_status = :vs, validation_messages = cast(:vm as jsonb) where id = :i"),
                    {"cv": _j(item["current_value"]), "ue": item["user_edited"], "d": item["decision"], "vs": item["validation_status"],
                     "vm": _j(item["validation_messages"]), "i": item_id})
    record_event(session, case, "import.item_reviewed", actor, "poc_import_item", item_id,
                 after={"decision": item["decision"], "user_edited": item["user_edited"], "validation_status": item["validation_status"]})
    session.commit()
    return _item_row(session.execute(text(f"select {_ITEM_COLS} from poc6.poc_import_items where id = :i"), {"i": item_id}).first())


# ------------------------------------------------------------------ apply
def _refs(item: dict[str, Any]) -> list[dict]:
    return [{"type": "import_item", "id": item["id"], "system": "poc4", "path": item["source_path"], "label": f"POC 4 {item['entity_type'].replace('_', ' ')}"}]


def apply_import(session: Session, case_id: uuid.UUID, import_id: uuid.UUID, *, expected_revision: int, actor: str | None) -> dict[str, Any]:
    case = lock_case(session, case_id)
    require_revision(case, expected_revision)
    require_editable(case)
    imp = _load_import(session, case_id, import_id)
    if imp["status"] != "imported":
        raise conflict("import_not_open", f"The import is already {imp['status']}")
    items = [i for i in _items(session, import_id) if i["decision"] == "accepted"]
    if not items:
        raise conflict("nothing_accepted", "Accept at least one import item before applying")
    bad = [i for i in items if i["validation_status"] == "error"]
    if bad:
        raise ApiError(409, "import_has_errors", f"{len(bad)} accepted item(s) have errors: fix or reject them first",
                       [{"severity": "error", "code": "import.item_error", "path": i["source_path"], "message": "; ".join(i["validation_messages"])} for i in bad])
    created = {"case_inputs": 0, "benefit_items": 0, "assumptions": 0, "risks": 0}
    skipped: list[dict[str, str]] = []
    rows: list[dict[str, str]] = []
    for it in items:
        target, value = it["target_kind"], it["current_value"]
        if target == "context_only":
            skipped.append({"item_id": it["id"], "reason": "context_only", "message": "kept for reference; never becomes a model value"})
            continue
        # Items that are AI estimates (or derived from POC 4 recommendations) stay proposals; plain facts the user accepted are accepted.
        status = "proposed" if it["is_ai_estimate"] else "accepted"
        if target == "risk":
            err = _validate_risk(value)
            if err:
                raise ApiError(409, "import_has_errors", "an accepted risk is invalid", err)
            row = Risk(case_id=case_id, title=value["title"], description=value["description"], category=value.get("category"),
                       likelihood=value.get("likelihood"), impact=value.get("impact"), mitigation=value.get("mitigation"), source_type="import",
                       status="proposed", import_item_id=uuid.UUID(it["id"]), source_refs=_refs(it), user_edited=it["user_edited"])
            session.add(row)
            session.flush()
            created["risks"] += 1
            rows.append({"item_id": it["id"], "target_kind": "risk", "target_id": str(row.id)})
            session.execute(text("update poc6.poc_import_items set target_id = :t where id = :i"), {"t": row.id, "i": it["id"]})
            continue
        kind = KINDS[TARGET_PATHS[target]]
        if target == "case_input":
            clash = session.execute(text("select 1 from poc6.case_inputs where case_id = :c and key = :k and status <> 'rejected'"),
                                    {"c": case_id, "k": value["key"]}).scalar()
            if clash:
                skipped.append({"item_id": it["id"], "reason": "input.duplicate_key", "message": f"an input with key '{value['key']}' already exists"})
                continue
        data = {**value, "source_refs": _refs(it)}
        values = item_service.validate_row(kind, data, status)
        if item_service._count(session, kind, case_id) >= kind.max_count:
            raise unprocessable("limit.exceeded", f"at most {kind.max_count} {kind.path} per case", kind.path)
        integrity.check_row(session, case_id, kind.path, values, import_item_id=uuid.UUID(it["id"]))
        row = kind.model(case_id=case_id, **values, source_type="import", status=status, import_item_id=uuid.UUID(it["id"]), user_edited=it["user_edited"])
        session.add(row)
        session.flush()
        created[{"case_input": "case_inputs", "benefit_item": "benefit_items", "assumption": "assumptions"}[target]] += 1
        rows.append({"item_id": it["id"], "target_kind": target, "target_id": str(row.id), "status": status})
        session.execute(text("update poc6.poc_import_items set target_id = :t where id = :i"), {"t": row.id, "i": it["id"]})
    session.execute(text("update poc6.poc_imports set status = 'applied', applied_at = now() where id = :i"), {"i": import_id})
    bump(session, case, actor)
    record_event(session, case, "import.applied", actor, "poc_import", import_id, after={"created": created, "skipped": len(skipped)})
    session.commit()
    return {"import_id": str(import_id), "created": created, "rows": rows, "skipped": skipped, "revision": case.revision}


# ------------------------------------------------------------------ trace
def trace(session: Session, case_id: uuid.UUID, import_id: uuid.UUID, target_type: str, target_id: uuid.UUID) -> dict[str, Any]:
    imp = _load_import(session, case_id, import_id)
    if target_type not in TARGET_ENTITY:
        raise unprocessable("value.invalid", "target_type must be case_input, benefit_item, assumption or risk", "target_type")
    row = session.execute(text(f"select {_ITEM_COLS} from poc6.poc_import_items where import_id = :i and target_kind = :k and target_id = :t"),
                          {"i": import_id, "k": target_type, "t": target_id}).first()
    if row is None:
        raise not_found("Import trace")
    item = _item_row(row)
    return {"import_id": imp["id"], "source_system": imp["source_system"], "source_ref": imp["source_ref"], "source_version": imp["source_version"],
            "snapshot_hash": imp["snapshot_hash"], "item": item, "source_path": item["source_path"], "source_entity_id": item["source_entity_id"],
            "original_value": item["original_value"], "is_ai_estimate": item["is_ai_estimate"]}
