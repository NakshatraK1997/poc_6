"""Monthly series for one cost or benefit item (financial-model.md sections 4 and 5).

Each function returns lists indexed t = 0..N holding unrounded Decimals.
"""
from __future__ import annotations

from decimal import Decimal

from app.finance.money import ONE, ZERO
from app.finance.types import BenefitItem, CostItem

FREQUENCY_DIVISOR = {"monthly": Decimal(1), "quarterly": Decimal(3), "annual": Decimal(12)}


def _zeros(n: int) -> list[Decimal]:
    return [ZERO] * (n + 1)


def cost_series(c: CostItem, n: int) -> tuple[list[Decimal], list[Decimal]]:
    """Return (one_time[t], recurring[t]).

    One-time: X at t = start_month (A, or Q x u for a variable cost); excluded when start_month > N.
    Recurring: active max(start,1) <= t <= min(end or N, N); escalation steps up on each anniversary
    of the item's own start; fixed costs accrue evenly (A / 1, 3 or 12 per month); variable costs are
    V x u x escalation x adoption ramp.
    """
    one_time, recurring = _zeros(n), _zeros(n)
    variable = c.cost_method == "volume_x_unit"
    if c.cost_type == "one_time":
        if c.start_month <= n:
            if variable:
                one_time[c.start_month] = (c.quantity or ZERO) * (c.unit_cost or ZERO)
            else:
                one_time[c.start_month] = c.amount or ZERO
        return one_time, recurring

    first = max(c.start_month, 1)
    last = min(c.end_month if c.end_month is not None else n, n)
    if variable:
        base = (c.volume_per_month or ZERO) * (c.unit_cost or ZERO)
    else:
        base = (c.amount or ZERO) / FREQUENCY_DIVISOR[c.frequency or "monthly"]
    factors: dict[int, Decimal] = {}
    ramp = c.volume_ramp_months
    for t in range(first, last + 1):
        k = (t - first) // 12
        if k not in factors:
            factors[k] = (ONE + c.annual_escalation_rate) ** k
        value = base * factors[k]
        if variable and ramp > 0 and t - first + 1 < ramp:
            value = value * Decimal(t - first + 1) / Decimal(ramp)  # multiply first, divide once: no drift
        recurring[t] = value
    return one_time, recurring


def monthly_run_rate(b: BenefitItem) -> Decimal:
    """B_j at ramp factor 1: V*(q/60)*r*rho, V*q*r*rho or F*rho, times any scenario benefit factor."""
    rho = b.realisation_rate * b.benefit_factor
    if b.calc_method == "fixed_monthly":
        return (b.fixed_monthly_amount or ZERO) * rho
    numer = (b.volume_per_month or ZERO) * (b.quantity_saved_per_unit or ZERO) * (b.value_per_unit or ZERO) * rho
    return numer / Decimal(60) if b.calc_method == "time_x_rate" else numer


def benefit_series(b: BenefitItem, n: int) -> list[Decimal]:
    """B_j(t) for t = 0..N; month 0 is always 0. Linear ramp R_j(t) = min(1, (t - s + 1) / m)."""
    out = _zeros(n)
    s, m = b.start_month, b.ramp_months
    last = min(b.end_month, n) if b.end_month is not None else n
    # One rounding step per month: (numerator * months_into_ramp) / (divisor * ramp_months).
    rho = b.realisation_rate * b.benefit_factor
    if b.calc_method == "fixed_monthly":
        numer, divisor = (b.fixed_monthly_amount or ZERO) * rho, Decimal(1)
    else:
        numer = (b.volume_per_month or ZERO) * (b.quantity_saved_per_unit or ZERO) * (b.value_per_unit or ZERO) * rho
        divisor = Decimal(60) if b.calc_method == "time_x_rate" else Decimal(1)
    for t in range(max(s, 1), last + 1):
        if m == 0 or t - s + 1 >= m:
            out[t] = numer / divisor
        else:
            out[t] = numer * Decimal(t - s + 1) / (divisor * Decimal(m))
    return out
