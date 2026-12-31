"""空白本子的投递分片。几何编号只看纸面，选哪些图才用这次交给谁、要答哪些组。"""
import copy
from math import ceil, floor, hypot, isfinite, sqrt
from statistics import median

from PIL import Image, ImageDraw

import inksheet
import locator
import pages
import prompt
import red_runs


def bounds(boxes):
    it = iter(boxes)
    box = next(it)
    for other in it:
        box = pages.union(box, other)
    return list(box)


def span(box):
    return max(box[2] - box[0], box[3] - box[1])


def area(box):
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def contains(outer, inner):
    return all(outer[i] <= inner[i] and outer[i + 2] >= inner[i + 2] for i in (0, 1))


def window_spec(vw):
    if not isinstance(vw, dict):
        return None
    box, scale = vw.get("clip"), vw.get("s")
    if not isinstance(box, list) or len(box) != 4:
        return None
    if not all(type(n) in (int, float) and isfinite(n) for n in [*box, scale]) or area(box) <= 0 or scale <= 0:
        return None
    return dict(clip=box, scale=min(scale, 1600 / span(box)))


def click_window(viewport, content):
    tile = window_spec(viewport)
    if tile and area(tile["clip"]) < .6 * area(content):
        return dict(tile, file="window.png", regions=[])


def padded(box, pad):
    return [box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad]


def local_scale(box, hb):
    w, h = box[2] - box[0], box[3] - box[1]
    return min(2.0, max(.35, 42 / hb), 1400 / max(w, h), sqrt(1.15e6 / (w * h)))


def block_height(ids, heights, h):
    values = [heights[k] for k in ids if k in heights]
    return median(values) if len(values) >= 3 else h


def components(ids, boxes, gap, touches=None):
    # 扫到右边已经够远的框就停；单链按成员之间的距离连，不能把一片外框里的空地也当作字。
    ordered = sorted(ids, key=lambda k: (*boxes[k], k))
    parent = {k: k for k in ordered}

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for i, k in enumerate(ordered):
        a = boxes[k]
        for j in range(i + 1, len(ordered)):
            key = ordered[j]
            if boxes[key][0] > a[2] + gap:
                break
            if pages.box_dist(a, boxes[key]) <= gap and (touches is None or touches(k, key)):
                parent[root(key)] = root(k)
    parts = {}
    for k in ordered:
        parts.setdefault(root(k), []).append(k)
    return list(parts.values())


def best_cut(keys, boxes, h):
    # 一组在同一轴上的所有笔迹投影取包络。包络里面即使有白，也不能在那里把这组一分为二。
    best = None
    for axis in (0, 1):
        order = sorted(keys, key=lambda k: boxes[k][axis])
        start = right = boxes[order[0]][axis]
        end = max(boxes[k][axis + 2] for k in keys)
        for i, k in enumerate(order):
            left = boxes[k][axis]
            gap = left - right
            if gap > 0:
                mid = (right + left) / 2
                # 宽走廊优先；选能最大程度缩短长边的切口，窄缝只作兜底。
                score = (gap >= .8 * h, min(mid - start, end - mid), gap)
                if best is None or score > best[0]:
                    best = score, axis, mid, order[:i], order[i:]
            right = max(right, boxes[k][axis + 2])
    return best


def split_part(keys, boxes, heights, h, edges=(None,) * 4):
    core = bounds(boxes[k] for k in keys)
    clip = padded(core, max(.8 * h, 48))
    for i, edge in enumerate(edges):
        if edge is not None:
            clip[i] = edge
    hb = block_height(keys, heights, h)
    long_edge = span(core)
    char_px = hb * local_scale(clip, hb)
    if long_edge <= 18 * h:
        stop = "length"
    elif char_px >= 36:
        stop = "readable"
    else:
        cut = best_cut(keys, boxes, h)
        if cut:
            _, axis, mid, left, right = cut
            a, b = list(edges), list(edges)
            a[axis + 2], b[axis] = mid + .75 * h, mid - .75 * h
            yield from split_part(left, boxes, heights, h, a)
            yield from split_part(right, boxes, heights, h, b)
            return
        stop = "no_gap"
    # 投递后也能查出这一块是已经够清楚，还是两个方向都没有整组之间的切口。
    yield dict(clip=clip, core=core, keys=keys,
               split_check=dict(long_edge_h=long_edge / h, char_px=char_px, stop=stop))


def segment_hits(a, b, box):
    # 斜线的外框可能盖住整片空地，只有线段确实穿入框时才算相碰。
    lo, hi = 0., 1.
    for axis in (0, 1):
        delta = b[axis] - a[axis]
        if delta:
            ends = sorted(((box[axis] - a[axis]) / delta, (box[axis + 2] - a[axis]) / delta))
            lo, hi = max(lo, ends[0]), min(hi, ends[1])
        elif not box[axis] <= a[axis] <= box[axis + 2]:
            return False
    return lo <= hi


def main_ends(strokes):
    def chord(s):
        a, b = s["pts"][0], s["pts"][-1]
        return hypot(b[0] - a[0], b[1] - a[1])
    pts = max(strokes, key=chord)["pts"]
    return pts[0], pts[-1]


def touches_box(strokes, box):
    return any(segment_hits(a, b, box) for s in strokes for a, b in zip(s["pts"], s["pts"][1:]))


def paths_meet(first, second):
    # 图形片可以收下相交的两根坐标轴；两条相隔很远的斜线也可能外框重叠，不能据此外接成一片。
    def side(a, b, p):
        return (b[0]-a[0]) * (p[1]-a[1]) - (b[1]-a[1]) * (p[0]-a[0])

    for s in first:
        for t in second:
            for a, b in zip(s["pts"], s["pts"][1:]):
                box = [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])]
                for c, d in zip(t["pts"], t["pts"][1:]):
                    if (segment_hits(c, d, box) and side(a, b, c) * side(a, b, d) <= 0
                            and side(c, d, a) * side(c, d, b) <= 0):
                        return True
    return False


