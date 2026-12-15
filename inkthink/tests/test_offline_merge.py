"""两边各加了东西时合在一起存（2026-12-13 第四步第一批阶段 3）：平板拿旧版本号补存，服务器那份是别处改过的，
但服务器只多了 AI 的蓝字、平板只多了用户新写的笔迹——合在一起存，不另存 data/conflicts/、不回 409。

会撞上的三种（带队先在 947eb1a 上重现过，tmp/step4-merge/test_offline_conflict.py）：
  b2  同一台平板落下蓝字后的那次存盘到了电脑、回话丢了，重开页面（X-Client 变了）又写了字再补存；
  c   断网期间另一台设备取走了蓝字并存了页，平板拿旧 rev 补存；
  d1  断网期间另一台点了「看全文」（/api/answer/full：rev+1、by 记成那一台）。
两边都改了同一样东西的（同一笔擦了 vs 没擦、同一条 ai 收起 vs 没收起、服务器多了笔迹、页级字段不一样、reads 各改各的、
两边各多了不同的 ai）照旧另存、回 409。

    .venv\\Scripts\\python.exe -m unittest tests.test_offline_merge -v
"""
import json
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import test_server as ts  # noqa: E402

T0 = 1_700_000_000_000


def s(n, **kw):
    return dict(ts.stroke(f"s{n}", T0 + 1000 * n, 100, 100 + 40 * n), **kw)


def body(rev, strokes, ai=None, reads=None, **extra):
    return dict({"v": 1, "strokes": strokes, "ai": ai or [], "reads": reads or [], "rev": rev}, **extra)


