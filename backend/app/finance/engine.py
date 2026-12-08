"""Deterministic financial engine: investment, monthly cash flow, net benefit, ROI, payback, NPV,
scenarios and sensitivity (financial-model.md). Pure Python on Decimal; no I/O, no LLM, no clock.

    analyse(EngineInput) -> EngineResult
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal

from app.finance import hashing, scope as scope_rules
from app.finance.money import MAX_TOTAL, ONE, ZERO, engine_context, money, rate
from app.finance.scenarios import apply_scenario
from app.finance.series import benefit_series, cost_series
from app.finance.types import (
    ENGINE_VERSION, AnnualRow, BenefitItem, CashflowRow, CostItem, EngineInput, EngineResult, Issue, Metrics,
    ScenarioResult, ScenarioSpec,
)
from app.finance.validation import EngineValidationError, validate_input

ROI_COST_ONLY = "N/A – No benefits modelled"
ROI_BENEFIT_ONLY = "n/a"


class ValueTooLargeError(scope_rules.FinanceError):
    code = "value.too_large"
    http_status = 422


# --------------------------------------------------------------------------- one scenario

@dataclass
class _Model:
    """Items of one scenario with their unrounded monthly series, so sensitivity can swap one item."""
    n: int
    costs: list[CostItem]
    benefits: list[BenefitItem]
    cost_ser: list[tuple[list[Decimal], list[Decimal]]]
    ben_ser: list[list[Decimal]]

    @classmethod
    def build(cls, costs, benefits, n: int) -> "_Model":
        return cls(n, list(costs), list(benefits), [cost_series(c, n) for c in costs], [benefit_series(b, n) for b in benefits])

    def with_cost(self, idx: int, item: CostItem) -> "_Model":
        cs = list(self.cost_ser)
        cs[idx] = cost_series(item, self.n)
        return _Model(self.n, self.costs[:idx] + [item] + self.costs[idx + 1:], self.benefits, cs, self.ben_ser)

    def with_benefit(self, idx: int, item: BenefitItem) -> "_Model":
        bs = list(self.ben_ser)
        bs[idx] = benefit_series(item, self.n)
        return _Model(self.n, self.costs, self.benefits[:idx] + [item] + self.benefits[idx + 1:], self.cost_ser, bs)

    def with_all_benefits(self, benefits: list[BenefitItem]) -> "_Model":
        return _Model(self.n, self.costs, benefits, self.cost_ser, [benefit_series(b, self.n) for b in benefits])


def _sum_series(series: list[list[Decimal]], n: int) -> list[Decimal]:
    out = [ZERO] * (n + 1)
    for s in series:
        for t in range(n + 1):
            out[t] += s[t]
    return out


def _roi_text(roi: Decimal | None, scope: str) -> str:
    if scope == scope_rules.COST_ONLY:
        return ROI_COST_ONLY
    if roi is None:
        return ROI_BENEFIT_ONLY
    return f"{(roi * 100).quantize(Decimal('0.1'))}%"


def _evaluate(m: _Model, scope: str, discount: Decimal | None, name: str, warnings: list[Issue] | None = None):
    """Compute metrics, cash flow and annual summary for one model. Rounding happens only here, at output."""
    n = m.n
    ot = _sum_series([s[0] for s in m.cost_ser], n)
    rec = _sum_series([s[1] for s in m.cost_ser], n)
    roi_b = _sum_series([s for b, s in zip(m.benefits, m.ben_ser) if b.include_in_roi], n)
    cap_b = _sum_series([s for b, s in zip(m.benefits, m.ben_ser) if not b.include_in_roi], n)

    initial = sum(ot, ZERO)
    total_rec = sum(rec[1:], ZERO)
    tc = initial + total_rec
    tb = sum(roi_b[1:], ZERO)
    cap_total = sum(cap_b[1:], ZERO)
    for label, value in (("total costs", tc), ("total benefits", tb), ("capacity benefits", cap_total)):
        if value > MAX_TOTAL:
            raise ValueTooLargeError(f"{label} of scenario '{name}' exceed {MAX_TOTAL}")

    net = [roi_b[t] - ot[t] - rec[t] for t in range(n + 1)]
    cum, run = [], ZERO
    for v in net:
        run += v
        cum.append(run)
    net_benefit = tb - tc
    roi = None if tc == 0 else net_benefit / tc

    # Payback (section 6): months from t = 0, linear interpolation inside the crossing month.
    payback: Decimal | None
    if tb == 0:
        status, payback = "no_benefit", None
    elif cum[0] >= 0:
        status, payback = "immediate", ZERO
    else:
        t_star = next((t for t in range(1, n + 1) if cum[t] >= 0), None)
        if t_star is None:
            status, payback = "not_reached", None
        else:
            status = "reached"
            payback = Decimal(t_star - 1) + (-cum[t_star - 1]) / net[t_star]
            if any(cum[t] < 0 for t in range(t_star + 1, n + 1)) and warnings is not None:
                warnings.append(Issue("warning", "payback.not_sustained",
                                      f"scenario '{name}': cumulative cash flow falls below zero again after payback"))
    assert not (net_benefit >= 0 and tb > 0 and status == "not_reached"), "payback invariant violated"

    npv = None
    if discount is not None:
        monthly = (ONE + discount) ** (ONE / Decimal(12)) - ONE
        npv = sum((net[t] / (ONE + monthly) ** t for t in range(n + 1)), ZERO)

    # run-rate: B(t) at the first month all ROI benefit ramps are complete
    ramp_done = [b.start_month + max(b.ramp_months, 1) - 1 for b in m.benefits if b.include_in_roi and b.start_month <= n]
    run_rate = roi_b[min(max(ramp_done), n)] if ramp_done else ZERO

    cashflow = tuple(
        CashflowRow(t, money(ot[t]), money(rec[t]), money(roi_b[t]), money(cap_b[t]), money(net[t]), money(cum[t]))
        for t in range(n + 1)
    )
    annual = []
    for y in range(1, (n + 11) // 12 + 1):
        lo, hi = (0 if y == 1 else 12 * (y - 1) + 1), min(12 * y, n)
        costs_y = sum((ot[t] + rec[t] for t in range(lo, hi + 1)), ZERO)
        ben_y = sum(roi_b[lo:hi + 1], ZERO)
        annual.append(AnnualRow(y, hi - 12 * (y - 1), money(costs_y), money(ben_y), money(ben_y - costs_y), money(cum[hi])))

    metrics = Metrics(
        initial_investment=money(initial), total_recurring_costs=money(total_rec), total_costs=money(tc),
        total_benefits=money(tb), capacity_benefits=money(cap_total), net_benefit=money(net_benefit),
        roi=None if roi is None else rate(roi), roi_display=_roi_text(None if roi is None else rate(roi), scope),
        payback_months=None if payback is None else money(payback), payback_status=status,
        npv=None if npv is None else money(npv),
        breakeven_benefit_multiplier=None if tb == 0 else rate(tc / tb),
        run_rate_monthly_benefit=money(run_rate),
    )
    return metrics, cashflow, tuple(annual), net_benefit


# --------------------------------------------------------------------------- warnings

def _item_warnings(inp: EngineInput, costs, benefits, scope: str) -> list[Issue]:
    n, out = inp.config.horizon_months, []
    if scope == scope_rules.COST_ONLY:
        out.append(Issue("warning", "benefit.none", "No benefits modelled: preliminary cost analysis only; approval and reports are blocked"))
    if scope == scope_rules.BENEFIT_ONLY:
        out.append(Issue("warning", "cost.none", "No costs modelled: preliminary value analysis only; approval and reports are blocked"))
    if not any(b.include_in_roi for b in benefits) and any(not b.include_in_roi for b in benefits):
        out.append(Issue("warning", "benefit.capacity_only", "Only capacity benefits are modelled; they are excluded from ROI and payback"))
    r = inp.config.discount_rate_annual
    if r is not None and r > Decimal("0.5"):
        out.append(Issue("warning", "discount_rate.high", f"discount rate {r} is above 0.5"))
    for c in costs:
        if c.cost_type == "one_time" and c.start_month > n:
            out.append(Issue("warning", "cost.after_horizon", f"one-time cost '{c.name}' starts after the horizon and is excluded", entity_id=c.id))
        if c.volume_ramp_months > n:
            out.append(Issue("warning", "ramp.longer_than_horizon", f"volume ramp of '{c.name}' is longer than the horizon", entity_id=c.id))
    for b in benefits:
        if b.start_month > 12:
            out.append(Issue("warning", "benefit.starts_late", f"benefit '{b.name}' starts after month 12", entity_id=b.id))
        if b.ramp_months > n:
            out.append(Issue("warning", "ramp.longer_than_horizon", f"ramp of '{b.name}' is longer than the horizon", entity_id=b.id))
        if b.calc_method == "time_x_rate" and (b.quantity_saved_per_unit or ZERO) > 1440:
            out.append(Issue("warning", "benefit.minutes_per_unit_high", f"'{b.name}' saves more than 1,440 minutes per unit", entity_id=b.id))
    return out


# --------------------------------------------------------------------------- sensitivity

def _scaled(base: Decimal, low_m: Decimal, high_m: Decimal, cap_one: bool) -> tuple[Decimal, Decimal]:
    low, high = base * low_m, base * high_m
    return (min(low, ONE), min(high, ONE)) if cap_one else (low, high)


def _driver_catalogue(model: _Model):
    """All applicable (driver_type, id, label, parameter, base, setter-kind) for the model's items."""
    out = []
    for i, b in enumerate(model.benefits):
        if not b.include_in_roi:
            continue
        if b.calc_method != "fixed_monthly":
            out += [("benefit_item", i, "volume", b.volume_per_month, False), ("benefit_item", i, "value_per_unit", b.value_per_unit, False),
                    ("benefit_item", i, "quantity_saved", b.quantity_saved_per_unit, False)]
        out.append(("benefit_item", i, "realisation_rate", b.realisation_rate, True))
    for i, c in enumerate(model.costs):
        if c.cost_method == "fixed":
            out.append(("cost_item", i, "amount", c.amount, False))
        else:
            out += [("cost_item", i, "unit_cost", c.unit_cost, False),
                    ("cost_item", i, "volume", c.quantity if c.cost_type == "one_time" else c.volume_per_month, False)]
    return [row for row in out if row[3] is not None]


