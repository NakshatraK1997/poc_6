-- Step 0: schema guard, grants, shared trigger function.
-- The schema poc6 is created by the project owner. This migration never creates it
-- and never touches any other schema.
do $$
begin
  if not exists (select 1 from information_schema.schemata where schema_name = 'poc6') then
    raise exception 'schema poc6 does not exist; it must be created by the project owner before migrating';
  end if;
end $$;

create or replace function poc6.set_updated_at() returns trigger
language plpgsql as $$
begin
  new.updated_at = now();
  return new;
end $$;

-- Only the backend (service_role) may use the schema. anon/authenticated get nothing.
revoke all on schema poc6 from public;
revoke all on schema poc6 from anon, authenticated;
grant usage on schema poc6 to service_role;
alter default privileges in schema poc6 revoke all on tables from anon, authenticated;
alter default privileges in schema poc6 grant all on tables to service_role;
alter default privileges in schema poc6 grant all on sequences to service_role;
grant execute on function poc6.set_updated_at() to service_role;
