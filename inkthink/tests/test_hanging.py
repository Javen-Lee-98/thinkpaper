"""交出去没人接的页。用假平板、两个对话和临时数据目录走实际收发接口。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_server as ts
import test_authors as authors


class HangingTest(unittest.TestCase):
    tearDown = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j
    put_page = ts.HttpTest.put_page

    def setUp(self):
        ts.HttpTest.setUp(self)
        self.b = self.app.bridge
        for sid in ("A", "B"):
            self.hello(sid)

    def hello(self, sid):
        folder = Path(self.tmp.name) / sid
        folder.mkdir(exist_ok=True)
        self.post("/bridge/hello", {"sid": sid, "label": sid, "cwd": str(folder)})

    def post(self, path, body):
        status, result = self.j("POST", path, body)
        self.assertEqual(status, 200, result)
        return result

    def send(self, **extra):
        return self.post("/api/send", dict(ts.send_payload(target="A"), **extra))

    def poll(self, sid, lease=False):
        status, result = self.j("GET", f"/bridge/poll?sid={sid}" + ("&ack=1" if lease else ""))
        self.assertEqual(status, 200, result)
        return result.get("submission")

    def report(self, sub, stage, sid="A"):
        return self.post("/bridge/progress", {"id": sub, "stage": stage, "sid": sid})["ok"]

    def bind(self, sid):
        target = self.post("/api/notebook/target", {"nb": "scratch", "sid": sid})["target"]
        ev = [e for e in self.b.events if e["type"] == "target"][-1]
        self.assertEqual(ev["target"], target)
        return {k: v for k, v in ev.items() if k != "seq"}

    def rows(self, sub, stage):
        f = self.app.data / "metrics" / "rounds.jsonl"
        rows = map(json.loads, f.read_text("utf-8").splitlines())
        return [r["sid"] for r in rows if r["id"] == sub and r["stage"] == stage]

    def restart(self):
        self.app = ts.make_app(self.tmp.name)
        ts.server.Handler.app = self.app
        self.b = self.app.bridge

    def test_sweep_waits_for_age_and_skips_lease(self):
        sub = self.send()["id"]
        self.assertEqual(self.poll("A", lease=True)["id"], sub)
        self.b.bye("A")
        start = self.b.enqueued_at[sub]
        self.app.sweep_unreachable(start + 20)
        self.assertEqual(self.rows(sub, "unreachable"), [])
        self.b.leases.pop(sub)
        self.hello("A")
        self.b.sessions["A"]["seen"] = start + 18
        self.app.sweep_unreachable(start + 20)
        self.assertEqual(self.rows(sub, "unreachable"), [])
        self.b.bye("A")
        self.app.sweep_unreachable(start + 19.99)
        self.assertEqual(self.rows(sub, "unreachable"), [])
        self.app.sweep_unreachable(start + 20)
        self.app.sweep_unreachable(start + 25)
        self.assertEqual(self.rows(sub, "unreachable"), ["A"])
        events = [e for e in self.b.events if e["type"] == "progress" and e["id"] == sub and e["stage"] == "unreachable"]
        self.assertEqual(len(events), 1)
        self.hello("A")
        self.assertEqual(self.poll("A")["id"], sub)

    def test_restore_waits_twenty_seconds_and_remembers_single_page(self):
        sub = self.send()["id"]
        key = self.app.page_key("scratch", 0)
        self.b.enqueued_at[sub] -= 300
        self.restart()
        self.assertEqual(self.b.single_pages, {sub: {"nb": "scratch", "key": key}})
        start = self.b.enqueued_at[sub]
        self.app.sweep_unreachable(start + 19.99)
        self.assertEqual(self.rows(sub, "unreachable"), [])
        self.app.sweep_unreachable(start + 20)
        self.assertEqual(self.rows(sub, "unreachable"), ["A"])
        self.hello("A")
        new = self.send()
        self.assertEqual(new["replaced"], 1)
        self.assertEqual(self.b.queues["A"], [new["id"]])
        self.assertNotIn(sub, self.b.single_pages)

    def test_bridge_unreachable_requires_current_owner_even_after_ack(self):
        sub = self.send()["id"]
        self.assertFalse(self.report(sub, "unreachable", "B"))
        self.assertTrue(self.report(sub, "unreachable"))
        self.assertTrue(self.post("/bridge/ack", {"sid": "A", "id": sub})["ok"])
        # 新的一笔直接确认，排除「只是因为已经记过这一步」的假阳性。
        sub = self.send()["id"]
        self.assertTrue(self.post("/bridge/ack", {"sid": "A", "id": sub})["ok"])
        self.assertFalse(self.report(sub, "unreachable"))
        self.assertNotIn(sub, self.b.single_pages)
        self.assertNotIn(sub, self.b.enqueued_at)
        state = json.loads(self.b.state_file.read_text("utf-8"))
        self.assertEqual(state["single_pages"], {})

    def test_resend_replaces_across_queues_even_once(self):
        old = self.send()
        self.assertEqual(old["replaced"], 0)
        new = self.send(once="B")
        self.assertEqual(new["replaced"], 1)
        self.assertEqual(self.rows(old["id"], "dropped"), ["A"])
        self.assertFalse(any(old["id"] in q for q in self.b.queues.values()))
        self.assertIsNone(self.poll("A"))
        self.assertEqual(self.poll("B")["id"], new["id"])
        self.assertEqual(self.app.nb_target("scratch")["sid"], "A")

    def test_different_page_is_kept(self):
        self.post("/api/notebook/addpage?nb=scratch", b"")
        first = self.send()
        next_page = self.send(page=1)
        self.assertEqual(next_page["replaced"], 0)
        self.assertEqual(self.b.queues["A"], [first["id"], next_page["id"]])

    def test_resend_replaces_unconfirmed_even_after_poll(self):
        old = self.send()["id"]
        self.assertEqual(self.poll("A", lease=True)["id"], old)
        second = self.send()
        third = self.send()
        self.assertEqual([second["replaced"], third["replaced"]], [1, 1])
        self.assertEqual(self.b.queues["A"], [third["id"]])
        for sub in (old, second["id"]):
            self.assertEqual(self.rows(sub, "dropped"), ["A"])
            self.assertFalse(self.post("/bridge/ack", {"sid": "A", "id": sub})["ok"])
        self.assertEqual(self.j("GET", "/bridge/poll?sids=A&ack=1")[1]["withdrawn"], {"A": [old, second["id"]]})
        self.assertEqual(self.j("GET", "/bridge/poll?sids=B")[1]["withdrawn"], {})

    def test_resend_keeps_confirmed_and_lasso_selections(self):
        confirmed = self.send()["id"]
        self.assertTrue(self.post("/bridge/ack", {"sid": "A", "id": confirmed})["ok"])
        whole = self.send()["id"]
        self.poll("A", lease=True)
        selection = self.send(only=True)
        self.assertEqual(selection["replaced"], 0)
        self.assertEqual(self.poll("A", lease=True)["id"], selection["id"])
        newest = self.send()
        self.assertEqual(newest["replaced"], 1)
        self.assertEqual(self.b.queues["A"], [selection["id"], newest["id"]])
        self.assertEqual(self.b.recent_withdrawn(["A"]), {"A": [whole]})
        self.assertEqual(self.rows(confirmed, "dropped"), [])

    def check_protected(self, old):
        new = self.send()
        self.assertEqual(new["replaced"], 0)
        self.assertEqual(self.b.queues["A"], [old, new["id"]])
        self.assertEqual(self.rows(old, "dropped"), [])

    def test_verdict_is_kept(self):
        old = self.send(verdicts=[{"ref": "v1", "verdict": "no"}])["id"]
        self.check_protected(old)

    def test_card_is_kept(self):
        with mock.patch.object(self.app, "card_images", return_value=[{"id": "c", "n": 1, "marks": ["m"], "img": "card.png"}]):
            old = self.send()["id"]
        self.check_protected(old)

    def test_move_rebuilds_the_same_message_as_a_direct_send(self):
        note = authors.note("n1", "旧对话的蓝字", ["r1", "r2"], author=self.app.author_of("A"))
        (Path(self.tmp.name) / "B" / "CLAUDE.md").write_text("这里用 S_abc，S_abc 表示面积。", "utf-8")
        decision = {"id": "v1", "type": "suggest", "verdict": "yes"}
        self.put_page(0, authors.strokes(), ai=[note, decision])
        self.app.record_owed("earlier", "B", "scratch", [{"key": self.app.page_key("scratch", 0), "ref": "v1", "s": "s1"}])
        payload = dict(groups=authors.groups(), prev_notes=["旧对话的蓝字"], prev_ids=["n1"])
        sub = self.send(**payload)["id"]
        folder = self.app.data / "submissions" / sub
        old_text = (folder / "message.txt").read_text("utf-8")
        self.assertNotIn("不是这个对话写的", old_text)
        self.assertNotIn("S_abc", old_text)
        self.assertFalse(self.app.load_submission(sub)["owed"])
        self.assertTrue(self.report(sub, "queued"))
        self.assertTrue(self.report(sub, "unreachable"))
        event = self.bind("B")
        self.assertEqual(event["moved"], [sub])
        self.assertEqual(self.rows(sub, "moved"), ["B"])
        self.assertTrue(self.report(sub, "queued", "B"))
        self.assertTrue(self.report(sub, "unreachable", "B"))
        self.assertFalse(self.report(sub, "unreachable", "A"))
        self.assertIsNone(self.poll("A"))
        moved = self.poll("B")
        self.assertEqual(moved["id"], sub)
        self.assertIn("不是这个对话写的", moved["text"])
        self.assertIn("S_abc", moved["text"])
        self.assertEqual(self.app.load_submission(sub)["owed"], [{"sub": "earlier", "page": None, "ids": ["s1"]}])
        self.assertEqual(self.app.seen("scratch", "A"), self.app.seen("scratch", "B"))
        direct = self.send(target="B", **payload)["id"]
        self.assertEqual(moved["text"].replace(sub, "<编号>"), self.poll("B")["text"].replace(direct, "<编号>"))

    def test_move_back_clears_previous_author_and_round_marks(self):
        note = authors.note("n1", "蓝字", ["r1", "r2"], author=self.app.author_of("A"))
        self.put_page(0, authors.strokes(), ai=[note])
        sub = self.send(groups=authors.groups(), prev_notes=["蓝字"], prev_ids=["n1"])["id"]
        message = self.app.data / "submissions" / sub / "message.txt"
        original = message.read_bytes()
        self.bind("B")
        self.assertIn("answered_by", self.app.load_submission(sub)["groups"][0])
        self.bind("A")
        self.assertEqual(self.b.recent_withdrawn(["A", "B"]), {"B": [sub]})
        self.assertEqual(self.rows(sub, "moved"), ["B", "A"])
        self.assertEqual(message.read_bytes(), original)

    def test_move_skips_protected_and_local_changes(self):
        self.put_page(0, [ts.stroke("s", authors.T0, 100, 100)])
        self.post("/api/notebook/addpage?nb=scratch", b"")
        leased = self.send(page=1)["id"]
        self.poll("A", lease=True)
        verdict = self.send(verdicts=[{"ref": "v", "verdict": "no"}])["id"]
        with mock.patch.object(self.app, "card_images", return_value=[{"id": "c", "n": 1, "marks": ["m"], "img": "card.png"}]):
            card = self.send()["id"]
        scan = self.post("/api/send-all", {"nb": "scratch"})["id"]
        free = self.send()["id"]
        self.post("/api/notebook/setting", {"nb": "scratch", "key": "local", "value": True})
        self.assertEqual(self.b.queues["A"], [leased, verdict, card, scan, free])
        self.assertNotIn(scan, self.b.single_pages)
        self.post("/api/notebook/setting", {"nb": "scratch", "key": "local", "value": False})
        self.assertEqual(self.bind("B")["moved"], [free])
        self.assertEqual(self.b.queues["A"], [leased, verdict, card, scan])
        self.assertEqual(self.poll("B")["id"], free)
        self.bind("A")
        self.assertEqual(self.bind("B"), {"type": "target", "nb": "scratch", "target": self.app.nb_target("scratch")})

    def test_first_binding_and_only_new_do_not_move_pending_once(self):
        sub = self.send(once="A")["id"]
        self.assertIsNone(self.app.nb_target("scratch"))
        self.assertNotIn("moved", self.bind("B"))
        before = list(self.b.events)
        self.app.bind_target("scratch", "A", only_new=True)
        self.assertEqual(self.b.events, before)
        self.assertEqual(self.app.nb_target("scratch")["sid"], "B")
        self.assertEqual(self.b.queues["A"], [sub])

    def test_move_uses_the_page_as_sent_without_recognizing_again(self):
        note = authors.note("n1", "交页时的蓝字", ["r1"], author=self.app.author_of("A"))
        self.put_page(0, authors.strokes(), ai=[note])
        sub = self.send()["id"]
        self.put_page(0, [], ai=[])  # 后来擦掉蓝字。改发的是原来交的那张图。
        with mock.patch.object(self.app, "attach_reco", side_effect=AssertionError("改发时不应重新认字")):
            self.assertEqual(self.bind("B")["moved"], [sub])
        self.assertIn("不是这个对话写的", self.poll("B")["text"])

    def test_failed_second_write_leaves_original_files_and_queue(self):
        sub = self.send()["id"]
        d = self.app.data / "submissions" / sub
        before = [(d / name).read_bytes() for name in ("meta.json", "message.txt")]
        write = ts.server.write_whole

        def fail_record(f, text):
            if f == d / "meta.json":
                raise OSError("模拟记录写入失败")
            write(f, text)

        with mock.patch.object(ts.server, "write_whole", side_effect=fail_record):
            self.assertNotIn("moved", self.bind("B"))
        self.assertEqual(self.b.queues["A"], [sub])
        self.assertIsNone(self.poll("B"))
        self.assertEqual(self.rows(sub, "moved"), [])
        self.assertEqual([(d / name).read_bytes() for name in ("meta.json", "message.txt")], before)
