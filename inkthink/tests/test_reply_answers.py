"""没指明答哪道的回答，不悄悄结掉红笔问题（2026-12-16，send-c）。

以前：AI 回一条长回答（write）没用 anchor 指着一组笔迹，平板把这一轮交上去的红笔问题全记成它答过的（on），下一轮服务按存着的 on
把它们标成「红笔（回答过）」，问题就悄悄掉了；anchor 写了不存在的组号（g99）也走这条路。现在由服务在 bridge_reply 里判一次：
① 组号不存在的那一条不收，回话列出这一页有哪些组、提到 box；
② 没指明答哪道的 write：数这一页还没答的红笔问题（交上去时的 reds，去掉存着的蓝字、还没落下的回写、这同一次里指着组号的那几条
   盖住的），剩 0 道照收；剩 1 道照收、算答了这一道（回写条目上一个临时字段 answersRed，平板据此写进 on）；
   剩 2 道以上退回、列出还没答的；带 fold: true 的照收、不算答（剩几道都一样，2026-12-16 独立审查后改）。
下一轮的标法读的还是存着的 on（answer_cover），这里用几页一起交（服务自己算回答过没有）证明它跟着对；单页交的那一半平板算，
在浏览器测试 reply_answers.mjs 里。

    python -m unittest tests.test_reply_answers -v

例子都是编的，放在临时文件夹里。
"""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # 单独跑这个文件时也找得到 test_server

import pages  # noqa: E402
import prompt  # noqa: E402
import test_server as T  # noqa: E402  只引模块（不把它的测试类引进来，免得跑两遍）

T0 = 1_700_000_000_000
LONG = "周六上午先去超市买菜，下午再去公园散步；要是下雨就改成在家包饺子，馅儿用白菜猪肉，面要提前和好醒半小时，晚上七点开饭，饭后一起看电影。"


def reds(n, prefix="r", y0=100):
    """n 道红笔问题：每道四笔（免得被当成一道线、一个勾），一道和下一道隔一分钟、往下 200。组号依次是 g1、g2……"""
    return [T.stroke(f"{prefix}{i}{j}", T0 + i * 60_000 + j * 350, 100 + j * 10, y0 + i * 200, red=True)
            for i in range(n) for j in range(4)]


def ids_of(strokes, gid):
    return dict((g, [s["id"] for s in ss]) for g, ss in pages.group_strokes(strokes))[gid]


RELAY_ITEMS = [{"type": "note", "anchor": "g99", "text": "x"}, {"type": "write", "text": "y"}]


def reply_says(lang):
    """写回 RELAY_ITEMS（第 1 条 note 指着这一页没有的 g99，第 2 条 write 没指明答哪道）时服务给的话，三家客户端的转话测试照抄
    （tests/test_tool_feedback_clients.py；插件的 inkpad.test.tsx 逐字写着，那边的 SameWordsTest 守着一样）。
    返回 (notes, error)：只剩 g2 没答时第 1 条退回、第 2 条照写算答了 g2，回话的 notes 是这两句；g1、g2 都没答时两条都退回，
    服务报错，error 是整句。服务真这样说由下面的 ClientWordsTest 守着。"""
    def t(name, **kw):
        return prompt.text(name, lang).format(**kw)
    ids = prompt.text("LIST_SEP", lang).join(("g1", "g2"))
    no_group = t("REPLY_NO_GROUP", k=1, type=" note ", refs=t("REPLY_NO_GROUP_REF", field="anchor", ref="g99"), ids=ids)
    which = t("REPLY_WHICH_RED", k=2, type=" write ", ids=ids)
    head = "items 里没有能写的批注：" if lang == "zh" else "Nothing in items could be written: "
    return [no_group, t("REPLY_ONE_RED", k=2, type=" write ", g="g2")], head + prompt.text("GAP", lang).join((no_group, which))


def label(text, gid):
    """消息里 gid 那一行红笔的标法（几页一起交的那几行前面可能有 ★）：「问题」「回答过」……没有那一行返回 None。"""
    m = re.search(rf"(?m)^[\s★]*{gid}｜.*?｜红笔（([^）]*)）", text)  # ★ 是新写的
    return m and m.group(1)


