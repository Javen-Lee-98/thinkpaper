"""文档在电脑上换了新版、平板还停在旧版时：删页、插页、挪页、还原、复制、存成 PDF、更正读法都办在眼前那一页上，办不到就什么都不动。

平板带的键是旧版的（pNNNN 换版后重新编号），另带 gen（取这一页时这本更新过几次），服务换成新版的键（server.tablet_op_page）。
不带 gen 的旧请求照旧。所有书都是临时目录里的三页幻灯片 A B C。

    .venv\\Scripts\\python.exe -m unittest tests.test_stale_page_ops
"""
import sys
import threading
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fitz  # noqa: E402

from test_bookrev import SLIDES  # noqa: E402
import test_revision_keys as rev  # noqa: E402

import server  # noqa: E402


class StalePageOps(rev.Base):
    """平板停在旧版 A B C、眼前是 B（p0001）；电脑上换成别的几页。"""

    def post(self, path, nb=None, **body):
        return self.rig.j("POST", "/api/" + path, dict({"nb": nb or self.nb}, **body))

    def look(self, nb=None):
        """现在每一页是什么：原文件的页写它的第一个词，空白纸写 _。"""
        nb = nb or self.app.current_nb(self.nb)
        with fitz.open(str(self.app.book_path(nb[5:]))) as doc:
            texts = [p.get_text() for p in doc]
        name = {k: SLIDES[k] for k in SLIDES}
        out = []
        for e in self.app.layout_of(nb).pages:
            if "pdf" not in e:
                out.append("_")
                continue
            t = " ".join(texts[e["pdf"]].split())
            out.append(next((k for k, v in name.items() if t and " ".join(str(v).split()).find(t[:12]) >= 0), t[:20]))
        return "".join(out)

    def refused(self, res, before):
        code, body = res
        self.assertEqual(code, 410, body)
        self.assertTrue(body.get("bookChanged"), body)
        self.assertIn("更新", body["error"])
        self.assertNotIn("没发出去", body["error"])
        self.assertEqual(self.look(), before, "说了没办成，页序就一点没动")

    # -- 删

    def test_delete_hits_the_page_in_front(self):
        self.update("XABC")
        code, body = self.post("page/delete", i=1, key="p0001", gen=0)
        self.assertEqual(code, 200, body)
        self.assertEqual(self.look(), "XAC")

    def test_delete_gone_page_does_nothing(self):
        self.update("XAC")
        self.refused(self.post("page/delete", i=1, key="p0001", gen=0), "XAC")

    def test_delete_after_two_updates_and_rename(self):
        self.update("XABC")
        new = self.update("XYABC", src=self.src.with_name("renamed.pdf"))
        self.assertNotEqual(new, self.nb)
        code, body = self.post("page/delete", i=1, key="p0001", gen=0)
        self.assertEqual(code, 200, body)
        self.assertEqual(self.look(new), "XYAC")
        self.assertEqual(body["notebook"]["id"], new)

    def test_delete_by_number_only_is_refused_after_update(self):
        self.update("XABC")
        self.refused(self.post("page/delete", i=1, gen=0), "XABC")

    def test_old_requests_unchanged(self):
        """不带 gen 的旧请求、版本没变的请求，和以前一样。"""
        code, _ = self.post("page/delete", i=1, key="p0001")
        self.assertEqual((code, self.look()), (200, "AC"))
        code, _ = self.post("page/restore", key="p0001")
        self.assertEqual((code, self.look()), (200, "ABC"))
        code, _ = self.post("page/move", key="p0001", **{"from": 1, "to": 0})
        self.assertEqual((code, self.look()), (200, "BAC"))
        code, _ = self.post("page/insert", after=0, afterKey="p0001", gen=0)
        self.assertEqual((code, self.look()), (200, "B_AC"))
        code, _ = self.post("page/move", key="p0001", gen=0, **{"from": 0, "to": 3})
        self.assertEqual((code, self.look()), (200, "_ACB"))

    # -- 还原

    def test_restore_brings_back_the_deleted_one(self):
        """删了 B，之后电脑上换版，点「还原」：回来的是 B。"""
        self.ink(1)
        self.assertEqual(self.post("page/delete", i=1, key="p0001", gen=0)[0], 200)
        self.assertEqual(self.look(), "AC")
        self.update("XABC")
        before = self.look()
        self.assertEqual(before, "XAC")
        code, body = self.post("page/restore", key="p0001", gen=0)
        self.assertEqual(code, 200, body)
        self.assertEqual(self.look(), "XABC")

    def test_restore_list_carries_version(self):
        self.assertEqual(self.post("page/delete", i=1, key="p0001", gen=0)[0], 200)
        code, rows = self.rig.j("GET", "/api/page/hidden?" + urllib.parse.urlencode({"nb": self.nb}))
        self.assertEqual((code, [(r["key"], r["gen"]) for r in rows]), (200, [("p0001", 0)]))
        code, rows = self.rig.j("GET", "/api/page/hidden?nb=scratch")
        self.assertTrue(all("gen" not in r for r in rows))

    # -- 插、挪

    def test_insert_after_the_page_in_front(self):
        self.update("XABC")
        code, body = self.post("page/insert", after=1, afterKey="p0001", gen=0, orient="portrait")
        self.assertEqual(code, 200, body)
        self.assertEqual((self.look(), body["page"]), ("XAB_C", 3))

    def test_insert_after_gone_page_does_nothing(self):
        self.update("XAC")
        self.refused(self.post("page/insert", after=1, afterKey="p0001", gen=0), "XAC")

    def test_move_is_refused_after_update(self):
        """挪页的「挪到第几页」是按旧页序说的：换过版就不挪。"""
        self.update("XABC")
        self.refused(self.post("page/move", key="p0001", gen=0, **{"from": 1, "to": 0}), "XABC")

    # -- 只读的几个

    def test_pad_pdf_is_the_page_in_front(self):
        self.ink(1)
        self.update("XABC")
        seen = []
        real = self.app.page_base
        with rev.mock.patch.object(self.app, "page_base", side_effect=lambda nb, i, *a, **k: seen.append(i) or real(nb, i, *a, **k)):
            q = urllib.parse.urlencode({"nb": self.nb, "scope": "page", "i": 1, "key": "p0001", "gen": 0})
            req = urllib.request.Request(self.rig.base + "/api/pad-pdf?" + q, headers={"X-Access": self.app.code})
            with urllib.request.urlopen(req, timeout=60) as r:
                self.assertEqual(r.read(5), b"%PDF-")
        self.assertEqual(seen, [2], "存的是 B（新版第 3 页）")

    def test_read_options_survive_update_and_rename(self):
        """AI 问过的一处读法，换版（连同改名）以后平板拿旧键来要候选，照样认得是哪一组。"""
        strokes = self.ink(1)
        sub = self.post("send", **{k: v for k, v in self.req(strokes, 1, "p0001", 0).items() if k != "nb"})[1]["id"]
        red = self.red(self.meta(sub))
        ask = {"req": sub, "key": "p0001", "gen": 0, "anchor": red, "text": ""}
        want = self.post("read-options", **ask)[1]
        self.assertTrue(want["options"], want)
        self.update("XABC")
        self.assertEqual(self.post("read-options", **ask), (200, want))
        old, self.nb = self.nb, self.update("XYABC", src=self.src.with_name("renamed.pdf"))
        self.assertEqual(self.post("read-options", nb=old, **ask), (200, want))
        self.nb = self.update("XYAC", src=self.src.with_name("renamed.pdf"))
        self.assertEqual(self.post("read-options", nb=old, **ask)[1]["options"], [])

    def test_read_options_when_update_lands_in_the_middle(self):
        """正在找候选时换了版：平板的键和交稿记录的键按同一版对，不会一个按旧版、一个按新版。"""
        strokes = self.ink(1)
        sub = self.post("send", **{k: v for k, v in self.req(strokes, 1, "p0001", 0).items() if k != "nb"})[1]["id"]
        ask = {"req": sub, "key": "p0001", "gen": 0, "anchor": self.red(self.meta(sub)), "text": ""}
        want = self.post("read-options", **ask)[1]
        self.assertTrue(want["options"], want)
        load, jobs = self.app.load_submission, []

        def slow(req):
            if not jobs:
                jobs.append(threading.Thread(target=self.update, args=("XABC",)))
                jobs[0].start()
                jobs[0].join(3)
            return load(req)
        with rev.mock.patch.object(self.app, "load_submission", slow):
            self.assertEqual(self.post("read-options", **ask), (200, want))
        jobs[0].join(60)
        self.assertEqual(self.post("read-options", **ask), (200, want))

    def test_notebook_answers_from_one_version(self):
        """平板问「旧版的 B 现在在第几页」，问到一半换了版：回的页码和页序是同一版的，不会指到别的页。"""
        info, jobs = self.app.notebook_info, []

        def slow(nb):
            if not jobs:
                jobs.append(threading.Thread(target=self.update, args=("XABC",)))
                jobs[0].start()
                jobs[0].join(3)
            return info(nb)
        ask = "/api/notebook?" + urllib.parse.urlencode({"nb": self.nb, "key": "p0001", "gen": 0})
        with rev.mock.patch.object(self.app, "notebook_info", slow):
            got = self.rig.j("GET", ask)[1]
        self.assertEqual(got["at"], 1 if got["gen"] == 0 else 2, got["gen"])
        jobs[0].join(60)
        self.assertEqual([self.rig.j("GET", ask)[1][k] for k in ("gen", "at")], [1, 2])

    def test_new_errors_have_english(self):
        for zh in (server.OP_PAGE_GONE, server.OP_BOOK_CHANGED):
            js = (Path(server.__file__).parent / "static" / "i18n.js").read_text("utf-8")
            self.assertIn(f"'{zh}': '", js)


if __name__ == "__main__":
    unittest.main()
