"""AI 读的话用什么语言（2026-12-13，AI 那一边的话加英文版，阶段 A：只铺管道、不翻译）。

服务按对话定语言（App.ai_lang：对话明说的 → config.json 的 ai_language → 平板报的界面语言 → zh），平板经 /api/events 的 lang 报语言
（只在内存里），固定规则按对话钉住（rulesLang），/bridge/ping、/bridge/hello、/bridge/status 的回话带 aiLang；
prompt.text() 按名字取常量、英文缺了退回中文；各个 prompt 函数收 lang，lang="zh" 和不传逐字节一样。
"""
import json
import string
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import prompt  # noqa: E402
import prompt_en  # noqa: E402
import test_prompt_rules as pr  # noqa: E402  （只用它的合成输入；不把它的 TestCase 引进来）
import test_server as ts  # noqa: E402

# 服务按对话带 lang 调的 prompt 函数（server.py 里每一处给 AI 拼话的地方）
LANG_FUNCS = ("protocol", "build_message", "build_scan_message", "build_confirm_answer", "build_ask_answer", "build_undo_message",
              "build_redo_message", "edit_go", "edit_offline", "others_line", "item_brief", "size_line", "prev_shown")


def files_under(root):
    return sorted(str(p.relative_to(root)) for p in Path(root).rglob("*") if p.is_file())


