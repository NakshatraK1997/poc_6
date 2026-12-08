# PowerPoint and Excel exports (final stage)

Request: `POST /api/business-cases/{id}/reports` with `formats: ["json","md","pptx","xlsx"]` (default stays `json`,`md`); download: `GET /api/reports/{id}/download?format=pptx|xlsx`. Generation re-uses the report pipeline (async, polling, verified figures); an export that cannot be built fails the report instead of producing a partial file. Both files are built from `reports.content` and the stored `financial_analyses` rows - nothing is recalculated or estimated by the exporter (`app/exports/`).

## PowerPoint (`app/exports/pptx_export.py`)
Title; Executive summary (KPI cards); Business problem; Proposed AI solution; Implementation approach (start months of accepted cost items); Cost breakdown + cost summary chart; Expected benefits + totals; ROI, NPV and payback + cumulative cash-flow chart (stored monthly values); Best / expected / worst scenarios (table + chart); Sensitivity; Risks; Key assumptions; Sources, evidence and estimation ranges; Pricing/benchmark references used; Recommendations and limitations; Approval requirements. Tables paginate (max 7 rows per slide); long cells are shortened with "..." (full text is in the workbook and the Markdown/JSON report). Every slide is marked DRAFT with the report version, analysis id and engine version.

## Excel (`app/exports/xlsx_export.py`)
| Sheet | Content |
|---|---|
| Summary | Headline results (formulas), narrative, reconciliation status |
| Inputs | Horizon, discount rate, volume drivers (blue on yellow = input) |
| Costs / Benefits | Base item parameters as input cells + evidence, confidence, range, sources |
| M_Worst / M_Expected / M_Best (+ custom) | Per-scenario model: scenario factors (inputs) x base inputs -> monthly series by formula, totals, ROI, NPV, payback |
| CashFlow | Monthly and annual cash flow, expected case (links) |
| Scenarios | Comparison and delta vs expected (links) |
| Sensitivity | Stored engine output, marked as **not recalculated in Excel** |
| Reconciliation | Python engine value (stored), workbook formula value, difference, OK/CHECK per scenario and measure, overall status |
| Sources | Assumptions, evidence per item, reference rows cited |

Scenario factors come from the engine's own `apply_scenario`, so changing a base input in `Costs`/`Benefits` flows through every scenario sheet. Formulas implement the engine's rules (one-time vs recurring, quarterly/annual divisors, yearly escalation steps, variable-cost ramp, benefit ramp and capture rate, ROI = net/total costs, payback by interpolation, monthly-compounded NPV).

## How the workbook is reconciled
1. In the file: `Reconciliation` compares each stored engine result with the live formulas (tolerance 0.01 for money/months, 0.000001 for ROI because the engine rounds to those precisions).
2. In the tests: `tests/final/xl_eval.py` is an independent evaluator of the exporter's formula subset; `tests/final/test_exports.py` and `test_financial_verification.py` assert all 27 measures (9 x worst/expected/best) and every monthly cash-flow row match the stored Decimal results, including a case with a discount rate, delay, extra ramp, quarterly/annual costs, token-style variable costs and capacity benefits.
3. **Not done:** recalculation in real Excel or LibreOffice (neither is installed on the build machine) and visual rendering of the deck. Open both files once in Office before client use.
