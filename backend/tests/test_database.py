"""Database-level tests on a disposable PostgreSQL: migrations, schema, constraints, indexes, grants, RLS, triggers."""
from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db import EXPECTED_TABLES, SchemaVerificationError, verify_schema
from app.migrations import DEFAULT_DIR, MigrationError, apply_migrations, migration_files, pending

pytestmark = pytest.mark.db


def q(engine, sql, **params):
    with engine.begin() as conn:
        result = conn.execute(text(sql), params)
        return result.all() if result.returns_rows else []


def new_case(conn, **over):
    values = {"title": "T", "mode": "independent", "currency": "EUR"} | over
    cols = ", ".join(values)
    marks = ", ".join(f":{k}" for k in values)
    return conn.execute(text(f"insert into poc6.business_cases ({cols}) values ({marks}) returning id"), values).scalar()


# ---------------------------------------------------------------- migrations / schema

def test_migrations_are_idempotent_and_ordered(migrated_engine):
    assert pending(migrated_engine) == []
    assert apply_migrations(migrated_engine) == []
    names = [p.name for p in migration_files()]
    assert names == sorted(names)
    assert len(names) == 7


def test_changed_migration_is_rejected(migrated_engine, tmp_path):
    for p in migration_files():
        (tmp_path / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "0001_foundation.sql").write_text("-- tampered\n", encoding="utf-8")
    with pytest.raises(MigrationError, match="content has changed"):
        pending(migrated_engine, tmp_path)


def test_migration_touching_other_schema_is_rolled_back(migrated_engine, tmp_path):
    (tmp_path / "9999_bad.sql").write_text("create table public.poc6_leak (id int);", encoding="utf-8")
    with pytest.raises(MigrationError, match="outside schema poc6"):
        apply_migrations(migrated_engine, tmp_path)
    assert q(migrated_engine, "select 1 from information_schema.tables where table_name = 'poc6_leak'") == []


def test_schema_verified_and_all_20_tables_exist(migrated_engine):
    info = verify_schema(migrated_engine)
    assert info["schema"] == "poc6"
    present = {r[0] for r in q(migrated_engine, "select table_name from information_schema.tables where table_schema='poc6' and table_name <> 'schema_migrations'")}
    assert present == set(EXPECTED_TABLES) and len(present) == 21


def test_nothing_created_outside_poc6(migrated_engine):
    rows = q(migrated_engine, "select table_schema, table_name from information_schema.tables "
                              "where table_schema not in ('poc6','pg_catalog','information_schema')")
    assert rows == []


def test_verify_fails_when_schema_content_missing(pg_url):
    from app.db import make_engine
    from sqlalchemy import create_engine

    admin = create_engine(pg_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("drop database if exists empty_poc6_check"))
        c.execute(text("create database empty_poc6_check"))
    other_url = pg_url.rsplit("/", 1)[0] + "/empty_poc6_check"
    engine = make_engine(other_url)
    try:
        with pytest.raises(SchemaVerificationError, match="does not exist"):
            verify_schema(engine)
        with engine.begin() as c:
            c.execute(text("create schema poc6"))
        with pytest.raises(SchemaVerificationError, match="missing tables"):
            verify_schema(engine)
    finally:
        engine.dispose()
        with admin.connect() as c:
            c.execute(text("drop database empty_poc6_check"))


def test_orm_metadata_only_targets_poc6():
    from app.models.orm import Base

    assert Base.metadata.tables
    assert {t.schema for t in Base.metadata.tables.values()} == {"poc6"}


def test_enum_values_in_code_match_migrations():
    from app.models import enums

    sql = "\n".join(p.read_text(encoding="utf-8") for p in migration_files())
    for name, values in vars(enums).items():
        if name.isupper() and isinstance(values, tuple) and name != "SOURCE_REF_TYPES":  # source_refs entries are checked in Pydantic
            for v in values:
                assert f"'{v}'" in sql, f"{name} value {v!r} is not in any migration CHECK"


