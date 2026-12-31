"""交页半路出错时盘上留下了什么（2026-12-17 帮手 G3，代码整理第三批拆 save_submission 之前，在没改的代码 d048295 上生成）。

金样 test_prep_golden 钉着**成功**时交给 AI 的消息、meta.json、文件单和图；这里钉**半路出错**时的样子。下一步要把
App.save_submission 拆成「收齐（读盘、看钟）→ 出包（纯算、只写给定的文件夹）→ 写盘」，读盘挪到前面，出错的先后会变：
先把现在是什么样钉住，拆完能逐格看出哪里变了（变了的格子是有意的，照实写进交付；不是有意的就是拆坏了）。

做法：七种交法（MODES）× 一串注入点（POINTS）。每一格在一份全新的服务（test_prep_golden.Rig）上先铺好页，再交一次，
交的时候让一个注入点抛 RuntimeError("故意的")，记四样（见 Shot.record）：
- 抛没抛：save_submission（整本交是 scan）里抛出来的类型；走 HTTP 的另记状态码（快照直接调，记「直接调」）。
- 交稿文件夹里剩哪些文件（交前交后 data/submissions 多出来的那个文件夹里的，排好序；没多出来记「没建」）。
- owed.json 里每行的 [ref, told]（没有这个文件记「没有」）。
- 这一页的页面文件、这本的 seen.json 交前交后变没变；页面文件变了的记它的 reads 里各条多了哪些键（number_submitted_reads 补的 pid）。

注入点只在 save_submission / scan 里面才抛（ARMED 见 Shot）：api_send 在 save_submission 之前、之后自己也调 page_baselines 这些，
那些不算交页路上的一步，照常跑（不然那一格只能钉住 api_send 自己，钉不到 save_submission）。每次被调到都抛（不只第一次）：
出错被吞掉的那一处（比如 printed 那段的 page_base）之后再调到，照样抛。

每种交法先跑一行「不注入」：所有注入点换成照常调原函数的探子，记下哪些调到了（「调到」），四样也记上（这一行就是成功时的样子）。
没调到的注入点记「没调到」，不再起一份服务去交（这种交法根本不调它，抛也抛不出来）；拆完以后哪个点变成调到了，「调到」那一行就红。

期望在 fixtures/prep_failpaths/failpaths.json，按交法分：{交法: {"不注入": {...}, 注入点: {...} 或 "没调到"}}。平时只比，
对不上的格子全列出来再红（不在第一格就停，好数红了几格）。确实要改（拆完、用户点了头）时重新生成：

    $env:PREP_FAILPATHS_WRITE='1'; .venv\\Scripts\\python.exe -m unittest tests.test_prep_failpaths -v; Remove-Item Env:PREP_FAILPATHS_WRITE

生成时每种交法整排跑两遍（两份全新的服务），两遍一样才写（同金样的规矩）。记的东西里没有投递编号、临时目录、时刻
（文件名、owed 的 ref 和 told、变没变），不用另去掉。笔迹、页、请求借 test_prep_golden 的造法；为了让「页面文件变没变」这一列
活着，几种交法的页上放了一条还没编号的更正（带 fix、没有 pid：unnumbered），交的时候 number_submitted_reads 会给它补号写回。

另有两项不是金样的 owed 测试（OwedConcurrencyTest）：两个线程同时交同一页、交页算完 owed 到写完之间别的线程改 owed.json。
在 d048295 上故意改坏过几处（原图 crop.jpg 挪到 load_page 之后、owed 的写单挪出 finally、number_submitted_reads 挪到最后、
去掉从算到写拿着的 file_lock）看它红、改回来绿：改了哪、哪几格红，见任务文件夹 g3/REPORT.md。
"""
import contextlib
import functools
import json
import os
import sys
import threading
import traceback
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上

import inksheet  # noqa: E402
import label_strips  # noqa: E402
import pages  # noqa: E402
import paragraphs  # noqa: E402
import prompt  # noqa: E402
import recognize  # noqa: E402
import red_runs  # noqa: E402
import relations  # noqa: E402
import stitch  # noqa: E402
import submission  # noqa: E402
import vocab  # noqa: E402
import test_prep_golden as golden  # noqa: E402  只借造页、造请求的函数和 Rig；它的测试类不导进来，不会在这里再跑一遍

