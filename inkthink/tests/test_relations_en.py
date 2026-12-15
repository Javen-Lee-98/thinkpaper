"""英文消息里漏的中文、英文的短批注长度（2026-12-14，F2；真跑查出的两处）。

- relations.py 拼的位置说法有了英文（relations_en.EN，键是 relations 里 R_ 开头的常量名、占位符一样）：describe、blue_targets
  按 lang 出字；lang 是 "zh"（缺省）时逐字节和以前一样（下面每一种句子都写死了中文原句，另见 tests/test_relations.py、test_brackets.py）。
- 服务按收消息的对话的语言拼位置说法：英文的整页消息、整本消息里，除了电脑识别出的读法，没有汉字和全角标点。
- 撤回消息里服务和 keep.py 给的说明（warning）：英文时逐句换成英文（server.undo_warning、server_en.UNDO_WARNINGS）。
- 短批注的长度：服务按「字」量（拉丁字母算半个），英文的工具说明和超限提示按字母说（字数 × 2）：约 80 个字母、超过 120 个字母收起。
"""
import json
import os
import re
import string
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # 单独跑这个文件时也找得到 test_relations

import pages  # noqa: E402
import prompt  # noqa: E402
import relations  # noqa: E402
import relations_en  # noqa: E402
import server  # noqa: E402
import server_en  # noqa: E402
import tool_text  # noqa: E402
import test_server as ts  # noqa: E402  只引模块（不把它的测试类引进来，免得跑两遍）
import keep  # noqa: E402
from keep import Keeper  # noqa: E402
from test_brackets import PAGES  # noqa: E402  只引这一个表
from test_relations import Paper  # noqa: E402  只引这一个类
from test_stitch import screenshot  # noqa: E402

WIDE = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
T0 = 1_700_000_000_000


def fields(s):
    return {f for _, f, _, _ in string.Formatter().parse(s) if f}


class Table(unittest.TestCase):
    def test_same_names_types_placeholders(self):
        for name, en in relations_en.EN.items():
            with self.subTest(name=name):
                self.assertTrue(name.startswith("R_"))
                zh = getattr(relations, name)
                self.assertIs(type(en), type(zh))
                if isinstance(zh, dict):
                    self.assertEqual(set(en), set(zh))
                    for v in en.values():
                        self.assertIsNone(WIDE.search(v), v)
                else:
                    self.assertEqual(fields(en), fields(zh))
                    self.assertIsNone(WIDE.search(en), en)

    def test_every_chinese_phrase_has_english(self):
        for name in dir(relations):
            value = getattr(relations, name)
            if name.startswith("R_") and WIDE.search(str(value)):
                self.assertIn(name, relations_en.EN, name)

    def test_missing_english_falls_back_to_chinese(self):
        with mock.patch.dict(relations_en.EN, clear=True):
            self.assertEqual(relations._t("R_LATE", "en"), "回头补写")
        with mock.patch.dict(relations_en.EN, {"R_SIDES": {"右侧": "to the right of"}}):
            self.assertEqual(relations._t("R_SIDES", "en")["左侧"], "左侧")


