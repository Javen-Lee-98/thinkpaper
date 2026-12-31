"""server.py 给 AI 的话的英文版（2026-12-13，英文在 server_en.py）：英文表按名字、占位符和中文一样；中文时逐字不变；
自带的本子名、页面那句、别的对话的称呼、快照里那句、导入更新那句的英文；/bridge/* 回给英文对话的报错换成英文
（server_en.ERRORS），平板的 /api/* 和本机管理用的 /bridge/ 接口照旧中文；英文的 AI 写英文本子名也认得出。"""
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server  # noqa: E402
import server_en  # noqa: E402
import test_server as ts  # noqa: E402

HAN = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")


def fields(s):
    return sorted(set(re.findall(r"\{(\w*)", s)))


class TableTest(unittest.TestCase):
    def test_keys_are_names_of_chinese_constants_with_same_placeholders(self):
        for name, en in server_en.EN.items():
            with self.subTest(name=name):
                zh = getattr(server, name, None)
                self.assertIsInstance(zh, str, "EN 的键要是 server.py 里一句中文常量的名字")
                self.assertEqual(fields(en), fields(zh))
                self.assertIsNone(HAN.search(en), en)

    def test_names_phrases_and_errors_are_english(self):
        for text in [*server_en.NAMES.values(), server_en.PUSH_PREFIX, *server_en.PHRASES.values()]:
            self.assertIsNone(HAN.search(text), text)
        for pat, en in server_en.ERRORS:
            with self.subTest(pat=pat):
                self.assertIsNone(HAN.search(en), en)
                self.assertTrue(set(fields(en)) <= set(re.compile(pat).groupindex), "英文里的占位符要是句式里截出来的段")

    def test_missing_english_falls_back_to_chinese(self):
        with mock.patch.dict(server_en.EN, clear=True):
            self.assertEqual(server.say("LABEL_BLANK", "en"), server.LABEL_BLANK)
        self.assertEqual(server.say("LABEL_BLANK", "zh"), server.LABEL_BLANK)


