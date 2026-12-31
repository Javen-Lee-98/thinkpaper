"""字帖（inksheet.py）和领域词表（vocab.py）。"""
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import inksheet  # noqa: E402
import pages  # noqa: E402
import recognize  # noqa: E402
import red_runs
import relations
from tests.test_relations import Paper
import vocab  # noqa: E402


def glyph(sid, t0, x, y, size, red=False):
    """一个「字」：一竖一横两笔，size 是它的高。"""
    ss = [{"id": sid + "a", "t0": t0, "w": 2.1, "pts": [[x, y, 0.5, 0], [x, y + size, 0.5, 60]]},
          {"id": sid + "b", "t0": t0 + 100, "w": 2.1, "pts": [[x - size / 3, y + size / 2, 0.5, 0], [x + size / 3, y + size / 2, 0.5, 60]]}]
    for s in ss:
        if red:
            s["c"] = "r"
    return ss


def pen(*points, sid="p", t=0, red=False):
    return {"id": sid, "t0": t, "c": "r" if red else "", "w": 2,
            "pts": [[x, y, .5, 20 * k] for k, (x, y) in enumerate(points)]}


T112 = 1_765_700_000_000


def red_sentence(gap=13, lift=(2, 2.5)):
    """照 g112 造的一句红笔（2026-12-15）：一行六个字，第四个字（「是」）的末笔又宽又低，中心比这一行平均低出 0.6 个字高以上，
    在上一笔抬笔后 gap 毫秒、离上一笔终点 lift 处落下（g112 是 13 毫秒、3.39 个页面单位，约 0.07 个字高）。返回 (笔迹, 末笔)。"""
    ss = [s for k in range(4) for s in glyph(f"c{k}", T112 + 400 * k, 100 + 45 * k, 100, 30, red=True)]
    t = T112 + 400 * 3 + 200
    ss.append(pen((240, 120), (240, 134), (240, 148), sid="s5", t=t, red=True))  # 倒数第二笔，收在下面 (240, 148)，抬笔在 t + 40
    x, y = 240 + lift[0], 148 + lift[1]
    last = pen((x, y), (x + 15, y + .3), (x + 33, y + .5), sid="s6", t=t + 40 + gap, red=True)
    ss.append(last)
    ss += [s for k in (4, 5) for s in glyph(f"c{k}", last["t0"] + 150 + 400 * (k - 4), 100 + 45 * k, 100, 30, red=True)]
    return ss, last


def line_cases():
    """分行的几种情形（服务这里测，tests/test_coupling.py 拿同样的笔迹让平板的 strokeRows 也分一次、两边比）。都没有分式。
    值是 (笔迹, 应该分成几行)。"""
    sentence = red_sentence()[0]
    four = [s for k in range(4) for s in glyph(f"a{k}", T112 + 400 * k, 100 + 45 * k, 100, 30)]
    end = T112 + 400 * 3 + 160  # 第四个字的第二笔抬笔
    below = [s for k in range(3) for s in glyph(f"b{k}", end + 50 + 400 * k, 100 + 45 * k, 160, 30)]

    def strip(ss, change):
        out = [dict(s, pts=[list(p) for p in s["pts"]]) for s in ss]
        for s in out:
            change(s)
        return out

    return {
        "末笔紧接着上一笔": (sentence, 1),
        "隔了一会儿才写": (red_sentence(gap=2000)[0], 2),
        "新起一行开头的负号（抬笔很快，起点在左边很远）": (red_sentence(lift=(-140, 30))[0], 2),
        "下一行的第一笔紧接着写": (four + below, 2),
        "写完马上从左边画的下划线": (four + [pen((90, 146), (170, 146), (250, 147), sid="u", t=end + 50)], 2),
        "上一笔是竖得很长的一笔": (four + [pen((262, 80), (262, 190), sid="tall", t=end + 100),
                                        pen((263, 192), (290, 192), sid="foot", t=end + 100 + 20 + 13)], 2),
        # 竖着一列一笔的字（三个「1」），一个接一个很快写、上下挨得很近：每一笔都单成一行，不连成一串并成一行
        # （独立审查 12-16 查到的：上一笔所在的那一行要有两笔以上才往里挪）
        "竖着一列一笔的字紧接着写": ([pen((100, 100 + 35 * k), (100, 115 + 35 * k), (100, 130 + 35 * k), sid=f"one{k}", t=T112 + 120 * k)
                                    for k in range(3)], 3),
        "旧笔迹没有 t0": (strip(sentence, lambda s: s.pop("t0")), 2),
        "旧笔迹的点只有三个分量": (strip(sentence, lambda s: s.update(pts=[p[:3] for p in s["pts"]])), 2),
        "t0 是 null": (strip(sentence, lambda s: s.update(t0=None)), 2),
        "只有倒数第二笔缺 t0": (strip(sentence, lambda s: s["id"] == "s5" and s.pop("t0")), 2),
    }


