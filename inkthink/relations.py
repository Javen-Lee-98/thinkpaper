"""按纸面坐标为书写过程找空间关系。只用投递时仍看得见的笔迹。"""
from math import hypot
from operator import itemgetter
from re import fullmatch
from statistics import median

import inksheet
import pages
import structure
from relations_en import EN

# -- 给 AI 的位置说法（2026-12-14，F2：英文消息里漏的中文位置说法）。describe 拼的每段话都是这里有名字的常量（中文原值），
# 经 _t(名字, lang) 取；英文在 relations_en.EN，键是常量名、占位符一样。lang 是 "zh"（缺省）时出的字和以前逐字节一样。
# 方位、左右、括号的形状在代码里按中文原值认（_direction、_facing、brackets() 给的字典），只在拼进句子时经 R_SIDES、R_LR、R_SHAPE 换。
R_LIST_SEP = "、"
R_SEMI = "；"
R_ETC = " 等"
R_SIDES = {"右侧": "右侧", "左侧": "左侧", "上方": "上方", "下方": "下方", "正上方": "正上方", "正下方": "正下方"}
R_LR = {"左": "左", "右": "右"}
R_SHAPE = {"括号": "括号", "竖线": "竖线"}
R_CIRCLE = "圈住 {items}"
R_CIRCLE_EDGE = "（边缘擦到 {items}）"
R_BLOCK = "；这一行和上下共 {count} 行左边对齐、挨着，它是第 {no} 行：{text}"
R_STRUCK = "划在 {items} 上面"
R_UNDER = "画在 {items} 下方"
R_REST_COUNT = "（这一行还有 {n} 块）"
R_REST = "（这一行还有 {items}）"
R_WHOLE_LINE = "（整行）"
R_ABOVE_ONE = "没贴着哪一行；它上方最近的手写是 {last}"
R_ABOVE_AREA = "没贴着哪一行；它上方、左右范围里最近的手写是 x {x0:.0f}–{x1:.0f}、y {top:.0f}–{y1:.0f} 这一片（{count} 组，最下面一行 {last}）"
R_SIDE = "竖着画在 {n} 行{side}：{listed}"
R_WHOLE_BLOCK = "（整段）"
R_FACING = "；{other}边对着 {ref}"
R_BR_ENCLOSE = "{open}边括住 {n} 行：{listed}{tail}"
R_BR_BESIDE = "{open}边挨着 {n} 行：{listed}{tail}"
R_BR_CHAIN = "{groups} 里的 {k} 笔接成一道{shape}，{what}"
R_BR_HOST = "{host} 里有一道{shape}，{what}"
R_BR_PART = " {side}边那段"
R_BETWEEN = "位于 {a} 与 {b} 之间"
R_TWO = "靠近两处（看图确认）"
R_AT = "在{name}{side}"  # 中文的 name 前后带空格的规矩在 _red_words 里（英文不加）
R_LATE = "回头补写"
R_LATE_AT = "回头补写，写在 {gid} {side}"
R_NEXT_RIGHT = "接在 {name} 右侧，同一行"
R_NEXT_BELOW = "接在 {name} 下方"
R_BLUE = {"figure": "图", "sketch": "示意图", "formula": "公式", "note": "蓝字批注"}
R_BLUE_LABEL = "{name}（{label}）"
R_BLUE_BY = "{ai}的{name}"  # 中文的 ai 是英文名时后面空一格的规矩在 blue_targets 里（英文不加）


def _t(name, lang="zh", /, **kw):
    """按名字取一段位置说法：lang 是 "en" 取 relations_en.EN[name]（没有就退回中文，dict 按条退回），别的取本文件里的常量；
    带 kw 时填占位符。"""
    s = globals()[name]
    if lang == "en" and name in EN:
        s = {**s, **EN[name]} if isinstance(s, dict) else EN[name]
    return s.format(**kw) if kw else s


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


