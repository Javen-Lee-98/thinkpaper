"""Antigravity 共享的 MCP 服务器。每次按工具调用的元数据认对话。"""
import json
import sys

from tool_text import tools_for

from . import common

SERVER_NAME = "inkpad"
SERVER_VERSION = "0.2.0"
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
AGY_CONV_KEY = "antigravity.google/conversation_id"

CONFIRM_WAITS = (25, 20)
ASK_WAITS = (25, 25, 25, 15)

CONFIRM_LATE = (
    "等了约 45 秒，用户暂时没有回答（确认卡片还留在平板上，回答后会作为一条新消息【草稿纸·确认】自动送进对话）。"
    "先按你的理解继续，并在回复里标明哪处是推测的。"
)
ASK_PENDING = (
    "用户还没答（卡片留在平板上）。这一轮就停在这里等着：不要替用户选，也不要按哪个选项先做下去；"
    "用户答了，答案会作为一条新消息（【草稿纸·回答】）自动送来。"
)
EDIT_PENDING = (
    "用户还没选（卡片留在平板顶上）。这一轮就停在这里等着：不要替用户选，也不要先动这个文件；"
    "用户选了，会作为一条新消息（【草稿纸·回答】）自动送来，到时按消息里说的带上 mode 再调一次 ink_edit。"
)

TOOLS = tools_for("agy")


def resolve_sid(params):
    meta = params.get("_meta")
    if isinstance(meta, dict):
        for key in (AGY_CONV_KEY, "conversation_id", "conversationId"):
            sid = meta.get(key)
            if isinstance(sid, str) and sid.strip():
                return sid
    return ""


def _abs_for_sid(sid: str, raw_path: str) -> str:
    sess = common.ensure_session_cwd(sid)
    return common.resolve_abs_path(sess.get("cwd") or "", raw_path)


def handle_reply(sid: str, args: dict) -> str:
    items = args.get("items")
    if not isinstance(items, list) or not items:
        return "错误：items 不能为空。"

    sess = common.ensure_session_cwd(sid)
    cwd = sess.get("cwd") or ""
    norm_items = []
    for it in items:
        if isinstance(it, dict) and it.get("type") == "figure" and isinstance(it.get("path"), str):
            cp = dict(it)
            cp["path"] = common.resolve_abs_path(cwd, cp["path"])
            norm_items.append(cp)
        else:
            norm_items.append(it)

    payload = {"sid": sid, "items": norm_items}
    sub = args.get("submission")
    if sub:
        payload["submission"] = str(sub)
    if args.get("page") is not None:
        payload["page"] = args["page"]

    ok, data = common.http_json("POST", "/bridge/reply", payload, timeout=15.0)
    if not ok:
        return f"写回草稿纸失败：{data}"
    count = data.get("count", len(norm_items))
    if sub:
        def remember(record):
            if not record.get("current_sub"):
                record["current_sub"] = sub
        common.update_session(sid, remember)
    page = data.get("page", "")
    lines = [f"已写回 {count} 条批注到「{page}」。"]
    if not data.get("tabletOnline"):
        lines.append("提醒：平板现在没打开草稿纸，写回已暂存，打开后会落到纸上。")
    for note in data.get("notes") or []:
        if note:
            lines.append(f"服务提醒：{common.adapt_text(str(note))}")
    return "\n".join(lines)


def handle_show(sid: str, args: dict) -> str:
    raw_path = str(args.get("path") or "").strip()
    if not raw_path:
        return "错误：缺少 path。"
    payload = {"sid": sid, "path": _abs_for_sid(sid, raw_path)}
    if args.get("page") is not None:
        payload["page"] = args["page"]
    if args.get("title"):
        payload["title"] = str(args["title"])
    ok, data = common.http_json("POST", "/bridge/show", payload, timeout=60.0)
    if not ok:
        return f"没推送成：{data}"
    book = data.get("nbTitle") or "推送"
    page_num = int(data.get("page", 0)) + 1
    later = "平板上会弹出提示" if data.get("tabletOnline") else f"平板现在没打开草稿纸，打开后在「{book}」那本里"
    return f"已推到平板：「{data.get('title', '')}」（「{book}」第 {page_num} 页），{later}。用户圈画后会以【草稿纸】消息发回。"


