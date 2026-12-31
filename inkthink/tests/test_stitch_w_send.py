"""W 接进服务和消息（2026-12-16，黑字那批实验的 W 照原样搬来）：空白本子整页交时读图按写字窗口挑、不标号，另给定位图；
消息里读图那几行、定位图一行、「没标编号」那几句、图的张数；对号条把读图算没标上、把定位图算一张；套索、快照照旧；
一张读图都没挑到时 plan 原样、照旧走（12-17）；挑图在认完字以后（还没读法的组按认字结果算）。挑图、画图本身的规则在 test_stitch_w。"""
import json
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上
import test_server as ts  # noqa: E402
from test_inksheet import glyph, pen  # noqa: E402
from test_stitch import fixture, screenshot  # noqa: E402
from test_stitch_w import written  # noqa: E402

import label_strips  # noqa: E402
import prompt  # noqa: E402
import server  # noqa: E402
import stitch  # noqa: E402

A = [0, 0, 700, 500]   # 第一处写字时屏幕上的范围
B = [2800, 0, 3500, 500]


def w_rows():
    """两处写字（各两组，带书写窗口 vw），中间一个红笔问题（没有 vw）。"""
    return [written("a", 1000, 100, 100, A, 2), written("b", 2000, 250, 100, A, 2), glyph("q", 3000, 1500, 300, 30, True),
            written("c", 4000, 3000, 200, B, 2), written("d", 5000, 3150, 200, B, 2)]


def listed_images(text, d):
    """消息里列出的这次投递文件夹里的图（去重，按出现的先后）。"""
    return list(dict.fromkeys(re.findall(re.escape(str(d)) + r"[\\/]([\w.-]+\.(?:png|jpg))", text)))


def image_lines(text):
    """「先用 Read 看这 N 张图：」那一段：[0] 是那句，之后一行一张图。"""
    return text.split("先用 Read 看这")[1].split("\n\n")[0].splitlines()


class SendTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = ts.make_app(tmp.name)
        self.enterContext(patch.object(ts.server.recognize, "AVAILABLE", False))

    def send(self, rows, width=4000, snapshot=False, reads=None, **extra):
        page, groups, _ = fixture(rows)
        if reads:
            page["reads"] = reads
        self.app.save_page("scratch", 0, json.dumps(page), client="t")
        sc = min(3, 1200 / width)
        crop = dict(x0=0, y0=0, x1=width, y1=640, scale=sc, w=round(width * sc), h=round(640 * sc))
        req = dict(ts.send_payload("A", "scratch"), groups=groups, crop=crop,
                   images=dict(crop="data:image/jpeg;base64," + screenshot(crop["w"], crop["h"])))
        req.update(extra)
        sub, text = self.app.save_submission(req, snapshot)
        return self.app.load_submission(sub), self.app.data / "submissions" / sub, text

    def test_whole_page_reads_are_bare_with_locator_line_after_them_and_counted(self):
        meta, d, text = self.send(w_rows())
        p = meta["stitch"]
        reads = [t for t in p["tiles"] if t["file"] != "window.png"]
        self.assertEqual([(t["written"], t["kind"]) for t in reads], [(["g4", "g5"], "window"), (["g1", "g2"], "window")])
        loc = p["locator"]
        self.assertEqual(loc["ranges"], ["local-1.png", "local-2.png"])
        self.assertTrue((d / "locator.png").is_file())
        lines = image_lines(text)
        self.assertEqual(lines[2], f"- 局部 R2（写 g4–g5 时的窗口）：{d / 'local-1.png'}（这张不标编号，编号看定位图上名牌写着 local-1.png 的框里；"
                                   f"页面坐标 {prompt.fmt_box(reads[0]['clip'])}；比例 2.000；g4–g5）")
        self.assertTrue(lines[3].startswith(f"- 局部 R1（写 g1–g2 时的窗口）：{d / 'local-2.png'}（这张不标编号，"))
        self.assertEqual(lines[4], prompt.STITCH_LOCATOR.format(path=d / "locator.png", box=prompt.fmt_box(loc["clip"]),
                                                                scale=loc["scale"]))
        # 张数：总览 + 两张读图 + 定位图（这一页没有字帖、对号条），和消息里实际列出的图对得上
        self.assertEqual(listed_images(text, d), ["overview.png", "local-1.png", "local-2.png", "locator.png"])
        self.assertIn("先用 Read 看这四张图：", text)
        self.assertNotIn("局部图 R", text)  # 读图不标号：不按读图说「没标编号」

    def test_lasso_and_snapshot_keep_numbered_tiles_without_locator(self):
        for extra, snapshot in (({"only": True}, False), ({}, True)):
            with self.subTest(snapshot=snapshot), patch.object(stitch, "w_tiles", wraps=stitch.w_tiles) as spy:
                meta, d, text = self.send(w_rows(), snapshot=snapshot, **extra)
                spy.assert_not_called()
                p = meta["stitch"]
                self.assertNotIn("locator", p)
                self.assertFalse((d / "locator.png").exists())
                self.assertTrue(all("kind" not in t for t in p["tiles"]))
                self.assertNotIn("定位图", text)
                self.assertNotIn("不标编号", text)
                tiles = [line for line in image_lines(text) if line.startswith("- 局部 ")]
                self.assertEqual(len(tiles), len(p["tiles"]))
                self.assertTrue(all("（页面坐标 " in line for line in tiles))
                self.assertIn(f"先用 Read 看这{prompt.count_zh(len(listed_images(text, d)))}张图：", text)

    def delivery(self, rows):
        """交一次：(meta 去掉编号和时刻, {图名: 字节}, 消息里投递文件夹和编号换成占位)。"""
        meta, d, text = self.send(rows)
        files = {f.name: f.read_bytes() for f in d.iterdir() if f.suffix in (".png", ".jpg")}
        return ({k: v for k, v in meta.items() if k not in ("id", "created")}, files,
                text.replace(str(d), "DIR").replace(meta["id"], "ID"))

    def test_nothing_picked_keeps_the_old_numbered_tiles(self):
        # 只有旧的、还要回答的红笔问题（W 不算要盖的组；红笔不交读法）：这个对话看过这一页以后没写新的，W 一张读图都挑不到。
        # 这时 plan 原样留着、照旧走（12-17 带队定）：旧的带号局部图、没有定位图、消息照旧——和挑图那一步什么都不做逐字节一样
        rows = [glyph("q", 1000, 100, 100, 30, True), glyph("r", 2000, 3000, 200, 30, True)]
        self.app.mark_seen("scratch", {self.app.page_key("scratch", 0): 10_000}, "A")
        with patch.object(stitch, "w_tiles", wraps=stitch.w_tiles) as spy:
            meta, files, text = new = self.delivery(rows)
        spy.assert_called_once()
        with patch.object(stitch, "w_tiles", lambda p, *a, **k: p):
            self.assertEqual(self.delivery(rows), new)
        p = meta["stitch"]
        self.assertEqual([t["file"] for t in p["tiles"]], ["local-1.png", "local-2.png"])  # 旧 plan 给两个红笔问题的局部图
        self.assertTrue(all("kind" not in t for t in p["tiles"]))
        self.assertNotIn("locator", p)
        self.assertNotIn("locator.png", files)
        self.assertNotIn("定位图", text)
        self.assertNotIn("不标编号", text)
        tiles = [line for line in image_lines(text) if line.startswith("- 局部 ")]
        self.assertEqual(len(tiles), 2)
        self.assertTrue(all("（页面坐标 " in line for line in tiles))

    def old_ink(self):
        """旧的黑字（两笔一组，有 vw）加一个旧的红笔问题（让 plan 有局部图，张数上限不是 0）：这个对话看过以后没写新的，
        要盖的只剩「还没读法的」黑字组。"""
        self.app.mark_seen("scratch", {self.app.page_key("scratch", 0): 10_000}, "A")
        return [written("a", 1000, 100, 100, A, 2), written("b", 2000, 250, 100, A, 2), glyph("q", 3000, 1500, 300, 30, True)]

    def test_unread_black_groups_are_covered(self):
        meta, d, text = self.send(self.old_ink())
        self.assertEqual(meta["unread"], ["g2", "g1"])
        self.assertEqual([t["written"] for t in meta["stitch"]["tiles"]], [["g1", "g2"]])
        self.assertIn("locator", meta["stitch"])

    def test_picking_waits_for_reco(self):
        # 认字（慢一点）把两组黑字认成勾（server.mark_like）：认完它们就不算「还没读法」，没有要盖的组，不出读图和定位图。
        # 挑图要是不等认字，这两组还没 reco，算成没读法，就会给读图。
        seen = []

        def attach_reco(nb, i, groups, only=None, page=None, join_limit=0, *, key=None, stats=None, layout=None):
            time.sleep(.3)
            for g in groups:
                if not g.get("red"):
                    g["reco"] = ["√"]
            return 0

        def unread(groups, rows, strokes, only=False, limit=None):
            seen.append((only, limit, sorted(g["id"] for g in groups if "reco" in g)))
            return orig(groups, rows, strokes, only, limit)

        orig = server.unread_groups
        self.app.attach_reco = attach_reco
        with patch.object(server, "unread_groups", unread):
            meta, d, text = self.send(self.old_ink())
        self.assertNotIn("unread", meta)
        self.assertNotIn("locator", meta["stitch"])  # 一张读图都没挑到：旧的带号局部图照旧（旧红笔问题那张）
        self.assertTrue(meta["stitch"]["tiles"])
        self.assertTrue(all("kind" not in t for t in meta["stitch"]["tiles"]))
        # W 那次：套索标记不看、不限条数，调的时候两组黑字已经认过字；写进 meta["unread"] 的那次照旧（limit 用默认）
        self.assertIn((False, 10 ** 6, ["g1", "g2"]), seen)
        self.assertIn(None, [limit for _, limit, _ in seen])

    def test_unread_for_w_is_not_capped(self):
        # 还没读法的黑字比 READ_MORE 多：写进 meta["unread"] 的只列最新的 READ_MORE 组，W 要盖的照全部算。
        # 两组旧黑字在两处写的，两个旧红笔问题让 plan 有两张局部图（张数上限 2）
        self.app.mark_seen("scratch", {self.app.page_key("scratch", 0): 10_000}, "A")
        rows = [written("a", 1000, 100, 100, A, 2), glyph("q", 2000, 1200, 300, 30, True),
                written("c", 3000, 3000, 200, B, 2), glyph("r", 4000, 2200, 400, 30, True)]
        with patch.object(server, "READ_MORE", 1):
            meta, d, text = self.send(rows)
        self.assertEqual((meta["unread"], meta["unread_more"]), (["g3"], 1))
        self.assertEqual([t["written"] for t in meta["stitch"]["tiles"]], [["g1"], ["g3"]])


    def test_lone_marks_are_not_listed_as_questions(self):
        # 单独一短道红线：书写过程里写着「记号，不用答」，名单里就不列（独立审查 2026-12-22 造的）
        rows = w_rows()
        rows[2] = [pen((1500, 300), (1512, 300), (1525, 300), sid="q", t=3000, red=True)]
        meta, _, text = self.send(rows)
        self.assertEqual([g["id"] for g in meta["groups"] if g.get("lone_mark")], ["g3"])
        self.assertTrue(meta["stitch"]["locator"])
        self.assertEqual((meta["stitch"]["overview_only"], meta["stitch"]["overview_marks"]), ([], []))
        self.assertNotIn("没有局部图的", text)

    def test_red_list_is_taken_before_lone_marks_and_keeps_the_record_keys(self):
        # 名单在交给线程池之前算好，不在挑图时现判：主线程这时给组加的 lone_mark（这里故意全加上）改不了它
        real_w, real_marks = stitch.w_tiles, server.red_runs.lone_marks
        marked = threading.Event()

        calls = []

        def marks(groups):
            calls.append(1)
            if len(calls) > 1:  # 第一次是 stitch.w_reds 在拷贝上判的；第二次是 after_reco
                for g in groups:
                    if g.get("red"):
                        g["lone_mark"] = True
                marked.set()
            return real_marks([])

        def late(*a, **k):
            self.assertTrue(marked.wait(20))
            return real_w(*a, **k)

        rows = [*w_rows(), glyph("r", 100, 2200, 400, 30, True)]
        plain, _, _ = self.send(rows)
        with patch.object(server.red_runs, "lone_marks", marks), patch.object(stitch, "w_tiles", late):
            meta, d, text = self.send(rows)
        self.assertEqual(meta["stitch"]["overview_only"], ["g3", "g6"])
        self.assertEqual(plain["stitch"]["overview_only"], ["g3", "g6"])
        self.assertIn("没有局部图的未答红笔问题：g3、g6（在总览里看；定位图、字帖上有的也看那里）。", text)
        # 交稿记录不加新键
        self.assertEqual(list(meta["stitch"]), ["height", "regions", "links", "tiers", "tiles", "sheet", "label_scope",
                                               "overview_labels", "overview_only", "overview_marks", "locator", "label_missing"])

    def test_unchecked_reads_stay_out_of_the_message_but_still_count_as_read(self):
        # 两处旧黑字，g1 有一条用户没核过的读法。用户 2026-12-17 定：这条不写给 AI；但 g1 仍算读过，不列进「还没有读法的组」，
        # 局部图也不为它多出一张。要是从 meta["paragraphs"] 那头删，g1 会涌回「没读法」，多一张 local-2.png。
        self.app.mark_seen("scratch", {self.app.page_key("scratch", 0): 10_000}, "A")
        a = written("a", 1000, 100, 100, A, 2)
        rows = [a, glyph("q", 2000, 1200, 300, 30, True), written("c", 3000, 3000, 200, B, 2), glyph("r", 4000, 2200, 400, 30, True)]
        reads = [dict(ids=[s["id"] for s in a], req="old", t=9000, text="独有的旧读法", anchor="g1")]
        meta, d, text = self.send(rows, reads=reads)
        self.assertEqual([(r["group"], r["pid"], r["status"]) for r in meta["paragraphs"]], [("g1", None, "AI 读·未核")])
        self.assertNotIn("独有的旧读法", text)
        self.assertNotIn(prompt.PARA_HEAD, text)
        self.assertEqual(meta["unread"], ["g3"])
        self.assertEqual([t["written"] for t in meta["stitch"]["tiles"]], [["g3"]])


