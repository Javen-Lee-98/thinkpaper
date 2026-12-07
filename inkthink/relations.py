"""按纸面坐标为书写过程找空间关系。只用投递时仍看得见的笔迹。"""
from math import hypot
from operator import itemgetter
from re import fullmatch
from statistics import median

import inksheet
import pages
import structure


def _overlap(a, b, axis):
    span = min(a[axis + 2] - a[axis], b[axis + 2] - b[axis])
    shared = min(a[axis + 2], b[axis + 2]) - max(a[axis], b[axis])
    return max(0, shared) / span if span > 0 else 0


def _direction(a, b):
    # 先看哪两条边相邻；宽图右下方的字即使离图心很远，也可能就在底边下面。
    dx = max(0, a[0] - b[2]) - max(0, b[0] - a[2])
    dy = max(0, a[1] - b[3]) - max(0, b[1] - a[3])
    if dx == dy == 0:
        if _overlap(a, b, 0) and (a[1] == b[3] or a[3] == b[1]):
            return "下方" if a[1] == b[3] else "上方"
        if _overlap(a, b, 1) and (a[0] == b[2] or a[2] == b[0]):
            return "右侧" if a[0] == b[2] else "左侧"
        if _overlap(a, b, 0) == 1 and _overlap(a, b, 1) == 1:
            return ""
        dx, dy = a[0] + a[2] - b[0] - b[2], a[1] + a[3] - b[1] - b[3]
    if abs(dx) == abs(dy):
        return ""
    if abs(dx) > abs(dy):
        return "右侧" if dx > 0 else "左侧"
    return "下方" if dy > 0 else "上方"


def _loop(strokes):
    if len(strokes) > 4:
        return None
    points = []
    length = gaps = 0
    for stroke in strokes:
        path = [(p[0], p[1]) for p in stroke["pts"]]
        if points:
            gaps += hypot(path[0][0] - points[-1][0], path[0][1] - points[-1][1])
        length += sum(hypot(x - u, y - v) for (x, y), (u, v) in zip(path, path[1:]))
        points.extend(path)
    gaps += hypot(points[0][0] - points[-1][0], points[0][1] - points[-1][1])
    # 分笔画框时也要量抬笔处的断口，否则几段不相连的字会凭空连成圈。
    if length and gaps <= .25 * length:
        return points
    return None


def _coverage(polygon, box):
    # 按字框的四条边依次裁圈，再用多边形面积。椭圆、三角圈的外框角上往往是空白。
    area = (box[2] - box[0]) * (box[3] - box[1])
    if area <= 0:
        return 0
    for side, edge in enumerate(box):
        axis = side % 2
        sign = 1 if side < 2 else -1
        clipped = []
        prev = polygon[-1]
        for p in polygon:
            a, b = sign * (prev[axis] - edge), sign * (p[axis] - edge)
            if (a < 0) != (b < 0):
                t = a / (a - b)
                clipped.append((prev[0] + t * (p[0] - prev[0]), prev[1] + t * (p[1] - prev[1])))
            if b >= 0:
                clipped.append(p)
            prev = p
        if len(clipped) < 3:
            return 0
        polygon = clipped
    return abs(sum(p[0] * q[1] - p[1] * q[0] for p, q in zip(polygon, polygon[1:] + polygon[:1]))) / (2 * area)


def _circle_words(loop, targets):
    inside, edge = [], []
    for name, box in targets:
        fraction = _coverage(loop, box)
        if fraction >= .7:
            inside.append(name)
        elif fraction >= .3:
            edge.append(name)
    if not inside:
        return ""
    words = "圈住 " + "、".join(inside)
    if edge:
        words += "（边缘擦到 " + "、".join(edge) + "）"
    if len(words) <= 25:
        return words
    short = "圈住 " + inside[0] + (" 等" if len(inside) > 1 else "")
    if edge:
        first_edge = edge[0] + (" 等" if len(edge) > 1 else "")
        short += f"（边缘擦到 {first_edge}）"
    return short


