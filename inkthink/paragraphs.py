"""交稿时把这一页的读法与图上仍完整的原组对应起来。"""
from collections import defaultdict
from itertools import groupby
import math
import re

import inksheet
import pages
import red_runs
import relations
import stitch


def number_reviews(reads):
    """旧更正第一次交稿时补号。保留已经作废和撤销的号，按第一次更正的时刻排。"""
    last = 0
    missing = []
    for r in reads:
        if not isinstance(r, dict):
            continue
        if re.fullmatch(r"P[1-9]\d*", str(r.get("pid"))):
            last = max(last, int(r["pid"][1:]))
        elif isinstance(r.get("fix"), dict):
            first = r["fix"]
            while isinstance(first.get("previous"), dict):
                first = first["previous"]
            missing.append((first.get("at") or 0, r))
    for _, r in sorted(missing, key=lambda item: item[0]):
        last += 1
        r["pid"] = f"P{last}"
    return bool(missing)


def version(strokes):
    # 和平板用同一个坐标原点。保留原有的十分之一页面单位，整组平移不改变任何一项。
    ordered = sorted((s for s in strokes if s.get("pts") and not s.get("erasedAt")), key=lambda s: s["id"])
    if not ordered:
        return []
    x, y = ordered[0]["pts"][0][:2]
    result = []
    for s in ordered:
        checksum = 2166136261
        for pt in s["pts"]:
            pressure = pt[2] if len(pt) > 2 and pt[2] is not None else .5
            for value in ((pt[0] - x) * 10, (pt[1] - y) * 10, pressure * 1000):
                checksum = ((checksum ^ math.floor(value + .5)) * 16777619) & 0xffffffff
        result.append([s["id"], s.get("c") or "", s.get("w", 2.1), len(s["pts"]), checksum])
    return result


def apply_card_reviews(page, cards):
    """把已经答过的卡片合进读法。平板的存页若与答卡交错，保留它刚写的笔迹和较新的更正。"""
    reads = page.setdefault("reads", [])
    for card in cards:
        fix = card["fix"]
        if any(r.get("cardId") == card["cardId"] for r in reads if isinstance(r, dict)):
            continue
        prior = None
        for r in reversed(reads):
            if not isinstance(r, dict) or r.get("apart"):
                continue
            same_read = all(r.get(k) == card.get(k) for k in ("req", "t", "anchor"))
            same_version = ((r.get("fix") or {}).get("version") or r.get("version")) == fix["version"]
            if same_read or same_version and (r.get("text") == card["text"] or (r.get("fix") or {}).get("at", 0) > fix["at"]):
                prior = r
                break
        if card.get("pid"):
            # 候答期间平板可能先分了同一个号，已经存盘的卡片号优先。
            for r in reads:
                if r is not prior and isinstance(r, dict) and r.get("pid") == card["pid"]:
                    last = max(int(x["pid"][1:]) for x in reads if isinstance(x, dict) and x.get("pid"))
                    r["pid"] = f"P{last + 1}"
        if prior is None:
            reads.append(dict(card))
        else:
            prior["cardId"] = card["cardId"]
            if (prior.get("fix") or {}).get("at", 0) <= fix["at"]:
                if prior.get("fix"):
                    fix = dict(fix, previous=prior["fix"])
                prior["fix"] = fix
                prior["text"] = card["text"]
            if card.get("pid"):
                prior["pid"] = card["pid"]
    number_reviews(reads)


def near_ink(stroke, stroke_box, box, radius):
    # 只看真正经过的线段。框角按圆弧量两个字高，斜引线的空外框不能让整片字都入选。
    if pages.box_dist(stroke_box, box) > radius:
        return False
    pts = stroke["pts"]
    if any(pages.box_dist(p[:2] * 2, box) <= radius for p in pts):
        return True
    left, top, right, bottom = box
    for a, b in zip(pts, pts[1:]):
        if stitch.segment_hits(a, b, box):
            return True
        dx, dy = b[0] - a[0], b[1] - a[1]
        length2 = dx*dx + dy*dy
        if length2:
            for x in (left, right):
                for y in (top, bottom):
                    t = max(0, min(1, ((x-a[0])*dx + (y-a[1])*dy) / length2))
                    if math.hypot(x-a[0]-t*dx, y-a[1]-t*dy) <= radius:
                        return True
    return False


