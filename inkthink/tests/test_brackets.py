"""M2 括号管着哪几行（relations.brackets，和 describe 末尾多挂的那几句）：照规格写的测试，笔迹都是编的。

规格：批三后半的任务文件夹（2026-12-03-batch3b）里的 lead\\M2-spec.md（带队拟，暂定；不在仓库里）。
用户定的、不能变的：括号、竖线括住哪几行、另一边对着哪一行，只当位置事实接在那一组的句子末尾；
分组、组号，版面的块、行、段，已读段落表，交稿记录里存的证据，「只是记号」的组（found["bare"]）都不变。

FROZEN 是 M2 之前的代码（4a61f23，下面叫 T）在这些页上现算出来写死的；
生成它的脚本只调用这个文件里的 PAGES 和 t_view，别手改那一段。

字都用 test_relations.Paper 的写法：每个字框高 20（估得字高 h=26）、相隔 12。
括号用 brace 画：笔身沿一串密的点走（开口方向按「两端的平均横坐标比所有点的中位横坐标偏右 0.15 个字高以上」认，
只有几个拐点时中位数会落在端点上）。

    .venv\\Scripts\\python.exe -m unittest tests.test_brackets -v
"""
import hashlib
import json
import sys
import unittest
from math import hypot
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # 单独跑这个文件时也找得到 test_relations

import paragraphs  # noqa: E402
import red_runs  # noqa: E402
import relations  # noqa: E402
import structure  # noqa: E402
from test_relations import Paper  # noqa: E402  只引这一个类（不把它的测试类引进来，免得跑两遍）


# ---------- 画笔迹 ----------

def letters(x, y, n=3):
    """n 个「字」的笔：每个字框高 20（估得字高 26）、相隔 12，和 Paper.word 画的一样。外框 x-1 … x+12(n-1)+8。"""
    return [[(u, y), (u, y + 9), (u + 2, y + 9), (u + 5, y + 9), (u + 7, y + 18)] for u in (x + 12 * j for j in range(n))]


def _dense(points, step=4):
    """折线按 step 加密成一串点。"""
    out = []
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        n = max(1, round(hypot(x1 - x0, y1 - y0) / step))
        out += [(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n) for k in range(n)]
    return out + [points[-1]]


def brace(x, y0, y1, opens="右", part=None, w=14):
    """一个「{」（opens="右"，开口朝右）或「}」（opens="左"）。x 是左沿（不算笔宽），上下从 y0 到 y1；
    两头的钩伸出 w、笔身在 w/2、尖在 (y0+y1)/2。part="上" / "下"：只要从上端到尖、从尖到下端的那半笔（两笔画的括号）。"""
    ym = (y0 + y1) / 2
    tip, body, cusp = (x + w, x + w / 2, x) if opens == "右" else (x, x + w / 2, x + w)
    upper = [(tip, y0), (body, y0 + 8), (body, ym - 8), (cusp, ym)]
    lower = [(cusp, ym), (body, ym + 8), (body, y1 - 8), (tip, y1)]
    if part == "上":
        return _dense(upper)
    if part == "下":
        return _dense(lower)
    return _dense(upper + lower[1:])


def vline(x, y0, y1):
    """一道直的竖线（竖线、「|」「1」「l」）。"""
    return _dense([(x, y0), (x, y1)])


# ---------- 页（组号按写的先后：g1、g2……） ----------

def page_one_group():
    """括号和右边的三支写成一组 g2（只有右边有同组的字）；标题 g1 先写、自成一组，在括号左边、和中间那一支同一高度。"""
    p = Paper()
    p.word(40, 140)
    p.add([brace(84, 95, 205)] + letters(118, 100, 4) + letters(118, 140, 4) + letters(118, 180, 4))
    return p


def page_title_first_branch():
    """「标题 { 第一支」写成一组 g1（标题和第一支同一行），下面还有三支 g2–g4，左边对齐第一支。"""
    p = Paper()
    p.add(letters(40, 100) + [brace(84, 95, 235)] + letters(118, 100))
    for y in (140, 180, 220):
        p.word(118, y)
    return p


def page_old_with_title():
    """先写标题 g1、三支 g2–g4，最后单独画一个高过 2.2 个字高的「{」g5：M2 以前已经说得出（老句子），另一边对着标题。"""
    p = Paper()
    p.word(40, 140)
    for y in (100, 140, 180):
        p.word(118, y)
    p.add([brace(84, 95, 205)])
    return p


def page_old_alone():
    """同上，没有标题：老句子一个字不加。"""
    p = Paper()
    for y in (100, 140, 180):
        p.word(118, y)
    p.add([brace(84, 95, 205)])
    return p


def page_short_alone():
    """自成一组、只有 1.6–2.2 个字高、只括两行的「{」g4（T 不当它是竖着的一笔，当一组字排进版面）。标题 g1 在两行中间的左边。"""
    p = Paper()
    p.word(40, 120)
    p.word(118, 100)
    p.word(118, 140)
    p.add([brace(84, 103, 153)])
    return p


def page_short_alone_red():
    """同上，括号是红笔（字是黑的）：T 给它一句红笔的位置话，括号的话要用「；」接在后面；交稿证据里它是一块红字。"""
    p = Paper()
    p.word(40, 120)
    p.word(118, 100)
    p.word(118, 140)
    p.add([brace(84, 103, 153)], red=True)
    return p


def page_two_strokes():
    """一个括号分两笔画、两笔落在两个组：上半笔和第一支写成 g1，第二支 g2，下半笔和第三支写成 g3。没有标题。"""
    p = Paper()
    p.add([brace(84, 95, 205, part="上")] + letters(118, 100, 4))
    p.word(118, 140, n=4)
    p.add([brace(84, 95, 205, part="下")] + letters(118, 180, 4))
    return p


def page_two_strokes_title():
    """同上，左边先写了标题 g1（组号顺延：g2、g3、g4）。"""
    p = Paper()
    p.word(40, 140)
    p.add([brace(84, 95, 205, part="上")] + letters(118, 100, 4))
    p.word(118, 140, n=4)
    p.add([brace(84, 95, 205, part="下")] + letters(118, 180, 4))
    return p


def page_nested():
    """括号里套括号：标题 g1；「{ A」写成一组 g2（外层括号）；B g3；B 的三支 B1–B3 g4–g6；
    B 后面单独画的里层「{」g7（写在三支之后，M2 以前已经说得出）；C g8。外层只列 A、B、C。"""
    p = Paper()
    p.word(40, 180)
    p.add([brace(84, 95, 285)] + letters(118, 100, 4))
    p.word(118, 180)
    for y in (140, 180, 220):
        p.word(195, y)
    p.add([brace(163, 135, 245)])
    p.word(118, 260)
    return p


def page_vline_alone():
    """三行字 g1–g3，右边单独一道红竖线 g4（写在字之后，M2 以前已经说得出）；竖线右边没有字。"""
    p = Paper()
    for y in (100, 140, 180):
        p.word(100, y, n=4)
    p.add([vline(160, 95, 205)], red=True)
    return p


def page_vline_in_group():
    """竖线和第三行写成一组 g3（画在第一到三行的右边）；第四行 g4 在竖线下面、和上面三行左边对齐（这一段有 4 行，竖线挨着 3 行）。"""
    p = Paper()
    p.word(100, 100, n=4)
    p.word(100, 140, n=4)
    p.add(letters(100, 180, 4) + [vline(160, 95, 205)])
    p.word(100, 220, n=4)
    return p


def page_red_tree():
    """红笔写的一棵带括号的树：红标题和「{」写成一组 g1，红的三支 g2–g4；标题和中间那一支在同一行（标题整块在括号左边）。"""
    p = Paper()
    p.add(letters(40, 140, 4) + [brace(96, 95, 205)], red=True)
    for y in (100, 140, 180):
        p.word(128, y, red=True)
    return p


def page_long():
    """「标题 {」写成一组 g1，括住八支 g2–g9；第九支 g10 在括号下面、和八支左边对齐（这一段 9 行，括号括 8 行）。"""
    p = Paper()
    p.add(letters(40, 240, 4) + [brace(96, 95, 395)])
    for k in range(9):
        p.word(128, 100 + 40 * k)
    return p


def page_two_in_group():
    """一组 g1 里上下两个「{」，各带两支；两个括号上下隔开两个字高（接不成一道）。"""
    p = Paper()
    p.add([brace(84, 95, 165)] + letters(118, 100, 4) + letters(118, 140, 4)
          + [brace(84, 215, 285)] + letters(118, 220, 4) + letters(118, 260, 4))
    return p


def page_close_brace():
    """三行字 g1–g3，右边先写了一句红笔 g4（和中间那一行同一高度），最后在两者之间单独画一个「}」g5（开口朝左，M2 以前已经说得出）。"""
    p = Paper()
    for y in (100, 140, 180):
        p.word(100, y, n=4)
    p.word(190, 140, n=2, red=True)
    p.add([brace(160, 95, 205, opens="左")])
    return p


def _three_lines(p):
    for y in (100, 140, 180):
        p.word(100, y, n=4)


def page_big_writing():
    """不该认：三行小字 g1–g3 下面一行大号的字 g4（五笔，每笔都高过 2 个字高、又窄）。"""
    p = Paper()
    _three_lines(p)
    p.add([[(x, 230), (x + 4, 260), (x + 8, 290)] for x in (100, 125, 150, 175, 200)])
    return p


def page_big_four():
    """不该认：写得大的数字「4」g4（那一竖高过 2 个字高，被「4」的横穿过）。"""
    p = Paper()
    _three_lines(p)
    p.add([[(230, 230), (205, 270), (245, 270)], vline(232, 240, 300)])
    return p


def page_abs():
    """不该认：公式「y=|x|abc」写成一组 g4，两道「|」各高 1.8 个字高（比组里的字高出 1.6 倍以上），但只括着公式这一行。"""
    p = Paper()
    _three_lines(p)
    p.add(letters(100, 230, 1)
          + [[(115, 236), (127, 236)], [(115, 242), (127, 242)]]
          + [vline(140, 222, 268)]
          + [[(148, 232), (160, 248)], [(160, 232), (148, 248)]]
          + [vline(168, 222, 268)]
          + letters(180, 230, 3))
    return p


