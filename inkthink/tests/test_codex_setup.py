import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import codex_setup as setup


class CodexSetupTest(unittest.TestCase):
    def test_empty_install_reinstall_and_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "empty home" / ".codex"
            config = home / "config.toml"
            block = setup.registration("thinkpaper", 18765, False)
            try:
                import tomllib
            except ModuleNotFoundError:
                import tomli as tomllib
            for _ in range(2):
                setup.setup(home, "thinkpaper", block, True)
                self.assertEqual(config.read_bytes(), block.encode())
                entry = tomllib.loads(config.read_text("utf-8"))["mcp_servers"]["thinkpaper"]
                self.assertNotIn("default_tools_approval_mode", entry)
                self.assertIn("http://127.0.0.1:18765", entry["args"])
                self.assertTrue((home / "skills" / "ink" / "SKILL.md").is_file())
            setup.setup(home, "thinkpaper", block, False)
            self.assertEqual(config.read_bytes(), b"")
            self.assertFalse((home / "skills" / "ink").exists())

    @unittest.skipIf(sys.version_info < (3, 11), "自动装卸需要 tomllib")
    def test_upgrade_and_preserve_modified_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home / "config.toml"
            original = b"# existing\r\n"
            config.write_bytes(original)
            block = setup.registration("trial", 8793, False)
            setup.change(config, block, True)  # 原版只登记 MCP
            registered = config.read_bytes()
            for _ in range(2):
                setup.setup(home, "trial", block, True)
                self.assertEqual(config.read_bytes(), registered)
            folder = home / "skills" / "ink"
            skill = folder / "SKILL.md"
            saved = skill.read_bytes()
            self.assertIn(b"`trial`", saved)
            # 装后改过的技能：再装不覆盖、什么都不改
            skill.write_bytes(b"personal change")
            with self.assertRaises(ValueError):
                setup.setup(home, "trial", block, True)
            self.assertEqual(skill.read_bytes(), b"personal change")
            self.assertEqual(config.read_bytes(), registered)
            # 卸：只撤登记，改过的技能留着，话里说一句
            said = setup.setup(home, "trial", block, False)
            self.assertIn("没有动它", said)
            self.assertEqual(skill.read_bytes(), b"personal change")
            self.assertEqual(config.read_bytes(), original)
            # 配置末尾后来又加了东西：卸不了，技能放回原处
            setup.change(config, block, True)
            skill.write_bytes(saved)
            config.write_bytes(registered + b"# edited")
            with self.assertRaises(ValueError):
                setup.setup(home, "trial", block, False)
            self.assertEqual(skill.read_bytes(), saved)
            config.write_bytes(registered)
            setup.setup(home, "trial", block, False)
            self.assertFalse(folder.exists())
            self.assertEqual(config.read_bytes(), original)

    @unittest.skipIf(sys.version_info < (3, 11), "自动装卸需要 tomllib")
    def test_own_old_version_is_replaced(self):
        """这个脚本以前装的、没改过的旧版本：再装整个换成新的，登记不重复。"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home / "config.toml"
            config.write_bytes(b"# existing\n")
            block = setup.registration("trial", 8793, True)
            old_source = home / "old-source"
            (old_source / "agents").mkdir(parents=True)
            (old_source / "SKILL.md").write_text("---\nname: ink\n---\nold\n", encoding="utf-8")
            (old_source / "agents" / "openai.yaml").write_text("interface: {}\n", encoding="utf-8")
            with patch.object(setup, "SKILL", old_source):
                setup.setup(home, "trial", block, True)
            registered = config.read_bytes()
            skill = home / "skills" / "ink" / "SKILL.md"
            self.assertIn(b"old", skill.read_bytes())
            said = setup.setup(home, "trial", block, True)
            self.assertIn("新版本", said)
            self.assertEqual(skill.read_bytes(), setup.skill_files("trial")["SKILL.md"])
            self.assertEqual(config.read_bytes(), registered)
            setup.setup(home, "trial", block, False)
            self.assertEqual(config.read_bytes(), b"# existing\n")
            self.assertEqual(sorted(p.name for p in home.iterdir()), ["config.toml", "old-source"])

    def edit_while_moving(self, folder, edit):
        """包住改名：核对过之后、把技能文件夹挪走的那一刻之前，别的程序改了它。"""
        real = Path.rename

        def rename(path, target):
            if Path(path) == folder and not getattr(rename, "done", False):
                rename.done = True
                edit()
            return real(path, target)
        return patch.object(Path, "rename", rename)

    @unittest.skipIf(sys.version_info < (3, 11), "自动装卸需要 tomllib")
    def test_edit_during_upgrade_or_remove_is_kept(self):
        """核对之后、挪走之前技能被改了（改 SKILL.md 或加文件）：不删，放回原处，报错，登记照旧。"""
        def add_file(folder):
            (folder / "notes.md").write_text("mine", encoding="utf-8")

        def edit_skill(folder):
            (folder / "SKILL.md").write_bytes(b"personal change")

        for edit in (edit_skill, add_file):
            for upgrade in (True, False):
                with self.subTest(edit=edit.__name__, upgrade=upgrade), \
                        tempfile.TemporaryDirectory() as tmp:
                    home = Path(tmp)
                    config = home / "config.toml"
                    config.write_bytes(b"# existing\n")
                    block = setup.registration("trial", 8793, True)
                    old_source = home / "old-source"
                    (old_source / "agents").mkdir(parents=True)
                    (old_source / "SKILL.md").write_text("---\nname: ink\n---\nold\n", encoding="utf-8")
                    (old_source / "agents" / "openai.yaml").write_text("interface: {}\n", encoding="utf-8")
                    with patch.object(setup, "SKILL", old_source if upgrade else setup.SKILL):
                        setup.setup(home, "trial", block, True)
                    registered = config.read_bytes()
                    folder = home / "skills" / "ink"
                    with self.edit_while_moving(folder, lambda: edit(folder)):
                        with self.assertRaises(ValueError):
                            setup.setup(home, "trial", block, upgrade)
                    self.assertEqual(config.read_bytes(), registered)
                    if edit is edit_skill:
                        self.assertEqual((folder / "SKILL.md").read_bytes(), b"personal change")
                    else:
                        self.assertEqual((folder / "notes.md").read_text("utf-8"), "mine")
                        self.assertIn(b"name: ink", (folder / "SKILL.md").read_bytes())
                    self.assertEqual(sorted(p.name for p in home.iterdir()),
                                     ["config.toml", "old-source", "skills"])

    @unittest.skipIf(sys.version_info < (3, 11), "自动装卸需要 tomllib")
    def test_edited_skill_kept_when_spot_is_taken(self):
        """改过的技能要放回去时原处又有了东西：放到主目录下另一个文件夹，不删，话里说放在哪。"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home / "config.toml"
            config.write_bytes(b"")
            block = setup.registration("trial", 8793, True)
            setup.setup(home, "trial", block, True)
            registered = config.read_bytes()
            folder = home / "skills" / "ink"
            real = Path.rename

            def rename(path, target):
                if Path(path) == folder:
                    (folder / "SKILL.md").write_bytes(b"personal change")
                elif Path(target) == folder:  # 原处又有了不空的文件夹（空的在 Linux 上会被直接盖掉）
                    folder.mkdir()
                    (folder / "other.md").write_text("x", encoding="utf-8")
                return real(path, target)
            with patch.object(Path, "rename", rename), self.assertRaises(ValueError) as caught:
                setup.setup(home, "trial", block, False)
            kept = [p for p in home.iterdir() if p.name.startswith("ink-kept-")]
            self.assertEqual(len(kept), 1)
            self.assertEqual((kept[0] / "ink" / "SKILL.md").read_bytes(), b"personal change")
            self.assertIn(str(kept[0] / "ink"), str(caught.exception))
            self.assertEqual([p.name for p in folder.iterdir()], ["other.md"])
            self.assertEqual(config.read_bytes(), registered)

    def test_foreign_skill_is_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            folder = home / "skills" / "ink"
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text("mine", encoding="utf-8")
            config = home / "config.toml"
            config.write_bytes(b"# original")
            block = setup.registration("trial", 8793, False)
            with self.assertRaises(ValueError):
                setup.setup(home, "trial", block, True)
            self.assertEqual(config.read_bytes(), b"# original")
            self.assertEqual((folder / "SKILL.md").read_text("utf-8"), "mine")
            if sys.version_info >= (3, 11):
                # 登记是这个脚本加的、技能是别人的：卸的时候只撤登记
                setup.change(config, block, True)
                said = setup.setup(home, "trial", block, False)
                self.assertIn("不是这个脚本装的", said)
                self.assertEqual(config.read_bytes(), b"# original")
                self.assertEqual(sorted(p.name for p in folder.iterdir()), ["SKILL.md"])
                self.assertEqual((folder / "SKILL.md").read_text("utf-8"), "mine")

    @unittest.skipIf(sys.version_info < (3, 11), "自动装卸需要 tomllib")
    def test_other_name_is_not_ours(self):
        """用另一个登记名装的（比如试验用的）不算这次的：装新的不覆盖，卸新的不动它。"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home / "config.toml"
            config.write_bytes(b"")
            trial = setup.registration("thinkpaper_test", 8793, True)
            setup.setup(home, "thinkpaper_test", trial, True)
            installed = config.read_bytes()
            skill = (home / "skills" / "ink" / "SKILL.md").read_bytes()
            self.assertIn(b"`thinkpaper_test`", skill)
            block = setup.registration("thinkpaper", 8765, True)
            with self.assertRaises(ValueError):
                setup.setup(home, "thinkpaper", block, True)
            with self.assertRaises(ValueError):
                setup.setup(home, "thinkpaper", block, False)
            self.assertEqual(config.read_bytes(), installed)
            self.assertEqual((home / "skills" / "ink" / "SKILL.md").read_bytes(), skill)
            setup.setup(home, "thinkpaper_test", trial, False)
            self.assertEqual(config.read_bytes(), b"")
            self.assertEqual([p.name for p in home.iterdir()], ["config.toml"])

    @unittest.skipIf(sys.version_info < (3, 11), "自动装卸需要 tomllib")
    def test_failed_registration_leaves_nothing(self):
        """登记写不进去（比如已有同名登记）：skills 文件夹也不留下。"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home / "config.toml"
            config.write_bytes(b'[mcp_servers.thinkpaper]\ncommand = "x"\n')
            with self.assertRaises(ValueError):
                setup.setup(home, "thinkpaper", setup.registration("thinkpaper", 8765, True), True)
            self.assertEqual([p.name for p in home.iterdir()], ["config.toml"])
            self.assertEqual(config.read_bytes(), b'[mcp_servers.thinkpaper]\ncommand = "x"\n')

    def test_invalid_arguments(self):
        for name, port in [("a.b", 8793), ("a\nb", 8793), ("ok", 0), ("ok", 65536)]:
            with self.assertRaises(ValueError):
                setup.registration(name, port, False)

    @unittest.skipIf(sys.version_info < (3, 11), "自动装卸需要 tomllib")
    def test_config_round_trip(self):
        import tomllib
        with patch.object(sys, "executable", "D:\\有 空格\\python.exe"):
            block = setup.registration("paper", 8793, True)
            entry = tomllib.loads(block)["mcp_servers"]["paper"]
            self.assertEqual(entry["command"], sys.executable)
        self.assertEqual(entry["args"][1:], ["--ai", "Codex", "--url", "http://127.0.0.1:8793"])
        self.assertTrue(Path(entry["args"][0]).is_file())
        self.assertEqual(entry["tool_timeout_sec"], 300)
        self.assertEqual(entry["default_tools_approval_mode"], "approve")
        self.assertNotIn("approval", setup.registration("paper", 8793, False))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            original = '# 保留\r\n[plugins."old"]\r\nenabled = true'.encode()
            path.write_bytes(original)
            for _ in range(2):
                setup.change(path, block, True)
                installed = path.read_bytes()
                self.assertTrue(installed.startswith(original))
                with self.assertRaises(ValueError):
                    setup.change(path, block, True)
                self.assertEqual(path.read_bytes(), installed)
                setup.change(path, block, False)
                self.assertEqual(path.read_bytes(), original)
            path.write_bytes(installed + b"# later edit")
            with self.assertRaises(ValueError):
                setup.change(path, block, False)
            self.assertEqual(path.read_bytes(), installed + b"# later edit")

    def run_main(self, home, *argv):
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, CODEX_HOME=str(home)), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                setup.main(list(argv))
                code = 0
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue()

    def test_preview_writes_approval_by_default(self):
        with tempfile.TemporaryDirectory() as home:
            code, text = self.run_main(home)
            self.assertEqual(code, 0)
            self.assertIn('default_tools_approval_mode = "approve"', text)
            self.assertIn("http://127.0.0.1:8765", text)
            self.assertIn("[mcp_servers.thinkpaper]", text)
            code, text = self.run_main(home, "preview", "--ask")
            self.assertEqual(code, 0)
            self.assertNotIn("approval", text)

    @unittest.skipIf(sys.version_info < (3, 11), "自动装卸需要 tomllib")
    def test_default_install_and_remove_round_trip(self):
        """照手册缺省装、缺省卸，文件回到原字节；装的和卸的参数不一样就不动文件。"""
        import tomllib
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "config.toml"
            original = '# 只有一行\nmodel = "x"\n'.encode()
            path.write_bytes(original)
            self.assertEqual(self.run_main(home, "install")[0], 0)
            installed = path.read_bytes()
            entry = tomllib.loads(installed.decode())["mcp_servers"]["thinkpaper"]
            self.assertEqual(entry["default_tools_approval_mode"], "approve")
            code, _ = self.run_main(home, "remove", "--ask")
            self.assertNotEqual(code, 0)
            self.assertEqual(path.read_bytes(), installed)
            self.assertEqual(self.run_main(home, "remove")[0], 0)
            self.assertEqual(path.read_bytes(), original)
            # 装的时候加了 --ask：卸的时候也加才认得出
            self.assertEqual(self.run_main(home, "install", "--ask")[0], 0)
            self.assertNotIn(b"approval", path.read_bytes())
            self.assertNotEqual(self.run_main(home, "remove")[0], 0)
            self.assertEqual(self.run_main(home, "remove", "--ask")[0], 0)
            self.assertEqual(path.read_bytes(), original)
            # 技能也装、也撤：主目录里回到只有 config.toml；技能说明里的登记名照 --name 填
            self.assertEqual([p.name for p in Path(home).iterdir()], ["config.toml"])
            self.assertEqual(self.run_main(home, "install", "--name", "paper")[0], 0)
            text = (Path(home) / "skills" / "ink" / "SKILL.md").read_text("utf-8")
            self.assertIn("`paper`", text)
            self.assertNotIn("thinkpaper", text)
            self.assertEqual(self.run_main(home, "remove", "--name", "paper")[0], 0)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual([p.name for p in Path(home).iterdir()], ["config.toml"])
            # skills 文件夹原来就有（里面有别的技能）：卸完它和里面的东西都还在
            other = Path(home) / "skills" / "other" / "SKILL.md"
            other.parent.mkdir(parents=True)
            other.write_text("x", encoding="utf-8")
            self.assertEqual(self.run_main(home, "install")[0], 0)
            self.assertTrue((Path(home) / "skills" / "ink" / "SKILL.md").is_file())
            self.assertEqual(self.run_main(home, "remove")[0], 0)
            self.assertEqual(sorted(p.name for p in (Path(home) / "skills").iterdir()), ["other"])
            self.assertEqual(path.read_bytes(), original)
