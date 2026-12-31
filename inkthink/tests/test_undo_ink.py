"""平板上撤回一次修改以后，字回到原来那一页（2026-12-30；App._undo_plan、_put_back、_walk_page、key_back）。

三样分开验：底稿（换下来的每一版 PDF 逐字节还在）；每一笔在不在（纸上或归档、另存，按笔的 id 数，一笔只有一份）；
每一笔在不在原来那一页（按那一页印着的字认是哪一页，不按页码）。只用临时本和合成页。

    .venv\\Scripts\\python.exe -m unittest tests.test_undo_ink
"""
import datetime
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_edit as E  # noqa: E402
from test_bookrev import SLIDES, body, make_app, make_slides, server  # noqa: E402

WORDS = dict(SLIDES, M="Intro and method on a single page")


class Book:
    """一本书和它的原文件；字母代表一页印的内容。"""

    def __init__(self, case, letters="ABC", ink="abc", name="例会.pdf"):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.t, self.app = case, make_app(tmp.name)
        self.src = Path(tmp.name) / "src" / name
        self.src.parent.mkdir()
        self.make(letters)
        self.nb = self.app.import_document(self.src)
        self.marks, self.editions = [], [letters]
        for k in ink:
            self.write(k.upper(), k)

    def make(self, letters):
        make_slides(self.src, [WORDS[k] for k in letters])

    @property
    def d(self):
        return self.app._nb_dir(self.nb)

    def at(self, letter):
        """印着这一页内容的是原文件第几页（从 0 起）。"""
        with server.fitz.open(str(self.app.book_path(self.nb[5:]))) as doc:
            return [p.get_text("text").strip() for p in doc].index(WORDS[letter])

    def write(self, letter, tag, client="ipad", n=1, **page):
        """在印着 letter 的那一页上接着写一笔 tag。"""
        i = self.at(letter)
        cur = json.loads(self.app.load_page(self.nb, self.app.index_of_key(self.nb, f"p{i:04d}")))
        cur["strokes"] += json.loads(body(tag, n=n))["strokes"]
        cur.update(page)
        cur.setdefault("rev", 0)
        self.app.put_page(self.nb, 0, json.dumps(cur), client=client, key=f"p{i:04d}", gen=self.app.book_gen(self.nb))
        self.marks.append(tag)

    def update(self, letters, undo=False):
        self.make(letters)
        self.editions.append(letters)
        s = self.app.update_document(self.nb, undo=undo)
        self.nb = s["id"]
        return s

    def undo(self, letters):
        return self.update(letters, undo=True)

    def on(self, letter):
        """印着 letter 的那一页上的字。"""
        return self.ids(self.d / f"page-{self.at(letter):04d}.json")

    @staticmethod
    def ids(f):
        return [s["id"] for s in json.loads(f.read_text("utf-8"))["strokes"]] if f.exists() else []

    def archived(self):
        return sorted(i for f in self.d.glob("removed-*.json") if not f.name.endswith(".pending.json") for i in self.ids(f))

    def check(self, archived=(), **where):
        """where：A="a a2" 这样写每一页上该有哪几笔；archived：该在归档里的。另查一笔只有一份、旧版 PDF 都在。"""
        for letter, want in where.items():
            self.t.assertEqual(self.on(letter), want.split(), f"{letter} 页")
        self.t.assertEqual(self.archived(), sorted(archived), "归档")
        every = [i for f in self.d.glob("*page-*.json") if ".pending" not in f.name for i in self.ids(f)]
        self.t.assertEqual(sorted(every), sorted(self.marks), "每一笔正好一份")
        self.t.assertEqual([f.name for f in self.d.glob("move-*")], [])
        hist = self.app.book_updates(self.nb)
        olds = [Path(h["old_pdf"]) for h in hist]
        self.t.assertEqual(len(set(olds)), len(olds))
        for f, letters in zip(olds, self.editions):
            with server.fitz.open(str(f)) as doc:
                self.t.assertEqual([p.get_text("text").strip() for p in doc], [WORDS[k] for k in letters])


