"""Codex one-step installer orchestration, without touching a real Codex home."""
import io
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "tools"),
                str(Path(__file__).resolve().parent)]

import install
from install import BLOCKED, DONE, FAIL, PLAN, Done
from test_install import FakeWorld


class CodexWorld(FakeWorld):
    codex_says = "config conflict"

    def _venv(self, args):
        if len(args) > 1 and Path(args[0]).name == "codex_setup.py":
            return Done(1, "", self.codex_says) if "codex" in self.fail else Done(0, "")
        if len(args) > 1 and Path(args[0]).name == "agy_plugin.py":
            return Done(1, "", "agy conflict")
        return super()._venv(args)


class CodexInstallTest(unittest.TestCase):
    def run_codex(self, platform, *, dry=False, fail=False, override=True):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name) / "ThinkPaper 路径"
        root = repo / "inkthink"
        root.mkdir(parents=True)
        (root / "requirements.txt").write_text("numpy\n", "utf-8")
        (root / "config.json").write_text('{"port": 18765}', "utf-8")
        (root / "launch.py").touch()
        (root / "open-firewall.ps1").touch()
        home = Path(tmp.name) / "user folder"
        codex_home = Path(tmp.name) / "portable config"
        env = {"PATH": "", "USERPROFILE": str(home), "HOME": str(home)}
        if override:
            env["CODEX_HOME"] = str(codex_home)
        python = r"C:\Python312\python.exe" if platform == "win32" else "/usr/bin/python3"
        world = CodexWorld(repo, python, platform)
        world.fail = {"codex"} if fail else set()
        out = io.StringIO()
        instance = install.Installer(root, world, dry_run=dry, out=out, env=env, python=python,
                                     py_version=(3, 12, 1), platform=platform, target="codex")
        code = instance.run_all()
        return code, {k: r.status for k, _, _, r in instance.results}, world, out.getvalue(), (
            codex_home if override else home / ".codex")

    def test_codex_bootstrap_uses_venv_port_and_isolated_home(self):
        for platform in ("win32", "darwin", "linux"):
            with self.subTest(platform=platform):
                code, st, world, output, home = self.run_codex(platform, override=platform != "darwin")
                self.assertEqual(code, 0, output)
                self.assertEqual(st["codex_plugin"], DONE)
                self.assertNotIn("claude", st)
                self.assertNotIn("agy_plugin", st)
                call, = [c for c in world.calls
                         if len(c["argv"]) > 2 and Path(c["argv"][1]).name == "codex_setup.py"]
                self.assertEqual(call["argv"][0], str(world.venv_py))
                self.assertEqual(call["argv"][2:], ["install", "--ask", "--port", "18765"])
                self.assertIn("$ink", output)
                # Compare directories, not aliases from the platform's temp path.
                self.assertEqual(Path(call["env"]["CODEX_HOME"]).resolve(), home.resolve())

    def test_dry_run_has_no_writes(self):
        code, st, world, output, _ = self.run_codex("win32", dry=True)
        self.assertEqual(code, 0, output)
        self.assertEqual(st["codex_plugin"], PLAN)
        self.assertFalse(any(c["changes"] for c in world.calls))

    def test_conflict_is_detected_before_starting_the_service(self):
        code, st, _, output, _ = self.run_codex("win32", fail=True)
        self.assertEqual(code, 1, output)
        self.assertEqual(st["codex_plugin"], FAIL)
        self.assertEqual(st["start"], BLOCKED)
        self.assertIn("--client codex", output)


