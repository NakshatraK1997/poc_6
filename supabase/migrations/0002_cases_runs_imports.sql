-- Steps 1-5: business_cases, pipeline_runs, agent_runs, poc_imports, poc_import_items.

-- Step 1
create table poc6.business_cases (
  id uuid primary key default gen_random_uuid(),
  title text not null,
  mode text not null,
  status text not null default 'draft',
  revision integer not null default 1,
  currency char(3) not null,  -- no default: the application supplies DEFAULT_CURRENCY from its environment
  horizon_months smallint not null default 36,
  discount_rate_annual numeric(9,6),
  company_name text,
  industry text,
  use_case_title text,
  use_case_description text,
  scope_summary text,
  out_of_scope text,
  created_by text,
  updated_by text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint ck_business_cases_title check (char_length(title) between 1 and 200 and title !~ '[[:cntrl:]]'),
  constraint ck_business_cases_mode check (mode in ('independent','integrated')),
  constraint ck_business_cases_status check (status in ('draft','scoped','modelled','analysed','in_review','approved','rejected','archived')),
  constraint ck_business_cases_revision check (revision >= 1),
  constraint ck_business_cases_currency check (currency ~ '^[A-Z]{3}$'),
  constraint ck_business_cases_horizon check (horizon_months between 12 and 60),
  constraint ck_business_cases_discount check (discount_rate_annual is null or discount_rate_annual between 0 and 1),
  constraint ck_business_cases_short_text check (
    coalesce(char_length(company_name),0) <= 200 and coalesce(char_length(industry),0) <= 200
    and coalesce(char_length(use_case_title),0) <= 200
    and coalesce(char_length(created_by),0) <= 200 and coalesce(char_length(updated_by),0) <= 200),
  constraint ck_business_cases_long_text check (
    coalesce(char_length(use_case_description),0) <= 4000 and coalesce(char_length(scope_summary),0) <= 4000
    and coalesce(char_length(out_of_scope),0) <= 4000)
);

-- Step 2
create table poc6.pipeline_runs (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  status text not null,
  agents_requested text[],
  options jsonb,
  case_revision_at_start integer,
  error text,
  started_at timestamptz,
  finished_at timestamptz,
  created_at timestamptz not null default now(),
  requested_by text,
  constraint ck_pipeline_runs_status check (status in ('queued','running','awaiting_review','succeeded','failed','cancelled')),
  constraint ck_pipeline_runs_agents check (agents_requested is null or agents_requested <@ array['scoper','cost_modeller','benefit_modeller','risk_sensitivity','output_builder']::text[])
);

-- Step 3
create table poc6.agent_runs (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  pipeline_run_id uuid references poc6.pipeline_runs(id) on delete set null,
  agent text not null,
  status text not null,
  attempt_count smallint not null default 1,
  input_snapshot jsonb,
  input_hash text,
  output jsonb,
  raw_output text,
  proposals_applied boolean not null default false,
  provider text,
  model text,
  prompt_tokens integer,
  completion_tokens integer,
  case_revision integer,
  prompt_version text,
  error text,
  started_at timestamptz,
  finished_at timestamptz,
  created_at timestamptz not null default now(),
  constraint ck_agent_runs_agent check (agent in ('scoper','cost_modeller','benefit_modeller','risk_sensitivity','output_builder')),
  constraint ck_agent_runs_status check (status in ('queued','running','succeeded','failed','cancelled')),
  constraint ck_agent_runs_attempts check (attempt_count >= 1)
);

-- Step 4 (the self reference is nullable, so one statement is enough)
create table poc6.poc_imports (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  source_system text not null,
  source_ref jsonb not null,
  source_version text,
  source_stale boolean not null default false,
  snapshot jsonb not null,
  snapshot_hash text not null,
  status text not null,
  validation_report jsonb not null default '{}'::jsonb,
  supersedes_import_id uuid references poc6.poc_imports(id) on delete set null,
  imported_by text,
  created_at timestamptz not null default now(),
  applied_at timestamptz,
  constraint ck_poc_imports_source_system check (source_system in ('poc4','poc4_file')),
  constraint ck_poc_imports_status check (status in ('previewed','imported','applied','superseded','failed'))
);

-- Step 5
create table poc6.poc_import_items (
  id uuid primary key default gen_random_uuid(),
  import_id uuid not null references poc6.poc_imports(id) on delete cascade,
  entity_type text not null,
  source_entity_id text,
  source_path text,
  target_kind text,
  target_id uuid,  -- polymorphic, deliberately not a foreign key
  original_value jsonb not null,
  mapped_value jsonb not null,
  current_value jsonb not null,
  user_edited boolean not null default false,
  decision text not null default 'pending',
  validation_status text not null default 'ok',
  validation_messages jsonb not null default '[]'::jsonb,
  is_ai_estimate boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint ck_poc_import_items_entity check (entity_type in ('process_step','bottleneck','opportunity','simulation_scenario','simulation_input','recommendation_estimate')),
  constraint ck_poc_import_items_target check (target_kind is null or target_kind in ('case_input','benefit_item','assumption','risk','scenario_adjustment','context_only')),
  constraint ck_poc_import_items_decision check (decision in ('pending','accepted','rejected')),
  constraint ck_poc_import_items_validation check (validation_status in ('ok','warning','error'))
);
