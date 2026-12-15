"""tests/run_browser.mjs 本身的跑法：同时跑几个、只跑哪几个、超时停掉整棵进程树、临时目录的锁、只扫这一次的浏览器配置目录。
测试脚本是临时写的几个小 .mjs（不起浏览器、不起服务），照 browser_lib.mjs 的结果格式直接打 JSON；用 --dir 指给 run_browser.mjs。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

NODE = shutil.which("node")
RUNNER = Path(__file__).resolve().parent / "run_browser.mjs"

PASS = """console.log(JSON.stringify({ name: 'pass', fail: [], known: [], passed: 2 }));
"""
FAIL = """console.log(JSON.stringify({ name: 'fail', fail: [{ name: '这一项不对', got: 1 }], known: [], passed: 1 }));
process.exit(1);
"""
# 卡死：起一个长睡的子进程（把进程号写到临时目录里），自己一直不退出。
# Windows 上 Node 起的子进程放在一个「父进程没了就一起停」的作业对象里，只停 node 也会带走它，查不出没按进程树停；
# 浏览器这类会脱离那个作业对象的进程才会留下。所以 Windows 上用 detached 起（不进作业对象，taskkill /T 照样找得到它）。
# 别的系统上 detached 会让它自成一组、整组停也停不到，所以不用
HANG = """import { spawn } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import { join } from 'node:path';
const c = spawn(process.execPath, ['-e', 'setTimeout(() => {}, 600000)'], { stdio: 'ignore', detached: process.platform === 'win32' });
writeFileSync(join(process.argv[2], 'hang_child.pid'), String(c.pid));
setInterval(() => {}, 1000);
"""
CRASH = """process.stderr.write('中途崩了');
process.exit(3);
"""
# 以 0 退出，可是没打出结果、或结果里有不对的：都不算过（只看退出码会当成过了）
SILENT = """process.stderr.write('什么结果都没打');
"""
ZERO_BUT_FAILED = """console.log(JSON.stringify({ name: 'zero', fail: [{ name: '其实不对' }], known: [], passed: 4 }));
"""
NOT_A_RESULT = """console.log('{ 不是 JSON');
"""
# browser_lib.mjs 没装 cryptography 时就这样：以 0 退出，结果里带 skipped
SKIPPED = """console.log(JSON.stringify({ name: 'skip', fail: [], known: [], passed: 0, skipped: '没装 cryptography' }, null, 1));
"""
# 共用名额：开始时在一个共用文件夹里建一个文件、数一数有几个，记下来，等一秒再删掉
PROBE = """import { writeFileSync, readdirSync, unlinkSync } from 'node:fs';
import { join } from 'node:path';
import { randomBytes } from 'node:crypto';
const dir = process.env.RUN_BROWSER_TEST_RUNNING;
const mine = join(dir, randomBytes(8).toString('hex'));
writeFileSync(mine, '');
writeFileSync(join(dir, randomBytes(8).toString('hex') + '.log'), readdirSync(dir).filter((n) => !n.endsWith('.log')).length + '\\n'); // 各记各的
setTimeout(() => { unlinkSync(mine); console.log(JSON.stringify({ name: 'probe', fail: [], known: [], passed: 1 })); }, 1000);
"""
# 像 browser_lib.mjs 那样：在自己的目录里记下这一次跑的记号、建一个浏览器配置目录（不删，留给 run_browser.mjs 末尾扫）
PROFILE = """import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
const root = join(process.argv[2], 'mine');
mkdirSync(join(root, 'browser'), { recursive: true });
writeFileSync(join(root, 'browser', 'Local State'), '{}');
writeFileSync(join(root, '.run'), process.env.INK_BROWSER_RUN || '');
console.log(JSON.stringify({ name: 'profile', fail: [], known: [], passed: 1 }));
"""


def pid_alive(pid):
    """这个进程号的进程还在不在。Windows 上不能用 os.kill(pid, 0)：那会把它停掉。"""
    if os.name == "nt":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k32.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_uint32()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stop_pid(pid):
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


@unittest.skipUnless(NODE, "需要 Node")
class RunBrowserTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.n = 0
        # 名额池放在这个测试自己的临时目录里：整套在跑时这里起的 run_browser.mjs 不和真在跑的浏览器测试抢名额
        self.slots = self.base / "slots"
        self.env = {k: v for k, v in os.environ.items() if k not in ("INK_BROWSER_JOBS", "INK_BROWSER_RUN")}
        self.env.update(INK_TEST_SLOTS_DIR=str(self.slots), INK_TEST_SLOTS="8")

    def scripts_dir(self, **files):
        d = self.base / f"scripts{self.n}"
        self.n += 1
        d.mkdir()
        for name, body in files.items():
            (d / f"{name}.mjs").write_text(body, "utf-8")
        return d

    def run_browser(self, scripts, *args, env=None, sp=None):
        sp = sp or self.base / f"sp{self.n}"
        self.n += 1
        full = dict(self.env, **(env or {}))
        r = subprocess.run([NODE, str(RUNNER), str(sp), "--dir", str(scripts), *args], capture_output=True,
                           encoding="utf-8", errors="replace", env=full, timeout=120)
        return r, sp

    def block(self, out, file):
        """汇总里这个测试的那一行和它下面缩进的几行"""
        lines = out.splitlines()
        for i, line in enumerate(lines):
            if re.match(rf"^(ok  |FAIL) {re.escape(file)}（", line):
                j = i + 1
                while j < len(lines) and lines[j].startswith("       "):
                    j += 1
                return lines[i:j]
        self.fail(f"汇总里没有 {file}：\n{out}")

    def test_pass_fail_hang_crash(self):
        d = self.scripts_dir(passing=PASS, failing=FAIL, hang=HANG, crash=CRASH)
        t0 = time.monotonic()
        r, sp = self.run_browser(d, "--timeout", "3", "--jobs", "2")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertLess(time.monotonic() - t0, 60)
        self.assertIn("同时跑 2 个", r.stdout)
        self.assertRegex(r.stdout, r"(?m)^1/4 个测试通过，共检查 3 项")
        self.assertTrue(self.block(r.stdout, "passing.mjs")[0].startswith("ok  "))
        failing = self.block(r.stdout, "failing.mjs")
        self.assertTrue(failing[0].startswith("FAIL"))
        self.assertIn("       不对：这一项不对", failing)
        hang = self.block(r.stdout, "hang.mjs")
        self.assertTrue(hang[0].startswith("FAIL"))
        self.assertTrue(any("超过 3 秒没跑完，已停掉" in x for x in hang), hang)
        crash = self.block(r.stdout, "crash.mjs")
        self.assertTrue(crash[0].startswith("FAIL"))
        self.assertTrue(any("没有打出结果" in x for x in crash), crash)
        # 卡死的那个起的子进程也停掉了
        pid = int((sp / "hang_child.pid").read_text("utf-8"))
        self.addCleanup(lambda: pid_alive(pid) and stop_pid(pid))
        for _ in range(50):
            if not pid_alive(pid):
                break
            time.sleep(0.1)
        self.assertFalse(pid_alive(pid), "卡死的测试起的子进程超时后还在")
        self.assertIn("中途崩了", (sp / "logs" / "crash.log").read_text("utf-8"))
        self.assertFalse((sp / "run_browser.lock").exists(), "跑完锁没删")

    def test_exit_zero_is_not_enough(self):
        d = self.scripts_dir(passing=PASS, silent=SILENT, zero=ZERO_BUT_FAILED, garbled=NOT_A_RESULT)
        r, _ = self.run_browser(d)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"(?m)^1/4 个测试通过，共检查 6 项")
        self.assertTrue(self.block(r.stdout, "passing.mjs")[0].startswith("ok  "))
        silent = self.block(r.stdout, "silent.mjs")
        self.assertTrue(silent[0].startswith("FAIL"), silent)
        self.assertIn("       没有打出结果，看日志", silent)
        zero = self.block(r.stdout, "zero.mjs")
        self.assertTrue(zero[0].startswith("FAIL"), zero)
        self.assertIn("       不对：其实不对", zero)
        self.assertTrue(self.block(r.stdout, "garbled.mjs")[0].startswith("FAIL"))
        self.assertNotIn("跳过", r.stdout)

    def test_skipped_counts_as_passed_and_is_said(self):
        d = self.scripts_dir(passing=PASS, skip=SKIPPED)
        r, _ = self.run_browser(d)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        skip = self.block(r.stdout, "skip.mjs")
        self.assertTrue(skip[0].startswith("ok  "), skip)
        self.assertIn("跳过：没装 cryptography", skip[0])
        self.assertNotIn("跳过", self.block(r.stdout, "passing.mjs")[0])
        self.assertRegex(r.stdout, r"(?m)^其中 1 个跳过\n2/2 个测试通过，共检查 2 项")

    def test_two_runs_share_the_slots(self):
        # 两个 run_browser.mjs 同时跑、共用一个只有 2 个名额的池子，各自 --jobs 2：同一时刻在跑的加起来不超过 2，两次都全过
        running = self.base / "running"
        running.mkdir()
        env = dict(self.env, INK_TEST_SLOTS="2", RUN_BROWSER_TEST_RUNNING=str(running))
        procs = []
        for k in range(2):
            d = self.scripts_dir(**{f"probe{i}": PROBE for i in range(4)})
            procs.append(subprocess.Popen([NODE, str(RUNNER), str(self.base / f"two{k}"), "--dir", str(d), "--jobs", "2"],
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
                                          errors="replace", env=env))
        outs = []
        for proc in procs:
            try:
                out, _ = proc.communicate(timeout=120)
            finally:
                if proc.poll() is None:
                    proc.kill()
            outs.append(out)
            self.assertEqual(proc.returncode, 0, out)
            self.assertRegex(out, r"(?m)^4/4 个测试通过")
            self.assertIn(f"名额池在 {self.slots / 'browser'}，共 2 个", out)
        counts = [int(p.read_text("utf-8")) for p in running.glob("*.log")]
        self.assertEqual(len(counts), 8, counts)
        self.assertLessEqual(max(counts), 2, f"同时在跑的超过了名额：{counts}")
        self.assertTrue(any("等一会儿" in out for out in outs), outs)
        self.assertEqual(os.listdir(self.slots / "browser"), [], "名额或等名额的记号没删")

    def test_left_and_old_slots_are_taken_others_kept(self):
        d = self.scripts_dir(a=PASS)
        pool = self.slots / "browser"
        pool.mkdir(parents=True)
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        now = time.time()
        # slot-0：写它的进程已经不在了；slot-1：进程还在（就是这个测试自己）、刚拿的
        (pool / "slot-0").write_text(json.dumps(dict(pid=p.pid, at=now, timeout=300)), "utf-8")
        mine = json.dumps(dict(pid=os.getpid(), at=now, timeout=300, token="别人的"))
        (pool / "slot-1").write_text(mine, "utf-8")
        r, _ = self.run_browser(d, env={"INK_TEST_SLOTS": "2"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(os.listdir(pool)), ["slot-1"])  # 拿走的用完删了，别人的没动
        self.assertEqual((pool / "slot-1").read_text("utf-8"), mine)
        # slot-0：进程还在，可是比它写的超时 + 120 秒还旧
        (pool / "slot-1").unlink()
        (pool / "slot-0").write_text(json.dumps(dict(pid=os.getpid(), at=now - 400, timeout=60)), "utf-8")
        t0 = time.monotonic()
        r, _ = self.run_browser(d, env={"INK_TEST_SLOTS": "1"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(time.monotonic() - t0, 30)
        self.assertNotIn("等一会儿", r.stdout)
        self.assertEqual(os.listdir(pool), [])

    def test_bad_slot_count(self):
        r, _ = self.run_browser(self.scripts_dir(a=PASS), env={"INK_TEST_SLOTS": "0"})
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("INK_TEST_SLOTS", r.stderr)

    def test_all_pass_and_files(self):
        d = self.scripts_dir(a=PASS, b=PASS, c=FAIL)
        r, _ = self.run_browser(d, "--files", "a.mjs,b.mjs")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"(?m)^2/2 个测试通过，共检查 4 项")
        self.assertNotIn("c.mjs", r.stdout)
        r, _ = self.run_browser(d, "--files", "a.mjs,nope.mjs")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("nope.mjs", r.stderr)
        self.assertNotIn("个测试通过", r.stdout)
        r, _ = self.run_browser(d, "--only", "c")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"(?m)^0/1 个测试通过，共检查 1 项")

    def test_jobs(self):
        d = self.scripts_dir(a=PASS)
        r, _ = self.run_browser(d, "--jobs", "3")
        self.assertIn("同时跑 3 个", r.stdout)
        r, _ = self.run_browser(d, env={"INK_BROWSER_JOBS": "5"})
        self.assertIn("同时跑 5 个", r.stdout)
        r, _ = self.run_browser(d, "--jobs", "4", env={"INK_BROWSER_JOBS": "5"})
        self.assertIn("同时跑 4 个", r.stdout)
        r, _ = self.run_browser(d)
        n = int(re.search(r"同时跑 (\d+) 个", r.stdout)[1])
        self.assertTrue(1 <= n <= 8, n)
        r, _ = self.run_browser(d, "--jobs", "0")
        self.assertEqual(r.returncode, 2)

    def test_lock(self):
        d = self.scripts_dir(a=PASS)
        sp = self.base / "locked"
        sp.mkdir()
        lock = sp / "run_browser.lock"
        lock.write_text(str(os.getpid()), "utf-8")  # 写锁的进程（就是这个测试自己）还在
        r, _ = self.run_browser(d, sp=sp)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("这个临时目录正由另一次浏览器测试用着，换一个空文件夹", r.stderr.replace(f"（进程 {os.getpid()}）", ""))
        self.assertTrue(lock.exists(), "别人的锁被删了")
        self.assertEqual(lock.read_text("utf-8"), str(os.getpid()))
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        lock.write_text(str(p.pid), "utf-8")  # 旧锁：写它的进程已经不在了
        r, _ = self.run_browser(d, sp=sp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"(?m)^1/1 个测试通过")
        self.assertFalse(lock.exists(), "接管的锁跑完没删")

    def test_sweeps_only_this_runs_profiles(self):
        d = self.scripts_dir(profile=PROFILE)
        sp = self.base / "sweep"
        other = sp / "other" / "browser"
        other.mkdir(parents=True)
        (other / "Local State").write_text("{}", "utf-8")
        (sp / "other" / ".run").write_text("另一次跑的记号", "utf-8")
        r, _ = self.run_browser(d, sp=sp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((sp / "mine" / "browser").exists(), "这一次的浏览器配置目录没扫掉")
        self.assertTrue(other.exists(), "扫到了别的跑的浏览器配置目录")


if __name__ == "__main__":
    unittest.main()
