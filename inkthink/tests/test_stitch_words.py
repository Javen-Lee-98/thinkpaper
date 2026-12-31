"""走 W（有定位图）的消息里那几句固定的话，对着 plan 和笔迹逐句核（用户 2026-12-17 定改，〔2026-12-17-1〕）：
随机造页，走 stitch.plan → w_tiles → render_locator（画图换成替身，只收它要画的名牌和框）→ prompt.stitch_lines，
从拼出来的行里把话读回来核，不照抄产品的算法：实线框的片确实画到了、名牌上的字就是消息里写的那个、
「没有局部图的未答红笔」那张名单一组不多一组不少。
还造一页字帖放不下的，走到「其余待答组在定位图上找编号」那两句。套索、快照、退路的老话逐字不变，由金样和 test_prompt_en 的旧代码对照守着。"""
import json
import random
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上
import test_server as ts  # noqa: E402
from test_inksheet import glyph, pen  # noqa: E402
from test_stitch import fixture, screenshot  # noqa: E402
from test_stitch_w import written  # noqa: E402

import inksheet  # noqa: E402
import locator  # noqa: E402
import pages  # noqa: E402
import prompt  # noqa: E402
import red_runs  # noqa: E402
import stitch  # noqa: E402

CROP = dict(x0=0, y0=0, x1=4000, y1=3000, scale=.25)
D = Path("E:\\d")
PAGES = 600


