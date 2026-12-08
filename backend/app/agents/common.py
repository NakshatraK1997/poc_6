"""Semantic checks shared by the agents. Pure functions: (agent output, input snapshot) -> list of problems.

The problem texts are fed back to the model on the one allowed retry, so they say what to fix.
"""
from __future__ import annotations

from typing import Any

ALLOWED_REF_TYPES = ("case_input", "user_note", "import_item", "document", "reference")


def catalog_ids(snapshot: dict) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for entry in snapshot.get("source_catalog", []):
        out.setdefault(entry["type"], set()).add(str(entry["id"]))
    return out


def check_source_refs(refs: list, snapshot: dict, path: str) -> list[str]:
    """An agent cannot cite what it was not given (agent-design.md section 1 rule 4)."""
    catalog = catalog_ids(snapshot)
    issues = []
    for i, ref in enumerate(refs):
        where = f"{path}.source_refs[{i}]"
        if ref.type not in ALLOWED_REF_TYPES:
            issues.append(f"{where}: type '{ref.type}' cannot be cited by an agent; use one of {', '.join(ALLOWED_REF_TYPES)}")
        elif ref.id is None or str(ref.id) not in catalog.get(ref.type, set()):
            issues.append(f"{where}: {ref.type} '{ref.id}' is not in source_catalog")
    return issues


def check_evidence(item: Any, snapshot: dict, path: str) -> list[str]:
    issues = check_source_refs(item.source_refs, snapshot, path)
    if item.evidence_type == "document_supported" and not item.source_refs:
        issues.append(f"{path}: document_supported evidence needs at least one source_refs entry")
    if item.evidence_type == "user_provided" and not item.source_refs:
        issues.append(f"{path}: user_provided evidence must cite the case_input or user_note the user gave; otherwise use ai_inferred")
    return issues


def check_traceability(item: Any, snapshot: dict, path: str) -> list[str]:
    """Every proposed cost or benefit needs source (or an explicit ai_inferred flag), assumptions (rationale), confidence and an estimation range.

    A library row that nobody has verified cannot support high confidence.
    """
    issues = []
    if item.uncertainty_low_rate is None or item.uncertainty_high_rate is None:
        issues.append(f"{path}: an estimation range is required: set uncertainty_low_rate and uncertainty_high_rate "
                      "(multipliers of the base value, 0 < low <= 1 <= high <= 5)")
    index = {str(r["id"]): r for r in snapshot.get("reference_data", [])}
    for ref in item.source_refs:
        entry = index.get(str(ref.id)) if ref.type == "reference" else None
        if entry and entry["verification_status"] != "verified" and item.confidence == "high":
            issues.append(f"{path}: reference '{entry['name']}' is unverified, so confidence cannot be high")
    if item.evidence_type == "ai_inferred" and item.confidence == "high":
        issues.append(f"{path}: an ai_inferred value cannot have high confidence")
    return issues


def row_values(item: Any, fields) -> dict[str, Any]:
    values = {f: getattr(item, f) for f in fields}
    values["source_refs"] = [r.model_dump(exclude_none=True) for r in item.source_refs]
    return values
