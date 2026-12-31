"""手写评测集（路线图阶段 0）：从真实笔迹里挑约 50 组，裁成图、记下已有读法，网页上照图逐条打出标准答案，再算识别的字错误率。
2026-11-26 起 PP-OCR 仅用于评测，交稿服务不再使用。

    .venv\\Scripts\\python.exe tools\\evalset.py build  [--n 50]      生成候选（不覆盖已核对的答案）
    .venv\\Scripts\\python.exe tools\\evalset.py serve  [--port 8790] 本机网页 http://127.0.0.1:8790/ ，核对后存 labels.json
    .venv\\Scripts\\python.exe tools\\evalset.py score  [--confirmed] Windows 识别相对标准答案的 CER
    .venv\\Scripts\\python.exe tools\\evalset.py cells               按发送时的字帖画法重画每组（cells/*.png）
    .venv\\Scripts\\python.exe tools\\evalset.py ocr    [--variants PP-OCRv5:server ...]  PP-OCR 识别各组，算 CER 和用时
    .venv\\Scripts\\python.exe tools\\evalset.py score  --hyp 文件.json  别的读法（{编号: 文字}，如 Claude 读图的结果）的 CER
    .venv\\Scripts\\python.exe tools\\evalset.py reco   [--data 目录]  用现在的 Windows 识别（先判断中文还是英文）重新认一遍，算 CER

分数按红笔 / 黑笔 / 含公式或符号，以及标准答案的语种（中文 / 英文 / 中英混写）分开列。

读法来源，按可信度排：
1. confirm：对话记录里 ink_confirm 的回答（用户在平板上亲手确认或更正的），标「已确认」；
2. q / read：Claude 对红笔问题的转写（整段回答的 q）、写回的 read；
3. reco：Windows 本机手写识别（recognize.py）。

只读 data/notebooks、data/submissions 和 Claude Code 对话记录；输出默认在 data/evalset/（不进仓库），--out 换到别处。

指定交稿（2026-12-16 加，量大画布上黑字读得准不准时用；不给这几个参数时照旧）：
    build --subs 交稿编号 ...  只从这几次交稿的组里挑。组按那次交稿时还在的笔认（擦除时刻晚于那次 now 的算还在），
                               几次里笔号集合一样的算同一条，每条记下 subs: {交稿编号: 那次的组号}。不读对话记录：
                               预填读法取那几页页面文件里的 reads（用户核过的「已确认」confirm、「已更正」fix 在前，
                               其次 AI 交的读法 read、整段回答的 q），再其次交稿里存着的 Windows 识别（meta.groups 的 reco）
    build --pick 文件.json     只要文件里列的那几条（每条是笔号的列表、「|」连起来的笔号，或带 ids / key 的对象），按文件里的顺序
    build --no-reco            不现跑 Windows 识别（--subs 时用交稿里存着的）
    build --blank              items.json 里不留任何读法（没有预填、没有 Windows 识别，也不现跑识别）
    --out 目录                 build、serve、score、cells、ocr、reco 的输出目录；已核对的 labels.json 照旧按笔号对回去，不动

出题的 AI 不能又当答题的（2026-12-16 起）：核对网页对每一条都不显示任何读法，只有图、一个空的输入框（或用户自己以前打的）、
「已核对」和「我自己也认不出」；图里这一组照原色画，旁边的笔画淡、这一组框起来，看得出是句子里哪一截。
「认不出」在 labels.json 里另记（unreadable），算分时不算、另数有几条。预填读法只留在 items.json 里给 score --confirmed 用。
"""
import argparse
import hashlib
import json
import os
import re
import sys
import threading
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import inksheet  # noqa: E402
import layout  # noqa: E402
import pages  # noqa: E402
import recognize  # noqa: E402

SOURCES = ("confirm", "fix", "q", "read", "reco")
USER_SOURCES = ("confirm", "fix")  # 用户核过的：score --confirmed 直接当答案
SKIP_FILES = ("meta.json", "doc.json", "layout.json", "changes.json", "settings.json", "index.json", "pads.json")


# ---------------------------------------------------------------- 读真实数据

def page_files(data):
    """data/notebooks 下所有存着笔迹的页面文件：[(本子目录名, 文件, 页面)]。"""
    out = []
    for f in sorted((data / "notebooks").glob("*/*.json")):
        if f.name.endswith(".pending.json") or f.name in SKIP_FILES:
            continue
        try:
            page = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(page, dict) and isinstance(page.get("strokes"), list) and page["strokes"]:
            out.append((f.parent.name, f, page))
    return out


def transcripts(projects):
    for root in projects:
        yield from sorted(Path(root).glob("*/*.jsonl"))


def tool_calls(path, name):
    """一份对话记录里某个工具的调用和结果：[(输入, 结果文字)]。"""
    try:
        lines = Path(path).read_text("utf-8", errors="ignore").splitlines()
    except OSError:
        return []
    uses, results = {}, {}
    for line in lines:
        if name in line and '"tool_use"' in line:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            for x in (d.get("message") or {}).get("content") or []:
                if isinstance(x, dict) and x.get("type") == "tool_use" and str(x.get("name", "")).endswith(name):
                    uses[x["id"]] = x.get("input") or {}
    if not uses:
        return []
    for line in lines:
        if '"tool_result"' not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        for x in (d.get("message") or {}).get("content") or []:
            if isinstance(x, dict) and x.get("type") == "tool_result" and x.get("tool_use_id") in uses:
                c = x.get("content")
                results[x["tool_use_id"]] = c if isinstance(c, str) else "".join(
                    y.get("text", "") for y in c or [] if isinstance(y, dict))
    return [(uses[k], results.get(k, "")) for k in uses]


