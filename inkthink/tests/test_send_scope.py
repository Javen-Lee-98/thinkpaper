"""点「AI」时交出去的是哪几页（2026-12-16，D：在一页上点「AI」，这一页一定在交出去的页里）。服务这一侧：
- 几页一起交（/api/send-all，平板带着眼前这一页的键 key）：眼前这一页不是空的（有没擦掉的笔迹或蓝字）就一定带上，
  即使别的对话看过、之后没新写；消息里说清它是点「AI」时眼前那一页、这次没有新写的；「另有 N 页没有新笔迹」不算它。空的不带。
- 40 页上限截掉的不是眼前这一页；回话里写实际带了哪几页（keys）、因为上限没带上的还有几页（more）。
- 请求可以带 skip_keys（不带哪几页）：服务挑页时跳过，眼前这一页除外；旧的平板不带也照旧。
- 单页交顶掉同一页上一笔还没人接的交稿：那一笔记下的「这个对话看到哪一笔为止」退回交之前的值；中间又被推过的不退。
例子是编的（几道横线）。"""
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server  # noqa: E402
import test_server as ts  # noqa: E402  （不把 HttpTest 这个名字引进来：引进来的话这个文件会把它的测试再跑一遍）

stroke, send_payload, answer_item = ts.stroke, ts.send_payload, ts.answer_item
T = 1_700_000_000_000


