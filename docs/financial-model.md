# Financial Model - POC 6 Business Case Builder

Status: Stage 1 specification. **No calculation is implemented.** The engine (`backend/app/finance/`) will be built in a later stage from this document; its tests will use the worked examples in section 10 as fixtures.

## 1. Principles
- Deterministic backend code only. No LLM, no randomness, no clock. Same input + same `engine_version` -> identical output.
- Arithmetic uses Python `decimal.Decimal` (context precision 28, `ROUND_HALF_EVEN`). No `float` anywhere in the engine or its inputs.
- **Rounding only at output:** money to 2 decimals, rates to 6 decimals stored (display 1 dp for percentages), payback to 2 decimals. Internal series stay unrounded. Persisted monthly rows are rounded individually, so the sum of rounded rows can differ from the stored (unrounded-sum) totals by cents; totals are authoritative.
- One currency per case; no conversion, no inflation index (per-item escalation only), no tax or depreciation.
- Only rows with `status = accepted` are used. Rows flagged `include_in_roi = false` are reported as *capacity benefits* and excluded from ROI/payback (OQ-6).

## 2. Time model
- Horizon `N` months (`horizon_months`, default 36, 12-60). Periods `t = 0, 1, ..., N`.
- `t = 0` is the go-ahead date: initial investment is incurred here by default. `t = 1..N` are consecutive months after it.
- Flows are treated as **end-of-period** for discounting.
- A *model year* `y` covers `t in (12(y-1), 12y]`; **year 1 also contains `t = 0`**. If `N` is not a multiple of 12 the last year is partial and labelled with its month count.
- Payback is measured in months from `t = 0`.

## 3. Inputs to the engine
Per cost item `i`: `cost_type`, `cost_method` (`fixed` | `volume_x_unit`), then either `amount` `A_i` (fixed) or `unit_cost` `u_i` with volume `V_i` (recurring; from `volume_input_key` if set, else `volume_per_month`) or `quantity` `Q_i` (one-time), plus `frequency`, `start_month` `s_i`, `end_month` `e_i`, `annual_escalation_rate` `g_i`, `volume_ramp_months` `w_i`.
Per benefit item `j`: `calc_method`, volume `V_j` (from `volume_input_key` if set, else `volume_per_month`), `quantity_saved_per_unit` `q_j`, `value_per_unit` `r_j`, `fixed_monthly_amount` `F_j`, `realisation_rate` `rho_j`, `ramp_months` `m_j`, `start_month` `s_j`, `end_month` `e_j`, `include_in_roi`.
Per scenario: list of adjustments (section 7). Config: `N`, optional `discount_rate_annual`.

## 4. Costs
**One-time cost** at month `s_i` (0 <= s_i <= N): `OT_i(t) = X_i` if `t = s_i`, else 0, where `X_i = A_i` for `fixed` and `X_i = Q_i * u_i` for `volume_x_unit` (a one-off quantity, e.g. documents migrated x cost per document). A one-time cost with `s_i > N` is excluded and raises warning `cost.after_horizon`.

**Recurring fixed cost** (`cost_method = fixed`): monthly equivalent `M_i = A_i / k_f` with `k_f = 1` (monthly), `3` (quarterly), `12` (annual). Costs are **accrued evenly** per month (not charged in lumps); this keeps cumulative cash flow smooth and is documented as a simplifying assumption.
Active months: `max(s_i, 1) <= t <= min(e_i or N, N)`.
Escalation steps up on each anniversary of the item's own start: `k = floor((t - max(s_i,1)) / 12)`, `C_i(t) = M_i * (1 + g_i)^k`.

**Recurring variable cost** (`cost_method = volume_x_unit`, e.g. LLM usage, per-transaction fees, per-user licences): the volume is **per month**, so `frequency` must be `monthly`. With the same active months and escalation:
```
Rc_i(t) = 1                                        if w_i = 0
Rc_i(t) = min(1, (t - max(s_i,1) + 1) / w_i)       otherwise      (usage adoption ramp)
C_i(t)  = V_i * u_i * (1 + g_i)^k * Rc_i(t)
```
`V_i` is the monthly volume (input `unit` must be `.../month`; no automatic conversion). A variable cost may share its volume input with a benefit (same `volume_input_key`), so one volume change flows to both sides.

