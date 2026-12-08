"""验证平台登记、生成件入口和临时主目录里的安装、备份与卸载。"""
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
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "临时用户"
        self.dest = agy_plugin.build(self.tmp / "生成件", system="nt")  # 按 Windows 的样子生成（不看跑测试的是什么系统）
        self.folder = self.home / ".gemini" / "config"
        self.plugin = self.folder / "plugins" / "inkpad"
        self.backups = self.folder / "inkpad-backups"
        self.config = self.folder / "config.json"
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
                        INKPAD_AGENTAPI=str(self.tmp / "模拟程序"), INKPAD_AGY_STATE=str(self.tmp / "状态"),
                        INKPAD_URL="http://127.0.0.1:0")

    def run_script(self, script, *args, data=None):
        raw = json.dumps(data, ensure_ascii=False).encode() if data is not None else b""
        return subprocess.run([sys.executable, str(script), *args], input=raw, capture_output=True,
                              env=self.env, cwd=self.tmp, timeout=15)

    def cli(self, cmd, *args):
        return self.run_script(ROOT / "tools" / "agy_plugin.py", cmd, "--home", str(self.home), *args)

    def test_manifest_and_skill(self):
        manifest = read(self.dest / "plugin.json")
        self.assertEqual((manifest["name"], manifest["version"]), ("inkpad", "0.2.0"))
        for k in ("$schema", "description", "displayName", "license", "keywords"):
            self.assertTrue(manifest[k])
        skill = self.dest / "skills" / "ink" / "SKILL.md"
        _, meta, body = skill.read_text("utf-8").split("---\n")
        self.assertIn("name: ink\n", meta)
        self.assertIn("description: >-\n", meta)
        for term in ("/ink", "接上草稿纸", "看草稿纸"):
            self.assertIn(term, meta.split("description:", 1)[1])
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
        self.assertTrue(side["description"])

    STARTERS = ("hooks.json", "mcp_config.json", "sidecars/bridge/sidecar.json")  # 平台读的、写着怎么启动 Python 的三份

    def test_windows_files_are_the_template_byte_for_byte(self):
        """Windows 上用户每天在用、在真窗口里验过的样子：三份文件和模板逐字节一样，照旧写 python。"""
        for name in self.STARTERS:
            self.assertEqual((self.dest / name).read_bytes(), (agy_plugin.TEMPLATE / name).read_bytes(), name)

    def posix_build(self, folder, python):
        return agy_plugin.build(self.tmp / folder, system="posix", python=python, version=(3, 10, 0))

    def test_mac_linux_write_the_python_that_built_the_plugin(self):
        """Mac、Linux 上常常只有 python3：三份文件里启动 Python 的 python 换成生成插件时那个 Python 的路径（原样）。
        钩子的命令串交给 shell，路径带空格时加引号、拆得回原路径；另两份是程序路径本身，不加引号。别的字段和模板一样。"""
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
        # 只换了 command：路径就叫 python 时，生成的三份和模板逐字节一样
        dest = self.posix_build("就叫 python", "python")
        for name in self.STARTERS:
            self.assertEqual((dest / name).read_bytes(), (agy_plugin.TEMPLATE / name).read_bytes(), name)

    def test_mac_linux_refuse_without_a_usable_python(self):
        """sys.executable 是空的、或生成插件的 Python 低于 3.10：报错，输出文件夹里不留 inkpad。"""
        out = self.tmp / "不生成"
        with mock.patch.object(sys, "executable", None):
            with self.assertRaisesRegex(ValueError, "sys.executable 是空的"):
                agy_plugin.build(out, system="posix", version=(3, 12))
        for python, version, says in (("", (3, 12), "sys.executable 是空的"),
                                      ("/usr/bin/python3", (3, 9, 6), r"3\.10 或更新.*现在用的是 3\.9。.*\.venv/bin/python tools/agy_plugin\.py install")):
            with self.subTest(python=python, version=version):
                with self.assertRaisesRegex(ValueError, says):
                    agy_plugin.build(out, system="posix", python=python, version=version)
        self.assertFalse((out / "inkpad").exists())
        # Windows 上不查：照旧生成
        self.assertTrue(agy_plugin.build(out, system="nt", python="", version=(3, 9)).is_dir())
        # 安装时也是先查：不合格就报错，用户主目录下连 .gemini 都不建
        with self.assertRaisesRegex(ValueError, r"现在用的是 3\.9"):
            agy_plugin.change_install(self.home, True, system="posix", python="/usr/bin/python3", version=(3, 9, 6))
        self.assertFalse((self.home / ".gemini").exists())
        # system 给 None 和不给一样，都按这台电脑的系统（和 build() 同一个判断）
        if os.name == "nt":
            agy_plugin.change_install(self.home, True, system=None, python="", version=(3, 9))
            agy_plugin.change_install(self.home, False)
        # 合格的：装上，插件里写的是给的那个 Python
        agy_plugin.change_install(self.home, True, system="posix", python="/opt/my tp/bin/python", version=(3, 12))
        self.assertEqual(read(self.plugin / "mcp_config.json")["mcpServers"]["paper"]["command"], "/opt/my tp/bin/python")

    def test_changed_template_is_not_half_rewritten(self):
        """模板里启动 Python 的写法变了（数目不对、不是 python 开头）：报错，不悄悄生成一份半改的。"""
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
            agy_plugin.build(self.dest.parent)
        dest = agy_plugin.build(self.tmp / "自定地址", url="http://user:password@192.0.2.7:9000/p?k=secret#fragment")
        self.assertEqual(read(dest / "settings.json"), {"root": str(ROOT), "url": "http://192.0.2.7:9000"})

    def test_missing_or_wrong_settings(self):
        for settings in (None, {"root": str(self.tmp)}, {"root": str(self.tmp / "不存在")}):
            path = self.dest / "settings.json"
            if settings is None:
                path.unlink()
            else:
                agy_plugin.write_json(path, settings)
            run = self.run_script(self.dest / "scripts/hook.py", "PreInvocation", data={})
            self.assertEqual((run.returncode, json.loads(run.stdout), run.stderr), (0, {}, b""))
            # 仓库找不到时，读文件前的钩子也要回 decision（回空的会被平台当成拒绝）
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
        self.assertFalse((self.tmp / "状态").exists())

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
            "print(common.value, os.environ['INKPAD_URL'], sys.argv[1])\nsys.exit(9)\n", "utf-8")
        agy_plugin.write_json(self.dest / "settings.json", {"root": str(pkg.parent), "url": "http://example.invalid"})
        run = self.run_script(self.dest / "sidecars/bridge/bridge.py", "保留参数")
        self.assertEqual(run.returncode, 9, run.stderr)
        self.assertEqual(run.stdout.decode().strip(), "2345 http://127.0.0.1:0 保留参数")

    def fake_repo(self, **modules):
        pkg = self.tmp / "仓库" / "agybridge"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").touch()
        for name, text in modules.items():
            (pkg / f"{name}.py").write_text(text, "utf-8")
        agy_plugin.write_json(self.dest / "settings.json", {"root": str(pkg.parent)})
        return pkg

    def test_hook_that_cannot_load_still_answers_the_platform(self):
        """仓库里的钩子载入不了（比如更新到一半）：照「什么都不做」回平台，不能卡住用户的对话。"""
        self.fake_repo(hook="import 没有这个模块\n")
        run = self.run_script(self.dest / "scripts/hook.py", "PreInvocation", data={"conversationId": "对话"})
        self.assertEqual((run.returncode, json.loads(run.stdout)), (0, {}))

    def test_bridge_that_crashes_is_started_again_as_a_fresh_start(self):
        """后台的桥载入出错不退出，过一会儿重试；没正常跑过的那次不算「重新载入」（要照新启动来，写自己的进程号）。"""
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

    def test_install_uninstall_backups(self):
        self.plugin.mkdir(parents=True)
        (self.plugin / "原有文件").touch()
        prior = {"中文": [1, True], "sidecars": {"别的桥": {"enabled": False}},
                 "plugins": {"别的插件": {}, "inkpad": {"enabled": True}}}
        agy_plugin.write_json(self.config, prior)
        before = self.config.read_bytes()
        run = self.cli("install", "--url", "http://192.0.2.7:9000/?k=SECRETCODE")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn(b"SECRETCODE", run.stdout + run.stderr + (self.plugin / "settings.json").read_bytes())
        self.assertIn(b"agy plugin enable inkpad", run.stdout)
        self.assertEqual(len(list(self.backups.glob("inkpad.bak-*/原有文件"))), 1)
        self.assertEqual([p.name for p in self.plugin.parent.iterdir()], ["inkpad"])  # 留底不能放在平台当插件读的文件夹里
        backups = list(self.folder.glob("config.json.bak-inkpad-*"))
        self.assertEqual([p.read_bytes() for p in backups], [before])
        expected = json.loads(before)
        expected["sidecars"]["inkpad/bridge"] = {"enabled": True}
        self.assertEqual(read(self.config), expected)
        installed = self.config.read_bytes()
        run = self.cli("uninstall")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(str(self.tmp / "状态"), run.stdout.decode())
        self.assertFalse(self.plugin.exists())
        self.assertEqual(len(list(self.backups.glob("inkpad.removed-*/settings.json"))), 1)
        backups = list(self.folder.glob("config.json.bak-inkpad-*"))
        self.assertCountEqual([p.read_bytes() for p in backups], [before, installed])
        del prior["plugins"]["inkpad"]
        self.assertEqual(read(self.config), prior)

    def test_plugin_folder_in_use_is_replaced_in_place(self):
        """Antigravity 开着时占着旧插件的文件夹，改不了名（在用户电脑上遇到的）：装的时候抄一份留底、原地换文件；卸的时候只撤登记。"""
        (self.plugin / "skills" / "old").mkdir(parents=True)
        (self.plugin / "skills" / "old" / "SKILL.md").write_text("旧技能", "utf-8")
        (self.plugin / "plugin.json").write_text('{"name": "inkpad", "version": "0.1.0"}', "utf-8")
        agy_plugin.write_json(self.config, {"plugins": {"inkpad": {"enabled": False}}})
        real = Path.rename

        def rename(path, target):
            if (path.name, path.parent.name) == ("inkpad", "plugins"):
                raise PermissionError(5, "Access is denied")
            return real(path, target)

        with mock.patch.object(Path, "rename", rename):
            self.assertIs(agy_plugin.change_install(self.home, True), True)
            backup, = self.backups.glob("inkpad.bak-*")
            self.assertEqual([p.name for p in self.plugin.parent.iterdir()], ["inkpad"])
            self.assertEqual((backup / "skills" / "old" / "SKILL.md").read_text("utf-8"), "旧技能")
            self.assertEqual(read(backup / "plugin.json")["version"], "0.1.0")
            self.assertEqual(read(self.plugin / "plugin.json")["version"], "0.2.0")
            self.assertFalse((self.plugin / "skills" / "old").exists())
            want = {p.relative_to(self.dest) for p in self.dest.rglob("*")}
            self.assertEqual({p.relative_to(self.plugin) for p in self.plugin.rglob("*")}, want)
            self.assertEqual(read(self.config), {"plugins": {"inkpad": {"enabled": False}},
                                                 "sidecars": {"inkpad/bridge": {"enabled": True}}})
            self.assertIs(agy_plugin.change_install(self.home, False), True)
            self.assertTrue((self.plugin / "settings.json").is_file())
            self.assertEqual(read(self.config), {"plugins": {}, "sidecars": {}})

    def test_install_without_config(self):
        self.assertEqual(self.cli("install").returncode, 0)
        self.assertEqual(read(self.config), {"sidecars": {"inkpad/bridge": {"enabled": True}}})
        self.assertFalse(list(self.folder.glob("config.json.bak*")))
        # 真装时不指定系统：Windows 上三份和模板逐字节一样；Mac、Linux 上写的是跑安装的那个 Python（只读 os.name，不改它）
        if os.name == "nt":
            for name in self.STARTERS:
                self.assertEqual((self.plugin / name).read_bytes(), (agy_plugin.TEMPLATE / name).read_bytes(), name)
        else:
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
