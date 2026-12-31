"""prompt.py 的英文版（2026-12-13，AI 那一边的话加英文版，帮手 B）。

- 中文逐字节不变：tests/legacy_prompt_865dfa5.py 是阶段 A 之前的 prompt.py 原文（sha256 写死在 LegacyCopy 里），
  拿 test_prompt_rules.prompt_texts() 的输入和随机造的输入，旧原文和新代码（lang="zh"、不传 lang）逐字节比；
  另用 sys.settrace 量过：这些输入走到了 prompt.py 里每个拼话函数的每一行（漏了哪行就报哪行），免得只比了走到的那几支。
- 英文那一套：prompt_en.EN 和 prompt.py 的常量一一对上（同名、同类型、同占位符、dict 同键）；含汉字、经 text() 出去的常量都有英文
  （不译的列在 UNTRANSLATED，写明原因）；用户的内容全是 ASCII 时英文消息里没有汉字和全角标点；规矩里提到的标记和消息里发出的一字不差。

INK_PROP_CASES 改随机输入的个数（缺省 200），INK_PROP_SEED 单独重放一个。
"""
from copy import deepcopy
import dis
import hashlib
import os
from pathlib import Path
import random
import re
import string
import sys
import types
import unittest
from unittest import mock

import prompt
import prompt_en
from tests import legacy_prompt_865dfa5 as legacy
from tests import test_prompt_rules as pr

LEGACY = Path(__file__).with_name("legacy_prompt_865dfa5.py")
LEGACY_SHA256 = "7e486c33ec5b065dac1c3279fe53a59f510fc67ba9a793cfce2f375e33fb5bb6"
LEGACY_BLOB = "d4105c54d7ce9669f3646810cfbbfad8601eba92"  # git rev-parse 865dfa5:inkthink/prompt.py

# 英文里不该有的字：汉字和全角标点（任务书：查 [\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]）
WIDE = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
CJK = re.compile(r"[\u4e00-\u9fff]")

# 服务（server.App.ai_lang）带 lang 调的公开函数（和 tests/test_ai_lang.py 的 LANG_FUNCS 一样）
PUBLIC = ("protocol", "build_message", "build_scan_message", "build_confirm_answer", "build_ask_answer", "build_undo_message",
          "build_redo_message", "edit_go", "edit_offline", "others_line", "item_brief", "size_line", "prev_shown")

# 含汉字、却故意不放进 prompt_en.EN 的常量（名字: 为什么）
UNTRANSLATED = {
    "ZH_NUM": "中文的量词（一、两、三……）：英文直接写数字（count_zh 按 lang 分开），不经 text() 出去",
    "EDIT_MODE": "改文件卡片上的选项原值（服务给的「覆盖」「另存」）→ ink_edit 的 mode，只用来认，不出去；出去的叫法是 EDIT_CHOICE",
}

# 消息开头的标记：中文、英文（CONVENTIONS.md 的表）
MARKERS = {"【草稿纸】": "[ThinkPaper]", "【草稿纸·快照】": "[ThinkPaper: snapshot]", "【草稿纸·整本】": "[ThinkPaper: notebook]",
           "【草稿纸·撤回】": "[ThinkPaper: withdrawn]", "【草稿纸·回答】": "[ThinkPaper: answer]",
           "【草稿纸·确认】": "[ThinkPaper: confirmed]", "【草稿纸·重写】": "[ThinkPaper: rewrite]"}
# 消息开头用、规矩（protocol）里却没点名的标记：中文规矩本来就没提（中文一个字不能动），英文照中文直译也不提（不加中文没有的意思）。
# 这几种消息都是 AI 自己调工具取来的、或回它自己发出的问话，消息里自己写明了是什么。
NOT_IN_RULES = {
    "【草稿纸·快照】": "AI 调 ink_snapshot 取来的，消息第一句就说了",
    "【草稿纸·确认】": "回 AI 自己用 ink_confirm 问的字迹（晚到的）",
    "【草稿纸·回答】": "回 AI 自己用 ink_ask / ink_edit 发的卡片（晚到的）；规矩里没有，ink_edit 等不到时的返回（EDIT_PENDING）里说了",
    "【草稿纸·重写】": "用户在卡片上点「再短点」「展开讲」，消息里写明了怎么回",
}


# -- 随机输入 --------------------------------------------------------------------------------------------------------

ZH_WORDS = ["买两斤苹果", "先看边界条件", "为什么？", "coffee", "x+1", "「引号」里", "这是一句很长很长的话，" * 4, "九点出门", "  ", "a  b"]
ASCII_WORDS = ["buy two apples", "why?", "coffee", "x+1", "f(x) = 2", "a very long sentence, " * 6, "leave at nine", "  ", "a  b"]
ZH_PHRASES = ["在 g1 右边", "接在 g2 后面 + g3", "g1 下面 / 上一行", "圈着 g4"]
ASCII_PHRASES = ["right of g1", "after g2 + g3", "below g1 / next line", "circles g4"]
GAPS = (0, 600, 1400, 2000, 45_000, 70_000, 4_000_000, 90_000_000)
DURS = (300, 3000, 65_000, 3_700_000, 90_000_000)
STATUS = ("已确认", "已更正", "AI 读·未核")  # paragraphs.py 写进段落表的原值：英文时也是这几个（服务给的，不是用户的内容）