**Aggregates**
- `Initial investment I = sum over one-time items of A_i` (typically all at `t = 0`; deferred one-time items are included and counted at their month in cash flow).
- `Recurring cost in month t: C(t) = sum_i C_i(t)`; `Total recurring = sum_{t=1..N} C(t)`.
- `Total costs = I + Total recurring`.
- Optional contingency is modelled as a normal cost item (category `contingency`), never as a hidden factor.

## 5. Benefits
Ramp factor (linear after go-live): with start month `s_j`, ramp `m_j`:
```
R_j(t) = 0                                  if t < s_j or (e_j set and t > e_j)
R_j(t) = 1                                  if m_j = 0
R_j(t) = min(1, (t - s_j + 1) / m_j)        otherwise
```
Monthly benefit by method (before scenarios):
| `calc_method` | `B_j(t)` |
|---|---|
| `time_x_rate` | `V_j * (q_j / 60) * r_j * rho_j * R_j(t)`  (`q` minutes saved per unit, `r` currency per hour) |
| `unit_saving` | `V_j * q_j * r_j * rho_j * R_j(t)`  (`q` units saved per unit, `r` currency per unit) |
| `fixed_monthly` | `F_j * rho_j * R_j(t)` |

- `rho_j` (realisation / capture rate) represents how much of the theoretical saving becomes real value; freed time that is not cashed out normally has `rho < 1` or `include_in_roi = false`.
- Benefit month `t = 0` is always 0 (benefits start after go-ahead). `s_j >= 1`.
- Monthly benefit `B(t) = sum over include_in_roi items`; `Capacity(t)` = sum over the others.
- **Run-rate monthly benefit** = `B(t)` at the first month after all ramps complete (reported for the reader); **annual benefit** for year `y` = sum of `B(t)` in that year.
- Overlap/double counting is a modelling responsibility (Benefit Modeller warning, validation info); the engine adds items as given.

## 6. Net benefit, ROI, payback, NPV
Per month: `Net(t) = B(t) - OT(t) - C(t)`; cumulative `S(t) = sum_{u=0..t} Net(u)` (so `S(0) = -I_0`, the one-time costs at month 0, with `B(0) = 0`).

| Metric | Formula |
|---|---|
| Total benefits `TB` | `sum_{t=1..N} B(t)` |
| Total costs `TC` | `I + sum_{t=1..N} C(t)` (section 4) |
| **Net benefit** | `TB - TC` (equals `S(N)`) |
| **ROI** (horizon) | `(TB - TC) / TC`; stored as a fraction (0.856 = 85.6%). Undefined if `TC = 0`: stored `null`, report shows "n/a". Annualised simple ROI for display = `ROI * 12 / N` (not stored). |
| **Payback** | See below. |
| **NPV** (only if `r_annual` set) | monthly rate `i = (1 + r_annual)^(1/12) - 1`; `NPV = sum_{t=0..N} Net(t) / (1 + i)^t` |
| Breakeven benefit multiplier | `TC / TB` (benefits must be this fraction of plan for net benefit = 0); derived on read, `null` if `TB = 0` |

**Payback (months from go-ahead):**
1. If `TB = 0` (and capacity only or none): `payback_status = no_benefit`, `payback_months = null`.
2. If `S(0) >= 0` (no upfront outlay): `payback_status = immediate`, `payback_months = 0`.
3. Otherwise find the smallest `t* >= 1` with `S(t*) >= 0`. Then `payback = (t* - 1) + (-S(t*-1)) / Net(t*)`, `status = reached`. (Linear interpolation inside the month; `Net(t*) > 0` is guaranteed because `S` crosses from negative.)
4. If no such `t*` within `N`: `payback_status = not_reached`, `payback_months = null`.
If after reaching payback `S(t)` falls below 0 again (e.g. a late one-time cost), the first crossing is reported and warning `payback.not_sustained` is added.

**Annual summary** per model year `y`: `costs_y` (including `I` and one-time items in the year), `benefits_y`, `net_y = benefits_y - costs_y`, `cumulative_y`. Monthly cash flow is stored in `cashflow_periods`.

