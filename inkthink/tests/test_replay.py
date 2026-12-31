"""tools/replay.py：照服务的拼法重拼交稿、按 build_message 拼的那几段拆块、出数。
都用临时目录里现造的小存档（服务现交的、或照 build_message 写的），不碰真实数据。"""
import copy
import hashlib
import io
import json
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from tests import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext
from tests import test_prompt_rules as pr  # noqa: E402
from tests.test_label_print import DocPage  # noqa: E402
from tests.test_label_strips import Spied  # noqa: E402
from tests.test_stitch import fixture, glyph, screenshot, ts  # noqa: E402

import pages  # noqa: E402
import prompt  # noqa: E402
from tools import replay  # noqa: E402

FIVE = [cat for cat, _ in replay.CATEGORIES]
VERDICT = dict(id="s1", bbox=[300, 600, 400, 640], ref="x1", text="改为：甲", verdict="yes", on="doc")


def check_recs(case, res, n):
    """n 次重拼都和真发的 message.txt 逐字一样，五大类之和等于字数，没有出错。"""
    case.assertEqual(res["errors"], Counter())
    case.assertEqual(len(res["recs"]), n)
    for r in res["recs"]:
        case.assertTrue(r["same"], r["diff"])
        case.assertEqual(sum(r["rows"].get(c, 0) for c in FIVE), r["total"])
        case.assertEqual(r["total"], r["sent"])


class SameAsServerTest(unittest.TestCase):
    """第 1 条：服务现交的几种页，重拼出来和 message.txt 逐字一样（图的张数等于 count 在 rebuild 里查，不等就算出错）。"""

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.app = ts.make_app(tmp)
        self.enterContext(patch.object(ts.server.recognize, "AVAILABLE", False))

    def replay(self):
        return replay.collect(self.app.data.resolve(), self.app.books)

    def test_blank_lasso_cards_book_and_english(self):
        app = self.app
        app.save_submission(ts.send_payload())  # 空白本子的普通一页（带之前写回的批注）
        lasso = ts.send_payload()
        lasso["only"] = True  # 套索交的（g2 圈中）
        app.save_submission(lasso)
        app.save_submission(ts.send_payload(), snapshot=True)  # 快照：只计数
        t = 1_700_000_000_000
        page = {"v": 1, "strokes": [ts.stroke("q1", t, 100, 300, red=True, n=38)],
                "ai": [ts.card_answer("w1", 1, marks=[ts.card_mark("m1")])]}
        app.save_page("scratch", 0, json.dumps(page), client="t")
        app.save_submission(ts.send_payload())  # 卡片上写了红字
        ts.make_pdf(app.books / "sample.pdf", text="Line one of the page")
        app.save_submission(dict(ts.send_payload(nb="book:sample.pdf"), verdicts=[dict(VERDICT)]))  # 没存原文：从旧消息取回
        app.save_submission(ts.send_payload(nb="book:sample.pdf"))  # 原文存在 reader_context 里
        app.bridge.tablet_lang = "en"
        app.save_submission(ts.send_payload())  # 英文对话
        res = self.replay()
        check_recs(self, res, 6)
        self.assertEqual((res["n"]["快照"], res["n"]["书本原文取不回"], res["n"]["页面名取不回"]), (1, 0, 0))
        recs = res["recs"]
        self.assertEqual(sorted(r["lang"] for r in recs), ["en"] + ["zh"] * 5)
        self.assertTrue(any(i["kind"] == "卡片图" for r in recs for i in r["images"]))
        books = [r for r in recs if r["nb"] == "文档页"]
        self.assertEqual(len(books), 2)
        self.assertTrue(all(r["rows"]["书本原文"] > 0 for r in books))
        metas = [json.loads(p.read_text("utf-8")) for p in (app.data / "submissions").glob("*/meta.json")]
        self.assertEqual(sum("reader_context" in m for m in metas if m["nb"].startswith("book:")), 1)
        self.assertTrue(any(m.get("only") for m in metas))

    def test_stitched_blank_page(self):
        rows = [glyph(str(i), 1000 * i, 100 + 720 * i, 300, 32, True) for i in range(6)]
        page, groups, _ = fixture(rows)
        self.app.save_page("scratch", 0, json.dumps(page), client="t")
        crop = dict(x0=0, y0=0, x1=4000, y1=640, scale=.3, w=1200, h=192)
        req = dict(ts.send_payload("A", "scratch"), groups=groups, crop=crop,
                   images=dict(crop="data:image/jpeg;base64," + screenshot(1200, 192)))
        self.app.save_submission(req)
        res = self.replay()
        check_recs(self, res, 1)
        kinds = Counter(i["kind"] for i in res["recs"][0]["images"])
        # 整页交走 W（2026-12-16）：要盖的只有最新写的那个红笔问题，一张读图，另有定位图
        self.assertEqual((kinds["整页图"], kinds["局部图"], kinds["定位图"]), (1, 1, 1))
        self.assertTrue(res["recs"][0]["images"][0]["px"])  # 总览 overview.png 在


