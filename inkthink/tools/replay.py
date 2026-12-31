"""照服务的拼法重拼真实交稿的消息，量一次交稿的消息里各块各占多少（研讨会统计 A-1 到 A-6）。

服务真发给 AI 的就是交稿目录里的 message.txt（桥原样交给插件）。这里对每次单页交稿，照 server.App.submission_message
给 prompt.build_message 同样的参数重拼一遍，和 message.txt 逐字比；再把重拼的消息按 build_message 拼的那几段拆成块：
量的时候临时把 prompt 里几样换成包装，包装给非空的返回值前后夹上私用区的标记字，按标记算出每一段的起止，
去掉标记后必须和不包装时调出来的逐字一样（不一样就报错）。每块数多少字，每种图数几张、多大（图按 build_message 里
count 那条算式从 meta 和交稿目录分类，不从消息的字里找）。

数据（只读）：<data>/submissions/<交稿编号>/ 的 meta.json、message.txt，图只读尺寸和内容。不往数据目录写任何东西。
--books 只用来拼出原文件的路径字符串（消息里「整页原文在 …」那句），不读里面的东西。
token 是估计，和 tools/timing.py 一样：文字每字约 1 个，图每 28×28 像素 1 个（长边超过 2576 先缩）。

用法：
    .venv\\Scripts\\python.exe tools\\replay.py --data <数据目录> [--books <书目录>] [--today YYYY-MM-DD]

输出（Markdown，标准输出）只有固定的字、块名、数字和日期：不出用户写的字、本子、交稿编号、路径，出错只出异常的类名。
重拼时出了旧格式以外的错，照常出表，退出码为 1。
"""
import argparse
import copy
import hashlib
import json
import math
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from PIL import Image  # noqa: E402

import inksheet  # noqa: E402
import label_strips  # noqa: E402
import prompt  # noqa: E402
import tool_text  # noqa: E402
from timing import image_tokens  # noqa: E402

# -- 拆块 ------------------------------------------------------------------------------------------------

OPEN, MID, CLOSE = "", "", ""  # 包装夹的标记字：OPEN 块名 MID 原来的字 CLOSE

# 段落的开头：build_message 里 lines 的每一项都以其中一样开头。从这一样开始、到下一个开头为止都算这一块，
# 段与段之间的空行算在前一块里。_t 的键 → 块名；函数 → 块名（返回列表的逐项夹）。
T_STARTS = {"MSG_HEAD": "开头", "MSG_SNAPSHOT": "开头", "MSG_LASSO": "开头", "MSG_READ_FIRST": "图片清单",
            "MSG_PAGE": "页面名", "MSG_PREV": "之前写回的批注", "MSG_PREV_TAGGED": "之前写回的批注",
            "MSG_CARDS": "卡片上的红字", "MSG_WRITE_BACK": "写回那句"}
FN_STARTS = {"role_facts": "开头", "text_block": "书本原文", "build_timeline": "书写过程", "paragraph_table": "已读段落表",
             "unread_line": "要补交读法的那句", "read_fix_line": "读法更正", "memory_lines": "认字帮手",
             "others_line": "别的对话的蓝字", "verdict_block": "建议的决定", "owed_block": "还没回报的修改",
             "size_line": "长短档那句"}
# 开头只是那一项的头一截、后面还接着别的字的块（图片清单接着图的路径和没标编号的组，批注、卡片接着逐条）。
# 别的块那一项整个就是开头的返回值：它后面到下一个开头之间只能是空行，不然就是有一项没认出来，报错。
HEAD_ONLY = {"图片清单", "之前写回的批注", "卡片上的红字"}
# 书写过程那一段里再分出来的：电脑识别和连起来认的读法、位置关系句（{组号: 句}，夹字典的值）、坐标
INNER = {"fmt_reco": "读法", "_relation_lines": "位置关系句", "fmt_box": "坐标"}
BLOCK_NAMES = set(T_STARTS.values()) | set(FN_STARTS.values())
INNER_ROWS = {"读法": "书写过程里的读法", "位置关系句": "其中位置关系句", "坐标": "其中坐标"}

# 出表时的五大类和其下各行。书写过程 = 书写过程那块减去其中的读法，下面两行是「其中」（不另加）；别的大类等于其下各行之和。
CATEGORIES = (
    ("书写过程", ("其中位置关系句", "其中坐标")),
    ("已读段落表", ()),
    ("读法和识别结果", ("书写过程里的读法", "要补交读法的那句", "读法更正", "认字帮手")),
    ("页面名和书本原文", ("页面名", "书本原文")),
    ("其余", ("开头", "图片清单", "别的对话的蓝字", "之前写回的批注", "卡片上的红字", "建议的决定", "还没回报的修改",
              "长短档那句", "写回那句")),
)
IMAGE_KINDS = ("整页图", "局部图", "窗口图", "定位图", "放大图", "对号条", "字帖", "卡片图")  # 定位图：W 的（2026-12-16）


class ReplayCheck(Exception):
    """重拼、拆块的自查没过。说明里不带消息的字（只按类名计数）。"""


class MarkMismatch(ReplayCheck):
    """去掉标记后和不包装时调出来的不一样，或者成品里本来就有标记字、标记不成对。"""


class BlockLayout(ReplayCheck):
    """开头不在段首、开头不在顶层、段与段之间有没认出来的字、读法或关系句跑到了书写过程外面。"""


class SumMismatch(ReplayCheck):
    """五大类之和不等于整条消息的字数。"""


class ImageCount(ReplayCheck):
    """按 meta 分出来的图的张数之和不等于 build_message 里的 count。"""


GAP_RE = re.compile(r"(?:\n\n)*")


def _wrap(s, name):
    return f"{OPEN}{name}{MID}{s}{CLOSE}" if s else s


