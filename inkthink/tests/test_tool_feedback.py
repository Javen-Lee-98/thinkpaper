"""工具回话说清楚，服务这一半（2026-12-15，修工具回话那批；任务书 tasks/2026-12-15-tool-feedback）。

服务和三家客户端的约定：/bridge/*（BRIDGE_HUMAN 以外）回的 error 是给 AI 看的整句，不含异常、库、系统报错的原文；
服务说不准这次请求做到了哪一步（没料到的异常，或动了状态以后才出的错）时带 unsure；/bridge/confirm 成功时可以带 note。
这里查：统一出错口（每个接 AI 的路由塞几种没料到的异常，中英两种对话）、参数先验再用、原文只进日志、动了状态以后的报错带 unsure、
补了下一步的几句、快照那一侧、确认卡片的框出纸（用户定的「出一半裁、全出不发」）。"""
import base64
import io
import json
import math
import re
import sys
import threading
import time
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fitz  # noqa: E402
from PIL import Image  # noqa: E402

import pages  # noqa: E402
import server  # noqa: E402
import test_server as ts  # noqa: E402
from keep import KeepError  # noqa: E402

HAN = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
UNEXPECTED_ZH = re.compile(r"草稿纸服务处理这次请求时出了没料到的错，原因记在服务的日志里（编号 ([0-9a-f]{6})）。")
UNEXPECTED_EN = re.compile(r".*\(ref ([0-9a-f]{6})\)\.")
LIBRARY = ("could not convert", "invalid literal", "Errno", "code=", "No such file", "系统找不到", "Traceback")


class FzErrorArgument(Exception):
    """仿 PyMuPDF 的 FzErrorArgument（继承 Exception，不是 ValueError）。"""


class Odd(Exception):
    pass


def unexpected():
    """几种没料到的异常，话里都带记号 MARK（每次新造一个，traceback 不叠在一起）。"""
    return [lambda: RuntimeError("MARK runtime"), lambda: OSError(2, "MARK 系统找不到指定的路径", "C:\\MARKDIR\\x.png"),
            lambda: ValueError("could not convert string to float: 'MARK'"), lambda: KeyError("MARKKEY"),
            lambda: FzErrorArgument("code=4: MARK Invalid bandwriter header dimensions/setup"), lambda: Odd("MARK odd"),
            lambda: ValueError("could not convert string to float: '四十五MARK'"), lambda: KeyError("草稿本MARK")]


class Base(unittest.TestCase):
    setUp = ts.HttpTest.setUp
    tearDown = ts.HttpTest.tearDown
    call = ts.HttpTest.call
    j = ts.HttpTest.j
    put_page = ts.HttpTest.put_page

    def hello(self, sid, lang="zh"):
        body = {"sid": sid, "label": "idea", "cwd": self.tmp.name, "lang": lang}
        self.assertEqual(self.j("POST", "/bridge/hello", body)[0], 200)

    def quiet(self):
        """服务打进日志的（标准输出、标准错误）收在这里：查原文进了日志，测试的输出也不被 traceback 刷屏。"""
        log = io.StringIO()
        for name in ("sys.stdout", "sys.stderr"):
            p = mock.patch(name, log)
            p.start()
            self.addCleanup(p.stop)
        return log

    def no_library_text(self, r):
        for word in LIBRARY + ("MARK",):
            self.assertNotIn(word, r["error"])

    def english(self, text):
        self.assertIsNone(HAN.search(text), text)


