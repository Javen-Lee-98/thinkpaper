"""交稿时另存的输入 inputs.json（2026-12-17 代码整理第四批；用户 12-17 点了头，决定记录〔2026-12-17-2〕第 2 条）。

两部分：
- 直接调：submission.inputs_record 放哪些键、什么时候放原图和底图、原文；submission.watch_baselines 照原样调、只记第一次、
  记账出错不往外抛。不起服务、不建 App。
- 经服务交一次（test_prep_golden 的 Rig）：写输入出错（算的时候抛、换上文件的时候抛）时交稿照常回 200，交给 AI 的消息、
  交稿记录、图和金样一字不差，交稿文件夹里不多也不少（只是没有 inputs.json，也不留 .tmp）。金样（send_window）里
  正常交那一次的 inputs.json 本身由 test_prep_golden 比。
"""
import base64
import contextlib
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上

import server  # noqa: E402
import submission  # noqa: E402
import test_prep_golden as golden  # noqa: E402  只借 Rig、造页造请求的函数；它的测试类不导进来


def col(**kw):
    """inputs_record 只读 Collected 的这几样：用一个普通的对象代替。"""
    base = dict(start={"id": "S", "groups": [{"id": "g1"}]}, reader=None, lang="zh", book_text="原文", raw=b"\xff\xd8raw",
                base=None)
    base.update(kw)
    return SimpleNamespace(**base)


class InputsRecordTest(unittest.TestCase):
    def test_keys_and_values(self):
        c = col(reader="A", lang="en")
        rec = submission.inputs_record(c, {}, "页", (17, False), True)
        self.assertEqual(rec, {"v": 1, "start": c.start, "reader": "A", "lang": "en", "label": "页", "baseline": [17, False],
                               "book_text": "原文"})
        self.assertEqual(json.loads(json.dumps(rec)), rec)  # 写得成 JSON

    def test_book_text_only_without_reader_context(self):
        """meta 里有 reader_context（原文就在它里面）时不重存原文。"""
        rec = submission.inputs_record(col(), {"reader_context": {"book_text": "原文"}}, "页", None, True)
        self.assertNotIn("book_text", rec)
        self.assertIsNone(rec["baseline"])

    def test_crop_only_when_redrawn_and_base_when_sent(self):
        """crop.jpg 还是原样时不存原图；被服务改画过时存平板交来的那张；平板交了底图就原样存它的 base64。"""
        self.assertNotIn("images", submission.inputs_record(col(), {}, "页", None, True))
        rec = submission.inputs_record(col(), {}, "页", None, False)
        self.assertEqual(base64.b64decode(rec["images"]["crop"]), b"\xff\xd8raw")
        self.assertNotIn("base", rec["images"])
        rec = submission.inputs_record(col(base="QUJD"), {}, "页", None, True)
        self.assertEqual(rec["images"], {"base": "QUJD"})

    def test_first_other_kept(self):
        """只有别的对话看过（first 是 "other"）原样存。"""
        self.assertEqual(submission.inputs_record(col(), {}, "页", (5, "other"), True)["baseline"], [5, "other"])


class WatchBaselinesTest(unittest.TestCase):
    def hooks(self, page_baselines):
        return submission.Hooks(page_base=None, page_baselines=page_baselines, sent_records=None, attach_reco=None,
                                attach_sheet=None, attach_strips=None, attach_zooms=None, card_images=None, mark_others=None,
                                pending_read_fixes=None, corrections_for=None, submission_message=None)

    def test_passes_through_and_records_first(self):
        calls, seen = [], {"p0001": (10, False)}

        def pb(nb, sid):
            calls.append((nb, sid))
            return seen if len(calls) == 1 else {"p0001": (20, False)}

        hooks, got = submission.watch_baselines(self.hooks(pb), "p0001")
        self.assertIs(hooks.page_baselines("nb", "A"), seen)  # 交回的就是原来那个对象
        hooks.page_baselines("nb", "A")
        self.assertEqual(calls, [("nb", "A"), ("nb", "A")])
        self.assertEqual(got, [(10, False)])  # 只记第一次

    def test_missing_page_is_first_time(self):
        hooks, got = submission.watch_baselines(self.hooks(lambda nb, sid: {}), "p0001")
        hooks.page_baselines("nb", "A")
        self.assertEqual(got, [(0, True)])

    def test_not_called_records_nothing(self):
        _, got = submission.watch_baselines(self.hooks(lambda nb, sid: {}), "p0001")
        self.assertEqual(got, [])

    def test_errors(self):
        """原函数抛照样抛；交回的东西不像字典时不记账、也不抛（出包自己去 .get，在那里抛）。"""
        def bad(nb, sid):
            raise RuntimeError("故意的")
        hooks, got = submission.watch_baselines(self.hooks(bad), "p0001")
        with self.assertRaises(RuntimeError):
            hooks.page_baselines("nb", "A")
        hooks, got = submission.watch_baselines(self.hooks(lambda nb, sid: 7), "p0001")
        self.assertEqual(hooks.page_baselines("nb", "A"), 7)
        self.assertEqual(got, [])


