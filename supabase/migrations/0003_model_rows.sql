-- Steps 6-7: case_inputs, cost_items, benefit_items, assumptions, risks, scenarios, scenario_adjustments.
-- "Completeness" CHECKs apply to status = 'accepted' rows only (database-design.md conventions);
-- range, enumeration and length CHECKs always apply.

-- Step 6a
create table poc6.case_inputs (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  category text not null,
  key text not null,
  label text not null,
  value_numeric numeric(18,4),
  value_text text,
  unit text,
  source_type text not null,
  status text not null default 'accepted',
  import_item_id uuid references poc6.poc_import_items(id) on delete set null,
  agent_run_id uuid references poc6.agent_runs(id) on delete set null,
  source_refs jsonb not null default '[]'::jsonb,
  user_edited boolean not null default false,
  notes text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint ck_case_inputs_category check (category in ('company','process','volume','current_cost','scope','other')),
  constraint ck_case_inputs_key check (key ~ '^[a-z][a-z0-9_]{0,62}$'),
  constraint ck_case_inputs_label check (char_length(label) between 1 and 200 and label !~ '[[:cntrl:]]'),
  constraint ck_case_inputs_value_present check (value_numeric is not null or value_text is not null),
  constraint ck_case_inputs_value_range check (
    case when category in ('volume','current_cost') then value_numeric is null or value_numeric between 0 and 1000000000
         else value_numeric is null or value_numeric between -100000000000000 and 100000000000000 end),
  constraint ck_case_inputs_text check (coalesce(char_length(value_text),0) <= 4000 and coalesce(char_length(unit),0) <= 100 and coalesce(char_length(notes),0) <= 4000),
  constraint ck_case_inputs_source_type check (source_type in ('user','import','agent')),
  constraint ck_case_inputs_status check (status in ('proposed','accepted','rejected')),
  constraint ck_case_inputs_source_refs check (jsonb_typeof(source_refs) = 'array' and jsonb_array_length(source_refs) <= 20)
);

