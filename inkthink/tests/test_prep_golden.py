"""交页的金样（2026-12-15 分段计时第 0 段）：交给 AI 的消息、存下的交稿记录，改代码前后一字不差。

下一段要在交页的代码（server.py 的 api_send、api_send_all、save_submission、scan，pages.py 的 FITZ_LOCK）里加分段计时，
规矩是交给 AI 的消息（message.txt）和存下的交稿记录（meta.json）改前改后一字不差。这里在没改的代码（a80c79d）上，
六种交法各存一份金样，放在 fixtures/prep_golden/：<情形>.meta.json、<情形>.message.txt、<情形>.files.txt
（投递文件夹里有哪些文件，排好序，一行一个）。平时只比；确实要改消息、记录（用户点了头）时重新生成：

    $env:PREP_GOLDEN_WRITE='1'; .venv\\Scripts\\python.exe -m unittest tests.test_prep_golden -v; Remove-Item Env:PREP_GOLDEN_WRITE

生成时每个情形在两份全新的服务上各交一次，两次不一样就不写。
比之前去掉每次都变的：投递编号（<SUB>）、created（<CREATED>）、临时目录（<TMP>，路径分隔符统一成 /）、
加页时随机的页键（按页序换成 <KEY1>…）。服务在 Windows 上按 CRLF 写这两份文件，比之前换成 LF（金样是 LF）。
单页交时每组里认字加的几个键排在哪跟线程先后走，挪到组的最后再比（见 steady_groups）。
Windows 手写识别换成固定的假结果（fake_reco），不跟机器走。笔迹、组、请求都写在这个文件里，别的测试文件改了不牵动金样。
金样在开发机（Windows）上生成；别的系统字体、识别不同，不比。

2026-12-17 补（帮手 G，save_submission 拆「这次交的范围」和认字前的「方案」之前，在没改的代码 28dca68 上生成）：
- 图也逐字节比：每个情形另有 <情形>.images.txt，投递文件夹里每张 .png、.jpg 一行「文件名 sha256」，排好序。
  生成时两份服务各交一次一样、再换新进程跑三遍也一样，所以没有哪张图不比。
- 情形加到十七种（见各 test_ 的说明）：文档页服务画号、owed 记账（另存交完以后的 owed.json，去掉 t）、P 框整页和套索、
  长回答卡片、套索和快照走拼接、文档页套索走放大图、文档页快照只标圈中的、整本只交新写的、W 一张读图都没挑到的退路。
  这些页、请求是照着「范围」条件故意改反能变红来造的（改反哪处、谁变红，见任务文件夹的 REPORT.md）：改页面数据时照顾到。
- 情形要另存别的文件时，build 交回第三样 {文件名: 原文}，照同样的办法去掉每次都变的（.json 按 JSON 里的写法换临时目录）。

2026-12-17 再补（帮手 G2，在没改的代码 1164e69 上生成）：三种金样情形（拼接页上不留的 P 框、整本交里不留的 P 框、
同一次交既提醒旧的又记新的 owed）和两项不是金样的 owed 行为测试（told 在 owed_for 那一刻就写回）。改反哪处、谁变红，
见任务文件夹 g2/REPORT.md。

2026-12-17 第四批（交稿时另存输入，用户 12-17 点了头）：单页交、快照的交稿文件夹里多一个 inputs.json，各情形的
<情形>.files.txt 照规矩重生成（多一行 inputs.json；meta、消息、图一字节没变，整本交那三种没动），另加 <情形>.inputs.json
（同样去掉每次都变的）。金样里有、这次没出的文件也算对不上（golden 里另查）。
"""
import base64
import contextlib
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import py310  # noqa: E402,F401  Python 3.10 的 unittest 没有 enterContext（3.11 才加），在这里补上

import pymupdf as fitz  # noqa: E402
from PIL import Image  # noqa: E402

import pages  # noqa: E402
import recognize  # noqa: E402
import server  # noqa: E402

GOLDEN = Path(__file__).resolve().parent / "fixtures" / "prep_golden"
WRITE = os.environ.get("PREP_GOLDEN_WRITE", "").strip() == "1"  # cmd 的 set X=1 && … 会带上尾巴的空格
NAMES = ("meta.json", "message.txt", "files.txt", "images.txt")
IMAGE_SUFFIXES = (".png", ".jpg")
T0 = 1_700_000_000_000  # 笔迹的时刻都是定的（平板的时钟），不用 time.time()
SUB_RE = re.compile(r"\d{8}-\d{6}-[0-9a-f]{4}")
RANDOM_KEY = re.compile(r"b[0-9a-f]{8}")


def glyph(sid, t0, x, y, size, red=False):
    """一个「字」：一竖一横两笔，size 是它的高（同 test_inksheet.glyph）。"""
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


def fake_reco(groups, split_lines=None, *, joined=()):
    """Windows 识别的替身：单组读成「认」加第一笔的编号，合认的一串读成「合」加组号；都按中文认。"""
    out = {gid: {"text": ["认" + ss[0]["id"]], "lang": "zh"} for gid, ss in groups}
    for ids, _ in joined:
        out[ids] = {"text": ["合" + "+".join(ids)], "lang": "zh"}
    return out


def screenshot(w, h):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, "JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def tablet_groups(strokes, in_sel=lambda g: True):
    """平板交来的分组：和服务一样分（compute_groups），带上各组的笔迹编号和圈没圈中。"""
    ids = {gid: [s["id"] for s in ss] for gid, ss in pages.group_strokes(strokes)}
    return [dict(g, inSel=in_sel(g), ids=ids.get(g["id"], [])) for g in pages.compute_groups(strokes)]


def payload(strokes, crop, nb="scratch", in_sel=lambda g: True, **extra):
    """单页交的请求（像平板 app.js 发的）：sel 就是截图的范围。"""
    groups = tablet_groups(strokes, in_sel)
    req = {"target": "A", "nb": nb, "page": 0, "level": "ask", "groups": groups,
           "now": max(g["t1"] for g in groups) + 5000,
           "sel": {k: crop[k] for k in ("x0", "y0", "x1", "y1")}, "crop": dict(crop),
           "page_size": {"w": 1000, "margin": 380, "h": 1414}, "include_process": True, "prev_notes": ["之前的批注"],
           "images": {"crop": screenshot(crop["w"], crop["h"])}}
    req.update(extra)
    return req


