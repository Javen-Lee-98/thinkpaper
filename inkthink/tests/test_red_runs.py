"""一句红笔分几组写；单独的红色记号；图里楷体没有的字（2026-11-27 用户定，见 docs/PRODUCT.md 第 2 节同日那一条）。

    .venv\\Scripts\\python.exe -m unittest tests.test_red_runs -v

例子都是编的，放在临时文件夹里。
"""
from copy import deepcopy
from datetime import datetime
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import paragraphs
import pages  # noqa: E402
import prompt  # noqa: E402
import red_runs  # noqa: E402
import relations  # noqa: E402
from test_relations import Paper  # noqa: E402
import test_reply_guard as G  # noqa: E402  只引模块
import test_server as T  # noqa: E402

T0 = 1_700_000_000_000
S = 1000


def server_time(seconds):
    stamp = datetime.fromtimestamp(T0 / S + seconds)
    return patch.object(G.server, "datetime", wraps=datetime, now=Mock(return_value=stamp))


def grp(gid, t0, t1, box, red=True, n=3, ids=None, **kw):
    g = {"id": gid, "t0": T0 + t0 * S, "t1": T0 + t1 * S, "bbox": box, "red": red, "n": n, "erased": 0,
         "ids": ids if ids is not None else [f"{gid}s{k}" for k in range(n)]}
    g.update(kw)
    return g


def page_of(groups, ai=()):
    strokes = [{"id": x, "t0": g["t0"], "pts": [[0, 0, .5, 0]]} for g in groups for x in g["ids"]]
    return {"strokes": strokes, "ai": list(ai)}


def note_on(ids, req, t=60, **kw):
    """一条短批注：指着这几笔，答的是 req 那一次交稿，t 秒时落到纸上。"""
    return dict({"id": "n" + ids[0], "type": "note", "text": "好", "on": list(ids), "req": req, "t": T0 + t * S}, **kw)


def sent_of(table):
    """假的「那一次交稿交上去的笔迹」：{交稿编号: [组, …]}；没有的交稿给 None（取不到）。"""
    return lambda req: {x for g in table[req] for x in g["ids"]} if req in table else None


def word(sid, sec, x, y, red=True):
    return T.glyph(sid, T0 + int(sec * S), x, y, red)


def dot(sid, sec, x, y):
    return dict(id=sid, t0=T0 + sec*S, c="r", w=2.1,
                pts=[[x, y, .5, 0], [x+1, y+1, .5, 1]])


def move(stroke, dx=0, dy=0):
    for point in stroke["pts"]:
        point[0] += dx
        point[1] += dy


def packed(strokes):
    groups = pages.compute_groups(strokes)
    for g, cluster in zip(groups, pages._cluster(strokes), strict=True):
        g["ids"] = [s["id"] for s in cluster["strokes"]]
        g["version"] = paragraphs.version(cluster["strokes"])
    return groups


def erased_source_page(*, later_witness=False, gap=41, x=100):
    ss = [word("a", 0, x, 100), word("a2", .3, x+11, 100), word("a3", .6, x+22, 100),
          word("b", gap, x+75, 100)]
    if later_witness:
        ss.append(word("black", 130, x+400, 500, False))
    old = dot("old-dot", 120, x+10, 110)
    old["erasedAt"] = T0 + 150*S
    return ss + [old]


def tablet_groups(ss, answered_ids):
    groups = packed(ss)
    for g in groups:
        g["answered"] = g["red"] and set(g["ids"]) <= answered_ids
    return groups


def entry(meta):
    return meta["pages"]["1"] if meta.get("kind") == "scan" else meta


def snapshot(strokes, scan=False, *, old=False):
    groups = packed(strokes)
    if scan:
        visible = dict(pages.group_strokes(strokes))
        gx = {g["id"]: dict(ids=[s["id"] for s in visible[g["id"]]], red=g["red"], version=g["version"])
              for g in groups if g["id"] in visible}
        meta = dict(kind="scan", created=datetime.fromtimestamp(T0/S + 200).isoformat(timespec="seconds"),
                    pages={"1": dict(key="key", groups={g["id"]: g["bbox"] for g in groups}, gx=gx)})
    else:
        meta = dict(page_key="key", now=T0 + 200*S, groups=groups)
        visible = pages.sent_groups(groups, dict(strokes=strokes))
    if not old:
        entry(meta)["red_layout"] = red_runs.layout_evidence(groups, visible)
    return meta


