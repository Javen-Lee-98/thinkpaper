"""Antigravity 共享的 MCP 服务器。每次按工具调用的元数据认对话。"""
import base64
import json
import os
import re
import sys
from pathlib import Path

from tool_text import tools_for

from . import common

IMG_MAX = 5 * 1024 * 1024      # 单张图超过 5 MB 不直接附带（保留路径供 read_file 读取）
IMG_TOTAL = 15 * 1024 * 1024   # 单次工具结果附图总大小上限 15 MB
IMG_COUNT = 12                 # 单次工具结果最多附 12 张图
IMG_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}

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

# 工具结果里的固定的话（2026-12-13 从函数里挪成常量，中文一字不动；英文在 common.EN，按桥存着的 aiLang 选）
ITEMS_EMPTY = "错误：items 不能为空。"
# 工具没办成时的话（2026-12-15「工具回话说清楚」；和 mcp_server.py、插件 register.tsx 同一个意思、同样的字，
# tests/test_tool_feedback_clients.py 守着）。X_FAILED：服务回了整句报错、没带 unsure（服务保证这次什么都没动）；
# X_UNSURE + X_CHECK：带了 unsure，或回话断了、看不懂；超时：TIMEOUT + X_CHECK；连不上：SERVICE_OFF。见 failed()。
REPLY_FAILED = "没写成，这次的东西都没写到纸上：{error}改好出错的地方再写一次；写不成就把回答写在对话里。"
REPLY_UNSURE = "这次写回做到哪一步说不准：{error}"
REPLY_CHECK = "先用 ink_snapshot 或 ink_scan 看纸上写上了没有，确认没写上再写，别原样重发。"
REPLY_DONE = "已写回 {count} 条批注到「{page}」。"
REPLY_OFFLINE = "提醒：平板现在没打开草稿纸，写回已暂存，打开后会落到纸上。"
REPLY_NOTE = "服务提醒：{note}"
NO_PATH = "错误：缺少 path。"
SHOW_FAILED = "没推送成，平板上没有多出这一页：{error}改好再推一次；推不成就在对话里告诉用户。"
SHOW_UNSURE = "这次推送做到哪一步说不准：{error}"
SHOW_CHECK = "先问用户平板上推送的那本里有没有多出这一页，没有再推，别原样重发。"
PUSH_BOOK = "推送"
SHOW_LATER = "平板上会弹出提示"
SHOW_LATER_OFFLINE = "平板现在没打开草稿纸，打开后在「{book}」那本里"
SHOW_DONE = "已推到平板：「{title}」（「{book}」第 {no} 页），{later}。用户圈画后会以【草稿纸】消息发回。"
IMPORT_FAILED = "没导入成，平板上的本子没有变：{error}改好再导入一次；导入不成就在对话里告诉用户。"
IMPORT_UNSURE = "这次导入做到哪一步说不准：{error}"
IMPORT_CHECK = "先问用户平板左上角的本子列表里有没有这本、是不是新的版本，再决定要不要重新导入，别原样重发。"
IMPORT_UPDATED = ("已原地更新《{title}》（共 {pages} 页，手写保留）："
                  "{updated}。平板上改过的页会标出改动处，可对比旧版。{remind}")
IMPORT_LATER_OFFLINE = "平板现在没打开草稿纸，打开后在左上角本子列表里"
IMPORT_DONE = "已导入：《{title}》，共 {pages} 页，{later}。"
IMG_TOO_BIG = "太大（{mb:.1f} MB）"
IMG_ENOUGH = "这次附的图已经够多"
DROPPED_HEAD = "\n\n（以下 {n} 张图未直接附在结果里，可用 read_file 按路径查看。）\n"
DROPPED_ROW = "- {path}：{why}"
FETCH_FAILED = "没取到：{error}可以过一会儿再取一次；取不到就在对话里告诉用户没看到。"
FETCH_UNSURE = "没取到，这次做到哪一步说不准：{error}"
# 整本检测做完时把页记成看过了（server.py App.scan 末尾的 mark_seen）：回话丢了再带 only_new 取，会把这些页漏掉
FETCH_CHECK = "取页不改纸上的东西，可以过一会儿再取一次（整本检测这次可能已经把页记成看过了，再取时别带 only_new）；取不到就在对话里告诉用户没看到。"
NO_QUESTIONS = "错误：缺少 questions。"
CONFIRM_FAILED = "没问成，确认卡片没有发出去：{error}可以改用笔迹编号 anchor 再问，或者直接在对话里问用户。"
CONFIRM_UNSURE = "确认卡片发没发出去说不准：{error}"
CONFIRM_CHECK = "先在对话里问用户平板上有没有出现这张卡片：出现了就等他在卡片上答，没出现再问，别原样重发。"
CONFIRM_OFFLINE = ("平板现在没打开草稿纸：确认卡片已经留在那一页，用户打开后回答会作为新消息自动发来。"
                   "先按你的理解继续，并在回复里标明哪处是推测的。")
