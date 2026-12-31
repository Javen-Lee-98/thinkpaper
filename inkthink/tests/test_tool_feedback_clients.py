"""工具回话说清楚（2026-12-15）的客户端那一半：Codex（mcp_server.py）、Antigravity（agybridge）。插件（register.tsx）的在 inkpad.test.tsx。

假服务（本文件里的 FakeBridge，不是草稿纸服务）回各种话，查 AI 收到的那句：
- 服务的整句报错、没带 unsure：说这次什么没发生，接服务那句，再接这件工具的下一步；
- 带 unsure、回话断了、回的不是 JSON：说不准做到哪一步，先查再决定，不说「没发生」；
- 连接被拒（请求没发出去）、超时（发出去了、没等到回话）、别的：三种话不一样，超时不算服务没运行；
- 异常原文（记号 MARK-RAW-123、[WinError 10061] 那种）不进给 AI 的话，只进各家自己的日志；
- ink_confirm 成功的回话里的 note，不管走哪条路都在这次结果的最前面。
另外守着三家同一个意思的句子一字不差（插件的从 register.tsx 里按原样找）。"""
import http.server
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))  # 单独跑这个文件时也找得到 test_reply_answers

import mcp_server  # noqa: E402
from agybridge import common, mcp  # noqa: E402
from test_reply_answers import reply_says  # noqa: E402  写回时服务退回几条的话（2026-12-16 send-c）

MARK = "MARK-RAW-123"
REGISTER = ROOT.parent / "inkpad-plugin" / "inkpad" / "hooks" / "register.tsx"
PLUGIN_TEST = ROOT.parent / "inkpad-plugin" / "inkpad" / "tests" / "inkpad.test.tsx"

# 三家的同一句：mcp_server、agybridge 的常量名 → 插件 TEXT_ZH / TEXT_EN 的键
SHARED = {
    "REPLY_FAILED": "replyDeny", "REPLY_UNSURE": "replyUnsure", "REPLY_CHECK": "replyCheck",
    "SHOW_FAILED": "showDeny", "SHOW_UNSURE": "showUnsure", "SHOW_CHECK": "showCheck",
    "IMPORT_FAILED": "importDeny", "IMPORT_UNSURE": "importUnsure", "IMPORT_CHECK": "importCheck",
    "FETCH_FAILED": "fetchDeny", "FETCH_UNSURE": "fetchUnsure", "FETCH_CHECK": "fetchCheck",
    "CONFIRM_FAILED": "confirmDeny", "CONFIRM_UNSURE": "confirmUnsure", "CONFIRM_CHECK": "confirmCheck",
    "ASK_FAILED": "askDeny", "ASK_UNSURE": "askUnsure", "ASK_CHECK": "askCheck",
    "EDIT_FAILED": "editDeny", "EDIT_UNSURE": "editUnsure", "EDIT_CHECK": "editCheck",
    "TIMEOUT": "timeout", "BAD_REPLY": "badReply", "WAIT_LOST": "waitLost",
}
# 工具 → (接口, 参数, 句子的前缀)
TOOLS = {
    "ink_reply": ("/bridge/reply", {"submission": "s1", "items": [{"type": "note", "anchor": "g1", "text": "x"}]}, "REPLY"),
    "ink_show": ("/bridge/show", {"path": "a.png"}, "SHOW"),
    "ink_import": ("/bridge/import", {"path": "a.pdf"}, "IMPORT"),
    "ink_snapshot": ("/bridge/snapshot", {}, "FETCH"),
    "ink_scan": ("/bridge/scan", {"nb": "scratch"}, "FETCH"),
    "ink_confirm": ("/bridge/confirm", {"submission": "s1", "questions": [{"anchor": "g1", "guess": "p"}]}, "CONFIRM"),
    "ink_ask": ("/bridge/ask", {"question": "哪一个？"}, "ASK"),
    "ink_edit": ("/bridge/edit", {"path": "a.md", "mode": "saveas"}, "EDIT"),
}


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class FakeBridge:
    """假的 /bridge/*：plan[路径] 说这一条怎么回（没写的照常回 200 {}）。
    ("json", 状态, dict)、("text", 状态, 字)、("hang", 秒)（先不回）、("garbage",)（回一行不是 HTTP 的字）、
    ("reset",)（读完请求就断开，什么都不回）、("call", 函数)（函数返回上面的一种，可以顺手做点事）。"""

    def __init__(self):
        self.plan, self.seen = {}, []
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def handle_one(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"null") if n else None
                path = self.path.split("?")[0]
                fake.seen.append((path, body))
                how = fake.plan.get(path)
                if how and how[0] == "call":
                    how = how[1](body)
                if how is None:
                    how = ("json", 200, {"app": "inkthink"} if path == "/bridge/ping" else {})
                kind = how[0]
                if kind == "hang":
                    time.sleep(how[1])
                    how = ("json", 200, {})
                    kind = "json"
                if kind == "garbage":
                    self.wfile.write(f"{MARK} not http\r\n\r\n".encode())
                    self.close_connection = True
                    return
                if kind == "reset":
                    self.close_connection = True
                    return
                raw = json.dumps(how[2], ensure_ascii=False).encode() if kind == "json" else how[2].encode()
                self.send_response(how[1])
                self.send_header("Content-Type", "application/json" if kind == "json" else "text/html")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = handle_one

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.httpd.handle_error = lambda *a: None  # 「先不回」的那条客户端早走了，回话写不出去：不打印
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def served(error, unsure=False, status=400):
    return ("json", status, dict({"error": error}, **({"unsure": True} if unsure else {})))


