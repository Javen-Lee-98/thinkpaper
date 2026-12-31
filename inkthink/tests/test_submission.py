"""submission.py 的直接测试（2026-12-17 代码整理第一批，帮手 R）：不起服务、不建 App、不用 mock，喂普通数据就能算。

造笔迹的 glyph、word 抄自 tests/test_prep_golden.py（同 test_inksheet.glyph），不导入金样文件。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pages  # noqa: E402
import paragraphs  # noqa: E402
import relations  # noqa: E402
import server  # noqa: E402  只调模块函数 after_reco（第二批），不建 App
import submission  # noqa: E402

T0 = 1_765_000_000_000


def glyph(sid, t0, x, y, size, red=False):
    """一个「字」：一竖一横两笔，size 是它的高。"""
    ss = [{"id": sid + "a", "t0": t0, "w": 2.1, "pts": [[x, y, 0.5, 0], [x, y + size, 0.5, 60]]},
          {"id": sid + "b", "t0": t0 + 100, "w": 2.1,
           "pts": [[x - size / 3, y + size / 2, 0.5, 0], [x + size / 3, y + size / 2, 0.5, 60]]}]
    if red:
        for s in ss:
            s["c"] = "r"
    return ss


def word(sid, t0, x, y, size, n, red=False):
    """n 个字连着写的一行（一组），字间隔 300 毫秒。"""
    return [s for k in range(n) for s in glyph(f"{sid}{k}", t0 + 300 * k, x + size * 1.1 * k, y, size, red)]


def tablet_groups(strokes, in_sel=lambda g: True):
    """平板交来的分组：和服务一样分，带上各组的笔迹编号和圈没圈中。"""
    ids = {gid: [s["id"] for s in ss] for gid, ss in pages.group_strokes(strokes)}
    return [dict(g, inSel=in_sel(g), ids=ids.get(g["id"], [])) for g in pages.compute_groups(strokes)]


def three_groups():
    """草稿本一页：一行黑字（g1），下面左右两处红笔问题（g2、g3）。"""
    return (word("k", T0, 100, 100, 30, 4) + word("q", T0 + 60_000, 100, 300, 30, 3, red=True)
            + word("r", T0 + 90_000, 600, 300, 30, 2, red=True))


class ScopeTest(unittest.TestCase):
    def test_whole_page(self):
        sc = submission.scope({"nb": "scratch"}, False)
        self.assertIsNone(sc.raw_only)
        self.assertIsNone(sc.only)  # 值原样：没带 only 时是 None，不变成 False
        self.assertIs(sc.whole_page, True)
        self.assertIs(sc.snapshot, False)
        for g in ({"id": "g1", "inSel": False}, {"id": "g2"}):
            self.assertTrue(sc.sends(g))
            self.assertTrue(sc.labeled(g))

    def test_only(self):
        sc = submission.scope({"only": True}, False)
        self.assertIs(sc.raw_only, True)
        self.assertIs(sc.only, True)
        self.assertIs(sc.whole_page, False)
        self.assertTrue(sc.sends({"id": "g1", "inSel": True}))
        self.assertFalse(sc.sends({"id": "g2", "inSel": False}))
        self.assertFalse(sc.sends({"id": "g3"}))
        self.assertTrue(sc.labeled({"id": "g1", "inSel": True}))
        self.assertFalse(sc.labeled({"id": "g2", "inSel": False}))

    def test_snapshot_with_only_three_differ(self):
        """快照、请求里也带 only: true：原样的 only 是真，算范围的 only 是假，整页交也是假——三样各不一样。"""
        sc = submission.scope({"only": True}, True)
        self.assertIs(sc.raw_only, True)
        self.assertIs(sc.only, False)
        self.assertIs(sc.whole_page, False)
        out = {"id": "g2", "inSel": False}
        self.assertTrue(sc.sends(out))  # 算这次交的：快照算全部
        self.assertFalse(sc.labeled(out))  # 主图要标的：快照只标圈中的
        self.assertTrue(sc.labeled({"id": "g1", "inSel": True}))

    def test_snapshot_without_only(self):
        sc = submission.scope({}, True)
        self.assertIsNone(sc.raw_only)
        self.assertIsNone(sc.only)
        self.assertIs(sc.whole_page, False)

    def test_only_value_kept(self):
        """only 的值原样传下去（paragraphs.table、stitch.plan 等收的就是它），不包成 bool。"""
        self.assertEqual(submission.scope({"only": 1}, False).only, 1)
        self.assertEqual(submission.scope({"only": 0}, False).only, 0)
        self.assertIs(submission.scope({"only": 0}, False).whole_page, True)

    def test_frozen(self):
        sc = submission.scope({"only": True}, False)
        with self.assertRaises(AttributeError):
            sc.only = False


class KeptMissingTest(unittest.TestCase):
    def setUp(self):
        self.groups = tablet_groups(three_groups(), in_sel=lambda g: g["id"] == "g2")

    def test_only_keeps_circled(self):
        sc = submission.scope({"only": True}, False)
        got = submission.kept_missing(["g1", "g2", "g3", "gx", "g99", 7, None], self.groups, sc)
        self.assertEqual(got, ["g2"])

    def test_whole_page_keeps_all_known(self):
        sc = submission.scope({}, False)
        self.assertEqual(submission.kept_missing(["g3", "g1", "gx", "g99"], self.groups, sc), ["g1", "g3"])

    def test_snapshot_does_not_filter_by_circle(self):
        sc = submission.scope({"only": True}, True)
        self.assertEqual(submission.kept_missing(["g1", "g2", "g3"], self.groups, sc), ["g1", "g2", "g3"])

    def test_not_a_list_or_erased(self):
        sc = submission.scope({}, False)
        self.assertEqual(submission.kept_missing("g1", self.groups, sc), [])
        self.groups[0]["erased"] = self.groups[0]["n"]  # 整组擦光的不算没标上
        self.assertEqual(submission.kept_missing(["g1", "g2"], self.groups, sc), ["g2"])


class AsideAndRecoTest(unittest.TestCase):
    def groups(self):
        """g1 黑字没圈、g2 红笔圈中、g3 红笔没圈、g4 红笔没圈但答过、g5 红笔没圈但是单独的记号。"""
        return [{"id": "g1", "inSel": False}, {"id": "g2", "red": True, "inSel": True},
                {"id": "g3", "red": True, "inSel": False}, {"id": "g4", "red": True, "inSel": False, "answered": True},
                {"id": "g5", "red": True, "inSel": False, "lone_mark": True}]

    def test_only_marks_uncircled_asking_red(self):
        groups = self.groups()
        submission.mark_aside(groups, submission.scope({"only": True}, False))
        self.assertEqual([g["id"] for g in groups if g.get("aside")], ["g3"])
        self.assertEqual(list(groups[2]), ["id", "red", "inSel", "aside"])  # 键加在最后
        self.assertEqual(groups[0], {"id": "g1", "inSel": False})  # 别的组一个键都没加

    def test_whole_page_and_snapshot_mark_nothing(self):
        for sc in (submission.scope({}, False), submission.scope({"only": True}, True)):
            groups = self.groups()
            submission.mark_aside(groups, sc)
            self.assertEqual(groups, self.groups())

    def test_reco_wanted(self):
        """认字挑组：圈中的或还要回答的红笔；标了 aside 以后那组不再要（asking 现算）。"""
        groups = self.groups()
        self.assertEqual([g["id"] for g in groups if submission.reco_wanted(g)], ["g2", "g3"])
        submission.mark_aside(groups, submission.scope({"only": True}, False))
        self.assertEqual([g["id"] for g in groups if submission.reco_wanted(g)], ["g2"])

    def test_reco_wanted_scan_shape(self):
        """整本交的组（new_groups 出的）：inSel 是「新写或擦改的」，每组都有这个键。"""
        groups = [{"id": "g1", "red": False, "inSel": True}, {"id": "g2", "red": True, "inSel": False},
                  {"id": "g3", "red": True, "inSel": False, "answered": True}, {"id": "g4", "red": False, "inSel": False}]
        self.assertEqual([g["id"] for g in groups if submission.reco_wanted(g)], ["g1", "g2"])


class MatchVersionsTest(unittest.TestCase):
    def setUp(self):
        self.strokes = three_groups()
        self.page = {"v": 1, "strokes": self.strokes, "ai": [], "reads": []}
        self.groups = tablet_groups(self.strokes)
        self.mine = pages.sent_groups(self.groups, self.page)

    def test_page_with_reads(self):
        """页上有读法：平板带来的和服务算的对不上的组从 matched 里去掉；version 键弹出再写回（挪到最后）。"""
        self.page["reads"] = [{"ids": ["x"], "text": "x"}]
        good = paragraphs.version(self.mine["g1"])
        self.groups[0]["version"] = good
        self.groups[1]["version"] = ["不对"]
        self.groups.append({"id": "g9", "version": ["别处的"]})  # 不在 mine 里、带了 version
        matched = submission.match_versions(self.groups, self.page, self.mine, {}, False)
        self.assertIsNot(matched, self.mine)
        self.assertEqual(sorted(matched), ["g1", "g3"])
        self.assertEqual(sorted(self.mine), ["g1", "g2", "g3"])  # 传进来的 mine 不动
        self.assertEqual(self.groups[0]["version"], good)
        self.assertEqual(self.groups[1]["version"], ["不对"])
        self.assertEqual(self.groups[2]["version"], paragraphs.version(self.mine["g3"]))  # 没带的按服务算的补上
        self.assertEqual(list(self.groups[0])[-1], "version")
        self.assertEqual(self.groups[3]["version"], ["别处的"])

    def test_saved_versions_win(self):
        """给了存好的版本（tablet_match 交回的）就用它，不现算。"""
        self.page["reads"] = [{"ids": ["x"], "text": "x"}]
        matched = submission.match_versions(self.groups, self.page, self.mine, {"g2": ["存的"]}, False)
        self.assertEqual(self.groups[1]["version"], ["存的"])
        self.assertEqual(sorted(matched), ["g1", "g2", "g3"])

    def test_no_reads_or_snapshot_keeps_tablet_version(self):
        for snapshot, reads in ((False, None), (True, [{"ids": ["x"]}])):
            groups = tablet_groups(self.strokes)
            groups[1]["version"] = ["平板的"]
            page = dict(self.page, reads=reads or [])
            matched = submission.match_versions(groups, page, self.mine, {}, snapshot)
            self.assertEqual(groups[1]["version"], ["平板的"])
            self.assertEqual(sorted(matched), ["g1", "g2", "g3"])  # 不对版本，都算对得上


def ids_of(strokes, gid):
    return [s["id"] for g, ss in pages.group_strokes(strokes) if g == gid for s in ss]


def pbox_page():
    """草稿本一页（同金样 pbox_page）：g1 写「F=ma」、g2 写「牛顿定律」，各有一条更正过的读法（P1、P2），g3 右下远处的红笔。"""
    strokes = (word("a", T0, 100, 100, 30, 4) + word("b", T0 + 30_000, 100, 250, 30, 3)
               + word("r", T0 + 90_000, 650, 420, 30, 2, red=True))

    def read(gid, rid, text, guess, pid):
        ids = ids_of(strokes, gid)
        return {"ids": ids, "text": text, "t": T0 + 100_000, "pid": pid,
                "fix": {"id": rid, "guess": guess, "live": ids, "at": T0 + 100_000}}
    return {"v": 1, "strokes": strokes, "ai": [], "reads": [read("g1", "f1", "F=ma", "F=mn", "P1"),
                                                             read("g2", "f2", "牛顿定律", "牛领定律", "P2")]}


def blank_page():
    """空白本子大画布（同金样 stitch_strokes 的前半）：六个红笔单字 g1–g6 横着散开、g7 黑字、g8 黑字（远处）。"""
    strokes = [s for i in range(6) for s in glyph(f"s{i}", T0 + 1000 * i, 100 + 720 * i, 300, 32, red=True)]
    strokes += word("b", T0 + 30_000, 400, 120, 32, 3) + word("c", T0 + 40_000, 3300, 520, 32, 3)
    return {"v": 1, "strokes": strokes, "ai": [], "reads": []}


PBOX_CROP = dict(x0=0, y0=0, x1=1000, y1=700, scale=1, w=1000, h=700)
BLANK_CROP = dict(x0=0, y0=0, x1=4000, y1=640, scale=.3, w=1200, h=192)


def before(page, req, snapshot, in_sel, crop, blank, since=0, first=True, verdicts=()):
    """照 save_submission 那样备好输入，调 plan_before；交回 (组, 结果)。"""
    groups = tablet_groups(page["strokes"], in_sel=lambda g: g["id"] in in_sel)
    mine = pages.sent_groups(groups, page)
    sc = submission.scope(req, snapshot)
    layout = None if snapshot else relations.page_layout(groups, mine)
    return groups, submission.plan_before(page, groups, mine, mine.copy(), crop, sc, since, first, blank, list(verdicts),
                                          None, layout)


class PlanBeforeTest(unittest.TestCase):
    def test_pbox_whole_page(self):
        _, b = before(pbox_page(), {}, False, ("g2",), PBOX_CROP, False)
        self.assertEqual([(r["group"], r["pid"], r["keep"]) for r in b.rows], [("g1", "P1", True), ("g2", "P2", False)])
        self.assertEqual(b.omit, {"g2"})
        self.assertEqual({k: v["id"] for k, v in b.frames.items()}, {"g1": "P1", "g2": "P2"})
        self.assertIsNone(b.plan)
        self.assertIs(b.by_window, False)
        self.assertIsNone(b.plan_since)

    def test_pbox_only(self):
        """套索圈 g2：段落表按 only 算，P2 也留着，没有不留的组。"""
        _, b = before(pbox_page(), {"only": True}, False, ("g2",), PBOX_CROP, False)
        self.assertEqual([(r["group"], r["pid"], r["keep"]) for r in b.rows], [("g1", "P1", True), ("g2", "P2", True)])
        self.assertEqual(b.omit, set())

    def test_snapshot_has_no_rows(self):
        _, b = before(pbox_page(), {"only": True}, True, ("g2",), PBOX_CROP, False)
        self.assertEqual((b.rows, b.omit, b.frames, b.plan), ([], set(), {}, None))

    def test_blank_whole_page_goes_by_window(self):
        groups, b = before(blank_page(), {}, False, ("g1", "g7"), BLANK_CROP, True)
        self.assertEqual(b.rows, [])
        self.assertIsNotNone(b.plan)
        self.assertEqual(b.plan["sheet"], ["g1", "g2", "g3"])
        self.assertIs(b.by_window, True)
        self.assertEqual(len(groups), 8)

    def test_blank_only_and_snapshot_not_by_window(self):
        _, b = before(blank_page(), {"only": True}, False, ("g1", "g7"), BLANK_CROP, True, since=T0 + 35_000, first=False)
        self.assertIsNotNone(b.plan)
        self.assertIs(b.by_window, False)
        self.assertEqual(b.plan_since, T0 + 35_000)  # 这个对话看过这页：拼接按看过以后算新写的
        self.assertEqual(b.plan["sheet"], [])
        _, b = before(blank_page(), {"only": True}, True, ("g1", "g7"), BLANK_CROP, True)
        self.assertIsNotNone(b.plan)
        self.assertIs(b.by_window, False)


VERDICTS = [{"id": "s1", "bbox": [110, 150, 700, 178], "ref": "x1", "verdict": "yes"},
            {"id": "s2", "bbox": [110, 216, 760, 244], "ref": "x2", "verdict": "no"},
            {"id": "s3", "ref": "x3", "verdict": "yes"}]  # 没有 bbox 的不标


class MainLabelsTest(unittest.TestCase):
    def doc_groups(self):
        """文档页上的三组：g1 黑字、g2 红笔（圈中）、g3 黑字。"""
        return [{"id": "g1", "inSel": False}, {"id": "g2", "red": True, "inSel": True}, {"id": "g3", "inSel": False}]

    def ids(self, labels):
        return [x["id"] for x in labels]

    def test_unlabeled_whole_page(self):
        groups = self.doc_groups()
        draw, labels = submission.main_labels(groups, {}, VERDICTS, submission.scope({}, False), True, None)
        self.assertIs(draw, True)
        self.assertEqual(self.ids(labels), ["g1", "g2", "g3", "s1", "s2"])  # s 号只在整页交
        self.assertIs(labels[0], groups[0])  # 组字典本身，不是拷贝

    def test_unlabeled_only(self):
        draw, labels = submission.main_labels(self.doc_groups(), {}, VERDICTS, submission.scope({"only": True}, False), True,
                                              None)
        self.assertIs(draw, True)
        self.assertEqual(self.ids(labels), ["g2"])

    def test_unlabeled_snapshot_only_circled_no_s(self):
        draw, labels = submission.main_labels(self.doc_groups(), {}, VERDICTS, submission.scope({}, True), True, None)
        self.assertEqual(self.ids(labels), ["g2"])

    def test_pbox_frames(self):
        """有 P 框：带框的组不标 g 号、标 P 号；套索时没圈中的组不标，但 P 号照标。"""
        frames = {"g1": {"id": "P1", "bbox": [88, 98, 211, 132]}, "g3": {"id": "P2", "bbox": [88, 248, 178, 282]}}
        draw, labels = submission.main_labels(self.doc_groups(), frames, [], submission.scope({}, False), False, None)
        self.assertIs(draw, True)
        self.assertEqual(self.ids(labels), ["g2", "P1", "P2"])
        _, labels = submission.main_labels(self.doc_groups(), frames, VERDICTS, submission.scope({"only": True}, False),
                                           False, None)
        self.assertEqual(self.ids(labels), ["g2", "P1", "P2"])

    def test_plan_or_nothing_to_draw(self):
        sc = submission.scope({}, False)
        self.assertEqual(submission.main_labels(self.doc_groups(), {}, VERDICTS, sc, True, {"sheet": []}), (False, []))
        self.assertEqual(submission.main_labels(self.doc_groups(), {}, VERDICTS, sc, False, None), (False, []))


class SheetPickTest(unittest.TestCase):
    def setUp(self):
        self.page = {"v": 1, "strokes": three_groups(), "ai": [], "reads": []}

    def scan_groups(self, t_seen):
        """整本交那样的组（同 App.new_groups）：inSel 是起算时刻以后新写或擦改的。"""
        groups = pages.compute_groups(pages.ink(self.page))
        for g in groups:
            g["inSel"] = g["t1"] > t_seen or (g.get("erasedAt") or 0) > t_seen
        return groups

    def test_scan_shape_new_written(self):
        """起算时刻在 g2 之后：g1 旧黑字不进，g2 旧红笔还要答、g3 新写的红笔进；答过的 g2 就不进了。"""
        groups = self.scan_groups(T0 + 70_000)
        self.assertEqual([(g["id"], g["inSel"]) for g in groups], [("g1", False), ("g2", False), ("g3", True)])
        mine = pages.sent_groups(groups, self.page)
        picked, options = submission.sheet_pick(groups, self.page, mine, set(), None)
        self.assertEqual([gid for gid, _ in picked], ["g3", "g2"])
        self.assertEqual(options, {})
        self.assertEqual([g["id"] for g in groups if submission.reco_wanted(g)], ["g2", "g3"])
        groups[1]["answered"] = True  # asking 现算：答过以后不再挑
        self.assertEqual([gid for gid, _ in submission.sheet_pick(groups, self.page, mine, set(), None)[0]], ["g3"])

    def test_omit_and_plan_sheet(self):
        groups = self.scan_groups(T0 + 70_000)
        mine = pages.sent_groups(groups, self.page)
        picked, options = submission.sheet_pick(groups, self.page, mine, {"g3"}, {"sheet": ["g2", "g9"]})
        self.assertEqual([gid for gid, _ in picked], ["g2"])
        self.assertEqual(options, {"sheet_ids": {"g2", "g9"}})

    def test_single_page_circled(self):
        """单页交：平板圈中的 g1 黑字也进，带着它自己的笔。"""
        groups = tablet_groups(self.page["strokes"], in_sel=lambda g: g["id"] == "g1")
        mine = pages.sent_groups(groups, self.page)
        picked, _ = submission.sheet_pick(groups, self.page, mine, set(), None)
        self.assertEqual([gid for gid, _ in picked], ["g3", "g2", "g1"])
        self.assertEqual(len(dict(picked)["g1"]), 8)


class WindowClickTest(unittest.TestCase):
    CROP = dict(x0=0, y0=0, x1=4000, y1=640, scale=.3)
    VIEW = {"clip": [0, 60, 1100, 420], "s": 1}

    def test_whole_page_gives_window(self):
        click = submission.window_click(self.VIEW, self.CROP, submission.scope({}, False))
        self.assertEqual(click["file"], "window.png")
        self.assertEqual(click["regions"], [])

    def test_only_or_snapshot_gives_none(self):
        self.assertIsNone(submission.window_click(self.VIEW, self.CROP, submission.scope({"only": True}, False)))
        self.assertIsNone(submission.window_click(self.VIEW, self.CROP, submission.scope({}, True)))

    def test_no_viewport_or_partial_crop(self):
        sc = submission.scope({}, False)
        self.assertIsNone(submission.window_click(None, self.CROP, sc))
        self.assertIsNone(submission.window_click(self.VIEW, dict(x0=0, y0=0, x1=4000), sc))


def pen(a, b, sid, t, red=False):
    """一道直线（从 a 到 b）。"""
    s = {"id": sid, "t0": t, "w": 2.1, "pts": [[a[0], a[1], .5, 0], [b[0], b[1], .5, 60]]}
    if red:
        s["c"] = "r"
    return s


def fraction(x, y, t):
    """一个分式：分子、分数线、分母三笔（分数线从 x 到 x+100，在 y 那一行）。"""
    return [pen((x + 50, y - 24), (x + 52, y - 8), "num", t), pen((x, y), (x + 100, y), "bar", t + 100),
            pen((x + 50, y + 8), (x + 52, y + 24), "den", t + 200)]


def after_page():
    """草稿本一页：g1 两行黑字（已有读法）、g2 一行黑字、g3 一个分式（黑）、g4 单独一个红勾、g5 一行红笔问题。"""
    strokes = (word("a", T0, 100, 100, 30, 4) + word("c", T0 + 2000, 100, 140, 30, 4)
               + word("b", T0 + 10_000, 100, 400, 30, 3) + fraction(600, 100, T0 + 20_000)
               + [pen((900, 600), (912, 615), "tick", T0 + 30_000, red=True)]
               + word("q", T0 + 40_000, 100, 700, 30, 3, red=True))
    return {"strokes": strokes}


class AfterRecoTest(unittest.TestCase):
    """server.after_reco：认完字以后的单独红色记号、还没读法的组、行数和分式（2026-12-17 代码整理第二批）。"""

    def run_after(self, req, snapshot, in_sel=lambda g: True):
        page = after_page()
        groups = tablet_groups(page["strokes"], in_sel)
        self.assertEqual([(g["id"], bool(g.get("red"))) for g in groups],
                         [("g1", False), ("g2", False), ("g3", False), ("g4", True), ("g5", True)])
        for gid, text in (("g2", "字字字"), ("g4", "v"), ("g5", "为什么")):  # 本机认的字（g1、g3 没认）
            next(g for g in groups if g["id"] == gid)["reco"] = [text]
        mine = pages.sent_groups(groups, page)
        picked = {k: mine[k] for k in ("g1", "g2", "g3")}  # 挑进字帖的组
        out = server.after_reco(groups, [{"group": "g1"}], mine, submission.scope(req, snapshot), picked, {"g1", "g3"})
        return out, {g["id"]: g for g in groups}

    def assert_marks_and_lines(self, by):
        self.assertIs(by["g4"]["lone_mark"], True)  # 单独的红勾
        self.assertFalse(any("lone_mark" in g for k, g in by.items() if k != "g4"))
        self.assertEqual(by["g1"]["lines"], 2)  # 上了字帖、两行
        self.assertNotIn("reco_fraction", by["g1"])
        self.assertIs(by["g3"]["reco_fraction"], True)  # 上了字帖、有分式、一行
        self.assertNotIn("lines", by["g3"])
        for k in ("g2", "g4", "g5"):  # g2 挑了没上字帖；g4、g5 认过字但不在字帖里（笔是空的）
            self.assertFalse({"lines", "reco_fraction"} & set(by[k]), k)
        self.assertEqual(list(by["g1"])[-1], "lines")  # 加在组的最后
        self.assertEqual(list(by["g4"])[-1], "lone_mark")

    def test_whole_page(self):
        out, by = self.run_after({}, False)
        self.assertEqual(out.lone_marks, ["g4"])
        # 黑字、没读法的：g1 有读法不列，红笔不列；新写的在前
        self.assertEqual((out.unread, out.more), (["g3", "g2"], 0))
        self.assert_marks_and_lines(by)

    def test_only_counts_circled(self):
        out, by = self.run_after({"only": True}, False, in_sel=lambda g: g["id"] in ("g1", "g2", "g4"))
        self.assertEqual(out.lone_marks, ["g4"])
        self.assertEqual((out.unread, out.more), (["g2"], 0))  # g3 没圈中
        self.assert_marks_and_lines(by)

    def test_snapshot_has_no_unread(self):
        out, by = self.run_after({"only": True}, True, in_sel=lambda g: g["id"] == "g2")
        self.assertEqual(out.lone_marks, ["g4"])
        self.assertEqual((out.unread, out.more), ([], 0))
        self.assert_marks_and_lines(by)

    def test_mark_like_black_and_erased_not_unread(self):
        page = after_page()
        groups = tablet_groups(page["strokes"])
        mine = pages.sent_groups(groups, page)
        groups[1]["erased"] = groups[1]["n"]  # g2 整组擦光
        groups[2]["reco"] = ["—"]  # g3（三笔）认成一道线：只是记号
        out = server.after_reco(groups, [], mine, submission.scope({}, False), {}, set())
        self.assertEqual((out.unread, out.more), (["g1"], 0))  # 没有段落表：g1 也列
        self.assertEqual(out.lone_marks, [])  # g4 这次没认过字：一笔斜的分不出是勾还是线，不算记号（red_runs 的规矩）
        self.assertFalse(any({"lines", "reco_fraction"} & set(g) for g in groups))  # 没有挑进字帖的笔


class AttachLinesTest(unittest.TestCase):
    """submission.attach_lines（原 App.attach_lines）：上字帖的组标行数，上字帖的、连读到的、认过字的组查分式。"""

    def setUp(self):
        page = after_page()
        self.groups = [{"id": g["id"]} for g in tablet_groups(page["strokes"])]
        self.mine = pages.sent_groups(tablet_groups(page["strokes"]), page)

    def test_shown_none_counts_every_group(self):
        submission.attach_lines(self.groups, self.mine)
        self.assertEqual(self.groups, [{"id": "g1", "lines": 2}, {"id": "g2"}, {"id": "g3", "reco_fraction": True},
                                       {"id": "g4"}, {"id": "g5"}])

    def test_not_shown_only_fraction_for_joined_or_recognized(self):
        groups = self.groups
        groups[4]["reco_join"] = {"with": ["g3"], "text": ["连"]}  # g5 和 g3 连起来认过
        submission.attach_lines(groups, self.mine, shown=set())
        self.assertIs(groups[2]["reco_fraction"], True)
        self.assertNotIn("lines", groups[0])  # 没上字帖：不标行数
        groups = [{"id": "g1", "reco": ["甲"]}, {"id": "g3"}]
        submission.attach_lines(groups, self.mine, shown=set())
        self.assertEqual(groups, [{"id": "g1", "reco": ["甲"]}, {"id": "g3"}])  # g3 没连读、没认过：不查
        groups = [{"id": "g3", "reco": ["½"]}]  # g3（分式）认过字、没上字帖、没连读：照样查分式（独立审查 V2：原来这一条没钉住）
        submission.attach_lines(groups, self.mine, shown=set())
        self.assertEqual(groups, [{"id": "g3", "reco": ["½"], "reco_fraction": True}])

    def test_fraction_before_lines(self):
        ss = fraction(100, 100, T0) + glyph("next", T0 + 500, 150, 156, 20)  # 分式下面一行一个字（同 test_line_reads）
        g = {"id": "gx"}
        submission.attach_lines([g], {"gx": ss}, shown={"gx"})
        self.assertEqual(list(g.items()), [("id", "gx"), ("reco_fraction", True), ("lines", 2)])

    def test_missing_strokes(self):
        g = {"id": "g9", "reco": ["字"]}
        submission.attach_lines([g], {}, shown={"g9"})
        self.assertEqual(g, {"id": "g9", "reco": ["字"]})


if __name__ == "__main__":
    unittest.main()
