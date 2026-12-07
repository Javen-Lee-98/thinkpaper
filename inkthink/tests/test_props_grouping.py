import math
import unittest

import pages
from tests.proptools import integers, property_test, stroke, towards, word


def members(strokes):
    return [tuple(s["id"] for s in row) for _, row in pages.group_strokes(strokes)]


class Grouping(unittest.TestCase):
    @property_test(11000, integers((3, 9), (3, 8), (16, 40), (1900, 14800), (0, 1)))
    def test_word_after_pause(self, n, m, h, pause, color):
        """同一行挨着写的两个词，中途停一会仍是同一组。df775af。变两段字数、字高、停顿、笔色。"""
        left = word("a", 0, 0, n, h, red=color)
        right = word("b", n * .62 * h, 0, m, h, t=left[-1]["t0"] + 15 + pause, red=color)
        self.assertEqual(members(left + right), [tuple(s["id"] for s in left + right)])

    @property_test(12000, integers((3, 9), (16, 40), (0, 90), (31, 220), (0, 1)))
    def test_dot_returns_to_word(self, n, h, where, seconds, color):
        """另起一行再回来补点，点仍属于原字。df775af。变行长、字高、补在哪个字、隔几秒及笔色。"""
        upper = word("u", -30, -20, n, h, red=color)
        lower = word("l", -30, -20 + 4 * h, n, h, t=9000, red=color)
        point = upper[where % n]["pts"][0]
        dot = stroke("dot", [(point[0], point[1] - 2)], t=10000 + 1000 * seconds, red=color)
        self.assertEqual(members(upper + lower + [dot]),
                         [tuple(s["id"] for s in upper) + ("dot",), tuple(s["id"] for s in lower)])

    @property_test(13000, integers((4, 9), (13, 32), (-20, 60), (1, 4), (0, 1)))
    def test_underline_has_own_group(self, n, h, x, gap, red):
        """紧接着画在整行字脚下的线要能单独指到。c9d7ac8。变字数、字高、间隙、方向原点和颜色。"""
        row = word("a", x, 20, n, h, red=red)
        y = 20 + h + 2 + gap
        bar = stroke("line", [(x - h, y), (x + n * h, y)], t=row[-1]["t0"] + 100, red=red)
        self.assertEqual(members(row + [bar]), [tuple(s["id"] for s in row), ("line",)])

    @property_test(14000, integers((-300, 300), (-300, 300), (1, 20), (1, 20), (1, 4)),
                   shrink=towards(-300, -300, 1, 1, 1))
    def test_half_unit_boxes_match_tablet(self, x, y, w, h, pen):
        """组框落在半个单位处时，电脑和平板朝同一边取整。324718b。变正负原点、长宽和笔宽。"""
        s = stroke("s", [(x + .5, y + .5), (x + w + .5, y + h + .5)], width=pen)
        expected = [math.floor(v + .5) for v in (x+.5-pen, y+.5-pen, x+w+.5+pen, y+h+.5+pen)]
        self.assertEqual(pages.compute_groups([s])[0]["bbox"], expected)

    @property_test(15000, integers((3, 8), (3, 7), (12, 26), (2100, 14000), (0, 1)))
    def test_long_mark_does_not_split_a_sentence(self, n, m, h, pause, red):
        """长线画在别处、线端旁写过字，停一下续写也得接回同一句。c9d7ac8。变两段字数、字高、停顿和颜色。"""
        left = word("a", 0, 20, n, h, red=red)
        y = 20+h
        line = stroke("rule", [(-7*h, y), (0, y)], t=left[-1]["t0"]+60, red=red)
        right = word("b", n*.62*h, 20, m, h, t=line["t0"]+pause, red=red)
        self.assertCountEqual(members(left+[line]+right),
                              [tuple(s["id"] for s in left+right), ("rule",)])