class BackToItsPageTest(unittest.TestCase):
    def test_deleted_page(self):
        b = Book(self)
        b.update("AC")
        s = b.undo("ABC")
        b.check(A="a", B="b", C="c")
        self.assertEqual((s["text"], s["ink"]), ("第 2 页和上面的手写都回来了",) * 2)

    def test_two_pages_swapped(self):
        b = Book(self)
        b.update("BAC")
        s = b.undo("ABC")
        b.check(A="a", B="b", C="c")
        self.assertNotIn("新增", s["text"])

    def test_page_inserted_and_written_on(self):
        """改版期间在新加的页上写的字：撤回后那一页没了，归档，话里说清。"""
        b = Book(self)
        b.update("AXBC")
        b.write("X", "x")
        s = b.undo("ABC")
        b.check(A="a", B="b", C="c", archived=["x"])
        self.assertEqual(s["ink"], "撤掉的那一版里第 2 页上的手写另存在电脑上")

    def test_two_pages_merged(self):
        b = Book(self)
        b.update("MC")
        b.write("M", "m")
        b.undo("ABC")
        self.assertEqual(b.on("C"), ["c"])
        self.assertIn("a", b.on("A"))
        self.assertIn("b", b.on("B"))
        b.check(A=" ".join(b.on("A")), B=" ".join(b.on("B")), archived=b.archived())

    def test_two_undos_in_a_row(self):
        b = Book(self)
        b.update("AC")
        b.update("C")
        b.undo("AC")
        b.check(A="a", C="c", archived=["b"])
        b.undo("ABC")
        b.check(A="a", B="b", C="c")

    def test_edit_undo_edit_undo(self):
        b = Book(self)
        for k in range(2):
            b.update("AC")
            b.undo("ABC")
            b.check(**{"A": "a", "B": "b" + " b2" * k, "C": "c"})
            if not k:
                b.write("B", "b2")

    def test_written_meanwhile_on_a_page_that_stays(self):
        b = Book(self)
        b.update("AC")
        b.write("C", "c2")
        b.undo("ABC")
        b.check(A="a", B="b", C="c c2")

    def test_written_meanwhile_on_the_same_page_that_came_as_new(self):
        """调换两页时 B 算成新加的一页：B 上原来没字、改版期间写了 b2，撤回后跟着 B；原来有字的，原来的回 B，新写的归档。"""
        b = Book(self, ink="ac")
        b.update("BAC")
        b.write("B", "b2")
        b.undo("ABC")
        b.check(A="a", B="b2", C="c")
        b = Book(self)
        b.update("BAC")
        b.write("B", "b2")
        b.undo("ABC")
        b.check(A="a", B="b", C="c", archived=["b2"])

    def test_moved_pages_and_a_blank_sheet(self):
        b = Book(self)
        b.app.move_page(b.nb, 2, 0, key="p0002")
        b.app.insert_page(b.nb, 0)
        order = [e["key"] for e in b.app.layout_of(b.nb).pages]
        b.update("AC")
        b.undo("ABC")
        b.check(A="a", B="b", C="c")
        self.assertEqual([e["key"] for e in b.app.layout_of(b.nb).pages], order)

    def test_book_updated_again_before_the_undo(self):
        """那次修改以后用户又改了文件、点过「更新这本」：现在这份不是那次修改的新版，沿记录照样走得回去。"""
        b = Book(self)
        b.update("AC")
        b.update("XAC")
        b.undo("ABC")
        b.check(A="a", B="b", C="c")

    def test_file_never_imported_after_the_edit(self):
        """改了没导入就撤回：手上这份本来就是它，各页不动，也不去翻更早的归档。"""
        b = Book(self)
        b.update("AC")
        b.undo("AC")
        b.check(A="a", C="c", archived=["b"])

    def test_renamed_in_between(self):
        b = Book(self)
        b.update("AC")
        b.nb = b.app.rename_notebook(b.nb, "换个名字.v2")
        b.undo("ABC")
        b.check(A="a", B="b", C="c")

    def test_same_look_different_bytes(self):
        """Word、PPT、Markdown 每次转换出来字节都不一样、画出来一样：照样认得出。"""
        b = Book(self)
        b.update("AC")
        b.make("ABC")
        with server.fitz.open(str(b.src)) as doc:
            doc.set_metadata({"title": "另转了一次"})
            data = doc.tobytes(deflate=True)
        self.assertNotEqual(data, Path(b.app.book_updates(b.nb)[0]["old_pdf"]).read_bytes())
        b.src.write_bytes(data)
        b.editions.append("ABC")
        b.app.update_document(b.nb, undo=True)
        b.check(A="a", B="b", C="c")

    def test_unknown_version_is_never_matched_by_page_number(self):
        """写回来的这份哪一版都对不上：照普通换版对齐，归档不动，说清留着没放回。"""
        b = Book(self)
        b.update("AC")
        s = b.undo("AYC")
        b.check(A="a", C="c", Y="", archived=["b"])
        self.assertIn("旧版第 2 页另存的手写没有放回，还留在电脑上", s["ink"])

    def test_plain_update_does_not_touch_the_archive(self):
        """不是撤回（AI 又把那一页加回来了）：照旧。"""
        b = Book(self)
        b.update("AC")
        s = b.update("ABC")
        b.check(A="a", B="", C="c", archived=["b"])
        self.assertEqual(s["text"], "新增第 2 页")
        self.assertNotIn("ink", s)

    def test_two_archives_for_one_page(self):
        """同一页归档过两份：近的那份放回去，另一份不覆盖、不合并，留着、说清。"""
        b = Book(self)
        b.update("AC")
        b.update("ABC")
        b.write("B", "b2")
        b.undo("AC")
        s = b.undo("ABC")
        b.check(A="a", B="b2", C="c", archived=["b"])
        self.assertIn("第 2 页以前另存的手写没有放回，还留在电脑上", s["ink"])

    def test_page_already_has_ink(self):
        b = Book(self)
        b.update("AC")
        f = next(b.d.glob("removed-*-page-0001.json"))
        stamp = f.name[len("removed-"):-len("-page-0001.json")]
        before = f.read_bytes()
        done, left = b.app._put_back(b.nb, b.d, {0: [(stamp, "", 1)]})
        self.assertEqual((done, left, f.read_bytes()), ({}, [0], before))
        self.assertEqual(b.on("A"), ["a"])

    def test_two_updates_that_shared_one_old_pdf(self):
        """以前同一秒换两次版，两次记着同一个旧版文件（内容是后一次的）：前一版不认、归档不动，不乱放。"""
        b = Book(self)
        b.update("AC")
        b.update("C")
        f = b.d / "history.json"
        hist = json.loads(f.read_text("utf-8"))
        hist[0]["old_pdf"] = hist[1]["old_pdf"]
        f.write_text(json.dumps(hist), "utf-8")
        b.make("ABC")
        b.app.update_document(b.nb, undo=True)
        self.assertEqual(b.archived(), ["a", "b"])
        self.assertEqual(b.on("C"), ["c"])

    def test_waiting_answers_come_back_with_the_page(self):
        b = Book(self)
        b.app.add_pending(b.nb, "p0001", {"items": [{"type": "note", "text": "回答"}]})
        b.update("AC")
        b.undo("ABC")
        self.assertEqual(b.app.pending_entries(b.nb, "p0001")[0]["items"][0]["text"], "回答")
        self.assertEqual(list(b.d.glob("removed-*")), [])


