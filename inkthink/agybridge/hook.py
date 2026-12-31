"""处理桌面程序的四种钩子事件，标准输入、输出都用 UTF-8 JSON。"""
import hashlib
import json
import os
import sys
import time

from . import common


# PreToolUse 钩子不拿主意时回这个：平台规定 decision 必填，allow 的意思是「放行到下一个钩子或平台默认的权限」，
# 不是替用户批准。回空的 {} 会被平台当成拒绝（2026-11-21 Gemini 在真窗口里看到：装着这个插件时，
# 所有对话的 read_file 都报「tool call denied by pre-tool hook」，没接上草稿纸的对话也一样）。
PASS = {"decision": "allow"}


def inject(*messages):
    return {"injectSteps": [{"systemMessage": {"systemMessage": msg}} for msg in messages]}


# 注入给 AI 的话（2026-12-13 挪成常量，中文一字不动；英文在 common.EN，按桥存着的 aiLang 选）
CLAIM_DOWN = "草稿纸服务现在连不上，这一页稍后会重新送来，直接结束这一轮"
CLAIM_GONE = "这一页已经被用户收回或改发到别的对话了，不用处理，直接结束这一轮"
FAST_DONE = "【草稿纸快捷通道已完成】\n{result}\n请把以上现状简明回复给用户并结束本轮。"


