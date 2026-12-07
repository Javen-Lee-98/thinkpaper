# 只给测试用：这是提交 a78fa83 的 inkthink/red_runs.py 原文，下面一字未改。
# 取原文：git show a78fa83:inkthink/red_runs.py（git blob fb0493f3ab24d232872dbbf03fa4e1673a94ba20）。
# 去掉这几行注释以后的 sha256 写死在 tests/test_props_answered.py 的 LegacyCopy 里。
"""一句红笔分几组写；单独的红色记号（2026-11-27 用户定，见 docs/PRODUCT.md 第 2 节同日那一条）。

一句红笔常被分成几组（「不妥，」和「同一本目的也会变化……」；划线、箭头和后面的字）。回应只指着其中一组时，
其余几组以前每次交都还算「红笔（问题）」、还要交读法。这里认出哪几组是同一句：同一句里有一组回答过，
答它的那一次交稿里已经带着的另几组也算回答过（点了「AI」以后才接着写的不算）。

单独一个红色的勾，或一短道线、一个点（不到约一个字宽；前后没有接着写的红字）是表示看过、同意，不算问题、不要读法。
更长的划线是「看这里」，照旧是问题。

只看交上来的分组（id、t0、t1、tw、bbox、red、n、erased、ids、reco）、存着的这一页和那几次交稿，现算，不改存着的数据。
单页交（server.App.save_submission）和几页一起交、整本检测（server.App.scan）都用这里。

黑字也一样常被分成几组写（2026-11-27）：「一句」的规则（sentences）黑字、红字共用，已读段落表按它把一句合成一行（paragraphs.join_sentences）。
"""
RUN_GAP_MS = 30_000            # 接着写：前一组写完到后一组开始不超过这么久（暂定）
NEAR_MIN, NEAR_MAX = 40, 150   # 挨着：两组外框之间的空隙不超过两组里较高那组的高，夹在这两个数之间（暂定）
FLAT = 4                       # 一笔的外框长边是短边的这么多倍以上，算一道线（本机没认过字时用）
DOT_BOX = 8                    # 暂定：点的轨迹最多 3，加两侧默认笔宽 2 × 2.1，向上取整
SHORT = 40                     # 一短道线、一个点：外框长边不超过这么多（约一个字宽，暂定）。更长的划线是「看这里」，照旧是问题
TICKS = set("vV√✓✔")          # 勾常被认成的字
LINES = set("一丨丿乙丶lI1|")  # 一道线常被认成的字
DASHES = set("—–-_~～、，,.。·‘’'`/\\")  # 像一道线、一个点的标点；问号、叹号不在里面（单独一个红问号是在问）
CROSSES = set("×xX✗✘╳+")      # 叉不算记号：多半是说蓝字错了，要回应


def _live(g):
    return (g.get("n") or 1) > (g.get("erased") or 0)


def _end(g):
    """这组写完的时刻：有回头补的笔画时按不算补的那一刻（tw）。"""
    for k in ("tw", "t1", "t0"):
        if isinstance(g.get(k), (int, float)):
            return g[k]
    return 0


def _box(g):
    b = g.get("bbox")
    return b if isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b) else None


def _near(a, b):
    ba, bb = _box(a), _box(b)
    gap = max(0, bb[0] - ba[2], ba[0] - bb[2], bb[1] - ba[3], ba[1] - bb[3])
    tall = max(ba[3] - ba[1], bb[3] - bb[1])
    return gap <= min(max(tall, NEAR_MIN), NEAR_MAX)


def sentences(groups):
    """连成一句的组（黑字、红字都认；2026-11-27 黑字也按这一条，见 docs/PRODUCT.md 第 2 节「黑字一句话分几组写」）：
    [[组, 组, …], …]，每句至少两组，按写的先后排。按开始时刻排好所有还在的组；一组和前一组同色（中间没有别的组）、
    停顿不超过 RUN_GAP_MS、和这一句里已有的某一组挨着（先圈一圈、再在圈旁边写字，字挨着的是圈，不是圈后面那一小笔），就接上。"""
    seq = sorted((g for g in groups if isinstance(g, dict) and g.get("id") and _live(g)
                  and isinstance(g.get("t0"), (int, float)) and _box(g)), key=lambda g: g["t0"])
    out, cur = [], []
    for g in seq:
        if (cur and bool(g.get("red")) == bool(cur[-1].get("red")) and g["t0"] - _end(cur[-1]) <= RUN_GAP_MS
                and any(_near(m, g) for m in cur)):
            cur.append(g)
            continue
        if len(cur) > 1:
            out.append(cur)
        cur = [g]
    if len(cur) > 1:
        out.append(cur)
    return out