def _set_param(model: _Model, driver_type: str, idx: int, parameter: str, value: Decimal) -> _Model:
    if driver_type == "benefit_item":
        field = {"volume": "volume_per_month", "value_per_unit": "value_per_unit", "quantity_saved": "quantity_saved_per_unit",
                 "realisation_rate": "realisation_rate"}[parameter]
        return model.with_benefit(idx, replace(model.benefits[idx], **{field: value}))
    c = model.costs[idx]
    field = {"amount": "amount", "unit_cost": "unit_cost", "volume": "quantity" if c.cost_type == "one_time" else "volume_per_month"}[parameter]
    return model.with_cost(idx, replace(c, **{field: value}))


def _sensitivity(inp: EngineInput, base: _Model, scope: str, base_metrics: Metrics):
    from app.finance.types import SensitivityRow  # local: avoids a cycle at import time

    cfg = inp.sensitivity
    discount = inp.config.discount_rate_annual
    catalogue = _driver_catalogue(base)
    index = {(t, i, p): (t, i, p, v, cap) for t, i, p, v, cap in catalogue}

    if cfg.drivers is None:
        tb, tc = base_metrics.total_benefits, base_metrics.total_costs
        chosen = []
        for (t, i, p, v, cap) in catalogue:
            if t == "benefit_item":
                share = sum(base.ben_ser[i][1:], ZERO) / tb if tb else ZERO
            else:
                ot, rec = base.cost_ser[i]
                share = (sum(ot, ZERO) + sum(rec[1:], ZERO)) / tc if tc else ZERO
            if share > Decimal("0.05"):
                chosen.append(("item", t, i, p, v, cap))
        if any(b.include_in_roi for b in base.benefits):
            chosen.append(("global", "global", None, "delay_months", ZERO, False))
    else:
        by_id = {("benefit_item", b.id): i for i, b in enumerate(base.benefits)} | {("cost_item", c.id): i for i, c in enumerate(base.costs)}
        chosen, bad = [], []
        for d in cfg.drivers:
            if d.driver_type == "global":
                if d.parameter != "delay_months":
                    bad.append(Issue("error", "sensitivity.invalid_driver", f"global driver supports only delay_months, not '{d.parameter}'"))
                else:
                    chosen.append(("global", "global", None, "delay_months", ZERO, False))
                continue
            i = by_id.get((d.driver_type, d.driver_id))
            row = index.get((d.driver_type, i, d.parameter)) if i is not None else None
            if row is None:
                bad.append(Issue("error", "sensitivity.invalid_driver",
                                 f"{d.driver_type} {d.driver_id} has no sensitivity driver '{d.parameter}' (item missing, not in ROI, or parameter not set)"))
            else:
                chosen.append(("item", row[0], row[1], row[2], row[3], row[4]))
        if bad:
            raise EngineValidationError(bad)

    rows = []
    for kind, dtype, idx, param, value, cap in chosen:
        if kind == "global":
            low_v, high_v = ZERO, Decimal(3)
            variants = [base.with_all_benefits([replace(b, start_month=b.start_month + int(v)) for b in base.benefits]) for v in (low_v, high_v)]
            label, did = "Benefit start delay (months)", None
        else:
            item = base.benefits[idx] if dtype == "benefit_item" else base.costs[idx]
            lo_m, hi_m = (item.uncertainty_low_rate, item.uncertainty_high_rate) if item.uncertainty_low_rate is not None else (cfg.low_rate, cfg.high_rate)
            low_v, high_v = _scaled(value, lo_m, hi_m, cap)
            variants = [_set_param(base, dtype, idx, param, v) for v in (low_v, high_v)]
            label, did = f"{item.name}: {param}", item.id
        results = [_evaluate(v, scope, discount, "sensitivity")[0] for v in variants]
        lo, hi = results
        rows.append((abs(hi.net_benefit - lo.net_benefit), label, param, dtype, did, low_v, value, high_v, lo, hi))
    rows.sort(key=lambda r: (-r[0], r[1], r[2]))
    return tuple(
        SensitivityRow(dtype if dtype != "global" else "global", did, label, param, rate(low_v), rate(value), rate(high_v),
                       lo.roi, hi.roi, lo.net_benefit, hi.net_benefit, lo.payback_months, hi.payback_months, rank)
        for rank, (_, label, param, dtype, did, low_v, value, high_v, lo, hi) in enumerate(rows, start=1)
    )


