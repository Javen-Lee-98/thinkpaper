"""M7 按行交的读法算数（2026-12-02，见 docs/PRODUCT.md 第 2 节「已读段落表」「黑字也交读法」）。

一组分了几行（消息里写着「分 N 行」）时，AI 可以按行交读法（anchor 写 g1:1）。服务回写时给按行的锚点补上那一行的笔
（server.App.line_anchors），平板照它存一条读法：笔只有那一行，版本是整组的（static/app.js 的 readEntry）。
这里照服务真回写出来的 gx 造平板存下的读法，再交一次，看已读段落表和「还没有读法的组」。

    .venv\\Scripts\\python.exe -m unittest tests.test_line_reads -v

例子都是编的，放在临时文件夹里。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # 单独跑这个文件时也找得到 test_server
import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上

import pages  # noqa: E402
import paragraphs  # noqa: E402
import prompt  # noqa: E402
import test_server as T  # noqa: E402  只引模块（不把它的测试类引进来，免得跑两遍）
from test_inksheet import glyph, pen  # noqa: E402
from test_stitch import fixture, screenshot  # noqa: E402

T0 = 1_700_000_000_000
# 公开副本里没有 tools/realpage.py（make_release.py 不导出它）：只有那一处 subTest 用它，用到时才导入。
# 认公开副本靠 inkthink/docs/ 在不在（导出时整个去掉，私有仓库里一定在），不靠「导入不了」：私有仓库里它丢了要报错
PUBLIC_COPY = not (Path(__file__).resolve().parents[1] / "docs").is_dir()


def two_lines():
    """一组写了两行：第一行三个字，紧接着在下面写第二行的一个字（像列表的下一个编号）。服务端分组是一组 g1，分 2 行。"""
    return (glyph("a", T0, 100, 100, 30) + glyph("b", T0 + 400, 150, 100, 30) + glyph("c", T0 + 800, 200, 100, 30)
            + glyph("d", T0 + 1400, 100, 150, 30))


class LineReadsBase(unittest.TestCase):
    setUp = T.HttpTest.setUp
    tearDown = T.HttpTest.tearDown
    call = T.HttpTest.call
    j = T.HttpTest.j

    def save(self, strokes, reads=()):
        page = {"v": 1, "strokes": strokes, "ai": [], "reads": list(reads)}
        self.assertEqual(self.call("PUT", "/api/page?nb=scratch&i=0", page)[0], 200)

    def send(self, strokes, reads=(), sid="B"):
        """存成草稿本第 1 页、按服务端的分组整页交上去：返回（投递编号, 消息）。"""
        self.j("POST", "/bridge/hello", {"sid": sid, "label": "idea", "cwd": "E:\\x"})
        self.save(strokes, reads)
        ids = {gid: [s["id"] for s in ss] for gid, ss in pages.group_strokes(strokes)}
        groups = [dict(g, inSel=True, ids=ids.get(g["id"], [])) for g in pages.compute_groups(strokes)]
        sel = dict(x0=0, y0=0, x1=800, y1=600)
        body = dict(T.send_payload(target=sid), groups=groups, sel=sel, crop=dict(sel, w=800, h=600, scale=1),
                    images={"crop": "data:image/jpeg;base64," + screenshot(800, 600)})
        st, sent = self.j("POST", "/api/send", body)
        self.assertEqual(st, 200, sent)
        return sent["id"], self.j("GET", f"/bridge/poll?sid={sid}")[1]["submission"]["text"]

    def reply(self, sub, items, sid="B"):
        st, rep = self.j("POST", "/bridge/reply", {"sid": sid, "submission": sub, "items": items})
        self.assertEqual(st, 200, rep)
        return rep

    def landed(self, strokes, t=1):
        """平板把最近一次回写里的 read 落到页上（照 static/app.js 的 readEntry）：笔取 gx[anchor].ids 里这一页上有的，
        版本取 gx[anchor].version。返回这几条读法。"""
        f = self.app._key_file("scratch", self.app.page_key("scratch", 0), ".pending.json")
        entry = json.loads(f.read_text("utf-8"))[-1]
        have = {s["id"] for s in strokes}
        out = []
        for k, it in enumerate(it for it in entry["items"] if it["type"] == "read"):
            g = entry["gx"][it["anchor"]]
            r = dict(req=entry["req"], t=t + k, text=it["text"], anchor=it["anchor"], ids=[i for i in g["ids"] if i in have])
            if g.get("version"):
                r["version"] = g["version"]
            out.append(r)
        return out


def unread(msg):
    return next((s for s in msg.split("\n") if s.startswith("还没有读法的组")), "")


class ReproTest(LineReadsBase):
    def test_every_line_read_counts_as_the_group(self):
        """毛病（12-02 试验算时看到的）：AI 按行交齐了 g1:1、g1:2，下一次交稿 g1 仍在「还没有读法的组」里，段落表里也没有它。"""
        strokes = two_lines()
        sub, msg = self.send(strokes)
        self.assertIn("｜分 2 行（g1:1、g1:2）", msg)
        self.assertIn("g1", unread(msg))
        self.reply(sub, [{"type": "read", "anchor": "g1:1", "text": "第一行"}, {"type": "read", "anchor": "g1:2", "text": "第二行"}])
        reads = self.landed(strokes)
        # 存下的样子：笔只有那一行，版本是整组的
        self.assertEqual([sorted(r["ids"]) for r in reads], [["aa", "ab", "ba", "bb", "ca", "cb"], ["da", "db"]])
        self.assertEqual(len(reads[0]["version"]), 8)
        self.assertEqual(reads[0]["version"], reads[1]["version"])
        sid, again = self.send(strokes, reads)
        self.assertNotIn("g1", unread(again))
        row, = self.app.load_submission(sid)["paragraphs"]
        self.assertEqual(row["text"], "第一行\n第二行")
        # 各行都没和别的组在同一行：照旧整组一行（M1 暂定，按行交齐的只在要和别的组合行时才拆开写）
        self.assertEqual(row["status"], "AI 读·未核")
        self.assertNotIn("第二行", again)  # 没核过的读法不写给 AI（2026-12-17 用户定）；出成什么样查 test_paragraphs
        self.assertNotIn("[g1:1", again)


def read_item(anchor, text="字"):
    return dict(type="read", anchor=anchor, text=text)


class DeliveryTest(LineReadsBase):
    def assert_group_unread(self, strokes, reads):
        sub, msg = self.send(strokes, reads)
        self.assertEqual(unread(msg).split("。", 1)[0], "还没有读法的组：g1")
        self.assertNotIn("g1", [r["group"] for r in self.app.load_submission(sub).get("paragraphs", [])])
        return sub

    def test_long_fraction_line_read_round_trip(self):
        # 分式下面接着写一行，同属 g1，保证走按行锚点的回写。
        strokes = [pen((150, 76), (152, 92), sid="num", t=T0),
                   pen((100, 100), (200, 100), sid="bar", t=T0 + 100),
                   pen((150, 108), (152, 124), sid="den", t=T0 + 200),
                   pen((150, 156), (152, 172), sid="next", t=T0 + 300)]
        sub, msg = self.send(strokes)
        self.assertIn("｜分 2 行（g1:1、g1:2）", msg)
        self.assertIn("g1", unread(msg))
        self.assertEqual(self.reply(sub, [read_item("g1:1", "分式"), read_item("g1:2", "下一行")])["notes"], [])
        fraction, following = self.landed(strokes)
        self.assertCountEqual(fraction["ids"], ["num", "bar", "den"])
        self.assertEqual(following["ids"], ["next"])
        sid, again = self.send(strokes, [fraction, following])
        self.assertNotIn("g1", unread(again))
        row, = self.app.load_submission(sid)["paragraphs"]
        self.assertEqual(row["text"], "分式\n下一行")
        self.assertEqual(row["status"], "AI 读·未核")
        self.assertNotIn("下一行", again)  # 没核过的读法不写给 AI（2026-12-17 用户定）；出成什么样查 test_paragraphs
        self.assertNotIn("[g1:1", again)

        # 旧分法的四条读法即使整组版本相同，也不能按旧行号算成已读。
        old = [dict(fraction, anchor=f"g1:{i}", ids=[s["id"]], text=s["id"])
               for i, s in enumerate(strokes, 1)]
        self.assert_group_unread(strokes, old)

    def test_partial_and_duplicate_stay_unread(self):
        strokes = two_lines()
        sub, _ = self.send(strokes)
        self.reply(sub, [read_item("g1:1", "初读")])
        first, = self.landed(strokes)
        self.assert_group_unread(strokes, [first])
        self.assert_group_unread(strokes, [first, dict(first, text="重读")])

    def test_added_stroke_requires_both_lines_again(self):
        strokes = two_lines()
        sub, _ = self.send(strokes)
        self.reply(sub, [read_item("g1:1"), read_item("g1:2")])
        old = self.landed(strokes)
        strokes += glyph("e", T0 + 1750, 145, 150, 30)[:1]
        self.assertEqual(len(pages.compute_groups(strokes)), 1)
        sub = self.assert_group_unread(strokes, old)
        self.reply(sub, [read_item("g1:2")])
        self.assert_group_unread(strokes, old + self.landed(strokes))

    def test_reviewed_line_keeps_text_but_no_group_frame(self):
        # 两种先后都试：点过「读对了」的那一行，读法可能交得比另一行早（最后凑齐的是它），也可能交得晚。
        for order in ("g1:2 first", "g1:1 first"):
            with self.subTest(order=order):
                strokes = two_lines()
                sub, _ = self.send(strokes)
                items = [read_item("g1:2", "下行"), read_item("g1:1", "猜的")]
                self.reply(sub, items if order == "g1:2 first" else items[::-1])
                reads = self.landed(strokes)
                first = next(r for r in reads if r["anchor"] == "g1:1")
                first.update(pid="P1", text="上行", fix=dict(id="f1", at=3, confirmed=True, guess="猜的",
                             live=first["ids"], version=paragraphs.version(strokes[:-2])))
                sub, msg = self.send(strokes, reads)
                self.assertNotIn("g1", unread(msg))
                self.assertNotIn("P1 [", msg)
                row, = self.app.load_submission(sub)["paragraphs"]
                self.assertEqual((row["group"], row["text"], row["pid"], row["status"], row["keep"]),
                                 ("g1", "上行\n下行", None, "AI 读·未核", True))

    def test_owed_lines_across_replies(self):
        sub, _ = self.send(two_lines())
        for anchor, missing in (("g1:1", "g1:2"), ("g1:1", "g1:2"), ("g1:2", "")):
            self.assertEqual(self.reply(sub, [read_item(anchor)])["notes"],
                             [prompt.REPLY_MISSING_READS.format(ids=missing)] if missing else [])

    def test_whole_and_out_of_range_cover_group(self):
        for anchor in ("g1", "g1:5"):
            with self.subTest(anchor=anchor):
                strokes = two_lines()
                sub, _ = self.send(strokes)
                self.assertEqual(self.reply(sub, [read_item(anchor)])["notes"], [])
                read, = self.landed(strokes)
                self.assertCountEqual(read["ids"], [s["id"] for s in strokes])

    def test_note_on_line_requires_other_line(self):
        strokes = two_lines()
        sub, _ = self.send(strokes)
        self.reply(sub, [read_item("g1")])
        sub, msg = self.send(strokes, self.landed(strokes))
        self.assertFalse(unread(msg))  # 这组只因 note 被点名。
        items = [dict(type="note", anchor="g1:1", text="这里"), read_item("g1:1")]
        self.assertEqual(self.reply(sub, items)["notes"], [prompt.REPLY_MISSING_READS.format(ids="g1:2")])

    def test_owed_group_and_line_numbers_sort_numerically(self):
        strokes = [T.glyph(str(i), T0 + 500*i, 100, 100 + 60*i, red=False) for i in range(11)]
        self.save(strokes)
        loc = dict(nb="scratch", page=0, id="sort", live=["g10", "g2"], unread=["g10", "g2"],
                   gx={"g10": dict(ids=[s["id"] for s in strokes])})
        self.assertEqual(self.app.reads_owed(loc, [read_item("g10:1")]),
                         ["g2"] + [f"g10:{k}" for k in range(2, 12)])

    def test_split_fallbacks_and_lazy_page_load(self):
        strokes = two_lines()
        loc = dict(id="fallback", nb="scratch", page=0, live=["g1"], unread=["g1"],
                   gx={"g1": dict(ids=[s["id"] for s in strokes])})
        for changes, anchor in (({}, "G1:1"), ({}, "1:1"), ({}, "g1:bad"), ({"gx": {}}, "g1:1"),
                                ({"nb": None}, "g1:1"), ({"page": None}, "g1:1")):
            with self.subTest(changes=changes, anchor=anchor), patch.object(self.app, "load_page") as load:
                self.app.reads_seen.clear()
                self.assertEqual(self.app.reads_owed(dict(loc, **changes), [read_item(anchor)]), [])
                load.assert_not_called()
        def loader(result):
            def load_page(nb, page):
                self.assertFalse(self.app.reads_lock.locked())
                if isinstance(result, Exception):
                    raise result
                return result
            return load_page
        # 页面转过：照旧当整组。
        with patch.object(self.app, "load_page", loader(json.dumps(dict(strokes=strokes, rot=90)))):
            self.app.reads_seen.clear()
            self.assertEqual(self.app.reads_owed(loc, [read_item("g1:1")]), [])
        # 读不出这一页：照旧报错（改之前也是），不把一行的字当整组记下。
        for result in (OSError(), "{"):
            with self.subTest(result=type(result)), patch.object(self.app, "load_page", loader(result)):
                self.app.reads_seen.clear()
                with self.assertRaises((OSError, ValueError)):
                    self.app.reads_owed(loc, [read_item("g1:1")])
                self.assertEqual(self.app.reads_owed(loc, [read_item("g1")]), [])


class BlockRecoTest(unittest.TestCase):
    def app(self):
        app = T.make_app(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(T.server.recognize, "AVAILABLE", True))

        def fake(candidates, split_lines=None, *, joined=()):
            reads = {gid: dict(text=["字"], lang="zh") for gid, _ in candidates}
            for refs, _ in joined:
                reads[refs] = dict(text=["下行" if refs[-1].endswith(":2") else "字字"], lang="zh")
            return reads

        self.recognizer = self.enterContext(patch.object(T.server.recognize, "recognize_lang", side_effect=fake))
        return app

    def test_second_line_and_whole_group_join(self):
        app = self.app()
        a = two_lines()
        b = glyph("b2", T0 + 42000, 135, 150, 30)
        page, groups, _ = fixture([a, b])
        self.assertEqual(app.attach_reco("scratch", 0, groups, page=page, join_limit=15), 1)
        self.assertEqual(self.recognizer.call_args.kwargs["joined"],
                         [(("g1:2", "g2"), a[-2:] + b)])
        self.assertNotIn("reco_join", groups[0])
        joined = groups[1]["reco_join"]
        self.assertEqual((joined["with"], joined["n"]), (["g1:2"], 4))
        box = pages.union(pages.union(*map(pages.stroke_box, a[-2:])), pages.union(*map(pages.stroke_box, b)))
        self.assertEqual(joined["bbox"], list(map(round, box)))
        self.assertEqual(prompt.fmt_joined(groups[1], {"g1": groups[0]}), "｜和 g1:2 连起来认：「字字」")

    def test_right_block_keeps_both_ranked_chains(self):
        app = self.app()
        right = two_lines()
        first = glyph("left1", T0 + 42000, 65, 100, 30)
        second = glyph("left2", T0 + 8000, 65, 150, 30)
        page, groups, _ = fixture([first, second, right])
        groups[2]["id"] = "g5"
        self.assertEqual(app.attach_reco("scratch", 0, groups, page=page, join_limit=15), 2)
        joined = groups[2]["reco_join"]
        self.assertEqual((joined["with"], joined["self"]), (["g1"], "g5:1"))
        self.assertEqual(prompt.fmt_joined(groups[2], {"g1": groups[0]}),
                         "｜g5:1 和 g1 连起来认：「字字」｜g5:2 和 g2 连起来认：「下行」")

    def test_two_joins_in_submission_scan_and_replay(self):
        app = self.app()
        page, groups, _ = fixture([glyph("left1", T0 - 84000, 65, 100, 30),
                                   glyph("left2", T0 - 42000, 65, 150, 30), two_lines()])
        app.save_page("scratch", 0, json.dumps(page))
        crop = dict(x0=0, y0=0, x1=800, y1=600, w=800, h=600, scale=1)
        groups[2]["reco_join_more"] = [{"with": ["g9"], "text": ["过期"]}]
        req = dict(T.send_payload(), groups=groups, crop=crop, sel=crop,
                   images=dict(crop="data:image/jpeg;base64," + screenshot(800, 600)))
        sid, msg = app.save_submission(req)
        scan, scan_msg, _ = app.scan("scratch", [1], origin="tablet")
        meta = app.load_submission(scan)
        recognition = meta["pages"]["1"]["recognition"]["g3"]
        expected = "｜g3:1 和 g1 连起来认：「字字」｜g3:2 和 g2 连起来认：「下行」"
        for source, message in (("交稿", msg), ("整本", scan_msg), ("重画", None)):
            with self.subTest(source=source):
                if message is None:
                    if PUBLIC_COPY:
                        self.skipTest("公开副本里没有 tools/realpage.py（上线前量新旧差别的工具，不公开）")
                    from tools import realpage
                    message = prompt.build_scan_message(**realpage.scan_args(meta, ["p001.png"]))
                self.assertIn(expected, message)
                self.assertNotIn("过期", message)
        for record in (app.load_submission(sid)["groups"][2], recognition):
            first, second = record["reco_join"], record["reco_join_more"][0]
            self.assertEqual((first["self"], first["with"]), ("g3:1", ["g1"]))
            self.assertEqual((second["self"], second["with"], second["n"], second["bbox"]),
                             ("g3:2", ["g2"], 4, [53, 148, 112, 182]))

    def test_legacy_join_replay_verbatim(self):
        record = {"id": "g2", "reco": ["乙"], "reco_lang": "zh",
                  "reco_join": {"with": ["g1"], "text": ["甲乙", "甲已"]}}
        self.assertEqual(prompt.fmt_reco(record, {"g1": {"n": 2}}),
                         "｜电脑识别（按中文认）：「乙」｜和 g1 连起来认：「甲乙」（或：甲已）")

    def test_additional_join_checks_unshown_member(self):
        app = self.app()
        fraction = [pen((150, 76), (152, 92), sid="num"), pen((100, 100), (200, 100), sid="bar"),
                    pen((150, 108), (152, 124), sid="den")]
        groups = [{"id": "g1"}, {"id": "g2"}, {"id": "g3",
                  "reco_join": {"with": ["g1"], "text": ["第一串"]},
                  "reco_join_more": [{"with": ["g2"], "text": ["第二串"]}]}]
        app.attach_lines(groups, {"g2": fraction}, shown=set())
        self.assertTrue(groups[1].get("reco_fraction"))
        self.assertEqual(prompt.fmt_joined(groups[2], {g["id"]: g for g in groups}), "｜和 g1 连起来认：「第一串」")

    def test_fraction_only_filters_the_join_on_its_own_line(self):
        app = self.app()
        left = [pen((150, 76), (152, 92), sid="num", t=T0),
                pen((100, 100), (200, 100), sid="bar", t=T0 + 100),
                pen((150, 108), (152, 124), sid="den", t=T0 + 200)] + glyph("next", T0 + 500, 150, 156, 20)
        for line, x, y, size in ((2, 183, 156, 20), (1, 220, 86, 30)):
            with self.subTest(line=line):
                page, groups, mine = fixture([left, glyph(f"right{line}", T0 + 42000, x, y, size)])
                self.assertEqual(app.attach_reco("scratch", 0, groups, page=page, join_limit=15), 1)
                app.attach_lines(groups, mine)
                self.assertTrue(groups[0]["reco_fraction"])
                joined = groups[1]["reco_join"]
                self.assertEqual(joined["with"], [f"g1:{line}"])
                self.assertEqual(prompt.fmt_joined(groups[1], {"g1": groups[0]}),
                                 "｜和 g1:2 连起来认：「字字」" if line == 2 else "")
                if line == 1:
                    self.assertIs(joined.get("fraction"), True)
                else:
                    self.assertNotIn("fraction", joined)

    def test_scan_both_colors_uses_line_refs(self):
        app = self.app()
        for red in (False, True):
            with self.subTest(red=red):
                strokes = two_lines() + glyph("late", T0 + 42000, 135, 150, 30)
                for s in strokes:
                    s["c"] = "r" if red else ""
                app.save_page("scratch", 0, json.dumps(dict(strokes=strokes)))
                sid, msg, _ = app.scan("scratch", [1], origin="tablet")
                reco = app.load_submission(sid)["pages"]["1"]["recognition"]["g2"]
                self.assertEqual(reco["reco_join"]["with"], ["g1:2"])
                self.assertIn("｜和 g1:2 连起来认：「字字」", msg)


class TableTest(unittest.TestCase):
    def setUp(self):
        self.strokes = two_lines()
        self.groups = pages.compute_groups(self.strokes)
        self.mine = dict(pages.group_strokes(self.strokes))
        self.version = paragraphs.version(self.strokes)
        self.groups[0]["version"] = self.version
        ids = [s["id"] for s in self.strokes]
        # 以前一轮同一组叫 g9，这一轮叫 g1。组和行都要按笔认。
        self.first = dict(ids=ids[:-2], version=self.version, anchor="g9:1", text=" 上 ")
        self.second = dict(ids=ids[-2:], version=self.version, anchor="g9:2", text=" 下 ")
        self.whole = dict(ids=ids, version=self.version, anchor="g9", text="整组")
        self.clip = dict(x0=0, y0=0, x1=800, y1=600)

    def table(self, *reads, **clip):
        return paragraphs.table(dict(strokes=self.strokes, reads=reads), self.groups, self.mine,
                                dict(self.clip, **clip), False, 0)

    def test_reversed_lines_use_latest_text_in_page_order(self):
        row, = self.table(self.second, self.first, dict(self.first, text="  新上  "))
        self.assertEqual((row["group"], row["text"], row["bbox"], row["red"]),
                         ("g1", "新上\n下", self.table(self.whole)[0]["bbox"], False))
        self.assertEqual(self.table(self.second, self.first, y1=145), [])
        self.groups[0]["red"] = True
        self.assertTrue(self.table(self.second, self.first)[0]["red"])

    def test_complete_newer_lines_replace_whole_ai(self):
        row, = self.table(self.whole, self.first, self.second)
        self.assertEqual(row["text"], "上\n下")

    def test_whole_ai_wins_over_older_or_missing_line(self):
        for reads in ((self.first, self.whole, self.second), (self.second, self.whole, self.first),
                      (self.whole, self.second), (self.first, self.second, self.whole)):
            with self.subTest(anchors=[r["anchor"] for r in reads]):
                row, = self.table(*reads)
                self.assertEqual(row["text"], "整组")
        row, = self.table(self.whole, self.first, dict(self.whole, text="新整组"), self.second)
        self.assertEqual(row["text"], "新整组")

    def test_whole_user_review_wins_over_new_lines(self):
        whole = dict(self.whole, pid="P1", fix=dict(id="f", at=2, confirmed=True,
                     version=self.version, live=self.whole["ids"], guess="整组"))
        row, = self.table(whole, self.first, self.second)
        self.assertEqual((row["pid"], row["status"], row["keep"], row["text"]), ("P1", "已确认", False, "整组"))

    def test_older_whole_correction_wins_over_complete_reviewed_lines(self):
        whole = dict(self.whole, pid="P3", text="用户更正", fix=dict(live=self.whole["ids"]))
        reviewed = dict(self.first, pid="P4", fix=dict(live=self.first["ids"], confirmed=True))
        self.assertEqual(self.table(reviewed, self.second)[0]["text"], "上\n下")
        row, = self.table(whole, reviewed, self.second)
        self.assertEqual((row["pid"], row["status"], row["text"]), ("P3", "已更正", "用户更正"))

    def test_reviewed_line_that_is_now_the_whole_group_keeps_its_number(self):
        """用户在第一行的灰字上点了「读对了」（fix 只记这一行），后来把第二行擦了：这一组现在正好是用户核过的那几笔，
        照旧（改之前的代码也这样）是有 P 号的一行。只有别的行还在时，按行的核对才不当整组核过。"""
        self.strokes = self.strokes[:-2]
        self.groups = pages.compute_groups(self.strokes)
        self.mine = dict(pages.group_strokes(self.strokes))
        current = paragraphs.version(self.strokes)
        self.groups[0]["version"] = current
        fix = dict(id="f", at=3, confirmed=True, live=self.first["ids"], version=current, guess="上")
        for extra in ({}, {"reviewOnly": True}, {"anchor": "g9"}):
            with self.subTest(extra=extra):
                row, = self.table(dict(self.first, pid="P1", fix=fix, **extra))
                self.assertEqual((row["pid"], row["status"], row["text"]), ("P1", "已确认", " 上 "))

    def test_line_must_be_a_line_read_in_its_own_place(self):
        """回写前后页上挪过，笔会绑错行：第 1 行的字绑在了第 2 行的笔上，撤销回原样后版本又对上。行号对不上的不算。
        整组的读法落下时平板缺了几笔，笔碰巧正好是一行：它不是按行交的，也不算这一行。"""
        swapped = (dict(self.first, anchor="g9:2"), dict(self.second, anchor="g9:1"))
        self.assertEqual(self.table(*swapped), [])
        short_whole = dict(self.whole, ids=self.first["ids"])
        self.assertEqual(self.table(short_whole, self.second), [])
        self.assertEqual(self.table(dict(self.first, anchor="G9:1"), self.second), [])
        row, = self.table(self.first, self.second)
        self.assertEqual(row["text"], "上\n下")

    def test_line_review_must_be_on_this_line_as_it_is(self):
        """点过「读对了」或更正的按行读法：核对时那一行得是现在这样（fix 的版本，旧的没有版本看 fix.live），不然这条不算。"""
        line = paragraphs.version(self.strokes[:-2])
        other = [v.copy() for v in line]
        other[0][-1] += 1  # 核对时那一行的笔形和现在不一样（比如核过以后又改过、再撤销到别的样子）
        good = dict(id="f", at=3, confirmed=False, guess="上", version=line, live=self.first["ids"])
        row, = self.table(dict(self.first, pid="P1", text="改过", fix=good), self.second)
        self.assertEqual((row["text"], row["pid"]), ("改过\n下", None))
        legacy = dict(good)
        del legacy["version"]
        row, = self.table(dict(self.first, pid="P1", text="改过", fix=legacy), self.second)
        self.assertEqual(row["text"], "改过\n下")
        for fix in (dict(good, version=other), dict(good, version=line[1:]), dict(legacy, live=self.first["ids"][1:])):
            with self.subTest(fix=fix):
                self.assertEqual(self.table(dict(self.first, pid="P1", text="改过", fix=fix), self.second), [])

    def test_missing_stale_or_inexact_line_does_not_count(self):
        old = [v.copy() for v in self.version]
        old[0][-1] += 1  # ID 全一样，笔形版本不同。
        legacy = self.first.copy()
        del legacy["version"]
        for bad in (legacy, dict(self.first, version=old), dict(self.first, apart=True),
                    dict(self.first, text="  "), dict(self.first, ids=self.first["ids"][1:])):
            with self.subTest(bad=bad):
                self.assertEqual(self.table(bad, self.second), [])


if __name__ == "__main__":
    unittest.main()
