# AI-Powered Business Case Builder (POC 6)

Create a business case for an AI use case: costs, benefits, ROI, payback and best / expected / worst scenarios, ending in an approvable report. Five AI agents propose inputs and narrative; a **deterministic backend engine** does all arithmetic; humans review and approve.

Two operating modes share one data model, one financial engine and one reporting pipeline:
- **Independent Mode** - the user enters company details, use case, volumes, costs, benefits and assumptions.
- **Integrated Mode** - process details, bottlenecks, accepted automation opportunities and estimated savings are imported from **POC 4 (Process Reimagine Engine)**; imported data is editable, validated and source-traceable.

> **How to keep this file current:** at the end of every stage, update sections 1 (Status), 2 (Stage log), 5 (Repository layout), 6 (Setup), 7 (API summary), 8 (Data model), 10 (Open questions) and 11 (Decisions) in the same change as the work. Rules are in section 13.

---

## 1. Status
| Item | Value |
|---|---|
| Current stage | **Final stage - libraries, PowerPoint/Excel export, review workflow, frontend completion: implemented, awaiting review** (Stage 2 formulas and Stage 3 agent behaviour preserved; see `docs/poc6-gap-analysis.md` and `docs/poc6-completion-report.md`) |
| Next stage | `[NEED: product-owner decision OQ-1]` individual authentication + roles, then the approvals API (see `docs/approval-and-authorisation.md`); docx/PDF export and history/versions not started |
| Implemented code | `backend/` (FastAPI, SQLAlchemy, `finance/` engine, `agents/`, `exports/`), `frontend/` (React), `supabase/migrations/` (7 SQL files); see section 6 |
| Last updated | 2026-12-07 (final stage) |
| Database | Schema `poc6` created by the project owner in Supabase. Migrations 0001-0007 are written and verified on a disposable local PostgreSQL; **never applied to Supabase by this work** `[NEED: owner applies 0007_reference_data.sql to the intended database]` |
| Approved by | `[NEED: reviewer name / date once Stage 1 is approved]` |

## 2. Stage log
| Stage | Scope | Status | Date | Key outputs |
|---|---|---|---|---|
| 1 | Requirements, architecture, database, API, agent and financial-model design | Complete, awaiting review | 2026-12-07 | `docs/` (7 design documents + index) |
| 2 | Migrations (20 tables), backend foundation, case/input/cost/benefit/assumption API, deterministic `Decimal` financial engine, tests | Implemented, awaiting review | 2026-12-07 | `supabase/migrations/`, `backend/app/`, `backend/tests/` |
| 3 | Scoper, Cost, Benefit, Risk & Sensitivity, Output Builder agents; persisted orchestrator with review checkpoints; analysis/validate/proposal-review/pipeline endpoints; env-configured LLM layer; no schema change | Implemented, awaiting review | 2026-12-07 | `backend/app/agents/`, `app/services/{llm,structured,agent_*,pipeline_*,proposal_*,analysis_*}.py`, `backend/tests/agents/` (575 backend tests pass in total) |
| 4 | POC 4 import (read-only), reports (json/md), async generation | Implemented | 2026-12-07 | `app/adapters/poc4.py`, `app/services/{import,report}_service.py` |
| 5 (final) | Pricing/benchmark libraries + token calculator, agent traceability, pipeline retry, PPTX/XLSX export with reconciliation, approval-authority statement and review checklist, frontend workflow pages | Implemented, awaiting review | 2026-12-07 | `docs/poc6-completion-report.md` |

### Stage 1 summary (2026-12-07)
- Inspected the repository: `D:\poc_6` was empty; `D:\POC_4` is the only related project (FastAPI + Pydantic, Supabase Postgres, React/Vite/Tailwind, no authentication).
- Produced the design documents listed in section 3.
- Nothing implemented: no frontend, API, agents, migrations or financial engine; no dependencies added; no existing application changed.