## 7. Scenarios (best, expected, worst)
A scenario is a list of **adjustments** applied to the expected data; `expected` has none (identity). Adjustment parameters (table `scenario_adjustments`):
| `parameter` | Effect | Applies to |
|---|---|---|
| `benefit_multiplier` | multiplies `B_j(t)` | all benefits, a `benefit_type`, or one item |
| `volume_multiplier` | multiplies `V_j` of benefits **and** `V_i` / `Q_i` of variable costs | global, a `benefit_type` / cost `category`, or one item |
| `realisation_multiplier` | multiplies `rho_j` (result capped at 1) | same targets |
| `cost_multiplier` | multiplies fixed `A_i` and variable `u_i` (one-time and recurring) | all costs, a `category`, or one item |
| `one_time_cost_multiplier` / `recurring_cost_multiplier` | multiplies only that class | same targets |
| `delay_months` | `s_j := s_j + d` for benefits; **costs are not delayed** (conservative: spend starts on plan, value starts late) | benefits |
| `ramp_extra_months` | `m_j := m_j + x` | benefits |

Application order and rules:
1. Select adjustments matching each item (`global` + `*_category`/`*_type` + `*_item`).
2. Multipliers of the same parameter **compound multiplicatively**; `delay_months` and `ramp_extra_months` **add**.
3. Apply volume, realisation, benefit multipliers, then delay/ramp, then evaluate formulas. Costs: apply volume multipliers to `V_i` / `Q_i`, cost multipliers to `A_i` / `u_i`, then evaluate formulas.
4. Bounds (validated, not clamped silently): multipliers `0 < v <= 5`, `delay_months` integer `0..24`, results of `realisation` capped at 1 (warning when capping occurs).
5. Ordering check after evaluation: `net_benefit(worst) <= net_benefit(expected) <= net_benefit(best)`; violation -> warning `scenario.ordering` (the case can still be analysed, but a reviewer must acknowledge it).

**Default scenario factors** (proposal; `[NEED: finance owner sign-off, OQ-5]`; editable per case; stored as ordinary adjustments created by `reset-defaults`):
| Scenario | Adjustments |
|---|---|
| Worst | `benefit_multiplier` 0.6 (global), `cost_multiplier` 1.2 (global), `delay_months` 2 (global benefits) |
| Expected | none |
| Best | `benefit_multiplier` 1.2 (global), `cost_multiplier` 0.9 (global) |

The Risk & Sensitivity Analyst may propose item-specific adjustments instead; the user accepts them. POC 4's conservative / expected / optimistic estimates (percent time reduction) feed these as `ai_estimate` hints, never directly into the engine.