class UnifiedExitTest(Base):
    def test_every_ai_route_hides_library_text(self):
        """BRIDGE 里每一个接 AI 的路由塞几种没料到的异常：回 500、带 unsure，话里没有记号和原文；中文、英文对话各一遍；原文进了日志。"""
        self.hello("zh1", "zh")
        self.hello("en1", "en")
        log = self.quiet()
        routes = sorted(r for r in server.BRIDGE if r[1] not in server.BRIDGE_HUMAN)
        self.assertGreaterEqual(len(routes), 20)
        for make in unexpected():
            def boom(h, q, make=make):
                if h.command == "POST":
                    h.read_json()  # 和真的路由一样先读请求体：按里面的 sid 认是哪个对话
                raise make()
            with mock.patch.dict(server.BRIDGE, {r: boom for r in routes}):
                for method, path in routes:
                    for sid, lang in (("zh1", "zh"), ("en1", "en")):
                        with self.subTest(exc=repr(make()), path=path, lang=lang):
                            st, r = (self.j("GET", f"{path}?sid={sid}") if method == "GET"
                                     else self.j("POST", path, {"sid": sid}))
                            self.assertEqual(st, 500, r)
                            self.assertIs(r.get("unsure"), True, r)
                            self.no_library_text(r)
                            m = (UNEXPECTED_ZH if lang == "zh" else UNEXPECTED_EN).fullmatch(r["error"])
                            self.assertTrue(m, r["error"])
                            if lang == "en":
                                self.english(r["error"])
                            self.assertIn(f"[出错 {m[1]}]", log.getvalue())
        self.assertIn("MARK", log.getvalue())  # 原文只进日志

    def test_handwritten_errors_pass_through_without_unsure(self):
        """服务自己写的报错照原话（按对话的语言），不带 unsure；好几行的 raise 也认得出。"""
        self.hello("zh1", "zh")
        self.hello("en1", "en")
        st, r = self.j("POST", "/bridge/scan", {"sid": "en1", "nb": "nope"})
        self.assertEqual(st, 404, r)
        self.assertTrue(r["error"].startswith("There is no notebook called \"nope\""), r)
        self.assertNotIn("unsure", r)
        self.put_page(0, [ts.stroke("a", 1000, 100, 100)])
        self.j("POST", "/api/where", {"nb": "scratch", "page": 0})
        self.app.set_setting("scratch", "local", True)
        for sid, want in (("zh1", "这一页所在的那本只在本地"), ("en1", "The notebook this page is in is Local only")):
            st, r = self.j("POST", "/bridge/reply", {"sid": sid, "items": [{"type": "note", "text": "x", "box": [0, 0, 10, 10]}]})
            self.assertEqual(st, 400, r)
            self.assertTrue(r["error"].startswith(want), r)
            self.assertNotIn("unsure", r)

    def test_tablet_and_human_routes_unchanged(self):
        """平板的 /api/* 和本机管理页用的 /bridge/ 接口照旧：「服务器出错：原文」。"""
        self.quiet()

        def boom(h, q):
            raise RuntimeError("MARK")
        with mock.patch.dict(server.API, {("GET", "/api/config"): boom}), \
                mock.patch.dict(server.BRIDGE, {("GET", "/bridge/devices"): boom}):
            for path in ("/api/config", "/bridge/devices"):
                self.assertEqual(self.j("GET", path), (500, {"error": "服务器出错：MARK"}))


def caught(kind, fn, *args):
    """调 fn，返回它抛的 kind（traceback 留着：assertRaises 会把它去掉，said 要看）。"""
    try:
        fn(*args)
    except kind as e:
        return e
    raise AssertionError(f"没有抛 {kind.__name__}")


class SaidTest(unittest.TestCase):
    """server.said：哪些报错是服务自己写的（本目录的代码用 raise 抛、话里有中文）。"""

    def test_library_errors_echoing_chinese_are_not_said(self):
        e = caught(KeyError, server.say, "不存在的名字")  # globals()[name]：字典取键的 KeyError，不是 raise 语句
        self.assertIsNotNone(e.__traceback__)
        self.assertIsNone(server.said(e))
        h = SimpleNamespace(app=SimpleNamespace(bridge=SimpleNamespace(confirms={})))
        e = caught(ValueError, server.api_confirm_img, h, {"k": "四十五"})  # int() 的原话回显了中文
        self.assertIn("四十五", str(e))
        self.assertIsNone(server.said(e))
        self.assertIsNone(server.said(ValueError("没抛过的")))

    def test_handwritten_errors_are_said(self):
        app = mock.Mock(is_local=lambda nb: True)
        e = caught(ValueError, server.App.ensure_writable, app, "scratch", "这一页所在的那本", "往上写批注", "写")  # 好几行的 raise
        self.assertEqual(server.said(e), str(e))
        e = caught(KeyError, server.App.wait_card, SimpleNamespace(bridge=SimpleNamespace(asks={})), "x", 0)
        self.assertTrue(server.said(e).startswith("没有这张问话卡片"))  # KeyError 取参数，不是带引号的 repr