def direct_groups(strokes, notes):
    direct = {sid for n in notes if not n.get("dismissed") for key in ("on", "on2") for sid in n.get(key, [])}
    visible = dict(pages.group_strokes(strokes))
    groups = packed(strokes)
    for g in groups:
        ss = visible.get(g["id"])
        g["answered"] = bool(ss) and all(s["id"] in direct or s.get("faded") for s in ss)
    return groups


def added(strokes, meta, notes=None, earlier=None, stats=None, *, legacy=False, tablet=False):
    notes = [note_on([strokes[0]["id"]], "r")] if notes is None else notes
    page = dict(strokes=strokes, ai=notes)
    groups = (tablet_groups(strokes, {sid for note in notes for sid in note["on"]}) if tablet
              else direct_groups(strokes, notes))
    records = {r: m for r, m in (("r", meta), ("earlier", earlier)) if m is not None}
    app = Mock(load_submission=records.__getitem__, load_page=lambda nb, i: json.dumps(page))
    sent = G.server.App.sent_strokes(app, "key")
    if legacy:
        return red_runs._legacy_answered(groups, page, sent)
    return red_runs.extend_answered(groups, page, sent, G.server.App.sent_evidence(app, "key"), stats)


class RunsTest(unittest.TestCase):
    def test_runs(self):
        """接着写、挨着的红笔连成一句；中间夹着别的组、停顿太久、离得远都不连。"""
        groups = [
            grp("g1", 0, 5, [100, 100, 300, 140], red=False),
            grp("g2", 60, 63, [500, 100, 560, 146]),        # 「不妥，」
            grp("g3", 66, 90, [566, 90, 930, 140]),         # 「同一本目的也会变化……」：3 秒后、紧挨着
            grp("g4", 200, 200, [600, 300, 640, 330]),      # 一个勾：隔了 110 秒
            grp("g5", 300, 301, [100, 500, 200, 510], red=False),
            grp("g6", 400, 401, [100, 600, 200, 610]),      # 一道线……
            grp("g7", 401, 405, [100, 800, 300, 840]),      # ……紧接着写的字离它 190：不连
            grp("g8", 500, 501, [100, 900, 160, 930]),
            grp("g9", 503, 504, [170, 900, 230, 930], red=False),  # 黑笔夹在中间
            grp("g10", 506, 507, [240, 900, 300, 930]),
            grp("g11", 600, 601, [100, 1000, 160, 1030]),
            grp("g12", 640, 645, [170, 1000, 260, 1030]),   # 停了 39 秒
            grp("g13", 700, 702, [100, 1100, 200, 1300]),   # 多行的高组：空隙按较高那组算（夹到 150）
            grp("g14", 710, 712, [100, 1420, 200, 1450]),
            grp("g15", 800, 801, [100, 1600, 300, 1700]),   # 先圈一圈……
            grp("g16", 802, 803, [330, 1680, 345, 1690]),   # ……圈右边拖一小笔……
            grp("g17", 805, 812, [100, 1760, 300, 1800]),   # ……再在圈下面写字：离那一小笔远（70 > 40），离圈近（60 ≤ 100），也接上
        ]
        self.assertEqual([[g["id"] for g in r] for r in red_runs.runs(groups)],
                         [["g2", "g3"], ["g13", "g14"], ["g15", "g16", "g17"]])
        erased = [dict(g, erased=g["n"]) if g["id"] == "g3" else g for g in groups]   # 全擦掉的组不算
        self.assertEqual([[g["id"] for g in r] for r in red_runs.runs(erased)], [["g13", "g14"], ["g15", "g16", "g17"]])

    def test_extend_answered(self):
        """同一句里有一组回答过、答它的那一次交稿里也带着另一组：另一组也算回答过，记下跟着谁算的。"""
        a, b = grp("g1", 0, 3, [100, 100, 160, 140]), grp("g2", 5, 9, [100, 150, 300, 190])
        page = page_of([a, b], [note_on(b["ids"], "S1")])
        b["answered"] = True
        self.assertEqual(red_runs.extend_answered([a, b], page, sent_of({"S1": [a, b]})), ["g1"])
        self.assertEqual((a["answered"], a["run_of"]), (True, "g2"))

    def test_written_after_the_tap_does_not_count(self):
        """点了「AI」以后接着写的后半句（回答落下时它已经写完了，但那一次交稿里没有它）：照旧是问题。"""
        a, b = grp("g1", 0, 3, [100, 100, 160, 140]), grp("g2", 8, 12, [100, 150, 300, 190])
        a["answered"] = True
        page = page_of([a, b], [note_on(a["ids"], "S1", t=40)])          # 交稿 S1 只有 g1；回答 40 秒时才落下
        self.assertEqual(red_runs.extend_answered([a, b], page, sent_of({"S1": [a]})), [])
        self.assertFalse(b.get("answered"))
        more = dict(b, ids=b["ids"] + ["late"])                            # 交过以后又补了一笔：也不在那一次里
        page = page_of([a, more], [note_on(a["ids"], "S1")])
        self.assertEqual(red_runs.extend_answered([a, more], page, sent_of({"S1": [a, b]})), [])

    def test_unknown_old_or_dismissed_answers_do_not_spread(self):
        """取不到那一次交稿、只靠以前的旧记号（faded）算回答过的、指着它的蓝字被划掉了的：都不往外推。"""
        a, b = grp("g1", 0, 3, [100, 100, 160, 140]), grp("g2", 5, 9, [100, 150, 300, 190])
        b["answered"] = True
        both = sent_of({"S1": [a, b]})
        self.assertEqual(red_runs.extend_answered([a, b], page_of([a, b], [note_on(b["ids"], "S9")]), both), [])
        self.assertEqual(red_runs.extend_answered([a, b], page_of([a, b]), both), [])
        self.assertEqual(red_runs.extend_answered([a, b], page_of([a, b], [note_on(b["ids"], "S1", dismissed=True)]), both), [])
        self.assertFalse(a.get("answered"))

    def test_lone_marks(self):
        """单独一个勾（多大都算）、一短道线、一个点算记号；长的划线、问号、叉、圈、字不算；在一句里的、回答过的不算。"""
        cases = [
            (grp("g1", 0, 1, [100, 100, 130, 130], n=1, reco=["v", "V"]), True),          # 勾
            (grp("g2", 100, 101, [100, 200, 132, 202], n=1), True),                       # 没认过字的一短道横线
            (grp("g3", 200, 201, [100, 300, 130, 330], n=1, reco=["?", "？"]), False),    # 单独的问号是在问
            (grp("g4", 300, 302, [100, 400, 130, 430], n=2, reco=["×", "x"]), False),     # 叉：多半是说蓝字错了
            (grp("g5", 400, 401, [100, 500, 130, 530], n=1, reco=["o", "〇"]), False),    # 圈
            (grp("g6", 500, 502, [100, 600, 160, 660], n=2, reco=["V"]), True),           # 两笔写的大勾
            (grp("g7", 600, 602, [100, 700, 130, 730], n=2, reco=["="]), False),          # 两道线
            (grp("g8", 700, 701, [100, 800, 130, 830], n=1), False),                      # 没认过字、又不是一道线：分不出
            (grp("g9", 800, 801, [100, 900, 130, 904], n=1, reco=["—"]), True),           # 认成破折号的短线
            (grp("g10", 900, 902, [100, 1000, 300, 1040], n=1, reco=["手"]), False),      # 一笔写的字
            (grp("g11", 1000, 1001, [100, 1100, 300, 1104], n=1), False),                 # 长的划线（没认过字）：「看这里」，照旧是问题
            (grp("g12", 1100, 1101, [100, 1200, 240, 1204], n=1, reco=["一"]), False),    # 认成「一」的长划线：一样
            (grp("g13", 1200, 1201, [100, 1300, 104, 1304], n=1, reco=["."]), True),      # 一个点
        ]
        groups = [g for g, _ in cases]
        self.assertEqual(red_runs.lone_marks(groups), [g["id"] for g, want in cases if want])
        tick, text = grp("g1", 0, 1, [100, 100, 130, 130], n=1, reco=["v"]), grp("g2", 2, 5, [140, 100, 300, 130], n=6)
        self.assertEqual(red_runs.lone_marks([tick, text]), [])                           # 勾后面紧接着写了字：是一句
        done = grp("g1", 0, 1, [100, 100, 130, 130], n=1, reco=["v"], answered=True)
        self.assertEqual(red_runs.lone_marks([done]), [])

    def test_unrecognized_dot_and_small_letters(self):
        for name, points, mark in (
            ("点", [(0, 0), (3, 3)], True),
            ("c", [(12, 1), (5, 0), (0, 8), (0, 16), (5, 21), (12, 20)], False),
            ("o", [(6, 0), (0, 9), (5, 20), (12, 10), (6, 0)], False),
        ):
            with self.subTest(name=name):
                box = pages.stroke_box(dict(pts=points))
                g = grp("g1", 0, 1, box, n=1)
                red_runs.lone_marks([g])
                self.assertEqual(prompt.asking(g), not mark)

    def test_prompt_labels(self):
        g = {"id": "g1", "red": True, "lone_mark": True}
        self.assertFalse(prompt.asking(g))
        self.assertEqual(prompt.red_label(g), "｜红笔（记号，不用答）")
        self.assertEqual(prompt.red_label(dict(g, answered=True)), "｜红笔（回答过）")
        self.assertEqual(prompt.red_label(dict(g, note_on="车票要提前买")), "｜红笔（记号，写在蓝字批注「车票要提前买」上，不用答）")


