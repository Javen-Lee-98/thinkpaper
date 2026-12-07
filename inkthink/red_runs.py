"""一句红笔分几组写；单独的红色记号（2026-11-27 用户定，见 docs/PRODUCT.md 第 2 节同日那一条）。

一句红笔常被分成几组（「不妥，」和「同一本目的也会变化……」；划线、箭头和后面的字）。回应只指着其中一组时，
其余几组以前每次交都还算「红笔（问题）」、还要交读法。这里认出哪几组是同一句：同一句里有一组回答过，
答它的那一次交稿里已经带着的另几组也算回答过（点了「AI」以后才接着写的不算）。

2026-12-03（用户说「行」：「跟着算答过」改成交稿时就存证据）：交稿那一刻，服务把这一页红笔的原始证据存进交稿记录
（layout_evidence：每组那时还在的笔和位置的指纹，每一块在版面的哪一行、哪一段），以后只认这份证据，不再事后复原。
一组 g 跟着答 r 里被答的 m 算回答过，要三条都满足（暂定）：
  ① 老规矩（下面的 _legacy_pairs，就是 a78fa83 的 extend_answered）在现在的页面上认 g 跟着 r 里的 m；
  ② r 存的证据里有一个那时的组 H（r 的回应指着它的笔，这些笔现在在 m 里），g 那时的每一块都和 H 被指着的某一块在同一行
    （开关 SCOPE 改成同一段）；几个那时的组不拼起来（2026-12-03 独立审查后改）；
  ③ g 现在的笔和 r 存的 g 的笔一模一样（没补、没擦、没挪）。
所以每一时刻都只会比老规矩认得少。r 是这一批上线以前存的（记录里没有证据），照老规矩原样算；
证据自相矛盾的（_parse_evidence）、来源组没真答全的，那一对不算。

单独一个红色的勾，或一短道线、一个点（不到约一个字宽；前后没有接着写的红字）是表示看过、同意，不算问题、不要读法。
更长的划线是「看这里」，照旧是问题。

只看交上来的分组（id、t0、t1、tw、bbox、red、n、erased、ids、reco）、存着的这一页和那几次交稿，现算，不改存着的数据。
单页交（server.App.save_submission）和几页一起交、整本检测（server.App.scan）都用这里。

按时间认「一句」的规则（sentences）红字黑字共用：一句红笔的老规矩、单独红色记号判「前后有没有接着写的红字」用它。
"""
import hashlib
import json

import pages

RUN_GAP_MS = 30_000            # 接着写：前一组写完到后一组开始不超过这么久（暂定）
# 版面第二步（M1，2026-12-02）：连起来认、已读段落表合行按版面同一行认，不看停顿（暂定）。
# 这个开关设成 30_000 就是「仍看 30 秒」：同一行里还要一块接一块地在 30 秒内接着写（inksheet、paragraphs 读它）。
# 一句红笔不用它：老规矩（①）本来就看 30 秒。
LINE_PAUSE_MS = None
# 一句红笔「答了一块就算答过」，新记录上第 ② 条认到多大的范围（2026-12-03，暂定）：line 证据里同一行；para 同一段；
# None 退回老规矩（只看 ①，新记录的证据不用）。
SCOPE = "line"
# 交稿那一刻没进版面的红笔组（划线、圈、箭头、贴着几行的竖线括号，下面叫记号）没有行。old：g 或 m 有一边是记号时，
# 第 ② 条不看行，照老规矩（①③ 满足就算）；strict：g 是记号就不跟着算（2026-12-03，暂定）。
MARKS = "old"
EVIDENCE_KEY = "red_layout"    # 证据在交稿记录里的键：单页交在 meta 顶层，几页一起交在 pages[n] 里（2026-12-03 用户点了头）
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


def _span(row):
    """一块里每支带时刻的笔各自的 (落笔, 收笔)。"""
    return [(s["t0"], pages.stroke_t1(s)) for s in row.get("strokes") or []
            if isinstance(s.get("t0"), (int, float)) and s.get("pts")]