class ParamTest(Base):
    def test_numbers_are_checked_before_use(self):
        """先验再用：wait、page、pages、region 不对时回手写的 400（说清哪个参数），不是 float()、int() 的原话，不带 unsure。"""
        self.hello("zh1", "zh")
        self.quiet()
        self.app.bridge.tablet_seen = time.time()
        img = Path(self.tmp.name) / "a.png"
        fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 30), 0).save(str(img))
        self.put_page(0, [ts.stroke("a", 1000, 100, 100)])
        cases = [("/bridge/snapshot", {"sid": "zh1", "wait": "abc"}, "wait "),
                 ("/bridge/ask-wait", {"id": "x", "wait": "四十五"}, "wait "),
                 ("/bridge/edit-wait", {"id": "x", "wait": [1]}, "wait "),
                 ("/bridge/show", {"sid": "zh1", "path": str(img), "page": "abc"}, "page "),
                 ("/bridge/show", {"sid": "zh1", "path": str(img), "page": 2.5}, "page "),
                 ("/bridge/scan", {"sid": "zh1", "pages": ["x"]}, "pages "),
                 ("/bridge/scan", {"sid": "zh1", "pages": [1], "region": ["a", 2]}, "region ")]
        for path, body, word in cases:
            with self.subTest(path=path, body=body):
                st, r = self.j("POST", path, body)
                self.assertEqual(st, 400, r)
                self.assertTrue(r["error"].startswith(word), r)
                self.assertNotIn("unsure", r)
                self.no_library_text(r)
        self.assertEqual(self.app.boards(), [])  # page 不对：没留下新开的推送本子
        scan = self.j("POST", "/bridge/scan", {"sid": "zh1"})[1]
        c = self.j("POST", "/bridge/confirm", {"sid": "zh1", "submission": scan["id"], "questions": [{"anchor": "g1"}]})[1]
        st, r = self.j("POST", "/bridge/confirm-wait", {"id": c["id"], "wait": "abc"})
        self.assertEqual(st, 400, r)
        self.assertTrue(r["error"].startswith("wait "), r)
        st, _, raw = self.call("POST", "/bridge/reply", b"{bad")
        r = json.loads(raw)
        self.assertEqual(st, 400, r)
        self.assertEqual(r["error"], "请求的内容不是合法的 JSON")
        self.assertNotIn("unsure", r)

    def test_param_sentences_have_english(self):
        for msg in ("wait 要是一个数（等多少秒）", "请求的内容不是合法的 JSON",
                    "page 要是一个整数（PDF、Word、PPT 的第几页，或者文本文件的第几段 70 行，从 1 数）",
                    "pages 要是页码（从 1 起的整数）或页码的列表", "region 要是两个数 [y0, y1]（页面坐标）"):
            self.english(server.bridge_error(msg, "en"))