class SendAllScopeTest(unittest.TestCase):
    setUp = ts.HttpTest.setUp
    tearDown = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j
    put_page = ts.HttpTest.put_page

    def hello(self, sid, lang=None):
        body = {"sid": sid, "label": sid.lower(), "cwd": "E:\\" + sid.lower()}
        if lang:
            body["lang"] = lang
        self.j("POST", "/bridge/hello", body)
        self.app.bridge.tablet_seen = time.time()

    def pages(self, n):
        for _ in range(n - 1):
            self.j("POST", "/api/notebook/addpage?nb=scratch", b"")
        return [self.app.page_key("scratch", i) for i in range(n)]

    def keys_of(self, sub_id):
        return [p["key"] for p in sorted(self.app.load_submission(sub_id)["pages"].values(), key=lambda p: p["page"])]

    def take(self, sid):
        return self.j("GET", f"/bridge/poll?sid={sid}")[1]["submission"]

    def test_viewport_page_seen_by_another_session_goes_with_the_other_new_page(self):
        """VERIFY 里那段复现：A 交了第 1 页没取，第 2 页新写一笔；在第 1 页上点「AI」临时交给 B——两页都在。"""
        self.hello("A")
        self.hello("B")
        k = self.pages(2)
        self.put_page(0, [stroke("a", T, 100, 100)])
        self.j("POST", "/api/notebook/target", {"nb": "scratch", "sid": "A"})
        st, res = self.j("POST", "/api/send-all", {"nb": "scratch", "only_new": True, "key": k[0]})
        self.assertEqual((st, res["pages"]), (200, 1), res)                     # A 收到第 1 页，还没来取
        self.put_page(1, [stroke("b", T + 9000, 100, 100)])
        st, res = self.j("POST", "/api/send-all", {"nb": "scratch", "only_new": True, "key": k[0], "once": "B"})
        self.assertEqual((st, res["target"]), (200, "B"), res)
        self.assertEqual(self.keys_of(res["id"]), k)                            # 眼前的第 1 页也在
        self.assertEqual((res["pages"], res.get("keys"), res.get("more")), (2, k, 0))
        text = self.take("B")["text"]
        self.assertIn("这一页是我点「AI」时眼前的那一页。你第一次看，别的对话看过；这次没有那之后新写的。", text)
        self.assertNotIn("没有新笔迹，没附上", text)                               # 眼前这一页不算进「另有 N 页」
        # B 看过了第 1 页（按纸记）：再点一次、两页都没有新写的，照旧只带眼前这一页
        st, res = self.j("POST", "/api/send-all", {"nb": "scratch", "only_new": True, "key": k[1], "once": "B"})
        self.assertEqual((st, res.get("keys")), (200, [k[1]]), res)
        text = self.take("B")["text"]
        self.assertIn("这一页是我点「AI」时眼前的那一页，这次没有新写的。", text)
        self.assertIn("另有 1 页没有新笔迹，没附上", text)

    def test_english_line_for_the_viewport_page(self):
        self.hello("A")
        self.hello("B", lang="en")
        k = self.pages(2)
        self.put_page(0, [stroke("a", T, 100, 100)])
        self.j("POST", "/api/notebook/target", {"nb": "scratch", "sid": "A"})
        self.j("POST", "/api/send-all", {"nb": "scratch", "only_new": True, "key": k[0]})
        self.put_page(1, [stroke("b", T + 9000, 100, 100)])
        st, res = self.j("POST", "/api/send-all", {"nb": "scratch", "only_new": True, "key": k[0], "once": "B"})
        self.assertEqual((st, res.get("keys")), (200, k), res)
        text = self.take("B")["text"]
        self.assertIn("This is the page I was on when I tapped AI. It is your first look at it; another session has seen it; "
                      "nothing new has been written on it since then.", text)

    def test_empty_viewport_page_is_not_sent(self):
        """眼前这一页是空的（没写过，或写的都擦掉了）：不带，只交别的新写的页。"""
        self.hello("B")
        k = self.pages(3)
        self.put_page(1, [dict(stroke("x", T, 100, 100), erasedAt=T + 500)])
        self.put_page(2, [stroke("c", T + 9000, 100, 100)])
        for here in (k[0], k[1]):
            with self.subTest(here=here):
                st, res = self.j("POST", "/api/send-all", {"nb": "scratch", "only_new": False, "key": here, "target": "B"})
                self.assertEqual((st, res.get("keys")), (200, [k[2]]), res)

    def test_viewport_page_with_only_blue_ink_is_sent(self):
        """眼前这一页只有蓝字（没有自己写的字）也不是空的：带上。"""
        self.hello("B")
        k = self.pages(2)
        self.put_page(0, [], ai=[answer_item("w1", 1, [185, 100], text="之前的回答", q="提纲", t=T)])
        self.put_page(1, [stroke("b", T + 9000, 100, 100)])
        st, res = self.j("POST", "/api/send-all", {"nb": "scratch", "only_new": True, "key": k[0], "target": "B"})
        self.assertEqual((st, res.get("keys")), (200, k), res)
        self.assertIn("这一页是我点「AI」时眼前的那一页，这次没有新写的。", self.take("B")["text"])

    def test_cap_keeps_the_viewport_page(self):
        """41 页都新写过、眼前是第 41 页：第 41 页在，截掉的是别的页；回话说还有 1 页；给 AI 的话不说「后面」。"""
        self.hello("B")
        n = server.SCAN_MAX_PAGES + 1
        k = self.pages(n)
        for i in range(n):
            self.put_page(i, [stroke(f"s{i}", T + i, 100, 100)])
        st, res = self.j("POST", "/api/send-all", {"nb": "scratch", "only_new": True, "key": k[-1], "target": "B"})
        self.assertEqual(st, 200, res)
        self.assertEqual((res["pages"], res.get("more")), (server.SCAN_MAX_PAGES, 1))
        self.assertEqual(res.get("keys"), k[:server.SCAN_MAX_PAGES - 1] + [k[-1]])
        self.assertEqual(self.keys_of(res["id"]), res["keys"])
        text = self.take("B")["text"]
        self.assertIn(f"页数太多，第 {server.SCAN_MAX_PAGES} 页没附上（用 ink_scan 的 pages 指定页码再取）", text)
        self.assertNotIn("后面还有", text)
        # 眼前这一页本来就在前 40 页里：照旧截后面的，照旧那句话
        self.put_page(n - 1, [stroke("late", T + 99_000, 300, 300)])
        st, res = self.j("POST", "/api/send-all", {"nb": "scratch", "only_new": False, "key": k[0], "target": "B"})
        self.assertEqual((res.get("more"), res.get("keys")), (1, k[:server.SCAN_MAX_PAGES]))
        self.assertIn("页数太多，后面还有 1 页没附上（用 ink_scan 的 pages 指定页码再取）", self.take("B")["text"])

    def test_cap_line_in_english(self):
        self.hello("B", lang="en")
        with mock.patch.object(server, "SCAN_MAX_PAGES", 2):
            k = self.pages(4)
            for i in range(4):
                self.put_page(i, [stroke(f"s{i}", T + i, 100, 100)])
            st, res = self.j("POST", "/api/send-all", {"nb": "scratch", "only_new": True, "key": k[-1], "target": "B"})
            self.assertEqual((st, res.get("keys"), res.get("more")), (200, [k[0], k[3]], 2), res)
            self.assertIn("Too many pages: pages 2, 3 are not attached (fetch them by page number with the pages parameter "
                          "of ink_scan)", self.take("B")["text"])

    def test_skip_keys(self):
        """skip_keys 里的页不带，也不算进「另有 N 页」「还有 N 页」；眼前这一页在里面也照带；旧平板不带 skip_keys 照旧。"""
        self.hello("B")
        k = self.pages(3)
        for i in range(3):
            self.put_page(i, [stroke(f"s{i}", T + i, 100, 100)])
        st, res = self.j("POST", "/api/send-all", {"nb": "scratch", "only_new": True, "key": k[1], "target": "B",
                                                   "skip_keys": [k[0], k[1], "not a key", 5]})
        self.assertEqual((st, res.get("keys"), res.get("more")), (200, [k[1], k[2]], 0), res)
        text = self.take("B")["text"]
        self.assertNotIn("没附上", text)
        self.assertEqual(self.j("GET", "/api/new-pages?nb=scratch&once=B")[1]["keys"], [k[0]])   # 跳过的那页还是新写的
        st, res = self.j("POST", "/api/send-all", {"nb": "scratch", "only_new": True, "key": k[2], "target": "B"})
        self.assertEqual((st, res.get("keys")), (200, [k[0], k[2]]), res)                          # 不带 skip_keys：照旧


