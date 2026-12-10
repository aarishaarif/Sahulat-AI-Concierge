import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.backup_sqlite import create_backup
from scripts.backup_postgres import verify_backup_payload, REQUIRED_CURRENT_TABLES


class SQLiteBackupTests(unittest.TestCase):
    def test_backup_api_preserves_schema_and_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.sqlite3"
            with sqlite3.connect(source) as connection:
                connection.execute("CREATE TABLE records (record_id TEXT PRIMARY KEY, value INTEGER NOT NULL)")
                connection.executemany("INSERT INTO records VALUES (?, ?)", [("a", 1), ("b", 2)])
            result = create_backup(source, root / "backups")
            self.assertTrue(result["verified"])
            self.assertTrue(result["schema_match"])
            self.assertEqual(result["table_counts"], {"records": 2})
            with sqlite3.connect(result["backup"]) as connection:
                self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_postgres_backup_payload_verification_checks_completeness_and_checksum(self):
        tables = {}
        for table in REQUIRED_CURRENT_TABLES:
            row = {"record_id": table}
            tables[table] = {
                "columns": [{"column_name": "record_id"}],
                "primary_key": ["record_id"],
                "row_count": 1,
                "sha256": "",  # filled below
                "rows": [row],
            }
        import hashlib
        import json
        for entry in tables.values():
            canonical = json.dumps(entry["rows"], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            entry["sha256"] = hashlib.sha256(canonical).hexdigest()
        payload = {"format": "sahulat-postgres-backup-v2", "tables": tables}
        self.assertTrue(verify_backup_payload(payload)["verified"])
        payload["tables"]["app_user_roles"]["rows"][0]["record_id"] = "tampered"
        self.assertFalse(verify_backup_payload(payload)["verified"])


if __name__ == "__main__":
    unittest.main()
