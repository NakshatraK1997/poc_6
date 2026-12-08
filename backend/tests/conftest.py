"""Test fixtures.

Database tests never touch the configured DATABASE_URL. They use either TEST_DATABASE_URL (an empty,
disposable local PostgreSQL) or, by default, a throwaway cluster started from the local PostgreSQL
binaries in a temp folder and deleted afterwards.
"""
from __future__ import annotations

import glob
import os
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

TEST_API_KEY = "test-api-key-0123456789"
TEST_CURRENCY = "EUR"  # arbitrary test value; the application has no built-in currency
FORBIDDEN_HOST_MARKERS = ("supabase.co", "supabase.com", "pooler")


def _pg_bin() -> Path | None:
    candidates = []
    if os.environ.get("POSTGRES_BIN_DIR"):
        candidates.append(Path(os.environ["POSTGRES_BIN_DIR"]))
    found = shutil.which("initdb")
    if found:
        candidates.append(Path(found).parent)
    candidates += [Path(p) for p in sorted(glob.glob("C:/Program Files/PostgreSQL/*/bin"), reverse=True)]
    for c in candidates:
        if (c / "initdb.exe").exists() or (c / "initdb").exists():
            return c
    return None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _prepare(url: str) -> None:
    """Create the roles Supabase provides and the owner-created schema poc6 in a disposable database."""
    from sqlalchemy import create_engine

    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        for role in ("anon", "authenticated", "service_role"):
            conn.execute(text(
                f"do $$ begin if not exists (select 1 from pg_roles where rolname = '{role}') then create role {role} nologin; end if; end $$"
            ))
        conn.execute(text("create schema if not exists poc6"))
    engine.dispose()


@pytest.fixture(scope="session")
def pg_url():
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        host = (make_url(explicit).host or "").lower()
        if any(marker in host for marker in FORBIDDEN_HOST_MARKERS):
            pytest.exit(f"TEST_DATABASE_URL points at a hosted Supabase database ({host}); refusing to run tests there", 2)
        url = explicit.replace("postgresql://", "postgresql+psycopg://", 1)
        _prepare(url)
        yield url
        return

    bin_dir = _pg_bin()
    if bin_dir is None:
        pytest.skip("no PostgreSQL binaries found; set POSTGRES_BIN_DIR or TEST_DATABASE_URL")
    work = Path(tempfile.mkdtemp(prefix="poc6_pg_"))
    data = work / "data"
    port = _free_port()
    exe = ".exe" if os.name == "nt" else ""
    # Output goes to files, never pipes: the server process inherits the handles and would keep a pipe open forever.
    log = open(work / "log.txt", "wb")
    subprocess.run([str(bin_dir / f"initdb{exe}"), "-D", str(data), "-U", "postgres", "-A", "trust", "-E", "UTF8", "--no-sync"],
                   check=True, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
    subprocess.run([str(bin_dir / f"pg_ctl{exe}"), "-D", str(data), "-o",
                    f"-p {port} -c listen_addresses=127.0.0.1 -c fsync=off", "-l", str(work / "server.log"), "-w", "start"],
                   check=True, stdout=log, stderr=log, stdin=subprocess.DEVNULL, timeout=120)
    url = f"postgresql+psycopg://postgres@127.0.0.1:{port}/postgres"
    try:
        _prepare(url)
        yield url
    finally:
        subprocess.run([str(bin_dir / f"pg_ctl{exe}"), "-D", str(data), "-m", "immediate", "stop"],
                       stdout=log, stderr=log, stdin=subprocess.DEVNULL, timeout=60)
        log.close()
        shutil.rmtree(work, ignore_errors=True)


@pytest.fixture(scope="session")
def migrated_engine(pg_url):
    from app.db import make_engine
    from app.migrations import apply_migrations

    engine = make_engine(pg_url)
    apply_migrations(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def db_engine(migrated_engine):
    """Migrated engine with all case data removed before each test (cascades to every child table)."""
    with migrated_engine.begin() as conn:
        conn.execute(text("delete from poc6.business_cases"))
    return migrated_engine


@pytest.fixture()
def app_client(db_engine, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("DATABASE_URL", str(db_engine.url.render_as_string(hide_password=False)))
    monkeypatch.setenv("API_KEY", TEST_API_KEY)
    monkeypatch.setenv("DEFAULT_CURRENCY", TEST_CURRENCY)
    monkeypatch.setenv("DB_SCHEMA", "poc6")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173")
    get_settings.cache_clear()
    app = create_app(engine=db_engine)
    with TestClient(app, headers={"X-API-Key": TEST_API_KEY}) as client:
        yield client
    get_settings.cache_clear()
