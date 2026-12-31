"""单页交（App.save_submission）里不读盘、不看钟、不写文件的那几步（2026-12-17 代码整理第一批，帮手 R）。

「这次交的范围」（scope）：请求一来就能定的三样，各处照原来读的那一样读，别并成一个——
- only：请求里的 only，快照时不算（`meta.get("only") and not snapshot`，值原样留着，不变成 bool）。
  label_missing 过滤、标 aside、扔 verdicts、paragraphs.table、stitch.plan、unread_groups、pending_read_fixes 读它。
- whole_page：整页交（`not snapshot and not only`）。窗口图、W 的路、主图标号挑组、触印刷字判哪些组、长回答卡片读它。
  快照时它是假，主图只标圈中的。
- raw_only：原样的 `meta.get("only")`，不看快照。App.attach_zooms、mark_submission_seen、prompt.build_message 读的是它
  （它们自己从 meta 取，这里记下只为说清楚有这一样）。
按组的「要不要答」（prompt.asking）看 answered、aside、lone_mark，交稿途中会变，所以不在这里算好存着，在原来的时刻现算。

这里调别的模块一律带模块名、在调用时取（stitch.plan(...) 这样），不用 from … import：测试和实验脚本按模块属性钉这些函数。
"""
import base64
from collections import namedtuple
from dataclasses import dataclass, replace
from io import BytesIO
import re

from PIL import Image

import inksheet
import pages
import paragraphs
import prompt
import stitch


class Scope(namedtuple("Scope", "snapshot raw_only only whole_page")):
    """这次交的范围（只读）。snapshot：是不是快照；另外三样见模块说明。"""
    __slots__ = ()

    def sends(self, g):
        """这一组算这次交的：整页交、快照都算全部；只发选中的只算圈中的（`not only or inSel`）。"""
        return not self.only or g.get("inSel")

    def labeled(self, g):
        """主图上要标号的组：整页交标所有组，套索、快照只标圈中的（`whole_page or inSel`）。"""
        return self.whole_page or g.get("inSel")


def scope(meta, snapshot):
    """从交页请求（去掉图以后的 meta）和是不是快照，算出这次交的范围。"""
    raw = meta.get("only")
    only = raw and not snapshot
    return Scope(snapshot, raw, only, not snapshot and not only)


def mark_aside(groups, sc):
    """只发选中的时，没圈中、还要回答的红笔记上 aside（这一次不答、哪张图上都不标）。原地给组加 aside 键，别的不动。
    要在 red_runs.extend_answered 之后调（prompt.asking 看 answered）。"""
    for g in groups:
        if sc.only and not g.get("inSel") and prompt.asking(g):
            g["aside"] = True


def reco_wanted(g):
    """认字、挑字帖挑的组：圈中的（整本交里是新写、擦改的），或还要回答的红笔。不看 only；asking 在调用的那一刻现算。"""
    return g.get("inSel") or prompt.asking(g)


def match_versions(groups, page, mine, versions, snapshot):
    """对版本（认字已经交给线程以后跑）：每组弹出平板带来的 version，再按下面的规矩写回（键挪到组的最后）；
    平板带来的和服务器上这一组现在的笔对不上时，这组不算对得上。交回对得上的组（mine 的浅拷贝，去掉对不上的）。
    不读盘，但原地改传入的组（version 键）：认字线程也往同一批组字典里写（reco），所以不拷贝组。"""
    matched = mine.copy()
    for g in groups:
        sent = g.pop("version", None)
        if sent and (snapshot or not page.get("reads")):
            # 只需给将来的回读留版本时，直接用画图的平板那一份。
            g["version"] = sent
        elif g["id"] in mine:
            saved = versions[g["id"]] if g["id"] in versions else paragraphs.version(mine[g["id"]])
            if sent is not None and sent != saved:
                matched.pop(g["id"], None)
            g["version"] = sent if sent is not None else saved
        elif sent:
            g["version"] = sent
    return matched


Before = namedtuple("Before", "rows omit frames plan_since plan by_window")
Before.__doc__ = """认字前的方案（plan_before 交回）。rows：段落表（paragraphs.table，快照为空）；omit：段落表里不留的组；
frames：带 P 框的组 → {id, bbox}；plan_since：拼接按哪一刻以后算新写的（这个对话第一次看这页时 None）；
plan：空白本子的拼接方案（stitch.plan，之后就是 meta["stitch"] 那个对象；W 的路上 stitch.w_tiles 交回换过读图的新 plan，
画完换进 meta["stitch"]）或 None；
by_window：读图按写字时的窗口挑（W，有拼接且整页交）。"""


