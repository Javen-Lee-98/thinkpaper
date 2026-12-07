"""交稿时的红笔证据。ProbeCases 中的基线取自两份 probe 的 a78fa83 栏。"""
from copy import deepcopy
from datetime import datetime
import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from tests.test_red_runs import (S, T, T0, added, dot, entry, erased_source_page, move, note_on,
                                 packed, pages, paragraphs, red_runs, relations, snapshot, tablet_groups, word)
from tests.test_line_reads import two_lines


def without_evidence(meta):
    if meta is None:
        return None
    old = deepcopy(meta)
    entry(old).pop("red_layout", None)
    return old


def isolated_dot():
    pause = word("black", 1, 400, 400, False)
    pause["erasedAt"] = T0 + 150*S
    return [word("a", 0, 100, 100), word("b", .3, 111, 100), word("c", .6, 122, 100),
            pause, dot("dot", 1.5, 110, 110), T.stroke("line", T0 + 31.3*S, 100, 140, red=True, n=20)]


def scale_page(gap):
    ss = [word("a", 0, 100, 100), word("b", gap, 150, 100), word("black", 55, 401.37, 100, False)]
    for s in ss:
        s["w"] = 2.12
    for i in range(4):
        x, y = 100 + 60*i, 600
        small = word(f"small{i}", 75 + 20*i, x, y, False)
        for pt in small["pts"]:
            pt[0] = x + (pt[0] - x)*.25
            pt[1] = y + (pt[1] - y)*.25
        ss.append(small)
    return ss