# ------------------------------------------------------------------ Codex（mcp_server.py）

class CodexFeedbackTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeBridge()
        self.addCleanup(self.fake.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.logs = []
        p = mock.patch.object(mcp_server, "log", side_effect=self.logs.append)
        p.start()
        self.addCleanup(p.stop)
        self.srv = self.server(self.fake.url)

    def server(self, url):
        opts = mcp_server.options(["--url", url, "--cwd", self.tmp.name, "--ai", "Codex", "--wake", "off"])
        return mcp_server.McpServer(opts, inp=io.BytesIO(b""), out=io.BytesIO())

    def run_tool(self, name, args=None, srv=None):
        res, _, _ = (srv or self.srv).call_tool(name, dict(args if args is not None else TOOLS[name][1]), threading.Event())
        return res["content"][0]["text"], bool(res.get("isError"))

    def say(self, name):
        return self.srv.link.message(name)

    def capped(self, cap=0.4):
        """工具调用的限时改短（假服务「先不回」时不用真等 280 秒）；超时的那句照原来的限时说几秒。"""
        real = mcp_server.Bridge.call

        def call(bridge, method, path, body=None, timeout=30.0):
            r = real(bridge, method, path, body, min(timeout, cap))
            if getattr(r, "kind", "") == "timeout":
                r.waited = timeout
            return r
        p = mock.patch.object(mcp_server.Bridge, "call", call)
        p.start()
        self.addCleanup(p.stop)

    def test_served_error_says_what_did_not_happen_and_what_next(self):
        for name, (path, args, key) in TOOLS.items():
            with self.subTest(tool=name):
                self.fake.plan = {path: served("框整个在纸外，这张图是 800×600 像素。")}
                text, err = self.run_tool(name)
                self.assertTrue(err)
                self.assertEqual(text, getattr(mcp_server, key + "_FAILED").format(error="框整个在纸外，这张图是 800×600 像素。"))
        # 服务那句句末没有标点：补一个句号再接下一步
        self.fake.plan = {"/bridge/confirm": served("没有这张确认卡片")}
        self.assertEqual(self.run_tool("ink_confirm")[0], mcp_server.CONFIRM_FAILED.format(error="没有这张确认卡片。"))
        self.assertIn("没问成，确认卡片没有发出去：", self.run_tool("ink_confirm")[0])
        self.assertIn("可以改用笔迹编号 anchor 再问", self.run_tool("ink_confirm")[0])

    def test_unsure_error_says_check_first_not_nothing_happened(self):
        for name, (path, args, key) in TOOLS.items():
            with self.subTest(tool=name):
                self.fake.plan = {path: served("存到一半出了错。", unsure=True, status=500)}
                text, err = self.run_tool(name)
                self.assertTrue(err)
                self.assertEqual(text, getattr(mcp_server, key + "_UNSURE").format(error="存到一半出了错。")
                                 + getattr(mcp_server, key + "_CHECK"))
                head = getattr(mcp_server, key + "_FAILED").split("{error}")[0]
                self.assertNotIn(head, text)
                self.assertIn("说不准", text)

    def test_refused_is_offline_and_hides_the_raw_error(self):
        srv = self.server(f"http://127.0.0.1:{free_port()}")
        for name in TOOLS:
            with self.subTest(tool=name):
                text, err = self.run_tool(name, srv=srv)
                self.assertTrue(err)
                self.assertEqual(text, mcp_server.OFFLINE if mcp_server.WINDOWS else mcp_server.OFFLINE_MAC_LINUX)
                self.assertFalse(srv.link.online)

    def test_connect_timeout_counts_as_not_reachable(self):
        """urllib 只把连接、发请求时的错包成 URLError：连接超时（SYN 被丢）也是请求没送到服务，照旧说服务没运行、标离线。"""
        import urllib.error
        opener = mock.Mock()
        opener.open.side_effect = urllib.error.URLError(TimeoutError(f"{MARK} timed out"))
        self.srv.link.bridge.opener = opener
        text, err = self.run_tool("ink_import")
        self.assertTrue(err)
        self.assertEqual(text, mcp_server.OFFLINE if mcp_server.WINDOWS else mcp_server.OFFLINE_MAC_LINUX)
        self.assertFalse(self.srv.link.online)

    def test_served_wait_error_gets_one_full_stop(self):
        """等回答时服务的整句句末有标点：那几句壳子自己接「。」，不出两个句号。"""
        for err, want in (("没有这张确认卡片。", "没有这张确认卡片"), ("No such card.", "No such card")):
            with self.subTest(err=err):
                self.fake.plan = {"/bridge/confirm": ("json", 200, {"id": "c1", "tabletOnline": True}),
                                  "/bridge/confirm-wait": served(err, status=404),
                                  "/bridge/ask": ("json", 200, {"id": "q1"}), "/bridge/ask-wait": served(err, status=404)}
                self.assertEqual(self.run_tool("ink_confirm")[0], mcp_server.CONFIRM_WAIT_FAILED.format(error=want))
                text = self.run_tool("ink_ask")[0]
                self.assertTrue(text.startswith(mcp_server.CARD_WAIT_FAILED.format(error=want, pending="")), text)
                self.assertNotIn("。。", text)

    def test_timeout_is_not_offline(self):
        self.capped()
        self.assertTrue(self.srv.link.hello())
        for name, (path, args, key) in TOOLS.items():
            with self.subTest(tool=name):
                self.fake.plan = {path: ("hang", 1.5)}
                text, err = self.run_tool(name)
                self.assertTrue(err)
                self.assertTrue(text.startswith("草稿纸服务在运行，但等了 "), text)
                self.assertIn("这次可能还在做，也可能已经做完了。", text)
                self.assertTrue(text.endswith(getattr(mcp_server, key + "_CHECK")), text)
                self.assertNotIn("没有运行", text)
                self.assertTrue(self.srv.link.online)  # 不标离线
        self.fake.plan = {"/bridge/import": ("hang", 1.5)}
        self.assertEqual(self.run_tool("ink_import")[0], mcp_server.TIMEOUT.format(n=280) + mcp_server.IMPORT_CHECK)
        self.assertTrue(any("超时" in s or "timed out" in s or "Timeout" in s for s in self.logs), self.logs)

    def test_broken_or_non_json_reply_is_unsure_and_raw_text_stays_in_the_log(self):
        for how in (("garbage",), ("reset",), ("text", 500, f"<html>{MARK}</html>"), ("text", 200, f"{MARK} not json"),
                    ("json", 500, {"detail": MARK})):
            for name, (path, args, key) in TOOLS.items():
                with self.subTest(how=how[0], tool=name):
                    self.fake.plan = {path: how}
                    text, err = self.run_tool(name)
                    self.assertTrue(err)
                    self.assertEqual(text, getattr(mcp_server, key + "_UNSURE").format(error=mcp_server.BAD_REPLY)
                                     + getattr(mcp_server, key + "_CHECK"))
                    self.assertNotIn(MARK, text)
        self.assertTrue(any(MARK in s for s in self.logs), self.logs)  # 回的那行原文只进日志

    def test_hello_timeout_does_not_say_the_server_is_not_running(self):
        self.capped()
        self.fake.plan = {"/bridge/hello": ("hang", 1.5), "/bridge/reply": ("json", 200, {"count": 1, "page": "第 1 页"})}
        text, err = self.run_tool("ink_reply")
        self.assertFalse(err, text)
        self.assertNotIn("没有运行", text)

    def test_waiting_for_the_answer_never_shows_the_connection_error(self):
        dead = f"http://127.0.0.1:{free_port()}"

        def then_die(body):
            self.srv.link.bridge.base = dead  # 卡片登记好以后服务停了：等回答的那几次连不上
            return ("json", 200, {"id": "c1", "tabletOnline": True, "ask": "e1"})
        for name in ("ink_confirm", "ink_ask", "ink_edit"):
            with self.subTest(tool=name):
                self.srv.link.bridge.base = self.fake.url
                self.fake.plan = {TOOLS[name][0]: ("call", then_die)}
                args = dict(TOOLS[name][1])
                args.pop("mode", None)
                text, _ = self.run_tool(name, args)
                self.assertIn(mcp_server.WAIT_LOST, text)
                for raw in ("10061", "积极拒绝", "refused", "Errno", "WinError"):
                    self.assertNotIn(raw, text)
        # 等的时候回话断了（带原文的那种）
        self.srv.link.bridge.base = self.fake.url
        self.fake.plan = {"/bridge/confirm": ("json", 200, {"id": "c1", "tabletOnline": True}), "/bridge/confirm-wait": ("garbage",)}
        text, _ = self.run_tool("ink_confirm")
        self.assertEqual(text, mcp_server.CONFIRM_WAIT_FAILED.format(error=mcp_server.WAIT_LOST))
        self.assertNotIn(MARK, text)

    def test_confirm_note_comes_first_on_every_path(self):
        note = "第 2 处没放上卡片：框整个在纸外（这张图 800×600 像素）。"
        ok = ("json", 200, {"id": "c1", "tabletOnline": True, "note": note})
        cases = {
            "答了": ({"/bridge/confirm": ok, "/bridge/confirm-wait": ("json", 200, {"text": "1. g1：这是？ → 是「ρ」。"})},
                    "1. g1：这是？ → 是「ρ」。"),
            "没答": ({"/bridge/confirm": ok, "/bridge/confirm-wait": ("json", 200, {"pending": True})},
                    mcp_server.CONFIRM_LATE),
            "平板没开": ({"/bridge/confirm": ("json", 200, {"id": "c1", "tabletOnline": False, "note": note})},
                      mcp_server.CONFIRM_OFFLINE),
            "平板没开、记不等了也没成": ({"/bridge/confirm": ("json", 200, {"id": "c1", "tabletOnline": False, "note": note}),
                                 "/bridge/confirm-wait": ("garbage",)}, mcp_server.CONFIRM_OFFLINE),
            "等回答出错": ({"/bridge/confirm": ok, "/bridge/confirm-wait": served("没有这张确认卡片", status=404)},
                       mcp_server.CONFIRM_WAIT_FAILED.format(error="没有这张确认卡片")),
        }
        for label, (plan, rest) in cases.items():
            with self.subTest(label):
                self.fake.plan = plan
                text, _ = self.run_tool("ink_confirm")
                self.assertTrue(text.startswith(note + "\n"), text)
                self.assertTrue(text[len(note) + 1:].startswith(rest), text)

    def test_reply_refusals_are_relayed_as_the_server_said(self):
        """写回时服务退回了几条（send-c）：部分退回的 notes 一句一行接在后面，全部退回时报错的整句照给；中英各一遍，字和服务给的一样。"""
        for lang in ("zh", "en"):
            with self.subTest(lang=lang):
                self.srv.link.language = lang
                notes, error = reply_says(lang)
                self.fake.plan = {"/bridge/reply": ("json", 200, {"ok": True, "count": 1, "page": "P", "tabletOnline": True, "notes": notes})}
                text, err = self.run_tool("ink_reply")
                self.assertFalse(err)
                self.assertEqual(text, self.srv.link.message("REPLY_DONE", 1).format(page="P", count=1, later="") + "".join("\n" + n for n in notes))
                self.fake.plan = {"/bridge/reply": served(error)}
                text, err = self.run_tool("ink_reply")
                self.assertTrue(err)
                self.assertEqual(text, (mcp_server.REPLY_FAILED if lang == "zh" else mcp_server.EN["REPLY_FAILED"]).format(error=error))

    def test_english(self):
        self.srv.link.language = "en"
        self.fake.plan = {"/bridge/reply": served("Nothing in items could be written.")}
        self.assertEqual(self.run_tool("ink_reply")[0], mcp_server.EN["REPLY_FAILED"].format(error="Nothing in items could be written."))
        self.fake.plan = {"/bridge/edit": served("Half done", unsure=True)}
        self.assertEqual(self.run_tool("ink_edit")[0], mcp_server.EN["EDIT_UNSURE"].format(error="Half done.") + " " + mcp_server.EN["EDIT_CHECK"])
        self.capped()
        self.fake.plan = {"/bridge/scan": ("hang", 1.5)}
        self.assertEqual(self.run_tool("ink_scan")[0], mcp_server.EN["TIMEOUT"].format(n=280) + " " + mcp_server.EN["FETCH_CHECK"])


# ------------------------------------------------------------------ Antigravity（agybridge）

class AgyFeedbackTest(unittest.TestCase):
    SID = "agy-feedback-1"
    HANDLERS = {
        "ink_reply": lambda sid, a: mcp.handle_reply(sid, a), "ink_show": lambda sid, a: mcp.handle_show(sid, a),
        "ink_import": lambda sid, a: mcp.handle_import(sid, a), "ink_snapshot": lambda sid, a: mcp.handle_snapshot(sid),
        "ink_scan": lambda sid, a: mcp.handle_scan(sid, a), "ink_confirm": lambda sid, a: mcp.handle_confirm(sid, a),
        "ink_ask": lambda sid, a: mcp.handle_ask(sid, a), "ink_edit": lambda sid, a: mcp.handle_edit(sid, a),
    }

    def setUp(self):
        self.fake = FakeBridge()
        self.addCleanup(self.fake.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"INKPAD_URL": self.fake.url, "INKPAD_AGY_STATE": str(Path(self.tmp.name) / "state")})
        env.start()
        self.addCleanup(env.stop)
        cwd = mock.patch.object(common, "ensure_session_cwd", return_value={"cwd": self.tmp.name})
        cwd.start()
        self.addCleanup(cwd.stop)

    def run_tool(self, name, args=None):
        out = self.HANDLERS[name](self.SID, dict(args if args is not None else TOOLS[name][1]))
        return out[0]["text"] if isinstance(out, list) else out

    def log_text(self):
        p = common.state_dir() / "mcp.log"
        return p.read_text("utf-8") if p.exists() else ""

    def capped(self, cap=0.4):
        real = common.http_json

        def call(method, path, body=None, timeout=10.0):
            ok, data = real(method, path, body, timeout=min(timeout, cap))
            if not ok and getattr(data, "kind", "") == "timeout":
                data.waited = timeout
            return ok, data
        p = mock.patch.object(common, "http_json", side_effect=call)
        p.start()
        self.addCleanup(p.stop)

    def test_served_error_without_and_with_unsure(self):
        for name, (path, args, key) in TOOLS.items():
            with self.subTest(tool=name):
                self.fake.plan = {path: served("框整个在纸外。")}
                self.assertEqual(self.run_tool(name), getattr(mcp, key + "_FAILED").format(error="框整个在纸外。"))
                self.fake.plan = {path: served("存到一半出了错。", unsure=True, status=500)}
                self.assertEqual(self.run_tool(name), getattr(mcp, key + "_UNSURE").format(error="存到一半出了错。")
                                 + getattr(mcp, key + "_CHECK"))

    def test_refused_timeout_and_broken_reply_say_different_things(self):
        with mock.patch.dict(os.environ, {"INKPAD_URL": f"http://127.0.0.1:{free_port()}"}):
            down = self.run_tool("ink_import")
        self.assertEqual(down, mcp.SERVICE_OFF)
        self.capped()
        self.fake.plan = {"/bridge/import": ("hang", 1.5)}
        slow = self.run_tool("ink_import")
        self.assertEqual(slow, mcp.TIMEOUT.format(n=180) + mcp.IMPORT_CHECK)
        self.fake.plan = {"/bridge/import": ("garbage",)}
        odd = self.run_tool("ink_import")
        self.assertEqual(odd, mcp.IMPORT_UNSURE.format(error=mcp.BAD_REPLY) + mcp.IMPORT_CHECK)
        self.assertEqual(len({down, slow, odd}), 3)
        self.assertNotIn(MARK, odd)
        self.assertIn(MARK, self.log_text())

    def test_raw_text_never_reaches_the_ai(self):
        for how in (("garbage",), ("reset",), ("text", 500, f"<html>{MARK}</html>"), ("text", 200, f"{MARK} not json")):
            for name, (path, args, key) in TOOLS.items():
                with self.subTest(how=how[0], tool=name):
                    self.fake.plan = {path: how}
                    text = self.run_tool(name)
                    self.assertEqual(text, getattr(mcp, key + "_UNSURE").format(error=mcp.BAD_REPLY) + getattr(mcp, key + "_CHECK"))
                    self.assertNotIn(MARK, text)

    def test_waits_say_the_connection_was_lost(self):
        self.fake.plan = {"/bridge/confirm": ("json", 200, {"id": "c1", "tabletOnline": True}), "/bridge/confirm-wait": ("garbage",),
                          "/bridge/ask": ("json", 200, {"id": "q1"}), "/bridge/ask-wait": ("reset",),
                          "/bridge/edit": ("json", 200, {"ask": "e1"}), "/bridge/edit-wait": ("garbage",)}
        self.assertEqual(self.run_tool("ink_confirm"), mcp.CONFIRM_WAIT_FAILED.format(error=mcp.WAIT_LOST))
        self.assertEqual(self.run_tool("ink_ask"), mcp.CARD_WAIT_FAILED.format(error=mcp.WAIT_LOST, pending=mcp.ASK_PENDING))
        self.assertEqual(self.run_tool("ink_edit", {"path": "a.md"}),
                         mcp.EDIT_WAIT_FAILED.format(error=mcp.WAIT_LOST, pending=mcp.EDIT_PENDING))

    def test_confirm_note_comes_first(self):
        note = "第 2 处没放上卡片：框整个在纸外。"
        ok = ("json", 200, {"id": "c1", "tabletOnline": True, "note": note})
        for plan, rest in (
            ({"/bridge/confirm": ok, "/bridge/confirm-wait": ("json", 200, {"text": "1. 答了"})}, "1. 答了"),
            ({"/bridge/confirm": ok, "/bridge/confirm-wait": ("json", 200, {"pending": True})}, mcp.CONFIRM_LATE),
            ({"/bridge/confirm": ("json", 200, {"id": "c1", "tabletOnline": False, "note": note})}, mcp.CONFIRM_OFFLINE),
            ({"/bridge/confirm": ok, "/bridge/confirm-wait": ("garbage",)}, mcp.CONFIRM_WAIT_FAILED.format(error=mcp.WAIT_LOST)),
        ):
            with self.subTest(rest=rest[:12]):
                self.fake.plan = plan
                self.assertEqual(self.run_tool("ink_confirm"), note + "\n" + rest)

    def test_connect_timeout_counts_as_not_reachable(self):
        import urllib.error
        opener = mock.Mock()
        opener.open.side_effect = urllib.error.URLError(TimeoutError(f"{MARK} timed out"))
        with mock.patch.object(common, "_opener", return_value=opener):
            self.assertEqual(self.run_tool("ink_import"), mcp.SERVICE_OFF)

    def test_served_wait_error_gets_one_full_stop(self):
        self.fake.plan = {"/bridge/confirm": ("json", 200, {"id": "c1", "tabletOnline": True}),
                          "/bridge/confirm-wait": served("没有这张确认卡片。", status=404),
                          "/bridge/edit": ("json", 200, {"ask": "e1"}), "/bridge/edit-wait": served("没有这张卡片。", status=404)}
        self.assertEqual(self.run_tool("ink_confirm"), mcp.CONFIRM_WAIT_FAILED.format(error="没有这张确认卡片"))
        self.assertEqual(self.run_tool("ink_edit", {"path": "a.md"}),
                         mcp.EDIT_WAIT_FAILED.format(error="没有这张卡片", pending=mcp.EDIT_PENDING))

    def test_reply_refusals_are_relayed_as_the_server_said(self):
        """同 Codex 那一条：部分退回的 notes 每句一行（前面是「服务提醒：」），全部退回时报错的整句照给；中英各一遍。"""
        for lang in ("zh", "en"):
            with self.subTest(lang=lang):
                common.save_ai_lang({"aiLang": lang})
                notes, error = reply_says(lang)
                self.fake.plan = {"/bridge/reply": ("json", 200, {"ok": True, "count": 1, "page": "P", "tabletOnline": True, "notes": notes})}
                self.assertEqual(self.run_tool("ink_reply").split("\n"), [mcp.say_n("REPLY_DONE", 1, lang).format(count=1, page="P")]
                                 + [mcp.say("REPLY_NOTE", lang).format(note=n) for n in notes])
                self.fake.plan = {"/bridge/reply": served(error)}
                self.assertEqual(self.run_tool("ink_reply"), mcp.say("REPLY_FAILED", lang).format(error=error))

    def test_other_callers_still_get_a_plain_sentence(self):
        with mock.patch.dict(os.environ, {"INKPAD_URL": f"http://127.0.0.1:{free_port()}"}):
            ok, data = common.http_json("GET", "/bridge/status")
        self.assertFalse(ok)
        self.assertEqual(data, common.SERVICE_DOWN)
        self.assertIsInstance(data, str)