def page(name):
    """每种位置说法一页：(笔迹, 纸上的蓝字 [(称呼, 外框)]；称呼写 NOTE 的按语言换成那种语言的蓝字批注 a3)。"""
    p, blue = Paper(), ()
    if name == "above_area":  # 长线没贴着哪一行，上方一片有两组
        p.word(100, 500), p.word(150, 500), p.add([[(90, 560), (400, 560)]], red=True)
    elif name == "above_one":
        p.word(100, 500), p.add([[(90, 560), (400, 560)]], red=True)
    elif name == "block":  # 两行左对齐的一段，第二行下面划线
        p.word(100, 300), p.word(100, 330), p.add([[(90, 352), (140, 352)]], red=True)
    elif name == "rest":
        p.word(100, 400), p.word(150, 400), p.add([[(95, 422), (140, 422)]], red=True)
    elif name == "rest_count":
        for k in range(6):
            p.word(100 + 50 * k, 400)
        p.add([[(95, 422), (140, 422)]], red=True)
    elif name == "whole_line":
        p.word(100, 400), p.word(150, 400), p.add([[(95, 422), (190, 422)]], red=True)
    elif name == "struck":
        p.word(100, 400), p.add([[(88, 409), (160, 409)]], red=True)
    elif name == "circle":
        p.word(100, 100), p.add([[(90, 85), (150, 85), (150, 135), (90, 135), (90, 85)]], t=44000)
    elif name == "circle_five":  # 中文写全了不长（英文那句长过 25 个字母）：两种都写全
        for k in range(5):
            p.word(100 + 40 * k, 100)
        p.add([[(90, 85), (300, 85), (300, 135), (90, 135), (90, 85)]], t=44000)
    elif name == "circle_many":  # 写全了太长：只写头一个
        for k in range(8):
            p.word(100 + 40 * k, 100)
        p.add([[(90, 85), (420, 85), (420, 135), (90, 135), (90, 85)]], t=44000)
    elif name == "side":  # 竖线贴着三行
        p.word(100, 500), p.word(100, 530), p.word(100, 560)
        p.add([[(150, 495), (150, 525), (150, 555), (150, 585)]], red=True)
    elif name == "between":
        p.word(100, 100), p.word(200, 100), p.word(150, 100, red=True, t=50000)
    elif name == "two":  # 挨着两处同名的蓝字
        p.word(100, 100), p.word(150, 200, red=True, t=50000)
        blue = [("NOTE", [145, 225, 185, 240]), ("NOTE", [145, 180, 185, 195])]
    elif name == "blue":
        p.word(100, 100), p.word(150, 200, red=True, t=50000)
        blue = [("NOTE", [140, 230, 190, 250])]
    elif name == "red_right":
        p.word(100, 100), p.word(140, 100, red=True, t=50000)
    elif name == "next_right":
        p.word(100, 100), p.word(400, 400), p.word(140, 100)
    elif name == "next_below":
        p.word(100, 100), p.word(400, 400), p.word(100, 125)
    elif name == "late_at":
        p.word(100, 100), p.word(146, 100, n=1, t=41000)
    elif name == "late":
        p.word(100, 100), p.word(100, 128), p.word(140, 114, n=1, t=41000)
    return p, blue


# 每种句子：(页, 组, 中文原句, 英文)。中文原句是改之前的代码出的字（逐字节）。
SENTENCES = [
    ("above_area", "g3", "没贴着哪一行；它上方、左右范围里最近的手写是 x 99–182、y 499–519 这一片（2 组，最下面一行 g1+g2）",
     "not attached to any line; the nearest handwriting above it, within its left-right span, is the area x 99–182, y 499–519 "
     "(2 groups, bottom line g1+g2)"),
    ("above_one", "g2", "没贴着哪一行；它上方最近的手写是 g1", "not attached to any line; the nearest handwriting above it is g1"),
    ("block", "g3", "画在 g2 下方；这一行和上下共 2 行左边对齐、挨着，它是第 2 行：g1 / g2",
     "drawn under g2; with the lines above and below it, 2 lines are left-aligned and adjacent, and this is line 2: g1 / g2"),
    ("rest", "g3", "画在 g1 下方（这一行还有 g2）", "drawn under g1 (this line also has g2)"),
    ("rest_count", "g7", "画在 g1 下方（这一行还有 5 块）", "drawn under g1 (this line also has 5 more pieces)"),
    ("whole_line", "g3", "画在 g1、g2 下方（整行）", "drawn under g1, g2 (the whole line)"),
    ("struck", "g2", "划在 g1 上面", "drawn through g1"),
    ("circle", "g2", "圈住 g1", "circles g1"),
    ("circle_five", "g6", "圈住 g1、g2、g3、g4、g5", "circles g1, g2, g3, g4, g5"),
    ("circle_many", "g9", "圈住 g1 等", "circles g1 and others"),
    ("side", "g4", "竖着画在 3 行右侧：g1 / g2 / g3（整段）", "drawn vertically to the right of 3 lines: g1 / g2 / g3 (the whole block)"),
    ("between", "g3", "位于 g1 与 g2 之间", "between g1 and g2"),
    ("two", "g2", "靠近两处（看图确认）", "near two places (check the image)"),
    ("blue", "g2", "在蓝字批注（a3）正上方", "directly above blue-ink note (a3)"),
    ("red_right", "g2", "在 g1 右侧", "to the right of g1"),
    ("next_right", "g3", "接在 g1 右侧，同一行", "continues to the right of g1, on the same line"),
    ("next_below", "g3", "接在 g1 下方", "continues below g1"),
    ("late_at", "g2", "回头补写，写在 g1 右侧", "added later, written to the right of g1"),
    ("late", "g3", "回头补写", "added later"),
]
NOTE = {"zh": "蓝字批注（a3）", "en": "blue-ink note (a3)"}

