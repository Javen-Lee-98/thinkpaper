from collections import Counter
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image, ImageChops
import pages
import pdfsave
import server
from tests.proptools import integers, property_test, stroke, towards
from tests import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上


class Render(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        if self._testMethodName in ("test_figure_under_ink", "test_pdf_stamp_under_ink"):
            self.figure = "0123456789abcdef.png"
            Image.new("RGB", (32, 32), (225, 65, 55)).save(self.root/self.figure)
            self.enterContext(patch.object(pages, "FIG_DIR", self.root))
        if self._testMethodName == "test_long_formula_stays_inside_its_box":
            # 专测裁框；内置中文字体的相同字符串和字号只需量一次。
            font = pages.fitz.Font("cjk")
            metrics = SimpleNamespace(text_length=lru_cache(maxsize=4096)(font.text_length))
            self.enterContext(patch.multiple(pages, NOTE_FONT="china-s", NOTE_KW={"fontname": "china-s"},
                                             _FONT_OBJ=[metrics]))
            self.formulas = self.enterContext(pages.fitz.open())

    @property_test(61000, integers((20, 80), (15, 60), (20, 54), (4, 9)))
    def test_figure_under_ink(self, x, y, side, width):
        """图上画的笔应该看得见，旁边仍能看到原图。9b5cca3。变图框、横线的位置及笔宽，取实际 PDF 像素。"""
        cy = y + side//2
        page = dict(strokes=[stroke("s", [(x-3, cy), (x+side+3, cy)], width=width)],
                    ai=[dict(type="figure", img=self.figure, fig=dict(x=x, y=y, w=side, h=side))])
        with pages.fitz.open() as doc:
            pg = pages._draw_page(doc, page, 200)[0]
            pix = pg.get_pixmap(clip=pages.fitz.Rect(x, y, x+side, y+side))
            self.assertEqual(pix.pixel(side//2, 2), (225, 65, 55))
            self.assertLess(max(pix.pixel(side//2, side//2)), 90)

    @unittest.expectedFailure
    @property_test(62000, integers((12, 60), (0, 30)), shrink=towards(12, 0))
    def test_pdf_stamp_under_ink(self, side, offset):
        """写回原 PDF 时，墨迹也应盖在附图上面。待定表 C 337。用空 PDF 写真实图章和一笔墨，变图框大小、位置。修好时去掉 expectedFailure。"""
        # seed=62000；最简一页、一笔、一图章（side=12, offset=0）。
        x = 40+offset
        y = 50
        cy = y+side//2
        page = dict(strokes=[stroke("s", [(x-3, cy), (x+side+3, cy)], width=5)],
                    ai=[dict(type="figure", img=self.figure, fig=dict(x=x, y=y, w=side, h=side))])
        with pages.fitz.open() as doc:
            pg = doc.new_page(width=1000, height=500)
            stats = Counter()
            pdfsave._write_page(pg, page, stats, "synthetic")
            self.assertEqual((stats["ink"], stats["marks"]), (1, 1))
            pix = pg.get_pixmap(clip=pages.fitz.Rect(x, y, x+side, y+side))
            self.assertLess(max(pix.pixel(side//2, side//2)), 90)

    @property_test(63000, integers((30, 80), (28, 70), (4, 9), (0, 1)))
    def test_label_never_whitens_neighbour(self, x, y, width, red):
        """给一组加组号，不能把它上方别人写的一笔涂白。324718b。变两组笔的位置、宽、色，比有号无号两张图。"""
        g = stroke("g", [(x, y), (x+3, y+15)])
        box = pages.stroke_box(g)
        other = stroke("other", [(x-5, y-8), (x+35, y-8)], width=width, red=red)
        page = dict(strokes=[g, other])
        png = str(self.root/"page.png")
        args = dict(scale=1, clip=[0, 0, 150, 120], blank=True)
        labels = [dict(id="g1", bbox=box)]
        # 空白边缘位置由渲染器决定。比较邻笔整段中心线，避免把抗锯齿边缘当作压字。
        def strip(groups):
            pages.render_page(page, png, 140, label_groups=groups, **args)
            with Image.open(png) as im:
                return [im.getpixel((i, y-8)) for i in range(x-3, x+32)]
        before, after = strip([]), strip(labels)
        self.assertTrue(all(c[2] < 105 for c in before))
        self.assertTrue(all(b[2] <= a[2]+2 for a, b in zip(before, after)), (before, after))

    @property_test(64000, integers((1, 12), (1, 7), (3, 16), (0, 3)))
    def test_wrap_keeps_paired_characters(self, repetitions, columns, size, style):
        """蓝字折行不丢字符，不把闭引号、附标或上标挤到下一行开头。09c0b4f。变字符组合、重复数、行宽和字号。"""
        atoms = ("“甲”乙", "甲ⁿ乙", "e\u0301和", "【甲】乙")
        text = atoms[style]*repetitions
        lines = pages.wrap_text(text, columns*size, size)
        self.assertEqual("".join(lines), text)
        self.assertFalse(any(line.startswith(("”", "ⁿ", "\u0301", "】")) or line.endswith(("“", "【")) for line in lines), lines)

    @property_test(65000, integers((63, 70), (3, 18), (0, 4)))
    def test_full_text_push_has_ink(self, count, length, start):
        """推满一页的文本仍有正文，最后一行也画出来。3150d89，计划第 105 行。变行数、行长和文字。"""
        app = object.__new__(server.App)  # 只走本地排版入口，不启动 App 的服务和后台线程。
        app.data = self.root/"synthetic"
        app.file_lock, app.pdf_lock = Lock(), Lock()
        src = self.root/"words.txt"
        lines = [f"{i} " + "甲乙丙丁戊"[start]*length for i in range(count)]
        src.write_text("\n".join(lines), encoding="utf-8")

        class PageReady(Exception):
            pass

        # 在正式推页入口完成排版、开始转 PNG 的边界取真实 PDF 正文；每行的序号防止截掉尾部。
        def capture(pg, **kwargs):
            raise PageReady(pg.get_text())

        (app.data/"notebooks"/"board").mkdir(parents=True, exist_ok=True)
        with patch.object(pages.fitz.Page, "get_pixmap", capture), self.assertRaises(PageReady) as result:
            app.add_board_page(src)
        text = "".join(str(result.exception).split())
        for line in lines:
            self.assertIn("".join(line.split()), text)

    @property_test(66000, integers((0, 25), (65, 120), (29, 44), (4, 9)))
    def test_long_formula_stays_inside_its_box(self, offset, width, height, repeats):
        """蓝字公式太长时仍能看见，所有字都在给它的框里。09c0b4f。变公式长度、矩形大小和位置，查实际 PDF 着色范围。"""
        x, y = 15+offset, 20
        tex = "a_{123}=x+"*repeats
        lay = dict(x=x, y=y, w=width, h=height, lines=[tex], fs=18, lh=36)
        page = {"ai": [dict(type="formula", tex=tex, lay=lay)]}
        pg, _, _, ox, oy = pages._draw_page(self.formulas, page, 130, blank=True)
        pix = pg.get_pixmap()
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        bbox = ImageChops.difference(im, Image.new("RGB", im.size, "white")).getbbox()
        self.assertIsNotNone(bbox)
        l, t, r, b = bbox
        self.assertTrue(x+ox <= l < r <= x+ox+width and y+oy <= t < b <= y+oy+height, bbox)

    @unittest.expectedFailure
    @property_test(67000, integers((1, 15), (1, 15)), shrink=towards(1, 1))
    def test_exported_fraction_hides_tex_commands(self, top, bottom):
        """导出页上的分式应看得到，读者不用读反斜杠命令。待定表 C 195。生成两个正整数的单个分式，检查实际导出的公式区域。修好时去掉 expectedFailure。"""
        # seed=67000；一项分式 \frac{1}{1}，文档仍会印出 frac。
        tex = rf"\frac{{{top}}}{{{bottom}}}"
        lay = dict(x=20, y=20, w=250, h=75, lines=[tex], fs=18, lh=36)
        with pages.fitz.open() as doc:
            pg = pages._draw_page(doc, {"ai": [dict(type="formula", tex=tex, lay=lay)]}, 140, blank=True)[0]
            box = pages.fitz.Rect(20, 20, 270, 95)
            pix = pg.get_pixmap(clip=box)
            self.assertLess(min(pix.samples), 200)
            self.assertNotIn("frac", pg.get_text(clip=box))