class Draw:
    """一个 seed 造一整套输入。ascii_only=True：用户的内容（书名、组里的字、读法、文件名……）全用 ASCII，用来查英文里有没有汉字。
    服务自己定的中文原值（段落表的状态、改文件卡片的选项「覆盖」「另存」）照旧是中文：英文时要由 prompt.py 换成英文。
    post=True：再加上旧原文（legacy_prompt_865dfa5）之后才有的输入（整本消息里眼前那一页 here、截掉的页码 dropped，2026-12-16）；
    这几样用另一个随机数发生器造，别的输入和 post=False 时一样。和旧原文逐字节比的那几项不带它们。"""

    def __init__(self, seed, ascii_only=False, post=False):
        self.r = random.Random(seed)
        self.ascii = ascii_only
        self.words = ASCII_WORDS if ascii_only else ZH_WORDS
        self.post = random.Random(seed + 1_000_003) if post else None

    def coin(self, p=.5):
        return self.r.random() < p

    def w(self):
        return self.r.choice(self.words)

    def path(self):
        return self.r.choice(["E:\\d\\list.docx", "E:\\d\\notes (2).pdf"] if self.ascii else ["E:\\d\\清单.docx", "E:\\d\\book.pdf"])

    def box(self):
        x, y = self.r.randint(0, 900), self.r.randint(-300, 2000)
        return [x, y, x + self.r.choice((5, 40, 300)), y + self.r.choice((5, 30, 200))]

    def ids(self, groups, k=None):
        pool = [g["id"] for g in groups] or ["g1"]
        return self.r.sample(pool, min(len(pool), k if k is not None else self.r.randint(0, len(pool))))

    def readings(self):
        c = self.r.randrange(7)
        if c == 0:
            return None
        if c == 1:
            return [self.w()]
        if c == 2:
            return [self.w(), self.w(), "", 7]
        if c == 3 and not self.ascii:
            return ["趄谮蠡", "天气"]  # 整串生僻字：当乱码
        if c == 4:
            return [" "]
        if c == 5:
            return [self.r.choice(["a(1))", "x"] if self.ascii else ["趄", "趄a(1))", "天趄"]), "x"]
        return [self.w(), self.w()]

    def groups(self, k=None):
        k = self.r.choice((0, 1, 3, 6, 10, 20)) if k is None else k
        t = self.r.randint(0, 5000)
        out = []
        for i in range(1, k + 1):
            t0 = t + self.r.choice(GAPS)
            dur = self.r.choice(DURS)
            n = self.r.randint(1, 15)
            g = {"id": f"g{i}", "t0": t0, "t1": t0 + dur, "n": n, "bbox": self.box()}
            t = t0 + dur
            if self.coin(.2):
                g["tw"] = t0 + dur // 2
            if self.coin(.3):
                g["erased"] = self.r.choice((n, 1, self.r.randint(0, n)))
                if self.coin(.7):
                    g["erasedAt"] = t + 1000
            if self.coin(.5):
                g["red"] = True
                pick = self.r.randrange(8)
                if pick == 0:
                    g["answered"] = True
                elif pick == 1:
                    g["answered"], g["answered_by"] = True, "other"
                elif pick == 2:
                    g["aside"] = True
                elif pick == 3:
                    g["lone_mark"] = True
                if self.coin(.3):
                    g["note_on"] = self.r.choice([self.w(), "x" * 30, "  "])
                if self.coin(.4):
                    g["bare"] = True
                    if self.coin(.2):
                        g["bare_old"] = True
            for key, p in (("inSel", .5), ("revisit", .1)):
                if self.coin(p):
                    g[key] = True
            if self.coin(.2):
                g["on"] = "doc"
            if self.coin(.2):
                g["late"], g["lateAt"] = self.r.randint(1, 3), t + 500
            if self.coin(.3):
                g["lines"] = self.r.choice((0, 1, 2, 3))
            if self.coin(.6):
                g["reco"] = self.readings()
                if self.coin(.7):
                    g["reco_lang"] = self.r.choice(("zh", "en", "zh-only", "en-only", "xx"))
                if self.coin(.1):
                    g["reco_fraction"] = True
            if self.coin(.25) and i > 1:
                g["reco_join"] = self.join(out)
                if self.coin(.3):
                    g["reco_join_more"] = [self.join(out), {}]
            out.append(g)
        if self.coin(.3):
            self.r.shuffle(out)
        return out

    def join(self, before):
        j = {"with": [f"{self.r.choice(before)['id']}" + self.r.choice(("", ":1")), "g99"], "text": self.readings() or [self.w()]}
        if self.coin(.5):
            j["self"] = "g1:2"
        if self.coin(.4):
            j.update(n=self.r.randint(1, 20), bbox=self.box(), fraction=self.coin(.2))
        return j

    def relations(self, groups):
        pool = ASCII_PHRASES if self.ascii else ZH_PHRASES
        return {g["id"]: self.r.choice(pool) for g in groups if self.coin(.6)}

    def role(self):
        c = self.r.randrange(10)
        if c < 5:
            return {"page": self.r.choice(["blank", "zotero", "pdf", "board", "board_other", "xx"])}
        if c == 5:
            return {"page": "board_other", "by": self.w()}
        if c == 6:
            return {"page": "editable", "src": self.path()}
        if c == 7:
            return {"page": self.r.choice(["board_other", "board"]),
                    "fullOrigin": {"q": self.w() if self.coin() else None, "n": 3, "title": self.w(), "page": 2}}
        return None

    def note(self):
        c = self.r.randrange(6)
        if c == 0:
            return self.w()
        if c == 1:
            return 5
        n = {"text": self.w()}
        if self.coin(.7):
            n["n"] = self.r.randint(1, 9)
        if self.coin(.3):
            n["note"] = True
        elif self.coin(.5):
            n["q"] = self.w()
        if self.coin(.3):
            n["open"] = True
        if self.coin(.5):
            n["more"] = [{"q": self.w(), "text": self.w()}, {"redo": self.r.choice(("clear", "brief", "full", "xx")), "text": self.w()},
                         {"text": ""}, "bad"]
        return n

    def answer(self):
        """整本消息里一条之前写回的长回答（by 跟在它自己身上）。"""
        a = self.note()
        if isinstance(a, dict) and self.coin():
            a["by"] = self.by()
        return a

    def by(self):
        return {"other": self.coin(), "more": [self.coin(), self.coin()]} if self.coin(.6) else self.r.choice((None, "x"))

    def cards(self):
        out = []
        for k in range(self.r.randint(0, 3)):
            c = {"n": self.r.randint(1, 9), "img": f"E:\\d\\card-{k}.png"}
            if self.coin(.4):
                c["note"] = True
            if self.coin(.4):
                c["by"] = "Codex" if self.ascii else self.r.choice(["Codex", "另一个对话"])
            out.append(c)
        if self.coin(.2):
            out += [{"n": 1}, "bad"]
        return out

    def verdicts(self):
        out = []
        for k in range(self.r.randint(0, 5)):
            v = {"id": f"s{k + 1}", "kind": self.r.choice(["suggest", "suggest", "label", "node", "link", "group"]),
                 "text": self.w(), "verdict": self.r.choice(["yes", "no"])}
            if self.coin(.6):
                v["on"] = self.r.choice(["doc", "mine", "xx"])
            if self.coin(.3):
                v["near"] = "g2"
            if self.coin(.3):
                v["other"] = True
            if self.coin(.1):
                del v["kind"]
            out.append(v)
        return out

    def owed(self):
        return [{"sub": f"2026111{k}-101010-abcd", "page": self.r.choice([None, 2]), "ids": ["s1", "s3"][: self.r.randint(1, 2)]}
                for k in range(self.r.randint(0, 2))]

    def others(self):
        who = [["Codex", 2], ["Gemini", 1]] if self.ascii else [["Codex", 2], ["另一个对话", 1]]
        who = who[: self.r.randint(1, 2)]
        n = sum(c for _, c in who)
        return {"n": n, "who": who + [["bad"]], "listed": self.r.randint(0, n),
                "bare": [self.w() for _ in range(self.r.choice((0, 1, 9)))] + [""]}

    def paragraphs(self, groups):
        rows = []
        gids = [g["id"] for g in groups][:6] or ["g1", "g2"]
        for gid in gids:
            pid = self.r.choice(["", "P1", "P2"])
            rows.append({"group": gid, "pid": pid, "red": self.coin(), "text": self.w(), "pieces": [self.w(), self.w()],
                         "status": self.r.choice(STATUS[:2]) if pid else STATUS[2], "sep": self.r.choice(["", " "])})
        mode = self.r.randrange(3)
        if mode == 1 and len(rows) >= 2:
            ids = [rows[0]["group"], rows[1]["group"]]
            rows[0]["sentence"] = rows[1]["sentence"] = ids
            if len(rows) >= 3:
                rows[2]["sentence"] = [rows[2]["group"], "g99"]
        elif mode == 2:
            # 合成一行的几组要么都核过、要么都没核过（paragraphs.join_lines 只合这样的）
            pair = len(rows) > 1 and bool(rows[0]["pid"]) == bool(rows[1]["pid"])
            refs = [rows[0]["group"] + ":1"] + ([rows[1]["group"]] if pair else [])
            rows[0]["table_lines"] = [{"refs": refs, "seps": ["", " "]}, {"refs": refs, "seps": ["", ""]}]
            if len(rows) > 1:
                rows[1]["table_lines"] = [{"refs": [rows[1]["group"]], "seps": [""]}]
        return rows

    def plan(self, groups):
        ids = [g["id"] for g in groups] or ["g1"]
        tiles = []
        for k in range(self.r.randint(0, 3)):
            tile = {"file": "window.png" if k == 0 and self.coin(.3) else f"tile-{k}.png",
                    "regions": [f"R{k + 1}", f"R{k + 5}"][: self.r.randint(1, 2)],
                    "clip": self.box(), "scale": self.r.choice((0.5, 1.0, 1.234)), "groups": self.ids(groups),
                    "label_missing": self.ids(groups)}
            if self.coin(.3):
                tile["written"] = self.ids(groups)
            tiles.append(tile)
        plan = {"tiles": tiles, "label_missing": self.ids(groups),
                "links": [{"group": ids[0], "regions": ["R1", "R2"]}][: self.r.randint(0, 1)],
                "overview_only": self.ids(groups),
                "regions": [{"id": "R1", "groups": ids[:2]}, {"id": "R9", "groups": [f"g{n}" for n in range(1, 13)]}]}
        if self.coin(.6):
            plan["overview_marks"] = self.ids(groups)
        if self.post and self.post.random() < .5:
            # W 的定位图（2026-12-16）：读图（ranges 里的）不标号、消息里另有定位图一行；切出来的块叫「… 第 N 块」。
            # 只用 self.post 造，别的输入和 post=False 时一样
            q = self.post
            reads = [t["file"] for t in tiles if t["file"] != "window.png"]
            for t in tiles:
                if t["file"] != "window.png" and q.random() < .4:
                    t["cut"] = {"of": t["file"], "part": q.randint(1, 3), "parts": q.choice([1, 2, 3])}
            x, y = q.randint(0, 900), q.randint(-300, 2000)
            pool = [g["id"] for g in groups] or ["g1"]
            plan["locator"] = {"file": "locator.png", "clip": [x, y, x + q.choice((40, 900)), y + q.choice((30, 700))],
                               "scale": q.choice((0.25, 0.736)), "groups": q.sample(pool, q.randint(0, len(pool))),
                               "label_missing": q.sample(pool, q.randint(0, min(2, len(pool)))),
                               "ranges": q.choice([reads, reads[:1], [], ["gone.png"]])}
        return plan

    def message(self):
        """build_message 的参数。"""
        groups = self.groups()
        snapshot = self.coin(.25)
        meta = {"now": max([g["t1"] for g in groups], default=0) + self.r.choice(GAPS), "groups": groups}
        if self.coin(.2):
            meta["include_process"] = False
        for key, make, p in (("only", lambda: True, .3), ("role", self.role, .8), ("relations", lambda: self.relations(groups), .5),
                             ("label_missing", lambda: self.ids(groups), .4), ("sheet_omitted", lambda: True, .3),
                             ("cards", self.cards, .3), ("paragraphs", lambda: self.paragraphs(groups), .3),
                             ("unread", lambda: self.ids(groups), .3), ("unread_more", lambda: self.r.randint(0, 4), .3),
                             ("read_fixes", lambda: [{"anchor": "g1", "guess": self.w(), "text": self.w()}], .2),
                             ("corrections", lambda: [{"guess": self.w(), "text": self.w()}, {"guess": ""}], .2),
                             ("vocab", lambda: [self.w(), ""], .2), ("others", self.others, .3), ("dots", lambda: 2, .2),
                             ("verdicts", self.verdicts, .3), ("owed", self.owed, .3),
                             ("size", lambda: self.r.choice(["brief", "clear", "full", "xx", 3]), .5)):
            if self.coin(p):
                meta[key] = make()
        if self.coin(.4):
            meta["prev_notes"] = [self.note() for _ in range(self.r.randint(0, 14))]
            meta["prev_by"] = [self.by() for _ in meta["prev_notes"]]
        paths = {"crop": "E:\\d\\crop.jpg"}
        if self.coin(.5):
            paths["sheet"] = "E:\\d\\sheet.png"
        elif self.coin(.5):
            paths["sheets"] = ["E:\\d\\sheet-1.png", "E:\\d\\sheet-2.png"][: self.r.randint(1, 2)]
        if self.coin(.3):
            meta["stitch"] = self.plan(groups)
        elif self.coin(.3):
            meta["window"] = {"file": "window.png", "clip": self.box(), "scale": 0.75, "label_missing": self.ids(groups),
                              "groups": self.ids(groups), "regions": []}
        if self.coin(.3):
            paths["zooms"] = ["E:\\d\\zoom-1.png"]
            meta["zooms"] = [{"file": "zoom-1.png", "label_missing": self.ids(groups)}]
        if self.coin(.3):
            paths["strips"] = [str(Path("scratch") / name) for name in ("strip-1.png", "strip-2.png")]
            meta["label_strips"] = [{"file": "strip-1.png", "groups": self.ids(groups)}, {"file": "gone.png", "groups": ["g1"]}, "bad"]
            meta["label_aside"] = self.ids(groups)
            meta["label_strip_overflow"] = self.ids(groups)
        label = self.w()
        book = self.r.choice(["", self.w(), self.w() * 80])
        src = self.r.choice([None, (self.path(), 3)])
        return (meta, paths, label, book, "S1"), {"snapshot": snapshot, "src": src}

    def scan(self):
        infos = []
        for no in range(1, self.r.randint(0, 3) + 1):
            groups = self.groups()
            p = {"no": no, "image": f"E:\\d\\p{no:03d}.png", "label": self.w(), "scale": self.r.choice((0.3, 0.5, 1.0)), "h": 3000,
                 "groups": groups, "now": max([g["t1"] for g in groups], default=0) + 1000,
                 "first": self.r.choice([True, False, "other", None])}
            if self.coin(.3):
                p["clip"] = self.box()
            if self.coin(.5):
                p["y0"] = self.r.choice((0, 0.2, 120, -80))
            for key, make, prob in (("read_fixes", lambda: [{"anchor": "g2", "guess": self.w(), "text": self.w()}], .2),
                                    ("paragraphs", lambda: self.paragraphs(groups), .3), ("unread", lambda: self.ids(groups), .3),
                                    ("unread_more", lambda: self.r.randint(0, 3), .3), ("label_missing", lambda: self.ids(groups), .3),
                                    ("sheet", lambda: "E:\\d\\sheet.png", .3), ("sheet_omitted", lambda: True, .2),
                                    ("pdf", self.path, .3), ("pdf_page", lambda: 7, .3), ("unplaced", lambda: self.r.randint(1, 3), .3),
                                    ("unplaced_other", lambda: self.r.randint(0, 3), .3), ("role", self.role, .5),
                                    ("relations", lambda: self.relations(groups), .5), ("others", self.others, .3),
                                    ("answers", lambda: [self.answer() for _ in range(3)], .4),
                                    ("formulas", lambda: [{"text": self.w(), "other": self.coin()}], .2), ("dots", lambda: [self.w()], .2),
                                    ("cards", self.cards, .3), ("verdicts", self.verdicts, .3)):
                if self.coin(prob):
                    p[key] = make()
            if self.coin(.3):
                p["window"] = {"file": "window.png", "clip": self.box(), "scale": 0.5, "label_missing": self.ids(groups)}
            infos.append(p)
        kw = {"origin": self.r.choice(["claude", "tablet"]), "only_new": self.coin(), "skipped_old": self.r.choice((0, 2)),
              "truncated": self.r.choice((0, 4)), "owed": self.owed(), "size": self.r.choice([None, "brief", "full", "clear"]),
              "memory": self.r.choice([None, {"corrections": [{"guess": self.w(), "text": self.w()}], "vocab": [self.w()]}])}
        if self.post:
            for p in infos:
                if self.post.random() < .4:
                    p["here"] = True
            kw["dropped"] = self.post.choice([None, [], [40], [2, 3], [3, 40, 41, 42, 45]])
        return (self.w(), infos, "S9"), kw

    def confirm(self):
        qs, ans = [], []
        for k in range(self.r.randint(1, 3)):
            guess = self.r.choice(["", self.w()])
            qs.append({"anchor": self.r.choice([f"g{k + 1}", None]), "question": self.w(), "guess": guess})
            c = self.r.randrange(3)
            ans.append({"skip": True} if c == 0 else {"text": guess or self.w()} if c == 1 else {"text": self.w()})
        return ({"where": self.w(), "questions": qs}, ans), {"late": self.coin()}

    def ask(self):
        c = {"question": self.w()}
        if self.coin(.5):
            c["edit"] = {"path": self.path()}
            answer = self.r.choice([{"choice": "覆盖"}, {"choice": "另存"}, {"choice": "Overwrite"}, {"choice": self.w()},
                                    {"ignored": True}, {}])
        else:
            answer = self.r.choice([{"choice": self.w()}, {"image": "E:\\d\\answer.png"}, {"ignored": True}, {}])
        return (c, answer), {"late": self.coin()}

    def undo(self):
        u = {"action": self.r.choice(["switched", "restored"]), "mode": self.r.choice(["savepdf", "overwrite", "saveas"]),
             "path": self.path(), "saved_as": self.path()}
        for key, make in (("t", lambda: "2026-11-14T10:00:00"), ("aside", self.path), ("warning", self.w)):
            if self.coin(.4):
                u[key] = make()
        return (u,), {}

    def redo(self):
        r = {"want": self.r.choice(list(prompt.REDO_WANT)), "label": self.w(), "text": self.w()}
        for key, make in (("n", lambda: self.r.randint(1, 9)), ("note", lambda: True), ("by", self.w), ("q", self.w),
                          ("tiers", lambda: {"clear": self.w(), "brief": self.w(), "xx": "y"}),
                          ("more", lambda: [{"q": self.w(), "text": self.w()}, {"text": self.w()}, {"text": "z", "redo": "brief"},
                                            {"text": ""}])):
            if self.coin(.5):
                r[key] = make()
        return (r, "S7"), {}

    def edit(self):
        mode = self.r.choice(["overwrite", "saveas"])
        return (mode, self.path(), self.path(), self.r.choice([None, self.w()])), {"local": self.coin(.3)}

    def item(self):
        t = self.r.choice(list(prompt.KIND_ZH) + ["write", "write", "zzz", None])
        it = {"type": t}
        if self.coin(.5):
            it["n"] = self.r.randint(1, 9)
        if self.coin(.6):
            it["text"] = self.w()
        if t in ("note", "question") and self.coin():
            it["dot"] = {"at": [1, 2]}
        if self.coin(.6):
            it["on"] = self.r.choice([["s1", "s2", "s3", "s4", "s5"], "s1", None, [["x"], "s2"], 7])
            it["on2"] = ["s2", {"a": 1}]
        sid2g = self.r.choice([None, {"s1": "g1", "s2": "g2", "s3": "g3", "s4": "g4", "s5": "g5"}])
        return (it, sid2g), {}

    def calls(self):
        """这个 seed 的每一个调用：[(函数名, 位置参数, 关键字参数)]。"""
        out = [("protocol", (), {}), ("build_message",) + self.message(), ("build_message",) + self.message(),
               ("build_scan_message",) + self.scan(), ("build_confirm_answer",) + self.confirm(),
               ("build_ask_answer",) + self.ask(), ("build_undo_message",) + self.undo(), ("build_redo_message",) + self.redo(),
               ("edit_go",) + self.edit(), ("edit_offline", (self.path(),), {}), ("others_line", (self.others(),), {}),
               ("item_brief",) + self.item(), ("size_line", (self.r.choice(["brief", "clear", "full", "xx", 3, None]),), {}),
               ("prev_shown", ([self.note() for _ in range(self.r.randint(0, 15))],), {})]
        # 服务、tools/realpage.py 直接调的几个（位置参数，不带 lang）
        groups = self.groups()
        out += [("build_timeline", (groups, max([g["t1"] for g in groups], default=0) + 5000, self.coin(.8)),
                 {"star": self.r.choice([None, "上次之后新写的"]), "relations": self.r.choice([None, self.relations(groups)])}),
                ("paragraph_table", (self.paragraphs(groups),), {}), ("fmt_prev", (self.note(), self.by()), {}),
                ("fmt_reco", (self.r.choice(groups) if groups else {"reco": ["x"]}, {g["id"]: g for g in groups}), {}),
                ("_relation_lines", ([(groups, self.relations(groups))], self.coin()), {})]
        return out


