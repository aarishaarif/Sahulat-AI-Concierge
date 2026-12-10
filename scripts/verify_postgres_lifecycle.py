"""Read-only post-migration verification for the approved Chunk 7 schema."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import close_database_pools, open_database
from scripts.backup_postgres import verify_backup_payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", type=Path, required=True)
    args = parser.parse_args()
    backup = json.loads(args.backup.read_text(encoding="utf-8"))
    backup_check = verify_backup_payload(backup)
    if not backup_check["verified"]:
        print(json.dumps({"verified": False, "stage": "backup", "errors": backup_check["errors"]}, indent=2))
        return 1

    migration_path = Path(__file__).resolve().parents[1] / "supabase" / "migrations" / "0005_booking_lifecycle.sql"
    expected_checksum = hashlib.sha256(migration_path.read_bytes()).hexdigest()
    db = open_database()
    checks: dict[str, object] = {}
    try:
        db.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for table, entry in backup["tables"].items():
            count = int(db.execute(f'SELECT COUNT(*) AS n FROM "{table}"').fetchone()["n"])
            migration_in_backup = any(
                row.get("version") == "0005_booking_lifecycle.sql"
                for row in backup["tables"].get("sahulat_schema_migrations", {}).get("rows", [])
            )
            expected_count = int(entry["row_count"]) + (
                1 if table == "sahulat_schema_migrations" and not migration_in_backup else 0
            )
            checks[f"count_{table}"] = count == expected_count
        migration = db.execute("SELECT checksum FROM sahulat_schema_migrations WHERE version = '0005_booking_lifecycle.sql'").fetchone()
        checks["migration_applied"] = bool(migration and migration["checksum"] == expected_checksum)
        checks["audit_table"] = bool(db.execute("SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'booking_admin_audit_logs'").fetchone())
        checks["rejection_reason_column"] = bool(db.execute("SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'booking_status_overrides' AND column_name = 'rejection_reason'").fetchone())
        checks["audit_rls_enabled"] = bool(db.execute("SELECT relrowsecurity FROM pg_class WHERE oid = 'booking_admin_audit_logs'::regclass").fetchone()["relrowsecurity"])
        checks["anon_no_audit_select"] = not bool(db.execute("SELECT has_table_privilege('anon', 'booking_admin_audit_logs', 'SELECT') AS allowed").fetchone()["allowed"])
        checks["authenticated_no_audit_select"] = not bool(db.execute("SELECT has_table_privilege('authenticated', 'booking_admin_audit_logs', 'SELECT') AS allowed").fetchone()["allowed"])
        checks["service_role_audit_access"] = bool(db.execute("SELECT has_table_privilege('service_role', 'booking_admin_audit_logs', 'SELECT') AS allowed").fetchone()["allowed"])
        db.rollback()
    finally:
        db.close()
        close_database_pools()
    verified = all(bool(value) for value in checks.values())
    print(json.dumps({"verified": verified, "checks": checks}, indent=2))
    return 0 if verified else 1


if __name__ == "__main__":
    raise SystemExit(main())
