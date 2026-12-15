"""验证 tools/install.py --agy（与 --client all）一步安装 Antigravity 插件的各步与演练。"""
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import install  # noqa: E402
from install import DONE, FAIL, PLAN, SKIP, WARN, Done  # noqa: E402
import test_install as ti  # noqa: E402


class AgyFakeWorld(ti.FakeWorld):
    def __init__(self, repo, python, platform="win32"):
        super().__init__(repo, python, platform)
        self.agy_installed = False
        self.agy_warn_mcp = False

    def _venv(self, args):
        if len(args) >= 2 and Path(args[0]).name == "agy_plugin.py" and args[1] == "install":
            if "agy_plugin" in self.fail:
                return Done(1, "", "未完成：写入失败")
            self.agy_installed = True
            out = "已装好并启用 inkpad 插件。"
            if self.agy_warn_mcp:
                out += "\n注意：检测到 mcp_config.json 里仍有旧的单独 inkpad 登记，请运行 agy mcp remove inkpad。"
            return Done(0, out)
        return super()._venv(args)


class AgyInstallerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = self.tmp / "ThinkPaper 目录"
        self.root = self.repo / "inkthink"
        self.root.mkdir(parents=True)
        (self.root / "requirements.txt").write_text("pymupdf\n", "utf-8")
        (self.root / "launch.py").write_text("", "utf-8")
        (self.root / "open-firewall.ps1").write_text("", "utf-8")
        (self.root / "tools").mkdir()
        (self.root / "tools" / "agy_plugin.py").write_text("", "utf-8")
        self.home = self.tmp / "home"
        self.home.mkdir()

    def run_agy(self, *, platform="win32", dry_run=False, fail=(), warn_mcp=False, port=None):
        if port is not None:
            (self.root / "config.json").write_text(f'{{"port": {port}}}\n', "utf-8")
        py = r"C:\Python312\python.exe" if platform == "win32" else "/usr/local/bin/python3"
        world = AgyFakeWorld(self.repo, py, platform)
        world.fail = set(fail)
        world.agy_warn_mcp = warn_mcp
        out = io.StringIO()
        env = {"USERPROFILE": str(self.home), "HOME": str(self.home), "PATH": ""}
        ins = install.Installer(
            self.root, world, dry_run=dry_run, out=out, env=env,
            python=py, py_version=(3, 12, 1), platform=platform, target="agy", home=self.home,
        )
        code = ins.run_all()
        return code, {k: r.status for k, _, _, r in ins.results}, world, out.getvalue()

    def test_agy_one_step_install_windows_and_mac(self):
        for plat in ("win32", "darwin"):
            with self.subTest(platform=plat):
                code, st, world, text = self.run_agy(platform=plat, port=8792)
                self.assertEqual(code, 0, text)
                self.assertEqual(list(st), ["python", "venv", "deps", "agy_plugin", "firewall", "start"])
                self.assertEqual(st["agy_plugin"], DONE)
                self.assertTrue(world.agy_installed)
                self.assertIn("重启 Antigravity 桌面程序", text)
                # 确认传入了 .venv 的 Python 和 config.json 的端口
                agy_call, = [c for c in world.calls if len(c["argv"]) > 2 and Path(c["argv"][1]).name == "agy_plugin.py"]
                self.assertEqual(agy_call["argv"][0], str(world.venv_py))
                self.assertIn("--python", agy_call["argv"])
                self.assertIn("http://127.0.0.1:8792", agy_call["argv"])
                self.assertIn(str(self.home), agy_call["argv"])

    def test_agy_dry_run_changes_nothing(self):
        code, st, world, text = self.run_agy(dry_run=True)
        self.assertEqual(code, 0, text)
        self.assertEqual(st["agy_plugin"], PLAN)
        self.assertFalse(world.agy_installed)
        self.assertEqual([c for c in world.calls if c["changes"]], [])

    def test_agy_install_failure_and_mcp_conflict_warning(self):
        code, st, _, text = self.run_agy(fail={"agy_plugin"})
        self.assertEqual(code, 1)
        self.assertEqual(st["agy_plugin"], FAIL)
        self.assertIn("install.bat --agy", text)

        code, st, _, text = self.run_agy(warn_mcp=True)
        self.assertEqual(code, 0)
        self.assertEqual(st["agy_plugin"], WARN)
        self.assertIn("agy mcp remove inkpad", text)


if __name__ == "__main__":
    unittest.main()