def handle_import(sid: str, args: dict) -> str:
    raw_path = str(args.get("path") or "").strip()
    if not raw_path:
        return "错误：缺少 path。"
    payload = {
        "sid": sid,
        "path": _abs_for_sid(sid, raw_path),
        "as_new": bool(args.get("as_new") is True),
    }
    if args.get("title"):
        payload["title"] = str(args["title"])
    if args.get("replace"):
        payload["replace"] = str(args["replace"])
    ok, data = common.http_json("POST", "/bridge/import", payload, timeout=180.0)
    if not ok:
        return f"没导入成：{data}"
    if isinstance(data.get("updated"), str):
        remind = f"\n{common.adapt_text(str(data['remind']))}" if data.get("remind") else ""
        return (
            f"已原地更新《{data.get('title', '')}》（共 {data.get('pages', '')} 页，手写保留）："
            f"{data['updated']}。平板上改过的页会标出改动处，可对比旧版。{remind}"
        )
    later = "平板上会弹出提示" if data.get("tabletOnline") else "平板现在没打开草稿纸，打开后在左上角本子列表里"
    return f"已导入：《{data.get('title', '')}》，共 {data.get('pages', '')} 页，{later}。"


def handle_snapshot(sid: str) -> str:
    ok, data = common.http_json("POST", "/bridge/snapshot", {"sid": sid, "wait": 15}, timeout=25.0)
    if not ok:
        return f"没取到快照：{data}"
    return common.adapt_text(str(data.get("text") or ""))


def handle_scan(sid: str, args: dict) -> str:
    payload = {"sid": sid, "only_new": bool(args.get("only_new") is True)}
    if args.get("nb"):
        payload["nb"] = str(args["nb"])
    if isinstance(args.get("pages"), list):
        payload["pages"] = [p for p in args["pages"] if isinstance(p, (int, float))]
    if isinstance(args.get("region"), list) and len(args["region"]) == 2:
        payload["region"] = args["region"]
    ok, data = common.http_json("POST", "/bridge/scan", payload, timeout=120.0)
    if not ok:
        return f"没取到整本检测结果：{data}"
    return common.adapt_text(str(data.get("text") or ""))


def handle_confirm(sid: str, args: dict) -> str:
    qs = args.get("questions")
    if not isinstance(qs, list) or not qs:
        return "错误：缺少 questions。"
    payload = {"sid": sid, "questions": qs}
    if args.get("submission"):
        payload["submission"] = str(args["submission"])
    if args.get("page") is not None:
        payload["page"] = args["page"]
    ok, data = common.http_json("POST", "/bridge/confirm", payload, timeout=15.0)
    if not ok:
        return f"没发出确认卡片：{data}"
    cid = str(data.get("id") or "")
    if not data.get("tabletOnline"):
        common.http_json("POST", "/bridge/confirm-wait", {"id": cid, "wait": 0, "last": True}, timeout=6.0)
        return (
            "平板现在没打开草稿纸：确认卡片已经留在那一页，用户打开后回答会作为新消息自动发来。"
            "先按你的理解继续，并在回复里标明哪处是推测的。"
        )
    for k, w in enumerate(CONFIRM_WAITS):
        last = (k == len(CONFIRM_WAITS) - 1)
        wok, wdata = common.http_json("POST", "/bridge/confirm-wait", {"id": cid, "wait": w, "last": last}, timeout=w + 10)
        if not wok:
            return f"没等到确认回答：{wdata}。先按你的理解继续，并在回复里标明哪处是推测的。"
        if isinstance(wdata.get("text"), str):
            return common.adapt_text(wdata["text"])
    return CONFIRM_LATE


def handle_ask(sid: str, args: dict) -> str:
    question = str(args.get("question") or "").strip()
    result = str(args.get("result") or "").strip()
    if bool(question) == bool(result):
        return "错误：question 和 result 必须给一个且只给一个。"
    opts = [str(o).strip() for o in (args.get("options") or []) if isinstance(o, str) and o.strip()]
    if len(opts) > 4:
        return "错误：options 最多 4 个。"
    payload = {"sid": sid}
    if question:
        payload["question"] = question
        payload["options"] = opts
        payload["handwrite"] = args.get("handwrite") is not False
    else:
        payload["result"] = result
    ok, data = common.http_json("POST", "/bridge/ask", payload, timeout=15.0)
    if not ok:
        return f"没发成卡片：{data}"
    if data.get("offline"):
        return "平板现在没打开草稿纸，卡片没发出去：改在对话里问用户。" if question else "平板现在没打开草稿纸，卡片没发出去：把结果直接写在对话里。"
    if result:
        return "结果卡片已经显示在平板顶上，用户看完点「知道了」它就消失；不用等。"
    cid = str(data.get("id") or "")
    for k, w in enumerate(ASK_WAITS):
        last = (k == len(ASK_WAITS) - 1)
        wok, wdata = common.http_json("POST", "/bridge/ask-wait", {"id": cid, "wait": w, "last": last}, timeout=w + 10)
        if not wok:
            if not last:
                aok, adata = common.http_json("POST", "/bridge/ask-wait", {"id": cid, "wait": 0, "last": True}, timeout=6.0)
                if aok and isinstance(adata.get("text"), str):
                    return common.adapt_text(adata["text"])
            return f"没等到回答（{wdata}）。{ASK_PENDING}"
        if isinstance(wdata.get("text"), str):
            return common.adapt_text(wdata["text"])
    return ASK_PENDING