### Stage 1 - design review round 1 (2026-12-07)
Documentation-only corrections to `docs/` (no code, SQL or migration written):
1. Financial validation: one scope rule (`empty` / `cost_only` / `benefit_only` / `combined`) now used by the financial model, API, agents and workflows.
2. Variable costs: `cost_items` gains `cost_method` (`fixed` | `volume_x_unit`), `unit_cost`, volume / quantity fields and a ramp; formulas added.
3. Table creation order and FK dependencies documented (section 1.1 of the database design); partial unique indexes and completeness CHECKs corrected.
4. Initial-POC security approach: shared API key, trusted network, unverified actor, service-role key backend-only, RLS with no anon policies, phase 2 Supabase Auth.
5. Consistent source references (`import_item_id`, `agent_run_id`, `source_refs`) on all proposal-capable tables and agent outputs; `opportunity_ref` and `usage_driver_key` removed.
6. ER diagram cardinalities corrected (optional FKs, missing relationships).
7. Asynchronous report generation: statuses `queued`/`generating`/`draft`/`final`/`superseded`/`failed`, polling, retry.
8. Authoritative input-constraint table (`financial-model.md` 9.3) mirrored by database CHECKs.
Not verified: Mermaid diagrams were not rendered; worked examples are hand-calculated.

(Add one summary block per stage below this line, newest first, each with: scope, files changed, decisions, tests run, what was not done, `[NEED]` items.)

## 3. Documentation
| Document | Summary |
|---|---|
| [docs/README.md](docs/README.md) | Documentation index |
| [docs/requirements.md](docs/requirements.md) | Goals, findings, FR/NFR, scope, open questions |
| [docs/system-architecture.md](docs/system-architecture.md) | Components, decisions, data/calculation/integration flows, security |
| [docs/database-design.md](docs/database-design.md) | 20 tables, constraints, ER diagram, POC 4 mapping |
| [docs/api-design.md](docs/api-design.md) | REST contracts for all features |
| [docs/agent-design.md](docs/agent-design.md) | Five agents and orchestration |
| [docs/financial-model.md](docs/financial-model.md) | Formulas, scenarios, edge cases, worked examples |
| [docs/workflows.md](docs/workflows.md) | Both modes, pipeline, approval, report, history, error paths |

## 4. Architecture at a glance
```
React + Vite + Tailwind (frontend)            [planned]
        |  HTTP /api
FastAPI (backend)                              [planned]
   routers/   business cases, items, imports, agents, analysis, scenarios, approvals, reports, history
   agents/    scoper, cost_modeller, benefit_modeller, risk_sensitivity, output_builder
   services/  llm, structured retry, validation, import, pipeline, report, history
   adapters/  poc4 (HTTP), json_file, future POCs
   finance/   pure-Python Decimal engine (no I/O, no LLM)
        |                         |                      |
Supabase (Postgres)        Groq / Gemini / custom     POC 4 API (read-only)
```
Agent pipeline: Scoper -> (Cost Modeller + Benefit Modeller) -> engine -> Risk & Sensitivity -> engine (all scenarios) -> Output Builder.

Design principles: AI proposes, Python validates, humans decide; agents never output totals; one data model for both modes; imports are snapshots with field-level traceability; analyses and reports record the case revision they used and become stale on change.

## 5. Repository layout
```
poc_6/
  README.md
  docs/                      design documents + poc6-gap-analysis, poc6-completion-report, reference-data, exports, approval-and-authorisation
  supabase/migrations/       0001-0007 (0007 = reference_data)
  backend/app/
    main.py config.py db.py security.py errors.py migrations.py
    routers/                 business_cases items agents analysis proposals imports reports reference approvals
    services/                case item agent pipeline proposal analysis import report reference review llm ...
    agents/                  scoper cost_modeller benefit_modeller risk_sensitivity output_builder
    finance/                 Decimal engine (unchanged formulas)
    exports/                 pptx_export xlsx_export context engine_input
    adapters/poc4.py
  backend/tests/             api agents finance stage4 final (+ test_database.py)
  frontend/src/              pages components lib test
```

## 6. Setup and commands
Run everything from `backend/` (Python 3.12). Dependencies are listed in `backend/requirements.txt`.