class LayoutJoinTest(unittest.TestCase):
    def chains(self, p, ids, **kw):
        ranked = [(gid, p.strokes[gid]) for gid in ids]
        return inksheet.join_chains(p.groups, ranked, layout=relations.page_layout(p.groups, p.strokes), **kw)

    def test_long_pause_and_switch(self):
        p = Paper()
        p.word(140, 100, t=1000)
        p.word(100, 100, t=42000)
        (refs, ss), = self.chains(p, p.strokes)
        self.assertEqual(refs, ["g2", "g1"])
        self.assertEqual(ss, p.strokes["g1"] + p.strokes["g2"])
        with patch.object(red_runs, "LINE_PAUSE_MS", 30000):
            self.assertEqual(self.chains(p, p.strokes), [])

    def test_outside_rank_breaks_and_full_chain_restarts(self):
        p = Paper()
        ids = [p.word(100 + 40*i, 100) for i in range(inksheet.JOIN_MAX + 2)]
        self.assertEqual([refs for refs, _ in self.chains(p, ids)], [ids[:-2], ids[-2:]])
        self.assertEqual(self.chains(p, [ids[0], ids[2]]), [])
        self.assertEqual([refs for refs, _ in self.chains(p, ids[::-1], limit=1)], [ids[-2:]])

    def test_block_without_readable_strokes_breaks_chain(self):
        p = Paper()
        p.word(100, 100)
        p.add([[(140, 100), (240, 100)], [(140, 180), (146, 197), (148, 180)]])
        p.word(245, 100)
        # 指定同一段里的三个块，单独守住“整组能认，但排在中间的块只有长划线”。
        rows = [dict(gid=gid, ref=ref, strokes=ss) for gid, ref, ss in
                [("g1", "g1", p.strokes["g1"]), ("g2", "g2:1", p.strokes["g2"][:1]),
                 ("g3", "g3", p.strokes["g3"])]]
        layout = dict(rows=rows, lines=[dict(rows=[0, 1, 2])])
        self.assertEqual(inksheet.reading_strokes(p.strokes["g2"]), p.strokes["g2"][1:])
        self.assertEqual(inksheet.join_chains(p.groups, list(p.strokes.items()), layout=layout), [])


