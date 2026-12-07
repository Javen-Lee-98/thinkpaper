"""逐步验证跟答的来源、交稿版面和原始笔迹；INK_PROP_SEED 可单独重放一页。"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import random
import unittest
from unittest.mock import Mock

from tests import legacy_red_runs_a78fa83 as a78
from tests.proptools import integers, property_test
from tests.test_line_reads import two_lines
from tests.test_red_runs import (G, S, T, T0, direct_groups, dot, entry, move, note_on,
                                 packed, pages, red_runs, relations, snapshot, word)


def draw_page(rng):
    ys = [100 + 45*i for i in range(rng.randint(1, 3))]
    if len(ys) >= 2 and rng.randrange(2):
        ss = [dict(s, c="r") for s in two_lines()]
    else:
        ss = [word("a", 0, 100, 100), word("aa", .3, 110, 100), word("aaa", .6, 120, 100)]
    sec = 2
    for i in range(rng.randint(2, 5)):
        sec += rng.choice((4, 12, 20, 41))
        x, y = rng.choice((60, 100, 150, 180)), rng.choice(ys)
        if rng.randrange(6) == 0:
            ss.append(T.stroke(f"bar{i}", T0+sec*S, x, y, True, 20))
        else:
            ss.extend([word(f"q{i}", sec, x, y), word(f"qq{i}", sec+.3, x+6, y)])
        if rng.randrange(3) == 0:
            ss.append(word(f"black{i}", sec+1, x+30, y, False))
    ss.append(word("far", sec+2, 530, 500, False))
    old = dot("undone", sec+5, 110, 110)
    old["erasedAt"] = T0 + 190*S
    return ss + [old]


class Submission:
    """交稿时保留笔迹的独立深拷贝。核行和核点只看这份纸。"""
    def __init__(self, ss, scan, old):
        self.meta = snapshot(ss, scan, old=old)
        self.scan, self.old = scan, old
        self.strokes = deepcopy(ss)
        self.groups = packed(self.strokes)
        if scan:
            self.visible = dict(pages.group_strokes(self.strokes))
            self.sent = {s["id"] for cluster in self.visible.values() for s in cluster}
        else:
            self.visible = pages.sent_groups(self.groups, dict(strokes=self.strokes))
            self.sent = {sid for g in self.groups for sid in g["ids"]}
        self.layout = relations.page_layout(self.groups, self.visible)
        self.rows = self.layout["rows"]

    def reply(self, rng, req):
        red = [g["id"] for g in self.groups if g["red"] and self.visible.get(g["id"])]
        gid = rng.choice(red)
        ids = [s["id"] for s in self.visible[gid]]
        rows = [row for row in self.rows if row["gid"] == gid]
        if len(rows) > 1 and rng.randrange(2):
            ids = [s["id"] for s in rng.choice(rows)["strokes"]]
        elif len(ids) > 1 and rng.randrange(4) == 0:
            ids = ids[:1]
        if len(ids) > 1 and rng.randrange(3) == 0:
            return [note_on(ids[:1], req), note_on(ids[1:], req)]
        return [note_on(ids, req)]


def edit(rng, ss, notes, step):
    groups = packed(ss)
    by_id = {s["id"]: s for s in ss}
    red = [[by_id[x] for x in g["ids"] if not by_id[x].get("erasedAt")] for g in groups if g["red"]]
    red = [group for group in red if group]
    target = rng.choice(red)
    sec = 220 + step*10
    kind = rng.choice(("add", "erase", "undo", "small", "large", "other row", "third", "black", "erase black", "reply"))
    if kind == "add":
        x, y = target[0]["pts"][0][:2]
        ss.append(dot(f"dot{step}", sec, x+5, y+5))
    elif kind == "erase":
        rng.choice(target)["erasedAt"] = T0 + sec*S
    elif kind == "undo":
        by_id["undone"].pop("erasedAt", None)
    elif kind in ("small", "large", "other row", "third"):
        if kind == "third":
            # 两组红字和它们的笔都不动。
            target = [by_id["far"]]
        dy = rng.choice(red)[0]["pts"][0][1] - target[0]["pts"][0][1] if kind == "other row" else 0
        dx = {"small": 1, "large": 50, "third": 80, "other row": 0}[kind]
        for s in target:
            move(s, dx=dx, dy=dy)
    elif kind == "black":
        other = rng.choice(red)
        x, y = target[0]["pts"][0][:2]
        ox, oy = other[0]["pts"][0][:2]
        ss.append(word(f"insert{step}", sec, (x+ox)/2, (y+oy)/2, False))
    elif kind == "erase black":
        rng.choice([s for s in ss if s.get("c") != "r"])["erasedAt"] = T0 + sec*S
    else:
        note = rng.choice(notes)
        source = next((g for g in red if any(s["id"] in note["on"] for s in g)), target)
        notes.append(note_on([s["id"] for s in source], note["req"], t=sec))
    return kind


def historical(groups, page, sent):
    # 老规矩用 a78fa83 的原文（tests/legacy_red_runs_a78fa83.py），不用新代码里留着的 _legacy_answered：
    # 改坏新代码的老规矩时，对照不跟着坏（2026-12-03 审查第 4 条）。返回值和对 groups 的改动都照原文。
    return a78.extend_answered(groups, page, sent)


LEGACY = Path(__file__).with_name("legacy_red_runs_a78fa83.py")
LEGACY_SHA256 = "840c3b1691ad6b1d79e9de88a2ccfef92485ccb6ea43932334e027aff51d8260"  # git show a78fa83:inkthink/red_runs.py


class LegacyCopy(unittest.TestCase):
    def test_legacy_copy_is_verbatim(self):
        lines = LEGACY.read_bytes().splitlines(keepends=True)
        n = 0
        while lines[n].startswith(b"#"):
            n += 1
        self.assertGreater(n, 0)
        body = b"".join(lines[n:])
        self.assertEqual(hashlib.sha256(body).hexdigest(), LEGACY_SHA256)
        # 同一份原文的 git blob 号（git rev-parse a78fa83:inkthink/red_runs.py）
        self.assertEqual(hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest(),
                         "fb0493f3ab24d232872dbbf03fa4e1673a94ba20")


class AnsweredEdits(unittest.TestCase):
    def test_evidence_after_each_edit(self):
        self.hit = set()
        self.check_sequence()
        if "INK_PROP_SEED" not in os.environ and int(os.environ.get("INK_PROP_CASES", "200")) >= 200:
            self.assertEqual(self.hit, {"单页", "整本"}, "样本必须实际触发两类新记录的跟答")

    @property_test(74000, integers((0, 2**31-1)))
    def check_sequence(self, case):
        rng = random.Random(case)
        if case % 13 == 0:
            # 一组字跨两行，两个回答各在一行；平移下面的来源，使当前分组改变。
            ss = [dict(s, c="r") for s in two_lines()]
            ss += [word("upper", 4, rng.randint(238, 246), 100),
                   word("lower", 4.3, rng.randint(56, 64), 150)]
            for s in ss:
                move(s, dy=case % 31)
            records = {"r": Submission(ss, bool(rng.randrange(2)), False)}
            notes = [note_on(["upper"], "r"), note_on(["lower"], "r")]
            self.check_step(ss, notes, records, (0, "分别回应两组"))
            move(ss[-1], dx=rng.randint(137, 143))
            self.check_step(ss, notes, records, (1, "平移下行来源并组"))
            return
        ss = draw_page(rng)
        first = Submission(ss, bool(rng.randrange(2)), False)
        records = {"r": first}
        notes = first.reply(rng, "r")
        second_at = rng.choice((None, 0, 1))
        for step in range(rng.randint(2, 4)):
            if step == second_at:
                second = Submission(ss, bool(rng.randrange(2)), bool(rng.randrange(2)))
                records["r2"] = second
                notes.extend(second.reply(rng, "r2"))
            kind = edit(rng, ss, notes, step)
            self.check_step(ss, notes, records, (step, kind))

    def check_step(self, ss, notes, records, where):
        page = dict(strokes=ss, ai=notes)
        groups = direct_groups(ss, notes)
        metas = {req: rec.meta for req, rec in records.items()}
        app = Mock(load_submission=metas.__getitem__, load_page=lambda nb, i: json.dumps(page))
        sent = G.server.App.sent_strokes(app, "key")
        stats = {}
        actual = deepcopy(groups)
        hits = red_runs.extend_answered(actual, page, sent, G.server.App.sent_evidence(app, "key"), stats)

        old = deepcopy(groups)
        baseline = historical(old, page, lambda req: records[req].sent)
        self.assertLessEqual(set(hits), set(baseline), where)
        by_id = {s["id"]: s for s in ss if s.get("pts") and not s.get("erasedAt")}
        original = {g["id"]: g for g in groups}
        self.assertEqual(set(stats.get("via", {})), set(hits), where)
        for gid in hits:
            source, req = stats["via"][gid]
            saved = records[req]
            isolated = deepcopy(groups)
            for g in isolated:
                if g["id"] != source:
                    g.pop("answered", None)
            allowed = historical(isolated, page, lambda r: saved.sent if r == req else None)
            self.assertIn(gid, allowed, (where, source, req, "①"))
            if saved.old:
                self.assertIn(gid, stats["time"])
                continue
            self.hit.add("整本" if saved.scan else "单页")

            mine = {sid: [p[:2] for p in by_id[sid]["pts"]] for sid in original[gid]["ids"] if sid in by_id}
            matches = [k for k, ss0 in saved.visible.items() if {s["id"] for s in ss0} == set(mine)]
            self.assertEqual(len(matches), 1, (where, req, "③ 笔号"))
            old_gid = matches[0]
            self.assertEqual(mine, {s["id"]: [p[:2] for p in s["pts"]] for s in saved.visible[old_gid]},
                             (where, req, "③ 点"))
            anchors = {sid for n in notes if n["req"] == req and not n.get("dismissed")
                       for key in ("on", "on2") for sid in n.get(key, [])}
            anchors.intersection_update(original[source]["ids"], by_id)
            owners = {k for k, ss0 in saved.visible.items() if any(s["id"] in anchors for s in ss0)
                      and any(g["id"] == k and g["red"] for g in saved.groups)}
            self.assertTrue(owners, (where, req, "交稿时的来源"))
            def place(row):
                line = row["line"]
                return saved.layout["lines"][line]["block"] if red_runs.SCOPE == "para" else line

            needed = {place(row) for row in saved.rows if row["gid"] == old_gid}
            reasons = set()
            for owner in owners:
                rows = [row for row in saved.rows if row["gid"] == owner]
                if not needed or not rows:
                    if red_runs.MARKS == "old":
                        reasons.add("mark")
                else:
                    pointed = {place(row) for row in rows if any(s["id"] in anchors for s in row["strokes"])}
                    if needed <= pointed:
                        reasons.add("line")
            self.assertTrue(reasons, (where, req, gid, source, "② 没有一个原来源组单独满足"))
            self.assertTrue(any(gid in stats.get(reason, ()) for reason in reasons), (where, req, reasons))

        for req, meta in metas.items():
            metas[req] = deepcopy(meta)
            entry(metas[req]).pop("red_layout", None)
        legacy_input = deepcopy(groups)
        self.assertEqual(red_runs.extend_answered(legacy_input, page, G.server.App.sent_strokes(app, "key"),
                                                 G.server.App.sent_evidence(app, "key")),
                         baseline, where)
        self.assertEqual(legacy_input, old, where)  # 包括 answered 和第一对的 run_of。