@unittest.skipIf(sys.platform != "win32" or os.environ.get("CI"), "同金样：在开发机上生成，别的系统字体、识别不同")
class WriteFailsTest(unittest.TestCase):
    """写输入出错时交稿照常：照金样 send_window 那次交，和金样逐字一样，只是文件单里少 inputs.json。"""

    def send_window(self, stack):
        rig = golden.Rig(stack)
        strokes = golden.three_groups()
        rig.put_page(0, strokes)
        crop = dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500)
        sub_id, _ = rig.send("/api/send", golden.payload(strokes, crop, viewport={"clip": [60, 260, 460, 380], "s": 2}))
        out, _, _ = rig.collect(sub_id, ["scratch"])
        return rig, sub_id, out

    def assert_like_golden_without_inputs(self, rig, sub_id, out):
        for name in ("meta.json", "message.txt", "images.txt"):
            want = (golden.GOLDEN / f"send_window.{name}").read_bytes().decode("utf-8")
            self.assertEqual(out[name], want, f"{name}：{golden.first_diff(want, out[name])}")
        want = (golden.GOLDEN / "send_window.files.txt").read_bytes().decode("utf-8").replace("inputs.json\n", "")
        self.assertEqual(out["files.txt"], want)
        self.assertNotIn("inputs.json", out)
        d = rig.app.data / "submissions" / sub_id
        self.assertEqual([p.name for p in d.iterdir() if p.name.endswith(".tmp")], [])

    def test_copy_raises(self):
        """只让收齐时复制请求失败，交稿仍成功且不写缺了 start 的记录。"""
        real = server.copy.deepcopy
        failed = []

        def broken(value, *args, **kw):
            if isinstance(value, dict) and {"id", "page_key", "groups", "snapshot"} <= value.keys():
                failed.append(value["id"])
                raise RecursionError("故意的")
            return real(value, *args, **kw)

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(server.copy, "deepcopy", broken))
            rig, sub_id, out = self.send_window(stack)
            self.assertEqual(failed, [sub_id])
            self.assert_like_golden_without_inputs(rig, sub_id, out)

    def test_record_raises(self):
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(submission, "inputs_record", side_effect=RuntimeError("故意的")))
            rig, sub_id, out = self.send_window(stack)  # send 里断言了回 200
            self.assert_like_golden_without_inputs(rig, sub_id, out)

    def test_replace_raises(self):
        """临时文件写好了、换上那一下出错：临时文件删掉，交稿照常。"""
        real = os.replace

        def replace(src, dst):
            if Path(dst).name == submission.INPUTS_FILE:
                raise PermissionError("故意的")
            return real(src, dst)

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(server.os, "replace", side_effect=replace))
            rig, sub_id, out = self.send_window(stack)
            self.assert_like_golden_without_inputs(rig, sub_id, out)

    def test_normal_send_writes_it(self):
        """对照：不出错时有 inputs.json，和金样一样（和上面两项共用同一个造法，证明上面「没有」不是造法的问题）。"""
        with contextlib.ExitStack() as stack:
            _, _, out = self.send_window(stack)
        want = (golden.GOLDEN / "send_window.inputs.json").read_bytes().decode("utf-8")
        self.assertEqual(out["inputs.json"], want)


if __name__ == "__main__":
    unittest.main()