def page_beta():
    """不该认：「β=1」写成一组 g4。β 的竖带下伸、高 1.9 个字高，「1」写得大、高 1.8 个字高，两笔差不多高。"""
    p = Paper()
    _three_lines(p)
    p.add([vline(100, 222, 270),
           [(102, 222), (112, 228), (103, 236), (113, 245), (102, 252)],
           [(120, 238), (132, 238)], [(120, 244), (132, 244)],
           vline(142, 222, 268)])
    return p


def page_l_over_1():
    """不该认：上一行末尾的「l」（g1）和下一行开头的「1」（g2）上下挨着，各只有 1.3 个字高（合起来够高，但没有一笔自己够高）。"""
    p = Paper()
    p.add(letters(100, 100, 4) + [vline(152, 86, 118)])
    p.add([vline(152, 126, 158)] + letters(164, 140, 4))
    p.word(100, 180, n=4)
    return p


def page_l_over_1_in_words():
    """不该认（带队补的）：上一行字中间的「l」（g1）正对着下一行字中间的「1」（g2），各 1.2 个字高、上下隔 0.3 个字高，
    两行在它俩两边都有字（不看「至少一笔够高」，这两笔就接成一道竖线、两边各挨着两行）。"""
    p = Paper()
    p.add(letters(100, 100, 3) + [vline(140, 86, 118)] + letters(150, 100, 3))
    p.add(letters(100, 140, 3) + [vline(140, 126, 158)] + letters(150, 140, 3))
    p.word(100, 180, n=6)
    return p


def page_halves_in_one_group():
    """（带队补的）「{」分上下两半笔画，两半和三支写成一组 g1（上半笔、第一支、第二支、下半笔、第三支）。"""
    p = Paper()
    p.add([brace(84, 95, 205, part="上")] + letters(118, 100, 4) + letters(118, 140, 4)
          + [brace(84, 95, 205, part="下")] + letters(118, 180, 4))
    return p


def page_halves_alone():
    """（带队补的）三支先写 g1–g3，再分两笔画「{」，两半各自成组 g4、g5。"""
    p = Paper()
    for y in (100, 140, 180):
        p.word(118, y, n=4)
    p.add([brace(84, 95, 205, part="上")])
    p.add([brace(84, 95, 205, part="下")])
    return p


def page_tall_before_branches():
    """（带队补的）标题 g1，先画一个高过 2.2 个字高的「{」g2，再写三支 g3–g5：M2 以前那句只看写在它前面的行，说不出（规格第 6 条的退路）。"""
    p = Paper()
    p.word(40, 140)
    p.add([brace(84, 95, 205)])
    for y in (100, 140, 180):
        p.word(118, y, n=4)
    return p


# ---- 下面这些是带队照独立审查（Gemini，review-m2-gemini\last.md）补的：每页一种审查跑出来的毛病或没测到的规格 ----

def page_old_stacked():
    """上下两道自成一组、高过 2.2 个字高的「{」挨着（上一道的下端和下一道的上端只隔 8）：两道都是 M2 以前说得出的，
    各说各的，不接成一道；标题 g4 只对着下面那道。"""
    p = Paper()
    p.word(118, 100, n=4)
    p.word(118, 140, n=4)
    p.word(118, 180, n=4)
    p.word(40, 200, n=3)
    p.word(118, 220, n=4)
    p.add([brace(84, 95, 160)])
    p.add([brace(84, 168, 235)])
    return p


def page_strike_through():
    """三行字中间竖着划一道（删字的竖杠）：每一行在它两边都有同一块的字。"""
    p = Paper()
    for y in (100, 140, 180):
        p.word(100, y, n=4)
    p.add([vline(122, 95, 205)])
    return p


def page_l_at_line_ends():
    """「l」在第一行末尾、「1」在第二行末尾，上下对齐、只隔 0.3 个字高，合起来高过 2.6 个字高；两行都只在它们左边有字。
    下面三行只为让「那一带的字高」还是 26（不被「l」「1」抬高）。"""
    p = Paper()
    p.add(letters(100, 100, 3) + [vline(140, 92, 124)])
    p.add(letters(100, 140, 3) + [vline(140, 132, 160)])
    for y in (180, 220, 260):
        p.word(100, y, n=4)
    return p


def page_overlapping_lines():
    """先画的高「{」g2，三支里上两支上下叠 4 个单位（第一支末笔下探、第二支的字顶上来，真笔迹里常见）。"""
    p = Paper()
    p.word(40, 130)
    p.add([brace(84, 95, 190)])
    p.add(letters(118, 100, 3) + [[(154, 100), (154, 128)]])
    p.word(118, 126, n=4)
    p.word(118, 166, n=4)
    return p


def page_tall_title():
    """偏大号的标题 g1（每笔都高过 1.6 个字高），先画的「{」g2，三支正常大小。"""
    p = Paper()
    p.add([[(40 + 14 * j, 128), (40 + 14 * j + 8, 172)] for j in range(3)])
    p.add([brace(96, 95, 205)])
    for y in (100, 140, 180):
        p.word(128, y, n=4)
    return p


def page_back_to_back():
    """背靠背的两道：「{」和第一支一组 g2（开口朝右），「}」和右边的字一组 g6（开口朝左）；g4、g5 在「{」的背面、「}」的左边。"""
    p = Paper()
    p.word(115, 100, n=3)
    p.add([brace(84, 135, 285, opens="右")] + letters(115, 140, 3))
    p.word(115, 180, n=3)
    p.word(40, 220, n=3)
    p.word(40, 260, n=3)
    p.add([brace(160, 95, 285, opens="左")] + letters(190, 180, 3))
    return p


def page_nested_indented():
    """套着的括号（同 page_nested），里层的 B1、B3 往左缩进到里层「{」的钩里（左沿过了里层的中线、每一笔的中心没过）。"""
    p = Paper()
    p.word(40, 180)
    p.add([brace(84, 95, 285)] + letters(118, 100, 4))
    p.word(118, 180)
    p.word(167, 140)
    p.word(195, 180)
    p.word(167, 220)
    p.add([brace(163, 135, 245)])
    p.word(118, 260)
    return p


def page_old_touching_branch():
    """后画的高「{」g4（M2 以前说得出），第一支 g1 开头一笔正好写在括号上（左沿过了括号的中线）。"""
    p = Paper()
    p.add([[(88, 100), (88, 118)]] + letters(100, 100, 3))
    p.word(118, 140, n=4)
    p.word(118, 180, n=4)
    p.add([brace(84, 95, 205)])
    return p


def page_old_below_tree():
    """上面一棵树：「{」和两支一组 g1（新认的）；下面两支 g2、g3 先写，再单画一道高「{」g4（M2 以前说得出的）。"""
    p = Paper()
    p.add([brace(84, 95, 165)] + letters(118, 100, 4) + letters(118, 140, 4))
    p.word(118, 220, n=4)
    p.word(118, 260, n=4)
    p.add([brace(84, 215, 285)])
    return p


def page_halves_lower_first():
    """三支先写 g1–g3，再分两笔画「{」：先画下半笔 g4，后画上半笔 g5。"""
    p = Paper()
    for y in (100, 140, 180):
        p.word(118, y, n=4)
    p.add([brace(84, 95, 205, part="下")])
    p.add([brace(84, 95, 205, part="上")])
    return p


def page_tip_high():
    """先画一道尖在上面三成半的「{」g1（高 140）；左边上下两行标题 g2（中线 129）、g3（中线 189），再写四支 g4–g7。
    离尖（144）近的是 g2，离括号中线（165）近的是 g3。"""
    x, y0, y1, w = 84, 95, 235, 14
    yc = y0 + .35 * (y1 - y0)
    p = Paper()
    p.add([_dense([(x + w, y0), (x + w / 2, y0 + 8), (x + w / 2, yc - 8), (x, yc),
                   (x + w / 2, yc + 8), (x + w / 2, y1 - 8), (x + w, y1)])])
    p.word(40, 120, n=3)
    p.word(40, 180, n=3)
    for y in (100, 140, 180, 220):
        p.word(118, y, n=4)
    return p


def page_short_lower_piece():
    """四行字 g1–g4，上两行右边一道竖线分两笔画：上一笔 g5 高 1.8 个字高，下一笔 g6 只有 1.2 个字高、往右错开 0.23 个字高、
    上下空出 0.23 个字高。下面两行只为让「那一带的字高」还是 26（不被两笔竖线抬高）。"""
    p = Paper()
    for y in (100, 140, 180, 220):
        p.word(40, y, n=3)
    p.add([vline(90, 95, 139)])
    p.add([vline(96, 145, 174)])
    return p


def page_big_line_beside():
    """左边两行小字 g1、g2；右边一组大一号的字 g3（每笔高 33），开头一竖高 49：是组里字的 1.5 倍，不到 1.6 倍。"""
    p = Paper()
    p.word(40, 100, n=3)
    p.word(40, 140, n=3)
    p.add([vline(90, 100, 147)] + [[(u, 108), (u, 124), (u + 4, 124), (u + 9, 124), (u + 12, 139)] for u in (100, 116, 132, 148)])
    return p


# ---- 下面这些是带队照第二路独立审查（Claude，review-m2-claude\last.md）补的 ----

def page_stacked_trees():
    """上下两棵树，正常行距 40 一路排下来，每棵：标题、「{」和第一支一组、另两支；括号上下各比字多出 5，
    上一道的下钩和下一道的上钩只隔 12（不到半个字高）。"""
    p = Paper()
    for top in (100, 220):
        ys = [top, top + 40, top + 80]
        p.word(40, ys[1], n=3)
        p.add([brace(84, ys[0] - 5, ys[-1] + 23)] + letters(118, ys[0], 4))
        for y in ys[1:]:
            p.word(118, y, n=4)
    return p


def page_strike_short_last_line():
    """三行字，竖着从中间划一道（删字的竖杠），第三行短、在竖杠左边就写完了。"""
    p = Paper()
    p.word(100, 100, n=6)
    p.word(100, 140, n=6)
    p.word(100, 180, n=2)
    p.add([vline(140, 95, 205)])
    return p