class NothingWorseOnErrorTest(unittest.TestCase):
    """撤回途中每一次改名、每一次写文件都轮流出一次错：字一笔不少，不留半截文件；接着点「更新这本」照样回到原页。"""

    def run_with_failure(self, k, exc):
        b, real, n = Book(self), os.replace, [0]
        b.update("BAC")
        b.write("B", "b2")
        b.make("ABC")
        sha = server.file_sha(b.src)

        def flaky(a, to):
            if Path(a).parent == b.d or Path(to).parent in (b.d, b.app.books):
                n[0] += 1
                if n[0] == k:
                    raise exc("假的异常")
            return real(a, to)
        before = {f.name: f.read_bytes() for f in b.d.iterdir()}
        failed = False
        with patch.object(server.os, "replace", flaky):
            try:
                b.app.update_document(b.nb, undo=True)
            except exc:
                failed = True
        every = sorted(i for f in b.d.glob("*page-*.json") for i in b.ids(f))
        self.assertEqual(every, sorted(b.marks), f"第 {k} 步")
        self.assertEqual(list(b.d.glob("move-*")), [])
        if failed:
            self.assertEqual({f.name: f.read_bytes() for f in b.d.iterdir()}, before, f"第 {k} 步")
            self.assertEqual(b.at("B"), 0)  # 书还是撤回前那份
            b.app._undo_retry[b.nb[5:]] = sha
            b.app.update_document(b.nb)
            self.assertEqual((b.on("A"), b.on("B"), b.on("C"), b.archived()), (["a"], ["b"], ["c"], ["b2"]))
        return n[0] >= k, failed

    def test_every_step(self):
        k, fails = 1, 0
        while True:
            ran, failed = self.run_with_failure(k, PermissionError)
            if not ran:
                break
            fails += failed
            k += 1
        self.assertGreater(k, 8)
        self.assertGreater(fails, 5)

    def test_interrupted(self):
        self.assertEqual(self.run_with_failure(4, KeyboardInterrupt), (True, True))

    def test_ink_goes_back_to_the_archive_when_the_answers_cannot_move(self):
        """一页的几个文件要么都放回、要么都留在归档。"""
        b, real = Book(self), os.replace
        b.app.add_pending(b.nb, "p0001", {"items": [{"type": "note", "text": "回答"}]})
        b.update("AC")

        def flaky(a, to):
            if Path(a).name.startswith("removed-") and Path(to).name == "page-0001.json":
                raise PermissionError("假的异常")
            return real(a, to)
        with patch.object(server.os, "replace", flaky):
            s = b.undo("ABC")
        b.check(A="a", B="", C="c", archived=["b"])
        self.assertEqual(len(list(b.d.glob("removed-*.pending.json"))), 1)
        self.assertIn("第 2 页以前另存的手写没有放回，还留在电脑上", s["ink"])


