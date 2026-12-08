# Workflows - POC 6 Business Case Builder

Status: Stage 1 design. Describes how users and the system move through a business case in both modes. Endpoint names refer to `api-design.md`; tables to `database-design.md`.

## 1. Case lifecycle (both modes)
```mermaid
stateDiagram-v2
  [*] --> draft: create
  draft --> scoped: Scoper accepted / scope confirmed
  scoped --> modelled: costs and benefits accepted, validation ok
  modelled --> analysed: engine run (analysis current)
  analysed --> in_review: request approval
  in_review --> approved: approver approves
  in_review --> rejected: approver rejects (comment)
  in_review --> analysed: requester withdraws
  rejected --> draft: edit (reopen)
  approved --> draft: edit with reopen=true (approval invalidated)
  analysed --> modelled: items edited (analysis stale)
  modelled --> scoped: scope edited
  draft --> archived
  analysed --> archived
  approved --> archived
  archived --> [*]
```
Rules: status moves forward only through workflow actions; edits move it backward and mark downstream artefacts stale (analysis by revision, report by revision, approval `invalidated`). Every transition writes a `case_events` row; key transitions write a `case_versions` snapshot.

## 2. Independent Mode workflow
User supplies everything. Agents help, humans decide.
```mermaid
flowchart TD
  A[Create case<br/>mode = independent] --> B[Enter company details, use case,<br/>currency, horizon]
  B --> C[Enter inputs: volumes, rates,<br/>current costs]
  C --> D[Enter or leave empty:<br/>costs, benefits, assumptions]
  D --> E[Validate]
  E -- errors --> D
  E -- ok --> F[Run agents<br/>one by one or pipeline]
  F --> G[Scoper -> confirm scope + missing inputs]
  G --> H[Cost + Benefit Modellers -> review proposals]
  H --> I{Accept / edit / reject items}
  I --> J[Run financial analysis]
  J --> K[Risk & Sensitivity -> review scenarios and risks]
  K --> L[Re-run analysis: 3 scenarios + sensitivity]
  L --> M[Output Builder -> report draft]
  M --> N[Review report, request approval]
  N --> O{Approver decision}
  O -- approve --> P[Finalise report, download]
  O -- reject --> D
```
Notes
- Agents are optional: a user can type every cost and benefit and run the engine directly (`POST /analysis`) without any agent.
- Minimum to **run** an analysis: at least one accepted cost item **or** one accepted ROI benefit item (scope `empty` is rejected). A cost-only or benefit-only analysis runs with a warning and is for what-if work only.
- Minimum to **approve, finalise a report, or run the Risk & Sensitivity Analyst / Output Builder**: scope `combined` - at least one accepted cost item and one accepted benefit item with `include_in_roi = true`, all with valid drivers (fixed costs: `amount`; variable costs: `unit_cost` x volume; benefits: their calculation parameters). One rule, defined in `financial-model.md` 9.1, is used by the engine, API and pipeline.
- Typical first-time path: description + volumes + rates -> Scoper -> modellers -> edit -> analyse.

## 3. Integrated Mode workflow (POC 4 import)
```mermaid
flowchart TD
  A[Create case<br/>mode = integrated] --> B[Choose POC 4 document / analysis]
  B --> C[Preview import<br/>warnings: stale, no accepted opportunities, missing volume]
  C -- not usable --> B
  C -- ok --> D[Import snapshot<br/>poc_imports + poc_import_items]
  D --> E[Validation report per item<br/>ok / warning / error]
  E --> F[User reviews items:<br/>edit value, accept, reject]
  F --> G{Errors remain on accepted items?}
  G -- yes --> F
  G -- no --> H[Apply import<br/>create inputs, proposed benefits, assumptions, risks]
  H --> I[User supplies what POC 4 lacks:<br/>implementation + recurring costs, rates, capture rate]
  I --> J[Same flow as Independent Mode<br/>from Validate onward]
  J -. later .-> R[Refresh from POC 4 -> diff -> accept changes]
  R --> F
```
What the import brings, what it cannot bring, and how it is treated:
| POC 4 data | Becomes | Treated as |
|---|---|---|
| Process title, summary, steps, roles, stated durations | Scoper context; `case_inputs` (process) for confirmed values | Source-traced facts; durations are text and become numbers only when the user confirms |
| Bottleneck findings (severity, evidence type) | Scoper context, risks, assumptions | `document_supported` or `ai_inferred` as POC 4 labelled |
| **Accepted** opportunities (not pending/rejected) | Candidate `benefit_items` (`proposed`; `import_item_id` + `source_refs`) | No amounts: POC 4's `expected_benefit` is qualitative |
| Simulation inputs (volume, minutes, effort, labour rate) | `case_inputs` | User-entered in POC 4, so trusted but editable |
| Simulation scenarios (conservative / expected / optimistic % reductions) | Benefit parameter hints and best/expected/worst adjustments | `ai_estimate`: need user confirmation; labelled in report |
| Implementation and running costs | **Not available** | Must be entered or modelled (Cost Modeller) |

