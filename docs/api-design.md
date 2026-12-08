# API Design - POC 6 Business Case Builder

Status: Stage 2 (cases, inputs, costs, benefits, assumptions) and Stage 3 (pipeline-runs, agent-runs, analysis, validate, risks, scenarios review, cashflow, sensitivity) are implemented; see README 'Stage 3 notes' for the exact list and deviations. Stage 4 adds POC 4 import (sections 5) and reports (section 10); see README 'Stage 4 notes' for deviations (no docx, no `poc4_file`/refresh, md+json only). Approvals are **not** implemented. Field names match `database-design.md`.

## 1. Conventions (follow POC 4)
- Base path `/api`, JSON, FastAPI/Pydantic v2 models. Health: `GET /api/health` -> `{"status":"ok"}`.
- IDs are UUIDs. Timestamps ISO 8601 UTC. Money as **decimal strings** (`"120000.00"`) to avoid float rounding; rates as fractions (`"0.35"`); counts as integers.
- Errors use FastAPI's `{"detail": ...}`. `detail` is a string for simple errors, or an object `{ "code": "...", "message": "...", "issues": [...] }` for validation.
- **Authentication (initial POC):** every `/api/*` route except `GET /api/health` requires the header `X-API-Key: <shared key>` (backend setting `API_KEY`); missing or wrong key -> `401 {code:"unauthorized"}`. There are no user accounts or roles in the first POC, so `403` is not used yet. Details and limits: `system-architecture.md` section 9.
- Status codes (as POC 4): `200` ok, `201` created, `202` accepted (async run or report), `204` deleted, `401` missing/invalid API key, `404` unknown id, `409` conflict / prerequisite missing / stale revision, `422` invalid input or failed validation, `502` AI returned invalid output twice, `503` AI provider, POC 4 or database unavailable.
- **Optimistic concurrency:** mutating a case or child row requires `expected_revision` (body field) or header `If-Match: <revision>`; mismatch -> `409 {code:"revision_conflict", current_revision}`. Every successful mutation response includes the new `revision`.
- Pagination for lists: `?limit=50&cursor=<opaque>` -> `{items:[...], next_cursor}`.
- `actor` is taken from the authenticated user when user auth exists (OQ-1, phase 2). In the initial POC it is the optional header `X-Actor`, stored as text and **labelled unverified** in history and approvals (anyone holding the API key can set any value).
- **Asynchronous resources** (pipeline runs, agent runs, reports) share one pattern: the `POST` returns `202` with `Location: <resource url>` and body `{id, status, status_url}`; the client polls `GET <resource url>` every 2-3 s until `status` is terminal; responses of non-terminal resources include header `Retry-After: 3`. A failed run is reported as `status: "failed"` with `error`, never as an HTTP error on the polling call. Terminal statuses: runs `succeeded|failed|cancelled`; reports `draft|final|superseded|failed`.
- **Input constraints:** every request body is validated against the limits in `financial-model.md` section 9.3 (ranges, lengths, enumerations, counts). Violations return `422 {code:"value.out_of_range"|"value.too_long"|"enum.invalid"|"limit.exceeded"|..., path, message}`; the field-specific codes in the validation section apply to model-level rules.
- **Source references:** every proposal-capable resource (inputs, cost items, benefit items, assumptions, risks, scenarios) exposes the provenance fields `source_type, status, import_item_id, agent_run_id, source_refs, user_edited` (`database-design.md` 2.0); `source_refs` is a writable array (max 20 entries) on user edits.
- Review status fields use `proposed | accepted | rejected`.

### Validation issue object
```json
{ "severity": "error|warning|info", "code": "benefit.missing_volume", "path": "benefit_items[2].volume_per_month",
  "message": "Benefit 'Invoice triage' has no volume.", "entity": {"type":"benefit_item","id":"..."} }
```

## 2. Business cases (CRUD)
| Method | Path | Notes |
|---|---|---|
| POST | `/api/business-cases` | Create. Body: `{title, mode: independent|integrated, currency?, horizon_months?, discount_rate_annual?, company_name?, industry?, use_case_title?, use_case_description?}`. 201 -> `BusinessCase`. Creates the three default scenarios (see 7). |
| GET | `/api/business-cases` | List. Filters: `status`, `mode`, `q`. Returns summaries `{id,title,mode,status,revision,currency,updated_at,headline?}`, `headline` = expected ROI/payback if a current analysis exists. |
| GET | `/api/business-cases/{id}` | Aggregate. `?include=inputs,costs,benefits,assumptions,risks,scenarios,analysis,imports,approvals` (default: case fields + counts + `status` + `analysis_stale`). |
| PATCH | `/api/business-cases/{id}` | Partial update + `expected_revision`. Cannot set `status` directly (status changes only through workflow endpoints), except `archived`. |
| DELETE | `/api/business-cases/{id}` | Archives (`status=archived`). `?hard=true` deletes permanently (cascade); confirm in UI. 204. |
| POST | `/api/business-cases/{id}/clone` | Body `{from_version?: int, title?}`. 201 new case in `draft`; origin columns copied; analyses, approvals and reports are not. |

