"""tests/run_unit.py（单元测试分几路同时跑）：在临时目录里造小的测试文件夹，用 --dir 让它跑，和同一个文件夹上
python -m unittest discover 的计数比；卡死、崩掉、导入不了、setUpClass 挡掉的，都要如数报出来，不能写成 OK。"""
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUN_UNIT = HERE / "run_unit.py"
sys.path.insert(0, str(HERE.parent / "tools"))
import checks  # noqa: E402

PASSING = {
    "test_alpha.py": """
        import unittest

        class Alpha(unittest.TestCase):
            def test_plain(self):
                self.assertEqual(1 + 1, 2)

            def test_with_doc(self):
                \"\"\"第一行文档。\"\"\"

            @unittest.skip("不跑")
            def test_skipped(self):
                pass

            @unittest.expectedFailure
            def test_expected(self):
                self.assertEqual(1, 2)

            def test_subtests(self):
                for n in range(3):
                    with self.subTest(n=n):
                        self.assertLess(n, 3)
        """,
    "test_beta.py": """
        import unittest

        @unittest.skip("整个类跳过")
        class Beta(unittest.TestCase):
            def test_one(self):
                pass

            def test_two(self):
                pass

        class Gamma(unittest.TestCase):
            def test_three(self):
                print("测试自己打的")
        """,
}

# 子测试失败每个算一项 failures；意外通过让整次 FAILED
MIXED = {
    "test_mixed.py": """
        import unittest

        class Mixed(unittest.TestCase):
            def test_subs(self):
                for n in range(4):
                    with self.subTest(n=n):
                        self.assertLess(n, 2)

            @unittest.expectedFailure
            def test_surprise(self):
                pass

            def test_error(self):
                raise ValueError("坏了")

            def test_fine(self):
                pass
        """,
}

FIXTURES = {
    "test_fixtures.py": """
        import unittest

        class SkipAll(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                raise unittest.SkipTest("这个类不跑")

            def test_a(self):
                pass

            def test_b(self):
                pass

        class BrokenSetup(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                raise ValueError("准备出错")

            def test_c(self):
                pass

            def test_d(self):
                pass

        class Fine(unittest.TestCase):
            def test_e(self):
                pass
        """,
    "test_module_fixture.py": """
        import unittest

        def setUpModule():
            raise RuntimeError("模块准备出错")

        class Blocked(unittest.TestCase):
            def test_f(self):
                pass

            def test_g(self):
                pass
        """,
    "test_teardown.py": """
        import unittest

        class TearDownFails(unittest.TestCase):
            @classmethod
            def tearDownClass(cls):
                raise ValueError("收尾出错")

            def test_h(self):
                pass
        """,
}

BROKEN_IMPORT = {
    "test_broken.py": """
        import unittest
        import no_such_module_for_run_unit_tests

        class Never(unittest.TestCase):
            def test_x(self):
                pass
        """,
    "test_fine.py": """
        import unittest

        class Fine(unittest.TestCase):
            def test_y(self):
                pass
        """,
}

# 卡死的那一项先起一个一直写心跳的孙进程，再一直睡：超时要连孙进程一起停掉
HANG = {
    "test_hang.py": """
        import os
        import subprocess
        import sys
        import time
        import unittest

        BEAT = os.environ["RUN_UNIT_TEST_BEAT"]
        CHILD = "import sys, time\\nwhile True:\\n    open(sys.argv[1], 'a').write('x')\\n    time.sleep(0.05)\\n"

        class Hang(unittest.TestCase):
            def test_1_before(self):
                pass

            def test_2_hangs(self):
                subprocess.Popen([sys.executable, "-c", CHILD, BEAT])
                time.sleep(3600)

            def test_3_after(self):
                pass
        """,
    "test_other.py": """
        import unittest

        class Other(unittest.TestCase):
            def test_p(self):
                pass

            def test_q(self):
                pass
        """,
}

CRASH = {
    "test_crash.py": """
        import os
        import unittest

        class Crash(unittest.TestCase):
            def test_1_before(self):
                pass

            def test_2_dies(self):
                print("崩之前打的")
                os._exit(3)

            def test_3_after(self):
                pass
        """,
    "test_other.py": HANG["test_other.py"],
}