class DocStripsReplayTest(DocPage, unittest.TestCase):
    """第 1 条：文档页带对号条和窗口图（照 test_label_strips 的 DocStripsTest 造）；第 3 条：重拼时去掉对号条就对不上。"""

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(pages, "SET_ASIDE_TOUCHING", True))
        req, _ = self.request(viewport=dict(clip=[0, 0, 600, 400], s=2))
        with Spied(lambda gid, size: gid == "g1" or (gid == "g3" and size == (1380, 800))):
            self.app.save_submission(req)

    def test_strips_and_window_are_the_same(self):
        res = replay.collect(self.app.data.resolve(), self.app.books)
        check_recs(self, res, 1)
        kinds = Counter(i["kind"] for i in res["recs"][0]["images"])
        self.assertEqual((kinds["对号条"], kinds["窗口图"]), (1, 1))

    def test_without_strips_the_rebuild_differs(self):
        real = replay.server_paths
        with patch.object(replay, "server_paths", lambda meta, d: dict(real(meta, d), strips=[])):
            res = replay.collect(self.app.data.resolve(), self.app.books)
        self.assertEqual(res["errors"], Counter())
        self.assertFalse(res["recs"][0]["same"])
        self.assertEqual(res["recs"][0]["diff"], "图片清单")


# -- 第 2、3 条：分块对着源码 --------------------------------------------------------------------------------

RELATIONS = {"g1": "在 g2 上面", "g5": "g4 + g2 / g1"}
PARAS = [dict(pid="P1", group="g2", red=False, text="买两斤苹果", status="已确认")]
OTHERS = {"n": 2, "who": [["另一个对话", 2]], "listed": 1, "bare": ["勾（g3）"]}
SRC = ("E:\\d\\book.pdf", 3)
PATHS = {"crop": "E:\\d\\crop.jpg", "sheets": ["E:\\d\\sheet.png"], "zooms": ["E:\\d\\zoom.png"], "strips": []}
STITCH = {"tiles": [{"file": "local-1.png", "regions": ["R1"], "clip": [0, 0, 100, 100], "scale": 1, "groups": ["g1"]},
                    {"file": "window.png", "regions": ["R2"], "clip": [0, 0, 50, 50], "scale": 2, "groups": ["g2"]}],
          "links": [], "overview_only": [], "regions": [], "label_missing": []}


def rich_meta(**kw):
    """书写过程、段落表、补读、更正、词表、别的对话的蓝字、之前的批注、卡片、建议、没回报的修改、长短档、位置关系都盖住。"""
    return pr.meta(role={"page": "editable", "src": "x.docx"}, prev_notes=pr.PREV, dots=1, cards=pr.CARDS,
                   verdicts=pr.VERDICTS, owed=pr.OWED, corrections=[{"guess": "草果", "text": "苹果"}], vocab=["超市", "车票"],
                   relations=RELATIONS, unread=["g5", "g1"], unread_more=2,
                   read_fixes=[{"anchor": "g2", "guess": "买", "text": "卖"}], others=OTHERS, size="full", paragraphs=PARAS,
                   zooms=[{"file": "zoom.png"}], **kw)


def expected_blocks(meta, label, book, src, lang):
    """直接调 build_message 里拼那几段的函数，每块应有的字（块和块之间的空行算在前一块里）。"""
    t = lambda key, **kw: prompt._t(key, lang, **kw)  # noqa: E731
    groups = meta["groups"]
    live = [g for g in sorted(groups, key=lambda g: g["t0"]) if g.get("n", 0) > g.get("erased", 0)]
    by_id = {g["id"]: g for g in groups}
    head = [t("MSG_HEAD")]
    cards = [c for c in meta["cards"] if c.get("img")]
    return {
        "开头": [s + "\n\n" for s in head + [prompt.role_facts(meta, lang)]],
        "页面名": [t("MSG_PAGE", label=label) + "\n\n"],
        "书本原文": [s + "\n\n" for s in prompt.text_block(book, src, lang)],
        "书写过程": [prompt.build_timeline(groups, meta["now"], True, relations=meta["relations"], lang=lang) + "\n\n"],
        "已读段落表": [prompt.paragraph_table(meta["paragraphs"], lang) + "\n\n"],
        "要补交读法的那句": [prompt.unread_line(meta["unread"], meta["unread_more"], lang) + "\n\n"],
        "读法更正": [prompt.read_fix_line(meta["read_fixes"], lang) + "\n\n"],
        "认字帮手": [s + "\n\n" for s in prompt.memory_lines(meta, lang)],
        "别的对话的蓝字": [prompt.others_line(meta["others"], lang) + "\n\n"],
        "卡片上的红字": [t("MSG_CARDS") + "\n".join(f"- {c}" for c in prompt.card_lines(cards, lang=lang)) + "\n\n"],
        "建议的决定": [prompt.verdict_block(meta["verdicts"], lang) + "\n\n"],
        "还没回报的修改": [prompt.owed_block(meta["owed"], lang) + "\n\n"],
        "长短档那句": [prompt.size_line(meta["size"], lang) + "\n\n"],
        "写回那句": [t("MSG_WRITE_BACK", sub_id="S1")],
        "读法": [s for g in live if (s := prompt.fmt_reco(g, by_id, lang))],
        "坐标": [prompt.fmt_box(g["bbox"], lang) for g in live],
        "位置关系句": [RELATIONS[g["id"]] for g in live if g["id"] in RELATIONS],
    }


def mismatches(sp, want):
    """拆出来的块和直接调函数的不一样的那几块（名字）。"""
    got = {}
    for name, s, e in sp["regions"]:
        got.setdefault(name, []).append(sp["text"][s:e])
    for name, s, e in sp["inner"]:
        got.setdefault(name, []).append(sp["text"][s:e])
    return [name for name in want if got.get(name, []) != want[name]]