def call(mod, name, args, kw, **extra):
    return getattr(mod, name)(*deepcopy(args), **deepcopy(kw), **extra)


def label_strip_call():
    """两张对号条里有一张实际提供：贴印刷字、溢出和失效文件分别处理。"""
    meta = pr.meta(
        label_strips=[{"file": "strip.png", "groups": ["g1"]},
                      {"file": "stale.png", "groups": ["g2"]}],
        label_aside=["g1"], label_strip_overflow=["g2"], label_missing=["g1", "g2"],
    )
    paths = {**pr.PATHS, "strips": [str(Path("scratch") / "strip.png")]}
    return "build_message", (meta, paths, "Page 1", "", "S1"), {}


def seeds(start):
    replay = os.environ.get("INK_PROP_SEED")
    if replay is not None:
        return [int(replay)]
    return list(range(start, start + int(os.environ.get("INK_PROP_CASES", "200"))))


# -- 覆盖：拼话的函数每一行都走到过 ----------------------------------------------------------------------------------

def code_lines(code):
    """一个函数（连同里面的 lambda、生成式、内层函数）能执行的行（不算 def 那一行）。"""
    lines = {ln for _, ln in dis.findlinestarts(code) if ln is not None and ln > code.co_firstlineno}
    for c in code.co_consts:
        if isinstance(c, types.CodeType):
            lines |= code_lines(c) | ({c.co_firstlineno} if c.co_name == "<lambda>" else set())
    return lines


