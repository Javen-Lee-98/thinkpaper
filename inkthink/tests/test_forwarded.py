"""堵转发的坑（2026-12-13 第四步第一批阶段 1）：别人在电脑上套了转发程序（nginx、Caddy、tailscale serve、隧道……）时，
外面来的请求经它转一手，来访地址就成了 127.0.0.1，Host 也可能被改写成本机名。带着转发程序加的头时不当本机：
二维码页（带访问码）和 /bridge/ 都拒绝，回话里没有访问码。不带这些头的本机请求照旧。

    .venv\\Scripts\\python.exe -m unittest tests.test_forwarded -v
"""
import http.client
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_server import make_app  # noqa: E402

import server  # noqa: E402

# 任务书点名的（写死在这里：从 server.PROXY_HEADERS 里删掉哪个，这里就报错）
NAMED = ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "X-Forwarded-Server", "X-Real-IP",
         "Via", "X-Client-IP", "True-Client-IP", "CF-Connecting-IP", "Fastly-Client-IP", "X-Cluster-Client-IP",
         "Tailscale-User-Login", "Tailscale-User-Name", "Tailscale-User-Profile-Pic", "Tailscale-Headers-Info")
# 照查到的补的：tailscale serve 的 Tailscale-App-Capabilities（官方说明里有）、常见反向代理和 CDN 的
EXTRA = ("Tailscale-App-Capabilities", "Tailscale-Funnel-Request", "X-Forwarded-Port", "X-Forwarded-Scheme",
         "X-Forwarded-Ssl", "X-Forwarded-Prefix", "X-Original-Forwarded-For", "X-Envoy-External-Address", "CF-Ray",
         "CF-Visitor", "CDN-Loop", "X-Original-Host", "X-Original-URL", "X-ARR-ClientIP")
# 整类算的前缀：以后多出来的同类头也挡
BY_PREFIX = ("X-Forwarded-Anything", "Tailscale-Something-New", "CF-IPCountry")


class ForwardedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = make_app(cls.tmp.name)
        server.Handler.app = cls.app
        cls.httpd = server.Server(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def get(self, path, headers=None):
        server.Handler.app = self.app
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", path, headers=headers or {})  # Host 是 127.0.0.1:端口（http.client 自己加）
            r = conn.getresponse()
            return r.status, r.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def test_lists(self):
        for h in NAMED + EXTRA:
            self.assertIn(h.lower(), server.PROXY_HEADERS, h)

    def test_without_proxy_headers_as_before(self):
        for path in ("/qr", "/bridge/status"):
            st, body = self.get(path)
            self.assertEqual(st, 200, path)
            self.assertIn(self.app.code, body, path)

    def test_proxy_headers_refused(self):
        values = {"Forwarded": "for=203.0.113.9;proto=https", "Via": "1.1 proxy"}
        for h in NAMED + EXTRA + BY_PREFIX:
            for path in ("/qr", "/bridge/status", "/bridge/ping"):
                with self.subTest(header=h, path=path):
                    st, body = self.get(path, {h: values.get(h, "203.0.113.9")})
                    self.assertEqual(st, 403)
                    self.assertNotIn(self.app.code, body)

    def test_http10_refused(self):
        """nginx 缺省配法（proxy_http_version 1.0、不加转发头、Host 改写成本机名）：请求行是 HTTP/1.0 的不当本机。"""
        class Http10(http.client.HTTPConnection):
            _http_vsn, _http_vsn_str = 10, "HTTP/1.0"

        for path in ("/qr", "/bridge/status", "/bridge/ping"):
            with self.subTest(path=path):
                conn = Http10("127.0.0.1", self.port, timeout=10)
                try:
                    conn.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}"})
                    r = conn.getresponse()
                    st, body = r.status, r.read().decode("utf-8", "replace")
                finally:
                    conn.close()
                self.assertEqual(st, 403)
                self.assertNotIn(self.app.code, body)
                st, body = self.get(path)  # 同样的请求用 HTTP/1.1 照旧
                self.assertEqual(st, 200)

    def test_header_name_any_case_and_empty_value(self):
        for h in ("x-forwarded-for", "X-FORWARDED-FOR", "tailscale-user-login"):
            with self.subTest(header=h):
                st, body = self.get("/qr", {h: ""})
                self.assertEqual(st, 403)
                self.assertNotIn(self.app.code, body)

    def test_api_still_needs_the_code(self):
        """/api/ 本来就不看是不是本机，只认访问码和设备令牌：带转发头也照旧。"""
        st, _ = self.get("/api/config", {"X-Forwarded-For": "203.0.113.9"})
        self.assertEqual(st, 401)
        st, _ = self.get("/api/config", {"X-Forwarded-For": "203.0.113.9", "X-Access": self.app.code})
        self.assertEqual(st, 200)


if __name__ == "__main__":
    unittest.main()