`BusinessCase` response: all table columns of `business_cases` plus `analysis_stale: bool`, `open_issues: {errors, warnings}`.

## 3. Case content (inputs, costs, benefits, assumptions, risks)
Same shape for each collection `X` in `inputs`, `cost-items`, `benefit-items`, `assumptions`, `risks`:

| Method | Path | Notes |
|---|---|---|
| GET | `/api/business-cases/{id}/{X}` | Filters `status`, `source_type`; includes provenance fields. |
| POST | `/api/business-cases/{id}/{X}` | Create (source_type `user`, status `accepted`). Body = table columns minus system fields + `expected_revision`. 201. |
| PUT | `/api/business-cases/{id}/{X}` | Bulk replace-or-upsert for form saves (`{items:[...], expected_revision}`), atomic. |
| GET | `/api/business-cases/{id}/{X}/{item_id}` | |
| PATCH | `/api/business-cases/{id}/{X}/{item_id}` | Partial update; sets `user_edited=true` when the row came from import/agent; `status` may be set to `accepted`/`rejected` here (review). |
| DELETE | `/api/business-cases/{id}/{X}/{item_id}` | 204. |
| POST | `/api/business-cases/{id}/{X}/review` | Bulk review `{decisions:[{id, status}]}` for agent/import proposals. |

Example create cost item:
```json
POST /api/business-cases/{id}/cost-items
{ "name":"Platform licence","cost_type":"recurring","category":"licence","amount":"3000.00",
  "frequency":"monthly","start_month":1,"annual_escalation_rate":"0.05","confidence":"medium",
  "evidence_type":"user_provided","expected_revision":7 }
-> 201 { "id":"...", ..., "source_type":"user","status":"accepted","revision":8 }
```
Example create **variable** cost item (volume x unit cost; recurring, so `frequency` must be `monthly`):
```json
POST /api/business-cases/{id}/cost-items
{ "name":"LLM usage","cost_type":"recurring","cost_method":"volume_x_unit","category":"llm_usage",
  "unit_cost":"0.3500","unit_label":"case","volume_input_key":"monthly_volume","volume_ramp_months":3,
  "frequency":"monthly","start_month":1,"confidence":"medium","evidence_type":"ai_inferred",
  "source_refs":[{"type":"case_input","id":"<monthly_volume input id>"}],"expected_revision":8 }
```
A one-time variable cost uses `cost_type:"one_time"`, `unit_cost` and `quantity` (no volume key, no ramp). A fixed cost uses `cost_method:"fixed"` and `amount` only.

Example create benefit item (time saving):
```json
{ "name":"Invoice triage time","benefit_type":"time_saving","calc_method":"time_x_rate",
  "volume_input_key":"monthly_volume","quantity_saved_per_unit":"15","value_per_unit":"40.00",
  "realisation_rate":"0.7","ramp_months":3,"start_month":1,"include_in_roi":true,"expected_revision":8 }
```
Errors: 404, 409 revision, 422 (`code` per CHECK rule, e.g. `cost.frequency_required`).

## 4. Validation
| Method | Path | Notes |
|---|---|---|
| POST | `/api/business-cases/{id}/validate` | Runs all rules on current accepted data. Body `{scope?: "model|import|report"}`. 200 -> `{ok: bool, issues: ValidationIssue[], summary:{errors,warnings,info}}`. `ok` = no errors. Not persisted except as `open_issues` count cache. |
| GET | `/api/business-cases/{id}/validation` | Last computed result (404 if none). |

**Scope rule** (same as `financial-model.md` 9.1): `empty` (no accepted cost and no accepted ROI benefit) -> error `model.empty`; `cost_only` and `benefit_only` -> warnings `benefit.none` / `cost.none` (analysis allowed, approval and reports blocked with `409 scope_incomplete`); `combined` -> no scope issue.

