# Agent Design - POC 6 Business Case Builder

Status: **Stage 3 implemented** (`backend/app/agents/`, `app/services/pipeline_service.py`). Deviations from this design: an added `risk_review` checkpoint; per-driver `low_value`/`high_value` removed from sensitivity proposals; `limitation_codes` added to the Output Builder; AI scenarios stored as custom 'AI worst case'/'AI best case', engine-visible only once accepted; scoper apply uses `confirm_scope` (never overwrites user text unless `overwrite_scope`); clarifying questions force a pause; both modellers failing is one failed step; Idempotency-Key cache is in memory.

## 1. Common rules (all five agents)
Reused from POC 4 (`agents/`, `services/structured.py`, `services/llm.py`).
1. **Typed contract.** Each agent has a Pydantic input model and output model (`models/agent_io.py`). Output is parsed as a JSON object, validated, and on failure retried **once** with the validation error fed back; a second failure -> run `failed`, HTTP 502 semantics, case unchanged.
2. **No arithmetic on results.** Agents never output totals, ROI, payback, NPV, annual figures or scenario outcomes. They output *parameters* (volumes, minutes, unit rates, percentages as fractions, ranges). Any total that appears in agent text is rejected by a validator that scans narrative for numbers not present in the supplied data (applies strictly to the Output Builder).
3. **No invented facts.** Values come from user input, imports, the supplied documents, or are labelled `ai_inferred` with a rationale and a `confidence`. Missing information is listed in `missing_information`; it is never filled with a guess (mirrors POC 4 and `[NEED]` practice).
4. **Evidence typing and source references** (POC 4 vocabulary): `user_provided | document_supported | ai_inferred`. Every item an agent proposes carries `source_refs` - an array of `{type: import_item|case_input|document|user_note|external, id?, system?, path?, quote?, label?}` listing everything the value relies on (same shape and limits as `database-design.md` 2.0). `document_supported` **requires** at least one entry; `ai_inferred` items may have none but must give a rationale. Validation rejects references to ids that were not in the agent's input snapshot (an agent cannot cite what it was not given). The orchestrator stores the proposing run in `agent_run_id` and copies `source_refs` to the row, so agent proposals and imported rows are traced in the same way.
5. **Proposals, not writes.** Output is saved in `agent_runs.output`; the orchestrator converts it to rows with `status = proposed`, `source_type = agent`, `agent_run_id` set. Humans accept or reject (FR-8). `auto_accept` exists as an option for demos only and is off by default.
6. **Provider-agnostic.** All LLM calls go through the LLM wrapper (primary + fallback, timeouts, retry-after handling).
7. **Untrusted text.** User and imported text is delimited and labelled as data in the prompt; instructions inside it are ignored. Output is schema-checked, so injection cannot create out-of-schema effects.
8. **Bounded input.** Inputs are truncated with an explicit note (POC 4 `ANALYSIS_MAX_CHARS`), and the truncation is recorded in `input_snapshot`.
9. **Observable.** Every run stores input snapshot and hash, output, provider, model, attempts, tokens, prompt version, timings, error (`agent_runs`).
10. **Idempotent and stale-aware.** A run records `case_revision`; applying proposals to a changed case needs confirmation.
11. **Same agents for both modes.** In Integrated Mode the inputs simply contain more accepted, source-traced data.

## 2. Agent summary
| # | Agent | Purpose | Reads | Produces (proposals) | Calls engine? |
|---|---|---|---|---|---|
| 1 | Scoper | Define use case, scope, inputs, assumptions | case fields, imports | scope text, in/out of scope, required-input checklist, assumptions, questions | No |
| 2 | Cost Modeller | Implementation and recurring costs | scoped case, inputs | `cost_items` with ranges | No |
| 3 | Benefit Modeller | Productivity, time, operational savings | scoped case, inputs, imported opportunities | `benefit_items` with drivers | No |
| 4 | Risk & Sensitivity Analyst | Risks; best/worst scenario parameters; sensitivity drivers | accepted model + expected engine result | `risks`, `scenarios` + `scenario_adjustments`, sensitivity driver list | Reads engine output (expected case) |
| 5 | Output Builder | Consolidate into report narrative | accepted model + final analysis + risks | report `content` (narrative blocks, tables by reference) | Reads engine output |

## 3. Agent 1 - Scoper
**Responsibilities**
- Turn the free-text use case (or imported process/bottleneck/opportunity data) into a crisp use-case statement, scope, out-of-scope list, success measures, affected processes and roles.
- Identify which inputs the business case needs (volumes, rates, current costs) and which are missing or inconsistent.
- Draft assumptions (each with category and impact level).
- Ask clarifying questions rather than assuming.

