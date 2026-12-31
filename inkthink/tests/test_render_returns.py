"""画图交回新值、不改传进来的（2026-12-17 代码整理第三批，帮手 R3）：stitch.render、stitch.render_window，
和 submission.py 里 printed 那段挑组的纯函数 printed_aside、量图的 image_size。不起服务、不用 mock；除最后一项 ScanWindowTest（整本交接住交回的 tile，要建 App）外不建 App。

「交回的和旧写法原地改出来的一样」：旧写法从 Git 里取改前（BASE）的 stitch.py 执行一份（同 test_fast_render），
同一份数据各画一遍，比交回的 plan/tile（连键的先后，用不排序的 json.dumps 比）和每张图的字节；取不到改前的代码
（公开副本没有这段历史）时只跳过这一项，「不改传进来的」那几项照跑。底图都用空白页（bg=None），画在临时文件夹里。
"""
import copy
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import pages  # noqa: E402
import stitch  # noqa: E402
import submission  # noqa: E402
from test_inksheet import glyph  # noqa: E402
from test_label_print import CROP as DOC_CROP, H as DOC_H, background, paper  # noqa: E402
from test_stitch_w import CROP, page_of, w_plan, written  # noqa: E402

BASE = "d048295c870e2c219f9d891975ce3a152edf55a4"  # 改前（render、render_window 还原地改）的提交
SIZE = (1100, 750)  # 主图像素尺寸（CROP 的 scale .25 下大约 4400 × 3000 的页）


def old_stitch():
    """改前的 stitch.py，当一个独立模块执行（它 import 的 pages 等是现在的）。取不到时跳过。"""
    try:
        source = subprocess.check_output(["git", "show", f"{BASE}:inkthink/stitch.py"], cwd=ROOT,
                                         stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        raise unittest.SkipTest(f"取不到 {BASE} 的 inkthink/stitch.py")
    module = types.ModuleType("before_stitch")
    module.__file__ = str(ROOT / "stitch.py")
    exec(compile(source, "stitch.py", "exec"), module.__dict__)
    return module


def dumped(x):
    """连键的先后一起比（金样钉的是 meta.json 的键序）。"""
    return json.dumps(x, ensure_ascii=False)


def containers(x, out=None):
    """x 里面（连 x 本身）所有的 dict、list 的 id。"""
    out = set() if out is None else out
    if isinstance(x, (dict, list)):
        out.add(id(x))
        for v in (x.values() if isinstance(x, dict) else x):
            containers(v, out)
    return out


def images(d):
    """文件夹里每张图的 sha256（不含主图 crop.jpg，那张是测试自己放的）。"""
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(d.iterdir()) if f.name != "crop.jpg"}


def stitch_cases():
    """三种拼接方案：普通的局部图；带点「AI」那张 window.png（_render_images 里走 render_window）；
    W 挑过读图的（读图不标号、有定位图，render_locator 补 locator）。交回 [(名字, plan, page, groups, mine)]。"""
    out = []
    rows = [glyph("a", 1000, 300, 300, 30), glyph("b", 2000, 2500, 1500, 30, True), glyph("c", 3000, 3500, 2300, 30)]
    page, groups, mine = page_of(rows)
    out.append(("plain", stitch.plan(page, groups, mine, CROP, 0, False, (), None, frozenset()), page, groups, mine))
    click = stitch.click_window(dict(clip=[3200, 2000, 4100, 2600], s=2), [0, 0, 4400, 3000])
    out.append(("click", stitch.plan(page, groups, mine, CROP, 0, False, (), dict(click), frozenset()),
                page, groups, mine))
    # 同 test_stitch_w 的 test_reads_have_no_labels_and_locator_labels_their_groups：一张写字窗口读图、一块退回的块
    rows = [glyph("mid", 40, 1500, 800, 30), written("w", 2000, 300, 300, [100, 100, 700, 500], 2),
            glyph("n", 3000, 2500, 1500, 30), glyph("nb", 50, 400, 320, 30), glyph("c", 60, 3500, 2300, 30)]
    _, p, page, groups, mine = w_plan(rows, since=1000, click=dict(click))
    out.append(("w", p, page, groups, mine))
    return out


class RenderReturnsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def folder(self, name, crop_jpg=True):
        d = self.tmp / name
        d.mkdir()
        if crop_jpg:
            Image.new("RGB", SIZE, "white").save(d / "crop.jpg")
        return d

    def test_cases_cover_window_tile_and_locator(self):
        # 前提：三种方案真的走到了 render_window（window.png）和定位图（locator），不然下面比的就少了这两条路
        cases = {name: p for name, p, *_ in stitch_cases()}
        self.assertNotIn("locator", cases["plain"])
        self.assertEqual(cases["click"]["tiles"][0]["file"], "window.png")
        self.assertIn("locator", cases["w"])
        self.assertTrue(any(t.get("written") for t in cases["w"]["tiles"]))

    def test_render_leaves_plan_alone_and_returns_a_fresh_copy(self):
        for name, plan, page, groups, mine in stitch_cases():
            with self.subTest(name):
                before = copy.deepcopy(plan)
                text = dumped(plan)
                got = stitch.render(plan, self.folder(name), CROP, page, groups, mine, 1414, None, [])
                self.assertEqual(plan, before)
                self.assertEqual(dumped(plan), text)
                self.assertIsNot(got, plan)
                self.assertFalse(containers(got) & containers(plan))  # 深拷贝：一个字典、列表也不共用
                self.assertIn("label_missing", got)
                self.assertTrue(all("label_missing" in t for t in got["tiles"]))

    def test_plan_shares_nothing_with_groups(self):
        # 不是 W 的拼接在画图线程里深拷贝 plan，主线程同时在改组：plan 里不能有和组、决定共用的字典
        for name, plan, page, groups, mine in stitch_cases():
            with self.subTest(name):
                self.assertFalse(containers(plan) & (containers(groups) | containers(mine)))

    def test_render_returns_what_the_old_code_wrote_in_place(self):
        old = old_stitch()
        for name, plan, page, groups, mine in stitch_cases():
            with self.subTest(name):
                in_place = copy.deepcopy(plan)
                self.assertIsNone(old.render(in_place, self.folder("old-" + name), CROP, page, groups, mine, 1414, None, []))
                self.assertNotEqual(dumped(in_place), dumped(plan))  # 旧写法确实原地改了（比的不是两份没动过的）
                got = stitch.render(plan, self.folder("new-" + name), CROP, page, groups, mine, 1414, None, [])
                self.assertEqual(dumped(got), dumped(in_place))
                self.assertEqual(images(self.tmp / ("new-" + name)), images(self.tmp / ("old-" + name)))

    def test_size_given_does_not_open_crop_jpg(self):
        # size= 给了就不打开 crop.jpg：文件夹里没有 crop.jpg 也照样画，画出来的和量 crop.jpg 的一样
        for name, plan, page, groups, mine in stitch_cases():
            with self.subTest(name):
                measured = stitch.render(plan, self.folder("m-" + name), CROP, page, groups, mine, 1414, None, [])
                given = stitch.render(plan, self.folder("s-" + name, crop_jpg=False), CROP, page, groups, mine, 1414,
                                      None, [], size=SIZE)
                self.assertFalse((self.tmp / ("s-" + name) / "crop.jpg").exists())
                self.assertEqual(dumped(given), dumped(measured))
                self.assertEqual(images(self.tmp / ("s-" + name)), images(self.tmp / ("m-" + name)))

    def window_cases(self):
        rows = [glyph("a", 1000, 100, 100, 30), glyph("b", 2000, 300, 120, 30, True), glyph("c", 3000, 2000, 2000, 30)]
        page, groups, mine = page_of(rows)
        click = stitch.click_window(dict(clip=[20, 40, 420, 300], s=2), [0, 0, 4400, 3000])
        verdicts = [dict(id="s1", bbox=[90, 90, 140, 140], ref="x1")]
        return page, groups, [("no groups", dict(click), dict()),
                              ("groups kept", dict(click, groups=["g2"]), dict()),
                              ("unlabeled", dict(click, file="local-1.png"), dict(labeled=False)),
                              ("aside", dict(click), dict(aside=["g1"]))], verdicts

    def test_render_window_leaves_tile_alone(self):
        page, groups, cases, verdicts = self.window_cases()
        for name, tile, kw in cases:
            with self.subTest(name):
                before, text = copy.deepcopy(tile), dumped(tile)
                got = stitch.render_window(tile, self.folder(name), page, groups, 1414, None, verdicts, True, **kw)
                self.assertEqual(tile, before)
                self.assertEqual(dumped(tile), text)
                self.assertIsNot(got, tile)
                self.assertEqual(list(got)[-1], "label_missing")
                if "groups" in before:
                    self.assertEqual(got["groups"], before["groups"])  # 拼接时 plan 已经记了组单，不改

    def test_render_window_returns_what_the_old_code_wrote_in_place(self):
        old = old_stitch()
        page, groups, cases, verdicts = self.window_cases()
        for name, tile, kw in cases:
            with self.subTest(name):
                in_place = copy.deepcopy(tile)
                self.assertIsNone(old.render_window(in_place, self.folder("old-" + name), page, groups, 1414, None,
                                                    verdicts, True, **kw))
                self.assertNotEqual(dumped(in_place), dumped(tile))  # 旧写法确实原地改了
                got = stitch.render_window(tile, self.folder("new-" + name), page, groups, 1414, None, verdicts, True,
                                           **kw)
                self.assertEqual(dumped(got), dumped(in_place))
                self.assertEqual(images(self.tmp / ("new-" + name)), images(self.tmp / ("old-" + name)))