@contextmanager
def marking(seen):
    """临时把 prompt 里的几样换成包装，退出时换回原样。seen["counts"] 收 count_zh 的参数，seen["count"] 是图片清单那句的张数。"""
    real = {name: getattr(prompt, name) for name in ("_t", "count_zh", *FN_STARTS, *INNER)}

    def t(key, lang="zh", /, **kw):
        s = real["_t"](key, lang, **kw)
        if key == "MSG_READ_FIRST":
            n = seen["counts"][-1] if seen["counts"] else None
            seen["count"] = n if n is not None and real["count_zh"](n, lang) == kw.get("count") else None
        return _wrap(s, T_STARTS[key]) if key in T_STARTS else s

    def counted(n, lang="zh"):
        seen["counts"].append(n)
        return real["count_zh"](n, lang)

    def wrapped(f, name):
        def call(*args, **kw):
            out = f(*args, **kw)
            if isinstance(out, list):
                return [{k: _wrap(v, name) for k, v in x.items()} if isinstance(x, dict) else _wrap(x, name) for x in out]
            return _wrap(out, name)
        return call

    new = {"_t": t, "count_zh": counted}
    new.update({f: wrapped(real[f], name) for f, name in {**FN_STARTS, **INNER}.items()})
    try:
        for k, v in new.items():
            setattr(prompt, k, v)
        yield
    finally:
        for k, v in real.items():
            setattr(prompt, k, v)


def unmark(marked):
    """去掉标记，返回（干净的字, [(名字, 起, 止, 深度)]），起止按干净的字算。标记不成对就报错。"""
    out, stack, spans, pos, i = [], [], [], 0, 0
    while True:
        hits = [k for k in (marked.find(OPEN, i), marked.find(CLOSE, i)) if k >= 0]
        j = min(hits) if hits else len(marked)
        chunk = marked[i:j]
        if MID in chunk:
            raise MarkMismatch
        out.append(chunk)
        pos += len(chunk)
        if j == len(marked):
            break
        if marked[j] == OPEN:
            k = marked.find(MID, j + 1)
            name = marked[j + 1:k] if k >= 0 else ""
            if k < 0 or OPEN in name or CLOSE in name:
                raise MarkMismatch
            stack.append((name, pos))
            i = k + 1
        else:
            if not stack:
                raise MarkMismatch
            name, start = stack.pop()
            spans.append((name, start, pos, len(stack)))
            i = j + 1
    if stack:
        raise MarkMismatch
    return "".join(out), spans


def split_message(meta, paths, label, book, sub_id, snapshot=False, src=None, lang="zh"):
    """照 build_message 拼一次、拆成块。返回 dict：text（成品）、regions [(块名, 起, 止)]、
    inner [(读法/位置关系句/坐标, 起, 止)]（只算书写过程那块里的）、count（图片清单那句的张数）。对不上源码就报错。"""
    args = (label, book, sub_id, snapshot)
    plain = prompt.build_message(copy.deepcopy(meta), copy.deepcopy(paths), *args, src=src, lang=lang)
    if any(m in plain for m in (OPEN, MID, CLOSE)):
        raise MarkMismatch
    seen = {"counts": [], "count": None}
    with marking(seen):
        marked = prompt.build_message(copy.deepcopy(meta), copy.deepcopy(paths), *args, src=src, lang=lang)
    text, spans = unmark(marked)
    if text != plain:
        raise MarkMismatch
    if any(name not in BLOCK_NAMES and name not in INNER.values() for name, *_ in spans):
        raise MarkMismatch
    starts = sorted((s, e, name, depth) for name, s, e, depth in spans if name in BLOCK_NAMES)
    if not starts or starts[0][0] != 0 or any(depth for *_, depth in starts):
        raise BlockLayout
    regions = []
    for k, (s, e, name, _) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else len(text)
        if s and text[s - 2:s] != "\n\n":
            raise BlockLayout
        if name not in HEAD_ONLY and not GAP_RE.fullmatch(text, e, end):
            raise BlockLayout
        regions.append((name, s, end))
    inner, last = [], 0
    for s, e, name in sorted((s, e, name) for name, s, e, _ in spans if name in INNER.values()):
        if s < last:
            raise BlockLayout  # 夹在里面的几样互相套着：拆不清
        last = e
        where = next((r for r in regions if r[1] <= s < r[2]), None)
        if where is None or e > where[2]:
            raise BlockLayout
        if where[0] == "书写过程":
            inner.append((name, s, e))
        elif name != "坐标":  # 坐标在图片清单里也有（窗口、局部图那几行），只算书写过程里的
            raise BlockLayout
    if not isinstance(seen["count"], int):
        raise ImageCount
    return dict(text=text, regions=regions, inner=inner, count=seen["count"])


def row_texts(sp):
    """拆好的块 → {行名: [字, ……]}：各块、书写过程里分出来的三样、五大类。五大类之和不等于整条的字数就报错。"""
    text, rows = sp["text"], defaultdict(list)
    for name, s, e in sp["regions"]:
        if name != "书写过程":
            rows[name].append(text[s:e])
            continue
        kept, at = [], s
        for kind, a, b in sp["inner"]:
            if kind == "读法" and s <= a < e:
                kept.append(text[at:a])
                at = b
        rows["书写过程"].append("".join(kept) + text[at:e])
    for kind, a, b in sp["inner"]:
        rows[INNER_ROWS[kind]].append(text[a:b])
    for cat, subs in CATEGORIES:
        if cat != "书写过程" and subs:
            rows[cat] = [t for sub in subs for t in rows[sub]]
    if sum(len(t) for cat, _ in CATEGORIES for t in rows[cat]) != len(text):
        raise SumMismatch
    return dict(rows)


# -- 照服务给参数 ----------------------------------------------------------------------------------------

def server_paths(meta, d):
    """照 server.App.submission_message 给的图的路径：字帖、对号条只认交稿目录里在的；放大图照 meta 全给。"""
    paths = {"crop": str(d / "crop.jpg")}
    files = (inksheet.sheet_path(d / "sheet.png", k) for k in range(1, inksheet.MAX_SHEETS + 1))
    paths["sheets"] = [str(p) for p in files if p.is_file()]
    paths["zooms"] = [str(d / z["file"]) for z in meta.get("zooms", [])]
    strips = (s.get("file") for s in meta.get("label_strips") or [] if isinstance(s, dict))
    paths["strips"] = [str(d / f) for f in strips if f in label_strips.FILES and (d / f).is_file()]
    return paths


def source_of(meta, books):
    """整页原文在哪：文档页（book:）的原文件页才有，页码是键里的数加 1（layout.py 里书的页键 p0003 就是原文件第 3 页起算的 pdf 号）。"""
    nb, key = meta["nb"], meta["page_key"]
    if nb.startswith("book:") and isinstance(key, str) and key.startswith("p"):
        return str(books / nb[5:]), int(key[1:]) + 1
    return None


