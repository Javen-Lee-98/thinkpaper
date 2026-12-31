"""2026-12-13「AI 那一边的话加英文版」独立审查查出、2026-12-14 修了的几处（F1）。编号照审查报告：
A Codex 那端的语言跟着每一页走；B 服务重启后钉住的规则不丢；C 几台平板时按交页的那台定语言；D ink_connect 的 language 给 null；
E 英文的几处小毛病（多一个空格、两个括号挨着、单复数、LANGUAGE_BAD）；H bridge_lang 按卡片编号认对话那一支。
（G 平板上的缺省问话在浏览器里查，见 tests/browser/confirm_default_en.mjs。）"""
import io
import json
import re
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mcp_server  # noqa: E402
import prompt  # noqa: E402
import prompt_en  # noqa: E402
import server  # noqa: E402
import test_server as ts  # noqa: E402
from agybridge import common, mcp as agymcp  # noqa: E402
from test_mcp_server import Client, QUEUE_META, USER_META, THREAD_ID, text_of  # noqa: E402

HAN = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
# send_payload 里用户自己的内容（之前的批注）：不算漏译
USER_CONTENT = ("之前的批注",)


class Http(unittest.TestCase):
    call = ts.HttpTest.call
    j = ts.HttpTest.j

    def setUp(self):
        self.clients = []
        ts.HttpTest.setUp(self)

    def tearDown(self):
        for c in self.clients:  # Codex 的子进程先关：它的当前目录在临时文件夹里，开着删不掉
            c.close()
        ts.HttpTest.tearDown(self)

    def codex(self, name):
        proj = Path(self.tmp.name) / name
        proj.mkdir()
        c = Client(self.base, cwd=str(proj))
        self.clients.append(c)
        c.handshake("codex-mcp-client")
        return c

    def jl(self, method, path, body=None, lang=None):
        """像平板那样发请求：带 X-Lang（app.js 的 api() 每次都带这台平板选的语言）。"""
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("X-Access", self.app.code)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if lang:
            req.add_header("X-Lang", lang)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def events(self, lang):
        self.assertEqual(self.j("GET", f"/api/events?since=0&wait=0&lang={lang}")[0], 200)

    def message(self, sub):
        return (self.app.data / "submissions" / sub / "message.txt").read_text("utf-8")

    def restart(self):
        self.app = ts.make_app(self.tmp.name)
        server.Handler.app = self.app


# ---------------------------------------------------------------- A：Codex 那端的语言跟着每一页走

