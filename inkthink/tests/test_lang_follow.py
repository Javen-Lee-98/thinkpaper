"""2026-12-14 外部审查第 8 条：平板换了语言、还没交新的一页时，Codex 那边自己生成的话（ink_wait 等不到时那句、本地的工具回话）
也跟上新语言。以前空的报到回话里没有 aiLang、hello 已登记过就不再报，Codex 一直用连上时的语言，要等下一页才换。
次序照旧：对话明说的 → config.json 的 ai_language → 平板选的 → 中文；不带新参数的报到回话照旧是 {}。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mcp_server  # noqa: E402
from test_en_review_fixes import Http  # noqa: E402
from test_mcp_server import USER_META, text_of  # noqa: E402

WAIT = 4  # ink_wait 等几秒：比 Codex 报到的间隔（1.5 秒）长，中间至少报到一次


class TabletLanguageReachesCodex(Http):
    def tablet(self, lang):
        """平板换了语言：之后它的每个请求都带 X-Lang（这里发一个不交页的请求）。"""
        self.assertEqual(self.jl("GET", "/api/events?since=0&wait=0", lang=lang)[0], 200)

    def wait_text(self, c):
        return text_of(c.tool("ink_wait", {"timeout": WAIT}, meta=USER_META))

    def test_switch_to_english_without_a_page(self):
        c = self.codex("proj")
        connected = text_of(c.tool("ink_connect", {}, meta=USER_META))
        self.assertIn("已接上草稿纸", connected)  # 连上时还是中文（平板没报过）
        self.tablet("en")
        self.assertTrue(self.wait_text(c).startswith("No new submission yet"))
        self.tablet("zh")  # 换回来也跟上
        self.assertTrue(self.wait_text(c).startswith("还没有新的投递"))

    def test_chinese_stays_chinese(self):
        c = self.codex("proj")
        text_of(c.tool("ink_connect", {}, meta=USER_META))
        self.tablet("zh")
        self.assertEqual(self.wait_text(c), mcp_server.NOTHING_YET.format(n=WAIT))

    def test_session_language_beats_tablet(self):
        c = self.codex("proj")
        text_of(c.tool("ink_connect", {"language": "zh"}, meta=USER_META))
        self.tablet("en")
        self.assertTrue(self.wait_text(c).startswith("还没有新的投递"))

    def test_config_language_beats_tablet(self):
        self.app.cfg["ai_language"] = "zh"
        c = self.codex("proj")
        text_of(c.tool("ink_connect", {}, meta=USER_META))
        self.tablet("en")
        self.assertTrue(self.wait_text(c).startswith("还没有新的投递"))

    def test_poll_reports_language_only_when_asked(self):
        self.j("POST", "/bridge/hello", {"sid": "A", "label": "p", "cwd": "E:\\p"})
        self.tablet("en")
        self.assertEqual(self.j("GET", "/bridge/poll?sid=A")[1], {})  # 不带参数的空回话照旧
        self.assertEqual(self.j("GET", "/bridge/poll?sid=A&ack=1&aiLang=1")[1], {"aiLang": "en"})
        self.tablet("zh")
        self.assertEqual(self.j("GET", "/bridge/poll?sid=A&ack=1&aiLang=1")[1], {"aiLang": "zh"})


if __name__ == "__main__":
    unittest.main()
