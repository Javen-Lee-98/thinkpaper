"""最小 MCP 探针服务（只用 Python 自带库）：把客户端发来的每条 JSON-RPC 消息原样记到文件里。

用途：在真实的命令行 AI（例如 agy）里临时登记一次，实测：
1. initialize 请求里的 params.clientInfo（name / title / version）和 protocolVersion；
2. tools/call 请求里的 params._meta（看是否带 conversationId / threadId 等会话编号）；
3. probe_ping 带 sleep 参数时客户端工具调用的超时行为（以及超时后是否发 notifications/cancelled）。

只记录经标准输入收到的 JSON-RPC 消息，不读也不写环境变量、配置文件或密钥。

用法：
    python inkthink/tools/mcp_probe.py --out <记录文件.jsonl>
"""

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

TOOL = {
    "name": "probe_ping",
    "description": "最小探针工具：把收到的 MCP 请求原样记到文件里，可选等待若干秒（用来测超时）。",
    "inputSchema": {
        "type": "object",
        "properties": {
            "sleep": {"type": "number", "description": "等待秒数，默认 0，最多 600"},
        },
    },
}


class ProbeServer:
    def __init__(self, out_path, inp=None, out=None):
        self.out_path = Path(out_path)
        self.inp = inp or sys.stdin.buffer
        self.out = out or sys.stdout.buffer
        self.out_lock = threading.Lock()
        self.file_lock = threading.Lock()
        self.cancels = {}

    def record(self, msg):
        line = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "msg": msg}, ensure_ascii=False) + "\n"
        with self.file_lock:
            self.out_path.parent.mkdir(parents=True, exist_ok=True)
            with self.out_path.open("a", encoding="utf-8", newline="\n") as f:
                f.write(line)
                f.flush()

    def send(self, msg):
        data = json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        with self.out_lock:
            try:
                self.out.write(data)
                self.out.flush()
            except (OSError, ValueError):
                pass

    def result(self, mid, res):
        self.send({"jsonrpc": "2.0", "id": mid, "result": res})

    def error(self, mid, code, message):
        self.send({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}})

    def run_ping(self, mid, key, ev, args):
        try:
            raw_sleep = args.get("sleep") if isinstance(args, dict) else 0
            try:
                secs = float(raw_sleep) if raw_sleep is not None and not isinstance(raw_sleep, bool) else 0.0
            except (TypeError, ValueError):
                secs = 0.0
            secs = max(0.0, min(600.0, secs))
            t0 = time.monotonic()
            if secs > 0:
                ev.wait(secs)
            if ev.is_set():
                return
            waited = time.monotonic() - t0
            self.result(mid, {"content": [{"type": "text", "text": f"probe_ping ok (waited {waited:.1f}s)"}]})
        finally:
            self.cancels.pop(key, None)

    def handle(self, msg):
        self.record(msg)
        if not isinstance(msg, dict):
            self.error(None, -32600, "Invalid Request")
            return
        method, has_id, mid = msg.get("method"), "id" in msg, msg.get("id")
        if method is None:
            return
        if not isinstance(method, str):
            if has_id:
                self.error(mid, -32600, "Invalid Request")
            return
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if not has_id:
            if method == "notifications/cancelled":
                ev = self.cancels.get(json.dumps(params.get("requestId")))
                if ev:
                    ev.set()
            return
        if method == "initialize":
            asked = params.get("protocolVersion")
            version = asked if isinstance(asked, str) and asked else "2025-11-25"
            self.result(mid, {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "inkpad-probe", "version": "0.1.0"},
            })
        elif method == "ping":
            self.result(mid, {})
        elif method == "tools/list":
            self.result(mid, {"tools": [TOOL]})
        elif method == "tools/call":
            if params.get("name") != TOOL["name"]:
                self.error(mid, -32602, f"Unknown tool: {params.get('name')}")
                return
            key, ev = json.dumps(mid), threading.Event()
            self.cancels[key] = ev
            threading.Thread(target=self.run_ping, args=(mid, key, ev, params.get("arguments")), daemon=True).start()
        else:
            self.error(mid, -32601, f"Method not found: {method}")

    def serve(self):
        try:
            while True:
                raw = self.inp.readline()
                if not raw:
                    break
                line = raw.strip().lstrip(b"\xef\xbb\xbf")
                if not line:
                    continue
                try:
                    msg = json.loads(line.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    self.error(None, -32700, "Parse error")
                    continue
                self.handle(msg)
        except KeyboardInterrupt:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(description="最小 MCP 探针服务：把收到的 JSON-RPC 请求原样记到文件")
    ap.add_argument("--out", default=os.environ.get("INKPAD_PROBE_OUT") or "mcp_probe.jsonl", help="记录文件路径（JSONL）")
    opts = ap.parse_args(argv)
    ProbeServer(opts.out).serve()


if __name__ == "__main__":
    main()