def page_old_below_stroke():
    """第一支 g1 开头一笔竖的（高 1.4 个字高，下端 130）；后画的高「{」g5（M2 以前说得出，括 g2、g3）上端 135，正好接着那一笔的下端。
    标题 g4 和 g1 同高。（Gemini 审查 3.1 的第二例；两道开口同向的弯括号不接的那一条管不着它。）"""
    p = Paper()
    p.add([vline(98, 95, 130)] + letters(118, 100, 4))
    p.word(118, 140, n=4)
    p.word(118, 180, n=4)
    p.word(40, 100, n=3)
    p.add([brace(84, 135, 205)])
    return p


def page_square_two_strokes():
    """先分两笔画一个高的「[」：上一笔 g1 是上横带竖（「⌐」反过来），下一笔 g2 是竖带下横（「L」）；每一笔自己都够高、
    两端都往右偏（各自像一道开口朝右的括号），碰在一起的是竖、不是钩。再写四支 g3–g6。"""
    p = Paper()
    p.add([_dense([(94, 95), (84, 95), (84, 160)])])
    p.add([_dense([(84, 166), (84, 225), (94, 225)])])
    for y in (100, 140, 180, 220):
        p.word(118, y, n=4)
    return p


def page_square_flick():
    """和上一页一样分两笔画「[」，只是上一笔收笔时往右带了一下（下端偏出竖线 6，算钩）：碰在一起的只有一头是钩。"""
    p = Paper()
    p.add([_dense([(94, 95), (84, 95), (84, 160), (90, 163)])])
    p.add([_dense([(84, 166), (84, 225), (94, 225)])])
    for y in (100, 140, 180, 220):
        p.word(118, y, n=4)
    return p


def page_title_first_branch_two():
    """「标题 { 第一支」写成一组 g1（括两行的「{」），第二支 g2：两行里只有一行在括号两边都有字，照认。"""
    p = Paper()
    p.add(letters(40, 100, 3) + [brace(84, 95, 165)] + letters(118, 100, 4))
    p.word(118, 140, n=4)
    return p


PAGES = {f.__name__[5:]: f for f in (
    page_one_group, page_title_first_branch, page_old_with_title, page_old_alone, page_short_alone,
    page_short_alone_red, page_two_strokes, page_two_strokes_title, page_nested, page_vline_alone,
    page_vline_in_group, page_red_tree, page_long, page_two_in_group, page_close_brace,
    page_big_writing, page_big_four, page_abs, page_beta, page_l_over_1, page_l_over_1_in_words,
    page_halves_in_one_group, page_halves_alone, page_tall_before_branches,
    page_old_stacked, page_strike_through, page_l_at_line_ends, page_overlapping_lines, page_tall_title,
    page_back_to_back, page_nested_indented, page_old_touching_branch, page_old_below_tree,
    page_halves_lower_first, page_tip_high, page_short_lower_piece, page_big_line_beside,
    page_stacked_trees, page_strike_short_last_line, page_title_first_branch_two, page_old_below_stroke,
    page_square_two_strokes, page_square_flick)}


# ---------- 在 T 上也能算的几样（第 4 条） ----------

def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def read_table(p):
    """已读段落表：每一组交一条整组的读法（照 tests/test_line_reads.py 的 TableTest 造），范围是整页。"""
    groups = [dict(g, version=paragraphs.version(p.strokes[g["id"]])) for g in p.groups]
    reads = [dict(req="r1", t=k + 1, anchor=g["id"], ids=[s["id"] for s in p.strokes[g["id"]]], version=g["version"],
                  text=f"读{g['id']}") for k, g in enumerate(groups)]
    page = dict(strokes=[s for ss in p.strokes.values() for s in ss], reads=reads)
    return paragraphs.table(page, groups, p.strokes, dict(x0=-1000, y0=-1000, x1=3000, y1=3000), False, 0)


def unchanged(p):
    """M2 前后都该一字不差的几样。只用 T 已有的函数，不碰 brackets、BRACKETS。
    版面另记一份看得懂的（每一行、每一段怎么写），对不上时好查。"""
    lay = relations.page_layout(p.groups, p.strokes)
    found = {}
    relations.describe(p.groups, p.strokes, (), found)
    return dict(lines=[structure.line_text(lay, n) for n in range(len(lay["lines"]))],
                blocks=[structure.block_text(lay, n) for n in range(len(lay["blocks"]))],
                layout=sha(lay), evidence=sha(red_runs.layout_evidence(p.groups, p.strokes)),
                bare=sorted(found.get("bare", ()), key=lambda g: int(g[1:])), table=sha(read_table(p)))


def t_view(p):
    """生成 FROZEN 用：上面几样，加上 T 的句子。"""
    return dict(unchanged(p), describe=relations.describe(p.groups, p.strokes))


