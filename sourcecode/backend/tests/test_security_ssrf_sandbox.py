import asyncio
import socket
import unittest
from unittest.mock import patch

import httpx

from app.services import python_sandbox_service as sandbox
from app.services import web_search_service as web


def addresses(*ips):
    return [(socket.AF_INET6 if ":" in ip else socket.AF_INET,
             socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 443)) for ip in ips]


class PublicURLTests(unittest.TestCase):
    def test_all_dns_answers_must_be_global(self):
        for answers in [
            addresses("8.8.8.8", "127.0.0.1"),
            addresses("169.254.169.254"),
            addresses("100.64.0.1"),
            addresses("::ffff:127.0.0.1"),
            [],
        ]:
            with self.subTest(answers=answers), patch.object(web.socket, "getaddrinfo", return_value=answers):
                self.assertFalse(web._is_safe_public_http_url("https://example.com"))
        with patch.object(web.socket, "getaddrinfo", side_effect=socket.gaierror()):
            self.assertFalse(web._is_safe_public_http_url("https://example.com"))
        with patch.object(web.socket, "getaddrinfo", return_value=addresses("8.8.8.8")):
            self.assertTrue(web._is_safe_public_http_url("https://example.com"))
            self.assertFalse(web._is_safe_public_http_url("https://user@example.com"))


class Stream(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk


class FetchTests(unittest.IsolatedAsyncioTestCase):
    async def fetch(self, handler, resolver):
        client = httpx.AsyncClient
        transport = httpx.MockTransport(handler)
        with patch.object(web.socket, "getaddrinfo", side_effect=resolver), patch.object(
            web.httpx, "AsyncClient", side_effect=lambda **kw: client(transport=transport, **kw)
        ):
            return await web._fetch_webpage_content("https://example.com/page")

    async def test_pinned_address_host_and_sni_and_private_redirect(self):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(302, headers={"location": "http://internal.example/private"})

        def resolve(host, *args, **kwargs):
            return addresses("8.8.8.8" if host == "example.com" else "127.0.0.1")

        self.assertEqual(await self.fetch(handler, resolve), (None, None))
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].url.host, "8.8.8.8")
        self.assertEqual(requests[0].headers["host"], "example.com")
        self.assertEqual(requests[0].extensions["sni_hostname"], "example.com")

    async def test_stream_limit_without_content_length(self):
        def handler(request):
            return httpx.Response(200, headers={"content-type": "text/html"},
                                  stream=Stream([b"x" * 65536] * 24))

        result = await self.fetch(handler, lambda *a, **kw: addresses("8.8.8.8"))
        self.assertEqual(result, (None, None))

    async def test_encoded_body_is_rejected(self):
        def handler(request):
            return httpx.Response(200, headers={"content-type": "text/html", "content-encoding": "gzip"},
                                  stream=Stream([b"anything"]))

        self.assertEqual(await self.fetch(handler, lambda *a, **kw: addresses("8.8.8.8")), (None, None))

    async def test_connect_error_tries_next_validated_address(self):
        attempted = []
        def handler(request):
            attempted.append(request.url.host)
            if request.url.host == "2606:4700:4700::1111":
                raise httpx.ConnectError("IPv6 unavailable", request=request)
            body = b"<html><title>Example title</title><p>" + b"Useful content. " * 30 + b"</p></html>"
            return httpx.Response(200, headers={"content-type": "text/html"}, stream=Stream([body]))
        content, title = await self.fetch(
            handler, lambda *a, **kw: addresses("2606:4700:4700::1111", "8.8.8.8")
        )
        self.assertEqual(attempted, ["2606:4700:4700::1111", "8.8.8.8"])
        self.assertTrue(content)
        self.assertEqual(title, "Example title")


class SandboxTests(unittest.TestCase):
    def test_zero_polynomial_power_and_invalid_dict_keys(self):
        result = sandbox.evaluate_python_sandbox({}, ['solve_eq("0**0 + x = 2")'])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["final_result"], [1])
        self.assertFalse(sandbox.evaluate_python_sandbox({}, ["{(1, 2): 3}"])["ok"])
    def test_resource_limits(self):
        for expressions in [
            ["x = 10**1000; y = x**1000"],
            ["s = 'a' * 1000; s = s * 1000"],
            ["s = [0] * 1000; s = s * 1000"],
            ["a = 1;" * 26],
            ["'%999999999s' % 'x'"],
            ["a = [0];" + "a = [a, a];" * 20],
            ['solve_eq("x**4 * x**4 = 1")'],
            ['solve_eq("__import__(x)")'],
        ]:
            with self.subTest(expressions=expressions):
                self.assertFalse(sandbox.evaluate_python_sandbox({}, expressions)["ok"])

    def test_equation(self):
        result = sandbox.evaluate_python_sandbox({}, ['solve_eq("x^2 - 5x + 6 = 0")'])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["final_result"], [2, 3])


class SandboxProcessTests(unittest.IsolatedAsyncioTestCase):
    async def test_unsupported_subprocess_and_invalid_json(self):
        with patch.object(sandbox.asyncio, "create_subprocess_exec", side_effect=NotImplementedError):
            self.assertFalse((await sandbox.evaluate_python_sandbox_async({}, ["1"]))["ok"])
        self.assertFalse((await sandbox.evaluate_python_sandbox_async({"x": {(1, 2): 3}}, ["1"]))["ok"])
    async def test_worker(self):
        result = await sandbox.evaluate_python_sandbox_async({}, ["a = 2 ** 5", "a + 1"])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["final_result"], 33)

    async def test_timeout_kills_worker(self):
        class Process:
            returncode = None
            killed = False
            waited = False

            async def communicate(self, payload):
                await asyncio.sleep(10)

            def kill(self):
                self.killed = True
                self.returncode = -1

            async def wait(self):
                self.waited = True

        proc = Process()
        with patch.object(sandbox.asyncio, "create_subprocess_exec", return_value=proc):
            result = await sandbox.evaluate_python_sandbox_async({}, ["1"], timeout=0.01)
        self.assertFalse(result["ok"])
        self.assertTrue(proc.killed)
        self.assertTrue(proc.waited)
