"""对号条（2026-12-10 乙的第 3 条）：这一次交稿哪张图上都没标上号的组，每组一条排进 label-strips.png（第二张
label-strips-2.png）；排不进的照旧在消息里列成「没标编号的组」。没标上号的组要么在对号条里、要么在消息里列出。"""
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import inksheet
import label_room
import label_strips
import locator
import pages
import prompt
from tests import py310  # noqa: F401  Python 3.10 的 unittest 没有 enterContext
from tests.test_label_print import DocPage, H, W, background, paper
from tests.test_stitch import fixture, glyph, pen, screenshot, ts
from tests.test_zoom_block import group

PAD, LAB_W = label_strips.PAD, label_strips.LAB_W


def column(n, red=(), size=24, gap=60):
    """n 组一样大的字，一组一行从上往下排；red 里的几组（从 1 数）是红笔。"""
    rows = [glyph(f"r{i}", 1000 * i, 200, 100 + gap * i, size, red=i + 1 in red) for i in range(n)]
    return dict(strokes=sum(rows, [])), [group(i, ss) for i, ss in enumerate(rows, 1)]


def live_box(page, g):
    by = {s["id"]: s for s in page["strokes"]}
    boxes = [pages.stroke_box(by[k]) for k in g["ids"] if not by[k].get("erasedAt")]
    box = boxes[0]
    for b in boxes[1:]:
        box = pages.union(box, b)
    return box