class CodexFollowsThePage(Http):
    def test_tablet_reports_english_after_codex_connected(self):
        """Codex 先连上（平板还没报，记成中文），平板这时才报英文、交页：正文是英文，Codex 加的结尾、改写也是英文，带 USE_ENGLISH。"""
        c = self.codex("proj")
        self.assertTrue(HAN.search(text_of(c.tool("ink_connect", {}, meta=USER_META))))  # 连上时是中文
        self.events("en")
        st, r = self.j("POST", "/api/send", ts.send_payload(target=THREAD_ID))
        self.assertEqual(st, 200, r)
        page = text_of(c.tool("ink_wait", meta=QUEUE_META))
        self.assertIn("[ThinkPaper]", page)
        self.assertTrue(page.endswith(mcp_server.USE_ENGLISH), page[-300:])
        tail = page[page.rindex("[ThinkPaper]"):]
        for s in USER_CONTENT:
            tail = tail.replace(s, "")
        self.assertIsNone(HAN.search(tail), tail[-400:])
        self.assertNotRegex(page, r"\buse Read\b")
        # 这以后 Codex 自己的话（写回的结果）也是英文：取到页时记下了服务回的 aiLang
        rep = text_of(c.tool("ink_reply", {"submission": r["id"], "items": [{"type": "note", "anchor": "g1", "text": "ok"}]},
                             meta=QUEUE_META))
        self.assertTrue(rep.startswith("Written to ThinkPaper"), rep)

    def test_tablet_switches_back_to_chinese(self):
        """反过来：连上时平板是英文，之后平板换中文、交页：中文的页后面接中文结尾，不加 USE_ENGLISH。"""
        self.events("en")
        c = self.codex("proj2")
        self.assertIn("ThinkPaper is connected", text_of(c.tool("ink_connect", {}, meta=USER_META)))
        self.events("zh")
        for _ in range(2):  # 交两页：一直跟着
            st, r = self.j("POST", "/api/send", ts.send_payload(target=THREAD_ID))
            page = text_of(c.tool("ink_wait", meta=QUEUE_META))
            self.assertTrue(page.lstrip().startswith(mcp_server.RULES_HEAD) or "【草稿纸】" in page[:60], page[:200])
            self.assertNotIn(mcp_server.USE_ENGLISH.strip(), page)
            self.assertTrue(page.endswith((mcp_server.AFTER_WAIT, mcp_server.AFTER_WAKE)), page[-200:])
            c.tool("ink_reply", {"submission": r["id"], "items": [{"type": "note", "anchor": "g1", "text": "好"}]}, meta=QUEUE_META)

    def test_poll_carries_ai_lang_only_with_a_page(self):
        self.j("POST", "/bridge/hello", {"sid": "A", "label": "p", "cwd": "E:\\p"})
        self.assertEqual(self.j("GET", "/bridge/poll?sid=A")[1], {})  # 空的报到回话照旧
        self.events("en")
        self.j("POST", "/api/send", ts.send_payload(target="A"))
        r = self.j("GET", "/bridge/poll?sid=A&ack=1")[1]
        self.assertEqual(r["aiLang"], "en")
        self.assertTrue(r["submission"]["text"].startswith("[ThinkPaper]"))

    def test_page_marker_beats_link_lang(self):
        """结果里 Codex 加的改写和结尾按这一页开头的标记，不按 Link.lang()（页是服务按它拼那一刻的语言拼的）。"""
        opts = mcp_server.options(["--url", "http://127.0.0.1:9", "--cwd", self.tmp.name, "--ai", "Codex", "--wake", "off"])
        srv = mcp_server.McpServer(opts, inp=io.BytesIO(b""), out=io.BytesIO())
        srv.tools.rules_given = True
        en_page = "[ThinkPaper] I wrote something.\n\n" + prompt_en.EN["MSG_READ_FIRST"].format(count=2) + "a.png\nb.png"
        zh_page = "【草稿纸】我写了。\n\n先用 Read 看这2张图：\na.png"
        for link_lang, page, english in (("zh", en_page, True), ("en", zh_page, False)):
            srv.link.language = link_lang
            with mock.patch.object(srv.tools, "ink_wait", return_value=mcp_server.Out(page, taken="s1")):
                res, _, _ = srv.call_tool("ink_wait", {}, threading.Event())
            body = res["content"][0]["text"]
            self.assertEqual(body.endswith(mcp_server.USE_ENGLISH), english, body)
            if english:
                self.assertIsNone(HAN.search(body), body)
                self.assertIn("First view these images (2):", body)
            else:
                self.assertTrue(body.endswith(mcp_server.AFTER_WAIT), body)
                self.assertIn("先看这2张图：", body)

    def test_text_lang(self):
        self.assertEqual(mcp_server.text_lang("[ThinkPaper: snapshot] x"), "en")
        self.assertEqual(mcp_server.text_lang("\n【草稿纸·整本】x"), "zh")
        self.assertIsNone(mcp_server.text_lang("已写到草稿纸"))
        self.assertIsNone(mcp_server.text_lang(None))


# ---------------------------------------------------------------- B：服务重启后钉住的规则不丢