# ---------------------------------------------------------------- security: RLS, grants

def test_rls_enabled_on_every_table_with_no_policies(migrated_engine):
    rows = q(migrated_engine, "select c.relname, c.relrowsecurity from pg_class c join pg_namespace n on n.oid=c.relnamespace "
                              "where n.nspname='poc6' and c.relkind='r' and c.relname <> 'schema_migrations'")
    assert len(rows) == 21 and all(r[1] for r in rows)
    assert q(migrated_engine, "select 1 from pg_policies where schemaname='poc6'") == []


def test_anon_and_authenticated_have_no_access_and_service_role_does(migrated_engine):
    assert q(migrated_engine, "select has_schema_privilege('anon','poc6','USAGE'), has_schema_privilege('authenticated','poc6','USAGE'), "
                              "has_schema_privilege('service_role','poc6','USAGE')") == [(False, False, True)]
    for table in EXPECTED_TABLES:
        row = q(migrated_engine, "select has_table_privilege('anon', :t, 'SELECT'), has_table_privilege('authenticated', :t, 'SELECT'), "
                                 "has_table_privilege('service_role', :t, 'SELECT,INSERT,UPDATE,DELETE')", t=f"poc6.{table}")
        assert row == [(False, False, True)], table


# ---------------------------------------------------------------- triggers

def test_updated_at_trigger(migrated_engine):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
    before = q(migrated_engine, "select updated_at from poc6.business_cases where id=:i", i=cid)[0][0]
    # now() is the transaction start time, so the update must happen in a later transaction
    q(migrated_engine, "update poc6.business_cases set title='X' where id=:i", i=cid)
    after = q(migrated_engine, "select updated_at from poc6.business_cases where id=:i", i=cid)[0][0]
    assert after > before
    # every table that has updated_at has the trigger
    with_col = {r[0] for r in q(migrated_engine, "select table_name from information_schema.columns where table_schema='poc6' and column_name='updated_at'")}
    with_trg = {r[0] for r in q(migrated_engine, "select c.relname from pg_trigger t join pg_class c on c.oid=t.tgrelid join pg_namespace n on n.oid=c.relnamespace "
                                                  "where n.nspname='poc6' and not t.tgisinternal and t.tgname like 'trg_%_updated_at'")}
    assert with_col == with_trg and len(with_col) == 9


# ---------------------------------------------------------------- indexes

def test_documented_indexes_exist(migrated_engine):
    names = {r[0] for r in q(migrated_engine, "select indexname from pg_indexes where schemaname='poc6'")}
    for expected in ("ux_case_inputs_case_key", "ux_scenarios_case_kind", "ux_financial_analyses_current", "ux_approvals_open",
                     "ix_business_cases_status", "ix_business_cases_mode", "ix_business_cases_updated_at",
                     "ix_case_inputs_case_category", "ix_cost_items_case_type", "ix_agent_runs_case_agent",
                     "ix_poc_imports_case", "ix_poc_import_items_import", "ix_case_events_case"):
        assert expected in names


def test_partial_unique_indexes(migrated_engine):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
        ins = ("insert into poc6.case_inputs (case_id,category,key,label,value_numeric,source_type,status) "
               "values (:c,'volume','monthly_volume','V',10,'user',:s)")
        conn.execute(text(ins), {"c": cid, "s": "rejected"})
        conn.execute(text(ins), {"c": cid, "s": "accepted"})  # a rejected row does not block the key
    with pytest.raises(IntegrityError):
        with migrated_engine.begin() as conn:
            conn.execute(text(ins), {"c": cid, "s": "accepted"})
    with migrated_engine.begin() as conn:
        s = "insert into poc6.scenarios (case_id,kind,name,source_type) values (:c,:k,'n','user')"
        conn.execute(text(s), {"c": cid, "k": "custom"})
        conn.execute(text(s), {"c": cid, "k": "custom"})  # custom may repeat
        conn.execute(text(s), {"c": cid, "k": "worst"})
    with pytest.raises(IntegrityError):
        with migrated_engine.begin() as conn:
            conn.execute(text(s), {"c": cid, "k": "worst"})