class ReplyBase(unittest.TestCase):
    setUp0 = T.HttpTest.setUp
    tearDown = T.HttpTest.tearDown
    call = T.HttpTest.call
    j = T.HttpTest.j
    put_page = T.HttpTest.put_page

    def setUp(self):
        self.setUp0()
        self.j("POST", "/bridge/hello", {"sid": "A", "label": "idea", "cwd": "E:\\x"})
        self.j("POST", "/bridge/hello", {"sid": "E", "label": "idea-en", "cwd": "E:\\y", "lang": "en"})

    def send(self, strokes, ai=None, selected=None, sid="A", page=0):
        """存成草稿本第 page 页，整页交（selected 给了就是套索只圈了这几组）。返回（投递编号, 消息）。"""
        self.put_page(page, strokes, ai=ai)
        groups = pages.compute_groups(strokes)
        for g, (_, ss) in zip(groups, pages.group_strokes(strokes)):
            g.update(ids=[s["id"] for s in ss], inSel=selected is None or g["id"] in selected)
        body = dict(T.send_payload(target=sid, page=page), groups=groups, sel={"x0": 0, "y0": 0, "x1": 800, "y1": 1400})
        if selected is not None:
            body["only"] = True
        st, sent = self.j("POST", "/api/send", body)
        self.assertEqual(st, 200, sent)
        poll = self.j("GET", f"/bridge/poll?sid={sid}")[1]
        return sent["id"], poll["submission"]["text"]

    def send_all(self, sid="A"):
        st, r = self.j("POST", "/api/send-all", {"nb": "scratch", "target": sid, "only_new": False})
        self.assertEqual(st, 200, r)
        poll = self.j("GET", f"/bridge/poll?sid={sid}")[1]
        return r["id"], poll["submission"]["text"]

    def reply(self, sub, items, status=200, sid="A", **extra):
        body = dict({"sid": sid, "items": items}, **extra)
        if sub:
            body["submission"] = sub
        st, rep = self.j("POST", "/bridge/reply", body)
        self.assertEqual(st, status, rep)
        return rep

    def pending(self, page=0):
        f = self.app._key_file("scratch", self.app.page_key("scratch", page), ".pending.json")
        return [it for e in json.loads(f.read_text("utf-8")) for it in e.get("items") or []] if f.exists() else []

    def drop_pending(self, page=0):
        """像平板那样取走待处理的回写（取走以后它就只在纸上了）。"""
        self.app.take_pending("scratch", page, self.app.page_key("scratch", page))

    def say(self, name, lang="zh", **kw):
        return prompt.text(name, lang).format(**kw)

    def ask_notes(self, rep):
        """回话里除了点名缺读法的那一句以外的话（读法交不交和这里无关）。"""
        return [n for n in rep.get("notes") or [] if not n.startswith("还缺 ") and not n.startswith("Readings are still missing")]


