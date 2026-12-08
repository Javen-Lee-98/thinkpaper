"""只用临时本子。替换 Windows 算候选的部分，仍走实际的锁、分行和合认入口。"""
from copy import deepcopy
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上
import test_server as ts
from test_grouping import dot, hanzi, letter

import inksheet
import pages
import recognize
from prep_reco import PreparedRecognition


A = {"clip": [0, 0, 1000, 1000], "s": 1}
B = {"clip": [0, 400, 1000, 1400], "s": 1}


def written(strokes, vw):
    return [dict(s, vw=vw) for s in strokes]


def submitted(page):
    # 平板的 ids 和外框都包含擦掉的笔；服务端配上组以后才排除擦除的笔。
    ss = page["strokes"]
    return [dict(g, ids=[s["id"] for s in raw["strokes"]], inSel=True)
            for g, raw in zip(pages.compute_groups(ss), pages._cluster(ss))]


class PrepTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = ts.make_app(tmp.name)
        self.calls = []
        self.a = written(hanzi("a", 100, 100, 100), A)
        self.b = written(hanzi("b", 2100, 100, 400), A)
        self.new = written([letter("new", 5100, 600, 800)], B)
        self.enterContext(patch.object(recognize, "AVAILABLE", True))
        self.enterContext(patch.object(recognize, "_run", self.read))
        self.addCleanup(self.drain)

    async def read(self, groups, split_lines, joined=False):
        results = {}
        for gid, ss in groups:
            lines = list(split_lines(ss)) if split_lines else [ss]
            self.calls.append((gid, [[s["id"] for s in row] for row in lines]))
            if lines:
                results[gid] = {"text": [" ".join(s["id"] for row in lines for s in row), "备选"], "lang": "zh"}
        return results

    def save(self, strokes):
        self.app.put_page("scratch", 0, json.dumps({"strokes": strokes}))

    def drain(self):
        worker = self.app.prep_reco.worker
        if worker:
            worker.join(4)
            self.assertFalse(worker.is_alive(), "后台没有结束")

    def warm(self):
        self.save(self.a + self.b)
        self.save(self.a + self.b + self.new)
        self.drain()
        self.assertEqual([g for g, _ in self.calls], ["g2", "g1"])
        self.calls.clear()

    def test_local_book_prepares_only_departed_groups_in_priority_order(self):
        self.app.set_setting("scratch", "local", True)
        for s in self.a:
            s["c"] = "r"
        mark = written([dot("mark", 3000, 500, 400)], A)
        mixed = written([letter("mixed", 4500, 575, 800)], A)
        ss = self.a + self.b + mark + mixed + self.new
        ss.append(dict(self.new[0], id="erased", t0=6000, vw=A, erasedAt=6100))
        self.save(ss[::-1])  # 页里的数组顺序可以和实际落笔先后不同。
        self.drain()
        self.assertEqual(self.calls, [(gid, [[s["id"] for s in line] for line in inksheet.reading_lines(row)])
                                     for gid, row in [("g1", self.a), ("g2", self.b)]])
        self.assertEqual(json.loads(self.app.load_page("scratch", 0))["strokes"], ss[::-1])
        self.assertFalse(list((self.app.data / "submissions").glob("*/meta.json")))

    def test_no_new_pen_same_window_and_legacy_windows_do_not_trigger(self):
        prep = self.app.prep_reco
        with patch.object(prep, "_prepare", wraps=prep._prepare) as run:
            self.save(self.a)
            self.save(self.a)  # 停笔后又存了一次。
            self.save(self.a + written(self.new, dict(A, clip=[1, 0, 1001, 1000], s=1+1e-12)))
            self.app.put_page("scratch", 0, json.dumps(dict(strokes=self.a + self.new, view=B)))
            self.save(self.a + written([letter("old", 7000, 400, 700)], None))
            self.save(self.a + written([letter("old", 7000, 400, 700)], None) +
                      written([letter("newer", 8000, 650, 900)], B))
            self.drain()
            run.assert_not_called()
        self.assertEqual(self.calls, [])

    def test_several_new_strokes_in_one_save_still_trigger(self):
        # 换窗口后写了两笔才存一次：最新两笔都在新窗口里，前一次换窗口也要认出来（只看最新两笔会漏）。
        self.save(self.a + self.b)
        more = written([letter("new2", 5300, 600, 900)], B)
        self.save(self.a + self.b + self.new + more)
        self.drain()
        self.assertEqual(sorted(g for g, _ in self.calls), ["g1", "g2"])

    def test_send_results_are_kept_for_the_next_send(self):
        # 交稿时现认的单组和合认的串也存下来：同一页再交一次，没改过的都不用再认，结果一字不差。
        a = written([letter("left", 100, 100, 100)], A)
        b = written([letter("right", 3000, 132, 100)], A)
        page = {"strokes": a + b}
        self.save(a + b)
        self.drain()
        self.assertEqual(self.calls, [])
        first, stats = submitted(page), {}
        self.app.attach_reco("scratch", 0, first, page=page, join_limit=15, stats=stats)
        self.assertEqual(stats["live"], 2)
        self.assertIn(("g1", "g2"), [g for g, _ in self.calls])
        self.assertIn("reco_join", first[-1])
        self.calls.clear()
        again, stats = submitted(page), {}
        self.app.attach_reco("scratch", 0, again, page=page, join_limit=15, stats=stats)
        self.assertEqual(self.calls, [])
        self.assertEqual(stats, {"prepared": ["g2", "g1"], "live": 0})
        self.assertEqual(again, first)
        # 后面的代码改动拿到的读法，不能改到存着的那份。
        again[0]["reco"].append("改坏")
        third = submitted(page)
        self.app.attach_reco("scratch", 0, third, page=page, join_limit=15)
        self.assertEqual(third, first)

    def test_scale_alone_triggers_but_resave_and_erasure_do_not_requeue(self):
        scaled = written(self.new, dict(A, s=1.01))
        self.save(self.a + scaled)
        self.drain()
        self.assertEqual([g for g, _ in self.calls], ["g1"])
        with patch.object(self.app.prep_reco, "_prepare") as run:
            self.save(self.a + scaled)
            self.save(self.a + [dict(scaled[0], erasedAt=9999)])
            self.drain()
            run.assert_not_called()

    def test_single_and_multi_page_meta_and_messages(self):
        self.warm()
        page = {"strokes": self.a + self.b + self.new}
        req = dict(ts.send_payload(), groups=submitted(page), reco_prepared=["bogus"])
        sub, message = self.app.save_submission(req)
        meta = self.app.load_submission(sub)
        self.assertEqual(meta["reco_prepared"], ["g2", "g1"])
        self.assertEqual([g for g, _ in self.calls], ["g3"])
        self.assertNotIn("reco_prepared", message)
        self.calls.clear()
        self.app.add_page("scratch")
        sub, message, count = self.app.scan("scratch", [1, 2], origin="tablet")
        meta = self.app.load_submission(sub)
        self.assertEqual(count, 2)
        # 上一次交稿现认的 g3 也存下来了：这次几页一起交，三组都不用再认。
        self.assertEqual(meta["pages"]["1"]["reco_prepared"], ["g3", "g2", "g1"])
        self.assertEqual(meta["pages"]["2"]["reco_prepared"], [])
        self.assertEqual(self.calls, [])
        self.assertNotIn("reco_prepared", message)

    def test_all_hits_still_join_and_match_cold_fields_after_renumber(self):
        # 交稿可按平板给的笔 id 配组，组号既可变，也不能当内容键。
        a = written([letter("left", 100, 100, 100)], A)
        b = written([letter("right", 3000, 132, 100)], A)
        self.save(a + b + self.new)
        self.drain()
        page = {"strokes": a + b}
        groups = submitted(page)
        self.assertEqual(len(groups), 2)
        for gid, g in zip(("g7", "g9"), groups):
            g["id"], g["version"] = gid, "client"
        cold = deepcopy(groups)
        self.calls.clear()
        stats = {}
        self.assertEqual(self.app.attach_reco("scratch", 0, groups, page=page, join_limit=15, stats=stats), 1)
        self.assertEqual(stats, {"prepared": ["g9", "g7"], "live": 0})
        self.assertEqual([g for g, _ in self.calls], [("g7", "g9")])
        self.assertIn("reco_join", groups[-1])
        with patch.object(self.app, "prep_reco", PreparedRecognition()):
            self.app.attach_reco("scratch", 0, cold, page=page, join_limit=15)
        self.assertEqual(groups, cold)

    def test_added_erased_moved_pressure_and_id_miss(self):
        self.warm()
        for change in ("add", "erase", "move", "pressure", "id"):
            with self.subTest(change=change):
                row = deepcopy(self.a)
                if change == "add":
                    row.append(dot("extra", 800, 115, 115))
                elif change == "erase":
                    row[1]["erasedAt"] = 800
                elif change == "move":
                    for s in row:
                        for pt in s["pts"]:
                            pt[0] += 0.01
                elif change == "pressure":
                    row[1]["pts"][-1][2] += 0.001
                else:
                    row[-1]["id"] += "x"
                page = {"strokes": row + self.b}
                groups, stats = submitted(page), {}
                self.calls.clear()
                self.app.attach_reco("scratch", 0, groups, page=page, stats=stats)
                self.assertEqual(stats, {"prepared": ["g2"], "live": 1})
                self.assertEqual([g for g, _ in self.calls], ["g1"])

    def test_oldest_result_evicted_and_failed_group_retried_at_send(self):
        self.app.prep_reco = PreparedRecognition(capacity=1)
        self.warm()
        page = {"strokes": self.a + self.b}
        stats = {}
        self.app.attach_reco("scratch", 0, submitted(page), page=page, stats=stats)
        self.assertEqual(stats, {"prepared": ["g1"], "live": 1})
        self.assertEqual([g for g, _ in self.calls], ["g2"])
        self.app.prep_reco = PreparedRecognition()
        self.calls.clear()
        with patch.object(recognize, "recognize_lang", side_effect=RuntimeError("failed")) as failed:
            self.save(self.a + self.b)
            self.save(self.a + self.b + self.new)
            self.drain()
            self.assertEqual(failed.call_count, 2)
        self.app.attach_reco("scratch", 0, submitted(page), page=page, stats=stats)
        self.assertEqual(stats, {"prepared": [], "live": 2})
        self.assertEqual([g for g, _ in self.calls], ["g2", "g1"])

    def test_hits_share_the_original_budget_with_live_groups(self):
        self.warm()
        prep = self.app.prep_reco
        stats = {}
        first = [ts.stroke(str(k), k, 10, 10, n=15) for k in range(3)]
        with patch.object(recognize, "MAX_GROUPS", 2):
            got = prep.recognize([("bars", first), ("a", self.a), ("new", self.new), ("b", self.b)], [], stats)
        self.assertEqual(set(got), {"a", "new"})
        self.assertEqual(stats, {"prepared": ["a"], "live": 1})
        self.assertEqual([g for g, _ in self.calls], ["new"])

    def test_foreground_waits_only_for_one_group_and_cancels_queued_windows(self):
        started, release, waiting = threading.Event(), threading.Event(), threading.Event()
        bg, errors = [], []
        prep = self.app.prep_reco

        async def slow(groups, split_lines, joined=False):
            if threading.current_thread() is prep.worker:
                bg.append([g for g, _ in groups])
                started.set()
                release.wait(4)
            return await self.read(groups, split_lines, joined)

        def send():
            try:
                page = {"strokes": self.new}
                self.app.attach_reco("scratch", 0, submitted(page), page=page)
            except Exception as err:
                errors.append(err)

        recognize_now = prep.recognize

        def observe(*args):
            waiting.set()
            return recognize_now(*args)

        with patch.object(recognize, "_run", slow), patch.object(prep, "recognize", observe):
            self.save(self.a + self.b + self.new)
            try:
                self.assertTrue(started.wait(2))
                self.assertTrue(recognize._lock.locked())
                self.save(self.a + self.b + self.new + written([letter("back", 9000, 120, 140)], A))
                sender = threading.Thread(target=send)
                sender.start()
                self.assertTrue(waiting.wait(2))
                self.assertTrue(sender.is_alive())
            finally:
                release.set()
            sender.join(1)
            self.assertFalse(sender.is_alive(), "放开当前一组后，交稿一秒内应能完成")
            self.drain()
        self.assertEqual(bg, [["g2"]])
        self.assertEqual(errors, [])
        self.assertEqual(len(self.calls), 2)
