"""用临时页检查交稿、存号、字帖与图片，正文都是合成样本。"""
import copy
import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, ImageChops

from tests.test_stitch import fixture, glyph, screenshot, ts
from tests import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上
import label_room
import pages
import paragraphs
import prompt
import red_runs
import stitch


def read(ss, text, pid=None, confirmed=True):
    sig = paragraphs.version(ss)
    r = dict(ids=[s["id"] for s in ss], req="first", t=500, text=text, version=sig)
    if pid:
        r.update(pid=pid, fix=dict(id=pid, at=600, confirmed=confirmed, version=sig, live=r["ids"]))
    return r


class ParagraphTest(unittest.TestCase):
    def setUp(self):
        self.a = glyph("a", 100, 130, 120, 40)
        self.b = glyph("b", 700, 510, 150, 40, True)
        self.crop = dict(x0=0, y0=0, x1=1000, y1=640, scale=1)

    def table(self, reads, *rows, only=False, since=500, scope=None):
        page, groups, mine = fixture(list(rows) or [self.a, self.b])
        for g in groups:
            g["version"] = paragraphs.version(mine[g["id"]])
        return paragraphs.table(dict(page, reads=reads), groups, mine, scope or self.crop, only, since)

    def test_geometry_and_membership(self):
        for pid in ("P1", None):
            r = read(self.a, "原文", pid)
            for edit in ("erase", "append", "partial", "point", "translate"):
                with self.subTest(pid=pid, edit=edit):
                    ss = copy.deepcopy(self.a)
                    if edit == "erase":
                        ss[0]["erasedAt"] = 1300
                    elif edit == "append":
                        ss += glyph("late", 1000, 135, 118, 27)
                    elif edit == "point":
                        ss[0]["pts"][-1][1] += 1
                    else:
                        for st in (ss if edit == "translate" else ss[:1]):
                            for p in st["pts"]:
                                p[0] -= 3.1
                                p[1] += 16.2
                    self.assertEqual(bool(self.table([r], ss)), edit == "translate")

    def test_priority_format_scope_and_original_text(self):
        plain = read(self.a, "  原文  ", "P2", False)
        ai = read(self.b, r"\rho  原样")
        rows = self.table([ai, plain])
        self.assertEqual([r["keep"] for r in rows], [False, True])
        # 没核过的那一行还在 rows 里（「还没有读法的组」靠它），写给 AI 的表里没有（用户 2026-12-17 定）
        self.assertEqual([(r["group"], r["status"], r["text"]) for r in rows],
                         [("g1", "已更正", "  原文  "), ("g2", "AI 读·未核", r"\rho  原样")])
        self.assertEqual(prompt.paragraph_table(rows).splitlines(),
                         ["已读段落表", prompt.PARA_NOTE_CHECKED, "P2 [g1｜黑｜已更正]   原文  "])
        for lang in prompt.LANGS:  # 一行核过的都没有：整张表连标题不出
            self.assertEqual(prompt.paragraph_table(rows[1:], lang), "")
        self.assertIn("图上和表不符时以图为准，并用 ink_confirm 问", prompt.paragraph_table(rows))
        self.assertEqual([r["pid"] for r in self.table([ai, plain], scope=dict(self.crop, x1=200))], ["P2"])
        self.assertEqual(self.table([dict(plain, apart=True)]), [])

    def test_formula_new_red_and_lasso_keep_images(self):
        r = read(self.a, "字", "P1")
        for text in ["a=b", r"\rho", "x^n", "a_b", "第12步"]:
            with self.subTest(text=text):
                self.assertTrue(self.table([dict(r, text=text)])[0]["keep"])
        self.assertFalse(self.table([dict(r, text="第1步")])[0]["keep"])
        self.assertTrue(self.table([r], only=True)[0]["keep"])
        for y, expected in ((277, True), (278, False)):
            red = glyph("red", 700, 130, y, 40, True)
            self.assertEqual(self.table([r], self.a, red)[0]["keep"], expected)
            self.assertFalse(self.table([r], self.a, red, since=1000)[0]["keep"])

    def test_old_read_ids_and_chronological_numbers(self):
        first = dict(ids=["aa", "ab"], text="早", fix=dict(at=90, live=["aa", "ab"], previous=dict(at=10)))
        later = dict(ids=["ba", "bb"], text="晚", fix=dict(at=30, live=["ba", "bb"]))
        reads = [later, first]
        self.assertTrue(paragraphs.number_reviews(reads))
        self.assertEqual([r["pid"] for r in reads], ["P2", "P1"])
        self.assertEqual([r["pid"] for r in self.table(reads)], ["P1", "P2"])
        later.pop("fix")
        first["apart"] = True
        reads.append(dict(fix=dict(at=120)))
        paragraphs.number_reviews(reads)
        self.assertEqual([r["pid"] for r in reads], ["P2", "P1", "P3"])
        self.assertFalse(paragraphs.number_reviews(reads))

    def test_no_read_and_unchecked_actual_delivery(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        app = ts.make_app(tmp)
        self.enterContext(patch.object(ts.server.recognize, "AVAILABLE", False))
        page, groups, _ = fixture([self.a, self.b])
        req = dict(ts.send_payload("A"), groups=groups, sel=self.crop, crop=dict(self.crop, w=1000, h=640),
                   images=dict(crop="data:image/jpeg;base64," + screenshot(1000, 640)))

        def send(reads):
            app.save_page("scratch", 0, json.dumps(dict(page, reads=reads)))
            sid, msg = app.save_submission(copy.deepcopy(req))
            d = app.data / "submissions" / sid
            files = {f.name: f.read_bytes() for f in d.iterdir() if f.suffix in (".png", ".jpg")}
            return msg.replace(str(d), "DIR").replace(sid, "SUB"), app.load_submission(sid), files

        original, meta, images = send([])
        self.assertNotIn("已读段落表", original)
        self.assertNotIn("paragraphs", meta)
        # 分支改动前用同一组输入生成的完整消息，只替换临时路径和投递号。
        expected = """【草稿纸】我在平板上写了一些东西发给你。

这次：这一页是空白纸，上面是我写的内容。

先用 Read 看这两张图：
- 这一页：DIR/crop.jpg（笔迹旁的灰色编号 g1、g2…… 是笔迹分组；浅灰色是我擦掉的笔迹）
- 字帖：DIR/sheet.png（每行笔迹裁出来、统一字高，左边是编号；认字时看这张）

页面：草稿本第 1 页（空白草稿纸）。

书写过程（时间从这一页第一笔算起）。这一页共 2 组笔迹，最近一笔在 19675 天前。
g1｜00:00 开始，写了 不到 1 秒｜x 115–145，y 118–162｜2 笔
g2｜00:00 开始，写了 不到 1 秒，紧接上一组｜x 495–525，y 148–192｜2 笔｜红笔（问题）

还没有读法的组：g1。这次把它们的读法也各交一条 read（照写的原样转写）。

你之前在这一页写过的批注：
- 之前的批注

写回用 mcp__inkpad__ink_reply（submission="SUB"）。"""
        self.assertEqual(original.replace("\\", "/"), expected)
        msg, ai, files = send([read(self.a, "原样")])
        self.assertEqual(files, images)
        self.assertEqual(ai["sheets"], meta["sheets"])
        # 有了读法（用户没核过）：读法不写给 AI（2026-12-17 用户定），但 g1 不再列在「还没有读法的组」里（2026-11-27 黑字也交读法）
        self.assertEqual([(r["group"], r["pid"], r["text"]) for r in ai["paragraphs"]], [("g1", None, "原样")])
        self.assertEqual(msg, original.replace("\n\n还没有读法的组：g1。这次把它们的读法也各交一条 read（照写的原样转写）。", ""))
        # 平板交来的原画面里放一块独有的底色，避免服务重画了笔迹却也通过放号检查。
        base = Image.new("RGB", (1000, 640), "white")
        base.paste("#333333", (800, 400, 900, 500))
        png = io.BytesIO()
        base.save(png, "PNG")
        req["images"]["base"] = "data:image/png;base64," + base64.b64encode(png.getvalue()).decode()
        for text, kept in [("普通字", False), ("x=12", True)]:
            with patch.object(pages, "paint_submission_labels", wraps=pages.paint_submission_labels) as paint:
                msg, checked, files = send([read(self.a, text, "P1")])
            self.assertCountEqual([g["id"] for g in paint.call_args.args[2]], ["P1", "g2"])
            with Image.open(io.BytesIO(files["crop.jpg"])) as image:
                self.assertEqual(image.getpixel((850, 450)), (51, 51, 51))
            self.assertIn("P1 [g1｜黑｜已确认] " + text, msg)
            self.assertEqual("g1" in checked["sheets"][0]["groups"], kept)

    def test_stitched_block_selected_for_other_ink(self):
        rows = [self.a, self.b]
        page, groups, mine = fixture(rows)
        crop = dict(self.crop, scale=.25)
        plan = stitch.plan(page, groups, mine, crop, since=0, omit={"g1"})
        self.assertEqual([tile["groups"] for tile in plan["tiles"]], [["g2"]])
        plan = stitch.plan(page, groups, mine, crop, since=5000, keep_detail=["g1"])
        self.assertIn("g1", plan["sheet"])
        page, groups, mine = fixture([self.a, glyph("b", 700, 148, 155, 40, True)])
        plan = stitch.plan(page, groups, mine, crop, since=0, omit={"g1"})
        self.assertEqual(plan["tiles"][0]["groups"], ["g1", "g2"])

    def test_full_label_mask_with_no_room(self):
        page, groups, _ = fixture([self.a])
        image = Image.new("RGB", (240, 200), "#222222")
        original = image.copy()
        frame = dict(id="P10", bbox=groups[0]["bbox"])
        pages.paint_submission_labels(image, page, [frame], self.crop)
        self.assertIsNone(ImageChops.difference(image, original).getbbox())

    def test_card_guess_creates_only_an_anchored_user_confirmation(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        app = ts.make_app(tmp)
        page, groups, _ = fixture([self.a])
        app.save_page("scratch", 0, json.dumps(page))
        self.enterContext(patch.object(ts.server.recognize, "AVAILABLE", False))
        sid, _ = app.save_submission(dict(ts.send_payload(), groups=groups))
        q = dict(anchor="g1", guess="边", question="是这个字吗？")
        request = dict(submission=sid, questions=[q, dict(q, guess="另"), dict(q, anchor=None, box=[0, 0, 1, 1])])
        responses = []
        handler = SimpleNamespace(app=app, read_json=lambda: request, send_json=responses.append)
        ts.server.bridge_confirm(handler, {})
        cid = responses[0]["id"]
        ts.server.answer_confirm(app, cid, [dict(text="边"), {}, dict(text="边")])
        saved, = json.loads(app.load_page("scratch", 0))["reads"]
        self.assertEqual((saved["pid"], saved["text"], saved["fix"]["confirmed"]), ("P1", "边", True))
        # 即使平板早先取走了队列，晚到的存页也不能冲掉这一条；主动撤销则必须能存下来。
        app.save_page("scratch", 0, json.dumps(dict(page, reads=[])))
        self.assertEqual(json.loads(app.load_page("scratch", 0))["reads"], [saved])
        undone = dict(saved)
        del undone["fix"]
        app.save_page("scratch", 0, json.dumps(dict(page, reads=[undone])))
        self.assertNotIn("fix", json.loads(app.load_page("scratch", 0))["reads"][0])
        pending, = app.take_pending("scratch", 0)
        item, = pending["items"]
        self.assertEqual((item["text"], item["anchor"]), ("边", "g1"))
        self.assertTrue(item["confirmation"]["confirmed"])
        self.assertGreater(item["confirmation"]["at"], 0)
        self.assertEqual(pending["gx"]["g1"]["version"], paragraphs.version(self.a))
        self.assertNotIn("confirmation", ts.server.clean_item(item))

    def test_multi_page_submission_and_legacy_numbers(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        app = ts.make_app(tmp)
        self.enterContext(patch.object(ts.server.recognize, "AVAILABLE", False))
        page, _, _ = fixture([self.a, self.b])
        old = dict(ids=[s["id"] for s in self.a], text="旧正文", req="old", t=50,
                   fix=dict(at=300, id="fix", guess="旧", live=[s["id"] for s in self.a]))
        app.save_page("scratch", 0, json.dumps(dict(page, reads=[old, read(self.b, "问题")])))
        self.assertNotIn("pid", json.loads(app.load_page("scratch", 0))["reads"][0])
        sub, text, _ = app.scan("scratch", page_nos=[1], origin="tablet")
        self.assertIn("P1 [g1｜黑｜已更正] 旧正文", text)
        self.assertNotIn("[g2｜", text)  # 没核过的不写给 AI
        self.assertEqual([(r["group"], r["status"]) for r in app.load_submission(sub)["pages"]["1"]["paragraphs"]],
                         [("g1", "已更正"), ("g2", "AI 读·未核")])
        self.assertEqual(json.loads(app.load_page("scratch", 0))["reads"][0]["pid"], "P1")
        self.assertEqual(app.load_submission(sub)["pages"]["1"]["paragraphs"][0]["group"], "g1")

    def test_multi_page_with_only_unchecked_reads_has_no_table(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        app = ts.make_app(tmp)
        self.enterContext(patch.object(ts.server.recognize, "AVAILABLE", False))
        page, _, _ = fixture([self.a, glyph("k", 9000, 600, 400, 30)])
        app.save_page("scratch", 0, json.dumps(dict(page, reads=[read(self.a, "独有的旧读法")])))
        sub, text, _ = app.scan("scratch", page_nos=[1], origin="tablet")
        info = app.load_submission(sub)["pages"]["1"]
        self.assertEqual([(r["group"], r["pid"], r["text"]) for r in info["paragraphs"]], [("g1", None, "独有的旧读法")])
        self.assertNotIn(prompt.PARA_HEAD, text)  # 连标题都不出
        self.assertNotIn("独有的旧读法", text)
        self.assertIn("还没有读法的组：g2。", text)  # 读过的 g1 不被要求重读

    def test_actual_overview_and_full_page_protect_ink(self):
        page, groups, mine = fixture([self.a])
        frame = dict(id="P1", bbox=groups[0]["bbox"])
        # 在虚线经过的位置放一笔，再用独立绘制的笔迹像素核对。
        cross = glyph("x", 0, 130, 112, 50)
        page["strokes"] += cross
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for stitched in (False, True):
                crop = dict(self.crop, w=450, h=240, x1=450, y1=240)
                clip = [0, 0, 450, 240]
                img = d / ("overview.png" if stitched else "page.png")
                seen = []
                layout = label_room.layout
                def track(*args):
                    placed = layout(*args)
                    seen.extend(p["id"] for p in placed)
                    return placed
                def render(with_frame):
                    if stitched:
                        Image.new("RGB", (450, 240), "white").save(d / "crop.jpg")
                        plan = dict(label_scope=["g1"], overview_labels=[], tiles=[], regions=[])
                        stitch.render(plan, d, crop, page, groups, mine, 300, None, [],
                                      {"g1": frame} if with_frame else {})
                    else:
                        pages.render_page(page, str(img), 300, None, [frame] if with_frame else [], 1, clip,
                                          blank=True, pixel_size=(450, 240))
                    with Image.open(img) as src:
                        return src.convert("RGB")
                base = render(False)
                with patch.object(label_room, "layout", side_effect=track):
                    result = render(True)
                self.assertEqual(seen, ["P1"])
                changes = ImageChops.difference(base, result).convert("L")
                self.assertIsNotNone(changes.getbbox())
                ink = base.convert("L").point(lambda v: 255 if v < 220 else 0)
                self.assertIsNone(ImageChops.multiply(changes, ink).getbbox())
                l, t, r, _ = frame["bbox"]
                pixels = [result.getpixel((x, t - 4)) for x in range(l, r + 1)]
                self.assertIn((200, 200, 200), pixels)
                self.assertIn((255, 255, 255), pixels)


class SentenceTest(unittest.TestCase):
    """已读段落表按版面显示；存着的行照旧一组一行。"""
    crop = dict(x0=0, y0=0, x1=1000, y1=640, scale=1)
    NOTE = "一行里有几个组号的，是纸上同一行（一条读法跨了几行时，连着那几行）的字，读法按位置从左到右、从上到下接起来；g3:1 这样的是那一组的第 1 行。回写、交读法仍按单个组号（按行交的照旧写 g3:1）。"

    def table(self, words, reads):
        page, groups, mine = fixture(words)
        for g in groups:
            g["version"] = paragraphs.version(mine[g["id"]])
        return paragraphs.table(dict(page, reads=reads), groups, mine, self.crop, False, 0), groups

    def body(self, rows):
        """没核过的行不写给 AI；这里查的是合行的样子，所以把它们当成确认过的（P 号照组号）再出表。"""
        rows = [r if r["pid"] else dict(r, pid="P" + r["group"][1:], status="已确认") for r in rows]
        return prompt.paragraph_table(rows).splitlines()[2:]

    def pair(self, pause=2000, dx=60, dy=0, red=False):
        a = glyph("a", 100, 100, 100, 40, red)
        b = glyph("b", 260 + pause, 100 + dx, 100 + dy, 40, red)
        return a, b

    def test_ai_reads_of_one_sentence_become_one_row(self):
        a, b = self.pair()
        rows, groups = self.table([a, b], [read(a, "边界"), read(b, "条件")])
        self.assertEqual([r["group"] for r in rows], ["g1", "g2"])  # 存着的还是一组一行
        self.assertEqual([r.get("table_lines") for r in rows], [[dict(refs=["g1", "g2"], seps=["", ""])]] * 2)
        self.assertTrue(all("sentence" not in r and "sep" not in r for r in rows))
        self.assertEqual(self.body(rows), [self.NOTE, "P1、P2 [g1、g2｜黑｜已确认] 边界条件"])
        self.assertEqual(prompt.paragraph_table(rows), "")  # 没核过：合了行也不写给 AI
        # 「一句」黑字、红字共用一条规则；一句红笔（答了一组算整句）只看红的
        self.assertEqual([[g["id"] for g in s] for s in red_runs.sentences(groups)], [["g1", "g2"]])
        self.assertEqual(red_runs.runs(groups), [])

    def test_confirmed_and_corrected(self):
        a, b = self.pair()
        rows, _ = self.table([a, b], [read(a, "边界", "P1"), read(b, "条件", "P2")])
        self.assertEqual(self.body(rows), [self.NOTE, "P1、P2 [g1、g2｜黑｜已确认] 边界条件"])
        rows, _ = self.table([a, b], [read(a, "边界", "P1"), read(b, "条件", "P2", confirmed=False)])
        self.assertEqual(self.body(rows), [self.NOTE, "P1、P2 [g1、g2｜黑｜已更正] 边界条件"])

    def test_red_sentence_next_line_and_letters(self):
        a, b = self.pair(red=True)
        rows, _ = self.table([a, b], [read(a, "max"), read(b, "f(x)")])
        self.assertEqual(self.body(rows), [self.NOTE, "P1、P2 [g1、g2｜红｜已确认] max f(x)"])
        a, b = self.pair(dx=0, dy=60)  # 下一组写在下一行
        rows, _ = self.table([a, b], [read(a, "  同一本目的  "), read(b, "也会变化")])
        self.assertEqual(self.body(rows), ["P1 [g1｜黑｜已确认]   同一本目的  ", "P2 [g2｜黑｜已确认] 也会变化"])

    def test_stays_split(self):
        both = lambda a, b: [read(a, "边界"), read(b, "条件")]  # noqa: E731
        cases = {
            "两种混着": (self.pair(), lambda a, b: [read(a, "边界", "P1"), read(b, "条件")]),
            "缺一组的读法": (self.pair() + (glyph("c", 3000, 220, 100, 40),), both),
            "离得远": (self.pair(dx=300), both),
        }
        for name, (words, reads) in cases.items():
            with self.subTest(name):
                rows, _ = self.table(list(words), reads(*words[:2]))
                self.assertFalse(any(r.get("table_lines") for r in rows))
                body = self.body(rows)
                self.assertNotIn(self.NOTE, body)
                self.assertEqual(len(body), 2)
                self.assertTrue(all("、" not in line.split("]")[0] for line in body), body)
        words = self.pair(pause=30000)  # 正好 30 秒还算一句
        rows, _ = self.table(list(words), both(*words))
        self.assertEqual(self.body(rows)[-1], "P1、P2 [g1、g2｜黑｜已确认] 边界条件")

    def test_backfill_and_long_pause_use_position(self):
        a, b = self.pair(pause=40000, dx=-60)
        reads = [read(a, "R", "P1"), read(b, "L", "P2")]
        rows, _ = self.table([a, b], reads)
        self.assertEqual(self.body(rows), [self.NOTE, "P2、P1 [g2、g1｜黑｜已确认] L R"])
        with patch.object(red_runs, "LINE_PAUSE_MS", 30000):
            rows, _ = self.table([a, b], reads)
            self.assertEqual(self.body(rows), ["P1 [g1｜黑｜已确认] R", "P2 [g2｜黑｜已确认] L"])

    def test_whole_read_spanning_two_lines(self):
        a, b = self.pair(dx=0, dy=75)
        a += glyph("left", 550, 65, 100, 40)
        for xy, join in [((160, 175), True), ((160, 100), False), ((100, 250), False)]:
            with self.subTest(xy=xy):
                c = glyph("c", 5000, *xy, 40)
                rows, _ = self.table([a+b, c], [read(a+b, "甲乙"), read(c, "丙")])
                expected = ([self.NOTE, "P1、P2 [g1、g2｜黑｜已确认] 甲乙丙"] if join else
                            ["P1 [g1｜黑｜已确认] 甲乙", "P2 [g2｜黑｜已确认] 丙"])
                self.assertEqual(self.body(rows), expected)

    def test_complete_line_reads_split_and_rejoin(self):
        a, b = self.pair(dx=0, dy=75)
        a += glyph("left", 550, 65, 100, 40)
        c = glyph("c", 5000, 160, 175, 40)
        reads = [dict(read(a+b, text), anchor=f"g9:{i}", ids=[s["id"] for s in ss])
                 for i, (text, ss) in enumerate([(" 上 ", a), (" 下 ", b)], 1)]
        rows, _ = self.table([a+b, c], reads + [read(c, " 右 ")])
        self.assertEqual(rows[0].get("pieces"), ["上", "下"])
        self.assertEqual(self.body(rows), [self.NOTE, "P1 [g1:1｜黑｜已确认] 上", "P1、P2 [g1:2、g2｜黑｜已确认] 下右"])
        # 旁边没有别的组可合：按行交齐的照旧整组一行（M7 的写法），不拆成 g1:1、g1:2 两行
        rows, _ = self.table([a+b], reads)
        self.assertFalse(any(r.get("table_lines") for r in rows))
        self.assertEqual(self.body(rows), ["P1 [g1｜黑｜已确认] 上\n下"][0].splitlines())
        # 第一行右边加一个没有读法的块，第二行原来能合的也退回。
        d = glyph("d", 8000, 160, 100, 40)
        rows, _ = self.table([a+b, c, d], reads + [read(c, "右")])
        self.assertFalse(any(r.get("table_lines") for r in rows))
        self.assertEqual([r["text"] for r in rows], ["上\n下", "右"])

    def test_single_page_submission_keeps_rows_per_group(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        app = ts.make_app(tmp)
        self.enterContext(patch.object(ts.server.recognize, "AVAILABLE", False))
        a, b = self.pair()
        page, groups, _ = fixture([a, b])
        app.save_page("scratch", 0, json.dumps(dict(page, reads=[read(a, "边界", "P1"), read(b, "条件", "P2")])))
        req = dict(ts.send_payload("A"), groups=groups, sel=self.crop, crop=dict(self.crop, w=1000, h=640),
                   images=dict(crop="data:image/jpeg;base64," + screenshot(1000, 640)))
        sid, msg = app.save_submission(req)
        meta = app.load_submission(sid)
        self.assertIn("P1、P2 [g1、g2｜黑｜已确认] 边界条件", msg)
        self.assertEqual([(r["group"], r["pid"]) for r in meta["paragraphs"]], [("g1", "P1"), ("g2", "P2")])

    def test_single_page_submission_checks_tablet_versions(self):
        # 批三后半 A（2026-12-03）：平板交来的版本先在 server.tablet_match 里核过，认读法时用它算好的那一份（不再算一遍）。
        # 版本都对得上，两条读法都留着；g2 的版本对不上，g2 的读法不用（和以前现算一样）。独立审查（12-04）说这条路没测到。
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        app = ts.make_app(tmp)
        self.enterContext(patch.object(ts.server.recognize, "AVAILABLE", False))
        a, b = self.pair()
        page, groups, mine = fixture([a, b])
        app.save_page("scratch", 0, json.dumps(dict(page, reads=[read(a, "边界", "P1"), read(b, "条件", "P2")])))
        for g in groups:
            g["version"] = paragraphs.version(mine[g["id"]])
        req = dict(ts.send_payload("A"), groups=groups, sel=self.crop, crop=dict(self.crop, w=1000, h=640),
                   images=dict(crop="data:image/jpeg;base64," + screenshot(1000, 640)))

        def rows(req):
            sid, _ = app.save_submission(copy.deepcopy(req))
            return [(r["group"], r.get("pid")) for r in app.load_submission(sid)["paragraphs"]]

        self.assertEqual(rows(req), [("g1", "P1"), ("g2", "P2")])
        req["groups"][1]["version"] = paragraphs.version(a)
        self.assertEqual(rows(req), [("g1", "P1")])