class UnknownGroupTest(ReplyBase):
    """① 组号不存在的那一条不收：不画、不算答，回话说第几条、哪个组号不存在、这一页有哪些组、可以改用 box。"""

    def test_unknown_anchor_is_refused_others_kept(self):
        sub, _ = self.send(reds(2))
        rep = self.reply(sub, [{"type": "note", "anchor": "g99", "text": "七点"}, {"type": "note", "anchor": "g1", "text": "八点"}])
        self.assertEqual(rep["count"], 1)
        self.assertEqual([(it["type"], it.get("anchor")) for it in self.pending()], [("note", "g1")])
        ref = self.say("REPLY_NO_GROUP_REF", field="anchor", ref="g99")
        self.assertEqual(self.ask_notes(rep), [self.say("REPLY_NO_GROUP", k=1, type=" note ", refs=ref, ids="g1、g2")])
        self.assertIn("box", rep["notes"][0])

    def test_every_field_the_tablet_looks_up(self):
        """anchor（result 的不算，它是 s 编号）、arrow / link 的 from、to，group 的 anchors，node 的 links：都按这一页的组表查。
        纯数字补成 g+数字、大小写不论、g1:9 这类行号超了的照旧当整组；带 box 的 anchor 平板不看，不查；end 不是组号。"""
        sub, _ = self.send(reds(2))
        items = [
            {"type": "arrow", "from": "g1", "to": "g99"},                          # 1 不收
            {"type": "link", "from": "g7", "to": "g2", "text": "导致"},             # 2 不收
            {"type": "group", "anchors": ["g1", "g8"], "text": "一类"},             # 3 不收
            {"type": "node", "anchor": "g1", "links": ["g9"], "text": "概念"},      # 4 不收（links 也是组号，暂定）
            {"type": "read", "anchor": "g42", "text": "几点"},                      # 5 不收
            {"type": "formula", "anchor": "12", "tex": "x^2"},                      # 6 不收（12 就是 g12）
            {"type": "tick", "anchor": "G1"},                                       # 7 收
            {"type": "underline", "anchor": "2"},                                   # 8 收（g2）
            {"type": "circle", "anchor": "g1:9"},                                   # 9 收（行号超了当整组）
            {"type": "note", "anchor": "g99", "box": [10, 10, 60, 40], "text": "印刷的字"},  # 10 收（按 box 放）
            {"type": "sketch", "anchor": "end", "nodes": ["甲", "乙"], "edges": [{"from": "甲", "to": "乙"}]},  # 11 收
            {"type": "link", "from": "g1", "to": "g2", "text": "然后"},             # 12 收
        ]
        rep = self.reply(sub, items)
        self.assertEqual(rep["count"], 6, rep)
        self.assertEqual([it["type"] for it in self.pending()], ["tick", "underline", "circle", "note", "sketch", "link"])
        ref = lambda f, r: self.say("REPLY_NO_GROUP_REF", field=f, ref=r)  # noqa: E731
        want = [(1, "arrow", ref("to", "g99")), (2, "link", ref("from", "g7")), (3, "group", ref("anchors", "g8")),
                (4, "node", ref("links", "g9")), (5, "read", ref("anchor", "g42")), (6, "formula", ref("anchor", "12"))]
        self.assertEqual(self.ask_notes(rep), [self.say("REPLY_NO_GROUP", k=k, type=f" {t} ", refs=r, ids="g1、g2") for k, t, r in want])

    def test_all_unknown_is_refused_in_both_languages(self):
        sub, _ = self.send(reds(2))
        st, rep = self.j("POST", "/bridge/reply", {"sid": "A", "submission": sub, "items": [{"type": "tick", "anchor": "g99"}]})
        self.assertEqual(st, 400, rep)
        note = self.say("REPLY_NO_GROUP", k=1, type=" tick ", refs=self.say("REPLY_NO_GROUP_REF", field="anchor", ref="g99"), ids="g1、g2")
        self.assertEqual(rep["error"], "items 里没有能写的批注：" + note)
        self.assertEqual(self.pending(), [])
        sub, _ = self.send(reds(2), sid="E")
        items = [{"type": "tick", "anchor": "g99"}, {"type": "circle", "anchor": "g98"}]
        st, rep = self.j("POST", "/bridge/reply", {"sid": "E", "submission": sub, "items": items})
        self.assertEqual(st, 400, rep)
        notes = [self.say("REPLY_NO_GROUP", "en", k=k, type=f" {t} ", refs=self.say("REPLY_NO_GROUP_REF", "en", field="anchor", ref=r),
                          ids="g1, g2") for k, t, r in ((1, "tick", "g99"), (2, "circle", "g98"))]
        self.assertEqual(rep["error"], "Nothing in items could be written: " + " ".join(notes))  # 英文的几句之间隔一个空格
        self.assertNotRegex(rep["error"], r"[\u4e00-\u9fff\uff00-\uffef]")

    def test_long_group_list_is_cut(self):
        strokes = [T.stroke(f"k{i}", T0 + i * 60_000, 100, 60 + i * 40) for i in range(30)]
        sub, _ = self.send(strokes)
        rep = self.reply(sub, [{"type": "tick", "anchor": "g99"}, {"type": "tick", "anchor": "g1"}])
        self.assertEqual(rep["count"], 1)
        shown = "、".join(f"g{i}" for i in range(1, 21))
        ids = self.say("REPLY_GROUPS_MORE", ids=shown, n=30)
        self.assertEqual(self.ask_notes(rep)[0], self.say("REPLY_NO_GROUP", k=1, type=" tick ",
                                                          refs=self.say("REPLY_NO_GROUP_REF", field="anchor", ref="g99"), ids=ids))

    def test_reply_to_the_open_page_is_not_checked(self):
        """没指明投递、写到平板当前页（direct-）：没有组表，判不了，不查。"""
        self.put_page(0, reds(2))
        self.app.bridge.where = {"nb": "scratch", "page": 0}
        rep = self.reply(None, [{"type": "note", "anchor": "g99", "text": "七点"}, {"type": "write", "text": "长回答"}])
        self.assertEqual(rep["count"], 2)
        self.assertEqual(self.ask_notes(rep), [])
        self.assertNotIn("answersRed", self.pending()[1])


