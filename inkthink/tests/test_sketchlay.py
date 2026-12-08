"""sketchlay：示意图只给结构，排版在这里算。"""
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sketchlay as L  # noqa: E402


def nodes_of(r):
    return {s["text"]: s for s in r["shapes"] if s["type"] in ("rect", "ellipse") and s.get("text") and not s.get("dash")}


def box(s):
    if s["type"] == "ellipse":
        return (s["cx"] - s["rx"], s["cy"] - s["ry"], s["cx"] + s["rx"], s["cy"] + s["ry"])
    return (s["x"], s["y"], s["x"] + s["w"], s["y"] + s["h"])


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def chain(names, labels=None, **kw):
    """一条链 names[0] → names[1] → …；labels：第几条连线上写什么字。"""
    edges = [{"from": a, "to": b} for a, b in zip(names, names[1:])]
    for i, t in (labels or {}).items():
        edges[i]["text"] = t
    return dict({"nodes": names, "edges": edges}, **kw)


EIGHT = ["提出问题", "查阅文献", "建立模型", "推导公式", "数值仿真", "搭建实验", "对比结果", "写成论文"]


def on_tablet(r, page_w):
    """照平板 app.js buildSketch 的缩法，把排好的图画到 S.W = page_w 的页上（还没让位、没缩字的样子）。
    k = clamp(((S.W − 96) × 0.8) / w, 0.3, 2)，字号 clamp(20·√k, 14, 34)，框和线乘 k；字宽用 sketchlay.text_w 估，
    平板量字时多加 2。连线上的字放在 label_spot 的第一处（平板先试的那一处），字的框高 1.2 个字。
    返回 k、字号、[(节点形状, 平板上的框, 字宽)]、[(连线上的字, 字的框)]、[(分组名, 字的框)]，坐标是图左上角起的平板像素。"""
    k = min(2.0, max(0.3, (page_w - 96) * 0.8 / r["w"]))
    fs = min(34.0, max(14.0, 20 * math.sqrt(k)))
    nodes, edge_labels, titles = [], [], []
    for s in r["shapes"]:
        if s["type"] in ("rect", "ellipse") and s.get("text"):
            nodes.append((s, [v * k for v in box(s)], L.text_w(s["text"], fs) + 2))
        elif s["type"] == "text":
            w = L.text_w(s["text"], fs) + 2
            titles.append((s["text"], [s["x"] * k, s["y"] * k - 0.6 * fs, s["x"] * k + w, s["y"] * k + 0.6 * fs]))
        elif s.get("text"):
            w, h = L.text_w(s["text"], fs) + 2, 1.2 * fs
            cx, cy = L.label_spot({"type": s["type"], "pts": [[p[0] * k, p[1] * k] for p in s["pts"]]}, w, h, 4)
            edge_labels.append((s["text"], [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]))
    return k, fs, nodes, edge_labels, titles


def drawn(s):
    """连线在平板上画出来经过的点（不算抖）：折线每段取 24 个点；曲线照 app.js 的 smoothPath（Catmull-Rom 转三次贝塞尔）取点。"""
    p, out = s["pts"], []
    for i in range(len(p) - 1):
        a, b = p[i], p[i + 1]
        if s["type"] == "curve":
            z, w = p[i - 1] if i else a, p[i + 2] if i + 2 < len(p) else b
            c1 = [a[d] + (b[d] - z[d]) / 6 for d in (0, 1)]
            c2 = [b[d] - (w[d] - a[d]) / 6 for d in (0, 1)]
            f = lambda t, d: (1 - t) ** 3 * a[d] + 3 * (1 - t) ** 2 * t * c1[d] + 3 * (1 - t) * t * t * c2[d] + t ** 3 * b[d]  # noqa: E731
        else:
            f = lambda t, d: a[d] + (b[d] - a[d]) * t  # noqa: E731
        out += [(f(j / 24, 0), f(j / 24, 1)) for j in range(25)]
    return out


def through_boxes(r, obj):
    """哪几条连线穿过了不是它两头的框（框往里收 2 再算，碰到边不算）：[(起点, 终点, 穿过的框)]。连线形状和 obj 的 edges 一一对应。"""
    n = nodes_of(r)
    lines = [s for s in r["shapes"] if s["type"] in ("line", "curve")]
    hits = []
    for e, s in zip(obj["edges"], lines):
        pts = drawn(s)
        for t, ns in n.items():
            b = box(ns)
            if t not in (e["from"], e["to"]) and any(b[0] + 2 < x < b[2] - 2 and b[1] + 2 < y < b[3] - 2 for x, y in pts):
                hits.append((e["from"], e["to"], t))
    return hits


class CleanTest(unittest.TestCase):
    def test_nodes_edges_groups(self):
        nodes, edges, groups, d = L.clean({
            "nodes": ["下雨", {"id": "B", "text": "地湿", "shape": "round"}, "下雨", "", 5, {"text": "一个特别特别特别特别长的节点名字超过十六"}],
            "edges": [{"from": "下雨", "to": "B", "text": "导致"}, {"from": "B", "to": "没有"}, {"from": "B", "to": "B"}, "x"],
            "groups": [{"nodes": ["下雨", "B", "下雨", "没有"], "text": "天气"}, {"nodes": []}], "dir": "XX"})
        self.assertEqual([n["id"] for n in nodes], ["下雨", "B", "一个特别特别特别特别长的节点名字超过十六"])
        self.assertEqual(nodes[1]["shape"], "round")
        self.assertEqual(len(nodes[2]["text"]), L.MAX_TEXT)
        self.assertTrue(nodes[2]["text"].endswith("…"))
        self.assertEqual(edges, [{"from": "下雨", "to": "B", "text": "导致"}])      # 连到没有的节点、连自己的不要
        self.assertEqual(groups, [{"nodes": ["下雨", "B"], "text": "天气"}])
        self.assertIsNone(d)
        self.assertIsNone(L.clean({"nodes": []}))