# --------------------------------------------------------------------------- entry point

def analyse(inp: EngineInput) -> EngineResult:
    """Validate, classify the scope, evaluate every scenario and the sensitivity drivers.

    Raises ModelEmptyError (scope empty) and EngineValidationError (input errors); both map to HTTP 422.
    """
    with engine_context():
        errors, cost_vol, ben_vol = validate_input(inp)
        scope = scope_rules.classify(inp.cost_items, inp.benefit_items)
        if scope == scope_rules.EMPTY and not errors:
            raise scope_rules.ModelEmptyError()
        if errors:
            raise EngineValidationError(errors)

        n = inp.config.horizon_months
        # Resolve volume_input_key into the item so scenarios and sensitivity act on the final volume.
        costs = tuple(replace(c, volume_per_month=cost_vol[c.id], volume_input_key=None) if c.cost_method == "volume_x_unit" and c.cost_type == "recurring" else c
                      for c in inp.cost_items)
        benefits = tuple(replace(b, volume_per_month=ben_vol[b.id], volume_input_key=None) if b.calc_method != "fixed_monthly" else b
                         for b in inp.benefit_items)

        specs = list(inp.scenarios)
        if not any(s.kind == "expected" for s in specs):
            specs.append(ScenarioSpec("expected", "Expected"))
        order = {"worst": 0, "expected": 1, "best": 2, "custom": 3}
        specs.sort(key=lambda s: (order[s.kind], s.name))

        warnings = _item_warnings(inp, costs, benefits, scope)
        discount = inp.config.discount_rate_annual
        results, nets, expected_model, expected_metrics = [], {}, None, None
        for spec in specs:
            sc_costs, sc_benefits, adj_warnings = apply_scenario(spec, costs, benefits)
            warnings += adj_warnings
            model = _Model.build(sc_costs, sc_benefits, n)
            metrics, cashflow, annual, net = _evaluate(model, scope, discount, spec.name, warnings)
            results.append(ScenarioResult(spec.kind, spec.name, metrics, cashflow, annual))
            nets[spec.kind] = net
            if spec.kind == "expected":
                expected_model, expected_metrics = model, metrics

        if all(k in nets for k in ("worst", "expected", "best")) and not (nets["worst"] <= nets["expected"] <= nets["best"]):
            warnings.append(Issue("warning", "scenario.ordering", "net benefit is not ordered worst <= expected <= best; a reviewer must acknowledge it"))
        roi_items = [(b, sum(s[1:], ZERO)) for b, s in zip(expected_model.benefits, expected_model.ben_ser) if b.include_in_roi]
        tb_total = sum((v for _, v in roi_items), ZERO)
        if len(roi_items) > 1 and tb_total > 0:
            top, share = max(roi_items, key=lambda x: x[1])[0], max(v for _, v in roi_items) / tb_total
            if share > Decimal("0.8"):
                warnings.append(Issue("warning", "benefit.dominant_item", f"'{top.name}' provides more than 80% of total benefits", entity_id=top.id))

        sensitivity = _sensitivity(inp, expected_model, scope, expected_metrics)
        return EngineResult(ENGINE_VERSION, hashing.input_hash(inp), scope, tuple(results), sensitivity, tuple(warnings))