class WhichQuestionTest(ReplyBase):
    """② 没指明答哪道的 write：剩 0 道照收；剩 1 道照收、算答了它；剩 2 道以上退回列出来；带 fold 的照收、不算答（剩几道都一样）。"""

    def assert_refused(self, rep, k, ids, type=" write ", lang="zh"):
        self.assertIn(self.say("REPLY_WHICH_RED", lang, k=k, type=type, ids=ids), rep["notes"])

    def test_unanchored_writes_with_two_open_questions_are_refused(self):
        sub, _ = self.send(reds(2))
        items = [{"type": "write", "text": "没给 anchor"}, {"type": "write", "anchor": "end", "text": "anchor 写了 end"},
                 {"type": "write", "box": [10, 10, 60, 40], "text": "只给了 box"},
                 {"type": "write", "anchor": "g1", "box": [10, 10, 60, 40], "text": "box 和 anchor 都给"},
                 {"type": "write", "anchor": "sel", "text": "以前的 sel"}, {"type": "tick", "anchor": "g99:1"}]
        st, rep = self.j("POST", "/bridge/reply", {"sid": "A", "submission": sub, "items": items})
        self.assertEqual(st, 400, rep)  # 一条都没收：整次退回
        self.assertEqual(self.pending(), [])
        for k in range(1, 6):
            self.assertIn(self.say("REPLY_WHICH_RED", k=k, type=" write ", ids="g1、g2"), rep["error"])
        # 没写上的那条不再另说「anchor 写了 end……」（2026-12-16 独立审查后带队改）；旧的那句（「圈号由草稿纸放」）也不说
        self.assertNotIn(self.say("REPLY_END_WRITE", k=2), rep["error"])
        self.assertNotIn(prompt.REPLY_END_ANCHOR.format(k=2), rep["error"])

    def test_one_kept_one_refused_and_english(self):
        """读法不进纸上的蓝字、不盖住哪一组（平板 readEntry 不记 on）：两道都还开着，那条 write 退回，读法照收。"""
        sub, _ = self.send(reds(2), sid="E")
        rep = self.reply(sub, [{"type": "read", "anchor": "g1", "text": "a"}, {"type": "write", "text": "unanchored"}], sid="E")
        self.assertEqual(rep["count"], 1)
        self.assertEqual([it["type"] for it in self.pending()], ["read"])
        self.assert_refused(rep, 2, "g1, g2", lang="en")
        self.assertNotRegex("".join(rep["notes"]), r"[\u4e00-\u9fff\uff00-\uffef]")

    def test_fold_is_kept_but_answers_nothing(self):
        sub, _ = self.send(reds(2))
        rep = self.reply(sub, [{"type": "write", "fold": True, "text": "放着"}, {"type": "write", "anchor": "end", "fold": True, "text": "也放着"}])
        self.assertEqual(rep["count"], 2)
        self.assertEqual([("answersRed" in it, it.get("fold")) for it in self.pending()], [(False, True), (False, True)])
        self.assertEqual(self.ask_notes(rep), [self.say("REPLY_END_WRITE", k=2), self.say("REPLY_FOLD_KEPT", k=1, type=" write ", ids="g1、g2"),
                                               self.say("REPLY_FOLD_KEPT", k=2, type=" write ", ids="g1、g2")])

    def test_one_open_question_left_is_answered(self):
        """存着的蓝字已经答了 g1（指着 g1 的每一笔）：只剩 g2，没落点的长答算答了 g2；g1 不重复算。"""
        strokes = reds(2)
        sub, _ = self.send(strokes)
        self.put_page(0, strokes, ai=[{"id": "n1", "type": "note", "text": "七点", "on": ids_of(strokes, "g1")}])
        rep = self.reply(sub, [{"type": "write", "q": "几点？", "text": "八点。"}])
        self.assertEqual(rep["count"], 1)
        self.assertEqual(self.pending()[0].get("answersRed"), "g2")
        self.assertEqual(self.ask_notes(rep), [self.say("REPLY_ONE_RED", k=1, type=" write ", g="g2")])
        # 刚才那条还在待处理里，已经答了 g2：再来一条没落点的，一道都不剩，照收不算答
        rep = self.reply(sub, [{"type": "write", "text": "补一句"}])
        self.assertNotIn("answersRed", self.pending()[-1])
        # 一道时带 fold 也不算答（fold 是「明说放着不算答」，2026-12-16 独立审查后带队改；先当平板取走了前两条：g2 又只剩它没答）
        self.drop_pending()
        rep = self.reply(sub, [{"type": "write", "fold": True, "text": "收着"}])
        self.assertNotIn("answersRed", self.pending()[-1])
        self.assertEqual(self.ask_notes(rep), [self.say("REPLY_FOLD_KEPT", k=1, type=" write ", ids="g2")])

    def test_dismissed_or_partial_cover_does_not_count(self):
        """划掉的蓝字不算；只指着一组里的几笔（不是每一笔）也不算答过。"""
        strokes = reds(2)
        sub, _ = self.send(strokes)
        g1 = ids_of(strokes, "g1")
        self.put_page(0, strokes, ai=[{"id": "n1", "type": "note", "text": "七点", "on": g1, "dismissed": True},
                                      {"id": "n2", "type": "note", "text": "半句", "on": g1[:2]}])
        rep = self.reply(sub, [{"type": "write", "text": "长回答"}], status=400)
        self.assertIn(self.say("REPLY_WHICH_RED", k=1, type=" write ", ids="g1、g2"), rep["error"])
        # 同一次里的勾指着 g1（勾也记 on，和平板一样）：先收有落点的，只剩 g2
        rep = self.reply(sub, [{"type": "write", "text": "长回答"}, {"type": "tick", "anchor": "g1"}])
        self.assertEqual(rep["count"], 2)
        self.assertEqual([(it["type"], it.get("answersRed")) for it in self.pending()], [("write", "g2"), ("tick", None)])
        # 上一次的勾和长答还在 pending（平板没合）：g1、g2 都算答过，一道都不剩：照收，不算答哪道
        rep = self.reply(sub, [{"type": "read", "anchor": "g2", "text": "x"}, {"type": "write", "text": "长回答二"}])
        self.assertEqual(rep["count"], 2)
        self.assertNotIn("answersRed", self.pending()[-1])
        self.assertEqual(self.ask_notes(rep), [])

    def test_same_reply_anchored_first_or_last(self):
        """同一次里一条 anchor 指 g1、一条没落点：没落点那条算答 g2，不看先后。"""
        for order in (0, 1):
            with self.subTest(order=order):
                sub, _ = self.send(reds(2))
                self.drop_pending()
                pair = [{"type": "write", "anchor": "g1", "text": "答一"}, {"type": "write", "text": "答二"}]
                rep = self.reply(sub, pair if order == 0 else pair[::-1])
                self.assertEqual(rep["count"], 2)
                got = {it["text"]: it.get("answersRed") for it in self.pending()}
                self.assertEqual(got, {"答一": None, "答二": "g2"})

    def test_pending_reply_still_on_the_way(self):
        """上一次回写还在 pending（平板没合）答了 g1：这一次没落点的算答 g2。"""
        sub, _ = self.send(reds(2))
        self.reply(sub, [{"type": "write", "anchor": "g1", "text": "答一"}])
        rep = self.reply(sub, [{"type": "write", "text": "答二"}])
        self.assertEqual(rep["count"], 1)
        self.assertEqual(self.pending()[-1].get("answersRed"), "g2")
        # 平板取走了（落到纸上以前）：那条就不在 pending 了，也还不在纸上——这一下数不到，宁可多问
        sub, _ = self.send(reds(2))
        self.drop_pending()
        self.reply(sub, [{"type": "write", "anchor": "g1", "text": "答一"}])
        self.drop_pending()
        rep = self.reply(sub, [{"type": "write", "text": "答二"}], status=400)
        self.assertIn("g1、g2", rep["error"])

    def test_long_note_without_anchor(self):
        """短批注写长了收成长回答、又没落点：一样数。"""
        sub, _ = self.send(reds(2))
        st, rep = self.j("POST", "/bridge/reply", {"sid": "A", "submission": sub, "items": [{"type": "note", "text": LONG}]})
        self.assertEqual(st, 400, rep)
        self.assertIn(self.say("REPLY_WHICH_RED", k=1, type=" note ", ids="g1、g2"), rep["error"])
        rep = self.reply(sub, [{"type": "note", "anchor": "g1", "text": "七点"}, {"type": "note", "text": LONG}])
        self.assertEqual(rep["count"], 2)
        self.assertEqual([(it["type"], it.get("answersRed")) for it in self.pending()], [("note", None), ("write", "g2")])

    def test_lasso_aside_is_not_a_question(self):
        """套索只圈了 g1：没圈的 g2（aside）这次不用答，不算还没答的；没落点的长答算答 g1。"""
        sub, _ = self.send(reds(2), selected={"g1"})
        self.assertEqual(self.app.locate("A", sub)["reds"], ["g1"])
        rep = self.reply(sub, [{"type": "write", "text": "长回答"}])
        self.assertEqual(rep["count"], 1)
        self.assertEqual(self.pending()[0].get("answersRed"), "g1")

    def test_send_all_counts_by_page(self):
        """几页一起交：按页数（第 2 页的红笔不算第 1 页的）。"""
        self.j("POST", "/api/notebook/addpage?nb=scratch", b"")
        self.put_page(0, reds(1))
        self.put_page(1, reds(2, prefix="q"))
        sub, _ = self.send_all()
        rep = self.reply(sub, [{"type": "write", "text": "第一页的长答"}], page=1)
        self.assertEqual(rep["count"], 1)
        self.assertEqual(self.pending(0)[0].get("answersRed"), "g1")
        st, rep = self.j("POST", "/bridge/reply", {"sid": "A", "submission": sub, "page": 2, "items": [{"type": "write", "text": "第二页的长答"}]})
        self.assertEqual(st, 400, rep)
        self.assertIn("g1、g2", rep["error"])

    def test_no_open_question_is_kept_as_is(self):
        strokes = [T.stroke("k1", T0, 100, 100), T.stroke("k2", T0 + 300, 170, 100)]
        sub, _ = self.send(strokes)
        rep = self.reply(sub, [{"type": "write", "text": "没有红笔问题"}])
        self.assertEqual(rep["count"], 1)
        self.assertNotIn("answersRed", self.pending()[0])
        self.assertEqual(self.ask_notes(rep), [])

    def test_card_reply_is_not_counted(self):
        """回应卡片上的红字（card）不在这一条里：照收，不算答哪道。"""
        strokes = reds(2)
        badge = {"id": "w1", "type": "write", "n": 1, "at": [400, 100], "text": "之前的长回答", "on": []}
        sub, _ = self.send(strokes, ai=[badge])
        rep = self.reply(sub, [{"type": "write", "card": 1, "q": "为什么", "text": "因为。"}])
        self.assertEqual(rep["count"], 1)
        it = self.pending()[0]
        self.assertEqual((it.get("cid"), "answersRed" in it), ("w1", False))
        self.assertEqual(self.ask_notes(rep), [])