def plan_before(page, groups, mine, matched, crop, sc, since, first, blank, verdicts, click, layout):
    """认字前那一半方案（原 save_submission 3672–3689，preptime.lap("plan") 之前）：段落表、P 框、拼接方案、走不走 W。
    since、first 是这个对话这一页的起算时刻（App.page_baselines，读盘的在外面取好）；blank：是不是空白本子（App.blank_nb）。
    不读盘、不看钟、不写文件；stitch.plan 照旧收原样的 only。"""
    rows = [] if sc.snapshot else paragraphs.table(page, groups, matched, crop, sc.only, since, layout=layout)
    omit = {r["group"] for r in rows if not r["keep"]}
    frames = {r["group"]: dict(id=r["pid"], bbox=r["bbox"]) for r in rows if r["pid"]}
    plan_since = since if first is False else None
    plan = None
    if blank:
        detail = [r["group"] for r in rows if r["pid"] and r["keep"]]
        plan = stitch.plan(page, groups, mine, crop, plan_since, sc.only, verdicts, click, omit, detail)
    # 读图按写字时的窗口挑（W，2026-12-16 黑字那批实验，用户点了「照 W 修」）：只在整页交时走（套索、快照照旧带号的
    # 局部图，实验只量过整页交；暂定）。挑图要用认字结果（还没读法的组），所以挑图、画拼接图在认完字以后（见 save_submission）。
    by_window = bool(plan) and sc.whole_page
    return Before(rows, omit, frames, plan_since, plan, by_window)


def main_labels(groups, frames, verdicts, sc, unlabeled, plan):
    """主图要不要服务来画号、标哪些（原 save_submission 3694–3701，preptime.lap("plan") 之后）。交回 (draw_main, labels)。
    文档页上平板交不带号的图（unlabeled）、或有 P 框（frames）、又不走拼接时，号由服务画在主图上。挑哪些和平板一样
    （app.js 的 prepare、renderForAI）：整页交标所有组和带框的 s 号；套索、快照只标圈中的组。带 P 框的组不标 g 号，标 P 号。
    labels 里的组就是传进来的组字典本身。"""
    draw_main = bool(frames or unlabeled) and not plan
    labels = []
    if draw_main:
        labels = [g for g in groups if g["id"] not in frames and sc.labeled(g)]
        labels += list(frames.values()) + ([v for v in verdicts if v.get("bbox")] if sc.whole_page else [])
    return draw_main, labels


def sheet_pick(groups, page, mine, omit, plan):
    """挑进字帖的组（原 save_submission 3757–3760，主图画完以后、认字还在跑时算）：inksheet.pick 挑圈中的和还要回答的红笔
    （asking 这一刻现算），去掉段落表里不留的（omit）；有拼接方案时只许方案里挑好的那几组（sheet_ids）。
    交回 (picked, options)，options 原样给 App.attach_sheet 当关键字参数。"""
    picked = inksheet.pick(groups, page, mine)
    if omit:
        picked = [(gid, ss) for gid, ss in picked if gid not in omit]
    options = {"sheet_ids": set(plan["sheet"])} if plan else {}
    return picked, options


def window_click(viewport, crop, sc):
    """整页交、平板报了视口、截图的范围齐全时，点「AI」那一刻屏幕上的那一块（stitch.click_window）；不然 None。"""
    if sc.whole_page and viewport and all(isinstance(crop.get(k), (int, float)) for k in ("x0", "y0", "x1", "y1")):
        return stitch.click_window(viewport, [crop[k] for k in ("x0", "y0", "x1", "y1")])
    return None


def attach_lines(groups, strokes, shown=None):
    """没上字帖的组也可能有读法；检查它的分式，但行号仍按原来上字帖的范围给（原 App.attach_lines，2026-12-17 挪来）。
    strokes：组号 → 笔（单页交给的是挑进字帖的 dict(picked)，整本检测给的是看得见的笔）；shown：上了字帖的组，None 是都算。
    原地给组加 reco_fraction（有分式）、lines（上字帖的、不止一行），先后照这个；别的不动。"""
    joined = {ref.split(":")[0] for g in groups
              for join in (g.get("reco_join"), *g.get("reco_join_more", ())) if join
              for ref in [join.get("self", g["id"]), *join["with"]]}
    for g in groups:
        gid = g.get("id")
        label_rows = shown is None or gid in shown
        if not (label_rows or gid in joined or g.get("reco")):
            continue
        rows, fraction = inksheet.line_layout(strokes.get(gid, []))
        if fraction:
            g["reco_fraction"] = True
        if label_rows and len(rows) > 1:
            g["lines"] = len(rows)