class BlocksMatchSourceTest(unittest.TestCase):
    """第 2 条：拆出的各块正好等于直接调那个函数的返回。"""

    def split(self, meta, lang="zh", label="草稿本第 1 页", book="原文第一段\n\n原文第二段", src=SRC):
        return replay.split_message(meta, PATHS, label, book, "S1", False, src, lang)

    def test_blocks_equal_direct_calls(self):
        for lang in prompt.LANGS:
            with self.subTest(lang=lang):
                meta = rich_meta()
                sp = self.split(meta, lang)
                self.assertEqual(mismatches(sp, expected_blocks(meta, "草稿本第 1 页", "原文第一段\n\n原文第二段", SRC, lang)), [])
                rows = replay.row_texts(sp)
                self.assertEqual(sum(len(s) for c in FIVE for s in rows[c]), len(sp["text"]))
                self.assertEqual(rows["书写过程里的读法"], expected_blocks(meta, "", "", None, lang)["读法"])
                self.assertEqual(sp["count"], 5)  # 整页、字帖、放大、卡片两张

    def test_lasso_snapshot_and_stitch_heads(self):
        meta = rich_meta(only=True)
        sp = self.split(meta)
        self.assertEqual([n for n, *_ in sp["regions"]][:3], ["开头", "开头", "开头"])
        self.assertTrue(sp["text"].startswith(prompt.MSG_HEAD + "\n\n这次我用套索只圈出了"))
        snap = replay.split_message(rich_meta(), PATHS, "页", "", "S1", True, None, "zh")
        self.assertTrue(snap["text"].startswith(prompt.MSG_SNAPSHOT))
        self.assertNotIn("要补交读法的那句", [n for n, *_ in snap["regions"]])
        # 拼接：图片清单里局部图那几行的坐标不算进书写过程的坐标
        plan = {"tiles": [{"file": "local-1.png", "regions": ["R1"], "clip": [0, 0, 100, 100], "scale": 1, "groups": ["g1"]},
                          {"file": "window.png", "regions": ["R2"], "clip": [0, 0, 50, 50], "scale": 2, "groups": ["g2"]}],
                "links": [], "overview_only": [], "regions": [], "label_missing": []}
        meta = rich_meta(stitch=plan)
        sp = self.split(meta)
        want = expected_blocks(meta, "", "", None, "zh")
        self.assertEqual([sp["text"][a:b] for n, a, b in sp["inner"] if n == "坐标"], want["坐标"])
        self.assertEqual(sp["count"], 7)  # 总览、两张 tiles、字帖、放大、卡片两张


class BreakageTest(unittest.TestCase):
    """第 3 条：故意改坏，拆块的自查要报错（或第 2 条对不上）。"""

    def split(self, meta=None, label="页"):
        return replay.split_message(meta or rich_meta(), PATHS, label, "原文", "S1", False, SRC, "zh")

    def want(self):
        return expected_blocks(rich_meta(), "页", "原文", SRC, "zh")

    def test_a_start_taken_off_the_list(self):
        with patch.dict(replay.FN_STARTS):
            del replay.FN_STARTS["others_line"]  # 那一段落进前一块（整段的块）后面：段间有没认出来的字
            with self.assertRaises(replay.BlockLayout):
                self.split()
        with patch.dict(replay.T_STARTS):
            del replay.T_STARTS["MSG_PAGE"]  # 落进图片清单（开头只是头一截的块）：自查不报，第 2 条对不上
            self.assertIn("页面名", mismatches(self.split(), self.want()))

    def test_a_wrapper_left_out(self):
        with patch.dict(replay.INNER):
            del replay.INNER["fmt_reco"]
            self.assertEqual(mismatches(self.split(), self.want()), ["读法"])

    def test_a_wrapper_that_changes_the_text(self):
        with patch.object(replay, "_wrap", lambda s, name: f"{replay.OPEN}{name}{replay.MID}{s}.{replay.CLOSE}" if s else s):
            with self.assertRaises(replay.MarkMismatch):
                self.split()
        with patch.object(replay, "_wrap", lambda s, name: f"{replay.OPEN}{name}{replay.MID}{s}" if s else s):
            with self.assertRaises(replay.MarkMismatch):  # 少了收尾的标记
                self.split()

    def test_marker_characters_already_in_the_message(self):
        with self.assertRaises(replay.MarkMismatch):
            self.split(label="页" + replay.OPEN)

    def test_sum_and_image_count_checks(self):
        sp = self.split()
        sp["regions"] = sp["regions"][:-1]  # 丢了最后一块
        with self.assertRaises(replay.SumMismatch):
            replay.row_texts(sp)
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data"
            write_sub(data, "20261201-100000-aaaa", dict(BASE, zooms=[{"file": "zoom.png"}]), files=("crop.jpg", "zoom.png"))
            with patch.object(replay, "images_of", lambda meta, d, paths: [("整页图", d / "crop.jpg")]):
                res = collect(data)
            self.assertEqual(res["errors"], Counter({"ImageCount": 1}))


# -- 第 4、5、6 条：照 build_message 写的小存档 ----------------------------------------------------------

BASE = {"page": 0, "page_key": "p0000", "nb": "scratch", "snapshot": False, "now": 200_000, "include_process": True,
        "groups": [dict(g) for g in pr.GROUPS]}


