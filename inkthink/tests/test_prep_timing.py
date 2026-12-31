"""交页的分段计时（2026-12-15 第 1 段，服务这一侧）：只加量数，不改行为。

preptime.py 的几样（TimedLock、lap、bind）单独测；经 HTTP 交页、几页一起交、快照各看 data/metrics/prep.jsonl 多出来的那一行；
等渲染锁（FITZ_LOCK）、等 send_lock 的时长记得上；计时写不进去时交页照旧；rounds.jsonl 不变；平板发来的两段（/api/prep-time）
只收合规的；第一次看得见的写回记一行。交给 AI 的消息、交稿记录改没改，由 test_prep_golden 的金样管。
"""
import contextlib
import functools
import io
import json
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上

import pymupdf as fitz  # noqa: E402

import pages  # noqa: E402
import preptime  # noqa: E402
import relations  # noqa: E402
import server  # noqa: E402
from test_prep_golden import T0, Rig, payload, three_groups, word  # noqa: E402

HOLD_S = 0.3  # 别的线程拿着锁睡多久
WAITED_MS = 250  # 等锁的那一方至少要记上这么久


def api_fake_thumb(lock, held, hold_s=HOLD_S):
    """像 /api/thumb 那样的一个请求：拿着锁干一会儿活。名字以 api_ 开头，锁被谁拿着就记成它。"""
    with lock:
        held.set()
        time.sleep(hold_s)


def hold_in_thread(target, *args):
    """在另一个线程里跑 target(…, held)，等它真拿到锁再回来；交回那个线程。"""
    held = threading.Event()
    t = threading.Thread(target=target, args=args + (held,), daemon=True)
    t.start()
    if not held.wait(5):
        raise AssertionError("另一个线程没拿到锁")
    return t