def module_lines(mod):
    out = {}
    for name, f in vars(mod).items():
        if isinstance(f, types.FunctionType) and f.__module__ == mod.__name__:
            out[name] = code_lines(f.__code__)
    return out


class Tracer:
    def __init__(self, filename):
        self.file, self.hit = filename, set()

    def __call__(self, frame, event, arg):
        if frame.f_code.co_filename != self.file:
            return None
        if event == "line":
            self.hit.add(frame.f_lineno)
        return self

    def __enter__(self):
        self.old = sys.gettrace()
        sys.settrace(self)
        return self

    def __exit__(self, *exc):
        sys.settrace(self.old)


# 没走到也行的函数（名字: 为什么）
COVERAGE_SKIP = {
    "rare_han": "只在认乱码时用，和语言无关",
    "reading_key": "服务比对读法用（server.py 的确认卡片候选），不拼话、和语言无关",
}


class LegacyCopy(unittest.TestCase):
    def test_legacy_copy_is_verbatim(self):
        lines = LEGACY.read_bytes().splitlines(keepends=True)
        n = 0
        while lines[n].startswith(b"#"):
            n += 1
        self.assertGreater(n, 0)
        body = b"".join(lines[n:])
        self.assertEqual(hashlib.sha256(body).hexdigest(), LEGACY_SHA256)
        self.assertEqual(hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest(), LEGACY_BLOB)


