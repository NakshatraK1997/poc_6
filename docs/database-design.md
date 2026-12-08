# Database Design - POC 6 Business Case Builder

Status: Stage 1 design (revised after design review). **No migration or SQL file exists yet**; the DDL-level detail below becomes `supabase/schema.sql` in Stage 2 after approval. The schema is **`poc6`** (created by the project owner); no table may be created in `public`.

Platform: Supabase Postgres (as POC 4). Conventions copied from POC 4's `supabase/schema.sql`: `uuid primary key default gen_random_uuid()`, `timestamptz default now()`, `text` plus `CHECK` instead of enum types, `on delete cascade` for children, RLS enabled on every table (backend uses the service-role key).

Additional conventions:
- Money: `numeric(18,2)`. Rates and fractions: `numeric(9,6)` (0.25 = 25%). Quantities: `numeric(18,4)`.
- Money amounts are in the case currency (`business_cases.currency`, ISO 4217). One currency per case.
- `source_type` = `user | import | agent` on every row that can come from several places.
- `status` on model rows = `proposed | accepted | rejected` (POC 4's `pending | accepted | rejected` renamed because agent proposals are not "pending" user reviews).
- Every table has `created_at`; mutable tables also `updated_at`.
- Soft archive via `business_cases.status = 'archived'`; hard delete cascades.
- **Schema `poc6`:** every object is created and referenced as `poc6.<name>`; the backend client is configured for schema `poc6` `[NEED: verify supabase client option when Stage 2 starts]`. Supabase's Data API only serves schemas listed under *Settings -> API -> Exposed schemas*, so `poc6` must be added there if the supabase client is used (see section 5 for why this is safe).
- **Partial unique indexes:** where this document writes `UNIQUE (...) WHERE ...` it means a `CREATE UNIQUE INDEX ... WHERE ...` (partial unique indexes cannot be declared as table constraints).
- **`updated_at`** is maintained by one shared trigger function `poc6.set_updated_at()` on every table that has the column. `revision` on `business_cases` is incremented by the application in the same transaction as the change.
- **Completeness checks apply to `accepted` rows only.** Range/enum CHECKs always apply, but "required together" CHECKs (e.g. a benefit's calculation parameters) are written `status <> 'accepted' OR (...)`. Reason: imported POC 4 opportunities become `proposed` benefits **without amounts** (POC 4 expected benefits are qualitative), so a proposal may legitimately be incomplete until a user or the Benefit Modeller fills it in.
- **Value constraints** for every numeric/text field are listed in `financial-model.md` section 9.3 and mirrored as CHECK constraints (section 4A below).
- **Provenance columns** (section 2.0) are identical on every table that can hold proposals.

## 1. ER diagram
Cardinality notation: `||` exactly one, `|o` zero or one, `o{` zero or many. The left symbol describes the left entity's side. Optional (nullable) foreign keys use `|o`.
```mermaid
erDiagram
  business_cases ||--o{ case_inputs : has
  business_cases ||--o{ cost_items : has
  business_cases ||--o{ benefit_items : has
  business_cases ||--o{ assumptions : has
  business_cases ||--o{ risks : has
  business_cases ||--o{ scenarios : has
  scenarios ||--o{ scenario_adjustments : has
  business_cases ||--o{ pipeline_runs : has
  business_cases ||--o{ agent_runs : has
  pipeline_runs |o--o{ agent_runs : "contains (optional)"
  business_cases ||--o{ financial_analyses : has
  financial_analyses ||--o{ scenario_results : has
  scenarios |o--o{ scenario_results : "evaluated in (survives delete)"
  scenario_results ||--o{ cashflow_periods : has
  financial_analyses ||--o{ sensitivity_results : has
  business_cases ||--o{ poc_imports : has
  poc_imports ||--o{ poc_import_items : has
  poc_imports |o--o{ poc_imports : supersedes
  poc_import_items |o--o{ case_inputs : "origin of"
  poc_import_items |o--o{ cost_items : "origin of"
  poc_import_items |o--o{ benefit_items : "origin of"
  poc_import_items |o--o{ assumptions : "origin of"
  poc_import_items |o--o{ risks : "origin of"
  poc_import_items |o--o{ scenarios : "origin of"
  agent_runs |o--o{ case_inputs : proposed
  agent_runs |o--o{ cost_items : proposed
  agent_runs |o--o{ benefit_items : proposed
  agent_runs |o--o{ assumptions : proposed
  agent_runs |o--o{ risks : proposed
  agent_runs |o--o{ scenarios : proposed
  business_cases ||--o{ reports : has
  financial_analyses ||--o{ reports : "numbers from"
  agent_runs |o--o{ reports : "narrative by"
  business_cases ||--o{ approvals : has
  financial_analyses |o--o{ approvals : "approved on"
  reports |o--o{ approvals : "covers"
  business_cases ||--o{ case_events : audit
  business_cases ||--o{ case_versions : snapshots
  financial_analyses |o--o{ case_versions : "captured in"
```
Review notes (corrections made): optional foreign keys were previously drawn as mandatory (`agent_runs` -> `pipeline_runs`, `scenario_results` -> `scenarios`, `approvals` -> analysis/report, `reports` -> `agent_runs`, `case_versions` -> analysis); `agent_runs` -> `case_inputs`/`cost_items` and `poc_import_items` -> `cost_items`/`risks`/`scenarios` were missing although those tables carry the columns. Polymorphic references (`assumptions.linked_entity_id`, `scenario_adjustments.target_id`, `sensitivity_results.driver_id`, `poc_import_items.target_id`, `risks.affected_driver_refs`) are deliberately **not** drawn or enforced as foreign keys (section 4).

### 1.1 Table creation order (foreign-key dependencies)
The tables are **numbered in documentation order, not creation order**. Create them in this order (each only references tables above it; there are no circular foreign keys):
| Step | Table | Depends on |
|---|---|---|
| 0 | schema `poc6` (exists), grants, `poc6.set_updated_at()` trigger function | - |
| 1 | `business_cases` | - |
| 2 | `pipeline_runs` | business_cases |
| 3 | `agent_runs` | business_cases, pipeline_runs |
| 4 | `poc_imports` | business_cases, poc_imports (self, `supersedes_import_id`; nullable, created in the same statement) |
| 5 | `poc_import_items` | poc_imports |
| 6 | `case_inputs`, `cost_items`, `benefit_items`, `assumptions`, `risks`, `scenarios` | business_cases, agent_runs, poc_import_items |
| 7 | `scenario_adjustments` | scenarios |
| 8 | `financial_analyses` | business_cases |
| 9 | `scenario_results` | financial_analyses, scenarios |
| 10 | `cashflow_periods`, `sensitivity_results` | scenario_results / financial_analyses |
| 11 | `reports` | business_cases, financial_analyses, agent_runs |
| 12 | `approvals` | business_cases, financial_analyses, reports |
| 13 | `case_events`, `case_versions` | business_cases (, financial_analyses) |
| 14 | indexes, partial unique indexes, `updated_at` triggers, `enable row level security`, grants for `service_role` | all tables |
Drop order is the reverse. Reasons for the previous ordering problem: `case_inputs` (2.2) referenced `poc_import_items` and `agent_runs`, and `approvals` (2.17) referenced `reports` (2.18), all defined later in the document. Self-reference in step 4: `supersedes_import_id` references `poc_imports(id)` and is nullable, so the table can be created in one statement. Deleting a case cascades to every child; `ON DELETE SET NULL` origin columns never block a cascade.

## 2. Tables

### 2.0 Provenance columns (common to `case_inputs`, `cost_items`, `benefit_items`, `assumptions`, `risks`, `scenarios`)
These columns have the same name, type and meaning on every table that can contain agent or imported proposals. `scenario_adjustments` carries only `source_refs`.
| Column | Type | Constraints / notes |
|---|---|---|
| source_type | text | not null, CHECK in (`user`,`import`,`agent`): who created the row |
| status | text | not null, CHECK in (`proposed`,`accepted`,`rejected`); default `accepted` for `user`, `proposed` for `import` (AI estimates, opportunity-derived) and `agent` |
| import_item_id | uuid | FK -> poc_import_items ON DELETE SET NULL: the *primary* import item the row was created from |
| agent_run_id | uuid | FK -> agent_runs ON DELETE SET NULL: the run that proposed the row |
| source_refs | jsonb | not null default `'[]'`, CHECK `jsonb_typeof = 'array'` and `jsonb_array_length <= 20`: the **evidence** the value rests on (below) |
| user_edited | boolean | not null default false: a human changed an imported or agent value |
Rules
- `import_item_id` = where an imported row came from; `agent_run_id` = which agent proposed it; `source_refs` = what supports the value. A row may have all three (an agent refining an imported opportunity).
- `source_refs` entry shape (validated by Pydantic; `{type}` required):
  `{ "type": "import_item|case_input|document|user_note|external", "id": "<uuid or source id>", "system": "poc4", "path": "simulation.scenarios[1].time_reduction_pct", "quote": "<= 500 chars", "label": "short text" }`
- On import **apply**, the system adds `{type:"import_item", id:<poc_import_items.id>, system:"poc4", path:<source_path>}` automatically. Agents must list in `source_refs` every input, import item or user-supplied document passage they relied on (agent output field `source_refs`, see `agent-design.md`).
- CHECK: `evidence_type <> 'document_supported' OR jsonb_array_length(source_refs) > 0` (tables that have `evidence_type`); the validation service reports `evidence.source_required` for the same condition and `source.dangling` when a referenced id no longer exists.
- `source_type = 'import'` implies `import_item_id` was set at creation; it is **not** enforced by CHECK because `ON DELETE SET NULL` must remain possible. `source_type = 'agent'` implies `agent_run_id` likewise.
- The row's POC 4 identity (e.g. the opportunity id) lives in the import item (`source_entity_id`), reachable through `import_item_id` and `source_refs`; there is no separate `opportunity_ref` column.

### 2.1 `business_cases`
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| title | text | not null, length 1-200 |
| mode | text | not null, CHECK in (`independent`,`integrated`) |
| status | text | not null default `draft`, CHECK in (`draft`,`scoped`,`modelled`,`analysed`,`in_review`,`approved`,`rejected`,`archived`) |
| revision | integer | not null default 1; incremented by every mutation of the case or its child rows (optimistic concurrency) |
| currency | char(3) | not null default `USD` `[NEED: default currency]`; ISO 4217 |
| horizon_months | smallint | not null default 36, CHECK 12-60 |
| discount_rate_annual | numeric(9,6) | null = NPV not computed; CHECK 0-1 |
| company_name | text | |
| industry | text | |
| use_case_title | text | |
| use_case_description | text | |
| scope_summary | text | written by Scoper or user |
| out_of_scope | text | |
| created_by, updated_by | text | actor (OQ-1) |
| created_at, updated_at | timestamptz | |
Indexes: (`status`), (`mode`), (`updated_at` desc), trigram or `lower(title)` for search if needed.

### 2.2 `case_inputs` - typed key/value inputs (company, process, volumes, current costs, scope)
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK -> business_cases ON DELETE CASCADE, not null |
| category | text | not null, CHECK in (`company`,`process`,`volume`,`current_cost`,`scope`,`other`) |
| key | text | not null, snake_case, e.g. `monthly_volume`, `minutes_per_case`, `loaded_hourly_rate`, `fte_count`, `error_rate` |
| label | text | not null (display) |
| value_numeric | numeric(18,4) | null if text value |
| value_text | text | |
| unit | text | e.g. `cases/month`, `minutes`, `currency/hour`, `rate` |
| source_type, status, import_item_id, agent_run_id | | as 2.0 |
| source_refs | jsonb | see 2.0 |
| user_edited | boolean | not null default false |
| notes | text | |
| created_at, updated_at | timestamptz | |
Constraints: partial unique index on (`case_id`,`key`) WHERE status <> 'rejected'; key matches `^[a-z][a-z0-9_]{0,62}$`; value_numeric between 0 and 1,000,000,000 when `category` is `volume`/`current_cost`; CHECK (value_numeric IS NOT NULL OR value_text IS NOT NULL); `import_item_id` is deliberately not tied to `source_type` by a CHECK, because `ON DELETE SET NULL` must remain possible.
Index: (`case_id`,`category`).
These keys are the **drivers** referenced by benefits (`volume_input_key`); the Cost/Benefit modellers and validation use them.

### 2.3 `cost_items`
Supports **fixed** costs (`amount`) and **variable** costs (`volume x unit cost`, e.g. LLM usage per case, per-transaction fees, per-user licences).
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK CASCADE, not null |
| name | text | not null, 1-200 chars |
| cost_type | text | not null, CHECK in (`one_time`,`recurring`) |
| cost_method | text | not null default `fixed`, CHECK in (`fixed`,`volume_x_unit`) |
| category | text | not null, CHECK in (`licence`,`infrastructure`,`development`,`integration`,`data_preparation`,`training`,`change_management`,`support_maintenance`,`llm_usage`,`personnel`,`contingency`,`other`) |
| amount | numeric(18,2) | fixed cost amount; CHECK 0 <= amount <= 1e12; must be null when `cost_method = volume_x_unit` |
| unit_cost | numeric(18,4) | variable cost per unit; CHECK 0 <= unit_cost <= 1e9; null when `fixed` |
| unit_label | text | e.g. `case`, `1k tokens`, `user`, `document`; display only |
| volume_per_month | numeric(18,4) | recurring variable cost: units per month; CHECK 0 <= v <= 1e9 |
| volume_input_key | text | optional link to a `case_inputs.key` (unit must be `.../month`); when set the engine uses the input and ignores `volume_per_month` |
| quantity | numeric(18,4) | one-time variable cost: total units; CHECK 0 <= q <= 1e9 |
| volume_ramp_months | smallint | not null default 0, CHECK 0-36; linear adoption ramp of a recurring variable cost |
| frequency | text | CHECK in (`monthly`,`quarterly`,`annual`); required when recurring, null when one_time; **must be `monthly` when `volume_x_unit`** |
| start_month | smallint | not null default 0, CHECK 0-60 and <= case horizon (validated by the application, the horizon lives in another table) |
| end_month | smallint | null = to horizon; CHECK >= start_month |
| annual_escalation_rate | numeric(9,6) | not null default 0, CHECK 0-1 |
| uncertainty_low_rate / uncertainty_high_rate | numeric(9,6) | optional multipliers of the base value used by sensitivity; CHECK `0 < low <= 1 <= high <= 5`, both set or both null |
| source_type, status, import_item_id, agent_run_id, source_refs, user_edited | | as 2.0 |
| confidence | text | CHECK in (`low`,`medium`,`high`) |
| evidence_type | text | CHECK in (`user_provided`,`document_supported`,`ai_inferred`) (POC 4 vocabulary) |
| rationale | text | 0-4,000 chars |
| created_at, updated_at | timestamptz | |
Constraints (all "completeness" checks only when `status = 'accepted'`, see conventions):
- `(cost_type = 'recurring') = (frequency IS NOT NULL)`; `cost_type <> 'one_time' OR end_month IS NULL`.
- `fixed`: `amount IS NOT NULL AND unit_cost IS NULL AND volume_per_month IS NULL AND volume_input_key IS NULL AND quantity IS NULL`.
- `volume_x_unit` + `recurring`: `unit_cost IS NOT NULL AND amount IS NULL AND frequency = 'monthly' AND quantity IS NULL AND (volume_per_month IS NOT NULL OR volume_input_key IS NOT NULL)`.
- `volume_x_unit` + `one_time`: `unit_cost IS NOT NULL AND amount IS NULL AND quantity IS NOT NULL AND volume_per_month IS NULL AND volume_input_key IS NULL AND volume_ramp_months = 0`.
- `evidence_type <> 'document_supported' OR jsonb_array_length(source_refs) > 0`.
Index (`case_id`,`cost_type`). Formulas: `financial-model.md` section 4. The Cost Modeller emits exactly these columns (`agent-design.md` section 4). `usage_driver_key` (earlier draft) is replaced by `volume_input_key`.

### 2.4 `benefit_items`
Driver-based so the engine can apply scenario adjustments and sensitivity.
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK CASCADE, not null |
| name | text | not null |
| benefit_type | text | not null, CHECK in (`time_saving`,`cost_reduction`,`error_reduction`,`revenue_uplift`,`risk_avoidance`,`other`) |
| calc_method | text | not null, CHECK in (`time_x_rate`,`unit_saving`,`fixed_monthly`) |
| volume_per_month | numeric(18,4) | CHECK >= 0; cases/units per month (copied or referenced) |
| volume_input_key | text | optional link to `case_inputs.key`; when set, engine uses the input value |
| quantity_saved_per_unit | numeric(18,4) | CHECK >= 0; minutes (time_x_rate) or units |
| value_per_unit | numeric(18,4) | CHECK >= 0; currency/hour (time_x_rate), or currency/unit |
| fixed_monthly_amount | numeric(18,2) | CHECK >= 0; for `fixed_monthly` |
| realisation_rate | numeric(9,6) | not null default 1, CHECK 0-1; share of the saving actually captured (capture rate) |
| ramp_months | smallint | not null default 0, CHECK 0-36; linear ramp-up after go-live |
| start_month | smallint | not null default 1, CHECK 1-60; first benefit month (go-live) |
| end_month | smallint | null = to horizon |
| include_in_roi | boolean | not null default true; false = shown as capacity benefit only (OQ-6) |
| uncertainty_low_rate / uncertainty_high_rate | numeric(9,6) | multipliers for sensitivity; CHECK `0 < low <= 1 <= high <= 5`, both set or both null |
| source_type, status, import_item_id, agent_run_id, source_refs, user_edited | | as 2.0 (a POC 4 opportunity is referenced through `import_item_id` / `source_refs`) |
| confidence, evidence_type, rationale | | as 2.3 |
| created_at, updated_at | timestamptz | |
Constraints: calc-method completeness enforced by CHECK **only when `status = 'accepted'`**: `time_x_rate` and `unit_saving` need (`volume_per_month` or `volume_input_key`) + `quantity_saved_per_unit` + `value_per_unit`; `fixed_monthly` needs `fixed_monthly_amount`. Always: `start_month` 1-60 (and <= horizon, validated by the application), `end_month >= start_month`, rate/amount ranges as in `financial-model.md` section 9.3. `ramp_months`, `realisation_rate` described in `financial-model.md` section 3.

### 2.5 `assumptions`
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK CASCADE |
| statement | text | not null |
| category | text | CHECK in (`scope`,`volume`,`cost`,`benefit`,`adoption`,`technical`,`organisational`,`financial`,`other`) |
| linked_entity_type | text | CHECK in (`cost_item`,`benefit_item`,`case_input`,`scenario`,null) |
| linked_entity_id | uuid | not FK (polymorphic) |
| impact_level | text | CHECK in (`low`,`medium`,`high`) |
| validated | boolean | not null default false (reviewed by a human) |
| source_type, status, import_item_id, agent_run_id, source_refs, user_edited | | as 2.0 |
| created_at, updated_at | timestamptz | |

### 2.6 `risks` (risk register, produced mainly by the Risk & Sensitivity Analyst)
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK CASCADE |
| title | text | not null |
| description | text | not null |
| category | text | CHECK in (`delivery`,`adoption`,`technical`,`data_quality`,`compliance`,`vendor`,`financial`,`other`) |
| likelihood | text | CHECK in (`low`,`medium`,`high`) |
| impact | text | CHECK in (`low`,`medium`,`high`) |
| affected_driver_refs | jsonb | array of `{type,id}` |
| mitigation | text | |
| owner | text | |
| source_type, status, import_item_id, agent_run_id, source_refs, user_edited | | as 2.0 (imported bottlenecks become proposed risks) |
| created_at, updated_at | timestamptz | |

### 2.7 `scenarios`
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK CASCADE |
| kind | text | not null, CHECK in (`worst`,`expected`,`best`,`custom`) |
| name | text | not null |
| description | text | |
| rationale | text | why these adjustments |
| source_type, status, import_item_id, agent_run_id, source_refs, user_edited | | as 2.0 (default scenarios are `user`/`accepted`; Risk agent proposals are `agent`/`proposed`; POC 4 conservative/optimistic hints come from `import` items) |
| created_at, updated_at | timestamptz | |
Constraint: partial unique index on (`case_id`,`kind`) WHERE kind <> 'custom'. The `expected` scenario has no adjustments (identity).

### 2.8 `scenario_adjustments`
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| scenario_id | uuid | FK CASCADE |
| target_type | text | not null, CHECK in (`global`,`cost_item`,`benefit_item`,`cost_category`,`benefit_type`) |
| target_id | uuid | for `cost_item`/`benefit_item`; null otherwise |
| target_key | text | for `cost_category`/`benefit_type` (the category value) |
| parameter | text | not null, CHECK in (`benefit_multiplier`,`volume_multiplier`,`realisation_multiplier`,`cost_multiplier`,`one_time_cost_multiplier`,`recurring_cost_multiplier`,`delay_months`,`ramp_extra_months`) |
| value | numeric(18,6) | not null; multipliers > 0, months integers >= 0 |
| rationale | text | |
| source_refs | jsonb | see 2.0 |
Constraints: `target_type = 'global'` iff `target_id IS NULL AND target_key IS NULL`; `cost_item`/`benefit_item` need `target_id`; `cost_category`/`benefit_type` need `target_key`. Value: `(parameter IN ('delay_months','ramp_extra_months') AND value = trunc(value) AND value BETWEEN 0 AND 24) OR (parameter NOT IN (...) AND value > 0 AND value <= 5)` `[NEED: confirm multiplier cap 5]`. `target_id` is polymorphic (cost or benefit item) and not a foreign key; the application verifies it belongs to the same case.

### 2.9 `pipeline_runs`
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK CASCADE |
| status | text | not null, CHECK in (`queued`,`running`,`awaiting_review`,`succeeded`,`failed`,`cancelled`) |
| agents_requested | text[] | ordered subset of the five |
| options | jsonb | e.g. `{auto_accept:false}` |
| case_revision_at_start | integer | |
| error | text | |
| started_at, finished_at, created_at | timestamptz | |
| requested_by | text | actor |

### 2.10 `agent_runs` (agent outputs)
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK CASCADE |
| pipeline_run_id | uuid | FK -> pipeline_runs SET NULL (single-agent runs have none) |
| agent | text | not null, CHECK in (`scoper`,`cost_modeller`,`benefit_modeller`,`risk_sensitivity`,`output_builder`) |
| status | text | not null, CHECK in (`queued`,`running`,`succeeded`,`failed`,`cancelled`) |
| attempt_count | smallint | not null default 1 (1 = first try valid; 2 = retry used) |
| input_snapshot | jsonb | exactly what the agent received (after truncation) |
| input_hash | text | sha256 of canonical input |
| output | jsonb | validated output (null on failure) |
| raw_output | text | last raw model text, kept for failed runs only |
| proposals_applied | boolean | not null default false |
| provider, model | text | actual provider and model that answered |
| prompt_tokens, completion_tokens | integer | null if provider omits |
| case_revision | integer | revision the run read |
| prompt_version | text | version label of the prompt/contract |
| error | text | |
| started_at, finished_at, created_at | timestamptz | |
Index: (`case_id`,`agent`,`created_at` desc). Latest succeeded run per agent = current output.

### 2.11 `financial_analyses`
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK CASCADE |
| case_revision | integer | not null |
| input_hash | text | not null; sha256 of the canonical engine input |
| engine_version | text | not null (semver of `finance/`) |
| analysis_scope | text | not null, CHECK in (`cost_only`,`benefit_only`,`combined`); `empty` is rejected before storage (`financial-model.md` 9.1) |
| config | jsonb | not null: horizon, discount rate, rounding, defaults used |
| input_snapshot | jsonb | not null: the exact items/adjustments evaluated (makes result reproducible even after edits) |
| warnings | jsonb | not null default `[]` |
| is_current | boolean | not null default true; set false when a newer analysis is stored |
| created_by | text | |
| created_at | timestamptz | |
Index: unique partial (`case_id`) WHERE is_current. Stale = `case_revision` <> case's current revision.

### 2.12 `scenario_results`
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| analysis_id | uuid | FK CASCADE |
| scenario_id | uuid | FK -> scenarios ON DELETE SET NULL |
| scenario_kind | text | not null (copied so results survive scenario edits) |
| scenario_name | text | not null |
| initial_investment | numeric(18,2) | not null |
| total_recurring_costs | numeric(18,2) | not null |
| total_costs | numeric(18,2) | not null |
| total_benefits | numeric(18,2) | not null (include_in_roi only) |
| capacity_benefits | numeric(18,2) | not null default 0 (excluded from ROI) |
| net_benefit | numeric(18,2) | not null |
| roi | numeric(12,6) | null when total_costs = 0 |
| payback_months | numeric(8,2) | null when not reached within horizon |
| payback_status | text | not null, CHECK in (`reached`,`not_reached`,`immediate`,`no_benefit`) |
| npv | numeric(18,2) | null when no discount rate |
| annual_summary | jsonb | not null: per year `{year, costs, benefits, net, cumulative}` |
| UNIQUE | | (`analysis_id`,`scenario_kind`,`scenario_name`) |

### 2.13 `cashflow_periods`
| Column | Type | Constraints / notes |
|---|---|---|
| scenario_result_id | uuid | FK CASCADE, part of PK |
| period_index | smallint | PK part, 0-60; 0 = go-ahead month |
| one_time_cost | numeric(18,2) | not null |
| recurring_cost | numeric(18,2) | not null |
| benefit | numeric(18,2) | not null (ROI benefits) |
| capacity_benefit | numeric(18,2) | not null |
| net | numeric(18,2) | not null = benefit - one_time_cost - recurring_cost |
| cumulative_net | numeric(18,2) | not null |
PK (`scenario_result_id`, `period_index`). Up to 61 rows x 3 scenarios per analysis.

### 2.14 `sensitivity_results`
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| analysis_id | uuid | FK CASCADE |
| driver_type | text | not null, CHECK in (`benefit_item`,`cost_item`,`global`) |
| driver_id | uuid | null for global |
| driver_label | text | not null |
| parameter | text | not null (e.g. `volume`, `realisation_rate`, `amount`, `delay_months`) |
| low_value / base_value / high_value | numeric(18,6) | not null |
| roi_low / roi_high | numeric(12,6) | null if undefined |
| net_benefit_low / net_benefit_high | numeric(18,2) | not null |
| payback_low / payback_high | numeric(8,2) | null if not reached |
| rank | smallint | by swing in net benefit, 1 = most sensitive |

### 2.15 `poc_imports`
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK CASCADE |
| source_system | text | not null, CHECK in (`poc4`,`poc4_file`) - extended per new adapter |
| source_ref | jsonb | not null: `{document_id, analysis_id, base_url_label}` (no secrets) |
| source_version | text | e.g. POC 4 `updated_at` / opportunities fingerprint |
| source_stale | boolean | not null default false (POC 4 `stale` flag at import time) |
| snapshot | jsonb | not null: raw data fetched (process, bottlenecks, opportunities, simulation) |
| snapshot_hash | text | not null, sha256 |
| status | text | not null, CHECK in (`previewed`,`imported`,`applied`,`superseded`,`failed`) |
| validation_report | jsonb | not null default `{}` (issues list) |
| supersedes_import_id | uuid | FK -> poc_imports SET NULL (refresh chain) |
| imported_by | text | |
| created_at, applied_at | timestamptz | |
Index: (`case_id`,`created_at` desc); (`source_system`, `(source_ref->>'analysis_id')`).

### 2.16 `poc_import_items` (field-level traceability)
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| import_id | uuid | FK CASCADE |
| entity_type | text | not null, CHECK in (`process_step`,`bottleneck`,`opportunity`,`simulation_scenario`,`simulation_input`,`recommendation_estimate`) |
| source_entity_id | text | POC 4 id (step id, opportunity id, scenario name) |
| source_path | text | e.g. `simulation.scenarios[1].time_reduction_pct` |
| target_kind | text | CHECK in (`case_input`,`benefit_item`,`assumption`,`risk`,`scenario_adjustment`,`context_only`) |
| target_id | uuid | row created on apply (polymorphic, not FK) |
| original_value | jsonb | not null; as in POC 4 |
| mapped_value | jsonb | not null; after unit/scale conversion (e.g. 35 -> 0.35) |
| current_value | jsonb | not null; after user edits |
| user_edited | boolean | not null default false |
| decision | text | not null default `pending`, CHECK in (`pending`,`accepted`,`rejected`) |
| validation_status | text | not null default `ok`, CHECK in (`ok`,`warning`,`error`) |
| validation_messages | jsonb | not null default `[]` |
| is_ai_estimate | boolean | not null default false |
| created_at, updated_at | timestamptz | |
Index: (`import_id`,`entity_type`).

### 2.17 `approvals`
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK CASCADE |
| case_revision | integer | not null (what was approved) |
| analysis_id | uuid | FK -> financial_analyses SET NULL |
| report_id | uuid | FK -> reports SET NULL (nullable) |
| status | text | not null default `requested`, CHECK in (`requested`,`approved`,`rejected`,`withdrawn`,`invalidated`) |
| requested_by | text | |
| decided_by | text | null until decided; CHECK decided_by IS NOT NULL when status in (`approved`,`rejected`) |
| comment | text | required (CHECK length > 0) when rejected |
| requested_at | timestamptz | not null |
| decided_at | timestamptz | |
| invalidated_reason | text | e.g. `case edited` |
Constraints: partial unique index on (`case_id`) WHERE status = `requested` (one open request). Creating a request additionally requires (application + trigger-free check) that the referenced analysis has `analysis_scope = 'combined'` and `case_revision` equal to the case's current revision.

### 2.18 `reports`
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK CASCADE |
| analysis_id | uuid | FK -> financial_analyses, not null (numbers source) |
| agent_run_id | uuid | FK -> agent_runs SET NULL (Output Builder narrative) |
| case_revision | integer | not null |
| version_no | integer | not null, assigned when the request is accepted (so a `failed` report keeps its number); UNIQUE (`case_id`,`version_no`) |
| status | text | not null default `queued`, CHECK in (`queued`,`generating`,`draft`,`final`,`superseded`,`failed`); lifecycle below |
| stage | text | CHECK in (`narrative`,`validating`,`rendering`) or null; what a `generating` report is doing (progress for polling) |
| error | text | set when `failed` (error code + message, no prompts or secrets) |
| content | jsonb | **null until the report reaches `draft`**; then the structured report (sections, narrative, tables referencing result ids). CHECK `status NOT IN ('draft','final','superseded') OR content IS NOT NULL` |
| content_hash | text | null until `draft`; then not null |
| started_at, finished_at | timestamptz | set when generation starts / ends (success or failure) |
| formats_generated | text[] | e.g. `{md,docx,json}` |
| storage_path | text | optional, for generated files in a private bucket `reports` |
| generated_by | text | |
| created_at | timestamptz | |

### 2.19 `case_events` (audit log, append-only)
| Column | Type | Constraints / notes |
|---|---|---|
| id | bigint identity | PK |
| case_id | uuid | FK CASCADE |
| revision | integer | revision after the event |
| event_type | text | not null, e.g. `case.created`, `item.updated`, `import.applied`, `agent.run_succeeded`, `analysis.created`, `approval.decided`, `report.generated` |
| entity_type | text | |
| entity_id | uuid | |
| actor | text | |
| diff | jsonb | `{before, after}` for field changes |
| created_at | timestamptz | |
Index: (`case_id`,`id` desc). No UPDATE/DELETE from the application.

### 2.20 `case_versions` (immutable snapshots)
| Column | Type | Constraints / notes |
|---|---|---|
| id | uuid | PK |
| case_id | uuid | FK CASCADE |
| version_no | integer | not null; UNIQUE (`case_id`,`version_no`) |
| reason | text | CHECK in (`pipeline_completed`,`analysis_created`,`submitted`,`approved`,`rejected`,`report_generated`,`manual`) |
| case_revision | integer | |
| snapshot | jsonb | not null: case + all accepted rows + scenarios + adjustments |
| analysis_id | uuid | FK SET NULL |
| created_by | text | |
| created_at | timestamptz | |

## 3. Relationship summary
- A case owns everything (cascade). Deleting a case removes its data; `archived` status is the normal path.
- Model rows (`case_inputs`, `cost_items`, `benefit_items`, `assumptions`, `risks`, `scenarios`) optionally point to their origin: `import_item_id` (POC 4) or `agent_run_id` (agent). Origin FKs use `SET NULL` so history deletion never breaks the model.
- `scenarios` -> `scenario_adjustments` define what-if changes over the expected data. `scenario_results` stores evaluation per analysis, not per scenario, so a past analysis stays intact after scenarios change.
- `financial_analyses` stores an `input_snapshot` so any result can be reproduced and audited even if rows change later.
- `reports` and `approvals` reference an analysis and a case revision, which is how "approved what exactly?" is answered.

## 4. Integrity rules enforced outside CHECK constraints (application / validation layer)
- Rows with `status <> 'accepted'` are ignored by the engine.
- At most one current analysis per case (unique partial index).
- Editing any accepted row increments `business_cases.revision`, marks the current analysis stale (by revision comparison), and invalidates an open or approved `approvals` row (`status = invalidated`).
- Referenced keys (`volume_input_key` on benefits and costs) must exist among accepted `case_inputs`, with a per-month unit; reported by validation, not by FK.
- **Same-case integrity:** a row's `agent_run_id`, `import_item_id`, a scenario's adjustments and every polymorphic reference must belong to the same `case_id`. This is verified by the service layer on write (a database-level composite foreign key `(id, case_id)` is possible but deliberately not used in the POC to keep the schema simple `[NEED: approve]`).
- Polymorphic references have no FK: `assumptions.linked_entity_id`, `scenario_adjustments.target_id`, `sensitivity_results.driver_id`, `poc_import_items.target_id`, `risks.affected_driver_refs`, `source_refs[].id`. Dangling references are reported as validation warnings (`source.dangling`).
- Percent conversion (0-100 -> fraction) happens at import mapping, never in the engine.

## 4A. Value constraints mirrored in the database
The authoritative list of limits is `financial-model.md` section 9.3. The database enforces the subset that does not depend on other tables, as CHECK constraints: enumerations; `horizon_months` 12-60; amounts 0..1e12 (`numeric(18,2)`); unit costs/values and volumes 0..1e9 (`numeric(18,4)`); rates 0-1 (`numeric(9,6)`); uncertainty multipliers `0 < low <= 1 <= high <= 5`; months (cost start 0-60, benefit start 1-60, ramps 0-36, `end_month >= start_month`); `currency` `^[A-Z]{3}$`; text length limits (names 1-200, notes/rationale <= 4,000); `source_refs` array of at most 20. Limits that need the case horizon or other rows (start month <= horizon, key existence, item counts per case, totals <= 1e15) are enforced by the validation service and reported with the codes in `api-design.md`.

## 5. Row-level security, schema access and storage
- `alter table poc6.<each table> enable row level security` on all 20 tables, **with no policies for `anon` or `authenticated`**; only the backend's service-role key (which bypasses RLS) can read or write. This is the POC 4 pattern.
- Because RLS is enabled with no policies, exposing schema `poc6` in the Data API settings does not let anonymous clients read data. The service role additionally needs `USAGE` on schema `poc6` and table privileges (`GRANT ALL ON ALL TABLES IN SCHEMA poc6 TO service_role` plus `ALTER DEFAULT PRIVILEGES`); these grants belong to the Stage 2 schema file. The anon and authenticated roles receive **no** grants on `poc6`.
- The service-role key lives only in the backend environment. See `system-architecture.md` section 9 for how the API itself is protected.
- If per-user access is introduced (OQ-1, phase 2), add `owner_id` to `business_cases` and policies in a later stage.
- Optional private bucket `reports` for generated files (POC 4 uses a private bucket `sops`).

## 6. POC 4 to POC 6 source mapping (field level)
| POC 4 source | POC 6 target | Transformation |
|---|---|---|
| `analyses.process.title, summary` | `business_cases.use_case_title`, `use_case_description` (if empty) | copy |
| `process.steps[]` (`id,name,role,duration,description`) | `poc_import_items` `process_step`; `case_inputs` category `process` for steps the user keeps | duration free text kept as `value_text`; numeric only if user confirms (POC 4 does not parse "2 days") |
| `bottlenecks.findings[]` | `poc_import_items` `bottleneck`; `risks` / `assumptions` / Scoper context | `severity` -> risk `impact`; `evidence_type` kept |
| `opportunities.opportunities[]` where `status = accepted` | `benefit_items` (draft, `proposed`) with `import_item_id` set and `source_refs` entry `{type:import_item, system:poc4, id:<import item>}` (the opportunity id is the item's `source_entity_id`) | title/description/reasoning copied; `expected_benefit` is qualitative so **no amounts are created**; user or Benefit Modeller supplies parameters |
| `simulation.inputs.monthly_volume` | `case_inputs` key `monthly_volume`, unit `cases/month` | copy; the unit is set by the importer so the per-month rule (`financial-model.md` 9.3) passes |
| `simulation.inputs.time_minutes_per_case` | `case_inputs` key `minutes_per_case` | copy |
| `simulation.inputs.effort_minutes_per_case` | `case_inputs` key `effort_minutes_per_case` | copy |
| `simulation.inputs.labour_cost_per_hour` | `case_inputs` key `loaded_hourly_rate` | copy |
| `simulation.scenarios[expected].time_reduction_pct` / `effort_reduction_pct` | benefit parameter `quantity_saved_per_unit` = minutes_per_case x pct/100 (proposed) | /100; flagged `ai_estimate` |
| `simulation.scenarios[conservative]` / `[optimistic]` | `scenario_adjustments` for `worst` / `best` (ratio of that scenario's pct to expected's) | conservative -> worst, optimistic -> best; flagged `ai_estimate` |
| `simulation.scenarios[*].assumptions`, `reasoning`, `confidence` | `assumptions` (`source_type=import`), item `confidence` | copy |
| `simulation.scenarios[*].savings.monthly_cost_saved` | cross-check only (`context_only`) | compared with the engine result; difference reported as validation warning |
| `Stage4Out.stale`, `simulation.opportunities_fingerprint` | `poc_imports.source_stale`, `source_version` | copy |
| Implementation costs | **none in POC 4** | always entered by user or Cost Modeller `[NEED: confirm no cost data exists in POC 4 beyond labour rate]` |