def tiny(path, size=(40, 30)):
    Image.new("RGB", size, "white").save(path)


def write_sub(data, sub_id, meta, files=("crop.jpg",), label="草稿本第 1 页", book="", lang="zh", message=None):
    """照服务的样子写一次单页交稿：meta.json、图、message.txt（照 build_message 和服务给的路径拼）。"""
    d = data / "submissions" / sub_id
    d.mkdir(parents=True)
    for name in files:
        tiny(d / name)
    meta = dict(copy.deepcopy(meta), id=sub_id)
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
    if message is None:
        r = d.resolve()
        src = replay.source_of(meta, data.resolve().parent / "books")
        message = prompt.build_message(copy.deepcopy(meta), replay.server_paths(meta, r), label, book, sub_id,
                                       meta["snapshot"], src=src, lang=lang)
    (d / "message.txt").write_text(message, "utf-8")
    return d


def collect(data):
    """照 main 的样子读：数据目录先 resolve，书目录缺省是它的上一级下的 books。"""
    data = data.resolve()
    return replay.collect(data, data.parent / "books")


def run_main(data, *extra):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = replay.main(["--data", str(data), *extra])
    return code, out.getvalue(), err.getvalue()


SENT = {k: f"zqx{k}q" for k in ("label", "bookname", "booktext", "reco", "read", "prev", "card", "verdict", "vocab", "fix",
                                 "nb", "title", "other", "owedsub", "rel", "join")}
SUB_IDS = ("20261201-101010-a1b2", "20261202-111111-c3d4", "20261203-121212-e5f6")


def sentinel_archive(data):
    """页面名、书名、书本原文、识别结果、读法、之前的批注、卡片、建议、词表、更正表、本子名……都塞哨兵串。"""
    groups = [dict(g) for g in pr.GROUPS]
    groups[1]["reco"] = [SENT["reco"]]
    groups[1]["reco_join"] = {"with": ["g1"], "text": [SENT["join"]], "n": 3, "bbox": [0, 0, 10, 10]}
    book = dict(BASE, nb=f"book:{SENT['bookname']}.pdf", page_key="p0002", page=2, groups=groups,
                role={"page": "editable", "src": SENT["bookname"],
                      "fullOrigin": {"title": SENT["title"], "page": 3, "q": SENT["title"]}},
                read_fixes=[{"anchor": "g2", "guess": SENT["read"], "text": SENT["read"]}],
                corrections=[{"guess": SENT["fix"], "text": SENT["fix"]}], vocab=[SENT["vocab"]],
                prev_notes=[SENT["prev"], {"n": 1, "q": SENT["prev"], "text": SENT["prev"]}],
                cards=[{"n": 1, "img": "card-1.png", "by": SENT["card"], "q": SENT["card"]}],
                verdicts=[dict(VERDICT, text=SENT["verdict"])], owed=[{"sub": SENT["owedsub"], "page": 2, "ids": ["s1"]}],
                others={"n": 1, "who": [[SENT["other"], 1]], "bare": [SENT["other"]]}, relations={"g1": SENT["rel"]},
                paragraphs=[dict(pid="P1", group="g2", red=False, text=SENT["read"], status="已确认")],
                reader_context={"book_text": SENT["booktext"]})
    write_sub(data, SUB_IDS[0], book, files=("crop.jpg", "card-1.png"), label=SENT["label"], book=SENT["booktext"])
    write_sub(data, SUB_IDS[1], dict(BASE, nb=f"pad:{SENT['nb']}", unread=["g5"]), label=SENT["label"])
    write_sub(data, SUB_IDS[2], dict(BASE, nb=f"pad:{SENT['nb']}"), label=SENT["label"], lang="en")


def tree(root):
    """数据目录里每个文件的名字、大小、修改时间、内容。"""
    out = {}
    for p in sorted(root.rglob("*")):
        st = p.stat()
        out[p.relative_to(root).as_posix()] = (p.is_dir(), st.st_size, st.st_mtime_ns,
                                               None if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest())
    return out


class PrivacyTest(unittest.TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory())) / "data"
        sentinel_archive(self.data)

    def test_no_user_text_ids_or_paths_in_the_output(self):
        """第 4 条：哨兵串、交稿编号、路径一个都不出；三次都和真发的一样。"""
        code, out, err = run_main(self.data, "--today", "2026-12-03")
        self.assertEqual(code, 0, out)
        res = collect(self.data)
        check_recs(self, res, 3)
        self.assertGreater(res["recs"][0]["rows"]["书本原文"], 0)
        for text in (out, err):
            for s in (*SENT.values(), *SUB_IDS, str(self.data), str(self.data.resolve()), "zqx"):
                self.assertNotIn(s, text)
        self.assertIn("其中和真发的逐字一样 3 次", out)

    def test_exception_text_is_not_printed_and_exit_code_is_1(self):
        """第 6 条：build_message 里抛异常，只按类名计数，照常出表，退出码 1；异常的说明不出。"""
        with patch.object(prompt, "build_message", side_effect=ValueError(SENT["label"])):
            code, out, err = run_main(self.data)
        self.assertEqual(code, 1)
        self.assertIn("出错 3 次：ValueError 3（退出码 1）", out)
        self.assertNotIn(SENT["label"], out + err)
        self.assertIn("## 全部", out)

    def test_nothing_in_the_data_folder_changes(self):
        """第 5 条：跑之前和之后，数据目录里每个文件的名字、大小、修改时间、内容都一样。"""
        before = tree(self.data.parent)
        run_main(self.data)
        self.assertEqual(tree(self.data.parent), before)