class LayoutTest(unittest.TestCase):
    def test_chain_goes_left_to_right(self):
        r = L.layout(*L.clean({"nodes": ["A", "B", "C"], "edges": [{"from": "A", "to": "B"}, {"from": "B", "to": "C", "text": "导致"}]}))
        n = nodes_of(r)
        self.assertLess(n["A"]["x"], n["B"]["x"])
        self.assertLess(n["B"]["x"], n["C"]["x"])
        self.assertEqual(n["A"]["y"], n["C"]["y"])
        lines = [s for s in r["shapes"] if s["type"] == "line"]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[1]["text"], "导致")
        self.assertTrue(all(s["arrow"] == "end" for s in lines))
        a, b = box(n["A"]), box(n["B"])
        self.assertGreaterEqual(lines[0]["pts"][0][0], a[2])                           # 从框边出发，到框边为止
        self.assertLessEqual(lines[0]["pts"][1][0], b[0])

    def test_everything_inside_and_no_overlap(self):
        obj = {"nodes": ["买菜", "洗菜", "切菜", "下锅", "调味", "装盘", "试吃"],
               "edges": [{"from": "买菜", "to": "洗菜"}, {"from": "洗菜", "to": "切菜"}, {"from": "切菜", "to": "下锅"},
                         {"from": "下锅", "to": "调味"}, {"from": "调味", "to": "装盘"}, {"from": "调味", "to": "试吃"},
                         {"from": "试吃", "to": "洗菜", "dash": True}],
               "groups": [{"nodes": ["洗菜", "切菜"], "text": "准备食材"}]}
        r = L.layout(*L.clean(obj))
        n = nodes_of(r)
        self.assertEqual(len(n), 7)
        self.assertLess(n["买菜"]["y"], n["洗菜"]["y"])                                 # 六层：从上往下排
        bs = [box(s) for s in n.values()]
        for i in range(len(bs)):
            for j in range(i + 1, len(bs)):
                self.assertFalse(overlaps(bs[i], bs[j]), (i, j))
        for s in r["shapes"]:
            pts = s.get("pts") or ([box(s)[:2], box(s)[2:]] if s["type"] in ("rect", "ellipse") else [[s["x"], s["y"]]])
            for p in pts:
                self.assertTrue(0 <= p[0] <= r["w"] and 0 <= p[1] <= r["h"], (s, r["w"], r["h"]))
        back = [s for s in r["shapes"] if s.get("dash") and s["type"] == "curve"]
        self.assertEqual(len(back), 1)                                                  # 回头的那条弯过去
        frame = next(s for s in r["shapes"] if s["type"] == "rect" and s.get("dash"))
        for name in ("洗菜", "切菜"):
            b, f = box(n[name]), box(frame)
            self.assertTrue(f[0] <= b[0] and f[1] <= b[1] and b[2] <= f[2] and b[3] <= f[3])
        self.assertTrue(any(s["type"] == "text" and s["text"] == "准备食材" for s in r["shapes"]))

    def test_cycle_and_single_layer(self):
        r = L.layout(*L.clean({"nodes": ["A", "B"], "edges": [{"from": "A", "to": "B"}, {"from": "B", "to": "A"}]}))
        self.assertEqual(sum(s["type"] == "curve" for s in r["shapes"]), 1)
        r = L.layout(*L.clean({"nodes": ["甲", "乙", "丙"]}))                           # 没有连线：排成一行
        n = nodes_of(r)
        self.assertEqual(len({s["y"] for s in n.values()}), 1)
        self.assertLess(n["甲"]["x"], n["乙"]["x"])
        r = L.layout(*L.clean({"nodes": ["A", "B", "C"], "edges": [{"from": "A", "to": "B"}, {"from": "A", "to": "C"}], "dir": "TB"}))
        n = nodes_of(r)
        self.assertLess(n["A"]["y"], n["B"]["y"])
        self.assertEqual(n["B"]["y"], n["C"]["y"])