def confirm_answers(path):
    """一份对话记录里每次 ink_confirm 的（输入, {组编号: 用户的读法}）。等太久没回答的，用户之后在平板上答了，
    会作为一条「【草稿纸·确认】」消息进对话：接到它之前最近一次还没回答的那次调用上。"""
    try:
        lines = Path(path).read_text("utf-8", errors="ignore").splitlines()
    except OSError:
        return []
    order, uses = [], {}
    for line in lines:
        is_use = "ink_confirm" in line and '"tool_use"' in line
        is_res = '"tool_result"' in line and uses
        is_late = "【草稿纸·确认】" in line and order
        if not (is_use or is_res or is_late):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        content = (d.get("message") or {}).get("content")
        for x in content if isinstance(content, list) else []:
            if not isinstance(x, dict):
                continue
            if x.get("type") == "tool_use" and str(x.get("name", "")).endswith("ink_confirm"):
                rec = {"inp": x.get("input") or {}, "ans": {}}
                uses[x["id"]] = rec
                order.append(rec)
            elif x.get("type") == "tool_result" and x.get("tool_use_id") in uses:
                c = x.get("content")
                text = c if isinstance(c, str) else "".join(y.get("text", "") for y in c or [] if isinstance(y, dict))
                rec = uses[x["tool_use_id"]]
                rec["ans"] = parse_confirm(rec["inp"], text)
        if d.get("type") == "user" and is_late:
            text = content if isinstance(content, str) else "".join(
                y.get("text", "") for y in content or [] if isinstance(y, dict) and y.get("type") == "text")
            if text.lstrip().startswith("【草稿纸·确认】"):
                rec = next((r for r in reversed(order) if not r["ans"]), None)
                if rec:
                    ans = parse_confirm(rec["inp"], text)
                    anchors = {str(q.get("anchor")) for q in rec["inp"].get("questions") or []}
                    if ans and set(ans) <= anchors:
                        rec["ans"] = ans
    return [(r["inp"], r["ans"]) for r in order]


LINE_RE = re.compile(r"^\s*\d+\.\s*(g\d+)\s*[：:](.*)$")


def parse_confirm(inp, result):
    """ink_confirm 的结果文字 → {组编号: 用户的读法}。每行「k. gN：…（你读成「猜的」）→ 是「答」。」，取箭头后最后一个「」；
    只写了「对」的，用 Claude 猜的那个。"""
    guess = {str(q.get("anchor")): q.get("guess") for q in inp.get("questions") or [] if q.get("anchor")}
    out = {}
    for line in result.splitlines():
        m = LINE_RE.match(line)
        if not m or "→" not in m.group(2):
            continue
        gid, tail = m.group(1), m.group(2).rsplit("→", 1)[1]
        quoted = re.findall(r"「(.+?)」", tail)
        if quoted:
            out[gid] = quoted[-1]
        elif tail.strip().startswith("对") and guess.get(gid):
            out[gid] = guess[gid]
    return out


class Strokes:
    """所有页面的笔迹，按 id 和落笔时刻查。"""

    def __init__(self, files):
        self.by_id, self.where = {}, {}
        self.all = []
        for nb, f, page in files:
            for s in page["strokes"]:
                if s.get("pts"):
                    self.by_id[s.get("id")] = s
                    self.where[s.get("id")] = (nb, f.name)
                    self.all.append(s)

    def of_group(self, meta, gid, page_no=None):
        """投递里的一组 → 当时看得见的笔迹。新的投递带着每组的笔迹 id；旧的只有时间和颜色，按落笔时刻找。"""
        if page_no and meta.get("pages"):
            ent = meta["pages"].get(str(page_no)) or {}
            ids = ((ent.get("gx") or {}).get(gid) or {}).get("ids")
            return [self.by_id[i] for i in ids or [] if i in self.by_id]
        g = next((x for x in meta.get("groups") or [] if isinstance(x, dict) and x.get("id") == gid), None)
        if not g:
            gx = (meta.get("gx") or {}).get(gid) or {}
            return [self.by_id[i] for i in gx.get("ids") or [] if i in self.by_id]
        if g.get("ids"):
            return [self.by_id[i] for i in g["ids"] if i in self.by_id]
        t0, t1, now = g.get("t0"), g.get("t1"), meta.get("now") or meta.get("created") or 0
        if t0 is None or t1 is None:
            return []
        red = bool(g.get("red"))
        out = [s for s in self.all if t0 <= (s.get("t0") or 0) <= t1 and (s.get("c") == "r") == red]
        live = [s for s in out if not s.get("erasedAt") or (now and s["erasedAt"] > now)]
        return live if len(out) == g.get("n", len(out)) else []  # 笔数对不上：页面后来改过，不用


def load_meta(data, sub):
    f = data / "submissions" / str(sub) / "meta.json"
    try:
        return json.loads(f.read_text("utf-8"))
    except (OSError, ValueError):
        return None


def gather(data, projects, strokes):
    """有读法的组：[{key, strokes, draft, source}]，key 是笔迹 id 排序后连起来（去重用）。"""
    found = {}

    def add(ss, text, source):
        ss = [s for s in ss if s.get("pts")]
        text = (text or "").strip()
        if not ss or not text:
            return
        key = "|".join(sorted(str(s.get("id")) for s in ss))
        old = found.get(key)
        if old is None or SOURCES.index(source) < SOURCES.index(old["source"]):
            found[key] = {"key": key, "strokes": ss, "draft": text, "source": source}

    for path in transcripts(projects):
        for inp, answers in confirm_answers(path):
            meta = load_meta(data, inp.get("submission")) if inp.get("submission") else None
            if not meta:
                continue
            for gid, text in answers.items():
                add(strokes.of_group(meta, gid, inp.get("page")), text, "confirm")
        for inp, _ in tool_calls(path, "ink_reply"):
            meta = load_meta(data, inp.get("submission")) if inp.get("submission") else None
            if not meta:
                continue
            for it in inp.get("items") or []:
                if isinstance(it, dict) and it.get("type") == "read" and re.fullmatch(r"g\d+", str(it.get("anchor") or "")):
                    add(strokes.of_group(meta, it["anchor"], inp.get("page")), it.get("text"), "read")
    for _, _, page in page_files(data):  # 整段回答的 q：Claude 对它回答的那条红笔问题的转写
        by_id = {s.get("id"): s for s in page["strokes"]}
        for a in page.get("ai") or []:
            if a.get("type") == "write" and a.get("q") and a.get("on"):
                add([by_id[i] for i in a["on"] if i in by_id and not by_id[i].get("erasedAt")], a["q"], "q")
    return list(found.values())


# ---------------------------------------------------------------- 指定交稿（--subs）

def group_key(ids):
    """一组的身份：笔号排序后用「|」连起来（labels.json 按它对回去）。"""
    return "|".join(sorted(str(i) for i in ids))


def nb_folder(data, nb):
    """交稿记录里的本子编号 → data/notebooks 下的目录（照 server._nb_dir 的命名）；认不出的是 None。"""
    nb = str(nb or "")
    if nb == "scratch":
        name = nb
    elif nb.startswith("pad:"):
        name = "pad-" + nb[4:]
    elif nb.startswith("book:"):
        name = "book-" + hashlib.sha1(nb[5:].encode()).hexdigest()[:12]
    else:
        return None
    return data / "notebooks" / name