def w_plan():
    """手造的 W plan：两块切出的退回块、一张写字窗口读图、window.png 排在最后（消息里定位图那一行要接在最后一张读图后面，
    不是接在图片清单末尾）。"""
    tiles = [dict(file="local-1.png", regions=["R2"], clip=[0, 0, 100, 50], scale=1.5, groups=["g1", "g9"], label_missing=["g1", "g9"],
                  cut=dict(of="local-1.png", part=1, parts=2, ink="own"), kind="block"),
             dict(file="local-2.png", regions=["R2"], clip=[100, 0, 200, 50], scale=1.5, groups=["g2"], label_missing=["g2"],
                  cut=dict(of="local-1.png", part=2, parts=2, ink="own"), kind="block"),
             dict(file="local-3.png", regions=["R3", "R4"], clip=[300, 0, 500, 80], scale=2, groups=["g5", "g6"], written=["g5"],
                  label_missing=["g6"], kind="window"),
             dict(file="window.png", regions=["R5"], clip=[0, 0, 600, 400], scale=1, groups=["g1", "g7"], label_missing=["g7"])]
    return dict(tiles=tiles, label_missing=["g1", "g2", "g3", "g7"], links=[], overview_only=[],
                regions=[{"id": "R2", "groups": ["g1", "g2", "g9"]}, {"id": "R3", "groups": ["g5"]}, {"id": "R4", "groups": ["g6"]},
                         {"id": "R5", "groups": ["g7"]}, {"id": "R6", "groups": ["g8"]}],
                locator=dict(file="locator.png", clip=[0, 0, 500, 80], scale=.5, groups=["g1", "g2", "g5", "g6", "g9"],
                             label_missing=["g2"], ranges=["local-1.png", "local-2.png", "local-3.png"]))


