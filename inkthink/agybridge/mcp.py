"""Antigravity 共享的 MCP 小程序。每次按工具调用的元数据认对话。"""
import json
import sys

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

TOOLS = [
    {
        "name": "ink_connect",
        "description": (
            "用户打 /ink 或说「接上草稿纸」「看草稿纸」时调它，接上这个对话并报告平板现状；接上时填 about。"
            "action 支持：connect（接入并保活，默认）、here（把平板当前本子改发到本对话）、"
            "off（断开并从平板列表撤下）、status（只查状态）、stop（停止服务）。瞬时返回，不阻塞等待。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["connect", "here", "off", "status", "stop"],
                    "description": "动作类型，默认 connect",
                },
                "about": {
                    "type": "string",
                    "description": ("一句话说这个对话在做什么，二十个字以内，例如『整理第三章的证明』。"
                                    "显示在用户平板的对话列表里，帮用户认出这个对话。不要写用户的隐私、密钥、路径。"),
                },
            },
        },
    },
    {
        "name": "ink_reply",
        "description": (
            "把回答和批注写回 ThinkPaper 草稿纸（蓝色手写体）。"
            "回答红笔问题：短的（约 40 字以内）用 note，长的用 write（anchor 填红笔编号，q 填问题原文）；"
            "每次回都要把红笔那几组和回应到的那几组的读法各交一条 read（anchor 填组号，text 照手写原样转写）。"
            "回某次投递时务必带上 submission 编号。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "submission": {
                    "type": "string",
                    "description": "【草稿纸】消息里给的 submission 编号；省略则写到平板当前打开那一页",
                },
                "page": {
                    "type": "number",
                    "description": "【草稿纸·整本】消息里的页码（从 1 起）；单页投递不用填",
                },
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {
                                "type": "string",
                                "enum": [
                                    "write", "note", "question", "underline", "circle", "arrow",
                                    "read", "suggest", "tick", "cross", "strike", "insert",
                                    "wavy", "highlight", "brace", "number", "label", "node",
                                    "link", "group", "sketch", "figure", "formula", "result",
                                ],
                            },
                            "text": {"type": "string"},
                            "q": {"type": "string"},
                            "card": {"type": "number"},
                            "place": {
                                "type": "string",
                                "enum": ["right", "below", "left", "above"],
                            },
                            "fold": {"type": "boolean"},
                            "anchor": {"type": "string"},
                            "from": {"type": "string"},
                            "to": {"type": "string"},
                            "anchors": {"type": "array", "items": {"type": "string"}},
                            "links": {"type": "array", "items": {"type": "string"}},
                            "ok": {"type": "boolean"},
                            "tex": {"type": "string"},
                            "nodes": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "id": {"type": "string"},
                                        "text": {"type": "string"},
                                        "shape": {"type": "string", "enum": ["box", "round"]},
                                    },
                                    "required": ["text"],
                                },
                            },
                            "edges": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "from": {"type": "string"},
                                        "to": {"type": "string"},
                                        "text": {"type": "string"},
                                        "dash": {"type": "boolean"},
                                    },
                                    "required": ["from", "to"],
                                },
                            },
                            "groups": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "nodes": {"type": "array", "items": {"type": "string"}},
                                        "text": {"type": "string"},
                                    },
                                    "required": ["nodes"],
                                },
                            },
                            "dir": {"type": "string", "enum": ["LR", "TB"]},
                            "w": {"type": "number"},
                            "h": {"type": "number"},
                            "shapes": {
                                "type": "array",
                                "description": "旧式 sketch 的图形，结构图优先用 nodes 和 edges。",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "type": {"type": "string", "enum": ["line", "curve", "rect", "ellipse", "text", "axes"]},
                                        "pts": {"type": "array", "items": {
                                            "type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}},
                                        "x": {"type": "number"},
                                        "y": {"type": "number"},
                                        "w": {"type": "number"},
                                        "h": {"type": "number"},
                                        "cx": {"type": "number"},
                                        "cy": {"type": "number"},
                                        "rx": {"type": "number"},
                                        "ry": {"type": "number"},
                                        "text": {"type": "string"},
                                        "size": {"type": "number"},
                                        "xlabel": {"type": "string"},
                                        "ylabel": {"type": "string"},
                                        "arrow": {"type": "string", "enum": ["end", "start", "both"]},
                                        "dash": {"type": "boolean"},
                                    },
                                    "required": ["type"],
                                },
                            },
                            "path": {"type": "string"},
                            "box": {"type": "array", "items": {"type": "number"}},
                        },
                        "required": ["type"],
                    },
                },
            },
            "required": ["items"],
        },
    },
    {
        "name": "ink_show",
        "description": (
            "把一个文件推到平板草稿纸上成为一页，让用户在上面手写、圈画后发回本对话。"
            "支持图片（png/jpg/svg）、PDF、Word、PPT（用 page 选页）以及文本/代码文件（page 表示第几段 70 行）。"
            "相对路径按本对话的项目目录解析。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径（相对路径按当前项目目录解析）"},
                "page": {"type": "number", "description": "PDF/Word/PPT 页码（从 1 起），或文本文件的第几段 70 行"},
                "title": {"type": "string", "description": "在平板上显示的标题"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "ink_import",
        "description": (
            "把一整份文档导入平板草稿纸成为可翻页手写的本子（PDF/PPTX/DOCX/EPUB/图片/Markdown/纯文本）。"
            "同一个文件再次导入会原地更新并保留手写；修改已导入文档前请先调 ink_edit。"
            "相对路径按本对话的项目目录解析。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径（相对路径按当前项目目录解析）"},
                "title": {"type": "string", "description": "在平板上显示的本子名，默认用文件名"},
                "replace": {"type": "string", "description": "替换草稿纸里已有的哪一本（本子名）"},
                "as_new": {"type": "boolean", "description": "即使导入过，也另建一本"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "ink_snapshot",
        "description": (
            "抓取平板草稿纸当前打开那一页的快照（图片路径与书写过程），返回后用 read_file 查看。"
            "需要平板当前开着草稿纸页面。"
        ),
        "inputSchema": {
            "type": "object",
        },
    },
    {
        "name": "ink_scan",
        "description": (
            "检测草稿纸上一整本里写过字的每一页，渲染成图并返回各页路径与书写过程，之后用 read_file 逐页查看。"
            "不需要平板当前打开。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "nb": {"type": "string", "description": "本子名或 id（scratch / book:...），省略则检测当前本子"},
                "pages": {
                    "type": "array",
                    "items": {"type": "number"},
                    "description": "只看这些页（从 1 起）；省略则为所有写过字的页",
                },
                "only_new": {"type": "boolean", "description": "只要上次看过之后有新笔迹的页"},
                "region": {
                    "type": "array",
                    "items": {"type": "number"},
                    "description": "配合单独一页：只截页面坐标 [y0, y1] 这一段并放大",
                },
            },
        },
    },
    {
        "name": "ink_confirm",
        "description": (
            "图里清晰可辨时直接以图为准。只有图里本身读不准、又关系到意思的字迹（字、符号、下标、数字），才在平板上弹确认卡片（附截图与候选）。"
            "平板在线时最多等约 45 秒；超时或平板离线时卡片留在平板上，后续回答会作为新消息自动送来。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "submission": {"type": "string", "description": "【草稿纸】消息里的 submission 编号"},
                "page": {"type": "number", "description": "整本检测消息里的页码（从 1 起）"},
                "questions": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 6,
                    "items": {
                        "type": "object",
                        "properties": {
                            "anchor": {"type": "string", "description": "笔迹组号，如 g3"},
                            "box": {
                                "type": "array",
                                "items": {"type": "number"},
                                "description": "无编号时：像素框 [x0, y0, x1, y1]",
                            },
                            "guess": {"type": "string", "description": "你的读法"},
                            "options": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "其他候选读法",
                            },
                            "question": {"type": "string", "description": "想问的话"},
                        },
                    },
                },
            },
            "required": ["questions"],
        },
    },
    {
        "name": "ink_ask",
        "description": (
            "在平板草稿纸顶栏发一张问话卡片（question，0–4 个短选项/可手写）或结果卡片（result，纸上放不下的结果）。"
            "question 和 result 只给一个。平板离线时不发卡片、立刻返回提示改在对话里沟通。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "要用户回答的一句话（与 result 二选一）"},
                "options": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 4,
                    "description": "0–4 个短选项",
                },
                "handwrite": {"type": "boolean", "description": "是否允许手写回答，默认 true"},
                "result": {"type": "string", "description": "纸上放不下的结果卡片内容（与 question 二选一）"},
            },
        },
    },
    {
        "name": "ink_edit",
        "description": (
            "改电脑上已导入草稿纸的原文档之前先调它。"
            "不带 mode 时在平板顶栏问「覆盖原文件，还是另存一份？」并最多等约 90 秒；"
            "带 mode（overwrite / saveas）则直接备份或另存并返回应修改的文件路径。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "要改的原文件路径（相对路径按当前项目目录解析）"},
                "mode": {
                    "type": "string",
                    "enum": ["overwrite", "saveas"],
                    "description": "用户已明确选择时填 overwrite 或 saveas；未明确时不填",
                },
            },
            "required": ["path"],
        },
    },
]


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
    common.append_log("mcp.log", f"小程序已启动，版本 {SERVER_VERSION}")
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
                respond(req["id"], error={"code": -32603, "message": "草稿纸小程序处理失败。"})


if __name__ == "__main__":
    main()