class CountsTest(unittest.TestCase):
    """第 6 条：统计、30 天、旧格式。"""

    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory())) / "data"

    def test_median_and_nearest_rank(self):
        self.assertEqual(replay.trio(range(1, 11)), (6, 9, 10))  # 中位 5.5、⌈9⌉ = 第 9 个
        self.assertEqual(replay.trio([3, 1, 2]), (2, 3, 3))  # ⌈2.7⌉ = 第 3 个
        self.assertEqual(replay.trio([7, 1]), (4, 7, 7))
        self.assertEqual(replay.trio([5]), (5, 5, 5))
        self.assertIsNone(replay.trio([]))
        self.assertEqual(replay.nearest_rank(range(1, 21), .9), 18)

    def test_today_cuts_the_last_30_days_and_half_months(self):
        for k, day in enumerate(("20261101", "20261102", "20261116", "20261201")):
            write_sub(self.data, f"{day}-090000-000{k}", BASE)
        code, out, _ = run_main(self.data, "--today", "2026-12-01")
        self.assertEqual(code, 0)
        recent = out.split("## 最近 30 天（2026-11-02 到 2026-12-01）")[1]
        self.assertIn("### 全部种类\n\n交稿 3 次", recent)
        self.assertIn("### 文档页\n\n没有。", recent)
        self.assertIn("交稿 4 次", out.split("## 最近 30 天")[0])
        self.assertRegex(out, r"\| 2026-11-01 \| 2 \| \d+ \|\n\| 2026-11-16 \| 1 \| \d+ \|\n\| 2026-12-01 \| 1 \| \d+ \|")

    def test_old_format_and_unknown_heads_are_counted_not_errors(self):
        write_sub(self.data, "20261201-090000-0001", {k: v for k, v in BASE.items() if k != "page_key"}, message="x")
        write_sub(self.data, "20261201-090000-0002", BASE, files=(), message="x")
        write_sub(self.data, "20261201-090000-0003", dict(BASE, groups=[{"id": "g1", "t0": 0, "t1": 1}]), message="x")
        write_sub(self.data, "20261201-090000-0004", BASE, message="不是草稿纸的开头")
        write_sub(self.data, "20261201-090000-0005", dict(BASE, snapshot=True), message="x")
        (self.data / "submissions" / "20261201-090000-0006").mkdir()
        scan = self.data / "submissions" / "20261201-090000-0007"
        scan.mkdir()
        (scan / "meta.json").write_text(json.dumps({"kind": "scan"}), "utf-8")
        res = collect(self.data)
        self.assertEqual(res["errors"], Counter())
        self.assertEqual(res["old"], Counter({"缺键": 1, "缺 crop.jpg": 1, "组缺键": 1}))
        self.assertEqual((res["n"]["开头认不出"], res["n"]["快照"], res["n"]["没有 meta"], res["kinds"]["整本"]), (1, 1, 1, 1))
        self.assertEqual(len(res["sent"]), 4)  # 旧格式的也算进按半个月的字数
        code, out, _ = run_main(self.data)
        self.assertEqual(code, 0)
        self.assertIn("旧格式跳过 3 个（组缺键 1、缺 crop.jpg 1、缺键 1）", out)

    def test_only_the_identical_ones_get_their_own_section(self):
        """重拼出来和真发的不一样的（当时的代码拼的）：进「全部」，不进「和真发的逐字一样的」那一节；开头写明各几次、哪几天。"""
        write_sub(self.data, "20261120-090000-0001", BASE, message=None)
        d = write_sub(self.data, "20261201-090000-0002", BASE)
        (d / "message.txt").write_text((d / "message.txt").read_text("utf-8") + "旧代码多出来的一行", "utf-8")
        code, out, _ = run_main(self.data, "--today", "2026-12-01")
        self.assertEqual(code, 0)
        self.assertIn("- 重拼出来和真发的逐字一样的 1 次（2026-11-20 到 2026-11-20），不一样的 1 次（2026-12-01 到 2026-12-01）", out)
        self.assertIn("## 全部\n\n### 全部种类\n\n交稿 2 次，其中和真发的逐字一样 1 次。", out)
        self.assertIn("## 和真发的逐字一样的\n\n### 全部种类\n\n交稿 1 次，其中和真发的逐字一样 1 次。", out)

    def test_text_table_shares_add_up(self):
        """文字表末一栏：每一块的字加起来 ÷ 整条消息的字加起来；五大类加起来是 100%。"""
        recs = [dict(rows={"书写过程": 30, "其余": 10}, total=40, sent=40), dict(rows={"书写过程": 10, "其余": 50}, total=60, sent=60)]
        out = "\n".join(replay.text_table(recs))
        self.assertIn("| 书写过程 | 20 | 30 | 30 | 40.0 |", out)
        self.assertIn("| 其余 | 30 | 50 | 50 | 60.0 |", out)
        self.assertIn("| 整条消息（五大类之和） | 50 | 60 | 60 | 100.0 |", out)
        self.assertIn("| 　开头 | 0 | 0 | 0 | 0.0 |", out)

    def test_late_confirm_answers_are_their_own_kind(self):
        """晚到的确认回答（server.answer_confirm 存的：meta 带 nb、page_key、groups，没有 snapshot）不算单页交稿，
        不进重拼、不进按半个月的字数、不进连着交同一页（带队 2026-12-15 加）。"""
        meta = {"target": "s", "nb": "pad:x", "page": 0, "page_key": BASE["page_key"], "groups": BASE["groups"],
                "crop": {"x0": 0, "y0": 0, "scale": 1}, "sel": None}
        c = {"where": "g1", "questions": [{"anchor": "g1", "question": "q", "guess": "x"}]}
        for k, lang in enumerate(prompt.LANGS):
            write_sub(self.data, f"20261201-09000{k}-000{k}", meta, files=(),
                      message=prompt.build_confirm_answer(c, [{"text": "x"}], late=True, lang=lang))
        write_sub(self.data, "20261201-100000-0009", BASE)
        res = collect(self.data)
        check_recs(self, res, 1)
        self.assertEqual(res["kinds"]["晚到的确认"], len(prompt.LANGS))
        self.assertEqual((res["n"]["单页"], res["n"]["单页非快照"], len(res["sent"]), len(res["singles"])), (1, 1, 1, 1))
        self.assertEqual(res["old"], Counter())

    def test_stitch_without_overview_png_is_still_rebuilt(self):
        """有拼接、总览 overview.png 不在（只有旧的 overview.jpg）：不算旧格式，照常重拼，整页图算一张、像素记缺。"""
        write_sub(self.data, "20261201-090000-0001", dict(BASE, stitch=STITCH),
                  files=("crop.jpg", "overview.jpg", "local-1.png", "window.png"))
        res = collect(self.data)
        check_recs(self, res, 1)
        self.assertEqual((res["old"], res["n"]["拼接总览不在"]), (Counter(), 1))
        whole = res["recs"][0]["images"][0]
        self.assertEqual((whole["kind"], whole["px"]), ("整页图", None))
        self.assertEqual(Counter(i["kind"] for i in res["recs"][0]["images"]), Counter({"整页图": 1, "局部图": 1, "窗口图": 1}))
        code, out, _ = run_main(self.data)
        self.assertEqual(code, 0)
        self.assertIn("有拼接、总览 overview.png 不在的 1 次", out)

    def test_a_failing_section_keeps_the_rest(self):
        """出表时一节出错：那一节只出一句类名，别的节照出，退出码 1，异常的说明不出。"""
        write_sub(self.data, "20261201-090000-0001", BASE)
        with patch.object(replay, "sent_lines", side_effect=ValueError("zqxsecretq")):
            code, out, err = run_main(self.data)
        self.assertEqual(code, 1)
        self.assertIn("（这一节出错：ValueError）", out)
        self.assertIn("出表时出错 1 次：ValueError 1", out)
        self.assertIn("### 全部种类\n\n交稿 1 次", out)
        self.assertIn("## 固定说明", out)
        self.assertNotIn("zqxsecretq", out + err)

    def test_fixed_text_rows(self):
        for lang in prompt.LANGS:
            text, rows = replay.protocol_rows(lang)
            self.assertEqual(len(rows), 15)
            self.assertEqual([n for n, _ in rows][:3], ["PROTO_TITLE", "PROTO_INTRO", "PROTO_LOOK"])
            self.assertEqual(rows[-1][0], "OTHER_HINT")
            self.assertEqual(sum(len(r) for _, r in rows) + 14, len(text))
        lines = replay.fixed_lines()
        self.assertIn("| 合计（8 个） |", "\n".join(lines))


