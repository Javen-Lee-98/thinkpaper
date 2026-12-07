"""版面：按位置把一页上的手写排成「块 → 行 → 段」（2026-11-29 用户定，见 docs/PRODUCT.md 第 2 节同日那一条）。

组（g1、g2……）是按停笔分的，只当地址用：AI 指哪一处、蓝字落在哪、读法挂在哪，都靠它，这里不动它。
但停顿说的是怎么写出来的，不是纸上最后是什么：列表的「2.」常和上一条连着写成一组，一句话常被分成几组。
这里按位置另算一层，交稿时现算，不存：

- 块：一组里按高度分出的每一行（inksheet.lines，和「g1:2」这种锚点、书写过程里的「分 N 行」是同一种分法）。只有一行的组，块就是整组。
- 行：同色、同一高度上挨着的几块，从左到右。可以跨组。
- 段：上下挨着、左边对齐、字差不多大的几行，从上到下（列表的几条、同一个括号下的几支、一段话的几行）。
  带大括号的大纲树里，第一支常和上一级的标题写在同一行上，那一行的左边是标题的左边，所以这一段里会缺第一支：
  这里说的只是「左边对齐、上下挨着」这个位置上的事实，不是「这几行是一个意思」。

时间在这里不用：先写哪块、隔了多久都不看。记号（划线、圈、箭头）不是字，不进版面（调用的人用 skip 指出哪些组是记号）。
这些数是照编的笔迹和用户已有的空白本页面（只读、只量位置）定的，暂定。
"""
from statistics import median

import inksheet
import pages

LINE_OVERLAP = .5   # 同一行：两块竖直方向重叠过半（按矮的那块算）
LINE_SHIFT = .35    # 同一行：两块中线的高度差不到这么多个字高
LINE_GAP = 1.5      # 同一行：横向空隙不到这么多个字高
RATIO = 2.2         # 字高相差不到这么多倍才算一起（和分组「同一行接着写」用的同一个数）
TALL = 1.6          # 竖得很长的一笔：高过这么多个字高（和 inksheet 分行用的同一个数）
BLOCK_GAP = 1.0     # 同一段：上下两行之间的空隙不到这么多个字高
BLOCK_OVERLAP = .6  # 同一段：上下两行最多叠这么多个字高（他的字行常叠 0.4 个字高上下：下一行的字顶到上一行的字脚；叠得更多是并排的两处）
BLOCK_ALIGN = 1.0   # 同一段：左边对齐，差不到这么多个字高。只认左边对齐的：在他的页面上（带大括号的大纲树）量过，
#                     拿「左右范围有重叠」也算，会把上一级的标题和下一级的条目、不同分支的行连成一段（2026-11-29 只读看图）
LIST_MAX = 6        # 写给 AI 的一段最多列这么多行，更长的只说头尾


def _union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _sets(n, same):
    """并查集：same(i, j) 为真的连成一类，返回各类的下标（类内、类间都按最小下标排）。"""
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            if same(i, j):
                a, b = find(i), find(j)
                if a != b:
                    parent[max(a, b)] = min(a, b)
    out = {}
    for i in range(n):
        out.setdefault(find(i), []).append(i)
    return list(out.values())


def _same_line(a, b):
    if a["red"] != b["red"] or max(a["h"], b["h"]) > RATIO * min(a["h"], b["h"]):
        return False
    A, B, h = a["core"], b["core"], max(a["h"], b["h"])
    shared = min(A[3], B[3]) - max(A[1], B[1])
    if shared < LINE_OVERLAP * min(A[3] - A[1], B[3] - B[1]) or abs(A[1] + A[3] - B[1] - B[3]) / 2 > LINE_SHIFT * h:
        return False
    return max(b["box"][0] - a["box"][2], a["box"][0] - b["box"][2]) <= LINE_GAP * h


def _stacked(up, low):
    """low 是不是紧挨在 up 下面的一行：返回上下的空隙（按字高），不是就 None。"""
    if up["red"] != low["red"] or max(up["h"], low["h"]) > RATIO * min(up["h"], low["h"]):
        return None
    A, B, h = up["core"], low["core"], max(up["h"], low["h"])
    if A[1] + A[3] >= B[1] + B[3]:
        return None
    gap = (B[1] - A[3]) / h
    if not -BLOCK_OVERLAP <= gap <= BLOCK_GAP:
        return None
    if abs(up["box"][0] - low["box"][0]) > BLOCK_ALIGN * h:
        return None
    return gap


