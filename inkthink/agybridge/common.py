"""桌面桥共用的状态、服务请求和文件登记。未接入的钩子只查文件是否存在。"""
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

AI_NAME = "Gemini"
POLL_WAIT_S = 5
BRIDGE_ALIVE_S = POLL_WAIT_S + 15
DEFAULT_URL = "http://127.0.0.1:8765"
WINDOWS = os.name == "nt"  # /ink 替你启动服务、起不来时怎么说，按这个分（测试里改它，不改 os.name）
_NO_PROXY_OPENER = None
_SETTINGS_STATE = {"path": "", "mtime_ns": None}
_SETTINGS_ENV_MAP = (
    ("url", "INKPAD_URL"),
    ("ai", "INKPAD_AI"),
    ("data", "INKPAD_DATA"),
    ("books", "INKPAD_BOOKS"),
)


def reload_settings_if_changed() -> bool:
    """检查插件 settings.json 是否有更新；变动时热刷新非外部覆盖的环境变量。"""
    raw_path = os.environ.get("INKPAD_AGY_SETTINGS", "").strip()
    if not raw_path:
        return False
    path = Path(raw_path)
    try:
        mtime_ns = path.stat().st_mtime_ns
    except OSError:
        return False
    if _SETTINGS_STATE["path"] == raw_path and _SETTINGS_STATE["mtime_ns"] == mtime_ns:
        return False
    try:
        config = json.loads(path.read_text("utf-8"))
        if not isinstance(config, dict):
            return False
    except (OSError, ValueError):
        return False
    external = {k for k in os.environ.get("INKPAD_AGY_EXTERNAL_KEYS", "").split(",") if k}
    for key, env_key in _SETTINGS_ENV_MAP:
        if env_key in external:
            continue
        if config.get(key):
            os.environ[env_key] = str(config[key])
        else:
            os.environ.pop(env_key, None)
    _SETTINGS_STATE["path"] = raw_path
    _SETTINGS_STATE["mtime_ns"] = mtime_ns
    return True


def _opener():
    """本机请求不走系统代理（Windows 上 urllib 会读注册表代理，可能把 127.0.0.1 转出去）。"""
    global _NO_PROXY_OPENER
    if _NO_PROXY_OPENER is None:
        import urllib.request
        _NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return _NO_PROXY_OPENER


def ai_from_model(model_name: str) -> str:
    """从 Antigravity 钩子报来的 modelName 推断显示在平板上的 AI 名字；认不出返回空串。"""
    low = " ".join(str(model_name or "").split()).lower()
    if not low or low in ("auto", "default"):
        return ""
    if "gemini" in low or "neon" in low:
        return "Gemini"
    if "claude" in low:
        return "Claude"
    if "codex" in low:
        return "Codex"
    if re.search(r"(^|[^a-z])(gpt|o1|o3|o4)([^a-z0-9]|$)", low) or "openai" in low:
        return "GPT"
    return ""


def resolve_ai_name(model_name: str = "", sess: dict | None = None) -> str:
    """确定报给服务的 AI 名字：显式配置（INKPAD_AI）> 当前模型推断 > 会话已有记录 > 默认 Gemini。"""
    override = " ".join(os.environ.get("INKPAD_AI", "").split())[:40]
    if override:
        return override
    inferred = ai_from_model(model_name)
    if inferred:
        return inferred
    if isinstance(sess, dict):
        saved = " ".join(str(sess.get("ai") or "").split())[:40]
        if saved:
            return saved
    return AI_NAME


def state_dir():
    if os.environ.get("INKPAD_AGY_STATE"):
        return Path(os.environ["INKPAD_AGY_STATE"])
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "inkpad-agy"


def offer_enabled():
    return os.environ.get("INKPAD_AGY_OFFER_FILES", "1").lower() not in ("0", "false", "no")


XML_BLOCK_RE = re.compile(r"<([A-Za-z][\w-]*)[^>]*>[\s\S]*?</\1>")
SLASH_CMD_RE = re.compile(r"^\s*/ink(?:\s+(here|off|status|stop))?\s*$", re.IGNORECASE)

# 新文件推送规则（对齐 Claude Code register.tsx）
OFFER_EXT = re.compile(r"\.(png|jpe?g|svg|gif|webp|bmp|tiff?|pdf|pptx?|docx?|odp|odt|rtf|epub|md)$", re.IGNORECASE)
PAGE_EXT = re.compile(r"\.(png|jpe?g|svg|gif|webp|bmp|tiff?|pdf|pptx?|docx?|odp|odt|rtf|epub)$", re.IGNORECASE)
DOC_EXT = re.compile(r"\.(pdf|pptx?|docx?|odp|odt|rtf|epub)$", re.IGNORECASE)
IMAGE_EXT = re.compile(r"\.(png|jpe?g|svg|gif|webp|bmp|tiff?)$", re.IGNORECASE)
TEMP_NAME = re.compile(r"^(~\$|\.~|~WRL)|\.(tmp|crdownload|part)$", re.IGNORECASE)
SKIP_DIR = re.compile(
    r"^(\..*|node_modules|__pycache__|venv|env|site-packages|\$RECYCLE\.BIN|System Volume Information)$",
    re.IGNORECASE,
)
SCAN_DEPTH = 4
SCAN_MAX_DIRS = 400


def sanitize_text(s: str) -> str:
    """清理潜在的 UTF-16 代理字符（surrogates），避免 UTF-8 编码报错。"""
    if not s:
        return ""
    return s.encode("utf-8", "replace").decode("utf-8", "replace")


def atomic_text(path, text):
    from tempfile import mkstemp
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as tmp:
            tmp.write(sanitize_text(text).encode("utf-8"))
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def atomic_write_json(path, data):
    atomic_text(path, json.dumps(data, ensure_ascii=False) + "\n")


