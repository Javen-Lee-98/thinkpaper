"""tests/slots.py（整台电脑共用的测试名额）：留下的旧号能拿走、别人的号不删、有人在等时让出来。
两个 run_unit.py 同时跑时加起来不超过名额，在 test_run_unit.py 里查；浏览器那边在 test_run_browser.py 里查。"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import slots  # noqa: E402


def gone_pid():
    """一个已经结束了的进程的进程号。"""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


class SlotsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "unit"

    def pool(self, size, timeout=600):
        pool = slots.Pool(self.folder, size, timeout)
        self.addCleanup(pool.release_all)
        return pool

    def plant(self, k, **fields):
        self.folder.mkdir(parents=True, exist_ok=True)
        text = json.dumps(dict(dict(pid=os.getpid(), at=time.time(), timeout=600, token="别人的"), **fields)) + "\n"
        (self.folder / f"slot-{k}").write_text(text, "utf-8")
        return text

    def sleeper(self):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        return proc.pid

    def test_acquire_release_and_limit(self):
        pool = self.pool(2)
        a, b = pool.try_acquire(), pool.try_acquire()
        self.assertEqual({a.name, b.name}, {"slot-0", "slot-1"})
        data = json.loads(a.read_text("utf-8"))
        self.assertEqual((data["pid"], data["timeout"]), (os.getpid(), 600))
        self.assertLess(abs(time.time() - data["at"]), 60)
        self.assertIsNone(pool.try_acquire())  # 两个都在用
        pool.release(a)
        self.assertFalse(a.exists())
        self.assertEqual(pool.try_acquire(), a)

    def test_held_by_live_process_is_not_taken(self):
        text = self.plant(0, pid=self.sleeper())
        pool = self.pool(1)
        self.assertIsNone(pool.try_acquire())
        self.assertTrue(pool.full_by_others)
        self.assertEqual((self.folder / "slot-0").read_text("utf-8"), text)
        self.assertIn("1 个都在用", pool.note())

    def test_left_by_dead_process_is_taken(self):
        self.plant(0, pid=gone_pid())
        pool = self.pool(1)
        path = pool.try_acquire()
        self.assertEqual(path, self.folder / "slot-0")
        self.assertEqual(json.loads(path.read_text("utf-8"))["pid"], os.getpid())
        self.assertEqual(sorted(os.listdir(self.folder)), ["slot-0"])  # 改名拿走时的中间文件没留下

    def test_too_old_is_taken_even_if_pid_alive(self):
        # 进程号还在（可能被别的进程重用了），可是号比它写的超时 + 120 秒还旧
        self.plant(0, pid=self.sleeper(), at=time.time() - 300, timeout=60)
        self.assertEqual(self.pool(1).try_acquire(), self.folder / "slot-0")

    def test_age_limit_without_timeout_uses_own(self):
        # 号里没写超时的，按这一池自己的超时算：300 秒前拿的，超时 600 的池子当还在用，超时 60 的当没人用
        self.plant(0, pid=self.sleeper(), at=time.time() - 300, timeout=None)
        self.assertIsNone(self.pool(1, timeout=600).try_acquire())
        self.assertEqual(self.pool(1, timeout=60).try_acquire(), self.folder / "slot-0")

    def test_half_written_slot(self):
        self.folder.mkdir(parents=True)
        path = self.folder / "slot-0"
        path.write_text("", "utf-8")  # 刚建、还没写进内容
        pool = self.pool(1)
        self.assertIsNone(pool.try_acquire())
        old = time.time() - 60
        os.utime(path, (old, old))
        self.assertEqual(pool.try_acquire(), path)

    def test_release_keeps_someone_elses_slot(self):
        pool = self.pool(1)
        path = pool.try_acquire()
        text = self.plant(0, pid=self.sleeper())  # 中间被别人当成旧号拿走、换成了它的
        pool.release(path)
        self.assertEqual(path.read_text("utf-8"), text, "删了别人的号")
        self.assertEqual(pool.mine, {})

    @unittest.skipUnless(os.name == "nt", "只有 Windows 上别的进程开着这个文件时删不掉")
    def test_release_while_someone_reads_it(self):
        # 放回时别的进程正好在读这个号（Python 打开文件不许别人删）：当时删不掉，下一次拿名额时先删掉，自己又拿得到
        pool = self.pool(1)
        path = pool.try_acquire()
        with open(path, "rb"):
            started = time.monotonic()
            pool.release(path)
            self.assertLess(time.monotonic() - started, 5)
        self.assertTrue(path.exists())
        self.assertEqual(pool.try_acquire(), path, "自己没删掉的号自己也拿不回来")
        pool.release(path)
        self.assertFalse(path.exists())
        # 还没等到下一次拿名额就整个放了：release_all 再删一次
        path = pool.try_acquire()
        with open(path, "rb"):
            pool.release(path)
        pool.release_all()
        self.assertFalse(path.exists())

    @unittest.skipUnless(os.name == "nt", "只有 Windows 上别的进程开着这个文件时删不掉")
    def test_release_waits_for_a_short_read(self):
        pool = self.pool(1)
        path = pool.try_acquire()
        reader = open(path, "rb")
        timer = threading.Timer(0.1, reader.close)
        timer.start()
        self.addCleanup(timer.join)
        pool.release(path)
        self.assertFalse(path.exists(), "读的人一会儿就放手了，放回时应该再试几次删掉")

    def test_yields_to_a_waiting_process(self):
        # 自己手里有 4 个，另一个进程在等：放回一个后不再拿，降到一半（2 个）以下才拿
        pool = self.pool(4)
        got = [pool.try_acquire() for _ in range(4)]
        self.assertTrue(all(got))
        waiter = self.sleeper()
        (self.folder / f"wait-{waiter}").write_text("{}", "utf-8")
        pool.release(got.pop())
        self.assertIsNone(pool.try_acquire())
        pool.release(got.pop())
        self.assertIsNone(pool.try_acquire())
        pool.release(got.pop())
        self.assertIsNotNone(pool.try_acquire())
        # 等的那个进程不在了、或者好一会儿没刷新：不再让
        os.utime(self.folder / f"wait-{waiter}", (time.time() - 60, time.time() - 60))
        self.assertIsNotNone(pool.try_acquire())

    def test_waiting_marker_and_release_all(self):
        pool = self.pool(2)
        pool.try_acquire()
        pool.set_waiting(True)
        self.assertTrue((self.folder / f"wait-{os.getpid()}").exists())
        self.assertEqual(slots.Pool(self.folder, 2, 600).other_waiters(), set())  # 自己的不算别人在等
        pool.release_all()
        self.assertEqual(os.listdir(self.folder), [])

    def test_pool_place_and_size(self):
        self.assertEqual(slots.pool_dir("unit", {"INK_TEST_SLOTS_DIR": str(self.folder)}), self.folder / "unit")
        default = slots.pool_dir("browser", {})
        self.assertEqual(default.parts[-2:], ("inkthink-test-slots", "browser"))
        self.assertEqual(default.parent.parent, Path(tempfile.gettempdir()))
        self.assertEqual(slots.pool_size({"INK_TEST_SLOTS": "3"}), 3)
        self.assertEqual(slots.pool_size({}), min(6, max(1, (os.cpu_count() or 1) // 3)))
        for bad in ("0", "-1", "x", "2.5"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                slots.pool_size({"INK_TEST_SLOTS": bad})

    def test_pid_alive(self):
        self.assertTrue(slots.pid_alive(os.getpid()))
        self.assertFalse(slots.pid_alive(gone_pid()))
        for bad in (0, -5, "12", None, True):
            self.assertFalse(slots.pid_alive(bad))


if __name__ == "__main__":
    unittest.main()
