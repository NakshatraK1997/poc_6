"""Validation before calculation (financial-model.md 9.2 and 9.3).

Errors block the analysis (422 validation_failed); warnings never do.
"""
from __future__ import annotations

import re
from dataclasses import fields, is_dataclass
from decimal import Decimal

from app.finance.scope import FinanceError
from app.finance.types import BenefitItem, CostItem, EngineInput, Issue

D = Decimal
MONEY_MAX = D("1000000000000")
UNIT_MAX = D("1000000000")
QTY_SAVED_MAX = D("1000000")
MULT_MAX = D(5)
MAX_COSTS, MAX_BENEFITS, MAX_INPUTS, MAX_SCENARIOS, MAX_ADJUSTMENTS = 200, 200, 500, 20, 50
PER_MONTH_UNIT = re.compile(r"(/|\bper\s+)\s*month\s*$", re.IGNORECASE)

COST_TYPES = {"one_time", "recurring"}
COST_METHODS = {"fixed", "volume_x_unit"}
FREQUENCIES = {"monthly", "quarterly", "annual"}
CALC_METHODS = {"time_x_rate", "unit_saving", "fixed_monthly"}
MULTIPLIERS = {"benefit_multiplier", "volume_multiplier", "realisation_multiplier", "cost_multiplier",
               "one_time_cost_multiplier", "recurring_cost_multiplier"}
MONTH_PARAMS = {"delay_months", "ramp_extra_months"}
BENEFIT_ONLY_PARAMS = {"benefit_multiplier", "realisation_multiplier", "delay_months", "ramp_extra_months"}
COST_ONLY_PARAMS = {"cost_multiplier", "one_time_cost_multiplier", "recurring_cost_multiplier"}
BENEFIT_TARGETS = {"global", "benefit_item", "benefit_type"}
COST_TARGETS = {"global", "cost_item", "cost_category"}


class EngineValidationError(FinanceError):
    code = "validation_failed"
    http_status = 422

    def __init__(self, issues: list[Issue]) -> None:
        self.issues = issues
        super().__init__("; ".join(f"{i.code}: {i.message}" for i in issues[:5]))