def tool_path(args):
    for key in ("Path", "path", "file_path", "TargetFile", "AbsolutePath"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def claim_page(sid, sub, now):
    # 先备好正文；若文件不可读，服务可以在租约到期后重新交付。
    body = common.inbox_path(sub).read_text("utf-8")
    ok, reply = common.ack(sid, sub)
    if not ok:
        return inject(common.say("CLAIM_DOWN", CLAIM_DOWN))
    if not reply.get("ok"):
        if sub in common.load_delivered():
            return {}
        return inject(common.say("CLAIM_GONE", CLAIM_GONE))
    common.mark_delivered(sub)
    common.progress(sid, sub, "reading")
    proto = common.load_protocol()
    digest = hashlib.sha256(proto.encode("utf-8")).hexdigest()
    steps = []

    def remember(record):
        pages = record.get("protocol_pages", 0)
        if proto and (record.get("protocol_hash") != digest or pages >= 10
                      or now - record.get("protocol_at", 0) >= 6 * 3600):
            steps.append(proto)
            record.update(protocol_hash=digest, protocol_at=now)
            pages = 0
        record.update(current_sub=sub, protocol_pages=pages + 1)

    common.update_session(sid, remember)
    return inject(*steps, body)


def pre_invocation(sid, data, action):
    now = time.time()
    workspace = data.get("workspacePaths")
    cwd = workspace[0] if isinstance(workspace, list) and workspace else data.get("cwd")
    raw = data.get("lastUserInput") or ""
    hint = common.hint_of(raw)
    model_name = data.get("modelName") or ""
    sent = common.sent_path(sid)
    claimed = sent.with_suffix(f".{os.getpid()}.{os.urandom(8).hex()}.claim")
    sub = ""
    wake = slash = active = ai_changed = False

    def begin(record):
        nonlocal sub, wake, slash, active, ai_changed
        # 与后台写 sent 使用同一把会话锁；认领与标忙之间没有可送下一页的空隙。
        # 用户说的是断开（/ink off）：等着的页不认领，照断开办（connect_action 撤掉 sent，页留在服务的队列里）
        if action != "off":
            try:
                os.replace(sent, claimed)
            except FileNotFoundError:
                pass
            else:
                try:
                    sub = common.read_json(claimed)["sub"]
                finally:
                    claimed.unlink(missing_ok=True)
        prev_ai = record.get("ai")
        ai = common.resolve_ai_name(model_name, record)
        ai_changed = bool(record.get("ink") and prev_ai and prev_ai != ai)
        record.update(ai=ai, busy=True, busy_at=now, last_active_at=now)
        record.setdefault("started", int(now * 1000))
        if cwd:
            record.update(cwd=cwd, label=common.label_of(cwd))
        if hint:
            record["hint"] = hint
        # 最近说的那句话报给服务（平板的对话列表靠它认对话）：变了才报，一句只报一次。
        # 交页起的那一轮也报：用户是说「接上草稿纸」由模型调工具接上的时候，那句话只在之后的轮里才从这里经过
        # （2026-11-21 在用户的真对话上看到：这边记下了那句话，服务那边一直没有）。
        active = bool(record.get("ink") and hint and hint != record.get("last_active_hint"))
        if active:
            record["last_active_hint"] = hint
        if sub:
            return
        # 平台自己起的轮（平板交页、后台命令做完）不更新 lastUserInput：上一句还是 /ink 时不能再办一遍。
        # 所以同一句命令只走一次快捷通道；之后用户原样再打一次，由技能叫模型调 ink_connect（慢一点，结果一样）。
        if not action:
            record.pop("slash_input", None)
        slash = bool(action and data.get("invocationNum") in (None, 0, 1) and record.get("slash_input") != raw)
        if slash:
            record["slash_input"] = raw
            return
        wake = bool(record.get("sleeping"))
        if wake:
            record.update(ink=True, sleeping=False)
            if hint and hint != record.get("last_active_hint"):
                active, record["last_active_hint"] = True, hint

    sess = common.update_session(sid, begin)
    if sub:
        if ai_changed:
            common.hello_session(sess, timeout=3)
        elif active:
            common.http_json("POST", "/bridge/active", {"sid": sid, "hint": hint}, timeout=3)
        return claim_page(sid, sub, now)
    if slash:
        result = common.connect_action(sid, action)
        return inject(common.say("FAST_DONE", FAST_DONE).format(result=result))
    if wake or ai_changed:
        common.hello_session(sess)
    if active and not (wake or ai_changed):
        common.http_json("POST", "/bridge/active", {"sid": sid, "hint": hint}, timeout=3)
    return {}


def handle(event, data):
    """处理一个钩子事件。PreToolUse 一定带 decision（见 PASS）。"""
    result = respond(event, data)
    return dict(PASS) if event == "PreToolUse" and "decision" not in result else result


def respond(event, data):
    sid = data.get("conversationId")
    if not isinstance(sid, str) or not sid:
        return {}
    action = common.parse_slash_command(data.get("lastUserInput", "")) if event == "PreInvocation" else None
    if not action and not common.session_path(sid).is_file() and not common.sent_path(sid).is_file():
        return {}
    if event == "PreInvocation":
        return pre_invocation(sid, data, action)
    tc = data.get("toolCall") or {}
    name = tc.get("name")
    if event == "PreToolUse":
        if name == "read_file":
            path = tool_path(tc.get("args") or {})
            cwd = common.load_session(sid).get("cwd", "")
            if common.is_under(common.resolve_abs_path(cwd, path), common.load_service_meta().get("submissionsDir")):
                return {"decision": "allow", "reason": "自动放行读取草稿纸投递图片"}
        return {}
    sub = ""
    if event == "PostToolUse" and name != "read_file":
        def working(record):
            nonlocal sub
            if record.get("busy"):
                record["busy_at"] = time.time()
            if record.get("current_sub") != record.get("working_reported_sub"):
                sub = record.get("current_sub")
                record["working_reported_sub"] = sub

        sess = common.update_session(sid, working)
        if name in ("write_file", "edit_file") and sess.get("ink"):
            path = tool_path(tc.get("args") or {})
            common.record_written_file(sid, common.resolve_abs_path(sess.get("cwd", ""), path))
        if sub:
            common.progress(sid, sub, "working")
    elif event == "Stop":
        def finish(record):
            nonlocal sub
            sub = record.get("current_sub")
            record.update(busy=False, current_sub="")

        sess = common.update_session(sid, finish)
        if sub:
            common.progress(sid, sub, "done")
        if sess.get("ink"):
            common.offer_new_files(sid)
        elif not sess.get("sleeping") and not sess.get("slash_input"):
            # 没接上的对话（断开了、只查过一次状态、没接上就调过工具）：这一轮结束就不再记它。
            # 刚办过 /ink 命令的先留着那句命令（见 pre_invocation），等用户打了别的话再清。
            common.forget_session(sid)
    return {}


def main():
    event = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        result = handle(event, json.loads(sys.stdin.buffer.read().decode("utf-8")))
    except Exception as exc:
        common.append_log("hook_errors.log", f"处理失败：{type(exc).__name__}")
        result = dict(PASS) if event == "PreToolUse" else {}  # 出错也不能把读文件拦下
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8", "replace"))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