Rule groups: required inputs per mode; numeric ranges (rates 0-1, amounts >= 0, months within horizon); referenced keys exist; one-time vs recurring consistency; benefit completeness per `calc_method`; cost completeness per `cost_method` (fixed needs `amount`; variable needs `unit_cost` and `volume_input_key`/`volume_per_month` or, one-time, `quantity`; recurring variable costs must be `monthly`); volume inputs must have a per-month unit (`input.unit_not_monthly`); `evidence_type = document_supported` needs `source_refs` (`evidence.source_required`); dangling `source_refs` (`source.dangling`); all field limits (`value.out_of_range`, ...); scenario adjustments in bounds; duplicate keys; units sanity (e.g. `time_x_rate` rate looks like per-year?); proposals still pending (warning); POC 4 import items with `error` status (blocks apply). Analysis and report endpoints re-run validation and return `422 {code:"validation_failed", issues}` on errors.

## 5. POC 4 integration (Integrated Mode)
| Method | Path | Notes |
|---|---|---|
| GET | `/api/integrations` | Lists configured sources `[{key:"poc4", configured:bool, reachable:bool}]`. |
| GET | `/api/integrations/poc4/documents` | Proxy list from POC 4 `GET /api/documents` (+ whether an analysis exists via POC 4 `GET /api/documents/{id}/analysis`). 503 if POC 4 unreachable. |
| GET | `/api/integrations/poc4/analyses/{analysis_id}/preview` | Fetches POC 4 `GET /api/analyses/{id}`, `/stage3`, `/stage4`. Returns the canonical envelope, proposed import items with `validation_status`, and warnings: `stage3_missing`, `no_accepted_opportunities`, `simulation_missing`, `stale`, `no_volume_inputs`, `ai_estimates`. Nothing is saved. |
| POST | `/api/business-cases/{id}/imports` | Body `{source_system:"poc4", source_ref:{analysis_id}, include:["process","bottlenecks","opportunities","simulation"], expected_revision}` **or** `{source_system:"poc4_file", payload:{...}}` for an uploaded POC 4 JSON. Saves `poc_imports` + `poc_import_items` (status `imported`, nothing applied yet). 201 `PocImport`. 409 if case is `approved`/`in_review`. |
| GET | `/api/business-cases/{id}/imports` | History of imports. |
| GET | `/api/business-cases/{id}/imports/{import_id}` | With items, validation report, trace links. |
| PATCH | `/api/business-cases/{id}/imports/{import_id}/items/{item_id}` | Body `{current_value?, decision?: accepted|rejected}`; sets `user_edited`, re-validates the item; returns the item with `original_value`, `mapped_value`, `current_value`. |
| POST | `/api/business-cases/{id}/imports/{import_id}/apply` | Creates/updates model rows from `accepted` items (source_type `import`, `import_item_id` set, status `proposed` for AI estimates and opportunity-derived benefits, `accepted` otherwise only if the user marked them so). 409 if any accepted item has `error`; 200 -> `{created:{...}, skipped:[...], revision}`. |
| POST | `/api/business-cases/{id}/imports/{import_id}/refresh` | Re-fetches the same source, returns a **diff** (added/changed/removed items; edited items marked conflicts) and a new `poc_imports` row `previewed`, superseding on apply. |
| GET | `/api/business-cases/{id}/imports/{import_id}/trace/{target_type}/{target_id}` | Which POC 4 entity/path a model value came from. |

Adapter errors: unreachable -> 503 `{code:"source_unavailable"}`; unknown analysis -> 404; unexpected shape -> 502 `{code:"source_contract_mismatch"}`.

## 6. Agent execution
Runs are asynchronous (AD-5).
| Method | Path | Notes |
|---|---|---|
| POST | `/api/business-cases/{id}/pipeline-runs` | Body `{agents?: ["scoper","cost_modeller","benefit_modeller","risk_sensitivity","output_builder"], from_agent?, options?:{auto_accept:false, pause_after_scoper:true}, expected_revision}`. Default all five in order. 202 -> `{id, status:"queued"}`. 409 if a pipeline is already running for the case or prerequisites are missing (e.g. Output Builder without a current `combined` analysis, `scope_incomplete`; Risk & Sensitivity needs the expected-case result of a `combined` analysis). 422 if model validation fails for the first agent. |
| GET | `/api/business-cases/{id}/pipeline-runs` | List. |
| GET | `/api/pipeline-runs/{run_id}` | `{status, agents:[{agent,status,agent_run_id,started_at,finished_at,error}], awaiting?:"scope_review|item_review"}` - poll every 2-3 s. |
| POST | `/api/pipeline-runs/{run_id}/resume` | After a review checkpoint (`awaiting_review`). |
| POST | `/api/pipeline-runs/{run_id}/cancel` | Cooperative cancel between agents. 200. |
| POST | `/api/business-cases/{id}/agent-runs` | Run **one** agent `{agent, options?, expected_revision}`. 202 -> `{id,status}`. |
| GET | `/api/business-cases/{id}/agent-runs` | `?agent=` filter. |
| GET | `/api/agent-runs/{run_id}` | Full run: `input_snapshot`, `output`, `provider`, `model`, `attempt_count`, tokens, `error`. |
| POST | `/api/agent-runs/{run_id}/apply` | Persist the run's proposals as `proposed` rows (idempotent via `proposals_applied`); `{auto_accept?: bool}`. Normally done by the orchestrator. |

