"""同一台平板两次存盘到达的先后乱了：旧的那份后到，不能整页盖掉新的（2026-12-14 修存盘丢字 F1、D 的服务端保险）。

平板每份存盘带一个存盘序号（地址参数 seq，同一个页面里只增不减，同一份重试用同一个号）。服务按（X-Client，页文件）
记下见过的最大号，只在内存里：比它小的是后到的旧份，一笔不写、不另存、不回 409，回话里说 stale。
不带 seq 的（旧页面）照旧「同一台连着存」直接覆盖。为什么不按版本号挡：同一台带落后版本号有正当的来路
（看全文让电脑把版本号加了一、合并后那份），撤销又是真的删笔，单看版本号和笔数分不出新旧。
复现脚本在任务文件夹 2026-12-13-astra-review\\verify-A-scripts\\f1.mjs 第 1 部分。

    .venv\\Scripts\\python.exe -m unittest tests.test_save_order -v
"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import test_server as ts  # noqa: E402
import test_offline_merge as om  # noqa: E402
from test_offline_merge import body, s  # noqa: E402


class SaveOrderTest(unittest.TestCase):
    setUp = ts.HttpTest.setUp
    tearDown = ts.HttpTest.tearDown
    j = ts.HttpTest.j
    call = ts.HttpTest.call
    req = om.OfflineMergeTest.req
    on_disk = om.OfflineMergeTest.on_disk
    kept = om.OfflineMergeTest.kept

    def save(self, client, page, seq=None, key="p0000"):
        q = f"/api/page?nb=scratch&i=0&key={key}" + (f"&seq={seq}" if seq is not None else "")
        st, d, _ = self.req("PUT", q, page, client)
        return st, d

    def ids(self):
        return [x["id"] for x in self.on_disk()["strokes"]]

    # ---------- 旧的后到
    def test_late_older_save_does_not_overwrite(self):
        """f1.mjs 第 1 部分带上序号：同一台先到的 B（两笔，seq 2）存上，后到的 A（一笔，seq 1，同一个版本号）一笔不写。"""
        st, d = self.save("cidX", body(0, [s(1), s(2)]), seq=2)
        self.assertEqual((st, d["rev"]), (200, 1), d)
        st, d = self.save("cidX", body(0, [s(1)]), seq=1)
        self.assertEqual(st, 200, d)
        self.assertTrue(d.get("stale"), d)
        self.assertNotIn("rev", d)                 # 没写，不给平板一个可以回写的版本号
        self.assertEqual(self.ids(), ["s1", "s2"])
        self.assertEqual((self.on_disk()["rev"], self.kept()), (1, []))

    def test_late_older_save_wins_over_conflict_check(self):
        """新的那份存上以后电脑那份又被别处改过：后到的旧份照样只当后到，不另存、不回 409（回 409 平板会把屏幕上的页换掉）。"""
        self.assertEqual(self.save("cidX", body(0, [s(1), s(2)]), seq=5)[0], 200)
        self.assertEqual(self.save("mac", body(1, [s(1), s(2), s(3)]))[0], 200)
        st, d = self.save("cidX", body(0, [s(1)]), seq=4)
        self.assertEqual(st, 200, d)
        self.assertTrue(d.get("stale"), d)
        self.assertEqual((self.ids(), self.kept()), (["s1", "s2", "s3"], []))

    def test_conflict_also_counts_seq(self):
        """以 409 结束的那份也记下号：比它还早的一份后到，照样不写。"""
        self.assertEqual(self.save("cidX", body(0, [s(1)]), seq=1)[0], 200)
        self.assertEqual(self.save("mac", body(1, [s(1), s(9)]))[0], 200)
        st, _ = self.save("cidX", body(1, [s(1), s(2), s(3)]), seq=3)
        self.assertEqual(st, 409)
        st, d = self.save("cidX", body(1, [s(1), s(2)]), seq=2)
        self.assertEqual(st, 200, d)
        self.assertTrue(d.get("stale"), d)
        self.assertEqual(self.ids(), ["s1", "s9"])

    # ---------- 照旧的
    def test_same_seq_retry_is_saved(self):
        """同一份重试（回话丢了、网络错）用同一个号：照常存。"""
        self.assertEqual(self.save("cidX", body(0, [s(1)]), seq=7)[0], 200)
        st, d = self.save("cidX", body(0, [s(1)]), seq=7)
        self.assertEqual(st, 200, d)
        self.assertNotIn("stale", d)
        self.assertEqual(d["rev"], 2)

    def test_newer_seq_with_old_rev_still_overwrites(self):
        """序号更大、版本号落后（看全文让电脑加了版本号、平板接着存；或撤销了一笔）：照旧「同一台连着存」，撤销的那笔不回来。"""
        self.assertEqual(self.save("cidX", body(0, [s(1), s(2)]), seq=1)[0], 200)
        st, d = self.save("cidX", body(0, [s(1)]), seq=2)
        self.assertEqual(st, 200, d)
        self.assertNotIn("stale", d)
        self.assertEqual(self.ids(), ["s1"])

    def test_no_seq_keeps_old_behaviour(self):
        """不带 seq 的旧页面（f1.mjs 第 1 部分原样）：照旧直接覆盖。已知、留着：旧页面刷新以后就带 seq 了。"""
        self.assertEqual(self.save("cidX", body(0, [s(1), s(2)]))[0], 200)
        st, d = self.save("cidX", body(0, [s(1)]))
        self.assertEqual(st, 200, d)
        self.assertEqual(self.ids(), ["s1"])

    def test_other_client_lagging_rev_still_conflicts(self):
        """f1.mjs 第 1 部分的对照：另一台带落后的版本号照旧 409；序号按台分开记，另一台的小号不算后到。"""
        self.assertEqual(self.save("cidX", body(0, [s(1), s(2)]), seq=9)[0], 200)
        st, _ = self.save("cidOther", body(0, [s(5)]), seq=1)
        self.assertEqual(st, 409)

    def test_seq_kept_per_page(self):
        """序号按页分开记：这一页的大号不挡另一页的小号。"""
        self.assertEqual(self.save("cidX", body(0, [s(1)]), seq=9)[0], 200)
        self.app.add_page("scratch")
        key = self.app.layout_of("scratch").pages[-1]["key"]
        self.assertNotEqual(key, "p0000")
        st, d = self.save("cidX", body(0, [s(2)]), seq=3, key=key)
        self.assertEqual(st, 200, d)
        self.assertNotIn("stale", d)

    def test_bad_seq_rejected(self):
        st, _ = self.save("cidX", body(0, [s(1)]), seq="x")
        self.assertEqual(st, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