class SecondReviewTest(unittest.TestCase):
    """独立审查找到的几处（2026-12-30）。"""

    def test_rollback_never_covers_another_page(self):
        """换书时出错、退回时 a 又挪不开：后面退的 b 不能盖到 a 上。"""
        b, real = Book(self, letters="AB", ink="ab"), os.replace
        b.make("XAB")

        def flaky(a, to):
            if Path(to).parent == b.app.books or (Path(a).name == "page-0001.json" and "move-" in Path(to).name and flaky.back):
                flaky.back = True
                raise PermissionError("假的异常")
            return real(a, to)
        flaky.back = False
        with patch.object(server.os, "replace", flaky), self.assertRaises(PermissionError):
            b.app.update_document(b.nb)
        b.check(A="a", B="b")  # 改不了名的照样写回了内容：不错位，不多一份

    def test_rollback_that_cannot_write_either_leaves_every_stroke(self):
        """连写都不让写：各留在原处，一笔不少。"""
        b, real, write = Book(self, letters="AB", ink="ab"), os.replace, Path.write_bytes
        b.make("XAB")

        def flaky(a, to):
            if Path(to).parent == b.app.books or (Path(a).name == "page-0001.json" and "move-" in Path(to).name and flaky.back):
                flaky.back = True
                raise PermissionError("假的异常")
            return real(a, to)

        def no_write(f, data):
            if f.name.startswith("page-"):
                raise PermissionError("假的异常")
            return write(f, data)
        flaky.back = False
        with patch.object(server.os, "replace", flaky), patch.object(Path, "write_bytes", no_write), \
                self.assertRaises(PermissionError):
            b.app.update_document(b.nb)
        self.assertEqual(sorted(i for f in b.d.glob("*page-*.json") for i in b.ids(f)), ["a", "b"])

    def test_late_save_after_the_book_was_renamed(self):
        """换版带改名以后，改名以前发出的旧存盘才到：不能盖掉后写的字。"""
        b = Book(self)
        p = json.loads(b.app.load_page(b.nb, 1))
        p["strokes"] = [dict(p["strokes"][0], id=i) for i in ("b", "bx", "by")]
        b.app.put_page(b.nb, 1, json.dumps(p), client="ipad", key="p0001", gen=0, seq=50)
        old = b.nb
        b.src = b.src.with_name("例会 二.pdf")
        b.make("ABC")
        s = b.app.update_document(b.nb, b.src)
        b.nb = s["id"]
        self.assertNotEqual(old, b.nb)
        p["strokes"] = p["strokes"][:2]
        r = b.app.put_page(old, 1, json.dumps(p), client="ipad", key="p0001", gen=0, seq=49)
        self.assertTrue(r.get("stale"))
        self.assertEqual(b.on("B"), ["b", "bx", "by"])

    def test_same_second_and_renamed(self):
        """同一秒换两次版、中间改了名：两次的编号也不一样，C 的字不会回到 B 上。"""
        class Fixed(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 12, 30, 8, 0, 0)
        b = Book(self, ink="ac")
        with patch.object(server, "datetime", Fixed):
            b.src = b.src.with_name("例会 二.pdf")
            b.make("AC")
            b.nb = b.app.update_document(b.nb, b.src)["id"]
            b.editions.append("AC")
            b.update("A")
        b.undo("ABC")
        b.check(A="a", B="", C="c")

    def test_old_data_with_one_number_used_twice(self):
        """以前的数据里两次更新用过同一个编号：归档的字分不清是哪一次的，不放，说清。"""
        b = Book(self, ink="ac")
        b.update("AC")
        b.update("A")
        f = b.d / "history.json"
        hist = json.loads(f.read_text("utf-8"))
        no = server.OLD_PDF_RE.search(hist[1]["old_pdf"]).group(1)
        first = Path(hist[0]["old_pdf"])
        same = first.with_name(f"旧名.{no}.pdf")
        os.replace(first, same)
        hist[0]["old_pdf"] = str(same)
        f.write_text(json.dumps(hist), "utf-8")
        s = b.undo("ABC")
        b.check(A="a", B="", C="", archived=["c"])
        self.assertIn("旧版第 2 页另存的手写没有放回，还留在电脑上", s["ink"])

    def test_late_save_does_not_reach_a_page_that_looks_different(self):
        """B 本来没存过字、没了又回来、又被换成了 X：晚到的 B 上的字另存，不写到 X 上。"""
        b = Book(self, ink="ac")
        b.update("AC")
        b.update("ABC")
        b.update("AXC")
        with self.assertRaises(server.PageGone):
            b.app.put_page(b.nb, 1, body("b", rev=0), client="ipad", key="p0001", gen=0)
        self.assertEqual(b.on("X"), [])

    def test_unknown_version_does_not_pair_by_position(self):
        """认不出回到哪一版：写在 X 上的字不按位置搬到 B 上。"""
        b = Book(self)
        b.update("AC")
        b.update("AXC")
        b.write("X", "x")
        for h in b.app.book_updates(b.nb):
            os.remove(h["old_pdf"])
        s = b.undo("ABC")
        self.assertEqual((b.on("A"), b.on("B"), b.on("C"), b.archived()), (["a"], [], ["c"], ["b", "x"]))
        self.assertIn("撤掉的那一版里第 2 页上的手写另存在电脑上", s["ink"])

    def test_unknown_version_with_two_pages_equally_alike(self):
        """认不出回到哪一版，新写的那一页和两页一样像：分不清，不放。"""
        old = [f"t:Quarterly Board Meeting - {n * 16}" for n in "123"]
        with patch.object(server.versions, "page_sig", lambda p: p):
            self.assertEqual(server.versions.align([old[2]], [old[0], old[1]], strict=True), [None, None])
            self.assertEqual(server.versions.align([old[2]], [old[0], old[2][:-1]], strict=True), [None, 0])

    def test_step_without_a_map(self):
        """中间一次没记新旧页对照（很早的数据）：那以后归档的字认不出是谁的，不放，说清。"""
        b = Book(self)
        b.update("XABC")
        b.update("XAC")
        f = b.d / "history.json"
        hist = json.loads(f.read_text("utf-8"))
        del hist[0]["map"]
        f.write_text(json.dumps(hist), "utf-8")
        s = b.undo("ABC")
        self.assertEqual((b.on("B"), "b" in b.archived()), ([], True))
        self.assertIn("旧版第 3 页", s["ink"])
        self.assertIn("没有放回，还留在电脑上", s["ink"])

    def test_updated_elsewhere_while_converting(self):
        """转换那几秒里别处撤回过：手上转好的那份已经旧了，不换。"""
        b, real = Book(self), server.convert_to_pdf
        b.update("AC")

        def slow(*a):
            out = real(*a)
            with patch.object(server, "convert_to_pdf", real):
                b.undo("ABC")
            return out
        with patch.object(server, "convert_to_pdf", slow), self.assertRaisesRegex(ValueError, "请再试一次"):
            b.app.update_document(b.nb)
        b.check(A="a", B="b", C="c")

    def test_updated_between_finding_the_page_and_reading_the_book(self):
        """平板按旧键找页，换好键、还没读页序时别处要在前面加一页：换版等着，给的键和页序是同一版的。"""
        b = Book(self)
        b.update("AC")
        b.undo("ABC")
        real, sent, other = b.app.notebook_info, [], []

        def info(nb):
            if not other:
                other.append(threading.Thread(target=b.update, args=("XABC",)))
                other[0].start()
                other[0].join(2)
                self.assertTrue(other[0].is_alive(), "找页还没完，换版该等着")
            return real(nb)

        class H:
            app = b.app
            send_json = staticmethod(sent.append)
        with patch.object(b.app, "notebook_info", info):
            server.api_notebook(H, {"nb": b.nb, "key": "p0001", "gen": "0"})
        self.assertEqual((sent[-1]["gen"], sent[-1]["at"]), (2, 1))
        other[0].join(60)
        self.assertEqual((b.app.book_gen(b.nb), b.at("B")), (3, 2))

    def test_seen_cannot_be_written(self):
        """「看到哪一笔」写不进去：字留在归档、说清，不放回去又当新写的交。"""
        b = Book(self)
        b.app.mark_seen(b.nb, {"p0001": 10}, "s1")
        b.update("AC")
        real = server.write_whole

        def flaky(f, *a, **k):
            if Path(f).name == "seen.json":
                raise PermissionError("假的异常")
            return real(f, *a, **k)
        with patch.object(server, "write_whole", flaky):
            s = b.undo("ABC")
        b.check(A="a", B="", C="c", archived=["b"])
        self.assertIn("第 2 页以前另存的手写没有放回", s["ink"])

    def test_neither_seen_nor_the_way_back(self):
        """「看到哪一笔」写不进去、笔迹又退不回归档：字就在原来那一页上，照实说回来了。"""
        b = Book(self)
        b.update("AC")
        b.app.mark_seen(b.nb, {"p0000": 1}, "s1")
        real, move = server.write_whole, os.replace

        def flaky(f, *a, **k):
            if Path(f).name == "seen.json":
                raise PermissionError("假的异常")
            return real(f, *a, **k)

        def stuck(a, to):
            if Path(a).name == "page-0001.json" and Path(to).name.startswith("removed-"):
                raise PermissionError("假的异常")
            return move(a, to)
        next(iter(b.app._gone_seen.values()))["seen"]["s1"] = 10
        with patch.object(server, "write_whole", flaky), patch.object(server.os, "replace", stuck):
            s = b.undo("ABC")
        b.check(A="a", B="b", C="c")
        self.assertEqual(s["ink"], "第 2 页和上面的手写都回来了")

    def test_waiting_page_is_replaced_after_the_undo(self):
        """B 交了、AI 还没取，换版去掉 B 再撤回：那一笔重新认得这一页，再交时顶得掉。"""
        b = Book(self)
        b.app.bridge.enqueue("s1", "sub1", {"nb": b.nb, "key": "p0001"})
        b.app.bridge.enqueue("s1", "sub2", {"nb": b.nb, "key": "p0002"})
        b.update("AC")
        self.assertNotIn("sub1", b.app.bridge.single_pages)
        b.undo("ABC")
        self.assertEqual({k: v["key"] for k, v in b.app.bridge.single_pages.items()}, {"sub1": "p0001", "sub2": "p0002"})


