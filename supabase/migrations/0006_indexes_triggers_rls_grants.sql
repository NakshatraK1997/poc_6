-- Step 14: indexes, partial unique indexes, updated_at triggers, RLS, grants.

-- indexes
create index ix_business_cases_status on poc6.business_cases (status);
create index ix_business_cases_mode on poc6.business_cases (mode);
create index ix_business_cases_updated_at on poc6.business_cases (updated_at desc);
create index ix_business_cases_title_lower on poc6.business_cases (lower(title));
create index ix_case_inputs_case_category on poc6.case_inputs (case_id, category);
create index ix_cost_items_case_type on poc6.cost_items (case_id, cost_type);
create index ix_benefit_items_case on poc6.benefit_items (case_id);
create index ix_assumptions_case on poc6.assumptions (case_id);
create index ix_risks_case on poc6.risks (case_id);
create index ix_scenarios_case on poc6.scenarios (case_id);
create index ix_scenario_adjustments_scenario on poc6.scenario_adjustments (scenario_id);
create index ix_pipeline_runs_case on poc6.pipeline_runs (case_id);
create index ix_agent_runs_case_agent on poc6.agent_runs (case_id, agent, created_at desc);
create index ix_poc_imports_case on poc6.poc_imports (case_id, created_at desc);
create index ix_poc_imports_source on poc6.poc_imports (source_system, (source_ref->>'analysis_id'));
create index ix_poc_import_items_import on poc6.poc_import_items (import_id, entity_type);
create index ix_financial_analyses_case on poc6.financial_analyses (case_id);
create index ix_scenario_results_analysis on poc6.scenario_results (analysis_id);
create index ix_sensitivity_results_analysis on poc6.sensitivity_results (analysis_id);
create index ix_reports_case on poc6.reports (case_id);
create index ix_approvals_case on poc6.approvals (case_id);
create index ix_case_events_case on poc6.case_events (case_id, id desc);
create index ix_case_versions_case on poc6.case_versions (case_id);

-- partial unique indexes
create unique index ux_case_inputs_case_key on poc6.case_inputs (case_id, key) where status <> 'rejected';
create unique index ux_scenarios_case_kind on poc6.scenarios (case_id, kind) where kind <> 'custom';
create unique index ux_financial_analyses_current on poc6.financial_analyses (case_id) where is_current;
create unique index ux_approvals_open on poc6.approvals (case_id) where status = 'requested';

-- updated_at triggers (every table that has the column)
create trigger trg_business_cases_updated_at before update on poc6.business_cases for each row execute function poc6.set_updated_at();
create trigger trg_case_inputs_updated_at before update on poc6.case_inputs for each row execute function poc6.set_updated_at();
create trigger trg_cost_items_updated_at before update on poc6.cost_items for each row execute function poc6.set_updated_at();
create trigger trg_benefit_items_updated_at before update on poc6.benefit_items for each row execute function poc6.set_updated_at();
create trigger trg_assumptions_updated_at before update on poc6.assumptions for each row execute function poc6.set_updated_at();
create trigger trg_risks_updated_at before update on poc6.risks for each row execute function poc6.set_updated_at();
create trigger trg_scenarios_updated_at before update on poc6.scenarios for each row execute function poc6.set_updated_at();
create trigger trg_poc_import_items_updated_at before update on poc6.poc_import_items for each row execute function poc6.set_updated_at();

-- row level security on all 20 tables, with NO policies for anon/authenticated
alter table poc6.business_cases enable row level security;
alter table poc6.pipeline_runs enable row level security;
alter table poc6.agent_runs enable row level security;
alter table poc6.poc_imports enable row level security;
alter table poc6.poc_import_items enable row level security;
alter table poc6.case_inputs enable row level security;
alter table poc6.cost_items enable row level security;
alter table poc6.benefit_items enable row level security;
alter table poc6.assumptions enable row level security;
alter table poc6.risks enable row level security;
alter table poc6.scenarios enable row level security;
alter table poc6.scenario_adjustments enable row level security;
alter table poc6.financial_analyses enable row level security;
alter table poc6.scenario_results enable row level security;
alter table poc6.cashflow_periods enable row level security;
alter table poc6.sensitivity_results enable row level security;
alter table poc6.reports enable row level security;
alter table poc6.approvals enable row level security;
alter table poc6.case_events enable row level security;
alter table poc6.case_versions enable row level security;

-- grants: service_role only; anon/authenticated get nothing
revoke all on all tables in schema poc6 from public, anon, authenticated;
revoke all on all sequences in schema poc6 from public, anon, authenticated;
grant all on all tables in schema poc6 to service_role;
grant all on all sequences in schema poc6 to service_role;