# ---------------------------------------------------------------- CHECK constraints

def expect_check(engine, sql, constraint, **params):
    with pytest.raises(IntegrityError) as err:
        with engine.begin() as conn:
            conn.execute(text(sql), params)
    assert constraint in str(err.value), str(err.value)


def test_business_case_checks(migrated_engine):
    base = "insert into poc6.business_cases (title,mode,currency,{c}) values ('t','independent','EUR',{v})"
    cases = [
        ("horizon_months", "11", "ck_business_cases_horizon"),
        ("horizon_months", "61", "ck_business_cases_horizon"),
        ("discount_rate_annual", "1.5", "ck_business_cases_discount"),
        ("status", "'bogus'", "ck_business_cases_status"),
        ("revision", "0", "ck_business_cases_revision"),
    ]
    for col, val, name in cases:
        expect_check(migrated_engine, base.format(c=col, v=val), name)
    expect_check(migrated_engine, "insert into poc6.business_cases (title,mode,currency) values ('','independent','EUR')", "ck_business_cases_title")
    expect_check(migrated_engine, "insert into poc6.business_cases (title,mode,currency) values (repeat('x',201),'independent','EUR')", "ck_business_cases_title")
    expect_check(migrated_engine, "insert into poc6.business_cases (title,mode,currency) values ('bad'||chr(7),'independent','EUR')", "ck_business_cases_title")
    expect_check(migrated_engine, "insert into poc6.business_cases (title,mode,currency) values ('t','x','EUR')", "ck_business_cases_mode")
    expect_check(migrated_engine, "insert into poc6.business_cases (title,mode,currency) values ('t','independent','eur')", "ck_business_cases_currency")
    with pytest.raises(DBAPIError):  # no hardcoded default currency
        with migrated_engine.begin() as conn:
            conn.execute(text("insert into poc6.business_cases (title,mode) values ('t','independent')"))


def _cost(conn, cid, **o):
    v = {"case_id": cid, "name": "c", "cost_type": "one_time", "category": "other", "source_type": "user", "amount": 100} | o
    conn.execute(text(f"insert into poc6.cost_items ({', '.join(v)}) values ({', '.join(':' + k for k in v)})"), v)


