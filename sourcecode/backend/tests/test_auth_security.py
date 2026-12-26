"""Regression tests for authentication security."""
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import jwt
from fastapi.testclient import TestClient

import app.api.auth as auth
import app.database as db
from app.main import app


class AuthSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.patches = ExitStack()
        self.patches.enter_context(patch.object(db, "DATA_DIR", root))
        self.patches.enter_context(patch.object(db, "UPLOAD_DIR", root / "uploads"))
        self.patches.enter_context(patch.object(db, "DATABASE_PATH", root / "auth.db"))
        db.init_db()
        self.client = TestClient(app, base_url="http://localhost", follow_redirects=False)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.patches.close)
        self.addCleanup(self.client.close)

    def register(self):
        response = self.client.post(
            "/api/v1/auth/register", json={"email": "victim@example.com", "password": "OldPassword123!"}
        )
        self.assertEqual(response.status_code, 201, response.text)
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    def test_password_change_and_logout_revoke_tokens(self):
        old = self.register()
        response = self.client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "OldPassword123!", "new_password": "NewPassword123!"}, headers=old,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=old).status_code, 401)
        self.assertIsNone(auth.get_current_user_optional(old["Authorization"]))
        self.assertEqual(self.client.post(
            "/api/v1/auth/login", json={"email": "victim@example.com", "password": "OldPassword123!"}
        ).status_code, 401)
        login = self.client.post(
            "/api/v1/auth/login", json={"email": "victim@example.com", "password": "NewPassword123!"}
        )
        self.assertEqual(login.status_code, 200, login.text)
        current = {"Authorization": "Bearer " + login.json()["access_token"]}
        self.assertEqual(self.client.post("/api/v1/auth/logout", headers=current).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=current).status_code, 401)

    def test_google_link_revokes_precreated_password_and_sessions(self):
        old = self.register()
        fake_google = SimpleNamespace(
            framework=SimpleNamespace(set_state_data=AsyncMock()),
            authorize_access_token=AsyncMock(return_value={"userinfo": {
                "email": "victim@example.com", "email_verified": True, "sub": "google-victim",
                "name": "Victim", "picture": "https://example.com/avatar.png",
            }}),
        )
        self.client.cookies.set(
            auth.GOOGLE_STATE_COOKIE, auth.google_state_signer.dumps({"state": "state", "nonce": "nonce"}),
            path=auth.GOOGLE_STATE_COOKIE_PATH,
        )
        with patch.object(auth, "oauth", SimpleNamespace(google=fake_google)):
            response = self.client.get("/api/v1/auth/google/callback?state=state")
        self.assertEqual(response.status_code, 303, response.text)
        self.assertTrue(response.headers["location"].startswith(auth.FRONTEND_BASE_URL + "/#access_token="))
        token = response.headers["location"].split("#access_token=", 1)[1]
        self.assertEqual(self.client.get(
            "/api/v1/auth/me", headers={"Authorization": "Bearer " + token}
        ).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=old).status_code, 401)
        self.assertEqual(self.client.post(
            "/api/v1/auth/login", json={"email": "victim@example.com", "password": "OldPassword123!"}
        ).status_code, 401)
        conn = db.get_db_connection()
        try:
            self.assertIsNone(conn.execute("SELECT password_hash FROM users WHERE google_sub='google-victim'").fetchone()[0])
        finally:
            conn.close()

    def test_host_and_redirect(self):
        response = self.client.get("/api/v1/auth/google/callback", headers={"Host": "attacker.example"})
        self.assertEqual(response.status_code, 400)
        response = self.client.get("/api/v1/auth/google/callback", headers={"Host": "127.0.0.1:8000"})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], auth.FRONTEND_BASE_URL + "/?auth_error=google_auth_failed")

    def test_legacy_google_link_migration_is_idempotent(self):
        old = self.register()
        conn = db.get_db_connection()
        try:
            conn.execute("UPDATE users SET google_sub = 'legacy-google' WHERE email = 'victim@example.com'")
            conn.commit()
        finally:
            conn.close()
        db.init_db()
        db.init_db()
        conn = db.get_db_connection()
        try:
            row = conn.execute("SELECT password_hash, token_version FROM users WHERE google_sub='legacy-google'").fetchone()
            self.assertIsNone(row["password_hash"])
            self.assertEqual(row["token_version"], 1)
        finally:
            conn.close()
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=old).status_code, 401)

    def test_avatar_schemes_and_legacy_tokens(self):
        headers = self.register()
        for url in ("javascript:alert(1)", "data:image/png;base64,AAAA", "//evil.example/a", "file:///tmp/a",
                    "https://user@evil.example/a", "https://example.com/\\evil"):
            response = self.client.patch("/api/v1/auth/profile", json={"avatar_url": url}, headers=headers)
            self.assertEqual(response.status_code, 422, url)
        for url in ("https://example.com/avatar.png", "http://example.com/a", ""):
            response = self.client.patch("/api/v1/auth/profile", json={"avatar_url": url}, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
        user_id = self.client.get("/api/v1/auth/me", headers=headers).json()["user"]["id"]
        legacy = jwt.encode({"sub": user_id, "exp": int(time.time()) + 3600}, auth.APP_SECRET_KEY, algorithm="HS256")
        self.assertEqual(self.client.get(
            "/api/v1/auth/me", headers={"Authorization": "Bearer " + legacy}
        ).status_code, 401)


if __name__ == "__main__":
    unittest.main()