@contextmanager
def locked(path):
    """锁住固定的旁文件，数据文件可原子替换。进程退出后系统自动释放锁。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(path.suffix + ".lock").open("a+b") as lock:
        lock.seek(0)
        deadline = time.monotonic() + 1
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("草稿纸状态文件正忙")
                time.sleep(0.01)
        yield


def read_json(path: Path, default=None):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {} if default is None else default


def append_log(filename, line):
    path = state_dir() / filename
    try:
        with locked(path):
            if path.exists() and path.stat().st_size >= 1024 * 1024:
                os.replace(path, path.with_name(filename + ".1"))
            with path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + line + "\n")
    except OSError:
        pass


DEVICE_NAMES = {"NUL", "CON", "PRN", "AUX"} | {f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10)}


def safe_id(raw: str) -> str:
    if re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,127}", raw) and raw.split(".")[0].upper() not in DEVICE_NAMES:
        return raw
    # 编号里偶有路径符号或其他字符，不能一律换成下划线（不同对话会撞名）。
    import hashlib
    return "~" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def session_path(sid: str) -> Path:
    return state_dir() / "sessions" / f"{safe_id(sid)}.json"


def load_session(sid: str) -> dict:
    if not sid:
        return {}
    return read_json(session_path(sid), {})


def sent_path(sid):
    return state_dir() / "sent" / (safe_id(sid) + ".json")


def update_session(sid, change):
    """在同一把锁下读、改、写，可传字段字典或就地修改记录的函数。"""
    path = session_path(sid)
    with locked(path):
        try:
            record = json.loads(path.read_text("utf-8"))
        except (FileNotFoundError, ValueError):  # 读不懂的旧记录当成没有：不能让一个坏文件把这个对话的钩子一直卡住
            record = {}
        if not isinstance(record, dict):
            record = {}
        if callable(change):
            if change(record) is False:
                return record
        else:
            record.update(change)
        record.update(sid=sid, updated_at=time.time())
        atomic_write_json(path, record)
        return record


def forget_session(sid):
    """不再记这个对话（没接上、也不是休眠着等它说话的）：之后它的钩子什么都不写。"""
    path = session_path(sid)
    for p in (path, path.with_suffix(path.suffix + ".lock"), sent_path(sid),
              state_dir() / "files" / f"{safe_id(sid)}.json"):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


def list_sessions() -> list[dict]:
    out = []
    for p in (state_dir() / "sessions").glob("*.json"):
        d = read_json(p)
        if isinstance(d, dict) and d.get("sid"):
            out.append(d)
    out.sort(key=lambda x: x.get("updated_at", 0), reverse=True)
    return out


def load_service_meta() -> dict:
    d = read_json(state_dir() / "service_meta.json", {})
    return d if isinstance(d, dict) else {}


def save_service_meta(submissions_dir: str = "", skip_dirs: list | None = None):
    cur = load_service_meta()
    if submissions_dir:
        cur["submissionsDir"] = submissions_dir
    if isinstance(skip_dirs, list):
        cur["skipDirs"] = [str(x) for x in skip_dirs if isinstance(x, str) and x]
    atomic_write_json(state_dir() / "service_meta.json", cur)


def label_of(cwd: str) -> str:
    if not cwd:
        return ""
    p = cwd.rstrip("\\/")
    return os.path.basename(p) or p


def resolve_abs_path(cwd: str, raw_path: str) -> str:
    """按对话真实项目文件夹（cwd）解析相对路径。"""
    if not raw_path:
        return ""
    p = Path(raw_path).expanduser()
    if p.is_absolute():
        return str(p)
    if cwd:
        return str((Path(cwd) / p).resolve())
    return str(p.resolve())


def is_under(path_str: str, dir_str: str) -> bool:
    """严格判定 path_str 是否位于 dir_str 之下（先 resolve 防止 .. 路径穿越）。"""
    if not path_str or not dir_str:
        return False
    try:
        p = Path(path_str).resolve()
        d = Path(dir_str).resolve()
        return d in p.parents
    except Exception:
        return False


def file_uri_to_path(uri: str) -> str:
    """将 Antigravity 元数据中的 file:/// URI 转为本地文件系统路径。"""
    if not uri:
        return ""
    if not uri.lower().startswith("file://"):
        return uri
    import urllib.parse
    parsed = urllib.parse.urlparse(uri)
    raw = urllib.parse.unquote(parsed.path or "")
    if os.name == "nt" and re.match(r"^/[A-Za-z]:", raw):
        raw = raw[1:]
    return os.path.normpath(raw)


def find_agentapi() -> str:
    """跨平台定位 agentapi：显式覆盖 > Antigravity 注入的可执行文件 > PATH > 默认安装位置。"""
    import shutil
    if os.environ.get("INKPAD_AGENTAPI"):
        return os.environ["INKPAD_AGENTAPI"]
    env_exe = os.environ.get("ANTIGRAVITY_AGENTAPI_EXE", "").strip()
    if env_exe and os.path.isfile(env_exe):
        return env_exe
    found = shutil.which("agentapi")
    if found:
        return found
    bin_dir = Path.home() / ".gemini" / "antigravity" / "bin"
    candidates = (bin_dir / "agentapi.BAT", bin_dir / "agentapi") if os.name == "nt" else (bin_dir / "agentapi",)
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return ""


def get_conversation_state(sid: str, timeout: float = 2.0) -> tuple[bool | None, dict]:
    """经 Antigravity 本机 Language Server 的 ConversationService/GetConversation 查询实时状态。

    返回 (exists, info):
    - exists=True: 对话存在，info 含 run_state、archived、title、summary
    - exists=False: 平台明确返回该对话不存在
    - exists=None: 未提供 LS 地址/令牌或接口暂不可用（调用方回退到本地状态 / agentapi）
    """
    import urllib.error
    import urllib.request
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not sid or not addr or not token:
        return None, {}
    base = addr if addr.lower().startswith(("http://", "https://")) else f"http://{addr}"
    url = base.rstrip("/") + "/product.v1.ConversationService/GetConversation"
    body = json.dumps({"conversationId": sid}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": token,
        },
    )
    try:
        with _opener().open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            data = json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        raw = ""
        try:
            raw = e.read().decode("utf-8", "replace").lower()
        except Exception:
            pass
        if e.code == 404 or any(k in raw for k in ("not_found", "not found", "no such conversation")):
            return False, {}
        return None, {}
    except (OSError, ValueError):
        return None, {}
    if not isinstance(data, dict) or not data.get("id"):
        return None, {}
    state = data.get("state") if isinstance(data.get("state"), dict) else {}
    ann = data.get("annotations") if isinstance(data.get("annotations"), dict) else {}
    return True, {
        "run_state": str(state.get("runState") or ""),
        "archived": bool(ann.get("archived")),
        "title": str(ann.get("title") or ""),
        "summary": str(state.get("summary") or ""),
    }