def handle_edit(sid: str, args: dict) -> str:
    raw_path = str(args.get("path") or "").strip()
    if not raw_path:
        return "错误：缺少 path（要改的原文件路径）。"
    mode = args.get("mode")
    if mode not in (None, "", "overwrite", "saveas"):
        return "错误：mode 只能是 overwrite 或 saveas；不确定时不要填。"
    payload = {"sid": sid, "path": _abs_for_sid(sid, raw_path)}
    if mode in ("overwrite", "saveas"):
        payload["mode"] = mode
    ok, data = common.http_json("POST", "/bridge/edit", payload, timeout=20.0)
    if not ok:
        return f"没办成：{data}"
    ask_id = str(data.get("ask") or "")
    if not ask_id:
        return common.adapt_text(str(data.get("text") or ""))
    pending_text = ""
    for k, w in enumerate(ASK_WAITS):
        last = (k == len(ASK_WAITS) - 1)
        wok, wdata = common.http_json("POST", "/bridge/edit-wait", {"id": ask_id, "wait": w, "last": last}, timeout=w + 10)
        if not wok:
            if not last:
                aok, adata = common.http_json("POST", "/bridge/edit-wait", {"id": ask_id, "wait": 0, "last": True}, timeout=6.0)
                if aok and isinstance(adata.get("text"), str):
                    return common.adapt_text(adata["text"])
            return f"没等到用户选择（{wdata}）。{EDIT_PENDING}"
        if isinstance(wdata.get("text"), str):
            if not wdata.get("pending"):
                return common.adapt_text(wdata["text"])
            pending_text = common.adapt_text(wdata["text"])
    return pending_text or EDIT_PENDING


def send(obj: dict):
    line = common.sanitize_text(json.dumps(obj, ensure_ascii=False)) + "\n"
    sys.stdout.buffer.write(line.encode("utf-8"))
    sys.stdout.buffer.flush()


def respond(req_id, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": req_id}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    send(msg)


def handle_request(req: dict):
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return

    if method == "initialize":
        req_ver = params.get("protocolVersion")
        ver = req_ver if req_ver in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        respond(req_id, {
            "protocolVersion": ver,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
        return

    if method in ("ping", "server/discover"):
        respond(req_id, {})
        return

    if method == "tools/list":
        respond(req_id, {"tools": TOOLS})
        return

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        sid = resolve_sid(params)
        if not sid:
            respond(req_id, {"content": [{"type": "text", "text": "认不出这是哪个对话，没有执行"}]})
            return
        handlers = {
            "ink_connect": lambda: common.connect_action(sid, args.get("action") or "connect", args.get("about")),
            "ink_reply": lambda: handle_reply(sid, args),
            "ink_show": lambda: handle_show(sid, args),
            "ink_import": lambda: handle_import(sid, args),
            "ink_snapshot": lambda: handle_snapshot(sid),
            "ink_scan": lambda: handle_scan(sid, args),
            "ink_confirm": lambda: handle_confirm(sid, args),
            "ink_ask": lambda: handle_ask(sid, args),
            "ink_edit": lambda: handle_edit(sid, args),
        }
        fn = handlers.get(name)
        if not fn:
            respond(req_id, error={"code": -32601, "message": f"未知工具：{name}"})
            return
        text = fn()
        respond(req_id, {"content": [{"type": "text", "text": text}]})
        return

    respond(req_id, error={"code": -32601, "message": f"不支持的方法：{method}"})


def main():
    common.append_log("mcp.log", f"MCP 服务器已启动，版本 {SERVER_VERSION}")
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            if not isinstance(req, dict):
                raise ValueError
        except ValueError:
            common.append_log("mcp.log", "收到无法解析的 JSON")
            continue
        try:
            handle_request(req)
        except Exception as e:
            common.append_log("mcp.log", f"处理失败：{type(e).__name__}")
            if req.get("id") is not None:
                respond(req["id"], error={"code": -32603, "message": "草稿纸 MCP 服务器处理失败。"})


if __name__ == "__main__":
    main()
