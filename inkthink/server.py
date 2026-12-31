"""InkThink 中转服务：平板草稿纸 ↔ 电脑上正在进行的 Claude Code 对话。

平板浏览器打开草稿纸页面写写画画，点「AI」；Claude Code 里的 inkpad 插件
从本服务取到这次投递，作为一条消息送进对应的对话。Claude 用插件提供的工具把批注写回
草稿纸、往平板推一页图，或者取当前页面的快照。本服务不调用任何模型 API。

    python server.py            # 启动（inkpad 插件找不到服务时也会自己启动它）
    python server.py --open     # 启动后在电脑浏览器里打开二维码页
"""
from __future__ import annotations

import argparse
import atexit
import base64
import collections
import contextlib
import copy
import difflib
import dis
import faulthandler
import gzip
import hashlib
from html import escape as escape_html
from io import BytesIO
import ipaddress
import json
import linecache
import math
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unicodedata
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import islice
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from PIL import Image

import backup
import folders
from keep import Keeper, KeepError, next_name
import label_room
import label_strips
import layout
import pages
import paragraphs
import pdfsave
from prep_reco import PreparedRecognition
import preptime
import prompt
import server_en
import inksheet
import red_runs
import relations
import stitch
import sketchlay
import submission
import vocab
import recognize
import versions
import zotero

try:
    import pymupdf as fitz  # PyMuPDF：渲染 PDF / 图片 / SVG，提取原文
except ImportError:
    try:
        import fitz  # 1.24.3 以前的 PyMuPDF 只有这个旧名字
    except ImportError:
        fitz = None

try:
    import qrcode
    import qrcode.image.svg
except ImportError:
    qrcode = None

ROOT = Path(__file__).resolve().parent
# 平板页面的文件。INK_TEST_STATIC 只给浏览器测试用（tests/browser/offline_update.mjs 拷一份 static 到临时文件夹、改一个文件，
# 看离线副本换不换新版；2026-12-13 第四步第一批阶段 2a）；平时不设
STATIC = Path(os.environ["INK_TEST_STATIC"]).resolve() if os.environ.get("INK_TEST_STATIC") else ROOT / "static"

PAGE_W, MARGIN_W, SCRATCH_H = 1000, 380, 1414
TW = PAGE_W + MARGIN_W
RENDER_PX = 2000          # 书页、推送页渲染宽度（像素），对应页面坐标 0–1000
SESSION_ALIVE_S = 20      # 插件每 1.5 秒来取一次；这么久没来就当对话已关
TABLET_ALIVE_S = 30
ITEM_TYPES = {"read", "note", "question", "underline", "circle", "arrow", "write", "suggest",
              "tick", "cross", "strike", "insert", "wavy", "highlight", "brace", "number",  # 批改符号
              "label", "node", "link", "group",  # 概念图上的互动
              "sketch", "formula", "figure",  # 示意图、方框图；排好的公式；电脑上生成的图
              "result"}  # 采纳的修改改完了没有
VOTE_TYPES = {"suggest", "label", "node", "link", "group"}  # 要我采纳 / 不采纳的建议
SHAPE_NEEDS = {"line": ("pts",), "curve": ("pts",), "rect": ("x", "y", "w", "h"), "ellipse": ("cx", "cy", "rx", "ry"),
               "text": ("x", "y", "text"), "axes": ("x", "y", "w", "h")}  # sketch 里的形状和必填的参数


def clean_shapes(v):
    """sketch 的 shapes：只留认得的形状和参数，数字转成 float，最多 80 个。"""
    out = []
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
    for s in v if isinstance(v, list) else []:
        if not isinstance(s, dict) or s.get("type") not in SHAPE_NEEDS:
            continue
        c = {"type": s["type"]}
        for k in ("x", "y", "w", "h", "cx", "cy", "rx", "ry", "size"):
            if num(s.get(k)):
                c[k] = float(s[k])
        if isinstance(s.get("pts"), list):
            pts = [[float(p[0]), float(p[1])] for p in s["pts"] if isinstance(p, (list, tuple)) and len(p) >= 2 and num(p[0]) and num(p[1])]
            if len(pts) >= 2:
                c["pts"] = pts[:60]
        for k in ("text", "xlabel", "ylabel"):
            if isinstance(s.get(k), str) and s[k].strip():
                c[k] = s[k].strip()[:40]
        if s.get("arrow") in ("end", "start", "both"):
            c["arrow"] = s["arrow"]
        if s.get("dash") is True:
            c["dash"] = True
        if all(k in c for k in SHAPE_NEEDS[c["type"]]):
            out.append(c)
        if len(out) >= 80:
            break
    return out
EDITABLE_EXT = {".md", ".txt", ".tex", ".doc", ".docx", ".rtf", ".odt", ".ppt", ".pptx", ".odp"}  # 原文件是这些的书：Claude 能改
IMAGE_EXT = {".png", ".jpg", ".jpeg"}
LINE_ANCHOR = re.compile(r"g\d+:\d+")  # 一组里的第几行
SUB_ID_RE = re.compile(r"\d{8}-\d{6}-[0-9a-f]{4}")  # 一次投递的编号（App.save_submission、new_sub_dir 起的）
FIG_EXT = {".png", ".jpg", ".jpeg", ".svg"}  # figure 收的图
FIG_NAME = re.compile(r"^[0-9a-f]{16}\.png$")
# /static/ 后面只收普通的相对路径（字母、数字、_ . -，用 / 分段）。这个接口不需要访问码，所以先按字面检查、再碰文件系统：
# 像 //server/share/x 这样的网络路径一旦拿去 resolve，Windows 会去连那台机器，可能把登录凭据带过去
STATIC_REL = re.compile(r"^[A-Za-z0-9_.\-]+(/[A-Za-z0-9_.\-]+)*$")


def static_rel_ok(rel):
    return bool(STATIC_REL.match(rel)) and ".." not in rel.split("/")
RENDER_EXT = {".pdf", ".svg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".xps", ".epub"}
WORD_EXT = {".doc", ".docx", ".rtf", ".odt"}
SLIDE_EXT = {".ppt", ".pptx", ".odp"}
TEXT_EXT = {".md", ".txt"}
IMPORT_EXT = {".pdf"} | WORD_EXT | SLIDE_EXT | RENDER_EXT | IMAGE_EXT | TEXT_EXT
# 能导入哪几种，说给用户听的那一串（阶段 E：以前三处说法不一）。上传出错的提示、导入面板「这里没有能导入的文件」那一句（app.js）、
# 文件选择框收的扩展名（index.html 的 accept）都照 IMPORT_EXT 说成一样；tests/test_server.py 的 ImportKindsTest 守着
IMPORT_KINDS = "PDF、PPT、Word、EPUB、图片、Markdown 和纯文本"
SCAN_MAX_PAGES = 40
# 图里看不到的、还没交的红字（阶段 E）：收成小蓝点的短批注浮出来时写在小卡片上的红字，服务端画的图里只有那个点。整本检测（Claude 自己取的）
# 时在「这一页收起来的是」那一条后面写明；用户点「AI」时平板先把它收成卡片、连同红字交上去（app.js 的 dotToCard），所以那时不写。
# 快照（平板画的图）里长回答的卡片、小蓝点上的红字都看不到、也不附卡片的图：消息里如实说一句（snapshot_unsent）。
# 这两句本该和别的消息文字一起放在 prompt.py；这次那个文件另有人在改，先放在这里
SCAN_DOT_UNSENT = "（这个小蓝点浮出来时我在上面写了红字，还没交：图里只有这个点，看不到红字；我在平板上点「AI」时它会收成圈号，连同红字一起交给你）"
SNAP_CARDS = "{n} 张卡片"
SNAP_DOTS = "{n} 个小蓝点"
SNAP_JOIN = "、"
SNAP_SHOWN_CARDS = "圈号"
SNAP_SHOWN_DOTS = "小蓝点"
SNAP_SHOWN_JOIN = "和"
SNAPSHOT_UNSENT = ("这一页有 {what}上有我还没交的红字：快照的图里只有{shown}，看不到这些红字；"
                   "我在平板上点「AI」时会连同红字一起交给你。")
# 「页面：」那句说的是哪一页（App.page_label）
LABEL_ORIG = "，原文件第 {n} 页"
LABEL_HIDDEN = "，PPT 里的隐藏页"
LABEL_CITE = "；Zotero 文献：{who}《{title}》，条目 {item}"
LABEL_DOC = "《{title}》第 {no} 页（文档页{orig}{hid}{cite}，我在上面写写画画）"
LABEL_AFTER = "插在原文件第 {n} 页后"
LABEL_FRONT = "插在最前面"
LABEL_INSERTED = "《{title}》第 {no} 页（{where}的空白纸）"
LABEL_OTHER_IN = "另一个对话（「{label}」文件夹里的）"
LABEL_OTHER = "另一个对话"
LABEL_PUSHED_BY = "{who}推送到平板的「{title}」（我在上面写写画画）"
LABEL_PUSHED_YOU = "你推送到平板的「{title}」（我在上面写写画画）"
LABEL_BOARD_BLANK = "「{title}」第 {no} 页（插入的空白纸）"
LABEL_BLANK = "{title}第 {no} 页（空白草稿纸）"
# 消息里怎么称呼别的对话（App.who_name）、卡片下面接着回的一段（App.others_on）
WHO_TAG = " {ai} "
WHO_NO_LABEL = "别的{tag}对话"
WHO_LABEL = "「{label}」的{another}{tag}对话"
WHO_ANOTHER = "另一个"
WHO_THE = ""
CARD_MORE = "圈号 {n} 下面接着回的一段"
# 写回的一条不收时为什么（item_problem），短批注写长了收成卡片时放在哪（settle_items）
PROBLEM_NOT_ITEM = "不是一条批注（要写成 {type, …}）"  # 不经 format
PROBLEM_TYPE = "type「{t}」不认识"
PROBLEM_TEXT = "缺 text"
PROBLEM_LINK = "缺 from 或 to（连线的两头）"
PROBLEM_GROUP = "缺 anchors（归成一类的那几组）"
PROBLEM_RESULT = "缺 anchor（s 编号）或 ok（true / false）"
PROBLEM_FORMULA = "缺 tex（LaTeX）"
PROBLEM_SKETCH = "nodes（或旧写法的 shapes）里没有能画的"
PROBLEM_FIGURE = "缺 path（图的文件路径）"
PROBLEM_OTHER = "缺必填的内容"
WHERE_ANCHOR = " {a} "
WHERE_BOX = " box 指的那块"
WHERE_LAST = "这一轮最后一句还没答的红笔问题"
LIST_SEP = "、"  # 几个组号、页号连起来
# 导入时原地更新：这次改了什么（App.change_headline；和 change_summary 的 headline 同样的话，那边给平板的 text 也用它的拼法）
HEAD_CHANGED = "第 {pages} 页有改动"
HEAD_ADDED = "新增第 {pages} 页"
HEAD_REMOVED = "删掉了旧版第 {pages} 页"
HEAD_REMOVED_INK = "（上面的手写另存了）"
HEAD_JOIN = "；"
HEAD_SAME = "内容没有变化"
HEAD_RENAMED = "从《{old}》换成了《{new}》：{what}"
CONFIRM_ASK = "这里写的是？"  # 确认卡片上 AI 没写问题时的问话（平板上照中文显示；回给英文的 AI 时换成英文）
# 确认卡片的框（box）出了纸（2026-12-15，用户定「出一半裁、全出不发」）：bridge_confirm 回给 AI 的 note、一处都发不了时的 400。
# k 是 AI 给的第几处（从 1 数）；frame 说 box 是按哪张图、多宽多高、什么单位算的（AI 常把页面坐标当成截图的像素）
CONFIRM_BOX_OUT = "第 {k} 处的 box 整个在纸外"
CONFIRM_BOX_BAD = "第 {k} 处的 box 不是 4 个有限的数"
CONFIRM_BOX_FLAT = "第 {k} 处的 box 宽或高是 0"
CONFIRM_WHY_SEP = "；"
CONFIRM_FRAME_IMAGE = "box 是按投递 {sub} 的消息里那张图（{name}）的像素算的：宽 {w}、高 {h}，左上角是 0,0"
CONFIRM_FRAME_PICTURE = "box 是按投递 {sub} 的消息里那张图的像素算的，左上角是 0,0"
CONFIRM_FRAME_PAGE = "box 是按页面坐标算的（没给 submission 时就是平板当前那一页）：这张纸 x 从 {x0} 到 {x1}、y 从 {y0} 到 {y1}"
CONFIRM_NONE = "{why}。{frame}，要重给 box 就照这个范围。"  # 前面接客户端的「没问成，确认卡片没有发出去：」和下一步，不重复说
CONFIRM_SKIPPED = "这几处没放上卡片：{why}。{frame}。这几处还要问的话，改用笔迹编号 anchor，或者照这个范围重给 box，再问一次。"
CONFIRM_RENUMBER = "回答里的编号按卡片上剩下的几处重排：{pairs}。"
CONFIRM_PAIR = "回答第 {n} 条是你问的第 {k} 处"
CONFIRM_PAIR_SEP = "，"
CONFIRM_CLIPPED = "第 {k} 处的 box 有一部分在纸外，卡片上只截了纸内那块。"
CONFIRM_BOX_UNUSED = "第 {k} 处同时给了 anchor 和 box：用的是 anchor（{a}），box 没用上。"
CONFIRM_NOTE_SEP = ""  # note 里几句连起来（英文是空格）
# 确认卡片挂着的时候文档换了版、新版里没有那一页（2026-12-20 C19）：卡片撤下，不往任何页上写。
# GONE 回给还在等的 ink_confirm（bridge_confirm_wait）；GONE_LATE 是那边已经不等了时送进对话的一条新消息
CONFIRM_GONE = ("你问的字迹（{where}）所在的文档后来更新成了新版，新版里没有那一页了：确认卡片已经撤下，用户没有回答，"
                "那一页上的批注也写不上了。这几处按你的理解来，在回复里说明是推测的。")
CONFIRM_GONE_LATE = ("【草稿纸·确认】你之前在草稿纸上问我拿不准的字迹（{where}）：那一页所在的文档后来更新成了新版，新版里没有那一页了，"
                     "确认卡片已经撤下，我没有回答，那一页上的批注也写不上了。")


# -- 给 AI 的话的英文版（2026-12-13）：server.py 里在 prompt.build_* 之外拼给 AI 的固定的话，挪成有名字的常量（中文一字不动），
# 英文在 server_en.EN（键是常量名，占位符一样；tests/test_en_server.py 守着）。只翻给 AI 的：经 /bridge/* 回给插件、Codex、桥的字，
# 和拼进交给 AI 的消息里的片段。平板上显示的字（/api/*、卡片上的问话和选项、提示条）照旧发中文，由平板的 i18n.js 按平板的语言换。

def say(name, lang="zh"):
    """按名字取一句给 AI 的话：lang 是 "en" 时取 server_en.EN[name]（没有就退回中文，不报错）；别的都是本文件里那个常量的原值。"""
    zh = globals()[name]
    return server_en.EN.get(name, zh) if lang == "en" else zh


def undo_warning(warning, lang="zh"):
    """撤回的说明（undo_book 的 warning，「；」连着几句）拼进给 AI 的撤回消息时：英文按「；」拆开，逐句照 server_en.UNDO_WARNINGS 换，
    用 "; " 接；对不上的那一句照中文（2026-12-14 F2）。中文、没有说明时原样。"""
    if lang != "en" or not isinstance(warning, str) or not warning:
        return warning
    return "; ".join(bridge_error(w, "en", server_en.UNDO_WARNINGS) for w in warning.split("；"))


def ai_name(name, lang="zh"):
    """自带的本子名（草稿本、推送本子没改过名时的「推送」「推送 · 文件夹名」、以前那本「Claude 推送」）给英文的 AI 说成英文，
    和平板英文界面（i18n.js 的 BUILT_IN、「Pushed · 」）一样；别的名字（用户起的、文件名）原样。中文时原样。"""
    if lang != "en" or not isinstance(name, str):
        return name
    if name in server_en.NAMES:
        return server_en.NAMES[name]
    if name.startswith(server_en.PUSH_PREFIX_ZH):
        return server_en.PUSH_PREFIX + name[len(server_en.PUSH_PREFIX_ZH):]
    return name


def name_from_ai(name):
    """ai_name 反过来：英文的 AI 照消息里写的英文名（Scratchpad、Pushed · 文件夹名）找本子时换回中文名；不是这几个返回 None。"""
    back = {v: k for k, v in server_en.NAMES.items()}
    if name in back:
        return back[name]
    if name.startswith(server_en.PUSH_PREFIX) and len(name) > len(server_en.PUSH_PREFIX):
        return server_en.PUSH_PREFIX_ZH + name[len(server_en.PUSH_PREFIX):]
    return None


def _en_piece(text):
    """报错里截出来的一段（本子的说法、书名、列表……）换成英文：认得的说法查 server_en.PHRASES，《书名》写成 "书名"，
    自带的本子名按 ai_name；别的（路径、文件名、系统的报错）原样。"""
    if text in server_en.PHRASES:
        return server_en.PHRASES[text]
    m = re.fullmatch(r"《(.*)》", text, re.S)
    if m:
        return f"\"{ai_name(m[1], 'en')}\""
    return ai_name(text, "en")


def bridge_error(msg, lang="zh", table=None):
    """经 /bridge/* 回给 AI 的报错换成英文（lang 是 "en" 时）：按 server_en.ERRORS 的中文句式整句对上，截出来的几段经 _en_piece
    换（名字以 list 开头的那段按「、」拆开逐个换，用 ", " 接）；对不上的照中文。中文时原样。table：换一张同样写法的表（undo_warning 用）。"""
    if lang != "en" or not isinstance(msg, str):
        return msg
    for pat, en in server_en.ERRORS if table is None else table:
        m = re.fullmatch(pat, msg, re.S)
        if m:
            parts = {k: (", ".join(_en_piece(x) for x in v.split("、")) if k.startswith("list") else _en_piece(v))
                     for k, v in m.groupdict(default="").items()}
            return en.format(**parts)
    return msg


# -- 出错时回给 AI 的话（2026-12-15，修工具回话那批）。服务和三家客户端的约定：/bridge/*（BRIDGE_HUMAN 以外）回的 error 是给 AI 看的
#    整句，不带异常、库、系统报错的原文（原文和 traceback 只进日志，也就是服务的标准输出）；服务说不准这次请求做到了哪一步时
#    （没料到的异常，或动了状态以后才出的错，见 App.mark_changed）带 unsure。没有 unsure 的报错，客户端会对 AI 说这次什么都没做。
CJK = re.compile(r"[一-鿿]")
RAISE_OP = dis.opmap["RAISE_VARARGS"]
SERVER_UNEXPECTED = "草稿纸服务处理这次请求时出了没料到的错，原因记在服务的日志里（编号 {ref}）。"
SNAPSHOT_UNEXPECTED = "平板交回了这一页，但服务处理它时出了没料到的错，原因记在服务的日志里（编号 {ref}）。"
# 推页、导入时文件不在（只给 AI 的那句，带下一步；平板上导入时 import_document 那句「找不到文件：…」照旧，i18n.js 认它）
FILE_MISSING = "找不到文件：{path}。path 要写这台电脑上那个文件的完整路径；确认文件还在、路径写对了再试。"


def said(e):
    """e 是不是服务自己写的报错：是就返回那句话（经 /bridge/* 照原话交给 AI，见 Handler.fail），不是返回 None。

    两样都对上才算：话里有中文（服务自己写的报错都是中文）；是本目录里的代码用 raise 语句抛的（traceback 最里面那一层在本目录的
    文件里，停在 raise 上）。float()、int()、json、字典取键、库里抛的都不算——它们回显的输入里有中文也不算（float('四十五')、
    KeyError('草稿本')）。KeyError 取它的参数（str(e) 是加了引号的 repr）。"""
    text = e.args[0] if isinstance(e, KeyError) and e.args and isinstance(e.args[0], str) else str(e)
    tb = e.__traceback__
    if not CJK.search(text) or tb is None:
        return None
    while tb.tb_next is not None:
        tb = tb.tb_next
    code = tb.tb_frame.f_code
    try:
        if Path(code.co_filename).resolve().parent != ROOT:
            return None
    except (OSError, ValueError):
        return None
    if 0 <= tb.tb_lasti < len(code.co_code) and code.co_code[tb.tb_lasti] == RAISE_OP:
        return text
    return text if linecache.getline(code.co_filename, tb.tb_lineno).lstrip().startswith("raise") else None


def error_ref(e, where, trace=True):
    """没料到的错记进日志（服务的标准输出）：一行「[出错 编号] where：异常的类型」，trace 时接着打 traceback。返回编号：
    回给 AI 的话里带上它，对得上日志里的那一段。"""
    ref = uuid.uuid4().hex[:6]
    print(f"[出错 {ref}] {where}：{type(e).__name__}", flush=True)
    if trace:
        traceback.print_exception(type(e), e, e.__traceback__)
    return ref


def wait_arg(v, default):
    """AI 给的 wait（等多少秒）：没给（None）用 default；数或写成字符串的数都认。别的抛手写的 ValueError（不让 float() 的原话出去）。"""
    if v is None:
        return default
    try:
        w = float(v) if not isinstance(v, bool) else math.nan
    except (TypeError, ValueError, OverflowError):
        w = math.nan
    if not math.isfinite(w):
        raise ValueError("wait 要是一个数（等多少秒）")
    return w


def whole_number(v):
    """整数（写成字符串的、2.0 这样的也认）；不是返回 None。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str) and re.fullmatch(r"\s*-?\d+\s*", v):
        return int(v)
    return None


def box_numbers(v):
    """AI 给的 box：4 个有限的数（写成字符串的数也认，true/false 不算）。不是返回 None。"""
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        return None
    out = []
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (int, float, str)):
            return None
        try:
            f = float(x)
        except (ValueError, OverflowError):
            return None
        if not math.isfinite(f):
            return None
        out.append(f)
    return out


def snapshot_unsent(cards, dots, lang="zh"):
    """快照消息里的一句：这一页有几张卡片、几个小蓝点上有还没交的红字，快照的图里看不到。都没有返回 None。lang：收消息的对话的语言。"""
    what = say("SNAP_JOIN", lang).join(x for x in (say("SNAP_CARDS", lang).format(n=cards) if cards else "",
                                                   say("SNAP_DOTS", lang).format(n=dots) if dots else "") if x)
    if not what:
        return None
    shown = say("SNAP_SHOWN_JOIN", lang).join(x for x in (say("SNAP_SHOWN_CARDS", lang) if cards else "",
                                                          say("SNAP_SHOWN_DOTS", lang) if dots else "") if x)
    return say("SNAPSHOT_UNSENT", lang).format(what=what, shown=shown)
# 平板浏览电脑文件夹时不进去的文件夹（另外跳过 . 和 $ 开头的）
BROWSE_SKIP = {"node_modules", "__pycache__", "venv", "env", "site-packages", "system volume information"}       # 整本检测一次最多交几页
CONFIRM_WAIT_S = 25       # 等用户回答确认卡片时，一次长轮询最多挂这么久
ASK_WAIT_S = 25           # 等用户回答问话卡片时，一次长轮询最多挂这么久（插件连着问几次，共约一分半）
ASK_KEEP_S = 3600         # 答过的问话卡片在内存里再留这么久（等着的那一方来取答案），之后清掉；平板上答过就不显示
ASK_IMG_MAX = 4 * 1024 * 1024  # 手写回答的图最大多少字节
# 改电脑上的文件（2026-11-14，阶段 C；《产品定义》第 4 节）：动手前在平板上问覆盖还是另存，留底，平板上能撤回
EDIT_CHOICES = {"覆盖": "overwrite", "另存": "saveas"}  # 问话卡片上的两个选项 → ink_edit 的 mode
NOTE_OVERWRITE, NOTE_SAVEAS, NOTE_SAVEPDF, NOTE_ASIDE = "覆盖前", "另存前", "存回 PDF 前", "撤回前"  # 留底时记下的说明
EDITS_KEEP = 300          # data/edits.json 里最多记多少次修改（旧的丢掉；留底本身由 keep.py 管）

# 用本机 Office 把 Word / PowerPoint 转成 PDF（路径经环境变量传入，避免引号问题）。
# PowerPoint 只有一个实例：用户本来开着就不退出它。
PS_WORD = (
    "$ErrorActionPreference='Stop'; $w = New-Object -ComObject Word.Application; $w.Visible = $false; "
    "$w.DisplayAlerts = 0; try { $d = $w.Documents.Open($env:INK_IN, $false, $true); "
    "$d.ExportAsFixedFormat($env:INK_OUT, 17); $d.Close(0) } finally { $w.Quit() }"
)
# PPT 另存 PDF 默认跳过隐藏页：先记下哪几页隐藏（输出 HIDDEN:10,18），在副本里取消隐藏再另存
PS_SLIDES = (
    "$ErrorActionPreference='Stop'; $running = [bool](Get-Process POWERPNT -ErrorAction SilentlyContinue); "
    "$p = New-Object -ComObject PowerPoint.Application; try { $pr = $p.Presentations.Open($env:INK_IN, -1, 0, 0); "
    "$h = @(); foreach ($s in $pr.Slides) { if ($s.SlideShowTransition.Hidden) { $h += $s.SlideIndex; $s.SlideShowTransition.Hidden = 0 } }; "
    "Write-Output ('HIDDEN:' + ($h -join ',')); "
    "$pr.SaveAs($env:INK_OUT, 32); $pr.Close() } finally { if (-not $running) { $p.Quit() } }"
)
CONVERTER = 2  # 转换方式的版本：2 起 PPT 的隐藏页也转进来


def office_pids():
    """当前在运行的 Word / PowerPoint 进程号。"""
    if sys.platform != "win32":
        return set()
    r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace")
    pids = set()
    for line in r.stdout.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[0].upper() in ("WINWORD.EXE", "POWERPNT.EXE") and parts[1].isdigit():
            pids.add(int(parts[1]))
    return pids


def find_soffice():
    for c in (shutil.which("soffice"), r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe", "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        if c and Path(c).is_file() and "codex-tools" not in c:
            return c
    return None


def pptx_hidden(path):
    """.pptx 里哪几页是隐藏页（从 1 起），直接读文件里的 XML，不用打开 PowerPoint。读不了返回 []。"""
    import re
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            pres = z.read("ppt/presentation.xml").decode("utf-8", "replace")
            rels = z.read("ppt/_rels/presentation.xml.rels").decode("utf-8", "replace")
            target = {}
            for rel in re.findall(r"<Relationship\b[^>]*>", rels):
                rid, tgt = re.search(r'Id="([^"]+)"', rel), re.search(r'Target="([^"]+)"', rel)
                if rid and tgt:
                    target[rid.group(1)] = tgt.group(1)
            hidden = []
            for k, rid in enumerate(re.findall(r'<p:sldId\b[^>]*r:id="([^"]+)"', pres), 1):
                name = "ppt/" + target.get(rid, "").replace("../", "").lstrip("/").removeprefix("ppt/")
                head = z.read(name)[:2000].decode("utf-8", "replace")
                if re.search(r'<p:sld\b[^>]*\bshow="(0|false)"', head):
                    hidden.append(k)
            return hidden
    except (OSError, KeyError, zipfile.BadZipFile):
        return []


def convert_to_pdf(src, out, owners=(), legacy=False):
    """把文档、幻灯片、图片、EPUB 等转成 PDF，写到 out。返回 PPT 里隐藏页的页号（从 0 起；其他文件为 []）。
    owners、legacy：PDF 里这些本子「存回 PDF」写进去的批注去掉（见 pdfsave.mine），别处写的留着。"""
    src, out = Path(src), Path(out)
    ext = src.suffix.lower()
    if ext == ".pdf":
        shutil.copyfile(src, out)
        if fitz is not None and (owners or legacy):  # 自己存回写进去的批注不当书页内容：平板上本来就画着
            try:
                with pages.FITZ_LOCK:
                    pdfsave.strip_own_file(out, set(owners), legacy)
            except (RuntimeError, ValueError):  # 打不开的 PDF：照原样导入，和以前一样
                pass
        return []
    if ext in RENDER_EXT or ext in IMAGE_EXT:
        if fitz is None:
            raise ValueError("没有安装 PyMuPDF")
        with pages.FITZ_LOCK:
            doc = fitz.open(str(src))
            out.write_bytes(doc.convert_to_pdf())
            doc.close()
        return []
    if ext in TEXT_EXT:
        with pages.FITZ_LOCK:
            text_to_pdf(src, out)
        return []
    if ext not in WORD_EXT | SLIDE_EXT:
        raise ValueError(f"不支持的文件类型：{ext}（仅支持 {IMPORT_KINDS}）")
    # 只转换副本：原文件可能正开在用户的 Word / PowerPoint 里，按原路径打开再关闭会连带关掉用户那份
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / f"inkthink-import{ext}"
        shutil.copyfile(src, copy)
        return _office_to_pdf(copy, out, ext)


def text_to_pdf(src, out):
    """Markdown / 纯文本按原样排成 A4 页（等宽换行，不渲染 Markdown 语法）。"""
    if fitz is None:
        raise ValueError("没有安装 PyMuPDF")
    font = fitz.Font("china-s")
    fs, lh, width, top = 10.5, 15.5, 515, 40
    lines = []
    for raw in src.read_text("utf-8", errors="replace").splitlines() or [""]:
        cur = ""
        for ch in raw.expandtabs(4):
            if cur and font.text_length(cur + ch, fs) > width:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        lines.append(cur)
    per = int((842 - 2 * top) / lh)
    doc = fitz.open()
    for k in range(0, len(lines), per):
        pg = doc.new_page(width=595, height=842)
        for n, line in enumerate(lines[k:k + per]):
            if line:
                pg.insert_text((40, top + fs + n * lh), line, fontsize=fs, fontname="china-s")
    out.write_bytes(doc.tobytes())
    doc.close()


BOARD_TEXT_FS = (9.5, 9, 8.5, 8, 7.5, 7, 6.5, 6)  # 推送的文本页：从 9.5 号字往小试，放得下为止


def _clip_text_line(line, width, fs):
    """一行截到 width 宽，排不下的部分去掉、以「…」结尾。"""
    line = line.expandtabs(4)[:1000]
    if fitz.get_text_length(line, fontname="china-s", fontsize=fs) <= width:
        return line
    lo, hi = 0, len(line)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if fitz.get_text_length(line[:mid] + "…", fontname="china-s", fontsize=fs) <= width:
            lo = mid
        else:
            hi = mid - 1
    return line[:lo] + "…"


def fit_board_text(pg, rect, head, lines):
    """把推送的一段文本（最多 70 行）排进 rect。insert_textbox 放不下时一个字都不画（以前满 70 行的一段推过去是白页），
    所以先照原样（长行折行）从 9.5 号字往小试；6 号字还放不下（有特别长的行），每行只排一行、排不下的截掉标「…」，
    再从 9.5 号往小试。返回用的字号（都放不下是 None）。"""
    body = "\n".join(lines) or "（空）"
    for fs in BOARD_TEXT_FS:
        if pg.insert_textbox(rect, f"{head}\n\n{body}", fontsize=fs, fontname="china-s") >= 0:
            return fs
    for fs in BOARD_TEXT_FS + (5, 4):
        cut = "\n".join(_clip_text_line(x, rect.width - 4, fs) for x in [head, ""] + (lines or ["（空）"]))
        if pg.insert_textbox(rect, cut, fontsize=fs, fontname="china-s") >= 0:
            return fs
    return None


def _office_to_pdf(src, out, ext):
    errors = []
    if sys.platform == "win32":
        script = PS_WORD if ext in WORD_EXT else PS_SLIDES
        env = dict(os.environ, INK_IN=str(src.resolve()), INK_OUT=str(out.resolve()))
        before = office_pids()
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                               env=env, capture_output=True, text=True, timeout=120)
            if out.is_file() and out.stat().st_size > 0:
                line = next((x for x in (r.stdout or "").splitlines() if x.startswith("HIDDEN:")), "HIDDEN:")
                return [int(v) - 1 for v in line[7:].split(",") if v.strip().isdigit()]
            # Office、PowerShell 的原话只进日志（2026-12-15）：给 AI 和平板的话里只说没转出来
            print(f"[转 PDF] Office 没有转出 {src.name}（返回 {r.returncode}）：{(r.stderr or r.stdout).strip()[:300]}", flush=True)
            errors.append("Office 没有转出 PDF")
        except subprocess.TimeoutExpired:
            # Office 弹了看不见的对话框卡住：结束这次新开的 Office 进程（用户自己开着的不动）
            for pid in office_pids() - before:
                subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
            errors.append("Office 两分钟内没有完成转换（可能弹出了对话框）")
        except OSError as e:
            print(f"[转 PDF] 没能启动 PowerShell 去调 Office：{e}", flush=True)
            errors.append("没能启动 PowerShell 去调 Office")
    soffice = find_soffice()
    if soffice:
        with tempfile.TemporaryDirectory() as tmp:
            fmt = 'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}' if ext in SLIDE_EXT else "pdf"
            subprocess.run([soffice, "--headless", "--convert-to", fmt, "--outdir", tmp, str(src)],
                           capture_output=True, timeout=180)
            made = Path(tmp) / (src.stem + ".pdf")
            if made.is_file():
                shutil.copyfile(made, out)
                return [k - 1 for k in pptx_hidden(src)] if ext == ".pptx" else []
        errors.append("LibreOffice 没有转出 PDF")
    if not errors:
        raise ValueError("无法转为 PDF：本机没有 Office 或 LibreOffice")
    raise ValueError("无法转为 PDF：" + "、".join(errors) + "。详细原因记在草稿纸服务的日志里；可以先在 Office 里把它另存为 PDF，改用那份 PDF。")
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webmanifest": "application/manifest+json; charset=utf-8",
}


# 换版时另存的旧版 PDF 的名字：<书名>.<编号>.pdf（App._archive_pdf）；归档的笔迹 removed-<编号>-page-… 用同一个编号
OLD_PDF_RE = re.compile(r"\.(\d{8}-\d{6}(?:-r\d{4,})?)\.pdf$")
UNDO_LOOK = 40  # 撤回时往回找几版（最多连撤 5 步，每步前后各记一次，中间还会有普通的更新；暂定）


class Conflict(Exception):
    """这一页在别的设备上改过了：旧版本不覆盖（返回 409）。"""


class PageGone(Exception):
    """平板按页的键存的那一页已经不在这本里了（页序里没有，删掉的页里也没有）：一个字都不写到别的页上，
    那份另存到 data/conflicts/（返回 410，带 pageGone）。"""


# 平板说的那一页已经删掉了（多半是在别的设备上删的）：交给 Claude、在它后面加页时都这样说
PAGE_DELETED = "这一页已删除，可在侧边栏的「显示已删的页」里还原"
# 平板存的那一页是这本书更新以前的，新版里对不上了（那一页在新版里没了等，见 App.key_now）：没存进本子，另存了一份
BOOK_PAGE_GONE = "写作期间这本已更新且新版不含这一页，刚写的字已另存在电脑上：data/conflicts/{}"


class BookChanged(PageGone):
    """文档原地更新（换版）以后，交稿、回写说的那一页在现在这一版里对不上了（新版里没了、那次更新没记新旧页对照、版本比现在还大），
    或者交的那几秒里正好换了版：不交、不写，明确报错（返回 410，带 pageGone 和 bookChanged；2026-12-20 C19，《产品定义》177）。
    和 PageGone 不同，什么都没另存。"""


# 平板交稿（单页、快照、几页一起交、重写）：平板手上那一页是这本更新以前取的，新版里没有它了（平板据此重新打开这本）
SEND_PAGE_GONE = "这本已更新，你手上的这页已不在新版里，这次没发出去。请重新打开这本查看新版"
# 平板交稿：服务按旧版读了页、还在出包的那几秒里正好换了版（交出去的原文、组号可能对不上）
SEND_BOOK_CHANGED = "发送时这本刚更新，这次没发出去。请重新打开这页再发"
# 平板删页、插页、还原、存成 PDF：手上还是旧版，那一页在新版里没了（tablet_op_page）
OP_PAGE_GONE = "这本已更新，这页已不在新版里"
# 平板挪页：手上还是旧版的页序，「挪到第几页」在新版里不是同一处
OP_BOOK_CHANGED = "这本刚更新，页面顺序已不同"
# 给 AI（回写、确认卡片、写到平板当前那一页）：交稿记录里的那一页在后来的新版里没了
RECORD_PAGE_GONE = "那一页所在的文档后来更新成了新版，新版里没有那一页了：这次什么都没写上（不会写到别的页上）。"
# 给 AI（ink_snapshot）：平板交回的是更新以前的那一页
SNAPSHOT_BOOK_CHANGED = "平板上开着的那一页是这本更新成新版以前的（新版里没有它了，或者交回的那几秒里正好在更新）：这次没取到。等平板换成新版后再取一次快照"
# 给 AI（ink_scan 自己取的整本检测）：检测的那几秒里正好换了版
SCAN_BOOK_CHANGED = "检测的那几秒里这本正好更新成了新版：这次没检测完，什么都没交。再调一次 ink_scan 就行"


class OnceGone(ValueError):
    """这次指定的对话已经断开。"""


class TargetGone(ValueError):
    """这本绑定的对话不在了：先问发往哪个对话（返回 410）。pushed：是推送本子里推这一页的那个对话不在了（2026-11-17）；
    pushed 为 False 而是推送页的，是这一页改发到的那个不在了。"""

    def __init__(self, label, pushed=None):
        super().__init__(f"原对话「{label}」已断开，请另选对话再发")
        self.label = label


def real_dir(p):
    """文件夹的完整写法（短文件名展开、相对路径补全），拿来比两个文件夹是不是包含关系；不在了、写法不对的原样返回。"""
    try:
        return str(Path(p).resolve()) if p else ""
    except (OSError, ValueError):
        return str(p)


retry_busy = layout._retry_busy  # 换、读、删一个小文件，正好碰上别的线程开着它：等一等再试，一共约 0.2 秒，还不行就照样报错


def write_whole(f, text):
    """先写到旁边的临时文件、再整个换上：别的请求同时在读这个文件时，读到的要么是旧的一整份、要么是新的一整份，
    不会读到写了一半的（空的）。直接 write_text 是先清空再写，平板恰好在这时取本子列表就会报「Expecting value」
    （2026-11-17 浏览器测试里偶发，查出来的）。换的那一下碰上别的线程正开着这个文件读（Windows 不让换），等一等再试。"""
    f = Path(f)
    tmp = f.with_name(f"{f.name}.{uuid.uuid4().hex[:6]}.tmp")
    try:
        tmp.write_text(text, "utf-8")
        retry_busy(lambda: os.replace(tmp, f))
    finally:  # 没换成（盘满、写到一半出错、一直换不上）：不留下临时文件；换成了的话它已经不在了
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def read_whole(f):
    """读 write_whole 写的那种小文件：正好碰上它在换的那一下（Windows 上这时打不开，报 PermissionError），等一等再读。"""
    return retry_busy(lambda: Path(f).read_text("utf-8"))


def remove_whole(f):
    """删一个别的请求可能正开着读的小文件（Windows 不让删，2026-12-30：平板取蓝字因此回过 500）：等一等再删。本来就不在也行。"""
    retry_busy(lambda: Path(f).unlink(missing_ok=True))


class TargetUnset(ValueError):
    """这本还没选过发往哪个对话、又连着不止一个对话：先在平板上选（返回 410，带 pick；2026-11-17 用户定）。"""

    def __init__(self):
        super().__init__("还没选发往的对话：在侧边栏点「这本发往」选一个再发")


class ClientGone(Exception):
    """对方断开了。"""


# ---------------------------------------------------------------- 对话登记与事件

LEASE_S = 30   # 交给对话后多久没确认收到就重新给（插件取到后出错时不丢）
AI_LANGS = prompt.LANGS  # AI 读的话认的语言（"zh"、"en"），见 App.ai_lang


class Bridge:
    """各个 Claude Code 对话的登记表、投递队列，以及推给平板的事件流。"""

    def __init__(self):
        self.cond = threading.Condition()
        # sid -> {sid, label, cwd, seen, active, started, hint, ink}：started 是插件报来的对话开始时刻（毫秒，拿不到是 None），
        # hint 是最近在那个对话里打的一句话的开头，ink 是那个对话里执行过 /ink（只在内存里，服务重启后由插件重新报）
        self.sessions = {}
        self.queues = {}       # sid -> [submission id]
        self.preferred = None  # 平板上手动选（或 /ink here 指定）的目标对话；存在文件里，服务重启后还记得
        self.pref_file = None
        self.state_file = None
        self.single_pages = {}  # 只登记平板单页投递的 {nb, key}
        self.enqueued_at = {}   # 这笔进入当前队列的时刻，只在内存里
        # 平板单页交那一刻改了哪个对话的「看过」（App.mark_submission_seen）：投递编号 -> {sid, nb, key, before, after}。
        # 这一笔还没被取走就被同一页的下一笔顶掉时，照它退回交之前的值（2026-12-16 D）。只在内存里、不进 persist：
        # 服务重启后没了，就不退
        self.seen_undo = {}
        self.events = []
        self.seq = 0
        self.tablet_seen = 0.0
        self.snapshots = {}    # rid -> {"done": threading.Event, "result": ...}
        self.confirms = {}     # cid -> 一张确认卡片（Claude 拿不准的字迹）
        self.asks = {}         # cid -> 一张问话卡片（要用户回答的问题，或纸上放不下的结果；见 App.post_card）
        self.where = None      # 平板当前打开的 {nb, page}
        self.leases = {}       # 投递编号 -> 交出去的时刻：已交给对话、等它确认收到
        self.renamed = {}      # 临时编号 -> 换成的真编号（App.adopt_sid），只在内存里
        self.withdrawn = {}    # (原对话, 投递编号) -> 收回通知的到期时刻，只在内存里留十分钟
        # 平板上选的界面语言（"zh"/"en"，平板每次等事件时带着报来，见 api_events）：只在内存里，不存盘，服务重启后等平板再报
        #（2026-12-13，AI 那一边的话加英文版；App.ai_lang 的第 3 级）
        self.tablet_lang = None

    def persist(self):
        """排队待取的投递、还没回答的确认卡片和问话卡片存到文件：服务重启（比如更新代码）后接着用。"""
        if not self.state_file:
            return
        # 几个请求可能同时来存：排队一个个写；Windows 上文件被别的程序短暂占用时重试几次，实在不行就算了（只是备份）
        with self.cond:
            queues = {sid: q for sid, q in self.queues.items() if q}
            state = {
                "queues": queues,
                "single_pages": {sub: self.single_pages[sub] for q in queues.values()
                                 for sub in q if sub in self.single_pages},
                "confirms": [{k: v for k, v in c.items() if k != "done"}
                             for c in self.confirms.values() if c["answers"] is None],
                # 问话卡片：等答案的事件、答了以后调用的回调不存（只在内存里）
                "asks": [{k: v for k, v in c.items() if k not in ("done", "on_answer")}
                         for c in self.asks.values() if c["answer"] is None],
            }
            tmp = self.state_file.with_suffix(".tmp")
            for attempt in range(5):
                try:
                    tmp.write_text(json.dumps(state, ensure_ascii=False), "utf-8")
                    os.replace(tmp, self.state_file)
                    return
                except OSError:
                    time.sleep(0.05 * (attempt + 1))
            print("[提示] 排队状态没能存到文件（不影响使用）")

    def restore(self):
        if not self.state_file or not self.state_file.exists():
            return
        try:
            state = json.loads(self.state_file.read_text("utf-8"))
        except ValueError:
            return
        self.queues = {k: list(v) for k, v in state.get("queues", {}).items()}
        now = time.time()
        self.enqueued_at = {sub: now for q in self.queues.values() for sub in q}
        self.single_pages = {sub: page for sub, page in state.get("single_pages", {}).items()
                             if sub in self.enqueued_at}
        for c in state.get("confirms", []):
            # 重启前在等回答的那次工具调用已经断了：之后的回答作为新消息送进对话
            c.update(done=threading.Event(), late=True)
            self.confirms[c["id"]] = c
        for c in state.get("asks", []):
            # 问话卡片同样：等着的工具调用、服务里等着的回调都断了；问题卡片之后的回答作为新消息送进发它的对话
            c.update(done=threading.Event(), late=bool(c.get("sid")))
            self.asks[c["id"]] = c

    def set_preferred(self, sid):
        self.preferred = sid or None
        if self.pref_file:
            self.pref_file.write_text(self.preferred or "", "utf-8")
        self.emit("sessions")

    def emit(self, kind, **data):
        with self.cond:
            self.seq += 1
            self.events.append({"seq": self.seq, "type": kind, **data})
            del self.events[:-300]
            self.cond.notify_all()

    def wait_events(self, since, timeout):
        with self.cond:
            self.tablet_seen = time.time()
            if since > self.seq:  # 服务重启过，平板手里的序号作废：从头给
                return self.events[:], self.seq
            if self.seq == since:
                self.cond.wait_for(lambda: self.seq > since, timeout=timeout)
            self.tablet_seen = time.time()
            return [e for e in self.events if e["seq"] > since], self.seq

    def tablet_online(self):
        return time.time() - self.tablet_seen < TABLET_ALIVE_S

    def hello(self, sid, label, cwd, started=None, hint="", ink=False, ai="", lang=None, default_lang="zh", rules_lang=None):
        """插件登记（或重新登记）这个对话。started：对话开始的时刻（毫秒；插件从 $.session.usage() 取，拿不到就不给，
        这里也不另编一个）；hint：插件连上时从对话记录里取的最后一句用户打的话；ink：这个对话里执行过 /ink；
        ai：这个对话是哪个 AI（2026-11-17，为以后接别的 AI 留的；写回纸上的蓝字记作者、推的页上记是谁推的时用，没报过的记 Claude，见 App.author_of）。
        lang：这个对话明说要 AI 读哪种语言（"zh"/"en"，Codex 的 ink_connect language、Claude 的 /ink en；2026-12-13），
        记成 lang；固定规则的语言 rulesLang 第一次登记时钉住（明说的，没明说就是 default_lang：调用的人给的 App.ai_lang(None)），
        之后只有明说了、又和钉住的不同才改。两样都只在内存里。
        rules_lang：来登记的一方手里的规则已经是钉住的哪种（插件、桥在服务回话的 rulesPinned 为真时记下，hello 带回来；2026-12-14）：
        服务重启后内存里没了钉住的，照它钉回去，不按此刻的平板重钉。次序：明说的 lang → 已钉住的 → rules_lang → 原来的办法。
        没给的沿用上次登记时记下的。"""
        with self.cond:
            now = time.time()
            old = self.sessions.get(sid) or {}
            good_start = isinstance(started, (int, float)) and not isinstance(started, bool) and started > 0
            said = lang if lang in AI_LANGS else old.get("lang")
            rules = old.get("rulesLang")
            if lang in AI_LANGS:
                rules = lang
            elif rules not in AI_LANGS and rules_lang in AI_LANGS:
                rules = rules_lang
            elif rules not in AI_LANGS:
                # 第一次登记时只有缺省的中文可依（对话没明说、config 没写、平板还没报）：先不钉，等 App.rules_lang 头一回看到
                # 有来处的语言再钉（服务刚启动、/ink 刚拉起服务时，插件的 hello 常比平板的第一次 /api/events 早到）
                rules = said or (default_lang if default_lang in AI_LANGS else None)
            self.sessions[sid] = {"sid": sid, "label": label or "对话", "cwd": cwd or "",
                                  "seen": now, "active": old.get("active", now),
                                  "started": int(started) if good_start else old.get("started"),
                                  "hint": hint[:40] if hint else old.get("hint"),
                                  "ink": bool(ink) or bool(old.get("ink")),
                                  "ai": ai[:40] if ai else old.get("ai") or "",
                                  "lang": said, "rulesLang": rules}
            self.queues.setdefault(sid, [])
        self.emit("sessions")

    def touch(self, sid):
        with self.cond:
            s = self.sessions.get(sid)
            if s:
                s["seen"] = time.time()
            return s is not None

    def mark_active(self, sid, hint=""):
        """sid 这个对话里刚打了字。hint：打的那句话的开头，平板上选发往哪个对话时用来认（只在内存里，不存盘）。"""
        with self.cond:
            if sid in self.sessions:
                self.sessions[sid]["active"] = self.sessions[sid]["seen"] = time.time()
                if hint:
                    self.sessions[sid]["hint"] = hint[:40]
        self.emit("sessions")

    def bye(self, sid):
        with self.cond:
            self.sessions.pop(sid, None)
            if not self.queues.get(sid):  # 还有没送到的留着：接着这个对话（--resume 编号不变）时照样送到，不转给别的对话
                self.queues.pop(sid, None)
            self.cond.notify_all()
        self.emit("sessions")

    def alive(self, now=None):
        now = time.time() if now is None else now
        with self.cond:
            return sorted((dict(s) for s in self.sessions.values() if now - s["seen"] < SESSION_ALIVE_S),
                          key=lambda s: -s["active"])

    def default_target(self):
        alive = self.alive()
        ids = [s["sid"] for s in alive]
        if self.preferred in ids:
            return self.preferred
        return ids[0] if ids else None

    def enqueue(self, sid, sub_id, page=None):
        with self.cond:
            self.queues.setdefault(sid, []).append(sub_id)
            self.enqueued_at[sub_id] = time.time()
            if page is not None:
                self.single_pages[sub_id] = page
            self.cond.notify_all()
        self.persist()

    def in_flight(self, sub, now=None):
        with self.cond:
            since = self.leases.get(sub)
            return since is not None and (time.time() if now is None else now) - since < LEASE_S

    def _remove(self, sid, sub):
        self.queues[sid].remove(sub)
        self.leases.pop(sub, None)
        self.enqueued_at.pop(sub, None)
        self.single_pages.pop(sub, None)
        self.seen_undo.pop(sub, None)

    def recent_withdrawn(self, sids):
        with self.cond:
            now = time.monotonic()
            result = {}
            for (sid, sub), until in list(self.withdrawn.items()):
                if until <= now:
                    del self.withdrawn[sid, sub]
                    continue
                for asked in sids:  # 用临时编号取的页，换号以后照临时编号来问收没收回
                    if sid in (asked, self.renamed.get(asked)):
                        result.setdefault(asked, []).append(sub)
            return result

    def withdraw(self, sid, sub, *, force=False):
        with self.cond:
            if not force and self.in_flight(sub):
                return False
            if not self.ack(sid, sub):
                return False
            self.withdrawn[sid, sub] = time.monotonic() + 600
            return True

    def move(self, sid, sub, target):
        with self.cond:
            if sub not in self.queues.get(sid, ()) or self.in_flight(sub):
                return False
            self.queues[sid].remove(sub)
            self.queues.setdefault(target, []).append(sub)
            self.withdrawn.pop((target, sub), None)  # 改发回原对话时，它可以再接这一页
            self.withdrawn[sid, sub] = time.monotonic() + 600
            self.leases.pop(sub, None)
            self.enqueued_at[sub] = time.time()
            self.cond.notify_all()
            self.persist()
            return True

    def follow_renamed(self, sid):
        """sid 换号以前那个临时编号的队列里还排着的，转到 sid 的队列（存进状态文件，服务重启也不会落在没人取的队列里）。
        已经取走、还在等确认的，租约照旧带着：没到期不给第二遍，到期还没确认（回话断在路上了）再给；用旧编号来确认的也认（ack）。
        还是给同一个对话，不算收回。调用方拿着 cond。"""
        left = []
        for old, now in self.renamed.items():
            if now == sid and self.queues.get(old):
                left += self.queues[old]
                self.queues[old] = []
        if left:
            self.queues.setdefault(sid, []).extend(left)
            self.cond.notify_all()
            self.persist()

    def pop(self, sid, lease=False):
        """直接取队列，包括还没重新登记的对话。"""
        return self.wait_pop(sid, lease=lease, wait=0)

    def wait_pop(self, sid, lease=False, wait=0.0):
        _, sub, _ = self.poll_queues([sid], lease, wait, registered_only=wait > 0)
        return sub

    def poll_queues(self, sids, lease=False, wait=0.0, *, registered_only=True):
        """等到有页可取、对话需要重新登记，或时间到了。几个对话都有页时先取排得早的。"""
        deadline = time.monotonic() + min(10.0, max(0.0, wait))
        with self.cond:
            while True:
                now = time.time()
                unknown = []
                ready = []
                for sid in sids:
                    if registered_only:
                        if sid not in self.sessions:
                            unknown.append(sid)
                            continue
                        self.sessions[sid]["seen"] = now
                    if self.renamed:
                        self.follow_renamed(sid)
                    for sub in self.queues.get(sid, ()):
                        if not self.in_flight(sub, now):
                            ready.append((self.enqueued_at.get(sub, 0), sid, sub))
                            break
                if ready:
                    _, sid, sub = min(ready)
                    if lease:
                        self.leases[sub] = now
                        return sid, sub, unknown
                    self._remove(sid, sub)
                    break
                remaining = deadline - time.monotonic()
                if unknown or not sids or remaining <= 0:
                    return None, None, unknown
                self.cond.wait(min(remaining, 1.0))  # 租约也可能在等待期间到期
        self.persist()
        return sid, sub, unknown

    def ack(self, sid, sub):
        """对话确认收到了这条投递：从队列里删掉。"""
        with self.cond:
            if sub not in self.queues.get(sid, ()):
                sid = self.renamed.get(sid, sid)  # 用临时编号取的，确认以前已经转到真编号的队列里（follow_renamed）
            q = self.queues.get(sid) or []
            hit = sub in q
            if hit:
                self._remove(sid, sub)
        if hit:
            self.persist()
        return hit


# ---------------------------------------------------------------- 应用：存储、PDF、投递

class App:
    def __init__(self, args):
        self.data = Path(args.data).resolve() if args.data else ROOT / "data"
        self.books = Path(args.books).resolve() if args.books else ROOT / "books"
        # 推送本子的目录推第一页时才建（2026-11-17 起按项目文件夹各一本；以前那本「Claude 推送」的 notebooks/board 也不再预先建）
        for d in (self.data / "notebooks", self.data / "submissions", self.data / "cache",
                  self.data / "confirms", self.books):
            d.mkdir(parents=True, exist_ok=True)
        self.cfg = load_config(Path(args.config) if args.config else ROOT / "config.json")
        self.host = args.host or self.cfg.get("host") or "0.0.0.0"
        self.port = int(args.port or self.cfg.get("port") or 8765)
        # 可选的 HTTPS 和「出门也能用」（2026-12-13 第四步第一批阶段 1）：都在本机不提交的 config.json 里，没写就和以前一样。
        # 证书、私钥的相对路径按 config.json 所在的文件夹算（暂定）；HTTPS 另开一个端口，缺省 http 端口加一（暂定），
        # 原来的 http 端口照旧开着（插件、launch.py、mcp_server.py 都连 http://127.0.0.1:端口）。
        cfg_dir = (Path(args.config) if args.config else ROOT / "config.json").resolve().parent
        cert, key = (str(self.cfg.get(k) or "").strip() for k in ("tls_cert", "tls_key"))
        self.tls_paths = (cfg_dir / cert, cfg_dir / key) if cert and key else None
        if bool(cert) != bool(key):
            print("[HTTPS] config.json 里 tls_cert 和 tls_key 要一起写；只写了一个，这次不开 HTTPS")
        hp = self.cfg.get("https_port")
        self.https_port = int(hp) if hp not in (None, "") else (self.port + 1 if self.port else 0)
        self.page_origin = web_origin(self.cfg.get("page_url"), "page_url")  # 页面地址：在家时平板打开的
        self.alt_origin = web_origin(self.cfg.get("away_url"), "away_url")    # 出门地址（可选）：页面地址连不上时平板改走它
        self.https = None    # HTTPS 真开起来了（证书加载成功、端口占上了）才是那组证书文件（TlsFiles），见 start_https
        self.servers = []    # 在跑的服务（http，开了时还有 https）：停止服务时一起停
        self.reset_lock = threading.Lock()
        self.data_id = self._data_id()
        self.bridge_token = self._bridge_token()
        self._wsl_nets = []
        self._wsl_checked = None
        self._wsl_lock = threading.Lock()
        self.code = self._access_code()
        self._marks = collections.OrderedDict()      # 各版 PDF 每一页的指纹（_page_mark）
        self._gone_seen = collections.OrderedDict()  # 换版时没了的页，撤回时要补回去的：(旧版 PDF 路径, 页号) -> {seen: 各对话看到哪一笔为止, subs: 还排着的单页投递}（_seen_back）
        self._undo_retry = {}            # 撤回时电脑上的文件回去了、这本没换成的：书名 -> 那时文件的 SHA-256
        self.pdf_lock = pages.FITZ_LOCK  # PyMuPDF 只能一个线程一个线程地用
        pages.FIG_DIR = self.data / "figures"  # Claude 放上来的图（figure）
        self.file_lock = threading.RLock()  # 全文页要把建本、排队、登记页放在同一次加锁里
        # 每次投递（整本的按页）Claude 已经交了哪几组的读法、回应到了哪几组：{(投递编号, 页的键): {"read": set, "hit": set}}，
        # 只在内存里（服务重启后最多多提醒一次）；见 reads_owed
        self.reads_seen = {}
        self.reads_lock = threading.Lock()
        self.folder_lock = threading.Lock()  # 抽屉里的文件夹（notebooks/folders.json）：读改写不让别的请求插进来
        self.settings_lock = threading.Lock()  # 本子设置（settings.json）：读改写不让别的请求插进来（见 set_setting）
        self.push_lock = threading.Lock()  # 推页面：找这个文件夹的推送本子、没有就新开一本、加页，一次只办一件（不各开一本）
        self.send_lock = threading.RLock()  # 单页选收件人到实际入队之间，不让另一次交页或换发往插进来
        self._rounds = {}  # 投递编号 -> 已经记过的进展
        # 交页准备的分段计时（2026-12-15，preptime.py）：写 data/metrics/prep.jsonl 用这把，里面不拿别的锁；
        # _prep_shown：已经记过「第一次看得见的写回」的投递编号，最近 PREP_SHOWN_KEEP 个，只在内存里（见 prep_shown）
        self.prep_lock = threading.Lock()
        self._prep_shown = collections.OrderedDict()
        self.page_lock = threading.Lock()
        # 平板离线时插的页、建的本子，连上后重放（2026-12-13 第四步第一批阶段 2b）：带着操作编号 op 来，同一个编号只办一次。
        # 记最近 OP_KEEP 个编号办出来的结果（本子 id、新页的键），只在内存里：服务重启后记不住（见 replay_op）
        self.ops_done = collections.OrderedDict()
        self.op_lock = threading.Lock()
        # 两边各加了东西、合在一起存过的页（2026-12-13 阶段 3）：页文件路径 -> 合好那次的版本号，最近 OP_KEEP 页，只在内存里（见 put_page）
        self.merged_at = collections.OrderedDict()
        # 同一台平板的存盘序号（2026-12-14 修存盘丢字 F1、D）：(X-Client, 页文件路径) -> 见过的最大号，最近 OP_KEEP 个，只在内存里（见 put_page）
        self.save_seq = collections.OrderedDict()
        # 蓝字给了哪台平板、还没说落好（2026-12-30）：(页的待处理文件, 那一份的标记) -> (哪台, 哪个页面, 时刻)，见 take_pending。只在内存里
        self.pend_lent = {}
        self.pend_gone = {}  # 待处理文件 -> 取走了、文件却一直改不动的那几份的标记（见 keep_pending）；只记在内存里
        # 几页一起交时各带了哪些卡片红字（2026-12-30）：投递编号 -> {长回答 id: [红字 id]}，最近 OP_KEEP 次，只在内存里（见 card_marks_of）
        self.scan_cards = collections.OrderedDict()
        self.prep_reco = PreparedRecognition()
        self.correction_lock = threading.Lock()  # 存页时也记更正，不能在存页锁里倒过来等文件锁。
        self.dev_seen = {}  # 设备 id -> (最近一次请求的时刻, IP)，只在内存里  # 存页面：比版本号和写文件之间不让别的请求插进来
        self._docs = {}
        self._hidden_cache = {}
        self._ans_cache = {}  # 页的数据文件 -> ((修改时间, 大小), 上面没擦掉的长回答有几条)；见 answer_count
        self.bridge = Bridge()
        # 这一次请求是哪台平板发的、它选的语言（请求头 X-Lang；见 tablet_said）：每个处理请求的线程各一份（2026-12-14）
        self._req = threading.local()
        self.bridge.pref_file = self.data / "preferred_target.txt"
        if self.bridge.pref_file.exists():
            self.bridge.preferred = self.bridge.pref_file.read_text("utf-8").strip() or None
        self.bridge.state_file = self.data / "bridge_state.json"
        self.bridge.restore()
        self.zotero = zotero.Zotero(self.cfg.get("zotero") or zotero.BASE)
        # 原稿、往来稿两份 PDF 导出到哪（config.json 的 paper_dir，每本一个子文件夹）；没配置就不导出，测试不会写到用户的文件夹
        self.paper_dir = Path(self.cfg["paper_dir"]) if self.cfg.get("paper_dir") else None
        self.paper_delay = float(self.cfg.get("paper_delay", 15))  # 一本纸停笔这么多秒后才重出
        self._paper_timers, self._paper_lock = {}, threading.Lock()
        # 改电脑上的文件之前留底（覆盖前、另存前、存回 PDF 前、撤回前另留的），整个服务一个；不进每日备份（backup.DIRS 里没有它）
        self.keeper = Keeper(self.data / "keep")
        self.edit_lock = threading.RLock()  # 留底、另存、撤回一次只办一件：同一张卡片的回答不会办两次

    def _data_id(self):
        # 平板按这份数据认本子：同一个地址换了数据目录，旧笔迹不能补进来。
        path = self.data / "data_id.txt"
        try:
            value = read_whole(path).strip()
        except (FileNotFoundError, UnicodeDecodeError):
            value = ""
        if not re.fullmatch(r"[0-9a-fA-F]{16}", value):
            value = secrets.token_hex(8)
            write_whole(path, value)
        return value

    def _bridge_token(self):
        path = self.data / "bridge_token.txt"
        try:
            value = read_whole(path).strip()
        except (FileNotFoundError, UnicodeDecodeError):
            value = ""
        if not re.fullmatch(r"[0-9a-fA-F]{32}", value):
            value = secrets.token_hex(16)
            write_whole(path, value)
        return value

    def _check_document_source(self, src):
        # 令牌本身也是 .txt，不能被「推一页」或「导入文档」当作正文送上平板。
        try:
            if src.samefile(self.data / "bridge_token.txt"):
                raise ValueError("本机令牌文件不能当作文档")
        except FileNotFoundError:
            pass

    @staticmethod
    def _query_wsl_networks():
        if sys.platform != "win32":
            return []
        script = ("Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop | "
                  "Where-Object { $_.InterfaceAlias -like '*WSL*' } | "
                  "Select-Object IPAddress, PrefixLength | ConvertTo-Json -Compress")
        try:
            result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                                    capture_output=True, timeout=5, check=True,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            rows = json.loads(result.stdout)
            if isinstance(rows, dict):
                rows = [rows]
            networks = [ipaddress.ip_network(f"{r['IPAddress']}/{r['PrefixLength']}", strict=False) for r in rows]
            return [net for net in networks if net.version == 4]
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            return []

    def wsl_networks(self, address):
        # WSL 重启可能换网段。遇到陌生地址可以提前重查，但多个对话同时来只查一次。
        with self._wsl_lock:
            age = time.monotonic() - self._wsl_checked if self._wsl_checked is not None else float("inf")
            if age >= 60 or (age > 10 and not any(address in net for net in self._wsl_nets)):
                self._wsl_nets = self._query_wsl_networks()
                self._wsl_checked = time.monotonic()
            return self._wsl_nets

    def allows_wsl(self, peer, token):
        if not token.isascii() or not secrets.compare_digest(token, self.bridge_token):
            return False
        try:
            address = ipaddress.ip_address(peer)
        except ValueError:  # 带区域号的 IPv6（fe80::1%12）之类：不是 WSL 虚拟网的 IPv4，不放行
            return False
        return any(address in net for net in self.wsl_networks(address))

    # -- 设备：扫码打开时用访问码配对，之后用只属于这台设备的令牌；令牌只存哈希

    def _devices_file(self):
        return self.data / "devices.json"

    def devices(self):
        f = self._devices_file()
        try:
            return json.loads(read_whole(f)) if f.exists() else []
        except ValueError:
            return []

    def _save_devices(self, items):
        write_whole(self._devices_file(), json.dumps(items, ensure_ascii=False, indent=1))

    def pair_device(self, name, ip):
        token = secrets.token_urlsafe(24)
        with self.file_lock:
            items = self.devices()
            name = re.sub(r"[<>&\"'`\x00-\x1f]", "", name or "").strip()[:40]  # 名字会显示在电脑上的二维码页里：不留能当标签的字符
            dev = {"id": uuid.uuid4().hex[:8], "name": name or "设备", "hash": hashlib.sha256(token.encode()).hexdigest(),
                   "created": datetime.now().isoformat(timespec="seconds"), "ip": ip}
            items.append(dev)
            self._save_devices(items)
        print(f"[设备] 配对：{dev['name']}（{ip}）")
        return dev["id"], token

    def device_ok(self, token, ip):
        h = hashlib.sha256(token.encode()).hexdigest()
        for d in self.devices():
            if secrets.compare_digest(d["hash"], h):
                self.dev_seen[d["id"]] = (time.time(), ip)
                return True
        return False

    def device_list(self):
        out = []
        for d in self.devices():
            seen = self.dev_seen.get(d["id"])
            out.append({"id": d["id"], "name": d["name"], "created": d["created"], "ip": seen[1] if seen else d.get("ip"),
                        "seen": datetime.fromtimestamp(seen[0]).isoformat(timespec="seconds") if seen else None})
        return out

    def revoke_device(self, dev_id):
        """断开一台设备：删掉它的令牌，并换访问码（它可能还记着带旧访问码的地址，别让它重新配对）。"""
        with self.file_lock:
            items = self.devices()
            left = [d for d in items if d["id"] != dev_id]
            if len(left) == len(items):
                raise KeyError("没有这台设备")
            self._save_devices(left)
        self.dev_seen.pop(dev_id, None)
        return self.rotate_code()

    def rotate_code(self):
        """换一个新的访问码（二维码跟着变）。已配对的设备照常用，新设备要扫新的码。"""
        if self.cfg.get("access_code"):
            raise ValueError("访问码写在 config.json 的 access_code 里：要换的话改那里，再重启服务")
        self.code = secrets.token_urlsafe(12)
        (self.data / "access_code.txt").write_text(self.code, "utf-8")
        print("[设备] 访问码已更换")
        return self.code

    def _access_code(self):
        if self.cfg.get("access_code"):
            return str(self.cfg["access_code"])
        f = self.data / "access_code.txt"
        if f.exists() and f.read_text("utf-8").strip():
            return f.read_text("utf-8").strip()
        code = secrets.token_urlsafe(6)
        f.write_text(code, "utf-8")
        return code

    # -- AI 读的话用什么语言（2026-12-13，AI 那一边的话加英文版；次序是「定」定的，暂定）

    def ai_lang(self, sid=None, tablet=None):
        """发给 sid 这个对话的话用什么语言（"zh"/"en"），前面的说了算：这个对话明说过的（hello 的 lang）→ config.json 的
        ai_language → 平板的语言 → "zh"。sid 是空的（不知道发给谁）就从第 2 级起算。别的值一律当没说。
        平板的语言（第 3 级，2026-12-14 起分平板）：给了 tablet（卡片上记着的、答它的那台平板的）用它；这次请求是平板发的
        （交页、重写、卡片的回答、撤回……，见 tablet_said）用发请求的那台的；都没有用最近报来的（Bridge.tablet_lang）。"""
        return self.lang_source(sid, tablet) or "zh"

    def lang_source(self, sid=None, tablet=None):
        """ai_lang 的前三级：有来处的语言（对话明说的、config.json 的、平板的），都没有返回 None（ai_lang 再退到 "zh"）。"""
        s = self.bridge.sessions.get(sid) if sid else None
        for v in ((s or {}).get("lang"), self.cfg.get("ai_language"), self.request_tablet_lang(tablet)):
            if v in AI_LANGS:
                return v
        return None

    def request_tablet_lang(self, tablet=None):
        """第 3 级用哪台平板的语言：给了的 → 这次请求是平板发的、带了 X-Lang 的 → 最近报来的。"""
        for v in (tablet, getattr(self._req, "tablet", None), self.bridge.tablet_lang):
            if v in AI_LANGS:
                return v
        return None

    def device(self):
        """这次请求是哪台平板的哪个页面发的：(哪台, 哪个页面)。哪台：配对过的认令牌，用访问码的认地址；不是平板发的是空的。只在内存里用。"""
        return getattr(self._req, "device", None) or ("", "")

    @contextlib.contextmanager
    def tablet_said(self, lang):
        """这一段里拼给 AI 的话，第 3 级按 lang（发请求的那台平板选的语言）；认不出的当没说。Handler.route 给平板的每次 /api/ 请求
        都套上（请求头 X-Lang），这台平板报的语言照旧记进 Bridge.tablet_lang（不带对话时、AI 发起的话用）。"""
        lang = lang if lang in AI_LANGS else None
        if lang:
            self.bridge.tablet_lang = lang
        old = getattr(self._req, "tablet", None)
        self._req.tablet = lang
        try:
            yield
        finally:
            self._req.tablet = old

    def mark_changed(self):
        """这次请求已经动了状态（写进纸、登记卡片、推了页、导入落了盘、建了文件……）：之后再出错，经 /bridge/* 回给 AI 的报错带 unsure
        （Handler.fail；约定见 said 上面那段）。放在第一次动状态之前；出错时能撤回去的（bridge_show 刚开的推送本子）不算。"""
        self._req.changed = True

    def changed(self, reset=False):
        """这次请求动没动过状态（mark_changed）。reset：清掉（Handler.route 每次请求开头）。"""
        was = getattr(self._req, "changed", False)
        if reset:
            self._req.changed = False
        return was

    def rules_lang(self, sid):
        """这个对话的固定规则（prompt.protocol）用什么语言：第一次登记时钉住的（Bridge.hello 的 rulesLang），
        没登记过的按现在的 ai_lang(sid)。登记时还只有缺省中文可依、没钉住的（见 Bridge.hello）：这时有了来处就钉上。"""
        s = self.bridge.sessions.get(sid) if sid else None
        pinned = (s or {}).get("rulesLang")
        if pinned in AI_LANGS:
            return pinned
        src = self.lang_source(sid)
        if s is not None and src:
            with self.bridge.cond:
                s["rulesLang"] = src
        return src or "zh"

    def tablet_url(self):
        if self.away_origins():  # 出门也能用开着：给页面地址（插件 /ink、/bridge/status 给用户看的就是它；2026-12-13）
            return f"{self.page_origin}/?k={self.code}"
        ips = lan_ips()
        return f"http://{ips[0]}:{self.port}/?k={self.code}" if ips else f"http://127.0.0.1:{self.port}/?k={self.code}"

    def stable_url(self):
        """用电脑名访问（电脑名.local）：换了网络、IP 变了也不用重新扫码；有的网络屏蔽这种广播，就只能用 IP。"""
        name = local_name()
        return f"http://{name}:{self.port}/?k={self.code}" if name else None

    # -- 出门也能用（可选）：HTTPS 开着、页面地址是 https:// 时才算开着

    def away_origins(self):
        """平板页面可能在的来源（页面地址，有出门地址时再加它）：跨源请求只认这几个。没开「出门也能用」时是空的。"""
        if self.https is None or not self.page_origin:
            return ()
        return tuple(o for o in (self.page_origin, self.alt_origin) if o)

    def away_info(self):
        """/api/config 里的 away：没开时是 None（回话里不带这个键，平板据此不登记离线副本）。"""
        if not self.away_origins():
            return None
        return {"page": self.page_origin, "alt": self.alt_origin, "reset": self.offline_reset()}

    def offline_reset(self):
        """「让平板清掉离线副本」按过几次：平板记着上次看到的数，变了就清（平板那一半是阶段 2）。"""
        try:
            n = int((self.data / "offline_reset.txt").read_text("utf-8").strip())
        except (OSError, ValueError):
            return 0
        return max(n, 0)

    OP_KEEP = 1000

    def replay_op(self, op, do):
        """带操作编号的插页、建本子（平板离线时排下、连上后重放的，阶段 2b）。op 空：照旧直接办。
        同一个编号再来（上次的回话平板没等到，又重放一次）：不再办，回上次办出来的结果（do 返回的那个小字典）。
        查和办在同一把锁里，两个同编号的请求同时到也只办一次。只记最近 OP_KEEP 个，只在内存里，服务重启后记不住（已知限制）。"""
        if not op:
            return do()
        with self.op_lock:
            if op in self.ops_done:
                self.ops_done.move_to_end(op)
                return self.ops_done[op]
            res = do()
            self.ops_done[op] = res
            while len(self.ops_done) > self.OP_KEEP:
                self.ops_done.popitem(last=False)
            return res

    def bump_offline_reset(self):
        with self.reset_lock:
            n = self.offline_reset() + 1
            f = self.data / "offline_reset.txt"
            tmp = f.with_suffix(".tmp")
            tmp.write_text(str(n), "utf-8")
            os.replace(tmp, f)
        print("[离线副本] 二维码页上点了「让平板清掉离线副本」", flush=True)
        return n

    # -- 书（PDF）

    def book_names(self):
        return sorted(p.name for p in self.books.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")

    def current_nb(self, nb):
        """书换成新版时会跟着改名（v48 → v50）：之前的投递按旧名字记，这里找到它现在的名字；没改过名原样返回。"""
        if not nb.startswith("book:") or nb[5:] in self.book_names():
            return nb
        stem = Path(nb[5:]).stem
        for d in (self.data / "notebooks").glob("book-*"):
            hist, meta = d / "history.json", d / "meta.json"
            if not hist.exists() or not meta.exists():
                continue
            names = {n for h in json.loads(hist.read_text("utf-8")) for n in (h.get("from"), h.get("to"))}
            book = json.loads(meta.read_text("utf-8")).get("book")
            if stem in names and book in self.book_names():
                return "book:" + book
        return nb

    def book_path(self, name):
        if name not in self.book_names():
            raise KeyError(f"没有这本书：{name}")
        return self.books / name

    def _doc(self, name):
        """调用方需持有 pdf_lock。"""
        path = self.book_path(name)
        key = (name, path.stat().st_mtime)
        if key not in self._docs:
            self._docs = {k: v for k, v in self._docs.items() if k[0] != name}
            # 读进内存再打开：Windows 上不会锁住文件，服务开着也能删改 books 里的 PDF
            self._docs[key] = fitz.open(stream=path.read_bytes(), filetype="pdf")
        return self._docs[key]

    def book_page_jpeg(self, name, i, *, cache=True):
        path = self.book_path(name)
        key = hashlib.sha1(f"{name}|{path.stat().st_mtime}|{i}|{RENDER_PX}".encode()).hexdigest()[:20]
        cached = self.data / "cache" / f"{key}.jpg"
        if cached.exists():
            return cached.read_bytes()
        with self.pdf_lock:
            page = self._doc(name)[i]
            zoom = RENDER_PX / page.rect.width
            data = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).tobytes("jpg", jpg_quality=88)
        if cache:
            cached.write_bytes(data)
        return data

    def book_text(self, name, i):
        """这一页的原文（太长时只留开头 2500 字）。"""
        with self.pdf_lock:
            full = self._doc(name)[i].get_text("text").strip()
        if len(full) > 2500:
            full = full[:2500] + "……"
        return full

    # -- 推送的页（board）：对话用 ink_show 推到平板上的页。
    #    2026-11-17 用户定：按项目文件夹各一本（《产品定义》第 2 节「本子、对话、AI 的关系」）。id 是「board:<8 位编号>」，
    #    数据在 notebooks/board-<编号>/，登记在 notebooks/boards.json：[{id, dir（文件夹的完整写法、小写，比较用；对话没有文件夹是空的）,
    #    cwd, label（文件夹名）, created}]。同一个文件夹再推还进同一本（改过名也是）；删掉的从登记里拿掉，再推新开一本。
    #    以前那本公用的「Claude 推送」（id「board」，数据在 notebooks/board/）里已有的页留在原处，新的推送不再进它。
    #    各本的 index.json 记着每页：title、file（底图）、h、src；2026-11-17 起推的页还有 by（谁推的：sid、label、cwd、ai）、
    #    t（推的时刻）；用户改发到别的对话后另有 to（{sid, label, cwd}），by 不改（见 bind_page_target）。
    #    两种都能改名（名字记在本子的 settings.json 的 title）、删除（挪开留着）、放进抽屉里的文件夹

    BOARD_ID = re.compile(r"^[0-9a-f]{8}$")

    def boards(self, strict=False):
        """登记着的各个文件夹的推送本子（按建立的先后）。文件不在、坏了（读不出、内容不是列表）是空的。
        strict：读了要接着改写登记的地方用——文件在却读不出列表就报错，不当成空的写回去（登记着的别的推送本子就没了）。"""
        f = self.data / "notebooks" / "boards.json"
        try:
            items = json.loads(read_whole(f)) if f.exists() else []
        except (OSError, ValueError):
            items = None
        if isinstance(items, list):
            return [b for b in items if isinstance(b, dict) and isinstance(b.get("id"), str) and self.BOARD_ID.match(b["id"])]
        if strict:
            raise ValueError("推送本子的登记一时读不出来，这次没动它；稍后再试")
        return []

    def _save_boards(self, items):
        f = self.data / "notebooks" / "boards.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        write_whole(f, json.dumps(items, ensure_ascii=False, indent=1))

    def _board_dir(self, nb):
        """推送本子的数据目录（不建）：以前那本是 notebooks/board，各文件夹的是 notebooks/board-<编号>。没有这本：KeyError。"""
        if nb == "board":
            return self.data / "notebooks" / "board"
        if nb.startswith("board:") and any(b["id"] == nb[6:] for b in self.boards()):
            return self.data / "notebooks" / ("board-" + nb[6:])
        raise KeyError(f"没有这个本子：{nb}")

    @staticmethod
    def push_dir_key(cwd):
        """推送本子按哪个文件夹认：完整写法（短文件名展开），不分大小写；对话没有文件夹是空串。"""
        return real_dir(cwd).lower() if cwd else ""

    def push_book_of(self, cwd):
        """这个文件夹的推送本子 id；还没有（或删掉了）是 None。"""
        d = self.push_dir_key(cwd)
        return next(("board:" + b["id"] for b in self.boards() if b.get("dir", "") == d), None)

    def new_push_book(self, sess):
        """给推页面的对话所在的文件夹新开一本推送本子（登记下来），返回 id。"""
        cwd = str(sess.get("cwd") or "")
        with self.file_lock:
            items = self.boards(strict=True)
            bid = uuid.uuid4().hex[:8]
            while any(b["id"] == bid for b in items):
                bid = uuid.uuid4().hex[:8]
            items.append({"id": bid, "dir": self.push_dir_key(cwd), "cwd": cwd, "label": str(sess.get("label") or ""),
                          "created": datetime.now().isoformat(timespec="seconds")})
            self._save_boards(items)
        return "board:" + bid

    def drop_push_book(self, nb):
        """刚开的推送本子第一页就没推成（文件不在、转换失败……）：从登记里拿掉，连同它刚建的空目录。只在 bridge_show 里用。"""
        d = self._board_dir(nb)
        with self.file_lock:
            self._save_boards([b for b in self.boards(strict=True) if b["id"] != nb[6:]])
        shutil.rmtree(d, ignore_errors=True)

    def push_folder_title(self, nb, items=None):
        """推送本子是哪个文件夹的：文件夹名；别处有同名的文件夹也有推送本子时带上上一级文件夹名（和平板选对话单子的 folderTitle
        同一套叫法）。对话没有文件夹的、以前那本「Claude 推送」是空串。"""
        items = self.boards() if items is None else items
        b = next((x for x in items if nb.startswith("board:") and x["id"] == nb[6:]), None)
        if not b or not b.get("dir"):
            return ""
        label = b.get("label") or Path(b.get("cwd") or "").name or "对话"
        clash = any(x is not b and x.get("dir") and x.get("dir") != b.get("dir") and (x.get("label") or "") == (b.get("label") or "")
                    for x in items)
        up = Path(b.get("cwd") or "").parent.name if clash else ""
        return f"{label}（{up}）" if up else label

    def board_title(self, nb, items=None):
        """推送本子的名字：改过名的用改的；没改过的，以前那本叫「Claude 推送」，各文件夹的叫「推送 · 文件夹名」，没有文件夹的叫「推送」。"""
        f = self._board_dir(nb) / "settings.json"
        try:
            t = json.loads(read_whole(f)).get("title") if f.exists() else None
        except (OSError, ValueError, AttributeError):
            t = None
        if isinstance(t, str) and t.strip():
            return t
        if nb == "board":
            return "Claude 推送"
        folder = self.push_folder_title(nb, items)
        return f"推送 · {folder}" if folder else "推送"

    def board_index(self, nb="board"):
        f = self._board_dir(nb) / "index.json"
        return json.loads(read_whole(f)) if f.exists() else {"pages": []}

    def push_entry(self, nb, key):
        """推送本子里这一页（页的键；删掉的页也找）在 index.json 里的那一条；不是推送的页（插入的空白纸）、不是推送本子：None。"""
        if self.kind_of(nb) != "board" or not key:
            return None
        lay = self.layout_of(nb)
        e = next((x for x in lay.pages if x["key"] == key), None) or \
            next((h["entry"] for h in lay.hidden if h["entry"]["key"] == key), None)
        if not e or "board" not in e:
            return None
        pages_ = self.board_index(nb)["pages"]
        return pages_[e["board"]] if 0 <= e["board"] < len(pages_) else None

    @staticmethod
    def _pusher(p):
        by = p.get("by") if isinstance(p, dict) else None
        return by if isinstance(by, dict) and by.get("sid") else None

    def push_target(self, nb, key):
        """推送本子里这一页该发往的对话 {sid, label, cwd, …}：改发过的是改发到的那个，没改发过是推它的那个（2026-11-17 用户定：
        在哪一页上点「AI」就发回推这一页的对话）。不是推送的页、2026-11-17 以前推的没记是谁推的页：None（照整本的「这本发往」算）。"""
        p = self.push_entry(nb, key)
        by = self._pusher(p)
        if not by:
            return None
        to = p.get("to")
        return to if isinstance(to, dict) and to.get("sid") else by

    def page_to_map(self, nb):
        """推送本子里每张记了是谁推的页：{页的键: 改发到的对话（没改发过是 None）}，平板据此更新手上各页发往谁。"""
        if self.kind_of(nb) != "board":
            return {}
        lay, pages_ = self.layout_of(nb), self.board_index(nb)["pages"]
        out = {}
        for e in list(lay.pages) + [h["entry"] for h in lay.hidden]:
            p = pages_[e["board"]] if "board" in e and 0 <= e["board"] < len(pages_) else None
            if self._pusher(p):
                out[e["key"]] = p.get("to") if isinstance(p.get("to"), dict) else None
        return out

    def push_group_keys(self, nb, key):
        """推送本子里和眼前这一页（key）发往同一个对话的那些页的键：几页一起交时只带上这些（2026-11-17；别的对话推的页是给
        那个对话的，不跟着交给眼前这一页的对话）。记了是谁推的页按它发往的对话分（改发过的按改发到的）；插入的空白纸、
        没记是谁推的旧页算一组（照整本的「这本发往」）。不是推送本子、眼前这一页不在页序里：None（不分）。"""
        if self.kind_of(nb) != "board" or not key:
            return None
        lay, pages_ = self.layout_of(nb), self.board_index(nb)["pages"]

        def dest(e):
            p = pages_[e["board"]] if "board" in e and 0 <= e["board"] < len(pages_) else None
            by = self._pusher(p)
            if not by:
                return None
            to = p.get("to")
            return (to if isinstance(to, dict) and to.get("sid") else by)["sid"]
        here = next((e for e in lay.pages if e["key"] == key), None)
        if here is None:
            return None
        want = dest(here)
        return {e["key"] for e in lay.pages if dest(e) == want}

    def bind_page_target(self, nb, key, sid):
        """推送本子里，眼前这一页（页的键）所在的那一组改发到 sid 这个（连着的）对话。哪一组（2026-11-17 用户定）：
        这一页现在发往的对话还在——同一个对话推的那些页（用户在侧边栏里点「这本发往」主动换，或电脑上 /ink here）；
        不在了——这一本里所有原本也该发给那个不在了的对话的页（点「AI」时先问的那种）。
        每页另记一个「改发到」（to），「谁推的」（by）不改；改发到的就是推它的那个时去掉 to。
        返回那个对话；它不在了、这一页不是记了谁推的推送页：None。"""
        s = next((x for x in self.bridge.alive() if x["sid"] == sid), None)
        if not s:
            return None
        alive = {x["sid"] for x in self.bridge.alive()}
        t = {"sid": sid, "label": s["label"], "cwd": s["cwd"]}
        with self.file_lock:
            lay, idx = self.layout_of(nb), self.board_index(nb)
            pages_ = idx["pages"]
            here = None
            for e in list(lay.pages) + [h["entry"] for h in lay.hidden]:
                if e["key"] == key and "board" in e and 0 <= e["board"] < len(pages_):
                    here = pages_[e["board"]]
            by = self._pusher(here)
            if not by:
                return None
            now = here.get("to") if isinstance(here.get("to"), dict) and here["to"].get("sid") else by
            if now["sid"] in alive:  # 还在：同一个对话推的那些页
                group = [p for p in pages_ if (self._pusher(p) or {}).get("sid") == by["sid"]]
            else:  # 不在了：原本也该发给它的那些页
                group = [p for p in pages_ if self._pusher(p) and
                         ((p.get("to") if isinstance(p.get("to"), dict) and p["to"].get("sid") else p["by"])["sid"] == now["sid"])]
            changed = False
            for p in group:
                if p["by"]["sid"] == sid:
                    changed |= p.pop("to", None) is not None
                elif (p.get("to") or {}).get("sid") != sid:
                    p["to"] = dict(t)
                    changed = True
            if changed:
                write_whole(self._board_dir(nb) / "index.json", json.dumps(idx, ensure_ascii=False, indent=1))
        if changed:
            self.bridge.emit("target", nb=nb, target=self.nb_target(nb), pageTo=self.page_to_map(nb))
        return s

    def add_board_page(self, src, page_no=None, title=None, nb="board", by=None):
        """把一个文件变成推送本子 nb 里的一页：图片原样，PDF/SVG 等渲染成图，文本排成页。返回页码（0 起，index.json 里的第几条）。
        by：谁推的 {sid, label, cwd, ai}（2026-11-17 起推的页都记，连同推的时刻）。"""
        src = Path(src)
        if not src.is_file():
            raise ValueError(FILE_MISSING.format(path=src))  # 只有 bridge_show 用：给 AI 的那句
        if page_no is not None:  # 先验再用（下面拿 int() 换）：不对就回手写的话
            page_no = whole_number(page_no)
            if page_no is None:
                raise ValueError("page 要是一个整数（PDF、Word、PPT 的第几页，或者文本文件的第几段 70 行，从 1 数）")
        self._check_document_source(src)
        if fitz is None:
            raise ValueError("没有安装 PyMuPDF，不能推送页面")
        ext = src.suffix.lower()
        if ext in WORD_EXT | SLIDE_EXT:  # 先转成 PDF，再取那一页
            pdf = self.data / "cache" / (hashlib.sha1(f"{src}|{src.stat().st_mtime}".encode()).hexdigest()[:16] + ".pdf")
            if not pdf.exists():
                convert_to_pdf(src, pdf)
            label = title or (src.name if page_no in (None, 1) else f"{src.name} 第 {page_no} 页")
            return self.add_board_page(pdf, page_no, label, nb=nb, by=by)
        board = self._board_dir(nb)
        board.mkdir(parents=True, exist_ok=True)
        with self.file_lock, self.pdf_lock:
            idx = self.board_index(nb)
            n = len(idx["pages"])
            name = f"bg-{n:04d}.png"
            if ext in IMAGE_EXT:
                pix = fitz.Pixmap(str(src))
                if pix.alpha:
                    pix = fitz.Pixmap(pix, 0)
                if pix.n not in (1, 3):  # CMYK 等转成 RGB
                    pix = fitz.Pixmap(fitz.csRGB, pix)
                pix.save(board / name)
            elif ext in RENDER_EXT:
                doc = fitz.open(str(src))
                k = max(0, min(int(page_no or 1) - 1, len(doc) - 1))
                page = doc[k]
                zoom = RENDER_PX / max(1.0, page.rect.width)
                page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).save(board / name)
                doc.close()
            else:
                text = src.read_text("utf-8", errors="replace")
                lines = text.splitlines()
                start = max(0, int(page_no or 1) - 1) * 70
                doc = fitz.open()
                pg = doc.new_page(width=595, height=842)
                fit_board_text(pg, fitz.Rect(40, 40, 555, 802), f"{src.name}  第 {start + 1} 行起", lines[start:start + 70])
                pg.get_pixmap(matrix=fitz.Matrix(RENDER_PX / 595, RENDER_PX / 595), alpha=False).save(board / name)
                doc.close()
            pix = fitz.Pixmap(str(board / name))
            h = round(PAGE_W * pix.height / pix.width, 1)
            label = title or (src.name if page_no in (None, 1) else f"{src.name} 第 {page_no} 页")
            entry = {"title": label, "file": name, "h": h, "src": str(src)}
            if by:
                entry.update(by=dict(by), t=datetime.now().isoformat(timespec="seconds"))
            idx["pages"].append(entry)
            write_whole(board / "index.json", json.dumps(idx, ensure_ascii=False, indent=1))
        return n

    # -- 导入的文档记着原文件：原文件改了可以原地更新（笔迹保留），并和旧版对比

    def sources(self):
        f = self.books / "_sources.json"
        return json.loads(read_whole(f)) if f.exists() else {}

    def set_source(self, name, src, **extra):
        """记下（或更新）这本的原文件；原文件没换时保留 Zotero 信息和存回时间，extra 另外记上。
        t 是记下的时刻（Claude 原地更新时据此看「上次导入之后有没有先备份」，见 import_remind）。"""
        s = self.sources()
        st = Path(src).stat()
        old, path = s.get(name) or {}, str(Path(src).resolve())
        keep = {k: old[k] for k in ("zotero", "saved", "owner") if k in old and old.get("src", "").lower() == path.lower()}
        s[name] = {"src": path, "mtime": st.st_mtime, "size": st.st_size, "t": datetime.now().isoformat(timespec="seconds"),
                   **keep, **extra}
        write_whole(self.books / "_sources.json", json.dumps(s, ensure_ascii=False, indent=1))

    def pdf_owners(self, src):
        """（这台电脑上存回过 PDF 的本子的归属标记, 这个文件是不是在改版前存回过）：导入时据此去掉自己写的批注。"""
        want = str(Path(src).resolve()).lower()
        s = self.sources().values()
        owners = {v["owner"] for v in s if v.get("owner")}
        legacy = any(v.get("saved") and not v.get("owner") and v.get("src", "").lower() == want for v in s)
        return owners, legacy

    def unplaced(self, nb):
        """{页序号: 条数}：Claude 写回、还在排队等平板排版落下的批注（平板没打开过那一页）。"""
        out = {}
        for i, e in enumerate(self.layout_of(nb).pages):
            f = self._key_file(nb, e["key"], ".pending.json")
            if f.exists():
                try:
                    n = sum(len(x.get("items") or []) for x in self.read_pending(f))
                except (FileNotFoundError, ValueError):  # 没加锁：看的时候在、读的时候刚被取走
                    continue
                if n:
                    out[i] = n
        return out

    def book_of_source(self, src, shared_first=False):
        """这个原文件导入成了哪本（书名），没有返回 None。

        shared_first（Claude 一侧用）：同一个原文件导入成了几本时，先挑不是「只在本地」的那本；只有只在本地的，照样返回它，
        由调用的地方拦下（ensure_writable）。"""
        want = str(Path(src).resolve()).lower()
        hits = [name for name, info in self.sources().items() if info["src"].lower() == want and (self.books / name).is_file()]
        if shared_first:
            hits.sort(key=lambda name: self.is_local("book:" + name))  # 稳定排序：同类里还是原来的先后
        return hits[0] if hits else None

    def similar_book(self, src):
        """名字只差版本号之类的旧本子（如 …_v47_修改6.pptx 和 …_v47_修改7.pptx），用来提示「替换旧版」。
        只找比它旧的：不会建议用较早的版本去替换较新的。"""
        src = Path(src)
        try:
            mtime = src.stat().st_mtime
        except OSError:
            return None
        # 同一系列（v47、v48……）都够像时，替换其中最新的那本（一样新就取名字更像、排在后面的）
        best, key = None, None
        for name, info in self.sources().items():
            old = Path(info["src"])
            if old.suffix.lower() != src.suffix.lower() or not (self.books / name).is_file() or info["mtime"] > mtime:
                continue
            s = name_similarity(old.stem, src.stem)
            if s > 0.75 and old.resolve() != src.resolve() and (key is None or (info["mtime"], s, name) > key):
                best, key = name, (info["mtime"], s, name)
        return best

    def adopt_source(self, src):
        """以前导入、没记原文件的本子：碰到同名的文件就认它做原文件（导入后才改过的，仍算「原文件改过了」）。"""
        src = Path(src)
        name = f"{src.stem}.pdf"
        if name in self.sources() or not (self.books / name).is_file() or src.suffix.lower() == ".pdf" and src.parent == self.books:
            return None
        st = src.stat()
        s = self.sources()
        s[name] = {"src": str(src.resolve()), "mtime": min(st.st_mtime, (self.books / name).stat().st_mtime), "size": st.st_size}
        write_whole(self.books / "_sources.json", json.dumps(s, ensure_ascii=False, indent=1))
        return name

    def source_changed(self, name):
        info = self.sources().get(name)
        if not info:
            return False
        p = Path(info["src"])
        try:
            st = p.stat()
        except OSError:
            return False
        return abs(st.st_mtime - info["mtime"]) > 1 or st.st_size != info["size"]

    def set_doc_info(self, nb, hidden):
        (self._nb_dir(nb) / "doc.json").write_text(json.dumps({"converter": CONVERTER, "hidden": hidden}), "utf-8")

    def doc_info(self, nb):
        f = self._nb_dir(nb) / "doc.json"
        return json.loads(f.read_text("utf-8")) if f.exists() else None

    def kept_original(self, name):
        """导入时另存在 books/_原件/ 的原件（同名导入第二次的「… (2).pdf」也认），没有返回 None。"""
        stem = re.sub(r" \(\d+\)$", "", Path(name).stem)
        found = sorted(p for p in (self.books / "_原件").glob("*") if p.stem == stem and p.is_file())
        return found[0] if found else None

    def original_of(self, name):
        """这本书的原文件：记下的原文件还在就用它，否则用导入时另存的原件。"""
        info = self.sources().get(name)
        if info and Path(info["src"]).is_file():
            return Path(info["src"])
        return self.kept_original(name)

    def hidden_missing(self, nb):
        """以前转换的 PPT 漏掉了隐藏页：返回原文件里隐藏页的张数（新方式转换过的、不是 PPT 的为 0）。"""
        info = self.doc_info(nb)
        src = self.original_of(nb[5:])
        if (info and info.get("converter", 0) >= CONVERTER) or not src or src.suffix.lower() != ".pptx":
            return 0
        key = (str(src), src.stat().st_mtime)
        if key not in self._hidden_cache:
            self._hidden_cache[key] = len(pptx_hidden(src))
        return self._hidden_cache[key]

    def changes(self, nb):
        f = self._nb_dir(nb) / "changes.json"
        return json.loads(f.read_text("utf-8")) if f.exists() else None

    def _archive_pdf(self, name, folder, data):
        """把换下来的那一版 PDF 另存进 books/_旧版/，返回（这一版的编号, 路径）。编号平时是「日期-时分秒」；这个编号的旧版 PDF 或
        移走的笔迹（removed-<编号>-page-…）已经有了（同一秒内又换了一次），后面加 -r0001、-r0002……，不覆盖。这本换过的版本里
        用过的编号也避开：同一秒换版又改了名的，PDF 不撞名、编号却一样，撤回时会分不清归档的字是哪一次的。
        调用方拿着 file_lock 和 page_lock。"""
        base = datetime.now().strftime("%Y%m%d-%H%M%S")
        olddir = self.books / "_旧版"
        olddir.mkdir(exist_ok=True)
        # 换书名、搬过旧 PDF 后也可能还留有 removed 文件，同一版的待落下文件沿用这个号。
        used = {p.name.lower().partition("-page-")[0] for p in folder.iterdir()
                if p.name.lower().startswith(f"removed-{base}-")}
        used |= {f"removed-{m.group(1)}" for h in self.book_updates("book:" + name) if (m := OLD_PDF_RE.search(str(h.get("old_pdf") or "")))}
        serial = 0
        while True:
            stamp = base if not serial else f"{base}-r{serial:04d}"
            serial += 1
            if f"removed-{stamp}" in used:
                continue
            path = olddir / f"{Path(name).stem}.{stamp}.pdf"
            try:
                handle = path.open("xb")
            except FileExistsError:
                continue
            try:
                with handle:
                    handle.write(data)
            except Exception:  # 写到一半出错（盘满……）：半截的不留，免得以后当成那一版
                handle.close()
                path.unlink(missing_ok=True)
                raise
            return stamp, path

    # -- 撤回一次修改（2026-12-30，暂定）：把一本书换过的版本看成一串 V0 → V1 → … → Vn（Vk 是第 k 次更新换下来的旧版 PDF，Vn 是手上
    #    这份），撤回写回来的这份和其中哪一版逐页一样，就沿 history.json 记着的新旧页对照（map）找每一页现在在哪；中途没了的页，
    #    那一次归档的 removed-… 放回它原来那一页。认不出是哪一版的照普通换版按内容重新对齐，绝不按页码猜。不加任何存盘字段

    def _editions(self, nb, last=None):
        """这本书的各版：(每次更新 [{map, pdf, stamp, key, no}], same(j, k) 第 j 版和第 k 版是不是逐页一样,
        same_page(j, i, k, p) 第 j 版第 i 页和第 k 版第 p 页是不是一样)。最后一版是手上这份。stamp 是能认归档的编号（记过两次的是 None），no 是原样的编号。
        last：再多一版（撤回写回来的那份的内容），算第 n+1 版。同一个旧版 PDF 路径记过两次的（以前同一秒换两次版会互相盖掉）：
        文件是后一次的，前一次那版不认；归档的字分不清是哪一次的，两次的都不动。"""
        updates = self.book_updates(nb)
        steps, names = [], [str(h.get("old_pdf") or "") for h in updates]
        nos = [m.group(1) if m else None for m in map(OLD_PDF_RE.search, names)]
        for k, h in enumerate(updates):
            f, name = Path(names[k]) if names[k] else None, Path(names[k]).name
            if f and not f.is_file():
                f = self.books / "_旧版" / name
            steps.append({"map": h.get("map") if isinstance(h.get("map"), list) else None, "key": names[k],
                          "pdf": f if f and names[k] not in names[k + 1:] and f.is_file() else None,
                          "stamp": nos[k] if nos.count(nos[k]) == 1 else None, "no": nos[k]})
        n, datas, known = len(steps), {}, {}

        def data(k):
            if k not in datas:
                f = steps[k]["pdf"] if k < n else self.book_path(nb[5:]) if k == n else None
                try:
                    datas[k] = last if k == n + 1 else f.read_bytes() if f else None
                except OSError:
                    datas[k] = None
            return datas[k]

        def same(j, k):
            j, k = min(j, k), max(j, k)
            if (j, k) not in known:
                known[j, k] = j == k or self._same_pages(data(j), data(k))
            return known[j, k]

        def same_page(j, i, k, p):
            a, b = data(j), data(k)
            if a is None or b is None:
                return False
            try:
                with self.pdf_lock, fitz.open(stream=a, filetype="pdf") as da, fitz.open(stream=b, filetype="pdf") as db:
                    return self._page_mark(da, hashlib.sha1(a).hexdigest(), i) == self._page_mark(db, hashlib.sha1(b).hexdigest(), p)
            except Exception as e:  # noqa: BLE001 - 同 _same_pages：认不出当不一样
                print(f"[撤回] 比较两页时出错，当作不一样：{type(e).__name__}")
                return False
        return steps, same, same_page

    def _same_pages(self, a, b):
        """两份 PDF（字节）是不是逐页一样（versions.page_mark）。打不开的、没有的：不一样。"""
        if a is None or b is None:
            return False
        if a == b:
            return True
        try:
            with self.pdf_lock, fitz.open(stream=a, filetype="pdf") as da, fitz.open(stream=b, filetype="pdf") as db:
                if [tuple(round(x) for x in p.rect) for p in da] != [tuple(round(x) for x in p.rect) for p in db]:
                    return False
                ha, hb = hashlib.sha1(a).hexdigest(), hashlib.sha1(b).hexdigest()
                return all(self._page_mark(da, ha, i) == self._page_mark(db, hb, i) for i in range(len(da)))
        except Exception as e:  # noqa: BLE001 - 认不出就照没认出办（重新对齐），不挡撤回、存页
            print(f"[撤回] 比较两版时出错，当作不一样：{type(e).__name__}")
            return False

    def _page_mark(self, doc, sha, i):
        """第 i 页的指纹；只在内存里记最近用过的 2000 页。调用方拿着 pdf_lock。"""
        k = (sha, i)
        if k not in self._marks:
            self._marks[k] = versions.page_mark(doc[i])
            while len(self._marks) > 2000:
                self._marks.popitem(last=False)
        self._marks.move_to_end(k)
        return self._marks[k]

    def _walk_page(self, d, steps, same, k, i):
        """第 k 版的第 i 页，沿各次更新的新旧页对照走到手上这一版：(现在是第几页或 None, 路上没了的几处 [(第几次更新, 那时第几页)])。
        在某一次没了的：后来又有一版和它在世时的某一版逐页一样，那一次归档的字也已经不在归档里（撤回时放回去了，或那一页本来没字），
        就从那一版的同一页接着走；归档还在的不接（那一页后来是另起的一页，不是它）。"""
        at, path, gone = i, [(k, i)], []
        while k < len(steps):
            m = steps[k]["map"]
            if m is None:
                return None, gone
            if at in m:
                k, at = k + 1, m.index(at)
            else:
                gone.append((k, at))
                stamp = steps[k]["stamp"]
                if stamp is None or self._archived(d, stamp, at):
                    return None, gone
                hit = next(((x, p) for x in range(k + 1, len(steps) + 1) for j, p in reversed(path) if same(j, x)), None)
                if hit is None:
                    return None, gone
                k, at = hit
            path.append((k, at))
        return at, gone

    @staticmethod
    def _archived(d, stamp, i):
        """第 i 页在编号 stamp 那次更新里归档的文件（笔迹 .json、待落下的 .pending.json……）：[(文件, 后缀)]，笔迹排最后。"""
        head = f"removed-{stamp}-page-{i:04d}"
        out = [(f, f.name[len(head):]) for f in d.glob(head + ".*") if f.suffix == ".json"]
        return sorted(out, key=lambda x: (x[1] == ".json", x[1]))

    @staticmethod
    def _archived_pages(d, no):
        """编号 no 那次更新归档了哪几页的笔迹（那时的页号）。"""
        head = f"removed-{no}-page-"
        return sorted(int(f.name[len(head):-5]) for f in d.glob(head + "????.json"))

    def key_back(self, nb, key, gen):
        """key_now 换不过来时再试一次：那一页在某次更新里没了、后来撤回又回来了的，返回它现在的键；不是的返回 None。
        只给平板存页、找页用（离线时写在那一页上的字，撤回以后才存上来）；AI 的回写照旧按 key_now。
        中间断过，所以比一直跟着走的严：现在那一页要和它原来那一页画出来一样，后来又改过的不认（照旧另存，不放到不像的页上）。"""
        ups = self.book_updates(nb)
        if not re.fullmatch(r"p\d{4}", str(key)) or not 0 <= gen < len(ups):
            return None
        steps, same, same_page = self._editions(nb)
        at, _ = self._walk_page(self._nb_dir(nb), steps, same, gen, int(key[1:]))
        return None if at is None or not same_page(gen, int(key[1:]), len(steps), at) else f"p{at:04d}"

    def _undo_plan(self, nb, new_bytes):
        """撤回写回来的这份（new_bytes）怎么接着放：(新旧页对照, {新页号: [(编号, 旧版 PDF, 那时第几页)]} 要放回的归档，近的在前,
        路上哪几次更新的归档分不清是谁的、没法放回：那时的页号)。
        认不出是哪一版的返回 None：照普通换版重新对齐。"""
        steps, same, _ = self._editions(nb, new_bytes)
        n, d = len(steps), self._nb_dir(nb)
        hits = [g for g in range(n, max(-1, n - UNDO_LOOK), -1) if same(g, n + 1)]
        if not hits:
            return None
        cur = self.book_path(nb[5:]).read_bytes()
        with self.pdf_lock, fitz.open(stream=new_bytes, filetype="pdf") as new, \
                fitz.open(stream=cur, filetype="pdf") as now:
            if hits[0] == n:  # 手上这份本来就是它（那次修改没导入过）：各页不动
                return list(range(len(new))), {}, []
            mapping, back = [], {}
            for i in range(len(new)):
                at, gone = self._walk_page(d, steps, same, hits[0], i)
                if at is not None and (at in mapping or at >= len(now)):
                    at = None
                mapping.append(at)
                if at is None:
                    for g in hits[1:]:
                        gone += self._walk_page(d, steps, same, g, i)[1]
                    found = [(k, p) for k, p in sorted(set(gone), reverse=True)
                             if steps[k]["stamp"] and self._archived(d, steps[k]["stamp"], p)]
                    if found:
                        back[i] = [(steps[k]["stamp"], steps[k]["key"], p) for k, p in found]
            # 没有归档可放、手上又正好有一页内容和它一样（两边都只此一页）：就是它，改版期间写在那一页上的字跟着走
            left = [j for j in range(len(now)) if j not in mapping]
            if left and any(at is None and i not in back for i, at in enumerate(mapping)):
                ha, hb = hashlib.sha1(new_bytes).hexdigest(), hashlib.sha1(cur).hexdigest()
                a = [self._page_mark(new, ha, i) for i in range(len(new))]
                b = [self._page_mark(now, hb, j) for j in range(len(now))]
                for i, at in enumerate(mapping):
                    if at is None and i not in back and a.count(a[i]) == 1 and b.count(a[i]) == 1 and b.index(a[i]) in left:
                        mapping[i] = b.index(a[i])
        lost, broken, found = set(), False, {(x[0], x[2]) for olds in back.values() for x in olds}
        for s in steps[hits[0]:]:  # 编号记过两次的、没记对照的，和没记对照那次以后的：走不到，分不清是谁的
            broken = broken or s["map"] is None
            if s["no"] and (broken or s["stamp"] is None):
                lost |= {p for p in self._archived_pages(d, s["no"]) if (s["stamp"], p) not in found}
        return mapping, back, sorted(lost)

    def _put_back(self, nb, d, back):
        """撤回的最后一步：把归档的字（连同待落下的回答）挪回它原来那一页。调用方拿着 file_lock、page_lock，书已经换好、对照已经记下。
        那一页已经有文件的不放（不覆盖、不合并）；哪一页挪到一半出错就挪回归档，不影响别的页、不往外抛。
        返回 (放回了的 {新页号: 上面有没有字}, 还有归档没放回的新页号)。"""
        done, left = {}, []
        for i, olds in sorted(back.items()):
            for stamp, key, p in olds:
                files, moved = self._archived(d, stamp, p), []
                if not files:
                    continue
                if any(d.glob(f"page-{i:04d}.*")):
                    left.append(i)
                    break
                try:
                    for f, suffix in files:
                        to = d / f"page-{i:04d}{suffix}"
                        os.replace(f, to)
                        moved.append((f, to))
                    f = d / f"page-{i:04d}.json"
                    page = json.loads(f.read_text("utf-8")) if f.exists() else {}
                    has = bool(pages.has_ink(page) or page.get("ai"))
                    self._seen_back(nb, i, page, (key, p))
                except Exception as e:  # noqa: BLE001 - 「看到哪一笔」没记上的也算没放回：放回了又没记，旧字会当成新写的再交一遍
                    print(f"[撤回] 第 {i + 1} 页另存的手写没放回（{type(e).__name__}），还留在归档里", flush=True)
                    if len(moved) == len(files) and not self._move_back(*reversed(moved[-1])):
                        done[i] = True  # 笔迹退不回归档：那就是放回了，照实说
                        break
                    for f, to in reversed(moved[:-1] if len(moved) == len(files) else moved):
                        self._move_back(to, f)
                    left.append(i)
                    break
                done[i] = has
        return done, left

    @staticmethod
    def _move_back(a, b):
        """改了名的文件改回去。被别的程序短暂开着的等一下再试；还是不行、或 b 那里还有文件（前一个没能挪开），
        只记一行，文件留在 a 这个名字下：绝不盖掉 b 那份，它可能是唯一一份字。返回改回去了没有。"""
        for wait in (0.05, 0.2, 0):
            try:
                if Path(b).exists():
                    raise FileExistsError(str(b))
                os.replace(a, b)
                return True
            except OSError as e:
                if wait and isinstance(e, PermissionError):
                    time.sleep(wait)
                    continue
                print(f"[换版] {Path(a).name} 没能改回 {Path(b).name}：{type(e).__name__}", flush=True)
                return False

    def _roll_back(self, renamed):
        """换版中途出错，把挪过的笔迹文件都改回原名。有一个被别的程序占着、改不了名的，后面几页就会错位（底稿是旧版，字在别的页的
        文件里，平板再存一次就盖掉了）：先把每份内容读进内存，改完名一份份对，不对的直接写内容（占着不让改名的，多半还让写）。
        先补空着的名字、再改被占的；有一份没写成就不再去盖别的，那几份留在原处。"""
        now = {}  # 现在的名字 -> 原来的名字
        for a, b in renamed:
            now[b] = now.pop(a, a)
        texts = {}
        for f, orig in now.items():
            try:
                texts[orig] = (f, f.read_bytes())
            except OSError as e:
                print(f"[换版] {f.name} 读不出来：{type(e).__name__}", flush=True)
        if all([self._move_back(b, a) for a, b in reversed(renamed)]):
            return
        safe = len(texts) == len(now)
        for orig, (f, data) in sorted(texts.items(), key=lambda x: x[0].exists()):
            try:
                if orig.exists() and (orig.read_bytes() == data or not safe):
                    continue
                orig.write_bytes(data)
            except OSError as e:
                safe = False
                print(f"[换版] {orig.name} 没能写回原样：{type(e).__name__}", flush=True)
        for f in {x for pair in renamed for x in pair} - set(texts) if safe else ():  # 都写回了：挪到一半的名字下多出来的那份不要了
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass

    def _waiting_subs(self, nb):
        """这本各页还排着的单页投递：{页的键: [(哪张表, 投递编号, 记录)]}（换版没了的页，撤回时照它重新认，_seen_back）。"""
        out, b = {}, self.bridge
        with b.cond:
            for table in ("single_pages", "seen_undo"):
                for sub, rec in getattr(b, table).items():
                    if isinstance(rec, dict) and isinstance(rec.get("nb"), str) and self.current_nb(rec["nb"]) == nb:
                        out.setdefault(rec.get("key"), []).append((table, sub, dict(rec)))
        return out

    def _seen_back(self, nb, i, page, gone):
        """放回来的第 i 页，各对话看到哪一笔为止也补回去，不然下次点「AI」整页旧字又当成新写的交一遍。那次更新丢掉的记在内存里
        （_gone_seen），原样补；服务重启过、内存里没有了的，用这一页自己记着的「交到哪一刻」（lastSent，和还没合进页面的 lsent），
        算在这本发往的对话名下（它没看过这本的话，算在最近看过的那个名下）。"""
        by, key = self._seen_by(nb), f"p{i:04d}"
        kept = self._gone_seen.get(gone)
        had = kept and kept["seen"]
        if kept is None:
            queued = [e.get("lsent") for e in self.pending_entries(nb, key) if isinstance(e, dict)]
            t = max([x for x in [page.get("lastSent"), *queued] if isinstance(x, (int, float)) and not isinstance(x, bool)], default=0)
            sid = (self.nb_target(nb) or {}).get("sid")
            if sid not in by:
                sid = max(by, key=lambda s: max(by[s].values(), default=0), default=sid)
            had = {sid: t} if t and sid else {}
        if had:
            for sid, t in had.items():
                own = by.setdefault(sid, {})
                own[key] = max(own.get(key, 0), t)
            write_whole(self._seen_file(nb), json.dumps({"by": by}))
        self._gone_seen.pop(gone, None)
        # 那一页还没被取走的单页投递，也重新认这一页：再交时顶掉旧稿，AI 不会收到同一页的两份
        b = self.bridge
        with b.cond:
            waiting = {sub for q in b.queues.values() for sub in q}
            for table, sub, rec in (kept or {}).get("subs", []):
                if sub in waiting:
                    getattr(b, table).setdefault(sub, dict(rec, nb=nb, key=key))

    def _move_saves(self, old_dir, new_dir):
        """书改了名，本子目录跟着搬：按路径记着的存盘序号、合并过的版本号也搬过去，不然改名以前发出、改名以后才到的旧存盘
        认不出是旧的，会盖掉后写的字。新目录名下原来记的（以前用过这个名字的另一本）不要了。"""
        for table, path, rekey in ((self.save_seq, lambda k: k[1], lambda k, f: (k[0], f)), (self.merged_at, lambda k: k, lambda k, f: f)):
            for k in [k for k in list(table) if Path(path(k)).parent == new_dir]:
                table.pop(k)
            for k in [k for k in list(table) if Path(path(k)).parent == old_dir]:
                table[rekey(k, str(new_dir / Path(path(k)).name))] = table.pop(k)

    def _rekey_saves(self, d, mapping):
        """换版后，存盘序号、最近合并过的版本号（按笔迹文件的路径记在内存里）跟着页走：不挪的话，别的页占过这个文件名、
        序号又更大时，晚到的存盘会被当成「先发出的旧份」不写。"""
        olds = {str(d / f"page-{i:04d}.json"): str(d / f"page-{j:04d}.json") for j, i in enumerate(mapping) if i is not None}
        head = str(d / "page-")
        for table, path, rekey in ((self.save_seq, lambda k: k[1], lambda k, f: (k[0], f)), (self.merged_at, lambda k: k, lambda k, f: f)):
            hit = [(k, table.pop(k)) for k in list(table) if path(k).startswith(head)]
            table.update({rekey(k, olds[path(k)]): v for k, v in hit if path(k) in olds})

    def update_document(self, nb, src=None, edit=None, undo=False):
        """用原文件（或另给的新文件）的新版本原地替换一本书：页按内容对齐，手写跟着对应的页走；
        旧版留在 books/_旧版/，每页改动的区域记在 changes.json 里供平板对比。返回改动摘要。

        换成另一个文件（如 v48 → v50）时，本子原来是按原文件命名的，就跟着改名。
        edit：这次换新版是 Claude 改完文件后导入的那一次修改（data/edits.json 里的 eid），记进 changes.json，
        平板上这一页的提示条据此出「撤回这次修改」；并记下这时文件内容的 SHA-256（撤回时看那之后又改过没有）。
        undo：这次是平板上撤回之后换回去的（提示条上写「再往回撤一次」）：认得出是回到哪一版的，照记录把各页反着放、
        那次归档的字放回原来那一页（_undo_plan、_put_back）；认不出的照普通换版重新对齐。
        挪笔迹、换书、写记录这一整段中途出错，已经做了的退回去再抛（2026-12-30）。
        """
        if not nb.startswith("book:"):
            raise ValueError("只有导入的文档能更新")
        name = nb[5:]
        dest = self.book_path(name)
        info = self.sources().get(name)
        src = Path(src) if src else self.original_of(name)  # 没记原文件、原文件不在了：用导入时另存的原件
        if not src or not src.is_file():
            raise ValueError("找不到这本的原文件（只有从电脑上的文件导入的才能更新）")
        self._check_document_source(src)
        # 撤回时电脑上的文件回去了、这本没换成（_undo_retry 记着那时文件的内容），用户照提示点「更新这本」：接着当撤回办
        undo = undo or (name in self._undo_retry and self._undo_retry[name] == file_sha(src))
        kept_copy = src.parent.resolve() == (self.books / "_原件").resolve()
        other_file = not info or Path(info["src"]).resolve() != src.resolve()
        named_after_source = not info or Path(info["src"]).stem == Path(name).stem
        rename = other_file and named_after_source and src.stem != Path(name).stem \
            and not (self.books / f"{src.stem}.pdf").exists()
        tmp = self.data / "cache" / f"update-{uuid.uuid4().hex[:8]}.pdf"
        # 这次更新以前这本更新过几次（follow_update 给平板报的位置记上它）。转换以前就记：转换那几秒里别处换过版（比如另一台撤回了），
        # 手上转好的已经是旧的，下面拿到锁时不换
        gen_before = self.book_gen(nb)
        hidden = convert_to_pdf(src, tmp, *self.pdf_owners(src))
        old_bytes, new_bytes = dest.read_bytes(), tmp.read_bytes()
        plan = self._undo_plan(nb, new_bytes) if undo else None
        with self.pdf_lock:
            mapping, pages_info, removed = versions.compare(old_bytes, new_bytes, plan and plan[0], strict=undo)
        d = self._nb_dir(nb)
        # 也拿着存页那把锁（2026-11-17）：挪笔迹文件、换页的键、记新旧页对照这一整段做完以前，平板存页的等着；
        # 等完再存，按 history.json 里这一次的 map 把更新以前的键换成新键（put_page）。两把锁的先后：file_lock 在外、
        # page_lock 在里；没有哪里拿着 page_lock 再去拿 file_lock，不会互相等死
        with self.file_lock, self.page_lock:
            if self.book_gen(nb) != gen_before or dest.read_bytes() != old_bytes:  # 对照是拿锁以前算的：这中间别处又换过版
                tmp.unlink(missing_ok=True)
                raise ValueError("这本刚在别处更新过，请再试一次")
            self.mark_changed()  # 从这里起动书和笔迹文件：之后再出错，经 /bridge/* 的回话带 unsure
            stamp, old_pdf = self._archive_pdf(name, d, old_bytes)
            lay = self.layout_of(nb)  # 这时 dest 还是旧版，按旧版页数读
            files = [d / x for x in ("seen.json", "changes.json", "history.json", "doc.json")] + [lay.path, self._owed_file()]
            seen_before, steps = self._seen_by(nb), self._editions(nb)[0] if undo and not plan else []
            last_step = steps[-1] if steps and steps[-1]["no"] else None
            before, renamed = {f: f.read_bytes() if f.exists() else None for f in files}, []

            def move(a, b):
                os.replace(a, b)
                renamed.append((a, b))
            try:
                # 先把旧页的笔迹文件挪到临时名，再按对齐表放回新页号，避免互相覆盖
                moved = {}
                for f in list(d.glob("page-*.json")):
                    i = int(f.name[5:9])
                    tmpf = d / f"move-{stamp}-{f.name}"
                    move(f, tmpf)
                    moved.setdefault(i, []).append((tmpf, f.name[9:]))
                for j, i in enumerate(mapping):
                    for tmpf, suffix in moved.pop(i, []) if i is not None else []:
                        move(tmpf, d / f"page-{j:04d}{suffix}")
                kept = []
                for i, files in moved.items():  # 新版里没有的页：有笔迹就另存，不删
                    for tmpf, suffix in files:
                        keep = d / f"removed-{stamp}-page-{i:04d}{suffix}"
                        move(tmpf, keep)
                        if suffix == ".json":
                            kept.append(i)
                def remap(seen):
                    out = {k: v for k, v in seen.items() if not k.startswith("p")}  # 空白纸的键不变
                    out.update({f"p{j:04d}": seen[f"p{i:04d}"] for j, i in enumerate(mapping) if i is not None and f"p{i:04d}" in seen})
                    return out
                (d / "seen.json").write_text(json.dumps({"by": {sid: remap(v) for sid, v in seen_before.items()}}), "utf-8")
                lay.remap_pdf(mapping, len(mapping))  # 挪过页序的书保留用户排的先后，没挪过的跟原文件（2026-11-17）
                lay.save()
                os.replace(tmp, dest)
                self._docs = {k: v for k, v in self._docs.items() if k[0] != name}
                to_title = src.stem if rename else Path(name).stem
                ch = {"t": datetime.now().isoformat(timespec="seconds"), "src": str(src), "old_pdf": str(old_pdf),
                      "from": Path(name).stem, "to": to_title,
                      "pages": {str(j): p for j, p in pages_info.items()}, "removed": removed, "removed_with_ink": sorted(kept),
                      "edit": edit, "undo": bool(undo)}
                (d / "changes.json").write_text(json.dumps(ch, ensure_ascii=False, indent=1), "utf-8")
                hist_f = d / "history.json"
                hist = json.loads(hist_f.read_text("utf-8")) if hist_f.exists() else []
                # map：新版第 j 页是旧版第几页（没有对应的是 None）；平板拿着更新以前的页来存时按它换键（key_now）
                hist.append({"t": ch["t"], "from": ch["from"], "to": to_title, "old_pdf": str(old_pdf), "src": str(src),
                             "map": list(mapping)})
                hist_f.write_text(json.dumps(hist, ensure_ascii=False, indent=1), "utf-8")
                (d / "doc.json").write_text(json.dumps({"converter": CONVERTER, "hidden": hidden}), "utf-8")
                subs = self._waiting_subs(nb)
                withdrawn, dirty = self.follow_update(nb, mapping, gen_before)  # 按键记着的别的几样跟着换（2026-12-20 C19）
            except BaseException:
                # 中途出错（多半是哪个文件正被别的程序开着）：笔迹倒着改回原名、几份记录和书写回原样，再抛。退不回去的只记一行
                self._roll_back(renamed)
                for f, data in [*before.items(), (dest, old_bytes)]:
                    try:
                        if data is None:
                            f.unlink(missing_ok=True)
                        elif not f.exists() or f.read_bytes() != data:
                            f.write_bytes(data)
                    except OSError as e:
                        print(f"[换版] {f.name} 没能写回原样：{type(e).__name__}", flush=True)
                self._docs = {k: v for k, v in self._docs.items() if k[0] != name}
                raise
            # 从这里起不再抛错
            by = {sid: {k: t for k, t in v.items() if k.startswith("p")} for sid, v in seen_before.items()}
            for i in kept:  # 没了、归档了字的页：各对话看到哪一笔为止只在内存里留着，撤回放回那一页时补（_seen_back）
                self._gone_seen[str(old_pdf), i] = {"seen": {sid: v[f"p{i:04d}"] for sid, v in by.items() if f"p{i:04d}" in v},
                                                    "subs": subs.get(f"p{i:04d}", [])}
            while len(self._gone_seen) > self.OP_KEEP:
                self._gone_seen.popitem(last=False)
            self._rekey_saves(d, mapping)
            self._undo_retry.pop(name, None)
            ink = None
            if undo:
                ink = dict(zip(("back", "left"), self._put_back(nb, d, plan[1] if plan else {})))
                dirty = dirty or bool(ink["back"])
                if not plan and last_step:  # 没认出回到哪一版：上次更新归档的字一样都没放回，说清是哪几页
                    ink["old"] = self._archived_pages(d, last_step["no"])
                elif plan:
                    ink["old"] = plan[2]
        self.withdraw_gone_confirms(withdrawn)
        if dirty:
            self.bridge.persist()
        if rename:
            nb = self.rename_book(name, f"{src.stem}.pdf")
            name = nb[5:]
        if not kept_copy:  # 另存的原件不当作原文件记下，以免把真正的原文件盖掉
            self.set_source(name, src)
        if edit:  # 改完导入的这一刻文件是什么样：之后撤回时据此判断「那次修改之后又改过没有」
            try:
                self.change_edit(edit, post=file_sha(src), book="book:" + name)
            except OSError:
                pass
        # 新旧两个原文件的「新文件」提示都不用再显示了
        self.dismiss_offers_for([src] + ([Path(info["src"])] if info else []))
        return self.change_summary(nb, ink)

    def pdf_source(self, name):
        """原文件是 PDF 而且还在：返回它的路径（「存回 PDF」写进这个文件），否则 None。"""
        info = self.sources().get(name)
        p = Path(info["src"]) if info else None
        return p if p and p.suffix.lower() == ".pdf" and p.is_file() else None

    def save_pdf(self, nb):
        """侧边栏里「存回 PDF」：把这本书上的手写和 Claude 的批注写进原 PDF（再存时替换上次写的）。写之前先备份
        （和改文件同一个备份文件夹，2026-11-14 起；以前 data/backups 里的旧备份留着不动），备份没做成就不写；
        存完能在平板上撤回（undo 为真）。

        只写文档页上的：插入的空白页上的组数记在 blank 里。返回 pdfsave.save 的统计，加上 file、name、blank、undo。
        """
        if not nb.startswith("book:"):
            raise ValueError("只有导入的 PDF 能存回")
        name = nb[5:]
        self.book_path(name)
        src = self.pdf_source(name)
        if src is None:
            raise ValueError("这本不是从电脑上的 PDF 导入的，没有可以存回的原文件")
        if self.source_changed(name):
            raise ValueError("原文件在导入后改过：先更新这本，再存回")
        items, blank = [], 0
        with self.file_lock:
            for e in self.layout_of(nb).pages:
                f = self._key_file(nb, e["key"])
                if not f.exists():
                    continue
                page = json.loads(read_whole(f))
                if "pdf" in e:
                    items.append((e["pdf"], page))
                else:
                    blank += len(pages.group_strokes(pages.ink(page)))
        info = self.sources().get(name) or {}
        owner = info.get("owner") or uuid.uuid4().hex[:16]
        legacy = bool(info.get("saved")) and not info.get("owner")  # 改版前存回过：那时写的批注没带归属，这次一起换掉
        with self.edit_lock, self.pdf_lock:
            res = pdfsave.save(src, items, self.keeper, self.data / "cache", owner=owner, legacy=legacy)
        self.set_source(name, src, saved=datetime.now().isoformat(timespec="seconds"), owner=owner)
        kept = res.pop("kept", None)
        if kept:  # 记下这一次存回（撤回时知道是存回、不用重新转换，也知道之后又改过没有）
            e = self.record_edit(kept, src, "savepdf", src)
            try:
                self.change_edit(e["eid"], post=file_sha(src), book=nb)
            except OSError:
                pass
        un = self.unplaced(nb)
        res.update(file=str(src), name=src.name, blank=blank, unplaced=sum(un.values()), unplaced_pages=[i + 1 for i in sorted(un)],
                   undo=bool(self.keeper.history(src)))
        return res

    def dismiss_offers_for(self, paths):
        want = {str(Path(p).resolve()).lower() for p in paths}
        with self.file_lock:
            items = self.offers()
            hit = False
            for o in items:
                if o["state"] == "new" and str(Path(o["path"]).resolve()).lower() in want:
                    o["state"] = "dismissed"
                    hit = True
            if hit:
                self.save_offers(items)

    def rename_book(self, name, new_name):
        """书改名：PDF、本子目录（笔迹、对比记录）、原文件记录一起改。返回新的本子 id。
        也拿着存页那把锁：挪目录的时候平板存页的等着，挪完按新名字存（put_page 里的 current_nb）。"""
        seq = self.nb_seq()  # 改名之前抽屉里的先后：排过上下顺序的，文件夹那边先按它记下（folders_touch）
        with self.file_lock, self.page_lock:
            old_dir = self._nb_dir("book:" + name)
            new_dir = self.data / "notebooks" / ("book-" + hashlib.sha1(new_name.encode()).hexdigest()[:12])
            if new_dir.exists():  # 以前用过这个名字的本子目录：挪开，不覆盖
                os.replace(new_dir, new_dir.with_name(new_dir.name + "-old-" + uuid.uuid4().hex[:4]))
            os.replace(self.books / name, self.books / new_name)
            os.replace(old_dir, new_dir)
            self._move_saves(old_dir, new_dir)
            (new_dir / "meta.json").write_text(json.dumps({"book": new_name}, ensure_ascii=False), "utf-8")
            s = self.sources()
            if name in s:
                s[new_name] = s.pop(name)
                write_whole(self.books / "_sources.json", json.dumps(s, ensure_ascii=False, indent=1))
            self._docs = {k: v for k, v in self._docs.items() if k[0] != name}
        w = self.bridge.where
        if w and w.get("nb") == "book:" + name:
            w["nb"] = "book:" + new_name
        # 排着的单页投递、交稿时改了「看过」的记录也跟着改名（2026-12-20 C19 独立审查：换版带改名以后同一页再交，旧稿顶不掉，
        # AI 会收到同一页的两份）。只换本子名，不加字段
        b, dirty = self.bridge, False
        with b.cond:
            for table in (b.single_pages, b.seen_undo):
                for rec in table.values():
                    if isinstance(rec, dict) and rec.get("nb") == "book:" + name:
                        rec["nb"] = "book:" + new_name
                        dirty = dirty or table is b.single_pages
        if dirty:
            b.persist()
        self.folders_touch(lambda fs: folders.rename_member(fs, "book:" + name, "book:" + new_name), seq)  # 在文件夹里的、排过的顺序跟着走
        return "book:" + new_name

    def rename_notebook(self, nb, title):
        """平板上给本子改名：自己建的本子改标题；导入的书连 PDF 文件一起改名（笔迹、原文件记录跟着走）。
        记进 history.json，按旧名字记的投递还找得到。返回新的本子 id。"""
        title = "".join(c for c in str(title or "") if c.isprintable() and c not in '<>:"/\\|?*').strip()
        title = " ".join(title.split())[:80]
        if not title:
            raise ValueError("请输入名称")
        if nb.startswith("pad:"):
            with self.file_lock:
                items = self.pads()
                hit = next((p for p in items if p["id"] == nb[4:]), None)
                if not hit:
                    raise KeyError(f"没有这个本子：{nb}")
                hit["title"] = title[:40]
                self._save_pads(items)
            return nb
        if self.kind_of(nb) == "board":  # 推送本子（2026-11-17 起能改名）：名字记在它的 settings.json；同一个文件夹再推照样进这本
            if nb not in self.board_ids():
                raise KeyError(f"没有这个本子：{nb}")
            with self.file_lock:
                self.set_setting(nb, "title", title[:40])
            return nb
        if not nb.startswith("book:"):
            raise ValueError("草稿本无法改名")
        name = nb[5:]
        self.book_path(name)
        new = f"{title}.pdf"
        if new == name:
            return nb
        if new.lower() != name.lower() and (self.books / new).exists():
            raise ValueError(f"已经有一本叫《{title}》的了")
        new_nb = self.rename_book(name, new)
        # 拿着两把锁写：存页、取页时按 history.json 算这本更新过几次（book_gen），别读到写了一半的
        with self.file_lock, self.page_lock:
            hist_f = self._nb_dir(new_nb) / "history.json"
            hist = json.loads(hist_f.read_text("utf-8")) if hist_f.exists() else []
            hist.append({"t": datetime.now().isoformat(timespec="seconds"), "from": Path(name).stem, "to": title, "renamed": True})
            hist_f.write_text(json.dumps(hist, ensure_ascii=False, indent=1), "utf-8")
        return new_nb

    def delete_book(self, nb):
        """从本子列表里删掉一本：PDF 挪到 books/_已删除/，笔迹目录改名留着，都能找回。"""
        seq = self.nb_seq()  # 删之前抽屉里的先后：排过上下顺序的，文件夹那边先按它记下，别的本子不跟着跳（folders_touch）
        if nb.startswith("pad:"):
            title = self.nb_title(nb)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            with self.file_lock:
                d = self._nb_dir(nb)
                os.replace(d, d.with_name(f"_deleted-{stamp}-{d.name}"))
                self._save_pads([p for p in self.pads() if p["id"] != nb[4:]])
            self.folders_touch(lambda fs: folders.forget(fs, nb), seq)  # 文件夹里、排过的顺序里不再记它
            return title
        if self.kind_of(nb) == "board":
            # 推送本子（2026-11-17 起能删）：和自己建的本子一样，目录改名挪开留着（能找回）；各文件夹的从登记里拿掉，
            # 同一个文件夹再推时新开一本。以前那本「Claude 推送」的目录挪开后就没有页了，列表里不再有它
            if nb not in self.board_ids():
                raise KeyError(f"没有这个本子：{nb}")
            title = self.nb_title(nb)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            with self.file_lock, self.page_lock:
                d = self._board_dir(nb)
                left = [b for b in self.boards(strict=True) if b["id"] != nb[6:]] if nb != "board" else None  # 先读登记：读不出来就什么都不动
                if d.exists():
                    os.replace(d, d.with_name(f"_deleted-{stamp}-{d.name}"))
                if left is not None:
                    self._save_boards(left)
            self.folders_touch(lambda fs: folders.forget(fs, nb), seq)
            return title
        if not nb.startswith("book:"):
            raise ValueError("无法删除草稿本")
        name = nb[5:]
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        with self.file_lock:
            d = self._nb_dir(nb)
            trash = self.books / "_已删除"
            trash.mkdir(exist_ok=True)
            os.replace(self.books / name, trash / f"{Path(name).stem}.{stamp}.pdf")
            os.replace(d, d.with_name(f"_deleted-{stamp}-{d.name}"))
            s = self.sources()
            if s.pop(name, None):
                write_whole(self.books / "_sources.json", json.dumps(s, ensure_ascii=False, indent=1))
            self._docs = {k: v for k, v in self._docs.items() if k[0] != name}
        self.folders_touch(lambda fs: folders.forget(fs, nb), seq)  # 文件夹里不再记它：以后再导入同名的书，是新的一本，在文件夹外面
        return Path(name).stem

    def change_summary(self, nb, ink=None):
        """这次更新改了什么。text 给平板上的人看（提示、更新后的那句话）；headline 给 Claude（导入的结果）和日志。
        changed、added 是原文件（新版）的页号，headline 里的页号也是这个。text 里改过的、新加的页写这本里现在的页码
        （2026-11-17：插过空白页、挪过页序的书，原文件页号和平板上的页码对不上），按页的键找；用户删掉了的页不写，
        改动、新加的页全在删掉了的页上时照旧写原文件页号。「删掉了旧版第几页」那些页已经不在这本里，两处都写旧版的页号。
        page：更新后先翻到哪一页（这本里的页码，从 0 起）：text 里头一个改过的页，没有就是头一个新加的，都没有是第 1 页。
        撤回换回去的不说「新增」：那些页是回来了。ink（只有刚撤回那一次有，update_document 给的）：back 放回了归档的页 {页号: 上面有没有字}，
        left 还有归档没放回的页，old 认不出回到哪一版时上次更新留着的归档（旧版页号）；返回里的 ink 是把这几样说清的一句，没有是 None。"""
        ch = self.changes(nb) or {"pages": {}, "removed": [], "removed_with_ink": []}
        changed = sorted(int(j) + 1 for j, p in ch["pages"].items() if p["status"] == "changed")
        added = sorted(int(j) + 1 for j, p in ch["pages"].items() if p["status"] == "new")

        def nums(ns):
            return "、".join(map(str, ns))

        def describe(chg, add, removed_label):
            parts = []
            if chg:
                parts.append(f"第 {'、'.join(map(str, chg))} 页有改动")
            if add and ch.get("undo"):
                parts.append(f"第 {nums(add)} 页回来了")
            elif add:
                parts.append(f"新增第 {'、'.join(map(str, add))} 页")
            if ch["removed"]:
                parts.append(f"{removed_label}旧版第 {'、'.join(str(i + 1) for i in ch['removed'])} 页"
                             + ("（上面的手写另存了）" if ch.get("removed_with_ink") else ""))
            return "；".join(parts) or "内容没有变化"

        file_text, text, page = describe(changed, added, "删掉了"), None, 0
        if changed or added:
            lay = self.layout_of(nb)
            here = lambda ns: sorted(k + 1 for k in (lay.index_of(f"p{n - 1:04d}") for n in ns) if k is not None)  # noqa: E731
            chg, add = here(changed), here(added)
            if chg or add:
                text, page = describe(chg, add, "删除了"), (chg + add)[0] - 1
        text = text or describe(changed, added, "删除了")
        said = None
        if ch.get("undo") and ink is not None:
            lay = self.layout_of(nb)

            def shown(js):  # 原文件页号 → 这本里现在的页码
                return sorted(k + 1 for k in (lay.index_of(f"p{j:04d}") for j in js) if k is not None)
            full = shown(j for j, has in ink["back"].items() if has)
            bare = shown(n - 1 for n in added if not ink["back"].get(n - 1))
            say_ink = [t.format(nums(ns)) for t, ns in (
                ("第 {} 页和上面的手写都回来了", full), ("第 {} 页回来了", bare),
                ("第 {} 页以前另存的手写没有放回，还留在电脑上", shown(ink["left"])),
                ("旧版第 {} 页另存的手写没有放回，还留在电脑上", [i + 1 for i in ink.get("old") or []]),
                ("撤掉的那一版里第 {} 页上的手写另存在电脑上", [i + 1 for i in ch.get("removed_with_ink") or []])) if ns]
            said = "；".join(say_ink) or None
            text = "；".join(([f"第 {nums(shown(n - 1 for n in changed))} 页有改动"] if shown(n - 1 for n in changed) else []) + say_ink) or "内容没有变化"
        renamed = bool(ch.get("from") and ch.get("to") and ch["from"] != ch["to"])
        headline = f"从《{ch['from']}》换成了《{ch['to']}》：{file_text}" if renamed else file_text
        old_id = f"book:{ch['from']}.pdf" if ch.get("from") else nb
        return {"id": nb, "old_id": old_id, "title": Path(nb[5:]).stem, "changed": changed, "added": added,
                "removed": [i + 1 for i in ch["removed"]], "text": text, "headline": headline,
                "prev": ch["from"] if renamed else None, "page": page, **({"ink": said} if said else {})}

    def change_headline(self, nb, lang="zh"):
        """change_summary 的 headline（给 AI 的那句：原文件的页号）按 lang 拼，英文的回给英文的 AI（bridge_import）。
        拼法和 change_summary 的 describe(changed, added, "删掉了") 一样；lang="zh" 时和那句逐字节一样（tests/test_en_server.py 守着）。
        中文那句照旧由 change_summary 出（平板、日志也用它）。"""
        ch = self.changes(nb) or {"pages": {}, "removed": [], "removed_with_ink": []}
        changed = sorted(int(j) + 1 for j, p in ch["pages"].items() if p["status"] == "changed")
        added = sorted(int(j) + 1 for j, p in ch["pages"].items() if p["status"] == "new")
        sep = say("LIST_SEP", lang)
        parts = []
        if changed:
            parts.append(say("HEAD_CHANGED", lang).format(pages=sep.join(map(str, changed))))
        if added:
            parts.append(say("HEAD_ADDED", lang).format(pages=sep.join(map(str, added))))
        if ch["removed"]:
            parts.append(say("HEAD_REMOVED", lang).format(pages=sep.join(str(i + 1) for i in ch["removed"]))
                         + (say("HEAD_REMOVED_INK", lang) if ch.get("removed_with_ink") else ""))
        file_text = say("HEAD_JOIN", lang).join(parts) or say("HEAD_SAME", lang)
        if ch.get("from") and ch.get("to") and ch["from"] != ch["to"]:
            return say("HEAD_RENAMED", lang).format(old=ch["from"], new=ch["to"], what=file_text)
        return file_text

    def old_page_jpeg(self, nb, j):
        """更新前那一版里，与新版第 j 页对应的那一页（渲染成图）。"""
        ch = self.changes(nb)
        p = (ch or {}).get("pages", {}).get(str(j))
        if not p or p["old"] is None:
            raise KeyError("这一页没有旧版")
        old_pdf = Path(ch["old_pdf"])
        key = hashlib.sha1(f"{old_pdf}|{p['old']}|{RENDER_PX}".encode()).hexdigest()[:20]
        cached = self.data / "cache" / f"old-{key}.jpg"
        if not cached.exists():
            with self.pdf_lock, fitz.open(str(old_pdf)) as doc:
                page = doc[p["old"]]
                zoom = RENDER_PX / page.rect.width
                cached.write_bytes(page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).tobytes("jpg", jpg_quality=88))
        return cached.read_bytes()

    def import_document(self, src, title=None, register=True, as_new=False):
        """把文件导入为一本「书」（统一转成 PDF 放进 books/），返回本子 id。原件另存在 books/_原件/。

        同一个原文件再导入时，原地更新原来那本（笔迹保留），除非 as_new。
        """
        src = Path(src)
        if not src.is_file():
            raise ValueError(f"找不到文件：{src}")
        self._check_document_source(src)
        if src.suffix.lower() not in IMPORT_EXT:
            raise ValueError(f"不支持的文件类型：{src.suffix}（仅支持 {IMPORT_KINDS}）")
        same = self.book_of_source(src) if register and not as_new else None
        if same:
            self.update_document("book:" + same, src)
            return "book:" + same
        bad = '<>:"/\\|?*'
        stem = "".join(c for c in (title or src.stem) if c.isprintable() and c not in bad).strip() or "文档"
        dest = self.books / f"{stem}.pdf"
        n = 1
        while dest.exists():
            n += 1
            dest = self.books / f"{stem} ({n}).pdf"
        tmp = self.data / "cache" / f"import-{uuid.uuid4().hex[:8]}.pdf"
        hidden = convert_to_pdf(src, tmp, *self.pdf_owners(src))
        self.mark_changed()  # 新书落盘：之后再出错，经 /bridge/* 的回话带 unsure
        os.replace(tmp, dest)
        self.set_doc_info("book:" + dest.name, hidden)
        if src.suffix.lower() != ".pdf":
            keep = self.books / "_原件"
            keep.mkdir(exist_ok=True)
            if src.parent.resolve() != keep.resolve():
                shutil.copyfile(src, keep / src.name)
        if register:
            self.set_source(dest.name, src)
        # 新导入的本子在文件夹外面（以前同名的书删掉时文件夹里没清干净的，这里清掉）
        self.folders_touch(lambda fs: folders.forget(fs, "book:" + dest.name))
        return "book:" + dest.name

    def answer_full(self, nb, key, aid, client, gen=None, rev=None):
        """从原页取全文。先排好回写，再公布新页，最后记回原卡片。重复请求沿原出处找同一页。"""
        with self.push_lock, self.file_lock, self.page_lock:
            if gen is not None and nb.startswith("book:"):
                nb = self.current_nb(nb)
                key = self.key_now(nb, key, gen)
            if not key or not aid:
                raise ValueError("缺少原页或回答")
            if self.is_local(nb):
                raise ValueError("这本只在本地，不能把回答放到推送本子")
            i = self.page_now(nb, 0, key)
            f = self._key_file(nb, key)
            page = json.loads(read_whole(f)) if f.exists() else {}
            a = next((a for a in page.get("ai", []) if is_badge(a) and a.get("id") == aid and not a.get("full")), None)
            if not a or not str(a.get("text") or "").strip():
                raise KeyError("原页上找不到这条回答")
            if rev is not None and rev != page.get("rev", 0) and client != page.get("by"):
                # 另一台刚把同一条放好：这次只读回去向，不改它的页面版本。
                moved = a.get("moved")
                if isinstance(moved, dict) and isinstance(moved.get("nb"), str) and moved.get("key"):
                    try:
                        if self.index_of_key(moved["nb"], moved["key"]) is not None:
                            return moved
                    except KeyError:
                        pass
                raise Conflict("原页在别的设备上改过了，请重新打开后再试")
            author = a.get("author") or self.author_of(self._sub_reader(a.get("req"), {}))
            if not isinstance(author, dict) or not author.get("sid"):
                raise ValueError("找不到写这条回答的对话")
            by = dict(self.author_of(author["sid"]) or {}, **author)
            if "cwd" not in by and by["sid"] not in self.bridge.sessions:
                raise ValueError("找不到写这条回答的对话所在的文件夹")
            board = self.push_book_of(by.get("cwd"))
            if board and self.is_local(board):
                raise ValueError("这个推送本子只在本地，不能放入回答")
            fresh = board is None
            if fresh:
                board = self.new_push_book(by)
            try:
                idx = self.board_index(board)
                lay = self.layout_of(board)
                origin = {"nb": nb, "key": key, "id": aid, "q": a.get("q", ""), "n": a.get("n"),
                          "title": self.nb_title(nb), "page": i + 1}
                if nb.startswith("book:"):
                    origin["gen"] = self.book_gen(nb)
                dest = None
                for e in lay.pages:
                    p = idx["pages"][e["board"]] if "board" in e else {}
                    old = p.get("fullOrigin") or {}
                    if old.get("id") == aid and (a.get("moved") == {"nb": board, "key": e["key"]} or
                                                 all(old.get(k) == origin[k] for k in ("nb", "key"))):
                        dest = e["key"]
                        break
                if dest is None:
                    dest = f'p{len(idx["pages"]):04d}'
                    item = {"type": "write", "id": uuid.uuid4().hex, "full": True, "origin": origin, "text": pages.answer_text(a)}
                    entry = {"items": [item], "author": author, "t": int(time.time() * 1000), "fullId": item["id"], "fullKey": dest}
                    pending = self._key_file(board, dest, ".pending.json")
                    write_whole(pending, json.dumps([entry], ensure_ascii=False))
                    idx["pages"].append({"title": a.get("q") or "回答全文", "by": by, "h": SCRATCH_H,
                                         "t": datetime.now().isoformat(timespec="seconds"), "fullOrigin": origin})
                    try:
                        write_whole(self._board_dir(board) / "index.json", json.dumps(idx, ensure_ascii=False, indent=1))
                    except Exception:
                        pending.unlink(missing_ok=True)
                        raise
                    self.bridge.emit("fullPage", nb=board)
            except Exception:
                if fresh:
                    self.drop_push_book(board)
                raise
            moved = {"nb": board, "key": dest}
            if a.get("moved") != moved or "spread" in a:
                a["moved"] = moved
                a.pop("spread", None)
                page.update(rev=int(page.get("rev") or 0) + 1, by=client)
                write_whole(f, json.dumps(page, ensure_ascii=False, separators=(",", ":")))
            return moved

    def board_image(self, i, nb="board"):
        idx = self.board_index(nb)["pages"]
        if not 0 <= i < len(idx):
            raise KeyError("没有这一页")
        if idx[i].get("fullOrigin"):
            raise KeyError("回答全文页没有底图")
        return (self._board_dir(nb) / idx[i]["file"]).read_bytes()

    def board_ids(self):
        """列表里有的推送本子：以前那本「Claude 推送」、各文件夹的（按建立的先后）；有页才算（2026-11-17 用户定「有页才显示」）。"""
        out = ["board"] if self.board_index("board")["pages"] else []
        return out + ["board:" + b["id"] for b in self.boards() if self.board_index("board:" + b["id"])["pages"]]

    # -- 本子与页面

    def notebooks(self):
        items = [{"id": "scratch", "title": "草稿本"}]
        items += [{"id": "pad:" + p["id"], "title": p["title"]} for p in self.pads()]
        boards = self.boards()  # 推送本子排在普通本子里（2026-11-17 用户定：不钉在最上面），接在自己建的本子后面
        items += [{"id": nb, "title": self.board_title(nb, boards)} for nb in self.board_ids()]
        if fitz is not None:
            items += [{"id": "book:" + n, "title": Path(n).stem} for n in self.book_names()]
        for it in items:
            if self.is_local(it["id"]):
                it["local"] = True
        return items

    def _nb_dir(self, nb, *, create=True):
        if nb == "scratch":
            d = self.data / "notebooks" / nb
        elif self.kind_of(nb) == "board":
            d = self._board_dir(nb)
        elif nb.startswith("pad:"):
            pid = nb[4:]
            if pid not in {p["id"] for p in self.pads()}:
                raise KeyError(f"没有这个本子：{nb}")
            d = self.data / "notebooks" / f"pad-{pid}"
        elif nb.startswith("book:"):
            name = nb[5:]
            self.book_path(name)
            d = self.data / "notebooks" / ("book-" + hashlib.sha1(name.encode()).hexdigest()[:12])
        else:
            raise KeyError(f"没有这个本子：{nb}")
        if create:
            d.mkdir(parents=True, exist_ok=True)
            meta = d / "meta.json"
            if nb.startswith("book:") and not meta.exists():
                meta.write_text(json.dumps({"book": nb[5:]}, ensure_ascii=False), "utf-8")
        return d

    # -- 自己新建的空白本子（随笔、想法、读书笔记……）

    def pads(self):
        f = self.data / "notebooks" / "pads.json"
        return json.loads(read_whole(f)) if f.exists() else []

    def _save_pads(self, items):
        write_whole(self.data / "notebooks" / "pads.json", json.dumps(items, ensure_ascii=False, indent=1))

    def new_pad(self, title, paper="portrait"):
        title = "".join(c for c in str(title or "") if c.isprintable()).strip()[:40] or "新本子"
        pid = uuid.uuid4().hex[:8]
        with self.file_lock:
            items = self.pads()
            items.append({"id": pid, "title": title, "created": datetime.now().isoformat(timespec="seconds")})
            self._save_pads(items)
        nb = "pad:" + pid
        self.set_setting(nb, "paper", "landscape" if paper == "landscape" else "portrait")
        return nb

    # -- 复制本子、复制一页（2026-11-18 用户提的：「还希望保留复制草稿纸的功能，这样可以更改批注或者留一份有标注一份没标注」；
    #    弹窗里定的「整本和单页都能复制，复制时选带什么」）。带什么见 copy_page_data。
    #    笔迹、批注的 id 不换：服务里按 id 找东西的地方都先按本子和页的键找到那一页（Claude 写回、重写、卡片红字、待处理文件、
    #    看到哪一笔为止），复制出来的是另一本（或同一本里另一个键的页），写回原来那份的投递不会落到副本上，反过来也是；
    #    撤销记录在平板上、跟着页走，不带过去。看到哪一笔为止（seen.json）不带：副本对哪个对话都是新的一本，下次点「AI」全部算新写的

    def copy_title(self, base, suffix, limit, book=False):
        """副本的名字：「原名 副本」，有重名的（本子名一样，书还要文件名不重）依次加 2、3……；太长先截原名，后缀留着。"""
        bad = '<>:"/\\|?*'
        clean = lambda s: " ".join("".join(c for c in str(s or "") if c.isprintable() and c not in bad).split())  # noqa: E731
        base, suffix = clean(base) or "本子", clean(suffix) or "副本"
        taken = {it["title"] for it in self.notebooks()}
        for n in range(1, 1000):
            tail = f" {suffix}" + (f" {n}" if n > 1 else "")
            t = base[:max(1, limit - len(tail))].rstrip() + tail
            if t not in taken and not (book and (self.books / f"{t}.pdf").exists()):
                return t
        raise ValueError("起不出不重名的名字")

    def copy_notebook(self, nb, mode="all", base=None, suffix=None):
        """复制一整本，返回新的本子 id。草稿本、自己建的本子复制成一本自己建的本子；导入的文档（书）复制成另一本书：PDF 另存一份、
        页序、笔迹按 mode 带，「这本发往」「只在本地」「连续 / 单页」这些设置照原来那本；原文件的记录（更新、存回 PDF、撤回修改）、
        更新的历史和新旧版对比不带——副本是一本不跟原文件走的书。推送本子（页是对话推来的图、每页记着发回哪个对话）不能复制。
        删掉的页不带（书里删掉的原文件页照旧删着，不然会自己回来）。先在一个临时文件夹里做好再换上，出错不留半截的本子。
        排在原来那本后面、在同一个文件夹里（草稿本的副本排在最上面，草稿本下面）。"""
        if mode not in COPY_MODES:
            raise ValueError("复制选项无效，请重新选择")
        kind = self.kind_of(nb)
        if kind == "board":
            raise ValueError("推送的本子还不能复制")
        if kind not in ("scratch", "pad", "book"):
            raise KeyError(f"没有这个本子：{nb}")
        if nb not in self.nb_ids():
            raise KeyError(f"没有这个本子：{nb}")
        root = self.data / "notebooks"
        tmp = root / f"_copying-{uuid.uuid4().hex[:8]}"
        made = []  # 已经换上去的（出错时拿掉）
        with self.file_lock, self.page_lock:
            src_dir, lay = self._nb_dir(nb), self.layout_of(nb)
            title = self.copy_title(base or self.nb_title(nb), suffix or "副本", 80 if kind == "book" else 40, book=kind == "book")
            try:
                tmp.mkdir(parents=True)
                for e in lay.pages:
                    stem = layout.file_stem(e["key"])
                    f = src_dir / f"{stem}.json"
                    if f.exists():
                        page = copy_page_data(json.loads(f.read_text("utf-8")), mode)
                        (tmp / f"{stem}.json").write_text(json.dumps(page, ensure_ascii=False, separators=(",", ":")), "utf-8")
                    entries = copy_pending(src_dir / f"{stem}.pending.json", mode)
                    if entries:
                        (tmp / f"{stem}.pending.json").write_text(json.dumps(entries, ensure_ascii=False), "utf-8")
                # 书里删掉的原文件页照旧删着（不带笔迹）；别的删掉的页不带
                hidden = [h for h in lay.hidden if "pdf" in h["entry"]] if kind == "book" else []
                (tmp / "layout.json").write_text(json.dumps({"pages": lay.pages, "hidden": hidden}, ensure_ascii=False), "utf-8")
                sf = src_dir / "settings.json"
                if sf.exists():
                    (tmp / "settings.json").write_text(read_whole(sf), "utf-8")
                if kind == "book":
                    new_name = f"{title}.pdf"
                    (tmp / "meta.json").write_text(json.dumps({"book": new_name}, ensure_ascii=False), "utf-8")
                    if (src_dir / "doc.json").exists():
                        shutil.copyfile(src_dir / "doc.json", tmp / "doc.json")
                    part = self.books / f"{title}.pdf.part"
                    shutil.copyfile(self.book_path(nb[5:]), part)
                    made.append(part)
                    final = root / ("book-" + hashlib.sha1(new_name.encode()).hexdigest()[:12])
                    if final.exists():  # 以前用过这个名字的本子目录（删掉的书留下的）：挪开，不覆盖（和改名一样）
                        os.replace(final, final.with_name(final.name + "-old-" + uuid.uuid4().hex[:4]))
                    os.replace(tmp, final)
                    made.append(final)
                    os.replace(part, self.books / new_name)
                    made[0] = self.books / new_name
                    new_nb = "book:" + new_name
                else:
                    pid = uuid.uuid4().hex[:8]
                    final = root / f"pad-{pid}"
                    os.replace(tmp, final)
                    made.append(final)
                    items = self.pads()
                    items.append({"id": pid, "title": title, "created": datetime.now().isoformat(timespec="seconds")})
                    self._save_pads(items)
                    new_nb = "pad:" + pid
            except BaseException:
                shutil.rmtree(tmp, ignore_errors=True)
                for p in made:
                    shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
                raise
        # 排在原来那本后面、同一个文件夹里（排不成也不影响复制本身：照原来的规矩出现在列表里）
        holder = None
        try:
            holder = folders.folder_of(folders.load(self.data), nb)
            seq = self.nb_seq()
            after = "" if nb in folders.FIXED else nb
            self.change_folders(lambda fs: folders.place(fs, seq, new_nb, holder["id"] if holder else "", after, ""))
        except (OSError, ValueError, KeyError) as e:
            print(f"[复制] 《{title}》没排到原来那本后面：{e}", flush=True)
            self.bridge.emit("folders")
        self.schedule_paper(new_nb)
        return new_nb

    def copy_page(self, nb, i, key=None, mode="all"):
        """把第 i 页复制一份，接在它后面，返回新页的页码。只复制空白纸（空白本子的页、书和推送本子里插进去的空白纸）：
        文档页、推送的页的底图是原文件的一页、推来的一张图，按页的键对应着，复制不干净。带什么见 copy_page_data；
        新页有自己的键（插进去的空白纸那种），纸的方向、挪页时记下的高度照原来那一页。key：平板以为第 i 页是哪一页，按它找。
        先写好新页的文件再改页序，页序没改成就把文件拿掉。"""
        if mode not in COPY_MODES:
            raise ValueError("复制选项无效，请重新选择")
        with self.file_lock, self.page_lock:
            lay = self.layout_of(nb)
            if key:
                if not layout.KEY_RE.match(str(key)):
                    raise ValueError("页面信息已过期，请刷新重试")
                i = lay.index_of(key)
                if i is None:
                    raise ValueError(PAGE_DELETED)
            e = lay.entry(int(i))
            if "pdf" in e or "board" in e:
                raise ValueError("仅空白页可单独复制；文档页和推送页请复制整本")
            src = self._key_file(nb, e["key"])
            page = json.loads(read_whole(src)) if src.exists() else {"v": 1, "strokes": [], "ai": [], "reads": []}
            ne = layout.new_blank(e.get("orient"))
            if "h" in e:
                ne["h"] = e["h"]
            dst, pend = self._key_file(nb, ne["key"]), self._key_file(nb, ne["key"], ".pending.json")
            try:
                write_whole(dst, json.dumps(copy_page_data(page, mode), ensure_ascii=False, separators=(",", ":")))
                entries = copy_pending(self._key_file(nb, e["key"], ".pending.json"), mode)
                if entries:
                    pend.write_text(json.dumps(entries, ensure_ascii=False), "utf-8")
                lay.pages.insert(int(i) + 1, ne)
                lay.save()
            except BaseException:
                dst.unlink(missing_ok=True)
                pend.unlink(missing_ok=True)
                raise
        self.schedule_paper(nb)
        return int(i) + 1

    def kind_of(self, nb):
        """book 导入的文档、pad 自己建的本子、board 推送本子（以前那本「board」和各文件夹的「board:<编号>」）、scratch 草稿本。"""
        if nb.startswith("book:"):
            return "book"
        if nb.startswith("pad:"):
            return "pad"
        return "board" if nb == "board" or nb.startswith("board:") else nb

    def blank_nb(self, nb):
        """空白本子（草稿本、自己新建的本子；平板的 blankNb）：服务端画的图整页是纸、没有右边那一栏（pages.blank_rect）。"""
        return self.kind_of(nb) in ("scratch", "pad")

    def nb_title(self, nb):
        kind = self.kind_of(nb)
        if kind == "book":
            return Path(nb[5:]).stem
        if kind == "pad":
            return next((p["title"] for p in self.pads() if p["id"] == nb[4:]), "本子")
        if kind == "board":
            try:
                return self.board_title(nb)
            except KeyError:  # 删掉了的推送本子（还记着它的投递、平板上还开着）
                return "推送"
        return {"scratch": "草稿本"}.get(kind, nb)

    # -- 抽屉里的文件夹（folders.py）：只是归类，不动本子的数据

    def nb_seq(self):
        """现在列表里有的本子的 id，按 notebooks() 的先后（不读各本的设置）：侧边栏里「原来的顺序」（folders.py）。"""
        seq = ["scratch"] + ["pad:" + p["id"] for p in self.pads()] + self.board_ids()
        if fitz is not None:
            seq += ["book:" + n for n in self.book_names()]
        return seq

    def nb_ids(self):
        """现在列表里有的本子（和 notebooks() 的 id 一样，不读各本的设置）。"""
        return set(self.nb_seq())

    def folder_list(self, fs=None, seq=None):
        """给平板的文件夹：items 里只留现在还在的本子（删掉的、对不上的照旧留在文件里，不报错），按侧边栏里从上到下的先后
        （在文件夹里排过的按排的，没排过的按 notebooks() 的先后，2026-11-18）。"""
        seq = self.nb_seq() if seq is None else seq
        return [dict(f, items=folders.folder_items(f, seq)) for f in (folders.load(self.data) if fs is None else fs)]

    def folder_view(self):
        """给平板的侧边栏结构：folders（同 folder_list）和 top——最外层从上到下的顺序（文件夹的 id 和不在文件夹里的本子的 id
        混排，草稿本不在里面），由服务排好，各台设备看到的一样（2026-11-18）。"""
        seq, fs = self.nb_seq(), folders.load(self.data)
        return {"folders": self.folder_list(fs, seq), "top": folders.top_order(fs, seq)}

    def change_folders(self, fn):
        """改文件夹：读出来（读不出来就报错，不覆盖）、fn 改、写回、告诉平板。返回 fn 的结果。
        排过上下顺序的，改之前先把现在看到的最外层顺序记下（folders.settle），免得没记着的本子跟着跳。"""
        seq = self.nb_seq()
        with self.folder_lock:
            items = folders.load(self.data, strict=True)
            folders.settle(items, seq)
            out = fn(items)
            folders.save(self.data, items)
        self.bridge.emit("folders")
        return out

    def folders_touch(self, fn, seq=None):
        """本子删掉、改名时顺带改文件夹里的记录：没有文件夹文件、或没改到就不写；出错不影响删除和改名本身。
        seq：删、改名之前的本子先后（nb_seq）；给了的话先把那时看到的最外层顺序记下（folders.settle），别的本子不跟着跳。"""
        try:
            with self.folder_lock:
                if not folders.path_of(self.data).exists():
                    return
                items = folders.load(self.data, strict=True)
                if seq is not None:
                    folders.settle(items, seq)
                if not fn(items):
                    return
                folders.save(self.data, items)
            self.bridge.emit("folders")
        except (OSError, ValueError) as e:
            print(f"[提示] 文件夹的记录没跟着改：{e}", flush=True)

    # -- 本子设置（本子目录下 settings.json）：目前只有新建本子的纸张方向

    def setting(self, nb, key, default=None, *, create=True):
        f = self._nb_dir(nb, create=create) / "settings.json"
        return (json.loads(read_whole(f)) if f.exists() else {}).get(key, default)

    def is_local(self, nb):
        return bool(self.setting(nb, "local", False))

    def ensure_shareable(self, nb, which=None):
        """设为「只在本地」的本子不发给 Claude：发送、整本检测、快照、确认字迹都在这里拦下（Claude 往里写、往里放在 ensure_writable 里另拦）。

        which：经 /bridge/* 回给 Claude 时说成哪一本（「平板上开着的这一本」「这一页所在的那本」），不带书名（2026-11-16 用户定
        「拦住，也不列名字」）。不给就写《书名》：平板上用户自己点「AI」时，和 Claude 写全了名字的整本检测（名字是它自己写的）。"""
        if nb and self.is_local(nb):
            who = which or f"《{self.nb_title(nb)}》"
            raise ValueError(f"{who}当前只在本地；要发给 AI，请在侧边栏点「这本发往」选择对话")

    def ensure_writable(self, nb, which, doing, again, tail=""):
        """设为「只在本地」的本子，Claude 一侧（/bridge/*）也不往里放东西、不换掉它：写回批注（用户 2026-11-12 定）；
        导入时原地更新、按 replace 替换、另存出来的新文件换掉它、往推送本子推页面（2026-11-16 定「拦住，也不列名字」）。
        在动任何东西之前调，拦下时什么都没写。回给 Claude 的话按写批注那一句的样子拼：which 是开头（「这一页所在的那本」
        「这个文件导入成的那本」……，都不带书名），doing 是 Claude 不做的事，again 是「要……的话」里的动作。
        用户自己在平板上的导入、更新、替换（/api/*）不经过这里，照常。"""
        if nb and self.is_local(nb):
            raise ValueError(f"{which}只在本地：用户设了不发给 Claude，Claude 也不{doing}。"
                             f"要{again}的话，请用户在平板侧边栏里点「这本发往」选一个对话（就取消了只在本地）。{tail}")

    def set_setting(self, nb, key, value):
        f = self._nb_dir(nb) / "settings.json"
        # 读、改、写一气做完：两个请求同时改同一本的两项设置（一个设「只在本地」、一个改别的）时，后写的不会拿着旧的一份
        # 把前一个刚写的盖掉（2026-11-18，审查后加）。这把锁里面不拿别的锁；别处只有 echo_full_reply 在拿着 file_lock 时用它（先 file_lock 后这把，没有反过来的）
        with self.settings_lock:
            s = json.loads(read_whole(f)) if f.exists() else {}
            s[key] = value
            write_whole(f, json.dumps(s, ensure_ascii=False))

    # -- 发往哪个对话：每本记住自己的对话，不随「最近打字」漂移

    ROUND_STAGES = ("sent", "queued", "unreachable", "dropped", "moved", "delivered", "reading", "working", "replied", "done")

    def progress(self, sub_id, stage, sid=""):
        """这一轮到哪一步了：平板显示，时刻写进 data/metrics/rounds.jsonl（每次投递每一步只记第一次）。

        sent 平板发出（服务收到）、queued 对话正忙在排队、delivered 进了对话、reading Claude 读了投递的图、
        working 在改文件（Write、Edit、Bash 等）、replied 第一次写回草稿纸、done 这一轮结束。"""
        if stage not in self.ROUND_STAGES or not sub_id:
            return False
        with self.file_lock:
            seen = self._rounds.setdefault(sub_id, set())
            if stage in seen:
                return False
            t = int(time.time() * 1000)
            f = self.data / "metrics" / "rounds.jsonl"
            f.parent.mkdir(parents=True, exist_ok=True)
            with f.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({"id": sub_id, "stage": stage, "t": t, "sid": sid}, ensure_ascii=False) + "\n")
            seen.add(stage)
            with self.bridge.cond:
                if len(self._rounds) > 500:
                    # 排着的页还会被巡查，保留它们的记录，免得重复提示。
                    finished = [k for k in self._rounds if k != sub_id and k not in self.bridge.enqueued_at]
                    for k in finished[:100]:
                        del self._rounds[k]
                self.bridge.emit("progress", id=sub_id, stage=stage, t=t)
        return True

    # -- 交页准备的分段计时（2026-12-15，preptime.py）：只写 data/metrics/prep.jsonl，别的记录、消息、事件都不动。
    #    写不进去、算出错都只打印一行，不让交页、写回失败

    PREP_SHOWN_KEEP = 1000

    def write_prep(self, row):
        """往 prep.jsonl 加一行。用 prep_lock（里面不拿别的锁）。"""
        try:
            line = json.dumps(row, ensure_ascii=False) + "\n"
            f = self.data / "metrics" / "prep.jsonl"
            with self.prep_lock:
                f.parent.mkdir(parents=True, exist_ok=True)
                with f.open("a", encoding="utf-8") as fp:
                    fp.write(line)
        except Exception as e:  # noqa: BLE001 - 计时写不进去不影响交页
            print(f"[计时] prep.jsonl 没写成，这次不记：{type(e).__name__}: {e}")

    def record_prep(self, p):
        """一次交页（preptime.Prep）的分段计时写一行：服务记的（src: server）。"""
        try:
            row = p.record()
        except Exception as e:  # noqa: BLE001
            print(f"[计时] 这次交页的计时没算成，不记：{type(e).__name__}: {e}")
            return
        self.write_prep(row)

    def prep_shown(self, sub_id, sid, items):
        """这一轮的写回里第一次有平板纸上看得见的（shown_items；只交读法的不算）：记一行 {id, src: "shown", t, sid}。
        同一个编号只记一次：记在内存里，最近 PREP_SHOWN_KEEP 个；服务重启后可能再记一行，读的工具取最早那一行。"""
        try:
            if not (isinstance(sub_id, str) and SUB_ID_RE.fullmatch(sub_id) and shown_items(items)):
                return
            with self.prep_lock:
                if sub_id in self._prep_shown:
                    return
                self._prep_shown[sub_id] = True
                while len(self._prep_shown) > self.PREP_SHOWN_KEEP:
                    self._prep_shown.popitem(last=False)
            self.write_prep({"id": sub_id, "src": "shown", "t": int(time.time() * 1000), "sid": str(sid or "")})
        except Exception as e:  # noqa: BLE001
            print(f"[计时] 第一次写回没记成：{type(e).__name__}: {e}")

    def sweep_unreachable(self, now=None):
        now = time.time() if now is None else now
        b = self.bridge
        b.recent_withdrawn(())  # 没有桥来取页时也清掉过期的记录
        with self.file_lock, b.cond:
            online = {s["sid"] for s in b.alive(now)}
            for sid, queue in b.queues.items():
                if sid not in online:
                    for sub in queue:
                        # 没记进队列时刻的（不该有）按刚进来算：宁可晚说，不让这个巡查的线程出错停掉
                        if now - b.enqueued_at.get(sub, now) >= SESSION_ALIVE_S and not b.in_flight(sub, now):
                            self.progress(sub, "unreachable", sid)

    def store_figure(self, path):
        """Claude 在电脑上生成的图（PNG、JPG、SVG）存进 data/figures，统一画成白底 PNG（最宽 1600 像素）。
        返回 {img: 文件名, iw, ih, src: 原文件}。"""
        if fitz is None:
            raise ValueError("没有安装 PyMuPDF，不能放图")
        src = Path(path)
        if not src.is_file():
            raise ValueError(f"figure 的 path 找不到文件：{path}")
        ext = src.suffix.lower()
        if ext not in FIG_EXT:
            raise ValueError("figure 只收 PNG、JPG、SVG")
        if src.stat().st_size > 20 * 1024 * 1024:
            raise ValueError("图太大（超过 20 MB）")
        raw = src.read_bytes()
        name = hashlib.sha1(raw).hexdigest()[:16] + ".png"
        d = self.data / "figures"
        d.mkdir(parents=True, exist_ok=True)
        def unreadable(e):  # 坏文件：库的原话只进日志，给 AI 的话说清是哪张、可能为什么、下一步（2026-12-15）
            print(f"[放图] 打不开 {src}：{type(e).__name__}: {e}", flush=True)
            return ValueError(f"打不开这张图：{path}（文件可能坏了，或者不是扩展名说的那种格式，原因记在草稿纸服务的日志里）。"
                              "换一张能打开的图，或者去掉这条 figure，再写一次。")

        with self.pdf_lock:
            try:
                doc = fitz.open(stream=raw, filetype=ext[1:])
            except Exception as e:  # noqa: BLE001 - 坏文件：说清楚
                raise unreadable(e) from None
            try:
                try:
                    pg = doc[0]
                    # SVG 是矢量：放大到最宽 1600（最多 3 倍）；PNG/JPG 照原来的像素（最宽 1600），不放大
                    want = 1600 if ext == ".svg" else min(1600, fitz.Pixmap(str(src)).width)
                    zoom = min(3.0, want / max(pg.rect.width, 1))
                    pix = pg.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)  # 透明的地方铺白
                except Exception as e:  # noqa: BLE001 - 打开了、画不出来的坏文件：同上
                    raise unreadable(e) from None
                if not (d / name).exists():
                    pix.save(str(d / name))
                return {"img": name, "iw": pix.width, "ih": pix.height, "src": str(src)}
            finally:
                doc.close()

    def nb_target(self, nb):
        """这本绑定的对话 {sid, label, cwd}；没绑过是 None。"""
        t = self.setting(nb, "target") if nb else None
        return t if isinstance(t, dict) and t.get("sid") else None

    def bind_target(self, nb, sid, only_new=False):
        """把这本记成发往这个（连着的）对话；only_new：这本已经绑了别的就不动。返回那个对话，不在了返回 None。"""
        s = next((x for x in self.bridge.alive() if x["sid"] == sid), None)
        if not nb or not s:
            return s
        with self.send_lock:
            old = self.nb_target(nb)
            t = {"sid": sid, "label": s["label"], "cwd": s["cwd"]}
            if old == t or (only_new and old):
                return s
            self.set_setting(nb, "target", t)
            b = self.bridge
            with self.file_lock, b.cond:
                moved = []
                if old and old["sid"] != sid:
                    for source, sub, meta in self.waiting_pages(nb, sid=old["sid"]):
                        if b.in_flight(sub):
                            continue
                        try:
                            self.retarget_submission(sub, meta, sid)
                        except Exception as e:  # 单页重写不成，留给原对话，接着办其余的页
                            print(f"[改发] {sub} 留在原对话：{e}")
                            continue
                        b.move(source, sub, sid)
                        self._rounds.setdefault(sub, set()).difference_update(("queued", "unreachable", "moved"))
                        self.progress(sub, "moved", sid)
                        moved.append(sub)
                b.emit("target", nb=nb, target=t, **({"moved": moved} if moved else {}))
        return s

    def adopt_sid(self, old, sid):
        """这个对话换了编号（Codex 先用临时编号登记，第一次调工具才知道真编号）：平板上选过临时编号的，都跟到真编号上——
        各本「这本发往」、推送页改发到的、平板上选的缺省对话、队列里的投递。调用时新编号已经登记好。以前只登记新的，那本还绑着临时编号，再点「AI」说原对话已断开。"""
        b = self.bridge
        s = next((x for x in b.alive() if x["sid"] == sid), None)
        if not s or not old or old == sid:
            return
        t = {"sid": sid, "label": s["label"], "cwd": s["cwd"]}
        with b.cond:
            b.renamed[old] = sid  # 这之后才进旧编号队列的：新编号来取时转过去（Bridge.follow_renamed）
        for nb in self.nb_seq():
            try:
                with self.send_lock:  # 看和改在同一把锁里：用户这时改发到别的对话，不盖掉他选的
                    if (self.nb_target(nb) or {}).get("sid") == old:
                        self.bind_target(nb, sid)
                if self.kind_of(nb) != "board":
                    continue
                with self.file_lock:
                    idx = self.board_index(nb)
                    hit = [p for p in idx["pages"] if isinstance(p.get("to"), dict) and p["to"].get("sid") == old]
                    for p in hit:
                        if (self._pusher(p) or {}).get("sid") == sid:
                            p.pop("to")
                        else:
                            p["to"] = dict(t)
                    if hit:
                        write_whole(self._board_dir(nb) / "index.json", json.dumps(idx, ensure_ascii=False, indent=1))
                if hit:
                    b.emit("target", nb=nb, target=self.nb_target(nb), pageTo=self.page_to_map(nb))
            except (KeyError, ValueError, OSError) as e:  # 这一本读不出：别的照办，登记照样算成
                print(f"[登记] 一本的「发往」没跟到新编号上：{type(e).__name__}")
        with b.cond:
            if b.preferred == old:
                b.set_preferred(sid)
            b.follow_renamed(sid)

    def waiting_pages(self, nb, key=None, sid=None):
        """调用者持有 bridge.cond，从队列副本逐笔检查；缺记录、无法读回的投递留在原处。"""
        b = self.bridge
        for source, queue in list(b.queues.items()):
            if sid is not None and source != sid:
                continue
            for sub in list(queue):
                page = b.single_pages.get(sub)
                if not page or page["nb"] != nb or (key is not None and page["key"] != key):
                    continue
                try:
                    meta = self.load_submission(sub)
                except (KeyError, OSError, ValueError) as e:
                    print(f"[投递] {sub} 无法读取，留在原对话：{e}")
                    continue
                if not (meta.get("cards") or meta.get("verdicts") or meta.get("snapshot")):
                    yield source, sub, meta

    def target_unset(self, nb, key=None):
        """这本还没选过发往哪个对话、又连着不止一个对话：第一次点「AI」时要用户在平板上选（2026-11-17 用户定）。
        只连着一个对话时不算（直接发给它）。key：眼前这一页的键；推送本子里记了是谁推的页不算（发回推它的对话）。"""
        return bool(nb) and not self.push_target(nb, key) and not self.nb_target(nb) and len(self.bridge.alive()) > 1

    def target_of(self, nb, key=None):
        """这本现在发往的对话 sid：绑了且连着的那个；绑了但不在了是 None；没绑过：只连着一个对话就是它，
        连着不止一个是 None（等用户在平板上选，见 target_unset）。key：眼前这一页的键，推送本子里记了是谁推的页按这一页算
        （push_target）。"""
        t = self.push_target(nb, key) or self.nb_target(nb)
        if t:
            return t["sid"] if any(s["sid"] == t["sid"] for s in self.bridge.alive()) else None
        return None if self.target_unset(nb) else self.bridge.default_target()

    def send_target(self, nb, want="", key=None, once=""):
        """发送用哪个对话，并记成这本的对话；只有用户改发往时才带走还没人接的单页。
        want：平板上刚选的。原对话不在了先问：抛 TargetGone。这本没选过对话、连着不止一个、平板又没带选的：
        不替用户定，抛 TargetUnset（同一个文件夹下可能开着几个对话，最近活跃的那个不一定是该收的那个）。
        key：眼前这一页的键（这一页或几页一起交，都按眼前这一页算）。推送本子里记了是谁推的页：发回推它的对话（改发过的发到改发到的），
        不记成整本的对话；那个对话不在了先问（TargetGone 说的是推这一页的那个）；带了 want 而这一页原本不发给它的，
        按 bind_page_target 把那一组改发到它。once 只选这次的收件对话，跳过两处绑定。"""
        alive = {s["sid"]: s for s in self.bridge.alive()}
        if once:
            if once not in alive:
                raise OnceGone("临时选的对话已断开，已取消本次指定")
            return alive[once]
        if not alive:
            raise ValueError("还没有连上的对话：在电脑上的 Claude Code 对话里输入 /ink")
        pt = self.push_target(nb, key)
        if pt:
            if want and want != pt["sid"]:
                if want not in alive:
                    raise TargetGone("选的那个对话")
                self.bind_page_target(nb, key, want)
                return alive[want]
            if pt["sid"] not in alive:
                p = self.push_entry(nb, key)
                raise TargetGone(pt.get("label") or "对话", pushed=not (isinstance(p.get("to"), dict) and p["to"].get("sid")))
            return alive[pt["sid"]]
        t = self.nb_target(nb)
        if not t and not want and len(alive) > 1:
            raise TargetUnset()
        sid = want or (t["sid"] if t else self.bridge.default_target())
        if sid not in alive:
            raise TargetGone(t["label"] if t and t["sid"] == sid else "选的那个对话")
        self.bind_target(nb, sid)
        return alive[sid]

    def seen_sid(self, nb, key=None):
        """「只发新写的」按哪个对话算：这本绑定的（不在了也按它），没绑过按默认的。key：眼前这一页的键，
        推送本子里记了是谁推的页按这一页发往的对话算（几页一起交时都交给它）。"""
        t = self.push_target(nb, key) or self.nb_target(nb)
        return t["sid"] if t else self.bridge.default_target()

    # -- 页面顺序：显示的第几页是什么（见 layout.py）

    def layout_of(self, nb, *, create=True):
        kind, d = self.kind_of(nb), self._nb_dir(nb, create=create)
        if kind == "book":
            with self.pdf_lock:
                n = len(self._doc(nb[5:]))
        elif kind == "board":
            n = len(self.board_index(nb)["pages"])
        elif kind == "scratch":
            idx = d / "index.json"  # 以前的草稿本只记了页数
            n = json.loads(idx.read_text("utf-8")).get("pages", 1) if idx.exists() else 1
        else:
            n = 1
        return layout.Layout(d / "layout.json", kind, n)

    def page_entry(self, nb, i):
        return self.layout_of(nb).entry(int(i))

    def page_key(self, nb, i):
        return self.page_entry(nb, i)["key"]

    def index_of_key(self, nb, key):
        return self.layout_of(nb).index_of(key)

    def page_now(self, nb, i, key=None):
        """平板说的「第 i 页」现在是第几页。带了页的键（2026-11-17 起的平板页面都带）就按键找：别的设备插了页、删了页、
        挪了页而这台平板还没刷新时，页码对不上，键对得上。那一页已经删掉了：ValueError。不带键的（旧页面）照旧是 i。"""
        if not key:
            return int(i)
        if not layout.KEY_RE.match(str(key)):
            raise ValueError("页面信息已过期，请刷新重试")
        j = self.index_of_key(nb, key)
        if j is None:
            raise ValueError(PAGE_DELETED)
        return j

    # -- 书原地更新时页的键重新编号（2026-11-17 用户定）：原文件的页按新版的页码重排（p0003 → p0004），笔迹文件跟着挪；
    #    空白纸的键不变。平板取一页时同时拿到这本书当时更新过几次（gen，见 page_for_tablet），存页、取回答时带回来；
    #    gen 比现在小，说明那一页是更新以前取的，按这之后每次更新记下的新旧页对照（history.json 里的 map）把键换过来再用

    def book_updates(self, nb):
        """这本书原地更新过的那几次（history.json 里不是改名的那几条，按先后）。不是书、没更新过：空的。"""
        if not nb.startswith("book:"):
            return []
        f = self._nb_dir(nb) / "history.json"
        try:
            hist = json.loads(f.read_text("utf-8")) if f.exists() else []
        except ValueError:
            return []
        return [h for h in hist if isinstance(h, dict) and not h.get("renamed")] if isinstance(hist, list) else []

    def book_gen(self, nb):
        """这本书原地更新过几次（不是书是 None）：平板记着它手上每一页是第几次更新以后取的。"""
        return len(self.book_updates(nb)) if nb.startswith("book:") else None

    def key_now(self, nb, key, gen):
        """平板手上那一页的键（gen：取那一页时这本书更新过几次）现在是哪个键。空白纸的键、没更新过的照旧；
        原文件的页按那之后每次更新的新旧页对照一次次换过去。对不上返回 None：那一页在新版里没了、那次更新是对照还没记下以前做的
        （2026-11-17 以前）、gen 比现在还大。"""
        ups = self.book_updates(nb)
        if not key.startswith("p") or gen == len(ups):
            return key
        if not 0 <= gen < len(ups):
            return None
        i = int(key[1:])
        for h in ups[gen:]:
            m = h.get("map")
            if not isinstance(m, list) or i not in m:
                return None
            i = m.index(i)
        return f"p{i:04d}"

    # -- 交稿、回写也按换过的键找页（2026-12-20 C19，《产品定义》177「存页、取 Claude 的回答时带回来」）。文档页的交稿记录多存一个
    #    page_gen：服务按键找到那一页的那一刻这本更新过几次（和 page_key 同一把锁里读的；用户 12-20 点头，只加在文档页上）

    def record_key(self, nb, key, gen):
        """交稿记录（和平板报的位置）里记的那一页现在是哪本、哪个键：(本子, 键)。gen 是记下这个键时这本更新过几次（page_gen）。
        没有 gen 的（这以前的记录、空白本子、推送本子）照旧：只跟改名（current_nb），键不换。每次都从记录里原来的键和版本换
        （不拿换过的键再配旧版本换一次）。换不过来（那一页在新版里没了、那次更新没记对照、gen 比现在还大）抛 BookChanged，话是给 AI 的。"""
        nb = self.current_nb(nb)
        if gen is None or not key or not nb.startswith("book:"):
            return nb, key
        now = self.key_now(nb, str(key), int(gen))
        if now is None:
            raise BookChanged(RECORD_PAGE_GONE)
        return nb, now

    def tablet_page(self, nb, i, key, gen):
        """平板交稿时说的那一页（单页交、快照、重写）：(本子, 它现在是第几页, want)。文档页带了键和 gen（平板取那一页时这本更新过几次）：
        在存页那把锁里换成现在这一版的本子、键（跟改名，按新旧页对照一次次换过去），再按键找第几页；want 是 (键, 现在的 gen)，
        读页时据此核对这中间没再换版。换不过来抛 BookChanged（SEND_PAGE_GONE，平板重新打开这本）。
        没带 gen 的（旧页面）、不是文档的照旧：按键在现在的页序里找（page_now；服务不替它猜版本），want 是 None。"""
        if key and gen is not None and nb.startswith("book:"):
            if not layout.KEY_RE.match(str(key)):
                raise ValueError("页面信息已过期，请刷新重试")
            with self.page_lock:
                nb = self.current_nb(nb)
                gen_now = self.book_gen(nb)
                now = self.key_now(nb, key, int(gen))
                if now is None:
                    raise BookChanged(SEND_PAGE_GONE)
                return nb, self.page_now(nb, 0, now), (now, gen_now)
        return nb, self.page_now(nb, i, key), None

    def gen_moved(self, nb, gen):
        """交稿记录里的 page_gen（gen）记下以后这本又换过版没有（调用方拿着 file_lock：和 update_document 挪笔迹互斥）。没有 gen 的不算。"""
        return gen is not None and self.book_gen(self.current_nb(nb)) != gen

    def withdraw_gone_confirms(self, cards):
        """follow_update 撤下的确认卡片（那一页在新版里没了）：叫醒还在等的 ink_confirm（它回「卡片撤下了」，见 bridge_confirm_wait），
        平板上的卡片收掉；那边已经不等了的，作为一条新消息告诉那个对话（只写 message.txt，同问话卡片晚到的回答）。"""
        b = self.bridge
        for c in cards:
            c["done"].set()
            b.emit("confirmed", id=c["id"])
            print(f"[确认] {c['id']} 问的那一页在新版里没了：卡片撤下")
            if c.get("late") and c.get("sid"):
                sub, d = self.new_sub_dir()
                (d / "message.txt").write_text(say("CONFIRM_GONE_LATE", self.ai_lang(c["sid"])).format(where=c["where"]), "utf-8")
                b.enqueue(c["sid"], sub)

    def drop_submission(self, sub_id):
        """这次交稿写好了、还没交出去就作废（入队前发现换了版）：交稿文件夹清掉，record_owed 给它记的行也拿掉。"""
        shutil.rmtree(self.data / "submissions" / sub_id, ignore_errors=True)
        with self.file_lock:
            rows = self._owed_load()
            keep = [r for r in rows if r["sub"] != sub_id]
            if len(keep) != len(rows):
                write_whole(self._owed_file(), json.dumps(keep, ensure_ascii=False))

    def follow_update(self, nb, mapping, gen_before):
        """书原地更新时，服务里按页的键记着、又不跟着笔迹文件挪的那几样跟着换键（2026-12-20 C19）。调用方（update_document）拿着
        file_lock 和 page_lock，挪笔迹的同一次持锁里换，不留「换完笔迹、还没换键」的空子。mapping：新版第 j 页是旧版第几页。
        - owed.json 的行（采纳了、等 Claude 回报的修改）：键换过去；那一页在新版里没了的行拿掉（那条建议跟着那一页没了）。
        - 排着的单页投递（bridge.single_pages，进状态文件）和交稿时改了「看过」的记录（seen_undo，只在内存里）：键换过去；没了的拿掉
          （新交的别的页不会把它当成同一页的旧稿顶掉）。不加字段。
        - 挂着的确认卡片（进状态文件）：键换过去；没了的撤下（answers 记成都跳过、内存里标 gone，答过的卡片不进状态文件），
          交回撤下的那几张，由调用方在锁外叫醒等着的、发消息。不加字段。
        - 平板报的位置（bridge.where，只在内存里）：没带 gen 的记下更新前的 gen（locate 按 record_key 从它换），不用自己换键。
        返回 (撤下的卡片, 状态文件要不要重存)。"""
        def moved(key):
            if not isinstance(key, str) or not re.fullmatch(r"p\d{4}", key):
                return key  # 空白纸的键不变
            i = int(key[1:])
            return f"p{mapping.index(i):04d}" if i in mapping else None

        names = {}

        def mine(x):
            if isinstance(x, str) and x not in names:
                names[x] = self.current_nb(x)
            return isinstance(x, str) and names[x] == nb

        rows = self._owed_load()
        keep, changed = [], False
        for r in rows:
            if mine(r["nb"]):
                k = moved(r["key"])
                if k != r["key"]:
                    changed = True
                    if k is None:
                        continue
                    r = dict(r, key=k)
            keep.append(r)
        if changed:
            write_whole(self._owed_file(), json.dumps(keep, ensure_ascii=False))
        b, gone, dirty = self.bridge, [], False
        with b.cond:
            for table in (b.single_pages, b.seen_undo):
                for sub, rec in list(table.items()):
                    if isinstance(rec, dict) and mine(rec.get("nb")):
                        k = moved(rec.get("key"))
                        if k is None:
                            table.pop(sub)
                        else:
                            rec["key"] = k
                        dirty = dirty or table is b.single_pages
            for c in b.confirms.values():
                if c["answers"] is None and c.get("key") and mine(c.get("nb")):
                    k = moved(c["key"])
                    if k is None:
                        c["answers"], c["gone"] = [{"skip": True} for _ in c["questions"]], True
                        gone.append(c)
                    else:
                        c["key"] = k
                    dirty = True
            w = b.where
            if w and w.get("key") and "gen" not in w and mine(w.get("nb")):
                w["gen"] = gen_before
        return gone, dirty

    def notebook_info(self, nb):
        kind = self.kind_of(nb)
        if kind == "board" and not self.board_index(nb)["pages"]:
            raise KeyError("AI 还没有推送过页面")
        lay = self.layout_of(nb)
        board = self.board_index(nb)["pages"] if kind == "board" else []
        pdf_h = []
        if kind == "book":
            with self.pdf_lock:
                pdf_h = [round(PAGE_W * p.rect.height / p.rect.width, 1) for p in self._doc(nb[5:])]
        sizes, page_info, source_layouts = [], [], {}
        paper = self.setting(nb, "paper", "portrait")
        hidden = set((self.doc_info(nb) or {}).get("hidden") or []) if kind == "book" else set()
        d = self._nb_dir(nb)
        for k, e in enumerate(lay.pages):
            if "pdf" in e:
                h = pdf_h[e["pdf"]]
            elif "board" in e:
                h = board[e["board"]]["h"]
            else:
                h = blank_height(lay, k, paper, pdf_h)
            sizes.append({"w": PAGE_W, "h": h})
            page_info.append({"key": e["key"], "pdf": e.get("pdf"), "board": e.get("board"),
                              "blank": "pdf" not in e and "board" not in e, "hiddenSlide": e.get("pdf") in hidden})
            if "board" in e and board[e["board"]].get("fullOrigin"):
                origin = dict(board[e["board"]]["fullOrigin"])
                # 按原页的键找现在的页码。一本里可能有很多条来自同一本的回答，页序只读一次。
                src = self.current_nb(origin["nb"])
                if src not in source_layouts:
                    try:
                        source_layouts[src] = (self.nb_title(src), self.layout_of(src))
                    except KeyError:
                        source_layouts[src] = None
                if source_layouts[src]:
                    title, order = source_layouts[src]
                    key = self.key_now(src, origin["key"], origin["gen"]) if "gen" in origin else origin["key"]
                    pos = order.index_of(key)
                    if pos is not None:
                        origin.update(title=title, page=pos + 1)
                page_info[-1].update(blank=True, fullOrigin=origin)
            by = self._pusher(board[e["board"]]) if "board" in e else None
            if by:  # 推送的页记着是谁推的（2026-11-17 起）：平板据此算这一页发往谁（改发过的看 to），抽屉里那一行翻页跟着变
                page_info[-1]["push"] = {k: by.get(k) for k in ("sid", "label", "cwd", "ai")}
                to = board[e["board"]].get("to")
                if isinstance(to, dict) and to.get("sid"):
                    page_info[-1]["to"] = to
            if self.reply_waiting(nb, e["key"]):  # 有 Claude 写回、还没落到纸上的回答：平板在页码旁标「别的页有新回答」
                page_info[-1]["newAns"] = True
            n_ans = self.answer_count(d / (layout.file_stem(e["key"]) + ".json"))
            if n_ans:  # 这一页上有几条没擦掉的长回答（圈号）：卡片里的上一条、下一条跨页时找下一页用（2026-11-16 夜）
                page_info[-1]["ans"] = n_ans
        info = {"id": nb, "title": self.nb_title(nb), "kind": kind, "pages": len(lay.pages), "sizes": sizes,
                "pageInfo": page_info, "hidden": len(lay.hidden), "paper": self.setting(nb, "paper", "portrait"),
                "flow": bool(self.setting(nb, "flow", kind == "book")),  # 连续阅读：书（导入的文档）默认开
                "flowSet": self.setting(nb, "flow") is not None,  # 这本上明确选过没有：平时的页面没选过就按连续
                "local": self.is_local(nb),  # 只在本地：不发给 Claude
                "target": self.nb_target(nb)}  # 这本发往的对话（没绑过是 None）
        if kind == "board":
            info["titles"] = [board[e["board"]]["title"] if "board" in e else "空白页" for e in lay.pages]
        if kind == "book":
            name = nb[5:]
            info["v"] = int(self.book_path(name).stat().st_mtime)
            info["gen"] = self.book_gen(nb)  # 原地更新过几次：平板取来的页记着它，存页时带回（见 put_page）
            src = self.sources().get(name)
            if src:
                info["source"] = Path(src["src"]).name
                info["sourceDir"] = real_dir(Path(src["src"]).parent)  # 选对话的单子里把这个文件夹的对话排在最前（2026-11-17）
                info["sourceChanged"] = self.source_changed(name)
                info["savePdf"] = self.pdf_source(name) is not None
                info["saved"] = src.get("saved")
                info["undo"] = self.undo_brief(src["src"])  # 能撤回的上一次修改（没有是 None）
            info["undone"] = self.undone_ids()  # 撤回过的修改：纸上那几条「已改」写成「已撤回」
            info["hiddenMissing"] = self.hidden_missing(nb)
            ch = self.changes(nb)
            if ch:  # 按原文件页号记的改动；edit：这次换新版是哪一次改文件，undo：是撤回换回去的
                info["changes"] = {"t": ch["t"], "from": ch.get("from"), "to": ch.get("to"), "edit": ch.get("edit"),
                                   "undo": bool(ch.get("undo")),
                                   "pages": {j: {"status": p["status"], "boxes": p["boxes"], "old": p["old"]}
                                             for j, p in ch["pages"].items() if p["status"] != "same"}}
        return info

    def add_page(self, nb):
        """在本子最后加一张空白页（所有本子都行）。"""
        with self.file_lock:
            lay = self.layout_of(nb)
            lay.insert_blank(len(lay.pages) - 1)
            lay.save()
        return self.notebook_info(nb)

    def insert_page(self, nb, after, orient=None, after_key=None):
        """在第 after 页后插一张空白纸。after_key（2026-11-17 起的平板页面都带）：平板以为第 after 页是哪一页（页的键）；
        按键找它现在是第几页——别的设备插了页、删了页、挪了页而平板还没刷新时，空白纸照样插在平板上那一页后面；那一页已经删掉了就不插。"""
        with self.file_lock:
            lay = self.layout_of(nb)
            if after_key:
                after = lay.index_of(after_key)
                if after is None:
                    raise ValueError(PAGE_DELETED)
            i = lay.insert_blank(int(after), orient)
            lay.save()
        return i

    def delete_page(self, nb, i, key=None):
        """删第 i 页（放进删掉的页里，能还原）。key（2026-11-17 起的平板页面都带）：平板以为第 i 页是哪一页；按键删，
        页序在别处改过时不删错页。那一页已经删掉了（别的设备上删的）：什么都不做，返回 None。"""
        with self.file_lock:
            lay = self.layout_of(nb)
            if key:
                i = lay.index_of(key)
                if i is None:
                    if any(h["entry"]["key"] == key for h in lay.hidden):
                        return None
                    raise KeyError("没有这一页")
            e = lay.delete(int(i))
            lay.save()
        return e

    def restore_page(self, nb, key):
        with self.file_lock:
            lay = self.layout_of(nb)
            i = lay.restore(key)
            lay.save()
        return i

    def move_page(self, nb, i, j, key=None):
        """把第 i 页挪到第 j 页（j 按挪完以后的位置算；侧边栏里拖缩略图，2026-11-16 用户定）。只改页序（layout.json），
        页的键不变，各页的笔迹文件不动、不改名。key：平板以为第 i 页是哪一页（页的键）；对不上说明页序在别处改过了，不挪。
        书里的横版空白纸和前面最近一页文档页一样大（blank_height）：挪完前面换了一页、算出来的高度变了的，把原来的高度记进它的页序，
        纸不因挪页变大变小（转过的页、写到纸边的字都还对得上）。返回挪完后它是第几页。"""
        with self.file_lock:
            lay = self.layout_of(nb)
            if key and lay.entry(int(i))["key"] != key:
                raise ValueError("页面顺序已在别处改动，重新打开后再移动")
            before = self._blank_heights(nb, lay)
            j = lay.move(int(i), int(j))
            after = self._blank_heights(nb, lay)
            for e in lay.pages:
                if e["key"] in before and after.get(e["key"]) != before[e["key"]]:
                    e["h"] = before[e["key"]]
            lay.save()
        self.schedule_paper(nb)  # 原稿、往来稿按新的页序重出
        return j

    def _blank_heights(self, nb, lay):
        """书里各张空白纸现在算出来的高度 {键: 高}；别的本子的空白纸高度和位置无关，返回空的。"""
        if self.kind_of(nb) != "book":
            return {}
        with self.pdf_lock:
            pdf_h = [round(PAGE_W * p.rect.height / p.rect.width, 1) for p in self._doc(nb[5:])]
        paper = self.setting(nb, "paper", "portrait")
        return {e["key"]: blank_height(lay, k, paper, pdf_h) for k, e in enumerate(lay.pages) if "pdf" not in e}

    def hidden_pages(self, nb):
        """已删的页，最近删的在前。文档页另带 gen（这时这本更新过几次）：平板点「还原」时带回来，换过版也还原的是这一页。"""
        with self.file_lock:
            lay = self.layout_of(nb)
            gen = {"gen": self.book_gen(nb)} if nb.startswith("book:") else {}
        board = self.board_index(nb)["pages"] if self.kind_of(nb) == "board" else []
        out = []
        for h in reversed(lay.hidden):
            e = h["entry"]
            label = (f"原文件第 {e['pdf'] + 1} 页" if "pdf" in e else board[e["board"]]["title"] if "board" in e
                     else "空白页")
            f = self._key_file(nb, e["key"])
            ink = f.exists() and pages.has_ink(json.loads(read_whole(f)))
            out.append({"key": e["key"], "label": label, "ink": ink, "t": h["t"], **gen})
        return out

    def _key_file(self, nb, key, suffix=".json"):
        return self._nb_dir(nb) / (layout.file_stem(key) + suffix)

    def _page_file(self, nb, i, suffix=".json"):
        return self._key_file(nb, self.page_key(nb, i), suffix)

    def load_page(self, nb, i):
        return self.page_with_key(nb, i)[1]

    def number_submitted_reads(self, nb, key, page, gen=None):
        missing = [r for r in page.get("reads") or [] if isinstance(r, dict) and isinstance(r.get("fix"), dict) and not r.get("pid")]
        if not missing:
            return
        # 只有显式交稿才补旧更正的段号。重新拿锁读当前文件，避免覆写这期间又存的笔迹。
        with self.page_lock:
            if gen is not None and self.book_gen(nb) != gen:
                # 读页以后、补号以前文档换了版（2026-12-20 C19 独立审查）：按新旧页对照换到现在的键；那一页没了就不补，
                # 不写到新版里占了这个键的别的页上（这次交稿随后在写记录前核版本时作废）
                key = self.key_now(nb, key, gen)
                if key is None:
                    return
            path = self._key_file(nb, key)
            if path.exists():
                current = json.loads(read_whole(path))
                if paragraphs.number_reviews(current.get("reads") or []):
                    write_whole(path, json.dumps(current, ensure_ascii=False))
                # 交稿快照只能引用真正分到那条读法上的号；两次读盘之间撤销或改动的留给下次。
                assigned = {r["fix"]["id"]: r["pid"] for r in current.get("reads") or [] if isinstance(r, dict)
                            and isinstance(r.get("fix"), dict) and r["fix"].get("id") and r.get("pid")}
                for r in missing:
                    if r["fix"].get("id") in assigned:
                        r["pid"] = assigned[r["fix"]["id"]]

    def page_with_key(self, nb, i):
        """第 i 页的键和页面数据（JSON 文本）：页序只读一次，键和数据一定是同一页的（平板据此记住手上这一页是哪一页，存的时候按键存）。"""
        key = self.page_key(nb, i)
        f = self._key_file(nb, key)
        if f.exists():
            return key, read_whole(f)
        return key, json.dumps({"v": 1, "strokes": [], "ai": [], "reads": []})

    def page_for_tablet(self, nb, i):
        """平板取第 i 页（GET /api/page）：(键, 这本书更新过几次（不是书是 None）, 页面数据)。拿着存页那把锁读：
        书正在原地更新、挪笔迹文件时等它挪完，三样一定是同一时刻的（见 update_document）。"""
        with self.page_lock:
            key, text = self.page_with_key(nb, i)
            return key, self.book_gen(nb), text

    def save_page(self, nb, i, body, client=""):
        """存平板发来的第 i 页（按页码；平板现在按页的键存，见 put_page）。返回存好后的版本号。"""
        return self.put_page(nb, i, body, client)["rev"]

    def put_page(self, nb, i, body, client="", key=None, gen=None, seq=None):
        """存平板发来的一页（PUT /api/page）。页面带版本号 rev 和最后写它的设备 by：
        平板发来的 rev 落后于文件、而文件又是别的设备写的，说明这一页在别处改过了——不覆盖，
        把这份另存到 data/conflicts/，抛 Conflict（平板据此载入新版本）。同一台设备连着存几次不算冲突。
        没带 rev 的（旧版平板页面）照旧直接存。

        key（2026-11-17 用户定，平板页面从这时起都带）：这一页的键。按键存，不按页码：两台设备同时开着同一本，
        一台插了页、删了页、挪了页，另一台还没刷新就接着写，它的字照样存到它原来那一页上。
          键在页序里：存到那一页，at 是它现在是第几页（和平板发来的页码不一样，平板就知道页序变了）；
          键在删掉的页里：存进那一页（还原时字都在，不写到别的页上），deleted 为 True、at 为 None；
          哪里都没有（不认识的键、书更新后没了的页）：一个字都不写，这份另存到 data/conflicts/，抛 PageGone。
        不带 key 的（还开着的旧页面）照旧按页码 i 存。版本冲突的处理两种一样。

        gen（2026-11-17 用户定，文档页才带）：平板取这一页时这本书更新过几次。书在那之后原地更新过（平板还没换成新版就存了），
        先按新旧页对照把键换成新版里的键（key_now），再照上面的规矩存：更新时这一页以前的笔迹已经挪到了新键上，平板这份是在它上面
        接着写的，就存到那里；别的设备在更新以后改过它，照旧算冲突另存。换不过来的（那一页在新版里没了……）一个字都不写，
        另存到 data/conflicts/，抛 PageGone。书换新版时跟着改了名的，存到改名以后的那本（current_nb）。
        seq（2026-12-14 修存盘丢字）：这台平板的存盘序号，同一个页面里只增不减、同一份重试同一个号。比这台在这一页上见过的
        小，就是先发出的旧份后到了：不写，返回里 stale 为 True、rev 为 None。不带的照旧。
        页面数据里的 landed（2026-12-30 加的，平板页面还没接上，现在没有页面带它）：这一份里已经落好的是待处理队列里的哪几份（take_pending 给的标记）。存成了才从队列里删掉；
        没存成（冲突另存、那一页没了、旧份后到）就留着，平板再取、再落。它只是捎来的话，不写进页面文件，也不进另存的那份。
        返回 {rev, at, deleted, key（实际存到的键）, gen（现在更新过几次；不是书是 None）}。"""
        page = json.loads(body)
        if not isinstance(page, dict) or not isinstance(page.get("strokes"), list):
            raise ValueError("页面数据格式不对")
        if key and gen is not None and nb.startswith("book:") and layout.KEY_RE.match(str(key)):
            now = self.current_nb(nb)
            if self.key_now(now, key, int(gen)) is None:
                self.key_back(now, key, int(gen))  # 要比较旧版 PDF 的在拿锁以前先比好（记在内存里），免得别的存页等着
        landed = page.pop("landed", None)
        if landed is None:
            return self._put_page(page, body, nb, i, client, key, gen, seq)
        body = json.dumps(page, ensure_ascii=False, separators=(",", ":"))
        # 存页和删队列在同一次 file_lock 里：换版会把待处理文件跟着笔迹挪到新键上，中间不能让它插进来
        with self.file_lock:
            res = self._put_page(page, body, nb, i, client, key, gen, seq)
            if not res.get("stale") and isinstance(landed, list):
                if gen is not None:
                    nb = self.current_nb(nb)
                try:
                    self.drop_pending(self._key_file(nb, res["key"] or self.page_key(nb, i), ".pending.json"), landed)
                except Exception as e:  # noqa: BLE001 - 字已经存好了：队列没删成只是下次可能再取到，不能让平板以为没存上
                    print(f"[存页] 字存好了，待处理队列没有删成：{type(e).__name__}")
        return res

    def drop_pending(self, f, marks):
        """平板说这几份（take_pending 给的标记）已经落好、存进页面了：从待处理文件里删掉。调用方拿着 file_lock。"""
        marks = {m for m in marks if isinstance(m, str)}
        for m in marks:
            self.pend_lent.pop((str(f), m), None)
        if not marks or not f.exists():
            return
        entries = self.read_pending(f)
        keep = [p for p in entries if not isinstance(p, dict) or p.get("fullId") or pending_mark(p) not in marks]
        if len(keep) != len(entries):
            self.keep_pending(f, entries, keep)

    def read_pending(self, f):
        """待处理文件里还没取走的几份。平时就是文件里的全部；取走了、文件却一直改不动的那几份（keep_pending 记着）不算。"""
        entries = json.loads(read_whole(f))
        gone = self.pend_gone.get(str(f))
        return [p for p in entries if pending_mark(p) not in gone] if gone and isinstance(entries, list) else entries

    def keep_pending(self, f, entries, keep):
        """取走、落好几份以后，把待处理文件从 entries（read_pending 读出来的）改成只剩 keep（没有了就删掉）。调用方拿着 file_lock。不往外抛：那几份已经要交给平板了，
        这里报错平板就拿不到（2026-12-30）。别的请求正开着它读：等一等再试；一直占着，就在原地改写（Windows 上读着的文件不让删、不让换，
        但能写；空列表和没有这个文件一样）；连写都不让，就在内存里记下这几份取走了，下次不再给，等能改时再清（服务重启就忘了，暂定）。"""
        text = json.dumps(keep, ensure_ascii=False)
        try:
            try:
                write_whole(f, text) if keep else remove_whole(f)
            except PermissionError:
                f.write_text(text, "utf-8")
        except OSError as e:
            taken = {pending_mark(p) for p in entries} - {pending_mark(p) for p in keep}
            self.pend_gone[str(f)] = self.pend_gone.get(str(f), set()) | taken
            print(f"[待处理] 文件一直被占着，取走的几份先记在内存里：{type(e).__name__}")
        else:
            self.pend_gone.pop(str(f), None)

    def _put_page(self, page, body, nb, i, client, key, gen, seq):
        """put_page 的本体：page 是解开、验过的 body。"""
        merged = back = False
        with self.page_lock:
            at, deleted, gen_now = int(i), False, None
            if key:
                if not layout.KEY_RE.match(str(key)):
                    raise ValueError("页面信息已过期，请刷新重试")
                if gen is not None:  # 不带 gen 的（这以前的页面）照旧：不跟改名，不换键
                    nb = self.current_nb(nb)
                gen_now = self.book_gen(nb)
                if gen is not None and gen_now is not None:
                    now_key = self.key_now(nb, key, int(gen))
                    if now_key is None:  # 那一页没了又撤回来了的：存回它上面（2026-12-30）
                        now_key = self.key_back(nb, key, int(gen))
                        back = now_key is not None
                    if now_key is None:
                        keep = self._keep_aside(self._key_file(nb, key), body)
                        print(f"[存页] 《{self.nb_title(nb)}》更新成了新版，平板上更新以前的那一页（{key}）在新版里对不上；这份另存为 {keep.name}")
                        raise PageGone(BOOK_PAGE_GONE.format(keep.name))
                    key = now_key
                lay = self.layout_of(nb)
                f = self._key_file(nb, key)
                at = lay.index_of(key)
                if at is None:
                    deleted = any(h["entry"]["key"] == key for h in lay.hidden)
                    if not deleted:
                        keep = self._keep_aside(f, body)
                        print(f"[存页] 《{self.nb_title(nb)}》里已经没有平板要存的那一页（{key}）；这份另存为 {keep.name}")
                        raise PageGone(f"这一页已不存在，刚写的字已另存在电脑上：data/conflicts/{keep.name}")
            else:
                f = self._page_file(nb, i)
            if seq is not None and client:
                # 同一台平板发来的、序号比已经见过的小：是先发出的旧份后到了（新的那份已经存过或已经另存），
                # 一笔不写、不另存、不回 409（回 409 平板会把屏幕上的页换成电脑上的）。放在冲突判断前面。
                # 相等的是同一份重试（回话丢了），照常存。只记在内存里：服务重启后记不住，没带序号的旧页面照旧（已知限制）
                sk = (client, str(f))
                if seq < self.save_seq.get(sk, -1):
                    print(f"[存页] 同一台平板先发出的一份存盘后到了（序号 {seq}），比已经存过的旧，没有写")
                    return {"stale": True, "rev": None, "at": None, "deleted": deleted, "key": key, "gen": gen_now}
                self.save_seq[sk] = seq
                self.save_seq.move_to_end(sk)
                while len(self.save_seq) > self.OP_KEEP:
                    self.save_seq.popitem(last=False)
            before = read_whole(f) if f.exists() else None
            try:
                cur = json.loads(before) if before else {}
            except ValueError:
                cur = {}
            cur_rev, cur_by = int(cur.get("rev") or 0), cur.get("by") or ""
            base = page.get("rev")
            clash = isinstance(base, int) and base != cur_rev and cur_by != client
            if back and before is not None:
                # 没了又回来的页：中间断过，「同一台连着存」「版本号一样」都不作数。电脑上的每一笔平板这份里都有才直接存，否则照冲突办
                mine = {x.get("id") for x in page["strokes"] if isinstance(x, dict)}
                clash = base != cur_rev or any(x.get("id") not in mine for x in cur.get("strokes") or [])
            if clash:
                if content_of(page) == content_of(cur):
                    # 同一份内容又来了一次：上一次其实存上了，只是平板没等到回话（页面被切走、关掉了），重开后拿着留的那份来补存。
                    # 不算别的设备改过，也不用再写；版本号不动。
                    return {"rev": cur_rev, "at": None if deleted else at, "deleted": deleted, "key": key, "gen": gen_now, "unchanged": True}
                # 两边各加了东西（2026-12-13 阶段 3）：别处只多了 AI 的蓝字（另一台落下的、看全文记下的去向），平板只多了新写的笔迹——
                # 合在一起存，不另存。判不清的照旧另存（merge_offline）
                both = merge_offline(cur, page)
                if both is None:
                    keep = self._keep_aside(f, body)
                    where = self.page_label(nb, at) if at is not None else f"《{self.nb_title(nb)}》里删掉的一页"
                    print(f"[冲突] {where} 在别的设备上改过了；这份另存为 {keep.name}")
                    raise Conflict(f"这一页在别的设备上改过了。你这边没存上的改动另存在电脑上：data/conflicts/{keep.name}")
                page, merged = both, True
                where = self.page_label(nb, at) if at is not None else f"《{self.nb_title(nb)}》里删掉的一页"
                print(f"[冲突] {where} 两边各加了东西（这边新写的字、别处落下的蓝字），合在一起存了")
            elif isinstance(base, int) and base < self.merged_at.get(str(f), -1) and cur_by == client:
                # 这一页刚合并过，同一台又拿合并以前的版本号来存：是合并那次存盘发出后又写了字、在合并以前拼好的那份，后到了。
                # 照「同一台连着存」覆盖，但先照 merge_offline 判一次，合进来的蓝字、读法（服务器那份多出来的）补回去——
                # 那几条早已从待处理队列取走，平板这时关掉就再也没有了。判不清的照旧直接覆盖（原来的行为）。
                # 只对最近合并过的页这样做（暂定）：同一台连着存时电脑上多出平板没有的 ai，只有合并这一个来路；
                # 别的页上「同一台连着存」一字不改，免得它碰到以前没碰过的情形（比如同一台两份存盘到达的先后乱了）。
                both = merge_offline(cur, page)
                if both is not None and (both.get("ai") != page.get("ai") or both.get("reads") != page.get("reads")):
                    page = both
                    where = self.page_label(nb, at) if at is not None else f"《{self.nb_title(nb)}》里删掉的一页"
                    print(f"[存页] {where} 刚合并过；合并以前拼的那份后到，合进来的蓝字补回去了")
            if isinstance(base, int) and base < cur_rev and cur_by == client:
                # 同一台设备在建全文页前发出的存盘，可能比建页请求晚到。保留服务刚记下的去向。
                links = {a["id"]: a["moved"] for a in cur.get("ai") or [] if is_badge(a) and a.get("id")
                         and isinstance(a.get("moved"), dict) and isinstance(a["moved"].get("nb"), str) and a["moved"].get("key")}
                for a in page.get("ai") or []:
                    if is_badge(a) and a.get("id") in links and not a.get("moved"):
                        dest = links[a["id"]]
                        try:
                            exists = self.index_of_key(dest["nb"], dest["key"]) is not None
                        except KeyError:
                            exists = False
                        if exists:
                            a["moved"] = dest
                            a.pop("spread", None)
            # 正在路上的旧存页可能还没收到确认事件。撤销过的读法也带回 cardId，不能把它又确认一次。
            cards = [r for r in cur.get("reads") or [] if isinstance(r, dict) and r.get("cardId")
                     and (r.get("fix") or {}).get("id") == r["cardId"]]
            if cards:
                paragraphs.apply_card_reviews(page, cards)
            page["rev"], page["by"] = cur_rev + 1, client
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(page, ensure_ascii=False, separators=(",", ":")), "utf-8")
            known = {r["fix"]["id"] for r in cur.get("reads") or [] if isinstance(r, dict)
                     and isinstance(r.get("fix"), dict) and r["fix"].get("id")}
            changes = [r for r in page.get("reads") or [] if isinstance(r, dict) and isinstance(r.get("fix"), dict)
                       and r["fix"].get("id") and r["fix"]["id"] not in known]
            retry_busy(lambda: os.replace(tmp, f))  # 别的请求正开着这一页读（数本子里的回答、画图……都不拿存页锁）
            if changes:
                try:
                    self.add_corrections({"nb": nb, "questions": [r["fix"] for r in changes]}, changes)
                except Exception:
                    # 两份要一起存好才算成功。还原页面版本，让平板照原来的存页路径重试。
                    if before is None:
                        remove_whole(f)
                    else:
                        write_whole(f, before)
                    raise
            self.schedule_paper(nb)
            if not deleted:
                self.prep_reco.saved(f, cur.get("strokes") or [], page["strokes"])
            if deleted:
                print(f"[存页] 《{self.nb_title(nb)}》里删掉的一页（{key}）上又写了字：存进了那一页，还原后能看到")
            result = {"rev": page["rev"], "at": None if deleted else at, "deleted": deleted, "key": key, "gen": gen_now}
            if merged:
                result["merged"] = page  # 合好以后的整页：平板据此显示合起来的样子（api_put_page 带回去）
                self.merged_at[str(f)] = page["rev"]
                self.merged_at.move_to_end(str(f))
                while len(self.merged_at) > self.OP_KEEP:
                    self.merged_at.popitem(last=False)
        # 落盘后再从队列拿掉全文。先放开存页锁，和其他地方一样按文件锁、存页锁的顺序办。
        full_ids = {a.get("id") for a in page.get("ai") or [] if isinstance(a, dict) and a.get("full")}
        if full_ids:
            with self.file_lock:
                pending = f.with_suffix(".pending.json")
                if pending.exists():
                    entries = self.read_pending(pending)
                    keep = [p for p in entries if not isinstance(p, dict) or p.get("fullId") not in full_ids]
                    if len(keep) != len(entries):
                        self.keep_pending(pending, entries, keep)
        return result

    def _keep_aside(self, f, body):
        """没存进本子的那份（版本冲突、那一页已经不在了）另存到 data/conflicts/，返回文件路径。"""
        d = self.data / "conflicts"
        d.mkdir(exist_ok=True)
        keep = d / f"{f.parent.name}-{f.stem}-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}.json"
        keep.write_text(body if isinstance(body, str) else body.decode("utf-8"), "utf-8")
        return keep

    # -- 原稿与往来稿（2026-11-08 用户提出）：每本纸在 paper_dir/<本子名>/ 下有两份 PDF——原稿.pdf 只有我写的
    #    （黑字、红字），往来.pdf 再加上 Claude 的蓝字（横划掉的画淡，橡皮擦掉的不画；长回答在纸上只是圈号，
    #    全文另起一页「第 N 页的回答」紧跟在那一页后面）。存页后停笔一会儿重出；
    #    服务启动时把上次之后改过的补上

    def schedule_paper(self, nb):
        if not self.paper_dir:
            return
        with self._paper_lock:
            old = self._paper_timers.pop(nb, None)
            if old:
                old.cancel()
            t = threading.Timer(self.paper_delay, self.export_paper, [nb])
            t.daemon = True
            self._paper_timers[nb] = t
            t.start()

    def paper_folder(self, nb):
        title = self.nb_title(nb)
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .")[:80] or "本子"
        if sum(1 for it in self.notebooks() if it.get("title") == title) > 1:  # 同名的几本：各用各的文件夹，不互相盖掉
            name += "（" + self._nb_dir(nb).name.split("-")[-1][:8] + "）"
        return self.paper_dir / name

    def export_paper(self, nb):
        """导出这一本的原稿.pdf 和往来.pdf，返回所在文件夹；只导出写过东西的页，一页都没有就不出。
        出错（比如文件正被别的程序打开占着）只打印一行，下次存页时再试。"""
        with self._paper_lock:
            self._paper_timers.pop(nb, None)
        if not self.paper_dir:
            return None
        try:
            lay, items = self.layout_of(nb), []
            for i in range(len(lay.pages)):
                page = json.loads(self.load_page(nb, i))
                if not pages.has_ink(page) and not any(not a.get("erasedAt") for a in page.get("ai") or []):
                    continue
                base_h, bg = self.page_base(nb, i, page)
                items.append((page, base_h, bg, i + 1))  # 页码写在往来稿的「第 N 页的回答」里
            if not items:
                return None
            d = self.paper_folder(nb)
            d.mkdir(parents=True, exist_ok=True)
            blank = self.blank_nb(nb)  # 空白本子：整页是纸，没有右边那一栏
            pages.export_pdf(items, d / "原稿.pdf", ai=False, blank=blank)
            pages.export_pdf(items, d / "往来.pdf", ai=True, blank=blank)
            return d
        except Exception as e:  # noqa: BLE001 - 导出失败不影响存页
            print(f"[纸] 《{self.nb_title(nb)}》的原稿、往来稿没导出：{e}")
            return None

    def pad_pdf(self, nb, scope, i=None, key=None, mode="all", gen=None):
        """给平板拿走的 PDF（存到平板，2026-11-24）：锁内按同一份页序取笔迹和底图；锁外生成，不留下底图缓存、往来稿或本子文件。
        画法和往来稿一样（pages.export_pdf）：纸面照平板上看到的样子——收着的长回答是圈号，摊在纸上的照样摊着——
        保留全部时每页的长回答全文另跟一页。"""
        if mode not in COPY_MODES:
            raise ValueError("复制选项无效，请重新选择")
        if not nb or scope not in ("nb", "page"):
            raise ValueError("请选择本子和要存的页")
        items = []
        with self.file_lock, self.page_lock:
            if key and layout.KEY_RE.fullmatch(key):  # 存这一页：平板手上可能还是旧版的键
                nb, key = tablet_op_page(self, nb, key, gen)
            if nb not in self.nb_ids():
                raise KeyError(f"没有这个本子：{nb}")
            lay = self.layout_of(nb, create=False)
            blank = self.blank_nb(nb)
            indices = range(len(lay.pages))
            if scope == "page":
                if key:
                    if not layout.KEY_RE.fullmatch(key):
                        raise ValueError("页面信息已过期，请刷新重试")
                    i = lay.index_of(key)
                    if i is None:
                        raise ValueError(PAGE_DELETED)
                elif i is None or not str(i).isascii() or not str(i).isdecimal():
                    raise ValueError("页码无效")
                i = int(i)
                if i not in indices:
                    raise ValueError(f"没有第 {i + 1} 页")
                indices = [i]
            for idx in indices:
                entry = lay.entry(idx)
                src = lay.path.parent / (layout.file_stem(entry["key"]) + ".json")
                page = copy_page_data(json.loads(read_whole(src)) if src.exists() else {}, mode)
                if not pages.has_ink(page) and not page["ai"]:
                    if scope == "nb":
                        continue
                    if blank:
                        raise ValueError("这一页还没有写东西")
                base_h, bg = self.page_base(nb, idx, page, lay=lay, cache=False)
                items.append((page, base_h, bg, idx + 1))
        if not items:
            raise ValueError("这本还没有写过东西的页")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "thinkpaper.pdf"
            pages.export_pdf(items, out, ai=mode == "all", blank=blank)
            return out.read_bytes()

    def export_stale_papers(self):
        """服务启动时：上次导出之后改过的本子补导一遍（比本子目录里页面文件和往来.pdf 的修改时间）。"""
        if not self.paper_dir:
            return
        for it in self.notebooks():
            nb = it["id"]
            try:
                # 只看页面文件：记「哪条更正说过了」「确认过的词」的两种文件变了，纸没变，不用补导
                files = [f for f in self._nb_dir(nb).glob("*.json")
                         if f.name not in ("seen.json", "settings.json", "confirmed-terms.json") and not f.name.endswith(".read-sent.json")]
                newest = max((f.stat().st_mtime for f in files), default=0)
                out = self.paper_folder(nb) / "往来.pdf"
                if newest and (not out.exists() or out.stat().st_mtime < newest):
                    self.export_paper(nb)
            except Exception as e:  # noqa: BLE001
                print(f"[纸] 补导《{it.get('title')}》没成功：{e}")

    def page_label(self, nb, i, reader=None, lang="zh"):
        """「页面：」那句说的是哪一页。reader：收这条消息的对话；推送页不是它推的（推它的那个不在了、用户改发了），说成另一个对话推的。
        lang：给 AI 的那几处传收消息的对话的语言（App.ai_lang）；同一句也发给平板（事件的 label、确认卡片上的 where），事件的 label 照旧中文，确认卡片的 where 按来取的平板的语言（confirm_public）。"""
        lay = self.layout_of(nb)
        e, title = lay.entry(int(i)), ai_name(self.nb_title(nb), lang)
        if nb.startswith("book:"):
            if "pdf" in e:
                orig = "" if e["pdf"] == i else say("LABEL_ORIG", lang).format(n=e['pdf'] + 1)
                hid = say("LABEL_HIDDEN", lang) if e["pdf"] in set((self.doc_info(nb) or {}).get("hidden") or []) else ""
                z = (self.sources().get(nb[5:]) or {}).get("zotero")
                cite = ""
                if z:  # 从 Zotero 导入的：说明是哪篇文献，Claude 需要时可以按条目号去查
                    who = " · ".join(x for x in (z.get("creators"), z.get("year"), z.get("type")) if x)
                    cite = say("LABEL_CITE", lang).format(who=who, title=z.get('title'), item=z.get('item'))
                return say("LABEL_DOC", lang).format(title=title, no=i + 1, orig=orig, hid=hid, cite=cite)
            prev = next((x["pdf"] for x in reversed(lay.pages[:i]) if "pdf" in x), None)
            where = say("LABEL_AFTER", lang).format(n=prev + 1) if prev is not None else say("LABEL_FRONT", lang)
            return say("LABEL_INSERTED", lang).format(title=title, no=i + 1, where=where)
        if self.kind_of(nb) == "board":
            if "board" in e:
                p = self.board_index(nb)["pages"][e["board"]]
                by = self._pusher(p)
                if by and reader and by["sid"] != reader:
                    who = say("LABEL_OTHER_IN", lang).format(label=by['label']) if by.get("label") else say("LABEL_OTHER", lang)
                    return say("LABEL_PUSHED_BY", lang).format(who=who, title=p['title'])
                return say("LABEL_PUSHED_YOU", lang).format(title=p['title'])
            return say("LABEL_BOARD_BLANK", lang).format(title=title, no=i + 1)
        return say("LABEL_BLANK", lang).format(title=title, no=i + 1)

    def page_role(self, nb, i, reader=None):
        """这一页是谁的内容（给 Claude 判断角色用）：blank 空白纸、zotero 文献、editable 能改的文档（带原文件）、
        pdf 说不准的 PDF（带原文件）、board 收消息的对话自己推送的、board_other 别的对话推送的（reader 是收消息的对话；
        2026-11-17 以前推的没记是谁推的，照旧算 board）。"""
        kind = self.kind_of(nb)
        e = self.page_entry(nb, i)
        if kind == "board":
            if "board" not in e:
                return {"page": "blank"}
            p = self.board_index(nb)["pages"][e["board"]]
            by = self._pusher(p)
            role = {"page": "board"}
            if by and reader and by["sid"] != reader:
                role = {"page": "board_other", "by": by.get("label") or ""}
            if p.get("fullOrigin"):
                role["fullOrigin"] = p["fullOrigin"]
            return role
        if kind != "book" or "pdf" not in e:
            return {"page": "blank"}
        info = self.sources().get(nb[5:]) or {}
        if info.get("zotero"):
            return {"page": "zotero"}
        src = info.get("src")
        if src and Path(src).suffix.lower() in EDITABLE_EXT:
            return {"page": "editable", "src": src}
        return {"page": "pdf", "src": src} if src else {"page": "pdf"}

    def page_text(self, nb, i):
        """这一页的书本原文；不是文档页（空白纸、推送页）返回空串。"""
        if nb.startswith("book:") and fitz is not None:
            e = self.page_entry(nb, i)
            if "pdf" in e:
                return self.book_text(nb[5:], e["pdf"])
        return ""

    def page_thumb(self, nb, i):
        """侧边栏里的页面缩略图（底图 + 笔迹，宽约 170 像素），按页文件和底图的版本缓存。
        文档页、推送页只画到正文区的右边（PAGE_W）；空白本子整页是纸，写到原来那一栏位置的字也画进来（阶段 E；缓存的键带 b2，换掉以前的）。"""
        e = self.page_entry(nb, i)
        f = self._key_file(nb, e["key"])
        blank = self.blank_nb(nb)
        ver = f"{nb}|{e}|{f.stat().st_mtime if f.exists() else 0}|{self.book_path(nb[5:]).stat().st_mtime if nb.startswith('book:') else 0}"
        ver += "|b2" if blank else ""
        out = self.data / "cache" / f"thumb-{hashlib.sha1(ver.encode()).hexdigest()[:20]}.png"
        if not out.exists():
            page = json.loads(self.load_page(nb, i))
            base_h, bg = self.page_base(nb, i, page)
            bare = dict(page, ai=[])
            right, bottom = pages.content_extent(bare, base_h, blank=blank)
            left, top = pages.content_origin(bare, blank=blank)
            right = right if blank else PAGE_W
            pages.render_page(bare, str(out), base_h, bg, (), 170 / (right - left),
                              [left, top, right, max(base_h, min(bottom, base_h * 1.6))], blank=blank)
        return out.read_bytes()

    # -- Claude 写回的批注：先放进每页的待处理文件，平板打开那一页时排版（按页的键存，插页、删页不影响）

    def add_pending(self, nb, key, entry):
        with self.file_lock:
            f = self._key_file(nb, key, ".pending.json")
            items = self.read_pending(f) if f.exists() else []
            items.append(entry)
            f.write_text(json.dumps(items, ensure_ascii=False), "utf-8")
            self.pend_gone.pop(str(f), None)

    def echo_full_reply(self, nb, key, entry, originals):
        """全文页照常收下整轮。只把带话的几条排到原页，圈号等平板落下时再认。"""
        if self.kind_of(nb) != "board":
            return
        with self.file_lock:
            origin = (self.push_entry(nb, key) or {}).get("fullOrigin")
            if not origin:
                return

            def anchor(it):
                a = _anchor_of(it)
                return "g" + a if a.isdigit() else a

            items = entry["items"]
            reads = {anchor(it): it["text"] for it in items if it["type"] == "read" and it.get("anchor")}
            copies = []
            repeats = {}
            for it, original in zip(items, originals):
                if it["type"] not in ("write", "note", "question", "cross", "strike", "wavy", "insert",
                                      "brace", "tick", "highlight") or not it.get("text"):
                    continue
                # 太长的短批注会转成长回答，重写还会去掉锚点。抄件仍按它交来时所指的红字找读法。
                q = it.get("q", "") if original["type"] == "write" else reads.get(anchor(original), "")
                # 纸上的 id 要到平板排版时才有。同批同问同答的各留一份，其他话的先后不影响重发去重。
                word = (q, it["text"])
                part = repeats.get(word, 0)
                repeats[word] = part + 1
                copies.append({"type": "write", "cid": origin["id"], "card": origin["n"], "text": it["text"],
                               "q": q, "echo": {"nb": nb, "key": key, "part": part}})
            if not copies:
                return
            src = self.current_nb(origin["nb"])
            try:
                dest = self.key_now(src, origin["key"], origin["gen"]) if "gen" in origin else origin["key"]
                if not dest or self.index_of_key(src, dest) is None:
                    return
                with self.settings_lock:
                    if self.is_local(src):
                        return
                    copy = {k: entry[k] for k in ("req", "author", "t") if k in entry}
                    self.add_pending(src, dest, dict(copy, echo=True, items=copies))
            except KeyError:  # 原本已经删了
                return
        self.bridge.emit("fullEcho", nb=src, key=dest)

    PEND_LENT_MS = 6 * 3600 * 1000  # 一份蓝字给了一台平板、还没说落好：这么久以内不给别的平板（暂定）
    PEND_LENT_SAME_MS = 10 * 1000  # 同一台平板上的另一个页面（刷新过、开了两个标签页）等这么久（暂定）

    def pending_lent(self, f, mark):
        """这一份（待处理文件 f 里标记是 mark 的）是不是给了别的平板、别的页面，它还没说落好。返回 "other"（别的平板）、
        "same"（同一台平板的另一个页面）或 ""。"""
        got = self.pend_lent.get((str(f), mark))
        if not got:
            return ""
        (dev, client), t = got[:2], got[2]
        age = time.time() * 1000 - t
        me = self.device()
        if dev != me[0]:
            return "other" if age < self.PEND_LENT_MS else ""
        return "same" if client != me[1] and age < self.PEND_LENT_SAME_MS else ""

    def take_pending(self, nb, i, key=None, gen=None, hold=False, note=None):
        """取走第 i 页待处理的批注。key（2026-11-17 起的平板页面都带）：平板手上那一页的键，按键取——页序在别处改过、平板还没刷新时，
        不把别的页的回答取来落到它这一页上。gen（文档页才带）：平板取那一页时这本书更新过几次；书在那之后更新过，按新旧页对照换成
        新键再取（待处理文件更新时跟着笔迹挪到了新键上）；换不过来（那一页在新版里没了……）就不取，留给新版的页。
        hold（2026-12-30 加的，平板页面还没接上）：平板说它落好、存上以后会报（存页时带 landed）。这时一份都不删，每份多带一个标记 tk；平板没落好就断了线、
        被关掉，还能再取到。给了一台平板的，它报落好以前不给别的平板（pend_lent），免得两台各落一遍。不带 hold 的（旧页面）照旧取走就删。
        因为刚给了同一台平板的另一个页面而先不给的，在 note（给了一个 dict 时）里记 later。"""
        if key and not layout.KEY_RE.match(str(key)):
            raise ValueError("页面信息已过期，请刷新重试")
        with self.file_lock:
            if key and gen is not None:
                nb = self.current_nb(nb)
                if nb.startswith("book:"):
                    key = self.key_now(nb, key, int(gen))
                    if key is None:
                        return []
            f = self._key_file(nb, key, ".pending.json") if key else self._page_file(nb, i, ".pending.json")
            if not f.exists():
                return []
            items = self.read_pending(f)
            # 全文要等平板量完、存好才算落下。取完就刷新、两个平板同时打开，都能再取到同一条。
            out, keep, now = [], [], int(time.time() * 1000)
            for p in items:
                if not isinstance(p, dict) or p.get("fullId"):
                    out.append(p)
                    if isinstance(p, dict):
                        keep.append(p)
                    continue
                mark = pending_mark(p)
                lent = self.pending_lent(f, mark)
                if lent:
                    keep.append(p)
                    if note is not None and lent == "same":
                        note["later"] = True
                    continue
                if hold:
                    keep.append(p)
                    self.pend_lent[(str(f), mark)] = (*self.device(), now)
                got = dict(p, tk=mark) if hold else p
                marks = self.card_marks_of(p)
                if marks is not None:
                    got = dict(got, cardMarks=marks)
                out.append(got)
            if not keep or len(keep) != len(items):
                self.keep_pending(f, items, keep)
            for k in [k for k, v in self.pend_lent.items() if now - v[2] > self.PEND_LENT_MS]:
                del self.pend_lent[k]
            return out

    def card_marks_of(self, entry):
        """这一份写回里有接在长回答卡片下面的（write 带 card）：它答的那次交稿交了哪些卡片红字，{长回答 id: [红字 id]}。
        平板只把这几笔记成答过——几轮先后回来时，先回的那一轮不能把后写的红字也算答过。不是接在卡片下面的、没有交稿记录的
        （写到平板当前那一页的）是 None；有记录、但说不出交了哪几笔的（几页一起交的，服务重启过）是 False，平板按红字自己记的轮次认。"""
        if not any(isinstance(it, dict) and it.get("type") == "write" and "card" in it and not it.get("echo") for it in entry.get("items") or []):
            return None
        req = str(entry.get("req") or "")
        if not req or req.startswith("direct-"):
            return None
        if req in self.scan_cards:
            return self.scan_cards[req]
        try:
            meta = self.load_submission(req)
        except (KeyError, OSError, ValueError):
            return None
        return False if meta.get("kind") == "scan" else pages.card_mark_ids(meta.get("cards") or [])

    def reply_waiting(self, nb, key):
        """这一页有没有 Claude 写回、还没落到纸上的回答（2026-11-16，「别的页有新回答」的记号用）：待处理文件里有看得见的条目
        （只有读法的、只是记账的 lsent、msent、vsent 不算）。只读，不取走、不改任何文件。没加锁：正好在写的那一刻读到半截就当没有，
        平板那边还有事件补上。"""
        f = self._key_file(nb, key, ".pending.json")
        if not f.exists():
            return False
        try:
            entries = self.read_pending(f)
        except (OSError, ValueError):
            return False
        return isinstance(entries, list) and any(isinstance(e, dict) and not e.get("echo") and shown_items(e.get("items"))
                                                 and not self.pending_lent(f, pending_mark(e)) for e in entries)

    def answer_count(self, f):
        """页的数据文件 f 上没擦掉的长回答（带圈号的 write，和平板 isBadge 一样认）有几条（2026-11-16 夜，卡片里的上一条、
        下一条跨页时，平板靠它知道别的页有没有回答，不用把每页都载下来）。只读，不写任何文件；按文件的修改时间和大小记着，
        没改过就不再读（页数多的书也不慢）。文件不在、读到半截或坏了算 0。还没落到纸上的回答（待处理文件里的）不算。"""
        try:
            st = f.stat()
        except OSError:
            return 0
        sig, key = (st.st_mtime_ns, st.st_size), str(f)
        hit = self._ans_cache.get(key)
        if hit and hit[0] == sig:
            return hit[1]
        try:
            page = json.loads(read_whole(f))
            n = sum(1 for a in page.get("ai") or [] if is_badge(a))
        except (OSError, ValueError, AttributeError, TypeError):
            n = 0
        self._ans_cache[key] = (sig, n)
        return n

    # -- 投递

    def collect_submission(self, req, snapshot=False, reader=None, want=None):
        """交页的「收齐」（2026-12-17 代码整理第三批块 3 从 save_submission 开头拆出）：读盘、看钟、建交稿文件夹、先写原图，
        交回 submission.Collected（普通数据，字段见那里）。先后照原来：缺图报错 → 看钟 → new_sub_dir → 写原图 crop.jpg →
        拼起头的 meta → load_page → number_submitted_reads（不是快照时）→ lap("load") → owed → 这一页的原文、是不是空白本子、
        收消息的对话的语言、领域词表。
        最后那四样（page_text、blank_nb、ai_lang、vocab_for）原来在出包当中读，每次交页都读、不看条件，挪到这里只改了出错时的先后：
        现在它们出错时图还没画（交稿文件夹里只有 crop.jpg），owed 的增量不执行、页面文件照样已经补过段号（同原来在那一点出错）。
        原来按条件读、或出错被吞掉的（page_base、page_baselines、sent_records）不在这里读，出包时经口子在原来那一刻调。"""
        imgs = req.get("images") or {}
        cr = b64_of(imgs.get("crop"))
        if not cr:
            raise ValueError("缺少页面截图")
        now = datetime.now()
        sub_id, d = self.new_sub_dir(now)
        # 保留平板原截图；拼接总览按同一范围、比例另画。原图的字节留在内存里（raw）：下面量主图尺寸、在主图上画号都从它来，
        # 不再从交稿文件夹读回 crop.jpg（2026-12-17 代码整理第三批）；先写原图这一步照旧在最前面
        raw = base64.b64decode(cr)
        (d / "crop.jpg").write_bytes(raw)
        nb, i = str(req.get("nb") or "scratch"), int(req.get("page") or 0)
        # 键、这本更新过几次、页面数据在存页那把锁里一起读（2026-12-20 C19）：书正在原地更新时等它挪完，三样是同一版的。
        # want：平板带了 gen 时找页那一刻的（键, gen）（App.tablet_page）；这中间又换了版就不交
        with self.page_lock:
            key = self.page_key(nb, i)
            text = self.load_page(nb, i)
            gen = self.book_gen(nb)
        if want is not None and tuple(want) != (key, gen):
            shutil.rmtree(d, ignore_errors=True)
            raise BookChanged(SEND_BOOK_CHANGED)
        meta = {k: v for k, v in req.items() if k not in ("images", "reader_context")}
        # page_gen：只有文档页记（找到 page_key 那一刻这本更新过几次；回写时按它把键换到那时的新版，见 record_key），
        # 空白本子、推送本子的交稿记录一个字都不变
        meta.update(nb=nb, page=i, page_key=key, **({} if gen is None else {"page_gen": gen}), id=sub_id, snapshot=snapshot,
                    created=now.isoformat(timespec="seconds"), role=self.page_role(nb, i, reader or meta.get("target")))
        page = json.loads(text)
        if not snapshot:
            self.number_submitted_reads(nb, meta["page_key"], page, gen)
        preptime.lap("load")
        # 之前采纳了、Claude 还没回报改成了没有的修改（B 组⑤）：在开头读，只算这次要改哪几行（owed_delta），出包后一半的 finally
        # 里执行（apply_owed 在锁里重读、只改这几行；第三批块 2）。skip 照原来那一点算：套索交（only）时 verdicts 出包时会被扔掉，
        # skip 是空的；别的时候 verdicts 从这里到原来那一点只会添键、不增删条，ref 一样。
        # owed_for 自己出错（交回前按编号排序时）原来是已经加了一再抛：这里先执行增量再抛。
        owed, owed_delta = [], {}
        if not snapshot:
            try:
                owed = self.owed_for(meta.get("target") or "", skip=set() if submission.scope(meta, snapshot).only else
                                     {v.get("ref") for v in meta.get("verdicts") or [] if isinstance(v, dict)}, delta=owed_delta)
            except BaseException:
                self.apply_owed(owed_delta)
                raise
        me = reader or meta.get("target") or ""
        book_text = self.page_text(nb, i)
        blank = self.blank_nb(nb)
        # 位置说法、快照那句、消息都按收这条消息的对话的语言拼
        lang = self.ai_lang(me)
        words = self.vocab_for(nb, me, book_text)
        # 平板交来的底图（有更正过的读法时）：存 base64 原文，要在主图上画号时才解（同原来：坏的 base64 只在用到时才报错）
        base = b64_of(imgs.get("base")) or None
        # start：这一刻的 meta 深拷一份，交稿时另存输入用（出包会原地改 meta 和组；2026-12-17 代码整理第四批）
        try:
            start = copy.deepcopy(meta)
        except Exception as e:  # 仅供还原的副本，失败时不要保存已被出包改写的 meta
            print(f"[交稿] 这次的输入没存成，交稿照常：{type(e).__name__}")
            start = None
        return submission.Collected(
            sub_id=sub_id, d=d, raw=raw, base=base, meta=meta, nb=nb, i=i, page=page,
            snapshot=snapshot, reader=reader, me=me, owed=owed, owed_delta=owed_delta, book_text=book_text, blank=blank,
            lang=lang, vocab=words, start=start)

    def save_submission(self, req, snapshot=False, reader=None, want=None):
        """存下平板交上来的一页，写成给对话的消息。返回（投递编号, 消息）。
        reader：收这条消息的对话（默认是发往的对话），领域词表取它所在项目的。
        want：平板带了 gen 时找页那一刻的 (键, gen)（App.tablet_page，2026-12-20 C19），收齐时核对。
        文档页出完包、写交稿记录以前再核一次这本有没有又换版（出包时按第几页读原文、底图）：换了就清掉交稿文件夹、抛 BookChanged。"""
        if snapshot and preptime.current() is None:
            # 快照也计时（2026-12-15）：从这里开始算（收请求体那一段在 api_snapshot 里，没算进去），这时有了计时再走一遍下面
            p = preptime.start("snapshot")
            if p is not None:
                try:
                    out = self.save_submission(req, snapshot, reader, want)
                    preptime.sent(out[0], reader, prep_ai(self, reader))
                finally:
                    preptime.stop()
                self.record_prep(p)
                return out
        col = self.collect_submission(req, snapshot, reader, want)
        # 口子里的 page_baselines 换成会记账的（照原样调），出包用的起算时刻交稿时另存进输入（write_inputs）
        hooks, baselines = submission.watch_baselines(self.submission_hooks(), col.meta["page_key"])
        packed = pack_meta(col, col.d, hooks)
        # 走到了原来调 owed_for 的那一点：这之后出错，told 照样加一（同原来那时已经写回了）；这之前出错不加
        owed_due = not snapshot
        try:
            text = pack_message(col, packed, col.d, hooks)
        finally:
            # 增量要在 record_owed 之前写（apply_owed、record_owed 都在锁里重读再写，先后照原来：先加一、再记这次的新行）
            if owed_due:
                self.apply_owed(col.owed_delta)
        # 核版本和写记录在同一次 file_lock 里（record_owed 按键记行，换版挪键也拿着它）；整个出包不放进锁里（慢，会卡住存页）
        with self.file_lock:
            if self.gen_moved(col.nb, col.meta.get("page_gen")):
                shutil.rmtree(col.d, ignore_errors=True)
                raise BookChanged(SEND_BOOK_CHANGED)
            self.write_submission(col, packed.meta, text, baselines)
        return col.sub_id, text

    def submission_hooks(self):
        """交页出包的口子（submission.Hooks）：这一刻从实例上取的绑定方法，测试、rebuild.py 在实例上换掉的方法照样起作用。
        每次交页现建，不存在实例上。"""
        return submission.Hooks(
            page_base=self.page_base, page_baselines=self.page_baselines, sent_records=self.sent_records,
            attach_reco=self.attach_reco, attach_sheet=self.attach_sheet, attach_strips=self.attach_strips,
            attach_zooms=self.attach_zooms, card_images=self.card_images, mark_others=self.mark_others,
            pending_read_fixes=self.pending_read_fixes, corrections_for=self.corrections_for,
            submission_message=self.submission_message)

    def write_submission(self, col, meta, text, baselines=None):
        """交页的「写盘」（2026-12-17 代码整理第三批块 3 从 save_submission 末尾拆出）：交稿记录 meta.json、消息 message.txt，
        不是快照时记下这次采纳的、在文档上的修改（record_owed），先后照旧。
        baselines：出包时记下的起算时刻（submission.watch_baselines 交回的列表）；给了就在最后另存这次的输入（write_inputs，
        2026-12-17 代码整理第四批；写不成不影响交稿）。"""
        d = col.d
        (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
        (d / "message.txt").write_text(text, "utf-8")
        if not col.snapshot:  # 这次采纳的、在文档上的修改：记下，Claude 没用 result 回报就在之后的消息里提醒
            self.record_owed(col.sub_id, meta.get("target"), col.nb, self.owed_rows(meta.get("verdicts"), meta["page_key"]))
        if baselines is not None and col.start is not None:
            self.write_inputs(col, meta, baselines)
        preptime.lap("write")

    def write_inputs(self, col, meta, baselines):
        """交稿时另存的输入：交稿文件夹里的 inputs.json（submission.INPUTS_FILE，内容见 submission.inputs_record）。
        先写到旁边的 .tmp 再换上，出错（算、读、写哪一步都算）只打印一行、尝试删掉 .tmp，不往外抛：这次交稿照常，只是没存输入。
        页面名（page_label）在这里再取一次（出消息时取的那次在 submission_message 里，没交出来；两次只隔几秒，
        本子名、页序、文献信息在这中间改了才会不一样，暂定）。放大图那条路的起算时刻是 App.attach_zooms 自己取的（不经出包的口子），
        出包没取过、又画了放大图时，在这里照它的取法补取一次（seen.json 只在交出去以后才改，暂定）。"""
        f = col.d / submission.INPUTS_FILE
        tmp = f.with_name(f.name + ".tmp")
        try:
            baseline = baselines[0] if baselines else None
            if baseline is None and "zooms" in meta:
                baseline = self.page_baselines(col.nb, meta.get("target")).get(meta["page_key"], (0, True))
            label = self.page_label(col.nb, col.i, col.me, col.lang)
            crop_kept = (col.d / "crop.jpg").read_bytes() == col.raw
            text = json.dumps(submission.inputs_record(col, meta, label, baseline, crop_kept), ensure_ascii=False, indent=1)
            tmp.write_text(text, "utf-8")
            os.replace(tmp, f)
        except Exception as e:  # noqa: BLE001 - 存输入只为以后还原，出什么错都不让交稿失败
            print(f"[交稿] 这次的输入没存成，交稿照常：{type(e).__name__}")
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def submission_message(self, meta, d, reader, book_text):
        """交给 AI 的消息：页面名、原文件、语言在这里取（读盘），本体是模块函数 message_text（2026-12-17 代码整理第三批块 3 挪去）。"""
        nb, i = meta["nb"], meta["page"]
        e = self.page_entry(nb, i) if nb.startswith("book:") else {}
        src = (str(self.book_path(nb[5:])), e["pdf"] + 1) if "pdf" in e else None
        lang = self.ai_lang(reader)
        return message_text(meta, d, self.page_label(nb, i, reader, lang), book_text, src, lang)

    def mark_submission_seen(self, meta, sid):
        groups = meta.get("groups") or []
        if meta.get("only"):
            since = self.page_baselines(meta["nb"], sid).get(meta["page_key"], (0, True))[0]
            for g in groups:
                if g.get("inSel"):
                    continue
                if (g.get("erasedAt") or 0) > since or (g.get("n", 0) > g.get("erased", 0) and (g.get("t1") or 0) > since):
                    return  # 圈外还有新写或新擦的笔迹，留到下次交。
        stamps = [max(g.get("t1") or 0, g.get("erasedAt") or 0) for g in groups]
        if stamps:
            self.mark_seen(meta["nb"], {meta["page_key"]: max(stamps)}, sid)

    def undo_seen(self, rec, sid):
        """一笔单页交稿还没被取走就被顶掉：把它记下的「sid 这个对话看到哪一笔为止」退回交之前的值（rec 见 Bridge.seen_undo）。
        只在那个对话这一页现在的值还是这笔写的那个时才退（中间又被别的交稿推过就不退）；交之前没记过这一页的，拿掉。"""
        if not rec or rec.get("sid") != sid:
            return False
        nb, key = rec["nb"], rec["key"]
        with self.file_lock:
            by = self._seen_by(nb)
            own = by.get(sid)
            if not own or own.get(key) != rec["after"]:
                return False
            if rec["before"] is None:
                own.pop(key)
            else:
                own[key] = rec["before"]
            write_whole(self._seen_file(nb), json.dumps({"by": by}))
        return True

    def retarget_submission(self, sub, meta, sid):
        """用这一笔交出去的内容重写消息；两份文件和已读位置写好以后才能交给新对话。"""
        nb = meta["nb"]
        if meta.get("page_gen") is not None:
            # 文档页的记录（2026-12-20 C19）：交出去以后换过版的，键按新旧页对照换到现在这一版（跟改名），记录里的键和版本一起改
            #（调用方拿着 file_lock，和换版互斥）；那一页没了抛 BookChanged，这一笔留给原对话
            nb, key = self.record_key(nb, meta["page_key"], meta["page_gen"])
            meta.update(nb=nb, page_key=key, page_gen=self.book_gen(nb))
        i = self.page_now(nb, meta["page"], meta["page_key"])
        meta.update(target=sid, page=i, role=self.page_role(nb, i, sid))
        context = meta["reader_context"]
        self.mark_others(meta, context, sid, {}, [context["ai"][j] for j in context["shown"]])
        book_text = context["book_text"]
        meta["vocab"] = self.vocab_for(nb, sid, book_text)
        writes = []
        meta["owed"] = self.owed_for(sid, pending_writes=writes)
        d = self.data / "submissions" / sub
        text = self.submission_message(meta, d, sid, book_text)
        writes.extend([(d / "message.txt", text), (d / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1))])
        # 每份先写临时文件再换上。后一步失败时，连同「已经提醒过几次」一起还原。
        rollback = []
        try:
            for path, content in writes:
                before = path.read_text("utf-8")
                write_whole(path, content)
                rollback.append((path, before))
            self.mark_submission_seen(meta, sid)
        except Exception:
            for path, before in reversed(rollback):
                write_whole(path, before)
            raise

    def card_images(self, page, d, prefix="", me="", cache=None):
        """这一页上要连同红字一起交的长回答卡片：每张画成 d/<prefix>card-<圈号>.png（pages.render_card）。
        返回 [{id, n, q, img, marks, note?, by?}]，marks 是这次交的红字的 id（平板据此记下「交过了」）；
        note 为 True 的是纸上的短批注收成的卡片（用户在那条短批注上写了红字，平板交稿时把它收成了圈号，见 pages.from_note）；
        by（2026-11-17）：给了收消息的对话 me、那张卡片（原来的回答或短批注）是别的对话写的：怎么称呼那个对话（消息里不说成「你之前的回答」）。"""
        out, cache = [], {} if cache is None else cache
        for it, marks in pages.cards_to_send(page):
            suffix = "-" + it["tier"] if any(c["id"] == it.get("id") for c in out) else ""
            img = d / f"{prefix}card-{it.get('n') or len(out) + 1}{suffix}.png"
            try:
                pages.render_card(it, marks, str(img))
            except Exception as e:  # noqa: BLE001 - 画不出来就不附这张卡片（红字留着，下次再交）
                print(f"[卡片] 圈号 {it.get('n')} 的卡片没画成：{e}")
                continue
            c = {"id": it.get("id"), "n": it.get("n"), "q": it.get("q"), "img": str(img), "marks": [m.get("id") for m in marks]}
            if pages.from_note(it):
                c["note"] = True
            k, a = self.who_wrote(it, me, cache) if me else (None, None)
            if k == "other":
                c["by"] = self.who_name(a, me)
            out.append(c)
        return out

    def load_submission(self, sub_id):
        d = (self.data / "submissions" / sub_id).resolve()
        if d.parent != (self.data / "submissions").resolve() or not (d / "meta.json").exists():
            raise KeyError(f"没有这次投递：{sub_id}")
        return json.loads((d / "meta.json").read_text("utf-8"))

    def sent_records(self, page_key):
        """给 red_runs.extend_answered 的 (sent, evidence)：某一次交稿交上去的这一页的笔迹 id（red_runs.sent_ids），和那一次存的
        这一页的证据（red_runs.record_evidence）。同一次交稿只读一次记录，两样从同一次读取里取（2026-12-03 独立审查查出：分两次读，
        第二次读出错时会走成老规矩）。读不出的：笔号给 None（不往外推），证据给 {}（不认，绝不退回老规矩）。"""
        cache, failed = {}, object()

        def load(req):
            key = str(req)
            if key not in cache:
                try:
                    cache[key] = self.load_submission(key)
                except Exception:
                    cache[key] = failed
            return cache[key]

        def sent(req):
            meta = load(req)
            return None if meta is failed else red_runs.sent_ids(meta, page_key)

        def evidence(req):
            meta = load(req)
            return {} if meta is failed else red_runs.record_evidence(meta, page_key)
        return sent, evidence

    def sent_strokes(self, page_key):
        """sent_records 的笔号那一半（测试、工具对照用；交稿走 sent_records，一次交稿只读一次）。"""
        return App.sent_records(self, page_key)[0]

    def sent_evidence(self, page_key):
        """sent_records 的证据那一半（测试、工具对照用；交稿走 sent_records，一次交稿只读一次）。"""
        return App.sent_records(self, page_key)[1]

    @staticmethod
    def red_evidence(groups, strokes, layout=None):
        """交稿那一刻这一页红笔的证据（red_runs.layout_evidence）。算的时候出错，存一个读不出的记号：这一次以后不让任何组跟着算，
        不退回老规矩（「没有证据」只留给这一批上线以前的记录）。"""
        try:
            return red_runs.layout_evidence(groups, strokes, layout)
        except Exception:
            return {"v": 1, "failed": True}

    def latest_submission_for(self, sid):
        subs = sorted((self.data / "submissions").iterdir(), reverse=True)
        for d in subs[:200]:
            f = d / "meta.json"
            if f.exists():
                meta = json.loads(f.read_text("utf-8"))
                # 指得出是哪一页的才算：盘上可能还留着以前没有页的投递（平板上的文字回复、旧批注判断，功能已删）
                if meta.get("target") == sid and (meta.get("kind") == "scan" or "page" in meta):
                    return meta
        return None

    # -- 蓝字是谁写的（2026-11-17 用户定，《产品定义》第 2 节「本子、对话、AI 的关系」：纸是跨对话、跨 AI 的共同记忆）。
    #    写回纸上的每一条在页面数据里带 author（对话的 sid、文件夹名 label、文件夹 cwd、哪个 AI），平板落下时从待处理条目抄过去
    #    （bridge_reply 放进条目，app.js 的 buildItem 等抄到每一条上）。交给一个对话时，这一页上有别的对话写的蓝字，就在消息里说明
    #    那几条不是它写的、它没有它们的上下文。同一个对话按 sid 认。这以前写的没记作者：它回的那次投递（条目上的 req）在投递记录里
    #    记着交给了哪个对话，按那个认；查不出（快照、没指明投递、投递记录不在了）就不说。旧数据一个字都不改

    def author_of(self, sid):
        """sid 这个对话作为作者：{sid, label, cwd, ai}。插件 hello 时没报 ai 的记 Claude；没登记过的对话只记 sid（别的不知道，不编）。
        sid 是空的返回 None。"""
        sid = str(sid or "")
        if not sid:
            return None
        s = self.bridge.sessions.get(sid)
        if not s:
            return {"sid": sid}
        out = {"sid": sid, "ai": s.get("ai") or "Claude"}
        for k in ("label", "cwd"):
            if s.get(k):
                out[k] = s[k]
        return out

    def _sub_reader(self, req, cache):
        """一次投递（编号 req）交给了哪个对话（投递记录 meta.json 里的 target）；查不到是 None。cache 按投递编号记着，一次消息里只读一遍。"""
        if not isinstance(req, str) or not SUB_ID_RE.fullmatch(req):
            return None
        if req not in cache:
            try:
                meta = self.load_submission(req)
                # 旧蓝字只记了它回的编号。改发更新收件人，不能把先前那条蓝字算给新对话。
                cache[req] = str((meta.get("reader_context") or {}).get("original_target") or meta.get("target") or "") or None
            except (KeyError, OSError, ValueError, AttributeError):
                cache[req] = None
        return cache[req]

    def who_wrote(self, x, me, cache):
        """一条蓝字（或卡片下面接着回的一段、一条待处理的回写）对收消息的对话 me 来说是谁写的：("me", None) 它自己；
        ("other", 作者) 别的对话；(None, None) 查不出（不说）。记着 author 的按它；没记的（这次改动以前写的）按它回的那次投递交给了谁。"""
        a = x.get("author") if isinstance(x, dict) else None
        sid = str(a.get("sid") or "") if isinstance(a, dict) else ""
        if not sid:
            a = None
            sid = self._sub_reader(x.get("req") if isinstance(x, dict) else None, cache) or ""
        if not sid or not me:
            return None, None
        if sid == me:
            return "me", None
        return "other", a or {"sid": sid}

    def who_name(self, a, me, lang="zh"):
        """消息里怎么称呼写了那几条的别的对话：「文件夹」的对话；和收消息的对话在同一个文件夹里时「「文件夹」的另一个对话」；
        两边不是同一个 AI 时带上 AI 的名字（「「文件夹」的 Codex 对话」）。不知道文件夹（以前写的、那个对话现在不在了）写「别的对话」。
        lang：收消息的对话 me 的语言。"""
        s = self.bridge.sessions.get(a.get("sid")) or {}
        mine = self.bridge.sessions.get(me) or {}
        label = a.get("label") or s.get("label") or ""
        label = "" if label == "对话" else label  # 插件没报文件夹时登记的占位名
        cwd = a.get("cwd") or s.get("cwd") or ""
        ai, my_ai = a.get("ai") or s.get("ai") or "", mine.get("ai") or "Claude"
        tag = say("WHO_TAG", lang).format(ai=ai) if ai and ai != my_ai else ""
        if not label:
            return say("WHO_NO_LABEL", lang).format(tag=tag)
        same = label == mine.get("label") and bool(cwd) and real_dir(cwd) == real_dir(mine.get("cwd") or "")
        return say("WHO_LABEL", lang).format(label=label, another=say("WHO_ANOTHER" if same else "WHO_THE", lang), tag=tag)

    def others_on(self, page, me, sid2g=None, listed=(), cache=None, shown=None):
        """这一页纸上看得见的蓝字里不是 me 这个对话写的（交给 me 的消息里说明用，prompt.others_line）。看得见：和发给 AI 的图里
        画出来的一样（pages.ai_shown，长回答要有圈号）；长回答卡片下面接着回的每一段也各算一条。listed：消息里另有一份字的列表
        （单页交时「之前写回的批注」、整本消息里的长回答和小蓝点）里列出的条目 id——那几条在列表里标出来，这里只数个数；
        别的写出是什么（prompt.item_brief：「勾（g3）」「短批注「……」（g2）」）。sid2g：笔迹 id → 组号。
        返回 {n, who: [[怎么称呼, 几条]], listed, bare}；没有别的对话写的（或查不出）返回 None：消息里一个字都不多。"""
        if not me:
            return None
        cache = {} if cache is None else cache
        lang = self.ai_lang(me)
        listed, n, who, bare, nlisted = set(listed or ()), 0, {}, [], 0
        for it in (pages.ai_shown(page) if shown is None else shown):
            if it.get("type") == "proposal" or not pages.ai_box(it):
                continue
            parts = [(it, prompt.item_brief(it, sid2g, lang=lang))]
            if pages.badge_at(it):
                parts += [(m, say("CARD_MORE", lang).format(n=it.get('n'))) for m in pages.more_of(it)]
            for x, brief in parts:
                k, a = self.who_wrote(x, me, cache)
                if k != "other":
                    continue
                n += 1
                w = self.who_name(a, me, lang)
                who[w] = who.get(w, 0) + 1
                if it.get("id") in listed:
                    nlisted += 1
                else:
                    bare.append(brief)
        if not n:
            return None
        return {"n": n, "who": [[w, c] for w, c in who.items()], "listed": nlisted, "bare": bare}

    @staticmethod
    def answer_cover(page):
        """每一笔有哪些没被划掉的蓝字指着；和平板 answeredIds 一样同时看 on、on2（坏样子跳过，见 red_runs.answer_ids）。"""
        cover = {}
        for a in page.get("ai") or []:
            if isinstance(a, dict) and not a.get("dismissed"):
                for x in red_runs.answer_ids(a):
                    cover.setdefault(x, []).append(a)
        return cover

    def answered_elsewhere(self, groups, cover, me, cache):
        """回答过的红笔里，每一笔都被其他对话的蓝字指着才标明作者；只有 faded 或作者不明时只写「回答过」。
        跟着同一句里另一组算回答过的（run_of，red_runs.extend_answered）按那一组的笔看是谁答的。"""
        by_id = {g.get("id"): g for g in groups if isinstance(g, dict)}
        for g in groups:
            if not (isinstance(g, dict) and g.get("red") and g.get("answered")):
                continue
            ids = (by_id.get(g.get("run_of")) or {}).get("ids") if g.get("run_of") else g.get("ids")
            if not (isinstance(ids, list) and ids):
                continue
            kinds = set()
            for x in ids:
                items = cover.get(x)
                if not items:
                    kinds.add(None)
                    break
                kinds.update(self.who_wrote(a, me, cache)[0] for a in items)
            if kinds == {"other"}:
                g["answered_by"] = "other"

    def mark_others(self, meta, page, me, cache, shown=None):
        """单页交（和快照）的消息里，这一页上别的对话写的蓝字（2026-11-17）：书写过程里谁答的红笔（answered_elsewhere）、
        「之前写回的批注」里哪几条不是 me 写的（prev_by，和平板带的 prev_notes 一一对应，按平板一起带的 prev_ids 找到那一条）、
        修改建议的决定里哪几条是别的对话提的（verdicts 的 other）、总的那一句（others）。me 是空的（不知道交给谁）什么都不加。"""
        meta.pop("others", None)
        meta.pop("prev_by", None)
        groups = [g for g in meta.get("groups") or [] if isinstance(g, dict)]
        for g in groups:
            g.pop("answered_by", None)
        if not me:
            return
        self.answered_elsewhere(groups, self.answer_cover(page), me, cache)
        by_id = {a.get("id"): a for a in page.get("ai") or [] if isinstance(a, dict) and a.get("id")}
        notes, ids = meta.get("prev_notes"), meta.get("prev_ids")
        listed = set()
        if isinstance(notes, list) and isinstance(ids, list) and len(ids) == len(notes):
            by = []
            for x in ids:
                it = by_id.get(x) if isinstance(x, str) else None
                if not it:
                    by.append(None)
                    continue
                other = self.who_wrote(it, me, cache)[0] == "other"
                segs = [self.who_wrote(m, me, cache)[0] == "other" for m in pages.card_replies(it)] if it.get("type") == "write" else []
                by.append({"other": other, "more": segs} if other or any(segs) else None)
            if any(by):
                meta["prev_by"] = by
            listed = {ids[k] for k in prompt.prev_shown(notes, lang=self.ai_lang(me))}
        for v in meta.get("verdicts") or []:
            if not isinstance(v, dict):
                continue
            v.pop("other", None)  # 由这里按存好的这一页定，不认平板发来的
            it = by_id.get(v.get("ref"))
            if it and self.who_wrote(it, me, cache)[0] == "other":
                v["other"] = True
        sid2g = {x: g["id"] for g in groups if g.get("id") for x in g.get("ids") or [] if isinstance(x, str)}
        others = self.others_on(page, me, sid2g, listed, cache, shown)
        if others:
            meta["others"] = others

    @staticmethod
    def mark_note_reds(page, groups, vis=None):
        """红笔写在纸上的短批注上（2026-11-18 用户改的，《产品定义》「红笔批过的短批注留在纸上」）：那条批注和红字都留在纸上，
        这里给那组红笔标上 note_on = 那条批注的原话，书写过程里写明写在哪条批注上（prompt.red_label）。
        只看还要回答的红笔组（prompt.asking）。vis：{组号: 那组没擦掉的笔迹}（整本检测按服务端分的组给）；
        不给的按交上来的 ids 在存好的这一页里找（单页交）。平板发来的 note_on 不认，由这里定。"""
        groups = [g for g in groups if isinstance(g, dict)]
        for g in groups:
            g.pop("note_on", None)
        if vis is None:
            by_id = {s.get("id"): s for s in pages.ink(page) if s.get("id") and s.get("pts") and not s.get("erasedAt")}
            vis = {g.get("id"): [by_id[x] for x in g["ids"] if isinstance(x, str) and x in by_id]
                   for g in groups if isinstance(g.get("ids"), list)}
        want = {g["id"]: g for g in groups if isinstance(g.get("id"), str) and prompt.asking(g) and vis.get(g["id"])}
        for gid, a in pages.red_on_notes(page, [(k, vis[k]) for k in want]).items():
            want.pop(gid)["note_on"] = " ".join(str(a.get("text") or "").split())
        for gid, line in pages.red_on_full(page, [(k, vis[k]) for k in want]).items():
            want[gid]["note_on"] = line

    def unplaced_others(self, nb, me, cache):
        """{页序号: 条数}：还在排队等平板落下的回写里，别的对话写的（整本消息里「还在排队」那句不全算在收消息的对话头上）。"""
        out = {}
        if not me:
            return out
        for i, e in enumerate(self.layout_of(nb).pages):
            f = self._key_file(nb, e["key"], ".pending.json")
            if not f.exists():
                continue
            try:
                entries = self.read_pending(f)
            except (FileNotFoundError, ValueError):  # 没加锁：看的时候在、读的时候刚被取走
                continue
            n = sum(len(x.get("items") or []) for x in entries if isinstance(x, dict) and self.who_wrote(x, me, cache)[0] == "other")
            if n:
                out[i] = n
        return out

    def attach_strips(self, meta, page, directory, crop, size=None):
        """对号条（2026-12-10 乙）：这一次交稿哪张图上都没标上号的组，每组一条放大了画在 label-strips.png（第二张
        label-strips-2.png）上，meta["label_strips"] 记每张的文件名和组号；排不进的组记在 meta["label_strip_overflow"]，
        消息里照旧列成「没标编号的组」。没有这样的组时两个键都不写。画不出来时也不写（这些组照旧在消息里列出）。
        size：主图（crop.jpg）的像素 (宽, 高)，由调用方给（save_submission 从内存里量的，2026-12-17 代码整理第三批）；
        不给时照旧打开 directory/"crop.jpg" 量。"""
        # 本体在模块函数 draw_strips（2026-12-17 代码整理第三批块 3 挪去）；底图照旧在要画的那一刻才取（交函数过去）
        nb, i = meta["nb"], meta["page"]
        draw_strips(meta, page, directory, crop, size, lambda: self.page_base(nb, i, page), self.blank_nb(nb))

    def attach_zooms(self, meta, page, directory, aside=()):
        """放大图：本体是模块函数 draw_zooms（2026-12-17 代码整理第三批块 3 挪去），这里取好起算时刻、是不是空白本子，
        底图交函数过去（挑到了要放大的组才取）。aside：贴着印刷字的组（按主图判的，见 save_submission），放大图上也不标、算没标上。"""
        nb, i = meta["nb"], meta["page"]
        # 只有这个对话确实看过这页，才用它看到的最后一笔作界线；别的对话看过不算。
        since, first = self.page_baselines(nb, meta.get("target")).get(meta["page_key"], (0, True))
        return draw_zooms(meta, page, directory, since, first, lambda: self.page_base(nb, i, page), self.blank_nb(nb), aside)

    def attach_reco(self, nb, i, groups, only=None, page=None, join_limit=0, *, key=None, stats=None, layout=None):
        """给笔迹分组加上本机手写识别的候选（g["reco"]）。

        groups 是平板发来的（或服务端算的）分组；和服务器上存的这一页对得上的才认（pages.sent_groups）。
        判出的语种放进 g["reco_lang"]（recognize.choose）。返回实际送去合认的串数，几页一起交时共用名额。
        """
        if not recognize.AVAILABLE or not groups:
            return 0
        with self.prep_reco.foreground(self._key_file(nb, key or self.page_key(nb, i))):
            if page is None:
                page = json.loads(self.load_page(nb, i))
            selected = [g for g in groups if not only or only(g)]
            candidates = inksheet.priority(selected, pages.sent_groups(selected, page), text_only=True)
            chains = []
            if join_limit:
                if layout is None:
                    layout = relations.page_layout(groups, pages.sent_groups(groups, page))
                chains = inksheet.join_chains(groups, candidates[:recognize.MAX_GROUPS], join_limit, layout=layout)
            joined = [(tuple(ids), strokes) for ids, strokes in chains]
            reco = self.prep_reco.recognize(candidates, joined, stats)
        for g in groups:
            if g.get("id") in reco:
                g["reco"], g["reco_lang"] = reco[g["id"]]["text"], reco[g["id"]]["lang"]
        by_id = {g["id"]: g for g in groups}
        blocks = {row["ref"]: row for row in layout["rows"]} if chains else {}
        for ids, _ in chains:
            result = reco.get(tuple(ids))
            host = by_id[blocks[ids[-1]]["gid"]]
            if not result:
                continue
            joined = {**result, "with": ids[:-1]}
            if any(":" in ref for ref in ids):
                members = [blocks[ref] for ref in ids]
                box = members[0]["box"]
                for row in members[1:]:
                    box = pages.union(box, row["box"])
                joined.update(n=sum(len(row["strokes"]) for row in members), bbox=list(map(round, box)))
                if any(inksheet.line_layout(row["strokes"])[1] for row in members):
                    joined["fraction"] = True
                if ":" in ids[-1]:
                    joined["self"] = ids[-1]
            elif all(gid in reco for gid in ids) and result["text"][0] == "".join(reco[gid]["text"][0] for gid in ids):
                continue
            if "reco_join" in host:
                host.setdefault("reco_join_more", []).append(joined)
            else:
                host["reco_join"] = joined
        return len(chains)

    @staticmethod
    def line_refs(items):
        # 照平板 refIds 的写法认（去空白、小写）：G1:1 和 g1:1 是同一行（2026-12-16 独立审查后带队改：原来大写的进不了组表，
        # 服务查组号时当它存在，平板却找不到）
        return {v.strip().lower() for it in items for v in [it.get(k) for k in ("anchor", "from", "to")] + list(it.get("anchors") or [])
                if isinstance(v, str) and LINE_ANCHOR.fullmatch(v.strip().lower())}

    def group_lines(self, loc, anchors):
        gx = loc.get("gx") or {}
        gids = {a.split(":")[0] for a in anchors}
        gids = [g for g in gids if (gx.get(g) or {}).get("ids")]
        if not gids or not loc.get("nb") or loc.get("page") is None:
            return {}
        # 读不出这一页就照旧报错（改之前也是）：要是当整组，一行的字会被记成整组的读法（M7 独立审查第 1 条）
        page = json.loads(self.load_page(loc["nb"], loc["page"]))
        if (page.get("rot") or 0) != (loc.get("rot") or 0):
            return {}
        by_id = {s.get("id"): s for s in page.get("strokes") or []}
        return {g: inksheet.lines([by_id[i] for i in gx[g]["ids"] if i in by_id and not by_id[i].get("erasedAt")])
                for g in gids}

    def line_anchors(self, loc, items, lines_by_group=None):
        """「g3:1」这类锚点：一组笔迹写了几行（比如列表的编号和上一行连着写成一组），只指其中第 k 行。
        按存好的笔迹分行（inksheet.lines，和投递时数的一样），把那一行作为一个小组加进这次回写的分组；
        对不上（行号超了、页面转过）就当整组。返回 (groups, gx) 的新副本，平板按它定位、跟着擦除收起。"""
        want = self.line_refs(items)
        groups, gx = dict(loc.get("groups") or {}), dict(loc.get("gx") or {})
        if lines_by_group is None:
            lines_by_group = self.group_lines(loc, want)
        for a in want:
            gid, k = a.split(":")
            lines = lines_by_group.get(gid, ())
            if 1 <= int(k) <= len(lines):
                ln = lines[int(k) - 1]
                bs = [pages.stroke_box(s) for s in ln]
                groups[a] = [round(min(b[0] for b in bs)), round(min(b[1] for b in bs)), round(max(b[2] for b in bs)), round(max(b[3] for b in bs))]
                gx[a] = dict(gx.get(gid) or {}, ids=[s.get("id") for s in ln])
            elif gid in groups:
                groups[a], gx[a] = groups[gid], gx.get(gid) or {}
        return groups, gx

    def attach_lines(self, groups, strokes, shown=None):
        """见 submission.attach_lines（本体 2026-12-17 挪过去；scan 和测试照旧调这里）。"""
        submission.attach_lines(groups, strokes, shown)

    def attach_sheet(self, picked, path, sheet_ids=None):
        """拼接时只给局部图漏掉的组补字帖。本体是模块函数 draw_sheet（2026-12-17 代码整理第三批块 3 挪去）。"""
        return draw_sheet(picked, path, sheet_ids)

    # -- 认字的帮手：更正表（记住你的字）和领域词表

    def add_corrections(self, c, answers):
        """确认卡片上我更正了 Claude 的读法：记进更正表（data/corrections.json），之后发送时附上相关的几条。"""
        rows = []
        for qq, a in zip(c.get("questions") or [], answers):
            guess, text = str(qq.get("guess") or "").strip(), str(a.get("text") or "").strip()
            if guess and text and guess != text:
                at = qq.get("at")
                # 最长 80 字：灰字上更正的是一整组的读法，可能是很长的一行；表里的例子每次都会附进消息
                rows.append({"guess": guess[:80], "text": text[:80], "nb": c.get("nb"), "t": at // 1000 if isinstance(at, int) else int(time.time()),
                             "recognition": [s for s in qq.get("recognition") or [] if isinstance(s, str) and s]})
        if not rows:
            return 0
        with self.correction_lock:
            f = self.data / "corrections.json"
            old = json.loads(read_whole(f)) if f.exists() else []
            for row in rows:
                key = (row["nb"], row["guess"], row["text"])
                same = [r for r in old if (r.get("nb"), r["guess"], r["text"]) == key]
                earlier = [s for r in same for s in r.get("recognition") or []]
                row["recognition"] = list(dict.fromkeys(row["recognition"] + earlier))
                old = [r for r in old if r not in same] + [row]
            write_whole(f, json.dumps(old[-500:], ensure_ascii=False, indent=0))
        return len(rows)

    def pending_read_fixes(self, nb, key, page, groups, only=False):
        reads = page.get("reads") or []
        if not any(isinstance(r, dict) and isinstance(r.get("fix"), dict) for r in reads):
            return []
        receipt = self._key_file(nb, key, ".read-sent.json")
        sent = set(json.loads(read_whole(receipt))) if receipt.exists() else set()
        live = pages.live_ids(page)
        covered, fixes = set(), []
        # 和平板一样从新到旧按笔迹挑；组号用本次投递的，旧组号可能已经指到别的字。
        visible = pages.sent_groups(groups, page)
        for r in reversed(reads):
            if not isinstance(r, dict) or not r.get("text"):
                continue
            if r.get("reviewOnly") and not r.get("fix"):
                continue
            ids = live.intersection(r.get("ids") or [])
            if not ids or ids & covered:
                continue
            covered.update(ids)
            fix = r.get("fix")
            while isinstance(fix, dict) and fix.get("confirmed"):
                fix = fix.get("previous")
            if not isinstance(fix, dict) or not fix.get("id") or not fix.get("guess") or r.get("apart") or fix["id"] in sent:
                continue
            anchors, found = [], set()
            for g in groups:
                stroke_ids = {s["id"] for s in visible.get(g["id"], [])}
                if ids & stroke_ids and (not only or g.get("inSel")):
                    anchors.append(g["id"] if stroke_ids <= ids else g["id"] + "（其中的笔迹）")
                    found.update(ids & stroke_ids)
            if found == ids:
                fixes.append({"id": fix["id"], "anchor": "、".join(anchors), "guess": fix["guess"], "text": r["text"]})
        return fixes

    def mark_read_fixes_sent(self, nb, key, fixes):
        if fixes:
            f = self._key_file(nb, key, ".read-sent.json")
            seen = set(json.loads(f.read_text("utf-8"))) if f.exists() else set()
            seen.update(fix["id"] for fix in fixes)
            write_whole(f, json.dumps(sorted(seen)))

    def correction_rows(self):
        f = self.data / "corrections.json"
        try:
            return json.loads(read_whole(f)) if f.exists() else []
        except ValueError:
            return []

    def corrections_for(self, groups, texts=(), n=5, least=3, nb=None):
        rows = self.correction_rows()
        readings = set()
        pool = set("".join(t for t in texts if t))
        for g in groups:
            readings.update(recognition_values(g))
        pool.update("".join(readings))
        # 灰字也能在「只在本地」的本子里改。它的例子不能随另一本的投递发出去。
        private = set()
        for source in {r.get("nb") for r in rows if r.get("nb")}:
            try:
                if self.setting(self.current_nb(source), "local", False, create=False):
                    private.add(source)
            except KeyError:
                private.add(source)  # 原本已不在，也无法核对它的设置。
        ranked = []
        for k, r in enumerate(rows):
            if r.get("nb") in private:
                continue
            exact = bool(readings.intersection(r.get("recognition") or []))
            common = len(set(r["guess"] + r["text"]) & pool)
            ranked.append((bool(exact or common), nb is not None and r.get("nb") == nb, exact, common, r.get("t", 0), k))
        chosen = {}
        for matched, *_, k in sorted(ranked, reverse=True):
            if len(chosen) >= n or (not matched and len(chosen) >= least):
                break
            r = rows[k]
            chosen[(r["guess"], r["text"])] = {"guess": r["guess"], "text": r["text"]}
        return list(chosen.values())

    def doc_terms(self, nb):
        """本子原文（PDF 全文）里的术语，按原文件的修改时间缓存。不是书的本子没有。"""
        if not nb.startswith("book:") or fitz is None:
            return vocab.Counter()
        p = self.book_path(nb[5:])
        try:
            ver = f"{p}|{p.stat().st_mtime}"
        except OSError:
            return vocab.Counter()
        cache = self.data / "cache" / f"terms-{hashlib.sha1(ver.encode()).hexdigest()[:16]}.json"
        if cache.exists():
            return vocab.Counter(json.loads(cache.read_text("utf-8")))
        with self.pdf_lock:
            text = "\n".join(pg.get_text("text") for pg in self._doc(nb[5:]))
        c = vocab.extract(text)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(c, ensure_ascii=False), "utf-8")
        return c

    def vocab_for(self, nb, sid, page_text=""):
        """领域词表：本子原文和这次发往的对话所在项目的说明文件里的术语，这一页原文里有的在前。"""
        try:
            doc = self.doc_terms(nb)
        except Exception:  # noqa: BLE001 - 只是认字的帮手
            doc = vocab.Counter()
        cwd = (self.bridge.sessions.get(sid) or {}).get("cwd") or ""
        words = vocab.confirmed_terms(r["text"] for r in self.correction_rows() if r.get("nb") == nb)
        f = self._nb_dir(nb) / "confirmed-terms.json"
        if f.exists():
            words.update(json.loads(f.read_text("utf-8")))
        return vocab.pick(doc, vocab.project_terms(cwd), page_text, confirmed=words)

    def new_sub_dir(self, now=None):
        """新建一次投递的文件夹，返回（投递编号, 文件夹）。编号是时间到秒加 4 位随机尾巴（SUB_ID_RE）；
        同一秒里交了很多页、尾巴撞上已有的文件夹时，换一个尾巴再建，编号的样子不变
        （2026-12-08 GitHub 上 Linux 的测试一秒内交了很多页，撞过一次，mkdir 报已存在）。"""
        stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S-")
        for left in range(100, 0, -1):
            sub_id = stamp + uuid.uuid4().hex[:4]
            d = self.data / "submissions" / sub_id
            try:
                d.mkdir(parents=True)
            except FileExistsError:
                if left == 1:
                    raise
                continue
            return sub_id, d

    def locate(self, sid, submission=None, page_no=None):
        """Claude 说的「那一页」：某次投递（整本检测时再加页码），否则平板当前那一页，否则最近一次投递。

        返回 {id, nb, page, groups, gx, crop, sel, level, rot, vx}；groups 为 {编号: bbox}，gx 为 {编号: {ids, red, sel}}
        （每组的笔迹 id，平板据此记住批注指着哪几笔），vx 为 {s 编号: 修改建议的 id}，crop 把图片像素换回页面坐标；
        rot 为 Claude 看到的图是这一页转到多少度时画的（None 表示就是现在的样子）。
        """
        if submission:
            meta = self.load_submission(submission)
        elif self.bridge.where:  # 没指定投递：平板当前那一页（box 用页面坐标）
            w = self.bridge.where
            # page_key：平板报位置时带的那一页的键（2026-11-17）；平板手上的页序过时了也写到它眼前那一页上，那一页删掉了就不写
            # gen：平板报位置时带的、或那之后换版时服务记上的（follow_update），那一页的键是哪一版的（2026-12-20 C19）
            meta = {"id": "direct-" + uuid.uuid4().hex[:6], "nb": w["nb"], "page": w["page"], "page_key": w.get("key"),
                    "page_gen": w.get("gen"), "groups": [],
                    "crop": {"x0": 0, "y0": 0, "scale": 1}, "sel": None, "level": None, "rot": None}
        else:
            meta = self.latest_submission_for(sid)
        if not meta:
            raise ValueError("平板没有打开草稿纸，也还没收到过这个对话的投递，没法确定是哪一页。")
        if meta.get("kind") == "scan":
            entries = meta.get("pages") or {}
            if page_no is None and len(entries) == 1:
                page_no = next(iter(entries))
            ent = entries.get(str(page_no)) if page_no is not None else None
            if not ent:
                raise ValueError(f"整本检测 {meta['id']} 里没有第 {page_no} 页；有：{'、'.join(entries) or '（无）'}（用 page 指定页码）")
            gx = ent.get("gx") or {}
            # reds：这一页这次新写的红笔（要交读法的那几组）；live：这一页没全擦掉的组。旧的整本检测没记这两样：按 gx 推
            loc = {"id": meta["id"], "nb": meta["nb"], "page": ent["page"], "key": ent.get("key"), "groups": ent["groups"],
                   "recognition": ent.get("recognition") or {},
                   # image：AI 给的 box 是按哪张图的像素（crop 把它换回页面坐标）；确认卡片的框出了纸时据此说清
                   "image": str(self.data / "submissions" / meta["id"] / f"p{int(str(page_no)):03d}.png"),
                   "crop": ent["crop"], "sel": None, "level": meta.get("level"), "rot": ent.get("rot"), "gx": gx,
                   "vx": ent.get("vx") or {},
                   "reds": ent["reds"] if "reds" in ent else [g for g, x in gx.items() if x.get("red") and x.get("sel")],
                   "live": ent["live"] if "live" in ent else list(gx), "marks": ent.get("marks") or [],
                   "unread": ent.get("unread") or [],
                   # 几页一起交的一页（只在内存里，不存）：这里的 reds 只有这次新写的，App.which_answers 据此另数消息里标成问题的旧红笔
                   "scan": True}
        else:
            groups, gx, reds, live, marks = meta.get("groups") or [], {}, [], [], []
            recognition = {}
            if isinstance(groups, list):
                recognition = {g["id"]: g for g in groups if "id" in g and (g.get("reco"))}
                gx = {g["id"]: {"ids": g["ids"], "red": bool(g.get("red")), "sel": bool(g.get("inSel")),
                                **({"version": g["version"]} if g.get("version") else {})}
                      for g in groups if "id" in g and g.get("ids")}
                # 整页交上来的：还要回答的红笔问题（之前几轮回答过的不算）要交读法；全擦掉的组不算
                live = [g["id"] for g in groups if "id" in g and (g.get("n") or 1) > (g.get("erased") or 0)]
                # 只是划线的：不用交读法。bare：按形状认出的长线、波浪线（长线不送去认字，mark_like 认不出，2026-11-29）
                marks = [g["id"] for g in groups if g.get("id") in live and (mark_like(g) or g.get("bare"))]
                reds = [g["id"] for g in groups if g.get("id") in live and prompt.asking(g) and g["id"] not in marks]
                groups = {g["id"]: g["bbox"] for g in groups if "id" in g and "bbox" in g}
            loc = {"id": meta["id"], "nb": meta["nb"], "page": meta["page"], "key": meta.get("page_key"), "groups": groups,
                   "recognition": recognition,
                   "crop": meta.get("crop"), "sel": meta.get("sel"), "level": meta.get("level"), "rot": meta.get("rot"), "gx": gx,
                   "vx": {v["id"]: v["ref"] for v in meta.get("verdicts") or [] if isinstance(v, dict) and v.get("id") and v.get("ref")},
                   "reds": reds, "live": live, "marks": marks, "unread": meta.get("unread") or [],
                   # 这一页那张图（有拼接时是总览图，box 按它算）；平板当前那一页（direct-）没有图，box 是页面坐标
                   "image": None if meta["id"].startswith("direct-") else
                   str(self.data / "submissions" / meta["id"] / ("overview.png" if meta.get("stitch") else "crop.jpg"))}
            if isinstance(meta.get("redo"), dict):  # 卡片上的「再短点」「展开讲」请的重写（2026-11-17）：bridge_reply 据此把回应接到那张卡片下面
                loc["redo"] = meta["redo"]
        loc["initialTier"] = "full" if meta.get("size") == "full" else "clear"
        # 投递之后书可能换成了新版、跟着改了名：文档页的记录带着 page_gen 的，按新旧页对照把键换成新版里的（2026-12-20 C19）；
        # 那一页在新版里没了就抛 BookChanged，不写到新版里占了这个键的别的页上。没有 page_gen 的（以前的记录）照旧只跟改名。
        # recorded：记录里原来的本子、键、版本（只在内存里）：bridge_reply、bridge_confirm 入队、登记前持锁从它再换一次
        loc["recorded"] = (loc["nb"], loc["key"], meta.get("page_gen"))
        loc["nb"], loc["key"] = self.record_key(*loc["recorded"])
        # 投递之后用户可能插了页、删了页：按页的键找它现在是第几页
        if not loc["key"]:
            loc["key"] = self.page_key(loc["nb"], loc["page"])
        now = self.index_of_key(loc["nb"], loc["key"])
        if now is None:
            raise ValueError("那一页已删除，可在侧边栏的「显示已删的页」里还原")
        loc["page"] = now
        return loc

    def relocate(self, loc):
        """locate 交回的那一页，在要写进去的那一刻（调用方拿着 file_lock，和 update_document 挪笔迹互斥）从记录里原来的本子、键、版本
        （loc["recorded"]）再换一次（2026-12-20 C19）：locate 以后、写进待取队列以前又换了版，换到现在这一版的键和第几页（就地改 loc）。
        那一页在新版里没了抛 BookChanged，删了抛 ValueError（同 locate）。记录里没有键的（很早以前的）照 locate 找到的。"""
        nb, key, gen = loc["recorded"]
        if not key:
            return loc
        nb, key = self.record_key(nb, key, gen)
        if (nb, key) != (loc["nb"], loc["key"]):
            now = self.index_of_key(nb, key)
            if now is None:
                raise ValueError("那一页已删除，可在侧边栏的「显示已删的页」里还原")
            loc.update(nb=nb, key=key, page=now)
        return loc

    # -- 整本检测：在服务器上把每页（底图 + 笔迹 + 批注）画成图

    def page_count(self, nb):
        return self.notebook_info(nb)["pages"]

    def resolve_nb(self, want, claude=False):
        """Claude 说的本子：id，或名字（书名、「草稿本」、推送本子的「推送 · 文件夹名」；也可只写名字的一部分）。

        claude=True（/bridge 一侧，2026-11-16 用户定「拦住，也不列名字」）：只在本地的本子只在写全了时认出来（id、名字，
        或文件名去掉扩展名后和名字一样），由调用的地方拦下；只写了一部分的不往它们上面配，出错时列出的现有本子里也没有它们。
        平板一侧（文件提示上的「更新」「替换」）照旧都认。"""
        items = self.notebooks()
        want = str(want).strip()
        for key in ("id", "title"):
            hit = [n for n in items if n[key] == want]
            if hit:
                return hit[0]["id"]
        # 英文的 AI 照消息里的英文名写的自带本子（Scratchpad、Pushed · 文件夹名……，见 ai_name）：换回中文名再对一次（2026-12-13）
        back = name_from_ai(want)
        hit = [n for n in items if back and n["title"] == back]
        if hit:
            return hit[0]["id"]
        stem = Path(want).stem.lower()
        if claude:
            hit = [n for n in items if n.get("local") and stem and n["title"].lower() == stem]
            if hit:
                return hit[0]["id"]
            items = [n for n in items if not n.get("local")]
        hit = [n for n in items if stem and (stem in n["title"].lower() or n["title"].lower() in stem)]
        if len(hit) == 1:
            return hit[0]["id"]
        raise KeyError(f"没有叫「{want}」的本子；现有：{'、'.join(n['title'] for n in items) or '（没有）'}")

    def page_base(self, nb, i, page=None, *, lay=None, cache=True):
        """返回（底图高度，底图字节或 None）；插入的空白纸没有底图。给了页面 JSON 时，高度按页面的转角（rot）换算。"""
        turn = (lambda h: pages.turned_h(page, h)) if page else (lambda h: h)
        lay = lay or self.layout_of(nb, create=cache)
        e = lay.entry(int(i))
        if "pdf" in e:
            with self.pdf_lock:
                r = self._doc(nb[5:])[e["pdf"]].rect
            return turn(round(PAGE_W * r.height / r.width, 1)), self.book_page_jpeg(nb[5:], e["pdf"], cache=cache)
        if "board" in e:
            p = self.board_index(nb)["pages"][e["board"]]
            return turn(p["h"]), None if p.get("fullOrigin") else self.board_image(e["board"], nb)
        pdf_h = []
        if nb.startswith("book:"):
            with self.pdf_lock:
                pdf_h = [round(PAGE_W * p.rect.height / p.rect.width, 1) for p in self._doc(nb[5:])]
        return turn(blank_height(lay, int(i), self.setting(nb, "paper", "portrait", create=cache), pdf_h)), None

    def _seen_file(self, nb):
        return self._nb_dir(nb) / "seen.json"

    def _seen_by(self, nb):
        """{对话 sid: {页的键: 那个对话看到哪一笔为止}}。以前不分对话记的放在 "_"，第一个来记的对话接着用；
        以前按页码记的（"3"）换成键（"p0003"）。"""
        f = self._seen_file(nb)
        raw = json.loads(read_whole(f)) if f.exists() else {}
        by = raw["by"] if isinstance(raw.get("by"), dict) else ({"_": raw} if raw else {})
        return {sid: {(f"p{int(k):04d}" if k.isdigit() else k): v for k, v in d.items()} for sid, d in by.items()}

    def seen(self, nb, sid=None):
        """读取这个对话的原始记录；旧本子还没分给对话的记录放在「_」。"""
        by = self._seen_by(nb)
        return by.get(sid or "_", by.get("_", {}))

    def page_baselines(self, nb, sid):
        """按页取（起算时刻，是否第一次看）：自己看过是 False，只有别的对话看过是 "other"；缺页按（0，True）算。"""
        by = self._seen_by(nb)
        latest = {}
        for stamps in by.values():
            for key, t in stamps.items():
                latest[key] = max(latest.get(key, 0), t)
        own = by.get(sid or "_", {})
        return {key: (own[key], False) if key in own else (t, "other") for key, t in latest.items()}

    def mark_seen(self, nb, stamps, sid=None):
        """记下每页这个对话已经看到哪一笔为止（平板时钟），下次只把之后的标成新写的。stamps：{页的键: 时刻}。"""
        with self.file_lock:
            by, k = self._seen_by(nb), sid or "_"
            if k not in by and "_" in by:
                by[k] = by.pop("_")  # 以前不分对话记的：归第一个来记的对话
            s = by.setdefault(k, {})
            for key, t in stamps.items():
                s[key] = max(s.get(key, 0), t)
            write_whole(self._seen_file(nb), json.dumps({"by": by}))

    def scan(self, nb, page_nos=None, only_new=False, region=None, target=None, origin="claude", only_keys=None, size=None,
             viewport=None, viewport_key=None, skip_keys=None, out=None, gen=None):
        """把一本里写过字的页（或指定的页）画成图，写成一条消息。返回（投递编号, 消息, 页数）。
        only_keys：只取这些键的页（推送本子里几页一起交时，只带上和眼前这一页发往同一个对话的页，见 push_group_keys）。
        size：平板点「AI」几页一起交时「AI」旁边那个开关选的档（2026-11-17），消息里带一句（prompt.size_line）。
        用户点「AI」几页一起交的（origin 是 tablet，viewport_key 是眼前这一页，2026-12-16 D）：眼前这一页不是空的就一定带上，
        即使它这次没有新写的（别的对话看过）；SCAN_MAX_PAGES 截掉的也不是它。skip_keys：平板说这次不带的页（「不发了」的、
        排着只发圈中的），眼前这一页除外。out（给了一个 dict）：填上实际带了的页的键（keys，按页序）和因为页数上限没带上的页数（more）。
        文档（2026-12-20 C19）：开头在存页那把锁里记下这本更新过几次（gen0，记进交稿记录顶层的 page_gen：这次的键都出自这一版的页序），
        写记录、记账以前再核一次（中间按第几页读页、画图）；换了版就清掉交稿文件夹、抛 BookChanged。gen：平板交时换键那一刻的版本
        （api_send_all），和 gen0 不一样（换完键又换了版）也抛。"""
        self.ensure_shareable(nb)
        if fitz is None:
            raise ValueError("没有安装 PyMuPDF，不能整本检测")
        gen0 = None
        if nb.startswith("book:"):
            with self.page_lock:
                gen0 = self.book_gen(nb)
            if gen is not None and gen != gen0:
                raise BookChanged(SEND_BOOK_CHANGED)
        n = self.page_count(nb)
        if page_nos:
            idxs = sorted({int(p) - 1 for p in page_nos if 1 <= int(p) <= n})
            if not idxs:
                raise ValueError(f"页码超出范围（这本共 {n} 页）")
        else:
            idxs = list(range(n))
        here = viewport_key if origin == "tablet" and viewport_key and not page_nos else None  # 用户点「AI」时眼前这一页
        if only_keys is not None or skip_keys:
            lay0 = self.layout_of(nb)
            idxs = [i for i in idxs if (only_keys is None or lay0.entry(i)["key"] in only_keys)
                    and (lay0.entry(i)["key"] == here or lay0.entry(i)["key"] not in (skip_keys or ()))]
        if region and len(idxs) != 1:
            raise ValueError("region 只能配合单独一页使用")
        baselines = self.page_baselines(nb, target)
        unplaced = self.unplaced(nb)
        who_cache = {}  # 蓝字是谁写的：按投递编号记着交给了哪个对话（App.who_wrote），这一次里只读一遍
        unplaced_other = self.unplaced_others(nb, target, who_cache) if unplaced else {}
        lay = self.layout_of(nb)
        picked, skipped_old = [], 0
        for i in idxs:
            page = json.loads(self.load_page(nb, i))
            fresh_cards = self.unsent_card_marks(nb, lay.entry(i)["key"], page)  # 长回答卡片上有还没交的红字：也算有新东西
            # 眼前这一页有没擦掉的笔迹或蓝字就一定带上（2026-12-16 D，和平板 check() 认「这一页还没写字」的一样）
            forced = here is not None and lay.entry(i)["key"] == here and (pages.has_ink(page) or bool(pages.ai_shown(page)))
            if not page_nos and not pages.has_ink(page) and not fresh_cards and not forced:
                continue
            t_seen, _ = baselines.get(lay.entry(i)["key"], (0, True))
            groups = self.new_groups(page, t_seen)
            if (only_new and not page_nos and not forced and not any(g["inSel"] for g in groups)
                    and not self.unsent_verdicts(nb, lay.entry(i)["key"], page) and not fresh_cards
                    and not (origin == "tablet" and self.pending_read_fixes(nb, lay.entry(i)["key"], page, groups))):
                skipped_old += 1
                continue
            picked.append((i, page, groups))
        truncated = max(0, len(picked) - SCAN_MAX_PAGES)
        dropped = []  # 眼前这一页在上限之外、换进来以后，截掉的那几页的页码（给 AI 的话不能再说「后面还有」）
        if truncated and here is not None and any(lay.entry(i)["key"] == here for i, _, _ in picked[SCAN_MAX_PAGES:]):
            kept = picked[:SCAN_MAX_PAGES - 1] + [p for p in picked[SCAN_MAX_PAGES:] if lay.entry(p[0])["key"] == here]
            dropped = [i + 1 for i, _, _ in picked if all(i != k for k, _, _ in kept)]
            picked = kept
        else:
            picked = picked[:SCAN_MAX_PAGES]
        if out is not None:
            out.update(keys=[lay.entry(i)["key"] for i, _, _ in picked], more=truncated)
        preptime.lap("pick")
        sub_id, d = self.new_sub_dir()
        entries, infos, stamps, sent, msent, lsent = {}, [], {}, {}, {}, {}
        blank = self.blank_nb(nb)  # 空白本子：图里整页是纸、没有右边那一栏，范围包住这一页上所有的东西（pages.blank_rect）
        all_sheets = []
        joins_left = inksheet.MAX_JOINS
        unread_left = READ_MORE
        for i, page, groups in picked:
            base_h, bg = self.page_base(nb, i, page)
            for g in groups:
                g["on"] = pages.group_on(page, g["bbox"], base_h, bg is not None)
            key_i = lay.entry(i)["key"]
            verdicts = self.page_verdicts(page, groups, self.pending_vsent(nb, key_i))
            h = max(base_h, page.get("h") or 0)
            x0, y0 = 0, 0
            if region:
                px0, py0, tw, h = pages.paper_rect(page, base_h, blank=blank)  # 整张纸的宽；空白本子包住纸外的东西
                x0 = px0
                y0 = max(py0, min(float(region[0]), h - 50))
                clip = [x0, y0, tw, min(h, max(y0 + 50, float(region[1])))]
                scale = pages.fit_scale(tw - x0, clip[3] - clip[1], cap=1.6)
            else:
                (x0, y0), (right, bottom) = pages.content_origin(page, blank=blank), pages.content_extent(page, base_h, blank=blank)
                clip = [x0, y0, right, bottom]
                scale = pages.fit_scale(right - x0, bottom - y0)
            img = d / f"p{i + 1:03d}.png"
            # 整页逐组尝试；只截一段时，只统计这一段里应当出现的编号。
            labelled = [g for g in groups + verdicts if not region or pages.box_dist(g["bbox"], clip) == 0]
            key = lay.entry(i)["key"]
            vis = dict(pages.group_strokes(pages.ink(page)))
            layout = relations.page_layout(groups, vis) if origin == "tablet" else None
            for g in groups:
                if g["id"] in vis:
                    g["version"] = paragraphs.version(vis[g["id"]])
            rows = []
            if origin == "tablet":
                self.number_submitted_reads(nb, key, page, gen0)
                rows = paragraphs.table(page, groups, vis, dict(zip(("x0", "y0", "x1", "y1"), clip)),
                                        False, baselines.get(key, (0, True))[0], layout=layout)
            omit = {r["group"] for r in rows if not r["keep"]}
            frames = {r["group"]: dict(id=r["pid"], bbox=r["bbox"]) for r in rows if r["pid"]}
            if frames:
                labelled = [frames.get(g["id"], g) for g in labelled]
            # 图里的像素 (px, py) = 页面坐标 ((px / scale + x0), (py / scale + y0))：下面记进 crop，Claude 回的 box 按它换回去
            preptime.lap("page_setup")
            missing = pages.render_page(page, str(img), base_h, bg, labelled, scale, clip, blank=blank)
            preptime.lap("page_image")
            self.attach_lines(groups, vis)
            # 和单页交一样：还在的每一笔都答过，整组才标「回答过」。仍有问题的页才配字帖。
            cover = self.answer_cover(page)
            for g in groups:
                strokes = vis.get(g["id"])
                if g["red"] and strokes:
                    g["ids"] = [s["id"] for s in strokes]
                    g["answered"] = all(s.get("faded") or s["id"] in cover for s in strokes)
            red_runs.extend_answered(groups, page, *self.sent_records(key_i))
            if target:  # 不知道是哪个对话来取的（没带 sid）：分不出「别的对话」，只标回答过
                self.answered_elsewhere(groups, cover, target, who_cache)
            open_red = any(prompt.asking(g) and g["id"] in vis for g in groups)
            sheets, omitted = [], False
            reco_stats = {}
            preptime.lap("relations")  # 上面这段：哪些组回答过（读以前的交稿记录）
            if origin == "tablet" and open_red:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    reco = pool.submit(preptime.bind(self.attach_reco, "reco"), nb, i, groups, page=page, join_limit=joins_left,
                                       key=key, stats=reco_stats, layout=layout)
                    # 和单页交认字挑组同一个判断；这里的组都出自 new_groups（每组都赋了 inSel），g.get 和 g[] 一样
                    selected = [g for g in groups if g["id"] not in omit and submission.reco_wanted(g)]
                    sheets, omitted = self.attach_sheet(inksheet.priority(selected, vis), d / f"p{i + 1:03d}-sheet.png")
                    preptime.lap("sheet")
                    joins_left -= reco.result()
                    preptime.lap("wait_reco")
                all_sheets.extend(sheets)
            elif origin == "tablet":
                joins_left -= self.attach_reco(nb, i, groups, page=page, join_limit=joins_left,
                                               key=key, stats=reco_stats, layout=layout)
                preptime.lap("reco")
            else:
                self.attach_reco(nb, i, groups, page=page, key=key, stats=reco_stats)
                preptime.lap("reco")
            red_runs.lone_marks(groups)  # 单独的红勾、一短道线不算问题：和单页交一样（2026-11-27）
            unread, unread_more = [], 0
            if origin == "tablet":  # 黑字也交读法（2026-11-27 用户定）：平板一起交的几页，最多 READ_MORE 组是几页合起来的
                unread, unread_more = unread_groups(groups, rows, vis, False, unread_left)
                unread_left -= len(unread)
            self.mark_note_reds(page, groups, vis)  # 红笔写在纸上的短批注上：书写过程里写明是哪条（2026-11-18）
            gx = {g["id"]:{"ids": [s["id"] for s in vis[g["id"]]], "red": g["red"], "sel": g["inSel"],
                           "version": g["version"]} for g in groups if g["id"] in vis}
            # 只是划线、圈、箭头的组不用交读法（mark_like；2026-11-17 用户定：几页一起交时也免，和单页交一样）。
            found = {}
            described = relations.describe(groups, vis, relations.blue_targets(page, self.ai_lang(target)), found, printed=not blank,
                                           lang=self.ai_lang(target))
            seen, first_time = baselines.get(key, (0, True))
            mark_bare(groups, found, None if first_time else seen)  # 按形状认出的长线、波浪线也免交读法（2026-11-29）
            bare = [g["id"] for g in groups if g["n"] > g["erased"] and (mark_like(g) or g.get("bare"))]
            entries[str(i + 1)] = {"page": i, "key": key, "groups": {g["id"]: g["bbox"] for g in groups}, "gx": gx,
                                   # 交稿那一刻的证据（2026-12-03，见单页交那一处）；AI 自己取的整本检测也存，回答可以答它。
                                   red_runs.EVIDENCE_KEY: self.red_evidence(groups, vis, layout),
                                   "reco_prepared": reco_stats.get("prepared", []),
                                   # 卡片可能过很久才问，按投递时的 Windows 读法补候选，不在后来改过的纸上重新认。
                                   "recognition": {g["id"]: {k: g[k] for k in ("reco", "reco_lang", "reco_join", "reco_join_more",
                                                                                "n", "erased", "reco_fraction") if k in g}
                                                   for g in groups if g.get("reco") or g.get("reco_join") or g.get("reco_join_more")},
                                   "crop": {"x0": x0, "y0": y0, "scale": scale}, "rot": page.get("rot") or 0,
                                   "vx": {v["id"]: v["ref"] for v in verdicts},
                                   # 要交读法的是起算时刻之后写过或擦改过、还有笔迹的红笔问题。
                                   "reds": [g["id"] for g in groups if prompt.asking(g) and g["inSel"] and g["id"] in vis and g["id"] not in bare],
                                   "live": [g["id"] for g in groups if g["n"] > g["erased"]], "marks": bare,
                                   **({"unread": unread} if unread else {})}
            # 别的对话写的蓝字（2026-11-17）：长回答、小蓝点的列表里标出来，修改建议标出是别的对话提的，这一页另说一句（others）
            who = (lambda x: self.who_wrote(x, target, who_cache)[0] == "other") if target else (lambda x: False)
            answers = []
            for a in pages.answers_of(page):
                ans = dict({"n": a.get("n"), "q": a.get("q"), "text": pages.answer_text(a), "more": pages.card_replies(a)},
                           **({"note": True} if pages.from_note(a) else {}), **({"open": True} if pages.open_of(a) else {}))
                segs = [who(m) for m in ans["more"]]
                if who(a) or any(segs):
                    ans["by"] = {"other": who(a), "more": segs}
                answers.append(ans)
            for v in verdicts:
                if who(next((a for a in page.get("ai") or [] if isinstance(a, dict) and a.get("id") == v["ref"]), None)):
                    v["other"] = True
            info = {"no": i + 1, "image": str(img), "label": self.page_label(nb, i, target, self.ai_lang(target)), "scale": scale, "h": h, "y0": y0,
                    "groups": groups, "label_missing": missing, "now": pages.last_touch(page), "first": baselines.get(key, (0, True))[1],
                    "clip": clip if region else None, "base_h": base_h, "role": self.page_role(nb, i, target),
                    "verdicts": verdicts, "answers": answers, "sheets": [str(d / s["file"]) for s in sheets],
                    "sheet_omitted": omitted}
            info["relations"] = described
            if key == here:  # 用户点「AI」时眼前这一页：这次没有新写的，消息里说清是为什么带上它（2026-12-16 D）
                info["here"] = True
            if rows:
                info["paragraphs"] = entries[str(i + 1)]["paragraphs"] = rows
            if unread or unread_more:
                info["unread"], info["unread_more"] = unread, unread_more
            preptime.lap("relations")
            if origin == "tablet" and key == viewport_key:
                window = stitch.click_window(viewport, clip)
                if window:
                    # render_window 交回补了 groups、label_missing 的新 tile（不改传进去的 window）
                    window = stitch.render_window(window, d, page, groups, base_h, bg, verdicts, blank)
                    info["window"] = entries[str(i + 1)]["window"] = window
                    preptime.lap("window")
            if origin == "tablet":
                info["read_fixes"] = self.pending_read_fixes(nb, key, page, groups)
                entries[str(i + 1)]["read_fixes"] = info["read_fixes"]
            # 整本消息没有单页的 prev_notes。把图中公式的源码一起交过去，仍按该页的截取范围选。
            formulas = [a for a in pages.ai_shown(page) if a.get("type") == "formula" and (a.get("tex") or a.get("text"))
                        and (box := pages.ai_box(a)) and pages.box_dist(box, clip) == 0][-prompt.PREV_MAX:]
            if formulas:
                info["formulas"] = [{"text": a.get("tex") or a["text"], "other": who(a)} for a in formulas]
            others = self.others_on(page, target, {s["id"]: gid for gid, ss in vis.items() for s in ss},
                                    {a.get("id") for a in pages.answers_of(page) + pages.dot_items(page) + formulas}, who_cache) if target else None
            if others:
                info["others"] = others
            if verdicts:
                sent[i] = [v["ref"] for v in verdicts]
            cards = self.card_images(page, d, prefix=f"p{i + 1:03d}-", me=target or "", cache=who_cache)  # 长回答卡片上的红字：每张卡片一张图
            if cards:
                info["cards"] = cards
                msent[i] = pages.card_mark_ids(cards)
            preptime.lap("cards")
            if "pdf" in lay.entry(i):
                info["pdf"] = str(self.book_path(nb[5:]))
                info["pdf_page"] = lay.entry(i)["pdf"] + 1
            if unplaced.get(i):
                info["unplaced"] = unplaced[i]
                if unplaced_other.get(i):
                    info["unplaced_other"] = unplaced_other[i]
            # 收成小蓝点的短批注：图里只有一个点，字写进消息；浮出来时上面写了还没交的红字的，后面写明图里看不到（SCAN_DOT_UNSENT）。
            # 用户点「AI」几页一起交时，平板已经先把这种小蓝点收成卡片了，不写。别的对话写的前面标〔不是你写的〕（2026-11-17）
            dots = [(prompt.text("OTHERS_TAG", self.ai_lang(target)) if who(a) else "") + str(a["text"]).strip()
                    + (say("SCAN_DOT_UNSENT", self.ai_lang(target)) if origin != "tablet" and pages.unsent_marks(a) else "")
                    for a in pages.dot_items(page)]
            if dots:
                info["dots"] = dots
            infos.append(info)
            stamps[key] = pages.last_touch(page)
            if origin == "tablet":  # 用户点「AI」几页一起交的：这一页交到了哪一笔为止（平板的 lastSent，见 mark_pages_sent）
                lsent[i] = stamps[key]
            preptime.lap("page_rest")
        title = ai_name(self.nb_title(nb), self.ai_lang(target))  # 只进给 AI 的消息：自带的本子名给英文的 AI 说成英文
        owe_now = [r for no, e in entries.items() for r in self.owed_rows(
            next(p["verdicts"] for p in infos if p["no"] == int(no)), e["key"], int(no))]
        # 之前采纳了、还没回报的修改：用户点「AI」几页一起交时列出来（Claude 自己整本检测取来的不列）（B 组⑤）
        owed = self.owed_for(target, skip={r["ref"] for r in owe_now}) if origin == "tablet" and infos else []
        memory = {}
        if infos:
            texts = [self.page_text(nb, i) for i, _, _ in picked]
            memory["corrections"] = self.corrections_for((g for _, _, groups in picked for g in groups), texts, nb=nb)
            memory["vocab"] = self.vocab_for(nb, target or "", "\n".join(texts))
        preptime.lap("memory")
        text = prompt.build_scan_message(title, infos, sub_id, origin=origin, only_new=only_new,
                                         skipped_old=skipped_old, truncated=truncated, dropped=dropped, owed=owed, size=size,
                                         memory=memory, lang=self.ai_lang(target))
        preptime.lap("message")
        meta = {"id": sub_id, "kind": "scan", "nb": nb, **({} if gen0 is None else {"page_gen": gen0}), "target": target,
                "created": datetime.now().isoformat(timespec="seconds"), "pages": entries, "sheets": all_sheets}
        if origin == "tablet" and size in ("brief", "clear", "full"):
            meta["size"] = size
        # 核版本和下面按键写的记录、记账在同一次 file_lock 里（换版挪键也拿着它）
        with self.file_lock:
            if gen0 is not None and self.book_gen(nb) != gen0:
                shutil.rmtree(d, ignore_errors=True)
                raise BookChanged(SEND_BOOK_CHANGED if origin == "tablet" else SCAN_BOOK_CHANGED)
            (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
            (d / "message.txt").write_text(text, "utf-8")
            self.record_owed(sub_id, target, nb, owe_now)
            self.mark_seen(nb, stamps, target)
            if sent:  # 这几条决定 Claude 收到了：记下，平板画淡、不再发
                self.mark_verdicts_sent(nb, sent)
            if origin == "tablet" or msent:
                self.scan_cards[sub_id] = {c: ids for cards in msent.values() for c, ids in cards.items()}
                while len(self.scan_cards) > self.OP_KEEP:
                    self.scan_cards.popitem(last=False)
            if msent:  # 卡片上的这几笔红字交过了：平板记下这一轮，圈号上的红点没了
                self.mark_cards_sent(nb, msent, sub_id)
            if lsent:  # 这几页交过了：平板记下交到了哪一笔为止
                self.mark_pages_sent(nb, lsent, sub_id)
        preptime.lap("write")
        return sub_id, text, len(infos)

    def new_groups(self, page, t_seen):
        """这一页的笔迹分组；inSel 表示从这一页的起算时刻之后新写或擦改的。"""
        groups = pages.compute_groups(pages.ink(page))
        for g in groups:
            g["inSel"] = g["t1"] > t_seen or (g.get("erasedAt") or 0) > t_seen
        return groups

    def new_pages(self, nb, sid=None, keys=None, only=None):
        """这本里有新笔迹的页（起算时刻见 page_baselines）：平板点「AI」时，除了当前页还有别的页就几页一起交。
        给了 keys（一个列表）：同样几页的键按顺序放进去（和页码是同一次读的页序）。only：只看这些键的页（push_group_keys）。"""
        if self.is_local(nb):
            return []
        baselines, lay, out = self.page_baselines(nb, sid), self.layout_of(nb), []
        for i, e in enumerate(lay.pages):
            if only is not None and e["key"] not in only:
                continue
            f = self._key_file(nb, e["key"])
            if not f.exists():
                continue
            page = json.loads(read_whole(f))
            t_seen, _ = baselines.get(e["key"], (0, True))
            groups = self.new_groups(page, t_seen) if pages.has_ink(page) else []
            if not (any(g["inSel"] for g in groups) or (groups and self.unsent_verdicts(nb, e["key"], page))
                    or self.unsent_card_marks(nb, e["key"], page) or self.pending_read_fixes(nb, e["key"], page, groups)):
                continue
            out.append(i)
            if keys is not None:
                keys.append(e["key"])
        return out

    def unsent_card_marks(self, nb, key, page):
        """这一页长回答的卡片上有没有还没交给 Claude 的红字（排在待处理队列里、平板还没合进页面的「交过了」不算）。"""
        skip = self.pending_msent(nb, key)
        return any(m.get("id") not in skip for a in page.get("ai") or [] if isinstance(a, dict) for m in pages.unsent_marks(a))

    def mark_cards_sent(self, nb, sent, req):
        """几页一起交带上的卡片红字记成交过了（req 是这一轮的投递编号）：和 ✓/× 决定一样排进那几页的待处理队列
        （平板合进页面），并告诉平板它手里的这几页也跟着改。不直接改页面文件。sent：{页号: {长回答 id: [红字 id]}}。"""
        lay = self.layout_of(nb)
        for i, cards in sent.items():
            self.add_pending(nb, lay.entry(i)["key"], {"msent": cards, "req": req, "t": int(time.time() * 1000)})
        # keys：各页的键（2026-11-17）。平板按键找手上的那一页，页序在别处改过、它还没刷新时不记到别的页上
        self.bridge.emit("msent", nb=nb, req=req, pages={str(i): c for i, c in sent.items()},
                         keys={str(i): lay.entry(i)["key"] for i in sent})

    def mark_pages_sent(self, nb, sent, req):
        """用户点「AI」几页一起交上去的那几页：记下各页交到了哪一笔为止（那一页当时最后落笔、擦除的时刻，平板的时钟）。
        单页交时平板自己记（页面的 lastSent）；几页一起交时别的页不在平板手上，和卡片红字一样排进那几页的待处理队列
        （平板打开时合进 lastSent）、并告诉平板它手里的那几页。平板只在「短批注上的红字什么时候收成卡片」时看 lastSent：
        上次交稿之前写的不再收（免得几页一起交时当普通红笔交过的、下次单页交时又被收成卡片再交一次）。
        不直接改页面文件。sent：{页号: 时刻}。"""
        lay = self.layout_of(nb)
        now = int(time.time() * 1000)
        for i, t in sent.items():
            self.add_pending(nb, lay.entry(i)["key"], {"lsent": t, "req": req, "t": now})
        self.bridge.emit("lsent", nb=nb, req=req, pages={str(i): t for i, t in sent.items()},
                         keys={str(i): lay.entry(i)["key"] for i in sent})

    def pending_msent(self, nb, key):
        """还在队列里、平板还没合进页面的「卡片红字交过了」标记（红字的 id）。"""
        f = self._key_file(nb, key, ".pending.json")
        if not f.exists():
            return set()
        try:
            return {x for e in self.read_pending(f) if isinstance(e, dict) and isinstance(e.get("msent"), dict)
                    for ids in e["msent"].values() if isinstance(ids, list) for x in ids}
        except (FileNotFoundError, ValueError):
            return set()

    def unsent_verdicts(self, nb, key, page):
        """这一页上有没有点了 ✓/×、还没发给 Claude 的决定：有的话没写新字也算「有新东西的页」。
        决定跟着下一次点「AI」走，不能因为那一页没写新字就落下。"""
        skip = self.pending_vsent(nb, key)
        return any(a.get("type") in VOTE_TYPES and a.get("verdict") in ("yes", "no") and a.get("box")
                   and not a.get("sent") and not a.get("dismissed") and a.get("id") not in skip
                   for a in page.get("ai") or [])

    def page_verdicts(self, page, groups, skip=frozenset()):
        """整本发送时这一页要带上的：点了 ✓/×、还没发过的修改建议（s 编号），带 id 和 bbox（标在图里）。"""
        gid = {s["id"]: g for g, ss in pages.group_strokes(pages.ink(page)) for s in ss}
        live = [s for s in pages.ink(page) if s.get("pts") and not s.get("erasedAt")]
        verdicts = []
        for a in page.get("ai") or []:
            skipped = a.get("sent") or a.get("id") in skip  # skip：已发、平板还没合进页面的
            if a.get("type") not in VOTE_TYPES or skipped or a.get("dismissed") or a.get("verdict") not in ("yes", "no") or not a.get("box"):
                continue
            b, on = a["box"], set(pages.id_list(a.get("on")))  # 坏回应不挡交稿（2026-12-03）
            z = [b[0] - 40, b[1] - 40, b[2] + 40, b[3] + 40]
            near = sorted({gid[s["id"]] for s in live if s["id"] in gid and s["id"] not in on and s.get("t0", 0) > (a.get("t") or 0)
                           and pages.box_dist(pages.stroke_box(s), z) == 0}, key=lambda x: int(x[1:]))
            verdicts.append({"id": f"s{len(verdicts) + 1}", "ref": a["id"], "kind": a["type"], "text": a.get("text") or "", "verdict": a["verdict"],
                             "on": "doc" if a.get("onDoc") else "mine", "near": "、".join(near), "bbox": b})
        return verdicts

    def mark_verdicts_sent(self, nb, sent):
        """整本发送带上的 ✓/× 决定记成发过了：排进那几页的待处理队列（平板合进页面、记 sent: true），并告诉平板它手里的这几页也跟着改。
        不直接改页面文件：平板可能正开着那一页，直接改会和它的保存互相覆盖。"""
        lay = self.layout_of(nb)
        for i, ids in sent.items():
            self.add_pending(nb, lay.entry(i)["key"], {"vsent": ids, "t": int(time.time() * 1000)})
        self.bridge.emit("vsent", nb=nb, pages={str(i): ids for i, ids in sent.items()},
                         keys={str(i): lay.entry(i)["key"] for i in sent})

    def pending_vsent(self, nb, key):
        """还在队列里、平板还没合进页面的「已发」标记（建议的 id）。"""
        f = self._key_file(nb, key, ".pending.json")
        if not f.exists():
            return set()
        try:
            return {x for e in self.read_pending(f) for x in e.get("vsent") or []}
        except (FileNotFoundError, ValueError):
            return set()

    # -- 服务把关的两条（2026-11-16 规则瘦身 B 组④⑤）：读法漏了哪几组、采纳的修改还没回报的

    READS_KEEP = 300  # reads_seen 最多记这么多次投递（按页），旧的丢掉

    def reads_owed(self, loc, items, lines_by_group=None):
        """这次投递（整本的按页）还缺哪几组的读法：红笔那几组（loc["reds"]）、到这次为止回应到的那几组（anchor、from、to、anchors
        指着的、这一页上没全擦掉的组）和消息里列出的还没有读法的组（loc["unread"]），减去到这次为止交过 read 的。几次 ink_reply 合起来算（Claude 可以先写批注、后交读法）。
        返回组号，已交过部分行的组列出缺的行；按组号、行号的数字排。没指明投递的（写到平板当前页）不查。"""
        live = set(loc.get("live") or ())
        if not live or str(loc.get("id") or "").startswith("direct-"):
            return []

        def base(v):
            g = str(v).strip().lower().split(":")[0]
            return "g" + g if g.isdigit() else g

        anchors = [it["anchor"] for it in items if it["type"] == "read" and it.get("anchor")]
        partial = {a for a in anchors if isinstance(a, str) and LINE_ANCHOR.fullmatch(a)}
        if lines_by_group is None:
            lines_by_group = self.group_lines(loc, partial)
        with self.reads_lock:
            rec = self.reads_seen.pop((loc["id"], loc.get("key")), None) or {"read": set(), "hit": set(), "lines": {}}
            self.reads_seen[(loc["id"], loc.get("key"))] = rec  # 放回最后：最近用到的留着
            while len(self.reads_seen) > self.READS_KEEP:
                del self.reads_seen[next(iter(self.reads_seen))]
            for a in anchors:
                gid = base(a)
                if a in partial:
                    k = int(a.split(":")[1])
                    n = len(lines_by_group.get(gid, ()))
                    if 1 <= k <= n:
                        _, seen = rec["lines"].get(gid, (0, set()))
                        seen.add(k)
                        rec["lines"][gid] = n, seen
                        continue
                rec["read"].add(gid)
            for it in items:
                if it["type"] not in ("read", "result"):
                    refs = [it.get(k) for k in ("anchor", "from", "to")] + list(it.get("anchors") or [])
                    rec["hit"].update(b for b in (base(v) for v in refs if v) if b in live)
            want = live & (rec["hit"] | set(loc.get("reds") or ()) | set(loc.get("unread") or ()))
            num = lambda g: int(g[1:]) if g[1:].isdigit() else 0  # noqa: E731
            marks = set(loc.get("marks") or ())  # 只是划线的组：红笔也好、回应时指到它也好，都不点名要读法
            missing = []
            for gid in sorted(want - rec["read"] - marks, key=num):
                if gid in rec["lines"]:
                    count, seen = rec["lines"][gid]
                    missing.extend(f"{gid}:{k}" for k in range(1, count + 1) if k not in seen)
                else:
                    missing.append(gid)
            return missing

    # -- 这条回答答了哪道（2026-12-16，send-c）：只在服务这一处判，判出来的交给平板（回写条目上的 answersRed），平板不再自己数。
    #    以前平板把没指明答哪道的长回答记成答了这一轮交上去的全部红笔问题，下一轮它们被标成「回答过」，问题就悄悄掉了

    def pending_entries(self, nb, key):
        """这一页还在待处理文件里、平板还没取走的回写（只读，不取走、不改）。读不出当没有。"""
        with self.file_lock:
            f = self._key_file(nb, key, ".pending.json")
            try:
                entries = self.read_pending(f) if f.exists() else []
            except (OSError, ValueError):
                return []
        return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []

    @staticmethod
    def _said_type(raw, k, it):
        """回话里说第 k 条是什么：照 AI 交来的写（短批注写长了收成 write 的，仍说 note），前后各一个空格（和 REPLY_REJECTED 一样）。"""
        t = raw[k - 1].get("type") if isinstance(raw, list) and 0 < k <= len(raw) and isinstance(raw[k - 1], dict) else None
        return f" {t if t in ITEM_TYPES else it['type']} "

    def unknown_group_refs(self, loc, kept, raw, lang="zh"):
        """① 组号不存在的不收：留下的每一条里平板会按组表去找的组号（group_refs），基组号（g3:2 取 g3，纯数字补成 g+数字）
        不在这一页的组表里，这一条不收（不画、不算答），回话说第几条、哪个组号不存在、这一页有哪些组（太多时截短）、要指印刷的字
        或空白处可以改用 box。g3:9 这类行号超了的照旧当整组，不算不存在。没有组表的（direct-：没投递、写到平板当前页；
        交上来没有分组的）判不了，不查。raw：AI 交来的原样 items（说第几条是什么用）。返回（留下的 [(第几条, 批注)], 告诉 AI 的话）。"""
        table = loc.get("groups")
        if str(loc.get("id") or "").startswith("direct-") or not isinstance(table, dict) or not table:
            return kept, []
        ids = sorted((g for g in table if ":" not in str(g)), key=group_order)
        sep = say("LIST_SEP", lang)
        listed = sep.join(ids[:GROUPS_SHOWN])
        if len(ids) > GROUPS_SHOWN:
            listed = prompt.text("REPLY_GROUPS_MORE", lang).format(ids=listed, n=len(ids))
        out, notes = [], []
        for k, it in kept:
            bad = [(f, v) for f, v in group_refs(it) if group_key(v).split(":")[0] not in table]
            if not bad:
                out.append((k, it))
                continue
            refs = sep.join(prompt.text("REPLY_NO_GROUP_REF", lang).format(field=f, ref=str(v).strip()) for f, v in bad)
            notes.append(prompt.text("REPLY_NO_GROUP", lang).format(k=k, type=self._said_type(raw, k, it), refs=refs, ids=listed))
        return out, notes

    def which_answers(self, loc, kept, raw, groups, gx, lang="zh"):
        """② 没指明答哪道的 write：不带 card、cid、redo（回应卡片、重写不在这条里），又没用 anchor 指着这一页上还在的一组
        （没写、写了 end、sel、只给了 box、box 和 anchor 都给——平板按 box 放，暂定算没指明——、组在表里却没有笔号、那几笔已不在页上）。
        数这一页还没答的红笔问题：这次投递交上去时还要答的（loc["reds"]：已经去掉了回答过的、套索没圈的、单独的红勾、记号；
        几页一起交的按页；那里的 reds 只有这次新写的，另把这一页还在、不是记号的红笔组都算上，见下面），去掉交出去以后已经被回答
        盖住的——存着的这一页上没划掉的蓝字（answer_cover）、还在待处理文件里没落下的
        回写、这同一次回写里指着组号的那几条（同一次里不看先后：先算有落点的，再数剩几道）。按笔算，和平板 redAnswered 一样：
        那组现在还在的每一笔都被盖住（或 faded）才算答过。整组都擦掉了的不算还没答的（纸上没有这道题了）；投递里没记笔号的组
        算还没答（说不准，宁可多问）。
        带 fold 的：明说放着，照收、不算答哪道，剩几道都一样，回话里说一句（暂定，2026-12-16 独立审查后带队改）。
        别的：剩 0 道照收，不算答哪道。剩 1 道：照收，算答了这一道——回写条目上加 answersRed（组号），平板落下时据此把那一组的笔写进
        on（存进页面的只有 on，answersRed 不存），回话里说一句（暂定）。剩 2 道以上：这一条不收，回话列出那几道。不替 AI 猜答的是哪道。
        groups、gx：这次回写的组表（line_anchors 给的）。返回（留下的 [(第几条, 批注)], 告诉 AI 的话）。"""
        cands = {k for k, it in kept if it["type"] == "write" and not card_write(it)}
        sent = loc.get("gx") or {}
        asked = set(loc.get("reds") or ())
        if loc.get("scan"):
            # 几页一起交（2026-12-16 独立审查后带队改）：loc["reds"] 只有这次新写的（要交读法的），可消息里之前交过、还没人答的红笔
            # 照样标「红笔（问题）」。这里把这一页还在的、不是记号的红笔组都算上，下面再按现在纸上的蓝字去掉答过的。
            # 单独的红勾（lone_mark）、「同一句里跟着算答过」的组这里分不出来，也算上（宁可多退回一次，不悄悄结掉；暂定）
            live, marks = set(loc.get("live") or sent), set(loc.get("marks") or ())
            asked |= {g for g, x in sent.items() if isinstance(x, dict) and x.get("red") and g in live and g not in marks}
        if not cands or not asked:
            return kept, []
        page = json.loads(self.load_page(loc["nb"], loc["page"]))
        strokes = {s.get("id"): s for s in page.get("strokes") or [] if isinstance(s, dict)}
        have = set(strokes)
        loose = {k for k, it in kept if k in cands and ("box" in it or not ref_ids(it.get("anchor"), groups, gx, have))}
        if not loose:
            return kept, []
        cover = set(self.answer_cover(page))
        for e in self.pending_entries(loc["nb"], loc["key"]):
            if isinstance(e.get("items"), list) and isinstance(e.get("groups"), dict):
                egx = e.get("gx") if isinstance(e.get("gx"), dict) else {}
                for it in e["items"]:
                    if isinstance(it, dict):
                        cover |= tablet_on(it, e["groups"], egx, have)
        for _, it in kept:
            cover |= tablet_on(it, groups, gx, have)
        left = []
        for g in sorted(asked, key=group_order):
            ids = (sent.get(g) or {}).get("ids")
            live = [x for x in ids or () if x in strokes and not strokes[x].get("erasedAt")]
            if not ids or not all(strokes[x].get("faded") or x in cover for x in live):
                left.append(g)
        out, notes = [], []
        for k, it in kept:
            if k in loose and left:
                said = self._said_type(raw, k, it)
                if it.get("fold"):  # fold：明说放着、不算答哪道，剩几道都一样（2026-12-16 独立审查后带队改：原来只剩一道时也算答）
                    notes.append(prompt.text("REPLY_FOLD_KEPT", lang).format(k=k, type=said, ids=say("LIST_SEP", lang).join(left)))
                elif len(left) == 1:
                    it["answersRed"] = left[0]
                    notes.append(prompt.text("REPLY_ONE_RED", lang).format(k=k, type=said, g=left[0]))
                else:
                    notes.append(prompt.text("REPLY_WHICH_RED", lang).format(k=k, type=said, ids=say("LIST_SEP", lang).join(left)))
                    continue
            out.append((k, it))
        return out, notes

    OWED_TELLS = 3  # 采纳了、还没回报的修改，在之后的消息里最多提醒这么多次（每次交稿都提会一直挂在消息里；平板上那条也一直标着没改）

    def _owed_file(self):
        return self.data / "owed.json"

    def _owed_load(self):
        f = self._owed_file()
        try:
            rows = json.loads(f.read_text("utf-8")) if f.exists() else []
        except ValueError:
            rows = []
        return [r for r in rows if isinstance(r, dict) and r.get("ref") and r.get("sub")]

    def record_owed(self, sub_id, sid, nb, rows):
        """这次消息里我采纳了的修改（在文档上的 suggest，Claude 要去改原文件、改完用 result 回报的）：记下，之后没回报就提醒。
        rows：[{s, ref, key, page}]，s 是这次消息里的 s 编号，key 是那一页的键，page 是整本消息里的页码（单页投递是 None）。"""
        if not rows:
            return
        with self.file_lock:
            old = [r for r in self._owed_load() if r["ref"] not in {x["ref"] for x in rows}]
            new = [{"sub": sub_id, "sid": sid or "", "nb": nb, "key": r["key"], "page": r.get("page"), "s": r["s"], "ref": r["ref"],
                    "told": 0, "t": int(time.time())} for r in rows]
            self._owed_file().write_text(json.dumps((old + new)[-200:], ensure_ascii=False), "utf-8")

    def settle_owed(self, refs):
        """Claude 用 result 回报了（改成了或没改成都算）：这几条不再提醒。"""
        refs = set(refs)
        if not refs:
            return
        with self.file_lock:
            rows = self._owed_load()
            keep = [r for r in rows if r["ref"] not in refs]
            if len(keep) != len(rows):
                self._owed_file().write_text(json.dumps(keep, ensure_ascii=False), "utf-8")

    def _owed_still(self, r):
        """这条还该提醒吗：那一页、那条建议还在，还是「采纳」、没擦掉、没清除，平板上也还没记着结果。"""
        try:
            nb = self.current_nb(r["nb"])
            f = self._key_file(nb, r["key"])
            page = json.loads(f.read_text("utf-8")) if f.exists() else None
        except (OSError, ValueError, KeyError):
            return False
        a = next((a for a in (page or {}).get("ai") or [] if isinstance(a, dict) and a.get("id") == r["ref"]), None)
        return bool(a) and a.get("verdict") == "yes" and not a.get("result") and not a.get("dismissed") and not a.get("erasedAt")

    def owed_for(self, sid, skip=(), pending_writes=None, delta=None):
        """要写进这次消息的「还没回报的修改」：发给这个对话的、还该提醒的（skip：这次消息里刚带上的，不算），按那次投递分组：
        [{sub, page, ids}]。每列出一次记一次，满 OWED_TELLS 次就不再提；那条建议没了、改了决定的也不再提。
        delta（一个空 dict）：给了就不写文件、也不记整份内容，只把这次要改的行记进去——delta["bump"] 要加一的、delta["drop"]
        要删的（那条建议没了、改了决定的，别的对话满了的），都按 (sub, ref) 认行，写时由 apply_owed 在锁里重读再改
        （交页在开头算、隔着整个交页才写，整份写回会把这几秒里别的线程改的盖掉；第三批块 2）。加一后满 OWED_TELLS 的不进 drop，
        apply_owed 加完一自己看满没满（别的交稿同时也给这一行加了一时，照两次先后各读各写那样在第二次满了删掉）。
        delta 只在算完整张表以后一次记进去：算到一半出错，和原来一样什么都不改；交回前排序时出错，delta 已经记好了（原来那时已经写回了）。"""
        skip = set(skip)
        with self.file_lock:
            rows = self._owed_load()
            keep, out = [], {}
            bump, drop = [], []
            for r in rows:
                if r["ref"] in skip:
                    keep.append(r)
                    continue
                if not self._owed_still(r):
                    drop.append((r["sub"], r["ref"]))
                    continue
                if r.get("sid", "") == (sid or ""):
                    out.setdefault((r["sub"], r.get("page")), []).append(r["s"])
                    r["told"] = int(r.get("told") or 0) + 1
                    bump.append((r["sub"], r["ref"]))
                if r["told"] < self.OWED_TELLS:
                    keep.append(r)
                elif (r["sub"], r["ref"]) not in bump:
                    drop.append((r["sub"], r["ref"]))
            if delta is not None:
                delta["bump"], delta["drop"] = bump, drop
            elif keep != rows or out:
                path, content = self._owed_file(), json.dumps(keep, ensure_ascii=False)
                if pending_writes is None:
                    write_whole(path, content)
                else:  # 改发的消息写成功，才算把这次提醒交给了新对话
                    pending_writes.append((path, content))
        num = lambda s: int(s[1:]) if str(s)[1:].isdigit() else 0  # noqa: E731
        return [{"sub": sub, "page": page, "ids": sorted(ids, key=num)} for (sub, page), ids in out.items()]

    def apply_owed(self, delta):
        """把 owed_for(..., delta=…) 算出的改动写进 owed.json：拿着 file_lock 重读，按 (sub, ref) 删掉 drop 里的、给 bump 里的加一
        （加完满 OWED_TELLS 的也删掉），有改动才写。算和写之间别的线程改的（settle_owed 回报掉的、record_owed 新记的、
        别的交稿给同一行加的一）都留着。没人插进来时写出的和原来 owed_for 一次读写完的一字节不差（同一个 json.dumps、write_whole）。
        delta 是 None 或空的（快照、没算到）什么都不做。"""
        if not delta:
            return
        bump, drop = set(delta.get("bump") or ()), set(delta.get("drop") or ())
        if not (bump or drop):
            return
        with self.file_lock:
            rows = self._owed_load()
            keep, changed = [], False
            for r in rows:
                key = (r["sub"], r["ref"])
                if key in drop:
                    changed = True
                    continue
                if key in bump:
                    r["told"] = int(r.get("told") or 0) + 1
                    changed = True
                    if r["told"] >= self.OWED_TELLS:
                        continue
                keep.append(r)
            if changed:
                write_whole(self._owed_file(), json.dumps(keep, ensure_ascii=False))

    @staticmethod
    def owed_rows(verdicts, key, page=None):
        """一次消息里带的决定里，要 Claude 改原文件、改完回报的：采纳了的、在文档上的修改建议（概念图上的、在我写的字上的不算）。"""
        return [{"s": v["id"], "ref": v["ref"], "key": key, "page": page} for v in verdicts or []
                if isinstance(v, dict) and v.get("id") and v.get("ref") and v.get("verdict") == "yes"
                and v.get("kind", "suggest") == "suggest" and v.get("on") == "doc"]

    # -- 确认卡片：Claude 拿不准的字迹截一小块图，问用户

    def confirm_paper(self, nb, i, page):
        """确认卡片截图能截的范围（这张纸，页面坐标 [x0, y0, x1, y1]）和 page_base 的 (base_h, bg)。
        bridge_confirm 拿它判 AI 给的 box 出没出纸，confirm_snippet 拿它截图：两处用同一个范围。"""
        base_h, bg = self.page_base(nb, i, page)
        h = max(base_h, page.get("h") or 0)
        px0, py0, px1, py1 = pages.paper_rect(page, base_h, blank=self.blank_nb(nb))  # 空白本子：整页是纸，没有右边那一栏
        return [px0, py0, px1, max(h, py1)], base_h, bg

    def confirm_snippet(self, cid, k, nb, i, bbox, page=None):
        """截 bbox 那一块（四周留点边）存成 confirms/{cid}-{k}.png，返回路径；那一块整个不在纸上时不截，返回 None。"""
        if page is None:
            page = json.loads(self.load_page(nb, i))
        paper, base_h, bg = self.confirm_paper(nb, i, page)
        blank = self.blank_nb(nb)
        cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
        hw, hh = max(160, (bbox[2] - bbox[0]) / 2 + 60), max(60, (bbox[3] - bbox[1]) / 2 + 40)
        clip = [max(paper[0], cx - hw), max(paper[1], cy - hh), min(paper[2], cx + hw), min(paper[3], cy + hh)]
        if clip[2] - clip[0] < 1 or clip[3] - clip[1] < 1:  # 以前照截，PyMuPDF 抛「Invalid bandwriter header dimensions」
            return None
        scale = min(2.0, 900 / max(1, clip[2] - clip[0]), 500 / max(1, clip[3] - clip[1]))
        out = self.data / "confirms" / f"{cid}-{k}.png"
        pages.render_page(page, str(out), base_h, bg, (), scale, clip, mark=bbox, blank=blank)
        return out

    # -- 问话卡片（2026-11-14，阶段 C）：能写在纸上的都写在纸上；只有要用户回答才能继续的问题、纸上放不下的结果，
    #    才发一张卡片到平板顶上。用户点选或用笔在卡片里的一小块纸上手写回答（笔迹当图片交回，不转文字）。
    #    Claude 用 ink_ask 发（bridge_ask），服务自己的代码（比如改文件前问覆盖还是另存）直接调 post_card / wait_card。

    def post_card(self, sid, kind="question", question="", options=(), write=True, text="", label=None,
                  on_answer=None, origin="claude", extra=None):
        """发一张问话卡片到平板，返回这张卡片（dict，id 是它的编号）；平板不在线返回 None——不排队到以后，调用的一方改在对话里问。

        kind：question 问题（点选 options 里的一个，或 write 为真时用笔手写）；result 纸上放不下的结果（text，只有「知道了」）。
        sid：发卡片的对话（问题没在等着的时候答了，答案作为一条新消息送进这个对话；服务自己发、不想送进对话的给空）。
        on_answer(card, answer)：用户答了（结果卡片是点了「知道了」）时，在服务处理那次请求的线程里调用；
        answer 是 {"choice": 选项原文}、{"image": 手写回答的 PNG 路径}、{"seen": True} 或 {"ignored": True}（用户点了「忽略」，
        不算回答；回调照样调一次，靠这个区分）。回调只在内存里：服务重启后没有了，
        那时卡片还在，问题卡片的回答作为一条新消息送进 sid 那个对话。
        origin：claude（Claude 用 ink_ask 发的，平板上照原文显示）或 server（服务自己问的，英文界面跟着翻译）。
        extra：另外记在卡片上的（比如改文件那张卡片的 {"edit": {path, name}}），和卡片一起存进文件、服务重启后还在；
        晚到的回答写成新消息时 prompt.build_ask_answer 据此写得具体。"""
        b = self.bridge
        if kind not in ("question", "result"):
            raise ValueError("kind 只能是 question 或 result")
        question, text = str(question or "").strip()[:300], str(text or "").strip()[:6000]
        opts = []
        for o in options or ():
            o = " ".join(str(o).split())[:40]
            if o and o not in opts:
                opts.append(o)
        if kind == "question":
            if not question:
                raise ValueError("问题卡片要有 question（问用户的一句话）")
            if len(opts) > 4:
                raise ValueError("options 最多 4 个")
            if not opts and not write:
                raise ValueError("没有选项、又不让手写：用户没法回答")
        elif not text:
            raise ValueError("结果卡片要有 result（纸上放不下的那段结果）")
        if not b.tablet_online():
            return None
        if label is None:
            label = (b.sessions.get(sid) or {}).get("label", "")
        cid = uuid.uuid4().hex[:10]
        card = {"id": cid, "kind": kind, "sid": sid or "", "label": label or "", "origin": origin, "t": time.time(),
                "question": question if kind == "question" else "", "options": opts if kind == "question" else [],
                "write": bool(write) if kind == "question" else False, "text": text if kind == "result" else "",
                "answer": None, "late": False, "done": threading.Event(), "on_answer": on_answer}
        for k, v in (extra or {}).items():
            if k not in card:  # 不盖掉卡片自己的字段
                card[k] = v
        self.mark_changed()  # 登记了：之后出的错，卡片可能已经到了平板（经 /bridge/* 的回话带 unsure）
        with b.cond:
            now = time.time()
            for old in [k for k, v in b.asks.items() if v["answer"] is not None and now - v.get("at", now) > ASK_KEEP_S]:
                b.asks.pop(old, None)
            b.asks[cid] = card
        b.emit("ask", id=cid)
        b.persist()
        return card

    def wait_card(self, cid, timeout, last=False, recover=False):
        """等这张问话卡片的回答，最多 timeout 秒：答了返回 answer（见 post_card），没答返回 None。
        last：这次再等不到就不等了，之后的回答作为一条新消息送进发卡片的对话。
        recover：上一次等的请求断了、补来的一次：记了「不等了」以后才答的已经作为新消息送出去，也返回 None，不再给一遍。"""
        b = self.bridge
        c = b.asks.get(cid)
        if not c:
            raise KeyError("没有这张问话卡片（编号不对，或者已经过期）。不用再等它的回答；还要问的话重新发一张。")
        c["done"].wait(timeout=max(0.0, float(timeout)))
        with b.cond:  # 和 answer_card 里记回答用同一把锁：不会落在「等的人刚走、还没记下不等了」的空当里
            if c["answer"] is not None:
                return None if recover and c["late"] else c["answer"]
            if last and not c["late"]:
                c["late"] = True
                late = True
            else:
                late = False
        if late:
            b.persist()
        return None

    def answer_card(self, cid, choice=None, image_b64=None, ignore=False):
        """平板上答了这张问话卡片：choice 是点的选项原文；image_b64 是手写那块纸的 PNG（base64）；结果卡片两样都不用给（点了「知道了」）。
        ignore：用户点了「忽略」或「全部忽略」（2026-11-14 用户在 iPad 上试过后定）：问题卡片记成 {"ignored": True}——不算回答，
        还在等的工具据此告诉 Claude 用户忽略了；已经不等了的不往对话里送消息，只把卡片清掉。结果卡片按点了「知道了」算。
        记下回答、叫醒等着的一方；问题卡片已经没人等（late）就作为一条新消息送进发它的对话；有回调就调用（忽略了也调一次）。返回 answer。"""
        b = self.bridge
        c = b.asks.get(cid)
        if not c or c["answer"] is not None:
            raise KeyError("这张卡片已经回答过或过期了")
        sub = None
        if c["kind"] == "result":
            answer = {"seen": True}
        elif ignore:
            answer = {"ignored": True}
        elif choice is not None:
            if str(choice) not in c["options"]:
                raise ValueError("卡片上没有这个选项")
            answer = {"choice": str(choice)}
        elif image_b64:
            if not c["write"]:
                raise ValueError("这张卡片不收手写回答")
            raw = base64.b64decode(image_b64)
            if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("手写回答的图不是 PNG")
            if len(raw) > ASK_IMG_MAX:
                raise ValueError("手写回答的图太大")
            # 放在投递的文件夹下面：插件读这里的图不用每次问（见 inkpad 的 tool.check）
            sub, d = self.new_sub_dir()
            (d / "answer.png").write_bytes(raw)
            answer = {"image": str(d / "answer.png")}
        else:
            raise ValueError("回答不能为空：请点一个选项，或手写后再发")
        with b.cond:
            if c["answer"] is not None:
                raise KeyError("这张卡片已经回答过或过期了")
            c["answer"], c["at"] = answer, time.time()
            c["tabletLang"] = getattr(self._req, "tablet", None)  # 答它的那台平板的语言（只在内存里：答过的卡片不存进文件）
            late = c["late"]
        c["done"].set()
        b.emit("asked", id=cid)
        b.persist()
        if late and c["kind"] == "question" and c["sid"] and not answer.get("ignored"):  # 那边已经不等了：作为一条新消息送进对话（忽略了的不送）
            if not sub:
                sub, d = self.new_sub_dir()
            else:
                d = self.data / "submissions" / sub
            (d / "message.txt").write_text(prompt.build_ask_answer(c, answer, late=True, lang=self.ai_lang(c["sid"])), "utf-8")
            b.enqueue(c["sid"], sub)
        cb = c.get("on_answer")
        if cb:
            try:
                cb(c, answer)
            except Exception:  # noqa: BLE001 - 回调出错不影响记下的回答
                traceback.print_exc()
        return answer

    # -- 改电脑上的文件（2026-11-14，阶段 C；《产品定义》第 4 节）。Claude 每次动手前调 ink_edit（bridge_edit）：没带 mode 就在平板顶上
    #    问覆盖还是另存；覆盖前把原文件留底，另存时在原文件旁边新建一份。改完 Claude 用 ink_import 让平板上那本原地换新版，
    #    用 result 回报每条建议。平板上能撤回（undo_book），「存回 PDF」同样留底、能撤回。
    #    留底文件夹由 keep.py 管（<数据文件夹>/keep）；每一次修改另记在 data/edits.json：
    #      {eid, rec（留底记录的编号）, chain（这条记录记在哪个文件名下：覆盖、存回是原文件，另存是新文件）, mode（overwrite / saveas /
    #       savepdf）, path（原文件）, saved_as（另存出来的新文件）, sid（哪个对话改的，撤回后告诉它）, t（毫秒）,
    #       post（改完导入平板时文件内容的 SHA-256，撤回时据此看那之后又改过没有）, book, undone（撤回过了）}
    #    Claude 用 result 回报的那几条记着 eid：撤回那一次，纸上「已改」写成「已撤回」。
    #    只动：Claude 要改的那个文件（撤回时写回）、另存时新建的那个文件、草稿纸自己的数据文件夹。草稿纸从不删用户电脑上的文件。

    def _edits_file(self):
        return self.data / "edits.json"

    def edits(self):
        f = self._edits_file()
        try:
            v = json.loads(f.read_text("utf-8")) if f.exists() else []
        except (OSError, ValueError):
            return []
        return [e for e in v if isinstance(e, dict) and e.get("eid")] if isinstance(v, list) else []

    def _save_edits(self, items):
        f = self._edits_file()
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(items[-EDITS_KEEP:], ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, f)

    def record_edit(self, rec, chain, mode, path, saved_as=None, sid=""):
        """记下一次修改（备份记录 rec 记在 chain 名下）。同一条备份记录已经记过（Claude 没改文件就又调了一次 ink_edit，
        没有重复备份）：返回原来那条，还没导入过的话时刻和对话换成这一次的。"""
        ck = path_key(chain)
        with self.file_lock:
            items = self.edits()
            for e in items:
                if e.get("rec") == rec["id"] and path_key(e.get("chain")) == ck:
                    if not e.get("post") and not e.get("undone") and mode == e.get("mode"):
                        e.update(t=int(time.time() * 1000), sid=sid or e.get("sid") or "")
                        self._save_edits(items)
                    return e
            e = {"eid": uuid.uuid4().hex[:10], "rec": rec["id"], "chain": str(chain), "mode": mode, "path": str(path),
                 "saved_as": str(saved_as) if saved_as else None, "sid": sid or "", "t": int(time.time() * 1000),
                 "post": None, "book": None, "undone": False}
            items.append(e)
            self._save_edits(items)
            return e

    def change_edit(self, eid, **fields):
        with self.file_lock:
            items = self.edits()
            hit = next((e for e in items if e["eid"] == eid), None)
            if hit:
                hit.update(fields)
                self._save_edits(items)
            return hit

    def edit_for(self, chain, rec_id):
        """备份记录 rec_id（记在 chain 名下）是哪一次修改，没记过返回 None。"""
        ck = path_key(chain)
        return next((e for e in reversed(self.edits()) if e.get("rec") == rec_id and path_key(e.get("chain")) == ck), None)

    def undone_ids(self):
        return [e["eid"] for e in self.edits() if e.get("undone")]

    def edit_target(self, path):
        """Claude 要改的文件：完整路径、得是个文件、不能是草稿纸自己的数据（导入后转成的 PDF、备份……）。返回解开后的绝对路径。"""
        raw = str(path or "").strip()
        if not raw:
            raise ValueError("缺少 path（要改的那个文件的完整路径）")
        p = Path(raw)
        if not p.is_absolute():
            raise ValueError(f"path 要写完整路径：{raw}")
        if not p.exists():
            raise ValueError(f"找不到要改的文件：{p}")
        if not p.is_file():
            raise ValueError(f"{p} 不是文件")
        real = p.resolve()
        for d in (self.data.resolve(), self.books.resolve()):
            if real == d or d in real.parents:
                raise ValueError(f"{real} 是草稿纸自己的数据，不能改；要改的是导入它的那个原文件")
        return real

    @staticmethod
    def _fresh_copy(src):
        """另存：在原文件旁边按起名规则（keep.next_name）新建一份，逐字节复制。只用独占方式新建：名字刚好被别的程序占了
        就再往后顺延，绝不覆盖已有的文件。复制到一半出错时，只删这一次自己新建、没写完的那一份。"""
        for _ in range(50):
            new = Path(next_name(src))
            try:
                fo = open(new, "xb")
            except FileExistsError:
                continue
            except OSError as e:  # 系统的原话只进日志，给 AI 的话不带（2026-12-15）
                print(f"[改文件] 另存的新文件建不起来 {new}：{e}", flush=True)
                raise ValueError(f"另存的新文件建不起来（{new}），原因记在草稿纸服务的日志里。原文件没动；先别改这个文件，告诉用户。") from None
            try:
                with fo, open(src, "rb") as fi:
                    shutil.copyfileobj(fi, fo, 1 << 20)
            except OSError as e:
                print(f"[改文件] 另存时复制原文件出错 {src} → {new}：{e}", flush=True)
                try:
                    new.unlink()
                except OSError:
                    pass
                raise ValueError("另存没做成（复制原文件时出错，原因记在草稿纸服务的日志里）：原文件没动。先别改这个文件，告诉用户。") from None
            return new
        raise ValueError(f"给 {Path(src).name} 另存时找不到空着的新名字")

    def begin_edit(self, sid, path, mode):
        """ink_edit 带着 mode 来（或用户在卡片上选好了）：覆盖前备份，或另存一份新文件；文件内容由 Claude 自己改。
        返回 {done, mode, target（该改的文件）, original, book（平板上对应的本子名，没导入过是 None）, eid, text（给 Claude 的话）}。
        备份没做成抛 ValueError（说清楚别动原文件）。这个文件没导入过草稿纸：不拦，照样备份。"""
        if mode not in ("overwrite", "saveas"):
            raise ValueError("mode 只能是 overwrite（覆盖原文件）或 saveas（另存一份）")
        real = self.edit_target(path)
        name = self.book_of_source(real, shared_first=True)
        # 对应的那本只在本地：改电脑上的文件照常（不往本子里放东西），但不说那本叫什么，告诉 Claude 改完别导入（导入会被拦下）
        local = bool(name) and self.is_local("book:" + name)
        title = Path(name).stem if name and not local else None
        with self.edit_lock:
            if mode == "overwrite":
                try:
                    rec = self.keeper.keep(real, NOTE_OVERWRITE)
                except KeepError as e:  # 原话只进日志（2026-12-15）
                    print(f"[改文件] 覆盖前备份没做成 {real}：{e}", flush=True)
                    raise ValueError("覆盖前无法备份原文件（原因记在草稿纸服务的日志里）：原文件不要动，先告诉用户。") from None
                self.mark_changed()  # 备份留下了：之后再出错，说不准做到了哪一步
                target, saved_as = real, None
            else:
                target = saved_as = self._fresh_copy(real)
                self.mark_changed()  # 新文件建好了
                try:
                    rec = self.keeper.keep(real, NOTE_SAVEAS, saved_as=target)
                except KeepError as e:
                    print(f"[改文件] 另存的备份记录没写成 {real} → {target}：{e}", flush=True)
                    raise ValueError(f"另存的新文件 {target} 已经建好（和原文件一模一样），但备份记录没写成（原因记在草稿纸服务的日志里），"
                                     "平板上撤不回这次另存：这次先别改任何文件，告诉用户。") from None
            e = self.record_edit(rec, target, mode, real, saved_as, sid)
        self.withdraw_edit_cards(real)
        print(f"[改文件] {'覆盖' if mode == 'overwrite' else '另存'}：{real.name}" + (f" → {target.name}" if saved_as else ""))
        return {"done": True, "mode": mode, "target": str(target), "original": str(real), "book": title, "eid": e["eid"],
                "text": prompt.edit_go(mode, str(real), str(target), title, local=local, lang=self.ai_lang(sid))}

    def ask_edit(self, sid, path):
        """ink_edit 没带 mode：在平板顶上弹问话卡片「覆盖还是另存」（只能点选，不能手写）。返回 {ask: 卡片编号, name}；
        平板不在线返回 {offline, text}：Claude 改在对话里问。"""
        real = self.edit_target(path)
        card = None
        if self.bridge.tablet_online():
            card = self.post_card(sid, question=f"改《{real.name}》：覆盖原文件，还是另存一份？", options=list(EDIT_CHOICES),
                                  write=False, origin="server", extra={"edit": {"path": str(real), "name": real.name}})
        if card is None:
            return {"offline": True, "text": prompt.edit_offline(real.name, lang=self.ai_lang(sid))}
        print(f"[改文件] 问覆盖还是另存：{real.name}")
        return {"ask": card["id"], "name": real.name}

    def edit_wait(self, cid, wait, last=False):
        """等「覆盖还是另存」卡片的回答（最多 wait 秒）：答了就照选的办（begin_edit），返回它的结果（另带 chose）；
        没答返回 {pending, text}；last：这次再等不到就不等了，之后的回答作为一条新消息送进对话（让 Claude 带上 mode 再调一次）。
        同一张卡片只办一次：插件重试时返回第一次办的结果。"""
        c = self.bridge.asks.get(cid)
        if not c or not c.get("edit"):
            raise KeyError("没有这张问覆盖还是另存的卡片（编号不对，或者已经过期）。这个文件先别动；要改的话重新调一次 ink_edit。")
        if c.get("edit_result"):
            return c["edit_result"]
        ans = self.wait_card(cid, wait, last=last)
        lang = self.ai_lang(c.get("sid"), tablet=c.get("tabletLang"))
        if ans is None:
            return {"pending": True, "tabletOnline": self.bridge.tablet_online(), "text": prompt.text("EDIT_PENDING", lang)}
        if ans.get("withdrawn"):
            return {"withdrawn": True, "text": prompt.text("EDIT_WITHDRAWN", lang)}
        if ans.get("ignored"):  # 用户点了「忽略」：这次不改这个文件（不留底、不建新文件）
            return {"ignored": True, "text": prompt.text("EDIT_IGNORED", lang)}
        with self.edit_lock:
            if c.get("edit_result"):
                return c["edit_result"]
            with self.tablet_said(c.get("tabletLang")):  # 改文件那几句按答卡片的那台平板的语言（第 3 级）
                res = self.begin_edit(c["sid"], c["edit"]["path"], EDIT_CHOICES.get(ans.get("choice")))
            res["chose"] = ans.get("choice")
            c["edit_result"] = res
        return res

    def withdraw_edit_cards(self, real):
        """这个文件已经按 mode 办了：平板上还没答的「覆盖还是另存」卡片撤下（免得晚到的回答又让 Claude 办第二次）。"""
        b, want = self.bridge, path_key(real)
        with b.cond:
            hits = [c for c in b.asks.values() if c["answer"] is None and path_key((c.get("edit") or {}).get("path")) == want]
            for c in hits:
                c["answer"], c["at"] = {"withdrawn": True}, time.time()
        for c in hits:
            c["done"].set()
            b.emit("asked", id=c["id"])
        if hits:
            b.persist()

    def saveas_book(self, path, shared_first=False):
        """另存出来、还没导入过的新文件：原文件导入成的那本（Claude 改完导入新文件时，那本跟着换成它）。没有返回 None。
        shared_first 见 book_of_source。"""
        try:
            hist = self.keeper.history(path)
        except (KeepError, OSError):
            return None
        rec = next((r for r in hist if r["kind"] == "saveas"), None)
        name = self.book_of_source(rec["path"], shared_first) if rec else None
        return "book:" + name if name else None

    def pending_edit(self, path):
        """这个文件上还没导入平板的那一次修改（ink_edit 记下的）：Claude 改完导入时，换新版记着它。没有返回 None。"""
        want = path_key(path)
        hit = [e for e in self.edits() if e.get("mode") in ("overwrite", "saveas") and not e.get("post")
               and not e.get("undone") and path_key(e.get("chain")) == want]
        return hit[-1]["eid"] if hit else None

    def import_remind(self, nb, path, sid=None):
        """Claude 原地更新一本时：原文件自上次导入之后变了，备份里却没有那之后的记录（多半是没先调 ink_edit 就改了）→
        返回提醒的一句话（不拦）；不是这种情况返回 None。sid：调 ink_import 的对话（提醒按它的语言，见 ai_lang）。"""
        name = nb[5:] if str(nb).startswith("book:") else ""
        info = self.sources().get(name)
        if not info or path_key(info.get("src")) != path_key(path) or not self.source_changed(name):
            return None
        since = info.get("t") or datetime.fromtimestamp(info.get("mtime") or 0).isoformat(timespec="seconds")
        try:
            if any((r.get("t") or "") >= since for r in self.keeper.history(path)):
                return None
        except (KeepError, OSError):
            pass
        return prompt.text("IMPORT_REMIND", self.ai_lang(sid))

    def edit_of_round(self, nb, sub_id):
        """这一轮（投递 sub_id 之后）对这本的原文件做的那一次修改：Claude 用 result 回报的几条记着它，撤回时好对上。没有返回 None。"""
        if not str(nb).startswith("book:"):
            return None
        info = self.sources().get(nb[5:])
        if not info:
            return None
        want = path_key(info["src"])
        try:
            t0 = datetime.strptime(str(sub_id)[:15], "%Y%m%d-%H%M%S").timestamp() * 1000
        except ValueError:
            t0 = 0
        hit = [e for e in self.edits() if e.get("mode") in ("overwrite", "saveas") and not e.get("undone") and e.get("t", 0) >= t0
               and want in (path_key(e.get("chain")), path_key(e.get("path")))]
        return hit[-1]["eid"] if hit else None

    def _book_src(self, nb):
        if not str(nb).startswith("book:"):
            raise ValueError("只有从电脑上的文件导入的本子能撤回修改")
        name = nb[5:]
        self.book_path(name)
        info = self.sources().get(name)
        if not info or not info.get("src"):
            raise ValueError("这本不是从电脑上的文件导入的，没有可撤回的修改")
        return name, info["src"]

    def undo_brief(self, src):
        """这个原文件能撤回的上一次修改（平板上出不出「撤回」用）：{id, kind, mode, left, t, file, back, edit}；没有返回 None。"""
        try:
            hist = self.keeper.history(src)
        except (KeepError, OSError):
            return None
        if not hist:
            return None
        rec = hist[0]
        e = self.edit_for(src, rec["id"])
        mode = e["mode"] if e else ("saveas" if rec["kind"] == "saveas" else "savepdf" if rec["note"] == NOTE_SAVEPDF else "overwrite")
        return {"id": rec["id"], "kind": rec["kind"], "mode": mode, "left": len(hist), "t": rec["t"], "file": Path(src).name,
                "back": Path(rec["path"]).name if rec["kind"] == "saveas" else None, "edit": e["eid"] if e else None}

    def changed_since_edit(self, name, src, eid):
        """那次修改之后这个文件又改过没有（比如用户自己在电脑上打开改了）：比对改完导入时记下的内容；没记下的按「导入之后改过没有」算。"""
        e = next((x for x in self.edits() if x["eid"] == eid), None) if eid else None
        if e and e.get("post"):
            try:
                return file_sha(src) != e["post"]
            except OSError:
                return False
        return self.source_changed(name)

    def undo_info(self, nb):
        """平板上点「撤回」时先问：{can, id, kind, mode, file, back, left, t, changed}。changed：文件在那次修改之后又改过
        （撤回会连后来的改动一起回退，确认时要说明，撤回前另存一份备份）；另存那种撤回不写文件，不算。"""
        name, src = self._book_src(nb)
        u = self.undo_brief(src)
        if not u:
            return {"can": False, "file": Path(src).name}
        u["can"] = True
        u["changed"] = u["kind"] == "copy" and self.changed_since_edit(name, src, u["edit"])
        return u

    def undo_book(self, nb, rid=None, expect_changed=None):
        """平板上确认了撤回：撤回这本原文件的上一次修改（keeper.undo）。rid、expect_changed 是确认时看到的那一次、那一句：
        对不上（别处刚撤回过、文件刚又改过）抛 Conflict，不撤回，让平板重新问。
        restored：文件写回了上一版 → 这本重新转换、原地换回去（存回 PDF 那种不用转换）；switched：撤回的是另存 →
        这本换回原文件，另存出来的新文件留在电脑上；别的（nothing、skipped、failed）文件没动，message 说明。
        返回 {ok, action, message, warning, id（这本现在的 id）, mode, file, back, left, aside, summary?}。"""
        with self.edit_lock:
            name, src = self._book_src(nb)
            info = self.undo_info(nb)
            if not info["can"]:
                return {"ok": False, "action": "nothing", "message": "没有可撤回的修改了。", "warning": None, "id": nb,
                        "file": info["file"], "left": 0}
            if rid and rid != info["id"]:
                raise Conflict("撤回记录已变化（可能已在其他设备撤回），未执行操作，请重试")
            if expect_changed is not None and bool(expect_changed) != info["changed"]:
                raise Conflict("这个文件在你确认之后又改过了：没撤回。再点一次撤回，确认时会说明。")
            aside = None
            if info["changed"]:  # 那之后又改过：现在这份另留一份（不占 5 版的名额，要用时让 Claude 找回）
                try:
                    aside = self.keeper.aside(src, NOTE_ASIDE)
                except KeepError as e:
                    raise ValueError(f"无法备份当前版本（{e}），已取消撤回，文件未改动") from None
            r = self.keeper.undo(src)
            out = {"ok": bool(r["ok"]), "action": r["action"], "message": r["message"], "id": nb, "mode": info["mode"],
                   "file": info["file"], "back": info.get("back"), "left": r["left"], "aside": aside["copy"] if aside else None,
                   "path": r["path"], "saved_as": r.get("saved_as"), "t": info.get("t")}
            warns = [r["warning"]] if r.get("warning") else []
            if r["action"] == "restored":
                if info["mode"] == "savepdf":  # 存回之前的那份：书页本来就不含自己写进去的批注，不用重新转换，只记下文件现在的样子
                    self.set_source(name, src)
                else:
                    try:
                        out["summary"] = self.update_document(nb, src, undo=True)
                    except Exception as e:  # noqa: BLE001 - 电脑上的文件已经回去了，后面的记账、通知照做
                        print(f"[撤回] 平板上的这本没更新成：{type(e).__name__}：{e}", flush=True)
                        try:
                            self._undo_retry[name] = file_sha(src)  # 接着点「更新这本」时照撤回办（update_document）
                        except OSError:
                            pass
                        warns.append(f"电脑上的文件已经撤回了，但平板上的这本无法更新（{e}）：点右上角的「更新这本」再试")
            elif r["action"] == "switched":
                orig = Path(r["path"])
                if orig.is_file():
                    try:
                        out["summary"] = self.update_document(nb, orig, undo=True)
                    except Exception as e:  # noqa: BLE001 - 同上
                        print(f"[撤回] 平板上的这本没换回去：{type(e).__name__}：{e}", flush=True)
                        warns.append(f"平板上这本没换回原文件（{e}）")
                else:
                    warns.append(f"原文件 {orig} 不在了，平板上这本没换回去")
            if out.get("summary"):
                out["id"] = out["summary"]["id"]
            out["warning"] = "；".join(warns) or None
            if r["ok"] and info.get("edit"):
                self.change_edit(info["edit"], undone=True)
        if r["ok"]:
            out["told"] = self.tell_undo(info.get("edit"), out)
        self.bridge.emit("undone", nb=out["id"], old=nb)
        print(f"[撤回] {info['file']}：{out['action']}" + (f"（{out['warning']}）" if out["warning"] else ""))
        return out

    def tell_undo(self, eid, out):
        """撤回是用户在平板上做的：给改它的那个对话（存回 PDF 的是这本发往的对话）送一条简短的消息；那个对话不在了就不送。
        返回投递编号，没送返回 None。"""
        e = next((x for x in self.edits() if x["eid"] == eid), None) if eid else None
        own = (e or {}).get("sid")
        sid = own if own else (self.nb_target(out["id"]) or {}).get("sid")
        if not sid or sid not in {s["sid"] for s in self.bridge.alive()}:
            return None
        sub, d = self.new_sub_dir()
        lang = self.ai_lang(sid)
        (d / "message.txt").write_text(prompt.build_undo_message(dict(out, warning=undo_warning(out.get("warning"), lang)), lang=lang),
                                       "utf-8")
        self.bridge.enqueue(sid, sub)
        return sub

    # -- 对话里新生成的文件：插件报上来，平板上由用户决定要不要加进草稿纸

    def _offers_file(self):
        return self.data / "offers.json"

    def offers(self):
        f = self._offers_file()
        return json.loads(f.read_text("utf-8")) if f.exists() else []

    def save_offers(self, items):
        self._offers_file().write_text(json.dumps(items[-60:], ensure_ascii=False, indent=1), "utf-8")

    def add_offers(self, sid, label, files):
        added = []
        with self.file_lock:
            items = self.offers()
            known = {(o["path"].lower(), o.get("mtime")) for o in items}
            pending = {o["path"].lower(): o for o in items if o["state"] == "new"}
            for f in files:
                p = Path(str(f.get("path") or ""))
                if not p.is_file() or p.suffix.lower() not in IMPORT_EXT or is_temp_file(p.name):
                    continue
                if self.data in p.resolve().parents or self.books in p.resolve().parents:
                    continue  # 草稿纸自己的数据（投递截图、导入的书）不算
                self.adopt_source(p)
                mtime = int(f.get("mtimeMs") or p.stat().st_mtime * 1000)
                if (str(p).lower(), mtime) in known:
                    continue
                st = p.stat()
                old = pending.get(str(p).lower())
                if old:  # 还没处理的提示又生成了一次：更新那一条，不重复列
                    old.update(mtime=mtime, size=st.st_size, sid=sid, label=label, t=int(time.time() * 1000))
                    added.append(old)
                    continue
                o = {"id": uuid.uuid4().hex[:8], "path": str(p), "name": p.name, "ext": p.suffix.lower(),
                     "size": st.st_size, "mtime": mtime, "sid": sid, "label": label,
                     "t": int(time.time() * 1000), "state": "new"}
                items.append(o)
                pending[str(p).lower()] = o
                added.append(o)
            self.save_offers(items)
        return [self.offer_view(o) for o in added]

    def offer_view(self, o):
        """给平板看的提示：现在判断它是不是某本的原文件（可原地更新），或像某本的新版本（可替换）。"""
        o = {k: v for k, v in o.items() if k not in ("update", "replace")}
        same = self.book_of_source(o["path"])
        if same:
            o["update"] = Path(same).stem
        else:
            similar = self.similar_book(o["path"])
            if similar:
                o["replace"] = Path(similar).stem
        return o

    def pending_offers(self):
        latest = {}
        for o in self.offers():
            if o["state"] != "new" or is_temp_file(o["name"]) or not Path(o["path"]).is_file():
                continue
            same = self.book_of_source(o["path"])
            if same and not self.source_changed(same):
                continue  # 已经在草稿纸里、也没改过：不用提示
            latest[o["path"].lower()] = o  # 旧数据里同一文件可能有几条：只留最后一条
        views = [self.offer_view(o) for o in latest.values()]
        # 同一本的几个新版本（v49、v50……）只列最新的一个，其余记在 older 里
        best = {}
        for v in views:
            target = v.get("update") or v.get("replace")
            if target and (target not in best or v["mtime"] > best[target]["mtime"]):
                best[target] = v
        out = []
        for v in views:
            target = v.get("update") or v.get("replace")
            if not target:
                out.append(v)
            elif best[target] is v:
                v["older"] = [x["name"] for x in views if x is not v and (x.get("update") or x.get("replace")) == target]
                out.append(v)
        return out

    def resolve_offer(self, oid, state):
        with self.file_lock:
            items = self.offers()
            hit = [o for o in items if o["id"] == oid]
            if not hit:
                raise KeyError("这个文件提示已经过期")
            for o in items:  # 同一文件的其他待处理提示一并处理掉
                if o["state"] == "new" and o["path"].lower() == hit[0]["path"].lower():
                    o["state"] = state
            self.save_offers(items)
            return self.offer_view(hit[0])

    # -- 在平板上浏览对话所在的文件夹，点文件导入

    def session_root(self, sid):
        """连着的对话所在的文件夹；只能在这些文件夹里面浏览。"""
        s = next((x for x in self.bridge.alive() if x["sid"] == sid), None)
        if not s or not s.get("cwd"):
            raise KeyError("这个对话没连着，或不知道它在哪个文件夹")
        root = Path(s["cwd"]).resolve()
        if not root.is_dir():
            raise KeyError(f"找不到文件夹：{root}")
        return root

    def _inside(self, root, rel):
        target = (root / (rel or "")).resolve()
        if target != root and root not in target.parents:
            raise ValueError("只能浏览对话所在的文件夹")
        return target

    def _skip_dir(self, d):
        return (d.name.startswith((".", "$")) or d.name.lower() in BROWSE_SKIP
                or d.resolve() in (self.data.resolve(), self.books.resolve()))

    def _file_entry(self, root, f):
        st = f.stat()
        e = {"name": f.name, "path": f.relative_to(root).as_posix(), "kind": "file", "ext": f.suffix.lower(),
             "size": st.st_size, "mtime": int(st.st_mtime * 1000)}
        same = self.book_of_source(f)
        if same:
            e["imported"] = Path(same).stem
            e["changed"] = self.source_changed(same)
        else:
            similar = self.similar_book(f)
            if similar:
                e["replace"] = Path(similar).stem
        return e

    def _importable(self, f):
        return f.is_file() and f.suffix.lower() in IMPORT_EXT and not is_temp_file(f.name)

    def browse(self, sid, rel=""):
        root = self.session_root(sid)
        target = self._inside(root, rel)
        if not target.is_dir():
            raise KeyError("没有这个文件夹")
        dirs, files = [], []
        for x in sorted(target.iterdir(), key=lambda x: x.name.lower()):
            try:
                if x.is_dir():
                    if not self._skip_dir(x):
                        dirs.append({"name": x.name, "path": x.relative_to(root).as_posix(), "kind": "dir"})
                elif self._importable(x):
                    files.append(self._file_entry(root, x))
            except OSError:
                continue
        files.sort(key=lambda e: -e["mtime"])
        out = {"root": str(root), "rootName": root.name, "path": target.relative_to(root).as_posix() if target != root else "",
               "entries": (dirs + files)[:400]}
        if target == root:
            out["recent"] = self.recent_files(root)
        return out

    def recent_files(self, root, limit=8):
        """文件夹里最近改过的能导入的文件（往下 3 层、最多看 300 个文件夹）。"""
        found, todo, seen_dirs = [], [(root, 0)], 0
        while todo and seen_dirs < 300:
            d, depth = todo.pop()
            seen_dirs += 1
            try:
                for x in d.iterdir():
                    if x.is_dir():
                        if depth < 3 and not self._skip_dir(x):
                            todo.append((x, depth + 1))
                    elif self._importable(x):
                        found.append((x.stat().st_mtime, x))
            except OSError:
                continue
        found.sort(key=lambda t: -t[0])
        return [self._file_entry(root, f) for _, f in found[:limit]]

    def import_from_folder(self, sid, rel, mode=None):
        """平板上点了文件夹里的一个文件：导入成一本（图片也是，和从平板上传一样；「Claude 推送」那本只放 Claude 推过来的）；
        导入过的就打开或更新。

        mode="replace"：替换名字只差版本号的那本；mode="new"：另加一本。
        """
        root = self.session_root(sid)
        src = self._inside(root, rel)
        if not self._importable(src):
            raise ValueError("这个文件不能导入")
        same = self.book_of_source(src)
        if same and mode != "new":
            nb = "book:" + same
            if self.source_changed(same):
                summary = self.update_document(nb, src)
                return {"nb": summary["id"], "page": 0, "title": summary["title"], "updated": True,
                        "summary": summary["text"], "prev": summary["prev"]}
            return {"nb": nb, "page": 0, "title": Path(same).stem, "opened": True}
        similar = self.similar_book(src)
        if similar and mode == "replace":
            summary = self.update_document("book:" + similar, src)
            return {"nb": summary["id"], "page": summary["page"], "title": summary["title"],
                    "updated": True, "summary": summary["text"], "prev": summary["prev"]}
        nb = self.import_document(src, as_new=mode == "new")
        return {"nb": nb, "page": 0, "title": self.nb_title(nb)}

    # -- 从 Zotero 导入（平板导入面板的 Zotero 一栏）

    def zotero_books(self):
        """从 Zotero 导入过的书：{条目 key: 书名}。"""
        return {v["zotero"]["item"]: n for n, v in self.sources().items() if v.get("zotero") and (self.books / n).is_file()}

    def zotero_list(self, q="", coll="", start=0):
        """搜索结果、某个分类，或首页（最近添加 + 顶层分类）；导入过的标上 imported（原文件改过的 changed）。"""
        z = self.zotero
        if q:
            (items, total), cols, path = z.search(q, start), [], []
        elif coll:
            items, total = z.collection_items(coll, start)
            cols, path = (z.collections(coll) if not start else []), z.crumbs(coll)
        else:
            (items, total), cols, path = z.recent(start), (z.collections() if not start else []), []
        have = self.zotero_books()
        for e in items:
            name = have.get(e["key"])
            if name:
                e["imported"] = Path(name).stem
                e["changed"] = self.source_changed(name)
        return {"items": items, "total": total, "start": int(start), "collections": cols, "path": path, "q": q, "coll": coll}

    def zotero_import(self, key):
        """平板上点了 Zotero 里的一篇：导入它的 PDF，名字「第一作者 等 - 年份 - 标题」。

        这个文件导入过（不管当初从哪导入的）就打开那本，原文件改过的原地更新。都记下 Zotero 信息。"""
        e, att, src = self.zotero.pdf_path(key)
        meta = {"item": e["key"], "att": att, "title": e["title"], "creators": e["creators"], "year": e["year"], "type": e["type"]}
        same = self.book_of_source(src)
        if same:
            res = {"nb": "book:" + same, "page": 0, "title": Path(same).stem, "opened": True}
            if self.source_changed(same):
                summary = self.update_document("book:" + same, src)
                res = {"nb": summary["id"], "page": 0, "title": summary["title"], "updated": True,
                       "summary": summary["text"], "prev": summary["prev"]}
            self.set_source(res["nb"][5:], src, zotero=meta)
            return res
        title = " - ".join(x for x in (e["creators"], e["year"], re.sub(r"\.pdf$", "", e["title"], flags=re.I)) if x)[:80]
        nb = self.import_document(src, title=title)
        self.set_source(nb[5:], src, zotero=meta)
        return {"nb": nb, "page": 0, "title": self.nb_title(nb)}

    def accept_offer(self, oid, mode=None):
        """把文件加进草稿纸，成自己的一本：多页文档、单页 PDF、单张图都一样（不再放进「Claude 推送」）。

        mode="update"：原地更新导入过的那本；mode="replace"：用它替换名字相近的那本（都保留笔迹、可对比）；
        mode="new"：同一个原文件导入过，也另建一本。
        文件已经不在电脑上了：收掉这条提示，如实告诉平板。加的时候出错：提示恢复成没处理，可以再点一次。
        """
        view = next((x for x in self.pending_offers() if x["id"] == oid), None)
        hit = next((x for x in self.offers() if x["id"] == oid), None)
        if hit is None:
            raise KeyError("这个文件提示已经过期")
        if not Path(hit["path"]).is_file():
            self.resolve_offer(oid, "dismissed")
            raise ValueError(f"「{hit['name']}」已经不在电脑上了（可能被删了或挪走了），这条提示收掉了")
        same_file = {x["id"] for x in self.offers() if x["state"] == "new" and x["path"].lower() == hit["path"].lower()}
        o = self.resolve_offer(oid, "added")
        src = Path(o["path"])
        try:
            if mode in ("update", "replace") and o.get(mode):
                nb = self.resolve_nb(o[mode])
                summary = self.update_document(nb, src)
                # 同一本较早的几个新版本不用再提示了
                for name in (view or {}).get("older", []):
                    for x in self.offers():
                        if x["state"] == "new" and x["name"] == name:
                            self.resolve_offer(x["id"], "dismissed")
                return {"nb": summary["id"], "old": summary["old_id"], "page": summary["page"],
                        "title": summary["title"], "summary": summary["text"], "headline": summary["headline"],
                        "prev": summary["prev"], "updated": True}
            nb = self.import_document(src, as_new=mode == "new")
            return {"nb": nb, "page": 0, "title": self.notebook_info(nb)["title"]}
        except Exception:
            with self.file_lock:  # 没加成：这条提示（和同一文件的那几条）放回去，平板上还能再点
                items = self.offers()
                for x in items:
                    if x["id"] in same_file and x["state"] == "added":
                        x["state"] = "new"
                self.save_offers(items)
            raise


VERSION_NUM = re.compile(r"(?:v|ver|rev|r|版本?|修改|改|稿)(\d+)|(\d{6,})", re.I)


def name_similarity(a, b):
    """新文件名像不像旧文件名的新版本（0–1）：版本号（v48、修改7、日期）不算差别。

    只差一个编号、但编号不是版本号样式的（如「星球 p1」「星球 p2」），是不同的文件，返回 0。
    """
    norm = lambda s: VERSION_NUM.sub("#", s.lower())  # noqa: E731
    na, nb = norm(a), norm(b)
    if re.sub(r"\d+", "#", na) == re.sub(r"\d+", "#", nb) and na != nb:
        return 0.0  # 剩下的差别只在普通编号上
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    # 版本号（v48、v50）前面的部分完全一样：同一系列，后面的说明文字（「按草稿纸批注」「按意见修改8」）随便变
    va, vb = re.search(r"v\d+", a, re.I), re.search(r"v\d+", b, re.I)
    if va and vb and va.start() >= 2 and norm(a[:va.start()]) == norm(b[:vb.start()]):
        ratio = max(ratio, 0.9)
    return ratio


def blank_height(lay, i, paper, pdf_h):
    """空白纸的高度（宽 1000）：竖版和草稿本一样（A4）；横版在书里和前面最近一页一样大（那一页是横的话），
    否则是 A4 横向。"""
    e = lay.pages[i]
    if (e.get("orient") or paper) != "landscape":
        return SCRATCH_H
    if isinstance(e.get("h"), (int, float)) and e["h"] > 0:  # 挪过页、前面换了一页：用挪之前的高度（App.move_page 记下的）
        return e["h"]
    prev = next((x["pdf"] for x in reversed(lay.pages[:i]) if "pdf" in x), None)
    if prev is not None and pdf_h and pdf_h[prev] < PAGE_W:
        return pdf_h[prev]
    return round(PAGE_W / 1.414, 1)


def is_temp_file(name):
    """Office 打开文档时的锁文件（~$开头）、各种临时文件：不当成新文件。"""
    return name.startswith(("~$", ".~", "~WRL")) or name.lower().endswith((".tmp", ".crdownload", ".part"))


def path_key(p):
    """认文件用的键：绝对路径、解开符号链接、Windows 上不分大小写（和 keep.py 认文件的办法一样）。空的给空串。"""
    if not p:
        return ""
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(str(p))))
    except (OSError, ValueError):
        return os.path.normcase(os.path.abspath(str(p)))


def file_sha(p):
    """文件内容的 SHA-256（十六进制）。读不了抛 OSError。"""
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def web_origin(url, name):
    """设置里的地址（https://名字[:端口][/...]）变成浏览器发 Origin 时的写法：小写、没有路径、443 不写。
    不是 https:// 的、写错的不认，打印一句（不打印值：那是用户的域名）。没写返回 None。"""
    url = str(url or "").strip()
    if not url:
        return None
    try:
        u = urlparse(url)
        port = u.port
    except ValueError:
        u, port = None, None
    if not u or u.scheme.lower() != "https" or not u.hostname:
        print(f"[HTTPS] config.json 的 {name} 要写成 https://名字 或 https://名字:端口，这一项这次不用")
        return None
    host = u.hostname.lower()
    if ":" in host:  # IPv6
        host = f"[{host}]"
    return f"https://{host}" + (f":{port}" if port and port != 443 else "")


def load_config(path):
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text("utf-8-sig"))
    except ValueError as e:
        sys.exit(f"{path.name} 格式错误：{e}")


def clean_item(obj):
    """校验 Claude 写回的一条批注，返回干净的 dict 或 None。"""
    if not isinstance(obj, dict) or obj.get("type") not in ITEM_TYPES:
        return None
    item = {"type": obj["type"]}
    if isinstance(obj.get("text"), str) and obj["text"].strip():
        item["text"] = obj["text"].strip()[:300]
    for k in ("anchor", "from", "to"):
        if isinstance(obj.get(k), (str, int)):
            item[k] = str(obj[k]).strip()[:20]
    if item.get("anchor", "").lower() == "sel":  # 以前指「整块圈选处」的写法：没有圈选了，当作没给 anchor
        del item["anchor"]
    box = obj.get("box")
    if isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box):
        item["box"] = [float(v) for v in box]
    for k, n in (("anchors", 12), ("links", 6)):  # 分组的那几组、新概念要连的组
        v = obj.get(k)
        if isinstance(v, list):
            ids = [str(x).strip()[:20] for x in v if isinstance(x, (str, int)) and str(x).strip()][:n]
            if ids:
                item[k] = ids
    if item["type"] in ("read", "note", "question", "write", "suggest", "insert", "number", "label", "node",
                        "cross", "wavy", "strike") and "text" not in item:  # ✗、存疑、删除线必须带一句理由
        return None
    if item["type"] == "number":
        item["text"] = item["text"][:3]  # 圈里的编号
    if item["type"] in ("label", "node", "link") and "text" in item:
        item["text"] = item["text"][:20]  # 关系词、概念名：短
    if item["type"] == "link" and not ("from" in item and "to" in item):
        return None
    if item["type"] == "group" and "anchors" not in item:
        return None
    if item["type"] == "result":  # 回报一条采纳的修改：anchor 是 s 编号，ok 真假，text 是没改成的原因
        if "anchor" not in item or not isinstance(obj.get("ok"), bool):
            return None
        item["ok"] = obj["ok"]
    if item["type"] == "formula":  # 公式：tex 是 LaTeX；text 跟着写成源码（PDF、旧批注里用）
        tex = obj.get("tex")
        if not isinstance(tex, str) or not tex.strip():
            return None
        item["tex"] = item["text"] = tex.strip()[:300]
    if item["type"] == "sketch":  # 示意图：给结构（nodes、edges、groups），这里排版；旧写法是自己报坐标的 shapes（w × h）；text 是图注
        st = sketchlay.clean(obj) if obj.get("nodes") else None
        if st:
            lay = sketchlay.layout(*st)
            item["shapes"], size = clean_shapes(lay["shapes"]), {"w": lay["w"], "h": lay["h"]}
            item["struct"] = {"nodes": st[0], "edges": st[1], "groups": st[2]}
        else:
            item["shapes"], size = clean_shapes(obj.get("shapes")), obj
        if not item["shapes"]:
            return None
        for k, d in (("w", 600), ("h", 300)):
            v = size.get(k)
            item[k] = min(2000.0, max(50.0, float(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) else float(d)
        if "text" in item:
            item["text"] = item["text"][:60]
    if item["type"] == "figure":  # 电脑上生成的图：path 是文件（PNG/JPG/SVG），回写时存进 data/figures；text 是图注
        if not isinstance(obj.get("path"), str) or not obj["path"].strip():
            return None
        item["path"] = obj["path"].strip()[:1000]
        if "text" in item:
            item["text"] = item["text"][:60]
    if item["type"] == "write":  # 长回答：平板在所答的笔迹旁标一个圈号，点开看全文
        item["text"] = obj["text"].strip()[:4000]  # 长回答可以长一些
        if isinstance(obj.get("q"), str) and obj["q"].strip():
            item["q"] = obj["q"].strip()[:200]  # 回答的是哪个红笔问题（照用户写的原样转写）
        if obj.get("card") not in (None, ""):  # 回应卡片上的红字：接在圈号 card 那张卡片下面（填得不对的由 bridge_reply 报错）
            item["card"] = card_no(obj["card"])
        # 摊在纸上（2026-11-17，暂定）：想放在哪——一个方向（right/below/left/above），或消息图里的一个像素框 [x0,y0,x1,y1]；
        # 草稿纸先试那里，放不下再照常找。fold 为 true：这条收着（只标圈号）。认不出的当没写（不报错：放哪本来由草稿纸定）
        place = obj.get("place")
        if isinstance(place, str) and place.strip().lower() in WRITE_PLACES:
            item["place"] = place.strip().lower()
        elif (isinstance(place, list) and len(place) == 4
              and all(isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) <= PLACE_MAX for v in place)  # NaN、无穷大比什么都是 False
              and place[2] > place[0] and place[3] > place[1]):
            # 框要是个正常的框：数有限、不离谱（图的像素坐标到不了这么大）、右下在左上的右下。不是的当没写——
            # 平板拿它找空地时是一格一格试的，离谱的框会让纸面长时间没反应（2026-11-18，审查后加）
            item["place"] = [float(v) for v in place]
        if obj.get("fold") is True:
            item["fold"] = True
    return item


WRITE_PLACES = ("right", "below", "left", "above")  # write 的 place 认的四个方向（平板 app.js 的 OPEN_SIDES）
PLACE_MAX = 20000  # place 像素框的每个数最大多大（给 AI 的图长边几千像素；超过的当没写）


# 短批注最多多长（2026-11-16 规则瘦身 B 组①：原来规则里写「短的（约 40 字以内）用 note」，改成服务按字数归位）：
# note、question 的 text 超过这么多「字」，就当长回答收成圈号加卡片，放在同一个 anchor 旁边。
# 汉字、全角符号算 1 个字，英文字母、数字、半角符号和空格算半个（手写体里大约两个英文字母占一个汉字宽）。
# 为什么是 60：规则和工具说明里说的是「约 40 字以内」，门槛放宽一半，略长一点的短批注照旧上纸、不被误收；
# 短批注字号 21、最宽约 300（空白本子）到 336（书页右边那一栏），一行约 14–16 个汉字，60 字已经是四行左右，再长就挡纸面了
# 给英文对话的工具说明和超限提示按字母说（字母数 = 字数 × 2）：约 80 个字母、超过 120 个字母收起（2026-12-14 F2，暂定）
NOTE_MAX = 60


# 只是划线、圈、箭头的红笔组不用交读法（2026-11-16 用户定「划线免交」）：没有字可转写，交上来也只是一句「（划线）」。
# 认法保守：没全擦掉的笔画不超过 3 笔，而且本机认过字（有 reco 这一项）、Windows 首选读法里没有像样的字
# ——去掉标点、符号、空白，再去掉划线和圈常被认成的那几个（一二三、〇、0、O、l、1、口……），什么都不剩。没认过字的组不免（分不出）
MARK_GLYPHS = set("一二三亠丨丿乙丶〇口日冂凵匚0OoIl1")


def _stroke_count(v):
    """平板报的这组笔数、擦掉的笔数：非负整数才认（True、False 不算）。"""
    return v if type(v) is int and v >= 0 else None


def tablet_match(groups, page, mine):
    """平板交来的分组（groups）和服务器上存的这一页（page）对得上没有；mine 是 pages.sent_groups 的结果。
    返回（对得上, {组号: 服务器上这组的版本}），版本是顺手算的，下面认读法时不再算一遍。对得上要四条都成：
    ① 服务器上还在的笔都在对得上的组里（老规矩），平板报了还有没擦的笔的组也都对上了，组号两两不重；
    ② 对上的组，服务器上这组还在的笔数等于平板报的笔数 n 减擦掉的笔数 erased（erased 比 n 大的也算对不上）；
    ③ 一笔只在一个组里；
    ④ 带了版本（version）的组，版本和服务器上这组的一样（没对上的组是空的那一份 []，平板整组擦掉时交的就是它）。
    ①② 里平板报的那一半要 n、erased 都是非负整数（平板交的都带），不是的那一组只照老规矩核。
    收紧只会让「对得上」变少（批三后半 A，2026-12-03：平板交稿前先存页，存页等回话的那一下里又写、又擦、又撤销，或者存页失败时，
    服务器上的页比平板旧，老规矩查不出平板多出的组、撤销了还没存的擦除）。整组平移不到 4 个单位可能查不出
    （外框取整以后差 3 以内都放过，3 到 4 之间看外框的小数部分；版本不随平移变；独立审查跑出来的，12-04）。"""
    used = [s.get("id") for ss in mine.values() for s in ss]
    live = {s.get("id") for s in pages.ink(page) if s.get("pts") and not s.get("erasedAt")}
    versions = {}
    if len(used) != len(set(used)) or set(used) != live:
        return False, versions
    seen = set()
    for g in groups:
        gid, n, erased = g.get("id"), _stroke_count(g.get("n")), _stroke_count(g.get("erased"))
        try:
            here = mine.get(gid)
            if gid in seen:  # 两组同一个组号：后一组借前一组的笔过了①②（交来的请求坏了，独立审查查出）
                return False, versions
            seen.add(gid)
        except TypeError:  # 组号不是字符串、数（交来的请求坏了）
            return False, versions
        if n is not None and erased is not None and n - erased != len(here or ()):
            return False, versions
        if g.get("version") is not None:
            try:
                saved = paragraphs.version(here or ())
            except (TypeError, ValueError, KeyError, IndexError, OverflowError):  # 存着的页里的点坏了（坐标大到溢出）
                return False, versions
            if here is not None:
                versions[gid] = saved
            if g["version"] != saved:
                return False, versions
    return True, versions


def mark_like(g):
    if not isinstance(g, dict) or not isinstance(g.get("reco"), list) or (g.get("n") or 1) - (g.get("erased") or 0) > 3:
        return False
    seen = str(g["reco"][0]) if g["reco"] else ""
    return not [c for c in seen if unicodedata.category(c)[0] not in "PSZC" and c not in MARK_GLYPHS]


def mark_bare(groups, found, seen=None):
    """红笔组里只是记号、没有字的（长线、波浪线、圈、箭头、贴着几行的竖线和括号；relations.describe 按形状和位置认的）标 bare：
    不用交读法（2026-11-16 用户定「划线免交」，以前只靠 Windows 认出的字判，长线不送去认，一直漏着），
    书写过程末尾带一句「它指多大范围按内容定」（2026-11-29 用户定，见 docs/PRODUCT.md 第 2 节同日那一条）。
    写在蓝字批注上的不标：它指的是那条批注，书写过程里已经写明。
    seen：这个对话上次看到这一页时的最后一笔（没看过给 None）。那以前画的另标 bare_old：读法照免，但不再点进那一句——
    早先的红线常常一直标着「还要回答」（没有蓝字指着它），在他存着的页上量过，不分新旧的话 13 处里 7 处是每次都重复点的旧线。"""
    bare = found.get("bare") or ()
    for g in groups:
        if isinstance(g, dict):
            g.pop("bare_old", None)
            if g.get("red") and g.get("id") in bare and not g.get("note_on"):
                g["bare"] = True
                if seen is not None and (g.get("t0") or 0) <= seen:
                    g["bare_old"] = True


READ_MORE = 30  # 一次最多列这么多「还没有读法的组」（2026-11-27 用户定「黑字也交读法」；30 是我定的，暂定）


def unread_groups(groups, rows, strokes, only=False, limit=None):
    """这一页上还没有读法的黑字组（2026-11-27 用户定「黑字也交读法」，见 docs/PRODUCT.md 第 2 节同日那一条）：
    还在、对得上存好的笔迹（strokes 里有）、已读段落表（rows）里没有它（没读过，或读过以后笔迹改过）、不是只划线圈画的记号。
    红笔不列：还要回答的本来就要交读法；回答过的（含一句红笔跟着算答过的、单独的红勾短线）用户定了不要读法。
    套索圈选（only）时只算圈中的。先列新写的，最多 limit 组（默认 READ_MORE）。返回 (组号, 另有几组)。"""
    have = {r["group"] for r in rows}
    out = []
    for g in groups:
        gid = g.get("id") if isinstance(g, dict) else None
        if not gid or gid not in strokes or gid in have or (g.get("n") or 1) <= (g.get("erased") or 0):
            continue
        if g.get("red") or (only and not g.get("inSel")):
            continue
        if mark_like(g) or inksheet.mark_only(strokes[gid]):
            continue
        out.append(g)
    out.sort(key=lambda g: -(g.get("t0") or 0))
    limit = max(0, READ_MORE if limit is None else limit)
    return [g["id"] for g in out[:limit]], len(out) - min(len(out), limit)


AfterReco = collections.namedtuple("AfterReco", "lone_marks unread more")
AfterReco.__doc__ = """认字后那一半（after_reco 交回）。lone_marks：标上 lone_mark 的组号（单独的红勾、一短道线）；
unread：还没读法的组号（最多 READ_MORE 组，快照时是空的）；more：另有几组没列（快照时 0）。"""


def after_reco(groups, rows, mine, sc, strokes, shown):
    """单页交认完字以后、在主线程上跟 W 的挑图画图一起跑的那几步（原 save_submission 里 preptime.lap("wait_reco") 之后、
    lap("lines") 之前，W 的 w_unread 不算；2026-12-17 代码整理第二批收成一个函数）：
    1. red_runs.lone_marks：单独的红勾、一短道线不算问题（2026-11-27 用户定）；要用本机认的字，所以在认完以后。
    2. 不是快照时 unread_groups(groups, rows, mine, sc.only)：黑字也交读法（2026-11-27 用户定），列出还没有读法的组。
    3. submission.attach_lines(groups, strokes, shown)：行数和分式。strokes 是挑进字帖的组 → 笔，shown 是上了字帖的组。
    原地给组加 lone_mark、reco_fraction、lines（先后照上面）；不读盘、不看钟、不写文件。
    unread_groups、READ_MORE 按本模块的全局名在调用时取（测试按 patch.object(server, …) 钉着它们）。"""
    lone = red_runs.lone_marks(groups)
    unread, more = ([], 0) if sc.snapshot else unread_groups(groups, rows, mine, sc.only)
    submission.attach_lines(groups, strokes, shown)
    return AfterReco(lone, unread, more)


# ---- 交页的「出包」（2026-12-17 代码整理第三批块 3 从 App.save_submission 拆出）：收齐（App.collect_submission）交来的普通数据 →
# 交给 AI 的交稿记录、图和消息。不建 App、不看钟、不读 data/ 下的东西，图只写 out（产品里就是交稿文件夹 col.d）。
# 要读盘或要 App 的那几样经口子（submission.Hooks）在原来那一刻调；save_submission 传的是绑定方法，测试、rebuild.py 在实例上
# 换掉的方法照样起作用。分两半：前一半到原来调 owed_for 的那一点为止，后一半出消息；save_submission 在两半之间立「走到了」
# 的记号（后一半出错也要执行 owed 的增量，见块 2）。

def plain_hooks(*, base, blank, baselines, label, src=None, lang="zh"):
    """不建 App 时出包的口子（submission.Hooks）：读盘的那几样换成调用方给好的值。
    base：这一页的 (底图高度, 底图字节)（App.page_base 交回的那一对）；blank：是不是空白本子；baselines：
    {页的键: (起算时刻, 是不是第一次看)}（App.page_baselines 交回的那个字典，这个对话的）；label、src、lang：消息里这一页怎么称呼、
    文档页的 (原文件路径, PDF 页码) 或 None、收消息的对话的语言（App.submission_message 里取的那三样）。
    字帖、对号条、放大图、消息用模块函数 draw_sheet、draw_strips、draw_zooms、message_text。要 App 的那几样（认字、读交稿记录、
    长回答卡片、别的对话、更正读法、更正表）一调就抛 LookupError：经 pack_meta 的 given 直接给结果，就不会调到。"""
    def needs_app(name):
        def call(*args, **kwargs):
            raise LookupError(f"没有 App：{name} 要经 given 给结果")
        return call

    def attach_zooms(meta, page, directory, aside=()):
        since, first = baselines.get(meta["page_key"], (0, True))
        return draw_zooms(meta, page, directory, since, first, lambda: base, blank, aside)

    return submission.Hooks(
        page_base=lambda nb, i, page=None: base, page_baselines=lambda nb, sid: baselines,
        sent_records=needs_app("sent_records"), attach_reco=needs_app("attach_reco"), attach_sheet=draw_sheet,
        attach_strips=lambda meta, page, directory, crop, size=None: draw_strips(meta, page, directory, crop, size,
                                                                                  lambda: base, blank),
        attach_zooms=attach_zooms, card_images=needs_app("card_images"), mark_others=needs_app("mark_others"),
        pending_read_fixes=needs_app("pending_read_fixes"), corrections_for=needs_app("corrections_for"),
        submission_message=lambda meta, d, reader, book_text: message_text(meta, d, label, book_text, src, lang))


Packed = collections.namedtuple("Packed", "meta shown")
Packed.__doc__ = """出包前一半交回的（pack_meta）。meta：交稿记录（就是 col.meta 那个字典，已经算完了图和消息以外的键）；
shown：这一页上 AI 写的、平板上看得见的那些（pages.ai_shown(page)，后一半按对象认它们，所以原样传过去）。"""


def pack_meta(col, out, hooks, given=None):
    """出包前一半（原 save_submission 里从 submission.scope 到 meta["vocab"] 那一段，先后一行不改）：分组、证据、认字（线程池里
    和画图并行）、段落表和拼接方案、主图、窗口图或放大图、字帖、对号条、长回答卡片、别的对话、书写过程、更正读法、更正表、词表。
    col：submission.Collected；out：图写进哪个文件夹；hooks：submission.Hooks。交回 Packed。
    原地改 col.meta、col.page 里的组（和原来一样：加 aside、reco、version、lone_mark……、去掉平板带来的那些），
    交过以后调用方别再拿它们做别的。preptime.lap 的名字和先后照旧（没起计时时 lap 什么都不做）。

    given：直接给结果（产品里不传；还原工具照存着的交稿记录给）。给了哪一样就不调对应的口子，改成照给的写，
    写法和黑字那批 rebuild.py 的 pin 里那几个替身一样（值都先深拷贝，不和调用方的共用）：
    - run_of：{组号: 跟着谁}。不调 hooks.sent_records 和 red_runs.extend_answered（读交稿记录只为算它），
      改成组号在里面的组 answered = True、run_of = 那个值。
    - reco：{组号: {认字加的那几个键: 值}}，reco_prepared：用了存着的读法的组号（两样给了一样就算给了，没给的那样当空的）。
      不调 hooks.attach_reco，照旧在线程池里往组里写这几个键，reco_stats["prepared"] 取 reco_prepared。
    - others：{"others": …, "prev_by": …, "answered_by": {组号: 值}}（有的才写）。不调 hooks.mark_others，改成先去掉 meta 的
      others、prev_by 和各组的 answered_by，再照给的写回，先 prev_by 后 others（同 App.mark_others；pin 是反过来的）（verdicts 里的 other 不动，同 pin）。
    - read_fixes、corrections、cards：不调 hooks.pending_read_fixes、corrections_for、card_images，直接用给的值；
      外面的条件照旧（快照的 read_fixes 照旧是 []，cards 照旧只在整页交时、非空才写进 meta）。
    用 `键 in given` 判给没给：给的是空的（{}、[]）也算给了。"""
    given = {} if given is None else given
    meta, page, nb, i, snapshot, reader, raw = col.meta, col.page, col.nb, col.i, col.snapshot, col.reader, col.raw
    book_text = col.book_text
    groups = meta.get("groups") or []
    sc = submission.scope(meta, snapshot)  # 这次交的范围：only、whole_page、原样的 only 三样分开读（见 submission.py）
    if "label_missing" in meta:
        # 过期页面或重发请求可能带旧编号；只认这一轮实际提交的组。整组擦光的不算没标上（旧页面还会把它报上来）。
        meta["label_missing"] = submission.kept_missing(meta["label_missing"], groups, sc)
    for g in groups:
        g.pop("aside", None)  # 只对本次未圈中的红笔生效，不认平板带来的标记。
        g.pop("ocr", None)  # 重发旧请求时也只保存 Windows 读法。
        g.pop("reco_join", None)
        g.pop("reco_join_more", None)
        g.pop("reco_fraction", None)
        g.pop("run_of", None)  # 一句红笔、单独的红色记号由服务按这一页现算（red_runs），不认平板带来的
        g.pop("lone_mark", None)
        g.pop("bare_old", None)
        g.pop("bare", None)  # 只是记号、没有字的红笔由服务按形状和位置现算（relations.describe），不认平板带来的
    meta.pop(red_runs.EVIDENCE_KEY, None)  # 证据只由服务按这一刻的页面现算（下面），不认请求里带来的
    meta.pop("kind", None)  # 单页交的记录不带整本那两个键：请求带来的也扔掉，免得以后被当成整本记录读（2026-12-03）
    meta.pop("pages", None)
    # 平板交来的分组和服务器上存的这一页对不上（还在的笔有的不在任何对得上的组里，pages.sent_groups 丢了那组）时，
    # 排出来的版面缺了东西（2026-12-03 独立审查查出），下面存证据、跟着算都要看它。
    # 平板多出服务器上没有的组、撤销了还没存的擦除、一笔报在两组里、组里的笔挪过，也算对不上（批三后半 A，见 tablet_match）。
    mine = pages.sent_groups(groups, page)
    whole, versions = tablet_match(groups, page, mine)
    # 一句红笔：同一句里有一组回答过，别的组也算回答过（老规矩，2026-11-27），答它的那次交稿存了证据的还要那时同一行、
    # 笔没改过（2026-12-03）。要在挑认字、挑字帖之前。这一次的分组对不上时，现在的组靠不住（第 ③ 条、来源答全都核不了），
    # 存了证据的那几次不让跟着算，没证据的旧记录照老规矩（第二轮审查后加）。
    if "run_of" in given:
        for g in groups:
            if g.get("id") in given["run_of"]:
                g["answered"], g["run_of"] = True, copy.deepcopy(given["run_of"][g["id"]])
    else:
        sent, evidence = hooks.sent_records(meta["page_key"])
        if not whole:
            recorded = evidence

            def evidence(sub_id):
                return None if recorded(sub_id) is None else {}
        red_runs.extend_answered(groups, page, sent, evidence)
    submission.mark_aside(groups, sc)
    if sc.only:
        meta.pop("verdicts", None)
    meta.pop("zooms", None)
    meta.pop("stitch", None)
    meta.pop("window", None)
    for key in ("label_aside", "label_strips", "label_strip_overflow"):  # 由服务现算，不认请求里带来的
        meta.pop(key, None)
    viewport = meta.pop("viewport", None)
    crop = label_room.image_crop(meta)
    click = submission.window_click(viewport, crop, sc)
    meta.pop("relations", None)
    meta.pop("paragraphs", None)
    meta.pop("unread", None)
    meta.pop("unread_more", None)
    crop_scale = (meta.get("crop") or {}).get("scale", 1)
    zoom_needed = not snapshot and isinstance(crop_scale, (int, float)) and 0 < crop_scale < .75

    reco_stats = {}
    layout = None if snapshot else relations.page_layout(groups, mine)
    # 交稿那一刻的证据，以后的回答认「一句红笔跟着算答过」只认它（2026-12-03 用户点了头）。快照也存：回答可以答快照。
    # 分组对不上（上面的 whole）时存读不出的记号，以后不让任何组跟着这一次算（2026-12-03 独立审查查出）。
    meta[red_runs.EVIDENCE_KEY] = App.red_evidence(groups, mine, layout) if whole else {"v": 1, "failed": True}

    def run_reco():
        start = time.perf_counter()
        if "reco" in given or "reco_prepared" in given:
            for g in groups:
                for k, v in (given.get("reco") or {}).get(g.get("id"), {}).items():
                    g[k] = copy.deepcopy(v)
            reco_stats["prepared"] = list(given.get("reco_prepared") or [])
        else:
            hooks.attach_reco(nb, i, groups, only=submission.reco_wanted, page=page,
                              join_limit=0 if snapshot else inksheet.MAX_JOINS, key=meta["page_key"], stats=reco_stats,
                              layout=layout)
        return time.perf_counter() - start

    preptime.lap("groups")
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=2) as pool:
        reco = pool.submit(preptime.bind(run_reco, "reco"))
        matched = submission.match_versions(groups, page, mine, versions, snapshot)
        verdicts = meta.get("verdicts") or []
        blank = col.blank
        since, first = 0, True
        if blank or page.get("reads"):
            since, first = hooks.page_baselines(nb, reader or meta.get("target")).get(meta["page_key"], (0, True))
        # 段落表、P 框、拼接方案、走不走 W（读图按写字时的窗口挑，挑图、画拼接图在认完字以后，见下面）
        rows, omit, frames, plan_since, plan, by_window = submission.plan_before(
            page, groups, mine, matched, crop, sc, since, first, blank, verdicts, click, layout)
        if rows:
            meta["paragraphs"] = rows
        preptime.lap("plan")
        # 文档页上平板交不带号的图（unlabeled，2026-12-10 乙）：号由服务画在 crop.jpg 上，g 号让开印刷字；贴着印刷字的组
        # （按主图判，每组只判一次）这一次交稿哪张图上都不标（aside），要在把窗口图、放大图交给线程池之前算好。
        # 有 P 框时也走这里（以前那段）：带 P 框的组不标 g 号，标 P 号。拼接（plan）只在空白本子上有，这里不管。
        unlabeled = bool(meta.get("unlabeled"))
        draw_main, labels = submission.main_labels(groups, frames, verdicts, sc, unlabeled, plan)
        printed, aside, contrast = None, [], False
        if draw_main and unlabeled and not blank:
            # 这里只管取底图（读盘）、量主图（内存里的原图，这时还没画号）和接住出错；挑组在 submission.printed_aside。
            # 开关 pages.SET_ASIDE_TOUCHING 在这一刻读了传进去（测试按模块属性钉它）
            try:
                base_h, bg = hooks.page_base(nb, i, page)
                with Image.open(BytesIO(raw)) as src:
                    main_crop = dict(crop, w=src.width, h=src.height)
                printed, aside, contrast = submission.printed_aside(page, base_h, bg, main_crop, groups, sc,
                                                                    pages.SET_ASIDE_TOUCHING)
            except Exception as e:  # noqa: BLE001 - 底图取不到（推送页的图不在了）等：号照旧画，只是不让开印刷字
                print(f"[组号] 印刷字没算成，号照旧画：{type(e).__name__}")
                printed, aside, contrast = None, [], False
            preptime.lap("printed")
        if unlabeled:
            meta["label_aside"] = aside
        drawings = None
        # 主图的像素尺寸：拼接总览、对号条照它画。服务在主图上画号时是画出来那张的（下面 main_image 那段改写），
        # 不画时是平板原图的；量不出来（None）时 render、attach_strips 照旧去开 crop.jpg（见 submission.image_size）
        main_size = submission.image_size(raw)
        if plan:
            meta["stitch"] = plan
            base_h, bg = hooks.page_base(nb, i, page)
            if not by_window:
                drawings = pool.submit(preptime.bind(stitch.render, "stitch"), plan, out, crop, page, groups, mine, base_h, bg,
                                       verdicts, frames, size=main_size)
        elif click:
            meta["window"] = click
            base_h, bg = hooks.page_base(nb, i, page)
            drawings = pool.submit(preptime.bind(stitch.render_window, "window"), click, out, page, groups, base_h, bg, verdicts, col.blank,
                                   aside=aside)
        elif zoom_needed:
            drawings = pool.submit(preptime.bind(hooks.attach_zooms, "zoom"), meta, page, out, aside)
        preptime.lap("page_base")  # 上面拼接、窗口图那两条要先取底图（page_base），再把画图的活交出去
        if draw_main:
            boxes = []  # 主图上画上的 g 号框 [id, 左, 上, 右, 下]（像素，含两端），测试和对照工具用
            if col.base or unlabeled:
                # 平板交来的底图（有更正过的读法时）或不带号的截图：沿用平板原画的笔触、书页和批注，只加号。
                with Image.open(BytesIO(base64.b64decode(col.base) if col.base else raw)) as src:
                    image = src.convert("RGB")
                main_size = image.size  # 写回 crop.jpg 的就是这张（有底图时尺寸跟底图走）
                meta["label_missing"] = pages.paint_submission_labels(image, page, labels, crop, printed, aside,
                                                                      boxes, contrast)
                # 色度不降采样（4:4:4）：平板交的已经压过一次（浏览器 4:2:0），再按 4:2:0 压，细的红字、蓝字会褪成灰。
                # optimize：按这张图算哈夫曼表（浏览器也这样），白底多的页能小一半
                image.save(out / "crop.jpg", quality=92, subsampling=0, optimize=True)
            else:
                base_h, bg = hooks.page_base(nb, i, page)
                with Image.open(BytesIO(raw)) as src:  # 开不了照旧在这里抛
                    size = src.size
                clip = [crop[k] for k in ("x0", "y0", "x1", "y1")]
                meta["label_missing"] = pages.render_page(page, str(out / "crop.jpg"), base_h, bg, labels,
                    crop["scale"], clip, blank=blank, pixel_size=size, boxes=boxes)
                main_size = size  # render_page 给了 pixel_size 就画成这么大
            meta["label_boxes"] = boxes
            preptime.lap("main_image")
        sheet_start = time.perf_counter()
        picked, options = submission.sheet_pick(groups, page, mine, omit, plan)
        meta["sheets"], meta["sheet_omitted"] = hooks.attach_sheet(picked, out / "sheet.png", **options)
        shown = {gid for s in meta["sheets"] for gid in s["groups"]}
        sheet_time = time.perf_counter() - sheet_start
        preptime.lap("sheet")
        reco_time = reco.result()
        preptime.lap("wait_reco")
        if by_window:
            # W 要盖「还没读法的组」：照实验，套索标记不看（only 固定 False）、不限条数，和下面写进 meta["unread"] 的那次分开算。
            # 用认过字的组（mark_like 看 reco）；lone_marks 只动红笔组，unread_groups 不看红笔，所以放在它前后一样。
            # 挑图、画图交给线程池，下面的 lone_marks、unread、attach_lines 和它一起跑；画图只读组的 id、bbox、n、erased。
            w_unread = unread_groups(groups, rows, mine, False, 10 ** 6)[0]
            # 还要回答的红笔也在这里算好（线程池里现判的话，主线程正在给组加 lone_mark，会时对时错）：消息里列「没有局部图的」用
            w_reds = stitch.w_reds(groups, omit)

            def draw_by_window():
                # w_tiles 交回换过读图的新 plan，render 再交回补了 label_missing、locator 那些的新 plan（两步都不改传入的）
                picked_plan = stitch.w_tiles(plan, page, groups, mine, plan_since, omit, w_unread, w_reds)
                return stitch.render(picked_plan, out, crop, page, groups, mine, base_h, bg, verdicts, frames,
                                     size=main_size)

            drawings = pool.submit(preptime.bind(draw_by_window, "stitch"))
        # 认字后那一半（单独的红色记号、还没读法的组、行数和分式），见 after_reco
        after = after_reco(groups, rows, mine, sc, dict(picked), shown)
        if after.unread:
            meta["unread"], meta["unread_more"] = after.unread, after.more
        preptime.lap("lines")
        if drawings:
            result = drawings.result()
            if plan:
                # 画过的 plan（render 交回的拷贝；W 时是挑过读图的那份，一张也没挑到时是原来那份的拷贝）。
                # 键原来就在（交出画图前赋的），位置不变
                meta["stitch"] = result
            if not plan and click:
                meta["window"] = result  # render_window 交回补了 groups、label_missing 的新 tile（键原来就在，位置不变）
            if not plan and not click:
                meta["zooms"] = result
            preptime.lap("wait_drawings")
        # 对号条要在主图、窗口图、放大图、拼接的图都画完以后算：哪张图上都没标上号的组才进
        hooks.attach_strips(meta, page, out, crop, main_size)
        preptime.lap("strips")
    elapsed = time.perf_counter() - t0
    meta["reco_prepared"] = reco_stats.get("prepared", [])
    if elapsed > 1:
        print(f"[认字] Windows 识别 {reco_time:.1f} 秒，存着的读法用了 {len(meta['reco_prepared'])} 组、"
              f"现认 {reco_stats.get('live', 0)} 组，字帖 {sheet_time:.1f} 秒")
    meta.pop("cards", None)  # 卡片由服务端按存好的这一页挑，不认平板发来的
    me, who_cache = col.me, {}
    if sc.whole_page:  # 整页交时，每张长回答卡片的红字随卡片图一起交。
        cards = copy.deepcopy(given["cards"]) if "cards" in given else hooks.card_images(page, out, me=me, cache=who_cache)
        if cards:
            meta["cards"] = cards
        preptime.lap("cards")
    shown = pages.ai_shown(page)
    if "others" in given:
        meta.pop("others", None)
        meta.pop("prev_by", None)
        answered_by = given["others"].get("answered_by") or {}
        for g in meta.get("groups") or []:
            g.pop("answered_by", None)
            if g.get("id") in answered_by:
                g["answered_by"] = copy.deepcopy(answered_by[g["id"]])
        # 先 prev_by 后 others：和 App.mark_others 写进 meta 的先后一样（rebuild.py 的 pin 是先 others 后 prev_by，两样都有时
        # meta.json 的键序和产品不一样；照产品，2026-12-17 带队定，暂定）
        for k in ("prev_by", "others"):
            if k in given["others"]:
                meta[k] = copy.deepcopy(given["others"][k])
    else:
        hooks.mark_others(meta, page, me, who_cache, shown)
    App.mark_note_reds(page, meta.get("groups") or [])  # 红笔写在纸上的短批注上：书写过程里写明是哪条（2026-11-18）
    if mine and meta.get("include_process", True):
        found = {}
        # 位置说法按收这条消息的对话的语言拼（和 submission_message 同一个 lang）。存进 meta 的就是这种语言的：
        # 改发给另一个对话（retarget_submission）时照存着的用，两个对话语言不同时这几句是原来那种语言（2026-12-14 F2，暂定）
        rel_lang = col.lang
        meta["relations"] = relations.describe(groups, mine, relations.blue_targets(page, rel_lang), found,
                                               printed=not col.blank, lang=rel_lang)
        if found.get("bare"):  # 这个对话以前见过的旧记号不再点进那一句（见 mark_bare）
            seen, first_time = hooks.page_baselines(nb, reader or meta.get("target")).get(meta["page_key"], (0, True))
            mark_bare(groups, found, None if first_time else seen)
    preptime.lap("relations")
    meta["read_fixes"] = [] if snapshot else (copy.deepcopy(given["read_fixes"]) if "read_fixes" in given else
                                              hooks.pending_read_fixes(nb, meta["page_key"], page, groups, sc.only))
    meta["corrections"] = (copy.deepcopy(given["corrections"]) if "corrections" in given else
                           hooks.corrections_for(groups, (book_text,), nb=nb))
    meta["vocab"] = col.vocab  # 收齐时取好的（App.vocab_for），键的位置照旧
    return Packed(meta, shown)


def pack_message(col, packed, out, hooks):
    """出包后一半（原 save_submission 里 try 里面那一段）：把收齐时算好的 owed 记进 meta（不是快照时，第一行，键的先后不变）、
    改发要用的 reader_context、消息文字（hooks.submission_message）、快照那句「还没交的红字」。交回消息文字。
    调用方（save_submission）在调它之前立「走到了」的记号，用 try/finally 包着它执行 owed 的增量。"""
    meta, page, snapshot, me, book_text, shown = col.meta, col.page, col.snapshot, col.me, col.book_text, packed.shown
    if not snapshot:  # 开头算好的「还没回报的修改」：这次消息里列出来
        meta["owed"] = col.owed
    if not (snapshot or meta.get("cards") or meta.get("verdicts")):
        # 改发时按交页当时的蓝字重算作者。笔迹、截图和字帖不必再存一份。
        ai = page.get("ai") or []
        visible = {id(a) for a in shown}
        meta["reader_context"] = {"original_target": me, "ai": ai, "shown": [j for j, a in enumerate(ai) if id(a) in visible],
                                  "book_text": book_text}
    preptime.lap("memory")
    text = hooks.submission_message(meta, out, me, book_text)
    if snapshot:  # 快照：卡片、小蓝点上还没交的红字图里看不到，也不附卡片的图——如实说一句（放在最后那句「写回用……」前面）
        unsent = snapshot_unsent(*pages.unsent_on_page(page), lang=col.lang)
        if unsent:
            parts = text.split("\n\n")
            text = "\n\n".join(parts[:-1] + [unsent] + parts[-1:])
    preptime.lap("message")
    return text


# ---- 交页画图、写消息的本体（2026-12-17 代码整理第三批块 3 从 App 上挪来）：不建 App 的工具也能调。
# App 上同名的方法（attach_sheet、attach_strips、attach_zooms、submission_message）留成薄壳，读盘的那几样在壳里取好传进来；
# scan、测试、rebuild.py 照旧调（或在实例上换）那几个方法。

def draw_sheet(picked, path, sheet_ids=None):
    """字帖（原 App.attach_sheet 的本体）：拼接时只给局部图漏掉的组补字帖。不读盘，只写 path 那几张（sheet.png、sheet-2.png…）。
    交回 (清单, 有没有排不进的组)。"""
    manifest, shown = [], set()
    candidates = picked if sheet_ids is None else [(gid, ss) for gid, ss in picked if gid in sheet_ids]
    limit = inksheet.MAX_SHEETS if sheet_ids is None else 1
    for k, (ids, im) in enumerate(inksheet.sheet_pages(candidates, limit), 1):
        dest = inksheet.sheet_path(path, k)
        im.save(dest)
        manifest.append({"file": dest.name, "groups": ids})
        shown.update(ids)
    return manifest, len(shown) < len(candidates)


def draw_strips(meta, page, directory, crop, size, base, blank):
    """对号条（原 App.attach_strips 的本体，说明见那里）。base：不收参数、交回这一页 (底图高度, 底图字节) 的函数——
    原来是有要画的组才取底图（App.page_base 会写 data/cache），出错和画图出错一起被吞掉，所以收函数、在原来那一刻调；
    blank：是不是空白本子（调用方取好的值）。size 是 None 时照旧打开 directory/"crop.jpg" 量。
    只写 directory 里的对号条图，往 meta 加 label_strips、label_strip_overflow。"""
    groups = meta.get("groups") or []
    by_id = {g.get("id"): g for g in groups}
    labels = [by_id[k] for k in label_strips.missing_everywhere(meta) if k in by_id and not pages.fully_erased(by_id[k])]
    if not labels:
        return
    try:
        if size is None:
            with Image.open(directory / "crop.jpg") as src:
                size = src.size
        main = dict(crop, w=size[0], h=size[1])
        sp = label_strips.plan(page, labels, main, stitch=bool(meta.get("stitch")))
        base_h, bg = base()
        sheets = label_strips.render(sp, directory, page, base_h, bg, blank)
    except Exception as e:  # noqa: BLE001 - 画不出来就不附对号条，这些组照旧在消息里列出
        print(f"[对号条] 没画成：{e}")
        return
    meta["label_strips"] = sheets
    meta["label_strip_overflow"] = sp["overflow"]


def draw_zooms(meta, page, directory, since, first, base, blank, aside=()):
    """放大图（原 App.attach_zooms 的本体）。since、first：这个对话这一页的起算时刻（App.page_baselines 里这一页的那一对，
    调用方取好）；base：不收参数、交回 (底图高度, 底图字节) 的函数（原来是挑到了要放大的组才取底图，所以收函数、在原来那一刻调）；
    blank：是不是空白本子（调用方取好的值）；aside：贴着印刷字的组（按主图判的，见 save_submission），放大图上也不标、算没标上。
    只写 directory 里的 zoom.png、zoom-2.png，交回清单。"""
    groups = meta.get("groups") or []
    mine = pages.sent_groups(groups, page)

    def fresh(g):
        return first is False and (g.get("t0") or 0) > since

    def old_mark(g):
        # 早先画的红色下划线、长线常常一直标着「还要回答」（没有蓝字指着它）。在一页真实的纸上，这样几条线散在各处，
        # 把放大的范围拉成了大半页（2026-11-25 只读地验过）。这个对话看过的旧记号不再拉放大图；新画的、第一次交的照算。
        return first is False and not fresh(g) and inksheet.mark_only(mine.get(g["id"]) or [])

    omit = {r["group"] for r in meta.get("paragraphs", []) if not r["keep"]}
    important = [g for g in groups if g["id"] not in omit and (fresh(g) or (prompt.asking(g) and not old_mark(g)))]
    if not important:
        return []
    ranked = inksheet.priority(important, mine)
    if not ranked:
        return []
    base_h, bg = base()
    paper = pages.paper_rect(page, base_h, blank=blank)
    visible = [g for g in groups if g["id"] in mine]
    boxes = {g["id"]: g["bbox"] for g in visible}
    manifest = []
    blocks = inksheet.zoom_blocks(ranked, boxes, paper, meta["crop"]["scale"])
    views = [(clip, scale, None) for clip, scale in islice(blocks, 2)]
    with pages.shared_views(page, base_h, bg, blank, views, submission_ink=False) as shared:
        for k, (clip, scale, _) in enumerate(views):
            labels = [g for g in visible if pages.box_dist(g["bbox"], clip) == 0 and (not meta.get("only") or g.get("inSel"))]
            marks = [v for v in meta.get("verdicts") or [] if v.get("bbox") and pages.box_dist(v["bbox"], clip) == 0]
            name = "zoom-2.png" if manifest else "zoom.png"
            missing = pages.render_page(page, str(directory / name), base_h, bg, labels + marks, scale, clip,
                                        blank=blank, zoom=True, prepared=shared[k], aside=aside)
            manifest.append({"file": name, "clip": clip, "scale": scale, "groups": [g["id"] for g in labels], "label_missing": missing})
    return manifest


def message_text(meta, d, label, book_text, src, lang):
    """交给 AI 的消息（原 App.submission_message 的本体）：按 d 里实有的字帖、放大图、对号条列图，交给 prompt.build_message。
    label：这一页在消息里怎么称呼（App.page_label）；src：文档页的 (原文件路径, PDF 页码) 或 None；lang：收消息的对话的语言。
    只看 d 里有哪些文件，不读别的。"""
    paths = {"crop": str(d / "crop.jpg")}
    files = (inksheet.sheet_path(d / "sheet.png", k) for k in range(1, inksheet.MAX_SHEETS + 1))
    paths["sheets"] = [str(p) for p in files if p.is_file()]
    paths["zooms"] = [str(d / z["file"]) for z in meta.get("zooms", [])]
    strips = (s.get("file") for s in meta.get("label_strips") or [] if isinstance(s, dict))
    paths["strips"] = [str(d / f) for f in strips if f in label_strips.FILES and (d / f).is_file()]
    return prompt.build_message(meta, paths, label, book_text, meta["id"], meta["snapshot"], src=src, lang=lang)


def note_len(text):
    """一段话按「字」数有多长：汉字、全角算 1，别的算半个（NOTE_MAX 的算法）。"""
    return sum(1 if unicodedata.east_asian_width(c) in "WF" else 0.5 for c in str(text))


def item_problem(obj, lang="zh"):
    """Claude 写回的一条批注 clean_item 不收时，为什么不收（给 Claude 看的一句话）。lang：写回的那个对话的语言（App.ai_lang）。"""
    if not isinstance(obj, dict):
        return say("PROBLEM_NOT_ITEM", lang)
    t = obj.get("type")
    if t not in ITEM_TYPES:
        return say("PROBLEM_TYPE", lang).format(t=t)
    has_text = isinstance(obj.get("text"), str) and obj["text"].strip()
    if t in ("read", "note", "question", "write", "suggest", "insert", "number", "label", "node", "cross", "wavy", "strike") and not has_text:
        return prompt.text("MISSING_TEXT", lang).get(t, say("PROBLEM_TEXT", lang))
    if t == "link":
        return say("PROBLEM_LINK", lang)
    if t == "group":
        return say("PROBLEM_GROUP", lang)
    if t == "result":
        return say("PROBLEM_RESULT", lang)
    if t == "formula":
        return say("PROBLEM_FORMULA", lang)
    if t == "sketch":
        return say("PROBLEM_SKETCH", lang)
    if t == "figure":
        return say("PROBLEM_FIGURE", lang)
    return say("PROBLEM_OTHER", lang)


def _anchor_of(it):
    return str(it.get("anchor") or "").strip().lower()


def settle_items(raw, lang="zh"):
    """Claude 一次写回的几条批注：逐条校验（clean_item），再按规则把关（2026-11-16 规则瘦身 B 组，原来只写在固定说明里）：
    ① note、question 写长了（超过 NOTE_MAX 字）：当长回答，收成圈号卡片（type 改成 write，anchor、box 不变；没有 q 就没有，不编）；
    ② write 的 anchor 写成 end：当成没指明答哪道红笔问题（去掉 anchor；照不照收、算不算答了哪道，由 bridge_reply 里
       App.which_answers 数这一页还没答的定，2026-12-16 起）；
       另画 number 去配圈号：只处理认得准的——这一次里有长回答，而且每一条 number 都指着某条长回答的同一处（同一个 anchor、
       同一个 box，或写 end、什么都没指）；有一条 number 指着别处（像是给步骤排顺序），就都不动；
    ③ 不收的（cross、wavy、strike 没带理由等）：这一条退回，说明第几条、缺什么；同一次的别的照写。
    返回（[(第几条, 批注)], [告诉 Claude 的话]）；第几条从 1 数，按 Claude 给的顺序。lang：写回的那个对话的语言（App.ai_lang）。"""
    kept, notes = [], []
    for k, obj in enumerate(raw if isinstance(raw, list) else [], 1):
        t = obj.get("type") if isinstance(obj, dict) else None
        if t in ("note", "question") and isinstance(obj.get("text"), str) and note_len(obj["text"].strip()) > NOTE_MAX:
            it = clean_item(dict(obj, type="write"))
            if it:
                if _anchor_of(it) == "end":  # 短批注没有「页末」：当成没指明，不再另报一句
                    del it["anchor"]
                where = (say("WHERE_ANCHOR", lang).format(a=it['anchor']) if it.get("anchor")
                         else say("WHERE_BOX", lang) if "box" in it else say("WHERE_LAST", lang))
                # 中文按「字」报；英文按字母报（拉丁字母算半个字，字母数 = 字数 × 2；工具说明里的「约 40 字」英文也写成约 80 个字母）
                scale = 2 if lang == "en" else 1
                notes.append(prompt.text("REPLY_LONG_NOTE", lang).format(k=k, type=t, n=round(note_len(obj["text"].strip()) * scale),
                                                                          max=NOTE_MAX * scale, where=where))
                kept.append((k, it))
                continue
        it = clean_item(obj)
        if it is None:
            notes.append(prompt.text("REPLY_REJECTED", lang).format(k=k, type=f" {t} " if t in ITEM_TYPES else " ", why=item_problem(obj, lang)))
            continue
        kept.append((k, it))
    writes = [it for _, it in kept if it["type"] == "write" and "card" not in it]
    for k, it in kept:
        if it in writes and _anchor_of(it) == "end":
            del it["anchor"]
            notes.append(prompt.text("REPLY_END_WRITE", lang).format(k=k))
    if writes:
        spots = {("a", _anchor_of(w)) for w in writes if _anchor_of(w)} | {("b", tuple(w["box"])) for w in writes if "box" in w}
        nums = [(k, it) for k, it in kept if it["type"] == "number"]

        def at_write(it):
            if "box" in it:
                return ("b", tuple(it["box"])) in spots
            a = _anchor_of(it)
            return a in ("", "end") or ("a", a) in spots
        if nums and all(at_write(it) for _, it in nums):
            for k, it in nums:
                kept.remove((k, it))
                notes.append(prompt.text("REPLY_NUMBER_DROPPED", lang).format(k=k))
    return kept, notes


# -- 这条回答答了哪道（2026-12-16，send-c）：只在服务这一处判（bridge_reply 里的 App.unknown_group_refs、App.which_answers），
#    平板不再自己数。下面几样照平板怎么按组号找笔迹写（app.js refIds、groupOf、buildItem），服务据此数「还没答的」红笔问题。
GROUP_REF = re.compile(r"g?\d+(?::\d+)?")  # 像组号的：g3、3、g3:2（大小写不论）；end、空的、别的字不是组号
GROUPS_SHOWN = 20  # 组号不存在时，回话里最多列这一页的这么多个组号（暂定）


def group_key(v):
    """一个组号引用照平板的规矩写成组表里的键（app.js refIds：去空白、小写，纯数字补成 g+数字）。不像组号的返回 None。"""
    k = str(v).strip().lower() if isinstance(v, (str, int)) and not isinstance(v, bool) else ""
    if not GROUP_REF.fullmatch(k):
        return None
    return "g" + k if k.isdigit() else k


def card_write(it):
    """回应卡片上的红字、卡片上请的重写：平板接在卡片下面（app.js appendToCard），不按 anchor 落到纸上。"""
    return it.get("type") == "write" and any(k in it for k in ("card", "cid", "redo"))


def group_refs(it):
    """这一条批注里平板会按这次回写的组表去找的组号引用：[(字段, 原值)]。哪些字段在什么类型里是组号（照 app.js 查的）：
    anchor——result 的是 s 编号，不算；arrow、link 只看 from、to，group 只看 anchors（buildItem、buildMap 不拿 anchor 找）；
    带 box 的平板按 box 放、不看 anchor（resolveRef、refIds）；回应卡片、重写的 write 接在卡片下面，不看 anchor；
    arrow、link 的 from、to；group 的 anchors；node 的 links（groupOf，找不到的那条连线不画；算组号是暂定）。
    end、空的、不像组号的字不算组号（平板当没指着哪一组）。sketch 的 nodes、edges、groups 是示意图自己的结构，不是这一页的组。"""
    t = it.get("type")
    refs = []
    if t not in ("result", "arrow", "link", "group") and "box" not in it and not card_write(it):
        refs.append(("anchor", it.get("anchor")))
    if t in ("arrow", "link"):
        refs += [("from", it.get("from")), ("to", it.get("to"))]
    if t == "group":
        refs += [("anchors", v) for v in it.get("anchors") or ()]
    if t == "node":
        refs += [("links", v) for v in it.get("links") or ()]
    return [(f, v) for f, v in refs if group_key(v)]


def ref_ids(v, groups, gx, have):
    """平板 refIds：组号 v 在组表（groups 是有框的组，gx 是每组的笔号）里那一组的笔号，只留这一页上有的（have，擦掉的也算）。"""
    k = group_key(v)
    if not k or k not in groups:
        return set()
    return {x for x in (gx.get(k) or {}).get("ids") or () if x in have}


def tablet_on(it, groups, gx, have):
    """平板把这一条落到纸上时记进 on、on2 的笔号（app.js buildItem），和平板 answeredIds、服务 answer_cover 一样算「指着」：
    读法、回报不进纸上的蓝字；示意图、图、公式落下时去掉 on；回应卡片、重写接在卡片下面；箭头、连线是 from、to；分组是 anchors；
    别的是 anchor（带 box 的不算）；write 另加服务交来的 answersRed（这一页只剩这一道没答时由 App.which_answers 加）。
    groups、gx：那一次回写的组表（line_anchors 给的）；have：这一页现在有的笔号。"""
    t = it.get("type")
    if t in ("read", "result", "sketch", "figure", "formula") or card_write(it) or it.get("full") or it.get("echo"):
        return set()
    if t in ("arrow", "link"):
        return ref_ids(it.get("from"), groups, gx, have) | ref_ids(it.get("to"), groups, gx, have)
    if t == "group":
        return {x for v in it.get("anchors") or () for x in ref_ids(v, groups, gx, have)}
    out = set() if "box" in it else ref_ids(it.get("anchor"), groups, gx, have)
    if t == "write" and it.get("answersRed"):
        out |= ref_ids(it["answersRed"], groups, gx, have)
    return out


def about_item(note, k):
    """回话里的这一句说的是不是第 k 条（中文「第 k 条」、英文「Item k」开头；第 1 条不算到第 10 条上）。"""
    return re.match(rf"(?:第 {k} 条|Item {k})(?!\d)", note) is not None


def group_order(gid):
    """组号按数排（g2 在 g10 前面）；不是 g+数字的排在后面。"""
    return (0, int(gid[1:])) if gid[1:].isdigit() else (1, gid)


def card_no(v):
    """write 的 card：长回答卡片的圈号，正整数（数字或数字串）；别的返回 None。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, str) and v.strip().isdigit():
        v = int(v.strip())
    return v if isinstance(v, int) and v >= 1 else None


def is_badge(a):
    """纸上一个圈号的长回答，还没擦掉（和平板 app.js 的 isBadge 加上没有 erasedAt 一样：type 是 write、at 是两个数）。"""
    if not isinstance(a, dict) or a.get("type") != "write" or a.get("erasedAt"):
        return False
    at = a.get("at")
    return isinstance(at, list) and len(at) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in at)


def shown_items(items):
    """Claude 写回的这一批里有没有平板纸上看得见的（读法只在「Claude 读到了什么」里显示，不算）。"""
    return isinstance(items, list) and any(isinstance(it, dict) and it.get("type") != "read" for it in items)


# 复制本子、复制一页时带什么（2026-11-18 用户在弹窗里定的三种）：all 全部照样、noai 不带 AI 的蓝字、ink 只留黑笔
COPY_MODES = ("all", "noai", "ink")


def copy_page_data(page, mode):
    """复制出来的那一页的数据（page 是从文件读出来的一份，直接改它）。
    all：我写的黑笔红笔、AI 写回的一切（短批注、圈号和卡片连同卡片上的红字、摊开的、小蓝点、批改符号、图、公式、示意图）、
    「Claude 读到了什么」的读法、纸的大小和转向，照原来的。noai：再去掉 page.ai 里的一切和读法（卡片上的红字在卡片里，一起去掉），
    「交到了哪一笔为止」（lastSent，只管短批注上的红字什么时候收成卡片）也去掉。ink：再去掉我的红笔。
    擦掉的（erasedAt：笔迹、AI 的批注、卡片上的红字）都不带；版本号和最后写它的设备（rev、by）不带，新的一份从头算。"""
    if not isinstance(page, dict):
        page = {}
    out = {k: v for k, v in page.items() if k not in ("rev", "by")}
    strokes = [s for s in page.get("strokes") or [] if isinstance(s, dict) and not s.get("erasedAt")]
    if mode == "ink":
        strokes = [s for s in strokes if s.get("c") != "r"]
    out["strokes"] = strokes
    if mode == "all":
        ai = []
        for a in page.get("ai") or []:
            if not isinstance(a, dict) or a.get("erasedAt"):
                continue
            if isinstance(a.get("marks"), list):
                a["marks"] = [m for m in a["marks"] if isinstance(m, dict) and not m.get("erasedAt")]
            ai.append(a)
        out["ai"] = ai
        out["reads"] = page.get("reads") if isinstance(page.get("reads"), list) else []
    else:
        out["ai"], out["reads"] = [], []
        out.pop("lastSent", None)
    out.setdefault("v", 1)
    return out


def copy_pending(f, mode):
    """复制一页时，它还没落到纸上的 Claude 写回（待处理文件 f 里的）带不带：全部照样时带上写回的那几批（打开副本时一样落下）；
    只是记账的（卡片红字、✓/× 决定、几页一起交「交过了」）不带——那是原来那份交给对话的事，副本还没交过。别的两种都不带。"""
    if mode != "all" or not f.exists():
        return []
    try:
        entries = json.loads(read_whole(f))
    except (OSError, ValueError):
        return []
    return [e for e in entries if isinstance(e, dict) and isinstance(e.get("items"), list)] if isinstance(entries, list) else []


def attach_cards(page, items):
    """回应卡片上的红字的 write（带 card）：在这一页上找到那张卡片（圈号 card 的长回答），记下它的 id（cid，平板按它接）。
    圈号填得不对、这一页上没有、已经擦掉了：报错，告诉 Claude 怎么改（这次的批注一条都不写，免得回应落成别的样子）。"""
    for it in items:
        if it["type"] != "write" or "card" not in it:
            continue
        n = it["card"]
        if n is None:
            raise ValueError("write 的 card 要填长回答卡片的圈号（消息里「圈号 n 的卡片」的 n，正整数）")
        hit = [a for a in page.get("ai") or [] if isinstance(a, dict) and a.get("n") == n and pages.has_answer_card(a)]
        if not hit:
            raise ValueError(f"这一页上没有圈号 {n} 的长回答，接不上；card 填消息里「圈号 n 的卡片」的 n（整本消息另带 page）")
        if hit[-1].get("erasedAt") or hit[-1].get("dismissed"):
            raise ValueError(f"圈号 {n} 的长回答已经被用户擦掉了，不能接在它下面；要回应的话去掉 card，写成一条新的 write")
        it["cid"] = hit[-1].get("id")


def b64_of(data_url):
    if not isinstance(data_url, str) or "," not in data_url:
        return None
    return data_url.split(",", 1)[1]


# 按本机名查地址最多等多久（秒）。2026-12-08 GitHub 的 Mac 机器上这一步要等 35 秒，服务每回 /bridge/hello、
# /bridge/status 都要算平板地址，一慢就全拖住；等不到就只用出口网卡的地址（暂定 1 秒）
LAN_LOOKUP_TIMEOUT = 1.0
# 算出的地址记多久（秒）：这段时间里再问直接回上次的，不再查名字、不再开套接字（暂定 30 秒）
LAN_CACHE_SECONDS = 30
_lan_now = time.monotonic      # 量时间用它：测试里换成假的时钟，把时间往后拨
_LAN_LOCK = threading.Lock()   # 服务是多线程的：同一时刻只有一个在算，别的排队等着拿算好的
_LAN_CACHE = {}                # "at" 算好的时刻、"ips" 结果、"lookup" 还没回来的那次查名字（线程）、
                               # "miss_logged" 这一串没等到的已经记过日志


def lan_cache_clear():
    """忘掉记着的地址、还没回来的那次查名字和记没记过日志（测试用：每项从头算）。"""
    with _LAN_LOCK:
        _LAN_CACHE.clear()


def _host_lookup():
    """按本机名查地址，最多等 LAN_LOOKUP_TIMEOUT 秒。查到的地址列表；没等到回 None。
    查名字放在守护线程里，超时的不去杀，让它自己结束；它还没回来时下次不再起新的，直接当没等到（线程不会堆起来）。"""
    old = _LAN_CACHE.get("lookup")
    if old is not None and old.is_alive():
        return None
    box, done = {}, threading.Event()   # 每次查一个自己的盒子：晚回来的结果落不到后来那次里

    def run():
        try:
            box["ips"] = [info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
        except OSError:
            box["ips"] = []
        except Exception as e:  # noqa: BLE001 - 原样交回调用的那一边，和不限时的时候一样
            box["error"] = e
        finally:
            done.set()

    t = _LAN_CACHE["lookup"] = threading.Thread(target=run, name="lan-host-lookup", daemon=True)
    t.start()
    if not done.wait(LAN_LOOKUP_TIMEOUT):
        return None
    _LAN_CACHE.pop("lookup", None)
    if "error" in box:
        raise box["error"]
    return box["ips"]


def lan_ips():
    with _LAN_LOCK:
        if "ips" in _LAN_CACHE and _lan_now() - _LAN_CACHE["at"] < LAN_CACHE_SECONDS:
            return list(_LAN_CACHE["ips"])
        result = _lan_ips_now()
        _LAN_CACHE["at"], _LAN_CACHE["ips"] = _lan_now(), result
        return list(result)


def _lan_ips_now():
    ips = set()
    found = _host_lookup()
    if found is None:
        # 连着没等到只记第一次；哪次等到了，下次再没等到时再记（2026-12-09，暂定）。
        # 不写地址和电脑名（不打印内网地址和电脑名的规矩）
        if not _LAN_CACHE.get("miss_logged"):
            _LAN_CACHE["miss_logged"] = True
            print(f"[网络] 按本机名查地址超过 {LAN_LOOKUP_TIMEOUT:g} 秒，这次只用了出口网卡的地址", flush=True)
    else:
        _LAN_CACHE.pop("miss_logged", None)
        ips.update(found)
    route_ip = None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            route_ip = s.getsockname()[0]
    except OSError:
        pass
    if route_ip:
        ips.add(route_ip)
    # 198.18/15 是代理软件 TUN 网卡常用的地址段，平板连不上
    keep = [ip for ip in ips if not ip.startswith(("127.", "169.254.", "198.18.", "198.19.", "0."))]
    return sorted(keep, key=lambda ip: (ip != route_ip, ip.endswith(".1"), ip))


def local_name():
    """这台电脑在局域网里的名字（Windows 自带的 mDNS 会应答「电脑名.local」）；名字不是纯英文数字就不提供。"""
    host = socket.gethostname().split(".")[0].lower()
    return f"{host}.local" if host and all(c.isascii() and (c.isalnum() or c == "-") for c in host) else None


def qr_svg(text):
    if qrcode is None:
        return ""
    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    return img.to_string(encoding="unicode")


# ---------------------------------------------------------------- HTTP

# 压缩哪些回话：文字类的（页面、脚本、样式、JSON）。图片、字体本来就是压过的，不再压。
GZIP_TYPES = ("text/", "application/json", "application/javascript", "application/manifest+json", "image/svg+xml")
GZIP_MIN = 1024      # 比这还小的不压：省不了多少
GZIP_LEVEL = 5
STATIC_GZ = {}       # 静态文件压好的结果：路径 → (ETag, 压好的字节)，文件变了重压


def static_etag(f):
    """静态文件的版本记号：改动时间加大小。文件没变，浏览器带着它来问，回「没变」（304），不用重下。"""
    st = f.stat()
    return f'"{st.st_mtime_ns:x}-{st.st_size:x}"'


# 离线副本（「出门也能用」开着时平板登记的 Service Worker，2026-12-13 第四步第一批阶段 2a）：脚本的底子是 static/sw.js，
# 服务从根上（/sw.js，作用域 /）给出，里面填上版本号和要缓存的文件清单。版本号由 static/ 下所有文件的内容算出：
# 哪个文件一变，/sw.js 的字节就变，浏览器据此装上新的一版、删掉旧的缓存。文件的改动时间和大小都没变时不重读（SHELL_MEMO）
SHELL_SRC = "sw.js"
SHELL_MEMO = {"sig": None, "version": "", "files": []}
SHELL_LOCK = threading.Lock()


def shell_files():
    """离线副本要缓存的文件：static/ 下的每个文件（sw.js 自己除外），按 /static/ 下的地址；再加页面本身 /。"""
    out = []
    for f in sorted(STATIC.rglob("*")):
        rel = f.relative_to(STATIC).as_posix()
        if f.is_file() and static_rel_ok(rel):
            out.append((rel, f))
    return out


def shell_version():
    """(版本号, 要缓存的地址清单)。版本号是 static/ 下所有文件（连 sw.js 自己）的路径和内容的 sha256 取前 16 位。"""
    files = shell_files()
    sig = tuple((rel, static_etag(f)) for rel, f in files)
    with SHELL_LOCK:
        if SHELL_MEMO["sig"] != sig:
            h = hashlib.sha256()
            for rel, f in files:
                h.update(rel.encode("utf-8") + b"\0" + f.read_bytes() + b"\0")
            SHELL_MEMO.update(sig=sig, version=h.hexdigest()[:16],
                              files=["/"] + [f"/static/{rel}" for rel, _ in files if rel != SHELL_SRC])
        return SHELL_MEMO["version"], list(SHELL_MEMO["files"])


def shell_script():
    """/sw.js 的内容：static/sw.js 里的两个占位换成版本号和清单。"""
    version, files = shell_version()
    src = (STATIC / SHELL_SRC).read_text("utf-8")
    return (src.replace("'__INK_SHELL_VERSION__'", json.dumps(version))
               .replace("'__INK_SHELL_FILES__'", json.dumps(files))).encode("utf-8")


def etag_matches(header, etag):
    """If-None-Match 里有没有这个记号（按弱比较：不管 W/ 前缀）。"""
    want = etag.strip().removeprefix("W/")
    return any(part.strip().removeprefix("W/") in (want, "*") for part in (header or "").split(","))


# 转发程序（反向代理、隧道、CDN）加的请求头：带着它们的请求是别人经转发程序送进来的，来访地址才显得是 127.0.0.1。
# 2026-12-13 第四步第一批阶段 1 起，带任何一个都不当本机（见 Handler.is_local）。列的是 RFC 7239、nginx 和 Caddy、Traefik、
# Envoy 等常见配法、Cloudflare、Fastly、Akamai、IIS ARR、tailscale serve 会加的；前缀那几类整类都算（暂定）。
PROXY_HEADERS = frozenset(h.lower() for h in (
    "Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "X-Forwarded-Server", "X-Forwarded-Port",
    "X-Forwarded-Scheme", "X-Forwarded-Ssl", "X-Forwarded-Prefix", "X-Original-Forwarded-For", "X-Real-IP", "Via",
    "X-Client-IP", "True-Client-IP", "CF-Connecting-IP", "CF-Ray", "CF-Visitor", "CDN-Loop", "Fastly-Client-IP",
    "X-Cluster-Client-IP", "X-Envoy-External-Address", "X-Original-Host", "X-Original-URL", "X-ARR-ClientIP",
    "Tailscale-User-Login", "Tailscale-User-Name", "Tailscale-User-Profile-Pic", "Tailscale-Headers-Info",
    "Tailscale-App-Capabilities", "Tailscale-Funnel-Request"))
PROXY_PREFIXES = ("x-forwarded-", "tailscale-", "cf-")
# 跨源（「出门也能用」开着时，平板页面从页面地址或出门地址来）：只这些路径回跨源的头；/qr、/bridge/ 永远不回
CORS_ALLOW_HEADERS = "X-Device, X-Access, X-Client, X-Lang, Content-Type"  # app.js 的 api() 发的自定义头（2026-12-13 核过；X-Lang 12-14 加）
CORS_EXPOSE_HEADERS = "X-Page-Key, X-Page-Gen, X-Pending-Later, ETag, Content-Disposition"  # app.js 读前三个；后两个给离线副本、存 PDF


def cors_path(path):
    return path in ("/", "/index.html") or path.startswith(("/static/", "/api/"))


class Handler(BaseHTTPRequestHandler):
    server_version = "InkThink/0.2"
    # HTTP/1.1：一条连接上接着来好几次请求。默认的 1.0 每个请求都重新建连接，在家里的局域网感觉不出来，
    # 远程（2026-11-21 用户从外面经中转连回家，一来一回约 0.75 秒）每个文件、每次翻页都多等一个来回。
    # 这样写的前提：每句回话都带 Content-Length（都经 send_bytes），请求体都读完（_drain）。
    protocol_version = "HTTP/1.1"
    timeout = 120  # 连接闲着这么久没有下一个请求就关掉，不让线程一直占着
    app: App = None

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_PUT(self):
        self.route("PUT")

    def do_OPTIONS(self):
        """跨源的预检：只在「出门也能用」开着时、只对 /api/ 下的路径、只对页面地址和出门地址这两个来源放行。
        没开时和以前一样回 501（以前没有这个方法，BaseHTTPRequestHandler 就是这样回的）。"""
        allowed = self.app.away_origins() if self.app else ()
        if not allowed:
            self.send_error(501, "Unsupported method (%r)" % self.command)
            return
        self._body_read = False
        origin = (self.headers.get("Origin") or "").strip().lower()
        if not (urlparse(self.path).path.startswith("/api/") and origin in allowed):
            try:
                return self.send_json({"error": "不认这个来源"}, 403)
            except ClientGone:
                return
        self._drain()
        try:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT")
            self.send_header("Access-Control-Allow-Headers", CORS_ALLOW_HEADERS)
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            self.end_headers()  # 来源、Vary 在 end_headers 里加
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def end_headers(self):
        self._cors_headers()
        super().end_headers()

    def _cors_headers(self):
        """「出门也能用」开着时，平板页面、静态文件、/api/ 的每句回话（包括 304、401、409、410 这些）都带 Vary: Origin，
        来源正好是页面地址或出门地址时再带 Access-Control-Allow-Origin。别的来源不带；不用 cookie，不回 Allow-Credentials。"""
        allowed = self.app.away_origins() if self.app else ()
        path = getattr(self, "path", None)
        if not allowed or not path or not cors_path(urlparse(path).path):
            return
        self.send_header("Vary", "Origin")
        headers = getattr(self, "headers", None)
        origin = ((headers.get("Origin") if headers else None) or "").strip().lower()
        if origin in allowed:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Expose-Headers", CORS_EXPOSE_HEADERS)

    @property
    def is_local(self):
        """是不是从这台电脑上直接来的。只看来访地址不够：别人在电脑上套了转发程序（nginx、Caddy、tailscale serve、
        隧道……）时，外面来的请求经它转一手，来访地址就成了 127.0.0.1；nginx 缺省还把 Host 改写成本机名，same_site() 也挡不住，
        二维码页（带访问码）和 /bridge/ 就漏出去了。转发程序一般会加上 PROXY_HEADERS 里的头，带着任何一个都不当本机
        （2026-12-13 第四步第一批阶段 1）。走 WSL 令牌那条路的 /bridge/ 照旧由令牌管。
        另一道：请求行是 HTTP/1.0（或更老）的也不当本机。挡的是 nginx 缺省配法：proxy_http_version 缺省 1.0、不加 X-Forwarded-For、
        Host 改写成 $proxy_host（本机名）。我们自己的客户端（插件、mcp_server.py、launch.py、浏览器）都发 HTTP/1.1（2026-12-13 核过）。
        还是挡不住的：配成 HTTP/1.1 又什么头都不加的转发程序——手册里写明别套转发程序。"""
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return False
        if getattr(self, "request_version", "HTTP/1.1") in ("HTTP/1.0", "HTTP/0.9"):
            return False
        headers = getattr(self, "headers", None)  # 请求头还没读进来（比如测试里直接造的 Handler）时只看地址
        return not any(k.lower() in PROXY_HEADERS or k.lower().startswith(PROXY_PREFIXES) for k in (headers or {}).keys())

    def same_site(self):
        """本机管理接口（/bridge/、/qr）只认直接发来的请求：Host 必须是本机地址（挡 DNS 重绑定）；
        浏览器标明是别的网站发起的（Origin 对不上，或 Sec-Fetch-Site 是跨站）不收。插件不带这些头，照常通过。"""
        host = (self.headers.get("Host") or "").strip().lower()
        name = host if host.endswith("]") else host.rsplit(":", 1)[0]
        if name.strip("[]") not in ("127.0.0.1", "localhost", "::1"):
            return False
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc.lower() != host:
            return False
        return (self.headers.get("Sec-Fetch-Site") or "same-origin").lower() in ("same-origin", "none")

    def route(self, method):
        self._body_read = False  # 这一次请求的请求体读了没有（一条连接上可以接着来好几次请求）
        self._json = None  # 这一次请求读出的请求体（read_json）：一条连接上的下一次请求不能用上一次的
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        path = u.path
        err = lambda e: self.ai_error(e, path, q)  # noqa: E731  回给 AI 的报错按那个对话的语言
        if isinstance(getattr(self, "app", None), App):
            self.app.changed(reset=True)  # 这次请求还没动过状态（App.mark_changed；一条连接上的下一次请求不接着上一次的）
        try:
            if method == "GET" and path in ("/", "/index.html"):
                return self.static("index.html")
            if method == "GET" and path.startswith("/static/"):
                return self.static(path[len("/static/"):])
            if method == "GET" and path == "/sw.js":
                return self.shell_worker()
            if (path == "/qr" or path.startswith("/bridge/")) and self.is_local and not self.same_site():
                return self.send_json({"error": err("只能从这台电脑上的草稿纸页面或插件访问")}, 403)
            if method == "GET" and path == "/qr":
                return self.qr_page()
            if method == "GET" and path == "/favicon.ico":
                return self.send_bytes(b"", "image/x-icon", 204)
            if path.startswith("/bridge/"):
                if not self.is_local and not self.app.allows_wsl(self.client_address[0], self.headers.get("X-Bridge-Token", "")):
                    return self.send_json({"error": err("只能从本机访问")}, 403)
                fn = BRIDGE.get((method, path))
                if fn:
                    return fn(self, q)
            if path.startswith("/api/"):
                # 设备令牌（配对后）或访问码，放在请求头里；只读的图片请求（<img> 发不了请求头）也可以放在地址的 d= / k= 里
                dev = self.headers.get("X-Device", "") or (q.get("d", "") if method == "GET" else "")
                given = self.headers.get("X-Access", "") or (q.get("k", "") if method == "GET" else "")
                ok = (dev and self.app.device_ok(dev, self.client_address[0])) or (given and secrets.compare_digest(given, self.app.code))
                if not ok:
                    return self.send_json({"error": "访问码不对"}, 401)
                fn = API.get((method, path))
                if fn:
                    # X-Lang：这台平板选的语言（app.js 的 api() 每次都带，2026-12-14）。这次请求里拼给 AI 的话（交页、重写、卡片的回答、
                    # 撤回……）第 3 级按它，几台平板时不看哪台最后来等事件（App.tablet_said）
                    self.app._req.device = (self.headers.get("X-Device") or self.client_address[0], self.headers.get("X-Client", "")[:40])
                    with self.app.tablet_said(self.headers.get("X-Lang", "")):
                        return fn(self, q)
            self.send_json({"error": "not found"}, 404)
        except ClientGone:
            pass
        except Exception as e:  # noqa: BLE001 - 服务自己写的报错照说；别的打印出来，返回 500（Handler.fail）
            try:
                self.fail(e, path, q)
            except (ClientGone, OSError):
                pass

    # 服务自己写的几类报错：（类，状态码，回话里另带的）。按先后认：OnceGone、TargetGone、TargetUnset 是 ValueError 的子类
    FAIL_KINDS = ((KeyError, 404, {}), (Conflict, 409, {"conflict": True}),
                  (BookChanged, 410, {"pageGone": True, "bookChanged": True}), (PageGone, 410, {"pageGone": True}),
                  (OnceGone, 410, {"onceGone": True}), (TargetGone, 410, {}), (TargetUnset, 410, {"pick": True}),
                  (ValueError, 400, {}))

    def fail(self, e, path, q):
        """route 的统一出错口：一次请求出了错，回什么。

        平板的 /api/* 和本机管理页用的 /bridge/ 接口（BRIDGE_HUMAN）照旧：服务自己写的几类（FAIL_KINDS）照原话回，别的打印 traceback、
        回 500「服务器出错：原文」。接 AI 的 /bridge/*（和 ai_error 同一个条件）按约定（2026-12-15，修工具回话那批）：
        - 不是服务自己写的话（said 认不出：库、系统抛的，或者 ValueError、KeyError 里是库的原话）一律回 500 和一句固定的话（带编号），
          带 unsure；原文和 traceback 只进日志（error_ref）。
        - 服务自己写的照原话（按那个对话的语言），这次请求已经动了状态以后才抛的（App.mark_changed）另带 unsure。"""
        err = lambda m: self.ai_error(m, path, q)  # noqa: E731
        status, extra = next(((st, dict(x)) for cls, st, x in self.FAIL_KINDS if isinstance(e, cls)), (500, {}))
        if isinstance(e, TargetGone):
            extra = {"gone": e.label}
        if not path.startswith("/bridge/") or path in BRIDGE_HUMAN:
            if status == 500:
                traceback.print_exception(type(e), e, e.__traceback__)
                return self.send_json({"error": err(f"服务器出错：{e}")}, 500)
            return self.send_json({"error": err(str(e).strip("'\"") if isinstance(e, KeyError) else str(e)), **extra}, status)
        text = said(e) if status != 500 else None
        if text is None:
            ref = error_ref(e, f"{self.command} {path}")
            return self.send_json({"error": err(SERVER_UNEXPECTED.format(ref=ref)), "unsure": True}, 500)
        body = {"error": err(text), **extra}
        if isinstance(getattr(self, "app", None), App) and self.app.changed():
            body["unsure"] = True
        self.send_json(body, status)

    def _write(self, data):
        try:
            self.wfile.write(data)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError) as e:
            raise ClientGone() from e

    def _drain(self):
        """请求体还没读就要回话时（不支持的文件、没有的地址、访问码不对……）先把它读掉。
        不读就回的话，Windows 上客户端常常收不到这句回话，只看到「连接中断」。太大的只读前 64 MB。"""
        if self._body_read:
            return
        self._body_read = True
        try:
            total = int(self.headers.get("Content-Length") or 0)
            left = min(total, 64 * 1024 * 1024)
            if total > left or self.headers.get("Transfer-Encoding"):
                self.close_connection = True  # 请求体没法读干净：这条连接回完话就关，不接着用
            while left > 0:
                chunk = self.rfile.read(min(left, 65536))
                if not chunk:
                    break
                left -= len(chunk)
        except (ValueError, OSError):
            self.close_connection = True

    def accepts_gzip(self):
        return "gzip" in (self.headers.get("Accept-Encoding") or "").lower()

    def send_bytes(self, data, ctype, status=200, headers=None):
        self._drain()
        headers = dict(headers or {})
        # 文字类的回话，客户端说能解压就压了再发（页面脚本、本子和笔迹的 JSON 能小七八成）
        if ("Content-Encoding" not in headers and len(data) >= GZIP_MIN and ctype.startswith(GZIP_TYPES)
                and self.accepts_gzip()):
            data = gzip.compress(data, GZIP_LEVEL)
            headers.update({"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError) as e:
            raise ClientGone() from e
        self._write(data)

    def send_not_modified(self, headers):
        """回「没变」（304）：没有正文，浏览器接着用它存着的那一份。"""
        self._drain()
        try:
            self.send_response(304)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError) as e:
            raise ClientGone() from e

    def send_json(self, obj, status=200, headers=None):
        body = obj if isinstance(obj, (bytes, str)) else json.dumps(obj, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_bytes(body, "application/json; charset=utf-8", status, {"Cache-Control": "no-store", **(headers or {})})

    def read_body(self, limit):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError(f"请求太大（{n // 1024 // 1024} MB）")
        self._body_read = True
        return self.rfile.read(n) if n else b""

    def read_json(self, limit=1024 * 1024):
        body = self.read_body(limit)
        try:
            req = json.loads(body) if body else {}
        except ValueError:  # 解析器的原话（Expecting value: line 1 column 1…）不往外说
            raise ValueError("请求的内容不是合法的 JSON") from None
        self._json = req  # 这次请求的请求体：/bridge/* 出错时据此认是哪个对话，报错按它的语言（Handler.ai_error）
        return req

    def bridge_lang(self, q):
        """这次 /bridge/* 请求是给哪个对话的、那个对话的语言：请求体或地址里的 sid；等卡片回答的几个接口只带卡片编号，
        按卡片记着的对话。都没有按 App.ai_lang(None)（config、平板）。"""
        req = getattr(self, "_json", None)
        req = req if isinstance(req, dict) else {}
        sid = req.get("sid") or q.get("sid")
        if not sid and req.get("id"):
            b, cid = self.app.bridge, str(req.get("id"))
            c = b.confirms.get(cid) or b.asks.get(cid) or {}
            sid = c.get("sid")
        return self.app.ai_lang(str(sid) if sid else None)

    def ai_error(self, msg, path, q):
        """回给 AI 的报错（/bridge/* 里接 AI 的那些接口）按那个对话的语言换（bridge_error）；平板的 /api/*、本机管理页用的
        /bridge/ 接口（BRIDGE_HUMAN）照旧中文。查语言出了错也照中文。"""
        if not path.startswith("/bridge/") or path in BRIDGE_HUMAN:
            return msg
        try:
            return bridge_error(msg, self.bridge_lang(q))
        except Exception:  # noqa: BLE001 - 换不成就照原话
            return msg

    def static(self, rel):
        if not static_rel_ok(rel):
            return self.send_json({"error": "not found"}, 404)
        f = (STATIC / rel).resolve()
        if STATIC.resolve() not in f.parents or not f.is_file():
            return self.send_json({"error": "not found"}, 404)
        # 字体不会变，让浏览器一直存着。别的文件每次都来问一声（no-cache），带着版本记号：没变就回 304，不重下
        # （以前没有记号，每次打开页面都把一兆左右的脚本和样式整个重下一遍）。
        cache = "public, max-age=31536000, immutable" if f.suffix == ".woff2" else "no-cache"
        etag = static_etag(f)
        ctype = CONTENT_TYPES.get(f.suffix, "application/octet-stream")
        headers = {"Cache-Control": cache, "ETag": etag}
        zipped = ctype.startswith(GZIP_TYPES) and self.accepts_gzip()
        if ctype.startswith(GZIP_TYPES):
            headers["Vary"] = "Accept-Encoding"
        if etag_matches(self.headers.get("If-None-Match"), etag):
            return self.send_not_modified(headers)
        data = f.read_bytes()
        if zipped and len(data) >= GZIP_MIN:
            kept = STATIC_GZ.get(f)
            if not kept or kept[0] != etag:
                kept = STATIC_GZ[f] = (etag, gzip.compress(data, GZIP_LEVEL))
            data, headers["Content-Encoding"] = kept[1], "gzip"
        self.send_bytes(data, ctype, 200, headers)

    def shell_worker(self):
        """离线副本的脚本（/sw.js）。只在「出门也能用」开着时给；没开时 404，哪个地址都登记不上（平板那边也不去登记）。
        每次都来问（no-cache），不按 ETag 回 304：浏览器查新版时本来就绕过它自己的缓存，脚本又小。"""
        if not self.app.away_origins():
            return self.send_json({"error": "not found"}, 404)
        self.send_bytes(shell_script(), CONTENT_TYPES[".js"], 200, {"Cache-Control": "no-cache"})

    def qr_page(self):
        if not self.is_local:
            return self.send_json({"error": "只能在电脑本机打开"}, 403)
        app = self.app
        blocks = []
        for n, ip in enumerate(lan_ips()):
            url = f"http://{ip}:{app.port}/?k={app.code}"
            hint = "先试这个（这次的 IP 地址）" if n == 0 else "上一个打不开再试"
            blocks.append(f'<div class="b"><div class="q">{qr_svg(url)}</div><p><b>{hint}</b><br><code>{url}</code></p></div>')
        stable = app.stable_url()
        if stable:
            blocks.append(f'<div class="b"><div class="q">{qr_svg(stable)}</div><p><b>固定地址：换了网络、IP 变了也能用</b><br>'
                          f'<code>{stable}</code><br><span style="color:#777">有的网络屏蔽这种地址，打不开就用左边的</span></p></div>')
        names = "、".join(s["label"] for s in app.bridge.alive()) or "（还没有。在 AI 对话里装好草稿纸插件或接上 MCP 后，打开的对话会出现在这里）"
        # 「出门也能用」开着时（2026-12-13 第四步第一批阶段 1，说法暂定）：最上面是页面地址的二维码，局域网的几块留在下面；
        # 「要连同一个 Wi-Fi」挪到局域网那几块的说明里；多一个「让平板清掉离线副本」的钮。没开时这一页和以前一字不差。
        away = app.away_info()
        if away:
            page = f"{away['page']}/?k={app.code}"
            lead = f"<p>已连上的对话：{escape_html(names)}</p>"
            top = (f'<div class="b"><div class="q">{qr_svg(page)}</div><p><b>固定地址（HTTPS）：在家和出门都用这个</b><br>'
                   f'<code>{escape_html(page)}</code></p></div>\n'
                   '<p style="color:#555">局域网地址（HTTP，平板和这台电脑要连同一个 Wi-Fi）：换用上面的地址后就不需要了</p>\n')
            reset = (" <button onclick=\"act('/bridge/offline-reset','清掉平板上离线存的页？平板下次连上电脑时会清掉，"
                     "再从电脑上重新下载；还没存上的字不受影响。')\">清掉平板上离线存的页</button>")
        else:
            lead = f"<p>平板和这台电脑要连同一个 Wi-Fi。已连上的对话：{escape_html(names)}</p>"
            top = reset = ""
        html = f"""<!doctype html><meta charset="utf-8"><title>ThinkPaper 连接平板</title>
<style>body{{font:16px/1.5 "Microsoft YaHei",sans-serif;margin:32px;color:#222;background:#faf8f3}}
.b{{display:inline-block;margin:0 32px 24px 0;vertical-align:top}}.q svg{{width:260px;height:260px;background:#fff}}
h2,h3{{font-size:16px;font-weight:600}}code{{font-size:16px;user-select:all}}</style>
<h2>用平板扫码打开草稿纸</h2>
{lead}
{top}{''.join(blocks) or '<p>没找到局域网地址，检查电脑是否连着 Wi-Fi。</p>'}
<p style="color:#777">扫了打不开时：确认 Windows 防火墙已允许（见 inkthink\\README.md 的「出了问题」一节）；有些公共/校园 Wi-Fi 禁止设备互访，可改用电脑开的移动热点。</p>
<h3>设备与安全</h3>
<p style="color:#555">每台扫码设备都会获得独立授权。断开某台设备时会同时更换访问码；其他已连设备不受影响，新设备需重新扫码。</p>
<div id="devs">加载中…</div>
<p><button onclick="act('/bridge/code/rotate','换了访问码之后，新设备要扫新的二维码。确定换？')">更换访问码</button>
 <button onclick="act('/bridge/stop','停止草稿纸服务？平板会连不上，插件也不会自动重新启动；要再用就在对话里输入 /ink。')">停止服务</button>{reset}</p>
<script>
async function act(path, ask, body) {{
  if (!confirm(ask)) return;
  const r = await fetch(path, {{method: 'POST', headers: {{'Content-Type': 'application/json'}}, body: JSON.stringify(body || {{}})}});
  if (path === '/bridge/stop') {{ document.body.innerHTML = '<h2>服务已停止</h2><p>要再用，在 AI 对话里输入 /ink。</p>'; return; }}
  if (!r.ok) {{ alert((await r.json()).error || '无法完成操作'); return; }}
  location.reload();
}}
fetch('/bridge/devices').then(r => r.json()).then(d => {{
  const box = document.getElementById('devs');
  if (!d.devices.length) {{ box.textContent = '还没有设备配对过。'; return; }}
  const table = document.createElement('table');
  table.style.borderCollapse = 'collapse';
  for (const x of d.devices) {{
    const tr = table.insertRow();
    const cell = (text, css) => {{ const td = tr.insertCell(); td.style.cssText = css; td.textContent = text; }};
    cell(x.name, 'padding:4px 12px 4px 0;font-weight:bold');
    cell('配对于 ' + x.created.replace('T', ' '), 'padding:4px 12px;color:#555');
    cell(x.seen ? '最近 ' + x.seen.replace('T', ' ') + '，' + x.ip : '这次启动后还没连过', 'padding:4px 12px;color:#555');
    const b = document.createElement('button');
    b.textContent = '断开';
    b.onclick = () => act('/bridge/devices/revoke', '断开「' + x.name + '」？它需要重新扫码才能再用，访问码也会一起换。', {{id: x.id}});
    tr.insertCell().appendChild(b);
  }}
  box.textContent = '';
  box.appendChild(table);
}});
</script>
<p style="color:#777"><a href="?lang=zh">中文</a> / <a href="?lang=en">English</a></p>
<script src="/static/i18n.js"></script>"""
        self.send_bytes(html.encode("utf-8"), "text/html; charset=utf-8", 200, {"Cache-Control": "no-store"})


# -- 平板用的接口（需要访问码）

def pending_mark(entry):
    """待处理队列里一份的标记：按内容现算，不写进文件（存盘的样子不变）。同一份什么时候算都一样，平板拿它说「这一份落好了」。"""
    return hashlib.sha1(json.dumps(entry, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def content_of(page):
    """一页里用户和 AI 的内容，不算版本号和最后是谁写的：两份这样比下来一样，就是同一份。"""
    return {k: v for k, v in page.items() if k not in ("rev", "by")}


# 两边各加了东西时合在一起（2026-12-13 第四步第一批阶段 3，判法暂定）：页级字段里这几样是落下蓝字时会跟着变的，
# 服务器那份比平板的「多」时照服务器的（mg：第一条批注让出了批注栏；h：批注撑长了纸；lastSent：交到了哪一刻，取晚的）
_MERGE_TAKE_SERVER = ("mg", "h", "lastSent")
# answer_full（另一台点了「看全文」）只改原页上那条回答的这两样：多了 moved（全文挪去了哪），去掉 spread
_MOVED_ONLY = ("moved", "spread")


def _same_answer(a, b):
    """两台各落下的同一条回答（id 不同）：除了 id、落下的时刻 t 以外都一样（类型、字、位置、指着哪几笔……）。"""
    strip = lambda x: {k: v for k, v in x.items() if k not in ("id", "t")}  # noqa: E731
    return isinstance(a, dict) and isinstance(b, dict) and strip(a) == strip(b)


def merge_offline(cur, page):
    """服务器那份（cur，别处改过）和平板拿旧版本号补存的这份（page）能不能合在一起存：能的话返回合好的整页，判不清返回 None。
    能合的只有一种：服务器只多了 AI 的东西（另一台落下的蓝字、读法，看全文记下的去向），平板只多了用户新写的笔迹。
      - 两边都有的笔迹（按 id）逐条一样；服务器没有平板没有的笔迹（反过来分不清是那边删了还是这边加了）；
      - 两边都有的 ai 条目（按 id）逐条一样，或只差 answer_full 记下的 moved（服务器有、平板没有）；平板没有服务器没有的 ai；
        服务器多出的 ai 在平板那份里没有同一条回答的别的副本（_same_answer）；
      - 读法：平板那份的每一条服务器那份里都有、一模一样，服务器可以多（另一台落下回答时带来的读法）；
      - 页级字段（strokes、ai、reads、rev、by 以外的所有键，包括以后加的）一样；只有 _MERGE_TAKE_SERVER 那几样可以不一样，
        mg 只许服务器开、平板没开，h、lastSent 取大的。
    已知、带队定了留着（2026-12-13）：断网期间另一台撤销、打叉删掉的笔，平板那份里还有，看起来和平板新写的一样（没有底子分不清
    是那边删了还是这边加了），会被合回来。宁可多留字，用户再擦一次就行；照旧另存的话平板这边新写的字要去 data/conflicts 里找。
    合法：以服务器那份为底，笔迹换成平板这份（服务器的笔迹都在里面、内容一样，平板的先后照旧：新写的插在它在平板上的位置），
    ai、读法用服务器的。不改存盘格式：合出来的还是这几个键。"""
    if not isinstance(cur, dict) or not cur or not isinstance(page, dict):
        return None
    c_strokes, p_strokes = cur.get("strokes"), page.get("strokes")
    c_ai, p_ai = cur.get("ai") or [], page.get("ai") or []
    c_reads, p_reads = cur.get("reads") or [], page.get("reads") or []
    if not all(isinstance(x, list) for x in (c_strokes, p_strokes, c_ai, p_ai, c_reads, p_reads)):
        return None
    if not all(isinstance(s, dict) and s.get("id") for s in c_strokes + p_strokes + c_ai + p_ai):
        return None
    # 笔迹：服务器的每一笔平板都有、一模一样，先后一样；平板多出来的是新写的
    p_by_id = {s["id"]: s for s in p_strokes}
    if len(p_by_id) != len(p_strokes) or len({s["id"] for s in c_strokes}) != len(c_strokes):
        return None
    if any(p_by_id.get(s["id"]) != s for s in c_strokes):
        return None
    c_ids = {s["id"] for s in c_strokes}
    if [s["id"] for s in p_strokes if s["id"] in c_ids] != [s["id"] for s in c_strokes]:
        return None
    # ai：平板的每一条服务器都有；一样，或服务器那条只多了 moved（看全文）
    c_by_id = {a["id"]: a for a in c_ai}
    if len(c_by_id) != len(c_ai) or len({a["id"] for a in p_ai}) != len(p_ai):
        return None
    for a in p_ai:
        b = c_by_id.get(a["id"])
        if b is None:
            return None
        if b != a:
            rest = lambda x: {k: v for k, v in x.items() if k not in _MOVED_ONLY}  # noqa: E731
            if a.get("moved") or not isinstance(b.get("moved"), dict) or rest(a) != rest(b):
                return None
    p_ids = {a["id"] for a in p_ai}
    if [a["id"] for a in c_ai if a["id"] in p_ids] != [a["id"] for a in p_ai]:
        return None
    for b in c_ai:
        if b["id"] not in p_ids and any(_same_answer(a, b) for a in p_ai):
            return None
    # 读法：平板的是服务器的一部分（按先后）。put_page 本来就会把服务器上答过的卡片补回平板这份（apply_card_reviews），补过以后再比一次
    def within(reads):
        it = iter(c_reads)
        return all(any(r == x for x in it) for r in reads)
    if not within(p_reads):
        cards = [r for r in c_reads if isinstance(r, dict) and r.get("cardId") and (r.get("fix") or {}).get("id") == r["cardId"]]
        trial = {"reads": copy.deepcopy(p_reads)}
        if not cards:
            return None
        paragraphs.apply_card_reviews(trial, cards)
        if not within(trial["reads"]):
            return None
    # 页级字段
    skip = ("strokes", "ai", "reads", "rev", "by")
    merged = dict(cur)
    for k in (set(cur) | set(page)) - set(skip):
        cv, pv = cur.get(k), page.get(k)
        if cv == pv:
            continue
        if k not in _MERGE_TAKE_SERVER:
            return None
        if k == "mg" and cv is True and not pv:
            continue
        if k in ("h", "lastSent") and all(v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)) for v in (cv, pv)):
            merged[k] = max(v for v in (cv, pv) if v is not None)
            continue
        return None
    merged["strokes"] = p_strokes
    return merged


def api_config(h, q):
    out = {"pdf": fitz is not None, "dataId": h.app.data_id}
    away = h.app.away_info()
    if away:  # 「出门也能用」开着才带（2026-12-13）：没有这个键，平板就不登记离线副本
        out["away"] = away
        out["shell"] = shell_version()[0]  # 离线副本现在的版本号（阶段 2a）：这一版在平板上起不来过的，平板不再登记
    h.send_json(out)


def api_pair(h, q):
    """平板第一次用访问码打开：换一个只属于这台设备的令牌，之后都用它。"""
    dev_id, token = h.app.pair_device(str(h.read_json().get("name") or ""), h.client_address[0])
    h.send_json({"id": dev_id, "token": token})


# -- 本机才能用的管理接口（/bridge/ 下，只许本机访问）

def bridge_devices(h, q):
    h.send_json({"devices": h.app.device_list()})


def bridge_device_revoke(h, q):
    h.app.revoke_device(str(h.read_json().get("id") or ""))
    h.send_json({"ok": True})


def bridge_code_rotate(h, q):
    h.app.rotate_code()
    h.send_json({"ok": True})


def bridge_stop(h, q):
    """停止服务：记下是用户自己停的（插件不再自动拉起，直到下次 /ink 或 start.bat），回完话再停。"""
    (h.app.data / "stopped.flag").write_text(datetime.now().isoformat(timespec="seconds"), "utf-8")
    h.send_json({"ok": True})
    print("[停止] 用户停止了服务", flush=True)
    for srv in {h.server, *h.app.servers}:  # 开了 HTTPS 时两个端口一起停，不管是从哪个端口点的
        threading.Thread(target=srv.shutdown, daemon=True).start()


def bridge_offline_reset(h, q):
    """二维码页上「让平板清掉离线副本」：数加一，平板下次连上读 /api/config 时看到数变了就清（平板那一半是阶段 2）。"""
    h.send_json({"ok": True, "reset": h.app.bump_offline_reset()})


def api_notebooks(h, q):
    h.send_json(h.app.notebooks())


def api_notebook(h, q):
    nb, key = q.get("nb", "scratch"), q.get("key")
    gen = _gen_arg(q)
    stale = bool(key) and gen is not None and nb.startswith("book:")
    if stale:
        now = h.app.current_nb(nb)
        if h.app.key_now(now, key, gen) is None:
            h.app.key_back(now, key, gen)  # 没了又撤回来的页要比较旧版 PDF：拿锁以前先比好（记在内存里），免得别的请求等着
    with h.app.file_lock if key else contextlib.nullcontext():  # 换键和读页序按同一版：中间不让换版插进来
        if stale:
            nb = h.app.current_nb(nb)
            key = h.app.key_now(nb, key, gen) or h.app.key_back(nb, key, gen)
            if key is None:
                raise KeyError("原来那一页已经不在了")
        info = h.app.notebook_info(nb)
    if key:
        info["at"] = next((i for i, p in enumerate(info["pageInfo"]) if p["key"] == key), None)
        if info["at"] is None:
            raise KeyError("找不到那一页")
    h.send_json(info)


def api_answer_full(h, q):
    req = h.read_json()
    h.send_json(h.app.answer_full(str(req.get("nb") or ""), str(req.get("key") or ""), str(req.get("id") or ""),
                                  h.headers.get("X-Client", "")[:40], _gen_arg(req), req.get("rev")))


def api_add_page(h, q):
    h.send_json(h.app.add_page(q.get("nb", "scratch")))


def api_get_page(h, q):
    """第 i 页的数据；回话头 X-Page-Key 是这一页的键（2026-11-17）：平板记住手上这一页是哪一页，存的时候按键存。
    文档页另有 X-Page-Gen：这时这本书原地更新过几次，平板存这一页、取它的回答时带回来（书在那之后更新过，服务按新旧页对照换键）。"""
    key, gen, text = h.app.page_for_tablet(q.get("nb", "scratch"), int(q.get("i", 0)))
    head = {"Cache-Control": "no-store", "X-Page-Key": key}
    if gen is not None:
        head["X-Page-Gen"] = str(gen)
    h.send_bytes(text.encode("utf-8"), "application/json; charset=utf-8", 200, head)


def _gen_arg(q):
    """地址里的 gen（平板取那一页时这本书更新过几次）；没带是 None。"""
    g = q.get("gen")
    if g in (None, ""):
        return None
    if not str(g).isdigit():
        raise ValueError("页面版本已过期，请刷新重试")
    return int(g)


def take_gen(req):
    """交稿的请求里的 gen（平板取那一页时这本更新过几次；2026-12-20 C19）：验过、从请求里拿掉（像 key 一样，不漏进交稿记录）。没带是 None。"""
    g = _gen_arg(req)
    req.pop("gen", None)
    return g


def api_put_page(h, q):
    """存一页。带 key（这一页的键，2026-11-17 起的平板页面都带）就按键存（App.put_page）：回话里 at 是它现在是第几页，
    那一页已经删掉了时 deleted 为 true（字存进了删掉的那一页）。文档页再带 gen：书在平板取那一页之后更新过，按新旧页对照换键再存，
    回话里 key 是实际存到的键、gen 是现在更新过几次。不带 key 的旧页面照旧按页码存，回话照旧。"""
    key = q.get("key") or None
    seq = q.get("seq")
    if seq not in (None, "") and not str(seq).isdigit():
        raise ValueError("存盘序号不对，请刷新重试")
    res = h.app.put_page(q.get("nb", "scratch"), int(q.get("i", 0)), h.read_body(limit=40 * 1024 * 1024),
                         client=h.headers.get("X-Client", "")[:40], key=key, gen=_gen_arg(q) if key else None,
                         seq=int(seq) if seq not in (None, "") else None)
    if res.get("stale"):
        return h.send_json({"ok": True, "stale": True})  # 同一台先发出的旧份后到了，没有写（见 put_page）；不给版本号，平板不回写
    out = {"ok": True, "rev": res["rev"]}
    if res.get("unchanged"):
        out["unchanged"] = True  # 电脑上已经是这一份了，没有再写（见 put_page）
    if res.get("merged"):
        out["merged"] = True  # 两边各加了东西、合在一起存了（2026-12-13 阶段 3）：page 是合好以后的整页
        out["page"] = res["merged"]
    if key:
        out["at"] = res["at"]
        out["key"] = res["key"]
        if res["gen"] is not None:
            out["gen"] = res["gen"]
        if res["deleted"]:
            out["deleted"] = True
    h.send_json(out)


def api_pending(h, q):
    """取这一页还没落下的蓝字。hold=1（2026-12-30 加的，平板页面还没接上，现在没有页面带它）：取了不删，等平板存页时说落好了才删（App.take_pending）；
    刚给了同一台平板的另一个页面、先不给的，回话头 X-Pending-Later: 1，平板过一会儿再来取。"""
    key = q.get("key") or None
    note = {}
    items = h.app.take_pending(q.get("nb", "scratch"), int(q.get("i", 0)), key, _gen_arg(q) if key else None, hold=q.get("hold") == "1", note=note)
    h.send_json(items, headers={"X-Pending-Later": "1"} if note.get("later") else None)


def api_book_page(h, q):
    nb = q.get("nb", "")
    if not nb.startswith("book:") or fitz is None:
        raise KeyError("不是文档页")
    e = h.app.page_entry(nb, int(q.get("i", 0)))
    if "pdf" not in e:
        raise KeyError("这一页是插入的空白纸，没有底图")
    data = h.app.old_page_jpeg(nb, e["pdf"]) if q.get("old") else h.app.book_page_jpeg(nb[5:], e["pdf"])
    # 地址里带着版本号（v），书更新后地址就变了，所以可以放心缓存
    h.send_bytes(data, "image/jpeg", 200, {"Cache-Control": "private, max-age=86400"})


def api_book_update(h, q):
    """平板上点「更新」：用原文件的新版本原地替换这本书（笔迹跟着对应的页走，改动处记下来供对比）。"""
    app = h.app
    nb = h.read_json().get("nb", "")
    summary = app.update_document(nb)
    app.bridge.emit("updated", nb=summary["id"], old=nb, text=summary["text"], title=summary["title"], prev=summary["prev"])
    print(f"[更新] {summary['title']}：{summary['headline']}")
    h.send_json(summary)


def api_figure(h, q):
    """Claude 放上来的图（data/figures 里的 PNG）。"""
    name = q.get("f", "")
    f = h.app.data / "figures" / name
    if not FIG_NAME.match(name) or not f.is_file():
        raise KeyError("没有这张图")
    h.send_bytes(f.read_bytes(), "image/png", 200, {"Cache-Control": "private, max-age=86400"})


def api_board_bg(h, q):
    """推送页的底图。nb：哪一本推送本子（2026-11-17 起按项目文件夹各一本；不带的是以前那本「Claude 推送」）。"""
    nb = q.get("nb") or "board"
    if h.app.kind_of(nb) != "board":
        raise KeyError(f"没有这个本子：{nb}")
    e = h.app.page_entry(nb, int(q.get("i", 0)))
    if "board" not in e:
        raise KeyError("这一页是插入的空白纸，没有底图")
    h.send_bytes(h.app.board_image(e["board"], nb), "image/png", 200, {"Cache-Control": "private, max-age=86400"})


def tablet_op_page(app, nb, key, gen, same_order=False):
    """平板删页、插页、挪页、还原、复制、存成 PDF 时说的那一页：(本子, 键) 换成现在这一版的。gen 是平板取这一页（或这本的样子）时
    这本更新过几次；没带的（旧页面、不是文档的）照旧原样用。那一页在新版里没了、或 same_order（挪页：目标页码是按旧页序说的）时
    版本不一样：抛 BookChanged，什么都不动。调用方拿着 file_lock，换好以后办完才放（和换版互斥）。"""
    if gen is None or not nb.startswith("book:"):
        return nb, key
    if key and not layout.KEY_RE.match(key):
        raise ValueError("页面信息已过期，请刷新重试")
    nb = app.current_nb(nb)
    same_order = same_order or not key  # 没有键、只有页码的，也只在同一版里说得准
    if same_order and gen != app.book_gen(nb):
        raise BookChanged(OP_BOOK_CHANGED)
    now = app.key_now(nb, key, gen) if key else key
    if key and now is None:
        raise BookChanged(OP_PAGE_GONE)
    return nb, now


def api_page_insert(h, q):
    """{nb, after, orient, afterKey, gen}：在第 after 页后插一张空白纸；afterKey（2026-11-17）是平板以为第 after 页是哪一页，按它找；
    gen：文档页平板手上是第几版（tablet_op_page）。"""
    app = h.app
    req = h.read_json()
    nb = str(req.get("nb") or "scratch")
    op = _op_arg(req)

    def do():
        with app.file_lock:
            book, after = tablet_op_page(app, nb, str(req.get("afterKey") or "") or None, _gen_arg(req))
            i = app.insert_page(book, int(req.get("after", -1)), req.get("orient"), after)
            return {"key": app.layout_of(book).pages[i]["key"]} if op else {"i": i}

    res = app.replay_op(op, do)
    if req.get("gen") is not None:
        nb = app.current_nb(nb)  # 换版时跟着改了名
    if not op:
        h.send_json({"page": res["i"], "notebook": app.notebook_info(nb)})
        return
    # 带 op（平板离线时插的页，连上后重放）：按新页的键现找它现在是第几页，本子的样子也是现在的（重放第二次时页序可能已经变了）
    info = app.notebook_info(nb)
    at = next((k for k, p in enumerate(info["pageInfo"]) if p["key"] == res["key"]), None)
    if at is None:
        raise KeyError("那一页已经不在了")
    h.send_json({"page": at, "key": res["key"], "notebook": info})


def _op_arg(req):
    """请求里的操作编号 op（平板离线时排下的插页、建本子，阶段 2b）：平板生成的随机串，最长 64 个字符；没带是空串。"""
    op = req.get("op")
    if op is None or op == "":
        return ""
    if not isinstance(op, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", op):
        raise ValueError("操作编号不对")
    return op


def api_page_delete(h, q):
    """{nb, i, key, gen}：删第 i 页；key（2026-11-17）是平板以为第 i 页是哪一页，按它删（那一页已经删掉了就什么都不做）。
    gen：文档页平板取这一页时是第几版，先换成现在这一版的键（tablet_op_page；没有它时旧版的键在新版里是别的页）。"""
    app = h.app
    req = h.read_json()
    nb = str(req.get("nb") or "scratch")
    with app.file_lock:
        nb, key = tablet_op_page(app, nb, str(req.get("key") or "") or None, _gen_arg(req))
        app.delete_page(nb, int(req.get("i", 0)), key)
    h.send_json({"notebook": app.notebook_info(nb)})


def api_page_move(h, q):
    """侧边栏里拖缩略图换页序：{nb, from, to, key}，把第 from 页挪到第 to 页（都从 0 起，to 按挪完以后的位置算）。
    只改页序，各页的笔迹文件不动；key 是平板以为第 from 页是哪一页，对不上就不挪（400）；gen 和现在的版本不一样也不挪（410）。和插页、删页一样返回挪完后的页号和这本的样子。"""
    app = h.app
    req = h.read_json()
    nb = str(req.get("nb") or "scratch")
    with app.file_lock:
        nb, key = tablet_op_page(app, nb, str(req.get("key") or "") or None, _gen_arg(req), same_order=True)
        i = app.move_page(nb, int(req.get("from", -1)), int(req.get("to", -1)), key)
    h.send_json({"page": i, "notebook": app.notebook_info(nb)})


def api_page_copy(h, q):
    """复制这一页（2026-11-18）：{nb, page, key, mode}，接在它后面；key 是平板以为第 page 页是哪一页，按它找。
    mode：all 全部照样、noai 不带 AI 的蓝字、ink 只留黑笔。只复制空白纸（文档页、推送的页 400）。返回新页的页码和这本的样子。"""
    app = h.app
    req = h.read_json()
    nb = str(req.get("nb") or "scratch")
    with app.file_lock:
        nb, key = tablet_op_page(app, nb, str(req.get("key") or "") or None, _gen_arg(req))
        i = app.copy_page(nb, int(req.get("page", 0)), key, str(req.get("mode") or "all"))
    print(f"[复制] 《{app.nb_title(nb)}》第 {i} 页 → 第 {i + 1} 页（{req.get('mode') or 'all'}）")
    h.send_json({"page": i, "notebook": app.notebook_info(nb)})


def api_notebook_copy(h, q):
    """复制这本（2026-11-18）：{nb, mode, base, suffix}。base、suffix：副本的名字「base suffix」（平板按界面的语言给，
    英文界面是「Notes copy」；不给就是「原名 副本」），重名的再加 2、3……。返回 {id, title} 和侧边栏的样子（folders、top）。"""
    app = h.app
    req = h.read_json()
    nb = str(req.get("nb") or "")
    new = app.copy_notebook(nb, str(req.get("mode") or "all"), req.get("base"), req.get("suffix"))
    title = app.nb_title(new)
    print(f"[复制] 《{app.nb_title(nb)}》→《{title}》（{req.get('mode') or 'all'}）")
    h.send_json(dict(app.folder_view(), id=new, title=title))


def api_page_hidden(h, q):
    h.send_json(h.app.hidden_pages(q.get("nb", "scratch")))


def api_page_restore(h, q):
    app = h.app
    req = h.read_json()
    nb = str(req.get("nb") or "scratch")
    with app.file_lock:
        nb, key = tablet_op_page(app, nb, str(req.get("key") or ""), _gen_arg(req))
        i = app.restore_page(nb, key)
    h.send_json({"page": i, "notebook": app.notebook_info(nb)})


def api_pad_pdf(h, q):
    data = h.app.pad_pdf(q.get("nb"), q.get("scope"), q.get("i"), q.get("key"), q.get("mode") or "all", gen=_gen_arg(q))
    h.send_bytes(data, "application/pdf", headers={"Content-Disposition": 'attachment; filename="thinkpaper.pdf"',
                                                  "Cache-Control": "no-store"})


def api_thumb(h, q):
    if fitz is None:
        raise KeyError("没有安装 PyMuPDF")
    h.send_bytes(h.app.page_thumb(q.get("nb", "scratch"), int(q.get("i", 0))), "image/png", 200,
                 {"Cache-Control": "private, max-age=60"})


def api_notebook_new(h, q):
    """新建一本空白本子。带 folder（文件夹的 id，2026-11-18：文件夹那一行上的「＋」）就直接放进那个文件夹；
    那个文件夹已经不在了（别的设备上删了）照样建，放在外面，回话里 folder 为空，平板据此说一句。"""
    app = h.app
    req = h.read_json()
    fid = str(req.get("folder") or "")
    op = _op_arg(req)

    def do():
        nb = app.new_pad(req.get("title"), str(req.get("paper") or "portrait"))
        put = None
        if fid:
            try:
                put = app.change_folders(lambda items: folders.move(items, nb, fid))
            except (KeyError, ValueError) as e:
                print(f"[新本子] 没放进文件夹：{str(e).strip(chr(39))}")
        print(f"[新本子] {app.nb_title(nb)}" + (f"（在「{put['name']}」里）" if put else "") + ("（平板离线时建的）" if op else ""))
        return {"nb": nb, "folder": put["id"] if put else ""}

    # 带 op（平板离线时建的本子，连上后重放）：同一个编号只建一本，再来回的是那一本现在的样子
    res = app.replay_op(op, do)
    info = app.notebook_info(res["nb"])
    if fid:
        info = dict(info, folder=res["folder"])
    h.send_json(info)


def api_upload(h, q):
    if fitz is None:
        raise ValueError("没有安装 PyMuPDF，不能导入文档")
    raw = (q.get("name") or "文档.pdf").replace("\\", "/").split("/")[-1]
    name = "".join(c for c in raw if c.isprintable() and c not in '<>:"|?*').strip() or "文档.pdf"
    if Path(name).suffix.lower() not in IMPORT_EXT:
        raise ValueError(f"仅支持 {IMPORT_KINDS}")
    body = h.read_body(limit=400 * 1024 * 1024)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / name
        src.write_bytes(body)
        nb = h.app.import_document(src, register=False)  # 平板上传的是临时文件，没有可跟踪的原文件
    print(f"[导入] {name} → {nb[5:]}")
    h.send_json({"id": nb})


def api_where(h, q):
    """平板眼前是哪一本、第几页；key（2026-11-17）是那一页的键：Claude 不指定投递、写到「平板当前那一页」时按它找（App.locate）。"""
    req = h.read_json()
    if isinstance(req.get("nb"), str) and isinstance(req.get("page"), int):
        w = {"nb": req["nb"], "page": req["page"]}
        if isinstance(req.get("key"), str) and layout.KEY_RE.match(req["key"]):
            w["key"] = req["key"]
            gen = _gen_arg(req)  # 文档页带的这本更新过几次（2026-12-20 C19）：locate 按它把键换到之后的新版
            if gen is not None:
                w["gen"] = gen
        h.app.bridge.where = w
    h.send_json({"ok": True})


def api_sessions(h, q):
    """连着的对话（最近打字的在前）：平板「这本发往」的列表按文件夹分组，每个对话写最近打的一句话、什么时候开的、
    多久前活跃、执行过 /ink 没有（插件报的；/ink here 指定过的那个也算）。
    ai：这个对话是哪个 AI（2026-11-17，接别的 AI 的第一步：经 mcp_server.py 接进来的报自己是哪家；插件没报的记 Claude，和 App.author_of
    一样）。平板上不是 Claude 的才标出来。"""
    b = h.app.bridge
    now = time.time()
    # dir：对话所在文件夹的完整写法，和本子信息里的 sourceDir 比（这本的原文件在不在这个文件夹里，2026-11-17）
    h.send_json({"sessions": [{"sid": s["sid"], "label": s["label"], "cwd": s["cwd"], "dir": real_dir(s["cwd"]), "idle": int(now - s["active"]),
                               "started": s.get("started"), "hint": s.get("hint"),
                               "ink": bool(s.get("ink")) or s["sid"] == b.preferred, "ai": s.get("ai") or "Claude"} for s in b.alive()],
                 "default": b.default_target(), "preferred": b.preferred})


def api_target(h, q):
    req = h.read_json()
    b = h.app.bridge
    b.set_preferred(req.get("sid"))
    h.send_json({"default": b.default_target()})


@preptime.timed("send")
def api_send(h, q):
    app, b = h.app, h.app.bridge
    req = json.loads(h.read_body(limit=30 * 1024 * 1024))
    preptime.lap("body")
    nb = str(req.get("nb") or "scratch")
    gen = take_gen(req)
    app.ensure_shareable(app.current_nb(nb) if gen is not None else nb)
    if req.pop("only", False):
        req["only"] = True
        if not any(g.get("inSel") and g.get("n", 0) > g.get("erased", 0) for g in req.get("groups") or []):
            raise ValueError("没有选中笔迹")
    # 平板带了这一页的键（2026-11-17）：按键找它现在是第几页，页序在别处改过、平板还没刷新时也交对那一页；删掉了就不交。
    # 文档页再带 gen（2026-12-20 C19）：这本在平板取页以后换过版，先按新旧页对照换成新版的键（跟改名）；换不过来就不交
    nb, req["page"], want = app.tablet_page(nb, req.get("page") or 0, req.pop("key", None), gen)
    if req.get("nb") and req["nb"] != nb:  # 换版时跟着改了名：交稿记录记新名字
        req["nb"] = nb
    preptime.lap("check")
    # 这本的对话；原对话不在了先问。推送本子里记了是谁推的页：发回推这一页的对话（2026-11-17）
    with app.send_lock:
        preptime.lap("send_lock")  # 等这把锁等了多久（另一次交页、换发往正拿着）
        s = app.send_target(nb, str(req.get("target") or ""), app.page_key(nb, req["page"]), once=str(req.pop("once", "") or ""))
        target = req["target"] = s["sid"]
        preptime.lap("target")
        sub_id, _ = app.save_submission(req, want=want)
        meta = app.load_submission(sub_id)
        key = meta["page_key"]
        with app.file_lock, b.cond:
            # 写完记录到入队之间又换了版（2026-12-20 C19）：下面按键退「看过」、顶掉同一页的旧稿会认错页，不交
            if app.gen_moved(nb, meta.get("page_gen")):
                app.drop_submission(sub_id)
                raise BookChanged(SEND_BOOK_CHANGED)
            previous = [] if meta.get("only") else [
                (source, old) for source, old, pending in app.waiting_pages(nb, key) if not pending.get("only")]
            b.enqueue(target, sub_id, {"nb": nb, "key": key})
            replaced = 0
            for source, old in previous:
                # 还没被取走（没交到对话手上）的才退「看过」：已经取走、还没确认的，那个对话可能已经看到了（2026-12-16 D）
                undo = None if b.in_flight(old) else b.seen_undo.get(old)
                if b.withdraw(source, old, force=True):
                    app.progress(old, "dropped", source)
                    replaced += 1
                    app.undo_seen(undo, source)
            app.progress(sub_id, "sent", target)
            preptime.sent(sub_id, target, prep_ai(app, target), lap="enqueue")
            before = app.seen(nb, target).get(key)
            app.mark_submission_seen(meta, target)
            after = app.seen(nb, target).get(key)
            if after != before:
                b.seen_undo[sub_id] = {"sid": target, "nb": nb, "key": key, "before": before, "after": after}
            app.mark_read_fixes_sent(nb, key, meta.get("read_fixes"))
    label = s["label"]
    print(f"[投递] → {label} · {sub_id}")
    # 连同交上去的长回答卡片上的红字：{长回答 id: [红字 id]}，平板记下这一轮（圈号上的红点没了）
    cards = pages.card_mark_ids(meta.get("cards") or [])
    h.send_json({"id": sub_id, "target": target, "label": label, "cards": cards, "replaced": replaced})


def api_events(h, q):
    since = int(q.get("since") or 0)
    wait = min(25.0, float(q.get("wait") or 20))
    # lang：平板上选的界面语言，每次等事件都带着（2026-12-13）：记在内存里，App.ai_lang 的第 3 级；认不出的不理、不清掉记着的
    if q.get("lang") in AI_LANGS:
        h.app.bridge.tablet_lang = q["lang"]
    events, seq = h.app.bridge.wait_events(since, wait)
    h.send_json({"events": events, "seq": seq})


def api_snapshot(h, q):
    b = h.app.bridge
    req = json.loads(h.read_body(limit=30 * 1024 * 1024))
    slot = b.snapshots.get(req.get("rid"))
    if not slot:
        raise KeyError("这个快照请求已经过期")
    try:
        # 发出快照请求时查过一次（bridge_snapshot），但平板可能正好在这几秒里换到了「只在本地」的本子：
        # 交回来的是那一本的页，这里再查一次，不存、不发，回给 Claude 的话不带书名
        nb, gen = str(req.get("nb") or "scratch"), take_gen(req)
        h.app.ensure_shareable(h.app.current_nb(nb) if gen is not None else nb, "平板上开着的这一本")
        # 按页的键找（同 api_send）；文档页带了 gen 的先换成新版的键（2026-12-20 C19）
        nb, req["page"], want = h.app.tablet_page(nb, req.get("page") or 0, req.pop("key", None), gen)
        if req.get("nb") and req["nb"] != nb:
            req["nb"] = nb
        slot["result"] = h.app.save_submission(req, snapshot=True, reader=slot.get("sid"), want=want)
    except Exception as e:  # noqa: BLE001 - 服务自己写的话交 bridge_snapshot 照说；没料到的记成 crash（它马上回话、不白等满时限），照旧往上抛
        slot["error"], slot["crash"] = (said(e), None) if said(e) else (None, e)
        if isinstance(e, BookChanged):  # 平板交回的是换版以前的那一页：给 AI 的话说清（平板这边照旧回 ok）
            slot["error"] = SNAPSHOT_BOOK_CHANGED
        if slot["crash"]:
            raise
    finally:
        slot["done"].set()
    h.send_json({"ok": True})


def api_new_pages(h, q):
    """有新笔迹的页：pages 是页码，keys 是同样几页的键（2026-11-17；平板按键对到自己手上的页序，页序在别处改过时不弄错是哪几页）。"""
    nb, keys, key = q.get("nb", "scratch"), [], q.get("key") or None
    # key：平板眼前这一页的键（2026-11-17）。推送本子里各页可能发往不同的对话：按眼前这一页发往的那个算「新写的」，
    # 只数和它发往同一个对话的页（几页一起交时都交给它）
    # 临时交给另一个对话时，按它看过哪些笔迹算新页，推送页的分组照旧。
    sid = q.get("once") or h.app.seen_sid(nb, key)
    h.send_json({"pages": h.app.new_pages(nb, sid, keys, h.app.push_group_keys(nb, key)), "keys": keys})


@preptime.timed("send_all")
def api_send_all(h, q):
    """几页一起交给 Claude（点「AI」时别的页也有新字就走这里，only_new）：每页画成一张图，一起投递，标出上次之后新写的。"""
    app, b = h.app, h.app.bridge
    req = h.read_json()
    preptime.lap("body")
    nb = str(req.get("nb") or "scratch")
    gen = take_gen(req)
    if gen is not None and nb.startswith("book:"):
        nb = app.current_nb(nb)  # 换版时跟着改了名（2026-12-20 C19）
    app.ensure_shareable(nb)
    # key：平板眼前这一页的键（2026-11-17）：推送本子里几页一起交，按眼前这一页发往的对话算
    key = req.get("key") if isinstance(req.get("key"), str) and layout.KEY_RE.match(req["key"]) else None
    preptime.lap("check")
    # skip_keys：这次不带的页的键（2026-12-16，平板上「不发了」的、排着只发圈中的）；眼前这一页（key）不跳过。旧平板不带
    skip = {k for k in req.get("skip_keys") or () if isinstance(k, str) and layout.KEY_RE.match(k)} \
        if isinstance(req.get("skip_keys"), list) else set()
    want = None
    if gen is not None and nb.startswith("book:"):
        # 文档页带了 gen（2026-12-20 C19）：眼前这一页、不带的那几页的键都按新旧页对照换成新版的；眼前这一页在新版里没了就不交
        # （平板重新打开这本），不带的那几页没了就不用跳过了。want：换键那一刻的版本，scan 开头核对
        with app.page_lock:
            want = app.book_gen(nb)
            if key:
                key = app.key_now(nb, key, gen)
                if key is None:
                    raise BookChanged(SEND_PAGE_GONE)
            skip = {k for k in (app.key_now(nb, k, gen) for k in skip) if k}
    s = app.send_target(nb, str(req.get("target") or ""), key, once=str(req.get("once") or ""))
    target = s["sid"]
    preptime.lap("target")
    picked = {}
    with app.send_lock:
        preptime.lap("send_lock")  # 等这把锁等了多久（另一次交页、换发往正拿着）
        sub_id, _, count = app.scan(nb, only_new=bool(req.get("only_new")), target=target, origin="tablet",
                                    only_keys=app.push_group_keys(nb, key), size=req.get("size"),
                                    viewport=req.get("viewport"), viewport_key=key, skip_keys=skip, out=picked, gen=want)
        if not count:
            shutil.rmtree(app.data / "submissions" / sub_id, ignore_errors=True)
            raise ValueError("这本里没有新写的页" if req.get("only_new") else "这本里还没有写过字")
        meta = app.load_submission(sub_id)
        b.enqueue(target, sub_id)
        # scan 写好记录（顶层带 page_gen）、记过账以后才又换版的（2026-12-20 C19）：照常交（看过、交过已经按旧键记下、换版时跟着挪了，
        # 回写按 page_gen 换键）；只有这一笔按键记的「更正读法交过了」在 file_lock 里按记录换成现在的键再记，那一页没了就不记
        with app.file_lock:
            for ent in meta["pages"].values():
                try:
                    nb_now, key_now = app.record_key(nb, ent["key"], meta.get("page_gen"))
                except BookChanged:
                    continue
                app.mark_read_fixes_sent(nb_now, key_now, ent.get("read_fixes"))
    app.progress(sub_id, "sent", target)
    preptime.sent(sub_id, target, prep_ai(app, target), pages=count, lap="enqueue")
    label = s["label"]
    print(f"[整本] → {label} · {count} 页 · {sub_id}")
    # keys：实际带了哪几页（按页序）；more：因为页数上限（SCAN_MAX_PAGES）没带上的还有几页，下次再发（2026-12-16）。
    # 平板按 keys 认这一次交掉了哪几页，不再自己从 /api/new-pages 猜；旧平板只读 pages，照旧
    h.send_json({"id": sub_id, "target": target, "label": label, "pages": count, "keys": picked.get("keys") or [],
                 "more": picked.get("more") or 0})


def prep_ai(app, sid):
    """分段计时记的「哪一家」（2026-12-15）：照 App.author_of 的规矩，登记过、没报 ai 的是 Claude 插件；没登记过的对话、
    没有 sid 的记「不知道」。出错也记「不知道」（在 send_lock 等锁里调，不能抛）。"""
    try:
        return (app.author_of(sid) or {}).get("ai") or "不知道"
    except Exception:  # noqa: BLE001
        return "不知道"


def api_prep_time(h, q):
    """平板悄悄发来的分段计时（2026-12-15）：点「AI」到拿到回话（resp_ms）、到第一笔蓝字落下（blue_ms），或那一页没开着
    （blue: not_open）。合规的写进 prep.jsonl 一行（src: tablet，t 是服务收到的时刻），别的键丢掉；不合规的回 400、不写
    （preptime.tablet_row）。写不进去也回 ok：平板不重发。"""
    t = int(time.time() * 1000)
    h.app.write_prep(preptime.tablet_row(h.read_json(limit=16 * 1024), SUB_ID_RE, t))
    h.send_json({"ok": True})


def tier_note(app, nb, page, a):
    lay = a.get("lay") or {}
    return (app.blank_nb(nb) and a.get("type") in ("note", "question")
            and isinstance(lay, dict) and isinstance(lay.get("lines"), list) and bool(lay["lines"])
            and not pages.ai_gone(a, pages.live_ids(page)))


def note_question(page, a):
    # 组号会随套索和重新交稿而变，读法按所指红笔的笔迹编号找。
    red = {s.get("id") for s in pages.ink(page) if s.get("c") == "r"} & set(pages.id_list(a.get("on")))
    return " ".join(r["text"] for r in page.get("reads") or [] if isinstance(r, dict)
                    and isinstance(r.get("text"), str) and not r.get("apart") and red.intersection(pages.id_list(r.get("ids"))))


def api_redo(h, q):
    """只交文字，请仍在线的原作者补写指定档；作者离线时沿用这本的对话选择。"""
    app, b = h.app, h.app.bridge
    req = h.read_json()
    nb = str(req.get("nb") or "scratch")
    gen = take_gen(req)
    app.ensure_shareable(app.current_nb(nb) if gen is not None else nb)
    want = req.get("want")
    if want not in pages.TIERS:
        raise ValueError("want 要是 brief、clear 或 full")
    # 文档页带了 gen（2026-12-20 C19）：这本在平板取页以后换过版，先按新旧页对照换成新版的键（跟改名）；换不过来就不交
    nb, i, found = app.tablet_page(nb, req.get("page") or 0,
                                   req.get("key") if isinstance(req.get("key"), str) and req.get("key") else None, gen)
    # 键、版本、页面数据只取这一次、在存页那把锁里一起取：后面记进投递里的就是读出这条回答的那一页（中途别的设备插了页、
    # 文档换了版也不会记成别的页）；找页以后又换了版就不交
    with app.page_lock:
        key, text = app.page_with_key(nb, i)
        page_gen = app.book_gen(nb)
    if found is not None and found != (key, page_gen):
        raise BookChanged(SEND_BOOK_CHANGED)
    page = json.loads(text)
    a = next((x for x in page.get("ai") or [] if isinstance(x, dict) and x.get("id") == req.get("id")), None)
    note = bool(a and tier_note(app, nb, page, a))
    if not a or not (is_badge(a) or note) or a.get("erasedAt") or a.get("dismissed") or not str(a.get("text") or "").strip():
        raise ValueError("这一页上没有这条回答了（可能已擦掉），无法重写")
    author = a.get("author") if isinstance(a.get("author"), dict) else {}
    alive = {s["sid"]: s for s in b.alive()}
    s = alive.get(str(author.get("sid") or "")) or app.send_target(nb, str(req.get("target") or ""), key)
    target = s["sid"]
    sub_id, d = app.new_sub_dir()
    k, who = app.who_wrote(a, target, {})
    lang = app.ai_lang(target)  # 这条消息交给 target：页的说法、别的对话的称呼按它的语言
    r = {"n": a.get("n"), "want": want, "q": a.get("q"), "text": a.get("text"), "label": app.page_label(nb, i, target, lang),
         "tiers": pages.answer_tiers(a)[1], "more": pages.card_replies(a), "by": app.who_name(who, target, lang) if k == "other" else ""}
    meta = {"id": sub_id, "kind": "redo", "nb": nb, "page": i, "page_key": key,
            **({} if page_gen is None else {"page_gen": page_gen}), "target": target,
            "created": datetime.now().isoformat(timespec="seconds"), "groups": [], "crop": {"x0": 0, "y0": 0, "scale": 1}, "sel": None,
            "redo": {"id": a.get("id"), "n": a.get("n"), "want": want}}
    if note or a.get("initialTier") == "brief":
        meta["redo"]["note"] = True
        r.update(note=note, q=a.get("q") or note_question(page, a))
    for field in ("startRev", "askAt"):
        if isinstance(req.get(field), int):
            meta["redo"][field] = req[field]
    meta["redo"].setdefault("startRev", a.get("tierRev", 0))
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
    (d / "message.txt").write_text(prompt.build_redo_message(r, sub_id, lang=lang), "utf-8")
    b.enqueue(target, sub_id)
    app.progress(sub_id, "sent", target)
    source = "短批注" if note else f"圈号 {a.get('n')}"
    print(f"[重写] {source}（{prompt.REDO_WANT[want][0]}）→ {s['label']} · {sub_id}")
    h.send_json({"id": sub_id, "target": target, "label": s["label"]})


def confirm_for_ai(app, c, lang="zh"):
    """拼给 AI 的确认回答（prompt.build_confirm_answer）用的那张卡片：中文时就是 c 本身；英文时「哪一页」按英文现拼（问过之后挪了页的
    按页的键现找），AI 没写问题时的默认问话（CONFIRM_ASK）换成英文。卡片本身不动（存着、平板照旧显示中文）。"""
    if lang != "en":
        return c
    try:
        nb = app.current_nb(c["nb"])  # 换版时跟着改了名（2026-12-20 C19）
        now = app.index_of_key(nb, c["key"]) if c.get("key") else None
        where = app.page_label(nb, c["page"] if now is None else now, lang=lang)
    except Exception:  # noqa: BLE001 - 本子没了、改了名：照问的时候的
        where = c["where"]
    qs = [dict(qq, question=say("CONFIRM_ASK", lang)) if qq.get("question") == CONFIRM_ASK else qq for qq in c["questions"]]
    return dict(c, where=where, questions=qs)


def confirm_public(c, app=None, lang="zh"):
    """t：问的时刻（平板把确认卡片和问话卡片按先后排成一队）；每处的截图只说有没有（iw、ih 是它的像素大小，平板先留好位置）。
    给了 app：问过之后插了页、删了页、挪了页，页号和「哪一页」那句按那一页的键现找（找不到就照问的时候的）。
    lang：来取的那台平板选的语言；英文的「哪一页」那句按英文现拼（平板不翻译它，2026-12-14 审查 G），中文照旧。"""
    page, where, nb = c["page"], c["where"], c["nb"]
    if app is not None:
        try:
            nb = app.current_nb(nb)  # 换版时跟着改了名（2026-12-20 C19）
        except Exception:  # noqa: BLE001 - 找不到就照问的时候的
            pass
    if app is not None and c.get("key"):
        try:
            now = app.index_of_key(nb, c["key"])
            if now is not None and now != page:
                page, where = now, app.page_label(nb, now)
        except Exception:  # noqa: BLE001 - 本子没了、改了名：照问的时候的
            pass
    if app is not None and lang == "en":
        try:
            where = app.page_label(nb, page, lang=lang)
        except Exception:  # noqa: BLE001 - 本子没了、改了名：照上面的
            pass
    return {"id": c["id"], "label": c["label"], "nb": nb, "page": page, "where": where, "t": c.get("t", 0),
            "questions": [{k: v for k, v in qq.items() if k not in ("img", "version")} | {"img": bool(qq.get("img"))}
                          for qq in c["questions"]]}


def png_size(path):
    """PNG 的宽高（读文件头）；读不出返回 (0, 0)。"""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
    except OSError:
        return 0, 0
    if not head.startswith(b"\x89PNG\r\n\x1a\n") or len(head) < 24:
        return 0, 0
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def ask_public(c):
    """平板上显示的一张问话卡片：问题（选项、能不能手写）或结果。origin 是 server 的（服务自己问的，比如改文件前问覆盖还是另存）
    在英文界面里跟着翻译；Claude 写的照原文。"""
    return {"id": c["id"], "kind": c["kind"], "label": c["label"], "t": c["t"], "question": c["question"],
            "options": c["options"], "write": c["write"], "text": c["text"], "origin": c.get("origin") or "claude"}


def api_asks(h, q):
    b = h.app.bridge
    with b.cond:  # 别的请求可能正往里加卡片
        cards = [ask_public(c) for c in b.asks.values() if c["answer"] is None]
    h.send_json(sorted(cards, key=lambda c: c["t"]))


def api_ask_answer(h, q):
    """平板上答了问话卡片：{id, choice}（点的选项）、{id, image}（手写那块纸的 PNG，data URL）或 {id}（结果卡片点了「知道了」）。"""
    req = h.read_json(limit=8 * 1024 * 1024)
    cid = str(req.get("id") or "")
    image = b64_of(req.get("image")) if req.get("image") else None
    ans = h.app.answer_card(cid, choice=req.get("choice"), image_b64=image)
    print(f"[问话] {cid} " + ("看过了" if ans.get("seen") else "已回答"))
    h.send_json({"ok": True})


def api_confirms(h, q):
    b = h.app.bridge
    lang = h.app.request_tablet_lang()
    h.send_json([confirm_public(c, h.app, lang) for c in b.confirms.values() if c["answers"] is None])


def api_confirm_img(h, q):
    c = h.app.bridge.confirms.get(q.get("id", ""))
    k = int(q.get("k") or 0)
    if not c or not 0 <= k < len(c["questions"]) or not c["questions"][k].get("img"):
        raise KeyError("没有这张图")
    h.send_bytes(Path(c["questions"][k]["img"]).read_bytes(), "image/png", 200, {"Cache-Control": "no-store"})


def answer_confirm(app, cid, raw, quiet=False):
    """平板上答了字迹确认卡片：raw 是每处的 {text}（空的算「看不清，跳过」）。记下、叫醒等着的一方；
    Claude 那边已经不等了就作为一条新消息送进对话。点「看不清，跳过」和「全部忽略」都走这里（全部忽略时 raw 是空的：每处都算跳过）。
    quiet：「全部忽略」清掉的：Claude 已经不等了也不送消息（《产品定义》第 3 节：忽略不把对话吵醒）；还在等的照样拿到「跳过」。"""
    b = app.bridge
    c = b.confirms.get(cid)
    if not c or c["answers"] is not None:
        raise KeyError("这张确认卡片已经回答过或过期了")
    answers = []
    for k in range(len(c["questions"])):
        a = raw[k] if k < len(raw) and isinstance(raw[k], dict) else {}
        text = str(a.get("text") or "").strip()[:500]
        answers.append({"text": text} if text else {"skip": True})
    with app.file_lock:
        if c["answers"] is not None:
            raise KeyError("这张确认卡片已经回答过或过期了")
        # 卡片的键由换版（follow_update）在同一把锁里跟着换；改名在那之后另做，这里按现在的名字找（2026-12-20 C19）。
        # 写页、入队、晚到的回答记下的键和版本都是这一刻的
        nb, key = app.current_nb(c["nb"]), c.get("key")
        gen = app.book_gen(nb) if nb.startswith("book:") else None
        app.add_corrections(c, answers)
        # 改过的读法已经在更正表；读对了、或没有猜读的答案也要给这本的词表留下。
        words = vocab.confirmed_terms(a["text"] for qq, a in zip(c["questions"], answers)
                                      if a.get("text") and (not qq.get("guess") or a["text"] == qq["guess"]))
        if words:
            f = app._nb_dir(nb) / "confirmed-terms.json"
            if f.exists():
                words.update(json.loads(read_whole(f)))
            write_whole(f, json.dumps(words, ensure_ascii=False))
        # 页可能没有打开。先记用户核对过的读法，再按页键通知手里还有旧版本的平板。
        items = []
        cards = []
        gx = {}
        at = int(time.time() * 1000)
        for k, (qq, answer) in enumerate(zip(c["questions"], answers)):
            if not qq.get("version") or not qq.get("guess") or answer.get("text") != qq["guess"]:
                continue
            ref = qq["anchor"]
            gx[ref] = dict(ids=[v[0] for v in qq["version"]], version=qq["version"])
            checked = dict(id=f"{cid}-{k}", confirmed=True, at=at)
            fix = dict(checked, version=qq["version"], live=gx[ref]["ids"], guess=qq["guess"])
            cards.append(dict(cardId=checked["id"], fix=fix, reviewOnly=True, req=c.get("submission") or cid, t=at,
                              anchor=ref, ids=fix["live"], version=fix["version"], text=answer["text"]))
            items.append(dict(type="read", anchor=ref, text=answer["text"],
                              confirmation=checked))
        if items:
            with app.page_lock:
                path = app._key_file(nb, key)
                if path.exists():
                    page = json.loads(path.read_text("utf-8"))
                    paragraphs.apply_card_reviews(page, cards)
                    write_whole(path, json.dumps(page, ensure_ascii=False))
                    assigned = {r["cardId"]: r["pid"] for r in page["reads"] if r.get("cardId") and r.get("pid")}
                    for item in items:
                        item["pid"] = assigned.get(item["confirmation"]["id"])
            app.add_pending(nb, key, dict(req=c.get("submission") or cid, t=at, items=items, gx=gx,
                groups={qq["anchor"]: qq["bbox"] for qq in c["questions"] if qq.get("anchor") in gx}))
        c["answers"], late = answers, c["late"]
        c["tabletLang"] = getattr(app._req, "tablet", None)  # 答它的那台平板的语言（还在等的工具拿到回答时按它拼；和 answers 一起记，没答完的卡片不带它存进文件）
    c["done"].set()
    if items:
        b.emit("ai", nb=nb, page=c["page"], key=key, shown=False, what="readConfirmed",
               label=c["where"], req=c.get("submission") or cid)
    b.emit("confirmed", id=c["id"])
    b.persist()
    if late and not quiet:  # Claude 那边已经不等了：作为一条新消息送进对话
        sub_id, d = app.new_sub_dir()
        lang = app.ai_lang(c["sid"])
        text = prompt.build_confirm_answer(confirm_for_ai(app, c, lang), answers, late=True, lang=lang)
        (d / "message.txt").write_text(text, "utf-8")
        meta = {"id": sub_id, "target": c["sid"], "nb": nb, "page": c["page"], "page_key": key,
                **({} if gen is None else {"page_gen": gen}), "groups": c["groups"],
                "crop": {"x0": 0, "y0": 0, "scale": 1}, "sel": None}
        (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
        b.enqueue(c["sid"], sub_id)
    return answers


def api_confirm_answer(h, q):
    req = h.read_json()
    raw = req.get("answers") or []
    answer_confirm(h.app, str(req.get("id") or ""), raw if isinstance(raw, list) else [])
    print(f"[确认] {req.get('id')} 已回答")
    h.send_json({"ok": True})


def api_ask_ignore(h, q):
    """平板上点了问题卡片的「忽略」：{id}。不算回答——还在等的工具告诉 Claude 用户忽略了；已经不等了的不往对话里送消息。"""
    req = h.read_json()
    cid = str(req.get("id") or "")
    c = h.app.bridge.asks.get(cid)
    if c and c["kind"] != "question":
        raise ValueError("只有问题卡片能忽略")
    h.app.answer_card(cid, ignore=True)
    print(f"[问话] {cid} 忽略了")
    h.send_json({"ok": True})


def api_cards_ignore_all(h, q):
    """平板上点了「全部忽略（N 张）」：{ids}（平板上排着的那几张）。问题卡片按忽略算，字迹确认卡片按「看不清，跳过」算，
    结果卡片按点了「知道了」算；已经答过、过期了的跳过。Claude 已经不等了的，哪一种都不往对话里送消息。返回清掉了几张。"""
    app, req = h.app, h.read_json()
    ids = [str(x) for x in (req.get("ids") or []) if isinstance(x, str)][:200]
    done = 0
    for cid in ids:
        try:
            if cid in app.bridge.asks:
                app.answer_card(cid, ignore=True)
            elif cid in app.bridge.confirms:
                answer_confirm(app, cid, [], quiet=True)
            else:
                continue
            done += 1
        except KeyError:  # 别处刚答过
            continue
    print(f"[问话] 全部忽略：{done} 张")
    h.send_json({"ok": True, "ignored": done})


def api_notebook_rename(h, q):
    req = h.read_json()
    nb = h.app.rename_notebook(str(req.get("nb") or ""), req.get("title"))
    print(f"[改名] {req.get('nb')} → {h.app.nb_title(nb)}")
    h.send_json({"id": nb, "title": h.app.nb_title(nb)})


def api_notebook_setting(h, q):
    """平板上改本子的设置：「连续阅读」（flow）和「只在本地」（local），都是布尔值。"""
    req = h.read_json()
    if req.get("key") not in ("flow", "local") or not isinstance(req.get("value"), bool):
        raise ValueError("只能设置 flow 或 local（true / false）")
    h.app.set_setting(req.get("nb", ""), req["key"], req["value"])
    h.send_json({"ok": True})


def api_notebook_target(h, q):
    """平板上「发往：XX ▾」选了一个对话：这本以后发到那里。key：眼前这一页的键；推送本子里记了是谁推的页，
    改的是这一页所在的那一组（bind_page_target，2026-11-17），整本的不动；pageTo 是改完各页发往谁。"""
    app = h.app
    req = h.read_json()
    nb = str(req.get("nb") or "")
    key = str(req.get("key") or "")
    if key and app.push_target(nb, key):
        if not app.bind_page_target(nb, key, str(req.get("sid") or "")):
            raise ValueError("这个对话已经断开了")
        print(f"[发往] {app.nb_title(nb)} 的 {key} 那一组 → {app.push_target(nb, key)['label']}")
        return h.send_json({"target": app.nb_target(nb), "pageTo": app.page_to_map(nb)})
    if not app.bind_target(nb, str(req.get("sid") or "")):
        raise ValueError("这个对话已经断开了")
    print(f"[发往] {app.nb_title(nb)} → {app.nb_target(nb)['label']}")
    h.send_json({"target": app.nb_target(nb)})


def api_notebook_delete(h, q):
    app = h.app
    nb = h.read_json().get("nb", "")
    title = app.delete_book(nb)
    app.bridge.emit("deleted", nb=nb, title=title)
    print(f"[删除] {title}")
    h.send_json({"ok": True, "title": title})


def api_folders(h, q):
    """侧边栏里的文件夹（只是归类）：folders [{id, name, items, folded?, ordered?}]，items 里只有现在还在的本子、按侧边栏里的先后；
    top 是最外层从上到下的顺序（2026-11-18，见 folder_view）。"""
    h.send_json(h.app.folder_view())


def api_folder_new(h, q):
    """新建文件夹（排在别的文件夹后面）；带 nb 就顺手把这本放进去。"""
    app, req = h.app, h.read_json()
    nb = str(req.get("nb") or "")
    if nb and (nb in folders.FIXED or nb not in app.nb_ids()):
        raise ValueError("草稿本无法移入文件夹" if nb in folders.FIXED else f"没有这个本子：{nb}")

    def make(items):
        fd = folders.create(items, req.get("name"))
        if nb:
            folders.move(items, nb, fd["id"])
        return fd
    fd = app.change_folders(make)
    print(f"[文件夹] 新建「{fd['name']}」" + (f"，放进《{app.nb_title(nb)}》" if nb else ""))
    h.send_json(dict(app.folder_view(), id=fd["id"]))


def api_folder_rename(h, q):
    app, req = h.app, h.read_json()
    fd = app.change_folders(lambda items: folders.rename(items, str(req.get("id") or ""), req.get("name")))
    print(f"[文件夹] 改名为「{fd['name']}」")
    h.send_json(app.folder_view())


def api_folder_delete(h, q):
    """删文件夹：里面的本子回到外面，本子本身不动（最外层排过顺序的，排在文件夹原来的位置上）。"""
    app, req = h.app, h.read_json()
    fid = str(req.get("id") or "")

    class FolderNotEmpty(Exception):
        pass

    def remove(items):
        # 在改文件夹的同一把锁里再看一次，别的平板刚放进来的本子也算。
        seq = app.nb_seq()
        fd = folders.find(items, fid)
        if req.get("onlyEmpty") and folders.folder_items(fd, seq):
            raise FolderNotEmpty(dict(fd, items=folders.folder_items(fd, seq)))
        return folders.delete(items, fid, seq)

    try:
        fd = app.change_folders(remove)
    except FolderNotEmpty as e:
        return h.send_json({"folder": e.args[0]}, 409)
    print(f"[文件夹] 删掉「{fd['name']}」，{len(fd['items'])} 本回到外面")
    h.send_json(app.folder_view())


def api_folder_move(h, q):
    """把一本放进某个文件夹（folder 是文件夹的 id），或移出文件夹（folder 为空）。"""
    app, req = h.app, h.read_json()
    nb, fid = str(req.get("nb") or ""), str(req.get("folder") or "")
    if nb not in folders.FIXED and nb not in app.nb_ids():
        raise KeyError(f"没有这个本子：{nb}")
    fd = app.change_folders(lambda items: folders.move(items, nb, fid))
    print(f"[文件夹] 《{app.nb_title(nb)}》" + (f"放进「{fd['name']}」" if fd else "移出文件夹"))
    h.send_json(app.folder_view())


def api_folder_place(h, q):
    """改上下顺序（2026-11-18：侧边栏里拖动、「⋯」里的上移下移）：把 id（一本或一个文件夹）排到 into 这一层（空是最外层，
    文件夹的 id 是那个文件夹里）的 after 后面；after 为空排在最前，after 不在那一层里就排在 before 前面，都不在排在最后。
    本子换了层的顺带放进、移出文件夹。顺序记在 folders.json，各台设备一样。"""
    app, req = h.app, h.read_json()
    x, into = str(req.get("id") or ""), str(req.get("into") or "")
    after, before = str(req.get("after") or ""), str(req.get("before") or "")
    seq = app.nb_seq()
    fd = app.change_folders(lambda items: folders.place(items, seq, x, into, after, before))
    what = f"《{app.nb_title(x)}》" if x in seq else "一个文件夹"
    print(f"[顺序] {what}排到" + (f"「{fd['name']}」里" if fd else "外面") + (f"《{app.nb_title(after)}》后面" if after in seq else ""))
    h.send_json(app.folder_view())


def api_save_pdf(h, q):
    res = h.app.save_pdf(h.read_json().get("nb", ""))
    print(f"[存回 PDF] {res['file']}：手写 {res['ink']} 组、Claude 批注 {res['marks'] + res['notes']} 条，"
          f"跳过页面外 {res['outside'] + res['outside_ai']}、空白页 {res['blank']}")
    h.send_json(res)


def api_files(h, q):
    h.send_json(h.app.browse(q.get("sid", ""), q.get("path", "")))


def api_files_import(h, q):
    app = h.app
    req = h.read_json()
    res = app.import_from_folder(str(req.get("sid") or ""), str(req.get("path") or ""), req.get("mode"))
    if res.get("nb") != "board":  # 从这个对话的文件夹导入的本子：没绑过对话的就发给它
        app.bind_target(res["nb"], str(req.get("sid") or ""), only_new=True)
    print(f"[从文件夹导入] {req.get('path')} → {res['title']}")
    h.send_json(res)


def api_zotero(h, q):
    h.send_json(h.app.zotero_list(q.get("q", "").strip()[:200], q.get("coll", ""), int(q.get("start") or 0)))


def api_zotero_import(h, q):
    key = str(h.read_json().get("key") or "")
    res = h.app.zotero_import(key)
    print(f"[从 Zotero 导入] {key} → {res['title']}")
    h.send_json(res)


def api_offers(h, q):
    h.send_json(h.app.pending_offers())


def api_offer_accept(h, q):
    app = h.app
    req = h.read_json()
    try:
        res = app.accept_offer(req.get("id", ""), req.get("mode"))
    finally:  # 成没成都告诉各台平板马上刷新这条提示：没加成时提示放回去了，文件不在了时收掉了（阶段 E 补：以前只在加成时发）
        app.bridge.emit("offers")
    if res.get("updated"):
        app.bridge.emit("updated", nb=res["nb"], old=res["old"], text=res["summary"], title=res["title"], prev=res["prev"])
    print(f"[加入] {res['title']}")
    h.send_json(res)


def api_offer_dismiss(h, q):
    app = h.app
    req = h.read_json()
    if req.get("all"):
        with app.file_lock:
            items = app.offers()
            for o in items:
                if o["state"] == "new":
                    o["state"] = "dismissed"
            app.save_offers(items)
    else:
        app.resolve_offer(req.get("id", ""), "dismissed")
    app.bridge.emit("offers")
    h.send_json({"ok": True})


# -- 插件用的接口（只限本机）

def bridge_hello(h, q):
    app = h.app
    req = h.read_json()
    sid = str(req.get("sid") or "")
    if not sid:
        raise ValueError("缺少 sid")
    hint = " ".join(str(req.get("hint") or "").split())
    # lang：这个对话明说要 AI 读哪种语言（可选，只认 zh/en；没给沿用上次的）。固定规则的语言第一次登记时钉住（见 Bridge.hello）
    app.bridge.hello(sid, str(req.get("label") or ""), str(req.get("cwd") or ""),
                     started=req.get("started"), hint=hint, ink=req.get("ink") is True,
                     ai=" ".join(str(req.get("ai") or "").split()),
                     lang=req.get("lang") if req.get("lang") in AI_LANGS else None, default_lang=app.lang_source(None),
                     # rulesLang：插件、桥手里已经钉住的规则语言（服务重启后照它钉回去，见 Bridge.hello）
                     rules_lang=req.get("rulesLang") if req.get("rulesLang") in AI_LANGS else None)
    if isinstance(req.get("was"), str):  # was：这个对话刚才登记用的临时编号（mcp_server.py 换号时带）
        app.adopt_sid(req["was"], sid)
    h.send_json(bridge_status_of(app, sid))


def bridge_status_of(app, sid):
    b = app.bridge
    nb, key = (b.where or {}).get("nb"), (b.where or {}).get("key")
    try:  # 平板上开着的那本发往哪个对话（推送本子里记了是谁推的页：眼前这一页发往的那个）
        target, title = (app.target_of(nb, key), app.nb_title(nb)) if nb else (b.default_target(), "")
    except (KeyError, ValueError, OSError):
        target, title = b.default_target(), ""
    labels = {s["sid"]: s["label"] for s in b.alive()}
    url = app.tablet_url()
    # 平板上开着的是「只在本地」的本子：/ink 的输出和面板进的是 Claude 的对话，不带它的名字，也不说它发往谁
    # （2026-11-17 用户定；和 /bridge/* 的拒绝话不带书名是一回事）。插件按 targetLocal 另说一句
    local = False
    try:
        local = bool(nb) and app.is_local(nb)
    except (KeyError, ValueError, OSError):
        pass
    if local:
        target, title = None, ""
    # 平板上开着的那本还没选过发往哪个对话、又连着不止一个对话：第一次点「AI」时在平板上选，这里不说它发往谁
    unset = False
    try:
        unset = bool(nb) and not local and app.target_unset(nb, key)
    except (KeyError, ValueError, OSError):
        pass
    return {
        "url": url, "qr": qr_svg(url), "code": app.code, "known": sid in b.sessions,
        # 出门也能用开着时 url 已是页面地址，插件、面板里「固定地址（IP 变了也能用）」那行的 http://电脑名.local 不再给（会和它混）
        "stableUrl": None if app.away_origins() else app.stable_url(),
        "tabletOnline": b.tablet_online(), "isTarget": target == sid and not local, "targetLocal": local, "targetUnset": unset,
        # targetNb 进 AI 的回话（/ink、ink_connect 那句）：自带的本子名按这个对话的语言说
        "targetLabel": labels.get(target, ""), "targetNb": ai_name(title, app.ai_lang(sid)), "sessions": len(labels),
        "submissionsDir": str((app.data / "submissions").resolve()),
        "skipDirs": [str(app.data.resolve()), str(app.books.resolve())],  # 找新文件时跳过草稿纸自己的数据
        # 插件放进系统提示的固定说明：按这个对话钉住的语言（rulesLang），平板换语言不跟着变；aiLang 是此刻发给它的话用的语言
        "protocol": prompt.protocol(lang=app.rules_lang(sid)),
        "aiLang": app.ai_lang(sid), "rulesLang": app.rules_lang(sid),
        # rulesPinned：rulesLang 是钉住了的（不是还没钉、先给的中文）。插件、桥只在它为真时记下、下次 hello 带回来（2026-12-14）
        "rulesPinned": (b.sessions.get(sid) or {}).get("rulesLang") in AI_LANGS,
    }


def bridge_status(h, q):
    if q.get("withdrawn") == "1":
        sid = q.get("sid", "")
        h.send_json({"withdrawn": h.app.bridge.recent_withdrawn([sid]).get(sid, [])})
        return
    h.send_json(bridge_status_of(h.app, q.get("sid", "")))


def bridge_poll(h, q):
    multi = "sids" in q
    if multi:
        # 查询参数已经解码过一层。先按逗号分开，再还原每个编号里的逗号、百分号等字符。
        sids = list(dict.fromkeys(unquote(sid) for sid in q["sids"].split(",") if sid))
    else:
        sids = [q.get("sid", "")]
    try:
        wait = float(q.get("wait") or 0)
    except ValueError:
        wait = 0
    sid, sub, unknown = h.app.bridge.poll_queues(sids, lease=q.get("ack") == "1", wait=wait)
    reply = {}
    if unknown:
        reply["unknown"] = unknown if multi else True
    if sub:
        text = (h.app.data / "submissions" / sub / "message.txt").read_text("utf-8")
        reply["submission"] = {"id": sub, "text": text}
        if multi:
            reply["sid"] = sid
        else:
            # 这个对话此刻的语言（2026-12-14）：Codex 每次取到页时记下，平板后来换了语言也跟上（以前只在登记时记一次）。
            # 只在给了页时带（空的报到回话照旧是 {}）；一次问几个对话的（Antigravity 的桥）不带：桥按页开头的标记认语言
            reply["aiLang"] = h.app.ai_lang(sid)
    elif not multi and not unknown and q.get("aiLang") == "1":
        # 没有页、报到时说了要（带 aiLang=1，Codex 的 mcp_server 这样带）：也带上此刻的语言。平板换了语言、还没交新的一页时，
        # Codex 自己生成的话（ink_wait 等不到时那句、本地的工具回话）也跟上（2026-12-14，外部审查第 8 条）。不带参数的照旧回 {}
        reply["aiLang"] = h.app.ai_lang(sid)
    if multi:
        reply["withdrawn"] = h.app.bridge.recent_withdrawn(sids)
    h.send_json(reply)


def bridge_ack(h, q):
    req = h.read_json()
    sid, sub = str(req.get("sid") or ""), str(req.get("id") or "")
    ok = h.app.bridge.ack(sid, sub)
    if ok:
        h.app.progress(sub, "delivered", sid)
    h.send_json({"ok": ok})


def bridge_progress(h, q):
    """插件报这一轮的进展（排队、Claude 在看、在改文件、结束）。"""
    app, req = h.app, h.read_json()
    sid = str(req.get("sid") or "")
    stage = str(req.get("stage") or "")
    sub = str(req.get("id") or "")
    if stage == "unreachable":
        with app.file_lock, app.bridge.cond:
            ok = sub in app.bridge.queues.get(sid, ()) and app.progress(sub, stage, sid)
    else:
        ok = stage in ("queued", "reading", "working", "done") and app.progress(sub, stage, sid)
    h.send_json({"ok": bool(ok)})


def bridge_active(h, q):
    req = h.read_json()
    h.app.bridge.mark_active(req.get("sid", ""), " ".join(str(req.get("hint") or "").split()))
    h.send_json({"ok": True})


def bridge_claim(h, q):
    """/ink here：平板上开着的这本改发到这个对话。也记成「指定过的对话」（列表里标「执行过 /ink」）；
    没选过对话的本子不再默认发给它：连着不止一个对话时第一次点「AI」由用户在平板上选（2026-11-17 用户定）。"""
    app, b = h.app, h.app.bridge
    sid = h.read_json().get("sid")
    b.set_preferred(sid)
    nb, key = (b.where or {}).get("nb"), (b.where or {}).get("key")
    if nb and sid:
        if app.push_target(nb, key):  # 推送本子里记了是谁推的页：改的是眼前这一页所在的那一组（2026-11-17），整本的不动
            app.bind_page_target(nb, key, sid)
        else:
            app.bind_target(nb, sid)
    h.send_json({"ok": True})


def bridge_bye(h, q):
    h.app.bridge.bye(h.read_json().get("sid", ""))
    h.send_json({"ok": True})


def bridge_reply(h, q):
    app = h.app
    req = h.read_json()
    meta = app.locate(req.get("sid", ""), req.get("submission"), req.get("page"))
    # 用户定的（2026-11-12）：只在本地的本子 Claude 也不往上写；拦下时那句不带书名（2026-11-16，原来开头是「《书名》这本」）
    app.ensure_writable(meta["nb"], "这一页所在的那本", "往上写批注", "写")
    # 逐条校验、按规则把关（短批注写长了收成圈号、write 的 anchor 写 end、另画 number 配圈号、缺理由的批改符号退回）：
    # 查出来的话接在工具结果后面告诉 Claude（notes）
    lang = app.ai_lang(str(req.get("sid") or ""))  # 工具结果后面接的话按写回的这个对话的语言
    kept, notes = settle_items(req.get("items") or [], lang)
    gap = prompt.text("GAP", lang)  # 几句退回的话接成一句报错：英文之间隔一个空格（中文照旧直接相连）
    if not kept:
        raise ValueError("items 里没有能写的批注" + ("：" + gap.join(notes) if notes else "（items 是空的）"))
    for k, it in [x for x in kept if x[1]["type"] == "result"]:  # 回报：s 编号换成建议的 id；对不上的不要
        ref = (meta.get("vx") or {}).get(str(it["anchor"]).lower())
        if ref:
            it["ref"] = ref
        else:
            kept.remove((k, it))
            notes.append(prompt.text("REPLY_BAD_RESULT", lang).format(k=k, s=it["anchor"]))
    items = [it for _, it in kept]
    if not items:
        raise ValueError("result 的 anchor 要填消息里「修改建议的决定」列出的 s 编号")
    for it in items:
        if it["type"] == "write" and "card" not in it:
            it["initialTier"] = meta.get("initialTier", "clear")
    rd = meta.get("redo") if isinstance(meta.get("redo"), dict) else None
    if rd and (rd.get("note") or card_no(rd.get("n"))):  # 目标档和原卡片取自投递，不能靠模型自己记住。
        if rd.get("note"):
            page = json.loads(app.load_page(meta["nb"], meta["page"]))
            dest = next((a for a in page.get("ai") or [] if isinstance(a, dict) and a.get("id") == rd["id"]), None)
            if (not dest or dest.get("erasedAt") or dest.get("dismissed")
                    or not (tier_note(app, meta["nb"], page, dest) or is_badge(dest))):
                raise ValueError("这一页上没有这条回答了（可能已擦掉），无法重写")
        for it in items:
            # 「再短点」的回应本来就短，AI 可能写成 note / question：也当成重写的那一段接在卡片下面（不然落成纸上另一条批注，
            # 卡片上的「已交」一直等不到）（2026-11-18，审查后加）
            if it["type"] in ("note", "question") and str(it.get("text") or "").strip():
                it["type"] = "write"
                for k in ("anchor", "box"):
                    it.pop(k, None)
            if it["type"] != "write" or ("card" in it and it["card"] != rd["n"]):
                continue
            if rd.get("note"):
                it.pop("card", None)
                it["cid"] = rd["id"]  # 简短档的圈号可以尚未分配，也可能在等回包时已经收回。
            else:
                it["card"] = rd["n"]
            if rd.get("want") in pages.TIERS:
                it["redo"] = rd["want"]
                it.update({k: rd[k] for k in ("startRev", "askAt") if k in rd})
                it.pop("q", None)
    if any(it["type"] == "write" and "card" in it for it in items):  # 回应卡片上的红字：那张卡片得在这一页上、没擦掉
        attach_cards(json.loads(app.load_page(meta["nb"], meta["page"])), items)
    if rd and rd.get("id"):  # 重写要接回原来那一条：交出去以后原来那条被擦了、这个圈号给了别的回答，就不接（2026-11-18，审查后加）
        for it in items:
            if it.get("redo") and it.get("cid") != rd["id"]:
                raise ValueError(f"圈号 {rd.get('n')} 原来那条回答已经不在这一页上了（用户擦掉或换过），这次重写不用写回了")
    # 这条回答答了哪道，只在这里判一次（2026-12-16，send-c）：① 组号不存在的那一条不收；② 没指明答哪道的 write 数这一页还没答的
    # 红笔问题，剩一道算答了它（answersRed 交给平板），剩两道以上不带 fold 的不收。放在重写、回应卡片的改写之后（那段会删 anchor、box），
    # 存图、写进待处理之前；kept 和 items 一起删（echo_full_reply 按 kept 的顺序对原样的条目）
    before = {k for k, _ in kept}
    kept, more = app.unknown_group_refs(meta, kept, req.get("items"), lang)
    lines_by_group = app.group_lines(meta, app.line_refs([it for _, it in kept]))
    groups, gx = app.line_anchors(meta, [it for _, it in kept], lines_by_group)
    kept, more2 = app.which_answers(meta, kept, req.get("items"), groups, gx, lang)
    # 这两步退回的那几条，前面 settle_items 说过的「当成长回答放在……旁边」「anchor 写了 end……」不再说（没写上，不放在哪；
    # 2026-12-16 独立审查后带队改：原来同一条既说放上了、又说没写上）
    gone = before - {k for k, _ in kept}
    notes = [n for n in notes if not any(about_item(n, k) for k in gone)] + more + more2
    items = [it for _, it in kept]
    if not items:
        raise ValueError("items 里没有能写的批注：" + gap.join(notes))
    for it in items:  # 图：把文件存进来（SVG 画成 PNG），平板、发给 Claude 的图、存回 PDF 都用这一份
        if it["type"] == "figure":
            it.update(app.store_figure(it.pop("path")))
    results = [x for x in items if x["type"] == "result"]
    eid = app.edit_of_round(meta["nb"], meta["id"]) if results else None
    for it in results if eid else ():  # 这几条是哪一次改文件改的：平板上撤回那一次时，「已改」写成「已撤回」
        it["edit"] = eid
    entry = {"req": meta["id"], "level": meta.get("level"), "items": items, "groups": groups, "gx": gx,
             "crop": meta.get("crop"), "sel": meta.get("sel"), "rot": meta.get("rot"), "t": int(time.time() * 1000)}
    author = app.author_of(req.get("sid"))  # 这一次写回的是谁（2026-11-17）：平板落下时抄到每一条上，存进页面数据
    if author:
        entry["author"] = author
    # 换键和入队在同一次 file_lock 里（2026-12-20 C19）：update_document 挪笔迹、换键的整段都拿着它，从 locate 到这里中间
    # （读页、存图）又换了版的，在这里按记录再换一次；换不过来在 mark_changed 以前抛（回给 AI 的话不带 unsure：什么都没写）
    with app.file_lock:
        app.relocate(meta)
        app.mark_changed()  # 从这里起写进了纸：之后再出错，回话带 unsure（客户端不会说「什么都没写」）
        app.add_pending(meta["nb"], meta["key"], entry)
        app.echo_full_reply(meta["nb"], meta["key"], entry, (req["items"][k - 1] for k, _ in kept))
    if results:  # 回报了的不再在之后的消息里提醒（B 组⑤）
        app.settle_owed([it["ref"] for it in results])
    missing = app.reads_owed(meta, items, lines_by_group)  # 红笔那几组、回应到的那几组还缺读法的：点名，不拦（B 组④）
    if missing:
        notes.append(prompt.text("REPLY_MISSING_READS", lang).format(ids=say("LIST_SEP", lang).join(missing)))
    label = app.page_label(meta["nb"], meta["page"])
    # key：那一页的键（页号会因插页、删页、换页序变）；shown：有没有纸上看得见的（只有读法的不在平板上出「别的页有新回答」的记号）
    app.bridge.emit("ai", nb=meta["nb"], page=meta["page"], key=meta["key"], shown=shown_items(items), req=meta["id"], label=label)
    app.progress(meta["id"], "replied", req.get("sid", ""))
    app.prep_shown(meta["id"], req.get("sid", ""), items)  # 分段计时：这一轮第一次有看得见的写回（只交读法的不算）
    print(f"[回写] {len(items)} 条 → {label}")
    # page 回给写回的那个 AI：按它的语言（label 照旧中文，平板的事件、日志用）
    page_for_ai = label if lang != "en" else app.page_label(meta["nb"], meta["page"], lang=lang)
    h.send_json({"ok": True, "count": len(items), "page": page_for_ai, "tabletOnline": app.bridge.tablet_online(), "notes": notes})


def bridge_show(h, q):
    """ink_show：把一个文件推成平板上的一页。2026-11-17 用户定：进推它的对话所在项目文件夹自己的那本推送本子（没有就新开一本），
    页上记下是谁推的；在这一页上点「AI」发回推它的对话（App.send_target），不再把整本绑给它。"""
    app = h.app
    req = h.read_json()
    sid = str(req.get("sid") or "")
    sess = dict(app.bridge.sessions.get(sid) or {})  # 没登记过的对话：当作没有文件夹
    by = {"sid": sid, "label": str(sess.get("label") or ""), "cwd": str(sess.get("cwd") or ""), "ai": str(sess.get("ai") or "Claude")}
    with app.push_lock:  # 同一个文件夹的两个对话同时推：不各开一本
        nb = app.push_book_of(by["cwd"])
        # 这个文件夹的推送本子设成了只在本地：不加页（2026-11-16 用户定），也不悄悄另开一本同文件夹的；Word、PPT 也不先转换。
        # 回给对话的话不带本子名
        if nb:
            app.ensure_writable(nb, "这个文件夹的推送本子", "往里推页面，这次什么都没推", "推")
        fresh = not nb
        if fresh:
            nb = app.new_push_book(by)
        try:
            i = app.add_board_page(req.get("path", ""), req.get("page"), req.get("title"), nb=nb, by=by)
        except Exception:
            if fresh:  # 第一页就没推成：刚开的这本不留
                app.drop_push_book(nb)
            raise
        app.mark_changed()  # 页已经加进推送本子：之后再出错，回话带 unsure
    title = app.board_index(nb)["pages"][i]["title"]
    shown = app.index_of_key(nb, f"p{i:04d}")
    name, folder = app.nb_title(nb), app.push_folder_title(nb)
    # folder：推的对话在哪个文件夹（平板上方的提示说明是哪个文件夹的对话推的；没有文件夹是空的）
    app.bridge.emit("show", nb=nb, page=shown, title=title, folder=folder)
    print(f"[推送] {title} → {name}")
    # nbTitle 回给推页的 AI：自带的本子名（「推送 · 文件夹名」）按它的语言说
    h.send_json({"ok": True, "nb": nb, "nbTitle": ai_name(name, app.ai_lang(sid)), "page": shown, "title": title,
                 "tabletOnline": app.bridge.tablet_online()})


def bridge_import(h, q):
    """ink_import：导入一份文档；导入过的（或指定替换某本）原地更新。另存出来的新文件（ink_edit 选了另存）导入时，
    原文件那本跟着换成它。原地更新时原文件自上次导入后变了、却没先备份：结果里带一句提醒（remind），不拦。

    要落到的那本「只在本地」（2026-11-16 用户定「拦住，也不列名字」）：拒绝，什么都不写——同一个原文件再导入时也不悄悄另建一本；
    Claude 明说 as_new 才另建（只在本地的那本不动）。同一个原文件导入成了几本时，先落到不是只在本地的那本。"""
    app = h.app
    req = h.read_json()
    path = req.get("path", "")
    if path and not Path(str(path)).is_file():  # 先查：给 AI 的那句带下一步（平板上导入时 import_document 那句照旧）
        raise ValueError(FILE_MISSING.format(path=path))
    target = app.resolve_nb(req["replace"], claude=True) if req.get("replace") else None
    which = "replace 指的那本"
    if not target and not req.get("as_new"):
        same = app.book_of_source(path, shared_first=True)
        if same:
            target, which = "book:" + same, "这个文件导入成的那本"
        else:
            target, which = app.saveas_book(path, shared_first=True), "原文件导入成的那本"
    if target:  # 同一个文件的新版本，或指定替换某本，或另存出来的那份：原地更新，笔迹保留
        app.ensure_writable(target, which, "往里导入、不换掉它，这次什么都没导入", "导入", "不要另建一本绕过去。")
        flush_tablet(app)
        remind = app.import_remind(target, path, str(req.get("sid") or ""))
        eid = app.pending_edit(path)  # 改完导入：记下是哪一次修改，平板上的提示条据此出「撤回这次修改」
        summary = app.update_document(target, path, edit=eid)
        app.bridge.emit("updated", nb=summary["id"], old=target, text=summary["text"], title=summary["title"], prev=summary["prev"])
        print(f"[更新] {summary['title']}：{summary['headline']}")
        info = app.notebook_info(summary["id"])
        # updated 回给导入的 AI：英文的另按这次的改动拼一句（App.change_headline）；平板的事件、日志照旧中文
        lang = app.ai_lang(str(req.get("sid") or ""))
        updated = summary["headline"] if lang != "en" else app.change_headline(summary["id"], "en")
        return h.send_json({"ok": True, "id": summary["id"], "title": info["title"], "pages": info["pages"], "updated": updated,
                            "tabletOnline": app.bridge.tablet_online(), "remind": remind})
    nb = app.import_document(path, req.get("title"), as_new=bool(req.get("as_new")))
    app.bind_target(nb, str(req.get("sid") or ""), only_new=True)  # 新导入的本子发给导入它的对话
    info = app.notebook_info(nb)
    app.bridge.emit("show", nb=nb, page=0, title=info["title"])
    print(f"[导入] {path} → {nb[5:]}")
    h.send_json({"ok": True, "id": nb, "title": info["title"], "pages": info["pages"],
                 "tabletOnline": app.bridge.tablet_online()})


def flush_tablet(app):
    """平板上刚写的几笔可能还没存（停笔 1.2 秒后才存）：让它先存一下。"""
    if app.bridge.tablet_online():
        app.bridge.emit("flush")
        time.sleep(1.6)


def bridge_snapshot(h, q):
    b = h.app.bridge
    req = h.read_json()
    wait = wait_arg(req.get("wait") or None, 15)
    if not b.tablet_online():
        raise ValueError("平板上没有打开草稿纸页面。请用户在平板上打开草稿纸再试；不用平板也想看纸上写了什么，可以改用 ink_scan 整本检测。")
    h.app.ensure_shareable((b.where or {}).get("nb"), "平板上开着的这一本")
    rid = uuid.uuid4().hex[:10]
    slot = {"done": threading.Event(), "result": None, "error": None, "sid": str(req.get("sid") or "")}
    b.snapshots[rid] = slot
    b.emit("snapshot", rid=rid)
    ok = slot["done"].wait(timeout=wait)
    b.snapshots.pop(rid, None)
    if slot.get("crash") is not None:  # 平板交回来了，服务处理它时出了没料到的错（api_snapshot 记下的）：不说成「平板没回应」
        ref = error_ref(slot["crash"], "快照：平板交回的这一页没处理成")  # 原话和 traceback 只进日志
        return h.send_json({"error": h.ai_error(SNAPSHOT_UNEXPECTED.format(ref=ref), "/bridge/snapshot", q), "unsure": True}, 500)
    if not ok:
        raise ValueError("平板没有及时回应（页面可能在后台或已锁屏）。可以请用户把草稿纸页面切到前台、解锁后再试；"
                         "也可以改用 ink_scan 整本检测（不用平板开着）。")
    if slot["error"]:
        raise ValueError(slot["error"])
    sub_id, text = slot["result"]
    h.send_json({"id": sub_id, "text": text})


def bridge_scan(h, q):
    app, b = h.app, h.app.bridge
    req = h.read_json()
    if req.get("nb"):  # 写全了名字、被拦下时，scan 里那句带的书名是 Claude 自己写的
        nb = app.resolve_nb(req["nb"], claude=True)
    else:  # 没写：检测平板上开着的那本（没开着就是草稿本，名字是固定的），拦下时不说书名
        nb = (b.where or {}).get("nb")
        app.ensure_shareable(nb, "平板上开着的这一本")
        nb = nb or "scratch"
        app.ensure_shareable(nb, "草稿本")
    pages_req = req.get("pages")
    if pages_req is not None and not isinstance(pages_req, list):
        pages_req = [pages_req]  # 单独一个页码
    if pages_req:  # 先验再用（scan 里拿 int() 换）：不对就回手写的话，不让 int() 的原话出去
        pages_req = [whole_number(p) for p in pages_req]
        if None in pages_req:
            raise ValueError("pages 要是页码（从 1 起的整数）或页码的列表")
    region = req.get("region") if isinstance(req.get("region"), list) and len(req["region"]) == 2 else None
    if region and box_numbers(region + [0, 0]) is None:
        raise ValueError("region 要是两个数 [y0, y1]（页面坐标）")
    flush_tablet(app)
    sub_id, text, count = app.scan(nb, pages_req or None, bool(req.get("only_new")), region, target=req.get("sid"))
    h.send_json({"id": sub_id, "text": text, "pages": count, "nb": nb})


def api_read_options(h, q):
    # 用请求体传当前读法，以免手写内容进入网址。按稳定页键找，旧页面无需迁移。
    q = h.read_json()
    with h.app.file_lock:  # 平板的键和交稿记录的键在同一次锁里换：中间换了版，两边会对到不同的版本上
        try:
            nb, page_key = tablet_op_page(h.app, str(q.get("nb") or ""), q.get("key"), _gen_arg(q))
        except BookChanged:
            nb = page_key = None  # 那一页在新版里没了：没有候选
        try:
            meta = h.app.load_submission(q.get("req", ""))
        except KeyError:
            meta = {}
        group = {}
        anchor = q.get("anchor", "").lower()
        if anchor.isdigit():
            anchor = "g" + anchor
        def key_now(key):
            # 文档页的记录带着 page_gen（2026-12-20 C19）：交稿以后换过版，按新旧页对照换成现在的键再和平板的键比；没了就对不上
            try:
                return h.app.record_key(meta["nb"], key, meta.get("page_gen"))[1]
            except BookChanged:
                return None

        if meta and nb and h.app.current_nb(meta.get("nb", "")) == nb:
            if meta.get("kind") == "scan":
                ent = next((e for e in meta["pages"].values() if key_now(e.get("key")) == page_key), {})
                group = dict(ent.get("recognition", {}).get(anchor, {}), bbox=ent.get("groups", {}).get(anchor))
            elif key_now(meta.get("page_key")) == page_key:
                group = next((g for g in meta.get("groups") or [] if g.get("id") == anchor), {})
    seen = {prompt.reading_key(q.get("text", ""))}
    options = []
    for value in prompt.group_readings(group):
        key = prompt.reading_key(value)
        if key and key not in seen:
            options.append(value.strip())
            seen.add(key)
    h.send_json({"options": options[:3], "recognition": recognition_values(group)})


def recognition_values(group):
    return list(dict.fromkeys(s.strip() for s in (group.get("reco") or [])
                              if isinstance(s, str) and s.strip()))


def confirm_options(guess, supplied, group):
    # 用户会直接点这些字。先留模型给的选项和猜读，再用同一组的首选补空位。
    options = {}
    # 只给了一个字符串的当一个选项（以前逐个字拆开）；数、对象这类不认（以前 for 一个数抛 TypeError，回成没料到的错）
    for value in [supplied] if isinstance(supplied, str) else supplied if isinstance(supplied, (list, tuple)) else []:
        text = str(value).strip()[:80]
        if text:
            options.setdefault(prompt.reading_key(text), text)
            if len(options) == 3:
                break
    if guess:
        key = prompt.reading_key(guess)
        if key in options:
            options[key] = guess
        else:
            options = {key: guess, **options}
    if group and len(options) < 3:
        readings = prompt.group_readings(group)
        if readings:
            text = readings[0].strip()[:80]
            options.setdefault(prompt.reading_key(text), text)
    return list(options.values())[:3]


def confirm_frame(loc, paper, lang="zh"):
    """确认卡片的框出了纸时说的那句：AI 给的 box 是按哪张图、多宽多高、什么单位算的。投递的图（单页的 crop.jpg、有拼接时的
    overview.png、整本检测那一页的 pNNN.png）按图文件实际的大小说；没有图的（平板当前那一页、重写请求）是页面坐标，说这张纸的范围。"""
    img = loc.get("image")
    if img:
        try:
            with Image.open(img) as im:
                w, h = im.size
            return say("CONFIRM_FRAME_IMAGE", lang).format(sub=loc["id"], name=Path(img).name, w=w, h=h)
        except (OSError, ValueError):
            pass
    cr = loc.get("crop") or {}
    if cr.get("scale", 1) == 1 and not cr.get("x0") and not cr.get("y0"):
        x0, y0, x1, y1 = (str(round(v)) for v in paper)
        return say("CONFIRM_FRAME_PAGE", lang).format(x0=x0, y0=y0, x1=x1, y1=y1)
    return say("CONFIRM_FRAME_PICTURE", lang).format(sub=loc["id"])  # 图不在了：说不出多大，不推


def confirm_crop(cr):
    """投递存的 crop（图里像素 ÷ scale + x0、y0 = 页面坐标）；缺了、坏了的当成页面坐标。"""
    try:
        x0, y0, s = float((cr or {}).get("x0", 0)), float((cr or {}).get("y0", 0)), float((cr or {}).get("scale", 1))
    except (TypeError, ValueError, AttributeError):
        return 0.0, 0.0, 1.0
    return (x0, y0, s) if all(map(math.isfinite, (x0, y0, s))) and s > 0 else (0.0, 0.0, 1.0)


def bridge_confirm(h, q):
    """Claude 拿不准某处字迹：在平板上弹一张确认卡片（附那一块的截图和候选）。

    box 出了纸（2026-12-15，用户定）：出一半的裁到纸内照发，整个在纸外（还有不是 4 个有限的数、宽或高是 0）的那一处不放上卡片，
    回话的 note 里点名是 AI 给的第几处、为什么、怎么改；一处都剩不下时回 400，不登记卡片、不发给平板（先判完，再截图、登记）。"""
    app, b = h.app, h.app.bridge
    req = h.read_json()
    sid = req.get("sid", "")
    given = req.get("questions")
    # 序号 k 在丢掉不是 dict 的之前就数好（从 1 数）：note 和拒绝的话按 AI 给的原序号点名
    raw = [(k, x) for k, x in enumerate(given if isinstance(given, list) else [], 1) if isinstance(x, dict)][:6]
    if not raw:
        raise ValueError("questions 不能为空")
    loc = app.locate(sid, req.get("submission"), req.get("page"))
    app.ensure_shareable(loc.get("nb"), "这一页所在的那本")
    lang = app.ai_lang(sid)
    page = json.loads(app.load_page(loc["nb"], loc["page"]))
    paper = app.confirm_paper(loc["nb"], loc["page"], page)[0]
    cx0, cy0, cs = confirm_crop(loc["crop"])
    kept, skipped, notes = [], [], []
    for k, x in raw:  # 第一遍：只定每一处的框，不截图、不登记
        bbox = None
        ref = str(x.get("anchor") or "").strip().lower()
        if ref.isdigit():
            ref = "g" + ref
        if ref in loc["groups"]:
            bbox = loc["groups"][ref]
            if x.get("box") is not None:
                notes.append(say("CONFIRM_BOX_UNUSED", lang).format(k=k, a=ref))
        elif x.get("box") is not None:
            bx = box_numbers(x["box"])
            if bx is None:
                skipped.append(say("CONFIRM_BOX_BAD", lang).format(k=k))
                continue
            (x0, x1), (y0, y1) = sorted(bx[0::2]), sorted(bx[1::2])
            if x1 <= x0 or y1 <= y0:
                skipped.append(say("CONFIRM_BOX_FLAT", lang).format(k=k))
                continue
            whole = [cx0 + x0 / cs, cy0 + y0 / cs, cx0 + x1 / cs, cy0 + y1 / cs]
            bbox = [max(whole[0], paper[0]), max(whole[1], paper[1]), min(whole[2], paper[2]), min(whole[3], paper[3])]
            if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
                skipped.append(say("CONFIRM_BOX_OUT", lang).format(k=k))
                continue
            if bbox != whole:
                notes.append(say("CONFIRM_CLIPPED", lang).format(k=k))
        kept.append((k, x, ref, bbox))
    why = say("CONFIRM_WHY_SEP", lang).join(skipped)
    if not kept:  # 一处都发不了：什么都没动，手写的 400（不带 unsure）
        return h.send_json({"error": say("CONFIRM_NONE", lang).format(why=why, frame=confirm_frame(loc, paper, lang))}, 400)
    if skipped:
        pairs = [say("CONFIRM_PAIR", lang).format(n=n, k=k) for n, (k, *_) in enumerate(kept, 1) if n != k]
        notes[:0] = [say("CONFIRM_SKIPPED", lang).format(why=why, frame=confirm_frame(loc, paper, lang))] + (
            [say("CONFIRM_RENUMBER", lang).format(pairs=say("CONFIRM_PAIR_SEP", lang).join(pairs))] if pairs else [])
    cid = uuid.uuid4().hex[:10]
    questions = []
    current = dict(pages.group_strokes(pages.ink(page)))
    for _, x, ref, bbox in kept:
        guess = str(x.get("guess") or "").strip()[:80]
        reading = loc["recognition"].get(ref) if ref in loc["groups"] else None
        opts = confirm_options(guess, x.get("options"), dict(reading, bbox=bbox) if reading else None)
        qq = {"question": str(x.get("question") or "").strip()[:200] or CONFIRM_ASK, "guess": guess,
              "options": opts, "anchor": ref if ref in loc["groups"] else None, "bbox": bbox, "img": None}
        qq["recognition"] = recognition_values(reading or {})
        source = loc["gx"].get(ref) or {}
        if bbox and source.get("ids"):
            matched = pages.sent_groups([dict(id=ref, ids=source["ids"], bbox=bbox)], page).get(ref)
            if matched and any({s["id"] for s in ss} == {s["id"] for s in matched} for ss in current.values()):
                qq["version"] = paragraphs.version(matched)
        # 图按卡片上的位置编号（平板按位置取 /api/confirm-img?k=）；笔迹编号的框万一不在纸上就不截，卡片照发（暂定）
        img = app.confirm_snippet(cid, len(questions), loc["nb"], loc["page"], bbox, page) if bbox and fitz is not None else None
        if img is not None:
            qq["img"] = str(img)
            qq["iw"], qq["ih"] = png_size(qq["img"])  # 平板按这个大小先留好位置，图载入时卡片不跳高
        questions.append(qq)
    label = b.sessions.get(sid, {}).get("label", "")
    # 登记和换键在同一次 file_lock 里（2026-12-20 C19）：从 locate 到这里（截图）中间又换了版的，按记录再换一次；
    # 登记以后再换版，由 update_document（follow_update）在它挪笔迹的那次持锁里跟着换卡片的键
    with app.file_lock:
        app.relocate(loc)
        # key：那一页的键。卡片可能挂很久（重启后还在）：这期间插页、删页、挪页，平板上的页号和晚到的回答都按它找那一页
        c = {"id": cid, "sid": sid, "label": label, "nb": loc["nb"], "page": loc["page"], "key": loc["key"],
             "submission": loc["id"], "where": app.page_label(loc["nb"], loc["page"]), "groups": [{"id": k, "bbox": v} for k, v in loc["groups"].items()],
             "questions": questions, "answers": None, "done": threading.Event(), "late": False, "t": time.time()}
        app.mark_changed()  # 登记了：之后出的错，卡片可能已经到了平板（带 unsure）
        b.confirms[cid] = c
    for old in [k for k, v in b.confirms.items() if time.time() - v["t"] > 6 * 3600]:
        b.confirms.pop(old, None)
    b.emit("confirm", id=cid)
    b.persist()
    print(f"[确认] {len(questions)} 处 → {c['where']}" + (f"（没放上 {len(skipped)} 处）" if skipped else ""))
    # where 回给问的那个 AI：按它的语言（卡片上的 where 照旧中文，平板显示）
    out = {"id": cid, "tabletOnline": b.tablet_online(), "where": confirm_for_ai(app, c, lang)["where"]}
    if notes:  # 哪几处没放上、哪几处裁过、box 没用上：客户端放在工具结果的最前面
        out["note"] = say("CONFIRM_NOTE_SEP", lang).join(notes)
    h.send_json(out)


def bridge_confirm_wait(h, q):
    """等用户回答确认卡片（每次最多挂 25 秒）。last=true：这次再等不到，之后的回答作为新消息送进对话。"""
    b = h.app.bridge
    req = h.read_json()
    c = b.confirms.get(str(req.get("id") or ""))
    if not c:
        raise KeyError("没有这张确认卡片（编号不对，或者已经过期、被清掉了）。不用再等它的回答；还要问的话重新发一张。")
    # wait 给 0 就是不等（平板不在线时插件只来记一下「不等了」）；以前 0 被当成没给、白等 25 秒
    wait = wait_arg(req.get("wait"), CONFIRM_WAIT_S)
    c["done"].wait(timeout=max(0.0, min(CONFIRM_WAIT_S, wait)))
    with h.app.file_lock:  # 和 answer_confirm 记回答用同一把锁：不会落在「刚答、还没记下不等了」的空当里
        waiting = c["answers"] is None
        if waiting and req.get("last"):
            h.app.mark_changed()
            c["late"] = True
    if waiting and req.get("last"):
        b.persist()
    # recover：上一次等的请求断了，对方补来的一次。之前已经记了「不等了」才答的，回答已作为新消息送出去，这里不再给一遍
    # （卡片因换版撤下的也一样：记了「不等了」以后才撤的，已经发过一条消息告诉它，见 withdraw_gone_confirms）
    if waiting or (req.get("recover") and c["late"]):
        return h.send_json({"pending": True, "tabletOnline": b.tablet_online()})
    lang = h.app.ai_lang(c.get("sid"), tablet=c.get("tabletLang"))
    if c.get("gone"):  # 换版时那一页在新版里没了，卡片撤下了（App.follow_update，2026-12-20 C19）
        return h.send_json({"answers": c["answers"], "gone": True,
                            "text": say("CONFIRM_GONE", lang).format(where=confirm_for_ai(h.app, c, lang)["where"])})
    h.send_json({"answers": c["answers"], "text": prompt.build_confirm_answer(confirm_for_ai(h.app, c, lang), c["answers"], lang=lang)})


def bridge_ask(h, q):
    """Claude 用 ink_ask 发一张问话卡片到平板：question（0–4 个短选项，handwrite 为 false 时不能手写）或 result（纸上放不下的结果）。
    平板不在线就不发，返回 {offline: true}：不排队到以后，Claude 改在对话里问。"""
    app = h.app
    req = h.read_json()
    sid = str(req.get("sid") or "")
    question, result = str(req.get("question") or "").strip(), str(req.get("result") or "").strip()
    if bool(question) == bool(result):
        raise ValueError("question 和 result 要给一个、只给一个：问问题和给结果分两张卡片")
    opts = req.get("options") or []
    if not isinstance(opts, list):
        raise ValueError("options 是几个短选项的列表")
    card = app.post_card(sid, "result" if result else "question", question=question, options=opts,
                         write=req.get("handwrite") is not False, text=result)
    if card is None:
        return h.send_json({"offline": True})
    print(f"[问话] {card['id']} → 平板：" + (f"结果（{len(card['text'])} 字）" if result else f"「{card['question'][:30]}」"))
    h.send_json({"id": card["id"], "tabletOnline": True})


def bridge_ask_wait(h, q):
    """等用户回答问话卡片（每次最多挂 25 秒）：答了返回 {answer, text}，没答返回 {pending: true}。
    last=true：这次再等不到就不等了，之后的回答作为一条新消息送进对话。"""
    app = h.app
    req = h.read_json()
    cid = str(req.get("id") or "")
    wait = wait_arg(req.get("wait"), ASK_WAIT_S)
    ans = app.wait_card(cid, min(ASK_WAIT_S, wait), last=bool(req.get("last")), recover=bool(req.get("recover")))
    if ans is None:
        return h.send_json({"pending": True, "tabletOnline": app.bridge.tablet_online()})
    c = app.bridge.asks[cid]
    h.send_json({"answer": ans, "text": prompt.build_ask_answer(c, ans, lang=app.ai_lang(c.get("sid"), tablet=c.get("tabletLang")))})


def bridge_edit(h, q):
    """Claude 改文件之前（ink_edit）：带 mode（overwrite / saveas）就直接办（覆盖前备份，或另存一份）；没带就在平板顶上问
    覆盖还是另存，返回 {ask: 卡片编号}，插件再连着调 /bridge/edit-wait 等；平板不在线返回 {offline, text}。"""
    app, req = h.app, h.read_json()
    sid, path, mode = str(req.get("sid") or ""), req.get("path"), req.get("mode")
    if mode in (None, ""):
        return h.send_json(app.ask_edit(sid, path))
    h.send_json(app.begin_edit(sid, path, str(mode)))


def bridge_edit_wait(h, q):
    """等「覆盖还是另存」卡片的回答（每次最多挂 25 秒）：选了就办好，返回该改哪个文件；没选返回 {pending, text}。
    last=true：这次再等不到就不等了，之后的回答作为一条新消息送进对话。"""
    app, req = h.app, h.read_json()
    wait = wait_arg(req.get("wait"), ASK_WAIT_S)
    h.send_json(app.edit_wait(str(req.get("id") or ""), min(ASK_WAIT_S, wait), last=bool(req.get("last"))))


def api_book_undo_info(h, q):
    """平板上点「撤回」：先取上一次修改的情况（确认那一句按它写；文件那之后又改过的，确认时要说明）。"""
    h.send_json(h.app.undo_info(q.get("nb", "")))


def api_book_undo(h, q):
    """平板上确认了撤回：{nb, id（确认时看到的那一次）, changed（确认时说没说「又改过」）}。"""
    app, req = h.app, h.read_json()
    changed = req.get("changed") if isinstance(req.get("changed"), bool) else None
    h.send_json(app.undo_book(str(req.get("nb") or ""), str(req.get("id") or "") or None, changed))


def bridge_offer(h, q):
    app = h.app
    req = h.read_json()
    sid = req.get("sid", "")
    files = [f for f in (req.get("files") or []) if isinstance(f, dict)][:30]
    label = app.bridge.sessions.get(sid, {}).get("label", "")
    added = app.add_offers(sid, label, files)
    if added:
        app.bridge.emit("offers", label=label, names=[o["name"] for o in added])
        print(f"[新文件] {label}：{'、'.join(o['name'] for o in added)}")
    h.send_json({"ok": True, "added": len(added), "tabletOnline": app.bridge.tablet_online()})


def bridge_ping(h, q):
    # aiLang：不带对话时 AI 读的话用的语言（App.ai_lang(None)）：还没登记就要定语言的地方用（Codex、桥回 tools/list 时，插件注册工具时）
    h.send_json({"ok": True, "app": "inkthink", "version": 2, "aiLang": h.app.ai_lang(None)})


API = {
    ("GET", "/api/config"): api_config,
    ("GET", "/api/notebooks"): api_notebooks,
    ("GET", "/api/notebook"): api_notebook,
    ("POST", "/api/notebook/addpage"): api_add_page,
    ("GET", "/api/page"): api_get_page,
    ("PUT", "/api/page"): api_put_page,
    ("GET", "/api/pending"): api_pending,
    ("GET", "/api/bookpage"): api_book_page,
    ("GET", "/api/boardbg"): api_board_bg,
    ("POST", "/api/upload"): api_upload,
    ("GET", "/api/sessions"): api_sessions,
    ("POST", "/api/target"): api_target,
    ("POST", "/api/send"): api_send,
    ("GET", "/api/events"): api_events,
    ("POST", "/api/snapshot"): api_snapshot,
    ("POST", "/api/where"): api_where,
    ("POST", "/api/send-all"): api_send_all,
    ("POST", "/api/prep-time"): api_prep_time,
    ("POST", "/api/redo"): api_redo,
    ("POST", "/api/answer/full"): api_answer_full,
    ("GET", "/api/new-pages"): api_new_pages,
    ("GET", "/api/figure"): api_figure,
    ("POST", "/api/read-options"): api_read_options,
    ("GET", "/api/confirms"): api_confirms,
    ("GET", "/api/confirm-img"): api_confirm_img,
    ("POST", "/api/confirm-answer"): api_confirm_answer,
    ("GET", "/api/asks"): api_asks,
    ("POST", "/api/ask-answer"): api_ask_answer,
    ("POST", "/api/ask-ignore"): api_ask_ignore,
    ("POST", "/api/cards/ignore-all"): api_cards_ignore_all,
    ("POST", "/api/book-update"): api_book_update,
    ("POST", "/api/book/save-pdf"): api_save_pdf,
    ("GET", "/api/book/undo"): api_book_undo_info,
    ("POST", "/api/book/undo"): api_book_undo,
    ("POST", "/api/pair"): api_pair,
    ("POST", "/api/page/insert"): api_page_insert,
    ("POST", "/api/page/delete"): api_page_delete,
    ("GET", "/api/page/hidden"): api_page_hidden,
    ("POST", "/api/page/restore"): api_page_restore,
    ("POST", "/api/page/move"): api_page_move,
    ("POST", "/api/page/copy"): api_page_copy,
    ("GET", "/api/thumb"): api_thumb,
    ("GET", "/api/pad-pdf"): api_pad_pdf,
    ("POST", "/api/notebook/new"): api_notebook_new,
    ("POST", "/api/notebook/copy"): api_notebook_copy,
    ("POST", "/api/notebook/delete"): api_notebook_delete,
    ("POST", "/api/notebook/setting"): api_notebook_setting,
    ("POST", "/api/notebook/target"): api_notebook_target,
    ("POST", "/api/notebook/rename"): api_notebook_rename,
    ("GET", "/api/folders"): api_folders,
    ("POST", "/api/folders/new"): api_folder_new,
    ("POST", "/api/folders/rename"): api_folder_rename,
    ("POST", "/api/folders/delete"): api_folder_delete,
    ("POST", "/api/folders/move"): api_folder_move,
    ("POST", "/api/folders/place"): api_folder_place,
    ("GET", "/api/offers"): api_offers,
    ("GET", "/api/files"): api_files,
    ("POST", "/api/files/import"): api_files_import,
    ("GET", "/api/zotero"): api_zotero,
    ("POST", "/api/zotero/import"): api_zotero_import,
    ("POST", "/api/offer-accept"): api_offer_accept,
    ("POST", "/api/offer-dismiss"): api_offer_dismiss,
}

# 本机管理页（/qr）用的几个 /bridge/ 接口：给人看的，报错不按 AI 的语言换（Handler.ai_error）
BRIDGE_HUMAN = {"/bridge/devices", "/bridge/devices/revoke", "/bridge/code/rotate", "/bridge/stop", "/bridge/offline-reset"}

BRIDGE = {
    ("GET", "/bridge/ping"): bridge_ping,
    ("POST", "/bridge/offline-reset"): bridge_offline_reset,
    ("POST", "/bridge/hello"): bridge_hello,
    ("GET", "/bridge/status"): bridge_status,
    ("GET", "/bridge/poll"): bridge_poll,
    ("POST", "/bridge/active"): bridge_active,
    ("POST", "/bridge/ack"): bridge_ack,
    ("POST", "/bridge/progress"): bridge_progress,
    ("GET", "/bridge/devices"): bridge_devices,
    ("POST", "/bridge/devices/revoke"): bridge_device_revoke,
    ("POST", "/bridge/code/rotate"): bridge_code_rotate,
    ("POST", "/bridge/stop"): bridge_stop,
    ("POST", "/bridge/claim"): bridge_claim,
    ("POST", "/bridge/bye"): bridge_bye,
    ("POST", "/bridge/reply"): bridge_reply,
    ("POST", "/bridge/show"): bridge_show,
    ("POST", "/bridge/snapshot"): bridge_snapshot,
    ("POST", "/bridge/import"): bridge_import,
    ("POST", "/bridge/scan"): bridge_scan,
    ("POST", "/bridge/confirm"): bridge_confirm,
    ("POST", "/bridge/confirm-wait"): bridge_confirm_wait,
    ("POST", "/bridge/ask"): bridge_ask,
    ("POST", "/bridge/ask-wait"): bridge_ask_wait,
    ("POST", "/bridge/edit"): bridge_edit,
    ("POST", "/bridge/edit-wait"): bridge_edit_wait,
    ("POST", "/bridge/offer"): bridge_offer,
}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # Windows 上允许复用会让两个实例抢同一个端口


HANDSHAKE_TIMEOUT = 15  # 秒：HTTPS 连上以后这么久还没握完手就关掉这条连接（手机网络慢，给宽一点；暂定）


class TlsFiles:
    """config.json 里的证书和私钥（2026-12-13 第四步第一批阶段 1）。每接一条新连接前看一眼两个文件的修改时间和大小，
    变了就重新加载：续期换了证书不用重启。新的加载不了就接着用原来的，同一对文件只说一次。"""

    def __init__(self, cert, key):
        self.cert, self.key = Path(cert), Path(key)
        self.lock = threading.Lock()
        self.ctx = None
        self.sig = None   # 现在用着的那一对文件的（修改时间、大小）
        self.bad = None   # 加载不了的那一对：没再变就不重试、不再打印

    def _sig(self):
        try:
            a, b = self.cert.stat(), self.key.stat()
        except OSError:
            return "missing"
        return (a.st_mtime_ns, a.st_size, b.st_mtime_ns, b.st_size)

    def _build(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.set_alpn_protocols(["http/1.1"])
        # 私钥带口令时不让 OpenSSL 在控制台上问（会卡住启动）：给空口令，解不开就当加载不了
        ctx.load_cert_chain(str(self.cert), str(self.key), password=lambda: b"")
        return ctx

    def context(self):
        """现在该用的 SSLContext；一次也没加载成功过时是 None。"""
        sig = self._sig()
        with self.lock:
            if sig != self.sig and sig != self.bad:
                try:
                    if sig == "missing":
                        raise FileNotFoundError("证书或私钥文件不在了")
                    ctx = self._build()
                except (OSError, ValueError) as e:  # ssl.SSLError 也是 OSError；不打印文件内容，只说原因
                    self.bad = sig
                    if self.ctx is None:
                        print(f"[HTTPS] 证书或私钥加载不了（{type(e).__name__}：{e}），这次不开 HTTPS，只开 http", flush=True)
                    else:
                        print(f"[HTTPS] 证书或私钥改了，但新的加载不了（{type(e).__name__}：{e}），接着用原来的证书", flush=True)
                else:
                    if self.ctx is not None:
                        print("[HTTPS] 证书换了，新连接已用上新的", flush=True)
                    self.ctx, self.sig, self.bad = ctx, sig, None
            return self.ctx


class TlsServer(Server):
    """HTTPS 那个端口。监听的 socket 不包成 TLS：accept() 只拿原始连接，握手放到每条连接自己的线程里做、带超时，
    一个连上不说话的客户端只占它自己那个线程，不挡别人（整个包起来的话握手在 accept() 里，会挡住所有人）。"""

    def __init__(self, address, handler, tls):
        self.tls = tls
        super().__init__(address, handler)

    def process_request_thread(self, request, client_address):
        conn = self._handshake(request)
        if conn is None:
            self.shutdown_request(request)
            return
        super().process_request_thread(conn, client_address)

    def _handshake(self, raw):
        ctx = self.tls.context()
        if ctx is None:
            return None
        try:
            raw.settimeout(HANDSHAKE_TIMEOUT)
            conn = ctx.wrap_socket(raw, server_side=True, do_handshake_on_connect=False)
        except OSError:
            return None
        try:
            conn.do_handshake()
        except OSError:  # 超时、对方不是 HTTPS、证书不认……关掉这条连接，不打印
            conn.close()
            return None
        return conn  # 之后的超时由 Handler.timeout 管（setup 里设）

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ssl.SSLError, ConnectionError, TimeoutError)):
            return  # 对方半路断开之类：常见，不打印长栈
        super().handle_error(request, client_address)


def start_https(app):
    """config.json 里配了证书和私钥、加载成功、端口占得上，才在 app.host 上另开 HTTPS（https_port）；
    返回开起来的服务（已在后台线程里跑），没开返回 None。http 那个端口不管这里开没开都照旧。"""
    if not app.tls_paths:
        return None
    tls = TlsFiles(*app.tls_paths)
    if tls.context() is None:
        return None
    try:
        httpd = TlsServer((app.host, app.https_port), Handler, tls)
    except OSError as e:
        print(f"[HTTPS] 端口 {app.https_port} 用不了（{e}），这次不开 HTTPS，只开 http", flush=True)
        return None
    app.https = tls
    app.https_port = httpd.server_address[1]
    app.servers.append(httpd)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def no_power_throttling():
    """Windows 11 会给没有窗口的后台进程开「节能降速」（EcoQoS）：本机 PP-OCR 一次发送从 0.4 秒拖到 4 秒，
    PDF 渲染也跟着慢（2026-11-02 实测）。服务启动时关闭降速，PDF 渲染、Windows 识别也受益。别的系统、老 Windows 上什么也不做。"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class State(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        s = State(1, 1, 0)  # 版本 1；管「执行速度」这一项；状态 0 = 不降速
        return bool(k32.SetProcessInformation(k32.GetCurrentProcess(), 4, ctypes.byref(s), ctypes.sizeof(s)))  # 4 = ProcessPowerThrottling
    except (OSError, AttributeError):
        return False


def print_tablet_urls(app):
    """启动时打印平板打开的地址。出门也能用开着时先打印页面地址（2026-12-13），局域网的照旧在后面。"""
    if app.away_origins():
        print("平板浏览器打开（固定地址，在家、出门都用这一个）：")
        print(f"  {app.tablet_url()}")
    if app.host in ("0.0.0.0", ""):
        print("平板浏览器打开（和电脑连同一个 Wi-Fi）：")
        for n, ip in enumerate(lan_ips()):
            print(f"  http://{ip}:{app.port}/?k={app.code}" + ("" if n == 0 else "   ← 上面那个打不开再试"))
        if app.stable_url():
            print(f"  {app.stable_url()}   ← 固定地址，IP 变了也能用（有的网络不支持）")


def main():
    no_power_throttling()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", line_buffering=True)
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="InkThink 中转服务")
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("--open", action="store_true", help="启动后在电脑浏览器打开二维码页")
    ap.add_argument("--config", help="配置文件路径（默认 config.json）")
    ap.add_argument("--data", help="数据目录（默认 data/）")
    ap.add_argument("--books", help="PDF 书目录（默认 books/）")
    ap.add_argument("--log", help="输出追加到这个文件（后台启动时用；没有控制台）")
    args = ap.parse_args()
    if args.log:
        sys.stdout = sys.stderr = open(args.log, "a", encoding="utf-8", buffering=1)
    # 程序在 PyMuPDF 等底层代码里崩溃时，也把出错位置写进日志（不然进程直接消失，什么也查不到）
    faulthandler.enable(file=sys.stderr)

    app = App(args)
    Handler.app = app
    try:
        httpd = Server((app.host, app.port), Handler)
    except OSError as e:
        sys.exit(f"端口 {app.port} 用不了（{e}）。是不是已经开着一个了？")
    app.servers.append(httpd)
    https = start_https(app)

    print(f"InkThink 中转服务已启动 {datetime.now().isoformat(timespec='seconds')} pid={os.getpid()}"
          "（不调用模型 API；由 Claude Code 里的 inkpad 插件接入对话）")
    atexit.register(lambda: print(f"服务退出 {datetime.now().isoformat(timespec='seconds')}", flush=True))
    if fitz is None:
        print("  （没装 PyMuPDF，只能用草稿本，不能打开 PDF）")
    print_tablet_urls(app)
    if https:
        print(f"HTTPS 也开着：端口 {app.https_port}" + ("（出门也能用开着，页面地址在上面）"
                                                   if app.away_origins() else "（config.json 里没有 https:// 的 page_url，出门也能用没开）"))
    print(f"电脑上看二维码：http://127.0.0.1:{app.port}/qr")
    print(f"数据：{app.data}    PDF 书：{app.books}")
    def watch_queues():
        while True:
            time.sleep(5)
            try:
                app.sweep_unreachable()
            except Exception as e:  # noqa: BLE001 - 这一次没查成，下一次接着查；这个线程不能停
                print(f"[投递] 检查没人接的页时出错：{e}")

    threading.Thread(target=watch_queues, daemon=True).start()
    backup.start_loop(app.data, app.books)  # 每天一份备份，放 data/backups/daily/
    if app.paper_dir:
        print(f"原稿、往来稿导出到：{app.paper_dir}")
        threading.Thread(target=app.export_stale_papers, daemon=True).start()
    (app.data / "stopped.flag").unlink(missing_ok=True)  # 这次是有意启动的
    print("按 Ctrl+C 停止。")
    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(f"http://127.0.0.1:{app.port}/qr")).start()
    try:
        httpd.serve_forever()
        print("已停止。")
    except KeyboardInterrupt:
        print("已停止。")


if __name__ == "__main__":
    main()
