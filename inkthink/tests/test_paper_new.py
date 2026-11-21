"""按纸记新笔迹：用临时服务交页，核对实际投递的消息和每页的读法清单。"""
import json
import re
import unittest
from pathlib import Path

from tests import test_server as ts


T0 = 1_700_000_000_000


class PaperNewTest(unittest.TestCase):
    tearDown = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j
    put_page = ts.HttpTest.put_page

    def setUp(self):
        ts.HttpTest.setUp(self)
        for sid in ("A", "B"):
            self.post("/bridge/hello", {"sid": sid, "label": sid, "cwd": str(Path(self.tmp.name) / sid)})
        self.post("/api/notebook/addpage?nb=scratch", b"")
        self.old = ts.stroke("old", T0, 100, 100)
        self.new = ts.stroke("new", T0 + 60_000, 400, 400)
        for i in (0, 1):
            self.put_page(i, [self.old])

    def post(self, path, body):
        status, result = self.j("POST", path, body)
        self.assertEqual(status, 200, result)
        return result

    def send_page(self, sid, i):
        page = json.loads(self.app.load_page("scratch", i))
        groups = ts.pages.compute_groups(page["strokes"])
        for g in groups:
            g["inSel"] = True
        body = dict(ts.send_payload(target=sid, page=i), groups=groups)
        sub = self.post("/api/send", body)
        self.assertTrue(self.post("/bridge/ack", {"sid": sid, "id": sub["id"]})["ok"])

    def seen_pair_then_new_stroke(self):
        for i in (0, 1):
            self.send_page("A", i)
        self.put_page(1, [self.old, self.new])

    def send_all(self, sid, only_new=True):
        res = self.post("/api/send-all", {"nb": "scratch", "target": sid, "only_new": only_new})
        status, polled = self.j("GET", f"/bridge/poll?sid={sid}")
        self.assertEqual(status, 200)
        sub = polled["submission"]
        self.assertEqual(sub["id"], res["id"])
        meta = self.app.load_submission(sub["id"])
        self.assertEqual(len(meta["pages"]), res["pages"])
        return sub["text"], meta

    def test_only_second_page_is_new_for_both(self):
        self.seen_pair_then_new_stroke()
        for sid in ("A", "B"):
            with self.subTest(sid=sid):
                self.assertEqual(self.app.new_pages("scratch", sid), [1])

    def test_send_all_stars_only_the_new_group(self):
        self.seen_pair_then_new_stroke()
        text, meta = self.send_all("B")
        self.assertEqual(set(meta["pages"]), {"2"})
        self.assertEqual(re.findall(r"^── 第 (\d+) 页", text, re.M), ["2"])
        self.assertIn("这一页你第一次看，别的对话看过一部分：★ 是那之后新写或擦改的，先看这些；其余是纸上已有的内容，不用重新回答。", text)
        self.assertRegex(text, r"(?m)^ +g1｜")
        self.assertEqual(re.findall(r"^★ (g\d+)｜", text, re.M), ["g2"])

    def test_unseen_pages_are_all_new(self):
        self.assertEqual(self.app.new_pages("scratch", "B"), [0, 1])
        text, meta = self.send_all("B")
        self.assertEqual(set(meta["pages"]), {"1", "2"})
        for section in text.split("── 第 ")[1:]:
            self.assertIn("这一页你第一次看，全部笔迹都算新写的。", section)
            self.assertRegex(section, r"(?m)^★ g1｜")
        self.assertEqual(text.count("── 第 "), 2)

    def test_own_stamp_takes_priority(self):
        self.send_page("A", 0)
        self.send_page("B", 0)
        self.put_page(0, [self.old, self.new])
        self.send_page("A", 0)
        self.assertEqual(self.app.new_pages("scratch", "A"), [1])
        self.assertEqual(self.app.new_pages("scratch", "B"), [0, 1])
        # 第三个读者也按页取最大值：B 的记录排在 A 后面，但时刻更早。
        self.assertEqual(self.app.new_pages("scratch", "C"), [1])
        text = self.post("/bridge/scan", {"sid": "B", "pages": [1]})["text"]
        self.assertNotIn("第一次看", text)
        self.assertEqual(re.findall(r"^★ (g\d+)｜", text, re.M), ["g2"])

    def test_legacy_stamp_before_first_send(self):
        keys = [self.app.page_key("scratch", i) for i in (0, 1)]
        f = self.app._seen_file("scratch")
        old = dict.fromkeys(keys, T0 + 1000)
        f.write_text(json.dumps(old), encoding="utf-8")
        self.put_page(1, [self.old, self.new])
        self.assertEqual(self.app.new_pages("scratch", "B"), [1])
        self.assertEqual(json.loads(f.read_text("utf-8")), old)
        text, _ = self.send_all("B")
        self.assertIn("这一页你第一次看，别的对话看过一部分", text)
        self.assertEqual(re.findall(r"^★ (g\d+)｜", text, re.M), ["g2"])
        by = json.loads(f.read_text("utf-8"))["by"]
        self.assertEqual(set(by), {"B"})
        self.assertEqual(by["B"][keys[0]], old[keys[0]])

    def test_answered_reds_and_their_authors(self):
        # 每组四笔，避开最多三笔的纯划线免交读法规则。第一组另有一笔已经擦掉。
        strokes = []
        for i in range(4):
            for j in range(4):
                strokes.append(ts.stroke(f"r{i}{j}", T0 + 10_000 * i + 300 * j,
                                         100 + j * 10, 100 + i * 160, red=True))
        strokes[-1]["faded"] = True  # 第四组的最后一笔只记着以前回答过，作者未知
        strokes.append(dict(ts.stroke("gone", T0 + 1200, 120, 100, red=True), erasedAt=T0 + 1600))
        ai = [{"id": "blue", "type": "tick", "on": ["r00", "r01", "r02", "r10", "r30", "r31", "r32"],
               "on2": ["r03"], "author": {"sid": "A"}},
              {"id": "gone-blue", "type": "tick", "on": ["r20", "r21", "r22", "r23"],
               "author": {"sid": "A"}, "dismissed": True}]
        self.put_page(0, strokes, ai=ai)
        for sid, label in (("B", "回答过：别的对话答的"), ("A", "回答过")):
            with self.subTest(sid=sid):
                text, meta = self.send_all(sid, only_new=False)
                self.assertEqual(set(meta["pages"]), {"1", "2"})
                first_page = text.split("── 第 2 页")[0]
                labels = re.findall(r"^[ ★]*(g\d+)｜.*?｜红笔（([^）]+)）", first_page, re.M)
                self.assertEqual(labels, [("g1", label), ("g2", "问题"), ("g3", "问题"), ("g4", "回答过")])
                # 首次交给 B 时四组都是新笔迹，只有仍未答完的两组欠读法。
                reds = ["g2", "g3"] if sid == "B" else []
                self.assertEqual(meta["pages"]["1"]["reds"], reds)
                loc = self.app.locate(sid, meta["id"], 1)
                self.assertEqual(self.app.reads_owed(loc, []), reds)

    def test_requested_page_with_no_new_ink(self):
        self.send_page("A", 0)
        scan = self.post("/bridge/scan", {"sid": "B", "pages": [1], "only_new": True})
        self.assertEqual(scan["pages"], 1)
        self.assertIn("── 第 1 页", scan["text"])
        self.assertIn("这一页你第一次看，别的对话看过；上面没有那之后新写的。", scan["text"])
        self.assertRegex(scan["text"], r"(?m)^ +g1｜")
        self.assertNotIn("★", scan["text"])


if __name__ == "__main__":
    unittest.main()