CONFIRM_WAIT_FAILED = "没等到确认回答：{error}。先按你的理解继续，并在回复里标明哪处是推测的。"
ASK_ONE = "错误：question 和 result 必须给一个且只给一个。"
ASK_TOO_MANY = "错误：options 最多 4 个。"
ASK_FAILED = "没发成，卡片没有发出去：{error}改在对话里问用户；要给的是结果，就直接写在对话里。"
ASK_UNSURE = "卡片发没发出去说不准：{error}"
ASK_CHECK = "先在对话里问用户平板上有没有出现这张卡片：出现了就等他在卡片上答，没出现再改在对话里问，别原样重发。"
ASK_OFFLINE = "平板现在没打开草稿纸，卡片没发出去：改在对话里问用户。"
RESULT_OFFLINE = "平板现在没打开草稿纸，卡片没发出去：把结果直接写在对话里。"
RESULT_SHOWN = "结果卡片已经显示在平板顶上，用户看完点「知道了」它就消失；不用等。"
CARD_WAIT_FAILED = "没等到回答（{error}）。{pending}"
EDIT_NO_PATH = "错误：缺少 path（要改的原文件路径）。"
EDIT_BAD_MODE = "错误：mode 只能是 overwrite 或 saveas；不确定时不要填。"
EDIT_FAILED = "没办成，原文件没动：{error}先别改这个文件；能改正的改了再调一次 ink_edit，不然告诉用户没办成。"
EDIT_UNSURE = "这次做到哪一步说不准（可能已经留了底，或另存了一份）：{error}"
EDIT_CHECK = "先别改这个文件，也别原样再调一次 ink_edit；把这件事告诉用户，问他怎么办。"
EDIT_WAIT_FAILED = "没等到用户选择（{error}）。{pending}"
# 没拿到服务的整句时（common.Failure 的 kind）：连不上（请求没发出去）、超时（发出去了、没等到回话）、回话断了或看不懂；
# 等卡片回答的那几次没成（WAIT_LOST 填进上面 *_WAIT_FAILED 的 {error}，句末不带标点）
SERVICE_OFF = "连不上草稿纸服务，它可能没有在运行：这次什么都没办成。请用户在这个对话里输入 /ink 启动它，启动以后再调一次。"
TIMEOUT = "草稿纸服务在运行，但等了 {n} 秒还没回话：这次可能还在做，也可能已经做完了。"
BAD_REPLY = "草稿纸服务的回话不完整或看不懂。"
WAIT_LOST = "和草稿纸服务的连接断了，它可能停了、正在重启，或者太忙没回话"
NO_SESSION = "认不出这是哪个对话，没有执行"
MCP_FAILED = "草稿纸 MCP 服务器处理失败。"
UNKNOWN_TOOL = "未知工具：{name}"
UNKNOWN_METHOD = "不支持的方法：{method}"


def say(name, lang=None):
    """按名字取本文件里一句给 AI 的话（英文在 common.EN，没有就退回中文）。"""
    return common.say(name, globals()[name], lang)


def say_n(name, n, lang=None):
    """带数量 n 的一句（英文按它分单复数，见 common.say_n）。"""
    return common.say_n(name, globals()[name], n, lang)


def http(method, path, body, timeout):
    """common.http_json；没成时只有客户端自己看到的原文（异常、回话）记进 mcp.log，不给 AI（2026-12-15）。"""
    ok, data = common.http_json(method, path, body, timeout=timeout)
    if not ok and getattr(data, "detail", ""):
        common.append_log("mcp.log", f"{path} 没成（{getattr(data, 'kind', '')}）：{data.detail}")
    return ok, data


def full_stop(text, lang):
    """服务的那句报错句末没有标点时补一个（中文「。」、英文「.」），后面好接下一步（同 mcp_server.full_stop）。"""
    t = str(text or "").rstrip()
    return t if not t or t[-1] in "。！？.!?" else t + ("." if lang == "en" else "。")


