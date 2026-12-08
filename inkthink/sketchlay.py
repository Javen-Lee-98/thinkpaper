"""示意图排版：Claude 只给结构（节点、连线、分组），这里算出坐标，换成平板认得的形状（shapes），平板按手绘风格画。

分层：沿连线方向按最长路径分层（有环时不算回头的那几条）；同一层里按相邻层的平均位置排顺序，同一组的挨在一起。
四层以内从左往右排，更多层从上往下排；只有一层时排成一行。给了方向（dir）就照给的排。
从左往右排算出来太宽、平板上要缩到 K_WRAP 以下时，折成几行，像一段字换行：上一行末尾的连线从右边绕下来、
从左边进到下一行开头（给了 dir: "LR" 也一样，当成偏好；2026-12-07 S4，暂定）。
折了行以后，回头的、跳过几层的连线不画弯线（弯线是照一行时的样子弯的，会穿过别的行的框）：从框的上沿或下沿出来
（同一列里那边还有别的框时，从侧面出来、沿列与列之间的空当走），到行与行之间（或整张图上面、下面）的通道里横着走，
再进到另一头；两头用的不是同一条通道时，从图的左边或右边绕过去。同一行里往后跳的走下面、回头的走上面，和排成一行时
弯的方向一样。线上的字写在横着走的那段上方，通道按字留高（_plan、_place；2026-12-07，暂定）。
排出来还有连线穿过别的框的（比如同一列里的两个照旧连弯线），挑排法时排在后面；穿得比排成一行时多的不要（_rank、_lr，暂定）。
框多宽多高、层与层隔多远，按平板最后画出来的字号留（平板怎么缩见 tablet_k、tablet_fs），缩小以后字不出框、
连线上的字不压框（字放在哪见 label_spot，平板 app.js 的 buildSketch 照同一个算法放）。组名从框的左边往右写，比框宽时
伸到右边那一列（从上往下排时是同一行右边那个）之前停住；从上往下排时并排的两条直线上的字叠了，把它们之间拉开
（2026-12-07 外部审查后加，暂定）。组里连线上的字跨在分组框边上的，框放宽包住它；折行的线绕到图外的那段离最外那列
留够平板上一个箭头的长度（ARROW_RUN）（2026-12-07 看图检查后加，暂定）。
"""
import math

FS = 20           # 和平板上示意图的字号一致（app.js 的 SKETCH_FS）
NODE_H = 46
GAP_RANK = 80     # 相邻两层之间
GAP_NODE = 28     # 同一层里相邻两个之间
PAD = 24          # 四周留白
TITLE = 30        # 分组名写在框上方，占的高度
MAX_NODES, MAX_EDGES, MAX_GROUPS, MAX_TEXT = 24, 40, 6, 16
MAX_SHAPES = 80   # 服务 clean_shapes 最多收这么多个形状
MAX_WH = 2000.0   # 服务 clean_item 把示意图的宽、高夹在这以内

# 平板怎么缩（static/app.js 的 buildSketch，两边要一起改）：图宽 w 缩放 k = clamp(FIT_W / w, 0.3, 2)，
# 字号 clamp(20·√k, 14, 34)，框和线跟着 k。FIT_W 按最窄的页算：S.W = 1000（空白本子、没加宽的书页；
# 书页每加宽一次 +400），(1000 − 96) × 0.8 = 723.2。页更宽时 k 更大，框跟着 k 放大、字只跟着 √k，
# 按最窄的页留够了，更宽的页也够
FIT_W = (1000 - 96) * 0.8
K_LO, K_HI, FS_LO, FS_HI = 0.3, 2.0, 14.0, 34.0
K_WRAP = 0.6      # 从左往右排时，平板上要缩到这以下（字约 15.5 号，线和框六成大）就折行（暂定）
PAD_IN = 16       # 框里的字左右一共留多少（平板上的像素；平板量过放不下才缩字，那边的门槛是 8）
LB_GAP = 4        # 连线上的字离线多远（平板上的像素，和 app.js 一样）
LB_MARGIN = 6     # 连线上的字、分组名离旁边的框至少多远（平板上的像素）
LANE = 14         # 折行时几条绕下去、走通道的连线之间隔多远
BAND_GAP = 56     # 折行时上下两行之间至少隔多远
ARROW_RUN = 24    # 折行的线进框前、出框后那段横线在平板上至少多长（像素）：箭头最长 16（app.js arrowHead 13～16），
                  # 拐角后先直走 8 再起箭头（2026-12-07 看图检查，暂定）
H_CAP = 1200      # 换排法时平板上画出来最好不高过这么多（纸上的单位，一页纸高 1414）；只是偏好：
                  # 别的排法字都放不下框时（_rank），宁可高一点（空白本子会往下加长）（暂定）


# 小赖手写体（static/fonts/xiaolai-gb2312.woff2）里比下面 text_w 那几档宽的字，取的宽度不比字体窄（单位：一个字宽）。
# 2026-12-07 用 fontTools 量的字宽（hmtx ÷ unitsPerEm）：M .863 W .865 % .866 @ .864；m .817 N .774 # .773；
# H .745 G .738 Q .725 & .724 w .714；n .601 u .595 $ .58 o .571 e .571 a .568 h .567 q .565；
# § ¨ ± ´ ¶ · × ÷ 都是 1。别的 ASCII 都不比所在那一档宽（大写 ≤ .717、数字 .595、别的 ≤ .559）
_WIDER = {c: w for cs, w in (("MW%@", 0.87), ("mN#", 0.82), ("HGQ&w", 0.75), ("nu$oeahq", 0.61), ("§¨±´¶·×÷", 1.0)) for c in cs}


def text_w(s, fs=FS):
    """一行字大约多宽（按平板上的小赖手写体量过，宁宽勿窄）：汉字、全角符号、希腊字母和 … → 这类一个字宽，
    大写字母 0.72 个，数字 0.6，别的西文 0.56；比这几档宽的字（m、w、M、W、%、@、×、· 这些）按 _WIDER。
    U+0180 以上的拉丁字母字体里没有，平板用别的字体画，没量过，按 0.6 算。"""
    w = 0.0
    for c in s:
        o = ord(c)
        if c in _WIDER:
            w += fs * _WIDER[c]
        elif o < 0x80:
            w += fs * (0.72 if "A" <= c <= "Z" else 0.6 if "0" <= c <= "9" else 0.56)
        elif o < 0x250:  # 带重音的拉丁字母
            w += fs * 0.6
        else:
            w += fs
    return w


def tablet_k(w):
    """平板把 w 宽的图缩放多少（最窄的页）。"""
    return min(K_HI, max(K_LO, FIT_W / w))


def tablet_fs(k, size=FS):
    """平板上示意图里的字号（缩放 k 时）。"""
    return min(FS_HI, max(FS_LO, size * math.sqrt(k)))