class ProbeCases(unittest.TestCase):
    def check(self, ss, meta, baseline, expected, notes=None, earlier=None, *, tablet=False):
        for old in (True, False):
            with self.subTest(old=old, scan=(meta or {}).get("kind") == "scan"):
                first, second = (without_evidence(meta), without_evidence(earlier)) if old else (meta, earlier)
                if old:
                    self.assertEqual(added(ss, first, notes, second, legacy=True, tablet=tablet), baseline)
                self.assertEqual(added(ss, first, notes, second, tablet=tablet), baseline if old else expected)

    def test_interruptions(self):
        # a78fa83 []：同一行中间写过黑字、停了 41 秒。另将两个原因分别隔离。
        for scan in (False, True):
            for gap, black in ((41, True), (41, False), (15, True)):
                ss = [word("a", 0, 100, 100), word("b", gap, 190 if gap == 41 and black else 150, 100)]
                if black:
                    ss.insert(1, word("black", 10, 145, 100, False))
                self.check(ss, snapshot(ss, scan), [], [])
            # 黑字隔开的两行。后来擦掉黑字并把来源移到同行，①恢复，②仍不过。
            ss = [word("a", 0, 100, 130), word("black", 4, 140, 130, False), word("b", 10, 150, 100)]
            meta = snapshot(ss, scan)
            self.check(ss, meta, [], [])
            ss[1]["erasedAt"] = T0 + 210*S
            move(ss[0], dy=-30)
            self.check(ss, meta, ["g3"], [])

    def test_late(self):
        # a78fa83 []：孤立补点不延长一句，正文全擦后只剩补点也不延长。
        for scan in (False, True):
            ss = isolated_dot()
            self.check(ss, snapshot(ss, scan), [], [], [note_on(["line"], "r")], tablet=True)
            ss = ss[:3] + [dot("dot", 120, 110, 110), word("question", 140, 135, 142)]
            for s in ss[:3]:
                s["erasedAt"] = T0 + 150*S
            meta = snapshot(ss, scan)
            for g in (entry(meta)["gx"].values() if scan else meta["groups"]):
                del g["version"]
            self.check(ss, meta, [], [], [note_on(["dot"], "r")])

    def test_undo(self):
        # a78fa83 四步全 []：远处的黑字不改变红字的 41 秒停顿。
        for scan in (False, True):
            ss = [word("a", 0, 100, 100), word("b", 41, 150, 100), word("c", 82, 200, 100)]
            meta = snapshot(ss, scan)
            ss.append(word("black", 205, 800, 800, False))
            for erased in (False, True, False, True):
                ss[-1]["erasedAt"] = T0 + 220*S if erased else None
                self.check(ss, meta, [], [])

    def test_scale_change_after_answer(self):
        # a78fa83 在 41 秒原例挪前、挪后都是 []。短停顿对照中确实有老规矩的候选。
        for scan in (False, True):
            for gap in (41, 4):
                ss = scale_page(gap)
                meta = snapshot(ss, scan)
                baseline = [] if gap == 41 else ["g2"]
                self.check(ss, meta, baseline, [])
                move(ss[2], dx=-.13)
                rows = relations.page_layout(packed(ss), dict(pages.group_strokes(ss)))["rows"]
                self.assertEqual(rows[0]["line"], rows[1]["line"])
                self.check(ss, meta, baseline, [])  # 答过后挪远处字只改变现在的行。
                move(ss[2], dx=.13)
                self.check(ss, meta, baseline, [])
            # 同行的长停顿对照检验①，远处黑字来回挪都不使它合句。
            self.check_unrelated(scan)

    def test_unversioned_move(self):
        # a78fa83 挪前、挪后均 [g1]。交时不同行，之后还改了候选组。
        ss = [word(str(i), i*.3, x, 100) for i, x in enumerate((100, 110, 120, 143))]
        ss[3]["erasedAt"] = T0 + 150*S
        ss += [word("right", 10, 191, 100), word("source", 34, 120, 150)]
        meta = snapshot(ss, True)
        for g in entry(meta)["gx"].values():
            del g["version"]
        for dx in (0, -16):
            move(ss[4], dx=dx)
            self.check(ss, meta, ["g1"], [], [note_on(["source"], "r")], tablet=True)

    def test_clock_change(self):
        # 原始 naive 时间字符串在两个读者时区下读，绝不从 created 倒推交稿笔迹。
        if hasattr(time, "tzset"):
            tzset = time.tzset
        else:
            import ctypes
            tzset = ctypes.CDLL("ucrtbase")._tzset
        offsets = []
        saved = snapshot(erased_source_page(), True)
        try:
            for zone in ("UTC0", "EST5"):
                with self.subTest(zone=zone), patch.dict(os.environ, TZ=zone):
                    tzset()
                    offsets.append(datetime.fromtimestamp(T0/S).hour)
                    for stamp in (saved["created"], "2023-11-14T16:16:40", saved["created"][:10], {}):
                        ss = erased_source_page()
                        meta = dict(saved, created=stamp)
                        notes = [note_on(["a", "a2", "a3"], "r")]
                        self.check(ss, meta, [], [], notes, tablet=True)  # a78fa83 []，三步都一样
                        del ss[-1]["erasedAt"]
                        self.check(ss, meta, [], [], notes, tablet=True)
                        move(ss[-1], dx=250)
                        self.check(ss, meta, [], [], notes, tablet=True)
                    for gap in (4, 41):
                        ss = [word("a", 0, 100, 140), word("b", gap, 150, 100)]
                        meta = snapshot(ss, True)
                        move(ss[0], dy=-40)
                        self.check(ss, meta, ["g2"] if gap == 4 else [], [])
        finally:
            tzset()
        self.assertEqual((offsets[0] - offsets[1]) % 24, 5)

    def test_mark_disagreement(self):
        # a78fa83 [g2]。3.04 的原始轨迹进版面，两行不同；缩为一个点才走记号例外。
        for scan in (False, True):
            ss = [dot("anchor", 0, 100, 100), word("question", 10, 100, 135)]
            ss[0]["pts"][1][:2] = [103.04, 103.04]
            self.check(ss, snapshot(ss, scan), ["g2"], [])
            ss[0]["pts"][1][:2] = [101, 101]
            meta = snapshot(ss, scan)
            self.check(ss, meta, ["g2"], ["g2"])
            notes = [note_on(["question"], "r")]
            self.check(ss, meta, ["g1"], ["g1"], notes)
            with patch.object(red_runs, "MARKS", "strict"):
                self.check(ss, meta, ["g1"], [], notes)

    def test_two_scans(self):
        # a78fa83 两次回应或只留第一次，黑字显、擦、撤销各 []。短停顿对照查 via 归属。
        for gap in (41, 4):
            ss = [word("a", 0, 100, 100), word("b", gap, 150, 100),
                  word("z", 80, 100, 400), word("w", 80+gap, 150, 400)]
            first = snapshot(ss, True)
            ss.append(word("extra", 205, 800, 800, False))
            second = snapshot(ss, True)
            notes = [note_on(["a"], "r"), note_on(["z"], "earlier")]
            for erased in (False, True, False):
                ss[-1]["erasedAt"] = T0+320*S if erased else None
                for one, two in ((first, second), (without_evidence(first), second),
                                 (first, without_evidence(second))):
                    both = [] if gap == 41 else ["g2", "g4"]
                    self.check(ss, one, both, both, notes, two)
                    self.check(ss, one, both[:1], both[:1], notes[:1])
                    if both:
                        stats = {}
                        added(ss, one, notes, two, stats)
                        self.assertEqual(stats["via"], {"g2": ("g1", "r"), "g4": ("g3", "earlier")})
                        for gid, record in (("g2", one), ("g4", two)):
                            self.assertIn(gid, stats["line" if "red_layout" in entry(record) else "time"])

    def test_after_tap(self):
        # a78fa83 [] → [g2]：补的笔不在交稿里；擦掉后原组仍同一行且每一点未动。
        for scan in (False, True):
            for gap, y in ((20, 100), (41, 100), (20, 140)):
                ss = [word("a", 0, 50, y), word("b", gap, 100, 100),
                      word("b2", gap+.3, 111, 100), word("b3", gap+.6, 122, 100)]
                meta = snapshot(ss, scan)
                ss.append(dot("fresh", 205, 110, 110))
                self.check(ss, meta, [], [])
                move(ss[0], dy=100-y)
                ss[-1]["erasedAt"] = T0 + 220*S
                self.check(ss, meta, ["g2"] if gap < 30 else [], ["g2"] if gap < 30 and y == 100 else [])

    def test_late_scan(self):
        # a78fa83 []：答全包括补点的来源，仍不能跨过 50 秒。
        ss = [word("a", 0, 100, 100), word("b", .3, 111, 100), word("c", .6, 122, 100),
              T.stroke("mark", T0 + 50*S, 100, 140, red=True, n=20), dot("dot", 120, 110, 110)]
        for scan in (False, True):
            self.check(ss, snapshot(ss, scan), [], [], [note_on(["a", "b", "c", "dot"], "r")])

    def test_quantized(self):
        # a78fa83 的 50 个边界坐标全 []。短停顿时按原始浮点版面分行。
        for k in range(10):
            for sep in (15.6, 15.7, 15.8, 15.9, 16):
                y = 100 + k/10
                for gap in (41, 4):
                    ss = [word("a", 0, 100, y), word("b", gap, 150, y+sep)]
                    layout = relations.page_layout(packed(ss), dict(pages.group_strokes(ss)))
                    baseline = [] if gap == 41 else ["g2"]
                    self.check(ss, snapshot(ss), baseline, baseline if len(layout["lines"]) == 1 else [])

    def test_scan_then_tablet(self):
        # a78fa83 未撤销、撤销、把恢复的点移开，三次均 []。
        for witness in (False, True):
            ss = erased_source_page(later_witness=witness)
            meta = snapshot(ss, True)
            notes = [note_on(entry(meta)["gx"]["g1"]["ids"], "r")]
            self.check(ss, meta, [], [], notes, tablet=True)
            del ss[-1]["erasedAt"]
            self.check(ss, meta, [], [], notes, tablet=True)
            move(ss[-1], dx=250)
            self.check(ss, meta, [], [], notes, tablet=True)

    def test_cross_request(self):
        # a78fa83 原例四次 []。短停顿时第二条答完来源的下行，只有答上行的 r 支持候选。
        for gap in (41, 4):
            multi = [dict(s, c="r") for s in two_lines()]
            ss = multi + [word("b", gap, 60, 100)]
            first, second = snapshot(ss), snapshot(ss, True)
            notes = [note_on([s["id"] for s in multi[:-2]], "r"),
                     note_on([s["id"] for s in multi[-2:]], "earlier")]
            hit = [] if gap == 41 else ["g2"]
            self.check(ss, first, [], [], notes[:1])
            self.check(ss, first, hit, hit, notes, second)
            self.check(ss, None, hit, [], notes, second)
            self.check(ss, first, hit, hit, notes)
            # 反过来，两行都是候选组，只有上行有来源，不能答全。
            self.check(ss, first, ["g1"] if hit else [], [], [note_on(["b"], "r")])

    def test_switches(self):
        # a78fa83 line、para 均 []。放宽到段也保留老规矩的停顿。
        ss = [word("a", 0, 100, 100), word("b", 41, 150, 100)]
        meta = snapshot(ss)
        for scope in ("line", "para"):
            with patch.object(red_runs, "SCOPE", scope), patch.object(red_runs, "LINE_PAUSE_MS", 30000):
                self.check(ss, meta, [], [])
        ss = [word("a", 0, 100, 100), word("b", 4, 100, 140)]
        for scope, expected in (("line", []), ("para", ["g2"]), (None, ["g2"])):
            with patch.object(red_runs, "SCOPE", scope):
                self.check(ss, snapshot(ss), ["g2"], expected)

    def check_unrelated(self, scan):
        ss = [word("a", 0, 100, 100), word("b", 41, 150, 100), word("black", 82, 500, 500, False)]
        meta = snapshot(ss, scan)
        for dx in (80, -80):
            move(ss[-1], dx=dx)
            self.check(ss, meta, [], [])  # a78fa83 挪远、挪回都 []。

    def test_unrelated(self):
        for scan in (False, True):
            self.check_unrelated(scan)