# 括号（M2，开关开着时）：test_brackets 的几页
BRACKET_SENTENCES = [
    ("title_first_branch", "g1", "g1 里有一道括号，右边括住 4 行：g1 右边那段 / g2 / g3 / g4；左边对着 g1 左边那段",
     "g1 has a bracket in it, which encloses 4 lines on its right side: g1 (right part) / g2 / g3 / g4; "
     "on its left side it faces g1 (left part)"),
    ("two_strokes", "g1", "g1、g3 里的 2 笔接成一道括号，右边括住 3 行：g1 / g2 / g3",
     "the 2 strokes in g1, g3 join into one bracket, which encloses 3 lines on its right side: g1 / g2 / g3"),
    ("old_with_title", "g5", "竖着画在 3 行左侧：g2 / g3 / g4（整段）；左边对着 g1",
     "drawn vertically to the left of 3 lines: g2 / g3 / g4 (the whole block); on its left side it faces g1"),
    ("vline_in_group", "g3", "g3 里有一道竖线，左边挨着 3 行：g1 / g2 / g3",
     "g3 has a vertical line in it, which is next to 3 lines on its left side: g1 / g2 / g3"),
]


class Sentences(unittest.TestCase):
    def say(self, name, lang):
        p, blue = page(name)
        blue = [(NOTE[lang] if n == "NOTE" else n, b) for n, b in blue]
        if lang == "zh":  # 不传 lang：老调用照旧出中文
            return relations.describe(p.groups, p.strokes, blue)
        return relations.describe(p.groups, p.strokes, blue, lang=lang)

    def test_each_sentence_in_both_languages(self):
        for name, gid, zh, en in SENTENCES:
            with self.subTest(name=name):
                self.assertEqual(self.say(name, "zh").get(gid), zh)
                said = self.say(name, "en")
                self.assertEqual(said.get(gid), en)
                for v in said.values():
                    self.assertIsNone(WIDE.search(v), v)

    def test_brackets_in_both_languages(self):
        with mock.patch.object(relations, "BRACKETS", True):
            for name, gid, zh, en in BRACKET_SENTENCES:
                with self.subTest(name=name):
                    p = PAGES[name]()
                    self.assertEqual(relations.describe(p.groups, p.strokes).get(gid), zh)
                    self.assertEqual(relations.describe(p.groups, p.strokes, lang="en").get(gid), en)
            # brackets() 给的字段照旧是中文（真实页面对照、test_brackets 按它比）
            p = PAGES["title_first_branch"]()
            b, = relations.brackets(p.groups, p.strokes)
            self.assertEqual((b["refs"][0], b["facing_ref"]), ("g1 右边那段", "g1 左边那段"))
            for name, make in PAGES.items():  # 每一页的英文句子里都没有汉字
                with self.subTest(page=name):
                    p = make()
                    for v in relations.describe(p.groups, p.strokes, lang="en").values():
                        self.assertIsNone(WIDE.search(v.replace("……", "")), v)

    def test_blue_targets_names(self):
        ai = [{"id": "a3", "type": "figure", "box": [0, 0, 10, 10]},
              {"id": "x1", "type": "formula", "box": [0, 0, 10, 10], "author": {"ai": "Claude"}},
              {"id": "x2", "type": "sketch", "box": [0, 0, 10, 10], "author": {"ai": "小助手"}},
              {"id": "n1", "type": "note", "text": "hi", "lay": {"x": 0, "y": 0, "fs": 21, "lh": 28, "lines": ["hi"]},
               "author": {"ai": "Codex"}}]
        pg = {"strokes": [], "ai": ai}
        with mock.patch.object(pages, "ai_box", side_effect=lambda it: it.get("box")):
            zh = [n for n, _ in relations.blue_targets(pg)]
            en = [n for n, _ in relations.blue_targets(pg, "en")]
        self.assertEqual(zh, ["图（a3）", "Claude 的公式", "小助手的示意图", "Codex 的蓝字批注"])
        self.assertEqual(en, ["figure (a3)", "Claude's formula", "小助手's sketch", "Codex's blue-ink note"])