def partition(mine, boxes, heights, h):
    long = [k for k in mine if span(boxes[k]) > 4 * h]
    parts = components(boxes.keys() - set(long), boxes, max(2.5 * h, 160))
    # 孤零零的一两笔再找最近的片，不能借一个点把两个已有的片串起来。
    small = [p for p in parts if len(p) == 1 and 0 < len(mine.get(p[0], [])) <= 2]
    for p in small:
        if len(p) != 1 or p not in parts:
            continue
        nearest = min(((pages.box_dist(boxes[p[0]], boxes[k]), i) for i, q in enumerate(parts)
                       if q is not p for k in q), default=None)
        if nearest and nearest[0] <= 4 * h:
            parts[nearest[1]].extend(p)
            parts.remove(p)

    bases = [(i, k, boxes[k]) for i, p in enumerate(parts) for k in p]
    # 没有普通字组作底时，孤立的大框和多笔图形也能作连线的两端。
    ends_by_key = {k: main_ends(mine[k]) for k in long}
    seeds = []
    for k, (a, b) in ends_by_key.items():
        if len(mine[k]) <= 3 and hypot(a[0] - b[0], a[1] - b[1]) >= .5 * span(boxes[k]):
            continue
        if not any(pages.box_dist(boxes[k], box) <= h and touches_box(mine[k], padded(box, h))
                   for _, _, box in bases):
            seeds.append(k)
    for k in seeds:
        bases.append((len(parts), k, boxes[k]))
        parts.append([k])
    links, free = [], []
    for k in long:
        if k in seeds:
            continue
        # 主笔两端只用来找相连的片；落笔先后不能说明箭头指向。
        ends = []
        for x, y, *_ in ends_by_key[k]:
            near = min(((pages.box_dist([x, y, x, y], box), i, key) for i, key, box in bases), default=None)
            if near and near[0] <= h:
                ends.append(near)
        if len(ends) == 2 and ends[0][1] != ends[1][1]:
            ka, kb = ends[0][2], ends[1][2]
            if pages.box_dist(boxes[ka], boxes[kb]) > 2.5 * h:
                links.append((k, ka, kb))
                continue
        touches = {i for _, i, _ in ends}
        for i, _, box in bases:
            if i in touches or pages.box_dist(boxes[k], box) > h:
                continue
            if touches_box(mine[k], padded(box, h)):
                touches.add(i)
        if len(touches) == 1:
            parts[touches.pop()].append(k)
        else:
            free.append(k)
    parts.extend(components(free, boxes, 0, lambda a, b: paths_meet(mine[a], mine[b])))
    regions = [r for p in parts for r in split_part(p, boxes, heights, h)]
    regions.sort(key=lambda r: (r["core"][1], r["core"][0], r["core"]))
    numbered = []
    while regions:
        top = regions[0]["core"][1]
        end = next((i for i, r in enumerate(regions) if r["core"][1] > top + 3 * h), len(regions))
        numbered.extend(sorted(regions[:end], key=lambda r: (r["core"][0], r["core"][1], r["core"])))
        del regions[:end]
    owner = {}
    for i, r in enumerate(numbered, 1):
        r["id"] = f"R{i}"
        owner.update(dict.fromkeys(r["keys"], r["id"]))
        r["groups"] = [k for k in r["keys"] if k in mine]
    return numbered, [dict(group=k, regions=[owner[a], owner[b]]) for k, a, b in links]


def covered_area(boxes):
    # 用外框的并集估算留白；重叠的字、笔和蓝字只能计一次面积。
    xs = sorted({b[i] for b in boxes for i in (0, 2)})
    area = 0
    for x, right in zip(xs, xs[1:]):
        end = float("-inf")
        for lo, hi in sorted((b[1], b[3]) for b in boxes if b[0] <= x < b[2]):
            area += (right - x) * max(0, hi - max(lo, end))
            end = max(end, hi)
    return area


def rank_regions(regions, links, groups, marks, h, since, only, verdicts, omit=frozenset()):
    live = {g["id"] for g in groups if g.get("n", 0) > g.get("erased", 0)}
    questions = {g["id"] for g in groups if prompt.asking(g)} & (live - marks)
    selected = {g["id"] for g in groups if only and g.get("inSel")} & live
    stamps = {g["id"]: max(g.get("t1") or g.get("t0") or 0, g.get("erasedAt") or 0) for g in groups}
    related = {r["id"]: set(r["groups"]) for r in regions}
    for link in links:
        for rid in link["regions"]:
            related[rid].add(link["group"])
    # 没有本对话的已读时刻时，只用最近一次能让块入选的动笔作「新」的依据。
    erased = [g for g in groups if g["id"] not in live and g.get("erasedAt")]
    eligible = {k for keys in related.values() for k in keys} - marks
    eligible.update(g["id"] for g in erased)
    if since is None:
        newest = max((stamps[k] for k in eligible), default=0)
        fresh = {k for k in eligible if stamps[k] == newest and newest > 0}
    else:
        fresh = {k for k in eligible if stamps[k] > since}
    erased = [g for g in erased if g["id"] in fresh]
    questions -= omit
    fresh -= omit
    primary = []
    ranked = {}
    group_tiers = {}

    def record(rid, tier, hits):
        # 整片仍沿用原来的排名。片内哪一组值得按书写窗口出图，由同一份命中结果决定。
        if rid not in ranked:
            latest = max((stamps[k] for k in related[rid] | hits), default=0)
            ranked[rid] = (tier, -len(hits), -latest)
        for k in hits or {""}:
            group_tiers.setdefault((rid, k), tier)

    for r in regions:
        rid = r["id"]
        keys = related[rid]
        hits = keys & (selected if only else questions & fresh)
        if hits:
            record(rid, 1, hits)
            primary.append(r)
        if not only:
            changed = (keys & fresh) | {g["id"] for g in erased if pages.box_dist(g["bbox"], r["clip"]) == 0}
            if changed or any(v.get("bbox") and pages.box_dist(v["bbox"], r["clip"]) == 0 for v in verdicts):
                record(rid, 2, changed)
    if not only:
        # 连线只从①②伸出一次，不能让一串旧连线把整页逐片拉进来。
        connected = {r["id"]: set() for r in regions}
        for link in links:
            if link["group"] not in omit and ranked.keys() & set(link["regions"]):
                for rid in link["regions"]:
                    connected[rid].add(link["group"])
        for r in regions:
            rid = r["id"]
            hits = (related[rid] & questions) | connected[rid]
            if hits:
                record(rid, 3, hits)
            elif rid not in ranked and any(pages.box_dist(r["core"], p["core"]) < 6 * h for p in primary):
                if not r["groups"] or set(r["groups"]) - omit:
                    record(rid, 4, set(r["groups"]) - omit)
    tiers = {rid: ranked[rid][0] for rid in sorted(ranked, key=ranked.get)}
    order = {rid: i for i, rid in enumerate(tiers)}
    candidates = sorted(group_tiers, key=lambda rk: (group_tiers[rk], order[rk[0]], -stamps.get(rk[1], 0), rk[1]))
    return tiers, candidates


