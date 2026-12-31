"""ThinkPaper 一步安装（支持 Windows 和 macOS，Linux 也能跑）。仓库根目录的 install.bat（Windows）、
install.sh（Mac、Linux）找到 Python 后调用它；只用标准库。

用法：
    双击仓库根目录的 install.bat（Windows）
    install.bat --dry-run        只列出会做什么，什么都不改（不建环境、不装、不运行 claude、不弹管理员确认、不启动服务）
    sh install.sh                Mac、Linux：在终端里、仓库根目录运行
    sh install.sh --dry-run      同上，只列出会做什么，什么都不改

按顺序做九步，每一步先说要做什么，做完说结果；已经做过的跳过并说明，所以可以重复运行：
    1. 检查 Python 版本（3.10 以上）
    2. 建环境 inkthink\\.venv（Mac、Linux 上写成 inkthink/.venv；只用自己的包；以前建的借用了系统里的包，就改成不借）
    3. 装依赖（requirements.txt）
    4. 找到 claude 命令（命令行版。Windows 上没有就用 VS Code 扩展自带的 claude.exe；
       Mac、Linux 上只认 PATH 上的 claude 和官方安装的位置 ~/.local/bin/claude）
    5. 登记插件市场：claude plugin marketplace add <仓库>\\inkpad-plugin
    6. 安装插件：claude plugin install inkpad@inkthink-local
    7. 填好插件的启动命令 server_command：claude plugin configure inkpad@inkthink-local --values-stdin
       （做不到时把要填的那一行打出来，说明贴到哪里；Windows 上复制到剪贴板，Mac 上用 pbcopy 复制，Linux 上只打出来）
    8. 查防火墙：Windows 上没放行时说明原因，弹一次管理员确认来加规则，点「否」也能装完；
       Mac 上只读防火墙开没开，开着就说明会弹窗、要点「允许」（设成了「阻止所有传入连接」就说明怎么关掉）；
       Linux 上只给一句提示。Mac、Linux 上不改设置
    9. 在后台启动服务，打开配对二维码页

不改 config.json（只读其中的 port、host），不动 data\\。
外部命令都经过 Runner（测试里换成假的）；会改东西的命令都标着 changes=True，演练时一条也不跑。
分系统的地方都看 Installer 的 platform（测试里直接传进来），不看跑测试的是什么系统。
"""
from __future__ import annotations

import argparse
import base64
import json
import ntpath
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import webbrowser
from dataclasses import dataclass
from pathlib import Path

_keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # 演练说好什么都不改：别留下 __pycache__
from codex_setup import ERROR as CODEX_ERROR, command_line, quote_arg  # noqa: E402
sys.dont_write_bytecode = _keep

ROOT = Path(__file__).resolve().parent.parent  # inkthink\

MIN_PY = (3, 10)
MIN_CONFIGURE = (2, 1, 285)  # `claude plugin configure --values-stdin` 从这一版起有（见插件命令文档的 plugin configure 一节）
DEFAULT_PORT = 8765
STAMP = "thinkpaper-requirements.txt"  # 装依赖成功后，把当时的 requirements.txt 抄一份放进 .venv：没变就不重装
CORE_IMPORTS = "import pymupdf, qrcode, numpy, PIL"
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
SYSTEMS = ("win32", "darwin", "linux")  # 认的系统（sys.platform 的写法）
# macOS 应用防火墙的命令行工具；--getglobalstate、--getblockall 只读、不用 sudo。
# 开着时输出「Firewall is enabled. (State = 1)」只有第三方的说法，没在 Mac 上验过
MAC_FIREWALL = "/usr/libexec/ApplicationFirewall/socketfilterfw"
CLAUDE_SH = "curl -fsSL https://claude.ai/install.sh | bash"  # Claude Code 官方在 Mac、Linux 上的装法

DONE, SKIP, PLAN, WARN, FAIL, BLOCKED = "done", "skip", "plan", "warn", "fail", "blocked"
TAGS = {DONE: "完成 OK", SKIP: "跳过 SKIP", PLAN: "演练 DRY", WARN: "注意 NOTE", FAIL: "失败 FAIL",
        BLOCKED: "没做 NOT RUN"}


@dataclass
class Done:
    """一条命令的结果：退出码、标准输出、错误输出。"""
    code: int
    out: str = ""
    err: str = ""

    @property
    def text(self):
        """给人看的：两样合在一起。"""
        return "\n".join(s for s in (self.out, self.err) if s and s.strip())


@dataclass
class Outcome:
    status: str
    zh: str
    en: str
    fix_zh: str = ""
    fix_en: str = ""


class Runner:
    """所有外部命令都经过这里；测试里换成假的。命令找不到、超时都不抛出，返回非 0 的退出码和原因。"""

    def run(self, argv, *, input=None, env=None, cwd=None, timeout=None, live=False, changes=False):
        # changes 只是标记（这条命令会不会改东西），真的执行器不看它
        try:
            if live:  # 输出直接显示在窗口里（装依赖时看得到进度）
                p = subprocess.run([str(a) for a in argv], stdin=subprocess.DEVNULL, env=env, cwd=cwd, timeout=timeout)
                return Done(p.returncode)
            p = subprocess.run([str(a) for a in argv], input=None if input is None else input.encode("utf-8"),
                               stdin=None if input is not None else subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd, timeout=timeout)
            return Done(p.returncode, _decode(p.stdout), _decode(p.stderr))
        except subprocess.TimeoutExpired:
            return Done(-1, "", f"timed out after {timeout} s")
        except OSError as e:
            return Done(-2, "", str(e))

    def open_url(self, url):
        webbrowser.open(url)


def _decode(b):
    if not b:
        return ""
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("mbcs" if sys.platform == "win32" else "latin-1", errors="replace")


# ------------------------------------------------------------ 小工具（单独可测）

def quote(p):
    """路径里有空格就加引号（插件按空格分参数，引号里的算一个）。插件没有转义的写法，所以路径里不能有双引号：
    Windows 的路径里本来就不会有；Mac、Linux 上有的话，第 7 步不填（见 step_configure）。"""
    s = str(p)
    return f'"{s}"' if any(c.isspace() for c in s) else s


def split_command(cmd):
    """和插件 register.tsx 里的 splitArgv 一样：引号里的算一个参数，其余按空白分。"""
    return [m.group(1) if m.group(1) is not None else m.group(2)
            for m in re.finditer(r'"([^"]*)"|(\S+)', cmd or "")]


def norm_path(p, windows=True):
    """比路径用的写法。windows：按 Windows 的规矩（不分大小写，两种斜杠都认），用 ntpath 而不是 os.path：
    在 Windows 上两者一样，在别的系统上跑测试时也照 Windows 比。不是 Windows：只去掉多余的 . 和 /，大小写原样。"""
    if windows:
        return ntpath.normcase(ntpath.normpath(str(p)))
    return posixpath.normpath(str(p))


def same_command(a, b, windows=True):
    """两条启动命令是不是同一个意思（路径按 norm_path 比；引号加不加都一样）。"""
    def norm(cmd):
        return [norm_path(t, windows) if ("\\" in t or "/" in t) else t for t in split_command(cmd)]
    return bool(a) and bool(b) and norm(a) == norm(b)


def parse_version(text):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def parse_json_out(text):
    """取命令输出里的 JSON：前后可能夹着几行别的（提示、警告、PowerShell 的 #< CLIXML）。
    从上往下找第一处以 [ 或 { 开头、从那里能读出一段完整 JSON 的行（后面多出来的不管）。"""
    lines = (text or "").strip().splitlines()
    dec = json.JSONDecoder()
    for i, line in enumerate(lines):
        if line.strip()[:1] in ("[", "{"):
            try:
                return dec.raw_decode("\n".join(lines[i:]).lstrip())[0]
            except ValueError:
                continue
    return None


def tail(text, n=6):
    lines = [ln for ln in (text or "").strip().splitlines() if ln.strip()]
    return "\n".join(lines[-n:])


def read_cfg_kv(path):
    """pyvenv.cfg：key = value 一行一个。"""
    out = {}
    try:
        for line in Path(path).read_text("utf-8", errors="replace").splitlines():
            k, sep, v = line.partition("=")
            if sep:
                out[k.strip().lower()] = v.strip()
    except OSError:
        pass
    return out