def reject_floats(obj, path: str = "input") -> None:
    """The engine never accepts float (NFR-1). Raised as TypeError: it is a programming error, not user input."""
    if isinstance(obj, float):
        raise TypeError(f"{path}: float is not allowed in the financial engine; pass Decimal")
    if is_dataclass(obj) and not isinstance(obj, type):
        for f in fields(obj):
            reject_floats(getattr(obj, f.name), f"{path}.{f.name}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            reject_floats(v, f"{path}[{i}]")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            reject_floats(v, f"{path}[{k!r}]")


class _Collector:
    def __init__(self) -> None:
        self.errors: list[Issue] = []

    def err(self, code: str, message: str, path: str, entity: str | None = None) -> None:
        self.errors.append(Issue("error", code, message, path, entity))

    def rng(self, value, lo, hi, path: str, entity: str | None, label: str) -> None:
        if value is not None and not (lo <= value <= hi):
            self.err("value.out_of_range", f"{label} must be between {lo} and {hi}, got {value}", path, entity)

    def whole(self, value, lo, hi, path: str, entity: str | None, label: str) -> None:
        if value is not None and (int(value) != value or not (lo <= value <= hi)):
            self.err("value.out_of_range", f"{label} must be a whole number between {lo} and {hi}, got {value}", path, entity)


def resolve_volume(key: str | None, direct: Decimal | None, inputs, path: str, entity: str, c: _Collector) -> Decimal | None:
    """V from volume_input_key if set, else volume_per_month (financial-model.md section 3)."""
    if key is None:
        return direct
    item = inputs.get(key)
    if item is None or item.value is None:
        c.err("input.missing_key", f"volume_input_key '{key}' does not match an accepted numeric input", path, entity)
        return None
    if not item.unit or not PER_MONTH_UNIT.search(item.unit):
        c.err("input.unit_not_monthly", f"input '{key}' has unit {item.unit!r}; a volume driver must be per month", path, entity)
        return None
    if not (D(0) <= item.value <= UNIT_MAX):
        c.err("value.out_of_range", f"input '{key}' value {item.value} must be between 0 and {UNIT_MAX}", path, entity)
        return None
    return item.value


def _check_cost(c: _Collector, i: int, x: CostItem, n: int, vol: Decimal | None) -> None:
    p, e = f"cost_items[{i}]", x.id
    if x.cost_type not in COST_TYPES:
        c.err("enum.invalid", f"cost_type '{x.cost_type}' is not one of {sorted(COST_TYPES)}", f"{p}.cost_type", e)
        return
    if x.cost_method not in COST_METHODS:
        c.err("enum.invalid", f"cost_method '{x.cost_method}' is not one of {sorted(COST_METHODS)}", f"{p}.cost_method", e)
        return
    if x.frequency is not None and x.frequency not in FREQUENCIES:
        c.err("enum.invalid", f"frequency '{x.frequency}' is not one of {sorted(FREQUENCIES)}", f"{p}.frequency", e)
    c.rng(x.amount, D(0), MONEY_MAX, f"{p}.amount", e, "amount")
    c.rng(x.unit_cost, D(0), UNIT_MAX, f"{p}.unit_cost", e, "unit_cost")
    c.rng(x.volume_per_month, D(0), UNIT_MAX, f"{p}.volume_per_month", e, "volume_per_month")
    c.rng(x.quantity, D(0), UNIT_MAX, f"{p}.quantity", e, "quantity")
    c.rng(x.annual_escalation_rate, D(0), D(1), f"{p}.annual_escalation_rate", e, "annual_escalation_rate")
    c.whole(x.volume_ramp_months, 0, 36, f"{p}.volume_ramp_months", e, "volume_ramp_months")
    c.whole(x.start_month, 0, 60, f"{p}.start_month", e, "start_month")
    _uncertainty(c, x.uncertainty_low_rate, x.uncertainty_high_rate, p, e)
    if x.end_month is not None:
        if x.end_month < x.start_month or x.end_month > n:
            c.err("value.out_of_range", f"end_month must be between start_month and the horizon ({n})", f"{p}.end_month", e)
        if x.cost_type == "one_time":
            c.err("cost.end_month_not_allowed", "a one-time cost cannot have an end_month", f"{p}.end_month", e)
    recurring = x.cost_type == "recurring"
    if recurring and x.frequency is None:
        c.err("cost.frequency_required", "a recurring cost needs a frequency", f"{p}.frequency", e)
    if not recurring and x.frequency is not None:
        c.err("cost.frequency_not_allowed", "a one-time cost has no frequency", f"{p}.frequency", e)
    if recurring and x.start_month > n:
        c.err("value.out_of_range", f"start_month {x.start_month} is after the horizon ({n})", f"{p}.start_month", e)
    if x.cost_method == "fixed":
        if x.amount is None:
            c.err("cost.amount_required", "a fixed cost needs an amount", f"{p}.amount", e)
    else:
        if x.unit_cost is None:
            c.err("cost.unit_cost_required", "a variable cost needs a unit_cost", f"{p}.unit_cost", e)
        if recurring:
            if x.frequency is not None and x.frequency != "monthly":
                c.err("cost.variable_frequency", "a recurring variable cost must have frequency 'monthly'", f"{p}.frequency", e)
            if vol is None and x.volume_input_key is None and x.volume_per_month is None:
                c.err("cost.volume_required", "a recurring variable cost needs volume_per_month or volume_input_key", f"{p}.volume_per_month", e)
        elif x.quantity is None:
            c.err("cost.quantity_required", "a one-time variable cost needs a quantity", f"{p}.quantity", e)


def _uncertainty(c: _Collector, low, high, path: str, e: str) -> None:
    if (low is None) != (high is None):
        c.err("value.out_of_range", "uncertainty_low_rate and uncertainty_high_rate must be set together", f"{path}.uncertainty_low_rate", e)
    elif low is not None and not (D(0) < low <= D(1) <= high <= D(5)):
        c.err("value.out_of_range", "uncertainty multipliers must satisfy 0 < low <= 1 <= high <= 5", f"{path}.uncertainty_low_rate", e)


def _check_benefit(c: _Collector, i: int, x: BenefitItem, n: int, vol: Decimal | None) -> None:
    p, e = f"benefit_items[{i}]", x.id
    if x.calc_method not in CALC_METHODS:
        c.err("enum.invalid", f"calc_method '{x.calc_method}' is not one of {sorted(CALC_METHODS)}", f"{p}.calc_method", e)
        return
    c.rng(x.volume_per_month, D(0), UNIT_MAX, f"{p}.volume_per_month", e, "volume_per_month")
    c.rng(x.quantity_saved_per_unit, D(0), QTY_SAVED_MAX, f"{p}.quantity_saved_per_unit", e, "quantity_saved_per_unit")
    c.rng(x.value_per_unit, D(0), UNIT_MAX, f"{p}.value_per_unit", e, "value_per_unit")
    c.rng(x.fixed_monthly_amount, D(0), MONEY_MAX, f"{p}.fixed_monthly_amount", e, "fixed_monthly_amount")
    c.rng(x.realisation_rate, D(0), D(1), f"{p}.realisation_rate", e, "realisation_rate")
    c.whole(x.ramp_months, 0, 36, f"{p}.ramp_months", e, "ramp_months")
    c.whole(x.start_month, 1, 60, f"{p}.start_month", e, "start_month")
    _uncertainty(c, x.uncertainty_low_rate, x.uncertainty_high_rate, p, e)
    if x.end_month is not None and (x.end_month < x.start_month or x.end_month > n):
        c.err("value.out_of_range", f"end_month must be between start_month and the horizon ({n})", f"{p}.end_month", e)
    if x.calc_method == "fixed_monthly":
        if x.fixed_monthly_amount is None:
            c.err("benefit.missing_amount", "a fixed_monthly benefit needs fixed_monthly_amount", f"{p}.fixed_monthly_amount", e)
    else:
        if vol is None and x.volume_input_key is None and x.volume_per_month is None:
            c.err("benefit.missing_volume", "benefit has no volume", f"{p}.volume_per_month", e)
        if x.quantity_saved_per_unit is None:
            c.err("benefit.missing_quantity", "benefit needs quantity_saved_per_unit", f"{p}.quantity_saved_per_unit", e)
        if x.value_per_unit is None:
            c.err("benefit.missing_value", "benefit needs value_per_unit", f"{p}.value_per_unit", e)


def check_adjustments(spec, cost_ids: set[str], benefit_ids: set[str], path: str) -> list[Issue]:
    c = _Collector()
    if spec.kind == "expected" and spec.adjustments:
        c.err("scenario.expected_adjusted", "the expected scenario cannot have adjustments", path)
    if len(spec.adjustments) > MAX_ADJUSTMENTS:
        c.err("limit.exceeded", f"at most {MAX_ADJUSTMENTS} adjustments per scenario", path)
    for j, a in enumerate(spec.adjustments):
        ap = f"{path}.adjustments[{j}]"
        if a.parameter in MULTIPLIERS:
            if not (D(0) < a.value <= MULT_MAX):
                c.err("value.out_of_range", f"{a.parameter} must be > 0 and <= {MULT_MAX}, got {a.value}", ap)
        elif a.parameter in MONTH_PARAMS:
            if a.value != a.value.to_integral_value() or not (0 <= a.value <= 24):
                c.err("value.out_of_range", f"{a.parameter} must be a whole number of months between 0 and 24, got {a.value}", ap)
        else:
            c.err("enum.invalid", f"unknown adjustment parameter '{a.parameter}'", ap)
            continue
        allowed = BENEFIT_TARGETS if a.parameter in BENEFIT_ONLY_PARAMS else COST_TARGETS if a.parameter in COST_ONLY_PARAMS else BENEFIT_TARGETS | COST_TARGETS
        if a.target_type not in allowed:
            c.err("scenario.invalid_target", f"{a.parameter} cannot target '{a.target_type}'", ap)
            continue
        if a.target_type == "global":
            if a.target_id or a.target_key:
                c.err("scenario.invalid_target", "a global adjustment has no target_id or target_key", ap)
        elif a.target_type in ("cost_item", "benefit_item"):
            known = cost_ids if a.target_type == "cost_item" else benefit_ids
            if a.target_id not in known:
                c.err("scenario.target_missing", f"{a.target_type} {a.target_id} is not an accepted item of this case", ap)
        elif not a.target_key:
            c.err("scenario.invalid_target", f"{a.target_type} adjustment needs target_key", ap)
    return c.errors


def validate_input(inp: EngineInput) -> tuple[list[Issue], dict[str, Decimal | None], dict[str, Decimal | None]]:
    """Return (errors, resolved cost volumes by item id, resolved benefit volumes by item id)."""
    reject_floats(inp)
    c = _Collector()
    n = inp.config.horizon_months
    if int(n) != n or not (12 <= n <= 60):
        c.err("value.out_of_range", f"horizon_months must be between 12 and 60, got {n}", "config.horizon_months")
        return c.errors, {}, {}
    r = inp.config.discount_rate_annual
    if r is not None and not (D(0) <= r <= D(1)):
        c.err("value.out_of_range", f"discount_rate_annual must be between 0 and 1, got {r}", "config.discount_rate_annual")
    for label, count, cap in (("cost items", len(inp.cost_items), MAX_COSTS), ("benefit items", len(inp.benefit_items), MAX_BENEFITS),
                              ("inputs", len(inp.inputs), MAX_INPUTS), ("scenarios", len(inp.scenarios), MAX_SCENARIOS)):
        if count > cap:
            c.err("limit.exceeded", f"at most {cap} {label} per case, got {count}", label.replace(" ", "_"))
    cost_vol: dict[str, Decimal | None] = {}
    ben_vol: dict[str, Decimal | None] = {}
    for i, x in enumerate(inp.cost_items):
        needs_volume = x.cost_method == "volume_x_unit" and x.cost_type == "recurring"
        vol = resolve_volume(x.volume_input_key, x.volume_per_month, inp.inputs, f"cost_items[{i}].volume_input_key", x.id, c) if needs_volume else x.volume_per_month
        cost_vol[x.id] = vol
        _check_cost(c, i, x, n, vol)
    for i, x in enumerate(inp.benefit_items):
        vol = resolve_volume(x.volume_input_key, x.volume_per_month, inp.inputs, f"benefit_items[{i}].volume_input_key", x.id, c) if x.calc_method != "fixed_monthly" else None
        ben_vol[x.id] = vol
        _check_benefit(c, i, x, n, vol)
    if inp.benefit_items and all(b.start_month > n for b in inp.benefit_items):
        c.err("benefit.after_horizon", f"every benefit starts after the horizon ({n} months)", "benefit_items")
    cost_ids = {x.id for x in inp.cost_items}
    ben_ids = {x.id for x in inp.benefit_items}
    seen_kinds: set[str] = set()
    for i, s in enumerate(inp.scenarios):
        if s.kind != "custom":
            if s.kind in seen_kinds:
                c.err("scenario.duplicate_kind", f"more than one '{s.kind}' scenario", f"scenarios[{i}]")
            seen_kinds.add(s.kind)
        c.errors.extend(check_adjustments(s, cost_ids, ben_ids, f"scenarios[{i}]"))
    ids = [x.id for x in inp.cost_items]
    if len(set(ids)) != len(ids):
        c.err("duplicate_id", "duplicate cost item ids", "cost_items")
    ids = [x.id for x in inp.benefit_items]
    if len(set(ids)) != len(ids):
        c.err("duplicate_id", "duplicate benefit item ids", "benefit_items")
    return c.errors, cost_vol, ben_vol