def g(gid, t0, ids, erased=0, version=True):
    """一组笔：ids 是这一组全部的笔（含擦掉的），version 只列还在的（照平板，每项第一个是笔的 id）。"""
    live = ids[erased:]
    out = {"id": gid, "t0": t0, "t1": t0 + 500, "n": len(ids), "erased": erased, "bbox": [0, t0 // 10, 50, t0 // 10 + 20], "ids": ids}
    if version:
        out["version"] = [[k, "", 2.1, 3, 0] for k in live]
    return out


EARLIER = [g("g1", 1000, ["a", "b"]), g("g2", 2000, ["c"])]
LATER = [g("g1", 1000, ["a", "b"]),                       # 2 支，没有新的
         g("g2", 2000, ["c", "d"]),                       # 2 支，d 是新的
         g("g3", 3000, ["e", "f"]),                       # 2 支，都是新的
         g("g4", 4000, ["gone", "h"], erased=1, version=False),   # 擦过一支、没有 version，整组的 id 都是新的：1 支新的
         g("g5", 5000, ["c", "z"], erased=1, version=False)]      # 擦过、没有 version，又有旧笔：算不准


class RunsTest(unittest.TestCase):
    """第 6 条：A-3、A-4、A-5 在手造的两次交稿上出已知的比例。"""

    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory())) / "data"

    def test_repeated_lines(self):
        self.assertEqual(replay.repeated(["a\nbb\nccc\n"], ["bb\nx\n"]), 3)
        self.assertEqual(replay.repeated(["x\nx\n"], ["x\n"]), 2)  # 多重集合：一行只配一次
        self.assertEqual(replay.repeated(["abc"], ["abc\n"]), 3)  # 行末的 \n 不算内容
        self.assertEqual(replay.lines_of("a\n\nb"), ["a\n", "\n", "b"])

    def test_same_page_twice_a3_a4_a5(self):
        pad = dict(BASE, nb="pad:x")
        write_sub(self.data, "20261201-090000-0001", dict(pad, groups=EARLIER, unread=["g1"]))
        write_sub(self.data, "20261201-093000-0002", dict(pad, groups=LATER, unread=["g2", "g1"], unread_more=1))
        write_sub(self.data, "20261201-100000-0003", dict(pad, groups=LATER))  # 和上一次一模一样
        write_sub(self.data, "20261201-100000-0004", dict(pad, groups=LATER, page_key="b1234abcd"))  # 别的页
        res = collect(self.data)
        check_recs(self, res, 4)
        runs, no_key = replay.page_runs(res["singles"])
        self.assertEqual((sorted(len(r) for r in runs), no_key), ([1, 3], 0))
        run = next(r for r in runs if len(r) == 3)
        pairs = list(zip(run, run[1:]))
        # A-4：第一对 7 支还在的笔（算不准的 g5 不算）里 4 支新的，4 组里 3 组有新笔；第二对一支新的都没有
        got = replay.a4_pairs(pairs)
        self.assertEqual(got[0], (4 / 7, 3 / 4, True))
        self.assertEqual(got[1], (0, 0, True))
        # A-3：第二对和前一次一模一样，各块都是 100%；第一对的书写过程有一部分行是新的
        out = "\n".join(replay.a3_lines(pairs))
        self.assertIn("| 整条消息 | 2 | ", out)
        self.assertIn("| 图（按张数） | 2 | 100 | 100 | 100 |", out)
        ra, rb = run[0]["rec"], run[1]["rec"]
        r = replay.repeated(rb["texts"]["书写过程"], ra["texts"]["书写过程"]) / rb["rows"]["书写过程"]
        self.assertTrue(0 < r < 1)
        self.assertIn(f"| 书写过程 | 2 | {round(100 * (r + 1) / 2)} | 100 | 100 |", out)
        self.assertIn("前后两次隔了多久（分钟）：中位 30、90 分位 30、最大 30（2 对）。", out)
        # A-5：第一次交的 g1 另列；第二次 g2 有新笔、g1 没有，另有 1 组没列出；字按组号分摊
        groups, chars, subs = replay.a5_counts(runs)
        self.assertEqual(subs, 2)
        self.assertEqual(groups, Counter({"这一页第一次交": 1, "这次新写的": 1, "以前就欠着的": 1, "没列出的（unread_more）": 1}))
        first = len(prompt.unread_line(["g1"])) + 2
        second = len(prompt.unread_line(["g2", "g1"], 1)) + 2
        tail = len(prompt._t("UNREAD_MORE", "zh", more=1))
        self.assertEqual(chars["这一页第一次交"], first)
        self.assertEqual((chars["这次新写的"], chars["以前就欠着的"]), ((second - tail) / 2, (second - tail) / 2))
        self.assertEqual(chars["没列出的（unread_more）"], tail)
        code, text, _ = run_main(self.data)
        self.assertEqual(code, 0)
        self.assertIn("有页键的 2 页、2 对", text)
        self.assertIn("| 还在的笔里新写的 | 2 | 29 | 57 | 57 |", text)  # 中位 (4/7 + 0) / 2

    def test_pooled_ratio_and_pairs_that_share_strokes(self):
        """A-3 整条消息合起来的比例（各对重复的字 ÷ 各对后一次的字）；前后两次笔迹 id 有交集的对另算（和 Codex 那份对照用）。"""
        write_sub(self.data, "20261201-090000-0001", dict(BASE, nb="pad:x", groups=EARLIER))
        write_sub(self.data, "20261201-093000-0002", dict(BASE, nb="pad:x", groups=LATER))
        write_sub(self.data, "20261201-090000-0003", dict(BASE, nb="pad:y", groups=[g("g1", 1000, ["q1"])]))
        write_sub(self.data, "20261201-093000-0004", dict(BASE, nb="pad:y", groups=[g("g1", 1000, ["q2"])]))
        res = collect(self.data)
        check_recs(self, res, 4)
        runs, _ = replay.page_runs(res["singles"])
        pairs = [(a, b) for run in runs for a, b in zip(run, run[1:])]
        hits = {b["meta"]["nb"]: (replay.repeated([b["rec"]["text"]], [a["rec"]["text"]]), len(b["rec"]["text"])) for a, b in pairs}
        whole = sum(h for h, _ in hits.values()) / sum(n for _, n in hits.values())
        h, n = hits["pad:x"]
        out = "\n".join(replay.a3_lines(pairs))
        self.assertIn(f"：{round(100 * whole, 1)}%（2 对）。", out)
        self.assertIn(f"其中前后两次笔迹 id 有交集的 1 对（组的 ids 含擦掉的笔）：每对中位 {round(100 * h / n)}%、合起来 "
                      f"{round(100 * h / n, 1)}%。", out)

    def test_last_30_days_by_the_later_submission(self):
        """A-3、A-4、A-5 再出最近 30 天一份：一对按后一次的日子切；补读按那一次的日子切。"""
        pad = dict(BASE, nb="pad:x")
        write_sub(self.data, "20261001-090000-0001", dict(pad, groups=EARLIER, unread=["g1"]))
        write_sub(self.data, "20261020-090000-0002", dict(pad, groups=LATER, unread=["g2"]))
        write_sub(self.data, "20261201-090000-0003", dict(pad, groups=LATER))
        code, out, _ = run_main(self.data, "--today", "2026-12-01")
        self.assertEqual(code, 0)
        whole, recent = out.split("## 连着交同一页")[1].split("## 图文件和整页图大小")[0].split("### 最近 30 天（2026-11-02 到 2026-12-01，按后一次的日子）")
        self.assertIn("两次都重拼了的 2 对", whole)
        self.assertIn("重拼了、带补读（unread）的交稿 2 次", whole)
        self.assertIn("#### A-3 重复比例\n\n两次都重拼了的 1 对", recent)
        self.assertIn("| 还在的笔里新写的 | 1 | 0 | 0 | 0 |", recent)
        self.assertIn("重拼了、带补读（unread）的交稿 0 次", recent.split("### 两次都和真发的逐字一样的")[0])
        same = out.split("### 两次都和真发的逐字一样的（补读：那一次和真发的一样）")[1]
        self.assertIn("#### A-3 重复比例\n\n两次都重拼了的 2 对", same)

    def test_pairs_where_one_side_was_built_by_older_code(self):
        """一对里有一次和真发的不一样（当时的代码拼的）：进「全部」，不进「两次都和真发的逐字一样的」；前一次、后一次各试一回。"""
        pad = dict(BASE, nb="pad:x")
        for older in (0, 1):
            with self.subTest(older=older):
                data = self.data / str(older)
                subs = [write_sub(data, "20261120-090000-0001", dict(pad, groups=EARLIER, unread=["g1"])),
                        write_sub(data, "20261121-090000-0002", dict(pad, groups=LATER, unread=["g2"]))]
                f = subs[older] / "message.txt"
                f.write_text(f.read_text("utf-8") + "旧代码多出来的一行", "utf-8")
                code, out, _ = run_main(data, "--today", "2026-12-01")
                self.assertEqual(code, 0)
                runs = out.split("## 连着交同一页")[1]
                self.assertIn("#### A-3 重复比例\n\n两次都重拼了的 1 对", runs.split("### 最近 30 天")[0])
                same = runs.split("### 两次都和真发的逐字一样的（补读：那一次和真发的一样）")[1]
                self.assertIn("#### A-3 重复比例\n\n两次都重拼了的 0 对", same)
                self.assertIn("重拼了、带补读（unread）的交稿 1 次", same)

    def test_pairs_without_ids_are_skipped(self):
        old = [dict(x) for x in EARLIER]
        del old[1]["ids"]
        pair = (dict(meta=dict(groups=old)), dict(meta=dict(groups=LATER)))
        self.assertEqual(replay.a4_pairs([pair]), [None])
        self.assertEqual(replay.known_ids([{"id": "g1", "n": 0}]), set())  # 没有笔的组不要 ids
        self.assertEqual(replay.fresh([g("g1", 1, ["a", "b"], version=False)], {"a"}), {"g1": (2, 1)})
        bad = dict(g("g1", 1, ["a", "b"]), version=[["a", "", 2.1, 3, 0]])  # version 少了一支：对不上 n - erased
        self.assertEqual(replay.fresh([bad], set()), {"g1": (2, None)})


