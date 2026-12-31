"""拼接时按写字窗口挑读图（stitch.w_tiles）、读图不标号、另画定位图（stitch.render、locator）：照黑字那批实验的 W 搬来的规则。"""
import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_inksheet import glyph  # noqa: E402
from test_zoom_block import group  # noqa: E402

import locator  # noqa: E402
import pages  # noqa: E402
import stitch  # noqa: E402
from PIL import Image, ImageChops, ImageFont  # noqa: E402

CROP = dict(x0=0, y0=0, scale=.25)


def page_of(rows):
    groups = [group(i, ss) for i, ss in enumerate(rows, 1)]
    page = dict(strokes=sum(rows, []))
    return page, groups, pages.sent_groups(groups, page)


def written(sid, t0, x, y, clip, s, size=30, red=False):
    """一个字，两笔都带书写窗口 vw（写它时屏幕上的范围 clip、倍数 s）。"""
    ss = glyph(sid, t0, x, y, size, red)
    for st in ss:
        st["vw"] = dict(clip=list(clip), s=s)
    return ss


def w_plan(rows, since=0, unread=(), omit=frozenset(), click=None):
    """plan 原样算一遍（base），再在它的深拷贝上换读图。"""
    page, groups, mine = page_of(rows)
    base = stitch.plan(page, groups, mine, CROP, since, False, (), click, omit)
    p = stitch.w_tiles(copy.deepcopy(base), page, groups, mine, since, omit, set(unread))
    return base, p, page, groups, mine


def cap_of(base, page, groups, mine):
    split = copy.deepcopy(base)
    stitch.split_dense(split, page, groups, mine)
    return sum(t["file"] != "window.png" for t in split["tiles"])


def reads(p):
    return [t for t in p["tiles"] if t["file"] != "window.png"]


def box_of(mine, k):
    return stitch.bounds(pages.stroke_box(s) for s in mine[k])