class PlanTest(unittest.TestCase):
    def test_red_questions_first_then_by_number(self):
        page, groups = column(5, red=(2, 4))
        groups[1]["answered"] = True  # g2 回答过了，不算还要回答
        sp = label_strips.plan(page, list(reversed(groups)), dict(x0=0, y0=0, scale=1))
        self.assertEqual([s["id"] for s in sp["strips"]], ["g4", "g1", "g2", "g3", "g5"])
        self.assertEqual((sp["sheets"], sp["overflow"]), ([["g4", "g1", "g2", "g3", "g5"]], []))

    def test_clip_scale_and_frame(self):
        page, groups = column(2)
        h = inksheet.character_height(pages.ink(page))
        for stitch, scale in ((False, .5 * label_strips.ZOOM), (True, label_strips.CHAR_PX / h)):
            st = label_strips.plan(page, groups, dict(x0=0, y0=0, scale=.5), stitch=stitch)["strips"][0]
            self.assertAlmostEqual(st["scale"], scale)
            l, t, r, b = live_box(page, groups[0])
            # 左右各 60 像素，上下各一行（这一页手写字高）再加 4 像素
            self.assertEqual([round(v, 6) for v in st["clip"]],
                             [round(v, 6) for v in (l - 60 / scale, t - h - 4 / scale, r + 60 / scale, b + h + 4 / scale)])
            self.assertEqual(st["size"], (math.ceil((r - l) * scale + 120), math.ceil((b - t + 2 * h) * scale + 8)))
            self.assertAlmostEqual(st["frame"][0], 60 - 2)
            self.assertAlmostEqual(st["frame"][1], (h + 4 / scale) * scale - 2)
        # 很扁的记号：虚线框上边只外扩 1 像素
        flat = [pen((100, 300), (400, 300), sid="f", t=1)]
        page = dict(strokes=column(1)[0]["strokes"] + flat)
        st = label_strips.plan(page, [group(9, flat)], dict(x0=0, y0=0, scale=1))["strips"][0]
        h = inksheet.character_height(pages.ink(page))
        self.assertAlmostEqual(st["frame"][1], (h + 4 / st["scale"]) * st["scale"] - 1)

    def test_wide_group_is_scaled_down_to_1400(self):
        page = dict(strokes=column(1)[0]["strokes"] + [pen((0, 900), (3000, 905), sid="w", t=1)])
        st = label_strips.plan(page, [group(2, page["strokes"][-1:])], dict(x0=0, y0=0, scale=1))["strips"][0]
        self.assertLessEqual(st["size"][0], 1400)
        self.assertLess(st["scale"], label_strips.ZOOM)

    def test_tall_group_capped_strip_still_fits_an_empty_sheet(self):
        # 很高的一组按一张的高封顶时，ceil 不能多出 1 像素（1481）：不然空着的一张也放不下，排在它后面的条全排不进。
        # 独立审查找到的：还要回答的红竖线排在最前面，这一页一条对号条都出不来。
        base = [glyph(f"r{i}", 1000 * i, 200, 100 + 60 * i, 24) for i in range(3)]
        hit = 0
        for length in range(1100, 1400):
            tall = [pen((600, 50), (600, 50 + length), sid="T", t=99999, red=True)]
            page = dict(strokes=sum(base, []) + tall)
            groups = [group(i, ss) for i, ss in enumerate(base, 1)] + [group(4, tall)]
            sp = label_strips.plan(page, groups, dict(x0=0, y0=0, scale=.75))
            st = {s["id"]: s for s in sp["strips"]}
            capped = st["g4"]["scale"] < .75 * label_strips.ZOOM
            hit += capped
            self.assertLessEqual(st["g4"]["size"][1], label_strips.SHEET_MAX_H - 2 * PAD)
            if capped:
                self.assertEqual(sp["sheets"][0], ["g4"])  # 红竖线还要回答，排第一，自己占一张
                self.assertEqual(sp["overflow"], [], length)
        self.assertTrue(hit)  # 前提：确实有封顶的长度

    def test_pack_stops_at_the_first_strip_that_does_not_fit(self):
        heights = [("g1", 900), ("g2", 900), ("g3", 50)]
        self.assertEqual(label_strips.pack(heights, 1), ([["g1"]], ["g2", "g3"]))  # g3 放得下也不放
        self.assertEqual(label_strips.pack(heights, 2), ([["g1"], ["g2", "g3"]], []))

    def test_sheet_limits_and_overflow_is_not_drawn(self):
        page, groups = column(40)
        for stitch, most in ((False, 2), (True, 1)):
            sp = label_strips.plan(page, groups, dict(x0=0, y0=0, scale=1), stitch=stitch)
            self.assertEqual(len(sp["sheets"]), most)
            self.assertTrue(sp["overflow"])
            # 按顺序排，排不进的是后面那一截
            self.assertEqual([k for sheet in sp["sheets"] for k in sheet] + sp["overflow"], [g["id"] for g in groups])
            heights = {s["id"]: s["size"][1] for s in sp["strips"]}
            with tempfile.TemporaryDirectory() as tmp:
                out = label_strips.render(sp, Path(tmp), page, 300, None, True)
                self.assertEqual(out, [dict(file=label_strips.FILES[k], groups=s) for k, s in enumerate(sp["sheets"])])
                self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), sorted(o["file"] for o in out))
                for o in out:
                    with Image.open(Path(tmp) / o["file"]) as im:
                        self.assertEqual(im.height, PAD + sum(heights[k] + PAD for k in o["groups"]))
                        self.assertLessEqual(im.height, 1500)
                        self.assertLessEqual(im.width, 64 + 1400 + 10)

    def test_groups_not_on_the_saved_page_are_not_stripped(self):
        # 服务器上存的这一页没有 g3 的笔、g2 少了一笔（平板上还没存到服务器）：条会是空框或旧样子，不进对号条，算排不进
        page, groups = column(4)
        page["strokes"] = [s for s in page["strokes"] if not s["id"].startswith("r2") and s["id"] != "r1b"]
        sp = label_strips.plan(page, groups, dict(x0=0, y0=0, scale=1))
        self.assertEqual(([s["id"] for s in sp["strips"]], sp["sheets"], sp["overflow"]), (["g1", "g4"], [["g1", "g4"]], ["g2", "g3"]))

    def test_no_live_ink_means_everything_overflows(self):
        _, groups = column(2)
        sp = label_strips.plan(dict(strokes=[]), groups, dict(x0=0, y0=0, scale=1))
        self.assertEqual((sp["strips"], sp["sheets"], sp["overflow"]), ([], [], ["g1", "g2"]))
        self.assertEqual(label_strips.render(sp, Path("没有这个文件夹"), {}, 300, None, True), [])

    def test_strip_is_the_same_drawn_alone_or_together(self):
        # 单画、几条一起编，都照交稿的图画：擦掉的笔画淡、笔的轻重照画（g1 底下一道擦掉的线、一道轻重不一的线）
        bg = background()
        page, groups = paper()
        page["strokes"] += [dict(pen((470, 462), (530, 462), sid="x", t=1), erasedAt=2, w=4),
                            dict(id="v", t0=3, c="", w=4, pts=[[470, 474, .1, 0], [500, 474, .9, 20], [530, 474, .3, 40]])]
        for blank, back in ((False, bg), (True, None)):
            sp = label_strips.plan(page, groups, dict(x0=0, y0=0, scale=1))
            views = [(s["clip"], s["scale"], None) for s in sp["strips"]]
            with pages.shared_views(page, H, back, blank, views, submission_ink=True) as shared:
                self.assertTrue(any(shared))
                together = [pages.render_view(page, H, back, s["clip"], s["scale"], s["size"], blank, prepared=shared[k])
                            for k, s in enumerate(sp["strips"])]
            for s, image in zip(sp["strips"], together):
                alone = pages.render_view(page, H, back, s["clip"], s["scale"], s["size"], blank)
                self.assertEqual(alone.tobytes(), image.tobytes(), (blank, s["id"]))
            g1 = next(k for k, s in enumerate(sp["strips"]) if s["id"] == "g1")
            clip, sc = sp["strips"][g1]["clip"], sp["strips"][g1]["scale"]
            self.assertEqual(together[g1].getpixel((round((500 - clip[0]) * sc), round((462 - clip[1]) * sc))), (195,) * 3)

    def test_sheet_has_number_frame_and_the_group_redrawn(self):
        bg = background()
        page, groups = paper()
        sp = label_strips.plan(page, groups[1:2], dict(x0=0, y0=0, scale=1))  # g2：印刷字底下的红线
        with tempfile.TemporaryDirectory() as tmp:
            label_strips.render(sp, Path(tmp), page, H, bg, False)
            with Image.open(Path(tmp) / "label-strips.png") as im:
                im = im.convert("RGB")
        st, = sp["strips"]
        l, t, r, b = [round(v) for v in st["frame"]]
        edge = [im.getpixel((LAB_W + x, PAD + t)) for x in range(l, r)]
        self.assertIn((128, 128, 128), edge)  # 灰色虚线框
        self.assertNotIn((128, 128, 128), [im.getpixel((LAB_W + x, PAD + t + 1)) for x in range(l + 3, l + 8)])
        reds = [c for _, c in im.crop((LAB_W, PAD, im.width, im.height)).getcolors(1 << 20) if c[0] > c[1] + 80]
        self.assertTrue(reds)  # 红线重画在条上
        dark = [c for _, c in im.crop((LAB_W, PAD, im.width, PAD + t)).getcolors(1 << 20) if max(c) < 60]
        self.assertTrue(dark)  # 上面那行印刷字也画进来了
        number = [c for _, c in im.crop((0, 0, LAB_W, im.height)).getcolors(1 << 20) if c != (255, 255, 255)]
        self.assertTrue(number)  # 左栏写着编号


