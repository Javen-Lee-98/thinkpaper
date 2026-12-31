"""定位图（locator.png）：拼接时读图都不标号，另给一张标号的图，让 AI 把不标号的读图对回组号。

照 2026-12-16 黑字那批实验里 C2、W 用的 locator.py 原样搬来（用户 12-16 点了「照 W 修」）；画法一像素不改，只去掉了
实验里量号压笔用的 keep 参数，字体在找不到 arialbd.ttf 的机器上（Mac、Linux）退回产品里已有的取字体的办法。

画法：
- 底：这块地方照服务的画法画两遍——全部内容（笔、蓝字、底图）淡到 FADE，要标的那些组的笔（ink_ids）全浓度，两张取更深的；
- 每组一个紫色 1 像素细框（组的外框外扩 3 像素）；
- 号是紫底白字的圆角小条，贴在组的左端、竖直居中；放不下就按 PILL_STEPS 的次序就近挪（先上下、再左右），
  号和号、号和范围的名字互相让开；挪遍了也放不下的不画，算没标上；
- 可选：别的图的范围（ranges，比如各读图）画成灰色 2 像素框，左上角写名字（文件名）；
  给了 range_colors 时一张一个颜色、3 像素框，名字写在同色的名牌上（白字），名牌贴在框的左上角
  （框上边外面放得下就放外面，不然放里面），几个框叠在一起时按颜色分得清哪个名字是哪一框的。
- 可选：avoid_ink——号照 PILL_STEPS 的次序找位置时，先挑不压要标的那些组的笔（全浓度那层的深色像素）的；
  都压的话挑压得最少的（平了取次序在前的）。号离开了自己那组的紫框（隔 2 像素以上）时，从号到紫框画一条 1 像素的紫色引线。
  不给时取第一个空位（号贴在组的左端，常压住头一个字）。

坐标都是页面坐标；像素 = (页面坐标 - clip 左上) × scale。
"""
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

import inksheet
import pages

PURPLE = (120, 60, 170)
FADE = 0.18
RANGE = (95, 95, 95)
PILL_FONT, PILL_SIZE, PILL_H = "arialbd.ttf", 15, 19
NAME_FONT, NAME_SIZE = "arialbd.ttf", 13
PILL_STEPS = sorted(((k, j) for k in range(-3, 7) for j in (-1, 0, 1)),
                    key=lambda kj: (abs(kj[0]) + abs(kj[1]), abs(kj[0]), kj[1], -kj[0]))
MAX_EDGE = 1600
# 范围框的颜色：避开号的紫色和红笔的红色，白字在上面看得清（Okabe-Ito 一类的深色）
RANGE_COLORS = ((0, 114, 178), (0, 140, 100), (190, 110, 0), (80, 80, 80), (0, 130, 150), (120, 120, 0), (40, 60, 140),
                (150, 80, 40))


def _font(name, size):
    # Windows 上照实验用 arialbd.ttf（复现要逐字节一样）；别的系统没有这个文件时退回字帖用的字体（inksheet._font），不报错。
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return inksheet._font(size)


def fit_scale(clip, max_edge=MAX_EDGE, max_scale=1.0):
    """按能放下的比例：长边不超过 max_edge 像素，也不放大到超过 max_scale。"""
    return min(max_scale, max_edge / max(clip[2] - clip[0], clip[3] - clip[1]))


def rint(v):
    return math.floor(v + .5)


def to_px(box, clip, scale):
    return [(box[0] - clip[0]) * scale, (box[1] - clip[1]) * scale, (box[2] - clip[0]) * scale, (box[3] - clip[1]) * scale]


def _render(page, path, base_h, bg, clip, scale, size, blank, ink_ids):
    pages.render_page(page, str(path), base_h, bg, (), scale, clip, blank=blank, zoom=True, ink_ids=ink_ids,
                      pixel_size=size)
    with Image.open(path) as im:
        out = im.convert("RGB")
    Path(path).unlink()
    return out