class RecordTests(unittest.TestCase):
    def test_record_evidence(self):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100)]
        for scan in (False, True):
            meta = snapshot(ss, scan)
            original = entry(meta)["red_layout"]
            self.assertEqual(red_runs.record_evidence(meta, "key"), original)
            self.assertIsNone(red_runs.record_evidence(meta, "another"))
            self.assertIsNone(red_runs.record_evidence(without_evidence(meta), "key"))
            for broken in (None, [], "old", {}, {"v": 1, "failed": True}):
                entry(meta)["red_layout"] = broken
                self.assertEqual(red_runs.record_evidence(meta, "key"), broken if isinstance(broken, dict) else {})
                stats = {}
                self.assertEqual(added(ss, meta, stats=stats), [])
                self.assertEqual(stats["why_not"], {"g2": "bad"})
        meta = snapshot(ss, True)
        meta["pages"]["2"] = deepcopy(entry(meta))
        for has_evidence in (True, False):
            if not has_evidence:
                del meta["pages"]["2"]["red_layout"]
            self.assertEqual(red_runs.record_evidence(meta, "key"), {})
            self.assertEqual(added(ss, meta), [])
        meta["pages"]["2"]["key"] = "another"
        self.assertEqual(added(ss, meta), ["g2"])

    def test_each_point_must_still_match(self):
        for dx in (.01, .1, 1):
            for scan in (False, True):
                with self.subTest(dx=dx, scan=scan):
                    ss = [word("a", 0, 100, 100), word("b", 4, 150, 100)]
                    meta = snapshot(ss, scan)
                    self.assertEqual(added(ss, meta), ["g2"])
                    move(ss[1], dx=dx)
                    stats = {}
                    self.assertEqual(added(ss, meta, stats=stats), [])
                    self.assertEqual(stats["why_not"], {"g2": "changed"})

    def test_sample_values_survive_json_number_formatting(self):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100)]
        meta = snapshot(ss)
        ss[1]["pts"] = [[float(v) for v in p] for p in ss[1]["pts"]]
        self.assertEqual(added(ss, meta), ["g2"])
        ss[1]["pts"][1][2] += .02  # 压力不是位置，指纹不看（2026-12-03 带队定：只看 x、y）
        self.assertEqual(added(ss, meta), ["g2"])
        ss[1]["pts"][1][0] += .02
        self.assertEqual(added(ss, meta), [])

    def test_malformed_answer_ids_are_not_anchors(self):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100)]
        valid = snapshot(ss)
        for field, value in (("req", [1]), ("req", {"r": 1}), ("on", 2), ("on", "a"),
                             ("on", {"a": 1}), ("on", [["a"], {}]), ("on2", {"a": 1})):
            with self.subTest(field=field, value=value):
                note = {"req": "r", "on": [] if field == "on2" else ["a"], field: value}
                page = dict(strokes=ss, ai=[note])
                self.assertEqual(red_runs.extend_answered(tablet_groups(ss, {"a"}), page, lambda r: {"a", "b"},
                                                         lambda r: valid["red_layout"]), [])

    def test_each_request_uses_its_own_source_strokes(self):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100)]
        meta = snapshot(ss[1:])
        meta["groups"].append(packed(ss[:1])[0])  # 记录曾交笔号，但没存这支来源笔的红笔证据。
        stats = {}
        self.assertEqual(added(ss, meta, stats=stats), [])
        self.assertEqual(stats["why_not"], {"g2": "source"})
        notes = [note_on(["a"], "earlier"), note_on(["a"], "r")]
        stats = {}
        self.assertEqual(added(ss, snapshot(ss), notes, meta, stats), ["g2"])
        self.assertEqual(stats["via"], {"g2": ("g1", "r")})

    def test_why_not_uses_last_pair(self):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 140)]
        different = snapshot(ss)
        damaged = dict(different, red_layout=None)
        notes = [note_on(["a"], "r"), note_on(["a"], "earlier")]
        for first, earlier, reason in ((damaged, different, "bad"), (different, damaged, "line")):
            stats = {}
            self.assertEqual(added(ss, first, notes, earlier, stats), [])
            self.assertEqual(stats["why_not"], {"g2": reason})

    def test_only_candidate_line_erased_or_restored(self):
        multi = [dict(s, c="r") for s in two_lines()]
        ss = multi + [word("left", 4, 60, 100)]
        notes = [note_on(["left"], "r")]
        for scan in (False, True):
            meta = snapshot(ss, scan)
            for erased, reason in ((False, "line"), (True, "changed"), (False, "line")):
                for s in multi[-2:]:
                    s["erasedAt"] = T0+220*S if erased else None
                stats = {}
                self.assertEqual(added(ss, meta, notes, stats=stats), [])
                self.assertEqual(stats["why_not"], {"g1": reason})

    def test_following_once_does_not_create_another_source(self):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100), word("bb", 4.3, 155, 100),
              word("c", 8, 200, 100)]
        notes = [note_on(["a"], "earlier"), note_on(["b"], "r")]
        self.assertEqual(added(ss, snapshot(ss), notes, snapshot(ss[:-1])), ["g2"])


