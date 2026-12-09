""".github/workflows/tests.yml（GitHub 上三个系统的自动测试）写得对不对：本机跑不了 GitHub Actions，先在这里核写法。

按文本核，不靠 yaml 模块（自动测试的环境里只装 requirements.txt，没有它）：三个系统的标签写死、不用 -latest；
Python 3.10 和 3.13（Mac 上 3.10 写死 3.10.11）；只给读权限、不用密钥；调的脚本在仓库里；action 写了大版本号。
这台电脑上有 yaml 模块时，另把整份文件解析一遍，按结构再核一次（没有就跳过那一项）。"""
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "tests.yml"
SYSTEMS = ["windows-2025", "ubuntu-24.04", "macos-26"]


def text():
    """工作流的全文去掉注释（# 到行尾）：注释里讲为什么不用 -latest，不算用了。"""
    return re.sub(r"(?m)(^|\s)#.*$", r"\1", WORKFLOW.read_text("utf-8"))


class WorkflowText(unittest.TestCase):
    def test_systems_are_pinned(self):
        t = text()
        self.assertIn("        os: [" + ", ".join(SYSTEMS) + "]", t)       # 单元测试：三个系统
        self.assertIsNone(re.search(r"-latest\b", t), "用了会中途换系统的 -latest")
        runs = re.findall(r"^\s+os: \[([^\]]*)\]", t, re.M)
        for line in runs:
            for system in (s.strip() for s in line.split(",")):
                self.assertIn(system, SYSTEMS, system)
        self.assertEqual(re.findall(r"runs-on: (.+)", t), ["${{ matrix.os }}"] * 3)

    def test_python_versions(self):
        t = text()
        self.assertIn("        python: ['3.10', '3.13']", t)               # 带引号：不带的话 3.10 会被读成 3.1
        self.assertRegex(t, r"exclude:\n\s+- os: macos-26\n\s+python: '3\.10'\n")
        self.assertRegex(t, r"include:\n\s+- os: macos-26\n\s+python: '3\.10\.11'\n")
        self.assertIn("python-version: ${{ matrix.python }}", t)
        self.assertEqual(t.count("fail-fast: false"), 3)

    def test_read_only_and_no_secrets(self):
        t = text()
        self.assertRegex(t, r"(?m)^permissions:\n  contents: read\n")
        self.assertEqual(len(re.findall(r"(?m)^\s*permissions:", t)), 1)   # 各项不另给权限
        self.assertIsNone(re.search(r":\s*write\b", t), "给了写权限")
        self.assertNotIn("secrets.", t)
        self.assertEqual(t.count("persist-credentials: false"), 3)          # 检出后不把令牌留在 .git 里

    def test_actions_have_a_major_version(self):
        uses = re.findall(r"uses: (\S+)", text())
        self.assertTrue(uses)
        for u in uses:
            self.assertRegex(u, r"^actions/(checkout|setup-python)@v\d+$", u)

    def test_called_scripts_are_in_the_repo(self):
        t = text()
        scripts = re.findall(r"run: sh (\S+)", t)
        self.assertEqual(sorted(scripts), [".github/scripts/smoke-agy.sh", ".github/scripts/smoke-install.sh"])
        for s in scripts:
            self.assertTrue((REPO / s).is_file(), s)
        self.assertTrue((REPO / "install.sh").is_file())
        self.assertIn("python -m unittest discover -s tests", t)
        self.assertIn("python -m pip install -r requirements.txt", t)
        self.assertEqual(t.count("working-directory: inkthink\n"), 3)
        self.assertTrue((REPO / "inkthink" / "requirements.txt").is_file())
        self.assertIn("working-directory: inkpad-plugin/inkpad", t)
        self.assertTrue((REPO / "inkpad-plugin" / "inkpad" / "tests").is_dir())

    def test_run_lines_are_exact(self):
        """每一条 run 整行比对：后面多了 || true 之类，没过也会报过。"""
        t = text()
        self.assertEqual(re.findall(r"(?m)^ +run: (.*)$", t), [
            "git config --global core.autocrlf false",
            "python -m pip install -r requirements.txt",
            "|",
            "python -m unittest discover -s tests -v",
            "sh .github/scripts/smoke-install.sh",
            "sh .github/scripts/smoke-agy.sh",
            "|", "|"])
        blocks = re.findall(r"(?m)^( +)run: \|\n((?:\1  .*\n)+)", t)
        timed = ("python -c \"import time, server; t = time.monotonic(); server.lan_ips(); "
                 "print('lan_ips() {}:', round(time.monotonic() - t, 1), 's')\"")
        self.assertEqual([[line.strip() for line in body.splitlines()] for _, body in blocks], [
            [timed.format("before"), 'echo "127.0.0.1 $(hostname)" | sudo tee -a /etc/hosts', timed.format("after")],
            ["curl -fsSL https://claude.ai/install.sh | bash", 'echo "$HOME/.local/bin" >> "$GITHUB_PATH"'],
            ["claude --version", "claude plugin test ."]])
        for word in ("|| true", "|| :", "continue-on-error", "set +e"):
            self.assertNotIn(word, t)

    def test_mac_host_name_resolves_before_the_unit_tests(self):
        """Mac 上先把本机名写进 /etc/hosts（只在 Mac 上），再跑单元测试；单元测试一格最多 30 分钟（2026-12-08）。"""
        t = text()
        unit = t[t.index("\n  unit:"):t.index("\n  smoke:")]
        self.assertIn("    timeout-minutes: 30\n", unit)
        hosts = unit.index("sudo tee -a /etc/hosts")
        step = unit[unit.rindex("- name:", 0, hosts):hosts]
        self.assertIn("if: runner.os == 'macOS'", step)
        self.assertLess(hosts, unit.index("python -m unittest discover"))
        self.assertEqual(t.count("/etc/hosts"), 1)  # 冒烟、插件那两份不动

    def test_smoke_uses_a_new_python(self):
        """冒烟那一份装 3.13 给 install.sh 找（不走下载 uv 那一路）。"""
        t = text()
        smoke = t[t.index("\n  smoke:"):t.index("\n  plugin:")]
        self.assertEqual(re.findall(r"python-version: (.+)", smoke), ["'3.13'"])


