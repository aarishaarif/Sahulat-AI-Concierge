"""Dry-run-first migration of Sahulat SQLite application data to PostgreSQL.

The script never writes to a destination unless --apply is explicitly passed.
It creates a fresh SQLite backup before inspecting or migrating source data.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import DATA_DIR
from app.database import DatabaseConnection, DatabaseConfigurationError, close_database_pools, open_database
from scripts.backup_sqlite import DEFAULT_BACKUP_DIR, DEFAULT_SOURCE, create_backup


TABLES = (
    "app_customers", "app_bookings", "booking_status_overrides",
    "simulated_payments", "pending_actions", "session_context", "session_spend",
)
ID_COLUMNS = {
    "app_customers": "customer_id",
    "app_bookings": "booking_id",
    "booking_status_overrides": "booking_id",
    "simulated_payments": "payment_id",
    "pending_actions": "action_id",
    "session_context": "session_id",
    "session_spend": "session_id",
}


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass


def _source_counts(connection: sqlite3.Connection) -> dict[str, int]:
    return {
        table: int(connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
        for table in TABLES
    }


def _destination_tables(connection: DatabaseConnection) -> set[str]:
    rows = connection.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
    ).fetchall()
    return {row["table_name"] for row in rows}


def _destination_counts(connection: DatabaseConnection) -> dict[str, int]:
    return {
        table: int(connection.execute(f'SELECT COUNT(*) AS count FROM "{table}"').fetchone()["count"])
        for table in TABLES
    }


def _source_rows(connection: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    rows = connection.execute(f'SELECT * FROM "{table}"').fetchall()
    columns = [item[1] for item in connection.execute(f'PRAGMA table_info("{table}")')]
    return [dict(zip(columns, row)) for row in rows]


def _normalize_timestamp(value: Any) -> Any:
    return value


def _csv_reference_customers(data_dir: Path) -> list[dict[str, Any]]:
    frame = pd.read_csv(data_dir / "customers.csv").where(lambda value: value.notna(), None)
    return frame.to_dict(orient="records")


def _insert_rows(destination: DatabaseConnection, table: str, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    columns = list(rows[0].keys())
    placeholders = ", ".join("?" for _ in columns)
    column_sql = ", ".join(f'"{column}"' for column in columns)
    sql = f'INSERT INTO "{table}" ({column_sql}) VALUES ({placeholders}) ON CONFLICT DO NOTHING'
    destination.executemany(sql, [tuple(row.get(column) for column in columns) for row in rows])
    return len(rows)


def _migration_rows(source: sqlite3.Connection, data_dir: Path) -> dict[str, list[dict[str, Any]]]:
    rows = {table: _source_rows(source, table) for table in TABLES}
    rows["reference_customers"] = _csv_reference_customers(data_dir)
    for row in rows["pending_actions"]:
        original = row.get("status")
        if row.get("payload_json"):
            row["payload_json"] = json.loads(row["payload_json"])
        row["original_status"] = original
        if original in {"pending", "confirmed"}:
            row["status"] = "expired"
    return rows


def _sequence_value(rows: list[dict[str, Any]], column: str, prefix: str) -> int:
    values = []
    for row in rows:
        match = re.fullmatch(prefix + r"(\d+)", str(row.get(column, "")))
        if match:
            values.append(int(match.group(1)))
    return max(values, default=0)


def _destination_sequence_value(connection: DatabaseConnection, table: str, column: str, prefix: str) -> int:
    row = connection.execute(
        f'SELECT COALESCE(MAX(CAST(SUBSTRING("{column}" FROM ?) AS bigint)), 0) AS value '
        f'FROM "{table}" WHERE "{column}" LIKE ?',
        (len(prefix) + 1, f"{prefix}%"),
    ).fetchone()
    return int(row["value"])


def _verify_ids(connection: DatabaseConnection, table: str, column: str, rows: list[dict[str, Any]]) -> int:
    missing = 0
    for row in rows:
        found = connection.execute(
            f'SELECT 1 FROM "{table}" WHERE "{column}" = ?',
            (row[column],),
        ).fetchone()
        missing += 0 if found else 1
    return missing


def migrate(source_path: Path, data_dir: Path, database_url: str | None, apply: bool, backup_dir: Path) -> dict[str, Any]:
    backup = create_backup(source_path, backup_dir)
    source = sqlite3.connect(source_path)
    source.row_factory = sqlite3.Row
    try:
        source_counts = _source_counts(source)
        rows = _migration_rows(source, data_dir)
        pending_statuses = dict(source.execute("SELECT status, COUNT(*) FROM pending_actions GROUP BY status").fetchall())
    finally:
        source.close()

    report: dict[str, Any] = {
        "mode": "apply" if apply else "dry_run",
        "source": str(source_path.resolve()),
        "fresh_backup": backup,
        "source_counts": source_counts,
        "pending_action_statuses": pending_statuses,
        "stale_confirmation_policy": "pending and confirmed actions become expired in destination; original_status is retained",
        "destination_configured": bool(database_url),
        "destination_schema_ready": False,
        "destination_counts_before": None,
        "destination_counts_after": None,
        "migrated_rows_requested": {table: len(values) for table, values in rows.items()},
        "verified": False,
    }
    if not database_url:
        report["note"] = "DATABASE_URL is not configured; no PostgreSQL connection was attempted."
        return report

    destination = open_database(database_url)
    try:
        tables = _destination_tables(destination)
        missing = sorted((set(TABLES) | {"reference_customers"}) - tables)
        report["destination_schema_ready"] = not missing
        report["missing_tables"] = missing
        if missing:
            report["note"] = "Apply the versioned Supabase migrations before running --apply."
            return report
        report["destination_counts_before"] = _destination_counts(destination)
        if not apply:
            report["note"] = "Dry run completed; destination was read only."
            return report

        for table in ("reference_customers", "app_customers", "app_bookings", "booking_status_overrides", "simulated_payments", "pending_actions", "session_context", "session_spend"):
            _insert_rows(destination, table, rows[table])
        for sequence, rows_for_sequence, column, prefix in (
            ("app_customer_id_seq", rows["app_customers"], "customer_id", "CAPP"),
            ("app_booking_id_seq", rows["app_bookings"], "booking_id", "BAPP"),
            ("simulated_payment_id_seq", rows["simulated_payments"], "payment_id", "TAPP"),
        ):
            value = max(
                _sequence_value(rows_for_sequence, column, prefix),
                _destination_sequence_value(
                    destination,
                    {"CAPP": "app_customers", "BAPP": "app_bookings", "TAPP": "simulated_payments"}[prefix],
                    column,
                    prefix,
                ),
            )
            destination.execute("SELECT setval(?::regclass, ?, ?)", (sequence, max(value, 1), value > 0))
        destination.commit()
        report["destination_counts_after"] = _destination_counts(destination)
        report["missing_migrated_ids"] = {
            table: _verify_ids(destination, table, ID_COLUMNS[table], rows[table])
            for table in TABLES
        }
        report["verified"] = report["destination_counts_after"] == report["destination_counts_before"] or all(
            report["destination_counts_after"][table] >= source_counts[table] for table in TABLES
        ) and not any(report["missing_migrated_ids"].values())
        if not report["verified"]:
            raise RuntimeError("Destination counts did not meet source counts after migration")
        return report
    except Exception:
        destination.rollback()
        raise
    finally:
        destination.close()


def main() -> int:
    _load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    parser.add_argument("--dry-run", action="store_true", help="Inspect and report without writing (default)")
    parser.add_argument("--apply", action="store_true", help="Write to the destination; omit for dry-run")
    parser.add_argument("--report", type=Path, default=None, help="Optional sanitized JSON report path")
    args = parser.parse_args()
    if args.apply and args.dry_run:
        parser.error("--apply and --dry-run cannot be used together")
    try:
        result = migrate(args.source, args.data_dir, args.database_url, args.apply, args.backup_dir)
        report_path = args.report or args.backup_dir / f"migration_report_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
        print(json.dumps({"report": str(report_path.resolve()), **{key: result[key] for key in ("mode", "destination_configured", "destination_schema_ready", "source_counts", "verified")}}, indent=2))
        return 0
    except (OSError, sqlite3.Error, DatabaseConfigurationError, RuntimeError) as exc:
        print(f"migration failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        close_database_pools()


if __name__ == "__main__":
    raise SystemExit(main())
