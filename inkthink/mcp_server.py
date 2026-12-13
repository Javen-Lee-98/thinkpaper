"""草稿纸（ThinkPaper）的 MCP 服务器：让 Claude Code 以外的命令行 AI（先针对 Codex CLI、Gemini CLI、Antigravity CLI）把草稿纸接成自己的工具。

2026-11-17「适配别的 AI 的第一步」（《产品定义》第 2 节「本子、对话、AI 的关系」最后一条；用户不在时暂定）。
形态不变：它是某个 AI 对话的另一种输入方式，带着那个对话的上下文和项目文件，不直连模型接口。

怎么工作：AI 的命令行把它当成 stdio 上的 MCP 服务起起来（JSON-RPC 2.0，一行一条，UTF-8；日志只写 stderr）。
它向草稿纸服务（server.py）的 /bridge/* 登记这个对话（和 Claude Code 插件 inkpad 走同一套接口，插件那条路一个字不改），
每 1.5 秒报到一次、取平板交来的投递（带 lease，交给 AI 以后才 ack，和插件一样不丢也不重复给）。
能叫醒的 Codex 对话由一条固定消息提醒来取；别的对话调 ink_wait 等。页和图都只经工具结果交给 AI。
写回纸上等工具和插件注册的同名（ink_reply、ink_show……），参数、说明、调 /bridge/* 前后做的事照插件来。

只用 Python 自带的库（3.10 能跑），不加依赖。用法见 README.md 的「接别的 AI（试验）」：
    python mcp_server.py [--url http://127.0.0.1:8765] [--ai Codex] [--label 文件夹名] [--cwd 文件夹] [--wait 45]
叫醒用 --wake auto|off、--codex 路径；也可以用环境变量 INKPAD_WAKE、INKPAD_CODEX、INKPAD_URL、INKPAD_AI、INKPAD_WAIT 给。

不打印、不外传：服务登记时回的访问码、带访问码的地址、二维码这些一概不碰（只取 submissionsDir）。
"""

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import prompt  # noqa: E402  固定规则（prompt.protocol()）：和插件放进 Claude 系统提示的是同一份
from tool_text import tools_for  # noqa: E402

NAME = "inkpad"
VERSION = "0.1.0"
# 认识的协议版本，新的在前（2026-07-28 那一版去掉了 initialize 握手，这里不支持它；客户端报别的版本时回 2025-11-25）
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
POLL_S = 1.5        # 和插件一样每 1.5 秒取一次：服务 20 秒（SESSION_ALIVE_S）没见到就当对话已关
RETRY_S = 3.0       # 连不上服务时，多久再试一次登记
WAIT_DEFAULT = 45   # ink_wait 默认等多久（秒）：比老版本 Codex 默认的 60 秒工具时限短
WAIT_MAX = 290      # 最多等多久：比 Codex 新版默认的 300 秒、Gemini CLI 默认的 600 秒都短
WAIT_AGY = 170      # agy 的工具时限是 3 分钟（180 秒，2026-11-19 实测）：未指定时默认 170 秒，上限也是 170 秒
PROBE_WAIT_S = 3
DRAIN_MAX = 20      # 换成对话自己的编号之前，最多从临时编号的队列里再取这么多条（见 Link.use_conversation_sid）
QUEUE_TIMEOUT_S = 30
ROUND_IDLE_S = 12
THREAD_ID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
AGY_CONV_KEY = "antigravity.google/conversation_id"
WAKE_MESSAGE = ("【草稿纸】用户在平板上交来了新的一页或卡片回答。调 ink_wait 取，会马上返回，图附在结果里。"
                "照草稿纸的规则看，需要写回时用 ink_reply。取完手边的、回完就结束这一轮，不用再调 ink_wait 等。")
CONNECTED = ("已接上草稿纸。用户在平板上点「AI」交来的页，会用一条以【草稿纸】开头的新消息叫你调 ink_wait 来取。"
             "现在不用等，这一轮可以结束。")
CONNECT_HEAD = "已接上草稿纸（{ai}，文件夹「{label}」）。"
TABLET_OPEN = "平板上开着草稿纸页面。"
TABLET_CLOSED = "平板现在没开着草稿纸页面。"
TARGET_HERE = "平板上开着的那本《{nb}》发往这个对话。"
TARGET_LOCAL = "平板上开着的那本设成了只在本地，不发给 AI。"
TARGET_UNSET = "平板上开着的那本还没选发往哪个对话：请用户在平板上点「AI」左边的小钮选这个对话。"
TARGET_OTHER = "平板上开着的那本现在不是发往这个对话：要发到这里，请用户在平板上点「AI」左边的小钮改选。"
CONNECT_QUEUED = "手边排着 {n} 页：现在调 ink_wait 取（会马上返回），照规则看、用 ink_reply 写回；取完就结束这一轮。"
CONNECT_WAKE = "现在没有排着的页。之后用户点「AI」交来的页，会有一条以【草稿纸】开头的新消息叫你调 ink_wait 取。这一轮可以结束。"
WAKE_REFUSED = "上次交页时，草稿纸没能叫醒这个对话。"
WAKE_UNLIKELY = "从对话编号看，草稿纸可能叫不醒这个对话。"
WAKE_ADVICE = "要让草稿纸自动叫醒对话，请在「本机 Codex」模式下开对话。也可以继续用这里，交页后说一声「看草稿纸」就能取页。"
CONNECT_MANUAL = ("现在没有排着的页。用户写完会在这里说一声（或再打一次 /ink），那时再调 ink_wait 取；"
                  "不用现在挂着等，除非用户明说要你等。这一轮可以结束。")
IMG_MAX = 5 * 1024 * 1024      # 一张图超过这么大不附（只给路径）
IMG_TOTAL = 15 * 1024 * 1024   # 一次结果里附的图加起来最多这么大
IMG_COUNT = 12                 # 一次结果里最多附几张图
IMG_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}

# 卡片留在平板上时，根据这个对话能不能叫醒，补一句怎么收回答。
CONFIRM_LATE = "等了约 45 秒，用户暂时没有回答，确认卡片还留在平板上。"
ASK_WAITS = [25, 25, 25, 15]
ASK_PENDING = "用户还没答，卡片留在平板上。不要替用户选，也不要按哪个选项先做下去。"
EDIT_PENDING = "用户还没选，卡片留在平板顶上。先别动这个文件，收到选择后按那里说的带上 mode 再调一次 ink_edit。"
CARD_WAKE = "用户答了会有一条新消息叫你调 ink_wait 来取，这一轮停在这里。"
CONFIRM_GUESS = "先按你的理解继续，并在回复里标明哪处是推测的。"  # 确认卡片和问话卡片不一样：没等到不停下（插件的 CONFIRM_LATE 也是这样）
CONFIRM_WAKE = "用户之后答了，会有一条新消息叫你调 ink_wait 来取。"
CARD_WAIT = "调 ink_wait 收之后的回答，照结果说的做。"
OFFLINE = ("草稿纸服务没有运行（连不上）。请用户在电脑上启动它：运行草稿纸所在文件夹里 inkthink 文件夹中的 start.bat。"
           "启动以后这里会自己连上，到时再调一次就行；在那之前不用反复调。")
OFFLINE_MAC_LINUX = ("草稿纸服务没有运行（连不上）。请用户在电脑上启动它：在终端里进到草稿纸所在文件夹里的 inkthink 文件夹，"
                     "运行 .venv/bin/python launch.py。启动以后这里会自己连上，到时再调一次就行；在那之前不用反复调。")
