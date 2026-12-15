"""三家交给 AI 的工具说明和固定规则，逐字节和样本比（批二 T2，2026-12-01）。

三家：Claude Code 插件（注册的工具；服务给的 prompt.protocol() 和插件在普通、WSL 环境放进系统提示的全文）、
Codex 用的小程序 mcp_server.py（initialize 的回话里带固定规则，tools/list 的回话）、
Antigravity 的桥 agybridge（initialize、tools/list 的回话；首次交稿经 PreInvocation 钩子注入的固定规则）。
样本在 tests/fixtures/tool_text/ 和 inkpad-plugin/inkpad/tests/（插件的注册对象、两种系统提示全文由 inkpad.test.tsx 比）。

以后谁改了哪一家的字（工具说明或固定规则），这里就报错：改的人同时更新样本，提交里看得到改了什么。
在 inkthink 目录可用 .venv/Scripts/python.exe -m tests.test_tool_text --update-samples 更新九份样本；
插件的 WSL 系统提示沿用原样本中 Ubuntu 环境追加的三句。
小程序和桥都起成子进程，--url / INKPAD_URL 指到连不上的端口，不碰 8765；桥的状态目录指到临时文件夹。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parents[1]
FIX = APP / "tests" / "fixtures" / "tool_text"
PLUGIN_SAMPLE = APP.parent / "inkpad-plugin" / "inkpad" / "tests" / "tools_sample.ts"
DEAD = "http://127.0.0.1:9"
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "codex-mcp-client", "version": "1.0"}}}
LIST = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}

sys.path.insert(0, str(APP))
import prompt  # noqa: E402
import tool_text  # noqa: E402
from agybridge import common, hook  # noqa: E402


def fixture(name):
    # 样本里的字都是 JSON 转义过的或纯文本，本来没有回车；别处用 autocrlf 检出时多出的回车去掉再比
    return (FIX / name).read_bytes().replace(b"\r\n", b"\n")


def talk(args, env, cwd):
    """发 initialize、tools/list，原样收回两行字节。"""
    p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=cwd, env=env)
    try:
        lines = []
        for req in (INIT, LIST):
            p.stdin.write((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
            p.stdin.flush()
            while True:
                line = p.stdout.readline()
                if not line:
                    raise AssertionError("子进程没回话")
                if json.loads(line).get("id") == req["id"]:
                    lines.append(line)
                    break
        return lines
    finally:
        p.stdin.close()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stdout.close()


def first_agy_protocol(proto, state):
    with mock.patch.dict(os.environ, INKPAD_AGY_STATE=str(state)), \
            mock.patch.object(common, "http_json", return_value=(True, {"ok": True})):
        common.save_protocol(proto)
        common.atomic_text(common.inbox_path("page"), "测试正文")
        common.atomic_text(common.sent_path("session"), json.dumps({"sub": "page"}))
        out = hook.handle("PreInvocation", {"conversationId": "session"})
        protocol, body = [step["systemMessage"]["systemMessage"] for step in out["injectSteps"]]
        if body != "测试正文":
            raise AssertionError("首次交稿的第二条系统消息应为测试正文")
        return protocol.encode("utf-8")


def outputs():
    """三家现在实际交出去的字节：{样本文件名: 字节}。"""
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ)
        for k in ("INKPAD_URL", "INKPAD_AI", "INKPAD_WAIT"):
            env.pop(k, None)
        env.update(INKPAD_CODEX=str(Path(tmp) / "没有这个程序"), INKPAD_WAKE="auto", PYTHONIOENCODING="utf-8")
        out["codex_initialize.jsonl"], out["codex_tools_list.jsonl"] = talk(
            [sys.executable, "-B", str(APP / "mcp_server.py"), "--url", DEAD], env, tmp)
        env = dict(env, INKPAD_URL=DEAD, INKPAD_AGY_STATE=str(Path(tmp) / "agy-state"))
        out["agy_initialize.jsonl"], out["agy_tools_list.jsonl"] = talk([sys.executable, "-B", "-m", "agybridge.mcp"], env, APP)
        proto = prompt.protocol()
        out["agy_protocol.txt"] = first_agy_protocol(proto, Path(tmp) / "first-page")
    out["claude_system.txt"] = proto.encode("utf-8")
    return out


def claude_sample():
    tools = json.dumps(tool_text.tools_for("claude"), ensure_ascii=False, separators=(",", ":"))
    return ("export default " + tools + "\n").encode("utf-8")


def read_protocol_sample(path):
    return json.loads(path.read_text("utf-8").removeprefix(tool_text.PREFIX))


def update_samples(output_dir=None):
    """不指定目录时原地更新；指定时把九份同名文件写到该目录。"""
    native = PLUGIN_SAMPLE.with_name("protocol_native.ts")
    wsl = PLUGIN_SAMPLE.with_name("protocol_wsl.ts")
    old_native, old_wsl = read_protocol_sample(native), read_protocol_sample(wsl)
    if not old_wsl.startswith(old_native):
        raise ValueError("protocol_wsl.ts 应以 protocol_native.ts 的全文开头，无法提取 WSL 附加说明。")
    samples = {FIX / name: data for name, data in outputs().items()}
    samples[PLUGIN_SAMPLE] = claude_sample()
    protocol = samples[FIX / "claude_system.txt"].decode("utf-8")
    for path, text in ((native, protocol), (wsl, protocol + old_wsl[len(old_native):])):
        samples[path] = (tool_text.PREFIX + json.dumps(text, ensure_ascii=False) + "\n").encode("utf-8")
    if output_dir is not None:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
    for path, data in samples.items():
        target = path if output_dir is None else output_dir / path.name
        target.write_bytes(data)


class ToolTextSource(unittest.TestCase):
    def test_source_is_json_and_node_loads_the_same_data(self):
        source = tool_text.SOURCE.read_bytes().replace(b"\r\n", b"\n")
        self.assertTrue(source.startswith(b"export default "))
        self.assertTrue(source.endswith(b"\n"))
        self.assertFalse(source.endswith(b"\n\n"))
        data = json.loads(source[len(b"export default "):])
        js = "const m = await import(process.argv[1]); process.stdout.write(JSON.stringify(m.default))"
        actual = subprocess.check_output(["node", "--input-type=module", "-e", js, tool_text.SOURCE.as_uri()])
        self.assertEqual(actual, json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    def test_claude_expansion_matches_compact_plugin_sample(self):
        self.assertEqual(claude_sample(), PLUGIN_SAMPLE.read_bytes().replace(b"\r\n", b"\n"))

    def test_plugin_protocol_input_matches_service_fixture(self):
        sample = PLUGIN_SAMPLE.with_name("protocol_native.ts").read_text("utf-8")
        self.assertEqual(json.loads(sample.removeprefix(tool_text.PREFIX)).encode("utf-8"), fixture("claude_system.txt"))

    def test_order_references_existing_keys_for_each_host(self):
        source = json.loads(tool_text.SOURCE.read_text("utf-8").removeprefix(tool_text.PREFIX))

        def check(node, host, path):
            if isinstance(node, list):
                for i, item in enumerate(node):
                    check(item, host, f"{path}[{i}]")
            elif isinstance(node, dict):
                if "@host" in node:
                    for hosts, choice in node["@host"].items():
                        if host in hosts.split(","):
                            check(choice, host, path)
                            break
                    return
                order = tool_text._expand(node.get("@order", []), host)
                if order is not tool_text._MISSING:
                    for key in order:
                        with self.subTest(host=host, path=path, key=key):
                            self.assertIn(key, node)
                            self.assertNotEqual(key, "@order")
                            self.assertIsNot(tool_text._expand(node[key], host), tool_text._MISSING)
                for key, child in node.items():
                    if key != "@order":
                        check(child, host, f"{path}.{key}")

        for host in ("claude", "codex", "agy"):
            check(source, host, "tools")

    def test_nested_host_choices_omit_missing_fields_and_items(self):
        source = {"@host": {"agy": {
            "x": {"@host": {"claude": 1}},
            "items": [
                {"@host": {"agy": {"@host": {"agy": "保留"}}}},
                {"@host": {"codex": 2}},
            ],
        }}}
        self.assertEqual(tool_text._expand(source, "agy"), {"items": ["保留"]})

    def test_comma_separated_hosts_share_a_choice(self):
        source = [{"@host": {"claude,codex": "共用", "agy": "桥"}}]
        for host, value in (("claude", "共用"), ("codex", "共用"), ("agy", "桥")):
            with self.subTest(host=host):
                self.assertEqual(tool_text._expand(source, host), [value])

    def test_empty_lists_survive_expansion(self):
        self.assertEqual(tool_text._expand({"items": [], "@order": []}, "claude"), {"items": []})

    def test_order_skips_missing_keys_and_keeps_unlisted_keys(self):
        source = {"a": 1, "b": 2, "@order": ["missing", "b"]}
        self.assertEqual(list(tool_text._expand(source, "agy").items()), [("b", 2), ("a", 1)])

    def test_mcp_modules_read_the_source(self):
        # 两个入口重新导入时只把出处（中文、英文两份，2026-12-13 加英文）指向临时副本；其余代码（含两份 TOOLS 的初始化）原样运行。
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name, src, marker in (("tool_text.ts", tool_text.SOURCE, "T2_SAMPLE_MARKER"),
                                      ("tool_text.en.ts", tool_text.SOURCE_EN, "EN_SAMPLE_MARKER")):
                path = Path(tmp) / name
                data = json.loads(src.read_text("utf-8").removeprefix(tool_text.PREFIX))
                data["ink_show"]["description"] = marker
                path.write_text(tool_text.PREFIX + json.dumps(data), encoding="utf-8")
                paths.append(str(path))
            script = """