def strokes():
    """一页用到好几种位置说法的笔迹（和 tests/test_relations.example 差不多，坐标是平板那样的）。"""
    def word(x, y, t, sid, red=False, n=3):
        out = []
        for j in range(n):
            u = x + 12 * j
            s = {"id": f"{sid}-{j}", "t0": T0 + t + j * 20, "w": 2.1,
                 "pts": [[px, py, .5, k * 10] for k, (px, py) in enumerate([(u, y), (u, y + 9), (u + 2, y + 9), (u + 5, y + 9), (u + 7, y + 18)])]}
            if red:
                s["c"] = "r"
            out.append(s)
        return out

    def line(sid, t, pts, red=False):
        s = {"id": sid, "t0": T0 + t, "w": 2.1, "pts": [[x, y, .5, k * 10] for k, (x, y) in enumerate(pts)]}
        if red:
            s["c"] = "r"
        return [s]
    return (word(100, 100, 1000, "a") + word(300, 100, 2000, "b") + word(100, 250, 3000, "c") + word(300, 250, 4000, "d")
            + word(146, 100, 41000, "e", n=1)                                                         # g5 回头补写
            + line("f", 44000, [(285, 85), (350, 85), (350, 135), (285, 135), (285, 85)])              # g6 圈
            + line("g", 47000, [(90, 278), (155, 278)])                                                # g7 划在下面
            + word(300, 283, 50000, "h", red=True)                                                     # g8 红字在 g4 正下方
            + word(345, 100, 53000, "i", red=True))                                                    # g9 红字在 g2 右侧


PHRASES = {"zh": ["回头补写，写在 g1 右侧", "圈住 g2", "画在 g3 下方", "在 g4 正下方", "在 g2 右侧"],
           "en": ["added later, written to the right of g1", "circles g2", "drawn under g3", "directly below g4", "to the right of g2"]}
# 电脑识别出的读法（用户的内容那一类，可能是汉字）：比之前去掉
READING = re.compile(r'(?:computer recognition|read together with)[^|"]*: "[^"]*"(?: \(or: [^)]*\))?')