class InkSheetTest(unittest.TestCase):
    def test_marks_and_small_letters(self):
        bar = pen((0, 0), (130, 0))
        wave = pen(*[(10 * i, (i % 2) * 7) for i in range(14)])
        dot = pen((10, 4), (11, 5))
        for ss in ([bar], [wave], [bar, pen((116, -7), (130, 0), (116, 7))], [dot], [dot, dot],
                   [pen((0, 0), (45, 1)), pen((48, 1), (96, 0))],
                   [pen((0, 0), (50, 48), (110, 110))]):
            with self.subTest(mark=ss):
                self.assertTrue(inksheet.mark_only(ss))
        one = pen((0, 0), (26, 1))
        for ss in ([pen((0, 20), (12, 0), (21, 20))], [one], [one, pen((0, 12), (23, 12))],
                   [pen((6, 0), (0, 2), (6, 6), (0, 9))], glyph("十", 0, 10, 10, 20),
                   [bar] + glyph("上", 0, 60, -24, 16) + glyph("下", 300, 60, 8, 16)):
            with self.subTest(letter=ss):
                self.assertFalse(inksheet.mark_only(ss))

    def test_recognizers_get_letters_without_the_underline(self):
        ss = glyph("a", 100, 20, 10, 25) + glyph("b", 400, 50, 10, 25)
        bar = pen((0, 25), (145, 25))
        self.assertEqual(list(inksheet.reading_lines([bar, *ss])), [ss])
        self.assertEqual(list(inksheet.reading_lines([bar])), [])
        self.assertEqual(list(inksheet.reading_lines([{"pts": []}, bar])), [])
        self.assertEqual(list(inksheet.reading_lines([pen((0, 0), (100, 100)),
                                                     pen((86, 95), (100, 100), (95, 86))])), [])

    def test_fraction_stays_in_one_row(self):
        """分子、分数线、分母不拆成几行；下划线不是分数线，一行字加两条下划线照旧分开；两行一样宽的字照旧两行。"""
        num = glyph("n", 100, 55, 0, 20)
        bar = pen((40, 28), (75, 28), sid="bar", t=300)
        den = glyph("d", 400, 57, 36, 20)
        rest = glyph("x", 600, 110, 18, 20) + glyph("y", 800, 140, 18, 20)
        frac = num + [bar] + den + rest
        self.assertTrue(inksheet.line_layout(frac)[1])
        self.assertEqual(len(inksheet.lines(frac)), 1)
        self.assertEqual({s["id"] for s in inksheet.lines(frac)[0]}, {s["id"] for s in frac})
        self.assertEqual([label for label, _ in inksheet.row_cells("g4", frac)], ["g4"])
        # 没有这条规矩时确实会拆开：去掉分数线，分子、分母就不在同一行了
        self.assertGreater(len(inksheet.lines(num + den + rest)), 1)
        text = glyph("a", 100, 300, 0, 20) + glyph("b", 300, 330, 0, 20)
        under = [pen((200, 40), (500, 40), sid="u1", t=900), pen((220, 70), (480, 70), sid="u2", t=1200)]
        self.assertEqual(len(inksheet.lines(text + under)), 3)
        self.assertFalse(inksheet.line_layout(text + under)[1])
        # 手画的坐标轴：很长的横线上面、下面都有字，不是分式，照旧分开
        axis = glyph("w", 100, 120, 0, 20) + [pen((60, 60), (300, 60), sid="ax", t=500)] + glyph("z", 900, 150, 100, 20)
        self.assertEqual(len(inksheet.lines(axis)), 3)
        two = [s for k in range(4) for s in glyph(f"p{k}", 100 * k, 20 + 30 * k, 0, 20)] + \
              [s for k in range(4) for s in glyph(f"q{k}", 900 + 100 * k, 20 + 30 * k, 40, 20)]
        self.assertEqual(len(inksheet.lines(two)), 2)

    def test_long_fraction_and_arrow_with_nearby_text(self):
        num = [pen((85, 89), (90, 71), (95, 89), sid="n")]
        den = [pen((85, 129), (90, 111), (95, 129), sid="d")]
        bar = pen((40, 100), (140, 100), sid="bar")
        head = [(130, 94), (140, 100), (130, 106)]
        for middle, count in (([bar], 1), ([bar, pen(*head)], 3),
                              ([pen((40, 100), (140, 100), *head)], 3),
                              ([bar, pen((160, 109), (165, 91), (170, 109))], 3)):
            with self.subTest(middle=middle):
                self.assertEqual(len(inksheet.lines(num + middle + den)), count)
        outside = [pen((139, 89), (145, 71), (151, 89))]
        self.assertEqual(len(inksheet.lines(num + outside + [bar] + den)), 3)
        # 「十」里的短横也不能从反方向把整根箭杆收为它的分子或分母。
        arrow = pen((40, 100), (140, 100), *head)
        crosses = glyph("u", 100, 90, 71, 18) + [arrow] + glyph("v", 400, 90, 111, 18)
        self.assertEqual(len(inksheet.lines(crosses)), 3)

    def test_two_stroke_symbols_are_read_whole(self):
        """「!」「:」上下两笔：不按行拆开各认各的，下面那一点也不当记号去掉。"""
        for dot, split in ((pen((0, 40), (1, 41), sid="d", t=200), False), (pen((0, 40), (4, 46), sid="d", t=200), True)):
            bang = [pen((0, 0), (0, 30), sid="l", t=100), dot]
            with self.subTest(dot=dot["pts"]):
                if split:  # 前提：点稍大一些时，按位置它确实会被分成两行（真实的纸上就是这样认坏的）
                    self.assertGreater(len(inksheet.lines(bang)), 1)
                self.assertEqual(list(inksheet.reading_lines(bang)), [bang])

    def test_multi_sheet_group_is_all_present_or_all_omitted(self):
        rows = sum((glyph(f"r{i}", 200 * i, 10, 100 * i, 25) for i in range(30)), [])
        sheets = list(inksheet.sheet_pages([("g1", rows)]))
        self.assertEqual([ids for ids, _ in sheets], [["g1"], ["g1"]])
        self.assertEqual(sum(im.height - inksheet.PAD for _, im in sheets),
                         sum(im.height + inksheet.PAD for _, im in inksheet.row_cells("g1", rows)))
        separate = list(inksheet.sheet_pages([("g1", rows[:36]), ("g2", rows[36:])]))
        self.assertEqual([ids for ids, _ in separate], [["g1"], ["g2"]])
        oversized = rows + [dict(s, pts=[[x, y + 4000, p, dt] for x, y, p, dt in s["pts"]]) for s in rows]
        kept = list(inksheet.sheet_pages([("g1", oversized), ("g2", rows[:2])]))
        self.assertEqual([ids for ids, _ in kept], [["g2"]])

    def test_each_row_has_its_own_label_and_scale(self):
        letters = sum((glyph(str(i), i * 200, 20 + 28 * i, 100, 22) for i in range(3)), [])
        leader = pen((130, 46), (130, 176), red=True)
        bars = [pen((0, y), (1800, y), red=True) for y in (162, 205)]
        cells = list(inksheet.row_cells("g1", letters + [leader, *bars]))
        self.assertEqual([label for label, _ in cells], ["g1:1", "g1:2", "g1:3"])
        # 只量黑字，旁边红引线即使很高也不能让这个断言误过。
        im = cells[0][1]
        black_y = [y for y in range(im.height) if any(im.getpixel((x, y)) == inksheet.BLACK for x in range(im.width))]
        self.assertGreaterEqual(max(black_y) - min(black_y) + 1, .6 * inksheet.CHAR_H)
        self.assertTrue(all(any(color == inksheet.RED for _, color in im.getcolors()) for _, im in cells))
        self.assertEqual([k for k, _ in inksheet.row_cells("g1", letters)], ["g1"])

    def test_priority_on_a_page_full_of_marks_and_old_questions(self):
        strokes = []
        for i in range(1, 50):
            t, y = i * 60000, i * 100
            if 31 <= i <= 40:
                strokes.append(pen((0, y), (140 if i % 2 else 1, y), sid=str(i), t=t, red=True))
            else:
                strokes.extend(glyph(str(i), t, 10, y, 24, red=i > 40))
        groups = pages.compute_groups(strokes)
        for i, g in enumerate(groups, 1):
            g.update(inSel=True, answered=i in (42, 44, 46, 48))
        picked = inksheet.pick(groups, {"strokes": strokes})
        ids = [gid for gid, _ in picked]
        self.assertEqual(ids[:5], ["g49", "g47", "g45", "g43", "g41"])
        self.assertEqual(ids[5:9], ["g48", "g46", "g44", "g42"])
        self.assertEqual(ids[-10:], [f"g{i}" for i in range(40, 30, -1)])
        pages_out = list(inksheet.sheet_pages(picked))
        self.assertTrue(set(ids[:5]) <= set(pages_out[0][0]))
        self.assertTrue(any(set(sheet_ids) & set(ids[-10:]) for sheet_ids, _ in pages_out))
        # 同一时刻落笔，答过的红字和黑字同档；再把黑字改晚，它就排前面。
        black, answered = groups[0], groups[41]
        black["t0"] = answered["t0"]
        mine = dict(picked)
        self.assertEqual([gid for gid, _ in inksheet.priority([black, answered], mine)], ["g1", "g42"])
        black["t0"] += 1
        self.assertEqual([gid for gid, _ in inksheet.priority([answered, black], mine)], ["g1", "g42"])

    def test_windows_budget_counts_text_groups_in_priority_order(self):
        groups = [dict(id=f"g{i}", t0=i, red=i in (1, 81, 82)) for i in range(1, 83)]
        strokes = {g["id"]: glyph(g["id"], g["t0"], 100, 100, 25) for g in groups}
        strokes["g82"] = [pen((0, 0), (160, 4))]
        ranked = inksheet.priority(groups, strokes, text_only=True)
        self.assertEqual([gid for gid, _ in ranked[:recognize.MAX_GROUPS]],
                         ["g81", "g1"] + [f"g{i}" for i in range(80, 22, -1)])

    def test_cells_share_a_character_height(self):
        small = inksheet.cell(glyph("s", 0, 100, 100, 20))
        big = inksheet.cell(glyph("b", 0, 100, 100, 90))
        # 字高都缩放到约 CHAR_H（另有上下留白），和原来写多大无关
        self.assertLess(abs(small.height - big.height), 6)
        self.assertLess(abs(small.height - (inksheet.CHAR_H / 1.3 + 24)), 8)
        self.assertIsNone(inksheet.cell([]))

    def test_small_joined_strokes_remain_distinct(self):
        # 三个一笔连写的小字恰好放大四倍。在拐弯下方横扫，每个字应有两段清楚分开的深色像素。
        ss = [pen((x, 5), (x, 0), (x + 4, 0), (x + 4, 5)) for x in (0, 9, 18)]
        im = inksheet.cell(ss)
        self.assertEqual(im.size, (128, 60))
        widths = []
        for y in range(27, 36):
            row = "".join("#" if im.getpixel((x, y))[0] < 128 else " " for x in range(im.width))
            runs = row.split()
            self.assertEqual(len(runs), 6)
            widths.extend(map(len, runs))
        self.assertLessEqual(sum(widths) / len(widths), 4)  # 原算法每段 7 像素
        self.assertTrue(any(20 < r < 255 and r == g == b for _, (r, g, b) in im.getcolors()))

    def test_tall_paragraph_is_shrunk(self):
        lines = sum((glyph(f"l{k}", k * 1000, 100, 100 + k * 40, 30) for k in range(20)), [])
        im = inksheet.cell(lines)
        self.assertLessEqual(im.height, inksheet.CELL_MAX_H)

    def test_lines_split_by_stroke_position(self):
        """识别前按笔画位置分行：两行字分成两行；同一行里高低不齐的笔画、长竖笔不另起一行。"""
        row1 = glyph("a", 0, 100, 100, 30) + glyph("b", 100, 140, 106, 24)
        row2 = glyph("c", 200, 100, 160, 30) + glyph("d", 300, 140, 158, 30)
        tall = [{"id": "t", "t0": 400, "w": 2.1, "pts": [[200, 95, 0.5, 0], [200, 200, 0.5, 60]]}]
        got = inksheet.lines(row2 + tall + row1)
        self.assertEqual([sorted(s["id"] for s in ln) for ln in got],
                         [sorted(s["id"] for s in row1), sorted([s["id"] for s in row2] + ["t"])])
        self.assertEqual(inksheet.lines([]), [])

    def test_sheet_rows_and_pick(self):
        t = 1_700_000_000_000
        strokes = glyph("a", t, 100, 100, 30) + glyph("b", t + 60000, 100, 300, 30, red=True) + glyph("c", t + 120000, 400, 500, 30)
        page = {"strokes": strokes}
        groups = pages.compute_groups(strokes)
        groups[0]["inSel"] = True                       # g1 在圈选范围里，g2 是红笔，g3 都不是
        picked = inksheet.pick(groups, page)
        self.assertEqual([gid for gid, _ in picked], ["g2", "g1"])
        groups[1]["answered"] = True                    # 回答过的红笔问题不进字帖
        self.assertEqual([gid for gid, _ in inksheet.pick(groups, page)], ["g1"])
        del groups[1]["answered"]
        groups[0]["bbox"] = [0, 0, 1, 1]                # 平板上的这一页还没存好：对不上的不要
        self.assertEqual([gid for gid, _ in inksheet.pick(groups, page)], ["g2"])
        cells = [(gid, inksheet.cell(ss)) for gid, ss in picked]
        sheet = inksheet.sheet(cells)
        self.assertEqual(sheet.height, sum(im.height for _, im in cells) + inksheet.PAD * 3)
        self.assertGreater(sheet.width, inksheet.LABEL_W)
        self.assertIsNone(inksheet.sheet([]))


