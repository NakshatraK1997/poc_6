-- Steps 11-13: reports, approvals, case_events, case_versions.

-- Step 11
create table poc6.reports (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  analysis_id uuid not null references poc6.financial_analyses(id),
  agent_run_id uuid references poc6.agent_runs(id) on delete set null,
  case_revision integer not null,
  version_no integer not null,
  status text not null default 'queued',
  stage text,
  error text,
  content jsonb,
  content_hash text,
  started_at timestamptz,
  finished_at timestamptz,
  formats_generated text[],
  storage_path text,
  generated_by text,
  created_at timestamptz not null default now(),
  constraint uq_reports_version unique (case_id, version_no),
  constraint ck_reports_status check (status in ('queued','generating','draft','final','superseded','failed')),
  constraint ck_reports_stage check (stage is null or stage in ('narrative','validating','rendering')),
  constraint ck_reports_content check (status not in ('draft','final','superseded') or content is not null)
);

-- Step 12
create table poc6.approvals (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  case_revision integer not null,
  analysis_id uuid references poc6.financial_analyses(id) on delete set null,
  report_id uuid references poc6.reports(id) on delete set null,
  status text not null default 'requested',
  requested_by text,
  decided_by text,
  comment text,
  requested_at timestamptz not null default now(),
  decided_at timestamptz,
  invalidated_reason text,
  constraint ck_approvals_status check (status in ('requested','approved','rejected','withdrawn','invalidated')),
  constraint ck_approvals_decided_by check (status not in ('approved','rejected') or decided_by is not null),
  constraint ck_approvals_rejection_comment check (status <> 'rejected' or char_length(comment) > 0)
);

-- Step 13
create table poc6.case_events (
  id bigint generated always as identity primary key,
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  revision integer,
  event_type text not null,
  entity_type text,
  entity_id uuid,
  actor text,
  diff jsonb,
  created_at timestamptz not null default now()
);

create table poc6.case_versions (
  id uuid primary key default gen_random_uuid(),
  case_id uuid not null references poc6.business_cases(id) on delete cascade,
  version_no integer not null,
  reason text,
  case_revision integer,
  snapshot jsonb not null,
  analysis_id uuid references poc6.financial_analyses(id) on delete set null,
  created_by text,
  created_at timestamptz not null default now(),
  constraint uq_case_versions unique (case_id, version_no),
  constraint ck_case_versions_reason check (reason is null or reason in ('pipeline_completed','analysis_created','submitted','approved','rejected','report_generated','manual'))
);
