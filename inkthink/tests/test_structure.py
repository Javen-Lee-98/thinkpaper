"""版面（structure.py）和记号指着哪（relations.py 里用版面的那几句）。2026-11-29 用户定，见 docs/PRODUCT.md 第 2 节同日那一条。
笔迹都是编的。"""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # 单独跑这个文件时也找得到 test_relations

import prompt  # noqa: E402
import relations  # noqa: E402
import server  # noqa: E402
import structure  # noqa: E402
from test_relations import Paper  # noqa: E402  只引这一个类（不把它的测试类引进来，免得跑两遍）


def letters(x, y, n=3):
    """n 个「字」的笔：每个字框高 20（估得字高 26）、相隔 12，和 Paper.word 画的一样。"""
    return [[(u, y), (u, y + 9), (u + 2, y + 9), (u + 5, y + 9), (u + 7, y + 18)] for u in (x + 12 * j for j in range(n))]


def wavy(x0, x1, y, amp=4, period=24):
    return [(x, y + amp * math.sin(2 * math.pi * (x - x0) / period)) for x in range(x0, x1 + 1, 3)]


def numbered_list():
    """他 2026-11-28 那页测试纸的写法：四行左边对齐；「2.」和上一条连着写成一组，「3.」和上上一条连着写成一组。
    g1：第 1 行 + 第 2 行 + 第 3 行的头；g2：第 3 行的其余 + 第 4 行的头；g3：第 4 行的其余。"""
    p = Paper()
    p.add(letters(100, 100, 5) + letters(100, 140, 5) + letters(100, 180, 1))
    p.add(letters(124, 180, 4) + letters(100, 220, 1))
    p.add(letters(124, 220, 4))
    return p


def layout(p, skip=()):
    return structure.build(p.groups, p.strokes, skip=skip)


def texts(lay):
    return [structure.block_text(lay, n) for n in range(len(lay["blocks"]))]


class LayoutTest(unittest.TestCase):
    def test_rows_are_the_lines_inside_a_group(self):
        lay = layout(numbered_list())
        self.assertEqual([r["ref"] for r in lay["rows"]], ["g1:1", "g1:2", "g1:3", "g2:1", "g2:2", "g3"])

    def test_a_line_crosses_groups_and_a_block_is_left_aligned_lines(self):
        lay = layout(numbered_list())
        self.assertEqual([structure.line_text(lay, n) for n in range(len(lay["lines"]))], ["g1:1", "g1:2", "g1:3+g2:1", "g2:2+g3"])
        self.assertEqual(texts(lay), ["g1:1 / g1:2 / g1:3+g2:1 / g2:2+g3"])
        self.assertEqual([ln["no"] for ln in lay["lines"]], [1, 2, 3, 4])

    def test_time_is_not_used(self):
        # 同一页，写的先后倒过来：版面一样
        p, q = numbered_list(), numbered_list()
        for g, t in zip(q.groups, (9000, 5000, 1000)):
            g["t0"] = t
        self.assertEqual(texts(layout(p)), texts(layout(q)))

    def test_far_apart_on_the_same_height_is_two_lines(self):
        p = Paper()
        p.word(100, 100)
        p.word(100 + 36 + 30, 100)   # 隔 1 个多字高：同一行
        p.word(400, 100)             # 隔得远：另一行（另一栏）
        lay = layout(p)
        self.assertEqual(sorted(structure.line_text(lay, n) for n in range(len(lay["lines"]))), ["g1+g2", "g3"])

    def test_red_and_black_do_not_share_a_line(self):
        p = Paper()
        p.word(100, 100)
        p.word(150, 100, red=True)
        self.assertEqual(len(layout(p)["lines"]), 2)

    def test_big_and_small_writing_do_not_share_a_line(self):
        p = Paper()
        p.word(100, 100)
        p.add([[(150, 80), (150, 140), (190, 140)], [(200, 80), (200, 140)], [(215, 80), (260, 140)]])  # 字高三倍
        self.assertEqual(len(layout(p)["lines"]), 2)

    def test_block_needs_left_alignment_and_closeness(self):
        for x, y, want in ((100, 140, 1), (100, 190, 2),   # 挨着 / 隔了一行多
                           (160, 140, 2)):                 # 缩进两个多字高：不算一段
            p = Paper()
            p.word(100, 100, n=6)
            p.word(x, y, n=6)
            with self.subTest(x=x, y=y):
                self.assertEqual(len(layout(p)["blocks"]), want)

    def test_lines_that_overlap_a_little_are_still_a_block(self):
        # 他的字行常叠着一点：下一行的字顶到上一行的字脚（2026-11-28 那页测试纸上叠 0.4 个字高）
        p = Paper()
        p.add(letters(100, 100, 5) + [[(170, 100), (170, 135)]])   # 这一行里有一笔拖得长（字脚）
        p.word(100, 125, n=6)                                       # 下一行的字顶进上一行的字脚里
        lay = layout(p)
        gap = (lay["lines"][1]["core"][1] - lay["lines"][0]["core"][3]) / max(ln["h"] for ln in lay["lines"])
        self.assertTrue(-.6 < gap < -.4, gap)
        self.assertEqual(texts(lay), ["g1 / g2"])

    def test_two_branches_under_one_line_do_not_merge(self):
        # 一行下面并排的两支（各自左边对齐不上）：每行只认最近的一个上邻、下邻，互相认才接
        p = Paper()
        p.word(100, 100, n=12)
        p.word(100, 140)
        p.word(190, 140)
        p.word(100, 180)
        lay = layout(p)
        self.assertEqual(sorted(texts(lay)), ["g1 / g2 / g4", "g3"])

    def test_tall_bracket_is_not_part_of_the_row_height(self):
        # 一组里带一个大括号（很高的一笔）：这一块的外框被撑到括号底，量行、量段的时候不算它——
        # 算上的话，这一行的下沿成了括号底，紧挨在下面的一行就接不成一段
        p = Paper()
        p.add([[(94, 92), (88, 130), (94, 172)]] + letters(100, 100, 6))
        p.word(100, 140, n=6)
        lay = layout(p)
        self.assertEqual([round(v) for v in lay["rows"][0]["core"][1::2]], [99, 119])
        self.assertEqual(texts(lay), ["g1 / g2"])

    def test_marks_stay_out(self):
        p = Paper()
        p.word(100, 100)
        mark = p.add([[(100, 124), (160, 124)]])
        self.assertEqual([r["gid"] for r in layout(p, skip={mark})["rows"]], ["g1"])

    def test_long_block_is_abridged(self):
        p = Paper()
        for k in range(structure.LIST_MAX + 2):
            p.word(100, 100 + 40 * k)
        self.assertEqual(texts(layout(p)), [f"g1 / …… / g{structure.LIST_MAX + 2}"])