-- Step 6b
create table poc6.cost_items (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  name text not null,
  cost_type text not null,
  cost_method text not null default 'fixed',
  category text not null,
  amount numeric(18,2),
  unit_cost numeric(18,4),
  unit_label text,
  volume_per_month numeric(18,4),
  volume_input_key text,
  quantity numeric(18,4),
  volume_ramp_months smallint not null default 0,
  frequency text,
  start_month smallint not null default 0,
  end_month smallint,
  annual_escalation_rate numeric(9,6) not null default 0,
  uncertainty_low_rate numeric(9,6),
  uncertainty_high_rate numeric(9,6),
  source_type text not null,
  status text not null default 'accepted',
  import_item_id uuid references poc6.poc_import_items(id) on delete set null,
  agent_run_id uuid references poc6.agent_runs(id) on delete set null,
  source_refs jsonb not null default '[]'::jsonb,
  user_edited boolean not null default false,
  confidence text,
  evidence_type text,
  rationale text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint ck_cost_items_name check (char_length(name) between 1 and 200 and name !~ '[[:cntrl:]]'),
  constraint ck_cost_items_cost_type check (cost_type in ('one_time','recurring')),
  constraint ck_cost_items_cost_method check (cost_method in ('fixed','volume_x_unit')),
  constraint ck_cost_items_category check (category in ('licence','infrastructure','development','integration','data_preparation','training','change_management','support_maintenance','llm_usage','personnel','contingency','other')),
  constraint ck_cost_items_amount check (amount is null or amount between 0 and 1000000000000),
  constraint ck_cost_items_unit_cost check (unit_cost is null or unit_cost between 0 and 1000000000),
  constraint ck_cost_items_volume check (volume_per_month is null or volume_per_month between 0 and 1000000000),
  constraint ck_cost_items_quantity check (quantity is null or quantity between 0 and 1000000000),
  constraint ck_cost_items_volume_key check (volume_input_key is null or volume_input_key ~ '^[a-z][a-z0-9_]{0,62}$'),
  constraint ck_cost_items_ramp check (volume_ramp_months between 0 and 36),
  constraint ck_cost_items_frequency check (frequency is null or frequency in ('monthly','quarterly','annual')),
  constraint ck_cost_items_start check (start_month between 0 and 60),
  constraint ck_cost_items_end check (end_month is null or (end_month >= start_month and end_month <= 60)),
  constraint ck_cost_items_escalation check (annual_escalation_rate between 0 and 1),
  constraint ck_cost_items_uncertainty check (
    (uncertainty_low_rate is null and uncertainty_high_rate is null)
    or (uncertainty_low_rate is not null and uncertainty_high_rate is not null
        and uncertainty_low_rate > 0 and uncertainty_low_rate <= 1 and uncertainty_high_rate >= 1 and uncertainty_high_rate <= 5)),
  constraint ck_cost_items_unit_label check (coalesce(char_length(unit_label),0) <= 100),
  constraint ck_cost_items_rationale check (coalesce(char_length(rationale),0) <= 4000),
  constraint ck_cost_items_source_type check (source_type in ('user','import','agent')),
  constraint ck_cost_items_status check (status in ('proposed','accepted','rejected')),
  constraint ck_cost_items_source_refs check (jsonb_typeof(source_refs) = 'array' and jsonb_array_length(source_refs) <= 20),
  constraint ck_cost_items_confidence check (confidence is null or confidence in ('low','medium','high')),
  constraint ck_cost_items_evidence check (evidence_type is null or evidence_type in ('user_provided','document_supported','ai_inferred')),
  constraint ck_cost_items_evidence_source check (evidence_type is distinct from 'document_supported' or jsonb_array_length(source_refs) > 0),
  -- completeness: accepted rows only
  constraint ck_cost_items_frequency_required check (status <> 'accepted' or ((cost_type = 'recurring') = (frequency is not null))),
  constraint ck_cost_items_one_time_end check (status <> 'accepted' or cost_type <> 'one_time' or end_month is null),
  constraint ck_cost_items_fixed check (status <> 'accepted' or cost_method <> 'fixed' or
    (amount is not null and unit_cost is null and volume_per_month is null and volume_input_key is null and quantity is null)),
  constraint ck_cost_items_variable_recurring check (status <> 'accepted' or cost_method <> 'volume_x_unit' or cost_type <> 'recurring' or
    (unit_cost is not null and amount is null and frequency = 'monthly' and quantity is null
     and (volume_per_month is not null or volume_input_key is not null))),
  constraint ck_cost_items_variable_one_time check (status <> 'accepted' or cost_method <> 'volume_x_unit' or cost_type <> 'one_time' or
    (unit_cost is not null and amount is null and quantity is not null and volume_per_month is null
     and volume_input_key is null and volume_ramp_months = 0))
);