class A2A6Test(unittest.TestCase):
    """A-2：列了的图里文件不在的、整页图按长边 1200 折算；A-6：分档。"""

    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory())) / "data"

    def test_missing_files_and_crop_scaled_to_1200(self):
        d = write_sub(self.data, "20261201-090000-0001", dict(BASE, zooms=[{"file": "zoom.png"}], page_size={"w": 1000, "h": 3000}),
                      files=())
        tiny(d / "crop.jpg", (2400, 600))  # 放大图列了、文件不在
        res = collect(self.data)
        check_recs(self, res, 1)
        out = "\n".join(replay.a2_lines(res["recs"]))
        self.assertIn("| 放大图 | 1 | 1 |", out)
        self.assertIn("| 整页图 | 1 | 0 |", out)
        self.assertIn("| 存下的 | 1 | 1440000 | 1440000 | 1440000 |", out)
        self.assertIn("| 按长边 1200 折算以后 | 1 | 360000 | 360000 | 360000 |", out)
        six = "\n".join(replay.a6_lines(res["recs"]))
        n = sum(x["n"] - x.get("erased", 0) for x in pr.GROUPS)
        self.assertIn(f"| <100 | 1 | {res['recs'][0]['total']} / {res['recs'][0]['total']} | 2 / 2 | 1440000 / 1440000 |", six)
        self.assertEqual(res["recs"][0]["live"], n)
        self.assertIn("| ≤5656 | 1 |", six)
        self.assertIn("| 没有页高 | 0 | — | — | — |", six)

    def test_bins(self):
        self.assertEqual([replay.below(v, replay.STROKE_BINS) for v in (0, 99, 100, 299, 300, 999, 1000, 5000)],
                         ["<100", "<100", "100–299", "100–299", "300–599", "600–999", "≥1000", "≥1000"])
        self.assertEqual(replay.bin_labels(replay.GROUP_BINS, False), ["<20", "20–49", "50–99", "100–199", "≥200"])
        self.assertEqual([replay.at_most(v, replay.HEIGHT_BINS) for v in (1414, 1415, 5656, 5657, None)],
                         ["≤1414", "≤2828", "≤5656", "更高", "没有页高"])


if __name__ == "__main__":
    unittest.main()