class PinnedRulesSurviveRestart(Http):
    def hello(self, **extra):
        return self.j("POST", "/bridge/hello", {"sid": "A", "label": "p", "cwd": "E:\\p", **extra})[1]

    def test_restart_keeps_pinned_rules(self):
        """钉成英文；服务重启（换代码上线就会），平板还没重新连上：插件 hello 带回钉住的 rulesLang，规则照旧是英文。"""
        self.events("en")
        r = self.hello()
        self.assertEqual((r["rulesLang"], r["rulesPinned"]), ("en", True))
        self.restart()
        r = self.hello(rulesLang="en")  # 插件（register.tsx）在服务说 rulesPinned 以后才带
        self.assertEqual(r["protocol"], prompt.protocol(lang="en"))
        self.assertTrue(r["rulesPinned"])

    def test_restart_does_not_flip_to_the_tablet(self):
        """钉成英文，平板后来换中文；服务重启、平板重新报中文：钉住的英文不跟着换成中文。"""
        self.events("en")
        self.hello()
        self.events("zh")
        self.restart()
        self.events("zh")
        self.assertEqual(self.hello(rulesLang="en")["rulesLang"], "en")

    def test_unpinned_default_is_not_echoed_into_a_pin(self):
        """登记时只有缺省的中文可依：rulesPinned 为假，插件不带 rulesLang；平板随后报英文，照旧钉成英文。"""
        r = self.hello()
        self.assertEqual((r["rulesLang"], r["rulesPinned"]), ("zh", False))
        self.hello()  # 插件照常重新登记，没带 rulesLang
        self.events("en")
        r = self.j("GET", "/bridge/status?sid=A")[1]
        self.assertEqual((r["rulesLang"], r["rulesPinned"]), ("en", True))

    def test_order_lang_then_pin_then_client(self):
        self.assertEqual(self.hello(lang="zh", rulesLang="en")["rulesLang"], "zh")  # 明说的压过带回来的
        self.assertEqual(self.hello(rulesLang="en")["rulesLang"], "zh")  # 已经钉住的压过带回来的
        self.assertEqual(self.j("POST", "/bridge/hello", {"sid": "B", "label": "p", "cwd": "E:\\p", "rulesLang": "fr"})[1]["rulesPinned"],
                         False)  # 认不出的当没给

    def test_agy_bridge_remembers_and_sends_pinned_rules(self):
        """桥（Antigravity）：服务说钉住了，记进这个对话的记录；下次 hello 带上。没有记录的对话不建记录。"""
        with mock.patch.object(common, "state_dir", return_value=Path(self.tmp.name) / "agy"):
            (Path(self.tmp.name) / "agy" / "sessions").mkdir(parents=True)
            common.update_session("s1", {"cwd": "E:\\p", "ink": True})
            sent = []

            def fake(method, path, body=None, timeout=10.0):
                sent.append(body)
                return True, {"protocol": "【草稿纸】规矩", "rulesLang": "en", "rulesPinned": True, "aiLang": "en"}

            with mock.patch.object(common, "http_json", side_effect=fake):
                common.hello_session(common.load_session("s1"))
                self.assertNotIn("rulesLang", sent[-1])
                self.assertEqual(common.load_session("s1").get("rulesLang"), "en")
                common.hello_session(common.load_session("s1"))
                self.assertEqual(sent[-1].get("rulesLang"), "en")
                common.remember_rules_lang("ghost", {"rulesLang": "en", "rulesPinned": True})
                self.assertEqual(common.load_session("ghost"), {})
                common.update_session("s2", {"cwd": "E:\\q"})
                common.remember_rules_lang("s2", {"rulesLang": "en", "rulesPinned": False})  # 没钉住不记
                self.assertNotIn("rulesLang", common.load_session("s2"))


# ---------------------------------------------------------------- C：几台平板时按交页的那台定语言