def _crossed(bar, strokes):
    # 看字的采样点是否真的压在线身上。倾斜或弯曲的横笔，其外框中有大片没着墨的地方。
    segments = []
    pts = bar["pts"]
    for a, b in zip(pts, pts[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        if dx or dy:
            segments.append((a[0], a[1], dx, dy, dx * dx + dy * dy))
    hits = count = 0
    for stroke in strokes:
        radius2 = ((bar.get("w", 2.1) + stroke.get("w", 2.1)) / 2) ** 2
        for x, y, *_ in stroke["pts"]:
            count += 1
            for u, v, dx, dy, span2 in segments:
                t = min(1, max(0, ((x - u) * dx + (y - v) * dy) / span2))
                if (x - u - t * dx) ** 2 + (y - v - t * dy) ** 2 <= radius2:
                    hits += 1
                    break
    return count and hits >= .3 * count


UNDER_GAP = .6   # 划在字下面：线的上沿离那一块的下沿不超过这么多个字高……
UNDER_IN = .5    # ……波浪线会往上碰到字的下沿：最多叠这么多个字高
UNDER_MID = .2   # ……但线的中线最多比字的下沿高这么多个字高（再高是从字中间划过去）。他的大字下面的波浪线，字脚会从线里探出 0.1 个字高
SIDE_NEAR = 2    # 竖线、括号贴着几行：最近的那一行离它不超过这么多个字高……
SIDE_FAR = 8     # ……别的行（右边没写满的短行）最远这么多个字高
TALL = 2.2       # 竖着的一笔：高过这么多个字高、宽不到高的一半
REST_MAX = 4     # 「这一行还有……」最多列这么多块，更多只说个数（AI 看得到图）
LONG = 4         # 长线：宽过这么多个字高
ABOVE_GAP = 3    # 长线离上方那片手写不超过这么多个字高……
ABOVE_WIDE = .2  # ……或不超过线宽的这么多（线越长，管的范围越大）
ABOVE_STEP = 1.5 # 那一片往上数：上下相隔不到这么多个字高的算连着


def _wavy(s, box, h):
    """一笔画成的横向波浪线：够宽（64 以上，和 inksheet 判长线用的同一个数；并且过三个字高，短横可能是「一」）、够扁，
    一路往一边走不回头，走过的路也不比宽度长多少（一笔连写的词会来回绕）。"""
    w = box[2] - box[0]
    pts = s["pts"]
    if w < max(64, 3 * h) or w < 4 * (box[3] - box[1]) or abs(pts[-1][0] - pts[0][0]) < .8 * w:
        return False
    back = sum(abs(b[0] - a[0]) for a, b in zip(pts, pts[1:]))
    travel = sum(hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
    return back <= 1.15 * w and travel <= 1.8 * w


def _flat(ss, box, h):
    """这一组是一道横线：一笔的直线、波浪线，或断成两笔的下划线。箭头不算。"""
    w = box[2] - box[0]
    if w < 2 * h or w < 3 * (box[3] - box[1]):
        return False
    if len(ss) == 1 and _wavy(ss[0], box, h):
        return True
    if not inksheet.mark_only(ss):
        return False
    return not (len(ss) == 2 and (inksheet._arrow_head(ss[0], ss[1]) or inksheet._arrow_head(ss[1], ss[0])))


def _struck(layout, ss, box, h, allowed):
    """这道线划在哪几块字的上面（删除线）：线身真的压着那一块的墨迹。"""
    if len(ss) != 1 or box[2] - box[0] < 2 * h:
        return []
    return [r["ref"] for r in layout["rows"] if r["gid"] in allowed and pages.box_dist(box, r["box"]) == 0
            and _crossed(ss[0], r["strokes"])]


def _above_line(row, box, h):
    """这一块在线的左右范围里的那一段（不算括号、竖线这种竖得很长的一笔）的上下沿；那一段没有笔就 None。
    只量线上方的那一段：字写到右边常常往下斜，整块的外框下沿是右边那几个字的，线划在左边几个字下面时会对不上；
    带大括号的一组外框一直伸到括号底，会把括号底下的线认到它头上。"""
    ys = [b for b in (pages.stroke_box(s) for s in row["strokes"])
          if b[3] - b[1] <= structure.TALL * row["h"] and box[0] - .25 * h <= (b[0] + b[2]) / 2 <= box[2] + .25 * h]
    return (min(b[1] for b in ys), max(b[3] for b in ys)) if ys else None


def _under(layout, box, h, allowed):
    """这道横线画在哪一行的下面：(行的下标, 被它盖住的那几块的下标)。块在线上方的那一段：下沿挨着线（线的上沿最多往上叠
    UNDER_IN 个字高，线的中线不高过那一段的下沿多少——再高就是从字中间划过去，不是划在下面），左右范围和线重叠过半
    （按窄的那个算）。上面有两行都够得着时取最近的一行。"""
    rows, mid, best = layout["rows"], (box[1] + box[3]) / 2, None
    for n, line in enumerate(layout["lines"]):
        hits, low = [], None
        for i in line["rows"]:
            span = _above_line(rows[i], box, h) if rows[i]["gid"] in allowed and _overlap(box, rows[i]["core"], 0) >= .5 else None
            if span and span[0] + span[1] < 2 * mid and mid >= span[1] - UNDER_MID * h and -UNDER_IN * h <= box[1] - span[1] <= UNDER_GAP * h:
                hits.append(i)
                low = span[1] if low is None else max(low, span[1])
        if hits and (best is None or box[1] - low < best[0]):
            best = (box[1] - low, n, hits)
    return best[1:] if best else None


def _block_words(layout, n):
    line = layout["lines"][n]
    count = len(layout["blocks"][line["block"]]["lines"])
    if count < 2:
        return ""
    return f"；这一行和上下共 {count} 行左边对齐、挨着，它是第 {line['no']} 行：{structure.block_text(layout, line['block'])}"


def _line_words(layout, ss, box, h, allowed, loose=True):
    """一道横线指着哪：划在哪几块上面，或画在哪一行哪几块的下面、那一行还有什么、它在哪一段里。说的都是位置，
    它指的是那几个字、那一行还是整段，由 AI 按内容定（2026-11-29 用户定，见 docs/PRODUCT.md 第 2 节同日那一条）。"""
    struck = _struck(layout, ss, box, h, allowed)
    if struck:
        return "划在 " + "、".join(struck) + " 上面"
    found = _under(layout, box, h, allowed)
    if not found:
        return _above_words(layout, box, h, allowed) if loose else ""
    n, hits = found
    rows = layout["rows"]
    words = "画在 " + "、".join(rows[i]["ref"] for i in hits) + " 下方"
    rest = [rows[i]["ref"] for i in layout["lines"][n]["rows"] if i not in hits]
    if len(rest) > REST_MAX:
        words += f"（这一行还有 {len(rest)} 块）"
    elif rest:
        words += "（这一行还有 " + "、".join(rest) + "）"
    elif len(hits) > 1:
        words += "（整行）"
    return words + _block_words(layout, n)


def _above_words(layout, box, h, allowed):
    """一道长线没有贴着哪一行：它上方、左右范围里最近的那一片手写（常见的画法：在一片内容下面拉一道长线，线尾写问题）。
    只说这一片在哪、有几组、最下面一行是什么；线指的是不是这一片，由 AI 看图定。"""
    w = box[2] - box[0]
    if w < LONG * h:
        return ""
    rows = sorted((r for r in layout["rows"] if r["gid"] in allowed and box[0] <= (r["box"][0] + r["box"][2]) / 2 <= box[2]
                   and r["box"][3] <= (box[1] + box[3]) / 2), key=lambda r: -r["box"][3])
    if not rows or box[1] - rows[0]["box"][3] > max(ABOVE_GAP * h, ABOVE_WIDE * w):
        return ""
    area, top = [rows[0]], rows[0]["box"][1]
    for r in rows[1:]:
        if r["box"][3] < top - ABOVE_STEP * max(h, r["h"]):
            break
        area.append(r)
        top = min(top, r["box"][1])
    count = len({r["gid"] for r in area})
    last = structure.line_text(layout, rows[0]["line"])
    if count == 1:
        return f"没贴着哪一行；它上方最近的手写是 {last}"
    x0, x1 = min(r["box"][0] for r in area), max(r["box"][2] for r in area)
    y1 = max(r["box"][3] for r in area)
    return f"没贴着哪一行；它上方、左右范围里最近的手写是 x {x0:.0f}–{x1:.0f}、y {top:.0f}–{y1:.0f} 这一片（{count} 组，最下面一行 {last}）"


def _side_words(layout, box, h, allowed):
    """竖着的一笔（竖线、括号）贴着哪几行：这些行的中线落在它的上下范围里、都在它的同一侧、中间没有隔着别的字。"""
    rows, best = layout["rows"], None
    for side in ("右侧", "左侧"):  # 这一笔在那几行的哪一侧
        near = []
        for n, line in enumerate(layout["lines"]):
            b = line["box"]
            if not box[1] - .3 * h <= (b[1] + b[3]) / 2 <= box[3] + .3 * h or not any(rows[i]["gid"] in allowed for i in line["rows"]):
                continue
            gap = box[0] - b[2] if side == "右侧" else b[0] - box[2]
            if -.5 * h <= gap <= SIDE_FAR * h:
                near.append((gap, n))
        hits = []
        for gap, n in sorted(near):  # 同一高度上有两行（两栏）时只要挨着它的那一行
            b = layout["lines"][n]["box"]
            if not any(min(b[3], layout["lines"][k]["box"][3]) > max(b[1], layout["lines"][k]["box"][1]) for _, k in hits):
                hits.append((gap, n))
        if len(hits) >= 2 and hits[0][0] <= SIDE_NEAR * h and (best is None or len(hits) > len(best[1])):
            best = (side, sorted(n for _, n in hits))
    if not best:
        return ""
    side, ids = best
    listed = [structure.line_text(layout, n) for n in ids]
    if len(listed) > structure.LIST_MAX:
        listed = [listed[0], "……", listed[-1]]
    block = {layout["lines"][n]["block"] for n in ids}
    whole = len(block) == 1 and len(layout["blocks"][block.pop()]["lines"]) == len(ids)
    return f"竖着画在 {len(ids)} 行{side}：{' / '.join(listed)}" + ("（整段）" if whole else "")


def _facing(box, target):
    side = _direction(box, target)
    axis = 0 if side in ("下方", "上方") else 1
    # 两框的内部相交时，说不清字在哪条边外；已有的骑在批注上由 note_on 表示。
    if not side or (_overlap(box, target, 0) and _overlap(box, target, 1)) or _overlap(box, target, axis) < .5:
        return ""
    return ("正" if axis == 0 else "") + side


def _red_words(box, near, h):
    dist, name, target = near[0]
    side = _facing(box, target)
    if not side:
        return ""
    if len(near) > 1 and near[1][0] - dist < .75 * h:
        distance, other, box2 = near[1]
        if distance > h or not _facing(box, box2):
            return ""
        return f"位于 {name} 与 {other} 之间" if other != name else "靠近两处（看图确认）"
    if fullmatch(r"g\d+", name):
        name = f" {name} "
    elif name.startswith("Claude"):
        name = " " + name
    return f"在{name}{side}"


def _writing_words(g, prev, box, near, groups, boxes, h):
    if not near:
        return ""
    dist, name, target = near[0]
    if dist > 1.5 * h:
        return ""
    # 最近的两组差不多远：说不准挨着谁。原来写「靠近 gA、gB 之间（看图确认）」，在一页真实的纸上 58 句里占了 23 句，
    # 写得密的地方几乎每组一句，是噪音（2026-11-26 看过以后改）。现在：是回头补写的只说「回头补写」，不是的什么都不写。
    ambiguous = len(near) > 1 and near[1][0] <= 1.5 * h and near[1][0] - dist < .4 * h
    # 回头补在旧字旁时，刚写完的另一组也可能靠得近，但它不满足补写的时间条件。
    older = []
    for distance, gid, other in near:
        if distance > 1.5 * h:
            break
        old = groups[gid]
        if g.get("red") or g["t0"] - (old.get("tw") or old["t1"]) >= 30000:
            older.append((distance, gid, other))
            if len(older) == 2:
                break
    if older:
        distance, gid, other = older[0]
        if len(older) > 1 and older[1][0] - distance < .4 * h:
            return "回头补写"
        side = _direction(box, other)
        return f"回头补写，写在 {gid} {side}" if side else "回头补写"
    if ambiguous or name == prev or bool(groups[name].get("red")) != bool(g.get("red")):
        return ""
    gap = box[0] - target[2]
    if 0 <= gap <= h and abs(box[1] + box[3] - target[1] - target[3]) <= .7 * h:
        if any(target[2] < (b[0] + b[2]) / 2 < box[0] and _overlap(box, b, 1) > 0 for b in boxes.values()):
            return ""
        return f"接在 {name} 右侧，同一行"
    if 0 <= box[1] - target[3] <= 1.2 * h and (_overlap(box, target, 0) >= .4 or abs(box[0] - target[0]) <= 1.5 * h):
        return f"接在 {name} 下方"
    return ""


def blue_targets(page):
    targets = []
    figures = [(it, pages.ai_box(it)) for it in pages.ai_shown(page)
               if it.get("type") in ("figure", "sketch", "formula")]
    with pages.FITZ_LOCK:
        notes = [(it, pages.note_text_box(it)) for it in pages.paper_notes(page)]
    for item, box in figures + notes:
        if not box:
            continue
        name = {"figure": "图", "sketch": "示意图", "formula": "公式"}.get(item["type"], "蓝字批注")
        # 纸上常用的是无意义的内部 id；只引用可读编号，不凭列表顺序发明 a1、a2。
        label = item.get("id")
        if isinstance(label, str) and fullmatch(r"a\d+", label):
            name = f"{name}（{label}）"
        else:
            name = "Claude 的蓝字批注" if name == "蓝字批注" else "Claude 的图"
        targets.append((name, box))
    return targets


def _prepare(groups, strokes):
    """describe 和 page_layout 共用的这一步：认出记号、估各组那一带的字高，按位置排出版面。这一页没有字（全是记号）时返回 None。"""
    ordered = sorted(groups, key=lambda g: g["t0"])
    by_id = {g["id"]: g for g in ordered}
    boxes, heights, loops, bars, marks = {}, {}, {}, {}, set()
    for gid in by_id:
        ss = strokes.get(gid)
        if not ss:
            continue
        bounds = [pages.stroke_box(s) for s in ss]
        box = bounds[0]
        for b in bounds[1:]:
            box = pages.union(box, b)
        raw_loop = _loop(ss)
        # 字母 o 也闭合；只有和已有笔迹相交的圈才先从估字高的样本里拿掉。
        if raw_loop:
            loops[gid] = raw_loop
        if len(ss) == 1 and box[2] - box[0] >= 3 * (box[3] - box[1]) and pages._straight(ss[0]):
            bars[gid] = ss[0]
        if inksheet.mark_only(ss):
            marks.add(gid)
        surrounds_ink = raw_loop and any(pages.box_dist(box, b) == 0 for b in boxes.values())
        if gid not in marks and not surrounds_ink and gid not in bars:
            heights[gid] = inksheet.character_height(ss, bounds)
        boxes[gid] = box
    if not heights:
        return None
    page_h = median(heights.values())
    scales = {}
    for gid, box in boxes.items():
        radius = 6 * heights.get(gid, page_h)
        nearby = [height for k, height in heights.items() if pages.box_dist(box, boxes[k]) <= radius]
        h = scales[gid] = median(nearby) if len(nearby) >= 3 else page_h
        if gid in loops and min(box[2] - box[0], box[3] - box[1]) < 1.2 * h:
            del loops[gid]
        if gid in bars and box[3] - box[1] > .6 * h:
            del bars[gid]
    sure = set(marks) | set(loops)  # 形状上确定不是字的：点、长线、箭头、圈。短横（bars）可能是「一」，只说位置，不算
    marks.update(loops)
    marks.update(bars)
    # 横线（含波浪线、断成两笔的下划线）和竖着的一笔（竖线、括号）：不是字，不进版面；它们指着哪，按版面的行和段说。
    lines = {k for k, b in boxes.items() if k not in loops and _flat(strokes[k], b, scales[k])}
    flat = set(bars) | lines
    tall = {k for k, b in boxes.items() if k not in loops and k not in flat and len(strokes[k]) == 1
            and b[3] - b[1] >= TALL * scales[k] and b[2] - b[0] <= .5 * (b[3] - b[1])}
    marks.update(flat)
    layout = structure.build(ordered, strokes, skip=marks | tall, scale=scales)
    return dict(ordered=ordered, by_id=by_id, boxes=boxes, scales=scales, loops=loops, marks=marks, flat=flat,
                tall=tall, lines=lines, sure=sure, layout=layout)


def page_layout(groups, strokes):
    """这一页的版面（structure.build：块 → 行 → 段），和书写过程里说记号位置用的是同一份：划线、圈、箭头、
    贴着几行的竖线和括号不进版面，字高按附近几组取中位数。连起来认、已读段落表合行、一句红笔「答了一块就算答过」
    都按它的「行」认（2026-12-02 版面第二步，见 docs/PRODUCT.md 第 2 节「组只当地址」）。
    groups 要有 id、red（没有 t0 的当 0）；strokes 是 {组号: 没擦掉的笔}。这一页没有字时 rows、lines、blocks 都是空的。"""
    prep = _prepare([g if "t0" in g else dict(g, t0=0) for g in groups], strokes)
    return prep["layout"] if prep else {"rows": [], "lines": [], "blocks": []}


def describe(groups, strokes, blue=(), found=None, printed=False):
    """返回 {组号: 一句话}。strokes 是对过编号、去掉已擦笔画的原迹。
    found 给一个字典时，往里记 bare：只是记号、没有字的组（划线、波浪线、圈、箭头、贴着几行的竖线和括号）。
    printed：这一页有印刷的底（文档页、推送的页）。这种页上一道长线多半划的是印刷的字，不去猜它上方隔着一段空的手写。"""
    prep = _prepare(groups, strokes)
    if prep is None:
        return {}
    ordered, by_id, boxes, scales, loops = prep["ordered"], prep["by_id"], prep["boxes"], prep["scales"], prep["loops"]
    marks, flat, tall, layout = prep["marks"], prep["flat"], prep["tall"], prep["layout"]
    text = [(k, b) for k, b in boxes.items() if k not in marks]
    black = [(k, b) for k, b in text if not by_id[k].get("red")]
    result, bare = {}, prep["sure"] | prep["lines"]
    for i, g in enumerate(ordered):
        gid = g["id"]
        if gid not in boxes or g.get("note_on"):
            continue
        box, h = boxes[gid], scales[gid]
        earlier = [(pages.box_dist(box, b), k, b) for k, b in text if by_id[k]["t0"] < g["t0"]]
        before = {k for _, k, _ in earlier}
        side = _side_words(layout, box, h, before) if gid in tall else ""
        if side:
            bare.add(gid)
            words = side
        elif gid in marks:
            if gid in loops:
                words = _circle_words(loops[gid], [(r["ref"], r["box"]) for r in layout["rows"]
                                                   if r["gid"] in before and pages.box_dist(box, r["box"]) == 0])
            elif gid in flat:
                words = _line_words(layout, strokes[gid], box, h, before, not printed)
            else:
                continue
        elif g.get("red"):
            near = sorted(((pages.box_dist(box, b), name, b) for name, b in [*black, *blue]), key=itemgetter(0))
            if near and near[0][0] <= h:
                words = _red_words(box, near, h)
            else:
                words = _writing_words(g, None, box, sorted(earlier, key=itemgetter(0)), by_id, boxes, h)
        else:
            prev = ordered[i - 1]["id"] if i else None
            words = _writing_words(g, prev, box, sorted(earlier, key=itemgetter(0)), by_id, boxes, h)
        if words:
            result[gid] = words
    if found is not None:
        found["bare"] = bare
    return result