class NotSentTwiceTest(unittest.TestCase):
    """放回来的旧字，下次点「AI」不当成新写的再交一遍（seen.json）。"""

    def book(self, **page):
        b = Book(self, ink="ac")
        b.write("B", "b", **page)
        for i in range(3):  # 三页都交给过对话 S
            b.app.mark_seen(b.nb, {f"p{i:04d}": 10 ** 13}, "S")
        self.assertEqual(b.app.new_pages(b.nb, "S"), [])
        return b

    def test_seen_comes_back(self):
        b = self.book()
        b.app.mark_seen(b.nb, {"p0001": 5}, "T")
        b.update("AC")
        b.undo("ABC")
        self.assertEqual(b.app.new_pages(b.nb, "S"), [])
        self.assertEqual((b.app.seen(b.nb, "S")["p0001"], b.app.seen(b.nb, "T")["p0001"]), (10 ** 13, 5))

    def test_never_sent_stays_new(self):
        b = Book(self)
        b.app.mark_seen(b.nb, {"p0000": 10 ** 13, "p0002": 10 ** 13}, "S")
        b.update("AC")
        b.undo("ABC")
        self.assertEqual(b.app.new_pages(b.nb, "S"), [1])

    def test_after_a_restart_the_page_itself_tells(self):
        """服务重启过，内存里没有了：用那一页自己记着的 lastSent；之后新写的照样算新的。"""
        t = server.pages.last_touch(json.loads(body("b")))
        for last, new in ((t, []), (t - 1, [1])):
            b = self.book(lastSent=last)
            b.update("AC")
            b.app._gone_seen.clear()
            b.undo("ABC")
            self.assertEqual(b.app.new_pages(b.nb, "S"), new)

    def test_after_a_restart_with_the_mark_still_waiting(self):
        t = server.pages.last_touch(json.loads(body("b")))
        b = self.book()
        b.app.add_pending(b.nb, "p0001", {"lsent": t, "req": "x", "t": 1})
        b.update("AC")
        b.app._gone_seen.clear()
        b.undo("ABC")
        self.assertEqual(b.app.new_pages(b.nb, "S"), [])