| Task | Command |
|---|---|
| Install | `pip install -r requirements.txt` |
| Configure | copy `.env.example` to `.env` and fill it in (never commit `.env`) |
| Verify database connection and that the app targets `poc6` (read-only) | `python scripts/verify_db.py` |
| Preview migrations | `python scripts/migrate.py --dry-run` |
| Apply migrations (prints the target first; only against the intended development database) | `python scripts/migrate.py --yes` |
| Run the API | `uvicorn app.main:app --reload` (health: `GET /api/health`; all other routes need `X-API-Key`) |
| Test | `python -m pytest` - database tests start a throwaway local PostgreSQL (needs the PostgreSQL binaries on `PATH` or `POSTGRES_BIN_DIR`) or use `TEST_DATABASE_URL` (a disposable local database; hosted Supabase hosts are refused) |
| Frontend run / build / test | see section "Frontend" below (`npm run dev`, `npm run typecheck`, `npm test`, `npm run build`) |
| Live LLM test (opt-in, uses `backend/.env`) | `RUN_LIVE_LLM=1 python -m pytest tests/final/test_live_llm.py -s` |
| Keep sample exports (synthetic data) | `SAVE_EXPORT_SAMPLES=<dir> python -m pytest tests/final/test_exports.py -k samples` |

Planned configuration (backend `.env`; never commit real values):
| Variable | Purpose | Status |
|---|---|---|
| `DATABASE_URL` | Postgres connection string, backend only (Stage 2 uses SQLAlchemy, not the Supabase client) | Implemented `[NEED: value from the project owner]` |
| `DB_SCHEMA` | Must be `poc6`; anything else stops startup | Implemented |
| `DEFAULT_CURRENCY` | ISO 4217 code for cases created without a currency (no built-in default) | Implemented `[NEED: decision]` |
| `LLM_PRIMARY_PROVIDER`, `LLM_FALLBACK_PROVIDER`, provider keys and models | LLM wrapper | Planned, as POC 4 |
| `POC4_BASE_URL` | POC 4 API for Integrated Mode | `[NEED: value and access method from POC 4 owners]` |
| `CORS_ORIGINS` | Allowed frontend origins | Implemented |
| `API_KEY` | Shared key required in `X-API-Key` on all `/api` routes except health (min 16 characters) | Implemented (AD-10) |
| `POC4_API_KEY` | Only if POC 4 becomes protected | `[NEED: OQ-4]` |

## 7. API summary
Base `/api`. Full contracts in `docs/api-design.md`.
| Area | Main routes |
|---|---|
| Cases | `/business-cases` (CRUD, clone) |
| Content | `/business-cases/{id}/inputs`, `cost-items`, `benefit-items`, `assumptions`, `risks` |
| Validation | `POST /business-cases/{id}/validate` |
| POC 4 import | `/integrations/poc4/...`, `/business-cases/{id}/imports` (+ items, apply, refresh, trace) |
| Agents | `/business-cases/{id}/pipeline-runs`, `/agent-runs` (async, `202` + polling) |
| Analysis | `/business-cases/{id}/analysis`, `/analyses/{id}/cashflow`, `/sensitivity`, `analysis/preview` |
| Scenarios | `/business-cases/{id}/scenarios` |
| Documents | `POST /business-cases/{id}/documents` (PDF/DOCX/TXT upload; extraction stored as proposed inputs) |
| Approvals / Reports / History | `/approvals`, `/reports`, `/history`, `/versions` |
Status: **implemented** (see the Stage notes below and `docs/exports.md`, `docs/reference-data.md`, `docs/approval-and-authorisation.md`). Added in the final stage: `/reference-data*`, `/calculators/llm-usage`, `/pipeline-runs/{id}/retry`, `/approvals/authority`, `/business-cases/{id}/review-status`, `POST /business-cases/{id}/approvals` (interim sign-off with a typed, unverified approver name), report formats `pptx` and `xlsx`.

UI simplification (2026-12-08): the frontend is now a five-stage workflow (upload, extract & review, AI analysis, financial analysis, report) with a five-entry sidebar; see [docs/poc6-ui-simplification.md](docs/poc6-ui-simplification.md).

