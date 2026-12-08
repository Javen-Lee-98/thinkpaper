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
    """跨平台定位 agentapi（Windows 为 agentapi.BAT，Unix 为 agentapi）。"""
    import shutil
    if os.environ.get("INKPAD_AGENTAPI"):
        return os.environ["INKPAD_AGENTAPI"]
    found = shutil.which("agentapi")
    if found:
        return found
    bin_dir = Path.home() / ".gemini" / "antigravity" / "bin"
    candidates = (bin_dir / "agentapi.BAT", bin_dir / "agentapi") if os.name == "nt" else (bin_dir / "agentapi",)
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return ""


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
    if not line or line.startswith("/") or line.startswith("<") or line.startswith("【草稿纸"):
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
    return subprocess.run([*command, *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)


def adapt_text(text):
    text = sanitize_text(text).replace("mcp__inkpad__", "")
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


def save_protocol(proto):
    atomic_text(state_dir() / "protocol.txt", adapt_text(proto))


def load_protocol():
    try:
        return (state_dir() / "protocol.txt").read_text("utf-8")
    except FileNotFoundError:
        return ""


def inbox_path(sub_id):
    return state_dir() / "inbox" / (safe_id(sub_id) + ".txt")


def http_json(method: str, path: str, body=None, timeout: float = 10.0):
    """调用草稿纸服务 /bridge/* 接口。返回 (ok: bool, data_or_error)。"""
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
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return True, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        raw = ""
        try:
            raw = e.read().decode("utf-8", "replace")
            obj = json.loads(raw)
            msg = obj.get("error") or f"HTTP {e.code}"
        except Exception:
            msg = f"HTTP {e.code}"
        return False, msg
    except (OSError, ValueError):
        return False, "连不上草稿纸服务。"


def strip_sensitive_status(data: dict) -> dict:
    """剔除访问码、带访问码的地址与二维码，绝不传递或写入文件。"""
    return {k: v for k, v in data.items() if k not in ("url", "stableUrl", "qr", "code")}


def hello_session(sess: dict, timeout=8.0):
    """向草稿纸服务登记会话。绝不泄露敏感返回字段。"""
    sid = sess.get("sid") or ""
    if not sid:
        return False, "缺少 sid"
    payload = {
        "sid": sid,
        "label": sess.get("label") or label_of(sess.get("cwd") or ""),
        "cwd": sess.get("cwd") or "",
        "ai": sess.get("ai") or AI_NAME,
    }
    if sess.get("started"):
        payload["started"] = int(sess["started"])
    hint = sess.get("hint") or sess.get("about")
    if hint:
        payload["hint"] = hint
    if sess.get("ink"):
        payload["ink"] = True
    ok, data = http_json("POST", "/bridge/hello", payload, timeout=timeout)
    if ok and isinstance(data, dict):
        if data.get("protocol"):
            save_protocol(data["protocol"])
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


def progress(sid, sub, stage):
    return http_json("POST", "/bridge/progress", {"sid": sid, "id": sub, "stage": stage}, timeout=3)


def ack(sid, sub):
    return http_json("POST", "/bridge/ack", {"sid": sid, "id": sub}, timeout=3)


def format_status(sess, data):
    if sess.get("ink"):
        label = label_of(sess.get("cwd", "")) or sess.get("label") or "未知"
        text = CONNECT_HEAD.format(ai=AI_NAME, label=label)
    else:
        text = "本对话还没接上草稿纸。"
    if data.get("tabletOnline"):
        text += TABLET_OPEN
        if data.get("isTarget"):
            text += TARGET_HERE.format(nb=data.get("targetNb", ""))
        elif data.get("targetLocal"):
            text += TARGET_LOCAL
        elif data.get("targetUnset"):
            text += TARGET_UNSET
        else:
            text += TARGET_OTHER
    else:
        text += TABLET_CLOSED
    if sess.get("ink"):
        alive = read_json(state_dir() / "bridge.alive", 0)
        running = isinstance(alive, (int, float)) and 0 <= time.time() - alive <= BRIDGE_ALIVE_S
        text += BRIDGE_READY if running else BRIDGE_MISSING
    return text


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
    # /ink 是用户主动启动，不带 --auto。launch.py 会等服务应答，server.py 启动时清掉停用标记。
    try:
        result = subprocess.run([str(python) if python.is_file() else sys.executable,
                                 str(root / "launch.py"), "--port", str(port)], cwd=root,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=timeout)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def connect_action(sid, action="connect", about=None):
    from urllib.parse import quote
    if action == "stop":
        ok, _ = http_json("POST", "/bridge/stop", {}, timeout=6)
        return "草稿纸服务已停止。下次启动后桥会自己连上。" if ok else "草稿纸服务现在连不上。"
    if action == "off":
        def disconnect(record):
            sent_path(sid).unlink(missing_ok=True)
            record.update(ink=False, sleeping=False, busy=False, current_sub="")

        update_session(sid, disconnect)
        ok, _ = http_json("POST", "/bridge/bye", {"sid": sid}, timeout=4)
        return ("已断开并从平板列表撤下。" if ok else "已在本地断开，服务现在连不上。") + "再打 /ink 可以接上。"
    status_path = "/bridge/status?sid=" + quote(sid, safe="")
    if action == "status":
        sess = load_session(sid)  # 只查不记：没接上的对话查一下状态，不为它建记录
        ok, data = http_json("GET", status_path, timeout=4)
        if ok:
            return format_status(sess, data)
        return "草稿纸服务现在连不上。" + ("本对话已登记接入。" if sess.get("ink") else "本对话未接入。")
    if action not in ("connect", "here"):
        return "无法识别这个草稿纸命令。"
    port = local_service_port()
    # 快捷命令的钩子最多等 12 秒。本机登记、启动、重连和改发共用这段时间。
    deadline = time.monotonic() + 10.5

    def remaining(limit):
        return min(limit, max(0.01, deadline - time.monotonic())) if port else limit

    ensure_session_cwd(sid, timeout=3.5 if port else 8)
    fields = dict(ink=True, sleeping=False, ai=AI_NAME, last_active_at=time.time())
    if isinstance(about, str) and (about := " ".join(about.split())[:40]):
        fields["about"] = about
    sess = update_session(sid, fields)
    ok, data = hello_session(sess, timeout=remaining(2 if port else 8))
    prefix = ""
    if not ok and port and start_local_service(port, remaining(9)):
        ok, data = hello_session(sess, timeout=remaining(2))
        prefix = "草稿纸服务没开，已经启动。"
    if not ok:
        if WINDOWS:
            return ("已记下这个对话。请运行草稿纸所在文件夹里 inkthink 文件夹中的 start.bat，"
                    "服务启动后后台的桥会自己连上。")
        return ("已记下这个对话。请在终端里进到草稿纸所在文件夹里的 inkthink 文件夹，运行 .venv/bin/python launch.py；"
                "服务启动后后台的桥会自己连上。")
    if action == "here":
        ok, _ = http_json("POST", "/bridge/claim", {"sid": sid}, timeout=remaining(4))
        if not ok:
            return prefix + "已接上草稿纸，改发时连不上服务。"
        ok, data = http_json("GET", status_path, timeout=remaining(4))
        if not ok:
            return prefix + "已请求改发，现在查不到平板状态。"
    baseline_files(sid, sess.get("cwd", ""))
    return prefix + format_status(sess, data)
