"""仓库根目录的 install.sh（Mac、Linux 的一步安装）：找 Python、用 uv、问要不要下载 uv。

把 install.sh 拷到临时文件夹里跑，旁边放一个假的 inkthink/tools/install.py（它不会被真的运行：跑它的 Python 也是假的，
只把收到的参数记进文件）。PATH 里只有临时的 bin 文件夹：真的 sh（install.sh 用 sh -c 运行装 uv 的命令）和假的
python3、uv、uname、xcode-select；不放 /usr/bin、/bin，所以和这台电脑上装了什么 Python、uv 无关。
Homebrew 那两处候选、Mac 上的 /usr/bin/python3 都用只给测试用的环境变量换成临时文件夹里的假路径。
不联网、不装任何东西。"""
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTALL_SH = ROOT.parent / "install.sh"
SH = shutil.which("sh")


def q(path):
    return shlex.quote(str(path))


@unittest.skipIf(os.name == "nt", "install.sh 是给 macOS、Linux 的（Windows 上 Git 自带的 sh 常在 PATH 里，按有没有 sh 挡不住）")
@unittest.skipIf(SH is None, "这台电脑上没有 sh")
class InstallShTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.base = base
        self.repo = base / "my repo"
        (self.repo / "inkthink" / "tools").mkdir(parents=True)
        shutil.copy(INSTALL_SH, self.repo / "install.sh")
        (self.repo / "inkthink" / "tools" / "install.py").write_text("raise SystemExit('fake install.py must not run')\n")
        self.bin = base / "bin"
        self.bin.mkdir()
        os.symlink(SH, self.bin / "sh")
        self.home = base / "home"
        self.home.mkdir()
        self.elsewhere = base / "elsewhere"  # 不在 PATH 上的假 Python
        self.elsewhere.mkdir()
        self.log = base / "log.txt"  # 每个假命令被运行时记一行
        self.got = base / "got.txt"  # 假 Python 运行 install.py 时收到的：它自己、当前文件夹、参数，一行一个
        self.fake(self.bin / "uname", "printf '%s\\n' Linux\n")
        # 只给测试用的两个变量：Homebrew 的候选（缺省是空的，测哪个给哪个）、Mac 上不能碰的那个 python3
        self.env = {"PATH": str(self.bin), "HOME": str(self.home), "THINKPAPER_PYTHONS": "",
                    "THINKPAPER_APPLE_PYTHON": str(base / "no such" / "python3")}

    def tearDown(self):
        self.tmp.cleanup()

    # ---------- 假命令

    def fake(self, path, body):
        path.write_text("#!/bin/sh\n" + body, "utf-8")
        path.chmod(0o755)
        return path

    def python(self, path, version=(3, 12), ensurepip=True):
        """假 Python。-I -c 代码（install.sh 查能不能用）：代码里 import 了 ensurepip 而它没有 ensurepip，
        或者代码里比了版本而它低于 3.10，就失败，像真的 Python 那样。别的当作运行 install.py，记下收到的。"""
        return self.fake(path, f"""printf '%s\\n' "python {path} $1" >> {q(self.log)}
if [ "$1" = -I ]; then
  case $3 in *ensurepip*) [ {int(ensurepip)} = 1 ] || exit 1 ;; esac
  case $3 in *"version_info < (3, 10)"*) [ {int(version >= (3, 10))} = 1 ] || exit 1 ;; esac
  exit 0
fi
printf '%s\\n' "$0" "$PWD" "$@" > {q(self.got)}
exit 7
""")

    def uv(self, path, found, install_rc=0, tag="uv"):
        """假 uv：python install 记一笔（记成 tag 加参数）；python find 给出 found。"""
        return self.fake(path, f"""printf '%s\\n' "{tag} $*" >> {q(self.log)}
case "$1 $2" in
  "python install") exit {install_rc} ;;
  "python find") printf '%s\\n' {q(found)}; exit 0 ;;
esac
exit 2
""")

    def mac(self, tools_installed):
        self.fake(self.bin / "uname", "printf '%s\\n' Darwin\n")
        answer = "printf '%s\\n' /Library/Developer/CommandLineTools; exit 0" if tools_installed else "exit 2"
        self.fake(self.bin / "xcode-select", f"""printf '%s\\n' "xcode-select $*" >> {q(self.log)}
{answer}
""")

    # ---------- 跑

    def run_sh(self, *args, answer=None, script=None, **env):
        """script：怎么写 install.sh 的路径（缺省是绝对路径；相对的是从 self.base 算）。"""
        r = subprocess.run([SH, script or str(self.repo / "install.sh"), *args], cwd=str(self.base),
                           env=dict(self.env, **env), input=(answer or "").encode(), capture_output=True, timeout=60)
        return r.returncode, r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")

    def lines(self):
        return self.log.read_text("utf-8").splitlines() if self.log.exists() else []

    def ran_install_with(self):
        """跑 install.py 的那个假 Python、它的当前文件夹、它收到的参数；没跑就是 None。"""
        if not self.got.exists():
            return None
        got = self.got.read_text("utf-8").splitlines()
        return got[0], os.path.realpath(got[1]), got[2:]

    # ---------- 找 Python

    def test_usable_python3_runs_the_installer_with_the_arguments(self):
        py = self.python(self.bin / "python3")
        code, out = self.run_sh("--dry-run", "two words")
        self.assertEqual(code, 7, out)  # exec 过去：退出码就是 install.py 的
        self.assertEqual(self.ran_install_with(),
                         (str(py), os.path.realpath(self.repo), ["inkthink/tools/install.py", "--dry-run", "two words"]))

    def test_cdpath_does_not_send_cd_elsewhere(self):
        """用相对路径运行（sh "my repo/install.sh"）时 cd 进 my repo；用户设了 CDPATH、那里也有一个 my repo，也不跑过去。"""
        self.python(self.bin / "python3")
        decoy = self.base / "decoy"
        (decoy / "my repo" / "inkthink" / "tools").mkdir(parents=True)
        code, out = self.run_sh("--x", script="my repo/install.sh", CDPATH=str(decoy))
        self.assertEqual(code, 7, out)
        self.assertEqual(self.ran_install_with()[1], os.path.realpath(self.repo))

    def test_unusable_pythons_are_skipped(self):
        self.python(self.bin / "python3", version=(3, 9))
        self.python(self.bin / "python3.12", ensurepip=False)  # 比如 Ubuntu 上没装 python3-venv
        good = self.python(self.bin / "python3.11")
        code, out = self.run_sh()
        self.assertEqual(self.ran_install_with()[0], str(good), out)
        self.assertEqual(self.ran_install_with()[2], ["inkthink/tools/install.py"])
        probed = [ln for ln in self.lines() if ln.endswith(" -I")]
        self.assertEqual(probed, [f"python {self.bin / n} -I" for n in ("python3", "python3.12", "python3.11")])

    def test_homebrew_locations_come_after_path(self):
        self.python(self.bin / "python3", version=(3, 9))
        brew = self.python(self.elsewhere / "python3")
        missing = self.base / "missing" / "python3"
        self.run_sh(THINKPAPER_PYTHONS=f"{missing}:{brew}")
        self.assertEqual(self.ran_install_with()[0], str(brew))

    def test_mac_without_command_line_tools_does_not_touch_apple_python(self):
        self.mac(tools_installed=False)
        apple = self.python(self.bin / "python3")  # 假装它就是 /usr/bin/python3
        brew = self.python(self.elsewhere / "python3")
        code, out = self.run_sh(THINKPAPER_APPLE_PYTHON=str(apple), THINKPAPER_PYTHONS=str(brew))
        self.assertEqual(self.ran_install_with()[0], str(brew), out)
        self.assertNotIn(f"python {apple} -I", self.lines())  # 连查都没查
        self.assertIn("xcode-select -p", self.lines())

    def test_mac_recognises_apple_python_written_another_way(self):
        """PATH 里那一项写成 …//usr bin 或 …/usr bin/：command -v 给的路径和 /usr/bin/python3 的字符串对不上，
        也要认出是同一个文件，照样不去碰它。"""
        self.mac(tools_installed=False)
        apple_dir = self.base / "usr bin"
        apple_dir.mkdir()
        apple = self.python(apple_dir / "python3")
        brew = self.python(self.elsewhere / "python3")
        for entry in (f"{self.base}//usr bin", f"{apple_dir}/"):
            with self.subTest(entry=entry):
                for f in (self.log, self.got):
                    if f.exists():
                        f.unlink()
                code, out = self.run_sh(PATH=f"{entry}:{self.bin}", THINKPAPER_APPLE_PYTHON=str(apple),
                                        THINKPAPER_PYTHONS=str(brew))
                self.assertEqual(self.ran_install_with()[0], str(brew), out)
                self.assertNotIn(f"python {apple} -I", self.lines())

    def test_mac_with_command_line_tools_may_use_apple_python(self):
        self.mac(tools_installed=True)
        apple = self.python(self.bin / "python3")
        self.run_sh(THINKPAPER_APPLE_PYTHON=str(apple))
        self.assertEqual(self.ran_install_with()[0], str(apple))

    def test_linux_does_not_ask_xcode_select(self):
        self.fake(self.bin / "xcode-select", f"printf '%s\\n' xcode-select >> {q(self.log)}\nexit 2\n")
        py = self.python(self.bin / "python3")
        self.run_sh(THINKPAPER_APPLE_PYTHON=str(py))
        self.assertEqual(self.ran_install_with()[0], str(py))
        self.assertNotIn("xcode-select", self.lines())

    # ---------- 没有 Python，有 uv

    def test_no_python_uses_uv(self):
        got = self.python(self.elsewhere / "python3.12")
        self.uv(self.bin / "uv", got)
        code, out = self.run_sh("--some-flag")
        self.assertEqual(code, 7, out)
        uv_calls = [ln for ln in self.lines() if ln.startswith("uv ")]
        self.assertEqual(uv_calls, ["uv python install 3.12", "uv python find 3.12"])
        self.assertEqual(self.ran_install_with()[0], str(got))
        self.assertEqual(self.ran_install_with()[2], ["inkthink/tools/install.py", "--some-flag"])

    def test_uv_in_the_users_bin_folder(self):
        got = self.python(self.elsewhere / "python3.12")
        (self.home / ".local" / "bin").mkdir(parents=True)
        self.uv(self.home / ".local" / "bin" / "uv", got)
        self.run_sh()
        self.assertEqual(self.ran_install_with()[0], str(got))
        self.assertIn("uv python install 3.12", self.lines())
        xdg = self.base / "xdg bin"
        xdg.mkdir()
        self.uv(xdg / "uv", got, tag="xdg-uv")
        self.log.unlink()
        self.run_sh(XDG_BIN_HOME=str(xdg))  # 两处都有：先用 $XDG_BIN_HOME 里的
        self.assertEqual([ln for ln in self.lines() if "uv " in ln], ["xdg-uv python install 3.12", "xdg-uv python find 3.12"])

    def test_uv_dry_run_installs_nothing(self):
        self.uv(self.bin / "uv", self.python(self.elsewhere / "python3.12"))
        code, out = self.run_sh("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual([ln for ln in self.lines() if ln.startswith("uv ")], [])
        self.assertIsNone(self.ran_install_with())
        self.assertIn("演练", out)
        self.assertIn("Dry run", out)

    def test_every_dry_run_spelling_installs_nothing(self):
        """install.py 的 argparse 认 --dry-run 的前缀（--d 到 --dry-run）：install.sh 也都当演练。"""
        self.uv(self.bin / "uv", self.python(self.elsewhere / "python3.12"))
        spellings = ["--dry-run"[:n] for n in range(3, len("--dry-run") + 1)]
        for arg in spellings:
            with self.subTest(arg=arg, uv=True):
                code, out = self.run_sh(arg)
                self.assertEqual(code, 0, out)
                self.assertEqual([ln for ln in self.lines() if ln.startswith("uv ")], [])
                self.assertIn("Dry run", out)
        (self.bin / "uv").unlink()
        installer = self.installer()
        for arg in spellings:  # 没有 uv、在终端里：不问、不下载
            with self.subTest(arg=arg, uv=False):
                code, out = self.run_sh(arg, answer="y\n", THINKPAPER_UV_INSTALLER=installer, THINKPAPER_ASSUME_TTY="1")
                self.assertEqual(code, 1, out)
                self.assertNotIn("[y/N]", out)
                self.assertNotIn("installer", self.lines())

    def test_uv_gives_an_unusable_python(self):
        self.uv(self.bin / "uv", self.python(self.elsewhere / "python3.12", ensurepip=False))
        code, out = self.run_sh()
        self.assertEqual(code, 1, out)
        self.assertIsNone(self.ran_install_with())
        self.assertIn("找不到能用的 Python", out)

    def test_uv_install_fails(self):
        self.uv(self.bin / "uv", self.python(self.elsewhere / "python3.12"), install_rc=3)
        code, out = self.run_sh()
        self.assertEqual(code, 1, out)
        self.assertIsNone(self.ran_install_with())
        self.assertNotIn("uv python find 3.12", self.lines())

    # ---------- 没有 Python，也没有 uv

    def installer(self):
        """换掉装 uv 的命令：只记一笔，再把假 uv 放到官方装法会放的地方（~/.local/bin）。"""
        uv = self.uv(self.elsewhere / "uv-to-install", self.python(self.elsewhere / "python3.12"))
        (self.home / ".local" / "bin").mkdir(parents=True)
        script = self.fake(self.base / "install uv", f"""printf '%s\\n' installer >> {q(self.log)}
exec {q(shutil.which("cp"))} {q(uv)} {q(self.home / ".local" / "bin" / "uv")}
""")
        return q(script)

    def test_not_a_terminal_downloads_nothing(self):
        code, out = self.run_sh(answer="y\n", THINKPAPER_UV_INSTALLER=self.installer())
        self.assertNotEqual(code, 0)
        self.assertNotIn("installer", self.lines())
        self.assertIn("https://www.python.org/downloads/", out)
        self.assertIn("curl -LsSf https://astral.sh/uv/install.sh | sh", out)
        self.assertNotIn("[y/N]", out)

    def test_dry_run_downloads_nothing_even_in_a_terminal(self):
        code, out = self.run_sh("--dry-run", answer="y\n", THINKPAPER_UV_INSTALLER=self.installer(),
                                THINKPAPER_ASSUME_TTY="1")
        self.assertNotEqual(code, 0)
        self.assertNotIn("installer", self.lines())
        self.assertNotIn("[y/N]", out)
        self.assertIn("https://www.python.org/downloads/", out)

    def test_terminal_yes_installs_uv_then_python(self):
        code, out = self.run_sh("--x", answer="y\n", THINKPAPER_UV_INSTALLER=self.installer(), THINKPAPER_ASSUME_TTY="1")
        self.assertEqual(code, 7, out)
        self.assertIn("[y/N]", out)
        self.assertEqual([ln for ln in self.lines() if not ln.startswith("python ")],
                         ["installer", "uv python install 3.12", "uv python find 3.12"])
        self.assertEqual(self.ran_install_with()[2], ["inkthink/tools/install.py", "--x"])

    def test_terminal_no_downloads_nothing(self):
        for answer in ("n\n", "\n", ""):
            with self.subTest(answer=answer):
                code, out = self.run_sh(answer=answer, THINKPAPER_UV_INSTALLER=self.installer(), THINKPAPER_ASSUME_TTY="1")
                self.assertEqual(code, 1, out)
                self.assertNotIn("installer", self.lines())
                self.assertIn("没有下载", out)
                shutil.rmtree(self.home / ".local")

    def test_default_installer_is_the_official_command(self):
        """不换装 uv 的命令时：照官方命令 curl … | env UV_NO_MODIFY_PATH=1 sh。curl 是假的，吐出一段只记一笔的脚本。"""
        os.symlink(shutil.which("env"), self.bin / "env")
        self.fake(self.bin / "curl", f"""printf '%s\\n' "curl $*" >> {q(self.log)}
printf '%s\\n' 'printf "%s\\\\n" "piped UV_NO_MODIFY_PATH=$UV_NO_MODIFY_PATH" >> "{self.log}"'
""")
        code, out = self.run_sh(answer="y\n", THINKPAPER_ASSUME_TTY="1")
        self.assertEqual(self.lines(), ["curl -LsSf https://astral.sh/uv/install.sh", "piped UV_NO_MODIFY_PATH=1"])
        self.assertEqual(code, 1, out)  # 假的装法没装出 uv
        self.assertIn("没找到装好的 uv", out)

    def test_no_curl_asks_nothing_and_downloads_nothing(self):
        """缺省的装法要 curl（PATH 里只有临时的 bin，没有 curl）：不问、不下载，说清楚缺的是 curl。"""
        code, out = self.run_sh(answer="y\n", THINKPAPER_ASSUME_TTY="1")
        self.assertEqual(code, 1, out)
        self.assertNotIn("[y/N]", out)
        self.assertIn("没找到 curl 命令", out)
        self.assertIn("The curl command was not found", out)
        self.assertIn("https://www.python.org/downloads/", out)

    def test_failed_download_is_not_called_installed(self):
        """curl 下载失败时，curl … | sh 里的 sh 读到的是空的、退出 0：这时不能说「uv 装好了」。"""
        os.symlink(shutil.which("env"), self.bin / "env")
        self.fake(self.bin / "curl", f"""printf '%s\\n' "curl $*" >> {q(self.log)}
printf '%s\\n' 'curl: (6) Could not resolve host: astral.sh' >&2
exit 6
""")
        code, out = self.run_sh(answer="y\n", THINKPAPER_ASSUME_TTY="1")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.lines(), ["curl -LsSf https://astral.sh/uv/install.sh"])
        self.assertIn("Could not resolve host", out)
        self.assertIn("没找到装好的 uv（上面如有出错信息，就是没装成）", out)
        self.assertIn("if there are errors above, the install did not succeed", out)
        self.assertNotIn("uv 装好了", out)
        self.assertNotIn("uv was installed", out)