class PickTest(unittest.TestCase):
    def test_windows_merge_by_keyframe_not_relay(self):
        # 三个视图：A、B 交叠多，B、C 交叠多，A、C 不交叠；B 先写。按关键帧（B）并：A 并进来，C 并进来就超过 B 的 1.5 倍，另起一个窗口
        # （接力并的话 C 会借着 B 也并进来）
        b, a, c = [1000, 1000, 2000, 2000], [650, 1000, 1650, 2000], [1700, 1350, 2000, 2350]
        self.assertGreater(stitch.area(stitch.inter(a, b)), .6 * stitch.area(a))
        self.assertGreater(stitch.area(stitch.inter(b, c)), .6 * stitch.area(c))
        self.assertEqual(stitch.area(stitch.inter(a, c)), 0)
        rows = [written("b", 1000, 1500, 1500, b, 2), written("a", 2000, 800, 1500, a, 2),
                written("c", 3000, 1850, 2200, c, 2)]
        page, groups, mine = page_of(rows)
        wins, s_by, home = stitch.writing_windows(page, mine)
        self.assertEqual(home, {"g1": 0, "g2": 0, "g3": 1})
        self.assertEqual([w["clip"] for w in wins], [[650, 1000, 2000, 2000], c])
        self.assertEqual([w["seed"] for w in wins], [b, c])

    def test_scale_is_median_of_strokes_without_floor(self):
        clip = [0, 0, 600, 400]
        rows = [written("p", 1000, 100, 100, clip, 2), written("q", 2000, 250, 100, clip, 2.2),
                written("r", 3000, 400, 100, clip, 2.4), written("far", 4000, 3050, 2020, [3000, 2000, 3100, 2080], .2)]
        base, p, page, groups, mine = w_plan(rows)
        self.assertEqual(cap_of(base, page, groups, mine), 2)
        self.assertEqual([(t["written"], t["scale"], t["kind"]) for t in reads(p)],
                         [(["g1", "g2", "g3"], 2.2, "window"), (["g4"], .2, "window")])
        # 旧的写字窗口图取最小的倍数
        self.assertEqual(base["tiles"][0]["scale"], 2)

    def test_tile_count_capped_by_split_plan(self):
        rows = [written(str(i), 1000 * (i + 1), 300 + 700 * i, 300 + 400 * (i % 2),
                        [200 + 700 * i, 200 + 400 * (i % 2), 500 + 700 * i, 400 + 400 * (i % 2)], 2) for i in range(6)]
        base, p, page, groups, mine = w_plan(rows)
        self.assertEqual(len(stitch.writing_windows(page, mine)[0]), 6)
        self.assertEqual(cap_of(base, page, groups, mine), 4)
        self.assertEqual(len(reads(p)), 4)
        self.assertEqual([t["file"] for t in p["tiles"]], [f"local-{i}.png" for i in range(1, 5)])

    def test_groups_without_window_fall_back_to_split_blocks(self):
        rows = [written("w", 2000, 300, 300, [100, 100, 700, 500], 2), glyph("n", 3000, 2500, 1500, 30)]
        base, p, page, groups, mine = w_plan(rows)
        split = copy.deepcopy(base)
        stitch.split_dense(split, page, groups, mine)
        win, blk = reads(p)
        self.assertEqual((win["kind"], win["written"]), ("window", ["g1"]))
        self.assertEqual(blk["kind"], "block")
        self.assertNotIn("written", blk)
        self.assertIn("g2", blk["groups"])
        same = [t for t in split["tiles"] if t["clip"] == blk["clip"]]
        self.assertEqual(len(same), 1)
        self.assertEqual({k: v for k, v in same[0].items() if k != "file"},
                         {k: v for k, v in blk.items() if k not in ("file", "kind")})

    def test_unread_and_new_red_are_covered_after_new_black(self):
        # 没读法的旧黑字和新写的红笔也要盖；张数只有一张时先给新写的黑字
        rows = [written("old", 100, 300, 300, [100, 100, 700, 500], 2),
                written("new", 3000, 2300, 300, [2100, 100, 2700, 500], 2),
                written("red", 3000, 3300, 1500, [3100, 1300, 3700, 1700], 2, red=True)]
        base, p, page, groups, mine = w_plan(rows, since=1000, unread={"g1"})
        cap = cap_of(base, page, groups, mine)
        got = [t["written"] for t in reads(p)]
        self.assertEqual(got, [["g2"], ["g1"], ["g3"]][:cap])
        self.assertEqual(got[0], ["g2"])

    def test_tile_lists_only_whole_groups(self):
        clip = [0, 0, 600, 400]
        rows = [written("in", 2000, 300, 200, clip, 2), glyph("edge", 100, 600, 200, 30)]
        base, p, page, groups, mine = w_plan(rows, since=1000)
        tile, = reads(p)
        self.assertIn("g2", base["tiles"][0]["groups"])  # 碰到框边的组旧的局部图也列
        self.assertEqual(tile["groups"], ["g1"])
        self.assertEqual(tile["clip"], clip)

    def test_window_png_kept_not_counted_and_takes_nothing(self):
        click = stitch.click_window(dict(clip=[0, 0, 900, 600], s=2), [0, 0, 4400, 3000])
        rows = [written("q1", 1000, 200, 200, [0, 0, 700, 500], 2), written("q2", 1100, 400, 200, [0, 0, 700, 500], 2)]
        rows += [written(str(i), 2000 + 1000 * i, 1500 + 700 * i, 1500, [1400 + 700 * i, 1400, 1700 + 700 * i, 1600], 2)
                 for i in range(4)]
        base, p, page, groups, mine = w_plan(rows, click=click)
        self.assertEqual(p["tiles"][0], base["tiles"][0])
        self.assertEqual(p["tiles"][0]["file"], "window.png")
        self.assertCountEqual(p["tiles"][0]["groups"], ["g1", "g2"])
        self.assertEqual(cap_of(base, page, groups, mine), 3)
        self.assertEqual(len(reads(p)), 3)
        # g1、g2 在 window.png 里，照样挑它们的写字窗口
        self.assertEqual(reads(p)[0]["written"], ["g1", "g2"])
        self.assertEqual(p["locator"], dict(file="locator.png", ranges=["local-1.png", "local-2.png", "local-3.png"]))

    def test_nothing_picked_keeps_the_plan_as_it_was(self):
        # 没有要盖的组（只有旧的红笔问题）：一张读图都没挑到，plan 一个键都不改（旧的带号局部图照留、没有 locator），
        # render 照旧画（12-17 带队定，暂定；以前这里只留 window.png）
        click = stitch.click_window(dict(clip=[0, 0, 900, 600], s=2), [0, 0, 4400, 3000])
        rows = [written("q", 100, 2300, 300, [2100, 100, 2700, 500], 2, red=True), glyph("old", 50, 300, 300, 30)]
        base, p, page, groups, mine = w_plan(rows, since=10 ** 9, click=click)
        self.assertTrue(reads(base))  # 旧的红笔问题，plan 照旧给局部图
        self.assertEqual(p, base)
        self.assertNotIn("locator", p)
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            Image.new("RGB", (1100, 750), "white").save(d / "crop.jpg")
            stitch.render(p, d, CROP, page, groups, mine, 1414, None, [])
            self.assertEqual(sorted(f.name for f in d.iterdir()), ["crop.jpg", "local-1.png", "overview.png", "window.png"])