class Messages(unittest.TestCase):
    """真请求：英文的整页消息、整本消息里，除了电脑识别出的读法没有汉字；位置说法是英文的。改坏（拼位置说法时不带语言）就有汉字。"""
    setUp = ts.HttpTest.setUp
    tearDown = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j

    def jl(self, method, path, body, lang):
        """像平板那样带 X-Lang 发请求。"""
        import urllib.request
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method=method)
        req.add_header("X-Access", self.app.code)
        req.add_header("Content-Type", "application/json")
        req.add_header("X-Lang", lang)
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    def message(self, sub):
        return (self.app.data / "submissions" / sub / "message.txt").read_text("utf-8")

    def setup_page(self):
        self.j("POST", "/bridge/hello", {"sid": "A", "label": "proj", "cwd": "E:\\proj"})
        ss = strokes()
        self.assertEqual(self.call("PUT", "/api/page?nb=scratch&i=0", {"v": 1, "strokes": ss, "ai": [], "reads": []})[0], 200)
        ids = {gid: [s["id"] for s in g] for gid, g in pages.group_strokes(ss)}
        groups = [dict(g, inSel=True, ids=ids.get(g["id"], [])) for g in pages.compute_groups(ss)]
        sel = dict(x0=0, y0=0, x1=600, y1=400)
        return dict(ts.send_payload(target="A"), groups=groups, sel=sel, crop=dict(sel, w=600, h=400, scale=1), prev_notes=[],
                    images={"crop": "data:image/jpeg;base64," + screenshot(600, 400)})

    def check(self, msg, lang):
        for p in PHRASES[lang]:
            self.assertIn(p, msg)
        if lang == "en":
            rest = READING.sub("<reading>", msg)
            m = WIDE.search(rest)
            self.assertIsNone(m, rest[max(0, m.start() - 80):m.end() + 80] if m else "")

    def test_page_and_notebook_messages(self):
        body = self.setup_page()
        for lang in ("en", "zh"):
            with self.subTest(lang=lang):
                sent = self.jl("POST", "/api/send", body, lang)
                msg = self.message(sent["id"])
                self.assertTrue(msg.startswith("[ThinkPaper]" if lang == "en" else "【草稿纸】"), msg[:40])
                self.check(msg, lang)
                r = self.jl("POST", "/api/send-all", {"nb": "scratch", "target": "A", "only_new": False}, lang)
                self.check(self.message(r["id"]), lang)
        snap = self.app.save_submission(dict(body), snapshot=True, reader="A")  # 快照：按对话的语言（平板最近报的是中文）
        self.check(snap[1], "zh")
        self.app.bridge.tablet_lang = "en"
        self.check(self.app.save_submission(dict(body), snapshot=True, reader="A")[1], "en")