class CauseInLogTest(Base):
    """库、系统的原话只进日志，给 AI（和平板）的话里不带。"""

    def test_bad_figure(self):
        self.hello("zh1", "zh")
        self.hello("en1", "en")
        log = self.quiet()
        self.put_page(0, [ts.stroke("a", 1000, 100, 100)])
        self.j("POST", "/api/where", {"nb": "scratch", "page": 0})
        bad = Path(self.tmp.name) / "bad.png"
        bad.write_bytes(b"not an image at all")
        for sid in ("zh1", "en1"):
            st, r = self.j("POST", "/bridge/reply", {"sid": sid, "items": [{"type": "figure", "path": str(bad)}]})
            self.assertEqual(st, 400, r)
            self.no_library_text(r)
            self.assertIn(str(bad), r["error"])
            self.assertNotIn("unsure", r)
            if sid == "zh1":
                self.assertTrue(r["error"].startswith("打不开这张图："), r)
                self.assertIn("figure", r["error"])
            else:
                self.english(r["error"])
        self.assertIn("bad.png", log.getvalue())

    def test_office_output_goes_to_log(self):
        log = self.quiet()
        src = Path(self.tmp.name) / "a.docx"
        src.write_bytes(b"x")
        out = Path(self.tmp.name) / "a.pdf"
        ran = SimpleNamespace(stdout="", stderr="MARK Office 报错 C:\\secret\\x", returncode=1)
        with mock.patch.object(server.sys, "platform", "win32"), mock.patch.object(server, "office_pids", return_value=set()), \
                mock.patch.object(server, "find_soffice", return_value=None):
            for run in (mock.Mock(return_value=ran), mock.Mock(side_effect=OSError("MARK 拒绝访问"))):
                with self.subTest(run=run), mock.patch.object(server.subprocess, "run", run):
                    with self.assertRaises(ValueError) as cm:
                        server.convert_to_pdf(src, out)
                    msg = str(cm.exception)
                    self.assertTrue(msg.startswith("无法转为 PDF："), msg)
                    self.assertNotIn("MARK", msg)
                    self.assertNotIn("secret", msg)
                    self.english(server.bridge_error(msg, "en"))
        self.assertIn("MARK Office 报错", log.getvalue())
        self.assertIn("MARK 拒绝访问", log.getvalue())

    def edit(self, sid, path, mode):
        return self.j("POST", "/bridge/edit", {"sid": sid, "path": str(path), "mode": mode})

    def test_edit_backup_failures(self):
        self.hello("zh1", "zh")
        self.hello("en1", "en")
        log = self.quiet()
        doc = Path(self.tmp.name) / "doc.txt"
        doc.write_text("原文", "utf-8")
        fail = KeepError("无法写入备份（D:\\keep）：[Errno 28] MARK No space left on device")
        for sid in ("zh1", "en1"):
            with self.subTest(sid=sid):
                with mock.patch.object(self.app.keeper, "keep", side_effect=fail):
                    st, r = self.edit(sid, doc, "overwrite")       # 覆盖前没备份成：什么都没动
                    self.assertEqual(st, 400, r)
                    self.no_library_text(r)
                    self.assertNotIn("unsure", r)
                    st, r = self.edit(sid, doc, "saveas")          # 另存的新文件建好了、备份记录没写成：动了，带 unsure
                    self.assertEqual(st, 400, r)
                    self.no_library_text(r)
                    self.assertIs(r.get("unsure"), True, r)
                if sid == "en1":  # 新文件名里带着「改」（keep.next_name 起的名字），只查它后面那段
                    _, sep, rest = r["error"].partition(" has been created")
                    self.assertTrue(sep, r)
                    self.english(rest)
                else:
                    self.assertIn("已经建好", r["error"])
                with mock.patch.object(server.shutil, "copyfileobj", side_effect=OSError("MARK 磁盘坏了")):
                    st, r = self.edit(sid, doc, "saveas")          # 复制到一半出错：新文件删掉了，原文件没动
                    self.assertEqual(st, 400, r)
                    self.no_library_text(r)
                    self.assertNotIn("unsure", r)
                with mock.patch.object(server, "next_name", return_value=str(Path(self.tmp.name) / "no_such_dir" / "x.txt")):
                    st, r = self.edit(sid, doc, "saveas")          # 新文件建不起来
                    self.assertEqual(st, 400, r)
                    self.no_library_text(r)
                    self.assertNotIn("unsure", r)
                    if sid == "en1":
                        self.english(r["error"])
        self.assertIn("MARK No space left", log.getvalue())
        self.assertIn("MARK 磁盘坏了", log.getvalue())
        self.assertEqual(doc.read_text("utf-8"), "原文")