def select_regions(ranked, boxes, heights, h, limit=4):
    tiles = []
    for r in ranked:
        if r.get("written"):
            if len(tiles) < limit:
                tiles.append(r)
            continue
        for tile in tiles:
            if tile.get("written"):
                continue
            clip = pages.union(tile["clip"], r["clip"])
            keys = tile["keys"] + r["keys"]
            hb = block_height(keys, heights, h)
            scale = local_scale(clip, hb)
            # 以本地目标字高判断能不能合画；不能靠长边上限强行缩小后又合回刚拆开的片。
            if (pages.box_dist(tile["clip"], r["clip"]) <= max(2.5 * h, 160)
                    and span(clip) * min(2., max(.35, 42 / hb)) <= 1400
                    and (span(clip) <= 18 * h or hb * scale >= 36)
                    and covered_area([boxes[k] for k in keys]) > .55 * (clip[2] - clip[0]) * (clip[3] - clip[1])):
                tile.update(clip=clip, keys=keys, scale=scale)
                tile["regions"].append(r["id"])
                break
        else:
            if len(tiles) < limit:
                tiles.append(dict(regions=[r["id"]], keys=r["keys"], clip=r["clip"],
                                  scale=local_scale(r["clip"], block_height(r["keys"], heights, h))))
    return tiles


def window_regions(candidates, regions, strokes_by_group, click):
    result, old = [], set()
    # 落笔窗口按页面单位取过整；同一视图直接交稿时，半个单位的取整误差不该多出一张。
    rounded = [floor(v + .5) for v in click["clip"]] if click else None
    for rid, gid in candidates:
        strokes = strokes_by_group.get(gid)
        last = max(reversed(strokes), key=lambda s: s.get("t0", 0)) if strokes else {}
        tile = window_spec(last.get("vw"))
        region = regions[rid]
        clip = tile["clip"] if tile else region["clip"]
        if click and (contains(click["clip"], clip) or (tile and contains(rounded, clip))):
            if rid not in click["regions"]:
                click["regions"].append(rid)
            continue
        if not tile:
            if rid not in old:
                result.append(region)
                old.add(rid)
            continue
        # 按原窗口两两比，避免并集里的空角把另一片误并进来；后来的一组也可能把前两片连起来。
        def overlaps(b):
            intersection = [max(clip[0], b[0]), max(clip[1], b[1]), min(clip[2], b[2]), min(clip[3], b[3])]
            return area(intersection) > .6 * min(area(b), area(clip))

        matches = [t for t in result if any(overlaps(b) for b in t.get("windows", ()))]
        tile.update(regions=[rid], written=[gid], windows=[clip])
        if matches:
            first = matches[0]
            for other in [*matches[1:], tile]:
                first["clip"] = pages.union(first["clip"], other["clip"])
                first["scale"] = min(first["scale"], other["scale"], 1600 / span(first["clip"]))
                first["regions"].extend(r for r in other["regions"] if r not in first["regions"])
                first["written"].extend(k for k in other["written"] if k not in first["written"])
                first["windows"].extend(other["windows"])
            for other in matches[1:]:
                result.remove(other)
        else:
            result.append(tile)
    for tile in result:
        tile.pop("windows", None)
    return result


def pending_groups(groups, omit, only=False):
    """这次还要回答的组：整页交时是还要回答的红笔（prompt.asking），只交圈中的时是圈中的；整组擦掉的、段落表里不留图的（omit）不算。
    plan 和 W 的「没有局部图的未答红笔」名单（w_reds）都用它。"""
    return [g for g in groups if g["id"] not in omit and g.get("n", 0) > g.get("erased", 0) and
            (g.get("inSel") if only else prompt.asking(g))]


def w_reds(groups, omit):
    """W 的「没有局部图的未答红笔」名单从哪些组里列：还要回答的红笔的组号，单独的红勾、一短道线（lone_mark）不算——消息别处写着它们不用答。
    认完字、交给线程池之前在主线程算；lone_mark 标在拷贝上，不动传进来的组（真的那一次由 server.after_reco 标，判的是同样的组）。"""
    groups = [dict(g) for g in groups]
    red_runs.lone_marks(groups)
    return [g["id"] for g in pending_groups(groups, omit)]