def failed(data, tool):
    """这次没办成时给 AI 的那句（tool：REPLY、SHOW、IMPORT、FETCH、CONFIRM、ASK、EDIT；同 mcp_server.Tools.failed）。
    data 是 common.http_json 没成时的第二个返回值（common.Failure；测试里也可能是普通字符串，当服务的整句）。"""
    lang = common.ai_lang()
    kind = getattr(data, "kind", "")
    if kind == "down":
        return say("SERVICE_OFF", lang)
    if kind == "timeout":
        n = max(1, int(round(getattr(data, "waited", 0) or 0)))
        return common.joined([say("TIMEOUT", lang).format(n=n), say(tool + "_CHECK", lang)], lang)
    if kind == "odd" or getattr(data, "unsure", False):
        why = say("BAD_REPLY", lang) if kind == "odd" else full_stop(data, lang)
        return common.joined([say(tool + "_UNSURE", lang).format(error=why), say(tool + "_CHECK", lang)], lang)
    return say(tool + "_FAILED", lang).format(error=full_stop(data, lang))


def wait_failed(data):
    """等卡片回答的那几次没成：服务的整句照给（去掉句末的标点，那几句壳子自己接「。」）；连不上、超时、回话不对的只说连接断了（不给原文）。"""
    if getattr(data, "kind", ""):
        return say("WAIT_LOST")
    t = str(data or "").rstrip()
    return t[:-1] if t and t[-1] in "。！？.!?" else t

TOOLS = tools_for("agy")
_tools_en = None


def tools(lang="zh"):
    """tools/list 回的工具清单（2026-12-13）：中文是模块加载时算好的 TOOLS，英文读 tool_text.en.ts（第一次用到时算）。
    语言按服务 /bridge/ping 的 aiLang（这时还不知道是哪个对话）；清单发出去以后再改语言也改不到它。"""
    global _tools_en
    if lang != "en":
        return TOOLS
    if _tools_en is None:
        _tools_en = tools_for("agy", "en")
    return _tools_en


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
        return say("ITEMS_EMPTY")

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

    ok, data = http("POST", "/bridge/reply", payload, timeout=15.0)
    if not ok:
        return failed(data, "REPLY")
    count = data.get("count", len(norm_items))
    if sub:
        def remember(record):
            if not record.get("current_sub"):
                record["current_sub"] = sub
        common.update_session(sid, remember)
    page = data.get("page", "")
    lines = [say_n("REPLY_DONE", count).format(count=count, page=page)]
    if not data.get("tabletOnline"):
        lines.append(say("REPLY_OFFLINE"))
    for note in data.get("notes") or []:
        if note:
            lines.append(say("REPLY_NOTE").format(note=common.adapt_text(str(note))))
    return "\n".join(lines)


def handle_show(sid: str, args: dict) -> str:
    raw_path = str(args.get("path") or "").strip()
    if not raw_path:
        return say("NO_PATH")
    payload = {"sid": sid, "path": _abs_for_sid(sid, raw_path)}
    if args.get("page") is not None:
        payload["page"] = args["page"]
    if args.get("title"):
        payload["title"] = str(args["title"])
    ok, data = http("POST", "/bridge/show", payload, timeout=60.0)
    if not ok:
        return failed(data, "SHOW")
    book = data.get("nbTitle") or say("PUSH_BOOK")
    page_num = int(data.get("page", 0)) + 1
    later = say("SHOW_LATER") if data.get("tabletOnline") else say("SHOW_LATER_OFFLINE").format(book=book)
    return say("SHOW_DONE").format(title=data.get('title', ''), book=book, no=page_num, later=later)


def handle_import(sid: str, args: dict) -> str:
    raw_path = str(args.get("path") or "").strip()
    if not raw_path:
        return say("NO_PATH")
    payload = {
        "sid": sid,
        "path": _abs_for_sid(sid, raw_path),
        "as_new": bool(args.get("as_new") is True),
    }
    if args.get("title"):
        payload["title"] = str(args["title"])
    if args.get("replace"):
        payload["replace"] = str(args["replace"])
    ok, data = http("POST", "/bridge/import", payload, timeout=180.0)
    if not ok:
        return failed(data, "IMPORT")
    if isinstance(data.get("updated"), str):
        remind = f"\n{common.adapt_text(str(data['remind']))}" if data.get("remind") else ""
        return say_n("IMPORT_UPDATED", data.get('pages')).format(title=data.get('title', ''), pages=data.get('pages', ''),
                                            updated=data['updated'], remind=remind)
    later = say("SHOW_LATER") if data.get("tabletOnline") else say("IMPORT_LATER_OFFLINE")
    return say_n("IMPORT_DONE", data.get('pages')).format(title=data.get('title', ''), pages=data.get('pages', ''), later=later)


