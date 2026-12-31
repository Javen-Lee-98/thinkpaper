"""合成笔迹从分片到真实投递目录，逐组查归属、图片与回写坐标。"""
import base64
import io
import json
import math
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上
import test_server as ts
from test_inksheet import glyph, pen
from test_zoom_block import group

import inksheet
import pages
import prompt
import stitch
from PIL import Image


def fixture(rows):
    groups = [group(i, ss) for i, ss in enumerate(rows, 1)]
    page = dict(strokes=sum(rows, []))
    return page, groups, pages.sent_groups(groups, page)


def make_plan(rows, scale=.25, **kwargs):
    page, groups, mine = fixture(rows)
    return stitch.plan(page, groups, mine, dict(x0=0, y0=0, scale=scale), **kwargs)


def screenshot(w, h):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, "JPEG")
    return base64.b64encode(buf.getvalue()).decode()


class GeometryTest(unittest.TestCase):
    def test_writing_window_uses_last_stroke_and_keeps_old_clip(self):
        rows = [glyph("q", 100, 100, 100, 30, True), glyph("old", 500, 2000, 100, 30)]
        legacy = make_plan(rows, since=0)
        rows[0][0]["vw"] = dict(clip=[0, 0, 200, 150], s=1)
        self.assertEqual(make_plan(rows, since=0), legacy)
        rows[0][-1]["vw"] = dict(clip=[10, 20, 410, 320], s=2.5)
        a, b = make_plan(rows, since=0)["tiles"]
        self.assertEqual((a["clip"], a["scale"], a["written"]), ([10, 20, 410, 320], 2.5, ["g1"]))
        self.assertEqual(b, legacy["tiles"][1])
        rows[0][-1]["vw"]["s"] = 6
        self.assertEqual(make_plan(rows, since=0)["tiles"][0]["scale"], 4)
        rows[0][-1]["erasedAt"] = 1000
        page, groups, mine = fixture(rows)
        groups[0]["erased"] = 1
        tile = stitch.plan(page, groups, mine, dict(x0=0, y0=0, scale=.25), since=0)["tiles"][0]
        self.assertEqual((tile["clip"], tile["scale"]), ([10, 20, 410, 320], 4))

    def test_writing_window_merge_threshold_and_mixed_scales(self):
        rows = [glyph("a", 100, 100, 100, 30), glyph("b", 500, 180, 100, 30)]
        rows[0][-1]["vw"] = dict(clip=[0, 0, 300, 200], s=1.75)
        rows[1][-1]["vw"] = dict(clip=[120, 0, 420, 200], s=2.5)
        self.assertEqual(len(make_plan(rows, since=0)["tiles"]), 2)
        rows[1][-1]["vw"]["clip"][0] -= 1
        tile, = make_plan(rows, since=0)["tiles"]
        self.assertEqual((tile["clip"], tile["scale"]), ([0, 0, 420, 200], 1.75))
        self.assertCountEqual(tile["written"], ["g1", "g2"])

    def test_click_takes_one_slot_and_skips_contained_clips(self):
        rows = [glyph(str(i), i * 500, 100 + 1000*i, 100, 30, True) for i in range(6)]
        rows[-1][-1]["vw"] = dict(clip=[5000, 20, 5300, 220], s=2)
        click = stitch.click_window(dict(clip=[3900, 0, 5400, 400], s=1), [0, 0, 6000, 1500])
        tiles = make_plan(rows, since=0, click=click)["tiles"]
        self.assertEqual([t["file"] for t in tiles], ["window.png", "local-1.png", "local-2.png", "local-3.png"])
        self.assertCountEqual(tiles[0]["regions"], ["R5", "R6"])
        self.assertEqual([t["regions"] for t in tiles[1:]], [["R4"], ["R3"], ["R2"]])

    def test_same_view_at_pen_down_and_click_is_only_one_tile(self):
        rows = [glyph("q", 100, 150, 200, 32, True)]
        rows[0][-1]["vw"] = dict(clip=[50, -10, 451, 291], s=2.5)
        click = stitch.click_window(dict(clip=[50.25, -9.8, 450.75, 290.5], s=2.5), [0, 0, 2000, 1200])
        tile, = make_plan(rows, click=click)["tiles"]
        self.assertEqual((tile["file"], tile["regions"]), ("window.png", ["R1"]))

    def test_arrow_across_middle_region_and_priority(self):
        rows = [glyph(str(i), 1010 if i == 0 else 10, x, 100, 32, i == 0) for i, x in enumerate((80, 1000, 1900))]
        rows.append([pen((90, 120), (1892, 120), sid="shaft"),
                     pen((1878, 114), (1892, 120), (1878, 126), sid="tip")])
        plan = make_plan(rows, since=1000)
        self.assertEqual([r["groups"] for r in plan["regions"]], [["g1"], ["g2"], ["g3"]])
        self.assertEqual(plan["links"], [dict(group="g4", regions=["R1", "R3"])])
        self.assertEqual([t["regions"] for t in plan["tiles"]], [["R1"], ["R3"]])
        for tile in plan["tiles"]:
            self.assertIn("g4", tile["groups"])
        self.assertEqual(plan["tiers"], {"R1": 1, "R3": 3})
        rows[0] = glyph("black", 1010, 80, 100, 32)
        self.assertEqual(make_plan(rows, since=1000)["tiers"], {"R1": 2, "R3": 3})

    def test_recursive_cut_preserves_every_group_and_exact_overlap(self):
        rows = [glyph(str(i), 100 * i, 120, 100 + 52 * i, 25) for i in range(88)]
        plan = make_plan(rows)
        regions = sorted(plan["regions"], key=lambda r: r["clip"][1])
        self.assertGreaterEqual(len(regions), 3)
        ids = [k for r in regions for k in r["groups"]]
        self.assertCountEqual(ids, [f"g{i + 1}" for i in range(len(rows))])
        for r in regions:
            for k in r["groups"]:
                b = stitch.bounds(pages.stroke_box(s) for s in rows[int(k[1:]) - 1])
                for axis in (0, 1):
                    self.assertLessEqual(r["clip"][axis], b[axis])
                    self.assertGreaterEqual(r["clip"][axis + 2], b[axis + 2])
        for a, b in zip(regions, regions[1:]):
            self.assertAlmostEqual(a["clip"][3] - b["clip"][1], 1.5 * plan["height"])

    def test_priorities_cap_sheet_and_lasso(self):
        rows = [glyph("a", 7000, 80, 100, 30), glyph("b", 100, 900, 100, 30),
                glyph("c", 6000, 1800, 100, 30, True)]
        p = make_plan(rows, since=5000)
        self.assertEqual([t["regions"] for t in p["tiles"]], [["R3"], ["R1"]])
        rows = [glyph(str(i), 1000 * i, 1000 * i, 100, 30, True) for i in range(6)]
        p = make_plan(rows)
        self.assertEqual([t["regions"] for t in p["tiles"]], [["R6"], ["R5"], ["R4"], ["R3"]])
        self.assertEqual(p["overview_only"], ["g1", "g2"])
        self.assertEqual(p["sheet"], ["g1", "g2"])
        page, gs, mine = fixture(rows)
        for g in gs:
            g["inSel"] = g["id"] == "g2"
        only = stitch.plan(page, gs, mine, dict(x0=0, y0=0, scale=.25), only=True)
        self.assertEqual([t["regions"] for t in only["tiles"]], [["R2"]])
        self.assertEqual(only["regions"], p["regions"])

    def test_old_marks_old_question_and_new_black_writing(self):
        rows = [glyph(f"old{i}", 10, 100 + 80*i, 100, 30) for i in range(6)]
        for i in range(6):
            x = 100 + 80*i
            rows.append([pen((x, 139), (x + 70, 139), sid=f"mark{i}", t=300, red=True)])
        rows.append(glyph("old-question", 3000, 250, 180, 30, True))  # g13
        rows.append([pen(*[(120*i, 1200 + 7*(i % 2)) for i in range(12)], sid="wave", t=2000, red=True)])
        # 三个更早的问题各在一片。四张局部图放不下所有问题，分隔线也应能在消息里找到。
        rows.extend(glyph(f"q{i}", 1000 + 100*i, 1000 + 600*i, 2400, 30, True) for i in range(3))
        rows.append(glyph("answered", 1800, 4100, 150, 30, True))  # g18
        rows.extend(glyph(f"new{i}", 6000 + 200*i, 4000 + 55*(i%5), 100 + 55*(i//5), 30) for i in range(20))
        page, groups, mine = fixture(rows)
        groups[17].update(answered=True, answered_by="other")
        crop = dict(x0=0, y0=0, scale=.25)
        p = stitch.plan(page, groups, mine, crop, since=5000)
        owner = {k: r["id"] for r in p["regions"] for k in r["groups"]}
        self.assertEqual([t["regions"] for t in p["tiles"]], [[owner[k]] for k in ("g38", "g13", "g17", "g16")])
        self.assertEqual(p["tiers"][owner["g38"]], 2)
        self.assertEqual(p["tiers"][owner["g13"]], 3)
        self.assertNotIn(owner["g14"], p["tiers"])
        self.assertTrue({f"g{i}" for i in range(7, 14)} <= set(p["tiles"][1]["groups"]))
        _, details = prompt.stitch_lines(p, "crop.jpg", "")
        self.assertIn("未答红笔问题只在总览里：g15；红笔记号只在总览里：g14。", details)
        # 最新画的分隔线也不能独占名额；套索显式圈住它时则要带上。
        groups[13]["t1"] = 20000
        for since in (None, 5000):
            p = stitch.plan(page, groups, mine, crop, since=since)
            self.assertNotIn(owner["g14"], p["tiers"])
            self.assertEqual(p["tiles"][0]["regions"], [owner["g38"]])
        for g in groups:
            g["inSel"] = g["id"] == "g14"
        p = stitch.plan(page, groups, mine, crop, since=5000, only=True)
        self.assertEqual(p["tiers"], {owner["g14"]: 1})

    def test_count_only_the_groups_in_current_tier_then_latest_touch(self):
        rows = [glyph(str(i), t, x, 100, 30) for i, (t, x) in enumerate(
            [(100, 100), (1100, 170), (1200, 210), (1300, 1200), (1400, 2200)])]
        p = make_plan(rows, since=1000)
        self.assertEqual([t["regions"] for t in p["tiles"]], [["R1"], ["R3"], ["R2"]])

    def test_overview_compacts_questions_and_marks_separately(self):
        ids = [f"g{i}" for i in range(1, 23)]
        plan = dict(tiles=[], regions=[], links=[], overview_only=ids, overview_marks=ids[1::2])
        _, details = prompt.stitch_lines(plan, "crop.jpg", "")
        self.assertEqual(details, ["未答红笔问题只在总览里：g1、g3、g5……g19、g21（共 11 组）；"
                                   "红笔记号只在总览里：g2、g4、g6……g20、g22（共 11 组）。"])

    def test_nearby_old_region_follows_old_question(self):
        rows = [glyph("new", 2100, 100, 100, 40, True), glyph("near", 100, 390, 100, 40),
                glyph("old", 100, 1200, 100, 40, True), glyph("far", 100, 2200, 100, 40)]
        p = make_plan(rows, since=2000)
        self.assertEqual(p["tiers"], {"R1": 1, "R3": 3, "R2": 4})
        self.assertEqual([t["regions"] for t in p["tiles"]], [["R1"], ["R3"], ["R2"]])

    def test_split_stop_reasons_and_narrow_gap(self):
        def split(boxes):
            return list(stitch.split_part(list(boxes), boxes, dict.fromkeys(boxes, 40), 40))
        boxes = {"a": [0, 0, 1300, 1100], "b": [1200, 1000, 2000, 2000]}
        self.assertEqual(split(boxes)[0]["split_check"]["stop"], "no_gap")
        boxes["b"][0] = 1301  # 只留一单位的缝，仍能整组切开。
        self.assertEqual(len(split(boxes)), 2)
        for width, why in ((400, "length"), (800, "readable")):
            r, = split({"a": [0, 0, width, 60]})
            self.assertEqual(r["split_check"]["stop"], why)
            self.assertAlmostEqual(r["split_check"]["long_edge_h"], width / 40)

    def test_scale_limits(self):
        for w, height, hb, expected in ((100, 80, 8, 2), (100, 80, 500, .35),
                                        (1000, 100, 100, .42), (7500, 400, 40, 1400/7500),
                                        (1400, 1400, 32, math.sqrt(1.15e6)/1400)):
            self.assertAlmostEqual(stitch.local_scale([0, 0, w, height], hb), expected)

    def test_trigger_includes_exact_boundary_and_small_group_in_local(self):
        rows = [glyph(str(i), 1000*i, 100 + i*40, 100, 44, True) for i in range(3)]
        rows += [glyph("tiny", 4000, 250, 110, 10, True)]
        h = inksheet.character_height(sum(rows, []))
        self.assertIsNone(make_plan(rows, scale=28 / h))
        p = make_plan(rows, scale=(28 - .001) / h)
        self.assertEqual(p["tiles"][0]["groups"], ["g1", "g2", "g3", "g4"])
        self.assertEqual(p["sheet"], ["g4"])

    def test_page_with_only_a_line_is_not_stitched(self):
        # 只有一条线时估出的字高很小，「字高 × 比例」会低于 28；整页图没缩小，不能当成大画布。
        rows = [[pen((120, 200), (380, 200), sid="line")]]
        h = inksheet.character_height(sum(rows, []))
        self.assertLess(h * 1.5, 28)
        self.assertIsNone(make_plan(rows, scale=1.5))
        self.assertIsNone(make_plan(rows, scale=1.0))

    def test_arrow_between_large_frames_without_text_inside(self):
        rows = [glyph("word", 200, 30, 950, 20)]
        for x in (200, 1400):
            rows.append([pen((x, 100), (x + 400, 100), (x + 400, 250), (x, 250), (x, 100), sid=str(x))])
        rows.append([pen((600, 175), (1400, 175), sid="line")])
        page, groups, mine = fixture(rows)
        boxes = {k: stitch.bounds(pages.stroke_box(s) for s in ss) for k, ss in mine.items()}
        regions, links = stitch.partition(mine, boxes, dict.fromkeys(mine, 30), 30)
        self.assertEqual(len(regions), 3)
        self.assertEqual(links, [dict(group="g4", regions=["R1", "R2"])])

    def test_standalone_diagrams_only_join_at_real_intersections(self):
        rows = [[pen((0, 0), (400, 400), sid="a")], [pen((0, 250), (400, 650), sid="b")],
                [pen((1000, 400), (1400, 400), sid="x")], [pen((1100, 450), (1100, 50), sid="y")]]
        _, _, mine = fixture(rows)
        boxes = {k: pages.stroke_box(ss[0]) for k, ss in mine.items()}
        rs, links = stitch.partition(mine, boxes, dict.fromkeys(mine, 30), 30)
        self.assertCountEqual([sorted(r["groups"]) for r in rs], [["g1"], ["g2"], ["g3", "g4"]])
        self.assertFalse(links)

    def test_edit_decision_blue_boxes_and_stable_numbering(self):
        rows = [glyph(str(i), 100, x, 100, 30) for i, x in enumerate((1000, 10, 2000))]
        page, groups, mine = fixture(rows)
        page["ai"] = [dict(type="note", lay=dict(x=1150, y=60, w=70, h=90),
                           paths=[dict(d="M 15 100 L 1150 80")]), dict(type="note", hit=[4000, 300, 4150, 460])]
        groups[1].update(erasedAt=3000)
        crop = dict(x0=0, y0=0, scale=.25)
        vs = [dict(id="s1", bbox=[4000, 300, 4150, 460])]
        p = stitch.plan(page, groups, mine, crop, 2000, verdicts=vs)
        self.assertEqual([r["groups"] for r in p["regions"]], [["g2"], ["g1"], ["g3"], []])
        self.assertGreater(p["regions"][1]["clip"][2], 1220)
        self.assertEqual([t["regions"] for t in p["tiles"]], [["R1"], ["R4"]])
        q = stitch.plan(page, groups[::-1], dict(reversed(list(mine.items()))), crop, 0)
        self.assertEqual(p["regions"], q["regions"])

    def test_merge_uses_area_union_and_keeps_both_region_numbers(self):
        boxes = {"g1": [0, 0, 620, 500], "g2": [820, 0, 1440, 500]}
        rs = [dict(id=f"R{i}", keys=[k], groups=[k], core=b, clip=stitch.padded(b, 48))
              for i, (k, b) in enumerate(boxes.items(), 1)]
        tiles = stitch.select_regions(rs, boxes, {}, 60)
        self.assertEqual([t["regions"] for t in tiles], [["R1", "R2"]])
        self.assertEqual(tiles[0]["clip"], [-48, -48, 1488, 548])
        self.assertEqual(stitch.covered_area([[0, 0, 4, 4], [2, 0, 6, 4]]), 24)


class SubmissionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = ts.make_app(tmp.name)
        self.enterContext(patch.object(ts.server.recognize, "AVAILABLE", False))

    def send(self, rows, width, nb="scratch", snapshot=False, reader=None, **extra):
        page, groups, mine = fixture(rows)
        self.app.save_page(nb, 0, json.dumps(page), client="t")
        sc = min(3, 1200 / width)
        crop = dict(x0=0, y0=0, x1=width, y1=640, scale=sc, w=round(width*sc), h=round(640*sc))
        req = dict(ts.send_payload("A", nb), groups=groups, crop=crop,
                   images=dict(crop="data:image/jpeg;base64," + screenshot(crop["w"], crop["h"])))
        req.update(extra)
        sub, text = self.app.save_submission(req, snapshot, reader)
        return self.app.load_submission(sub), self.app.data / "submissions" / sub, text

    def test_click_boundary_identical_delivery_at_and_above_threshold(self):
        rows = [glyph("q", 100, 150, 200, 40, True)]
        def delivery(**extra):
            meta, d, text = self.send(rows, 1000, **extra)
            files = {p.name: p.read_bytes() for p in d.iterdir() if p.suffix in (".png", ".jpg")}
            return ({k: v for k, v in meta.items() if k not in ("id", "created")}, files,
                    text.replace(str(d), "DIR").replace(meta["id"], "ID"))
        baseline = delivery()
        for right in (600, 601):
            self.assertEqual(delivery(viewport=dict(clip=[0, 0, right, 640], s=2, w=1200, h=1280)), baseline)
        meta, files, text = delivery(viewport=dict(clip=[0, 0, 599, 640], s=2, w=1200, h=1280))
        self.assertEqual(set(files) - set(baseline[1]), {"window.png"})
        with Image.open(io.BytesIO(files["window.png"])) as image:
            self.assertEqual(image.size, (1198, 1280))
        self.assertIn("- 窗口（点「AI」时屏幕上的范围）", text)

    def test_fixed_pages_click_replaces_zoom_and_lasso_has_no_window(self):
        ts.make_pdf(self.app.books / "sample.pdf")
        self.app.add_board_page(self.app.books / "sample.pdf")
        rows = [glyph("q", 100, 150, 200, 32, True)]
        vw = dict(clip=[20, 30, 900, 600], s=2, w=1800, h=1200)
        for nb in ("book:sample.pdf", "board"):
            meta, d, text = self.send(rows, 4000, nb, viewport=vw)
            self.assertNotIn("stitch", meta)
            self.assertFalse(list(d.glob("zoom*.png")))
            self.assertIn(str(d / "window.png"), text)
            with Image.open(d / "window.png") as im:
                self.assertEqual(im.size, (1600, 1037))
            self.assertNotIn("window", self.send(rows, 4000, nb, viewport=vw, only=True)[0])

    def test_written_png_retains_neighbouring_ink_and_message_scale(self):
        rows = [glyph("q", 100, 100, 100, 30, True), glyph("n", 20, 350, 100, 30)]
        rows[0][-1]["vw"] = dict(clip=[0, 0, 500, 300], s=2)
        meta, d, text = self.send(rows, 4000)
        tile = meta["stitch"]["tiles"][0]
        # 整页交走 W（2026-12-16）：读图按写字窗口挑，名字是它盖住的组所在的片（g2 整组在窗口里、字够大，也算盖住），不标号
        self.assertIn(f"- 局部 R1、R2（写 g1 时的窗口）：{d / 'local-1.png'}（这张不标编号，", text)
        self.assertEqual(tile["scale"], 2)
        with Image.open(d / tile["file"]) as im:
            self.assertEqual(im.size, (1000, 600))
            self.assertLess(im.crop((698, 210, 703, 250)).convert("L").getextrema()[0], 80)

    def test_multi_page_click_belongs_to_current_page_key(self):
        self.app.add_page("scratch")
        for i in (0, 1):
            page, _, _ = fixture([glyph(str(i), 100, 100, 700, 30)])
            self.app.save_page("scratch", i, json.dumps(page), client="t")
        sub, text, n = self.app.scan("scratch", origin="tablet", viewport_key=self.app.page_key("scratch", 1),
                                     viewport=dict(clip=[20, 100, 420, 400], s=2))
        self.assertEqual(n, 2)
        entries = self.app.load_submission(sub)["pages"]
        self.assertNotIn("window", entries["1"])
        self.assertEqual(entries["2"]["window"]["scale"], 2)
        self.assertEqual(text.count("window.png"), 1)

    def test_send_and_snapshot_use_the_receiving_conversations_baseline(self):
        rows = [glyph("q", 1000, 100, 100, 30, True), glyph("old", 2000, 1000, 100, 30),
                glyph("new", 3000, 2000, 100, 30)]
        key = self.app.page_key("scratch", 0)
        self.app.mark_seen("scratch", {key: 100}, "A")
        self.app.mark_seen("scratch", {key: 1500}, "B")
        for reader, expected in ((None, {"R1": 1, "R2": 2, "R3": 2}),
                                 ("B", {"R1": 3, "R2": 2, "R3": 2}),
                                 ("C", {"R1": 3, "R3": 2})):
            meta, _, _ = self.send(rows, 4000, snapshot=bool(reader), reader=reader)
            self.assertEqual(meta["stitch"]["tiers"], expected)

    def test_small_and_fixed_pages_match_original_file_and_message_lines(self):
        ts.make_pdf(self.app.books / "sample.pdf")
        self.app.add_board_page(self.app.books / "sample.pdf")
        rows = [glyph("x", 500, 100, 100, 40, True)]
        for nb, width, zoom in (("scratch", 1200, False), ("scratch", 2400, True),
                                ("book:sample.pdf", 4000, True), ("board", 4000, True)):
            meta, d, text = self.send(rows, width, nb)
            self.assertNotIn("stitch", meta)
            files = ["crop.jpg", "sheet.png"] + (["zoom.png"] if zoom else [])
            self.assertEqual(sorted(f.name for f in d.iterdir() if f.suffix in (".jpg", ".png")), files)
            expected = [f"- 这一页：{d / 'crop.jpg'}（笔迹旁的灰色编号 g1、g2…… 是笔迹分组；浅灰色是我擦掉的笔迹）",
                        f"- 字帖：{d / 'sheet.png'}（每行笔迹裁出来、统一字高，左边是编号；认字时看这张）"]
            if zoom:
                expected.append(f"- 放大：{d / 'zoom.png'}（这次新写的和还没答的那一块放大了看；只用来看清，box 坐标仍按「这一页」那张图）")
            self.assertEqual(text.split("先用 Read 看这")[1].split("\n\n")[0].splitlines()[1:], expected)
            self.assertNotIn("局部", text)

    def test_large_snapshot_and_send_same_regions_real_images_without_ocr(self):
        rows = [glyph(str(i), 1000 * i, 100 + 720 * i, 300, 32, True) for i in range(6)]
        prev = None
        for snapshot in (False, True):
            meta, d, text = self.send(rows, 4000, snapshot=snapshot)
            self.assertTrue(all("ocr" not in g for g in meta["groups"]))
            p = meta["stitch"]
            if prev:
                self.assertEqual(p["regions"], prev)
            prev = p["regions"]
            # 快照照旧四张带号的局部图；整页交走 W（2026-12-16）：要盖的只有最新写的那个红笔问题（没有书写窗口，退回切块），
            # 一张读图加定位图
            self.assertEqual(len(p["tiles"]), 4 if snapshot else 1)
            self.assertEqual("locator" in p, not snapshot)
            solid = ("R3", "R4", "R5", "R6") if snapshot else ("R6",)  # 总览上实线框 = 有局部图（读图）的片
            self.assertEqual({r for t in p["tiles"] for r in t["regions"]}, set(solid))
            self.assertEqual(meta["sheets"], [{"file": "sheet.png", "groups": ["g1", "g2"]}])
            # 快照照旧列旧局部图没画到的；整页交只有 g6 一张局部图，别的都没有局部图（2026-12-17 用户定改）
            self.assertIn("未答红笔问题只在总览里：g1–g2。" if snapshot else
                          "没有局部图的未答红笔问题：g1–g5（在总览里看；定位图、字帖上有的也看那里）。", text)
            self.assertIn("box 的像素坐标按总览图算", text)
            self.assertNotIn("crop.jpg", text)
            self.assertNotIn("- 放大：", text)
            self.assertFalse(list(d.glob("zoom*.png")))
            with Image.open(d / "overview.png") as ov, Image.open(d / "crop.jpg") as crop:
                self.assertEqual(ov.size, crop.size)
                self.assertGreater(len(ov.getcolors(1_000_000)), 1)
                self.assertEqual(len(crop.getcolors()), 1)
                for r in p["regions"]:
                    x, y = [round(v * meta["crop"]["scale"]) for v in r["clip"][:2]]
                    border = [ov.getpixel((x + dx, y)) for dx in range(9)]
                    self.assertTrue(all(px == (133,)*3 for px in border) if r["id"] in solid
                                    else border[:5] == [(133,)*3]*5 and any(px != (133,)*3 for px in border[5:]))
                # 原图是合成的全白 JPEG，总览在正确的位置画出了提交的红字。
                self.assertTrue(any(r > g+50 for _, (r,g,b) in ov.crop((28,88,54,105)).getcolors(1000)))
            for tile in p["tiles"]:
                with Image.open(d / tile["file"]) as im:
                    self.assertTrue(any(r > g + 50 for _, (r, g, b) in im.convert("RGB").getcolors(im.width * im.height)))
                self.assertIn("- 局部 " + tile["regions"][0], text)

    def test_benchmark_142_groups(self):
        rows = []
        for i in range(142):
            island, j = divmod(i, 18)
            x = 45 + 1460 * (island % 4) + 65 * (j % 6)
            y = 45 + 2770 * (island // 4) + 155 * (j // 6)
            strokes = []
            for k in range(6):
                pts = [(x + k * 8 + 3 * math.sin(n / 3), y + n * 3) for n in range(25)]
                strokes.append(pen(*pts, t=i * 1000 + k, sid=f"{i}-{k}", red=i % 18 == 2))
            rows.append(strokes)
        page, groups, mine = fixture(rows)
        crop = dict(x0=0, y0=0, scale=.25)
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "crop.jpg").write_bytes(base64.b64decode(screenshot(1200, 800)))
            start = time.perf_counter()
            mine = pages.sent_groups(groups, page)
            matched = time.perf_counter()
            plan = stitch.plan(page, groups, mine, crop)
            geometry = time.perf_counter() - matched
            stitch.render(plan, d, crop, page, groups, mine, 1414, None, [])
            sheets, _ = self.app.attach_sheet(inksheet.pick(groups, page, mine),
                                              d / "sheet.png", sheet_ids=set(plan["sheet"]))
            total = time.perf_counter() - start
            self.assertEqual((len(plan["regions"]), len(plan["tiles"]), len(sheets)), (8, 4, 1))
            self.assertLessEqual(total, 1.5)
            print(f"STITCH h={plan['height']:.2f} h*s0={plan['height']*.25:.2f} geometry={geometry:.4f}s total={total:.4f}s")
