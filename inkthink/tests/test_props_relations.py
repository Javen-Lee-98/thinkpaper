import math
import unittest

from tests.proptools import integers, property_test
from tests.test_relations import Paper


class Relations(unittest.TestCase):
    @property_test(31000, integers((-300, 300), (-200, 200), (40, 53), (0, 1)))
    def test_ambiguous_neighbours(self, x, y, step, late):
        """黑字离两组一样近，不指定靠哪一组；隔久了只说回头补写。99414d5。变坐标、两侧间距、时间。"""
        p = Paper()
        p.word(x-step, y)
        p.word(x+step, y)
        p.word(x+800, y+800)
        gid = p.word(x, y, t=50000 if late else 5000)
        self.assertEqual(p.describe().get(gid, ""), "回头补写" if late else "")

    @property_test(32000, integers((-120, 190), (-60, 240), (2, 4), (2, 5), (2, 6)))
    def test_underline_spans_groups(self, x, y, count, letters, gap):
        """一条红线横跨同一行的几组，应说全划在哪几组下方。e56ecad。变笔迹起点、组数、每组字数、字距。"""
        p = Paper()
        step = letters * 12 + gap
        ids = [p.word(x + i*step, y, n=letters) for i in range(count)]
        gid = p.add([[(x, y+25), (x+step*count-gap-5, y+25)]], red=True)
        self.assertIn("画在 " + "、".join(ids) + " 下方", p.describe().get(gid, ""))

    @property_test(33000, integers((-100, 160), (-80, 180), (8, 12), (4, 7), (29, 39)))
    def test_wavy_underline(self, x, y, n, amplitude, period):
        """明显弯曲的波浪线划过两组黑字，仍要把两组都点出来。e56ecad。变字数、波幅、周期、纸面原点。"""
        p = Paper()
        split = n // 2
        left = p.word(x, y, n=split)
        right = p.word(x+12*split, y, n=n-split)
        wave = [(x+i, y+24+amplitude+amplitude*math.sin(2*math.pi*i/period)) for i in range(0, 12*n, 2)]
        mark = p.add([wave], red=True)
        self.assertIn(f"画在 {left}、{right} 下方", p.describe().get(mark, ""))

    @property_test(34000, integers((-100, 160), (-80, 180), (2, 5), (34, 40)))
    def test_bracket_names_lines(self, x, y, count, spacing):
        """行旁的竖线指出从哪一行到哪一行。e56ecad。变行数、行距、位置，校对首尾组号。"""
        p = Paper()
        ids = [p.word(x, y+i*spacing) for i in range(count)]
        mark = p.add([[(x-10, y-8), (x-10, y+(count-1)*spacing+26)]], red=True)
        phrase = p.describe().get(mark, "")
        self.assertIn(f"{count} 行左侧", phrase)
        for gid in (ids[0], ids[-1]):
            self.assertIn(gid, phrase)

    @property_test(35000, integers((-80, 80), (-90, 90), (2, 5), (22, 29)))
    def test_circle_names_only_enclosed_row(self, x, y, count, offset):
        """同一组里写两行，只圈一行就只点那一行。e56ecad。变字数、位置及两行间距。"""
        p = Paper()
        rows = []
        for line_y in (y, y+2*offset):
            for i in range(count):
                u = x+i*12
                rows.append([(u, line_y), (u, line_y+18), (u+6, line_y+10)])
        target = p.add(rows)
        top, bottom, right = y+2*offset-6, y+2*offset+24, x+12*count+5
        l = x-6
        corners = [(l, top), (right, top), (right, bottom), (l, bottom), (l, top)]
        mark = p.add([[a, b] for a, b in zip(corners, corners[1:])], red=True)
        self.assertEqual(p.describe().get(mark), f"圈住 {target}:2")
