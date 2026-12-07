"""「字帖」：按行裁出笔迹、统一字高，标上组号和行号，排成最多两张图。

比整块圈选处的「只有笔迹」图字更大、token 更少。
评测集（tools/evalset.py）也用这里的画法，评测和实际发送看到的是同一种图。
"""
from math import hypot
from statistics import median

from PIL import Image, ImageDraw, ImageFont

import pages
import prompt
import red_runs

CHAR_H = 48      # 每行缩放到一个字大约这么高（像素）
CELL_MAX_W = 1100
CELL_MAX_H = 360  # 字旁的引线很高时也要完整画进一格
CELL_PAD = 12
LABEL_W = 56
PAD = 10
SHEET_MAX_H = 1500
MAX_SHEETS = 2
MAX_JOINS = 15
JOIN_MAX = 5
RED = (200, 40, 30)
BLACK = (20, 20, 20)


def _union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _mark_shape(s):
    """按纸面单位量落笔轨迹。短横可能是「一」，小弯可能是下标，只有几乎没移动才算点。"""
    pts = s["pts"]
    xs, ys = zip(*((p[0], p[1]) for p in pts))
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    if max(w, h) <= 3:
        return "dot"
    if w >= 64 and w >= 8 * h and abs(xs[-1] - xs[0]) >= .8 * w:
        return "line"
    dx, dy = xs[-1] - xs[0], ys[-1] - ys[0]
    span = hypot(dx, dy)
    if span >= 100:
        # 既要贴近首尾连线，也不能沿它来回折返。
        length = sum(hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        if length <= 1.08 * span and all(abs(dx * (y - ys[0]) - dy * (x - xs[0])) <= .025 * span**2
                                        for x, y in zip(xs, ys)):
            return "line"
    return None


def _arrow_head(line, head):
    """两笔箭头：短折笔的尖端碰到长线的一端，两翼在尖端后方、分居线的两侧。"""
    pts = head["pts"]
    ends = line["pts"][0], line["pts"][-1]
    for tail, tip in (ends, ends[::-1]):
        dx, dy = tip[0] - tail[0], tip[1] - tail[1]
        span = hypot(dx, dy)
        if span < 64 or not any(hypot(p[0] - tip[0], p[1] - tip[1]) <= 4 for p in pts[1:-1]):
            continue
        wings = [(p[0] - tip[0], p[1] - tip[1]) for p in (pts[0], pts[-1])]
        if (all(0 < hypot(x, y) <= min(32, span / 3) and x * dx + y * dy < 0 for x, y in wings)
                and (dx * wings[0][1] - dy * wings[0][0]) * (dx * wings[1][1] - dy * wings[1][0]) < 0):
            return True
    return False


def mark_only(strokes):
    """一两笔能确定全是点、长线或一个箭头才降级。有其它笔（如分数线上下的字）仍当文字。"""
    if not 1 <= len(strokes) <= 2 or not all(s.get("pts") for s in strokes):
        return False
    shapes = [_mark_shape(s) for s in strokes]
    if len(shapes) == 1:
        return bool(shapes[0])
    if all(shape == "dot" for shape in shapes):
        return True
    a, b = sorted((pages.stroke_box(s) for s in strokes), key=lambda box: box[0])
    x0, y0, x1, y1 = _union([a, b])
    # 一条下划线断成两笔，每笔都可能不够长。两笔要相接或重叠，合起来仍极扁。
    if (x1 - x0 >= 80 and x1 - x0 >= 10 * (y1 - y0) and b[0] <= a[2] + 5
            and all(box[2] - box[0] >= 4 * (box[3] - box[1]) for box in (a, b))):
        return True
    if "line" in shapes:
        i = shapes.index("line")
        return _arrow_head(strokes[i], strokes[1 - i])
    return False


def reading_strokes(line):
    """混写时保留字母、汉字里的点，只去掉明确的长线。Windows 还需要原来的落笔顺序。"""
    if mark_only(line):
        return []
    bars, letters = [], []
    for s in line:
        (bars if _mark_shape(s) == "line" else letters).append(s)
    if letters and bars:
        letters = [s for s in letters if not any(_arrow_head(bar, s) for bar in bars)]
    elif not letters and len(line) == 2:
        # 不够扁的两笔可能是大写 X 等字母，只有整行已判明是记号时才全删。
        letters = line
    return sorted(letters, key=lambda s: s.get("t0", 0))


def reading_lines(strokes):
    # 斜箭头的尖和杆分行后可能离得很远，先看整组，免得把箭头尖单独当字。
    if mark_only(strokes):
        return
    few = [s for s in strokes if s.get("pts")]
    if len(few) <= 3:
        # 「!」「:」「i」这类两三笔的小符号上下分开，按行拆会各认各的、下面那一点还会被当记号去掉
        # （实测一页真实的纸上「!」被认成两个字母）：笔很少时整组一起认。
        letters = reading_strokes(few)
        if letters:
            yield letters
        return
    for line in lines(strokes):
        letters = reading_strokes(line)
        if letters:
            yield letters


def character_height(strokes, boxes=None):
    # 引线也要画出来，但估字高时不能让它把旁边的字压小。
    boxes = boxes or [pages.stroke_box(s) for s in strokes]
    letters = [b for s, b in zip(strokes, boxes) if _mark_shape(s) != "line"]
    heights = sorted(b[3] - b[1] for b in letters or boxes)
    return max(8.0, heights[int(len(heights) * 0.75)]) * 1.3


def cell(strokes, char_h=CHAR_H, max_w=CELL_MAX_W, max_h=CELL_MAX_H, pad=CELL_PAD):
    """一组笔迹画成白底图：字高缩放到约 char_h 像素（太宽、太高时整体再缩），红笔红色、黑笔黑色。"""
    strokes = [s for s in strokes if s.get("pts")]
    boxes = [pages.stroke_box(s) for s in strokes]
    if not boxes:
        return None
    k = max(0.3, min(4.0, char_h / character_height(strokes, boxes)))
    b = _union(boxes)
    bw, bh = b[2] - b[0], b[3] - b[1]
    k = min(k, (max_w - 2 * pad) / max(bw, 1), (max_h - 2 * pad) / max(bh, 1))
    W, H = max(8, int(bw * k) + 2 * pad), max(8, int(bh * k) + 2 * pad)
    # 在双倍画布上画，用面积平均保留笔画边缘的覆盖率；格子的尺寸仍按原来的排法算。
    im = Image.new("RGB", (2 * W, 2 * H), "white")
    d = ImageDraw.Draw(im)
    for s in strokes:
        col = RED if s.get("c") == "r" else BLACK
        pts = [(2 * ((p[0] - b[0]) * k + pad), 2 * ((p[1] - b[1]) * k + pad)) for p in s["pts"]]
        # 极小的字放大后仍要留出笔间空隙；字帖目标字高 48，识别行图目标字高 40。
        w = round(2 * min(max(2, (s.get("w") or 2.1) * k * 0.9), max(1, char_h / 12)))
        if len(pts) == 1:
            x, y = pts[0]
            d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=col)
        else:
            d.line(pts, fill=col, width=w, joint="curve")
    return im.resize((W, H), Image.Resampling.BOX)


