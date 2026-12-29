import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from app import config
from app.services import embedding_service, reranker_service, study_service


class Group1HardeningTests(unittest.TestCase):
    def test_cors_origins_never_contain_wildcard(self):
        self.assertIsInstance(config.CORS_ALLOWED_ORIGINS, list)
        self.assertGreater(len(config.CORS_ALLOWED_ORIGINS), 0)
        self.assertNotIn("*", config.CORS_ALLOWED_ORIGINS)

    def test_fastembed_cache_dir_is_persistent_and_used_by_reranker(self):
        tmp_dir = Path(tempfile.gettempdir()).resolve()
        cache_dir = config.FASTEMBED_CACHE_DIR.resolve()
        self.assertFalse(
            str(cache_dir).startswith(str(tmp_dir)),
            f"FASTEMBED_CACHE_DIR should not live inside temp dir: {cache_dir}",
        )

        fake_encoder_cls = MagicMock(return_value=MagicMock())
        with (
            patch.object(reranker_service, "_RERANK_MODEL", None),
            patch("fastembed.rerank.cross_encoder.TextCrossEncoder", fake_encoder_cls),
        ):
            reranker_service._get_model()

        fake_encoder_cls.assert_called_once()
        _, kwargs = fake_encoder_cls.call_args
        self.assertEqual(kwargs.get("cache_dir"), str(config.FASTEMBED_CACHE_DIR))

    def test_embedding_runtime_status_fields(self):
        status = embedding_service.get_embedding_runtime_status()
        for key in (
            "enabled",
            "model",
            "configured_backend",
            "active_backend",
            "loaded",
            "loading",
            "last_load_seconds",
        ):
            self.assertIn(key, status)

    def test_stream_ai_quiz_emits_progress_meta_batch_and_done(self):
        fake_refs = [
            {
                "ref_index": 1,
                "documentId": "doc-1",
                "documentName": "toan.pdf",
                "pageNumber": 1,
                "chunkIndex": 0,
                "snippet": "Hằng đẳng thức số 1: (a + b)^2 = a^2 + 2ab + b^2.",
                "_raw_text": (
                    "Hằng đẳng thức số 1 là bình phương của một tổng: (a + b)^2 = a^2 + 2ab + b^2. "
                    "Hằng đẳng thức số 2 là bình phương của một hiệu: (a - b)^2 = a^2 - 2ab + b^2."
                ),
                "_search_text": "hang dang thuc binh phuong tong hieu",
            }
        ]
        fake_llm_json = json.dumps(
            {
                "questions": [
                    {
                        "prompt": "Công thức bình phương của một tổng là gì?",
                        "options": [
                            "a^2 + 2ab + b^2",
                            "a^2 - 2ab + b^2",
                            "a^2 - b^2",
                            "a^3 + b^3",
                        ],
                        "answerIndex": 0,
                        "explanation": "Theo hằng đẳng thức số 1 trong tài liệu.",
                        "sourceIndex": 1,
                    },
                    {
                        "prompt": "Công thức bình phương của một hiệu là gì?",
                        "options": [
                            "a^2 + 2ab + b^2",
                            "a^2 - 2ab + b^2",
                            "a^2 + b^2",
                            "a^3 - b^3",
                        ],
                        "answerIndex": 1,
                        "explanation": "Theo hằng đẳng thức số 2 trong tài liệu.",
                        "sourceIndex": 1,
                    },
                ]
            },
            ensure_ascii=False,
        )

        async def _collect():
            events = []
            with (
                patch.object(
                    study_service,
                    "_get_document_context_items",
                    return_value=("[Nguồn 1]: " + fake_refs[0]["_raw_text"], fake_refs),
                ),
                patch.object(
                    study_service,
                    "_ensure_ollama_chat_model",
                    new=AsyncMock(return_value=("qwen2.5:3b", None)),
                ),
                patch.object(
                    study_service,
                    "_call_ollama_chat",
                    new=AsyncMock(return_value=fake_llm_json),
                ),
            ):
                async for line in study_service.stream_ai_quiz(
                    workspace_id="ws-1",
                    document_id="doc-1",
                    difficulty="medium",
                    question_count=2,
                ):
                    if line.startswith("data: "):
                        events.append(json.loads(line[6:].strip()))
            return events

        events = asyncio.run(_collect())
        types = [e.get("type") for e in events]
        self.assertIn("progress", types)
        self.assertIn("meta", types)
        self.assertIn("batch", types)
        self.assertEqual(types[-1], "done")
        done_evt = events[-1]
        self.assertEqual(len(done_evt["questions"]), 2)
        self.assertFalse(done_evt["is_mock"])

    def test_stream_query_emits_embedding_cold_load_stage_when_model_cold(self):
        from app.services import ai_router

        async def _collect():
            events = []
            with (
                patch("app.config.ENABLE_DENSE_RETRIEVAL", True),
                patch.object(
                    ai_router,
                    "get_active_profile_config",
                    return_value={"enable_dense_retrieval": True},
                ),
                patch(
                    "app.services.embedding_service.is_embedding_model_loaded",
                    side_effect=[False, True],
                ),
                patch.object(
                    ai_router,
                    "_retrieve_sources_parallel",
                    new=AsyncMock(return_value=([], [])),
                ),
                patch.object(
                    ai_router,
                    "stream_rag_answer",
                    return_value=self._async_iter(["data: [DONE]\n\n"]),
                ),
            ):
                async for line in ai_router.stream_query(
                    workspace_id="ws-cold",
                    query="Giải thích định lý Pythagore trong tài liệu",
                    mode="local",
                    include_web=False,
                    bypass_cache=True,
                ):
                    if line.startswith("data: ") and line.strip() != "data: [DONE]":
                        events.append(json.loads(line[6:].strip()))
            return events

        events = asyncio.run(_collect())
        stages = [e.get("stage") for e in events if e.get("stage")]
        self.assertIn("embedding_cold_load", stages)

    @staticmethod
    async def _async_iter(items):
        for item in items:
            yield item


if __name__ == "__main__":
    unittest.main()
