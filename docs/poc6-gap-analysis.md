# POC 6 - Gap analysis and implementation plan (final stage)

Baseline measured before any change (2026-12-07): backend `pytest` 655 passed (about 2.5 min, throwaway local PostgreSQL), frontend `vitest` 49 passed, `tsc --noEmit` clean.

## 1. Gap analysis

| # | Requirement | Already implemented (reused unchanged) | Gap |
|---|---|---|---|
| 1 | Five agents through the frontend; Pipeline page | All five agents, persisted orchestrator, review checkpoints `scope_review` / `item_review` / `risk_review`, `resume`, `cancel`, agent history (`/pipeline-runs`, `/agent-runs`, `apply`, proposal `review` endpoints) | No frontend for any agent or pipeline. No endpoint to retry a failed pipeline or agent. Costs/Benefits pages show proposals but have no accept / reject / edit review flow. |
| 2 | Pricing and benchmark libraries | Items carry `source_refs`, `confidence`, `evidence_type`, `rationale`, `uncertainty_low/high_rate` | No library tables, API, UI or agent input. Agents cannot cite a reference. No deterministic token-cost calculator. Range is optional on agent proposals. |
| 3 | Financial modelling | Decimal engine: one-time/recurring, variable (volume x unit), ramp, capture rate, ROI, NPV, payback, 3 scenarios, sensitivity | Needs an explicit verification test per requirement (token cost, ramp, NPV, scenario ordering). Formulas are **not** changed. |
| 4 | PowerPoint export | JSON / Markdown report built only from stored results, with a `ref` per figure | No `.pptx`. Needs `python-pptx` (approved). |
| 5 | Excel export | Stored cash flow, annual summary, sensitivity, `analyses.input_snapshot` | No `.xlsx`, no live formulas, no reconciliation. Needs `openpyxl` (approved). |
| 6 | Human review and approval | `approvals` table (migration 0005, unused), `finalize` requires status `approved`, X-Actor stored as unverified | No user authentication exists (shared API key only), so no individual can be authorised to approve. Approval **must not** be implemented insecurely. |
| 7 | Frontend completion | Cases, Costs, Benefits, Assumptions, Analysis, POC 4 import, Reports, Settings | Missing: workflow stepper, AI Analysis / Pipeline, Proposal Review, Scenario & risk review, Libraries, Review status page, pptx/xlsx downloads. |
| 8 | Final validation | 655 + 49 tests | New tests for every item above, a live-LLM test (opt-in), POC 4 live test (needs `POC4_BASE_URL`), workbook reconciliation. |

## 2. Decisions

| ID | Decision | Reason |
|---|---|---|
| D1 | One generic table `reference_data` (migration 0007) with a `library` column (8 libraries). No seed rows. | The brief forbids hardcoded or invented prices/benchmarks. Empty until a human enters verified or manual data. |
| D2 | `verification_status` is `unverified` or `verified`; both are usable, but unverified values cap proposal confidence below `high`. The flag is data curation, **not** approval authority. | "Allow manual configuration where verified data is unavailable". |
| D3 | Agents may cite a library row through `source_refs` type `reference`; the Stage 3 prompts and output schemas keep their shape. Added: reference rows in the snapshot, citation checks, range required, prompt version bump. | Preserve Stage 3 behaviour, extend traceability. |
| D4 | Token cost is calculated by a deterministic Decimal calculator endpoint, never by the LLM. | AI never calculates. |
| D5 | Excel: per-scenario model sheets with live formulas from the engine's adjusted inputs; a `Reconciliation` sheet compares the workbook with stored engine results. Sensitivity is stored engine output (labelled). Tests evaluate the formulas with an independent evaluator because LibreOffice/Excel are not installed here. | Meets "working formulas" and "reconcile" without changing the engine. |
| D6 | Approval: the API reports `approval_authority: unavailable`, refuses `POST /approvals` with 403, and exposes a read-only review-readiness checklist. Final sign-off stays blocked. Documented as a limitation and as the next step (Supabase Auth or SSO, roles, an approvals API). | Do not treat the shared key or the X-Actor header as authentication. |
| D7 | Retry of a failed pipeline = a new pipeline starting at the failed step (`POST /pipeline-runs/{id}/retry`). | Reuses `from_agent`; keeps history. |

## 3. Plan (incremental, each step tested before the next)
1. Migration 0007 + reference-data API + calculator + tests.
2. Agent snapshot/citation/range changes + tests.
3. Pipeline retry + review-readiness / approvals refusal + tests.
4. `.pptx` export + tests. 5. `.xlsx` export + reconciliation + tests.
6. Frontend: stepper, Pipeline, Proposal Review, Libraries, Review status, downloads + tests.
7. Financial verification tests; live LLM test; POC 4 check; full suites; tsc; build.
8. README, docs, completion report.
