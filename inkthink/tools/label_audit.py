"""只读比较投递的 crop.jpg 两种组号放法。输出只有编号、长度和统计量。"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import label_room
import pages


def unavailable(reason):
    return {"状态": "不可计算", "原因": reason}


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def audit_ink(strokes, crop):
    # 独立重画有线宽的笔迹。用四倍采样保留缩小后不足一像素的笔和圆端。
    samples = 4
    mask = Image.new("L", (crop["w"] * samples, crop["h"] * samples))
    draw = ImageDraw.Draw(mask)
    for s in strokes:
        if s.get("erasedAt"):
            continue
        points = s["pts"]
        for i, b in enumerate(points):
            if i == 0 and len(points) > 1:
                continue
            a = points[max(i - 1, 0)]
            pressure = (a[2] + b[2]) / 2 or .5
            radius = (1 + s.get("w", 2.1) * crop["scale"] * (.45 + .9 * pressure) / 2) * samples
            ax, ay, bx, by = [v * samples for v in label_room.pixels([*a[:2], *b[:2]], crop)]
            draw.line((ax, ay, bx, by), fill=255, width=max(1, round(2 * radius)))
            for x, y in ((ax, ay), (bx, by)):
                draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=255)
    return mask.resize((crop["w"], crop["h"]), Image.Resampling.BOX)


def old_boxes(groups, crop, size, raw_boxes):
    # 平板原来按页面边缘夹住白底，旧投递没有存设备字体字宽，用本机同字号粗体复算。
    scale = crop["scale"]
    left, top, right, bottom = label_room.pixels(
        [size.get("x0", 0), size.get("y0", 0), size.get("tw", size["w"]+size["margin"]), size["h"]], crop)
    boxes = []
    for g in groups:
        x, y = label_room.pixels(raw_boxes.get(g["id"], g["bbox"]), crop)[:2]
        w = pages.label_font().getlength(g["id"]) + 4
        x = max(left, min(right-w, x))
        y = max(top+15, min(bottom, y-1))
        box = [max(0, math.floor(x)), max(0, math.floor(y-14)),
               min(crop["w"]-1, math.ceil(x+w)-1), min(crop["h"]-1, math.ceil(y+1)-1)]
        if box[0] <= box[2] and box[1] <= box[3]:
            boxes.append(box)
    return boxes


def metrics(boxes, count, mask):
    pairs = sum(a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]
                for i, a in enumerate(boxes) for b in boxes[:i])
    stats = {"尝试组数": count, "已标": len(boxes), "因放不下未标": count-len(boxes), "组号重叠对数": pairs}
    if mask is None:
        stats["压笔组数"] = stats["压笔占比"] = unavailable("缺少匹配的投递笔迹")
    else:
        hits = sum(mask.crop((l,t,r+1,b+1)).getbbox() is not None for l,t,r,b in boxes)
        stats.update(压笔组数=hits, 压笔占比=hits/len(boxes) if boxes else unavailable("没有已标组"))
    return stats


def stroke_snapshot(meta, page):
    # 同一本后来可能再写、再擦。用本轮每组的笔迹 ID、外框和擦除数核对。
    strokes = {s.get("id"): s for s in page.get("strokes", []) if s.get("pts")}
    selected, raw_boxes = [], {}
    legacy = None
    for g in meta["groups"]:
        ids = g.get("ids")
        if not ids:
            if legacy is None:
                at = meta.get("now") or math.inf
                rows = pages._cluster([s for s in strokes.values() if s.get("t0", 0) <= at])
                legacy = {f"g{i}": row for i, row in enumerate(rows, 1)}
            row = legacy.get(g["id"])
            if row and row["t0"] == g.get("t0") and len(row["strokes"]) == g.get("n"):
                ids = [s["id"] for s in row["strokes"]]
        if not ids or any(k not in strokes for k in ids):
            return None
        row = [strokes[k] for k in ids]
        box = pages.stroke_box(row[0])
        for s in row[1:]:
            box = pages.union(box, pages.stroke_box(s))
        if any(abs(a-b) > 1 for a,b in zip(box,g["bbox"])):
            return None
        raw_boxes[g["id"]] = box
        row = [dict(s, erasedAt=None) if (s.get("erasedAt") or 0) > (meta.get("now") or math.inf) else s for s in row]
        if sum(bool(s.get("erasedAt")) for s in row) != (g.get("erased") or 0):
            return None
        selected.extend(row)
    original = (meta.get("reader_context") or {}).get("ai")
    ai = original if original is not None else [a for a in page.get("ai", []) if a.get("t",0) <= (meta.get("now") or math.inf)]
    return dict(strokes=selected, ai=ai, raw_boxes=raw_boxes, mg=page.get("mg"))


def geometry(meta, inputs, size):
    crop = label_room.image_crop(meta)
    if size:
        crop["w"], crop["h"] = size
    if not all(isinstance(crop.get(k), (int,float)) for k in ("x0","y0","scale","w","h")) or min(crop["scale"],crop["w"],crop["h"]) <= 0:
        return dict.fromkeys(("旧画法","新画法"), unavailable("缺少截图范围、比例或尺寸"))
    groups = meta.get("groups")
    if not isinstance(groups, list) or any(not g.get("bbox") for g in groups):
        return dict.fromkeys(("旧画法","新画法"), unavailable("缺少投递分组或外框"))
    matches = [s for p in inputs if (s := stroke_snapshot(meta,p)) is not None]
    snapshot = matches[0] if len(matches) == 1 else None
    mask = audit_ink(snapshot["strokes"], crop) if snapshot is not None else None
    old_groups = [g for g in groups if g.get("inSel",True)]
    new_groups = old_groups if meta.get("only") or meta.get("snapshot") else groups
    paper = dict(meta.get("page_size") or {})
    if snapshot and "tw" not in paper and "w" in paper and "margin" in paper:
        fixed = meta.get("nb", "").startswith(("book:", "board"))
        w = paper["w"]
        has_margin = (not fixed or snapshot["mg"] or any(b[2] > w for b in snapshot["raw_boxes"].values())
                      or any((a.get("lay") or {}).get("x", 0) >= w-1 or (pages.badge_at(a) or (0,0))[0] > w
                             for a in snapshot["ai"]))
        paper["tw"] = w + (paper["margin"] if has_margin else 0)
    raw_boxes = snapshot["raw_boxes"] if snapshot else {}
    if all(k in paper for k in ("w", "margin", "h")):
        old = metrics(old_boxes(old_groups, crop, paper, raw_boxes), len(old_groups), mask)
        if old["已标"] < len(old_groups):
            old["旧编号完全在裁框外"] = len(old_groups) - old["已标"]
    else:
        reason = unavailable("缺少旧画法夹住白底所用的页面尺寸")
        old = dict.fromkeys(("压笔组数", "压笔占比", "组号重叠对数"), reason)
        old["尝试组数"] = len(old_groups)
    old["因放不下未标"] = 0
    if snapshot is None:
        new = unavailable("多个页面都匹配" if len(matches)>1 else "缺少匹配的投递笔迹")
        if isinstance(meta.get("label_missing"), list):
            eligible = {g["id"] for g in new_groups}
            missing = eligible.intersection(meta["label_missing"])
            new = {"尝试组数": len(eligible), "已标": len(eligible) - len(missing), "因放不下未标": len(missing),
                   "组号重叠对数": new, "压笔组数": new, "压笔占比": new}
    else:
        boxes = pages.label_obstacles(snapshot)
        marks = [v for v in meta.get("verdicts", []) if v.get("bbox")]
        placed = label_room.layout(new_groups+marks, snapshot["strokes"], boxes, crop)
        new = metrics([p["box"] for p in placed if p["id"].startswith("g")], len(new_groups), mask)
    return {"旧画法": old, "新画法": new}


def reading_rows(meta, inputs):
    # req 是投递编号。更正后的条目要追到第一次更正前的原读法。
    by_group = {}
    sid = meta["id"]
    groups = {g["id"]: g for g in meta.get("groups") or [] if not meta.get("only") or g.get("inSel")}
    for page in inputs:
        for r in page.get("reads", []):
            if r.get("req") != sid:
                continue
            m = re.fullmatch(r"g?(\d+)(?::(\d+))?", str(r.get("anchor","")))
            if not m or "g"+m[1] not in groups:
                continue
            text, fix = r.get("text"), r.get("fix")
            while isinstance(fix, dict):
                text, fix = fix.get("guess"), fix.get("previous")
            if text:
                parts = by_group.setdefault("g"+m[1], {})
                part = int(m[2] or 0)
                if part not in parts or parts[part][0] < r.get("t",0):
                    parts[part] = (r.get("t",0), text)
    results = []
    for gid, parts in by_group.items():
        text = parts[0][1] if 0 in parts else "".join(parts[k][1] for k in sorted(parts))
        g = groups[gid]
        reco = g.get("reco") or []
        # 两路都在时固定用首选手写识别，缺失才用 OCR，避免挑更像 AI 的一路抬高结果。
        win = reco[0] if isinstance(reco, list) and reco else reco
        a = "".join(text.split())
        scores = {}
        for source, value in (("reco", win), ("ocr", g.get("ocr"))):
            if not a or not isinstance(value, str):
                continue
            b = "".join(value.split())
            if b:
                score = sum((Counter(a) & Counter(b)).values()) / max(len(a), len(b))
                scores[source] = dict(投递=sid, 组号=gid, 字符重合率=score, AI字数=len(a), 电脑字数=len(b))
        if scores:
            results.append(scores)
    return results


def score_summary(rows):
    if not rows:
        return unavailable("缺少对应投递的 AI 读法或该组电脑识别")
    values = [r["字符重合率"] for r in rows]
    return {"组数": len(rows), "中位数": median(values), "低于0.3占比": sum(v<.3 for v in values)/len(values),
            "最低10条": sorted(rows, key=lambda r:r["字符重合率"])[:10]}


def distribution(rows):
    if not rows:
        return unavailable("缺少对应投递的 AI 读法或该组电脑识别")
    summary = score_summary([r.get("reco") or r["ocr"] for r in rows])
    summary["分识别器"] = {key: score_summary([r[key] for r in rows if key in r]) for key in ("reco", "ocr")}
    return summary


def audit(directories, page_files):
    inputs = [load_json(p) for p in dict.fromkeys(p.resolve() for p in page_files if p.is_file())]
    results, readings, seen = [], [], set()
    for d in directories:
        if not (d/"meta.json").is_file():
            results.append(unavailable("缺少 meta.json"))
            continue
        meta = load_json(d/"meta.json")
        sid = meta.setdefault("id", d.name)
        if sid in seen:
            continue
        seen.add(sid)
        size = None
        if (d/"crop.jpg").is_file():
            with Image.open(d/"crop.jpg") as im:
                size = im.size
        geo = geometry(meta, inputs, size)
        rows = reading_rows(meta, inputs)
        readings.extend(rows)
        results.append(dict(投递=sid, **geo, 本轮读法=distribution(rows)))
    return {"图像": "crop.jpg", "压笔占比口径": "压笔组号数 / 已标组号数，笔迹外扩 1 像素；旧字宽按本机 13 像素粗体估算",
            "读法口径": "去空白后的共有字符数（含重复）/ 较长读法字数；总体取 reco 首选，缺失用 ocr",
            "投递统计": results, "历史读法合计（两种画法共用一次观测）": distribution(readings)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("submissions", nargs="+", type=Path)
    parser.add_argument("--page", action="append", default=[], type=Path)
    parser.add_argument("--out-dir", type=Path)
    args = parser.parse_args(argv)
    if args.out_dir:
        root = args.out_dir.resolve()
        protected = [d.resolve() for d in args.submissions]
        protected += [d.parent.parent for d in list(protected) if d.parent.name == "submissions"]
        protected += [a for p in args.page for a in p.resolve().parents if a.name.lower() == "data"]
        if any(root.is_relative_to(d) for d in protected):
            parser.error("输出目录须在输入数据目录之外")
    result = json.dumps(audit(args.submissions,args.page), ensure_ascii=False, indent=2)
    if args.out_dir:
        root.mkdir(parents=True, exist_ok=True)
        with (root/"label_audit.json").open("x", encoding="utf-8", newline="\n") as f:
            f.write(result+"\n")
    else:
        print(result)


if __name__ == "__main__":
    main()