class Rig:
    """一份全新的服务：数据、书都在临时目录，HTTP 服务在本机随机端口，Windows 识别换成 fake_reco。
    对话 A 登记时说明用中文、所在项目是临时目录里的空文件夹（领域词表不读别处）。"""

    def __init__(self, stack):
        self.tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(mock.patch.object(recognize, "AVAILABLE", True))
        self.reco = stack.enter_context(mock.patch.object(recognize, "recognize_lang", side_effect=fake_reco))
        args = SimpleNamespace(host="127.0.0.1", port=0, config=str(self.tmp / "none.json"),
                               data=str(self.tmp / "data"), books=str(self.tmp / "books"), open=False)
        self.app = server.App(args)
        server.Handler.app = self.app
        self.httpd = server.Server(("127.0.0.1", 0), server.Handler)
        stack.callback(self.httpd.server_close)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        stack.callback(self.httpd.shutdown)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        (self.tmp / "project").mkdir()
        st, _ = self.j("POST", "/bridge/hello", {"sid": "A", "label": "MY_PAPER", "cwd": str(self.tmp / "project"), "lang": "zh"})
        assert st == 200, st

    def j(self, method, path, body=None):
        data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("X-Access", self.app.code)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                status = r.status
        except urllib.error.HTTPError as e:
            raw, status = e.read(), e.code
        return status, json.loads(raw) if raw else None

    def put_page(self, i, strokes, nb="scratch", ai=(), reads=()):
        page = {"v": 1, "strokes": strokes, "ai": list(ai), "reads": list(reads)}
        st, res = self.j("PUT", f"/api/page?nb={urllib.parse.quote(nb)}&i={i}", page)
        assert st == 200, (st, res)

    def send(self, path, body):
        st, res = self.j("POST", path, body)
        assert st == 200, (st, res)
        return res["id"], res

    def collect(self, sub_id, nbs, extras=None):
        """投递文件夹里的几样（交完马上取，不等插件来拿），去掉每次都变的。另交回原样的 meta 给各情形断言走到了哪条分支。
        extras：{文件名: 原文}，情形另要存成金样的（比如交完以后的 owed.json），照同样的办法去掉每次都变的。"""
        d = self.app.data / "submissions" / sub_id
        raw = {name: (d / name).read_bytes().decode("utf-8").replace("\r\n", "\n") for name in ("meta.json", "message.txt")}
        raw["files.txt"] = "".join(p.relative_to(d).as_posix() + "\n" for p in sorted(d.rglob("*")) if p.is_file())
        if (d / "inputs.json").is_file():  # 交稿时另存的输入（单页交、快照），本身也进金样比（2026-12-17 代码整理第四批）
            raw["inputs.json"] = (d / "inputs.json").read_bytes().decode("utf-8").replace("\r\n", "\n")
        raw.update(extras or {})
        raw["images.txt"] = "".join(f"{p.relative_to(d).as_posix()} {hashlib.sha256(p.read_bytes()).hexdigest()}\n"
                                    for p in sorted(d.rglob("*")) if p.is_file() and p.suffix in IMAGE_SUFFIXES)
        subs = [sub_id] + sorted(p.name for p in (self.app.data / "submissions").iterdir() if p.name != sub_id)
        keys = [e["key"] for nb in nbs for e in self.app.layout_of(nb).pages if RANDOM_KEY.fullmatch(e["key"])]
        roots = {str(self.tmp), str(self.tmp.resolve()), os.path.realpath(self.tmp), str(self.app.data.parent)}
        out = {name: normalize(steady_groups(text) if name == "meta.json" else text, roots, subs, keys,
                               json_mode=name.endswith(".json")) for name, text in raw.items()}
        return out, json.loads(raw["meta.json"]), raw


RECO_KEYS = ("reco", "reco_lang", "reco_join", "reco_join_more")


def steady_groups(text):
    """单页交时认字在另一个线程里跑（save_submission 的 run_reco），往组里加 reco、reco_lang 的时候，主线程正给同一批组加
    version：两边谁先，meta.json 里组的键就谁在前，现在的代码每次可能不一样（a80c79d 上生成金样时碰到过）。
    这几个键挪到每组最后、按固定顺序排，别的一字不动。服务写 meta.json 的写法（json.dumps(…, ensure_ascii=False, indent=1)）
    变了就不挪，原样去比，好让比的时候报出来。"""
    meta = json.loads(text)
    groups = meta.get("groups")
    if json.dumps(meta, ensure_ascii=False, indent=1) != text or not isinstance(groups, list):
        return text
    meta["groups"] = [{**{k: v for k, v in g.items() if k not in RECO_KEYS}, **{k: g[k] for k in RECO_KEYS if k in g}}
                      if isinstance(g, dict) else g for g in groups]
    return json.dumps(meta, ensure_ascii=False, indent=1)


def normalize(text, roots, subs, keys, json_mode):
    """临时目录（原样、长短名、正斜杠、JSON 里转义过的）→ <TMP>，后面跟着的路径分隔符统一成 /；
    这次的投递编号 → <SUB>（别的投递按编号排 → <SUB2>…）；随机的页键按页序 → <KEY1>…；created → <CREATED>。"""
    forms = set()
    for r in roots:
        forms |= {r, r.replace("\\", "/")}
        if json_mode:
            forms.add(json.dumps(r, ensure_ascii=False)[1:-1])
    for f in sorted(forms, key=len, reverse=True):
        text = text.replace(f, "<TMP>")
    for k, sub in enumerate(subs, 1):
        text = text.replace(sub, "<SUB>" if k == 1 else f"<SUB{k}>")
    for k, key in enumerate(keys, 1):
        text = text.replace(key, f"<KEY{k}>")
    # 只换 <TMP> 后面那段路径里的分隔符：meta.json 里是转义过的「\\」，不碰 \n 这类转义
    sep = r"\\\\" if json_mode else r"\\"
    text = re.sub(rf"<TMP>(?:(?:{sep}|/)[^\\/\s\"]*)+", lambda m: re.sub(sep, "/", m.group(0)), text)
    return re.sub(r'"created": "[^"]*"', '"created": "<CREATED>"', text)


def first_diff(want, got):
    a, b = want.split("\n"), got.split("\n")
    for n, (x, y) in enumerate(zip(a, b), 1):
        if x != y:
            col = next((i for i, (p, q) in enumerate(zip(x, y)) if p != q), min(len(x), len(y)))
            lo = max(0, col - 40)
            return (f"第 {n} 行第 {col + 1} 个字起不同\n  金样：{x[lo:col + 120]!r}\n  现在：{y[lo:col + 120]!r}")
    return f"前 {min(len(a), len(b))} 行一样，行数不同：金样 {len(a)} 行，现在 {len(b)} 行"


def ids_of(strokes, gid):
    """服务分出来的组 gid 里的笔迹编号。"""
    return [s["id"] for g, ss in pages.group_strokes(strokes) if g == gid for s in ss]