class AiLangOrder(unittest.TestCase):
    """App.ai_lang 的四级次序：前面的说了算；只认 zh、en。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = ts.make_app(self.tmp.name)

    def hello(self, sid, lang=None):
        self.app.bridge.hello(sid, "paper", "E:\\proj\\paper", lang=lang, default_lang=self.app.lang_source(None))

    def test_nothing_said_is_zh(self):
        self.assertEqual(self.app.ai_lang(), "zh")
        self.assertEqual(self.app.ai_lang("没登记过的对话"), "zh")

    def test_tablet_beats_default(self):
        self.app.bridge.tablet_lang = "en"
        self.assertEqual(self.app.ai_lang(None), "en")
        self.assertEqual(self.app.ai_lang("A"), "en")

    def test_config_beats_tablet(self):
        self.app.bridge.tablet_lang = "en"
        self.app.cfg["ai_language"] = "zh"
        self.assertEqual(self.app.ai_lang(None), "zh")
        self.app.bridge.tablet_lang, self.app.cfg["ai_language"] = "zh", "en"
        self.assertEqual(self.app.ai_lang(None), "en")

    def test_session_beats_config(self):
        self.app.cfg["ai_language"] = "zh"
        self.app.bridge.tablet_lang = "zh"
        self.hello("A", lang="en")
        self.hello("B")
        self.assertEqual(self.app.ai_lang("A"), "en")
        self.assertEqual(self.app.ai_lang("B"), "zh")  # 别的对话不受影响
        self.assertEqual(self.app.ai_lang(None), "zh")
        self.hello("A")  # 再登记没带 lang：沿用上次明说的
        self.assertEqual(self.app.ai_lang("A"), "en")

    def test_only_zh_and_en(self):
        for bad in ("EN", "fr", "", None, 1, ["en"], " en"):
            with self.subTest(bad=bad):
                self.app.cfg["ai_language"] = bad
                self.app.bridge.tablet_lang = None
                self.assertEqual(self.app.ai_lang(None), "zh")
        self.hello("A", lang="fr")  # 认不出的当没说
        self.assertIsNone(self.app.bridge.sessions["A"]["lang"])
        self.assertEqual(self.app.ai_lang("A"), "zh")


class AiLangHttp(unittest.TestCase):
    """真请求：平板报语言、对话登记、状态和 ping 的回话。"""
    setUp = ts.HttpTest.setUp
    tearDown = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j

    def events(self, lang):
        st, r = self.j("GET", f"/api/events?since=0&wait=0&lang={lang}")
        self.assertEqual(st, 200, r)

    def status(self, sid):
        st, r = self.j("GET", "/bridge/status?sid=" + quote(sid))
        self.assertEqual(st, 200, r)
        return r

    def hello(self, sid, **kw):
        st, r = self.j("POST", "/bridge/hello", {"sid": sid, "label": "paper", "cwd": "E:\\proj\\paper", **kw})
        self.assertEqual(st, 200, r)
        return r

    def test_tablet_reports_language_in_memory_only(self):
        before = files_under(self.app.data)
        self.events("en")
        self.assertEqual(self.app.bridge.tablet_lang, "en")
        self.assertEqual(self.j("GET", "/bridge/ping")[1]["aiLang"], "en")
        self.events("fr")  # 认不出的不理，也不清掉记着的
        self.assertEqual(self.app.bridge.tablet_lang, "en")
        st, _ = self.j("GET", "/api/events?since=0&wait=0")  # 旧页面不带 lang：照旧
        self.assertEqual(st, 200)
        self.assertEqual(self.app.bridge.tablet_lang, "en")
        self.assertEqual(files_under(self.app.data), before)  # 没写盘
        again = ts.make_app(self.tmp.name)  # 服务重启：不记得
        self.assertIsNone(again.bridge.tablet_lang)
        self.assertEqual(again.ai_lang(None), "zh")

    def test_ping_without_session(self):
        r = self.j("GET", "/bridge/ping")[1]
        self.assertEqual((r["app"], r["aiLang"]), ("inkthink", "zh"))
        self.app.cfg["ai_language"] = "en"
        self.assertEqual(self.j("GET", "/bridge/ping")[1]["aiLang"], "en")

    def test_rules_pinned_per_session(self):
        self.events("zh")
        r = self.hello("A")
        self.assertEqual((r["aiLang"], r["rulesLang"]), ("zh", "zh"))
        self.assertEqual(r["protocol"], prompt.protocol(lang="zh"))
        self.events("en")  # 平板换成英文：此刻的话跟着变，钉住的规则不变
        r = self.status("A")
        self.assertEqual((r["aiLang"], r["rulesLang"]), ("en", "zh"))
        self.assertEqual(r["protocol"], prompt.protocol(lang="zh"))
        r = self.hello("A")  # 再登记（没明说）也不改钉住的
        self.assertEqual((r["aiLang"], r["rulesLang"]), ("en", "zh"))
        r = self.hello("B")  # 这时第一次登记的对话按此刻的语言钉
        self.assertEqual((r["aiLang"], r["rulesLang"]), ("en", "en"))
        r = self.hello("A", lang="en")  # 对话明说了、和钉住的不同：改成明说的
        self.assertEqual((r["aiLang"], r["rulesLang"]), ("en", "en"))
        self.events("zh")
        r = self.hello("A")  # 明说的压过平板，钉住的也不再跟平板
        self.assertEqual((r["aiLang"], r["rulesLang"]), ("en", "en"))
        self.assertEqual(r["protocol"], prompt.protocol(lang="en"))
        r = self.hello("A", lang="zh")
        self.assertEqual((r["aiLang"], r["rulesLang"]), ("zh", "zh"))

    def test_default_zh_alone_does_not_pin(self):
        """服务刚起、平板还没报语言时登记的对话：只有缺省中文可依，先不钉；平板头一回报了语言再钉，之后照常不跟平板变。"""
        r = self.hello("A")
        self.assertEqual((r["aiLang"], r["rulesLang"]), ("zh", "zh"))
        self.assertIsNone(self.app.bridge.sessions["A"]["rulesLang"])
        self.events("en")
        r = self.status("A")
        self.assertEqual((r["aiLang"], r["rulesLang"]), ("en", "en"))
        self.assertEqual(r["protocol"], prompt.protocol(lang="en"))
        self.events("zh")
        r = self.status("A")
        self.assertEqual((r["aiLang"], r["rulesLang"]), ("zh", "en"))
        self.app.cfg["ai_language"] = "zh"  # config 写了中文也算有来处：第一次登记就钉
        r = self.hello("B")
        self.assertEqual(self.app.bridge.sessions["B"]["rulesLang"], "zh")

    def test_status_of_unknown_session_does_not_pin(self):
        self.events("en")
        r = self.status("没登记过")
        self.assertEqual((r["aiLang"], r["rulesLang"]), ("en", "en"))
        self.assertNotIn("没登记过", self.app.bridge.sessions)
        self.events("zh")
        self.assertEqual(self.status("没登记过")["rulesLang"], "zh")

    def test_call_sites_pass_the_receiving_sessions_language(self):
        """server.py 里给 AI 拼话的地方按「这句话发给哪个对话」带 lang（函数体现在还不用它，带错了不看这里看不出来）：
        A 明说英文、B 没说、config 和平板都是中文。交页、写回（退回的那条）、改文件（平板不在线）各走一遍真请求。"""
        self.events("zh")
        self.hello("A", lang="en")
        self.hello("B")
        doc = Path(self.tmp.name) / "清单.md"
        doc.write_text("x", "utf-8")
        self.app.bridge.tablet_seen = 0  # 平板不在线：ink_edit 不弹卡片，回 edit_offline 那句
        for sid, want in (("A", "en"), ("B", "zh")):
            with self.subTest(sid=sid), \
                    mock.patch.object(prompt, "build_message", wraps=prompt.build_message) as build, \
                    mock.patch.object(prompt, "edit_offline", wraps=prompt.edit_offline) as offline, \
                    mock.patch.object(prompt, "text", wraps=prompt.text) as text:
                st, r = self.j("POST", "/api/send", ts.send_payload(target=sid))
                self.assertEqual(st, 200, r)
                self.assertEqual(build.call_args.kwargs["lang"], want)
                st, _ = self.j("POST", "/bridge/reply", {"sid": sid, "submission": r["id"],
                                                         "items": [{"type": "note", "anchor": "g1", "text": "好"}, {"type": "cross", "anchor": "g1"}]})
                self.assertEqual(st, 200)
                self.assertIn(("REPLY_REJECTED", want), [c.args for c in text.call_args_list])
                self.assertIn(("MISSING_TEXT", want), [c.args for c in text.call_args_list])
                st, e = self.j("POST", "/bridge/edit", {"sid": sid, "path": str(doc)})
                self.assertEqual((st, e.get("offline")), (200, True), e)
                self.assertEqual(offline.call_args.kwargs["lang"], want)

    def test_session_language_not_listed_to_tablet(self):
        self.hello("A", lang="en")
        s = self.j("GET", "/api/sessions")[1]["sessions"][0]
        self.assertNotIn("lang", s)
        self.assertNotIn("rulesLang", s)


class PromptLang(unittest.TestCase):
    def test_text_zh_is_the_constant_itself(self):
        for name in ("EDIT_PENDING", "IMPORT_REMIND", "REPLY_REJECTED", "MISSING_TEXT", "OTHERS_TAG"):
            with self.subTest(name=name):
                self.assertIs(prompt.text(name), getattr(prompt, name))
                self.assertIs(prompt.text(name, "zh"), getattr(prompt, name))
                self.assertIs(prompt.text(name, "fr"), getattr(prompt, name))

    def test_text_en_falls_back_to_zh(self):
        with mock.patch.dict(prompt_en.EN, clear=True):
            self.assertEqual(prompt.text("EDIT_PENDING", "en"), prompt.EDIT_PENDING)
            self.assertEqual(prompt.text("MISSING_TEXT", "en"), prompt.MISSING_TEXT)
        with mock.patch.dict(prompt_en.EN, {"EDIT_PENDING": "Not chosen yet.", "MISSING_TEXT": {"cross": "Needs a text (why)."}}):
            self.assertEqual(prompt.text("EDIT_PENDING", "en"), "Not chosen yet.")
            self.assertEqual(prompt.text("EDIT_PENDING", "zh"), prompt.EDIT_PENDING)
            m = prompt.text("MISSING_TEXT", "en")
            self.assertEqual(m["cross"], "Needs a text (why).")
            self.assertEqual(m["wavy"], prompt.MISSING_TEXT["wavy"])  # dict 按条退回
            self.assertEqual(set(m), set(prompt.MISSING_TEXT))
        with self.assertRaises(KeyError):
            prompt.text("NO_SUCH_CONSTANT")

    def test_english_table_matches_chinese_keys_and_placeholders(self):
        """prompt_en.EN 的每个键都是 prompt.py 里的常量名，样子相同（字符串对字符串、dict 对 dict），占位符一一对上。"""
        def fields(s):
            return sorted(f for _, f, _, _ in string.Formatter().parse(s) if f is not None)

        for name, en in prompt_en.EN.items():
            with self.subTest(name=name):
                zh = getattr(prompt, name)
                self.assertIsInstance(en, type(zh))
                if isinstance(zh, str):
                    self.assertEqual(fields(en), fields(zh))
                else:
                    self.assertLessEqual(set(en), set(zh))
                    for k, v in en.items():
                        if isinstance(zh[k], str):
                            self.assertEqual(fields(v), fields(zh[k]), k)

    def test_every_function_takes_lang_and_zh_is_byte_identical(self):
        plain = pr.prompt_texts()
        extra = {
            "item_brief": lambda **k: prompt.item_brief({"type": "note", "text": "先看边界条件", "on": ["s1"]}, {"s1": "g2"}, **k),
            "others_line": lambda **k: prompt.others_line({"n": 2, "who": [["Codex", 1], ["另一个 Claude 对话", 1]], "listed": 1,
                                                           "bare": ["勾（g3）"]}, **k),
            "size_line": lambda **k: prompt.size_line("brief", **k) + prompt.size_line("full", **k),
            "prev_shown": lambda **k: repr(prompt.prev_shown(pr.PREV, **k)),
            "redo": lambda **k: prompt.build_redo_message({"n": 3, "want": "full", "q": "为什么？", "text": "因为单价不变。", "label": "草稿本第 1 页",
                                                           "by": "「old」的对话", "more": [{"q": "这句不对", "text": "改过一次"}],
                                                           "tiers": {"clear": "因为单价不变。", "brief": "短的说法"}}, "SUB1", **k),
        }
        plain_extra = {n: f() for n, f in extra.items()}
        for lang in ("zh", "en"):
            def wrap(orig):
                return lambda *a, **k: orig(*a, **dict(k, lang=lang))
            with mock.patch.multiple(prompt, **{n: wrap(getattr(prompt, n)) for n in LANG_FUNCS}):
                got = pr.prompt_texts()
            got_extra = {n: f(lang=lang) for n, f in extra.items()}
            if lang == "zh":
                self.assertEqual(got, plain)
                self.assertEqual(got_extra, plain_extra)
        # 每个函数都在上面走到过（带着 lang 调过、没出错）
        called = set()
        for n in LANG_FUNCS:
            orig = getattr(prompt, n)

            def spy(*a, _n=n, _o=orig, **k):
                called.add(_n)
                return _o(*a, **k)
            with mock.patch.object(prompt, n, spy):
                pr.prompt_texts()
                for f in extra.values():
                    f(lang="zh")
        self.assertEqual(called, set(LANG_FUNCS))


if __name__ == "__main__":
    unittest.main()
