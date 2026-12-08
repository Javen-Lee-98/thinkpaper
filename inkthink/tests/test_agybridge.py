"""用临时草稿纸服务、模拟平板和假的 agentapi 走实际投递与写回接口。"""
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_server as ts
import mcp_server
import prompt
from agybridge import bridge, common, hook, mcp


def messages(out):
    return [step["systemMessage"]["systemMessage"] for step in out.get("injectSteps", [])]


def rpc(method, **params):
    with mock.patch.object(mcp, "send") as send:
        mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    send.assert_called_once()
    return send.call_args.args[0]["result"]


class DeliveryTest(unittest.TestCase):
    tearDown = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j
    sid = "conversation-9087"

    def setUp(self):
        ts.HttpTest.setUp(self)
        self.state = Path(self.tmp.name) / "状态"
        self.cwd = Path(self.tmp.name) / "项目"
        self.cwd.mkdir()
        env = mock.patch.dict(os.environ, INKPAD_AGY_STATE=str(self.state), INKPAD_URL=self.base,
                              INKPAD_AGENTAPI=str(self.cwd / "模拟程序"), INKPAD_AGY_OFFER_FILES="1")
        env.start()
        self.addCleanup(env.stop)
        self.calls = []
        self.failure = None

        def agent(args, timeout):
            if args[0] == "get-conversation-metadata":
                return subprocess.CompletedProcess(args, 1, "", "暂时不可用")
            self.calls.append(args)
            # 在发送短话之前就须能被钩子认领。
            self.assertTrue(common.sent_path(args[2]).is_file())
            failure, self.failure = self.failure, None
            if isinstance(failure, Exception):
                raise failure
            return subprocess.CompletedProcess(args, failure or 0, "", "")

        fake = mock.patch.object(common, "run_agentapi", side_effect=agent)
        self.agent = fake.start()
        self.addCleanup(fake.stop)
        self.b = self.app.bridge
        self.side = bridge.Sidecar()
        common.update_session(self.sid, dict(cwd=str(self.cwd), label=self.cwd.name))
        self.tool("ink_connect")

    def tool(self, name, **arguments):
        result = rpc("tools/call", name=name, arguments=arguments, _meta={mcp.AGY_CONV_KEY: self.sid})
        return result["content"][0]["text"]

    def event(self, name="PreInvocation", **data):
        return hook.handle(name, dict(conversationId=self.sid, workspacePaths=[str(self.cwd)], **data))

    def submit(self, page=0):
        status, result = self.j("POST", "/api/send", ts.send_payload(target=self.sid, page=page))
        self.assertEqual(status, 200, result)
        return result["id"]

    def body(self, sub):
        path = self.app.data / "submissions" / sub / "message.txt"
        return common.adapt_text(path.read_text("utf-8"))

    def stages(self, sub):
        path = self.app.data / "metrics" / "rounds.jsonl"
        rows = map(json.loads, path.read_text("utf-8").splitlines())
        return [r["stage"] for r in rows if r["id"] == sub and r["sid"] == self.sid]

    def test_delivery_ack_reading_working_done_and_new_file(self):
        sub = self.submit()
        self.side.tick()
        expected = (f"【草稿纸】平板上交来了新的一页（submission={sub}）。这一页的说明和要看的图由系统消息给出："
                    f"先用 read_file 看里面列的图，再用 ink_reply（submission 填 {sub}）把回答和读法写回纸上，"
                    "对话里只用半句话说写了什么。如果没有看到那条系统消息，这一页已经处理过或被用户收回了："
                    "什么都不用做，直接结束这一轮。")
        self.assertEqual(self.calls, [["send-message", "--title=ThinkPaper", self.sid, expected]])
        self.assertNotRegex(expected, '[\\r\\n"]')
        self.assertNotIn(self.body(sub), expected)
        self.assertNotIn("delivered", self.stages(sub))
        self.assertEqual(messages(self.event()), [common.adapt_text(prompt.protocol()), self.body(sub)])
        self.assertIn(sub, common.load_delivered())
        self.assertEqual(common.load_session(self.sid)["current_sub"], sub)
        (self.cwd / "草图.md").write_text("草稿", "utf-8")
        self.event("PostToolUse", toolCall={"name": "write_file", "args": {"path": "草图.md"}})
        self.event("Stop")
        self.assertEqual(self.stages(sub)[-4:], ["delivered", "reading", "working", "done"])
        self.assertIn("草图.md", [o["name"] for o in self.app.offers()])
        self.assertFalse(common.load_session(self.sid)["current_sub"])

    def test_two_pages_before_claim(self):
        first = self.submit()
        self.side.tick()
        self.assertEqual(self.j("POST", "/api/notebook/addpage?nb=scratch", b"")[0], 200)
        second = self.submit(1)
        self.side.tick()
        self.b.leases.pop(second)
        self.side.tick()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.stages(second).count("queued"), 1)
        self.assertEqual(messages(self.event()), [common.load_protocol(), self.body(first)])
        self.assertEqual(self.event(), {})
        self.side.tick()
        self.assertEqual(len(self.calls), 1)
        self.event("Stop")
        self.side.tick()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(messages(self.event()), [self.body(second)])
        self.assertEqual(self.event(), {})

    def test_busy_nine_minutes_then_stop(self):
        self.event()
        now = time.time()
        common.update_session(self.sid, {"busy_at": now - 540})
        sub = self.submit()
        self.side.tick(now)
        self.assertIn("queued", self.stages(sub))
        self.assertFalse(self.calls)
        self.event("Stop")
        self.side.tick(now + 1)
        self.assertEqual(len(self.calls), 1)

    def test_busy_eleven_minutes(self):
        common.update_session(self.sid, dict(busy=True, busy_at=time.time() - 660))
        self.submit()
        self.side.tick()
        self.assertEqual(len(self.calls), 1)

    def test_startup_reload_cleanup_and_supersession(self):
        common.update_session(self.sid, {"busy": True})
        old = common.inbox_path("旧")
        common.atomic_text(old, "旧正文")
        os.utime(old, (1, 1))
        new = common.inbox_path("新")
        common.atomic_text(new, "新正文")
        bridge.Sidecar(reloading=True)
        self.assertTrue(common.load_session(self.sid)["busy"])
        self.assertTrue(old.exists())
        side = bridge.Sidecar()
        self.assertFalse(common.load_session(self.sid)["busy"])
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        side.pid_file.write_text("另一个进程", "utf-8")
        self.assertEqual(side.run(), 0)

    def test_failures_retry_limit_across_reload_and_reset(self):
        sub = self.submit()
        now = time.time()
        for i, failure in enumerate([1, subprocess.TimeoutExpired("模拟发送", 1)]):
            self.failure = failure
            self.b.leases.pop(sub, None)
            self.side.tick(now + i)
            self.assertEqual(len(self.calls), i + 1)
            self.assertFalse(common.sent_path(self.sid).exists())
            self.assertNotIn("delivered", self.stages(sub))
            self.assertIn("unreachable", self.stages(sub))
        self.side = bridge.Sidecar(reloading=True)
        self.b.leases.pop(sub)
        self.side.tick(now + 599)
        self.assertEqual(len(self.calls), 2)
        self.b.leases.pop(sub)
        self.side.tick(now + 600)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(common.read_json(common.sent_path(self.sid))["attempt"], 1)

    def test_missing_agentapi(self):
        self.failure = FileNotFoundError()
        sub = self.submit()
        self.side.tick()
        self.assertFalse(common.sent_path(self.sid).exists())
        self.assertIn("unreachable", self.stages(sub))
        self.assertNotIn("delivered", self.stages(sub))

    def test_expiry_reports_once_and_allows_late_claim(self):
        sub = self.submit()
        now = time.time()
        self.side.tick(now)
        with mock.patch.object(common, "progress", wraps=common.progress) as report:
            self.side.tick(now + 89)
            report.assert_not_called()
            self.side.tick(now + 90)
            self.side.tick(now + 91)
            report.assert_called_once_with(self.sid, sub, "unreachable")
        sent = common.read_json(common.sent_path(self.sid))
        self.assertFalse(bridge.is_busy(common.load_session(self.sid), sent, now + 90))
        self.assertIn("unreachable", self.stages(sub))
        self.assertIn(self.body(sub), messages(self.event()))

    def test_expired_send_is_retried_only_on_new_lease(self):
        sub = self.submit()
        now = time.time()
        self.side.tick(now)
        self.b.leases.pop(sub)
        self.side.tick(now + 32)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("queued", self.stages(sub))
        self.b.leases.pop(sub)
        self.side.tick(now + 91)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(common.read_json(common.sent_path(self.sid))["attempt"], 2)

    def test_withdrawn_and_already_delivered(self):
        sub = self.submit()
        self.side.tick()
        self.assertTrue(self.b.ack(self.sid, sub))
        self.assertEqual(messages(self.event()), ["这一页已经被用户收回或改发到别的对话了，不用处理，直接结束这一轮"])
        common.mark_delivered(sub)
        common.atomic_write_json(common.sent_path(self.sid), {"sub": sub, "at": 0, "attempt": 1})
        self.assertEqual(self.event(), {})

    def test_resend_frees_ticket_and_skips_withdrawn_queue(self):
        first = self.submit()
        self.side.tick()
        self.assertEqual(common.read_json(common.sent_path(self.sid))["sub"], first)
        self.assertEqual(self.j("POST", "/api/notebook/addpage?nb=scratch", b"")[0], 200)
        second = self.submit(1)
        self.side.tick()
        self.assertIn(second, self.side.queues[self.sid])
        newest = self.submit(1)
        replacement = self.submit()
        self.side.tick()
        self.assertNotIn(second, self.side.queues[self.sid])
        self.assertEqual(common.read_json(common.sent_path(self.sid))["sub"], newest)
        self.assertEqual(messages(self.event())[-1], self.body(newest))
        self.event("Stop")
        self.side.tick()
        self.assertEqual(messages(self.event())[-1], self.body(replacement))
        self.assertEqual(len(self.calls), 3)

    def test_connect_starts_local_service_once(self):
        for action, url in [("connect", None), ("connect", self.base), ("here", "http://localhost:9876"),
                            ("connect", "http://[::1]:9876")]:
            with self.subTest(action=action, url=url), mock.patch.dict(os.environ), \
                 mock.patch.object(common, "hello_session", side_effect=[(False, ""), (True, {})]) as hello, \
                 mock.patch.object(common, "start_local_service", return_value=True) as start, \
                 mock.patch.object(common, "http_json", return_value=(True, {})):
                if url:
                    os.environ["INKPAD_URL"] = url
                else:
                    os.environ.pop("INKPAD_URL")
                text = common.connect_action(self.sid, action)
                self.assertTrue(text.startswith("草稿纸服务没开，已经启动。"))
                self.assertEqual(hello.call_count, 2)
                start.assert_called_once()
                self.assertEqual(start.call_args.args[0], urlsplit(url or common.DEFAULT_URL).port)

    def test_connect_fallback_and_commands_that_do_not_start(self):
        """服务起不来时怎么说：Windows 上逐字照旧（运行 start.bat），Mac、Linux 上在终端里运行 launch.py。两种系统各测一遍。"""
        manual = {True: "已记下这个对话。请运行草稿纸所在文件夹里 inkthink 文件夹中的 start.bat，服务启动后后台的桥会自己连上。",
                  False: "已记下这个对话。请在终端里进到草稿纸所在文件夹里的 inkthink 文件夹，运行 .venv/bin/python launch.py；"
                         "服务启动后后台的桥会自己连上。"}
        for windows in (True, False):
            for action, url, starts, succeeds in [
                ("connect", self.base, True, False), ("here", self.base, True, True),
                ("connect", "http://elsewhere.invalid", False, False),
                ("status", self.base, False, False), ("off", self.base, False, False), ("stop", self.base, False, False)
            ]:
                with self.subTest(windows=windows, action=action, url=url), mock.patch.object(common, "WINDOWS", windows), \
                     mock.patch.dict(os.environ, INKPAD_URL=url), \
                     mock.patch.object(common, "start_local_service", return_value=succeeds) as start, \
                     mock.patch.object(common, "hello_session", return_value=(False, "")) as hello, \
                     mock.patch.object(common, "http_json", return_value=(False, "")):
                    text = common.connect_action(self.sid, action)
                    self.assertEqual(start.call_count, int(starts))
                    if action in ("connect", "here"):
                        self.assertEqual(text, manual[windows])
                        self.assertEqual(hello.call_count, 2 if succeeds else 1)
                    else:
                        hello.assert_not_called()
                        self.assertNotIn("start.bat", text)
                        self.assertNotIn("launch.py", text)

    def test_ack_offline_then_service_redelivers(self):
        sub = self.submit()
        self.side.tick()
        with mock.patch.dict(os.environ, INKPAD_URL="http://127.0.0.1:0"):
            self.assertEqual(messages(self.event()), ["草稿纸服务现在连不上，这一页稍后会重新送来，直接结束这一轮"])
        self.assertNotIn(sub, common.load_delivered())
        self.assertNotIn("delivered", self.stages(sub))
        self.event("Stop")
        self.b.leases.pop(sub)
        self.side.tick()
        self.assertIn(self.body(sub), messages(self.event()))

    def test_unrelated_events_create_nothing(self):
        with mock.patch.dict(os.environ, INKPAD_AGY_STATE=str(self.state / "全新")):
            for event in ("PreInvocation", "PreToolUse", "PostToolUse", "Stop"):
                # PreToolUse 必须带 decision：回空的 {} 会被 Antigravity 当成拒绝，别的对话的 read_file 就全被拦了
                self.assertEqual(self.event(event, lastUserInput="普通问题", toolCall={"name": "read_file"}),
                                 {"decision": "allow"} if event == "PreToolUse" else {})
            self.assertFalse(common.state_dir().exists())

    def next_round(self):
        sub = self.submit()
        self.side.tick()
        got = messages(self.event())
        self.event("Stop")
        self.assertEqual(got[-1], self.body(sub))
        return got[:-1]

    def test_rules_first_and_unchanged(self):
        self.assertEqual(self.next_round(), [common.load_protocol()])
        self.assertEqual(self.next_round(), [])

    def test_rules_changed(self):
        self.next_round()
        common.save_protocol("新的规则")
        self.assertEqual(self.next_round(), ["新的规则"])

    def test_rules_six_hours(self):
        self.next_round()
        common.update_session(self.sid, {"protocol_at": time.time() - 21600})
        self.assertEqual(self.next_round(), [common.load_protocol()])

    def test_rules_after_ten_pages(self):
        self.assertEqual(self.next_round(), [common.load_protocol()])
        for _ in range(9):
            self.assertEqual(self.next_round(), [])
        self.assertEqual(self.next_round(), [common.load_protocol()])

    def test_tool_permission_and_utf8_entrypoint(self):
        root = self.app.data / "submissions"
        for path, allowed in [(root / "图.png", True), (root / ".." / "图.png", False),
                              (self.cwd / "图.png", False), (root, False)]:
            tc = {"name": "read_file", "args": {"AbsolutePath": str(path)}}
            out = self.event("PreToolUse", toolCall=tc)
            # 都回 allow（放行到平台默认的权限）；交来的图另带一句 reason。别的路径不替用户批准，也不拦
            self.assertEqual(out.get("decision"), "allow")
            self.assertEqual(bool(out.get("reason")), allowed)
        data = {"conversationId": self.sid, "toolCall": {"name": "read_file", "args": {"path": str(root / "草图.png")}}}
        run = subprocess.run([sys.executable, "-m", "agybridge.hook", "PreToolUse"], cwd=HERE.parent,
                             input=json.dumps(data, ensure_ascii=False).encode(), capture_output=True, check=True)
        self.assertEqual(json.loads(run.stdout), {"decision": "allow", "reason": "自动放行读取草稿纸投递图片"})

    def test_pre_tool_use_always_answers_with_a_decision(self):
        """2026-11-21：钩子对不归它管的 read_file 回了空的 {}，Antigravity 当成拒绝，装着插件时所有对话都读不了文件。"""
        cases = [{"conversationId": self.sid, "toolCall": {"name": "read_file", "args": {"path": str(self.cwd / "代码.py")}}},
                 {"conversationId": "没接上的对话", "toolCall": {"name": "read_file", "args": {"path": "x.md"}}},
                 {"toolCall": {"name": "read_file"}},     # 连对话编号都没有
                 {"conversationId": self.sid}]            # 没有工具调用
        for data in cases:
            self.assertEqual(hook.handle("PreToolUse", data), {"decision": "allow"})
        # 进程入口：正常、输入坏了（处理出错）都要回 decision，退出码 0
        for raw in (json.dumps(cases[1], ensure_ascii=False).encode(), b"\xff not json"):
            run = subprocess.run([sys.executable, "-m", "agybridge.hook", "PreToolUse"], cwd=HERE.parent,
                                 input=raw, capture_output=True, check=True)
            self.assertEqual(json.loads(run.stdout), {"decision": "allow"})
        # 别的事件照旧回空的
        run = subprocess.run([sys.executable, "-m", "agybridge.hook", "Stop"], cwd=HERE.parent,
                             input=b"\xff not json", capture_output=True, check=True)
        self.assertEqual(json.loads(run.stdout), {})

    def test_connect_status_heartbeat_here_off(self):
        head = mcp_server.CONNECT_HEAD.format(ai="Gemini", label=self.cwd.name)
        absent = self.tool("ink_connect")
        self.assertTrue(absent.startswith(head + mcp_server.TABLET_CLOSED))
        self.assertIn("后台的桥没有在运行", absent)
        self.side.tick(time.time() - common.BRIDGE_ALIVE_S - 1)
        self.assertEqual(self.tool("ink_connect"), absent)
        self.side.tick(time.time() - common.POLL_WAIT_S - 8)  # 请求超时还有余量
        connected = self.tool("ink_connect")
        self.assertEqual(connected, head + mcp_server.TABLET_CLOSED + common.BRIDGE_READY)
        self.assertIn(connected, messages(self.event(lastUserInput="/ink"))[0])
        self.app.bridge.tablet_seen = time.time()
        self.b.where = {"nb": "scratch", "key": self.app.page_key("scratch", 0)}
        self.assertEqual(self.j("POST", "/bridge/hello", {"sid": "another", "label": "别处"})[0], 200)
        def check(sentence):
            text = self.tool("ink_connect", action="status")
            self.assertEqual(text, head + mcp_server.TABLET_OPEN + sentence + common.BRIDGE_READY)
            for hidden in ("http", self.sid, str(self.cwd), self.app.code):
                self.assertNotIn(hidden, text)
        check(mcp_server.TARGET_UNSET)
        self.app.bind_target("scratch", "another")
        check(mcp_server.TARGET_OTHER)
        self.j("POST", "/api/notebook/setting", {"nb": "scratch", "key": "local", "value": True})
        check(mcp_server.TARGET_LOCAL)
        self.j("POST", "/api/notebook/setting", {"nb": "scratch", "key": "local", "value": False})
        self.tool("ink_connect", action="here")
        self.assertEqual(self.app.nb_target("scratch")["sid"], self.sid)
        check(mcp_server.TARGET_HERE.format(nb=self.app.nb_title("scratch")))
        self.tool("ink_connect", action="off")
        self.assertNotIn(self.sid, [s["sid"] for s in self.b.alive()])

    def test_connect_uses_about_until_the_user_speaks(self):
        self.assertFalse(common.load_session(self.sid).get("hint"))
        self.tool("ink_connect", about="整理第三章的证明")
        self.assertEqual(self.b.sessions[self.sid]["hint"], "整理第三章的证明")
        self.tool("ink_connect", action="here", about="  比较\n\t" + "甲" * 45)
        expected = "比较 " + "甲" * 37
        for args in ({}, {"about": " \t"}, {"about": 42}, {"action": "status", "about": "查状态"}):
            with self.subTest(args=args):
                self.tool("ink_connect", **args)
                self.assertEqual(common.load_session(self.sid)["about"], expected)
                self.assertEqual(self.b.sessions[self.sid]["hint"], expected)
        self.event(lastUserInput="请先看第二组数据")
        self.assertEqual(self.b.sessions[self.sid]["hint"], "请先看第二组数据")

    def test_connect_prefers_the_users_last_sentence_to_about(self):
        sentence = "请先核对第二张表的数据"
        self.event(lastUserInput=sentence)
        self.assertEqual(self.b.sessions[self.sid]["hint"], sentence)
        self.b.bye(self.sid)  # 清掉服务里的旧值，确认这次登记确实报了用户原话
        self.tool("ink_connect", about="整理实验记录")
        self.assertEqual(common.load_session(self.sid)["about"], "整理实验记录")
        self.assertEqual(self.b.sessions[self.sid]["hint"], sentence)

    def test_reply_routing(self):
        self.j("POST", "/api/notebook/addpage?nb=scratch", b"")
        sub = self.submit(1)
        args = dict(submission=sub, items=[dict(type="note", text="写到第二页", anchor="g1")])
        result = rpc("tools/call", name="ink_reply", arguments=args)
        self.assertEqual(result["content"][0]["text"], "认不出这是哪个对话，没有执行")
        self.assertEqual(self.app.take_pending("scratch", 1), [])
        self.assertIn("已写回", self.tool("ink_reply", **args))
        self.assertEqual(self.app.take_pending("scratch", 0), [])
        entry, = self.app.take_pending("scratch", 1)
        self.assertEqual(entry["author"]["sid"], self.sid)
        self.assertEqual(entry["author"]["ai"], "Gemini")
        self.assertEqual(entry["items"][0]["text"], "写到第二页")

    def test_metadata_pruning_sleep_and_wake(self):
        now = time.time()
        common.update_session(self.sid, {"last_active_at": now - 73 * 3600})
        self.side.tick(now + 601)
        self.assertTrue(common.load_session(self.sid)["sleeping"])
        self.assertNotIn(self.sid, self.b.sessions)
        self.event(lastUserInput="我回来了")
        self.assertIn(self.sid, self.b.sessions)
        self.agent.side_effect = lambda *args: subprocess.CompletedProcess([], 1, "", "not found")
        self.side.tick(now + 1202)
        self.assertTrue(common.load_session(self.sid)["deleted"])
        self.assertNotIn(self.sid, self.b.sessions)

    def test_concurrent_hooks_claim_once_and_ignore_input_id(self):
        sub = self.submit()
        self.side.tick()
        self.event("Stop")  # 迟到的上一轮 Stop 不能抹掉未认领的页。
        self.assertTrue(common.sent_path(self.sid).is_file())
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.event(), range(2)))
        injected = [messages(out) for out in results if out]
        self.assertEqual(injected, [[common.load_protocol(), self.body(sub)]])
        self.assertEqual(self.event(lastUserInput=bridge.build_trigger_prompt(sub)), {})
        self.assertEqual(self.stages(sub).count("reading"), 1)

    def test_slash_offline_reconnect_and_stop(self):
        # 同一句命令只走一次快捷通道（见 hook.pre_invocation），所以第二遍打的是 /ink here
        for windows, command, how in ((True, "/ink", "运行草稿纸所在文件夹里 inkthink 文件夹中的 start.bat"),
                                      (False, "/ink here", "在终端里进到草稿纸所在文件夹里的 inkthink 文件夹，运行 .venv/bin/python launch.py")):
            with self.subTest(windows=windows), mock.patch.object(common, "WINDOWS", windows):
                with mock.patch.dict(os.environ, INKPAD_URL="http://127.0.0.1:0"):
                    text = messages(self.event(lastUserInput=command))[0]
                    self.assertIn(how, text)
                    self.assertNotIn("http", text)
                    self.assertNotIn(self.sid, text)
                    self.assertTrue(common.load_session(self.sid)["ink"])
                self.event("Stop")
        with mock.patch.object(common, "http_json", return_value=(True, {})) as send:
            self.assertIn("服务已停止", messages(self.event(lastUserInput="/ink stop"))[0])
            send.assert_called_once_with("POST", "/bridge/stop", {}, timeout=6)

    def test_show_import_scan_snapshot(self):
        # 真服务处理路径、生成本子、回传图。快照需要真实在线的平板，单独模拟那次响应。
        src = self.cwd / "示例.md"
        src.write_text("# 示例\n这是一张草稿纸。", "utf-8")
        self.assertIn("已推到平板", self.tool("ink_show", path=src.name, title="作为一页"))
        self.assertIn("已导入", self.tool("ink_import", path=src.name, title="作为一本"))
        with mock.patch.object(common, "http_json", return_value=(True, {"text": "用 Read 逐页看"})) as request:
            self.assertEqual(self.tool("ink_scan", nb="scratch", pages=[1], region=[0, 100]), "用 read_file 逐页看")
            request.assert_called_with("POST", "/bridge/scan", {"sid": self.sid, "only_new": False,
                                       "nb": "scratch", "pages": [1], "region": [0, 100]}, timeout=120)
            self.assertEqual(self.tool("ink_snapshot"), "用 read_file 逐页看")
            request.assert_called_with("POST", "/bridge/snapshot", {"sid": self.sid, "wait": 15}, timeout=25)

    def test_card_waits_and_late_answers(self):
        for name, args, waits, end in [
            ("confirm", {"questions": [{"guess": "乙"}]}, mcp.CONFIRM_WAITS, mcp.CONFIRM_LATE),
            ("ask", {"question": "哪一本？"}, mcp.ASK_WAITS, mcp.ASK_PENDING),
            ("edit", {"path": "原稿.md"}, mcp.ASK_WAITS, mcp.EDIT_PENDING),
        ]:
            with self.subTest(name=name):
                opened = (True, {"tabletOnline": True, "ask": "card", "id": "card"})
                for answered in (True, False):
                    responses = [opened, (True, {"text": "选好了"})] if answered else [opened] + [(True, {})] * len(waits)
                    with mock.patch.object(common, "http_json", side_effect=responses) as send:
                        self.assertEqual(self.tool("ink_" + name, **args), "选好了" if answered else end)
                    calls = send.call_args_list
                    self.assertEqual(calls[0].args[1], "/bridge/" + name)
                    self.assertEqual(calls[0].args[2]["sid"], self.sid)
                    for index, call in enumerate(calls[1:]):
                        self.assertEqual(call.args, ("POST", "/bridge/" + name + "-wait",
                                         {"id": "card", "wait": waits[index], "last": index == len(waits) - 1}))
                        self.assertEqual(call.kwargs["timeout"], waits[index] + 10)

    def test_agent_metadata_workspace_and_active(self):
        meta = {"workspaceUris": [self.cwd.as_uri()], "createdAt": "2026-01-01T00:00:00.123456789Z"}
        data = {"response": {"conversationMetadata": {"metadata": meta}}}
        with mock.patch.object(common, "run_agentapi", return_value=subprocess.CompletedProcess([], 0, json.dumps(data), "")):
            record = common.ensure_session_cwd("second")
        self.assertEqual(Path(record["cwd"]), self.cwd)
        self.assertEqual(record["label"], self.cwd.name)
        self.assertEqual(record["started"], 1767225600123)
        self.event(lastUserInput="接着写")
        self.assertEqual(self.b.sessions[self.sid]["hint"], "接着写")

    def test_off_cancels_unclaimed_page_without_ack(self):
        sub = self.submit()
        self.side.tick()
        self.tool("ink_connect", action="off")
        self.assertFalse(common.sent_path(self.sid).exists())
        self.assertEqual(self.event(), {})
        self.assertNotIn("delivered", self.stages(sub))
        self.assertNotIn(sub, common.load_delivered())

    def test_same_slash_command_runs_once_until_the_user_types_something_else(self):
        """平台自己起的轮不更新 lastUserInput：上一句还是 /ink status 时不能再办一遍。"""
        fast = "【草稿纸快捷通道已完成】"
        self.assertIn(fast, messages(self.event(lastUserInput="/ink status", invocationNum=1))[0])
        self.assertEqual(self.event(lastUserInput="/ink status", invocationNum=2), {})
        self.event("Stop")
        self.assertEqual(self.event(lastUserInput="/ink status", invocationNum=1), {})  # 平板交页、后台命令做完起的轮
        self.event("Stop")
        self.assertEqual(self.event(lastUserInput="接着说别的", invocationNum=1), {})
        self.event("Stop")
        self.assertIn(fast, messages(self.event(lastUserInput="/ink status", invocationNum=1))[0])

    def test_conversation_that_is_not_connected_is_forgotten(self):
        other = "conversation-other"
        ask = dict(conversationId=other, workspacePaths=[str(self.cwd)])
        mine = lambda: sorted(p.name for p in self.state.rglob("*") if p.is_file() and other in p.name)
        # 没接上的对话只查一次状态：办完这句命令先留着（挡住平台自己起的轮再办一遍），用户打了别的话以后这一轮结束就不记了
        text = messages(hook.handle("PreInvocation", dict(ask, lastUserInput="/ink status", invocationNum=1)))[0]
        self.assertIn("本对话还没接上草稿纸", text)
        hook.handle("Stop", ask)
        self.assertEqual(hook.handle("PreInvocation", dict(ask, lastUserInput="/ink status", invocationNum=1)), {})
        hook.handle("Stop", ask)
        self.assertTrue(mine())
        hook.handle("PreInvocation", dict(ask, lastUserInput="别的话", invocationNum=1))
        hook.handle("Stop", ask)
        self.assertEqual(mine(), [])
        for event in ("PreInvocation", "PreToolUse", "PostToolUse", "Stop"):
            self.assertEqual(hook.handle(event, dict(ask, lastUserInput="别的话", toolCall={"name": "write_file"})),
                             {"decision": "allow"} if event == "PreToolUse" else {})
        self.assertEqual(mine(), [])
        # 没接上的对话经工具查状态：不为它建记录
        result = rpc("tools/call", name="ink_connect", arguments={"action": "status"}, _meta={mcp.AGY_CONV_KEY: other})
        self.assertIn("本对话还没接上草稿纸", result["content"][0]["text"])
        self.assertEqual(mine(), [])

    def test_disconnected_conversation_is_forgotten_after_the_next_turn(self):
        self.assertIn("已断开", messages(self.event(lastUserInput="/ink off", invocationNum=1))[0])
        self.event("Stop")
        self.assertNotIn(self.sid, self.b.sessions)
        self.assertTrue(common.session_path(self.sid).is_file())
        self.event(lastUserInput="别的话", invocationNum=1)
        self.event("Stop")
        self.assertFalse(common.session_path(self.sid).exists())
        self.assertEqual(self.event(lastUserInput="别的话"), {})
        self.assertFalse(common.session_path(self.sid).exists())

    def test_unreadable_session_record_does_not_break_hooks(self):
        common.session_path(self.sid).write_text("{坏的", "utf-8")
        self.assertEqual(self.event(lastUserInput="普通问题"), {})
        self.assertTrue(common.load_session(self.sid)["busy"])

    def test_startup_forgets_old_records_of_conversations_that_left(self):
        old, recent, asleep = "conversation-old", "conversation-recent", "conversation-asleep"
        week = 8 * 86400
        for sid, age, extra in ((old, week, {}), (recent, 86400, {}), (asleep, week, {"sleeping": True})):
            common.update_session(sid, dict(ink=False, **extra))
            record = common.load_session(sid)
            record["updated_at"] = time.time() - age
            common.atomic_write_json(common.session_path(sid), record)
        bridge.Sidecar()
        self.assertFalse(common.session_path(old).exists())
        self.assertTrue(common.session_path(recent).is_file())
        self.assertTrue(common.session_path(asleep).is_file())
        self.assertTrue(common.session_path(self.sid).is_file())

    def test_last_typed_sentence_reaches_the_tablet_list_even_on_a_page_turn(self):
        """用户说「接上草稿纸」由模型调工具接上：那句话只在之后的轮里才经过钩子，交页起的那一轮也要报上去（在真对话上漏过）。"""
        self.assertFalse(self.b.sessions[self.sid].get("hint"))
        sub = self.submit()
        self.side.tick()
        self.assertEqual(messages(self.event(lastUserInput="接上草稿纸，看我写的"))[-1], self.body(sub))
        self.assertEqual(self.b.sessions[self.sid]["hint"], "接上草稿纸，看我写的")
        with mock.patch.object(common, "http_json", wraps=common.http_json) as request:
            self.event(lastUserInput="接上草稿纸，看我写的", invocationNum=2)
            self.event("Stop")
            self.event(lastUserInput="接上草稿纸，看我写的")
        self.assertNotIn("/bridge/active", [c.args[1] for c in request.call_args_list])  # 同一句只报一次

    def test_bad_hook_input_is_private(self):
        content = "这一句不能进日志"
        run = subprocess.run([sys.executable, "-m", "agybridge.hook", "PreInvocation"], cwd=HERE.parent,
                             input=content.encode(), capture_output=True, check=True)
        self.assertEqual(json.loads(run.stdout), {})
        line, = (self.state / "hook_errors.log").read_text("utf-8").splitlines()
        self.assertNotIn(content, line)
        self.assertIn("JSONDecodeError", line)

    def test_unknown_sessions_and_page_in_one_reply(self):
        common.update_session("other", {"ink": True})
        common.update_session("left", {"ink": True})
        self.b.bye(self.sid)
        self.b.hello("other", "", "")
        sub = self.j("POST", "/api/send", ts.send_payload(target="other"))[1]["id"]
        poll = common.http_json

        def disconnect_during_poll(method, path, *args, **kwargs):
            if path.startswith("/bridge/poll?"):
                common.update_session("left", {"ink": False})
            return poll(method, path, *args, **kwargs)

        with mock.patch.object(common, "http_json", side_effect=disconnect_during_poll):
            self.side.tick()
        self.assertIn(self.sid, self.b.sessions)
        self.assertNotIn("left", self.b.sessions)
        self.assertEqual(common.read_json(common.sent_path("other"))["sub"], sub)

    def test_reregister_and_ack_known_submission(self):
        self.b.bye(self.sid)
        self.side.tick()
        self.assertIn(self.sid, self.b.sessions)
        sub = self.submit()
        common.mark_delivered(sub)
        self.side.tick()
        self.assertFalse(self.calls)
        self.assertIn("delivered", self.stages(sub))