**Input**
```json
{ "case": {"title","company_name","industry","use_case_title","use_case_description","currency","horizon_months"},
  "inputs": [ {"key","label","value","unit","source_type","status"} ],
  "import_context": { "process": {...}, "bottlenecks": [...], "accepted_opportunities": [...], "simulation_summary": {...} } | null,
  "existing_assumptions": [...] }
```
**Output**
```json
{ "use_case_statement": "...", "scope_summary": "...", "out_of_scope": ["..."],
  "success_measures": ["..."], "affected_processes": ["..."],
  "required_inputs": [ {"key":"monthly_volume","label":"...","unit":"cases/month","why_needed":"...","status":"provided|missing|unclear"} ],
  "assumptions": [ {"statement","category","impact_level","confidence","evidence_type","source_refs"} ],
  "missing_information": ["..."], "clarifying_questions": ["..."] }
```
**Validation (Python):** `required_inputs.key` snake_case; `provided` keys exist in the case inputs; categories in allowed lists; no numbers presented as results.
**Writes after acceptance:** `business_cases.scope_summary/out_of_scope/use_case_*`, `assumptions` (proposed), missing-input checklist shown to user. **Checkpoint 1:** user confirms scope and fills missing inputs (pipeline option `pause_after_scoper`, default on).
**Failure handling:** invalid twice -> run failed; pipeline stops; user can edit and re-run.

## 4. Agent 2 - Cost Modeller
**Responsibilities**
- Propose one-time costs (development, integration, data preparation, training, change management, contingency) and recurring costs (licences, infrastructure, LLM usage, support, personnel) appropriate to the scope.
- For each, give an amount basis (a value the user or import supplied, or a labelled estimate), frequency, timing, escalation, and a low/high uncertainty multiplier.
- **Variable costs are expressed as `volume x unit cost`**, never as a precomputed total: `cost_method = volume_x_unit` with `unit_cost` and either `volume_input_key` (preferred, shared with the benefit) / `volume_per_month` for recurring costs, or `quantity` for one-time costs. Recurring variable costs are monthly (`frequency = monthly`) and may use `volume_ramp_months` for adoption. Fixed costs use `cost_method = fixed` and `amount`. Typical variable costs: LLM/API usage, per-transaction fees, per-user licences, per-document data preparation.
- Flag costs commonly forgotten (e.g. monitoring, model re-evaluation, human review time).

**Input:** scoped case, accepted inputs (incl. volumes, rates), accepted assumptions, existing cost items (to avoid duplicates and respect user entries), optional reference price notes supplied by the user.
**Output**
```json
{ "cost_items": [ {"name","cost_type","cost_method","category",
     "amount",                                   // fixed only
     "unit_cost","unit_label","volume_input_key","volume_per_month","quantity","volume_ramp_months",  // volume_x_unit only
     "frequency","start_month","end_month","annual_escalation_rate",
     "uncertainty_low_rate","uncertainty_high_rate",
     "confidence","evidence_type","rationale","source_refs"} ],
  "assumptions": [...], "missing_information": ["..."], "duplicates_skipped": ["..."] }
```
**Validation:** the same rules as the `cost_items` CHECK constraints and `financial-model.md` 9.3 (recurring needs frequency; fixed needs `amount` and no unit fields; `volume_x_unit` needs `unit_cost` plus a volume or quantity and `frequency = monthly` when recurring; ranges and counts; months within horizon; `volume_input_key` exists with a per-month unit; no duplicate of an accepted user item by name+category); `ai_inferred` items must have `confidence` and `rationale`; amounts without a user/import basis are flagged `ai_inferred` and listed in `missing_information` so the user confirms them. `[NEED: reference cost data source (vendor price list, internal rate card) - otherwise amounts are user-confirmed estimates only]`.
**Writes:** `cost_items` (proposed). **Checkpoint 2.**

## 5. Agent 3 - Benefit Modeller
**Responsibilities**
- Propose benefits as drivers: for each opportunity, `volume`, `quantity saved per unit`, `value per unit`, `realisation_rate` (capture), `ramp_months`, start month, and whether it counts in ROI (`include_in_roi`) or is a capacity benefit (OQ-6).
- Categories: time saving, cost reduction, error reduction, revenue uplift, risk avoidance.
- In Integrated Mode, start from accepted POC 4 opportunities and the simulation estimates (`ai_estimate`); convert percentages to minutes using the user's `minutes_per_case`; keep the POC 4 opportunity as an `import_item` entry in `source_refs` for traceability. Never create an amount from POC 4's qualitative `expected_benefit` text.
- Avoid double counting: the same saving must not appear under two items; overlaps are listed in `overlap_warnings`.

