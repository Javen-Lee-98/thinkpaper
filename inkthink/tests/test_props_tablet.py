import json
from pathlib import Path
import subprocess
import unittest

from tests.proptools import integers, property_test, stroke, towards, word


class Tablet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = Path(__file__).with_suffix(".mjs")
        cls.node = subprocess.Popen(["node", str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    text=True, encoding="utf-8")
        cls.addClassCleanup(cls.close_node)

    @classmethod
    def close_node(cls):
        cls.node.stdin.close()
        try:
            cls.node.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cls.node.kill()
            cls.node.wait()
        finally:
            cls.node.stdout.close()

    def compute(self, op, data):
        self.node.stdin.write(json.dumps([op, data]) + "\n")
        self.node.stdin.flush()
        answer = json.loads(self.node.stdout.readline())
        if "error" in answer:
            raise RuntimeError(answer["error"])
        return answer["result"]

    @property_test(71000, integers((2, 8), (8, 25), (-50, 50), (0, 1)))
    def test_nearby_strokes_stay_together(self, n, h, x, red):
        """平板上紧接着写在一起的几笔仍是一组。116860d，同名距离函数曾把每笔拆开。变笔数、字高、位置及颜色。"""
        ss = word("a", x, 20, n, h, red=red)
        self.assertEqual(self.compute("groups", ss), [[s["id"] for s in ss]])

    @property_test(72000, integers((3, 9), (16, 34), (2100, 14500), (0, 1)))
    def test_tablet_and_computer_resume_same_line(self, n, h, pause, red):
        """停一下再在同一行接写，平板和电脑给出相同的组和成员。30fb9e1。变字高、停顿、颜色和字数。"""
        import pages

        a = word("a", 5, 6, n, h, red=red)
        b = word("b", 5+n*.62*h, 6, n, h, t=a[-1]["t0"]+pause, red=red)
        groups = self.compute("groups", a+b)
        self.assertEqual(groups, [[s["id"] for s in a+b]])
        self.assertEqual(groups, [[s["id"] for s in row] for _, row in pages.group_strokes(a+b)])

    @property_test(73000, integers((1000, 30000), (1, 300), (0, 3), (1, 8)))
    def test_blank_page_covers_all_live_ink(self, size, past_edge, side, width):
        """空白纸上写出存下的纸边，交稿裁框仍包住笔宽。120f800。变纸大小、越界距离、方向、笔宽。"""
        x = (-size-past_edge, size+past_edge, 20, 20)[side]
        y = (20, 20, -size-past_edge, size+past_edge)[side]
        s = stroke("a", [(x, y), (x+3, y+3)], width=width)
        page = dict(strokes=[s], ai=[])
        state = dict(page=page, nb={"kind": "pad"}, W=size, TW=size, pageH=size, X0=-size, Y0=-size)
        b = self.compute("clip", state)
        self.assertTrue(b["x0"] <= x-width and b["y0"] <= y-width and
                        b["x1"] >= x+3+width and b["y1"] >= y+3+width, b)

    @property_test(74000, integers((1, 6), (1, 6), (0, 1), (0, 1)))
    def test_selected_arrow_end_follows(self, n, m, start, link):
        """箭头、连线只选中一端，只有那一端跟着走。85c3bf8。变两端笔数、哪一端被选和箭头种类。"""
        head = [f"h{i}" for i in range(n)]
        tail = [f"t{i}" for i in range(m)]
        item = dict(type="link" if link else "arrow", on=head+["erased"], on2=tail)
        mode = self.compute("follow", [item, tail if start else head, tail+head])
        self.assertEqual(mode, "from" if start else "to")

    @property_test(75000, integers((500, 1900), (1, 240), (1, 240), (1, 4)))
    def test_window_rotates_with_ink(self, height, x, y, scale):
        """转书页时，笔迹记录的写字窗口要与笔一起转，屏上的大小不变。d06a2cc。变页高、窗口位置、倍率。"""
        s = stroke("a", [(x, y)])
        s["vw"] = {"clip": [x, y, x+90, y+60], "s": scale}
        out = self.compute("turn", [dict(strokes=[s], ai=[], reads=[]), height, [1]])
        k = 1000/height
        clip = out["vw"]["clip"]
        want = [1000-(y+60)*k, x*k, 1000-y*k, (x+90)*k]
        for a, b in zip(clip, want):
            self.assertAlmostEqual(a, b, delta=.051)
        self.assertAlmostEqual(out["vw"]["s"]*k, scale)

    @unittest.expectedFailure
    @property_test(76000, integers((1001, 1800), (1, 900), (1, 1000)), shrink=towards(1001, 1, 1))
    def test_four_turns_restore_point(self, height, x10, y10):
        """一页右转四次，笔迹坐标应逐位回到原点。重构计划第 119 行记录差 0.1。变页高、十分位落点。修好时去掉 expectedFailure。"""
        # seed=76001；一笔一个点，缩为页高 1094、坐标 (0.1, 1.7)。
        s = stroke("s", [(x10/10, y10/10)])
        out = self.compute("turn", [dict(strokes=[s], ai=[], reads=[]), height, [1]*4])
        self.assertEqual(out["pts"], s["pts"])

    @property_test(77000, integers((0, 2), (2, 28), (1, 99)))
    def test_elapsed_never_rounds_up(self, unit, count, percent):
        """写着几分钟前、几小时前、几天前，就应当真过去这么久。4a08c16。变单位、整数时长和未满的余数。"""
        span, label = ((60, "分钟"), (3600, "小时"), (86400, "天"))[unit]
        seconds = count*span + span*percent//100
        self.assertEqual(self.compute("elapsed", seconds), f"{count} {label}前")

    def pan(self, width, height, scale, tx, ty):
        state = dict(nb={"kind": "pad"}, fitS=1, X0=0, Y0=0, TW=1100, pageH=1300, flow=False)
        return self.compute("pan", [state, width, height, dict(s=scale, tx=tx, ty=ty)])

    @property_test(78000, integers((380, 1200), (380, 1100), (2, 7), (0, 1)))
    def test_zoomed_blank_page_can_pan_sideways(self, width, height, scale, left):
        """空白纸放大后往两侧拖，都能腾出四分之三屏来接着写。77b163d。变屏宽高、倍数和拖动方向。"""
        out = self.pan(width, height, scale, -100000 if left else 100000, 0)
        self.assertEqual(out["tx"], width/4-1100*scale if left else width*3/4)

    @property_test(79000, integers((380, 1200), (380, 1100), (2, 7)))
    def test_last_line_can_move_up_from_bottom(self, width, height, scale):
        """最后一行可以挪到离屏幕顶四分之一的位置，下面还可接着写。53af622。变单页空白纸上的屏宽高和放大倍数。"""
        out = self.pan(width, height, scale, 0, -100000)
        self.assertEqual(out["ty"]+1300*scale, height/4)

    @unittest.expectedFailure
    @property_test(80000, integers((1, 6), (5, 90), (5, 90)), shrink=towards(1, 5, 5))
    def test_selected_concept_can_follow_without_distant_end(self, count, x, y):
        """选中概念所指的字，仅远端没选中，概念这一头也应能跟随。待定表 C 177。生成一个节点、一条连到未选位置的线和若干锚笔。修好时去掉 expectedFailure。"""
        # seed=80000；一笔、一个节点、一根连线，远端 (5,5)。
        ink = [f"s{i}" for i in range(count)]
        node = dict(type="node", on=ink, paths=[{"d": "M0 0 L1 1"}, {"d": f"M1 1 L{x} {y}"}])
        self.assertEqual(self.compute("follow", [node, ink, ink, [[x, y]]]), "go")
        self.assertTrue(self.compute("follow", [node, ink, ink, []]))

    @property_test(80500, integers((2000, 2020), (1, 12), (1, 28)))
    def test_past_year_date_keeps_year(self, year, month, day):
        """上一年开的对话要写年份，否则两年的同月同日看不出差别。4a08c16。变旧日期的年月日，用本地正午避免时区换日。"""
        self.assertEqual(self.compute("started", [year, month, day]), f"{year}年{month}月{day}日 12:00")