class MessageTest(unittest.TestCase):
    def lines(self, plan, lang="zh"):
        return prompt.stitch_lines(plan, "E:\\d\\crop.jpg", "N", lang=lang)

    def test_read_lines_cut_names_and_locator_after_the_last_read(self):
        images, _ = self.lines(w_plan())
        d = Path("E:\\d")
        bare = "（这张不标编号，编号看定位图上名牌写着 {file} 的框里；页面坐标 {box}；比例 {scale}；{groups}）"
        self.assertEqual(images[1:], [
            f"- 局部 R2 第 1 块：{d / 'local-1.png'}" + bare.format(file="local-1.png", box="x 0–100，y 0–50", scale="1.500", groups="g1、g9"),
            f"- 局部 R2 第 2 块：{d / 'local-2.png'}" + bare.format(file="local-2.png", box="x 100–200，y 0–50", scale="1.500", groups="g2"),
            f"- 局部 R3、R4（写 g5 时的窗口）：{d / 'local-3.png'}" + bare.format(file="local-3.png", box="x 300–500，y 0–80", scale="2.000", groups="g5–g6"),
            prompt.STITCH_LOCATOR.format(path=d / "locator.png", box="x 0–500，y 0–80", scale=.5),
            f"- 窗口（点「AI」时屏幕上的范围）：{d / 'window.png'}（页面坐标 x 0–600，y 0–400；比例 1.000）"])

    def test_missing_sentences_go_by_the_locator(self):
        _, details = self.lines(w_plan())
        self.assertEqual(details, [
            "总览图上没标编号的组：g1–g3、g7（位置见书写过程；窗口图 里有 g1；定位图 里有 g1）。",
            "窗口图上没标编号的组：g7（位置见书写过程）。",
            "定位图上没标编号的组：g2（位置见书写过程）。",
            "总览虚线框 R6：g8。"])

    def test_without_locator_lines_are_as_before(self):
        plan = w_plan()
        del plan["locator"]
        for t in plan["tiles"]:
            t.pop("cut", None)
        images, details = self.lines(plan)
        self.assertTrue(images[1].endswith("local-1.png（页面坐标 x 0–100，y 0–50；比例 1.500；g1、g9）"))
        self.assertFalse(any("定位图" in s for s in images + details))
        self.assertIn("局部图 R2上没标编号的组：g1、g9（位置见书写过程）。", details)

    def test_image_count_includes_the_locator(self):
        meta = dict(groups=[], stitch=w_plan())
        text = prompt.build_message(meta, {"crop": "E:\\d\\crop.jpg"}, "页", "", "S1")
        self.assertIn("先用 Read 看这六张图：", text)  # 总览 + 3 张读图 + window.png + 定位图
        del meta["stitch"]["locator"]
        self.assertIn("先用 Read 看这五张图：", prompt.build_message(meta, {"crop": "E:\\d\\crop.jpg"}, "页", "", "S1"))

    def test_english(self):
        images, details = self.lines(w_plan(), "en")
        self.assertTrue(images[1].startswith("- Detail R2 part 1: E:\\d\\local-1.png (no number labels on this one; "))
        self.assertTrue(images[3].startswith("- Detail R3, R4 (the window while writing g5): "))
        self.assertTrue(images[4].startswith("- Locator image: E:\\d\\locator.png (none of the detail images has number labels;"))
        self.assertEqual(details[0], "Groups without a number label on the overview image: g1–g3, g7 (see the writing process for "
                                     "positions; the window image has g1; the locator image has g1).")
        self.assertEqual(details[2], "Groups without a number label on the locator image: g2 (see the writing process for positions).")


class StripsTest(unittest.TestCase):
    def test_reads_count_as_unnumbered_and_the_locator_as_an_image(self):
        plan = w_plan()
        # 读图的 label_missing 都是空的（读图算标上的话 g6、g9 都不进对号条）。g9：定位图上标上了 → 不进；
        # g6：定位图组单里没有它 → 进；g2：定位图上放不下号 → 进；g1：窗口图、定位图上都标上了 → 不进；g7：窗口图上没标上 → 进
        plan["tiles"][0]["label_missing"] = []
        plan["tiles"][2]["label_missing"] = []
        plan["locator"]["groups"] = ["g1", "g2", "g5", "g9"]
        plan["label_missing"] = ["g1", "g2", "g6", "g7", "g9"]
        self.assertEqual(label_strips.missing_everywhere(dict(stitch=plan)), ["g2", "g6", "g7"])
        del plan["locator"]
        self.assertEqual(label_strips.missing_everywhere(dict(stitch=plan)), ["g2", "g7"])


if __name__ == "__main__":
    unittest.main()