-- Step 6c
create table poc6.benefit_items (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  name text not null,
  benefit_type text not null,
  calc_method text not null,
  volume_per_month numeric(18,4),
  volume_input_key text,
  quantity_saved_per_unit numeric(18,4),
  value_per_unit numeric(18,4),
  fixed_monthly_amount numeric(18,2),
  realisation_rate numeric(9,6) not null default 1,
  ramp_months smallint not null default 0,
  start_month smallint not null default 1,
  end_month smallint,
  include_in_roi boolean not null default true,
  uncertainty_low_rate numeric(9,6),
  uncertainty_high_rate numeric(9,6),
  source_type text not null,
  status text not null default 'accepted',
  import_item_id uuid references poc6.poc_import_items(id) on delete set null,
  agent_run_id uuid references poc6.agent_runs(id) on delete set null,
  source_refs jsonb not null default '[]'::jsonb,
  user_edited boolean not null default false,
  confidence text,
  evidence_type text,
  rationale text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint ck_benefit_items_name check (char_length(name) between 1 and 200 and name !~ '[[:cntrl:]]'),
  constraint ck_benefit_items_type check (benefit_type in ('time_saving','cost_reduction','error_reduction','revenue_uplift','risk_avoidance','other')),
  constraint ck_benefit_items_method check (calc_method in ('time_x_rate','unit_saving','fixed_monthly')),
  constraint ck_benefit_items_volume check (volume_per_month is null or volume_per_month between 0 and 1000000000),
  constraint ck_benefit_items_volume_key check (volume_input_key is null or volume_input_key ~ '^[a-z][a-z0-9_]{0,62}$'),
  constraint ck_benefit_items_quantity check (quantity_saved_per_unit is null or quantity_saved_per_unit between 0 and 1000000),
  constraint ck_benefit_items_value check (value_per_unit is null or value_per_unit between 0 and 1000000000),
  constraint ck_benefit_items_fixed check (fixed_monthly_amount is null or fixed_monthly_amount between 0 and 1000000000000),
  constraint ck_benefit_items_realisation check (realisation_rate between 0 and 1),
  constraint ck_benefit_items_ramp check (ramp_months between 0 and 36),
  constraint ck_benefit_items_start check (start_month between 1 and 60),
  constraint ck_benefit_items_end check (end_month is null or (end_month >= start_month and end_month <= 60)),
  constraint ck_benefit_items_uncertainty check (
    (uncertainty_low_rate is null and uncertainty_high_rate is null)
    or (uncertainty_low_rate is not null and uncertainty_high_rate is not null
        and uncertainty_low_rate > 0 and uncertainty_low_rate <= 1 and uncertainty_high_rate >= 1 and uncertainty_high_rate <= 5)),
  constraint ck_benefit_items_rationale check (coalesce(char_length(rationale),0) <= 4000),
  constraint ck_benefit_items_source_type check (source_type in ('user','import','agent')),
  constraint ck_benefit_items_status check (status in ('proposed','accepted','rejected')),
  constraint ck_benefit_items_source_refs check (jsonb_typeof(source_refs) = 'array' and jsonb_array_length(source_refs) <= 20),
  constraint ck_benefit_items_confidence check (confidence is null or confidence in ('low','medium','high')),
  constraint ck_benefit_items_evidence check (evidence_type is null or evidence_type in ('user_provided','document_supported','ai_inferred')),
  constraint ck_benefit_items_evidence_source check (evidence_type is distinct from 'document_supported' or jsonb_array_length(source_refs) > 0),
  -- completeness: accepted rows only
  constraint ck_benefit_items_complete check (status <> 'accepted' or
    (calc_method in ('time_x_rate','unit_saving')
       and (volume_per_month is not null or volume_input_key is not null)
       and quantity_saved_per_unit is not null and value_per_unit is not null)
    or (calc_method = 'fixed_monthly' and fixed_monthly_amount is not null))
);

-- Step 6d
create table poc6.assumptions (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  statement text not null,
  category text,
  linked_entity_type text,
  linked_entity_id uuid,  -- polymorphic, not a foreign key; the service layer checks the case
  impact_level text,
  validated boolean not null default false,
  source_type text not null,
  status text not null default 'accepted',
  import_item_id uuid references poc6.poc_import_items(id) on delete set null,
  agent_run_id uuid references poc6.agent_runs(id) on delete set null,
  source_refs jsonb not null default '[]'::jsonb,
  user_edited boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint ck_assumptions_statement check (char_length(statement) between 1 and 4000),
  constraint ck_assumptions_category check (category is null or category in ('scope','volume','cost','benefit','adoption','technical','organisational','financial','other')),
  constraint ck_assumptions_link_type check (linked_entity_type is null or linked_entity_type in ('cost_item','benefit_item','case_input','scenario')),
  constraint ck_assumptions_link_pair check ((linked_entity_type is null) = (linked_entity_id is null)),
  constraint ck_assumptions_impact check (impact_level is null or impact_level in ('low','medium','high')),
  constraint ck_assumptions_source_type check (source_type in ('user','import','agent')),
  constraint ck_assumptions_status check (status in ('proposed','accepted','rejected')),
  constraint ck_assumptions_source_refs check (jsonb_typeof(source_refs) = 'array' and jsonb_array_length(source_refs) <= 20)
);