class OfflineMergeTest(unittest.TestCase):
    setUp = ts.HttpTest.setUp
    tearDown = ts.HttpTest.tearDown
    j = ts.HttpTest.j
    call = ts.HttpTest.call

    # -- 带 X-Client 的请求（平板页面每个请求都带，app.js 的 CID：每次打开页面随机）
    def req(self, method, path, data=None, client=""):
        raw = json.dumps(data).encode() if data is not None else None
        r = urllib.request.Request(self.base + path, data=raw, method=method)
        r.add_header("X-Access", self.app.code)
        if client:
            r.add_header("X-Client", client)
        if raw is not None:
            r.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, json.loads(resp.read() or b"null"), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null"), e.headers

    def save(self, client, page, nb="scratch", i=0, key="p0000"):
        st, d, _ = self.req("PUT", f"/api/page?nb={nb}&i={i}&key={key}", page, client)
        return st, d

    def on_disk(self, nb="scratch", key="p0000"):
        return json.loads(self.app._key_file(nb, key).read_text("utf-8"))

    def kept(self):
        d = Path(self.tmp.name) / "data" / "conflicts"
        return sorted(p.name for p in d.iterdir()) if d.exists() else []

    def ai_reply(self, text="蓝字回答"):
        """AI 经 /bridge/reply 写回：先由平板发一轮，再回。只进 .pending.json（add_pending），不动页文件。"""
        self.j("POST", "/bridge/hello", {"sid": "A", "label": "idea", "cwd": "E:\\x"})
        st, sent = self.j("POST", "/api/send", ts.send_payload(target="A"))
        self.assertEqual(st, 200, sent)
        sub = self.j("GET", "/bridge/poll?sid=A")[1]["submission"]["id"]
        st, res = self.j("POST", "/bridge/reply", {"sid": "A", "submission": sub,
                                                  "items": [{"type": "question", "text": text}]})
        self.assertEqual(st, 200, res)
        return sub

    def assert_merged(self, st, d, strokes, ai_ids=()):
        self.assertEqual(st, 200, f"撞上了：{st} {d}")
        page = self.on_disk()
        self.assertEqual([x["id"] for x in page["strokes"]], strokes)
        for a in ai_ids:
            self.assertIn(a, [x.get("id") for x in page["ai"]])
        self.assertEqual(self.kept(), [])
        return page

    def assert_kept_aside(self, st, d):
        self.assertEqual(st, 409, d)
        self.assertTrue(d.get("conflict"), d)
        self.assertEqual(len(self.kept()), 1)

    # ---------- 会撞上的三种：合在一起
    def test_b2_ack_lost_then_reopen(self):
        """落下蓝字后的那次存盘到了电脑（rev 2），回话丢了：平板留底的 body 还是 rev 1。重开后（新 CID）又写了 s1。"""
        self.save("ipadA", body(0, [s(0)]))
        self.ai_reply()
        self.app.take_pending("scratch", 0, "p0000")
        ai = [{"id": "ai1", "type": "question", "text": "蓝字回答"}]
        self.assertEqual(self.save("ipadA", body(1, [s(0)], ai))[0], 200)
        st, d = self.save("ipadA-reopened", body(1, [s(0), s(1)], ai))
        self.assert_merged(st, d, ["s0", "s1"], ["ai1"])

    def test_c_other_device_takes_pending_and_saves(self):
        self.save("ipadA", body(0, [s(0)]))                                      # 底子：rev 1
        self.ai_reply()
        st, got, _ = self.req("GET", "/api/pending?nb=scratch&i=0&key=p0000", client="mac")
        self.assertEqual((st, len(got)), (200, 1))                               # mac 取走了
        ai = [{"id": "mac-ai1", "type": "question", "text": "蓝字回答", "req": got[0].get("req")}]
        self.assertEqual(self.save("mac", body(1, [s(0)], ai))[0], 200)         # 服务器 = 底子 + 蓝字，rev 2 by mac
        st, d = self.save("ipadA", body(1, [s(0), s(1)]))                        # 平板 = 底子 + 新笔迹，旧 rev
        self.assert_merged(st, d, ["s0", "s1"], ["mac-ai1"])

    def test_d1_answer_full_from_other_device(self):
        """另一台点了「看全文」（POST /api/answer/full：rev+1、by=那台的 X-Client）。"""
        author = {"sid": "A", "label": "果园", "cwd": self.tmp.name, "ai": "Codex"}
        self.j("POST", "/bridge/hello", author)
        ans = {"type": "write", "id": "fruit", "q": "收成多少？", "n": 3, "at": [10, 20], "text": "一共六斤。", "author": author}
        self.assertEqual(self.save("ipadA", body(0, [s(0)], [ans]))[0], 200)    # rev 1
        st, d, _ = self.req("POST", "/api/answer/full", {"nb": "scratch", "key": "p0000", "id": "fruit", "rev": 1}, "mac")
        self.assertEqual(st, 200, d)
        self.assertEqual((self.on_disk()["rev"], self.on_disk()["by"]), (2, "mac"))
        st, d = self.save("ipadA", body(1, [s(0), s(1)], [ans]))
        page = self.assert_merged(st, d, ["s0", "s1"], ["fruit"])
        self.assertTrue(page["ai"][0].get("moved"), page["ai"][0])               # 看全文记下的去向还在
        self.assertEqual((page["rev"], page["by"]), (3, "ipadA"))
        self.assertTrue(d.get("merged"), d)                                      # 回话里说合了、带着合好的整页
        self.assertEqual(d["rev"], 3)
        self.assertEqual([x["id"] for x in d["page"]["strokes"]], ["s0", "s1"])
        self.assertEqual(d["page"]["ai"][0]["moved"], page["ai"][0]["moved"])

    def test_stale_save_after_merge_keeps_merged_answers(self):
        """合并成功后，同一台（同一个 X-Client）拿合并前的 rev、不带合进来的蓝字和读法再来存（合并那次存盘发出后又写了一笔，
        那份存盘是合并前拼的、后到）：照「同一台连着存」覆盖，但合进来的蓝字、读法补回去，不丢（平板这时关掉也不丢）。"""
        reads = [{"text": "收成", "ids": ["s0"]}]
        self.base_then_other([{"id": "m1", "type": "note", "text": "嗯"}], reads)
        st, d = self.save("ipadA", body(1, [s(0), s(1)]))
        self.assert_merged(st, d, ["s0", "s1"], ["m1"])
        st, d = self.save("ipadA", body(1, [s(0), s(1), s(2)]))                  # 合并前拼的、后到
        self.assertEqual(st, 200, d)
        page = self.on_disk()
        self.assertEqual([x["id"] for x in page["strokes"]], ["s0", "s1", "s2"])
        self.assertEqual([a["id"] for a in page["ai"]], ["m1"])
        self.assertEqual(page["reads"], reads)
        self.assertEqual((page["by"], self.kept()), ("ipadA", []))

    def test_stale_save_after_merge_unclear_still_overwrites(self):
        """同上，但后到的那份和电脑上的分不清（少了一笔、擦了一笔）：照原来「同一台连着存」直接覆盖，不另存。"""
        self.base_then_other([{"id": "m1", "type": "note", "text": "嗯"}])
        self.save("ipadA", body(1, [s(0), s(1)]))
        st, d = self.save("ipadA", body(1, [s(0, erasedAt=T0 + 9000), s(1)]))
        self.assertEqual(st, 200, d)
        page = self.on_disk()
        self.assertEqual((page["ai"], page["strokes"][0].get("erasedAt"), self.kept()), ([], T0 + 9000, []))

    def test_stale_save_on_page_never_merged_unchanged(self):
        """没合并过的页：同一台拿旧版本号来存，照原来「同一台连着存」直接覆盖（补回蓝字只对最近合并过的页做）。"""
        self.assertEqual(self.save("ipadA", body(0, [s(0)], [{"id": "a1", "type": "note", "text": "嗯"}]))[0], 200)
        st, d = self.save("ipadA", body(0, [s(0), s(1)]))
        self.assertEqual(st, 200, d)
        self.assertEqual((self.on_disk()["ai"], len(self.on_disk()["strokes"])), ([], 2))

    def test_other_device_deletion_comes_back(self):
        """断网期间另一台撤销、打叉删掉了一笔（s1），平板那份还有它、又写了 s2：分不清是那边删了还是这边加了，当成这边加的，
        合在一起存，s1 回来了（带队定的：宁可多留字，用户再擦一次就行）。"""
        self.assertEqual(self.save("ipadA", body(0, [s(0), s(1)]))[0], 200)
        self.assertEqual(self.save("mac", body(1, [s(0)], [{"id": "m1", "type": "note", "text": "嗯"}]))[0], 200)
        st, d = self.save("ipadA", body(1, [s(0), s(1), s(2)]))
        self.assert_merged(st, d, ["s0", "s1", "s2"], ["m1"])

    # ---------- 合并的细处
    def base_then_other(self, other_ai, other_reads=None, **other_extra):
        """底子 s0（rev 1 by ipadA），另一台（mac）在底子上只加了 ai、读法、页级字段，存成 rev 2。"""
        self.assertEqual(self.save("ipadA", body(0, [s(0)]))[0], 200)
        self.assertEqual(self.save("mac", body(1, [s(0)], other_ai, other_reads, **other_extra))[0], 200)

    def test_other_reads_and_margin_merge(self):
        """另一台落下回答时常带着读法、让出批注栏（mg）、撑长了纸（h）：这些只在服务器那边多，照服务器的。"""
        reads = [{"text": "收成", "ids": ["s0"]}]
        self.base_then_other([{"id": "m1", "type": "note", "text": "嗯"}], reads, mg=True, h=2000)
        st, d = self.save("ipadA", body(1, [s(0), s(1)], h=1500))
        page = self.assert_merged(st, d, ["s0", "s1"], ["m1"])
        self.assertEqual((page["reads"], page.get("mg"), page.get("h")), (reads, True, 2000))

    def test_new_strokes_keep_tablet_order(self):
        """平板新写的笔插在它在平板上的位置（这里是夹在两笔中间），不一律接在最后。"""
        self.assertEqual(self.save("ipadA", body(0, [s(0), s(2)]))[0], 200)
        self.assertEqual(self.save("mac", body(1, [s(0), s(2)], [{"id": "m1", "type": "note", "text": "嗯"}]))[0], 200)
        st, d = self.save("ipadA", body(1, [s(0), s(1), s(2), s(3)]))
        self.assert_merged(st, d, ["s0", "s1", "s2", "s3"], ["m1"])

    def test_same_answer_twice_not_duplicated(self):
        """同一条回答两台各落了一份（不同 id、同内容）：平板那份算平板多出的 ai，分不清，照旧另存；电脑上只有一份。"""
        ans = {"type": "question", "text": "蓝字回答", "at": [10, 20]}
        self.base_then_other([dict(ans, id="mac-ai1", t=1)])
        st, d = self.save("ipadA", body(1, [s(0), s(1)], [dict(ans, id="ipad-ai1", t=2)]))
        self.assert_kept_aside(st, d)
        self.assertEqual([a["id"] for a in self.on_disk()["ai"]], ["mac-ai1"])

    def test_server_extra_answer_has_twin_in_tablet(self):
        """服务器多出的那条在平板那份里有同一条回答的副本（换了 id）：判不清，照旧另存。"""
        ans = {"type": "question", "text": "蓝字回答", "at": [10, 20]}
        self.assertEqual(self.save("ipadA", body(0, [s(0)], [dict(ans, id="a1", t=1)]))[0], 200)
        self.assertEqual(self.save("mac", body(1, [s(0)], [dict(ans, id="a1", t=1), dict(ans, id="a2", t=5)]))[0], 200)
        st, d = self.save("ipadA", body(1, [s(0), s(1)], [dict(ans, id="a1", t=1)]))
        self.assert_kept_aside(st, d)

    # ---------- 两边都改了同一样东西：照旧另存
    def test_same_stroke_erased_on_one_side(self):
        self.base_then_other([{"id": "m1", "type": "note", "text": "嗯"}])
        st, d = self.save("ipadA", body(1, [s(0, erasedAt=T0 + 9000), s(1)]))
        self.assert_kept_aside(st, d)

    def test_same_answer_dismissed_on_one_side(self):
        a = {"id": "a1", "type": "write", "text": "长回答", "n": 1}
        self.assertEqual(self.save("ipadA", body(0, [s(0)], [a]))[0], 200)
        self.assertEqual(self.save("mac", body(1, [s(0)], [dict(a, dismissed=True)]))[0], 200)
        st, d = self.save("ipadA", body(1, [s(0), s(1)], [a]))
        self.assert_kept_aside(st, d)

    def test_server_has_extra_stroke(self):
        self.base_then_other([], None)
        self.save("mac", body(2, [s(0), s(5)]))
        st, d = self.save("ipadA", body(1, [s(0), s(1)]))
        self.assert_kept_aside(st, d)

    def test_page_field_differs(self):
        self.base_then_other([{"id": "m1", "type": "note", "text": "嗯"}], rot=90)
        st, d = self.save("ipadA", body(1, [s(0), s(1)]))
        self.assert_kept_aside(st, d)

    def test_margin_only_on_tablet(self):
        """mg 只许服务器开、平板没开（落下批注让出的）；平板开了、服务器没开分不清。"""
        self.base_then_other([{"id": "m1", "type": "note", "text": "嗯"}])
        st, d = self.save("ipadA", body(1, [s(0), s(1)], mg=True))
        self.assert_kept_aside(st, d)

    def test_reads_changed_on_both_sides(self):
        self.assertEqual(self.save("ipadA", body(0, [s(0)], reads=[{"text": "甲", "ids": ["s0"]}]))[0], 200)
        self.assertEqual(self.save("mac", body(1, [s(0)], [{"id": "m1", "type": "note", "text": "嗯"}],
                                            [{"text": "乙", "ids": ["s0"]}]))[0], 200)
        st, d = self.save("ipadA", body(1, [s(0), s(1)], reads=[{"text": "丙", "ids": ["s0"]}]))
        self.assert_kept_aside(st, d)

    def test_both_added_different_answers(self):
        self.base_then_other([{"id": "m1", "type": "note", "text": "嗯"}])
        st, d = self.save("ipadA", body(1, [s(0), s(1)], [{"id": "p1", "type": "note", "text": "啊"}]))
        self.assert_kept_aside(st, d)

    def test_same_device_chain_unchanged(self):
        """对照：同一台（X-Client 没变）连着存，照旧直接覆盖，不走合并，回话里没有 merged。"""
        self.save("ipadA", body(0, [s(0)]))
        st, d = self.save("ipadA", body(0, [s(0), s(1)]))
        self.assertEqual(st, 200, d)
        self.assertNotIn("merged", d)


if __name__ == "__main__":
    unittest.main(verbosity=2)