class PrintedAsideTest(unittest.TestCase):
    """submission.printed_aside：文档页上服务画号前判印刷字（底图是 test_label_print 编的几道黑条；g2 压在印刷字上）。"""

    @classmethod
    def setUpClass(cls):
        cls.bg = background()
        cls.page, cls.groups = paper()

    def call(self, bg, groups, meta, set_aside, snapshot=False):
        sc = submission.scope(meta, snapshot)
        kept = copy.deepcopy(groups)
        out = submission.printed_aside(self.page, DOC_H, bg, dict(DOC_CROP), groups, sc, set_aside)
        self.assertEqual(groups, kept)  # 不改组
        return out

    def test_no_background(self):
        self.assertEqual(self.call(None, self.groups, {}, True), (None, [], False))

    def test_switch_off_sets_nothing_aside(self):
        printed, aside, contrast = self.call(self.bg, self.groups, {}, False)
        self.assertEqual(printed.tobytes(), pages.printed_mask(self.page, DOC_H, self.bg, DOC_CROP).tobytes())
        self.assertEqual((aside, contrast), ([], pages.dark_background(self.bg)))

    def test_whole_page_judges_every_group(self):
        self.assertEqual(self.call(self.bg, self.groups, {}, True)[1], ["g2"])

    def test_lasso_and_snapshot_judge_only_circled(self):
        for circled, want in ((["g1"], []), (["g2"], ["g2"])):
            groups = [dict(g, inSel=g["id"] in circled) for g in self.groups]
            with self.subTest(circled=circled):
                self.assertEqual(self.call(self.bg, groups, {"only": True}, True)[1], want)
                self.assertEqual(self.call(self.bg, groups, {}, True, snapshot=True)[1], want)

    def test_erased_and_non_g_groups_are_not_set_aside(self):
        groups = [dict(self.groups[1], erased=self.groups[1]["n"]), dict(id="P1", bbox=[100, 90, 200, 130])]
        self.assertEqual(self.call(self.bg, groups, {}, True)[1], [])


class ImageSizeTest(unittest.TestCase):
    def test_size_of_bytes_or_none(self):
        out = io.BytesIO()
        Image.new("RGB", (37, 21), "white").save(out, "JPEG")
        self.assertEqual(submission.image_size(out.getvalue()), (37, 21))
        self.assertIsNone(submission.image_size(b"not an image"))
        self.assertIsNone(submission.image_size(b""))


class ScanWindowTest(unittest.TestCase):
    """整本交（App.scan）接住 render_window 交回的 tile（独立审查 R3 查出没有测试盖着这一处）：平板点「AI」几页一起交、
    眼前这一页带 viewport 时，meta 里那一页的 window 要有 render_window 补的 groups、label_missing，传进去的那份不改。
    这一项要建 App（临时文件夹），不用 mock：只把 stitch.render_window 包一层记下传进去的 tile。"""

    def test_scan_keeps_the_returned_window(self):
        import test_server as ts  # noqa: E402  建 App 的那套只在这一项用
        from test_grouping import hanzi  # noqa: E402
        from unittest.mock import patch
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = ts.make_app(tmp.name)
        vw = {"clip": [0, 0, 1000, 1000], "s": 1}
        app.put_page("scratch", 0, json.dumps({"strokes": [dict(s, vw=vw) for s in hanzi("a", 100, 100, 100)]}))
        key = app.layout_of("scratch").entry(0)["key"]
        passed, original = [], stitch.render_window

        def spy(window, *a, **k):
            passed.append((window, copy.deepcopy(window)))
            return original(window, *a, **k)

        with patch.object(stitch, "render_window", spy):
            sub, _, count = app.scan("scratch", None, origin="tablet", viewport={"clip": [0, 0, 600, 400], "s": 2},
                                     viewport_key=key)
        self.assertEqual((count, len(passed)), (1, 1))
        window, before = passed[0]
        self.assertEqual(window, before)  # 传进去的没被改
        self.assertNotIn("groups", window)
        got = app.load_submission(sub)["pages"]["1"]["window"]
        self.assertIn("groups", got)
        self.assertIn("label_missing", got)
        self.assertEqual({k: got[k] for k in window}, window)


if __name__ == "__main__":
    unittest.main()