class LineJoinTest(unittest.TestCase):
    """分行时紧接着上一笔写的一笔不单拆成一行（2026-12-15，g112）。平板那份（app.js strokeRows）由 test_coupling 两边比。"""

    def ids(self, ss):
        return [sorted(s["id"] for s in row) for row in inksheet.lines(ss)]

    def ch(self, ss):  # 和 line_layout 估字高的算法一样
        hs = sorted(pages.stroke_box(s)[3] - pages.stroke_box(s)[1] for s in ss)
        return max(8.0, hs[int(len(hs) * .75)]) * 1.3

    def test_last_stroke_of_a_character_stays_on_its_line(self):
        ss, last = red_sentence()
        rows, fraction = inksheet.line_layout(ss)
        self.assertEqual(len(rows), 1)
        self.assertIn(last, rows[0])
        self.assertFalse(fraction)
        # 前提：只按高度，这一笔确实会被单拆成第二行（LINE_JOIN_MS 设成 -1 就是改之前的分法）
        with patch.object(inksheet, "LINE_JOIN_MS", -1):
            self.assertEqual(self.ids(ss)[1:], [["s6"]])
        # 交上来的笔不一定按落笔先后排
        self.assertEqual(len(inksheet.lines(ss[::-1])), 1)

    def test_cases(self):
        for name, (ss, count) in line_cases().items():
            with self.subTest(name):
                self.assertEqual(len(inksheet.lines(ss)), count)
                self.assertFalse(inksheet.line_layout(ss)[1])

    def test_thresholds(self):
        """刚好到时限、距离的并，过一点的不并。"""
        ms = inksheet.LINE_JOIN_MS
        self.assertEqual(len(inksheet.lines(red_sentence(gap=ms)[0])), 1)
        self.assertEqual(len(inksheet.lines(red_sentence(gap=ms + 1)[0])), 2)
        d = inksheet.LINE_JOIN_DIST * self.ch(red_sentence()[0])  # 字高不随末笔落在哪变
        self.assertEqual(len(inksheet.lines(red_sentence(lift=(0, d - .5))[0])), 1)
        self.assertEqual(len(inksheet.lines(red_sentence(lift=(0, d + .5))[0])), 2)

    def test_fraction_written_in_one_go(self):
        """分子、分数线、分母一笔接一笔连着写（并行放得再宽）：照旧一行，照旧记成合过分式（消息靠它判断电脑读法能不能用）。"""
        num = pen((20, 76), (12, 86), (4, 95), sid="n", t=T112)
        bar = pen((3, 100), (20, 100), (40, 100), sid="bar", t=T112 + 50)
        den = pen((39, 104), (30, 114), (22, 127), sid="d", t=T112 + 100)
        for ms, dist in ((inksheet.LINE_JOIN_MS, inksheet.LINE_JOIN_DIST), (10_000, 1.0)):
            with self.subTest(ms=ms, dist=dist), patch.object(inksheet, "LINE_JOIN_MS", ms), \
                    patch.object(inksheet, "LINE_JOIN_DIST", dist):
                rows, fraction = inksheet.line_layout([num, bar, den])
                self.assertEqual(len(rows), 1)
                self.assertTrue(fraction)


class VocabTest(unittest.TestCase):
    def test_extract_terms(self):
        c = vocab.extract("这道题里 S_abc(x) 不是常数 h_{top}；ABCD 的周长，用 PyMuPDF 读 PDF。bbox_inches 是代码名。NOT BLOCKING", quoted=True)
        self.assertEqual(set(c), {"S_abc", "h_{top}", "ABCD", "PyMuPDF"})
        self.assertEqual(vocab.extract("见「勾股定理」和 `一元二次`", quoted=True), Counter({"勾股定理": 1, "一元二次": 1}))

    def test_pick_puts_this_page_first(self):
        doc = Counter({"GPS": 9, "S_abc": 3, "R1x": 1})
        proj = Counter({"ABCD": 2, "Once": 1})
        self.assertEqual(vocab.pick(doc, proj, "这一页讲 S_abc"), ["S_abc", "GPS", "ABCD"])
        self.assertEqual(vocab.pick(doc, proj, "", n=1), ["GPS"])


if __name__ == "__main__":
    unittest.main()
