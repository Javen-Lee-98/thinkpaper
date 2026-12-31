"""文档原地更新（换版）以后，交稿、回写按页的键找对那一页（C19 / V2，2026-12-20，服务这一侧）。

《产品定义》177：平板取一页文档页时记下这本当时更新过几次（gen），交稿、取 Claude 的回答时带回来；文档在那之后更新过，
服务按每次更新记下的新旧页对照（history.json 的 map，App.key_now）把键换成新版里的再用。换不过来的（那一页在新版里没了、
那次更新没记对照、gen 比现在还大）不交、不写，明确报错。不带 gen 的旧请求完全照旧。

这里的书都是三页的幻灯片 ABC（每页一行字），换版成 XABC（前面插一页：原来的 p0001 变成 p0002，p0001 给了 A）等。
用户在 B 页（原来的第 2 页、p0001）写字、交稿；断言交给 AI 的是 B 的原文、交稿记录里是 B 的键、回写落在 B 页的待取队列里。

    .venv\\Scripts\\python.exe -m unittest tests.test_revision_keys
"""
import json
import shutil
import sys
import threading
import time
import unittest
import urllib.parse
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_prep_golden as fx  # noqa: E402
from test_server import make_slides  # noqa: E402
from test_bookrev import SLIDES  # noqa: E402

import server  # noqa: E402

# 三页里的原文：哪一页的字出现在消息里，就是交了哪一页
TEXT = {"A": "weekend trip", "B": "travel budget"}  # SLIDES 里 A、B 两页的原文
CROP = dict(x0=0, y0=0, x1=1000, y1=700, scale=1, w=1000, h=700)
MARK = "SYNTHETIC B"


