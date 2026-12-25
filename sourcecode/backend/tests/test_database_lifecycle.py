"""Unit tests for Issue #39: SQLite connection lifecycle (no per-request WAL pragma), schema_migrations & safe backup."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import app.database as db_mod  # noqa: E402


class DatabaseLifecycleAndMigrationsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.orig_db_path = db_mod.DATABASE_PATH
        self.orig_data_dir = db_mod.DATA_DIR
        self.orig_db_upload = db_mod.UPLOAD_DIR

        db_mod.DATA_DIR = tmp_path / "data"
        db_mod.UPLOAD_DIR = db_mod.DATA_DIR / "uploads"
        db_mod.DATABASE_PATH = db_mod.DATA_DIR / "test_lifecycle.db"

    def tearDown(self):
        db_mod.DATABASE_PATH = self.orig_db_path
        db_mod.DATA_DIR = self.orig_data_dir
        db_mod.UPLOAD_DIR = self.orig_db_upload
        self.tmp_dir.cleanup()

    def test_get_db_connection_sets_foreign_keys_and_busy_timeout_without_wal_pragma(self):
        executed_sql = []
        real_connect = sqlite3.connect

        class _TracingConnection(sqlite3.Connection):
            def execute(self, sql, *args, **kwargs):
                executed_sql.append(str(sql).strip().upper())
                return super().execute(sql, *args, **kwargs)

        with patch("app.database.sqlite3.connect", side_effect=lambda *a, **kw: real_connect(*a, factory=_TracingConnection, **kw)):
            conn = db_mod.get_db_connection()
            try:
                fk = conn.execute("PRAGMA foreign_keys").fetchone()[0]
                bt = conn.execute("PRAGMA busy_timeout").fetchone()[0]
                self.assertEqual(fk, 1)
                self.assertEqual(bt, 30000)
            finally:
                conn.close()

        self.assertTrue(any("PRAGMA FOREIGN_KEYS = ON" in s for s in executed_sql))
        self.assertTrue(any("PRAGMA BUSY_TIMEOUT = 30000" in s for s in executed_sql))
        self.assertFalse(
            any("JOURNAL_MODE" in s for s in executed_sql),
            f"get_db_connection() must not run PRAGMA journal_mode=WAL, got: {executed_sql}",
        )

    def test_init_db_enables_wal_once_and_tracks_schema_migrations_idempotently(self):
        db_mod.init_db()
        # Gọi lại init_db() lần 2 phải idempotent
        db_mod.init_db()

        conn = db_mod.get_db_connection()
        try:
            mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            self.assertEqual(mode, "wal")
        finally:
            conn.close()

        self.assertEqual(db_mod.get_schema_version(), db_mod.SCHEMA_MIGRATIONS[-1][0])
        applied = db_mod.list_applied_migrations()
        self.assertEqual(len(applied), len(db_mod.SCHEMA_MIGRATIONS))
        self.assertEqual([m["version"] for m in applied], [v for v, _ in db_mod.SCHEMA_MIGRATIONS])
        self.assertEqual([m["name"] for m in applied], [n for _, n in db_mod.SCHEMA_MIGRATIONS])

    def test_backup_database_creates_consistent_copy_in_wal_mode(self):
        db_mod.init_db()
        db_mod.set_app_setting("backup_probe", "hello_wal_backup")

        # 1. Sao lưu mặc định vào <DATA_DIR>/backups/
        default_backup = db_mod.backup_database()
        self.assertTrue(default_backup.exists())
        self.assertEqual(default_backup.parent, db_mod.DATA_DIR / "backups")

        # 2. Sao lưu vào đường dẫn chỉ định và kiểm tra toàn vẹn dữ liệu
        custom_dest = db_mod.DATA_DIR / "custom_snapshot.db"
        out_path = db_mod.backup_database(destination=custom_dest)
        self.assertEqual(out_path, custom_dest)
        self.assertTrue(custom_dest.exists())
        self.assertFalse(custom_dest.with_suffix(".db.tmp").exists())

        chk_conn = sqlite3.connect(custom_dest)
        try:
            integrity = chk_conn.execute("PRAGMA integrity_check").fetchone()[0]
            self.assertEqual(integrity, "ok")
            val = chk_conn.execute("SELECT value FROM app_settings WHERE key = 'backup_probe'").fetchone()[0]
            self.assertEqual(val, "hello_wal_backup")
            mig_cnt = chk_conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
            self.assertEqual(mig_cnt, len(db_mod.SCHEMA_MIGRATIONS))
        finally:
            chk_conn.close()


if __name__ == "__main__":
    unittest.main()