def image_size(data):
    """图的字节（平板交来的主图）→ 像素 (宽, 高)；开不了时交回 None（2026-12-17 代码整理第三批）。
    只用在「量不出来就照旧走老路」的地方：交回 None 时调用方让 stitch.render、App.attach_strips 照旧打开交稿文件夹里的
    crop.jpg，出错的时刻和被不被吞掉都和以前一样（render 在画图线程里抛，attach_strips 里吞掉）。"""
    try:
        with Image.open(BytesIO(data)) as src:
            return src.size
    except Exception:  # noqa: BLE001 - 开不了就交给老路去开、去报错
        return None


def printed_aside(page, base_h, bg, main_crop, groups, sc, set_aside):
    """文档页上服务在主图上画号时，先判印刷字（原 save_submission 里 printed 那段挑组的部分，2026-12-17 代码整理第三批挪来）。
    base_h、bg：这一页的底图高度和字节（App.page_base，读盘的在外面取好）；main_crop：主图的范围（crop 加上主图的像素 w、h）；
    set_aside：开关 pages.SET_ASIDE_TOUCHING（调用方在调用那一刻读了传进来）。
    交回 (printed, aside, contrast)：printed 印刷字遮罩（pages.printed_mask，bg 是 None 时 None）；aside 贴着印刷字、
    这一次交稿哪张图上都不标的组（开关关着时空列表，贴着的组照常排号）；contrast 底色偏深的页用对比判法（遮罩里也是按它）。
    带 P 框的组也判：主图上它们标 P 号（不受影响），窗口图、放大图上贴着印刷字就不标 g 号；只判这次要标号的组（sc.labeled）。
    不读盘、不写文件；出错照样抛，由调用方接住（号照旧画，只是不让开印刷字）。"""
    printed = pages.printed_mask(page, base_h, bg, main_crop)
    contrast = pages.dark_background(bg)
    aside = []
    if set_aside:
        aside = pages.touching_print(printed, [g for g in groups if sc.labeled(g)], main_crop)
    return printed, aside, contrast


def kept_missing(missing, groups, sc):
    """平板报的「没标上号的组」（label_missing）只认这一轮实际提交的组：只发选中的只认圈中的，整组擦光的不算。"""
    ids = {s for s in missing if isinstance(s, str) and re.fullmatch(r"g[0-9]+", s)} if isinstance(missing, list) else set()
    return [g["id"] for g in groups if g.get("id") in ids and sc.sends(g) and not pages.fully_erased(g)]


@dataclass
class Collected:
    """交页「收齐」那一段交回的东西（App.collect_submission，2026-12-17 代码整理第三批块 3）：读盘、看钟、建交稿文件夹、
    先写原图都在收齐里做完，出包（server.pack_meta、pack_message）只拿这里的普通数据和口子算，不再碰 App。
    sub_id、d：投递编号和交稿文件夹（原图 crop.jpg 已经写进去了）；raw：平板交来的原图字节；
    base：平板交来的底图（images.base，有更正过的读法时带）的 base64 原文，没带是 None（要在主图上画号时才解，同原来）；
    meta：起头的交稿记录（请求去掉 images、reader_context，补上 nb、page、page_key、id、snapshot、created、role），
    组就在 meta["groups"] 里——出包会原地往 meta 和组里加键、删键，交过出包以后别再拿它们做别的；
    nb、i：本子和页序；page：存好的这一页（load_page 解出来的，不是快照时已经补过段号）；snapshot、reader：同 save_submission；
    me：收消息的对话（reader，没给就是发往的对话，都没有是空串）；owed、owed_delta：还没回报的修改和这次要加一的那几行
    （App.owed_for，增量在出包后一半的 finally 里执行）；book_text：这一页的原文（App.page_text）；blank：是不是空白本子；
    lang：收消息的对话的语言（App.ai_lang(me)）；vocab：领域词表（App.vocab_for）。
    后四样原来在出包当中才读（每次交页都读、不看条件），挪到收齐里只改了它们出错时的先后（那时图还没画）。
    start：收齐那一刻的 meta 的深拷贝（出包会原地改 meta 和组，这一份不跟着变），交稿时另存输入用（inputs_record）；
    不存输入的调用方（还原工具）可以不给（2026-12-17 代码整理第四批）。"""
    sub_id: str
    d: object
    raw: bytes
    base: object
    meta: dict
    nb: str
    i: int
    page: dict
    snapshot: bool
    reader: object
    me: str
    owed: list
    owed_delta: dict
    book_text: str
    blank: bool
    lang: str
    vocab: list
    start: dict = None