def plan(page, groups, mine, crop, since=None, only=False, verdicts=(), click=None, omit=frozenset(), keep_detail=frozenset()):
    # 旧投递可能缺截图原点，无法把片框准确画回总览；这时沿用原图和原来的放大图。
    if not mine or not all(isinstance(crop.get(k), (int, float)) for k in ("x0", "y0", "scale")) or crop["scale"] <= 0:
        return None
    live = [s for s in pages.ink(page) if s.get("pts") and not s.get("erasedAt")]
    h = inksheet.character_height(live)
    # 整页图没缩小（内容不到 1200 页面单位宽高）就不是大画布：只有一两笔线、记号时估出的字高很小，
    # 光看「字高 × 比例」会把这种小页面也当成要拼接（2026-11-26 整套测试里 other_ai 那一页只有一条线）。
    if crop["scale"] >= 1 or h * crop["scale"] >= 28:
        return None
    boxes, heights = {}, {}
    for k, strokes in mine.items():
        bs = [pages.stroke_box(s) for s in strokes]
        boxes[k] = bounds(bs)
        heights[k] = inksheet.character_height(strokes, bs)
    for i, item in enumerate(pages.ai_shown(page)):
        # 蓝字的引线可以经过大片空白；字所在的排版框才参与聚片。
        op = pages.open_of(item)
        if op:
            box = [op["x"], op["y"], op["x"] + op["w"], op["y"] + op["h"]]
        elif item.get("lay") and not pages.dot_at(item) and item.get("type") != "write":
            box = pages.ai_box({"lay": item["lay"]})
        else:
            box = pages.ai_box(item)
        if box:
            boxes[f"a{i}"] = box
        if item.get("fig") and not pages.dot_at(item) and item.get("type") != "write":
            figure = pages.ai_box({"fig": item["fig"]})
            if figure:
                boxes[f"f{i}"] = figure
    regions, links = partition(mine, boxes, heights, h)
    marks = {g["id"] for g in groups if g.get("red") and g["id"] in mine
             and not any(inksheet.reading_lines(mine[g["id"]]))}
    tiers, candidates = rank_regions(regions, links, groups, marks, h, since, only, verdicts, omit)
    by_region = {r["id"]: r for r in regions}
    # 认字和选组只用还在的笔；取书写窗口看最后一次落笔，后来擦掉它也不改变落笔先后。
    strokes_by_group = mine.copy()
    erased_groups = [g for g in groups if g["id"] in mine and g.get("erased") and g.get("ids")]
    if erased_groups:
        strokes = {s.get("id"): s for s in pages.ink(page)}
        for g in erased_groups:
            strokes_by_group[g["id"]] = [strokes[k] for k in g["ids"]]
    ranked = window_regions(candidates, by_region, strokes_by_group, click)
    tiles = select_regions(ranked, boxes, heights, h, 3 if click else 4)
    for i, tile in enumerate(tiles, 1):
        tile["file"] = f"local-{i}.png"
    if click:
        tiles.insert(0, click)
    scales = {}
    for tile in tiles:
        if "keys" not in tile:
            ids = [k for k in mine if pages.box_dist(boxes[k], tile["clip"]) == 0]
            tile["groups"] = ids
            for k in ids:
                if contains(tile["clip"], boxes[k]):
                    scales[k] = max(scales.get(k, 0), tile["scale"])
            continue
        ids = [k for k in tile.pop("keys") if k in mine]
        # 连线中途穿过别的局部图时，保留真实线段；选块的关联仍只认两端。
        ids += [link["group"] for link in links if touches_box(mine[link["group"]], tile["clip"])]
        tile["groups"] = sorted(ids, key=lambda k: int(k[1:]))
        for k in ids:
            scales[k] = max(scales.get(k, 0), tile["scale"])
    for r in regions:
        del r["keys"], r["core"]
    pending = pending_groups(groups, omit, only)
    sheet = []
    for g in pending:
        gid = g["id"]
        if gid in scales:
            if heights[gid] * scales[gid] < 34:
                sheet.append(gid)
        elif prompt.asking(g):
            sheet.append(gid)
    # 公式和新红笔引用的旧字即使没轮到局部图，也和套索目标一样有资格占补漏字帖。
    for gid in keep_detail:
        if gid in heights and heights[gid] * scales.get(gid, 0) < 34 and gid not in sheet:
            sheet.append(gid)
    overview = [g["id"] for g in pending if prompt.asking(g) and g["id"] not in scales]
    eligible = [g for g in groups if not only or g.get("inSel")]
    live_groups = [g for g in eligible if g["id"] in mine]
    stamps = {g["id"]: g.get("t1") or g.get("t0") or 0 for g in live_groups}
    if since is None:
        latest = max(stamps.values(), default=0)
        fresh = {k for k, t in stamps.items() if t == latest and t > 0}
    else:
        fresh = {k for k, t in stamps.items() if t > since}
    wanted = fresh | {g["id"] for g in live_groups if prompt.asking(g) and g["id"] not in marks}
    wanted.update(link["group"] for link in links)
    by_id = {g["id"]: g for g in live_groups}
    for region in regions:
        keys = [k for k in region["groups"] if k in by_id]
        if keys:
            wanted.add(min(keys, key=lambda k: (by_id[k].get("t0") or 0, int(k[1:]))))
    return dict(height=h, regions=regions, links=links, tiers=tiers, tiles=tiles, sheet=sheet,
                label_scope=[g["id"] for g in eligible if not pages.fully_erased(g)], overview_labels=[k for k in by_id if k in wanted],
                overview_only=overview, overview_marks=[k for k in overview if k in marks])


# ------------------------------------------------------------------------------------------------ W：按写字窗口挑读图
# 黑字那批实验（2026-12-16）里的 W 照原样搬来（用户 12-16 提的，点了「照 W 修」）：plan 算的东西照旧用（字帖、总览上的号、
# tiers、点「AI」那张 window.png 连它的 regions），w_tiles 在这份 plan 上再换一步读图——window.png 以外的局部图整个换成
# 按写字窗口挑出的读图（没有书写窗口的组退回 split_dense 切出的块）；读图都不标号，render 另画一张定位图 locator.png。
# 量出来的好处只属于量过的那一版：规则一条都不改。函数名照实验的 wvariant.py、variants.py，方便对照。
# 规则（照实验 wvariant.py 开头那几条，消息、对号条那几条不在这里）：
# - 窗口：这一页可见的笔按 vw 原样分视图（clip 取整、s 取两位），按第一笔的时刻依次和已有窗口的关键帧比，倍数差 ≤ S_RATIO、
#   并完面积 ≤ 关键帧 GROW 倍才并（不串）。组按多数笔归窗口（平了归最后一笔的）。
# - 每个窗口画的范围 = 窗口外框扩到包住归它的组；倍数 = 窗口里各笔 s 的中位，封顶 MAX_EDGE / 长边，不设下限。
# - 一组算被盖住：归这个窗口，或整组落在窗口画的范围里、按这个窗口的倍数字高 ≥ TARGET_PX 像素。
# - 要盖的组：新写的黑字（先）、还没读法的（调用方给，不限条数）和新写的红笔（后）。
# - 没有 vw 的要盖的组：退回 split_dense 切出的块，盖住的只算块里没 vw 的组。
# - 贪心：每次挑盖住「还没盖到的新写黑字」最多的，平了挑「还没盖到的没读法 + 新写红笔」最多的，再平挑盖得多的、先出的；
#   一组要盖的都盖不到就停。张数 ≤ 这份 plan 跑 split_dense 后 window.png 以外的图的张数。
# - window.png 照留、不算在张数里，也不收走读图。
# - 写字窗口读图的组单只算整组在图里的；被框边切开的组号标在定位图上（定位图的范围扩到整个包住它们）。
# - 定位图：范围 = 各读图的框并起来，再扩到包住被切开的组；这个范围里整组在内的组都标，号按「读图上的组和被切开的组在前、
#   别的在后」占位置，各自按组号。