# ------------------------------------------------------------------ 三家的说法

class SameWordsTest(unittest.TestCase):
    def test_codex_and_antigravity_use_the_same_sentences(self):
        for name in SHARED:
            with self.subTest(name=name):
                agy = getattr(mcp, name, None) or getattr(common, name)
                self.assertEqual(agy, getattr(mcp_server, name))
                self.assertEqual(common.EN[name], mcp_server.EN[name])

    def test_plugin_uses_the_same_sentences(self):
        src = REGISTER.read_text("utf-8")
        for name, key in SHARED.items():
            with self.subTest(name=name):
                for text in (getattr(mcp_server, name), mcp_server.EN[name]):
                    self.assertIn(f"'{text}'", src)
        # 连不上（请求没发出去）：插件和 Antigravity 同一句（Codex 的 OFFLINE 说的是运行 start.bat，照旧）
        self.assertIn(f"'{mcp.SERVICE_OFF}'", src)
        self.assertIn(f"'{common.EN['SERVICE_OFF']}'", src)

    def test_plugin_test_relays_the_same_reply_refusals(self):
        """插件的测试（inkpad.test.tsx 的 REPLY_SAYS）照抄的退回话和服务给的（reply_says）逐字一样。"""
        src = PLUGIN_TEST.read_text("utf-8-sig")
        for lang in ("zh", "en"):
            notes, error = reply_says(lang)
            for s in notes + [error]:
                with self.subTest(lang=lang, s=s[:24]):
                    self.assertIn(json.dumps(s, ensure_ascii=False), src)


if __name__ == "__main__":
    unittest.main()
