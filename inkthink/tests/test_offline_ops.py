"""平板离线时插的页、建的本子，连上后重放（2026-12-13 第四步第一批阶段 2b）：服务这一侧的操作编号 op。

- 插页（/api/page/insert）、建本子（/api/notebook/new）带同一个 op 来两次：只办一次，第二次回的是第一次办出来的那一页、那一本
  （插页回话里多一个 key，page 是它现在是第几页）。
- 不带 op 的照旧：每来一次办一次，回话和以前一样（插页没有 key）。
- 同一个 op 两个请求同时到：也只办一次。
- op 不像平板生成的随机串（太长、带怪字符）：400，什么都不办。
- 插页失败（afterKey 那页已删）不记下：同一个 op 再来照样再试。
- 只在内存里记最近 App.OP_KEEP 个：更早的忘掉（服务重启后也记不住，这是已知限制）。

平板那一半（离线新建页、新建本子，连上后重放、换键）在浏览器测试 tests/browser/offline_new.mjs。

    .venv\\Scripts\\python.exe -m unittest tests.test_offline_ops -v
"""
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_server import make_app  # noqa: E402

import server  # noqa: E402


class OpReplayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = make_app(self.tmp.name)
        server.Handler.app = self.app
        self.httpd = server.Server(("127.0.0.1", 0), server.Handler)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.app.add_page("scratch")

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def j(self, method, path, data=None):
        raw = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(self.base + path, data=raw, method=method)
        req.add_header("X-Access", self.app.code)
        if raw is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def keys(self, nb="scratch"):
        return [p["key"] for p in self.app.notebook_info(nb)["pageInfo"]]

    def pads(self):
        return [n for n in self.app.notebooks() if n["id"].startswith("pad:")]

    def test_insert_same_op_twice_inserts_once(self):
        k0 = self.keys()
        st, a = self.j("POST", "/api/page/insert", {"nb": "scratch", "after": 0, "afterKey": k0[0], "op": "op-ins-1"})
        self.assertEqual(st, 200, a)
        self.assertEqual(a["page"], 1)
        self.assertEqual(a["key"], a["notebook"]["pageInfo"][1]["key"])
        self.assertEqual(len(self.keys()), 3)
        # 回话没等到，重放一次：不再插，回的是同一页
        st, b = self.j("POST", "/api/page/insert", {"nb": "scratch", "after": 0, "afterKey": k0[0], "op": "op-ins-1"})
        self.assertEqual(st, 200, b)
        self.assertEqual((b["key"], b["page"]), (a["key"], 1))
        self.assertEqual(len(self.keys()), 3)
        # 这当中别处在最前面插了一页：再重放一次，page 是那一页现在的页码
        self.app.insert_page("scratch", -1)
        st, c = self.j("POST", "/api/page/insert", {"nb": "scratch", "after": 0, "afterKey": k0[0], "op": "op-ins-1"})
        self.assertEqual((c["key"], c["page"]), (a["key"], 2))
        self.assertEqual(c["notebook"]["pages"], 4)
        self.assertEqual(len(self.keys()), 4)

    def test_insert_without_op_unchanged(self):
        for n in (3, 4):
            st, r = self.j("POST", "/api/page/insert", {"nb": "scratch", "after": 0})
            self.assertEqual((st, r["page"], r["notebook"]["pages"]), (200, 1, n))
            self.assertNotIn("key", r)

    def test_new_notebook_same_op_twice_creates_once(self):
        st, a = self.j("POST", "/api/notebook/new", {"title": "离线建的", "paper": "landscape", "op": "op-nb-1"})
        self.assertEqual(st, 200, a)
        self.assertEqual(len(self.pads()), 1)
        st, b = self.j("POST", "/api/notebook/new", {"title": "离线建的", "paper": "landscape", "op": "op-nb-1"})
        self.assertEqual(st, 200, b)
        self.assertEqual(b["id"], a["id"])
        self.assertEqual(b["pageInfo"][0]["key"], a["pageInfo"][0]["key"])
        self.assertEqual(b["paper"], "landscape")
        self.assertEqual(len(self.pads()), 1)
        # 另一个编号：另建一本
        st, c = self.j("POST", "/api/notebook/new", {"title": "离线建的", "op": "op-nb-2"})
        self.assertNotEqual(c["id"], a["id"])
        self.assertEqual(len(self.pads()), 2)

    def test_new_notebook_without_op_unchanged(self):
        for n in (1, 2):
            st, r = self.j("POST", "/api/notebook/new", {"title": "x"})
            self.assertEqual(st, 200)
            self.assertEqual(len(self.pads()), n)

    def test_new_notebook_in_folder_replayed(self):
        st, _ = self.j("POST", "/api/folders/new", {"name": "文件夹甲"})
        self.assertEqual(st, 200)
        fid = self.app.folder_view()["folders"][0]["id"]
        st, a = self.j("POST", "/api/notebook/new", {"title": "y", "folder": fid, "op": "op-nb-f"})
        st, b = self.j("POST", "/api/notebook/new", {"title": "y", "folder": fid, "op": "op-nb-f"})
        self.assertEqual((a["id"], a["folder"]), (b["id"], b["folder"]))
        self.assertEqual(a["folder"], fid)
        self.assertEqual(len(self.pads()), 1)

    def test_same_op_at_once(self):
        out = []

        def go():
            out.append(self.j("POST", "/api/page/insert", {"nb": "scratch", "after": 0, "op": "op-race"}))

        ths = [threading.Thread(target=go) for _ in range(4)]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
        self.assertEqual({r[1]["key"] for r in out}, {out[0][1]["key"]})
        self.assertEqual(len(self.keys()), 3)

    def test_bad_op_rejected(self):
        for op in ("x" * 65, "a b", "../x", 5):
            st, r = self.j("POST", "/api/page/insert", {"nb": "scratch", "after": 0, "op": op})
            self.assertEqual(st, 400, (op, r))
            st, r = self.j("POST", "/api/notebook/new", {"title": "z", "op": op})
            self.assertEqual(st, 400, (op, r))
        self.assertEqual(len(self.keys()), 2)
        self.assertEqual(self.pads(), [])

    def test_failed_insert_not_remembered(self):
        k = self.keys()
        self.app.delete_page("scratch", 1)
        st, r = self.j("POST", "/api/page/insert", {"nb": "scratch", "after": 1, "afterKey": k[1], "op": "op-gone"})
        self.assertEqual((st, r["error"]), (400, server.PAGE_DELETED))
        st, r = self.j("POST", "/api/page/insert", {"nb": "scratch", "after": 0, "afterKey": k[0], "op": "op-gone"})
        self.assertEqual(st, 200, r)
        self.assertEqual(len(self.keys()), 2)

    def test_only_recent_ops_kept(self):
        app = self.app
        n = [0]

        def do():
            n[0] += 1
            return {"n": n[0]}

        self.assertEqual(app.replay_op("first", do), {"n": 1})
        for k in range(app.OP_KEEP):
            app.replay_op(f"o{k}", do)
        self.assertEqual(len(app.ops_done), app.OP_KEEP)
        self.assertEqual(app.replay_op(f"o{app.OP_KEEP - 1}", do)["n"], app.OP_KEEP + 1)  # 最近的还记着
        self.assertEqual(app.replay_op("first", do)["n"], app.OP_KEEP + 2)  # 最早的那个忘了：又办了一次


if __name__ == "__main__":
    unittest.main()
