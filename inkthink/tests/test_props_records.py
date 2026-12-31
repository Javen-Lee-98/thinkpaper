import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, RLock
from types import SimpleNamespace
import unittest
from unittest import mock

import layout
import server
from tests.proptools import integers, property_test, stroke, towards
from tests import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上


class Records(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.app = object.__new__(server.App)
        self.app.data = self.root
        self.app.file_lock = RLock()  # 和服务里的一样，能重入：删页从换键到删完拿着它
        self.app.is_local = lambda nb: False
        self.app.layout_of = lambda nb: SimpleNamespace(pages=[{"key": "p0000"}])

    def page_and_receipt(self, t, seen, ai):
        page = dict(strokes=[stroke("s", [(10, 10), (15, 18)], t=t)], ai=ai)
        self.app._key_file("scratch", "p0000").write_text(json.dumps(page), "utf-8")
        self.app._seen_file("scratch").write_text(json.dumps({"by": seen}), "utf-8")

    @property_test(101000, integers((100, 20000), (10, 90), (0, 1), (0, 1)))
    def test_switch_reader_uses_latest_receipt(self, base, dt, fresh, own):
        """换对话后，旧笔迹不会整页重发，自己有记录的对话从自己的记录接着算。cbdbd07。变两个对话的交稿时间、当前读者和落笔时间。"""
        seen = {"early": {"p0000": base}, "late": {"p0000": base+2*dt}}
        self.page_and_receipt(base+dt+(2*dt if fresh else 0), seen, [])
        result = self.app.new_pages("scratch", "early" if own else "third")
        self.assertEqual(result, [0] if fresh or own else [])

    @property_test(102000, integers((100, 1000), (0, 1), (0, 1), (0, 1)))
    def test_vote_travels_without_new_ink(self, time, agree, sent, dismissed):
        """旧字上只点了同意或不同意，这页也带上；发过或撤掉的决定不重复发。bf9c1d8。变落笔时间、决定和两个状态。"""
        vote = dict(id="sample", type="suggest", verdict="yes" if agree else "no",
                    box=[0, 0, 10, 10], sent=bool(sent), dismissed=bool(dismissed))
        self.page_and_receipt(time, {"one": {"p0000": time+100}}, [vote])
        self.assertEqual(self.app.new_pages("scratch", "one"), [] if sent or dismissed else [0])

    @property_test(103000, integers((1, 7), (1, 18), (1, 12)))
    def test_unreadable_registry_survives_new_book(self, n, label_len, cut):
        """登记文件读到一半就断了，新建推送本不能把旧登记覆盖掉。5005665。变条目数、标签和末尾缺的字节。"""
        path = self.root/"notebooks"/"boards.json"
        path.parent.mkdir(exist_ok=True)
        entries = [dict(id=f"{i:08x}", label="L"*label_len) for i in range(n)]
        broken = json.dumps(entries).encode()[:-cut]
        path.write_bytes(broken)
        try:
            self.app.new_push_book({"cwd": "", "label": "new"})
        except ValueError:
            pass
        self.assertEqual(path.read_bytes(), broken)

    @property_test(104000, integers((1, 80), (0, 1), (0, 1), (1, 80)))
    def test_receipts_do_not_schedule_pdf_export(self, delta, fresh, terms, later):
        """仅更新读法回执或词表，不会重导往来稿；改过纸上的内容会。8276920。变辅助文件种类、页面和回执相对 PDF 的时间。"""
        root = self.root
        self.app.paper_dir = root
        self.app.notebooks = lambda: [{"id": "scratch"}]
        self.app.paper_folder = lambda nb: root
        calls = []
        self.app.export_paper = calls.append
        folder = self.app._nb_dir("scratch")
        page, pdf = folder/"p0000.json", root/"往来.pdf"
        aux = folder/("confirmed-terms.json" if terms else "p0000.read-sent.json")
        # 复用测试目录时，另一种回执也可能还在，二者都属于纸外的记录。
        for path, shift in ((pdf, 0), (page, delta if fresh else -delta), (aux, later)):
            path.touch()
            stamp = 1700000000+shift
            os.utime(path, (stamp, stamp))
        self.app.export_stale_papers()
        self.assertEqual(calls, ["scratch"] if fresh else [])

    @property_test(105000, integers((1, 8), (0, 99999), (0, 2)))
    def test_snapshot_refusal_hides_private_title(self, n, suffix, alphabet):
        """向只在本地的纸要快照，拒绝的话也得保守书名。9710879。变虚构书名的长度、字符和编号，只在内存里调用。"""
        title = ("甲", "A", "稿")[alphabet]*n + str(suffix)
        app = self.app
        app.is_local = lambda nb: True
        app.nb_title = lambda nb: title
        app.bridge = SimpleNamespace(where={"nb": "scratch"}, tablet_online=lambda: True)
        with self.assertRaises(ValueError) as caught:
            server.bridge_snapshot(SimpleNamespace(app=app, read_json=lambda: {}), None)
        self.assertIn("本地", str(caught.exception))
        self.assertNotIn(title, str(caught.exception))

    def shifted_pages(self, n, pos, delta):
        # 模拟第二台设备先挪页。每轮的布局独立，只使用临时目录里的合成本子。
        book = layout.Layout(self.root/"synthetic-order.json", "scratch", n)
        key = book.pages[pos]["key"]
        shift = 1+delta % (n-1)
        book.pages = book.pages[shift:]+book.pages[:shift]
        self.app.layout_of = lambda nb: book
        return book, key

    @property_test(106000, integers((2, 12), (0, 100), (0, 40)))
    def test_stale_index_deletes_only_named_page(self, n, pos, delta):
        """另一台设备挪过页，删除只动我眼前那页。12ed64a。生成页数、旧页码和不同的循环移位，直接走删除请求。"""
        pos %= n
        book, key = self.shifted_pages(n, pos, delta)
        before = [e["key"] for e in book.pages]
        self.app.notebook_info = lambda nb: {}
        handler = SimpleNamespace(app=self.app, read_json=lambda: dict(nb="scratch", i=pos, key=key),
                                  send_json=lambda reply: None)
        server.api_page_delete(handler, {})
        self.assertEqual([e["key"] for e in book.pages], [k for k in before if k != key])
        self.assertEqual([h["entry"]["key"] for h in book.hidden], [key])
        book.path.unlink()

    @property_test(107000, integers((2, 12), (0, 100), (0, 40), (1, 900)))
    def test_stale_index_saves_ink_under_original_key(self, n, pos, delta, x):
        """另一台设备挪了页，刚写的字仍存到拿笔时那页。12ed64a。变页数、旧页码、挪动距离和合成笔迹。"""
        pos %= n
        book, key = self.shifted_pages(n, pos, delta)
        app = self.app
        app.page_lock = Lock()
        app.paper_dir = None
        app.prep_reco = SimpleNamespace(saved=lambda *args: None)
        body = {"strokes": [stroke("sample", [(x, 2)])]}
        handler = SimpleNamespace(app=app, headers={}, read_body=lambda **kw: json.dumps(body).encode(),
                                  send_json=lambda reply: None)
        server.api_put_page(handler, dict(nb="scratch", i=pos, key=key))
        written = [e["key"] for e in book.pages if app._key_file("scratch", e["key"]).is_file()]
        self.assertEqual(written, [key])
        path = app._key_file("scratch", key)
        self.assertEqual(json.loads(path.read_text("utf-8"))["strokes"], body["strokes"])
        path.unlink()

    @property_test(108000, integers((3, 20), (2, 5), (1, 4)))
    def test_named_black_groups_stay_owed_until_read(self, n, stride, shift):
        """交稿点名的黑字，漏读的继续点名，分两次交齐就清空。4f2e3ef。变组数和两次回答所读的组，并混入已擦掉的组。"""
        app = self.app
        app.reads_lock, app.reads_seen = Lock(), {}
        live = [f"g{i}" for i in range(1, n+1)]
        loc = dict(id="sample", key="p0000", live=live, unread=live+["g999"])
        first = [gid for i, gid in enumerate(live) if (i+shift) % stride == 0]
        missing = [gid for gid in live if gid not in first]
        reads = lambda ids: [dict(type="read", anchor=g+":1", text="甲") for g in ids]
        self.assertCountEqual(app.reads_owed(loc, reads(first)), missing)
        self.assertEqual(app.reads_owed(loc, reads(missing)), [])

    @property_test(109000, integers((0, 5), (0, 20)), shrink=towards(0, 0))
    def test_wrong_registry_shape_survives_new_book(self, kind, padding):
        """登记文件能解析但内容类型错了，新建推送本要报错、保住原文件。5005665 的损坏登记保护。生成数字、空对象、空值、字符串、真假和空白填充。"""
        path = self.root/"notebooks"/"boards.json"
        path.parent.mkdir(exist_ok=True)
        raw = (" "*padding + ("0", "{}", "null", '"sample"', "true", "false")[kind]).encode()
        path.write_bytes(raw)
        with self.assertRaises(ValueError):
            self.app.new_push_book({"cwd": "", "label": "new"})
        self.assertEqual(path.read_bytes(), raw)

    def test_wrong_registry_shape_strict_and_lenient(self):
        path = self.root / "notebooks" / "boards.json"
        path.parent.mkdir()
        for value in ("0", "{}", "null", '"sample"', "true", "false"):
            for raw in (value, f" \t{value}\r\n"):
                with self.subTest(raw=raw):
                    path.write_bytes(raw.encode())
                    with self.assertRaisesRegex(ValueError, "^推送本子的登记一时读不出来，这次没动它；稍后再试$"):
                        self.app.boards(strict=True)
                    self.assertEqual(self.app.boards(), [])

    def assert_removal_preserves_registry_and_directory(self, remove):
        nb = "board:1234abcd"
        folder = self.root / "notebooks" / "board-1234abcd"
        folder.mkdir(parents=True)
        path = folder.parent / "boards.json"
        raw = b" {}\n"
        path.write_bytes(raw)
        # 模拟刚才还能查到这本和它的目录，写回前的严格读取才发现登记已坏。
        with mock.patch.object(self.app, "board_ids", return_value=[nb]), \
             mock.patch.object(self.app, "_board_dir", return_value=folder):
            with self.assertRaisesRegex(ValueError, "推送本子的登记一时读不出来"):
                remove(nb)
        self.assertEqual(path.read_bytes(), raw)
        self.assertTrue(folder.is_dir())
        self.assertEqual(list(folder.parent.glob("_deleted-*")), [])

    def test_wrong_registry_shape_survives_delete_book(self):
        self.app.books = self.root
        self.app.page_lock = Lock()
        self.app.folder_lock = Lock()
        self.assert_removal_preserves_registry_and_directory(self.app.delete_book)

    def test_wrong_registry_shape_survives_drop_push_book(self):
        self.assert_removal_preserves_registry_and_directory(self.app.drop_push_book)

    def test_wrong_registry_shape_refuses_everyday_removal(self):
        """平常的路（不换掉任何查找）：登记已坏时，删各文件夹的推送本子、拿掉没推成的那本都报错，登记和目录都不动。"""
        self.app.books = self.root
        self.app.page_lock = Lock()
        self.app.folder_lock = Lock()
        nb = "board:1234abcd"
        folder = self.root / "notebooks" / "board-1234abcd"
        folder.mkdir(parents=True)
        path = folder.parent / "boards.json"
        raw = b" {}\n"
        path.write_bytes(raw)
        for name, remove, error in (("delete_book", self.app.delete_book, KeyError),
                                    ("drop_push_book", self.app.drop_push_book, (KeyError, ValueError))):
            with self.subTest(name=name):
                with self.assertRaises(error):
                    remove(nb)
                self.assertEqual(path.read_bytes(), raw)
                self.assertTrue(folder.is_dir())
                self.assertEqual(list(folder.parent.glob("_deleted-*")), [])
