"""坏回应通过真实交稿入口；只用临时本子，读回消息和交稿记录。"""
import json
import tempfile
import unittest

from tests.test_red_runs import T, note_on, tablet_groups, word


def malformed_notes(req, verdict):
    shapes = (None, 7, "aa", {"aa": True}, ["p", {"aa": True}], ["p", ["aa"]])
    for field in ("on", "on2", "more.on", "req"):
        values = ([req], 7, "missing-record") if field == "req" else shapes
        for i, value in enumerate(values):
            uid = f"bad-{field}-{i}"
            # target 路径需要纸上看得见的批注，verdict 路径需要尚未交过的建议编号。
            note = dict(id=uid, type="note", text="改这里", on=[], req=req, lay=T.NOTE_LAY)
            if field == "more.on":
                part = dict(id=uid + "-part", text="接着答", on=value, req=req)
                bad = [T.card_answer(aid=uid, marks=[T.card_mark("k")], more=[part], req=req)]
            else:
                if field == "req":
                    note["on"] = ["p"]  # 同一笔还有有效字符串编号和整数编号。
                note[field] = value
                bad = [note]
            if verdict:
                if field == "more.on":
                    bad.append(dict(note, id=uid + "-vote"))
                bad[-1].update(type="suggest", verdict="yes", box=[80, 90, 180, 140])
            yield field, value, bad


class BadResponseTests(unittest.TestCase):
    def test_malformed_responses_at_submission_routes(self):
        ss = [word("aa", 0, 100, 100), word("b", 4, 150, 100),
              word("p", 50, 100, 200), word("q", 54, 150, 200)]
        for route in ("single", "single-target", "snapshot", "only", "scan-tablet", "scan-ai",
                      "scan-target", "scan-verdict"):
            with self.subTest(route=route), tempfile.TemporaryDirectory() as tmp:
                app = T.make_app(tmp)

                def save(notes):
                    app.save_page("scratch", 0, json.dumps(dict(v=1, strokes=ss, ai=notes)).encode())

                save([])
                req, _ = app.save_submission(dict(T.send_payload(), groups=tablet_groups(ss, set())))
                good = [note_on(["p"], req), dict(note_on(["p"], 7), id="int-req")]
                save(good)
                baseline = self.followers(app, ss, route)
                self.assertEqual(baseline, {"g4"})
                for field, value, bad in malformed_notes(req, route == "scan-verdict"):
                    with self.subTest(field=field, value=value):
                        save(good + bad)
                        got = self.followers(app, ss, route, bad[-1]["id"])
                        self.assertLessEqual(got, baseline)

    def followers(self, app, ss, route, bad_id=None):
        target = "B" if route in ("single-target", "scan-target") else ""
        if route.startswith("scan"):
            origin = "tablet" if route == "scan-tablet" else "claude"
            req, message, count = app.scan("scratch", page_nos=[1], origin=origin, target=target)
            self.assertEqual(count, 1)
        else:
            groups = tablet_groups(ss, {"aa", "p"})
            for g in groups:
                g["inSel"] = route != "only" or g["id"] != "g1"
            payload = dict(T.send_payload(target=target), groups=groups, only=route == "only")
            req, message = app.save_submission(payload, snapshot=route == "snapshot")
        folder = app.data / "submissions" / req
        self.assertTrue(message.strip())
        self.assertEqual((folder / "message.txt").read_text("utf-8"), message)
        meta = json.loads((folder / "meta.json").read_text("utf-8"))
        if not route.startswith("scan"):
            return {g["id"] for g in meta["groups"] if g.get("run_of")}
        if route == "scan-verdict" and bad_id:
            self.assertIn(bad_id, meta["pages"]["1"]["vx"].values())
        # 整本记录不存 run_of。候选 b、q 从未被直接回答，消息里的「回答过」必是跟答。
        rows = {s.split("｜", 1)[0]: s for row in message.splitlines()
                if (s := row.strip().removeprefix("★ ")).startswith(("g2｜", "g4｜"))}
        self.assertEqual(set(rows), {"g2", "g4"})
        return {gid for gid, row in rows.items() if "红笔（回答过" in row}


class NoteQuestionTests(unittest.TestCase):
    def test_malformed_on_in_note_question(self):
        # 重写一条短批注时按它指着的红笔找问题原文（server.note_question）。on 是坏样子时以前报 TypeError（列表里有字典、整栏是数），
        # 或把字符串、字典摊成单字、键去找；现在和别处一样按 pages.id_list 读（批三后半顺手修，2026-12-03）。
        ss = [word("aa", 0, 100, 100), word("a", 4, 150, 100)]
        page = dict(strokes=ss, reads=[dict(ids=["aa"], text="问一"), dict(ids=["a"], text="问二")])
        for on, expected in ((["aa"], "问一"), (["aa", {}], "问一"), (["aa", ["a"]], "问一"), ([{}], ""),
                             (7, ""), ("aa", ""), ({"aa": 1}, ""), (None, "")):
            with self.subTest(on=on):
                self.assertEqual(T.server.note_question(page, dict(on=on)), expected)

    def test_malformed_read_ids_in_note_question(self):
        # 同一句里读法那一边：读法的 ids 是坏样子时以前也报 TypeError（是数、列表里套列表），或把字符串、字典摊成单字、键去找；
        # 现在也按 pages.id_list 读（两路独立审查 12-04 都查出，顺手修）。
        ss = [word("aa", 0, 100, 100), word("a", 4, 150, 100)]
        for ids, expected in ((["a"], "问一"), (["a", {}], "问一"), (7, ""), ([["a"]], ""), ("aa", ""), ({"a": 1}, ""),
                              (None, "")):
            with self.subTest(ids=ids):
                page = dict(strokes=ss, reads=[dict(ids=ids, text="问一"), dict(ids=["aa"], text="问二")])
                self.assertEqual(T.server.note_question(page, dict(on=["a"])), expected)
