import unittest

import inksheet
import relations
from tests.proptools import integers, property_test, stroke, towards
from tests.test_relations import Paper


def fraction(width, height, gap, x=0, y=0):
    # 一笔分子、一笔分数线、一笔分母。分子和分母在横线中间。
    mid = x + width / 2
    return [stroke("a", [(mid, y-gap-height), (mid+2, y-gap)]),
            stroke("bar", [(x, y), (x+width, y)]),
            stroke("b", [(mid, y+gap), (mid+2, y+gap+height)])]


class Inksheet(unittest.TestCase):
    @property_test(21000, integers((12, 61), (8, 18), (4, 8), (-80, 80), (-90, 90)))
    def test_fraction_one_cell(self, width, h, gap, x, y):
        """分子、短分数线和分母须出现在同一格。171dda4。变横线长、字高、上下间隙和位置。"""
        rows = inksheet.lines(fraction(width, h, gap, x, y))
        self.assertEqual([sorted(s["id"] for s in row) for row in rows], [["a", "b", "bar"]])

    @property_test(22000, integers((62, 130), (8, 18), (4, 8)), shrink=towards(62, 8, 4))
    def test_long_fraction_one_cell(self, width, h, gap):
        """长分数线的分子分母也应在同一格。变横线长度、字高与间隙。"""
        # seed=22000；最简三笔（宽 62、高 8、间隔 4），含笔宽的线框长 64。
        self.assertEqual(len(inksheet.lines(fraction(width, h, gap))), 1)

    @property_test(23000, integers((3, 7), (7, 18), (9, 22), (0, 1)))
    def test_small_writing_has_white_gap(self, width, height, gap, red):
        """字帖放大小字，两竖笔间有白缝，48 像素字高中两笔合计最多占 10 列。c9d7ac8。变笔宽、竖笔高、笔距和墨色。"""
        # 原纸上两条笔的实体之间有空隙；字帖若过度加粗，两笔将粘起来。
        ss = [stroke(str(x), [(x, 0), (x, height)], width=width, red=red) for x in (0, gap)]
        im = inksheet.cell(ss)
        row = [im.getpixel((x, im.height // 2)) != (255, 255, 255) for x in range(im.width)]
        runs = sum(on and (i == 0 or not row[i-1]) for i, on in enumerate(row))
        self.assertEqual(runs, 2)
        # 可见宽度含两侧的半覆盖像素，48 像素字高的一笔最多占 5 列。
        self.assertLessEqual(sum(row), 10)

    @property_test(24000, integers((12, 60), (5, 30), (0, 1)))
    def test_oblique_edges_keep_partial_coverage(self, dx, dy, red):
        """斜笔边缘能看见半覆盖的像素。c9d7ac8。变斜率、长度和颜色。"""
        im = inksheet.cell([stroke("s", [(0, 0), (dx, dy)], red=red)])
        colors = {color for _, color in im.getcolors()}
        ink = inksheet.RED if red else inksheet.BLACK
        self.assertIn(ink, colors)
        self.assertTrue(colors - {ink, (255, 255, 255)})

    @property_test(25000, integers((2, 5), (10001, 30000), (0, 1), (0, 12)))
    def test_join_up_to_five_words_after_pause(self, count, pause, red, gap):
        """三十秒内同一行接着写的最多五组，能放在一起认。71e97c7。变组数、暂停、笔色、字距。"""
        p = Paper()
        for i in range(count):
            p.word(i * (34 + gap), 80, red=red, t=1000 + i * (pause + 44))
        ranked = list(p.strokes.items())
        self.assertEqual([ids for ids, _ in inksheet.join_chains(p.groups, ranked, layout=relations.page_layout(p.groups, p.strokes))], [list(p.strokes)])