WINDOWS = os.name == "nt"  # 服务连不上时说哪一句（OFFLINE 还是 OFFLINE_MAC_LINUX），用的时候按这个选（测试里改它，不改 os.name）
NOTHING_YET = "还没有新的投递（等了 {n} 秒）。要接着等就再调一次 ink_wait。用户在对话里说了话，先回应用户。"
NO_PENDING = "现在没有排着的页。"
ENGLISH = {
    WAKE_MESSAGE: ("ThinkPaper | New tablet input. Call ink_wait now. Follow the paper rules. "
                   "Use ink_reply in English as needed. Stop when empty."),
    CONNECTED: "ThinkPaper is connected. End this turn and wait for a notification.",
    CONNECT_HEAD: "ThinkPaper connected to {ai} ({label}). ",
    TABLET_OPEN: "Tablet online. ",
    TABLET_CLOSED: "No tablet page is open. ",
    TARGET_HERE: "Notebook '{nb}' sends pages here. ",
    TARGET_LOCAL: "Local only. Select this session next to AI. ",
    TARGET_UNSET: "Select this session next to AI. ",
    TARGET_OTHER: "A different session is selected. Select this session next to AI. ",
    CONNECT_QUEUED: "{n} pending. Call ink_wait now and reply on the page. Stop when empty.",
    CONNECT_WAKE: "No pending pages. Tap AI to send a page. End this turn now.",
    CONNECT_MANUAL: "No pending pages. End this turn. Call ink_wait when the user asks you to check the page.",
    WAKE_REFUSED: "The previous notification failed. ",
    WAKE_UNLIKELY: "This session may not support notifications. ",
    WAKE_ADVICE: "Use local Codex or ask to check the page manually.",
    NOTHING_YET: "No new input after {n} seconds. Call ink_wait again to keep waiting unless the user spoke.",
    NO_PENDING: "No pending pages. ",
}
CRASHED = "草稿纸的 MCP 服务器出错，没有完成这次操作。"
LATE = "late-"  # 自己存下的迟到回答的编号开头（Link.stash）：不是服务给的投递，不向服务确认
LATE_HEAD = "【草稿纸·回答】刚才等卡片回答的那次调用没把回答交到你手里。用户在平板上是这样答的：\n"

# 给 AI 的说明（initialize 的 instructions 开头；后面接固定规则）
INTRO = (
    "这是「草稿纸」（ThinkPaper）的一组工具：用户在平板上的草稿纸里用笔写、画、圈，点「AI」把一页交给你这个对话，"
    "你把回答用蓝字写回纸上。用户输入 /ink、ink 或说「接上草稿纸」「连上草稿纸」「看草稿纸」时，调 ink_connect。"
    "用户说「等我在草稿纸上写的」、收到【草稿纸】叫你来取的消息，或 ink_connect 说手边排着页时，调 ink_wait。"
    "交来的页和图在结果里，照下面的规则看，用 ink_reply 写回纸上。结果会告诉你还有没有要取的、这一轮能结束还是要再调一次接着等。"
    "下面规则里说的「消息」就是 ink_wait（或 ink_snapshot、ink_scan）返回的结果。"
)
RULES_HEAD = "（这是这个对话第一次收到草稿纸交来的东西：先附上草稿纸的固定规则，之后不再附。）\n"
RULES_SEP = "\n\n———— 以下是这次交来的 ————\n\n"


def log(msg):
    """日志只写 stderr（stdout 只能有 MCP 消息）。不写访问码、地址、配置里的东西。"""
    try:
        sys.stderr.buffer.write(f"[inkpad-mcp] {msg}\n".encode("utf-8", "replace"))
        sys.stderr.buffer.flush()
    except (OSError, ValueError, AttributeError):
        pass


# ---------------------------------------------------------------- 给 AI 的文字

def for_ai(text, attached=False):
    """服务拼的消息、固定规则里写的是 Claude Code 的说法：工具名带 mcp__inkpad__ 前缀、「用 Read 看图」。经这里出去的去掉前缀；
    图附在结果里的，「用 Read 看」那几处改成说图附在后面（能读本机文件的照样可以按路径读）；「作为一条新消息送来」改成经 ink_wait 收。
    prompt.py 给 Claude 的原文不动。"""
    t = str(text or "").replace("mcp__inkpad__", "")
    if attached:
        t = re.sub(r"先用 ?Read ?看这(\S{1,3})张图：",
                   r"先看这\1张图（附在这条结果后面，次序和下面列的一样；能读本机文件的也可以按路径读）：", t)
        t = t.replace("每页一张图，用 Read 逐页看。",
                      "每页一张图，逐页看（各页的图按页的先后附在这条结果后面；能读本机文件的也可以按路径读）。")
        t = t.replace("用 Read 看这张图", "看这张图（附在这条结果后面）")
    t = t.replace("先用 Read 看消息里列的图", "先看消息里列的图（ink_wait 等工具的结果里附着这些图，也写着路径）")
    t = re.sub(r"作为一条新消息（(【草稿纸[^】]*】)）送来", r"由 ink_wait 交给你（以\1开头，照工具结果说的收取）", t)
    return re.sub(r"用 ?Read ?", "", t)


def rules():
    """固定规则（和插件放进系统提示的同一份），工具名去掉前缀。"""
    return for_ai(prompt.protocol())


def instructions():
    return INTRO + "\n\n" + rules()


AGY_NAME = re.compile(r"(?<![a-z0-9])agy(?![a-z0-9])")


def is_agy(client_name, client_title=""):
    """客户端是不是 Antigravity CLI（agy；2026-11-19 实测 1.5.12 报 antigravity-client）。"""
    for text in (client_name, client_title):
        low = " ".join(str(text or "").split()).lower()
        if "codex" in low or "claude" in low:
            return False
        if "antigravity" in low or AGY_NAME.search(low):
            return True
    return False


def known_ai(client_name, client_title=""):
    """客户端在 initialize 里报的已知名字 → 对应的 AI 名称；认不出返回空串。
    Antigravity（agy，实测报 antigravity-client）默认记作 Gemini，方便用户在平板上按熟悉的模型名认对话；需要区分时可传 --ai。"""
    for text in (client_name, client_title):
        low = " ".join(str(text or "").split()).lower()
        for key, ai in (("codex", "Codex"), ("gemini", "Gemini"), ("antigravity", "Gemini"), ("claude", "Claude")):
            if key in low:
                return ai
        if AGY_NAME.search(low):
            return "Gemini"
    return ""


def guess_ai(client_name, client_title=""):
    """客户端在 initialize 里报的名字 → 这个对话是哪个 AI。"""
    n = " ".join(str(client_name or "").split())
    t = " ".join(str(client_title or "").split())
    return known_ai(n, t) or n[:40] or t[:40] or "AI"


ABS_PATH = re.compile(r"^([a-zA-Z]:[\\/]|[\\/]{2}|/)")


# ---------------------------------------------------------------- 和草稿纸服务说话

class Reply:
    def __init__(self, ok, data=None, error="", offline=False):
        self.ok, self.data, self.error, self.offline = ok, data or {}, error, offline


class Offline(Exception):
    """连不上草稿纸服务。"""


class ToolError(Exception):
    """这次工具调用没办成：话照原样给 AI（结果里 isError）。"""


class Bridge:
    """/bridge/* 的 HTTP 客户端。不走系统代理（Windows 上 urllib 会读注册表里的代理，本机地址也可能被转出去）。"""

    def __init__(self, url):
        self.base = str(url or "").rstrip("/")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, method, path, body=None, timeout=30.0):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self.opener.open(req, timeout=timeout) as r:
                return Reply(True, parse_json(r.read()))
        except urllib.error.HTTPError as e:
            try:
                d = parse_json(e.read())
            except OSError:
                d = {}
            return Reply(False, d, str(d.get("error") or f"HTTP {e.code}"))
        except (urllib.error.URLError, OSError, ValueError) as e:  # 连不上、被拒、超时
            return Reply(False, {}, str(getattr(e, "reason", e)), offline=True)


def parse_json(raw):
    try:
        d = json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def find_codex(path):
    if path:
        return os.path.abspath(path) if os.path.isfile(path) else None
    if os.name == "nt":
        # 只在 PATH 指定的文件夹找，不顺带去这个对话的项目文件夹找。
        folders = [Path(folder.strip('"')) for folder in os.get_exec_path() if folder]
        for name in ("codex.cmd", "codex.exe", "codex.bat", "codex.com"):
            for folder in folders:
                candidate = folder / name
                if candidate.is_file():
                    return str(candidate.absolute())
        return None
    return shutil.which("codex")


def run_codex(path, args, *, version=False):
    """参数只有固定文字和验过的 UUID。Windows 批处理经 Unicode 命令行收参，不按终端代码页转码。"""
    command = [path, *args]
    env = None
    if os.name == "nt" and path.lower().endswith((".cmd", ".bat")):
        cmd = os.environ.get("COMSPEC") or os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "cmd.exe")
        # 路径单独放进环境变量，避免路径里的 % 被当作变量名。/d 不读启动命令，/v:off 保留感叹号。
        env = dict(os.environ, INKPAD_CODEX_CMD=path)
        words = " ".join(f'"{a}"' for a in args)
        command = f'"{cmd}" /d /v:off /s /c ""%INKPAD_CODEX_CMD%" {words}"'
    return subprocess.run(command, env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          stdout=subprocess.PIPE if version else subprocess.DEVNULL,
                          timeout=QUEUE_TIMEOUT_S,
                          creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)