## 8. Sensitivity (one-at-a-time)
For each selected driver (`benefit_item`: `volume`, `value_per_unit`, `quantity_saved`, `realisation_rate`; `cost_item`: `amount` (fixed) or `unit_cost` / `volume` (variable); global: `delay_months`), re-run the **expected** scenario with that single parameter set to a low and a high value, all else unchanged:
- Default `low = 0.8 x base`, `high = 1.2 x base` (or the item's `uncertainty_low_rate / uncertainty_high_rate` when set); `delay_months` low 0, high +3; `realisation_rate` capped at 1.
- Record `net_benefit`, `roi`, `payback` at low and high; rank by swing `|net_high - net_low|` (rank 1 = most sensitive).
- Drivers selected by the Risk agent (or all items above 5% of total benefits / costs by default). The engine, not the agent, computes all outcomes.

## 9. Validation before calculation

### 9.1 Analysis scope (resolves cost-only / benefit-only / combined)
Before calculating, the engine classifies the accepted data. *Cost present* = at least one accepted cost item. *Benefit present* = at least one accepted benefit item with `include_in_roi = true` (capacity-only benefits do not count; they raise `benefit.capacity_only`).
| `analysis_scope` | Condition | Analysis allowed? | Metrics | Warning code | Approval / final report / Risk agent / Output Builder |
|---|---|---|---|---|---|
| `empty` | no cost and no benefit | **No** - `422 model.empty` | - | - | No |
| `cost_only` | cost present, no benefit present | Yes (cost estimation, what-if) | `TB = 0`, net `= -TC`, ROI `-1`, payback `no_benefit`; presentation must say "no benefits modelled" | `benefit.none` | **No** - `409 scope_incomplete` |
| `benefit_only` | benefit present, no cost | Yes (value estimation, what-if) | `TC = 0`, ROI `null`, payback `immediate`, net `= TB` | `cost.none` | **No** - `409 scope_incomplete` |
| `combined` | both present | Yes | all metrics | - | Yes |
The scope is stored with the analysis (`financial_analyses.analysis_scope`) and returned by the API. The same rule is used everywhere: `api-design.md` (analysis, approvals, reports), `agent-design.md` (pipeline gating) and `workflows.md`. A partial analysis can always be run manually; it cannot be approved, finalised or sent to the Risk & Sensitivity Analyst / Output Builder, because ROI and payback would be misleading.

### 9.2 Errors and warnings
Errors (block analysis, `422`): `model.empty` (scope `empty`); horizon outside 12-60; any input outside the constraints in 9.3; recurring cost without frequency, or `volume_x_unit` recurring cost with frequency other than `monthly`; fixed cost missing `amount`, variable cost missing `unit_cost` or its volume (`quantity` for one-time); benefit missing parameters for its `calc_method`; referenced input key missing or its input unit not per-month; `start_month` > `N` for every benefit; scenario adjustments targeting non-accepted or missing rows; `evidence_type = document_supported` without a source reference (`evidence.source_required`).
Warnings (do not block): scope `cost_only` / `benefit_only`; proposals still pending; item entirely `ai_inferred` with low confidence; one-time cost after horizon; benefit starts after month 12; ramp longer than horizon; discount rate > 0.5; payback not sustained; scenario ordering violated; `realisation_rate` capped; total benefits dominated (> 80%) by one item; POC 4 estimates unconfirmed; analysis stale; minutes saved per unit > 1,440.

### 9.3 Input value constraints (authoritative list)
Every row is validated by Pydantic at the API, by the validation service, and by a matching CHECK constraint in the database (`database-design.md`). Where a limit is a warning rather than an error it is marked W.
| Field | Type / unit | Allowed values | Notes |
|---|---|---|---|
| `horizon_months` | integer | 12-60 | default 36 |
| `discount_rate_annual` | fraction | 0-1 (W above 0.5), null = no NPV | |
| `currency` | text | 3 uppercase letters, ISO 4217 | one per case |
| Money amounts (`amount`, `fixed_monthly_amount`) | currency, `numeric(18,2)` | 0 <= x <= 1,000,000,000,000 | never negative; refunds/credits are not modelled |
| Unit values (`unit_cost`, `value_per_unit`) | `numeric(18,4)` | 0 <= x <= 1,000,000,000 | `value_per_unit` for `time_x_rate` is currency per **hour** |
| Volumes (`volume_per_month`, `quantity`, input values used as volume) | `numeric(18,4)` | 0 <= x <= 1,000,000,000 | per **month**; `quantity` is a one-off total |
| `quantity_saved_per_unit` | `numeric(18,4)` | 0 <= x <= 1,000,000 (W above 1,440 when minutes) | minutes for `time_x_rate` |
| Rates (`realisation_rate`, `annual_escalation_rate`) | fraction `numeric(9,6)` | 0-1 | 0.25 = 25%; negative escalation not supported |
| Uncertainty multipliers (`uncertainty_low_rate`, `uncertainty_high_rate`) | multiplier `numeric(9,6)` | `0 < low <= 1 <= high <= 5`, both set or both null | rename in DB from "rate" is not needed; documented as multipliers of the base value |
| Scenario multipliers | `numeric(18,6)` | `0 < v <= 5` `[NEED: confirm cap 5]` | |
| `delay_months`, `ramp_extra_months` | integer | 0-24 | |
| `start_month` (cost) | integer | 0 <= s <= horizon | 0 = at go-ahead |
| `start_month` (benefit) | integer | 1 <= s <= horizon | benefits never at month 0 |
| `end_month` | integer or null | >= `start_month`, <= horizon | null = to horizon |
| `ramp_months`, `volume_ramp_months` | integer | 0-36 (W above horizon) | |
| `frequency` | enum | `monthly`, `quarterly`, `annual`; `monthly` only for `volume_x_unit` | required for recurring, null for one-time |
| Enumerations (`cost_type`, `cost_method`, `calc_method`, `category`, `benefit_type`, `confidence`, `evidence_type`, `status`, `source_type`) | text | values listed in `database-design.md`; unknown values rejected | |
| Input `key`, `volume_input_key` | text | regex `^[a-z][a-z0-9_]{0,62}$`; unique per case among non-rejected | |
| Names / titles | text | 1-200 characters, no control characters | |
| Descriptions, rationale, notes | text | 0-4,000 characters | free text is escaped in reports and treated as data in prompts |
| Source references | jsonb array | <= 20 entries, each <= 1,000 characters | see `database-design.md` |
| Counts per case | - | <= 200 cost items, <= 200 benefit items, <= 500 inputs, <= 100 assumptions, <= 100 risks, <= 20 scenarios, <= 50 adjustments per scenario | keeps the engine inside NFR-5 |
| Result totals | currency | engine rejects (`value.too_large`) any total above 1e15 | keeps results inside `numeric(18,2)` |
POC 4 values are converted before validation: `*_pct` 0-100 -> fraction (`/100`); a value outside 0-100 is an import `error`. Free-text durations are never parsed into numbers by the importer.

## 10. Edge cases
| Case | Behaviour |
|---|---|
| `TC = 0` (no costs) | Scope `benefit_only` (section 9.1): ROI `null` ("n/a"); payback `immediate`; warning `cost.none`; cannot be approved. |
| `TB = 0` | Scope `cost_only` (or `empty` if also no cost, which is an error): net benefit `= -TC`; ROI `-1`; payback `no_benefit`; warning `benefit.none`; cannot be approved. |
| Benefits < costs over horizon | Negative net benefit and ROI; payback `not_reached`; reported plainly. |
| Net benefit positive but payback > horizon | Impossible (`S(N) >= 0` implies a crossing within `N`); the engine asserts this. |
| Costs only at `t = 0` and no recurring | Valid; payback by interpolation from first positive months. |
| Ramp longer than horizon | Allowed; benefit never reaches run rate; warning. |
| Delay pushes benefit start beyond `N` | Benefit contributes 0 in that scenario; scenario result still produced. |
| Annual cost with `start_month = 0` | Accrued monthly from `t = 1` (`max(s,1)`); month 0 carries no recurring cost. |
| Quarterly/annual costs | Accrued evenly (section 4); documented simplification. |
| Escalation | Per item anniversary; `g = 0` by default. |
| Discount rate unset | `npv = null`; not shown. |
| Very large numbers | Decimal handles up to `numeric(18,2)` (9.99e15); inputs beyond limits rejected by validation. |
| Rounding differences | Totals are computed unrounded then rounded once; rows may differ by cents (section 1). |
| Capacity benefits | Reported separately, excluded from ROI/payback/NPV. |
| Same input twice | Identical output and `input_hash`; analysis may be reused instead of duplicated `[NEED: confirm]`. |
| Stale result | Analysis `case_revision` <> case revision: shown as stale, blocks approval and final reports. |
| Zero horizon items / empty scenario list | Not possible; the three standard scenarios always exist. |

## 11. Worked examples (test fixtures)
Case: `N = 36`, no discount rate.
- Cost 1: one-time 120,000 at `t = 0`.
- Cost 2: recurring 4,000 monthly, `s = 1`, no escalation.
- Benefit: `time_x_rate`, `V = 2,000` cases/month, `q = 15` min, `r = 40` per hour, `rho = 0.7`, `s = 1`, `m = 3`, `include_in_roi = true`.
Run-rate benefit = `2,000 * (15/60) * 40 * 0.7 = 14,000` per month. Ramp factors: months 1, 2, 3.. = 1/3, 2/3, 1, ...

### 11.1 Expected
- `sum R = 1/3 + 2/3 + 34 = 35` -> `TB = 14,000 * 35 = 490,000`.
- `Total recurring = 4,000 * 36 = 144,000`; `TC = 120,000 + 144,000 = 264,000`.
- `Net benefit = 490,000 - 264,000 = 226,000`; `ROI = 226,000 / 264,000 = 0.856061` (85.6%).
- Monthly net: `t1 = 4,666.67 - 4,000 = 666.67`; `t2 = 9,333.33 - 4,000 = 5,333.33`; `t >= 3: 10,000`.
- `S(0) = -120,000; S(1) = -119,333.33; S(2) = -114,000; S(3) = -104,000; S(13) = -4,000; S(14) = +6,000`.
- Payback `= 13 + 4,000 / 10,000 = 13.40` months.
- Annual: Y1 costs 168,000 (120,000 + 48,000), benefits 154,000 (`14,000 * (1/3 + 2/3 + 10)`), net -14,000, cumulative -14,000. Y2 costs 48,000, benefits 168,000, net 120,000, cumulative 106,000. Y3 same, cumulative 226,000.

### 11.2 Worst (default factors: benefits x 0.6, costs x 1.2, delay 2 months)
- Benefit run-rate `8,400`; start `s = 3`; ramp factors: t3 = 1/3, t4 = 2/3, t5..t36 = 1 -> `sum R = 33`; `TB = 8,400 * 33 = 277,200`.
- One-time `144,000`; recurring `4,800 * 36 = 172,800`; `TC = 316,800`.
- `Net benefit = -39,600`; `ROI = -0.125` (-12.5%); `S(36) < 0` -> `payback_status = not_reached`.

### 11.3 Best (benefits x 1.2, costs x 0.9)
- Run-rate `16,800`; `TB = 16,800 * 35 = 588,000`.
- One-time `108,000`; recurring `3,600 * 36 = 129,600`; `TC = 237,600`.
- `Net benefit = 350,400`; `ROI = 1.474747` (147.5%).
- Net: `t1 = 2,000; t2 = 7,600; t >= 3: 13,200`; `S(3) = -85,200`; `S(9) = -6,000`; `S(10) = +7,200`; payback `= 9 + 6,000 / 13,200 = 9.45` months.
Ordering: worst (-39,600) <= expected (226,000) <= best (350,400). OK.

### 11.4 Sensitivity sample (expected, benefit `volume` +/-20%)
`volume x 0.8` -> `TB = 392,000`, net `128,000`; `volume x 1.2` -> `TB = 588,000`, net `324,000`; swing `196,000`. Breakeven benefit multiplier `= 264,000 / 490,000 = 0.5388`.

### 11.5 Edge fixtures
(a) costs absent, benefit as above -> scope `benefit_only`, ROI `null`, payback `immediate`. (b) benefits absent -> scope `cost_only`, ROI `-1`, `no_benefit`. (b2) nothing accepted -> `422 model.empty`. (c) benefit run-rate 3,000 with costs as 11.1 -> net negative, `not_reached`. (d) Annual 12,000 licence from `t = 1` with 5% escalation: year 2 monthly = 1,050. (e) Variable cost: LLM usage `V = 2,000` cases/month, `u = 0.35`, no ramp: `C = 700` per month, 25,200 over 36 months; with `volume_multiplier` 1.2 -> 840 per month, 30,240. (f) Variable one-time cost: `Q = 50,000` documents x `u = 0.10` = 5,000 at `s = 0`.

## 12. Engine interface (for Stage 2+ design, not implemented)
```
analyse(input: EngineInput) -> EngineResult
  EngineInput:  config{N, discount_rate?}, cost_items[], benefit_items[], scenarios[{kind,name,adjustments[]}], sensitivity{drivers[], low, high}
  EngineResult: engine_version, input_hash, analysis_scope, scenarios[{kind, metrics, cashflow[0..N], annual[]}], sensitivity[], warnings[]
```
`input_hash` = SHA-256 of canonical JSON (sorted keys, Decimals as normalised strings). `engine_version` follows semver; any formula change bumps it and old analyses keep their stored version. The `finance` package has no I/O and no imports from the rest of the application.

## 13. Mapping from POC 4 estimates (Integrated Mode)
POC 4 provides percent reductions in time/effort per case (0-100), optional `monthly_volume`, `time_minutes_per_case`, `effort_minutes_per_case`, `labour_cost_per_hour`. Mapping for the **expected** model (proposed, user confirms; `ai_estimate`):
`V = monthly_volume`; `q = time_minutes_per_case * time_reduction_pct / 100` (expected scenario); `r = labour_cost_per_hour`; `rho` default `[NEED: finance owner, OQ-5]`. Conservative/optimistic scenarios map to worst/best through the ratio of their `q` to the expected `q` applied as `benefit_multiplier` on that benefit. POC 4's own `monthly_cost_saved` is used only as a cross-check (warning when it differs from the engine's run-rate by more than 5%). If any of volume, minutes or rate is missing, no benefit amount is created and the Benefit Modeller / user must supply it.