# --- FROZEN：T（4a61f23）上现算的，由 t_view 生成，别手改 ---
FROZEN = {
    'one_group': {
        'describe': {},
        'bare': [],
        'lines': ['g2:1', 'g1+g2:2', 'g2:3'],
        'blocks': ['g1+g2:2', 'g2:1', 'g2:3'],
        'layout': 'eaeee6ee65189947d9a479aa2a6f223504c509ea15b3ef99a41a531116358de2',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '5450afc0bdb0070af635564f12d330b29bacaa34498417e3d998ec9fa44fd092',
    },
    'title_first_branch': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g2', 'g3', 'g4'],
        'blocks': ['g1', 'g2 / g3 / g4'],
        'layout': '25461159e34e6c51c75208247f8a1d99bcac7ba6943992fdc2c76d48f3e1af12',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '95000c4d60a47941dce82af1888eac1e3bada1c6af91522a5020ec61a2f48f2c',
    },
    'old_with_title': {
        'describe': {'g5': '竖着画在 3 行左侧：g2 / g3 / g4（整段）'},
        'bare': ['g5'],
        'lines': ['g2', 'g1', 'g3', 'g4'],
        'blocks': ['g2 / g3 / g4', 'g1'],
        'layout': '332f46bba32fb99bc584a064d785423acf303793f65680224e94c82bb9007c1d',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '3ab19b3bd1f8471232241075e36f211152ebe189f332d022383ec4e27a3d6c88',
    },
    'old_alone': {
        'describe': {'g4': '竖着画在 3 行左侧：g1 / g2 / g3（整段）'},
        'bare': ['g4'],
        'lines': ['g1', 'g2', 'g3'],
        'blocks': ['g1 / g2 / g3'],
        'layout': 'bb72d61fbb1baf5f1e79de212b8fa74b49347fd65939a01d5a404bcca549dc19',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '6e0ff0af9484ee721e2ab40e2dd4e2be679434d56ccfe974eb7c52d857689b00',
    },
    'short_alone': {
        'describe': {},
        'bare': [],
        'lines': ['g2', 'g1+g4', 'g3'],
        'blocks': ['g2 / g3', 'g1+g4'],
        'layout': 'e4ac02da60803aa5ddab4f6015ac08bf182968821f340a9168cb12390386c7ee',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'da957c376fd1bbf6628a54bf9fac0d36ee7e6793524a3f036646fdfb088fe721',
    },
    'short_alone_red': {
        'describe': {'g4': '位于 g1 与 g2 之间'},
        'bare': [],
        'lines': ['g2', 'g4', 'g1', 'g3'],
        'blocks': ['g2 / g3', 'g4', 'g1'],
        'layout': '36a2c2900e2bd2ab1d7aec76cba6c1f9b5700b9a3e616e74adbda0d698d9d5fc',
        'evidence': 'b6ad63c8c3a92a502b54d141c8c899efeecff5cdd0057f99712ef5b2abd4abe9',
        'table': '0da4ad3bd2d4e2c2a17d39b3c16f4505f8dd23e71a650e7a683077a8bc999754',
    },
    'two_strokes': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g2', 'g3'],
        'blocks': ['g1', 'g2', 'g3'],
        'layout': '73509934d24f55969fd62c6832b3dcfef42fe84d2031e92cd42ba30795b1094f',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '569194a1ec4461b7cd3944100bddc841d8632a7325aa01dcf8b197511ad5b434',
    },
    'two_strokes_title': {
        'describe': {},
        'bare': [],
        'lines': ['g2', 'g1', 'g3', 'g4'],
        'blocks': ['g2', 'g1', 'g3', 'g4'],
        'layout': '95a31a8b9b4cd627f31ede4d95f8471e7cb8d8a4d00928f4c3f802686e54a31b',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '79793c28fdb9360c2fb2a48c364614ea089ac0c03873f79f2c4a83c68655058a',
    },
    'nested': {
        'describe': {'g7': '竖着画在 3 行左侧：g4 / g5 / g6（整段）'},
        'bare': ['g7'],
        'lines': ['g2', 'g4', 'g1', 'g3', 'g5', 'g6', 'g8'],
        'blocks': ['g2', 'g4 / g5 / g6', 'g1', 'g3', 'g8'],
        'layout': '6abd84f846f41ac2c1d37b23aea6a8128368e755efc4ecf71b698ea54e20504c',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'e297ed255e6ad91bf443e939e2f9b7f0776a5dcef170936449a82b94ec63e6d6',
    },
    'vline_alone': {
        'describe': {'g4': '竖着画在 3 行右侧：g1 / g2 / g3（整段）'},
        'bare': ['g4'],
        'lines': ['g1', 'g2', 'g3'],
        'blocks': ['g1 / g2 / g3'],
        'layout': 'ff096ede62a39e74cd32f04da5e0a03d17796b3446c098b73d0ba9eef6e2de8a',
        'evidence': '5b95c5a98d0f1a99878c8158e94d7e8ea034aa3d4bc41ba8f294b35455a48fa3',
        'table': 'd1f8411d4b5e5c3c40af212e9d55197dda253cf8701b2bd66605f674a2db571d',
    },
    'vline_in_group': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g2', 'g3', 'g4'],
        'blocks': ['g1 / g2 / g3 / g4'],
        'layout': '77111e650af2639918385950ec1d467fc6a0bd9e625185525d60c447836b3fa6',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'e6efdd605412164f3b0c9815e1b51ecdec3486de807e6d4cb763dc9357cb1a06',
    },
    'red_tree': {
        'describe': {'g2': '回头补写，写在 g1 右侧', 'g3': '回头补写', 'g4': '回头补写'},
        'bare': [],
        'lines': ['g2', 'g1+g3', 'g4'],
        'blocks': ['g1+g3', 'g2', 'g4'],
        'layout': '4bdcf5589a25831b693fdace717e5a7f1b905fa3b9a576fa301204386e961216',
        'evidence': '9920687d93cb44f9013f447b7c638346c621c941d67c8463efb9c3c53d9a76a5',
        'table': '141e212f64721150f07366f4451e5d6c4fe39d78180e21b9d8e5c2f1bd0e30bf',
    },
    'long': {
        'describe': {},
        'bare': [],
        'lines': ['g2', 'g3', 'g4', 'g5', 'g1', 'g6', 'g7', 'g8', 'g9', 'g10'],
        'blocks': ['g1', 'g2 / …… / g10'],
        'layout': '56449c48f4413e83542cb75944831ec8be5850e18db0e285dfa78abb1d9f2615',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '88a6c77c3decbdde2b1fb248e0d690c43b0e91d47c7984c62e4f83da0456f70f',
    },
    'two_in_group': {
        'describe': {},
        'bare': [],
        'lines': ['g1:1', 'g1:2', 'g1:3', 'g1:4'],
        'blocks': ['g1:2', 'g1:1', 'g1:4', 'g1:3'],
        'layout': '6e5ea3f09a745e7a531f36afeddca2eac51bd0a1b258b9173cffda6585c72dd2',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '8cbcd7bdc3c03b28019847d8af350318f7ac95e42e9de6bd44d964a8b5b56546',
    },
    'close_brace': {
        'describe': {'g4': '在 g5 右侧', 'g5': '竖着画在 3 行右侧：g1 / g2 / g3（整段）'},
        'bare': ['g5'],
        'lines': ['g1', 'g2', 'g4', 'g3'],
        'blocks': ['g1 / g2 / g3', 'g4'],
        'layout': '5248f5074d1680c21603e60b546727be325e95b0c4a82bbb052f537a0882106f',
        'evidence': '3493e684da1cb070fdab5d9067ea43afaebd4c4470894fbf0ca02ee5fd0efcaf',
        'table': '65f27a80c003ff20da6578735be6d13f0601b558d3a3cce83f9b97dfc0cd7d20',
    },
    'big_writing': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g2', 'g3', 'g4'],
        'blocks': ['g1 / g2 / g3', 'g4'],
        'layout': '6929987cd8018552b83b58e61fbae778759fd8704a4bd27e9a48b1b07a1577d2',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '465bf77c2cff89546f690581d460c01efa1a37588a07e334512487171e171668',
    },
    'big_four': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g2', 'g3', 'g4'],
        'blocks': ['g1 / g2 / g3', 'g4'],
        'layout': '12adc34c89b7239fdd0b4e2046c4877b443a1553ea00a8d321ef6b194636383a',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'b477708ac2647d10aa1a3283e5dd7fb546ee1b7cf1b39c563852ef63186cba4e',
    },
    'abs': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g2', 'g3', 'g4'],
        'blocks': ['g1 / g2 / g3', 'g4'],
        'layout': '7eb2bb08df0b75380067a801e652c9988ee0394251184c1e196394793f14210a',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '2cf45b3f199d6fbc4b3afbe7215506d2fc84543342fdb7d92a7b5547dcc2282b',
    },
    'beta': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g2', 'g3', 'g4'],
        'blocks': ['g1 / g2 / g3 / g4'],
        'layout': '199144234ed36853f2db0000cb2774b2e10accfade558c68cd2f69931e589b0e',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '28a3f12bc5daeecd608e10b35a8375b56ff451d27eee23bca8a40d83fc4ac53e',
    },
    'l_over_1': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g2', 'g3'],
        'blocks': ['g1', 'g2', 'g3'],
        'layout': '046d4a14f29bb24ae8a27c27905bb0a48216edcc1b1153a9e5afa1712dd1f9ac',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '885259d154388587da36c78ea4ab48f324ece0fe2a96642542c2caf1516e4b6d',
    },
    'l_over_1_in_words': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g2', 'g3'],
        'blocks': ['g1 / g2 / g3'],
        'layout': 'c7b193dfbdc864187d8bd36e76f2b2889d78f055a21ff790675444c16504b0dc',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '222461e4fb1079bc9792a47255aef3097b54f9dbaf1285835404169a6cccada7',
    },
    'halves_in_one_group': {
        'describe': {},
        'bare': [],
        'lines': ['g1:1', 'g1:2', 'g1:3'],
        'blocks': ['g1:1', 'g1:2', 'g1:3'],
        'layout': 'c7eaf8b2eb2b07249d0a7464d90cfa197bb49ad3ed472100e3f9e1c7aaf7abc5',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '058754b368f0dfffae12e65eb4990aba3e7dae29040f198f678150469d3363c2',
    },
    'halves_alone': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g4', 'g2', 'g5', 'g3'],
        'blocks': ['g4 / g5', 'g1 / g2 / g3'],
        'layout': '9bad4d006c4e7f0778aece7d57e2bf9ca400d66c4c5503d5ad810391cbd2f574',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'fd69d463a28dfe4fb7cd83afaeb41cf80aa775157373e4c7e1b3a72cd6426798',
    },
    'tall_before_branches': {
        'describe': {},
        'bare': [],
        'lines': ['g3', 'g1', 'g4', 'g5'],
        'blocks': ['g3 / g4 / g5', 'g1'],
        'layout': '2757bcc185cab39a68c02d8c6d0e24ebc4c4085b196e96bd20393acf761ee44a',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '9c3cd25b0786e7ee9967a86599958052b9f015319da0f817e44400bac5b1bcb7',
    },
    'old_stacked': {
        'describe': {'g5': '接在 g3 下方', 'g6': '竖着画在 2 行左侧：g1 / g2', 'g7': '竖着画在 2 行左侧：g3 / g5'},
        'bare': ['g6', 'g7'],
        'lines': ['g1', 'g2', 'g3', 'g4', 'g5'],
        'blocks': ['g1 / g2 / g3 / g5', 'g4'],
        'layout': '293a83ddb054421e5f29147a9d73509d8a63a2a28dbc28979a5163be86949adc',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '957bce9e47cf8be4c52a6ced5d9ab34b0dc324f852826a9037baebd7021f3f30',
    },
    'strike_through': {
        'describe': {},
        'bare': ['g4'],
        'lines': ['g1', 'g2', 'g3'],
        'blocks': ['g1 / g2 / g3'],
        'layout': 'ff096ede62a39e74cd32f04da5e0a03d17796b3446c098b73d0ba9eef6e2de8a',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '2e4d6d37bad274068f12dd301b962131d691ff2a76f650b0c9ac294e57d3112b',
    },
    'l_at_line_ends': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g2', 'g3', 'g4', 'g5'],
        'blocks': ['g1 / g2 / g3 / g4 / g5'],
        'layout': '8caea534360f249e7614b9ed39ca9451d508ddf47fd483c6fce6b612930fbc6f',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '66853c6dc5477b61ec0314b0287ca3d9772ca3882a386c5f57e04d3aab95b478',
    },
    'overlapping_lines': {
        'describe': {},
        'bare': [],
        'lines': ['g3', 'g4', 'g1', 'g5'],
        'blocks': ['g3 / g4 / g5', 'g1'],
        'layout': '8f20e600c0ddf41bb9defbbebeeb298f554539b329965b44622d8bfb68bed0ae',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '87f2102686b338eccd0296f0370fe93486749baffda5216d80f939e686c344ac',
    },
    'tall_title': {
        'describe': {},
        'bare': [],
        'lines': ['g3', 'g4', 'g1', 'g5'],
        'blocks': ['g3 / g4 / g5', 'g1'],
        'layout': '8b3fac79e56832badea9bb5d3aee3ae361dd1d49c4f6e636ccc332d4921562c6',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '749b28f70fad2df4e9fc9a0d802566951cee42c9f818277b00c6914244f62499',
    },
    'back_to_back': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g2', 'g3+g6', 'g4', 'g5'],
        'blocks': ['g3+g6', 'g1', 'g2', 'g4 / g5'],
        'layout': '428540e7102da7a777b0af62fd550f741091a103e49bcbb19c162a42feab272e',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '55784f5ed0cb88ff0a0172eda5beadd2ea6140e622bc3fe1031e6a042d82b55c',
    },
    'nested_indented': {
        'describe': {'g7': '竖着画在 3 行左侧：g4 / g5 / g6'},
        'bare': ['g7'],
        'lines': ['g2', 'g4', 'g1', 'g3', 'g5', 'g6', 'g8'],
        'blocks': ['g2', 'g4', 'g1', 'g3', 'g5', 'g6', 'g8'],
        'layout': 'e62b469213eceb263f8ee76a31ea84e753a2bf088d9397960e60fe6ab4d0fdd7',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '9edd69a3c956af83d6f245868647d5a484fb2a83c13f1de0d5963767812d673b',
    },
    'old_touching_branch': {
        'describe': {'g4': '竖着画在 3 行左侧：g1 / g2 / g3'},
        'bare': ['g4'],
        'lines': ['g1', 'g2', 'g3'],
        'blocks': ['g1', 'g2 / g3'],
        'layout': '523d9de4fdd8acbde139680bf03d036d6fb1f46f819ac822d35b045c590ba8fd',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'c1c725fabcbbb5eca3ddbb34efebf969c45f0625efa59cc03f5ddef9f66f62b2',
    },
    'old_below_tree': {
        'describe': {'g4': '竖着画在 2 行左侧：g2 / g3（整段）'},
        'bare': ['g4'],
        'lines': ['g1:1', 'g1:2', 'g2', 'g3'],
        'blocks': ['g1:2', 'g1:1', 'g2 / g3'],
        'layout': '5775250aa5e8d22cbab425528792054f82048e8b2aa1ab4202740977d68446dc',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '982cab1046dcc1859f9ec6870c39454eeed50664dbbfc72e3362218e0d7f87db',
    },
    'halves_lower_first': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g5', 'g2', 'g4', 'g3'],
        'blocks': ['g5 / g4', 'g1 / g2 / g3'],
        'layout': '31a42cae7c0c315340405b7bdf49740fa21e7597619f90664905b5995d381ebc',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '79dc3a17cd46eab33cdc3fec1a784201f0cd564320cd71ca1c121a0ceb946e0b',
    },
    'tip_high': {
        'describe': {},
        'bare': [],
        'lines': ['g4', 'g2', 'g5', 'g3', 'g6', 'g7'],
        'blocks': ['g4 / g5 / g6 / g7', 'g2', 'g3'],
        'layout': 'f2b6f2393b4b783ae9fe3ab83580221e76b29573c2d71a667a9e9b54c71e17f7',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '7d9f1742efa321714df6128d85a34219e6e255734f0a4873b724ccedb77fef7a',
    },
    'short_lower_piece': {
        'describe': {},
        'bare': [],
        'lines': ['g1+g5', 'g2', 'g6', 'g3', 'g4'],
        'blocks': ['g1+g5 / g2 / g3 / g4', 'g6'],
        'layout': '510707496e0205bdd0415361f96232da0f4109efb3ebdf00cafbccaf816997cd',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'd656df7091aa6af3c17c61654f770ff022a6a16331c6dfaa342550bcd2a47e53',
    },
    'big_line_beside': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g3', 'g2'],
        'blocks': ['g1 / g2', 'g3'],
        'layout': '8c9276b6bfba6bea06ff33ae95835215667fc5c70a60eb14785697e6aec595a3',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'cf490c45cca72aa12de28a18254734c878f47e765ef5a7fe41c0c5f87b951aa1',
    },
    'stacked_trees': {
        'describe': {},
        'bare': [],
        'lines': ['g2', 'g1', 'g3', 'g4', 'g6', 'g5', 'g7', 'g8'],
        'blocks': ['g2', 'g1', 'g3 / g4', 'g6', 'g5', 'g7 / g8'],
        'layout': '5a9726df43c1de020793580d5fe06e973955f03b631e84d00af7c8c28a3d7b31',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'f6a417b268b0152903c95cb2a9692c234e31839c9c1c031338d71cffe0843af8',
    },
    'strike_short_last_line': {
        'describe': {},
        'bare': ['g4'],
        'lines': ['g1', 'g2', 'g3'],
        'blocks': ['g1 / g2 / g3'],
        'layout': '198a2e57817fd4d107fc5bf68ebb94fb8077c155596b0410dd8e58f36c9ed747',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'cea152efbc5a836feda8d6af3531a5098a7106dfb78874a60e4eefdbe9cb7b9b',
    },
    'title_first_branch_two': {
        'describe': {},
        'bare': [],
        'lines': ['g1', 'g2'],
        'blocks': ['g1', 'g2'],
        'layout': '0567870e5f6a9d20a0db4a8eb80a0930d97e323b65e6215d813f05290a789a80',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'f8b2f4b835656f3253fd5f835fe3df46f8b90b72c6bf04c7d5fa0563e216d3c8',
    },
    'old_below_stroke': {
        'describe': {'g5': '竖着画在 2 行左侧：g2 / g3（整段）'},
        'bare': ['g5'],
        'lines': ['g4+g1', 'g2', 'g3'],
        'blocks': ['g4+g1', 'g2 / g3'],
        'layout': '3ae0b7f44f0c61a26cdacf98aa1469bb1a67b5b7a3483f3d513436514c3cd047',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'f5d2b199b58c14fc101eb10fa3dfb47abd30de218c369899a9b880307490f57a',
    },
    'square_two_strokes': {
        'describe': {},
        'bare': [],
        'lines': ['g3', 'g4', 'g5', 'g6'],
        'blocks': ['g3 / g4 / g5 / g6'],
        'layout': 'b2a0bd5231d72f50b23227a950d4ffbbe85a2d787b9d5d6e960da5a9181713ee',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': '4539846260908fcb3d53a8a4e1e1a56671fe31dc1ab95b2050c63fe6482ab713',
    },
    'square_flick': {
        'describe': {},
        'bare': [],
        'lines': ['g3', 'g4', 'g5', 'g6'],
        'blocks': ['g3 / g4 / g5 / g6'],
        'layout': 'b2a0bd5231d72f50b23227a950d4ffbbe85a2d787b9d5d6e960da5a9181713ee',
        'evidence': 'ce06461b3f0beb439788fff85c172d011090e2002fca41f87c9344464d16541a',
        'table': 'c531876de540401d527b8a5310d02207598e68d41a7ab1c4e7f07ea0c3769270',
    },
}
# --- FROZEN 完 ---