def load_sub(data, sub):
    """一次交稿：(meta, 本子目录名, 那一页现在的页面文件)。找不到交稿或那一页时抛 ValueError。"""
    meta = load_meta(data, sub)
    if not isinstance(meta, dict):
        raise ValueError(f"找不到交稿 {sub}")
    d = nb_folder(data, meta.get("nb"))
    try:
        page = json.loads((d / (layout.file_stem(meta.get("page_key")) + ".json")).read_text("utf-8"))
    except (TypeError, KeyError, OSError, ValueError):
        page = None
    if not isinstance(page, dict) or not isinstance(page.get("strokes"), list):
        raise ValueError(f"交稿 {sub} 那一页的页面文件找不到")
    return meta, d.name, page


def sub_groups(meta, page, nb=""):
    """一次交稿里的每一组，按那次交稿时还在的笔认身份：组里的笔（meta.groups 的 ids）没擦掉、或擦除时刻晚于那次的 now 的算还在。
    返回 (组列表, 情况)。组：{gid, key, strokes, n, red, reco, nb}。不要的记进情况：没有笔号的旧交稿组（no_ids），
    有笔在现在的页面文件里找不到的（lost，身份拿不准），整组擦光的（erased）。另数和交稿记录对不上的：
    擦掉几笔（erased_mismatch）、组的 version 里的笔号（version_mismatch）。"""
    now = meta.get("now")
    now = now if isinstance(now, (int, float)) and not isinstance(now, bool) else 0
    by_id = {s.get("id"): s for s in page.get("strokes") or [] if isinstance(s, dict) and s.get("pts")}
    info = dict(groups=0, kept=0, no_ids=0, lost=0, erased=0, erased_mismatch=0, version_mismatch=0)
    out = []
    for g in meta.get("groups") or []:
        if not isinstance(g, dict) or not g.get("id"):
            continue
        info["groups"] += 1
        ids = g.get("ids")
        if not isinstance(ids, list) or not ids:
            info["no_ids"] += 1
            continue
        if any(i not in by_id for i in ids):
            info["lost"] += 1
            continue
        row = [by_id[i] for i in ids]
        alive = [s for s in row if not (s.get("erasedAt") and (not now or s["erasedAt"] <= now))]
        if len(row) - len(alive) != (g.get("erased") or 0):
            info["erased_mismatch"] += 1
        sig = version_ids(g.get("version"))
        if sig is not None and sig != {s["id"] for s in alive}:
            info["version_mismatch"] += 1
        if not alive:
            info["erased"] += 1
            continue
        reco = list(dict.fromkeys(x.strip() for x in g.get("reco") or [] if isinstance(x, str) and x.strip()))
        out.append(dict(gid=g["id"], key=group_key(s["id"] for s in alive), strokes=alive, n=len(alive),
                        red=any(s.get("c") == "r" for s in alive), reco=reco, nb=nb))
        info["kept"] += 1
    return out, info


def version_ids(sig):
    """读法、组上的 version（[[笔号, 颜色, 粗细, 点数, 校验], ...]）→ 笔号集合；不是这个样子的是 None。"""
    if isinstance(sig, list) and sig and all(isinstance(v, list) and v and isinstance(v[0], str) for v in sig):
        return frozenset(v[0] for v in sig)
    return None


def page_reads(page):
    """页面文件里存着的读法 → {笔号集合的 key: (档, 时刻, 文字, 来源)}，每个 key 留最可信的一条，同一档留最新的：
    0 用户核过的（带 fix：fix.confirmed 是「已确认」confirm，不然是「已更正」fix；字是读法现在的 text），
    1 AI 交的读法（read，段落表里的「AI 读·未核」），2 整段回答的 q（Claude 对红笔问题的转写）。
    一条读法认哪几笔照 paragraphs._select_table_read：核过的看 fix.version（没有就 fix.live），
    AI 读法看 version（没有就看 ids 里读它时还没擦的）。作废的（apart）、只核不读又没核成的（reviewOnly 没有 fix）、按行的（g3:1）不要。"""
    strokes = {s.get("id"): s for s in page.get("strokes") or [] if isinstance(s, dict)}
    best = {}

    def num(v):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0

    def unerased(ids, t):
        return frozenset(i for i in ids if isinstance(i, str) and i in strokes
                         and not (0 < num(strokes[i].get("erasedAt")) <= t))

    def offer(ids, rank, t, text, source):
        text = text.strip() if isinstance(text, str) else ""
        if not ids or not text:
            return
        key = group_key(ids)
        old = best.get(key)
        if old is None or (rank, -t) < (old[0], -old[1]):
            best[key] = (rank, t, text, source)

    for r in page.get("reads") or []:
        if not isinstance(r, dict) or r.get("apart") or ":" in str(r.get("anchor") or ""):
            continue
        fix = r.get("fix") if isinstance(r.get("fix"), dict) else None
        if r.get("reviewOnly") and not fix:
            continue
        t = num(r.get("t"))
        if fix:
            ids = version_ids(fix.get("version")) or frozenset(i for i in fix.get("live") or [] if isinstance(i, str))
            offer(ids, 0, num(fix.get("at")) or t, r.get("text"), "confirm" if fix.get("confirmed") else "fix")
        else:
            ids = version_ids(r.get("version"))
            offer(ids if ids is not None else unerased(r.get("ids") or [], t), 1, t, r.get("text"), "read")
    for a in page.get("ai") or []:
        if isinstance(a, dict) and a.get("type") == "write" and a.get("q") and a.get("on"):
            t = num(a.get("t"))
            offer(unerased(pages.id_list(a.get("on")), t), 2, t, a.get("q"), "q")
    return best


