"""Verify connectivity and that the application targets schema poc6 (read-only).

    python scripts/verify_db.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.db import SchemaVerificationError, make_engine, verify_schema  # noqa: E402


def main() -> int:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    try:
        print("OK:", verify_schema(engine))
    except SchemaVerificationError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # connectivity errors: report the class only, never the URL or password
        print(f"FAILED: cannot connect ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
