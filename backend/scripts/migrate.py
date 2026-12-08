"""Apply or preview the poc6 migrations.

    python scripts/migrate.py --dry-run     # show target and pending files, change nothing
    python scripts/migrate.py --yes         # apply pending files, then verify the schema

Reads DATABASE_URL from the environment / backend/.env. Run it only against the intended
development database.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.engine import make_url  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import SchemaVerificationError, make_engine, verify_schema  # noqa: E402
from app.migrations import MigrationError, apply_migrations, pending  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes", action="store_true", help="confirm that the target shown is the intended development database")
    args = parser.parse_args()

    settings = get_settings()
    url = make_url(settings.database_url)
    print(f"target: host={url.host} port={url.port} database={url.database} user={url.username} schema={settings.db_schema}")
    engine = make_engine(settings.database_url)
    try:
        todo = pending(engine)
        print("pending:", ", ".join(p.name for p in todo) or "none")
        if args.dry_run:
            return 0
        if todo and not args.yes:
            print("refusing to apply without --yes", file=sys.stderr)
            return 2
        done = apply_migrations(engine)
        print("applied:", ", ".join(done) or "none")
        print("verified:", verify_schema(engine))
    except (MigrationError, SchemaVerificationError) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