def _circle_words(loop, targets, lang="zh"):
    inside, edge = [], []
    for name, box in targets:
        fraction = _coverage(loop, box)
        if fraction >= .7:
            inside.append(name)
        elif fraction >= .3:
            edge.append(name)
    if not inside:
        return ""

    def full(lang):
        words = _t("R_CIRCLE", lang, items=_t("R_LIST_SEP", lang).join(inside))
        if edge:
            words += _t("R_CIRCLE_EDGE", lang, items=_t("R_LIST_SEP", lang).join(edge))
        return words
    if len(full("zh")) <= 25:  # 写全还是只写头一个，按中文那句的长短定：英文说的和中文一样多
        return full(lang)
    short = _t("R_CIRCLE", lang, items=inside[0] + (_t("R_ETC", lang) if len(inside) > 1 else ""))
    if edge:
        short += _t("R_CIRCLE_EDGE", lang, items=edge[0] + (_t("R_ETC", lang) if len(edge) > 1 else ""))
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
# 括号管着哪几行（M2，2026-12-03 用户定〔2026-12-03-4〕，见 docs/PRODUCT.md 第 2 节「括号管着哪几行」；下面的数都是暂定）
BRACKETS = False      # 开关：关掉时 describe 和 M2 以前一字不差（回退用）。2026-12-08 第一步实验后不留〔2026-12-08-1〕，关着；代码留着
BRACKET_TALL = 1.6    # 一道括号（一笔，或接起来的几笔合起来）高过这么多个字高、宽不到高的一半；接起来的至少一笔自己就这么高
BRACKET_PIECE = 1.0   # 接起来的每一笔至少这么高
BRACKET_JOIN = .5     # 上一笔的下端和下一笔的上端：横着差、竖着空出或叠着都不到这么多个字高才接
BRACKET_OVER = 1.6    # 括号所在的组还有别的笔时，括号要比那些笔（高度的 75% 分位）高出这么多倍（大号手写的一行里每一笔都差不多高）
BRACKET_OPEN = .15    # 两端比中轴偏出这么多个字高，算开口朝那一边；不然是直的（竖线），两边都试
BRACKET_SPAN = .3     # 行的中线落在括号上下范围里：上下各放宽这么多个字高（和 _side_lines 一样）
BRACKET_BRANCH = .5   # 一头横出去这么多个字高、另一头不出去（不到 BRACKET_OPEN）：像 ├ └ 的树枝，只数，不挡
THROUGH = "每行两边都有字"  # 没认上的原因：括住的每一行在括号两边都有同一块的字（从字中间穿过去的竖笔）
NO_TALL = "没有一笔够高"   # 没认上的原因：接起来的几笔合起来够高、够窄，但没有一笔自己高过 BRACKET_TALL（上下挨着的「l」「1」、两半各不够高的括号）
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


def _block_words(layout, n, lang="zh"):
    line = layout["lines"][n]
    count = len(layout["blocks"][line["block"]]["lines"])
    if count < 2:
        return ""
    return _t("R_BLOCK", lang, count=count, no=line['no'], text=structure.block_text(layout, line['block']))


def _line_words(layout, ss, box, h, allowed, loose=True, lang="zh"):
    """一道横线指着哪：划在哪几块上面，或画在哪一行哪几块的下面、那一行还有什么、它在哪一段里。说的都是位置，
    它指的是那几个字、那一行还是整段，由 AI 按内容定（2026-11-29 用户定，见 docs/PRODUCT.md 第 2 节同日那一条）。"""
    sep = _t("R_LIST_SEP", lang)
    struck = _struck(layout, ss, box, h, allowed)
    if struck:
        return _t("R_STRUCK", lang, items=sep.join(struck))
    found = _under(layout, box, h, allowed)
    if not found:
        return _above_words(layout, box, h, allowed, lang) if loose else ""
    n, hits = found
    rows = layout["rows"]
    words = _t("R_UNDER", lang, items=sep.join(rows[i]["ref"] for i in hits))
    rest = [rows[i]["ref"] for i in layout["lines"][n]["rows"] if i not in hits]
    if len(rest) > REST_MAX:
        words += _t("R_REST_COUNT", lang, n=len(rest))
    elif rest:
        words += _t("R_REST", lang, items=sep.join(rest))
    elif len(hits) > 1:
        words += _t("R_WHOLE_LINE", lang)
    return words + _block_words(layout, n, lang)


def _above_words(layout, box, h, allowed, lang="zh"):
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
        return _t("R_ABOVE_ONE", lang, last=last)
    x0, x1 = min(r["box"][0] for r in area), max(r["box"][2] for r in area)
    y1 = max(r["box"][3] for r in area)
    return _t("R_ABOVE_AREA", lang, x0=x0, x1=x1, top=top, y1=y1, count=count, last=last)


def _side_lines(layout, box, h, allowed):
    """竖着的一笔（竖线、括号）贴着哪几行：这些行的中线落在它的上下范围里、都在它的同一侧、中间没有隔着别的字。
    返回（这一笔在那几行的哪一侧, [行的下标]），没有就 None。"""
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
    return best


def _side_sentence(layout, side, ids, listed, lang="zh"):
    """「竖着画在 3 行右侧：g1 / g2 / g3（整段）」：side 是这一笔在那几行的哪一侧（「右侧」「左侧」），listed 是那几行的写法。"""
    if len(listed) > structure.LIST_MAX:
        listed = [listed[0], "……", listed[-1]]
    block = {layout["lines"][n]["block"] for n in ids}
    whole = len(block) == 1 and len(layout["blocks"][block.pop()]["lines"]) == len(ids)
    return (_t("R_SIDE", lang, n=len(ids), side=_t("R_SIDES", lang)[side], listed=' / '.join(listed))
            + (_t("R_WHOLE_BLOCK", lang) if whole else ""))