class ServiceCases(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = T.make_app(directory.name)

    def save(self, ss, notes=(), page=0):
        self.app.save_page("scratch", page, json.dumps(dict(v=1, strokes=ss, ai=notes)).encode())

    def disk(self, req):
        return self.app.data / "submissions" / req / "meta.json"

    def send(self, ss, answered=(), *, only=False, snap=False):
        groups = tablet_groups(ss, set(answered))
        for i, g in enumerate(groups):
            g["inSel"] = not only or i == 0
        payload = dict(T.send_payload(), groups=groups, only=only, now=T0+270*S, red_layout={"forged": True})
        req, _ = self.app.save_submission(payload, snapshot=snap)
        self.assertTrue(self.disk(req).with_name("message.txt").is_file())
        return req

    def submit(self, ss, scan, old=False):
        self.save(ss)
        req = self.app.scan("scratch", page_nos=[1])[0] if scan else self.send(ss)
        path = self.disk(req)
        meta = json.loads(path.read_text("utf-8"))
        if old:
            entry(meta).pop("red_layout", None)
            path.write_text(json.dumps(meta), encoding="utf-8")
        return req, meta

    def status(self, req, gid):
        groups = self.app.load_submission(req)["groups"]
        g = next(g for g in groups if g["id"] == gid)
        if not g["answered"]:
            self.assertNotIn("run_of", g)
        return bool(g["answered"]), g.get("run_of")

    def test_stored_evidence_single(self):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100), T.stroke("bar", T0+10*S, 100, 180, True, 20),
              word("black", 15, 100, 200, False), word("erased", 30, 300, 200)]
        ss[-1]["erasedAt"] = T0 + 50*S
        self.save(ss)
        for only, snap in ((False, False), (False, True), (True, False)):
            with self.subTest(only=only, snapshot=snap):
                req = self.send(ss, only=only, snap=snap)
                meta = json.loads(self.disk(req).read_text("utf-8"))
                expected = snapshot(ss)["red_layout"]
                self.assertEqual(meta["red_layout"], expected)
                self.assertEqual(set(expected["groups"]), {"g1", "g2", "g3"})
                self.assertEqual([row[3] for row in expected["rows"]], [["a"], ["b"]])

    def test_stored_evidence_scan(self):
        first = [word("a", 0, 100, 100), word("b", 4, 100, 150)]
        second = [word("q", 20, 210, 350)]
        self.app.insert_page("scratch", 0)
        self.save(first)
        self.save(second, page=1)
        for origin in ("tablet", "claude"):
            with self.subTest(origin=origin):
                kwargs = {"origin": origin} if origin == "tablet" else {}
                req, _, count = self.app.scan("scratch", **kwargs)
                self.assertEqual(count, 2)
                meta = json.loads(self.disk(req).read_text("utf-8"))
                for i, ss in enumerate((first, second), 1):
                    self.assertEqual(meta["pages"][str(i)]["red_layout"], entry(snapshot(ss, True))["red_layout"])

    def test_evidence_failure_is_persisted(self):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100)]
        for scan in (False, True):
            with patch.object(red_runs, "layout_evidence", side_effect=ValueError("test")):
                req, meta = self.submit(ss, scan)
            self.assertEqual(entry(meta)["red_layout"], {"v": 1, "failed": True})
            self.save(ss, [note_on(["a"], req)])
            self.assertEqual(self.status(self.send(ss, ["a"]), "g2"), (False, None))

    def test_same_and_different_rows_on_resubmission(self):
        for scan in (False, True):
            for old in (False, True):
                for y in (100, 145):
                    with self.subTest(scan=scan, old=old, y=y):
                        ss = [word("a", 0, 100, 100), word("b", 4, 150, y)]
                        req, _ = self.submit(ss, scan, old)
                        self.save(ss, [note_on(["a"], req)])
                        expected = (True, "g1") if old or y == 100 else (False, None)
                        self.assertEqual(self.status(self.send(ss, ["a"]), "g2"), expected)

    def test_production(self):
        # probe.production，a78fa83 三步都是 (False, None)；原始来源笔号从磁盘上的 gx 读回。
        for old in (False, True):
            ss = erased_source_page()
            req, meta = self.submit(ss, True, old)
            ids = entry(meta)["gx"]["g1"]["ids"]
            for state in ("erased", "restored", "moved"):
                if state == "restored":
                    del ss[-1]["erasedAt"]
                if state == "moved":
                    move(ss[-1], dx=250)
                notes = [note_on(ids, req)]
                self.save(ss, notes)
                self.assertEqual(red_runs._legacy_answered(tablet_groups(ss, set(ids)), dict(strokes=ss, ai=notes),
                                                           self.app.sent_strokes(entry(meta)["key"])), [])
                self.assertEqual(self.status(self.send(ss, ids), "g2"), (False, None))

    def test_real_send(self):
        # probe_hij.real_send，a78fa83 []；被答的是线，前面的正文还要答。
        for old in (False, True):
            ss = isolated_dot()
            req, meta = self.submit(ss, True, old)
            notes = [note_on(["line"], req), note_on(["line"], 7)]
            self.assertEqual(red_runs._legacy_answered(tablet_groups(ss, {"line"}), dict(strokes=ss, ai=notes),
                                                       self.app.sent_strokes(entry(meta)["key"])), [])
            self.save(ss, notes)
            self.assertEqual(self.status(self.send(ss, ["line"]), "g1"), (False, None))

    def test_bad_answer_ids_do_not_block_submission(self):
        # 回应 on 里的「笔号」是列表、字典：线上代码（133ff11）在 pages.ai_gone 报 TypeError，单页交、整本都交不出（2026-12-03 查到）。
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100)]
        req, _ = self.submit(ss, True)
        for on in ([{}], [["a"]], ["a", {}], 7, "a", {"a": 1}, None):
            with self.subTest(on=on):
                self.save(ss, [dict(note_on(["a"], req), on=on)])
                self.assertEqual(self.app.scan("scratch", page_nos=[1])[2], 1)
                self.send(ss, ["a"])

    def test_scan_skips_malformed_answer_fields(self):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100)]
        req, _ = self.submit(ss, True)
        for on in (7, "a", {"a": 1}):
            with self.subTest(on=on):
                self.save(ss, [dict(note_on(["a"], req), on=on)])
                _, message, _ = self.app.scan("scratch", page_nos=[1])
                row = next(row for row in message.splitlines() if row.strip().startswith("g1｜"))
                self.assertIn("红笔（问题）", row)

    def test_malformed_history_does_not_block_real_send(self):
        # 短停顿使 sent_strokes 真正读取坏记录；再加一份良好记录检验坏 req 不挡后面的好 req。
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100)]
        req, good = self.submit(ss, True, old=True)
        key = entry(good)["key"]
        for change in ({"gx": None}, {"gx": {"g1": {"ids": [{}]}}}, {"gx": {}, "groups": {}, "live": []},
                       {"gx": ["bad"]}, {"gx": {"g1": {"ids": "b"}}}):
            bad = deepcopy(good)
            entry(bad).update(change)
            self.check_bad_record(ss, req, bad, False)
        for bad, hit in ((dict(good, created={}), True), (dict(page_key=key, groups=[]), False),
                         (["bad"], False), (dict(good, pages=["bad"]), False)):
            self.check_bad_record(ss, req, bad, hit)

    def check_bad_record(self, ss, good_req, bad, hit):
        path = self.disk("7")
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(bad), encoding="utf-8")
        with self.subTest(bad=bad):
            self.save(ss, [note_on(["a"], 7)])
            self.assertEqual(self.status(self.send(ss, ["a"]), "g2"), (True, "g1") if hit else (False, None))
            self.save(ss, [note_on(["a"], 7), note_on(["a"], good_req)])
            self.assertEqual(self.status(self.send(ss, ["a"]), "g2"), (True, "g1"))

    def check_merged_sources(self, scan):
        ss = [dict(s, c="r") for s in two_lines()]
        ss += [word("upper", 4, 242, 100), word("lower", 4.3, 60, 150)]
        req, meta = self.submit(ss, scan)
        rows = entry(meta)["red_layout"]["rows"]
        lines = {sid: line for _, line, _, ids in rows for sid in ids}
        self.assertNotEqual(lines["upper"], lines["lower"])
        self.assertEqual({lines[s["id"]] for s in ss[:-2]}, {lines["upper"], lines["lower"]})
        notes = [note_on(["upper"], req), note_on(["lower"], req)]
        for dx in (0, 140):
            move(ss[-1], dx=dx)
            sources = [set(g["ids"]) for g in packed(ss)[1:]]
            self.assertEqual(sources, [{"upper", "lower"}] if dx else [{"upper"}, {"lower"}])
            self.save(ss, notes)
            self.assertEqual(self.status(self.send(ss, ["upper", "lower"]), "g1"), (False, None), dx)

    def test_single_merged_sources(self):
        self.check_merged_sources(False)

    def test_scan_merged_sources(self):
        self.check_merged_sources(True)

    def test_merged_mark_cannot_exempt_text_anchor(self):
        ss = [word("g", 0, 150, 150), word("text", 4, 150, 100), dot("mark", 4.3, 400, 100)]
        req, meta = self.submit(ss, False)
        rows = meta["red_layout"]["rows"]
        self.assertEqual({tuple(ids) for _, _, _, ids in rows}, {("g",), ("text",)})
        self.assertEqual(len({line for _, line, _, _ in rows}), 2)
        self.assertIn("g3", meta["red_layout"]["groups"])
        move(ss[-1], dx=-222)
        ss[-1]["faded"] = True  # m 答全，但 r 唯一指到的那时的来源是正文。
        self.assertEqual(packed(ss)[1]["ids"], ["text", "mark"])
        self.save(ss, [note_on(["text"], req)])
        self.assertEqual(self.status(self.send(ss, ["text", "mark"]), "g1"), (False, None))

    def check_corrupt_evidence(self, scan):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100), word("c", 8, 150, 145),
              word("z", 60, 550, 500), word("zz", 60.3, 560, 500)]
        req, meta = self.submit(ss, scan)
        self.save(ss, [note_on(["a"], req)])

        def follow():
            sent = self.send(ss, ["a"])
            return [self.status(sent, gid) for gid in ("g2", "g3")]

        self.assertEqual(follow(), [(True, "g1"), (False, None)])
        for name, damaged in corrupt_layouts(entry(meta)["red_layout"]):
            with self.subTest(corruption=name):
                entry(meta)["red_layout"] = damaged
                self.disk(req).write_text(json.dumps(meta), encoding="utf-8")
                self.assertEqual(follow(), [(False, None)] * 2)

    def test_single_corrupt_evidence(self):
        self.check_corrupt_evidence(False)

    def test_scan_corrupt_evidence(self):
        self.check_corrupt_evidence(True)

    def test_unmatched_black_group_invalidates_submission(self):
        ss = scale_page(4)
        for mismatch in (False, True):
            self.save(ss)
            groups = tablet_groups(ss, set())
            if mismatch:
                groups[2]["bbox"] = [x + 4 for x in groups[2]["bbox"]]
            req, _ = self.app.save_submission(dict(T.send_payload(), groups=groups))
            ev = json.loads(self.disk(req).read_text("utf-8"))["red_layout"]
            with self.subTest(mismatch=mismatch, check="存证"):
                self.assertEqual(bool(ev.get("failed")), mismatch)
                if not mismatch:
                    self.assertNotEqual(ev["rows"][0][1], ev["rows"][1][1])
            self.save(ss, [note_on(["a"], req)])
            with self.subTest(mismatch=mismatch, check="跟答"):
                self.assertEqual(self.status(self.send(ss, ["a"]), "g2"), (False, None))

    def test_submission_history_read_once(self):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 145)]
        req, _ = self.submit(ss, False)
        self.save(ss, [note_on(["a"], req)])
        load = self.app.load_submission
        calls = 0

        def once(sub_id):
            nonlocal calls
            if sub_id == req:
                calls += 1
                if calls > 1:
                    raise OSError("同一份记录再次读取")
            return load(sub_id)

        with patch.object(self.app, "load_submission", side_effect=once):
            result = self.send(ss, ["a"])
        self.assertEqual((self.status(result, "g2"), calls), ((False, None), 1))

    def test_single_request_cannot_supply_scan_fields(self):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100), word("c", 8, 150, 145)]
        self.save(ss)
        fake = {"1": dict(key=self.app.page_key("scratch", 0), gx={"g1": dict(ids=["a", "b", "c"])})}
        req, _ = self.app.save_submission(dict(T.send_payload(), groups=tablet_groups(ss, set()),
                                               kind="scan", pages=fake))
        meta = json.loads(self.disk(req).read_text("utf-8"))
        with self.subTest(check="单页记录字段"):
            self.assertFalse({"kind", "pages"}.intersection(meta))
        self.save(ss, [note_on(["a"], req)])
        result = self.send(ss, ["a"])
        with self.subTest(check="使用真实的单页证据"):
            self.assertEqual([self.status(result, g) for g in ("g2", "g3")], [(True, "g1"), (False, None)])

    def test_string_on_leaves_source_incomplete(self):
        ss = [word("a", 0, 100, 100), word("aa", .3, 110, 100), word("b", 4, 150, 100)]
        for old in (True, False):
            req, _ = self.submit(ss, False, old)
            self.save(ss, [note_on(["a"], req), dict(note_on(["aa"], req), on="aa")])
            self.assertEqual(self.status(self.send(ss, ["a", "aa"]), "g2"), (True, "g1") if old else (False, None))

    def test_try_next_source_in_legacy_order(self):
        # 暂定：新规矩按老规矩的顺序试下一对。
        ss = [word("a", 0, 100, 100), word("b", 4, 100, 145), word("c", 8, 150, 145)]
        for old, source in ((True, "g1"), (False, "g2")):
            req, _ = self.submit(ss, False, old)
            self.save(ss, [note_on(["a"], req), note_on(["b"], req)])
            self.assertEqual(self.status(self.send(ss, ["a", "b"]), "g3"), (True, source))

    def test_stale_tablet_groups_do_not_follow_new_records(self):
        # 第二轮独立审查（2026-12-03）：这一次平板交来的分组和服务器上的页对不上（哪一边多了一笔），现在的组靠不住，
        # 第 ③ 条、来源答全都核不了：存了证据的那几次不让跟着算；没证据的旧记录照 a78fa83 原样（它照样算）。
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100)]
        cases = (("服务器上候选组多了一笔", ss + [dot("extra", 4.2, 155, 105)], ss),
                 ("服务器上来源组多了一笔", ss + [dot("extra", .2, 105, 105)], ss),
                 ("平板上候选组多了一笔", ss, ss + [dot("extra", 4.2, 155, 105)]))
        for name, on_server, posted in cases:
            for old in (True, False):
                with self.subTest(name, old=old):
                    req, _ = self.submit(ss, False, old)
                    self.save(on_server, [note_on(["a"], req)])
                    expected = (True, "g1") if old else (False, None)
                    self.assertEqual(self.status(self.send(posted, ["a"]), "g2"), expected)

    def check_tablet_match(self, on_server, posted, whole, tweak=None, snap=False):
        """先拿服务器上的这一页交一次（存了证据），回应答它的 g1；再按平板上的 posted 交一次。whole：这次交的分组和服务器上的页对得上——
        这一次存的证据读得出，g2 跟着那次算答过；对不上时存读不出的证据，g2 不跟着算。tweak 改平板交来的分组。"""
        req, _ = self.submit(on_server, False)
        source = packed(on_server)[0]["ids"]
        self.save(on_server, [note_on(source, req)])
        groups = tablet_groups(posted, set(source))
        if tweak:
            tweak(groups)
        for g in groups:
            g["inSel"] = True
        sent, _ = self.app.save_submission(dict(T.send_payload(), groups=groups, now=T0+270*S), snapshot=snap)
        ev = json.loads(self.disk(sent).read_text("utf-8"))["red_layout"]
        self.assertEqual(bool(ev.get("failed")), not whole)
        if not snap:
            self.assertEqual(self.status(sent, "g2"), (True, "g1") if whole else (False, None))

    def test_tablet_groups_must_match_saved_page(self):
        # 批三后半 A（2026-12-03）：平板交来的分组和服务器上存的页对不上，老的核对（还在的笔都在对得上的组里）查不出的几种。
        # 收紧以后只会让跟着算的变少：存读不出的证据，存了证据的那几次不让跟着算。
        def a():
            return word("a", 0, 100, 100)

        def b():
            return word("b", 4, 150, 100)

        def bb(erased=False):  # 和 b 同一组的第二笔
            s = word("bb", 4.3, 160, 100)
            if erased:
                s["erasedAt"] = T0 + 30*S
            return s

        def far(erased=False):  # 隔开、自成一组
            s = word("c", 20, 100, 300)
            if erased:
                s["erasedAt"] = T0 + 30*S
            return s

        def no_version(groups):
            for g in groups:
                del g["version"]

        def shared_stroke(groups):  # g2 也报了 g1 的那一笔；外框、笔数、版本都按这两笔补齐，只有「一笔在两组里」对不上
            two = [a(), b()]
            box = pages.union(pages.stroke_box(two[0]), pages.stroke_box(two[1]))
            groups[1].update(ids=["b", "a"], n=2, bbox=[round(v) for v in box], version=paragraphs.version(two))

        def moved(s):
            move(s, dx=2)
            return s

        def same_id(groups):  # 平板多出的那组（笔在服务器上没有）组号写成 g2、不带版本：借 g2 的笔过①②（独立审查 12-04）
            extra = groups.pop()
            del extra["version"]
            groups.append(dict(extra, id="g2"))

        def erased_over(groups):  # g2 报擦掉的比笔数多（版本照旧对得上）
            groups[1].update(n=1, erased=2)

        def gone_with_version(groups):  # 多出的那组报整组擦掉（n == erased），版本却不是空的
            groups[2].update(erased=groups[2]["n"])

        def gone_no_counts(groups):  # 多出的那组不带 n、erased（只照老规矩和③④核），版本不是空的
            del groups[2]["n"], groups[2]["erased"]

        aa = lambda: word("aa", .3, 110, 100)  # noqa: E731  和 a 同一组
        mismatched = (
            ("平板上多了服务器上没有的一组（1.1）", [a(), b()], [a(), b(), far()], None),
            ("平板撤销了擦除、服务器上还没跟上（1.2）", [a(), b(), bb(True)], [a(), b(), bb()], None),
            ("平板上擦了、服务器上还在", [a(), b(), bb()], [a(), b(), bb(True)], None),
            ("只靠第 2 条：撤销了擦除，不带版本", [a(), b(), bb(True)], [a(), b(), bb()], no_version),
            ("只靠第 2 条：平板擦了，不带版本", [a(), b(), bb()], [a(), b(), bb(True)], no_version),
            ("只靠第 3 条：一笔报在两组里", [a(), b()], [a(), b()], shared_stroke),
            ("只靠第 4 条：组里一笔挪了 2", [a(), aa(), b()], [a(), moved(aa()), b()], None),
            ("两组同一个组号", [a(), b()], [a(), b(), far()], same_id),
            ("擦掉的笔数比笔数多", [a(), b()], [a(), b()], erased_over),
            ("没对上的组报整组擦掉、版本不空", [a(), b()], [a(), b(), far()], gone_with_version),
            ("没对上的组不带笔数、版本不空", [a(), b()], [a(), b(), far()], gone_no_counts),
        )
        for name, on_server, posted, tweak in mismatched:
            for snap in (False, True):
                with self.subTest(name, snapshot=snap):
                    self.check_tablet_match(deepcopy(on_server), deepcopy(posted), False, tweak, snap=snap)
        # n、erased 不是非负整数的组只照老规矩核（暂定）：g2 里有一笔擦了，当成 0、把 True 当 1 都会判成对不上。
        # 用快照交，只看存的证据（n 是 True 时 red_runs 自己就不当这一组还活着，跟不跟着算另说）。
        odd = (("不带 n、erased", lambda gs: [g.pop(k) for g in gs for k in ("n", "erased")]),
               ("n 是 True", lambda gs: gs[1].update(n=True)),
               ("n 是小数", lambda gs: gs[1].update(n=1.5)))
        for name, tweak in odd:
            with self.subTest(name):
                ss = [a(), b(), bb(True)]
                self.check_tablet_match(ss, deepcopy(ss), True, tweak, snap=True)
        # 回头补的一笔要补在像一行字的组上（pages._late_target）
        late = [a(), word("a2", .3, 131, 100), word("a3", .6, 162, 100), word("b", 4, 230, 100), dot("late", 40, 110, 108)]
        self.assertEqual(packed(late)[0].get("late"), 1)
        matched = (
            ("组里擦了一笔", [a(), b(), bb(True)]),
            ("整组擦掉", [a(), b(), far(True)]),
            ("回头补的一笔", late),
            ("红色记号自成一组", [a(), b(), T.stroke("bar", T0+10*S, 100, 180, True, 20)]),
            ("组里两笔", [a(), aa(), b(), bb()]),
        )
        for name, ss in matched:
            for snap in (False, True):
                with self.subTest(name, snapshot=snap):
                    self.check_tablet_match(ss, deepcopy(ss), True, snap=snap)

    def test_overflowing_saved_point_does_not_block_submission(self):
        # 独立审查（12-04）：存着的页里一点的压力大到溢出，版本算不出。改以前没有读法时不算版本、交得上；
        # A 以后每次都核版本：算不出就当对不上（存读不出的证据），交稿照常。
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 100)]
        groups = tablet_groups(ss, set())
        bad = deepcopy(ss)
        bad[1]["pts"][0][2] = 1e308
        self.save(bad)
        for snap in (False, True):
            with self.subTest(snapshot=snap):
                req, _ = self.app.save_submission(dict(T.send_payload(), groups=deepcopy(groups)), snapshot=snap)
                self.assertTrue(json.loads(self.disk(req).read_text("utf-8"))["red_layout"].get("failed"))