**Input:** scoped case, accepted inputs, accepted assumptions, imported opportunities + simulation items (accepted ones), existing benefit items.
**Output**
```json
{ "benefit_items": [ {"name","benefit_type","calc_method","volume_input_key","volume_per_month",
     "quantity_saved_per_unit","value_per_unit","fixed_monthly_amount","realisation_rate","ramp_months",
     "start_month","include_in_roi","uncertainty_low_rate","uncertainty_high_rate",
     "confidence","evidence_type","rationale","source_refs"} ],
  "overlap_warnings": ["..."], "assumptions": [...], "missing_information": ["..."] }
```
**Validation:** completeness per `calc_method`; `realisation_rate` in 0-1 and, for `time_saving`, default <= configured cap `[NEED: finance owner, OQ-5/6]`; `volume_input_key` exists; items citing POC 4 must list an `import_item` `source_refs` entry pointing to an accepted opportunity of the active import; no benefit with all parameters `ai_inferred` and `confidence = high`.
**Writes:** `benefit_items` (proposed). **Checkpoint 2** (shared with Cost Modeller).

## 6. Agent 4 - Risk & Sensitivity Analyst
**Responsibilities**
- Identify risks to costs, benefits and delivery (adoption, data quality, technical, vendor, compliance) with likelihood, impact, affected drivers and mitigation.
- Propose **scenario parameters** for worst and best cases as `scenario_adjustments` (multipliers, delay months, extra ramp), each tied to risks/assumptions with rationale. The engine, not the agent, computes outcomes.
- Select the drivers and ranges for one-at-a-time sensitivity (default: all accepted items above a materiality threshold chosen by the orchestrator).
- Comment on the expected-case result supplied by the engine (e.g. payback is late; benefit concentrated in one item) without restating or recalculating numbers.

**Input:** accepted model rows, assumptions, expected-scenario engine result (all numbers read-only), imported bottleneck severities, configured default best/worst factors and bounds.
**Output**
```json
{ "risks": [ {"title","description","category","likelihood","impact","affected_driver_refs","mitigation","source_refs"} ],
  "scenarios": [ {"kind":"worst|best","rationale",
      "adjustments":[ {"target_type","target_id","target_key","parameter","value","rationale","source_refs"} ] } ],
  "sensitivity_drivers": [ {"driver_type","driver_id","parameter","low_value","high_value","why"} ],
  "observations": ["qualitative notes; no new numbers"] }
```
**Validation:** parameters in allowed list; values within bounds (multipliers 0 < v <= cap, delay <= 24); `worst` is not better than `expected` and `best` not worse on every adjusted driver (monotonicity check on parameters, then confirmed again after the engine run: result ordering worst <= expected <= best on net benefit, else warning and the user must resolve); targets exist and are accepted; every risk with `high` impact links to at least one driver or assumption.
**Writes:** `risks`, `scenarios` + `scenario_adjustments` (proposed), sensitivity config in `pipeline_runs.options`/analysis request. Then the orchestrator runs the engine for all scenarios and sensitivity.
**POC 4 alignment:** POC 4's conservative/expected/optimistic estimates are provided as *hints*; the agent may use them, but they are labelled `ai_estimate` and the user must accept the resulting scenarios.

## 7. Agent 5 - Output Builder
**Responsibilities**
- Consolidate the accepted model, analysis results, risks, assumptions, data sources and approval state into a structured report: executive summary, problem and scope, approach, costs, benefits, scenario comparison, sensitivity findings, risks and mitigations, recommendation with conditions, appendix (assumptions, data provenance).
- Produce narrative **by reference**: text blocks may include placeholders like `{{expected.roi}}`, `{{expected.payback_months}}`, which the report service fills from `scenario_results`. Tables and charts are generated from stored results, not by the agent.
- State limitations: which values are AI-estimated or unconfirmed, stale imports, low-confidence drivers.