S_RATIO = 1.25
GROW = 1.5
TARGET_PX = 36
MAX_EDGE = 1600
LOCATOR = "locator.png"
LOCATOR_MAX_EDGE = 2576  # 和图的长边上限一样


def num(gid):
    return int(str(gid)[1:])


def inter(a, b):
    return [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]


def view_key(vw):
    if not window_spec(vw):
        return None
    return tuple(int(round(v)) for v in vw["clip"]), round(vw["s"], 2)


def cluster(views):
    """views：按第一笔时刻排好的视图键。返回 (窗口列表, 视图键 → 窗口号)。和关键帧比，不和越并越大的外框比。"""
    wins, where = [], {}
    for key in views:
        clip, s = list(key[0]), key[1]
        best = None
        for i, w in enumerate(wins):
            ss = w["s_all"] + [s]
            if max(ss) / min(ss) > S_RATIO:
                continue
            if area(pages.union(w["clip"], clip)) > GROW * area(w["seed"]):
                continue
            iou = area(inter(w["seed"], clip)) / area(pages.union(w["seed"], clip))
            if best is None or iou > best[0]:
                best = (iou, i)
        if best:
            w = wins[best[1]]
            w["clip"] = pages.union(w["clip"], clip)
            w["s_all"].append(s)
            where[key] = best[1]
        else:
            wins.append(dict(seed=clip, clip=clip, s_all=[s]))
            where[key] = len(wins) - 1
    return wins, where


def writing_windows(page, mine):
    """可见的笔归成窗口；组按多数笔归窗口。返回 (窗口列表, 每个窗口各笔的 s, 组 → 窗口号)。"""
    live = [s for s in pages.ink(page) if s.get("pts") and not s.get("erasedAt")]
    first = {}
    for s in live:
        key = view_key(s.get("vw"))
        if key is not None:
            first[key] = min(first.get(key, s["t0"]), s["t0"])
    wins, where = cluster(sorted(first, key=lambda k: (first[k], k)))
    s_by = {}
    for s in live:
        key = view_key(s.get("vw"))
        if key is not None:
            s_by.setdefault(where[key], []).append(key[1])
    home = {}
    for k, ss in mine.items():
        tally, last = {}, None
        for s in sorted(ss, key=lambda s: (s.get("t0", 0), str(s.get("id")))):
            key = view_key(s.get("vw"))
            if key is None or key not in where:
                continue
            tally[where[key]] = tally.get(where[key], 0) + 1
            last = where[key]
        if tally:
            top = max(tally.values())
            home[k] = last if tally[last] == top else max(w for w, n in tally.items() if n == top)
    return wins, s_by, home


def _block(keys, boxes, heights, h, pad):
    core = bounds(boxes[k] for k in keys)
    clip = padded(core, pad)
    hb = block_height(keys, heights, h)
    s = local_scale(clip, hb)
    return dict(keys=list(keys), core=core, clip=clip, hb=hb, scale=s, char=hb * s)


def c1_blocks(keys, boxes, heights, h, pad=None):
    """整组归一块：把 keys 分成几块，每块框 = 块里各组外框的并集 + pad，字高 = block_height × local_scale 到 TARGET_PX 为止。
    每次沿横或竖、按组中心的次序找一刀（两边都是整组），取两块里字高较小的那块最大的那刀（并列取两块框重叠最小、
    组数最匀的）；哪一刀都不让较小的那块变大时，把外框最大的一组单拿出来（长线、大图形）。返回块的列表；
    单独一组还不到 TARGET_PX 的块也收下（stuck=True）。"""
    pad = max(.8 * h, 48) if pad is None else pad
    out = []

    def overlap(a, b):
        return area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])

    def rec(ks):
        b = _block(ks, boxes, heights, h, pad)
        if b["char"] >= TARGET_PX or len(ks) == 1:
            b["stuck"] = b["char"] < TARGET_PX
            out.append(b)
            return
        best = None
        for axis in (0, 1):
            order = sorted(ks, key=lambda k: ((boxes[k][axis] + boxes[k][axis + 2]) / 2, num(k)))
            for i in range(1, len(order)):
                left, right = _block(order[:i], boxes, heights, h, pad), _block(order[i:], boxes, heights, h, pad)
                score = (min(left["char"], right["char"]), -overlap(left["clip"], right["clip"]), -abs(2 * i - len(order)),
                         -axis)
                if best is None or score > best[0]:
                    best = (score, order[:i], order[i:])
        if best[0][0] > b["char"] + 1e-9:
            rec(best[1])
            rec(best[2])
            return
        big = max(ks, key=lambda k: (span(boxes[k]), -num(k)))
        rest = [k for k in ks if k != big]
        rec([big])
        rec(rest)

    rec(list(keys))
    return out


def split_dense(p, page, groups, mine):
    """plan 的局部图里字不到 TARGET_PX 的，换成 c1_blocks 切出的块；别的图（窗口图、够大的局部图）不动；局部图按次序重编 local-N。
    就地改 p。W 只在 plan 的深拷贝上用它：定张数上限、给没有 vw 的组出退回的块。"""
    h = p["height"]
    boxes, heights = {}, {}
    for k, ss in mine.items():
        bs = [pages.stroke_box(s) for s in ss]
        boxes[k] = bounds(bs)
        heights[k] = inksheet.character_height(ss, bs)
    tiles = []
    for t in p["tiles"]:
        if t["file"] == "window.png":
            tiles.append(t)
            continue
        keys = [k for k in t["groups"] if k in mine]
        hb = block_height(keys, heights, h)
        if hb * t["scale"] >= TARGET_PX or not keys:
            tiles.append(t)
            continue
        blocks = c1_blocks(keys, boxes, heights, h)
        blocks.sort(key=lambda b: (floor(b["core"][1] / (3 * h)), b["core"][0], b["core"][1]))
        for i, b in enumerate(blocks, 1):
            # 块继承母图在总览上的身份（regions 原样）。cut：从哪张切的、第几块；ink：母图是写字窗口图（整片都画）的，
            # 块框里的笔全画（render 照它），普通片切出来的只画本块的组
            tiles.append(dict(regions=list(t["regions"]), clip=list(b["clip"]), scale=b["scale"],
                              groups=sorted(b["keys"], key=num),
                              cut=dict(of=t["file"], part=i, parts=len(blocks), ink="all" if t.get("written") else "own")))
    k = 0
    for t in tiles:
        if t.get("file") != "window.png":
            k += 1
            t["file"] = f"local-{k}.png"
    p["tiles"] = tiles


