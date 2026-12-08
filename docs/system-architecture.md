# System Architecture - POC 6 Business Case Builder

Status: Stage 1 design. Stack choices follow POC 4 and are pending approval (requirements OQ-2).

## 1. Design principles
Reused from POC 4 (`D:\POC_4\docs\README.md`) plus POC 6 additions.
- **AI proposes, Python validates.** Pydantic validation, one retry with the error fed back, then fail (502).
- **AI never does arithmetic.** Agents output parameters; the `finance` package computes every figure with `Decimal`.
- **Human in the loop.** Agent proposals and imported AI estimates are `proposed` until accepted; reports need approval.
- **One model, two modes.** Independent and Integrated Mode differ only in where rows come from (`source_type`).
- **Traceable.** Every row knows its origin: user, import item, or agent run.
- **Snapshots, not live links.** Imports copy data; analyses store the case revision and input hash they used.
- **Extensible by ports and adapters.** POC sources plug in through a `SourceAdapter` interface.

## 2. System context
```mermaid
flowchart LR
  User([Analyst / Reviewer / Sponsor]) --> FE[POC 6 Frontend<br/>React + Vite + Tailwind]
  FE -- HTTP /api --> BE[POC 6 Backend<br/>FastAPI]
  BE --> DB[(Supabase Postgres<br/>+ private storage)]
  BE --> LLM[LLM providers<br/>Groq / Gemini / custom]
  BE -- HTTP GET, read-only --> P4[POC 4<br/>Process Reimagine Engine API]
  BE -. future adapters .-> PX[POC n]
```

## 3. Backend components
```mermaid
flowchart TB
  subgraph API[routers/ - HTTP layer]
    R1[cases] --- R2[items] --- R3[imports] --- R4[agents] --- R5[analysis] --- R6[scenarios] --- R7[approvals] --- R8[reports] --- R9[history]
  end
  subgraph SVC[services/ - orchestration and persistence]
    S1[case_service]
    S2[validation]
    S3[import_service]
    S4[pipeline orchestrator]
    S5[report_service]
    S6[history / audit]
    S7[llm wrapper + structured retry]
  end
  subgraph AG[agents/ - AI, no arithmetic]
    A1[scoper] --- A2[cost_modeller] --- A3[benefit_modeller] --- A4[risk_sensitivity] --- A5[output_builder]
  end
  subgraph FIN[finance/ - pure Python, deterministic]
    F1[engine] --- F2[scenarios] --- F3[sensitivity] --- F4[units and rounding]
  end
  subgraph ADP[adapters/ - external POC sources]
    D1[SourceAdapter interface] --- D2[Poc4Adapter HTTP] --- D3[JsonFileAdapter]
  end
  API --> SVC
  S4 --> AG
  S4 --> FIN
  S3 --> ADP
  AG --> S7
  SVC --> DB[(Supabase)]
```
Dependency rule: `finance/` imports nothing from `services/`, `agents/` or the database (pure functions on plain data), so it is trivially testable and cannot call an LLM. `agents/` never import `finance/`; the orchestrator calls the engine between agents.

### Proposed folder layout (not created in Stage 1)
```
poc_6/
  backend/app/
    main.py config.py db.py          # same shape as POC 4
    routers/      business_cases, items, imports, agents, analysis, scenarios, approvals, reports, history
    agents/       scoper, cost_modeller, benefit_modeller, risk_sensitivity, output_builder
    services/     llm, structured, validation, import_service, pipeline, report_service, history
    adapters/     base, poc4, json_file
    finance/      engine, scenarios, sensitivity, money
    models/       schemas (API), agent_io (agent contracts), finance_io
  backend/tests/
  frontend/src/   pages, components, lib
  supabase/schema.sql                # reviewed in Stage 2 as the migration
  docs/
```