Validation of imports (FR-12): required POC 4 stages exist (process; for benefits at least one accepted opportunity); `time_reduction_pct` in 0-100 and ordered conservative <= expected <= optimistic; volumes and rates > 0; units recognisable (minutes, hours, currency); IDs referenced by opportunities exist among steps; snapshot hash computed; `stale = true` from POC 4 is a warning; import onto an `in_review` or `approved` case is blocked.
Traceability: each applied row stores `import_item_id`; `GET .../trace/...` returns `{system, analysis_id, entity_type, source_entity_id, source_path, original_value, current_value, user_edited}`. Reports list imports used.
Refresh: a new snapshot is diffed against the previous; unchanged items keep user edits; changed-and-edited items become conflicts the user resolves; removed items are flagged, never auto-deleted.

## 4. Adding a case to Integrated Mode later
An independent case can attach an import at any time (`POST /imports`); its `mode` changes to `integrated`. Existing user rows are kept; import items that would collide with an existing `case_inputs.key` are shown as conflicts (user chooses).

## 5. Five-agent pipeline workflow
```mermaid
sequenceDiagram
  participant U as User
  participant API as POC 6 API
  participant OR as Orchestrator (background task)
  participant AG as Agents
  participant EN as Engine
  participant DB as Database
  U->>API: POST /pipeline-runs
  API->>DB: validate model, create pipeline_run (queued)
  API-->>U: 202 {id}
  OR->>AG: Scoper
  AG-->>OR: validated output
  OR->>DB: agent_run + proposals
  OR->>DB: status awaiting_review
  U->>API: review, edit, POST resume
  par Cost and Benefit
    OR->>AG: Cost Modeller
    OR->>AG: Benefit Modeller
  end
  OR->>DB: proposals, status awaiting_review
  U->>API: accept items, POST resume
  OR->>EN: expected scenario
  OR->>AG: Risk and Sensitivity (reads result)
  OR->>DB: proposals (risks, scenarios)
  OR->>EN: all scenarios + sensitivity
  EN-->>DB: financial_analyses + results
  OR->>AG: Output Builder
  OR->>DB: report draft, version snapshot, status succeeded
  U->>API: GET /pipeline-runs/{id} (polling)
```
Details in `agent-design.md` section 8. Failure at any step stops the pipeline at that step, preserves earlier outputs and leaves the case data unchanged by the failed step.

## 6. Financial calculation workflow
1. User or pipeline calls `POST /analysis`.
2. Server loads accepted rows and scenarios, builds `EngineInput`, computes `input_hash`.
3. Validation: errors -> `422`; warnings carried through.
4. Engine evaluates each scenario over `t = 0..N`, then metrics, then sensitivity (`financial-model.md`).
5. Results stored: `financial_analyses` (+ `input_snapshot`), `scenario_results`, `cashflow_periods`, `sensitivity_results`; previous analysis `is_current = false`; status `analysed`; event logged.
6. UI shows per-scenario metrics, monthly chart, annual table, tornado. Edits mark it stale until re-run.
`POST /analysis/preview` supports what-if edits without saving.

