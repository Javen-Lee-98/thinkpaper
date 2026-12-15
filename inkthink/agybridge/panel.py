"""Antigravity 侧边栏原生控制面板（Sidecar Web UI，仅标准库，仅监听 127.0.0.1）。

与 Antigravity 的 sidecar_sdk 协议对齐：
- 监听环境变量 ANTIGRAVITY_SIDECAR_WEB_PORT 指定的本机回环端口；
- 非静态页接口（/api/state、/api/action）校验 ANTIGRAVITY_SIDECAR_UI_TOKEN（x-sidecar-token 或 ?token=）；
  Antigravity 没给令牌时面板不起、接口一律 401（官方 SDK 这时放行，这里不放：状态里有带访问码的配对地址，按钮能停服务）；
- 前端自动适配宿主注入的 __ANTIGRAVITY_SIDECAR_CONFIG__、URL 查询参数与 theme-change CSS 变量；
- 配对地址默认折叠，避免共享屏幕时误露访问码；绝不把访问码或二维码写进日志。
"""
import json
import os
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

from . import common

PANEL_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>草稿纸 ThinkPaper</title>
<style>
:root {
  --bg: var(--vscode-sideBar-background, #faf8f5);
  --surface: var(--vscode-editor-background, #ffffff);
  --fg: var(--vscode-foreground, #2b2723);
  --muted: var(--vscode-descriptionForeground, #6e675f);
  --border: var(--vscode-panel-border, #e6e0d8);
  --accent: #2563eb;
  --accent-fg: #ffffff;
  --ok: #1f7a4c;
  --warn-bg: #f3efe9;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 16px;
  font: 14px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
  color: var(--fg);
  background: var(--bg);
}
h1 { font-size: 16px; font-weight: 600; margin: 0 0 12px; display: flex; align-items: center; gap: 8px; }
.badge {
  display: inline-flex; align-items: center; gap: 6px;
  font-size: 12px; font-weight: 500; padding: 2px 8px; border-radius: 999px;
  background: var(--warn-bg); color: var(--muted);
}
.badge.online { color: var(--ok); }
.dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 14px;
  margin-bottom: 12px;
}
.row { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; padding: 4px 0; }
.label { font-size: 12px; color: var(--muted); flex-shrink: 0; }
.val { font-size: 14px; font-weight: 500; text-align: right; word-break: break-word; }
.actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 12px; }
button {
  appearance: none;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--fg);
  font: 14px/1.2 inherit;
  padding: 9px 10px;
  border-radius: 8px;
  cursor: pointer;
}
button:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
button.primary { background: var(--accent); border-color: var(--accent); color: var(--accent-fg); }
button.primary:hover:not(:disabled) { opacity: 0.92; color: var(--accent-fg); }
button:disabled { opacity: 0.45; cursor: not-allowed; }
.msg {
  font-size: 12px; color: var(--muted); background: var(--warn-bg);
  border-radius: 8px; padding: 8px 10px; margin-top: 10px; display: none;
}
.msg.show { display: block; }
.qr-wrap { text-align: center; padding: 8px 0 4px; }
.qr-box {
  display: inline-block; background: #ffffff; padding: 10px;
  border-radius: 8px; border: 1px solid var(--border);
}
.qr-box svg { display: block; width: 176px; height: 176px; }
.url-area { margin-top: 10px; text-align: left; }
.url-code {
  display: block; font-family: ui-monospace, Consolas, monospace; font-size: 12px;
  background: var(--warn-bg); padding: 8px; border-radius: 6px;
  word-break: break-all; user-select: all; margin-top: 6px;
}
.link-btn {
  border: none; background: transparent; color: var(--accent);
  padding: 2px 0; font-size: 12px; cursor: pointer;
}
.muted { font-size: 12px; color: var(--muted); }
.hidden { display: none; }
</style>
</head>
<body>
<h1>
  <span>草稿纸 ThinkPaper</span>
  <span id="svcBadge" class="badge"><span class="dot"></span><span id="svcText">检查中…</span></span>
</h1>

<div class="card">
  <div class="row"><span class="label">当前对话</span><span id="convVal" class="val">—</span></div>
  <div class="row"><span class="label">平板状态</span><span id="tabVal" class="val">—</span></div>
  <div class="row"><span class="label">发往本子</span><span id="nbVal" class="val">—</span></div>
  <div class="row"><span class="label">排队待送</span><span id="qVal" class="val">0</span></div>

  <div class="actions">
    <button id="btnConnect" class="primary" onclick="doAction('connect')">接上当前对话</button>
    <button id="btnHere" onclick="doAction('here')">这本改发到这里</button>
    <button id="btnOff" onclick="doAction('off')">断开当前对话</button>
    <button id="btnSvc" onclick="toggleService()">停止服务</button>
  </div>
  <div id="feedback" class="msg"></div>
</div>

<div id="qrCard" class="card hidden">
  <div class="row"><span class="label">平板扫码配对</span><span id="sessVal" class="muted"></span></div>
  <div class="qr-wrap">
    <div id="qrBox" class="qr-box"></div>
    <div class="url-area">
      <button id="toggleUrlBtn" class="link-btn" onclick="toggleUrl()">显示配对地址（含访问码，录屏时请勿展开）</button>
      <div id="urlPanel" class="hidden">
        <code id="urlCode" class="url-code"></code>
        <code id="stableCode" class="url-code hidden"></code>
      </div>
    </div>
  </div>
</div>

<p class="muted">提示：也可以随时在对话框里说「接上草稿纸」或输入 <code>/ink</code>。</p>

<script>
const cfg = (function () {
  const injected = typeof window.__ANTIGRAVITY_SIDECAR_CONFIG__ === 'object' && window.__ANTIGRAVITY_SIDECAR_CONFIG__
    ? window.__ANTIGRAVITY_SIDECAR_CONFIG__ : null;
  const rawSearch = typeof window.__ANTIGRAVITY_SIDECAR_SEARCH__ === 'string' && window.__ANTIGRAVITY_SIDECAR_SEARCH__
    ? window.__ANTIGRAVITY_SIDECAR_SEARCH__ : (window.location.search || '');
  const params = new URLSearchParams(rawSearch.startsWith('?') ? rawSearch : ('?' + rawSearch));
  return {
    token: (injected && typeof injected.token === 'string' ? injected.token : null) || params.get('token') || '',
    sid: (injected && typeof injected.conversationId === 'string' ? injected.conversationId : null)
      || params.get('conversationId') || params.get('sid') || '',
  };
})();

window.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'theme-change' && event.data.payload && event.data.payload.cssVariables) {
    for (const [k, v] of Object.entries(event.data.payload.cssVariables)) {
      document.documentElement.style.setProperty(k, v);
    }
  }
});