def from_subs(data, subs):
    """几次交稿里的组，笔号集合一样的并成一条。返回 (候选, {交稿: 情况})；候选按第一次出现的先后：
    {key, strokes, n, nb, red, subs: {交稿: 组号}, draft, source, reco, context}。交稿按它的 now 排先后；笔迹、本子取最后一次的
    （几页共用的笔，点是一样的）。context 是最后一次交稿时这一页还在的全部笔（画图时当上下文）。
    预填读法取这几次交稿那几页的页面文件 reads（见 page_reads，几页都有时取更可信、更新的），
    没有的用交稿里存着的 Windows 识别（最后一次有识别的那次的首选）。不读对话记录。"""
    loaded = [(sub, *load_sub(data, sub)) for sub in dict.fromkeys(subs)]
    loaded.sort(key=lambda x: x[1]["now"] if isinstance(x[1].get("now"), (int, float)) else 0)
    found, infos, reads, seen_pages = {}, {}, {}, set()
    for sub, meta, nb, page in loaded:
        groups, infos[sub] = sub_groups(meta, page, nb)
        context = [s for g in groups for s in g["strokes"]]
        for g in groups:
            c = found.setdefault(g["key"], dict(key=g["key"], subs={}, reco=[]))
            c["subs"][sub] = g["gid"]
            c.update(strokes=g["strokes"], n=g["n"], nb=nb, red=g["red"], context=context)
            if g["reco"]:
                c["reco"] = g["reco"]
        where = (nb, meta.get("page_key"))
        if where not in seen_pages:
            seen_pages.add(where)
            for key, v in page_reads(page).items():
                if key not in reads or (v[0], -v[1]) < (reads[key][0], -reads[key][1]):
                    reads[key] = v
    for c in found.values():
        hit = reads.get(c["key"])
        if hit:
            c["draft"], c["source"] = hit[2], hit[3]
        else:
            c["draft"], c["source"] = (c["reco"][0], "reco") if c["reco"] else ("", "")
    return list(found.values()), infos


def read_pick(path):
    """--pick 的文件 → [key, ...]（照文件里的顺序，重复的只留一次）。文件是一个 JSON 列表，每条是笔号的列表、「|」连起来的笔号，
    或带 ids（笔号的列表）/ key 的对象（挑组的脚本可以把挑的理由一起写在对象里）。"""
    raw = json.loads(Path(path).read_text("utf-8"))
    if not isinstance(raw, list):
        raise ValueError("--pick 的文件要是一个 JSON 列表")
    keys = []
    for x in raw:
        if isinstance(x, dict):
            x = x.get("ids") if x.get("ids") is not None else x.get("key")
        if isinstance(x, str) and x.strip():
            x = x.split("|")
        if not isinstance(x, list) or not x or not all(isinstance(i, str) and i for i in x):
            raise ValueError("--pick 的文件里有一条不是笔号集合")
        keys.append(group_key(x))
    return list(dict.fromkeys(keys))


# ---------------------------------------------------------------- 挑选、画图、识别

def looks_like_mark(ss):
    """一两笔的圈、横线、箭头：是标记不是字。"""
    if len(ss) >= 3:
        return False
    b = union([pages.stroke_box(s) for s in ss])
    w, h = b[2] - b[0], b[3] - b[1]
    return max(w, h) > 6 * max(1, min(w, h)) or len(ss) == 1 and max(w, h) > 120


def union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def has_formula(text):
    return bool(re.search(r"[=+\-*/^_()（）\[\]<>≈≤≥∂∫∑√αβγδεθλμνπρσφωΩΦΔ0-9]", text or ""))


def pick(cands, fill, n):
    """先要有读法的（已确认的全要），再从其余组里补够 n 组：红黑、各本子轮着挑。"""
    chosen = [c for c in cands if c["source"] == "confirm"]
    rest = sorted((c for c in cands if c["source"] != "confirm"), key=lambda c: SOURCES.index(c["source"]))
    for c in rest:
        if len(chosen) >= n:
            break
        chosen.append(c)
    have = {c["key"] for c in chosen}
    pools = {}
    for c in fill:
        if c["key"] not in have:
            pools.setdefault((c["nb"], c["red"]), []).append(c)
    while len(chosen) < n and any(pools.values()):  # 红黑哪种少补哪种；同色的各本子轮着来
        reds = sum(1 for c in chosen if c["red"])
        want = reds * 2 < len(chosen) or not any(v for k, v in pools.items() if not k[1])
        keys = [k for k in sorted(pools) if pools[k] and k[1] == want] or [k for k in sorted(pools) if pools[k]]
        k = keys[len(chosen) % len(keys)]
        chosen.append(pools[k].pop(0))
    return chosen[:n]


INK = {"r": (200, 40, 30), "": (20, 20, 20)}            # 本组的笔：原色
FAINT = {"r": (238, 178, 172), "": (188, 188, 188)}     # 周围的笔：淡一些
BOX = (70, 130, 230)                                    # 框出是哪一组
AROUND = (6, 1.5)  # 上下文：左右各约 6 个字、上下各约 1.5 个字以内的别的笔（2026-12-16 加，暂定）


def render(ss, out, char_h=60, context=None):
    """画这一组：白底，本组的笔照原色，字高缩放到约 char_h 像素，存 PNG。返回 (宽, 高)。
    给了 context（这一页当时还在的笔）时，左右各约 6 个字、上下各约 1.5 个字以内的别的笔也画出来（淡灰、淡红），
    本组外面画一个蓝色细框：看得出这一组在句子里是哪一截（2026-12-16 加，暂定）。旁边没有别的笔时和以前一样只画这一组。"""
    from PIL import Image, ImageDraw
    heights = sorted(pages.stroke_box(s)[3] - pages.stroke_box(s)[1] for s in ss)
    ch = max(8.0, heights[int(len(heights) * 0.75)] if heights else 30) * 1.3  # 一个字大约是较高那几笔的高度
    k = max(0.3, min(4.0, char_h / ch))
    b = union([pages.stroke_box(s) for s in ss])
    others, view = [], b
    if context:
        mine = {s.get("id") for s in ss}
        win = [b[0] - AROUND[0] * ch, b[1] - AROUND[1] * ch, b[2] + AROUND[0] * ch, b[3] + AROUND[1] * ch]
        for s in context:
            if s.get("pts") and s.get("id") not in mine:
                o = pages.stroke_box(s)
                if o[0] < win[2] and o[2] > win[0] and o[1] < win[3] and o[3] > win[1]:
                    others.append(s)
        if others:
            u = union([b] + [pages.stroke_box(s) for s in others])
            view = [max(win[0], u[0]), max(win[1], u[1]), min(win[2], u[2]), min(win[3], u[3])]
    pad = 12
    W, H = int((view[2] - view[0]) * k) + 2 * pad, int((view[3] - view[1]) * k) + 2 * pad
    if W > 1600:  # 太宽：整体再缩
        k *= 1600 / W
        W, H = int((view[2] - view[0]) * k) + 2 * pad, int((view[3] - view[1]) * k) + 2 * pad
    im = Image.new("RGB", (max(W, 8), max(H, 8)), "white")
    d = ImageDraw.Draw(im)

    def xy(p):
        return (p[0] - view[0]) * k + pad, (p[1] - view[1]) * k + pad

    def draw(s, col):
        pts = [xy(p) for p in s["pts"]]
        w = max(2, round((s.get("w") or 2.1) * k * 0.9))
        if len(pts) == 1:
            x, y = pts[0]
            d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=col)
        else:
            d.line(pts, fill=col, width=w, joint="curve")

    for s in others:
        draw(s, FAINT["r" if s.get("c") == "r" else ""])
    if others:
        (x0, y0), (x1, y1) = xy(b[:2]), xy(b[2:])
        d.rectangle([x0 - 5, y0 - 5, x1 + 5, y1 + 5], outline=BOX, width=2)
    for s in ss:
        draw(s, INK["r" if s.get("c") == "r" else ""])
    im.save(out)
    return im.size