def _side_words(layout, box, h, allowed, lang="zh"):
    best = _side_lines(layout, box, h, allowed)
    if not best:
        return ""
    side, ids = best
    return _side_sentence(layout, side, ids, [structure.line_text(layout, n) for n in ids], lang)


# ---- 括号管着哪几行（M2）。只说位置，意思由 AI 看图定；分组、版面、bare 都不动，句子只接在组原来那句后面。----

def _note(stats, why):
    if stats is not None:
        stats[why] = stats.get(why, 0) + 1


def _ends(s):
    """一笔的上端、下端：首尾两点里高的那个、低的那个。"""
    a, b = s["pts"][0], s["pts"][-1]
    return (a, b) if a[1] <= b[1] else (b, a)


def _axis(ss):
    return median(p[0] for s in ss for p in s["pts"])


def _crossed_by(s, box, others, h):
    """同组别的笔横穿这一笔：那一笔的左右范围跨过这一笔的中轴、中线落在它的上下范围里（「年」「中」「十」「4」的竖）。"""
    axis = _axis([s])
    for o in others:
        b = pages.stroke_box(o)
        if b[0] < axis - .1 * h and b[2] > axis + .1 * h and box[1] < (b[1] + b[3]) / 2 < box[3]:
            return True
    return False


def _bracket_pieces(prep, strokes, stats):
    """括号的笔：竖得够长、窄、首尾不闭合，没被同组的笔横穿。圈、横线、两笔以上的记号组（箭头、两点）里的不算。"""
    loops, flat, marks, scales = prep["loops"], prep["flat"], prep["marks"], prep["scales"]
    pieces = []
    for g in prep["ordered"]:
        gid = g["id"]
        ss = [s for s in strokes.get(gid) or [] if s.get("pts")]
        if gid not in prep["boxes"] or gid in loops or gid in flat or (gid in marks and len(ss) > 1):
            continue
        h = scales[gid]
        for s in ss:
            box = pages.stroke_box(s)
            tall = box[3] - box[1]
            if len(s["pts"]) < 2 or tall < BRACKET_PIECE * h or box[2] - box[0] > .5 * tall or _loop([s]):
                continue
            if _crossed_by(s, box, [o for o in ss if o is not s], h):
                if tall >= BRACKET_TALL * h:
                    _note(stats, "被同组的笔横穿")
                continue
            pieces.append(dict(s=s, gid=gid, box=box, h=h))
    return pieces


def _hooks(p):
    """这一笔自己就是一道弯的括号（够高、够窄，两端比中轴偏出同一边）时：(开口朝哪边 ±1, 上端是钩, 下端是钩)。
    钩：那一端比这一笔的中轴往开口那边偏出 BRACKET_OPEN 个字高。不是一道弯括号返回 None。"""
    if not _bracket_shape([p], p["box"], p["h"]):
        return None
    top, bottom = _ends(p["s"])
    axis, reach = _axis([p["s"]]), BRACKET_OPEN * p["h"]
    lean = (top[0] + bottom[0]) / 2 - axis
    side = 1 if lean >= reach else -1 if lean <= -reach else 0
    return (side, side * (top[0] - axis) >= reach, side * (bottom[0] - axis) >= reach) if side else None


def _two_brackets(a, b):
    """上下两笔各自就是一道开口同向的弯括号，碰在一起的是上一道的下钩和下一道的上钩（上下挨着的两棵树）：不接。
    两半笔画的「{」碰在一起的是尖、分两笔画的「[」碰在一起的是竖，都照接；只有一头是钩的（收笔时带了一下）也照接。"""
    return bool(a and b and a[0] == b[0] and a[2] and b[1])


def _bracket_chains(pieces):
    """上一笔的下端接着下一笔的上端的，接成一道（不同组的也接）。返回 [[笔, ...]]，每道从上到下。
    上下挨着的两道括号（_two_brackets）不接。"""
    pieces = sorted(pieces, key=lambda p: (p["box"][1], p["box"][0]))
    hooks = [_hooks(p) for p in pieces]
    nxt, taken = {}, set()
    for i, a in enumerate(pieces):
        bottom, h, best = _ends(a["s"])[1], a["h"], None
        for j in range(i + 1, len(pieces)):
            b = pieces[j]
            if j in taken or b["box"][1] < a["box"][1] + .5 * h or b["box"][3] <= a["box"][3] or _two_brackets(hooks[i], hooks[j]):
                continue
            top = _ends(b["s"])[0]
            dx, dy = abs(top[0] - bottom[0]), top[1] - bottom[1]
            if dx <= BRACKET_JOIN * h and abs(dy) <= BRACKET_JOIN * h and (best is None or hypot(dx, dy) < best[0]):
                best = (hypot(dx, dy), j)
        if best:
            nxt[i] = best[1]
            taken.add(best[1])
    chains = []
    for i in range(len(pieces)):
        if i in taken:
            continue
        chain = [pieces[i]]
        while i in nxt:
            i = nxt[i]
            chain.append(pieces[i])
        chains.append(chain)
    return chains


