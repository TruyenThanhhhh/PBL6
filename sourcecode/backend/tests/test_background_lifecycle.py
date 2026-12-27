import asyncio
import hashlib
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app.api.study import _run_until_disconnect
from app.services.document import indexing as documents
from app.services import research_service as research
from app.services.background_embeddings import EmbeddingJobPool
from app.services.study.summary import _lines_until_disconnect


class PoolTests(unittest.TestCase):
    def test_bounded_dedup_and_shutdown(self):
        pool = EmbeddingJobPool(workers=1, capacity=2)
        started, release, finished = threading.Event(), threading.Event(), threading.Event()
        calls = []

        def work(value):
            calls.append(value)
            if value == "first":
                started.set()
                release.wait(5)
            if value == "latest":
                finished.set()

        try:
            self.assertTrue(pool.submit(("workspace", "a"), work, "first", rerun=True))
            self.assertTrue(started.wait(5))
            self.assertTrue(pool.submit(("workspace", "a"), work, "latest", rerun=True))
            self.assertTrue(pool.submit(("document", "b"), work, "other"))
            self.assertFalse(pool.submit(("document", "c"), work, "overflow"))
        finally:
            release.set()
            finished.wait(5)
            pool.shutdown()
        self.assertCountEqual(calls, ["first", "latest", "other"])
        self.assertFalse(pool.submit(("document", "d"), work, "closed"))

    def test_shutdown_cancels_queued_jobs_and_can_restart(self):
        pool = EmbeddingJobPool(workers=1, capacity=3)
        started, release = threading.Event(), threading.Event()
        calls = []
        def blocking():
            started.set()
            release.wait(5)
        pool.submit("running", blocking)
        self.assertTrue(started.wait(5))
        pool.submit("queued", calls.append, "queued")
        closer = threading.Thread(target=pool.shutdown)
        closer.start()
        try:
            with pool._condition:
                pool._condition.wait_for(lambda: pool._closed, timeout=5)
            self.assertFalse(pool.submit("late", calls.append, "late"))
        finally:
            release.set()
            closer.join(5)
        self.assertFalse(closer.is_alive())
        self.assertEqual(calls, [])
        pool.start()
        self.assertTrue(pool.submit("new", calls.append, "new"))
        pool.shutdown()


class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_research_disconnect_marks_cancelled(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "research.db"
            def connect():
                conn = sqlite3.connect(path)
                conn.row_factory = sqlite3.Row
                return conn
            conn = connect()
            conn.execute("CREATE TABLE research_projects (id TEXT, workspace_id TEXT, status TEXT, updated_at TEXT)")
            conn.execute("INSERT INTO research_projects VALUES ('p', 'ws', 'running', NULL)")
            conn.commit()
            conn.close()

            async def disconnected():
                return True

            with patch.object(research, "get_db_connection", side_effect=connect), patch.object(
                research, "_select_target_documents", return_value=[]
            ), patch.object(research, "_upsert_project_start", return_value={"id": "p"}):
                stream = research.stream_research_synthesis("ws", "question", project_id="p", is_disconnected=disconnected)
                events = [event async for event in stream]
            self.assertEqual(len(events), 3)
            conn = connect()
            try:
                self.assertEqual(conn.execute("SELECT status FROM research_projects").fetchone()[0], "cancelled")
            finally:
                conn.close()

    async def test_stalled_study_stream_cancels_upstream(self):
        closed = asyncio.Event()
        async def lines():
            try:
                await asyncio.sleep(10)
                yield "late"
            finally:
                closed.set()
        async def disconnected():
            return True
        result = [line async for line in _lines_until_disconnect(lines(), disconnected)]
        self.assertEqual(result, [])
        self.assertTrue(closed.is_set())

    async def test_study_task_cancelled_on_disconnect(self):
        closed = asyncio.Event()
        class Request:
            async def is_disconnected(self):
                await asyncio.sleep(0)
                return True
        async def work():
            try:
                await asyncio.sleep(10)
            finally:
                closed.set()
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as error:
            await _run_until_disconnect(Request(), work())
        self.assertEqual(error.exception.status_code, 499)
        self.assertTrue(closed.is_set())


class RebuildTests(unittest.TestCase):
    def test_deleted_chunk_during_embedding_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "test.db"
            def connect():
                conn = sqlite3.connect(db)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA foreign_keys = ON")
                return conn
            conn = connect()
            conn.executescript("""
                CREATE TABLE document_chunks (id TEXT PRIMARY KEY, document_id TEXT, workspace_id TEXT);
                CREATE TABLE chunk_embeddings (chunk_id TEXT PRIMARY KEY REFERENCES document_chunks(id),
                    model TEXT, dimensions INTEGER, vector BLOB);
                INSERT INTO document_chunks VALUES ('c', 'd', 'ws');
            """)
            conn.close()

            def embed(*args, **kwargs):
                conn = connect()
                conn.execute("DELETE FROM document_chunks WHERE id = 'c'")
                conn.commit()
                conn.close()
                return [[0.5]]

            with patch.object(documents, "get_db_connection", side_effect=connect), patch.object(
                documents, "_get_embed_texts", return_value=embed
            ), patch.object(documents, "_invalidate_vector_cache_safe"):
                count = documents._index_chunk_vectors_in_batches([
                    {"id": "c", "document_id": "d", "workspace_id": "ws", "content": "text"}
                ])
            self.assertEqual(count, 0)

    def test_rebuild_hash_and_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.txt"
            source.write_text("Example content for indexing.", encoding="utf-8")
            db = root / "test.db"
            def connect():
                conn = sqlite3.connect(db)
                conn.row_factory = sqlite3.Row
                return conn
            conn = connect()
            conn.executescript("""
                CREATE TABLE documents (id TEXT, workspace_id TEXT, file_name TEXT, file_type TEXT,
                    file_path TEXT, total_pages INTEGER, total_chunks INTEGER, status TEXT);
                CREATE TABLE document_chunks (id TEXT, document_id TEXT, workspace_id TEXT,
                    chunk_index INTEGER, page_number INTEGER, token_count INTEGER, content TEXT, chunk_hash TEXT);
                CREATE TABLE chunk_embeddings (chunk_id TEXT);
                CREATE TABLE chunks_fts (chunk_id TEXT, document_id TEXT, workspace_id TEXT, content TEXT);
            """)
            conn.execute("INSERT INTO documents VALUES ('doc', 'ws', 'source.txt', 'txt', ?, 1, 0, 'indexed')", (str(source),))
            conn.commit()
            conn.close()
            with patch.object(documents, "get_db_connection", side_effect=connect), patch.object(
                documents, "_schedule_background_chunk_embeddings", return_value=True
            ), patch.object(documents, "_invalidate_vector_cache_safe"):
                result = documents.rebuild_document_from_source("doc", sync_vectors=False)
            self.assertEqual(result["dense_indexed"], 0)
            self.assertTrue(result["vector_pending"])
            conn = connect()
            try:
                rows = conn.execute("SELECT content, chunk_hash FROM document_chunks").fetchall()
                self.assertTrue(rows)
                for row in rows:
                    self.assertEqual(row["chunk_hash"], hashlib.sha256(row["content"].encode()).hexdigest())
            finally:
                conn.close()
