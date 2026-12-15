"""工具说明的英文那一份 tool_text.en.ts（2026-12-13，AI 那一边的话加英文版）。

- 和中文那份同样的格式（export default 开头、一个换行结尾），node 读出来的和 JSON 一样；
- 两份的 JSON 树除了说明字串（description 下面的字）以外一模一样：键和次序、@host、@order、type、enum、required、数字、布尔；
  中文那份有说明的地方英文那份也有；
- 三家（claude、codex、agy）按 tools_for(host, "en") 展开后，说明里没有汉字和全角标点；
- 说明里引到的标记：中文那份的【草稿纸…】，英文那份在同一条说明里换成约定的英文标记，一一对得上。
中文那份展开后逐字节不变由 test_tool_text.py 的样本管着。
"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
import tool_text  # noqa: E402

HAN = re.compile(r"[　-〿一-鿿＀-￯]")
# 标记中英对照（照这一批的约定 CONVENTIONS.md）
MARKS = {
    "【草稿纸】": "[ThinkPaper]",
    "【草稿纸·快照】": "[ThinkPaper: snapshot]",
    "【草稿纸·整本】": "[ThinkPaper: notebook]",
    "【草稿纸·撤回】": "[ThinkPaper: withdrawn]",
    "【草稿纸·回答】": "[ThinkPaper: answer]",
    "【草稿纸·确认】": "[ThinkPaper: confirmed]",
    "【草稿纸·重写】": "[ThinkPaper: rewrite]",
}
ZH_MARK = re.compile(r"【草稿纸[^】]*】")
EN_MARK = re.compile(r"\[ThinkPaper[^\]]*\]")


def load(path):
    return json.loads(path.read_text("utf-8").removeprefix(tool_text.PREFIX))


def pairs(zh, en, path="", under_desc=False):
    """两棵树逐层对着走：结构不一样就报错；返回 [(路径, 中文说明, 英文说明)]。"""
    out = []
    if isinstance(zh, dict):
        if not isinstance(en, dict) or list(zh) != list(en):
            raise AssertionError(f"{path}: 键或次序不一样：{list(zh) if isinstance(zh, dict) else zh} / {list(en) if isinstance(en, dict) else en}")
        for k in zh:
            # description 下面（含它里面的 @host 分支）的字串是说明；属性名叫 description 的不算（这里没有这样的属性）
            out += pairs(zh[k], en[k], f"{path}.{k}", under_desc or k == "description")
    elif isinstance(zh, list):
        if not isinstance(en, list) or len(zh) != len(en):
            raise AssertionError(f"{path}: 列表长度不一样")
        for i, (a, b) in enumerate(zip(zh, en)):
            out += pairs(a, b, f"{path}[{i}]", under_desc)
    elif under_desc and isinstance(zh, str):
        if not isinstance(en, str) or not en.strip():
            raise AssertionError(f"{path}: 英文那份没有说明")
        out.append((path, zh, en))
    else:
        if type(zh) is not type(en) or zh != en:
            raise AssertionError(f"{path}: 说明以外的值不一样：{zh!r} / {en!r}")
    return out


class EnglishToolText(unittest.TestCase):
    def test_source_is_json_and_node_loads_the_same_data(self):
        source = tool_text.SOURCE_EN.read_bytes().replace(b"\r\n", b"\n")
        self.assertTrue(source.startswith(b"export default "))
        self.assertTrue(source.endswith(b"\n"))
        self.assertFalse(source.endswith(b"\n\n"))
        data = json.loads(source[len(b"export default "):])
        js = "const m = await import(process.argv[1]); process.stdout.write(JSON.stringify(m.default))"
        actual = subprocess.check_output(["node", "--input-type=module", "-e", js, tool_text.SOURCE_EN.as_uri()])
        self.assertEqual(actual, json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    def test_same_tree_except_descriptions(self):
        found = pairs(load(tool_text.SOURCE), load(tool_text.SOURCE_EN))
        self.assertGreater(len(found), 90)
        for path, zh, en in found:
            with self.subTest(path=path):
                self.assertRegex(zh, HAN, "中文那份的这条说明应当是中文")
                self.assertNotRegex(en, HAN)

    def test_no_chinese_outside_descriptions(self):
        """中文那份里，说明以外没有汉字（不然上面「说明以外一模一样」会把中文带进英文那份）。"""
        def walk(node, path, under_desc):
            if isinstance(node, dict):
                for k, v in node.items():
                    self.assertNotRegex(k, HAN, path)
                    walk(v, f"{path}.{k}", under_desc or k == "description")
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    walk(v, f"{path}[{i}]", under_desc)
            elif isinstance(node, str) and not under_desc:
                self.assertNotRegex(node, HAN, path)
        walk(load(tool_text.SOURCE), "", False)

    def test_expanded_english_has_no_chinese_for_each_host(self):
        for host in ("claude", "codex", "agy"):
            with self.subTest(host=host):
                zh, en = tool_text.tools_for(host), tool_text.tools_for(host, "en")
                self.assertEqual([t["name"] for t in en], [t["name"] for t in zh])
                text = json.dumps(en, ensure_ascii=False)
                self.assertIsNone(HAN.search(text), HAN.search(text) and text[max(0, HAN.search(text).start() - 40):HAN.search(text).end() + 10])
                self.assertEqual(text.count('"description"'), json.dumps(zh, ensure_ascii=False).count('"description"'))

    def test_markers_are_translated_one_to_one(self):
        for path, zh, en in pairs(load(tool_text.SOURCE), load(tool_text.SOURCE_EN)):
            with self.subTest(path=path):
                want = [MARKS[m] for m in ZH_MARK.findall(zh)]
                self.assertEqual(sorted(EN_MARK.findall(en)), sorted(want))

    def test_message_wording_quoted_in_english_tool_text_is_what_messages_say(self):
        """英文工具说明里引的消息里的说法（「消息里写着 …」），和英文消息（prompt_en）里真写出来的一样（带队合三路时加的，2026-12-14）。"""
        sys.path.insert(0, str(APP))
        import prompt_en
        said = " ".join(v if isinstance(v, str) else " ".join(map(str, v.values())) for v in prompt_en.EN.values()
                        if isinstance(v, (str, dict))).lower()
        text = tool_text.SOURCE_EN.read_text("utf-8")
        for phrase in ("the card at numbered badge", "Groups without a reading yet", "Decisions on suggestions", "split into"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase.lower(), text.lower())
                self.assertIn(phrase.lower().replace("the card at", "card at"), said)

    def test_codex_language_parameter_describes_the_new_order(self):
        """Codex 的 ink_connect language（fccd808 加的，2026-12-13 改了次序）：两份都讲新次序，不再说「起初是 zh」。"""
        for lang in ("zh", "en"):
            with self.subTest(lang=lang):
                connect = next(t for t in tool_text.tools_for("codex", lang) if t["name"] == "ink_connect")
                desc = connect["inputSchema"]["properties"]["language"]["description"]
                self.assertEqual(connect["inputSchema"]["properties"]["language"]["enum"], ["en", "zh"])
                self.assertIn("ai_language", desc)
                self.assertNotIn("initially zh", desc)
        zh = next(t for t in tool_text.tools_for("codex") if t["name"] == "ink_connect")["inputSchema"]["properties"]["language"]["description"]
        self.assertRegex(zh, HAN)
        for word in ("这个对话明说的优先", "沿用这个对话上次明说的", "平板上选的语言", "只在用户要求"):
            self.assertIn(word, zh)


if __name__ == "__main__":
    unittest.main()
