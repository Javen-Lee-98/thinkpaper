"""蓝字取走以后断线不丢（2026-12-30，服务这一侧）：平板取的时候带 hold=1，服务不删，每份给一个标记；平板存这一页时说落好了哪几份
（页面数据里的 landed），存成了才从待处理队列里删。不带 hold 的旧页面照旧取走就删。

    .venv\\Scripts\\python.exe -m unittest tests.test_pending_hold
"""
import json
import sys
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_revision_keys as rev  # noqa: E402

import server  # noqa: E402


class PendingHold(rev.Base):
    def call(self, method, path, body=None, dev="ipad", client="c1"):
        req = urllib.request.Request(self.rig.base + path, method=method, data=None if body is None else json.dumps(body).encode())
        for k, v in {"X-Access": self.app.code, "X-Client": client, "Content-Type": "application/json"}.items():
            req.add_header(k, v)
        # dev 是 None 时不替换：走真的请求头（用访问码的认地址，这里都是本机，算同一台）
        with rev.mock.patch.object(self.app, "device", (lambda: (dev, client)) if dev else self.app.device):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    return r.status, json.loads(r.read()), r.headers
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read()), e.headers

    def add(self, text="答", key="p0001", **extra):
        entry = {"req": "20261230-120000-aaaa", "t": 1, "items": [{"type": "note", "text": text}], **extra}
        self.app.add_pending(self.nb, key, entry)
        return entry

    def file(self, key="p0001", nb=None):
        return self.app._key_file(nb or self.app.current_nb(self.nb), key, ".pending.json")

    def queue(self, key="p0001"):
        f = self.file(key)
        return json.loads(f.read_text("utf-8")) if f.exists() else []

    def take(self, hold=True, key="p0001", gen=0, **who):
        q = {"nb": self.nb, "i": 1, "key": key, "gen": gen, **({"hold": 1} if hold else {})}
        code, items, head = self.call("GET", "/api/pending?" + urllib.parse.urlencode(q), **who)
        self.assertEqual(code, 200, items)
        self.later = head.get("X-Pending-Later")
        return items

    def save(self, landed=None, rev_=0, key="p0001", gen=0, seq=None, tag="b", **who):
        page = {"v": 1, "strokes": [rev.fx.word(tag, rev.fx.T0, 150, 300, 20, 1)[0]], "ai": [], "reads": []}
        if landed is not None:
            page["landed"] = landed
        page["rev"] = rev_
        q = {"nb": self.nb, "i": 1, "key": key, "gen": gen, **({} if seq is None else {"seq": seq})}
        return self.call("PUT", "/api/page?" + urllib.parse.urlencode(q), page, **who)[:2]

    # -- 取了不删，存成了才删

    def test_kept_until_saved(self):
        entry = self.add()
        got, = self.take()
        self.assertEqual({k: v for k, v in got.items() if k != "tk"}, entry)
        self.assertEqual(self.queue(), [entry], "取了还在，存的样子一字不变")
        self.assertEqual(self.take(), [got], "断线、刷新以后再取，是同一份、同一个标记")
        self.assertEqual(self.save([got["tk"]])[0], 200)
        self.assertEqual(self.queue(), [])
        self.assertFalse(self.file().exists())
        page = json.loads(self.app._key_file(self.nb, "p0001").read_text("utf-8"))
        self.assertNotIn("landed", page, "不写进页面文件")

    def test_only_the_landed_ones_go(self):
        a, b = self.add("一"), self.add("二")
        first = self.take()[0]
        c = self.add("三")
        self.save([first["tk"]])
        self.assertEqual(self.queue(), [b, c])
        self.assertNotIn(a, self.queue())

    def test_save_without_landed_keeps_queue(self):
        self.add()
        self.take()
        self.assertEqual(self.save()[0], 200)
        self.assertEqual(len(self.queue()), 1)

    def test_old_tablet_takes_and_deletes(self):
        entry = self.add()
        self.assertEqual(self.take(hold=False), [entry])
        self.assertEqual(self.queue(), [])

    # -- 没存成就不删

    def test_conflict_keeps_queue(self):
        self.add()
        tk = self.take()[0]["tk"]
        self.assertEqual(self.save(tag="x", dev="mac", client="c9")[0], 200)
        self.assertEqual(self.save(tag="y", dev="mac", client="c9", rev_=1)[0], 200)
        with rev.mock.patch.object(server, "merge_offline", return_value=None):
            code, _ = self.save([tk], rev_=0)
        self.assertEqual(code, 409)
        self.assertEqual(len(self.queue()), 1)
        for f in (self.app.data / "conflicts").glob("*.json"):
            self.assertNotIn("landed", f.read_text("utf-8"))

    def test_stale_and_gone_keep_queue(self):
        self.add()
        tk = self.take()[0]["tk"]
        self.assertEqual(self.save(seq=5)[0], 200)
        code, res = self.save([tk], rev_=1, seq=3)
        self.assertEqual((code, res.get("stale")), (200, True))
        self.assertEqual(len(self.queue()), 1)

    def test_queue_trouble_does_not_fail_the_save(self):
        self.add()
        tk = self.take()[0]["tk"]
        with rev.mock.patch.object(self.app, "drop_pending", side_effect=OSError("x")):
            self.assertEqual(self.save([tk])[0], 200)

    # -- 换版

    def test_after_update_and_rename(self):
        """旧版上取的、落的，存的时候电脑上已经换了版、改了名：删的是 B 现在的队列，别的页的不动。"""
        self.add("B 的")
        self.add("A 的", key="p0000")
        tk = self.take()[0]["tk"]
        old, new = self.nb, self.update("XABC", src=self.src.with_name("renamed.pdf"))
        self.assertNotEqual(old, new)
        self.assertEqual(len(self.queue("p0002")), 1)
        self.assertEqual(self.save([tk])[0], 200)
        self.assertEqual(self.queue("p0002"), [])
        self.assertEqual(len(self.queue("p0001")), 1)

    # -- 几台平板

    def test_other_tablet_waits(self):
        self.add()
        got = self.take()
        self.assertEqual(self.take(dev="mac", client="c9"), [], "一台取着，别的平板不再取，免得各落一遍")
        self.assertEqual(self.take(hold=False, dev="mac", client="c9"), [])
        self.assertEqual(len(self.queue()), 1, "旧页面取也不把它删掉")
        self.assertEqual(self.take(), got)
        with rev.mock.patch.object(self.app, "PEND_LENT_MS", 0):
            self.assertEqual(self.take(dev="mac", client="c9"), got, "那台一直没回来：给别的")

    def test_reloaded_page_on_same_tablet(self):
        self.add()
        got = self.take()
        self.assertEqual(self.take(client="c2"), [])
        self.assertEqual(self.later, "1")
        with rev.mock.patch.object(self.app, "PEND_LENT_SAME_MS", 0):
            self.assertEqual(self.take(client="c2"), got)

    def test_reloaded_page_real_headers(self):
        self.add()
        got = self.take(dev=None)
        self.assertEqual(self.take(dev=None, client="c2"), [])
        self.assertEqual((self.later, self.take(dev=None)), ("1", got))

    # -- 卡片红字：回写时带上它答的那次交了哪几笔

    def test_card_marks_come_from_the_record(self):
        sub = "20261230-120000-aaaa"
        items = [{"type": "write", "card": 1, "cid": "k1", "text": "答"}]
        for meta, want in (({"cards": [{"id": "k1", "marks": ["a"]}]}, {"k1": ["a"]}), ({}, {}), ({"kind": "scan"}, False)):
            with self.subTest(meta=meta), rev.mock.patch.object(self.app, "load_submission", return_value=meta):
                self.add(items=items, req=sub, t=str(meta))
                self.assertEqual(self.take(hold=False)[-1]["cardMarks"], want)
        self.app.scan_cards[sub] = {"k1": ["a", "b"]}
        self.add(items=items, req=sub)
        self.assertEqual(self.take(hold=False)[0]["cardMarks"], {"k1": ["a", "b"]})
        self.add(items=items, req="direct-1")
        self.assertNotIn("cardMarks", self.take(hold=False)[0])
        self.add(items=[{"type": "note", "text": "x"}], req=sub)
        self.assertNotIn("cardMarks", self.take(hold=False)[0])


if __name__ == "__main__":
    unittest.main()