class TimedLockTest(unittest.TestCase):
    def setUp(self):
        self.lock = preptime.TimedLock(threading.RLock())
        self.addCleanup(preptime.stop)

    def free_elsewhere(self):
        """另一个线程能不能马上拿到这把锁（拿到了就放掉）。"""
        out = []

        def try_it():
            ok = self.lock.acquire(blocking=False)
            out.append(ok)
            if ok:
                self.lock.release()
        t = threading.Thread(target=try_it)
        t.start()
        t.join(5)
        return out == [True]

    def test_reentrant_and_released(self):
        with self.lock:
            with self.lock:
                self.assertTrue(self.lock.acquire())
                self.lock.release()
            self.assertFalse(self.free_elsewhere())  # 外层还拿着
        self.assertTrue(self.free_elsewhere())
        self.assertIsNone(self.lock._holder)

    def test_no_wait_records_nothing(self):
        p = preptime.start("send")
        with self.lock:
            with self.lock:
                pass
        self.assertEqual((p.fitz_waits, p.fitz_wait_ms, p.fitz_holders), (0, 0, {}))

    def test_wait_records_time_count_and_holder(self):
        p = preptime.start("send")
        t = hold_in_thread(api_fake_thumb, self.lock)
        t0 = time.perf_counter()
        with self.lock:
            waited = (time.perf_counter() - t0) * 1000
        t.join(5)
        self.assertEqual(p.fitz_waits, 1)
        self.assertGreaterEqual(p.fitz_wait_ms, WAITED_MS)
        self.assertLessEqual(p.fitz_wait_ms, waited + 1)
        self.assertEqual(list(p.fitz_holders), ["api_fake_thumb"])
        self.assertEqual(p.fitz_holders["api_fake_thumb"]["n"], 1)
        self.assertGreaterEqual(p.fitz_holders["api_fake_thumb"]["ms"], WAITED_MS)
        # 再等一次，这回拿着锁的是另一次交页（那个线程有自己的 Prep）：每种分开记次数和毫秒
        other = threading.Event()

        def api_other_send(held):
            preptime.start("send")
            try:
                with self.lock:
                    held.set()
                    other.wait(5)
            finally:
                preptime.stop()
        t = hold_in_thread(api_other_send)
        threading.Timer(.05, other.set).start()
        with self.lock:
            pass
        t.join(5)
        self.assertEqual(p.fitz_waits, 2)
        self.assertEqual(set(p.fitz_holders), {"api_fake_thumb", "别的交页"})
        self.assertEqual(p.fitz_holders["别的交页"]["n"], 1)
        self.assertGreater(p.fitz_holders["别的交页"]["ms"], 10)
        self.assertAlmostEqual(p.fitz_wait_ms, sum(v["ms"] for v in p.fitz_holders.values()), delta=.01)
        # 拿着锁的是这次交页自己放进线程池的活：记成「本次交页」
        held = threading.Event()

        def pool_job():
            with self.lock:
                held.set()
                time.sleep(.05)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(preptime.bind(pool_job, "zoom"))
            held.wait(5)
            with self.lock:
                pass
        self.assertEqual(p.fitz_holders["本次交页"]["n"], 1)
        self.assertEqual(p.fitz_waits, 3)

    def test_exception_inside_releases_and_propagates(self):
        with self.assertRaises(KeyError):
            with self.lock:
                raise KeyError("x")
        self.assertTrue(self.free_elsewhere())
        self.assertEqual(self.lock._depth, 0)

    def test_bookkeeping_errors_never_leak(self):
        """记账故意出错：锁照样拿、照样放，with 照样能用，异常不抛到外面。"""
        with mock.patch.object(preptime, "holder_name", side_effect=RuntimeError("找名字坏了")):
            for _ in range(3):
                with self.lock:
                    pass
            self.assertTrue(self.free_elsewhere())
        preptime.start("send")
        with mock.patch.object(preptime.Prep, "add_wait", side_effect=RuntimeError("记账坏了")):
            t = hold_in_thread(functools.partial(api_fake_thumb, hold_s=.05), self.lock)
            with self.lock:
                pass
            t.join(5)
        self.assertTrue(self.free_elsewhere())
        self.assertEqual(self.lock._depth, 0)

    def test_near_recursion_limit_never_keeps_the_lock(self):
        """调用栈快满时 with 这把锁（独立审查 12-16 查出）：底下那把锁拿到以后、with 进去以前抛「递归太深」，锁就一直被这个线程
        拿着，服务里所有要渲染的请求都等下去。离上限差 1 到 15 层各拿一把新锁试一次：进不去的可以抛，但事后别的线程都要拿得到。"""
        def try_at(margin):
            self.lock = preptime.TimedLock(threading.RLock())
            out = {}

            def dive(depth):
                if depth < sys.getrecursionlimit() - margin:
                    return dive(depth + 1)
                try:
                    with self.lock:
                        out["body"] = True
                except RecursionError:
                    out["raised"] = True
            depth, f = 0, sys._getframe()
            while f:
                depth, f = depth + 1, f.f_back
            try:
                dive(depth + 1)
            except RecursionError:
                pass
            out["free"] = self.free_elsewhere()
            out["depth"] = self.lock._depth
            return out
        old = sys.getrecursionlimit()
        sys.setrecursionlimit(min(old, 400))
        try:
            results = {m: try_at(m) for m in range(1, 16)}
        finally:
            sys.setrecursionlimit(old)
        self.assertEqual([m for m, r in results.items() if not r["free"] or r["depth"]], [], results)
        self.assertTrue(any(r.get("body") for r in results.values()), results)

    def test_bad_timeout_like_rlock(self):
        """acquire(True, 负数) 和 RLock 一样报 ValueError（没人拿着时也是），锁不留在手里。"""
        for lock in (threading.RLock(), self.lock):
            with self.assertRaises(ValueError):
                lock.acquire(True, -5)
        self.assertTrue(self.free_elsewhere())

    def test_release_by_other_thread_fails_like_rlock(self):
        self.lock.acquire()
        errs = []

        def bad():
            try:
                self.lock.release()
            except RuntimeError as e:
                errs.append(e)
        t = threading.Thread(target=bad)
        t.start()
        t.join(5)
        self.assertEqual(len(errs), 1)
        self.assertFalse(self.free_elsewhere())  # 还是这个线程拿着
        self.lock.release()
        self.assertTrue(self.free_elsewhere())


class LapBindTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(preptime.stop)

    def test_nothing_without_prep(self):
        self.assertIsNone(preptime.current())
        self.assertEqual(preptime.lap("load"), 0)
        preptime.sent("20261215-101010-abcd", "A", "Claude")

        def fn(x):
            return x + 1
        self.assertIs(preptime.bind(fn, "reco"), fn)
        self.assertIsNone(preptime.current())

    def test_laps_add_up_by_name(self):
        p = preptime.start("send")
        time.sleep(.02)
        preptime.lap("load")
        time.sleep(.01)
        preptime.lap("sheet")
        time.sleep(.01)
        preptime.lap("load")
        self.assertEqual(set(p.steps), {"load", "sheet"})
        self.assertGreaterEqual(p.steps["load"], 25)
        preptime.sent("20261215-101010-abcd", "A", "Claude", lap="enqueue")
        self.assertAlmostEqual(sum(p.steps.values()), p.total_ms, delta=.01)
        self.assertEqual((p.id, p.sid, p.ai), ("20261215-101010-abcd", "A", "Claude"))

    def test_bind_records_pool_and_clears_worker(self):
        p = preptime.start("send")
        seen = []

        def work(x):
            seen.append(preptime.current())
            time.sleep(.02)
            return x * 2

        def boom():
            raise ValueError("坏了")
        with ThreadPoolExecutor(max_workers=1) as pool:
            self.assertEqual(pool.submit(preptime.bind(work, "reco"), 21).result(), 42)
            self.assertIsNone(pool.submit(preptime.current).result())  # 同一个工作线程：用完清掉了
            with self.assertRaises(ValueError):
                pool.submit(preptime.bind(boom, "zoom")).result()
            self.assertIsNone(pool.submit(preptime.current).result())
        self.assertEqual(seen, [p])
        self.assertGreaterEqual(p.pool["reco"], 15)
        self.assertIn("zoom", p.pool)
        self.assertEqual(p.steps, {})

    def test_timed_clears_and_writes_only_after_sent(self):
        """装饰器：处理请求出错时清掉这个线程的 Prep、不写行、异常照旧抛出；交出去了才写一行；写的时候出错不抛到外面。"""
        written = []
        h = SimpleNamespace(app=SimpleNamespace(record_prep=written.append))

        @preptime.timed("send")
        def api_boom(h, q):
            self.assertIsNotNone(preptime.current())
            raise ValueError("坏了")

        @preptime.timed("send")
        def api_ok(h, q):
            preptime.sent("20261215-101010-abcd", "A", "Claude", lap="enqueue")
            return "回话"
        with self.assertRaises(ValueError):
            api_boom(h, {})
        self.assertIsNone(preptime.current())
        self.assertEqual(written, [])
        self.assertEqual(api_ok(h, {}), "回话")
        self.assertIsNone(preptime.current())
        self.assertEqual([(p.kind, p.id) for p in written], [("send", "20261215-101010-abcd")])
        self.assertEqual(api_ok.__name__, "api_ok")
        broken = SimpleNamespace(app=SimpleNamespace(record_prep=mock.Mock(side_effect=OSError("写不进去"))))
        self.assertEqual(api_ok(broken, {}), "回话")
        self.assertIsNone(preptime.current())

    def test_record_shape(self):
        p = preptime.start("send_all")
        preptime.lap("body")
        p.add_wait(12.345, "api_thumb")
        preptime.sent("20261215-101010-abcd", "A", "Codex", pages=2, lap="enqueue")
        row = p.record()
        self.assertEqual(row["src"], "server")
        self.assertEqual((row["id"], row["kind"], row["sid"], row["ai"], row["pages"]),
                         ("20261215-101010-abcd", "send_all", "A", "Codex", 2))
        self.assertEqual(row["fitz_holders"], {"api_thumb": {"n": 1, "ms": 12.3}})
        self.assertEqual((row["fitz_waits"], row["fitz_wait_ms"], row["send_lock_ms"]), (1, 12.3, 0.0))
        self.assertEqual(set(row["steps"]), {"body", "enqueue"})
        self.assertIsInstance(row["t"], int)
        json.dumps(row, ensure_ascii=False, allow_nan=False)

