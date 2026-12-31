"""接别的 AI 的第一步（2026-11-17，《产品定义》第 2 节「本子、对话、AI 的关系」最后一条）：mcp_server.py 这个按 MCP 协议说话的小程序。
起一个真的测试服务，把 mcp_server.py 当子进程起来，用这里写的小客户端按 MCP 协议（stdio 上一行一条 JSON-RPC）和它说话：
握手、工具列表、对话登记到平板的单子里（带 AI 的名字）、平板交一页 → ink_wait 收到文字和图（第一次带固定规则）、ink_reply 写回记作者、
lease/ack 不丢不重、取消、服务没开、服务后开、退出、坏输入、不漏访问码、工具名和插件一致。
这里只用自己写的测试客户端；真的 Codex、Gemini 命令行各试通过一遍最简单的情形（2026-11-17，见手册「接别的 AI（试验）」），不在这套测试里。"""
import ast
import base64
import contextlib
import io
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mcp_server  # noqa: E402
import tool_text  # noqa: E402
import prompt  # noqa: E402
import server  # noqa: E402
import test_server as ts  # noqa: E402  （不把 HttpTest 这个名字引进来：引进来的话这个文件会把它的测试再跑一遍）

APP = Path(__file__).resolve().parents[1]
MCP = APP / "mcp_server.py"
PROBE = APP / "tools" / "mcp_probe.py"
THREAD_ID = "019a46cf-09fc-7ab1-b2b2-760c465315a1"
AGY_CONV_ID = "8f4b7e20-6a91-4d3e-9c12-1b2c3d4e5f60"
AGY_CLIENT = {"name": "antigravity-client", "version": "v1.0.0"}
USER_META = {"threadId": THREAD_ID, "x-codex-turn-metadata": {"turn_trigger": "user"}}
QUEUE_META = {"threadId": THREAD_ID, "x-codex-turn-metadata": {"turn_trigger": "queue"}}


class Client:
    """按 MCP 协议说话的测试客户端：把 mcp_server.py 起成子进程，stdin 写、stdout 读（二进制，自己按 UTF-8 编解码，换行只写 \\n）。"""

    def __init__(self, url, *extra, cwd=None, env=None):
        e = dict(os.environ)
        e.pop("INKPAD_URL", None)
        e.pop("INKPAD_AI", None)
        e.pop("INKPAD_WAIT", None)
        e["INKPAD_CODEX"] = str(Path(cwd or ".") / "没有这个程序")
        e["INKPAD_WAKE"] = "auto"
        e.update(env or {})
        self.p = subprocess.Popen([sys.executable, str(MCP), "--url", url, *extra], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, cwd=cwd, env=e)
        self.msgs, self.raw, self.err = [], [], []
        self.cond = threading.Condition()
        self.next = 0
        self.readers = [threading.Thread(target=self._read, daemon=True), threading.Thread(target=self._read_err, daemon=True)]
        for t in self.readers:
            t.start()

    def _read(self):
        for line in iter(self.p.stdout.readline, b""):
            text = line.decode("utf-8")
            with self.cond:
                self.raw.append(text)
                self.msgs.append(json.loads(text))
                self.cond.notify_all()

    def _read_err(self):
        for line in iter(self.p.stderr.readline, b""):
            self.err.append(line.decode("utf-8", "replace"))

    def write(self, raw):
        self.p.stdin.write(raw)
        self.p.stdin.flush()

    def send(self, obj):
        self.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))

    def wait_msg(self, pred, timeout=30):
        t0 = time.time()
        with self.cond:
            while True:
                for m in self.msgs:
                    if pred(m):
                        self.msgs.remove(m)
                        return m
                left = timeout - (time.time() - t0)
                if left <= 0:
                    return None
                self.cond.wait(left)

    def request(self, method, params=None, timeout=30):
        self.next += 1
        mid = self.next
        msg = {"jsonrpc": "2.0", "id": mid, "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)
        return self.wait_msg(lambda m: m.get("id") == mid, timeout)

    def notify(self, method, params=None):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)

    def handshake(self, name="codex-mcp-client", version="2025-06-18"):
        r = self.request("initialize", {"protocolVersion": version, "capabilities": {}, "clientInfo": {"name": name, "version": "1.0"}})
        self.notify("notifications/initialized")
        return r

    def tool(self, name, args=None, timeout=60, meta=None):
        params = {"name": name, "arguments": args or {}}
        if meta is not None:
            params["_meta"] = meta
        r = self.request("tools/call", params, timeout)
        assert r is not None, f"{name} 没有回话"
        return r

    def close(self, timeout=15):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(timeout)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait(5)
        for t in self.readers:
            t.join(5)
        for f in (self.p.stdout, self.p.stderr):
            f.close()

    def everything(self):
        """它往外说过的所有话：stdout 上的每一条、stderr 上的日志。"""
        return "".join(self.raw) + "".join(self.err)


class FlakyOut:
    """直接在测试里开 McpServer 时给它的「标准输出」：记下写出来的每一条；broken 时一写就出错（客户端那头的管道断了）。"""

    def __init__(self):
        self.msgs, self.broken, self.buf = [], False, b""

    def write(self, data):
        if self.broken:
            raise OSError("管道断了")
        self.buf += data

    def flush(self):
        if self.broken:
            raise OSError("管道断了")
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            self.msgs.append(json.loads(line.decode("utf-8")))


def text_of(res):
    return "".join(c.get("text", "") for c in res["result"]["content"] if c.get("type") == "text")


