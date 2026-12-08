"""Rebuild the exact EngineInput of a stored analysis from financial_analyses.input_snapshot (canonical JSON written by finance.hashing)."""
from __future__ import annotations

from dataclasses import fields
from decimal import Decimal
from typing import Any

from app.finance.types import (
    Adjustment, BenefitItem, CostItem, EngineConfig, EngineInput, InputValue, ScenarioSpec, SensitivityConfig, DriverSpec,
)


def _dec(v: Any) -> Decimal | None:
    return None if v is None else Decimal(str(v))


def _build(cls, data: dict[str, Any]):
    kwargs = {}
    for f in fields(cls):
        if f.name not in data:
            continue
        v = data[f.name]
        kwargs[f.name] = _dec(v) if "Decimal" in str(f.type) else v
    return cls(**kwargs)


def from_snapshot(snap: dict[str, Any]) -> EngineInput:
    cfg = snap["config"]
    sens = snap.get("sensitivity") or {}
    drivers = sens.get("drivers")
    return EngineInput(
        config=EngineConfig(int(cfg["horizon_months"]), _dec(cfg.get("discount_rate_annual"))),
        cost_items=tuple(_build(CostItem, c) for c in snap["cost_items"]),
        benefit_items=tuple(_build(BenefitItem, b) for b in snap["benefit_items"]),
        scenarios=tuple(ScenarioSpec(s["kind"], s["name"], tuple(
            Adjustment(a["target_type"], a["parameter"], _dec(a["value"]), a.get("target_id"), a.get("target_key")) for a in s["adjustments"]))
            for s in snap["scenarios"]),
        inputs={k: InputValue(_dec(v["value"]), v.get("unit")) for k, v in snap["inputs"].items()},
        sensitivity=SensitivityConfig(
            None if drivers is None else tuple(DriverSpec(d["driver_type"], d["parameter"], d.get("driver_id")) for d in drivers),
            _dec(sens.get("low_rate", "0.8")), _dec(sens.get("high_rate", "1.2"))))