class LineRunsTest(unittest.TestCase):
    def test_line_runs_and_the_pause_switch(self):
        """版面一行按「接着写」切（M1，暂定不看停顿）：开关是 None 时整行一段；设成 30 秒时，
        从左到右相邻两块隔了 30 秒以上（哪块先写都算）就断开，有一块的笔没有时刻也断开。"""
        def row(t0, t1):
            return {"strokes": [{"t0": T0 + t0 * S, "pts": [[0, 0, .5, 0], [1, 1, .5, (t1 - t0) * S]]}]}
        layout = {"rows": [row(0, 2), row(5, 6), row(60, 61), row(40, 41), {"strokes": [{"pts": [[0, 0, .5, 0]]}]}],
                  "lines": [{"rows": [0, 1, 2, 3, 4]}]}
        old = red_runs.LINE_PAUSE_MS
        try:
            red_runs.LINE_PAUSE_MS = None
            self.assertEqual(red_runs.line_runs(layout, 0), [[0, 1, 2, 3, 4]])
            red_runs.LINE_PAUSE_MS = 30_000
            # 1→2 隔 54 秒断开；2、3 是后写的在左边：隔 19 秒照样接上；4 没有时刻断开
            self.assertEqual(red_runs.line_runs(layout, 0), [[0, 1], [2, 3], [4]])
        finally:
            red_runs.LINE_PAUSE_MS = old


