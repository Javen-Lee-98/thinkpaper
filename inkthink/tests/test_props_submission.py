import unittest

import inksheet
import pages
import paragraphs
import prompt
import red_runs
import stitch
from tests.proptools import integers, property_test, towards
from tests.test_relations import Paper


def sheet(p):
    return {"strokes": [s for row in p.strokes.values() for s in row]}


def tick(x, y, arm):
    p = Paper()
    gid = p.add([[(x, y), (x+arm, y+arm), (x+3*arm, y-arm)]], red=True)
    return p, gid


class Submission(unittest.TestCase):
    @property_test(41000, integers((-40, 500), (-100, 400), (2, 200), (0, 5), (0, 1)))
    def test_full_size_page_needs_no_tiles(self, x, y, length, dy, red):
        """原尺寸看得清的小纸面不用再切图。a462635。只画一笔，变长度、斜度、颜色和原点。"""
        p = Paper()
        p.add([[(x, y), (x+length, y+dy)]], red=red)
        self.assertIsNone(stitch.plan(sheet(p), p.groups, p.strokes, dict(x0=x-4, y0=y-4, scale=1)))

    @property_test(42000, integers((1, 4), (1, 5), (0, 1), (0, 1), (0, 1)))
    def test_answer_only_for_sent_ink(self, left, right, sent_second, partial, other_anchor):
        """已经答过同一句的前半，后半的每一笔当时都交过才算答过。b7d3553。变笔数、快照成员及蓝字锚点。"""
        p = Paper()
        p.word(0, 0, n=left, red=True)
        gid = p.word(left*12+4, 0, n=right, red=True)
        first, second = p.groups
        first["answered"] = True
        page = sheet(p)
        page["ai"] = [{"req": "A", "t": 50000, ("on2" if other_anchor else "on"): first["ids"]}]
        sent = set(first["ids"])
        if sent_second:
            sent.update(second["ids"][:-1] if partial else second["ids"])
        added = red_runs.extend_answered(p.groups, page, lambda req: sent if req == "A" else None)
        expected = sent_second and not partial
        self.assertEqual(added, [gid] if expected else [])
        self.assertEqual(bool(second.get("answered")), bool(expected))

    @property_test(43000, integers((6, 96), (0, 2), (0, 1), (-50, 50)))
    def test_long_rule_is_still_a_question(self, length, recognition, vertical, at):
        """短线是记号，超过一个字宽的划线仍是问题。b7d3553。跨过 40 的边界，变方向和识别结果。"""
        g = dict(id="g1", t0=1, t1=2, red=True, n=1, bbox=[at, at, at+(1 if vertical else length),
                                                            at+(length if vertical else 1)])
        if recognition:
            g["reco"] = [["一", "—"][recognition-1]]
        red_runs.lone_marks([g])
        self.assertEqual(prompt.asking(g), length > 40)

    @property_test(44000, integers((2, 6), (1, 16), (100, 1500), (0, 1)))
    def test_black_sentence_keeps_addresses(self, n, gap, dt, latin):
        """一句黑字在消息里合成一行，各组号和读法仍一一对应。71e97c7。变组数、间距、停顿和中英文。"""
        p = Paper()
        ids = [p.word(50+i*(31+gap), 50, t=1000+i*dt) for i in range(n)]
        tokens = [(f"word{i}" if latin else "春夏秋冬风雨"[i]) for i in range(n)]
        reads = [dict(ids=g["ids"], text=s, t=50000) for g, s in zip(p.groups, tokens)]
        rows = paragraphs.table(dict(sheet(p), reads=reads), p.groups, p.strokes,
                                dict(x0=0, y0=0, x1=900, y1=800), False, 0)
        self.assertEqual([r["group"] for r in rows], ids)
        self.assertEqual(prompt.paragraph_table(rows), "")  # 没核过的不写给 AI（2026-12-17 用户定）；合行照确认过的查
        checked = [dict(r, pid="P" + r["group"][1:], status="已确认") for r in rows]
        lines = [s for s in prompt.paragraph_table(checked).splitlines() if "｜黑｜" in s]
        self.assertEqual(len(lines), 1)
        self.assertIn("、".join(ids) + "｜", lines[0])
        self.assertTrue(lines[0].endswith((" " if latin else "").join(tokens)), lines[0])

    @unittest.expectedFailure
    @property_test(45000, integers((1, 16), (0, 40), (0, 40)), shrink=towards(1, 0, 0))
    def test_lone_tick_uses_no_sheet_slot(self, arm, x, y):
        """单独表示看过的勾不占字帖格。待定表 C 293。变两臂的长度和位置，按交稿先配图后认字的顺序运行。修好时去掉 expectedFailure。"""
        # seed=45000；一组一笔，一个勾；输入缩至 (1, 0, 0)。
        p, gid = tick(x, y, arm)
        page = sheet(p)
        picked = inksheet.pick(p.groups, page, p.strokes)
        p.groups[0]["reco"] = ["✓"]
        self.assertEqual(red_runs.lone_marks(p.groups), [gid])
        self.assertNotIn(gid, [k for k, _ in picked])

    @unittest.expectedFailure
    @property_test(46000, integers((2, 14), (0, 80), (0, 80)), shrink=towards(2, 0, 0))
    def test_lone_tick_uses_no_local_tile(self, arm, x, y):
        """单独表示看过的勾不应独占局部图。待定表 C 293。给缩小的总览放一个勾，变勾的位置和臂长。修好时去掉 expectedFailure。"""
        # seed=46000；一组一笔，三点 (0,0)、(2,2)、(6,-2)，总览比例 0.25。
        p, gid = tick(x, y, arm)
        page = dict(sheet(p), h=4800)
        plan = stitch.plan(page, p.groups, p.strokes, dict(x0=0, y0=0, scale=.25), since=500)
        p.groups[0]["reco"] = ["✓"]
        self.assertEqual(red_runs.lone_marks(p.groups), [gid])
        tiles = plan["tiles"] if plan else []
        self.assertFalse(any(t["groups"] == [gid] for t in tiles))

    @property_test(47000, integers((0, 500), (0, 500)), shrink=towards(0, 0))
    def test_single_red_point_is_a_mark(self, x, y):
        """孤零零点下的红点，即使没有认出字也不算问题。b7d3553 与产品条目 293。变单点的纸上位置。"""
        # seed=47000；原点一个采样点、笔宽 1、没有 OCR 候选。
        p = Paper()
        p.add([[(x, y)]], red=True)
        red_runs.lone_marks(p.groups)
        self.assertFalse(prompt.asking(p.groups[0]))

    @property_test(48000, integers((-60, 90), (-60, 90), (160, 410), (150, 340), (2, 12)))
    def test_tile_matches_last_writing_window(self, x, y, width, height, half_scale):
        """交局部图时，保留这一组最后落笔时看到的窗口和倍率。d06a2cc。变窗口原点、长宽和缩放，前后两笔记不同窗口。"""
        p = Paper()
        gid = p.word(x+25, y+30)
        pens = p.strokes[gid]
        clip = [x, y, x+width, y+height]
        pens[0]["vw"] = dict(clip=[x-10, y-8, x+width, y+height], s=1)
        pens[-1]["vw"] = dict(clip=clip, s=half_scale/2)
        plan = stitch.plan(sheet(p), p.groups, p.strokes, dict(x0=0, y0=0, scale=.25), since=0)
        tile, = plan["tiles"]
        self.assertEqual(tile["clip"], clip)
        self.assertAlmostEqual(tile["scale"], min(1600/max(width, height), half_scale/2))