class MissingEverywhereTest(unittest.TestCase):
    def test_single_page(self):
        meta = dict(label_missing=["g1", "g2", "g3", "g4", "g5", "g6", "s1"],
                    window=dict(file="window.png", groups=["g1", "g2"], label_missing=["g2"]),
                    zooms=[dict(file="zoom.png", groups=["g3", "g6"], label_missing=["g6"])],
                    paragraphs=[dict(group="g4", pid="P1"), dict(group="g5", pid="")])
        # g1 窗口图上标上了、g3 放大图上标上了、g4 带 P 框（主图上标 P 号），都不进
        self.assertEqual(label_strips.missing_everywhere(meta), ["g2", "g5", "g6"])

    def test_old_window_without_groups_counts_as_nothing_labelled(self):
        meta = dict(label_missing=["g1"], window=dict(file="window.png", label_missing=[]))
        self.assertEqual(label_strips.missing_everywhere(meta), ["g1"])

    def test_stitch_uses_the_overview_and_tiles(self):
        tiles = [dict(file="window.png", groups=["g1", "g2"], label_missing=["g2"]),
                 dict(file="local-1.png", groups=["g3"], label_missing=[])]
        meta = dict(stitch=dict(label_missing=["g1", "g2", "g3", "g4"], tiles=tiles), label_missing=["g9"])
        self.assertEqual(label_strips.missing_everywhere(meta), ["g2", "g4"])


