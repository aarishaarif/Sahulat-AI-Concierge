"""Apply reviewed Supabase schema migrations with checksum tracking.

This script changes only the destination schema. Application records are not
loaded here; that remains an explicit, separate --apply step in the data
migration script.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import DatabaseConfigurationError, close_database_pools, open_database


ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(dotenv_path=ROOT / ".env")
    except ImportError:
        pass


def _migrations() -> list[tuple[str, str, str]]:
    migrations = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        contents = path.read_text(encoding="utf-8")
        migrations.append((path.name, hashlib.sha256(contents.encode("utf-8")).hexdigest(), contents))
    return migrations


def apply_migrations(database_url: str, apply: bool) -> dict[str, object]:
    connection = open_database(database_url)
    try:
        # This tracking table is also part of 0001, so this bootstrap is safe
        # when applying the first migration to an empty public schema.
        connection.raw_connection.execute(
            "CREATE TABLE IF NOT EXISTS sahulat_schema_migrations "
            "(version varchar(128) PRIMARY KEY, checksum varchar(64) NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        applied = {
            row["version"]: row["checksum"]
            for row in connection.execute("SELECT version, checksum FROM sahulat_schema_migrations ORDER BY version").fetchall()
        }
        results = []
        for name, checksum, contents in _migrations():
            if name in applied:
                if applied[name] != checksum:
                    raise RuntimeError(f"Migration checksum mismatch: {name}")
                results.append({"version": name, "status": "already_applied"})
                continue
            if not apply:
                results.append({"version": name, "status": "pending", "checksum": checksum})
                continue
            connection.raw_connection.execute(contents)
            connection.execute(
                "INSERT INTO sahulat_schema_migrations (version, checksum) VALUES (?, ?)",
                (name, checksum),
            )
            connection.commit()
            results.append({"version": name, "status": "applied"})
        return {"mode": "apply" if apply else "dry_run", "migrations": results}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def main() -> int:
    _load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument("--apply", action="store_true", help="Apply pending schema migrations")
    parser.add_argument("--dry-run", action="store_true", help="List pending migrations without writing")
    args = parser.parse_args()
    if args.apply and args.dry_run:
        parser.error("--apply and --dry-run cannot be used together")
    if not args.database_url:
        print("DATABASE_URL is missing; no connection attempted", file=sys.stderr)
        return 1
    try:
        result = apply_migrations(args.database_url, args.apply)
        print(json.dumps(result, indent=2))
        return 0
    except (DatabaseConfigurationError, OSError, RuntimeError) as exc:
        print(f"schema migration failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        close_database_pools()


if __name__ == "__main__":
    raise SystemExit(main())