@pytest.mark.parametrize("override,constraint", [
    ({"amount": -1}, "ck_cost_items_amount"),
    ({"amount": 10**12 + 1}, "ck_cost_items_amount"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": -1, "quantity": 1}, "ck_cost_items_unit_cost"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": 10**9 + 1, "quantity": 1}, "ck_cost_items_unit_cost"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": 1, "quantity": 10**9 + 1}, "ck_cost_items_quantity"),
    ({"start_month": 61}, "ck_cost_items_start"),
    ({"start_month": 5, "end_month": 4, "cost_type": "recurring", "frequency": "monthly"}, "ck_cost_items_end"),
    ({"annual_escalation_rate": 1.1}, "ck_cost_items_escalation"),
    ({"annual_escalation_rate": -0.1}, "ck_cost_items_escalation"),
    ({"volume_ramp_months": 37}, "ck_cost_items_ramp"),
    ({"uncertainty_low_rate": 0.8}, "ck_cost_items_uncertainty"),
    ({"uncertainty_low_rate": 1.2, "uncertainty_high_rate": 1.5}, "ck_cost_items_uncertainty"),
    ({"uncertainty_low_rate": 0.8, "uncertainty_high_rate": 5.1}, "ck_cost_items_uncertainty"),
    ({"frequency": "weekly", "cost_type": "recurring"}, "ck_cost_items_frequency"),
    ({"category": "bogus"}, "ck_cost_items_category"),
    ({"confidence": "certain"}, "ck_cost_items_confidence"),
    ({"evidence_type": "document_supported"}, "ck_cost_items_evidence_source"),
    ({"name": ""}, "ck_cost_items_name"),
    ({"rationale": "x" * 4001}, "ck_cost_items_rationale"),
    ({"source_type": "robot"}, "ck_cost_items_source_type"),
    # completeness rules, accepted rows only
    ({"cost_type": "recurring"}, "ck_cost_items_frequency_required"),
    ({"cost_type": "one_time", "frequency": "monthly"}, "ck_cost_items_frequency_required"),
    ({"cost_type": "one_time", "end_month": 3}, "ck_cost_items_one_time_end"),
    ({"amount": None}, "ck_cost_items_fixed"),
    ({"unit_cost": 1}, "ck_cost_items_fixed"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": 1, "cost_type": "recurring", "frequency": "quarterly", "volume_per_month": 5}, "ck_cost_items_variable_recurring"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": 1, "cost_type": "recurring", "frequency": "monthly"}, "ck_cost_items_variable_recurring"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": 1, "quantity": None}, "ck_cost_items_variable_one_time"),
    ({"cost_method": "volume_x_unit", "amount": None, "unit_cost": 1, "quantity": 5, "volume_ramp_months": 2}, "ck_cost_items_variable_one_time"),
])
def test_cost_item_checks(migrated_engine, override, constraint):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
    with pytest.raises(IntegrityError) as err:
        with migrated_engine.begin() as conn:
            _cost(conn, cid, **override)
    assert constraint in str(err.value)


def test_proposed_rows_may_be_incomplete_but_ranges_still_apply(migrated_engine):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
        _cost(conn, cid, status="proposed", amount=None)  # incomplete proposal allowed
        conn.execute(text("insert into poc6.benefit_items (case_id,name,benefit_type,calc_method,source_type,status) "
                          "values (:c,'b','time_saving','time_x_rate','import','proposed')"), {"c": cid})
    expect_check(migrated_engine, "insert into poc6.benefit_items (case_id,name,benefit_type,calc_method,source_type,status,realisation_rate) "
                                  "values (:c,'b','time_saving','time_x_rate','import','proposed',1.5)", "ck_benefit_items_realisation", c=cid)


@pytest.mark.parametrize("override,constraint", [
    ({"realisation_rate": 1.01}, "ck_benefit_items_realisation"),
    ({"realisation_rate": -0.01}, "ck_benefit_items_realisation"),
    ({"start_month": 0}, "ck_benefit_items_start"),
    ({"start_month": 61}, "ck_benefit_items_start"),
    ({"start_month": 5, "end_month": 4}, "ck_benefit_items_end"),
    ({"ramp_months": 37}, "ck_benefit_items_ramp"),
    ({"quantity_saved_per_unit": 1000001}, "ck_benefit_items_quantity"),
    ({"value_per_unit": -1}, "ck_benefit_items_value"),
    ({"volume_per_month": 10**9 + 1}, "ck_benefit_items_volume"),
    ({"fixed_monthly_amount": 10**12 + 1}, "ck_benefit_items_fixed"),
    ({"volume_input_key": "Bad Key"}, "ck_benefit_items_volume_key"),
    ({"quantity_saved_per_unit": None}, "ck_benefit_items_complete"),
    ({"volume_per_month": None}, "ck_benefit_items_complete"),
    ({"calc_method": "fixed_monthly", "fixed_monthly_amount": None}, "ck_benefit_items_complete"),
])
def test_benefit_item_checks(migrated_engine, override, constraint):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
    v = {"case_id": cid, "name": "b", "benefit_type": "time_saving", "calc_method": "time_x_rate", "source_type": "user",
         "volume_per_month": 10, "quantity_saved_per_unit": 5, "value_per_unit": 40} | override
    with pytest.raises(IntegrityError) as err:
        with migrated_engine.begin() as conn:
            conn.execute(text(f"insert into poc6.benefit_items ({', '.join(v)}) values ({', '.join(':' + k for k in v)})"), v)
    assert constraint in str(err.value)


