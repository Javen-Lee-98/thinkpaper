"""从接口拿到平板会收到的字节，查页、颜色、回答和电脑上留下的文件。"""
import json
import sys
import unittest
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_server as ts
import pymupdf as fitz


class SaveToPadTest(unittest.TestCase):
    setUp = ts.HttpTest.setUp
    tearDown = ts.HttpTest.tearDown
    call = ts.HttpTest.call

    def url(self, **q):
        return "/api/pad-pdf?" + urlencode(dict({"nb": "scratch", "scope": "nb"}, **q))

    def pdf(self, **q):
        req = Request(self.base + self.url(**q), headers={"X-Access": self.app.code})
        with urlopen(req, timeout=20) as r:
            self.assertEqual(r.headers["Content-Type"], "application/pdf")
            self.assertEqual(r.headers["Content-Disposition"], 'attachment; filename="thinkpaper.pdf"')
            self.assertEqual(r.headers["Cache-Control"], "no-store")
            return fitz.open(stream=r.read(), filetype="pdf")

    def error(self, status, message=None, **q):
        st, _, raw = self.call("GET", self.url(**q))
        self.assertEqual(st, status)
        if message:
            self.assertEqual(json.loads(raw)["error"], message)

    def write(self, i, *strokes, ai=()):
        self.app.save_page("scratch", i, json.dumps({"v": 1, "strokes": strokes, "ai": ai}))

    def test_auth_and_arguments(self):
        self.assertEqual(self.call("GET", self.url(), auth=False)[0], 401)
        self.error(404, nb="pad:gone")
        for params in ({"scope": "all"}, {"mode": "red"}, {"scope": "page"}, {"scope": "page", "i": -1},
                       {"scope": "page", "i": "abc"}, {"scope": "page", "i": 9}, {"scope": "page", "key": "../a"}):
            with self.subTest(params=params):
                self.error(400, **params)

    def test_whole_after_filtering(self):
        self.error(400, "这本还没有写过东西的页")
        for i in range(2):
            self.app.insert_page("scratch", i)
        self.write(0, ts.stroke("red", 1, 100, 80, red=True))
        self.write(2, ts.stroke("black", 2, 100, 90))
        self.write(1, dict(ts.stroke("erased", 3, 100, 100), erasedAt=10))
        for mode, count in (("all", 2), ("noai", 2), ("ink", 1)):
            with self.pdf(mode=mode) as doc:
                self.assertEqual(len(doc), count)
        self.error(400, "这一页还没有写东西", scope="page", i=0, mode="ink")
        self.error(400, "这一页还没有写东西", scope="page", i=1)

    def test_key_after_move_and_answer_page_number(self):
        self.app.insert_page("scratch", 0)
        key = self.app.page_key("scratch", 0)
        self.write(0, ai=[ts.answer_item("a", 1, [200, 150], text="sample answer")])
        self.app.move_page("scratch", 0, 1, key)
        self.error(400, "这一页还没有写东西", scope="page", i=0)
        with self.pdf(scope="page", i=0, key=key) as doc:
            self.assertEqual(len(doc), 2)
            self.assertIn("第2页的回答", "".join(doc[1].get_text().split()))
        self.error(400, "这本还没有写过东西的页", mode="noai")
        with self.pdf() as doc:
            self.assertEqual(len(doc), 2)

    def test_mode_drawings_and_answer(self):
        answer = ts.answer_item("a", 1, [250, 140], text="sample answer", on=["r"])
        answer["spread"] = {"x": 210, "y": 210, "w": 300, "h": 60, "rows": [{"y": 0, "t": "sample answer"}]}
        self.write(0, ts.stroke("k", 1, 150, 80), ts.stroke("r", 2, 90, 100, red=True),
                   ai=[answer])
        for mode in ("all", "noai", "ink"):
            with self.subTest(mode=mode), self.pdf(scope="page", i=0, mode=mode) as doc:
                self.assertEqual(len(doc), 2 if mode == "all" else 1)
                colors = [d["color"] for d in doc[0].get_drawings() if d["color"]]
                self.assertTrue(any(max(c) < 0.3 for c in colors))
                self.assertEqual(any(r > 0.65 and g < 0.35 and b < 0.35 for r, g, b in colors), mode != "ink")
                # 摊在纸上的长回答：纸面上照样摊着（和平板上看到的一样），全文也在后面的回答页里；不带 AI 的两档纸面上没有它
                self.assertEqual("sampleanswer" in "".join(doc[0].get_text().split()), mode == "all")
                if mode == "all":
                    self.assertIn("sampleanswer", "".join(doc[1].get_text().split()))
        self.assertEqual(json.loads(self.app.load_page("scratch", 0))["ai"][0]["spread"], answer["spread"])

    def test_unmarked_pushed_page_keeps_its_image(self):
        folder = Path(self.tmp.name)
        img = folder / "board.png"
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 60), 0)
        pix.clear_with(90)
        pix.save(img)
        st, _, _ = self.call("POST", "/bridge/hello", {"sid": "S1", "label": "notes", "cwd": str(folder)})
        self.assertEqual(st, 200)
        st, _, raw = self.call("POST", "/bridge/show", {"sid": "S1", "path": str(img)})
        self.assertEqual(st, 200)
        nb = json.loads(raw)["nb"]
        with self.pdf(nb=nb, scope="page", i=0, mode="ink") as doc:
            self.assertEqual(len(doc), 1)
            self.assertTrue(doc[0].get_images())
        self.error(400, "这本还没有写过东西的页", nb=nb)

    def test_export_never_writes_notebook_cache_or_papers(self):
        self.write(0, ts.stroke("k", 1, 150, 80))
        ts.make_pdf(self.app.books / "meeting.pdf")
        papers = Path(self.tmp.name) / "papers"
        papers.mkdir()
        self.app.paper_dir = papers

        def snapshot():
            return {p: p.stat().st_mtime_ns for p in self.app.data.rglob("*") if p.is_file()}

        before = snapshot()
        with patch.object(self.app, "schedule_paper", side_effect=AssertionError("不该重写往来稿")):
            with self.pdf() as doc:
                self.assertEqual(len(doc), 1)
            # 这本书连打开都没有过，底图缓存和本子元数据都不应顺手写出来。
            with self.pdf(nb="book:meeting.pdf", scope="page", i=0) as doc:
                self.assertEqual(len(doc), 1)
                self.assertTrue(doc[0].get_images())
            self.error(400, "这本还没有写过东西的页", nb="book:meeting.pdf")
        self.assertEqual(snapshot(), before)
        self.assertEqual(list(papers.iterdir()), [])
