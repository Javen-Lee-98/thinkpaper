"""用原笔迹验证书写过程里的组号、弃判、投递篇幅和耗时。"""
import json
import tempfile
import unittest
from time import perf_counter

import pages
import prompt
import relations


class Paper:
    def __init__(self):
        self.groups = []
        self.strokes = {}

    def add(self, paths, t=None, red=False):
        i = len(self.groups) + 1
        t = i * 1000 if t is None else t
        ss = [dict(id=f"s{i}-{j}", w=1, t0=t + j * 20, c="r" if red else "",
                   pts=[[x, y, .5, k] for k, (x, y) in enumerate(path)]) for j, path in enumerate(paths)]
        box = pages.stroke_box(ss[0])
        for s in ss[1:]:
            box = pages.union(box, pages.stroke_box(s))
        gid = f"g{i}"
        self.groups.append(dict(id=gid, ids=[s["id"] for s in ss], bbox=box, t0=t, t1=pages.stroke_t1(ss[-1]),
                                n=len(ss), red=red, inSel=True))
        self.strokes[gid] = ss
        return gid

    def word(self, x, y, n=3, **kw):
        # 每笔字框高 20，估得 h=26；中间横画的采样点占一半，可验证划线确实碰过墨迹。
        return self.add([[(u, y), (u, y + 9), (u + 2, y + 9), (u + 5, y + 9), (u + 7, y + 18)]
                         for u in (x + 12 * j for j in range(n))], **kw)

    def describe(self, blue=()):
        return relations.describe(self.groups, self.strokes, blue)


def example():
    p = Paper()
    p.word(100, 100)
    p.word(300, 100)
    p.word(100, 250)
    p.word(300, 250)
    p.word(146, 100, n=1, t=41000)
    p.add([[(285, 85), (350, 85), (350, 135), (285, 135), (285, 85)]], t=44000)
    p.add([[(90, 278), (155, 278)]], t=47000)
    p.word(300, 283, red=True, t=50000)
    return p