def runs(groups):
    """连成一句的红笔组（sentences 里红字的那些）。黑字隔开红字：中间有一组黑字，前后的红字不算一句。"""
    return [s for s in sentences(groups) if s[0].get("red")]


def _answer_reqs(page):
    """每一笔被哪几次交稿的回答指着：{笔迹 id: {交稿编号, …}}（蓝字的 req 是它答的那一次交稿）。没划掉的才算；
    和平板 answeredIds 一样同时看 on、on2。"""
    reqs = {}
    for a in page.get("ai") or []:
        if not isinstance(a, dict) or a.get("dismissed") or not a.get("req"):
            continue
        for x in list(a.get("on") or []) + list(a.get("on2") or []):
            reqs.setdefault(x, set()).add(a["req"])
    return reqs


def extend_answered(groups, page, sent):
    """同一句里有一组回答过：答它的那一次交稿里已经带着的另几组，也标回答过（answered），run_of 记跟着哪一组算的。
    sent(交稿编号) 给出那一次交上去的这一页的笔迹 id（集合）；取不到给 None，就不往外推。
    点了「AI」以后才接着写的、交了以后又补过笔的组不在那一次里，照旧是问题（回答落下的时刻比它晚也不算：
    回答是答那一次交上去的内容）。只靠以前的旧记号（faded）算回答过的，不知道是哪一次答的，也不往外推。返回补标的组编号。"""
    reqs = _answer_reqs(page)
    strokes = {s.get("id"): s for s in page.get("strokes") or [] if isinstance(s, dict)}
    cache = {}

    def live(g):
        return [x for x in g.get("ids") or [] if (s := strokes.get(x)) is not None and not s.get("erasedAt") and s.get("pts")]

    def got(req):
        if req not in cache:
            cache[req] = sent(req) if sent else None
        return cache[req]

    added = []
    for run in runs(groups):
        done = [(g, set().union(*(reqs.get(x, set()) for x in live(g)))) for g in run if g.get("answered")]
        for g in run:
            mine = live(g)
            if g.get("answered") or not mine:
                continue
            src = next((m for m, rs in done for r in sorted(rs) if (ids := got(r)) is not None and set(mine) <= ids), None)
            if src is not None:
                g["answered"] = True
                g["run_of"] = src["id"]
                added.append(g["id"])
    return added


def _tick_or_line(g):
    n = (g.get("n") or 1) - (g.get("erased") or 0)
    if n > 2:
        return False
    reco = g.get("reco")
    seen = "".join(str(reco[0]).split()) if isinstance(reco, list) and reco else ""
    if any(c in CROSSES for c in seen):
        return False
    b = _box(g)
    short = bool(b) and max(b[2] - b[0], b[3] - b[1]) <= SHORT
    if n == 2:  # 两笔的只认勾（v 分两笔写）
        return bool(seen) and all(c in TICKS for c in seen)
    if seen:  # 认成的每个字都得是勾、线或像线的标点（问号、圈这类不算）；勾多大都算，线和点只认短的
        if not all(c in TICKS or c in LINES or c in DASHES for c in seen):
            return False
        return any(c in TICKS for c in seen) or short
    if not short:  # 本机没认过字：只认一个点或一短道明显的直线（横、竖）
        return False
    w, h = b[2] - b[0], b[3] - b[1]
    return max(w, h) <= DOT_BOX or max(w, h) >= FLAT * max(1, min(w, h))


def lone_marks(groups):
    """单独一个红色的勾，或一短道线、一个点：前后没有接着写的红字（不在任何一句里）、还没回答过。标 lone_mark，返回这些组的编号。
    要在本机认过字（reco）以后调；认字的范围按「还要回答」挑，所以这些组照样认过。"""
    in_run ={g["id"] for run in runs(groups) for g in run}
    out = []
    for g in groups:
        if not (isinstance(g, dict) and g.get("id") and g.get("red") and _live(g)) or g.get("answered") or g["id"] in in_run:
            continue
        if _tick_or_line(g):
            g["lone_mark"] = True
            out.append(g["id"])
    return out