class Base(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.rig = fx.Rig(stack)
        self.app = self.rig.app
        self.src = self.rig.tmp / "source" / "example.pdf"
        self.src.parent.mkdir()
        make_slides(self.src, [SLIDES[k] for k in "ABC"])
        self.nb = self.app.import_document(self.src)

    # -- 造数据

    def ink(self, i, tag="k", nb=None, red=True):
        """第 i 页写一行黑字、一行红笔问题；返回笔迹。"""
        strokes = fx.word(tag, fx.T0, 150, 300, 20, 4) + (fx.word(tag + "q", fx.T0 + 60_000, 150, 360, 20, 3, red=True) if red else [])
        self.rig.put_page(i, strokes, nb or self.nb)
        return strokes

    def update(self, letters, src=None):
        """原文件换成 letters 这几页，原地更新（src：换成另一个文件，书跟着改名）。返回现在的本子 id。"""
        path = src or self.src
        make_slides(path, [SLIDES[k] for k in letters])
        return self.app.update_document(self.nb, src=str(path) if src else None)["id"]

    def then_update(self, name, letters="XABC", before=False):
        """把 app 上的方法 name 包一层：第一次调时先（before）或调完以后换版 letters。返回 mock 的上下文。"""
        real, once = getattr(self.app, name), []

        def wrapped(*a, **k):
            if before and not once:
                once.append(1)
                self.update(letters)
            out = real(*a, **k)
            if not before and not once:
                once.append(1)
                self.update(letters)
            return out
        return mock.patch.object(self.app, name, side_effect=wrapped)

    def req(self, strokes, page, key, gen=None, nb=None):
        r = fx.payload(strokes, CROP, nb=nb or self.nb, page=page, key=key)
        if gen is not None:
            r["gen"] = gen
        return r

    def folder(self, sub):
        return self.app.data / "submissions" / sub

    def meta(self, sub):
        return json.loads((self.folder(sub) / "meta.json").read_text("utf-8"))

    def subs(self):
        return sorted(p.name for p in (self.app.data / "submissions").iterdir())

    def red(self, meta, page=None):
        groups = meta["pages"][page]["gx"] if page else {g["id"]: g for g in meta["groups"]}
        return next(g for g, x in groups.items() if x.get("red"))

    def deliver(self, sub):
        code, got = self.rig.j("GET", "/bridge/poll?sid=A&ack=1")
        self.assertEqual(code, 200)
        self.assertEqual(got["submission"]["id"], sub)
        self.rig.j("POST", "/bridge/ack", {"sid": "A", "id": sub})

    def reply(self, sub, anchor, sid="A", page=None):
        body = {"sid": sid, "submission": sub, "items": [{"type": "note", "anchor": anchor, "text": MARK}]}
        if page is not None:
            body["page"] = page
        return self.rig.j("POST", "/bridge/reply", body)

    def landed(self, sub, nb=None):
        """这次投递的回写在现在这一版的哪几页的待取队列里（按平板现在的取法：新键、新 gen）。"""
        nb = nb or self.app.current_nb(self.nb)
        hits = []
        for i in range(len(self.app.layout_of(nb).pages)):
            key, gen, _ = self.app.page_for_tablet(nb, i)
            q = urllib.parse.urlencode(dict(nb=nb, i=i, key=key, **({} if gen is None else {"gen": gen})))
            code, items = self.rig.j("GET", "/api/pending?" + q)
            self.assertEqual(code, 200)
            if any(e.get("req") == sub for e in items):
                hits.append(key)
        return hits

    def text_of(self, sub):
        return (self.folder(sub) / "message.txt").read_text("utf-8")

    def assert_b(self, sub, key):
        """交给 AI 的是 B 的原文，记录里是 B 现在的键。"""
        msg, meta = self.text_of(sub), self.meta(sub)
        self.assertIn(TEXT["B"], msg)
        self.assertNotIn(TEXT["A"], msg)
        self.assertEqual(meta["page_key"], key)

    def assert_refused(self, code, res, before):
        self.assertEqual(code, 410, res)
        self.assertTrue(res.get("pageGone") and res.get("bookChanged"), res)
        self.assertIn("更新", res["error"])
        self.assertEqual(self.subs(), before, "报错时不留交稿文件夹")


class SendAfterUpdate(Base):
    """交稿前换版：平板带着旧键和旧 gen 交。"""

    def test_send_old_key_with_gen_gets_b(self):
        strokes = self.ink(1)
        key, gen, _ = self.app.page_for_tablet(self.nb, 1)
        self.update("XABC")
        sub, _ = self.rig.send("/api/send", self.req(strokes, 1, key, gen))
        self.assert_b(sub, "p0002")
        meta = self.meta(sub)
        self.assertEqual(meta["page_gen"], 1)
        self.assertEqual(meta["page"], 2)
        self.assertNotIn("gen", meta)  # 平板带来的 gen 不漏进交稿记录
        start = json.loads((self.folder(sub) / "inputs.json").read_text("utf-8"))["start"]
        self.assertNotIn("gen", start)
        sent = {x for g in meta["groups"] for x in g.get("ids", [])}
        self.assertEqual(sent, {s["id"] for s in strokes})

    def test_snapshot_old_key_with_gen_gets_b(self):
        strokes = self.ink(1)
        self.update("XABC")
        slot = {"sid": "A", "done": threading.Event()}
        self.app.bridge.snapshots["r1"] = slot
        body = dict(self.req(strokes, 1, "p0001", 0), rid="r1", target="")
        code, res = self.rig.j("POST", "/api/snapshot", body)
        self.assertEqual(code, 200, res)
        self.assertIsNone(slot.get("error"))
        self.assert_b(slot["result"][0], "p0002")

    def test_snapshot_of_gone_page_tells_ai(self):
        strokes = self.ink(1)
        self.update("AC")
        slot = {"sid": "A", "done": threading.Event()}
        self.app.bridge.snapshots["r1"] = slot
        before = self.subs()
        code, res = self.rig.j("POST", "/api/snapshot", dict(self.req(strokes, 1, "p0001", 0), rid="r1", target=""))
        self.assertEqual(code, 200, res)  # 平板这边照旧回 ok；话交给 ink_snapshot 回给 AI
        self.assertEqual(slot["error"], server.SNAPSHOT_BOOK_CHANGED)
        self.assertNotIn("result", slot)
        self.assertEqual(self.subs(), before)

    def test_delete_and_two_updates(self):
        strokes = self.ink(1)
        self.update("BC")  # 删了 A：B 成了第 1 页（p0000）
        sub, _ = self.rig.send("/api/send", self.req(strokes, 1, "p0001", 0))
        self.assert_b(sub, "p0000")
        self.update("XBC")
        self.update("YXBC")  # 又插了两次：B 现在是 p0002，从 gen 0 一次次换过去
        sub, _ = self.rig.send("/api/send", self.req(strokes, 1, "p0001", 0))
        self.assert_b(sub, "p0002")
        self.assertEqual(self.meta(sub)["page_gen"], 3)

    def test_rename_follows_new_name(self):
        strokes = self.ink(1)
        old = self.nb
        nb = self.update("XABC", src=self.src.with_name("example-v2.pdf"))
        self.assertNotEqual(nb, old)
        sub, _ = self.rig.send("/api/send", self.req(strokes, 1, "p0001", 0, nb=old))
        self.assert_b(sub, "p0002")
        self.assertEqual(self.meta(sub)["nb"], nb)

    def test_gone_page_is_refused(self):
        strokes = self.ink(1)
        self.update("AC")  # 新版里没有 B
        before = self.subs()
        code, res = self.rig.j("POST", "/api/send", self.req(strokes, 1, "p0001", 0))
        self.assert_refused(code, res, before)

    def test_missing_map_is_refused(self):
        strokes = self.ink(1)
        self.update("XABC")
        f = self.app._nb_dir(self.nb) / "history.json"
        hist = json.loads(f.read_text("utf-8"))
        hist[-1].pop("map")  # 那次更新没记新旧页对照（2026-11-17 以前的更新）
        f.write_text(json.dumps(hist), "utf-8")
        before = self.subs()
        code, res = self.rig.j("POST", "/api/send", self.req(strokes, 1, "p0001", 0))
        self.assert_refused(code, res, before)

    def test_future_gen_is_refused(self):
        strokes = self.ink(1)
        before = self.subs()
        code, res = self.rig.j("POST", "/api/send", self.req(strokes, 1, "p0001", 5))
        self.assert_refused(code, res, before)

    def test_update_while_packing_is_refused(self):
        """交的那几秒里正好换版（服务已经按旧版读了页、在出包）：不交，交稿文件夹清掉。"""
        strokes = self.ink(1)
        real = self.app.vocab_for
        once = []

        def vocab_then_update(*a, **k):
            if not once:
                once.append(1)
                self.update("XABC")
            return real(*a, **k)

        before = self.subs()
        with mock.patch.object(self.app, "vocab_for", side_effect=vocab_then_update):
            code, res = self.rig.j("POST", "/api/send", self.req(strokes, 1, "p0001", 0))
        self.assert_refused(code, res, before)
        self.assertEqual(self.app.bridge.queues.get("A") or [], [])

    def test_update_between_finding_and_reading_is_refused(self):
        """按旧版换好键、找好第几页以后、读页以前又换了版：收齐时核对不上，不交（不会按旧的第几页读到 A）。"""
        strokes = self.ink(1)
        before = self.subs()
        with self.then_update("tablet_page"):
            code, res = self.rig.j("POST", "/api/send", self.req(strokes, 1, "p0001", 0))
        self.assert_refused(code, res, before)

    def test_update_before_enqueue_is_refused(self):
        """记录写好以后、入队以前换了版：不入队，交稿文件夹清掉，owed 里不留这次的行。"""
        strokes = self.ink(1)
        before = self.subs()
        with self.then_update("save_submission"):
            code, res = self.rig.j("POST", "/api/send", self.req(strokes, 1, "p0001", 0))
        self.assert_refused(code, res, before)
        self.assertEqual(self.app.bridge.queues.get("A") or [], [])
        owed = self.app.data / "owed.json"
        self.assertFalse(owed.exists() and json.loads(owed.read_text("utf-8")))

    def test_retarget_after_update_rewrites_record(self):
        """交出去还没被取走、换了版，再把这本改发给另一个对话：记录里的键、版本一起换到现在的，消息说的是第 3 页。"""
        strokes = self.ink(1)
        self.app.bind_target(self.nb, "A")
        sub, _ = self.rig.send("/api/send", self.req(strokes, 1, "p0001", 0))
        self.update("XABC")
        code, _ = self.rig.j("POST", "/bridge/hello", {"sid": "B2", "label": "OTHER", "cwd": str(self.rig.tmp / "project"), "lang": "zh"})
        self.assertEqual(code, 200)
        self.app.bind_target(self.nb, "B2")
        self.assertIn(sub, self.app.bridge.queues.get("B2") or [])
        meta = self.meta(sub)
        self.assertEqual((meta["target"], meta["page"], meta["page_key"], meta["page_gen"]), ("B2", 2, "p0002", 1))
        self.assertIn("第 3 页", self.text_of(sub))

    def test_old_request_without_gen_is_unchanged(self):
        """不带 gen 的旧请求照旧：服务不替它猜版本，按键在新版里找（177 末句）。"""
        strokes = self.ink(1)
        self.update("XABC")
        sub, _ = self.rig.send("/api/send", self.req(strokes, 1, "p0001"))
        msg, meta = self.text_of(sub), self.meta(sub)
        self.assertIn(TEXT["A"], msg)
        self.assertEqual(meta["page_key"], "p0001")
        self.assertEqual(meta["page_gen"], 1)  # 记的是服务找页那一刻的版本：回写跟得上

    def test_new_send_does_not_replace_other_pages_round(self):
        """B 页那一笔还排着、没被取走时换版：A 页（现在的 p0001）再交，不把 B 页那一笔当成同一页的旧稿顶掉。"""
        strokes = self.ink(1)
        sub_b, _ = self.rig.send("/api/send", self.req(strokes, 1, "p0001", 0))
        self.update("XABC")
        a = self.ink(1, tag="a")  # 新版第 2 页是 A
        _, res = self.rig.send("/api/send", self.req(a, 1, "p0001", 1))
        self.assertEqual(res["replaced"], 0)
        self.assertIn(sub_b, self.app.bridge.queues["A"])


class ReplyAfterUpdate(Base):
    """交出去以后换版：回写落在 B 页现在的键上。"""

    def send_b(self):
        strokes = self.ink(1)
        sub, _ = self.rig.send("/api/send", self.req(strokes, 1, "p0001", 0))
        self.deliver(sub)
        return sub, self.red(self.meta(sub))

    def test_update_between_delivery_and_reply(self):
        sub, red = self.send_b()
        self.update("XABC")
        code, res = self.reply(sub, red)
        self.assertEqual(code, 200, res)
        self.assertEqual(self.landed(sub), ["p0002"])

    def test_update_after_reply_still_b(self):
        sub, red = self.send_b()
        code, res = self.reply(sub, red)
        self.assertEqual(code, 200, res)
        self.update("XABC")
        self.assertEqual(self.landed(sub), ["p0002"])

    def test_update_while_replying(self):
        """回写已经按旧版找好了页、还没放进待取队列时换版：放进去之前再按记录换一次。"""
        sub, red = self.send_b()
        real = self.app.which_answers
        once = []

        def answers_then_update(*a, **k):
            if not once:
                once.append(1)
                self.update("XABC")
            return real(*a, **k)

        with mock.patch.object(self.app, "which_answers", side_effect=answers_then_update):
            code, res = self.reply(sub, red)
        self.assertEqual(code, 200, res)
        self.assertEqual(self.landed(sub), ["p0002"])

    def test_twice_and_rename(self):
        sub, red = self.send_b()
        self.update("XABC")
        nb = self.update("YXABC", src=self.src.with_name("example-v3.pdf"))
        code, res = self.reply(sub, red)
        self.assertEqual(code, 200, res)
        self.assertEqual(self.landed(sub, nb), ["p0003"])

    def test_gone_page_reply_is_refused(self):
        sub, red = self.send_b()
        self.update("AC")
        code, res = self.reply(sub, red)
        self.assertEqual(code, 410, res)
        self.assertIn("更新", res["error"])
        self.assertNotIn("unsure", res)
        self.assertEqual(self.landed(sub), [])

    def test_gone_page_reply_in_english(self):
        sub, red = self.send_b()
        code, _ = self.rig.j("POST", "/bridge/hello", {"sid": "E", "label": "EN", "cwd": str(self.rig.tmp / "project"), "lang": "en"})
        self.assertEqual(code, 200)
        self.update("AC")
        code, res = self.reply(sub, red, sid="E")
        self.assertEqual(code, 410, res)
        self.assertNotIn("unsure", res)
        self.assertRegex(res["error"], r"new version")
        self.assertNotRegex(res["error"], r"[一-鿿]")
        self.assertEqual(self.landed(sub), [])

    def test_reply_to_current_page_follows_update(self):
        """没指定投递、写到「平板当前那一页」：平板报位置以后换了版，按它报的那一页找。"""
        self.ink(1)
        code, _ = self.rig.j("POST", "/api/where", {"nb": self.nb, "page": 1, "key": "p0001"})
        self.assertEqual(code, 200)
        self.update("XABC")
        code, res = self.rig.j("POST", "/bridge/reply", {"sid": "A", "items": [
            {"type": "note", "box": [100, 100, 300, 160], "text": MARK}]})
        self.assertEqual(code, 200, res)
        nb, hits = self.nb, []
        for i in range(4):
            key, gen, _ = self.app.page_for_tablet(nb, i)
            q = urllib.parse.urlencode(dict(nb=nb, i=i, key=key, gen=gen))
            _, items = self.rig.j("GET", "/api/pending?" + q)
            if any(it.get("text") == MARK for e in items for it in e["items"]):
                hits.append(key)
        self.assertEqual(hits, ["p0002"])

    def test_read_options_follow_update(self):
        sub, red = self.send_b()
        self.update("XABC")
        code, res = self.rig.j("POST", "/api/read-options", {"req": sub, "nb": self.nb, "key": "p0002", "anchor": red, "text": ""})
        self.assertEqual(code, 200, res)
        code, other = self.rig.j("POST", "/api/read-options", {"req": sub, "nb": self.nb, "key": "p0001", "anchor": red, "text": ""})
        self.assertEqual(code, 200, other)
        self.assertTrue(res["options"], res)  # B 页（新键）认得这次交稿的组
        self.assertFalse(other["options"], other)  # A 页（旧键现在给了 A）不认


class ScanAfterUpdate(Base):
    """几页一起交（/api/send-all，记录 kind=scan，每页一个 key）。"""

    def test_reply_by_page_after_update(self):
        self.ink(1)
        code, res = self.rig.j("POST", "/api/send-all", {"nb": self.nb, "target": "A", "key": "p0001", "gen": 0})
        self.assertEqual(code, 200, res)
        sub = res["id"]
        meta = self.meta(sub)
        self.assertEqual(meta["page_gen"], 0)
        self.assertNotIn("gen", meta)
        self.deliver(sub)
        self.update("XABC")
        code, rep = self.reply(sub, self.red(meta, "2"), page=2)
        self.assertEqual(code, 200, rep)
        self.assertEqual(self.landed(sub), ["p0002"])

    def test_skip_keys_and_viewport_follow_update(self):
        self.ink(0, tag="a")
        self.ink(1)
        self.update("XABC")
        # 平板还拿着旧版：眼前是 A（旧 p0000），B（旧 p0001）这次不带
        code, res = self.rig.j("POST", "/api/send-all", {"nb": self.nb, "target": "A", "key": "p0000", "gen": 0,
                                                          "skip_keys": ["p0001"]})
        self.assertEqual(code, 200, res)
        self.assertEqual(res["keys"], ["p0001"])  # 只交了 A（新版的 p0001）
        self.assertEqual(self.meta(res["id"])["page_gen"], 1)

    def test_update_right_after_scan_still_sends(self):
        """几页一起交：记录写好、记过账以后才换版，照常交出去，回写按记录里的版本落在 B。"""
        self.ink(1)
        with self.then_update("scan"):
            code, res = self.rig.j("POST", "/api/send-all", {"nb": self.nb, "target": "A", "key": "p0001", "gen": 0})
        self.assertEqual(code, 200, res)
        sub = res["id"]
        self.deliver(sub)
        code, rep = self.reply(sub, self.red(self.meta(sub), "2"), page=2)
        self.assertEqual(code, 200, rep)
        self.assertEqual(self.landed(sub), ["p0002"])

    def test_update_during_ai_scan_is_refused(self):
        """AI 自己取的整本检测（ink_scan），检测的那几秒里换版：不交，给 AI 的话说再调一次。"""
        self.ink(1)
        before = self.subs()
        with self.then_update("vocab_for", before=True):
            code, res = self.rig.j("POST", "/bridge/scan", {"sid": "A", "nb": "example"})
        self.assertEqual(code, 410, res)
        self.assertEqual(res["error"], server.SCAN_BOOK_CHANGED)
        self.assertEqual(self.subs(), before)

    def test_gone_viewport_is_refused(self):
        self.ink(0, tag="a")
        self.ink(1)
        self.update("AC")
        before = self.subs()
        code, res = self.rig.j("POST", "/api/send-all", {"nb": self.nb, "target": "A", "key": "p0001", "gen": 0})
        self.assert_refused(code, res, before)


class RedoAfterUpdate(Base):
    """卡片上的「再短点」「展开讲」（/api/redo）。"""

    def setUp(self):
        super().setUp()
        card = {"type": "write", "id": "ans1", "n": 1, "at": [600, 400], "q": "预算多少", "text": "B 页的长回答，讲预算。"}
        self.rig.put_page(1, fx.word("k", fx.T0, 150, 300, 20, 4), self.nb, ai=[card])

    def redo(self, key, gen=None, page=1):
        body = {"nb": self.nb, "page": page, "key": key, "id": "ans1", "want": "brief", "target": "A"}
        if gen is not None:
            body["gen"] = gen
        return self.rig.j("POST", "/api/redo", body)

    def test_redo_after_update_lands_on_card(self):
        code, res = self.redo("p0001", 0)
        self.assertEqual(code, 200, res)
        sub = res["id"]
        self.assertEqual(self.meta(sub)["page_gen"], 0)
        self.deliver(sub)
        self.update("XABC")
        code, rep = self.rig.j("POST", "/bridge/reply", {"sid": "A", "submission": sub,
                                                          "items": [{"type": "write", "card": 1, "text": "短一点的回答。"}]})
        self.assertEqual(code, 200, rep)
        self.assertEqual(self.landed(sub), ["p0002"])

    def test_update_between_finding_and_reading_is_refused(self):
        before = self.subs()
        with self.then_update("tablet_page"):
            code, res = self.redo("p0001", 0)
        self.assert_refused(code, res, before)

    def test_redo_with_old_key_finds_card(self):
        self.update("XABC")
        code, res = self.redo("p0001", 0)
        self.assertEqual(code, 200, res)
        meta = self.meta(res["id"])
        self.assertEqual((meta["page_key"], meta["page_gen"], meta["page"]), ("p0002", 1, 2))


class ConfirmAfterUpdate(Base):
    """确认卡片（/bridge/confirm）挂着的时候换版。"""

    def ask(self):
        strokes = self.ink(1)
        sub, _ = self.rig.send("/api/send", self.req(strokes, 1, "p0001", 0))
        self.deliver(sub)
        red = self.red(self.meta(sub))
        guess = "预算"
        code, res = self.rig.j("POST", "/bridge/confirm", {"sid": "A", "submission": sub,
                                                            "questions": [{"anchor": red, "guess": guess}]})
        self.assertEqual(code, 200, res)
        return sub, res["id"], guess

    def test_answer_lands_on_b_and_late_meta(self):
        sub, cid, guess = self.ask()
        code, res = self.rig.j("POST", "/bridge/confirm-wait", {"id": cid, "wait": 0, "last": True})
        self.assertEqual(code, 200, res)
        self.update("XABC")
        self.assertEqual(self.app.bridge.confirms[cid]["key"], "p0002")
        before = set(self.subs())
        code, res = self.rig.j("POST", "/api/confirm-answer", {"id": cid, "answers": [{"text": guess}]})
        self.assertEqual(code, 200, res)
        self.assertEqual(self.landed(sub), ["p0002"])
        late = [s for s in self.subs() if s not in before]
        self.assertEqual(len(late), 1)
        meta = self.meta(late[0])
        self.assertEqual((meta["page_key"], meta.get("page_gen")), ("p0002", 1))

    def test_answer_after_update_with_rename(self):
        sub, cid, guess = self.ask()
        nb = self.update("XABC", src=self.src.with_name("example-v2.pdf"))
        code, cards = self.rig.j("GET", "/api/confirms")
        self.assertEqual(code, 200, cards)
        card = next(c for c in cards if c["id"] == cid)
        self.assertEqual((card["nb"], card["page"]), (nb, 2))
        code, res = self.rig.j("POST", "/api/confirm-answer", {"id": cid, "answers": [{"text": guess}]})
        self.assertEqual(code, 200, res)
        self.assertEqual(self.landed(sub, nb), ["p0002"])

    def test_card_on_gone_page_is_withdrawn(self):
        sub, cid, guess = self.ask()
        self.update("AC")
        code, res = self.rig.j("POST", "/bridge/confirm-wait", {"id": cid, "wait": 0})
        self.assertEqual(code, 200, res)
        self.assertTrue(res.get("gone"), res)
        self.assertIn("新版", res["text"])
        code, res = self.rig.j("POST", "/api/confirm-answer", {"id": cid, "answers": [{"text": guess}]})
        self.assertEqual(code, 404, res)
        self.assertEqual(self.landed(sub), [])


class AskAfterUpdate(Base):
    """问话卡片（/bridge/ask）挂着的时候换版：卡片不挂页，晚到的回答照常成一条新消息，不写到哪一页上。"""

    def test_late_answer_after_update(self):
        self.app.bridge.tablet_seen = time.time()
        code, res = self.rig.j("POST", "/bridge/ask", {"sid": "A", "question": "哪个？", "options": ["甲", "乙"]})
        self.assertEqual(code, 200, res)
        cid = res["id"]
        code, res = self.rig.j("POST", "/bridge/ask-wait", {"id": cid, "wait": 0, "last": True})
        self.assertEqual(code, 200, res)
        self.update("XABC")
        before = set(self.subs())
        code, res = self.rig.j("POST", "/api/ask-answer", {"id": cid, "choice": "甲"})
        self.assertEqual(code, 200, res)
        late = [s for s in self.subs() if s not in before]
        self.assertEqual(len(late), 1)
        self.assertIn("甲", self.text_of(late[0]))
        self.assertFalse((self.folder(late[0]) / "meta.json").exists(), "问话卡片的回答不带页")
        self.assertEqual(self.landed(late[0]), [])


class EnglishSentences(unittest.TestCase):
    def test_new_errors_have_english(self):
        for zh in (server.RECORD_PAGE_GONE, server.SNAPSHOT_BOOK_CHANGED, server.SCAN_BOOK_CHANGED):
            with self.subTest(zh=zh):
                en = server.bridge_error(zh, "en")
                self.assertNotRegex(en, r"[一-鿿]")


class OwedAfterUpdate(Base):
    def test_owed_rows_follow_update(self):
        self.app.record_owed("sub1", "A", self.nb, [{"s": "s1", "ref": "r1", "key": "p0001"},
                                                     {"s": "s2", "ref": "r2", "key": "p0002"}])
        self.update("XAB")  # B 到了 p0002，C 没了
        rows = json.loads((self.app.data / "owed.json").read_text("utf-8"))
        self.assertEqual([(r["ref"], r["key"]) for r in rows], [("r1", "p0002")])


class Unchanged(Base):
    """没换过版的交稿：交稿记录只有文档页多一个 page_gen；空白本子一个字都不变。"""

    def test_scratch_record_has_no_new_field(self):
        strokes = fx.word("k", fx.T0, 150, 300, 20, 4)
        self.rig.put_page(0, strokes)
        sub, _ = self.rig.send("/api/send", fx.payload(strokes, CROP, key="p0000"))
        meta = self.meta(sub)
        self.assertNotIn("page_gen", meta)
        self.assertNotIn("gen", meta)

    def test_book_record_has_page_gen(self):
        strokes = self.ink(1)
        sub, _ = self.rig.send("/api/send", self.req(strokes, 1, "p0001", 0))
        meta = self.meta(sub)
        self.assertEqual(meta["page_gen"], 0)
        self.assertEqual(list(meta).index("page_gen"), list(meta).index("page_key") + 1)
        self.assert_b(sub, "p0001")

# 下面两条是独立审查（2026-12-20，review\test_review_c19.py）查出的，带队照它修了以后收进来

class RenameQueueAfterUpdate(Base):
    """换版带改名以后，同一页再交：还排着的旧稿要被顶掉（rename_book 把排着的单页投递的本子名跟着改）。"""

    def test_rename_replaces(self):
        b = self.ink(1)
        sub_b, _ = self.rig.send("/api/send", self.req(b, 1, "p0001", 0))
        nb = self.update("XABC", src=self.src.with_name("example-v2.pdf"))
        self.assertNotEqual(nb, self.nb)
        _, res = self.rig.send("/api/send", self.req(b, 1, "p0001", 0))
        self.assertEqual(res["replaced"], 1, "换版带改名后同一页再交，旧稿没被顶掉：AI 会收到同一页的两份")
        self.assertNotIn(sub_b, self.app.bridge.queues["A"])


class NumberReadsRace(Base):
    """单页交：读完页、还没给旧更正补段号以前换了版——补号写进了按旧键找到的那一页（新版里是 A）。"""

    def test_number_reads_not_other_page(self):
        fix_b = {"id": "rb", "text": "预算", "fix": {"id": "fb", "at": 1}}
        fix_a = {"id": "ra", "text": "周末", "fix": {"id": "fa", "at": 1}}
        b = fx.word("k", fx.T0, 150, 300, 20, 4) + fx.word("kq", fx.T0 + 60_000, 150, 360, 20, 3, red=True)
        self.rig.put_page(0, fx.word("a", fx.T0, 150, 300, 20, 2), self.nb, reads=[fix_a])  # A：p0000
        self.rig.put_page(1, b, self.nb, reads=[fix_b])                                     # B：p0001
        self.update("XABC")                # 先换一次，A = p0001、B = p0002（让 A 占上旧 B 的键）
        # 平板拿着 gen 1 的 B（p0002）交；交的过程中（补号以前）再换一次 YXABC：p0002 变成 A
        a_file = self.app._key_file(self.nb, "p0002")
        with self.then_update("number_submitted_reads", letters="YXABC", before=True):
            code, res = self.rig.j("POST", "/api/send", self.req(b, 2, "p0002", 1))
        a_now = json.loads(self.app._key_file(self.nb, "p0002").read_text("utf-8"))
        print("\n[补号] 交稿回话：", code, res.get("error") if isinstance(res, dict) else res)
        print("[补号] 现在的 p0002 是哪一页的字：", [r.get("text") for r in a_now.get("reads") or []], "pid：", [r.get("pid") for r in a_now.get("reads") or []])
        self.assertTrue(any(r.get("text") == "周末" for r in a_now["reads"]), "p0002 应当是 A")
        self.assertFalse(any(r.get("pid") for r in a_now["reads"]), "交 B 被拒了，却给 A 的旧更正补了段号（写到了别的页）")



if __name__ == "__main__":
    unittest.main()
