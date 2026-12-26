"""Security tests for Issue #61: Multi-user isolation for cloud_byok_config, hardware-profile & free-memory."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

import app.database as db_mod  # noqa: E402
from app.main import app  # noqa: E402
from app.services import llm_service  # noqa: E402
from app.services.hardware_profile_service import set_selected_profile_mode  # noqa: E402


class SystemConfigMultiUserIsolationTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.orig_db_path = db_mod.DATABASE_PATH
        self.orig_data_dir = db_mod.DATA_DIR
        self.orig_db_upload = db_mod.UPLOAD_DIR

        db_mod.DATA_DIR = tmp_path / "data"
        db_mod.UPLOAD_DIR = db_mod.DATA_DIR / "uploads"
        db_mod.DATABASE_PATH = db_mod.DATA_DIR / "test_issue61.db"
        db_mod.init_db()
        set_selected_profile_mode("balanced")

        self.env_patch = patch.dict(
            os.environ,
            {
                "DISABLE_MODEL_WARMUP": "1",
                "SYSTEM_ADMIN_EMAILS": "",
                "SYSTEM_LOCAL_ONLY_MODE": "false",
            },
        )
        self.env_patch.start()
        self.client = TestClient(app, base_url="http://localhost")

    def tearDown(self):
        self.client.close()
        self.env_patch.stop()
        set_selected_profile_mode("balanced")
        db_mod.DATABASE_PATH = self.orig_db_path
        db_mod.DATA_DIR = self.orig_data_dir
        db_mod.UPLOAD_DIR = self.orig_db_upload
        self.tmp_dir.cleanup()

    def _register(self, email: str, name: str):
        resp = self.client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "Password123!", "name": name},
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        body = resp.json()
        return body["user"], {"Authorization": f"Bearer {body['access_token']}"}

    def test_cloud_byok_rejects_global_key_and_migrates_legacy_plaintext_to_fernet(self):
        user1, headers1 = self._register("u1@example.com", "User One")
        user2, headers2 = self._register("u2@example.com", "User Two")

        # Lưu cấu hình thiếu user_id phải bị từ chối tuyệt đối (không ghi key toàn cục)
        with self.assertRaises(ValueError):
            llm_service.save_cloud_byok_config(
                provider="gemini",
                model="gemini-2.5-flash",
                api_key="AIzaSyGlobalLeakAttempt1234",
                enabled=True,
                user_id=None,
            )

        # Ngay cả khi DB cũ còn tồn tại key toàn cục 'cloud_byok_config', không ai được đọc dùng
        conn = db_mod.get_db_connection()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)",
                (
                    "cloud_byok_config",
                    json.dumps(
                        {
                            "provider": "gemini",
                            "model": "gemini-2.5-flash",
                            "api_key": "AIzaSyOldGlobalPlaintext9999",
                            "enabled": True,
                        }
                    ),
                ),
            )
            # Giả lập bản ghi legacy của user1 lưu api_key dạng plaintext
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)",
                (
                    f"cloud_byok_config:{user1['id']}",
                    json.dumps(
                        {
                            "provider": "gemini",
                            "model": "gemini-2.5-flash",
                            "api_key": "AIzaSyLegacyUser1Plain5678",
                            "enabled": True,
                        }
                    ),
                ),
            )
            conn.commit()
        finally:
            conn.close()

        # user_id=None luôn trả mặc định tắt (không đọc global key)
        anon_cfg = llm_service.get_cloud_byok_config(user_id=None)
        self.assertFalse(anon_cfg["enabled"])
        self.assertEqual(anon_cfg["api_key"], "")

        # User 2 hoàn toàn không thấy key toàn cục hay key của User 1
        u2_cfg = self.client.get("/api/v1/system/cloud-config", headers=headers2)
        self.assertEqual(u2_cfg.status_code, 200)
        self.assertFalse(u2_cfg.json()["has_api_key"])
        self.assertFalse(u2_cfg.json()["enabled"])

        # Đọc cấu hình của User 1 tự động chuyển đổi plaintext sang api_key_encrypted trong SQLite
        u1_cfg = self.client.get("/api/v1/system/cloud-config", headers=headers1)
        self.assertEqual(u1_cfg.status_code, 200)
        self.assertTrue(u1_cfg.json()["has_api_key"])
        self.assertEqual(u1_cfg.json()["masked_api_key"], "AIza...5678")

        conn = db_mod.get_db_connection()
        try:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = ?",
                (f"cloud_byok_config:{user1['id']}",),
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertNotIn("AIzaSyLegacyUser1Plain5678", row["value"])
            stored = json.loads(row["value"])
            self.assertNotIn("api_key", stored)
            self.assertTrue(stored.get("api_key_encrypted"))
        finally:
            conn.close()

    def test_non_admin_user_blocked_from_hardware_profile_and_free_memory(self):
        # User đầu tiên là admin khởi tạo; user thứ hai là user thường
        admin_user, admin_headers = self._register("owner@example.com", "Owner Admin")
        normal_user, normal_headers = self._register("member@example.com", "Normal Member")
        self.assertTrue(admin_user["is_admin"])
        self.assertFalse(normal_user["is_admin"])

        # User thường bị chặn 403 trên cả 2 endpoint quản trị hệ thống
        res_hw_normal = self.client.patch(
            "/api/v1/system/hardware-profile",
            json={"mode": "eco"},
            headers=normal_headers,
        )
        self.assertEqual(res_hw_normal.status_code, 403, res_hw_normal.text)

        res_mem_normal = self.client.post(
            "/api/v1/system/free-memory",
            headers=normal_headers,
        )
        self.assertEqual(res_mem_normal.status_code, 403, res_mem_normal.text)

        # Kiểm tra flag can_manage_system trong /status
        with patch("app.api.chat.check_ollama_status", new_callable=AsyncMock) as mock_ol:
            mock_ol.return_value = {"running": True, "available_models": [], "message": "ok"}
            st_normal = self.client.get("/api/v1/status", headers=normal_headers)
            st_admin = self.client.get("/api/v1/status", headers=admin_headers)
        self.assertFalse(st_normal.json()["can_manage_system"])
        self.assertTrue(st_admin.json()["can_manage_system"])

        # Admin gọi thành công 200
        res_hw_admin = self.client.patch(
            "/api/v1/system/hardware-profile",
            json={"mode": "eco"},
            headers=admin_headers,
        )
        self.assertEqual(res_hw_admin.status_code, 200, res_hw_admin.text)

        with patch("app.api.chat.unload_ollama_models", new_callable=AsyncMock, return_value=[]):
            res_mem_admin = self.client.post(
                "/api/v1/system/free-memory",
                headers=admin_headers,
            )
        self.assertEqual(res_mem_admin.status_code, 200, res_mem_admin.text)

    def test_explicit_admin_emails_prevents_first_user_auto_admin(self):
        with patch.dict(os.environ, {"SYSTEM_ADMIN_EMAILS": "ops@company.com"}):
            first_user, first_headers = self._register("regular1@company.com", "Regular First")
            admin_user, admin_headers = self._register("ops@company.com", "Ops Admin")

            self.assertFalse(first_user["is_admin"])
            self.assertTrue(admin_user["is_admin"])

            denied = self.client.patch(
                "/api/v1/system/hardware-profile",
                json={"mode": "eco"},
                headers=first_headers,
            )
            self.assertEqual(denied.status_code, 403)

            allowed = self.client.patch(
                "/api/v1/system/hardware-profile",
                json={"mode": "eco"},
                headers=admin_headers,
            )
            self.assertEqual(allowed.status_code, 200)

    def test_local_only_mode_allows_loopback_only_and_rejects_remote_ip_even_with_xff(self):
        with patch.dict(
            os.environ,
            {
                "SYSTEM_ADMIN_EMAILS": "ops@company.com",
                "SYSTEM_LOCAL_ONLY_MODE": "true",
            },
        ):
            _, user_headers = self._register("localuser@company.com", "Local User")

            # Loopback thật (127.0.0.1) được phép trong chế độ local-only
            local_client = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000))
            try:
                ok_res = local_client.patch(
                    "/api/v1/system/hardware-profile",
                    json={"mode": "eco"},
                    headers=user_headers,
                )
                self.assertEqual(ok_res.status_code, 200, ok_res.text)
            finally:
                local_client.close()

            # IP từ xa (kể cả giả mạo X-Forwarded-For: 127.0.0.1) vẫn bị chặn 403
            remote_client = TestClient(app, base_url="http://localhost", client=("203.0.113.42", 50000))
            try:
                spoofed_headers = {**user_headers, "X-Forwarded-For": "127.0.0.1"}
                blocked_hw = remote_client.patch(
                    "/api/v1/system/hardware-profile",
                    json={"mode": "performance"},
                    headers=spoofed_headers,
                )
                self.assertEqual(blocked_hw.status_code, 403, blocked_hw.text)

                blocked_mem = remote_client.post(
                    "/api/v1/system/free-memory",
                    headers=spoofed_headers,
                )
                self.assertEqual(blocked_mem.status_code, 403, blocked_mem.text)
            finally:
                remote_client.close()

    def test_unauthenticated_requests_rejected_with_401(self):
        self.assertEqual(self.client.get("/api/v1/system/cloud-config").status_code, 401)
        self.assertEqual(
            self.client.patch("/api/v1/system/hardware-profile", json={"mode": "eco"}).status_code,
            401,
        )
        self.assertEqual(self.client.post("/api/v1/system/free-memory").status_code, 401)


if __name__ == "__main__":
    unittest.main()
