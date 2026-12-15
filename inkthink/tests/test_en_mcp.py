"""mcp_server.py 给 AI 的话的英文版（2026-12-13）：英文表按名字、占位符和中文一样、缺了退回中文；for_ai 的英文改写；
真起一个 mcp_server 子进程、这个对话说要英文时，工具结果里除了用户的内容（路径、名字）和别人管的那几段（prompt 的规则、页面消息）没有汉字。
中文时一字不动由 test_mcp_server 里原有的逐字核对守着。"""
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mcp_server  # noqa: E402
import prompt  # noqa: E402
import test_server as ts  # noqa: E402
from test_mcp_server import Client, QUEUE_META, USER_META, text_of  # noqa: E402

HAN = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")  # 汉字和中文标点


def fields(s):
    return sorted(set(re.findall(r"\{(\w*)", s)))


class EnglishTableTest(unittest.TestCase):
    def test_keys_are_names_of_chinese_constants_with_same_placeholders(self):
        for name, en in mcp_server.EN.items():
            with self.subTest(name=name):
                zh = getattr(mcp_server, name, None)
                self.assertIsInstance(zh, str, "EN 的键要是本文件里一句中文常量的名字")
                self.assertEqual(fields(en), fields(zh))
                self.assertIsNone(HAN.search(en), en)

    def test_every_chinese_constant_has_english(self):
        missing = [n for n in dir(mcp_server) if n.isupper() and isinstance(getattr(mcp_server, n), str)
                   and HAN.search(getattr(mcp_server, n)) and n not in mcp_server.EN]
        self.assertEqual(missing, [])

    def test_missing_english_falls_back_to_chinese(self):
        with mock.patch.dict(mcp_server.EN, clear=True):
            self.assertEqual(mcp_server.say("WAKE_MESSAGE", "en"), mcp_server.WAKE_MESSAGE)
            link = mcp_server.Link(mcp_server.Bridge("http://127.0.0.1:9"), "x", "paper", ".", "Codex")
            link.language = "en"
            self.assertEqual(link.message("OFFLINE"), mcp_server.OFFLINE)
        self.assertEqual(mcp_server.say("WAKE_MESSAGE", "zh"), mcp_server.WAKE_MESSAGE)
        self.assertTrue(mcp_server.say("WAKE_MESSAGE", "en").startswith("[ThinkPaper] "))
        self.assertTrue(mcp_server.say("LATE_HEAD", "en").startswith("[ThinkPaper: answer]"))

    def test_joined(self):
        self.assertEqual(mcp_server.joined(["甲。", "", "乙。"], "zh"), "甲。乙。")
        self.assertEqual(mcp_server.joined(["A.", "", "B.", " C.", "\n\nD."], "en"), "A. B. C.\n\nD.")


class ForAiEnglishTest(unittest.TestCase):
    def test_read_rewrites(self):
        en = lambda t, attached=False: mcp_server.for_ai(t, attached, lang="en")  # noqa: E731
        self.assertEqual(en("Use the Read tool to view these 2 images:", True),
                         "View these 2 images" + mcp_server.EN_ATTACHED + ":")
        self.assertEqual(en("First use Read to view this image.", True),
                         "First view this image" + mcp_server.EN_ATTACHED + ".")
        self.assertIn("view them page by page (the image of each page is attached",
                      en("One image per page; use Read to view them page by page.", True))
        self.assertEqual(en("First use the Read tool to view the images listed in the message, then reply."),
                         "First view " + mcp_server.EN_LISTED.format("the images listed in the message") + ", then reply.")
        self.assertEqual(en("The answer will arrive as a new message ([ThinkPaper: answer])."),
                         "The answer " + mcp_server.EN_NEW_MESSAGE.format("[ThinkPaper: answer]") + ".")
        self.assertEqual(en("Look at it, using the Read tool."), "Look at it.")
        self.assertEqual(en("Call mcp__inkpad__ink_reply."), "Call ink_reply.")

    def test_read_in_user_content_is_left_alone(self):
        for t in ("C:/Read/Read.png", "Read me first", "the book \"Read This\"", "Reader.pdf"):
            self.assertEqual(mcp_server.for_ai(t, True, lang="en"), t)

    def test_chinese_rewrite_unchanged(self):
        t = "先用 Read 看这两张图：a.png。每页一张图，用 Read 逐页看。作为一条新消息（【草稿纸·回答】）送来"
        self.assertEqual(mcp_server.for_ai(t, True),
                         "先看这两张图（附在这条结果后面，次序和下面列的一样；能读本机文件的也可以按路径读）：a.png。"
                         "每页一张图，逐页看（各页的图按页的先后附在这条结果后面；能读本机文件的也可以按路径读）。"
                         "由 ink_wait 交给你（以【草稿纸·回答】开头，照工具结果说的收取）")