import sys
from pathlib import Path
import tool_text
tool_text.SOURCE, tool_text.SOURCE_EN = Path(sys.argv[1]), Path(sys.argv[2])
import mcp_server
from agybridge import mcp
for tools in (mcp_server.TOOLS, mcp.TOOLS, mcp_server.tools("zh"), mcp.tools("zh"), mcp_server.tools("en"), mcp.tools("en")):
    show = next(t for t in tools if t["name"] == "ink_show")
    print(show["description"])
"""
            out = subprocess.check_output([sys.executable, "-B", "-c", script, *paths], cwd=APP)
            self.assertEqual(out.splitlines(), [b"T2_SAMPLE_MARKER"] * 4 + [b"EN_SAMPLE_MARKER"] * 2)

    def test_english_source_has_the_same_shape(self):
        """英文那一份（2026-12-13 先原样拷了中文的，翻译的人再改）：三家展开后工具、参数的名字和次序和中文的一样。"""
        def shape(node):
            if isinstance(node, dict):
                return {k: shape(v) for k, v in node.items() if k not in ("description", "title")}
            if isinstance(node, list):
                return [v if isinstance(v, str) else shape(v) for v in node]  # enum、required 里的字照原样比
            return type(node).__name__
        for host in ("claude", "codex", "agy"):
            with self.subTest(host=host):
                self.assertEqual(shape(tool_text.tools_for(host, "en")), shape(tool_text.tools_for(host)))


class ToolTextSamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = outputs()

    def test_each_host_matches_its_sample(self):
        for name, data in self.out.items():
            with self.subTest(sample=name):
                self.assertEqual(data, fixture(name), f"{name} 和样本不一样：改了字就同时更新 tests/fixtures/tool_text/{name}")

    def test_samples_are_real(self):
        """样本不能是空的、也不能是错的那几家：防止比对空过。"""
        codex = json.loads(fixture("codex_tools_list.jsonl"))["result"]["tools"]
        agy = json.loads(fixture("agy_tools_list.jsonl"))["result"]["tools"]
        claude = json.loads(PLUGIN_SAMPLE.read_text("utf-8").removeprefix("export default "))
        self.assertEqual([t["name"] for t in claude],
                         ["ink_reply", "ink_show", "ink_snapshot", "ink_import", "ink_scan", "ink_confirm", "ink_ask", "ink_edit"])
        self.assertEqual(len(codex), 10)
        self.assertEqual(len(agy), 9)
        self.assertIn("instructions", json.loads(fixture("codex_initialize.jsonl"))["result"])
        self.assertNotIn("instructions", json.loads(fixture("agy_initialize.jsonl"))["result"])  # 桥的 initialize 不带固定规则（现状，T2 照留）
        self.assertGreater(len(fixture("agy_protocol.txt")), 1000)


class TestUpdateSamples(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.dest = self.tmp / "generated"
        # 即使更新器误写回默认路径，也在它动到仓库样本之前报错。
        write_bytes = Path.write_bytes

        def write_in_tmp(path, data):
            self.assertTrue(path.is_relative_to(self.tmp), f"样本写到了临时目录以外：{path}")
            return write_bytes(path, data)

        guard = mock.patch.object(Path, "write_bytes", write_in_tmp)
        guard.start()
        self.addCleanup(guard.stop)

    def test_regenerates_all_nine_samples_byte_for_byte(self):
        update_samples(self.dest)
        originals = [*FIX.iterdir(), PLUGIN_SAMPLE, PLUGIN_SAMPLE.with_name("protocol_native.ts"),
                     PLUGIN_SAMPLE.with_name("protocol_wsl.ts")]
        self.assertEqual(len(originals), 9)
        self.assertEqual({p.name for p in self.dest.iterdir()}, {p.name for p in originals})
        for path in originals:
            with self.subTest(sample=path.name):
                self.assertEqual((self.dest / path.name).read_bytes(), path.read_bytes().replace(b"\r\n", b"\n"))

    def test_new_protocol_reaches_native_wsl_and_text_fixtures(self):
        marker = '新规则\n"更新样本"'
        native, wsl = "protocol_native.ts", "protocol_wsl.ts"
        old_native = read_protocol_sample(PLUGIN_SAMPLE.with_name(native))
        suffix = read_protocol_sample(PLUGIN_SAMPLE.with_name(wsl)).removeprefix(old_native)
        with mock.patch.object(prompt, "protocol", return_value=marker):
            update_samples(self.dest)
        self.assertEqual(read_protocol_sample(self.dest / native), marker)
        self.assertEqual(read_protocol_sample(self.dest / wsl), marker + suffix)
        for name in ("claude_system.txt", "agy_protocol.txt"):
            with self.subTest(sample=name):
                self.assertEqual((self.dest / name).read_bytes(), marker.encode("utf-8"))

    def test_mismatched_protocol_samples_write_nothing(self):
        for name, text in (("protocol_native.ts", "old"), ("protocol_wsl.ts", "different")):
            (self.tmp / name).write_bytes((tool_text.PREFIX + json.dumps(text)).encode("utf-8"))
        self.dest.mkdir()
        with mock.patch(__name__ + ".PLUGIN_SAMPLE", self.tmp / PLUGIN_SAMPLE.name):
            with self.assertRaisesRegex(ValueError, "protocol_wsl.ts"):
                update_samples(self.dest)
        self.assertEqual(list(self.dest.iterdir()), [])


if __name__ == "__main__":
    if sys.argv[1:] == ["--update-samples"]:
        update_samples()
    else:
        unittest.main()
