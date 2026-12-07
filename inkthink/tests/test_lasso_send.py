"""套索只交圈中的组。临时服务走实际收发接口，收件人用本机登记的假对话。"""
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from tests import test_server as ts

import inksheet
import prompt


T0 = 1_700_000_000_000


class LassoSendTest(unittest.TestCase):
    tearDown = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j
    put_page = ts.HttpTest.put_page

    def setUp(self):
        ts.HttpTest.setUp(self)
        self.post("/bridge/hello", {"sid": "A", "label": "草稿", "cwd": str(Path(self.tmp.name) / "A")})
        # 每处写四笔，免得被当成只划了一道线而免交读法。
        self.strokes = [ts.stroke(f"r{i}{j}", T0 + i * 60_000 + j * 350, 100 + j * 10,
                                  100 + i * 200, red=True) for i in range(3) for j in range(4)]
        self.put_page(0, self.strokes)
        self.key = self.app.page_key("scratch", 0)

    def post(self, path, body):
        status, result = self.j("POST", path, body)
        self.assertEqual(status, 200, result)
        return result

    def payload(self, selected=None, **extra):
        groups = ts.pages.compute_groups(self.strokes)
        for g, (_, strokes) in zip(groups, ts.pages.group_strokes(self.strokes)):
            g.update(ids=[s["id"] for s in strokes], inSel=selected is None or g["id"] in selected)
        body = dict(ts.send_payload(target="A"), groups=groups, **extra)
        if selected is not None:
            body["only"] = True
        return body

    def submitted(self, body):
        sub = self.post("/api/send", body)
        status, poll = self.j("GET", "/bridge/poll?sid=A")
        self.assertEqual(status, 200, poll)
        self.assertEqual(poll["submission"]["id"], sub["id"])
        return poll["submission"]["text"], self.app.load_submission(sub["id"])

    def test_selection_message_and_recognition(self):
        body = self.payload({"g1", "g3"})
        body["only"] = 1
        body["groups"][0]["aside"] = True  # 服务自己判，圈中的未答红笔仍要答。
        body["groups"][2]["answered"] = True
        text, meta = self.submitted(body)
        scope = ("这次我用套索只圈出了 g1、g3 交给你：只回应这两组——问的就答，不是问题的看有没有错和漏。"
                 "页面上别的笔迹和批注是背景，只用来看上下文，不用回应；没圈的红笔这次不用答，也不用交读法。"
                 "圈中的红笔即使标着「回答过」，也是我要你再看一遍的。")
        self.assertIn(scope, text.split("先用 Read 看")[0])
        self.assertIn("★ 表示我这次用套索圈出来的", text)
        self.assertEqual(re.findall(r"^★ (g\d+)｜", text, re.M), ["g1", "g3"])
        self.assertRegex(text, r"(?m)^ +g2｜.*｜红笔（这次没圈，不用答）")
        self.assertRegex(text, r"(?m)^★ g3｜.*｜红笔（回答过）")
        self.assertIs(meta["only"], True)
        page = json.loads(self.app.load_page("scratch", 0))
        self.assertEqual([gid for gid, _ in inksheet.pick(meta["groups"], page)], ["g1", "g3"])
        self.assertEqual(self.app.locate("A", meta["id"], None)["reds"], ["g1"])

    def test_whole_page_after_selection(self):
        self.submitted(self.payload({"g1"}))
        body = self.payload()
        body["groups"][1]["aside"] = True
        text, meta = self.submitted(body)
        for phrase in ("这次我用套索", "★", "这次没圈"):
            self.assertNotIn(phrase, text)
        self.assertNotIn("only", meta)
        self.assertRegex(text, r"(?m)^g2｜.*｜红笔（问题）")

    def test_card_and_verdict_wait_for_whole_page(self):
        card = ts.card_answer(marks=[ts.card_mark("k1")])
        self.put_page(0, self.strokes, ai=[card])
        verdicts = [{"id": "s1", "ref": "v1", "verdict": "no"}]
        with mock.patch.object(self.app, "card_images", wraps=self.app.card_images) as images:
            _, meta = self.submitted(self.payload({"g2"}, cards=[{"id": "伪造"}], verdicts=verdicts))
            images.assert_not_called()
        self.assertNotIn("cards", meta)
        self.assertNotIn("verdicts", meta)
        _, whole = self.submitted(self.payload(verdicts=verdicts))
        self.assertEqual([(c["id"], c["marks"]) for c in whole["cards"]], [("w1", ["k1"])])
        self.assertEqual(whole["verdicts"], verdicts)

    def test_baseline_waits_for_all_new_groups(self):
        self.post("/api/send", self.payload({"g3"}))
        self.assertNotIn(self.key, self.app.page_baselines("scratch", "A"))
        # 另一个对话先看过前两组，本对话从那个时刻起算。
        baseline = self.payload()["groups"][1]["t1"]
        self.app.mark_seen("scratch", {self.key: baseline}, "B")
        self.post("/api/send", self.payload({"g1"}))
        self.assertEqual(self.app.page_baselines("scratch", "A")[self.key], (baseline, "other"))
        last = self.payload()["groups"][2]["t1"]
        self.post("/api/send", self.payload({"g3"}))
        self.assertEqual(self.app.page_baselines("scratch", "A")[self.key], (last, False))

    def test_unselected_erasure_keeps_own_baseline(self):
        body = self.payload({"g1"})
        last = body["groups"][-1]["t1"]
        self.app.mark_seen("scratch", {self.key: last}, "A")
        erased = body["groups"][1]
        erased.update(erased=erased["n"], erasedAt=last + 5000)
        self.post("/api/send", body)
        self.assertEqual(self.app.page_baselines("scratch", "A")[self.key], (last, False))

    def test_only_whole_pages_replace_each_other(self):
        first = self.post("/api/send", self.payload())
        selected = self.post("/api/send", self.payload({"g2"}))
        queue = self.app.bridge.queues["A"]
        self.assertEqual(selected["replaced"], 0)
        self.assertEqual(queue, [first["id"], selected["id"]])
        self.assertTrue(self.post("/bridge/ack", {"sid": "A", "id": first["id"]})["ok"])
        whole = self.post("/api/send", self.payload(only=False))
        self.assertNotIn("only", self.app.load_submission(whole["id"]))
        self.assertEqual(whole["replaced"], 0)
        self.assertEqual(queue, [selected["id"], whole["id"]])
        again = self.post("/api/send", self.payload())
        self.assertEqual(again["replaced"], 1)
        self.assertEqual(queue, [selected["id"], again["id"]])

    def test_empty_or_erased_selection_changes_nothing(self):
        pending = self.post("/api/send", self.payload())
        folder = self.app.data / "submissions"
        for erased in (False, True):
            body = self.payload({"g2"} if erased else set())
            if erased:
                g = body["groups"][1]
                g["erased"] = g["n"]
            status, error = self.j("POST", "/api/send", body)
            self.assertEqual(status, 400, error)
            self.assertEqual(error["error"], "没有选中笔迹")
            self.assertEqual({p.name for p in folder.iterdir()}, {pending["id"]})
            self.assertEqual(self.app.bridge.queues["A"], [pending["id"]])

    def test_aside_rules(self):
        groups = self.payload({"g3"})["groups"]
        groups[0]["aside"] = True
        self.assertFalse(prompt.asking(groups[0]))
        self.assertEqual(prompt.red_label(groups[0]), "｜红笔（这次没圈，不用答）")
        picked = inksheet.pick(groups, {"strokes": self.strokes})
        self.assertEqual([gid for gid, _ in picked], ["g3", "g2"])


if __name__ == "__main__":
    unittest.main()