def _stacks(lines):
    """段：一行一行往下接。每一行只认离它最近的那一行上邻、最近的那一行下邻，两边互相认才接上——并排的两处、
    一行下面岔出的两支不会连成一片。返回各段里行的下标（从上到下）。"""
    up, down = {}, {}
    for i, a in enumerate(lines):
        for j, b in enumerate(lines):
            gap = _stacked(a, b) if i != j else None
            if gap is None:
                continue
            if i not in down or gap < down[i][0]:
                down[i] = (gap, j)
            if j not in up or gap < up[j][0]:
                up[j] = (gap, i)
    nxt = {i: j for i, (_, j) in down.items() if up.get(j, (0, None))[1] == i}
    heads = [i for i in range(len(lines)) if i not in nxt.values()]
    out = []
    for i in heads:
        chain = [i]
        while chain[-1] in nxt:
            chain.append(nxt[chain[-1]])
        out.append(chain)
    return out


def build(groups, strokes, skip=(), scale=None):
    """groups：这一页的组（要 id、red）；strokes：{组号: 没擦掉的笔}；skip：记号组（不进版面）；scale：{组号: 那一带的字高}，
    不给就按这一组自己的笔估。返回：
    rows：[{ref, gid, box, red, h, strokes, line}]，ref 是「g3」或「g1:2」；
    lines：[{rows: [块的下标，从左到右], box, red, h, block, no}]，no 是它在段里第几行（从 1 起）；
    blocks：[{lines: [行的下标，从上到下], box, red}]。lines、blocks 各自从上到下排。"""
    rows = []
    for g in groups:
        gid = g.get("id") if isinstance(g, dict) else None
        ss = [s for s in strokes.get(gid) or [] if s.get("pts")]
        if not ss or gid in skip:
            continue
        parts = inksheet.lines(ss) or [ss]
        h = (scale or {}).get(gid) or inksheet.character_height(ss)
        for k, part in enumerate(parts, 1):
            boxes = [pages.stroke_box(s) for s in part]
            # 竖得很长的一笔（括号、竖线）把这一块的外框撑高，会把上下两行都够着：量高度时不算它
            core = [b for b in boxes if b[3] - b[1] <= TALL * h] or boxes
            rows.append({"ref": f"{gid}:{k}" if len(parts) > 1 else gid, "gid": gid, "red": bool(g.get("red")), "h": h,
                         "box": _union(boxes), "core": _union(core), "strokes": part})
    lines = []
    for members in _sets(len(rows), lambda i, j: _same_line(rows[i], rows[j])):
        members.sort(key=lambda i: rows[i]["box"][0])
        lines.append({"rows": members, "box": _union([rows[i]["box"] for i in members]), "red": rows[members[0]]["red"],
                      "core": _union([rows[i]["core"] for i in members]), "h": median(rows[i]["h"] for i in members)})
    lines.sort(key=lambda ln: (ln["core"][1] + ln["core"][3], ln["box"][0]))
    for n, ln in enumerate(lines):
        for i in ln["rows"]:
            rows[i]["line"] = n
    blocks = []
    for members in _stacks(lines):
        blocks.append({"lines": members, "box": _union([lines[i]["box"] for i in members]), "red": lines[members[0]]["red"]})
    blocks.sort(key=lambda b: (b["box"][1], b["box"][0]))
    for n, b in enumerate(blocks):
        for no, i in enumerate(b["lines"], 1):
            lines[i].update(block=n, no=no)
    return {"rows": rows, "lines": lines, "blocks": blocks}


def line_text(layout, n):
    """一行写成「g1:3+g2:1」：从左到右，同一行的几块用 + 连。"""
    return "+".join(layout["rows"][i]["ref"] for i in layout["lines"][n]["rows"])


def block_text(layout, n):
    """一段写成「g1:1 / g1:2 / g1:3+g2:1」：从上到下，换行用 /。太长（超过 LIST_MAX 行）只写头尾。"""
    ids = layout["blocks"][n]["lines"]
    if len(ids) > LIST_MAX:
        return f"{line_text(layout, ids[0])} / …… / {line_text(layout, ids[-1])}"
    return " / ".join(line_text(layout, i) for i in ids)