class LateSaveTest(unittest.TestCase):
    """离线时在旧版的 B 上接着写，换版去掉 B、撤回又回来以后才存上来。"""

    def late(self, b, page, rev, seq=None, gen=0, client="ipad"):
        p = json.loads(page)
        p["rev"] = rev
        return b.app.put_page(b.nb, 1, json.dumps(p), client=client, key="p0001", gen=gen, seq=seq)

    def test_saved_on_its_page(self):
        b = Book(self)
        b.update("AC")
        b.undo("ABC")
        r = self.late(b, body("b", n=2), 1)
        self.assertEqual((r["key"], b.on("B"), b.on("C")), ("p0001", ["b", "b1"], ["c"]))

    def test_save_number_of_another_page_does_not_swallow_it(self):
        """改版期间 C 占着 B 的文件名、存盘序号更大：晚到的 B 不能被当成「先发出的旧份」丢掉。"""
        b = Book(self)
        b.update("AC")
        c = json.loads(b.app.load_page(b.nb, 1))
        b.app.put_page(b.nb, 1, json.dumps(c), client="ipad", key="p0001", gen=1, seq=50)
        b.undo("ABC")
        r = self.late(b, body("b", n=2), 1, seq=10)
        self.assertNotIn("stale", r)
        self.assertEqual(b.on("B"), ["b", "b1"])

    def test_save_number_after_a_plain_update(self):
        """普通换版也一样：前面加了一页，B 占了 C 的文件名。"""
        b = Book(self)
        c = json.loads(b.app.load_page(b.nb, 2))
        b.app.put_page(b.nb, 2, json.dumps(c), client="ipad", key="p0002", gen=0, seq=50)
        b.update("XABC")
        self.assertNotIn("stale", self.late(b, body("b", n=2), 1, seq=10))
        self.assertEqual(b.on("B"), ["b", "b1"])
        self.assertTrue(b.app.put_page(b.nb, 3, json.dumps(c), client="ipad", key="p0002", gen=0, seq=49).get("stale"))

    def test_does_not_overwrite_what_was_written_since(self):
        """撤回以后又在 B 上写过（同一台）：晚到的那份缺那一笔，不直接盖掉，另存。"""
        b = Book(self)
        b.update("AC")
        b.undo("ABC")
        b.write("B", "b9")
        with self.assertRaises(server.Conflict):
            self.late(b, body("b", n=2), 1)
        with self.assertRaises(server.Conflict):  # 版本号碰巧一样也不行
            self.late(b, body("b", n=2), 2)
        self.assertEqual(b.on("B"), ["b", "b9"])
        self.assertEqual(len(list((b.app.data / "conflicts").iterdir())), 2)

    def test_page_added_back_by_an_edit_is_another_page(self):
        """不是撤回、是 AI 又把 B 加回来：以前的字还在归档，晚到的照旧另存，不写到新的 B 上。"""
        b = Book(self)
        b.update("AC")
        b.update("ABC")
        with self.assertRaises(server.PageGone):
            self.late(b, body("b", n=2), 1)
        self.assertEqual(b.on("B"), [])