class AnswerLayoutTest(unittest.TestCase):
    key = "p0000"
    now = 60_000

    def pair(self, x, y, t=41_100):
        p = Paper()
        p.word(100, 100, red=True, t=1000)
        p.word(x, y, red=True, t=t)
        p.groups[0]["answered"] = True
        return p

    def submission(self, p):
        groups = deepcopy(p.groups)
        for g in groups:
            ss = p.strokes[g["id"]]
            g.update(version=paragraphs.version(ss), erased=sum(bool(s.get("erasedAt")) for s in ss))
        return dict(page_key=self.key, groups=groups, now=self.now,
                    red_layout=red_runs.layout_evidence(groups, p.strokes))

    def page(self, p):
        return dict(strokes=[s for ss in p.strokes.values() for s in ss], ai=[note_on(p.groups[0]["ids"], "r")])

    def extend(self, p, meta, **kw):
        return red_runs.extend_answered(p.groups, self.page(p), sent_of({"r": meta["groups"]}),
                                        lambda req: meta["red_layout"], **kw)

    def same_line(self, p):
        vis = {gid: [s for s in ss if not s.get("erasedAt")] for gid, ss in p.strokes.items()}
        layout = relations.page_layout(p.groups, vis)
        lines = {r["gid"]: r["line"] for r in layout["rows"]}
        return lines["g1"] == lines["g2"]

    def test_two_lines_scope(self):
        p = self.pair(100, 140, t=4000)
        meta = self.submission(p)
        self.assertTrue(red_runs.runs(p.groups))
        self.assertEqual(self.extend(p, meta), [])
        with patch.object(red_runs, "SCOPE", "para"):
            stats = {}
            self.assertEqual(self.extend(p, meta, stats=stats), ["g2"])
            self.assertEqual(stats["line"], ["g2"])

    def test_same_line_with_group_renumbering(self):
        p = self.pair(145, 100, t=5000)
        meta = self.submission(p)
        for g in p.groups:
            g["id"] += "-old"
        self.assertEqual(self.extend(p, meta), ["g2-old"])
        self.assertEqual(p.groups[1]["run_of"], "g1-old")

    def test_later_edits_cannot_answer_a_question(self):
        for edit, x, y in (("add", 210, 100), ("move", 145, 180), ("erase", 169, 100)):
            with self.subTest(edit=edit):
                p = self.pair(x, y)
                if edit == "erase":
                    # 附近有两组小字时，两块之间的空隙够拆成两行。擦掉一组小字，中位字高变大。
                    for left in (120, 150):
                        p.add([[(u, 150), (u + 4, 151), (u + 2, 155), (u + 5, 157)] for u in (left, left + 9, left + 18)])
                meta = self.submission(p)
                self.assertFalse(self.same_line(p))
                self.assertEqual(red_runs.runs(p.groups), [])
                if edit == "add":
                    p.word(155, 100, red=True, t=self.now + 1000)
                elif edit == "move":
                    for s in p.strokes["g2"]:
                        for pt in s["pts"]:
                            pt[1] -= 80
                    p.groups[1]["bbox"] = [v - 80 if i in (1, 3) else v for i, v in enumerate(p.groups[1]["bbox"])]
                else:
                    for s in p.strokes["g4"]:
                        s["erasedAt"] = self.now + 1
                    p.groups[3]["erased"] = p.groups[3]["n"]
                self.assertTrue(self.same_line(p))
                self.assertEqual(self.extend(p, meta), [])

    def test_arrow_uses_time(self):
        p = Paper()
        p.word(100, 100, red=True)
        p.groups[0]["answered"] = True
        p.add([[(5, 110), (90, 110)], [(80, 104), (90, 110), (80, 116)]], red=True)
        self.assertEqual([r["gid"] for r in relations.page_layout(p.groups, p.strokes)["rows"]], ["g1"])
        stats = {}
        self.assertEqual(self.extend(p, self.submission(p), stats=stats), ["g2"])
        self.assertEqual(stats["mark"], ["g2"])
        self.assertFalse(stats.get("unbuilt"))

    def test_all_live_strokes_required_and_no_transitive_answers(self):
        p = self.pair(145, 100)
        p.word(145, 140, red=True, t=43000)
        meta = self.submission(p)
        # 现在的 g2 含两行，都在交稿里；两行都过关才能跟着算。
        g2, g3 = p.groups[1:]
        g2["ids"].append(g3["ids"].pop(0))
        page = self.page(p)
        page["ai"].append(note_on(g2["ids"][:1], "r"))
        self.assertEqual(red_runs.extend_answered(p.groups, page, sent_of({"r": meta["groups"]}),
                                                  evidence=lambda r: meta["red_layout"]), [])
        late = dict(p.strokes["g2"][0], id="late")
        p.strokes["g2"].append(late)
        g2["ids"].append("late")
        self.assertEqual(self.extend(p, meta), [])