class UnsureTest(Base):
    """动了状态以后才出的错（服务自己写的话也算）带 unsure：客户端就不会对 AI 说「什么都没写」。"""

    def test_reply_error_after_writing_is_unsure(self):
        self.hello("zh1", "zh")
        self.quiet()
        self.put_page(0, [ts.stroke("a", 1000, 100, 100)])
        self.j("POST", "/api/where", {"nb": "scratch", "page": 0})
        later = lambda *a, **k: self.app.resolve_nb("nope", claude=True)  # noqa: E731 - 服务自己写的 KeyError
        with mock.patch.object(self.app, "reads_owed", side_effect=later):
            st, r = self.j("POST", "/bridge/reply", {"sid": "zh1", "items": [{"type": "note", "text": "x", "box": [0, 0, 10, 10]}]})
        self.assertEqual(st, 404, r)
        self.assertTrue(r["error"].startswith("没有叫「nope」的本子"), r)
        self.assertIs(r.get("unsure"), True, r)
        self.assertTrue(self.j("GET", "/api/pending?nb=scratch&i=0")[1])  # 确实写进去了

    def test_confirm_error_after_registering_is_unsure(self):
        self.hello("zh1", "zh")
        self.quiet()
        self.put_page(0, [ts.stroke("a", 1000, 100, 100)])
        scan = self.j("POST", "/bridge/scan", {"sid": "zh1"})[1]
        later = lambda *a, **k: self.app.resolve_nb("nope", claude=True)  # noqa: E731
        with mock.patch.object(self.app.bridge, "persist", side_effect=later):
            st, r = self.j("POST", "/bridge/confirm", {"sid": "zh1", "submission": scan["id"], "questions": [{"anchor": "g1"}]})
        self.assertEqual(st, 404, r)
        self.assertIs(r.get("unsure"), True, r)
        self.assertEqual(len(self.app.bridge.confirms), 1)

    def test_errors_before_any_change_are_not_unsure(self):
        self.hello("zh1", "zh")
        img = Path(self.tmp.name) / "none.png"
        for path, body in (("/bridge/show", {"sid": "zh1", "path": str(img)}), ("/bridge/import", {"sid": "zh1", "path": str(img)}),
                           ("/bridge/ask", {"sid": "zh1"}), ("/bridge/confirm", {"sid": "zh1", "questions": []})):
            st, r = self.j("POST", path, body)
            self.assertEqual(st, 400, r)
            self.assertNotIn("unsure", r)


class NextStepTest(Base):
    """只说了原因的几句补上下一步；英文跟着改。"""

    def test_sentences_say_what_to_do_next(self):
        self.hello("zh1", "zh")
        self.hello("en1", "en")
        missing = Path(self.tmp.name) / "none.pdf"
        self.app.bridge.tablet_seen = 0
        cases = [("/bridge/confirm-wait", {"id": "nope", "wait": 0}, 404, "没有这张确认卡片（", "重新发一张"),
                 ("/bridge/ask-wait", {"id": "nope", "wait": 0}, 404, "没有这张问话卡片（", "重新发一张"),
                 ("/bridge/edit-wait", {"id": "nope", "wait": 0}, 404, "没有这张问覆盖还是另存的卡片（", "ink_edit"),
                 ("/bridge/snapshot", {"wait": 1}, 400, "平板上没有打开草稿纸页面。", "ink_scan"),
                 ("/bridge/show", {"path": str(missing)}, 400, f"找不到文件：{missing}。", "完整路径"),
                 ("/bridge/import", {"path": str(missing)}, 400, f"找不到文件：{missing}。", "完整路径")]
        for path, body, status, head, step in cases:
            for sid in ("zh1", "en1"):
                with self.subTest(path=path, sid=sid):
                    st, r = self.j("POST", path, dict(body, sid=sid))
                    self.assertEqual(st, status, r)
                    self.assertNotIn("unsure", r)
                    if sid == "zh1":
                        self.assertTrue(r["error"].startswith(head), r)
                        self.assertIn(step, r["error"])
                    else:
                        self.english(r["error"])

    def test_snapshot_timeout_says_what_to_do(self):
        self.hello("zh1", "zh")
        self.hello("en1", "en")
        self.app.bridge.tablet_seen = time.time()
        for sid in ("zh1", "en1"):
            st, r = self.j("POST", "/bridge/snapshot", {"sid": sid, "wait": 0.2})
            self.assertEqual(st, 400, r)
            if sid == "zh1":
                self.assertTrue(r["error"].startswith("平板没有及时回应（页面可能在后台或已锁屏）。"), r)
                self.assertIn("ink_scan", r["error"])
            else:
                self.english(r["error"])