def lang_of(old):
    """真发的消息开头是哪种语言的「【草稿纸】……」或「【草稿纸·快照】……」；都不是返回 None。"""
    for lang in prompt.LANGS:
        if old.startswith((prompt._t("MSG_HEAD", lang), prompt._t("MSG_SNAPSHOT", lang))):
            return lang
    return None


def page_label_of(old, lang):
    """从真发的消息里取回页面名（服务当时拼进去的，取回输入，不是分块）。取不回返回 None。"""
    head, tail = prompt._t("MSG_PAGE", lang, label="\0").split("\0")
    for p in old.split("\n\n"):
        if p.startswith(head) and p.endswith(tail) and len(p) >= len(head) + len(tail):
            return p[len(head):len(p) - len(tail)]
    return None


def book_text_of(old, rest, src, lang):
    """从真发的消息里取回书本原文（节选的取回来是截过的那段，再截一次不变）。rest：不带原文拼出来的消息里页面名那段之后的字
    （书写过程起到末尾），用来认出原文在哪儿结束；原文里可能有空行，不按空行切。没有原文返回空串，取不回返回 None。"""
    for excerpt in (prompt._t("BOOK_EXCERPT", lang), ""):
        head = "\n\n" + prompt._t("BOOK_TEXT", lang, excerpt=excerpt)
        at = old.find(head)
        if at >= 0:
            break
    else:
        return ""
    body = old[at + len(head):]
    where = "\n\n" + prompt._t("BOOK_WHERE", lang, path=src[0], page=src[1]) if src else ""
    tail = where + "\n\n" + rest
    if body.endswith(tail):
        return body[:len(body) - len(tail)]
    for end in (where, "\n\n" + rest.split("\n", 1)[0]):
        k = body.find(end) if end else -1
        if k >= 0:
            return body[:k]
    return None


def old_format(meta, d):
    """旧格式（照 tools/realpage.single_args 的键、组的键、crop.jpg 那几项）：返回原因，不是旧格式返回 None。
    拼接交稿缺 overview.png 的不算旧格式（single_args 算）：照常重拼，整页图算一张、像素记缺（collect 另计数）。"""
    if not {"id", "page", "page_key", "nb", "groups", "snapshot"} <= meta.keys():
        return "缺键"
    if not isinstance(meta["groups"], list) or not isinstance(meta["snapshot"], bool):
        return "字段类型"
    if not (d / "crop.jpg").is_file():
        return "缺 crop.jpg"
    if any(not isinstance(g, dict) or not {"id", "t0", "t1", "bbox"} <= g.keys() for g in meta["groups"]):
        return "组缺键"
    return None


def images_of(meta, d, paths):
    """消息里列的图 [(种类, 文件)]，照 build_message 里 count 那条算式：整页图（拼接的是总览）、局部图和窗口图（拼接的 tiles，
    没拼接时是 meta 的 window）、放大图、对号条、字帖、卡片图。"""
    plan = meta.get("stitch")
    out = [("整页图", d / ("overview.png" if plan else "crop.jpg"))]
    if plan:
        out += [("窗口图" if t["file"] == "window.png" else "局部图", d / t["file"]) for t in plan["tiles"]]
        if prompt.locator_of(plan):  # W 的定位图（2026-12-16）：消息里算一张图
            out.append(("定位图", d / plan["locator"]["file"]))
    elif meta.get("window"):
        out.append(("窗口图", d / meta["window"]["file"]))
    out += [("放大图", Path(p)) for p in paths["zooms"]]
    out += [("对号条", Path(p)) for p in paths["strips"]]
    out += [("字帖", Path(p)) for p in paths["sheets"]]
    out += [("卡片图", d / PureWindowsPath(c["img"]).name) for c in meta.get("cards") or []
            if isinstance(c, dict) and c.get("img")]
    return out


def image_info(kind, path):
    """一张图：尺寸、像素、token 估计、内容的 sha256（只读）。文件不在的像素记成缺（None）。"""
    if not path.is_file():
        return dict(kind=kind, size=None, px=None, tok=None, sha=None)
    with Image.open(path) as im:
        w, h = im.size
    return dict(kind=kind, size=(w, h), px=w * h, tok=image_tokens(path), sha=hashlib.sha256(path.read_bytes()).hexdigest())


def rebuild(meta, d, old, books, lang, n):
    """照服务的拼法重拼一次单页交稿、拆块。n：计数（页面名、书本原文取不回的次数记在这里）。"""
    paths = server_paths(meta, d)
    src = source_of(meta, books)
    label = page_label_of(old, lang)
    if label is None:
        n["页面名取不回"] += 1
        label = ""
    book = ""
    ctx = meta.get("reader_context")
    if isinstance(ctx, dict) and isinstance(ctx.get("book_text"), str):
        book = ctx["book_text"]
    elif src:  # 服务的 page_text 只给文档页的原文件页原文，别的页是空串
        first = split_message(meta, paths, label, "", meta["id"], meta["snapshot"], src, lang)
        end = next(e for name, s, e in first["regions"] if name == "页面名")
        book = book_text_of(old, first["text"][end:], src, lang)
        if book is None:
            n["书本原文取不回"] += 1
            book = ""
    sp = split_message(meta, paths, label, book, meta["id"], meta["snapshot"], src, lang)
    rows = row_texts(sp)
    images = [image_info(kind, p) for kind, p in images_of(meta, d, paths)]
    if len(images) != sp["count"]:
        raise ImageCount
    text = sp["text"]
    diff = None
    if text != old:
        at = min(len(os.path.commonprefix([text, old])), len(text) - 1)
        diff = next(name for name, s, e in sp["regions"] if s <= at < e)
    groups = [g for g in meta["groups"] if (g.get("n") or 0) > (g.get("erased") or 0)]
    size = meta.get("page_size")
    height = size.get("h") if isinstance(size, dict) else None
    return dict(lang=lang, same=text == old, diff=diff, text=text, texts=rows,
                rows={k: sum(map(len, v)) for k, v in rows.items()}, total=len(text), sent=len(old), images=images,
                live=sum((g.get("n") or 0) - (g.get("erased") or 0) for g in groups), groups_live=len(groups),
                height=height if isinstance(height, (int, float)) and not isinstance(height, bool) else None)


# -- 读整个数据目录 --------------------------------------------------------------------------------------

KIND_NAMES = {"scan": "整本", "reply": "reply", "judge": "judge", "redo": "重写"}