def test_benefit_method_enumeration(migrated_engine):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
    expect_check(migrated_engine, "insert into poc6.benefit_items (case_id,name,benefit_type,calc_method,source_type,status) "
                                  "values (:c,'b','time_saving','magic','user','proposed')", "ck_benefit_items_method", c=cid)


def test_case_input_checks(migrated_engine):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
    base = {"case_id": cid, "category": "volume", "key": "monthly_volume", "label": "L", "value_numeric": 5, "source_type": "user"}
    for override, constraint in [
        ({"key": "Monthly"}, "ck_case_inputs_key"), ({"key": "1abc"}, "ck_case_inputs_key"), ({"key": "a" * 64}, "ck_case_inputs_key"),
        ({"value_numeric": None}, "ck_case_inputs_value_present"),
        ({"value_numeric": -1}, "ck_case_inputs_value_range"), ({"value_numeric": 10**9 + 1}, "ck_case_inputs_value_range"),
        ({"category": "nope"}, "ck_case_inputs_category"),
    ]:
        v = base | override
        with pytest.raises(IntegrityError) as err:
            with migrated_engine.begin() as conn:
                conn.execute(text(f"insert into poc6.case_inputs ({', '.join(v)}) values ({', '.join(':' + k for k in v)})"), v)
        assert constraint in str(err.value)
    with migrated_engine.begin() as conn:  # text-only value, and negative numbers outside volume/current_cost, are fine
        conn.execute(text("insert into poc6.case_inputs (case_id,category,key,label,value_text,source_type) values (:c,'scope','s','S','text','user')"), {"c": cid})
        conn.execute(text("insert into poc6.case_inputs (case_id,category,key,label,value_numeric,source_type) values (:c,'other','o','O',-5,'user')"), {"c": cid})


def test_scenario_adjustment_checks(migrated_engine):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
        sid = conn.execute(text("insert into poc6.scenarios (case_id,kind,name,source_type) values (:c,'worst','W','user') returning id"), {"c": cid}).scalar()
    base = {"scenario_id": sid, "target_type": "global", "parameter": "cost_multiplier", "value": 1.2}
    ok = [base, base | {"parameter": "delay_months", "value": 24}, base | {"value": 5}]
    with migrated_engine.begin() as conn:
        for v in ok:
            conn.execute(text(f"insert into poc6.scenario_adjustments ({', '.join(v)}) values ({', '.join(':' + k for k in v)})"), v)
    bad = [
        (base | {"value": 0}, "value"), (base | {"value": 5.01}, "value"), (base | {"value": -1}, "value"),
        (base | {"parameter": "delay_months", "value": 25}, "value"), (base | {"parameter": "delay_months", "value": 1.5}, "value"),
        (base | {"parameter": "bogus"}, "parameter"),
        (base | {"target_type": "cost_item"}, "target"), (base | {"target_key": "x"}, "target"),
        (base | {"target_type": "cost_category"}, "target"),
        (base | {"target_type": "benefit_item", "target_id": str(uuid.uuid4()), "target_key": "x"}, "target"),
    ]
    for v, name in bad:
        with pytest.raises(IntegrityError) as err:
            with migrated_engine.begin() as conn:
                conn.execute(text(f"insert into poc6.scenario_adjustments ({', '.join(v)}) values ({', '.join(':' + k for k in v)})"), v)
        assert f"ck_scenario_adjustments_{name}" in str(err.value)