def scene(seed):
    """编一页：几处写字（带书写窗口，有的组压着窗口边），没有窗口的旧字、挤在一起的小字（退回的块），红笔问题和单笔的红记号，
    有的答过、有的整组擦掉；起算时刻、段落表里不留的组、点「AI」时的窗口也随机。"""
    r = random.Random(seed)
    rows, t = [], 1000

    def add(x, y, size, red, vw=None, one=False):
        ss = glyph(f"s{len(rows)}", t, x, y, size, red)
        if one:  # 一道长波浪线：红的就是红笔记号
            ss = [pen(*[(x + 60 * i, y + 7 * (i % 2)) for i in range(12)], sid=f"s{len(rows)}", t=t, red=red)]
        for s in ss:
            if vw:
                s["vw"] = dict(clip=list(vw["clip"]), s=vw["s"])
        rows.append(ss)

    for _ in range(r.randint(1, 6)):
        w = r.choice([250, 400, 600, 900, 1400])
        h = round(w * r.uniform(.5, .9))
        x, y = r.randint(0, 3400), r.randint(0, 2500)
        vw = dict(clip=[x, y, x + w, y + h], s=r.choice([.6, 1, 1.5, 2, 3]))
        size = r.choice([14, 20, 28, 36])
        for _ in range(r.randint(1, 7)):
            edge = r.random() < .15
            add(x + w - 5 if edge else r.uniform(x + 20, x + w - 20), r.uniform(y + 10, y + h - 40), size,
                r.random() < .35, None if r.random() < .2 else vw, r.random() < .15)
            t += r.choice([300, 300, 2000])
        t += r.randint(1000, 30000)
    for _ in range(r.randint(0, 3)):  # 挤在一起的一大片字，没有窗口：旧局部图里字太小，切成块
        x, y, wide = r.uniform(100, 2600), r.uniform(100, 2300), r.randint(6, 28)
        for j in range(r.randint(6, 70)):
            add(x + 48 * (j % wide), y + 60 * (j // wide), 14, r.random() < .3)
            t += 300
    for _ in range(r.randint(0, 2)):  # 更小更挤的字
        x, y = r.uniform(200, 3300), r.uniform(200, 2600)
        for j in range(r.randint(15, 40)):
            add(x + r.choice([13, 45]) * (j % 20), y + 40 * (j // 20), r.choice([9, 14]), r.random() < .3)
            t += 200
    for _ in range(r.randint(0, 6)):
        add(r.uniform(50, 3900), r.uniform(50, 2900), r.choice([20, 28, 36]), r.random() < .5)
        t += 500
    page, groups, mine = fixture(rows)
    for g in groups:
        if g["red"] and r.random() < .3:
            g["answered"] = True
        if r.random() < .05:
            for s in rows[int(g["id"][1:]) - 1]:
                s["erasedAt"] = t + 100
            g.update(erased=g["n"], erasedAt=t + 100)
    mine = pages.sent_groups(groups, page)
    stamps = sorted(g["t1"] for g in groups)
    since = r.choice([None, 0, stamps[len(stamps) // 2], stamps[-1] + 1])
    black = [g["id"] for g in groups if not g["red"] and g["id"] in mine]
    unread = set(r.sample(black, r.randint(0, len(black))))
    if r.random() < .2:  # 平板报了一组红笔、存着的页里找不到它的笔
        groups.append(dict(id=f"g{len(groups) + 1}", ids=["none"], red=True, n=2, erased=0, t0=t, t1=t + 100, inSel=True,
                           bbox=[10, 10, 40, 40]))
    omit = frozenset(r.sample([g["id"] for g in groups], r.randint(0, min(2, len(groups)))) if r.random() < .3 else ())
    click = None
    if r.random() < .4:
        x, y = r.randint(0, 3000), r.randint(0, 2000)
        click = stitch.click_window(dict(clip=[x, y, x + 900, y + 600], s=r.choice([1, 2])), [0, 0, 4000, 3000])
    return page, groups, mine, since, omit, unread, click


def box_of(ss):
    return stitch.bounds(pages.stroke_box(s) for s in ss)


def draws(tile, gid):
    """这张图画不画这一组的笔（不管在不在框里）：写字窗口图、窗口图和从它们切出的块整框都画，别的块只画自己那几组。"""
    whole = tile["file"] == "window.png" or tile.get("written") or (tile.get("cut") or {}).get("ink") == "all"
    return bool(whole) or gid in tile["groups"]


def inked(ss, box):
    """这几笔真有一段（或一个点）落在框里：沿每段线密密地取点看，不借产品的算法。"""
    for s in ss:
        for a, b in zip(s["pts"], s["pts"][1:] or s["pts"]):
            n = 1 + int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) * 2)
            if any(box[0] <= a[0] + (b[0] - a[0]) * i / n <= box[2] and box[1] <= a[1] + (b[1] - a[1]) * i / n <= box[3] for i in range(n + 1)):
                return True
    return False


def ids_in(words):
    """「g1–g3、g5」「g1……g9（共 11 组）」写成组号的集合；列不全的（……）交回 None。"""
    if "……" in words or "..." in words:
        return None
    out = set()
    for a, b in re.findall(r"g(\d+)(?:–g(\d+))?", words):
        out.update(f"g{n}" for n in range(int(a), int(b or a) + 1))
    return out


class RandomPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases, cls.fallback = [], 0
        for seed in range(710000, 710000 + PAGES):
            page, groups, mine, since, omit, unread, click = scene(seed)
            plan = stitch.plan(page, groups, mine, CROP, since, False, (), click, omit)
            if not plan:
                continue
            reds = stitch.w_reds(groups, omit)
            out = stitch.w_tiles(plan, page, groups, mine, since, omit, unread, reds)
            if not out.get("locator"):
                cls.fallback += 1
                assert out is plan  # 一张也没挑到：老话配老名单，两个键不动
                continue
            plates = []

            def draw(page, base_h, bg, clip, scale, boxes, path, *, ranges=(), **kw):
                plates.extend(ranges)
                return dict(labeled=list(boxes), missing=[])

            with patch.object(locator, "draw_locator", draw):
                stitch.render_locator(out, D, page, mine, 1414, None)
            cls.cases.append((seed, out, groups, mine, omit, plates))

    def test_enough_kinds_of_pages(self):
        """造的页走到了各种情形，下面几项不是空过。"""
        tiles = [t for _, p, *_ in self.cases for t in p["tiles"]]
        self.assertGreater(len(self.cases), PAGES * .7)
        self.assertGreater(sum(t.get("kind") == "window" for t in tiles), 40)
        self.assertGreater(sum(t.get("kind") == "block" for t in tiles), 40)
        self.assertGreater(sum(t["file"] == "window.png" for t in tiles), 10)
        self.assertGreater(sum((t.get("cut") or {}).get("parts", 1) > 1 for t in tiles), 20)

    def test_solid_frames_are_drawn_and_dashed_have_no_image(self):
        """「实线框的片有局部图或窗口图（可能只画到其中一部分），虚线框的片没有专门的局部图」：render 把有图认领的片画实线框。"""
        solid_n = dashed_n = partial = 0
        for seed, p, _, mine, _, _ in self.cases:
            solid = {r for t in p["tiles"] for r in t["regions"]}
            for r in p["regions"]:
                if r["id"] not in solid:
                    dashed_n += 1
                    continue
                if not r["groups"]:
                    continue
                solid_n += 1
                shown = [k for k in r["groups"] if any(draws(t, k) and pages.box_dist(t["clip"], box_of(mine[k])) == 0 for t in p["tiles"])]
                self.assertTrue(shown, (seed, r["id"], r["groups"]))
                partial += any(not any(draws(t, k) and stitch.contains(t["clip"], box_of(mine[k])) for t in p["tiles"]) for k in r["groups"])
        self.assertGreater(solid_n, 100)
        self.assertGreater(dashed_n, 50)
        self.assertGreater(partial, 10)  # 「可能只画到其中一部分」真有这种

    def test_blocks_are_named_after_what_they_draw(self):
        """退回的块在消息里叫什么片，图里就真有那几片的笔；它自己的组所在的片一个不少（不然画了的片会在总览上画成虚线框）。"""
        blocks = renamed = 0
        for seed, p, _, mine, _, _ in self.cases:
            members = {r["id"]: r["groups"] for r in p["regions"]}
            for t in p["tiles"]:
                if t.get("kind") != "block":
                    continue
                blocks += 1
                for r in t["regions"]:
                    self.assertTrue(not members[r] or any(draws(t, k) and inked(mine[k], t["clip"]) for k in members[r]), (seed, t["file"], r))
                self.assertLessEqual({r for r, ks in members.items() if any(k in t["groups"] and inked(mine[k], t["clip"]) for k in ks)},
                                     set(t["regions"]), seed)
                renamed += (t.get("cut") or {}).get("parts", 1) > 1
        self.assertGreater(blocks, 40)
        self.assertGreater(renamed, 20)

    def test_regions_go_by_the_ink_not_the_outer_box(self):
        """独立审查造的（2026-12-22 第二轮）：旧折线的外框碰到块、笔全在块外，块不认领它那一片；只画了连线的块一片也不带。"""
        a, b, link = glyph("a", 1000, 100, 100, 30), [pen((400, 1700), (1800, 1700), (1800, 500), sid="b", t=2000)], glyph("c", 3000, 300, 300, 30)
        mine = {"g1": a, "g2": b, "g3": link}
        mine["g4"] = [pen((900, 900), sid="d", t=4000)]  # 点了一下
        regions = [dict(id="R1", groups=["g1"]), dict(id="R2", groups=["g2"]), dict(id="R3", groups=["g4"])]  # g3 是连线，不属于哪一片
        cut = lambda *ks, clip: dict(kind="block", file="local-1.png", regions=["R1"], groups=list(ks), clip=clip, scale=1)
        for tile, want in ((cut("g1", "g2", clip=[0, 0, 700, 700]), ["R1"]), (cut("g3", clip=[250, 250, 400, 400]), []),
                           (cut("g2", clip=[1700, 1000, 1900, 1200]), ["R2"]), (cut("g4", clip=[850, 850, 950, 950]), ["R3"])):
            stitch.own_regions([tile], regions, mine)
            self.assertEqual(tile["regions"], want)
        self.assertEqual(prompt.tile_regions(dict(regions=[], cut=dict(part=2, parts=3))), "第 2 块")
        self.assertEqual(prompt.tile_regions(dict(regions=[], cut=dict(part=2, parts=3)), "en"), "part 2")

    def test_block_that_draws_none_of_its_mothers_regions(self):
        """独立审查造的（2026-12-22）：远处一组没有窗口的旧字切成块，块带着母图的 R1、画的却是 R2 的组。"""
        page, groups, mine = fixture([written("a", 1000, 100, 100, [0, 0, 2600, 600], .5, red=True), glyph("b", 2000, 2200, 100, 30)])
        crop = dict(x0=0, y0=0, x1=4000, y1=640, scale=.3)
        p = stitch.w_tiles(stitch.plan(page, groups, mine, crop, 9000), page, groups, mine, 9000, frozenset(), {"g2"}, [])
        owner = {k: r["id"] for r in p["regions"] for k in r["groups"]}
        tile, = p["tiles"]
        self.assertEqual((tile["groups"], tile["regions"]), (["g2"], [owner["g2"]]))

    def test_list_of_red_groups_without_a_picture(self):
        """「没有局部图的未答红笔问题：…；没有局部图的红笔记号：…」：列出的组都没有整组画在哪张局部图、窗口图里，该列的一组不漏。
        该列的 = 还要回答的红笔（没答过、没整组擦掉、段落表里留图的）。没有一行要认的字的算记号（和 stitch.plan 的 marks 同一个判法）。"""
        listed = both = clipped = undrawn = 0
        for lang, heads in (("zh", ("没有局部图的未答红笔问题：", "没有局部图的红笔记号：")),
                            ("en", ("Unanswered red-pen questions without a detail image: ", "Red-pen marks without a detail image: "))):
            for seed, p, groups, mine, omit, _ in self.cases:
                want = set()
                lone = red_runs.lone_marks([dict(g) for g in groups])  # 单独的红勾、一短道线：不用答，不列
                for g in groups:
                    if not g["red"] or g.get("answered") or g["id"] in omit or g["n"] <= g["erased"] or g["id"] in lone:
                        continue
                    k = g["id"]
                    inside = [t for t in p["tiles"] if k in mine and stitch.contains(t["clip"], box_of(mine[k]))]
                    if not any(draws(t, k) for t in inside):
                        want.add(k)
                        undrawn += bool(inside)
                        clipped += k in mine and any(draws(t, k) and pages.box_dist(t["clip"], box_of(mine[k])) == 0 for t in p["tiles"])
                marks = {k for k in want if k in mine and not any(inksheet.reading_lines(mine[k]))}
                _, details = prompt.stitch_lines(p, D / "crop.jpg", "N", lang=lang)
                line = [s for s in details if heads[0] in s or heads[1] in s]
                self.assertEqual(len(line), bool(want), (seed, want))
                self.assertFalse([s for s in details if "只在总览里：" in s or "only in the overview" in s])
                if not want:
                    continue
                for head, ids in zip(heads, (want - marks, marks)):
                    self.assertEqual(head in line[0], bool(ids), seed)
                    if ids:
                        words = re.split("[；;（(]", line[0].split(head)[1].replace("（共", "［共").replace("(", "（", 1))[0]
                        got = ids_in(words)
                        self.assertIn(got, (None, ids), (seed, head))
                        listed += got is not None
                        both += bool(marks and want - marks)
                self.assertEqual(set(p["overview_only"]), want, seed)  # 列不全（……）的也查
                self.assertEqual(set(p["overview_marks"]), marks, seed)
        self.assertGreater(listed, 100)
        self.assertGreater(both, 20)
        self.assertGreater(clipped, 10)  # 只切到一部分的算没有图
        self.assertGreater(undrawn, 10)  # 框在块里、但块不画它的也算没有图

    def test_list_does_not_depend_on_marks_added_meanwhile(self):
        """挑图和给组加 lone_mark（认字后主线程做的）同时跑：名单用交进来的那份，不在 w_tiles 里现判，结果不变。"""
        done = 0
        for seed in range(710000, 710060):
            page, groups, mine, since, omit, unread, click = scene(seed)
            plan = stitch.plan(page, groups, mine, CROP, since, False, (), click, omit)
            if not plan:
                continue
            reds = stitch.w_reds(groups, omit)
            want = stitch.w_tiles(plan, page, groups, mine, since, omit, unread, reds)
            real = stitch.writing_windows

            def meanwhile(*a):
                for g in groups:
                    if g["red"]:
                        g["lone_mark"] = True
                return real(*a)

            with patch.object(stitch, "writing_windows", meanwhile):
                got = stitch.w_tiles(plan, page, groups, mine, since, omit, unread, reds)
            self.assertEqual(got, want, seed)
            done += bool(want.get("locator") and want["overview_only"])
        self.assertGreater(done, 20)

    def test_words_and_name_plates(self):
        """每张局部图那一行说的名牌，就是定位图上交给画图的那个名字，框也是这张图的范围；老话一句不出现。"""
        for lang, says in (("zh", "编号看定位图上名牌写着 {} 的框里"), ("en", "inside the frame whose name tag says {};")):
            for seed, p, _, _, _, plates in self.cases:
                for frames in (False, True):
                    images, details = prompt.stitch_lines(p, D / "crop.jpg", "N", frames, lang=lang)
                    whole = "\n".join(images + details)
                    self.assertIn(prompt.text("STITCH_FRAMES_LOC_P" if frames else "STITCH_FRAMES_LOC", lang), images[0])
                    for old in ("STITCH_FRAMES", "STITCH_FRAMES_P"):
                        self.assertNotIn(prompt.text(old, lang), whole)
                    self.assertNotIn("同名的框" if lang == "zh" else "with the same name", whole)
                    self.assertEqual([n for n, _ in plates], p["locator"]["ranges"], seed)
                    for name, clip in plates:
                        line, = [s for s in images if str(D / name) in s]
                        self.assertIn(says.format(name), line)
                        self.assertIn(prompt.fmt_box(clip, lang), line)
                        self.assertEqual(sum(says.format(n) in line for n, _ in plates), 1)


class PendingSheet(unittest.TestCase):
    """新切法、字帖放不下待答组：那一行不再叫 AI「按片号看局部图」（局部图上没有号），改叫它在定位图上找编号。"""

    def send(self, rows, height=3000):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = ts.make_app(tmp.name)
        self.enterContext(patch.object(ts.server.recognize, "AVAILABLE", False))
        page, groups, _ = fixture(rows)
        app.save_page("scratch", 0, json.dumps(page), client="t")
        crop = dict(x0=0, y0=0, x1=4000, y1=height, scale=.3, w=1200, h=round(height * .3))
        req = dict(ts.send_payload("A", "scratch"), groups=groups, crop=crop,
                   images=dict(crop="data:image/jpeg;base64," + screenshot(crop["w"], crop["h"])))
        sub, text = app.save_submission(req)
        return app.load_submission(sub), app.data / "submissions" / sub, text

    def check(self, meta, d, text, name):
        self.assertTrue(meta["sheet_omitted"])
        self.assertIn("locator", meta["stitch"])
        sheets = [str(d / s["file"]) for s in meta["sheets"]]
        self.assertIn("- " + prompt._t(name, paths="、".join(sheets)), text)
        self.assertNotIn("按片号", text)
        en = prompt.build_message(meta, dict(crop=str(d / "crop.jpg"), sheets=sheets), "p", "", "S", lang="en")
        self.assertIn("- " + prompt._t(name, "en", paths=", ".join(sheets)), en)
        self.assertNotIn("by tile number", en)
        # 同一份 meta 去掉定位图（退路、套索那种）：照旧是老话
        old = dict(meta, stitch={k: v for k, v in meta["stitch"].items() if k != "locator"})
        self.assertIn("按片号看局部图或总览", prompt.build_message(old, dict(crop=str(d / "crop.jpg"), sheets=sheets), "页", "", "S"))

    def test_sheets_full(self):
        # 八十个红笔问题隔得很开：两张字帖放不下
        meta, d, text = self.send([glyph(f"q{i}", 1000 * i, 100 + 400 * (i % 10), 100 + 350 * (i // 10), 30, True) for i in range(80)])
        self.assertTrue(meta["sheets"])
        self.check(meta, d, text, "MSG_SHEET_PENDING_LOC")

    def test_no_sheet_at_all(self):
        # 唯一的待答组是很高的一长列，一张字帖也放不下
        tall = [s for i in range(60) for s in glyph(f"q{i}", 1000 + 10 * i, 300, 120 * i + 20, 30, True)]
        meta, d, text = self.send([tall, glyph("k", 90_000, 3000, 300, 30)], 7400)
        self.assertEqual(meta["sheets"], [])
        self.check(meta, d, text, "MSG_SHEET_PENDING_NONE_LOC")


if __name__ == "__main__":
    unittest.main()