def nb_kind(nb):
    if nb == "scratch" or nb.startswith("pad:"):
        return "空白本子"
    if nb.startswith("book:"):
        return "文档页"
    if nb == "board" or nb.startswith("board:"):
        return "推送页"
    return "其他"


def stamp_of(name):
    """交稿编号开头的时刻（YYYYMMDD-HHMMSS）；认不出返回 None。"""
    try:
        return datetime.strptime(name[:15], "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def late_confirm(d):
    """晚到的确认回答（server.answer_confirm 存的新消息）：meta 也带 nb、page_key、groups，但不是单页交稿，正文是
    prompt.build_confirm_answer(late=True)，开头是 CONFIRM_LATE 里 {where} 前面那一截。"""
    f = d / "message.txt"
    if not f.is_file():
        return False
    head = f.read_text("utf-8")
    return any(head.startswith(prompt._t("CONFIRM_LATE", lang, where="\0").split("\0")[0]) for lang in prompt.LANGS)


def collect(data, books):
    """读数据目录里的全部交稿（只读），重拼单页非快照的。返回 dict：
    recs：重拼了的（每条带 day、nb 的种类和 rebuild 的结果）；singles：单页非快照、meta 读得出的（按编号排，A-3 起用）；
    sent：单页非快照的 (日期, message.txt 字数)；n、kinds、old、errors：各种计数（errors 是异常类名 → 次数）；
    section_errors：出表时哪一节出错（report 填）。"""
    out = dict(recs=[], singles=[], sent=[], n=Counter(), kinds=Counter(), old=Counter(), errors=Counter(),
               section_errors=Counter())
    root = data / "submissions"
    for d in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        out["n"]["交稿目录"] += 1
        try:
            _one(d, books, out)
        except Exception as e:  # noqa: BLE001 - 不吞：按类名计数，照常出表，退出码为 1
            out["errors"][type(e).__name__] += 1
    return out


def _one(d, books, out):
    n = out["n"]
    if not (d / "meta.json").is_file():
        n["没有 meta"] += 1
        return
    meta = json.loads((d / "meta.json").read_text("utf-8"))
    if not isinstance(meta, dict):
        raise TypeError
    if "kind" in meta:
        out["kinds"][KIND_NAMES.get(meta["kind"], "别的种类")] += 1
        return
    if late_confirm(d):
        out["kinds"]["晚到的确认"] += 1
        return
    n["单页"] += 1
    if meta.get("snapshot"):
        n["快照"] += 1
        return
    n["单页非快照"] += 1
    when = stamp_of(d.name)
    single = dict(when=when, day=when and when.date(), meta=meta, rec=None)
    out["singles"].append(single)
    if not (d / "message.txt").is_file():
        n["没有 message.txt"] += 1
        return
    old = (d / "message.txt").read_text("utf-8")
    out["sent"].append((single["day"], len(old)))
    why = old_format(meta, d)
    if why:
        out["old"][why] += 1
        return
    lang = lang_of(old)
    if lang is None:
        n["开头认不出"] += 1
        return
    if meta.get("stitch") and not (d / "overview.png").is_file():
        n["拼接总览不在"] += 1
    rec = rebuild(meta, d, old, books, lang, n)
    rec.update(day=single["day"], nb=nb_kind(meta["nb"]))
    single["rec"] = rec
    out["recs"].append(rec)


# -- 出数 ------------------------------------------------------------------------------------------------

NB_KINDS = ("全部种类", "空白本子", "文档页", "推送页", "其他")


def nearest_rank(xs, q):
    """最近秩分位数：排好序取第 ⌈q·n⌉ 个。"""
    xs = sorted(xs)
    return xs[max(1, math.ceil(q * len(xs))) - 1]


def trio(xs):
    """中位、90 分位、最大，取整；没有数返回 None。"""
    xs = list(xs)
    if not xs:
        return None
    return round(statistics.median(xs)), round(nearest_rank(xs, 0.9)), round(max(xs))


def cols(xs):
    t = trio(xs)
    return " | ".join(map(str, t)) if t else "— | — | —"


def slash(xs):
    t = trio(xs)
    return " / ".join(map(str, t)) if t else "—"


def text_table(recs):
    """每一块的中位、90 分位、最大；末一栏是这些交稿里这一块的字加起来占整条消息的字加起来的多少（长消息分量大）。"""
    whole = sum(r["total"] for r in recs)
    share = lambda xs: f"{100 * sum(xs) / whole:.1f}" if whole else "—"  # noqa: E731
    lines = ["| 文字（字） | 中位 | 90 分位 | 最大 | 合起来占（%） |", "|---|---:|---:|---:|---:|"]
    for cat, subs in CATEGORIES:
        for name, indent in ((cat, ""), *((sub, "　") for sub in subs)):
            xs = [r["rows"].get(name, 0) for r in recs]
            lines.append(f"| {indent}{name} | {cols(xs)} | {share(xs)} |")
    lines.append(f"| 整条消息（五大类之和） | {cols(r['total'] for r in recs)} | {share([whole])} |")
    lines.append(f"| 真发的 message.txt | {cols(r['sent'] for r in recs)} | — |")
    return lines


def image_table(recs):
    lines = ["| 图 | 有这种图的交稿（次） | 张数 中位 / 90 分位 / 最大 | 像素 | token（估计） | 文件不在（张） |",
             "|---|---:|---:|---:|---:|---:|"]
    for kind in (*IMAGE_KINDS, None):
        per = [[i for i in r["images"] if kind is None or i["kind"] == kind] for r in recs]
        have = [p for p in per if p]
        px = [sum(i["px"] or 0 for i in p) for p in have]
        tok = [sum(i["tok"] or 0 for i in p) for p in have]
        gone = sum(1 for p in have for i in p if i["px"] is None)
        lines.append(f"| {kind or '合计'} | {len(have)} | {slash(len(p) for p in have)} | {slash(px)} | {slash(tok)} | {gone} |")
    return lines


def cell(recs):
    """一格（一段时间里的一种本子）：交稿几次、几次一样，文字表、图表、整条。"""
    if not recs:
        return ["没有。"]
    lines = [f"交稿 {len(recs)} 次，其中和真发的逐字一样 {sum(r['same'] for r in recs)} 次。"]
    diff = Counter(r["diff"] for r in recs if not r["same"])
    if diff:
        lines.append("不一样的，第一个不同的字落在：" + "、".join(f"{k} {v} 次" for k, v in diff.most_common()) + "。")
    lines += [""] + text_table(recs) + [""] + image_table(recs)
    img_tok = [sum(i["tok"] or 0 for i in r["images"]) for r in recs]
    lines += ["", "| 整条（估计） | 中位 | 90 分位 | 最大 |", "|---|---:|---:|---:|",
              f"| 字数 | {cols(r['total'] for r in recs)} |",
              f"| 图 token | {cols(img_tok)} |",
              f"| 合计 token（字数 + 图 token） | {cols(r['total'] + t for r, t in zip(recs, img_tok))} |"]
    return lines


def by_nb(recs):
    for kind in NB_KINDS:
        yield kind, [r for r in recs if kind == "全部种类" or r["nb"] == kind]


def protocol_rows(lang):
    """固定说明 protocol(lang)：返回（全文, [(这一行第一个常量名, 这一行)]）。常量名照 protocol() 调 _t 的次序认：
    每行是 _t("GAP").join(各常量)，GAP 后面那一个就是这一行的第一个常量。行数对不上就报错。"""
    calls, real = [], prompt._t

    def t(key, lang="zh", /, **kw):
        calls.append(key)
        return real(key, lang, **kw)
    prompt._t = t
    try:
        text = prompt.protocol(lang)
    finally:
        prompt._t = real
    names = [calls[k + 1] for k, key in enumerate(calls[:-1]) if key == "GAP"]
    lines = text.split("\n")
    if len(lines) != len(names) + 1:
        raise BlockLayout
    return text, list(zip(["PROTO_TITLE", *names], lines))


def fixed_lines():
    """固定说明（系统提示里，每个对话一次）和工具定义的字数：不碰用户数据。"""
    out = ["## 固定说明（不随交稿，每个对话一次）", ""]
    texts = {lang: protocol_rows(lang) for lang in prompt.LANGS}
    out += ["| protocol() 的行（按这一行第一个常量名） | 中文（字） | 英文（字） |", "|---|---:|---:|"]
    for k, (name, _) in enumerate(texts["zh"][1]):
        out.append(f"| {name} | {len(texts['zh'][1][k][1])} | {len(texts['en'][1][k][1])} |")
    out.append(f"| 合计（含换行） | {len(texts['zh'][0])} | {len(texts['en'][0])} |")
    tools = {lang: tool_text.tools_for("claude", lang) for lang in prompt.LANGS}
    out += ["", "| 工具（claude） | 说明·中文 | 整个定义·中文 | 说明·英文 | 整个定义·英文 |", "|---|---:|---:|---:|---:|"]
    whole = {lang: [len(json.dumps(t, ensure_ascii=False, separators=(",", ":"))) for t in tools[lang]] for lang in tools}
    desc = {lang: [len(t.get("description") or "") for t in tools[lang]] for lang in tools}
    for k, t in enumerate(tools["zh"]):
        out.append(f"| {t['name']} | {desc['zh'][k]} | {whole['zh'][k]} | {desc['en'][k]} | {whole['en'][k]} |")
    out.append(f"| 合计（{len(tools['zh'])} 个） | {sum(desc['zh'])} | {sum(whole['zh'])} | {sum(desc['en'])} | {sum(whole['en'])} |")
    return out


def half_month(day):
    return day.replace(day=1 if day.day <= 15 else 16)


def sent_lines(sent):
    """按半个月：单页非快照交稿 message.txt 实际字数的中位数和次数（旧格式的也算，不重拼）。"""
    out = ["## 按半个月：真发的 message.txt 字数（单页非快照，旧格式的也算）", "",
           "| 半个月（起） | 交稿（次） | 中位（字） |", "|---|---:|---:|"]
    groups = defaultdict(list)
    for day, chars in sent:
        if day:
            groups[half_month(day)].append(chars)
    for k in sorted(groups):
        out.append(f"| {k.isoformat()} | {len(groups[k])} | {round(statistics.median(groups[k]))} |")
    if not groups:
        out.append("| 没有 | | |")
    return out


def count_line(c):
    return "、".join(f"{k} {v}" for k, v in sorted(c.items())) or "没有"


# -- 连着交同一页（A-3、A-4、A-5） ----------------------------------------------------------------------

def page_runs(singles):
    """同一页（同一个 (nb, page_key)）的单页非快照交稿，按编号排好的一串串。没有 page_key 的旧交稿不进，返回它的个数。
    插页、挪页不改页的键，照键认就行（layout.py）。"""
    runs, no_key = defaultdict(list), 0
    for s in singles:
        nb, key = s["meta"].get("nb"), s["meta"].get("page_key")
        if not isinstance(nb, str) or not isinstance(key, str):
            no_key += 1
            continue
        runs[(nb, key)].append(s)
    return list(runs.values()), no_key


def lines_of(text):
    """按 \\n 切行，每行连着它后面的 \\n（各行字数之和等于原来的字数）。"""
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def repeated(later, earlier):
    """later（几段字）里有多少字落在 earlier 里也有的行上：按行的内容（不算行末的 \\n）配对，多重集合，一行只配一次。"""
    pool = Counter(line.rstrip("\n") for t in earlier for line in lines_of(t))
    hit = 0
    for t in later:
        for line in lines_of(t):
            if pool[line.rstrip("\n")] > 0:
                pool[line.rstrip("\n")] -= 1
                hit += len(line)
    return hit


def known_ids(groups):
    """这一次所有组的笔的 id（ids 是这一组全部笔，含擦掉的）。有一组笔数不为 0 却没有 ids：返回 None（算不了）。"""
    out = set()
    for g in groups:
        ids = g.get("ids") if isinstance(g, dict) else None
        if not isinstance(ids, list):
            if isinstance(g, dict) and not g.get("n"):
                continue
            return None
        out.update(ids)
    return out


def fresh(groups, before):
    """后一次每一组：{组号: (还在的笔数, 其中前一次没有的笔数；算不准是 None)}，只列还有笔在的组。
    还在的笔的 id：有 version 用每项的第一个（version 只列还在的笔）；没有 version、一支没擦用 ids；
    都不是的，整组的 id 都是新的就算 n - erased 支新的，否则算不准。笔数对不上 n - erased 的也算不准。"""
    out = {}
    for g in groups:
        if not isinstance(g, dict):
            continue
        live = (g.get("n") or 0) - (g.get("erased") or 0)
        if live <= 0:
            continue
        version, ids = g.get("version"), g.get("ids")
        if isinstance(version, list):
            alive = [v[0] for v in version if isinstance(v, list) and v]
        elif not g.get("erased") and isinstance(ids, list):
            alive = ids
        else:
            alive = None
            if isinstance(ids, list) and not before.intersection(ids):
                out[g.get("id")] = (live, live)
                continue
        if alive is None or len(alive) != live:
            out[g.get("id")] = (live, None)
        else:
            out[g.get("id")] = (live, sum(1 for k in alive if k not in before))
    return out


def pct(xs):
    return [100 * x for x in xs]


def a3_lines(pairs):
    """A-3：后一次的每一块，落在「前一次同一块里也有的行」上的字占多少；图按内容（sha256）一样的张数、像素。"""
    rows = [name for cat, subs in CATEGORIES for name in (cat, *subs)]
    ratio, img_n, img_px, gaps = defaultdict(list), [], [], []
    whole, shared = [0, 0], []  # 整条消息：各对重复的字、各对后一次的字加起来；笔迹 id 有交集的对的 (重复的字, 后一次的字)
    for a, b in pairs:
        ra, rb = a["rec"], b["rec"]
        for name in rows:
            size = rb["rows"].get(name, 0)
            if size:
                ratio[name].append(repeated(rb["texts"].get(name, []), ra["texts"].get(name, [])) / size)
        hit = repeated([rb["text"]], [ra["text"]])
        ratio["整条消息"].append(hit / len(rb["text"]))
        whole[0] += hit
        whole[1] += len(rb["text"])
        ia, ib = (known_ids(x["meta"]["groups"]) if isinstance(x["meta"].get("groups"), list) else None for x in (a, b))
        if ia and ib and ia & ib:
            shared.append((hit, len(rb["text"])))
        before = {i["sha"] for i in ra["images"] if i["sha"]}
        have = [i for i in rb["images"] if i["sha"]]
        if have:
            same = [i for i in have if i["sha"] in before]
            img_n.append(len(same) / len(have))
            img_px.append(sum(i["px"] for i in same) / sum(i["px"] for i in have) if sum(i["px"] for i in have) else 0)
        if a["when"] and b["when"]:
            gaps.append((b["when"] - a["when"]).total_seconds() / 60)
    out = ["### A-3 重复比例", "",
           f"两次都重拼了的 {len(pairs)} 对。每一块：后一次这一块里，落在「前一次同一块里也有的行」上的字占这一块的多少"
           "（按 \\n 切行、按行的内容配对，一行只配一次）；这一块后一次是空的不算这一对。图：后一次的图里，文件内容（sha256）"
           "和前一次某张一样的，按张数、按像素各占多少（文件不在的不算）。图片清单、卡片上的红字、写回那句的行里带着"
           "这次交稿自己的目录或编号，和前一次的配不上，比例低是这个缘故，不说明内容变了。", "",
           "| 块（%） | 对数 | 中位 | 90 分位 | 最大 |", "|---|---:|---:|---:|---:|"]
    for name in (*rows, "整条消息"):
        indent = "" if name in dict(CATEGORIES) or name == "整条消息" else "　"
        out.append(f"| {indent}{name} | {len(ratio[name])} | {cols(pct(ratio[name]))} |")
    out.append(f"| 图（按张数） | {len(img_n)} | {cols(pct(img_n))} |")
    out.append(f"| 图（按像素） | {len(img_px)} | {cols(pct(img_px))} |")
    t = trio(gaps)
    out += ["", f"前后两次隔了多久（分钟）：中位 {t[0]}、90 分位 {t[1]}、最大 {t[2]}（{len(gaps)} 对）。" if t else
            "前后两次隔了多久：没有。"]
    out += ["", "整条消息合起来（各对重复的字加起来 ÷ 各对后一次的字加起来，长消息分量大）："
            + (f"{round(100 * whole[0] / whole[1], 1)}%（{len(pairs)} 对）。" if whole[1] else "没有。"),
            f"其中前后两次笔迹 id 有交集的 {len(shared)} 对（组的 ids 含擦掉的笔）：每对中位 "
            + (f"{trio(pct([h / n for h, n in shared]))[0]}%、合起来 "
               f"{round(100 * sum(h for h, _ in shared) / sum(n for _, n in shared), 1)}%。" if shared else "—。")]
    return out


def a4_pairs(pairs):
    """A-4 每一对：(还在的笔里新笔的比例, 还在的组里有新笔的组的比例, 用没用到算不准的组)；前一次缺笔的编号的返回 None。"""
    out = []
    for a, b in pairs:
        ga, gb = a["meta"].get("groups"), b["meta"].get("groups")
        before = known_ids(ga) if isinstance(ga, list) else None
        if before is None or not isinstance(gb, list):
            out.append(None)
            continue
        per = fresh(gb, before)
        sure = [v for v in per.values() if v[1] is not None]
        live = sum(v[0] for v in sure)
        out.append((sum(v[1] for v in sure) / live if live else None,
                    sum(1 for v in sure if v[1]) / len(sure) if sure else None,
                    len(sure) < len(per)))
    return out


def a4_lines(pairs):
    got = a4_pairs(pairs)
    ok = [g for g in got if g]
    strokes = [g[0] for g in ok if g[0] is not None]
    groups = [g[1] for g in ok if g[1] is not None]
    return ["### A-4 新写的占多少", "",
            "后一次还在的笔（每组 n - erased）里，前一次没有的笔（id 不在前一次所有组的 ids 里）占多少；还在的组里，有新笔的组占多少。"
            "算不准的组（擦过笔、没有 version、又有旧笔）不进分子分母。", "",
            "| （%） | 对数 | 中位 | 90 分位 | 最大 |", "|---|---:|---:|---:|---:|",
            f"| 还在的笔里新写的 | {len(strokes)} | {cols(pct(strokes))} |",
            f"| 还在的组里有新笔的 | {len(groups)} | {cols(pct(groups))} |", "",
            f"用到了算不准的组的 {sum(1 for g in ok if g[2])} 对；前一次有组缺笔的编号（ids）、跳过的 {len(got) - len(ok)} 对。"]


UNREAD_KINDS = ("这次新写的", "以前就欠着的", "这一页第一次交", "算不准", "没列出的（unread_more）")


def a5_counts(runs, keep=None):
    """A-5：补读的组按「这次新写的 / 以前就欠着的 / 这一页第一次交 / 算不准」分，加上 unread_more 个没列出的；
    「要补交读法的那句」的字按组号所占的字分摊（UNREAD_MORE 那半句归没列出的；只有 unread_more 时整句归它）。"""
    groups, chars, subs = Counter(), Counter(), 0
    for run in runs:
        for k, s in enumerate(run):
            rec, meta = s["rec"], s["meta"]
            ids = [i for i in meta.get("unread") or [] if isinstance(i, str)]
            more = meta.get("unread_more") or 0
            if not rec or not (ids or more) or (keep and not keep(s)):
                continue
            subs += 1
            kind = {}
            if k == 0:
                kind = {i: "这一页第一次交" for i in ids}
            else:
                ga = run[k - 1]["meta"].get("groups")
                before = known_ids(ga) if isinstance(ga, list) else None
                per = fresh(meta["groups"], before) if before is not None else {}
                for i in ids:
                    v = per.get(i, (0, None))[1]
                    kind[i] = "算不准" if v is None else "这次新写的" if v else "以前就欠着的"
            groups.update(kind.values())
            groups["没列出的（unread_more）"] += more
            size = rec["rows"].get("要补交读法的那句", 0)
            if not ids:
                chars["没列出的（unread_more）"] += size
                continue
            tail = len(prompt._t("UNREAD_MORE", rec["lang"], more=more)) if more and size else 0
            chars["没列出的（unread_more）"] += tail
            total = sum(len(i) for i in ids)
            for i in ids:
                chars[kind[i]] += (size - tail) * len(i) / total
    return groups, chars, subs


def a5_lines(runs, keep=None):
    groups, chars, subs = a5_counts(runs, keep)
    out = ["### A-5 补读", "",
           f"重拼了、带补读（unread）的交稿 {subs} 次。组按后一次有没有 A-4 意义上的新笔分；字是「要补交读法的那句」"
           "（prompt.unread_line，连同它后面的空行）按组号所占的字分摊。源码里那句之外，消息里再没有专为补读的字。", "",
           "| 补读的组 | 组数（合计） | 那句的字（合计，分摊） |", "|---|---:|---:|"]
    for kind in UNREAD_KINDS:
        out.append(f"| {kind} | {groups[kind]} | {round(chars[kind])} |")
    out.append(f"| 合计 | {sum(groups.values())} | {round(sum(chars.values()))} |")
    return out


def runs_lines(singles, today=None):
    """A-3、A-4、A-5：全部一份；给了 today 再出最近 30 天一份（按一对里后一次的日子切，前一次可以早于这 30 天）；
    再出两次都和真发的逐字一样的一份（A-3 比的是重拼的字，这一份比的就是真发的字）。"""
    runs, no_key = page_runs(singles)
    pairs = [(a, b) for run in runs for a, b in zip(run, run[1:])]
    deeper = lambda lines: ["#" + x if x.startswith("### ") else x for x in lines]  # noqa: E731 - 下一级标题
    out = ["## 连着交同一页（A-3、A-4、A-5）", "",
           f"同一页 = 同一个本子、同一个页键；按交稿编号相邻的两次单页非快照交稿算一对。有页键的 {len(runs)} 页、{len(pairs)} 对；"
           f"没有页键的旧交稿 {no_key} 个不进这一节。"]
    parts = [("全部", pairs, None)]
    if today:
        start = today - timedelta(days=29)
        keep = lambda s: bool(s["day"]) and start <= s["day"] <= today  # noqa: E731
        parts.append((f"最近 30 天（{start.isoformat()} 到 {today.isoformat()}，按后一次的日子）",
                      [(a, b) for a, b in pairs if keep(b)], keep))
    same = lambda s: bool(s["rec"]) and s["rec"]["same"]  # noqa: E731 - 重拼出来和真发的逐字一样
    parts.append(("两次都和真发的逐字一样的（补读：那一次和真发的一样）", [(a, b) for a, b in pairs if same(a) and same(b)], same))
    for title, part, keep in parts:
        both = [(a, b) for a, b in part if a["rec"] and b["rec"]]
        out += ["", f"### {title}", ""] + deeper(a3_lines(both) + [""] + a4_lines(part) + [""] + a5_lines(runs, keep))
    return out


# -- A-2、A-6 --------------------------------------------------------------------------------------------

CROP_MAX = 1200  # 平板画的整页图长边最多这么多像素（static/app.js 的 renderForAI）
# A-6 分档（先用这几档，带队看了真数据再调）：还在的笔 <100、100–299、300–599、600–999、≥1000；还在的组 <20、20–49、50–99、
# 100–199、≥200；页面高度（meta 的 page_size.h）≤1414、≤2828、≤5656、更高
STROKE_BINS = (100, 300, 600, 1000)
GROUP_BINS = (20, 50, 100, 200)
HEIGHT_BINS = (1414, 2828, 5656)


def a2_lines(recs):
    """A-2：消息里列了的图按种类各几张文件不在；整页图存下的像素和按长边 1200 折算以后的像素。"""
    out = ["## 图文件和整页图大小（A-2）", "", f"重拼了的 {len(recs)} 次，全部时间、全部种类的本子。", "",
           "| 图 | 消息里列了（张） | 文件不在（张） |", "|---|---:|---:|"]
    for kind in IMAGE_KINDS:
        listed = [i for r in recs for i in r["images"] if i["kind"] == kind]
        out.append(f"| {kind} | {len(listed)} | {sum(1 for i in listed if i['size'] is None)} |")
    saved, scaled = [], []
    for i in (i for r in recs for i in r["images"] if i["kind"] == "整页图" and i["size"]):
        w, h = i["size"]
        k = min(1.0, CROP_MAX / max(w, h))
        saved.append(w * h)
        scaled.append(w * h * k * k)
    return out + ["", "| 整页图（像素） | 张数 | 中位 | 90 分位 | 最大 |", "|---|---:|---:|---:|---:|",
                  f"| 存下的 | {len(saved)} | {cols(saved)} |",
                  f"| 按长边 {CROP_MAX} 折算以后 | {len(scaled)} | {cols(scaled)} |"]


def below(v, bins):
    """下限含、上限不含的档：<100、100–299、……、≥1000。"""
    k = sum(1 for b in bins if v >= b)
    if k == 0:
        return f"<{bins[0]}"
    return f"≥{bins[-1]}" if k == len(bins) else f"{bins[k - 1]}–{bins[k] - 1}"


def at_most(v, bins):
    """上限含的档：≤1414、≤2828、≤5656、更高；没有页高的单列。"""
    if v is None:
        return "没有页高"
    return next((f"≤{b}" for b in bins if v <= b), "更高")


def bin_labels(bins, upper):
    if upper:
        return [f"≤{b}" for b in bins] + ["更高", "没有页高"]
    return [below(b, bins) for b in (0, *bins)]


def a6_lines(recs):
    """A-6：按这一页还在的笔数、组数、页面高度分档，每档交稿几次、消息字数、图张数、图像素的中位和最大。"""
    out = ["## 按这一页的大小分档（A-6）", "", f"重拼了的 {len(recs)} 次。档是 tools/replay.py 里的常量，看了真数据再调。"]
    for title, key, bins, upper in (("还在的笔", "live", STROKE_BINS, False), ("还在的组", "groups_live", GROUP_BINS, False),
                                    ("页面高度", "height", HEIGHT_BINS, True)):
        out += ["", f"| {title} | 交稿（次） | 消息字数 中位 / 最大 | 图（张）中位 / 最大 | 图像素 中位 / 最大 |",
                "|---|---:|---:|---:|---:|"]
        for label in bin_labels(bins, upper):
            part = [r for r in recs if (at_most(r[key], bins) if upper else below(r[key], bins)) == label]
            pair = lambda xs: " / ".join(str(v) for v in trio(xs)[::2]) if xs else "—"  # noqa: E731 - 中位、最大
            out.append(f"| {label} | {len(part)} | {pair([r['total'] for r in part])} | {pair([len(r['images']) for r in part])} | "
                       f"{pair([sum(i['px'] or 0 for i in r['images']) for r in part])} |")
    return out


def span(recs):
    """这些交稿的日子从哪天到哪天（没有日子的不算）。"""
    days = sorted(r["day"] for r in recs if r["day"])
    return f"{days[0].isoformat()} 到 {days[-1].isoformat()}" if days else "没有日子"


def section(res, fn, *args):
    """出一节表。出错只写一句类名（说明里可能带用户的字），记进 res["section_errors"]（退出码为 1），别的节照出。"""
    try:
        return fn(*args)
    except Exception as e:  # noqa: BLE001
        res["section_errors"][type(e).__name__] += 1
        return [f"（这一节出错：{type(e).__name__}）"]


def report(res, today):
    n = res["n"]
    out = ["# 交稿消息各块各占多少（tools/replay.py）", "",
           "照服务的拼法重拼单页交稿，和真发的 message.txt 逐字比，按 build_message 拼的那几段拆块。"
           "token 是估计：文字每字约 1 个，图每 28×28 像素 1 个。", "",
           "## 交稿目录", "",
           f"- 交稿目录 {n['交稿目录']} 个：单页 {n['单页']} 个（其中快照 {n['快照']} 个，只计数）；"
           f"别的种类：{count_line(res['kinds'])}；没有 meta {n['没有 meta']} 个。",
           f"- 单页非快照 {n['单页非快照']} 个：没有 message.txt {n['没有 message.txt']} 个；"
           f"旧格式跳过 {sum(res['old'].values())} 个（{count_line(res['old'])}）；开头认不出 {n['开头认不出']} 个；"
           f"重拼了 {len(res['recs'])} 个。",
           f"- 重拼时页面名取不回 {n['页面名取不回']} 次，书本原文取不回 {n['书本原文取不回']} 次。",
           f"- 有拼接、总览 overview.png 不在的 {n['拼接总览不在']} 次：照常重拼，整页图算一张、像素记缺"
           "（这几次的图 token 偏低）。",
           f"- 出错 {sum(res['errors'].values())} 次：{count_line(res['errors'])}" + ("（退出码 1）。" if res["errors"] else "。")]
    start = today - timedelta(days=29)
    same = [r for r in res["recs"] if r["same"]]
    out.append(f"- 重拼出来和真发的逐字一样的 {len(same)} 次（{span(same)}），不一样的 {len(res['recs']) - len(same)} 次"
               f"（{span([r for r in res['recs'] if not r['same']])}）。不一样的是当时的代码拼的：下面「全部」「最近 30 天」里"
               "它们的各块是拿现在的代码重拼那一页的数，「真发的 message.txt」那一行才是当时真发的；"
               "「和真发的逐字一样的」那一节只算逐字一样的，是真发出去的那一份。")
    for title, recs in (("全部", res["recs"]),
                        (f"最近 30 天（{start.isoformat()} 到 {today.isoformat()}）",
                         [r for r in res["recs"] if r["day"] and start <= r["day"] <= today]),
                        ("和真发的逐字一样的", same)):
        out += ["", f"## {title}"]
        for kind, part in by_nb(recs):
            out += ["", f"### {kind}", ""] + section(res, cell, part)
    out += [""] + section(res, fixed_lines) + [""] + section(res, sent_lines, res["sent"])
    out += [""] + section(res, runs_lines, res["singles"], today)
    out += [""] + section(res, a2_lines, res["recs"]) + [""] + section(res, a6_lines, res["recs"])
    if res["section_errors"]:
        out += ["", f"出表时出错 {sum(res['section_errors'].values())} 次：{count_line(res['section_errors'])}"
                  "（那几节只出了一句类名，退出码 1）。"]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="照服务的拼法重拼交稿消息，量各块各占多少（只读，只出数字）")
    ap.add_argument("--data", required=True, help="数据目录（里面有 submissions）")
    ap.add_argument("--books", help="书目录，只用来拼原文件的路径；缺省是数据目录的上一级下的 books")
    ap.add_argument("--today", help="YYYY-MM-DD，切「最近 30 天」用；缺省今天")
    a = ap.parse_args(argv)
    data = Path(a.data).resolve()  # 和服务一样先 resolve：消息里的路径是服务按 resolve 过的数据目录拼的
    books = Path(a.books).resolve() if a.books else data.parent / "books"
    today = date.fromisoformat(a.today) if a.today else date.today()
    res = collect(data, books)
    print("\n".join(report(res, today)))
    return 1 if res["errors"] or res["section_errors"] else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        code = main()
    except Exception as e:  # noqa: BLE001 - 说明里可能带用户的字或路径：只出类名
        print(f"出错：{type(e).__name__}", file=sys.stderr)
        code = 1
    sys.exit(code)