def label_spot(s, lw, lh, gap, side=1, shift=0.0):
    """连线 s（line / curve，pts 至少两点）上 lw × lh 的一行字放在哪，返回字的中心。
    取线的中段：曲线点数是单数时取正中那一点（曲线经过它），否则取正中那一段的中点；从那里沿法线让开，
    让到字的框离线 gap：横的线写在上面，竖的写在右边，斜的往上斜着让，曲线写在弯出去的那边。
    side=-1 写到线的另一边，shift 沿线挪开中段长的几分之几（平板让位时试这几处）。平板 app.js 的 edgeSpot 和这里一样算。"""
    p = s["pts"]
    n = len(p)
    curve = s.get("type") == "curve" and n >= 3
    if curve and n % 2:
        i = n // 2
        c, tx, ty = p[i], p[i + 1][0] - p[i - 1][0], p[i + 1][1] - p[i - 1][1]
        seg = math.hypot(tx, ty) / 2
    else:
        i = (n - 1) // 2
        a, b = p[i], p[i + 1]
        c, tx, ty = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), b[0] - a[0], b[1] - a[1]
        seg = math.hypot(tx, ty)
    L = math.hypot(tx, ty) or 1.0
    tx, ty = tx / L, ty / L
    nx, ny = ty, -tx
    if ny > 1e-6 or (abs(ny) <= 1e-6 and nx < 0):
        nx, ny = -nx, -ny
    if curve:
        mx, my = (p[0][0] + p[-1][0]) / 2, (p[0][1] + p[-1][1]) / 2
        if (c[0] - mx) * nx + (c[1] - my) * ny < -1e-6:
            nx, ny = -nx, -ny
    d = lw / 2 * abs(nx) + lh / 2 * abs(ny) + gap
    return c[0] + side * nx * d + shift * seg * tx, c[1] + side * ny * d + shift * seg * ty


def _short(s, n):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1] + "…"


def clean(obj):
    """{nodes, edges, groups, dir} → (nodes, edges, groups, dir)；没有能画的节点返回 None。
    nodes 每项是字符串或 {id, text, shape: box|round}；edges 的 from/to 可以写节点的 id 或文字。"""
    nodes, ids, by_text = [], set(), {}
    for n in obj.get("nodes") if isinstance(obj.get("nodes"), list) else []:
        if isinstance(n, str):
            n = {"text": n}
        if not isinstance(n, dict) or not isinstance(n.get("text"), str) or not n["text"].strip():
            continue
        nid = str(n.get("id") or n["text"]).strip()[:40]
        if nid in ids:
            continue
        ids.add(nid)
        node = {"id": nid, "text": _short(n["text"], MAX_TEXT)}
        if n.get("shape") == "round":
            node["shape"] = "round"
        nodes.append(node)
        by_text.setdefault(n["text"].strip(), nid)
        if len(nodes) >= MAX_NODES:
            break
    if not nodes:
        return None
    ref = lambda v: (v if v in ids else by_text.get(v)) if isinstance(v, str) else None  # noqa: E731
    edges = []
    for e in obj.get("edges") if isinstance(obj.get("edges"), list) else []:
        if not isinstance(e, dict):
            continue
        a, b = ref(e.get("from")), ref(e.get("to"))
        if not a or not b or a == b:
            continue
        edge = {"from": a, "to": b}
        if isinstance(e.get("text"), str) and e["text"].strip():
            edge["text"] = _short(e["text"], 10)
        if e.get("dash") is True:
            edge["dash"] = True
        edges.append(edge)
        if len(edges) >= MAX_EDGES:
            break
    groups = []
    for g in obj.get("groups") if isinstance(obj.get("groups"), list) else []:
        if not isinstance(g, dict):
            continue
        members = [x for x in (ref(v) for v in g.get("nodes") or []) if x]
        if members:
            group = {"nodes": list(dict.fromkeys(members))}
            if isinstance(g.get("text"), str) and g["text"].strip():
                group["text"] = _short(g["text"], MAX_TEXT)
            groups.append(group)
        if len(groups) >= MAX_GROUPS:
            break
    direction = obj.get("dir") if obj.get("dir") in ("LR", "TB") else None
    return nodes, edges, groups, direction


def _ranks(ids, edges):
    """按最长路径分层；回头的连线（成环的那几条）不算。返回 ({id: 层号}, 回头的连线下标)。"""
    out = {i: [] for i in ids}
    for k, e in enumerate(edges):
        out[e["from"]].append((e["to"], k))
    state, back = {}, set()

    def dfs(u):
        state[u] = 1
        for v, k in out[u]:
            if state.get(v) == 1:
                back.add(k)
            elif not state.get(v):
                dfs(v)
        state[u] = 2

    for i in ids:
        if not state.get(i):
            dfs(i)
    rank = {i: 0 for i in ids}
    for _ in ids:  # 最多走 节点数 遍就稳定了（没有环）
        changed = False
        for k, e in enumerate(edges):
            if k not in back and rank[e["to"]] < rank[e["from"]] + 1:
                rank[e["to"]] = rank[e["from"]] + 1
                changed = True
        if not changed:
            break
    return rank, back


def _order(layers, edges, group_of):
    """同一层里的顺序：上下各扫几遍，按相邻层的平均位置排；同一组的挨在一起。"""
    pos = {n: k for layer in layers for k, n in enumerate(layer)}
    nbr = {}
    for e in edges:
        nbr.setdefault(e["from"], []).append(e["to"])
        nbr.setdefault(e["to"], []).append(e["from"])
    for sweep in range(4):
        seq = range(1, len(layers)) if sweep % 2 == 0 else range(len(layers) - 2, -1, -1)
        for li in seq:
            layer = layers[li]
            bary = {}
            for n in layer:
                ps = [pos[m] for m in nbr.get(n, []) if m in pos and m not in layer]
                bary[n] = sum(ps) / len(ps) if ps else pos[n]
            gmin = {}
            for n in layer:
                g = group_of.get(n)
                if g is not None:
                    gmin[g] = min(gmin.get(g, math.inf), bary[n])
            layer.sort(key=lambda n: (gmin.get(group_of.get(n), bary[n]), group_of.get(n, -1), bary[n]))
            for k, n in enumerate(layer):
                pos[n] = k
    return layers


def _clip(c, w, h, toward, gap=4):
    """从节点中心 c 朝 toward 方向，到框边（再留 gap）的那一点。"""
    dx, dy = toward[0] - c[0], toward[1] - c[1]
    if dx == 0 and dy == 0:
        return list(c)
    t = min((w / 2 + gap) / abs(dx) if dx else math.inf, (h / 2 + gap) / abs(dy) if dy else math.inf)
    return [c[0] + dx * t, c[1] + dy * t]


