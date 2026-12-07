import unittest

import label_room
import structure
from tests.proptools import integers, property_test, towards
from tests.test_relations import Paper


class Layout(unittest.TestCase):
    @property_test(81000, integers((4, 10), (2, 6), (34, 42), (35, 60), (0, 1)))
    def test_indented_lines_are_separate_blocks(self, letters, count, spacing, indent, reverse):
        """大纲标题的横向范围盖过子项，也不能把缩进的子项吞进标题段。e56ecad（产品第 308 行）。变标题宽、子项数、缩进、行距和书写顺序。"""
        p = Paper()
        coords = [(0, 0, letters+3)] + [(indent, i*spacing, letters) for i in range(1, count+1)]
        written = coords[::-1] if reverse else coords
        ids = {(x, y): p.word(x, y, n=n) for x, y, n in written}
        lay = structure.build(p.groups, p.strokes)
        blocks = [[structure.line_text(lay, i) for i in block["lines"]] for block in lay["blocks"]]
        self.assertCountEqual(blocks, [[ids[(0, 0)]], [ids[(indent, i*spacing)] for i in range(1, count+1)]])

    @property_test(82000, integers((45, 90), (45, 90), (10, 25), (4, 18)))
    def test_reversed_old_obstacle_is_ignored(self, x, y, width, backwards):
        """旧批注存反的矩形不占地方，交稿照常放号。324718b 提交内审时查出。变组框与倒过来的宽度。"""
        groups = [dict(id="g1", bbox=[x, y, x+width, y+10])]
        crop = dict(x0=0, y0=0, w=160, h=160, scale=1)
        before = label_room.layout(groups, [], [], crop)
        self.assertEqual(len(before), 1)
        l, t, r, b = before[0]["box"]
        broken = [r, t, r-backwards, b]
        self.assertEqual(label_room.layout(groups, [], [broken], crop), before)

    @unittest.expectedFailure
    @property_test(83000, integers((40, 90), (40, 90), (1, 8)), shrink=towards(40, 40, 1))
    def test_reversed_subpixel_obstacle_is_ignored(self, x, y, tenths):
        """旧批注的宽哪怕只反了十分之一像素，也不应挤走组号。324718b 的反向框修复。变坐标和小数宽度。修好时去掉 expectedFailure。"""
        # seed=83000；单组单坏框。左边略大于右边，向像素两侧取整会把空框变成障碍。
        groups = [dict(id="g1", bbox=[x, y, x+10, y+10])]
        crop = dict(x0=0, y0=0, w=120, h=120, scale=1)
        normal = label_room.layout(groups, [], [], crop)
        l, t, r, b = normal[0]["box"]
        invalid = [l+tenths/10, t, l, b]
        self.assertEqual(label_room.layout(groups, [], [invalid], crop), normal)