EXPECT = Path(__file__).resolve().parent / "fixtures" / "prep_failpaths" / "failpaths.json"
WRITE = os.environ.get("PREP_FAILPATHS_WRITE", "").strip() == "1"  # cmd 的 set X=1 && … 会带上尾巴的空格
BASELINE = "不注入"
NOT_CALLED = "没调到"

# 注入点：模块函数按「模块.名字」（交页时按模块属性在调用时取，拆完照样被调到），App 上读盘的方法按「App.名字」（实例上换）。
MODULE_POINTS = (
    (pages, "render_page"), (pages, "paint_submission_labels"), (pages, "printed_mask"), (pages, "render_card"),
    (stitch, "plan"), (stitch, "w_tiles"), (stitch, "render"), (stitch, "render_window"),
    (paragraphs, "table"), (inksheet, "sheet_pages"), (label_strips, "render"), (relations, "describe"),
    (red_runs, "extend_answered"), (red_runs, "lone_marks"), (prompt, "build_message"), (prompt, "build_scan_message"),
    (vocab, "pick"), (recognize, "recognize_lang"),
    # 交稿时另存输入（2026-12-17 代码整理第四批）：这一步出错只少了 inputs.json，交稿照常（App.write_inputs 接住）
    (submission, "inputs_record"),
)
APP_POINTS = ("page_base", "page_text", "page_role", "page_label", "page_baselines", "load_page", "vocab_for", "owed_for",
              "corrections_for", "pending_read_fixes", "card_images", "mark_others", "submission_message", "record_owed",
              "number_submitted_reads", "sent_records")
POINTS = tuple(f"{m.__name__}.{n}" for m, n in MODULE_POINTS) + tuple(f"App.{n}" for n in APP_POINTS)


def unnumbered(read):
    """一条更正过的读法去掉段号（pid）：像旧更正第一次交稿前那样，交的时候 number_submitted_reads 给它补号、写回页面文件。"""
    return {k: v for k, v in read.items() if k != "pid"}


class Armed:
    """注入点只在 save_submission / scan 里面才算（depth > 0）；线程池里的活也在这段时间里，一起算。
    raised：从最外一层抛出来的异常的类型名。"""

    def __init__(self):
        self.depth = 0
        self.raised = None

    def wrap(self, orig):
        @functools.wraps(orig)
        def call(*args, **kwargs):
            self.depth += 1
            try:
                return orig(*args, **kwargs)
            except BaseException as e:
                if self.depth == 1:
                    self.raised = type(e).__name__
                raise
            finally:
                self.depth -= 1
        return call


class Shot:
    """一格：一份全新的服务，铺好一种交法的页，交一次（可带一个注入点），记四样。"""

    def __init__(self, stack, mode):
        self.stack, self.mode = stack, mode
        self.rig = golden.Rig(stack)
        # 500 会打印 traceback（Handler.fail），两百多格会刷屏：这一格里收掉
        stack.enter_context(mock.patch.object(traceback, "print_exception"))
        self.nb, self.watch, self.fire = MODES[mode](self.rig, stack)
        self.armed = Armed()
        app = self.rig.app
        for name in ("save_submission", "scan"):
            stack.enter_context(mock.patch.object(app, name, self.armed.wrap(getattr(app, name))))

    def target_of(self, point):
        mod, name = point.rsplit(".", 1)
        if mod == "App":
            return self.rig.app, name
        return next(m for m, n in MODULE_POINTS if m.__name__ == mod and n == name), name

    def patch(self, point, inject, calls):
        """把注入点换掉：被调到时（只算 save_submission / scan 里面的）记进 calls；inject 真时抛，不然照常调原函数。"""
        obj, name = self.target_of(point)
        orig = getattr(obj, name)
        armed = self.armed

        @functools.wraps(orig)
        def call(*args, **kwargs):
            if armed.depth > 0:
                calls.add(point)
                if inject:
                    raise RuntimeError("故意的")
            return orig(*args, **kwargs)
        self.stack.enter_context(mock.patch.object(obj, name, call))

    def files(self):
        return {p.name for p in (self.rig.app.data / "submissions").iterdir()} if (self.rig.app.data / "submissions").exists() else set()

    def page_files(self):
        return {i: self.rig.app._key_file(self.nb, self.rig.app.page_key(self.nb, i)) for i in self.watch}

    def record(self, inject=None):
        """交一次，交回这一格记的四样（和这次调到了哪些注入点）。inject：要抛的那个注入点；None 是「不注入」（全换成探子）。"""
        calls = set()
        for point in POINTS if inject is None else (inject,):
            self.patch(point, inject is not None, calls)
        app = self.rig.app
        subs0 = self.files()
        page0 = {i: f.read_bytes() for i, f in self.page_files().items()}
        seen_file = app._seen_file(self.nb)
        seen0 = seen_file.read_bytes() if seen_file.exists() else None
        status = self.fire(self.rig)
        new = sorted(self.files() - subs0)
        d = app.data / "submissions"
        out = {"抛": self.armed.raised or "没抛", "HTTP": status,
               "交稿文件夹": "没建" if not new else [sorted(p.relative_to(d / s).as_posix() for p in (d / s).rglob("*") if p.is_file())
                                                  for s in new]}
        owed = app.data / "owed.json"
        out["owed"] = [[r["ref"], r["told"]] for r in json.loads(owed.read_text("utf-8"))] if owed.exists() else "没有"
        out["页面文件"] = {f"p{i + 1}": diff_page(page0[i], f.read_bytes()) for i, f in self.page_files().items()}
        seen1 = seen_file.read_bytes() if seen_file.exists() else None
        out["seen.json"] = "没变" if seen0 == seen1 else "变了"
        return out, calls