def _chain_box(chain):
    box = chain[0]["box"]
    for p in chain[1:]:
        box = pages.union(box, p["box"])
    return box


def _bracket_shape(chain, box, h):
    """一道括号够不够高、够不够窄：至少一笔自己就高过 BRACKET_TALL，合起来也高过它、宽不到高的一半。"""
    tall = box[3] - box[1]
    return (any(p["box"][3] - p["box"][1] >= BRACKET_TALL * p["h"] for p in chain)
            and tall >= BRACKET_TALL * h and box[2] - box[0] <= .5 * tall)


def _taller_than_text(chain, box, strokes):
    """括号所在的组还有别的笔时，括号要比那些笔高出 BRACKET_OVER 倍（大号手写一行里的长笔挡掉）。"""
    mine = {id(p["s"]) for p in chain}
    for gid in dict.fromkeys(p["gid"] for p in chain):
        heights = sorted(b[3] - b[1] for b in (pages.stroke_box(s) for s in strokes[gid] if s.get("pts") and id(s) not in mine))
        if heights and box[3] - box[1] < BRACKET_OVER * heights[int(len(heights) * .75)]:
            return False
    return True


def _row_boxes(layout, skip):
    """版面每一块里不是竖笔的笔的外框：去掉括号的笔和高过 structure.TALL 个字高的笔（量行的位置不用被括号撑高的框）；
    一块里的笔全都高过时照留（和 structure.build 量行一样），不然整块不见了。"""
    out = []
    for r in layout["rows"]:
        boxes = [pages.stroke_box(s) for s in r["strokes"] if id(s) not in skip]
        out.append([b for b in boxes if b[3] - b[1] <= structure.TALL * r["h"]] or boxes)
    return out


def _portions(layout, row_boxes, cx, side):
    """每一行在括号 side 那一边的那一段：{行的下标: (外框, [那一边有字的块], [两边都有字的块])}。"""
    out = {}
    for n, line in enumerate(layout["lines"]):
        boxes, rows, both = [], [], []
        for i in line["rows"]:
            here = [b for b in row_boxes[i] if ((b[0] + b[2]) / 2 > cx) == (side == "右")]
            if here:
                boxes.extend(here)
                rows.append(i)
                if len(here) < len(row_boxes[i]):
                    both.append(i)
        if boxes:
            out[n] = (structure._union(boxes), rows, both)
    return out


def _in_span(mid, box, h):
    return box[1] - BRACKET_SPAN * h <= mid <= box[3] + BRACKET_SPAN * h


def _gap(part, box, side):
    return part[0] - box[2] if side == "右" else box[0] - part[2]


def _beyond(o, c, n, part, side):
    """行 n 在括号 c 的 side 那一边的这一段，整段都在另一处括号 o 那一边（每一笔的中心都过了 o 的中线），
    而 o 先各自认的那一遍开口也朝 side、行在 o 的上下范围里：这一行是 o 的分支。"""
    if o is c or o["first"] != side or not (o["cx"] > c["cx"] if side == "右" else o["cx"] < c["cx"]):
        return False
    there = o["sides"][side].get(n)
    return there is not None and there[0] == part and _in_span((part[1] + part[3]) / 2, o["box"], o["h"])


def _enclosed(c, portions, side, cutters):
    """括号 c 在 side 那一边括住的行：[(离括号多远, 行的下标)]，按远近排。几栏并排（上下重叠过半，和 structure 认同一行
    一样）只要最近的一栏；在另一处括号（cutters）开口那一边、它的上下范围里、比它还远的行是它的分支，不算。"""
    box, h, near = c["box"], c["h"], []
    for n, (part, _, _) in portions.items():
        mid = (part[1] + part[3]) / 2
        gap = _gap(part, box, side)
        if not _in_span(mid, box, h) or not -.5 * h <= gap <= SIDE_FAR * h:
            continue
        if any(_beyond(o, c, n, part, side) for o in cutters):
            continue
        near.append((gap, n, part))
    hits = []
    for gap, n, part in sorted(near, key=itemgetter(0, 1)):
        if not any(_overlap(part, k, 1) >= structure.LINE_OVERLAP for _, _, k in hits):
            hits.append((gap, n, part))
    return [(gap, n) for gap, n, _ in hits]