def test_assumption_checks(migrated_engine):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
    expect_check(migrated_engine, "insert into poc6.assumptions (case_id,statement,source_type,linked_entity_type) values (:c,'s','user','cost_item')",
                 "ck_assumptions_link_pair", c=cid)
    expect_check(migrated_engine, "insert into poc6.assumptions (case_id,statement,source_type,impact_level) values (:c,'s','user','extreme')",
                 "ck_assumptions_impact", c=cid)
    expect_check(migrated_engine, "insert into poc6.assumptions (case_id,statement,source_type) values (:c,'','user')", "ck_assumptions_statement", c=cid)


def test_source_refs_must_be_array_of_at_most_20(migrated_engine):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
    ins = "insert into poc6.assumptions (case_id,statement,source_type,source_refs) values (:c,'s','user',cast(:r as jsonb))"
    expect_check(migrated_engine, ins, "ck_assumptions_source_refs", c=cid, r="{}")
    expect_check(migrated_engine, ins, "ck_assumptions_source_refs", c=cid, r="[" + ",".join(['{"type":"user_note"}'] * 21) + "]")
    q(migrated_engine, ins, c=cid, r="[" + ",".join(['{"type":"user_note"}'] * 20) + "]")


def test_scenario_result_and_analysis_checks(migrated_engine):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
        aid = conn.execute(text("insert into poc6.financial_analyses (case_id,case_revision,input_hash,engine_version,analysis_scope,config,input_snapshot) "
                                "values (:c,1,'h','1.0.0','combined','{}','{}') returning id"), {"c": cid}).scalar()
    expect_check(migrated_engine, "insert into poc6.financial_analyses (case_id,case_revision,input_hash,engine_version,analysis_scope,config,input_snapshot) "
                                  "values (:c,1,'h','1.0.0','empty','{}','{}')", "ck_financial_analyses_scope", c=cid)
    # 'is_current' unique: a second current analysis for the same case is rejected
    expect_check(migrated_engine, "insert into poc6.financial_analyses (case_id,case_revision,input_hash,engine_version,analysis_scope,config,input_snapshot) "
                                  "values (:c,1,'h','1.0.0','combined','{}','{}')", "ux_financial_analyses_current", c=cid)
    res = ("insert into poc6.scenario_results (analysis_id,scenario_kind,scenario_name,initial_investment,total_recurring_costs,total_costs,"
           "total_benefits,net_benefit,payback_status,payback_months,annual_summary) values (:a,'expected','E',0,0,0,0,0,:s,:m,'[]')")
    expect_check(migrated_engine, res, "ck_scenario_results_payback", a=aid, s="reached", m=None)
    expect_check(migrated_engine, res, "ck_scenario_results_payback", a=aid, s="not_reached", m=5)
    q(migrated_engine, res, a=aid, s="reached", m=13.4)


def test_approval_and_report_checks(migrated_engine):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
    ins = "insert into poc6.approvals (case_id,case_revision,status,decided_by,comment) values (:c,1,:s,:d,:m)"
    expect_check(migrated_engine, ins, "ck_approvals_decided_by", c=cid, s="approved", d=None, m=None)
    expect_check(migrated_engine, ins, "ck_approvals_rejection_comment", c=cid, s="rejected", d="x", m="")
    q(migrated_engine, "insert into poc6.approvals (case_id,case_revision) values (:c,1)", c=cid)
    expect_check(migrated_engine, "insert into poc6.approvals (case_id,case_revision) values (:c,2)", "ux_approvals_open", c=cid)


