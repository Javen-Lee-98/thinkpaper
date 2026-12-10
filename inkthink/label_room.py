"""交给 AI 的图上的编号。坐标以截图左上角为原点，框含两端像素。"""
import math

from PIL import Image, ImageDraw

HEIGHT = 16


def image_crop(meta):
    # crop 的一位小数留给历史回写协议；sel 保存了平板画截图时实际用的裁框。
    crop = dict(meta.get("crop") or {})
    sel = meta.get("sel") or {}
    axes = ("x0", "y0", "x1", "y1")
    if all(isinstance(sel.get(k), (int, float)) and isinstance(crop.get(k), (int, float))
           and abs(sel[k] - crop[k]) <= .050001 for k in axes):
        crop.update({k: sel[k] for k in axes})
    return crop


def pixels(box, crop):
    return [(v - crop["x0" if i % 2 == 0 else "y0"]) * crop["scale"] for i, v in enumerate(box)]


def ink_mask(strokes, crop):
    mask = Image.new("L", (crop["w"], crop["h"]))
    draw = ImageDraw.Draw(mask)
    scale = crop["scale"]
    for st in strokes:
        pts = st.get("pts")
        if st.get("erasedAt") or not pts:
            continue
        # 两端画笔的轻重算法略有不同。取这笔最大线宽，并在轮廓外留一像素。
        pressure = max((p[2] or .5) if len(p) > 2 else .5 for p in pts)
        r = 1 + scale * st.get("w", 2.1) * max(.6 if len(pts) == 1 else 0, (.45 + .9 * pressure) / 2)
        xy = [((p[0] - crop["x0"]) * scale, (p[1] - crop["y0"]) * scale) for p in pts]
        xs, ys = zip(*xy)
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        if x1+r < 0 or y1+r < 0 or x0-r >= mask.width or y0-r >= mask.height:
            continue
        if min(x1-x0, y1-y0) <= 2:
            # 缩小后不到两个像素宽的笔，用外包络一次填完。
            draw.rectangle((math.floor(x0-r), math.floor(y0-r), math.ceil(x1+r), math.ceil(y1+r)), fill=1)
            continue
        for (ax, ay), (bx, by) in zip(xy, xy[1:]):
            if ay > by:
                ax, ay, bx, by = bx, by, ax, ay
            lo, hi = max(0, math.floor(ay-r)), min(mask.height-1, math.ceil(by+r))
            if by-ay <= 2 or abs(ax-bx) <= 2:
                if lo <= hi:
                    draw.rectangle((math.floor(min(ax,bx)-r), lo, math.ceil(max(ax,bx)+r), hi), fill=1)
                continue
            slope = (bx-ax)/(by-ay)
            for y in range(lo, hi+1):
                a = ax + max(0, min(by-ay, y-1-r-ay)) * slope
                b = ax + max(0, min(by-ay, y+1+r-ay)) * slope
                draw.line((math.floor(min(a,b)-r), y, math.ceil(max(a,b)+r), y), fill=1)
    return mask


def candidates(box, w, h, width, height):
    l, t, r, b = box
    # 很长的线可能只有中段在图内；沿边试两端和中点。
    xs = [max(0, min(width-w, x)) for x in (l, (l+r-w)//2, r-w+1)]
    ys = [max(0, min(height-h, y)) for y in (t, (t+b-h)//2, b-h+1)]
    for gap in (2, 8, 16, 24, 32, 40, 48):
        diagonal = math.floor(gap / math.sqrt(2))
        yield l-w+1-diagonal, t-h+1-diagonal
        for y in ys:
            yield l-w+1-gap, y
        for x in xs:
            yield x, t-h+1-gap
        for y in ys:
            yield r+gap, y
        for x in xs:
            yield x, b+gap


def leader(rect, box):
    l, t, r, b = rect
    x0, y0, x1, y1 = box
    best = None
    for x, y in ((x0,y0), (x1,y0), (x0,y1), (x1,y1)):
        ax, ay = max(l,min(r,x)), max(t,min(b,y))
        dist = (ax-x)**2 + (ay-y)**2
        if best is None or dist < best[0]:
            best = dist, [ax, ay, x, y]
    return best[1]


def crossing_length(line, ink):
    ax, ay, bx, by = line
    dx, dy = bx - ax, by - ay
    count = max(abs(dx), abs(dy))
    hits = 0
    for i in range(1, count + 1):
        x = math.floor(ax + dx * i / count + .5)
        y = math.floor(ay + dy * i / count + .5)
        if not (0 <= x < ink.width and 0 <= y < ink.height):
            break
        hits += ink.getpixel((x, y))
    # 细到千分之一像素就视作同分，两个运行时的浮点尾数不会打破候选顺序。
    return math.floor(hits * math.hypot(dx, dy) * 1024 / count + .5)


def layout(groups, strokes, blue, crop, paragraph_mask=None, printed=None):
    # printed：文档页上 g 号还要让开的像素（印刷字等，0/1 的 L 图，和截图一样大）；s 号、P 号不管它（P 号看 paragraph_mask）。
    # 平板的 label_room.js 没有这个参数：文档页上的号只由服务画。
    if not groups:
        return []
    ink = ink_mask(strokes, crop)
    occupied = ink.copy()
    draw = ImageDraw.Draw(occupied)
    width, height = ink.size
    for box in blue:
        l,t,r,b = pixels(box, crop)
        # 和平板的 fill 一样先夹到图里，反过来的框（旧批注存坏了的宽度是负数，真实的一页上就有）跳过，不能让整次交稿报错。
        l, r = max(0, math.floor(l)), min(width - 1, math.ceil(r))
        t, b = max(0, math.floor(t)), min(height - 1, math.ceil(b))
        if l > r or t > b:
            continue
        draw.rectangle((l, t, r, b), fill=1)
    placed = []
    for g in groups:
        # 两边都用相同的字框，不让平台字体度量决定放不放得下。
        w = 8 * len(g["id"]) + 4
        box = [math.floor(v+.5) for v in pixels(g["bbox"], crop)]
        seen = set()
        best = None
        for x,y in candidates(box, w, HEIGHT, width, height):
            if (x,y) in seen or x < 0 or y < 0 or x+w > width or y+HEIGHT > height:
                continue
            seen.add((x,y))
            if occupied.crop((x,y,x+w,y+HEIGHT)).getbbox():
                continue
            if paragraph_mask is not None and g["id"].startswith("P") and paragraph_mask.crop((x,y,x+w,y+HEIGHT)).getbbox():
                continue
            if printed is not None and g["id"].startswith("g") and printed.crop((x,y,x+w,y+HEIGHT)).getbbox():
                continue
            rect = [x,y,x+w-1,y+HEIGHT-1]
            distance = math.hypot(max(box[0] - rect[2], x - box[2], 0), max(box[1] - rect[3], y - box[3], 0))
            if distance > 3 * HEIGHT:
                continue
            line = leader(rect, box) if distance > 4 else None
            cost = crossing_length(line, ink) if line else 0
            if best is None or cost < best[0]:
                best = cost, rect, line
            if cost == 0:
                break
        if best:
            _, rect, line = best
            placed.append(dict(id=g["id"], box=rect, line=line))
            draw.rectangle(tuple(rect), fill=1)
    return placed