def venv_borrows(cfg_path):
    """环境是不是借用系统里的包（建环境时带了 --system-site-packages）。"""
    return read_cfg_kv(cfg_path).get("include-system-site-packages", "false").lower() == "true"


def stop_borrowing(cfg_path):
    """把 pyvenv.cfg 里的 include-system-site-packages 改成 false；别的行、换行方式都不动。"""
    raw = Path(cfg_path).read_bytes()
    new = re.sub(rb"(?im)^(\s*include-system-site-packages\s*=\s*)true(\s*)$", rb"\1false\2", raw)
    Path(cfg_path).write_bytes(new)


def port_in(spec, port):
    """防火墙规则的本地端口写法（"8765"、"80,443"、"8000-9000"、"*"）里有没有这个端口。"""
    for tok in str(spec or "").split(","):
        tok = tok.strip()
        if tok in ("*", "Any"):
            return True
        a, sep, b = tok.partition("-")
        if a.isdigit() and (b.isdigit() if sep else True):
            lo, hi = int(a), int(b) if sep else int(a)
            if lo <= port <= hi:
                return True
    return False


def judge_firewall(state, port, programs):
    """state 是 FW_CHECK 查到的 {on, current, rules:[{ours, allow, profiles, ports, app}]}。
    返回 (放行了没有, 为什么（中、英）, 有没有挡着它的规则)。
    只看对当前网络生效、TCP（或任意协议）、管得到这个端口和这个 Python 的规则；挡的规则比放行的优先。"""
    if not state.get("on"):
        return True, ("Windows 防火墙对当前网络是关着的", "Windows Firewall is off for the current network"), False
    cur = int(state.get("current") or 0)
    progs = {norm_path(p) for p in programs if p}
    rules = state.get("rules") or []
    if isinstance(rules, dict):
        rules = [rules]
    why, blocked = None, False
    for r in rules:
        profiles = int(r.get("profiles") or 0)
        if cur and not (profiles & cur):
            continue
        app = (r.get("app") or "").strip()
        if app and norm_path(app) not in progs:
            continue  # 别的程序的规则，管不到草稿纸服务
        ports = str(r.get("ports") or "")
        if not (port_in(ports, port) or (app and ports in ("", "*"))):
            continue
        if not r.get("allow"):
            blocked = True
        elif why is None:
            if r.get("ours"):
                why = (f"已有规则 InkThink {port} (LAN)", f"the rule InkThink {port} (LAN) exists")
            elif app:
                why = (f"已有一条规则放行这个 Python：{app}", f"a rule allows this Python: {app}")
            else:
                why = (f"已有一条规则放行 {port} 端口", f"a rule allows port {port}")
    return why is not None, why, blocked


