"""远程（延迟高的链路）打开页面不那么慢：连接复用、压缩、静态文件能回「没变」。

2026-11-21：用户从外面经中转连回家里的电脑（一来一回约 0.75 秒），打开页面要等十几二十秒。查到三处只在局域网里
没感觉的地方：每个请求都重新建连接（HTTP/1.0）；页面脚本和 JSON 不压缩；静态文件每次都整个重下（没有版本记号）。

    .venv\\Scripts\\python.exe -m unittest tests.test_http_remote
"""
import gzip
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))  # 单独跑这个文件时也找得到 test_server

from test_server import make_app  # noqa: E402

import server  # noqa: E402


class RemoteLinkTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = make_app(self.tmp.name)
        server.Handler.app = self.app
        self.httpd = server.Server(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.access = {"X-Access": self.app.code}

    def tearDown(self):
        self.conn.close()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def ask(self, method, path, body=None, headers=None):
        """在同一条连接上发一个请求，返回 (状态, 回话的头, 正文)。连接被服务关了这里会出错。"""
        self.conn.request(method, path, body=body, headers=headers or {})
        r = self.conn.getresponse()
        return r.status, r, r.read()

    def test_poll_multiple_sessions_and_legacy_reply(self):
        b = self.app.bridge
        for sid in ("a", "b"):
            b.hello(sid, sid, "")
        sub = self.app.data / "submissions" / "page"
        sub.mkdir()
        (sub / "message.txt").write_text("待取的页", "utf-8")

        def poll(query):
            status, _, body = self.ask("GET", "/bridge/poll?" + query)
            self.assertEqual(status, 200)
            return json.loads(body)

        b.enqueue("b", sub.name)
        item = {"id": sub.name, "text": "待取的页"}
        self.assertEqual(poll("sids=a,b,c&wait=2&ack=1"),
                         {"sid": "b", "submission": item, "unknown": ["c"], "withdrawn": {}})
        self.assertTrue(b.in_flight(sub.name))
        self.assertEqual(poll("sids=a,b&wait=0.02"), {"withdrawn": {}})
        b.leases[sub.name] -= server.LEASE_S
        self.assertEqual(poll("sid=b"), {"submission": item, "aiLang": "zh"})  # 2026-12-14 起给了页时带这个对话此刻的语言（Codex 记下）
        self.assertEqual(poll("sid=b"), {})
        self.assertEqual(poll("sid=c"), {"unknown": True})

        b.hello("b,1%2F", "", "")
        b.enqueue("b,1%2F", sub.name)
        self.assertEqual(poll("sids=a,b%252C1%25252F&wait=2"), {"sid": "b,1%2F", "submission": item, "withdrawn": {}})
        b.enqueue("a", "old")
        with mock.patch.object(server.time, "monotonic", return_value=100):
            self.assertTrue(b.withdraw("a", "old"))
        with mock.patch.object(server.time, "monotonic", return_value=699):
            self.assertEqual(poll("sids=a"), {"withdrawn": {"a": ["old"]}})
            self.assertEqual(poll("sid=a"), {})
        with mock.patch.object(server.time, "monotonic", return_value=700):
            self.assertEqual(poll("sids=a"), {"withdrawn": {}})
            self.assertFalse(b.withdrawn)

    def test_one_connection_serves_many_requests(self):
        sock = None
        for path, headers in [("/", {}), ("/static/app.js", {}), ("/api/notebooks", self.access),
                              ("/api/nope", self.access), ("/static/app.js", {})]:
            status, r, _ = self.ask("GET", path, headers=headers)
            self.assertEqual(r.version, 11, path)
            self.assertNotEqual((r.getheader("Connection") or "").lower(), "close", path)
            self.assertIsNotNone(r.getheader("Content-Length"), path)
            sock = sock or self.conn.sock
            self.assertIs(self.conn.sock, sock, f"{path} 这一次换了连接")
        self.assertEqual(status, 200)

    def test_connection_survives_an_error_with_an_unread_body(self):
        # 访问码不对、请求体没人读：回话之前要把请求体读掉，下一个请求才不会读到它的残余
        body = json.dumps({"x": "y" * 5000}).encode()
        status, _, _ = self.ask("PUT", "/api/page?nb=scratch&i=0", body=body, headers={"X-Access": "wrong"})
        self.assertEqual(status, 401)
        sock = self.conn.sock
        status, _, data = self.ask("GET", "/api/notebooks", headers=self.access)
        self.assertEqual(status, 200)
        self.assertIs(self.conn.sock, sock)
        self.assertEqual(json.loads(data)[0]["id"], "scratch")

    def test_text_is_gzipped_only_when_the_client_accepts_it(self):
        _, r, plain = self.ask("GET", "/static/app.js")
        self.assertIsNone(r.getheader("Content-Encoding"))
        _, r, packed = self.ask("GET", "/static/app.js", headers={"Accept-Encoding": "gzip, deflate"})
        self.assertEqual(r.getheader("Content-Encoding"), "gzip")
        self.assertIn("Accept-Encoding", r.getheader("Vary") or "")
        self.assertEqual(int(r.getheader("Content-Length")), len(packed))
        self.assertEqual(gzip.decompress(packed), plain)
        self.assertLess(len(packed), len(plain) / 2, "脚本压完应该不到一半")
        # 再要一次：给的是同一份（存着的压好的结果）
        _, _, again = self.ask("GET", "/static/app.js", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(again, packed)
        # JSON 接口也压（大的才压）；压不压内容都一样
        big = {"strokes": [{"pts": [[i, i + 1, 0.5] for i in range(400)], "c": "#1b1b1b"}], "rev": 0}
        self.app.put_page("scratch", 0, json.dumps(big), client="t")
        _, r, raw = self.ask("GET", "/api/page?nb=scratch&i=0", headers=self.access)
        self.assertIsNone(r.getheader("Content-Encoding"))
        _, r, zipped = self.ask("GET", "/api/page?nb=scratch&i=0", headers=dict(self.access, **{"Accept-Encoding": "gzip"}))
        self.assertEqual(r.getheader("Content-Encoding"), "gzip")
        self.assertEqual(json.loads(gzip.decompress(zipped)), json.loads(raw))
        # 小的回话、字体不压
        _, r, _ = self.ask("GET", "/api/nope", headers=dict(self.access, **{"Accept-Encoding": "gzip"}))
        self.assertIsNone(r.getheader("Content-Encoding"))
        font = next(p for p in server.STATIC.rglob("*.woff2"))
        _, r, data = self.ask("GET", "/static/" + font.relative_to(server.STATIC).as_posix(), headers={"Accept-Encoding": "gzip"})
        self.assertIsNone(r.getheader("Content-Encoding"))
        self.assertEqual(len(data), font.stat().st_size)

    def test_unchanged_static_file_answers_not_modified(self):
        status, r, first = self.ask("GET", "/static/style.css", headers={"Accept-Encoding": "gzip"})
        etag = r.getheader("ETag")
        self.assertEqual(status, 200)
        self.assertTrue(etag)
        self.assertEqual(r.getheader("Cache-Control"), "no-cache")
        for sent in (etag, "W/" + etag, f'"other", {etag}'):
            status, r, body = self.ask("GET", "/static/style.css", headers={"If-None-Match": sent, "Accept-Encoding": "gzip"})
            self.assertEqual((status, body), (304, b""), sent)
            self.assertEqual(r.getheader("ETag"), etag)
        # 记号对不上（文件变了）：照常给整份
        status, _, body = self.ask("GET", "/static/style.css", headers={"If-None-Match": '"old"', "Accept-Encoding": "gzip"})
        self.assertEqual((status, body), (200, first))
        # 页面本身（/）也一样；304 以后这条连接还能接着用
        status, r, _ = self.ask("GET", "/")
        status, _, body = self.ask("GET", "/", headers={"If-None-Match": r.getheader("ETag")})
        self.assertEqual((status, body), (304, b""))
        self.assertEqual(self.ask("GET", "/api/notebooks", headers=self.access)[0], 200)
        # 字体照旧让浏览器一直存着
        font = next(p for p in server.STATIC.rglob("*.woff2"))
        _, r, _ = self.ask("GET", "/static/" + font.relative_to(server.STATIC).as_posix())
        self.assertIn("immutable", r.getheader("Cache-Control"))

    def test_etag_changes_with_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.js"
            f.write_text("let a = 1;", "utf-8")
            one = server.static_etag(f)
            self.assertEqual(server.static_etag(f), one)
            f.write_text("let a = 22;", "utf-8")
            self.assertNotEqual(server.static_etag(f), one)
        self.assertTrue(server.etag_matches('W/"x-1", "y-2"', '"y-2"'))
        self.assertFalse(server.etag_matches(None, '"y-2"'))
        self.assertFalse(server.etag_matches('"y-22"', '"y-2"'))


if __name__ == "__main__":
    unittest.main()