def build(data, projects, n=50, reco=None, out=None, subs=None, keys=None, live_reco=True, blank=False):
    """生成 items.json 和 img/*.png（out 不给是 data/evalset）。已有的 labels.json 不动（按 key 对回去）。返回各来源的条数。
    subs：只从这几次交稿的组里挑（见 from_subs，不读对话记录）；keys：只要这几条（笔号集合的 key，照这个顺序；
    有一条找不到就抛 ValueError），不给就照 pick 挑 n 组；live_reco=False：不现跑 Windows 识别；
    blank=True：items.json 里不留任何读法（draft、source 空，reco 空列表，也不现跑识别），标准答案全由用户照图打（2026-12-16 加）。
    图带上下文（见 render）：--subs 时是最后一次交稿时那一页还在的笔，不然是页面现在没擦的笔。"""
    if subs:
        pool, _ = from_subs(data, subs)
        cands = [c for c in pool if c["source"] and c["source"] != "reco"]
        fill = [c for c in pool if not (c["source"] and c["source"] != "reco") and c["n"] >= 2
                and not looks_like_mark(c["strokes"])]
    else:
        files = page_files(data)
        strokes = Strokes(files)
        cands = gather(data, projects, strokes)
        live = {(nb, f.name): [s for s in page["strokes"] if s.get("pts") and not s.get("erasedAt")] for nb, f, page in files}
        for c in cands:
            c["nb"], fname = strokes.where.get(c["strokes"][0].get("id"), ("?", "?"))
            c["red"] = any(s.get("c") == "r" for s in c["strokes"])
            c["context"] = live.get((c["nb"], fname))
        fill = []
        for nb, f, page in files:
            for gid, ss in pages.group_strokes(pages.ink(page)):
                if len(ss) >= 2 and not looks_like_mark(ss):
                    fill.append({"key": "|".join(sorted(str(s.get("id")) for s in ss)), "strokes": ss, "draft": "",
                                 "source": "", "nb": nb, "red": any(s.get("c") == "r" for s in ss),
                                 "context": live[(nb, f.name)]})
        pool = cands + fill
    if keys is not None:
        by_key = {}
        for c in pool:
            by_key.setdefault(c["key"], c)
        missing = [k for k in keys if k not in by_key]
        if missing:
            raise ValueError(f"要的 {len(missing)} 条在{'这几次交稿' if subs else '这些页'}的组里找不到（第一条：{missing[0][:60]}）")
        chosen = [by_key[k] for k in dict.fromkeys(keys)]
    else:
        chosen = pick(cands, fill, n)
    out = Path(out) if out else data / "evalset"
    (out / "img").mkdir(parents=True, exist_ok=True)
    groups = [(f"e{i + 1:02d}", c["strokes"]) for i, c in enumerate(chosen)]
    run = live_reco and not blank
    got = ((reco(groups) if reco else recognize.recognize(groups, inksheet.reading_lines)) or {}) if run else {}
    items = []
    for i, c in enumerate(chosen):
        iid = f"e{i + 1:02d}"
        w, h = render(c["strokes"], out / "img" / f"{iid}.png", context=c.get("context"))
        r = got.get(iid) or c.get("reco") or []
        draft, source = (c["draft"], c["source"]) if c["source"] else ((r[0], "reco") if r else ("", ""))
        if blank:
            draft, source, r = "", "", []
        item = {"id": iid, "key": c["key"], "img": f"img/{iid}.png", "w": w, "h": h, "nb": c["nb"], "red": c["red"],
                "strokes": len(c["strokes"]), "draft": draft, "source": source,
                "formula": has_formula(draft), "reco": r}
        if "subs" in c:
            item["subs"] = c["subs"]
        items.append(item)
    for f in (out / "img").glob("*.png"):  # 上次多出来的图
        if f.stem not in {it["id"] for it in items}:
            f.unlink()
    tmp = out / "items.json.tmp"
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, out / "items.json")
    counts = {s: sum(1 for it in items if it["source"] == s) for s in SOURCES}
    counts["none"] = sum(1 for it in items if not it["source"])
    counts["with_reco"] = sum(1 for it in items if it["reco"])
    counts.update(total=len(items), red=sum(1 for it in items if it["red"]), formula=sum(1 for it in items if it["formula"]),
                  notebooks=len({it["nb"] for it in items}))
    if subs:
        counts["subs"] = {s: sum(1 for it in items if s in it["subs"]) for s in dict.fromkeys(subs)}
    return counts


# ---------------------------------------------------------------- 核对网页

def load_items(out):
    return json.loads((out / "items.json").read_text("utf-8"))