## 7. Review and approval workflow
1. Preconditions for `POST /approvals`: status `analysed`, current analysis not stale **and with scope `combined`** (`scope_incomplete` otherwise), no validation errors, no pending proposals (warning only), report draft optional.
2. Case -> `in_review`; version snapshot `submitted`; approver notified `[NEED: notification channel, out of scope until decided]`.
3. Approver reviews report, scenarios, assumptions, data sources (imports and AI estimates are visible), and decides with a comment (mandatory on reject).
4. `approved`: case locked against edits unless `reopen=true`; report can be finalised. `rejected`: case returns to editing.
5. Any change after approval -> approval `invalidated` (reason recorded), status `draft`, new analysis and approval required.
In the initial POC there are no user accounts (`system-architecture.md` section 9): `actor` is an unverified free-text name and the four-eyes rule (decider differs from requester) cannot be enforced; approvals record who *claimed* to decide. Enforcement arrives with user authentication (phase 2, OQ-1).

## 8. Report workflow
`POST /reports` is **asynchronous** when a narrative is requested.
```mermaid
stateDiagram-v2
  [*] --> queued: POST /reports (202, Location header)
  queued --> generating: background task starts
  state generating {
    [*] --> narrative: Output Builder
    narrative --> validating: placeholders, stray-figure and verdict checks
    validating --> rendering: build md / docx / json
    rendering --> [*]
  }
  generating --> draft: content stored
  generating --> failed: error stored, no content
  failed --> queued: POST /reports/{id}/retry
  draft --> final: finalize (after approval)
  draft --> superseded: newer report for a newer revision
  final --> superseded
```
1. Preconditions: current, non-stale analysis with scope `combined`; no other report `queued`/`generating` for the case.
2. The client polls `GET /api/reports/{id}` every 2-3 s (`Retry-After: 3`); `status` and `stage` show progress; `content` appears only at `draft`.
3. Placeholders are resolved from `scenario_results`; validators reject stray figures and inconsistent verdicts (one retry, then `failed`).
4. `download` is available only from `draft` onward (`409 report_not_ready` before). With `include_narrative:false` the report is rendered synchronously from stored results (`201`, straight to `draft`).
5. A report is bound to `case_revision` and `analysis_id`; creating a report for a newer revision marks older drafts `superseded`. A restart marks in-flight reports `failed: interrupted`.

## 9. History workflow
- Every mutation: `case_events` (append-only) with `{before, after}`.
- Snapshots at: pipeline completed, analysis created, submitted, approved/rejected, report generated, manual.
- Compare any two versions (`/versions/{a}/diff/{b}`); start a new case from a version (`/clone`).
- An approved report can always be tied to the exact data it used through `reports.analysis_id` -> `financial_analyses.input_snapshot`.

## 10. Error and recovery paths
| Situation | System behaviour | User action |
|---|---|---|
| POC 4 unreachable | `503 source_unavailable`; case unaffected | Retry, or import from a JSON export file |
| POC 4 analysis stale or missing stages | Preview warns; import allowed only when required stages exist | Re-run POC 4 stages, then refresh |
| LLM returns invalid output twice | Agent run `failed` (502 semantics), no writes | Edit inputs, re-run that agent |
| All LLM providers rate-limited | Wait/retry per POC 4 logic, then fallback provider, then fail | Retry later |
| Edit during agent run | Run continues; `apply` asks to confirm stale input | Re-run or force apply |
| Server restart during run | Run marked `failed: interrupted` at startup | Re-run |
| Concurrent edit by two users | `409 revision_conflict` | Reload and re-apply |
| Validation errors at analysis | `422` with issue list linked to fields | Fix fields |
| Scenario ordering violated | Warning on analysis | Adjust scenario factors or acknowledge |
| Report generation fails or is interrupted | Report `failed` with `error`, no content, version number kept | `POST /reports/{id}/retry` |
| Cost-only or benefit-only model | Analysis runs with warning; approval, report and Risk/Output agents blocked (`scope_incomplete`) | Add the missing side |
| Missing or wrong API key | `401` | Configure the key |

## 11. Future POC integrations (extension workflow)
1. Implement a `SourceAdapter` for the new POC (list sources, fetch snapshot, map to import items).
2. Add its key to the `poc_imports.source_system` CHECK list and a mapping table in these docs.
3. The generic import UI (preview -> items -> apply) and trace endpoint work unchanged; only the mapping rules and warnings are adapter-specific.
