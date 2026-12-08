"""Analysis scope rules (financial-model.md 9.1).

empty        -> analysis rejected (422 model.empty)
cost_only    -> preliminary analysis allowed with warning benefit.none; approval, final reports,
                Risk agent and Output Builder blocked (409 scope_incomplete)
benefit_only -> preliminary analysis allowed with warning cost.none; same blocks
combined     -> complete workflow
"""
from __future__ import annotations

from collections.abc import Iterable

from app.finance.types import BenefitItem, CostItem

EMPTY, COST_ONLY, BENEFIT_ONLY, COMBINED = "empty", "cost_only", "benefit_only", "combined"


class FinanceError(Exception):
    code = "finance_error"
    http_status = 422


class ModelEmptyError(FinanceError):
    code = "model.empty"
    http_status = 422

    def __init__(self) -> None:
        super().__init__("No accepted cost or benefit items: nothing to analyse")


class ScopeIncompleteError(FinanceError):
    code = "scope_incomplete"
    http_status = 409

    def __init__(self, scope: str, action: str) -> None:
        self.scope = scope
        missing = "benefits" if scope == COST_ONLY else "costs"
        super().__init__(f"Cannot {action}: the analysis is {scope} (no {missing} modelled); both costs and benefits are required")


def classify(cost_items: Iterable[CostItem], benefit_items: Iterable[BenefitItem]) -> str:
    """Cost present = any accepted cost. Benefit present = any accepted benefit counted in ROI
    (capacity-only benefits do not count)."""
    has_cost = any(True for _ in cost_items)
    has_benefit = any(b.include_in_roi for b in benefit_items)
    if has_cost and has_benefit:
        return COMBINED
    if has_cost:
        return COST_ONLY
    if has_benefit:
        return BENEFIT_ONLY
    return EMPTY


def ensure_analysable(scope: str) -> None:
    if scope == EMPTY:
        raise ModelEmptyError()


def ensure_complete(scope: str, action: str) -> None:
    """Gate for approval, final reports, the Risk agent and the Output Builder."""
    ensure_analysable(scope)
    if scope != COMBINED:
        raise ScopeIncompleteError(scope, action)