def attach_images(text: str, subdir: str, lang=None):
    """提取消息里位于草稿纸投递目录（submissionsDir）中的 png/jpg，转为 MCP image 内容块。"""
    if not text or not subdir:
        return [], []
    flags = re.IGNORECASE if os.name == "nt" else 0
    pat = re.compile(
        re.escape(subdir.rstrip("\\/")) + r"[\\/][^\s（）()「」【】：，。；;、\"'<>|*?]+?\.(?:png|jpe?g)(?![A-Za-z0-9_])",
        flags,
    )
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
        if not os.path.normcase(real).startswith(root) or not os.path.isfile(real):
            continue
        size = os.path.getsize(real)
        if size > IMG_MAX:
            dropped.append((p, say("IMG_TOO_BIG", lang).format(mb=size / 1048576)))
            continue
        if len(out) >= IMG_COUNT or total + size > IMG_TOTAL:
            dropped.append((p, say("IMG_ENOUGH", lang)))
            continue
        try:
            raw = Path(real).read_bytes()
        except OSError:
            continue
        total += len(raw)
        out.append({
            "type": "image",
            "data": base64.b64encode(raw).decode("ascii"),
            "mimeType": IMG_TYPES.get(os.path.splitext(real)[1].lower(), "image/png"),
        })
    return out, dropped


def _with_images(text: str) -> list[dict]:
    subdir = str(common.load_service_meta().get("submissionsDir") or "")
    lang = common.text_lang(text)  # 和这段消息同一种语言
    imgs, dropped = attach_images(text, subdir, lang)
    if dropped:
        rows = "\n".join(say("DROPPED_ROW", lang).format(path=p, why=why) for p, why in dropped)
        text += say_n("DROPPED_HEAD", len(dropped), lang).format(n=len(dropped)) + rows
    return [{"type": "text", "text": text}, *imgs]


def handle_snapshot(sid: str) -> list[dict]:
    ok, data = http("POST", "/bridge/snapshot", {"sid": sid, "wait": 15}, timeout=25.0)
    if not ok:
        return [{"type": "text", "text": failed(data, "FETCH")}]
    return _with_images(common.adapt_text(str(data.get("text") or "")))


def handle_scan(sid: str, args: dict) -> list[dict]:
    payload = {"sid": sid, "only_new": bool(args.get("only_new") is True)}
    if args.get("nb"):
        payload["nb"] = str(args["nb"])
    if isinstance(args.get("pages"), list):
        payload["pages"] = [p for p in args["pages"] if isinstance(p, (int, float))]
    if isinstance(args.get("region"), list) and len(args["region"]) == 2:
        payload["region"] = args["region"]
    ok, data = http("POST", "/bridge/scan", payload, timeout=120.0)
    if not ok:
        return [{"type": "text", "text": failed(data, "FETCH")}]
    return _with_images(common.adapt_text(str(data.get("text") or "")))


def handle_confirm(sid: str, args: dict) -> str:
    qs = args.get("questions")
    if not isinstance(qs, list) or not qs:
        return say("NO_QUESTIONS")
    payload = {"sid": sid, "questions": qs}
    if args.get("submission"):
        payload["submission"] = str(args["submission"])
    if args.get("page") is not None:
        payload["page"] = args["page"]
    ok, data = http("POST", "/bridge/confirm", payload, timeout=15.0)
    if not ok:
        return failed(data, "CONFIRM")
    cid = str(data.get("id") or "")
    # 服务的 note（哪几处没放上卡片、哪几处的框裁过、回答怎么对题；已按对话语言）：不管下面走哪条路，都放在最前面（2026-12-15）
    note = common.adapt_text(data["note"].strip()) if isinstance(data.get("note"), str) and data["note"].strip() else ""

    def noted(text):
        return note + "\n" + text if note else text
    if not data.get("tabletOnline"):
        wok, wdata = http("POST", "/bridge/confirm-wait", {"id": cid, "wait": 0, "last": True}, timeout=6.0)
        if wok and isinstance(wdata.get("text"), str):  # 用户恰好这时答了：回答只在这句回话里
            return noted(common.adapt_text(wdata["text"]))
        return noted(say("CONFIRM_OFFLINE"))
    for k, w in enumerate(CONFIRM_WAITS):
        last = (k == len(CONFIRM_WAITS) - 1)
        wok, wdata = http("POST", "/bridge/confirm-wait", {"id": cid, "wait": w, "last": last}, timeout=w + 10)
        if not wok:
            # 这一次断了：补问一次、记下「不等了」。这中间用户答了就当场拿到；之后答的照样作为新消息送来（以前哪儿都不去）
            rok, rdata = http("POST", "/bridge/confirm-wait", {"id": cid, "wait": 0, "last": True, "recover": True}, timeout=6.0)
            if rok and isinstance(rdata.get("text"), str):
                return noted(common.adapt_text(rdata["text"]))
            return noted(say("CONFIRM_WAIT_FAILED").format(error=wait_failed(wdata)))
        if isinstance(wdata.get("text"), str):
            return noted(common.adapt_text(wdata["text"]))
    return noted(say("CONFIRM_LATE"))


