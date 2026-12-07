import re
import unittest

import inksheet
import prompt
from tests.proptools import integers, property_test
from tests.test_relations import Paper


class Message(unittest.TestCase):
    @property_test(91000, integers((1, 2400), (5, 59), (1, 120), (0, 1)))
    def test_scan_coordinate_inverse(self, offset, percent, pixel, negative):
        """缩小的整页图，照消息写的公式能换回原纸上的纵坐标。6e2a432。变裁框正负原点、缩小倍率、探测像素。"""
        origin = -offset if negative else offset
        info = dict(no=1, image="one.png", label="样页", scale=percent/100, h=2000,
                    groups=[], now=1, y0=origin, first=True)
        msg = prompt.build_scan_message("练习", [info], "sample")
        # 只解析给读者看的除式和加减项，不调用产品的坐标换算。
        match = re.search(r"(?:页面 y? ?坐标|页面坐标) = 图里像素 ÷ ([.\d]+)(?: ([+−-]) (\d+))?", msg)
        self.assertIsNotNone(match)
        scale, sign, magnitude = match.groups()
        shift = int(magnitude or 0) * (-1 if sign in ("−", "-") else 1)
        self.assertAlmostEqual(pixel/float(scale)+shift, origin+pixel/(percent/100))

    @property_test(92000, integers((2, 8), (0, 3), (1, 15)))
    def test_garbled_guess_does_not_become_a_reading(self, n, start, alternatives):
        """整串罕见字的乱码不进消息，也不把备选冒充首选。7ec63ab。变生僻字排列、长度与备选的编号。"""
        alphabet = "趄谮蠡楙"
        noise = "".join(alphabet[(start+i)%4] for i in range(n))
        guess = dict(n=n, bbox=[0, 0, 120, 25], reco=[noise, f"备选{alternatives}"])
        self.assertEqual(prompt.fmt_reco(guess), "")
        self.assertIn("天气", prompt.fmt_reco(dict(guess, reco=["天气"])))

    @property_test(93000, integers((4, 23), (2, 9), (0, 3)))
    def test_sheet_prioritises_recent_unanswered_writing(self, count, period, phase):
        """字帖名额紧时，先给还没答的红字，同档里新写的排在前面。42c3902。变组数、颜色、是否已答和落笔时刻。"""
        p = Paper()
        for i in range(count):
            p.word(i*100, 60, red=(i+phase)%3 != 0)
            p.groups[-1]["answered"] = (i+phase)%period == 0
        ink = [s for ss in p.strokes.values() for s in ss]
        got = [gid for gid, _ in inksheet.pick(p.groups, {"strokes": ink})]
        newest = list(reversed(p.groups))
        waiting = [g["id"] for g in newest if g["red"] and not g["answered"]]
        rest = [g["id"] for g in newest if g["id"] not in waiting]
        self.assertEqual(got, waiting+rest)