class UndoWarnings(unittest.TestCase):
    """撤回消息里的说明：keep.py、undo_book 拼的那几句，英文时逐句换成英文；中文原样。"""

    def real_warnings(self):
        """让 keep.Keeper 真的给出说明：清单坏了、清单不见了、清单格式不对、有一条记录不对。"""
        import tempfile
        out = []
        for how in ("junk", "gone", "shape", "bad record"):
            with tempfile.TemporaryDirectory() as tmp:
                k, p = Keeper(Path(tmp) / "keep"), Path(tmp) / "a.md"
                p.write_text("0", "utf-8")
                k.keep(p, "v1")
                p.write_text("1", "utf-8")
                k.keep(p, "v2")
                p.write_text("2", "utf-8")
                folder = Path(k.history(p)[0]["copy"]).parent
                man = folder / keep.MANIFEST
                if how == "junk":
                    man.write_bytes(b"\xff not json")
                elif how == "gone":
                    man.unlink()
                elif how == "shape":
                    man.write_text("[1]", "utf-8")
                else:
                    m = json.loads(man.read_text("utf-8"))
                    m["versions"][0]["file"] = os.path.relpath(p, folder)
                    man.write_text(json.dumps(m), "utf-8")
                out.append(k.undo(p)["warning"])
        return out

    def test_real_and_server_warnings(self):
        made = self.real_warnings()
        self.assertTrue(all(made), made)
        made += ["有 2 版的副本不见了（可能被手动删了），这几条记录去掉了", "另留的有 1 份不见了（可能被手动删了），这几条记录去掉了",
                 "文件已写回，但备份清单没更新（denied）：下次撤回会再写一遍同一版",
                 "电脑上的文件已经撤回了，但平板上的这本无法更新（boom）：点右上角的「更新这本」再试",
                 "平板上这本没换回原文件（boom）", "原文件 E:\\d\\a.md 不在了，平板上这本没换回去"]
        made.append("；".join(made[-3:]))
        u = {"action": "restored", "mode": "edit", "path": "E:\\d\\a.md", "t": "2026-12-14T10:00:00"}
        for w in made:
            with self.subTest(w=w):
                self.assertEqual(server.undo_warning(w, "zh"), w)
                en = server.undo_warning(w, "en")
                self.assertIsNone(WIDE.search(en), en)
                self.assertIsNone(WIDE.search(prompt.build_undo_message(dict(u, warning=en), lang="en")))
        self.assertIsNone(server.undo_warning(None, "en"))
        self.assertEqual(server.undo_warning("别的话；Plain", "en"), "别的话; Plain")  # 对不上的照中文

    def test_tell_undo_uses_the_session_language(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            app = ts.make_app(tmp)
            app.bridge.hello("A", "proj", "E:\\proj", lang="en", default_lang=None)
            out = {"id": "book:a.pdf", "action": "restored", "mode": "edit", "path": "E:\\d\\a.md", "t": "2026-12-14T10:00:00",
                   "warning": "平板上这本没换回原文件（boom）"}
            with mock.patch.object(app, "edits", return_value=[{"eid": "e1", "sid": "A"}]), \
                    mock.patch.object(app.bridge, "alive", return_value=[{"sid": "A"}]), mock.patch.object(app.bridge, "enqueue"):
                sub = app.tell_undo("e1", out)
            msg = (app.data / "submissions" / sub / "message.txt").read_text("utf-8")
            self.assertIn("(The notebook on the tablet was not switched back to the original file (boom))", msg)
            self.assertIsNone(WIDE.search(msg), msg)
            self.assertEqual(out["warning"], "平板上这本没换回原文件（boom）")  # 给平板的那份不动


class NoteLength(unittest.TestCase):
    """短批注：服务按「字」量（server.note_len，拉丁字母算半个），超过 NOTE_MAX 字收成长回答。英文说字母数（字数 × 2）。"""

    def numbers(self, path, pattern):
        return {int(n) for n in re.findall(pattern, Path(path).read_text("utf-8"))}

    def test_tool_text_limit_is_twice_the_chinese_one(self):
        zh = self.numbers(tool_text.SOURCE, r"约 (\d+) 字以内")
        en = self.numbers(tool_text.SOURCE_EN, r"about (\d+) characters or fewer")
        self.assertEqual(zh, {40})
        self.assertEqual(en, {2 * n for n in zh})
        self.assertEqual(Path(tool_text.SOURCE).read_text("utf-8").count("约 40 字以内"),
                         Path(tool_text.SOURCE_EN).read_text("utf-8").count("about 80 characters or fewer"))

    def settle(self, text, lang):
        kept, notes = server.settle_items([{"type": "note", "anchor": "g2", "text": text}], lang)
        return kept[0][1]["type"], notes

    def test_english_limit_matches_where_the_server_folds(self):
        said = min(self.numbers(tool_text.SOURCE_EN, r"about (\d+) characters or fewer"))
        self.assertEqual(self.settle("x" * said, "en"), ("note", []))  # 说的上限照收
        self.assertEqual(self.settle("x" * 2 * server.NOTE_MAX, "en"), ("note", []))
        kind, notes = self.settle("x" * 130, "en")
        self.assertEqual(kind, "write")
        self.assertIn("is about 130 characters, longer than a short note (over 120 characters)", notes[0])
        kind, notes = self.settle("x" * 121, "en")
        self.assertEqual(kind, "write")
        self.assertIn("about 121 characters", notes[0])
        self.assertIsNone(WIDE.search(notes[0]), notes[0])

    def test_chinese_counts_characters_as_before(self):
        self.assertEqual(self.settle("字" * 60, "zh"), ("note", []))
        kind, notes = self.settle("字" * 61, "zh")
        self.assertEqual(kind, "write")
        self.assertTrue(notes[0].startswith("第 1 条 note 约 61 字，比短批注长（超过 60 字），当成长回答放在 g2 旁边"), notes[0])
        kind, notes = self.settle("x" * 130, "zh")  # 中文对话里的英文：照旧按字报
        self.assertIn("约 65 字，比短批注长（超过 60 字）", notes[0])


if __name__ == "__main__":
    unittest.main()