class CallSiteTest(unittest.TestCase):
    """server.py、mcp_server.py、agybridge 里按名字取话的地方（say("X"…)、msg("X")、.message("X")）：名字是那个文件里的一句常量
    （写错了中文时也会在那一处 KeyError）；agybridge 的 say("X", X) 两处写的是同一个名字；紧接着 .format(...) 的，模板里的占位符都给了。"""
    CALL = re.compile(r'(?:\bsay|\bmsg|\.message)\(\s*"([A-Z_]+)"(?:\s*,\s*([A-Za-z_]+)\b)?')
    FORMAT = re.compile(r'(?:\bsay|\bmsg|\.message)\(\s*"([A-Z_]+)"[^()]*(?:\([^()]*\)[^()]*)*\)\.format\(')
    TOKEN = re.compile(r'[()\[\]{}]|(?<![\w.])([a-z_]\w*)\s*=(?!=)|"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'')

    def modules(self):
        import mcp_server
        from agybridge import bridge, common, hook, mcp
        return (server, mcp_server, common, bridge, hook, mcp)

    def kwargs(self, src, i):
        depth, names = 1, set()
        for m in self.TOKEN.finditer(src, i):
            t = m.group(0)
            if t in "([{":
                depth += 1
            elif t in ")]}":
                depth -= 1
                if depth == 0:
                    return names
            elif m.group(1) and depth == 1:
                names.add(m.group(1))
        return names

    def test_names_exist_and_placeholders_are_given(self):
        for mod in self.modules():
            src = Path(mod.__file__).read_text("utf-8")
            calls = self.CALL.findall(src)
            self.assertTrue(calls, mod.__name__)
            for name, second in calls:
                with self.subTest(module=mod.__name__, name=name):
                    self.assertIsInstance(getattr(mod, name, None), str)
                    if second.isupper():
                        self.assertEqual(second, name)
            for m in self.FORMAT.finditer(src):
                with self.subTest(module=mod.__name__, format=m.group(1)):
                    want = set(re.findall(r"\{(\w+)", getattr(mod, m.group(1))))
                    self.assertLessEqual(want, self.kwargs(src, m.end()))


class ErrorTest(unittest.TestCase):
    """bridge_error：经 /bridge/* 回给英文对话的报错。拿 App 里真的拼法造句（ensure_writable、ensure_shareable 等）。"""

    def en(self, msg):
        out = server.bridge_error(msg, "en")
        self.assertIsNone(HAN.search(out), f"{msg} → {out}")
        self.assertEqual(server.bridge_error(msg, "zh"), msg)
        return out

    def raised(self, fn, *args):
        with self.assertRaises(ValueError) as cm:
            fn(*args)
        return str(cm.exception)

    def test_local_only_sentences(self):
        app = mock.Mock(is_local=lambda nb: True, nb_title=lambda nb: "草稿本")
        calls = [("这一页所在的那本", "往上写批注", "写"), ("这个文件夹的推送本子", "往里推页面，这次什么都没推", "推")]
        calls += [(w, "往里导入、不换掉它，这次什么都没导入", "导入", "不要另建一本绕过去。")
                  for w in ("replace 指的那本", "这个文件导入成的那本", "原文件导入成的那本")]
        for args in calls:
            out = self.en(self.raised(server.App.ensure_writable, app, "scratch", *args))
            self.assertIn("is Local only", out)
        self.assertTrue(out.endswith("Do not create another notebook to get around it."), out)
        for which in ("平板上开着的这一本", "这一页所在的那本", "草稿本", None):
            out = self.en(self.raised(server.App.ensure_shareable, app, "scratch", which))
            self.assertIn("Local only right now", out)
        self.assertTrue(out.startswith("\"Scratchpad\" is Local only"), out)

    def test_common_errors(self):
        self.assertEqual(self.en("没有叫「x」的本子；现有：草稿本、推送 · paper、《notes》"),
                         "There is no notebook called \"x\"; the existing ones: Scratchpad, Pushed · paper, \"notes\"")
        # 2026-12-15 修工具回话那批：「服务器出错：…」不再回给 AI（换成 SERVER_UNEXPECTED）；快照、备份那几句补了下一步、不带原话
        for msg in ("缺少 sid", server.SERVER_UNEXPECTED.format(ref="0a1b2c"), "请求太大（30 MB）", "找不到文件：C:/a.png",
                    server.FILE_MISSING.format(path="C:/a.png"), "questions 不能为空",
                    "不支持的文件类型：.xyz（仅支持 PDF、PPT、Word、EPUB、图片、Markdown 和纯文本）",
                    "mode 只能是 overwrite（覆盖原文件）或 saveas（另存一份）", "那一页已删除，可在侧边栏的「显示已删的页」里还原",
                    "整本检测 s1 里没有第 3 页；有：1、2（用 page 指定页码）",
                    "平板上没有打开草稿纸页面。请用户在平板上打开草稿纸再试；不用平板也想看纸上写了什么，可以改用 ink_scan 整本检测。",
                    "覆盖前无法备份原文件（原因记在草稿纸服务的日志里）：原文件不要动，先告诉用户。",
                    "C:/x 是草稿纸自己的数据，不能改；要改的是导入它的那个原文件"):
            self.en(msg)

    def test_unknown_message_is_left_alone(self):
        self.assertEqual(server.bridge_error("别的话", "en"), "别的话")
        self.assertEqual(server.bridge_error("Plain English", "en"), "Plain English")


class NameAndSentenceTest(unittest.TestCase):
    def test_built_in_names(self):
        for zh, en in (("草稿本", "Scratchpad"), ("Claude 推送", "Pushed by Claude"), ("推送", "Pushed"),
                       ("推送 · paper", "Pushed · paper")):
            self.assertEqual(server.ai_name(zh, "en"), en)
            self.assertEqual(server.ai_name(zh, "zh"), zh)
            self.assertEqual(server.name_from_ai(en), zh)
        self.assertEqual(server.ai_name("讲义", "en"), "讲义")
        self.assertIsNone(server.name_from_ai("Pushed · "))

    def test_snapshot_sentence(self):
        self.assertIsNone(server.snapshot_unsent(0, 0, "en"))
        self.assertEqual(server.snapshot_unsent(1, 2), "这一页有 1 张卡片、2 个小蓝点上有我还没交的红字：快照的图里只有圈号和小蓝点，"
                                                       "看不到这些红字；我在平板上点「AI」时会连同红字一起交给你。")
        en = server.snapshot_unsent(1, 2, "en")
        self.assertTrue(en.startswith("On this page, 1 card(s) and 2 small blue dot(s) have red writing"), en)
        self.assertIsNone(HAN.search(en))


class AppTest(unittest.TestCase):
    """真的服务：页面那句、别的对话的称呼、导入更新那句、本子名，和 /bridge/* 报错的语言。"""
    setUp = ts.HttpTest.setUp
    tearDown = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j

    def hello(self, sid, lang=None, label="paper", ai="Codex"):
        body = {"sid": sid, "label": label, "cwd": self.tmp.name, "ai": ai, **({"lang": lang} if lang else {})}
        self.assertEqual(self.j("POST", "/bridge/hello", body)[0], 200)

    def test_page_label_and_who_name(self):
        self.assertEqual(self.app.page_label("scratch", 0), "草稿本第 1 页（空白草稿纸）")
        self.assertEqual(self.app.page_label("scratch", 0, lang="en"), "Scratchpad page 1 (blank scratch paper)")
        self.hello("me", "en", ai="Claude")
        self.hello("other", ai="Codex")
        a = {"sid": "other", "label": "paper", "cwd": self.tmp.name, "ai": "Codex"}
        self.assertEqual(self.app.who_name(a, "me"), "「paper」的另一个 Codex 对话")
        self.assertEqual(self.app.who_name(a, "me", "en"), "another Codex session in \"paper\"")
        self.assertEqual(self.app.who_name({"sid": "gone"}, "me", "en"), "another session")

    def test_change_headline_matches_summary_in_chinese(self):
        ch = {"pages": {"0": {"status": "changed"}, "2": {"status": "new"}, "3": {"status": "new"}},
              "removed": [4], "removed_with_ink": [4], "from": "a.pdf", "to": "b.pdf"}
        zh = "从《a.pdf》换成了《b.pdf》：第 1 页有改动；新增第 3、4 页；删掉了旧版第 5 页（上面的手写另存了）"
        with mock.patch.object(self.app, "changes", return_value=ch):
            self.assertEqual(self.app.change_headline("book:b.pdf"), zh)  # change_summary 的 headline 的拼法
            self.assertEqual(self.app.change_headline("book:b.pdf", "en"),
                             "changed from \"a.pdf\" to \"b.pdf\": pages 1 have changes; pages 3, 4 were added; "
                             "old pages 5 were removed (the handwriting on them was saved separately)")
        ch.update(pages={}, removed=[], removed_with_ink=[], to="a.pdf")
        with mock.patch.object(self.app, "changes", return_value=ch):
            self.assertEqual(self.app.change_headline("book:b.pdf"), "内容没有变化")
            self.assertEqual(self.app.change_headline("book:b.pdf", "en"), "the content did not change")

    def test_english_names_resolve(self):
        self.assertEqual(self.app.resolve_nb("Scratchpad"), "scratch")
        self.assertEqual(self.app.resolve_nb("草稿本"), "scratch")

    def test_bridge_errors_follow_session_language(self):
        self.hello("en1", "en")
        self.hello("zh1", "zh")
        st, r = self.j("POST", "/bridge/scan", {"sid": "en1", "nb": "nope"})
        self.assertEqual(st, 404, r)
        self.assertTrue(r["error"].startswith("There is no notebook called \"nope\"; the existing ones: Scratchpad"), r)
        st, r = self.j("POST", "/bridge/scan", {"sid": "zh1", "nb": "nope"})
        self.assertTrue(r["error"].startswith("没有叫「nope」的本子；现有：草稿本"), r)
        self.assertEqual(self.j("POST", "/bridge/hello", {})[1]["error"], "缺少 sid")  # 不知道是谁：跟平板（这里是中文）
        self.app.bridge.tablet_lang = "en"
        self.assertEqual(self.j("POST", "/bridge/hello", {})[1]["error"], "sid is missing")
        # 平板的 /api/* 照旧中文
        st, r = self.j("POST", "/api/notebook/setting", {"nb": "nope", "key": "local", "value": True})
        self.assertGreaterEqual(st, 400)
        self.assertRegex(r["error"], HAN)
        self.assertTrue(self.j("POST", "/bridge/confirm-wait", {"id": "nope", "wait": 0})[1]["error"].startswith(
            "No such confirmation card (the id is wrong"))


if __name__ == "__main__":
    unittest.main()
