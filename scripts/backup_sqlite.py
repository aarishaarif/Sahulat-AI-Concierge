"""Create and verify a consistent SQLite backup using SQLite's backup API."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = PROJECT_ROOT / ".sahulat_tools.sqlite3"
DEFAULT_BACKUP_DIR = PROJECT_ROOT / ".backups"


def _table_counts(connection: sqlite3.Connection) -> dict[str, int]:
    names = [row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )]
    return {name: int(connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]) for name in names}


def _schema_signature(connection: sqlite3.Connection) -> list[tuple[str, str, str | None]]:
    return [tuple(row) for row in connection.execute(
        "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
    )]


def create_backup(source: Path, backup_dir: Path) -> dict[str, object]:
    if not source.is_file():
        raise FileNotFoundError(f"SQLite database not found: {source}")
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = backup_dir / f"sahulat_tools_{timestamp}.sqlite3"
    partial = destination.with_suffix(destination.suffix + ".partial")
    if partial.exists():
        partial.unlink()

    source_connection = sqlite3.connect(source)
    destination_connection = sqlite3.connect(partial)
    try:
        source_connection.backup(destination_connection)
        destination_connection.commit()
        source_integrity = source_connection.execute("PRAGMA integrity_check").fetchone()[0]
        backup_integrity = destination_connection.execute("PRAGMA integrity_check").fetchone()[0]
        source_counts = _table_counts(source_connection)
        backup_counts = _table_counts(destination_connection)
        schema_match = _schema_signature(source_connection) == _schema_signature(destination_connection)
    finally:
        destination_connection.close()
        source_connection.close()

    if source_integrity != "ok" or backup_integrity != "ok":
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"Integrity verification failed: source={source_integrity}, backup={backup_integrity}")
    if source_counts != backup_counts:
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"Table counts differ: source={source_counts}, backup={backup_counts}")
    if not schema_match:
        partial.unlink(missing_ok=True)
        raise RuntimeError("SQLite schema differs between source and backup")
    os.replace(partial, destination)
    return {
        "source": str(source.resolve()),
        "backup": str(destination.resolve()),
        "backup_size_bytes": destination.stat().st_size,
        "source_integrity": source_integrity,
        "backup_integrity": backup_integrity,
        "schema_match": schema_match,
        "table_counts": backup_counts,
        "verified": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    args = parser.parse_args()
    try:
        print(json.dumps(create_backup(args.source, args.backup_dir), indent=2))
    except (FileNotFoundError, OSError, sqlite3.Error, RuntimeError) as exc:
        print(f"backup failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
