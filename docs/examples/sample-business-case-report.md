# Invoice automation

*Business case report v1 - generated 2026-12-07T12:58:11.846743+00:00 - currency EUR - analysis cbc5fe34-37ce-4e02-8686-ed5494db7f40*

## Executive summary

Expected ROI is 69.8% with payback in 14.33 months.

**Headline results (expected case)**

| Measure | Value |
|---|---|
| Return on investment (ROI) | 69.8% |
| Net present value (NPV) | Not calculated (no discount rate set on the case) |
| Payback period | 14.33 months |
| Net benefit over the horizon | EUR 201,500.00 |
| Total costs | EUR 288,500.00 |
| Total benefits | EUR 490,000.00 |

## Problem statement

Automate triage of incoming supplier invoices with an LLM.

objectives text.

## Proposed solution

Invoice triage

scope text.

## Implementation costs

costs text.

**Accepted cost items**

| Item | Category | Type | Frequency | Amount | Unit cost | Quantity |
|---|---|---|---|---|---|---|
| Implementation | development | one time | once | EUR 120,000.00 | — | — |
| LLM usage | llm usage | recurring | monthly | — | EUR 0.35 | — |
| Run and support | support maintenance | recurring | monthly | EUR 4,000.00 | — | — |

**Cost totals (expected case)**

| Measure | Value |
|---|---|
| Initial investment | EUR 120,000.00 |
| Recurring costs over the horizon | EUR 168,500.00 |
| Total costs | EUR 288,500.00 |

## Benefits

benefits text.

**Accepted benefit items**

| Item | Type | Method | Quantity saved per unit | Value per unit | Fixed monthly amount | Realisation rate | Treatment |
|---|---|---|---|---|---|---|---|
| Invoice triage time | time saving | time x rate | 15 | EUR 40.00 | — | 70.0% | included in ROI |

**Benefit totals (expected case)**

| Measure | Value |
|---|---|
| Total benefits | EUR 490,000.00 |
| Capacity benefits (not in ROI) | EUR 0.00 |

## ROI, NPV and payback

Calculated by the deterministic financial engine 1.0.0 over 36 months in EUR.

**Results by scenario**

| Scenario | Kind | Total costs | Total benefits | Net benefit | ROI | NPV | Payback |
|---|---|---|---|---|---|---|---|
| Worst | worst | EUR 346,200.00 | EUR 277,200.00 | EUR -69,000.00 | -19.9% | Not calculated (no discount rate set on the case) | not reached within the horizon |
| Expected | expected | EUR 288,500.00 | EUR 490,000.00 | EUR 201,500.00 | 69.8% | Not calculated (no discount rate set on the case) | 14.33 months |
| Best | best | EUR 259,650.00 | EUR 588,000.00 | EUR 328,350.00 | 126.5% | Not calculated (no discount rate set on the case) | 9.88 months |

**Expected case by year (year 1 costs include the initial investment)**

| Year | Costs | Benefits | Net | Cumulative |
|---|---|---|---|---|
| Year 1 | EUR 175,700.00 | EUR 154,000.00 | EUR -21,700.00 | EUR -21,700.00 |
| Year 2 | EUR 56,400.00 | EUR 168,000.00 | EUR 111,600.00 | EUR 89,900.00 |
| Year 3 | EUR 56,400.00 | EUR 168,000.00 | EUR 111,600.00 | EUR 201,500.00 |

## Scenarios

Worst case net benefit is EUR -69,000.00; best case is EUR 328,350.00.

- Best (best): benefit multiplier 1.2; cost multiplier 0.9 - Default factor proposed in financial-model.md section 7; pending finance owner sign-off (OQ-5).
- Expected (expected): no adjustments (base assumptions)
- Worst (worst): benefit multiplier 0.6; cost multiplier 1.2; delay months 2 - Default factor proposed in financial-model.md section 7; pending finance owner sign-off (OQ-5).

## Sensitivity analysis

**Drivers ranked by effect on net benefit**

| Rank | Driver | Parameter | Net benefit (low) | Net benefit (high) |
|---|---|---|---|---|
| 1 | Invoice triage time: quantity_saved | quantity saved | EUR 54,500.00 | EUR 299,500.00 |
| 2 | Invoice triage time: realisation_rate | realisation rate | EUR 54,500.00 | EUR 299,500.00 |
| 3 | Invoice triage time: value_per_unit | value per unit | EUR 54,500.00 | EUR 299,500.00 |
| 4 | Invoice triage time: volume | volume | EUR 54,500.00 | EUR 299,500.00 |
| 5 | Run and support: amount | amount | EUR 230,300.00 | EUR 158,300.00 |
| 6 | Implementation: amount | amount | EUR 225,500.00 | EUR 165,500.00 |
| 7 | Benefit start delay (months) | delay months | EUR 201,500.00 | EUR 159,500.00 |
| 8 | LLM usage: unit_cost | unit cost | EUR 206,400.00 | EUR 194,150.00 |
| 9 | LLM usage: volume | volume | EUR 206,400.00 | EUR 194,150.00 |

## Risks

No accepted risks are recorded for this case.

risks text.

## Assumptions

No accepted assumptions are recorded for this case.

assumptions text.

## Sources, evidence and estimation ranges

**Evidence behind each accepted item (ranges are multipliers of the expected value)**

| Item | Kind | Evidence | Confidence | Estimation range | Sources | Assumptions / rationale |
|---|---|---|---|---|---|---|
| Implementation | cost | ai inferred | medium | 0.8x to 1.3x of the expected value | none - unconfirmed estimate | Typical build effort for this scope. |
| LLM usage | cost | ai inferred | medium | 0.8x to 1.3x of the expected value | case input | Typical build effort for this scope. |
| Run and support | cost | ai inferred | medium | 0.8x to 1.3x of the expected value | none - unconfirmed estimate | Typical build effort for this scope. |
| Invoice triage time | benefit | ai inferred | medium | 0.7x to 1.2x of the expected value | none - unconfirmed estimate | Triage time per invoice drops. |

## Recommendation

Expected net benefit is EUR 201,500.00.

recommendation text.

- Condition: Confirm AI-estimated amounts

## Limitations

- Some inputs are AI estimates.
- 1 assumptions are still proposals and are not included in these results.

## Data sources

- AI agent run: cost_modeller (fake / fake-model, prompt cost-modeller-2)
- AI agent run: benefit_modeller (fake / fake-model, prompt benefit-modeller-2)
- AI agent run: output_builder (fake / fake-model, prompt output-builder-1)

## Approval status

Case status at generation: analysed.

---
All financial figures are results of the deterministic financial engine or accepted model inputs; estimates imported from POC 4 or proposed by AI count only once accepted by a user.