def _version_ids(sig):
    if isinstance(sig, list) and all(isinstance(v, list) and len(v) == 5 and not isinstance(v[0], (list, dict)) for v in sig):
        return frozenset(v[0] for v in sig)
    return None


def _select_table_read(r, strokes, by_ids, group, mine, rows, line_texts):
    """M7：从新往旧挑。先按笔和版本认整组，核过的看 fix，旧更正看 fix.live，旧 AI 读法看原笔和擦除时刻。
    整组对不上时，整组版本、行号、该行的笔和核对记录须相符，每行取最新，收齐才拼。按行核过只保留字。
    核过的整组须有 P 加不带前导零的正整数作编号。有效整组 P 号优先，其次取最新的未核读法。
    按行的只有每行都比最新有效整组读法新（或没有整组读法）才拼得成（M7 第 5 条，暂定）。
    平板的 pruneReads 在常见的情形下（各行的新读法把一条整组的 AI 读法盖全了）也是删掉那条整组的，取舍一样；
    平板灰字挑哪条和这里不全一样（它不看版本、只看笔有没有被更新的读法占了），见 M7 的 STATE.md。
    """
    if (not isinstance(r, dict) or r.get("apart") or not isinstance(r.get("ids"), list)
            or not isinstance(r.get("text"), str) or not r["text"].strip()):
        return None
    fix = r.get("fix") or {}
    if not isinstance(fix, dict) or (r.get("reviewOnly") and not fix):
        return None
    live = frozenset(i for i in r["ids"] if i in strokes and not strokes[i].get("erasedAt"))
    sig = fix.get("version") if fix else r.get("version")
    if sig:
        ids = _version_ids(sig)
    elif fix:
        ids = frozenset(fix.get("live") or [])
    else:
        ids = frozenset(i for i in r["ids"] if not (0 < (strokes.get(i, {}).get("erasedAt") or 0) <= (r.get("t") or 0)))
    gid = by_ids.get(ids)
    if gid and live == ids and (not sig or sig == group[gid].get("version")):
        pid = r.get("pid") if fix else None
        if fix and not re.fullmatch(r"P[1-9]\d*", str(pid)):
            return None
        if gid in rows and (rows[gid]["pid"] or not pid):
            return None
        return gid, live, pid, fix, r["text"], None

    whole = r.get("version")
    gid = by_ids.get(_version_ids(whole))
    at = re.fullmatch(r"g\d+:([1-9]\d*)", str(r.get("anchor") or ""))
    if not at or not gid or gid in rows or whole != group[gid].get("version"):
        return None
    if gid not in line_texts:
        line_texts[gid] = [[frozenset(s["id"] for s in line), line, None] for line in inksheet.lines(mine[gid])]
    lines, k = line_texts[gid], int(at.group(1))
    if len(lines) < 2 or k > len(lines):
        return None
    ids, line_strokes, text = lines[k - 1]
    if ids != live or text is not None:
        return None
    if fix and (fix.get("version") != version(line_strokes) if fix.get("version")
                else frozenset(fix.get("live") or []) != live):
        return None
    lines[k - 1][2] = r["text"].strip()
    pieces = [line[2] for line in lines]
    if None in pieces:
        return None
    return gid, live, None, {}, "\n".join(pieces), pieces


def table(page, groups, mine, crop, only, since, layout=None):
    reads = page.get("reads") or []
    if not reads:
        return []
    strokes = {s["id"]: s for s in pages.ink(page) if s.get("id")}
    by_ids = {frozenset(s["id"] for s in ss): gid for gid, ss in mine.items()}
    group = {g["id"]: g for g in groups}
    red = [(s, pages.stroke_box(s)) for ss in mine.values() for s in ss if s.get("c") == "r" and s.get("t0", 0) > since]
    clip = [crop.get(k) for k in ("x0", "y0", "x1", "y1")]
    rows = {}
    line_texts = {}
    for r in reversed(reads):
        matched = _select_table_read(r, strokes, by_ids, group, mine, rows, line_texts)
        if matched is None:
            continue
        gid, ids, pid, fix, text, pieces = matched
        g, ss = group[gid], mine[gid]
        box = pages.stroke_box(ss[0])
        for s in ss[1:]:
            box = pages.union(box, pages.stroke_box(s))
        if None in clip or not stitch.contains(clip, box):
            continue
        # 在目标组两个字高内经过的红笔也算引用，包括引线的两端；斜线的空外框不算。
        keep = not pid or bool(re.search(r"[=\\^_]|\d{2,}", text)) or bool(only and g.get("inSel"))
        if not keep:
            radius = 2 * inksheet.character_height(ss)
            keep = any(s["id"] not in ids and near_ink(s, bounds, box, radius) for s, bounds in red)
        rows[gid] = dict(pid=pid, group=gid, red=bool(g.get("red")), text=text, bbox=list(box),
                         status=("已确认" if fix.get("confirmed") else "已更正") if pid else "AI 读·未核", keep=keep)
        if pieces is not None:
            rows[gid]["pieces"] = pieces
    out = sorted(rows.values(), key=lambda row: (not row["pid"], int((row["pid"] or row["group"])[1:])))
    if out:
        join_lines(out, relations.page_layout(groups, mine) if layout is None else layout)
    return out


