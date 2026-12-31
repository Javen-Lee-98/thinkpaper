"""对号条（2026-12-10 乙的第 3 条）：这一次交稿哪张图上都没标上号的 g 组，每组一条——这一组连同上下约一行、左右各约
60 像素的周围内容照产品的画法重画（不带号），灰色虚线框出这组还在的笔，左栏写编号——排在 label-strips.png（第二张
label-strips-2.png）上。排法照第二轮试验（label-exp2 的 real.py card_clip_I、pack、card_order 和 make_forms.py 的
make_cards、strip_I）。

plan 只算每条的范围、比例、大小和怎么分张，不画图（第 ④ 关的工具在用户的页上数数用）；render 照同一个 plan 画，两边对得上。
几页一起交、整本检测不出对号条（那两条路照旧在消息里列出，带队暂定）。"""
import functools
import math

from PIL import Image, ImageDraw, ImageFont

import inksheet
import pages
import prompt

SIDE = 60            # 左右各留的像素
MAX_W = 1400         # 一条最宽（不算左栏）
SHEET_MAX_H = 1500   # 一张最高
PAD = 10             # 条与条之间、四边留的空
LAB_W = 64           # 左栏写编号
ZOOM = 1.6           # 单页：主图比例 × 1.6
CHAR_PX = 34         # 拼接：这一页手写字高约 34 像素（inksheet 字帖的字高）
FRAME = 2            # 虚线框外扩的像素；很扁的记号上边只扩 1，免得压住划线上面的字
SHEETS_SINGLE, SHEETS_STITCH = 2, 1
FILES = ("label-strips.png", "label-strips-2.png")
FONT_NAMES = ("arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf")  # Windows、Mac、Linux


def labelled(tile):
    """这张图上标上了号的组：要标的组（groups）里不在 label_missing 的。没记 groups 的（旧交稿的窗口图）当一个也没标上。"""
    return set(tile.get("groups") or []).difference(tile.get("label_missing") or [])


def missing_everywhere(meta):
    """这一次交稿所有图上都没标上号的 g 组（组号的列表，次序照主图、总览的 label_missing）。
    单页：主图的 label_missing 去掉窗口图、放大图上标上了的；拼接：总览的 label_missing 去掉各局部图、窗口图上标上了的
    （有定位图时去掉窗口图、定位图上标上了的，读图不标号）。
    带 P 框的组算标上了（主图上标 P 号）；整组擦光的本来就不算没标上（阶段 1）。"""
    plan = meta.get("stitch")
    if plan:
        missing, tiles = plan.get("label_missing"), plan.get("tiles") or []
        loc = prompt.locator_of(plan)
        if loc:
            # W（2026-12-16）：读图都不标号，一组也不算标上；定位图当一张图算（组单 = 定位图要标的组，没标上 = 定位图上放不下号的）
            # 照实验 wvariant.w_strips
            tiles = [t for t in tiles if t.get("file") not in loc["ranges"]] + [loc]
    else:
        missing = meta.get("label_missing")
        tiles = ([meta["window"]] if isinstance(meta.get("window"), dict) else []) + list(meta.get("zooms") or [])
    shown = set()
    for tile in tiles:
        shown |= labelled(tile)
    framed = {r.get("group") for r in meta.get("paragraphs") or [] if r.get("pid")}
    out = []
    for k in missing or []:
        if isinstance(k, str) and k.startswith("g") and k not in shown and k not in framed and k not in out:
            out.append(k)
    return out


def _num(gid):
    try:
        return int(str(gid)[1:])
    except ValueError:
        return math.inf


def order(labels):
    """还要回答的红笔（prompt.asking）在前，再按组号。"""
    return sorted(labels, key=lambda g: (not prompt.asking(g), _num(g.get("id"))))


def pack(heights, sheets_max):
    """按顺序把条叠进最多 sheets_max 张、每张不超过 SHEET_MAX_H 高；一条放不下就停，它和后面的都排不进
    （照第二轮 real.pack）。heights：[(组号, 高)]。返回 ([[组号…] 每张], [排不进的组号…])。"""
    sheets, overflow, used = [[]], [], PAD
    for gid, h0 in heights:
        h = h0 + PAD
        if overflow:
            overflow.append(gid)
            continue
        if used + h > SHEET_MAX_H:
            if len(sheets) < sheets_max and sheets[-1]:
                sheets.append([])
                used = PAD
            if used + h > SHEET_MAX_H:
                overflow.append(gid)
                continue
        sheets[-1].append(gid)
        used += h
    return [s for s in sheets if s], overflow