class Delivery(NamedTuple):
    id: str
    text: str
    sid: str  # 从哪个队列取的。自己存下的卡片回答没有队列。


class Link:
    """这个对话和草稿纸服务的连接：登记、每 1.5 秒报到并取投递，取到的先放在手边，ink_wait 来要时交给 AI 再 ack。

    lease / ack 和插件（register.tsx 的 tick、deliver）一样：/bridge/poll 带 ack=1 取，服务先不删、30 秒没确认就再给一次；
    交给 AI 之后才 /bridge/ack。服务再给一次已经在手边的（还没交）就不管；交过的（ack 没成，比如服务正好重启）只补一次 ack，不再交。"""

    def __init__(self, bridge, sid, label, cwd, ai, wake="auto", codex=""):
        self.bridge, self.sid, self.label, self.cwd, self.ai = bridge, sid, label, cwd, ai
        self.started = int(time.time() * 1000)  # 这个对话（这个进程）什么时候开的：平板上选对话的单子里写「今天 14:05 开的」
        self.cond = threading.Condition()
        self.online = None  # 还没试过：第一次连上或连不上都记一笔日志
        self.registered_ai = None  # 当前编号上次登记用的 AI 名字
        self.ink = False  # 这个对话调过 ink_connect，以后重新登记也带上
        self.language = "zh"  # Local to this connection, independent of the tablet UI.
        self.about = ""  # 最近一次接上时模型给的概括，重新登记时也报给平板
        self.connecting = set()  # 正在办的 ink_connect 调用（见 tool_started、wake_if_idle）
        self.registration = threading.RLock()  # 换编号、登记、取页、退出按顺序办，读输入的线程不用这把锁
        self.conversation_sid = ""  # 按工具调用到达的顺序，只认第一个合格编号
        self.subdir = ""      # 服务的 submissions 文件夹：只从这里面取图附给 AI
        self.inbox = []       # 取到了、还没交给 AI 的投递
        self.held = {}        # 投递编号 -> ink_wait 拿走了、结果还没写给客户端的投递
        self.handed = set()   # 交给过 AI 的投递编号
        self.current = None   # 最近交给 AI 的那一次（报进度：在看、在改文件、这一轮结束）
        self.waiters = 0      # 正在 ink_wait 里等着的有几个
        self.wake, self.codex = wake, codex
        self.client_ai = known_ai(ai)  # 认出的客户端 AI，非 Codex 不走 codex queue
        self.is_agy = is_agy(ai)
        self.thread_id, self.turn_trigger = "", ""
        self.agy_conversation_id = ""  # 用作本机草稿纸服务的对话编号，不打印，也不触发 codex queue
        self.probe_started = False
        self.codex_version = None  # None 还没查到结果，空元组表示已经查过、不能用
        self.deferred = False   # 查版本期间收到了投递，查完再看是否还要叫
        self.wake_pending = None  # 最近一次叫醒；AI 来调连接以外的工具就清掉
        self.wake_count = 0
        self.wake_results = {}  # 对话编号 -> (第几次叫醒，是否排成功)，只在这个进程里记
        self.active_calls = set()
        self.done_after = None  # 当前页已写回，最后一个草稿纸工具结束后开始计时
        self.stop = threading.Event()
        self.thread = None
        self.last_try = 0.0
        self.lock = threading.Lock()
        self.settling = threading.Lock()  # 一页的结果写给客户端到向服务确认完这一段（见 McpServer.run_tool、round_over）

    def message(self, text):
        return ENGLISH[text] if self.language == "en" else text

    def wants_wake(self):
        return self.wake == "auto" and self.client_ai in ("", "Codex") and bool(self.thread_id) and self.turn_trigger != "exec"

    def can_wake(self):
        return self.wants_wake() and bool(self.codex_version)

    def may_wake(self):
        """会话和参数允许叫醒，版本可能还在查。"""
        return self.wants_wake() and self.codex_version != ()

    def wake_notice(self):
        """实际排消息的结果优先。没试过时，第 8 版编号只作提示，之后来页照常试。"""
        with self.cond:
            sid = self.thread_id.lower() or self.conversation_sid
            if not sid or self.client_ai not in ("", "Codex"):
                return ""
            result = self.wake_results.get(sid)
            if result is not None:
                return "" if result[1] else self.message(WAKE_REFUSED) + self.message(WAKE_ADVICE)
            try:
                work_like = uuid.UUID(sid).version == 8
            except ValueError:  # 编号不是这种写法（比如还没换成真编号的临时号）：不猜
                work_like = False
            if self.wake == "auto" and self.turn_trigger != "exec" and work_like:
                return self.message(WAKE_UNLIKELY) + self.message(WAKE_ADVICE)
            return ""

    def tool_started(self, call, meta, name=None):
        """按 tools/call 到达的顺序认会话，不能等工具线程争到时间片才记。"""
        meta = meta if isinstance(meta, dict) else {}
        thread_id = meta.get("threadId")
        turn = meta.get("x-codex-turn-metadata")
        agy_conv = meta.get(AGY_CONV_KEY)
        with self.cond:
            old = self.thread_id
            self.thread_id = thread_id if isinstance(thread_id, str) and THREAD_ID.fullmatch(thread_id) else ""
            self.turn_trigger = turn.get("turn_trigger") if isinstance(turn, dict) else None
            candidate = ""
            if self.is_agy:
                if isinstance(agy_conv, str) and THREAD_ID.fullmatch(agy_conv):
                    self.agy_conversation_id = agy_conv
                    candidate = agy_conv
            else:
                self.agy_conversation_id = ""
                if self.client_ai in ("", "Codex"):
                    candidate = self.thread_id
            if candidate:
                if not self.conversation_sid:
                    self.conversation_sid = candidate.lower()
                elif self.conversation_sid != candidate.lower():
                    log("这次工具调用带了别的对话编号，草稿纸沿用第一次认出的编号")
            # 连接只认对话、查状态。已有的叫醒和写回后的收尾计时照常走。
            if name == "ink_connect":
                self.connecting.add(call)  # 它数完手边的页（或出错返回）之前到的页不另叫醒：AI 就在这一轮里，结果会叫它来取
            else:
                if old != self.thread_id or not self.wants_wake():
                    self.deferred = False
                    self.done_after = None
                self.active_calls.add(call)
                self.wake_pending = None
            if self.wants_wake() and not self.probe_started:
                self.probe_started = True
                threading.Thread(target=self.probe_codex, name="inkpad-version", daemon=True).start()
            self.cond.notify_all()

    def connect_finished(self, call):
        with self.cond:
            self.connecting.discard(call)

    def drain(self):
        """把服务那边排在当前编号名下、报到线程还没来得及取的页取到手边（最多 DRAIN_MAX 条）。调的一方拿着 registration。"""
        for _ in range(DRAIN_MAX):
            if self.registered_ai is None or not self.online or not self.tick():
                break

    def tool_finished(self, call):
        with self.cond:
            self.active_calls.discard(call)
            if self.done_after is not None:
                self.done_after = time.monotonic() + ROUND_IDLE_S

    def probe_codex(self):
        version = ()
        try:
            path = find_codex(self.codex)
            if path:
                r = run_codex(path, ["--version"], version=True)
                m = re.match(rb"codex-cli\s+(\d+)\.(\d+)\.(\d+)(?![\d.])", r.stdout.strip())  # 后面带 -alpha.1 这类尾巴的也认
                version = tuple(map(int, m.groups())) if m and r.returncode == 0 else ()
                if version < (0, 149, 0):
                    version = ()
                    log("Codex 版本太旧或没认出来，这次用 ink_wait 等")
            else:
                log("没找到 Codex，这次用 ink_wait 等")
        except Exception:  # noqa: BLE001 - 查不到就不叫醒，不能停在「还在查」
            version = ()
            log("没能查到 Codex 版本，这次用 ink_wait 等")
        with self.cond:
            self.codex_version = version
            if version:
                self.codex = path
            else:
                self.done_after = None
            if self.deferred and self.inbox:
                self.wake_if_idle()
            self.deferred = False
            self.cond.notify_all()

    def wake_if_idle(self):
        """在 cond 内决定，一条新投递或迟到回答只走到这里一次。排消息本身交给另一个线程。"""
        if self.waiters or self.connecting or self.wake_pending or not self.wants_wake() or self.stop.is_set():
            return
        if self.codex_version is None:
            self.deferred = True
        elif self.can_wake():
            self.wake_count += 1
            attempt = self.wake_pending = self.wake_count
            threading.Thread(target=self.queue_message, args=(self.thread_id, attempt),
                             name="inkpad-queue", daemon=True).start()

    def queue_message(self, thread_id, attempt):
        args = ["queue", "--thread=" + thread_id, "--message=" + self.message(WAKE_MESSAGE)]
        if self.codex_version >= (0, 166, 0):
            args.append("--resume")
        try:
            result = run_codex(self.codex, args)
            with self.cond:
                sid = thread_id.lower()
                previous = self.wake_results.get(sid)
                if previous is not None and previous[0] > attempt:
                    return  # 较新的叫醒已经有结果了
                self.wake_results[sid] = (attempt, result.returncode == 0)
            if result.returncode == 0:
                return  # 排进对话只算叫过；只有 ink_wait 的结果写出后才确认投递。
            log(f"叫醒消息没排进去（退出码 {result.returncode}），投递留着")
        except subprocess.TimeoutExpired:
            log("排叫醒消息超时，投递留着")
        except Exception:  # noqa: BLE001 - 这一次没叫成，投递留着
            log("没能运行 Codex 排叫醒消息，投递留着")
        with self.cond:
            if not os.path.isfile(self.codex):
                self.codex_version = ()
                log("已找不到 Codex，这次用 ink_wait 等")
            if self.wake_pending == attempt:
                self.wake_pending = None
            # 只报手边还没交给 AI 的页（已经交到 AI 手里、等确认的不算没送到）。本地暂存的卡片回答没有 sid。
            # 取出清单就放开锁，报进展不能挡住 ink_wait。
            pending = [item for item in self.inbox if item.sid]
        for item in pending:
            self.progress(item, "unreachable")

    # -- 登记、报到
    def start(self):
        with self.lock:
            if self.thread:
                return
            self.thread = threading.Thread(target=self.loop, name="inkpad-poll", daemon=True)
            self.thread.start()

    def set_online(self, on):
        with self.lock:  # 报到的线程和工具调用可能同时发现：日志只记一笔
            changed, self.online = on != self.online, on
        if changed:
            log("已连上草稿纸服务" if on else "连不上草稿纸服务（服务没有运行？），之后每几秒再试一次")

    def use_conversation_sid(self):
        """工具线程先办完换号。服务没开也记住新编号，下次登记继续用它。"""
        with self.registration:
            sid = self.conversation_sid
            if not sid or self.sid == sid or self.stop.is_set():
                return
            # 临时编号的队列里可能还有报到线程没来得及取的页（用户在 AI 第一次调工具之前就在平板上选了它、交了页）：
            # 说再见之前先取到手边，不然它们留在一个再也没人来取的队列里。每条照旧记着是从临时编号取的，确认时用临时编号。
            self.drain()
            if self.registered_ai is not None:
                self.bridge.call("POST", "/bridge/bye", {"sid": self.sid}, timeout=5)
            self.sid = sid
            self.registered_ai = None
            self.hello()

    def hello(self, ink=False):
        with self.registration:
            if self.stop.is_set():
                return False
            ai = self.ai
            if ink:
                self.ink = True
                self.registered_ai = None  # 这次立即重报；失败后报到线程也会再试
            if self.registered_ai == ai and self.online:
                return True
            self.last_try = time.time()
            payload = {"sid": self.sid, "label": self.label, "cwd": self.cwd,
                       "ai": ai, "started": self.started, "ink": self.ink}
            if self.about:
                payload["hint"] = self.about
            r = self.bridge.call("POST", "/bridge/hello", payload, timeout=10)
            if r.ok:
                # 回话里还有访问码、地址、二维码：一概不碰，只取投递的文件夹
                self.subdir = str(r.data.get("submissionsDir") or "")
                self.registered_ai = ai
                self.set_online(True)
            elif r.offline:
                self.set_online(False)
            else:
                log("登记没成功：" + r.error)
            return r.ok

    def ensure(self):
        """工具调用前：还没连上就马上试一次。连不上抛 Offline。"""
        if not self.hello():
            raise Offline()

    def loop(self):
        while not self.stop.is_set():
            try:
                if self.done_after is not None:
                    self.round_over(if_idle=True)
                with self.registration:
                    if self.stop.is_set():
                        return
                    if self.registered_ai is None or not self.online:
                        if time.time() - self.last_try >= RETRY_S:
                            self.hello()
                    elif self.registered_ai != self.ai:  # 握手比工具调用晚，用握手报的名字重新登记
                        self.hello()
                    else:
                        self.tick()
            except Exception:  # noqa: BLE001 - 报到不能停：记一笔接着来
                log("报到时出错：" + traceback.format_exc().strip().splitlines()[-1])
            self.stop.wait(POLL_S)

    def withdrawn_for(self, sid):
        path = "/bridge/status?" + urllib.parse.urlencode({"sid": sid, "withdrawn": 1})
        r = self.bridge.call("GET", path, timeout=2)
        return set(r.data.get("withdrawn", ())) if r.ok else set()

    def discard_withdrawn(self):
        # 换过对话编号后，手边可能还有用临时编号取的页。每份按取它时的编号查。
        with self.cond:
            sids = {item.sid for item in self.inbox if item.sid}
        for sid in sids:
            if removed := self.withdrawn_for(sid):
                with self.cond:
                    self.inbox[:] = [item for item in self.inbox if item.sid != sid or item.id not in removed]

    def drop_if_withdrawn(self, sub):
        # 附图时平板也可能重交。写给客户端前再查这份，没写成的正常投递照旧可以放回去。
        with self.cond:
            item = self.held.get(sub)
        if item and item.sid and sub in self.withdrawn_for(item.sid):
            with self.cond:
                self.held.pop(sub, None)
            return True
        return False

    def tick(self):
        """向服务报到并取一条。返回服务这次给没给投递（给了的不一定是新的：已在手边的不再收，交过的只补确认）。"""
        sid = self.sid
        self.discard_withdrawn()
        r = self.bridge.call("GET", "/bridge/poll?sid=" + urllib.parse.quote(sid) + "&ack=1", timeout=15)
        if r.offline:
            self.set_online(False)
            return False
        if not r.ok:
            return False
        if r.data.get("unknown"):  # 服务重启过：重新登记
            self.registered_ai = None
            self.hello()
            return False
        sub = r.data.get("submission")
        if not isinstance(sub, dict) or not sub.get("id"):
            return False
        sub_id = str(sub["id"])
        item = Delivery(sub_id, str(sub.get("text") or ""), sid)
        with self.cond:
            again = sub_id in self.handed
            if sub_id in self.held or any(page.id == sub_id for page in self.inbox):
                return True
            idle = self.waiters == 0
        if again:  # 交给过 AI、服务没收到确认又给了一次：补一次确认，不再交
            self.ack(item)
            return True
        # 只有报到线程会从服务取页。先报排队，再把页交给工具，避免平板先收到「在看」又退回「排队中」。
        if idle:
            self.progress(item, "queued")
        with self.cond:
            self.inbox.append(item)
            self.wake_if_idle()
            self.cond.notify_all()
        log("收到草稿纸交来的一页")
        return True

    def ack(self, item):
        return self.bridge.call("POST", "/bridge/ack", {"sid": item.sid, "id": item.id}, timeout=10)

    def progress(self, item, stage):
        if item:
            self.bridge.call("POST", "/bridge/progress", {"sid": item.sid, "id": item.id, "stage": stage}, timeout=10)

    def working(self):
        """改文件、导入：这一轮在做重活（插件按 Write、Edit、ink_import、ink_edit 这些工具报）。"""
        self.progress(self.current, "working")

    def round_over(self, if_idle=False):
        """进程退出、又来等下一页，或已经写回且安静了一会儿：让平板按钮变回原样。"""
        with self.settling, self.cond:
            if if_idle and (self.active_calls or not self.can_wake() or self.done_after is None or time.monotonic() < self.done_after):
                return
            cur, self.current, self.done_after = self.current, None, None
        if cur:
            self.progress(cur, "done")

    def take(self, timeout, cancel):
        """返回（拿在手里的投递或 None，这次能否叫醒）。手边已有投递时直接取，否则最多等 3 秒定下这次的收法。
        拿到的这一条还不算交到：结果写给了客户端才 commit（向服务确认）；客户端取消了、没写出去就 release（放回去，下次 ink_wait 再给）。
        （2026-11-18 审查后改：原来一拿到就确认，这时取消或写不出去，服务那边已经删了，这一页就丢了。）"""
        deadline = time.monotonic() + timeout
        with self.cond:
            self.waiters += 1
            try:
                if self.codex_version is None and self.wants_wake() and not self.inbox:
                    self.cond.wait_for(lambda: self.inbox or self.codex_version is not None or not self.wants_wake() or cancel.is_set(),
                                       min(timeout, PROBE_WAIT_S))
                wake = self.can_wake() and not self.wake_notice()
                while True:
                    if cancel.is_set():
                        return None, False
                    if self.inbox:
                        item = self.inbox.pop(0)
                        self.held[item.id] = item
                        return item, wake
                    if wake:
                        return None, True
                    left = deadline - time.monotonic()
                    if left <= 0:
                        return None, False
                    self.cond.wait(min(left, 0.5))
            finally:
                self.waiters -= 1

    def commit(self, sub_id):
        """这一条的结果已经写给客户端了：记成交过，向服务确认。"""
        with self.cond:
            item = self.held.pop(sub_id, None)
            if item is None:
                return
            self.handed.add(sub_id)
        # commit 在 settling 内。并行的两次 ink_wait 也按实际交到的顺序收尾。
        if self.current:
            self.progress(self.current, "done")
        self.current, self.done_after = None, None
        if not item.sid:  # 自己存下的迟到回答（stash）：服务那边没有这一条，不用确认
            return
        self.ack(item)  # 没成（服务正好停了）：编号记在 handed 里，服务以后再给时只补确认
        self.current = item
        self.progress(item, "reading")  # 图就附在结果里：交出去就算在看了

    def release(self, sub_id):
        """这一条没交到（客户端取消了这次调用、结果写不出去、附图时出了错）：放回最前面，下次 ink_wait 再给。"""
        with self.cond:
            item = self.held.pop(sub_id, None)
            if item is not None:
                self.inbox.insert(0, item)
                self.cond.notify_all()

    def stash(self, text):
        """卡片上的回答服务已经给了，可是那次调用被客户端取消了、话没送到 AI：存下来，下次 ink_wait 交给它。"""
        with self.cond:
            self.inbox.append(Delivery(LATE + uuid.uuid4().hex[:8], LATE_HEAD + text, ""))
            self.wake_if_idle()
            self.cond.notify_all()

    def bye(self):
        self.stop.set()
        self.round_over()
        with self.registration:
            if self.registered_ai is not None:
                self.bridge.call("POST", "/bridge/bye", {"sid": self.sid}, timeout=5)
                self.registered_ai = None