def _through(hits, portions):
    """括住的行在括号两边都有同一块的字：这一笔是从字中间穿过去的（删字的竖杠、表格里的竖线、字里的「|」），不算括住。
    两行的要两行都是；三行以上的过半就算（一段话最后一行常常短，没写到竖杠那儿）。两行里只有一行是的，和「标题 { 第一支」
    分不出，照认。"""
    both = sum(1 for _, n in hits if portions[n][2])
    return both == len(hits) if len(hits) < 3 else 2 * both > len(hits)


def _enough(hits, h):
    return len(hits) >= 2 and hits[0][0] <= SIDE_NEAR * h


def _miss(hits, h):
    return "不够两行" if len(hits) < 2 else "最近一行太远"


def _open_side(c, sides, cutters, stats):
    """括号开口朝哪边、括住哪几行。形状定了开口的只看那一边；直的两边都试，括住的行多的那边算数，一样多时算括住左边的
    （和 _side_lines 先试「画在……右侧」一致）。没认上返回 None。"""
    found = {side: _enclosed(c, sides[side], side, cutters) for side in ("左", "右")}
    enough = [side for side in ("左", "右") if _enough(found[side], c["h"])]
    ok = [side for side in enough if not _through(found[side], sides[side])]
    if c["open"]:
        if c["open"] in ok:
            return c["open"], found[c["open"]]
        _note(stats, THROUGH if c["open"] in enough else "形状和行对不上" if ok else _miss(found[c["open"]], c["h"]))
        return None
    if ok:
        side = max(ok, key=lambda s: (len(found[s]), s == "左"))
        return side, found[side]
    _note(stats, THROUGH if enough else _miss(max(found.values(), key=len), c["h"]))
    return None


def _facing_line(c, portions, side, skip=()):
    """括号另一边（side）对着的那一行：离括号 -0.5～SIDE_NEAR 个字高、中线在括号上下范围里，中线离括号的尖最近的那一行。
    skip 里的行不算（老句子已经把整行算成括住的）。"""
    best = None
    for n, (part, _, _) in portions.items():
        if n in skip:
            continue
        mid = (part[1] + part[3]) / 2
        gap = _gap(part, c["box"], side)
        if _in_span(mid, c["box"], c["h"]) and -.5 * c["h"] <= gap <= SIDE_NEAR * c["h"]:
            key = (abs(mid - c["pivot"]), gap, n)
            if best is None or key < best:
                best = key
    return best[2] if best else None


def _refs(layout, portions, n, side, lang="zh"):
    """这一行在括号 side 那一边的块，用 + 连；两边都有字的块带「 右边那段」「 左边那段」。"""
    _, rows, both = portions[n]
    part = _t("R_BR_PART", lang, side=_t("R_LR", lang)[side])
    return "+".join(layout["rows"][i]["ref"] + (part if i in both else "") for i in rows), rows, both