def fetch_conversation_metadata(sid: str, timeout: float = 8.0) -> tuple[bool | None, dict]:
    """通过 agentapi get-conversation-metadata 查询对话是否存在及其真实工作区。

    返回 (exists, info):
    - exists=True: 对话存在，info 含 cwd、label、started（如有）
    - exists=False: 平台明确返回该对话不存在/已删除
    - exists=None: agentapi 不可用或调用异常（不做误判）
    """
    if not sid:
        return None, {}
    try:
        r = run_agentapi(["get-conversation-metadata", sid], timeout)
    except Exception:
        return None, {}

    combined = f"{r.stdout}\n{r.stderr}".lower()
    if r.returncode != 0:
        if any(k in combined for k in ("not found", "does not exist", "no such conversation", "invalid_argument")):
            return False, {}
        return None, {}

    try:
        data = json.loads(r.stdout)
    except Exception:
        return None, {}

    meta = (((data.get("response") or {}).get("conversationMetadata") or {}).get("metadata") or {})
    if not meta:
        return False, {}

    info = {}
    workspaces = meta.get("workspaces") or []
    uri = ""
    if isinstance(workspaces, list) and workspaces and isinstance(workspaces[0], dict):
        uri = str(workspaces[0].get("workspaceFolderAbsoluteUri") or "")
    if not uri:
        uris = meta.get("workspaceUris") or []
        if isinstance(uris, list) and uris:
            uri = str(uris[0] or "")
    if uri:
        cwd = file_uri_to_path(uri)
        info["cwd"] = cwd
        info["label"] = label_of(cwd)

    created = str(meta.get("createdAt") or "")
    if created:
        try:
            # 截断纳秒到微秒以便 fromisoformat 解析
            iso = re.sub(r"(\.\d{6})\d+", r"\1", created).replace("Z", "+00:00")
            info["started"] = int(datetime.fromisoformat(iso).timestamp() * 1000)
        except Exception:
            pass
    return True, info


def hint_of(text: str) -> str:
    if not text:
        return ""
    plain = XML_BLOCK_RE.sub("", sanitize_text(text)).strip()
    line = (plain.splitlines()[0] if plain else "").strip()
    # 草稿纸自己发的话（【草稿纸…】开头；英文是 [ThinkPaper…] 开头，2026-12-13）不算用户说的
    if not line or line.startswith("/") or line.startswith("<") or line.startswith("【草稿纸") or line.startswith("[ThinkPaper"):
        return ""
    return line[:40]


def parse_slash_command(text: str) -> str | None:
    """如果用户原样输入 /ink [here|off|status|stop]，返回标准化子命令；否则返回 None。"""
    if not text:
        return None
    plain = XML_BLOCK_RE.sub("", sanitize_text(text)).strip()
    m = SLASH_CMD_RE.match(plain)
    if not m:
        return None
    return (m.group(1) or "connect").lower()


