"""可选的 HTTPS 和「出门也能用」的服务这一侧（2026-12-13 第四步第一批阶段 1）。

- 没配证书：不多开端口，/api/config 没有 away，OPTIONS 照旧 501，二维码页和以前一样。
- 配了证书（测试里现生成自签证书，放临时文件夹，不提交任何私钥）：HTTPS 能打开页面、取设置、存页读回；
  一个连上不说话的客户端挡不住别人；证书换了不重启就用上；证书坏了照旧开 http、运行中改坏了接着用旧的。
- 跨源只认页面地址和出门地址；「让平板清掉离线副本」的数；二维码页开着时最上面是页面地址。

用到 cryptography（生成证书），没装时跳过这些。

    .venv\\Scripts\\python.exe -m unittest tests.test_https -v
"""
import contextlib
import datetime
import http.client
import io
import json
import os
import socket
import ssl
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_server import make_app  # noqa: E402

import server  # noqa: E402

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    import ipaddress
except ImportError:  # GitHub 上的自动测试环境里不一定有
    x509 = None

PAGE = "https://pad.example.com:8766"
ALT = "https://pad-away.example.com:8766"
EVIL = "https://evil.example"


def write_cert(folder, serial, name="cert"):
    """现生成一张自签证书（给 localhost、127.0.0.1）和它的私钥，写进 folder，返回 (证书路径, 私钥路径)。"""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(serial).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"),
                                                        x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
            .sign(key, hashes.SHA256()))
    c, k = Path(folder) / f"{name}.pem", Path(folder) / f"{name}.key"
    c.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    k.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    return c, k


def bump(*paths):
    """把修改时间往后拨：同一秒里连着写两次，有的文件系统记不出差别。"""
    for p in paths:
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))


def client_ctx():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # 自签证书：这里只看连得上、拿到的是哪一张
    return ctx


def app_with(tmp, cfg):
    cfg_path = Path(tmp) / "config.json"
    cfg_path.write_text(json.dumps(cfg), "utf-8")
    args = SimpleNamespace(host="127.0.0.1", port=0, config=str(cfg_path), data=str(Path(tmp) / "data"),
                           books=str(Path(tmp) / "books"), open=False)
    return server.App(args)


class Servers:
    """起 http（随机端口）和（配了证书时）https 两个服务；收尾时都停掉。"""

    def __init__(self, app):
        self.app = app
        server.Handler.app = app
        self.http = server.Server(("127.0.0.1", 0), server.Handler)
        app.servers.append(self.http)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.https = server.start_https(app)

    def close(self):
        for s in (self.http, self.https):
            if s:
                s.shutdown()
                s.server_close()

    def req(self, method, path, body=None, headers=None, tls=False, timeout=10):
        if tls:
            conn = http.client.HTTPSConnection("127.0.0.1", self.app.https_port, timeout=timeout, context=client_ctx())
        else:
            conn = http.client.HTTPConnection("127.0.0.1", self.http.server_address[1], timeout=timeout)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            r = conn.getresponse()
            return r.status, r, r.read()
        finally:
            conn.close()

    def serial(self):
        """新连一条 HTTPS，看服务给的证书的序列号。"""
        with socket.create_connection(("127.0.0.1", self.app.https_port), timeout=5) as raw:
            with client_ctx().wrap_socket(raw) as s:
                return x509.load_der_x509_certificate(s.getpeercert(binary_form=True)).serial_number