class NextRoundTest(ReplyBase):
    """④ 下一轮的标法读的是存着的 on：两道只答一道（anchor 指 g1），下一轮 g2 仍是「红笔（问题）」；以前存着的照旧算答过。"""

    def test_answer_one_of_two_then_send_again(self):
        strokes = reds(2)
        self.put_page(0, strokes)
        sub, text = self.send_all()
        self.assertEqual((label(text, "g1"), label(text, "g2")), ("问题", "问题"))
        self.assertEqual(self.app.locate("A", sub, 1)["reds"], ["g1", "g2"])
        rep = self.reply(sub, [{"type": "write", "anchor": "g1", "text": "答一"}], page=1)
        self.assertEqual(rep["count"], 1)
        it = self.pending()[0]
        self.assertNotIn("answersRed", it)
        # 平板落下：on 是 anchor 那一组的笔（平板 refIds），存进纸里
        self.drop_pending()
        self.put_page(0, strokes, ai=[{"id": "a1", "type": "write", "n": 1, "at": [400, 100], "text": "答一", "on": ids_of(strokes, "g1")}])
        _, text = self.send_all()
        self.assertEqual((label(text, "g1"), label(text, "g2")), ("回答过", "问题"))

    def test_credited_answer_closes_only_that_question(self):
        strokes = reds(3)
        self.put_page(0, strokes, ai=[{"id": "a0", "type": "note", "text": "旧的", "on": ids_of(strokes, "g1")}])
        sub, text = self.send_all()
        self.assertEqual([label(text, g) for g in ("g1", "g2", "g3")], ["回答过", "问题", "问题"])  # 以前存着的照旧算答过
        rep = self.reply(sub, [{"type": "note", "anchor": "g3", "text": "三"}, {"type": "write", "text": "答二"}], page=1)
        self.assertEqual([it.get("answersRed") for it in self.pending()], [None, "g2"])