## 8. Data model summary
21 tables in schema `poc6`: the 20 designed tables `business_cases`, `case_inputs`, `cost_items`, `benefit_items`, `assumptions`, `risks`, `scenarios`, `scenario_adjustments`, `pipeline_runs`, `agent_runs`, `financial_analyses`, `scenario_results`, `cashflow_periods`, `sensitivity_results`, `poc_imports`, `poc_import_items`, `approvals`, `reports`, `case_events`, `case_versions`. plus `reference_data` (migration 0007, final stage) = 21 tables. Details and ER diagram: `docs/database-design.md`. Status: **migrations 0001-0007 exist and are tested on a disposable PostgreSQL.**

## 9. Financial model summary
Monthly series over a 12-60 month horizon (default 36), `t = 0` = go-ahead.
- Total costs = initial investment + recurring costs; total benefits = monthly benefits with ramp-up and capture rate.
- Net benefit = benefits - costs; ROI = net benefit / total costs; payback = first month cumulative net cash flow >= 0 (interpolated).
- Scenarios are adjustments over the expected case (default worst: benefits x0.6, costs x1.2, 2-month delay; best: benefits x1.2, costs x0.9; **defaults need finance sign-off**).
- Worked example (36 months, 120,000 upfront, 4,000/month, 14,000/month run-rate benefit): expected ROI 85.6%, payback 13.4 months. Full formulas and test fixtures: `docs/financial-model.md`.

## 10. Open questions
| ID | Question | Owner | Status |
|---|---|---|---|
| OQ-1 | Approve initial-POC security (shared API key, trusted network, unverified actor, Supabase Auth in phase 2) or require login now | Product owner | Proposed, awaiting approval |
| OQ-2 | Confirm POC 4 stack and LLM wrapper reuse (copy / shared package) | Tech lead | Open |
| OQ-3 | Same Supabase project as POC 4 or separate | Tech lead | Open |
| OQ-4 | POC 4 deployed URL and access method | POC 4 owners | Open |
| OQ-5 | Default scenario factors, horizon, discount rate, capture rate | Finance owner | Open |
| OQ-6 | Are capacity (non-cash) benefits counted in ROI | Finance owner | Open |
| OQ-7 | Report branding and PDF need | Product owner | Open |
| OQ-8 | Stable POC 4 export endpoint for POC 6 | POC 4 owners | Open |
Also open: default currency, approved LLM provider/model, whether reports need approval before finalising. Move answered items to section 11 with the decision and date.

## 11. Decisions
| # | Decision | Date | Status |
|---|---|---|---|
| AD-1 | Mirror POC 4 stack | 2026-12-07 | Proposed, pending OQ-2 |
| AD-2 | Relational tables for financial data, JSONB only for snapshots and agent I/O | 2026-12-07 | Proposed |
| AD-3 | Deterministic `Decimal` engine; no LLM arithmetic | 2026-12-07 | Proposed |
| AD-4 | Agents return parameters; proposals need human acceptance | 2026-12-07 | Proposed |
| AD-5 | Asynchronous agent runs via background tasks, state in the database | 2026-12-07 | Proposed |
| AD-6 | POC 4 integration over HTTP adapter with snapshots; JSON-file fallback | 2026-12-07 | Proposed |
| AD-7 | Optimistic concurrency via `revision`; stale analyses/reports | 2026-12-07 | Proposed |
| AD-8 | Scenarios as adjustments over the expected model | 2026-12-07 | Proposed |
| AD-9 | Percentages stored as fractions; POC 4 0-100 converted on import | 2026-12-07 | Proposed |
| AD-10 | Initial POC: shared API key + trusted network, unverified actor, service-role key backend-only; user auth in phase 2 | 2026-12-07 | Proposed (revised) |
| AD-11 | Cost model supports fixed and volume x unit costs | 2026-12-07 | Proposed |
| AD-12 | Analysis scope rule: partial analyses allowed, approval/report need `combined` | 2026-12-07 | Proposed |
| AD-13 | Reports generated asynchronously with pollable status | 2026-12-07 | Proposed |
| AD-14 | Tables in schema `poc6`; completeness CHECKs apply to accepted rows only | 2026-12-07 | Proposed |
Mark each "Approved" with the reviewer and date at review. Full rationale: `docs/system-architecture.md` section 4.

