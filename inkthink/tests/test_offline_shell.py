"""离线副本（Service Worker）服务这一侧（2026-12-13 第四步第一批阶段 2a）。

- /sw.js 只在「出门也能用」开着时给（http、https 两个端口都一样）；没开时 404，哪个地址都登记不上。
- 脚本里填好了版本号和要缓存的地址：页面 /，static/ 下的文件（sw.js 自己除外）；占位都换掉了。
- 版本号由 static/ 下文件的内容算出：内容变了跟着变；只是改动时间变了、内容一样，版本号不变。
- sw.js 过 static_rel_ok；公开副本要有这个文件。维护者侧另外核对导出规则。manifest 的 start_url、scope 是 /。

平板那一半（登记、离线打开、换版、退路、换地址）在浏览器测试 tests/browser/offline_*.mjs。

    .venv\\Scripts\\python.exe -m unittest tests.test_offline_shell -v
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "tools"))

from test_https import ALT, PAGE, Servers, app_with, write_cert, x509  # noqa: E402
from test_server import make_app  # noqa: E402

import server  # noqa: E402


class NotOnTest(unittest.TestCase):
    def test_no_script_when_away_is_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = Servers(make_app(tmp))
            try:
                st, _, _ = s.req("GET", "/sw.js")
                self.assertEqual(st, 404)
            finally:
                s.close()


@unittest.skipUnless(x509, "没装 cryptography：生成不了测试证书")
class ScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        write_cert(self.tmp.name, 2001)
        with contextlib.redirect_stdout(io.StringIO()):
            self.app = app_with(self.tmp.name, {"tls_cert": "cert.pem", "tls_key": "cert.key", "https_port": 0,
                                                "page_url": PAGE, "away_url": ALT})
            self.s = Servers(self.app)

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def test_script_served_from_root(self):
        for tls in (True, False):
            st, r, body = self.s.req("GET", "/sw.js", tls=tls)
            self.assertEqual(st, 200)
            self.assertTrue(r.getheader("Content-Type").startswith("application/javascript"))
            self.assertEqual(r.getheader("Cache-Control"), "no-cache")
            text = body.decode("utf-8")
            self.assertNotIn("__INK_SHELL_", text)
            version, files = server.shell_version()
            self.assertIn(f"const VERSION = {json.dumps(version)};", text)
            self.assertIn(f"const FILES = {json.dumps(files)};", text)
            self.assertEqual(files[0], "/")
            for f in ("/static/app.js", "/static/style.css", "/static/i18n.js", "/static/katex/katex.min.js",
                      "/static/fonts/xiaolai-gb2312.woff2", "/static/manifest.webmanifest"):
                self.assertIn(f, files)
            self.assertNotIn("/static/sw.js", files)
            self.assertEqual(len(version), 16)

    def test_api_still_needs_code(self):
        st, _, _ = self.s.req("GET", "/api/config", tls=True)
        self.assertEqual(st, 401)

    def test_config_tells_version(self):
        st, _, body = self.s.req("GET", "/api/config", headers={"X-Access": self.app.code}, tls=True)
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["shell"], server.shell_version()[0])

    def test_no_version_when_away_is_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = Servers(make_app(tmp))
            try:
                st, _, body = s.req("GET", "/api/config", headers={"X-Access": s.app.code})
                self.assertNotIn("shell", json.loads(body))
            finally:
                s.close()


class VersionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.static = Path(self.tmp.name) / "static"
        shutil.copytree(server.STATIC, self.static)
        p = mock.patch.object(server, "STATIC", self.static)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def bump(self, f):
        st = f.stat()
        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))

    def test_version_follows_content(self):
        v0, files0 = server.shell_version()
        css = self.static / "style.css"
        old = css.read_bytes()
        css.write_bytes(old.replace(b"--bar: 52px;", b"--bar: 53px;"))  # 大小不变，只改内容
        self.bump(css)
        v1, files1 = server.shell_version()
        self.assertNotEqual(v1, v0)
        self.assertEqual(files1, files0)
        css.write_bytes(old)  # 改回去：内容和原来一样，改动时间不一样
        self.bump(css)
        self.assertEqual(server.shell_version()[0], v0)

    def test_new_file_joins_the_list(self):
        v0, _ = server.shell_version()
        (self.static / "extra.js").write_text("// x\n", "utf-8")
        v1, files = server.shell_version()
        self.assertNotEqual(v1, v0)
        self.assertIn("/static/extra.js", files)

    def test_sw_change_changes_script(self):
        before = server.shell_script()
        sw = self.static / "sw.js"
        sw.write_text(sw.read_text("utf-8") + "// 改了\n", "utf-8")
        self.bump(sw)
        self.assertNotEqual(server.shell_script(), before)


class FilesTest(unittest.TestCase):
    def test_static_rel_ok_and_present(self):
        self.assertTrue(server.static_rel_ok("sw.js"))
        self.assertTrue((server.ROOT / "static" / "sw.js").is_file())

    @unittest.skipUnless((HERE.parent / "tools" / "make_release.py").is_file(),
                         "维护者导出工具不随公开副本分发")
    def test_release_export_policy(self):
        # 公开检出仍跑离线功能测试；只在有导出工具的工作区验证它的规则。
        import make_release
        self.assertTrue(make_release.is_public("inkthink/static/sw.js"))

    def test_manifest_start_and_scope(self):
        m = json.loads((server.ROOT / "static" / "manifest.webmanifest").read_text("utf-8"))
        self.assertEqual((m["start_url"], m["scope"], m["id"]), ("/", "/", "/"))
        self.assertNotIn("k=", m["start_url"])


if __name__ == "__main__":
    unittest.main()