class RelationsTest(unittest.TestCase):
    def test_page_layout_is_the_layout_describe_uses(self):
        """连起来认、表里合行、一句红笔都用 page_layout（M1）：它得和书写过程里说位置的那份版面是同一份。"""
        import structure
        p = example()
        seen = []
        build = structure.build
        structure.build = lambda *a, **k: seen.append(build(*a, **k)) or seen[-1]
        try:
            p.describe()
        finally:
            structure.build = build
        self.assertEqual(len(seen), 1)
        self.assertEqual(relations.page_layout(p.groups, p.strokes), seen[0])
        no_time = [{k: v for k, v in g.items() if k != "t0"} for g in p.groups]  # 整本检测复原的组可能没有 t0
        self.assertTrue(relations.page_layout(no_time, p.strokes)["lines"])
        only_marks = Paper()
        only_marks.add([[(0, 0), (200, 0)]])
        self.assertEqual(relations.page_layout(only_marks.groups, only_marks.strokes), {"rows": [], "lines": [], "blocks": []})

    def test_revisit_time_direction_and_distance(self):
        for x, y, t, side in [(62, 0, 34000, "右侧"), (-55, 0, 34000, "左侧"),
                              (0, -50, 34000, "上方"), (0, 52, 34000, "下方"),
                              (62, 0, 30000, ""), (85, 0, 34000, "")]:
            with self.subTest(x=x, y=y, t=t):
                p = Paper()
                p.word(0, 0)
                gid = p.word(x, y, t=t)
                self.assertEqual(p.describe().get(gid, ""), f"回头补写，写在 g1 {side}" if side else "")

    def test_revisit_between_two_and_red_without_pause(self):
        p = Paper()
        p.word(0, 0)
        p.word(92, 0)
        gid = p.word(46, 0, t=40000)
        self.assertEqual(p.describe()[gid], "回头补写")
        p = Paper()
        p.word(0, 0, red=True)
        gid = p.word(47, 0, red=True)
        self.assertEqual(p.describe()[gid], "回头补写，写在 g1 右侧")

    def test_revisit_still_mentions_older_neighbor(self):
        p = Paper()
        p.word(0, 0)
        p.word(62, 22, t=40500)
        gid = p.word(62, 0, t=41000)
        self.assertEqual(p.describe()[gid], "回头补写，写在 g1 右侧")

    def test_continuations(self):
        for x, y, words in [(50, 7, "接在 g1 右侧，同一行"), (0, 43, "接在 g1 下方"),
                            (50, 10, ""), (56, 0, "接在 g1 右侧，同一行"), (61, 0, ""), (0, 52, "")]:
            with self.subTest(x=x, y=y):
                p = Paper()
                p.word(0, 0)
                p.word(320, 300)
                gid = p.word(x, y)
                self.assertEqual(p.describe().get(gid, ""), words)
        for x, y in [(50, 0), (0, 43)]:
            p = Paper()
            p.word(0, 0)
            self.assertNotIn(p.word(x, y), p.describe())

    def test_continuation_blocked_by_third_group(self):
        p = Paper()
        p.word(0, 0)
        p.add([[(39, 2), (40, 2)]])
        gid = p.word(50, 0)
        self.assertNotIn(gid, p.describe())

    def test_continuation_between_before_time_threshold(self):
        for second, current in [((92, 0), (46, 0)), ((16, 1), (0, 36))]:
            p = Paper()
            p.word(0, 0)
            p.word(*second)
            p.word(900, 900)
            gid = p.word(*current)
            self.assertEqual(p.describe().get(gid, ""), "")

    def test_red_text_projection_and_second_nearest(self):
        for x, y, expected in [(0, 33, "在 g1 正下方"), (13, 33, "在 g1 正下方"),
                               (20, 34, ""), (0, 100, "")]:
            with self.subTest(x=x, y=y):
                p = Paper()
                p.word(0, 0)
                gid = p.word(x, y, red=True)
                self.assertEqual(p.describe().get(gid, ""), expected)
        p = Paper()
        p.word(0, 0)
        p.word(0, 68)
        gid = p.word(0, 33, red=True)
        self.assertEqual(p.describe()[gid], "位于 g1 与 g2 之间")
        p.groups[-1]["note_on"] = "已有短批注"
        self.assertNotIn(gid, p.describe())

    def test_nearby_runner_up_without_clear_edge(self):
        p = Paper()
        p.word(0, 0)
        p.word(0, 80)
        gid = p.word(0, 33, red=True)
        # 次近行离红字超过一个字高，两处的距离差又不足 0.75h。
        self.assertNotIn(gid, p.describe())

    def test_blue_anchors(self):
        p = Paper()
        gid = p.word(130, 20, red=True)
        for kind, name in [("figure", "图"), ("sketch", "示意图"), ("formula", "公式")]:
            item = dict(type=kind, id="a3", hit=[0, 0, 120, 80])
            self.assertEqual(p.describe(relations.blue_targets({"ai": [item]}))[gid], f"在{name}（a3）右侧")
            item["id"] = "internal-uuid"
            self.assertEqual(p.describe(relations.blue_targets({"ai": [item]}))[gid], f"在{name}右侧")
            for ai in ("Codex", "Gemini", "Claude"):
                item["author"] = {"sid": "sample", "ai": ai}
                self.assertEqual(p.describe(relations.blue_targets({"ai": [item]}))[gid], f"在 {ai} 的{name}右侧")
            item["dismissed"] = True
            self.assertEqual(relations.blue_targets({"ai": [item]}), [])
        note = dict(type="note", id="a2", text="示例", lay=dict(x=0, y=0, lines=["示例"], fs=20))
        p = Paper()
        gid = p.word(0, 34, red=True)
        self.assertEqual(p.describe(relations.blue_targets({"ai": [note]}))[gid], "在蓝字批注（a2）正下方")
        note.update(id="internal", author={"sid": "sample", "ai": "Codex"})
        self.assertEqual(p.describe(relations.blue_targets({"ai": [note]}))[gid], "在 Codex 的蓝字批注正下方")
        # 名字照服务那边合并空白、截到 40 字；以中文结尾时「的」前面不加空格
        for ai, words in (("通义千问", "在通义千问的蓝字批注正下方"), ("  My\n  Bot ", "在 My Bot 的蓝字批注正下方"),
                          ("x" * 50, "在 " + "x" * 40 + " 的蓝字批注正下方"), (" \t", "在蓝字批注正下方"), (7, "在蓝字批注正下方")):
            note.update(author={"sid": "sample", "ai": ai})
            self.assertEqual(p.describe(relations.blue_targets({"ai": [note]}))[gid], words, ai)

    def test_circle_full_partial_and_bbox_corner(self):
        for x, expected in [(48, "圈住 g1、g2"), (66, "圈住 g1（边缘擦到 g2）"), (78, "圈住 g1")]:
            p = Paper()
            p.word(0, 0)
            p.word(x, 0)
            gid = p.add([[(-5, -12), (82, -12)], [(82, -12), (82, 38)],
                         [(82, 38), (-5, 38)], [(-5, 38), (-5, -12)]])
            self.assertEqual(p.describe()[gid], expected)
        p = Paper()
        p.word(60, 58)
        gid = p.add([[(0, 0), (90, 0), (0, 90), (0, 0)]])
        self.assertNotIn(gid, p.describe())

    def test_circle_rejects_open_small_and_edge_only(self):
        for path in [[(-8, -8), (40, -8), (40, 33), (10, 33)],
                     [(-3, -2), (34, -2), (34, 20), (-3, 20), (-3, -2)],
                     [(17, -8), (65, -8), (65, 33), (17, 33), (17, -8)]]:
            p = Paper()
            p.word(0, 0)
            gid = p.add([path])
            self.assertNotIn(gid, p.describe())

    def test_lines_hit_ink_or_underline(self):
        for y, expected in [(9, "划在 g1 上面"), (5, ""), (25, "画在 g1 下方"), (37, ""), (55, "")]:
            p = Paper()
            p.word(0, 0)
            gid = p.add([[(-12, y), (60, y)]], red=True)
            self.assertEqual(p.describe().get(gid, ""), expected)

    def test_uncertain_lines(self):
        # 一道线跨两组：以前不说（只认正好一组），2026-11-29 起按版面的行说出是哪几块
        for y, expected in ((9, "划在 g1、g2 上面"), (25, "画在 g1、g2 下方（整行）")):
            p = Paper()
            p.word(0, 0)
            p.word(41, 0)
            gid = p.add([[(-12, y), (95, y)]])
            self.assertEqual(p.describe().get(gid), expected)
        p = Paper()
        p.word(0, 0)
        gid = p.add([[(20, 25), (90, 25)]])
        self.assertNotIn(gid, p.describe())

    def test_local_height_and_sparse_fallback(self):
        p = Paper()
        for i in range(6):
            p.word(1000 + i * 60, 0)
        for i in range(3):
            p.add([[(i * 180, 0), (i * 180 + 20, 50), (i * 180, 90)]])
        gid = p.word(64, 0, n=1, t=50000)
        # 这一带有三个大字；用全页的小字高本会弃判。
        self.assertEqual(p.describe().get(gid), "回头补写，写在 g7 右侧")
        p.groups.pop(7)
        self.assertNotIn(gid, p.describe())

    def test_prompt_line_ends_and_no_process(self):
        p = example()
        p.groups[4].update(reco=["甲"], revisit=True)
        phrases = p.describe()
        timeline = prompt.build_timeline(p.groups, 55000, True, relations=phrases)
        for gid, words in zip(("g5", "g6", "g7", "g8"),
                              ("回头补写，写在 g1 右侧", "圈住 g2", "画在 g3 下方", "在 g4 正下方")):
            line, = [s for s in timeline.splitlines() if s.startswith(gid + "｜")]
            self.assertTrue(line.endswith("｜" + words), line)
        self.assertNotIn("回头补写（写在较早的笔迹旁边）", timeline)
        self.assertNotIn("圈住", prompt.build_timeline(p.groups, 55000, False, relations=phrases))

    def test_142_groups_time_and_message_budget(self):
        p = Paper()
        for i in range(142):
            p.word(i * 47, 0, t=40000 * i, red=(i == 1))
        start = perf_counter()
        phrases = p.describe()
        timeline = prompt.build_timeline(p.groups, 6000000, True, relations=phrases)
        self.assertLess(perf_counter() - start, .050)
        self.assertGreater(len(phrases), 60)
        retained = [line for line in timeline.splitlines() if line.endswith(tuple(phrases.values()))]
        self.assertEqual(len(retained), 60)
        self.assertTrue(retained[0].startswith("g2｜"))
        self.assertTrue(retained[-1].startswith("g142｜"))

    def test_scan_shares_budget_across_pages(self):
        infos = []
        for no in range(2):
            p = Paper()
            for i in range(70):
                p.word(i * 47, 0, t=40000 * i, red=(no == 1 and i == 1))
                p.groups[-1]["inSel"] = i < 40
            infos.append(dict(no=no + 1, label="纸", image="图", scale=1, groups=p.groups, relations=p.describe()))
        text = prompt.build_scan_message("本", infos, "sub")
        phrases = {s for info in infos for s in info["relations"].values()}
        kept = [ln for ln in text.splitlines() if ln.rsplit("｜", 1)[-1] in phrases]
        self.assertEqual(len(kept), 60)
        self.assertTrue(all(ln.startswith("★") for ln in kept))
        self.assertTrue(any("红笔" in ln for ln in kept))

    def test_saved_page_and_scan(self):
        from tests.test_server import make_app, send_payload
        p = example()
        page = {"strokes": [s for ss in p.strokes.values() for s in ss]}
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(tmp)
            app.save_page("scratch", 0, json.dumps(page), client="t")
            _, single = app.save_submission(dict(send_payload(), groups=p.groups, relations={"g1": "旧关系"}))
            _, scan, _ = app.scan("scratch")
        for text in (single, scan):
            self.assertNotIn("旧关系", text)
            for words in ("回头补写，写在 g1 右侧", "圈住 g2", "画在 g3 下方", "在 g4 正下方"):
                self.assertIn("｜" + words, text)