class RetryHintTest(unittest.TestCase):
    """每一处失败的提示：再运行安装的命令都带着这一次的参数；能照着打的命令改的是这一次的设置文件夹。"""

    def failed(self, platform, target, fail, home, version=(3, 12, 1), says=None):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            repo, user = tmp / "my repo", tmp / "user"
            root = repo / "inkthink"
            (root / "tools").mkdir(parents=True)
            user.mkdir()
            (root / "requirements.txt").write_text("numpy\n", "utf-8")
            (root / "launch.py").touch()
            manifest = Path(install.ROOT).parent / "inkpad-plugin" / ".claude-plugin" / "marketplace.json"
            (repo / "inkpad-plugin" / ".claude-plugin").mkdir(parents=True)
            (repo / "inkpad-plugin" / ".claude-plugin" / "marketplace.json").write_bytes(manifest.read_bytes())
            world = CodexWorld(repo, "python3", platform)
            world.fail = {fail}
            if says:
                world.codex_says = says
            out = io.StringIO()
            given = tmp / "other home" if home else None
            instance = install.Installer(
                root, world, out=out, env={"PATH": "", "USERPROFILE": str(user), "HOME": str(user)},
                python="python3", py_version=version, platform=platform, target=target, home=given)
            self.assertEqual(instance.run_all(), 1, out.getvalue())
            return instance, given, out.getvalue()

    def test_every_retry_keeps_the_arguments(self):
        flags = {"claude": "", "agy": " --agy", "codex": " --client codex", "all": " --client all"}
        for platform in ("win32", "darwin"):
            base = r".\install.bat" if platform == "win32" else "sh install.sh"
            for target, flag in flags.items():
                fails = ["python", "venv", "pip"]
                fails += {"claude": ["claude"], "agy": ["agy"], "codex": ["codex"], "all": ["claude", "agy"]}[target]
                for fail in fails:
                    for home in (False, True):
                        with self.subTest(platform=platform, target=target, fail=fail, home=home):
                            instance, given, out = self.failed(platform, target, fail, home,
                                                               (3, 9, 1) if fail == "python" else (3, 12, 1))
                            want = base + flag
                            if home:
                                want += " --home " + (f'"{given}"' if platform == "win32" else shlex.quote(str(given)))
                            key = {"pip": "deps", "agy": "agy_plugin", "codex": "codex_plugin"}.get(fail, fail)
                            result = next(r for k, _, _, r in instance.results if k == key)
                            self.assertEqual(result.status, FAIL)
                            for text in (result.fix_zh, result.fix_en):
                                self.assertIn(want, text)
                            # 整份输出里每一处「运行 install.…」都是完整的那条
                            text = out.replace("让 install.sh 用 uv", "").replace("let install.sh install", "")
                            text = text.replace("install.sh can also", "").replace(install.CLAUDE_SH, "")
                            found = re.findall(r"install\.(?:bat|sh)\b", text)
                            self.assertEqual(len(found), text.count(want), out)
                            if not home:
                                self.assertNotIn("--home", re.sub(r"agy_plugin\.py.*", "", out))

    def test_manual_codex_command_names_the_folder(self):
        for home in (False, True):
            instance, given, _ = self.failed("win32", "codex", "codex", home)
            fix = instance.results[-3][3].fix_zh
            command = fix.splitlines()[-1].strip()
            self.assertTrue(command.startswith('& "'), command)
            self.assertIn("PowerShell", fix)
            self.assertEqual("--codex-home" in command, home)
            if home:
                self.assertIn(f'--codex-home "{given / ".codex"}"', command)

    def test_importing_the_helper_leaves_no_files(self):
        """演练说好什么都不改：install.py 引用 codex_setup.py 也不留下 __pycache__。"""
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("install.py", "codex_setup.py"):
                (Path(tmp) / name).write_bytes((Path(install.__file__).parent / name).read_bytes())
            env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
            subprocess.run([sys.executable, str(Path(tmp) / "install.py"), "--help"], env=env, check=True,
                           stdout=subprocess.DEVNULL, timeout=60)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["codex_setup.py", "install.py"])

    def test_whole_codex_message_is_shown(self):
        says = "\n".join(f"line {i}" for i in range(12))
        _, _, out = self.failed("win32", "codex", "codex", False, says=install.CODEX_ERROR + says)
        for i in range(12):
            self.assertIn(f"line {i}\n", out)