class TabletFitTest(unittest.TestCase):
    """缩小后字不出框、标签不互相压（2026-12-07 S4）：按平板的缩法，在最窄的页（S.W = 1000）和宽一点的页（1300）上量。"""

    def assert_fits(self, r, name):
        """字不出框（平板不用缩字：框比字宽 8 以上、高 1.2 个字加 4 以上；椭圆在字的上下沿也够宽）；
        连线上的字、分组名在图里头，不压节点的框，互相不叠；连线上的字不跨在分组虚线框的边上（要么在框里头，要么在框外头）。"""
        self.assertLessEqual(r["h"], 2000, name)  # 服务把 h 夹在 2000 以内，再高就出了让出来的那块地方
        for page_w in (1000, 1300):
            k, fs, nodes, edge_labels, titles = on_tablet(r, page_w)
            where = f"{name}，S.W = {page_w}，k = {k:.2f}，字号 {fs:.1f}"
            for s, b, tw in nodes:
                if s["type"] == "rect":
                    self.assertLessEqual(tw + 8, b[2] - b[0], f"{where}：「{s['text']}」比框宽")
                    self.assertLessEqual(1.2 * fs + 4, b[3] - b[1], f"{where}：「{s['text']}」比框高")
                else:
                    rx, ry = s["rx"] * k, s["ry"] * k
                    q = 0.6 * fs / ry
                    self.assertLess(q, 0.95, f"{where}：「{s['text']}」比椭圆高")
                    self.assertLessEqual(tw + 4, 2 * rx * math.sqrt(1 - q * q), f"{where}：「{s['text']}」出了椭圆")
            area = [-1, -1, r["w"] * k + 1, r["h"] * k + 1]
            frames = [[v * k for v in box(s)] for s in r["shapes"] if s["type"] == "rect" and s.get("dash")]
            for t, b in edge_labels:
                for f in frames:
                    inside = f[0] <= b[0] and f[1] <= b[1] and b[2] <= f[2] and b[3] <= f[3]
                    self.assertTrue(inside or not overlaps(b, f), f"{where}：「{t}」跨在分组虚线框的边上 {[round(v) for v in b]} / {[round(v) for v in f]}")
            texts = edge_labels + titles
            for i, (t, b) in enumerate(texts):
                self.assertTrue(area[0] <= b[0] and area[1] <= b[1] and b[2] <= area[2] and b[3] <= area[3], f"{where}：「{t}」出了图")
                for s, nb, _ in nodes:
                    self.assertFalse(overlaps(b, nb), f"{where}：「{t}」压到框「{s['text']}」")
                for t2, b2 in texts[i + 1:]:
                    self.assertFalse(overlaps(b, b2), f"{where}：「{t}」和「{t2}」叠在一起")

    def test_long_chain_lr_folds_into_rows(self):
        # 用户碰到的：8 层的链写了 dir: "LR"，原来排成一行宽约 1500，平板缩到 0.49 倍，字比框宽。
        # 改坏哪里会报错：去掉折行（_lr 只排一行）时宽度那条报错；折行的连线不从右边绕下来、从左边进去时最后两条报错
        r = L.layout(*L.clean(chain(EIGHT, {0: "调研", 3: "验证", 6: "整理"}, dir="LR")))
        self.assertLessEqual(r["w"], L.FIT_W / L.K_WRAP)                       # 最窄的页上不用缩到 0.6 以下
        n = nodes_of(r)
        rows = sorted({s["y"] for s in n.values()})
        self.assertGreaterEqual(len(rows), 2)
        order = sorted(n, key=lambda t: (n[t]["y"], n[t]["x"]))                 # 一行一行从左往右读，还是链的次序
        self.assertEqual(order, EIGHT)
        self.assert_fits(r, "8 层长链")
        lines = [s for s in r["shapes"] if s["type"] == "line"]
        wrap = [s for s in lines if len(s["pts"]) == 6]
        self.assertEqual(len(wrap), len(rows) - 1)
        for s in wrap:                                                           # 从上一行末尾的框右边出来，进到下一行开头的框左边
            src = next(b for b in map(box, n.values()) if b[1] <= s["pts"][0][1] <= b[3] and abs(b[2] - s["pts"][0][0]) < 6)
            dst = next(b for b in map(box, n.values()) if b[1] <= s["pts"][-1][1] <= b[3] and abs(b[0] - s["pts"][-1][0]) < 6)
            self.assertGreater(s["pts"][1][0], max(b[2] for b in map(box, n.values()) if b[1] < src[3] and b[3] > src[1]))
            self.assertLess(s["pts"][-2][0], dst[0])

    def test_wrap_lines_leave_room_for_arrow(self):
        # 折行的线从上一行末尾的框右边出来、绕到下一行开头的框左边进去：原来绕下去的竖线离最外那列只有 18，
        # 平板缩到 0.6 几时进框前那段横线只剩 9 像素左右，箭头（app.js arrowHead 长 13～16 像素）挤在拐角上、顶着框边
        # （2026-12-07 看图检查，截图 1 进「数值仿真」那一段）。现在进框前那段、出框后那段在平板上都不短于 24 像素：
        # 箭头最长 16，拐角后先直走 8 再起箭头。按 S.W = 1000 量（页更宽时缩放更大，这段只会更长）。
        # 改坏哪里会报错：_place 里绕到图外的竖线离最外那列照旧只隔 18（edge_out 那里）→「进框前那段横线太短」
        steps = [f"第{i}步做事" for i in range(16)]
        for name, obj in (("8 层长链", chain(EIGHT, {0: "调研", 3: "验证", 6: "整理"}, dir="LR")),
                          ("24 层短名", chain([f"第{i}步" for i in range(24)])), ("16 层", chain(steps, dir="LR"))):
            with self.subTest(name):
                r = L.layout(*L.clean(obj))
                k = L.tablet_k(r["w"])
                wraps = [s["pts"] for s in r["shapes"] if s["type"] == "line" and len(s["pts"]) == 6 and s["pts"][3][0] < s["pts"][0][0]]
                self.assertGreater(len(wraps), 0, "折了行")
                for p in wraps:
                    self.assertAlmostEqual(p[-1][1], p[-2][1], 1)
                    self.assertGreaterEqual((p[-1][0] - p[-2][0]) * k, 24 - 0.2, f"{name}：进框前那段横线太短 {p}")  # 坐标舍入到 0.1，放宽 0.2
                    self.assertGreaterEqual((p[1][0] - p[0][0]) * k, 24 - 0.2, f"{name}：出框后那段横线太短 {p}")
                self.assert_fits(r, name)

    def test_folded_back_and_skip_edges_go_around(self):
        # 8 层链（dir: "LR"，折成两行）上加一条不相邻、带字的连线：回头的 28 种、往后跳的 21 种。原来排成一行时这 49 种都不穿框；
        # 折行以后这类线要是照旧画弯线，有 12 种穿过别的框（比如「写成论文 → 提出问题」穿过第一行的「建立模型」，
        # 第二行里「写成论文 → 数值仿真」拱到第一行，穿过两个框）。走框外的通道以后：还是两行，不穿框，线上的字不压框。
        # 改坏哪里会报错：_place 里不走通道（plan 一直是空的），不管 _lr 比不比穿框 → 有几种「穿过」，二十来种弯线上的字「压到框」；
        # 通道里第一条线不按线上的字留高（stack_down 里 i == 0 那一项只隔 24）→ 同一行里往后跳的几种「跳过」压到框
        for i in range(8):
            for j in range(8):
                if i == j or j == i + 1:
                    continue
                with self.subTest(f"{EIGHT[i]} → {EIGHT[j]}"):
                    obj = chain(EIGHT, dir="LR")
                    obj["edges"].append({"from": EIGHT[i], "to": EIGHT[j], "text": "下一轮" if j < i else "跳过"})
                    r = L.layout(*L.clean(obj))
                    self.assertGreaterEqual(len({s["y"] for s in nodes_of(r).values()}), 2, "折成两行")
                    self.assertGreaterEqual(L.tablet_k(r["w"]), L.K_WRAP)
                    self.assertEqual(through_boxes(r, obj), [], "穿过")
                    self.assert_fits(r, f"{EIGHT[i]} → {EIGHT[j]}")

    def test_folded_routes_with_stacked_columns_and_three_rows(self):
        # 一列里摞着几个的（从中间那个出来要走侧面、沿列与列之间的空当），和折成三四行的（两头的通道不是同一条，从图的左右两边绕）：
        # 还是折了行，不穿框，线上的字不压框。
        # 改坏哪里会报错：从侧面出来的那一头不走空当、直接从框的上沿下沿出来（_plan 里不看那边有没有别的框）→「穿过」；
        # 两头的通道不同时不绕到图的边上、直接竖着连 →「穿过」；
        # 线上的字不落在头一段横线上（_mid_on 不拆那一段，label_spot 取到竖着的那段）→ 16 层折成几行「直接跳」压到框
        a, b, c = ([f"{x}{i}步骤" for i in range(8)] for x in "甲乙丙")
        three = {"nodes": a + b + c, "edges": [{"from": p, "to": q} for x in (a, b, c) for p, q in zip(x, x[1:])]
                 + [{"from": b[7], "to": b[0], "text": "重做"}, {"from": b[1], "to": b[5], "text": "跳"}, {"from": c[6], "to": b[3]}], "dir": "LR"}
        steps = [f"第{i}步做事" for i in range(16)]
        sixteen = chain(steps, dir="LR")
        sixteen["edges"] += [{"from": steps[15], "to": steps[0], "text": "从头再来"}, {"from": steps[1], "to": steps[12], "text": "直接跳"},
                             {"from": steps[13], "to": steps[6]}]
        for name, obj in (("三条链摞着", three), ("16 层折成几行", sixteen)):
            with self.subTest(name):
                r = L.layout(*L.clean(obj))
                self.assertGreaterEqual(L.tablet_k(r["w"]), L.K_WRAP, "折了行")              # 排成一行时缩到 0.6 以下
                self.assertEqual(through_boxes(r, obj), [], "穿过")
                self.assert_fits(r, name)

    def test_folded_channels_with_several_labelled_lines(self):
        # 一条通道里有好几条带字的线：用户碰到的长链（调研、验证、整理）再加「写成论文 → 提出问题」带「下一轮」，
        # 行与行之间那条通道里折行的线写着「验证」、回头的线写着「下一轮」；第一行里两条回头的都带字，走整张图上面那条通道。
        # 还是折了行，不穿框，线上的字不压框、不互相叠。
        # 改坏哪里会报错：通道里第二条以后不按字留高（stack_down 里 i > 0 那一项只隔 LANE）→ 长链加下一轮「验证」和「下一轮」叠在一起；
        # 整张图上面那条通道往上排时不按字留高（只隔 LANE）→ 第一行两条回头的「从头再来」和「再查」叠在一起
        loop = chain(EIGHT, {0: "调研", 3: "验证", 6: "整理"}, dir="LR")
        loop["edges"].append({"from": "写成论文", "to": "提出问题", "text": "下一轮"})
        nested = chain(EIGHT, dir="LR")
        nested["edges"] += [{"from": "推导公式", "to": "提出问题", "text": "从头再来"}, {"from": "建立模型", "to": "查阅文献", "text": "再查"}]
        for name, obj in (("长链加下一轮", loop), ("第一行两条回头的", nested)):
            with self.subTest(name):
                r = L.layout(*L.clean(obj))
                self.assertGreaterEqual(len({s["y"] for s in nodes_of(r).values()}), 2, "折成两行")
                self.assertEqual(through_boxes(r, obj), [], "穿过")
                self.assert_fits(r, name)

    def test_group_title_on_split_frame_stops_before_next_column(self):
        # 一组被折到两行、每行一个框时，组名写在第一个框上方（2026-12-07 外部审查 M1）：第一行里这组只占一列，
        # 组名比框宽，要在伸到右边那一列之前停住。这里「提出问题」那一列只有它一个、竖着居中，右边那列摞着两个，
        # 组名的高度正好在「查阅文献」那儿。
        # 改坏哪里会报错：_place 里组名留间距那一段又按整组看（整组跨了第 0、4 层，算两列，就不留）
        # →「这是一个非常非常长的分组名字啊」压到框「查阅文献」
        nine = ["提出问题", "查阅文献", "补充阅读", "建立模型", "推导公式", "数值仿真", "搭建实验", "对比结果", "写成论文"]
        obj = chain(EIGHT, dir="LR", groups=[{"nodes": ["提出问题", "数值仿真"], "text": "这是一个非常非常长的分组名字啊"}])
        obj["nodes"] = nine
        obj["edges"] += [{"from": "提出问题", "to": "补充阅读"}, {"from": "补充阅读", "to": "建立模型"}]
        r = L.layout(*L.clean(obj))
        frames = [s for s in r["shapes"] if s["type"] == "rect" and s.get("dash")]
        self.assertEqual(len(frames), 2, "折成两行，一组两个框")
        self.assertEqual(through_boxes(r, obj), [], "穿过")
        self.assert_fits(r, "跨行分组名")

    def test_channel_ends_stay_on_their_boxes(self):
        # 折了行时，同一列上下两个框之间走通道、线上有字的那条，两头左右错开好让横着那段放得下字（2026-12-07 外部审查 M2）：
        # 这一头的框边上已经排着几条线，它本来就不在正中，错开以后还要落在框边上，不悬在框外。
        # 这里 A 的下沿出去三条（到 E、F、G），E 的上沿进来三条（从 A、B、C），A → E 带字。
        # 只有一头排着几条（A 的下沿出去两条，E 的上沿只进来 A → E）：两头差 7，原来不算「对齐」、不错开，横着那段只有 7，
        # 字整个压在竖线上；现在差得不够远也错开，错到框边上能错开的最远（字比框宽时是窄的那个框宽减 16）。
        # 两头离框：连线本来就离框 4（_clip 的 gap、上沿下沿 ± 4），舍入再放宽 0.2。
        # 改坏哪里会报错：_place 里错开两头时不夹在框里（照旧从现在的位置各挪 a）→ 三条三条的 A → E 的起点「悬在框外」；
        # 又只在两头差不到 1 时才错开（want 那里照旧 abs(x1 - x0) < 1）→ 一头一条的「横着那段太短」
        ch = list("ABCDEFGH")
        both = chain(ch, dir="LR")
        both["edges"] += [{"from": "A", "to": "E", "text": "很长的文字一二三"}, {"from": "A", "to": "F"}, {"from": "A", "to": "G"},
                          {"from": "B", "to": "E"}, {"from": "C", "to": "E"}]
        one = chain(ch, dir="LR")
        one["edges"] += [{"from": "A", "to": "E", "text": "很长的文字一二三"}, {"from": "A", "to": "F"}]
        for name, obj in (("三条三条", both), ("一头一条", one)):
            with self.subTest(name):
                r = L.layout(*L.clean(obj))
                self.assertGreaterEqual(len({s["y"] for s in nodes_of(r).values()}), 2, "折成两行")
                n = nodes_of(r)
                lines = [s for s in r["shapes"] if s["type"] in ("line", "curve")]
                for e, s in zip(obj["edges"], lines):
                    for p, t in ((s["pts"][0], e["from"]), (s["pts"][-1], e["to"])):
                        b = box(n[t])
                        dx, dy = max(b[0] - p[0], 0, p[0] - b[2]), max(b[1] - p[1], 0, p[1] - b[3])
                        self.assertTrue((dx <= 0.2 and dy <= 4.2) or (dy <= 0.2 and dx <= 4.2),
                                        f"{e['from']} → {e['to']} 在「{t}」那头悬在框外：dx = {dx:.1f}，dy = {dy:.1f}")
                s = next(s for s in lines if s.get("text"))
                run = max(abs(q[0] - p[0]) for p, q in zip(s["pts"], s["pts"][1:]) if abs(q[1] - p[1]) < 0.01)
                self.assertGreaterEqual(run, min(n["A"]["w"], n["E"]["w"]) - 16 - 0.2, "横着那段太短")
                self.assertEqual(through_boxes(r, obj), [], "穿过")
                self.assert_fits(r, f"同列通道端口（{name}）")

    def test_layouts_that_cross_boxes_lose(self):
        # 挑排法时比穿框（_lr、_rank）：通道帮不上的时候（这里把 _plan 换成一条都不管，回头的线照旧画弯线），
        # 也不挑穿框比排成一行时多的。「写成论文 → 数值仿真」在第二行里回头：每行四个时弯线拱到第一行、穿过两个框，
        # 每行三个时不穿，取每行三个的。
        # 改坏哪里会报错：_lr 早返回时不比穿框（去掉 o["x"] <= base）→「穿过」
        obj = chain(EIGHT, dir="LR")
        obj["edges"].append({"from": "写成论文", "to": "数值仿真", "text": "返工"})
        with mock.patch.object(L, "_plan", lambda *a: {}):
            r = L.layout(*L.clean(obj))
        self.assertEqual(through_boxes(r, obj), [], "穿过")
        self.assertGreaterEqual(L.tablet_k(r["w"]), L.K_WRAP)
        self.assertGreaterEqual(len({s["y"] for s in nodes_of(r).values()}), 2)

    def test_short_chains_stay_in_one_row(self):
        # 四层以内、字不长：照旧横排一行，框宽、框高和原来的算法一样，整张图的宽高也和改之前一样。
        # 改坏哪里会报错：二到四层不再横排、k ≥ 1 的小图框变宽变高，或者这张图（浏览器测试 reply_draw 用的那张）宽高变了
        for names in (["去超市", "洗蔬菜", "炒青菜"], ["读题", "列式", "计算", "检查"]):
            r = L.layout(*L.clean(chain(names)))
            n = nodes_of(r)
            self.assertEqual(len({s["y"] for s in n.values()}), 1, names)
            self.assertEqual(sorted(n, key=lambda t: n[t]["x"]), names)
            for t, s in n.items():
                self.assertEqual((s["w"], s["h"]), (max(84.0, L.text_w(t) + 30), L.NODE_H))
        r = L.layout(*L.clean(chain(["去超市", "洗蔬菜", "炒青菜"], {0: "回家"}, groups=[{"nodes": ["去超市", "洗蔬菜"], "text": "准备"}])))
        self.assertEqual((r["w"], r["h"]), (492.0, 151.0))

    def test_labels_and_groups_fit_on_tablet(self):
        # 改坏哪里会报错（下面每一条都在副本上单独改坏试过）：
        # 框宽只按 20 号字留、不按平板最后的字号（_place 里 need 那一项）→ 四层长字、英文「比框宽」；
        # 圆框也按方框留（need 里 round 那一项）→ 两个长圆框「出了椭圆」；
        # 斜线上的字压框不拉开（_fit 里 more 那一段）→ 一分为四带字「压到框」；
        # 相邻两列的间距按线上的字留（_place 里 gaps 那一段）有 more 兜底，单去掉它不报错；和 more 一起去掉 → 四层长字、英文「压到框」；
        # 线上的字改回原来的放法（label_spot 写在线段上端的上方）→ 六层竖排带字「压到框」、一分为三带字「叠在一起」
        # （label_spot 别的改法这里查不出：排版和这里量都用它；它和平板的 edgeSpot 一不一样，test_coupling 那项查）；
        # 只在一列里的分组，组名伸到下一列之前不停住（_place 里从左往右排时 gaps 后面组名那一段；从上往下排的 hgap 那段是另一处）
        # → 分组名伸到下一列「压到框」（2026-12-07 那一段改成按写组名的那个框占几列算以后又改坏跑过）；
        # 折行的线上有字时不多留高（stack_down 第一条只隔 24）→ 折行的线上有字「压到框」
        cases = {
            "四层长字": chain(["天气突然变冷", "室内温度下降", "暖气开得更大", "电费明显增加"], {0: "导致", 1: "进一步引起", 2: "最终"}),
            "六层竖排带字": chain(["买菜", "洗菜", "切菜", "下锅", "调味", "装盘"], {0: "回家以后", 2: "热油"}),
            "一分为三带字": {"nodes": ["原因", "结果一", "结果二", "结果三"],
                       "edges": [{"from": "原因", "to": t, "text": w} for t, w in (("结果一", "直接"), ("结果二", "间接"), ("结果三", "长期"))]},
            "分组名比框宽": {"nodes": ["输入", "预处理", "特征", "模型", "输出"],
                       "edges": [{"from": "输入", "to": "预处理"}, {"from": "预处理", "to": "特征"},
                                 {"from": "特征", "to": "模型", "text": "训练"}, {"from": "模型", "to": "输出"}],
                       "groups": [{"nodes": ["预处理"], "text": "数据清洗与对齐的步骤"}, {"nodes": ["模型"], "text": "核心"}], "dir": "LR"},
            "圆的节点": {"nodes": [{"text": "开始", "shape": "round"}, "检查输入数据是否完整", {"text": "结束了这一轮", "shape": "round"}],
                     "edges": [{"from": "开始", "to": "检查输入数据是否完整"}, {"from": "检查输入数据是否完整", "to": "结束了这一轮", "text": "通过"}]},
            "两条 8 层链带分组": {"nodes": [f"甲{i}步骤" for i in range(8)] + [f"乙{i}步骤" for i in range(8)],
                            "edges": [{"from": f"甲{i}步骤", "to": f"甲{i + 1}步骤", "text": "下一步"} for i in range(7)]
                            + [{"from": f"乙{i}步骤", "to": f"乙{i + 1}步骤"} for i in range(7)],
                            "groups": [{"nodes": [f"甲{i}步骤" for i in range(8)], "text": "方案甲"},
                                       {"nodes": [f"乙{i}步骤" for i in range(8)], "text": "方案乙"}], "dir": "LR"},
            "回头的弯线带字": {"nodes": ["计划", "执行", "检查", "改进"],
                        "edges": [{"from": "计划", "to": "执行"}, {"from": "执行", "to": "检查"},
                                  {"from": "检查", "to": "改进"}, {"from": "改进", "to": "计划", "text": "下一轮"}]},
            "英文": chain(["Maxwell Equations", "Boundary Conditions", "FEM Mesh", "Solver", "Post-process"], {1: "discretize"}, dir="LR"),
            "一分为四带字": {"nodes": ["原因", "结果一", "结果二", "结果三", "结果四"], "dir": "LR",
                       "edges": [{"from": "原因", "to": t, "text": w}
                                 for t, w in (("结果一", "直接"), ("结果二", "间接导致"), ("结果三", "长期影响"), ("结果四", "进一步引起"))]},
            "分组名伸到下一列": {"nodes": ["根", "左上", "左下", "右一", "右二", "右三"], "dir": "LR",
                         "edges": [{"from": a, "to": b} for a, b in (("根", "左上"), ("根", "左下"), ("左上", "右一"), ("左上", "右二"), ("左下", "右三"))],
                         "groups": [{"nodes": ["左下"], "text": "这个分组的名字写得很长很长"}]},
            "两个长圆框": {"nodes": [{"text": "一个特别特别长的圆形节点", "shape": "round"}, {"text": "另一个也很长的椭圆", "shape": "round"},
                               "方框", {"text": "结", "shape": "round"}],
                     "edges": [{"from": "一个特别特别长的圆形节点", "to": "另一个也很长的椭圆", "text": "导致"},
                               {"from": "另一个也很长的椭圆", "to": "方框"}, {"from": "方框", "to": "结", "text": "最终结束"}]},
            "折行的线上有字": chain(EIGHT, {3: "验证阶段"}, dir="LR"),
        }
        for name, obj in cases.items():
            with self.subTest(name):
                self.assert_fits(L.layout(*L.clean(obj)), name)

    def test_too_wide_rows_change_layout(self):
        # 没有连线的十个排成一行太长：折成几行；分组被折开时每行一个虚线框，组名只写一次。
        # 从上往下排而一层分出七个（给了 dir: "TB"）：一行太宽，改成从左往右（七个摞成一列）。
        # 改坏哪里会报错：去掉 _tb 里一行太长时的折行 → 行数那条；去掉 layout 里太宽时试从左往右 → 「七个在一列」那条
        r = L.layout(*L.clean({"nodes": [f"概念{i}号" for i in range(10)],
                               "groups": [{"nodes": [f"概念{i}号" for i in range(3, 8)], "text": "中间几个"}]}))
        n = nodes_of(r)
        self.assertGreaterEqual(len({s["y"] for s in n.values()}), 2)
        self.assertGreaterEqual(L.tablet_k(r["w"]), L.K_WRAP)
        frames = [s for s in r["shapes"] if s["type"] == "rect" and s.get("dash")]
        self.assertEqual(len(frames), 2)
        self.assertEqual(sum(s["type"] == "text" for s in r["shapes"]), 1)
        for f in frames:                                                         # 每个框只框住组里的
            inside = [t for t, s in n.items() if overlaps(box(s), box(f))]
            self.assertTrue(set(inside) <= {f"概念{i}号" for i in range(3, 8)}, inside)
        self.assert_fits(r, "十个一行")
        kids = [f"子目标第{i}项" for i in range(7)]
        r = L.layout(*L.clean({"nodes": ["总目标"] + kids, "edges": [{"from": "总目标", "to": t, "text": "分解"} for t in kids], "dir": "TB"}))
        n = nodes_of(r)
        self.assertEqual(len({n[t]["x"] for t in kids}), 1)                       # 七个在一列
        self.assertLess(n["总目标"]["x"], n[kids[0]]["x"])
        self.assertGreaterEqual(L.tablet_k(r["w"]), L.K_WRAP)
        for s in r["shapes"]:                                                    # 斜线从总目标的右边出来、进到各自的左边：不穿过别的框
            if s["type"] == "line":
                self.assertLessEqual(s["pts"][-1][0], min(n[t]["x"] for t in kids))

    def test_too_big_stays_within_limits(self):
        # 服务把宽、高夹在 2000 以内、形状不跟着缩：排出来超过的整张按比例缩进去，形状都在 w × h 里头。
        # 24 层的链从上往下排高约 3000；现在高过 2000 的会改成从左往右折行（test_too_tall_tries_folding），用不着缩了，
        # 这里把从左往右换成从上往下（_lr 换成 _tb），走原来那条整张缩小的路。
        # 从上往下排、一个分出十二个（给了 dir: "TB"）：一行宽过 2410，平板缩到底还嫌宽，整张一缩字就出框，
        # 宁可换成从左往右（竖着长一点）。
        # 改坏哪里会报错：去掉 layout 末尾的整张缩小 → 「宽高不过 2000」那条；
        # 换排法又只看「缩得少、不太高」（不看字放不放得下）→ 十二个那张「没被整张缩小」那条
        names = [f"第{i}步" for i in range(24)]
        with mock.patch.object(L, "_lr", L._tb):
            r = L.layout(*L.clean(chain(names)))
        self.assertLessEqual(max(r["w"], r["h"]), L.MAX_WH)
        for s in r["shapes"]:
            for b in ([box(s)] if s["type"] in ("rect", "ellipse") else [[*p, *p] for p in s.get("pts", [])]):
                self.assertTrue(-0.5 <= b[0] and b[2] <= r["w"] + 0.5 and -0.5 <= b[1] and b[3] <= r["h"] + 0.5, s)
        self.assert_fits(r, "24 层的链")
        r = L.layout(*L.clean(chain(names)))                                     # 不换时：折了行，没被整张缩小
        self.assertLess(max(r["w"], r["h"]), L.MAX_WH)
        self.assert_fits(r, "24 层的链折行")
        kids = [f"第{i}个可能的原因" for i in range(12)]
        r = L.layout(*L.clean({"nodes": ["中心"] + kids, "edges": [{"from": "中心", "to": t} for t in kids], "dir": "TB"}))
        self.assertLess(r["w"], L.MAX_WH)                                        # 没被整张缩小（缩了的宽正好 2000）
        self.assert_fits(r, "一分十二")

    def test_tb_side_by_side_labels_and_titles(self):
        # 从上往下排、两条竖线并排、线上都有字（2026-12-07 外部审查 S2）：竖线上的字写在线的右边，左边那条的字长，
        # 原来同一行里相邻两个只隔 GAP_NODE = 28，左边的字伸到右边那条线上、和右边的字叠在一起；两个组名也一样。
        # 改坏哪里会报错：_place 里从上往下排时，同一行相邻两个之间不按组名留（hgap 后面组名那一段）
        # →「线上没有字」那张「非常长的左组名测试」和「右组」叠在一起（线上有字时，为字拉开的已经够组名用，查不出）；
        # 并排的两条线上的字叠了不拉开（_place 里 side_lb 那一段，more 里 ("h", 第几行, 第几个空当)）→「第一步详细处理流程」和「第二步」叠在一起
        obj = {"nodes": ["A0", "A1", "B0", "B1"], "dir": "TB",
               "edges": [{"from": "A0", "to": "B0", "text": "第一步详细处理流程"}, {"from": "A1", "to": "B1", "text": "第二步"}],
               "groups": [{"nodes": ["A0"], "text": "非常长的左组名测试"}, {"nodes": ["A1"], "text": "右组"}]}
        r = L.layout(*L.clean(obj))
        n = nodes_of(r)
        self.assertLess(n["A0"]["y"], n["B0"]["y"])                               # 还是从上往下
        self.assertEqual(n["A0"]["y"], n["A1"]["y"])
        self.assertEqual(through_boxes(r, obj), [], "穿过")
        self.assert_fits(r, "从上往下并排的竖线")
        no_groups = dict(obj, groups=[])                                         # 没有分组时，单看线上的字
        self.assert_fits(L.layout(*L.clean(no_groups)), "从上往下并排的竖线（没有分组）")
        no_text = dict(obj, edges=[{"from": "A0", "to": "B0"}, {"from": "A1", "to": "B1"}])  # 线上没有字时，单看组名
        self.assert_fits(L.layout(*L.clean(no_text)), "从上往下并排的组名（线上没有字）")

    def test_one_layer_per_row_goes_top_down(self):
        # 三层、名字和线上的字都长，从左往右排一行太宽、两层一行也嫌宽，原来折到一行一层：每条线从框的右边出来、
        # 绕到整张图的左边再进下一个框，成了 S 形（2026-12-07 外部审查建议 1）。一行只放一层时也试从上往下排（直线连下来），按 _rank 取。
        # 改坏哪里会报错：_lr 里一行一层时不试从上往下 →「直线连下来」那条（连线是 6 个点的折线）
        n3 = ["一二三四五六七八九十一二三四五六", "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳", "天地玄黄宇宙洪荒日月盈昃辰宿列张"]
        obj = chain(n3, {0: "第一步非常长标签文字", 1: "第一步非常长标签文字"})
        r = L.layout(*L.clean(obj))
        n = nodes_of(r)
        self.assertEqual(sorted(n, key=lambda t: n[t]["y"]), n3)                  # 从上往下
        lines = [s for s in r["shapes"] if s["type"] == "line"]
        self.assertTrue(all(len(s["pts"]) == 2 for s in lines), [s["pts"] for s in lines])  # 直线连下来
        self.assertEqual(through_boxes(r, obj), [], "穿过")
        self.assert_fits(r, "一行一层")

    def test_one_tall_column_becomes_rows(self):
        # 没有连线、只有一层、给了 dir: "LR"：从左往右排是摞成一列。24 个原来排成高约 1800 的一列，平板上缩放 2、高 3600
        # （2026-12-07 外部审查建议 5）。一列太高（_tall：平板上高过 H_CAP）时也试从上往下（排成一行，太长折成几行），按 _rank 取；
        # 不太高的（这里 5 个）照旧摞成一列。
        # 改坏哪里会报错：layout 里只有一层、从左往右排太高时不试从上往下 →「24 个不再摞成一列」那条
        cols = lambda r: {round(s["x"] + s["w"] / 2) for s in nodes_of(r).values()}  # noqa: E731  框的中心在几处 x 上
        r = L.layout(*L.clean({"nodes": [f"节点{i}" for i in range(24)], "dir": "LR"}))
        self.assertGreater(len(cols(r)), 1, "24 个不再摞成一列")
        self.assertLessEqual(r["h"] * L.tablet_k(r["w"]), L.H_CAP)
        self.assert_fits(r, "24 个一层")
        r = L.layout(*L.clean({"nodes": [f"节点{i}" for i in range(5)], "dir": "LR"}))
        self.assertEqual(len(cols(r)), 1, "5 个照旧摞成一列")

    def test_labels_inside_group_stay_inside_frame(self):
        # 从上往下排，组里的竖线上有字：字写在竖线的右边，原来虚线框只按节点的框算宽，字长了就跨出虚线框的右边
        # （「列出主要的点」在平板上右端 362、框的右边 304；2026-12-07 看图检查）。组里的连线（两头都在这个框里）上的字，
        # 框跟着放宽，字的右边再留和节点到框一样的 14。框放宽了压到同一行里组外的框（连同那个框自己的分组框），把那一行拉开。
        # 改坏哪里会报错：_place 里画分组框时不把组里连线上的字算进去 →「列出要点」跨在分组虚线框的边上；
        # 框放宽了压到别的框时不拉开（frames 那一段里 more 那几行）→ 左右两组那张「很长很长的一段说明」跨在（右组的）分组虚线框的边上
        for lab in ("列出要点", "列出主要的点", "先列出几个主要的观点"):
            obj = {"nodes": ["写提纲", "查资料", "初稿", "修改润色", "排版稿", "交出去"], "dir": "TB",
                   "edges": [{"from": "写提纲", "to": "查资料", "text": lab}, {"from": "查资料", "to": "初稿"},
                             {"from": "初稿", "to": "修改润色"}, {"from": "修改润色", "to": "排版稿", "text": "电子版"},
                             {"from": "排版稿", "to": "交出去", "text": "邮件"}],
                   "groups": [{"nodes": ["写提纲", "查资料", "初稿"], "text": "准备阶段"}, {"nodes": ["修改润色", "排版稿"], "text": "成稿部分"}]}
            with self.subTest(lab):
                r = L.layout(*L.clean(obj))
                self.assertEqual(through_boxes(r, obj), [], "穿过")
                self.assert_fits(r, f"组里竖线上的字「{lab}」")
        groups = [{"nodes": ["A0", "B0"], "text": "左组"}, {"nodes": ["A1", "B1"], "text": "右组"}]
        obj = {"nodes": ["A0", "A1", "B0", "B1"], "dir": "TB", "groups": groups,
               "edges": [{"from": "A0", "to": "B0", "text": "很长很长的一段说明"}, {"from": "A1", "to": "B1"}]}
        with self.subTest("左右两组"):
            r = L.layout(*L.clean(obj))
            self.assert_fits(r, "左右两组、左边竖线上的字长")
            n = nodes_of(r)
            frames = [box(s) for s in r["shapes"] if s["type"] == "rect" and s.get("dash")]
            self.assertFalse(overlaps(frames[0], frames[1]), "两个组的框叠在一起")
            for g, f in zip(groups, frames):
                for t, s in n.items():
                    self.assertTrue(t in g["nodes"] or not overlaps(f, box(s)), f"{g['text']}的框压到 {t}")

    def test_too_tall_tries_folding(self):
        # 从上往下排高过 MAX_WH（24 层、名字长的链）：整张一缩，平板上图窄、缩放顶到 2，字号 28 而框只剩一半，字出框
        # （2026-12-07 外部审查 M3）。高过的也试从左往右（会折行），按 _rank 取：字放得下的那种。
        # 改坏哪里会报错：layout 里从上往下排只在太宽时试从左往右（太高时不试）→「第0步详细处理流程任务」比框宽
        names = [f"第{i}步详细处理流程任务" for i in range(24)]
        obj = chain(names, {0: "一二三四五六七八九十"}, groups=[{"nodes": [names[0]], "text": "这是一个非常长的分组名字"}])
        r = L.layout(*L.clean(obj))
        self.assertEqual(through_boxes(r, obj), [], "穿过")
        self.assert_fits(r, "竖排太高")

    def test_text_w_counts_wide_symbols(self):
        # 小赖手写体里 … → 这类符号一个字宽、大写字母约 0.7 个字宽；原来都按 0.56 算，截断加「…」的框偏窄。
        # 改坏哪里会报错：text_w 又把 0x2E80 以下的都当半个字
        self.assertEqual(L.text_w("…→"), 2 * L.FS)
        self.assertGreater(L.text_w("MW"), 2 * 0.56 * L.FS)

    def test_text_w_not_narrower_than_font(self):
        # 平板用的小赖手写体（static/fonts/xiaolai-gb2312.woff2）的字宽，2026-12-07 用 fontTools 量的（hmtx ÷ unitsPerEm，一个字宽为 1）：
        # text_w 不比它窄。数字和大多数小写字母照旧（不变宽也不变窄），量过的西文、带重音的字母多算一点没关系。
        # 改坏哪里会报错：去掉 _WIDER（m、w、M、W、%、@、×、· 这些又按 0.56、0.72、0.6 算）→ 第一个循环；
        # 数字、小写字母那几档改了 → 后两个循环
        measured = {"m": .817, "w": .714, "M": .863, "W": .865, "%": .866, "@": .864, "#": .773, "&": .724, "N": .774,
                    "H": .745, "G": .738, "Q": .725, "n": .601, "u": .595, "$": .58, "o": .571, "e": .571, "a": .568,
                    "h": .567, "q": .565, "×": 1, "·": 1, "±": 1, "÷": 1, "§": 1, "¨": 1, "´": 1, "¶": 1,
                    "0": .595, "9": .594, "A": .636, "R": .717, "d": .559, "i": .228, "é": .5, "中": 1, "…": 1}
        for c, w in measured.items():
            self.assertGreaterEqual(L.text_w(c, 1.0), w, c)
        for c in "0123456789":
            self.assertAlmostEqual(L.text_w(c), 0.6 * L.FS, msg=c)
        for c in "bcdfgijklprstvxyz":
            self.assertAlmostEqual(L.text_w(c), 0.56 * L.FS, msg=c)


if __name__ == "__main__":
    unittest.main()
