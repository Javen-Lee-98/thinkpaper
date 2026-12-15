"""把生成出来的 Antigravity 插件按平台的用法真跑一遍（进程一级）。

平台做的事由这里扮演：后台进程用 `python bridge.py` 起（当前目录是它所在的文件夹），钩子用 `python scripts/hook.py <事件>` 起
（当前目录是插件根目录），小程序经标准输入输出说 MCP。agentapi 换成一个假的 .BAT（Windows 上真的 agentapi 就是 .BAT，
所以那句短话照样要过一遍批处理的传参）：它记下收到的参数，并像平台那样在那个对话里起一轮——跑一次 PreInvocation 钩子，把钩子的输出存下来。
草稿纸服务是测试里起的临时服务。能找到系统的 python 就用它（装进 Antigravity 后是它在跑，不是 .venv 里的）。

没法在这里验的：平台真的会不会按这些文件的写法去起后台进程和钩子、injectSteps 注进去模型看不看得到——那要在真的 Antigravity 窗口里试。
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools"))
import test_server as ts
import agy_plugin

SID = "0b1f6f6e-1111-4222-8333-444455556666"

FAKE_AGENTAPI = r'''
import json, os, subprocess, sys
from pathlib import Path
here = Path(__file__).resolve().parent
args = sys.argv[1:]
with (here / "calls.jsonl").open("a", encoding="utf-8") as f:
    f.write(json.dumps(args, ensure_ascii=False) + "\n")
if args[0] == "get-conversation-metadata":
    meta = {"workspaceUris": [Path(os.environ["E2E_CWD"]).as_uri()]}
    sys.stdout.write(json.dumps({"response": {"conversationMetadata": {"metadata": meta}}}))
elif args[0] == "send-message":
    # 平台在那个对话里起一轮：先跑 PreInvocation 钩子。lastUserInput 还是用户上一句打的话（平台不把这句短话放进去）
    sid = [a for a in args[1:] if not a.startswith("--")][0]
    event = {"conversationId": sid, "workspacePaths": [os.environ["E2E_CWD"]], "lastUserInput": "/ink", "invocationNum": 1}
    run = subprocess.run([os.environ["E2E_PYTHON"], "scripts/hook.py", "PreInvocation"], cwd=os.environ["E2E_PLUGIN"],
                         input=json.dumps(event, ensure_ascii=False).encode("utf-8"), capture_output=True)
    with (here / "turns.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"code": run.returncode, "out": run.stdout.decode("utf-8"), "err": run.stderr.decode("utf-8", "replace")},
                           ensure_ascii=False) + "\n")
    sys.stdout.write("{}")
'''


def jsonl(path):
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()] if path.exists() else []


@unittest.skipUnless(os.name == "nt", "假的 agentapi 是 .BAT，只在 Windows 上跑")
class AgyEndToEndTest(unittest.TestCase):
    call = ts.HttpTest.call
    j = ts.HttpTest.j

    def setUp(self):
        ts.HttpTest.setUp(self)
        self.addCleanup(ts.HttpTest.tearDown, self)
        tmp = Path(self.tmp.name)
        self.python = shutil.which("python") or sys.executable
        self.cwd = tmp / "项目 文件夹"
        self.cwd.mkdir()
        self.fake = tmp / "fake"
        self.fake.mkdir()
        (self.fake / "agentapi.py").write_text(FAKE_AGENTAPI, "utf-8")
        bat = self.fake / "agentapi.BAT"
        bat.write_text(f'@echo off\r\n"{self.python}" "%~dp0agentapi.py" %*\r\n', "utf-8")
        self.plugin = agy_plugin.build(tmp / "生成件", url=self.base)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("INKPAD_", "ANTIGRAVITY_"))}
        self.env.update(PYTHONDONTWRITEBYTECODE="1", INKPAD_AGY_STATE=str(tmp / "状态"), INKPAD_AGENTAPI=str(bat),
                        E2E_CWD=str(self.cwd), E2E_PYTHON=self.python, E2E_PLUGIN=str(self.plugin))
        self.sidecar = subprocess.Popen([self.python, "bridge.py"], cwd=self.plugin / "sidecars" / "bridge", env=self.env,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.addCleanup(self.stop_sidecar)
        self.mcp = subprocess.Popen([self.python, str(self.plugin / "scripts" / "mcp_server.py")], env=self.env,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop_mcp)
        self.next_id = 0

    def stop_sidecar(self):
        self.sidecar.kill()
        self.sidecar.communicate(timeout=10)

    def stop_mcp(self):
        self.mcp.stdin.close()
        self.mcp.wait(timeout=10)
        self.mcp.stdout.close()
        self.mcp.stderr.close()

    def rpc(self, method, **params):
        self.next_id += 1
        line = json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params}, ensure_ascii=False)
        self.mcp.stdin.write(line.encode("utf-8") + b"\n")
        self.mcp.stdin.flush()
        got = []
        reader = threading.Thread(target=lambda: got.append(self.mcp.stdout.readline()), daemon=True)
        reader.start()
        reader.join(60)
        self.assertTrue(got and got[0], "小程序没有回话")
        reply = json.loads(got[0].decode("utf-8"))
        self.assertEqual(reply["id"], self.next_id)
        self.assertNotIn("error", reply, reply)
        return reply["result"]

    def tool(self, name, **arguments):
        result = self.rpc("tools/call", name=name, arguments=arguments,
                          _meta={"antigravity.google/conversation_id": SID})
        return result["content"][0]["text"]

    def hook(self, event, **data):
        payload = dict(conversationId=SID, workspacePaths=[str(self.cwd)], **data)
        run = subprocess.run([self.python, "scripts/hook.py", event], cwd=self.plugin, env=self.env,
                             input=json.dumps(payload, ensure_ascii=False).encode("utf-8"), capture_output=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr.decode("utf-8", "replace"))
        return json.loads(run.stdout.decode("utf-8"))

    def stages(self, sub):
        return [r["stage"] for r in jsonl(self.app.data / "metrics" / "rounds.jsonl") if r["id"] == sub and r["sid"] == SID]

    def wait_for(self, what, check, seconds=30):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return
            self.assertIsNone(self.sidecar.poll(), "后台进程退出了")
            time.sleep(0.2)
        self.fail("没等到：" + what)

    def test_page_goes_into_the_conversation_and_the_answer_comes_back(self):
        # 握手、工具单
        self.assertEqual(self.rpc("initialize", protocolVersion="2025-06-18", capabilities={})["serverInfo"]["name"], "inkpad")
        names = [t["name"] for t in self.rpc("tools/list")["tools"]]
        self.assertIn("ink_reply", names)
        self.assertNotIn("ink_wait", names)
        # 接上：后台进程在跑（心跳）才说「会自己进这个对话」；文件夹是从平台问来的
        self.wait_for("后台进程的心跳", lambda: (Path(self.env["INKPAD_AGY_STATE"]) / "bridge.alive").is_file())
        text = self.tool("ink_connect")
        self.assertIn("已接上草稿纸（Gemini，文件夹「项目 文件夹」）", text)
        self.assertIn("会自己进这个对话", text)
        for secret in ("http", SID, str(self.cwd), self.app.code):
            self.assertNotIn(secret, text)
        self.wait_for("对话出现在服务的列表里", lambda: SID in {s["sid"] for s in self.app.bridge.alive()})
        self.assertEqual(self.app.bridge.sessions[SID]["ai"], "Gemini")
        self.assertEqual(Path(self.app.bridge.sessions[SID]["cwd"]), self.cwd)

        # 平板交一页：后台进程取到 → 叫假的 agentapi 送短话 → 「平台」起一轮跑钩子 → 钩子认领、向服务确认、注入规则和正文
        status, sent = self.j("POST", "/api/send", ts.send_payload(target=SID))
        self.assertEqual(status, 200, sent)
        sub = sent["id"]
        self.wait_for("这一页进了对话", lambda: "reading" in self.stages(sub))
        self.assertEqual(self.stages(sub)[:3], ["sent", "delivered", "reading"])
        send, = [c for c in jsonl(self.fake / "calls.jsonl") if c[0] == "send-message"]
        self.assertEqual(send[:3], ["send-message", "--title=ThinkPaper", SID])
        self.assertEqual(len(send), 4)  # 那句短话过了批处理的传参还是完整的一个参数
        self.assertTrue(send[3].startswith("【草稿纸】平板上交来了新的一页（submission=" + sub + "）"), send[3])
        self.assertTrue(send[3].endswith("直接结束这一轮。"), send[3])
        self.wait_for("钩子跑完、假的 agentapi 记下了它的输出", lambda: jsonl(self.fake / "turns.jsonl"))  # 服务先记下「在看」，钩子的进程才退出
        turn, = jsonl(self.fake / "turns.jsonl")
        self.assertEqual((turn["code"], turn["err"]), (0, ""))
        rules, body = [s["systemMessage"]["systemMessage"] for s in json.loads(turn["out"])["injectSteps"]]
        self.assertIn("ink_reply", rules)
        self.assertNotIn("mcp__inkpad__", rules + body)
        self.assertIn(sub, body)
        self.assertIn("read_file", body)
        # 这一轮里：读交来的图带着 reason 放行；别处的文件不替用户批准（回 allow 是交给平台默认的权限，不能回空的）
        image = next((self.app.data / "submissions" / sub).glob("*.*"))
        allow = self.hook("PreToolUse", toolCall={"name": "read_file", "args": {"path": str(image)}})
        self.assertEqual(allow.get("decision"), "allow")
        self.assertEqual(self.hook("PreToolUse", toolCall={"name": "read_file", "args": {"path": str(self.app.data / "access_code.txt")}}),
                         {"decision": "allow"})
        # 写回纸上，作者记的是这个对话
        self.assertIn("已写回", self.tool("ink_reply", submission=sub, items=[{"type": "note", "anchor": "g1", "text": "端到端写回"}]))
        entry, = self.app.take_pending("scratch", 0)
        self.assertEqual((entry["author"]["sid"], entry["author"]["ai"]), (SID, "Gemini"))
        self.assertEqual(entry["items"][0]["text"], "端到端写回")
        # 这一轮结束
        self.assertEqual(self.hook("Stop"), {})
        self.wait_for("这一轮结束报给了服务", lambda: self.stages(sub)[-1] == "done")
        self.assertEqual(self.stages(sub), ["sent", "delivered", "reading", "replied", "done"])
        # 没人接的页不重复送：再等两圈，仍只有那一次
        time.sleep(3.5)
        self.assertEqual(len([c for c in jsonl(self.fake / "calls.jsonl") if c[0] == "send-message"]), 1)
        self.assertIsNone(self.sidecar.poll())


if __name__ == "__main__":
    unittest.main()
