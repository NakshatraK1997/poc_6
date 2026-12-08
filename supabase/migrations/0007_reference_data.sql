-- POC 6 final stage: configurable pricing and benchmark libraries (no seed rows: values are entered by people, with a source).
-- Libraries: Cost Modeller (dev_rate_card, cloud_pricing, llm_pricing, support_maintenance)
--            Benefit Modeller (productivity_benchmark, time_saving, error_reduction, revenue_improvement)
-- verification_status is a data-curation flag set by an unverified caller (shared API key); it is NOT an approval.

create table poc6.reference_data (
  id uuid primary key default gen_random_uuid(),
  library text not null,
  name text not null,
  description text,
  industry text,
  region text,
  unit text not null,
  currency text,
  value_low numeric(18,6) not null,
  value_expected numeric(18,6) not null,
  value_high numeric(18,6) not null,
  attributes jsonb not null default '{}'::jsonb,
  source_name text not null,
  source_url text,
  source_reference text,
  source_date date,
  assumptions text not null,
  confidence text not null,
  verification_status text not null default 'unverified',
  verified_by text,
  verified_at timestamptz,
  active boolean not null default true,
  created_by text,
  updated_by text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint ck_reference_data_library check (library in ('dev_rate_card','cloud_pricing','llm_pricing','support_maintenance','productivity_benchmark','time_saving','error_reduction','revenue_improvement')),
  constraint ck_reference_data_name check (char_length(btrim(name)) between 1 and 200),
  constraint ck_reference_data_unit check (char_length(btrim(unit)) between 1 and 100),
  constraint ck_reference_data_currency check (currency is null or currency ~ '^[A-Z]{3}$'),
  constraint ck_reference_data_cost_currency check (library not in ('dev_rate_card','cloud_pricing','llm_pricing','support_maintenance') or currency is not null),
  constraint ck_reference_data_values check (value_low >= 0 and value_low <= value_expected and value_expected <= value_high and value_high <= 1000000000000),
  constraint ck_reference_data_source check (char_length(btrim(source_name)) between 1 and 300),
  constraint ck_reference_data_assumptions check (char_length(btrim(assumptions)) between 1 and 4000),
  constraint ck_reference_data_confidence check (confidence in ('low','medium','high')),
  constraint ck_reference_data_verification check (verification_status in ('unverified','verified')),
  constraint ck_reference_data_verified check (verification_status <> 'verified' or (verified_by is not null and verified_at is not null)),
  constraint ck_reference_data_attributes check (jsonb_typeof(attributes) = 'object' and pg_column_size(attributes) <= 8000),
  constraint ck_reference_data_lengths check (
    (description is null or char_length(description) <= 4000) and (industry is null or char_length(industry) <= 200) and
    (region is null or char_length(region) <= 200) and (source_url is null or char_length(source_url) <= 1000) and
    (source_reference is null or char_length(source_reference) <= 500))
);

create index ix_reference_data_library on poc6.reference_data (library, active);
create index ix_reference_data_industry on poc6.reference_data (lower(industry));
create unique index ux_reference_data_active_name on poc6.reference_data
  (library, lower(name), coalesce(lower(industry), ''), coalesce(lower(region), '')) where active;

create trigger trg_reference_data_updated_at before update on poc6.reference_data for each row execute function poc6.set_updated_at();

alter table poc6.reference_data enable row level security;
revoke all on poc6.reference_data from public, anon, authenticated;
grant all on poc6.reference_data to service_role;