def draw_locator(page, base_h, bg, clip, scale, boxes, out_path, *, ranges=(), ink_ids=None, blank=True, fade=FADE,
                 range_colors=None, avoid_ink=False):
    """画一张定位图存到 out_path。

    page：页 JSON；base_h、bg：底图（空白本子 bg 为 None）；clip：页面坐标 [x0, y0, x1, y1]；scale：像素 / 页面单位；
    boxes：{组号: 页面坐标外框}，按要标的次序（号按这个次序占位置）；ranges：[(名字, 页面坐标框)]；
    ink_ids：全浓度画的笔号（None：全部笔都全浓度）；blank：照服务画空白本子的画法。
    返回 {size, labeled: [组号], missing: [组号], pills: {组号: [左, 上, 右, 下]}, ranges: [(名字, 像素框)]}。"""
    out_path = Path(out_path)
    w, h = clip[2] - clip[0], clip[3] - clip[1]
    size = (max(1, math.ceil(w * scale)), max(1, math.ceil(h * scale)))
    clean = _render(page, out_path.with_name("_loc-clean.png"), base_h, bg, clip, scale, size, blank, None)
    ink_page = dict(page, ai=[])  # 只要笔：蓝字、AI 放的图不进全浓度那一层
    ink = _render(ink_page, out_path.with_name("_loc-ink.png"), base_h, None, clip, scale, size, True, ink_ids)
    faded = clean.point(lambda v: 255 - rint((255 - v) * fade))
    img = ImageChops.darker(faded, ink)
    d = ImageDraw.Draw(img)
    W, H = img.size
    taken = []

    range_px = []
    name_font = _font(NAME_FONT, NAME_SIZE)
    colors = []
    for i, (name, box) in enumerate(ranges):
        l, t, r, b = to_px(box, clip, scale)
        l, t, r, b = max(0, math.floor(l)), max(0, math.floor(t)), min(W - 1, math.ceil(r)), min(H - 1, math.ceil(b))
        color = range_colors[i % len(range_colors)] if range_colors else RANGE
        d.rectangle((l, t, r, b), outline=color, width=3 if range_colors else 2)
        range_px.append((name, [l, t, r, b]))
        colors.append(color)
    for (name, (l, t, r, b)), color in zip(range_px, colors):
        tw, th = math.ceil(d.textlength(name, font=name_font)) + 6, NAME_SIZE + 5
        if range_colors:
            # 名牌贴着框的左上角：上边外面放得下（不出图、不压别的名牌）就放外面，不然放里面；再不行往右挪、往下挪
            spots = [(l, t - th)] if t - th >= 0 else []
            spots += [(l + 3, t + 3)]
            x, y = next(((sx, sy) for sx, sy in spots if not any(
                sx < bx1 and sx + tw > bx0 and sy < by1 and sy + th > by0 for bx0, by0, bx1, by1 in taken)), spots[-1])
            while any(x < bx1 and x + tw > bx0 and y < by1 and y + th > by0 for bx0, by0, bx1, by1 in taken) and y + th < H:
                y += th
            d.rectangle((x, y, x + tw - 1, y + th - 1), fill=color)
            d.text((x + 3, y + th / 2), name, font=name_font, fill="white", anchor="lm")
        else:
            x, y = l + 3, t + 3
            while any(x < bx1 and x + tw > bx0 and y < by1 and y + th > by0 for bx0, by0, bx1, by1 in taken) and y + th < H:
                y += th
            d.rectangle((x, y, x + tw - 1, y + th - 1), fill="white")
            d.text((x + 3, y + th / 2), name, font=name_font, fill=RANGE, anchor="lm")
        taken.append((x, y, x + tw, y + th))

    px = {gid: to_px(box, clip, scale) for gid, box in boxes.items()}
    for gid, (l, t, r, b) in px.items():
        d.rectangle((math.floor(l) - 3, math.floor(t) - 3, math.ceil(r) + 3, math.ceil(b) + 3), outline=PURPLE, width=1)
    pill = _font(PILL_FONT, PILL_SIZE)
    th = PILL_H
    placed, missing = {}, []
    sat = None
    if avoid_ink:
        dark = (np.asarray(ink.convert("L")) < 196).astype(np.int32)
        sat = np.zeros((H + 1, W + 1), dtype=np.int64)
        sat[1:, 1:] = dark.cumsum(0).cumsum(1)

    def inked(x, y, tw):
        return int(sat[y + th, x + tw] - sat[y, x + tw] - sat[y + th, x] + sat[y, x])
    for gid, (l, t, r, b) in px.items():
        tw = math.ceil(d.textlength(gid, font=pill)) + 10
        x0, y0 = math.floor(l) - 2, rint((t + b) / 2 - th / 2)

        def free(x, y):
            return not any(x < bx1 and x + tw > bx0 and y < by1 and y + th > by0 for bx0, by0, bx1, by1 in taken)

        best = None
        least = None
        for k, j in PILL_STEPS:
            x = max(0, min(W - tw, x0 + k * (tw + 2)))
            y = max(0, min(H - th, y0 + j * (th + 2)))
            if not free(x, y):
                continue
            if sat is None:
                best = (x, y)
                break
            n = inked(x, y, tw)
            if least is None or n < least:
                best, least = (x, y), n
            if n == 0:
                break
        if best is None:
            missing.append(gid)
            continue
        x, y = best
        taken.append((x, y, x + tw, y + th))
        placed[gid] = [x, y, x + tw - 1, y + th - 1]
    if avoid_ink:
        for gid, (x, y, x1, y1) in placed.items():
            l, t, r, b = px[gid]
            fl, ft, fr, fb = math.floor(l) - 3, math.floor(t) - 3, math.ceil(r) + 3, math.ceil(b) + 3
            # 号的外框到紫框的最近点；隔开 2 像素以上才画引线
            cx, cy = min(max((x + x1) / 2, fl), fr), min(max((y + y1) / 2, ft), fb)
            ax, ay = min(max(cx, x), x1), min(max(cy, y), y1)
            if max(abs(ax - cx), abs(ay - cy)) > 2:
                d.line((ax, ay, cx, cy), fill=PURPLE, width=1)
    for gid, (x, y, x1, y1) in placed.items():
        d.rounded_rectangle((x, y, x1, y1), radius=8, fill=PURPLE)
        d.text((x + 5, y + th / 2), gid, font=pill, fill="white", anchor="lm")
    img.save(out_path)
    return dict(size=list(img.size), labeled=list(placed), missing=missing, pills=placed, ranges=range_px,
                colors=[list(c) for c in colors])