## 12. Known limitations and risks
- Approval and sign-off are NOT available: there is no individual authentication (shared API key, free-text `X-Actor`). See `docs/approval-and-authorisation.md`.
- PowerPoint layout was not visually rendered and the workbook was not recalculated in real Excel/LibreOffice (not installed); formulas are reconciled with an independent evaluator (`docs/exports.md`).
- Pricing/benchmark libraries ship empty; agent amounts without a library row or user source are unconfirmed `ai_inferred` estimates.
- Worst/best default factors are proposals, not finance policy.
- POC 4 estimates are AI-generated and not guarantees; imported values are labelled `ai_estimate`.
- POC 4 contains no implementation-cost data; costs must always be entered or modelled in POC 6.
- Background tasks are lost on restart (runs are marked failed at startup); revisit if load grows.
- Worked-example scenario figures were calculated by hand and must be re-verified against the engine in its stage.

## 13. Rules for updating this README
1. Update it in the same change as the stage's work; never leave it describing an older state.
2. Status (section 1): set the stage, date, and "implemented code" honestly; do not mark a stage complete until its checks have run.
3. Stage log (section 2): add one summary block per stage - scope, files changed, decisions, tests run with results, what was **not** done, `[NEED]` items.
4. Replace `[NEED]` markers only with verified facts; never fill a gap with a guess.
5. Add run/test/lint commands to section 6 only after they have been run successfully.
6. Keep API, data model and layout sections in step with the code (mark each item implemented / planned).
7. Never put secrets, keys or personal data in this file.
8. Per the working rules, handoffs live in `handoffs/` and are not committed; this README holds durable project state, not session progress.

### Stage completion checklist (copy into each stage's summary)
- [ ] Scope agreed and approved
- [ ] Work implemented / documented
- [ ] Tests, lint and type checks run (results recorded)
- [ ] Docs in `docs/` updated and cross-consistent
- [ ] This README updated (sections 1, 2, 5-11)
- [ ] Open questions and `[NEED]` items listed
- [ ] Reviewer approval recorded

## Frontend (POC 6 dashboard)

React + TypeScript + Vite + Tailwind + TanStack Query in `frontend/`.

```
cd frontend
npm install
cp .env.example .env     # optional: VITE_DEV_API_TARGET=<backend URL> for the dev proxy
npm run dev              # then open Settings and enter the API base URL and X-API-Key
npm run typecheck && npm test && npm run build
```

The API key is entered in Settings, held in sessionStorage and sent only as `X-API-Key`. Never put it in a `VITE_*` variable.


---

## Stage 3 notes
- **Run an agent / pipeline:** `POST /api/business-cases/{id}/pipeline-runs` (202) then poll `GET /api/pipeline-runs/{id}`; it pauses at `scope_review`, `item_review`, `risk_review`; continue with `POST /api/pipeline-runs/{id}/resume`. Single agents: `POST /api/business-cases/{id}/agent-runs`, apply proposals with `POST /api/agent-runs/{id}/apply`. Analysis: `POST/GET /api/business-cases/{id}/analysis`, `/validate`, `/api/analyses/{id}/cashflow|sensitivity`. Risk/scenario review: `/api/business-cases/{id}/risks|scenarios[/review]`.
- **LLM configuration (all optional until an agent runs; unconfigured -> 503 `llm_not_configured`):** `LLM_PRIMARY_TYPE` (`openai_compatible`|`anthropic`), `LLM_PRIMARY_BASE_URL`, `LLM_PRIMARY_API_KEY`, `LLM_PRIMARY_MODEL`, `LLM_PRIMARY_JSON_MODE`, the same `LLM_FALLBACK_*`, `LLM_TIMEOUT_SECONDS`, `LLM_MAX_OUTPUT_TOKENS`, `LLM_TEMPERATURE`, `LLM_RATE_LIMIT_MAX_WAIT_SECONDS`, `AGENT_RUN_TIMEOUT_SECONDS`, `AGENT_INPUT_MAX_CHARS`, `AGENT_PARALLEL`, `BENEFIT_REALISATION_CAP`. See `backend/.env.example`. `[NEED: approved provider and model]`, `[NEED: finance owner decision on BENEFIT_REALISATION_CAP (OQ-5/6)]`.
- **Implementation deviations from the Stage 1 design:** added `risk_review` checkpoint; per-driver low/high values removed from sensitivity proposals (the engine applies the configured rates); `limitation_codes` added to the Output Builder; AI scenarios are stored as custom "AI worst case"/"AI best case" and only affect the engine once accepted; scoper apply uses `confirm_scope`; clarifying questions force a pause; both modellers failing counts as one failed step.
- **Known limitations:** no `analysis/preview` endpoint; risks/scenarios have list/get/review only; Idempotency-Key cache is in memory and the restart sweep assumes one worker; POC 4 `import_context` is always null; providers are tested with `httpx.MockTransport` only (no live-provider run).