def plan(page, labels, crop, stitch=False):
    """对号条怎么排，不画图。labels：要进对号条的组（交稿里的组 dict：id、ids、bbox，框按还在的笔取），
    一般是 missing_everywhere 那几组；crop：主图的范围和比例（x0、y0、scale，可带 w、h）；stitch：这次交稿是拼接
    （空白本子的大页面，meta 里有 stitch）——比例按这一页手写字高定、只排一张；不是拼接时比例 = 主图比例 × 1.6、最多两张。
    返回 {"strips": [{id, clip, scale, size, frame}]（按排的先后：还要回答的红笔在前，再按组号）, "sheets": [[组号…] 每张],
    "overflow": [排不进的组号…], "height": 这一页手写字高}。这一页没有还在的笔、主图没有比例时，全都排不进。"""
    labels = order([g for g in labels if str(g.get("id", "")).startswith("g")])
    ids = [g["id"] for g in labels]
    live = [s for s in pages.ink(page) if s.get("pts") and not s.get("erasedAt")]
    scale = crop.get("scale")
    if not labels or not live or not isinstance(scale, (int, float)) or scale <= 0:
        return dict(strips=[], sheets=[], overflow=ids, height=None)
    # 条是照服务器上存的这一页重画的：和这一页对不上的组（平板上还没存到服务器、笔挪过，见 pages.sent_groups）
    # 画出来会是空框或旧样子，不进对号条，算排不进（消息里照旧列出）
    mine = pages.sent_groups(labels, page)
    h = inksheet.character_height(live)
    s0 = CHAR_PX / h if stitch else scale * ZOOM
    strips = []
    for g in labels:
        boxes = [pages.stroke_box(s) for s in mine.get(g["id"]) or []]
        if not boxes:
            continue
        l, t, r, b = functools.reduce(pages.union, boxes)
        clip = [l - SIDE / s0, t - h - 4 / s0, r + SIDE / s0, b + h + 4 / s0]
        cw, ch = clip[2] - clip[0], clip[3] - clip[1]
        sc = s0 * min(1.0, MAX_W / (cw * s0), (SHEET_MAX_H - 2 * PAD) / (ch * s0))
        # 封顶时 ceil 会因为浮点多出 1 像素（1481），那样空着的一张也放不下、后面的条全排不进：夹回上限
        size = (max(1, min(MAX_W, math.ceil(cw * sc))), max(1, min(SHEET_MAX_H - 2 * PAD, math.ceil(ch * sc))))
        px = [(l - clip[0]) * sc, (t - clip[1]) * sc, (r - clip[0]) * sc, (b - clip[1]) * sc]
        top = 1 if px[3] - px[1] < 10 else FRAME
        frame = [px[0] - FRAME, px[1] - top, px[2] + FRAME, px[3] + FRAME]
        frame = [max(1, min(size[i % 2] - 2, v)) for i, v in enumerate(frame)]
        strips.append(dict(id=g["id"], clip=clip, scale=sc, size=size, frame=frame))
    sheets, _ = pack([(st["id"], st["size"][1]) for st in strips], SHEETS_STITCH if stitch else SHEETS_SINGLE)
    placed = {k for sheet in sheets for k in sheet}
    overflow = [k for k in ids if k not in placed]  # pack 排不进的，连同和这一页对不上的组
    return dict(strips=strips, sheets=sheets, overflow=overflow, height=h)


def font(size=20):
    for name in FONT_NAMES:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return inksheet._font(size)


def dashed_rect(draw, box, color=(128, 128, 128), dash=5, gap=4):
    x0, y0, x1, y1 = box
    x = x0
    while x < x1:
        e = min(x + dash, x1)
        draw.line((x, y0, e, y0), fill=color)
        draw.line((x, y1, e, y1), fill=color)
        x += dash + gap
    y = y0
    while y < y1:
        e = min(y + dash, y1)
        draw.line((x0, y, x0, e), fill=color)
        draw.line((x1, y, x1, e), fill=color)
        y += dash + gap


def render(sp, directory, page, base_h, bg, blank):
    """照 plan 画对号条，存成 directory 里的 label-strips.png、label-strips-2.png。返回 [{"file", "groups"}]（每张一项）。
    每条用 pages.render_view 照交稿的图重画（不带号、擦掉的笔画淡），几条一起编矢量图（pages.shared_views）省时间。"""
    if not sp["sheets"]:
        return []
    by_id = {st["id"]: st for st in sp["strips"]}
    placed = [by_id[k] for sheet in sp["sheets"] for k in sheet]
    views = [(st["clip"], st["scale"], None) for st in placed]
    images = {}
    with pages.shared_views(page, base_h, bg, blank, views, submission_ink=True) as shared:
        for k, st in enumerate(placed):
            img = pages.render_view(page, base_h, bg, st["clip"], st["scale"], st["size"], blank, prepared=shared[k])
            dashed_rect(ImageDraw.Draw(img), st["frame"])
            images[st["id"]] = img
    label = font(20)
    out = []
    for n, sheet in enumerate(sp["sheets"]):
        width = LAB_W + max(images[k].width for k in sheet) + PAD
        height = PAD + sum(images[k].height + PAD for k in sheet)
        im = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(im)
        y = PAD
        for k in sheet:
            img = images[k]
            draw.text((8, y + img.height / 2), k, font=label, fill=(60, 60, 60), anchor="lm")
            im.paste(img, (LAB_W, y))
            draw.rectangle((LAB_W - 1, y - 1, LAB_W + img.width, y + img.height), outline=(215, 215, 215))
            if y > PAD:
                draw.line((4, y - PAD // 2 - 1, width - 4, y - PAD // 2 - 1), fill=(235, 235, 235))
            y += img.height + PAD
        im.save(directory / FILES[n])
        out.append({"file": FILES[n], "groups": list(sheet)})
    return out