class RecordIntegrity(unittest.TestCase):
    """第二轮独立审查（2026-12-03）查出的几种记录对不上：都只会让跟着算的变少。"""

    def same_line(self):
        return [word("a", 0, 100, 100), word("b", 4, 150, 100)]

    def test_line_in_two_paragraphs_is_rejected(self):
        ss = [word("a", 0, 100, 100), word("b", 4, 150, 138)]
        meta = snapshot(ss)
        rows = meta["red_layout"]["rows"]
        self.assertNotEqual(rows[0][1], rows[1][1])
        self.assertEqual(added(ss, meta), [])
        rows[1][1], rows[1][2] = rows[0][1], rows[0][2] + 1
        stats = {}
        self.assertEqual(added(ss, meta, stats=stats), [])
        self.assertEqual(stats["why_not"], {"g2": "bad"})

    def test_boolean_version_is_rejected(self):
        ss = self.same_line()
        meta = snapshot(ss)
        self.assertEqual(added(ss, meta), ["g2"])
        meta["red_layout"]["v"] = True
        self.assertEqual(added(ss, meta), [])

    def test_width_written_as_float_is_the_same_stroke(self):
        ss = self.same_line()
        for s in ss:
            s["w"] = 2
        meta = snapshot(ss)
        for s in ss:
            s["w"] = 2.0
        self.assertEqual(added(ss, meta), ["g2"])
        ss[1]["w"] = 2.5
        self.assertEqual(added(ss, meta), [])

    def test_evidence_strokes_must_be_in_that_submission(self):
        ss = self.same_line()
        for old in (True, False):
            with self.subTest(old=old):
                meta = snapshot(ss, old=old)
                meta["groups"] = [g for g in meta["groups"] if g["ids"] != ["a"]]
                self.assertEqual(added(ss, meta), ["g2"] if old else [])

    def test_scan_record_with_evidence_on_other_pages_only(self):
        ss = self.same_line()
        old = snapshot(ss, scan=True, old=True)
        meta = snapshot(ss, scan=True)
        meta["pages"]["2"] = dict(deepcopy(meta["pages"]["1"]), key="other")
        del meta["pages"]["1"]["red_layout"]
        move(ss[1], dx=1)
        self.assertEqual(added(ss, old), ["g2"])
        self.assertEqual(added(ss, meta), [])