class UnchangedTest(unittest.TestCase):
    """第 4 条：每一页（含括号的那些）上，版面（行、块、段）、交稿证据（red_runs.layout_evidence）、
    「只是记号」的组（describe 的 found["bare"]）、已读段落表（paragraphs.table），都和 T 写死的一字不差。T 上也该过。"""
    maxDiff = None

    def setUp(self):
        # 2026-12-08 起 M2 默认关着〔2026-12-08-1〕：明着打开，查的仍是「开着 M2 这几样也不变」
        on = mock.patch.object(relations, "BRACKETS", True)
        on.start()
        self.addCleanup(on.stop)

    def check(self, *keys):
        for name, make in PAGES.items():
            with self.subTest(page=name):
                got = unchanged(make())
                self.assertEqual({k: got[k] for k in keys}, {k: FROZEN[name][k] for k in keys})

    def test_layout(self):
        self.check("lines", "blocks", "layout")

    def test_red_layout_evidence(self):
        self.check("evidence")

    def test_bare_marks(self):
        self.check("bare")

    def test_read_table(self):
        self.check("table")


class SwitchTest(unittest.TestCase):
    maxDiff = None

    def test_switch_off_is_T(self):
        """第 4 条：默认关着（2026-12-08 第一步实验后不留〔2026-12-08-1〕，代码留着）；
        relations.BRACKETS = False 时，describe 在每一页上整份和 T 写死的一样（开关关掉就是 T）。"""
        self.assertIs(relations.BRACKETS, False)
        with mock.patch.object(relations, "BRACKETS", False):
            for name, make in PAGES.items():
                with self.subTest(page=name):
                    p = make()
                    self.assertEqual(relations.describe(p.groups, p.strokes), FROZEN[name]["describe"])