let lastState = null;
let showUrl = false;
let stopArmed = false;
let stopTimer = null;

function disarmStop() {
  stopArmed = false;
  if (stopTimer) { clearTimeout(stopTimer); stopTimer = null; }
  const btn = document.getElementById('btnSvc');
  if (btn && lastState) btn.textContent = lastState.serviceOnline ? '停止服务' : '启动服务';
}

function headers(extra) {
  const h = Object.assign({}, extra || {});
  if (cfg.token) h['x-sidecar-token'] = cfg.token;
  return h;
}

function showMsg(text) {
  const el = document.getElementById('feedback');
  if (!text) { el.classList.remove('show'); return; }
  el.textContent = text;
  el.classList.add('show');
}

function toggleUrl() {
  showUrl = !showUrl;
  document.getElementById('urlPanel').classList.toggle('hidden', !showUrl);
  document.getElementById('toggleUrlBtn').textContent = showUrl
    ? '隐藏配对地址' : '显示配对地址（含访问码，录屏时请勿展开）';
}

function render(s) {
  lastState = s;
  const badge = document.getElementById('svcBadge');
  badge.classList.toggle('online', Boolean(s.serviceOnline));
  document.getElementById('svcText').textContent = s.serviceOnline ? '服务运行中' : '服务未启动';

  const hasSid = Boolean(s.sid);
  document.getElementById('convVal').textContent = !hasSid
    ? '未检测到对话'
    : (s.connected ? ('已接上（' + (s.ai || 'Gemini') + ' · ' + (s.label || '当前项目') + '）') : '尚未接上');
  document.getElementById('tabVal').textContent = !s.serviceOnline
    ? '—' : (s.tabletOnline ? '平板在线' : '平板未打开');

  let nb = '—';
  if (s.serviceOnline && s.tabletOnline) {
    if (s.targetLocal) nb = '只在本地（不发给 AI）';
    else if (s.isTarget) nb = '《' + (s.targetNb || '当前本子') + '》→ 本对话';
    else if (s.targetUnset) nb = '尚未选发往哪个对话';
    else nb = '发往其他对话';
  }
  document.getElementById('nbVal').textContent = nb;
  document.getElementById('qVal').textContent = String(s.queued || 0) + ' 页';

  document.getElementById('btnConnect').disabled = !hasSid;
  document.getElementById('btnHere').disabled = !hasSid;
  document.getElementById('btnOff').disabled = !hasSid || !s.connected;
  if (!s.serviceOnline) disarmStop();
  document.getElementById('btnSvc').textContent = s.serviceOnline ? (stopArmed ? '确认停止？' : '停止服务') : '启动服务';

  const qrCard = document.getElementById('qrCard');
  if (s.serviceOnline && s.qr) {
    qrCard.classList.remove('hidden');
    document.getElementById('qrBox').innerHTML = s.qr;
    document.getElementById('sessVal').textContent = '已连 ' + (s.sessions || 0) + ' 个对话';
    document.getElementById('urlCode').textContent = s.url || '';
    const stableEl = document.getElementById('stableCode');
    if (s.stableUrl) {
      stableEl.textContent = '固定地址：' + s.stableUrl;
      stableEl.classList.remove('hidden');
    } else {
      stableEl.classList.add('hidden');
    }
  } else {
    qrCard.classList.add('hidden');
  }
}

