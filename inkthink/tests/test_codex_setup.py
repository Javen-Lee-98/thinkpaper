import contextlib
import io
import os
from pathlib import Path
import signal
import subprocess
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


ORIGINALS = {
    "bom": b"\xef\xbb\xbfmodel = 'x'\n",
    "crlf": '# 保留\r\n[plugins."old"]\r\nenabled = true\r\n'.encode(),
    "no newline": b"model = 'x'",
    "empty": b"",
}
OTHER = b"\n[projects.other]\ntrust_level = 'trusted'\n"


class FakeFile:
    """包住真的文件句柄：写到第 left 个字节就写不下去；write / truncate 前后可以插进别的程序的动作。"""

    def __init__(self, f, left, *, silent=False, before=None, on_fail=None, truncate_error=None,
                 error=OSError(28, "No space left on device")):
        self.error = error
        self.f, self.left, self.silent = f, left, silent
        self.before, self.on_fail, self.truncate_error = before, on_fail, truncate_error

    def write(self, data):
        if self.before:
            self.before, call = None, self.before
            call()
        part = data[:self.left]
        self.left -= len(part)
        if part and not self.silent:
            return self.f.write(part)
        if part:
            self.f.write(part)
        if self.on_fail:
            self.on_fail()
        raise self.error

    def truncate(self, size):
        if self.truncate_error:
            raise self.truncate_error
        return self.f.truncate(size)

    def __getattr__(self, name):
        return getattr(self.f, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.f.close()


@unittest.skipIf(sys.version_info < (3, 11), "自动装卸需要 tomllib")
class CodexSetupFailureTest(unittest.TestCase):
    """写到一半失败、和别的程序撞上：别人的设置一个字节不少，话说得和文件里的样子一致。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.config = self.home / "config.toml"
        self.block = setup.registration("trial", 8793, False)

    def install_fails(self, left, **kw):
        real = setup.open_config
        with patch.object(setup, "open_config", lambda path: FakeFile(real(path), left, **kw)), \
                self.assertRaises(ValueError) as caught:
            setup.setup(self.home, "trial", self.block, True)
        return str(caught.exception)

    def append_other(self, data=OTHER):
        with self.config.open("ab") as f:
            f.write(data)

    def test_failed_write_restores_every_byte(self):
        size = len(self.block.encode())
        for label, original in ORIGINALS.items():
            for left in (0, 1, 2, 30, 60, size - 1, size):
                for silent in (False, True) if setup.WINDOWS and left else (False,):
                    with self.subTest(label, left=left, silent=silent):
                        self.config.write_bytes(original)
                        if left == size and not silent:  # 全写进去了，落盘时才报错
                            with patch.object(setup.os, "fsync", side_effect=OSError(28, "full")), \
                                    self.assertRaises(ValueError) as caught:
                                setup.setup(self.home, "trial", self.block, True)
                            said = str(caught.exception)
                        else:
                            said = self.install_fails(left, silent=silent)
                        self.assertEqual(self.config.read_bytes(), original)
                        self.assertRegex(said, "已经退回" if left else "已经退回|没有写进去")
                        self.assertEqual([p.name for p in self.home.iterdir()], ["config.toml"])
                        setup.setup(self.home, "trial", self.block, True)
                        self.assertEqual(self.config.read_bytes(), original + self.block.encode())
                        setup.setup(self.home, "trial", self.block, False)
                        self.assertEqual(self.config.read_bytes(), original)

    def test_failed_write_keeps_what_others_wrote(self):
        """Mac、Linux 那条路（挡不住别的程序同时写）。Windows 上也照这条路跑一遍。"""
        original, block = ORIGINALS["crlf"], self.block.encode()
        with patch.object(setup, "WINDOWS", False):
            for other in (OTHER, b"\n", b"\n# ThinkPaper begin x\n# ThinkPaper end x\n"):
                # 半截后面跟着别人的：不截，说清半截在哪
                self.config.write_bytes(original)
                said = self.install_fails(60, on_fail=lambda: self.append_other(other))
                self.assertEqual(self.config.read_bytes(), original + block[:60] + other)
                self.assertIn("没有替你退回", said)
                self.assertIn("第 5 行", said)
                # 别人先追加、我们的半截在它后面：只截自己的
                self.config.write_bytes(original)
                said = self.install_fails(60, before=lambda: self.append_other(other))
                self.assertEqual(self.config.read_bytes(), original + other)
                self.assertIn("已经退回", said)
                # 我们一个字节没写成：什么都不截
                self.config.write_bytes(original)
                said = self.install_fails(0, on_fail=lambda: self.append_other(other))
                self.assertEqual(self.config.read_bytes(), original + other)
                self.assertIn("没有写进去", said)
            # 别人写的恰好和我们下一个字节一样（换行）：多出来的不算自己的，不截
            left = block.index(b"\n", 2)
            self.config.write_bytes(original)
            self.install_fails(left, on_fail=lambda: self.append_other(b"\n"))
            self.assertEqual(self.config.read_bytes(), original + block[:left + 1])
            # 别人抢先追加、我们整段也写成了：撤回自己的，别人的留着
            self.config.write_bytes(original)
            said = self.install_fails(len(block) + 1, before=self.append_other)
            self.assertEqual(self.config.read_bytes(), original + OTHER)

    def test_others_write_between_two_parts_of_ours(self):
        """一次没写全、分两次写，别的程序插在中间：不当成装好了，说清要手动删；别人的还在。"""
        original, block = ORIGINALS["crlf"], self.block.encode()
        self.config.write_bytes(original)
        real = setup.open_config

        class Split(FakeFile):
            def write(inner, data):
                count = inner.f.write(data[:60])
                if len(data) == len(block):
                    self.append_other()
                return count
        with patch.object(setup, "WINDOWS", False), \
                patch.object(setup, "open_config", lambda path: Split(real(path), 0)), \
                self.assertRaises(ValueError) as caught:
            setup.setup(self.home, "trial", self.block, True)
        self.assertIn("没有替你退回", str(caught.exception))
        self.assertEqual(self.config.read_bytes(), original + block[:60] + OTHER + block[60:])

    def test_interrupt_while_writing_waits(self):
        """写的时候按 Ctrl+C：先写完，不留半截；写完以后 Ctrl+C 照旧管用。"""
        real, before = setup.open_config, signal.getsignal(signal.SIGINT)
        self.config.write_bytes(ORIGINALS["crlf"])
        with patch.object(setup, "open_config", lambda path: FakeFile(
                real(path), 10 ** 6, before=lambda: signal.raise_signal(signal.SIGINT), error=None)):
            setup.change(self.config, self.block, True)
        self.assertEqual(self.config.read_bytes(), ORIGINALS["crlf"] + self.block.encode())
        self.assertIs(signal.getsignal(signal.SIGINT), before)

    def test_others_change_the_front_while_we_write(self):
        """别的程序同时原地改了前面的设置（长度没变），合起来有两份同名登记：撤回自己的，不当成装好了。"""
        self.config.write_bytes(b"[mcp_servers.other]\ncommand = 'x'\n")
        changed = b"[mcp_servers.trial]\ncommand = 'x'\n"

        def rewrite():
            with self.config.open("r+b") as f:
                f.write(changed)
        with patch.object(setup, "WINDOWS", False):
            said = self.install_fails(10 ** 6, before=rewrite, error=None)
        self.assertEqual(self.config.read_bytes(), changed)
        self.assertIn("已经退回", said)

    def test_same_registration_by_someone_else_is_kept(self):
        """我们一个字节没写成，另一个安装正好写好了同样的登记：不是我们写的，不截。"""
        self.config.write_bytes(ORIGINALS["crlf"])
        with patch.object(setup, "WINDOWS", False):
            said = self.install_fails(0, on_fail=lambda: self.append_other(self.block.encode()))
        self.assertEqual(self.config.read_bytes(), ORIGINALS["crlf"] + self.block.encode())
        self.assertIn("没有写进去", said)

    def test_failed_restore_says_where_the_half_is(self):
        """退回本身也失败：说清半截在哪；照着删掉以后能装。"""
        original = ORIGINALS["crlf"]
        self.config.write_bytes(original)
        said = self.install_fails(60, truncate_error=OSError(5, "I/O error"))
        self.assertIn("退回也没成功", said)
        self.assertIn("第 5 行", said)
        self.assertEqual(self.config.read_bytes(), original + self.block.encode()[:60])
        with self.assertRaises(ValueError) as caught:
            setup.setup(self.home, "trial", self.block, True)
        self.assertIn("第 5 行起是没写完的草稿纸登记", str(caught.exception))
        lines = self.config.read_bytes().splitlines(keepends=True)
        self.config.write_bytes(b"".join(lines[:4]))
        setup.setup(self.home, "trial", self.block, True)

    def test_change_between_check_and_cut_is_noticed(self):
        """Mac、Linux 那条路：卸载时核对完、截断之前别的程序写了：不截、报错。"""
        original, block = ORIGINALS["bom"], self.block.encode()
        self.config.write_bytes(original + block)
        real = os.fstat

        def fstat(fd):
            self.append_other()
            return real(fd)
        with patch.object(setup, "WINDOWS", False), patch.object(setup.os, "fstat", fstat), \
                self.assertRaises(ValueError) as caught:
            setup.change(self.config, self.block, False)
        self.assertIn("同时被修改", str(caught.exception))
        self.assertTrue(self.config.read_bytes().startswith(original + block + OTHER))

    @unittest.skipIf(sys.platform == "win32", "Windows 上开着的时候换不掉")
    def test_replaced_file_is_noticed(self):
        self.config.write_bytes(b"")
        real, new = setup.open_config, self.home / "new"

        def opened(path):
            f = real(path)
            new.write_bytes(OTHER)
            new.replace(self.config)
            return f
        with patch.object(setup, "open_config", opened), self.assertRaises(ValueError) as caught:
            setup.change(self.config, self.block, True)
        self.assertIn("没有生效", str(caught.exception))
        self.assertEqual(self.config.read_bytes(), OTHER)

    @unittest.skipUnless(sys.platform == "win32", "只有 Windows 能不让别的程序同时写")
    def test_windows_keeps_other_writers_out(self):
        """从核对到截断，别的进程追加、清空、改名替换、删都不行，但能读；已经有程序开着写时我们不动它。"""
        original = ORIGINALS["crlf"]
        self.config.write_bytes(original + self.block.encode())
        code = ("import os, sys\np = sys.argv[1]\nopen(p, 'rb').read()\nopen(p + '.new', 'wb').close()\n"
                "for act in (lambda: open(p, 'ab'), lambda: open(p, 'wb'), lambda: os.replace(p + '.new', p),\n"
                "            lambda: os.remove(p)):\n"
                "    try:\n        act()\n    except PermissionError:\n        print('refused')\n")
        real, seen = os.fstat, []

        def fstat(fd):
            seen.append(subprocess.run([sys.executable, "-c", code, str(self.config)],
                                       capture_output=True, text=True, timeout=60).stdout.split())
            return real(fd)
        with patch.object(setup.os, "fstat", fstat):
            setup.change(self.config, self.block, False)
        self.assertEqual(seen[0], ["refused"] * 4)
        self.assertEqual(self.config.read_bytes(), original)
        with self.config.open("ab"), patch.object(setup.time, "sleep"), self.assertRaises(ValueError) as caught:
            setup.change(self.config, self.block, True)
        self.assertIn("别的程序正开着", str(caught.exception))
        self.assertEqual(self.config.read_bytes(), original)

    def test_linked_config_is_written_in_place(self):
        target = self.home / "dotfiles.toml"
        target.write_bytes(ORIGINALS["crlf"])
        try:
            self.config.symlink_to(target)
        except OSError:
            self.skipTest("这台电脑不许建链接")
        setup.change(self.config, self.block, True)
        self.assertTrue(self.config.is_symlink())
        self.assertEqual(target.read_bytes(), ORIGINALS["crlf"] + self.block.encode())
        setup.change(self.config, self.block, False)
        self.assertEqual(target.read_bytes(), ORIGINALS["crlf"])


@unittest.skipIf(sys.version_info < (3, 11), "自动装卸需要 tomllib")
class CodexSetupAdviceTest(unittest.TestCase):
    """已经登记过时的报错：照着做真的能装上；没有命令能撤的，不给命令。

    命令真的放进 PowerShell（别的系统是 sh）里跑，用户主目录换成临时的，碰不到真的 Codex 设置。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.user = self.tmp / "user"
        self.user.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k != "CODEX_HOME"}
        self.env.update(USERPROFILE=str(self.user), HOME=str(self.user), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        self.python, self.script = sys.executable, Path(setup.__file__).resolve()

    def run_setup(self, home, *args):
        r = subprocess.run([str(self.python), str(self.script), *args], env=dict(self.env, CODEX_HOME=str(home)),
                           capture_output=True, encoding="utf-8", timeout=60)
        return r.returncode, r.stdout + r.stderr

    def paste(self, line):
        if sys.platform == "win32":
            shell = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + line + "; exit $LASTEXITCODE"]
        else:
            shell = ["sh", "-c", line]
        r = subprocess.run(shell, env=self.env, capture_output=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(r.returncode, 0, line + r.stdout + r.stderr)

    def follow(self, home, before, after):
        home.mkdir(parents=True, exist_ok=True)
        config, original = home / "config.toml", ORIGINALS["crlf"]
        config.write_bytes(original)
        self.assertEqual(self.run_setup(home, "install", *before)[0], 0)
        installed = config.read_bytes()
        code, said = self.run_setup(home, "install", *after)
        self.assertNotEqual(code, 0)
        self.assertEqual(config.read_bytes(), installed)
        self.assertIn("参数不同", said)
        self.paste(said.rstrip().splitlines()[-1].strip())
        self.assertEqual(config.read_bytes(), original)
        self.assertEqual(self.run_setup(home, "install", *after)[0], 0)
        self.assertEqual(self.run_setup(home, "remove", *after)[0], 0)
        self.assertEqual(config.read_bytes(), original)
        return said

    def test_following_the_message_works(self):
        default = self.user / ".codex"
        for before, after in (
                ([], ["--ask"]),
                (["--ask"], []),
                (["--port", "18793"], ["--port", "18793", "--ask"]),
                (["--port", "18793"], ["--ask"]),
                (["--name", "paper"], ["--name", "paper", "--ask"]),
                (["--name=-p"], ["--name=-p", "--ask"]),
                (["--name", "paper", "--port", "18793", "--ask"], ["--name", "paper"])):
            with self.subTest(before=before, after=after):
                self.assertNotIn("--codex-home", self.follow(default, before, after))
        self.assertIn("--codex-home", self.follow(self.tmp / "别处 $x's", [], ["--ask"]))

    def test_following_the_message_works_from_an_awkward_folder(self):
        """仓库和它的 Python 都在带空格、中文、$ 的文件夹里。"""
        repo = self.tmp / "我的 $repo"
        tools = repo / "inkthink" / "tools"
        tools.mkdir(parents=True)
        self.script = tools / "codex_setup.py"
        self.script.write_bytes(Path(setup.__file__).read_bytes())
        for rel in setup.FILES:
            target = repo / ".agents" / "skills" / "ink" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((setup.SKILL / rel).read_bytes())
        venv = repo / "inkthink" / ".venv"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True, timeout=120)
        self.python = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        self.follow(self.user / ".codex", [], ["--ask"])

    def advice(self, config_bytes, name="trial", port=8793, approve=False):
        path = self.tmp / "config.toml"
        path.write_bytes(config_bytes)
        with self.assertRaises(ValueError) as caught:
            setup.change(path, setup.registration(name, port, approve), True)
        self.assertEqual(path.read_bytes(), config_bytes)
        return str(caught.exception)

    def test_no_command_when_remove_would_fail(self):
        old = setup.registration("trial", 8793, True).encode()
        cases = {
            "手动登记的": (b"[mcp_servers.trial]\ncommand = 'x'\n", "第 1 行起"),
            "后面又有别的设置": (b"a = 1\n" + old + OTHER, "第 3 行到第 9 行"),
            "改过": (old.replace(b"300", b"600"), "改过"),
            "原来就坏的": (b"a = 1\nb = \n", "第 2 行"),
            "半截": (b"a = 1\n" + old[:60], "第 3 行起是没写完的"),
            "内联表": (b"mcp_servers = {}\n", "手动登记"),
            "Python 不在了": (setup.registration("trial", 8793, True, str(self.tmp / "gone.exe")).encode(), "已经不在原处了"),
            "不是标准位置": (setup.registration("trial", 8793, True, None, str(setup.SKILL.parents[2] / "inkthink" / "other.py"))
                       .encode(), "已经不在原处了"),
            "仓库不在了": (setup.registration("trial", 8793, True, None, str(self.tmp / "gone" / "mcp_server.py")).encode(),
                      "已经不在原处了"),
        }
        for label, (data, expected) in cases.items():
            with self.subTest(label):
                said = self.advice(data)
                self.assertIn(expected, said)
                self.assertIn("未改", said)
                self.assertNotIn(" remove ", said)

    def test_deleting_the_lines_it_names_works(self):
        """不在末尾的那种：照报的行号删掉，别的设置都在，再装就成功。"""
        old = setup.registration("trial", 8793, True).encode()
        said = self.advice(b"a = 1\n" + old + OTHER)
        first, last = (int(n) for n in setup.re.search(r"第 (\d+) 行到第 (\d+) 行", said).groups())
        path = self.tmp / "config.toml"
        lines = path.read_bytes().splitlines(keepends=True)
        path.write_bytes(b"".join(lines[:first - 1] + lines[last:]))
        self.assertEqual(path.read_bytes(), b"a = 1\n\n" + OTHER)
        setup.change(path, setup.registration("trial", 8793, False), True)
        # 后面别处也有一行同样的注释：照对上的那一段数，不多删
        said = self.advice(b"a = 1" + old + OTHER + b"# ThinkPaper end trial\n")
        self.assertIn("第 2 行到第 8 行", said)

    def test_command_line(self):
        line = lambda *a: setup.command_line(a, True)  # noqa: E731
        self.assertEqual(line(r"C:\repo\python.exe", "a@b", "--port", 80), r"C:\repo\python.exe a@b --port 80")
        self.assertEqual(line(r"C:\my repo\python.exe", r"D:\R&D\x"), r'& "C:\my repo\python.exe" "D:\R&D\x"')
        self.assertEqual(line(r"C:\$a's\python.exe"), r"& 'C:\$a''s\python.exe'")
        self.assertEqual(setup.command_line(["/a b/python", "x"], False), "'/a b/python' x")