class Spied:
    """交一次稿，记下：每张图要标的组（paint_submission_labels）、每张图上放上了的号（label_room.layout；
    W 的定位图上标上的号，locator.draw_locator 返回的 labeled，2026-12-16）、
    消息里列成「没标编号」的组（prompt.missing_labels）。drop(组号, 图的大小) 为真时那张图上不放这一组（造放不下）。"""

    def __init__(self, drop=lambda gid, size: False):
        self.drop, self.paint, self.placed, self.listed = drop, [], set(), set()

    def __enter__(self):
        real_paint, real_layout, real_missing = pages.paint_submission_labels, label_room.layout, prompt.missing_labels
        real_locator = locator.draw_locator

        def paint(image, page, label_groups, crop, *args, **kwargs):
            self.paint.append((image.size, [g["id"] for g in label_groups]))
            return real_paint(image, page, label_groups, crop, *args, **kwargs)

        def layout(groups, strokes, blue, crop, *args):
            out = [p for p in real_layout(groups, strokes, blue, crop, *args) if not self.drop(p["id"], (crop["w"], crop["h"]))]
            self.placed.update(p["id"] for p in out)
            return out

        def missing(ids, *args, **kwargs):
            self.listed.update(ids or [])
            return real_missing(ids, *args, **kwargs)

        def draw_locator(*args, **kwargs):
            info = real_locator(*args, **kwargs)
            self.placed.update(info["labeled"])
            return info
        self.stack = [patch.object(pages, "paint_submission_labels", paint), patch.object(label_room, "layout", layout),
                      patch.object(prompt, "missing_labels", missing), patch.object(locator, "draw_locator", draw_locator)]
        for p in self.stack:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.stack):
            p.stop()

    def unlabelled(self, requested):
        """要标的 g 组里，哪张图上都没放上号的。"""
        return {k for k in requested if k.startswith("g") and k not in self.placed}


def stripped(meta):
    return [k for s in meta.get("label_strips") or [] for k in s["groups"]]