def test_deleting_a_case_cascades_and_origin_columns_never_block(migrated_engine):
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
        run = conn.execute(text("insert into poc6.agent_runs (case_id,agent,status) values (:c,'scoper','succeeded') returning id"), {"c": cid}).scalar()
        _cost(conn, cid, agent_run_id=run, source_type="agent")
        conn.execute(text("insert into poc6.case_events (case_id,event_type) values (:c,'case.created')"), {"c": cid})
    with migrated_engine.begin() as conn:
        conn.execute(text("delete from poc6.business_cases where id=:c"), {"c": cid})
        for t in ("cost_items", "agent_runs", "case_events"):
            assert conn.execute(text(f"select count(*) from poc6.{t} where case_id=:c"), {"c": cid}).scalar() == 0
    # deleting an agent run only nulls the origin column
    with migrated_engine.begin() as conn:
        cid = new_case(conn)
        run = conn.execute(text("insert into poc6.agent_runs (case_id,agent,status) values (:c,'scoper','succeeded') returning id"), {"c": cid}).scalar()
        _cost(conn, cid, agent_run_id=run, source_type="agent")
        conn.execute(text("delete from poc6.agent_runs where id=:r"), {"r": run})
        assert conn.execute(text("select agent_run_id from poc6.cost_items where case_id=:c"), {"c": cid}).scalar() is None


def test_migrate_cli_requires_confirmation_then_applies_and_verifies(pg_url):
    """scripts/migrate.py on an empty disposable database: dry run changes nothing, apply needs --yes, then it verifies poc6."""
    import os
    import subprocess
    import sys

    from sqlalchemy import create_engine

    admin = create_engine(pg_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("drop database if exists cli_check"))
        c.execute(text("create database cli_check"))
    url = pg_url.rsplit("/", 1)[0] + "/cli_check"
    target = create_engine(url, isolation_level="AUTOCOMMIT")
    with target.connect() as c:
        c.execute(text("create schema poc6"))
    env = {**os.environ, "DATABASE_URL": url, "API_KEY": "k" * 16, "DEFAULT_CURRENCY": "EUR", "DB_SCHEMA": "poc6"}
    script = str(Path(__file__).resolve().parents[1] / "scripts" / "migrate.py")
    run = lambda *a: subprocess.run([sys.executable, script, *a], env=env, capture_output=True, text=True, timeout=90)  # noqa: E731
    try:
        dry = run("--dry-run")
        assert dry.returncode == 0 and "pending: 0001_foundation.sql" in dry.stdout and "database=cli_check" in dry.stdout
        assert "password" not in dry.stdout.lower()
        refused = run()
        assert refused.returncode == 2 and "--yes" in refused.stderr
        assert q(target, "select count(*) from information_schema.tables where table_schema = 'poc6'") == [(0,)]
        applied = run("--yes")
        assert applied.returncode == 0, applied.stderr
        assert "verified:" in applied.stdout and "'tables': 22" in applied.stdout  # 21 tables + schema_migrations
        again = run("--yes")
        assert again.returncode == 0 and "pending: none" in again.stdout
        ver = subprocess.run([sys.executable, str(Path(script).with_name("verify_db.py"))], env=env, capture_output=True, text=True, timeout=60)
        assert ver.returncode == 0 and ver.stdout.startswith("OK:")
    finally:
        target.dispose()
        with admin.connect() as c:
            c.execute(text("drop database cli_check"))
        admin.dispose()


def test_migrate_cli_fails_cleanly_when_schema_poc6_is_missing(pg_url):
    import os
    import subprocess
    import sys

    from sqlalchemy import create_engine

    admin = create_engine(pg_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("drop database if exists cli_missing"))
        c.execute(text("create database cli_missing"))
    env = {**os.environ, "DATABASE_URL": pg_url.rsplit("/", 1)[0] + "/cli_missing", "API_KEY": "k" * 16, "DEFAULT_CURRENCY": "EUR"}
    script = str(Path(__file__).resolve().parents[1] / "scripts" / "migrate.py")
    try:
        r = subprocess.run([sys.executable, script, "--yes"], env=env, capture_output=True, text=True, timeout=60)
        assert r.returncode == 1 and "schema poc6 does not exist" in r.stderr
    finally:
        with admin.connect() as c:
            c.execute(text("drop database cli_missing"))
        admin.dispose()
