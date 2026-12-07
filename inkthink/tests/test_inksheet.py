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