def greedy(cands, prio, cap):
    """每次挑按 prio 依次数「还没盖到的」最多的候选（平了挑盖得多的、先出的）；一组要盖的都盖不到就停。
    返回 [(候选号, [这张在每一层新盖到的组])]。"""
    left = [set(x) for x in prio]
    out, used = [], set()
    while len(out) < cap:
        best = None
        for idx, c in enumerate(cands):
            if idx in used:
                continue
            got = [c["cover"] & x for x in left]
            if not any(got):
                continue
            key = tuple(len(x) for x in got) + (len(c["cover"]), -idx)
            if best is None or key > best[0]:
                best = (key, idx, got)
        if best is None:
            break
        used.add(best[1])
        out.append((best[1], best[2]))
        for x in left:
            x -= cands[best[1]]["cover"]
    return out


def w_tiles(p, page, groups, mine, since, omit, unread, reds=None):
    """plan → 换过读图的 plan：留下 window.png，别的局部图换成按写字窗口挑出的读图（和退回的块）。
    since、omit 和交给 plan 的一样；unread：还没读法的组号（调用方按 server.unread_groups 算好，不限条数）。
    reds：还要回答的红笔的组号（w_reds），调用方在交给线程池之前算好：这里现判的话，主线程同时在给组加 lone_mark，
    同一次交稿会时对时错。给了就照挑出来的图重算 overview_only、overview_marks（没有整组画在哪张局部图、窗口图里的，
    其中只是记号的）；不给时两个键照 plan 的（那是按旧局部图算的）。
    挑到读图时交回一份新的 plan（p 的深拷贝，换掉 tiles，最后加 locator = {file, ranges}，ranges 是读图的文件名；
    键的先后和以前原地改出来的一样），render 见到 locator 就不给读图标号、另画定位图，画完补全 clip、scale、groups、
    label_missing。读图的 kind：window（写字窗口）或 block（退回的块）。
    一张也没挑到（没有要盖的组、张数上限是 0、要盖的组既没窗口也没块盖得到）时交回 p 本身、照旧走：带号的局部图、
    没有 locator（和套索、快照一样；12-17 带队定，暂定：实验这条路会出错，没量过）。
    这里不改 p 和它里面的任何东西（2026-12-17 代码整理第二批；以前挑到时原地改 p 再交回它）。"""
    h = p["height"]
    boxes, heights = {}, {}
    for k, ss in mine.items():
        bs = [pages.stroke_box(s) for s in ss]
        boxes[k] = bounds(bs)
        heights[k] = inksheet.character_height(ss, bs)
    # 张数上限和退回的块：同一份 plan 的深拷贝跑 split_dense
    split = copy.deepcopy(p)
    split_dense(split, page, groups, mine)
    blocks = [t for t in split["tiles"] if t["file"] != "window.png"]
    cap = len(blocks)
    # 要盖的组
    unread = set(unread)
    stamps = {g["id"]: max(g.get("t1") or g.get("t0") or 0, g.get("erasedAt") or 0) for g in groups if g["id"] in mine}
    if since is None:
        newest = max(stamps.values(), default=0)
        fresh = {k for k, t in stamps.items() if t == newest and t > 0}
    else:
        fresh = {k for k, t in stamps.items() if t > since}
    fresh -= set(omit)
    red = {g["id"] for g in groups if g.get("red")}
    new_black = fresh - red
    other = unread | (fresh & red)
    targets = new_black | other
    # 窗口候选
    wins, s_by, home = writing_windows(page, mine)
    cands = []
    for i, w in enumerate(wins):
        ks = sorted((k for k, hw in home.items() if hw == i), key=num)
        if not ks:
            continue
        draw = pages.union(w["clip"], bounds(boxes[k] for k in ks))
        scale = min(median(s_by[i]), MAX_EDGE / span(draw))
        cover = set(ks) | {k for k in mine if contains(draw, boxes[k]) and heights[k] * scale >= TARGET_PX}
        cands.append(dict(kind="window", clip=draw, scale=scale, home=ks, cover=cover))
    # 没有 vw 的要盖的组：退回切块
    novw = targets - set(home)
    if novw:
        for t in blocks:
            cover = {k for k in t["groups"] if k in mine and k not in home}
            if cover & novw:
                cands.append(dict(kind="block", tile={k: copy.deepcopy(v) for k, v in t.items() if k != "file"},
                                  clip=t["clip"], scale=t["scale"], home=[], cover=cover))
    picked = [cands[idx] for idx, _ in greedy(cands, [new_black, other], cap)]
    if not picked:
        return p
    out = copy.deepcopy(p)  # window.png 那张 tile 也从拷贝里取，不和 p 共用
    owner = {k: r["id"] for r in out["regions"] for k in r["groups"]}
    tiles = [t for t in out["tiles"] if t["file"] == "window.png"]
    for n, c in enumerate(picked, 1):
        name = f"local-{n}.png"
        if c["kind"] == "window":
            clip = list(c["clip"])
            # 组单只算整组在图里的（被框边切开的组不列；它们的号在定位图上，见 render_locator）
            gids = sorted((k for k in mine if contains(clip, boxes[k])), key=num)
            regs = list(dict.fromkeys(owner[k] for k in sorted(c["cover"], key=num) if k in owner))
            tile = dict(regions=regs, clip=clip, scale=c["scale"], written=list(c["home"]), groups=gids, file=name)
        else:
            tile = dict(c["tile"], file=name)
        tile["kind"] = c["kind"]
        tiles.append(tile)
    own_regions(tiles, out["regions"], mine)
    out["tiles"] = tiles
    if reds is not None:
        # 对不上笔迹的组（不在 mine 里）没有外框，也算没有图；记号照 plan 的 marks 分（只看笔，不看组上会变的键）
        out["overview_only"] = [k for k in reds if k not in boxes or not any(drawn_whole(t, k, boxes[k]) for t in tiles)]
        out["overview_marks"] = [k for k in out["overview_only"] if k in mine and not any(inksheet.reading_lines(mine[k]))]
    out["locator"] = dict(file=LOCATOR, ranges=[t["file"] for t in tiles if t["file"] != "window.png"])
    return out


