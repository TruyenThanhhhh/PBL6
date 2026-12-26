"""Unit tests for Issue #39: SQLite connection lifecycle (no per-request WAL pragma), schema_migrations & safe backup."""
from concurrent.futures import ThreadPoolExecutor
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

    def test_get_db_connection_sets_foreign_keys_busy_timeout_and_synchronous_normal_without_wal(self):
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
                sync_mode = conn.execute("PRAGMA synchronous").fetchone()[0]
                self.assertEqual(fk, 1)
                self.assertEqual(bt, 30000)
                # PRAGMA synchronous = NORMAL tương ứng giá trị 1 trong SQLite
                self.assertEqual(sync_mode, 1)
            finally:
                conn.close()

        self.assertTrue(any("PRAGMA FOREIGN_KEYS = ON" in s for s in executed_sql))
        self.assertTrue(any("PRAGMA BUSY_TIMEOUT = 30000" in s for s in executed_sql))
        self.assertTrue(any("PRAGMA SYNCHRONOUS = NORMAL" in s for s in executed_sql))
        self.assertFalse(
            any("JOURNAL_MODE" in s for s in executed_sql),
            f"get_db_connection() must not run PRAGMA journal_mode=WAL, got: {executed_sql}",
        )

    def test_init_db_enables_wal_once_and_tracks_pr56_compatible_schema_migrations(self):
        db_mod.init_db()
        # Gọi lại init_db() lần 2 phải idempotent và tương thích với bản ghi version dạng TEXT từ PR #56
        conn = db_mod.get_db_connection()
        try:
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version) VALUES (?)",
                ("2026.12.24_legacy_string_migration",),
            )
            conn.commit()
        finally:
            conn.close()

        db_mod.init_db()

        conn = db_mod.get_db_connection()
        try:
            mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            self.assertEqual(mode, "wal")
            sync_mode = conn.execute("PRAGMA synchronous").fetchone()[0]
            self.assertEqual(sync_mode, 1)
        finally:
            conn.close()

        applied = db_mod.list_applied_migrations()
        versions = [m["version"] for m in applied]
        self.assertIn("2026.12.25_wal_composite_indexes_chunk_hash", versions)
        self.assertIn("2026.12.24_legacy_string_migration", versions)
        self.assertIsNotNone(db_mod.get_schema_version())

    def test_backup_database_safe_creates_consistent_copy_in_wal_mode(self):
        db_mod.init_db()
        db_mod.set_app_setting("backup_probe", "hello_wal_backup")

        # 1. Sao lưu mặc định vào <DATA_DIR>/backups/
        default_backup = db_mod.backup_database_safe()
        self.assertTrue(default_backup.exists())
        self.assertEqual(default_backup.parent, db_mod.DATA_DIR / "backups")

        # 2. Sao lưu vào đường dẫn chỉ định và kiểm tra toàn vẹn dữ liệu
        custom_dest = db_mod.DATA_DIR / "custom_snapshot.db"
        out_path = db_mod.backup_database(destination=custom_dest)
        self.assertEqual(out_path, custom_dest)
        self.assertTrue(custom_dest.exists())
        leftover_tmps = list(custom_dest.parent.glob("*.tmp"))
        self.assertEqual(leftover_tmps, [])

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

    def test_backup_database_safe_concurrent_calls_do_not_collide_on_tmp_files(self):
        db_mod.init_db()
        db_mod.set_app_setting("concurrent_probe", "ok")

        targets = [db_mod.DATA_DIR / "backups" / f"snap_{i}.db" for i in range(4)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(db_mod.backup_database_safe, targets))

        for path in results:
            self.assertTrue(path.exists())
        self.assertEqual(list((db_mod.DATA_DIR / "backups").glob("*.tmp")), [])

    def test_backup_database_safe_closes_src_conn_and_cleans_tmp_when_dst_connect_fails(self):
        db_mod.init_db()
        fake_src = MagicMock()
        dest = db_mod.DATA_DIR / "failed_backup.db"

        with patch("app.database.get_db_connection", return_value=fake_src), \
             patch("app.database.sqlite3.connect", side_effect=sqlite3.OperationalError("disk full")):
            with self.assertRaises(sqlite3.OperationalError):
                db_mod.backup_database_safe(dest)

        fake_src.close.assert_called_once()
        self.assertEqual(list(dest.parent.glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