def handle_ask(sid: str, args: dict) -> str:
    question = str(args.get("question") or "").strip()
    result = str(args.get("result") or "").strip()
    if bool(question) == bool(result):
        return say("ASK_ONE")
    opts = [str(o).strip() for o in (args.get("options") or []) if isinstance(o, str) and o.strip()]
    if len(opts) > 4:
        return say("ASK_TOO_MANY")
    payload = {"sid": sid}
    if question:
        payload["question"] = question
        payload["options"] = opts
        payload["handwrite"] = args.get("handwrite") is not False
    else:
        payload["result"] = result
    ok, data = http("POST", "/bridge/ask", payload, timeout=15.0)
    if not ok:
        return failed(data, "ASK")
    if data.get("offline"):
        return say("ASK_OFFLINE") if question else say("RESULT_OFFLINE")
    if result:
        return say("RESULT_SHOWN")
    cid = str(data.get("id") or "")
    for k, w in enumerate(ASK_WAITS):
        last = (k == len(ASK_WAITS) - 1)
        wok, wdata = http("POST", "/bridge/ask-wait", {"id": cid, "wait": w, "last": last}, timeout=w + 10)
        if not wok:
            aok, adata = http("POST", "/bridge/ask-wait", {"id": cid, "wait": 0, "last": True, "recover": True}, timeout=6.0)
            if aok and isinstance(adata.get("text"), str):
                return common.adapt_text(adata["text"])
            return say("CARD_WAIT_FAILED").format(error=wait_failed(wdata), pending=say("ASK_PENDING"))
        if isinstance(wdata.get("text"), str):
            return common.adapt_text(wdata["text"])
    return say("ASK_PENDING")


def handle_edit(sid: str, args: dict) -> str:
    raw_path = str(args.get("path") or "").strip()
    if not raw_path:
        return say("EDIT_NO_PATH")
    mode = args.get("mode")
    if mode not in (None, "", "overwrite", "saveas"):
        return say("EDIT_BAD_MODE")
    payload = {"sid": sid, "path": _abs_for_sid(sid, raw_path)}
    if mode in ("overwrite", "saveas"):
        payload["mode"] = mode
    ok, data = http("POST", "/bridge/edit", payload, timeout=20.0)
    if not ok:
        return failed(data, "EDIT")
    ask_id = str(data.get("ask") or "")
    if not ask_id:
        return common.adapt_text(str(data.get("text") or ""))
    pending_text = ""
    for k, w in enumerate(ASK_WAITS):
        last = (k == len(ASK_WAITS) - 1)
        wok, wdata = http("POST", "/bridge/edit-wait", {"id": ask_id, "wait": w, "last": last}, timeout=w + 10)
        if not wok:
            if not last:
                aok, adata = http("POST", "/bridge/edit-wait", {"id": ask_id, "wait": 0, "last": True}, timeout=6.0)
                if aok and isinstance(adata.get("text"), str):
                    return common.adapt_text(adata["text"])
            return say("EDIT_WAIT_FAILED").format(error=wait_failed(wdata), pending=say("EDIT_PENDING"))
        if isinstance(wdata.get("text"), str):
            if not wdata.get("pending"):
                return common.adapt_text(wdata["text"])
            pending_text = common.adapt_text(wdata["text"])
    return pending_text or say("EDIT_PENDING")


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
        common.reload_settings_if_changed()  # 服务地址可能在设置里改过：问语言之前先跟上
        respond(req_id, {"tools": tools(common.ping_ai_lang())})
        return

    if method == "tools/call":
        common.reload_settings_if_changed()
        name = params.get("name")
        args = params.get("arguments") or {}
        sid = resolve_sid(params)
        if not sid:
            respond(req_id, {"content": [{"type": "text", "text": say("NO_SESSION")}]})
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
            respond(req_id, error={"code": -32601, "message": say("UNKNOWN_TOOL").format(name=name)})
            return
        out = fn()
        content = out if isinstance(out, list) else [{"type": "text", "text": out}]
        respond(req_id, {"content": content})
        return

    respond(req_id, error={"code": -32601, "message": say("UNKNOWN_METHOD").format(method=method)})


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
                respond(req["id"], error={"code": -32603, "message": say("MCP_FAILED")})


if __name__ == "__main__":
    main()