def agentapi_command(path):
    base = os.path.basename(path).lower()
    env_exe = os.environ.get("ANTIGRAVITY_AGENTAPI_EXE", "").strip()
    if base in ("language_server.exe", "language_server") or (
        env_exe and not os.environ.get("INKPAD_AGENTAPI")
        and os.path.normcase(os.path.normpath(path)) == os.path.normcase(os.path.normpath(env_exe))
    ):
        return [path, "agentapi"]
    if sys.platform != "win32" or not path.lower().endswith((".bat", ".cmd")):
        return [path]
    try:
        lines = Path(path).read_text("utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return [path]
    command = None
    for line in lines:
        line = line.strip().removeprefix("@").lstrip()
        if not line or re.fullmatch(r"echo\s+off|setlocal(?:\s+(?:enable|disable)(?:extensions|delayedexpansion))*"
                                    r"|endlocal|rem(?:\s.*)?|::.*", line, re.I):
            continue
        # 只展开一行直接调用。遇到变量、重定向或其他命令，仍交给原来的批处理。
        call = re.fullmatch(r'(?:"([^"]+\.exe)"|((?:[A-Za-z]:[\\/]|\\\\)[^"]*?\.exe|[^\s"]+\.exe))'
                            r'((?:\s+(?:"[^"]*"|[^\s"]+))*)\s+%\*', line, re.I)
        if command or not call or any(c in line[:-2] for c in "%!&|<>^") or '\\"' in line:
            return [path]
        fixed = re.findall(r'"([^"]*)"|([^\s"]+)', call[3])
        command = [call[1] or call[2], *(quoted or plain for quoted, plain in fixed)]
    return command or [path]


def run_agentapi(args, timeout):
    command = agentapi_command(find_agentapi() or "agentapi")
    kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}
    return subprocess.run([*command, *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout, **kw)


# adapt_text 的英文改写（2026-12-13）：英文里「用 Read 工具看」的几种说法（use / using / with + Read）换成 read_file。
# 单独的 Read（路径、书名、用户写的字）不动。
_EN_READ = re.compile(r"\b([Uu]se|[Uu]sing|[Ww]ith|[Vv]ia) (the )?Read( tool)?\b(?![/\\\w]|\.\w)")


def text_lang(text, lang=None):
    """一段服务发来的话按哪种语言改写：给了 lang 用它；没给时看开头的标记（[ThinkPaper 是英文、【草稿纸 是中文），
    都没有就用桥存着的 aiLang（ai_lang）。"""
    if lang in AI_LANGS:
        return lang
    head = str(text or "").lstrip()[:12]
    if head.startswith("[ThinkPaper"):
        return "en"
    if head.startswith("【草稿纸"):
        return "zh"
    return ai_lang()


def adapt_text(text, lang=None):
    """Claude Code 的说法换成 Antigravity 的：去掉工具名前缀，「用 Read 看」换成 read_file。lang 见 text_lang；中文的改写一字不动。"""
    text = sanitize_text(text).replace("mcp__inkpad__", "")
    if text_lang(text, lang) == "en":
        text = _EN_READ.sub(lambda m: f"{m[1]} read_file", text)
    return re.sub(r"用 *Read *(?=逐页|看)", "用 read_file ", text)


def load_delivered() -> dict:
    d = read_json(state_dir() / "delivered.json", {})
    return d if isinstance(d, dict) else {}


def mark_delivered(sub_id: str):
    with locked(state_dir() / "delivered.json"):
        d = load_delivered()
        d[sub_id] = time.time()
        if len(d) > 500:
            items = sorted(d.items(), key=lambda kv: kv[1])[-500:]
            d = dict(items)
        atomic_write_json(state_dir() / "delivered.json", d)


def save_protocol(proto, lang=None):
    """lang：这份规矩的语言（服务回话里的 rulesLang）；没给按 adapt_text 的办法认。"""
    atomic_text(state_dir() / "protocol.txt", adapt_text(proto, lang))


def load_protocol():
    try:
        return (state_dir() / "protocol.txt").read_text("utf-8")
    except FileNotFoundError:
        return ""


AI_LANGS = ("zh", "en")


def save_ai_lang(data):
    """服务回话（hello、status）里的 aiLang（AI 读的话此刻用什么语言，2026-12-13）存进桥的状态，照 save_protocol 那样。
    回话里没有、或不是 zh/en 的不动。"""
    lang = data.get("aiLang") if isinstance(data, dict) else None
    if lang in AI_LANGS and lang != ai_lang(None):
        atomic_text(state_dir() / "ai_lang.txt", lang)


def ai_lang(default="zh"):
    """存着的 aiLang（save_ai_lang）；没有就是 default。"""
    try:
        lang = (state_dir() / "ai_lang.txt").read_text("utf-8").strip()
    except OSError:
        return default
    return lang if lang in AI_LANGS else default


def ping_ai_lang(timeout=0.8):
    """还没登记就要定语言时（tools/list）：问服务 /bridge/ping 的 aiLang，等得很短；连不上、没给就是 "zh"。"""
    ok, data = http_json("GET", "/bridge/ping", timeout=timeout)
    lang = data.get("aiLang") if ok and isinstance(data, dict) else None
    return lang if lang in AI_LANGS else "zh"


def inbox_path(sub_id):
    return state_dir() / "inbox" / (safe_id(sub_id) + ".txt")


class Failure(str):
    """http_json 没成时的第二个返回值（2026-12-15「工具回话说清楚」）：文字和以前一样（服务的整句、HTTP 几、或 SERVICE_DOWN），
    别的调用处照旧当字符串用；工具那边（mcp.py 的 failed）另看这几样：
    kind："down" 请求没发出去（连不上，什么都没发生）；"timeout" 发出去了、等了 waited 秒没回话（服务可能还在做、也可能做完了）；
    "odd" 回话断了、不是 JSON、HTTP 报错里没有 error（说不准做到哪一步）；"" 服务回了整句报错。
    unsure：服务的整句带了 "unsure": true。detail：只给日志的原文（异常类名和那段话，截短），不给 AI。"""
    kind = ""
    unsure = False
    waited = 0.0
    detail = ""


def _failure(text, kind="", unsure=False, waited=0.0, detail=""):
    out = Failure(text)
    out.kind, out.unsure, out.waited, out.detail = kind, unsure, waited, str(detail or "")[:300]
    return out


def _timed_out(err) -> bool:
    import socket
    return isinstance(err, (TimeoutError, socket.timeout)) or "timed out" in str(err).lower()


def http_json(method: str, path: str, body=None, timeout: float = 10.0):
    """调用草稿纸服务 /bridge/* 接口。返回 (ok: bool, data_or_error)；没成时第二个是 Failure（见上）。"""
    import http.client
    import urllib.request
    import urllib.error
    url = os.environ.get("INKPAD_URL", DEFAULT_URL).rstrip("/") + path
    # 自带的服务监听 IPv4。用 localhost 连接时，系统也能在 IPv6 回环上没有服务时试 IPv4。
    if url.lower().startswith("http://[::1]"):
        url = url.replace("[::1]", "localhost", 1)
    data_bytes = (
        sanitize_text(json.dumps(body, ensure_ascii=False)).encode("utf-8")
        if body is not None
        else None
    )
    req = urllib.request.Request(url, data=data_bytes, method=method)
    if data_bytes is not None:
        req.add_header("Content-Type", "application/json")
    down = say("SERVICE_DOWN", SERVICE_DOWN)
    try:
        with _opener().open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raw = ""
        try:
            raw = e.read().decode("utf-8", "replace")
            obj = json.loads(raw)
        except Exception:
            obj = None
        msg = obj.get("error") if isinstance(obj, dict) else None
        if isinstance(msg, str) and msg.strip():
            return False, _failure(msg, unsure=obj.get("unsure") is True)
        return False, _failure(f"HTTP {e.code}", "odd", detail=f"HTTP {e.code}：{raw}")
    except urllib.error.URLError:
        # urllib 只把连接、发请求时的错包成 URLError（读回话时的超时、断开原样抛出，在下面）：连不上、被拒、连接超时，都是请求没送到服务
        return False, _failure(down, "down")
    except OSError as e:
        # 读回话时出的错：超时（TimeoutError），或回话中途断了（ConnectionResetError、RemoteDisconnected）
        if _timed_out(e):
            return False, _failure(down, "timeout", waited=timeout, detail=f"{type(e).__name__}: {e}")
        return False, _failure(down, "odd", detail=f"{type(e).__name__}: {e}")
    except http.client.HTTPException as e:  # 回的不像 HTTP（BadStatusLine 等）
        return False, _failure(down, "odd", detail=f"{type(e).__name__}: {e}")
    except ValueError:  # 地址写得不对：请求发不出去
        return False, _failure(down, "down")
    try:
        return True, json.loads(raw) if raw.strip() else {}
    except ValueError:
        return False, _failure(down, "odd", detail="不是 JSON：" + raw)


def remember_rules_lang(sid, data):
    """服务回话里钉住了的规则语言（rulesPinned 为真时的 rulesLang）记进这个对话的记录，下次 hello 带上（2026-12-14）：
    服务重启后内存里没了钉住的，照它钉回去，存着的规矩不跟着平板换。没有记录的对话不建，没变不写。"""
    lang = data.get("rulesLang") if isinstance(data, dict) and data.get("rulesPinned") is True else None
    if lang not in AI_LANGS:
        return

    def put(record):
        if not record or record.get("rulesLang") == lang:
            return False
        record["rulesLang"] = lang

    update_session(sid, put)


def strip_sensitive_status(data: dict) -> dict:
    """剔除访问码、带访问码的地址与二维码，绝不传递或写入文件。"""
    return {k: v for k, v in data.items() if k not in ("url", "stableUrl", "qr", "code")}


def hello_session(sess: dict, timeout=8.0):
    """向草稿纸服务登记会话。绝不泄露敏感返回字段。"""
    sid = sess.get("sid") or ""
    if not sid:
        return False, say("NO_SID", NO_SID)
    payload = {
        "sid": sid,
        "label": sess.get("label") or label_of(sess.get("cwd") or ""),
        "cwd": sess.get("cwd") or "",
        "ai": resolve_ai_name(sess=sess),
    }
    if sess.get("started"):
        payload["started"] = int(sess["started"])
    hint = sess.get("hint") or sess.get("about")
    if hint:
        payload["hint"] = hint
    if sess.get("ink"):
        payload["ink"] = True
    if sess.get("rulesLang") in AI_LANGS:  # 服务上回说钉住了的规则语言：服务重启后照它钉回去（2026-12-14，见 remember_rules_lang）
        payload["rulesLang"] = sess["rulesLang"]
    ok, data = http_json("POST", "/bridge/hello", payload, timeout=timeout)
    if ok and isinstance(data, dict):
        if data.get("protocol"):
            save_protocol(data["protocol"], data.get("rulesLang"))
        save_ai_lang(data)
        remember_rules_lang(sid, data)
        save_service_meta(
            submissions_dir=str(data.get("submissionsDir") or ""),
            skip_dirs=data.get("skipDirs") if isinstance(data.get("skipDirs"), list) else None,
        )
        return True, strip_sensitive_status(data)
    return False, data


def ensure_session_cwd(sid: str, timeout=8.0) -> dict:
    """确保会话记录包含真实 cwd/label（若 Hook 尚未写入则通过 agentapi 元数据补齐）。"""
    sess = load_session(sid)
    if sess.get("cwd"):
        return sess
    exists, info = fetch_conversation_metadata(sid, timeout)
    if exists and info:
        return update_session(sid, info)
    return sess


# ---------- 新文件检测与 /bridge/offer（对齐 register.tsx） ----------

def _files_snapshot_path(sid: str) -> Path:
    return state_dir() / "files" / f"{safe_id(sid)}.json"


def snapshot_offerable_files(cwd: str, skip_dirs: list[str] | None = None) -> dict[str, float]:
    """扫描项目目录下图片/文档的修改时间（毫秒），限制深度与目录数避免卡顿。"""
    if not cwd or not os.path.isdir(cwd):
        return {}
    skips = list(skip_dirs or [])
    out: dict[str, float] = {}
    budget = [SCAN_MAX_DIRS]

    def walk(cur: str, depth: int):
        if budget[0] <= 0:
            return
        if any(Path(cur) == Path(sd) or is_under(cur, sd) for sd in skips):
            return
        budget[0] -= 1
        try:
            with os.scandir(cur) as it:
                entries = list(it)
        except OSError:
            return
        for e in entries:
            try:
                if e.is_file(follow_symlinks=False):
                    if OFFER_EXT.search(e.name) and not TEMP_NAME.search(e.name):
                        st = e.stat(follow_symlinks=False)
                        out[os.path.normpath(e.path)] = round(st.st_mtime * 1000.0, 1)
                elif e.is_dir(follow_symlinks=False):
                    if depth < SCAN_DEPTH and not SKIP_DIR.match(e.name):
                        walk(e.path, depth + 1)
            except OSError:
                continue

    walk(cwd, 0)
    return out


def baseline_files(sid: str, cwd: str):
    """接入时记下现有文件基线，此前已有的不会被当成本轮新建。"""
    if not offer_enabled() or not sid or not cwd:
        return
    p = _files_snapshot_path(sid)
    if p.exists():
        return
    meta = load_service_meta()
    snap = snapshot_offerable_files(cwd, meta.get("skipDirs") or [])
    atomic_write_json(p, {"known": snap, "written": []})


def record_written_file(sid: str, path_str: str):
    """记录本轮 write_file 写过且符合可推扩展名的文件路径。"""
    if not offer_enabled() or not sid or not path_str:
        return
    name = os.path.basename(path_str)
    if not OFFER_EXT.search(name) or TEMP_NAME.search(name):
        return
    p = _files_snapshot_path(sid)
    state = read_json(p, {"known": None, "written": []})
    written = list(state.get("written") or [])
    norm = os.path.normpath(path_str)
    if norm not in written:
        written.append(norm)
        state["written"] = written[-50:]
        atomic_write_json(p, state)


def offer_new_files(sid: str) -> int:
    """轮末对比快照与 written 列表，把本轮新生成的图片/文档报给 /bridge/offer。返回上报数量。"""
    if not offer_enabled() or not sid:
        return 0
    sess = load_session(sid)
    cwd = sess.get("cwd") or ""
    if not cwd or not sess.get("ink"):
        return 0

    meta = load_service_meta()
    skip_dirs = list(meta.get("skipDirs") or [])
    sub_dir = str(meta.get("submissionsDir") or "")

    p = _files_snapshot_path(sid)
    state = read_json(p, {})
    before = state.get("known")
    written = list(state.get("written") or [])

    now = snapshot_offerable_files(cwd, skip_dirs)
    atomic_write_json(p, {"known": now, "written": []})

    if not isinstance(before, dict):
        return 0

    candidates: list[dict] = []
    for path_str, mtime in now.items():
        old = before.get(path_str)
        if old is None or (old != mtime and PAGE_EXT.search(path_str)):
            candidates.append({"path": path_str, "mtimeMs": mtime})

    for path_str in written:
        if path_str not in now and os.path.isfile(path_str):
            try:
                mt = round(os.path.getmtime(path_str) * 1000.0, 1)
            except OSError:
                mt = 0
            candidates.append({"path": path_str, "mtimeMs": mt})

    fresh = [
        f for f in candidates
        if not (sub_dir and is_under(f["path"], sub_dir))
        and not any(is_under(f["path"], sd) for sd in skip_dirs)
    ]
    # 若同一轮生成了 PDF/Word/PPT 文档，跳过同轮图片素材（对齐 register.tsx）
    if any(DOC_EXT.search(f["path"]) for f in fresh):
        fresh = [f for f in fresh if not IMAGE_EXT.search(f["path"])]

    if not fresh:
        return 0
    ok, _ = http_json("POST", "/bridge/offer", {"sid": sid, "files": fresh[:20]}, timeout=4.0)
    return len(fresh[:20]) if ok else 0


CONNECT_HEAD = "已接上草稿纸（{ai}，文件夹「{label}」）。"
TABLET_OPEN = "平板上开着草稿纸页面。"
TABLET_CLOSED = "平板现在没开着草稿纸页面。"
TARGET_HERE = "平板上开着的那本《{nb}》发往这个对话。"
TARGET_LOCAL = "平板上开着的那本设成了只在本地，不发给 AI。"
TARGET_UNSET = "平板上开着的那本还没选发往哪个对话：请用户在平板上点「AI」左边的小钮选这个对话。"
TARGET_OTHER = "平板上开着的那本现在不是发往这个对话：要发到这里，请用户在平板上点「AI」左边的小钮改选。"


BRIDGE_READY = "之后平板上点「AI」交来的页会自己进这个对话，这一轮可以结束，不用等。"
BRIDGE_MISSING = "但后台的桥没有在运行：这个插件要在 Antigravity 桌面程序里用，并且要在设置里启用它的后台进程；现在交来的页进不了这个对话。"
# 状态、/ink 快捷命令回给 AI 的话（2026-12-13 从函数里挪成常量，中文一字不动）
NOT_CONNECTED = "本对话还没接上草稿纸。"
UNKNOWN_LABEL = "未知"
SERVICE_DOWN = "连不上草稿纸服务。"
NO_SID = "缺少 sid"
STOPPED = "草稿纸服务已停止。下次启动后桥会自己连上。"
STOP_DOWN = "草稿纸服务现在连不上。"
OFF_DONE = "已断开并从平板列表撤下。"
OFF_LOCAL = "已在本地断开，服务现在连不上。"
OFF_AGAIN = "再打 /ink 可以接上。"
STATUS_DOWN = "草稿纸服务现在连不上。"
STATUS_JOINED = "本对话已登记接入。"
STATUS_NOT_JOINED = "本对话未接入。"
UNKNOWN_COMMAND = "无法识别这个草稿纸命令。"
STARTED = "草稿纸服务没开，已经启动。"
START_WINDOWS = ("已记下这个对话。请运行草稿纸所在文件夹里 inkthink 文件夹中的 start.bat，"
                 "服务启动后后台的桥会自己连上。")
START_MAC_LINUX = ("已记下这个对话。请在终端里进到草稿纸所在文件夹里的 inkthink 文件夹，运行 .venv/bin/python launch.py；"
                   "服务启动后后台的桥会自己连上。")
HERE_DOWN = "已接上草稿纸，改发时连不上服务。"
HERE_NO_STATUS = "已请求改发，现在查不到平板状态。"

# 桥（common、bridge、hook、mcp 四个文件）给 AI 的话的英文（2026-12-13）：键是那句中文常量的名字（在四个文件里哪一个都行），
# 占位符和中文一样（tests/test_en_agybridge.py 守着）；缺了的退回中文，不报错。按 ai_lang()（桥存着的服务 aiLang）选。
# 和 mcp_server 同名的几句（CONNECT_HEAD、TABLET_*、TARGET_*）和 mcp_server.EN 一字不差（测试守着）。
# 放在这里、不另开文件：tools/deploy.py 的 CHAT_FILES 要列出 MCP 进程导入的每个文件，那个文件不归这一批改。
EN = {
    "CONNECT_HEAD": "ThinkPaper is connected ({ai}, folder \"{label}\").",
    "TABLET_OPEN": "ThinkPaper is open on the tablet.",
    "TABLET_CLOSED": "ThinkPaper is not open on the tablet now.",
    "TARGET_HERE": "The notebook open on the tablet, \"{nb}\", sends to this session.",
    "TARGET_LOCAL": "The notebook open on the tablet is set to Local only and is not sent to AI.",
    "TARGET_UNSET": ("The notebook open on the tablet has no session chosen to send to yet: ask the user to tap "
                     "the small button left of AI on the tablet and choose this session."),
    "TARGET_OTHER": ("The notebook open on the tablet does not send to this session now: to send here, ask the user to tap "
                     "the small button left of AI on the tablet and change the choice."),
    "BRIDGE_READY": ("From now on, pages the user sends by tapping AI on the tablet will arrive in this session "
                     "automatically; you can end this turn; there is no need to wait."),
    "BRIDGE_MISSING": ("But the background bridge is not running: this plugin has to be used in the Antigravity desktop app, "
                       "with its background process turned on in the settings; pages sent now cannot get into this session."),
    "NOT_CONNECTED": "This session is not connected to ThinkPaper yet.",
    "UNKNOWN_LABEL": "unknown",
    "SERVICE_DOWN": "Cannot connect to the ThinkPaper server.",
    "NO_SID": "sid is missing",
    "STOPPED": "The ThinkPaper server has stopped. The bridge will connect automatically the next time it starts.",
    "STOP_DOWN": "Cannot reach the ThinkPaper server now.",
    "OFF_DONE": "Disconnected and removed from the tablet's list.",
    "OFF_LOCAL": "Disconnected locally; the server cannot be reached now.",
    "OFF_AGAIN": "Type /ink again to connect.",
    "STATUS_DOWN": "Cannot reach the ThinkPaper server now.",
    "STATUS_JOINED": "This session is registered as connected.",
    "STATUS_NOT_JOINED": "This session is not connected.",
    "UNKNOWN_COMMAND": "This ThinkPaper command is not recognized.",
    "STARTED": "The ThinkPaper server was not running; it has been started.",
    "START_WINDOWS": ("This session is noted. Please run start.bat in the inkthink folder inside the ThinkPaper folder; "
                      "once the server starts, the background bridge will connect automatically."),
    "START_MAC_LINUX": ("This session is noted. Please go to the inkthink folder inside the ThinkPaper folder in a terminal "
                        "and run .venv/bin/python launch.py; once the server starts, the background bridge will connect by "
                        "itself."),
    "HERE_DOWN": "Connected to ThinkPaper, but the server could not be reached when routing the notebook here.",
    "HERE_NO_STATUS": "Sent a request to route the notebook here; the tablet status cannot be checked now.",
    # bridge.py
    "TRIGGER": ("[ThinkPaper] A new page came from the tablet (submission={sub}). A system message gives this page's details "
                "and the images to look at: first use read_file to look at the images it lists, then use ink_reply "
                "(submission set to {sub}) to write your answer and the readings back on the page, and in the session say "
                "only in half a sentence what you wrote. If you do not see that system message, this page has already been handled "
                "or the user withdrew it: do nothing, just end this turn."),
    # hook.py
    "CLAIM_DOWN": "The ThinkPaper server cannot be reached now; this page will be sent again later. Just end this turn.",
    "CLAIM_GONE": ("The user has withdrawn this page or sent it to another session; there is nothing to do. "
                   "Just end this turn."),
    "FAST_DONE": "[ThinkPaper: command done]\n{result}\nPlease tell the user the status above briefly and end this turn.",
    # mcp.py
    "CONFIRM_LATE": ("Waited about 45 seconds; the user has not answered yet (the confirmation card stays on the tablet; "
                     "once answered, the answer will arrive in the session automatically as a new message "
                     "[ThinkPaper: confirmed]). "
                     "Go on with your own understanding for now, and mark in your reply which parts are guesses."),
    "ASK_PENDING": ("The user has not answered yet (the card stays on the tablet). Stop this turn here and wait: "
                    "do not choose for the user, and do not go ahead with any of the options; once the user answers, "
                    "the answer will arrive automatically as a new message ([ThinkPaper: answer])."),
    "EDIT_PENDING": ("The user has not chosen yet (the card stays at the top of the tablet). Stop this turn here and wait: "
                     "do not choose for the user, and do not touch this file yet; once the user chooses, it will arrive "
                     "automatically as a new message ([ThinkPaper: answer]); then call ink_edit again with mode as that "
                     "message says."),
    "ITEMS_EMPTY": "Error: items must not be empty.",
    "REPLY_FAILED": ("Not written; nothing from this call went onto the page: {error} Fix what went wrong and write again; "
                     "if that does not work, put the answer in the session."),
    "REPLY_UNSURE": "Not sure how far this write-back got: {error}",
    "REPLY_CHECK": ("First use ink_snapshot or ink_scan to see whether it is on the page, and write again only if it is not; "
                    "do not just resend the same call."),
    "REPLY_DONE": "Wrote {count} items back to \"{page}\".",
    "REPLY_OFFLINE": ("Note: ThinkPaper is not open on the tablet now; the write-back is queued and will appear on the page "
                      "once it is opened."),
    "REPLY_NOTE": "Note from the server: {note}",
    "NO_PATH": "Error: path is missing.",
    "SHOW_FAILED": ("Not pushed; no page was added on the tablet: {error} Fix it and push again; if that does not work, "
                    "tell the user in the session."),
    "SHOW_UNSURE": "Not sure how far this push got: {error}",
    "SHOW_CHECK": ("First ask the user whether the page showed up in the pushed notebook on the tablet, and push again only "
                   "if it did not; do not just resend the same call."),
    "PUSH_BOOK": "Pushed",
    "SHOW_LATER": "a notice will pop up on the tablet",
    "SHOW_LATER_OFFLINE": "ThinkPaper is not open on the tablet now; once it is opened, the page is in the notebook \"{book}\"",
    "SHOW_DONE": ("Pushed to the tablet: \"{title}\" (page {no} of \"{book}\"); {later}. After the user marks it up, "
                  "it will come back as a [ThinkPaper] message."),
    "IMPORT_FAILED": ("Not imported; the notebooks on the tablet did not change: {error} Fix it and import again; if that "
                      "does not work, tell the user in the session."),
    "IMPORT_UNSURE": "Not sure how far this import got: {error}",
    "IMPORT_CHECK": ("First ask the user whether the notebook list at the top left of the tablet has this notebook in its new "
                     "version, then decide whether to import again; do not just resend the same call."),
    "IMPORT_UPDATED": ("Updated \"{title}\" in place ({pages} pages; the handwriting is kept): {updated}. "
                       "On the tablet, changed pages show where the changes are, and can be compared with the old "
                       "version.{remind}"),
    "IMPORT_LATER_OFFLINE": "ThinkPaper is not open on the tablet now; once it is opened, it is in the notebook list at the top left",
    "IMPORT_DONE": "Imported: \"{title}\", {pages} pages; {later}.",
    "IMG_TOO_BIG": "too large ({mb:.1f} MB)",
    "IMG_ENOUGH": "enough images are already attached this time",
    "DROPPED_HEAD": "\n\n(The {n} images below are not attached to the result; use read_file to view them by path.)\n",
    "DROPPED_ROW": "- {path}: {why}",
    "FETCH_FAILED": ("Could not get it: {error} You can try again in a moment; if that does not work, tell the user in the "
                     "session that you could not see it."),
    "FETCH_UNSURE": "Could not get it, and not sure how far it got: {error}",
    "FETCH_CHECK": ("Getting pages changes nothing on the page, so you can try again in a moment (ink_scan may already have "
                    "marked the pages as seen, so leave out only_new next time); if that does not work, tell the user in "
                    "the session that you could not see it."),
    "NO_QUESTIONS": "Error: questions is missing.",
    "CONFIRM_FAILED": ("Could not ask; the confirmation card was not sent: {error} You can ask again with a group number as "
                       "anchor, or just ask the user in the session."),
    "CONFIRM_UNSURE": "Not sure whether the confirmation card was sent: {error}",
    "CONFIRM_CHECK": ("First ask the user in the session whether this card showed up on the tablet: if it did, wait for the "
                      "answer on the card; if not, ask again; do not just resend the same call."),
    "CONFIRM_OFFLINE": ("ThinkPaper is not open on the tablet now: the confirmation card stays on that page, and once the user "
                        "opens it, the answer will arrive automatically as a new message. Go on with your own understanding "
                        "for now, and mark in your reply which parts are guesses."),
    "CONFIRM_WAIT_FAILED": ("No confirmation answer came: {error}. Go on with your own understanding for now, "
                            "and mark in your reply which parts are guesses."),
    "ASK_ONE": "Error: give exactly one of question and result.",
    "ASK_TOO_MANY": "Error: options can have at most 4 items.",
    "ASK_FAILED": ("Not sent; the card did not go out: {error} Ask the user in the session instead; if it was a result, "
                   "write it directly in the session."),
    "ASK_UNSURE": "Not sure whether the card was sent: {error}",
    "ASK_CHECK": ("First ask the user in the session whether this card showed up on the tablet: if it did, wait for the answer "
                  "on the card; if not, ask in the session instead; do not just resend the same call."),
    "ASK_OFFLINE": "ThinkPaper is not open on the tablet now, so the card was not sent: ask the user in the session instead.",
    "RESULT_OFFLINE": ("ThinkPaper is not open on the tablet now, so the card was not sent: write the result directly in "
                       "the session."),
    "RESULT_SHOWN": ("The result card is now shown at the top of the tablet; it disappears once the user reads it and taps Got it. "
                     "No need to wait."),
    "CARD_WAIT_FAILED": "No answer came ({error}). {pending}",
    "EDIT_NO_PATH": "Error: path is missing (the path of the original file to change).",
    "EDIT_BAD_MODE": "Error: mode can only be overwrite or saveas; leave it out when unsure.",
    "EDIT_FAILED": ("Not done; the original file was not touched: {error} Do not change this file yet; if you can fix the "
                    "problem, call ink_edit again, otherwise tell the user it was not done."),
    "EDIT_UNSURE": "Not sure how far this got (a backup may already have been made, or a copy saved): {error}",
    "EDIT_CHECK": ("Do not change this file yet, and do not just call ink_edit again the same way; tell the user what "
                   "happened and ask what to do."),
    "EDIT_WAIT_FAILED": "The user's choice did not come ({error}). {pending}",
    "SERVICE_OFF": ("Cannot connect to the ThinkPaper server; it may not be running, so nothing was done this time. "
                    "Ask the user to type /ink in this session to start it, then call again once it is up."),
    "TIMEOUT": ("The ThinkPaper server is running but has not answered after {n} seconds: this call may still be in progress, "
                "or may already be done."),
    "BAD_REPLY": "The reply from the ThinkPaper server was incomplete or unreadable.",
    "WAIT_LOST": ("the connection to the ThinkPaper server was lost; it may have stopped, be restarting, or be too busy "
                  "to answer"),
    "NO_SESSION": "Cannot tell which session this is; nothing was done",
    "MCP_FAILED": "The ThinkPaper MCP server failed to handle this.",
    "UNKNOWN_TOOL": "Unknown tool: {name}",
    "UNKNOWN_METHOD": "Unsupported method: {method}",
}


# 数量是 1 时的英文（2026-12-14，同 mcp_server.EN_ONE）：键是 EN 里带数量的那几条，占位符不多于 EN 那条；say_n 用。
EN_ONE = {
    "REPLY_DONE": "Wrote {count} item back to \"{page}\".",
    "IMPORT_UPDATED": ("Updated \"{title}\" in place ({pages} page; the handwriting is kept): {updated}. "
                       "On the tablet, changed pages show where the changes are, and can be compared with the old "
                       "version.{remind}"),
    "IMPORT_DONE": "Imported: \"{title}\", {pages} page; {later}.",
    "DROPPED_HEAD": "\n\n(The image below is not attached to the result; use read_file to view it by path.)\n",
}


def say_n(name, zh, n, lang=None):
    """带数量 n 的一句：英文、n 是 1 时取 EN_ONE[name]（单数），别的同 say。"""
    if (lang if lang in AI_LANGS else ai_lang()) == "en" and name in EN_ONE:
        try:
            if not isinstance(n, bool) and int(n) == 1:
                return EN_ONE[name]
        except (TypeError, ValueError):
            pass
    return say(name, zh, lang)


def say(name, zh, lang=None):
    """一句给 AI 的话：zh 是那句中文（调用处的常量），name 是它的名字。语言是 "en"（没给 lang 就按 ai_lang()）时取 EN[name]，
    EN 里没有就退回中文，不报错。"""
    if (lang if lang in AI_LANGS else ai_lang()) != "en":
        return zh
    return EN.get(name, zh)


def joined(parts, lang=None):
    """几句接成一段：中文直接接（和原来一样）；英文句子之间隔一个空格。"""
    parts = [p for p in parts if p]
    if (lang if lang in AI_LANGS else ai_lang()) != "en":
        return "".join(parts)
    out = ""
    for p in parts:
        out = p if not out else (out + p if out[-1].isspace() or p[0].isspace() else out + " " + p)
    return out


def progress(sid, sub, stage):
    return http_json("POST", "/bridge/progress", {"sid": sid, "id": sub, "stage": stage}, timeout=3)


def ack(sid, sub):
    return http_json("POST", "/bridge/ack", {"sid": sid, "id": sub}, timeout=3)


def format_status(sess, data):
    lang = ai_lang()
    if sess.get("ink"):
        label = label_of(sess.get("cwd", "")) or sess.get("label") or say("UNKNOWN_LABEL", UNKNOWN_LABEL, lang)
        parts = [say("CONNECT_HEAD", CONNECT_HEAD, lang).format(ai=resolve_ai_name(sess=sess), label=label)]
    else:
        parts = [say("NOT_CONNECTED", NOT_CONNECTED, lang)]
    if data.get("tabletOnline"):
        parts.append(say("TABLET_OPEN", TABLET_OPEN, lang))
        if data.get("isTarget"):
            parts.append(say("TARGET_HERE", TARGET_HERE, lang).format(nb=data.get("targetNb", "")))
        elif data.get("targetLocal"):
            parts.append(say("TARGET_LOCAL", TARGET_LOCAL, lang))
        elif data.get("targetUnset"):
            parts.append(say("TARGET_UNSET", TARGET_UNSET, lang))
        else:
            parts.append(say("TARGET_OTHER", TARGET_OTHER, lang))
    else:
        parts.append(say("TABLET_CLOSED", TABLET_CLOSED, lang))
    if sess.get("ink"):
        alive = read_json(state_dir() / "bridge.alive", 0)
        running = isinstance(alive, (int, float)) and 0 <= time.time() - alive <= BRIDGE_ALIVE_S
        parts.append(say("BRIDGE_READY", BRIDGE_READY, lang) if running else say("BRIDGE_MISSING", BRIDGE_MISSING, lang))
    return joined(parts, lang)


def local_service_port():
    try:
        url = urlsplit(os.environ.get("INKPAD_URL", DEFAULT_URL))
        if url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost", "::1"):
            return 80 if url.port is None else url.port
    except ValueError:
        pass
    return None


def start_local_service(port, timeout):
    root = Path(__file__).resolve().parents[1]
    python = (root / ".venv" / "Scripts" / "python.exe") if WINDOWS else (root / ".venv" / "bin" / "python")
    cmd = [str(python) if python.is_file() else sys.executable, str(root / "launch.py"), "--port", str(port)]
    if os.environ.get("INKPAD_DATA"):
        cmd.extend(["--data", os.environ["INKPAD_DATA"]])
    if os.environ.get("INKPAD_BOOKS"):
        cmd.extend(["--books", os.environ["INKPAD_BOOKS"]])
    # /ink 是用户主动启动，不带 --auto。launch.py 会等服务应答，server.py 启动时清掉停用标记。
    try:
        result = subprocess.run(cmd, cwd=root,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=timeout)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def connect_action(sid, action="connect", about=None):
    from urllib.parse import quote
    if action == "stop":
        ok, _ = http_json("POST", "/bridge/stop", {}, timeout=6)
        return say("STOPPED", STOPPED) if ok else say("STOP_DOWN", STOP_DOWN)
    if action == "off":
        def disconnect(record):
            sent_path(sid).unlink(missing_ok=True)
            record.update(ink=False, sleeping=False, busy=False, current_sub="")

        update_session(sid, disconnect)
        ok, _ = http_json("POST", "/bridge/bye", {"sid": sid}, timeout=4)
        return joined([say("OFF_DONE", OFF_DONE) if ok else say("OFF_LOCAL", OFF_LOCAL), say("OFF_AGAIN", OFF_AGAIN)])
    status_path = "/bridge/status?sid=" + quote(sid, safe="")
    if action == "status":
        sess = load_session(sid)  # 只查不记：没接上的对话查一下状态，不为它建记录
        ok, data = http_json("GET", status_path, timeout=4)
        if ok:
            save_ai_lang(data)
            return format_status(sess, data)
        return joined([say("STATUS_DOWN", STATUS_DOWN),
                       say("STATUS_JOINED", STATUS_JOINED) if sess.get("ink") else say("STATUS_NOT_JOINED", STATUS_NOT_JOINED)])
    if action not in ("connect", "here"):
        return say("UNKNOWN_COMMAND", UNKNOWN_COMMAND)
    port = local_service_port()
    # 快捷命令的钩子最多等 12 秒。本机登记、启动、重连和改发共用这段时间。
    deadline = time.monotonic() + 10.5

    def remaining(limit):
        return min(limit, max(0.01, deadline - time.monotonic())) if port else limit

    existing = ensure_session_cwd(sid, timeout=3.5 if port else 8)
    fields = dict(ink=True, sleeping=False, ai=resolve_ai_name(sess=existing), last_active_at=time.time())
    if isinstance(about, str) and (about := " ".join(about.split())[:40]):
        fields["about"] = about
    sess = update_session(sid, fields)
    ok, data = hello_session(sess, timeout=remaining(2 if port else 8))
    prefix = ""
    if not ok and port and start_local_service(port, remaining(9)):
        ok, data = hello_session(sess, timeout=remaining(2))
        prefix = say("STARTED", STARTED)
    if not ok:
        if WINDOWS:
            return say("START_WINDOWS", START_WINDOWS)
        return say("START_MAC_LINUX", START_MAC_LINUX)
    if action == "here":
        ok, _ = http_json("POST", "/bridge/claim", {"sid": sid}, timeout=remaining(4))
        if not ok:
            return joined([prefix, say("HERE_DOWN", HERE_DOWN)])
        ok, data = http_json("GET", status_path, timeout=remaining(4))
        if not ok:
            return joined([prefix, say("HERE_NO_STATUS", HERE_NO_STATUS)])
    baseline_files(sid, sess.get("cwd", ""))
    return joined([prefix, format_status(sess, data)])