# 「$变量」后面紧跟中文这类非 ASCII 字时，Mac 自带的 bash 3.2 会把那几个字节也算进变量名（`$PORT；` 报
# 「PORT…: unbound variable」，2026-12-08 GitHub 上 Mac 真跑 install.sh 第一次就停在这里），要写成 `${PORT}；`
BARE_VAR_BEFORE_NON_ASCII = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*(?=[^\x00-\x7f])")


class ShellVariableSpellingTest(unittest.TestCase):
    """仓库里的 .sh（install.sh、GitHub 上跑的两份冒烟脚本）：「$变量」后面紧跟非 ASCII 字的地方都写成 ${变量}。
    只读文件、不跑 sh，所以三个系统上都查。"""

    def test_no_bare_variable_right_before_a_non_ascii_character(self):
        repo = ROOT.parent
        scripts = sorted({*repo.glob("*.sh"), *(repo / ".github" / "scripts").glob("*.sh"), *ROOT.glob("*.sh")})
        self.assertGreaterEqual(len(scripts), 3, scripts)  # install.sh 和两份冒烟脚本都得查到，不能一份没找到就算过
        bad = [f"{p.relative_to(repo).as_posix()}:{n}: {line.strip()}"
               for p in scripts
               for n, line in enumerate(p.read_text("utf-8").splitlines(), 1)
               if BARE_VAR_BEFORE_NON_ASCII.search(line)]
        self.assertEqual(bad, [], "写成 ${变量}：\n" + "\n".join(bad))

    def test_the_check_catches_what_broke_on_the_mac(self):
        self.assertTrue(BARE_VAR_BEFORE_NON_ASCII.search('say "端口 $PORT；仓库导出在 $REPO"'))
        self.assertTrue(BARE_VAR_BEFORE_NON_ASCII.search('fail "进程号 $SPID）"'))
        self.assertFalse(BARE_VAR_BEFORE_NON_ASCII.search('say "端口 ${PORT}；仓库导出在 $REPO"'))
        self.assertFalse(BARE_VAR_BEFORE_NON_ASCII.search('fail "$1 的钩子命令"'))  # $1 只有一位，不会连上后面的字


if __name__ == "__main__":
    unittest.main()