class EnglishRequestTest(unittest.TestCase):
    """真起 mcp_server 子进程走一遍：这个对话说要英文。prompt 的页面消息换成英文假话（prompt 的英文是 B 那一段的，不在这里守）。"""
    setUp_ = ts.HttpTest.setUp
    tearDown_ = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j

    def setUp(self):
        self.setUp_()
        self.addCleanup(self.tearDown_)
        self.proj = Path(self.tmp.name) / "proj" / "paper"
        self.proj.mkdir(parents=True)
        self.c = Client(self.base, cwd=str(self.proj))
        self.addCleanup(self.c.close)
        self.assertIsNotNone(self.c.handshake("codex-mcp-client"))

    def ascii_tool(self, name, args=None, meta=USER_META, drop=()):
        text = text_of(self.c.tool(name, args or {}, meta=meta))
        for user in drop:
            text = text.replace(user, "")
        self.assertIsNone(HAN.search(text), f"{name}: {text}")
        return text

    def test_english_session_gets_no_chinese(self):
        sid = "019a46cf-09fc-7ab1-b2b2-760c465315a1"
        self.assertIn("ThinkPaper is connected", self.ascii_tool("ink_connect", {"language": "en"}))
        fake = mock.patch.object(prompt, "build_message", return_value="[ThinkPaper] A test page.")
        fake.start()
        self.addCleanup(fake.stop)
        st, r = self.j("POST", "/api/send", ts.send_payload(target=sid))
        self.assertEqual(st, 200, r)
        page = text_of(self.c.tool("ink_wait", meta=QUEUE_META))
        head, sep, rest = page.partition(mcp_server.EN["RULES_SEP"])  # 中间是 prompt 的固定规则（B 那一段的）
        self.assertTrue(sep and head.startswith(mcp_server.EN["RULES_HEAD"]), page[:200])
        self.assertIsNone(HAN.search(rest), rest)
        self.assertIn("[ThinkPaper] A test page.", rest)
        self.assertIn(mcp_server.USE_ENGLISH.strip(), rest)
        sub = r["id"]
        self.assertIn("Nothing in items could be written",
                      self.ascii_tool("ink_reply", {"submission": sub, "items": []}, QUEUE_META))
        done = self.ascii_tool("ink_reply", {"submission": sub, "items": [{"type": "note", "anchor": "g2", "text": "OK."},
                                                         {"type": "read", "anchor": "g2", "text": "x"}]},
                               QUEUE_META)
        self.assertIn("Written to ThinkPaper: Scratchpad page 1 (blank scratch paper), 2 items", done)
        self.ascii_tool("ink_show", {})
        self.assertIn("File not found", self.ascii_tool("ink_show", {"path": str(self.proj / "missing.png")}))
        self.assertIn("There is no notebook called \"nope\"; the existing ones: Scratchpad",
                      self.ascii_tool("ink_scan", {"nb": "nope"}))
        self.ascii_tool("ink_ask", {})
        self.ascii_tool("ink_confirm", {"questions": []})
        self.ascii_tool("ink_edit", {"path": str(self.proj / "a.md"), "mode": "bad"})
        self.ascii_tool("ink_wait", {"timeout": 1}, QUEUE_META)

    def test_english_success_paths(self):
        """推页、导入、原地更新、整本检测办成了时的话。服务那边由 prompt 出的几句（整本检测的消息、更新时的提醒）换成英文假话。"""
        self.ascii_tool("ink_connect", {"language": "en"})
        real_text = prompt.text
        fakes = [mock.patch.object(prompt, "build_scan_message", return_value="[ThinkPaper: notebook] A test scan."),
                 mock.patch.object(prompt, "text", side_effect=lambda n, lang="zh": "Remember to call ink_edit first."
                                   if n == "IMPORT_REMIND" else real_text(n, lang))]
        for f in fakes:
            f.start()
            self.addCleanup(f.stop)
        src = self.proj / "notes.md"
        src.write_text("# One\n\nfirst page\n", "utf-8")
        shown = self.ascii_tool("ink_show", {"path": str(src)})
        self.assertIn("Pushed · paper", shown)
        self.ascii_tool("ink_import", {"path": str(src)})
        src.write_text("# One\n\nfirst page, changed\n", "utf-8")
        updated = self.ascii_tool("ink_import", {"path": str(src)})
        self.assertIn("pages 1 have changes", updated)
        st, r = self.j("POST", "/api/send", ts.send_payload(target="019a46cf-09fc-7ab1-b2b2-760c465315a1"))
        self.assertEqual(st, 200, r)
        self.assertIn("[ThinkPaper: notebook] A test scan.", self.ascii_tool("ink_scan", {"nb": "Scratchpad"}))

    def test_english_rules_lose_read_once_prompt_has_english(self):
        """prompt 的英文规则有了以后（B 那一段），经 for_ai 出去的里不再有「用 Read 工具」的说法。现在 prompt_en 还空着时不查。"""
        en = prompt.protocol(lang="en")
        if en == prompt.protocol():
            self.skipTest("prompt 还没有英文规则")
        out = mcp_server.for_ai(en, attached=True, lang="en")
        self.assertIsNone(re.search(r"\b(use|using|with) (the )?Read\b", out, re.I), out)


if __name__ == "__main__":
    unittest.main()