## 4. Key architecture decisions
| # | Decision | Alternatives considered | Reason |
|---|---|---|---|
| AD-1 | Mirror POC 4 stack (FastAPI, Supabase, React/Vite/Tailwind). | New stack. | No POC 6 stack exists; consistency, shared know-how, no new dependencies. Pending OQ-2. |
| AD-2 | **Relational tables** for cases, items, scenarios, results. | POC 4 style JSONB columns. | Financial rows need FK integrity, CHECK constraints, per-row provenance and auditing. JSONB only for snapshots and agent I/O. |
| AD-3 | Deterministic engine in `finance/`, `Decimal`, synchronous, ~ms. | LLM or spreadsheet formulas. | Reproducible, testable, auditable (NFR-1). |
| AD-4 | Agents return **parameters**, not results; orchestrator persists them as `proposed` rows. | Agents write final numbers. | Prevents LLM arithmetic and unreviewed numbers entering a report. |
| AD-5 | Agent runs are **asynchronous**: `POST` returns `202` + run id, client polls. FastAPI `BackgroundTasks`, state in `pipeline_runs`/`agent_runs`. | Synchronous like POC 4. | Five LLM calls on free-tier providers can exceed HTTP timeouts. No queue dependency added. Limitation: an in-flight run is lost on restart; startup marks `running` runs `failed`. Revisit if load grows. |
| AD-6 | POC 4 integration over **HTTP via an adapter**, snapshot into `poc_imports`; JSON-file fallback. | Direct DB read of POC 4's Supabase tables; code import. | No schema coupling, works across deployments, adapter pattern supports later POCs. |
| AD-7 | Optimistic concurrency with `business_cases.revision`; analyses and reports record the revision/hash they used and become **stale** on change. | Locks. | Simple, matches POC 4's fingerprint/stale idea. |
| AD-8 | Scenarios are **adjustments over the expected model** (multipliers, delays) rather than three copies of the data. | Three separate item sets. | One source of truth; sensitivity and scenarios use the same mechanism. |
| AD-9 | Percentages stored as fractions (`0.25`), suffix `_rate`; POC 4's `_pct` (0-100) converted on import. | Keep 0-100. | Removes ambiguity inside the engine. |
| AD-10 | **Initial POC: no user accounts.** Backend protected by a shared API key; `actor` is an unverified text value; Supabase service-role key stays in the backend. Phase 2 adds Supabase Auth JWT validation and per-user policies. | Build full auth now. | OQ-1; matches POC 4 (no auth) while closing the open-backend gap; details in section 9. Needs approval. |

## 5. Data flow overview
```mermaid
flowchart LR
  IN[User input<br/>or POC 4 import] --> V[Validate]
  V --> M[(Case model:<br/>inputs, costs, benefits, assumptions)]
  M --> AG[Agents<br/>Scoper -> Cost + Benefit -> Risk]
  AG -- proposals --> RV{User review}
  RV -- accepted --> M
  M --> ENG[Financial engine]
  ENG --> RES[(Scenario results,<br/>cash flows, sensitivity)]
  RES --> OB[Output Builder<br/>narrative only]
  OB --> RP[Report JSON / MD / DOCX]
  RP --> AP{Approval}
```

## 6. Financial calculation flow
```mermaid
flowchart TB
  A[Load accepted items<br/>+ scenarios + config] --> B[Validate: errors block, warnings pass]
  B --> C[Canonicalise to Decimal<br/>units, frequencies, periods]
  C --> D[Build expected monthly series<br/>costs t=0..N, benefits t=1..N]
  D --> E[For each scenario: apply adjustments<br/>multipliers, delay, ramp]
  E --> F[Aggregate: investment, recurring,<br/>benefits, net, cumulative]
  F --> G[Metrics: ROI, payback, NPV, annual totals]
  G --> H[Sensitivity: re-run expected with<br/>one driver at low/high]
  H --> I[Persist analysis + hash<br/>+ engine version]
```
Formulas: `financial-model.md`.

## 7. Agent orchestration (summary)
```mermaid
flowchart LR
  S[1 Scoper] --> CP1{{Checkpoint:<br/>confirm scope}}
  CP1 --> C[2 Cost Modeller]
  CP1 --> B[3 Benefit Modeller]
  C --> CP2{{Checkpoint:<br/>accept items}}
  B --> CP2
  CP2 --> E1[Engine: expected case]
  E1 --> R[4 Risk and Sensitivity]
  R --> E2[Engine: scenarios + sensitivity]
  E2 --> O[5 Output Builder]
  O --> CP3{{Checkpoint:<br/>review report}}
```
Detail: `agent-design.md`.

## 8. POC 4 integration flow
```mermaid
sequenceDiagram
  participant U as User
  participant FE as POC 6 UI
  participant BE as POC 6 API
  participant AD as Poc4Adapter
  participant P4 as POC 4 API
  participant DB as POC 6 DB
  U->>FE: Choose "Import from POC 4"
  FE->>BE: GET /integrations/poc4/documents
  BE->>AD: list_sources()
  AD->>P4: GET /api/documents
  P4-->>AD: documents
  U->>FE: Select document / analysis
  FE->>BE: GET /integrations/poc4/analyses/{id}/preview
  AD->>P4: GET /api/analyses/{id}, /stage3, /stage4
  AD-->>BE: canonical envelope + warnings (stale, unaccepted, missing)
  U->>FE: Confirm selection
  FE->>BE: POST /business-cases/{id}/imports
  BE->>DB: poc_imports (raw snapshot + hash), poc_import_items
  BE-->>FE: import with validation report
  U->>FE: Edit / accept / reject items
  FE->>BE: PATCH import items, POST apply
  BE->>DB: inputs / benefit_items with source_type=import, import_item_id
```
Mapping table: `workflows.md` section 3.

