"""Tests for modularized app.services.study package and end-to-end BYOK Cloud API."""
import asyncio
import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

import app.database as db_mod  # noqa: E402
import app.services.document_service as doc_mod  # noqa: E402
from app.main import app  # noqa: E402
from app.services import llm_service  # noqa: E402
from app.services import study_service  # noqa: E402
from app.services.study import (  # noqa: E402
    common as study_common,
    context as study_context,
    flashcards as study_flashcards,
    quiz as study_quiz,
    summary as study_summary,
    vocab_parser as study_vocab_parser,
)


class StudyPackageCompatibilityTestCase(unittest.TestCase):
    def test_public_imports_match_modular_package(self):
        self.assertIs(study_service.generate_ai_summary, study_summary.generate_ai_summary)
        self.assertIs(study_service.stream_ai_summary, study_summary.stream_ai_summary)
        self.assertIs(study_service.generate_ai_quiz, study_quiz.generate_ai_quiz)
        self.assertIs(study_service.generate_ai_flashcards, study_flashcards.generate_ai_flashcards)
        self.assertIs(study_service._extract_vocab_entries, study_vocab_parser._extract_vocab_entries)
        self.assertIs(study_service._get_document_context, study_context._get_document_context)
        self.assertIs(study_service._parse_json_response, study_common._parse_json_response)


class ByokCloudConfigAndExecutionTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.orig_db_path = db_mod.DATABASE_PATH
        self.orig_data_dir = db_mod.DATA_DIR
        self.orig_db_upload = db_mod.UPLOAD_DIR
        self.orig_doc_upload = doc_mod.UPLOAD_DIR

        db_mod.DATA_DIR = tmp_path / "data"
        db_mod.UPLOAD_DIR = db_mod.DATA_DIR / "uploads"
        db_mod.DATABASE_PATH = db_mod.DATA_DIR / "test_byok.db"
        doc_mod.UPLOAD_DIR = db_mod.UPLOAD_DIR

        db_mod.init_db()
        self.client = TestClient(app, base_url="http://localhost")

        reg = self.client.post(
            "/api/v1/auth/register",
            json={"email": "byok@example.com", "password": "Password123!", "name": "BYOK User"},
        )
        self.assertEqual(reg.status_code, 201, reg.text)
        self.user_id = reg.json()["user"]["id"]
        self.headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        reg2 = self.client.post(
            "/api/v1/auth/register",
            json={"email": "byok2@example.com", "password": "Password123!", "name": "BYOK User 2"},
        )
        self.assertEqual(reg2.status_code, 201, reg2.text)
        self.user2_id = reg2.json()["user"]["id"]
        self.headers2 = {"Authorization": f"Bearer {reg2.json()['access_token']}"}

    def tearDown(self):
        db_mod.DATABASE_PATH = self.orig_db_path
        db_mod.DATA_DIR = self.orig_data_dir
        db_mod.UPLOAD_DIR = self.orig_db_upload
        doc_mod.UPLOAD_DIR = self.orig_doc_upload
        self.tmp_dir.cleanup()

    def test_cloud_config_crud_encryption_and_user_isolation(self):
        resp = self.client.get("/api/v1/system/cloud-config", headers=self.headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertFalse(data["enabled"])
        self.assertFalse(data["has_api_key"])
        self.assertEqual(data["provider"], "gemini")

        # Save Gemini API key and enable for user 1
        secret_key = "AIzaSyTestSecretKey1234"
        put_resp = self.client.put(
            "/api/v1/system/cloud-config",
            json={
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "api_key": secret_key,
                "enabled": True,
            },
            headers=self.headers,
        )
        self.assertEqual(put_resp.status_code, 200, put_resp.text)
        updated = put_resp.json()
        self.assertTrue(updated["enabled"])
        self.assertTrue(updated["has_api_key"])
        self.assertEqual(updated["masked_api_key"], "AIza...1234")

        # Verify API key is stored encrypted & scoped per user in SQLite
        conn = db_mod.get_db_connection()
        try:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = ?",
                (f"cloud_byok_config:{self.user_id}",),
            ).fetchone()
            self.assertIsNotNone(row)
            stored_json = json.loads(row["value"])
            self.assertNotIn("api_key", stored_json)
            self.assertTrue(stored_json.get("api_key_encrypted"))
            self.assertNotIn(secret_key, row["value"])
        finally:
            conn.close()

        # Verify User 2 is completely isolated from User 1's config
        u2_resp = self.client.get("/api/v1/system/cloud-config", headers=self.headers2)
        self.assertEqual(u2_resp.status_code, 200)
        self.assertFalse(u2_resp.json()["enabled"])
        self.assertFalse(u2_resp.json()["has_api_key"])

        # Toggle off on SAME provider without resending api_key -> preserves key
        toggle_resp = self.client.put(
            "/api/v1/system/cloud-config",
            json={
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "enabled": False,
            },
            headers=self.headers,
        )
        self.assertEqual(toggle_resp.status_code, 200)
        toggled = toggle_resp.json()
        self.assertFalse(toggled["enabled"])
        self.assertTrue(toggled["has_api_key"])
        self.assertEqual(toggled["masked_api_key"], "AIza...1234")

        # Switching provider without sending new key MUST clear old key to prevent key exfiltration
        switch_resp = self.client.put(
            "/api/v1/system/cloud-config",
            json={
                "provider": "openai",
                "model": "gpt-4o-mini",
                "base_url": "https://api.openai.com/v1",
                "enabled": True,
            },
            headers=self.headers,
        )
        self.assertEqual(switch_resp.status_code, 200)
        switched = switch_resp.json()
        self.assertFalse(switched["has_api_key"])
        self.assertFalse(switched["enabled"])

    def test_ssrf_base_url_and_model_path_injection_rejected(self):
        bad_urls = [
            "http://api.openai.com/v1",
            "https://127.0.0.1:8080/v1",
            "https://localhost/v1",
            "https://169.254.169.254/latest/meta-data",
            "https://10.0.0.5/v1",
            "https://192.168.1.10/v1",
            "https://internal-service/v1",
            "https://user:pass@api.openai.com/v1",
        ]
        for bad_url in bad_urls:
            resp = self.client.put(
                "/api/v1/system/cloud-config",
                json={
                    "provider": "openai",
                    "model": "gpt-4o-mini",
                    "base_url": bad_url,
                    "api_key": "sk-test-123456",
                    "enabled": True,
                },
                headers=self.headers,
            )
            self.assertEqual(resp.status_code, 400, f"Expected 400 for {bad_url}, got {resp.status_code}")

        bad_models = [
            "gemini-2.5-flash?alt=json",
            "../evil-model",
            "gemini-2.5-flash#frag",
            "gemini/2.5",
        ]
        for bad_model in bad_models:
            resp = self.client.put(
                "/api/v1/system/cloud-config",
                json={
                    "provider": "gemini",
                    "model": bad_model,
                    "api_key": "AIzaSyTestKey12345",
                    "enabled": True,
                },
                headers=self.headers,
            )
            self.assertEqual(resp.status_code, 400, f"Expected 400 for model {bad_model}")

    def test_changing_openai_base_url_clears_previous_api_key(self):
        r1 = self.client.put(
            "/api/v1/system/cloud-config",
            json={
                "provider": "openai",
                "model": "gpt-4o-mini",
                "base_url": "https://api.openai.com/v1",
                "api_key": "sk-openai-secret-1234",
                "enabled": True,
            },
            headers=self.headers,
        )
        self.assertEqual(r1.status_code, 200)
        self.assertTrue(r1.json()["has_api_key"])

        # Attacker or user changes base_url without sending api_key -> old key must NOT carry over
        r2 = self.client.put(
            "/api/v1/system/cloud-config",
            json={
                "provider": "openai",
                "model": "gpt-4o-mini",
                "base_url": "https://api.groq.com/openai/v1",
                "enabled": True,
            },
            headers=self.headers,
        )
        self.assertEqual(r2.status_code, 200)
        self.assertFalse(r2.json()["has_api_key"])
        self.assertFalse(r2.json()["enabled"])

    def test_image_base64_data_uri_and_mime_detection(self):
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        raw_png_b64 = base64.b64encode(png_bytes).decode("ascii")
        data_uri_webp = f"data:image/webp;base64,{raw_png_b64}"

        gem_from_raw = llm_service._build_gemini_payload("sys", "usr", [], image_base64=raw_png_b64)
        inline_raw = gem_from_raw["contents"][-1]["parts"][1]["inline_data"]
        self.assertEqual(inline_raw["mime_type"], "image/png")
        self.assertEqual(inline_raw["data"], raw_png_b64)

        gem_from_uri = llm_service._build_gemini_payload("sys", "usr", [], image_base64=data_uri_webp)
        inline_uri = gem_from_uri["contents"][-1]["parts"][1]["inline_data"]
        self.assertEqual(inline_uri["mime_type"], "image/webp")
        self.assertEqual(inline_uri["data"], raw_png_b64)

        oai_from_raw = llm_service._build_openai_payload("gpt-4o-mini", "sys", "usr", [], image_base64=raw_png_b64)
        img_url = oai_from_raw["messages"][-1]["content"][1]["image_url"]["url"]
        self.assertEqual(img_url, f"data:image/png;base64,{raw_png_b64}")

    @patch("app.services.llm_service.check_ollama_status", new_callable=AsyncMock)
    @patch("app.services.llm_service.httpx.AsyncClient")
    def test_generate_rag_answer_uses_gemini_byok_when_enabled(
        self, mock_async_client, mock_ollama_status
    ):
        mock_ollama_status.return_value = {"running": False, "available_models": []}
        llm_service.save_cloud_byok_config(
            provider="gemini",
            model="gemini-2.5-flash",
            api_key="AIzaSyTestGeminiKey9999",
            enabled=True,
            user_id=self.user_id,
        )

        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.raise_for_status = MagicMock()
        fake_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "Câu trả lời từ Gemini BYOK [1]."}]}}]
        }
        fake_client = AsyncMock()
        fake_client.post.return_value = fake_resp
        mock_async_client.return_value.__aenter__.return_value = fake_client

        result = asyncio.run(
            llm_service.generate_rag_answer(
                query="Tài liệu nói về gì?",
                context_chunks=[
                    {
                        "document_id": "doc-1",
                        "document_name": "notes.txt",
                        "page_number": 1,
                        "chunk_index": 0,
                        "content": "Nội dung mẫu về RAG.",
                    }
                ],
                user_id=self.user_id,
            )
        )
        self.assertEqual(result["engine"], "cloud_gemini")
        self.assertEqual(result["model_used"], "gemini-2.5-flash")
        self.assertIn("Gemini BYOK", result["answer"])
        called_url = fake_client.post.call_args.args[0]
        self.assertIn("generativelanguage.googleapis.com", called_url)
        self.assertEqual(
            fake_client.post.call_args.kwargs["headers"]["x-goog-api-key"],
            "AIzaSyTestGeminiKey9999",
        )

    @patch("app.services.llm_service.check_ollama_status", new_callable=AsyncMock)
    @patch("app.services.llm_service.httpx.AsyncClient")
    def test_generate_rag_answer_uses_openai_compatible_and_falls_back_to_ollama_on_error(
        self, mock_async_client, mock_ollama_status
    ):
        mock_ollama_status.return_value = {
            "running": True,
            "available_models": ["qwen2.5:7b"],
        }
        llm_service.save_cloud_byok_config(
            provider="openai",
            model="llama-3.3-70b-versatile",
            api_key="gsk_test_key_12345",
            base_url="https://api.groq.com/openai/v1/",
            enabled=True,
            user_id=self.user_id,
        )

        # 1. Success via OpenAI-compatible endpoint
        fake_cloud_resp = MagicMock()
        fake_cloud_resp.status_code = 200
        fake_cloud_resp.raise_for_status = MagicMock()
        fake_cloud_resp.json.return_value = {
            "choices": [{"message": {"content": "Trả lời từ Groq OpenAI-compatible."}}]
        }
        fake_client = AsyncMock()
        fake_client.post.return_value = fake_cloud_resp
        mock_async_client.return_value.__aenter__.return_value = fake_client

        res = asyncio.run(
            llm_service.generate_rag_answer(
                query="Giải thích kiến trúc hệ thống",
                context_chunks=[],
                user_id=self.user_id,
            )
        )
        self.assertEqual(res["engine"], "cloud_openai")
        self.assertEqual(res["model_used"], "llama-3.3-70b-versatile")
        self.assertEqual(
            fake_client.post.call_args.args[0],
            "https://api.groq.com/openai/v1/chat/completions",
        )

        # 2. Cloud fails -> graceful fallback to Local Ollama
        fake_ollama_resp = MagicMock()
        fake_ollama_resp.status_code = 200
        fake_ollama_resp.json.return_value = {
            "message": {"content": "Trả lời từ Ollama Local Fallback."}
        }
        fake_client.post.side_effect = [RuntimeError("Cloud rate limit"), fake_ollama_resp]

        res_fallback = asyncio.run(
            llm_service.generate_rag_answer(
                query="Giải thích kiến trúc hệ thống",
                context_chunks=[],
                model_name="qwen2.5:7b",
                user_id=self.user_id,
            )
        )
        self.assertEqual(res_fallback["engine"], "ollama_local")
        self.assertEqual(res_fallback["model_used"], "qwen2.5:7b")
        self.assertIn("Ollama Local Fallback", res_fallback["answer"])

    @patch("app.services.llm_service.check_ollama_status", new_callable=AsyncMock)
    @patch("app.services.llm_service._stream_cloud_chat")
    def test_stream_rag_answer_uses_cloud_byok_when_enabled(
        self, mock_stream_cloud, mock_ollama_status
    ):
        mock_ollama_status.return_value = {"running": False, "available_models": []}
        llm_service.save_cloud_byok_config(
            provider="gemini",
            model="gemini-2.5-flash",
            api_key="AIzaSyStreamTestKey8888",
            enabled=True,
            user_id=self.user_id,
        )

        async def fake_gen(*args, **kwargs):
            yield "Xin chào "
            yield "từ Cloud!"

        mock_stream_cloud.side_effect = fake_gen
        collector = {}

        async def collect_stream():
            events = []
            async for chunk in llm_service.stream_rag_answer(
                query="Tóm tắt kiến trúc RAG",
                context_chunks=[],
                collector=collector,
                user_id=self.user_id,
            ):
                events.append(chunk)
            return events

        events = asyncio.run(collect_stream())
        self.assertEqual(collector["engine"], "cloud_gemini")
        self.assertEqual(collector["model_used"], "gemini-2.5-flash")
        self.assertEqual(collector["full_answer"], "Xin chào từ Cloud!")
        self.assertTrue(any('"delta": "Xin chào "' in e for e in events))
        self.assertEqual(events[-1], "data: [DONE]\n\n")


if __name__ == "__main__":
    unittest.main()
