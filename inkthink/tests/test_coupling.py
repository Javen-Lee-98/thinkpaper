"""同一份合成输入，在服务端与平板的原始函数上分别计算。"""
import itertools
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import inksheet
import label_room
import pages
import server
import sketchlay
from tests.test_inksheet import line_cases


def tablet(op, cases):
    run = subprocess.run(
        ["node", str(Path(__file__).with_suffix(".mjs"))],
        input=json.dumps([op, cases]), capture_output=True, encoding="utf-8", timeout=15,
    )
    if run.returncode:
        raise RuntimeError(f"{op}: {run.stderr}")
    return json.loads(run.stdout)


class PaperRuler:
    def text_length(self, text, fontsize):
        return len(text) * fontsize


def spread(**changes):
    body = dict(x=-5, y=8, w=53, h=30, rows=[dict(t="答", y=2, w=50, h=20)])
    return dict(type="write", spread=body, **changes)


def tail_position(item):
    point = pages._spread_badge_at(item, item["spread"])
    return list(point) if point is not None else None


def coordinates(point):
    return list(point) if point is not None else None


class Coupling(unittest.TestCase):
    def compare(self, op, cases, compute):
        cases = list(cases)
        actual = tablet(op, cases)
        self.assertEqual(len(actual), len(cases))
        for args, other in zip(cases, actual):
            with self.subTest(op=op, args=args):
                self.assertEqual(compute(*args), other)

    def test_dimensions(self):
        actual, = tablet("constants", [[]])
        for module, names in [
            (pages, {"PAGE_W": "W", "MARGIN_W": "M", "TW": "TW", "BADGE_R": "BADGE_R",
                     "BADGE_FS": "BADGE_FS", "OPEN_FS": "NOTE_FS", "OPEN_LH": "NOTE_LH",
                     "CARD_W": "CARD_W", "DOT_R": "DOT_R", "NOTE_PAD": "NOTE_PAD"}),
            (server, {"PAGE_W": "W", "MARGIN_W": "M", "SCRATCH_H": "SCRATCH_H", "TW": "TW"}),
            (sketchlay, {"FS": "SKETCH_FS"}),
            (inksheet, {"LINE_JOIN_MS": "LINE_JOIN_MS", "LINE_JOIN_DIST": "LINE_JOIN_DIST"}),
        ]:
            for name, js in names.items():
                with self.subTest(module=module.__name__, name=name):
                    self.assertEqual(getattr(module, name), actual[js])
        self.assertEqual(list(server.WRITE_PLACES), actual["OPEN_SIDES"])
        self.assertEqual([{"W": pages.PAGE_W, "BADGE_R": pages.BADGE_R}], tablet("turnConstants", [[]]))
        self.assertEqual([label_room.HEIGHT], tablet("labelHeight", [[]]))

    def test_ink_and_anchors(self):
        live = dict(id="a", pts=[[1, 2]])
        erased = dict(id="b", pts=[[2, 3]], erasedAt=10)
        inputs = [[dict(strokes=strokes)] for strokes in ([], [live], [erased, live])]
        self.compare("inkStrokes", inputs, pages.ink)
        self.compare("liveIds", inputs, lambda p: sorted(pages.live_ids(p)))
        self.compare("gone", [
            [item, ["a"]] for item in ({}, {"on": []}, {"on": ["b", "a"]}, {"on": ["b"]},
                                        {"on": ["a"], "on2": ["b"]}, {"type": "write", "on": ["b"]})
        ], lambda a, ids: pages.ai_gone(a, set(ids)))

    def test_note_shapes(self):
        points = [None, [], [1], [0, -2.5], [1, "2"]]
        items = [[dict(type=kind, at=p, dot={"at": p})]
                 for kind, p in itertools.product(("write", "question", "note", "arrow"), points)]
        self.compare("badge", items, lambda a: coordinates(pages.badge_at(a)))
        self.compare("dot", items + [[dict(type="note", dot={"at": [True, 0]})]],
                     lambda a: coordinates(pages.dot_at(a)))
        self.compare("visibleBadge", items + [[dict(type="write", at=[0, 0], erasedAt=3)],
                                             [dict(type="write", at=[True, 0])]], server.is_badge)
        bodies = [None, {}, dict(spread()["spread"], rows=[]), spread()["spread"],
                  dict(spread()["spread"], rows=[dict(tex="x", y=0)])]
        self.compare("isOpen", [[dict(type=t, spread=s)] for t, s in itertools.product(("note", "write"), bodies)],
                     lambda a: pages.open_of(a) is not None)

    def test_scaled_bounds(self):
        scales = [{}, {"blueScale": -1}, {"blueScale": 1.25}, {"blueScale": 2.8},
                  {"blueScale": 5}, {"blueScale": "2"}]
        self.compare("paperScale", [[s] for s in scales], pages.paper_scale)
        for op, item in [("badgeBox", dict(type="write", at=[-3.5, 0])),
                         ("dotBox", dict(type="question", dot={"at": [0, 7]}))]:
            self.compare(op, [[dict(item, **s)] for s in scales], pages.ai_box)
        items = [[spread(blueScale=2.5, more=more)] for more in
                 ([], [dict(text="ok", redo="brief")], [dict(text="ok")])]
        self.compare("replyBadgeAt", items, tail_position)
        self.compare("openBox", items, pages.ai_box)

    def test_stroke_geometry(self):
        strokes = [dict(pts=[[3, -2]]), dict(w=4, pts=[[5, 9], [-1, 3], [0, 12]]),
                   dict(w=.5, pts=[[0, 0], [0, 0], [9, 0], [9, 4]])]
        self.compare("strokeBox", [[s] for s in strokes], pages.stroke_box)
        boxes = [[0, 0, 9, 4], [3, -2, 3, -2], [12, 5, 2, 0], [2, -1, 8, 1]]
        self.compare("inkInBox", itertools.product([dict(pts=[]), *strokes], boxes), pages._pts_in)

    def test_stroke_rows(self):
        """分行：平板的 strokeRows 和服务的 inksheet.lines 分得一样（2026-12-15，g112 那句红笔两边都是一行）。
        平板没有分式那一步（inksheet._keep_fractions），这里的情形都没有分式。"""
        cases = line_cases()
        for name, (ss, count) in cases.items():
            with self.subTest(name):
                self.assertFalse(inksheet.line_layout(ss)[1])
        self.compare("strokeRows", [[ss] for ss, _ in cases.values()],
                     lambda ss: [[s["id"] for s in row] for row in inksheet.lines(ss)])
        self.assertEqual([len(rows) for rows in tablet("strokeRows", [[ss] for ss, _ in cases.values()])],
                         [count for _, count in cases.values()])

    def test_text_geometry(self):
        lays = [dict(x=-5, y=1, fs=fs, lh=lh, lines=lines)
                for fs, lh, lines in [(12, 15, []), (18, 24, [""]), (11, 17, ["a", "长行ab", "尾"])]]
        with patch.object(pages, "_font", return_value=PaperRuler()):
            self.compare("noteTextBox", [[{"lay": lay}] for lay in lays], pages.note_text_box)
            self.compare("wrapText", [
                [text, width, 10] for text, width in
                [("甲（乙）丙", 21), ("x abcdef", 30), ("A\r\n\r\n乙", 30), ("e\u0301ₓ  xy", 11)]
            ], pages.wrap_text)

    def test_document_region(self):
        boxes = [[-6, -3, 6, 3], [999, 8, 1001, 12], [1002, 5, 1001, 2], [2, 95, -2, 105]]
        self.compare("centerIn", itertools.product(boxes, [[0, 0, 1000, 100], [9, 9, -3, -3]]),
                     pages.center_in)
        self.compare("groupOn", itertools.product(boxes, [9, 100], [True, False]),
                     lambda b, h, bg: pages.group_on({}, b, h, bg))

    def test_obstacle_boxes(self):
        cases = [[], [dict(type="write", at=[3, 7], blueScale=1.75), dict(type="note", dot={"at": [1, 0]})],
                 [dict(type="figure", hit=[8, 4, 7, 6], fig=dict(x=-4, y=3, w=8, h=20),
                       lay=dict(x=7, y=8, w=3, lines=["a", "b"], lh=12, fs=10),
                       labels=[dict(x=0, y=0, w=2, fs=16)],
                       paths=[{"d": "M-2e1 0 Q4 5 1 -8"}, {"d": "M2 3 L5 1"}, {"d": ""}]),
                  dict(type="arrow", erasedAt=4, hit=[0, 1, 2, 3])],
                 [spread(blueScale=1.25, more=[{"text": "尾"}])],
                 [{"type": "write", "at": [5, 8], "keepNote": True,
                   "from": {"type": "note", "lay": {"x": 4, "y": 5, "w": 9, "h": 7}}},
                  dict(type="note", dismissed=True, hit=[1, 1, 3, 4]),
                  dict(type="arrow", on=["gone"], hit=[0, 2, 4, 6])]]
        self.compare("labelObstacles", [[dict(ai=items, strokes=[])] for items in cases],
                     pages.label_obstacles)

    def test_turns(self):
        angles = (0, 90, 180, 270, -90, 450)
        heights = (562.5, 1000, 1414)
        self.compare("height", itertools.product(angles, heights), lambda a, h: pages.turned_h({"rot": a}, h))
        transitions = list(itertools.product(angles, angles, heights))
        self.compare("between", transitions, lambda *args: list(pages.turn_between(*args)))
        boxes = [[-2.5, 3, 7, 10], [5, 8, -9, -4], [2, 2, 2, 2], [0, 1, 9, 1]]
        matrices = [pages.turn_between(a, b, 562.5) for a, b in itertools.product(angles[:4], repeat=2)]
        self.compare("box", itertools.product(matrices, boxes), pages.turn_box)

    def test_label_pixels_and_mask(self):
        crop = dict(x0=-2.5, y0=3.25, w=23, h=19, scale=.75)
        self.compare("pixels", [[b, crop] for b in [[-1, 4, 7.5, 8], [9, 8, 3, 2], [0, 0, 0, 0]]],
                     label_room.pixels)
        strokes = [dict(pts=[]), dict(pts=[[-2, 3, 0]]), dict(pts=[[3, 12], [13, 13]]),
                   dict(pts=[[28, 22, .9], [-5, 8, .1], [1, -2]], w=3),
                   dict(pts=[[4, 20], [5, 2], [20, 3]]), dict(pts=[[-60, 10]]),
                   dict(erasedAt=1, pts=[[10, 10]])]
        self.compare("mask", [[ss, crop] for ss in [[], *([s] for s in strokes), strokes]],
                     lambda ss, c: list(label_room.ink_mask(ss, c).tobytes()))

    def test_label_candidates_and_leaders(self):
        crop = dict(w=43, h=31)
        boxes = [[10, 5, 19, 16], [-12, -3, 72, 8], [2, 4, 2, 4], [15, 11, 5, 3]]
        self.compare("candidates", itertools.product(boxes, [12, 20, 52], [crop]),
                     lambda b, w, c: [list(p) for p in label_room.candidates(b, w, label_room.HEIGHT, c["w"], c["h"])])
        self.compare("leader", itertools.product([[0, 0, 3, 6], [8, 1, 12, 10]], boxes), label_room.leader)

    def test_label_crossings(self):
        w, h = 9, 7
        ink = Image.new("L", (w, h))
        for p in [(1, 1), (2, 1), (4, 2), (5, 4), (6, 4)]:
            ink.putpixel(p, 1)
        lines = [[0, 0, 8, 4], [8, 4, 0, 0], [4, 2, 12, 2], [1, 1, 1, 6], [7, 6, 7, 0]]
        self.compare("crossing", [[line, list(ink.tobytes()), dict(w=w, h=h)] for line in lines],
                     lambda line, _pixels, _crop: label_room.crossing_length(line, ink))

    def test_label_layout_edges(self):
        crop = dict(x0=-8.25, y0=3.75, scale=.5, w=80, h=72)
        g = dict(id="g10", bbox=[72, 70, 110, 100])
        # 遮住左上首选、延伸到图外；同一蓝框再分别反转 x、y，只反小数宽，以及压满全图。
        l, t, r, b = -60, -40, 67, 69
        blue = [[], [[l,t,r,b]], [[r,t,l,b]], [[l,b,r,t]], [[55.2,t,55,b]], [[l,t,180,190]]]
        cases = [[[], [], [], crop]] + [[[g], [], obs, crop] for obs in blue]
        cases.append([[g, dict(id="g2", bbox=[116, 65, 170, 110])],
                      [dict(pts=[[34, 32], [58, 49], [87, 60]], w=4)], [[0, 0, 47, 39]], crop])
        self.compare("layout", cases, label_room.layout)

    def test_sketch_edge_label_spot(self):
        # 示意图连线上的字放在哪：服务排版留地方（sketchlay.label_spot）和平板放字（app.js edgeSpot）要一样算（2026-12-07 S4）。
        # 横的、反着横的、竖的、反着竖的、斜的、往左下斜的、往上弯和往下弯的曲线、折行时绕下去的六点折线，两边、沿线挪开都试
        segments = [("line", [[0, 0], [100, 0]]), ("line", [[100, 0], [0, 0]]), ("line", [[0, 0], [0, 100]]),
                    ("line", [[0, 100], [0, 0]]), ("line", [[0, 0], [80, 60]]), ("line", [[0, 0], [-80, 60]]),
                    ("curve", [[0, 0], [50, -40], [100, 0]]), ("curve", [[0, 0], [50, 40], [100, 0]]),
                    ("curve", [[0, 0], [30, 20], [70, 20], [100, 0]]),
                    ("line", [[0, 0], [30, 0], [30, 50], [-60, 50], [-60, 80], [-40, 80]])]
        cases = [[t, p, 40.5, 24, 4, side, shift] for t, p in segments for side, shift in ((1, 0), (-1, 0), (1, .3), (-1, -.3))]
        actual = tablet("edgeSpot", cases)
        self.assertEqual(len(actual), len(cases))
        for (t, p, lw, lh, gap, side, shift), other in zip(cases, actual):
            with self.subTest(t=t, p=p, side=side, shift=shift):
                mine = sketchlay.label_spot({"type": t, "pts": p}, lw, lh, gap, side, shift)
                for a, b in zip(mine, other):
                    self.assertAlmostEqual(a, b, places=9)



