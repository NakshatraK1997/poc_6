"""Plain data in, plain data out. The finance package imports nothing from the rest of the application."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

ENGINE_VERSION = "1.0.0"


@dataclass(frozen=True)
class Issue:
    severity: str  # error | warning | info
    code: str
    message: str
    path: str | None = None
    entity_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"severity": self.severity, "code": self.code, "message": self.message}
        if self.path:
            out["path"] = self.path
        if self.entity_id:
            out["entity"] = {"id": self.entity_id}
        return out


@dataclass(frozen=True)
class EngineConfig:
    horizon_months: int = 36
    discount_rate_annual: Decimal | None = None


@dataclass(frozen=True)
class InputValue:
    """A case input usable as a volume driver (case_inputs row)."""
    value: Decimal | None
    unit: str | None = None


@dataclass(frozen=True)
class CostItem:
    id: str
    name: str
    cost_type: str                       # one_time | recurring
    cost_method: str = "fixed"           # fixed | volume_x_unit
    category: str = "other"
    amount: Decimal | None = None        # fixed A_i
    unit_cost: Decimal | None = None     # u_i
    volume_per_month: Decimal | None = None
    volume_input_key: str | None = None
    quantity: Decimal | None = None      # Q_i, one-time variable
    volume_ramp_months: int = 0          # w_i
    frequency: str | None = None
    start_month: int = 0
    end_month: int | None = None
    annual_escalation_rate: Decimal = Decimal(0)
    uncertainty_low_rate: Decimal | None = None
    uncertainty_high_rate: Decimal | None = None


@dataclass(frozen=True)
class BenefitItem:
    id: str
    name: str
    calc_method: str                     # time_x_rate | unit_saving | fixed_monthly
    benefit_type: str = "other"
    volume_per_month: Decimal | None = None
    volume_input_key: str | None = None
    quantity_saved_per_unit: Decimal | None = None
    value_per_unit: Decimal | None = None
    fixed_monthly_amount: Decimal | None = None
    realisation_rate: Decimal = Decimal(1)
    ramp_months: int = 0
    start_month: int = 1
    end_month: int | None = None
    include_in_roi: bool = True
    uncertainty_low_rate: Decimal | None = None
    uncertainty_high_rate: Decimal | None = None
    benefit_factor: Decimal = Decimal(1)  # set by scenario adjustments (benefit_multiplier); leave at 1 in input


@dataclass(frozen=True)
class Adjustment:
    target_type: str                     # global | cost_item | benefit_item | cost_category | benefit_type
    parameter: str
    value: Decimal
    target_id: str | None = None
    target_key: str | None = None


@dataclass(frozen=True)
class ScenarioSpec:
    kind: str                            # worst | expected | best | custom
    name: str
    adjustments: tuple[Adjustment, ...] = ()


@dataclass(frozen=True)
class DriverSpec:
    driver_type: str                     # benefit_item | cost_item | global
    parameter: str                       # volume | value_per_unit | quantity_saved | realisation_rate | amount | unit_cost | delay_months
    driver_id: str | None = None


@dataclass(frozen=True)
class SensitivityConfig:
    drivers: tuple[DriverSpec, ...] | None = None  # None = default selection (items above 5% of totals)
    low_rate: Decimal = Decimal("0.8")
    high_rate: Decimal = Decimal("1.2")


@dataclass(frozen=True)
class EngineInput:
    config: EngineConfig
    cost_items: tuple[CostItem, ...] = ()
    benefit_items: tuple[BenefitItem, ...] = ()
    scenarios: tuple[ScenarioSpec, ...] = ()
    inputs: dict[str, InputValue] = field(default_factory=dict)
    sensitivity: SensitivityConfig = SensitivityConfig()


@dataclass(frozen=True)
class AnnualRow:
    year: int
    months: int
    costs: Decimal
    benefits: Decimal
    net: Decimal
    cumulative: Decimal


@dataclass(frozen=True)
class CashflowRow:
    period_index: int
    one_time_cost: Decimal
    recurring_cost: Decimal
    benefit: Decimal
    capacity_benefit: Decimal
    net: Decimal
    cumulative_net: Decimal


@dataclass(frozen=True)
class Metrics:
    initial_investment: Decimal
    total_recurring_costs: Decimal
    total_costs: Decimal
    total_benefits: Decimal
    capacity_benefits: Decimal
    net_benefit: Decimal
    roi: Decimal | None
    roi_display: str
    payback_months: Decimal | None
    payback_status: str                  # reached | not_reached | immediate | no_benefit
    npv: Decimal | None
    breakeven_benefit_multiplier: Decimal | None
    run_rate_monthly_benefit: Decimal


@dataclass(frozen=True)
class ScenarioResult:
    kind: str
    name: str
    metrics: Metrics
    cashflow: tuple[CashflowRow, ...]
    annual: tuple[AnnualRow, ...]


@dataclass(frozen=True)
class SensitivityRow:
    driver_type: str
    driver_id: str | None
    driver_label: str
    parameter: str
    low_value: Decimal
    base_value: Decimal
    high_value: Decimal
    roi_low: Decimal | None
    roi_high: Decimal | None
    net_benefit_low: Decimal
    net_benefit_high: Decimal
    payback_low: Decimal | None
    payback_high: Decimal | None
    rank: int


@dataclass(frozen=True)
class EngineResult:
    engine_version: str
    input_hash: str
    analysis_scope: str
    scenarios: tuple[ScenarioResult, ...]
    sensitivity: tuple[SensitivityRow, ...]
    warnings: tuple[Issue, ...]
