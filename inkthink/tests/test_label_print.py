"""文档页上的组号（2026-12-10 乙的第 1、2 条）：号由服务画，g 号让开印刷字；贴着印刷字的组哪张图上都不标、算没标上。
10 像素、文档页上由服务画号是暂定。底图是编的：几道黑条当印刷字，一块黑块当插图。"""
import base64
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

import label_room
import pages
import stitch
from tests import py310  # noqa: F401  Python 3.10 的 unittest 没有 enterContext
from tests.test_stitch import glyph, pen, ts
from tests.test_zoom_block import group

W, H = 1380, 800  # 正文 1000 宽、右栏 380；底图高 800（页面坐标和像素 1:1）
BARS = [(100, 100, 900, 120), (100, 200, 900, 220), (100, 266, 900, 286), (100, 560, 600, 700)]
CROP = dict(x0=0, y0=0, x1=W, y1=H, scale=1, w=W, h=H)
VERDICT = dict(id="s1", bbox=[300, 600, 400, 640], ref="x1", text="改为：甲", verdict="yes", on="doc")


def background():
    image = Image.new("RGB", (1000, H), "white")
    draw = ImageDraw.Draw(image)
    for box in BARS:
        draw.rectangle(box, fill="black")
    out = io.BytesIO()
    image.save(out, "JPEG", quality=92)
    return out.getvalue()


def paper():
    """g1 离印刷字远；g2 是印刷字底下的一道红线（贴着）；g3 夹在两行之间、离上下各 14 像素（不算贴着，但号放上下会压字）；
    g4 在右栏里、紧挨着分隔线（分隔线不算印刷字）。"""
    rows = [glyph("a", 100, 500, 420, 30), [pen((150, 126), (250, 127), (350, 126), sid="b", t=5000, red=True)],
            glyph("c", 9000, 450, 236, 12), glyph("m", 13000, 1012, 480, 24)]
    return dict(strokes=sum(rows, [])), [group(i, ss) for i, ss in enumerate(rows, 1)]


def tablet_image(page, bg, crop=CROP):
    """平板交来的那张不带号的图（用产品画法画，存成 JPEG q92，像平板的 toDataURL）。"""
    with tempfile.TemporaryDirectory() as tmp:
        png = Path(tmp) / "t.png"
        pages.render_page(page, str(png), H, bg, [], crop["scale"], [crop[k] for k in ("x0", "y0", "x1", "y1")],
                          pixel_size=(crop["w"], crop["h"]))
        with Image.open(png) as im:
            out = io.BytesIO()
            im.convert("RGB").save(out, "JPEG", quality=92)
    return out.getvalue()


def decode(data):
    with Image.open(io.BytesIO(data)) as im:
        return im.convert("RGB")


def dark(image):
    return image.convert("L").point(lambda v: int(v < 235))


def hits(mask, box):
    _, l, t, r, b = box
    return mask.crop((l, t, r + 1, b + 1)).getbbox() is not None


class PrintedMaskTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bg = background()
        cls.page, cls.groups = paper()
        cls.tablet = decode(tablet_image(cls.page, cls.bg))
        cls.printed = pages.printed_mask(cls.page, H, cls.bg, CROP)

    def test_mask_is_printed_ink_only(self):
        m = self.printed
        self.assertEqual((m.mode, m.size), ("L", (W, H)))
        self.assertEqual(m.getextrema(), (0, 1))
        self.assertEqual(m.getpixel((500, 110)), 1)   # 印刷的一行
        self.assertEqual(m.getpixel((300, 650)), 1)   # 插图
        self.assertEqual(m.getpixel((500, 450)), 0)   # 纸
        self.assertEqual(m.getpixel((500, 240)), 0)   # 笔迹不算（g3 在这里）
        # 右栏的分隔线在平板那张图上是深色的，但不算印刷字
        self.assertTrue(any(self.tablet.convert("L").getpixel((x, 400)) < 235 for x in (999, 1000)))
        self.assertIsNone(m.crop((990, 0, 1011, H)).getbbox())
        self.assertIsNone(pages.printed_mask(self.page, H, None, CROP))

    def test_touching_print(self):
        self.assertEqual(pages.touching_print(self.printed, self.groups, CROP), ["g2"])
        erased = dict(self.groups[1], erased=1)
        self.assertEqual(pages.touching_print(self.printed, [erased, dict(VERDICT), dict(id="P1", bbox=[100, 90, 200, 130])], CROP), [])
        self.assertEqual(pages.touching_print(None, self.groups, CROP), [])

    def spy_layout(self):
        calls, real = [], label_room.layout

        def spy(*args, **kwargs):
            placed = real(*args, **kwargs)
            calls.append(placed)
            return placed
        return calls, patch.object(label_room, "layout", spy)

    def test_labels_avoid_print_and_aside_counts_as_missing(self):
        aside = pages.touching_print(self.printed, self.groups, CROP)
        boxes, image = [], self.tablet.copy()
        calls, spy = self.spy_layout()
        with spy:
            missing = pages.paint_submission_labels(image, self.page, self.groups + [dict(VERDICT)], CROP,
                                                    self.printed, aside, boxes)
        self.assertEqual(missing, ["g2"])
        self.assertEqual(sorted(b[0] for b in boxes), ["g1", "g3", "g4"])
        before = dark(self.tablet)
        for box in boxes:
            self.assertFalse(hits(self.printed, box), box)
            self.assertFalse(hits(before, box), box)
            self.assertLess(image.convert("L").crop((box[1], box[2], box[3] + 1, box[4] + 1)).getextrema()[0], 160)  # 画上了
        # s 号不受印刷遮罩影响：照旧放在插图上，和不给遮罩时一模一样
        s1 = [p for p in calls[0] if p["id"] == "s1"]
        self.assertEqual(len(s1), 1)
        self.assertTrue(hits(self.printed, ["s1", *s1[0]["box"]]))
        calls, spy = self.spy_layout()
        old = []
        with spy:
            old_missing = pages.paint_submission_labels(self.tablet.copy(), self.page, self.groups + [dict(VERDICT)], CROP,
                                                        boxes=old)
        self.assertEqual([p for p in calls[0] if p["id"] == "s1"], s1)
        # 前提：不让印刷字时（改之前），g3 的号压在印刷字上，g2 也标上了
        self.assertEqual(old_missing, [])
        self.assertTrue(hits(self.printed, next(b for b in old if b[0] == "g3")))

    def test_layout_printed_blocks_only_g_labels(self):
        page, groups = self.page, [dict(id=g["id"], bbox=g["bbox"]) for g in self.groups]
        others = [dict(id="s1", bbox=VERDICT["bbox"]), dict(id="P1", bbox=[450, 420, 550, 460])]
        everything = Image.new("L", (W, H), 1)
        free = label_room.layout(groups + others, page["strokes"], [], CROP)
        blocked = label_room.layout(groups + others, page["strokes"], [], CROP, None, everything)
        self.assertEqual([p["id"] for p in blocked], ["s1", "P1"])
        self.assertEqual(blocked, [p for p in free if p["id"] in ("s1", "P1")])

    def test_aside_and_print_on_zoom_and_window_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            clip = [380, 380, 720, 520]
            near = [g for g in self.groups if pages.box_dist(g["bbox"], clip) == 0]
            self.assertEqual([g["id"] for g in near], ["g1"])
            self.assertEqual(pages.render_page(self.page, str(d / "z.png"), H, self.bg, near, 2, clip, zoom=True), [])
            self.assertEqual(pages.render_page(self.page, str(d / "z.png"), H, self.bg, near, 2, clip, zoom=True,
                                               aside=["g1"]), ["g1"])
            tile = dict(clip=clip, scale=2, file="window.png")
            tile = stitch.render_window(tile, d, self.page, self.groups, H, self.bg, [], False, aside=["g1"])
            self.assertEqual(tile["label_missing"], ["g1"])
            # 放大图、整本检测的图（不对齐平板像素的那条路）上 g 号也让开印刷字：g3 在两行之间
            for clip, zoom, want in (([400, 180, 520, 300], True, ["g3"]), ([0, 0, W, H], False, ["g1", "g2", "g3", "g4"])):
                near, boxes = [g for g in self.groups if pages.box_dist(g["bbox"], clip) == 0], []
                self.assertEqual(pages.render_page(self.page, str(d / "z3.png"), H, self.bg, near, 1, clip, zoom=zoom,
                                                   boxes=boxes), [])
                size = (clip[2] - clip[0], clip[3] - clip[1])
                crop = dict(x0=clip[0], y0=clip[1], scale=1, w=size[0], h=size[1])
                printed = pages.printed_mask(self.page, H, self.bg, crop)
                pages.render_page(self.page, str(d / "plain.png"), H, self.bg, [], 1, clip, zoom=True, pixel_size=size)
                with Image.open(d / "plain.png") as im:
                    before = dark(im)
                self.assertEqual(sorted(b[0] for b in boxes), want)
                for box in boxes:
                    self.assertFalse(hits(printed, box), box)
                    self.assertFalse(hits(before, box), box)

    def test_blank_pages_do_not_draw_a_mask(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(pages, "printed_mask", side_effect=AssertionError):
            missing = pages.render_page(self.page, str(Path(tmp) / "b.png"), H, None, self.groups, 1, [0, 0, W, H],
                                        blank=True, pixel_size=(W, H))
        self.assertEqual(missing, [])

    def test_white_page_keeps_the_plain_rule_inside_a_solid_figure(self):
        # 白底的页（整页底图里深色不到一半）一律按「< 235」：一张落在实心插图（100,560)-(600,700) 里面的放大图，
        # 自己整张都是深色，也不换成对比判法——插图里面照旧全算印刷字。
        self.assertFalse(pages.dark_background(self.bg))
        clip = [150, 580, 550, 690]
        crop = dict(x0=clip[0], y0=clip[1], scale=2, w=800, h=220)
        self.assertEqual(pages.printed_mask(self.page, H, self.bg, crop).getextrema(), (1, 1))
        # 写在插图里面的一组：贴着印刷字；放大图上号没地方放（不放进插图里面）
        strokes = glyph("z", 20000, 350, 620, 24)
        inside, page = group(9, strokes), dict(self.page, strokes=self.page["strokes"] + strokes)
        self.assertEqual(pages.touching_print(pages.printed_mask(page, H, self.bg, crop), [inside], crop), ["g9"])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(pages.render_page(page, str(Path(tmp) / "z.png"), H, self.bg, [inside], 2, clip, zoom=True),
                             ["g9"])


# 底色偏深的文档页（照片、彩色幻灯片那样）：整片底色不算印刷字，只算比四周明显深的字（2026-12-10 乙，暂定）。
# 字是已知位置的黑块（像一个个词，高 12 像素），拿这些矩形当标准答案验，不拿判法自己画的遮罩验。
WORDS = [(x, y, x + 21, y + 11) for y, x0, x1 in ((100, 100, 700), (200, 100, 600), (300, 100, 800))
         for x in range(x0, x1, 32)]


def tinted_page():
    """g1 写在第一行字底下（离 7 像素），g2 是第二行字底下的红线：都贴着字；g3、g4 在大片底色上，离字远；
    g5 在右栏里、紧挨着分隔线（底图的边挨着右栏，那一条不算印刷字）。"""
    rows = [glyph("a", 100, 300, 118, 20), [pen((150, 215), (300, 216), (400, 215), sid="b", t=5000, red=True)],
            glyph("c", 5000, 300, 520, 24), glyph("d", 9000, 700, 620, 24), glyph("m", 13000, 1012, 480, 24)]
    return dict(strokes=sum(rows, [])), [group(i, ss) for i, ss in enumerate(rows, 1)]


def tinted_bg(color):
    image = Image.new("RGB", (1000, H), color)
    draw = ImageDraw.Draw(image)
    for box in WORDS:
        draw.rectangle(box, fill="black")
    out = io.BytesIO()
    image.save(out, "JPEG", quality=92)
    return out.getvalue()


class TintedPageTest(unittest.TestCase):
    def check(self, color):
        bg = tinted_bg(color)
        self.assertTrue(pages.dark_background(bg))
        page, groups = tinted_page()
        tablet = decode(tablet_image(page, bg))
        printed = pages.printed_mask(page, H, bg, CROP)
        # (c) 贴着字的算贴着，大片底色上离字远的、右栏里挨着底图边的不算
        aside = pages.touching_print(printed, groups, CROP)
        self.assertEqual(aside, ["g1", "g2"])
        boxes = []
        missing = pages.paint_submission_labels(tablet.copy(), page, groups, CROP, printed, aside, boxes, True)
        # (a) 画上了号：不贴着字的三组都标上
        self.assertEqual(sorted(b[0] for b in boxes), ["g3", "g4", "g5"])
        self.assertEqual(missing, ["g1", "g2"])
        # (b) 没有一个号框和已知的字矩形重叠
        for _, l, t, r, b in boxes:
            for wl, wt, wr, wb in WORDS:
                self.assertFalse(l <= wr and wl <= r and t <= wb and wt <= b, ((l, t, r, b), (wl, wt, wr, wb)))
        # 字的每个矩形都在遮罩里（中间那个像素）
        for wl, wt, wr, wb in WORDS:
            self.assertEqual(printed.getpixel(((wl + wr) // 2, (wt + wb) // 2)), 1, (wl, wt))

    def test_gray_background(self):
        self.check("#dddddd")

    def test_green_background(self):
        self.check("#66cc66")

    def test_dark_blue_background(self):
        self.check("#1e3a8a")

    def test_dark_background(self):
        # 判法按整页底图定：深色占一半以上才算底色偏深
        self.assertFalse(pages.dark_background(background()))
        self.assertTrue(pages.dark_background(tinted_bg("#dddddd")))
        half = Image.new("RGB", (1000, H), "white")
        half.paste((30, 58, 138), (0, 0, 1000, H * 4 // 10))
        out = io.BytesIO()
        half.save(out, "JPEG", quality=92)
        self.assertFalse(pages.dark_background(out.getvalue()))   # 四成是深色照片：白底的页
        half.paste((30, 58, 138), (0, 0, 1000, H * 6 // 10))
        out = io.BytesIO()
        half.save(out, "PNG")
        self.assertTrue(pages.dark_background(out.getvalue()))    # 六成（PNG 也行）
        self.assertFalse(pages.dark_background(None))
        self.assertFalse(pages.dark_background(b"not an image"))

    def test_print_pixels(self):
        # 白底判法就是「< 235」；对比判法在白纸上也一样
        white = Image.new("L", (40, 40), 255)
        white.paste(234, (10, 10, 13, 13))
        white.paste(235, (20, 20, 23, 23))
        for contrast in (False, True):
            m = pages.print_pixels(white, contrast)
            self.assertEqual((m.mode, m.size), ("L", (40, 40)))
            self.assertEqual((m.getpixel((11, 11)), m.getpixel((21, 21)), m.getpixel((5, 5))), (1, 0, 0))
        # 对比判法：整片底色不算；比四周最亮的暗不到 21 的不算
        flat = Image.new("L", (40, 40), 100)
        flat.paste(80, (10, 10, 13, 13))
        flat.paste(79, (25, 25, 28, 28))
        m = pages.print_pixels(flat, True)
        self.assertEqual((m.getpixel((5, 5)), m.getpixel((11, 11)), m.getpixel((26, 26))), (0, 0, 1))
        self.assertEqual(pages.print_pixels(flat, False).getextrema(), (1, 1))
        # 四周 = 上下左右各 7 像素：离亮处 7 像素还算、8 像素就不算（整块深色的里面）；白底判法整块都算
        block = Image.new("L", (40, 40), 255)
        block.paste(0, (10, 10, 30, 30))  # 黑块占 10–29
        m = pages.print_pixels(block, True)
        self.assertEqual((m.getpixel((16, 20)), m.getpixel((17, 20)), m.getpixel((20, 16)), m.getpixel((20, 17)),
                          m.getpixel((23, 20)), m.getpixel((22, 20))), (1, 0, 1, 0, 1, 0))
        self.assertEqual(pages.print_pixels(block, False).getpixel((20, 20)), 1)
        # within：右边 10 列是更亮的右栏（249），底色 221 的边上那一条，不给 within 时算、给了只看底色就不算
        edge = Image.new("L", (40, 40), 221)
        edge.paste(249, (30, 0, 40, 40))
        within = np.zeros((40, 40), bool)
        within[:, :30] = True
        self.assertEqual(pages.print_pixels(edge, True).getpixel((25, 20)), 1)
        self.assertEqual(pages.print_pixels(edge, True, within).getextrema(), (0, 0))


class DocPage:
    """平板在文档页上交不带号的图（unlabeled）：服务在 crop.jpg 上画号。印刷字是 BARS，笔迹是 paper()。"""

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.app = ts.make_app(tmp)
        self.enterContext(patch.object(ts.server.recognize, "AVAILABLE", False))
        doc = ts.fitz.open()
        p = doc.new_page(width=1000, height=H)
        for box in BARS:
            p.draw_rect(ts.fitz.Rect(*box), color=None, fill=(0, 0, 0))
        doc.save(self.app.books / "印刷.pdf")
        doc.close()
        self.nb = "book:印刷.pdf"
        self.page, self.groups = paper()
        self.groups[1]["inSel"] = self.groups[3]["inSel"] = False
        self.app.save_page(self.nb, 0, json.dumps(self.page))
        self.base_h, self.bg = self.app.page_base(self.nb, 0, self.page)
        self.assertEqual(self.base_h, H)

    def request(self, crop=CROP, **extra):
        shot = tablet_image(self.page, self.bg, crop)
        req = dict(ts.send_payload(nb=self.nb), groups=copy.deepcopy(self.groups), sel={k: crop[k] for k in ("x0", "y0", "x1", "y1")},
                   crop=dict(crop), images=dict(crop="data:image/jpeg;base64," + base64.b64encode(shot).decode()),
                   unlabeled=True, verdicts=[dict(VERDICT)])
        req.update(extra)
        return req, shot

    def send(self, req, snapshot=False):
        calls = []
        real = pages.paint_submission_labels

        def spy(image, page, label_groups, crop, printed=None, aside=(), boxes=None, contrast=False):
            calls.append(dict(ids=[g["id"] for g in label_groups], printed=printed is not None, aside=list(aside),
                              size=image.size, contrast=contrast))
            return real(image, page, label_groups, crop, printed, aside, boxes, contrast)
        with patch.object(pages, "paint_submission_labels", spy):
            sid, text = self.app.save_submission(req, snapshot=snapshot)
        d = self.app.data / "submissions" / sid
        return json.loads((d / "meta.json").read_text("utf-8")), d, calls, text


class SwitchOffTest(DocPage, unittest.TestCase):
    def test_switch_off_labels_touching_groups(self):
        # 「贴着印刷字就不标」的开关默认关（2026-12-10 真实页上量了，等用户定）：不判贴着，label_aside 是空的；
        # 贴着印刷字的 g2 照常排号，放得下就标上（号照旧让开印刷字）。这里不碰开关，测的就是默认。
        req, shot = self.request(viewport=dict(clip=[0, 0, 600, 400], s=2))
        meta, d, calls, text = self.send(req)
        self.assertEqual(meta["label_aside"], [])
        self.assertEqual([c["aside"] for c in calls], [[], []])  # 主图、窗口图
        self.assertEqual(sorted(b[0] for b in meta["label_boxes"]), ["g1", "g2", "g3", "g4"])
        self.assertEqual(meta["label_missing"], [])
        self.assertNotIn("g2", meta["window"]["label_missing"])
        self.assertNotIn("没标编号", text)
        printed = pages.printed_mask(self.page, self.base_h, self.bg, CROP)
        for box in meta["label_boxes"]:
            self.assertFalse(hits(printed, box), box)
            self.assertFalse(hits(dark(decode(shot)), box), box)


class MissingBaseTest(DocPage, unittest.TestCase):
    def test_missing_base_still_sends_and_labels(self):
        # 底图取不到（比如推送页的图不在了）：这次交稿照旧交上、照旧画号，只是不让开印刷字。
        # 独立审查找到的：以前这一步没兜底，整次交稿失败，而改之前（平板画号）能交上。开关开着也一样。
        req, shot = self.request()
        with patch.object(pages, "SET_ASIDE_TOUCHING", True), \
                patch.object(type(self.app), "page_base", side_effect=FileNotFoundError("底图不在")):
            meta, d, calls, text = self.send(req)
        self.assertEqual(meta["label_aside"], [])
        self.assertEqual([(c["printed"], c["contrast"], c["aside"]) for c in calls], [(False, False, [])])
        self.assertEqual(sorted(b[0] for b in meta["label_boxes"] if b[0].startswith("g")), ["g1", "g2", "g3", "g4"])
        self.assertNotEqual((d / "crop.jpg").read_bytes(), shot)


class DocSubmissionTest(DocPage, unittest.TestCase):
    """开关开着时：贴着印刷字的组这次交稿哪张图上都不标。"""

    def setUp(self):
        super().setUp()
        # 「贴着印刷字就不标」默认关（等用户定）：这一组测的是开着时的样子，关着的见 SwitchOffTest
        self.enterContext(patch.object(pages, "SET_ASIDE_TOUCHING", True))

    def test_whole_page_send_is_labelled_by_the_server(self):
        req, shot = self.request()
        meta, d, calls, _ = self.send(req)
        # 整页交：所有组和带框的 s 号（和平板一样）
        self.assertEqual(calls[0]["ids"], ["g1", "g2", "g3", "g4", "s1"])
        self.assertTrue(calls[0]["printed"])
        self.assertEqual(meta["label_aside"], ["g2"])
        self.assertEqual(meta["label_missing"], ["g2"])
        self.assertEqual(sorted(b[0] for b in meta["label_boxes"]), ["g1", "g3", "g4"])
        saved = (d / "crop.jpg").read_bytes()
        self.assertNotEqual(saved, shot)
        before, after = decode(shot), decode(saved)
        self.assertEqual(after.size, (W, H))
        printed = pages.printed_mask(self.page, self.base_h, self.bg, CROP)
        for box in meta["label_boxes"]:
            self.assertFalse(hits(printed, box), box)
            self.assertFalse(hits(dark(before), box), box)
            self.assertTrue(hits(dark(after), box), box)

    def test_lasso_and_snapshot_label_only_selected_groups(self):
        req, _ = self.request(only=True)
        meta, _, calls, _ = self.send(req)
        self.assertEqual(calls[0]["ids"], ["g1", "g3"])
        self.assertEqual(sorted(b[0] for b in meta["label_boxes"]), ["g1", "g3"])
        req, _ = self.request()
        meta, _, calls, _ = self.send(req, snapshot=True)
        self.assertEqual(calls[0]["ids"], ["g1", "g3"])
        self.assertEqual(meta["label_missing"], [])

    def test_old_page_without_flag_is_left_alone(self):
        req, shot = self.request(label_missing=["g3"])
        del req["unlabeled"]
        meta, d, calls, text = self.send(req)
        self.assertEqual(calls, [])
        self.assertEqual((d / "crop.jpg").read_bytes(), shot)
        self.assertNotIn("label_boxes", meta)
        self.assertNotIn("label_aside", meta)
        self.assertEqual(meta["label_missing"], ["g3"])
        # 平板报上来没标上的 g3 进对号条（阶段 3），消息里不再列成「没标编号」
        self.assertEqual(meta["label_strips"], [dict(file="label-strips.png", groups=["g3"])])
        self.assertNotIn("没标编号", text)

    def test_window_and_zoom_skip_the_same_groups(self):
        req, _ = self.request(viewport=dict(clip=[0, 0, 600, 400], s=2))
        meta, d, calls, _ = self.send(req)
        self.assertEqual(meta["label_aside"], ["g2"])
        window = [c for c in calls if c["size"] != (W, H)]
        self.assertEqual(len(window), 1)
        self.assertTrue(window[0]["printed"])
        self.assertEqual(window[0]["aside"], ["g2"])
        self.assertIn("g2", meta["window"]["label_missing"])
        self.assertNotIn("g3", meta["window"]["label_missing"])
        # 截图缩小（比例 < 0.75）时出放大图：红笔 g2 要放大，它在放大图上也不标
        small = dict(CROP, scale=.7, w=966, h=560)
        req, _ = self.request(crop=small)
        meta, d, calls, _ = self.send(req)
        self.assertIn("g2", meta["label_aside"])
        self.assertTrue(meta["zooms"])
        zoom = meta["zooms"][0]
        self.assertIn("g2", zoom["groups"])
        self.assertIn("g2", zoom["label_missing"])
        self.assertTrue(all(c["aside"] == meta["label_aside"] for c in calls))

    def test_framed_group_touching_print_is_skipped_on_window(self):
        # 贴着印刷字的 g2 有段落框 P1：主图上照旧标 P1（不受影响），窗口图上不标 g2
        row = dict(pid="P1", group="g2", red=True, text="甲", bbox=self.groups[1]["bbox"], status="已确认", keep=True)
        placed, real = [], label_room.layout

        def spy(groups, strokes, blue, crop, *args):
            out = real(groups, strokes, blue, crop, *args)
            placed.append(((crop["w"], crop["h"]), [p["id"] for p in out]))
            return out
        req, _ = self.request(viewport=dict(clip=[0, 0, 600, 400], s=2))
        with patch.object(ts.server.paragraphs, "table", return_value=[row]), patch.object(label_room, "layout", spy):
            meta, d, calls, _ = self.send(req)
        main = [c for c in calls if c["size"] == (W, H)]
        self.assertEqual(main[0]["ids"], ["g1", "g3", "g4", "P1", "s1"])
        self.assertEqual(meta["label_aside"], ["g2"])
        self.assertNotIn("g2", meta["label_missing"])
        self.assertIn("P1", next(ids for size, ids in placed if size == (W, H)))
        self.assertIn("g2", meta["window"]["label_missing"])

    def test_one_rule_for_every_image_of_a_send(self):
        # 判法只由整页底图定：白底的书页上主图、窗口图、放大图都按「< 235」，底色偏深的书页上都用对比判法
        req, _ = self.request(viewport=dict(clip=[0, 0, 600, 400], s=2))
        _, _, calls, _ = self.send(req)
        self.assertEqual(len(calls), 2)
        self.assertFalse(any(c["contrast"] for c in calls))
        doc = ts.fitz.open()
        p = doc.new_page(width=1000, height=H)
        p.draw_rect(p.rect, color=None, fill=(221 / 255,) * 3)
        for box in WORDS:
            p.draw_rect(ts.fitz.Rect(*box), color=None, fill=(0, 0, 0))
        doc.save(self.app.books / "底色.pdf")
        doc.close()
        self.nb = "book:底色.pdf"
        self.page, self.groups = tinted_page()
        self.app.save_page(self.nb, 0, json.dumps(self.page))
        self.base_h, self.bg = self.app.page_base(self.nb, 0, self.page)
        self.assertTrue(pages.dark_background(self.bg))
        for crop, extra in ((CROP, dict(viewport=dict(clip=[0, 0, 600, 400], s=2))), (dict(CROP, scale=.7, w=966, h=560), {})):
            req, _ = self.request(crop=crop, **extra)
            meta, _, calls, _ = self.send(req)
            self.assertEqual(len(calls), 2)  # 主图和窗口图，或主图和放大图
            self.assertTrue(all(c["contrast"] for c in calls))
            self.assertEqual(meta["label_aside"], ["g1", "g2"])
            self.assertEqual(sorted(b[0] for b in meta["label_boxes"]), ["g3", "g4", "g5"])
        self.assertTrue(meta["zooms"])


if __name__ == "__main__":
    unittest.main()
