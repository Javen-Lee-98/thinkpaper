"""出包两半（server.pack_meta、pack_message）直接调（2026-12-17 代码整理第三批块 3，帮手 R5）。

不起服务、不建 App、不用 mock：手工造一份 submission.Collected（造页、造请求的写法从 test_prep_golden 抄来，不 import 它），
口子给普通的函数（server.plain_hooks 交回固定的底图、起算时刻和页面名，要 App 的那几样换成这里的小函数），
在临时文件夹里调出包两半，断言具体的值：meta 里的几个键、写了哪些文件、消息里有哪几句。
另各给一例 given（直接给结果）：给了的那一样，对应的口子换成一调就抛的函数，钉住「给了就不调」。
金样（test_prep_golden）钉的是经 App 交页时逐字节不变；这里钉的是出包不靠 App 也能跑、口子和 given 各管什么。
"""
import copy
import dataclasses
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上

from PIL import Image  # noqa: E402

import pages  # noqa: E402
import server  # noqa: E402
import submission  # noqa: E402

T0 = 1_700_000_000_000  # 笔迹的时刻都是定的（平板的时钟）
SUB = "20261217-120000-abcd"
KEY = "p0001"
BASE_H = 1414.0  # 口子交回的底图高度（空白纸、没有底图字节）
LABEL = "测试页"


# ---- 造页、造请求（抄自 test_prep_golden，别的测试文件改了不牵动这里）

def glyph(sid, t0, x, y, size, red=False):
    """一个「字」：一竖一横两笔，size 是它的高。"""
    ss = [{"id": sid + "a", "t0": t0, "w": 2.1, "pts": [[x, y, 0.5, 0], [x, y + size, 0.5, 60]]},
          {"id": sid + "b", "t0": t0 + 100, "w": 2.1,
           "pts": [[x - size / 3, y + size / 2, 0.5, 0], [x + size / 3, y + size / 2, 0.5, 60]]}]
    if red:
        for s in ss:
            s["c"] = "r"
    return ss


def word(sid, t0, x, y, size, n, red=False):
    """n 个字连着写的一行（一组），字间隔 300 毫秒。"""
    return [s for k in range(n) for s in glyph(f"{sid}{k}", t0 + 300 * k, x + size * 1.1 * k, y, size, red)]


def three_groups():
    """草稿本一页：一行黑字（g1），下面左右两处红笔问题（g2、g3）。"""
    return (word("k", T0, 100, 100, 30, 4) + word("q", T0 + 60_000, 100, 300, 30, 3, red=True)
            + word("r", T0 + 90_000, 600, 300, 30, 2, red=True))


def stitch_strokes():
    """空白本子大画布（同金样 stitch_strokes）：六个红笔单字横着散开、黑字、远处的黑字、红笔一行、小黑字、下面的黑字。"""
    strokes = [s for i in range(6) for s in glyph(f"s{i}", T0 + 1000 * i, 100 + 720 * i, 300, 32, red=True)]
    strokes += word("b", T0 + 30_000, 400, 120, 32, 3) + word("c", T0 + 40_000, 3300, 520, 32, 3)
    strokes += word("q", T0 + 60_000, 2260, 400, 32, 3, red=True)
    strokes += word("e", T0 + 70_000, 700, 130, 16, 3) + word("d", T0 + 80_000, 400, 330, 32, 3)
    return strokes


STITCH_CROP = dict(x0=0, y0=0, x1=4000, y1=640, scale=.3, w=1200, h=192)


def doc_strokes():
    """书页上的手写：g1 黑字、g2 红笔问题（挨着 g1 下面）、g3 黑字（右边远处）。"""
    return (word("k", T0, 150, 300, 20, 4) + word("q", T0 + 60_000, 150, 360, 20, 3, red=True)
            + word("m", T0 + 120_000, 700, 600, 20, 3))


def verdict_req():
    """平板交来的两条决定：s1 文档上、采纳，s2 我写的字上、没采纳。"""
    return [{"id": "s1", "bbox": [110, 150, 700, 178], "ref": "x1", "kind": "suggest", "text": "改为：F = ma", "verdict": "yes",
             "on": "doc"},
            {"id": "s2", "bbox": [110, 216, 760, 244], "ref": "x2", "kind": "suggest", "text": "删去这句", "verdict": "no",
             "on": "mine"}]