## Stage 4 notes
- **POC 4 import (read-only):** configure `POC4_BASE_URL` (optional `POC4_TIMEOUT_SECONDS`, `POC4_MAX_RETRIES`, `POC4_RETRY_BACKOFF_SECONDS`; see `backend/.env.example`). Endpoints: `GET /api/integrations`, `GET /api/integrations/poc4/documents`, `GET /api/integrations/poc4/analyses/{id}/preview`, `POST|GET /api/business-cases/{id}/imports`, `GET .../imports/{import_id}`, `PATCH .../imports/{import_id}/items/{item_id}` (accept / reject / edit), `POST .../imports/{import_id}/apply`, `GET .../imports/{import_id}/trace/{target_type}/{target_id}`. The adapter issues only `GET` requests to POC 4's documented routes (`/api/documents`, `/api/documents/{id}/analysis`, `/api/analyses/{id}`, `/stage3`, `/stage4`), retries connection errors/timeouts/5xx, and answers 503 `source_unavailable`, 404 or 502 `source_contract_mismatch`.
- **POC 4 numbers are never confirmed savings:** opportunities become *proposed* benefits with no amounts; each POC 4 scenario becomes a *proposed* assumption labelled as an AI estimate; POC 4's `monthly_cost_saved` is kept as reference only. Process steps and simulation inputs become inputs only after the user accepts them. Nothing is applied until the user accepts items and calls apply; existing inputs are never overwritten.
- **Reports:** `POST /api/business-cases/{id}/reports` (202, poll `GET /api/reports/{id}`; `include_narrative:false` is synchronous 201), `GET /api/business-cases/{id}/reports`, `GET /api/reports/{id}/download?format=md|json`, `POST /api/reports/{id}/retry`, `POST /api/reports/{id}/finalize` (needs an `approved` case and a report for the current revision). Statuses: queued, generating (stage narrative / validating / rendering), draft, final, superseded, failed. The narrative comes from the unchanged Stage 3 Output Builder; every figure is a stored result with a `ref` and is re-checked against the database before a report may become a draft.
- **Database:** no migration. Stage 4 uses `poc_imports`, `poc_import_items`, `reports` and `case_events` from migrations 0002/0005.
- **Deviations / known limitations:** `docx` export is not provided (needs the new dependency `python-docx` `[NEED: approval]`); `poc4_file` upload and import `refresh`/diff are not implemented; POC 4 `quantity_saved_per_unit` is not derived from percentages (the user or Benefit Modeller supplies it); there is no approvals API yet, so a case can only become `approved` outside the API and finalisation is unreachable in normal use until Stage 5; pipeline runs do not create reports; case title/description are not copied from the POC 4 process.


## Final stage notes
- **Libraries and calculator:** `docs/reference-data.md`. **Exports:** `docs/exports.md` (request `formats: ["pptx","xlsx"]`, download `?format=`). **Approval limits:** `docs/approval-and-authorisation.md`. **Gap analysis / completion matrix:** `docs/poc6-gap-analysis.md`, `docs/poc6-completion-report.md`.
- **Behaviour changes:** `auto_accept` is refused (403) unless `ALLOW_DEMO_AUTO_ACCEPT=true`; Cost/Benefit proposals must carry an estimation range; prompts are `cost-modeller-2` / `benefit-modeller-2`; reports gain a `traceability` section; migration `0007_reference_data.sql` adds `reference_data`.
- **Frontend routes:** `/pipeline`, `/review`, `/scenarios`, `/libraries`, `/signoff` plus the workflow stepper; tests: `npm test` (114).
- **Tests:** backend 716 passed / 3 skipped (live tests are opt-in); see the completion report for live-test results and limits.