class ChineseUnchanged(unittest.TestCase):
    """lang="zh"（和不传 lang）拼出来的，和阶段 A 之前的 prompt.py 逐字节一样。"""

    def test_prompt_texts_inputs(self):
        with mock.patch.object(pr, "prompt", legacy):
            old = pr.prompt_texts()
        new = pr.prompt_texts()
        wrap = {n: (lambda f: lambda *a, **k: f(*a, **dict(k, lang="zh")))(getattr(prompt, n)) for n in PUBLIC}
        with mock.patch.multiple(prompt, **wrap):
            zh = pr.prompt_texts()
        for k, v in old.items():
            with self.subTest(k=k):
                self.assertEqual(new[k].encode("utf-8"), v.encode("utf-8"))
                self.assertEqual(zh[k].encode("utf-8"), v.encode("utf-8"))
        extra = set(new) - set(old)
        self.assertTrue(all(k.startswith("prompt.") for k in extra), extra)  # 多出来的只是新挪出来的常量

    def test_old_constants_unchanged(self):
        for name, v in vars(legacy).items():
            if name.startswith("__") or isinstance(v, (types.FunctionType, types.ModuleType, type)):
                continue
            with self.subTest(name=name):
                self.assertEqual(getattr(prompt, name), v)
                if isinstance(v, (str, dict, tuple)) and CJK.search(repr(v)) and name not in UNTRANSLATED:
                    self.assertEqual(prompt.text(name, "zh"), v)

    def old_call(self, name, args, kw):
        """旧代码拼一遍。只放过用户 2026-12-17 定的一处（〔2026-12-17-1〕）：没核过的读法（没有 P 号的行）不写进段落表，
        所以旧代码那边也只喂核过的行；表头换成去掉讲「未核」那半句的（这半句单独对，见 test_table_head）。别的一个字不放过。"""
        checked = lambda rows: [r for r in rows if r["pid"]]  # noqa: E731
        args = deepcopy(args)
        if name == "paragraph_table":
            if not checked(args[0]):
                return ""  # 一行也不剩：整张表连标题不出
            args = (checked(args[0]), *args[1:])
        for a in args:
            for m in [a] if isinstance(a, dict) else a if isinstance(a, list) else []:
                if isinstance(m, dict) and isinstance(m.get("paragraphs"), list):
                    m["paragraphs"] = checked(m["paragraphs"])
        old = call(legacy, name, args, kw)
        return old.replace(prompt.PARA_NOTE, prompt.PARA_NOTE_CHECKED) if isinstance(old, str) else old

    def test_table_head(self):
        """新表头 = 旧表头去掉讲「AI 读·未核」的那半句，中英文都是。"""
        for lang, half, left in (("zh", "；标「AI 读·未核」的是以前 AI 交的读法，用户没核过，照图重读。", "。"),
                                 ("en", '; rows marked "AI read, unchecked" are readings an AI sent before that the user has not checked: '
                                        "read them again from the image.", ".")):
            old = prompt.text("PARA_NOTE", lang)
            self.assertEqual(old.count(half), 1)
            self.assertEqual(prompt.text("PARA_NOTE_CHECKED", lang), old.replace(half, left))

    def test_random_inputs(self):
        for seed in seeds(610000):
            for name, args, kw in Draw(seed).calls():
                old = self.old_call(name, args, kw)
                new = call(prompt, name, args, kw)
                self.assertEqual(new, old, f"seed={seed} {name}")
                if name in PUBLIC:
                    self.assertEqual(call(prompt, name, args, kw, lang="zh"), old, f"seed={seed} {name} lang=zh")
                    self.assertEqual(call(prompt, name, args, kw, lang="fr"), old, f"seed={seed} {name} lang=fr")

    def test_label_strip_uses_only_present_files(self):
        name, args, kw = label_strip_call()
        old = call(legacy, name, args, kw)
        self.assertEqual(call(prompt, name, args, kw), old)
        self.assertEqual(call(prompt, name, args, kw, lang="zh"), old)
        self.assertEqual(call(prompt, name, args, kw, lang="fr"), old)
        for lang in ("zh", "en"):
            with self.subTest(lang=lang):
                msg = call(prompt, name, args, kw, lang=lang)
                line, = [line for line in msg.splitlines() if args[1]["strips"][0] in line]
                self.assertIn("g1", line)
                self.assertNotIn("g2", line)
                self.assertIn(prompt.text("STRIPS_ASIDE", lang), line)
                self.assertIn(prompt.text("STRIPS_OVERFLOW", lang), line)

    def test_every_line_was_reached(self):
        """上面那些输入（中文、英文各一遍）走到了 prompt.py 每个函数的每一行：没走到的那几支就没比过。"""
        if "INK_PROP_SEED" in os.environ or int(os.environ.get("INK_PROP_CASES", "200")) < 200:
            self.skipTest("随机输入太少，不量覆盖")
        with Tracer(prompt.__file__) as t:
            pr.prompt_texts()
            name, args, kw = label_strip_call()
            for lang in ("zh", "en"):
                call(prompt, name, args, kw, lang=lang)
            for seed in seeds(610000):
                for name, args, kw in Draw(seed, post=True).calls():
                    call(prompt, name, args, kw)
                for name, args, kw in Draw(seed, ascii_only=True, post=True).calls():
                    call(prompt, name, args, kw, **({"lang": "en"} if name in PUBLIC else {}))
        missed = {name: sorted(lines - t.hit) for name, lines in module_lines(prompt).items()
                  if name not in COVERAGE_SKIP and lines - t.hit}
        self.assertEqual(missed, {})


