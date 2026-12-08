-- Steps 8-10: financial_analyses, scenario_results, cashflow_periods, sensitivity_results.

-- Step 8
create table poc6.financial_analyses (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  case_revision integer not null,
  input_hash text not null,
  engine_version text not null,
  analysis_scope text not null,
  config jsonb not null,
  input_snapshot jsonb not null,
  warnings jsonb not null default '[]'::jsonb,
  is_current boolean not null default true,
  created_by text,
  created_at timestamptz not null default now(),
  -- 'empty' is rejected before storage (financial-model.md 9.1)
  constraint ck_financial_analyses_scope check (analysis_scope in ('cost_only','benefit_only','combined')),
  constraint ck_financial_analyses_warnings check (jsonb_typeof(warnings) = 'array')
);

-- Step 9
create table poc6.scenario_results (
  id uuid primary key default gen_random_uuid(),
  analysis_id uuid not null references poc6.financial_analyses(id) on delete cascade,
  scenario_id uuid references poc6.scenarios(id) on delete set null,
  scenario_kind text not null,
  scenario_name text not null,
  initial_investment numeric(18,2) not null,
  total_recurring_costs numeric(18,2) not null,
  total_costs numeric(18,2) not null,
  total_benefits numeric(18,2) not null,
  capacity_benefits numeric(18,2) not null default 0,
  net_benefit numeric(18,2) not null,
  roi numeric(12,6),
  payback_months numeric(8,2),
  payback_status text not null,
  npv numeric(18,2),
  annual_summary jsonb not null,
  constraint uq_scenario_results unique (analysis_id, scenario_kind, scenario_name),
  constraint ck_scenario_results_payback_status check (payback_status in ('reached','not_reached','immediate','no_benefit')),
  constraint ck_scenario_results_payback check ((payback_status in ('reached','immediate')) = (payback_months is not null)),
  constraint ck_scenario_results_annual check (jsonb_typeof(annual_summary) = 'array')
);

-- Step 10
create table poc6.cashflow_periods (
  scenario_result_id uuid not null references poc6.scenario_results(id) on delete cascade,
  period_index smallint not null,
  one_time_cost numeric(18,2) not null,
  recurring_cost numeric(18,2) not null,
  benefit numeric(18,2) not null,
  capacity_benefit numeric(18,2) not null,
  net numeric(18,2) not null,
  cumulative_net numeric(18,2) not null,
  primary key (scenario_result_id, period_index),
  constraint ck_cashflow_periods_index check (period_index between 0 and 60)
);

create table poc6.sensitivity_results (
  id uuid primary key default gen_random_uuid(),
  analysis_id uuid not null references poc6.financial_analyses(id) on delete cascade,
  driver_type text not null,
  driver_id uuid,  -- polymorphic, not a foreign key
  driver_label text not null,
  parameter text not null,
  low_value numeric(18,6) not null,
  base_value numeric(18,6) not null,
  high_value numeric(18,6) not null,
  roi_low numeric(12,6),
  roi_high numeric(12,6),
  net_benefit_low numeric(18,2) not null,
  net_benefit_high numeric(18,2) not null,
  payback_low numeric(8,2),
  payback_high numeric(8,2),
  rank smallint,
  constraint ck_sensitivity_results_driver_type check (driver_type in ('benefit_item','cost_item','global'))
);