# ---------------------------------------------------------------- 工具

TOOLS = tools_for("codex")
_reply_schema = next(t["inputSchema"] for t in TOOLS if t["name"] == "ink_reply")
REPLY_TYPES = _reply_schema["properties"]["items"]["items"]["properties"]["type"]["enum"]
TOOL_NAMES = [t["name"] for t in TOOLS]


def is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


class Out:
    """一次工具调用的结果：text 是给 AI 的话（出去前经 for_ai）；images_from 是从哪段文字里找要附的图（只认投递文件夹里的）；
    first 为 True 时前面附上固定规则（ink_wait 每个进程第一次等到投递时）。
    taken：ink_wait 拿在手里的那条投递的编号——结果写给了客户端才向服务确认，没写出去就放回去（McpServer.run_tool）。
    keep：这是用户在卡片上的回答（服务已经给了、不会再给）——没送到 AI 就存下来，下次 ink_wait 交。"""

    def __init__(self, text, images_from="", first=False, taken="", keep=False):
        self.text, self.images_from, self.first = str(text or ""), images_from or "", first
        self.taken, self.keep = taken, keep


class Tools:
    """各工具做的事：照插件 register.tsx 里同名工具的 tool.call 处理写（调哪个 /bridge/*、前后做什么、返回什么话）。
    每个返回 Out（或一句话）。没办成的抛 ToolError（结果里 isError），连不上服务抛 Offline。"""

    def __init__(self, link, cwd, wait_default, wait_set=False):
        self.link, self.cwd, self.wait_default, self.wait_set = link, cwd, wait_default, wait_set
        self.rules_given = False

    def abspath(self, p):
        return p if ABS_PATH.match(p) else os.path.join(self.cwd, p)

    def call(self, method, path, body=None, timeout=30.0):
        r = self.link.bridge.call(method, path, body, timeout)
        if r.offline:
            self.link.set_online(False)
            raise Offline()
        return r

    def body(self, **kw):
        out = {"sid": self.link.sid}
        out.update({k: v for k, v in kw.items() if v is not None})
        return out

    def wait_limits(self):
        """返回 (默认等多少秒, 最多等多少秒)。客户端是 agy 时未指定默认 170 秒、上限 170 秒（避开 agy 的 3 分钟工具时限）。"""
        with self.link.cond:
            agy = self.link.is_agy
        if agy:
            default = min(float(WAIT_AGY), float(self.wait_default)) if self.wait_set else float(WAIT_AGY)
            return default, float(WAIT_AGY)
        return float(self.wait_default), float(WAIT_MAX)

    def wait_timeout(self, args):
        try:  # 有的模型把数字写成字符串「"45"」：也认
            t = float(args.get("timeout")) if args.get("timeout") is not None and not isinstance(args.get("timeout"), bool) else 0.0
        except (TypeError, ValueError):
            t = 0.0
        default, cap = self.wait_limits()
        return max(1.0, min(cap, t if t > 0 else default))

    def ink_connect(self, args, cancel):
        msg = self.link.message
        with self.link.registration:
            if "language" in args:
                if args["language"] not in ("en", "zh"):
                    raise ToolError("language must be en or zh")
                self.link.language = args["language"]
            about = args.get("about")
            if isinstance(about, str) and (about := " ".join(about.split())[:40]):
                self.link.about = about
            self.link.ensure()
            if not self.link.hello(ink=True):
                raise Offline()
            # 服务那边排在这个对话名下、报到线程还没来得及取的页（比如重开对话以后留在队列里的）：先取到手边再数
            self.link.drain()
            r = self.call("GET", "/bridge/status?sid=" + urllib.parse.quote(self.link.sid))
        if not r.ok:
            raise ToolError("没能查到草稿纸的连接状态。")
        # 状态还含有访问地址和访问码。只取组句所需的字段，只有发往本对话才读书名。
        text = msg(CONNECT_HEAD).format(ai=self.link.ai, label=self.link.label)
        if r.data.get("tabletOnline"):
            text += msg(TABLET_OPEN)
            if r.data.get("isTarget"):
                text += msg(TARGET_HERE).format(nb=r.data.get("targetNb", ""))
            elif r.data.get("targetLocal"):
                text += msg(TARGET_LOCAL)
            elif r.data.get("targetUnset"):
                text += msg(TARGET_UNSET)
            else:
                text += msg(TARGET_OTHER)
        else:
            text += msg(TABLET_CLOSED)
        with self.link.cond:
            n = len(self.link.inbox)
            notice = self.link.wake_notice()
            self.link.connecting.discard(cancel)  # 数完了：这以后到的页照常叫醒（cancel 就是 tool_started 记下的那次调用）
            if n:
                return Out(text + notice + msg(CONNECT_QUEUED).format(n=n))
            if notice:
                return Out(text + msg(NO_PENDING) + notice)
            return Out(text + (msg(CONNECT_WAKE) if self.link.may_wake() else msg(CONNECT_MANUAL)))

    # -- 等平板交来的下一页（新的，插件那边由插件自己取、交进对话）
    def ink_wait(self, args, cancel):
        msg = self.link.message
        timeout = self.wait_timeout(args)
        if not self.link.may_wake():
            self.link.round_over()  # 仍靠等待的对话，又来等就算上一轮结束
        self.link.hello()   # 连不上也不马上回：报到的线程每几秒再试，等的这段时间里服务开了照样收得到
        self.link.discard_withdrawn()
        item, wake = self.link.take(timeout, cancel)
        if item is None:
            if cancel.is_set():
                return Out("")  # 客户端已经取消：这句不会发出去
            if not self.link.online:
                raise Offline()
            notice = self.link.wake_notice()
            if notice:
                return Out(msg(NO_PENDING) + notice)
            return Out(msg(CONNECTED) if wake else msg(NOTHING_YET).format(n=int(round(timeout))))
        # 每个进程第一次等到：固定规则附在前面（不是每家客户端都把 instructions 给模型看）
        first, self.rules_given = not self.rules_given, True
        return Out(item.text, item.text, first=first, taken=item.id)

    def ink_reply(self, args, cancel):
        self.link.ensure()
        items = args.get("items")
        items = [dict(it, path=self.abspath(it["path"])) if isinstance(it, dict) and it.get("type") == "figure" and isinstance(it.get("path"), str) else it
                 for it in items] if isinstance(items, list) else []
        sub = args.get("submission")
        r = self.call("POST", "/bridge/reply", self.body(submission=sub if isinstance(sub, str) and sub else None,
                                                          page=args.get("page") if is_num(args.get("page")) else None, items=items))
        if not r.ok:
            raise ToolError(f"没写成：{r.error}")
        # 客户端可能一看到上一页的结果就写回，这时先等它的 ack 和 reading 都办完。
        with self.link.settling, self.link.cond:
            if self.link.may_wake() and self.link.current and (not sub or sub == self.link.current.id):
                self.link.done_after = time.monotonic() + ROUND_IDLE_S
        later = "" if r.data.get("tabletOnline") else "（平板现在没打开草稿纸，下次打开那一页时会出现）"
        notes = [s for s in r.data.get("notes") or [] if isinstance(s, str) and s]
        if self.link.language == "en":
            later = "" if r.data.get("tabletOnline") else " The tablet is offline. Reopen the page to see the result."
            return Out(f"Written to {r.data.get('page', '')} ({r.data.get('count')} items).{later}"
                       + "".join("\n" + s for s in notes))
        return Out(f"已写到草稿纸：{r.data.get('page', '')}，共 {r.data.get('count')} 条{later}" + "".join("\n" + s for s in notes))

    def ink_show(self, args, cancel):
        path = args.get("path")
        if not isinstance(path, str) or not path:
            raise ToolError("缺少 path")
        self.link.ensure()
        r = self.call("POST", "/bridge/show", self.body(path=self.abspath(path), page=args.get("page") if is_num(args.get("page")) else None,
                                                         title=args.get("title") if isinstance(args.get("title"), str) else None), timeout=120)
        if not r.ok:
            raise ToolError(f"没推送成：{r.error}")
        book = r.data.get("nbTitle") if isinstance(r.data.get("nbTitle"), str) and r.data.get("nbTitle") else "推送"
        later = "平板上会弹出提示" if r.data.get("tabletOnline") else f"平板现在没打开草稿纸，打开后在「{book}」那本里"
        try:
            no = int(r.data.get("page")) + 1
        except (TypeError, ValueError):
            no = "?"
        return Out(f"已推到平板：「{r.data.get('title')}」（「{book}」第 {no} 页），{later}。"
                   "用户圈画后点「AI」交回来，用 ink_wait 收。")

    def ink_import(self, args, cancel):
        path = args.get("path")
        if not isinstance(path, str) or not path:
            raise ToolError("缺少 path")
        self.link.ensure()
        self.link.working()
        rep = args.get("replace")
        r = self.call("POST", "/bridge/import", self.body(path=self.abspath(path), title=args.get("title") if isinstance(args.get("title"), str) else None,
                                                           replace=rep if isinstance(rep, str) and rep else None, as_new=args.get("as_new") is True),
                      timeout=280)
        if not r.ok:
            raise ToolError(f"没导入成：{r.error}")
        later = "平板上会弹出提示" if r.data.get("tabletOnline") else "平板现在没打开草稿纸，打开后在左上角的本子列表里"
        if isinstance(r.data.get("updated"), str):
            remind = "\n" + r.data["remind"] if isinstance(r.data.get("remind"), str) and r.data.get("remind") else ""
            return Out(f"已原地更新《{r.data.get('title')}》（共 {r.data.get('pages')} 页，用户的手写保留）：{r.data['updated']}。"
                       f"平板上改过的页会标出改动处，可对比旧版。{remind}")
        return Out(f"已导入：《{r.data.get('title')}》，共 {r.data.get('pages')} 页，{later}。")

    def ink_snapshot(self, args, cancel):
        self.link.ensure()
        r = self.call("POST", "/bridge/snapshot", self.body(wait=15), timeout=40)
        if not r.ok:
            raise ToolError(f"没取到：{r.error}")
        text = str(r.data.get("text") or "")
        return Out(text, text)

    def ink_scan(self, args, cancel):
        self.link.ensure()
        nb, pages, region = args.get("nb"), args.get("pages"), args.get("region")
        r = self.call("POST", "/bridge/scan", self.body(
            nb=nb if isinstance(nb, str) and nb else None,
            pages=[p for p in pages if is_num(p)] if isinstance(pages, list) else None,
            only_new=args.get("only_new") is True,
            region=region if isinstance(region, list) and len(region) == 2 else None), timeout=280)
        if not r.ok:
            raise ToolError(f"没取到：{r.error}")
        text = str(r.data.get("text") or "")
        return Out(text, text)

    def ink_confirm(self, args, cancel):
        qs = args.get("questions")
        if not isinstance(qs, list) or not qs:
            raise ToolError("缺少 questions")
        self.link.ensure()
        sub = args.get("submission")
        r = self.call("POST", "/bridge/confirm", self.body(submission=sub if isinstance(sub, str) and sub else None,
                                                            page=args.get("page") if is_num(args.get("page")) else None, questions=qs), timeout=60)
        if not r.ok:
            raise ToolError(f"没问成：{r.error}")
        cid = str(r.data.get("id"))
        if not r.data.get("tabletOnline"):
            self.call("POST", "/bridge/confirm-wait", {"id": cid, "wait": 0, "last": True})
            return Out("平板现在没打开草稿纸：确认卡片已经留在那一页，用户打开后回答会出现在 ink_wait 等到的结果里。"
                       + self.card_followup(confirm=True))
        # 共等约 45 秒（25 + 20），和插件的 waitConfirm 一样；被客户端取消了也记一下「不等了」，之后的回答经 ink_wait 收
        for k, wait in enumerate((25, 20)):
            stop = cancel.is_set()
            last = k == 1 or stop
            w = self.link.bridge.call("POST", "/bridge/confirm-wait", {"id": cid, "wait": 0 if stop else wait, "last": last}, timeout=wait + 15)
            if not w.ok:
                return Out(f"没等到回答：{w.error}。先按你的理解继续，并在回复里标明哪处是推测的。")
            if isinstance(w.data.get("text"), str):
                return Out(w.data["text"], keep=True)  # 用户答了：这次调用要是被取消了，回答存下来经 ink_wait 交
            if last:
                break
        return Out(CONFIRM_LATE + self.card_followup(confirm=True))

    def card_followup(self, confirm=False):
        wake = self.link.can_wake() and not self.link.wake_notice()
        if confirm:
            return CONFIRM_GUESS + (CONFIRM_WAKE if wake else CARD_WAIT)
        return CARD_WAKE if wake else CARD_WAIT

    def wait_card(self, path, cid, pending_text, cancel, edit=False):
        """问话卡片、「覆盖还是另存」卡片：一次最多挂 25 秒，连着等几次，共约一分半（插件的 waitAsk、waitEdit）。
        最后一次还没答：服务记下「不等了」，之后的回答经 ink_wait 收。被客户端取消了也照样记一下（等 0 秒、last）。
        返回 (给 AI 的话, 是不是用户已经答了)：答了的那句服务不会再给，调用的地方标 keep，没送到 AI 就存下来。"""
        pending = ""
        for k, wait in enumerate(ASK_WAITS):
            stop = cancel.is_set()
            last = k == len(ASK_WAITS) - 1 or stop
            r = self.link.bridge.call("POST", path, {"id": cid, "wait": 0 if stop else wait, "last": last}, timeout=wait + 15)
            if not r.ok:
                again = None if last else self.link.bridge.call("POST", path, {"id": cid, "wait": 0, "last": True}, timeout=15)
                if again is not None and again.ok and isinstance(again.data.get("text"), str):
                    return again.data["text"], True
                who = "用户选" if edit else "回答"
                return f"没等到{who}（{r.error}）。{pending_text}", False
            if isinstance(r.data.get("text"), str):
                if not edit or not r.data.get("pending"):
                    return r.data["text"], True  # 答了（或选了、已留底或另存好）、忽略了、或卡片撤下了
                pending = r.data["text"]
            if last:
                break
        return pending or pending_text, False

    def ink_ask(self, args, cancel):
        q = args.get("question").strip() if isinstance(args.get("question"), str) else ""
        res = args.get("result").strip() if isinstance(args.get("result"), str) else ""
        if not q and not res:
            raise ToolError("要给 question（要用户回答的一句话）或 result（纸上放不下的结果）")
        if q and res:
            raise ToolError("question 和 result 只给一个：问问题和给结果分两张卡片")
        opts = [o for o in args.get("options") or [] if isinstance(o, str) and o.strip()] if isinstance(args.get("options"), list) else []
        if len(opts) > 4:
            raise ToolError("options 最多 4 个")
        self.link.ensure()
        body = self.body(question=q, options=opts, handwrite=args.get("handwrite") is not False) if q else self.body(result=res)
        r = self.call("POST", "/bridge/ask", body)
        if not r.ok:
            raise ToolError(f"没发成：{r.error}")
        if r.data.get("offline"):
            return Out("平板现在没打开草稿纸，卡片没发出去：改在对话里问用户。" if q else "平板现在没打开草稿纸，卡片没发出去：把结果直接写在对话里。")
        if res:
            return Out("结果卡片已经显示在平板顶上，用户看完点「知道了」它就消失；不用等。")
        text, answered = self.wait_card("/bridge/ask-wait", str(r.data.get("id")), ASK_PENDING, cancel)
        if not answered:
            text += self.card_followup()
        return Out(text, text, keep=answered)  # 手写的回答：那张图附在结果里

    def ink_edit(self, args, cancel):
        path = args.get("path")
        if not isinstance(path, str) or not path:
            raise ToolError("缺少 path（要改的那个原文件）")
        mode = args.get("mode") if args.get("mode") in ("overwrite", "saveas") else None
        if args.get("mode") not in (None, "") and not mode:
            raise ToolError("mode 只能是 overwrite（覆盖原文件）或 saveas（另存一份）；不知道用户要哪种就不填，在平板上问")
        self.link.ensure()
        self.link.working()
        r = self.call("POST", "/bridge/edit", self.body(path=self.abspath(path), mode=mode), timeout=120)
        if not r.ok:
            raise ToolError(f"没办成：{r.error}")
        if isinstance(r.data.get("ask"), str) and r.data.get("ask"):
            text, answered = self.wait_card("/bridge/edit-wait", r.data["ask"], EDIT_PENDING, cancel, edit=True)
            if not answered:
                if text == prompt.EDIT_PENDING:
                    text = EDIT_PENDING
                text += self.card_followup()
            return Out(text, keep=answered)
        return Out(r.data.get("text") or "")


