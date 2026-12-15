"""2026-12-14 外部审查第 7 条：英文的改写（for_ai 里「use Read to ……」「as a new message」那几处）只改我们自己生成的说明文字；
用户的回答、ink_ask 选项原文、书名、文件夹名、页上的字原样给 Codex。以前整段套正则：选项叫 Open with Read 的，Codex 收到的是 Open。
走 McpServer.call_tool（工具结果出去的那条路），工具本身换成假的、直接给服务拼好的那段话。"""
import io
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mcp_server  # noqa: E402
import prompt  # noqa: E402
import prompt_en  # noqa: E402

EN = prompt_en.EN
# 用户自己的字：会被以前那几条正则改掉的几种
TRICKY = ("Open with Read", "Use Read to check", "Notes, using Read", "Look at it, with the Read tool",
          "it arrives as a new message ([ThinkPaper: answer])")


class EnglishRewriteKeepsUserText(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        opts = mcp_server.options(["--url", "http://127.0.0.1:9", "--cwd", self.tmp.name, "--ai", "Codex", "--wake", "off"])
        self.srv = mcp_server.McpServer(opts, inp=io.BytesIO(b""), out=io.BytesIO())
        self.srv.tools.rules_given = True
        self.srv.link.language = "en"

    def result(self, tool, text, error=False):
        """假装 tool 拿回服务拼好的 text（error：工具出错，text 是报错的话），返回给 Codex 的那段字。"""
        out = mock.Mock(side_effect=mcp_server.ToolError(text)) if error else mock.Mock(return_value=mcp_server.Out(text))
        with mock.patch.object(self.srv.tools, tool, out):
            res, _, _ = self.srv.call_tool(tool, {}, threading.Event())
        return res["content"][0]["text"]

    def test_ask_option_comes_back_verbatim(self):
        for choice in TRICKY:
            with self.subTest(choice=choice):
                text = prompt.build_ask_answer({"question": "How?"}, {"choice": choice}, lang="en")
                self.assertEqual(text, f'I tapped "{choice}".')
                self.assertEqual(self.result("ink_ask", text), f'I tapped "{choice}".')

    def test_late_answer_keeps_question_and_choice(self):
        for said in TRICKY:
            with self.subTest(said=said):
                text = prompt.build_ask_answer({"question": said}, {"choice": said}, late=True, lang="en")
                body = self.result("ink_wait", text)
                self.assertIn(f'question card on the tablet: "{said}"', body)
                self.assertIn(f'I tapped "{said}".', body)

    def test_page_label_and_listed_paths_kept_instructions_rewritten(self):
        """页上的字（这里是本子名）原样；同一页里我们自己写的「use Read to view these images」照旧改写。"""
        for label in TRICKY:
            with self.subTest(label=label):
                page = ("[ThinkPaper] I wrote something.\n\n" + EN["MSG_PAGE"].format(label=label) + "\n"
                        + EN["MSG_READ_FIRST"].format(count=2) + "a.png\nb.png")
                body = self.result("ink_wait", page)
                self.assertIn(EN["MSG_PAGE"].format(label=label), body)
                self.assertIn("First view these images (2):", body)
                self.assertNotIn("use Read", body.replace(label, ""))

    def test_tool_error_keeps_title(self):
        for title in TRICKY:
            with self.subTest(title=title):
                body = self.result("ink_scan", f'Notebook "{title}" not found.', error=True)
                self.assertEqual(body, f'Notebook "{title}" not found.')

    def test_handwritten_answer_still_rewritten(self):
        """我们自己写的那句照旧改写：手写回答的图（没附在结果里，路径不在投递文件夹）——「use Read to」去掉，路径原样。"""
        path = "C:/answers/open with Read/a.png"
        text = prompt.build_ask_answer({"question": "How?"}, {"image": path}, lang="en")
        self.assertIn("use Read to view this image", text)
        body = self.result("ink_ask", text)
        self.assertEqual(body, f"I wrote my answer by hand on the card; the image is at {path}: "
                               "view this image and read what I wrote.")

    def test_scan_title_kept_guide_rewritten(self):
        """整本检测：书名原样；我们写的「use Read to view them page by page」照旧改写。"""
        for title in TRICKY:
            with self.subTest(title=title):
                head = EN["SCAN_HEAD"].format(title=title, which="all pages with writing", n=2)
                text = head + "\n\n" + EN["SCAN_GUIDE"] + " " + EN["SCAN_GUIDE_WINDOW"]
                body = self.result("ink_scan", text)
                self.assertTrue(body.startswith(head), body[:200])
                self.assertNotIn("use Read", body.replace(title, ""))

    def test_generated_new_message_still_rewritten(self):
        body = self.result("ink_edit", EN["EDIT_PENDING"])
        self.assertNotIn("as a new message", body)
        self.assertIn(mcp_server.EN_NEW_MESSAGE.format("[ThinkPaper: answer]"), body)


if __name__ == "__main__":
    unittest.main()