class SnapshotTest(Base):
    def test_processing_error_is_reported_quickly(self):
        """平板交回了这一页、服务处理它时出了没料到的错：很快回 500 + unsure（不等满时限再说「平板没有及时回应」），原文只进日志。"""
        self.hello("zh1", "zh")
        self.hello("en1", "en")
        log = self.quiet()
        self.put_page(0, [ts.stroke("a", 1000, 100, 100)])
        self.app.bridge.tablet_seen = time.time()
        for sid in ("zh1", "en1"):
            with self.subTest(sid=sid):
                self.j("GET", "/api/events?since=0&wait=0")
                seq, got = self.app.bridge.seq, {}

                def tablet():
                    d = self.j("GET", f"/api/events?since={seq}&wait=10")[1]
                    rid = [e for e in d["events"] if e["type"] == "snapshot"][0]["rid"]
                    got["status"] = self.call("POST", "/api/snapshot", dict(ts.send_payload(), rid=rid))[0]
                with mock.patch.object(self.app, "save_submission", side_effect=RuntimeError("MARK boom")):
                    th = threading.Thread(target=tablet)
                    th.start()
                    t0 = time.time()
                    st, r = self.j("POST", "/bridge/snapshot", {"sid": sid, "wait": 10})
                    th.join()
                self.assertLess(time.time() - t0, 6)
                self.assertEqual(st, 500, r)
                self.assertIs(r.get("unsure"), True, r)
                self.no_library_text(r)
                if sid == "zh1":
                    m = re.fullmatch(r"平板交回了这一页，但服务处理它时出了没料到的错，原因记在服务的日志里（编号 ([0-9a-f]{6})）。", r["error"])
                    self.assertTrue(m, r)
                    self.assertIn(f"[出错 {m[1]}]", log.getvalue())
                else:
                    self.english(r["error"])
                self.assertEqual(got["status"], 500)  # 平板那边照旧收到出错（不弹「AI 看了一眼」）
        self.assertIn("MARK boom", log.getvalue())