class ReplacedSendSeenTest(unittest.TestCase):
    """单页交顶掉同一页上一笔还没人接的交稿：那一笔记下的「看过」退回交之前的值（只在内存里记着交之前的值）。"""
    setUp = ts.HttpTest.setUp
    tearDown = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j
    put_page = ts.HttpTest.put_page

    def setUp(self):  # noqa: F811
        ts.HttpTest.setUp(self)
        for sid in ("A", "B"):
            self.j("POST", "/bridge/hello", {"sid": sid, "label": sid.lower(), "cwd": "E:\\" + sid.lower()})
        self.app.bridge.tablet_seen = time.time()
        self.j("POST", "/api/notebook/target", {"nb": "scratch", "sid": "A"})
        self.key = self.app.page_key("scratch", 0)
        self.app.mark_seen("scratch", {self.key: T}, "A")       # A 以前看到 T 为止
        self.stamp = max(max(g["t1"], g.get("erasedAt") or 0) for g in ts.groups_fixture())

    def seen(self, sid):
        return self.app.seen("scratch", sid).get(self.key)

    def test_replaced_send_rolls_back_the_seen_record(self):
        st, first = self.j("POST", "/api/send", send_payload(target="A"))
        self.assertEqual(st, 200, first)
        self.assertEqual(self.seen("A"), self.stamp)             # 交的时候就记成 A 看过了
        st, again = self.j("POST", "/api/send", dict(send_payload(target="A"), once="B"))
        self.assertEqual((st, again["replaced"], again["target"]), (200, 1, "B"), again)
        self.assertEqual(self.seen("A"), T)                      # A 没取走就被顶掉了：退回交之前的值
        self.assertEqual(self.seen("B"), self.stamp)

    def test_record_that_was_pushed_further_meanwhile_is_kept(self):
        st, first = self.j("POST", "/api/send", send_payload(target="A"))
        self.assertEqual(st, 200, first)
        self.app.mark_seen("scratch", {self.key: self.stamp + 5000}, "A")   # 中间又被别的交稿推过
        st, again = self.j("POST", "/api/send", dict(send_payload(target="A"), once="B"))
        self.assertEqual((st, again["replaced"]), (200, 1), again)
        self.assertEqual(self.seen("A"), self.stamp + 5000)

    def test_first_record_is_removed_when_there_was_none(self):
        self.app.mark_seen("scratch", {}, "A")
        by = self.app._seen_by("scratch")
        by["A"].pop(self.key)
        server.write_whole(self.app._seen_file("scratch"), server.json.dumps({"by": by}))
        st, first = self.j("POST", "/api/send", send_payload(target="A"))
        self.assertEqual((st, self.seen("A")), (200, self.stamp))
        self.j("POST", "/api/send", dict(send_payload(target="A"), once="B"))
        self.assertIsNone(self.seen("A"))                       # 交之前 A 没记过这一页：拿掉

    def test_taken_submission_is_not_rolled_back(self):
        """A 已经取走（交到对话手上、还没确认）的不算「还没被取走」：顶掉时不退。"""
        st, first = self.j("POST", "/api/send", send_payload(target="A"))
        self.assertEqual(st, 200, first)
        self.assertEqual(self.app.bridge.wait_pop("A", lease=True), first["id"])
        self.j("POST", "/api/send", dict(send_payload(target="A"), once="B"))
        self.assertEqual(self.seen("A"), self.stamp)


if __name__ == "__main__":
    unittest.main()
