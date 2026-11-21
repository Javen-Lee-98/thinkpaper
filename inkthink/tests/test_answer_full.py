"""回答全文页的建页、排队、来回和交稿只在临时服务上试。"""
import json
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_server as ts


class AnswerFullTest(unittest.TestCase):
    call = ts.HttpTest.call
    j = ts.HttpTest.j
    put_page = ts.HttpTest.put_page
    tearDown = ts.HttpTest.tearDown

    def setUp(self):
        ts.HttpTest.setUp(self)
        self.author = {"sid": "A", "label": "果园", "cwd": self.tmp.name, "ai": "Codex"}
        self.j("POST", "/bridge/hello", self.author)
        self.answer = {"type": "write", "id": "fruit", "q": "收成多少？", "n": 3, "at": [10, 20],
                       "text": "一共六斤。\n$$2+4=6$$", "author": self.author}
        self.put_page(0, [], ai=[self.answer])
        self.ref = {"nb": "scratch", "key": "p0000", "id": "fruit"}

    def place(self, **changes):
        return self.j("POST", "/api/answer/full", dict(self.ref, **changes))

    def send_page(self, dest, **fields):
        status, sent = self.j("POST", "/api/send", dict(ts.send_payload(nb=dest["nb"]), key=dest["key"], **fields))
        self.assertEqual(status, 200, sent)
        self.assertEqual(self.j("GET", "/bridge/poll?sid=A")[1]["submission"]["id"], sent["id"])
        return sent["id"]

    def reply(self, req, items, sid="A"):
        status, result = self.j("POST", "/bridge/reply", {"sid": sid, "submission": req, "items": items})
        self.assertEqual(status, 200, result)
        self.assertEqual(result["count"], len(items))

    def test_full_reply_copies_words_and_same_anchor_reads(self):
        _, dest = self.place()
        req = self.send_page(dest)
        author = dict(self.author, sid="B", label="核对")
        self.j("POST", "/bridge/hello", author)
        words = [{"type": "write", "anchor": "g1", "q": "怎么加？", "text": "按重量加。"},
                 {"type": "note", "anchor": 2, "text": "都用斤。"},
                 {"type": "question", "text": "是哪一天？"}]
        marks = ["cross", "strike", "wavy", "insert", "brace", "tick", "highlight"]
        words += [{"type": kind, "anchor": "g1", "text": "看单位" + str(i)} for i, kind in enumerate(marks)]
        rest = [{"type": "read", "anchor": "g1", "text": "批单位"}, {"type": "read", "anchor": "g2", "text": "几斤？"},
                {"type": "tick"}, {"type": "highlight"}, {"type": "circle"}, {"type": "underline"}, {"type": "arrow"},
                {"type": "suggest", "text": "改标题"}, {"type": "formula", "tex": "2+4"},
                {"type": "label", "text": "果园"}, {"type": "node", "text": "树"},
                {"type": "group", "anchors": ["g1"], "text": "一类"}, {"type": "link", "from": "g1", "to": "g2", "text": "包括"}]
        self.reply(req, words + rest, "B")
        self.assertFalse(self.app.reply_waiting("scratch", "p0000"))
        self.assertFalse(self.app.notebook_info("scratch")["pageInfo"][0].get("newAns"))
        copy, = self.app.take_pending("scratch", 0)
        original = self.app.take_pending(dest["nb"], 0)[-1]
        self.assertEqual(len(original["items"]), len(words + rest))
        self.assertEqual((copy["echo"], copy["req"], copy["author"], copy["t"]), (True, req, author, original["t"]))
        self.assertEqual(copy["items"], [
            {"type": "write", "card": 3, "cid": "fruit", "text": it["text"], "q": q, "echo": dict(dest, part=0)}
            for it, q in zip(words, ["怎么加？", "几斤？", ""] + ["批单位"] * len(marks))])
        events = [e for e in self.app.bridge.events if e["type"] in ("ai", "fullEcho")]
        self.assertCountEqual([(e["type"], e["nb"], e["key"]) for e in events],
                              [("fullEcho", "scratch", "p0000"), ("ai", dest["nb"], dest["key"])])

    def test_images_results_and_readings_alone_do_not_queue_an_echo(self):
        _, dest = self.place()
        req = self.send_page(dest, verdicts=[{"id": "s1", "ref": "old", "text": "改单位", "verdict": "yes"}])
        image = Path(self.tmp.name) / "fruit.png"
        ts.fitz.Pixmap(ts.fitz.csRGB, ts.fitz.IRect(0, 0, 4, 4), 0).save(str(image))
        items = [{"type": "read", "anchor": "g1", "text": "几斤"},
                 {"type": "sketch", "shapes": [{"type": "rect", "x": 2, "y": 3, "w": 4, "h": 5}], "text": "示意"},
                 {"type": "figure", "path": str(image), "text": "配图"}, {"type": "result", "anchor": "s1", "ok": True, "text": "改好了"}]
        self.reply(req, items)
        self.assertEqual(len(self.app.take_pending(dest["nb"], 0)[-1]["items"]), len(items))
        self.assertEqual(self.app.take_pending("scratch", 0), [])
        self.assertFalse(any(e["type"] == "fullEcho" for e in self.app.bridge.events))

    def test_long_note_keeps_its_reading_and_identical_items_keep_their_place(self):
        _, dest = self.place()
        req = self.send_page(dest)
        note = {"type": "note", "anchor": "g1", "text": "单位要相同。" * 15}
        self.reply(req, [note, note, {"type": "write", "anchor": "g1", "text": "直接相加"},
                         {"type": "read", "anchor": "g1", "text": "为什么？"}])
        copy, = self.app.take_pending("scratch", 0)
        self.assertEqual([(it["q"], it["echo"]["part"]) for it in copy["items"]], [("为什么？", 0), ("为什么？", 1), ("", 0)])
        self.assertEqual(self.app.take_pending(dest["nb"], 0)[-1]["items"][0]["type"], "write")

    def test_full_reply_skips_local_and_deleted_page(self):
        _, dest = self.place()
        req = self.send_page(dest)
        self.app.set_setting("scratch", "local", True)
        self.reply(req, [{"type": "note", "text": "只写到全文页"}])
        self.assertEqual(self.app.take_pending("scratch", 0), [])
        self.app.set_setting("scratch", "local", False)
        self.app.insert_page("scratch", -1)
        self.app.delete_page("scratch", 1)
        self.reply(req, [{"type": "note", "text": "原页已删"}])
        self.assertEqual(self.app.take_pending("scratch", 0, "p0000"), [])
        self.assertFalse(any(e["type"] == "fullEcho" for e in self.app.bridge.events))
        got = [entry["items"][0]["text"] for entry in self.app.take_pending(dest["nb"], 0) if entry.get("req") == req]
        self.assertEqual(got, ["只写到全文页", "原页已删"])

    def test_full_reply_follows_book_update_and_skips_missing_book(self):
        src = Path(self.tmp.name) / "fruit.pdf"
        ts.make_slides(src, ["Apples by weight", "Delivery dates"])
        nb = self.app.import_document(src)
        self.put_page(0, [], nb, [self.answer])
        _, dest = self.place(nb=nb)
        req = self.send_page(dest)
        ts.make_slides(src, ["New agenda", "Apples by weight", "Delivery dates"])
        self.app.update_document(nb)
        self.reply(req, [{"type": "note", "text": "原页现在是第二页"}])
        self.assertEqual(self.app.take_pending(nb, 0), [])
        copy, = self.app.take_pending(nb, 1)
        self.assertEqual(copy["items"][0]["cid"], "fruit")
        ts.make_slides(src, ["New agenda", "Delivery dates"])
        self.app.update_document(nb)
        self.reply(req, [{"type": "note", "text": "新版没有原页"}])
        self.assertEqual(self.app.take_pending(nb, 0) + self.app.take_pending(nb, 1), [])
        self.assertEqual(self.j("POST", "/api/notebook/delete", {"nb": nb})[0], 200)
        self.reply(req, [{"type": "note", "text": "原本已删"}])
        self.assertEqual(sum(e["type"] == "fullEcho" for e in self.app.bridge.events), 1)
        self.assertEqual(self.app.take_pending(dest["nb"], 0)[-1]["items"][0]["text"], "原本已删")

    def test_ordinary_reply_stays_on_its_page(self):
        _, dest = self.place()
        # 同一本推送本子里插的普通空白页也不抄。
        i = self.app.insert_page(dest["nb"], -1)
        key = self.app.page_key(dest["nb"], i)
        req = self.send_page(dict(dest, key=key))
        self.reply(req, [{"type": "note", "text": "只在普通页"}])
        original, = self.app.take_pending(dest["nb"], i)
        self.assertNotIn("echo", original)
        self.assertEqual(self.app.take_pending("scratch", 0), [])
        self.assertFalse(any(e["type"] == "fullEcho" for e in self.app.bridge.events))

    def test_page_and_pending_survive_retries(self):
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.place(), range(2)))
        self.assertEqual(results[0], results[1])
        status, dest = results[0]
        self.assertEqual(status, 200, dest)
        nb, key = dest["nb"], dest["key"]
        self.assertEqual(nb, self.app.push_book_of(self.author["cwd"]))
        info = self.app.notebook_info(nb)
        self.assertEqual((info["pages"], info["title"]), (1, "推送 · 果园"))
        pi = info["pageInfo"][0]
        self.assertTrue(pi["blank"])
        self.assertEqual(pi["push"], self.author)
        self.assertIsNone(self.app.page_base(nb, 0)[1])
        origin = dict(self.ref, title="草稿本", page=1, q=self.answer["q"], n=3)
        self.assertEqual(pi["fullOrigin"], origin)
        saved = json.loads(self.app.load_page("scratch", 0))["ai"][0]
        self.assertEqual(saved, dict(self.answer, moved=dest))
        path = f"/api/pending?nb={nb}&key={key}"
        entry, = self.j("GET", path)[1]
        item, = entry["items"]
        self.assertEqual(entry["author"], self.author)
        self.assertTrue(item["full"])
        self.assertEqual((item["origin"], item["text"]), (origin, self.answer["text"]))
        self.assertEqual(self.j("GET", path)[1], [entry])
        self.put_page(0, [], nb, [item])
        self.assertEqual(self.j("GET", path)[1], [])
        self.assertEqual(self.place(), (200, dest))

    def test_local_missing_and_unknown_author(self):
        self.assertEqual(self.place(id="别的回答"), (404, {"error": "原页上找不到这条回答"}))
        self.app.set_setting("scratch", "local", True)
        self.assertEqual(self.place()[0], 400)
        self.app.set_setting("scratch", "local", False)
        self.answer.pop("author")
        self.put_page(0, [], ai=[self.answer])
        self.assertIn("找不到写这条回答的对话", self.place()[1]["error"])
        self.assertEqual(self.app.boards(), [])

    def test_changed_source_and_deleted_book(self):
        _, dest = self.place()
        self.app.insert_page("scratch", -1)
        pi = self.app.notebook_info(dest["nb"])["pageInfo"][0]
        self.assertEqual(pi["fullOrigin"]["page"], 2)
        self.app.delete_page("scratch", 1)
        self.assertEqual(self.j("GET", "/api/notebook?nb=scratch&key=p0000")[0], 404)
        self.assertEqual(self.j("POST", "/api/notebook/delete", {"nb": dest["nb"]})[0], 200)
        self.assertEqual(self.j("GET", f"/api/notebook?nb={dest['nb']}&key={dest['key']}")[0], 404)

    def test_old_save_in_flight_keeps_link_and_ink(self):
        before = json.loads(self.app.load_page("scratch", 0))
        _, dest = self.place()
        before["strokes"].append(ts.stroke("后来写的", 100, 30, 110))
        self.assertEqual(self.j("PUT", "/api/page?nb=scratch&i=0&key=p0000", before)[0], 200)
        saved = json.loads(self.app.load_page("scratch", 0))
        self.assertEqual(saved["strokes"], before["strokes"])
        self.assertEqual(saved["ai"][0]["moved"], dest)

    def test_existing_board_and_deleted_destination(self):
        nb = self.app.new_push_book(self.author)
        self.app.set_setting(nb, "local", True)
        self.assertEqual(self.place()[0], 400)
        self.assertEqual(len(self.app.boards()), 1)
        self.app.set_setting(nb, "local", False)
        _, dest = self.place()
        self.assertEqual(dest["nb"], nb)
        self.app.insert_page(nb, -1)
        link = f"/api/notebook?nb={nb}&key={dest['key']}"
        self.assertEqual(self.j("GET", link)[1]["at"], 1)
        self.app.delete_page(nb, 1)
        self.assertEqual(self.j("GET", link)[0], 404)
        self.assertEqual(json.loads(self.app.load_page("scratch", 0))["ai"][0]["text"], self.answer["text"])
        self.assertNotEqual(self.place()[1]["key"], dest["key"])

    def test_message_and_red_ink_use_the_authors_conversation(self):
        self.j("POST", "/bridge/hello", {"sid": "B", "label": "别人", "cwd": self.tmp.name})
        _, dest = self.place()
        nb = dest["nb"]
        self.app.bind_target(nb, "B")
        entry, = self.app.take_pending(nb, 0)
        item, = entry["items"]
        item.update(author=self.author, t=10, spread={"x": 25, "y": 100, "w": 220, "h": 250,
                    "rows": [{"y": 0, "h": 29, "w": 200, "t": "一共六斤。"},
                             {"y": 150, "h": 29, "w": 70, "tex": "2+4=6"}]})
        strokes = [ts.stroke("red", 100, 30, 110, red=True), ts.stroke("gap", 250, 30, 175, red=True)]
        self.put_page(0, strokes, nb, [item])
        body = ts.send_payload(nb=nb)
        body.update(key=dest["key"], groups=[dict(body["groups"][0], id=f"g{i}", red=True, ids=[s["id"]])
                                            for i, s in enumerate(strokes, 1)])
        st, res = self.j("POST", "/api/send", body)
        self.assertEqual(st, 200, res)
        self.assertEqual(res["target"], "A")
        message = (self.app.data / "submissions" / res["id"] / "message.txt").read_text("utf-8")
        self.assertIn("你自己对《草稿本》第 1 页「收成多少？」的回答全文，我在上面批注", message)
        self.assertIn("写在蓝字批注「一共六斤。」上", message)
        self.assertNotIn("note_on", self.app.load_submission(res["id"])["groups"][1])
        _, scan, _ = self.app.scan(nb, page_nos=[1], target="B")
        self.assertIn("另一个对话对《草稿本》第 1 页「收成多少？」的回答全文", scan)
