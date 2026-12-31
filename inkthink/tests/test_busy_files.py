"""别的请求正开着一个小文件读，这边要删它、换它（2026-12-30）。

Windows 上别的线程正开着的文件不让删、不让换（PermissionError）。平板取 AI 的回答（/api/pending）取完要删待处理文件，
正好碰上刷新本子列表的请求在读它，就回了 500，那条回答不出现在纸上。现在等一等再试；一直占着也要把回答交给平板，而且下次不再给一遍。
都用「开着文件、过一会儿关上」造出来，不靠碰运气。别的系统上开着的文件也能删，这些测试照样过，只是测不出这件事。

    .venv\\Scripts\\python.exe -m unittest discover -s tests
"""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # 单独跑这个文件时也找得到 test_server

from test_server import make_app, stroke  # noqa: E402

import folders  # noqa: E402

NOTE = {"req": "r1", "t": 1, "items": [{"type": "note", "anchor": "g1", "text": "你好"}], "groups": {}}
FULL = {"items": [{"type": "write", "id": "a1", "full": True, "text": "全文"}], "author": "claude", "t": 2, "fullId": "a1"}


class BusyFilesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = make_app(tmp.name)
        self.key = self.app.layout_of("scratch").pages[0]["key"]
        self.page = self.app._key_file("scratch", self.key)
        self.pend = self.app._key_file("scratch", self.key, ".pending.json")

    def busy(self, f, seconds=0.04):
        """开着 f 读，过 seconds 秒关上；seconds 是 None 时一直开着，返回的函数用来关。"""
        h = open(f, encoding="utf-8")
        self.addCleanup(h.close)
        if seconds is not None:
            t = threading.Timer(seconds, h.close)
            t.start()
            self.addCleanup(t.join)
        return h.close

    def no_write(self, f):
        """开着 f，别人只许读：不让删、不让换，也不让写。返回的函数用来关。"""
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.restype = wintypes.HANDLE
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        h = k.CreateFileW(str(f), 0x80000000, 1, None, 3, 0, None)  # GENERIC_READ、FILE_SHARE_READ、OPEN_EXISTING
        self.assertNotEqual(h, wintypes.HANDLE(-1).value)
        left = [h]

        def close():
            if left:
                k.CloseHandle(left.pop())
        self.addCleanup(close)
        return close

    def take(self):
        return [p["req"] if "req" in p else p["fullId"] for p in self.app.take_pending("scratch", 0, self.key)]

    def put(self, *entries):
        for e in entries:
            self.app.add_pending("scratch", self.key, e)

    def save(self, page, **kw):
        return self.app.put_page("scratch", 0, json.dumps(dict({"v": 1, "strokes": [], "ai": [], "reads": []}, **page)), "ipad", key=self.key, **kw)

    # -- 取回答
    def test_take_while_someone_reads(self):
        self.put(NOTE)
        self.busy(self.pend)
        self.assertEqual(self.take(), ["r1"])
        self.assertEqual(self.take(), [])
        self.assertFalse(self.pend.exists())

    def test_take_some_while_someone_reads(self):
        """全文那一份要留着，待处理文件是换成短的、不是删掉。"""
        self.put(NOTE, FULL)
        self.busy(self.pend)
        self.assertEqual(self.take(), ["r1", "a1"])
        self.assertEqual(self.take(), ["a1"])

    def test_take_while_file_stays_open(self):
        """一直没人关：平板照样拿到，下次不再给，页上也不再说有新回答；之后来的新回答照给。"""
        for extra in ([], [FULL]):
            with self.subTest(extra=len(extra)):
                self.put(NOTE, *extra)
                close = self.busy(self.pend, None)
                left = [e["fullId"] for e in extra]
                self.assertEqual(self.take(), ["r1"] + left)
                self.assertEqual(self.take(), left)
                self.assertEqual(self.app.pend_gone, {})  # 写进了文件，不是只记在内存里（服务重启也不会再给）
                self.assertEqual(self.app.reply_waiting("scratch", self.key), bool(extra))
                self.put(dict(NOTE, req="r2"))
                self.assertEqual(sorted(self.take()), sorted(["r2"] + left))
                close()
                self.assertEqual(self.take(), left)

    @unittest.skipUnless(os.name == "nt", "只有 Windows 有只许读的打开方式")
    def test_take_while_file_cannot_be_written(self):
        """连写都不让：平板照样拿到，下次不再给；放开以后文件收拾干净，新来的照给。"""
        self.put(NOTE)
        close = self.no_write(self.pend)
        self.assertEqual(self.take(), ["r1"])
        self.assertEqual(self.take(), [])
        self.assertFalse(self.app.reply_waiting("scratch", self.key))
        self.assertEqual(self.app.unplaced("scratch"), {})
        close()
        self.put(dict(NOTE, req="r2"))
        self.assertEqual(self.take(), ["r2"])
        self.assertFalse(self.pend.exists())
        self.assertEqual(self.app.pend_gone, {})

    def test_landed_while_someone_reads(self):
        """平板报「落好了」（存页时带 landed）：删得掉，下次不再给。"""
        self.put(NOTE)
        got = self.app.take_pending("scratch", 0, self.key, hold=True)
        self.busy(self.pend, None)
        self.save({"strokes": [stroke("s1", 1000, 100, 100)], "landed": [got[0]["tk"]]})
        self.assertEqual(self.take(), [])

    # -- 存页
    def test_save_while_someone_reads_page(self):
        self.save({"strokes": [stroke("s1", 1000, 100, 100)]})
        self.busy(self.page)
        self.assertEqual(self.save({"strokes": [stroke("s1", 1000, 100, 100), stroke("s2", 2000, 100, 200)], "rev": 1})["rev"], 2)
        self.assertEqual(len(json.loads(self.app.load_page("scratch", 0))["strokes"]), 2)

    def test_save_full_answer_while_someone_reads_pending(self):
        """全文落好、存页以后拿掉队列里那一份：占着也不能让平板以为没存上。"""
        self.put(FULL)
        self.busy(self.pend, None)
        self.save({"ai": [{"id": "a1", "type": "write", "full": True, "text": "全文"}]})
        self.assertEqual(self.take(), [])

    # -- 别的小文件
    def test_other_small_files(self):
        self.app.pair_device("甲", "192.0.2.2")
        self.busy(self.app._devices_file())
        self.app.pair_device("乙", "192.0.2.3")
        self.assertEqual([d["name"] for d in self.app.devices()], ["甲", "乙"])
        folders.save(self.app.data, [{"id": "f1", "name": "一", "items": []}])
        self.busy(folders.path_of(self.app.data))
        folders.save(self.app.data, [{"id": "f1", "name": "二", "items": []}])
        self.assertEqual(folders.load(self.app.data)[0]["name"], "二")


if __name__ == "__main__":
    unittest.main()
