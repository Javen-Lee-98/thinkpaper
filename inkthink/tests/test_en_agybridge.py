"""Antigravity 桥（agybridge）给 AI 的话的英文版（2026-12-13）：英文表按名字、占位符和中文一样、缺了退回中文、
和 mcp_server 共有的几句一样；adapt_text 的英文改写（Read → read_file）；hint_of 不把 [ThinkPaper 开头的当成用户说的；
走一遍真的服务（模拟平板、假的 agentapi）：语言是英文时叫醒的话、ink_connect、出错的话里除了用户的内容没有汉字。
中文时一字不动由 test_agybridge 里原有的逐字核对守着。"""
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_agybridge as ta  # noqa: E402
import test_server as ts  # noqa: E402
import mcp_server  # noqa: E402
import prompt  # noqa: E402
from agybridge import bridge, common, hook, mcp  # noqa: E402

HAN = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
MODULES = (common, bridge, hook, mcp)


def fields(s):
    return sorted(set(re.findall(r"\{(\w*)", s)))


class EnglishTableTest(unittest.TestCase):
    def test_keys_are_names_of_chinese_constants_with_same_placeholders(self):
        for name, en in common.EN.items():
            with self.subTest(name=name):
                zh = [getattr(m, name) for m in MODULES if isinstance(getattr(m, name, None), str)]
                self.assertTrue(zh, "EN 的键要是 agybridge 里一句中文常量的名字")
                for z in zh:
                    self.assertEqual(fields(en), fields(z))
                self.assertIsNone(HAN.search(en), en)

    def test_every_chinese_constant_has_english(self):
        for m in MODULES:
            missing = [n for n in dir(m) if n.isupper() and isinstance(getattr(m, n), str)
                       and HAN.search(getattr(m, n)) and n not in common.EN]
            self.assertEqual(missing, [], m.__name__)

    def test_shared_sentences_match_mcp_server(self):
        """两边中文一字不差的那几句，英文也一样（ink_connect 的状态那几句两边拼法一样）。"""
        shared = [n for n in common.EN if n in mcp_server.EN
                  and all(getattr(m, n) == getattr(mcp_server, n) for m in MODULES if isinstance(getattr(m, n, None), str))]
        self.assertIn("CONNECT_HEAD", shared)
        for name in shared:
            self.assertEqual(common.EN[name], mcp_server.EN[name], name)

    def test_missing_english_falls_back_to_chinese(self):
        with mock.patch.dict(common.EN, clear=True):
            self.assertEqual(bridge.build_trigger_prompt("s1", "en"), bridge.build_trigger_prompt("s1", "zh"))
            self.assertEqual(mcp.say("NO_PATH", "en"), mcp.NO_PATH)
        self.assertTrue(bridge.build_trigger_prompt("s1", "en").startswith("[ThinkPaper] "))
        self.assertEqual(common.joined(["甲。", "乙。"], "zh"), "甲。乙。")
        self.assertEqual(common.joined(["A.", "B."], "en"), "A. B.")


class AdaptTextTest(unittest.TestCase):
    def test_english_read_becomes_read_file(self):
        self.assertEqual(common.adapt_text("[ThinkPaper] First use the Read tool to view these images."),
                         "[ThinkPaper] First use read_file to view these images.")
        self.assertEqual(common.adapt_text("View them page by page with Read.", "en"), "View them page by page with read_file.")
        for user in ("C:/Use Read/Read.png", "use Read/x.png", "with Read.me", "Read this", "the Read tool"):
            self.assertEqual(common.adapt_text(user, "en"), user)

    def test_chinese_rewrite_unchanged_and_language_from_marker(self):
        zh = "【草稿纸】先用 Read 看这张图，每页一张图，用 Read 逐页看。use Read to view"
        self.assertEqual(common.adapt_text(zh), "【草稿纸】先用 read_file 看这张图，每页一张图，用 read_file 逐页看。use Read to view")
        self.assertEqual(common.text_lang("[ThinkPaper: answer] x"), "en")
        self.assertEqual(common.text_lang("【草稿纸·回答】x"), "zh")
        self.assertEqual(common.text_lang("[ThinkPaper] x", "zh"), "zh")

    def test_english_rules_lose_read_once_prompt_has_english(self):
        """prompt 的英文规则有了以后（B 那一段），改写过的里不再有「用 Read 工具」的说法。现在 prompt_en 还空着时不查。"""
        en = prompt.protocol(lang="en")
        if en == prompt.protocol():
            self.skipTest("prompt 还没有英文规则")
        out = common.adapt_text(en, "en")
        self.assertIsNone(re.search(r"\b(use|using|with|via) (the )?Read\b", out, re.I), out)

    def test_hint_ignores_thinkpaper_messages(self):
        self.assertEqual(common.hint_of("[ThinkPaper] The user sent a page"), "")
        self.assertEqual(common.hint_of("【草稿纸】交来一页"), "")
        self.assertEqual(common.hint_of("Fix the proof"), "Fix the proof")


class EnglishRequestTest(unittest.TestCase):
    """真的服务、模拟平板、假的 agentapi（test_agybridge 的那套）：服务说这个对话用英文。"""
    setUp_ = ta.DeliveryTest.setUp
    tearDown = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j
    sid = ta.DeliveryTest.sid
    tool = ta.DeliveryTest.tool
    submit = ta.DeliveryTest.submit
    event = ta.DeliveryTest.event

    def setUp(self):
        self.setUp_()
        self.app.bridge.tablet_lang = "en"  # 没明说过的对话跟平板

    def ascii(self, text):
        text = text.replace(self.cwd.name, "")  # 文件夹名是用户的
        self.assertIsNone(HAN.search(text), text)
        return text

    def test_english_session_gets_no_chinese(self):
        status = self.ascii(self.tool("ink_connect", action="status"))
        self.assertTrue(status.startswith("ThinkPaper is connected (Gemini"), status)
        self.assertEqual(common.ai_lang(), "en")
        with mock.patch.object(prompt, "build_message", return_value="[ThinkPaper] A test page."):
            sub = self.submit()
        self.side.tick()
        trigger = self.calls[-1][3]
        self.ascii(trigger)
        self.assertIn(f"submission={sub}", trigger)
        self.assertEqual(ta.messages(self.event())[-1], "[ThinkPaper] A test page.")
        self.ascii(self.tool("ink_reply", submission=sub, items=[]))
        self.assertIn("There is no notebook called \"nope\"; the existing ones: Scratchpad",
                      self.ascii(self.tool("ink_scan", nb="nope")))  # 服务那边的报错
        self.ascii(self.tool("ink_show"))
        self.assertIn("File not found", self.ascii(self.tool("ink_show", path="missing.png")))
        self.ascii(self.tool("ink_ask"))
        self.ascii(self.tool("ink_confirm", questions=[]))
        self.ascii(self.tool("ink_edit", path="a.md", mode="bad"))


if __name__ == "__main__":
    unittest.main()
