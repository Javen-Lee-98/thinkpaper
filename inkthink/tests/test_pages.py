import copy
import json
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageChops

import pages
import prompt
from tests.test_server import make_app, stroke


class BluePaperTest(unittest.TestCase):
    def test_wrapping_preserves_characters_and_boundaries(self):
        examples = ("W 在 [0,1]ⁿ 上凸，灰度不会高于弦（文中叫 endpoint-chord property）",
                    "先前那条“确实重合”答偏了", "「『《【〈e\u0301ₐₓ²⁻¹〉】》』」")
        for source in examples:
            for width in (1, 33, 56, 91, 137, 210):
                with self.subTest(width=width, source=source):
                    lines = pages.wrap_text(source, width, 21)
                    self.assertEqual("".join(lines), source)
                    self.assertFalse(any(s[0] in "ⁿ”）〉】》』」\u0301ₐₓ²⁻¹" or s[-1] in "“（〈【《『「" for s in lines))
        token = "abcdef0123456789" * 5
        lines = pages.wrap_text(token, 48, 21)
        self.assertEqual("".join(lines), token)
        self.assertTrue(all(pages._font().text_length(s, fontsize=21) <= 48 for s in lines))

    def test_notes_draw_at_saved_baselines_and_sizes(self):
        # 旧批注沿用原来的字宽换算；新批注的排版已经乘过倍率，电脑不能再乘一遍。
        for k in (1, 2.6):
            fs, lh = 21 * k, 29 * k
            note = {"type": "note", "lay": {"x": 40, "y": 50, "w": 200, "h": 170, "fs": fs, "lh": lh, "lines": ["first", "second"]}}
            if k != 1:
                note["blueScale"] = k
            before = copy.deepcopy(note)
            with pages.fitz.open() as doc:
                pg, *_ = pages._draw_page(doc, {"ai": [note]}, 300, blank=True)
                spans = [s for b in pg.get_text("dict")["blocks"] for line in b["lines"] for s in line["spans"]]
                self.assertEqual([s["text"] for s in spans], ["first", "second"])
                for i, s in enumerate(spans):
                    self.assertAlmostEqual(s["size"], fs * 0.9, places=3)
                    self.assertAlmostEqual(s["origin"][0], 40)
                    self.assertAlmostEqual(s["origin"][1], 50 + fs + i * lh, places=3)
            self.assertEqual(note, before)

    def test_badge_and_dot_bounds(self):
        for k in (1, 2.6):
            for kind, radius in (("write", 13), ("note", 7)):
                item = {"type": kind, "at": [80, 100], "dot": {"at": [80, 100]}}
                if k != 1:
                    item["blueScale"] = k
                self.assertEqual(pages.ai_box(item), [80-radius*k, 100-radius*k, 80+radius*k, 100+radius*k])
        spread = {"x": 50, "y": 40, "w": 300, "h": 80, "rows": [{"t": "reply", "y": 0, "h": 76, "w": 299}]}
        item = {"type": "write", "spread": spread, "more": [{"text": "follow-up"}]}
        self.assertEqual(pages.ai_box(item), [50, 40, 350, 120])
        item["blueScale"] = 2.6
        self.assertAlmostEqual(pages.ai_box(item)[2], 50 + 299 + (6 + 13 * 2) * 2.6 + 1)

    def test_long_formula_is_visible_clipped_and_ellipsized(self):
        self.check_formula_bounds()

    def test_long_formula_without_a_system_font(self):
        with patch.multiple(pages, NOTE_FONT=None, NOTE_KW={"fontname": "china-s"}, _FONT_OBJ=[]):
            self.check_formula_bounds()

    def test_formula_prefers_breaks_and_uses_largest_fitting_size(self):
        for separator in (" ", "=", "+", "-", ",", "\\"):
            self.assertEqual(pages._formula_lines("abc" + separator + "xyz", 5, len), ["abc", separator + "xyz"])
        tex = "a=b+c-d"
        for size in (14, 12):
            width = pages._font().text_length("公式：" + tex, fontsize=size) + 0.1
            with pages.fitz.open() as doc:
                pg = doc.new_page(width=400, height=100)
                pages._draw_formula(pg, pages.fitz.Point(20, 20), {"w": width, "h": 18}, tex, pages.AI, {})
                spans = [s for b in pg.get_text("dict")["blocks"] for line in b["lines"] for s in line["spans"]]
                self.assertEqual("".join(s["text"] for s in spans), "公式：" + tex)
                self.assertTrue(all(abs(s["size"] - size) < 0.001 for s in spans))

    def check_formula_bounds(self):
        tex = r"\frac{a_{123}}{b_{456}} + " * 12
        lay = {"x": 40, "y": 60, "w": 83, "h": 36, "lines": [tex], "fs": 18, "lh": 36}
        item = {"type": "formula", "tex": tex, "lay": lay}
        before = copy.deepcopy(item)
        with pages.fitz.open() as doc:
            pg, *_ = pages._draw_page(doc, {"ai": [item]}, 250, blank=True)
            text = pg.get_text()
            self.assertIn("公式：", text)
            self.assertIn("…", text)
            self.assertIn("frac", text)
            pix = pg.get_pixmap(alpha=False)
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            bounds = ImageChops.difference(image, Image.new("RGB", image.size, "white")).getbbox()
            self.assertIsNotNone(bounds)
            self.assertTrue(bounds[0] >= 40 and bounds[1] >= 60 and bounds[2] <= 123 and bounds[3] <= 96, bounds)
        self.assertEqual(item, before)

    def test_scan_message_includes_visible_formula_source(self):
        tex = r"\sum_{i=1}^{n} x_i + " * 14
        formula = {"type": "formula", "tex": tex, "id": "f", "lay": {
            "x": 40, "y": 250, "w": 120, "h": 40, "fs": 18, "lh": 40, "lines": [tex]}}
        page = {"ai": [formula], "strokes": [stroke("p", 100, 90, 100)]}
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(tmp)
            app.save_page("scratch", 0, json.dumps(page), client="test")
            _, message, count = app.scan("scratch")
            self.assertEqual(count, 1)
            self.assertIn("这一页之前写回的公式：\n- " + prompt._head(tex), message)
            _, cropped, _ = app.scan("scratch", [1], region=[0, 120])
            self.assertNotIn("之前写回的公式", cropped)
