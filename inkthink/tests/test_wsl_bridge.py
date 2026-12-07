"""WSL 的令牌、网段缓存和 HTTP 入口；网卡和来访地址都由测试指定。"""
import contextlib
import http.client
import ipaddress
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_server import make_app, server


class WslBridgeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = make_app(self.root)

    def test_token_lifecycle(self):
        path = self.app.data / "bridge_token.txt"
        token = self.app.bridge_token
        self.assertTrue(len(token) == 32 and all(c in "0123456789abcdef" for c in token))
        self.assertTrue(path.read_text("utf-8") == token == make_app(self.root).bridge_token)
        self.assertFalse(token == make_app(self.root / "other").bridge_token)
        for bad in (b"", b"1234", b"x" * 32, b"\xff"):
            path.write_bytes(bad)
            new = make_app(self.root).bridge_token
            self.assertTrue(len(new) == 32 and all(c in "0123456789abcdef" for c in new))
            self.assertTrue(new != token and path.read_text("utf-8") == new)
        path.write_text("A" * 32, "utf-8")
        self.assertTrue(make_app(self.root).bridge_token == "A" * 32)

    def test_token_is_not_a_document(self):
        src = self.app.data / "bridge_token.txt"
        for operation in (self.app.add_board_page, self.app.import_document):
            with self.assertRaisesRegex(ValueError, "令牌文件"):
                operation(src)
        other = self.root / "notes.txt"
        other.write_text("test", "utf-8")
        nb = self.app.import_document(other)
        with self.assertRaisesRegex(ValueError, "令牌文件"):
            self.app.update_document(nb, src)

    def test_adapter_query(self):
        one = {"IPAddress": "203.0.113.27", "PrefixLength": 28}
        two = {"IPAddress": "192.0.2.1", "PrefixLength": 24}
        with (mock.patch.object(sys, "platform", "win32"),
              mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x8000000, create=True),
              mock.patch.object(subprocess, "run") as run):
            for output, want in [(json.dumps(one), ["203.0.113.16/28"]),
                                 (json.dumps([one, two]), ["203.0.113.16/28", "192.0.2.0/24"]),
                                 ("[]", []), ("", []), ("{bad", []), ('[{"PrefixLength":24}]', [])]:
                with self.subTest(output=output):
                    run.return_value.stdout = output.encode()
                    self.assertEqual([str(net) for net in self.app._query_wsl_networks()], want)
            self.assertIn("InterfaceAlias -like '*WSL*'", run.call_args.args[0][-1])
            self.assertEqual(run.call_args.kwargs["timeout"], 5)
            self.assertEqual(run.call_args.kwargs["creationflags"], subprocess.CREATE_NO_WINDOW)
            run.side_effect = subprocess.TimeoutExpired("powershell", 5)
            self.assertEqual(self.app._query_wsl_networks(), [])
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(subprocess, "run") as run:
            self.assertEqual(self.app._query_wsl_networks(), [])
            run.assert_not_called()

    def test_cache_after_wsl_restarts(self):
        first, second = map(ipaddress.ip_network, ("192.0.2.0/24", "198.51.100.0/24"))
        peer = ipaddress.ip_address("198.51.100.3")
        with (mock.patch.object(server.time, "monotonic") as clock,
              mock.patch.object(self.app, "_query_wsl_networks", side_effect=[[first], [second], []]) as query):
            for now, address, expected, calls in [
                    (0, first[2], [first], 1), (10, peer, [first], 1), (11, peer, [second], 2),
                    (12, first[2], [second], 2), (70, peer, [second], 2), (71, peer, [], 3)]:
                clock.return_value = now
                self.assertEqual(self.app.wsl_networks(address), expected)
                self.assertEqual(query.call_count, calls)

    def test_http_gate_and_private_token(self):
        class TestHandler(server.Handler):
            def setup(self):
                super().setup()
                self.client_address = (self.server.peer, self.client_address[1])

        log = self.root / "server.log"
        with log.open("w", encoding="utf-8") as f, contextlib.redirect_stdout(f), contextlib.redirect_stderr(f):
            TestHandler.app = app = make_app(self.root / "http")
            httpd = server.Server(("127.0.0.1", 0), TestHandler)
            self.addCleanup(httpd.server_close)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            self.addCleanup(httpd.shutdown)
            token = app.bridge_token
            app._wsl_nets = [ipaddress.ip_network("192.0.2.0/24")]
            app._wsl_checked = server.time.monotonic()

            def request(peer, path, expected, token_header=None, host=None, body=None):
                httpd.peer = peer
                conn = http.client.HTTPConnection(*httpd.server_address, timeout=5)
                try:
                    headers = {"X-Bridge-Token": token_header} if token_header else {}
                    if host:
                        headers["Host"] = host
                    conn.request("POST" if body else "GET", path, body=body, headers=headers)
                    response = conn.getresponse()
                    raw = response.read()
                    self.assertTrue(token.encode() not in raw)
                    self.assertEqual(response.status, expected)
                    if expected == 403 and path.startswith("/bridge/") and peer != "127.0.0.1":
                        self.assertEqual(json.loads(raw)["error"], "只能从本机访问")
                finally:
                    conn.close()

            with mock.patch.object(app, "_query_wsl_networks", side_effect=AssertionError("不该查真实网卡")):
                local, wsl, other = "127.0.0.1", "192.0.2.7", "198.51.100.7"
                request(local, "/bridge/ping", 200)
                request(wsl, "/bridge/ping", 403)
                request(wsl, "/bridge/ping", 403, "incorrect")
                request(other, "/bridge/ping", 403, token)
                request(wsl, "/bridge/ping", 200, token, host="192.0.2.1")
                request(wsl, "/qr", 403, token)
                request(local, "/bridge/ping", 403, token, host="other.invalid")
                request(wsl, "/bridge/hello", 200, token, body='{"sid":"wsl"}')
                request(wsl, "/bridge/status?sid=wsl", 200, token)
        self.assertTrue(token.encode() not in log.read_bytes())