class PerTabletLanguage(Http):
    def setUp(self):
        super().setUp()
        self.j("POST", "/bridge/hello", {"sid": "A", "label": "p", "cwd": "E:\\p"})

    def no_han(self, text):
        for s in USER_CONTENT:
            text = text.replace(s, "")
        self.assertIsNone(HAN.search(text), text)

    def test_two_tablets_the_sender_wins(self):
        """一台英文一台中文：英文那台交的页是英文（整条消息除了用户的内容没有汉字），不看哪台最后来等事件；反过来也一样。"""
        self.events("en")
        self.events("zh")  # 中文那台的长轮询随后到
        st, r = self.jl("POST", "/api/send", ts.send_payload(target="A"), lang="en")
        self.assertEqual(st, 200, r)
        msg = self.message(r["id"])
        self.assertTrue(msg.startswith("[ThinkPaper]"), msg[:40])
        self.no_han(msg)
        self.assertEqual(self.app.bridge.tablet_lang, "en")  # 照旧记下来
        self.events("en")
        st, r = self.jl("POST", "/api/send", ts.send_payload(target="A"), lang="zh")
        self.assertTrue(self.message(r["id"]).startswith("【草稿纸】"))

    def test_send_all_follows_the_sender(self):
        self.events("zh")
        self.j("PUT", "/api/page?nb=scratch&i=0", {"v": 1, "strokes": [ts.stroke("s1", int(time.time() * 1000), 100, 100)],
                                                   "ai": [], "reads": []})
        st, r = self.jl("POST", "/api/send-all", {"nb": "scratch", "target": "A", "only_new": False}, lang="en")
        self.assertEqual(st, 200, r)
        msg = self.message(r["id"])
        self.assertTrue(msg.startswith("[ThinkPaper: notebook]"), msg[:60])
        self.no_han(msg)

    def test_session_and_config_still_beat_the_tablet(self):
        self.j("POST", "/bridge/hello", {"sid": "B", "label": "q", "cwd": "E:\\q", "lang": "zh"})
        st, r = self.jl("POST", "/api/send", ts.send_payload(target="B"), lang="en")
        self.assertTrue(self.message(r["id"]).startswith("【草稿纸】"))  # 对话明说的
        self.app.cfg["ai_language"] = "zh"
        st, r = self.jl("POST", "/api/send", ts.send_payload(target="A"), lang="en")
        self.assertTrue(self.message(r["id"]).startswith("【草稿纸】"))  # config.json 的
        self.assertEqual(self.app.ai_lang("A", tablet="en"), "zh")

    def test_card_answer_uses_the_answering_tablet(self):
        """问话卡片：AI 等着时英文那台答了（中文那台最后来等事件），等到的回答按答它的那台拼。"""
        self.events("zh")
        self.app.bridge.tablet_seen = time.time()
        cid = self.j("POST", "/bridge/ask", {"sid": "A", "question": "哪个？", "options": ["甲", "乙"]})[1]["id"]
        self.assertEqual(self.jl("POST", "/api/ask-answer", {"id": cid, "choice": "甲"}, lang="en")[0], 200)
        self.events("zh")  # 中文那台随后来等事件：服务记着的「最近报来的」又是中文
        r = self.j("POST", "/bridge/ask-wait", {"id": cid, "wait": 0})[1]
        self.assertEqual(r["text"], prompt.build_ask_answer(self.app.bridge.asks[cid], {"choice": "甲"}, lang="en"))
        self.assertNotEqual(r["text"], prompt.build_ask_answer(self.app.bridge.asks[cid], {"choice": "甲"}, lang="zh"))

    def test_ai_lang_tablet_argument_only_replaces_level_3(self):
        self.app.bridge.tablet_lang = "zh"
        self.assertEqual(self.app.ai_lang("A", tablet="en"), "en")
        self.assertEqual(self.app.ai_lang("A", tablet="fr"), "zh")
        self.assertEqual(self.app.ai_lang(None), "zh")
        with self.app.tablet_said("en"):
            self.assertEqual(self.app.ai_lang("A"), "en")
        self.assertEqual(self.app.ai_lang("A"), "en")  # tablet_said 照旧记进 tablet_lang

    def test_cors_allows_x_lang(self):
        self.assertIn("x-lang", [h.strip().lower() for h in server.CORS_ALLOW_HEADERS.split(",")])


# ---------------------------------------------------------------- D：ink_connect 的 language 给 null、空串当没给

class ConnectLanguageNull(Http):
    def test_null_and_empty_mean_not_given(self):
        c = self.codex("proj")
        for value in (None, ""):
            res = c.tool("ink_connect", {"language": value}, meta=USER_META)
            self.assertFalse(res["result"].get("isError"), text_of(res))
            self.assertIn("已接上草稿纸", text_of(res))
        self.assertTrue(self.app.bridge.sessions)
        self.assertEqual([s.get("lang") for s in self.app.bridge.sessions.values()], [None] * len(self.app.bridge.sessions))
        bad = c.tool("ink_connect", {"language": "fr"}, meta=USER_META)
        self.assertTrue(bad["result"].get("isError"))
        self.assertEqual(text_of(bad), mcp_server.LANGUAGE_BAD)


# ---------------------------------------------------------------- E：英文的几处小毛病

