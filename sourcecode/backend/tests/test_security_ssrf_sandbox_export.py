import asyncio
import socket
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services import export_service as export_mod
from app.services import python_sandbox_service as sandbox_mod
from app.services import web_search_service as web_mod


class _FakeStreamResp:
    def __init__(self, status_code: int, headers: dict, chunks: list[bytes]):
        self.status_code = status_code
        self.headers = headers
        self._chunks = chunks
        self.encoding = "utf-8"

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def aiter_bytes(self):
        for c in self._chunks:
            yield c


class SecuritySsrfSandboxExportTestCase(unittest.TestCase):
    def test_ssrf_blocks_dns_resolved_private_and_metadata_ips(self):
        with patch.object(
            socket,
            "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))],
        ):
            self.assertFalse(web_mod._is_safe_public_http_url("https://internal.example.com/admin"))

        with patch.object(
            socket,
            "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 0))],
        ):
            self.assertFalse(web_mod._is_safe_public_http_url("http://metadata.example.com/latest"))

        # Chặn dải CGNAT 100.64.0.0/10 và IPv4-mapped IPv6
        self.assertFalse(web_mod._is_safe_public_http_url("http://100.64.0.1/status"))
        self.assertFalse(web_mod._is_safe_public_http_url("http://[::ffff:127.0.0.1]/"))

        # Fail-closed khi DNS lookup lỗi (socket.gaierror)
        with patch.object(socket, "getaddrinfo", side_effect=socket.gaierror("DNS failed")):
            self.assertFalse(web_mod._is_safe_public_http_url("https://nonexistent.invalid/page"))

        self.assertFalse(web_mod._is_safe_public_http_url("https://user:pass@example.com/"))
        self.assertFalse(web_mod._is_safe_public_http_url("http://intranet/secret"))

        with patch.object(
            socket,
            "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))],
        ):
            self.assertTrue(web_mod._is_safe_public_http_url("https://example.com/article"))

    def test_fetch_webpage_blocks_redirect_to_internal_host(self):
        called_urls = []

        class _FakeClient:
            def __init__(self, **_kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            def stream(self, _method, target_url):
                called_urls.append(target_url)
                return _FakeStreamResp(
                    302,
                    {"location": "http://127.0.0.1:11434/api/tags"},
                    [],
                )

        with patch.object(
            socket,
            "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))],
        ), patch.object(web_mod.httpx, "AsyncClient", _FakeClient):
            content, title = asyncio.run(web_mod._fetch_webpage_content("https://example.com/redirect"))
            self.assertIsNone(content)
            self.assertIsNone(title)
            self.assertEqual(called_urls, ["https://example.com/redirect"])

    def test_fetch_webpage_caps_oversized_response_bytes(self):
        big_paragraph = ("Noi dung bai viet hop le rat dai de kiem tra cat dung luong. " * 20).encode("utf-8")
        huge_chunk = b"<html><head><title>Big Page</title></head><body><p>" + big_paragraph + b"</p>" + (b"A" * 2_000_000) + b"</body></html>"

        class _FakeClient:
            def __init__(self, **_kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            def stream(self, _method, _target_url):
                return _FakeStreamResp(
                    200,
                    {"content-type": "text/html; charset=utf-8"},
                    [huge_chunk[:500_000], huge_chunk[500_000:1_500_000], huge_chunk[1_500_000:]],
                )

        with patch.object(
            socket,
            "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))],
        ), patch.object(web_mod.httpx, "AsyncClient", _FakeClient):
            content, title = asyncio.run(web_mod._fetch_webpage_content("https://example.com/huge"))
            self.assertEqual(title, "Big Page")
            self.assertIsNotNone(content)
            self.assertLessEqual(len(content or ""), 1800)

    def test_python_sandbox_blocks_resource_exhaustion_and_semicolon_stuffing(self):
        # 1. Chained exponentiation DoS
        res_pow = sandbox_mod.evaluate_python_sandbox({}, ["x = 10 ** 50", "y = x ** 50"])
        self.assertFalse(res_pow["ok"])

        # 2. Chained string/list multiplication DoS
        res_str = sandbox_mod.evaluate_python_sandbox({}, ['s = "a" * 500', "t = s * 500"])
        self.assertFalse(res_str["ok"])

        # 3. Semicolon statement stuffing (> 25 statements)
        stuffed = "; ".join(f"v{i} = {i}" for i in range(30))
        res_semi = sandbox_mod.evaluate_python_sandbox({}, [stuffed])
        self.assertFalse(res_semi["ok"])

        # 4. Unsafe solve_eq inputs blocked instantaneously while valid equation succeeds
        res_bad_eq = sandbox_mod.evaluate_python_sandbox({}, ['solve_eq("x**99 - 1 = 0", "x")'])
        self.assertFalse(res_bad_eq["ok"])
        res_nested_deg = sandbox_mod.evaluate_python_sandbox({}, ['solve_eq("((x+1)**6 - 2)**6 - 1 = 0", "x")'])
        self.assertFalse(res_nested_deg["ok"])
        res_rational_deg = sandbox_mod.evaluate_python_sandbox({}, ['solve_eq("1/x**6 + 1/(x+1)**6 = 1", "x")'])
        self.assertFalse(res_rational_deg["ok"])
        res_multi_eq = sandbox_mod.evaluate_python_sandbox({}, ['solve_eq("x = 1 = 2", "x")'])
        self.assertFalse(res_multi_eq["ok"])
        res_bad_fn = sandbox_mod.evaluate_python_sandbox({}, ['solve_eq("factorial(999999)", "x")'])
        self.assertFalse(res_bad_fn["ok"])
        res_bad_pow_fn = sandbox_mod.evaluate_python_sandbox({}, ["x = 10 ** 50", "y = pow(x, 50)"])
        self.assertFalse(res_bad_pow_fn["ok"])

        res_good_eq = sandbox_mod.evaluate_python_sandbox({}, ['solve_eq("2x + 4 = 10", "x")'])
        self.assertTrue(res_good_eq["ok"])
        self.assertEqual(res_good_eq["final_result"], [3])

        res_good_rational = sandbox_mod.evaluate_python_sandbox({}, ['solve_eq("1/x + 1/2 = 1", "x")'])
        self.assertTrue(res_good_rational["ok"])
        self.assertEqual(res_good_rational["final_result"], [2])

    def test_pdf_export_handles_very_long_ordered_list_marker_without_crash(self):
        long_marker = "1" * 80
        md = f"# Bao cao\n\n{long_marker}. Muc danh sach co so thu tu cuc dai de kiem tra khong bi FPDFException.\n"
        pdf_bytes = export_mod.export_pdf_bytes("Long Marker Test", md)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))
        self.assertGreater(len(pdf_bytes), 500)


if __name__ == "__main__":
    unittest.main()