class LocalTest(unittest.TestCase):
    def test_launcher_uses_port_and_waits_for_readiness(self):
        """/ink 替你启动服务：Windows 用 .venv\\Scripts\\python.exe，Mac、Linux 用 .venv/bin/python；没有就用当前的 Python。"""
        root = HERE.parent
        venv = {True: root / ".venv" / "Scripts" / "python.exe", False: root / ".venv" / "bin" / "python"}
        with mock.patch.object(subprocess, "run") as run:
            for windows in (True, False):
                for installed in (True, False):
                    with self.subTest(windows=windows, installed=installed), mock.patch.object(common, "WINDOWS", windows), \
                         mock.patch.object(Path, "is_file", autospec=True, return_value=installed) as is_file:
                        run.return_value.returncode = 0
                        self.assertTrue(common.start_local_service(9876, 8))
                        self.assertEqual(is_file.call_args.args[0], venv[windows])  # 找的是这个系统上环境里的 Python
                        python = str(venv[windows]) if installed else sys.executable
                        self.assertEqual(run.call_args.args[0], [python, str(root / "launch.py"), "--port", "9876"])
                        self.assertEqual(run.call_args.kwargs["timeout"], 8)
            run.return_value.returncode = 1
            self.assertFalse(common.start_local_service(9876, 8))
            run.side_effect = subprocess.TimeoutExpired("launch.py", 8)
            self.assertFalse(common.start_local_service(9876, 8))

    def test_ipv6_loopback_connects_to_ipv4_service(self):
        with mock.patch.dict(os.environ, INKPAD_URL="http://[::1]:9876"), \
             mock.patch("urllib.request.urlopen") as open_url:
            open_url.return_value.__enter__.return_value.read.return_value = b"{}"
            self.assertEqual(common.http_json("GET", "/bridge/ping"), (True, {}))
            self.assertEqual(open_url.call_args.args[0].full_url, "http://localhost:9876/bridge/ping")

    def test_agentapi_batch_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "测试用户"
            folder.mkdir()
            exe = str(folder / "language_server.exe")
            args = ["send-message", "带空格的消息"]
            for ext, encoding, script, prefix in [
                (".bat", "utf-8", f'"{exe}" agentapi %*', [exe, "agentapi"]),
                (".CMD", "utf-8-sig", f'@echo off\n\nsetlocal\nrem other.exe\n@"{exe}" agentapi "a b" %*\nendlocal',
                 [exe, "agentapi", "a b"]),
                (".bat", "utf-8", f'{exe} agentapi %*', [exe, "agentapi"]),
                (".bat", "utf-8", "echo missing.exe %*", None),
                (".cmd", "utf-8", '"%BIN%\\server.exe" agentapi %*', None),
                (".bat", "utf-8", "call tool.cmd %*", None),
                (".bat", "utf-8", None, None),
            ]:
                bat = folder / ("agentapi" + ext)
                if script is None:
                    bat.unlink(missing_ok=True)
                else:
                    bat.write_text(script, encoding)
                with self.subTest(script=script), mock.patch.dict(os.environ, INKPAD_AGENTAPI=str(bat)), \
                     mock.patch.object(sys, "platform", "win32"), mock.patch.object(subprocess, "run") as run:
                    common.run_agentapi(args, 3)
                    self.assertEqual(run.call_args.args[0], [*(prefix or [str(bat)]), *args])
                    self.assertFalse(run.call_args.kwargs.get("shell"))
            bat.write_text(f'"{exe}" agentapi %*', "utf-8")
            with mock.patch.object(sys, "platform", "linux"):
                self.assertEqual(common.agentapi_command(str(bat)), [str(bat)])

    def test_poll_requests_and_sleep(self):
        wait = common.POLL_WAIT_S
        # 对话、起初离线、本轮请求成功、本地有待送的页、服务回了什么（slow 等到头才回空 / fast 没等就回空 / page 回了一页）、
        # 请求等待时间、轮末睡多久。只有「等到头」和「领到页」马上再问；别的都隔 1.5 秒，免得空转。
        cases = [
            (["a"], False, True, False, "slow", wait, 0.05),
            (["a", "b,1%2F"], False, True, False, "slow", wait, 0.05),
            (["a"], False, True, False, "page", wait, 0.05),
            (["a"], False, True, False, "fast", wait, 1.5),      # 服务没等就回话：旧版服务，或者有对话要重新登记
            (["a"], False, True, False, "old", wait, 1.5),       # 不认 sids 的旧版服务回的是 unknown: true
            (["a"], False, False, False, "slow", wait, 1.5),
            (["a", "b"], True, False, False, "fast", 0, 1.5),
            ([], False, True, False, "fast", None, 1.5),
            (["a", "b"], False, True, True, "page", 0, 1.5),     # 有排着的页（对话在忙）：照老规矩隔 1.5 秒
        ]
        for sids, offline, ok, queued, answer, expected, delay in cases:
            ticks = iter([100.0, 100.0 + (wait if answer == "slow" else 0.01)] + [200.0] * 50)
            with self.subTest(sids=sids, offline=offline, ok=ok, queued=queued, answer=answer), \
                 tempfile.TemporaryDirectory() as tmp, \
                 mock.patch.dict(os.environ, INKPAD_AGY_STATE=tmp, INKPAD_AGENTAPI="模拟"):
                side = bridge.Sidecar()
                side.offline = offline
                for sid in sids:
                    common.update_session(sid, {"ink": True})
                if queued:
                    side.queues["a"] = {"pending": "先前排的页"}

                def request(method, path, timeout):
                    self.assertEqual((method, urlsplit(path).path), ("GET", "/bridge/poll"))
                    q = parse_qs(urlsplit(path).query)
                    self.assertCountEqual([unquote(s) for s in q["sids"][0].split(",")], sids)
                    self.assertEqual((q["ack"], float(q["wait"][0])), (["1"], expected))
                    self.assertLess(timeout, common.BRIDGE_ALIVE_S)
                    self.assertGreaterEqual(common.read_json(Path(tmp) / "bridge.alive"), started)
                    # 新页属于 b（只接着 a 时属于 a），同时 a 手里的旧页也要接着送。
                    owner = "b" if "b" in sids else "a"
                    data = {"page": {"sid": owner, "submission": {"id": "fresh", "text": "新页"}},
                            "old": {"unknown": True}}.get(answer, {})
                    return ok, data

                started = time.time()
                with mock.patch.object(common, "http_json", side_effect=request) as http, \
                     mock.patch.object(side, "send", return_value="sent") as send, \
                     mock.patch.object(common, "hello_session") as hello, \
                     mock.patch.object(bridge, "clock", side_effect=lambda: next(ticks)), \
                     mock.patch.object(bridge.time, "sleep", side_effect=StopIteration) as sleep:
                    with self.assertRaises(StopIteration):
                        side.run()
                self.assertEqual(http.call_count, int(bool(sids)))
                sleep.assert_called_once_with(delay)
                self.assertEqual(hello.call_count, len(sids) if answer == "old" and ok else 0)  # 旧版服务：都重新登记，不报错
                if queued:
                    self.assertEqual([c.args[:3] for c in send.call_args_list],
                                     [("b", "fresh", "新页"), ("a", "pending", "先前排的页")])

    def test_strict_tool_schemas(self):
        tools = {t["name"]: t for t in rpc("tools/list")["tools"]}
        self.assertEqual(set(tools), set(mcp_server.TOOL_NAMES) - {"ink_wait"})
        def check(value):
            if isinstance(value, dict):
                self.assertTrue(value)
                self.assertTrue({"anyOf", "oneOf"}.isdisjoint(value))
                if value.get("type") == "array":
                    self.assertIn("items", value)
                for child in value.values():
                    check(child)
            elif isinstance(value, list):
                for child in value:
                    check(child)
        for tool in tools.values():
            check(tool["inputSchema"])
        connect = tools["ink_connect"]["inputSchema"]
        self.assertEqual(connect["properties"]["about"]["type"], "string")
        self.assertNotIn("about", connect.get("required", []))
        formal = next(t for t in mcp_server.TOOLS if t["name"] == "ink_reply")
        def item_fields(tool):
            return set(tool["inputSchema"]["properties"]["items"]["items"]["properties"])
        self.assertEqual(item_fields(tools["ink_reply"]), item_fields(formal))
        types = tools["ink_reply"]["inputSchema"]["properties"]["items"]["items"]["properties"]["type"]["enum"]
        self.assertEqual(types, mcp_server.REPLY_TYPES)
        self.assertEqual(rpc("initialize")["serverInfo"]["name"], "inkpad")
        for key in (mcp.AGY_CONV_KEY, "conversationId", "conversation_id"):
            self.assertEqual(mcp.resolve_sid({"_meta": {key: "某对话"}}), "某对话")

    def test_adapt_full_protocol(self):
        text = common.adapt_text(prompt.protocol())
        self.assertNotIn("mcp__inkpad__", text)
        self.assertNotRegex(text, r"用\s*Read|Read\s*逐页")
        self.assertIn("用 read_file 看", text)
        self.assertIn("图里清晰可辨时直接以图为准", text)
        self.assertIn("图里本身读不准、且关系到意思", text)
        self.assertEqual(common.adapt_text("用 Read 看 /books/Read/Read.png"), "用 read_file 看 /books/Read/Read.png")

    def test_concurrent_session_updates(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, INKPAD_AGY_STATE=tmp):
            def count(key):
                for _ in range(50):
                    def increment(record):
                        record[key] = record.get(key, 0) + 1
                    common.update_session("A", increment)
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                list(pool.map(count, ["第一项", "第二项"]))
            record = common.load_session("A")
            self.assertEqual((record["第一项"], record["第二项"]), (50, 50))

    def test_log_rotation(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, INKPAD_AGY_STATE=tmp):
            for name in ("bridge.log", "hook_errors.log", "mcp.log"):
                path = Path(tmp) / name
                old = b"a" * (1024 * 1024 + 1)
                path.write_bytes(old)
                path.with_suffix(".log.1").write_bytes(b"older")
                common.append_log(name, "只记进展")
                self.assertEqual(path.with_suffix(".log.1").read_bytes(), old)
                self.assertIn("只记进展", path.read_text("utf-8"))
                self.assertLess(path.stat().st_size, 100)

    def test_source_change_returns_reload(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, INKPAD_AGY_STATE=tmp, INKPAD_AGENTAPI="模拟"):
            source = Path(tmp) / "bridge.py"
            source.touch()
            with mock.patch.object(bridge, "__file__", str(source)):
                side = bridge.Sidecar()
                before = source.stat().st_mtime
                os.utime(source, (before + 10, before + 10))
                self.assertEqual(side.run(), bridge.RELOAD)
                self.assertTrue((Path(tmp) / "bridge.alive").is_file())