class MarkScopeTest(unittest.TestCase):
    def words(self, p, gid, **kw):
        return relations.describe(p.groups, p.strokes, **kw).get(gid, "")

    def test_wavy_line_under_the_last_item_of_a_list(self):
        p = numbered_list()
        gid = p.add([wavy(100, 172, 246)], t=60000, red=True)
        self.assertEqual(self.words(p, gid),
                         "画在 g2:2、g3 下方（整行）；这一行和上下共 4 行左边对齐、挨着，它是第 4 行：g1:1 / g1:2 / g1:3+g2:1 / g2:2+g3")

    def test_line_under_part_of_a_line(self):
        p = numbered_list()
        gid = p.add([[(124, 244), (172, 244)]], t=60000, red=True)   # 只在 g3 下面
        self.assertTrue(self.words(p, gid).startswith("画在 g3 下方（这一行还有 g2:2）；"), self.words(p, gid))

    def test_many_neighbours_are_counted_not_listed(self):
        p = Paper()
        for k in range(relations.REST_MAX + 2):
            p.word(100 + 50 * k, 100)
        gid = p.add([[(100, 124), (136, 124)]], t=60000, red=True)
        self.assertEqual(self.words(p, gid), f"画在 g1 下方（这一行还有 {relations.REST_MAX + 1} 块）")

    def test_wavy_line_too_bumpy_to_be_straight_still_counts(self):
        p = Paper()
        p.word(100, 100, n=8)
        gid = p.add([wavy(100, 196, 130, amp=5, period=20)], t=60000, red=True)
        self.assertFalse(relations.pages._straight(p.strokes[gid][0]))
        self.assertEqual(self.words(p, gid), "画在 g1 下方")

    def test_wavy_line_too_tall_to_pass_as_a_long_line(self):
        # 起伏大的波浪线（宽不到高的 8 倍）：inksheet 不当它是长线，这里按「一路往一边走、不来回绕」认
        p = Paper()
        p.word(100, 100, n=10)
        gid = p.add([wavy(100, 220, 134, amp=10, period=40)], t=60000, red=True)
        self.assertFalse(relations.inksheet.mark_only(p.strokes[gid]))
        self.assertEqual(self.words(p, gid), "画在 g1 下方")
        found = {}
        relations.describe(p.groups, p.strokes, (), found)
        self.assertIn(gid, found["bare"])

    def test_line_through_the_lower_half_is_not_an_underline(self):
        # 从字的下半截划过去、又没压着多少墨迹：说不准是删还是划重点，什么都不说（「划在上面」和「画在下面」意思相反）
        for y, want in ((11, ""), (12, ""), (14, "画在 g1 下方"), (20, "画在 g1 下方")):   # 字框是 0–18；贴着字脚的算划在下面
            p = Paper()
            p.word(0, 0)
            gid = p.add([[(-12, y), (60, y)]], t=60000, red=True)
            with self.subTest(y=y):
                self.assertEqual(self.words(p, gid), want)

    def test_line_under_the_left_part_of_a_row_that_drifts_down(self):
        # 字写到右边往下斜：整块的下沿是右边那几个字的。线划在左边几个字下面，按线上方那一段量
        p = Paper()
        p.add([[(u, y), (u, y + 9), (u + 2, y + 9), (u + 5, y + 9), (u + 7, y + 18)]
               for u, y in ((100 + 12 * j, 100 + 2.5 * j) for j in range(12))])   # 最右边的字比最左边的低一个多字高
        self.assertEqual(len(layout(p)["rows"]), 1)
        gid = p.add([[(100, 132), (160, 132)]], t=60000, red=True)
        self.assertEqual(self.words(p, gid), "画在 g1 下方")

    def test_line_through_several_groups(self):
        p = Paper()
        p.word(100, 100)
        p.word(141, 100)
        gid = p.add([[(88, 109), (195, 109)]], t=60000)
        self.assertEqual(self.words(p, gid), "划在 g1、g2 上面")

    def test_bracket_group_is_measured_without_the_bracket(self):
        # 上面一组带着一个伸到下面的大括号；线划在括号底下那一行的下面：说的是那一行，不是带括号的那一组
        p = Paper()
        p.add([[(94, 92), (88, 130), (94, 172)]] + letters(100, 100, 6))   # 括号从第一行一直伸到第二行底下
        p.word(100, 150, n=6)
        gid = p.add([[(100, 174), (167, 174)]], t=60000, red=True)
        self.assertTrue(self.words(p, gid).startswith("画在 g2 下方"), self.words(p, gid))

    def test_vertical_line_beside_lines(self):
        p = numbered_list()
        gid = p.add([[(88, 138), (88, 240)]], t=60000, red=True)     # 贴在第 2–4 行左边
        self.assertEqual(self.words(p, gid), "竖着画在 3 行左侧：g1:2 / g1:3+g2:1 / g2:2+g3")
        p = numbered_list()
        gid = p.add([[(88, 98), (88, 240)]], t=60000, red=True)      # 四行都罩住
        self.assertEqual(self.words(p, gid), "竖着画在 4 行左侧：g1:1 / g1:2 / g1:3+g2:1 / g2:2+g3（整段）")

    def test_curly_bracket_on_the_right(self):
        p = numbered_list()
        gid = p.add([[(186, 138), (192, 160), (198, 190), (192, 215), (186, 240)]], t=60000, red=True)
        self.assertEqual(self.words(p, gid), "竖着画在 3 行右侧：g1:2 / g1:3+g2:1 / g2:2+g3")

    def test_long_line_below_an_area(self):
        # 常见的画法：在一片内容下面隔开一点拉一道长线，线尾写问题
        p = numbered_list()
        gid = p.add([wavy(90, 260, 290)], t=60000, red=True)
        self.assertEqual(self.words(p, gid), "没贴着哪一行；它上方、左右范围里最近的手写是 x 99–168、y 99–239 这一片（3 组，最下面一行 g2:2+g3）")
        self.assertEqual(self.words(p, gid, printed=True), "")       # 有印刷底的页上，长线多半划的是印刷的字：不猜

    def test_line_with_nothing_near_says_nothing(self):
        p = numbered_list()
        gid = p.add([wavy(600, 760, 800)], t=60000, red=True)
        self.assertEqual(self.words(p, gid), "")

    def test_later_writing_is_not_what_the_line_points_at(self):
        p = Paper()
        gid = p.add([[(100, 124), (170, 124)]], t=1000, red=True)
        p.word(100, 100, t=5000)   # 线画完以后才写在它上面的字
        self.assertEqual(self.words(p, gid), "")

    def test_circle_names_the_row_inside_a_group(self):
        p = numbered_list()
        gid = p.add([[(94, 134), (166, 134)], [(166, 134), (166, 164)], [(166, 164), (94, 164)], [(94, 164), (94, 134)]], t=60000, red=True)
        self.assertEqual(self.words(p, gid), "圈住 g1:2")