def containers(x, out=None):
    """x 里面（连 x 本身）所有的 dict、list 的 id。"""
    out = set() if out is None else out
    if isinstance(x, (dict, list)):
        out.add(id(x))
        for v in (x.values() if isinstance(x, dict) else x):
            containers(v, out)
    return out


class NewPlanTest(unittest.TestCase):
    """w_tiles 不改传进去的 plan（2026-12-17 代码整理第二批）：挑到读图时交回一份新的，没挑到时交回传进去的那个。"""

    def call(self, rows, since=0, click=None):
        page, groups, mine = page_of(rows)
        base = stitch.plan(page, groups, mine, CROP, since, False, (), click, frozenset())
        before = copy.deepcopy(base)
        p = stitch.w_tiles(base, page, groups, mine, since, frozenset(), set())
        self.assertEqual(base, before)  # 传进去的一项都没改
        self.assertEqual(list(base), list(before))
        self.assertEqual([list(t) for t in base["tiles"]], [list(t) for t in before["tiles"]])
        return base, p, page, groups, mine

    def assert_new_plan(self, base, p):
        self.assertIsNot(p, base)
        # 键的先后和以前原地改出来的一样：tiles 留在原位，locator 加在最后
        self.assertEqual(list(p), [k for k in base if k != "locator"] + ["locator"])
        self.assertEqual({k: v for k, v in p.items() if k not in ("tiles", "locator")},
                         {k: v for k, v in base.items() if k != "tiles"})
        self.assertFalse(containers(p) & containers(base))  # 没有一个 dict、list 和传进去的共用

    def test_picked_with_window_png(self):
        click = stitch.click_window(dict(clip=[0, 0, 900, 600], s=2), [0, 0, 4400, 3000])
        rows = [written("q1", 1000, 200, 200, [0, 0, 700, 500], 2), written("q2", 1100, 400, 200, [0, 0, 700, 500], 2)]
        rows += [written(str(i), 2000 + 1000 * i, 1500 + 700 * i, 1500, [1400 + 700 * i, 1400, 1700 + 700 * i, 1600], 2)
                 for i in range(4)]
        base, p, page, groups, mine = self.call(rows, click=click)
        self.assert_new_plan(base, p)
        self.assertEqual(p["tiles"][0], base["tiles"][0])  # window.png 那张照留（是拷贝）
        self.assertEqual(list(p["tiles"][0]), list(base["tiles"][0]))
        self.assertEqual([(t["file"], t.get("kind"), t.get("written")) for t in p["tiles"]],
                         [("window.png", None, None), ("local-1.png", "window", ["g1", "g2"]),
                          ("local-2.png", "window", ["g3"]), ("local-3.png", "window", ["g4"])])
        self.assertEqual(list(p["tiles"][1]), ["regions", "clip", "scale", "written", "groups", "file", "kind"])
        self.assertEqual(p["locator"], dict(file="locator.png", ranges=["local-1.png", "local-2.png", "local-3.png"]))
        # 在交回的 plan 上画图（render 原地往里补东西）也不牵动传进去的
        before = copy.deepcopy(base)
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            Image.new("RGB", (1100, 750), "white").save(d / "crop.jpg")
            p = stitch.render(p, d, CROP, page, groups, mine, 1414, None, [])
        self.assertIn("clip", p["locator"])
        self.assertEqual(base, before)

    def test_picked_with_fallback_block(self):
        rows = [written("w", 2000, 300, 300, [100, 100, 700, 500], 2), glyph("n", 3000, 2500, 1500, 30)]
        base, p, page, groups, mine = self.call(rows)
        self.assert_new_plan(base, p)
        self.assertEqual([(t["file"], t["kind"]) for t in p["tiles"]], [("local-1.png", "window"), ("local-2.png", "block")])
        self.assertIn("g2", p["tiles"][1]["groups"])
        self.assertEqual(p["locator"], dict(file="locator.png", ranges=["local-1.png", "local-2.png"]))

    def test_nothing_picked_returns_the_same_object(self):
        click = stitch.click_window(dict(clip=[0, 0, 900, 600], s=2), [0, 0, 4400, 3000])
        rows = [written("q", 100, 2300, 300, [2100, 100, 2700, 500], 2, red=True), glyph("old", 50, 300, 300, 30)]
        base, p, page, groups, mine = self.call(rows, since=10 ** 9, click=click)
        self.assertIs(p, base)
        self.assertNotIn("locator", p)


class RenderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def render(self, name, p, page, groups, mine):
        d = self.tmp / name
        d.mkdir()
        Image.new("RGB", (1100, 750), "white").save(d / "crop.jpg")
        return d, stitch.render(p, d, CROP, page, groups, mine, 1414, None, [])

    def test_reads_have_no_labels_and_locator_labels_their_groups(self):
        click = stitch.click_window(dict(clip=[3200, 2000, 4100, 2600], s=2), [0, 0, 4400, 3000])
        # g1 是两张读图之间的旧字：定位图上也标，但号排在读图上的组后面
        rows = [glyph("mid", 40, 1500, 800, 30), written("w", 2000, 300, 300, [100, 100, 700, 500], 2),
                glyph("n", 3000, 2500, 1500, 30), glyph("nb", 50, 400, 320, 30), glyph("c", 60, 3500, 2300, 30)]
        base, p, page, groups, mine = w_plan(rows, since=1000, click=click)
        self.assertEqual([t["file"] for t in p["tiles"]], ["window.png", "local-1.png", "local-2.png"])
        self.assertEqual([t["kind"] for t in reads(p)], ["window", "block"])
        self.assertEqual([t["groups"] for t in reads(p)], [["g2", "g4"], ["g3"]])
        self.assertEqual(p["tiles"][0]["groups"], ["g5"])
        infos, order, draw = [], [], locator.draw_locator

        def spy(*a, **k):
            order.append(list(a[5]))
            infos.append(draw(*a, **k))
            return infos[-1]

        with patch.object(locator, "draw_locator", spy):
            bare, p = self.render("bare", p, page, groups, mine)
        labeled_plan = copy.deepcopy(p)
        del labeled_plan["locator"]
        labeled, _ = self.render("labeled", labeled_plan, page, groups, mine)
        self.assertFalse((labeled / "locator.png").exists())
        # 读图：照旧标号的那份多出号，不标号的这份没有；window.png 照旧标号，两份一样
        for t in p["tiles"]:
            with Image.open(bare / t["file"]) as x, Image.open(labeled / t["file"]) as y:
                diff = ImageChops.difference(x.convert("RGB"), y.convert("RGB")).getbbox()
            if t["file"] == "window.png":
                self.assertIsNone(diff)
            else:
                self.assertIsNotNone(diff, t["file"])
        # 定位图：记全、范围盖住各读图，读图上的组都标上了，号挨着自己那组
        loc = p["locator"]
        self.assertEqual(list(loc), ["file", "clip", "scale", "groups", "label_missing", "ranges"])
        self.assertEqual(loc["ranges"], ["local-1.png", "local-2.png"])
        self.assertEqual(loc["scale"], locator.fit_scale(loc["clip"], stitch.LOCATOR_MAX_EDGE))
        for t in reads(p):
            self.assertTrue(stitch.contains(loc["clip"], t["clip"]))
            self.assertTrue(set(t["groups"]) <= set(loc["groups"]))
            self.assertEqual(t["label_missing"], [])
        info, = infos
        self.assertEqual(order, [["g2", "g3", "g4", "g1"]])
        self.assertEqual(loc["groups"], ["g1", "g2", "g3", "g4"])
        self.assertEqual(sorted(info["labeled"]) + info["missing"], sorted(loc["groups"]))
        self.assertEqual(loc["label_missing"], info["missing"])
        frames = {k: locator.to_px(box_of(mine, k), loc["clip"], loc["scale"]) for k in loc["groups"]}
        with Image.open(bare / "locator.png") as im:
            self.assertEqual(list(im.size), info["size"])
            for gid, (x0, y0, x1, y1) in info["pills"].items():
                self.assertEqual(im.convert("RGB").getpixel((x0 + 3, (y0 + y1) // 2)), locator.PURPLE)
                near = min(frames, key=lambda k: pages.box_dist(frames[k], [x0, y0, x1, y1]))
                self.assertEqual(near, gid)
                self.assertLess(pages.box_dist(frames[gid], [x0, y0, x1, y1]), 3 * (x1 - x0))

    def test_locator_includes_groups_cut_by_a_read_edge(self):
        clip = [0, 0, 600, 400]
        rows = [written("in", 2000, 300, 200, clip, 2), glyph("edge", 100, 600, 200, 30)]
        base, p, page, groups, mine = w_plan(rows, since=1000)
        _, p = self.render("w", p, page, groups, mine)
        loc = p["locator"]
        self.assertEqual(loc["groups"], ["g1", "g2"])
        self.assertTrue(stitch.contains(loc["clip"], box_of(mine, "g2")))
        self.assertGreater(loc["clip"][2], clip[2])

    def test_block_cut_from_writing_window_draws_all_ink_in_its_box(self):
        rows = [written("a", 2000, 300, 200, [100, 100, 700, 500], 2), glyph("b", 100, 360, 200, 30)]
        page, groups, mine = page_of(rows)
        base = stitch.plan(page, groups, mine, CROP, 1000)
        for ink, dark in (("all", True), ("own", False)):
            p = copy.deepcopy(base)
            p["tiles"] = [dict(regions=["R1"], clip=[250, 150, 420, 260], scale=2, groups=["g1"],
                               cut=dict(of="local-1.png", part=1, parts=2, ink=ink), file="local-1.png", kind="block")]
            p["locator"] = dict(file="locator.png", ranges=["local-1.png"])
            d, _ = self.render(ink, p, page, groups, mine)
            with Image.open(d / "local-1.png") as im:
                low, _ = im.convert("L").crop((214, 120, 226, 140)).getextrema()  # g2 那一竖：x 360、y 200–230
            self.assertEqual(low < 100, dark, ink)


class LocatorFontTest(unittest.TestCase):
    def test_falls_back_when_arial_bold_is_missing(self):
        real = ImageFont.truetype

        def no_arial(font, *a, **k):
            if font == "arialbd.ttf":
                raise OSError("cannot open resource")
            return real(font, *a, **k)

        rows = [glyph("a", 100, 200, 200, 30), glyph("b", 200, 500, 200, 30)]
        page, groups, mine = page_of(rows)
        boxes = {k: box_of(mine, k) for k in mine}
        pages.label_font()  # 它记住第一次取到的字体：先在不换字体时取一次，免得别的测试拿到退回的字体
        with tempfile.TemporaryDirectory() as tmp, patch.object(ImageFont, "truetype", no_arial):
            info = locator.draw_locator(page, 1414, None, [100, 100, 700, 400], 1, boxes, Path(tmp) / "locator.png",
                                        ranges=[("local-1.png", [150, 150, 400, 300])], range_colors=locator.RANGE_COLORS,
                                        avoid_ink=True)
            self.assertTrue((Path(tmp) / "locator.png").exists())
        self.assertEqual(sorted(info["labeled"]), ["g1", "g2"])


if __name__ == "__main__":
    unittest.main()