def _brackets(prep, strokes, stats=None, lang="zh"):
    """brackets() 的本体。lang 只管 refs、facing_ref 里「 右边那段」的说法（describe 按消息的语言传；brackets() 给的是中文）。"""
    layout, by_id, boxes = prep["layout"], prep["by_id"], prep["boxes"]
    text = {k for k in boxes if k not in prep["marks"]}
    pieces = _bracket_pieces(prep, strokes, stats)
    # 自成一组、高过 TALL 的一笔，M2 以前那句（_side_lines，只看写在它前面的行）说得出的：行照老办法找的，句子不动；
    # 它自己就是一道，不和别的笔接（上下挨着的两道老括号不并成一道，句子不挂错组）
    olds = {}
    for p in pieces:
        if p["gid"] in prep["tall"]:
            before = {k for k in text if by_id[k]["t0"] < by_id[p["gid"]]["t0"]}
            old = _side_lines(layout, boxes[p["gid"]], prep["scales"][p["gid"]], before)
            if old:
                olds[id(p["s"])] = old
    cands = []
    for chain in ([[p] for p in pieces if id(p["s"]) in olds]
                  + _bracket_chains([p for p in pieces if id(p["s"]) not in olds])):
        box = _chain_box(chain)
        host = min(dict.fromkeys(p["gid"] for p in chain), key=lambda k: by_id[k]["t0"])
        if not _bracket_shape(chain, box, prep["scales"][host]):
            # 接起来的几笔合起来不像一道括号（太宽、没有一笔够高）：每一笔单独再看
            tall = box[3] - box[1]
            if len(chain) > 1 and tall >= BRACKET_TALL * prep["scales"][host] and box[2] - box[0] <= .5 * tall:
                _note(stats, NO_TALL)
            singles = [[p] for p in chain if _bracket_shape([p], p["box"], prep["scales"][p["gid"]])] if len(chain) > 1 else []
        else:
            singles = [chain]
        for part in singles:
            box = _chain_box(part)
            host = min(dict.fromkeys(p["gid"] for p in part), key=lambda k: by_id[k]["t0"])
            if not _taller_than_text(part, box, strokes):
                _note(stats, "不比同组的字高")
                continue
            h = prep["scales"][host]
            ss = [p["s"] for p in part]
            top, bottom = _ends(ss[0])[0], _ends(ss[-1])[1]
            axis = _axis(ss)  # 中轴：所有点横坐标的中位数
            lean = (top[0] + bottom[0]) / 2 - axis
            offsets = sorted(abs(e[0] - axis) for e in (top, bottom))
            bent = "右" if lean >= BRACKET_OPEN * h else "左" if lean <= -BRACKET_OPEN * h else None
            cands.append(dict(part=part, box=box, h=h, host=host, cx=(box[0] + box[2]) / 2, open=bent, bent=bent,
                              branch=offsets[1] >= BRACKET_BRANCH * h and offsets[0] < BRACKET_OPEN * h,
                              old=olds.get(id(part[0]["s"])) if len(part) == 1 else None))
    if not cands:
        return []
    skip = {id(p["s"]) for c in cands for p in c["part"]}
    row_boxes = _row_boxes(layout, skip)
    for c in cands:
        c["sides"] = {side: _portions(layout, row_boxes, c["cx"], side) for side in ("左", "右")}
    # 先各自认一遍（记下开口朝哪边）；再把认上的当分界，套在别的括号开口那一边的行归里面那一道（外层只列第一层分支）
    for c in cands:
        if c["old"]:
            c["first"] = "左" if c["old"][0] == "右侧" else "右"
        else:
            got = _open_side(c, c["sides"], (), None)
            c["first"] = got[0] if got else None
    first = [c for c in cands if c["first"]]
    found = []
    for c in cands:
        if c["old"]:
            side, ids = c["old"]
            c["open"] = "左" if side == "右侧" else "右"
            c["lines"] = ids
        else:
            missed = {}
            got = _open_side(c, c["sides"], first, missed)
            if got is None:
                if any(c is f for f in first):
                    missed = {"套着的分掉以后不够两行": 1}
                for why, count in missed.items():
                    if stats is not None:
                        stats[why] = stats.get(why, 0) + count
                continue
            c["open"], c["lines"] = got[0], sorted(n for _, n in got[1])
        found.append(c)
    out = []
    for c in found:
        side, other = c["open"], "左" if c["open"] == "右" else "右"
        ss = [p["s"] for p in c["part"]]
        points = [p for s in ss for p in s["pts"]]
        tip = min(points, key=lambda p: p[0]) if side == "右" else max(points, key=lambda p: p[0])
        box, tall = c["box"], c["box"][3] - c["box"][1]
        c["pivot"] = tip[1] if box[1] + .2 * tall <= tip[1] <= box[3] - .2 * tall else (box[1] + box[3]) / 2
        if c["old"]:
            refs = [structure.line_text(layout, n) for n in c["lines"]]
            rows = [list(layout["lines"][n]["rows"]) for n in c["lines"]]
            straddle = []
        else:
            listed = [_refs(layout, c["sides"][side], n, side, lang) for n in c["lines"]]
            refs, rows = [r for r, _, _ in listed], [list(x) for _, x, _ in listed]
            straddle = sorted({i for _, _, both in listed for i in both})
        facing = _facing_line(c, c["sides"][other], other, set(c["lines"]) if c["old"] else ())
        facing_ref = facing_rows = None
        if facing is not None:
            facing_ref, facing_rows, both = _refs(layout, c["sides"][other], facing, other, lang)
            facing_rows = list(facing_rows)
            straddle = sorted(set(straddle) | set(both))
        mine = {id(s) for s in ss}
        gids = list(dict.fromkeys(p["gid"] for p in c["part"]))
        nested = any(o is not c and (c["cx"] > o["cx"] if o["open"] == "右" else c["cx"] < o["cx"])
                     and abs(c["cx"] - o["cx"]) <= SIDE_FAR * o["h"] and _in_span((box[1] + box[3]) / 2, o["box"], o["h"])
                     for o in found)
        out.append(dict(ids=[s.get("id") for s in ss], groups=gids, host=c["host"], box=list(box),
                        shape="括号" if c["bent"] else "竖线",
                        open=side, lines=list(c["lines"]), rows=rows, refs=refs,
                        facing=facing, facing_rows=facing_rows, facing_ref=facing_ref, straddle=straddle,
                        standalone=all(id(s) in mine for gid in gids for s in strokes[gid] if s.get("pts")),
                        chain=len(ss) > 1, nested=nested, branch=c["branch"],
                        # 挂句子的组带 note_on（写在蓝字批注上）时 describe 不说它，M2 以前也不说：不算沿用老句子
                        old=bool(c["old"]) and not by_id[c["host"]].get("note_on")))
    return sorted(out, key=lambda b: (b["box"][1], b["box"][0]))