def _sep(before, after):
    x, y = before.rstrip()[-1:], after.lstrip()[:1]
    return " " if x.isascii() and x.isalnum() and y.isascii() and y.isalnum() else ""


def _connected_runs(runs, refs):
    """同一片覆盖的段归在一处，每处按原版面顺序列出块。"""
    neighbors = [set() for run in runs]
    first = {}
    for n, run in enumerate(runs):
        for i in run:
            other = first.setdefault(refs[i], n)
            if other != n:
                neighbors[n].add(other)
                neighbors[other].add(n)
    seen = set()
    for n in range(len(runs)):
        if n in seen:
            continue
        component, todo = [], [n]
        seen.add(n)
        while todo:
            index = todo.pop()
            component.append(index)
            for other in neighbors[index] - seen:
                seen.add(other)
                todo.append(other)
        yield [i for index in sorted(component) for i in runs[index]]


def join_lines(rows, layout):
    """只合有完整、同种读法且每片连续的版面行。某片不能用，全组退回，再检查受牵连的行。"""
    by = {r["group"]: r for r in rows}
    blocks = layout["rows"]
    runs = [run for n in range(len(layout["lines"])) for run in red_runs.line_runs(layout, n) if run]
    group_refs = defaultdict(set)
    for block in blocks:
        group_refs[block["gid"]].add(block["ref"])
    split = set()
    texts = {gid: r["text"] for gid, r in by.items()}
    for gid, row in by.items():
        if pieces := row.get("pieces"):
            parts = {f"{gid}:{k}": text for k, text in enumerate(pieces, 1)}
            if parts.keys() == group_refs[gid]:
                split.add(gid)
                texts.update(parts)

    while True:
        refs = [b["ref"] if b["gid"] in split else b["gid"] for b in blocks]
        accepted, fallback = [], set()
        for indices in _connected_runs(runs, refs):
            gids = {blocks[i]["gid"] for i in indices}
            # 一片跨行时也只出一次字；另一片插在它中间，就无法按纸上顺序读。
            parts = [(ref, list(chunk)) for ref, chunk in groupby(indices, key=refs.__getitem__)]
            if (not gids <= by.keys() or len({bool(by[g]["pid"]) for g in gids}) != 1
                    or len({ref for ref, _ in parts}) != len(parts)):
                fallback.update(gids & split)
                continue
            if len(gids) == 1:
                gid = next(iter(gids))
                if gid not in split or len(parts) == len(group_refs[gid]):
                    continue  # 整组自己独占这一处，沿用原来的整组行。
            accepted.append((gids, parts))
        if not fallback:
            # 按行交齐的组只在有一行要和别的组合成一行时才拆开写；各行都各自一处时照旧整组一行（M7 的写法，带队定，暂定）。
            fallback = {gid for gid in split if not any(gid in gids and len(gids) > 1 for gids, _ in accepted)}
            if not fallback:
                break
        split.difference_update(fallback)

    for gids, parts in accepted:
        seps = [""]
        for (prev, left), (ref, right) in zip(parts, parts[1:]):
            same_line = blocks[left[-1]]["line"] == blocks[right[0]]["line"]
            seps.append(_sep(texts[prev], texts[ref]) if same_line else "\n")
        line = dict(refs=[ref for ref, _ in parts], seps=seps)
        for gid in gids:
            by[gid].setdefault("table_lines", []).append(line)
