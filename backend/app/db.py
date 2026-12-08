"""Database access. Every table is addressed as poc6.<name>; nothing relies on search_path,
so the code also works through Supabase's transaction pooler."""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import REQUIRED_SCHEMA

# The 20 tables of database-design.md plus reference_data (migration 0007). verify_schema() requires all of them.
EXPECTED_TABLES = frozenset({
    "business_cases", "pipeline_runs", "agent_runs", "poc_imports", "poc_import_items",
    "case_inputs", "cost_items", "benefit_items", "assumptions", "risks", "scenarios",
    "scenario_adjustments", "financial_analyses", "scenario_results", "cashflow_periods",
    "sensitivity_results", "reports", "approvals", "case_events", "case_versions", "reference_data",
})


class SchemaVerificationError(RuntimeError):
    pass


def make_engine(database_url: str) -> Engine:
    return create_engine(database_url, pool_pre_ping=True, future=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def verify_schema(engine: Engine) -> dict:
    """Prove the application targets schema poc6 and that the documented tables exist there.

    Also checks that every ORM-mapped table lives in poc6. Raises SchemaVerificationError.
    """
    from app.models.orm import Base  # local import: orm imports nothing from db

    foreign = sorted(t.fullname for t in Base.metadata.tables.values() if t.schema != REQUIRED_SCHEMA)
    if foreign:
        raise SchemaVerificationError(f"ORM tables outside schema {REQUIRED_SCHEMA}: {foreign}")

    with engine.connect() as conn:
        exists = conn.execute(
            text("select 1 from information_schema.schemata where schema_name = :s"), {"s": REQUIRED_SCHEMA}
        ).scalar()
        if not exists:
            raise SchemaVerificationError(f"schema {REQUIRED_SCHEMA} does not exist in the connected database")
        present = {
            row[0]
            for row in conn.execute(
                text("select table_name from information_schema.tables where table_schema = :s"), {"s": REQUIRED_SCHEMA}
            )
        }
        missing = sorted(EXPECTED_TABLES - present)
        if missing:
            raise SchemaVerificationError(f"schema {REQUIRED_SCHEMA} is missing tables (run the migrations): {missing}")
        rls_off = sorted(
            row[0]
            for row in conn.execute(
                text(
                    "select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                    "where n.nspname = :s and c.relkind = 'r' and not c.relrowsecurity"
                ),
                {"s": REQUIRED_SCHEMA},
            )
        )
        if rls_off:
            raise SchemaVerificationError(f"row level security is not enabled on: {rls_off}")
        db_name, db_user = conn.execute(text("select current_database(), current_user")).one()
    return {"schema": REQUIRED_SCHEMA, "database": db_name, "user": db_user, "tables": len(present)}


def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    session = factory()
    try:
        yield session
    finally:
        session.close()