def _facing(box, target):
    side = _direction(box, target)
    axis = 0 if side in ("下方", "上方") else 1
    # 两框的内部相交时，说不清字在哪条边外；已有的骑在批注上由 note_on 表示。
    if not side or (_overlap(box, target, 0) and _overlap(box, target, 1)) or _overlap(box, target, axis) < .5:
        return ""
    return ("正" if axis == 0 else "") + side


def _red_words(box, near, h, lang="zh"):
    dist, name, target = near[0]
    side = _facing(box, target)
    if not side:
        return ""
    if len(near) > 1 and near[1][0] - dist < .75 * h:
        distance, other, box2 = near[1]
        if distance > h or not _facing(box, box2):
            return ""
        return _t("R_BETWEEN", lang, a=name, b=other) if other != name else _t("R_TWO", lang)
    if lang != "en":  # 中文：组号前后空一格，英文名前面空一格（英文的句子自己带空格）
        if fullmatch(r"g\d+", name):
            name = f" {name} "
        elif name[:1].isascii() and name[:1].isalnum():
            name = " " + name
    return _t("R_AT", lang, name=name, side=_t("R_SIDES", lang)[side])


def _writing_words(g, prev, box, near, groups, boxes, h, lang="zh"):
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
            return _t("R_LATE", lang)
        side = _direction(box, other)
        return _t("R_LATE_AT", lang, gid=gid, side=_t("R_SIDES", lang)[side]) if side else _t("R_LATE", lang)
    if ambiguous or name == prev or bool(groups[name].get("red")) != bool(g.get("red")):
        return ""
    gap = box[0] - target[2]
    if 0 <= gap <= h and abs(box[1] + box[3] - target[1] - target[3]) <= .7 * h:
        if any(target[2] < (b[0] + b[2]) / 2 < box[0] and _overlap(box, b, 1) > 0 for b in boxes.values()):
            return ""
        return _t("R_NEXT_RIGHT", lang, name=name)
    if 0 <= box[1] - target[3] <= 1.2 * h and (_overlap(box, target, 0) >= .4 or abs(box[0] - target[0]) <= 1.5 * h):
        return _t("R_NEXT_BELOW", lang, name=name)
    return ""


def blue_targets(page, lang="zh"):
    """纸上的蓝字（图、示意图、公式、短批注）：[(怎么称呼, 外框)]。称呼会写进位置说法，lang 是那句话的语言。"""
    targets = []
    kinds = _t("R_BLUE", lang)
    figures = [(it, pages.ai_box(it)) for it in pages.ai_shown(page)
               if it.get("type") in ("figure", "sketch", "formula")]
    with pages.FITZ_LOCK:
        notes = [(it, pages.note_text_box(it)) for it in pages.paper_notes(page)]
    for item, box in figures + notes:
        if not box:
            continue
        name = kinds.get(item["type"] if item["type"] in ("figure", "sketch", "formula") else "note")
        # 纸上常用的是无意义的内部 id；只引用可读编号，不凭列表顺序发明 a1、a2。
        label = item.get("id")
        if isinstance(label, str) and fullmatch(r"a\d+", label):
            name = _t("R_BLUE_LABEL", lang, name=name, label=label)
        else:
            author = item.get("author")
            ai = author.get("ai") if isinstance(author, dict) else None
            # 和服务记作者时一样合并空白、截到 40 字；英文名后面空一格再接「的」，中文名不空
            ai = " ".join(ai.split())[:40] if isinstance(ai, str) else ""
            if ai:
                if lang != "en":
                    ai += ' ' if ai[-1].isascii() and ai[-1].isalnum() else ''
                name = _t("R_BLUE_BY", lang, ai=ai, name=name)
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