def line_runs(layout, n):
    """连起来认、已读段落表合行用：版面第 n 行从左到右分段。设了 LINE_PAUSE_MS 时取相邻两块最近两笔的时段间隔；
    时段重叠算 0，有一块没有带时刻的笔就断开。"""
    rows = list(layout["lines"][n]["rows"])
    if LINE_PAUSE_MS is None:
        return [rows]
    out, cur = [], []
    previous = []
    for i in rows:
        spans = _span(layout["rows"][i])
        if cur and not any(max(0, a0 - b1, b0 - a1) <= LINE_PAUSE_MS
                           for a0, a1 in previous for b0, b1 in spans):
            out.append(cur)
            cur = []
        cur.append(i)
        previous = spans
    if cur:
        out.append(cur)
    return out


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


def _key(v):
    return type(v).__name__, str(v)


def _ordered(values):
    """和 sorted 一样排；类型混着（整数、字符串）排不了时按类型名、字符串排，不报错（2026-12-03：坏回应不再挡住交稿）。"""
    try:
        return sorted(values)
    except TypeError:
        return sorted(values, key=_key)


def _hashable(v):
    try:
        hash(v)
    except TypeError:
        return False
    return True


_id_list = pages.id_list   # 一栏笔号的读法挪进了 pages（prompt、server 也用），说明在那里


def answer_ids(a):
    """一条回应指着的笔号（on 加 on2，和平板 answeredIds 一样）。单页跟答（_answer_reqs）和服务的 answer_cover 共用。"""
    return _id_list(a.get("on")) + _id_list(a.get("on2"))


def sent_ids(meta, page_key):
    """那一次交稿交上去的这一页（按页的键认）的笔号（集合），给 extend_answered 的 sent；那一次不是这一页、记录读不出的给 None。
    单页交记在 groups[].ids；几页一起交、整本检测记在 pages[n].gx[组].ids。和 a78fa83 的服务（App.sent_strokes）一样，
    只是坏记录不再报错挡住交稿（2026-12-03）：样子不对的那一页、那一组、那一个笔号跳过（_id_list），只会少认。
    服务和第 ④ 关的工具都用这一个。"""
    if not isinstance(meta, dict):
        return None
    if meta.get("kind") == "scan":
        entries = meta.get("pages") or {}
        ents = [e for e in entries.values() if isinstance(e, dict) and e.get("key") == page_key] \
            if isinstance(entries, dict) else []
        if not ents:
            return None
        groups = [v for e in ents if isinstance(gx := e.get("gx") or {}, dict) for v in gx.values()]
    elif meta.get("page_key") == page_key:
        groups = meta.get("groups") or []
        groups = groups if isinstance(groups, list) else []
    else:
        return None
    return {x for g in groups if isinstance(g, dict) for x in _id_list(g.get("ids"))}


def _answer_reqs(page):
    """每一笔被哪几次交稿的回答指着：{笔迹 id: {交稿编号, …}}（蓝字的 req 是它答的那一次交稿）。没划掉的才算；
    和平板 answeredIds 一样同时看 on、on2（answer_ids）。坏回应（req 是列表、字典这种当不了编号的）跳过这一条，
    免得挡住交稿（2026-12-03）；别的照 a78fa83 原样。"""
    reqs = {}
    for a in page.get("ai") or []:
        if not isinstance(a, dict) or a.get("dismissed") or not a.get("req") or not _hashable(a["req"]):
            continue
        for x in answer_ids(a):
            reqs.setdefault(x, set()).add(a["req"])
    return reqs


def _legacy_pairs(groups, page, sent):
    """老规矩（a78fa83 的 extend_answered）逐对列出，不改组：[(候选组, 它还在的笔号, [(来源组, 交稿编号), …]), …]。
    候选组按老规矩看的先后排，每组的 (来源组, 交稿编号) 按老规矩挑来源的先后排；老规矩取的就是每组的第一对。
    同一句里有一组回答过：答它的那一次交稿里已经带着的另几组，也算回答过。sent(交稿编号) 给出那一次交上去的这一页的笔迹 id（集合）；
    取不到给 None，就不往外推。点了「AI」以后才接着写的、交了以后又补过笔的组不在那一次里，照旧是问题（回答落下的时刻比它晚也不算：
    回答是答那一次交上去的内容）。只靠以前的旧记号（faded）算回答过的，不知道是哪一次答的，也不往外推。"""
    reqs = _answer_reqs(page)
    strokes = {s.get("id"): s for s in page.get("strokes") or [] if isinstance(s, dict)}
    cache = {}

    def live(g):
        return [x for x in g.get("ids") or [] if (s := strokes.get(x)) is not None and not s.get("erasedAt") and s.get("pts")]

    def got(req):
        if req not in cache:
            cache[req] = sent(req) if sent else None
        return cache[req]

    out = []
    for run in runs(groups):
        done = [(g, set().union(*(reqs.get(x, set()) for x in live(g)))) for g in run if g.get("answered")]
        for g in run:
            mine = live(g)
            if g.get("answered") or not mine:
                continue
            pairs = [(m, r) for m, rs in done for r in _ordered(rs) if (ids := got(r)) is not None and set(mine) <= ids]
            if pairs:
                out.append((g, mine, pairs))
    return out


