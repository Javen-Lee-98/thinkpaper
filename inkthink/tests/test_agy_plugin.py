"""验证平台登记、生成件入口、跨平台 Python 路径绑定和临时主目录里的安装、备份与彻底卸载。"""
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import agy_plugin
from agybridge import mcp


def read(path):
    return json.loads(path.read_text("utf-8"))


class AgyPluginTest(unittest.TestCase):
    STARTERS = ("hooks.json", "mcp_config.json", "sidecars/bridge/sidecar.json")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "临时用户"
        self.state = self.tmp / "状态"
        self.dest = agy_plugin.build(self.tmp / "生成件", system="nt", python="python", version=(3, 12, 0))
        self.folder = self.home / ".gemini" / "config"
        self.plugin = self.folder / "plugins" / "inkpad"
        self.backups = self.state / "backups"
        self.config = self.folder / "config.json"
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
                        INKPAD_AGENTAPI=str(self.tmp / "模拟程序"), INKPAD_AGY_STATE=str(self.state),
                        INKPAD_URL="http://127.0.0.1:0")

    def run_script(self, script, *args, data=None):
        raw = json.dumps(data, ensure_ascii=False).encode() if data is not None else b""
        return subprocess.run([sys.executable, str(script), *args], input=raw, capture_output=True,
                              env=self.env, cwd=self.tmp, timeout=15)

    def cli(self, cmd, *args):
        return self.run_script(ROOT / "tools" / "agy_plugin.py", cmd, "--home", str(self.home), *args)

    def test_manifest_logo_and_bilingual_skill(self):
        manifest = read(self.dest / "plugin.json")
        self.assertEqual((manifest["name"], manifest["version"]), ("inkpad", "0.2.0"))
        for k in ("$schema", "description", "displayName", "license", "keywords", "logo", "suggestedPrompts"):
            self.assertTrue(manifest[k], k)
        self.assertTrue((self.dest / manifest["logo"]).is_file())
        skill = self.dest / "skills" / "ink" / "SKILL.md"
        _, meta, body = skill.read_text("utf-8").split("---\n")
        self.assertIn("name: ink\n", meta)
        self.assertIn("description: >-\n", meta)
        desc = meta.split("description:", 1)[1]
        for term in ("/ink", "接上草稿纸", "看草稿纸", "ThinkPaper", "scratchpad", "handwriting"):
            self.assertIn(term, desc)
        self.assertEqual(set(re.findall(r"\x60(ink_[a-z]+)\x60", body)), {t["name"] for t in mcp.TOOLS})

    def test_reply_examples_match_schema(self):
        skill = (self.dest / "skills" / "ink" / "SKILL.md").read_text("utf-8")
        args = json.loads(re.search(r"```json\s+(.*?)```", skill, re.S)[1])
        schema = next(t["inputSchema"] for t in mcp.TOOLS if t["name"] == "ink_reply")
        self.assertEqual(set(args), {"submission", "items"})
        self.assertTrue(set(args) <= schema["properties"].keys())
        self.assertIsInstance(args["submission"], str)
        long_item = json.loads(re.search(r'`(\{"type": "write".*?\})`', skill)[1])
        items = args["items"] + [long_item]
        self.assertEqual([i["type"] for i in items], ["read", "note", "write"])
        props = schema["properties"]["items"]["items"]["properties"]
        for item in items:
            keys = {"type", "anchor", "text"}
            if item["type"] == "write":
                keys.add("q")
            self.assertEqual(set(item), keys)
            self.assertIn(item["type"], props["type"]["enum"])
            for k, v in item.items():
                self.assertEqual(props[k]["type"], "string")
                self.assertIsInstance(v, str)

    def test_platform_entries(self):
        (name, group), = read(self.dest / "hooks.json").items()
        self.assertEqual(name, "inkpad-lifecycle")
        self.assertIs(group["enabled"], True)
        events = set(group) - {"enabled"}
        self.assertEqual(events, {"PreInvocation", "PreToolUse", "PostToolUse", "Stop"})
        for event in events:
            entry, = group[event]
            if event in ("PreToolUse", "PostToolUse"):
                matcher = "read_file" if event == "PreToolUse" else "write_file|edit_file|run_command|.*ink_import|.*ink_edit"
                self.assertEqual(entry["matcher"], matcher)
                entry, = entry["hooks"]
            self.assertEqual(entry["type"], "command")
            self.assertEqual(entry["command"], "python scripts/hook.py " + event)
            self.assertGreater(entry["timeout"], 0)
        self.assertEqual(read(self.dest / "mcp_config.json"), {"mcpServers": {"paper": {
            "command": "python", "args": ["${PLUGIN_ROOT}/scripts/mcp_server.py"], "timeoutSeconds": 300}}})
        side = read(self.dest / "sidecars/bridge/sidecar.json")
        self.assertEqual((side["display_name"], side["command"], side["args"], side["restart_policy"]),
                         ("ThinkPaper Bridge", "python", ["bridge.py"], "always"))
        self.assertIs(side["has_web_ui"], True)
        self.assertEqual(side["ui_config"]["views"][0]["entrypoint"], "SIDECAR_UI_ENTRYPOINT_AUX_PANE")
        self.assertEqual(side["ui_config"]["views"][0]["path"], "/")
        self.assertTrue(side["description"])

    def test_windows_writes_exact_python_and_quotes_spaces_for_cmd(self):
        """Windows 上也写入明确的 Python 绝对路径，hooks.json 路径含空格时用双引号（适配 cmd /c），另两份不加引号。"""
        for k, (py, quoted) in enumerate((
            (r"E:\inkthink\.venv\Scripts\python.exe", r"E:\inkthink\.venv\Scripts\python.exe"),
            (r"E:\my folder\inkthink\.venv\Scripts\python.exe", r'"E:\my folder\inkthink\.venv\Scripts\python.exe"'),
        )):
            with self.subTest(python=py):
                dest = agy_plugin.build(self.tmp / f"win-{k}", system="nt", python=py, version=(3, 12, 0))
                hooks = read(dest / "hooks.json")["inkpad-lifecycle"]
                for event in ("PreInvocation", "PreToolUse", "PostToolUse", "Stop"):
                    entry, = hooks[event]
                    if "hooks" in entry:
                        entry, = entry["hooks"]
                    self.assertEqual(entry["command"], f"{quoted} scripts/hook.py {event}")
                self.assertEqual(read(dest / "mcp_config.json")["mcpServers"]["paper"]["command"], py)
                self.assertEqual(read(dest / "sidecars/bridge/sidecar.json")["command"], py)
        # 在真正的 Windows cmd /c 上验证带引号的绝对路径钩子确实能跑通
        if os.name == "nt":
            dest = agy_plugin.build(self.tmp / "win-live", system="nt", python=sys.executable, version=sys.version_info)
            cmd = read(dest / "hooks.json")["inkpad-lifecycle"]["PreToolUse"][0]["hooks"][0]["command"]
            run = subprocess.run(["cmd", "/c", cmd], cwd=dest, env=self.env,
                                 input=b'{"conversationId":"plain","toolCall":{"name":"read_file"}}',
                                 capture_output=True, timeout=15)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout), {"decision": "allow"})

    def posix_build(self, folder, python):
        return agy_plugin.build(self.tmp / folder, system="posix", python=python, version=(3, 10, 0))

    def test_mac_linux_write_the_python_that_built_the_plugin(self):
        """Mac、Linux 上同样写入明确路径；钩子走 sh -c 用 shlex.quote，另两份不加引号。"""
        for k, (python, quoted) in enumerate((("/opt/tp/.venv/bin/python", "/opt/tp/.venv/bin/python"),
                                              ("/opt/my tp/.venv/bin/python", "'/opt/my tp/.venv/bin/python'"))):
            with self.subTest(python=python):
                dest = self.posix_build(f"生成件 {k}", python)
                hooks = read(dest / "hooks.json")
                group = hooks["inkpad-lifecycle"]
                for event in ("PreInvocation", "PreToolUse", "PostToolUse", "Stop"):
                    entry, = group[event]
                    if "hooks" in entry:
                        entry, = entry["hooks"]
                    self.assertEqual(entry["command"], f"{quoted} scripts/hook.py {event}")
                    self.assertEqual(shlex.split(entry["command"]), [python, "scripts/hook.py", event])
                    entry["command"] = "python scripts/hook.py " + event
                self.assertEqual(hooks, read(agy_plugin.TEMPLATE / "hooks.json"))
                config = read(dest / "mcp_config.json")
                self.assertEqual(config["mcpServers"]["paper"]["command"], python)
                config["mcpServers"]["paper"]["command"] = "python"
                self.assertEqual(config, read(agy_plugin.TEMPLATE / "mcp_config.json"))
                side = read(dest / "sidecars/bridge/sidecar.json")
                self.assertEqual(side["command"], python)
                side["command"] = "python"
                self.assertEqual(side, read(agy_plugin.TEMPLATE / "sidecars/bridge/sidecar.json"))
                self.assertEqual(read(dest / "settings.json"), {"root": str(ROOT)})
        dest = self.posix_build("就叫 python", "python")
        for name in self.STARTERS:
            self.assertEqual((dest / name).read_bytes(), (agy_plugin.TEMPLATE / name).read_bytes(), name)

    def test_resolve_python_prefers_repo_venv_when_run_with_system_python(self):
        """系统 Python 运行时若仓库已有 .venv 且 >=3.10，优先写入 .venv Python；已在某个 venv 里时沿用 sys.executable。"""
        fake_root = self.tmp / "fake-ink"
        venv_py = fake_root / ".venv" / "Scripts" / "python.exe"
        venv_py.parent.mkdir(parents=True)
        venv_py.write_bytes(b"")
        with mock.patch.object(sys, "prefix", sys.base_prefix), \
             mock.patch.object(agy_plugin, "_probe_python_version", return_value=(3, 12)):
            self.assertEqual(agy_plugin.resolve_python(fake_root, system="nt"), str(venv_py))
        with mock.patch.object(sys, "prefix", "/other/venv"), \
             mock.patch.object(sys, "base_prefix", "/usr"), \
             mock.patch.object(sys, "executable", "/other/venv/bin/python"), \
             mock.patch.object(sys, "version_info", (3, 12, 0)):
            self.assertEqual(agy_plugin.resolve_python(fake_root, system="posix"), "/other/venv/bin/python")

    def test_refuse_without_a_usable_python_on_both_windows_and_posix(self):
        """Windows 与 POSIX 都拒绝空的 sys.executable 或低于 3.10 的 Python，输出目录不留半成品。"""
        out = self.tmp / "不生成"
        for system in ("nt", "posix"):
            with self.subTest(system=system):
                with mock.patch.object(sys, "executable", None):
                    with self.assertRaisesRegex(ValueError, "sys.executable 是空的"):
                        agy_plugin.build(out, system=system, python="", version=(3, 12))
                with self.assertRaisesRegex(ValueError, r"3\.10 或更新.*现在用的是 3\.9"):
                    agy_plugin.build(out, system=system, python="py39", version=(3, 9, 6))
                with self.assertRaisesRegex(ValueError, r"现在用的是 3\.9"):
                    agy_plugin.change_install(self.home, True, system=system, python="py39", version=(3, 9, 6))
        self.assertFalse((out / "inkpad").exists())
        self.assertFalse((self.home / ".gemini").exists())

    def test_changed_template_is_not_half_rewritten(self):
        for name, change in (("hooks.json", lambda t: t.replace('"python scripts/hook.py Stop"', '"py scripts/hook.py Stop"')),
                             ("mcp_config.json", lambda t: t.replace('"command": "python"', '"command": "python3"')),
                             ("sidecars/bridge/sidecar.json", lambda t: t.replace('"command": "python",', ''))):
            with self.subTest(name=name):
                template = self.tmp / ("模板 " + name.replace("/", "-"))
                shutil.copytree(agy_plugin.TEMPLATE, template)
                path = template / name
                path.write_text(change(path.read_text("utf-8")), "utf-8", newline="\n")
                out = self.tmp / ("半改 " + name.replace("/", "-"))
                with mock.patch.object(agy_plugin, "TEMPLATE", template), \
                     self.assertRaisesRegex(ValueError, "写法和预期的不一样"):
                    self.posix_build(out.name, "/opt/tp/.venv/bin/python")
                self.assertFalse((out / "inkpad").exists())

    def test_build_settings_and_no_overwrite(self):
        self.assertFalse((agy_plugin.TEMPLATE / "settings.json").exists())
        self.assertEqual(read(self.dest / "settings.json"), {"root": str(ROOT)})
        self.assertTrue((ROOT / "agybridge" / "bridge.py").is_file())
        with self.assertRaises(FileExistsError):
            agy_plugin.build(self.dest.parent, python="python", version=(3, 12))
        dest = agy_plugin.build(
            self.tmp / "自定地址",
            url="http://user:password@192.0.2.7:9000/p?k=secret#fragment",
            ai="Antigravity",
            python="python",
            version=(3, 12),
        )
        self.assertEqual(read(dest / "settings.json"),
                         {"root": str(ROOT), "url": "http://192.0.2.7:9000", "ai": "Antigravity"})

    def test_missing_or_wrong_settings(self):
        for settings in (None, {"root": str(self.tmp)}, {"root": str(self.tmp / "不存在")}):
            path = self.dest / "settings.json"
            if settings is None:
                path.unlink()
            else:
                agy_plugin.write_json(path, settings)
            run = self.run_script(self.dest / "scripts/hook.py", "PreInvocation", data={})
            self.assertEqual((run.returncode, json.loads(run.stdout), run.stderr), (0, {}, b""))
            run = self.run_script(self.dest / "scripts/hook.py", "PreToolUse", data={})
            self.assertEqual((run.returncode, json.loads(run.stdout), run.stderr), (0, {"decision": "allow"}, b""))
            for script in ("scripts/mcp_server.py", "sidecars/bridge/bridge.py"):
                run = self.run_script(self.dest / script)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("插件设置", run.stderr.decode("utf-8"))

    def test_generated_hook(self):
        run = self.run_script(self.dest / "scripts/hook.py", "PreToolUse", data={
            "conversationId": "普通对话", "toolCall": {"name": "read_file", "args": {"path": "普通文件"}}})
        self.assertEqual((run.returncode, json.loads(run.stdout)), (0, {"decision": "allow"}))
        self.assertFalse(self.state.exists())

    def test_wrapper_reload_and_arguments(self):
        pkg = self.tmp / "仓库" / "agybridge"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").touch()
        (pkg / "common.py").write_text("value = 1\n", "utf-8")
        (pkg / "bridge.py").write_text(
            "from . import common\nimport sys, os\nfrom pathlib import Path\n"
            "if not _RELOADING:\n"
            "    Path(common.__file__).write_text('value = 2345\\n', encoding='utf-8')\n"
            "    sys.exit(75)\n"
            "print(common.value, os.environ['INKPAD_URL'], os.environ.get('INKPAD_AI', ''), sys.argv[1])\nsys.exit(9)\n",
            "utf-8",
        )
        agy_plugin.write_json(self.dest / "settings.json",
                              {"root": str(pkg.parent), "url": "http://example.invalid", "ai": "Antigravity"})
        run = self.run_script(self.dest / "sidecars/bridge/bridge.py", "保留参数")
        self.assertEqual(run.returncode, 9, run.stderr)
        self.assertEqual(run.stdout.decode().strip(), "2345 http://127.0.0.1:0 Antigravity 保留参数")

    def fake_repo(self, **modules):
        pkg = self.tmp / "仓库" / "agybridge"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").touch()
        for name, text in modules.items():
            (pkg / f"{name}.py").write_text(text, "utf-8")
        agy_plugin.write_json(self.dest / "settings.json", {"root": str(pkg.parent)})
        return pkg

    def test_hook_that_cannot_load_still_answers_the_platform(self):
        self.fake_repo(hook="import 没有这个模块\n")
        run = self.run_script(self.dest / "scripts/hook.py", "PreInvocation", data={"conversationId": "对话"})
        self.assertEqual((run.returncode, json.loads(run.stdout)), (0, {}))

    def test_bridge_that_crashes_is_started_again_as_a_fresh_start(self):
        self.fake_repo(bridge=(
            "import sys\nfrom pathlib import Path\n"
            "mark = Path(__file__).with_name('试过了')\n"
            "if not mark.exists():\n"
            "    mark.touch()\n"
            "    raise RuntimeError('第一次出错')\n"
            "print(_RELOADING)\nsys.exit(9)\n"))
        run = self.run_script(self.dest / "sidecars/bridge/bridge.py")
        self.assertEqual(run.returncode, 9, run.stderr)
        self.assertEqual(run.stdout.decode().strip(), "False")
        self.assertIn("RuntimeError", run.stderr.decode("utf-8"))
        self.assertNotIn("第一次出错", run.stderr.decode("utf-8"))

    def test_install_preserves_sidecar_fields_and_uninstall_leaves_zero_gemini_leftovers(self):
        """安装保留平台自带的 sidecar 字段、自动启用插件，备份放在状态目录；卸载后 ~/.gemini 里不留任何草稿纸文件或配置。"""
        self.plugin.mkdir(parents=True)
        (self.plugin / "原有文件").touch()
        # 模拟旧版遗留在 ~/.gemini/config 里的备份
        legacy_dir = self.folder / "inkpad-backups" / "inkpad.bak-old"
        legacy_dir.mkdir(parents=True)
        (legacy_dir / "old.txt").touch()
        (self.folder / "config.json.bak-inkpad-old").write_text("{}", "utf-8")
        # 模拟旧版单独登记的 mcp_config.json
        agy_plugin.write_json(self.folder / "mcp_config.json", {"mcpServers": {"inkpad": {"command": "python"}}})

        prior = {
            "中文": [1, True],
            "sidecars": {
                "别的桥": {"enabled": False},
                "inkpad/bridge": {"enabled": False, "projectId": "p-123", "schemaVersion": 1},
            },
            "plugins": {"别的插件": {}, "inkpad": {"enabled": False}},
        }
        agy_plugin.write_json(self.config, prior)
        before = self.config.read_bytes()

        run = self.cli("install", "--url", "http://192.0.2.7:9000/?k=SECRETCODE")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn(b"SECRETCODE", run.stdout + run.stderr + (self.plugin / "settings.json").read_bytes())
        self.assertIn("agy mcp remove inkpad", run.stdout.decode("utf-8"))
        # 备份在状态目录里，不污染 plugins/
        self.assertEqual(len(list(self.backups.glob("inkpad.bak-*/原有文件"))), 1)
        self.assertEqual([p.name for p in self.plugin.parent.iterdir()], ["inkpad"])
        cfg_baks = list(self.backups.glob("config.json.bak-inkpad-*"))
        self.assertEqual([p.read_bytes() for p in cfg_baks], [before])
        # sidecar 原有的 projectId/schemaVersion 被保留，plugins.inkpad 自动启用
        expected = json.loads(before)
        expected["sidecars"]["inkpad/bridge"]["enabled"] = True
        expected["plugins"]["inkpad"]["enabled"] = True
        self.assertEqual(read(self.config), expected)

        # 卸载：插件、登记和旧版残留备份全部清干净
        run = self.cli("uninstall")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse(self.plugin.exists())
        self.assertFalse((self.folder / "inkpad-backups").exists())
        self.assertEqual(list(self.folder.glob("config.json.bak-inkpad-*")), [])
        del prior["plugins"]["inkpad"]
        del prior["sidecars"]["inkpad/bridge"]
        self.assertEqual(read(self.config), prior)
        # 确认整个 ~/.gemini 里不再有任何名为 inkpad 的文件或文件夹（除了测试里手动建的 mcp_config.json）
        leftovers = [p for p in (self.home / ".gemini").rglob("*") if "inkpad" in p.name.lower()]
        self.assertEqual(leftovers, [])

    def test_plugin_folder_in_use_is_replaced_in_place(self):
        (self.plugin / "skills" / "old").mkdir(parents=True)
        (self.plugin / "skills" / "old" / "SKILL.md").write_text("旧技能", "utf-8")
        (self.plugin / "plugin.json").write_text('{"name": "inkpad", "version": "0.1.0"}', "utf-8")
        agy_plugin.write_json(self.config, {"plugins": {"inkpad": {"enabled": False}}})
        real_rename = Path.rename
        real_rmtree = shutil.rmtree

        def rename(path, target):
            if (path.name, path.parent.name) == ("inkpad", "plugins"):
                raise PermissionError(5, "Access is denied")
            return real_rename(path, target)

        def rmtree(path, *a, **kw):
            p = Path(path)
            if (p.name, p.parent.name) == ("inkpad", "plugins"):
                raise PermissionError(5, "Access is denied")
            return real_rmtree(path, *a, **kw)

        with mock.patch.dict(os.environ, INKPAD_AGY_STATE=str(self.state)), \
             mock.patch.object(Path, "rename", rename), \
             mock.patch.object(shutil, "rmtree", rmtree):
            self.assertIs(agy_plugin.change_install(self.home, True, python="python", version=(3, 12)), True)
            backup, = self.backups.glob("inkpad.bak-*")
            self.assertEqual([p.name for p in self.plugin.parent.iterdir()], ["inkpad"])
            self.assertEqual((backup / "skills" / "old" / "SKILL.md").read_text("utf-8"), "旧技能")
            self.assertEqual(read(self.plugin / "plugin.json")["version"], "0.2.0")
            self.assertFalse((self.plugin / "skills" / "old").exists())
            self.assertEqual(read(self.config), {"plugins": {"inkpad": {"enabled": True}},
                                                 "sidecars": {"inkpad/bridge": {"enabled": True}}})
            self.assertIs(agy_plugin.change_install(self.home, False), True)
            self.assertTrue((self.plugin / "settings.json").is_file())
            self.assertEqual(read(self.config), {"plugins": {}, "sidecars": {}})

    def snapshot(self, folder):
        return {p.relative_to(folder).as_posix(): (p.read_bytes() if p.is_file() else None)
                for p in folder.rglob("*")}

    def test_uninstall_leaves_busy_plugin_folder_whole(self):
        """Antigravity 占着插件文件夹（改名报 PermissionError）时，卸载一个文件都不删，只撤登记。"""
        shutil.copytree(self.dest, self.plugin)
        agy_plugin.write_json(self.config, {"plugins": {"inkpad": {"enabled": True}, "别的": {}},
                                            "sidecars": {"inkpad/bridge": {"enabled": True}}})
        before = self.snapshot(self.plugin)
        self.assertGreater(len(before), 5)
        real_rename = Path.rename

        def rename(path, target):
            if (Path(path).name, Path(path).parent.name) == ("inkpad", "plugins"):
                raise PermissionError(32, "The process cannot access the file")
            return real_rename(path, target)

        with mock.patch.dict(os.environ, INKPAD_AGY_STATE=str(self.state)), \
             mock.patch.object(Path, "rename", rename):
            self.assertIs(agy_plugin.change_install(self.home, False), True)
        self.assertEqual(self.snapshot(self.plugin), before)
        self.assertEqual(read(self.config), {"plugins": {"别的": {}}, "sidecars": {}})
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith(".")], [])
        # 退出 Antigravity 以后再卸一次，就删干净了
        run = self.cli("uninstall")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse(self.plugin.exists())
        self.assertEqual([p for p in (self.home / ".gemini").rglob("*") if "inkpad" in p.name.lower()], [])

    def test_uninstall_moves_plugin_away_whole_even_if_some_files_stick(self):
        """改名成了、删的时候有文件删不掉：插件文件夹整个已不在 plugins/ 里，剩下的在一个改了名的文件夹里，
        卸载报出来；下次卸载把它清掉。"""
        shutil.copytree(self.dest, self.plugin)
        agy_plugin.write_json(self.config, {"plugins": {"inkpad": {"enabled": True}}})
        real_rmtree = shutil.rmtree
        stuck = []

        def rmtree(path, *a, **kw):
            p = Path(path)
            if p.name.startswith(agy_plugin.TRASH_PREFIX) and not stuck:
                stuck.append(p.name)
                (p / "plugin.json").unlink()  # 删掉一部分，剩下的删不掉
                return None
            return real_rmtree(path, *a, **kw)

        out = io.StringIO()
        with mock.patch.dict(os.environ, INKPAD_AGY_STATE=str(self.state)), \
             mock.patch.object(shutil, "rmtree", rmtree), contextlib.redirect_stdout(out):
            code = agy_plugin.main(["uninstall", "--home", str(self.home)])
        self.assertEqual(code, 0)
        self.assertIn("有些文件删不掉", out.getvalue())
        self.assertFalse(self.plugin.exists())
        self.assertEqual([p.name for p in agy_plugin._leftover_trash(self.folder)], stuck)
        self.assertEqual(read(self.config), {"plugins": {}})
        run = self.cli("uninstall")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(agy_plugin._leftover_trash(self.folder), [])

    def test_install_clears_trash_left_by_an_earlier_uninstall(self):
        stale = self.folder / f"{agy_plugin.TRASH_PREFIX}20261211-000000-000000"
        (stale / "scripts").mkdir(parents=True)
        (stale / "scripts" / "hook.py").write_text("# 剩下的", "utf-8")
        run = self.cli("install")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse(stale.exists())
        self.assertTrue((self.plugin / "plugin.json").is_file())

    def test_uninstall_puts_plugin_back_when_config_cannot_be_written(self):
        shutil.copytree(self.dest, self.plugin)
        agy_plugin.write_json(self.config, {"plugins": {"inkpad": {"enabled": True}}})
        before, config_before = self.snapshot(self.plugin), self.config.read_bytes()
        with mock.patch.dict(os.environ, INKPAD_AGY_STATE=str(self.state)), \
             mock.patch.object(agy_plugin.os, "replace", side_effect=PermissionError(5, "Access is denied")):
            with self.assertRaises(PermissionError):
                agy_plugin.change_install(self.home, False)
        self.assertEqual(self.snapshot(self.plugin), before)
        self.assertEqual(self.config.read_bytes(), config_before)
        self.assertEqual(agy_plugin._leftover_trash(self.folder), [])

    def test_install_without_config_and_dry_run(self):
        dry = self.cli("install", "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertFalse((self.home / ".gemini").exists())
        run = self.cli("install")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(read(self.config), {
            "sidecars": {"inkpad/bridge": {"enabled": True}},
            "plugins": {"inkpad": {"enabled": True}},
        })
        self.assertFalse(list(self.backups.glob("config.json.bak*")))
        self.assertEqual(read(self.plugin / "mcp_config.json")["mcpServers"]["paper"]["command"], sys.executable)

    def test_invalid_config_leaves_everything_intact(self):
        self.plugin.mkdir(parents=True)
        self.config.write_bytes(b'{"broken":')
        before = set(self.folder.rglob("*"))
        for cmd in ("install", "uninstall"):
            run = self.cli(cmd)
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(set(self.folder.rglob("*")), before)
            self.assertEqual(self.config.read_bytes(), b'{"broken":')