def diff_page(before, after):
    """页面文件交前交后：一样记「没变」；变了记 reads 里各条多了哪些键（按条的先后合起来、排好序）。"""
    if before == after:
        return "没变"
    a, b = json.loads(before), json.loads(after)
    added = set()
    for ra, rb in zip(a.get("reads") or [], b.get("reads") or []):
        if isinstance(ra, dict) and isinstance(rb, dict):
            added |= set(rb) - set(ra)
    return {"变了": True, "reads 多了": sorted(added)}


# ---- 交法：mode(rig, stack) 铺好页（这时注入点还没换上，铺垫的交稿照常；stack 是这一格的，交的时候也要开着的开关进它），
# 交回（本子, 要看的页序, fire）。
# fire(rig) 交那一次：走 HTTP 的交回状态码，快照直接调、交回「直接调」。出错的不往外抛（抛的类型由 Armed 记）。

def http(path, body):
    def fire(rig):
        st, _ = rig.j("POST", path, body)
        return st
    return fire


def mode_stitch_w(rig, stack):
    """空白本子整页交走 W（同金样 send_stitch_pbox 那页，0.3 的比例）：页上三条更正（这里去掉段号，交的时候补），
    右上角一条长回答、卡片上有还没交的红字（同 send_only_stitch 那页）：整页交时卡片画成图（card_images → pages.render_card）。"""
    strokes = golden.stitch_strokes()
    rig.put_page(0, strokes, ai=[golden.long_answer(3850, 80)],
                 reads=[unnumbered(r) for r in golden.stitch_pbox_reads(strokes)])
    return "scratch", [0], http("/api/send", golden.payload(strokes, golden.STITCH_CROP))


def window_reads(strokes):
    """three_groups 那页上 g1（黑字）一条还没编号的更正。"""
    return [unnumbered(golden.corrected_read(strokes, "g1", "f1", "F=ma", "F=mn", "P1"))]


def mode_window(rig, stack):
    """空白本子单页交、带 viewport：走窗口图（同金样 send_window），g1 上一条还没编号的更正。"""
    strokes = golden.three_groups()
    rig.put_page(0, strokes, reads=window_reads(strokes))
    crop = dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500)
    return "scratch", [0], http("/api/send", golden.payload(strokes, crop, viewport={"clip": [60, 260, 460, 380], "s": 2}))


def mode_doc_owed(rig, stack):
    """文档页整页交、服务画号（unlabeled，同金样 send_doc_labels），owed.json 里先有一行要提醒的 x1（这次消息里列出、told 加一），
    这次又带一条文档上采纳的新决定 x3（写完记成新的一行，同 send_owed_new）；g3（右边远处的黑字）一条还没编号的更正。"""
    nb = golden.doc_book(rig)
    strokes = golden.doc_strokes()
    item, verdict = golden.new_doc_suggestion()
    rig.put_page(0, strokes, nb, ai=golden.suggestions() + [item],
                 reads=[unnumbered(golden.corrected_read(strokes, "g3", "f1", "动量", "动最", "P1"))])
    rig.app.record_owed("20990101-000000-beef", "A", nb, [{"s": "s1", "ref": "x1", "key": rig.app.page_key(nb, 0), "page": None}])
    crop = dict(x0=0, y0=0, x1=1000, y1=800, scale=1, w=1000, h=800)
    return nb, [0], http("/api/send", golden.payload(strokes, crop, nb=nb, unlabeled=True, verdicts=[verdict]))