# 查防火墙（不用管理员权限）：用 HNetCfg.FwPolicy2 读规则，只挑可能相关的几条交给 Python 判断。
# 规则名不输出（可能是任何文字），只输出是不是我们那条。
FW_CHECK = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }
$fw = New-Object -ComObject HNetCfg.FwPolicy2
$cur = [int]$fw.CurrentProfileTypes
$on = $false
foreach ($t in 1, 2, 4) { if (($cur -band $t) -and $fw.FirewallEnabled($t)) { $on = $true } }
$name = 'InkThink __PORT__ (LAN)'
$rules = @()
foreach ($r in $fw.Rules) {
  if ($r.Direction -ne 1 -or -not $r.Enabled) { continue }
  if ($r.Protocol -ne 6 -and $r.Protocol -ne 256) { continue }
  $app = [string]$r.ApplicationName
  $ports = [string]$r.LocalPorts
  $ours = ($r.Name -eq $name)
  $maybe = $ours -or ($app -match 'python') -or ($ports -match '(^|,)\s*__PORT__\s*(,|$)') -or ($ports -match '\d-\d')
  if (-not $maybe) { continue }
  $rules += [pscustomobject]@{ ours = $ours; allow = ($r.Action -eq 1); profiles = [int]$r.Profiles;
    ports = $ports; app = [Environment]::ExpandEnvironmentVariables($app) }
}
ConvertTo-Json -Compress -Depth 4 -InputObject ([pscustomobject]@{ on = $on; current = $cur; rules = $rules })
"""

# 弹一次管理员确认（UAC），在管理员身份的 PowerShell 里执行 open-firewall.ps1 的内容。
# 内容整段编码后传过去：路径里有空格、中文都不用转义，也不受脚本执行策略限制。点「否」时退出码 1223。
FW_ELEVATE = (
    "try { Start-Process -FilePath 'powershell.exe' -Verb RunAs -Wait -WindowStyle Hidden "
    "-ArgumentList '-NoProfile -NonInteractive -EncodedCommand __ENC__' -ErrorAction Stop | Out-Null; exit 0 } "
    "catch { $e = $_.Exception; while ($e) { if ($e.NativeErrorCode -eq 1223) { exit 1223 }; "
    "$e = $e.InnerException }; exit 1 }"
)


def encode_ps(script):
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


# ------------------------------------------------------------ 安装

class Installer:
    def __init__(self, root=ROOT, runner=None, *, dry_run=False, out=None, env=None, python=None,
                 py_version=None, platform=None, target="claude", home=None):
        self.root = Path(root)
        self.repo = self.root.parent
        self.plugin_dir = self.repo / "inkpad-plugin"
        self.platform = platform or sys.platform
        self.windows = self.platform == "win32"
        self.target = target
        self.venv = self.root / ".venv"
        py_parts = ("Scripts", "python.exe") if self.windows else ("bin", "python")
        self.venv_py = self.venv.joinpath(*py_parts)
        # 给人看的话：路径的写法、让人再运行的脚本、改文件用什么
        self.venv_shown = self.where("inkthink", ".venv")
        self.venv_py_shown = self.where("inkthink", ".venv", *py_parts)
        # .\ 在 PowerShell 里少不得，cmd 里也认
        base_script = ".\\install.bat" if self.windows else "sh install.sh"  # 不写 ./install.sh：公开副本里它没有可执行位
        suffix = {"agy": " --agy", "codex": " --client codex", "all": " --client all"}.get(target, "")
        self.script = base_script + suffix
        # Windows 上带引号的路径要有 & 才跑得起来，那是 PowerShell 的写法
        self.shell = ("在 PowerShell 里", " in PowerShell") if self.windows else ("", "")
        self.editor = ("记事本", "Notepad") if self.windows else ("文本编辑器", "a text editor")
        self.req = self.root / "requirements.txt"
        self.launch = self.root / "launch.py"
        self.fw_script = self.root / "open-firewall.ps1"
        self.runner = runner or Runner()
        self.dry = dry_run
        self.out = out or sys.stdout
        self.env = dict(os.environ if env is None else env)
        user_home = Path(self.env.get("USERPROFILE" if self.windows else "HOME") or Path.home())
        self.home = user_home if home is None else Path(home).expanduser().absolute()
        if home is not None:  # 再运行时也要带上，不然会改到缺省的用户主目录
            self.script += f" --home {quote_arg(self.home, self.windows)}"
        self.default_codex_home = user_home / ".codex"
        self.python = python or sys.executable
        self.py_version = tuple(py_version or sys.version_info[:3])
        self.market, self.plugin = self._names()
        self.plugin_id = f"{self.plugin}@{self.market}"
        cfg = self._config()
        try:
            self.port = int(cfg.get("port") or DEFAULT_PORT)
        except (TypeError, ValueError):
            self.port = DEFAULT_PORT
        self.host = str(cfg.get("host") or "")
        self.claude = None
        self.claude_version = None
        self.flipped = False  # 这次把环境从「借用系统里的包」改成了不借
        self.results = []

    # ---------- 读设置（只读）

    def _names(self):
        """插件市场和插件的名字，从 inkpad-plugin\\.claude-plugin\\marketplace.json 里读。"""
        try:
            m = json.loads((self.plugin_dir / ".claude-plugin" / "marketplace.json").read_text("utf-8-sig"))
            return m["name"], m["plugins"][0]["name"]
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            return "inkthink-local", "inkpad"

    def _config(self):
        """config.json 里的 port、host（只读，不改；没有或读不了就用默认）。"""
        try:
            cfg = json.loads((self.root / "config.json").read_text("utf-8-sig"))
            return cfg if isinstance(cfg, dict) else {}
        except (OSError, ValueError):
            return {}

    def server_command(self):
        return f"{quote(self.venv_py)} {quote(self.launch)}"

    def wanted_options(self):
        want = {"server_command": self.server_command()}
        if self.port != DEFAULT_PORT:  # 插件默认连 8765；config.json 换了端口，地址也要跟着换
            want["server_url"] = f"http://127.0.0.1:{self.port}"
        return want

    def base_pythons(self):
        """真正在跑服务的 python.exe：环境里的 python.exe 只是个转发器，监听端口的是建环境用的那个 Python。"""
        kv = read_cfg_kv(self.venv / "pyvenv.cfg")
        out = [self.venv_py]
        if kv.get("executable"):
            out.append(kv["executable"])
        if kv.get("home"):
            out.append(Path(kv["home"]) / "python.exe")
        if not kv:
            out.append(self.python)
        return out

    # ---------- 输出

    def where(self, *parts):
        """给人看的仓库里的相对路径：Windows 上写 inkthink\\.venv，Mac、Linux 上写 inkthink/.venv。"""
        return ("\\" if self.windows else "/").join(parts)

    def cmdline(self, argv):
        """给人看、让人照着在命令行里打的一条命令：Windows 照 PowerShell 的写法，Mac、Linux 照 sh 的。"""
        return command_line(argv, self.windows)

    def say(self, zh, en="", indent=6):
        pad = " " * indent
        for line in zh.splitlines() or [""]:
            print(pad + line, file=self.out)
        for line in en.splitlines():
            print(pad + "  " + line, file=self.out)

    def show_cmd(self, argv):
        print("      > " + self.cmdline(argv), file=self.out)

    # ---------- 跑命令

    def _run(self, argv, *, changes=False, **kw):
        if changes and self.dry:
            raise RuntimeError("dry run must not change anything")
        return self.runner.run(argv, changes=changes, **kw)

    def _probe(self, code):
        """在环境里试 import（只读；-B 不写 .pyc）。"""
        return self._run([self.venv_py, "-B", "-c", code], cwd=str(self.venv), timeout=120).code == 0

    def _claude(self, *args, changes=False, input=None, timeout=180):
        # 在用户文件夹里运行：不让哪个项目文件夹里的 .claude 设置掺进来（装在用户范围）
        home = self.env.get("USERPROFILE" if self.windows else "HOME")
        cwd = home if home and Path(home).is_dir() else str(self.repo)
        return self._run([self.claude, *args], changes=changes, input=input, timeout=timeout, cwd=cwd)

    def _powershell(self):
        exe = Path(self.env.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        return str(exe) if exe.is_file() else "powershell"

    # ---------- 九步

    def step_python(self):
        v = ".".join(str(x) for x in self.py_version)
        if self.platform not in SYSTEMS:
            return Outcome(FAIL, "这个安装程序只支持 Windows、macOS 和 Linux。",
                           "This installer supports Windows, macOS and Linux only.")
        if self.py_version[:2] < MIN_PY:
            if self.windows:
                fix = ("到 https://www.python.org/downloads/ 装新版（装的时候勾上「Add python.exe to PATH」），"
                       f"再运行 {self.script}。",
                       "Install a newer Python from https://www.python.org/downloads/ (tick \"Add python.exe to "
                       f"PATH\"), then run {self.script} again.")
            else:
                fix = ("到 https://www.python.org/downloads/ 装新版，或者让 install.sh 用 uv 装一个，"
                       f"再运行 {self.script}。",
                       "Install a newer Python from https://www.python.org/downloads/, or let install.sh install one "
                       f"with uv, then run {self.script} again.")
            return Outcome(FAIL, f"现在用的 Python 是 {v}，要 3.10 或更新的。", f"Python {v} is too old; 3.10+ is needed.",
                           *fix)
        return Outcome(DONE, f"Python {v}（{self.python}）", f"Python {v} ({self.python})")

    def step_venv(self):
        cfg = self.venv / "pyvenv.cfg"
        venv, script = self.venv_shown, self.script
        if self.venv_py.is_file():
            r = self._run([self.venv_py, "-B", "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"],
                          cwd=str(self.venv), timeout=120)
            if r.code != 0:
                return Outcome(
                    FAIL, f"环境 {venv} 在，但用不了（多半是建它的那个 Python 卸载、升级或挪了地方）。",
                    f"{venv} exists but does not run (the Python it was made from was probably removed, "
                    "upgraded or moved).",
                    f"先停掉草稿纸服务（二维码页上的「停止服务」），删掉 {venv} 文件夹，再运行 {script}。",
                    f"Stop the ThinkPaper service (\"Stop service\" on the QR page), delete the {venv} "
                    f"folder, then run {script} again.")
            ver = r.out.strip().splitlines()[-1] if r.out.strip() else "?"
            if venv_borrows(cfg):
                if self.dry:
                    self.flipped = True
                    return Outcome(PLAN, f"环境在（Python {ver}），但设成了借用系统里装的包。会改成只用自己的包"
                                         f"（pyvenv.cfg 里 include-system-site-packages 改成 false），下一步把依赖装进环境。",
                                   f"The environment exists (Python {ver}) but borrows system packages. Would set "
                                   f"include-system-site-packages = false in pyvenv.cfg and install the dependencies "
                                   f"into it.")
                try:
                    stop_borrowing(cfg)
                except OSError as e:
                    return Outcome(FAIL, f"改不了 {self.where('inkthink', '.venv', 'pyvenv.cfg')}（{e}）。",
                                   f"Cannot edit pyvenv.cfg ({e}).",
                                   f"用{self.editor[0]}打开它，把 include-system-site-packages = true 改成 false，"
                                   f"再运行 {script}。",
                                   f"Open it in {self.editor[1]}, change include-system-site-packages = true to false, "
                                   f"then run {script} again.")
                self.flipped = True
                return Outcome(DONE, f"环境在（Python {ver}）。它原来借用系统里装的包，已改成只用自己的包"
                                     f"（pyvenv.cfg 里 include-system-site-packages = false），下一步把依赖装进环境。",
                               f"The environment exists (Python {ver}). It used to borrow system packages; it now "
                               f"uses only its own (include-system-site-packages = false). The next step installs "
                               f"the dependencies into it.")
            return Outcome(SKIP, f"环境已经建好（Python {ver}），不重建。", f"The environment already exists (Python {ver}).")
        argv = [self.python, "-m", "venv", self.venv]
        if self.dry:
            self.show_cmd(argv)
            return Outcome(PLAN, f"会建环境 {venv}（只用自己的包，不借系统里的）。",
                           f"Would create {venv} (its own packages only).")
        self.say(f"正在建环境 {venv} ……", f"Creating {venv} ...")
        self.show_cmd(argv)
        r = self._run(argv, changes=True, live=True, timeout=900)
        if r.code != 0 or not self.venv_py.is_file():
            if self.windows:
                fix = ("在 inkthink 文件夹里打开命令行，运行  python -m venv .venv  看它报什么错；"
                       f"改好后再运行 {script}。",
                       "Open a terminal in the inkthink folder and run  python -m venv .venv  to see the error; "
                       f"fix it and run {script} again.")
            else:
                py = shlex.quote(str(self.python))
                fix = (f"在终端里进到 inkthink 文件夹，运行  {py} -m venv .venv  看它报什么错。"
                       "Ubuntu、Debian 上系统自带的 python3 可能缺 venv 模块（要装 python3-venv），"
                       "也可以让 install.sh 用 uv 装一个 Python。\n"
                       f"改好后删掉建了一半的 {venv} 文件夹（如果有），再运行 {script}。",
                       f"In a terminal, go to the inkthink folder and run  {py} -m venv .venv  to see the error. "
                       "On Ubuntu and Debian the system python3 may lack the venv module (install python3-venv); "
                       "install.sh can also get a Python with uv.\n"
                       f"Then delete the half-made {venv} folder (if any) and run {script} again.")
            return Outcome(FAIL, "建环境没成功（上面是出错信息）。", "Creating the environment failed (see above).", *fix)
        return Outcome(DONE, f"环境建好了：{venv}", f"Created {venv}")

    def step_deps(self):
        argv = [self.venv_py, "-m", "pip", "install", "--disable-pip-version-check", "-r", self.req]
        manual = self.cmdline(argv)
        venv, script = self.venv_shown, self.script
        if not self.venv_py.is_file():
            if not self.dry:
                return Outcome(FAIL, f"找不到 {self.venv_py_shown}。", f"{self.venv_py_shown} is missing.",
                               f"删掉 {venv} 文件夹，再运行 {script}。",
                               f"Delete the {venv} folder and run {script} again.")
            self.show_cmd(argv)  # 演练、环境还没建
            return Outcome(PLAN, "建好环境以后，会用 pip 装 requirements.txt 里的依赖（要联网）。",
                           "After creating the environment, would pip-install requirements.txt (needs internet).")
        stamp = self.venv / STAMP
        try:
            same = stamp.is_file() and stamp.read_bytes() == self.req.read_bytes()
        except OSError:
            same = False
        if same and not self.flipped and self._probe(CORE_IMPORTS):
            return Outcome(SKIP, "依赖已经装好（requirements.txt 没变过），不重装。",
                           "Dependencies are already installed (requirements.txt unchanged).")
        if self.dry:
            self.show_cmd(argv)
            return Outcome(PLAN, f"会用 pip 装 requirements.txt 里的依赖（要联网；已经装好的不重装）。",
                           f"Would pip-install requirements.txt (needs internet; installed ones are kept).")
        self.say("正在装依赖（要联网，第一次要下载几十 MB，请稍等）……",
                 "Installing dependencies (needs internet; the first time downloads tens of MB) ...")
        self.show_cmd(argv)
        fix_zh = f"联网后重新运行 {script}（装好了的不会重装）。也可以{self.shell[0]}手动运行：\n  {manual}"
        fix_en = f"Connect to the internet and run {script} again (installed packages are kept), "
        fix_en += f"or run{self.shell[1]}:\n  {manual}"
        env = dict(self.env, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        r = self._run(argv, changes=True, live=True, env=env, timeout=3600)
        if r.code != 0:
            return Outcome(FAIL, "装依赖没成功（上面是 pip 的出错信息）。常见原因：没联网、下载太慢或被拦。",
                           "Installing dependencies failed (see pip's messages above). Usually: no internet, "
                           "a slow download, or a blocked connection.", fix_zh, fix_en)
        if not self._probe(CORE_IMPORTS):
            return Outcome(FAIL, "pip 跑完了，但环境里还是用不了 PyMuPDF、qrcode、numpy、Pillow 里的某一个。",
                           "pip finished, but PyMuPDF / qrcode / numpy / Pillow still cannot be imported.",
                           fix_zh, fix_en)
        try:
            shutil.copyfile(self.req, stamp)
        except OSError:
            pass  # 记不下来只是下次再跑一遍 pip
        return Outcome(DONE, "依赖装好了。", "Dependencies installed.")

    def claude_candidates(self):
        """能找到的 claude，按先后。Windows：命令行里的 claude、原生安装的位置、WinGet、VS Code 一类编辑器的扩展自带的。
        Mac、Linux：命令行里的 claude、官方原生安装的位置 ~/.local/bin/claude（编辑器扩展自带的在哪，官方没写，不找）。"""
        found, seen = [], set()

        def add(path, how, version=None):
            p = Path(path)
            if p.is_file() and norm_path(p, self.windows) not in seen:
                seen.add(norm_path(p, self.windows))
                found.append((p, how, version))

        w = shutil.which("claude", path=self.env.get("PATH", ""))
        if not self.windows:
            if w:
                add(w, "PATH")
            if self.env.get("HOME"):
                add(Path(self.env["HOME"]) / ".local" / "bin" / "claude", "native installer")
            return found
        if w:
            p = Path(w)
            p = p.with_suffix(p.suffix.lower())  # which() 按 PATHEXT 的写法给出 .EXE、.CMD
            if p.suffix.lower() in (".cmd", ".bat"):  # npm 装的：直接用包里的 claude.exe，参数不经过 cmd
                add(p.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe", "PATH (npm)")
            add(p, "PATH")
        home = self.env.get("USERPROFILE")
        if home:
            add(Path(home) / ".local" / "bin" / "claude.exe", "native installer")
        local = self.env.get("LOCALAPPDATA")
        if local:
            add(Path(local) / "Microsoft" / "WinGet" / "Links" / "claude.exe", "WinGet")
        if home:
            exts = []
            for editor in (".vscode", ".vscode-insiders", ".cursor", ".windsurf"):
                base = Path(home) / editor / "extensions"
                if base.is_dir():
                    for d in base.glob("anthropic.claude-code-*"):
                        exts.append((parse_version(d.name) or (0, 0, 0), d, editor))
            for ver, d, editor in sorted(exts, key=lambda x: x[0], reverse=True):
                add(d / "resources" / "native-binary" / "claude.exe", f"{editor} extension",
                    ver if ver != (0, 0, 0) else None)
        return found

    def step_claude(self):
        cands = self.claude_candidates()
        if not cands and not self.windows:
            brew_zh, brew_en = ("（或者  brew install --cask claude-code），", "(or  brew install --cask claude-code), ") \
                if self.platform == "darwin" else ("", "")
            return Outcome(
                FAIL, "没找到 claude 命令，插件装不了。", "The claude command was not found, so the plugin cannot be installed.",
                f"装 Claude Code 命令行版：在终端运行  {CLAUDE_SH}\n{brew_zh}装好后重新运行 {self.script}。",
                f"Install the Claude Code CLI: in a terminal run  {CLAUDE_SH}\n{brew_en}then run {self.script} again.")
        if not cands:
            return Outcome(
                FAIL, "没找到 claude 命令，插件装不了。", "The claude command was not found, so the plugin cannot be installed.",
                "装 Claude Code 命令行版：打开 PowerShell 运行  irm https://claude.ai/install.ps1 | iex\n"
                f"（或者  winget install Anthropic.ClaudeCode），装好后重新运行 {self.script}。\n"
                f"只用 VS Code 扩展的话：先在 VS Code 里装好 Claude Code 扩展并打开一次，再运行 {self.script}，"
                "它会用扩展自带的 claude.exe。",
                "Install the Claude Code CLI: in PowerShell run  irm https://claude.ai/install.ps1 | iex\n"
                f"(or  winget install Anthropic.ClaudeCode), then run {self.script} again.\n"
                "If you only use the VS Code extension: install it and open it once in VS Code, then run "
                f"{self.script}; it will use the claude.exe bundled with the extension.")
        if self.dry:  # 演练不运行 claude（连查版本也不跑）
            path, how, ver = cands[0]
            self.claude, self.claude_version = path, ver
            v = ".".join(map(str, ver)) if ver else ""
            return Outcome(PLAN, f"会用：{path}（{how}，版本 {v or '演练时不查'}）",
                           f"Would use: {path} ({how}, version {v or 'not checked in a dry run'})")
        # 按先后用第一个够新的（有 plugin configure 的）；都不够新就用能运行的里面最新的
        best = None
        for path, how, ver in cands:
            r = self._run([path, "--version"], timeout=60)
            if r.code != 0:
                continue
            got = parse_version(r.out) or ver
            if got and got >= MIN_CONFIGURE:
                best = (path, how, got)
                break
            if best is None or (got or (0,)) > (best[2] or (0,)):
                best = (path, how, got)
        if best is None:
            path, how, ver = cands[0]
            if self.windows:
                fix = ("在命令行里运行  claude --version  看报什么错；或者重装 Claude Code 命令行版"
                       "（PowerShell 里运行  irm https://claude.ai/install.ps1 | iex）。",
                       "Run  claude --version  to see the error, or reinstall the Claude Code CLI "
                       "(PowerShell:  irm https://claude.ai/install.ps1 | iex).")
            else:
                fix = (f"在终端里运行  {shlex.quote(str(path))} --version  看报什么错；或者重装 Claude Code 命令行版"
                       f"（在终端运行  {CLAUDE_SH}）。",
                       f"Run  {shlex.quote(str(path))} --version  in a terminal to see the error, or reinstall the "
                       f"Claude Code CLI (in a terminal:  {CLAUDE_SH}).")
            return Outcome(FAIL, f"找到了 {path}，但运行不了。", f"Found {path} but it does not run.", *fix)
        self.claude, how, self.claude_version = best
        v = ".".join(map(str, self.claude_version)) if self.claude_version else "?"
        zh, en = f"用的是：{self.claude}（{how}，版本 {v}）", f"Using: {self.claude} ({how}, version {v})"
        if "extension" in how:
            zh += "\n这是编辑器扩展自带的 claude.exe：这次安装用它，装好以后不再用到这个路径。"
            en += "\nThis is the claude.exe bundled with the editor extension; it is only used for this install."
        return Outcome(DONE, zh, en)

    def _same_dir(self, entry):
        p = entry.get("path") or ""
        if not p:
            return False
        p = Path(p)
        if p.name.lower() == "marketplace.json":
            p = p.parent.parent
        return norm_path(p, self.windows) == norm_path(self.plugin_dir, self.windows)

    def step_marketplace(self):
        argv = ["plugin", "marketplace", "add", str(self.plugin_dir)]
        if self.dry:
            self.show_cmd([self.claude, *argv])
            return Outcome(PLAN, f"会登记插件市场 {self.market}（已经登记过就跳过；演练不运行 claude，所以这里不知道登记过没有）。",
                           f"Would add the plugin marketplace {self.market} (skipped if already added; a dry run "
                           f"does not run claude, so it cannot tell).")
        r = self._claude("plugin", "marketplace", "list", "--json")
        entries = parse_json_out(r.out) if r.code == 0 else None
        if isinstance(entries, list):
            e = next((x for x in entries if isinstance(x, dict) and x.get("name") == self.market), None)
            if e and self._same_dir(e):
                return Outcome(SKIP, f"插件市场 {self.market} 已经登记过，指向这个文件夹。",
                               f"The marketplace {self.market} is already added from this folder.")
            if e:
                where = e.get("path") or e.get("repo") or e.get("url") or e.get("source") or "?"
                return Outcome(
                    FAIL, f"已经登记了一个同名的插件市场 {self.market}，但它指向别处：{where}\n"
                          f"为了不动那边装好的插件和它的设置，这次不改它。",
                    f"A marketplace named {self.market} is already added from somewhere else: {where}\n"
                    f"It is left untouched so the plugin installed from it keeps its settings.",
                    f"要改用这个文件夹：先运行  claude plugin marketplace remove {self.market}\n"
                    f"（会一并卸掉从那里装的 {self.plugin} 插件和它的设置），再运行 {self.script}。\n"
                    f"要继续用那边的：到那个文件夹里运行 {self.script}。",
                    f"To use this folder instead, run  claude plugin marketplace remove {self.market}\n"
                    f"(this also uninstalls the {self.plugin} plugin installed from it, with its settings), "
                    f"then run {self.script} again.\nTo keep the other one, run {self.script} from that folder.")
        self.say(f"正在登记插件市场 {self.market} ……", f"Adding the plugin marketplace {self.market} ...")
        self.show_cmd([self.claude, *argv])
        r = self._claude(*argv, changes=True)
        if r.code != 0:
            return Outcome(FAIL, f"登记插件市场没成功：\n{tail(r.text)}", f"Adding the marketplace failed:\n{tail(r.text)}",
                           "手动运行：claude " + self.cmdline(argv),
                           "Run it by hand: claude " + self.cmdline(argv))
        if "already" in r.text.lower():
            return Outcome(SKIP, f"插件市场 {self.market} 已经登记过。", f"The marketplace {self.market} was already added.")
        return Outcome(DONE, f"登记好了插件市场 {self.market}。", f"Added the marketplace {self.market}.")

    def step_plugin(self):
        argv = ["plugin", "install", self.plugin_id, "--scope", "user"]
        if self.dry:
            self.show_cmd([self.claude, *argv])
            return Outcome(PLAN, f"会安装插件 {self.plugin_id}（已经装过就跳过）。",
                           f"Would install the plugin {self.plugin_id} (skipped if already installed).")
        r = self._claude("plugin", "list", "--json")
        items = parse_json_out(r.out) if r.code == 0 else None
        if isinstance(items, dict):
            items = items.get("installed")
        mine = [x for x in items if isinstance(x, dict) and x.get("id") == self.plugin_id] if isinstance(items, list) else []
        user = next((x for x in mine if x.get("scope") in ("user", None)), None)
        if user:
            if user.get("enabled") is False:
                en_argv = ["plugin", "enable", self.plugin_id, "--scope", "user"]
                self.show_cmd([self.claude, *en_argv])
                r = self._claude(*en_argv, changes=True)
                if r.code != 0:
                    return Outcome(WARN, f"插件已经装着，但被关掉了；重新打开没成功：\n{tail(r.text)}",
                                   f"The plugin is installed but disabled, and enabling it failed:\n{tail(r.text)}",
                                   "在 Claude Code 里输入 /plugin，在 Installed 里把 inkpad 打开。",
                                   "In Claude Code, type /plugin and enable inkpad under Installed.")
                return Outcome(DONE, "插件已经装着，但被关掉了；已经重新打开。", "The plugin was installed but disabled; enabled it.")
            return Outcome(SKIP, f"插件 {self.plugin_id} 已经装好。", f"The plugin {self.plugin_id} is already installed.")
        self.say(f"正在安装插件 {self.plugin_id} ……", f"Installing the plugin {self.plugin_id} ...")
        self.show_cmd([self.claude, *argv])
        r = self._claude(*argv, changes=True)
        if r.code != 0:
            return Outcome(FAIL, f"安装插件没成功：\n{tail(r.text)}", f"Installing the plugin failed:\n{tail(r.text)}",
                           "手动运行：claude " + self.cmdline(argv),
                           "Run it by hand: claude " + self.cmdline(argv))
        return Outcome(DONE, f"插件 {self.plugin_id} 装好了。", f"Installed the plugin {self.plugin_id}.")

    def _manual_config(self, why_zh, why_en):
        """自动填不了：把要填的那一行打出来，说明贴到哪里；Windows、Mac 上还复制到剪贴板（Linux 上只打出来）。"""
        line = self.server_command()
        copied = False
        if not self.dry and self.windows:
            r = self._run([self._powershell(), "-NoProfile", "-NonInteractive", "-Command",
                           "Set-Clipboard -Value $env:INK_CLIP"],
                          env=dict(self.env, INK_CLIP=line), changes=True, timeout=60)
            copied = r.code == 0
        elif not self.dry and self.platform == "darwin":  # pbcopy 从标准输入读
            copied = self._run(["pbcopy"], input=line, changes=True, timeout=60).code == 0
        extra_zh = extra_en = ""
        if self.port != DEFAULT_PORT:
            extra_zh = f"\n「草稿纸服务地址」填：http://127.0.0.1:{self.port}"
            extra_en = f"\nSet \"server_url\" to: http://127.0.0.1:{self.port}"
        return Outcome(
            WARN, f"没能自动填好插件的启动命令：{why_zh}", f"Could not fill in the plugin's start command: {why_en}",
            f"在 Claude Code 里输入  /plugin configure {self.plugin_id}\n"
            f"把「启动草稿纸服务的命令」填成下面这一行{'（已复制到剪贴板）' if copied else ''}：\n  {line}{extra_zh}",
            f"In Claude Code, type  /plugin configure {self.plugin_id}\n"
            f"and set \"server_command\" to this line{' (copied to the clipboard)' if copied else ''}:\n  {line}{extra_en}")

    def step_configure(self):
        if not self.windows and '"' in str(self.repo):
            # 插件的 splitArgv 没有转义的写法：路径里又有双引号又有空格时，启动命令会被分错。演练时也照样说。
            return Outcome(FAIL, f"这个文件夹的路径里有双引号（\"）：{self.repo}\n插件认不了带双引号的启动命令，所以没有填。",
                           f"The folder path contains a double quote (\"): {self.repo}\nThe plugin cannot read a "
                           f"start command with a double quote in it, so it was not filled in.",
                           f"把路径里带双引号的那个文件夹改个名字，去掉双引号，然后重新运行 {self.script}。",
                           f"Rename the folder that has the double quote in its name, then run {self.script} again.")
        want = self.wanted_options()
        self.say("启动命令 / start command:  " + want["server_command"])
        argv = ["plugin", "configure", self.plugin_id, "--values-stdin"]
        if self.dry:
            self.show_cmd([self.claude, *argv])
            return Outcome(PLAN, "会把这一行填进插件设置的 server_command（已经是这一行就跳过）。",
                           "Would save this line as the plugin's server_command (skipped if already set).")
        if self.claude_version and self.claude_version < MIN_CONFIGURE:
            v = ".".join(map(str, self.claude_version))
            return self._manual_config(f"这个版本的 claude（{v}）还没有 plugin configure 命令（2.1.285 起才有）。",
                                       f"claude {v} has no `plugin configure` yet (it arrived in 2.1.285).")
        r = self._claude("plugin", "configure", self.plugin_id, "--json")
        cur = parse_json_out(r.out) if r.code == 0 else None
        inputs = {}
        if isinstance(cur, dict):
            raw = cur.get("inputs")
            if isinstance(raw, dict):
                inputs = raw
            configured = cur.get("configured")
            if isinstance(configured, list):
                inputs = {k: v for k, v in inputs.items() if k in configured}
        todo = {}
        for k, v in want.items():
            have = inputs.get(k)
            same = same_command(have, v, self.windows) if k == "server_command" else (str(have or "").rstrip("/") == v)
            if not same:
                todo[k] = v
        if not todo:
            return Outcome(SKIP, "插件的启动命令已经是这一行。", "The plugin's start command is already set to this line.")
        old = inputs.get("server_command")
        if old and "server_command" in todo:
            self.say(f"原来填的是：{old}\n改成这个文件夹的。", f"It was: {old}\nChanging it to this folder.")
        self.say("正在填插件的启动命令 ……", "Saving the plugin's start command ...")
        self.show_cmd([self.claude, *argv])
        r = self._claude(*argv, changes=True, input=json.dumps(todo))
        if r.code != 0:
            return self._manual_config(tail(r.text, 3) or f"exit {r.code}", tail(r.text, 3) or f"exit {r.code}")
        return Outcome(DONE, "填好了插件的启动命令（重开 Claude Code 后生效）。",
                       "Saved the plugin's start command (takes effect after restarting Claude Code).")

    def firewall_state(self):
        script = FW_CHECK.replace("__PORT__", str(self.port))
        r = self._run([self._powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                       "-EncodedCommand", encode_ps(script)], timeout=120)
        state = parse_json_out(r.out) if r.code == 0 else None
        return state if isinstance(state, dict) else None

    def step_firewall(self):
        manual_zh = ("以后要放行：右键「开始」按钮 →「终端（管理员）」，运行\n  powershell -ExecutionPolicy Bypass -File "
                     f"{quote(self.fw_script)} -Port {self.port}")
        manual_en = ("To allow it later: right-click Start -> Terminal (Admin), and run\n  powershell -ExecutionPolicy "
                     f"Bypass -File {quote(self.fw_script)} -Port {self.port}")
        if self.host.lower() in LOCAL_HOSTS:
            return Outcome(SKIP, "config.json 里设了只让本机连，不用放行防火墙。",
                           "config.json only accepts connections from this computer; no firewall rule is needed.")
        if self.platform == "darwin":
            return self._mac_firewall()
        if not self.windows:  # Linux：防火墙有好几种，不跑命令，只提一句
            return Outcome(WARN, f"如果这台电脑开着防火墙（比如 ufw），要让局域网里的设备能连 {self.port} 端口。",
                           f"If this computer runs a firewall (for example ufw), let devices on the local network "
                           f"reach port {self.port}.")
        state = self.firewall_state()
        if state is None:
            return Outcome(WARN, "查不了防火墙规则，这一步没做。", "Could not read the firewall rules; skipped this step.",
                           manual_zh, manual_en)
        allowed, why, blocked = judge_firewall(state, self.port, self.base_pythons())
        block_zh = ("有一条规则在挡这个 Python（多半是以前 Windows 防火墙弹窗时点了「取消」）。挡的规则比放行的优先，"
                    "平板可能连不上。\n要去掉它：按 Win+R 输入 wf.msc → 入站规则 → 找名字是 python、带红色禁止图标的，"
                    "右键「禁用规则」。")
        block_en = ("A rule blocks this Python (probably from pressing Cancel on a Windows Firewall prompt). Block "
                    "rules win over allow rules, so the tablet may not connect.\nTo remove it: Win+R, wf.msc -> "
                    "Inbound Rules -> the python rule with a red block icon -> Disable Rule.")
        if allowed:
            if blocked:
                return Outcome(WARN, f"{why[0]}。但是：\n{block_zh}", f"{why[1]}, but:\n{block_en}")
            return Outcome(SKIP, f"不用加规则。{why[0]}", f"No rule needed: {why[1]}.")
        if self.dry:
            return Outcome(PLAN, f"防火墙没放行 {self.port} 端口：会说明原因，弹一次管理员确认来加规则。",
                           f"Port {self.port} is not allowed by the firewall: would explain why and ask once for "
                           f"administrator approval to add a rule.")
        self.say(f"平板要通过局域网连这台电脑的 {self.port} 端口，Windows 防火墙现在挡着它。\n"
                 f"接下来会弹出一次管理员确认，只加一条规则「InkThink {self.port} (LAN)」：只允许同一局域网里的设备连 "
                 f"{self.port} 端口。\n点「否」也能装完，只是平板可能连不上，以后可以再加。",
                 f"The tablet connects to port {self.port} on this computer over the local network, and Windows "
                 f"Firewall is blocking it.\nAn administrator prompt will appear once, to add one rule "
                 f"\"InkThink {self.port} (LAN)\" that only lets devices on the local network reach port {self.port}.\n"
                 f"Choosing No still finishes the install; the tablet may just not be able to connect.")
        try:
            body = "\n".join(ln for ln in self.fw_script.read_text("utf-8-sig").splitlines()
                             if not ln.lstrip().startswith("#"))
        except OSError as e:
            return Outcome(WARN, f"读不到 open-firewall.ps1（{e}），没加规则。", f"Cannot read open-firewall.ps1 ({e}).",
                           manual_zh, manual_en)
        inner = "& {\n" + body + "\n} -Port " + str(self.port)
        r = self._run([self._powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                       FW_ELEVATE.replace("__ENC__", encode_ps(inner))], changes=True, timeout=600)
        if r.code == 1223:
            return Outcome(WARN, "你点了「否」，没有加防火墙规则。别的步骤照常做，只是平板可能连不上。",
                           "You chose No, so no firewall rule was added. The other steps go on as usual; the tablet "
                           "may not be able to connect.", manual_zh, manual_en)
        state = self.firewall_state()
        allowed, why, blocked = judge_firewall(state, self.port, self.base_pythons()) if state else (False, None, False)
        if not allowed:
            return Outcome(WARN, "没能加上防火墙规则。", "The firewall rule could not be added.", manual_zh, manual_en)
        if blocked:
            return Outcome(WARN, f"加好了防火墙规则，但是：\n{block_zh}", f"Added the firewall rule, but:\n{block_en}")
        return Outcome(DONE, f"加好了防火墙规则「InkThink {self.port} (LAN)」（只放行同一局域网里的设备）。",
                       f"Added the firewall rule \"InkThink {self.port} (LAN)\" (local network only).")

    def _mac_firewall(self):
        """macOS 的应用防火墙：只读开没开（不加 sudo），开着就说明第一次启动会弹窗，不改设置、不要管理员。
        开着时再只读一次「阻止所有传入连接」开没开：开着的话不弹窗，连接直接被拒，要先关掉它。
        输出里认 enabled、disabled（第三方的说法，没在 Mac 上验过）；读不出来、或者命令跑不了，给一句通用说明。"""
        allow_zh = "服务第一次启动时会弹窗问是否允许传入连接，请点「允许」；不点，平板连不上。"
        allow_en = ("the first time the service starts, macOS asks whether to allow incoming connections. "
                    "Click \"Allow\"; otherwise the tablet cannot connect.")
        r = self._run([MAC_FIREWALL, "--getglobalstate"], timeout=60)
        text = r.text.lower() if r.code == 0 else ""
        if "enabled" in text:
            # 「阻止所有传入连接」是另一个开关，用 --getblockall 单独读；man socketfilterfw 只说它显示开没开
            # （https://keith.github.io/xcode-man-pages/socketfilterfw.8.html）。输出的写法是第三方的说法，
            # 没在 Mac 上验过：关着时是 "Block all DISABLED!"（https://kolide.com/features/checks/mac-firewall），
            # 开着时按 "Block all ENABLED!" 认，原文没看到。读不了、读不出来，都当没开。
            b = self._run([MAC_FIREWALL, "--getblockall"], timeout=60)
            block = b.text.lower() if b.code == 0 else ""
            if re.search(r"\benabled\b", block) and "disabled" not in block:
                return Outcome(WARN, "macOS 的防火墙设成了「阻止所有传入连接」：平板连不上，也不会弹窗问。",
                               "The macOS firewall is set to block all incoming connections: the tablet cannot "
                               "connect, and macOS will not ask.",
                               "要关掉它：打开「系统设置」›「网络」›「防火墙」›「选项…」，取消勾选「阻止所有传入连接」。"
                               "关掉以后，服务第一次启动时会弹窗问是否允许传入连接，点「允许」。",
                               "To turn it off: System Settings › Network › Firewall › Options, untick \"Block all "
                               "incoming connections\". After that, the first time the service starts macOS asks "
                               "whether to allow incoming connections; click \"Allow\".")
            return Outcome(WARN, "macOS 的防火墙开着：" + allow_zh, "The macOS firewall is on: " + allow_en)
        if "disabled" in text:
            return Outcome(SKIP, "防火墙没开，不用放行。", "The macOS firewall is off; nothing needs to be allowed.")
        return Outcome(WARN, "查不了 macOS 的防火墙开没开。如果开着，" + allow_zh,
                       "Could not tell whether the macOS firewall is on. If it is, " + allow_en)

    def step_start(self):
        url = f"http://127.0.0.1:{self.port}/qr"
        argv = [self.venv_py, self.launch]
        if self.dry:
            self.show_cmd(argv)
            return Outcome(PLAN, f"会在后台启动草稿纸服务（已经在运行就不重复启动），然后打开配对二维码页 {url}",
                           f"Would start the ThinkPaper service in the background (unless it is already running), "
                           f"then open the pairing QR page {url}")
        self.say("正在启动草稿纸服务 ……", "Starting the ThinkPaper service ...")
        self.show_cmd(argv)
        r = self._run(argv, changes=True, cwd=str(self.root), timeout=120,
                      env=dict(self.env, PYTHONIOENCODING="utf-8"))
        if r.code != 0:
            if self.windows:
                fix = ("看 inkthink\\data\\server.log 最后几行；或者双击 inkthink\\start.bat，在窗口里启动，看得到出错信息。",
                       "Read the last lines of inkthink\\data\\server.log, or double-click inkthink\\start.bat to "
                       "run it in a window and see the error.")
            else:  # server.py 不带参数就在前台跑，按 Ctrl+C 停
                fix = ("看 inkthink/data/server.log 最后几行；或者在终端里进到 inkthink 文件夹，运行  .venv/bin/python server.py  "
                       "在前台启动，看得到出错信息（按 Ctrl+C 停）。",
                       "Read the last lines of inkthink/data/server.log, or in a terminal go to the inkthink folder and "
                       "run  .venv/bin/python server.py  to run it in the foreground and see the error (Ctrl+C stops it).")
            return Outcome(FAIL, f"服务没能启动：\n{tail(r.text, 4)}", f"The service did not start:\n{tail(r.text, 4)}", *fix)
        self.runner.open_url(url)
        if "already running" in r.out:
            return Outcome(SKIP, f"服务已经在运行；打开了配对二维码页 {url}\n"
                                 f"（刚更新过代码的话，要在二维码页上点「停止服务」再运行 {self.script}，才用上新代码。）",
                           f"The service is already running; opened the pairing QR page {url}\n"
                           f"(If you just updated the code, press \"Stop service\" on the QR page and run {self.script} "
                           "again to load it.)")
        return Outcome(DONE, f"服务启动了；打开了配对二维码页 {url}", f"The service started; opened the pairing QR page {url}")

    def step_agy_plugin(self):
        script = self.root / "tools" / "agy_plugin.py"
        url = f"http://127.0.0.1:{self.port}"
        argv = [self.venv_py, script, "install", "--home", str(self.home),
                "--python", str(self.venv_py), "--url", url]
        if self.dry:
            self.show_cmd(argv)
            return Outcome(
                PLAN,
                f"会把 Antigravity 插件装到 {self.home / '.gemini' / 'config' / 'plugins' / 'inkpad'}"
                f"（使用 {self.venv_py_shown}），并在 config.json 中启用 inkpad 与 inkpad/bridge。",
                f"Would install the Antigravity plugin into {self.home / '.gemini' / 'config' / 'plugins' / 'inkpad'} "
                f"(using {self.venv_py_shown}) and enable inkpad and inkpad/bridge in config.json.",
            )
        self.say("正在安装并启用 Antigravity 草稿纸插件 ……", "Installing and enabling the Antigravity plugin ...")
        self.show_cmd(argv)
        r = self._run(argv, changes=True, cwd=str(self.root), timeout=120,
                      env=dict(self.env, PYTHONUTF8="1", PYTHONIOENCODING="utf-8"))
        if r.code != 0:
            manual = self.cmdline(argv)
            return Outcome(
                FAIL,
                f"安装 Antigravity 插件没成功：\n{tail(r.text, 4)}",
                f"Installing the Antigravity plugin failed:\n{tail(r.text, 4)}",
                f"排查原因后重新运行 {self.script}，或{self.shell[0]}手动运行：\n  {manual}",
                f"Fix the error and run {self.script} again, or run manually{self.shell[1]}:\n  {manual}",
            )
        if "mcp_config.json" in r.out:
            return Outcome(
                WARN,
                "已装好并启用 Antigravity 插件（检测到旧的单独 inkpad MCP 登记，请运行 agy mcp remove inkpad 以免重复取页）。",
                "Installed and enabled the Antigravity plugin (legacy standalone inkpad MCP entry detected; run "
                "agy mcp remove inkpad to avoid duplicate delivery).",
            )
        return Outcome(
            DONE,
            "已装好并启用 Antigravity 插件与后台桥（inkpad/bridge）。",
            "Installed and enabled the Antigravity plugin and background bridge (inkpad/bridge).",
        )

    def step_codex_plugin(self):
        script = self.root / "tools" / "codex_setup.py"
        home = Path(self.env.get("CODEX_HOME") or self.home / ".codex").expanduser().resolve()
        env = dict(self.env, CODEX_HOME=str(home), PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        argv = [self.venv_py, script, "install", "--ask", "--port", str(self.port)]
        shown = list(argv)  # 给人看的那条：设置文件夹靠环境变量传的，照着打时没有，要写出来
        if home != self.default_codex_home.expanduser().resolve():
            shown += ["--codex-home", str(home)]
        if self.dry:
            self.show_cmd(shown)
            return Outcome(PLAN, f"会把草稿纸 MCP 和 $ink 技能装到 {home}，不自动批准工具。",
                           f"Would install the ThinkPaper MCP entry and $ink skill in {home}; "
                           "tool approvals are not bypassed.")
        self.show_cmd(shown)
        r = self._run(argv, changes=True, cwd=str(self.root), timeout=60, env=env)
        if r.code:
            # 脚本自己说清楚了的（几行，最后是照做的命令）全文放出来；意外的出错信息只取末尾
            _, known, said = r.text.partition(CODEX_ERROR)
            fix = self.cmdline(shown)
            return Outcome(FAIL, f"Codex 接入安装失败：\n{said.strip() if known else tail(r.text, 4)}",
                           "Codex setup failed (details above).",
                           f"照上面说的处理好，再重新运行 {self.script}。\n"
                           f"只想补这一步的，处理好以后{self.shell[0]}运行：\n  {fix}",
                           f"Do what the message above says, then run {self.script} again.\n"
                           f"To redo only this step afterwards, run{self.shell[1]}:\n  {fix}")
        return Outcome(DONE, "已写入 ThinkPaper MCP 登记并安装 $ink 技能，保留 Codex 的工具确认。",
                       "Registered the ThinkPaper MCP server and installed the $ink skill; "
                       "Codex tool approvals are unchanged.")

    # ---------- 整个流程

    STEPS = (
        ("python", "检查 Python 版本", "Check the Python version", ()),
        ("venv", "建环境", "Create the environment", ("python",)),
        ("deps", "装依赖", "Install dependencies", ("venv",)),
        ("claude", "找到 claude 命令", "Find the claude command", ("python",)),
        ("marketplace", "登记插件市场", "Add the plugin marketplace", ("claude",)),
        ("plugin", "安装插件", "Install the plugin", ("marketplace",)),
        ("configure", "填好插件的启动命令", "Fill in the plugin's start command", ("plugin",)),
        ("firewall", "查防火墙", "Check the firewall", ("python",)),
        ("start", "启动服务、打开配对二维码页", "Start the service and open the QR page", ("deps",)),
    )

    AGY_STEPS = (
        ("python", "检查 Python 版本", "Check the Python version", ()),
        ("venv", "建环境", "Create the environment", ("python",)),
        ("deps", "装依赖", "Install dependencies", ("venv",)),
        ("agy_plugin", "安装并启用 Antigravity 插件", "Install and enable the Antigravity plugin", ("venv",)),
        ("firewall", "查防火墙", "Check the firewall", ("python",)),
        ("start", "启动服务、打开配对二维码页", "Start the service and open the QR page", ("deps",)),
    )

    CODEX_STEPS = (*AGY_STEPS[:3],
                   ("codex_plugin", "安装 Codex 草稿纸接入", "Set up ThinkPaper for Codex", ("deps",)),
                   AGY_STEPS[-2],
                   ("start", "启动服务、打开配对二维码页", "Start the service and open the QR page",
                    ("deps", "codex_plugin")))

    def _active_steps(self):
        if self.target == "codex":
            return self.CODEX_STEPS
        if self.target == "agy":
            return self.AGY_STEPS
        if self.target == "all":
            return (*self.STEPS[:-2], self.AGY_STEPS[3], *self.STEPS[-2:])
        return self.STEPS

    def run_all(self):
        steps = self._active_steps()
        n = len(steps)
        title = "ThinkPaper 安装（演练：只列出会做什么，什么都不改）" if self.dry else "ThinkPaper 安装"
        title_en = "ThinkPaper install (dry run: nothing will be changed)" if self.dry else "ThinkPaper install"
        print(f"{title}\n{title_en}\n", file=self.out)
        status, cause = {}, {}  # cause：没做的步骤是因为第几步失败
        for i, (key, zh, en, needs) in enumerate(steps, 1):
            print(f"[{i}/{n}] {zh} / {en}", file=self.out)
            bad = [k for k in needs if status.get(k) in (FAIL, BLOCKED)]
            if bad:
                cause[key] = j = cause.get(bad[0]) or next(idx for idx, s in enumerate(steps, 1) if s[0] == bad[0])
                res = Outcome(BLOCKED, f"没做：第 {j} 步没成功。", f"Not run: step {j} did not succeed.")
            else:
                try:
                    res = getattr(self, "step_" + key)()
                except Exception as e:  # noqa: BLE001 - 意外出错也要说清楚是哪一步
                    res = Outcome(FAIL, f"这一步意外出错：{e!r}", f"Unexpected error: {e!r}",
                                  f"把这段输出发给作者；改好后重新运行 {self.script}。",
                                  f"Report this output; run {self.script} again after fixing it.")
            status[key] = res.status
            self.results.append((key, zh, en, res))
            self.say(f"{TAGS[res.status]}  {res.zh}", res.en)
            if res.fix_zh:
                self.say("怎么补 / How to fix:", indent=6)
                self.say(res.fix_zh, res.fix_en, indent=8)
            print(file=self.out)
            if key == "python" and res.status == FAIL:
                break
        return self.summary()

    def summary(self):
        print("—— 结果 / Summary ——", file=self.out)
        for i, (key, zh, en, res) in enumerate(self.results, 1):
            print(f"  {i}. {TAGS[res.status]:<12} {zh} / {en}", file=self.out)
        failed = [(i, zh) for i, (_, zh, _, res) in enumerate(self.results, 1) if res.status == FAIL]
        print(file=self.out)
        if self.dry:
            self.say("演练结束：什么都没改。去掉 --dry-run 再运行才会真的安装。",
                     "Dry run finished: nothing was changed. Run without --dry-run to install.", indent=0)
            return 0
        if failed:
            steps = "、".join(f"第 {i} 步（{zh}）" for i, zh in failed)
            self.say(f"没装完：{steps}没成功，见上面的说明。改好后重新运行 {self.script}，做过的步骤会跳过。",
                     f"Not finished: see the steps marked FAIL above. Fix them and run {self.script} again; finished "
                     "steps are skipped.", indent=0)
            return 1
        if any(res.status == WARN for *_, res in self.results):
            self.say("装好了，但有几处要你看一下：上面标着「注意 NOTE」的。",
                     "Installed, but see the items marked NOTE above.", indent=0)
        else:
            self.say("装好了。", "All set.", indent=0)
        if self.target == "codex":
            self.say("下一步：重开已登录的 Codex，在项目会话里发 $ink，按提示批准，再用平板扫二维码配对。"
                     "未自动取页时，发「看草稿纸」。",
                     "Next: reopen your signed-in Codex, send $ink in a project session and review tool approvals, "
                     "then pair using the QR code. If it does not fetch the page automatically, ask it to check ThinkPaper.",
                     indent=0)
        elif self.target == "agy":
            self.say("下一步：重启 Antigravity 桌面程序，用平板扫二维码配对，然后在对话里输入 /ink。",
                     "Next: restart the Antigravity desktop app, scan the QR code with the tablet, "
                     "then type /ink in the conversation.", indent=0)
        elif self.target == "all":
            self.say("下一步：重开 Claude Code 与 Antigravity 桌面程序，用平板扫二维码配对，然后在对话里输入 /ink。",
                     "Next: restart Claude Code and the Antigravity desktop app, scan the QR code with the tablet, "
                     "then type /ink in the conversation.", indent=0)
        else:
            self.say("下一步：重开 Claude Code（新装的插件和改过的设置重开以后才生效；VS Code 里可以用命令面板的"
                     "「Developer: Reload Window」），用平板扫二维码配对，然后在对话里输入 /ink。",
                     "Next: restart Claude Code (a newly installed plugin and changed settings take effect after a "
                     "restart; in VS Code you can run \"Developer: Reload Window\"), scan the QR code with the tablet, "
                     "then type /ink in the conversation.", indent=0)
        return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="ThinkPaper 一步安装（Windows、macOS；Linux 也能跑） / "
                                             "one-step install (Windows, macOS; also runs on Linux)")
    ap.add_argument("--dry-run", action="store_true",
                    help="只列出会做什么，什么都不改 / only list what would be done; change nothing")
    ap.add_argument("--agy", action="store_true",
                    help="安装 Antigravity 桌面程序插件（等价于 --client agy） / install for Antigravity desktop")
    ap.add_argument("--client", choices=("claude", "agy", "codex", "all"), default="claude",
                    help="选择客户端（默认 claude；all 保持原义：claude + agy） / select a client (default: claude; all = claude + agy)")
    ap.add_argument("--home", type=Path, help="用户主目录（仅供测试或自定义目录） / override user home directory")
    args = ap.parse_args(argv)
    target = "agy" if args.agy and args.client == "claude" else args.client
    return Installer(ROOT, Runner(), dry_run=args.dry_run, target=target, home=args.home).run_all()


if __name__ == "__main__":
    sys.exit(main())
