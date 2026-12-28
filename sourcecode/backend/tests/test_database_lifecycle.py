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

    def test_composite_indexes_exist_and_eliminate_temp_btree_sort_on_hot_queries(self):
        db_mod.init_db()
        conn = db_mod.get_db_connection()
        try:
            # Kiểm tra 2 composite index đã được tạo đúng cột & thứ tự cột
            chunk_idx_cols = [
                row["name"]
                for row in conn.execute("PRAGMA index_info(idx_chunks_doc_idx)").fetchall()
            ]
            msg_idx_cols = [
                row["name"]
                for row in conn.execute("PRAGMA index_info(idx_messages_session_created)").fetchall()
            ]
            self.assertEqual(chunk_idx_cols, ["document_id", "chunk_index"])
            self.assertEqual(msg_idx_cols, ["session_id", "created_at"])

            # Chèn dữ liệu mẫu để đảm bảo query planner hoạt động trên bảng có dữ liệu thật
            conn.execute(
                """
                INSERT INTO documents (id, workspace_id, file_name, file_type, file_size, file_path, status)
                VALUES ('doc1', 'default', 'a.pdf', 'pdf', 100, '/tmp/a.pdf', 'ready')
                """
            )
            for idx in range(10):
                conn.execute(
                    """
                    INSERT INTO document_chunks (id, document_id, workspace_id, chunk_index, page_number, content)
                    VALUES (?, 'doc1', 'default', ?, 1, ?)
                    """,
                    (f"c{idx}", idx, f"Chunk content {idx}"),
                )
            conn.execute(
                """
                INSERT INTO chat_sessions (id, workspace_id, title)
                VALUES ('sess1', 'default', 'Session 1')
                """
            )
            for idx in range(10):
                conn.execute(
                    """
                    INSERT INTO chat_messages (id, session_id, sender, content, created_at)
                    VALUES (?, 'sess1', 'user', ?, ?)
                    """,
                    (f"m{idx}", f"Msg {idx}", f"2026-12-27 10:00:{idx:02d}"),
                )
            conn.commit()

            def _plan_lines(sql: str, params: tuple) -> list[str]:
                return [
                    str(row["detail"])
                    for row in conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
                ]

            # 1. Truy vấn nóng document_chunks: Source Viewer / Diff / Neighbor Stitching
            chunks_plan = _plan_lines(
                "SELECT id, chunk_index, content FROM document_chunks WHERE document_id = ? ORDER BY chunk_index ASC",
                ("doc1",),
            )
            chunks_plan_joined = " | ".join(chunks_plan)
            self.assertIn("idx_chunks_doc_idx", chunks_plan_joined)
            self.assertNotIn("TEMP B-TREE", chunks_plan_joined.upper())

            # 1b. Biến thể kèm workspace_id (Document Diff / Workspace AI)
            chunks_ws_plan = _plan_lines(
                "SELECT content FROM document_chunks WHERE document_id = ? AND workspace_id = ? ORDER BY chunk_index ASC",
                ("doc1", "default"),
            )
            chunks_ws_plan_joined = " | ".join(chunks_ws_plan)
            self.assertIn("idx_chunks_doc_idx", chunks_ws_plan_joined)
            self.assertNotIn("TEMP B-TREE", chunks_ws_plan_joined.upper())

            # 2. Truy vấn nóng chat_messages: _load_recent_history_from_db & phân trang tin nhắn
            msgs_desc_plan = _plan_lines(
                "SELECT sender, content FROM chat_messages WHERE session_id = ? ORDER BY created_at DESC LIMIT ?",
                ("sess1", 10),
            )
            msgs_desc_joined = " | ".join(msgs_desc_plan)
            self.assertIn("idx_messages_session_created", msgs_desc_joined)
            self.assertNotIn("TEMP B-TREE", msgs_desc_joined.upper())

            # 2b. Biến thể thực tế trong chat.py (JOIN chat_sessions + ORDER BY created_at DESC, rowid DESC)
            msgs_join_desc_plan = _plan_lines(
                """
                SELECT m.sender, m.content
                FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id
                WHERE m.session_id = ? AND s.workspace_id = ?
                ORDER BY m.created_at DESC, m.rowid DESC
                LIMIT ?
                """,
                ("sess1", "default", 10),
            )
            msgs_join_desc_joined = " | ".join(msgs_join_desc_plan)
            self.assertIn("idx_messages_session_created", msgs_join_desc_joined)
            self.assertNotIn("TEMP B-TREE", msgs_join_desc_joined.upper())

            # 2c. Biến thể ORDER BY created_at ASC, rowid ASC (phân trang từ cũ tới mới)
            msgs_join_asc_plan = _plan_lines(
                """
                SELECT m.sender, m.content
                FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id
                WHERE m.session_id = ? AND s.workspace_id = ?
                ORDER BY m.created_at ASC, m.rowid ASC
                LIMIT ?
                """,
                ("sess1", "default", 10),
            )
            msgs_join_asc_joined = " | ".join(msgs_join_asc_plan)
            self.assertIn("idx_messages_session_created", msgs_join_asc_joined)
            self.assertNotIn("TEMP B-TREE", msgs_join_asc_joined.upper())
        finally:
            conn.close()

        applied = [m["version"] for m in db_mod.list_applied_migrations()]
        self.assertIn("2026.12.27_composite_indexes_chunks_messages", applied)


if __name__ == "__main__":
    unittest.main()