class KnownDifferences(unittest.TestCase):
    # 在 setUpClass 里运行两端。加载、调用或协议出错照常报错，只有下面相等断言的失败是预期的。
    @classmethod
    def setUpClass(cls):
        no_points = dict(strokes=[dict(id="s", pts=[])])
        proposal = {"type": "proposal"}
        boolean_at = dict(type="write", at=[True, 0])
        bad_rows = spread()
        bad_rows["spread"]["rows"] = [{}]
        old = spread(more=[{"text": "追问"}])
        full = spread(blueScale=1, full=True, more=[{"text": "追问"}])
        strokes = [dict(pts=[[0, 0]], w=2)]
        mixed = [dict(pts=[[0, 0]], w=2), dict(pts=[[10, 10], [12, 15]], w=4)]
        no_size = {"lay": dict(x=0, y=0, lines=["a", "b"])}
        with patch.object(pages, "_font", return_value=PaperRuler()):
            cls.no_size = (pages.note_text_box(no_size), tablet("noteTextBox", [[no_size]])[0])
        cls.no_points = (sorted(pages.live_ids(no_points)), tablet("liveIds", [[no_points]])[0])
        cls.proposal = (pages.ai_gone(proposal, set()), tablet("gone", [[proposal, []]])[0])
        cls.boolean_at = (coordinates(pages.badge_at(boolean_at)), tablet("badge", [[boolean_at]])[0])
        cls.bad_rows = (pages.open_of(bad_rows) is not None, tablet("isOpen", [[bad_rows]])[0])
        for name, item in [("old_tail", old), ("full_tail", full)]:
            # 同时比较末尾圈号和它实际撑宽的障碍框。
            setattr(cls, name, ([tail_position(item), pages.ai_box(item)],
                                [tablet("replyBadgeAt", [[item]])[0], tablet("openBox", [[item]])[0]]))
        cls.ink_boxes = ([pages._ink_box(ss) for ss in (strokes, mixed)], tablet("boxOf", [[strokes], [mixed]]))
        cls.blank_lines = ([pages.wrap_text(s, 10, 10) for s in ("", " \r\n ")],
                           tablet("wrapText", [[s, 10, 10] for s in ("", " \r\n ")]))

    @unittest.expectedFailure
    def test_empty_stroke_live(self):
        """有 id 但 pts=[] 的一笔。修好时去掉 expectedFailure。"""
        self.assertEqual(*self.no_points)

    @unittest.expectedFailure
    def test_legacy_proposal(self):
        """无锚点的旧 proposal。修好时去掉 expectedFailure。"""
        self.assertEqual(*self.proposal)

    @unittest.expectedFailure
    def test_boolean_badge_coordinate(self):
        """write.at=[true,0]。修好时去掉 expectedFailure。"""
        self.assertEqual(*self.boolean_at)

    @unittest.expectedFailure
    def test_open_without_valid_row(self):
        """spread 有四个数，rows=[{}]。修好时去掉 expectedFailure。"""
        self.assertEqual(*self.bad_rows)

    @unittest.expectedFailure
    def test_legacy_reply_bounds(self):
        """无 blueScale 的展开回答，末行有后续回复。修好时去掉 expectedFailure。"""
        self.assertEqual(*self.old_tail)

    @unittest.expectedFailure
    def test_full_reply_bounds(self):
        """full=true、blueScale=1 的展开全文，末行有后续回复。修好时去掉 expectedFailure。"""
        self.assertEqual(*self.full_tail)

    @unittest.expectedFailure
    def test_note_ink_bounds(self):
        """单点 (0,0)、笔宽 2；另有两笔不同宽。修好时去掉 expectedFailure。"""
        self.assertEqual(*self.ink_boxes)

    @unittest.expectedFailure
    def test_empty_wrapping(self):
        """空串或全空白段落。修好时去掉 expectedFailure。"""
        self.assertEqual(*self.blank_lines)

    @unittest.expectedFailure
    def test_note_missing_font_size(self):
        """两行短批注，lay 只存 x、y、lines。修好时去掉 expectedFailure。"""
        self.assertEqual(*self.no_size)
