"""测试记录只写到临时仓库；三套测试的执行和输出都可以单独替换。"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import checks

OUTPUT = {
    "unit": "Ran 793 tests in 527.925s\n\nOK\n",
    "browser": "88/88 个测试通过，共检查 3236 项；日志在临时目录\n",
    "plugin": " 28 pass\n 0 fail\n",
}


class GitTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()  # 临时目录可能是短文件名（PROGRA~1 那种）；脚本里用的都是解析过的长路径
        isolated = patch.dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                              GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0")
        isolated.start()
        self.addCleanup(isolated.stop)
        self.repo = self.new_repo("source", "master")
        self.said = []
        self.calls = []

    def new_repo(self, name, branch):
        root = self.base / name
        root.mkdir()
        checks.git(root, "init", "-b", branch)
        checks.git(root, "config", "user.name", "Test")
        checks.git(root, "config", "user.email", "test@example.invalid")
        self.commit(root, "README.md", "start\n")
        return root

    def commit(self, root, filename, content):
        path = root / filename
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(content, encoding="utf-8")
        checks.git(root, "add", "--", filename)
        checks.git(root, "commit", "-m", "test change")
        return checks.revision(root, "HEAD")

    def run_checks(self, *args, root=None, results=None):
        def runner(name):
            def call(repo):
                self.calls.append(name)
                return (results or {}).get(name, (0, OUTPUT[name]))
            return call
        return checks.main(["run", *args], repo=root or self.repo, out=self.said.append,
                           **{name: runner(name) for name in checks.SUITES})


class TestChecks(GitTest):
    def test_dirty_tree_does_not_run_or_record(self):
        (self.repo / "README.md").write_text("changed", encoding="utf-8")
        self.assertEqual(self.run_checks(), 2)
        self.assertFalse(self.calls)
        self.assertIsNone(checks.record_for(self.repo, "HEAD"))
        self.assertFalse((self.repo / ".git" / checks.SUITE_MARKER).exists())  # 没跑就不放「在跑」的标记

    def test_second_run_in_same_worktree_refused(self):
        # 同一个工作目录正由别的脚本（另一次 run、deploy、publish）拿着锁：不跑、不放标记、不写记录，退出码 1
        with checks.worktree_lock(self.repo):
            self.assertEqual(self.run_checks(), 1)
        self.assertFalse(self.calls)
        self.assertFalse((self.repo / ".git" / checks.SUITE_MARKER).exists())
        self.assertIsNone(checks.record_for(self.repo, "HEAD"))
        self.assertFalse((self.repo / ".git" / "inkpad-checks").exists())
        self.assertIn("这个工作目录正由另一个脚本使用", self.said[-1])
        self.assertEqual(self.run_checks(), 0)  # 锁放开以后照常跑

    def test_running_marker_in_this_worktrees_git_dir(self):
        # 标记在这个工作目录自己的 git 目录里（别的工作目录是 .git/worktrees/<名字>），不在共用的 .git 里
        other = self.base / "other"
        checks.git(self.repo, "worktree", "add", "-b", "other", str(other))
        head = checks.revision(other, "HEAD")
        marker = self.repo / ".git" / "worktrees" / "other" / checks.SUITE_MARKER
        marker.write_text('{"pid": 1, "started": "上次残留", "head": "x"}\n', encoding="utf-8")
        seen = []

        def runner(name):
            def call(repo):
                shared = (self.repo / ".git" / checks.SUITE_MARKER).exists()
                seen.append((name, marker.read_text("utf-8") if marker.is_file() else None, shared))
                return 0, OUTPUT[name]
            return call

        code = checks.main(["run"], repo=other, out=self.said.append, **{n: runner(n) for n in checks.SUITES})
        self.assertEqual(code, 0)
        self.assertEqual(sorted(name for name, _, _ in seen), sorted(checks.SUITES))  # 三个都跑了、各一次（同时跑，不比顺序）
        for name, text, shared in seen:
            with self.subTest(name=name):
                self.assertIsNotNone(text, "跑测试的时候标记不在")
                self.assertFalse(shared)
                self.assertEqual(text.count("\n"), 1)  # 一行 JSON
                entry = json.loads(text)
                self.assertEqual(entry.keys(), {"pid", "started", "head"})
                self.assertEqual((entry["pid"], entry["head"]), (os.getpid(), head))  # 上次残留的被覆盖了
                self.assertTrue(entry["started"].endswith("+00:00"))
        self.assertFalse(marker.exists(), "跑完标记没删")

    def test_running_marker_removed_when_a_runner_raises(self):
        marker = self.repo / ".git" / checks.SUITE_MARKER
        for error in (RuntimeError("坏了"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                def boom(repo):
                    self.assertTrue(marker.is_file())
                    raise error
                with self.assertRaises(type(error)):
                    checks.main(["run"], repo=self.repo, out=self.said.append, unit=boom,
                                browser=lambda repo: (0, OUTPUT["browser"]), plugin=lambda repo: (0, OUTPUT["plugin"]))
                self.assertFalse(marker.exists(), "出了异常标记没删")

    def test_parses_all_counts_and_shares_record_between_worktrees(self):
        other = self.base / "second tree"
        checks.git(self.repo, "worktree", "add", "-b", "second", str(other))
        self.assertEqual(self.run_checks(root=other), 0)
        head = checks.revision(other, "HEAD")
        folder = self.repo / ".git" / "inkpad-checks"
        record = json.loads((folder / (head + ".json")).read_text("utf-8"))
        self.assertEqual(record, checks.record_for(self.repo, "second"))
        self.assertEqual(record["branch"], "second")
        self.assertTrue(record["when"].endswith("+00:00"))
        self.assertTrue(record["all_passed"])
        suites = record["suites"]
        self.assertEqual(suites["unit"]["counts"], {"tests": 793})
        self.assertEqual(suites["browser"]["counts"], {"passed": 88, "total": 88, "checks": 3236})
        self.assertEqual(suites["plugin"]["counts"], {"pass": 28, "fail": 0})
        for name, suite in suites.items():
            self.assertEqual(suite["status"], "passed")
            self.assertGreaterEqual(suite["seconds"], 0)
            self.assertEqual((folder / suite["log"]).read_text("utf-8"), OUTPUT[name])
        self.assertEqual(checks.main(["show", "second"], repo=self.repo, out=self.said.append), 0)
        self.assertEqual(json.loads(self.said[-1]), record)

    def test_failure_does_not_stop_later_suites_and_its_whole_output_is_kept(self):
        output = "\n".join(str(i) for i in range(90)) + "\nFAILED"
        long_ok = "\n".join(str(i) for i in range(90)) + "\n" + OUTPUT["browser"]
        self.assertEqual(self.run_checks(results={"unit": (1, output), "browser": (0, long_ok)}), 1)
        self.assertEqual(sorted(self.calls), sorted(checks.SUITES))  # 三个都跑了、各一次（同时跑，不比顺序）
        record = checks.record_for(self.repo, "HEAD")
        self.assertFalse(record["all_passed"])
        suite = record["suites"]["unit"]
        self.assertEqual(suite["status"], "failed")
        log = self.repo / ".git" / "inkpad-checks" / suite["log"]
        self.assertEqual(log.read_text("utf-8").splitlines(), output.splitlines())  # 没过的：整份留下
        passed = self.repo / ".git" / "inkpad-checks" / record["suites"]["browser"]["log"]
        self.assertEqual(passed.read_text("utf-8").splitlines(), long_ok.splitlines()[-60:])  # 过了的：末尾 60 行
        self.assertIsNone(checks.covered(self.repo, "HEAD"))

    def test_skip_and_missing_plugin_do_not_pass(self):
        with patch.dict(os.environ, INKPAD_CLAUDE_EXE=str(self.base / "missing.exe")):
            code = checks.main(["run", "--skip", "unit", "browser"], repo=self.repo, out=self.said.append)
        self.assertEqual(code, 1)
        record = checks.record_for(self.repo, "HEAD")
        self.assertFalse(record["all_passed"])
        self.assertEqual([record["suites"][s]["status"] for s in checks.SUITES],
                         ["skipped", "skipped", "not_found"])

    def test_coverage_for_tested_commit_docs_and_code(self):
        self.assertEqual(self.run_checks(), 0)
        tested = checks.revision(self.repo, "HEAD")
        self.assertEqual(checks.covered(self.repo, tested)[1:], (tested, []))
        docs = ["AGENTS.md", "assets/a.png", "inkthink/docs/new.txt"]
        for f in docs:
            self.commit(self.repo, f, "x")
        self.assertEqual(checks.covered(self.repo, "HEAD")[1:], (tested, docs))
        self.commit(self.repo, "inkthink/README.md", "手册有测试在查，改了要重测")
        self.assertIsNone(checks.covered(self.repo, "HEAD"))

    def test_missing_record_and_show(self):
        self.assertIsNone(checks.record_for(self.repo, "master"))
        self.assertEqual(checks.main(["show"], repo=self.repo, out=self.said.append), 1)

    def test_unit_summary_with_skips_or_trailing_output(self):
        for output in ("Ran 5 tests in 0.2s\n\nOK (skipped=2)\n", "Ran 5 tests in 0.2s\n\nOK\nsys:1: ResourceWarning: x\n"):
            with self.subTest(output=output):
                self.assertEqual(checks.parse_suite("unit", 0, output), {"status": "passed", "counts": {"tests": 5}})

    def test_incomplete_or_contradictory_summaries_fail(self):
        for name, code, output in [("unit", 0, "OK"), ("unit", 0, "Ran 3 tests in 0.1s\n\nFAILED (failures=1)\n"),
                                   ("browser", 0, "87/88 个测试通过，共检查 3236 项"),
                                   ("plugin", 0, "28 pass"), ("plugin", 0, "28 pass\n 1 fail"),
                                   ("browser", 1, OUTPUT["browser"])]:
            with self.subTest(name=name, output=output):
                self.assertEqual(checks.parse_suite(name, code, output)["status"], "failed")

    def test_suite_commands_and_browser_temp_directory(self):
        calls = []
        def capture(args, cwd):
            calls.append((args, cwd))
            if args[0] == "node":
                self.assertTrue(Path(args[-1]).is_dir())
            return 0, ""
        with patch.object(checks, "capture", capture), patch.object(checks, "claude_exe", return_value="claude.exe"):
            checks.run_unit(self.repo)
            checks.run_browser(self.repo)
            checks.run_plugin(self.repo)
        args, cwd = calls[0]
        self.assertEqual((args, cwd), ([sys.executable, "tests/run_unit.py"], self.repo / "inkthink"))
        args, cwd = calls[1]
        self.assertEqual((args[:-1], cwd), (["node", "tests/run_browser.mjs"], self.repo / "inkthink"))
        self.assertFalse(Path(args[-1]).exists())
        self.assertEqual(calls[2], (["claude.exe", "plugin", "test", "."], self.repo / "inkpad-plugin/inkpad"))

    def test_failed_browser_tests_keep_their_own_logs(self):
        summary = ("ok   copy.mjs（45 秒；对 43 项，不对 0 项）\n"
                   "\x1b[31mFAIL\x1b[0m colored.mjs（3 秒；对 1 项，不对 1 项）\n"
                   "FAIL zotero.mjs（10 秒；对 0 项，不对 ? 项）\n       没有打出结果，看日志\n"
                   "FAIL save_to_pad.mjs（29 秒；对 33 项，不对 2 项）\n"
                   "FAIL gone.mjs（1 秒；对 0 项，不对 ? 项）\n"
                   "1/5 个测试通过，共检查 76 项；日志在 X\n")

        def capture(args, cwd):
            logs = Path(args[-1]) / "logs"
            logs.mkdir()
            (logs / "copy.log").write_text("过了的不用留\n", "utf-8")
            (logs / "colored.log").write_text("带颜色码的 FAIL 行也认\n", "utf-8")
            (logs / "zotero.log").write_text("Error: 浏览器没起来\n    at boot\n", "utf-8")
            (logs / "save_to_pad.log").write_text("头" + "x" * 250_000 + "尾巴\n", "utf-8")
            return 1, summary

        with patch.object(checks, "capture", capture):
            code, output = checks.run_browser(self.repo)
        self.assertEqual(code, 1)
        self.assertTrue(output.startswith(summary))
        self.assertIn("===== zotero.mjs 自己的日志 =====\nError: 浏览器没起来\n    at boot\n", output)
        self.assertIn("===== save_to_pad.mjs 自己的日志 =====\n（前面的省略了）\n", output)
        self.assertTrue(output.rstrip().endswith("尾巴") or "尾巴\n\n===== gone.mjs" in output)
        self.assertNotIn("头x", output)  # 太长的只留末尾
        self.assertIn("===== gone.mjs 自己的日志 =====\n（没找到这个测试的日志）", output)
        self.assertNotIn("过了的不用留", output)
        self.assertIn("===== colored.mjs 自己的日志 =====\n带颜色码的 FAIL 行也认\n", output)
        self.assertEqual(output.count("自己的日志 ====="), 4)  # 四个没过的各一段，过了的 copy 没有
        # 汇总照样认得出来：后面接了日志不影响计数，也不会被当成过了
        suite = checks.parse_suite("browser", code, output)
        self.assertEqual((suite["status"], suite["counts"]), ("failed", {"passed": 1, "total": 5, "checks": 76}))
        # 都过了的时候什么都不接
        with patch.object(checks, "capture", lambda args, cwd: (0, "ok   copy.mjs\n1/1 个测试通过，共检查 3 项\n")):
            self.assertEqual(checks.run_browser(self.repo), (0, "ok   copy.mjs\n1/1 个测试通过，共检查 3 项\n"))

    def test_plugin_version_compared_as_numbers_and_override_wins(self):
        paths = []
        for version in ("2.9.9", "2.10.1"):
            path = self.base / f".vscode/extensions/anthropic.claude-code-{version}-win32-x64/resources/native-binary"
            path.mkdir(parents=True)
            exe = path / "claude.exe"
            exe.touch()
            paths.append(exe)
        with patch.object(Path, "home", return_value=self.base), patch.dict(os.environ, INKPAD_CLAUDE_EXE=""):
            self.assertEqual(checks.claude_exe(), paths[1])
            with patch.dict(os.environ, INKPAD_CLAUDE_EXE=str(paths[0])):
                self.assertEqual(checks.claude_exe(), paths[0])


    def test_three_suites_run_at_the_same_time(self):
        # 三个假的部分各等同一个 Barrier(3)：一部分接一部分地跑会等不齐，超时后 BrokenBarrierError 抛出来，这项就不过
        barrier = threading.Barrier(3, timeout=20)

        def runner(name):
            def call(repo):
                barrier.wait()
                return 0, OUTPUT[name]
            return call

        code = checks.main(["run"], repo=self.repo, out=self.said.append, **{n: runner(n) for n in checks.SUITES})
        self.assertEqual(code, 0)
        record = checks.record_for(self.repo, "HEAD")
        self.assertEqual(record.keys(), {"commit", "branch", "when", "suites", "all_passed"})  # 记录的键一个不加不减
        self.assertEqual(list(record["suites"]), list(checks.SUITES))
        for suite in record["suites"].values():
            self.assertEqual(suite.keys(), {"status", "counts", "seconds", "log"})
        self.assertEqual([s for s in self.said if s.startswith("正在跑")], [f"正在跑 {n}……" for n in checks.SUITES])
        self.assertTrue(any(s.startswith("整套用时") for s in self.said))

    def test_each_suite_keeps_its_own_seconds(self):
        def runner(name, delay):
            def call(repo):
                time.sleep(delay)
                return 0, OUTPUT[name]
            return call

        code = checks.main(["run"], repo=self.repo, out=self.said.append, unit=runner("unit", 0.6),
                           browser=runner("browser", 0.0), plugin=runner("plugin", 0.0))
        self.assertEqual(code, 0)
        suites = checks.record_for(self.repo, "HEAD")["suites"]
        self.assertGreaterEqual(suites["unit"]["seconds"], 0.5)
        self.assertLess(suites["browser"]["seconds"], 0.5)  # 不是从整套开始算的

    def test_exception_in_one_suite_waits_for_the_others(self):
        marker = self.repo / ".git" / checks.SUITE_MARKER
        for error in (KeyboardInterrupt(), RuntimeError("坏了")):
            with self.subTest(error=type(error).__name__):
                finished = []

                def boom(repo):
                    raise error

                def slow(name):
                    def call(repo):
                        time.sleep(0.5)
                        self.assertTrue(marker.is_file())  # 别的部分还在跑时标记还在
                        finished.append(name)
                        return 0, OUTPUT[name]
                    return call

                with self.assertRaises(type(error)):
                    checks.main(["run"], repo=self.repo, out=self.said.append, unit=boom,
                                browser=slow("browser"), plugin=slow("plugin"))
                self.assertEqual(sorted(finished), ["browser", "plugin"])  # 抛出来之前别的部分照样跑完了
                self.assertFalse(marker.exists(), "出了异常标记没删")
                self.assertIsNone(checks.record_for(self.repo, "HEAD"))

    def test_os_errors_still_recorded_while_running_together(self):
        def missing(repo):
            raise FileNotFoundError("没有 node")

        def broken(repo):
            raise subprocess.SubprocessError("坏了")

        code = checks.main(["run"], repo=self.repo, out=self.said.append, unit=lambda repo: (0, OUTPUT["unit"]),
                           browser=missing, plugin=broken)
        self.assertEqual(code, 1)
        suites = checks.record_for(self.repo, "HEAD")["suites"]
        self.assertEqual([suites[n]["status"] for n in checks.SUITES], ["passed", "not_found", "failed"])
        self.assertEqual((self.repo / ".git" / "inkpad-checks" / suites["browser"]["log"]).read_text("utf-8"),
                         "没有 node\n")


# 给 related 用的假仓库：每个文件和内容
FAKE_REPO = {
    "inkthink/server.py": "import helper\n",
    "inkthink/helper.py": "X = 1\n",
    "inkthink/lonely.py": "Y = 2\n",  # 谁都不导入、谁都不提
    "inkthink/tools/tool.py": "print('tool')\n",
    "inkthink/agybridge/__init__.py": "",
    "inkthink/agybridge/common.py": "Z = 3\n",
    "inkthink/agybridge/panel.py": "from . import common\n",
    "inkthink/static/app.js": "// app\n",
    "inkthink/tests/browser/a.mjs": "// a\n",
    "inkthink/tests/browser/b.mjs": "// b\n",
    "inkthink/tests/fixtures/sample.json": "{}\n",
    "inkthink/tests/test_server.py": "import server\n",
    "inkthink/tests/test_helper.py": "def load():\n    import helper\n    return helper\n",  # 函数里导入
    "inkthink/tests/test_publishy.py": "from tests.test_server import server\n",  # 测试导入测试
    "inkthink/tests/test_tool_script.py": "SCRIPT = 'tools/tool.py'\n",  # 起子进程跑脚本：靠文件名
    "inkthink/tests/test_agy.py": "import agybridge.panel\n",
    "inkthink/tests/test_static.py": "PAGE = 'app.js'\n",
    "inkthink/tests/test_tablet.mjs": "const file = resolve('static/app.js');\n",  # node 跑的，读 static 里的文件
    "inkthink/tests/test_tablet.py": "SCRIPT = Path(__file__).with_suffix('.mjs')\n",  # 不写脚本名字
    "inkthink/tests/test_install_sh.py": "",
    "install.sh": "echo hi\n",
    ".claude/agents/guwen.md": "顾问\n",
    ".claude/other.md": "?\n",
    "inkthink/tests/test_guard.py": "",
    "inkthink/tests/test_sample.py": "DATA = 'fixtures/sample.json'\n",
    # 浏览器测试直接用到的：一个由 board.mjs 起的脚本（它导入 board_lib），一份由 grouping.mjs 读的样例；
    # 两个都另有单元测试提到它们（和真仓库一样），decoy.mjs 只提到名字相近的
    "inkthink/tools/board_lib.py": "W = 1\n",
    "inkthink/tools/board_page.py": "import board_lib\n",
    "inkthink/tests/test_board_page.py": "SCRIPT = 'tools/board_page.py'\n",
    "inkthink/tests/browser/board.mjs": "execFileSync(PY, [join(APP, 'tools', 'board_page.py'), out]);\n",
    "inkthink/tests/fixtures/grouping.json": "{}\n",
    "inkthink/tests/test_grouping.py": "DATA = 'fixtures/grouping.json'\n",
    "inkthink/tests/browser/grouping.mjs": "const g = readFileSync(join(APP, 'tests', 'fixtures', 'grouping.json'));\n",
    "inkthink/tests/browser/decoy.mjs": "// old_grouping.json、grouping.json5、board_page.pyc、my-board_lib.py 都不是\n",
    "inkthink/tests/test_plugin_text.py": "PLUGIN = 'inkpad-plugin'\n",
    "inkthink/tests/test_repo_hygiene.py": "",
    "inkthink/tests/test_make_release.py": "",
    "inkpad-plugin/inkpad/x.ts": "// x\n",
    "inkthink/docs/note.md": "记录\n",
    "AGENTS.md": "规矩\n",
    "weird.xyz": "?\n",
}
ALWAYS = {"test_repo_hygiene.py", "test_make_release.py"}


class TestRelated(GitTest):
    def setUp(self):
        super().setUp()
        for name, text in FAKE_REPO.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        checks.git(self.repo, "add", "-A")
        checks.git(self.repo, "commit", "-m", "fake repo")

    def pick(self, *files):
        return checks.pick(self.repo, list(files))

    def test_changed_test_file_runs_itself_and_tests_importing_it(self):
        picked = self.pick("inkthink/tests/test_server.py")
        self.assertEqual(picked["unit"], {"test_server.py", "test_publishy.py"} | ALWAYS)
        self.assertEqual((picked["browser"], picked["plugin"], picked["unknown"]), (set(), False, []))

    def test_changed_module_runs_tests_importing_it_directly_or_not(self):
        picked = self.pick("inkthink/helper.py")
        # test_helper 在函数里导入；test_server 经 server.py；test_publishy 经 test_server
        self.assertEqual(picked["unit"], {"test_helper.py", "test_server.py", "test_publishy.py"} | ALWAYS)
        self.assertEqual(picked["browser"], "all")  # server.py 导入了它：浏览器测试全跑
        picked = self.pick("inkthink/agybridge/common.py")  # 相对导入
        self.assertEqual(picked["unit"], {"test_agy.py"} | ALWAYS)
        self.assertEqual(picked["browser"], set())
        picked = self.pick("inkthink/tools/tool.py")  # 只在文本里提到
        self.assertEqual(picked["unit"], {"test_tool_script.py"} | ALWAYS)
        picked = self.pick("inkthink/tests/fixtures/sample.json")
        self.assertEqual(picked["unit"], {"test_sample.py"} | ALWAYS)

    def test_changed_static_or_browser_files(self):
        picked = self.pick("inkthink/static/app.js")
        self.assertEqual((picked["unit"], picked["browser"], picked["plugin"]),
                         ({"test_static.py", "test_tablet.py"} | ALWAYS, "all", False))
        self.assertEqual(self.pick("inkthink/tests/test_tablet.mjs")["unit"], {"test_tablet.py"} | ALWAYS)
        picked = self.pick("inkthink/tests/browser/a.mjs")
        self.assertEqual((picked["unit"], picked["browser"]), (ALWAYS, {"a.mjs"}))
        for name in ("inkthink/tests/browser_lib.mjs", "inkthink/tests/run_browser.mjs", "inkthink/server.py"):
            with self.subTest(name=name):
                self.assertEqual(self.pick(name)["browser"], "all")

    def test_files_used_directly_by_browser_tests(self):
        # 改了浏览器测试起的脚本、读的样例：挑上提到它文件名的那个浏览器测试，名字相近的不算
        for name, unit in (("inkthink/tools/board_page.py", {"test_board_page.py"}),
                           ("inkthink/tests/fixtures/grouping.json", {"test_grouping.py"})):
            with self.subTest(name=name):
                picked = self.pick(name)
                self.assertEqual(picked["browser"], {"board.mjs" if "board" in name else "grouping.mjs"})
                self.assertEqual((picked["unit"], picked["unknown"]), (unit | ALWAYS, []))
        # Python 模块：浏览器测试提到了直接间接导入了它的 Python 文件（board_page.py 导入 board_lib）
        picked = self.pick("inkthink/tools/board_lib.py")
        self.assertEqual((picked["browser"], picked["unknown"]), ({"board.mjs"}, []))
        self.assertEqual(picked["unit"], {"test_board_page.py"} | ALWAYS)

    def test_docs_need_nothing(self):
        picked = self.pick("inkthink/docs/note.md", "AGENTS.md", "assets/x.png")
        self.assertEqual((picked["unit"], picked["browser"], picked["plugin"]), (set(), set(), False))
        self.assertEqual(picked["quiet"], ["inkthink/docs/note.md", "AGENTS.md", "assets/x.png"])
        self.assertEqual(checks.main(["related", "inkthink/docs/note.md"], repo=self.repo, out=self.said.append), 0)
        self.assertIn("单元测试：不用跑", self.said)

    def test_unknown_file_runs_everything(self):
        for name in ("weird.xyz", "inkthink/lonely.py"):
            with self.subTest(name=name):
                picked = self.pick("inkthink/tests/test_server.py", name)
                self.assertEqual((picked["unit"], picked["browser"], picked["plugin"], picked["unknown"]),
                                 ("all", "all", True, [name]))
        checks.main(["related", "weird.xyz"], repo=self.repo, out=self.said.append)
        self.assertIn("认不出 weird.xyz 该跑哪些测试，所以全部跑。", self.said)

    def test_shell_script_runs_the_test_that_scans_all_of_them(self):
        picked = self.pick("install.sh")
        self.assertEqual((picked["unit"], picked["unknown"]), ({"test_install_sh.py"} | ALWAYS, []))

    def test_agent_definition_runs_only_the_guard_test(self):
        """.claude/agents 下的 .md（改了的、新加的、删了的）只挑 test_guard.py；.claude 下别的认不出的照旧全跑。"""
        for name in ("guwen.md", "brand-new.md"):
            with self.subTest(name=name):
                picked = self.pick(".claude/agents/" + name)
                self.assertEqual((picked["unit"], picked["browser"], picked["plugin"], picked["unknown"]),
                                 ({"test_guard.py"} | ALWAYS, set(), False, []))
        self.assertEqual(self.pick(".claude/other.md")["unit"], "all")

    def test_plugin_change_runs_plugin_and_tests_mentioning_it(self):
        picked = self.pick("inkpad-plugin/inkpad/x.ts")
        self.assertEqual((picked["unit"], picked["browser"], picked["plugin"]), ({"test_plugin_text.py"} | ALWAYS, set(), True))

    def test_uncommitted_changes_and_run_without_record(self):
        (self.repo / "inkthink/tests/browser/a.mjs").write_text("// changed\n", encoding="utf-8")
        (self.repo / "inkthink/tests/browser/c.mjs").write_text("// new\n", encoding="utf-8")
        self.assertEqual(checks.worktree_changes(self.repo), ["inkthink/tests/browser/a.mjs", "inkthink/tests/browser/c.mjs"])
        calls = {}

        def fake(name, code):
            def call(repo, files=()):
                calls[name] = tuple(files)
                return code, OUTPUT[name] if code == 0 else "Ran 1 test in 0.1s\n\nFAILED (failures=1)\n"
            return call

        code = checks.main(["related", "--run"], repo=self.repo, out=self.said.append, unit=fake("unit", 0),
                           browser=fake("browser", 0), plugin=fake("plugin", 0))
        self.assertEqual(code, 0)
        self.assertEqual(calls, {"unit": tuple(sorted(ALWAYS)), "browser": ("a.mjs", "c.mjs")})
        self.assertFalse((self.repo / ".git" / "inkpad-checks").exists())  # related 不写测试记录
        code = checks.main(["related", "--run"], repo=self.repo, out=self.said.append, unit=fake("unit", 1),
                           browser=fake("browser", 0), plugin=fake("plugin", 0))
        self.assertEqual(code, 1)
        self.assertIn("===== unit 的输出 =====\nRan 1 test in 0.1s\n\nFAILED (failures=1)", self.said)

    def test_related_commands(self):
        calls = []
        with patch.object(checks, "capture", lambda args, cwd: calls.append((args, cwd)) or (0, "")):
            checks.run_unit(self.repo, ("test_a.py", "test_b.py"))
            checks.run_browser(self.repo, ("a.mjs", "b.mjs"))
        self.assertEqual(calls[0], ([sys.executable, "tests/run_unit.py", "test_a.py", "test_b.py"], self.repo / "inkthink"))
        args, cwd = calls[1]
        self.assertEqual((args[:2], args[3:], cwd), (["node", "tests/run_browser.mjs"], ["--files", "a.mjs,b.mjs"],
                                                       self.repo / "inkthink"))


if __name__ == "__main__":
    unittest.main()