class NoCertTest(unittest.TestCase):
    """没配证书：和以前一模一样。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Servers(make_app(self.tmp.name))
        self.access = {"X-Access": self.s.app.code}

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def test_nothing_extra(self):
        self.assertIsNone(self.s.https)
        self.assertIsNone(self.s.app.https)
        self.assertEqual(self.s.app.servers, [self.s.http])  # 没多开端口
        st, _, body = self.s.req("GET", "/api/config", headers=self.access)
        self.assertEqual(st, 200)
        self.assertNotIn("away", json.loads(body))
        for h in ({}, {"Origin": PAGE, "Access-Control-Request-Method": "PUT"}):
            st, r, _ = self.s.req("OPTIONS", "/api/config", headers=h)
            self.assertEqual(st, 501)
            self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
        st, r, _ = self.s.req("GET", "/api/config", headers={**self.access, "Origin": PAGE})
        self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
        self.assertNotIn("Origin", r.getheader("Vary") or "")

    def test_qr_page_as_before(self):
        st, _, body = self.s.req("GET", "/qr")
        page = body.decode("utf-8")
        self.assertEqual(st, 200)
        self.assertIn("<p>平板和这台电脑要连同一个 Wi-Fi。已连上的对话：", page)
        for word in ("固定地址（HTTPS）", "offline-reset", "清掉平板上离线存的页", "局域网地址（HTTP"):
            self.assertNotIn(word, page)

    def test_tablet_url_as_before(self):
        with mock.patch.object(server, "lan_ips", return_value=["192.0.2.7"]):
            self.assertEqual(self.s.app.tablet_url(), f"http://192.0.2.7:{self.s.app.port}/?k={self.s.app.code}")
            st, _, body = self.s.req("GET", "/bridge/status")
            d = json.loads(body)
            self.assertEqual(d["url"], self.s.app.tablet_url())
            self.assertEqual(d["stableUrl"], self.s.app.stable_url())
            self.s.app.host = "0.0.0.0"
            with contextlib.redirect_stdout(io.StringIO()) as out:
                server.print_tablet_urls(self.s.app)
        self.assertTrue(out.getvalue().startswith("平板浏览器打开（和电脑连同一个 Wi-Fi）：\n  http://192.0.2.7:"))
        self.assertNotIn("出门", out.getvalue())

    def test_page_url_alone_does_not_turn_it_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = app_with(tmp, {"page_url": PAGE, "away_url": ALT})
            self.assertIsNone(server.start_https(app))
            self.assertIsNone(app.away_info())
            self.assertEqual(app.away_origins(), ())

    def test_origin_written_like_a_browser(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(server.web_origin("https://PAD.Example.com:443/x?y", "page_url"), "https://pad.example.com")
            self.assertEqual(server.web_origin(" https://pad.example.com:8766/ ", "page_url"), PAGE)
            self.assertIsNone(server.web_origin("", "page_url"))
            self.assertIsNone(server.web_origin("http://pad.example.com", "page_url"))
            self.assertIsNone(server.web_origin("https://pad.example.com:99999", "away_url"))
        self.assertNotIn("pad.example.com", out.getvalue())  # 不打印用户的地址


@unittest.skipUnless(x509, "没装 cryptography：生成不了测试证书")
class HttpsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cert, self.key = write_cert(self.tmp.name, 1001)
        self.out = io.StringIO()
        with contextlib.redirect_stdout(self.out):
            self.app = app_with(self.tmp.name, {"tls_cert": "cert.pem", "tls_key": "cert.key", "https_port": 0,
                                                "page_url": PAGE + "/", "away_url": ALT})
            self.s = Servers(self.app)
        self.access = {"X-Access": self.app.code}

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def test_open_config_and_save_over_https(self):
        self.assertIsNotNone(self.s.https)
        self.assertNotEqual(self.app.https_port, self.s.http.server_address[1])
        st, r, body = self.s.req("GET", "/", tls=True)
        self.assertEqual(st, 200)
        self.assertIn(b"<html", body.lower())
        st, _, body = self.s.req("GET", "/api/config", headers=self.access, tls=True)
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["away"], {"page": PAGE, "alt": ALT, "reset": 0})
        page = {"v": 1, "strokes": [{"id": "a", "t0": 1, "w": 2.1, "pts": [[1, 2, 0.5, 0]]}], "ai": [], "reads": []}
        st, _, _ = self.s.req("PUT", "/api/page?nb=scratch&i=0", json.dumps(page).encode(),
                              {**self.access, "Content-Type": "application/json"}, tls=True)
        self.assertEqual(st, 200)
        st, _, body = self.s.req("GET", "/api/page?nb=scratch&i=0", headers=self.access, tls=True)
        self.assertEqual(json.loads(body)["strokes"][0]["id"], "a")
        # http 那个端口照旧开着、照旧能用
        st, _, body = self.s.req("GET", "/api/config", headers=self.access)
        self.assertEqual(st, 200)

    def test_silent_client_blocks_no_one(self):
        silent = [socket.create_connection(("127.0.0.1", self.app.https_port), timeout=10) for _ in range(3)]
        try:
            time.sleep(0.2)  # 让服务先接下这几条、开始等它们握手
            t0 = time.monotonic()
            st, _, _ = self.s.req("GET", "/api/config", headers=self.access, tls=True, timeout=2)
            self.assertEqual(st, 200)
            st, _, _ = self.s.req("GET", "/api/config", headers=self.access, timeout=2)
            self.assertEqual(st, 200)
            self.assertLess(time.monotonic() - t0, 2)
        finally:
            for c in silent:
                c.close()

    def test_handshake_times_out_quietly(self):
        with mock.patch.object(server, "HANDSHAKE_TIMEOUT", 0.3), contextlib.redirect_stderr(io.StringIO()) as err:
            with socket.create_connection(("127.0.0.1", self.app.https_port), timeout=5) as c:
                c.settimeout(3)
                self.assertEqual(c.recv(10), b"")  # 服务等不到握手就关了这条连接
            with socket.create_connection(("127.0.0.1", self.app.https_port), timeout=5) as c:
                c.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")  # 拿 http 敲 https 的门
                c.settimeout(3)
                try:
                    c.recv(100)
                except ConnectionError:
                    pass
        time.sleep(0.2)
        self.assertNotIn("Traceback", err.getvalue())

    def test_new_cert_used_without_restart(self):
        self.assertEqual(self.s.serial(), 1001)
        with contextlib.redirect_stdout(self.out):
            write_cert(self.tmp.name, 2002)
            bump(self.cert, self.key)
            self.assertEqual(self.s.serial(), 2002)
            st, _, _ = self.s.req("GET", "/api/config", headers=self.access, tls=True)
        self.assertEqual(st, 200)
        self.assertIn("证书换了", self.out.getvalue())

    def test_broken_new_cert_keeps_old_and_says_so_once(self):
        with contextlib.redirect_stdout(self.out):
            self.cert.write_text("这不是证书\n", "utf-8")
            bump(self.cert)
            for _ in range(3):
                self.assertEqual(self.s.serial(), 1001)
            st, _, _ = self.s.req("GET", "/api/config", headers=self.access, tls=True)
            self.assertEqual(st, 200)
            self.assertEqual(self.out.getvalue().count("新的加载不了"), 1)
            self.assertNotIn("这不是证书", self.out.getvalue())  # 不打印文件内容
            # 再换成好的：重新试，用上
            write_cert(self.tmp.name, 3003)
            bump(self.cert, self.key)
            self.assertEqual(self.s.serial(), 3003)

    def test_cors_only_for_page_and_alt(self):
        for origin in (PAGE, ALT):
            with self.subTest(origin=origin):
                st, r, _ = self.s.req("GET", "/api/config", headers={**self.access, "Origin": origin}, tls=True)
                self.assertEqual(st, 200)
                self.assertEqual(r.getheader("Access-Control-Allow-Origin"), origin)
                self.assertIn("Origin", r.getheader("Vary"))
                self.assertIn("X-Page-Key", r.getheader("Access-Control-Expose-Headers"))
                self.assertIn("X-Page-Gen", r.getheader("Access-Control-Expose-Headers"))
                self.assertIsNone(r.getheader("Access-Control-Allow-Credentials"))
                st, r, _ = self.s.req("OPTIONS", "/api/page?nb=scratch&i=0", tls=True, headers={
                    "Origin": origin, "Access-Control-Request-Method": "PUT",
                    "Access-Control-Request-Headers": "x-device, x-client, content-type"})
                self.assertIn(st, (200, 204))
                self.assertEqual(r.getheader("Access-Control-Allow-Origin"), origin)
                self.assertEqual(r.getheader("Access-Control-Max-Age"), "600")
                methods = {m.strip() for m in r.getheader("Access-Control-Allow-Methods").split(",")}
                self.assertLessEqual({"GET", "POST", "PUT"}, methods)
                allowed = {h.strip().lower() for h in r.getheader("Access-Control-Allow-Headers").split(",")}
                self.assertLessEqual({"x-device", "x-access", "x-client", "content-type"}, allowed)
                # 访问码不对的回话平板也要读得到（回到输入访问码）
                st, r, _ = self.s.req("GET", "/api/config", headers={"Origin": origin}, tls=True)
                self.assertEqual(st, 401)
                self.assertEqual(r.getheader("Access-Control-Allow-Origin"), origin)
                # 页面、静态文件（离线副本要从出门地址更新），包括回「没变」的
                st, r, _ = self.s.req("GET", "/", headers={"Origin": origin}, tls=True)
                self.assertEqual(r.getheader("Access-Control-Allow-Origin"), origin)
                st, r, _ = self.s.req("GET", "/static/app.js", headers={"Origin": origin}, tls=True)
                etag = r.getheader("ETag")
                st, r, _ = self.s.req("GET", "/static/app.js", headers={"Origin": origin, "If-None-Match": etag}, tls=True)
                self.assertEqual(st, 304)
                self.assertEqual(r.getheader("Access-Control-Allow-Origin"), origin)
        for origin in (EVIL, "null", PAGE + ".evil.example", "http://pad.example.com:8766"):
            with self.subTest(origin=origin):
                st, r, _ = self.s.req("GET", "/api/config", headers={**self.access, "Origin": origin}, tls=True)
                self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
                self.assertIsNone(r.getheader("Access-Control-Expose-Headers"))
                st, r, _ = self.s.req("OPTIONS", "/api/config", tls=True,
                                      headers={"Origin": origin, "Access-Control-Request-Method": "GET"})
                self.assertNotIn(st, (200, 204))
                self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
                self.assertIsNone(r.getheader("Access-Control-Allow-Methods"))
        # 本机管理的路径永远不回跨源的头，预检也不放行
        for path in ("/qr", "/bridge/status"):
            with self.subTest(path=path):
                st, r, _ = self.s.req("GET", path, headers={"Origin": PAGE}, tls=True)
                self.assertEqual(st, 403)
                self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
                st, r, _ = self.s.req("OPTIONS", path, headers={"Origin": PAGE, "Access-Control-Request-Method": "POST"},
                                      tls=True)
                self.assertNotIn(st, (200, 204))
                self.assertIsNone(r.getheader("Access-Control-Allow-Methods"))

    def test_offline_reset(self):
        def reset():
            return json.loads(self.s.req("GET", "/api/config", headers=self.access)[2])["away"]["reset"]
        self.assertEqual(reset(), 0)
        with contextlib.redirect_stdout(io.StringIO()):
            st, _, body = self.s.req("POST", "/bridge/offline-reset", b"{}", {"Content-Type": "application/json"})
        self.assertEqual((st, json.loads(body)["reset"]), (200, 1))
        self.assertEqual(reset(), 1)
        for h in ({"X-Forwarded-For": "203.0.113.9"}, {"Tailscale-User-Login": "someone@example.com"}):
            st, _, _ = self.s.req("POST", "/bridge/offline-reset", b"{}", {"Content-Type": "application/json", **h})
            self.assertEqual(st, 403)
        self.assertEqual(reset(), 1)
        (self.app.data / "offline_reset.txt").write_text("坏了", "utf-8")
        self.assertEqual(reset(), 0)

    def test_qr_page_shows_page_url_first(self):
        st, _, body = self.s.req("GET", "/qr")
        page = body.decode("utf-8")
        self.assertEqual(st, 200)
        url = f"{PAGE}/?k={self.app.code}"
        self.assertIn(f"<b>固定地址（HTTPS）：在家和出门都用这个</b><br><code>{url}</code>", page)
        self.assertIn("换用上面的地址后就不需要了", page)
        self.assertIn("/bridge/offline-reset", page)
        self.assertLess(page.index("固定地址（HTTPS）"), page.index("局域网地址（HTTP"))
        self.assertNotIn("平板和这台电脑要连同一个 Wi-Fi。已连上的对话", page)
        i18n = (Path(server.__file__).resolve().parent / "static" / "i18n.js").read_text("utf-8")
        for zh in ("固定地址（HTTPS）：在家和出门都用这个", "清掉平板上离线存的页",
                   "局域网地址（HTTP，平板和这台电脑要连同一个 Wi-Fi）：换用上面的地址后就不需要了",
                   "清掉平板上离线存的页？平板下次连上电脑时会清掉，再从电脑上重新下载；还没存上的字不受影响。"):
            self.assertIn(zh, page)
            self.assertIn("'" + zh + "'", i18n)  # 英文页上也有对照
        self.assertIn("已连上的对话：(.*)$/", i18n)

    def test_tablet_url_is_page_url(self):
        url = f"{PAGE}/?k={self.app.code}"
        self.assertEqual(self.app.tablet_url(), url)
        st, _, body = self.s.req("GET", "/bridge/status")
        d = json.loads(body)
        self.assertEqual((st, d["url"], d["stableUrl"]), (200, url, None))
        self.assertEqual(d["qr"], server.qr_svg(url))
        self.app.host = "0.0.0.0"
        with mock.patch.object(server, "lan_ips", return_value=["192.0.2.7"]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            server.print_tablet_urls(self.app)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[:3], ["平板浏览器打开（固定地址，在家、出门都用这一个）：", "  " + url,
                                     "平板浏览器打开（和电脑连同一个 Wi-Fi）："])
        self.assertTrue(lines[3].startswith("  http://192.0.2.7:"))

    def test_stop_stops_both(self):
        with mock.patch.object(self.s.https, "shutdown", wraps=self.s.https.shutdown) as tls_stop, \
                contextlib.redirect_stdout(io.StringIO()):
            st, _, _ = self.s.req("POST", "/bridge/stop", b"{}", {"Content-Type": "application/json"})
            self.assertEqual(st, 200)
            for _ in range(50):
                if tls_stop.called:
                    break
                time.sleep(0.05)
        self.assertTrue(tls_stop.called)


@unittest.skipUnless(x509, "没装 cryptography：生成不了测试证书")
class BadCertTest(unittest.TestCase):
    def test_unreadable_cert_keeps_http(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "cert.pem").write_text("不是证书", "utf-8")
            Path(tmp, "cert.key").write_text("也不是私钥", "utf-8")
            out = io.StringIO()
            for files in (("cert.pem", "cert.key"), ("没有这个.pem", "cert.key")):
                with self.subTest(files=files), contextlib.redirect_stdout(out):
                    app = app_with(tmp, {"tls_cert": files[0], "tls_key": files[1], "https_port": 0, "page_url": PAGE})
                    s = Servers(app)
                    try:
                        self.assertIsNone(s.https)
                        self.assertIsNone(app.away_info())
                        st, _, body = s.req("GET", "/api/config", headers={"X-Access": app.code})
                        self.assertEqual(st, 200)
                        self.assertNotIn("away", json.loads(body))
                    finally:
                        s.close()
            self.assertIn("这次不开 HTTPS", out.getvalue())
            self.assertNotIn("不是证书", out.getvalue())

    def test_only_one_of_cert_and_key(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as out:
            app = app_with(tmp, {"tls_cert": "cert.pem", "page_url": PAGE})
            self.assertIsNone(server.start_https(app))
        self.assertIn("要一起写", out.getvalue())


if __name__ == "__main__":
    unittest.main()