-- Step 6e
create table poc6.risks (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  title text not null,
  description text not null,
  category text,
  likelihood text,
  impact text,
  affected_driver_refs jsonb not null default '[]'::jsonb,
  mitigation text,
  owner text,
  source_type text not null,
  status text not null default 'accepted',
  import_item_id uuid references poc6.poc_import_items(id) on delete set null,
  agent_run_id uuid references poc6.agent_runs(id) on delete set null,
  source_refs jsonb not null default '[]'::jsonb,
  user_edited boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint ck_risks_title check (char_length(title) between 1 and 200 and title !~ '[[:cntrl:]]'),
  constraint ck_risks_text check (char_length(description) <= 4000 and coalesce(char_length(mitigation),0) <= 4000 and coalesce(char_length(owner),0) <= 200),
  constraint ck_risks_category check (category is null or category in ('delivery','adoption','technical','data_quality','compliance','vendor','financial','other')),
  constraint ck_risks_likelihood check (likelihood is null or likelihood in ('low','medium','high')),
  constraint ck_risks_impact check (impact is null or impact in ('low','medium','high')),
  constraint ck_risks_driver_refs check (jsonb_typeof(affected_driver_refs) = 'array'),
  constraint ck_risks_source_type check (source_type in ('user','import','agent')),
  constraint ck_risks_status check (status in ('proposed','accepted','rejected')),
  constraint ck_risks_source_refs check (jsonb_typeof(source_refs) = 'array' and jsonb_array_length(source_refs) <= 20)
);

-- Step 6f
create table poc6.scenarios (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  kind text not null,
  name text not null,
  description text,
  rationale text,
  source_type text not null,
  status text not null default 'accepted',
  import_item_id uuid references poc6.poc_import_items(id) on delete set null,
  agent_run_id uuid references poc6.agent_runs(id) on delete set null,
  source_refs jsonb not null default '[]'::jsonb,
  user_edited boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint ck_scenarios_kind check (kind in ('worst','expected','best','custom')),
  constraint ck_scenarios_name check (char_length(name) between 1 and 200 and name !~ '[[:cntrl:]]'),
  constraint ck_scenarios_text check (coalesce(char_length(description),0) <= 4000 and coalesce(char_length(rationale),0) <= 4000),
  constraint ck_scenarios_source_type check (source_type in ('user','import','agent')),
  constraint ck_scenarios_status check (status in ('proposed','accepted','rejected')),
  constraint ck_scenarios_source_refs check (jsonb_typeof(source_refs) = 'array' and jsonb_array_length(source_refs) <= 20)
);

-- Step 7
create table poc6.scenario_adjustments (
  id uuid primary key default gen_random_uuid(),
  scenario_id uuid not null references poc6.scenarios(id) on delete cascade,
  target_type text not null,
  target_id uuid,  -- polymorphic (cost or benefit item), not a foreign key
  target_key text,
  parameter text not null,
  value numeric(18,6) not null,
  rationale text,
  source_refs jsonb not null default '[]'::jsonb,
  constraint ck_scenario_adjustments_target_type check (target_type in ('global','cost_item','benefit_item','cost_category','benefit_type')),
  constraint ck_scenario_adjustments_parameter check (parameter in ('benefit_multiplier','volume_multiplier','realisation_multiplier','cost_multiplier','one_time_cost_multiplier','recurring_cost_multiplier','delay_months','ramp_extra_months')),
  constraint ck_scenario_adjustments_target check (
    (target_type = 'global' and target_id is null and target_key is null)
    or (target_type in ('cost_item','benefit_item') and target_id is not null and target_key is null)
    or (target_type in ('cost_category','benefit_type') and target_key is not null and target_id is null)),
  constraint ck_scenario_adjustments_value check (
    (parameter in ('delay_months','ramp_extra_months') and value = trunc(value) and value between 0 and 24)
    or (parameter not in ('delay_months','ramp_extra_months') and value > 0 and value <= 5)),
  constraint ck_scenario_adjustments_rationale check (coalesce(char_length(rationale),0) <= 4000),
  constraint ck_scenario_adjustments_source_refs check (jsonb_typeof(source_refs) = 'array' and jsonb_array_length(source_refs) <= 20)
);