class EnglishTable(unittest.TestCase):
    def fields(self, s):
        return sorted(f for _, f, _, _ in string.Formatter().parse(s) if f is not None)

    def test_same_names_types_placeholders(self):
        for name, en in prompt_en.EN.items():
            with self.subTest(name=name):
                self.assertTrue(hasattr(prompt, name), name)
                zh = getattr(prompt, name)
                self.assertIs(type(en), type(zh))
                if isinstance(zh, str):
                    self.assertEqual(self.fields(en), self.fields(zh))
                elif isinstance(zh, dict):
                    self.assertEqual(set(en), set(zh))
                    for k, v in zh.items():
                        self.assertIs(type(en[k]), type(v), k)
                        if isinstance(v, str):
                            self.assertEqual(self.fields(en[k]), self.fields(v), k)
                        elif isinstance(v, tuple):
                            self.assertEqual(len(en[k]), len(v), k)
                            for a, b in zip(en[k], v):
                                self.assertEqual(self.fields(a), self.fields(b), k)
                elif isinstance(zh, tuple):
                    self.assertEqual(len(en), len(zh))

    def test_every_chinese_constant_has_english(self):
        for name, v in vars(prompt).items():
            if name.startswith("_") or name == "EN" or not isinstance(v, (str, dict, tuple)) or not WIDE.search(repr(v)) or name in UNTRANSLATED:
                continue
            with self.subTest(name=name):
                self.assertIn(name, prompt_en.EN)
        for name in UNTRANSLATED:
            self.assertTrue(hasattr(prompt, name), name)
            self.assertNotIn(name, prompt_en.EN)

    def test_english_has_no_chinese(self):
        """英文的值里没有汉字、全角标点（dict 的键可以是中文：PARA_STATUS、EDIT_CHOICE 的键是服务给的中文原值）。"""
        def values(v):
            if isinstance(v, dict):
                return [s for x in v.values() for s in values(x)]
            if isinstance(v, tuple):
                return [s for x in v for s in values(x)]
            return [v]
        for name, en in prompt_en.EN.items():
            with self.subTest(name=name):
                for s in values(en):
                    self.assertIsNone(WIDE.search(s), s[:200])