**Input:** current analysis (read-only), accepted items and assumptions, risks, scenarios, import summary, validation warnings, approval status. **No raw LLM-visible arithmetic is requested.**
**Output**
```json
{ "sections": [ {"key","title","paragraphs":["text with {{placeholders}}"],"bullets":["..."]} ],
  "recommendation": {"verdict":"proceed|proceed_with_conditions|do_not_proceed|insufficient_data",
                      "conditions":["..."], "rationale":"..."},
  "limitations": ["..."], "placeholders_used": ["expected.roi","worst.net_benefit"] }
```
**Validation:** every `{{placeholder}}` resolves; **no literal digits that look like financial figures** outside placeholders (regex + allow-list for years, counts, ids) - a violation triggers the one retry; recommendation verdict consistent with results by deterministic rule (e.g. `proceed` impossible if expected net benefit <= 0 or worst case payback not reached and no condition stated) - mismatch is a validation failure; every `limitations` entry present when its trigger exists (AI estimates, stale import, unvalidated assumptions).
**Writes:** `reports.content` and `reports.agent_run_id`. The Output Builder runs inside the report's own lifecycle (`queued` -> `generating` with `stage = narrative` -> `validating` -> `rendering` -> `draft`, or `failed`), polled through `GET /api/reports/{id}` (`api-design.md` section 10). A validation failure after the retry sets the report to `failed` with `error` and writes no `content`.

## 8. Orchestration
```mermaid
flowchart TD
  start([POST pipeline-runs]) --> v0{Model validation<br/>blocking errors?}
  v0 -- yes --> f0[422 returned, no run]
  v0 -- no --> A1[Scoper]
  A1 --> cp1{{pause_after_scoper?}}
  cp1 -- yes --> w1[status awaiting_review<br/>user confirms scope] --> r1[resume]
  cp1 -- no --> par
  r1 --> par
  subgraph par[run in parallel, independent reads]
    A2[Cost Modeller]
    A3[Benefit Modeller]
  end
  par --> cp2[status awaiting_review<br/>user accepts / edits items]
  cp2 --> v1{Validate + engine<br/>expected case}
  v1 -- errors --> stop1[run failed: validation issues listed]
  v1 -- ok --> A4[Risk and Sensitivity]
  A4 --> E[Engine: all scenarios + sensitivity<br/>store financial_analyses]
  E --> A5[Output Builder]
  A5 --> rep[Report draft + case version snapshot]
  rep --> done([pipeline succeeded])
```
Rules:
- **Scope gating** (`financial-model.md` 9.1): after the modellers the engine step needs scope `combined` (at least one accepted cost and one accepted ROI benefit). `empty` stops the pipeline with `model.empty`; `cost_only` / `benefit_only` stop it in `awaiting_review` with the message "add the missing side" (the analysis itself can still be run manually). The Risk & Sensitivity Analyst and Output Builder never run on a partial scope.
- **Order and dependencies:** 1 -> (2 ‖ 3) -> engine -> 4 -> engine -> 5. Cost and Benefit Modellers read the same accepted snapshot and do not read each other's proposals; the benefit/cost balance is judged by the engine and Risk agent afterwards.
- **Checkpoints** (`awaiting_review`): after Scoper (optional, default on) and after the modellers (always, unless `auto_accept`). Pipeline resumes via `POST /pipeline-runs/{id}/resume`. Without accepted items the engine step is blocked with a clear validation error (`model.empty` or `scope_incomplete`).
- **Partial runs:** `agents` and `from_agent` let the user rerun one agent; downstream results become stale (analysis by revision, report by `case_revision`).
- **Failure policy:** agent failure marks that `agent_runs` row and the pipeline `failed` at that step; earlier outputs are kept; nothing is written to the case for the failed step. Provider rate limits: POC 4 retry-after logic (wait up to 2 x <= 30 s), then fallback provider, then fail.
- **Concurrency:** one active pipeline per case; case edits during a run are allowed but make `apply` ask for confirmation (`stale_input`).
- **Re-runs** create new `agent_runs` rows (history kept); only accepted proposals from an earlier run remain; superseded `proposed` rows from older runs are marked `rejected` with `notes = superseded`.
- **Cancellation** is cooperative between agents.
- **Restart safety:** startup marks `running` runs `failed` with `error = "interrupted"`.

## 9. Prompt and model management
- Prompts live in code beside each agent with a `PROMPT_VERSION`; the version is stored per run.
- Model/provider chosen by configuration (POC 4 variables); no model names are hard-coded `[NEED: which provider/model is approved for POC 6]`.
- Temperature low (<= 0.2) for structured outputs; JSON mode where the provider supports it.

## 10. Test plan (Stage 3 and later)
Per agent: valid output; invalid-then-valid (retry); invalid twice (fail, no writes); out-of-range values rejected; prompt-injection text in the use case does not change output shape; truncation recorded. Orchestrator: order, parallelism, checkpoint pause/resume, cancel, restart sweep, stale apply. Output Builder: literal-number rejection and verdict-consistency rule.

## 11. Open points
- Parallel Cost/Benefit execution may hit free-tier rate limits; fallback is sequential execution (config flag).
- Whether the Output Builder verdict is shown to approvers or only as advisory text `[NEED: product owner]`.