def draws_all(tile):
    """这张图把框里的笔全画（写字窗口图、window.png、从写字窗口图切出的块），还是只画 tile["groups"] 那几组的笔（False）。
    render 照它画，w_tiles 照它判一组画没画在图里。"""
    return bool(tile.get("written")) or tile["file"] == "window.png" or (tile.get("cut") or {}).get("ink") == "all"


def drawn_whole(tile, gid, box):
    """这一组（外框 box）是不是整组画在这张图里：只看框不够，退回的块不画框里别的组的笔。"""
    return contains(tile["clip"], box) and (draws_all(tile) or gid in tile["groups"])


def own_regions(tiles, regions, mine):
    """退回的块带着母图的全部片（split_dense）。母图是几片合画的、只挑中其中几块时，有的片哪张图上都没画到，
    总览却给它画实线框（render 见到有图认领就画实线）。所以每一块的片照它自己画了什么重定：母图的片里它画到的（没有手写组的片照留），
    加上它的组所在的片。画没画到看笔迹真的进没进框，不看外框（折线的外框碰得到框，笔可能全在外面）。只画了连接两片的线的块，
    一片也不带。哪张图都没画到的片，总览上画虚线框，消息里照虚线框列出。原地改 tiles（w_tiles 自己的拷贝）。"""
    members = {r["id"]: [k for k in r["groups"] if k in mine] for r in regions}
    owner = {k: r for r, ks in members.items() for k in ks}

    def inked(k, clip):  # 点一下的笔只有一个点，touches_box 看不到
        return touches_box(mine[k], clip) or any(len(s["pts"]) == 1 and segment_hits(s["pts"][0], s["pts"][0], clip) for s in mine[k])

    for t in tiles:
        if t.get("kind") == "block":
            shown = {k for k in (owner if draws_all(t) else t["groups"]) if k in owner and inked(k, t["clip"])}
            kept = [r for r in t["regions"] if not members.get(r) or shown & set(members[r])]
            t["regions"] = list(dict.fromkeys(kept + [owner[k] for k in t["groups"] if k in shown]))


def render(plan, directory, crop, page, groups, mine, base_h, bg, verdicts, frames=None, size=None):
    """按拼接方案画总览图 overview.png、各张局部图（W 时还有定位图）到 directory，交回画过的方案：plan 的深拷贝，
    补上 label_missing、各 tile 的 label_missing（窗口图还有 groups）、W 的 locator 那几项（键的先后和以前原地改出来的一样）。
    不改传进来的 plan 和它里面的任何东西（2026-12-17 代码整理第三批；以前原地补），调用方拿交回的换进去（meta["stitch"]）。
    size：主图（crop.jpg）的像素 (宽, 高)，总览图照它的尺寸画；不给时照旧打开 directory/"crop.jpg" 量
    （tools/realpage.py 的工人新旧代码都这样调，还有直接调它的测试）。"""
    plan = copy.deepcopy(plan)
    if size is None:
        with Image.open(directory / "crop.jpg") as src:
            size = src.size
    width, height = size
    sc = crop["scale"]
    clip = [crop["x0"], crop["y0"], crop.get("x1", crop["x0"]+width/sc), crop.get("y1", crop["y0"]+height/sc)]
    views = [(clip, sc, None)]
    every = None
    for tile in plan["tiles"]:
        ids = None
        if not draws_all(tile):
            ids = frozenset(s.get("id") for k in tile["groups"] for s in mine[k])
        elif not tile.get("written") and tile["file"] != "window.png":
            # 写字窗口图切出的块（split_dense）：块框里的笔全画，连擦掉的（照实验，和窗口图一样交给 shared_views 定）
            if every is None:
                every = frozenset(s.get("id") for s in pages.ink(page))
            ids = every
        views.append((tile["clip"], tile["scale"], ids))
    with pages.shared_views(page, base_h, bg, True, views, submission_ink=True) as shared:
        # 下面两个往 plan 里补东西的，改的都是上面那份拷贝
        _render_images(plan, directory, crop, page, groups, base_h, bg, verdicts, frames, views, (width, height), shared)
    if plan.get("locator") and any(t["file"] in plan["locator"]["ranges"] for t in plan["tiles"]):
        render_locator(plan, directory, page, mine, base_h, bg)
    return plan


def render_locator(plan, directory, page, mine, base_h, bg):
    """W 的定位图（实验 wvariant.w_render 加 variants.apply_c2 画定位图那段）：范围 = 各读图的框并起来，再扩到整个包住被读图
    框边切开的组；要标的 = 这个范围里整组在内的组，号按「读图上的组和被切开的组在前，别的在后」占位置，各自按组号。
    画完把 plan["locator"] 记全（file、clip、scale、groups、label_missing、ranges），读图的 label_missing 改成「组单里、
    在 label_scope 里、定位图上没标上的组」（读图本身不标号）。"""
    tiles = [t for t in plan["tiles"] if t["file"] in plan["locator"]["ranges"]]
    scope = set(plan["label_scope"])
    boxes = {k: bounds([pages.stroke_box(s) for s in ss]) for k, ss in mine.items()}
    box = None
    for t in tiles:
        box = list(t["clip"]) if box is None else pages.union(box, t["clip"])
    cut = sorted((k for k in scope if k in boxes and any(pages.box_dist(boxes[k], t["clip"]) == 0 for t in tiles)
                  and not any(contains(t["clip"], boxes[k]) for t in tiles)), key=num)
    for k in cut:
        box = pages.union(box, boxes[k])
    box = list(box)
    first = {k for t in tiles for k in t["groups"]} | set(cut)
    order = sorted((k for k in scope if k in boxes and contains(box, boxes[k])), key=lambda k: (k not in first, num(k)))
    sc = locator.fit_scale(box, LOCATOR_MAX_EDGE)
    info = locator.draw_locator(page, base_h, bg, box, sc, {k: boxes[k] for k in order}, directory / LOCATOR,
                                ranges=[(t["file"], t["clip"]) for t in tiles],
                                ink_ids=frozenset(s.get("id") for k in order for s in mine[k]), blank=True,
                                range_colors=locator.RANGE_COLORS, avoid_ink=True)
    labeled = set(info["labeled"])
    plan["locator"] = dict(file=LOCATOR, clip=box, scale=sc, groups=sorted(order, key=num),
                           label_missing=list(info["missing"]), ranges=[t["file"] for t in tiles])
    for t in tiles:
        t["label_missing"] = [k for k in t["groups"] if k in scope and k not in labeled]