def corrupt_layouts(original):
    # 损坏远处没参与跟答的 g4，才能分清「整份拒绝」和「只跳过坏组」。
    def fresh():
        ev = deepcopy(original)
        return ev, next(row for row in ev["rows"] if row[0] == "g4")

    for field, index in (("line", 1), ("para", 2)):
        for value in (-1, None, True, 1.5, "2"):
            ev, row = fresh()
            row[index] = value
            yield (field, value), ev
    ev, row = fresh()
    row[0] = "unknown"
    yield "unknown owner", ev
    ev, row = fresh()
    ev["rows"].append(["g4:2", row[1] + 1, row[2], ["z"]])
    yield "same stroke on two lines", ev
    ev, row = fresh()
    row[3].remove("z")
    ev["rows"][0][3].append("z")
    yield "stroke on another group's row", ev
    ev, _ = fresh()
    ev["groups"]["g3"][0].append("z")
    yield "stroke in two groups", ev
    ev, row = fresh()
    row[3].pop()
    yield "part of group missing", ev
    ev, row = fresh()
    ev["rows"].remove(row)
    yield "whole text group missing", ev
    yield "unknown version", dict(original, v=2)
    yield "failed", dict(original, failed=True)
    # 第二轮独立审查（2026-12-03）：版本是 True（True == 1）、同一行登记在两个段里，都是自相矛盾。
    yield "boolean version", dict(original, v=True)
    ev, row = fresh()
    first = next(r for r in ev["rows"] if r is not row)
    row[1], row[2] = first[1], first[2] + 1
    yield "one line in two paragraphs", ev
