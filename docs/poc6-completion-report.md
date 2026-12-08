# POC 6 - completion report (final stage, 2026-12-07)

**Readiness: NOT complete for client use. Ready for internal review / pilot with the limitations below.** The mandatory item "authorised approval" cannot be delivered safely (no authentication); it is documented, not faked. Live LLM validation did not succeed with the configured model (section 4).

## 1. Requirement matrix
| # | Requirement | Existing | New | Test evidence | Remaining limitation |
|---|---|---|---|---|---|
| 1 | Five agents via frontend; Pipeline page | Agents, orchestrator, checkpoints, resume, cancel | Pipeline retry endpoint; `auto_accept` refused by default; pages `/pipeline`, `/review`, `/scenarios` (run, monitor, history, checkpoints, accept/reject/edit, retry) | `tests/final/test_review_and_pipeline.py` (12), frontend `pipeline`, `proposalReview`, `scenarioReview` tests | UI not exercised against a live backend |
| 2 | Pricing & benchmark libraries | Item fields for source/confidence/range | Migration 0007, `/reference-data*`, token calculator, agent snapshot + citation + range rules, `/libraries` page | `test_reference_data.py` (22), `test_agent_references.py` (9) | Libraries ship empty by design; amounts without a row are unconfirmed `ai_inferred` estimates; reference value vs item value consistency is not machine-checked |
| 3 | Financial modelling | Decimal engine | None (formulas untouched); verification tests | `test_financial_verification.py` (4): one-time/recurring, token-style variable costs with ramp, benefit ramp/capture, capacity benefits, NPV, scenarios, sensitivity | Engine defaults still need finance sign-off (OQ-5/6) |
| 4 | PowerPoint | Report content with refs | `app/exports/pptx_export.py` (15+ slides, charts from stored values) | `test_exports.py`: sections, every figure traceable to stored report, bounds, chart = stored cash flow | Not rendered visually (no Office/LibreOffice); long cells shortened |
| 5 | Excel | Stored results | `xlsx_export.py`: live formulas, input cells, scenario sheets, Reconciliation sheet | `test_exports.py` + `test_financial_verification.py`: 27 measures and 37 monthly rows reconcile; editing an input changes results | Reconciled with an independent evaluator, not real Excel; sensitivity is stored output |
| 6 | Review & approval | Proposal accept/reject, locked cases | `/approvals/authority`, `/review-status`, `POST /approvals` always 403, drafts watermarked, `/signoff` page (read-only) | tests above + `PATCH status=approved` rejected | **Approval and sign-off not implemented**: needs individual authentication and roles (`docs/approval-and-authorisation.md`) |
| 7 | Frontend | 9 pages | Stepper, 5 new pages, pptx/xlsx downloads | 65 new vitest tests | - |
| 8 | Validation | 655 + 49 tests | see section 2-4 | see below | POC 4 live not run |

## 2. Test counts
- Backend: **716 passed, 3 skipped** (2 opt-in live tests + 1 sample-saving test); baseline 655. New: 61 across `tests/final/` plus adjustments to existing fixtures.
- Frontend: **114 passed** (baseline 49); `tsc --noEmit` clean; `npm run build` succeeds.
- Existing tests changed (not weakened): agent fixtures now carry an estimation range (new rule), report section list includes `traceability`, table/migration counts for migration 0007, Stage 3 client fixture sets `ALLOW_DEMO_AUTO_ACCEPT`.

## 3. Files, database, dependencies
- Database: migration `supabase/migrations/0007_reference_data.sql` (table `reference_data`, RLS, grants, trigger). Applied only to throwaway local PostgreSQL in tests; **not applied to Supabase** `[NEED: owner applies it]`.
- Dependencies (approved): `python-pptx`, `openpyxl` in `backend/requirements.txt`. No frontend dependency added.
- Backend: `app/exports/*`, `services/{reference,review}_service.py`, `routers/{reference,approvals}.py`, changes in `agents/{common,cost_modeller,benefit_modeller}.py`, `services/{agent_context,pipeline_service,report_service}.py`, `routers/{agents,reports}.py`, `config.py`, `db.py`, `models/{enums,orm}.py`.
- Frontend: see the stepper/pages listed in the README; docs: `docs/{poc6-gap-analysis,poc6-completion-report,reference-data,exports,approval-and-authorisation}.md`.

## 4. Live vs mocked testing
- **Mocked (all but two tests):** FakeLLM and a fake POC 4 transport.
- **Live LLM (run, synthetic case, provider from `backend/.env`):** Scoper, Cost and Benefit Modeller **failed** validation twice (invalid enum value; truncated/non-JSON output at the 8192-token output limit). They failed cleanly: no case data changed, errors stored. Risk & Sensitivity and Output Builder were therefore **not reached live**. A second run with `LLM_MAX_OUTPUT_TOKENS=16000`: **Scoper and Benefit Modeller succeeded** (each needed the one allowed retry); **Cost Modeller failed** (fixed costs without an amount, rejected by validation, no case change). Because cost items were missing the pipeline stopped before analysis, so Risk & Sensitivity and Output Builder were never run live. Live status: 2 of 5 agents verified, 3 not. The first-pass model failures show that the configured model is marginal for strict JSON; `LLM_MAX_OUTPUT_TOKENS` must be raised from the 4096 in `.env`.
- **Live POC 4:** not run - `POC4_BASE_URL` is not configured; no authorised instance available. Opt-in test exists (`RUN_LIVE_POC4=1`).

## 5. Export examples
`docs/examples/sample-business-case-report.{pptx,xlsx,md}` (synthetic fixture data; marked DRAFT).

## 6. Open items before client use
1. Authentication + roles + approvals API (OQ-1). 2. Open both Office files once in Excel/PowerPoint. 3. Get a model that passes the agents' schema live (or tune prompts/limits) and re-run the live test. 4. Apply migration 0007 to the target database. 5. Enter verified library data. 6. Finance sign-off of scenario defaults.