class PrepHttpTest(unittest.TestCase):
    """一份全新的服务（金样那份 Rig：临时目录、Windows 识别换成固定的假结果、对话 A 登记过、没报 ai）。"""

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.rig = Rig(stack)
        self.app = self.rig.app
        self.addCleanup(preptime.stop)

    def rows(self):
        f = self.app.data / "metrics" / "prep.jsonl"
        return [json.loads(x) for x in f.read_text("utf-8").splitlines()] if f.is_file() else []

    def row(self, sub_id, src="server", wait=3.0):
        """prep.jsonl 里这次投递的那一行。服务记的那一行在回给平板的话发出去之后才写，等一会儿。"""
        end = time.time() + wait
        while True:
            got = [r for r in self.rows() if r.get("id") == sub_id and r.get("src") == src]
            if got or time.time() > end:
                break
            time.sleep(.02)
        self.assertEqual(len(got), 1, f"prep.jsonl 里 {sub_id} 的 {src} 行：{got}")
        return got[0]

    def send_page(self, **extra):
        strokes = three_groups()
        self.rig.put_page(0, strokes)
        crop = dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500)
        return self.rig.send("/api/send", payload(strokes, crop, **extra))[0]

    def assert_adds_up(self, row):
        total = row["total_ms"]
        self.assertGreater(total, 0)
        self.assertAlmostEqual(sum(row["steps"].values()), total, delta=max(total * .05, 5), msg=row["steps"])

    def test_send_row(self):
        t0 = int(time.time() * 1000)
        sub = self.send_page()
        row = self.row(sub)
        self.assertEqual({k: row[k] for k in ("src", "kind", "sid", "ai", "pages")},
                         {"src": "server", "kind": "send", "sid": "A", "ai": "Claude", "pages": 1})
        self.assertTrue(t0 <= row["t"] <= int(time.time() * 1000))
        for step in ("body", "check", "send_lock", "target", "load", "message", "write", "enqueue"):
            self.assertIn(step, row["steps"])
        self.assert_adds_up(row)
        self.assertIn("reco", row["pool"])
        self.assertFalse({"reco", "zoom", "window", "stitch"} & set(row["steps"]))
        self.assertFalse({"zoom", "window"} & set(row["pool"]))
        self.assertEqual(row["send_lock_ms"], row["steps"]["send_lock"])
        self.assertEqual(set(row), {"id", "src", "kind", "t", "sid", "ai", "total_ms", "send_lock_ms", "fitz_wait_ms",
                                    "fitz_waits", "fitz_holders", "steps", "pool", "pages"})
        self.assertIsNone(preptime.current())

    def test_send_window_and_zoom_go_to_pool(self):
        sub = self.send_page(viewport={"clip": [60, 260, 460, 380], "s": 2})
        row = self.row(sub)
        self.assertIn("window", row["pool"])
        self.assert_adds_up(row)
        # 文档页上截图缩小（crop.scale 0.7 < 0.75）：放大图（同 test_prep_golden.test_send_zoom）
        doc = fitz.open()
        p = doc.new_page(width=595, height=842)
        p.insert_text((72, 100), "Newton's second law: F = m a", fontsize=14)
        doc.save(self.app.books / "sample.pdf")
        doc.close()
        nb = "book:sample.pdf"
        strokes = word("k", T0, 150, 300, 20, 4) + word("q", T0 + 60_000, 150, 420, 20, 3, red=True)
        self.rig.put_page(0, strokes, nb)
        crop = dict(x0=0, y0=0, x1=1380, y1=800, scale=.7, w=966, h=560)
        sub = self.rig.send("/api/send", payload(strokes, crop, nb=nb))[0]
        row = self.row(sub)
        self.assertIn("zoom", row["pool"])
        self.assertIn("reco", row["pool"])
        self.assert_adds_up(row)

    def test_send_all_row(self):
        """几页一起交（/api/send-all，两页，同 test_prep_golden.test_send_all）：kind send_all、pages 2，每页画图记进 page_image。"""
        self.rig.put_page(0, three_groups())
        self.assertEqual(self.rig.j("POST", "/api/notebook/addpage?nb=scratch", b"")[0], 200)
        self.rig.put_page(1, word("m", T0 + 200_000, 100, 120, 30, 3) + word("w", T0 + 260_000, 120, 260, 30, 2, red=True))
        sub, res = self.rig.send("/api/send-all", {"nb": "scratch", "target": "A", "only_new": False})
        self.assertEqual(res["pages"], 2)
        row = self.row(sub)
        self.assertEqual({k: row[k] for k in ("kind", "sid", "ai", "pages")}, {"kind": "send_all", "sid": "A", "ai": "Claude", "pages": 2})
        for step in ("body", "check", "target", "send_lock", "pick", "page_setup", "page_image", "message", "write", "enqueue"):
            self.assertIn(step, row["steps"])
        self.assert_adds_up(row)
        self.assertIn("reco", row["pool"])  # 有红笔的页在线程池里认字
        self.assertIsNone(preptime.current())

    def test_which_ai(self):
        self.rig.j("POST", "/bridge/hello", {"sid": "C", "label": "别家", "cwd": str(self.rig.tmp / "project"), "ai": "Codex"})
        sub = self.send_page(target="C")
        row = self.row(sub)
        self.assertEqual((row["sid"], row["ai"]), ("C", "Codex"))

    def test_unknown_ai(self):
        """没登记过的对话（author_of 只回 sid）记「不知道」；登记过、没报 ai 的是 Claude 插件。"""
        self.assertEqual(server.prep_ai(self.app, "nobody"), "不知道")
        self.assertEqual(server.prep_ai(self.app, ""), "不知道")
        self.assertEqual(server.prep_ai(self.app, "A"), "Claude")
        with mock.patch.object(self.app, "author_of", side_effect=RuntimeError("坏了")):
            self.assertEqual(server.prep_ai(self.app, "A"), "不知道")

    def test_snapshot_row(self):
        strokes = three_groups()
        self.rig.put_page(0, strokes)
        crop = dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500)
        sub, _ = self.app.save_submission(payload(strokes, crop, target=""), snapshot=True, reader="A")
        row = self.row(sub, wait=0)
        self.assertEqual({k: row[k] for k in ("kind", "sid", "ai", "pages")}, {"kind": "snapshot", "sid": "A", "ai": "Claude", "pages": 1})
        self.assertIn("load", row["steps"])
        self.assertIn("write", row["steps"])
        self.assert_adds_up(row)
        self.assertIsNone(preptime.current())
        self.assertEqual(len(self.rows()), 1)

    def test_waiting_for_render_lock(self):
        """另一个请求（api_fake_thumb）拿着渲染锁睡 0.3 秒，同时交一页：交页等了多久、锁被谁拿着都记上。
        让它在交页第一次要渲染锁（relations.blue_targets）之前刚好拿上，等的时长不跟机器快慢走。"""
        real, holders = relations.blue_targets, []

        def first_hold(*args, **kwargs):
            if not holders:
                holders.append(hold_in_thread(api_fake_thumb, pages.FITZ_LOCK))
            return real(*args, **kwargs)
        with mock.patch.object(relations, "blue_targets", side_effect=first_hold):
            sub = self.send_page()
        holders[0].join(5)
        row = self.row(sub)
        self.assertGreaterEqual(row["fitz_wait_ms"], WAITED_MS)
        self.assertGreaterEqual(row["fitz_waits"], 1)
        self.assertEqual(row["fitz_holders"]["api_fake_thumb"]["n"], 1)
        self.assertGreaterEqual(row["fitz_holders"]["api_fake_thumb"]["ms"], WAITED_MS)
        self.assert_adds_up(row)

    def test_waiting_for_send_lock(self):
        """另一个线程拿着 app.send_lock 0.3 秒（在交页走到那把锁之前刚好拿上）：记进 send_lock_ms。"""
        real, holders = self.app.page_now, []

        def first_hold(*args, **kwargs):
            if not holders:
                holders.append(hold_in_thread(api_fake_thumb, self.app.send_lock))
            return real(*args, **kwargs)
        with mock.patch.object(self.app, "page_now", side_effect=first_hold):
            sub = self.send_page()
        holders[0].join(5)
        row = self.row(sub)
        self.assertGreaterEqual(row["send_lock_ms"], WAITED_MS)
        self.assertEqual(row["steps"]["send_lock"], row["send_lock_ms"])
        self.assert_adds_up(row)

    def test_unwritable_log_does_not_break_send(self):
        """prep.jsonl 那里是个同名文件夹，写不进去：交页照旧回 200、消息照旧排进队，只打印一行。"""
        (self.app.data / "metrics" / "prep.jsonl").mkdir(parents=True)
        strokes = three_groups()
        self.rig.put_page(0, strokes)
        crop = dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            st, res = self.rig.j("POST", "/api/send", payload(strokes, crop))
            end = time.time() + 3
            while "[计时]" not in out.getvalue() and time.time() < end:
                time.sleep(.02)
        self.assertEqual(st, 200, res)
        self.assertEqual(set(res), {"id", "target", "label", "cards", "replaced"})
        sub = self.rig.j("GET", "/bridge/poll?sid=A")[1]["submission"]
        self.assertEqual(sub["id"], res["id"])
        self.assertEqual(sub["text"], (self.app.data / "submissions" / res["id"] / "message.txt").read_text("utf-8"))
        self.assertIn("[计时]", out.getvalue())

    def test_rounds_unchanged(self):
        sub = self.send_page()
        self.row(sub)  # 计时那一行另记在 prep.jsonl
        rows = [json.loads(x) for x in (self.app.data / "metrics" / "rounds.jsonl").read_text("utf-8").splitlines()]
        self.assertEqual([r["stage"] for r in rows if r["id"] == sub], ["sent"])
        for r in rows:
            self.assertEqual(set(r), {"id", "stage", "t", "sid"})
        self.assertEqual(server.App.ROUND_STAGES, ("sent", "queued", "unreachable", "dropped", "moved", "delivered",
                                                   "reading", "working", "replied", "done"))
        evs = [e for e in self.app.bridge.events if e["type"] == "progress" and e["id"] == sub]
        self.assertEqual([e["stage"] for e in evs], ["sent"])
        self.assertEqual(set(evs[0]), {"type", "seq", "id", "stage", "t"})

    def post_prep_time(self, body, auth=True):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        req = urllib.request.Request(self.rig.base + "/api/prep-time", data=data, method="POST")
        if auth:
            req.add_header("X-Access", self.app.code)
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def test_tablet_prep_time(self):
        """平板悄悄发来的两段（点「AI」→回话、点「AI」→第一笔蓝字）：合规的写一行 src: tablet，带服务收到的时刻；别的键丢掉。"""
        sub = "20261215-101010-abcd"
        t0 = int(time.time() * 1000)
        st, res = self.post_prep_time({"id": sub, "resp_ms": 1234.56, "queued": True, "hidden": False, "kind": "send",
                                       "src": "server", "total_ms": 1, "extra": "丢掉"})
        self.assertEqual((st, res), (200, {"ok": True}))
        for body in ({"id": sub, "blue": "not_open"}, {"id": sub, "blue_ms": 0, "kind": "send_all"}, {"id": sub, "blue_ms": 86_400_000}):
            self.assertEqual(self.post_prep_time(body), (200, {"ok": True}), body)
        rows = self.rows()
        self.assertTrue(all(r["src"] == "tablet" and t0 <= r["t"] <= int(time.time() * 1000) for r in rows), rows)
        self.assertEqual([{k: v for k, v in r.items() if k != "t"} for r in rows], [
            {"id": sub, "src": "tablet", "resp_ms": 1234.6, "queued": True, "hidden": False, "kind": "send"},
            {"id": sub, "src": "tablet", "blue": "not_open"},
            {"id": sub, "src": "tablet", "blue_ms": 0.0, "kind": "send_all"},
            {"id": sub, "src": "tablet", "blue_ms": 86_400_000.0}])
        bad = [{}, {"id": "x"}, {"id": 5}, {"id": sub + "0"}, {"id": " " + sub}, [sub], "x",
               {"id": sub, "resp_ms": float("nan")}, {"id": sub, "resp_ms": float("inf")}, {"id": sub, "blue_ms": float("-inf")},
               {"id": sub, "resp_ms": -1}, {"id": sub, "resp_ms": 86_400_001}, {"id": sub, "resp_ms": "12"},
               {"id": sub, "resp_ms": True}, {"id": sub, "blue_ms": None},
               {"id": sub, "blue": "open"}, {"id": sub, "blue": True}, {"id": sub, "queued": 1}, {"id": sub, "queued": "true"},
               {"id": sub, "hidden": None}, {"id": sub, "kind": "scan"}, {"id": sub, "kind": ["send"]},
               {"id": sub, "resp_ms": 10 ** 400}, {"id": sub, "blue_ms": -10 ** 400}]  # 大到转不成浮点数的整数（独立审查 12-16）：回 400，不是 500
        for body in bad:
            st, res = self.post_prep_time(body)
            self.assertEqual(st, 400, (body, res))
        self.assertEqual(self.post_prep_time(b'{"id": "%s", "resp_ms": NaN}' % sub.encode())[0], 400)
        self.assertEqual(self.post_prep_time(b"{not json")[0], 400)
        self.assertEqual(self.post_prep_time({"id": sub, "resp_ms": 5}, auth=False)[0], 401)
        self.assertEqual(len(self.rows()), 4)

    def test_first_visible_reply(self):
        """写回里第一次有平板纸上看得见的：记一行 src: shown；只交读法的不记；之后再写回看得见的不再记。replied 照旧（只交读法也记）。"""
        sub = self.send_page()
        self.row(sub)

        def reply(items):
            st, res = self.rig.j("POST", "/bridge/reply", {"sid": "A", "submission": sub, "items": items})
            self.assertEqual(st, 200, res)
        shown = lambda: [r for r in self.rows() if r["src"] == "shown"]  # noqa: E731
        reply([{"type": "read", "anchor": "g1", "text": "认k0a"}])
        self.assertEqual(shown(), [])
        t0 = int(time.time() * 1000)
        reply([{"type": "read", "anchor": "g2", "text": "认q0a"}, {"type": "note", "anchor": "g2", "text": "好"}])
        reply([{"type": "note", "anchor": "g3", "text": "再看看"}])
        rows = shown()
        self.assertEqual(len(rows), 1)
        self.assertEqual(set(rows[0]), {"id", "src", "t", "sid"})
        self.assertEqual((rows[0]["id"], rows[0]["sid"]), (sub, "A"))
        self.assertTrue(t0 <= rows[0]["t"] <= int(time.time() * 1000))
        rounds = [json.loads(x) for x in (self.app.data / "metrics" / "rounds.jsonl").read_text("utf-8").splitlines()]
        self.assertEqual([r["stage"] for r in rounds if r["id"] == sub], ["sent", "replied"])
        # 编号不对、没有看得见的：不记，也不报错
        self.app.prep_shown("not-an-id", "A", [{"type": "note"}])
        self.app.prep_shown("20261215-101010-abcd", "A", [{"type": "read"}])
        self.app.prep_shown("20261215-101010-abcd", "A", None)
        self.assertEqual(len(shown()), 1)


if __name__ == "__main__":
    unittest.main()