def jpeg(w, h):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, "JPEG")
    return buf.getvalue()


def tablet_groups(strokes, in_sel=lambda g: True):
    """平板交来的分组：和服务一样分（compute_groups），带上各组的笔迹编号和圈没圈中。"""
    ids = {gid: [s["id"] for s in ss] for gid, ss in pages.group_strokes(strokes)}
    return [dict(g, inSel=in_sel(g), ids=ids.get(g["id"], [])) for g in pages.compute_groups(strokes)]


def collected(out, strokes, crop, *, nb="scratch", blank=True, snapshot=False, in_sel=lambda g: True, role=None,
              owed=(), **extra):
    """手工造一份收齐交回的东西：页、起头的 meta（像 App.collect_submission 拼的）、原图（已经写进 out/crop.jpg）。"""
    groups = tablet_groups(strokes, in_sel)
    meta = {"target": "A", "nb": nb, "page": 0, "level": "ask", "groups": groups,
            "now": max(g["t1"] for g in groups) + 5000,
            "sel": {k: crop[k] for k in ("x0", "y0", "x1", "y1")}, "crop": dict(crop),
            "page_size": {"w": 1000, "margin": 380, "h": 1414}, "include_process": True, "prev_notes": ["之前的批注"]}
    meta.update(extra)
    meta.update(nb=nb, page=0, page_key=KEY, id=SUB, snapshot=snapshot, created="2026-12-17T12:00:00",
                role=role or {"page": "blank"})
    raw = jpeg(crop["w"], crop["h"])
    (out / "crop.jpg").write_bytes(raw)
    page = {"v": 1, "strokes": strokes, "ai": [], "reads": []}
    return submission.Collected(sub_id=SUB, d=out, raw=raw, base=None, meta=meta, nb=nb, i=0, page=page, snapshot=snapshot,
                                reader=None, me="A", owed=list(owed), owed_delta={}, book_text="", blank=blank, lang="zh",
                                vocab=["动量"])


def fake_reco(nb, i, groups, only=None, page=None, join_limit=0, *, key=None, stats=None, layout=None):
    """认字的口子：挑中的组读成「认」加组号；没用存着的读法。"""
    for g in groups:
        if only is None or only(g):
            g["reco"], g["reco_lang"] = ["认" + g["id"]], "zh"
    if stats is not None:
        stats["prepared"] = []
    return 0


def boom(name):
    """一调就抛：给了 given 的那一样，对应的口子换成它。"""
    def call(*args, **kwargs):
        raise AssertionError(f"给了 given 还调了口子 {name}")
    return call


def hooks(blank=True, **over):
    """出包的口子：server.plain_hooks（固定的底图、起算时刻、页面名）+ 要 App 的那几样换成不读盘的小函数；over 换掉指定的几样。"""
    h = server.plain_hooks(base=(BASE_H, None), blank=blank, baselines={}, label=LABEL)
    plain = dict(sent_records=lambda page_key: (lambda req: None, lambda req: {}), attach_reco=fake_reco,
                 card_images=lambda page, d, prefix="", me="", cache=None: [],
                 mark_others=lambda meta, page, me, cache, shown=None: None,
                 pending_read_fixes=lambda nb, key, page, groups, only=False: [],
                 corrections_for=lambda groups, texts=(), n=5, least=3, nb=None: [])
    plain.update(over)
    return dataclasses.replace(h, **plain)


def pack(col, h, given=None):
    """出包两半，交回 (meta, 消息, out 里的文件名)。"""
    packed = server.pack_meta(col, col.d, h, given)
    text = server.pack_message(col, packed, col.d, h)
    return packed.meta, text, sorted(p.name for p in col.d.iterdir())


class PackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def test_whole_page_w(self):
        """空白本子整页交（缩得很小、字小）：走拼接，读图按写字时的窗口挑（W）；局部图、总览、字帖都写进 out，消息里列了它们。"""
        col = collected(self.out, stitch_strokes(), STITCH_CROP)
        meta, text, files = pack(col, hooks())
        self.assertTrue(meta["stitch"]["tiles"])
        self.assertTrue(meta["stitch"]["locator"])  # W：局部图不标号，号标在定位图上
        self.assertEqual(files, ["crop.jpg", "local-1.png", "local-2.png", "locator.png", "overview.png", "sheet.png"])
        self.assertFalse({"window", "zooms", "cards"} & set(meta))
        self.assertEqual(meta["reco_prepared"], [])
        self.assertEqual(meta["vocab"], ["动量"])
        self.assertEqual(meta["owed"], [])
        self.assertEqual(meta["reader_context"]["original_target"], "A")
        self.assertTrue(all(g["reco"] == ["认" + g["id"]] for g in meta["groups"]))  # 整页交：都圈中，都去认字
        self.assertIn(str(self.out / "local-1.png"), text)
        self.assertIn(str(self.out / "locator.png"), text)
        self.assertIn(LABEL, text)
        self.assertIn("动量", text)
        self.assertIn(SUB, text)

    def test_only(self):
        """套索只交圈中的 g2：g3 没圈中、记成 aside；verdicts 扔掉；不出窗口图、放大图、拼接。"""
        col = collected(self.out, three_groups(), dict(x0=80, y0=280, x1=400, y1=360, scale=2, w=640, h=160),
                        in_sel=lambda g: g["id"] == "g2", only=True, verdicts=verdict_req())
        meta, text, files = pack(col, hooks())
        by_id = {g["id"]: g for g in meta["groups"]}
        self.assertTrue(by_id["g3"].get("aside"))
        self.assertFalse(by_id["g2"].get("aside"))
        self.assertNotIn("verdicts", meta)
        self.assertFalse({"window", "zooms", "stitch"} & set(meta))
        self.assertEqual(by_id["g2"]["reco"], ["认g2"])
        self.assertNotIn("reco", by_id["g1"])  # 没圈中的黑字不认
        self.assertEqual(files, ["crop.jpg", "sheet.png"])
        self.assertIn("g2", text)
        self.assertIn(LABEL, text)

    def test_snapshot(self):
        """快照：不记 owed（键都没有）、更正读法是空的、不存改发用的 reader_context；口子 pending_read_fixes 不调。"""
        col = collected(self.out, three_groups(), dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500),
                        snapshot=True, owed=[{"sub": "x", "ids": ["s1"]}])
        meta, text, files = pack(col, hooks(pending_read_fixes=boom("pending_read_fixes")))
        self.assertIs(meta["snapshot"], True)
        self.assertNotIn("owed", meta)
        self.assertEqual(meta["read_fixes"], [])
        self.assertNotIn("reader_context", meta)
        self.assertFalse({"window", "zooms", "stitch"} & set(meta))
        self.assertIn("crop.jpg", files)
        self.assertTrue(text.startswith("【草稿纸·快照】"))

    def test_doc_labels(self):
        """文档页上整页交、平板交不带号的图（unlabeled）：号由服务画在主图上（crop.jpg 换成画了号的那张），整页交连 s 号也画。"""
        col = collected(self.out, doc_strokes(), dict(x0=0, y0=0, x1=1000, y1=800, scale=1, w=1000, h=800),
                        nb="book:doc.pdf", blank=False, role={"page": "pdf"}, unlabeled=True, verdicts=verdict_req())
        raw = col.raw
        meta, text, files = pack(col, hooks(blank=False))
        self.assertEqual(sorted(b[0] for b in meta["label_boxes"]), ["g1", "g2", "g3"])
        self.assertEqual(meta["label_aside"], [])  # 底图是 None：判不了印刷字，号照旧画
        self.assertNotIn("s1", meta["label_missing"])
        self.assertEqual([v["id"] for v in meta["verdicts"]], ["s1", "s2"])
        self.assertNotEqual((self.out / "crop.jpg").read_bytes(), raw)
        self.assertFalse({"window", "zooms", "stitch"} & set(meta))
        self.assertIn("crop.jpg", files)
        self.assertIn("s1", text)

    # ---- given：给了就不调对应的口子

    def test_given_run_of(self):
        """给了 run_of：不读交稿记录（sent_records 一调就抛），组号在里面的组算答过、记下跟着谁。"""
        col = collected(self.out, three_groups(), dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500))
        given = {"run_of": {"g3": "g2"}}
        meta, _, _ = pack(col, hooks(sent_records=boom("sent_records")), copy.deepcopy(given))
        by_id = {g["id"]: g for g in meta["groups"]}
        self.assertIs(by_id["g3"]["answered"], True)
        self.assertEqual(by_id["g3"]["run_of"], "g2")
        self.assertNotIn("run_of", by_id["g2"])
        self.assertNotIn("answered", by_id["g2"])

    def test_given_reco(self):
        """给了 reco、reco_prepared：不调 attach_reco，照给的往组里写，reco_prepared 取给的。"""
        col = collected(self.out, three_groups(), dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500))
        reco = {"g2": {"reco": ["问"], "reco_lang": "zh"}, "g9": {"reco": ["没有这组"]}}
        meta, text, _ = pack(col, hooks(attach_reco=boom("attach_reco")), {"reco": reco, "reco_prepared": ["g2"]})
        by_id = {g["id"]: g for g in meta["groups"]}
        self.assertEqual(by_id["g2"]["reco"], ["问"])
        self.assertEqual(by_id["g2"]["reco_lang"], "zh")
        self.assertNotIn("reco", by_id["g3"])
        self.assertEqual(meta["reco_prepared"], ["g2"])
        reco["g2"]["reco"].append("改了")  # 深拷贝过：调用方的改动不进 meta
        self.assertEqual(by_id["g2"]["reco"], ["问"])

    def test_given_others(self):
        """给了 others：不调 mark_others；meta 的 others、prev_by 照给的，各组 answered_by 只有给了的才有。"""
        col = collected(self.out, three_groups(), dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500),
                        others={"n": 9}, prev_by=["平板带来的"])
        col.meta["groups"][0]["answered_by"] = "平板带来的"
        others = {"n": 1, "who": [["B", 1]], "listed": 0, "bare": 0}
        given = {"others": {"others": others, "prev_by": [{"other": True, "more": []}], "answered_by": {"g2": "other"}}}
        meta, _, _ = pack(col, hooks(mark_others=boom("mark_others")), given)
        self.assertEqual(meta["others"], others)
        self.assertEqual(meta["prev_by"], [{"other": True, "more": []}])
        self.assertEqual({g["id"]: g.get("answered_by") for g in meta["groups"]}, {"g1": None, "g2": "other", "g3": None})
        # 键的先后和 App.mark_others 一样：两样都先拿掉、再先写 prev_by 后写 others（meta.json 逐字节要对得上存着的）
        keys = list(meta)
        self.assertLess(keys.index("prev_by"), keys.index("others"))
        self.assertGreater(keys.index("prev_by"), keys.index("groups"))

    def test_given_read_fixes(self):
        """给了 read_fixes：不调 pending_read_fixes，消息里列出那条更正。"""
        col = collected(self.out, three_groups(), dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500))
        fixes = [{"id": "f1", "anchor": "g1", "guess": "F=mn", "text": "F=ma"}]
        meta, text, _ = pack(col, hooks(pending_read_fixes=boom("pending_read_fixes")), {"read_fixes": fixes})
        self.assertEqual(meta["read_fixes"], fixes)
        self.assertIn("F=mn", text)

    def test_given_corrections(self):
        """给了 corrections：不调 corrections_for，消息里带上那条更正表的例子。"""
        col = collected(self.out, three_groups(), dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500))
        rows = [{"guess": "牛领", "text": "牛顿"}]
        meta, text, _ = pack(col, hooks(corrections_for=boom("corrections_for")), {"corrections": rows})
        self.assertEqual(meta["corrections"], rows)
        self.assertIn("牛领", text)

    def test_given_cards(self):
        """给了 cards：整页交时不调 card_images，直接用给的；给的是空列表时 meta 里没有 cards（同 card_images 交回空的）。"""
        col = collected(self.out, three_groups(), dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500))
        card = {"id": "w1", "n": 1, "q": "几点出门？", "img": str(self.out / "card-1.png"), "marks": ["c1"]}
        meta, text, _ = pack(col, hooks(card_images=boom("card_images")), {"cards": [card]})
        self.assertEqual(meta["cards"], [card])
        self.assertIn(str(self.out / "card-1.png"), text)
        self.assertNotIn("reader_context", meta)  # 有卡片时不存改发用的那份（同原来）

        with tempfile.TemporaryDirectory() as other:
            col = collected(Path(other), three_groups(), dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500))
            meta, _, _ = pack(col, hooks(card_images=boom("card_images")), {"cards": []})
            self.assertNotIn("cards", meta)


if __name__ == "__main__":
    unittest.main()