def lines(strokes):
    return line_layout(strokes)[0]


def line_layout(strokes):
    """一组笔迹按行分开（识别器一次只认一行）：笔画中心的高度和某一行的平均高度差不到 0.6 个字高就归那一行。
    返回从上到下的各行，以及是否因分式合过行，供消息判断能否采用电脑读法。"""
    ss = [s for s in strokes if s.get("pts")]
    if not ss:
        return [], False
    boxes = {id(s): pages.stroke_box(s) for s in ss}
    heights = sorted(b[3] - b[1] for b in boxes.values())
    ch = max(8.0, heights[int(len(heights) * 0.75)]) * 1.3
    cy = {id(s): (boxes[id(s)][1] + boxes[id(s)][3]) / 2 for s in ss}
    tall = [s for s in ss if boxes[id(s)][3] - boxes[id(s)][1] > 1.6 * ch]  # 竖得很长的一笔（括号、竖线）：先不定，最后跟最近的一行
    rows = []  # [中心高度之和, 笔数, 笔迹]
    tall_ids = {id(s) for s in tall}
    for s in sorted((s for s in ss if id(s) not in tall_ids), key=lambda s: cy[id(s)]):
        row = next((r for r in rows if abs(r[0] / r[1] - cy[id(s)]) < 0.6 * ch), None)
        if row is None:
            rows.append([cy[id(s)], 1, [s]])
        else:
            row[0] += cy[id(s)]
            row[1] += 1
            row[2].append(s)
    for s in tall:
        if rows:
            min(rows, key=lambda r: abs(r[0] / r[1] - cy[id(s)]))[2].append(s)
        else:
            rows.append([cy[id(s)], 1, [s]])
    rows.sort(key=lambda r: r[0] / r[1])
    kept = _keep_fractions([r[2] for r in rows], boxes, ch)
    return kept, len(kept) < len(rows)


