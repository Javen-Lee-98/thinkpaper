"""给 AI 的话里挪成常量的中文（server.py、mcp_server.py、agybridge 的四个文件）钉成一份快照：改一个字就报错（2026-12-14，F1 补的）。

2026-12-13 那一批把这几个文件里经 say(...) 出去的中文从函数里挪成了常量，改前改后没有逐字核对过的测试（审查 H）。
快照 fixtures/zh_constants.json 由草稿文件夹里的 gen_zh_snapshot.py 生成：按改前的代码（e7470ae，fccd808 来的句子看 865dfa5）
里的字符串找原句，找到的记下在哪一版找到的（found），找不到的（这一批新加的句子、原来是拼出来的）照现在的值钉住、列在 not_found 里。
这里逐条比；这几个文件里新加了经 say 出去的常量、快照里没有的，也报错（重新生成快照，看一眼差异再提交）。"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import mcp_server  # noqa: E402
import server  # noqa: E402
import server_en  # noqa: E402
from agybridge import bridge, common, hook, mcp as agymcp  # noqa: E402

SNAPSHOT = Path(__file__).resolve().parent / "fixtures" / "zh_constants.json"
# say("X")、msg("X")、self.message("X")、common.say("X", X)：第一个参数是常量名
SAY_NAME = re.compile(r"\b(?:say_n|say|msg|message)\(\s*\"([A-Z][A-Z0-9_]*)\"")

# (模块在快照里的名字, 模块, 它的源文件, 这一组的英文表)
GROUPS = (
    ((("server", server),), ("server.py",), server_en.EN),
    ((("mcp_server", mcp_server),), ("mcp_server.py",), mcp_server.EN),
    ((("agybridge.common", common), ("agybridge.bridge", bridge), ("agybridge.hook", hook), ("agybridge.mcp", agymcp)),
     ("agybridge/common.py", "agybridge/bridge.py", "agybridge/hook.py", "agybridge/mcp.py"), common.EN),
)


def constants():
    """这几个文件里经 say 出去的常量（英文表的键，加上源文件里 say/msg/message 直接点名的）此刻的中文值：{"模块.名字": 值}。"""
    out = {}
    for mods, files, en in GROUPS:
        names = set(en)
        for rel in files:
            names |= set(SAY_NAME.findall((ROOT / rel).read_text("utf-8")))
        for label, mod in mods:
            for name in sorted(names):
                value = getattr(mod, name, None)
                if isinstance(value, str):
                    out[f"{label}.{name}"] = value
    return out


class ZhConstantsSnapshot(unittest.TestCase):
    def setUp(self):
        self.snap = json.loads(SNAPSHOT.read_text("utf-8"))
        self.pinned = {**self.snap["found"], **self.snap["not_found"]}

    def test_every_constant_matches_the_snapshot(self):
        now = constants()
        for key, value in now.items():
            with self.subTest(key=key):
                self.assertIn(key, self.pinned, "新加了经 say 出去的常量：重新生成快照（gen_zh_snapshot.py），看一眼差异")
                entry = self.pinned[key]
                self.assertEqual(value, entry["value"], "中文改了：语言是 zh 时送给 AI 的字要逐字节不变")

    def test_snapshot_has_no_stale_entries(self):
        self.assertEqual(set(self.pinned) - set(constants()), set(), "快照里有现在已经没有的常量")

    def test_found_entries_record_where(self):
        self.assertGreater(len(self.snap["found"]), 100)
        for key, entry in self.snap["found"].items():
            self.assertIn(entry.get("rev"), ("e7470ae", "865dfa5"), key)


if __name__ == "__main__":
    unittest.main()