class ThroughTheTabletTest(E.EditBase):
    """走平板真用的路：/bridge/edit → 改文件 → 导入 → 平板点撤回。"""

    def book(self, mode):
        self.j("POST", "/bridge/hello", {"sid": "B", "label": "idea", "cwd": "E:\\x"})
        self.offline()
        d = Path(self.tmp.name) / "docs"
        d.mkdir(exist_ok=True)
        path = d / "例会.pdf"
        make_slides(path, [SLIDES[k] for k in "ABC"])
        nb = self.imp(path)["id"]
        for i, k in enumerate("abc"):
            self.app.put_page(nb, i, body(k, rev=0), client="ipad", key=f"p{i:04d}", gen=0)
        first = path.read_bytes()
        go = self.j("POST", "/bridge/edit", {"sid": "B", "path": str(path), "mode": mode})[1]
        target = Path(go["target"])
        make_slides(target, [SLIDES[k] for k in "AC"])
        return path, first, self.imp(target)["id"]

    def pages(self, nb):
        return [[s["id"] for s in json.loads(self.app.load_page(nb, i))["strokes"]] for i in range(self.app.page_count(nb))]

    def test_overwrite(self):
        path, first, nb = self.book("overwrite")
        u, (st, out) = self.undo(nb)
        self.assertEqual((st, out["action"], path.read_bytes() == first), (200, "restored", True))
        self.assertEqual(self.pages(out["id"]), [["a"], ["b"], ["c"]])
        self.assertEqual(out["summary"]["ink"], "第 2 页和上面的手写都回来了")
        self.assertTrue(self.info(out["id"])["changes"]["undo"])

    def test_save_as(self):
        path, first, nb = self.book("saveas")
        self.assertEqual(self.pages(nb), [["a"], ["c"]])
        u, (st, out) = self.undo(nb)
        self.assertEqual((st, out["action"], out["id"]), (200, "switched", "book:例会.pdf"))
        self.assertEqual(self.pages(out["id"]), [["a"], ["b"], ["c"]])

    def test_notebook_fails_then_update_finishes_the_undo(self):
        """电脑上的文件回去了、这本没换成（书正被占着）：照提示点「更新这本」，接着当撤回办。"""
        path, first, nb = self.book("overwrite")
        real = os.replace

        def busy(a, to):
            if Path(to).parent == self.app.books and Path(to).suffix == ".pdf":
                raise PermissionError("假的异常")
            return real(a, to)
        with patch.object(server.os, "replace", busy):
            u, (st, out) = self.undo(nb)
        self.assertEqual((st, out["action"], path.read_bytes() == first), (200, "restored", True))
        self.assertIn("点右上角的「更新这本」再试", out["warning"])
        self.assertEqual(self.pages(nb), [["a"], ["c"]])
        self.assertTrue(self.info(nb)["sourceChanged"])
        self.app.update_document(nb)
        self.assertEqual(self.pages(nb), [["a"], ["b"], ["c"]])


if __name__ == "__main__":
    unittest.main()