Errors: 404, 409 `{code:"pipeline_running"|"stale_input"|"prerequisite_missing"}`, 502 (invalid AI output twice; the case is unchanged), 503 (no AI provider). A failed agent yields `status:"failed"` on the run with the error, not an HTTP error on the poll call.

## 7. Scenarios
| Method | Path | Notes |
|---|---|---|
| GET | `/api/business-cases/{id}/scenarios` | With adjustments. |
| POST | `/api/business-cases/{id}/scenarios` | Create `custom` scenario or re-create standard. |
| PATCH | `/api/business-cases/{id}/scenarios/{sid}` | Name, description, rationale, `status`. `expected` cannot receive adjustments (422). |
| PUT | `/api/business-cases/{id}/scenarios/{sid}/adjustments` | Replace adjustments `[{target_type,target_id?,target_key?,parameter,value,rationale}]`, validated against bounds. |
| DELETE | `/api/business-cases/{id}/scenarios/{sid}` | Custom only. |
| POST | `/api/business-cases/{id}/scenarios/reset-defaults` | Re-apply configured default best/worst factors (financial-model section 9). |

## 8. Financial analysis (deterministic engine)
Synchronous; target < 1 s (NFR-5).
| Method | Path | Notes |
|---|---|---|
| POST | `/api/business-cases/{id}/analysis` | Runs validation then the engine for all accepted scenarios + sensitivity. Allowed for scope `combined`, `cost_only` and `benefit_only` (the result carries `analysis_scope` and warnings); `empty` -> `422 model.empty`. Body `{sensitivity?: {drivers?: [...], low_rate?: "0.8", high_rate?: "1.2"}, expected_revision?}`. 201 -> `AnalysisOut`. 422 `validation_failed`. Previous analysis becomes `is_current=false`. Sets case status `analysed`. |
| GET | `/api/business-cases/{id}/analysis` | Current analysis + `stale` flag (404 if none). |
| GET | `/api/analyses/{analysis_id}` | Any stored analysis (history). |
| GET | `/api/analyses/{analysis_id}/cashflow?scenario=expected` | Monthly rows (`period_index, one_time_cost, recurring_cost, benefit, capacity_benefit, net, cumulative_net`); `scenario=all` for all three. |
| GET | `/api/analyses/{analysis_id}/sensitivity` | Ranked tornado data. |
| POST | `/api/business-cases/{id}/analysis/preview` | Stateless what-if: body `{overrides:{benefit_items:[...], cost_items:[...], scenarios:[...], horizon_months?}}` -> metrics only, **not saved**. |

`AnalysisOut` (abridged):
```json
{ "id":"...","case_id":"...","case_revision":9,"engine_version":"1.0.0","analysis_scope":"combined","stale":false,
  "config":{"horizon_months":36,"discount_rate_annual":null,"currency":"USD"},
  "scenarios":[{"kind":"expected","name":"Expected","initial_investment":"120000.00",
    "total_recurring_costs":"144000.00","total_costs":"264000.00","total_benefits":"490000.00",
    "capacity_benefit":"0.00","net_benefit":"226000.00","roi":"0.856061","payback_months":"13.40",
    "payback_status":"reached","npv":null,
    "annual_summary":[{"year":1,"costs":"168000.00","benefits":"154000.00","net":"-14000.00","cumulative":"-14000.00"}]}],
  "sensitivity":[...],"warnings":[],"created_at":"..." }
```
(Annual `costs` in year 1 includes the initial investment; see `financial-model.md`.)

