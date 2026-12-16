"""Codex one-step installer orchestration, without touching a real Codex home."""
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "tools"),
                str(Path(__file__).resolve().parent)]

import install
from install import BLOCKED, DONE, FAIL, PLAN, Done
from test_install import FakeWorld


class CodexWorld(FakeWorld):
    def _venv(self, args):
        if len(args) > 1 and Path(args[0]).name == "codex_setup.py":
            return Done(1, "", "config conflict") if "codex" in self.fail else Done(0, "")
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