class BracketCase(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        # M2 2026-12-08 起默认关着〔2026-12-08-1〕：这里明着打开，M2 的代码照旧有测试盖着
        on = mock.patch.object(relations, "BRACKETS", True)
        on.start()
        self.addCleanup(on.stop)

    def run_page(self, name):
        """这一页的 (笔迹, 版面, brackets 的结果, M2 的句子)。顺带查第 3 条：T 有的每一句都还在、都以 T 的句子开头，
        多出来句子的只能是挂括号的组。"""
        p = PAGES[name]()
        lay = relations.page_layout(p.groups, p.strokes)
        found = relations.brackets(p.groups, p.strokes)
        said = relations.describe(p.groups, p.strokes)
        old = FROZEN[name]["describe"]
        for gid, words in old.items():
            self.assertTrue(said.get(gid, "").startswith(words), f"{gid}：{said.get(gid)!r} 不以 T 的 {words!r} 开头")
        self.assertLessEqual(set(said) - set(old), {b["host"] for b in found})
        return p, lay, found, said

    def same(self, b, lay, *, ids, groups, host, rows, refs, shape="括号", opens="右", facing=None, facing_ref=None,
             straddle=(), standalone=False, chain=False, nested=False, old=False):
        """rows：每一行开口那一边的块（块的写法，如 ["g2:1"]），从上到下；括住的行（lines）按这些块在版面里的行号算。
        facing：对着的那一行那一边的块；straddle：两边都有字的块。外框（box）不断言：规格没说算不算笔宽。"""
        at = {r["ref"]: i for i, r in enumerate(lay["rows"])}

        def line(ref):
            return lay["rows"][at[ref]]["line"]

        self.assertEqual((list(b["ids"]), list(b["groups"]), b["host"]), (ids, groups, host))
        self.assertEqual((b["shape"], b["open"]), (shape, opens))
        self.assertEqual(list(b["lines"]), [line(rs[0]) for rs in rows])
        self.assertEqual([list(r) for r in b["rows"]], [[at[x] for x in rs] for rs in rows])
        self.assertEqual(list(b["refs"]), refs)
        if facing is None:
            self.assertEqual((b["facing"], b["facing_rows"], b["facing_ref"]), (None, None, None))
        else:
            self.assertEqual((b["facing"], list(b["facing_rows"]), b["facing_ref"]),
                             (line(facing[0]), [at[x] for x in facing], facing_ref))
        self.assertEqual(sorted(b["straddle"] or ()), sorted(at[x] for x in straddle))
        # 「{」「}」两头的钩一样长、竖线没有钩：都不像 ├ └
        self.assertEqual({k: bool(b[k]) for k in ("standalone", "chain", "nested", "old", "branch")},
                         dict(standalone=standalone, chain=chain, nested=nested, old=old, branch=False))

    def after(self, name, gid, words):
        """接在 T 那一句后面：T 有句子用「；」接，没有就单独成句。"""
        before = FROZEN[name]["describe"].get(gid, "")
        return f"{before}；{words}" if before else words


class FindTest(BracketCase):
    """第 1、3 条：常见的画法，每种一条；断言 brackets 的字段和 describe 的句子（逐字）。"""

    def test_bracket_and_branches_in_one_group(self):
        """括号和右边的三支写成一组 g2。标题 g1 和中间那一支在版面的同一行（g1+g2:2），但整块在括号左边：
        括住的那一行只列 g2:2，标题是对着的那一行。"""
        p, lay, found, said = self.run_page("one_group")
        b, = found
        self.same(b, lay, ids=["s2-0"], groups=["g2"], host="g2", rows=[["g2:1"], ["g2:2"], ["g2:3"]],
                  refs=["g2:1", "g2:2", "g2:3"], facing=["g1"], facing_ref="g1")
        self.assertEqual(said["g2"], self.after("one_group", "g2", "g2 里有一道括号，右边括住 3 行：g2:1 / g2:2 / g2:3；左边对着 g1"))

    def test_title_and_first_branch_in_one_group(self):
        """「标题 { 第一支」写成一块 g1：括住的第一行写「g1 右边那段」，对着的写「g1 左边那段」（规格「怎么说」的例子）。"""
        p, lay, found, said = self.run_page("title_first_branch")
        b, = found
        self.same(b, lay, ids=["s1-3"], groups=["g1"], host="g1", rows=[["g1"], ["g2"], ["g3"], ["g4"]],
                  refs=["g1 右边那段", "g2", "g3", "g4"], facing=["g1"], facing_ref="g1 左边那段", straddle=["g1"])
        self.assertEqual(said["g1"], self.after("title_first_branch", "g1",
                                                "g1 里有一道括号，右边括住 4 行：g1 右边那段 / g2 / g3 / g4；左边对着 g1 左边那段"))
        p.groups[0]["note_on"] = "某条蓝字批注"  # 写在蓝字批注上的组不挂句子，和 describe 别的句子一样
        self.assertNotIn("g1", relations.describe(p.groups, p.strokes))

    def test_old_standalone_with_facing(self):
        """自成一组、高过 2.2 个字高、M2 以前已经说得出的「{」：行照老办法，老句子一个字不改，只接「；左边对着 g1」。"""
        p, lay, found, said = self.run_page("old_with_title")
        b, = found
        self.same(b, lay, ids=["s5-0"], groups=["g5"], host="g5", rows=[["g2"], ["g3"], ["g4"]], refs=["g2", "g3", "g4"],
                  facing=["g1"], facing_ref="g1", standalone=True, old=True)
        self.assertEqual(FROZEN["old_with_title"]["describe"]["g5"], "竖着画在 3 行左侧：g2 / g3 / g4（整段）")
        self.assertEqual(said["g5"], "竖着画在 3 行左侧：g2 / g3 / g4（整段）；左边对着 g1")

    def test_old_standalone_without_facing(self):
        """同上、左边没有字：一个字不加，整页的句子和 T 一样。"""
        p, lay, found, said = self.run_page("old_alone")
        b, = found
        self.same(b, lay, ids=["s4-0"], groups=["g4"], host="g4", rows=[["g1"], ["g2"], ["g3"]], refs=["g1", "g2", "g3"],
                  standalone=True, old=True)
        self.assertEqual(said, FROZEN["old_alone"]["describe"])

    def test_short_standalone_two_lines(self):
        """自成一组、只有 1.6–2.2 个字高、只括两行的「{」（M2 以前不当它是竖着的一笔）：新认出的，照老句子的样子说，
        两行正好是一整段带「（整段）」，后面接对着的标题。"""
        p, lay, found, said = self.run_page("short_alone")
        b, = found
        self.same(b, lay, ids=["s4-0"], groups=["g4"], host="g4", rows=[["g2"], ["g3"]], refs=["g2", "g3"],
                  facing=["g1"], facing_ref="g1", standalone=True)
        self.assertEqual(said["g4"], self.after("short_alone", "g4", "竖着画在 2 行左侧：g2 / g3（整段）；左边对着 g1"))

    def test_short_standalone_red_after_old_words(self):
        """同上、括号是红笔：T 已经给了它一句红笔的位置话，括号的话用「；」接在后面。"""
        p, lay, found, said = self.run_page("short_alone_red")
        b, = found
        self.same(b, lay, ids=["s4-0"], groups=["g4"], host="g4", rows=[["g2"], ["g3"]], refs=["g2", "g3"],
                  facing=["g1"], facing_ref="g1", standalone=True)
        self.assertEqual(FROZEN["short_alone_red"]["describe"]["g4"], "位于 g1 与 g2 之间")
        self.assertEqual(said["g4"], "位于 g1 与 g2 之间；竖着画在 2 行左侧：g2 / g3（整段）；左边对着 g1")

    def test_two_strokes_in_two_groups(self):
        """一个「{」分两笔画（上半笔在 g1、下半笔在 g3）：接成一道，句子挂在先写的 g1。
        开口按接起来的整道括号的两端（最上、最下的端点）量；单看每半笔，两端的平均和中位数一样，是直的。"""
        p, lay, found, said = self.run_page("two_strokes")
        b, = found
        self.same(b, lay, ids=["s1-0", "s3-0"], groups=["g1", "g3"], host="g1", rows=[["g1"], ["g2"], ["g3"]],
                  refs=["g1", "g2", "g3"], chain=True)
        self.assertEqual(said["g1"], self.after("two_strokes", "g1", "g1、g3 里的 2 笔接成一道括号，右边括住 3 行：g1 / g2 / g3"))

    def test_two_strokes_with_facing(self):
        """同上、左边有标题。猜：接起来的那句也和「夹在字的组里的」一样接「；左边对着 …」（规格那一条的例子写到「：……」为止）。"""
        p, lay, found, said = self.run_page("two_strokes_title")
        b, = found
        self.same(b, lay, ids=["s2-0", "s4-0"], groups=["g2", "g4"], host="g2", rows=[["g2"], ["g3"], ["g4"]],
                  refs=["g2", "g3", "g4"], facing=["g1"], facing_ref="g1", chain=True)
        self.assertEqual(said["g2"], self.after("two_strokes_title", "g2",
                                                "g2、g4 里的 2 笔接成一道括号，右边括住 3 行：g2 / g3 / g4；左边对着 g1"))

    def test_nested(self):
        """括号里套括号：外层（「{ A」一组 g2）只列第一层分支 A、B、C；B1–B3 在里层括号开口那一边、比里层还远，不算外层的。
        里层（单独一组 g7、写在三支之后）是 M2 以前已经说得出的，老句子接「；左边对着 g3」，标「套着的」。"""
        p, lay, found, said = self.run_page("nested")
        outer, inner = found
        self.same(outer, lay, ids=["s2-0"], groups=["g2"], host="g2", rows=[["g2"], ["g3"], ["g8"]], refs=["g2", "g3", "g8"],
                  facing=["g1"], facing_ref="g1")
        self.same(inner, lay, ids=["s7-0"], groups=["g7"], host="g7", rows=[["g4"], ["g5"], ["g6"]], refs=["g4", "g5", "g6"],
                  facing=["g3"], facing_ref="g3", standalone=True, nested=True, old=True)
        self.assertEqual(said["g2"], self.after("nested", "g2", "g2 里有一道括号，右边括住 3 行：g2 / g3 / g8；左边对着 g1"))
        self.assertEqual(FROZEN["nested"]["describe"]["g7"], "竖着画在 3 行左侧：g4 / g5 / g6（整段）")
        self.assertEqual(said["g7"], "竖着画在 3 行左侧：g4 / g5 / g6（整段）；左边对着 g3")

    def test_vline_right_of_lines(self):
        """几行右边单独一道红竖线（M2 以前已经说得出）：直的，两边都试，左边三行；右边没有字，句子和 T 一样。"""
        p, lay, found, said = self.run_page("vline_alone")
        b, = found
        self.same(b, lay, ids=["s4-0"], groups=["g4"], host="g4", shape="竖线", opens="左", rows=[["g1"], ["g2"], ["g3"]],
                  refs=["g1", "g2", "g3"], standalone=True, old=True)
        self.assertEqual(said, FROZEN["vline_alone"]["describe"])

    def test_vline_inside_text_group(self):
        """竖线和第三行写成一组 g3。猜：竖线的句子照「夹在字的组里的」那一条，写成「g3 里有一道竖线，左边挨着 3 行：……」
        （规格只写了「一道竖线，右边挨着 3 行：……」）。第四行在竖线下面，这一段 4 行、括住 3 行，不会有「（整段）」的疑问。"""
        p, lay, found, said = self.run_page("vline_in_group")
        b, = found
        self.same(b, lay, ids=["s3-4"], groups=["g3"], host="g3", shape="竖线", opens="左", rows=[["g1"], ["g2"], ["g3"]],
                  refs=["g1", "g2", "g3"])
        self.assertEqual(said["g3"], self.after("vline_in_group", "g3", "g3 里有一道竖线，左边挨着 3 行：g1 / g2 / g3"))

    def test_red_tree(self):
        """红笔写的一棵树：红标题和「{」一组 g1，三支 g2–g4。标题和中间那一支同一行（g1+g3），标题整块在左边：
        括住的那一行只写 g3，对着的写 g1。"""
        p, lay, found, said = self.run_page("red_tree")
        b, = found
        self.same(b, lay, ids=["s1-4"], groups=["g1"], host="g1", rows=[["g2"], ["g3"], ["g4"]], refs=["g2", "g3", "g4"],
                  facing=["g1"], facing_ref="g1")
        self.assertEqual(said["g1"], self.after("red_tree", "g1", "g1 里有一道括号，右边括住 3 行：g2 / g3 / g4；左边对着 g1"))

    def test_more_than_six_lines(self):
        """括住 8 行：超过 structure.LIST_MAX（6）只写头尾。"""
        p, lay, found, said = self.run_page("long")
        b, = found
        branches = [f"g{k}" for k in range(2, 10)]
        self.same(b, lay, ids=["s1-4"], groups=["g1"], host="g1", rows=[[g] for g in branches], refs=branches,
                  facing=["g1"], facing_ref="g1")
        self.assertEqual(said["g1"], self.after("long", "g1", "g1 里有一道括号，右边括住 8 行：g2 / …… / g9；左边对着 g1"))

    def test_two_in_one_group(self):
        """同一组 g1 里两处括号：按上沿从上到下，用「；」接。"""
        p, lay, found, said = self.run_page("two_in_group")
        up, low = found
        self.same(up, lay, ids=["s1-0"], groups=["g1"], host="g1", rows=[["g1:1"], ["g1:2"]], refs=["g1:1", "g1:2"])
        self.same(low, lay, ids=["s1-9"], groups=["g1"], host="g1", rows=[["g1:3"], ["g1:4"]], refs=["g1:3", "g1:4"])
        self.assertEqual(said["g1"], self.after("two_in_group", "g1",
                                                "g1 里有一道括号，右边括住 2 行：g1:1 / g1:2；g1 里有一道括号，右边括住 2 行：g1:3 / g1:4"))

    def test_close_brace_faces_right(self):
        """「}」开口朝左（M2 以前已经说得出、竖着画在 3 行右侧）；右边对着先写好的一句红笔：老句子后面接「；右边对着 g4」。"""
        p, lay, found, said = self.run_page("close_brace")
        b, = found
        self.same(b, lay, ids=["s5-0"], groups=["g5"], host="g5", opens="左", rows=[["g1"], ["g2"], ["g3"]],
                  refs=["g1", "g2", "g3"], facing=["g4"], facing_ref="g4", standalone=True, old=True)
        self.assertEqual(FROZEN["close_brace"]["describe"]["g5"], "竖着画在 3 行右侧：g1 / g2 / g3（整段）")
        self.assertEqual(said["g5"], "竖着画在 3 行右侧：g1 / g2 / g3（整段）；右边对着 g4")

    def test_two_halves_in_one_group(self):
        """（带队补的）两半笔和三支写在同一组 g1：接成一道，只落在一个组里，照「夹在字的组里的」那一句说。"""
        p, lay, found, said = self.run_page("halves_in_one_group")
        b, = found
        self.same(b, lay, ids=["s1-0", "s1-9"], groups=["g1"], host="g1", rows=[["g1:1"], ["g1:2"], ["g1:3"]],
                  refs=["g1:1", "g1:2", "g1:3"], chain=True)
        self.assertEqual(said["g1"], self.after("halves_in_one_group", "g1", "g1 里有一道括号，右边括住 3 行：g1:1 / g1:2 / g1:3"))

    def test_two_halves_each_alone(self):
        """（带队补的）两半笔各自成组 g4、g5（M2 以前当两行字排进版面）：接成一道，挂在先写的 g4。"""
        p, lay, found, said = self.run_page("halves_alone")
        b, = found
        self.same(b, lay, ids=["s4-0", "s5-0"], groups=["g4", "g5"], host="g4", rows=[["g1"], ["g2"], ["g3"]],
                  refs=["g1", "g2", "g3"], standalone=True, chain=True)
        self.assertEqual(said["g4"], self.after("halves_alone", "g4", "g4、g5 里的 2 笔接成一道括号，右边括住 3 行：g1 / g2 / g3"))

    def test_tall_bracket_drawn_before_branches(self):
        """（带队补的）高过 2.2 个字高、自成一组、先画后写分支的「{」：老办法只看写在它前面的行、说不出，照新办法认（不看先后），
        照老句子的样子说；不进 bare（M2 以前也不在）。"""
        p, lay, found, said = self.run_page("tall_before_branches")
        b, = found
        self.same(b, lay, ids=["s2-0"], groups=["g2"], host="g2", rows=[["g3"], ["g4"], ["g5"]], refs=["g3", "g4", "g5"],
                  facing=["g1"], facing_ref="g1", standalone=True)
        self.assertEqual(said["g2"], self.after("tall_before_branches", "g2", "竖着画在 3 行左侧：g3 / g4 / g5（整段）；左边对着 g1"))

    # ---- 带队照独立审查（Gemini）补的 ----

    def test_two_old_brackets_touching(self):
        """上下挨着的两道老括号各说各的，不接成一道；标题 g4 只对着下面那道：接在 g7 后面，g6 的句子和 T 一样。"""
        p, lay, found, said = self.run_page("old_stacked")
        up, low = found
        self.same(up, lay, ids=["s6-0"], groups=["g6"], host="g6", rows=[["g1"], ["g2"]], refs=["g1", "g2"],
                  standalone=True, old=True)
        self.same(low, lay, ids=["s7-0"], groups=["g7"], host="g7", rows=[["g3"], ["g5"]], refs=["g3", "g5"],
                  facing=["g4"], facing_ref="g4", standalone=True, old=True)
        self.assertEqual(said["g6"], FROZEN["old_stacked"]["describe"]["g6"])
        self.assertEqual(said["g7"], "竖着画在 2 行左侧：g3 / g5；左边对着 g4")

    def test_lines_overlapping_a_little(self):
        """上两支上下叠 4 个单位（真笔迹常见）：不当成并排的两栏，三支都括住（上下重叠过半才算并排，和 structure 认同一行一样）。"""
        p, lay, found, said = self.run_page("overlapping_lines")
        b, = found
        self.same(b, lay, ids=["s2-0"], groups=["g2"], host="g2", rows=[["g3"], ["g4"], ["g5"]], refs=["g3", "g4", "g5"],
                  facing=["g1"], facing_ref="g1", standalone=True)
        self.assertEqual(said["g2"], self.after("overlapping_lines", "g2", "竖着画在 3 行左侧：g3 / g4 / g5（整段）；左边对着 g1"))

    def test_tall_title_still_faced(self):
        """偏大号的标题（每笔都高过 1.6 个字高）：量行时这一块照留，还是对着的那一行。"""
        p, lay, found, said = self.run_page("tall_title")
        b, = found
        self.same(b, lay, ids=["s2-0"], groups=["g2"], host="g2", rows=[["g3"], ["g4"], ["g5"]], refs=["g3", "g4", "g5"],
                  facing=["g1"], facing_ref="g1", standalone=True)
        self.assertEqual(said["g2"], self.after("tall_title", "g2", "竖着画在 3 行左侧：g3 / g4 / g5（整段）；左边对着 g1"))

    def test_back_to_back(self):
        """背靠背的「}」（g6）和「{」（g2）：g4、g5 在「{」的背面，还是「}」括住的（只有开口朝这一边的括号才把行分走）。
        「{」括住的第二行是版面上同一行的两块，用 + 连（g3+g6）。"""
        p, lay, found, said = self.run_page("back_to_back")
        close, open_ = found
        self.same(close, lay, ids=["s6-0"], groups=["g6"], host="g6", opens="左",
                  rows=[["g1"], ["g2"], ["g3"], ["g4"], ["g5"]], refs=["g1", "g2", "g3", "g4", "g5"],
                  facing=["g6"], facing_ref="g6", nested=True)
        self.same(open_, lay, ids=["s2-0"], groups=["g2"], host="g2", rows=[["g2"], ["g3", "g6"]], refs=["g2", "g3+g6"],
                  facing=["g4"], facing_ref="g4", nested=True)
        self.assertEqual(said["g6"], self.after("back_to_back", "g6",
                                                "g6 里有一道括号，左边括住 5 行：g1 / g2 / g3 / g4 / g5；右边对着 g6"))
        self.assertEqual(said["g2"], self.after("back_to_back", "g2", "g2 里有一道括号，右边括住 2 行：g2 / g3+g6；左边对着 g4"))

    def test_nested_branches_indented(self):
        """里层的 B1、B3 往左缩进到里层括号的钩里：还是里层的分支，外层只列 A、B、C。"""
        p, lay, found, said = self.run_page("nested_indented")
        outer, inner = found
        self.same(outer, lay, ids=["s2-0"], groups=["g2"], host="g2", rows=[["g2"], ["g3"], ["g8"]], refs=["g2", "g3", "g8"],
                  facing=["g1"], facing_ref="g1")
        self.same(inner, lay, ids=["s7-0"], groups=["g7"], host="g7", rows=[["g4"], ["g5"], ["g6"]], refs=["g4", "g5", "g6"],
                  facing=["g3"], facing_ref="g3", standalone=True, nested=True, old=True)
        self.assertEqual(said["g2"], self.after("nested_indented", "g2", "g2 里有一道括号，右边括住 3 行：g2 / g3 / g8；左边对着 g1"))

    def test_old_bracket_not_facing_its_own_line(self):
        """老括号第一支的开头一笔写在括号上：老句子已经把 g1 整行算成括住的，「对着」不再挑它，整页句子和 T 一样。"""
        p, lay, found, said = self.run_page("old_touching_branch")
        b, = found
        self.same(b, lay, ids=["s4-0"], groups=["g4"], host="g4", rows=[["g1"], ["g2"], ["g3"]], refs=["g1", "g2", "g3"],
                  standalone=True, old=True)
        self.assertEqual(said, FROZEN["old_touching_branch"]["describe"])

    def test_sorted_top_to_bottom(self):
        """老括号 g4 在下面、新认的 g1 在上面：按上沿从上到下排，不按哪种先认。"""
        p, lay, found, said = self.run_page("old_below_tree")
        up, low = found
        self.same(up, lay, ids=["s1-0"], groups=["g1"], host="g1", rows=[["g1:1"], ["g1:2"]], refs=["g1:1", "g1:2"])
        self.same(low, lay, ids=["s4-0"], groups=["g4"], host="g4", rows=[["g2"], ["g3"]], refs=["g2", "g3"],
                  standalone=True, old=True)
        self.assertEqual(said["g1"], self.after("old_below_tree", "g1", "g1 里有一道括号，右边括住 2 行：g1:1 / g1:2"))
        self.assertEqual(said["g4"], FROZEN["old_below_tree"]["describe"]["g4"])

    def test_halves_lower_drawn_first(self):
        """两半笔先画下半（g4）、后画上半（g5）：笔号、组号从上到下列，句子挂在先写的 g4。"""
        p, lay, found, said = self.run_page("halves_lower_first")
        b, = found
        self.same(b, lay, ids=["s5-0", "s4-0"], groups=["g5", "g4"], host="g4", rows=[["g1"], ["g2"], ["g3"]],
                  refs=["g1", "g2", "g3"], standalone=True, chain=True)
        self.assertEqual(said["g4"], self.after("halves_lower_first", "g4",
                                                "g5、g4 里的 2 笔接成一道括号，右边括住 3 行：g1 / g2 / g3"))
        self.assertNotIn("g5", said)

    def test_facing_follows_the_tip(self):
        """尖在上面三成半：对着的是离尖近的 g2，不是离括号中线近的 g3（规格第 7 条）。"""
        p, lay, found, said = self.run_page("tip_high")
        b, = found
        self.same(b, lay, ids=["s1-0"], groups=["g1"], host="g1", rows=[["g4"], ["g5"], ["g6"], ["g7"]],
                  refs=["g4", "g5", "g6", "g7"], facing=["g2"], facing_ref="g2", standalone=True)
        self.assertEqual(said["g1"], self.after("tip_high", "g1", "竖着画在 4 行左侧：g4 / g5 / g6 / g7（整段）；左边对着 g2"))

    def test_short_lower_piece_joins(self):
        """上一笔 1.8 个字高、下一笔只有 1.2 个字高、端点错开 0.23 个字高：接成一道竖线（第 2 条：每笔至少 1 个字高、
        端点差不到 0.5 个字高、有一笔自己够 1.6）。单看上一笔只够得着一行。"""
        p, lay, found, said = self.run_page("short_lower_piece")
        b, = found
        self.same(b, lay, ids=["s5-0", "s6-0"], groups=["g5", "g6"], host="g5", shape="竖线", opens="左",
                  rows=[["g1"], ["g2"]], refs=["g1", "g2"], standalone=True, chain=True)
        self.assertEqual(said["g5"], self.after("short_lower_piece", "g5", "g5、g6 里的 2 笔接成一道竖线，左边挨着 2 行：g1 / g2"))

    # ---- 带队照第二路独立审查（Claude）补的 ----

    def test_stacked_trees_not_joined(self):
        """上下两棵树、正常行距：上一道的下钩和下一道的上钩只隔 12，两道各自就是开口朝右的弯括号，不接成一道。"""
        p, lay, found, said = self.run_page("stacked_trees")
        up, low = found
        self.same(up, lay, ids=["s2-0"], groups=["g2"], host="g2", rows=[["g2"], ["g3"], ["g4"]], refs=["g2", "g3", "g4"],
                  facing=["g1"], facing_ref="g1")
        self.same(low, lay, ids=["s6-0"], groups=["g6"], host="g6", rows=[["g6"], ["g7"], ["g8"]], refs=["g6", "g7", "g8"],
                  facing=["g5"], facing_ref="g5")
        self.assertEqual(said["g2"], self.after("stacked_trees", "g2", "g2 里有一道括号，右边括住 3 行：g2 / g3 / g4；左边对着 g1"))
        self.assertEqual(said["g6"], self.after("stacked_trees", "g6", "g6 里有一道括号，右边括住 3 行：g6 / g7 / g8；左边对着 g5"))

    def test_square_bracket_two_strokes_joins(self):
        """两笔画的高「[」：两笔各自都像开口朝右的括号，但碰在一起的是竖、不是钩（上一笔的下端、下一笔的上端都在竖线上），
        照接成一道（上下两棵树那一条只在上一道的下钩挨着下一道的上钩时才不接）。"""
        p, lay, found, said = self.run_page("square_two_strokes")
        b, = found
        self.same(b, lay, ids=["s1-0", "s2-0"], groups=["g1", "g2"], host="g1", rows=[["g3"], ["g4"], ["g5"], ["g6"]],
                  refs=["g3", "g4", "g5", "g6"], standalone=True, chain=True)
        self.assertEqual(said["g1"], self.after("square_two_strokes", "g1",
                                                "g1、g2 里的 2 笔接成一道括号，右边括住 4 行：g3 / g4 / g5 / g6"))
        self.assertNotIn("g2", said)

    def test_square_bracket_with_flick_joins(self):
        """分两笔的「[」上一笔收笔时往右带了一下：碰在一起的只有上一笔那头是钩，照接（两头都是钩才不接）。"""
        p, lay, found, said = self.run_page("square_flick")
        b, = found
        self.same(b, lay, ids=["s1-0", "s2-0"], groups=["g1", "g2"], host="g1", rows=[["g3"], ["g4"], ["g5"], ["g6"]],
                  refs=["g3", "g4", "g5", "g6"], standalone=True, chain=True)
        self.assertEqual(said["g1"], self.after("square_flick", "g1",
                                                "g1、g2 里的 2 笔接成一道括号，右边括住 4 行：g3 / g4 / g5 / g6"))

    def test_title_and_first_branch_two_lines(self):
        """「标题 { 第一支」一组、括两行：两行里一行两边都有字，照认（两行的要两行都是才算穿过去）。"""
        p, lay, found, said = self.run_page("title_first_branch_two")
        b, = found
        self.same(b, lay, ids=["s1-3"], groups=["g1"], host="g1", rows=[["g1"], ["g2"]], refs=["g1 右边那段", "g2"],
                  facing=["g1"], facing_ref="g1 左边那段", straddle=["g1"])
        self.assertEqual(said["g1"], self.after("title_first_branch_two", "g1",
                                                "g1 里有一道括号，右边括住 2 行：g1 右边那段 / g2；左边对着 g1 左边那段"))

    def test_old_not_joined_to_a_stroke_above(self):
        """后画的高「{」（M2 以前说得出）上端正好接着上面一组里一笔竖的下端：老括号自己就是一道，不和那一笔接、
        不挂到那一组；对着的行没有（标题和第一支同高，在括号上面），整页句子和 T 一样。"""
        p, lay, found, said = self.run_page("old_below_stroke")
        b, = found
        self.same(b, lay, ids=["s5-0"], groups=["g5"], host="g5", rows=[["g2"], ["g3"]], refs=["g2", "g3"],
                  standalone=True, old=True)
        self.assertEqual(said, FROZEN["old_below_stroke"]["describe"])

    def test_old_on_blue_note_is_not_old(self):
        """老括号挂句子的组带 note_on（写在蓝字批注上）：describe 不说它，brackets 里 old 也记成假（第 ④ 关「沿用老句子」不多数）。"""
        p = PAGES["old_alone"]()
        p.groups[3]["note_on"] = "某条蓝字批注"
        b, = relations.brackets(p.groups, p.strokes)
        self.assertEqual((b["host"], b["old"]), ("g4", False))
        self.assertNotIn("g4", relations.describe(p.groups, p.strokes))
        p.groups[3].pop("note_on")
        self.assertIs(relations.brackets(p.groups, p.strokes)[0]["old"], True)

    def test_page_without_writing(self):
        """这一页没有字（只有一道竖线）：返回 []。"""
        p = Paper()
        p.add([vline(100, 95, 205)])
        self.assertEqual(relations.page_layout(p.groups, p.strokes)["lines"], [])
        self.assertEqual(relations.brackets(p.groups, p.strokes), [])


class RejectTest(BracketCase):
    """第 2、5 条：不该认的，每种一条：brackets 里没有它，describe 的句子整页和 T 一样，stats 里记了规格里的原因词。
    只断言那个原因记了（≥ 1 处），不断言个数、不断言别的原因没记。"""

    def rejected(self, name):
        p, lay, found, said = self.run_page(name)
        self.assertEqual(found, [])
        self.assertEqual(said, FROZEN[name]["describe"])
        stats = {}
        self.assertEqual(relations.brackets(p.groups, p.strokes, stats), [])
        return stats

    def test_big_writing(self):
        """一行大号的字：每笔都高过 2 个字高、又窄（够得上括号的笔），但组里别的笔一样高（规格第 3 条）。
        字高取「那一带」的（上面三行小字），所以这几笔才进得了候选。"""
        self.assertGreaterEqual(self.rejected("big_writing").get("不比同组的字高", 0), 1)

    def test_big_four(self):
        """写得大的「4」：那一竖高过 2 个字高，被同组的那一笔（斜撇带横）横穿（规格第 1 条）。"""
        self.assertGreaterEqual(self.rejected("big_four").get("被同组的笔横穿", 0), 1)

    def test_abs_bars(self):
        """公式里的 |x|：两道「|」故意写得比组里的字高出 1.6 倍以上（过了第 1–3 条），只括着公式这一行（第 5 条「不够两行」）。
        写成正常大小（不到 1.6 个字高）的 |x| 在第 2、3 条就不算，规格没有那种情形的原因词。"""
        self.assertGreaterEqual(self.rejected("abs").get("不够两行", 0), 1)

    def test_beta_one(self):
        """「β=1」：「1」故意写得高过 1.6 个字高，但 β 的竖（带下伸）一样高，不比同组的字高出 1.6 倍（第 3 条）。
        β 的竖自己也一样（「1」和它差不多高）。正常大小的「1」不到 1.6 个字高，规格没有那种情形的原因词。"""
        self.assertGreaterEqual(self.rejected("beta").get("不比同组的字高", 0), 1)

    def test_l_over_1(self):
        """上下挨着的「l」「1」：横向对齐、上下只隔 0.3 个字高，合起来高过 2.7 个字高，但没有一笔自己高过 1.6 个字高，
        接不成一道（第 2 条）。规格没给这一条的原因词：只断言没认、句子和 T 一样。"""
        self.rejected("l_over_1")

    def test_l_over_1_inside_words(self):
        """（带队补的）同上，「l」「1」都在字中间、两行在它俩两边都有字：上一条那页每边只有一行，不看第 2 条也会因为
        「不够两行」认不上。（后来加了「每行两边都有字」，这一页也被那一条挡；只靠第 2 条挡的是下面 l_at_line_ends 那页。）"""
        self.rejected("l_over_1_in_words")

    def test_strike_through_lines(self):
        """（带队补的）从三行字中间竖着划下去的一道（删字的竖杠）：每一行在它两边都有同一块的字，不算括住。"""
        self.assertGreaterEqual(self.rejected("strike_through").get("每行两边都有字", 0), 1)

    def test_l_and_1_at_line_ends(self):
        """（带队补的）「l」「1」在两行末尾、上下挨着，两行都只在它们左边有字：只靠第 2 条「接起来的至少一笔自己够高」挡掉，
        原因词「没有一笔够高」（接起来合起来够高够窄）。"""
        self.assertGreaterEqual(self.rejected("l_at_line_ends").get("没有一笔够高", 0), 1)

    def test_strike_with_short_last_line(self):
        """（带队补的，Claude 审查第 3 条）删字的竖杠，第三行短、在竖杠左边就写完了：三行里两行两边都有字（过半），不算括住。"""
        self.assertGreaterEqual(self.rejected("strike_short_last_line").get("每行两边都有字", 0), 1)

    def test_one_and_a_half_times_the_text(self):
        """（带队补的）组里的字每笔高 33，开头一竖高 49（1.5 倍，不到 1.6 倍）：不比同组的字高（第 3 条）。"""
        self.assertGreaterEqual(self.rejected("big_line_beside").get("不比同组的字高", 0), 1)


if __name__ == "__main__":
    unittest.main()