def mode_only(rig, stack):
    """套索只圈 g2（同金样 send_pbox_only：页上 P1、P2 两条更正，这里去掉段号；请求带 images.base 底图）。"""
    strokes, reads = golden.pbox_page()
    rig.put_page(0, strokes, reads=[unnumbered(r) for r in reads])
    crop = dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500)
    req = golden.payload(strokes, crop, in_sel=lambda g: g["id"] == "g2", only=True)
    req["images"]["base"] = golden.tinted(800, 500)
    return "scratch", [0], http("/api/send", req)


def mode_snapshot(rig, stack):
    """快照（同金样 snapshot）：直接调 save_submission(snapshot=True, reader="A")；g1 上一条还没编号的更正（快照不补号）。"""
    strokes = golden.three_groups()
    rig.put_page(0, strokes, reads=window_reads(strokes))
    crop = dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500)
    req = golden.payload(strokes, crop, target="")

    def fire(rig):
        try:
            rig.app.save_submission(req, snapshot=True, reader="A")
        except Exception:  # noqa: BLE001 - 类型由 Armed 记
            pass
        return "直接调"
    return "scratch", [0], fire


def mode_send_all(rig, stack):
    """整本交（POST /api/send-all，origin=tablet，走 scan）：第 1 页是 pbox_page（两条更正去掉段号，scan 里 number_submitted_reads
    补号），第 2 页是加的页（同金样 send_all 的第 2 页）。"""
    strokes, reads = golden.pbox_page()
    rig.put_page(0, strokes, reads=[unnumbered(r) for r in reads])
    st, _ = rig.j("POST", "/api/notebook/addpage?nb=scratch", b"")
    assert st == 200, st
    rig.put_page(1, golden.word("m", golden.T0 + 200_000, 100, 120, 30, 3) + golden.word("w", golden.T0 + 260_000, 120, 260, 30, 2, red=True))
    return "scratch", [0, 1], http("/api/send-all", {"nb": "scratch", "target": "A", "only_new": False})


def mode_doc_aside(rig, stack):
    """文档页整页交、服务画号，开关 pages.SET_ASIDE_TOUCHING 开着（默认关；同金样 test_lasso_touching_print_only_circled 那页）：
    g1、g2 压在第一行印刷字上，哪张图上都不标，进对号条（attach_strips → label_strips.render）。别的交法都走不到对号条，
    只为这一处加这一种。"""
    stack.enter_context(mock.patch.object(pages, "SET_ASIDE_TOUCHING", True))
    nb = golden.doc_book(rig)
    word, t0 = golden.word, golden.T0
    strokes = word("k", t0, 150, 150, 20, 3) + word("m", t0 + 30_000, 350, 150, 20, 3) + word("z", t0 + 60_000, 150, 600, 20, 3)
    rig.put_page(0, strokes, nb)
    crop = dict(x0=0, y0=0, x1=1000, y1=800, scale=1, w=1000, h=800)
    return nb, [0], http("/api/send", golden.payload(strokes, crop, nb=nb, unlabeled=True))


MODES = {"stitch_w": mode_stitch_w, "window": mode_window, "doc_owed": mode_doc_owed, "only": mode_only,
         "snapshot": mode_snapshot, "send_all": mode_send_all, "doc_aside": mode_doc_aside}


def grid(mode):
    """一种交法整排：先「不注入」（探子记下调到了哪些点），调到的点各起一份服务注入一次，没调到的记「没调到」。"""
    with contextlib.ExitStack() as stack:
        base, called = Shot(stack, mode).record()
    out = {BASELINE: dict(base, 调到=sorted(called))}
    for point in POINTS:
        if point not in called:
            out[point] = NOT_CALLED
            continue
        with contextlib.ExitStack() as stack:
            out[point] = Shot(stack, mode).record(point)[0]
    return out