## 9. Security and operations
- Secrets only in backend `.env` (same variables as POC 4 `.env.example`: Supabase, LLM providers; new: `POC4_BASE_URL`, `ENGINE_*` defaults). `[NEED: POC4_BASE_URL and any POC 4 auth from the POC 4 owners]`
### Authentication and access model (initial POC)
Decision AD-10, pending approval.
| Layer | Approach |
|---|---|
| Who can call the API | Every `/api/*` route except `GET /api/health` requires header `X-API-Key` matching the backend setting `API_KEY` (a FastAPI dependency applied to all routers; constant-time comparison; `401` otherwise). The key is a deployment secret, never committed. |
| Browser exposure | A key shipped inside a browser app is **not secret** from anyone who can open the app. The POC therefore also assumes the app and API are reachable only from a trusted network (VPN / internal host / allow-list). The key stops casual or accidental access; it is **not** user authentication. `[NEED: confirm deployment is network-restricted]` |
| Identity | None. `actor` comes from optional `X-Actor`, is stored as text and shown as *unverified*. Consequences: audit entries and approvals record a claimed name only; the four-eyes rule and role checks cannot be enforced; anyone with the key can approve. This is accepted for a POC and stated in the report's approval section. |
| Database access | Backend only, with the Supabase service-role key (bypasses RLS) restricted to schema `poc6`. RLS is enabled on all tables with **no** policies for `anon`/`authenticated`, and no grants for those roles on `poc6`, so the database is unreachable except through the backend. The service-role key and API key are never sent to the frontend, written to logs, reports, agent prompts or `agent_runs`. |
| Outbound | Optional `POC4_API_KEY` (if POC 4 gets protected, OQ-4) and LLM provider keys, backend environment only. POC 4 is called read-only (GET). |
| Transport / CORS | HTTPS in any shared environment; CORS limited to `CORS_ORIGINS`; request size limits (input constraints in `financial-model.md` 9.3); basic per-key rate limiting `[NEED: decide if needed for POC]`. |
| Phase 2 (when real users are needed) | Supabase Auth: frontend sends the user's JWT, backend validates it and derives `actor` and role (`analyst`, `reviewer`, `admin`); `business_cases.owner_id` plus RLS policies; four-eyes enforced; API key kept only for service-to-service calls. The schema already isolates this change (`actor` text columns become verified identities; no model change). |
Risks accepted for the POC: shared-key compromise gives full access; no per-user accountability; approvals are advisory until phase 2.
- RLS enabled on all tables; backend uses the service-role key (POC 4 pattern).
- User-supplied text and imported text are passed to LLMs as delimited data, never as instructions; agent outputs are schema-validated; free text is escaped in reports.
- Logs: run ids, agent names, durations, token counts, error classes. No prompts with customer data at INFO level, no keys.
- CORS limited to configured origins (`CORS_ORIGINS`).
- Observability: `agent_runs` rows are the audit trail for AI behaviour; `case_events` for human changes.

## 10. Extensibility
- **New POC source:** implement `SourceAdapter` (`list_sources`, `fetch(source_id) -> ImportEnvelope`, `map(envelope) -> ImportItem[]`) and register its key in `poc_imports.source_system`. No change to cases, engine or reports.
- **New benefit/cost driver type:** add a `driver_type` handler in `finance/` and a value to the CHECK list; the generic columns plus `params jsonb` hold the type-specific numbers.
- **New agent:** implement the agent contract (typed input/output models) and add to the orchestrator graph.
- **New report format:** a renderer over the stored report JSON.

## 11. Testing strategy (for later stages)
Engine: table-driven unit tests with the worked examples in `financial-model.md`. Agents: mocked LLM responses (valid, invalid-then-valid, invalid twice). API: FastAPI TestClient with a fake DB layer as in POC 4's tests. Adapter: recorded POC 4 responses. Frontend: type check + a few component tests.

## 12. Risks
| Risk | Mitigation |
|---|---|
| LLM free-tier rate limits slow the pipeline. | Primary/fallback providers, retry-after handling (POC 4 pattern), async runs. |
| LLM proposes plausible but wrong numbers. | `proposed` status, evidence type, confidence, validation ranges, user acceptance, assumptions register. |
| POC 4 estimates are AI-generated and not guarantees. | Labelled `ai_estimate`, require confirmation, shown in report. |
| POC 4 API changes. | Adapter isolates it; versioned envelope; contract tests with recorded responses. |
| In-process background tasks lost on restart. | Startup sweep marks runs failed; user can re-run; revisit queue later. |