class GlyphTest(unittest.TestCase):
    """电脑上画的图用楷体，楷体里没有的字换一种有这个字的本机字体画，不画成方框。"""

    def setUp(self):
        if pages.fitz is None or not pages.NOTE_FONT or not pages._fallbacks():
            self.skipTest("这台电脑上没有楷体或后备字体")
        if pages._font().has_glyph(ord("ⁿ")):
            self.skipTest("楷体里有 ⁿ，用不上后备字体")

    def render(self, text, helper):
        fitz = pages.fitz
        doc = fitz.open()
        try:
            pg = doc.new_page(width=320, height=60)
            if helper:
                pages.insert_note_text(pg, (10, 40), text, 24, color=(0, 0, 0))
            else:
                pg.insert_text((10, 40), text, fontsize=24, color=(0, 0, 0), **pages.NOTE_KW)
            return pg.get_pixmap().samples
        finally:
            doc.close()

    def test_runs_and_rendering(self):
        runs = pages.text_runs("[0,1]ⁿ 上凸")
        self.assertEqual([r[1] for r in runs], ["[0,1]", "ⁿ", " 上凸"])
        self.assertIs(runs[0][0], pages.NOTE_KW)
        self.assertIsNot(runs[1][0], pages.NOTE_KW)
        self.assertEqual(self.render("上凸 v9", True), self.render("上凸 v9", False))       # 楷体都有：和原来一模一样
        self.assertNotEqual(self.render("[0,1]ⁿ", True), self.render("[0,1]ⁿ", False))   # 楷体没有 ⁿ：换字体画