class DocStripsTest(DocPage, unittest.TestCase):
    """文档页（服务画号）：开关开着，贴着印刷字的 g2 哪张图上都不标。"""

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(pages, "SET_ASIDE_TOUCHING", True))

    def submit(self, req, drop=lambda gid, size: False):
        with Spied(drop) as spy:
            sid, text = self.app.save_submission(req)
        d = self.app.data / "submissions" / sid
        return json.loads((d / "meta.json").read_text("utf-8")), d, text, spy

    def assert_never_neither(self, meta, spy):
        main = next(ids for size, ids in spy.paint if size == (W, H))
        missing = spy.unlabelled(main)
        self.assertTrue(missing)
        self.assertEqual(set(stripped(meta)) | set(meta.get("label_strip_overflow") or []), missing)
        self.assertLessEqual(missing - set(stripped(meta)), spy.listed)  # 不在对号条里的，消息里都列出了
        self.assertEqual(set(stripped(meta)) & spy.listed, set())  # 在对号条里的，消息里不再列
        return missing

    def test_never_unlabelled_and_unlisted(self):
        # g1 哪张图上都放不下；g3 主图上放不下、窗口图上放上了（不进对号条，主图那句照旧列它）；g2 贴着印刷字
        def drop(gid, size):
            return gid == "g1" or (gid == "g3" and size == (W, H))
        req, _ = self.request(viewport=dict(clip=[0, 0, 600, 400], s=2))
        meta, d, text, spy = self.submit(req, drop)
        self.assertEqual(self.assert_never_neither(meta, spy), {"g1", "g2"})
        self.assertEqual(stripped(meta), ["g2", "g1"])  # 红笔 g2 还要回答，排在前面
        self.assertEqual(meta["label_strip_overflow"], [])
        self.assertIn("g3", spy.listed)
        self.assertEqual(meta["window"]["groups"], ["g2", "g3"])  # 窗口图记下了要标的组
        # 只排得下一条时：g1 排不进，照旧在消息里列出
        with patch.object(label_strips, "SHEETS_SINGLE", 1), patch.object(label_strips, "SHEET_MAX_H", 200):
            meta, d, text, spy = self.submit(self.request(viewport=dict(clip=[0, 0, 600, 400], s=2))[0], drop)
        self.assert_never_neither(meta, spy)
        self.assertEqual((stripped(meta), meta["label_strip_overflow"]), (["g2"], ["g1"]))
        self.assertIn("这张图上没标编号的组：g1、g3（位置见书写过程）。", text)
        self.assertIn("排不进对号条的组在下面列出", text)

    def test_strips_that_fail_to_draw_fall_back_to_the_message(self):
        # 对号条画不出来：不写那两个键、不附图，没标上的组照旧在消息里列成「没标编号」（不能哪儿都没有）
        def drop(gid, size):
            return gid == "g1"
        req, _ = self.request(viewport=dict(clip=[0, 0, 600, 400], s=2))
        with patch.object(label_strips, "render", side_effect=RuntimeError("画不出来")):
            meta, d, text, spy = self.submit(req, drop)
        main = next(ids for size, ids in spy.paint if size == (W, H))
        missing = spy.unlabelled(main)
        self.assertEqual(missing, {"g1", "g2"})
        self.assertLessEqual(missing, spy.listed)
        self.assertNotIn("label_strips", meta)
        self.assertNotIn("label_strip_overflow", meta)
        self.assertNotIn("对号条", text)
        self.assertFalse((d / "label-strips.png").exists())

    def test_framed_group_touching_print_is_labelled_by_its_p_number(self):
        # 带 P 框的 g2 贴着印刷字：主图上标 P1，算标上了——不进对号条；主图那句不列它，窗口图那句照旧列它
        # （和别的主图上标了、窗口图上没标的组一样，这批以前就是这样）
        row = dict(pid="P1", group="g2", red=True, text="甲", bbox=self.groups[1]["bbox"], status="已确认", keep=True)
        req, _ = self.request(viewport=dict(clip=[0, 0, 600, 400], s=2))
        with patch.object(ts.server.paragraphs, "table", return_value=[row]):
            meta, d, text, spy = self.submit(req)
        self.assertEqual(meta["label_aside"], ["g2"])
        self.assertIn("g2", meta["window"]["label_missing"])  # 前提：窗口图上没标 g2
        self.assertIn("P1", spy.placed)
        self.assertNotIn("g2", stripped(meta))
        self.assertNotIn("label_strips", meta)
        self.assertNotIn("这张图上没标编号", text)
        self.assertIn("窗口图上没标编号的组：g2（位置见书写过程）。", text)

    def test_message_lines_count_and_retarget(self):
        req, _ = self.request(viewport=dict(clip=[0, 0, 600, 400], s=2))
        del req["verdicts"]  # 没有修改建议时才存改发要用的 reader_context
        meta, d, text, _ = self.submit(req)
        strip = d / "label-strips.png"
        line = (f"- 对号条：{strip}（g2：这几组哪张图上都没标上编号，每条放大一组笔迹，左边是编号，灰色虚线框出是哪几笔；"
                "贴着印刷字的组也放在这里）")
        self.assertIn(line, text.splitlines())
        self.assertIn("先用 Read 看这四张图", text)  # 这一页、窗口、对号条、字帖
        lines = text.splitlines()
        self.assertLess(lines.index(line), next(k for k, s in enumerate(lines) if s.startswith("- 字帖")))
        self.assertGreater(lines.index(line), next(k for k, s in enumerate(lines) if s.startswith("- 窗口")))
        self.assertNotIn("没标编号", text)
        # 改发：照样带上对号条
        self.app.retarget_submission(meta["id"], meta, "S2")
        self.assertIn(line, (d / "message.txt").read_text("utf-8").splitlines())
        # 对号条的图不在了：那几组回到「没标编号」里，张数少一
        strip.unlink()
        meta = json.loads((d / "meta.json").read_text("utf-8"))
        self.app.retarget_submission(meta["id"], meta, "S3")
        again = (d / "message.txt").read_text("utf-8")
        self.assertNotIn("对号条", again)
        self.assertIn("先用 Read 看这三张图", again)
        self.assertIn("这张图上没标编号的组：g2（位置见书写过程）。", again)
        self.assertIn("窗口图上没标编号的组：g2（位置见书写过程）。", again)

    def test_snapshot_and_lasso_strip_only_the_selected_groups(self):
        # 快照、套索只标圈中的组（g1、g3）：圈中的 g1 放不下进对号条；没圈的 g2 贴着印刷字也不进
        for snapshot, extra in ((True, {}), (False, dict(only=True))):
            req = dict(self.request()[0], **extra)
            with Spied(lambda gid, size: gid == "g1") as spy:
                sid, text = self.app.save_submission(req, snapshot=snapshot)
            meta = self.app.load_submission(sid)
            self.assertEqual((stripped(meta), meta["label_strip_overflow"]), (["g1"], []), snapshot)
            self.assertEqual(spy.unlabelled(next(ids for size, ids in spy.paint if size == (W, H))), {"g1"})
            self.assertEqual(len([s for s in text.splitlines() if s.startswith("- 对号条：")]), 1)
            self.assertNotIn("没标编号", text)

    def test_no_aside_clause_without_touching_groups_in_strips(self):
        with patch.object(pages, "SET_ASIDE_TOUCHING", False):
            meta, d, text, spy = self.submit(self.request()[0], lambda gid, size: gid == "g1")
        self.assertEqual((meta["label_aside"], stripped(meta)), ([], ["g1"]))
        line, = [s for s in text.splitlines() if s.startswith("- 对号条：")]
        self.assertNotIn("印刷字", line)
        self.assertIn("先用 Read 看这三张图", text)  # 这一页、对号条、字帖


class BlankStripsTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.app = ts.make_app(tmp)
        self.enterContext(patch.object(ts.server.recognize, "AVAILABLE", False))

    def test_tablet_missing_goes_to_strips_but_fully_erased_does_not(self):
        page, groups = column(3, red=(2,))
        for s in page["strokes"]:
            if s["id"].startswith("r2"):
                s["erasedAt"] = 99999
        groups[2]["erased"] = groups[2]["n"]
        self.app.save_page("scratch", 0, json.dumps(page))
        crop = dict(x0=0, y0=0, x1=600, y1=400, scale=1, w=600, h=400)
        req = dict(ts.send_payload(), groups=groups, crop=crop, sel={k: crop[k] for k in ("x0", "y0", "x1", "y1")},
                   label_missing=["g1", "g2", "g3"], images=dict(crop="data:image/jpeg;base64," + screenshot(600, 400)))
        req["label_strips"] = [dict(file="label-strips.png", groups=["g7"])]  # 请求里带来的不认
        sid, text = self.app.save_submission(req)
        meta = self.app.load_submission(sid)
        self.assertEqual(meta["label_missing"], ["g1", "g2"])
        self.assertEqual(meta["label_strips"], [dict(file="label-strips.png", groups=["g2", "g1"])])
        self.assertNotIn("没标编号", text)
        # 这次都标上了：请求里带来的对号条、靠边的组不留在 meta 里
        req.update(label_missing=[], label_aside=["g1"], label_strip_overflow=["g2"],
                   label_strips=[dict(file="label-strips.png", groups=["g7"])])
        meta = self.app.load_submission(self.app.save_submission(req)[0])
        self.assertEqual([k for k in ("label_strips", "label_strip_overflow", "label_aside") if k in meta], [])

    def test_stitch_strips_one_sheet_and_lists_the_rest(self):
        # 八块、每块 15 组（像 test_stitch 的 142 组）：局部图只有四张，总览上只标每片最早的、最新写的
        rows = []
        for i in range(120):
            island, j = divmod(i, 15)
            x, y = 45 + 1460 * (island % 4) + 65 * (j % 5), 45 + 2770 * (island // 4) + 155 * (j // 5)
            rows.append([pen(*[(x + k * 8 + 3 * math.sin(n / 3), y + n * 3) for n in range(25)], t=i * 1000 + k,
                             sid=f"{i}-{k}") for k in range(4)])
        page, groups, _ = fixture(rows)
        self.app.save_page("scratch", 0, json.dumps(page))
        crop = dict(x0=0, y0=0, x1=6000, y1=3400, scale=.2, w=1200, h=680)
        req = dict(ts.send_payload(), groups=groups, crop=crop, sel={k: crop[k] for k in ("x0", "y0", "x1", "y1")},
                   images=dict(crop="data:image/jpeg;base64," + screenshot(1200, 680)))
        with Spied() as spy, patch.object(label_strips, "plan", wraps=label_strips.plan) as planned:
            sid, text = self.app.save_submission(req)
        meta = self.app.load_submission(sid)
        self.assertTrue(meta.get("stitch"))
        self.assertTrue(planned.call_args.kwargs["stitch"])
        self.assertEqual(len(meta["label_strips"]), 1)
        self.assertTrue(meta["label_strip_overflow"])
        missing = spy.unlabelled(meta["stitch"]["label_scope"])
        self.assertEqual(set(stripped(meta)) | set(meta["label_strip_overflow"]), missing)
        self.assertLessEqual(set(meta["label_strip_overflow"]), spy.listed)
        self.assertEqual(set(stripped(meta)) & spy.listed, set())


class MessageTest(unittest.TestCase):
    META = dict(groups=[], label_missing=["g1", "g2"], label_aside=["g5"],
                window=dict(file="window.png", clip=[0, 0, 100, 100], scale=1, label_missing=["g3"]),
                zooms=[dict(file="zoom.png", label_missing=["g4"])])
    PATHS = {"crop": "D/crop.jpg", "zooms": ["D/zoom.png"]}

    def test_without_strips_the_sentences_are_as_before(self):
        text = prompt.build_message(dict(self.META), dict(self.PATHS), "page", "", "sub")
        self.assertIn("先用 Read 看这三张图", text)
        self.assertIn("这张图上没标编号的组：g1–g2（位置见书写过程）。\n窗口图上没标编号的组：g3（位置见书写过程）。\n"
                      "zoom.png上没标编号的组：g4（位置见书写过程）。", text)
        # meta 里记着对号条、paths 里没有那张图（图不在了）：和没有对号条一字不差
        meta = dict(self.META, label_strips=[dict(file="label-strips.png", groups=["g1"])], label_strip_overflow=["g2"])
        self.assertEqual(prompt.build_message(meta, dict(self.PATHS), "page", "", "sub"), text)

    def test_strips_take_their_groups_out_of_every_sentence(self):
        meta = dict(self.META, label_strips=[dict(file="label-strips.png", groups=["g1", "g3"]),
                                             dict(file="label-strips-2.png", groups=["g4"])], label_strip_overflow=["g2"])
        paths = dict(self.PATHS, strips=["D/label-strips.png", "D/label-strips-2.png"])
        text = prompt.build_message(meta, paths, "page", "", "sub")
        self.assertIn("先用 Read 看这五张图", text)
        self.assertIn("- 对号条：D/label-strips.png、D/label-strips-2.png（g1、g3–g4：这几组哪张图上都没标上编号，每条放大"
                      "一组笔迹，左边是编号，灰色虚线框出是哪几笔；排不进对号条的组在下面列出）", text)
        self.assertIn("这张图上没标编号的组：g2（位置见书写过程）。", text)
        self.assertNotIn("窗口图上没标编号", text)
        self.assertNotIn("zoom.png上没标编号", text)


if __name__ == "__main__":
    unittest.main()