class BareTest(unittest.TestCase):
    """只是记号、没有字的红笔：标 bare（不用交读法），书写过程末尾带一句「它指多大范围按内容定」。"""

    def flagged(self, p):
        found = {}
        phrases = relations.describe(p.groups, p.strokes, (), found)
        server.mark_bare(p.groups, found)
        return {g["id"] for g in p.groups if g.get("bare")}, phrases

    def test_which_groups_are_bare(self):
        p = numbered_list()
        line = p.add([wavy(100, 172, 246)], t=60000, red=True)
        side = p.add([[(186, 138), (192, 160), (198, 190), (192, 215), (186, 240)]], t=70000, red=True)
        black = p.add([[(300, 300), (400, 300)]], t=80000)                    # 黑的长线：不标（黑字那边另有免交）
        short = p.add([[(500, 500), (540, 500)]], t=90000, red=True)          # 短横：可能是「一」，不标
        word = p.word(600, 600, red=True, t=100000)
        noted = p.add([[(700, 700), (800, 700)]], t=110000, red=True)         # 写在蓝字批注上的：指的是那条批注，不标
        p.groups[-1]["note_on"] = "某条批注"
        got, _ = self.flagged(p)
        self.assertEqual(got, {line, side})
        self.assertFalse({black, short, word, noted} & got)

    def test_hint_names_the_marks_still_to_answer(self):
        p = numbered_list()
        line = p.add([wavy(100, 172, 246)], t=60000, red=True)
        done = p.add([wavy(400, 500, 400)], t=70000, red=True)
        p.groups[-1]["answered"] = True
        _, phrases = self.flagged(p)
        text = prompt.build_timeline(p.groups, 200000, True, relations=phrases)
        self.assertEqual(text.splitlines()[-1],
                         f"{line} 只是红色记号、没有字：它指多大范围按内容定（那几个字、那一行，还是连着的一整片），"
                         "回答的头半句说出你取的范围；两种取法答出来差很多、又定不了的，先问我。"
                         "写它位置的地方，「+」连的是纸上同一行里的几块，「/」是换一行。")
        self.assertNotIn(done + " 只是", text)
        self.assertIn(f"{line}｜", text)
        self.assertIn("｜红笔（问题）", text)

    def test_marks_this_conversation_already_saw_are_not_named_again(self):
        # 早先的红线常常一直标着「还要回答」：读法照免，但这个对话见过的不再点进那一句
        p = numbered_list()
        old = p.add([wavy(100, 172, 246)], t=60000, red=True)
        new = p.add([wavy(400, 500, 400)], t=90000, red=True)
        found = {}
        phrases = relations.describe(p.groups, p.strokes, (), found)
        server.mark_bare(p.groups, found, seen=70000)
        by = {g["id"]: g for g in p.groups}
        self.assertEqual((by[old].get("bare"), by[old].get("bare_old"), by[new].get("bare"), by[new].get("bare_old")), (True, True, True, None))
        text = prompt.build_timeline(p.groups, 200000, True, relations=phrases)
        self.assertTrue(text.splitlines()[-1].startswith(f"{new} 只是红色记号"), text.splitlines()[-1])
        server.mark_bare(p.groups, found, seen=None)      # 没见过这一页：都点
        self.assertTrue(prompt.build_timeline(p.groups, 200000, True, relations=phrases).splitlines()[-1].startswith(f"{old}、{new} 只是红色记号"))
        server.mark_bare(p.groups, found, seen=95000)     # 都见过：不带那一句
        self.assertNotIn("只是红色记号", prompt.build_timeline(p.groups, 200000, True, relations=phrases))

    def test_no_hint_without_marks(self):
        p = numbered_list()
        p.word(100, 300, red=True, t=60000)
        _, phrases = self.flagged(p)
        self.assertNotIn("只是红色记号", prompt.build_timeline(p.groups, 200000, True, relations=phrases))


if __name__ == "__main__":
    unittest.main()