def layout(nodes, edges, groups, direction=None):
    """返回 {"shapes": [...], "w": ..., "h": ...}，坐标从左上角起。
    从左往右排（给了 dir: "LR"，或没给方向、二到四层）时先排成一行，平板上要缩到 K_WRAP 以下就折成两行、三行……
    取第一个不用缩到那么小、也不太高的（折到一行只放一层之前，先试从上往下排）；都不行按 _rank 取。
    没有连线、只有一层（排成一行）的也一样，一行太长就折成几行；给了 dir: "LR" 摞成一列而太高的，也试排成一行、折成几行。
    从上往下排而有一层太宽的（比如一个分出七八个），或者高过 MAX_WH 的（层太多），也试一下从左往右，按 _rank 取
    （给了 dir: "TB" 也一样，当成偏好）。最后宽或高还超过 MAX_WH 的，整张按比例缩进去（这时框比按平板字号留的小，
    框里的字靠平板缩字兜底）。"""
    ids = [n["id"] for n in nodes]
    rank, back = _ranks(ids, edges)
    n_layers = max(rank.values()) + 1
    if direction is None:
        direction = "LR" if 2 <= n_layers <= 4 else "TB"
    group_of = {}
    for gi, g in enumerate(groups):
        for n in g["nodes"]:
            group_of.setdefault(n, gi)
    layers = [[i for i in ids if rank[i] == L] for L in range(n_layers)]
    layers = _order(layers, edges, group_of)
    args = (nodes, edges, groups, rank, back)
    if direction == "TB":
        out = _tb(args, layers)
        # 从上往下排太宽（有一层节点太多），或者高过 MAX_WH（层太多，末尾要整张缩小，平板上缩放顶到 2 时框比字窄）：
        # 也试从左往右（会折行），按 _rank 取（太高的这条 2026-12-07 外部审查 M3 加的）
        if (out["k"] < K_WRAP or out["h"] > MAX_WH) and n_layers >= 2:
            o = _lr(args, layers)
            if _rank(o) > _rank(out):
                out = o
    else:
        out = _lr(args, layers)
        if n_layers == 1 and _tall(out):  # 只有一层（没有连线）、从左往右摞成一列太高：也试从上往下（排成一行，太长折成几行），按 _rank 取
            o = _tb(args, layers)         # （2026-12-07 外部审查建议 5，暂定）
            if _rank(o) > _rank(out):
                out = o
    big = max(out["w"], out["h"])
    if big > MAX_WH:  # 服务把宽高夹在 MAX_WH 以内，形状不跟着缩：整张按比例缩进去，免得画出让出来的那块地方（字放不下的平板会缩字）
        f = MAX_WH / big
        for s in out["shapes"]:
            for key in ("x", "y", "w", "h", "cx", "cy", "rx", "ry"):
                if key in s:
                    s[key] = round(s[key] * f, 1)
            if "pts" in s:
                s["pts"] = [[round(p[0] * f, 1), round(p[1] * f, 1)] for p in s["pts"]]
        out["w"], out["h"] = min(MAX_WH, round(out["w"] * f, 1)), min(MAX_WH, round(out["h"] * f, 1))
    return {"shapes": out["shapes"], "w": out["w"], "h": out["h"]}


def _tall(o):
    """排出来太高：服务把高夹在 MAX_WH 以内，平板上画出来（高 × k）超过 H_CAP 就差不多一整页了。"""
    return o["h"] > MAX_WH or o["h"] * o["k"] > H_CAP


def _rank(o):
    """几种排法都不理想时比哪个好（大的好）：先看字放不放得下（宽过 FIT_W / K_LO 时平板缩到底还嫌宽，
    layout 末尾要整张缩小，框比留的小，字就出框；高过 MAX_WH 也要整张缩），再看连线穿过别的框几回（少的好，暂定），
    再看高不高，不高的比谁缩得少，高的比谁在平板上矮。"""
    fits = o["w"] <= FIT_W / K_LO + 1e-6 and o["h"] <= MAX_WH
    tall = _tall(o)
    return (fits, -o["x"], not tall, -o["h"] * o["k"] if tall else o["k"])


def _lr(args, layers):
    """从左往右排：先排成一行，太宽就每行少放几层，取第一个不用缩到 K_WRAP 以下、也不太高、
    连线穿框不比排成一行时多的；折到一行只放一层之前先试从上往下排（同样的条件）；都不行按 _rank 取（同样好的取行少的）。"""
    cands, seen = [], set()
    for rows in range(1, len(layers) + 1):
        per = math.ceil(len(layers) / rows)  # 一行几层
        if per in seen:
            continue
        seen.add(per)
        if per == 1 and len(layers) > 1:
            # 一行只放一层：折行的线要从框的右边绕到整张图的左边，成了 S 形；先试从上往下排（直线连下来），一样按上面的条件取
            # （2026-12-07 外部审查建议 1，暂定）
            o = _fit(args, layers, "TB", 0)
            if not _tall(o) and o["k"] >= K_WRAP and o["x"] <= base:
                return o
            cands.append(o)
        o = _fit(args, layers, "LR", per, split=per < len(layers))
        if not cands:
            base = o["x"]  # 排成一行时穿过几回
        if not _tall(o) and o["k"] >= K_WRAP and o["x"] <= base:
            return o
        cands.append(o)
    return max(cands, key=_rank)


def _tb(args, layers):
    """从上往下排。只有一层（没有连线，排成一行）而一行太长时，每行少放几个，取法和 _lr 一样。"""
    out = _fit(args, layers, "TB", 0)
    if len(layers) == 1 and out["k"] < K_WRAP:
        row, cands = layers[0], [out]
        for rows in range(2, len(row) + 1):
            per = math.ceil(len(row) / rows)
            if per == math.ceil(len(row) / (rows - 1)):
                continue
            o = _fit(args, [row[i:i + per] for i in range(0, len(row), per)], "TB", 0, split=True)
            if not _tall(o) and o["k"] >= K_WRAP:
                return o
            cands.append(o)
        return max(cands, key=_rank)
    return out


def _fit(args, layers, direction, per, split=False):
    """按平板最后的缩放 k 定框和间距：框按 kk 留，算出图宽再看平板实际缩到多少；实际的 k 不比 kk 小才算留够了
    （k 越大，框放大得比字快，按小的 kk 留的在大的 k 下也够），不够就按小一点的 kk 再排一遍。
    斜着的连线上的字会往旁边让，排出来压到框的，把那两层之间拉开一点再排（extra 记着各处多拉开了多少）。"""
    kk, extra, widened = K_HI, {}, 0
    for _ in range(36):
        out = _place(*args, layers, direction, per, kk, split, extra)
        if out["more"] and widened < 12:  # 拉开十二回还压着就算了（平板那边还会让）
            widened += 1
            for key, v in out["more"].items():
                extra[key] = extra.get(key, 0.0) + v
            continue
        if tablet_k(out["w"]) >= kk - 1e-9:
            break
        kk = tablet_k(out["w"]) * 0.97
    out["k"] = tablet_k(out["w"])
    out["x"] = _crossings(out)
    return out