def _keep_fractions(rows, boxes, ch):
    """分式不拆开：分数线上面的分子、下面的分母按高度会各成一行（一页真实的纸上，字帖把分母单独放进了另一格，2026-11-25）。
    短横线的左右范围里正上方、正下方都要有不是横线的笔；长横线还要单独隔开紧贴的完整分子和分母。下划线只有上面有字，不算。
    紧挨着的一行如果整行都在这条线的左右范围里、又都在它的同一侧，就是分子或分母，并回分数线所在的那一行。"""
    if len(rows) < 2:
        return rows

    def flat(b):
        return b[2] - b[0] >= 12 and b[2] - b[0] >= 3 * (b[3] - b[1])

    def side(b, bar):
        """这一笔在分数线的上面（-1）、下面（1），还是不在它的左右范围里或离得太远（0）。"""
        pad = 0.25 * (bar[2] - bar[0])
        # 字内的短横也会被尝试当分数线。长轴、箭杆即使中心对齐，也不能被这根短横当成分子或分母。
        if flat(b) and b[2] - b[0] >= 64 and (b[0] < bar[0] - pad or b[2] > bar[2] + pad):
            return 0
        cx, cy, by = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, (bar[1] + bar[3]) / 2
        if not bar[0] - pad <= cx <= bar[2] + pad or abs(cy - by) > 2.5 * ch:
            return 0
        return -1 if cy < by else 1

    def long_fraction(i, stroke, bar):
        # 旧的坐标轴、箭头杆也可能上下都有字。只收近水平、不折返画箭头的线。
        pts = stroke["pts"]
        dx, dy = pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]
        travel = sum(hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(pts, pts[1:]))
        if abs(dy) > abs(dx) / 8 or travel > hypot(dx, dy) + 3:
            return None
        # 初分行时线可能已和分子或分母同排。碰线的另一笔（箭头尖、竖轴、同行字）排除整条候选。
        others = [boxes[id(t)] for t in rows[i] if t is not stroke]
        upper = [b for b in others if b[3] <= bar[1]]
        lower = [b for b in others if b[1] >= bar[3]]
        if len(upper) + len(lower) != len(others):
            return None
        lo = i if upper else i - 1
        hi = i if lower else i + 1
        if lo < 0 or hi >= len(rows) or lo == hi:
            return None
        upper = upper or [boxes[id(t)] for t in rows[lo]]
        lower = lower or [boxes[id(t)] for t in rows[hi]]
        by = (bar[1] + bar[3]) / 2
        for part in (upper, lower):
            if not any(not flat(b) for b in part) or not all(
                bar[0] <= b[0] <= b[2] <= bar[2] and abs((b[1] + b[3]) / 2 - by) <= ch for b in part
            ):
                return None
        if max(b[3] for b in upper) <= bar[1] and min(b[1] for b in lower) >= bar[3]:
            return lo, hi
        return None

    letters = [boxes[id(s)] for row in rows for s in row if not flat(boxes[id(s)])]
    rows = [list(row) for row in rows]
    merged = True
    while merged and len(rows) > 1:
        merged = False
        for i, row in enumerate(rows):
            for s in row:
                bar = boxes[id(s)]
                if not flat(bar):
                    continue
                if bar[2] - bar[0] >= 64:
                    span = long_fraction(i, s, bar)
                    if span:
                        lo, hi = span
                        rows[lo:hi + 1] = [[t for part in rows[lo:hi + 1] for t in part]]
                        merged = True
                        break
                    continue
                if not ({-1, 1} <= {side(b, bar) for b in letters}):
                    continue
                for j, want in ((i - 1, -1), (i + 1, 1)):
                    if 0 <= j < len(rows) and all(side(boxes[id(t)], bar) == want for t in rows[j]):
                        lo, hi = min(i, j), max(i, j)
                        rows[lo:hi + 1] = [rows[lo] + rows[hi]]
                        merged = True
                        break
                if merged:
                    break
            if merged:
                break
    return rows


def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # 老版本 Pillow
        return ImageFont.load_default()


def sheet(cells):
    """把 [(行编号, 行图)] 顺排成一张字帖，给左侧最长的编号留够位置。"""
    if not cells:
        return None
    font = _font(20)
    label_w = max(LABEL_W, 16 + max(round(font.getlength(label)) for label, _ in cells))
    w = label_w + max(im.width for _, im in cells) + PAD
    h = sum(im.height for _, im in cells) + PAD * (len(cells) + 1)
    out = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(out)
    y = PAD
    for gid, im in cells:
        out.paste(im, (label_w, y))
        d.text((8, y + im.height / 2), gid, fill=(120, 120, 120), font=font, anchor="lm")
        y += im.height + PAD
        d.line([(8, y - PAD / 2), (w - 8, y - PAD / 2)], fill=(232, 232, 232), width=1)
    return out