# ---------------------------------------------------------------- 附图

def attach_images(text, subdir):
    """消息里列的图（只认草稿纸投递文件夹里的 png/jpg），读出来作为 MCP 的 image 内容附上。
    返回 (内容列表, 没附上的 [(路径, 为什么)])。太大的、超过张数或总大小的不附，只在文字里说明。"""
    if not text or not subdir:
        return [], []
    flags = re.IGNORECASE if os.name == "nt" else 0
    pat = re.compile(re.escape(subdir.rstrip("\\/")) + r"[\\/][^\s（）()「」【】：，。；;、\"'<>|*?]+?\.(?:png|jpe?g)(?![A-Za-z0-9_])", flags)
    try:
        root = os.path.normcase(os.path.realpath(subdir)).rstrip("\\/") + os.sep
    except OSError:
        return [], []
    seen, out, dropped, total = [], [], [], 0
    for m in pat.finditer(text):
        p = m.group(0)
        if p in seen:
            continue
        seen.append(p)
        try:
            real = os.path.realpath(p)
        except OSError:
            continue
        if not os.path.normcase(real).startswith(root) or not os.path.isfile(real):  # 只认投递文件夹里面的（挡 ..）
            continue
        size = os.path.getsize(real)
        if size > IMG_MAX:
            dropped.append((p, f"太大（{size / 1048576:.1f} MB）"))
            continue
        if len(out) >= IMG_COUNT or total + size > IMG_TOTAL:
            dropped.append((p, "这次附的图已经够多"))
            continue
        try:
            raw = Path(real).read_bytes()
        except OSError:
            continue
        total += len(raw)
        out.append({"type": "image", "data": base64.b64encode(raw).decode("ascii"),
                    "mimeType": IMG_TYPES.get(os.path.splitext(real)[1].lower(), "image/png")})
    return out, dropped