@dataclass
class Hooks:
    """交页出包（server.pack_meta、pack_message）的口子（2026-12-17 代码整理第三批块 3）：要读盘、或原来按条件才调的那几样，
    出包在原来那一刻、照原来的参数调它们。每样的参数和 App 上同名的方法一样：
    page_base(nb, i, page)、page_baselines(nb, sid)、sent_records(page_key)、attach_reco(nb, i, groups, only=, page=,
    join_limit=, key=, stats=, layout=)、attach_sheet(picked, path, sheet_ids=)、attach_strips(meta, page, directory, crop, size)、
    attach_zooms(meta, page, directory, aside)、card_images(page, d, me=, cache=)、mark_others(meta, page, me, cache, shown)、
    pending_read_fixes(nb, key, page, groups, only)、corrections_for(groups, texts, nb=)、submission_message(meta, d, reader, book_text)。
    产品里（App.submission_hooks）是那一刻从实例上取的绑定方法；不建 App 的工具给不读盘的版本（server.plain_hooks），
    或者经 given 直接给结果（给了的那一样就不调）。"""
    page_base: object
    page_baselines: object
    sent_records: object
    attach_reco: object
    attach_sheet: object
    attach_strips: object
    attach_zooms: object
    card_images: object
    mark_others: object
    pending_read_fixes: object
    corrections_for: object
    submission_message: object


# ---- 交稿时另存的输入（2026-12-17 代码整理第四批，用户 12-17 点了头；决定记录〔2026-12-17-2〕第 2 条）
# 每次单页交（含快照）在交稿文件夹里多存一个 inputs.json：还原那一刻要用、又没存在交稿文件夹别处的。
# 不往 meta.json 加键，旧的交稿记录不动；写失败不让交稿失败（App.write_inputs 接住）。整本交、重答、确认回答不走收齐，不存（暂定）。

INPUTS_FILE = "inputs.json"
INPUTS_VERSION = 1


def watch_baselines(hooks, key):
    """出包的口子换一个会记账的 page_baselines：照原样调、照原样交回，顺手记下第一次取到的这一页的 (起算时刻, 是不是第一次看)。
    交回 (新的口子, 记账的列表)：出包没取过就是空的。记账出错不往外抛（出包自己照旧去 .get，该抛在那里抛）。
    单页交（不是快照）收消息的对话就是发往的对话，出包两处取的是同一个对话的；快照不出放大图（App.attach_zooms 自己取的那一处），
    所以一页一个值就够（暂定）。"""
    got = []
    get = hooks.page_baselines

    def page_baselines(nb, sid):
        out = get(nb, sid)
        if not got:
            try:
                since, first = out.get(key, (0, True))
                got.append((since, first))
            except Exception:  # noqa: BLE001 - 只是记账；出包照旧拿 out 去用，出错在那里出
                pass
        return out

    return replace(hooks, page_baselines=page_baselines), got


def inputs_record(col, meta, label, baseline, crop_kept):
    """交稿时另存的输入（写成 INPUTS_FILE）。col：收齐交回的 Collected（start 是收齐那一刻 meta 的深拷贝）；meta：出包算完的交稿记录
    （只看有没有 reader_context）；label：消息里这一页怎么称呼（App.page_label）；baseline：首次读取的 (起算时刻, 是不是第一次看)，文档页计算时可能按首次阅读重置，
    没取过是 None；crop_kept：交稿文件夹里的 crop.jpg 还是平板交来的原样（服务在主图上画号时会改画它）。
    只放 meta.json、message.txt、图里没有的：
    - v：这份的样子（INPUTS_VERSION）；start：收齐那一刻的 meta（平板交来的请求去掉图、reader_context，加上 nb、page、page_key、
      id、snapshot、created、role）——meta.json 里的是出包改过的（删键、加键、改发时改 target、page、role），拼不回原样；
    - reader：收消息的对话（快照时给的；单页交是 None，收的就是发往的对话）；lang：它的语言；label；
      baseline：[起算时刻, 是不是第一次看]（first 可以是 "other"），出包没取过是 None；
    - book_text：这一页的原文，只在 meta 里没有 reader_context 时存（有的话就在 reader_context.book_text 里）；
    - images：crop 是平板交来的主图（base64，只在 crop.jpg 被改画过时存）、base 是平板交来的底图（images.base 的 base64 原文）。
    认字结果、一句红笔跟着谁、别的对话、更正读法、更正表、长回答卡片、词表、owed 都在 meta.json 里，不重存；这一页的笔和读法
    不存（页的存法不动），还原时照旧从数据里退回到那一刻。不读盘、不写文件。"""
    rec = {"v": INPUTS_VERSION, "start": col.start, "reader": col.reader, "lang": col.lang, "label": label,
           "baseline": None if baseline is None else list(baseline)}
    if "reader_context" not in meta:
        rec["book_text"] = col.book_text
    images = {}
    if not crop_kept:
        images["crop"] = base64.b64encode(col.raw).decode("ascii")
    if col.base:
        images["base"] = col.base
    if images:
        rec["images"] = images
    return rec
