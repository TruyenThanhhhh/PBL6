"""Tests for RAM & Low-Memory optimization: dynamic keep_alive, startup RAM gates, idle eviction, low-RAM reranker bypass, bounded vector cache, and /system/free-memory."""
import asyncio
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

import app.database as db_mod  # noqa: E402
import app.services.document_service as doc_mod  # noqa: E402
import app.services.embedding_service as emb_mod  # noqa: E402
import app.services.reranker_service as rerank_mod  # noqa: E402
import app.services.retrieval_service as ret_mod  # noqa: E402
from app.main import app  # noqa: E402
from app.services.document.indexing import _index_chunk_vectors_in_batches  # noqa: E402
from app.services.hardware_profile_service import (  # noqa: E402
    LOW_RAM_EVICT_THRESHOLD_GB,
    get_recommended_keep_alive,
    memory_coordinator,
    should_warmup_on_startup,
)


class MemoryOptimizationTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.orig_db_path = db_mod.DATABASE_PATH
        self.orig_data_dir = db_mod.DATA_DIR
        self.orig_db_upload = db_mod.UPLOAD_DIR
        self.orig_doc_upload = doc_mod.UPLOAD_DIR

        db_mod.DATA_DIR = tmp_path / "data"
        db_mod.UPLOAD_DIR = db_mod.DATA_DIR / "uploads"
        db_mod.DATABASE_PATH = db_mod.DATA_DIR / "test_mem.db"
        doc_mod.UPLOAD_DIR = db_mod.UPLOAD_DIR

        db_mod.init_db()
        ret_mod.invalidate_workspace_vector_cache()
        memory_coordinator.reset_stats()

    def tearDown(self):
        emb_mod.unload_embedding_model(trim_os=False)
        rerank_mod.unload_reranker_model(trim_os=False)
        ret_mod.invalidate_workspace_vector_cache()
        memory_coordinator.reset_stats()
        db_mod.DATABASE_PATH = self.orig_db_path
        db_mod.DATA_DIR = self.orig_data_dir
        db_mod.UPLOAD_DIR = self.orig_db_upload
        doc_mod.UPLOAD_DIR = self.orig_doc_upload
        self.tmp_dir.cleanup()

    def test_dynamic_keep_alive_and_startup_warmup_ram_gates(self):
        self.assertEqual(
            get_recommended_keep_alive({"id": "eco", "specs": {"available_ram_gb": 5.0}}),
            "2m",
        )
        self.assertEqual(
            get_recommended_keep_alive({"id": "balanced", "specs": {"available_ram_gb": 3.0}}),
            "2m",
        )
        self.assertEqual(
            get_recommended_keep_alive({"id": "balanced", "specs": {"available_ram_gb": 5.8}}),
            "5m",
        )
        self.assertEqual(
            get_recommended_keep_alive({"id": "performance", "specs": {"available_ram_gb": 10.0}}),
            "15m",
        )

        # Máy Balanced nhưng RAM trống chỉ còn 5.0 GB -> tắt warmup lúc khởi động để tránh đầy RAM
        self.assertEqual(
            should_warmup_on_startup(
                {
                    "warmup_embeddings": True,
                    "warmup_reranker": False,
                    "warmup_ollama": True,
                    "specs": {"available_ram_gb": 5.0},
                }
            ),
            (False, False, False),
        )
        self.assertEqual(
            should_warmup_on_startup(
                {
                    "warmup_embeddings": True,
                    "warmup_reranker": True,
                    "warmup_ollama": True,
                    "specs": {"available_ram_gb": 9.5},
                }
            ),
            (True, True, True),
        )

    def test_reranker_low_ram_guard_and_idle_eviction(self):
        rerank_mod.unload_reranker_model(trim_os=False)
        docs = [{"content": "doc 1"}, {"content": "doc 2"}]
        with patch(
            "app.services.hardware_profile_service.get_active_profile_config",
            return_value={
                "id": "balanced",
                "rerank_enabled": True,
                "rerank_max_candidates": 6,
                "specs": {"available_ram_gb": 3.1},
            },
        ), patch("app.services.reranker_service.get_memory_gb", return_value=(16.0, 3.1)):
            with patch.object(rerank_mod, "_get_model", wraps=rerank_mod._get_model) as spy_load:
                # Chưa nạp Reranker & RAM trống < 4.2GB -> bỏ qua nạp model ONNX nặng
                out = rerank_mod.rerank_documents("test", docs, top_k=2)
                self.assertEqual(out, docs)
                spy_load.assert_not_called()

        # Khi model đang nạp trong RAM và quá thời gian nhàn rỗi -> tự dỡ bỏ
        rerank_mod._RERANK_MODEL = MagicMock()
        rerank_mod._RERANK_LAST_USED_AT = 100.0
        self.assertTrue(rerank_mod.is_reranker_loaded())
        with patch("app.services.reranker_service.time.monotonic", return_value=220.0), \
             patch("app.services.reranker_service.trim_process_memory") as mock_trim:
            self.assertTrue(rerank_mod.maybe_evict_idle_reranker_model(max_idle_sec=45.0))
            self.assertFalse(rerank_mod.is_reranker_loaded())
            mock_trim.assert_called_once()

    def test_embedding_idle_eviction_and_free_memory_endpoint(self):
        emb_mod._ST_MODEL = MagicMock()
        emb_mod._EMBED_LAST_USED_AT = 100.0
        self.assertTrue(emb_mod.is_embedding_model_loaded())
        with patch("app.services.embedding_service.time.monotonic", return_value=300.0), \
             patch("app.services.embedding_service.trim_process_memory") as mock_trim:
            self.assertTrue(emb_mod.maybe_evict_idle_embedding_model(max_idle_sec=60.0))
            self.assertFalse(emb_mod.is_embedding_model_loaded())
            mock_trim.assert_called_once()

        with patch.dict(os.environ, {"DISABLE_MODEL_WARMUP": "1"}):
            client = TestClient(app, base_url="http://localhost")
            reg = client.post(
                "/api/v1/auth/register",
                json={"email": "memuser@example.com", "password": "Password123!", "name": "Mem User"},
            )
            self.assertEqual(reg.status_code, 201)
            headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            emb_mod._ST_MODEL = MagicMock()
            rerank_mod._RERANK_MODEL = MagicMock()
            with patch("app.api.chat.unload_ollama_models", new_callable=AsyncMock) as mock_ol, \
                 patch("app.api.chat.get_memory_gb", side_effect=[(16.0, 2.5), (16.0, 6.1)]):
                mock_ol.return_value = ["qwen2.5:3b"]
                res = client.post("/api/v1/system/free-memory", headers=headers)
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertTrue(body["freed_embedding"])
            self.assertTrue(body["freed_reranker"])
            self.assertEqual(body["unloaded_ollama_models"], ["qwen2.5:3b"])
            self.assertEqual(body["available_ram_gb_before"], 2.5)
            self.assertEqual(body["available_ram_gb_after"], 6.1)
            self.assertFalse(emb_mod.is_embedding_model_loaded())
            self.assertFalse(rerank_mod.is_reranker_loaded())

    def test_vector_cache_lru_bound_max_3_workspaces(self):
        conn = db_mod.get_db_connection()
        try:
            cursor = conn.cursor()
            for idx in range(1, 5):
                ws_id = f"ws_lru_{idx}"
                ret_mod._get_workspace_vector_index(cursor, ws_id)
            self.assertLessEqual(len(ret_mod._VECTOR_CACHE), 3)
        finally:
            conn.close()

    def test_dynamic_keep_alive_low_moderate_abundant_ram_thresholds(self):
        # RAM trống < 4.5 GB -> luôn hạ keep_alive xuống 2m (kể cả trên balanced/performance)
        self.assertEqual(
            get_recommended_keep_alive({"id": "balanced", "specs": {"available_ram_gb": 4.2}}),
            "2m",
        )
        self.assertEqual(
            get_recommended_keep_alive({"id": "performance", "specs": {"available_ram_gb": 3.9}}),
            "2m",
        )
        # RAM trung bình [4.5, 7.5) GB -> giữ 5m
        self.assertEqual(
            get_recommended_keep_alive({"id": "balanced", "specs": {"available_ram_gb": 6.0}}),
            "5m",
        )
        # RAM dư dả >= 7.5 GB (không phải eco) -> tăng lên 15m
        self.assertEqual(
            get_recommended_keep_alive({"id": "balanced", "specs": {"available_ram_gb": 8.2}}),
            "15m",
        )

    def test_memory_coordinator_after_embedding_batch_low_and_sufficient_ram(self):
        # RAM trống < 4.5 GB -> chủ động giải phóng BGE-M3 ngay sau khi lập chỉ mục lô
        emb_mod._ST_MODEL = MagicMock()
        self.assertTrue(emb_mod.is_embedding_model_loaded())
        with patch("app.services.hardware_profile_service.get_memory_gb", return_value=(16.0, 3.2)), \
             patch("app.services.embedding_service.trim_process_memory") as mock_trim:
            result = memory_coordinator.after_embedding_batch(reason="background_indexing")
        self.assertTrue(result["evicted_embedding"])
        self.assertEqual(result["pressure"], "low")
        self.assertEqual(result["threshold_gb"], LOW_RAM_EVICT_THRESHOLD_GB)
        self.assertFalse(emb_mod.is_embedding_model_loaded())
        mock_trim.assert_called_once()
        self.assertEqual(memory_coordinator.get_memory_status()["auto_evict_count"], 1)

        # RAM trống >= 4.5 GB -> giữ nguyên BGE-M3 để tăng tốc truy vấn kế tiếp
        emb_mod._ST_MODEL = MagicMock()
        with patch("app.services.hardware_profile_service.get_memory_gb", return_value=(16.0, 5.4)), \
             patch("app.services.embedding_service.trim_process_memory") as mock_trim_ok:
            result_ok = memory_coordinator.after_embedding_batch(reason="background_indexing")
        self.assertFalse(result_ok["evicted_embedding"])
        self.assertEqual(result_ok["pressure"], "moderate")
        self.assertEqual(result_ok["reason"], "sufficient_ram")
        self.assertTrue(emb_mod.is_embedding_model_loaded())
        mock_trim_ok.assert_not_called()

    @patch.dict("os.environ", {"HARDWARE_PROFILE": "balanced"})
    def test_memory_coordinator_prepare_for_ollama_inference_threshold(self):
        # RAM thấp (< 4.5 GB): giải phóng cả BGE-M3 lẫn Reranker trước khi gọi Ollama
        emb_mod._ST_MODEL = MagicMock()
        rerank_mod._RERANK_MODEL = MagicMock()
        with patch("app.services.hardware_profile_service.get_memory_gb", return_value=(16.0, 3.8)), \
             patch("app.services.hardware_profile_service.trim_process_memory") as mock_trim:
            res = memory_coordinator.prepare_for_ollama_inference(reason="rag_stream")
        self.assertTrue(res["evicted_embedding"])
        self.assertTrue(res["evicted_reranker"])
        self.assertEqual(res["pressure"], "low")
        self.assertEqual(res["recommended_keep_alive"], "2m")
        self.assertFalse(emb_mod.is_embedding_model_loaded())
        self.assertFalse(rerank_mod.is_reranker_loaded())
        mock_trim.assert_called_once()

        # RAM dư dả (>= 7.5 GB): giữ nguyên cả hai model và dùng keep_alive = 15m
        emb_mod._ST_MODEL = MagicMock()
        rerank_mod._RERANK_MODEL = MagicMock()
        with patch("app.services.hardware_profile_service.get_memory_gb", return_value=(16.0, 8.6)), \
             patch("app.services.hardware_profile_service.trim_process_memory") as mock_trim_high:
            res_high = memory_coordinator.prepare_for_ollama_inference(reason="rag_stream")
        self.assertFalse(res_high["evicted_embedding"])
        self.assertFalse(res_high["evicted_reranker"])
        self.assertEqual(res_high["pressure"], "abundant")
        self.assertEqual(res_high["recommended_keep_alive"], "15m")
        self.assertTrue(emb_mod.is_embedding_model_loaded())
        self.assertTrue(rerank_mod.is_reranker_loaded())
        mock_trim_high.assert_not_called()

    def test_index_chunk_vectors_in_batches_evicts_embedding_when_low_ram(self):
        conn = db_mod.get_db_connection()
        try:
            conn.execute("INSERT INTO workspaces (id, name) VALUES (?, ?)", ("ws_mem_1", "Mem WS"))
            conn.execute(
                """
                INSERT INTO documents (id, workspace_id, file_name, file_type, file_size, file_path, total_pages, total_chunks, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("doc_mem_1", "ws_mem_1", "notes.txt", "txt", 120, "/tmp/notes.txt", 1, 1, "indexed"),
            )
            conn.execute(
                """
                INSERT INTO document_chunks (id, document_id, workspace_id, chunk_index, page_number, token_count, content)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                ("chunk_mem_1", "doc_mem_1", "ws_mem_1", 0, 1, 6, "Nội dung tài liệu kiểm thử bộ nhớ"),
            )
            conn.commit()
        finally:
            conn.close()

        emb_mod._ST_MODEL = MagicMock()
        fake_embed = MagicMock(return_value=[[0.1, 0.2, 0.3, 0.4]])
        with patch("app.services.document.indexing._get_embed_texts", return_value=fake_embed), \
             patch("app.services.hardware_profile_service.get_memory_gb", return_value=(16.0, 3.4)), \
             patch("app.services.embedding_service.trim_process_memory") as mock_trim:
            indexed = _index_chunk_vectors_in_batches(
                [{"id": "chunk_mem_1", "workspace_id": "ws_mem_1", "content": "Nội dung tài liệu kiểm thử bộ nhớ"}],
                batch_size=8,
            )

        self.assertEqual(indexed, 1)
        self.assertFalse(emb_mod.is_embedding_model_loaded())
        mock_trim.assert_called_once()

    def test_status_endpoint_exposes_visual_memory_status(self):
        emb_mod._ST_MODEL = MagicMock()
        rerank_mod.unload_reranker_model(trim_os=False)
        with patch.dict(os.environ, {"DISABLE_MODEL_WARMUP": "1"}), \
             patch("app.services.hardware_profile_service.get_memory_gb", return_value=(16.0, 3.6)), \
             patch("app.api.chat.check_ollama_status", new_callable=AsyncMock) as mock_ol_status:
            mock_ol_status.return_value = {
                "running": True,
                "available_models": ["qwen2.5:3b"],
                "message": "Ollama running",
            }
            client = TestClient(app, base_url="http://localhost")
            res = client.get("/api/v1/status")

        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertIn("memory_status", body)
        ms = body["memory_status"]
        self.assertEqual(ms, body["hardware_profile"]["memory_status"])
        self.assertEqual(ms["total_ram_gb"], 16.0)
        self.assertEqual(ms["available_ram_gb"], 3.6)
        self.assertEqual(ms["low_ram_threshold_gb"], LOW_RAM_EVICT_THRESHOLD_GB)
        self.assertEqual(ms["pressure"], "low")
        self.assertTrue(ms["embedding_loaded"])
        self.assertFalse(ms["reranker_loaded"])
        self.assertEqual(ms["recommended_keep_alive"], "2m")

    def test_aprepare_for_ollama_inference_offloads_off_event_loop_thread(self):
        emb_mod._ST_MODEL = MagicMock()
        rerank_mod._RERANK_MODEL = MagicMock()
        worker_thread_ids = []

        orig_prepare = memory_coordinator.prepare_for_ollama_inference

        def _spy_prepare(reason="pre_ollama_inference"):
            worker_thread_ids.append(threading.get_ident())
            return orig_prepare(reason=reason)

        async def _run():
            loop_tid = threading.get_ident()
            with patch("app.services.hardware_profile_service.get_memory_gb", return_value=(16.0, 3.4)), \
                 patch("app.services.hardware_profile_service.trim_process_memory") as mock_trim, \
                 patch.object(memory_coordinator, "prepare_for_ollama_inference", side_effect=_spy_prepare):
                res = await memory_coordinator.aprepare_for_ollama_inference(reason="rag_stream")
            return loop_tid, res, mock_trim

        loop_tid, res, mock_trim = asyncio.run(_run())
        self.assertEqual(len(worker_thread_ids), 1)
        self.assertNotEqual(worker_thread_ids[0], loop_tid)
        self.assertTrue(res["evicted_embedding"])
        self.assertTrue(res["evicted_reranker"])
        self.assertEqual(res["recommended_keep_alive"], "2m")
        self.assertFalse(emb_mod.is_embedding_model_loaded())
        self.assertFalse(rerank_mod.is_reranker_loaded())
        mock_trim.assert_called_once()


if __name__ == "__main__":
    unittest.main()