class EnglishNits(unittest.TestCase):
    def test_language_bad_is_chinese_with_english(self):
        self.assertRegex(mcp_server.LANGUAGE_BAD, HAN)
        self.assertEqual(mcp_server.say("LANGUAGE_BAD", "en"), "language must be en or zh")

    def test_long_note_where_has_single_spaces(self):
        long = "This answer is long. " * 30
        for item, where in (({"anchor": "g2"}, "next to g2 ("), ({"box": [1, 2, 3, 4]}, "next to the area that box points to ("),
                            ({}, "next to the last unanswered red-pen question of this round (")):
            _, notes = server.settle_items([dict(item, type="note", text=long)], "en")
            self.assertIn(where, notes[0])
            self.assertNotIn("  ", notes[0])
        _, notes = server.settle_items([{"type": "note", "anchor": "g2", "text": "很长的一段话。" * 40}], "zh")
        self.assertIn("放在 g2 旁边", notes[0])  # 中文照旧

    def test_codex_rewrite_moves_the_count(self):
        en = lambda t: mcp_server.for_ai(t, True, lang="en")  # noqa: E731
        head = prompt_en.EN["MSG_READ_FIRST"]
        self.assertEqual(en(head.format(count=3)), "First view these 3 images" + mcp_server.EN_ATTACHED + ":\n")
        self.assertEqual(en(head.format(count=1)), "First view this image" + mcp_server.EN_ATTACHED + ":\n")
        self.assertNotIn(") (", en(head.format(count=2)))
        self.assertEqual(mcp_server.for_ai(head.format(count=3), False, lang="en"), "First view these images (3):\n")

    def test_singular_tables_match_english(self):
        holes = lambda s: set(re.findall(r"\{(\w+)", s))  # noqa: E731
        for table, en in ((mcp_server.EN_ONE, mcp_server.EN), (common.EN_ONE, common.EN)):
            for name, one in table.items():
                with self.subTest(name=name):
                    self.assertIn(name, en)
                    self.assertLessEqual(holes(one), holes(en[name]))
                    self.assertIsNone(HAN.search(one))

    def test_singular_and_plural(self):
        say_n = mcp_server.say_n
        self.assertTrue(say_n("CONNECT_QUEUED", 1, "en").format(n=1).startswith("1 page is waiting: call ink_wait now to get it"))
        self.assertTrue(say_n("CONNECT_QUEUED", 2, "en").format(n=2).startswith("2 pages are waiting"))
        self.assertTrue(say_n("AFTER_MORE", 1, "en").format(n=1).startswith("\n\n1 more is waiting"))
        self.assertIn("2 items", say_n("REPLY_DONE", "2", "en").format(page="p", count=2, later=""))
        self.assertIn("1 item", say_n("REPLY_DONE", 1, "en").format(page="p", count=1, later=""))
        self.assertEqual(say_n("CONNECT_QUEUED", 1, "zh"), mcp_server.CONNECT_QUEUED)  # 中文不分
        self.assertEqual(say_n("CONNECT_QUEUED", True, "en"), mcp_server.EN["CONNECT_QUEUED"])
        self.assertIn("The image below is not attached", mcp_server.dropped_note([("a.png", "too large")], "en"))
        self.assertIn("The 2 images below", mcp_server.dropped_note([("a.png", "x"), ("b.png", "y")], "en"))
        self.assertIn("1 page;", common.say_n("IMPORT_DONE", common.EN["IMPORT_DONE"], 1, "en").format(title="t", pages=1, later="l"))
        self.assertEqual(agymcp.say_n("REPLY_DONE", 1, "zh"), agymcp.REPLY_DONE)
        self.assertEqual(agymcp.say_n("REPLY_DONE", 1, "en"), common.EN_ONE["REPLY_DONE"])


# ---------------------------------------------------------------- H：bridge_lang 按卡片编号认对话

class BridgeLangByCard(Http):
    def test_error_for_a_card_request_follows_the_card_session(self):
        """等卡片回答的接口只带卡片编号：报错按卡片记着的那个对话的语言（这里英文），不按服务的（中文）。"""
        self.j("POST", "/bridge/hello", {"sid": "A", "label": "p", "cwd": "E:\\p", "lang": "en"})
        self.app.bridge.tablet_seen = time.time()
        cid = self.j("POST", "/bridge/ask", {"sid": "A", "question": "q?", "options": ["a", "b"]})[1]["id"]
        st, r = self.j("POST", "/bridge/edit-wait", {"id": cid, "wait": 0})  # 不是改文件那张卡片：KeyError
        self.assertEqual(st, 404)
        self.assertTrue(r["error"].startswith("No such overwrite-or-save-as card (the id is wrong"), r)  # 2026-12-15 补了下一步
        self.assertEqual(self.app.ai_lang(None), "zh")


if __name__ == "__main__":
    unittest.main()
