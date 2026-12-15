"""用本机 Codex 的技能目录核对输入框可选择的仓库入口。"""
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from tools import codex_setup


ROOT = Path(__file__).resolve().parents[2]
CODEX = shutil.which("codex.cmd" if os.name == "nt" else "codex")
SKILL_DIR = ROOT / ".agents" / "skills" / "ink"


class InkSkillTextTest(unittest.TestCase):
    """不用装 Codex 也查：技能说明里不写死试验用的登记名和端口，找不到工具时指向手册。"""

    def test_no_test_registration_or_port(self):
        for path in (SKILL_DIR / "SKILL.md", SKILL_DIR / "agents" / "openai.yaml"):
            text = path.read_text("utf-8")
            with self.subTest(path.name):
                # Codex 给 MCP 工具起的全名是 mcp__<登记名>__<工具名>，写出来就是钉死了一个登记名
                self.assertIsNone(re.search(r"mcp__[A-Za-z0-9_-]+__", text))
                self.assertIsNone(re.search(r"(?<![\w.])\d{4,5}(?![\w.])", text), "不写端口号")
                self.assertNotIn("127.0.0.1", text)
                self.assertNotIn("localhost", text)
                self.assertNotIn("_test", text)

    def test_skill_calls_ink_connect_and_points_to_manual(self):
        text = (SKILL_DIR / "SKILL.md").read_text("utf-8")
        self.assertIn("name: ink\n", text)
        self.assertIn("`ink_connect`", text)
        self.assertIn("「接别的 AI（试验）」", text)
        self.assertIn("重开这个对话", text)
        manual = (ROOT / "inkthink" / "README.md").read_text("utf-8")
        self.assertIn("## 接别的 AI（试验）", manual)


@unittest.skipUnless(CODEX, "本机未安装 Codex CLI")
class InkSkillTest(unittest.TestCase):
    def test_repo_skill_is_selectable(self):
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / "config.toml").write_text(
                f'[projects.{json.dumps(str(ROOT))}]\ntrust_level = "trusted"\n', encoding="utf-8")
            self.assert_skill(ROOT, Path(home), "repo", ROOT / ".agents" / "skills" / "ink")

    @unittest.skipIf(sys.version_info < (3, 11), "自动装卸需要 tomllib")
    def test_installed_skill_is_selectable_in_unrelated_project(self):
        with tempfile.TemporaryDirectory() as temp:
            home, project = Path(temp) / "home", Path(temp) / "other-project"
            home.mkdir()
            project.mkdir()
            config = home / "config.toml"
            config.write_bytes(b"")
            block = codex_setup.registration("paper_test", 8793, False)
            codex_setup.setup(home, "paper_test", block, True)
            self.assert_skill(project, home, "user", home / "skills" / "ink")
            codex_setup.setup(home, "paper_test", block, False)
            self.assert_skill(project, home, None, None)

    def assert_skill(self, project, home, scope, folder):
        with subprocess.Popen([CODEX, "app-server", "--stdio"], cwd=project,
                              env={**os.environ, "CODEX_HOME": str(home)},
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, encoding="utf-8") as proc:
            lines = queue.Queue()

            def read_lines():
                for line in proc.stdout:
                    lines.put(line)
                lines.put(None)

            threading.Thread(target=read_lines, daemon=True).start()

            def send(message):
                proc.stdin.write(json.dumps(message) + "\n")
                proc.stdin.flush()

            def request(mid, method, params):
                send({"id": mid, "method": method, "params": params})
                while True:
                    line = lines.get(timeout=15)
                    self.assertIsNotNone(line, f"Codex 在 {method} 返回前退出")
                    reply = json.loads(line)
                    if reply.get("id") == mid:
                        self.assertNotIn("error", reply)
                        return reply["result"]

            try:
                request(1, "initialize", {"clientInfo": {"name": "ink-test", "version": "1"}})
                send({"method": "initialized"})
                result = request(2, "skills/list", {"cwds": [str(project)], "forceReload": True})
                skills = [s for row in result["data"] for s in row["skills"]
                          if s["name"] == "ink" and (scope is None or s["scope"] == scope)]
                if scope is None:
                    self.assertEqual(skills, [])
                    return
                self.assertEqual(len(skills), 1)
                skill = skills[0]
                self.assertTrue(skill["enabled"])
                self.assertTrue(Path(skill["path"]).samefile(folder / "SKILL.md"))
                self.assertEqual(skill["interface"]["displayName"], "启用草稿纸")
                self.assertEqual(skill["interface"]["defaultPrompt"], "$ink")
            finally:
                proc.stdin.close()
                proc.wait(timeout=15)