def priority(groups, mine, *, text_only=False):
    """先排有字的，再排记号；各自先看还要答的红笔，同档按落笔时间从新到旧。"""
    ranked = []
    for g in groups:
        ss = mine.get(g.get("id"))
        if ss:
            mark = mark_only(ss)
            if not (text_only and mark):
                key = (mark, not prompt.asking(g), -(g.get("t0") or 0))
                ranked.append((key, g["id"], ss))
    return [(gid, ss) for _, gid, ss in sorted(ranked, key=lambda entry: entry[0])]


def pick(groups, page, mine=None):
    selected = [g for g in groups if g.get("inSel") or prompt.asking(g)]
    return priority(selected, pages.sent_groups(selected, page) if mine is None else mine)


def zoom_blocks(ranked, boxes, paper, crop_scale):
    """按最要紧的组挑连通的块；相隔很远的字不互相拉大外框。"""
    strokes = dict(ranked)
    todo = set(strokes)
    for gid, _ in ranked:
        if gid not in todo:
            continue
        block = [gid]
        todo.remove(gid)
        for member in block:
            near = [k for k in todo if pages.box_dist(boxes[member], boxes[k]) <= 300]
            block.extend(near)
            todo.difference_update(near)
        x0, y0, x1, y1 = _union([boxes[k] for k in block])
        clip = [max(paper[0], x0 - 150), max(paper[1], y0 - 150),
                min(paper[2], x1 + 150), min(paper[3], y1 + 150)]
        w, h = clip[2] - clip[0], clip[3] - clip[1]
        if min(w, h) <= 0:
            continue
        height = median(character_height(strokes[k]) for k in block)
        scale = min(2, max(.5, 44 / height), 1600 / max(w, h))
        if scale >= 1.5 * crop_scale:
            yield clip, scale


def join_chains(groups, ranked, limit=MAX_JOINS, *, layout):
    """沿版面行从左到右取候选块；名额外的块或没有可认笔画的块会断开一串。"""
    rank = {gid: i for i, (gid, _) in enumerate(ranked)}
    letters = {gid: {s["id"] for s in reading_strokes(ss)} for gid, ss in ranked}
    chains = []
    for n in range(len(layout["lines"])):
        for run in red_runs.line_runs(layout, n):
            chain = []
            for i in run:
                row = layout["rows"][i]
                allowed = letters.get(row["gid"], ())
                strokes = [s for s in row["strokes"] if s["id"] in allowed]
                if not strokes:
                    chain = []
                    continue
                if not chain or len(chain) == JOIN_MAX:
                    chain = []
                    chains.append(chain)
                chain.append((row, strokes))
    out = []
    for chain in chains:
        gids = {row["gid"] for row, _ in chain}
        if len(gids) < 2:
            continue
        refs = [row["ref"] for row, _ in chain]
        strokes = sorted((s for _, ss in chain for s in ss), key=lambda s: s.get("t0", 0))
        out.append((min(rank[g] for g in gids), refs, strokes))
    out.sort(key=lambda item: item[0])
    return [(refs, ss) for _, refs, ss in out[:limit]]


def row_cells(gid, strokes):
    rows = lines(strokes)
    for k, row in enumerate(rows, 1):
        yield (f"{gid}:{k}" if len(rows) > 1 else gid), cell(row)


def sheet_path(first, number):
    """第一张沿用旧投递的文件名，后续张保留同一个页码前缀。"""
    return first if number == 1 else first.with_stem(f"{first.stem}-{number}")


def sheet_pages(picked, max_sheets=MAX_SHEETS):
    """按优先级逐行装图。一组能完整放进剩余的字帖才收下，跨张时保留连续行号。"""
    sheets = [[]]
    used = PAD
    for gid, strokes in picked:
        pending = [[]]
        height = used
        for label, im in row_cells(gid, strokes):
            if height + im.height + PAD > SHEET_MAX_H:
                if len(sheets) + len(pending) - 1 >= max_sheets:
                    break
                pending.append([])
                height = PAD
            pending[-1].append((label, im))
            height += im.height + PAD
        else:
            # 整组在新的一张放得下，就移过去；只有组本身比一张还高时才拆开。
            if len(pending) == 2:
                first_height = sum(im.height + PAD for _, im in pending[0])
                if height + first_height <= SHEET_MAX_H:
                    pending = [[], pending[0] + pending[1]]
                    height += first_height
            sheets[-1].extend(pending[0])
            sheets.extend(pending[1:])
            used = height
        if len(sheets) == max_sheets and used + 2 * CELL_PAD + PAD > SHEET_MAX_H:
            break
    for cells in sheets:
        if cells:
            cells.sort(key=lambda c: int(c[0].split(":")[0][1:]))
            yield list(dict.fromkeys(label.split(":")[0] for label, _ in cells)), sheet(cells)