class WorkflowParsed(unittest.TestCase):
    def setUp(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("没有 yaml 模块（自动测试的环境里只装 requirements.txt）：只按文本核")
        self.wf = yaml.safe_load(WORKFLOW.read_text("utf-8"))

    def test_structure(self):
        jobs = self.wf["jobs"]
        self.assertEqual(sorted(jobs), ["plugin", "smoke", "unit"])
        self.assertEqual(self.wf["permissions"], {"contents": "read"})
        unit = jobs["unit"]["strategy"]
        self.assertIs(unit["fail-fast"], False)
        self.assertEqual(unit["matrix"]["os"], SYSTEMS)
        self.assertEqual(unit["matrix"]["python"], ["3.10", "3.13"])
        self.assertEqual(unit["matrix"]["exclude"], [{"os": "macos-26", "python": "3.10"}])
        self.assertEqual(unit["matrix"]["include"], [{"os": "macos-26", "python": "3.10.11"}])
        for name in ("smoke", "plugin"):
            self.assertIs(jobs[name]["strategy"]["fail-fast"], False)
            self.assertEqual(jobs[name]["strategy"]["matrix"]["os"], ["macos-26", "ubuntu-24.04"])
        for job in jobs.values():
            self.assertNotIn("permissions", job)
            self.assertNotIn("continue-on-error", job)
            self.assertTrue(all(isinstance(step, dict) for step in job["steps"]))
            self.assertFalse([step for step in job["steps"] if "continue-on-error" in step])
        self.assertEqual(jobs["smoke"]["steps"][1]["with"], {"python-version": "3.13"})


if __name__ == "__main__":
    unittest.main()