class EnglishMessages(unittest.TestCase):
    """用户的内容全是 ASCII 时，lang="en" 拼出来的每种消息里没有汉字、全角标点。"""

    def check(self, where, s):
        m = WIDE.search(s)
        self.assertIsNone(m, f"{where}: …{s[max(0, m.start() - 60):m.end() + 60] if m else ''}…")

    def test_random_inputs(self):
        for seed in seeds(620000):
            for name, args, kw in Draw(seed, ascii_only=True, post=True).calls():
                if name not in PUBLIC:
                    continue
                out = call(prompt, name, args, kw, lang="en")
                self.check(f"seed={seed} {name}", out if isinstance(out, str) else repr(out))

    def test_prompt_texts_inputs_in_english(self):
        """test_prompt_rules.prompt_texts() 那些输入的 ASCII 版。"""
        groups = [dict(g) for g in pr.GROUPS]
        for g in groups:
            if "reco" in g:
                g["reco"] = ["buy two apples", "buy two pears"] if g["id"] == "g2" else ["coffee"]
                g["ocr"] = g["reco"][0]
        verdicts = [dict(v, text="drop this", near="g5" if v.get("near") else None) for v in pr.VERDICTS]
        prev = ["take an umbrella", {"n": 1, "q": "when?", "text": "at eight.", "more": [{"q": "too early", "text": "at nine then."}]},
                {"n": 2, "note": True, "text": "buy tickets early"}]
        texts = {"protocol": prompt.protocol(lang="en")}
        for role in ({"page": "blank"}, {"page": "zotero"}, {"page": "pdf"}, {"page": "board"}, {"page": "board_other", "by": "paper"},
                     {"page": "editable", "src": "E:\\docs\\plan.docx"}):
            texts[f"message({role['page']})"] = prompt.build_message(
                pr.meta(groups=groups, role=role, prev_notes=prev, dots=1, cards=pr.CARDS, verdicts=verdicts, owed=pr.OWED,
                        corrections=[{"guess": "pear", "text": "apple"}], vocab=["market", "ticket"]),
                pr.PATHS, "Scratch notebook p. 1", "Go to the market." * 3, "S1", src=("E:\\d\\book.pdf", 3), lang="en")
        texts["snapshot"] = prompt.build_message(pr.meta(groups=groups), pr.PATHS, "Scratch p. 2", "", "S2", snapshot=True, lang="en")
        texts["no process"] = prompt.build_message(pr.meta(groups=groups, include_process=False), pr.PATHS, "x", "", "S3", lang="en")
        texts["redo"] = prompt.build_redo_message({"n": 3, "want": "full", "q": "why?", "text": "because.", "label": "p. 1"}, "S", lang="en")
        for k, v in texts.items():
            self.check(k, v)
        for name in ("REPLY_LONG_NOTE", "REPLY_END_ANCHOR", "REPLY_NUMBER_DROPPED", "REPLY_REJECTED", "REPLY_BAD_RESULT",
                     "REPLY_MISSING_READS", "EDIT_PENDING", "EDIT_WITHDRAWN", "EDIT_IGNORED", "IMPORT_REMIND", "ASK_IGNORED",
                     "MISSING_TEXT", "REDO_WANT", "OTHERS_TAG", "SIZE_LINE"):
            self.check(name, repr(prompt.text(name, "en")))

    def test_english_protocol_is_written_for_the_system_prompt(self):
        p = prompt.protocol(lang="en")
        self.assertTrue(p.startswith("## "))
        self.assertIn("the user", p)
        self.assertNotIn("用户", p)
        self.assertEqual(p.count("\n- "), prompt.protocol().count("\n- "))  # 条数和中文一样


