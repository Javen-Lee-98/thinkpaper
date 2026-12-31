"""合成大页走单页交稿，只用临时本子。Windows 候选在单元测试里由固定读法代替。"""
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_server as ts
from test_inksheet import glyph, pen

import inksheet
import pages
import prompt
import recognize
import relations
from PIL import Image
from tools import replay


def group(i, strokes):
    box = pages.stroke_box(strokes[0])
    for s in strokes[1:]:
        box = pages.union(box, pages.stroke_box(s))
    return dict(id=f"g{i}", ids=[s["id"] for s in strokes], bbox=list(map(round, box)), n=len(strokes),
                erased=0, t0=min(s["t0"] for s in strokes), t1=max(map(pages.stroke_t1, strokes)),
                inSel=True, red=strokes[0].get("c") == "r")


class ZoomSubmissionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = ts.make_app(temp.name)
        disable = patch.object(recognize, "AVAILABLE", False)
        disable.start()
        self.addCleanup(disable.stop)
        self.old = glyph("old", 100, 80, 80, 25)

    def send(self, rows, scale=.33, target="A", snapshot=False, **extra):
        gs = [group(i, row) for i, row in enumerate(rows, 1)]
        page = dict(strokes=sum(rows, []), h=max(1414, max(g["bbox"][3] for g in gs) + 250),
                    xw=max(0, max(g["bbox"][2] for g in gs) + 250 - 1000))
        self.app.save_page("scratch", 0, json.dumps(page), client="t")
        req = dict(ts.send_payload(target=target), groups=gs, crop=dict(scale=scale), **extra)
        sub, _ = self.app.save_submission(req, snapshot=snapshot)
        directory = self.app.data / "submissions" / sub
        meta = self.app.load_submission(sub)
        if not snapshot:
            self.app.mark_submission_seen(meta, target)
        return meta, (directory / "message.txt").read_text("utf-8"), directory

    def test_same_clip_scales_to_character_height_and_pixels_are_red(self):
        results = []
        for size in (20, 42):
            with self.subTest(size=size):
                # 两根长线固定组的外框，两次只变字高。
                letters = glyph("q", 2000, 3010, 3000, size, red=True)
                row = letters + [pen((2980, y), (3120, y), sid=str(y), t=3000, red=True) for y in (2980, 3060)]
                meta, text, directory = self.send([self.old, row], target=str(size))
                zoom, = meta["zooms"]
                x0, y0, x1, y1 = group(2, row)["bbox"]
                self.assertEqual(zoom["clip"], [x0 - 150, y0 - 150, x1 + 150, y1 + 150])
                self.assertEqual((zoom["file"], zoom["groups"]), ("zoom.png", ["g2"]))
                scale = zoom["scale"]
                self.assertAlmostEqual(scale, 44 / ((size + 2 * letters[0]["w"]) * 1.3))
                with Image.open(directory / "zoom.png") as im:
                    x = round((3010 - zoom["clip"][0]) * scale)
                    y = round((3000 + size / 2 - zoom["clip"][1]) * scale)
                    r, g, b = im.convert("RGB").getpixel((x, y))
                    self.assertGreater(r - max(g, b), 70)
                self.assertIn("先用 Read 看这三张图", text)
                self.assertIn(f"- 放大：{directory / 'zoom.png'}", text)
                self.assertLess(text.index("- 字帖："), text.index("- 放大："))
                self.assertIn("box 坐标仍按「这一页」", text)
                results.append((zoom["clip"], scale))
        self.assertEqual(results[0][0], results[1][0])
        self.assertGreater(results[0][1], results[1][1])

    def test_normal_scale_and_snapshot_omit_zoom(self):
        for scale, snapshot in ((.75, False), (.32, True)):
            with self.subTest(scale=scale):
                meta, text, directory = self.send([glyph("q", 60, 300, 400, 25, red=True)], scale, snapshot=snapshot)
                self.assertFalse(meta.get("zooms"))
                self.assertFalse(list(directory.glob("zoom*.png")))
                self.assertNotIn("- 放大：", text)
                self.assertIn("看这两张图", text)

    def test_old_blank_paper_and_zoom_include_live_ink_past_edge(self):
        page = json.loads((Path(__file__).parent / "fixtures" / "ink_past_edge.json").read_text("utf-8"))
        self.assertEqual(pages.paper_rect(page, 1414, blank=True), [-392, -282, 4937, 1414])
        self.assertEqual(pages.paper_rect(dict(page, strokes=self.old), 1414, blank=True), [0, 0, 4380, 1414])
        page.pop("rev")
        self.app.save_page("scratch", 0, json.dumps(page), client="t")
        red = group(3, page["strokes"][2:4])
        req = dict(ts.send_payload(target="A"), groups=[red], crop=dict(scale=.25))
        sub, _ = self.app.save_submission(req)
        zoom, = self.app.load_submission(sub)["zooms"]
        self.assertEqual(zoom["groups"], ["g3"])
        self.assertEqual(zoom["clip"], [red["bbox"][0] - 150, red["bbox"][1] - 150,
                                        4937, red["bbox"][3] + 150])

    def test_two_highest_priority_blocks_with_nearby_context_labels(self):
        rows = [glyph("a", 100, 200, 200, 20, True), glyph("b", 10100, 1400, 1500, 20, True),
                glyph("old", 22000, 3060, 3000, 20), glyph("c", 33000, 3100, 3000, 20, True)]
        meta, text, directory = self.send(rows)
        self.assertEqual([(z["file"], z["groups"]) for z in meta["zooms"]],
                         [("zoom.png", ["g3", "g4"]), ("zoom-2.png", ["g2"])])
        self.assertEqual(sorted(p.name for p in directory.glob("zoom*.png")), ["zoom-2.png", "zoom.png"])
        self.assertEqual(text.count("- 放大："), 2)
        self.assertIn("看这四张图", text)

    def test_only_new_black_for_same_conversation(self):
        first, _, _ = self.send([self.old])
        self.assertFalse(first.get("zooms"))
        new = glyph("b", 5000, 3100, 3000, 20)
        rows = [self.old, new]
        other, _, _ = self.send(rows, target="B")
        self.assertFalse(other.get("zooms"))
        meta, _, _ = self.send(rows)
        zoom, = meta["zooms"]
        self.assertEqual(zoom["groups"], ["g2"])
        self.assertGreater(zoom["clip"][0], 2800)
        unchanged, text, directory = self.send(rows)
        self.assertFalse(unchanged.get("zooms"))
        self.assertNotIn("- 放大：", text)
        self.assertFalse(list(directory.glob("zoom*.png")))

    def test_old_red_underline_stops_pulling_a_zoom(self):
        """这个对话看过的红色下划线（一直标着还要回答）不再拉出放大图；新画的、新写的照算。"""
        line = [pen((200, 300), (700, 300), sid="u", t=1000, red=True)]
        first, _, _ = self.send([self.old, line])
        self.assertEqual([z["groups"] for z in first["zooms"]], [["g2"]])  # 第一次交给这个对话：记号也算
        again, text, _ = self.send([self.old, line])
        self.assertFalse(again.get("zooms"))
        self.assertNotIn("- 放大：", text)
        word = glyph("q", 9000, 3100, 3000, 20, red=True)
        meta, _, _ = self.send([self.old, line, word])
        zoom, = meta["zooms"]
        self.assertEqual(zoom["groups"], ["g3"])  # 只有新写的那句，不把远处的旧下划线一起框进来
        mark = [pen((2900, 1200), (3300, 1200), sid="v", t=20000, red=True)]
        meta, _, _ = self.send([self.old, line, word, mark])
        self.assertIn(["g4"], [z["groups"] for z in meta["zooms"]])  # 新画的线照样放大

    def test_connected_blocks_clamp_and_skip_insufficient_gain(self):
        ranked = [(f"g{i}", self.old) for i in range(8)]
        boxes = {gid: [i * 300, -60, i * 300 + 50, -40] for i, (gid, _) in enumerate(ranked)}
        paper = [-100, -100, 3000, 3000]
        (clip, scale), = inksheet.zoom_blocks(ranked, boxes, paper, .3)
        self.assertEqual(clip, [-100, -100, 2300, 110])
        self.assertAlmostEqual(scale, 1600 / 2400)
        self.assertFalse(list(inksheet.zoom_blocks(ranked, boxes, paper, .5)))

    def test_capped_png_is_exactly_1600_pixels(self):
        rows = [glyph(str(i), i * 15000, 254 + i * 301, 440, 22, True) for i in range(8)]
        meta, _, directory = self.send(rows)
        zoom, = meta["zooms"]
        self.assertEqual(len(zoom["groups"]), 8)
        self.assertAlmostEqual((zoom["clip"][2] - zoom["clip"][0]) * zoom["scale"], 1600)
        with Image.open(directory / zoom["file"]) as im:
            self.assertEqual(max(im.size), 1600)

    def test_zoom_sheet_and_recognition_start_together(self):
        ready = threading.Barrier(3, timeout=5)

        def synchronize(fn):
            def work(*args, **kwargs):
                ready.wait()
                return fn(*args, **kwargs)
            return work

        with patch.object(self.app, "attach_reco", synchronize(self.app.attach_reco)), \
             patch.object(self.app, "attach_sheet", synchronize(self.app.attach_sheet)), \
             patch.object(self.app, "attach_zooms", synchronize(self.app.attach_zooms)):
            meta, _, _ = self.send([glyph("q", 2000, 3000, 3000, 25, True)])
        self.assertEqual(len(meta["zooms"]), 1)

    def test_replay_counts_zoom_once_and_accepts_old_manifest(self):
        q = glyph("q", 2000, 3000, 3000, 25, True)
        meta, _, directory = self.send([self.old, q])
        data = self.app.data.resolve()  # tools/replay.py 照服务的拼法重拼（2026-12-15 改写），放大图按 meta 的 zooms 算
        current, = replay.collect(data, self.app.books)["recs"]
        self.assertTrue(current["same"])
        self.assertEqual([i["kind"] for i in current["images"]].count("放大图"), 1)
        zoom, = meta.pop("zooms")
        (directory / "meta.json").write_text(json.dumps(meta), "utf-8")
        res = replay.collect(data, self.app.books)
        old, = res["recs"]
        self.assertFalse(res["errors"])
        self.assertEqual(len(current["images"]) - len(old["images"]), 1)
        self.assertEqual(sum(i["tok"] for i in current["images"]) - sum(i["tok"] for i in old["images"]),
                         replay.image_tokens(directory / zoom["file"]))

    def test_multi_page_send_shares_fifteen_joins_and_has_no_zoom(self):
        self.app.add_page("scratch")
        for page_no in range(2):
            ss = []
            for i in range(18):
                # 两页的笔编号要不同（真实的笔编号不会重复）：一模一样的笔会命中上一页交稿时存下的读法，就测不到两页共用合认名额。
                ss.extend(glyph(f"{page_no}-{i}", 5000*i, 100 + 49*(i % 2), 100 + 240*(i//2), 24, red=page_no == 0))
            self.app.save_page("scratch", page_no, json.dumps(dict(strokes=ss, h=2400)), client="t")
        counts = []

        def fake(candidates, split_lines=None, *, joined=()):
            counts.append(len(joined))
            reads = {gid: {"text": ["字"], "lang": "zh"} for gid, _ in candidates}
            reads.update({ids: {"text": ["合读"], "lang": "zh"} for ids, _ in joined})
            return reads

        with patch.object(recognize, "AVAILABLE", True), patch.object(recognize, "recognize_lang", fake):
            sub, text, n = self.app.scan("scratch", [1, 2], target="A", origin="tablet")
        self.assertEqual(n, 2)
        self.assertEqual(counts, [9, 6])
        self.assertEqual(text.count("连起来认："), 15)
        self.assertNotIn("- 放大：", text)
        self.assertFalse(list((self.app.data / "submissions" / sub).glob("*zoom*.png")))


class JoinTest(unittest.TestCase):
    def rows(self, dx=0, dy=0, pause=2000, red=False):
        a = glyph("a", 100, 100, 100, 24) + glyph("b", 300, 130, 100, 24)
        a += [pen((80, 132), (270, 132), sid="bar", t=500)]
        t = max(map(pages.stroke_t1, a)) + pause
        b = sum((glyph(str(i), t + 200*i, 160 + dx + 30*i, 100 + dy, 24, red) for i in range(3)), [])
        return [a[::-1], b[::-1]]

    def chains(self, rows):
        gs = [group(i, row) for i, row in enumerate(rows, 1)]
        mine = {g["id"]: row for g, row in zip(gs, rows)}
        ranked = inksheet.priority(gs, mine, text_only=True)
        return inksheet.join_chains(gs, ranked, layout=relations.page_layout(gs, mine))

    def test_adjacent_words_drop_underline_and_restore_order(self):
        rows = self.rows()
        (ids, ss), = self.chains(rows)
        self.assertEqual(ids, ["g1", "g2"])
        self.assertEqual(ss, sorted([s for s in sum(rows, []) if s["id"] != "bar"], key=lambda s: s["t0"]))

    def test_reject_each_mismatch(self):
        for kwargs in (dict(red=True), dict(dy=90), dict(dx=240)):
            with self.subTest(**kwargs):
                self.assertEqual(self.chains(self.rows(**kwargs)), [])
        # 版面用含划线的块外框量空隙；左右次序也按位置。
        for dx, refs in ((90, ["g1", "g2"]), (-100, ["g2", "g1"])):
            with self.subTest(dx=dx):
                self.assertEqual([ids for ids, _ in self.chains(self.rows(dx=dx))], [refs])

    def test_pause_up_to_thirty_seconds_joins(self):
        # 2026-11-27 放宽：停顿 10 秒以上、30 秒以内的也拼（原来 10 秒以内）
        for pause in (12000, 30000):
            with self.subTest(pause=pause):
                self.assertEqual([ids for ids, _ in self.chains(self.rows(pause=pause))], [["g1", "g2"]])

    def test_six_groups_stop_at_five(self):
        rows = [glyph(str(i), 2000*i, 100 + 32*i, 100, 24) for i in range(6)]
        self.assertEqual([ids for ids, _ in self.chains(rows)], [["g1", "g2", "g3", "g4", "g5"]])

    def test_limit_uses_priority_and_off_line_marks_do_not_break_a_chain(self):
        rows = [glyph(str(i), 2000*i, 100 + 32*(i % 2), 100 + 90*(i//2), 24) for i in range(34)]
        chains = self.chains(rows)
        self.assertEqual(len(chains), 15)
        self.assertEqual((chains[0][0], chains[-1][0]), (["g33", "g34"], ["g5", "g6"]))
        rows = self.rows()
        rows.insert(1, [pen((500, 500), (700, 500), t=1000)])
        self.assertEqual([refs for refs, _ in self.chains(rows)], [["g1", "g3"]])

    def test_join_adds_only_new_reading_on_the_last_group(self):
        rows = self.rows()
        single = {"g1": {"text": ["存在"], "lang": "zh"}, "g2": {"text": ["重叠"], "lang": "zh"}}
        for top in ("存在直线吗", "存在重叠"):
            with self.subTest(top=top):
                gs = [group(i, row) for i, row in enumerate(rows, 1)]
                joined = {"text": [top, "存在直线么"], "lang": "zh"}
                with patch.object(recognize, "AVAILABLE", True), patch.object(recognize, "recognize_lang",
                        return_value={**single, ("g1", "g2"): joined}) as recog:
                    with tempfile.TemporaryDirectory() as tmp:
                        ts.make_app(tmp).attach_reco("scratch", 0, gs, page={"strokes": sum(rows, [])}, join_limit=15)
                self.assertEqual(recog.call_args.kwargs["joined"], [(("g1", "g2"), self.chains(rows)[0][1])])
                self.assertNotIn("reco_join", gs[0])
                self.assertEqual([g["reco"] for g in gs], [["存在"], ["重叠"]])
                self.assertEqual(gs[1].get("reco_join"), {**joined, "with": ["g1"]} if top == "存在直线吗" else None)
                for process in (True, False):
                    line = next(s for s in prompt.build_timeline(gs, 20000, process).splitlines() if s.startswith("g2｜"))
                    self.assertEqual("和 g1 连起来认" in line, top == "存在直线吗")
                    if top == "存在直线吗":
                        self.assertTrue(line.endswith("｜和 g1 连起来认：「存在直线吗」（或：存在直线么）"))
