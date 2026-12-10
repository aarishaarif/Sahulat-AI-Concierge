import os
import tempfile
import unittest
import sqlite3
from pathlib import Path
from unittest.mock import patch

from app.database import DatabaseConfigurationError, _tls_database_url, load_database_config, open_database
from app.config import PROJECT_ROOT
from scripts.migrate_sqlite_to_postgres import migrate


class DatabaseIntegrationPreparationTests(unittest.TestCase):
    def test_sqlite_backend_remains_default_and_uses_existing_file(self):
        with patch.dict(os.environ, {"DB_BACKEND": "sqlite", "DATABASE_URL": ""}, clear=False):
            config = load_database_config()
        self.assertEqual(config.backend, "sqlite")
        self.assertEqual(config.sqlite_path, PROJECT_ROOT / ".sahulat_tools.sqlite3")
        connection = open_database(":memory:")
        self.assertEqual(connection.backend, "sqlite")
        connection.close()

    def test_postgres_urls_require_tls(self):
        self.assertIn("sslmode=require", _tls_database_url("postgresql://user:pass@example.test/db"))
        with self.assertRaises(DatabaseConfigurationError):
            _tls_database_url("postgresql://user:pass@example.test/db?sslmode=disable")

    def test_migration_dry_run_creates_no_destination_connection(self):
        with tempfile.TemporaryDirectory() as directory:
            report = migrate(
                PROJECT_ROOT / ".sahulat_tools.sqlite3",
                PROJECT_ROOT / "Sahulat_Data_Pack" / "clean",
                database_url=None,
                apply=False,
                backup_dir=Path(directory),
            )
        self.assertEqual(report["mode"], "dry_run")
        self.assertFalse(report["destination_configured"])
        connection = sqlite3.connect(PROJECT_ROOT / ".sahulat_tools.sqlite3")
        expected_customers = connection.execute("SELECT COUNT(*) FROM app_customers").fetchone()[0]
        expected_bookings = connection.execute("SELECT COUNT(*) FROM app_bookings").fetchone()[0]
        connection.close()
        self.assertEqual(report["source_counts"]["app_customers"], expected_customers)
        self.assertEqual(report["source_counts"]["app_bookings"], expected_bookings)
        self.assertFalse(report["verified"])


if __name__ == "__main__":
    unittest.main()