def dropped_note(dropped):
    if not dropped:
        return ""
    rows = "\n".join(f"- {p}：{why}" for p, why in dropped)
    return (f"\n\n（下面 {len(dropped)} 张图没有附在结果里：能读本机文件的，按路径读；读不了的，在对话里告诉用户哪几张没看到。）\n" + rows)


# ---------------------------------------------------------------- MCP（stdio 上的 JSON-RPC 2.0）

class McpServer:
    def __init__(self, opts, inp=None, out=None):
        self.opts = opts
        self.inp = inp or sys.stdin.buffer
        self.out = out or sys.stdout.buffer
        self.out_lock = threading.Lock()
        self.cancels = {}
        self.fixed_ai = opts.ai
        sid = str(uuid.uuid4())  # AI 第一次调工具前，先让平板看得到这个对话
        self.link = Link(Bridge(opts.url), sid, opts.label, opts.cwd, opts.ai or "AI", opts.wake, opts.codex)
        self.tools = Tools(self.link, opts.cwd, opts.wait, getattr(opts, "wait_set", False))

    # -- 写
    def send(self, msg):
        """写一条给客户端。返回写出去了没有（管道断了、已经关了是 False）。"""
        data = json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        with self.out_lock:
            try:
                self.out.write(data)
                self.out.flush()
                return True
            except (OSError, ValueError):
                return False

    def result(self, mid, res):
        return self.send({"jsonrpc": "2.0", "id": mid, "result": res})

    def error(self, mid, code, message):
        self.send({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}})

    # -- 读
    def serve(self):
        try:
            while True:
                raw = self.inp.readline()
                if not raw:
                    break
                line = raw.strip().lstrip(b"\xef\xbb\xbf")
                if not line:
                    continue
                try:
                    msg = json.loads(line.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    self.error(None, -32700, "Parse error")
                    continue
                try:
                    self.handle(msg)
                except Exception:  # noqa: BLE001 - 一条消息出错不把整个程序弄死
                    log("处理消息出错：" + traceback.format_exc().strip().splitlines()[-1])
                    if isinstance(msg, dict) and msg.get("id") is not None and "method" in msg:
                        self.error(msg.get("id"), -32603, "Internal error")
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()

    def shutdown(self):
        try:
            self.link.bye()
        except Exception:  # noqa: BLE001
            pass
        log("退出")

    def handle(self, msg):
        if isinstance(msg, list):  # 2025-06-18 起不支持批量
            self.error(None, -32600, "Invalid Request: batch is not supported")
            return
        if not isinstance(msg, dict):
            self.error(None, -32600, "Invalid Request")
            return
        method, has_id, mid = msg.get("method"), "id" in msg, msg.get("id")
        if method is None:  # 对方回我们的请求（我们不发请求）：不理
            return
        if not isinstance(method, str):
            if has_id:
                self.error(mid, -32600, "Invalid Request")
            return
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if not has_id:  # 通知：不回话
            if method == "notifications/initialized":
                self.link.start()
            elif method == "notifications/cancelled":
                ev = self.cancels.get(json.dumps(params.get("requestId")))
                if ev:
                    ev.set()
                    with self.link.cond:
                        self.link.cond.notify_all()
            return
        if method == "initialize":
            self.initialize(mid, params)
        elif method == "ping":
            self.result(mid, {})
        elif method == "tools/list":
            self.link.start()
            self.result(mid, {"tools": TOOLS})
        elif method == "tools/call":
            key, ev = json.dumps(mid), threading.Event()
            self.link.tool_started(ev, params.get("_meta"), params.get("name"))
            self.link.start()
            self.cancels[key] = ev
            threading.Thread(target=self.run_tool, args=(mid, key, ev, params), name="inkpad-tool", daemon=True).start()
        else:
            self.error(mid, -32601, f"Method not found: {method}")

    def initialize(self, mid, params):
        asked = params.get("protocolVersion")
        version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        info = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
        client_name, client_title = info.get("name"), info.get("title")
        known = known_ai(client_name, client_title)
        agy = is_agy(client_name, client_title)
        ai = self.fixed_ai or known or guess_ai(client_name, client_title)
        with self.link.cond:
            self.link.ai = ai
            self.link.client_ai = known or known_ai(self.fixed_ai)
            self.link.is_agy = agy or (not known and is_agy(self.fixed_ai))
            if not self.link.is_agy:
                self.link.agy_conversation_id = ""
            if not self.link.wants_wake():
                self.link.deferred = False
                self.link.done_after = None
            self.link.cond.notify_all()
        self.result(mid, {"protocolVersion": version, "capabilities": {"tools": {}},
                          "serverInfo": {"name": NAME, "version": VERSION}, "instructions": instructions()})

    def run_tool(self, mid, key, ev, params):
        name, args = params.get("name"), params.get("arguments")
        try:
            self.link.use_conversation_sid()
            if name not in TOOL_NAMES:
                self.error(mid, -32602, f"Unknown tool: {name}")
                return
            if args is None:
                args = {}
            o, whole = None, False
            if not isinstance(args, dict):
                res = {"content": [{"type": "text", "text": "arguments 要是一个对象"}], "isError": True}
            else:
                res, o, whole = self.call_tool(name, args, ev)
            if o is not None and o.taken:
                # 手里拿着一页：写出去、向服务确认（或放回去）一气做完——客户端收到结果马上又来 ink_wait 时，
                # 那边「上一页这一轮结束」的一步（Link.round_over）等这里办完再走，不会抢在「在看」前面
                with self.link.settling:
                    if self.link.drop_if_withdrawn(o.taken):
                        if o.first:
                            self.tools.rules_given = False
                        if not ev.is_set():
                            self.result(mid, {"content": [{"type": "text", "text": "这一页已被收回或改发。用 ink_wait 取下一页。"}]})
                        return
                    self.settle(o, whole and not ev.is_set() and self.result(mid, res))
                return
            # 客户端已经取消了这次调用：不再回话。没取消的写出去，写成了才算送到
            got = whole and not ev.is_set() and self.result(mid, res)
            if not whole and not ev.is_set():
                self.result(mid, res)  # 出错的那句话照样回
            self.settle(o, got)
        finally:
            if name == "ink_connect":
                self.link.connect_finished(ev)
            else:
                self.link.tool_finished(ev)
            self.cancels.pop(key, None)

    def settle(self, o, got):
        """工具的结果送到客户端了没有（got），决定手里的东西怎么办：ink_wait 拿着的那一页，送到了才向服务确认，没送到放回去下次再给；
        用户在卡片上的回答（服务不会再给），没送到就存下来经 ink_wait 交。（2026-11-18 审查后加）"""
        if o is None:
            return
        if o.taken:
            if got:
                self.link.commit(o.taken)
            else:
                self.link.release(o.taken)
                if o.first:
                    self.tools.rules_given = False  # 固定规则也没送到：下次等到时再附
        elif o.keep and not got:
            self.link.stash(o.text)

    def call_tool(self, name, args, ev):
        """返回 (给客户端的结果, 工具的 Out（工具自己就出错的是 None）, 结果里是不是工具要说的整段话（不是出错的那句）)。"""
        o = None
        try:
            o = getattr(self.tools, name)(args, ev)
            if not isinstance(o, Out):
                o = Out(o)
            images, dropped = attach_images(o.images_from, self.link.subdir) if o.images_from else ([], [])
            # 连接回话已经是固定措辞；书名、文件夹名里即使含有 Read 也要照原样给。
            body = o.text if name == "ink_connect" else for_ai(o.text, attached=bool(images)) + dropped_note(dropped)
            if o.first:
                body = RULES_HEAD + rules() + RULES_SEP + body
            if o.taken:
                with self.link.cond:
                    remaining = len(self.link.inbox)
                    notice = self.link.wake_notice()
                    wake = self.link.can_wake()
                if remaining:
                    body += f"\n\n还有 {remaining} 条在等：回完这一条再调一次 ink_wait，马上返回。"
                elif notice:
                    body += "\n\n回完这一条就可以结束。" + notice
                elif wake:
                    body += "\n\n回完这一条就结束这一轮，下次会有新消息叫你来取。"
                else:
                    body += "\n\n回完这一条，用户没让你停，就再调 ink_wait 等下一页。"
                if self.link.language == "en":
                    body += "\n\nUse English on the page and in chat unless the user asks for another language."
            return {"content": [{"type": "text", "text": body}] + images}, o, True
        except ToolError as e:
            return {"content": [{"type": "text", "text": for_ai(str(e))}], "isError": True}, o, False
        except Offline:
            return {"content": [{"type": "text", "text": OFFLINE if WINDOWS else OFFLINE_MAC_LINUX}], "isError": True}, o, False
        except Exception:  # noqa: BLE001
            log(f"{name} 出错：" + traceback.format_exc().strip().splitlines()[-1])
            return {"content": [{"type": "text", "text": CRASHED}], "isError": True}, o, False


def options(argv=None):
    ap = argparse.ArgumentParser(description="草稿纸（ThinkPaper）的 MCP 服务器：让别的命令行 AI 把草稿纸接成自己的工具")
    ap.add_argument("--url", default=os.environ.get("INKPAD_URL") or "http://127.0.0.1:8765", help="草稿纸服务的地址（默认 http://127.0.0.1:8765）")
    ap.add_argument("--ai", default=os.environ.get("INKPAD_AI") or "", help="这个对话是哪个 AI（不给就按客户端报的名字猜）")
    ap.add_argument("--wake", choices=("auto", "off"), default=os.environ.get("INKPAD_WAKE") or "auto", help="自动叫醒 Codex 对话，或关掉叫醒")
    ap.add_argument("--codex", default=os.environ.get("INKPAD_CODEX") or "", help="Codex 程序的路径，默认从 PATH 找")
    ap.add_argument("--label", default="", help="平板上显示的文件夹名（默认是 --cwd 的文件夹名）")
    ap.add_argument("--cwd", default="", help="这个对话的项目文件夹（默认是进程的当前目录）")
    ap.add_argument("--wait", type=float, default=None,
                    help=f"ink_wait 默认等多少秒（默认 {WAIT_DEFAULT}，最多 {WAIT_MAX}；Antigravity 客户端未指定时默认 {WAIT_AGY}，上限 {WAIT_AGY}）")
    o = ap.parse_args(argv)
    # 地址只留「http://主机:端口」：有人把平板用的带访问码的地址整个填进来时，问号后面的、路径、用户名密码都丢掉——
    # 这个 MCP 服务器走的是不要访问码的 /bridge/*，留着它只会在连不上时被写进日志（2026-11-18 审查后加）。写得不像地址的直接不启动，
    # 报错的话里不带填的那串
    try:
        u = urllib.parse.urlsplit(o.url.strip())
        host, port = u.hostname, u.port
    except ValueError:
        u, host, port = None, None, None
    if u is None or u.scheme not in ("http", "https") or not host:
        ap.exit(2, "inkpad-mcp：--url（或 INKPAD_URL）要写成 http://主机:端口 的样子，比如 http://127.0.0.1:8765\n")
    o.url = f"{u.scheme}://{'[' + host + ']' if ':' in host else host}" + (f":{port}" if port else "")
    o.ai = " ".join(o.ai.split())[:40]
    o.cwd = os.path.abspath(o.cwd or os.getcwd())
    o.label = o.label or Path(o.cwd).name or o.cwd
    raw_wait = o.wait
    if raw_wait is None:
        env_wait = (os.environ.get("INKPAD_WAIT") or "").strip()
        if env_wait:
            try:
                raw_wait = float(env_wait)
            except ValueError:  # 环境变量写错了：照默认的来，不因此起不来
                raw_wait = None
    o.wait_set = raw_wait is not None and raw_wait > 0
    o.wait = max(1.0, min(float(WAIT_MAX), raw_wait if o.wait_set else float(WAIT_DEFAULT)))
    return o


def main(argv=None):
    o = options(argv)
    McpServer(o).serve()


if __name__ == "__main__":
    main()