glyph = T.glyph


class ServerTest(G.GuardBase):
    def strokes(self):
        return [glyph("a", T0, 100, 300), glyph("b", T0 + 5000, 100, 350),               # g1、g2：时间相接，版面两行
                glyph("c", T0 + 200000, 100, 500, red=False),                            # g3：黑笔
                T.stroke("d", T0 + 300000, 100, 700, red=True, n=5),                     # g4：单独一短道红线（长 32）
                glyph("e", T0 + 400000, 100, 900), glyph("f", T0 + 405000, 100, 950),   # g5、g6：g6 是交了 g5 以后才写的
                T.stroke("h", T0 + 500000, 100, 1100, red=True, n=20)]                   # g7：单独一道长划线（长 152）

    def labels(self, text):
        """书写过程里每一组的红笔标法：{组号: 「红笔（……）」}。"""
        rows = [ln.strip() for ln in text.splitlines()]  # 整本检测的书写过程每行前面缩进
        return {ln.split("｜")[0]: next((p for p in ln.split("｜") if p.startswith("红笔")), None)
                for ln in rows if ln.startswith("g") and "｜" in ln}

    def submit(self, strokes, ai=None, answered=()):
        self.put_page(0, strokes, ai=ai)
        ids = {gid: [s["id"] for s in ss] for gid, ss in pages.group_strokes(strokes)}
        groups = [dict(g, inSel=True, ids=ids.get(g["id"], [])) for g in pages.compute_groups(strokes)]
        for g in groups:  # 平板照每一笔有没有蓝字指着标的
            g["answered"] = g["id"] in answered or None
        st, sent = self.j("POST", "/api/send", dict(T.send_payload(target="B"), groups=groups))
        self.assertEqual(st, 200, sent)
        return sent["id"], groups, self.j("GET", "/bridge/poll?sid=B")[1]["submission"]["text"]

    def test_send_and_scan(self):
        self.setUpGuard()
        strokes = self.strokes()
        sub0, g0, _ = self.submit(strokes[:5])                                  # 先交了 g1–g5（g6 还没写）
        self.assertEqual([g["ids"] for g in g0], [["a"], ["b"], ["c"], ["d"], ["e"]])
        sub1, g1, text1 = self.submit(strokes)                                  # 后来又交了一次：g1–g7 都在
        self.assertIn("g7 只是红色记号、没有字：它指多大范围按内容定", text1)   # g7 是这次新画的长划线：点进那一句
        self.assertEqual([g["ids"] for g in g1], [["a"], ["b"], ["c"], ["d"], ["e"], ["f"], ["h"]])
        ai = [{"id": "n1", "type": "note", "text": "好", "on": ["b"], "req": sub1, "t": T0 + 600000},
              {"id": "n2", "type": "note", "text": "嗯", "on": ["e"], "req": sub0, "t": T0 + 600000}]  # 答 g5 的那次没有 g6，落下时 g6 已经写了
        sub2, _, text = self.submit(strokes, ai=ai, answered=("g2", "g5"))
        want = {"g1": "红笔（问题）", "g2": "红笔（回答过）", "g4": "红笔（记号，不用答）", "g5": "红笔（回答过）",
                "g6": "红笔（问题）", "g7": "红笔（问题）"}
        got = self.labels(text)
        self.assertEqual({k: got.get(k) for k in want}, want, text)
        rep = self.reply(sub2, [{"type": "note", "anchor": "g3", "text": "嗯"}])
        # g1 和答过的 g2 不同行，仍要读法；g4 不点名。g7 是一道长划线：还是问题，但没有字可转写，不点名要读法
        # （2026-11-16「划线免交」；以前只靠 Windows 认出的字判，长线不送去认，一直漏着，2026-11-29 改成也按形状判）
        self.assertEqual(rep["notes"], [prompt.REPLY_MISSING_READS.format(ids="g1、g3、g6")])
        self.assertNotIn("只是红色记号", text)                                  # 这个对话上次已经见过 g7：不重复点
        rep = self.reply(sub2, [{"type": "read", "anchor": g, "text": "字"} for g in ("g1", "g3", "g6")])
        self.assertEqual(rep["notes"], [])
        with server_time(601):
            st, sc = self.j("POST", "/bridge/scan", {"sid": "B", "nb": "scratch"})
        self.assertEqual(st, 200, sc)
        got = self.labels(sc["text"])
        self.assertEqual({k: got.get(k) for k in want}, want, sc["text"])
        entry = self.app.load_submission(sc["id"])["pages"]["1"]                # 整本检测也一样：长划线免交读法
        self.assertIn("g7", entry["marks"])
        self.assertNotIn("g7", entry["reds"])

    def check_move_after_answer(self, scan):
        self.setUpGuard()
        ss = [word("a", 0, 100, 100), word("b", 4, 100, 150), word("black", 8, 500, 500, False)]

        def send(notes):
            if scan:
                self.put_page(0, ss, ai=notes)
                with server_time(61 if notes else 9):
                    status, sub = self.j("POST", "/bridge/scan", {"sid": "B", "nb": "scratch"})
                self.assertEqual(status, 200)
                return sub["id"], sub["text"]
            req, _, text = self.submit(ss, ai=notes, answered=("g1",) if notes else ())
            return req, text

        req, _ = send([])
        notes = [note_on(["a"], req)]
        self.assertEqual(self.labels(send(notes)[1])["g2"], "红笔（问题）")
        move(ss[-1], dx=12)
        self.assertEqual(self.labels(send(notes)[1])["g2"], "红笔（问题）")

    def test_send_unrelated_move_keeps_question(self):
        self.check_move_after_answer(False)

    def test_scan_unrelated_move_keeps_question(self):
        self.check_move_after_answer(True)

    def test_single_submission_line_after_pause(self):
        self.setUpGuard()
        ss = [glyph("a", T0, 100, 100), glyph("b", T0 + 41_000, 152, 100)]
        req, _, _ = self.submit(ss)
        _, _, text = self.submit(ss, ai=[note_on(["a"], req)], answered=("g1",))
        self.assertEqual(self.labels(text)["g2"], "红笔（问题）")

    def test_scan_answer_after_long_pause(self):
        self.setUpGuard()
        ss = [glyph("a", T0, 100, 100), glyph("b", T0 + 41_000, 260, 100), glyph("c", T0 + 82_000, 180, 100)]
        self.put_page(0, ss)

        def scan(sec):
            with server_time(sec):
                st, sc = self.j("POST", "/bridge/scan", {"sid": "B", "nb": "scratch"})
            self.assertEqual(st, 200, sc)
            return sc

        req = scan(82)["id"]
        entry = self.app.load_submission(req)["pages"]["1"]
        self.assertEqual(entry["gx"]["g3"]["ids"], ["c"])
        ss[2]["erasedAt"] = T0 + 83_000  # 原来连起 a、b 的中间字还在 gx，现在已经擦了
        layout = relations.page_layout(pages.compute_groups(ss), dict(pages.group_strokes(ss)))
        self.assertEqual([len(line["rows"]) for line in layout["lines"]], [1, 1])
        self.put_page(0, ss, ai=[note_on(["a"], req, t=90)])
        self.assertEqual(self.labels(scan(91)["text"])["g2"], "红笔（问题）")


if __name__ == "__main__":
    unittest.main()