def images_of(res):
    return [c for c in res["result"]["content"] if c.get("type") == "image"]


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class McpServerTest(unittest.TestCase):
    setUp_ = ts.HttpTest.setUp
    tearDown_ = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j
    put_page = ts.HttpTest.put_page

    def setUp(self):
        self.setUp_()
        self.addCleanup(self.tearDown_)  # 进程和报到线程先退出，再关本机测试服务
        self.clients = []
        self.proj = Path(self.tmp.name) / "proj" / "paper"
        self.proj.mkdir(parents=True)

    def tearDown(self):
        for c in self.clients:
            c.close()

    def client(self, *extra, url=None, cwd=None, env=None):
        c = Client(url or self.base, *extra, cwd=str(cwd or self.proj), env=env)
        self.clients.append(c)
        return c

    def sessions(self):
        return self.j("GET", "/api/sessions")[1]["sessions"]

    def session_of(self, label="paper", timeout=10):
        t0 = time.time()
        while time.time() - t0 < timeout:
            hit = [s for s in self.sessions() if s["label"] == label]
            if hit:
                return hit[0]
            time.sleep(0.2)
        return None

    def connected(self, *extra, name="codex-mcp-client"):
        c = self.client(*extra)
        r = c.handshake(name)
        self.assertIsNotNone(r)
        s = self.session_of()
        self.assertIsNotNone(s, "对话没有出现在平板的单子里")
        return c, s

    def send_page(self, sid, page=0):
        st, r = self.j("POST", "/api/send", ts.send_payload(target=sid, page=page))
        self.assertEqual(st, 200, r)
        return r["id"]

    def queue_becomes(self, sid, want, timeout=5):
        """服务那边这个对话的队列等到变成 want（结果写给客户端之后才向服务确认，比回话晚一点点）。返回最后看到的。"""
        t0 = time.time()
        while self.app.bridge.queues.get(sid) != want and time.time() - t0 < timeout:
            time.sleep(0.05)
        return self.app.bridge.queues.get(sid)

    def inproc(self, *extra):
        """不起子进程，直接在测试里开一个 McpServer：能让「写给客户端」那一步出错、能在工具返回后才取消。返回 (服务, 它的输出)。"""
        out = FlakyOut()
        opts = mcp_server.options(["--url", self.base, "--cwd", str(self.proj), "--ai", "Codex",
                                   "--wake", "auto", "--codex", str(self.proj / "没有这个程序"), *extra])
        srv = mcp_server.McpServer(opts, inp=io.BytesIO(b""), out=out)
        self.assertTrue(srv.link.hello())
        srv.link.start()
        self.addCleanup(srv.link.bye)
        return srv, out

    def run_wait(self, srv, mid, timeout=10):
        ev = threading.Event()
        srv.run_tool(mid, json.dumps(mid), ev, {"name": "ink_wait", "arguments": {"timeout": timeout}})
        return ev

    # ------------------------------------------------------------ 握手、工具列表
    def test_handshake_gives_rules_without_claude_code_wording(self):
        c = self.client()
        r = c.handshake(version="2025-06-18")
        res = r["result"]
        self.assertEqual(res["protocolVersion"], "2025-06-18")                  # 认识的版本照回
        self.assertEqual(res["capabilities"], {"tools": {}})
        self.assertEqual(res["serverInfo"]["name"], "inkpad")
        ins = res["instructions"]
        self.assertIn("ink_wait", ins)                                         # 先说这是什么、怎么用
        self.assertIn("## 手写草稿纸（inkpad）", ins)                           # 后面是固定规则
        self.assertIn("用 ink_reply。", ins)
        self.assertNotIn("mcp__inkpad__", ins)                                  # 工具名不带 Claude Code 的前缀
        self.assertNotIn("Read", ins)                                           # 没有「用 Read 看」
        self.assertIn("ink_wait 等工具的结果里附着这些图", ins)
        # 不认识的版本：回自己支持的最新一个
        c2 = self.client()
        r2 = c2.request("initialize", {"protocolVersion": "1999-01-01", "capabilities": {}, "clientInfo": {"name": "x", "version": "1"}})
        self.assertEqual(r2["result"]["protocolVersion"], mcp_server.PROTOCOL_VERSIONS[0])

    def test_tools_list_names_and_schemas(self):
        c = self.client()
        c.handshake()
        tools = c.request("tools/list")["result"]["tools"]
        names = [t["name"] for t in tools]
        self.assertEqual(sorted(names), sorted(["ink_connect", "ink_wait", "ink_reply", "ink_show", "ink_import", "ink_scan", "ink_snapshot",
                                                "ink_confirm", "ink_ask", "ink_edit"]))
        self.assertLess(names.index("ink_connect"), names.index("ink_wait"))
        connect_schema = tools[names.index("ink_connect")]["inputSchema"]
        self.assertEqual(connect_schema["properties"]["about"]["type"], "string")
        self.assertNotIn("about", connect_schema.get("required", []))
        wait_schema = tools[names.index("ink_wait")]["inputSchema"]
        seconds = re.findall(r"\d+", wait_schema["properties"]["timeout"]["description"])
        self.assertEqual(list(map(int, seconds)), [mcp_server.WAIT_DEFAULT, mcp_server.WAIT_MAX, mcp_server.WAIT_AGY])
        for t in tools:
            self.assertEqual(t["inputSchema"]["type"], "object", t["name"])
            self.assertIsInstance(t["inputSchema"]["properties"], dict, t["name"])
            self.assertTrue(t["description"], t["name"])
            self.assertNotIn("Claude", t["description"], t["name"])            # 说明里不带厂商名
            self.assertNotIn("mcp__inkpad__", json.dumps(t, ensure_ascii=False), t["name"])
            self.assertNotIn("用 Read", json.dumps(t, ensure_ascii=False), t["name"])

    def test_tool_names_match_the_plugin(self):
        """两边以后不走样：插件的工具名和参数名都在这边有，ink_connect 和 ink_wait 是小程序另加的。"""
        plugin = {t["name"]: t["inputSchema"] for t in tool_text.tools_for("claude")}
        mine = {t["name"]: t["inputSchema"] for t in mcp_server.TOOLS}
        self.assertEqual(set(plugin), set(mine) - {"ink_connect", "ink_wait"})
        for name, schema in plugin.items():
            self.assertEqual(set(schema["properties"]), set(mine[name]["properties"]), name)
            self.assertEqual(schema.get("required"), mine[name].get("required"), name)
        def reply_types(schemas):
            return schemas["ink_reply"]["properties"]["items"]["items"]["properties"]["type"]["enum"]
        self.assertEqual(reply_types(mine), reply_types(plugin))
        self.assertEqual(mcp_server.REPLY_TYPES, reply_types(mine))

    def test_runs_on_python_310_grammar(self):
        for path in (MCP, Path(tool_text.__file__)):
            ast.parse(path.read_text("utf-8"), filename=str(path), feature_version=(3, 10))

    def test_connect_reports_tablet_target_and_uses_conversation_sid(self):
        c, temporary = self.connected("--wake", "off")
        self.assertNotEqual(temporary["sid"], THREAD_ID)
        self.assertFalse(self.app.bridge.sessions[temporary["sid"]]["ink"])
        private = {"code": "SECRET-ACCESS-123", "url": "http://SECRET-TABLET.invalid",
                   "stableUrl": "http://SECRET-STABLE.invalid", "qr": "<svg>SECRET-QR</svg>"}
        data = dict(private, targetNb="Read 手稿", targetLabel="另一个项目的对话")
        seen = []

        def status(h, q):
            seen.append(q["sid"])
            h.send_json(data)

        head = "已接上草稿纸（Codex，文件夹「paper」）。"
        manual = ("现在没有排着的页。用户写完会在这里说一声（或再打一次 /ink），那时再调 ink_wait 取；"
                  "不用现在挂着等，除非用户明说要你等。这一轮可以结束。")
        with mock.patch.dict(server.BRIDGE, {("GET", "/bridge/status"): status}):
            for online, target, message in (
                (True, "isTarget", "平板上开着的那本《Read 手稿》发往这个对话。"),
                (True, "targetLocal", "平板上开着的那本设成了只在本地，不发给 AI。"),
                (True, "targetUnset", "平板上开着的那本还没选发往哪个对话：请用户在平板上点「AI」左边的小钮选这个对话。"),
                (True, "", "平板上开着的那本现在不是发往这个对话：要发到这里，请用户在平板上点「AI」左边的小钮改选。"),
                (False, "isTarget", ""),
            ):
                with self.subTest(online=online, target=target):
                    data.update(tabletOnline=online, isTarget=target == "isTarget",
                                targetLocal=target == "targetLocal", targetUnset=target == "targetUnset")
                    res = c.tool("ink_connect", meta=USER_META, timeout=5)["result"]
                    tablet = "平板上开着草稿纸页面。" if online else "平板现在没开着草稿纸页面。"
                    self.assertEqual(res, {"content": [{"type": "text", "text": head + tablet + message + manual}]})
                    self.assertTrue(self.app.bridge.sessions[THREAD_ID]["ink"])
        self.assertEqual(seen, [THREAD_ID] * 5)
        c.close()  # 等 stderr 读完再查
        for value in private.values():
            self.assertNotIn(value, c.everything())

    def test_connect_reports_about_and_keeps_it_until_replaced(self):
        srv, _ = self.inproc("--wake", "off")
        bridge = srv.link.bridge
        about = "整理第三章的证明"
        for args, expected in (({}, None), ({"about": about}, about), ({}, about),
                               ({"about": " \n\t"}, about), ({"about": 42}, about),
                               ({"about": "校对实验数据"}, "校对实验数据")):
            with self.subTest(args=args), mock.patch.object(bridge, "call", wraps=bridge.call) as request:
                srv.tools.ink_connect(args, threading.Event())
                body, = [c.args[2] for c in request.call_args_list if c.args[1] == "/bridge/hello"]
                if expected is None:
                    self.assertNotIn("hint", body)
                else:
                    self.assertEqual(body["hint"], expected)
                    self.assertEqual(self.app.bridge.sessions[srv.link.sid]["hint"], expected)

    def test_connect_normalizes_about_before_sending(self):
        srv, _ = self.inproc("--wake", "off")
        bridge = srv.link.bridge
        with mock.patch.object(bridge, "call", wraps=bridge.call) as request:
            srv.tools.ink_connect({"about": "  推导\n \t" + "甲" * 45 + "  "}, threading.Event())
        body, = [c.args[2] for c in request.call_args_list if c.args[1] == "/bridge/hello"]
        self.assertEqual(body["hint"], "推导 " + "甲" * 37)

    def test_connect_mark_survives_sid_change_and_service_restart(self):
        c, temporary = self.connected("--wake", "off")
        about = "核对实验数据"
        c.tool("ink_connect", {"about": about})
        self.assertTrue(self.app.bridge.sessions[temporary["sid"]]["ink"])
        self.assertEqual(self.app.bridge.sessions[temporary["sid"]]["hint"], about)
        c.tool("ink_snapshot", meta=USER_META)
        self.assertTrue(self.app.bridge.sessions[THREAD_ID]["ink"])
        self.assertEqual(self.app.bridge.sessions[THREAD_ID]["hint"], about)
        self.app.bridge.bye(THREAD_ID)  # 模拟服务重启后忘了登记
        self.until(lambda: self.app.bridge.sessions.get(THREAD_ID, {}).get("ink"), "重新登记没带上 ink")
        self.assertEqual(self.app.bridge.sessions[THREAD_ID]["hint"], about)

    # ------------------------------------------------------------ 登记到平板的单子里
    def test_session_appears_with_its_ai(self):
        c, s = self.connected()
        self.assertEqual((s["label"], s["ai"]), ("paper", "Codex"))
        # 比的是同一个文件夹：Mac 的临时文件夹 /var/… 是 /private/var/… 的链接，进程拿到的当前文件夹是解析过链接的
        # （2026-12-08 在 WSL 里让临时文件夹经软链接跑整套测试，只有这一项因此不过）
        self.assertEqual(os.path.realpath(s["cwd"]), os.path.realpath(self.proj))
        self.assertTrue(s["started"])                                           # 什么时候开的（单子里写「今天 14:05 开的」）
        sid = s["sid"]
        self.assertEqual(self.app.author_of(sid)["ai"], "Codex")
        # 按客户端报的名字猜：gemini → Gemini；认不出的照报来的名字；--ai 给了就用它
        for name, extra, want in (("gemini-cli-mcp-client", (), "Gemini"), ("my-agent", (), "my-agent"), ("codex-mcp-client", ("--ai", "通义"), "通义")):
            d = Path(self.tmp.name) / "proj" / want
            d.mkdir(parents=True, exist_ok=True)
            c2 = self.client(*extra, cwd=d)
            c2.handshake(name)
            s2 = self.session_of(want)
            self.assertEqual(s2 and s2["ai"], want, name)
        # Claude Code 插件那样的登记（不报 ai）：照旧记 Claude
        self.j("POST", "/bridge/hello", {"sid": "CL", "label": "idea", "cwd": "E:\\idea"})
        self.assertEqual(next(x for x in self.sessions() if x["sid"] == "CL")["ai"], "Claude")

    def test_exit_says_bye(self):
        c, s = self.connected()
        c.close()
        self.assertEqual(c.p.returncode, 0)
        self.assertNotIn(s["sid"], [x["sid"] for x in self.sessions()])       # 退出时 /bridge/bye：马上从单子里消失
        self.assertNotIn(s["sid"], self.app.bridge.sessions)

    def test_codex_reopens_its_bound_notebook_and_queue(self):
        c, before = self.connected("--wake", "off")
        self.assertRegex(before["sid"], mcp_server.THREAD_ID)
        self.assertNotEqual(before["sid"], THREAD_ID)
        c.tool("ink_snapshot", meta={"threadId": THREAD_ID.upper()})
        after, = self.sessions()
        self.assertEqual(after["sid"], THREAD_ID)
        for key in ("label", "cwd", "ai", "started"):
            self.assertEqual(after[key], before[key])
        self.assertNotIn(before["sid"], self.app.bridge.sessions)
        self.app.bind_target("scratch", THREAD_ID)
        self.assertEqual(self.app.target_of("scratch"), THREAD_ID)
        sub = self.send_page(THREAD_ID)
        c.close()
        self.assertEqual(self.sessions(), [])
        self.assertIsNone(self.app.target_of("scratch"))
        self.assertEqual(self.app.bridge.queues[THREAD_ID], [sub])

        reopened, temporary = self.connected("--wake", "off")
        self.assertNotIn(temporary["sid"], (THREAD_ID, before["sid"]))
        self.assertIsNone(self.app.target_of("scratch"))
        got = reopened.tool("ink_wait", {"timeout": 40}, meta=USER_META)
        self.assertIn(sub, text_of(got))
        self.assertEqual([s["sid"] for s in self.sessions()], [THREAD_ID])
        self.assertEqual(self.app.target_of("scratch"), THREAD_ID)
        self.assertEqual(self.queue_becomes(THREAD_ID, []), [])

    def test_switch_keeps_a_page_taken_from_the_temporary_queue(self):
        c, s = self.connected("--wake", "off")
        sid = s["sid"]
        with mock.patch.object(self.app, "progress", wraps=self.app.progress) as progress:
            sub = self.send_page(sid)
            self.until(lambda: "queued" in self.app._rounds.get(sub, ()), "临时队列的页没到手边")
            got = c.tool("ink_wait", {"timeout": 2}, meta=USER_META)
            self.assertIn(sub, text_of(got))
            self.assertIn("之前的批注", text_of(got))
            crop = self.app.data / "submissions" / sub / "crop.jpg"
            self.assertEqual([base64.b64decode(i["data"]) for i in images_of(got)], [crop.read_bytes()])
            self.assertEqual(self.queue_becomes(sid, []), [])
            rep = c.tool("ink_reply", {"submission": sub, "items": [{"type": "note", "anchor": "g2", "text": "对"}]})
            self.assertIn("已写到草稿纸", text_of(rep))
            author = self.j("GET", "/api/pending?nb=scratch&i=0")[1][-1]["author"]
            self.assertEqual((author["sid"], author["ai"]), (THREAD_ID, "Codex"))
            (self.proj / "计算.md").write_text("计算过程", encoding="utf-8")
            self.assertIn("已导入", text_of(c.tool("ink_import", {"path": "计算.md"})))
            self.assertIn("还没有新的投递", text_of(c.tool("ink_wait", {"timeout": 1})))
            for stage in ("queued", "delivered", "reading", "working", "done"):
                progress.assert_any_call(sub, stage, sid)
        # 平板上选的是临时编号：换号以后这本跟到真编号上（2026-12-30；以前停在已断开的临时编号，再点「AI」说原对话已断开）
        self.assertEqual(self.app.target_of("scratch"), THREAD_ID)
        again = self.send_page("")
        got = c.tool("ink_wait", {"timeout": 5})
        self.assertIn(again, text_of(got))

    def test_switch_first_takes_pages_still_waiting_in_the_temporary_queue(self):
        """报到线程还没来得及取的页（用户在 AI 第一次调工具之前就选了这个对话、交了页）：换编号前先取到手边，
        不留在再也没人来取的临时队列里；照样交给 AI，确认的是临时队列。"""
        opts = mcp_server.options(["--url", self.base, "--cwd", str(self.proj), "--ai", "Codex", "--wake", "off"])
        out = FlakyOut()
        srv = mcp_server.McpServer(opts, inp=io.BytesIO(b""), out=out)
        link = srv.link
        self.assertTrue(link.hello())  # 只登记、不开报到线程：临时队列里的页没人取
        self.addCleanup(link.bye)
        old = link.sid
        self.assertEqual(self.j("POST", "/api/notebook/addpage?nb=scratch", b"")[0], 200)
        subs = [self.send_page(old), self.send_page(old, page=1)]
        self.assertEqual(self.app.bridge.queues[old], subs)
        call = object()
        link.tool_started(call, USER_META)
        link.use_conversation_sid()
        link.tool_finished(call)
        self.assertEqual(link.sid, THREAD_ID)
        self.assertEqual([(p.id, p.sid) for p in link.inbox], [(subs[0], old), (subs[1], old)])
        self.assertEqual([s["sid"] for s in self.sessions()], [THREAD_ID])
        # 还没交给 AI：服务那边先留着，跟着换到真编号的队列（2026-12-30），用临时编号确认也认
        self.assertEqual((self.app.bridge.queues[old], self.app.bridge.queues[THREAD_ID]), ([], subs))
        for mid, sub in zip((1, 2), subs):
            self.run_wait(srv, mid)
            self.assertIn(sub, text_of(out.msgs[-1]))
        self.assertEqual(self.queue_becomes(THREAD_ID, []), [])
        self.assertEqual(self.app.bridge.queues[old], [])

    def test_connect_first_takes_pages_waiting_under_the_conversation_sid(self):
        """重开对话后第一次调的就是 ink_connect：服务那边留在这个对话编号名下的页，先取到手边再数（不然会说「没有排着的页」）；
        AI 就在这一轮里，这几页不另排叫醒消息；数完以后再到的页照常叫醒。"""
        cmd = self.fake_codex()
        opts = mcp_server.options(["--url", self.base, "--cwd", str(self.proj), "--ai", "Codex", "--codex", str(cmd)])
        out = FlakyOut()
        srv = mcp_server.McpServer(opts, inp=io.BytesIO(b""), out=out)
        link = srv.link
        self.assertTrue(link.hello())  # 只登记、不开报到线程
        self.addCleanup(link.bye)
        self.app.bridge.hello(THREAD_ID, "paper", str(self.proj), ai="Codex")  # 上一次开着时留下的登记和一页
        left = self.send_page(THREAD_ID)
        ev = threading.Event()
        link.tool_started(ev, USER_META, "ink_connect")
        srv.run_tool(1, "1", ev, {"name": "ink_connect", "arguments": {}})
        self.assertEqual(link.sid, THREAD_ID)
        self.assertIn("手边排着 1 页", text_of(out.msgs[-1]))
        self.assertEqual([p.id for p in link.inbox], [left])
        self.assertEqual(link.connecting, set())
        self.assertFalse(link.deferred)
        self.assertIsNone(link.wake_pending)
        self.until(lambda: self.calls_to(cmd) == [["--version"]], "没查 Codex 的版本")
        time.sleep(0.5)
        self.assertEqual(self.calls_to(cmd), [["--version"]])  # 没为取到手边的那一页排叫醒消息
        self.assertEqual(self.j("POST", "/api/notebook/addpage?nb=scratch", b"")[0], 200)
        later = self.send_page(THREAD_ID, page=1)
        self.assertTrue(link.tick())
        self.until(lambda: len(self.calls_to(cmd)) == 2, "数完以后到的页没叫醒")
        for mid, sub in zip((2, 3), (left, later)):
            self.run_wait(srv, mid)
            self.assertIn(sub, text_of(out.msgs[-1]))
        self.assertEqual(self.queue_becomes(THREAD_ID, []), [])

    def test_unrecognized_meta_keeps_the_temporary_registration(self):
        srv, _ = self.inproc("--wake", "off", "--ai", "")
        sid = srv.link.sid
        agy_key = mcp_server.AGY_CONV_KEY
        for client, extra in (("gemini-cli-mcp-client", [USER_META, {agy_key: AGY_CONV_ID}]),
                              ("codex-mcp-client", [{agy_key: AGY_CONV_ID}]),
                              ("antigravity-client", [USER_META, {agy_key: "bad", "threadId": THREAD_ID}]),
                              ("my-agent", [{agy_key: AGY_CONV_ID}])):
            with self.subTest(client=client):
                srv.initialize(1, {"clientInfo": {"name": client}})
                self.assertTrue(srv.link.hello())
                with mock.patch.object(srv.link.bridge, "call", wraps=srv.link.bridge.call) as calls:
                    for meta in [None, {"threadId": THREAD_ID + "&", agy_key: 12}, *extra]:
                        params = {"name": "ink_show"}
                        if meta is not None:
                            params["_meta"] = meta
                        srv.handle({"method": "tools/call", "id": 2, "params": params})
                        self.until(lambda: not srv.link.active_calls, "工具没结束")
                    self.assertEqual([c.args[1] for c in calls.call_args_list if not c.args[1].startswith("/bridge/poll?")], [])
                self.assertEqual([s["sid"] for s in self.sessions()], [sid])
                self.assertEqual(srv.link.sid, sid)

    def test_parallel_calls_switch_once_while_a_poll_is_arriving(self):
        srv, out = self.inproc("--wake", "off")
        link = srv.link
        old = link.sid
        polled, resume = threading.Event(), threading.Event()
        real_poll = self.app.bridge.poll_queues  # 服务回 /bridge/poll 走的是这一个（pop 也是它）

        def pause_poll(sids, lease=False, wait=0.0, **kw):
            got = real_poll(sids, lease, wait, **kw)
            if got[1]:
                polled.set()  # 服务取出了旧队列的一页，报到线程还没收到回话
                resume.wait(8)
            return got

        with mock.patch.object(self.app.bridge, "poll_queues", side_effect=pause_poll), \
                mock.patch.object(link.bridge, "call", wraps=link.bridge.call) as calls:
            sub = self.send_page(old)
            self.assertTrue(polled.wait(8), "没从旧队列取页")
            try:
                srv.handle({"method": "tools/call", "id": 1, "params": {"name": "ink_wait", "_meta": USER_META}})
                srv.handle({"method": "tools/call", "id": 2, "params": {"name": "ink_snapshot", "_meta": {"threadId": AGY_CONV_ID}}})
                srv.handle({"method": "ping", "id": 3})
                self.assertIn({"jsonrpc": "2.0", "id": 3, "result": {}}, out.msgs)
                self.assertEqual(len(link.active_calls), 1)
                rejected = next(m["result"] for m in out.msgs if m.get("id") == 2)
                self.assertTrue(rejected["isError"])
                self.assertIn("另一个 Codex 对话", rejected["content"][0]["text"])
            finally:
                resume.set()
            self.until(lambda: not link.active_calls, "两次工具调用没结束")
            self.assertIn(sub, text_of(next(m for m in out.msgs if m["id"] == 1)))
            self.assertEqual(self.queue_becomes(old, []), [])
            changes = [(c.args[1], c.args[2]["sid"]) for c in calls.call_args_list
                       if c.args[1] in ("/bridge/bye", "/bridge/hello", "/bridge/snapshot")]
            self.assertEqual(changes, [("/bridge/bye", old), ("/bridge/hello", THREAD_ID)])
        self.assertEqual([s["sid"] for s in self.sessions()], [THREAD_ID])
        self.assertEqual(link.thread_id, THREAD_ID)  # 不能叫醒另一个对话

    def test_late_initialize_and_unknown_poll_use_the_current_sid(self):
        c = self.client("--wake", "off")
        c.tool("ink_snapshot", meta=USER_META)  # 还没握手，认不出客户端时也用 threadId
        self.assertEqual([(s["sid"], s["ai"]) for s in self.sessions()], [(THREAD_ID, "AI")])
        c.handshake()
        self.until(lambda: self.app.author_of(THREAD_ID).get("ai") == "Codex", "握手后没有更新 AI 名字")
        self.app.bridge.bye(THREAD_ID)  # 下一次报到会收到和服务重启后一样的 unknown
        self.until(lambda: [s["sid"] for s in self.sessions()] == [THREAD_ID], "重新登记没有用原对话编号")
        self.assertEqual(self.app.author_of(THREAD_ID)["ai"], "Codex")
        c.tool("ink_snapshot", meta={"threadId": AGY_CONV_ID})
        self.assertEqual([s["sid"] for s in self.sessions()], [THREAD_ID])
        c.close()
        self.assertIn("别的对话编号", "".join(c.err))
        for sid in (THREAD_ID, AGY_CONV_ID):
            self.assertNotIn(sid, c.everything().lower())

    def test_two_clients_on_the_same_sid_can_receive_the_page_twice(self):
        srv, out = self.inproc("--wake", "off")
        srv.handle({"method": "tools/call", "id": 1, "params": {"name": "ink_snapshot", "_meta": USER_META}})
        self.until(lambda: not srv.link.active_calls, "第一个客户端没登记完")
        sub = self.send_page(THREAD_ID)
        self.until(lambda: bool(srv.link.inbox), "页没到第一个客户端手边")
        with mock.patch.object(srv.link, "tick"):  # 控制报到的先后：接下来让另一个进程取
            c = self.client("--wake", "off")
            c.handshake()
            self.assertIn("还没有新的投递", text_of(c.tool("ink_wait", {"timeout": 1}, meta=USER_META)))
            self.assertEqual(self.app.bridge.queues[THREAD_ID], [sub])
            with self.app.bridge.cond:
                self.app.bridge.leases[sub] -= server.LEASE_S  # 等同于第一页拿走了约 30 秒还没确认
            self.assertIn(sub, text_of(c.tool("ink_wait", {"timeout": 8}, meta=USER_META)))
            self.assertEqual(self.queue_becomes(THREAD_ID, []), [])
            self.run_wait(srv, 2)
            self.assertIn(sub, text_of(out.msgs[-1]))

    def test_sid_is_chosen_even_when_service_is_down(self):
        port = free_port()
        c = self.client("--wake", "off", url=f"http://127.0.0.1:{port}")
        c.handshake()
        r = c.tool("ink_snapshot", meta=USER_META)
        self.assertTrue(r["result"]["isError"])
        self.assertIn("草稿纸服务没有运行", text_of(r))
        with server.Server(("127.0.0.1", port), server.Handler) as httpd:
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                s = self.session_of(timeout=15)
                self.assertIsNotNone(s)
                self.assertEqual([x["sid"] for x in self.sessions()], [THREAD_ID])
            finally:
                c.close()
                httpd.shutdown()

    # ------------------------------------------------------------ ink_wait：等平板交来的页
    def test_wait_gets_the_page_with_its_image_and_the_rules_once(self):
        c, s = self.connected()
        sid = s["sid"]
        sub = self.send_page(sid)
        r = c.tool("ink_wait", {"timeout": 20})
        self.assertNotIn("isError", r["result"])
        text = text_of(r)
        self.assertTrue(text.startswith(mcp_server.RULES_HEAD), text[:80])     # 第一次：固定规则附在前面
        self.assertIn("## 手写草稿纸（inkpad）", text)
        self.assertIn("【草稿纸】我在平板上写了一些东西发给你。", text)
        self.assertIn(f'写回用 ink_reply（submission="{sub}"）。', text)
        self.assertNotIn("mcp__inkpad__", text)
        self.assertNotIn("Read", text)
        self.assertIn("附在这条结果后面", text)
        imgs = images_of(r)
        crop = self.app.data / "submissions" / sub / "crop.jpg"
        self.assertEqual(len(imgs), 1, [i["mimeType"] for i in imgs])
        self.assertEqual(imgs[0]["mimeType"], "image/jpeg")
        self.assertEqual(base64.b64decode(imgs[0]["data"]), crop.read_bytes())  # 附的就是这一页的图
        self.assertIn(str(crop), text)                                          # 路径照样写着
        self.assertEqual(self.queue_becomes(sid, []), [])                      # 交给 AI 后确认收到了：服务那边删了
        # 第二页：不再附固定规则
        sub2 = self.send_page(sid)
        r2 = c.tool("ink_wait", {"timeout": 20})
        t2 = text_of(r2)
        self.assertTrue(t2.startswith("【草稿纸】"), t2[:80])
        self.assertNotIn("## 手写草稿纸", t2)
        self.assertIn(sub2, t2)
        self.assertEqual(len(images_of(r2)), 1)
        # 平板按钮上的进度：交出去是 delivered、reading；再来等下一页时上一页 done
        self.assertTrue({"delivered", "reading", "done"} <= self.app._rounds[sub], self.app._rounds[sub])
        t0 = time.time()                                                       # 「在看」是结果写出去之后才报的，比回话晚一点点
        while "reading" not in self.app._rounds[sub2] and time.time() - t0 < 5:
            time.sleep(0.05)
        self.assertTrue({"delivered", "reading"} <= self.app._rounds[sub2])
        self.assertNotIn("done", self.app._rounds[sub2])

    def test_wait_with_nothing_comes_back_in_time(self):
        c, s = self.connected()
        t0 = time.time()
        r = c.tool("ink_wait", {"timeout": 2})
        took = time.time() - t0
        self.assertLess(took, 8)
        self.assertNotIn("isError", r["result"])
        self.assertTrue(text_of(r).startswith("还没有新的投递（等了 2 秒）。要接着等就再调一次 ink_wait"), text_of(r))

    def test_page_that_arrives_while_nobody_waits_is_kept_and_given_once(self):
        """lease / ack 和插件一样：取到了先放着（不确认），平板按钮写「排队中」；服务 30 秒没确认再给一次也不重复交；ink_wait 来时交、确认。"""
        c, s = self.connected()
        sid = s["sid"]
        sub = self.send_page(sid)
        t0 = time.time()
        while sub not in self.app.bridge.leases and time.time() - t0 < 10:
            time.sleep(0.1)
        self.assertIn(sub, self.app.bridge.leases)                             # 小程序取走了（lease）
        self.assertEqual(self.app.bridge.queues[sid], [sub])                   # 还没确认：服务留着
        t0 = time.time()                                                       # 取到以后才报「排队中」：等它报过来
        while "queued" not in self.app._rounds.get(sub, ()) and time.time() - t0 < 5:
            time.sleep(0.1)
        self.assertIn("queued", self.app._rounds[sub])                         # 没有 ink_wait 在等：「排队中」
        self.app.bridge.leases[sub] = 0                                        # 假装 30 秒过去了：服务会再给一次
        time.sleep(2.5)
        r = c.tool("ink_wait", {"timeout": 10})
        self.assertIn(sub, text_of(r))
        self.assertEqual(self.queue_becomes(sid, []), [])
        r2 = c.tool("ink_wait", {"timeout": 2})
        self.assertIn("还没有新的投递", text_of(r2))                            # 没有交第二遍

    def test_wait_discards_withdrawn_page_already_in_inbox(self):
        srv, out = self.inproc("--wake", "off")
        sid = srv.link.sid
        old = self.send_page(sid)
        self.until(lambda: any(item.id == old for item in srv.link.inbox), "旧页还没取到")
        new = self.send_page(sid)
        self.run_wait(srv, 1)
        self.assertIn(new, text_of(out.msgs[-1]))
        self.assertNotIn(old, text_of(out.msgs[-1]))
        self.assertNotIn("reading", self.app._rounds[old])
        self.assertEqual(self.queue_becomes(sid, []), [])

    def test_page_withdrawn_while_attaching_images_is_not_written(self):
        srv, out = self.inproc("--wake", "off")
        sid = srv.link.sid
        old = self.send_page(sid)
        attach = mcp_server.attach_images
        new = []

        def replace_during_attach(text, subdir, *rest):  # rest：语言（2026-12-13 加的）
            new.append(self.send_page(sid))
            return attach(text, subdir, *rest)

        with mock.patch.object(mcp_server, "attach_images", side_effect=replace_during_attach):
            self.run_wait(srv, 1)
        self.assertIn("已被收回或改发", text_of(out.msgs[-1]))
        self.assertNotIn(old, text_of(out.msgs[-1]))
        self.assertFalse(images_of(out.msgs[-1]))
        self.assertNotIn(old, srv.link.held)
        self.assertNotIn("delivered", self.app._rounds[old])
        self.run_wait(srv, 2)
        self.assertIn(new[0], text_of(out.msgs[-1]))
        self.assertTrue(text_of(out.msgs[-1]).startswith(mcp_server.RULES_HEAD))

    def test_cancelled_wait_does_not_lose_the_next_page(self):
        c, s = self.connected()
        c.send({"jsonrpc": "2.0", "id": 900, "method": "tools/call", "params": {"name": "ink_wait", "arguments": {"timeout": 30}}})
        time.sleep(1)
        c.notify("notifications/cancelled", {"requestId": 900, "reason": "test"})
        time.sleep(1)
        sub = self.send_page(s["sid"])
        time.sleep(3)
        self.assertIsNone(c.wait_msg(lambda m: m.get("id") == 900, 0.5))       # 取消了的那次不回话
        self.assertEqual(self.app.bridge.queues[s["sid"]], [sub])              # 也没被它拿走确认掉
        r = c.tool("ink_wait", {"timeout": 10})
        self.assertIn(sub, text_of(r))                                          # 下一次照样收到

    # ---- 页要真的写给了客户端才向服务确认（2026-11-18 审查后加：原来一拿到就确认，这时取消或写不出去，这一页就丢了）
    def test_page_is_not_confirmed_when_the_result_cannot_be_written(self):
        srv, out = self.inproc()
        sid = srv.link.sid
        sub = self.send_page(sid)
        out.broken = True                                                       # 客户端那头的管道断了
        self.run_wait(srv, 1)
        self.assertEqual(out.msgs, [])
        time.sleep(0.3)
        self.assertEqual(self.app.bridge.queues[sid], [sub])                   # 没确认：服务那边还留着
        self.assertEqual((list(srv.link.held), [x[0] for x in srv.link.inbox], sub in srv.link.handed), ([], [sub], False))
        self.assertFalse(srv.tools.rules_given)                                # 固定规则也没送到：下次再附
        self.app.bridge.leases[sub] = 0                                        # 服务 30 秒没等到确认再给一次：不重复放
        time.sleep(2.5)
        self.assertEqual([x[0] for x in srv.link.inbox], [sub])
        out.broken = False
        self.run_wait(srv, 2)
        text = "".join(c.get("text", "") for c in out.msgs[-1]["result"]["content"])
        self.assertEqual(out.msgs[-1]["id"], 2)
        self.assertTrue(text.startswith(mcp_server.RULES_HEAD), text[:60])
        self.assertIn(sub, text)                                                # 这回交到了，就是那一页
        self.assertEqual(self.queue_becomes(sid, []), [])                      # 交到了才确认
        self.assertIn("reading", self.app._rounds[sub])

    def test_page_is_given_again_when_the_call_was_cancelled_after_it_was_taken(self):
        srv, out = self.inproc()
        sid = srv.link.sid
        sub = self.send_page(sid)
        real = srv.call_tool

        def cancelled_late(name, args, ev):                                     # 页已经拿到手、还没写出去时，客户端取消了这次调用
            r = real(name, args, ev)
            ev.set()
            return r

        srv.call_tool = cancelled_late
        self.run_wait(srv, 1)
        srv.call_tool = real
        self.assertEqual(out.msgs, [])                                          # 取消了的不回话
        time.sleep(0.3)
        self.assertEqual(self.app.bridge.queues[sid], [sub])                   # 也没确认掉
        self.assertNotIn("reading", self.app._rounds.get(sub, ()))
        self.run_wait(srv, 2)
        self.assertIn(sub, "".join(c.get("text", "") for c in out.msgs[-1]["result"]["content"]))
        self.assertEqual(self.queue_becomes(sid, []), [])
        self.run_wait(srv, 3, timeout=1)
        self.assertIn("还没有新的投递", out.msgs[-1]["result"]["content"][0]["text"])   # 只交一遍

    def test_card_answer_that_missed_a_cancelled_call_comes_with_the_next_wait(self):
        """用户在卡片上答了、服务把回答给了小程序，可那次调用已经被客户端取消：回答存下来，下次 ink_wait 交（服务不会再给第二遍）。"""
        srv, out = self.inproc()
        srv.settle(mcp_server.Out("用户选了：先推公式", keep=True), True)       # 送到了的：不存
        self.assertEqual(srv.link.inbox, [])
        srv.settle(mcp_server.Out("用户选了：先推公式", keep=True), False)      # 没送到：存下
        srv.settle(mcp_server.Out("用户还没答（卡片留在平板上）"), False)        # 不是回答（服务以后会经投递给）：不存
        self.assertEqual(len(srv.link.inbox), 1)
        self.run_wait(srv, 1)
        text = out.msgs[-1]["result"]["content"][0]["text"]
        self.assertIn(mcp_server.LATE_HEAD, text)
        self.assertIn("用户选了：先推公式", text)
        self.assertEqual((srv.link.inbox, srv.link.held), ([], {}))
        # 等卡片的那一段说得出「用户答了没有」：答了的才标 keep
        link = srv.link
        real = link.bridge.call
        try:
            link.bridge.call = lambda *a, **k: mcp_server.Reply(True, {"text": "用户选了：B"})
            self.assertEqual(srv.tools.wait_card("/bridge/ask-wait", "x", "还没答", threading.Event()), ("用户选了：B", True))
            link.bridge.call = lambda *a, **k: mcp_server.Reply(True, {})
            self.assertEqual(srv.tools.wait_card("/bridge/ask-wait", "x", "还没答", threading.Event()), ("还没答", False))
        finally:
            link.bridge.call = real

    def test_url_keeps_only_scheme_host_port(self):
        """把平板用的带访问码的地址整个填进来：只留 http://主机:端口；写得不像地址的不启动，报错的话里不带填的那串。"""
        o = mcp_server.options(["--url", "http://127.0.0.1:8765/?code=ABCD1234#x"])
        self.assertEqual(o.url, "http://127.0.0.1:8765")
        self.assertEqual(mcp_server.options(["--url", "http://user:ABCD1234@localhost:9000/path"]).url, "http://localhost:9000")
        self.assertEqual(mcp_server.options(["--url", " http://127.0.0.1:8765/ "]).url, "http://127.0.0.1:8765")
        for bad in ("127.0.0.1:8765/?code=ABCD1234", "ftp://127.0.0.1/?code=ABCD1234", "http://:99999/?code=ABCD1234", "ABCD1234"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
                mcp_server.options(["--url", bad])
            self.assertNotIn("ABCD1234", err.getvalue(), bad)
            self.assertIn("http://主机:端口", err.getvalue(), bad)

    # ------------------------------------------------------------ 用假的 Codex 试叫醒
    def fake_codex(self, version="0.170.0", code=0, queue_delay=0, warning=""):
        folder = self.proj / "假的 Codex" / version
        folder.mkdir(parents=True)
        (folder / "queue-code").write_text(str(code), encoding="ascii")
        program = folder / "record.py"
        program.write_text(
            "import json, sys, time\nfrom pathlib import Path\n"
            "folder = Path(__file__).parent\n"
            "with (folder / 'args.jsonl').open('a', encoding='utf-8') as f:\n"
            "    f.write(json.dumps(sys.argv[1:], ensure_ascii=False) + '\\n')\n"
            "if sys.argv[1:] == ['--version']:\n"
            f"    print('codex-cli {version}')\n"
            "else:\n"
            f"    print({warning!r}, file=sys.stderr)\n"
            f"    time.sleep({queue_delay})\n"
            "    sys.exit(int((folder / 'queue-code').read_text(encoding='ascii')))\n", encoding="utf-8")
        if os.name == "nt":
            cmd = folder / "codex.cmd"
            env = mock.patch.dict(os.environ, {"INKPAD_TEST_PYTHON": sys.executable})
            env.start()
            self.addCleanup(env.stop)
            cmd.write_bytes(b'@"%INKPAD_TEST_PYTHON%" "%~dp0record.py" %*\r\n')
        else:
            cmd = folder / "codex"
            cmd.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(program))} \"$@\"\n", encoding="utf-8")
            cmd.chmod(0o755)
        return cmd

    def calls_to(self, cmd):
        record = cmd.parent / "args.jsonl"
        return [json.loads(line) for line in record.read_text("utf-8").splitlines()] if record.exists() else []

    def until(self, pred, why, timeout=8):
        end = time.monotonic() + timeout
        while not pred():
            if time.monotonic() >= end:
                self.fail(why)
            time.sleep(0.05)

    def test_wake_follows_tablet_language_switched_after_connect(self):
        """2026-12-14（审查 A）：Codex 连上时是中文，平板后来换成英文、交页：叫醒的话和页一样是英文（取到页时记下服务回的 aiLang）。"""
        cmd = self.fake_codex()
        c, _ = self.connected("--codex", str(cmd))
        self.assertIn("已接上草稿纸", text_of(c.tool("ink_connect", meta=USER_META)))
        self.app.bridge.tablet_lang = "en"
        self.send_page(THREAD_ID)
        self.until(lambda: len(self.calls_to(cmd)) >= 2, "No wake message")
        self.assertIn(mcp_server.EN["WAKE_MESSAGE"], self.calls_to(cmd)[1][2])

    def test_page_marker_wins_over_poll_ailang(self):
        """2026-12-14（审查 A、C）：几台平板时，poll 回话里的 aiLang 是这一刻的（可能跟着另一台中文平板），页是按交它的那台拼的：
        取到页时先认页开头的标记，叫醒的话、结尾跟页一致。"""
        srv, _ = self.inproc("--wake", "off")
        real = srv.link.bridge.call

        def other_tablet_said_zh(method, path, body=None, timeout=30.0):
            r = real(method, path, body, timeout)
            if path.startswith("/bridge/poll") and isinstance(r.data.get("submission"), dict):
                r.data["aiLang"] = "zh"
            return r
        srv.link.bridge.call = other_tablet_said_zh
        self.app.bridge.tablet_lang = "en"
        sid = srv.link.sid
        self.send_page(sid)
        self.until(lambda: srv.link.inbox, "No page")
        self.assertTrue(srv.link.inbox[0].text.startswith("[ThinkPaper"), srv.link.inbox[0].text[:30])
        self.assertEqual(srv.link.server_lang, "en")

    def test_language_is_local_and_switchable(self):
        """2026-12-13 改了次序：这个对话明说的（ink_connect 的 language，报进 hello）→ 服务回话里的 aiLang → zh。
        不带 language 的再连一次沿用上次明说的；从没明说过的跟服务（这里服务跟平板）。"""
        srv, _ = self.inproc("--wake", "off")
        connect = srv.tools.ink_connect
        session = lambda: self.app.bridge.sessions[srv.link.sid]  # noqa: E731
        self.app.bridge.tablet_lang = "en"  # 从没明说过：跟服务
        self.assertIn("You can end this turn.", connect({}, threading.Event()).text)
        self.assertIsNone(srv.link.language)
        self.assertIsNone(session()["lang"])
        self.app.bridge.tablet_lang = "zh"
        self.assertIn("这一轮可以结束。", connect({}, threading.Event()).text)
        for args, suffix, said in [({"language": "en"}, "You can end this turn.", "en"),
                                   ({}, "You can end this turn.", "en"),  # 沿用上次明说的，平板是中文也一样
                                   ({"language": "zh"}, "这一轮可以结束。", "zh")]:
            result = connect(args, threading.Event()).text
            self.assertIn(suffix, result)
            self.assertEqual(session()["lang"], said)  # 明说的报进了 hello
            if said == "en":
                self.assertEqual(srv.link.message("WAKE_MESSAGE"), mcp_server.EN["WAKE_MESSAGE"])
                self.assertEqual(mcp_server.WAKE_MESSAGE[:5], "【草稿纸】")
        with self.assertRaises(mcp_server.ToolError):
            connect({"language": "invalid"}, threading.Event())
        self.assertEqual(srv.link.language, "zh")

    def test_language_before_connect_comes_from_ping(self):
        """initialize 的 instructions、tools/list 在 ink_connect 之前：按服务 /bridge/ping 的 aiLang；连不上就是中文，等得很短。"""
        srv, _ = self.inproc("--wake", "off")
        self.app.bridge.tablet_lang = "en"
        self.assertEqual(srv.link.startup_lang(), "en")
        with mock.patch.object(mcp_server, "tools", wraps=mcp_server.tools) as tools, \
                mock.patch.object(mcp_server, "instructions", wraps=mcp_server.instructions) as instr:
            srv.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/list", "params": {}})
            srv.handle({"jsonrpc": "2.0", "id": 8, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
        tools.assert_called_once_with("en")
        instr.assert_called_once_with("en")
        self.assertEqual(mcp_server.tools("zh"), mcp_server.TOOLS)
        self.assertEqual([t["name"] for t in mcp_server.tools("en")], mcp_server.TOOL_NAMES)
        srv.link.language = "zh"  # 明说过的压过服务，不再问
        with mock.patch.object(srv.link.bridge, "call") as call:
            self.assertEqual(srv.link.startup_lang(), "zh")
        call.assert_not_called()
        dead = mcp_server.Link(mcp_server.Bridge(f"http://127.0.0.1:{free_port()}"), "x", "paper", str(self.proj), "Codex")
        t0 = time.monotonic()
        self.assertEqual(dead.startup_lang(), "zh")
        self.assertLess(time.monotonic() - t0, 3)

    def test_english_notification(self):
        cmd = self.fake_codex()
        c, _ = self.connected("--codex", str(cmd))
        result = text_of(c.tool("ink_connect", {"language": "en"}, meta=USER_META))
        self.assertIn("ThinkPaper is connected", result)
        self.assertIn("No pages are waiting now", result)
        sub = self.send_page(THREAD_ID)
        self.until(lambda: len(self.calls_to(cmd)) >= 2, "No wake message")
        message = self.calls_to(cmd)[1][2]
        self.assertTrue(message.isascii())
        self.assertIn("ink_wait", message)
        self.assertIn("ink_reply", message)
        self.assertIn("1 page is waiting", text_of(c.tool("ink_connect", meta=USER_META)))  # 12-14 起单复数分开（审查 E）

        page = text_of(c.tool("ink_wait", meta=QUEUE_META))
        self.assertIn(sub, page)
        self.assertIn("Use English on the page", page)
        args = {"submission": sub, "items": [{"type": "note", "anchor": "g2", "text": "Correct."}]}
        self.assertIn("Written to ThinkPaper", text_of(c.tool("ink_reply", args, meta=QUEUE_META)))

    def test_wake_queue_and_drain(self):
        cmd = self.fake_codex()
        c, _ = self.connected("--codex", str(cmd))
        self.assertEqual(self.calls_to(cmd), [])  # 握手不查版本
        t0 = time.monotonic()
        self.assertEqual(text_of(c.tool("ink_wait", meta=USER_META)), mcp_server.CONNECTED)
        self.assertLess(time.monotonic() - t0, 5)  # 默认等待 45 秒
        sid = THREAD_ID
        self.assertTrue(text_of(c.tool("ink_connect", meta=USER_META)).endswith(
            "现在没有排着的页。之后用户点「AI」交来的页，会有一条以【草稿纸】开头的新消息叫你调 ink_wait 取。这一轮可以结束。"))
        sub = self.send_page(sid)
        args = ["queue", "--thread=" + THREAD_ID, "--message=" + mcp_server.WAKE_MESSAGE, "--resume"]
        self.until(lambda: len(self.calls_to(cmd)) >= 2, "没排叫醒消息")
        self.assertEqual(self.calls_to(cmd), [["--version"], args])  # 逐字核对，包含经 .cmd 传到脚本里的中文
        self.assertNotIn(sub, args[2])
        self.assertNotIn("之前的批注", args[2])
        self.assertIn("【草稿纸】", args[2])
        self.assertEqual(self.app.bridge.queues[sid], [sub])
        self.assertNotIn("delivered", self.app._rounds[sub])
        self.app.bridge.leases[sub] = 0
        self.until(lambda: self.app.bridge.leases[sub] > 0, "没重新取这条 lease")
        self.assertTrue(text_of(c.tool("ink_connect", meta=USER_META)).endswith(
            "手边排着 1 页：现在调 ink_wait 取（会马上返回），照规则看、用 ink_reply 写回；取完就结束这一轮。"))
        self.assertEqual(self.j("POST", "/api/notebook/addpage?nb=scratch", b"")[0], 200)
        sub2 = self.send_page(sid, page=1)
        self.until(lambda: "queued" in self.app._rounds[sub2], "第二页没排队")
        self.assertEqual(self.calls_to(cmd), [["--version"], args])
        self.assertTrue(c.tool("ink_show", meta=QUEUE_META)["result"]["isError"])  # 看别的工具还没有取页
        self.assertEqual(self.j("POST", "/api/notebook/addpage?nb=scratch", b"")[0], 200)
        sub3 = self.send_page(sid, page=2)
        self.until(lambda: "queued" in self.app._rounds[sub3], "第三页没排队")
        # 「排队中」是先报给服务、再把页放到手边的（Link.tick）：只等到「排队中」就去取，取第一页时叫醒的记号清掉了，
        # 第三页这时才放到手边，会照规矩再叫醒一次，末尾那句就对不上（2026-12-30 整套里碰到过）。等三页都到了手边再取
        self.until(lambda: "".join(c.err).count("收到草稿纸交来的一页") == 3, "三页没都到手边")
        self.assertEqual(self.calls_to(cmd), [["--version"], args])
        for i, item in enumerate((sub, sub2, sub3)):
            r = c.tool("ink_wait", meta=QUEUE_META)
            self.assertIn(item, text_of(r))
            self.assertIn("之前的批注", text_of(r))
            self.assertEqual(base64.b64decode(images_of(r)[0]["data"]), (self.app.data / "submissions" / item / "crop.jpg").read_bytes())
            if i < 2:
                self.assertTrue(text_of(r).endswith(f"还有 {2-i} 条在等：回完这一条再调一次 ink_wait，马上返回。"))
        self.assertEqual(self.queue_becomes(sid, []), [])
        # 没过时把叫醒那边的日志带出来：叫醒的命令失败、超时，进程会写在 stderr 上
        wake_log = [x.strip() for x in c.err if "叫醒" in x or "Codex" in x or "收到草稿纸" in x]
        self.assertEqual(self.calls_to(cmd), [["--version"], args], wake_log)

    def test_wake_options_and_path(self):
        cmd = self.fake_codex()
        with mock.patch.dict(os.environ, {"PATH": str(cmd.parent), "INKPAD_WAKE": "off", "INKPAD_CODEX": str(cmd)}):
            self.assertEqual(mcp_server.find_codex(""), str(cmd))
            opts = mcp_server.options([])
            self.assertEqual((opts.wake, opts.codex), ("off", str(cmd)))
            opts = mcp_server.options(["--wake", "auto", "--codex", "另一个程序"])
            self.assertEqual((opts.wake, opts.codex), ("auto", "另一个程序"))

    def test_no_wake_for_exec_missing_meta_invalid_id_or_off(self):
        cmd = self.fake_codex()
        for meta, mode in ((dict(USER_META, **{"x-codex-turn-metadata": {"turn_trigger": "exec"}}), "auto"),
                           (None, "auto"), (dict(USER_META, threadId=THREAD_ID + "&"), "auto"), (USER_META, "off")):
            with self.subTest(meta=meta, mode=mode):
                c, _ = self.connected("--codex", str(cmd), "--wake", mode)
                t0 = time.monotonic()
                self.assertIn("还没有新的投递", text_of(c.tool("ink_wait", {"timeout": 1}, meta=meta)))
                self.assertGreaterEqual(time.monotonic() - t0, 0.9)
                sub = self.send_page(self.session_of()["sid"])
                self.until(lambda: "queued" in self.app._rounds[sub], "没取到页")
                self.assertIn(sub, text_of(c.tool("ink_wait", meta=meta)))
                self.assertEqual(self.calls_to(cmd), [])
                c.close()

    def test_failed_wake_keeps_the_page(self):
        for version, code, log_text in (("0.148.0", 0, "版本太旧"), ("missing", 0, "没找到 Codex"), ("0.149.0", 9, "退出码 9")):
            with self.subTest(version=version):
                cmd = self.proj / "不存在" / "codex.cmd" if version == "missing" else self.fake_codex(version, code)
                c, _ = self.connected("--codex", str(cmd))
                r = c.tool("ink_wait", {"timeout": 1}, meta=USER_META)
                self.assertIn("已接上" if code else "还没有新的投递", text_of(r))
                sub = self.send_page(THREAD_ID)
                self.until(lambda: any(log_text in line for line in c.err), "没有记录失败")
                self.until(lambda: "queued" in self.app._rounds[sub], "没报排队中")
                self.assertEqual(self.app.bridge.queues[THREAD_ID], [sub])
                self.assertNotIn("delivered", self.app._rounds[sub])
                self.assertIn(sub, text_of(c.tool("ink_wait", meta=USER_META)))
                calls = self.calls_to(cmd)
                if code:
                    self.assertEqual(calls[1:], [["queue", "--thread=" + THREAD_ID, "--message=" + mcp_server.WAKE_MESSAGE]])
                else:
                    self.assertEqual(calls, [] if version == "missing" else [["--version"]])
                c.close()

    def test_connect_does_not_promise_wake_with_missing_cli(self):
        c, _ = self.connected("--codex", str(self.proj / "missing.exe"))
        status = text_of(c.tool("ink_connect", meta=USER_META))
        self.assertIn("检查路径和版本", status)
        self.assertIn("看草稿纸", status)
        self.assertNotIn("新消息叫你", status)

    def test_resume_warning_keeps_one_reminder_and_both_pages(self):
        cmd = self.fake_codex(warning="Warning: message was queued, but could not resume thread PRIVATE")
        c, _ = self.connected("--codex", str(cmd))
        c.tool("ink_connect", meta=USER_META)
        first = self.send_page(THREAD_ID)
        self.until(lambda: any("提醒已排队" in line for line in c.err), "没有识别恢复警告")
        self.assertNotIn("没能恢复", text_of(c.tool("ink_connect", meta=USER_META)))
        c.tool("ink_snapshot", meta=USER_META)
        self.assertEqual(self.j("POST", "/api/notebook/addpage?nb=scratch", b"")[0], 200)
        second = self.send_page(THREAD_ID, page=1)
        self.until(lambda: "queued" in self.app._rounds.get(second, ()), "后来的页没有排队")
        self.assertEqual(len(self.calls_to(cmd)), 2)
        self.assertEqual(self.app.bridge.queues[THREAD_ID], [first, second])
        for sub in (first, second):
            self.assertNotIn("delivered", self.app._rounds[sub])
            response = text_of(c.tool("ink_wait", meta=QUEUE_META))
            self.assertIn(sub, response)
            self.assertNotIn("没能恢复", response)
            self.until(lambda: "reading" in self.app._rounds[sub], "取页后没有进入在看")
            self.assertNotIn("unreachable", self.app._rounds[sub])
        self.assertEqual(self.queue_becomes(THREAD_ID, []), [])
        c.close()
        self.assertNotIn("PRIVATE", c.everything())

    def test_unrelated_stderr_is_not_resume_failure(self):
        cmd = self.fake_codex(warning="Warning: unrelated")
        c, _ = self.connected("--codex", str(cmd))
        c.tool("ink_connect", meta=USER_META)
        sub = self.send_page(THREAD_ID)
        self.until(lambda: len(self.calls_to(cmd)) == 2, "没叫醒")
        self.assertNotIn("没能恢复", text_of(c.tool("ink_wait", meta=QUEUE_META)))
        self.assertEqual(self.queue_becomes(THREAD_ID, []), [])
        self.assertNotIn("unreachable", self.app._rounds.get(sub, ()))

    def test_failed_queue_reports_unreachable_before_wait_takes_page(self):
        cmd = self.fake_codex(code=9)
        c, _ = self.connected("--codex", str(cmd))
        c.tool("ink_wait", meta=USER_META)
        sub = self.send_page(THREAD_ID)
        self.until(lambda: "unreachable" in self.app._rounds.get(sub, ()), "叫醒失败后服务没收到进展")
        self.assertEqual(self.app.bridge.queues[THREAD_ID], [sub])
        self.assertIn(sub, text_of(c.tool("ink_wait", meta=USER_META)))
        self.assertEqual(self.queue_becomes(THREAD_ID, []), [])

    def test_connect_remembers_refusal_until_queue_succeeds(self):
        cmd = self.fake_codex(code=9)
        c, _ = self.connected("--codex", str(cmd))

        def status():
            return text_of(c.tool("ink_connect", meta=USER_META))

        original = status()
        self.assertTrue(original.endswith(mcp_server.CONNECT_WAKE))
        sub = self.send_page(THREAD_ID)
        self.until(lambda: "unreachable" in self.app._rounds.get(sub, ()), "没报叫醒失败")
        queued = status()
        self.assertIn("手边排着 1 页", queued)
        taken = text_of(c.tool("ink_wait", meta=USER_META))
        self.assertIn(sub, taken)
        empty = status()
        self.assertIn("现在没有排着的页", empty)
        for reply in (queued, taken, empty):
            self.assertIn("没能叫醒这个对话", reply)
            self.assertIn("本机 Codex", reply)
            self.assertIn("看草稿纸", reply)
            self.assertNotIn("新消息叫你", reply)
        self.assertIn("没能叫醒这个对话", text_of(c.tool("ink_wait", {"timeout": 1}, meta=USER_META)))

        (cmd.parent / "queue-code").write_text("0", encoding="ascii")
        sub = self.send_page(THREAD_ID)
        self.until(lambda: len(self.calls_to(cmd)) == 3, "下一页没再试叫醒")
        self.until(lambda: "没能叫醒" not in status(), "排成功后仍报叫不醒")
        self.assertIn(sub, text_of(c.tool("ink_wait", meta=QUEUE_META)))
        self.assertEqual(status(), original)

    def test_work_id_warns_before_first_page_but_success_overrides_it(self):
        cmd = self.fake_codex()
        c, _ = self.connected("--codex", str(cmd))
        meta = dict(USER_META, threadId=THREAD_ID.replace("-7ab1-", "-8ab1-"))
        status = text_of(c.tool("ink_connect", meta=meta))
        self.assertIn("可能叫不醒", status)
        self.assertIn("看草稿纸", status)
        self.assertNotIn("新消息叫你", status)
        sub = self.send_page(meta["threadId"])
        self.until(lambda: len(self.calls_to(cmd)) == 2, "按编号提示后没试叫醒")
        self.until(lambda: "可能叫不醒" not in text_of(c.tool("ink_connect", meta=meta)), "编号提示盖过了叫醒结果")
        self.assertIn(sub, text_of(c.tool("ink_wait", meta=meta)))
        self.assertTrue(text_of(c.tool("ink_connect", meta=meta)).endswith(mcp_server.CONNECT_WAKE))

    def test_stashed_answer_wakes_and_active_wait_does_not(self):
        cmd = self.fake_codex("0.165.0")
        srv, out = self.inproc("--codex", str(cmd))
        link = srv.link
        real = mcp_server.run_codex
        with mock.patch.object(mcp_server, "run_codex") as run:
            start = threading.Event()
            # 把查版本停在半路，让第一次 ink_wait 确实等着，再把迟到回答放到手边。
            def delayed(path, args, **kw):
                start.wait(3)
                return real(path, args, **kw)

            run.side_effect = delayed
            srv.handle({"method": "tools/call", "id": 1, "params": {"name": "ink_wait", "_meta": USER_META}})
            self.until(lambda: link.waiters == 1, "ink_wait 没有开始等")
            srv.settle(mcp_server.Out("用户选了甲", keep=True), False)
            self.until(lambda: bool(out.msgs), "没马上交给正在等的调用")
            self.assertIn("用户选了甲", text_of(out.msgs[-1]))
            start.set()
            self.until(lambda: link.codex_version is not None, "没查完版本")
        self.assertEqual(self.calls_to(cmd), [["--version"]])
        srv.settle(mcp_server.Out("用户选了乙", keep=True), False)
        self.until(lambda: len(self.calls_to(cmd)) >= 2, "存下迟到回答没叫醒")
        self.assertEqual(self.calls_to(cmd)[1:], [["queue", "--thread=" + THREAD_ID, "--message=" + mcp_server.WAKE_MESSAGE]])
        self.run_wait(srv, 2)
        self.assertIn("用户选了乙", text_of(out.msgs[-1]))

    def test_wake_round_finishes_after_reply_and_quiet(self):
        cmd = self.fake_codex()
        c, _ = self.connected("--codex", str(cmd))
        c.tool("ink_wait", meta=USER_META)
        sub = self.send_page(THREAD_ID)
        self.until(lambda: "queued" in self.app._rounds[sub], "没报排队中")
        c.tool("ink_wait", meta=QUEUE_META)
        args = {"submission": sub, "items": [{"type": "note", "anchor": "g2", "text": "这一步对"}]}
        self.assertNotIn("isError", c.tool("ink_reply", args, meta=QUEUE_META)["result"])
        self.assertIn("replied", self.app._rounds[sub])
        time.sleep(6)
        self.assertTrue(c.tool("ink_show", meta=QUEUE_META)["result"]["isError"])
        time.sleep(7)
        self.assertNotIn("done", self.app._rounds[sub])
        self.until(lambda: "done" in self.app._rounds[sub], "安静下来后服务没收到 done", timeout=10)
        self.assertNotIn("isError", c.tool("ink_reply", args, meta=QUEUE_META)["result"])

    def test_queue_timeout_does_not_hold_up_poll_or_ack(self):
        cmd = self.fake_codex(queue_delay=6)
        srv, out = self.inproc("--codex", str(cmd))
        srv.handle({"method": "tools/call", "id": 1, "params": {"name": "ink_wait", "_meta": USER_META}})
        self.until(lambda: bool(out.msgs), "第一次调用没接上")
        sid = srv.link.sid
        self.assertEqual(text_of(out.msgs[-1]), mcp_server.CONNECTED)
        with mock.patch.object(mcp_server, "QUEUE_TIMEOUT_S", 4), mock.patch.object(mcp_server, "log") as log:
            first = self.send_page(sid)
            self.until(lambda: len(self.calls_to(cmd)) == 2, "没开始排消息")
            self.assertEqual(self.j("POST", "/api/notebook/addpage?nb=scratch", b"")[0], 200)
            second = self.send_page(sid, page=1)
            self.until(lambda: "queued" in self.app._rounds[second], "排消息时没有接着报到")
            self.assertIsNotNone(srv.link.wake_pending)
            self.until(lambda: srv.link.wake_pending is None, "超时没有结束这次叫醒")
            log.assert_any_call("排叫醒消息超时，投递留着")
        self.assertEqual(self.app.bridge.queues[sid], [first, second])
        self.run_wait(srv, 2)
        self.assertIn(first, text_of(out.msgs[-1]))
        self.assertEqual(self.app.bridge.queues[sid], [second])

    def test_pending_cards_tell_the_woken_conversation_to_stop(self):
        cmd = self.fake_codex()
        srv, out = self.inproc("--codex", str(cmd))
        srv.handle({"method": "tools/call", "id": 1, "params": {"name": "ink_wait", "_meta": USER_META}})
        self.until(lambda: bool(out.msgs), "没接上草稿纸")
        self.assertEqual(text_of(out.msgs[-1]), mcp_server.CONNECTED)

        def unanswered(method, path, *args, **kwargs):
            data = {"/bridge/confirm": {"id": "c", "tabletOnline": True}, "/bridge/ask": {"id": "q"},
                    "/bridge/edit": {"ask": "e"}, "/bridge/edit-wait": {"pending": True, "text": prompt.EDIT_PENDING}}
            return mcp_server.Reply(True, data.get(path, {}))

        with mock.patch.object(srv.link.bridge, "call", side_effect=unanswered):
            for name, args in (("ink_confirm", {"questions": [{"guess": "甲"}]}), ("ink_ask", {"question": "选哪一个？"}),
                               ("ink_edit", {"path": "测试文件"})):
                with self.subTest(name=name):
                    res, _, whole = srv.call_tool(name, args, threading.Event())
                    self.assertTrue(whole)
                    text = res["content"][0]["text"]
                    if name == "ink_confirm":  # 读不准手写的确认：没等到不停下，先按理解继续
                        self.assertIn(mcp_server.CONFIRM_GUESS + mcp_server.CONFIRM_WAKE, text)
                        self.assertNotIn("停在这里", text)
                    else:
                        self.assertIn(mcp_server.CARD_WAKE, text)
                    self.assertNotIn(mcp_server.CARD_WAIT, text)
                    if name == "ink_edit":
                        self.assertIn("带上 mode", text)

    def test_probe_finishes_after_reply_and_latest_call_can_switch_back_to_wait(self):
        cmd = self.fake_codex()
        srv, out = self.inproc("--codex", str(cmd))
        link = srv.link
        sub = self.send_page(link.sid)
        self.until(lambda: "queued" in self.app._rounds[sub], "没取到第一页")
        real = mcp_server.run_codex
        start = threading.Event()

        def delayed(path, args, **kw):
            start.wait(8)
            return real(path, args, **kw)

        def call(mid, name, args=None, meta=None):
            params = {"name": name, "arguments": args or {}}
            if meta is not None:
                params["_meta"] = meta
            srv.handle({"method": "tools/call", "id": mid, "params": params})
            self.until(lambda: any(m["id"] == mid for m in out.msgs), "工具没回话")
            return text_of(next(m for m in out.msgs if m["id"] == mid))

        with mock.patch.object(mcp_server, "run_codex", side_effect=delayed), mock.patch.object(mcp_server, "ROUND_IDLE_S", 0.1):
            self.assertIn(sub, call(1, "ink_wait", meta=USER_META))
            self.assertIn("已写到草稿纸", call(2, "ink_reply", {"submission": sub, "items": [{"type": "note", "text": "好"}]}, USER_META))
            self.assertIsNone(link.codex_version)
            # 查版本期间只有这次新到的要叫醒；之前取走的那一页要照常收尾。
            link.stash("测试卡片")
            self.until(lambda: not link.active_calls, "写回调用没收尾")
            deadline = link.done_after
            self.assertIsNotNone(deadline)
            self.assertIn("手边排着 1 页", call(6, "ink_connect", meta=USER_META))
            self.assertTrue(link.deferred)
            self.assertEqual(link.done_after, deadline)
            start.set()
            self.until(lambda: len(self.calls_to(cmd)) == 2, "查完版本没叫醒")
            self.until(lambda: "done" in self.app._rounds[sub], "查版本前的写回没收尾")
        self.assertIn("测试卡片", call(3, "ink_wait", meta=QUEUE_META))
        self.assertIn("还没有新的投递", call(4, "ink_wait", {"timeout": 1}))
        link.stash("之后的卡片")
        self.assertIn("之后的卡片", call(5, "ink_wait"))
        self.assertEqual(len(self.calls_to(cmd)), 2)

    # ------------------------------------------------------------ 写回、推页、整本检测
    def test_reply_lands_with_the_ai_as_author(self):
        c, s = self.connected()
        sub = self.send_page(s["sid"])
        c.tool("ink_wait", {"timeout": 20})
        r = c.tool("ink_reply", {"submission": sub, "items": [{"type": "note", "anchor": "g2", "text": "这一步对"},
                                                              {"type": "read", "anchor": "g2", "text": "F = m a"}]})
        self.assertNotIn("isError", r["result"], text_of(r))
        self.assertTrue(text_of(r).startswith("已写到草稿纸："), text_of(r))
        pend = self.j("GET", "/api/pending?nb=scratch&i=0")[1]
        entries = pend if isinstance(pend, list) else pend.get("items") or pend.get("pending") or []
        self.assertTrue(entries, pend)
        author = entries[-1]["author"]
        self.assertEqual((author["sid"], author["ai"], author["label"]), (s["sid"], "Codex", "paper"))
        # 写不成的：话照原样给 AI，标着出错
        bad = c.tool("ink_reply", {"submission": sub, "items": []})
        self.assertTrue(bad["result"].get("isError"))
        self.assertTrue(text_of(bad).startswith("没写成，这次的东西都没写到纸上："), text_of(bad))

    def test_show_resolves_relative_paths_and_marks_who_pushed(self):
        c, s = self.connected()
        png = self.proj / "图.png"
        import pymupdf as fitz
        fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 8, 8), 0).save(str(png))
        r = c.tool("ink_show", {"path": "图.png", "title": "示意"})          # 相对路径按这个对话的文件夹解析
        self.assertNotIn("isError", r["result"], text_of(r))
        self.assertIn("已推到平板：「示意」（「推送 · paper」第 1 页）", text_of(r))
        self.assertIn("用 ink_wait 收", text_of(r))
        nb = self.app.push_book_of(str(self.proj))
        self.assertTrue(nb)
        self.assertEqual(self.app.board_index(nb)["pages"][0]["by"]["ai"], "Codex")
        miss = c.tool("ink_show", {})
        self.assertTrue(miss["result"].get("isError"))
        self.assertEqual(text_of(miss), "缺少 path")

    def test_scan_attaches_the_page_images(self):
        c, s = self.connected()
        self.app.bridge.tablet_seen = 0  # 平板不在线：不用等它存盘
        t = 1_700_000_000_000
        self.put_page(0, [ts.stroke("a", t, 100, 100), ts.stroke("b", t + 500, 130, 100, red=True)])
        r = c.tool("ink_scan", {"nb": "scratch"})
        self.assertNotIn("isError", r["result"], text_of(r))
        text = text_of(r)
        self.assertTrue(text.startswith("【草稿纸·整本】"), text[:60])
        self.assertIn("各页的图按页的先后附在这条结果后面", text)
        self.assertNotIn("Read", text)
        self.assertNotIn("mcp__inkpad__", text)
        imgs = images_of(r)
        self.assertEqual([i["mimeType"] for i in imgs], ["image/png"])
        path = re.search(r"图：(\S+?\.png)", text).group(1)
        self.assertEqual(base64.b64decode(imgs[0]["data"]), Path(path).read_bytes())

    def test_other_tools_follow_the_plugin(self):
        """ink_ask（点选项、手写的图附在结果里）、ink_confirm、ink_snapshot（平板没开）、ink_import、ink_edit：调的接口和回的话照插件。"""
        c, s = self.connected()
        # 问话卡片：平板开着，用户点了一个选项
        self.app.bridge.tablet_seen = time.time()
        box = {}
        th = threading.Thread(target=lambda: box.update(r=c.tool("ink_ask", {"question": "先算哪一步？", "options": ["A", "B"]}, timeout=120)))
        th.start()
        t0 = time.time()
        while not self.app.bridge.asks and time.time() - t0 < 10:
            time.sleep(0.1)
        cid = next(iter(self.app.bridge.asks))
        self.assertEqual(self.app.bridge.asks[cid]["sid"], s["sid"])
        self.j("POST", "/api/ask-answer", {"id": cid, "choice": "B"})
        th.join(60)
        self.assertEqual(text_of(box["r"]), "我点了「B」。")
        # 手写回答：那张图附在结果里
        import pymupdf as fitz
        png = base64.b64encode(fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 6, 6), 0).tobytes("png")).decode()
        box.clear()
        th = threading.Thread(target=lambda: box.update(r=c.tool("ink_ask", {"question": "写下结果"}, timeout=120)))
        th.start()
        t0 = time.time()
        while len(self.app.bridge.asks) < 2 and time.time() - t0 < 10:
            time.sleep(0.1)
        cid2 = next(k for k in self.app.bridge.asks if k != cid)
        self.j("POST", "/api/ask-answer", {"id": cid2, "image": "data:image/png;base64," + png})
        th.join(60)
        r = box["r"]
        self.assertIn("看这张图（附在这条结果后面）", text_of(r))
        self.assertNotIn("Read", text_of(r))
        self.assertEqual([base64.b64decode(i["data"]) for i in images_of(r)], [base64.b64decode(png)])
        # 平板没开：问话卡片不发、确认卡片留在那一页、快照取不到
        self.app.bridge.tablet_seen = 0
        self.assertEqual(text_of(c.tool("ink_ask", {"question": "还在吗？"})), "平板现在没打开草稿纸，卡片没发出去：改在对话里问用户。")
        sub = self.send_page(s["sid"])
        c.tool("ink_wait", {"timeout": 20})
        conf = c.tool("ink_confirm", {"submission": sub, "questions": [{"anchor": "g2", "guess": "F = ma"}]})
        self.assertTrue(text_of(conf).startswith("平板现在没打开草稿纸：确认卡片已经留在那一页，用户打开后回答会出现在 ink_wait 等到的结果里。"), text_of(conf))
        snap = c.tool("ink_snapshot")
        self.assertTrue(snap["result"].get("isError"))
        self.assertEqual(text_of(snap), mcp_server.FETCH_FAILED.format(
            error="平板上没有打开草稿纸页面。请用户在平板上打开草稿纸再试；不用平板也想看纸上写了什么，可以改用 ink_scan 整本检测。"))
        # 导入（相对路径）、改文件前先调 ink_edit（带 mode 直接另存）
        (self.proj / "值日表.md").write_bytes("# 值日表\n\n- 周一：扫地\n".encode("utf-8"))
        imp = c.tool("ink_import", {"path": "值日表.md"})
        self.assertTrue(text_of(imp).startswith("已导入：《值日表"), text_of(imp))
        ed = c.tool("ink_edit", {"path": "值日表.md", "mode": "saveas"})
        self.assertNotIn("isError", ed["result"], text_of(ed))
        self.assertIn("已经另存了一份", text_of(ed))
        self.assertNotIn("mcp__inkpad__", text_of(ed))
        bad = c.tool("ink_edit", {"path": "值日表.md", "mode": "覆盖"})
        self.assertTrue(bad["result"].get("isError"))
        self.assertIn("mode 只能是 overwrite", text_of(bad))

    def test_images_outside_the_submissions_folder_are_not_attached(self):
        sub = self.app.data / "submissions"
        sub.mkdir(parents=True, exist_ok=True)
        inside = sub / "x" / "crop.png"
        inside.parent.mkdir()
        inside.write_bytes(b"\x89PNG fake")
        outside = self.app.data / "secret.png"
        outside.write_bytes(b"\x89PNG secret")
        text = f"- 这一页：{inside}（说明）\n- 别的：{sub}\\..\\secret.png（说明）\n- 又一遍：{inside}（重复的只附一次）"
        imgs, dropped = mcp_server.attach_images(text, str(sub))
        self.assertEqual([base64.b64decode(i["data"]) for i in imgs], [b"\x89PNG fake"])
        self.assertEqual(dropped, [])
        big = sub / "x" / "big.jpg"
        big.write_bytes(b"0" * (mcp_server.IMG_MAX + 1))
        imgs, dropped = mcp_server.attach_images(f"图：{big}（太大）", str(sub))
        self.assertEqual((imgs, [p for p, _ in dropped]), ([], [str(big)]))
        self.assertIn("没有附在结果里", mcp_server.dropped_note(dropped))

    # ------------------------------------------------------------ 服务没开、后开；坏输入；不漏访问码
    def test_service_down_gets_a_plain_answer_and_it_reconnects_later(self):
        port = free_port()
        c = self.client("--wait", "2", url=f"http://127.0.0.1:{port}")
        c.handshake()
        r = c.tool("ink_reply", {"items": [{"type": "note", "text": "x"}]})
        self.assertTrue(r["result"].get("isError"))
        self.assertIn("草稿纸服务没有运行", text_of(r))
        # 小程序是子进程、跑在这台电脑的系统上：说的是这个系统的那一句（两种系统各说什么，见下一项）
        self.assertEqual(text_of(r), mcp_server.OFFLINE if mcp_server.WINDOWS else mcp_server.OFFLINE_MAC_LINUX)
        self.assertEqual(c.tool("ink_connect")["result"], r["result"])
        w = c.tool("ink_wait")
        self.assertIn("草稿纸服务没有运行", text_of(w))
        self.assertEqual(c.request("ping")["result"], {})                      # 没崩
        # 服务开了：自己连上（每几秒试一次登记）
        httpd = server.Server(("127.0.0.1", port), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            s = self.session_of(timeout=15)
            self.assertIsNotNone(s, "服务开了以后没有自己连上")
            sub = self.send_page(s["sid"])
            r2 = c.tool("ink_wait", {"timeout": 10})
            self.assertIn(sub, text_of(r2))
        finally:
            c.close()
            httpd.shutdown()
            httpd.server_close()

    def test_service_down_says_how_to_start_it_on_each_system(self):
        """服务连不上时那一句按系统选：Windows 上逐字照旧（运行 start.bat），Mac、Linux 上在终端里运行 launch.py。两种系统各测一遍。"""
        tail = "启动以后这里会自己连上，到时再调一次就行；在那之前不用反复调。"
        srv, _ = self.inproc()
        for windows, want in ((True, "草稿纸服务没有运行（连不上）。请用户在电脑上启动它：运行草稿纸所在文件夹里 inkthink 文件夹中的 start.bat。" + tail),
                              (False, "草稿纸服务没有运行（连不上）。请用户在电脑上启动它：在终端里进到草稿纸所在文件夹里的 inkthink 文件夹，"
                                      "运行 .venv/bin/python launch.py。" + tail)):
            with self.subTest(windows=windows), mock.patch.object(mcp_server, "WINDOWS", windows), \
                 mock.patch.object(srv.tools, "ink_reply", side_effect=mcp_server.Offline()):
                res, _, whole = srv.call_tool("ink_reply", {"items": [{"type": "note", "text": "x"}]}, threading.Event())
                self.assertEqual((res, whole), ({"content": [{"type": "text", "text": want}], "isError": True}, False))

    def test_bad_input_does_not_kill_it(self):
        c = self.client()
        c.handshake()
        c.write(b"{this is not json\n")
        self.assertEqual(c.wait_msg(lambda m: m.get("id") is None and "error" in m)["error"]["code"], -32700)
        c.write(b"\xff\xfe not utf-8 \xc3\n")                                     # 坏的 UTF-8
        self.assertEqual(c.wait_msg(lambda m: m.get("id") is None and "error" in m)["error"]["code"], -32700)
        self.assertEqual(c.request("resources/list")["error"]["code"], -32601)  # 不认识的方法
        c.notify("notifications/whatever")                                      # 不认识的通知：不回话
        c.send([{"jsonrpc": "2.0", "id": 77, "method": "ping"}])               # 批量：不支持
        self.assertEqual(c.wait_msg(lambda m: m.get("id") is None and "error" in m)["error"]["code"], -32600)
        self.assertEqual(c.request("tools/call", {"name": "no_such_tool", "arguments": {}})["error"]["code"], -32602)
        r = c.request("tools/call", {"name": "ink_reply", "arguments": "不是对象"})
        self.assertTrue(r["result"]["isError"])
        self.assertEqual(c.request("ping")["result"], {})
        time.sleep(0.5)
        self.assertEqual([m for m in c.msgs if "id" not in m or m.get("id") is None], [])  # 通知没有招来回话
        self.assertIsNone(c.p.poll())

    def test_no_access_code_in_results_or_logs(self):
        c, s = self.connected()
        sub = self.send_page(s["sid"])
        c.tool("ink_wait", {"timeout": 20})
        c.tool("ink_reply", {"submission": sub, "items": [{"type": "note", "anchor": "g2", "text": "好"}]})
        c.tool("ink_snapshot")                                                 # 平板没开：回一句话
        c.close()
        out = c.everything()
        self.assertTrue(out)
        self.assertNotIn(self.app.code, out)
        self.assertNotIn("?k=", out)
        self.assertNotIn("<svg", out)

    def test_texts_for_other_ais(self):
        """给别的 AI 的文字：工具名去掉前缀；「用 Read 看」改说法；「作为一条新消息送来」改成经 ink_wait 收；给 Claude 的原文不动。"""
        msg = '【草稿纸】……\n\n先用 Read 看这两张图：\n- 这一页：X\n\n写回用 mcp__inkpad__ink_reply（submission="1"）。'
        out = mcp_server.for_ai(msg, attached=True)
        self.assertIn("先看这两张图（附在这条结果后面", out)
        self.assertIn('写回用 ink_reply（submission="1"）。', out)
        self.assertEqual(mcp_server.for_ai(msg), msg.replace("mcp__inkpad__", "").replace("用 Read ", ""))
        self.assertIn("由 ink_wait 交给你（以【草稿纸·回答】开头", mcp_server.for_ai(prompt.EDIT_PENDING))
        self.assertIn("mcp__inkpad__ink_reply", prompt.protocol())             # prompt.py 给 Claude 的原文没动
        self.assertIn("先用 Read 看消息里列的图", prompt.protocol())

    # ------------------------------------------------------------ Antigravity CLI（agy）识别、时限、取消、server/discover、对话编号、探针
    def test_agy_client_is_recognized_as_gemini_and_boundaries(self):
        for name in ("antigravity-client", "antigravity", "antigravity-cli", "google-antigravity",
                     "Antigravity MCP Client", "agy", "agy-cli", "agy_mcp_client", "AGY/1.5.12"):
            self.assertEqual(mcp_server.guess_ai(name), "Gemini", name)
            self.assertEqual(mcp_server.known_ai(name), "Gemini", name)
            self.assertTrue(mcp_server.is_agy(name), name)
        self.assertEqual(mcp_server.guess_ai("mcp-client", "Antigravity CLI"), "Gemini")
        self.assertTrue(mcp_server.is_agy("mcp-client", "Antigravity CLI"))
        self.assertEqual(mcp_server.guess_ai("codex-via-agy"), "Codex")
        for non_agy in ("codex-via-agy", "codex-mcp-client", "gemini-cli-mcp-client", "claude-code"):
            self.assertFalse(mcp_server.is_agy(non_agy), non_agy)
        for other in ("pedagogy-bot", "my-agent", "agy2-client", "myagy"):
            self.assertEqual(mcp_server.known_ai(other), "", other)
            self.assertEqual(mcp_server.guess_ai(other), other, other)
            self.assertFalse(mcp_server.is_agy(other), other)
        # 经真实子进程握手：没给 --ai 时登记成 Gemini（用真实 clientInfo: antigravity-client），给了 --ai 时按给的算
        for label, info, extra, want in (
            ("agy-default", AGY_CLIENT, (), "Gemini"),
            ("agy-title", {"name": "mcp-client", "title": "Antigravity", "version": "v1.0.0"}, (), "Gemini"),
            ("agy-custom", AGY_CLIENT, ("--ai", "Antigravity"), "Antigravity"),
        ):
            d = Path(self.tmp.name) / "proj" / label
            d.mkdir(parents=True, exist_ok=True)
            c = self.client(*extra, cwd=d)
            r = c.request("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": info})
            self.assertIsNotNone(r, label)
            c.notify("notifications/initialized")
            s = self.session_of(label)
            self.assertIsNotNone(s, label)
            self.assertEqual(s["ai"], want, label)
            self.assertEqual(self.app.author_of(s["sid"])["ai"], want, label)

    def test_agy_client_waits_and_never_calls_codex_wake(self):
        cmd = self.fake_codex()
        for label, client_name, extra in (
            ("agy-by-info", "antigravity-client", ()),
            ("agy-by-flag", "mcp-client", ("--ai", "Gemini")),
        ):
            with self.subTest(label=label):
                d = Path(self.tmp.name) / "proj" / label
                d.mkdir(parents=True, exist_ok=True)
                c = self.client("--codex", str(cmd), "--wake", "auto", *extra, cwd=d)
                self.assertIsNotNone(c.handshake(client_name, version="2025-11-25"))
                s = self.session_of(label)
                self.assertIsNotNone(s)
                self.assertEqual(s["ai"], "Gemini")
                # 即使 _meta 里带了 UUID（threadId / conversationId / antigravity.google/conversation_id），也不能误调 codex queue
                for meta in ({"threadId": THREAD_ID}, {"conversationId": THREAD_ID}, {mcp_server.AGY_CONV_KEY: AGY_CONV_ID}):
                    t0 = time.monotonic()
                    r = c.tool("ink_wait", {"timeout": 1}, meta=meta)
                    self.assertGreaterEqual(time.monotonic() - t0, 0.9)
                    self.assertIn("还没有新的投递", text_of(r))
                sub = self.send_page(self.session_of(label)["sid"])
                self.until(lambda: "queued" in self.app._rounds[sub], "没取到页")
                got = c.tool("ink_wait", {"timeout": 10}, meta={mcp_server.AGY_CONV_KEY: AGY_CONV_ID})
                self.assertIn(sub, text_of(got))
                self.assertEqual(len(images_of(got)), 1)
                rep = c.tool("ink_reply", {"submission": sub, "items": [{"type": "note", "anchor": "g2", "text": "对"}]},
                             meta={mcp_server.AGY_CONV_KEY: AGY_CONV_ID})
                self.assertNotIn("isError", rep["result"], text_of(rep))
                pend = self.j("GET", "/api/pending?nb=scratch&i=0")[1]
                entries = pend if isinstance(pend, list) else pend.get("items") or pend.get("pending") or []
                self.assertEqual(entries[-1]["author"]["ai"], "Gemini")
                self.assertEqual(self.calls_to(cmd), [])
                c.close()

    def test_agy_wait_timeout_defaults_and_caps_at_170(self):
        """客户端是 agy 时，未指定等待时间默认 170 秒，给了更大的也压到 170 秒；显式给更小的照用；别的客户端一点不变。"""
        def make_srv(argv=(), env=None, client_info=None):
            patch_env = {k: v for k, v in os.environ.items() if k not in ("INKPAD_URL", "INKPAD_AI", "INKPAD_WAIT")}
            if env:
                patch_env.update(env)
            with mock.patch.dict(os.environ, patch_env, clear=True):
                opts = mcp_server.options(["--url", self.base, "--cwd", str(self.proj), *argv])
            out = FlakyOut()
            srv = mcp_server.McpServer(opts, inp=io.BytesIO(b""), out=out)
            if client_info is not None:
                srv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                            "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": client_info}})
            return srv

        # agy 默认（含不写 --ai、--ai Gemini、--ai Antigravity）：未指定时 170，上限 170
        for argv in ((), ("--ai", "Gemini"), ("--ai", "Antigravity")):
            srv = make_srv(argv, client_info=AGY_CLIENT)
            self.assertTrue(srv.link.is_agy, argv)
            self.assertEqual(srv.tools.wait_timeout({}), 170.0, argv)
            self.assertEqual(srv.tools.wait_timeout({"timeout": 240}), 170.0, argv)
            self.assertEqual(srv.tools.wait_timeout({"timeout": 180}), 170.0, argv)
            self.assertEqual(srv.tools.wait_timeout({"timeout": "250"}), 170.0, argv)
            self.assertEqual(srv.tools.wait_timeout({"timeout": 30}), 30.0, argv)
            self.assertEqual(srv.tools.wait_timeout({"timeout": 170}), 170.0, argv)
            self.assertEqual(srv.tools.wait_timeout({"timeout": 0}), 170.0, argv)
            self.assertEqual(srv.tools.wait_timeout({"timeout": 0.5}), 1.0, argv)
        # 实际调 ink_wait 时传给 link.take 的就是 170 秒，超时文案也报 170 秒
        srv = make_srv(client_info=AGY_CLIENT)
        self.assertTrue(srv.link.hello())
        seen_t = []
        with mock.patch.object(srv.link, "take", side_effect=lambda t, c: (seen_t.append(t), (None, False))[1]):
            o = srv.tools.ink_wait({}, threading.Event())
            self.assertEqual(seen_t, [170.0])
            self.assertIn("等了 170 秒", o.text)
            o2 = srv.tools.ink_wait({"timeout": 250}, threading.Event())
            self.assertEqual(seen_t, [170.0, 170.0])
            self.assertIn("等了 170 秒", o2.text)
        # 命令行 --wait 与环境变量 INKPAD_WAIT：小于等于 170 按给的（包括显式 45），大于 170 压到 170；写坏的环境变量照默认 170
        self.assertEqual(make_srv(("--wait", "45"), client_info=AGY_CLIENT).tools.wait_timeout({}), 45.0)
        self.assertEqual(make_srv(("--wait", "60"), client_info=AGY_CLIENT).tools.wait_timeout({}), 60.0)
        self.assertEqual(make_srv(("--wait", "240"), client_info=AGY_CLIENT).tools.wait_timeout({}), 170.0)
        self.assertEqual(make_srv(("--wait", "20"), client_info=AGY_CLIENT).tools.wait_timeout({"timeout": 250}), 170.0)
        self.assertEqual(make_srv(env={"INKPAD_WAIT": "45"}, client_info=AGY_CLIENT).tools.wait_timeout({}), 45.0)
        self.assertEqual(make_srv(env={"INKPAD_WAIT": "60"}, client_info=AGY_CLIENT).tools.wait_timeout({}), 60.0)
        self.assertEqual(make_srv(env={"INKPAD_WAIT": "240"}, client_info=AGY_CLIENT).tools.wait_timeout({}), 170.0)
        self.assertEqual(make_srv(env={"INKPAD_WAIT": "bad"}, client_info=AGY_CLIENT).tools.wait_timeout({}), 170.0)
        self.assertEqual(make_srv(("--wait", "30"), env={"INKPAD_WAIT": "240"}, client_info=AGY_CLIENT).tools.wait_timeout({}), 30.0)
        # 别的客户端行为一点不变：默认 45，上限 290，不压到 170
        for info in ({"name": "codex-mcp-client", "version": "1.0"},
                     {"name": "gemini-cli-mcp-client", "version": "1.0"},
                     {"name": "my-agent", "version": "1.0"}):
            s_other = make_srv(client_info=info)
            self.assertFalse(s_other.link.is_agy, info)
            self.assertEqual(s_other.tools.wait_timeout({}), 45.0, info)
            self.assertEqual(s_other.tools.wait_timeout({"timeout": 240}), 240.0, info)
            self.assertEqual(s_other.tools.wait_timeout({"timeout": 500}), 290.0, info)
            self.assertEqual(make_srv(("--wait", "240"), client_info=info).tools.wait_timeout({}), 240.0, info)
            self.assertEqual(make_srv(env={"INKPAD_WAIT": "240"}, client_info=info).tools.wait_timeout({}), 240.0, info)
        # --help 和 ink_wait 工具说明都写明 170
        help_out = io.StringIO()
        with contextlib.redirect_stdout(help_out), self.assertRaises(SystemExit):
            mcp_server.options(["--help"])
        self.assertIn("170", help_out.getvalue())
        wait_schema = next(t for t in mcp_server.TOOLS if t["name"] == "ink_wait")["inputSchema"]["properties"]["timeout"]
        self.assertIn("170", wait_schema["description"])

    def test_agy_cancelled_wait_does_not_lose_arriving_page(self):
        """agy 等候时恰好交来一页且触发超时取消（notifications/cancelled）：不回话、不确认、不丢页，下次 ink_wait 照样收到（带规则和图）。"""
        # 场景一：页刚好被 ink_wait 拿在手里（正在附图、还没写给客户端）时收到 agy 的超时取消通知
        opts = mcp_server.options(["--url", self.base, "--cwd", str(self.proj), "--wake", "auto",
                                   "--codex", str(self.proj / "没有这个程序")])
        out = FlakyOut()
        srv = mcp_server.McpServer(opts, inp=io.BytesIO(b""), out=out)
        srv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": AGY_CLIENT}})
        self.assertTrue(srv.link.hello())
        srv.link.start()
        self.addCleanup(srv.link.bye)
        entered, proceed = threading.Event(), threading.Event()
        real_attach = mcp_server.attach_images

        def paused_attach(text, subdir, *rest):
            entered.set()
            proceed.wait(5)
            return real_attach(text, subdir, *rest)

        agy_meta = {mcp_server.AGY_CONV_KEY: AGY_CONV_ID, "progressToken": 4}
        with mock.patch.object(mcp_server, "attach_images", side_effect=paused_attach):
            srv.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                        "params": {"name": "ink_wait", "arguments": {"timeout": 30}, "_meta": agy_meta}})
            self.until(lambda: srv.link.waiters == 1, "ink_wait 没开始等")
            sid = srv.link.sid
            sub = self.send_page(sid)
            self.assertTrue(entered.wait(10), "刚交来的页没被 ink_wait 取到")
            srv.handle({"jsonrpc": "2.0", "method": "notifications/cancelled",
                        "params": {"reason": "context deadline exceeded", "requestId": 4}})
            proceed.set()
            self.until(lambda: not srv.link.active_calls, "被取消的调用没收尾")
        self.assertEqual([m for m in out.msgs if m.get("id") == 4], [])
        self.assertEqual(self.app.bridge.queues[sid], [sub])
        self.assertEqual((list(srv.link.held), [x[0] for x in srv.link.inbox], sub in srv.link.handed), ([], [sub], False))
        self.assertNotIn("reading", self.app._rounds.get(sub, ()))
        self.assertFalse(srv.tools.rules_given)
        # 下一次 ink_wait 照样拿到这一页（带固定规则和图）并向服务确认
        srv.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                    "params": {"name": "ink_wait", "arguments": {"timeout": 10}, "_meta": agy_meta}})
        self.until(lambda: any(m.get("id") == 5 for m in out.msgs), "下次 ink_wait 没回话")
        res5 = next(m for m in out.msgs if m.get("id") == 5)
        self.assertTrue(text_of(res5).startswith(mcp_server.RULES_HEAD))
        self.assertIn(sub, text_of(res5))
        self.assertEqual(len(images_of(res5)), 1)
        self.assertEqual(self.queue_becomes(sid, []), [])
        srv.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                    "params": {"name": "ink_wait", "arguments": {"timeout": 1}, "_meta": agy_meta}})
        self.until(lambda: any(m.get("id") == 6 for m in out.msgs), "第三次 ink_wait 没回话")
        self.assertIn("还没有新的投递", text_of(next(m for m in out.msgs if m.get("id") == 6)))
        # 场景二：真实子进程里等的过程中收到超时取消，同时交来一页，同样不丢
        srv.link.bye()
        d2 = Path(self.tmp.name) / "proj" / "agy-cancel-sub"
        d2.mkdir(parents=True, exist_ok=True)
        c = self.client(cwd=d2)
        self.assertIsNotNone(c.handshake("antigravity-client", version="2025-11-25"))
        s2 = self.session_of("agy-cancel-sub")
        self.assertIsNotNone(s2)
        c.next = max(c.next, 4)
        c.send({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "ink_wait", "arguments": {"timeout": 30}, "_meta": agy_meta}})
        self.until(lambda: self.app.target_of("scratch") == AGY_CONV_ID, "子进程没登记回原对话")
        c.notify("notifications/cancelled", {"reason": "context deadline exceeded", "requestId": 4})
        sub2 = self.send_page(AGY_CONV_ID)
        time.sleep(2.0)
        self.assertIsNone(c.wait_msg(lambda m: m.get("id") == 4, 0.5))
        self.assertEqual(self.app.bridge.queues[AGY_CONV_ID], [sub2])
        got = c.tool("ink_wait", {"timeout": 10}, meta=agy_meta)
        self.assertTrue(text_of(got).startswith(mcp_server.RULES_HEAD))
        self.assertIn(sub2, text_of(got))
        self.assertEqual(len(images_of(got)), 1)
        self.assertEqual(self.queue_becomes(AGY_CONV_ID, []), [])

    def test_agy_server_discover_before_initialize(self):
        """agy 握手前先发 server/discover：回规范的 -32601 错误，不影响后面的 initialize、tools/list 和工具调用。"""
        c = self.client()
        disc = c.request("server/discover", {"_meta": {"progressToken": 1}})
        self.assertIsNotNone(disc)
        self.assertEqual(disc["jsonrpc"], "2.0")
        self.assertNotIn("result", disc)
        self.assertEqual(disc["error"]["code"], -32601)
        self.assertIn("server/discover", disc["error"]["message"])
        self.assertEqual(self.sessions(), [])
        init = c.request("initialize", {"protocolVersion": "2025-11-25",
                                        "capabilities": {"elicitation": {}, "roots": {}},
                                        "clientInfo": AGY_CLIENT})
        self.assertIsNotNone(init)
        self.assertEqual(init["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(init["result"]["serverInfo"]["name"], "inkpad")
        c.notify("notifications/initialized")
        s = self.session_of()
        self.assertIsNotNone(s)
        self.assertEqual(s["ai"], "Gemini")
        tools = c.request("tools/list")["result"]["tools"]
        self.assertEqual(len(tools), len(mcp_server.TOOLS))
        c.notify("notifications/roots/list_changed")
        agy_meta = {
            mcp_server.AGY_CONV_KEY: AGY_CONV_ID,
            "antigravity.google/root_conversation_id": AGY_CONV_ID,
            "antigravity.google/artifacts_dir": str(self.proj / "artifacts"),
            "progressToken": 2,
        }
        sub = self.send_page(s["sid"])
        self.until(lambda: "queued" in self.app._rounds.get(sub, ()), "临时编号上的页还没取到")
        got = c.tool("ink_wait", {"timeout": 10}, meta=agy_meta)
        self.assertIn(sub, text_of(got))
        self.assertEqual(len(images_of(got)), 1)
        rep = c.tool("ink_reply", {"submission": sub, "items": [{"type": "note", "anchor": "g2", "text": "对"}]}, meta=agy_meta)
        self.assertNotIn("isError", rep["result"], text_of(rep))
        pend = self.j("GET", "/api/pending?nb=scratch&i=0")[1]
        entries = pend if isinstance(pend, list) else pend.get("items") or pend.get("pending") or []
        self.assertEqual(entries[-1]["author"]["ai"], "Gemini")
        self.assertEqual([m for m in c.msgs if "id" not in m or m.get("id") is None], [])

    def test_agy_registers_conversation_id_silently_without_waking(self):
        """agy 用自己的对话编号在本机登记。两个编号都带来时也只用 agy 的，不叫醒 Codex。"""
        cmd = self.fake_codex()
        agy_meta = {
            mcp_server.AGY_CONV_KEY: AGY_CONV_ID,
            "antigravity.google/root_conversation_id": AGY_CONV_ID,
            "antigravity.google/artifacts_dir": str(self.proj / "artifacts"),
            "progressToken": 7,
        }
        # 进程内：直接核对 Link 属性和所有发往草稿纸服务的请求体
        opts = mcp_server.options(["--url", self.base, "--cwd", str(self.proj), "--wake", "auto", "--codex", str(cmd)])
        out = FlakyOut()
        srv = mcp_server.McpServer(opts, inp=io.BytesIO(b""), out=out)
        bridge_calls = []
        real_call = srv.link.bridge.call

        def spy_call(method, path, body=None, timeout=30.0):
            bridge_calls.append((method, path, body))
            return real_call(method, path, body, timeout)

        srv.link.bridge.call = spy_call
        srv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": AGY_CLIENT}})
        self.assertTrue(srv.link.hello())
        old_sid = srv.link.sid
        srv.link.start()
        self.addCleanup(srv.link.bye)
        self.assertEqual((srv.link.agy_conversation_id, srv.link.thread_id), ("", ""))
        # 非法值不记
        for bad in ("not-a-uuid", AGY_CONV_ID + "&whoami", 12345):
            srv.link.tool_started(object(), {mcp_server.AGY_CONV_KEY: bad})
            self.assertEqual(srv.link.agy_conversation_id, "", bad)
        # 合法 UUID 记在 agy_conversation_id 上，不动 thread_id，也不触发 codex queue
        srv.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "ink_wait", "arguments": {"timeout": 1}, "_meta": agy_meta}})
        self.until(lambda: any(m.get("id") == 2 for m in out.msgs), "ink_wait 没回话")
        self.assertEqual(srv.link.agy_conversation_id, AGY_CONV_ID)
        self.assertEqual(srv.link.thread_id, "")
        self.assertFalse(srv.link.wants_wake())
        self.assertFalse(srv.link.can_wake())
        self.assertFalse(srv.link.probe_started)
        sub = self.send_page(srv.link.sid)
        self.until(lambda: "queued" in self.app._rounds[sub], "没取到页")
        self.assertEqual(self.calls_to(cmd), [])
        # 后续不带 _meta 的调用保留已记下的编号
        srv.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": "ink_wait", "arguments": {"timeout": 10}}})
        self.until(lambda: any(m.get("id") == 3 for m in out.msgs), "第二次 ink_wait 没回话")
        self.assertEqual(srv.link.agy_conversation_id, AGY_CONV_ID)
        self.assertEqual([(path, body["sid"]) for _, path, body in bridge_calls if path in ("/bridge/hello", "/bridge/bye")],
                         [("/bridge/hello", old_sid), ("/bridge/bye", old_sid), ("/bridge/hello", AGY_CONV_ID)])
        self.assertEqual([s["sid"] for s in self.sessions()], [AGY_CONV_ID])
        srv.link.bye()
        # 非 agy 客户端（如 Codex）即使 _meta 里有这个键也不写进 agy_conversation_id
        codex_srv, _ = self.inproc("--codex", str(cmd))
        codex_srv.link.tool_started(object(), {mcp_server.AGY_CONV_KEY: AGY_CONV_ID})
        self.assertEqual((codex_srv.link.agy_conversation_id, codex_srv.link.thread_id), ("", ""))
        # 子进程同时收到两个不同的编号：列表、本子、蓝字都用 agy 的那个，输出里不打印编号。
        d_sub = Path(self.tmp.name) / "proj" / "agy-conv-sub"
        d_sub.mkdir(parents=True, exist_ok=True)
        c = self.client("--codex", str(cmd), "--wake", "auto", cwd=d_sub)
        self.assertIsNotNone(c.handshake("antigravity-client", version="2025-11-25"))
        s = self.session_of("agy-conv-sub")
        self.assertIsNotNone(s)
        meta = dict(agy_meta, threadId=THREAD_ID)
        meta[mcp_server.AGY_CONV_KEY] = AGY_CONV_ID.upper()
        c.tool("ink_wait", {"timeout": 1}, meta=meta)
        sub2 = self.send_page(AGY_CONV_ID)
        got = c.tool("ink_wait", {"timeout": 10}, meta=agy_meta)
        self.assertIn(sub2, text_of(got))
        c.tool("ink_reply", {"submission": sub2, "items": [{"type": "note", "anchor": "g2", "text": "好"}]}, meta=agy_meta)
        self.assertEqual([x["sid"] for x in self.sessions() if x["label"] == "agy-conv-sub"], [AGY_CONV_ID])
        self.assertNotIn(s["sid"], self.app.bridge.sessions)
        self.assertEqual(self.app.nb_target("scratch")["sid"], AGY_CONV_ID)
        author = self.j("GET", "/api/pending?nb=scratch&i=0")[1][-1]["author"]
        self.assertEqual((author["sid"], author["ai"]), (AGY_CONV_ID, "Gemini"))
        c.close()
        self.assertNotIn(AGY_CONV_ID, c.everything().lower())
        self.assertNotIn(THREAD_ID, c.everything().lower())
        self.assertEqual(self.calls_to(cmd), [])

    def test_mcp_probe_records_handshake_meta_and_cancel(self):
        ast.parse(PROBE.read_text("utf-8"), feature_version=(3, 10))
        record = Path(self.tmp.name) / "probe" / "events.jsonl"
        p = subprocess.Popen([sys.executable, str(PROBE), "--out", str(record)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        msgs = []
        cond = threading.Condition()

        def reader():
            for line in iter(p.stdout.readline, b""):
                with cond:
                    msgs.append(json.loads(line.decode("utf-8")))
                    cond.notify_all()

        t = threading.Thread(target=reader, daemon=True)
        t.start()
        try:
            def send(obj):
                p.stdin.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
                p.stdin.flush()

            def wait_id(mid, timeout=10):
                end = time.monotonic() + timeout
                with cond:
                    while True:
                        for m in msgs:
                            if m.get("id") == mid:
                                msgs.remove(m)
                                return m
                        left = end - time.monotonic()
                        if left <= 0:
                            return None
                        cond.wait(left)

            info = AGY_CLIENT
            send({"jsonrpc": "2.0", "id": 0, "method": "server/discover", "params": {"_meta": {}}})
            disc = wait_id(0)
            self.assertEqual(disc["error"]["code"], -32601)
            send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                  "params": {"protocolVersion": "2025-11-25", "capabilities": {"elicitation": {}, "roots": {}}, "clientInfo": info}})
            init = wait_id(1)
            self.assertEqual(init["result"]["serverInfo"]["name"], "inkpad-probe")
            send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            tools = wait_id(2)["result"]["tools"]
            self.assertEqual([x["name"] for x in tools], ["probe_ping"])
            send({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                  "params": {"name": "probe_ping", "arguments": {"sleep": 0}, "_meta": {mcp_server.AGY_CONV_KEY: AGY_CONV_ID}}})
            ping_res = wait_id(3)
            self.assertNotIn("isError", ping_res["result"])
            self.assertIn("probe_ping ok", text_of(ping_res))
            send({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                  "params": {"name": "probe_ping", "arguments": {"sleep": 10}}})
            time.sleep(0.2)
            send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 4, "reason": "context deadline exceeded"}})
            self.assertIsNone(wait_id(4, timeout=0.6))
        finally:
            p.stdin.close()
            p.wait(10)
            t.join(5)
            p.stdout.close()
            p.stderr.close()
        self.assertEqual(p.returncode, 0)
        rows = [json.loads(line) for line in record.read_text("utf-8").splitlines()]
        by_method = {}
        for row in rows:
            self.assertIn("at", row)
            by_method.setdefault(row["msg"].get("method"), []).append(row["msg"])
        self.assertEqual(by_method["server/discover"][0]["id"], 0)
        self.assertEqual(by_method["initialize"][0]["params"]["clientInfo"], info)
        self.assertEqual(by_method["tools/call"][0]["params"]["_meta"], {mcp_server.AGY_CONV_KEY: AGY_CONV_ID})
        self.assertEqual(by_method["notifications/cancelled"][0]["params"]["requestId"], 4)


if __name__ == "__main__":
    unittest.main()