class ConfirmBoxTest(Base):
    """确认卡片的框（box）：4 个有限的数；按投递的 crop 换成页面坐标后和纸求交集：出一半裁、全出不发（用户 12-15 定）。"""

    def submit(self, scale=0.5, sid="A"):
        """草稿本第 1 页写两笔（g1 在上，g2 在下），整页按 scale 截图交上去，返回投递编号。"""
        strokes = [ts.stroke("a", 1000, 100, 100), ts.stroke("b", 90000, 100, 300)]
        self.put_page(0, strokes)
        ids = {gid: [s["id"] for s in ss] for gid, ss in pages.group_strokes(strokes)}
        groups = [dict(g, inSel=True, ids=ids.get(g["id"], [])) for g in pages.compute_groups(strokes)]
        w, h = round(1380 * scale), round(800 * scale)
        jpg = BytesIO()
        Image.new("RGB", (w, h), "white").save(jpg, "JPEG")
        body = dict(ts.send_payload(target=sid), groups=groups, sel={"x0": 0, "y0": 0, "x1": 1380, "y1": 800},
                    crop={"x0": 0, "y0": 0, "x1": 1380, "y1": 800, "w": w, "h": h, "scale": scale},
                    images={"crop": "data:image/jpeg;base64," + base64.b64encode(jpg.getvalue()).decode()})
        st, sent = self.j("POST", "/api/send", body)
        self.assertEqual(st, 200, sent)
        return sent["id"]

    def image_of(self, sub):
        meta = self.app.load_submission(sub)
        name = "overview.png" if meta.get("stitch") else "crop.jpg"
        with Image.open(self.app.data / "submissions" / sub / name) as im:
            return name, im.size

    def confirm(self, sid, sub, *questions):
        body = {"sid": sid, "questions": list(questions)}
        if sub:
            body["submission"] = sub
        return self.j("POST", "/bridge/confirm", body)

    def card(self, c):
        return self.app.bridge.confirms[c["id"]]

    def setUp(self):
        ts.HttpTest.setUp(self)
        self.hello("A", "zh")
        self.hello("E", "en")
        self.quiet()

    def test_box_on_a_scaled_image_maps_to_the_page(self):
        sub = self.submit(0.5)
        st, c = self.confirm("A", sub, {"box": [200, 50, 300, 100], "guess": "x"})
        self.assertEqual(st, 200, c)
        self.assertNotIn("note", c)
        q, = self.card(c)["questions"]
        self.assertEqual(q["bbox"], [400, 100, 600, 200])
        self.assertTrue(Path(q["img"]).is_file())
        st, c = self.confirm("A", sub, {"box": ["200", "50", "300", "100"]})  # 写成字符串的数也认
        self.assertEqual((st, self.card(c)["questions"][0]["bbox"]), (200, [400, 100, 600, 200]))

    def test_half_outside_the_paper_is_clipped(self):
        sub = self.submit(0.5)
        for sid in ("A", "E"):
            st, c = self.confirm(sid, sub, {"box": [-50, 20, 40, 60]})  # 页面坐标 [-100, 40, 80, 120]：左边出了纸
            self.assertEqual(st, 200, c)
            q, = self.card(c)["questions"]
            self.assertEqual(q["bbox"], [0, 40, 80, 120])  # 存进卡片的是裁过的
            self.assertTrue(Path(q["img"]).is_file())
            if sid == "A":
                self.assertIn("第 1 处的 box 有一部分在纸外", c["note"])
            else:
                self.english(c["note"])
                self.assertIn("item 1", c["note"])

    def test_whole_box_outside_is_refused_with_the_image_size(self):
        """AI 把页面坐标当成了截图的像素（用户在 Codex 里碰到的）：整个出纸，不发卡片，说清框按哪张图、多宽多高、什么单位算。"""
        sub = self.submit(0.5)
        name, (w, h) = self.image_of(sub)
        seq = self.app.bridge.seq
        for sid in ("A", "E"):
            st, r = self.confirm(sid, sub, {"box": [3000, 3000, 3100, 3050]})
            self.assertEqual(st, 400, r)
            self.assertNotIn("unsure", r)
            self.assertIn(name, r["error"])
            if sid == "A":
                self.assertTrue(r["error"].startswith("第 1 处的 box 整个在纸外"), r)
                self.assertIn(f"宽 {w}、高 {h}", r["error"])
                self.assertIn("像素", r["error"])
                self.assertIn("要重给 box 就照这个范围", r["error"])  # 改用 anchor 那句下一步在客户端的壳子里
            else:
                self.english(r["error"])
                self.assertIn(f"{w} wide and {h} high", r["error"])
        self.assertEqual(self.app.bridge.confirms, {})
        self.assertEqual(self.app.bridge.seq, seq)  # 没发事件给平板
        self.assertFalse(any((self.app.data / "confirms").glob("*.png")))

    def test_bad_numbers_and_flat_boxes_are_refused(self):
        sub = self.submit(0.5)
        for box, why in (([math.nan, 0, 10, 10], "不是 4 个有限的数"), ([0, 0, math.inf, 10], "不是 4 个有限的数"),
                         ([True, 0, 10, 10], "不是 4 个有限的数"), (["a", 0, 1, 1], "不是 4 个有限的数"), ([1, 2, 3], "不是 4 个有限的数"),
                         ("0,0,1,1", "不是 4 个有限的数"), ([10, 0, 10, 40], "宽或高是 0"), ([0, 30, 50, 30], "宽或高是 0")):
            with self.subTest(box=box):
                st, r = self.confirm("A", sub, {"box": box})
                self.assertEqual(st, 400, r)
                self.assertIn(f"第 1 处的 box {why}", r["error"])
                self.assertNotIn("unsure", r)
        self.assertEqual(self.app.bridge.confirms, {})

    def test_one_dropped_of_three_keeps_order_and_answers_match(self):
        sub = self.submit(0.5)
        st, c = self.confirm("A", sub, {"anchor": "g1", "guess": "甲"}, {"box": [3000, 3000, 3100, 3050], "guess": "乙"},
                             {"box": [200, 50, 300, 100], "guess": "丙"})
        self.assertEqual(st, 200, c)
        self.assertIn("第 2 处的 box 整个在纸外", c["note"])  # 点名 AI 给的原序号
        self.assertIn("回答第 2 条是你问的第 3 处", c["note"])
        name, (w, h) = self.image_of(sub)
        self.assertIn(f"宽 {w}、高 {h}", c["note"])
        card = self.card(c)
        self.assertEqual([q["guess"] for q in card["questions"]], ["甲", "丙"])
        self.assertEqual(card["questions"][1]["bbox"], [400, 100, 600, 200])
        self.assertTrue(card["questions"][1]["img"].endswith(f"{c['id']}-1.png"))  # 图按卡片上的位置编号，平板按位置取
        st, ctype, _ = self.call("GET", f"/api/confirm-img?id={c['id']}&k=1")
        self.assertEqual((st, ctype), (200, "image/png"))
        self.j("POST", "/api/confirm-answer", {"id": c["id"], "answers": [{"text": "甲"}, {"text": "丁"}]})
        text = self.j("POST", "/bridge/confirm-wait", {"id": c["id"], "wait": 1})[1]["text"]
        self.assertIn("1. g1：", text)
        self.assertIn("2. 那一处：这里写的是？（你读成「丙」） → 是「丁」", text)
        st, c = self.confirm("E", sub, {"anchor": "g1"}, {"box": [3000, 3000, 3100, 3050]}, {"box": [200, 50, 300, 100]})
        self.english(c["note"])

    def test_anchor_wins_over_box(self):
        sub = self.submit(0.5)
        loc = self.app.locate("A", sub)
        st, c = self.confirm("A", sub, {"anchor": "g1", "box": [3000, 3000, 3100, 3050]})
        self.assertEqual(st, 200, c)
        self.assertEqual(self.card(c)["questions"][0]["bbox"], loc["groups"]["g1"])
        self.assertIn("第 1 处同时给了 anchor 和 box", c["note"])
        st, c = self.confirm("E", sub, {"anchor": "g1", "box": [3000, 3000, 3100, 3050]})
        self.english(c["note"])

    def test_scan_refusal_names_the_page_image(self):
        self.put_page(0, [ts.stroke("a", 1000, 100, 100)])
        scan = self.j("POST", "/bridge/scan", {"sid": "A"})[1]
        with Image.open(self.app.data / "submissions" / scan["id"] / "p001.png") as im:
            w, h = im.size
        st, r = self.confirm("A", scan["id"], {"box": [w + 500, h + 500, w + 600, h + 550]})
        self.assertEqual(st, 400, r)
        self.assertIn("p001.png", r["error"])
        self.assertIn(f"宽 {w}、高 {h}", r["error"])

    def test_tablet_page_uses_page_coordinates(self):
        """没给 submission、平板开着：box 是页面坐标，话里说纸的范围（不说哪张图的像素）。"""
        self.put_page(0, [ts.stroke("a", 1000, 100, 100)])
        self.j("POST", "/api/where", {"nb": "scratch", "page": 0})
        st, r = self.confirm("A", None, {"box": [5000, 5000, 5100, 5050]})
        self.assertEqual(st, 400, r)
        self.assertIn("页面坐标", r["error"])
        self.assertIn("x 从 0 到 1380", r["error"])
        st, r = self.confirm("E", None, {"box": [5000, 5000, 5100, 5050]})
        self.english(r["error"])
        st, c = self.confirm("A", None, {"box": [100, 100, 300, 140]})  # 纸内的照常
        self.assertEqual(st, 200, c)

    def test_snippet_outside_the_paper_is_not_drawn(self):
        """笔迹编号的框落在纸外（不该有）：不截图、不出错，卡片照发（暂定）。"""
        self.put_page(0, [ts.stroke("a", 1000, 100, 100)])
        self.assertIsNone(self.app.confirm_snippet("c1", 0, "scratch", 0, [9000, 9000, 9100, 9100]))


class ConfirmOptionsTest(unittest.TestCase):
    """顺手修（2026-12-15）：AI 把 options 写成一个字符串时当一个选项，以前逐个字拆成几个选项；写成数、对象时不认，以前抛 TypeError。"""

    def test_lone_string_is_one_option(self):
        self.assertEqual(server.confirm_options("", "电容", None), ["电容"])

    def test_number_or_object_is_ignored(self):
        self.assertEqual(server.confirm_options("x", 3, None), ["x"])
        self.assertEqual(server.confirm_options("x", {"a": 1}, None), ["x"])


if __name__ == "__main__":
    unittest.main()