def show(cell):
    return json.dumps(cell, ensure_ascii=False, sort_keys=True)


@unittest.skipIf(sys.platform != "win32" or os.environ.get("CI"), "同金样：在开发机上生成，别的系统字体、识别不同")
class PrepFailPathsTest(unittest.TestCase):
    def check(self, mode, alive):
        """alive(base)：「不注入」那一行该有的样子（证明四样里要看的那几列是活的，不是永远「没变」）。生成时先查它再写；
        平时先逐格比（对不上的全列出来，「不注入」那一行也在里面），都对上了再查它。"""
        outs = [grid(mode) for _ in range(2 if WRITE else 1)]
        if WRITE:
            alive(outs[0][BASELINE])
            diff = [p for p in outs[0] if show(outs[0][p]) != show(outs[1].get(p))]
            self.assertFalse(diff, f"{mode} 两遍不一样，不写：{diff}")
            EXPECT.parent.mkdir(parents=True, exist_ok=True)
            want = json.loads(EXPECT.read_text("utf-8")) if EXPECT.exists() else {}
            want[mode] = outs[0]
            EXPECT.write_bytes((json.dumps({k: want[k] for k in sorted(want)}, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
            return
        if not EXPECT.exists():
            self.fail(f"没有期望 {EXPECT.name}，先用 PREP_FAILPATHS_WRITE=1 生成")
        want = json.loads(EXPECT.read_text("utf-8")).get(mode)
        if want is None:
            self.fail(f"期望里没有交法 {mode}，先用 PREP_FAILPATHS_WRITE=1 生成")
        got = outs[0]
        red = [p for p in sorted(set(want) | set(got), key=lambda p: (p != BASELINE, p)) if show(want.get(p)) != show(got.get(p))]
        if red:
            lines = [f"  {p}\n    期望：{show(want.get(p))}\n    现在：{show(got.get(p))}" for p in red]
            self.fail(f"{mode}：{len(red)} 格对不上\n" + "\n".join(lines))
        alive(got[BASELINE])

    def test_stitch_w(self):
        def alive(base):
            self.assertEqual(base["抛"], "没抛")
            self.assertEqual(base["页面文件"]["p1"], {"变了": True, "reads 多了": ["pid"]})
            self.assertEqual(base["seen.json"], "变了")
            self.assertIn("locator.png", base["交稿文件夹"][0])  # 走了 W
            self.assertIn("card-1.png", base["交稿文件夹"][0])
        self.check("stitch_w", alive)

    def test_window(self):
        def alive(base):
            self.assertEqual(base["页面文件"]["p1"], {"变了": True, "reads 多了": ["pid"]})
            self.assertEqual(base["seen.json"], "变了")
            self.assertIn("window.png", base["交稿文件夹"][0])
        self.check("window", alive)

    def test_doc_owed(self):
        def alive(base):
            self.assertEqual(base["owed"], [["x1", 1], ["x3", 0]])
            self.assertEqual(base["页面文件"]["p1"], {"变了": True, "reads 多了": ["pid"]})
            self.assertEqual(base["seen.json"], "变了")
            self.assertIn("App.page_base", base["调到"])
            self.assertIn("pages.printed_mask", base["调到"])
        self.check("doc_owed", alive)

    def test_only(self):
        def alive(base):
            self.assertEqual(base["页面文件"]["p1"], {"变了": True, "reads 多了": ["pid"]})
            self.assertIn("pages.paint_submission_labels", base["调到"])
        self.check("only", alive)

    def test_snapshot(self):
        def alive(base):
            self.assertEqual(base["HTTP"], "直接调")
            self.assertEqual(base["页面文件"]["p1"], "没变")  # 快照不补号
            self.assertEqual(base["seen.json"], "没变")
        self.check("snapshot", alive)

    def test_send_all(self):
        def alive(base):
            self.assertEqual(base["页面文件"]["p1"], {"变了": True, "reads 多了": ["pid"]})
            self.assertEqual(base["seen.json"], "变了")
            self.assertIn("p002.png", base["交稿文件夹"][0])
        self.check("send_all", alive)

    def test_doc_aside(self):
        def alive(base):
            self.assertIn("label-strips.png", base["交稿文件夹"][0])
            self.assertIn("label_strips.render", base["调到"])
        self.check("doc_aside", alive)

    def test_zz_every_point_reached_somewhere(self):
        """每个注入点至少在一种交法里调到（不然名字写错了的点会永远记成「没调到」，这一格白钉）。只看期望文件。"""
        if not EXPECT.exists():
            self.skipTest("还没有期望")
        want = json.loads(EXPECT.read_text("utf-8"))
        reached = {p for m in want.values() for p in m[BASELINE]["调到"]}
        self.assertEqual(sorted(set(POINTS) - reached), [])


class OwedConcurrencyTest(unittest.TestCase):
    """不是金样（2026-12-17 帮手 G3）：owed.json 的写法挪动以后（第三批块 2：交页开头算、写时在锁里重读、只加增量），
    别的线程在算和写之间改的不能被盖掉、两次交页的加一不能丢。d048295 上第二批从算到写都拿着 file_lock，这两项都该过；
    把 save_submission 里 hold.enter_context(self.file_lock) 那一行去掉，两项都红（见 g3/REPORT.md）。
    走 HTTP 会被 api_send 的 send_lock 排成先后、测不出东西，所以两项都直接调 save_submission。"""

    def doc_page(self, rig, extra_ai=(), owed=("x1",)):
        nb = golden.doc_book(rig)
        strokes = golden.doc_strokes()
        rig.put_page(0, strokes, nb, ai=golden.suggestions() + list(extra_ai))
        key = rig.app.page_key(nb, 0)
        rig.app.record_owed("20990101-000000-beef", "A", nb,
                            [{"s": f"s{k}", "ref": ref, "key": key, "page": None} for k, ref in enumerate(owed, 1)])
        crop = dict(x0=0, y0=0, x1=1000, y1=800, scale=1, w=1000, h=800)
        return nb, strokes, crop

    def test_two_sends_same_page_both_count(self):
        """两个线程同时交同一页，都要提醒 x1：交完 x1 的 told 是 2（两次的加一都在）。
        submission_message（算完 owed 以后、写之前）放一道两边都到了才走的门（最多等 1 秒）：拿着 file_lock 的代码另一边进不来、
        门等满就走；不拿着锁、只在开头算好整份内容的写法两边都算完才写，后写的盖掉先写的，told 是 1。"""
        with contextlib.ExitStack() as stack:
            rig = golden.Rig(stack)
            nb, strokes, crop = self.doc_page(rig)
            gate = threading.Barrier(2, timeout=1)
            original = rig.app.submission_message

            def meet(*args, **kwargs):
                try:
                    gate.wait()
                except threading.BrokenBarrierError:
                    pass
                return original(*args, **kwargs)
            stack.enter_context(mock.patch.object(rig.app, "submission_message", side_effect=meet))
            results, errors = [], []

            def send():
                try:
                    results.append(rig.app.save_submission(golden.payload(strokes, crop, nb=nb)))
                except Exception as e:  # noqa: BLE001
                    errors.append(e)
            threads = [threading.Thread(target=send, daemon=True) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(60)
            self.assertFalse(any(t.is_alive() for t in threads))
            self.assertEqual(errors, [])
            self.assertEqual(len(results), 2)
            for sub_id, _ in results:
                self.assertEqual([o["ids"] for o in rig.app.load_submission(sub_id)["owed"]], [["s1"]])
            self.assertEqual([(r["ref"], r["told"]) for r in golden.owed_rows_without_t(rig)], [("x1", 2)])

    def test_settle_and_record_meanwhile(self):
        """owed.json 里先有 x1、x3 两行要提醒；交页算完 owed（两行各加一）以后、写完以前，另一个线程回报掉 x1（settle_owed）、
        又记一条新的 x9（record_owed）：交完 x1 没了、x9 在（told 0）、x3 的这次加一也在（told 1）。"""
        with contextlib.ExitStack() as stack:
            rig = golden.Rig(stack)
            item, _ = golden.new_doc_suggestion()
            nb, strokes, crop = self.doc_page(rig, extra_ai=[item], owed=("x1", "x3"))
            original = rig.app.submission_message
            done, threads = threading.Event(), []

            def other():
                rig.app.settle_owed(["x1"])
                rig.app.record_owed("20990102-000000-cafe", "A", nb,
                                    [{"s": "s9", "ref": "x9", "key": rig.app.page_key(nb, 0), "page": None}])
                done.set()

            def meanwhile(*args, **kwargs):
                if not threads:
                    t = threading.Thread(target=other, daemon=True)
                    threads.append(t)
                    t.start()
                    done.wait(0.5)  # 拿着 file_lock 的代码在这里等不到（另一个线程进不了锁），等满就走
                return original(*args, **kwargs)
            stack.enter_context(mock.patch.object(rig.app, "submission_message", side_effect=meanwhile))
            sub_id, _ = rig.app.save_submission(golden.payload(strokes, crop, nb=nb))
            self.assertEqual(len(threads), 1)
            threads[0].join(5)
            self.assertFalse(threads[0].is_alive())
            self.assertTrue(done.is_set())
            self.assertEqual(rig.app.load_submission(sub_id)["owed"], [{"sub": "20990101-000000-beef", "page": None, "ids": ["s1", "s2"]}])
            self.assertEqual([(r["ref"], r["told"]) for r in golden.owed_rows_without_t(rig)], [("x3", 1), ("x9", 0)])

    def test_apply_owed_keeps_meanwhile_changes(self):
        """直接调 owed_for(..., delta=…) 和 apply_owed（2026-12-17 帮手 R4，第三批块 2）：owed.json 里先有 x1、x3 两行要提醒，
        算完（两行各要加一）以后、写之前，另一个线程回报掉 x1（settle_owed）、记一条新的 x9（record_owed）、
        别的交稿给 x3 也加了一（owed_for 立刻写）：apply_owed 以后 x1 没了、x9 在（told 0）、x3 两次加一都在（told 2）。
        整份写回（不按 (sub, ref) 认行、照算的那一刻的内容写）会是 x1 1、x3 1、没有 x9。"""
        with contextlib.ExitStack() as stack:
            rig = golden.Rig(stack)
            item, _ = golden.new_doc_suggestion()
            nb, _, _ = self.doc_page(rig, extra_ai=[item], owed=("x1", "x3"))
            before = (rig.app.data / "owed.json").read_bytes()
            delta = {}
            owed = rig.app.owed_for("A", delta=delta)
            self.assertEqual(owed, [{"sub": "20990101-000000-beef", "page": None, "ids": ["s1", "s2"]}])
            self.assertEqual((rig.app.data / "owed.json").read_bytes(), before)  # 给了 delta 只算不写

            def other():
                rig.app.settle_owed(["x1"])
                rig.app.record_owed("20990102-000000-cafe", "A", nb,
                                    [{"s": "s9", "ref": "x9", "key": rig.app.page_key(nb, 0), "page": None}])
                rig.app.owed_for("A", skip={"x9"})  # 别的交稿：x3 加一（x9 是那次刚带上的，不算）
            t = threading.Thread(target=other, daemon=True)
            t.start()
            t.join(5)
            self.assertFalse(t.is_alive())
            self.assertEqual([(r["ref"], r["told"]) for r in golden.owed_rows_without_t(rig)], [("x3", 1), ("x9", 0)])
            rig.app.apply_owed(delta)
            self.assertEqual([(r["ref"], r["sub"], r["told"]) for r in golden.owed_rows_without_t(rig)],
                             [("x3", "20990101-000000-beef", 2), ("x9", "20990102-000000-cafe", 0)])

    def test_lasso_send_skip_is_empty(self):
        """skip 的算法（第三批块 2 挪到开头以后照原来算）：带着 x1 那条决定交，整页交时 x1 是这次刚带上的，不列、不加一；
        套索交（only）时 verdicts 被扔掉，skip 是空的：x1 照样列出、加一。"""
        with contextlib.ExitStack() as stack:
            rig = golden.Rig(stack)
            nb, strokes, crop = self.doc_page(rig)
            sub_id, _ = rig.app.save_submission(golden.payload(strokes, crop, nb=nb, verdicts=golden.verdict_req()))
            self.assertEqual(rig.app.load_submission(sub_id)["owed"], [])
            self.assertEqual([(r["ref"], r["sub"], r["told"]) for r in golden.owed_rows_without_t(rig)], [("x1", sub_id, 0)])
            first = sub_id
            sub_id, _ = rig.app.save_submission(golden.payload(strokes, crop, nb=nb, verdicts=golden.verdict_req(), only=True,
                                                               in_sel=lambda g: g["id"] == "g1"))
            meta = rig.app.load_submission(sub_id)
            self.assertNotIn("verdicts", meta)
            self.assertEqual(meta["owed"], [{"sub": first, "page": None, "ids": ["s1"]}])
            self.assertEqual([(r["ref"], r["sub"], r["told"]) for r in golden.owed_rows_without_t(rig)], [("x1", first, 1)])

    def test_apply_owed_bytes_same_as_whole_write(self):
        """没人插进来时，owed_for(..., delta=…) + apply_owed 写出的 owed.json 和原来 owed_for 一次读写完的逐字节一样
        （别的 owed 测试都解析成行再比，钉不住写法）。几条路都走到：加一（x1）、加一后满 OWED_TELLS 删掉（x3）、那条建议
        已经不采纳了删掉（x2）、别的对话满了删掉（B 的 x1）、别的对话没满留着（B 的 x3）、这次刚带上的不动（x9，skip）。"""
        with contextlib.ExitStack() as stack:
            rig = golden.Rig(stack)
            item, _ = golden.new_doc_suggestion()
            nb, _, _ = self.doc_page(rig, extra_ai=[item], owed=())
            key = rig.app.page_key(nb, 0)

            def row(sub, sid, ref, s, told):
                return {"sub": sub, "sid": sid, "nb": nb, "key": key, "page": None, "s": s, "ref": ref, "told": told, "t": 1765900000}
            seed = json.dumps([row("20990101-000000-beef", "A", "x1", "s1", 0), row("20990101-000000-beef", "A", "x3", "s2", 2),
                               row("20990101-000000-beef", "A", "x2", "s3", 0), row("20990102-000000-cafe", "B", "x1", "s1", 3),
                               row("20990102-000000-cafe", "B", "x3", "s2", 0), row("20990103-000000-f00d", "A", "x9", "s4", 0)],
                              ensure_ascii=False).encode("utf-8")
            f = rig.app.data / "owed.json"
            f.write_bytes(seed)
            whole = rig.app.owed_for("A", skip={"x9"})
            want = f.read_bytes()
            f.write_bytes(seed)
            delta = {}
            self.assertEqual(rig.app.owed_for("A", skip={"x9"}, delta=delta), whole)
            self.assertEqual(f.read_bytes(), seed)
            rig.app.apply_owed(delta)
            self.assertEqual(f.read_bytes(), want)
            self.assertEqual([(r["sid"], r["ref"], r["told"]) for r in json.loads(want)], [("A", "x1", 1), ("B", "x3", 0), ("A", "x9", 0)])

    def test_apply_owed_full_after_other_bump(self):
        """同上：x1 已提醒过一次（told 1），这次算出要加一（加完 2，还不满 OWED_TELLS=3）；写之前别的交稿也给它加了一（told 2）。
        apply_owed 重读再加一满了 3：删掉这一行（同两次交稿先后各读各写时第二次满了删掉）。
        x1 被回报掉以后又被另一次投递重新记下（同 ref、新的 sub）：旧的那次算出的加一不落到新行上。"""
        with contextlib.ExitStack() as stack:
            rig = golden.Rig(stack)
            nb, _, _ = self.doc_page(rig)
            self.assertEqual(rig.app.OWED_TELLS, 3)
            rig.app.owed_for("A")
            delta = {}
            rig.app.owed_for("A", delta=delta)
            rig.app.owed_for("A")  # 别的交稿：told 2
            rig.app.apply_owed(delta)
            self.assertEqual(golden.owed_rows_without_t(rig), [])

            delta = {}
            rig.app.record_owed("20990101-000000-beef", "A", nb,
                                [{"s": "s1", "ref": "x1", "key": rig.app.page_key(nb, 0), "page": None}])
            rig.app.owed_for("A", delta=delta)
            rig.app.settle_owed(["x1"])
            rig.app.record_owed("20990103-000000-f00d", "A", nb,
                                [{"s": "s4", "ref": "x1", "key": rig.app.page_key(nb, 0), "page": None}])
            rig.app.apply_owed(delta)
            self.assertEqual([(r["ref"], r["sub"], r["told"]) for r in golden.owed_rows_without_t(rig)],
                             [("x1", "20990103-000000-f00d", 0)])


if __name__ == "__main__":
    unittest.main()