def tinted(w, h):
    """平板交来的底图（images.base）：淡蓝底，好认出主图是在它上面加的号（不是服务另画的白纸）。"""
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 225, 255)).save(buf, "JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def doc_book(rig):
    """书页：两行印刷字的 PDF（同 test_send_zoom）。交回本子名。"""
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((72, 100), "Newton's second law: F = m a", fontsize=14)
    p.insert_text((72, 140), "Momentum is conserved in a closed system.", fontsize=14)
    doc.save(rig.app.books / "doc.pdf")
    doc.close()
    return "book:doc.pdf"


def doc_strokes():
    """书页上的手写：g1 黑字、g2 红笔问题（挨着 g1 下面）、g3 黑字（右边远处）。字高 20（放大图要比截图大 1.5 倍以上才出）。"""
    return (word("k", T0, 150, 300, 20, 4) + word("q", T0 + 60_000, 150, 360, 20, 3, red=True)
            + word("m", T0 + 120_000, 700, 600, 20, 3))


def suggestions():
    """书页上我提的两条修改建议：x1 在文档上、采纳了；x2 在我写的字上、没采纳。"""
    return [{"id": "x1", "type": "suggest", "text": "改为：F = ma", "box": [110, 150, 700, 178], "verdict": "yes", "onDoc": True,
             "t": T0 - 5000},
            {"id": "x2", "type": "suggest", "text": "删去这句", "box": [110, 216, 760, 244], "verdict": "no", "t": T0 - 5000}]


def verdict_req():
    """平板交来的两条决定（同 app.js 发的 verdicts）：s1 对应 x1（文档上、采纳），s2 对应 x2。"""
    return [{"id": "s1", "bbox": [110, 150, 700, 178], "ref": "x1", "kind": "suggest", "text": "改为：F = ma", "verdict": "yes",
             "on": "doc"},
            {"id": "s2", "bbox": [110, 216, 760, 244], "ref": "x2", "kind": "suggest", "text": "删去这句", "verdict": "no",
             "on": "mine"}]


def pbox_page():
    """草稿本一页：g1 写「F=ma」、g2 写「牛顿定律」，各有一条更正过的读法（P1、P2，带猜的旧读法，还没交过）；
    g3 是右下远处的红笔问题（离 g2 两个字高以外，不算引用 g2）。"""
    strokes = (word("a", T0, 100, 100, 30, 4) + word("b", T0 + 30_000, 100, 250, 30, 3)
               + word("r", T0 + 90_000, 650, 420, 30, 2, red=True))

    def read(gid, rid, text, guess, pid):
        ids = ids_of(strokes, gid)
        return {"ids": ids, "text": text, "t": T0 + 100_000, "pid": pid,
                "fix": {"id": rid, "guess": guess, "live": ids, "at": T0 + 100_000}}
    return strokes, [read("g1", "f1", "F=ma", "F=mn", "P1"), read("g2", "f2", "牛顿定律", "牛领定律", "P2")]


def long_answer(x, y):
    """一条长回答（圈号 1 在 (x, y)），卡片上有一笔还没交的红字；带平板量下的排版（sheet）。"""
    sheet = {"w": 440, "h": 120, "blocks": [{"id": "a", "y": 8, "h": 30, "rows": [
        {"x": 16, "y": 0, "t": "九点出门比较稳", "fs": 20, "w": 140, "h": 30}]}]}
    return {"id": "w1", "type": "write", "t": T0 + 100_000, "text": "九点出门比较稳", "q": "几点出门？", "n": 1,
            "at": [float(x), float(y)], "seen": True, "on": [], "sheet": sheet,
            "marks": [{"id": "c1", "blk": "a", "pts": [[40, 6], [90, 18]]}]}


def stitch_strokes():
    """空白本子大画布（同 test_send_stitch）：六个红笔单字 g1–g6 横着散开、g7 黑字、g8 黑字（远处）、g9 红笔一行；
    g10 是 g7 右边的小黑字（字高 16：局部图上画不到 34 像素，圈中时进补漏字帖），g11 是 g7 下面的黑字（另成一片，
    在 g7 那片六个字高以内：rank_regions 整页交时会把它那片拉进来，套索时不拉）。"""
    strokes = [s for i in range(6) for s in glyph(f"s{i}", T0 + 1000 * i, 100 + 720 * i, 300, 32, red=True)]
    strokes += word("b", T0 + 30_000, 400, 120, 32, 3) + word("c", T0 + 40_000, 3300, 520, 32, 3)
    strokes += word("q", T0 + 60_000, 2260, 400, 32, 3, red=True)
    strokes += word("e", T0 + 70_000, 700, 130, 16, 3) + word("d", T0 + 80_000, 400, 330, 32, 3)
    return strokes


STITCH_CROP = dict(x0=0, y0=0, x1=4000, y1=640, scale=.3, w=1200, h=192)
STITCH_SEL = ("g1", "g7", "g10")  # 套索圈中：红笔单字 g1、黑字 g7、小黑字 g10
STITCH_VIEW = {"clip": [0, 60, 1100, 420], "s": 1}  # 平板眼前的窗口（只有整页交才出窗口图）
STITCH_MISSING = ["g1", "g2", "g7", "g8", "gx", "g99", 7, None]  # 平板报没标上的：圈中的、没圈中的、乱写的


def corrected_read(strokes, gid, rid, text, guess, pid):
    """组 gid 的一条更正过的读法（P 框，带猜的旧读法，还没交过；同 pbox_page 里的 read）。"""
    ids = ids_of(strokes, gid)
    return {"ids": ids, "text": text, "t": T0 + 100_000, "pid": pid,
            "fix": {"id": rid, "guess": guess, "live": ids, "at": T0 + 100_000}}


def stitch_pbox_reads(strokes):
    """stitch_strokes 那页上的三条更正（2026-12-17 帮手 G2）：g7 写「F=ma」留着（keep 真）；g8（右边远处的黑字）、
    g10（g7 右边的小字）是普通字、两个字高内没有红笔，不留（keep 假）。"""
    return [corrected_read(strokes, "g7", "f1", "F=ma", "F=mn", "P1"),
            corrected_read(strokes, "g8", "f2", "牛顿定律", "牛领定律", "P2"),
            corrected_read(strokes, "g10", "f3", "动量", "动最", "P3")]


def new_doc_suggestion():
    """书页上我后来提的另一条修改建议 x3（在文档第一行上、采纳了），和它交上来的决定（这次消息里是 s1）。"""
    box = [110, 80, 700, 108]
    return ({"id": "x3", "type": "suggest", "text": "改为：牛顿第二定律", "box": box, "verdict": "yes", "onDoc": True, "t": T0 - 5000},
            {"id": "s1", "bbox": box, "ref": "x3", "kind": "suggest", "text": "改为：牛顿第二定律", "verdict": "yes", "on": "doc"})


def owed_rows_without_t(rig):
    """交完以后的 owed.json，去掉每次都变的 t。"""
    rows = json.loads((rig.app.data / "owed.json").read_text("utf-8"))
    for r in rows:
        r.pop("t")
    return rows


def assert_read(case, rig, meta, message, reco_groups):
    """红笔组真的去认了字、出了字帖，假读法进了消息。"""
    case.assertTrue(rig.reco.called, "没去认字")
    reads = [r for g in reco_groups for r in g.get("reco") or []]
    case.assertTrue(reads, "没有组带上读法")
    case.assertTrue(any(r in message for r in reads), "消息里没有电脑识别的读法")
    case.assertTrue(meta.get("sheets"), "没出字帖")


@unittest.skipIf(sys.platform != "win32" or os.environ.get("CI"), "金样在开发机上生成，别的系统字体、识别不同")
class PrepGoldenTest(unittest.TestCase):
    def golden(self, case, build):
        """build(rig) 交一次、断言走到了那条分支，交回（投递编号, 用到的本子[, 另存的 {文件名: 原文}]）。
        生成时交两次，两次一样才写。"""
        outs = []
        for _ in range(2 if WRITE else 1):
            with contextlib.ExitStack() as stack:
                rig = Rig(stack)
                sub_id, nbs, *extras = build(rig)
                outs.append(rig.collect(sub_id, nbs, *extras)[0])
        names = NAMES + tuple(sorted(set(outs[0]) - set(NAMES)))
        if WRITE:
            for name in names:
                self.assertEqual(outs[0][name], outs[1][name], f"{case} 的 {name} 两次生成不一样，不写：{first_diff(outs[0][name], outs[1][name])}")
            GOLDEN.mkdir(parents=True, exist_ok=True)
            for name in names:
                (GOLDEN / f"{case}.{name}").write_bytes(outs[0][name].encode("utf-8"))
            return
        # 金样有、这次没出的文件（比如不再另存输入了）也算对不上：文件名单是从这次的输出取的，不另查就漏过去
        stale = sorted(p.name for p in GOLDEN.glob(f"{case}.*") if p.name[len(case) + 1:] not in names)
        if stale:
            self.fail(f"金样对不上：情形 {case} 有金样 {'、'.join(stale)}，这次交稿没出这几样")
        for name in names:
            path = GOLDEN / f"{case}.{name}"
            if not path.exists():
                self.fail(f"{case}：没有金样 {path.name}，先用 PREP_GOLDEN_WRITE=1 生成")
            want = path.read_bytes().decode("utf-8")
            if want != outs[0][name]:
                self.fail(f"金样对不上：情形 {case}，文件 {path.name}，{first_diff(want, outs[0][name])}")

    def test_send_window(self):
        """单页交、带 viewport（平板眼前的窗口比截图小）：走窗口图（meta 里有 window），不拼接、不放大。"""
        def build(rig):
            strokes = three_groups()
            rig.put_page(0, strokes)
            crop = dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500)
            sub_id, _ = rig.send("/api/send", payload(strokes, crop, viewport={"clip": [60, 260, 460, 380], "s": 2}))
            _, meta, raw = rig.collect(sub_id, ["scratch"])
            self.assertEqual(meta["window"]["file"], "window.png")
            self.assertIn("window.png\n", raw["files.txt"])
            self.assertFalse({"zooms", "stitch"} & set(meta))
            assert_read(self, rig, meta, raw["message.txt"], meta["groups"])
            return sub_id, ["scratch"]
        self.golden("send_window", build)

    def test_send_zoom(self):
        """文档页上单页交，截图缩小（crop.scale 0.7 < 0.75）、不带 viewport：走放大图（meta 里有 zooms）。
        空白本子上同样缩小、字又小会先走拼接，所以放在文档页上（同 test_label_print）。"""
        def build(rig):
            doc = fitz.open()
            p = doc.new_page(width=595, height=842)
            p.insert_text((72, 100), "Newton's second law: F = m a", fontsize=14)
            p.insert_text((72, 140), "Momentum is conserved in a closed system.", fontsize=14)
            doc.save(rig.app.books / "sample.pdf")
            doc.close()
            nb = "book:sample.pdf"
            # 字高 20：放大图按字高定倍数，要比截图大 1.5 倍以上才出（inksheet.zoom_blocks）
            strokes = word("k", T0, 150, 300, 20, 4) + word("q", T0 + 60_000, 150, 420, 20, 3, red=True)
            rig.put_page(0, strokes, nb)
            crop = dict(x0=0, y0=0, x1=1380, y1=800, scale=.7, w=966, h=560)
            sub_id, _ = rig.send("/api/send", payload(strokes, crop, nb=nb))
            _, meta, raw = rig.collect(sub_id, [nb])
            self.assertTrue(meta["zooms"])
            self.assertEqual(meta["zooms"][0]["file"], "zoom.png")
            self.assertIn("zoom.png\n", raw["files.txt"])
            self.assertFalse({"window", "stitch"} & set(meta))
            assert_read(self, rig, meta, raw["message.txt"], meta["groups"])
            return sub_id, [nb]
        self.golden("send_zoom", build)

    def test_send_stitch(self):
        """空白本子上单页交，整页缩得很小（0.3）、字小：走拼接（meta 里有 stitch，有局部图）（同 test_replay 的拼接那页）。
        七处红笔、局部图最多四张：没轮到局部图的进补漏字帖。"""
        def build(rig):
            strokes = [s for i in range(6) for s in glyph(f"s{i}", T0 + 1000 * i, 100 + 720 * i, 300, 32, red=True)]
            strokes += word("q", T0 + 60_000, 2260, 400, 32, 3, red=True)
            rig.put_page(0, strokes)
            crop = dict(x0=0, y0=0, x1=4000, y1=640, scale=.3, w=1200, h=192)
            sub_id, _ = rig.send("/api/send", payload(strokes, crop))
            _, meta, raw = rig.collect(sub_id, ["scratch"])
            self.assertTrue(meta["stitch"]["tiles"])
            self.assertIn("local-1.png\n", raw["files.txt"])
            self.assertFalse({"window", "zooms"} & set(meta))
            assert_read(self, rig, meta, raw["message.txt"], meta["groups"])
            return sub_id, ["scratch"]
        self.golden("send_stitch", build)

    def test_send_only(self):
        """套索只交圈中的（only）：圈中左边的红笔问题 g2，右边的 g3 没圈中、记成 aside。"""
        def build(rig):
            strokes = three_groups()
            rig.put_page(0, strokes)
            crop = dict(x0=80, y0=280, x1=400, y1=360, scale=2, w=640, h=160)
            sub_id, _ = rig.send("/api/send", payload(strokes, crop, in_sel=lambda g: g["id"] == "g2", only=True))
            _, meta, raw = rig.collect(sub_id, ["scratch"])
            self.assertIs(meta["only"], True)
            by_id = {g["id"]: g for g in meta["groups"]}
            self.assertTrue(by_id["g2"]["inSel"])
            self.assertTrue(by_id["g3"].get("aside"))
            self.assertFalse({"window", "zooms", "stitch"} & set(meta))
            assert_read(self, rig, meta, raw["message.txt"], meta["groups"])
            return sub_id, ["scratch"]
        self.golden("send_only", build)

    def test_send_all(self):
        """POST /api/send-all，两页一起交（scan，origin=tablet）：第 2 页是加的页（随机的页键）。"""
        def build(rig):
            rig.put_page(0, three_groups())
            st, _ = rig.j("POST", "/api/notebook/addpage?nb=scratch", b"")
            self.assertEqual(st, 200)
            rig.put_page(1, word("m", T0 + 200_000, 100, 120, 30, 3) + word("w", T0 + 260_000, 120, 260, 30, 2, red=True))
            sub_id, res = rig.send("/api/send-all", {"nb": "scratch", "target": "A", "only_new": False})
            self.assertEqual(res["pages"], 2)
            _, meta, raw = rig.collect(sub_id, ["scratch"])
            self.assertEqual(meta["kind"], "scan")
            self.assertEqual(sorted(meta["pages"]), ["1", "2"])
            self.assertTrue(RANDOM_KEY.fullmatch(meta["pages"]["2"]["key"]))
            for no in ("1", "2"):
                self.assertIn(f"p00{no}.png\n", raw["files.txt"])
            recognition = [r for p in meta["pages"].values() for r in p["recognition"].values()]
            assert_read(self, rig, meta, raw["message.txt"], recognition)
            return sub_id, ["scratch"]
        self.golden("send_all", build)

    def test_snapshot(self):
        """快照：直接调 save_submission(snapshot=True, reader=…)（插件要快照、平板交回来那条，见 api_snapshot）。"""
        def build(rig):
            strokes = three_groups()
            rig.put_page(0, strokes)
            crop = dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500)
            req = payload(strokes, crop, target="")
            sub_id, _ = rig.app.save_submission(req, snapshot=True, reader="A")
            _, meta, raw = rig.collect(sub_id, ["scratch"])
            self.assertIs(meta["snapshot"], True)
            self.assertFalse({"window", "zooms", "stitch"} & set(meta))
            assert_read(self, rig, meta, raw["message.txt"], meta["groups"])
            return sub_id, ["scratch"]
        self.golden("snapshot", build)

    # ---- 2026-12-17 补的情形（帮手 G）：save_submission 拆之前，把「这次交的范围」和认字前的「方案」各条路都盖上

    def send_doc_labels(self, rig):
        """书页上整页交，平板交不带号的图（unlabeled）、带两条决定：号由服务画在主图上，整页交连 s 号也画。"""
        nb = doc_book(rig)
        strokes = doc_strokes()
        rig.put_page(0, strokes, nb, ai=suggestions())
        crop = dict(x0=0, y0=0, x1=1000, y1=800, scale=1, w=1000, h=800)
        with mock.patch.object(pages, "paint_submission_labels", wraps=pages.paint_submission_labels) as paint:
            sub_id, _ = rig.send("/api/send", payload(strokes, crop, nb=nb, unlabeled=True, verdicts=verdict_req()))
        _, meta, raw = rig.collect(sub_id, [nb])
        self.assertEqual(paint.call_count, 1, "主图不是在平板交的图上加号")
        drawn = [x["id"] for x in paint.call_args.args[2]]
        self.assertEqual(drawn, ["g1", "g2", "g3", "s1", "s2"])  # 整页交：所有组和带框的 s 号
        self.assertNotIn("s1", meta["label_missing"])
        self.assertEqual(sorted(b[0] for b in meta["label_boxes"]), ["g1", "g2", "g3"])
        self.assertIn("label_aside", meta)
        self.assertEqual([v["id"] for v in meta["verdicts"]], ["s1", "s2"])
        self.assertFalse({"window", "zooms", "stitch"} & set(meta))
        return sub_id, nb, strokes, crop, meta, raw

    def test_send_doc_labels(self):
        """文档页、服务画号（unlabeled）：整页交，主图上画 g 号和 s 号，有 label_boxes、label_aside。"""
        def build(rig):
            sub_id, nb, _, _, meta, raw = self.send_doc_labels(rig)
            assert_read(self, rig, meta, raw["message.txt"], meta["groups"])
            return sub_id, [nb]
        self.golden("send_doc_labels", build)

    def test_send_owed(self):
        """owed 记账：接着上一情形（文档上采纳了 s1）再整页交一次普通的，消息里提醒 s1 还没回报。另存交完以后的 owed.json
        （told 加一：单页交时 owed_for 只算、写单在写盘那一段执行，2026-12-17 第二批起；以前是读的时候就写回）：去掉每次都变的 t。"""
        def build(rig):
            first, nb, strokes, crop, _, _ = self.send_doc_labels(rig)
            sub_id, _ = rig.send("/api/send", payload(strokes, crop, nb=nb))
            _, meta, raw = rig.collect(sub_id, [nb])
            self.assertEqual(meta["owed"], [{"sub": first, "page": None, "ids": ["s1"]}])
            self.assertNotIn("verdicts", meta)
            rows = json.loads((rig.app.data / "owed.json").read_text("utf-8"))
            self.assertEqual([(r["ref"], r["told"]) for r in rows], [("x1", 1)])
            for r in rows:
                r.pop("t")
            return sub_id, [nb], {"owed.json": json.dumps(rows, ensure_ascii=False, indent=1)}
        self.golden("send_owed", build)

    def send_pbox(self, rig, **extra):
        strokes, reads = pbox_page()
        rig.put_page(0, strokes, reads=reads)
        crop = dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500)
        req = payload(strokes, crop, **extra)
        req["images"]["base"] = tinted(800, 500)
        with mock.patch.object(pages, "paint_submission_labels", wraps=pages.paint_submission_labels) as paint, \
                mock.patch.object(pages, "render_page", wraps=pages.render_page) as render:
            sub_id, _ = rig.send("/api/send", req)
        _, meta, raw = rig.collect(sub_id, ["scratch"])
        # 主图走「平板交的底图上只加号」：在底图上加号，不另画；底色还是底图的淡蓝
        self.assertEqual(paint.call_count, 1)
        self.assertFalse(render.called)
        with Image.open(rig.app.data / "submissions" / sub_id / "crop.jpg") as im:
            r, g, b = im.convert("RGB").getpixel((5, 5))
        self.assertGreater(b - r, 30, "主图的底色不是平板交的底图")
        self.assertFalse({"window", "zooms", "stitch"} & set(meta))
        return sub_id, meta, raw, [x["id"] for x in paint.call_args.args[2]]

    def test_send_pbox(self):
        """P 框：页上有更正过的读法，排出带 pid 的段落行；请求带 images.base，整页交。P1 写着「=」留着，P2 是普通字、
        附近没有新红笔，不留（keep 假：不进字帖）；两条更正都没交过，进 read_fixes。"""
        def build(rig):
            sub_id, meta, raw, drawn = self.send_pbox(rig)
            rows = {r["group"]: r for r in meta["paragraphs"]}
            self.assertEqual({g: (r["pid"], r["keep"]) for g, r in rows.items()}, {"g1": ("P1", True), "g2": ("P2", False)})
            self.assertEqual(drawn, ["g3", "P1", "P2"])  # 带 P 框的组不标 g 号，标 P 号
            self.assertEqual([f["id"] for f in meta["read_fixes"]], ["f2", "f1"])
            assert_read(self, rig, meta, raw["message.txt"], meta["groups"])
            return sub_id, ["scratch"]
        self.golden("send_pbox", build)

    def test_send_pbox_only(self):
        """P 框、套索只圈 g2：圈中的 P2 也留（keep 真），read_fixes 只有圈中的 f2，没圈中的红笔 g3 记成 aside。"""
        def build(rig):
            sub_id, meta, raw, drawn = self.send_pbox(rig, in_sel=lambda g: g["id"] == "g2", only=True)
            self.assertIs(meta["only"], True)
            rows = {r["group"]: r for r in meta["paragraphs"]}
            self.assertEqual({g: (r["pid"], r["keep"]) for g, r in rows.items()}, {"g1": ("P1", True), "g2": ("P2", True)})
            self.assertEqual(drawn, ["P1", "P2"])  # 套索：没圈中的 g3 不标号
            self.assertEqual([f["id"] for f in meta["read_fixes"]], ["f2"])
            self.assertTrue({g["id"]: g for g in meta["groups"]}["g3"].get("aside"))
            return sub_id, ["scratch"]
        self.golden("send_pbox_only", build)

    def test_send_card(self):
        """长回答卡片：页上一条长回答、卡片上有还没交的红字；整页交，卡片画成图一起交。"""
        def build(rig):
            strokes = three_groups()
            rig.put_page(0, strokes, ai=[long_answer(700, 120)])
            crop = dict(x0=0, y0=0, x1=800, y1=500, scale=1, w=800, h=500)
            sub_id, res = rig.send("/api/send", payload(strokes, crop))
            _, meta, raw = rig.collect(sub_id, ["scratch"])
            self.assertEqual([(c["id"], c["n"], c["marks"]) for c in meta["cards"]], [("w1", 1, ["c1"])])
            self.assertIn("card-1.png\n", raw["files.txt"])
            self.assertEqual(res["cards"], {"w1": ["c1"]})
            return sub_id, ["scratch"]
        self.golden("send_card", build)

    def stitch_page(self, rig):
        strokes = stitch_strokes()
        rig.put_page(0, strokes, ai=[long_answer(3850, 80)])
        return strokes

    def test_send_only_stitch(self):
        """空白本子、整页缩得很小（同 test_send_stitch），套索只圈 g1、g7：走拼接（stitch），但不走 W（没有 locator.png，
        局部图照旧带号）；带着 viewport 也不出窗口图；label_missing 只留圈中的；卡片上的红字不随套索交。"""
        def build(rig):
            strokes = self.stitch_page(rig)
            sub_id, _ = rig.send("/api/send", payload(strokes, STITCH_CROP, in_sel=lambda g: g["id"] in STITCH_SEL, only=True,
                                                      viewport=STITCH_VIEW, label_missing=STITCH_MISSING))
            _, meta, raw = rig.collect(sub_id, ["scratch"])
            self.assertIs(meta["only"], True)
            self.assertTrue(meta["stitch"]["tiles"])
            self.assertIn("local-1.png\n", raw["files.txt"])
            self.assertNotIn("locator.png\n", raw["files.txt"])
            self.assertNotIn("locator", meta["stitch"])
            self.assertNotIn("window.png", [t["file"] for t in meta["stitch"]["tiles"]])
            self.assertEqual(meta["label_missing"], ["g1", "g7"])
            self.assertEqual(meta["stitch"]["sheet"], ["g10"])  # 圈中的小字进补漏字帖（套索按圈中挑，不按问题挑）
            self.assertNotIn("g11", [k for t in meta["stitch"]["tiles"] for k in t["groups"]])  # 挨着的没圈中的那片不拉进来
            self.assertFalse({"window", "zooms", "cards"} & set(meta))
            by_id = {g["id"]: g for g in meta["groups"]}
            self.assertTrue(by_id["g2"].get("aside"))
            self.assertNotIn("reco", by_id["g8"])  # 没圈中的黑字不认
            return sub_id, ["scratch"]
        self.golden("send_only_stitch", build)

    def test_snapshot_stitch(self):
        """快照走拼接：同上一页，请求里也带 only（快照时不算套索，meta 里原样的 only 还在）、viewport、label_missing：
        有 stitch、没有 locator.png、不出窗口图；label_missing 不按圈中过滤；不附卡片。"""
        def build(rig):
            strokes = self.stitch_page(rig)
            req = payload(strokes, STITCH_CROP, target="", in_sel=lambda g: g["id"] in STITCH_SEL, only=True,
                          viewport=STITCH_VIEW, label_missing=STITCH_MISSING)
            sub_id, _ = rig.app.save_submission(req, snapshot=True, reader="A")
            _, meta, raw = rig.collect(sub_id, ["scratch"])
            self.assertIs(meta["snapshot"], True)
            self.assertIs(meta["only"], True)
            self.assertTrue(meta["stitch"]["tiles"])
            self.assertNotIn("locator.png\n", raw["files.txt"])
            self.assertNotIn("locator", meta["stitch"])
            self.assertEqual(meta["label_missing"], ["g1", "g2", "g7", "g8"])
            self.assertFalse({"window", "zooms", "cards"} & set(meta))
            self.assertFalse(any(g.get("aside") for g in meta["groups"]))
            return sub_id, ["scratch"]
        self.golden("snapshot_stitch", build)

    def test_send_only_zoom(self):
        """文档页上套索，截图缩小（0.7）、unlabeled、带决定：走放大图（按圈中的红笔 g2 放大）；放大图只标圈中的 g2
        （没圈中的黑字 g1 也在图里）；
        决定扔掉（套索不交 ✓/×）。"""
        def build(rig):
            nb = doc_book(rig)
            strokes = doc_strokes()
            rig.put_page(0, strokes, nb, ai=suggestions())
            crop = dict(x0=0, y0=0, x1=1380, y1=800, scale=.7, w=966, h=560)
            sub_id, _ = rig.send("/api/send", payload(strokes, crop, nb=nb, in_sel=lambda g: g["id"] == "g2", only=True,
                                                      unlabeled=True, verdicts=verdict_req()))
            _, meta, raw = rig.collect(sub_id, [nb])
            self.assertTrue(meta["zooms"])
            self.assertEqual(meta["zooms"][0]["groups"], ["g2"])
            clip = meta["zooms"][0]["clip"]
            self.assertEqual(pages.box_dist({g["id"]: g for g in meta["groups"]}["g1"]["bbox"], clip), 0)
            self.assertNotIn("verdicts", meta)
            self.assertEqual([b[0] for b in meta["label_boxes"]], ["g2"])
            self.assertFalse({"window", "stitch"} & set(meta))
            return sub_id, [nb]
        self.golden("send_only_zoom", build)

    def test_snapshot_doc_labels(self):
        """文档页上的快照、unlabeled、带决定、只圈了 g1：主图上只标圈中的组，不画 s 号（只有整页交才画）。"""
        def build(rig):
            nb = doc_book(rig)
            strokes = doc_strokes()
            rig.put_page(0, strokes, nb, ai=suggestions())
            crop = dict(x0=0, y0=0, x1=1000, y1=800, scale=1, w=1000, h=800)
            req = payload(strokes, crop, nb=nb, target="", in_sel=lambda g: g["id"] == "g1", unlabeled=True,
                          verdicts=verdict_req())
            with mock.patch.object(pages, "paint_submission_labels", wraps=pages.paint_submission_labels) as paint:
                sub_id, _ = rig.app.save_submission(req, snapshot=True, reader="A")
            _, meta, raw = rig.collect(sub_id, [nb])
            self.assertEqual([x["id"] for x in paint.call_args.args[2]], ["g1"])
            self.assertEqual([b[0] for b in meta["label_boxes"]], ["g1"])
            self.assertIn("label_aside", meta)
            return sub_id, [nb]
        self.golden("snapshot_doc_labels", build)

    def test_send_all_only_new(self):
        """整本交只交新写的（only_new）：先整本交一次（记下看到哪一笔），第 1 页又写了一行黑字；第 2 页没动，跳过。
        第 1 页新写的组 sel 真、旧的假；红笔问题还开着，字帖挑「新写的或还要回答的」，旧黑字 g1 不进。"""
        def build(rig):
            rig.put_page(0, three_groups())
            st, _ = rig.j("POST", "/api/notebook/addpage?nb=scratch", b"")
            self.assertEqual(st, 200)
            rig.put_page(1, word("m", T0 + 200_000, 100, 120, 30, 3))
            rig.send("/api/send-all", {"nb": "scratch", "target": "A", "only_new": False})
            rig.put_page(0, three_groups() + word("n", T0 + 400_000, 100, 450, 30, 3))
            sub_id, res = rig.send("/api/send-all", {"nb": "scratch", "target": "A", "only_new": True})
            self.assertEqual(res["pages"], 1)
            _, meta, raw = rig.collect(sub_id, ["scratch"])
            self.assertEqual(sorted(meta["pages"]), ["1"])
            gx = meta["pages"]["1"]["gx"]
            self.assertEqual({g: x["sel"] for g, x in gx.items()}, {"g1": False, "g2": False, "g3": False, "g4": True})
            self.assertEqual(sorted(g for s in meta["sheets"] for g in s["groups"]), ["g2", "g3", "g4"])
            return sub_id, ["scratch"]
        self.golden("send_all_only_new", build)

    def test_send_stitch_fallback(self):
        """W 一张读图都没挑到的退路（0608ea9）：同 test_send_stitch 那页（都是红笔、没有黑字）整页交两次，第二次没有新写的、
        也没有还没读法的黑字，W 没有要盖的组：plan 原样留着，照旧带号的局部图、没有 locator.png。"""
        def build(rig):
            strokes = [s for i in range(6) for s in glyph(f"s{i}", T0 + 1000 * i, 100 + 720 * i, 300, 32, red=True)]
            strokes += word("q", T0 + 60_000, 2260, 400, 32, 3, red=True)
            rig.put_page(0, strokes)
            crop = dict(x0=0, y0=0, x1=4000, y1=640, scale=.3, w=1200, h=192)
            first, _ = rig.send("/api/send", payload(strokes, crop))
            self.assertIn("locator", rig.app.load_submission(first)["stitch"])  # 第一次 W 挑到了
            sub_id, _ = rig.send("/api/send", payload(strokes, crop))
            _, meta, raw = rig.collect(sub_id, ["scratch"])
            self.assertTrue(meta["stitch"]["tiles"])
            self.assertNotIn("locator", meta["stitch"])
            self.assertIn("local-1.png\n", raw["files.txt"])
            self.assertNotIn("locator.png\n", raw["files.txt"])
            return sub_id, ["scratch"]
        self.golden("send_stitch_fallback", build)

    # ---- 2026-12-17 补的情形（帮手 G2，在没改的代码 1164e69 上）：第一批审查查出没网的两处条件、下一步要动的 owed 记账两处。
    # 每处都把条件去掉（或改反）看过变红，红了什么见任务文件夹 g2/REPORT.md。

    def test_send_stitch_pbox(self):
        """空白本子走拼接（stitch_strokes 那页，同 test_send_only_stitch，不带长回答；STITCH_CROP 0.3 的比例），页上有 P 框，整页交（走 W）：
        g7 写「F=ma」留着（keep 真），g8、g10 是普通字、附近没有红笔，不留（keep 假）。不留的 P 框组不进拼接的补漏字帖
        （submission.plan_before 里 detail 只收 keep 真的：stitch.plan 的 keep_detail 那一段不看 omit，收了就进 plan["sheet"]）。"""
        def build(rig):
            strokes = stitch_strokes()
            rig.put_page(0, strokes, reads=stitch_pbox_reads(strokes))
            sub_id, _ = rig.send("/api/send", payload(strokes, STITCH_CROP))
            _, meta, raw = rig.collect(sub_id, ["scratch"])
            rows = {r["group"]: (r["pid"], r["keep"]) for r in meta["paragraphs"]}
            self.assertEqual(rows, {"g7": ("P1", True), "g8": ("P2", False), "g10": ("P3", False)})
            self.assertTrue(meta["stitch"]["tiles"])
            self.assertIn("locator", meta["stitch"])  # 整页交走 W
            self.assertIn("g7", meta["stitch"]["sheet"])  # 留着的 P 框组进补漏字帖（keep_detail 那一段收的）
            self.assertFalse({"g8", "g10"} & set(meta["stitch"]["sheet"]))
            self.assertFalse({"window", "zooms"} & set(meta))
            return sub_id, ["scratch"]
        self.golden("send_stitch_pbox", build)

    def test_send_all_pbox(self):
        """整本交（平板交的那条，origin=tablet）一页带 P 框（pbox_page）：P2 那组（g2）是新写的普通字、附近没有新红笔，
        不留（keep 假）；同页还有开着的红笔问题 g3，所以走 scan 里挑字帖那一行，g2 不留就不进字帖（omit 过滤）。"""
        def build(rig):
            strokes, reads = pbox_page()
            rig.put_page(0, strokes, reads=reads)
            sub_id, res = rig.send("/api/send-all", {"nb": "scratch", "target": "A", "only_new": False})
            self.assertEqual(res["pages"], 1)
            _, meta, raw = rig.collect(sub_id, ["scratch"])
            self.assertEqual(meta["kind"], "scan")
            page = meta["pages"]["1"]
            self.assertEqual({r["group"]: (r["pid"], r["keep"]) for r in page["paragraphs"]},
                             {"g1": ("P1", True), "g2": ("P2", False)})
            self.assertTrue(page["gx"]["g2"]["sel"])  # 新写的：reco_wanted 收它，只有 omit 挡着
            self.assertIn("p001-sheet.png\n", raw["files.txt"])
            self.assertEqual([g for s in meta["sheets"] for g in s["groups"]], ["g1", "g3"])
            return sub_id, ["scratch"]
        self.golden("send_all_pbox", build)

    def owed_then_fail(self, rig, method):
        """接着 send_doc_labels（文档上采纳了 s1）再交一次普通的，让 App.method 抛错：交稿失败。交回失败以后的 owed.json（去掉 t）。"""
        _, nb, strokes, crop, _, _ = self.send_doc_labels(rig)
        self.assertEqual([(r["ref"], r["told"]) for r in owed_rows_without_t(rig)], [("x1", 0)])
        with mock.patch.object(rig.app, method, side_effect=RuntimeError("故意的")) as broken, \
                mock.patch.object(rig.app, "owed_for", wraps=rig.app.owed_for) as owed:
            with self.assertRaises(RuntimeError):
                rig.app.save_submission(payload(strokes, crop, nb=nb))
        self.assertTrue(broken.called)
        return owed, owed_rows_without_t(rig)

    def test_owed_told_counts_when_later_step_fails(self):
        """不是金样（钉住 1164e69 上的行为）：那时 owed_for 读的时候就把 told 加一写回，所以它之后的一步（这里是 submission_message）
        出错、交稿失败了，owed.json 里那一行的 told 也已经是 1。第二批起写单在写盘那一段由 finally 执行，出错也照写，这一例照旧要过。"""
        with contextlib.ExitStack() as stack:
            rig = Rig(stack)
            owed, rows = self.owed_then_fail(rig, "submission_message")
            self.assertTrue(owed.called)
            self.assertEqual([(r["ref"], r["told"]) for r in rows], [("x1", 1)])

    def test_owed_told_kept_when_earlier_step_fails(self):
        """不是金样：owed_for 之前的一步（corrections_for）出错，没走到 owed_for，told 还是 0。"""
        with contextlib.ExitStack() as stack:
            rig = Rig(stack)
            owed, rows = self.owed_then_fail(rig, "corrections_for")
            self.assertTrue(owed.called)  # 第三批块 2 起 owed_for 在交页开头就算了（只算不写）；没走到原来那一点，增量不执行
            self.assertEqual([(r["ref"], r["told"]) for r in rows], [("x1", 0)])

    def test_owed_told_counts_when_owed_for_fails_late(self):
        """不是金样（独立审查 V2 查出的）：owed_for 自己在算完、交回之前出错（这里是 owed.json 里 s 记成整数 12，
        交回前按编号排序时 TypeError），1164e69 上那时已经把 told 加一写回了：交稿失败，told 照样是 1。写单那样写也要这样
        （owed_for 的调用在 try 里，finally 照写），不然这一行永远不加一、之后每次单页交都失败（1164e69 上交 3 次后这一行丢掉，交稿恢复）。"""
        with contextlib.ExitStack() as stack:
            rig = Rig(stack)
            nb = doc_book(rig)
            strokes = doc_strokes()
            rig.put_page(0, strokes, nb, ai=suggestions())
            crop = dict(x0=0, y0=0, x1=1000, y1=800, scale=1, w=1000, h=800)
            rig.app.record_owed("20990101-000000-beef", "A", nb, [{"s": 12, "ref": "x1", "key": rig.app.page_key(nb, 0), "page": None}])
            with self.assertRaises(TypeError):
                rig.app.save_submission(payload(strokes, crop, nb=nb))
            self.assertEqual([(r["s"], r["told"]) for r in owed_rows_without_t(rig)], [(12, 1)])

    def owed_meanwhile(self, rig, other):
        """接着 send_doc_labels（文档上采纳了 x1）再交一次普通的；交到 submission_message 那一刻，另一个线程跑 other(nb)
        （像 bridge_reply 的 settle_owed、bridge_scan 的 record_owed 那样改 owed.json），等它做完、最多等 0.5 秒
        （file_lock 是 RLock，同一个线程会直接进去，测不出东西，所以要另一个线程），再照常出消息。交完 join 那个线程，
        交回交完以后的 owed.json（去掉 t）。"""
        _, nb, strokes, crop, _, _ = self.send_doc_labels(rig)
        original = rig.app.submission_message
        done, threads = threading.Event(), []

        def meanwhile(*args, **kwargs):
            t = threading.Thread(target=lambda: (other(nb), done.set()), daemon=True)
            threads.append(t)
            t.start()
            done.wait(0.5)
            return original(*args, **kwargs)

        with mock.patch.object(rig.app, "submission_message", side_effect=meanwhile):
            rig.send("/api/send", payload(strokes, crop, nb=nb))
        self.assertEqual(len(threads), 1)
        threads[0].join(5)
        self.assertFalse(threads[0].is_alive())
        self.assertTrue(done.is_set())
        return owed_rows_without_t(rig)

    def test_owed_settle_meanwhile_kept(self):
        """不是金样：交页算完 owed（x1 的 told 加一）以后、写完以前，另一个线程回报了 x1（settle_owed）：交完 x1 那一行没了，
        不被交页算的时候存下的旧内容盖回来。"""
        with contextlib.ExitStack() as stack:
            rig = Rig(stack)
            rows = self.owed_meanwhile(rig, lambda nb: rig.app.settle_owed(["x1"]))
            self.assertEqual(rows, [])

    def test_owed_record_meanwhile_kept(self):
        """不是金样：同上，另一个线程记了一条新的（另一个投递、另一条建议 x9，像整本交 scan 的 record_owed）：交完新行还在。"""
        with contextlib.ExitStack() as stack:
            rig = Rig(stack)
            rows = self.owed_meanwhile(rig, lambda nb: rig.app.record_owed(
                "20990101-000000-beef", "A", nb, [{"s": "s9", "ref": "x9", "key": rig.app.page_key(nb, 0), "page": None}]))
            self.assertEqual([(r["ref"], r["told"]) for r in rows], [("x1", 1), ("x9", 0)])

    def test_send_owed_new(self):
        """owed 写回和 record_owed 的先后：接着 send_doc_labels（文档上采纳了 x1，记成 s1），页上又多了一条采纳的修改 x3；
        再整页交一次、带 x3 的决定：消息里提醒上一次的 s1（owed_for 把 x1 那行的 told 加一写回），又记下 x3 这一行
        （record_owed 在那之后重读再写）。另存交完以后的 owed.json（去掉 t）：两行都在，x1 的 told 1、x3 的 told 0。"""
        def build(rig):
            first, nb, strokes, crop, _, _ = self.send_doc_labels(rig)
            item, verdict = new_doc_suggestion()
            rig.put_page(0, strokes, nb, ai=suggestions() + [item])
            sub_id, _ = rig.send("/api/send", payload(strokes, crop, nb=nb, verdicts=[verdict]))
            _, meta, raw = rig.collect(sub_id, [nb])
            self.assertEqual(meta["owed"], [{"sub": first, "page": None, "ids": ["s1"]}])
            self.assertEqual([v["ref"] for v in meta["verdicts"]], ["x3"])
            rows = owed_rows_without_t(rig)
            self.assertEqual([(r["ref"], r["sub"], r["told"]) for r in rows], [("x1", first, 1), ("x3", sub_id, 0)])
            return sub_id, [nb], {"owed.json": json.dumps(rows, ensure_ascii=False, indent=1)}
        self.golden("send_owed_new", build)

    def test_lasso_touching_print_only_circled(self):
        """不是金样（开关 pages.SET_ASIDE_TOUCHING 默认关，金样都在关着时生成）：开着时，套索只判圈中的组贴不贴印刷字
        （save_submission 里 touching_print 那一行）。g1、g2 都压在第一行印刷字上，只圈 g1：label_aside 只有 g1。"""
        with contextlib.ExitStack() as stack:
            rig = Rig(stack)
            stack.enter_context(mock.patch.object(pages, "SET_ASIDE_TOUCHING", True))
            nb = doc_book(rig)
            strokes = word("k", T0, 150, 150, 20, 3) + word("m", T0 + 30_000, 350, 150, 20, 3) + word("z", T0 + 60_000, 150, 600, 20, 3)
            rig.put_page(0, strokes, nb)
            crop = dict(x0=0, y0=0, x1=1000, y1=800, scale=1, w=1000, h=800)
            sub_id, _ = rig.send("/api/send", payload(strokes, crop, nb=nb, in_sel=lambda g: g["id"] == "g1", only=True,
                                                      unlabeled=True))
            meta = rig.app.load_submission(sub_id)
            self.assertEqual(meta["label_aside"], ["g1"])


if __name__ == "__main__":
    unittest.main()
