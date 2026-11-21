"""取页、长轮询和交页时两路认字的回归测试。"""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_server as ts
import server


class WaitTest(unittest.TestCase):
    def setUp(self):
        self.b = server.Bridge()
        for sid in ("a", "b"):
            self.b.hello(sid, sid, "")

    def while_waiting(self, action, take):
        # 等到取页线程真要挂起再改队列，能检出漏掉 notify、靠一秒超时才醒的情况。
        waiting = threading.Event()
        wait = self.b.cond.wait

        def observed(timeout):
            waiting.set()
            return wait(timeout)

        def change():
            if waiting.wait(2):
                action()

        worker = threading.Thread(target=change)
        with mock.patch.object(self.b.cond, "wait", side_effect=observed):
            worker.start()
            start = time.monotonic()
            try:
                result = take()
                self.assertLess(time.monotonic() - start, 0.85)
            finally:
                worker.join(3)
        self.assertTrue(waiting.is_set())
        return result

    def test_enqueue_wakes_waiter_for_second_session(self):
        got = self.while_waiting(lambda: self.b.enqueue("b", "page"),
                                 lambda: self.b.poll_queues(["a", "b"], wait=3))
        self.assertEqual(got, ("b", "page", []))

    def test_move_wakes_new_recipient(self):
        self.b.enqueue("a", "page")
        got = self.while_waiting(lambda: self.b.move("a", "page", "b"),
                                 lambda: self.b.wait_pop("b", wait=3))
        self.assertEqual(got, "page")

    def test_bye_wakes_waiter(self):
        got = self.while_waiting(lambda: self.b.bye("a"),
                                 lambda: self.b.poll_queues(["a", "b"], wait=3))
        self.assertEqual(got, (None, None, ["a"]))

    def test_empty_timeout(self):
        start = time.monotonic()
        self.assertIsNone(self.b.wait_pop("a", wait=0.08))
        self.assertGreaterEqual(time.monotonic() - start, 0.075)

    def test_wait_cap_and_seen_for_all_sessions(self):
        elapsed = 0

        def wake(timeout):
            nonlocal elapsed
            self.assertGreater(timeout, 0)
            self.assertLessEqual(timeout, 1)
            self.assertEqual([self.b.sessions[s]["seen"] for s in ("a", "b")], [100 + elapsed] * 2)
            elapsed += timeout
            self.assertLessEqual(elapsed, 10)

        with mock.patch.object(server.time, "monotonic", side_effect=lambda: elapsed), \
             mock.patch.object(server.time, "time", side_effect=lambda: 100 + elapsed), \
             mock.patch.object(self.b.cond, "wait", side_effect=wake):
            self.assertEqual(self.b.poll_queues(["a", "b"], wait=100), (None, None, []))
        self.assertEqual(elapsed, 10)
        self.assertEqual([self.b.sessions[s]["seen"] for s in ("a", "b")], [110, 110])

    def test_lease_removal_and_persist_match_pop(self):
        for method in ("pop", "wait_pop"):
            with self.subTest(method=method):
                take = getattr(self.b, method)
                opts = {"wait": 0.02} if method == "wait_pop" else {}
                for sub in ("one", "two"):
                    self.b.enqueue("a", sub, page={"key": sub})
                with mock.patch.object(self.b, "persist") as persist:
                    self.assertEqual(take("a", lease=True, **opts), "one")
                    self.assertTrue(self.b.in_flight("one"))
                    self.assertEqual(self.b.queues["a"], ["one", "two"])
                    persist.assert_not_called()
                    self.assertEqual(take("a", **opts), "two")
                    self.assertNotIn("two", self.b.single_pages)
                    self.assertNotIn("two", self.b.enqueued_at)
                    persist.assert_called_once_with()
                    self.assertIsNone(take("a", **opts))
                    self.b.leases["one"] -= server.LEASE_S
                    self.assertEqual(take("a", **opts), "one")
                    self.assertFalse(self.b.leases)
                    self.assertEqual(persist.call_count, 2)


class SubmissionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = ts.make_app(tmp.name)

    def test_parallel_results_are_saved_together(self):
        both = threading.Barrier(2, timeout=3)

        def reco(nb, i, groups, **kwargs):
            both.wait()
            groups[0].update(reco=["手写"], reco_lang="zh")

        def sheet(groups, picked, path):
            both.wait()
            groups[0].update(ocr="手写", lines=2)

        with mock.patch.object(self.app, "attach_reco", side_effect=reco), \
             mock.patch.object(self.app, "attach_sheet", side_effect=sheet):
            sub, _ = self.app.save_submission(ts.send_payload())
        meta = json.loads((self.app.data / "submissions" / sub / "meta.json").read_text("utf-8"))
        group = meta["groups"][0]
        self.assertEqual((group["reco"], group["reco_lang"], group["ocr"], group["lines"]),
                         (["手写"], "zh", "手写", 2))

    def test_reco_error_reaches_submitter(self):
        error = RuntimeError("认字失败")
        with mock.patch.object(self.app, "attach_reco", side_effect=error), \
             self.assertRaises(RuntimeError) as caught:
            self.app.save_submission(ts.send_payload())
        self.assertIs(caught.exception, error)
