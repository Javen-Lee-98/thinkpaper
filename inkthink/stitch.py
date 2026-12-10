"""空白本子的投递分片。几何编号只看纸面，选哪些图才用这次交给谁、要答哪些组。"""
from math import ceil, floor, hypot, isfinite, sqrt
from statistics import median

from PIL import Image, ImageDraw

import inksheet
import pages
import prompt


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
    pending = [g for g in groups if g["id"] not in omit and g.get("n", 0) > g.get("erased", 0) and
               (g.get("inSel") if only else prompt.asking(g))]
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


def render(plan, directory, crop, page, groups, mine, base_h, bg, verdicts, frames=None):
    with Image.open(directory / "crop.jpg") as src:
        width, height = src.size
    sc = crop["scale"]
    clip = [crop["x0"], crop["y0"], crop.get("x1", crop["x0"]+width/sc), crop.get("y1", crop["y0"]+height/sc)]
    views = [(clip, sc, None)]
    for tile in plan["tiles"]:
        ids = None
        if not tile.get("written") and tile["file"] != "window.png":
            ids = frozenset(s.get("id") for k in tile["groups"] for s in mine[k])
        views.append((tile["clip"], tile["scale"], ids))
    with pages.shared_views(page, base_h, bg, True, views, submission_ink=True) as shared:
        _render_images(plan, directory, crop, page, groups, base_h, bg, verdicts, frames, views, (width, height), shared)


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
    for i, tile in enumerate(plan["tiles"], 1):
        clip, scale, ink_ids = views[i]
        if ink_ids is None:
            render_window(tile, directory, page, groups, base_h, bg, verdicts, True, scope, shared[i])
            continue
        labels = [g for g in groups if g["id"] in scope and g["id"] in tile["groups"]]
        labels += [v for v in verdicts if v.get("bbox") and pages.box_dist(v["bbox"], clip) == 0]
        tile["label_missing"] = pages.render_page(page, str(directory / tile["file"]), base_h, bg, labels,
                          scale, clip, blank=True, zoom=True, ink_ids=ink_ids, prepared=shared[i])


def render_window(tile, directory, page, groups, base_h, bg, verdicts, blank, scope=None, prepared=None, aside=()):
    # aside：贴着印刷字的组（按主图判的，server.save_submission），这张图上也不标、算没标上。
    clip, sc = tile["clip"], tile["scale"]
    labels = [g for g in groups if (scope is None or g["id"] in scope) and pages.box_dist(g["bbox"], clip) == 0]
    labels += [v for v in verdicts if v.get("bbox") and pages.box_dist(v["bbox"], clip) == 0]
    # 记下这张图要标哪些 g 组（像放大图的清单），对号条按它算哪张图上标上了；拼接时 plan 已经记了，不改
    tile.setdefault("groups", [g["id"] for g in labels if str(g.get("id", "")).startswith("g")])
    # 窗口中邻组的笔也要画，纸边外留白；对齐原点，不能拉伸裁到半页的窗口。
    size = tuple(max(1, min(1600, ceil((clip[i+2] - clip[i]) * sc))) for i in (0, 1))
    tile["label_missing"] = pages.render_page(page, str(directory / tile["file"]), base_h, bg, labels,
                                             sc, clip, blank=blank, zoom=True, pixel_size=size, prepared=prepared,
                                             aside=aside)