class Markers(unittest.TestCase):
    """规矩里引到的标记和消息里真发出的一字不差（中英两套）。"""

    def heads(self, lang):
        """每种消息开头的标记。"""
        sent = set()
        for seed in seeds(630000):
            for name, args, kw in Draw(seed, ascii_only=lang == "en").calls():
                if name in PUBLIC:
                    out = call(prompt, name, args, kw, lang=lang)
                    if isinstance(out, str):
                        m = re.match(r"【草稿纸[^】]*】|\[ThinkPaper[^\]]*\]", out)
                        if m:
                            sent.add(m.group(0))
        return sent

    def rules_mention(self, lang):
        p = prompt.protocol(lang=lang) + prompt.text("EDIT_PENDING", lang)
        return set(re.findall(r"【草稿纸[^】]*】" if lang == "zh" else r"\[ThinkPaper[^\]]*\]", p))

    def test_markers(self):
        for lang in ("zh", "en"):
            with self.subTest(lang=lang):
                sent, said = self.heads(lang), self.rules_mention(lang)
                name = (lambda k: k) if lang == "zh" else MARKERS.get
                self.assertEqual(sent, {name(k) for k in MARKERS})  # 七种消息开头都真的发出过，都在表里
                self.assertLessEqual(said, sent)  # 规矩（和 EDIT_PENDING）里提到的每个标记都真的发出
                self.assertEqual(sent - said, {name(k) for k in NOT_IN_RULES} - said)  # 发出了却没提到的只有 NOT_IN_RULES 那几个

    def test_each_language_uses_its_own_markers(self):
        for lang, bad in (("en", "【"), ("zh", "[ThinkPaper")):
            for seed in seeds(640000)[:20]:
                for name, args, kw in Draw(seed, ascii_only=True).calls():
                    if name in PUBLIC:
                        out = call(prompt, name, args, kw, lang=lang)
                        self.assertNotIn(bad, out if isinstance(out, str) else repr(out), f"{lang} {name} seed={seed}")



# 规矩、提示里用引号点名的一段（或一个标签），和消息里真写出来的那段：(中文, 英文, 点名它的常量, 写出它的常量)。
# 写出它的常量是 dict 时写成「名字.键」，指定哪一条要带着它（只写名字就会被别的键蒙混过去）。
# 英文那几句也是给带队对照工具说明（tool_text.en.ts）用的：工具说明里引到的「圈号 n 的卡片」「分 N 行」写成这里的英文。
QUOTED = [
    ("这次要的长短", "Length this time", ["TWO_LAYERS"], ["SIZE_LINE.brief", "SIZE_LINE.full"]),
    ("还没有读法的组", "Groups without a reading yet", ["WRITE_HINT"], ["UNREAD"]),
    ("修改建议的决定", "Decisions on suggestions", ["OWED_TAIL", "REPLY_BAD_RESULT"], ["VERDICT_HEAD"]),
    ("卡片上的红字", "Red writing on cards", ["CARD_HINT"], ["MSG_CARDS"]),
    ("回答过", "answered", ["COLORS", "MSG_LASSO"], ["RED_LABEL.answered", "RED_LABEL.answered_other"]),
    ("摊在纸上", "placed on the page", ["OPEN_HINT"], ["OPEN_TAG"]),
    ("改文件", "Editing files", ["TWO_LAYERS", "FACT_EDITABLE"], ["FILE_HINT"]),
    ("电脑识别", "computer recognition", ["RECO_HINT"], ["RECO"]),
    ("只按中文认", "read as Chinese only", ["RECO_ONLY"], ["RECO_LANG.zh-only"]),
    ("只按英文认", "read as English only", ["RECO_ONLY"], ["RECO_LANG.en-only"]),
    ("AI 读·未核", "AI read, unchecked", ["PARA_NOTE"], ["PARA_STATUS.AI 读·未核"]),
    ("这一页", "This page", ["MSG_ZOOM"], ["MSG_IMG_PAGE"]),
    ("两层", "Two layers", ["VOICE_HINT"], ["TWO_LAYERS"]),
    ("圈号 {n} 的卡片", "card at numbered badge {n}", [], ["CARD_NOTE", "CARD_NOTE_BY", "CARD", "CARD_BY", "CARD_IMG"]),
    ("分 {n} 行", "split into {n} lines", [], ["ROWS"]),
]


class QuotedLabels(unittest.TestCase):
    """规矩里用引号点名的那段话，消息里真的那样写出来（中英两套）。"""

    def flat(self, v):
        if isinstance(v, dict):
            return " ".join(self.flat(x) for x in v.values())
        if isinstance(v, tuple):
            return " ".join(self.flat(x) for x in v)
        return v

    def value(self, name, lang):
        name, _, key = name.partition(".")
        v = prompt.text(name, lang)
        return v[key] if key else v

    def test_cited_and_emitted_match(self):
        for zh, en, cited, emitted in QUOTED:
            for lang, word in (("zh", zh), ("en", en)):
                with self.subTest(word=word):
                    for name in cited + emitted:
                        v = self.value(name, lang)
                        if name in emitted:
                            self.assertNotIsInstance(v, dict, f"{name}：dict 要写明键")
                        self.assertIn(word.lower(), self.flat(v).lower(), name)

if __name__ == "__main__":
    unittest.main()