def _render_images(plan, directory, crop, page, groups, base_h, bg, verdicts, frames, views, size, shared):
    selected = {rid for t in plan["tiles"] for rid in t["regions"]}
    scope, wanted = set(plan["label_scope"]), set(plan["overview_labels"])
    frames = frames or {}
    labels = [g for g in groups if g["id"] in wanted and g["id"] not in frames]
    marks = [v for v in verdicts if v.get("bbox")]
    path = directory / "overview.png"
    clip, scale, _ = views[0]
    failed = pages.render_page(page, str(path), base_h, bg, [] if frames else labels + marks, scale, clip,
                               blank=True, pixel_size=size, prepared=shared[0])
    shown = wanted.difference(failed)
    plan["label_missing"] = [k for k in plan["label_scope"] if k not in shown]
    with Image.open(path) as src:
        overview = src.convert("RGB")
    draw = ImageDraw.Draw(overview)
    gray = (133, 133, 133)
    font = inksheet._font(14)
    for r in plan["regions"]:
        coords = [round((v - crop["x0" if i % 2 == 0 else "y0"]) * crop["scale"]) for i, v in enumerate(r["clip"])]
        w, h = overview.size
        if coords[2] < 0 or coords[3] < 0 or coords[0] >= w or coords[1] >= h:
            continue
        x, y, xx, yy = [max(0, min(v, (w if i % 2 == 0 else h) - 1)) for i, v in enumerate(coords)]
        if r["id"] in selected:
            draw.rectangle((x, y, xx, yy), outline=gray)
        else:
            for start in range(x, xx + 1, 9):
                for at in (y, yy):
                    draw.line((start, at, min(xx, start + 4), at), fill=gray)
            for start in range(y, yy + 1, 9):
                for at in (x, xx):
                    draw.line((at, start, at, min(yy, start + 4)), fill=gray)
        lx = max(0, min(x + 2, w - font.getlength(r["id"]) - 2))
        draw.text((lx, max(0, min(y + 1, h - 17))), r["id"], fill=gray, font=font, stroke_width=1, stroke_fill="white")
    if frames:
        failed = pages.paint_submission_labels(overview, page, labels + list(frames.values()) + marks, crop)
        plan["label_missing"] = [k for k in plan["label_scope"] if k not in frames and (k not in wanted or k in failed)]
    overview.save(directory / "overview.png")
    # W 的读图（plan["locator"] 的 ranges）都不标号：号在定位图上（render_locator）。window.png 照旧标号。
    bare = set((plan.get("locator") or {}).get("ranges") or ())
    for i, tile in enumerate(plan["tiles"], 1):
        clip, scale, ink_ids = views[i]
        if ink_ids is None:
            # render_window 交回新的 tile（不改传进去的），换进 plan 里原来那个位置
            plan["tiles"][i - 1] = render_window(tile, directory, page, groups, base_h, bg, verdicts, True, scope,
                                                 shared[i], labeled=tile["file"] not in bare)
            continue
        labels = [g for g in groups if g["id"] in scope and g["id"] in tile["groups"]]
        labels += [v for v in verdicts if v.get("bbox") and pages.box_dist(v["bbox"], clip) == 0]
        if tile["file"] in bare:
            labels = ()
        tile["label_missing"] = pages.render_page(page, str(directory / tile["file"]), base_h, bg, labels,
                          scale, clip, blank=True, zoom=True, ink_ids=ink_ids, prepared=shared[i])


def render_window(tile, directory, page, groups, base_h, bg, verdicts, blank, scope=None, prepared=None, aside=(),
                  labeled=True):
    """画一张窗口图（tile 的 clip、scale、file）到 directory，交回一份新的 tile：tile 的浅拷贝，没有 groups 时补上、
    再写 label_missing（键的先后和以前原地改出来的一样）。不改传进来的 tile（2026-12-17 代码整理第三批；以前原地补这两个键），
    调用方拿交回的换进去（拼接里是 plan["tiles"] 那一格，单页交是 meta["window"]，整本检测是 info["window"]）。
    aside：贴着印刷字的组（按主图判的，server.save_submission），这张图上也不标、算没标上。
    labeled=False：W 的写字窗口读图，一个号也不标（号在定位图上）；组单照旧记。"""
    tile = dict(tile)  # 浅拷贝够：下面只往顶层加键，clip、groups 这些列表不动
    clip, sc = tile["clip"], tile["scale"]
    labels = [g for g in groups if (scope is None or g["id"] in scope) and pages.box_dist(g["bbox"], clip) == 0]
    labels += [v for v in verdicts if v.get("bbox") and pages.box_dist(v["bbox"], clip) == 0]
    # 记下这张图要标哪些 g 组（像放大图的清单），对号条按它算哪张图上标上了；拼接时 plan 已经记了，不改
    tile.setdefault("groups", [g["id"] for g in labels if str(g.get("id", "")).startswith("g")])
    # 窗口中邻组的笔也要画，纸边外留白；对齐原点，不能拉伸裁到半页的窗口。
    size = tuple(max(1, min(1600, ceil((clip[i+2] - clip[i]) * sc))) for i in (0, 1))
    tile["label_missing"] = pages.render_page(page, str(directory / tile["file"]), base_h, bg, labels if labeled else (),
                                             sc, clip, blank=blank, zoom=True, pixel_size=size, prepared=prepared,
                                             aside=aside)
    return tile