async function refresh() {
  try {
    const q = new URLSearchParams();
    if (cfg.sid) q.set('sid', cfg.sid);
    if (cfg.token) q.set('token', cfg.token);
    const r = await fetch('/api/state?' + q.toString(), { headers: headers() });
    if (!r.ok) return;
    render(await r.json());
  } catch (_) {}
}

async function doAction(action) {
  showMsg('正在执行…');
  try {
    const r = await fetch('/api/action', {
      method: 'POST',
      headers: headers({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ sid: cfg.sid, action }),
    });
    const d = await r.json();
    showMsg(d.message || d.error || '已完成');
  } catch (e) {
    showMsg('操作失败：连不上后台桥');
  }
  refresh();
}

function toggleService() {
  if (lastState && lastState.serviceOnline) {
    if (!stopArmed) {
      stopArmed = true;
      document.getElementById('btnSvc').textContent = '确认停止？';
      showMsg('再次点击「确认停止？」将停止草稿纸服务（5 秒内有效）。');
      stopTimer = setTimeout(() => { disarmStop(); showMsg(''); }, 5000);
      return;
    }
    disarmStop();
    doAction('stop');
  } else {
    disarmStop();
    doAction('start');
  }
}

refresh();
setInterval(refresh, 3000);
</script>
</body>
</html>
"""


def build_state(sidecar, sid: str) -> dict:
    """汇总当前对话与草稿纸服务的实时状态，供本机 Antigravity 侧边栏展示。"""
    common.reload_settings_if_changed()
    sid = (sid or "").strip()
    sess = common.load_session(sid) if sid else {}
    if sid and not sess.get("cwd"):
        sess = common.ensure_session_cwd(sid, timeout=2.5)
    status_path = "/bridge/status" + ("?sid=" + quote(sid, safe="") if sid else "")
    ok, data = common.http_json("GET", status_path, timeout=3.0)
    if ok:
        common.save_ai_lang(data)  # AI 读的话此刻用什么语言（2026-12-13）：存进桥的状态，common.ai_lang() 读
    queued = len((getattr(sidecar, "queues", None) or {}).get(sid, {})) if sid else 0
    if not ok or not isinstance(data, dict):
        return {
            "serviceOnline": False,
            "sid": sid,
            "connected": bool(sess.get("ink")),
            "ai": common.resolve_ai_name(sess=sess),
            "label": common.label_of(sess.get("cwd", "")) or sess.get("label") or "",
            "tabletOnline": False,
            "isTarget": False,
            "targetLocal": False,
            "targetUnset": False,
            "targetNb": "",
            "sessions": 0,
            "queued": queued,
            "qr": "",
            "url": "",
            "stableUrl": "",
        }
    local = bool(data.get("targetLocal"))
    return {
        "serviceOnline": True,
        "sid": sid,
        "connected": bool(sess.get("ink")),
        "ai": common.resolve_ai_name(sess=sess),
        "label": common.label_of(sess.get("cwd", "")) or sess.get("label") or "",
        "tabletOnline": bool(data.get("tabletOnline")),
        "isTarget": bool(data.get("isTarget")) and not local,
        "targetLocal": local,
        "targetUnset": bool(data.get("targetUnset")) and not local,
        "targetNb": "" if local else str(data.get("targetNb") or ""),
        "sessions": int(data.get("sessions") or 0),
        "queued": queued,
        "qr": str(data.get("qr") or ""),
        "url": str(data.get("url") or ""),
        "stableUrl": str(data.get("stableUrl") or ""),
    }


def run_panel_action(sid: str, action: str) -> tuple[bool, str]:
    """执行面板按钮动作：connect / here / off / stop / start。"""
    common.reload_settings_if_changed()
    action = (action or "").strip().lower()
    if action == "start":
        port = common.local_service_port()
        if not port:
            return False, "当前配置的不是本机地址，请手动启动草稿纸服务。"
        if common.start_local_service(port, 10.0):
            return True, "草稿纸服务已启动。"
        return False, "未能自动启动草稿纸服务，请手动运行 start.bat 或 launch.py。"
    if action == "stop":
        # 和「启动」一样只管本机：插件设置里的地址指到别的机器时，不替人停那边的服务
        if not common.local_service_port():
            return False, "当前配置的不是本机地址，面板不停别处的草稿纸服务。"
        return True, common.connect_action(sid or "", "stop")
    if action in ("connect", "here", "off"):
        if not sid:
            return False, "未检测到当前对话编号，请先在对话里打开本面板或直接输入 /ink。"
        return True, common.connect_action(sid, action)
    return False, "无法识别这个操作。"


class _ReuseServer(ThreadingHTTPServer):
    # Windows 上的 SO_REUSEADDR 会让第二个进程绑上同一个端口，旧面板挂着旧对象接着答话；只在别的系统上开（热重载时端口还在 TIME_WAIT）
    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def handle_error(self, request, client_address):
        # 没接住的异常（比如对方写到一半断开）不把整段 Traceback 打到 stderr，只记类名
        common.append_log("bridge.log", f"侧边栏面板处理请求出错：{sys.exc_info()[0].__name__}")


class PanelServer:
    """在后台线程里挂载侧边栏 Web UI（仅 127.0.0.1），热重载或退出时干净释放端口。"""

    def __init__(self, sidecar, port: int, token: str = "", host: str = "127.0.0.1"):
        self.sidecar = sidecar
        self.port = int(port)
        self.token = str(token or "")
        self.host = host
        self._server = None
        self._thread = None

    def _valid_token(self, headers, query) -> bool:
        if not self.token:
            return False
        provided = str(headers.get("x-sidecar-token") or (query.get("token") or [""])[0])
        # compare_digest 遇到非 ASCII 的字符串会抛错：这样的令牌本来就不对
        return bool(provided) and provided.isascii() and secrets.compare_digest(provided, self.token)

    def start(self):
        panel = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                pass  # 绝不把带 token/sid 的请求路径打到 stderr

            def _send(self, code, body, ctype):
                raw = body.encode("utf-8") if isinstance(body, str) else body
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)

            def _fail(self, what, exc):
                common.append_log("bridge.log", f"侧边栏面板{what}出错：{type(exc).__name__}")
                self._send(500, json.dumps({"error": "面板出错了，请稍后再试或在对话里输入 /ink status。"},
                                           ensure_ascii=False), "application/json")

            def do_GET(self):
                u = urlparse(self.path)
                q = parse_qs(u.query)
                if u.path in ("/", "/index.html"):
                    self._send(200, PANEL_HTML, "text/html; charset=utf-8")
                    return
                if u.path == "/api/state":
                    if not panel._valid_token(self.headers, q):
                        self._send(401, json.dumps({"error": "unauthorized"}), "application/json")
                        return
                    sid = (q.get("sid") or q.get("conversationId") or [os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "")])[0]
                    try:
                        state = build_state(panel.sidecar, sid)
                    except Exception as exc:  # 只记异常的类名，原文可能带路径
                        self._fail("查状态", exc)
                        return
                    self._send(200, json.dumps(state, ensure_ascii=False), "application/json")
                    return
                self._send(404, "Not found", "text/plain; charset=utf-8")

            def do_POST(self):
                u = urlparse(self.path)
                q = parse_qs(u.query)
                if not panel._valid_token(self.headers, q):
                    self._send(401, json.dumps({"error": "unauthorized"}), "application/json")
                    return
                if u.path != "/api/action":
                    self._send(404, json.dumps({"error": "not found"}), "application/json")
                    return
                try:
                    n = min(int(self.headers.get("Content-Length") or 0), 65536)
                    raw = self.rfile.read(n).decode("utf-8", "replace") if n > 0 else "{}"
                    payload = json.loads(raw) if raw.strip() else {}
                except (ValueError, OSError):
                    payload = None
                if not isinstance(payload, dict):
                    self._send(400, json.dumps({"error": "bad json"}), "application/json")
                    return
                sid = str(payload.get("sid") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or "")
                action = str(payload.get("action") or "")
                try:
                    ok, msg = run_panel_action(sid, action)
                except Exception as exc:  # 只记异常的类名，原文可能带路径
                    self._fail("执行面板操作", exc)
                    return
                self._send(200 if ok else 400, json.dumps({"ok": ok, "message": msg}, ensure_ascii=False),
                           "application/json")

        self._server = _ReuseServer((self.host, self.port), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        srv = self._server
        self._server = None
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass


def maybe_start_panel(sidecar) -> PanelServer | None:
    """当 Antigravity 注入 ANTIGRAVITY_SIDECAR_WEB_PORT 时启动侧边栏面板。"""
    raw = os.environ.get("ANTIGRAVITY_SIDECAR_WEB_PORT", "").strip()
    if not raw:
        return None
    try:
        port = int(raw)
        if port <= 0 or port > 65535:
            return None
        token = os.environ.get("ANTIGRAVITY_SIDECAR_UI_TOKEN", "").strip()
        if not token:
            common.append_log("bridge.log", "侧边栏面板未启动：Antigravity 没给面板令牌")
            return None
        return PanelServer(sidecar, port, token=token).start()
    except (ValueError, OSError) as exc:
        common.append_log("bridge.log", f"侧边栏面板未启动：{type(exc).__name__}")
        return None
