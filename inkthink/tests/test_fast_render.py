"""同一台机器、同一套字体跑改前和改后的出图，PNG 解码后逐通道比较。"""
import copy
import json
import statistics
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上
import pages
import stitch

FIXTURES = ROOT / "tests" / "fixtures"
BASE = "50195c53715ae0b1482c19d891d1336ab97d3e82"
FIGURE = "abcde01234567890.png"


def original(name):
    # 固定改前版本，合并后仍能复测；直接读 Git 对象，不切换工作目录。
    path = f"inkthink/{name}.py"
    try:
        source = subprocess.check_output(["git", "show", f"{BASE}:{path}"], cwd=ROOT, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        # 公开副本等没有这段历史的地方取不到改前的代码：比不了就跳过，不当成失败。
        raise unittest.SkipTest(f"取不到 {BASE[:7]} 的 {path}")
    module = types.ModuleType("before_" + name)
    module.__file__ = str(ROOT / (name + ".py"))
    exec(compile(source, path, "exec"), module.__dict__)
    return module


def large_page():
    strokes, groups, mine, notes = [], [], {}, []
    for i, (x, y) in enumerate([(150, 120), (1650, 250), (3200, 150), (200, 1850), (2450, 1950), (3900, 2600)], 1):
        gid = f"g{i}"
        row = []
        for j in range(192):
            left, top = x + 27 * (j % 24), y + 34 * (j // 24)
            pts = [[left + p, top + (7*p % 19), .25 + .04*p if j % 12 == 0 else .5, 15*p] for p in range(17)]
            row.append(dict(id=f"{gid}-{j}", w=2.1, c="r" if i % 2 else "", pts=pts, t0=j*300))
        mine[gid] = row
        strokes.extend(row)
        groups.append(dict(id=gid, bbox=stitch.bounds(pages.stroke_box(s) for s in row)))
    for i in range(48):
        x, y = 90 + 555*(i % 8), 75 + 500*(i // 8)
        notes.append(dict(type="note", lay=dict(x=x, y=y, w=140, h=45, fs=18, lh=24,
                                                lines=[f"批注 {i + 1} 对照图中的笔迹", "下一行保留原位"])))
    for x, y in [(140, 270), (1750, 390), (3200, 230)]:
        notes.append(dict(type="formula", tex=r"F = ma + \frac{a}{b}", lay=dict(x=x, y=y, w=110, h=52)))
    notes.extend([
        dict(type="sketch", paths=[dict(d="M100 180 Q250 30 410 180", w=12),
                                   dict(d="M100 130 L220 130 L220 180 L100 180", cls="hl")],
             labels=[dict(x=125, y=140, fs=20, text="示意图")]),
        dict(type="figure", img=FIGURE, fig=dict(x=180, y=125, w=160, h=120)),
        dict(type="write", at=[275, 195], n=12),
        dict(type="write", n=23, blueScale=1.5, more=[dict(text="追问")],
             spread=dict(x=460, y=125, w=70, h=20, lead="M210 170 C300 70 380 220 460 150",
                         rows=[dict(y=0, t="圈号接在回答末行后面", w=235, h=32),
                               dict(y=80, tex="a=b", w=84, h=30)])),
        dict(type="note", dot=dict(at=[168, 212])),
        dict(type="check", paths=[dict(d="M120 155 L130 170 L160 130", w=4)]),
        dict(type="note", lay=dict(x=520, y=160, w=1, h=1, fs=21, lh=51,
                                   lines=["旧页宽高偏小", "末行仍应露出"])),
    ])
    strokes.append(dict(id="erased", erasedAt=50, pts=[[200, 105, .4], [280, 122, .8]], w=5))
    # 固定选好的五个框，只计 stitch.render，分组、选块及造数据不计入时间。
    clips = [[120, 95, 920, 435], [1600, 185, 2400, 565], [3100, 120, 3960, 450], [150, 1800, 960, 2195]]
    tiles, regions = [], []
    for i, clip in enumerate(clips, 1):
        rid = f"R{i}"
        regions.append(dict(id=rid, clip=clip))
        tiles.append(dict(file="window.png" if i == 1 else f"local-{i-1}.png",
                          clip=clip, regions=[rid], groups=[f"g{i}"], scale=1.25))
    scope = list(mine)
    plan = dict(tiles=tiles, regions=regions, overview_labels=scope, label_scope=scope)
    page = dict(strokes=strokes, ai=notes, xw=3800, h=3200, ox=32, oy=24)
    return page, groups, mine, plan


class FastRenderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = original("pages")
        cls.stitch_before = original("stitch")
        cls.stitch_before.pages = cls.before

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        Image.new("RGB", (24, 16), "orange").save(self.directory / FIGURE)
        self.enterContext(patch.object(self.before, "FIG_DIR", self.directory))
        self.enterContext(patch.object(pages, "FIG_DIR", self.directory))

    def same_pixels(self, old, new):
        with Image.open(old) as a, Image.open(new) as b:
            self.assertEqual((a.mode, a.size), (b.mode, b.size))
            diff = ImageChops.difference(a, b)
            if diff.getbbox():
                self.fail(f"{new.name}: {sum(p != (0, 0, 0) for p in diff.getdata())} differing pixels, "
                          f"bounds={diff.getbbox()}, channels={diff.getextrema()}")

    def compare_view(self, page, clip, scale, groups=(), **kw):
        files = [self.directory / name for name in ("before.png", "after.png")]
        missing = [m.render_page(page, str(f), 3200, None, groups, scale, clip, **kw)
                   for m, f in zip((self.before, pages), files)]
        self.assertEqual(*missing)
        self.same_pixels(*files)

    def test_stored_pages(self):
        def load(name):
            return json.loads((FIXTURES / name).read_text("utf-8"))

        for case in load("grouping.json")["cases"]:
            with self.subTest(case=case["name"]):
                page = dict(strokes=case["strokes"])
                clip = pages._padded(stitch.bounds(pages.stroke_box(s) for s in page["strokes"]), 16)
                self.compare_view(page, clip, .85, zoom=True, blank=True)
        for case in load("label_room.json"):
            crop = case["crop"]
            x, y, scale = crop["x0"], crop["y0"], crop["scale"]
            w, h = crop["w"], crop["h"]
            with self.subTest(case=case["name"]):
                page = dict(strokes=case["strokes"], ai=[dict(hit=b) for b in case["blue"]])
                self.compare_view(page, [x, y, x+w/scale, y+h/scale], scale, case["groups"], blank=True, pixel_size=(w,h))
        page = load("ink_past_edge.json")
        self.compare_view(page, [-400.5, -290.5, 4960, 850], .23, blank=True)
        self.compare_view(page, [4820, 730, 4940, 798], 2, blank=True, zoom=True, ink_ids={"right-b"})

    def test_crop_boundaries(self):
        page = large_page()[0]
        page["strokes"] = page["strokes"][:5]
        # 窄框分别只擦到笔宽、引线、圈号、排版框外的末行或示意图的字。
        for clip in ([154, 125, 164, 145], [303, 149, 339, 166], [282, 187, 292, 204],
                     [558, 211, 660, 236], [140, 144, 189, 164], [575, 208, 589, 237],
                     [235, 280, 260, 315], [-95.5, -48.25, 190, 171]):
            with self.subTest(clip=clip):
                self.compare_view(page, clip, 1.37, blank=True, zoom=True)

    def test_stitch_speed_and_pixels(self):
        page, groups, mine, plan = large_page()
        crop = dict(x0=-3.5, y0=-4.25, x1=4796.5, y1=3195.75, scale=.25)
        renderers = [self.stitch_before, stitch]
        dirs = [self.directory / name for name in ("before", "after")]
        times = [[], []]
        for m, d in zip((self.before, pages), dirs):
            d.mkdir()
            Image.new("RGB", (1200,800), "white").save(d / "crop.jpg")
            m.render_page(dict(ai=page["ai"][:1]), str(d / "warm.png"), 400, blank=True)
        # 交替先后，取三次完整拼接的中位数，避免第一次读字体或系统排程碰巧偏向一方。
        for order in [(0, 1), (1, 0), (0, 1)]:
            for k in order:
                current = copy.deepcopy(plan)
                start = time.perf_counter()
                renderers[k].render(current, dirs[k], crop, page, groups, mine, 3200, None, [])
                times[k].append(time.perf_counter() - start)
        for name in ["overview.png", *[t["file"] for t in plan["tiles"]]]:
            self.same_pixels(*(d / name for d in dirs))
        before, after = map(statistics.median, times)
        print(f"stitch.render: {before:.3f}s -> {after:.3f}s ({before/after:.2f}x)")
        self.assertGreaterEqual(before / after, 2)