def _meets(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _plan(edges, rank, back, layers, per):
    """折了行时，回头的、跳过几层的连线怎么走（只看分层，不看坐标）。返回 {连线下标: {"ends": (起点, 终点), "margin": 绕哪边}}：
    每一头是 (第几条通道, 从哪边出来, 侧面朝哪边)。通道 c 在第 c 行上面（0 是整张图上面，行数那条是整张图下面）；
    从框的上沿出来到它上面那条通道，下沿出来到下面那条；同一列里那边还有别的框，就从侧面出来（"side"），朝横线另一头那边。
    两头的通道不是同一条时，margin 是从图的哪边（"L" / "R"）绕过去，取近的那边。"""
    plan = {}
    for k, e in enumerate(edges):
        u, v = e["from"], e["to"]
        ru, rv = rank[u], rank[v]
        if ru == rv or (k not in back and rv == ru + 1):  # 同一列的照旧弯线；相邻两层是直线或折行的线
            continue
        bu, bv = ru // per, rv // per

        def opts(n):
            layer, b = layers[rank[n]], rank[n] // per
            return ((b, "top" if layer[0] == n else "side"), (b + 1, "bottom" if layer[-1] == n else "side"))

        best = None
        for cu, ku in opts(u):
            for cv, kv in opts(v):
                # 先要两头在同一条通道（不用绕），再要少从侧面出来；同一行里往后跳的走下面、回头的走上面
                cost = (cu != cv) * (100 + 10 * abs(cu - cv)) + 30 * ((ku == "side") + (kv == "side"))
                if bu == bv and cu != (bu + 1 if rv > ru else bu):
                    cost += 5
                if best is None or cost < best[0]:
                    best = (cost, cu, ku, cv, kv)
        _, cu, ku, cv, kv = best
        su, sv = ru % per, rv % per  # 在第几列
        margin = None
        if cu != cv:
            margin = "R" if (per - 1 - su) + (per - 1 - sv) < su + sv else "L"
        far = {None: None, "L": -1, "R": per}[margin]
        side = lambda s, other: "L" if other < s else "R"  # noqa: E731
        plan[k] = {"ends": ((cu, ku, side(su, sv if far is None else far)), (cv, kv, side(sv, su if far is None else far))),
                   "margin": margin}
    return plan


def _mid_on(pts, h):
    """折线的第 h 段（横着走的那段）拆成几段，让 label_spot 取的正中那一段落在它上面（字写在它正中的上方）。"""
    n, m = len(pts), 1
    while True:
        i = (n + m - 2) // 2  # 拆成 m 段以后，label_spot 取的那一段
        t, rest = i - h, h + m - 1 - i
        if t >= 0 and rest >= 0 and (m == 1 or (t >= 1 and rest >= 1)):
            break
        m += 1
    if m == 1:
        return pts
    (x0, y0), (x1, y1) = pts[h], pts[h + 1]
    at = lambda f: [x0 + (x1 - x0) * f, y0 + (y1 - y0) * f]  # noqa: E731
    mid = [at(0.25 * j / t) for j in range(1, t + 1)] + [at(0.75 + 0.25 * j / rest) for j in range(rest)]
    return pts[:h + 1] + mid + pts[h + 1:]


def _curve_pts(p, steps=12):
    """曲线照平板 smoothPath 的画法（Catmull-Rom 转三次贝塞尔，不算抖）取点。"""
    out = [tuple(p[0])]
    for i in range(len(p) - 1):
        p0, p1, p2 = p[i - 1] if i else p[i], p[i], p[i + 1]
        p3 = p[i + 2] if i + 2 < len(p) else p2
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        for j in range(1, steps + 1):
            t = j / steps
            s = 1 - t
            out.append(tuple(s ** 3 * p1[d] + 3 * s * s * t * c1[d] + 3 * s * t * t * c2[d] + t ** 3 * p2[d] for d in (0, 1)))
    return out


def _seg_in_box(p, q, b):
    """线段 pq 进没进框 b 里头（只碰到边不算）。"""
    t0, t1 = 0.0, 1.0
    dx, dy = q[0] - p[0], q[1] - p[1]
    for d, r in ((-dx, p[0] - b[0]), (dx, b[2] - p[0]), (-dy, p[1] - b[1]), (dy, b[3] - p[1])):
        if d == 0:
            if r <= 0:
                return False
        elif d < 0:
            t0 = max(t0, r / d)
        else:
            t1 = min(t1, r / d)
    return t0 < t1


def _crossings(out):
    """有几回连线穿过不是它两头的框（框四周再放宽 2：平板画的线有点抖）。"""
    boxes = []
    for s in out["_nodes"]:
        if s["type"] == "ellipse":
            boxes.append((s["cx"] - s["rx"] - 2, s["cy"] - s["ry"] - 2, s["cx"] + s["rx"] + 2, s["cy"] + s["ry"] + 2))
        else:
            boxes.append((s["x"] - 2, s["y"] - 2, s["x"] + s["w"] + 2, s["y"] + s["h"] + 2))
    n = 0
    for s, i, j in out["_edges"]:
        pts = _curve_pts(s["pts"]) if s["type"] == "curve" else s["pts"]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        near = (min(xs), min(ys), max(xs), max(ys))
        for m, b in enumerate(boxes):
            if m in (i, j) or near[0] > b[2] or near[2] < b[0] or near[1] > b[3] or near[3] < b[1]:
                continue
            if any(_seg_in_box(p, q, b) for p, q in zip(pts, pts[1:])):
                n += 1
    return n


def _place(nodes, edges, groups, rank, back, layers, direction, per, kk, split, extra):
    """按平板缩放 kk 排一遍。direction 是 "TB"（layers 里一组一行，从上往下）或 "LR"（一层一列，每 per 层折一行）。
    split：分组被折到几行里时每行画一个框。extra：哪两层之间多拉开多少（LR 是第几列之后，TB 是第几行之后）。"""
    fs = tablet_fs(kk)
    em = max(float(FS), fs / kk)  # 平板上的一个字在图的坐标里多大（至少 20，k ≥ 1 时和原来一样）
    px = 1 / kk                   # 平板上的一个像素在图的坐标里多长
    title = max(float(TITLE), 1.3 * em + 4 * px)  # 分组名占的高度
    lbl = lambda t: (text_w(t, em) + 2 * px, 1.2 * em)  # noqa: E731  连线上的字的宽高（平板量字时多加 2）
    group_of = {}
    for gi, g in enumerate(groups):
        for n in g["nodes"]:
            group_of.setdefault(n, gi)

    size = {}
    for n in nodes:
        tw = text_w(n["text"], em) + 2 * px
        h = max(float(NODE_H), 1.5 * em + 8 * px)
        if n.get("shape") == "round":
            # 椭圆 rx = w/2 + 4、ry = h/2 + 2（下面画的）；在字的上下沿（中心上下 0.6 个字）那里也要比字宽
            q = min(0.9, 0.6 * em / (h / 2 + 2))
            need = 2 * ((tw + 6 * px) / (2 * math.sqrt(1 - q * q)) - 4)
        else:
            need = tw + PAD_IN * px
        size[n["id"]] = (max(84.0, text_w(n["text"]) + 30, need), h)

    top = PAD + (title if groups else 0)
    center = {}
    lanes = {}  # 折行时绕下去的连线：连线下标 → (右边竖线的 x, 中间横线的 y, 左边竖线的 x)
    plan = {}   # 折行时回头的、跳层的连线怎么走（_plan）
    row_of = {n: li for li, layer in enumerate(layers) for n in layer}
    piece = (lambda n: rank[n] // per) if direction == "LR" else (lambda n: row_of[n])  # 在第几行
    # 分组画几个框：折成几行时一组被拆开，每行一个框，组名写在第一个上（框多了会被服务截掉，放不下就还是画一个大框）。
    # 先定下来，留组名的地方按写组名的那个框算
    spare = MAX_SHAPES - len(nodes) - len(edges) - 2 * len(groups)  # 还能多画几个框
    gparts = []
    for g in groups:
        parts = [g["nodes"]]
        if split:
            by_piece = {}
            for n in g["nodes"]:
                by_piece.setdefault(piece(n), []).append(n)
            if len(by_piece) - 1 <= spare:
                parts = [by_piece[b] for b in sorted(by_piece)]
                spare -= len(parts) - 1
        gparts.append(parts)
    if direction == "LR":
        n_bands = math.ceil(len(layers) / per)
        # 同一列里换组的地方多留出写组名的地方
        gap = lambda layer, k: GAP_NODE + (title if groups and group_of.get(layer[k]) != group_of.get(layer[k + 1]) else 0)  # noqa: E731
        col_h = [sum(size[n][1] for n in layer) + sum(gap(layer, k) for k in range(len(layer) - 1)) for layer in layers]
        cw = [0.0] * per  # 每一行的第几列：各行对齐，取最宽的
        for L, layer in enumerate(layers):
            cw[L % per] = max(cw[L % per], max(size[n][0] for n in layer))
        gaps = [GAP_RANK + extra.get(s, 0.0) for s in range(per - 1)]
        for k, e in enumerate(edges):  # 相邻两列之间放得下连线上的字（两头再各离框 LB_MARGIN）
            a, b = rank[e["from"]], rank[e["to"]]
            if e.get("text") and k not in back and b == a + 1 and a // per == b // per:
                gaps[a % per] = max(gaps[a % per], lbl(e["text"])[0] + 2 * LB_MARGIN * px + 8)
        for g, parts in zip(groups, gparts):  # 组名从写它的那个框的左边往右写：比框宽时，伸到框右边那一列之前要停住
            cols = sorted({rank[n] % per for n in parts[0]})  # 那个框占第几列到第几列（折成几行时只看第一个框）
            s0, s1 = cols[0], cols[-1]
            if g.get("text") and s1 < per - 1:
                w0 = max(size[n][0] for n in parts[0] if rank[n] % per == s0)  # 框的左边是这一列里最宽的那个的左边
                span = sum(cw[s0:s1 + 1]) + sum(gaps[s0:s1])
                gaps[s1] = max(gaps[s1], text_w(g["text"], em) + 4 + LB_MARGIN * px + (cw[s0] - w0) / 2 - span)
        wraps = [[] for _ in range(n_bands)]  # 第 b 行末尾绕到第 b+1 行开头的连线
        for k, e in enumerate(edges):
            a, b = rank[e["from"]], rank[e["to"]]
            if k not in back and b == a + 1 and a // per != b // per:
                wraps[a // per].append(k)
        plan = _plan(edges, rank, back, layers, per) if n_bands > 1 else {}  # 折了行时回头的、跳层的连线
        # 竖着走的道：从侧面出来的那一头走列与列之间的空当（第几个空当、第几条），在最左、最右那列的走图的左右两边；
        # 两头不在同一条通道的从图的左右两边绕。先排好第几条，空当里有的加宽
        vlane, n_gap, n_side = {}, {}, {"L": 0, "R": 0}
        for k, p in plan.items():
            for end, (ch, kind, d) in enumerate(p["ends"]):
                if kind == "side":
                    s = rank[edges[k]["to" if end else "from"]] % per - (d == "L")
                    if 0 <= s < per - 1:
                        vlane[k, end] = ("g", s, n_gap.get(s, 0))
                        n_gap[s] = n_gap.get(s, 0) + 1
                    else:
                        vlane[k, end] = (d, n_side[d])
                        n_side[d] += 1
            if p["margin"]:
                vlane[k, "m"] = (p["margin"], n_side[p["margin"]])
                n_side[p["margin"]] += 1
        for s, m in n_gap.items():
            gaps[s] += 8 + m * LANE
        col_x = [float(PAD)]
        for s in range(per - 1):
            col_x.append(col_x[-1] + cw[s] + gaps[s])
        band_h = [max(col_h[b * per:(b + 1) * per]) for b in range(n_bands)]
        right, left = col_x[-1] + cw[-1], col_x[0]
        # 绕到图外的竖线离最外那列多远：原来 18；平板缩得小时进框前那段横线（再减去离框的 4）放不下一个箭头，
        # 按平板上 ARROW_RUN 留（2026-12-07 看图检查）
        edge_out = max(18.0, ARROW_RUN * px + 4)
        Qm = max(len(w) for w in wraps)  # 绕的道在折行的线外面
        col_cx = lambda n: col_x[rank[n] % per] + cw[rank[n] % per] / 2  # noqa: E731
        lane_x = lambda v: (col_x[v[1]] + cw[v[1]] + 8 + v[2] * LANE if v[0] == "g"  # noqa: E731
                            else right + edge_out + (Qm + v[1]) * LANE if v[0] == "R" else left - edge_out - (Qm + v[1]) * LANE)
        rel = {}  # 节点中心离所在那一行顶上多远
        for L, layer in enumerate(layers):
            yy = (band_h[L // per] - col_h[L]) / 2
            for k, n in enumerate(layer):
                rel[n] = yy + size[n][1] / 2
                yy += size[n][1] + (gap(layer, k) if k < len(layer) - 1 else 0)
        # 从框的上沿、下沿出来的：同一条边上有几条就分开，按横线往哪边去排（不交叉）
        end_x, ports = {}, {}
        for k, p in plan.items():
            for end, (ch, kind, d) in enumerate(p["ends"]):
                n = edges[k]["to" if end else "from"]
                if kind == "side":
                    end_x[k, end] = lane_x(vlane[k, end])
                else:
                    ports.setdefault((n, kind), []).append((k, end))
        for (n, kind), lst in ports.items():
            lst.sort(key=lambda ke: lane_x(vlane[ke[0], "m"]) if plan[ke[0]]["margin"] else col_cx(edges[ke[0]]["from" if ke[1] else "to"]))
            sp = min(LANE, (size[n][0] - 16) / (len(lst) - 1)) if len(lst) > 1 else 0
            for j, ke in enumerate(lst):
                end_x[ke] = col_cx(n) + (j - (len(lst) - 1) / 2) * sp
        # 同一列上下两行连起来、线上有字的：两头左右错开，横着那段放得下字（不然字压在竖线上）。两头本来就差得不够远
        # （比如一头的框边上排着几条线，它不在正中）也错开；都往外挪，挪的时候夹在框边上（离框的左右边至少 8，和上面排开的一样），
        # 一头顶到了，剩下的让另一头多挪（2026-12-07 外部审查 M2）
        edge_room = lambda n: (col_cx(n) - size[n][0] / 2 + 8, col_cx(n) + size[n][0] / 2 - 8)  # noqa: E731
        for k, p in plan.items():
            if p["margin"] or not edges[k].get("text") or any(kind == "side" for _, kind, _ in p["ends"]):
                continue
            u, v = edges[k]["from"], edges[k]["to"]
            a = max(4.0, min(lbl(edges[k]["text"])[0] / 2 + LB_MARGIN * px, min(size[u][0], size[v][0]) / 2 - 8))
            x0, x1 = end_x[k, 0], end_x[k, 1]
            want = 2 * a - abs(x1 - x0)
            if want <= 0:
                continue
            d = -1 if x1 < x0 - 0.5 else 1  # 起点往 −d 那边挪、终点往 d 那边挪（差不多对齐时起点往左）
            (lo0, hi0), (lo1, hi1) = edge_room(u), edge_room(v)
            room0 = max(0.0, x0 - lo0 if d > 0 else hi0 - x0)
            room1 = max(0.0, hi1 - x1 if d > 0 else x1 - lo1)
            m0 = min(room0, max(want / 2, want - room1))
            m1 = min(room1, want - m0)
            end_x[k, 0], end_x[k, 1] = x0 - d * m0, x1 + d * m1
        # 通道里横着走的线：(连线下标, 第几段) → 两头的 x、两头各往上还是往下连、写不写字。通道 c 在第 c 行上面
        chan = [[] for _ in range(n_bands + 1)]
        for b in range(n_bands):
            # 折行的线：上面那行先后次序在前的走外圈（横线在下、右边竖线在外、左边竖线在里），两行里次序一样的几条就不交叉
            wraps[b].sort(key=lambda k: (rel[edges[k]["from"]], rel[edges[k]["to"]]))
            for k in reversed(wraps[b]):
                chan[b + 1].append({"key": (k, 0), "sec": 1, "w": 0, "text": bool(edges[k].get("text"))})
        for k, p in plan.items():
            ends = []
            for end, (ch, kind, d) in enumerate(p["ends"]):
                n = edges[k]["to" if end else "from"]
                ends.append((end_x[k, end], ch, "up" if ch == rank[n] // per + 1 else "down"))  # 框在通道上面就往上连
            text = bool(edges[k].get("text"))
            if p["margin"]:
                xm, (cu, cv) = lane_x(vlane[k, "m"]), (ends[0][1], ends[1][1])
                parts = [((k, 0), cu, [ends[0][0], xm], [ends[0][2], "up" if cv < cu else "down"], text),
                         ((k, 1), cv, [xm, ends[1][0]], ["up" if cu < cv else "down", ends[1][2]], False)]
            else:
                parts = [((k, 0), ends[0][1], [ends[0][0], ends[1][0]], [ends[0][2], ends[1][2]], text)]
            for key, c, xs, att, tx in parts:
                sec = 0 if att == ["up", "up"] else 2 if att == ["down", "down"] else 1
                chan[c].append({"key": key, "sec": sec, "w": abs(xs[1] - xs[0]), "text": tx})
        for c in chan:  # 两头都往上连的靠上、窄的在里；都往下连的靠下、窄的在里；一上一下的（折行的线在前）在中间
            c.sort(key=lambda t: (t["sec"], t["w"] if t["sec"] == 0 else -t["w"] if t["sec"] == 2 else 0))
        lbl_h = lbl("字")[1] + 2 * LB_GAP * px  # 线上有字：字写在线的上方，这条线和上一条之间放得下字
        ty = {}

        def stack_down(tracks, y):  # 从上一行的底下往下一条条排，返回最后一条的 y
            for i, t in enumerate(tracks):
                y += ((lbl_h + 10) if t["text"] else 24) if i == 0 else (max(LANE, lbl_h + 4) if t["text"] else LANE)
                ty[t["key"]] = y
            return y

        band_y, y = [], top
        for b in range(n_bands):
            band_y.append(y)
            bottom = y + band_h[b]
            y = bottom + max(BAND_GAP, stack_down(chan[b + 1], bottom) - bottom + 24) + (title if groups else 0)
        y, prev = top - (title if groups else 0), None  # 整张图上面那条通道：挨着第一行的先排，往上一条条排
        for t in reversed(chan[0]):
            y -= 24 if prev is None else (max(LANE, lbl_h + 4) if prev["text"] else LANE)
            ty[t["key"]] = y
            prev = t
        for L, layer in enumerate(layers):
            for n in layer:
                center[n] = (col_cx(n), band_y[L // per] + rel[n])
        for b in range(n_bands):
            Q = len(wraps[b])
            for q, k in enumerate(wraps[b]):
                lanes[k] = (right + edge_out + (Q - 1 - q) * LANE, ty[k, 0], left - edge_out - q * LANE)
    else:
        # 同一行里相邻两个之间隔多远：GAP_NODE，加上并排的连线上的字叠了时多拉开的（extra 里 ("h", 第几行, 第几个空当)，
        # 下面 more 那一段记的）；组名比框宽时，伸到右边那个之前要停住（和从左往右排时留列间距一样算）（2026-12-07 外部审查 S2）
        hgap = [[GAP_NODE + extra.get(("h", li, i), 0.0) for i in range(len(layer) - 1)] for li, layer in enumerate(layers)]
        for g, parts in zip(groups, gparts):
            if not g.get("text"):
                continue
            r0 = min(row_of[n] for n in parts[0])  # 组名写在框上方：框最上面的那一行
            layer = layers[r0]
            pos = [i for i, n in enumerate(layer) if n in parts[0]]
            i0, i1 = min(pos), max(pos)
            if i1 < len(layer) - 1:
                nxt = 14 if group_of.get(layer[i1 + 1]) is not None else 0  # 右边那个也在组里：停在它的虚线框（和组名）之前
                span = sum(size[n][0] for n in layer[i0:i1 + 1]) + sum(hgap[r0][i0:i1])
                hgap[r0][i1] = max(hgap[r0][i1], text_w(g["text"], em) + 4 + LB_MARGIN * px + nxt - span)
        row_w = [sum(size[n][0] for n in layer) + sum(hgap[li]) for li, layer in enumerate(layers)]
        row_h = [max(size[n][1] for n in layer) for layer in layers]
        Wm = max(row_w)
        vgap = max(float(GAP_RANK), lbl("字")[1] + 2 * LB_GAP * px + 16)  # 竖着的连线中间放得下一行字
        y = top
        for li, layer in enumerate(layers):
            x = PAD + (Wm - row_w[li]) / 2
            for i, n in enumerate(layer):
                center[n] = (x + size[n][0] / 2, y + row_h[li] / 2)
                x += size[n][0] + (hgap[li][i] if i < len(layer) - 1 else 0)
            y += row_h[li] + vgap + extra.get(li, 0.0) + (title if groups else 0)

    shapes = []  # 分组的虚线框等连线排好了再算（要包住组里连线上的字），放在最前面
    node_box, node_shapes, edge_shapes = [], [], []  # 后两个给 _crossings 数穿框用
    idx = {n["id"]: i for i, n in enumerate(nodes)}
    for n in nodes:
        (cx, cy), (w, h) = center[n["id"]], size[n["id"]]
        if n.get("shape") == "round":
            shapes.append({"type": "ellipse", "cx": cx, "cy": cy, "rx": w / 2 + 4, "ry": h / 2 + 2, "text": n["text"]})
            node_box.append((cx - w / 2 - 4, cy - h / 2 - 2, cx + w / 2 + 4, cy + h / 2 + 2))
        else:
            shapes.append({"type": "rect", "x": cx - w / 2, "y": cy - h / 2, "w": w, "h": h, "text": n["text"]})
            node_box.append((cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
        node_shapes.append(shapes[-1])
    more, side_lb = {}, []  # side_lb：从上往下排时直线上的字的框（连线下标, 框），查并排的叠没叠
    lab_box = {}            # 不走通道的连线上的字的框：连线下标 → 框
    for k, e in enumerate(edges):
        a, b = center[e["from"]], center[e["to"]]
        sa, sb = size[e["from"]], size[e["to"]]
        straight = False
        if k in lanes:  # 折行：从上一行末尾的框右边出来，绕到下一行开头的框左边进去
            xr, ly, xl = lanes[k]
            p0, p1 = _clip(a, *sa, (a[0] + 1, a[1])), _clip(b, *sb, (b[0] - 1, b[1]))
            shape = {"type": "line", "pts": [p0, [xr, p0[1]], [xr, ly], [xl, ly], [xl, p1[1]], p1], "arrow": "end"}
        elif k in plan:  # 折了行时回头的、跳层的：走框外的通道（_plan），字写在头一段横线的上方
            p, legs = plan[k], []
            for end, (ch, kind, d) in enumerate(p["ends"]):
                n = e["to" if end else "from"]
                (x, y), (w, h) = center[n], size[n]
                t, xe = ty[k, 1 if end and p["margin"] else 0], end_x[k, end]
                if kind == "side":  # 从侧面出来：朝通道那边偏一点，不和直线、折行的线挤在边的正中
                    yp = y - h / 3 if ch == rank[n] // per else y + h / 3
                    legs.append([[x + w / 2 + 4 if d == "R" else x - w / 2 - 4, yp], [xe, yp], [xe, t]])
                else:
                    legs.append([[xe, y - h / 2 - 4 if kind == "top" else y + h / 2 + 4], [xe, t]])
            xm = lane_x(vlane[k, "m"]) if p["margin"] else None
            mid = [[xm, ty[k, 0]], [xm, ty[k, 1]]] if p["margin"] else []
            shape = {"type": "line", "pts": _mid_on(legs[0] + mid + legs[1][::-1], len(legs[0]) - 1), "arrow": "end"}
        elif k in back or rank[e["from"]] == rank[e["to"]] or abs(rank[e["to"]] - rank[e["from"]]) > 1:
            # 回头的、同一层的、跨层的：弯一点，不穿过别的节点
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            dx, dy = b[0] - a[0], b[1] - a[1]
            L = math.hypot(dx, dy) or 1
            bow = min(120, max(40, L * 0.2)) if k in back else min(90, max(30, L * 0.15))  # 越长弯得越开
            mid = [mx - dy / L * bow, my + dx / L * bow]
            p0, p1 = _clip(a, *sa, mid), _clip(b, *sb, mid)
            shape = {"type": "curve", "pts": [p0, mid, p1], "arrow": "end"}
        else:  # 相邻两层：从框朝着下一层的那一边的正中出来，进到下一层的框朝回来的那一边的正中（一分多时斜线不穿过别的框）
            if direction == "LR":
                p0, p1 = _clip(a, *sa, (a[0] + 1, a[1])), _clip(b, *sb, (b[0] - 1, b[1]))
            else:
                p0, p1 = _clip(a, *sa, (a[0], a[1] + 1)), _clip(b, *sb, (b[0], b[1] - 1))
            shape = {"type": "line", "pts": [p0, p1], "arrow": "end"}
            straight = True
        if e.get("text"):
            shape["text"] = e["text"]
            if k not in lanes and k not in plan:  # 字的框（按 lbl 留的大小），下面画分组框时看要不要包进去
                lw, lh = lbl(e["text"])
                cx, cy = label_spot(shape, lw, lh, LB_GAP * px)
                lab_box[k] = (cx - lw / 2, cy - lh / 2, cx + lw / 2, cy + lh / 2)
            if straight:  # 相邻两层之间的直线：字放在 label_spot 那里压到框了，就把这两层拉开（下一遍排）
                lw, lh = lbl(e["text"])
                cx, cy = label_spot(shape, lw, lh, LB_GAP * px)
                m = LB_MARGIN * px
                lb = (cx - lw / 2 - m, cy - lh / 2 - m, cx + lw / 2 + m, cy + lh / 2 + m)
                for nb in node_box:
                    if _meets(lb, nb):
                        if direction == "LR":
                            key, ov = rank[e["from"]] % per, min(lb[2] - nb[0], nb[2] - lb[0])
                        else:
                            key, ov = row_of[e["from"]], min(lb[3] - nb[1], nb[3] - lb[1])
                        more[key] = max(more.get(key, 0.0), ov + 4)
                if direction == "TB":  # 并排的叠没叠按平板上字的大小量（k > 1 时 em 按 20 留得宽，按它量会把本来不叠的也拉开）
                    rw, rh = text_w(e["text"], fs / kk) + 2 * px, 1.2 * fs / kk
                    rx, ry = label_spot(shape, rw, rh, LB_GAP * px)
                    side_lb.append((k, (rx - rw / 2, ry - rh / 2, rx + rw / 2, ry + rh / 2)))
        if e.get("dash"):
            shape["dash"] = True
        shapes.append(shape)
        edge_shapes.append((shape, idx[e["from"]], idx[e["to"]]))
    # 从上往下排时，并排的两条直线上的字叠在一起（竖线上的字写在线的右边，左边那条的字长就伸到右边那条上）：
    # 把这两条线两头所在的那两行里、它们之间的空当拉开，拉到两行字之间隔出 LB_MARGIN 的两倍（下一遍排；两头是同一个框的
    # 那一行拉不开）（2026-12-07 外部审查 S2）。只在真叠了时拉：一分几的斜线上的字挨得近但不叠的，照原来排
    pos_in = {n: i for layer in layers for i, n in enumerate(layer)}
    for i, (k1, b1) in enumerate(side_lb):
        for k2, b2 in side_lb[i + 1:]:
            if not _meets(b1, b2):
                continue
            (kl, bl), (kr, br) = sorted(((k1, b1), (k2, b2)), key=lambda t: t[1][0] + t[1][2])
            ov = bl[2] - br[0] + 2 * LB_MARGIN * px + 4
            for end in ("from", "to"):
                nl, nr = edges[kl][end], edges[kr][end]
                if row_of[nl] == row_of[nr] and pos_in[nl] < pos_in[nr]:
                    key = ("h", row_of[nl], pos_in[nr] - 1)
                    more[key] = max(more.get(key, 0.0), ov)

    # 分组：虚线框，组名写在框上方（几个框时写在第一个上，gparts 上面定的）。框先按组里的节点算（四周留 14）；
    # 组里的连线（两头都在这个框里、不走通道的）上的字跨在框边上的，框放宽到包住它，字外头也留 14
    # （竖排时字写在竖线的右边，字长了原来会跨出框的右边；2026-12-07 看图检查，暂定）。整个在框里头的不动，
    # 原来的图不变。框画在节点和连线下面
    # 从上往下排时框放宽了，压到同一行里组外的节点（那个节点自己在组里的，连它的框留的 14 一起算）：把那一行里
    # 它和组之间的空当拉开（下一遍排）。放宽之前就压着的不管（不是放宽弄的，拉开也没用）
    frames = []
    for g, parts in zip(groups, gparts):
        for pi, members in enumerate(parts):
            ms = set(members)
            x0 = min(center[n][0] - size[n][0] / 2 for n in members) - 14
            y0 = min(center[n][1] - size[n][1] / 2 for n in members) - 14
            x1 = max(center[n][0] + size[n][0] / 2 for n in members) + 14
            y1 = max(center[n][1] + size[n][1] / 2 for n in members) + 14
            base_f = (x0, y0, x1, y1)
            inner = [lb for j, lb in lab_box.items() if edges[j]["from"] in ms and edges[j]["to"] in ms]
            for _ in range(len(inner)):  # 放宽了一处，别的字可能又跨上了新的边：再看一遍
                cross = [lb for lb in inner if _meets(lb, (x0, y0, x1, y1))
                         and not (x0 <= lb[0] and y0 <= lb[1] and lb[2] <= x1 and lb[3] <= y1)]
                if not cross:
                    break
                for lb in cross:
                    x0, y0, x1, y1 = min(x0, lb[0] - 14), min(y0, lb[1] - 14), max(x1, lb[2] + 14), max(y1, lb[3] + 14)
            if direction == "TB" and (x0, y0, x1, y1) != base_f:
                mid = (base_f[0] + base_f[2]) / 2
                for n in row_of:
                    if n in ms:
                        continue
                    (cx, cy), (w, h), pad = center[n], size[n], (14 if group_of.get(n) is not None else 0)
                    nb = (cx - w / 2 - pad - 4, cy - h / 2 - pad, cx + w / 2 + pad + 4, cy + h / 2 + pad)
                    if not _meets(nb, (x0, y0, x1, y1)) or _meets((nb[0] + 4, nb[1], nb[2] - 4, nb[3]), base_f):
                        continue
                    ri, pi_n = row_of[n], pos_in[n]
                    if cx > mid and pi_n > 0:          # 在组的右边：拉开它左边那个空当
                        key, ov = ("h", ri, pi_n - 1), x1 - nb[0]
                    elif cx <= mid and pi_n < len(layers[ri]) - 1:  # 在左边：拉开它右边那个
                        key, ov = ("h", ri, pi_n), nb[2] - x0
                    else:
                        continue
                    more[key] = max(more.get(key, 0.0), ov + 4)
            frames.append({"type": "rect", "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "dash": True})
            if g.get("text") and pi == 0:
                frames.append({"type": "text", "x": x0 + 4, "y": y0 - title / 2, "text": g["text"]})
    shapes[:0] = frames

    # 整体挪到从 PAD 起，算出宽高（字按平板上的大小算进去，连线上的字按 label_spot 放的地方）
    xs, ys = [], []
    for s in shapes:
        if s["type"] == "rect":
            xs += [s["x"], s["x"] + s["w"]]
            ys += [s["y"], s["y"] + s["h"]]
        elif s["type"] == "ellipse":
            xs += [s["cx"] - s["rx"], s["cx"] + s["rx"]]
            ys += [s["cy"] - s["ry"], s["cy"] + s["ry"]]
        elif s["type"] == "text":
            xs += [s["x"], s["x"] + text_w(s["text"], em) + 2 * px]
            ys += [s["y"] - em * 0.7, s["y"] + em * 0.7]
        else:
            xs += [p[0] for p in s["pts"]]
            ys += [p[1] for p in s["pts"]]
            if s.get("text"):
                lw, lh = lbl(s["text"])
                cx, cy = label_spot(s, lw, lh, LB_GAP * px)
                xs += [cx - lw / 2, cx + lw / 2]
                ys += [cy - lh / 2, cy + lh / 2]
    dx, dy = PAD - min(xs), PAD - min(ys)
    r = lambda v: round(v, 1)  # noqa: E731
    for s in shapes:
        for kx, ky in (("x", "y"), ("cx", "cy")):
            if kx in s:
                s[kx], s[ky] = r(s[kx] + dx), r(s[ky] + dy)
        for k in ("w", "h", "rx", "ry"):
            if k in s:
                s[k] = r(s[k])
        if "pts" in s:
            s["pts"] = [[r(p[0] + dx), r(p[1] + dy)] for p in s["pts"]]
    return {"shapes": shapes, "w": r(max(xs) + dx + PAD), "h": r(max(ys) + dy + PAD), "more": more,
            "_nodes": node_shapes, "_edges": edge_shapes}
