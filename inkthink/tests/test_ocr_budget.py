"""ocr.recognize 的时间限额：一组里有很多行时也管得住（2026-11-21：以前只在两组之间看限额，
一组 25 行的字在忙的电脑上认了 61 秒，交出去的页要等它认完才进对话）。
不用真的识别模型：换成一个每认一行歇一会儿的假模型。"""
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

INK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(INK))

import ocr  # noqa: E402

PER_LINE = 0.05


class TestBudget(unittest.TestCase):
    def setUp(self):
        self.calls = 0

        def fake_engine(*_a, **_k):
            def run(_img, **_kw):
                self.calls += 1
                time.sleep(PER_LINE)
                return SimpleNamespace(txts=["字"])
            return run

        self.old = (ocr.AVAILABLE, ocr.engine, ocr.inksheet.reading_lines, ocr.inksheet.cell, getattr(ocr, "np", None))
        ocr.AVAILABLE, ocr.engine = True, fake_engine
        ocr.inksheet.reading_lines = lambda strokes: [[s] for s in strokes]  # 一笔算一行
        ocr.inksheet.cell = lambda line, **_k: [[0]]                      # 假的一小块图
        ocr.np = SimpleNamespace(asarray=lambda im: im)

    def tearDown(self):
        ocr.AVAILABLE, ocr.engine, ocr.inksheet.reading_lines, ocr.inksheet.cell, np = self.old
        if np is None:
            del ocr.np
        else:
            ocr.np = np

    def test_one_big_group_stops_at_the_budget(self):
        t0 = time.monotonic()
        got = ocr.recognize([("g1", list(range(40)))], budget_s=0.2)     # 认完要 2 秒
        took = time.monotonic() - t0
        self.assertEqual(got, {}, "只认了前几行的读法不能给出去")
        self.assertLess(took, 0.6, f"超了限额还在认：花了 {took:.2f} 秒")
        self.assertLess(self.calls, 12)

    def test_groups_before_the_budget_are_kept(self):
        got = ocr.recognize([("g1", [1, 2]), ("g2", list(range(40))), ("g3", [1])], budget_s=0.3)
        self.assertEqual(got, {"g1": "字字"})

    def test_everything_is_read_when_there_is_time(self):
        got = ocr.recognize([("g1", [1, 2]), ("g2", [1, 2, 3])], budget_s=5)
        self.assertEqual(got, {"g1": "字字", "g2": "字字字"})
        self.assertEqual(ocr.read_strokes([1, 2, 3]), "字字字")              # 不给期限：照旧认完


if __name__ == "__main__":
    unittest.main()