def describe(groups, strokes, blue=(), found=None, printed=False, lang="zh"):
    """返回 {组号: 一句话}。strokes 是对过编号、去掉已擦笔画的原迹。
    found 给一个字典时，往里记 bare：只是记号、没有字的组（划线、波浪线、圈、箭头、贴着几行的竖线和括号）。
    printed：这一页有印刷的底（文档页、推送的页）。这种页上一道长线多半划的是印刷的字，不去猜它上方隔着一段空的手写。
    lang：这些话写进哪种语言的消息（"zh" 缺省、"en"）；blue 要按同一个 lang 取（blue_targets(page, lang)）。"""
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
        side = _side_words(layout, box, h, before, lang) if gid in tall else ""
        if side:
            bare.add(gid)
            words = side
        elif gid in marks:
            if gid in loops:
                words = _circle_words(loops[gid], [(r["ref"], r["box"]) for r in layout["rows"]
                                                   if r["gid"] in before and pages.box_dist(box, r["box"]) == 0], lang)
            elif gid in flat:
                words = _line_words(layout, strokes[gid], box, h, before, not printed, lang)
            else:
                continue
        elif g.get("red"):
            near = sorted(((pages.box_dist(box, b), name, b) for name, b in [*black, *blue]), key=itemgetter(0))
            if near and near[0][0] <= h:
                words = _red_words(box, near, h, lang)
            else:
                words = _writing_words(g, None, box, sorted(earlier, key=itemgetter(0)), by_id, boxes, h, lang)
        else:
            prev = ordered[i - 1]["id"] if i else None
            words = _writing_words(g, prev, box, sorted(earlier, key=itemgetter(0)), by_id, boxes, h, lang)
        if words:
            result[gid] = words
    if BRACKETS:
        # 括号管着哪几行：只接在挂括号那一组原来那句后面，原来的句子、bare 都不动（M2）
        for b in _brackets(prep, strokes, lang=lang):
            host = b["host"]
            words = _bracket_words(layout, b, lang)
            if not words or by_id[host].get("note_on") or (b["old"] and host not in result):
                continue
            result[host] = result[host] + ("" if b["old"] else _t("R_SEMI", lang)) + words if result.get(host) else words
    if found is not None:
        found["bare"] = bare
    return result


def brackets(groups, strokes, stats=None):
    """这一页的括号（大括号、方括号、圆括号、竖线）管着哪几行（M2，2026-12-03 用户定〔2026-12-03-4〕，细则暂定）。
    groups、strokes 和 describe 的一样。stats 给一个字典时，往里记没认上的候选各几处（原因词见 _brackets 里的 _note）。
    返回每处括号一个字典，按上沿从上到下：
      ids 括号的笔号（从上到下）；groups 这几笔所在的组；host 句子挂在哪一组（这几组里最早写的）；box 括号的外框；
      shape「括号」（弯的、带钩的）或「竖线」（直的）；open「右」「左」：括住的行在括号哪一边；
      lines 括住的版面行（page_layout(groups, strokes)["lines"] 的下标）；rows 每一行里在开口那一边有字的块（["rows"] 的下标）；
      refs 这几行的写法（只列开口那一边的块，两边都有字的块带「 右边那段」）；
      facing、facing_rows、facing_ref 另一边对着的那一行（没有是 None）；straddle 两边都有字的块；
      standalone 这几笔所在的组里没有别的笔；chain 两笔以上接起来；nested 在另一处括号开口那一边（套着的）；
      branch 像 ├ └ 一头横出去（只数）；old 自成一组、M2 以前那句已经说得出的（行照老办法找的，句子只接「另一边对着」；
      挂句子的组带 note_on 时 describe 不说它，old 记成假）。"""
    prep = _prepare(groups, strokes)
    return _brackets(prep, strokes, stats) if prep else []


def _bracket_words(layout, b, lang="zh"):
    """一处括号接在组末尾的那句话。M2 以前已经说得出的只接「另一边对着」，没有对着的就一个字不加。
    b 是 _brackets 按同一个 lang 给的（refs、facing_ref 里的说法）。"""
    lr = _t("R_LR", lang)
    other = "左" if b["open"] == "右" else "右"
    tail = _t("R_FACING", lang, other=lr[other], ref=b['facing_ref']) if b["facing_ref"] else ""
    if b["old"]:
        return tail
    if b["standalone"] and len(b["ids"]) == 1:
        # 照 M2 以前那句的样子：「左侧」「右侧」说的是括号在那几行的哪一边
        return _side_sentence(layout, "左侧" if b["open"] == "右" else "右侧", b["lines"], b["refs"], lang) + tail
    listed = b["refs"] if len(b["refs"]) <= structure.LIST_MAX else [b["refs"][0], "……", b["refs"][-1]]
    what = _t("R_BR_ENCLOSE" if b['shape'] == '括号' else "R_BR_BESIDE", lang, open=lr[b['open']], n=len(b['lines']),
              listed=' / '.join(listed), tail=tail)
    shape = _t("R_SHAPE", lang)[b['shape']]
    if len(b["groups"]) > 1:
        return _t("R_BR_CHAIN", lang, groups=_t("R_LIST_SEP", lang).join(b['groups']), k=len(b['ids']), shape=shape, what=what)
    return _t("R_BR_HOST", lang, host=b['host'], shape=shape, what=what)