## 9. Approvals
| Method | Path | Notes |
|---|---|---|
| POST | `/api/business-cases/{id}/approvals` | Request approval `{comment?, expected_revision}`. Requires a current, non-stale analysis with `analysis_scope = combined` (`409 scope_incomplete` otherwise) and no validation errors (422). Case -> `in_review`. Creates a version snapshot. 201. |
| GET | `/api/business-cases/{id}/approvals` | History. |
| POST | `/api/approvals/{approval_id}/decision` | `{decision: approved|rejected, comment}`; comment mandatory for rejection. Case -> `approved`/`rejected`. Decider must differ from requester `[NEED: confirm four-eyes rule, depends on OQ-1]`. |
| POST | `/api/approvals/{approval_id}/withdraw` | Requester withdraws; case -> `analysed`. |
Any edit to an `in_review`/`approved` case: the API requires `?reopen=true`; this sets approval `invalidated`, status back to `draft`/`modelled`, event logged.

## 10. Reports
| Method | Path | Notes |
|---|---|---|
| POST | `/api/business-cases/{id}/reports` | Request a report. Body `{formats:["json","md","docx"], include_narrative:true, expected_revision?}`. Requires a current, non-stale analysis with `analysis_scope = combined` (`409 stale_analysis` / `409 scope_incomplete`). Creates a `reports` row (new `version_no`) and **always returns `202`** with `Location: /api/reports/{report_id}` and `{id, status:"queued", status_url}` when `include_narrative:true` (the Output Builder runs in the background). With `include_narrative:false` the report is rendered from stored results only, synchronously, and returns `201` with `status:"draft"`. |
| GET | `/api/business-cases/{id}/reports` | List with `version_no`, `status`, `case_revision`, `analysis_id`. |
| GET | `/api/reports/{report_id}` | Status resource (poll this). Returns `{id, case_id, version_no, status, stage, error, case_revision, analysis_id, started_at, finished_at, content?}`; `content` is present only when `status` is `draft`/`final`/`superseded`. Non-terminal responses carry `Retry-After: 3`. |
| GET | `/api/reports/{report_id}/download?format=md|docx|json` | File download (POC 4 pattern `.../export?format=`). `409 report_not_ready` while `queued`/`generating`, `409 report_failed` when failed; the requested format must be in `formats_generated`, else `422`. |
| POST | `/api/reports/{report_id}/finalize` | `draft` -> `final`; requires an `approved` case `[NEED: confirm finalisation needs approval]`; `409` for any other status. |
| POST | `/api/reports/{report_id}/retry` | Only for `failed` reports: re-queues generation on the same row (same `version_no`); `202`. |

**Report status lifecycle** (`reports.status`): `queued` -> `generating` (`stage`: `narrative` -> `validating` -> `rendering`) -> `draft` -> `final`; `draft`/`final` -> `superseded` when a newer report for a newer revision is created; any step -> `failed` (with `error`, e.g. `narrative_invalid_output`, `provider_unavailable`, `placeholder_unresolved`) - a failed report never exposes partial content. At most one report per case is `queued`/`generating` at a time (`409 report_in_progress`). Pipeline runs that end with the Output Builder create their report through the same resource, so `pipeline-runs/{id}` includes `report_id` and its status. Server restart marks `queued`/`generating` reports `failed: interrupted` (same sweep as agent runs).

Report JSON sections: `executive_summary, scope, assumptions, costs, benefits, scenarios, financial_summary, sensitivity, risks, recommendation, data_sources (imports, agent runs), approval`. Every figure carries a `ref` to the result row it came from; the validator rejects narrative numbers that are not in the results (FR-27).

## 11. History
| Method | Path | Notes |
|---|---|---|
| GET | `/api/business-cases/{id}/history` | Audit events (`case_events`), newest first, filters `event_type`, `entity_type`, `actor`, paginated. |
| GET | `/api/business-cases/{id}/versions` | Snapshots list. |
| GET | `/api/business-cases/{id}/versions/{n}` | Snapshot content. |
| GET | `/api/business-cases/{id}/versions/{a}/diff/{b}` | Structured diff (added/removed/changed rows and field changes). |
Restore = `POST /clone {from_version}` (no destructive in-place restore).

## 12. Idempotency and concurrency
- Agent and analysis POSTs accept header `Idempotency-Key`; same key + same body within 10 min returns the original response.
- Only one active pipeline per case; second request -> 409 `pipeline_running`.
- Agents read a snapshot at start and record `case_revision`; if the case changes before apply, `apply` returns 409 `stale_input` unless `force=true`.

## 13. Endpoint-to-requirement coverage
FR-1..4: section 2. FR-5..8: sections 3-4. FR-9..14: section 5. FR-15..19: section 6. FR-20..25: sections 7-8. FR-26..28: sections 9-10. FR-29: section 11.