def _legacy_answered(groups, page, sent):
    """老规矩原样（a78fa83）：每组取第一对，标回答过（answered），run_of 记跟着哪一组算的。返回补标的组编号。"""
    added = []
    for g, _, pairs in _legacy_pairs(groups, page, sent):
        g["answered"] = True
        g["run_of"] = pairs[0][0]["id"]
        added.append(g["id"])
    return added


def _signature(strokes):
    """一组笔的指纹：笔号、颜色、笔宽、每一点的 x、y 原值（不取整：挪一下，哪怕不到十分之一单位，也认得出）；
    点上别的几样（压力、时刻）不算，不是位置。JSON 里 100 和 100.0 是同一个数，算一样（笔宽也这样，第二轮审查后加）。"""
    def num(v):
        return int(v) if isinstance(v, float) and v.is_integer() else v

    rows = []
    for s in sorted(strokes, key=lambda s: _key(s["id"])):
        pts = [[num(v) for v in p[:2]] for p in s["pts"]]
        rows.append([s["id"], s.get("c") or "", num(s.get("w", 2.1)), pts])
    return hashlib.sha1(json.dumps(rows, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()[:16]


def layout_evidence(groups, strokes, layout=None):
    """交稿那一刻这一页红笔的原始证据，存进交稿记录（键 EVIDENCE_KEY；2026-12-03 用户点了头）。只存证据，不存「哪几组是一句」：
    {"v": 1,
     "groups": {组号: [那时还在的笔号（排好）, 位置指纹]},     # 每组红笔，交稿那一刻进了版面的和没进的（记号）都在
     "rows": [[块号, 第几行, 第几段, [这一块的笔号]], …],      # 版面里的每一块红笔（g5 或 g5:1）
     "marks": [组号, …]}                                       # 那时没进版面的红笔组（记号），明着记，读的时候和 rows 互相核
    groups、strokes 和 relations.page_layout 的一样（strokes 是 {组号: 没擦掉的笔}）；layout 已经算过的可以传进来。
    组号只在这份证据里自己对得上；以后认是按笔号认（组号会变）。读的时候整份核一遍（_parse_evidence），自相矛盾就整份不认。"""
    import relations

    if layout is None:
        layout = relations.page_layout(groups, strokes)
    red = {}
    for g in groups:
        if not isinstance(g, dict) or not g.get("red"):
            continue
        gid = g.get("id")
        live = [s for s in strokes.get(gid) or () if s.get("pts") and not s.get("erasedAt")]
        if live:
            red[gid] = [sorted((s["id"] for s in live), key=_key), _signature(live)]
    rows = [[row["ref"], row["line"], layout["lines"][row["line"]]["block"], [s["id"] for s in row["strokes"]]]
            for row in layout["rows"] if row["gid"] in red]
    laid = {row[0].split(":")[0] for row in rows}
    return {"v": 1, "groups": red, "rows": rows, "marks": sorted((g for g in red if g not in laid), key=_key)}


def record_evidence(meta, page_key):
    """从一次交稿记录里取这一页的证据：记录里没有证据（这一批上线以前存的）给 None，照老规矩；有证据给它；
    有这个键但读不出（坏了、几页对上同一个键、写的时候出了错）给 {}，这一次不让任何组跟着算。
    几页一起交的记录，新代码每一页都存证据：别的页有、这一页没有的，也给 {}（第二轮审查后加）。"""
    if not isinstance(meta, dict):
        return None
    if meta.get("kind") == "scan":
        every = [e for e in meta["pages"].values() if isinstance(e, dict)] if isinstance(meta.get("pages"), dict) else []
        entries = [e for e in every if e.get("key") == page_key]
        found = [e[EVIDENCE_KEY] for e in entries if EVIDENCE_KEY in e]
        if not found:
            return {} if entries and any(EVIDENCE_KEY in e for e in every) else None
        return found[0] if len(found) == 1 == len(entries) and isinstance(found[0], dict) else {}
    if meta.get("page_key") != page_key or EVIDENCE_KEY not in meta:
        return None
    return meta[EVIDENCE_KEY] if isinstance(meta[EVIDENCE_KEY], dict) else {}


def _count(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _parse_evidence(ev):
    """把 r 存的证据整份核一遍，读成 (组表 {组号: (笔号集合, 指纹)}, 笔归哪组 {笔号: 组号}, 笔在哪 {笔号: (行, 段)}, 记号组的集合)。
    自相矛盾的（版本不对、failed、行的所属组不在组表里、行号段号不是非负整数、同一笔登记两次或登记在别的组的行里、
    同一笔属于两组、记号组有行、不是记号的组没被行全部盖住；第二轮审查后又加：版本是 True、同一行登记在两个段里）给 None：
    这一次不让任何组跟着算（2026-12-03 独立审查后加）。前后一致、但内容是假的证据查不出来，不在这里管。"""
    if not isinstance(ev, dict) or not _count(ev.get("v")) or ev["v"] != 1 or ev.get("failed"):
        return None
    table, rows, marks = ev.get("groups"), ev.get("rows"), ev.get("marks")
    if not isinstance(table, dict) or not isinstance(rows, list) or not isinstance(marks, list):
        return None
    groups, owner = {}, {}
    for gid, item in table.items():
        if not (isinstance(item, list) and len(item) == 2 and isinstance(item[0], list) and item[0]
                and isinstance(item[1], str)):
            return None
        for x in item[0]:
            if not isinstance(x, (str, int)) or isinstance(x, bool) or x in owner:
                return None
            owner[x] = gid
        groups[gid] = (frozenset(item[0]), item[1])
    place, covered, para = {}, {}, {}
    for row in rows:
        if not (isinstance(row, list) and len(row) == 4):
            return None
        ref, line, block, ids = row
        if not (isinstance(ref, str) and _count(line) and _count(block) and isinstance(ids, list) and ids):
            return None
        if para.setdefault(line, block) != block:  # 一行只在一段里
            return None
        gid = ref.split(":")[0]
        if gid not in groups:
            return None
        for x in ids:
            if not isinstance(x, (str, int)) or isinstance(x, bool) or owner.get(x) != gid or x in place:
                return None
            place[x] = (line, block)
        covered.setdefault(gid, set()).update(ids)
    if not all(isinstance(g, str) for g in marks) or len(set(marks)) != len(marks):
        return None
    marks = set(marks)
    if not marks <= set(groups) or marks & set(covered):
        return None
    if any(g not in marks and covered.get(g) != set(ids) for g, (ids, _) in groups.items()):
        return None
    return groups, owner, place, marks


def _same_place(parsed, mine, anchors, strokes):
    """第 ②、③ 条，只看 r 存的证据（_parse_evidence 读好的）和现在的笔：(行不行, 原因)。
    mine 是候选组 g 现在还在的笔号，anchors 是 r 的回应指着的、现在在来源组 m 里的笔号。
    ③ 证据里正好有一组 G 的笔号集合等于 mine，位置指纹也相同。
    ② 证据里有**一个**那时的组 H（anchors 里有它的笔）单独满足：G 的每一块都和 H 被指着的某一块同一行（SCOPE 是 para 时同一段）。
    几个那时的组不拼：交稿以后把两个来源挪成现在的一组，也不能拿上一行的 H1、下一行的 H2 一起盖住跨两行的 g（2026-12-03 独立审查查出）。
    记号（那时没进版面的组）：MARKS 是 old 时，G 是记号、或这一个 H 是记号，只看 ①③；strict 时 G 是记号就不算，H 是记号的那个 H 不算。"""
    if parsed is None:
        return False, "bad"
    groups, owner, place, marks = parsed
    match = [gid for gid, (ids, _) in groups.items() if ids == frozenset(mine)]
    if len(match) != 1 or groups[match[0]][1] != _signature([strokes[x] for x in mine]):
        return False, "changed"
    gid = match[0]
    heads = _ordered({owner[x] for x in anchors if x in owner})
    if not heads:
        return False, "source"
    k = 0 if SCOPE == "line" else 1
    for h in heads:
        if gid in marks or h in marks:
            if MARKS == "old":
                return True, "mark"
            if gid in marks:
                return False, "mark"
            continue  # strict：这个 H 是记号，没有行，它不算；看下一个
        targets = {place[x][k] for x in anchors if owner.get(x) == h}
        if {place[x][k] for x in mine} <= targets:
            return True, "line"
    return False, "line"


_OLD = object()   # extend_answered 里 r 的记录没有证据（这一批上线以前存的）：照老规矩


def extend_answered(groups, page, sent, evidence=None, stats=None):
    """同一句里有一组回答过：答它的那一次交稿 r 里已经带着的另几组，也标回答过（answered），run_of 记跟着哪一组算的。
    evidence(交稿编号) 给出 r 存的这一页的证据（record_evidence）；不给 evidence 或 SCOPE 是 None，就是老规矩原样。
    每一对（候选组 g，来源组 m，交稿 r）先过老规矩（①），按老规矩的先后逐对试（老规矩取第一对；这里取第一对过得了的，
    所以 run_of 可以和老规矩不同，补标的组只会少。暂定，2026-12-03）。r 没存证据就照老规矩算；存了的还要：
    来源组 m 真的答全（m 现在还在的每一笔 faded、或被没划掉的回应的有效笔号指着：平板把 on 是字符串的当成一个笔号，
    服务不认，那种来源不往外推），再过 ②③（_same_place）。证据整份核一遍（_parse_evidence），自相矛盾的这一次不让跟着算。
    stats 给一个字典时，往里记：time / line / mark（补标的组按哪条认的：time 是 r 没存证据），via {组号: (来源组号, 交稿编号)}，
    why_not {组号: 原因}（老规矩认、新规矩没认的组，原因是最后试的那一对的：changed ③ 不过、line ② 不过、
    mark 记号（MARKS 是 strict 时）、source 证据里找不到 r 指着的笔、bad 证据读不出、cover 来源组没真答全）。返回补标的组编号。"""
    if evidence is None or SCOPE is None:
        return _legacy_answered(groups, page, sent)
    reqs = _answer_reqs(page)
    strokes = {s.get("id"): s for s in page.get("strokes") or [] if isinstance(s, dict)}
    cover = {x for a in page.get("ai") or [] if isinstance(a, dict) and not a.get("dismissed") for x in answer_ids(a)}

    def live(g):
        return [x for x in g.get("ids") or [] if (s := strokes.get(x)) is not None and not s.get("erasedAt") and s.get("pts")]

    cache, added = {}, []
    for g, mine, pairs in _legacy_pairs(groups, page, sent):
        why = None
        for m, r in pairs:
            if r not in cache:
                try:
                    ev = evidence(r)
                    parsed = _OLD if ev is None else _parse_evidence(ev)
                    # 证据里的笔要都在那一次交上去的笔里，不然记录自相矛盾（第二轮审查后加）
                    if parsed is not _OLD and parsed is not None and not set(parsed[1]) <= (sent(r) or set()):
                        parsed = None
                except Exception:  # 读不出的记录不能挡住这次交稿；这一次不让跟着算。
                    parsed = None
                cache[r] = parsed
            parsed = cache[r]
            if parsed is _OLD:
                ok, why = True, "time"
            elif not all(strokes[x].get("faded") or x in cover for x in live(m)):
                ok, why = False, "cover"
            else:
                ok, why = _same_place(parsed, mine, [x for x in live(m) if r in reqs.get(x, ())], strokes)
            if ok:
                g["answered"] = True
                g["run_of"] = m["id"]
                added.append(g["id"])
                if stats is not None:
                    stats.setdefault(why, []).append(g["id"])
                    stats.setdefault("via", {})[g["id"]] = (m["id"], r)
                break
        else:
            if stats is not None:
                stats.setdefault("why_not", {})[g["id"]] = why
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
