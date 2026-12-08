"""测试记录只写到临时仓库；三套测试的执行和输出都可以单独替换。"""
import json
import os
import sys
import tempfile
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
        self.assertEqual([name for name, _, _ in seen], list(checks.SUITES))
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
        self.assertEqual(self.calls, list(checks.SUITES))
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
        self.assertEqual((args, cwd), ([sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                                       self.repo / "inkthink"))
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


if __name__ == "__main__":
    unittest.main()
