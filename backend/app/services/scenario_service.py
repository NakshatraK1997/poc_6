"""Standard scenarios of a case and their adjustments (financial-model.md section 7).

Stage 2 creates the three default scenarios with every new case and can replace a scenario's adjustments with
full bounds and same-case checks. There is deliberately no scenario HTTP endpoint yet (analysis stage).
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.errors import not_found, unprocessable
from app.finance.types import Adjustment, ScenarioSpec
from app.finance.validation import check_adjustments
from app.models import enums as E
from app.models.orm import BenefitItem, BusinessCase, CostItem, Scenario, ScenarioAdjustment
from app.services import integrity

# Proposed default factors, editable per case. [NEED: finance owner sign-off, OQ-5] (financial-model.md section 7)
DEFAULT_SCENARIOS: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] = (
    ("worst", "Worst", (("benefit_multiplier", "0.6"), ("cost_multiplier", "1.2"), ("delay_months", "2"))),
    ("expected", "Expected", ()),
    ("best", "Best", (("benefit_multiplier", "1.2"), ("cost_multiplier", "0.9"))),
)
DEFAULT_RATIONALE = "Default factor proposed in financial-model.md section 7; pending finance owner sign-off (OQ-5)."


def create_default_scenarios(session: Session, case: BusinessCase) -> list[Scenario]:
    created = []
    for kind, name, adjustments in DEFAULT_SCENARIOS:
        scenario = Scenario(case_id=case.id, kind=kind, name=name, source_type="user", status="accepted", source_refs=[],
                            user_edited=False, rationale=DEFAULT_RATIONALE if adjustments else None)
        session.add(scenario)
        session.flush()
        for parameter, value in adjustments:
            session.add(ScenarioAdjustment(scenario_id=scenario.id, target_type="global", parameter=parameter, value=Decimal(value),
                                           rationale=DEFAULT_RATIONALE, source_refs=[]))
        created.append(scenario)
    session.flush()
    return created


def list_scenarios(session: Session, case_id: uuid.UUID) -> list[dict[str, Any]]:
    scenarios = session.execute(select(Scenario).where(Scenario.case_id == case_id)
                                .order_by(Scenario.created_at, Scenario.id)).scalars().all()
    out = []
    for s in scenarios:
        adjustments = session.execute(select(ScenarioAdjustment).where(ScenarioAdjustment.scenario_id == s.id)
                                      .order_by(ScenarioAdjustment.parameter, ScenarioAdjustment.id)).scalars().all()
        out.append({"scenario": s, "adjustments": adjustments})
    return out


def replace_adjustments(session: Session, case_id: uuid.UUID, scenario_id: uuid.UUID, adjustments: list[dict[str, Any]]) -> list[ScenarioAdjustment]:
    """Replace a scenario's adjustments. Validates enumerations, bounds (multipliers 0 < v <= 5, months 0..24), target shape,
    that the expected scenario stays unadjusted, and that item targets belong to the same case."""
    scenario = session.execute(select(Scenario).where(Scenario.id == scenario_id, Scenario.case_id == case_id)).scalar_one_or_none()
    if scenario is None:
        raise not_found("Scenario")
    if scenario.kind == "expected" and adjustments:
        raise unprocessable("scenario.expected_adjusted", "the expected scenario cannot have adjustments", "adjustments")
    for i, a in enumerate(adjustments):
        if a.get("target_type") not in E.ADJUSTMENT_TARGET_TYPES:
            raise unprocessable("enum.invalid", "unknown target_type", f"adjustments[{i}].target_type")
        if a.get("parameter") not in E.ADJUSTMENT_PARAMETERS:
            raise unprocessable("enum.invalid", "unknown parameter", f"adjustments[{i}].parameter")
    integrity.assert_adjustment_targets_in_case(session, case_id, adjustments)

    cost_ids = {str(x) for x in session.execute(select(CostItem.id).where(CostItem.case_id == case_id)).scalars()}
    benefit_ids = {str(x) for x in session.execute(select(BenefitItem.id).where(BenefitItem.case_id == case_id)).scalars()}
    spec = ScenarioSpec(scenario.kind, scenario.name, tuple(
        Adjustment(a["target_type"], a["parameter"], Decimal(str(a["value"])),
                   str(a["target_id"]) if a.get("target_id") else None, a.get("target_key")) for a in adjustments))
    issues = [i for i in check_adjustments(spec, cost_ids, benefit_ids, "scenario")]
    if issues:
        first = issues[0]
        raise unprocessable(first.code, first.message, first.path)

    session.execute(delete(ScenarioAdjustment).where(ScenarioAdjustment.scenario_id == scenario_id))
    rows = [ScenarioAdjustment(scenario_id=scenario_id, target_type=a["target_type"], target_id=a.get("target_id"), target_key=a.get("target_key"),
                               parameter=a["parameter"], value=Decimal(str(a["value"])), rationale=a.get("rationale"), source_refs=[])
            for a in adjustments]
    session.add_all(rows)
    session.flush()
    return rows