def load_labels(out):
    f = out / "labels.json"
    try:
        return json.loads(f.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def save_labels(out, labels):
    """{key: {truth, checked[, unreadable]}}：按笔迹 key 存，重新 build 换了编号也对得上。
    unreadable：用户点了「我自己也认不出」（这时 checked 是 false），算分时不算这一条、另数（2026-12-16 加）。"""
    tmp = out / "labels.json.tmp"
    tmp.write_text(json.dumps(labels, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, out / "labels.json")


PAGE_FIELDS = ("id", "key", "img", "w", "h", "red")  # /data 给网页的：只够画图，不带任何读法


PAGE = r"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>手写评测集核对</title><style>
body{font:15px/1.5 -apple-system,"Microsoft YaHei",sans-serif;margin:0;background:#f6f4ef;color:#222}
header{position:sticky;top:0;background:#fffdf8;border-bottom:1px solid #d9d3c6;padding:10px 16px;z-index:2}
header b{font-size:17px}#prog{margin-left:12px;color:#555}#msg{margin-left:12px;color:#2f7a3e}
main{padding:12px 16px 80px;max-width:1400px}
.row{display:grid;grid-template-columns:44px minmax(0,1fr);gap:8px 12px;align-items:start;background:#fff;
border:1px solid #e3ddd0;border-radius:10px;padding:10px;margin-bottom:10px}
.row>div:last-child{grid-column:2;max-width:720px}/* 图在上、输入框在下：带上下文的图宽，和输入框并排会缩到一半左右（2026-12-16） */
.row.done{border-color:#7fb58a;background:#f4fbf5}.row.unread{border-color:#c9b98f;background:#faf6ea}.row.cur{outline:2px solid #2f5fae}
.id{color:#888;font-size:13px}.img img{display:block;max-width:100%;max-height:600px;background:#fff}
input[type=text]{width:100%;box-sizing:border-box;font-size:17px;padding:6px 8px;border:1px solid #bbb;border-radius:6px}
.acts{display:flex;gap:16px;align-items:center;flex-wrap:wrap;margin-top:6px}
label{display:inline-flex;gap:6px;align-items:center;font-size:14px}
button.unr{font:inherit;font-size:14px;padding:3px 10px;border:1px solid #b9ab86;border-radius:6px;background:#fff;color:#5a4d2c;cursor:pointer}
button.unr[aria-pressed=true]{background:#efe3bf;border-color:#8c7a45}
.unrnote{font-size:13px;color:#7a6a3e}
.help{color:#666;font-size:13px;margin:6px 0 0}
</style></head><body>
<header><b>手写评测集核对</b><span id="prog"></span><span id="msg"></span>
<div class="help">照图在输入框里打出这一组手写的字（照写的原样，公式用普通文本或 LaTeX 都行）。图里深色的笔是这一组；<!--
-->旁边有别的字时，别的字画得淡，蓝框框出的才是要打的那一截。回车＝勾上「已核对」并跳到下一条。<!--
-->实在认不出就点「我自己也认不出」：这条另记下来，算分时不算。改动自动保存到 labels.json。</div></header>
<main id="list"></main>
<script>
let items = [], labels = {};
const $ = (s, e = document) => e.querySelector(s);
const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function load() {
  const r = await (await fetch('/data')).json();
  items = r.items; labels = r.labels; draw();
}
function draw() {  // 只有图、输入框（开头是空的或用户自己以前打的）、「已核对」和「我自己也认不出」：不显示任何读法
  $('#list').innerHTML = items.map((it, i) => {
    const l = labels[it.key] || {};
    return `<div class="row${l.checked ? ' done' : ''}${l.unreadable ? ' unread' : ''}" data-i="${i}"><div class="id">${it.id}<br>${it.red ? '红' : '黑'}</div>
      <div class="img"><img src="/${it.img}" alt="第 ${it.id} 组的手写"></div>
      <div><input type="text" value="${esc(l.truth || '')}" data-i="${i}" aria-label="第 ${it.id} 组写的是什么">
      <div class="acts"><label><input type="checkbox" ${l.checked ? 'checked' : ''} data-i="${i}"> 已核对</label>
      <button type="button" class="unr" data-i="${i}" aria-pressed="${l.unreadable ? 'true' : 'false'}">我自己也认不出</button>
      <span class="unrnote">${l.unreadable ? '记为认不出，算分时不算' : ''}</span></div></div></div>`;
  }).join('');
  prog();
}
const done = (it) => { const l = labels[it.key] || {}; return !!(l.checked || l.unreadable); };
function prog() {
  const n = items.filter((it) => (labels[it.key] || {}).checked).length;
  const u = items.filter((it) => (labels[it.key] || {}).unreadable).length;
  $('#prog').textContent = `已核对 ${n}，认不出 ${u}，共 ${items.length}`;
}
let timer = null;
function save() {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    const r = await fetch('/save', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(labels) });
    $('#msg').textContent = r.ok ? '已保存' : '没存上：' + r.status;
    setTimeout(() => { $('#msg').textContent = ''; }, 1500);
  }, 300);
}
function setL(i, patch) {  // 勾「已核对」和「认不出」只能有一个
  const it = items[i]; labels[it.key] = Object.assign({ truth: '', checked: false, unreadable: false }, labels[it.key], patch);
  const l = labels[it.key], row = document.querySelector(`.row[data-i="${i}"]`);
  row.classList.toggle('done', !!l.checked);
  row.classList.toggle('unread', !!l.unreadable);
  $('input[type=checkbox]', row).checked = !!l.checked;
  $('button.unr', row).setAttribute('aria-pressed', l.unreadable ? 'true' : 'false');
  $('.unrnote', row).textContent = l.unreadable ? '记为认不出，算分时不算' : '';
  prog(); save();
}
function goNext(i) {  // 跳到后面第一条还没核对、也没记为认不出的
  let j = i + 1;
  while (j < items.length && done(items[j])) j++;
  const next = document.querySelector(`input[type=text][data-i="${j < items.length ? j : i + 1}"]`);
  if (next) { next.focus(); next.select(); next.scrollIntoView({ block: 'center' }); }
}
document.addEventListener('input', (e) => { if (e.target.type === 'text') setL(+e.target.dataset.i, { truth: e.target.value }); });
document.addEventListener('change', (e) => {
  if (e.target.type !== 'checkbox') return;
  setL(+e.target.dataset.i, e.target.checked ? { checked: true, unreadable: false } : { checked: false });
});
document.addEventListener('click', (e) => {
  const b = e.target.closest('button.unr'); if (!b) return;
  const i = +b.dataset.i, on = !(labels[items[i].key] || {}).unreadable;
  setL(i, on ? { unreadable: true, checked: false } : { unreadable: false });
  if (on) goNext(i);
});
document.addEventListener('focusin', (e) => {
  document.querySelectorAll('.row.cur').forEach((r) => r.classList.remove('cur'));
  const row = e.target.closest('.row'); if (row) row.classList.add('cur');
});
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Enter' || e.target.type !== 'text' || e.isComposing) return;
  e.preventDefault();
  const i = +e.target.dataset.i;
  setL(i, { truth: e.target.value, checked: true, unreadable: false });
  goNext(i);
});
load().then(() => {
  const first = items.findIndex((it) => !done(it));
  const el = document.querySelector(`input[type=text][data-i="${first < 0 ? 0 : first}"]`);
  if (el) { el.focus(); el.scrollIntoView({ block: 'center' }); }
});
</script></body></html>"""


def make_handler(out):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                return self.send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            if self.path == "/data":  # 网页只拿画图要的几项：读法（draft、reco）、来源一概不给（2026-12-16）
                items = [{k: it.get(k) for k in PAGE_FIELDS} for it in load_items(out)]
                body = json.dumps({"items": items, "labels": load_labels(out)}, ensure_ascii=False)
                return self.send(200, body.encode("utf-8"), "application/json; charset=utf-8")
            m = re.fullmatch(r"/img/(e\d+\.png)", self.path)
            if m and (out / "img" / m.group(1)).is_file():
                return self.send(200, (out / "img" / m.group(1)).read_bytes(), "image/png")
            self.send(404, b"not found", "text/plain")

        def do_POST(self):
            if self.path != "/save":
                return self.send(404, b"not found", "text/plain")
            n = int(self.headers.get("Content-Length") or 0)
            try:
                labels = json.loads(self.rfile.read(n).decode("utf-8"))
                if not isinstance(labels, dict):
                    raise ValueError
            except ValueError:
                return self.send(400, b"bad json", "text/plain")
            keys = {it["key"] for it in load_items(out)}
            clean = {}
            for k, v in labels.items():
                if k in keys and isinstance(v, dict):
                    unread = bool(v.get("unreadable"))  # 「我自己也认不出」：另记一项，和「已核对」不同时成立
                    clean[k] = {"truth": str(v.get("truth") or "")[:500], "checked": bool(v.get("checked")) and not unread}
                    if unread:
                        clean[k]["unreadable"] = True
            keep = {k: v for k, v in load_labels(out).items() if k not in keys}  # 以前的、这次没选上的答案留着
            save_labels(out, {**keep, **clean})
            self.send(200, b'{"ok":true}', "application/json")
    return H


def serve(out, port):
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(out))
    return srv


# ---------------------------------------------------------------- 打分

def norm(t):
    """比较前统一：全角半角（NFKC）、去掉空白。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", t or ""))


def edit_distance(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def truths(out, confirmed=False):
    """{编号: 标准答案}：核对过的（labels.json 里勾了「已核对」的）；confirmed 时另把用户核过的来源（「已确认」，
    和 --subs 时页面文件里的「已更正」）的预填读法直接当答案。用户记为「认不出」的一概不算。"""
    labels, res = load_labels(out), {}
    for it in load_items(out):
        lab = labels.get(it["key"]) or {}
        if lab.get("unreadable"):
            continue
        truth = lab.get("truth") if lab.get("checked") else (it["draft"] if confirmed and it["source"] in USER_SOURCES else None)
        if truth and norm(truth):
            res[it["id"]] = truth
    return res


def score(out, confirmed=False, hyp=None):
    """读法相对标准答案的字错误率。hyp：{编号: 读法}（几个读法时取每组编辑最少的，即「取优」上限）；
    不给就是 Windows 识别。返回 {n, chars, edits, cer, mean, by: {红/黑/公式}, unreadable}；
    unreadable 是用户记为「认不出」、不算分的条数。"""
    tr = truths(out, confirmed)
    rows, items, labels = [], load_items(out), load_labels(out)
    for it in items:
        truth = tr.get(it["id"])
        if not truth:
            continue
        t = norm(truth)
        cands = (hyp or {}).get(it["id"]) if hyp is not None else (it.get("reco") or [""])[0]
        cands = cands if isinstance(cands, list) else [cands or ""]
        rows.append({"id": it["id"], "red": it["red"], "formula": has_formula(truth), "chars": len(t), "lang": lang_of(truth),
                     "edits": min(edit_distance(norm(h), t) for h in cands)})

    def agg(rs):
        if not rs:
            return {"n": 0}
        c, e = sum(r["chars"] for r in rs), sum(r["edits"] for r in rs)
        return {"n": len(rs), "chars": c, "edits": e, "cer": round(e / c, 3), "mean": round(sum(r["edits"] / r["chars"] for r in rs) / len(rs), 3)}

    res = agg(rows)
    res["by"] = {"红笔": agg([r for r in rows if r["red"]]), "黑笔": agg([r for r in rows if not r["red"]]),
                 "含公式或符号": agg([r for r in rows if r["formula"]])}
    for name in ("中文", "英文", "中英混写"):  # 按标准答案里的字分（2026-11-14 加语种判断时加的）
        res["by"][name] = agg([r for r in rows if r["lang"] == name])
    res["unreadable"] = sum(1 for it in items if (labels.get(it["key"]) or {}).get("unreadable"))
    return res


def lang_of(text):
    """标准答案是什么语种：有汉字也有拉丁字母是「中英混写」，只有汉字「中文」，只有拉丁字母「英文」，都没有「符号」。"""
    han = bool(re.search(r"[㐀-鿿]", text or ""))
    lat = bool(re.search(r"[A-Za-z]", text or ""))
    return "中英混写" if han and lat else "中文" if han else "英文" if lat else "符号"


def run_reco(data, out, reco=None):
    """用现在的 Windows 识别（先判断中文还是英文，recognize.recognize_lang）重新认评测集的每组。
    返回 ({编号: 最可能的读法}, {编号: 判出的语种})；笔迹找不到全的组（页删了）不在里面。"""
    groups = list(item_strokes(data, out).items())
    got = reco(groups) if reco else recognize.recognize_lang(groups, inksheet.reading_lines)
    return {k: v["text"][0] for k, v in got.items()}, {k: v["lang"] for k, v in got.items()}


def item_strokes(data, out):
    """{编号: 这组的笔迹}；笔迹找不到全（页删了）的不在里面。"""
    by_id = Strokes(page_files(data)).by_id
    res = {}
    for it in load_items(out):
        ss = [by_id[i] for i in it["key"].split("|") if i in by_id]
        if len(ss) == it["strokes"]:
            res[it["id"]] = ss
    return res


def cells(data, out):
    """按发送时的字帖画法（inksheet.cell）重画评测集的每组，存到 cells/。笔迹找不到的（页删了）沿用原来的图。返回重画了几组。"""
    strokes = item_strokes(data, out)
    (out / "cells").mkdir(exist_ok=True)
    n = 0
    for it in load_items(out):
        ss = strokes.get(it["id"])
        rows = list(inksheet.row_cells(it["id"], ss or []))
        im = rows[0][1] if len(rows) == 1 else inksheet.sheet(rows)
        dst = out / "cells" / f"{it['id']}.png"
        if im is None:
            from PIL import Image
            Image.open(out / it["img"]).save(dst)
            continue
        im.save(dst)
        n += 1
    return n


def run_ocr(data, out, variants):
    """PP-OCR 各版本、各档识别每组（按笔画分行、每行只用识别模型）：存 ocr-版本-档.json，
    返回 {变体: (结果, 每组平均用时秒)}。"""
    import time
    import ocr
    res = {}
    strokes = item_strokes(data, out)
    for v in variants:
        version, model = v.split(":")
        eng = ocr.engine(version, model)
        ocr.read_strokes(next(iter(strokes.values())), eng)  # 预热
        got, t0 = {}, time.perf_counter()
        for iid, ss in strokes.items():
            got[iid] = ocr.read_strokes(ss, eng)
        res[v] = (got, (time.perf_counter() - t0) / max(1, len(strokes)))
        (out / f"ocr-{version}-{model}.json").write_text(json.dumps(got, ensure_ascii=False, indent=1), "utf-8")
    return res


def unread_note(r):
    return f"；用户认不出、不算的 {r['unreadable']} 组" if r.get("unreadable") else ""


def print_score(name, r):
    if not r["n"]:
        print(f"{name}：没有核对过的答案{unread_note(r)}")
        return
    by = "，".join(f"{k} {v['cer']}（{v['n']}）" for k, v in r["by"].items() if v["n"])
    print(f"{name} CER：{r['cer']}（{r['n']} 组、{r['chars']} 字；{by}{unread_note(r)}）")


def main(argv=None):
    ap = argparse.ArgumentParser(description="手写评测集：build / serve / score")
    ap.add_argument("cmd", choices=["build", "serve", "score", "cells", "ocr", "reco"])
    ap.add_argument("--data", default=str(ROOT / "data"))
    ap.add_argument("--out", help="输出目录（build、serve、score、cells、ocr、reco 都用它）；不给是 <data>/evalset")
    ap.add_argument("--projects", nargs="*", default=[str(Path.home() / ".claude" / "projects")])
    ap.add_argument("--subs", nargs="+", help="build：只从这几次交稿的组里挑，预填读法取页面文件里的 reads（不读对话记录）")
    ap.add_argument("--pick", help="build：JSON 文件，列出要的那几条的笔号集合（照文件里的顺序；不给就照现在的挑法）")
    ap.add_argument("--no-reco", action="store_true", help="build：不现跑 Windows 识别")
    ap.add_argument("--blank", action="store_true",
                    help="build：items.json 里不留任何读法（没有预填、没有 Windows 识别，也不现跑识别），标准答案全由用户照图打")
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--confirmed", action="store_true", help="score：「已确认」来源的读法不用核对，直接当答案")
    ap.add_argument("--hyp", nargs="*", help="score：别的读法文件（{编号: 文字}）；给几个时取每组最好的")
    ap.add_argument("--variants", nargs="*", default=["PP-OCRv5:mobile", "PP-OCRv5:server", "PP-OCRv6:small", "PP-OCRv6:medium"],
                    help="ocr：要比的 PP-OCR 版本:档位")
    a = ap.parse_args(argv)
    data = Path(a.data)
    out = Path(a.out) if a.out else data / "evalset"
    if a.cmd == "build":
        keys = read_pick(a.pick) if a.pick else None
        c = build(data, a.projects, a.n, out=out, subs=a.subs, keys=keys, live_reco=not a.no_reco, blank=a.blank)
        print(f"生成 {c['total']} 组（红笔 {c['red']}，含公式或符号 {c['formula']}，来自 {c['notebooks']} 本）："
              f"已确认 {c['confirm']}、已更正 {c['fix']}、Claude 转写的问题 {c['q']}、Claude 的转写 {c['read']}、"
              f"只有 Windows 识别 {c['reco']}、没有读法 {c['none']}；有 Windows 识别结果的 {c['with_reco']} 组。\n输出：{out}")
        if c.get("subs"):
            print("各次交稿里有几条：" + "，".join(f"{k} {v}" for k, v in c["subs"].items()))
    elif a.cmd == "serve":
        srv = serve(out, a.port)
        print(f"核对网页：http://127.0.0.1:{a.port}/ （Ctrl+C 停止）")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
    elif a.cmd == "cells":
        print(f"按字帖画法重画了 {cells(data, out)} 组：{out / 'cells'}")
    elif a.cmd == "reco":
        print_score("Windows 识别（生成评测集时存下的）", score(out, a.confirmed))
        hyp, langs = run_reco(data, out)
        print_score("Windows 识别（现在，先判断语种）", score(out, a.confirmed, hyp))
        print("判出的语种：" + "，".join(f"{k} {sum(1 for v in langs.values() if v == k)} 组" for k in sorted(set(langs.values()))))
    elif a.cmd == "ocr":
        win = {it["id"]: (it.get("reco") or [""])[0] for it in load_items(out)}
        print_score("Windows 识别", score(out, a.confirmed))
        for v in a.variants:  # 一个一个跑、跑完就打印（模型第一次用要下载）
            got, sec = run_ocr(data, out, [v])[v]
            print_score(f"{v}（每组 {sec:.2f} 秒）", score(out, a.confirmed, got))
            print_score(f"  和 Windows 取优（上限）", score(out, a.confirmed, {k: [win.get(k, ""), got.get(k, "")] for k in got}))
    elif a.hyp:
        hyps = [json.loads(Path(p).read_text("utf-8")) for p in a.hyp]
        merged = {k: [h.get(k, "") for h in hyps] for k in set().union(*hyps)}
        print_score("、".join(Path(p).stem for p in a.hyp), score(out, a.confirmed, merged))
    else:
        r = score(out, a.confirmed)
        if not r["n"]:
            print(f"还没有核对过的答案（或加 --confirmed 用已确认的读法）{unread_note(r)}")
            return 0
        print(f"Windows 识别 CER：{r['cer']}（{r['n']} 组、{r['chars']} 字、{r['edits']} 处编辑；逐组平均 {r['mean']}{unread_note(r)}）")
        for k, v in r["by"].items():
            if v["n"]:
                print(f"  {k}：{v['cer']}（{v['n']} 组）")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ValueError as e:  # --subs、--pick 给的东西对不上：说一句，不打一大串
        sys.exit(f"没做成：{e}")
