"""Minimal forward-only SQL migration runner.

Applies supabase/migrations/*.sql in filename order, each inside one transaction, and records it in
poc6.schema_migrations. Refuses to run unless schema poc6 exists, and rolls a migration back if it
changed the table list of any other schema.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy import Engine, text

SCHEMA = "poc6"
DEFAULT_DIR = Path(__file__).resolve().parents[2] / "supabase" / "migrations"

_OTHER_TABLES = (
    "select table_schema || '.' || table_name from information_schema.tables "
    "where table_schema <> :s and table_schema not in ('pg_catalog','information_schema') order by 1"
)


class MigrationError(RuntimeError):
    pass


def migration_files(directory: Path = DEFAULT_DIR) -> list[Path]:
    files = sorted(directory.glob("*.sql"))
    if not files:
        raise MigrationError(f"no migration files in {directory}")
    return files


def _checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ensure_tracking(conn) -> None:
    conn.execute(
        text(
            f"create table if not exists {SCHEMA}.schema_migrations ("
            "filename text primary key, checksum text not null, applied_at timestamptz not null default now())"
        )
    )
    # Same protection as every other poc6 table: RLS on, no policies, no grants for anon/authenticated.
    conn.execute(text(f"alter table {SCHEMA}.schema_migrations enable row level security"))
    conn.execute(text(f"revoke all on {SCHEMA}.schema_migrations from public, anon, authenticated"))


def pending(engine: Engine, directory: Path = DEFAULT_DIR) -> list[Path]:
    with engine.connect() as conn:
        if not conn.execute(text("select 1 from information_schema.schemata where schema_name = :s"), {"s": SCHEMA}).scalar():
            raise MigrationError(f"schema {SCHEMA} does not exist; it is created by the project owner, not by migrations")
        has_table = conn.execute(
            text("select 1 from information_schema.tables where table_schema = :s and table_name = 'schema_migrations'"),
            {"s": SCHEMA},
        ).scalar()
        applied = {}
        if has_table:
            applied = {r[0]: r[1] for r in conn.execute(text(f"select filename, checksum from {SCHEMA}.schema_migrations"))}
    todo = []
    for path in migration_files(directory):
        if path.name in applied:
            if applied[path.name] != _checksum(path):
                raise MigrationError(f"{path.name} was already applied but its content has changed; add a new migration instead")
        else:
            todo.append(path)
    return todo


def apply_migrations(engine: Engine, directory: Path = DEFAULT_DIR) -> list[str]:
    todo = pending(engine, directory)
    done: list[str] = []
    for path in todo:
        with engine.connect() as conn:
            with conn.begin():
                _ensure_tracking(conn)
                before = [r[0] for r in conn.execute(text(_OTHER_TABLES), {"s": SCHEMA})]
                conn.exec_driver_sql(path.read_text(encoding="utf-8"))
                after = [r[0] for r in conn.execute(text(_OTHER_TABLES), {"s": SCHEMA})]
                if before != after:
                    raise MigrationError(f"{path.name} changed tables outside schema {SCHEMA}; rolled back")
                conn.execute(
                    text(f"insert into {SCHEMA}.schema_migrations (filename, checksum) values (:f, :c)"),
                    {"f": path.name, "c": _checksum(path)},
                )
        done.append(path.name)
    return done