class ReviewFixesTest(ReplyBase):
    """独立审查（2026-12-16，send-scope 那一批）跑出来的几条，带队改的；每条在改之前的 c2efd8a 上都不过。"""

    def test_batch_counts_old_open_question(self):
        """几页一起交：g1 是之前交过、没人答的红笔问题，之后又写了 g2。消息里 g1、g2 都标「红笔（问题）」，
        没落点的 write 要退回、列出 g1、g2（以前只数这次新写的 g2，把它记成答了 g2）。"""
        both = reds(2)
        self.put_page(0, [s for s in both if s["id"].startswith("r0")])
        self.send_all()  # 第一次：g1 交给 A，A 没答
        self.put_page(0, both)
        sub, text = self.send_all()  # 第二次：g2 是新写的
        self.assertEqual((label(text, "g1"), label(text, "g2")), ("问题", "问题"))
        st, rep = self.j("POST", "/bridge/reply", {"sid": "A", "submission": sub, "page": 1, "items": [{"type": "write", "text": "答 g1"}]})
        self.assertEqual(st, 400, rep)
        self.assertIn(self.say("REPLY_WHICH_RED", k=1, type=" write ", ids="g1、g2"), rep["error"])
        # 指明答 g1 的照收；之后再来一条没落点的，只剩 g2：算答了 g2
        rep = self.reply(sub, [{"type": "write", "anchor": "g1", "text": "答 g1"}], page=1)
        rep = self.reply(sub, [{"type": "write", "text": "答 g2"}], page=1)
        self.assertEqual(self.pending()[-1].get("answersRed"), "g2")

    def test_fold_never_answers(self):
        """fold 是「明说放着不算答」：同一次里一条 anchor 答 g1、一条带 fold 的总评，总评不算答 g2（以前只剩一道时 fold 也算答），
        回话里说一句它放着、还没答的是哪几道。"""
        sub, _ = self.send(reds(2))
        rep = self.reply(sub, [{"type": "write", "anchor": "g1", "text": "答一"}, {"type": "write", "fold": True, "text": "总评"}])
        self.assertEqual(rep["count"], 2)
        self.assertEqual([it.get("answersRed") for it in self.pending()], [None, None])
        self.assertEqual(self.ask_notes(rep), [self.say("REPLY_FOLD_KEPT", k=2, type=" write ", ids="g2")])

    def test_refused_item_is_not_also_said_placed(self):
        """短批注写长了、没落点、两道都开着：这一条没写上，回话不再同时说它「当成长回答放在……旁边」（中英）。"""
        for sid, lang in (("A", "zh"), ("E", "en")):
            with self.subTest(lang=lang):
                self.drop_pending()
                sub, _ = self.send(reds(2), sid=sid)
                st, rep = self.j("POST", "/bridge/reply", {"sid": sid, "submission": sub, "items": [{"type": "note", "text": LONG}]})
                self.assertEqual(st, 400, rep)
                self.assertIn(self.say("REPLY_WHICH_RED", lang, k=1, type=" note ", ids=prompt.text("LIST_SEP", lang).join(("g1", "g2"))),
                              rep["error"])
                self.assertNotIn("当成长回答" if lang == "zh" else "treated as a long answer", rep["error"])
        # 只退了这一条、别的照写时也一样：说它没写上的那句在，说它放在哪的那句不在
        self.drop_pending()
        sub, _ = self.send(reds(3))
        rep = self.reply(sub, [{"type": "tick", "anchor": "g1"}, {"type": "note", "text": LONG}, {"type": "write", "anchor": "end", "text": "长"}])
        self.assertEqual(rep["count"], 1)
        self.assertEqual(self.ask_notes(rep), [self.say("REPLY_WHICH_RED", k=2, type=" note ", ids="g2、g3"),
                                               self.say("REPLY_WHICH_RED", k=3, type=" write ", ids="g2、g3")])

    def test_upper_case_line_anchor(self):
        """G1:1 和 g1:1 一样：组号检查认它，回写的组表里也有这一行（平板把它小写了去找）；write 指着它算指明了。"""
        sub, _ = self.send(reds(2))
        rep = self.reply(sub, [{"type": "note", "anchor": "G1:1", "text": "七点"}])
        self.assertEqual(rep["count"], 1)
        f = self.app._key_file("scratch", self.app.page_key("scratch", 0), ".pending.json")
        self.assertIn("g1:1", json.loads(f.read_text("utf-8"))[-1]["groups"])
        self.drop_pending()
        rep = self.reply(sub, [{"type": "write", "anchor": "G1:1", "text": "答一"}])
        self.assertEqual((rep["count"], self.ask_notes(rep)), (1, []))

    def test_two_bad_refs_in_english(self):
        """英文：两个组号都不存在时不说成单数（「from g98, to g99 is not a group number」）。"""
        sub, _ = self.send(reds(2), sid="E")
        st, rep = self.j("POST", "/bridge/reply", {"sid": "E", "submission": sub, "items": [{"type": "arrow", "from": "g98", "to": "g99"}]})
        self.assertEqual(st, 400, rep)
        self.assertIn("from g98, to g99", rep["error"])
        self.assertNotIn(" is not a group number", rep["error"])


class ClientWordsTest(ReplyBase):
    """三家客户端（Codex、Antigravity、Claude 插件）转回给 AI 的话，测试里用的是 reply_says：这里证明服务对 RELAY_ITEMS 真这样说，
    部分退回（回话的 notes）和全部退回（报错的整句）、中英各一遍。"""

    def test_what_the_clients_relay(self):
        for sid, lang in (("A", "zh"), ("E", "en")):
            with self.subTest(lang=lang):
                notes, error = reply_says(lang)
                strokes = reds(2)
                self.drop_pending()  # 上一种语言照写的那条（算答了 g2）不留着
                sub, _ = self.send(strokes, sid=sid)
                st, rep = self.j("POST", "/bridge/reply", {"sid": sid, "submission": sub, "items": RELAY_ITEMS})
                self.assertEqual((st, rep.get("error")), (400, error))
                self.put_page(0, strokes, ai=[{"id": "n1", "type": "note", "text": "a", "on": ids_of(strokes, "g1")}])
                rep = self.reply(sub, RELAY_ITEMS, sid=sid)
                self.assertEqual((rep["count"], self.ask_notes(rep)), (1, notes))


if __name__ == "__main__":
    unittest.main()
