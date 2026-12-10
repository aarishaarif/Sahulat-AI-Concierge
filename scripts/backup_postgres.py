"""Create and verify a consistent, local JSON backup of Sahulat PostgreSQL records.

The backup intentionally covers Sahulat application tables only. Supabase's
managed ``auth.users`` table is not copied because it contains password hashes,
refresh tokens, and other authentication secrets; Auth remains managed by
Supabase and is never exported by this application backup.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import close_database_pools, open_database
from app.config import PROJECT_ROOT


APPLICATION_TABLES = (
    "sahulat_schema_migrations",
    "reference_customers", "app_customers", "app_bookings",
    "booking_status_overrides", "simulated_payments", "pending_actions",
    "session_context", "session_spend", "app_user_roles",
    "pending_customer_registrations", "booking_admin_audit_logs",
)
REQUIRED_CURRENT_TABLES = {
    "sahulat_schema_migrations", "reference_customers", "app_customers",
    "app_bookings", "booking_status_overrides", "simulated_payments",
    "pending_actions", "session_context", "session_spend", "app_user_roles",
    "pending_customer_registrations",
}


def _json_value(value):
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if value is not None and not isinstance(value, (str, int, float, bool)):
        return str(value)
    return value


def _canonical_json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def _table_metadata(db, table: str) -> tuple[list[dict], list[str]]:
    columns = [dict(row) for row in db.execute(
        "SELECT ordinal_position, column_name, data_type, udt_name, is_nullable, column_default "
        "FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = ? "
        "ORDER BY ordinal_position", (table,)
    ).fetchall()]
    keys = [str(row["column_name"]) for row in db.execute(
        "SELECT kcu.column_name FROM information_schema.table_constraints tc "
        "JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name "
        "AND tc.table_schema = kcu.table_schema AND tc.table_name = kcu.table_name "
        "WHERE tc.table_schema = current_schema() AND tc.table_name = ? AND tc.constraint_type = 'PRIMARY KEY' "
        "ORDER BY kcu.ordinal_position", (table,)
    ).fetchall()]
    return columns, keys


def verify_backup_payload(payload: dict) -> dict[str, object]:
    """Verify row counts, column compatibility, hashes, and primary keys offline."""

    errors: list[str] = []
    tables = payload.get("tables")
    if not isinstance(tables, dict):
        return {"verified": False, "errors": ["tables is not an object"]}
    missing = sorted(REQUIRED_CURRENT_TABLES - set(tables))
    if missing:
        errors.append("missing required application tables: " + ", ".join(missing))
    for table, entry in tables.items():
        columns = [str(column["column_name"]) for column in entry.get("columns", [])]
        rows = entry.get("rows", [])
        if entry.get("row_count") != len(rows):
            errors.append(f"{table}: row_count does not match rows")
        if entry.get("sha256") != hashlib.sha256(_canonical_json(rows)).hexdigest():
            errors.append(f"{table}: row checksum mismatch")
        if not columns:
            errors.append(f"{table}: schema metadata is empty")
        for index, row in enumerate(rows):
            if set(row) != set(columns):
                errors.append(f"{table}: row {index} does not match schema columns")
                break
        primary_key = entry.get("primary_key", [])
        seen_keys = set()
        for row in rows:
            key = tuple(row.get(column) for column in primary_key)
            if primary_key and key in seen_keys:
                errors.append(f"{table}: duplicate primary key in backup")
                break
            seen_keys.add(key)
    return {
        "verified": not errors,
        "errors": errors,
        "table_counts": {table: entry.get("row_count", 0) for table, entry in tables.items()},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / ".backups")
    parser.add_argument("--verify-file", type=Path, help="Verify an existing JSON backup without connecting to PostgreSQL")
    args = parser.parse_args()
    if args.verify_file:
        payload = json.loads(args.verify_file.read_text(encoding="utf-8"))
        verification = verify_backup_payload(payload)
        print(json.dumps({"backup": str(args.verify_file), **verification}))
        return 0 if verification["verified"] else 1
    args.output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = args.output_dir / f"postgres_application_backup_{stamp}.json"
    db = open_database()
    try:
        db.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        available = {
            str(row["table_name"])
            for row in db.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
            ).fetchall()
        }
        payload = {
            "format": "sahulat-postgres-backup-v2",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source_schema": db.execute("SELECT current_schema() AS schema_name").fetchone()["schema_name"],
            "tables": {},
        }
        for table in APPLICATION_TABLES:
            if table not in available:
                continue
            columns, primary_key = _table_metadata(db, table)
            order = ", ".join('"' + key.replace('"', '""') + '"' for key in primary_key) if primary_key else "1"
            rows = [{key: _json_value(value) for key, value in dict(row).items()} for row in db.execute(f'SELECT * FROM "{table}" ORDER BY {order}').fetchall()]
            payload["tables"][table] = {
                "columns": columns,
                "primary_key": primary_key,
                "row_count": len(rows),
                "sha256": hashlib.sha256(_canonical_json(rows)).hexdigest(),
                "rows": rows,
            }
        db.rollback()
    finally:
        db.close()
        close_database_pools()
    verification = verify_backup_payload(payload)
    payload["verification"] = verification
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n")
    print(json.dumps({"backup": str(output), "table_counts": verification["table_counts"], "verified": verification["verified"], "errors": verification["errors"]}))
    return 0 if verification["verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