# 每项都报完了结果，子进程却在后面（tearDownModule、tearDownClass 里）没写「跑完了」就退出、崩掉或卡死：
# 这一片一条逐项的错都没有，也要记一条这一片的出错，汇总 FAILED
AFTER_LAST = {
    "exit0": {"test_tdm_exit.py": """
        import os
        import unittest

        def tearDownModule():
            os._exit(0)

        class A(unittest.TestCase):
            def test_a(self):
                pass
        """},
    "crash": {"test_tdm_crash.py": """
        import os
        import unittest

        def tearDownModule():
            os._exit(7)

        class C(unittest.TestCase):
            def test_c(self):
                pass
        """},
    "sysexit": {"test_tdc_sysexit.py": """
        import sys
        import unittest

        class D(unittest.TestCase):
            @classmethod
            def tearDownClass(cls):
                sys.exit(0)

            def test_d(self):
                pass
        """},
    "hang": {"test_tdc_hang.py": """
        import time
        import unittest

        class B(unittest.TestCase):
            @classmethod
            def tearDownClass(cls):
                time.sleep(3600)

            def test_b(self):
                pass
        """},
}

# 共用名额：每项开始时在一个共用文件夹里建一个文件、数一数有几个，记下来，睡一会儿再删掉
SLOT_PROBE = """
    import os
    import time
    import unittest
    import uuid

    RUNNING = os.environ["RUN_UNIT_TEST_RUNNING"]

    class Probe(unittest.TestCase):
        def test_probe(self):
            mine = os.path.join(RUNNING, uuid.uuid4().hex)
            open(mine, "w").close()
            try:
                seen = len([n for n in os.listdir(RUNNING) if not n.endswith(".log")])
                with open(os.path.join(RUNNING, uuid.uuid4().hex + ".log"), "w") as log:  # 各记各的：同时往一个文件里追加会丢
                    log.write(f"{seen}\\n")
                time.sleep(1.0)
            finally:
                os.remove(mine)
    """

BIG = {"test_big.py": "import unittest\n\nclass Big(unittest.TestCase):\n" + "".join(
    f"    def test_{n:02d}(self):\n        pass\n\n" for n in range(60))}


def last_line(output):
    return output.rstrip().splitlines()[-1]


def ran(output):
    found = re.findall(r"(?m)^Ran (\d+) tests? in [\d.]+s\s*$", output)
    return int(found[-1]) if found else None


def headers(output):
    return sorted(re.findall(r"(?m)^(?:ERROR|FAIL): .*$", output))


class RunUnitTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if k != "INK_UNIT_JOBS"}
        self.env["PYTHONIOENCODING"] = "utf-8"
        # 名额池放在这个测试自己的临时目录里：整套在跑时这里起的 run_unit.py 不和外面那份抢名额（外面那份占满了会一直等）
        self.env["INK_TEST_SLOTS_DIR"] = str(self.base / "slots")
        self.env["INK_TEST_SLOTS"] = "8"

    def folder(self, files, name="tests"):
        folder = self.base / name
        folder.mkdir()
        for filename, text in files.items():
            (folder / filename).write_text(textwrap.dedent(text), encoding="utf-8")
        return folder

    def run_unit(self, folder, *args, jobs=2, timeout=120, env=None):
        cmd = [sys.executable, str(RUN_UNIT), "--dir", str(folder), "--jobs", str(jobs),
               "--times", str(self.base / "times.json"), *args]
        done = subprocess.run(cmd, cwd=str(folder.parent), capture_output=True, encoding="utf-8", errors="replace",
                              env=dict(self.env, **(env or {})), timeout=timeout, stdin=subprocess.DEVNULL)
        return done.returncode, done.stdout + done.stderr

    def discover(self, folder):
        done = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", folder.name], cwd=str(folder.parent),
                              capture_output=True, encoding="utf-8", errors="replace", env=self.env, timeout=60,
                              stdin=subprocess.DEVNULL)
        return done.returncode, done.stdout + done.stderr

    def assert_same_as_unittest(self, folder, expect_code):
        code, out = self.run_unit(folder)
        old_code, old = self.discover(folder)
        self.assertEqual(old_code, expect_code, old)
        self.assertEqual(code, expect_code, out)
        self.assertEqual(ran(out), ran(old), out)
        self.assertEqual(last_line(out), last_line(old), out)
        self.assertEqual(headers(out), headers(old), out)
        return out

    def test_all_pass_counts_match_unittest(self):
        out = self.assert_same_as_unittest(self.folder(PASSING), 0)
        self.assertEqual(ran(out), 8)
        self.assertEqual(last_line(out), "OK (skipped=3, expected failures=1)")
        self.assertIn("\n" + "-" * 70 + "\nRan 8 tests in ", out)
        self.assertEqual(checks.parse_suite("unit", 0, out), {"status": "passed", "counts": {"tests": 8}})
        self.assertNotIn("测试自己打的", out)  # 过了的片不贴它自己的输出
        self.assertRegex(out, r"同时跑 2 个子进程，分了 2 片")

    def test_one_failure(self):
        folder = self.folder({"test_bad.py": """
            import unittest

            class Bad(unittest.TestCase):
                def test_good(self):
                    pass

                def test_wrong(self):
                    print("没过的片的输出要贴出来")
                    self.assertEqual(1, 2)
            """})
        out = self.assert_same_as_unittest(folder, 1)
        self.assertEqual(last_line(out), "FAILED (failures=1)")
        self.assertIn("=" * 70 + "\nFAIL: test_wrong (test_bad.Bad", out)
        self.assertIn("AssertionError: 1 != 2", out)
        self.assertIn("| 没过的片的输出要贴出来", out)
        self.assertEqual(checks.parse_suite("unit", 1, out)["status"], "failed")

    def test_subtests_unexpected_success_and_errors_match_unittest(self):
        out = self.assert_same_as_unittest(self.folder(MIXED), 1)
        self.assertEqual(last_line(out), "FAILED (failures=2, errors=1, unexpected successes=1)")
        self.assertIn("UNEXPECTED SUCCESS: test_surprise", out)

    def test_class_and_module_fixtures_match_unittest(self):
        out = self.assert_same_as_unittest(self.folder(FIXTURES), 1)
        self.assertEqual(ran(out), 2)  # 被 setUpClass、setUpModule 挡掉的不算 Ran
        self.assertEqual(last_line(out), "FAILED (errors=3, skipped=1)")

    def test_unimportable_file_is_an_error(self):
        out = self.assert_same_as_unittest(self.folder(BROKEN_IMPORT), 1)
        self.assertEqual(ran(out), 2)
        self.assertIn("no_such_module_for_run_unit_tests", out)

    def test_hanging_test_is_stopped_with_its_children(self):
        beat = self.base / "beat.txt"
        folder = self.folder(HANG)
        started = time.monotonic()
        code, out = self.run_unit(folder, "--timeout", "10", env={"RUN_UNIT_TEST_BEAT": str(beat)})
        self.assertLess(time.monotonic() - started, 60, out)  # 不等那 3600 秒
        self.assertEqual(code, 1, out)
        self.assertEqual(ran(out), 5, out)  # 卡死的、没跑到的都算进 Ran，和 unittest 本来要跑的数一样
        self.assertEqual(last_line(out), "FAILED (errors=2)")
        self.assertRegex(out, r"ERROR: test_2_hangs .*\n-+\ntest_hang\.Hang\.test_2_hangs：超过 10 秒没跑完，已停掉")
        self.assertRegex(out, r"ERROR: test_3_after .*\n-+\ntest_hang\.Hang\.test_3_after：没有跑到")
        self.assertEqual(checks.parse_suite("unit", code, out)["status"], "failed")
        size = beat.stat().st_size
        self.assertGreater(size, 0, "孙进程没起来，这项查不到什么")
        time.sleep(1.5)
        self.assertEqual(beat.stat().st_size, size, "卡死那项起的孙进程还在跑")

    def test_crashed_worker_reports_unfinished_tests(self):
        code, out = self.run_unit(self.folder(CRASH))
        self.assertEqual(code, 1, out)
        self.assertEqual(ran(out), 5, out)
        self.assertEqual(last_line(out), "FAILED (errors=2)")
        self.assertRegex(out, r"ERROR: test_2_dies .*\n-+\ntest_crash\.Crash\.test_2_dies：进程退出码 3，没跑完")
        self.assertRegex(out, r"ERROR: test_3_after .*\n-+\ntest_crash\.Crash\.test_3_after：没有跑到")
        self.assertIn("| 崩之前打的", out)

    def test_worker_ending_badly_after_last_test_fails_the_run(self):
        expect = {"exit0": "进程退出了（退出码 0），但没有报「跑完了」", "crash": "进程退出码 7，没跑完",
                  "sysexit": "进程退出了（退出码 0），但没有报「跑完了」", "hang": "超过 5 秒没跑完，已停掉"}
        for name, files in AFTER_LAST.items():
            with self.subTest(name=name):
                folder = self.folder(files, name=name)
                started = time.monotonic()
                # 只有卡死的那个要短超时；别的给够时间，机器忙时一片起得慢也不会被当成超时
                code, out = self.run_unit(folder, "--timeout", "5" if name == "hang" else "60")
                self.assertLess(time.monotonic() - started, 60, out)
                self.assertEqual(code, 1, out)
                self.assertEqual(ran(out), 1, out)
                self.assertEqual(last_line(out), "FAILED (errors=1)", out)
                module = next(iter(files))[:-3]
                self.assertRegex(out, rf"ERROR: {module}（这一片的进程）\n-+\n每项都报了结果，但" + re.escape(expect[name]))
                self.assertEqual(checks.parse_suite("unit", code, out)["status"], "failed")

    def test_two_runs_share_the_slots(self):
        # 两个 run_unit.py 同时跑、共用一个只有 2 个名额的池子，各自 --jobs 2：同一时刻在跑的加起来不超过 2，两次都全过。
        # 名额不管用时（拿名额总是成功）两份各跑 2 个，会数到 3、4
        running = self.base / "running"
        running.mkdir()
        env = dict(self.env, INK_TEST_SLOTS="2", RUN_UNIT_TEST_RUNNING=str(running))
        procs = []
        for name in ("one", "two"):
            folder = self.folder({f"test_probe{k}.py": SLOT_PROBE for k in range(6)}, name=name)
            cmd = [sys.executable, str(RUN_UNIT), "--dir", str(folder), "--jobs", "2",
                   "--times", str(self.base / f"times-{name}.json")]
            procs.append(subprocess.Popen(cmd, cwd=str(folder.parent), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                          encoding="utf-8", errors="replace", env=env, stdin=subprocess.DEVNULL))
        outs = []
        for proc in procs:
            try:
                out, _ = proc.communicate(timeout=120)
            finally:
                if proc.poll() is None:
                    proc.kill()
            outs.append(out)
            self.assertEqual(proc.returncode, 0, out)
            self.assertEqual((ran(out), last_line(out)), (6, "OK"), out)
            self.assertIn(f"名额池在 {self.base / 'slots' / 'unit'}，共 2 个", out)
        counts = [int(p.read_text("utf-8")) for p in running.glob("*.log")]
        self.assertEqual(len(counts), 12, counts)
        self.assertLessEqual(max(counts), 2, f"同时在跑的超过了名额：{counts}")
        self.assertTrue(any("等一会儿" in out for out in outs), outs)
        self.assertEqual([n for n in os.listdir(self.base / "slots" / "unit")], [], "名额或等名额的记号没删")

    def test_bad_slot_count(self):
        code, out = self.run_unit(self.folder(PASSING), env={"INK_TEST_SLOTS": "0"})
        self.assertEqual(code, 2, out)
        self.assertIn("INK_TEST_SLOTS", out)

    def test_big_file_is_split_and_nothing_is_lost(self):
        folder = self.folder(BIG)
        code, out = self.run_unit(folder, jobs=3)
        self.assertEqual(code, 0, out)
        self.assertEqual(ran(out), 60)
        self.assertEqual(last_line(out), "OK")
        self.assertRegex(out, r"分了 3 片")
        for k in (1, 2, 3):
            self.assertIn(f"test_big 第 {k}/3 片（", out)
        times = checks.json.loads((self.base / "times.json").read_text("utf-8"))["seconds"]
        self.assertEqual(len(times), 60)
        # 有了用时记录，照记录估：每项记 10 秒，一片最多 3 项
        (self.base / "times.json").write_text(checks.json.dumps(
            {"version": 1, "seconds": {k: 10 for k in times}}), "utf-8")
        code, out = self.run_unit(folder, jobs=4)
        self.assertEqual((code, ran(out)), (0, 60), out)
        self.assertRegex(out, r"分了 20 片")

    def test_only_named_files_and_times_kept_for_others(self):
        folder = self.folder(dict(PASSING, **BIG))
        times = self.base / "times.json"
        times.write_text('{"version": 1, "seconds": {"test_big.Big.test_00": 5, "gone.X.test": 1}}', "utf-8")
        code, out = self.run_unit(folder, "test_alpha", "test_beta.py")
        self.assertEqual((code, ran(out)), (0, 8), out)
        self.assertNotIn("test_big", out)
        kept = checks.json.loads(times.read_text("utf-8"))["seconds"]
        self.assertEqual(kept["test_big.Big.test_00"], 5)  # 没跑的保留
        self.assertIn("test_alpha.Alpha.test_plain", kept)
        code, out = self.run_unit(folder, "test_nothing")
        self.assertEqual(code, 2, out)
        self.assertIn("test_nothing.py", out)

    def test_broken_times_file_still_runs(self):
        folder = self.folder(PASSING)
        (self.base / "times.json").write_text("{坏了", "utf-8")
        code, out = self.run_unit(folder)
        self.assertEqual((code, ran(out)), (0, 8), out)


if __name__ == "__main__":
    unittest.main()
