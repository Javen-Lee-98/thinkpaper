"""阶段 0 的计时脚本：每次投递从「平板发出」到「第一次写回」用了多久，一轮多长，投递有多胖。

数据来源（只读）：
- data/submissions/<投递编号>/：message.txt 的字数、图片的像素；编号里带着平板发出的本地时间；
- Claude Code 的对话记录（~/.claude/projects/*/*.jsonl）：投递作为用户消息进入对话的时间、
  第一次调用 mcp__inkpad__ink_reply 的时间、这一轮最后一条回复的时间。

token 是估计：文字按每字约 1 个 token；图片按每 28×28 像素 1 个视觉 token（长边超过 2576 时先按比例缩到 2576），
和 docs/archive/research/2026-10-25-recognition-and-speed.md 的算法一样。

用法：
    .venv\\Scripts\\python.exe tools\\timing.py [--data data] [--projects 目录 ...] [--since 2026-10-20] [--csv 输出.csv]

分段（--segments）：只读对话记录、不读 data/，把「进对话 → 第一次 ink_reply」拆成取图、想、写、落纸四段：
    .venv\\Scripts\\python.exe tools\\timing.py --segments [--projects 目录 ...] [--since 日期] [--until 日期]
        [--project-glob 式子 ...] [--exclude-project-glob 式子 ...] [--turns 逐轮.csv 或 .json]
    默认不算实验沙盒（主仓库旁边「<仓库名>-work」文件夹里的 tmp 下面，无头 claude -p 的记录在那里；
    对应的项目文件夹名在运行时由这个路径算出来，见 sandbox_globs()）；
    给了 --project-glob 就只算合式子的文件夹，不再默认排除。日期按本机时区的日子算，含头含尾。

第一次写回成功（--first-ok，B-3）：只读对话记录、不读 data/，切轮和筛法同 --segments，交稿连英文「[ThinkPaper]」开头的也认：
    .venv\\Scripts\\python.exe tools\\timing.py --first-ok [--projects 目录 ...] [--since 日期] [--until 日期] [--today 日期]
        [--project-glob 式子 ...] [--exclude-project-glob 式子 ...]
    只出秒数、轮数，不出项目文件夹名。

交页准备（--prep，2026-12-15 分段计时）：只读服务记的 data/metrics/prep.jsonl（server.py、preptime.py 写的），
按主线程各段、线程池里的几段、等锁、哪一家接的、平板量的两段列次数、中位、90 分位、最长：
    .venv\\Scripts\\python.exe tools\\timing.py --prep [--data data] [--since 2026-12-16]
    只出次数和秒数，不出投递编号、对话编号。

只输出编号和数字，不输出投递内容。
"""
import argparse
import csv
import fnmatch
import functools
import json
import math
import re
import statistics
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SUB_RE = re.compile(r'submission="(\d{8}-\d{6}-[0-9a-f]{4})"')
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}


def image_tokens(path):
    with Image.open(path) as im:
        w, h = im.size
    k = min(1.0, 2576 / max(w, h))
    return round(w * k * h * k / 784)


def load_submissions(data):
    """{编号: {sent: 平板发出的时刻（UTC）, chars, images, tokens}}"""
    out = {}
    for d in sorted((data / "submissions").iterdir()):
        msg = d / "message.txt"
        if not msg.is_file():
            continue
        try:
            sent = datetime.strptime(d.name[:15], "%Y%m%d-%H%M%S").astimezone().astimezone(timezone.utc)
        except ValueError:
            continue
        chars = len(msg.read_text("utf-8"))
        imgs = [p for p in d.iterdir() if p.suffix.lower() in IMG_EXT]
        itok = sum(image_tokens(p) for p in imgs)
        out[d.name] = {"sent": sent, "chars": chars, "images": len(imgs), "tokens": chars + itok}
    return out


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(x.get("text", "") for x in content if isinstance(x, dict) and x.get("type") == "text")
    return ""


def is_prompt(entry):
    """用户新发起的一轮（不是工具结果）。"""
    c = (entry.get("message") or {}).get("content")
    if isinstance(c, str):
        return True
    return isinstance(c, list) and any(isinstance(x, dict) and x.get("type") == "text" for x in c) \
        and not any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c)


def scan_transcript(path, subs):
    """在一份对话记录里找投递：{编号: {arrived, first_reply, turn_end, file}}"""
    entries = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if '"type":"user"' not in line and '"type":"assistant"' not in line and '"type": "user"' not in line \
                    and '"type": "assistant"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("type") in ("user", "assistant") and e.get("timestamp"):
                entries.append(e)
    found = {}
    for i, e in enumerate(entries):
        if e["type"] != "user" or not is_prompt(e):
            continue
        m = SUB_RE.search(text_of((e.get("message") or {}).get("content")))
        if not m or m.group(1) not in subs or "【草稿纸" not in text_of((e.get("message") or {}).get("content")):
            continue
        sid = m.group(1)
        first, end = None, None
        for e2 in entries[i + 1:]:
            if e2["type"] == "user" and is_prompt(e2):
                break
            if e2["type"] == "assistant":
                end = ts(e2["timestamp"])
                c = (e2.get("message") or {}).get("content")
                if first is None and isinstance(c, list) and any(
                        isinstance(x, dict) and x.get("type") == "tool_use" and str(x.get("name", "")).endswith("ink_reply") for x in c):
                    first = ts(e2["timestamp"])
        found.setdefault(sid, {"arrived": ts(e["timestamp"]), "first_reply": first, "turn_end": end, "file": path.name})
    return found


def load_rounds(data):
    """第 3 阶段起服务记下的每一轮进展（data/metrics/rounds.jsonl）：{投递编号: {这一步: 毫秒时刻}}，每步取第一次。"""
    f = data / "metrics" / "rounds.jsonl"
    out = {}
    if not f.is_file():
        return out
    for line in f.read_text("utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        out.setdefault(r.get("id"), {}).setdefault(r.get("stage"), r.get("t"))
    return out


def summary(name, vals, unit):
    vals = [v for v in vals if v is not None]
    if not vals:
        return f"| {name} | — | — | — | 0 |"
    q = sorted(vals)
    return f"| {name} | {statistics.median(q):.0f} {unit} | {q[0]:.0f}–{q[-1]:.0f} {unit} | {statistics.mean(q):.0f} {unit} | {len(q)} |"


# ---------- 分段（--segments）：只读 Claude Code 的对话记录 ----------
# 对话记录里每一行的时刻是这一块「写完」的时刻（2026-12-07 核过）。定义照 2026-12-05 的初量（timing-first-cut.py）：
#   取图 prep  = 交稿那一行 → 产出第一次 ink_reply 的那次请求（这之前最后一行 type == "api-request"）
#   想   think = 那次请求 → 那条消息里最后一个 thinking/text 块那一行（没有这种块记「无」）
#   写   write = 想完 → 调 ink_reply 的那一行 assistant
#   落纸 land  = 调 ink_reply 那一行 → 它的 tool_result 那一行
#   总   total = 交稿 → 调 ink_reply；全部写完 all_done = 交稿 → 这一轮最后一行 assistant
MARK = "【草稿纸】"
IMG_READ_EXT = (".png", ".jpg", ".jpeg")
SEGMENTS = (("prep", "取图"), ("think", "想"), ("write", "写"), ("land", "落纸"))
SEG_KEYS = tuple(k for k, _ in SEGMENTS)
ID_RE = re.compile(r'submission="([0-9A-Za-z][0-9A-Za-z_.:-]{0,63})"')
TURN_FIELDS = ("project", "session", "submission", "date", "arrived", "status", "group",
               "prep_s", "think_s", "write_s", "land_s", "total_s", "all_done_s", "images", "other_tools", "requests")


def blocks(row):
    c = (row.get("message") or {}).get("content")
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def first_text(row):
    """用户行的文字：内容是字符串时就是它，是块的列表时取第一个 text 块。"""
    c = (row.get("message") or {}).get("content")
    if isinstance(c, str):
        return c
    for b in blocks(row):
        if b.get("type") == "text":
            return str(b.get("text", ""))
    return ""


def is_plain_user(row):
    """用户行里不是工具结果的（交稿、他打的字、打断……）：都算新的一轮的开头，截断上一轮。"""
    return row.get("type") == "user" and not any(b.get("type") == "tool_result" for b in blocks(row))


def cuts_turn(row, marks=(MARK,)):
    """截断上一轮的用户行：不是工具结果，也不是 Claude Code 自己插进来的提示（isMeta，比如一次读了几张图以后插的那一行）；
    插进来的那种只有以「【草稿纸】」开头时才算（2026-12-07 S1 实验里查出：读图后的 isMeta 行把一轮截断，调过 ink_reply 的轮记成没写回）。
    marks：交稿开头的标记，缺省只认中文的（--segments 一直这样）；--first-ok 连英文的「[ThinkPaper]」一起认。"""
    return is_plain_user(row) and (not row.get("isMeta") or first_text(row).lstrip().startswith(tuple(marks)))


def read_rows(path, marks=(MARK,)):
    """一份对话记录的行（dict），按文件里的先后；没有交稿标记（缺省「【草稿纸】」）的文件直接跳过。"""
    try:
        text = Path(path).read_text("utf-8", errors="replace")
    except OSError:
        return []
    if not any(m in text for m in marks):
        return []
    rows = []
    for line in text.split("\n"):  # 不用 splitlines：行里的 U+2028 不是换行
        if '"timestamp"' not in line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            rows.append(r)
    return rows


def _seconds(a, b):
    return (a - b).total_seconds() if a is not None and b is not None else None


def measure_turn(start, t0, body, tz=None):
    """一轮：start 是交稿那一行，body 是它之后、下一条用户行之前的 [(行, 时刻)]。"""
    last_req = mark = reply = rid = None
    reply_at = -1
    kinds, images, other, reqs, last_asst = [], 0, Counter(), 0, None
    for k, (x, tx) in enumerate(body):
        typ = x.get("type")
        if typ == "assistant":
            last_asst = tx
        if reply is not None:
            continue
        if typ == "api-request":
            last_req, mark, kinds, reqs = tx, None, [], reqs + 1
        elif typ == "assistant":
            for b in blocks(x):
                bt = b.get("type")
                if bt in ("thinking", "text"):
                    mark = tx
                    if bt not in kinds:
                        kinds.append(bt)
                elif bt == "tool_use":
                    name = str(b.get("name", ""))
                    if name.endswith("ink_reply"):
                        reply, rid, reply_at = tx, b.get("id"), k
                        break
                    path = str((b.get("input") or {}).get("file_path", "")).lower()
                    if name == "Read" and path.endswith(IMG_READ_EXT):
                        images += 1
                    else:
                        other[name] += 1
    landed = None
    if reply is not None:
        results = [(x, tx) for x, tx in body[reply_at + 1:]
                   if x.get("type") == "user" and any(b.get("type") == "tool_result" for b in blocks(x))]
        mine = [tx for x, tx in results if rid is not None and any(b.get("tool_use_id") == rid for b in blocks(x))]
        landed = mine[0] if mine else (results[0][1] if results else None)
    c = (start.get("message") or {}).get("content")
    m = ID_RE.search(c if isinstance(c, str) else "".join(str(b.get("text", "")) for b in blocks(start) if b.get("type") == "text"))
    status = "no_reply" if reply is None else ("no_request" if last_req is None else "ok")
    ok = status == "ok"
    out = {
        "submission": m.group(1) if m else "",
        "date": t0.astimezone(tz).date().isoformat(),
        "arrived": t0.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "status": status,
        "group": "" if reply is None else ("plain" if not other else "extra"),
        "prep": _seconds(last_req, t0) if ok else None,
        "think": _seconds(mark, last_req) if ok else None,
        "write": _seconds(reply, mark) if ok else None,
        "land": _seconds(landed, reply),
        "total": _seconds(reply, t0),
        "all_done": _seconds(last_asst, t0),
        "images": images,
        "other": dict(other),
        "requests": reqs,
        "kind": "+".join(kinds) if ok and mark is not None else "none",
    }
    out.update(first_ok(t0, reply_calls(body)))  # --first-ok 用的几项（B-3）；--segments 的输出不看它们
    return out


def split_turns(rows, tz=None, marks=(MARK,)):
    """对话记录的行 → 每一次以「【草稿纸】」开头的单页交稿一轮（包括没写回的，status 标出来）。
    跳过没有时刻的行和 isSidechain 的行；一轮到下一条不是工具结果的用户行为止（Claude Code 插进来的 isMeta 行不算，见 cuts_turn）。
    marks 见 cuts_turn。"""
    timed = []
    for r in rows:
        if not isinstance(r, dict) or not r.get("timestamp") or r.get("isSidechain"):
            continue
        try:
            timed.append((r, ts(str(r["timestamp"]))))
        except ValueError:
            continue
    turns, i = [], 0
    while i < len(timed):
        r, t0 = timed[i]
        if not (is_plain_user(r) and first_text(r).lstrip().startswith(tuple(marks))):
            i += 1
            continue
        j = i + 1
        while j < len(timed) and not cuts_turn(timed[j][0], marks):
            j += 1
        turns.append(measure_turn(r, t0, timed[i + 1:j], tz))
        i = j
    return turns


def _matches(name, globs):
    return any(fnmatch.fnmatchcase(name.lower(), g.lower()) for g in globs)


# ---------- 实验沙盒：默认不算的项目文件夹，在运行时算出来，不写死本机路径（2026-12-08，暂定） ----------
def claude_project_name(path):
    """Claude Code 给一个项目存对话记录的文件夹名：路径里英文字母、数字以外的字都换成 -
    （X:\\code\\notes-work 变成 X--code-notes-work）。"""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def main_checkout(repo):
    """repo 所在仓库的主工作目录：开发用的工作目录（git worktree）也算回主仓库，两处算出来一样。
    没有 git、不在仓库里（比如下载的压缩包）时返回 repo 自己，不报错。"""
    repo = Path(repo)
    try:
        out = subprocess.run(["git", "-C", str(repo), "rev-parse", "--git-common-dir"],
                             capture_output=True, text=True, encoding="utf-8", timeout=20)
    except (OSError, subprocess.SubprocessError):
        return repo
    common = out.stdout.strip()
    if out.returncode != 0 or not common:
        return repo
    common = Path(common)
    if not common.is_absolute():  # 在主工作目录里问，git 回的是相对 repo 的 .git
        common = repo / common
    common = common.resolve()
    return common.parent if common.name == ".git" else repo


def sandbox_dir(main):
    """实验沙盒：主仓库旁边「<仓库名>-work」文件夹里的 tmp（拿真实页做实验的无头 claude -p 在它下面各个文件夹里跑）。"""
    return main.parent / f"{main.name}-work" / "tmp"


@functools.lru_cache(maxsize=None)
def sandbox_globs():
    """默认不算的项目文件夹的式子：实验沙盒下面各个文件夹对应的项目文件夹名。头一次用到时才问 git。"""
    return (claude_project_name(sandbox_dir(main_checkout(ROOT.parent))) + "-*",)


def project_selected(name, include=(), exclude=()):
    """给了 include 就只要合它的（不再默认排除实验沙盒）；没给就排除实验沙盒。exclude 总是排除。"""
    if include:
        if not _matches(name, include):
            return False
    elif _matches(name, sandbox_globs()):
        return False
    return not _matches(name, exclude)


def in_days(turn, since=None, until=None):
    return (not since or turn["date"] >= since) and (not until or turn["date"] <= until)


def scan_projects(roots, include=(), exclude=(), since=None, until=None, tz=None, marks=(MARK,)):
    """{turns: 算进来的轮, skipped: {没算进来的项目文件夹: 其中有写回的轮数}, folders: 扫了几个项目文件夹}"""
    turns, skipped, folders = [], {}, 0
    for root in roots:
        if not Path(root).is_dir():
            continue
        for d in sorted(p for p in Path(root).iterdir() if p.is_dir()):
            files = sorted(d.glob("*.jsonl"))
            if not files:
                continue
            folders += 1
            take = project_selected(d.name, include, exclude)
            if not take:
                skipped.setdefault(d.name, 0)
            for f in files:
                for t in split_turns(read_rows(f, marks), tz, marks):
                    if not in_days(t, since, until):
                        continue
                    t["project"], t["session"] = d.name, f.stem
                    if take:
                        turns.append(t)
                    elif t["status"] == "ok":
                        skipped[d.name] += 1
    return {"turns": turns, "skipped": skipped, "folders": folders}


def quantile(vals, p):
    """线性插值的分位数（和 numpy 默认、statistics.quantiles(method="inclusive") 一样）；空的给 None。"""
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    k = (len(vals) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


def describe(vals):
    vals = [v for v in vals if v is not None]
    return {"n": len(vals), "median": quantile(vals, .5), "p25": quantile(vals, .25),
            "p75": quantile(vals, .75), "p90": quantile(vals, .9)}


def shares(turns):
    """四段各占加总秒数的比例：只用四段都有值的轮，分母是这些轮四段的秒数加起来。返回 (轮数, {段: 比例})。"""
    full = [t for t in turns if all(t[k] is not None for k in SEG_KEYS)]
    tot = sum(t[k] for t in full for k in SEG_KEYS)
    if not full or tot <= 0:
        return len(full), {}
    return len(full), {k: sum(t[k] for t in full) / tot for k in SEG_KEYS}


def _fmt(v):
    return "—" if v is None else f"{v:.1f}"


def _report_group(title, turns):
    print(f"\n== {title}：{len(turns)} 轮")
    if not turns:
        return
    print("| 段 | 轮数 | 中位 | p25 | p75 | p90 |\n|---|---|---|---|---|---|")
    rows = [(f"{name} {k}", k) for k, name in SEGMENTS] + [("总 total（交稿 → 调 ink_reply）", "total"),
                                                         ("全部写完 all_done", "all_done")]
    for label, key in rows:
        d = describe([t[key] for t in turns])
        print(f"| {label} | {d['n']} | {_fmt(d['median'])} | {_fmt(d['p25'])} | {_fmt(d['p75'])} | {_fmt(d['p90'])} |")
    n, sh = shares(turns)
    if sh:
        print(f"四段各占加总秒数（四段都有的 {n} 轮）：" + "，".join(f"{name} {100 * sh[k]:.1f}%" for k, name in SEGMENTS))
    print(f"回答前读图张数中位 {quantile([t['images'] for t in turns], .5):.1f}，请求次数中位 "
          f"{quantile([t['requests'] for t in turns], .5):.1f}")


def report_segments(scan, since=None, until=None):
    allt = scan["turns"]
    ok = [t for t in allt if t["status"] == "ok"]
    sk = scan["skipped"]
    print(f"扫了 {scan['folders']} 个项目文件夹；没算的 {len(sk)} 个（其中有写回的 {sum(sk.values())} 轮）"
          + (f"：{'、'.join(sorted(sk))}" if sk else ""))
    rng = f"{since or '最早'} 到 {until or '最近'}"
    print(f"日期 {rng}（本机时区）。以「{MARK}」开头的单页交稿 {len(allt)} 轮："
          f"能拆的 {len(ok)} 轮，没写回的 {sum(t['status'] == 'no_reply' for t in allt)} 轮，"
          f"有写回但记录里没有请求行（拆不了、不算）的 {sum(t['status'] == 'no_request' for t in allt)} 轮。")
    if ok:
        print(f"能拆的这些轮在 {min(t['date'] for t in ok)} 到 {max(t['date'] for t in ok)}。")
        dup = len(ok) - len({t["arrived"] for t in ok})
        if dup:
            print(f"其中交稿时刻和别的轮一样的 {dup} 轮（续接的对话会把旧行抄进新文件；没去重）。")
    plain = [t for t in ok if t["group"] == "plain"]
    extra = [t for t in ok if t["group"] == "extra"]
    _report_group("全部", ok)
    _report_group("只读图就回答", plain)
    _report_group("回答前先做了别的", extra)
    if extra:
        turns_with, uses = Counter(), Counter()
        for t in extra:
            turns_with.update(t["other"].keys())
            uses.update(t["other"])
        print("先做了别的那些轮用到的工具（用了的轮数／次数）：" + "，".join(
            f"{name} {turns_with[name]}/{uses[name]}" for name, _ in turns_with.most_common()))
    if ok:
        print("\n| 项目文件夹 | 轮数 | 只读图 | 先做了别的 |\n|---|---|---|---|")
        per = Counter(t["project"] for t in ok)
        for name, n in sorted(per.items(), key=lambda x: (-x[1], x[0])):
            print(f"| {name} | {n} | {sum(t['project'] == name for t in plain)} | {sum(t['project'] == name for t in extra)} |")
        print("第一次 ink_reply 那条消息里块的种类：" + "，".join(
            f"{k} {n}" for k, n in Counter(t["kind"] for t in ok).most_common()))


def turn_record(t):
    r = {k: t.get(k, "") for k in ("project", "session", "submission", "date", "arrived", "status", "group")}
    for k in SEG_KEYS + ("total", "all_done"):
        r[k + "_s"] = None if t[k] is None else round(t[k], 3)
    r["images"], r["other_tools"], r["requests"] = t["images"], dict(sorted(t["other"].items())), t["requests"]
    return r


def write_turns(turns, path):
    """逐轮写出：.json 写成列表，别的写 CSV（UTF-8，不带 BOM；别的工具写成「名:次数;名:次数」）。"""
    recs = [turn_record(t) for t in turns]
    if str(path).lower().endswith(".json"):
        Path(path).write_text(json.dumps(recs, ensure_ascii=False, indent=1) + "\n", "utf-8")
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(TURN_FIELDS))
        w.writeheader()
        for r in recs:
            r = dict(r, other_tools=";".join(f"{k}:{v}" for k, v in r["other_tools"].items()))
            w.writerow({k: "" if v is None else v for k, v in r.items()})


# ---------- 第一次写回成功（--first-ok，B-3，2026-12-15 加）：只读对话记录、不读 data/ ----------
# 每次单页交稿（以「【草稿纸】」或英文「[ThinkPaper]」开头的用户消息），从进对话起算两个数：
#   to_ok      进对话 → 第一次写回成功的 ink_reply 拿到结果的那一行
#   to_visible 进对话 → 第一次写回了纸上看得见的东西（items 里有 read 以外的、没被服务退回的）的 ink_reply 拿到结果的那一行
# 另记第一次调 ink_reply 是不是只交了读法（items 全是 read）、是不是失败了：12-05 那套「进对话 → 第一次调 ink_reply」受没受影响。
# 「写完红笔」那一刻在交稿的 meta 里（红笔组的 t1），这里不读笔记，所以只从进对话起算。
EN_MARK = "[ThinkPaper]"
FIRST_OK_MARKS = (MARK, EN_MARK)
# 写回成功的固定开头：插件和 Codex 的 MCP（mcp_server.py）是「已写到草稿纸」，Antigravity 的桥（agybridge/mcp.py）是「已写回」；中英各一份
REPLY_OK_HEADS = ("已写到草稿纸", "Written to ThinkPaper", "已写回 ", "Wrote ")
# 说「没办成」的固定开头（插件 register.tsx、mcp_server.py、agybridge/mcp.py 和 common.py 的中英两份，加上宿主自己拦下时的壳）。
# 宿主多数时候另有出错标记（Claude 的 is_error、Codex 的 isError 或 status failed、Antigravity 的 ERROR）；
# 等回答的长轮询失败（「没等到回答：…」）这类是当成正常结果回的，只能认开头。
FAIL_HEADS = (
    "<tool_use_error>", "inkpad registered the tool",
    "没写成：", "没推送成：", "没导入成：", "没取到：", "没问成：", "没发成：", "没办成：", "没处理成：",
    "Not written: ", "Not pushed: ", "Not imported: ", "Could not get it: ", "Could not ask: ", "Not sent: ", "Not done: ",
    "没等到回答", "没等到用户选", "没等到确认回答", "No answer received", "No answer came", "No choice received",
    "The user's choice did not come", "No confirmation answer came",
    "inkpad 插件出错", "The inkpad plugin hit an error", "连不上草稿纸服务", "连不上 Windows 上的草稿纸服务",
    "Cannot connect to the ThinkPaper server", "草稿纸服务没有运行", "The ThinkPaper server is not running",
    "草稿纸的 MCP 服务器出错", "The ThinkPaper MCP server hit an error", "这个草稿纸连接已属于另一个",
    "This ThinkPaper connection already belongs", "没能查到草稿纸的连接状态", "Could not get the ThinkPaper connection status",
    "缺少 ", "path is missing", "questions is missing", "mode 只能是", "mode can only", "options 最多", "options can have at most",
    "question 和 result", "要给 question", "Give question", "Give only one", "arguments 要是一个对象", "arguments must be",
    "language 只能是", "language must be",
    "错误：", "Error: ", "写回草稿纸失败：", "Writing back to ThinkPaper failed", "没取到快照：", "Could not get the snapshot",
    "没取到整本检测结果：", "Could not get the whole-notebook check", "没发出确认卡片：", "The confirmation card was not sent",
    "没发成卡片：", "The card was not sent", "没等到用户选择", "认不出这是哪个对话", "Cannot tell which session",
    "草稿纸 MCP 服务器处理失败", "The ThinkPaper MCP server failed", "未知工具：", "Unknown tool: ",
)
# 写回成功、但有几条被服务退回：「第 k 条…没写上」「第 k 条 result…没记上」，英文「Item k…was not written / recorded」。k 从 1 数，对着交上来的 items
REJECT_RE = re.compile(r"第 ?(\d+) ?条[^\n]{0,200}?没(?:写上|记上)|Item (\d+)\b[^\n]{0,300}?was not (?:written|recorded)")


def result_text(content):
    """Claude 工具结果的文字：字符串，或 text 块拼起来。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(b.get("text", "")) for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def result_failed(text, flagged=False):
    """一次工具调用没办成：宿主标了出错，或者结果以 FAIL_HEADS 里的话开头。"""
    return bool(flagged) or str(text or "").lstrip().startswith(FAIL_HEADS)


def reply_ok(text, flagged=False):
    """一次 ink_reply 写回成功：没办成的不算，还要以「已写到草稿纸」这类成功的话开头（认不出的也不算成功）。"""
    return not result_failed(text, flagged) and str(text or "").lstrip().startswith(REPLY_OK_HEADS)


def reply_items(raw):
    """ink_reply 的 items：列表，或写成 JSON 字符串的列表；都不是给 None。"""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    return raw if isinstance(raw, list) else None


def rejected_items(text):
    """结果里被服务退回的是第几条（从 1 数）。"""
    return {int(a or b) for a, b in REJECT_RE.findall(str(text or ""))}


def reply_visible(items, text):
    """这次写回有没有纸上看得见的：items 里 read 以外的、没被退回的（和服务的 shown_items 一个判法，再去掉退回的几条）。"""
    if not isinstance(items, list):
        return False
    gone = rejected_items(text)
    return any(isinstance(it, dict) and it.get("type") != "read" and k not in gone for k, it in enumerate(items, 1))


def read_only(items):
    """items 全是 read（只交了读法）。"""
    return bool(items) and all(isinstance(it, dict) and it.get("type") == "read" for it in items)


def reply_calls(body):
    """一轮里每次调 ink_reply（按先后）：{called, landed, ok, visible, read_only}。没有结果的算没成功。"""
    results = {}
    for x, tx in body:
        if x.get("type") == "user":
            for b in blocks(x):
                if b.get("type") == "tool_result" and b.get("tool_use_id") not in results:
                    results[b.get("tool_use_id")] = (tx, result_text(b.get("content")), bool(b.get("is_error")))
    out = []
    for x, tx in body:
        if x.get("type") != "assistant":
            continue
        for b in blocks(x):
            if b.get("type") != "tool_use" or not str(b.get("name", "")).endswith("ink_reply"):
                continue
            landed, text, err = results.get(b.get("id"), (None, "", True))
            items = reply_items((b.get("input") or {}).get("items"))
            ok = landed is not None and reply_ok(text, err)
            out.append({"called": tx, "landed": landed, "ok": ok, "visible": ok and reply_visible(items, text),
                        "read_only": read_only(items)})
    return out


def first_ok(t0, calls):
    """{to_ok, to_visible: 秒或 None；first_read_only, first_failed: 第一次调 ink_reply 只交了读法、失败了（没调过给 None）}"""
    ok = next((c for c in calls if c["ok"]), None)
    vis = next((c for c in calls if c["visible"]), None)
    first = calls[0] if calls else None
    return {"to_ok": _seconds(ok["landed"], t0) if ok else None,
            "to_visible": _seconds(vis["landed"], t0) if vis else None,
            "first_read_only": first["read_only"] if first else None,
            "first_failed": (not first["ok"]) if first else None}


def rank_quantile(vals, p):
    """最近秩的分位数：排好序后第 ⌈p·n⌉ 个；空的给 None。"""
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    return vals[max(0, math.ceil(p * len(vals)) - 1)]


def spread(vals):
    """(个数, 中位, 90 分位（最近秩）, 最大)；中位是平常的中位数（偶数个取中间两个的平均）。"""
    vals = [v for v in vals if v is not None]
    if not vals:
        return 0, None, None, None
    return len(vals), statistics.median(vals), rank_quantile(vals, .9), max(vals)


def window(today, days=30):
    """最近 days 天：today 往前 days-1 天到 today（含头含尾），返回两个 ISO 日期。"""
    d = date.fromisoformat(today)
    return (d - timedelta(days=days - 1)).isoformat(), d.isoformat()


def cells(vals, unit=""):
    n, med, p90, mx = spread(vals)
    if not n:
        return "0 | — | — | —"
    return f"{n} | {med:.1f}{unit} | {p90:.1f}{unit} | {mx:.1f}{unit}"


def report_first_ok(scan, today, since=None, until=None):
    turns = scan["turns"]
    lo, hi = window(today)
    recent = [t for t in turns if lo <= t["date"] <= hi]
    print("## B-3 进对话 → 第一次写回成功（Claude，只读对话记录）\n")
    print(f"扫了 {scan['folders']} 个项目文件夹，没算的（实验沙盒等）{len(scan['skipped'])} 个。日期 {since or '最早'} 到 {until or '最近'}"
          f"（本机时区）；最近 30 天是 {lo} 到 {hi}。")
    print("单页交稿：以「【草稿纸】」或「[ThinkPaper]」开头的用户消息；一轮到下一条不是工具结果的用户消息为止（和 --segments 同一套切法，没去重）。")
    print("写回成功：ink_reply 的结果没被标成出错，并以「已写到草稿纸」这类成功的话开头；看得见：items 里有 read 以外的、没被服务退回的。")
    print("时刻都取那次调用拿到结果的那一行；「总」是 12-05 那套的「进对话 → 第一次调 ink_reply」，取调用那一行。")
    print("从「写完红笔」起算要接上交稿 meta 里红笔组的 t1，这里不读笔记，没算。\n")
    print("| 量 | 全部：轮数 | 中位 | 90 分位 | 最大 | 最近 30 天：轮数 | 中位 | 90 分位 | 最大 |\n|---|---|---|---|---|---|---|---|---|")
    for label, key in (("总：进对话 → 第一次调 ink_reply（秒）", "total"), ("进对话 → 第一次写回成功（秒）", "to_ok"),
                       ("进对话 → 第一次写回了看得见的（秒）", "to_visible")):
        print(f"| {label} | {cells([t[key] for t in turns])} | {cells([t[key] for t in recent])} |")
    print("\n| 第一次调 ink_reply | 全部 | 最近 30 天 |\n|---|---|---|")
    for label, pick in (("调过 ink_reply 的轮", lambda t: t["first_failed"] is not None),
                        ("其中第一次只交了读法（items 全是 read）", lambda t: t["first_read_only"]),
                        ("其中第一次失败了", lambda t: t["first_failed"]),
                        ("其中第一次只交了读法、又失败了", lambda t: t["first_read_only"] and t["first_failed"]),
                        ("调过、但这一轮一次也没写回成功", lambda t: t["first_failed"] is not None and t["to_ok"] is None),
                        ("写回成功过、但这一轮没写回看得见的", lambda t: t["to_ok"] is not None and t["to_visible"] is None),
                        ("按 --segments 的拆法能拆的轮（含「[ThinkPaper]」开头的，--segments 自己不算这种）", lambda t: t["status"] == "ok"),
                        ("其中第一次只交了读法", lambda t: t["status"] == "ok" and t["first_read_only"]),
                        ("其中第一次失败了", lambda t: t["status"] == "ok" and t["first_failed"])):
        print(f"| {label} | {sum(1 for t in turns if pick(t))} | {sum(1 for t in recent if pick(t))} |")
    dup = len(turns) - len({t["arrived"] for t in turns})
    print(f"\n单页交稿 {len(turns)} 轮（最近 30 天 {len(recent)} 轮）；其中交稿时刻和别的轮完全一样的 {dup} 轮（没去重）。")
    print("服务记的 replied（data/metrics/rounds.jsonl，server.py 写回那里 app.progress(…, \"replied\")）在写回成功时就记，"
          "只交读法也记；本脚本缺省输出里的「发出 → 第一次写回」用的就是它（12-15 以前叫「第一笔蓝字」），所以它是「第一次写回成功」，"
          "不一定是看得见的蓝字；看得见的那一刻见 --prep。")


def main_first_ok(a):
    scan = scan_projects(a.projects, a.project_glob, a.exclude_project_glob, a.since, a.until, marks=FIRST_OK_MARKS)
    report_first_ok(scan, a.today or date.today().isoformat(), a.since, a.until)
    return 0


def main_segments(a):
    scan = scan_projects(a.projects, a.project_glob, a.exclude_project_glob, a.since, a.until)
    report_segments(scan, a.since, a.until)
    if a.turns:
        write_turns(scan["turns"], a.turns)
        print(f"\n逐轮结果：{a.turns}")
    return 0


# ---------- 交页准备（--prep）：读服务记的 data/metrics/prep.jsonl（2026-12-15 分段计时） ----------
# 一次交页最多三种行，同一个投递编号：src=server（服务记的：每段用时、等锁、哪一家接的）、src=tablet（平板量的两段：
# resp_ms 点「AI」→ 拿到回话，blue_ms 点「AI」→ 第一笔看得见的蓝字，或 blue=not_open 那一页没开着）、
# src=shown（服务记的这一轮第一次看得见的写回；服务重启后可能再记一行，取最早的）。
# steps 是主线程首尾相接的几段（加起来就是 total_ms）；pool 是线程池里和主线程同时跑的几段，不和 steps 相加。
# fitz_wait_ms 是这一次交页几个线程等渲染锁的合计：主线程和池里的线程互相等时可以超过墙上时间。
PREP_KINDS = (("send", "单页交"), ("send_all", "几页一起交"), ("snapshot", "快照"))
PREP_STEPS = (("body", "收请求体"), ("check", "查本子、找页"), ("send_lock", "等 send_lock"), ("target", "找发往的对话"),
              ("load", "读页、存截图"), ("groups", "分组对照、证据"), ("plan", "段落表、拼接计划"), ("printed", "印刷字遮罩"),
              ("page_base", "取底图、交出画图的活"), ("main_image", "主图"), ("sheet", "字帖"), ("wait_reco", "等 Windows 识别"),
              ("lines", "列读法、分行"), ("wait_drawings", "等窗口图、放大图、拼接图"), ("strips", "对号条"), ("cards", "卡片图"),
              ("relations", "位置说法、别的对话的蓝字"), ("memory", "读法更正、词表、欠的回报"), ("message", "拼消息"),
              ("write", "写交稿记录"), ("enqueue", "排进队、撤旧单"),
              # 几页一起交（scan）另有的几段
              ("pick", "挑页"), ("page_setup", "每页：取底图、算范围"), ("page_image", "每页：画整页图"), ("reco", "Windows 识别"),
              ("window", "窗口图"), ("page_rest", "每页：剩下的"))
PREP_POOL = (("reco", "Windows 识别"), ("stitch", "拼接总览"), ("window", "窗口图"), ("zoom", "放大图"))
# 等渲染锁时锁被谁拿着：服务记的是拿锁那个请求的函数名（server.py 里 api_、bridge_ 开头的），这里给常见的几个配上说法
PREP_HOLDERS = {"本次交页": "这次交页自己的另一个线程", "别的交页": "另一次交页", "不知道": "没记上是谁",
                "api_book_page": "书页图", "api_thumb": "缩略图", "api_notebook": "页面信息", "api_page": "读页",
                "api_send": "单页交", "api_send_all": "几页一起交", "api_snapshot": "快照", "bridge_scan": "AI 取的整本检测",
                "bridge_reply": "AI 写回", "bridge_show": "AI 推页"}


def load_prep(data, since=None):
    """读 prep.jsonl：交回 ({编号: 服务记的那一行}, {编号: [平板的行]}, {编号: 最早的 shown 时刻}, 认不出的行数)。
    since（YYYY-MM-DD）按投递编号里的日子筛，含当天。没有这个文件交回 None。"""
    f = data / "metrics" / "prep.jsonl"
    if not f.is_file():
        return None
    day = since.replace("-", "") if since else None
    server, tablet, shown, bad = {}, {}, {}, 0
    for line in f.read_text("utf-8").splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if not isinstance(r, dict) or not isinstance(r.get("id"), str):
            bad += 1
            continue
        if day and r["id"][:8] < day:
            continue
        src = r.get("src")
        if src == "server":
            server.setdefault(r["id"], r)
        elif src == "tablet":
            tablet.setdefault(r["id"], []).append(r)
        elif src == "shown" and isinstance(r.get("t"), (int, float)):
            shown[r["id"]] = min(shown.get(r["id"], r["t"]), r["t"])
        else:
            bad += 1
    return server, tablet, shown, bad


def _secs(vals):
    """毫秒 → 秒，只留数。"""
    return [v / 1000 for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]


def _row(label, vals_ms, extra=""):
    n, med, p90, mx = spread(_secs(vals_ms))
    if not n:
        return f"| {label} | 0 | — | — | — |{extra}"
    return f"| {label} | {n} | {med:.2f} | {p90:.2f} | {mx:.2f} |{extra}"


def report_prep(loaded):
    server, tablet, shown, bad = loaded
    rows = list(server.values())
    kinds = Counter(r.get("kind") for r in rows)
    trows = [t for ts in tablet.values() for t in ts]
    print("## 交页准备（data/metrics/prep.jsonl）\n")
    print(f"服务记的 {len(rows)} 次（" + "、".join(f"{name} {kinds.get(k, 0)}" for k, name in PREP_KINDS)
          + f"）；平板发来的 {len(trows)} 行；第一次看得见的写回 {len(shown)} 次。" + (f"认不出的行 {bad} 行，没算。" if bad else ""))
    print("秒数都是「次数 | 中位 | 90 分位（最近秩）| 最长」。\n")

    print("### 准备一共多久（服务收到请求 → 交出去，秒）\n\n| 交法 | 次数 | 中位 | 90 分位 | 最长 |\n|---|---|---|---|---|")
    for k, name in PREP_KINDS:
        print(_row(name, [r.get("total_ms") for r in rows if r.get("kind") == k]))

    total = sum(r["total_ms"] for r in rows if isinstance(r.get("total_ms"), (int, float)))
    names = [k for k, _ in PREP_STEPS]
    seen = {k for r in rows for k in (r.get("steps") or {})}
    label = dict(PREP_STEPS)
    print("\n### 主线程各段（首尾相接，加起来就是一共多久；秒）\n\n| 段 | 次数 | 中位 | 90 分位 | 最长 | 合计占比 |\n|---|---|---|---|---|---|")
    for k in [k for k in names if k in seen] + sorted(seen - set(names)):
        vals = [(r.get("steps") or {}).get(k) for r in rows]
        vals = [v for v in vals if isinstance(v, (int, float))]
        share = f" {100 * sum(vals) / total:.1f}% |" if total > 0 else " — |"
        print(_row(f"{k} {label.get(k, '')}".rstrip(), vals, share))

    pool_seen = {k for r in rows for k in (r.get("pool") or {})}
    if pool_seen:
        plabel = dict(PREP_POOL)
        print("\n### 线程池里同时跑的（和主线程同时，不和上面相加；秒）\n\n| 段 | 次数 | 中位 | 90 分位 | 最长 |\n|---|---|---|---|---|")
        for k in [k for k, _ in PREP_POOL if k in pool_seen] + sorted(pool_seen - set(plabel)):
            print(_row(f"{k} {plabel.get(k, '')}".rstrip(), [(r.get("pool") or {}).get(k) for r in rows]))

    print("\n### 等锁（只算等过的那几次，秒）\n\n| 锁 | 次数 | 中位 | 90 分位 | 最长 |\n|---|---|---|---|---|")
    print(_row("等 send_lock（另一次交页、换发往正拿着）", [r.get("send_lock_ms") for r in rows if (r.get("send_lock_ms") or 0) > 0]))
    print(_row("等渲染锁（FITZ_LOCK，几个线程合计）", [r.get("fitz_wait_ms") for r in rows if (r.get("fitz_wait_ms") or 0) > 0]))
    holders = {}
    for r in rows:
        for who, v in (r.get("fitz_holders") or {}).items():
            if isinstance(v, dict):
                h = holders.setdefault(who, [0, 0.0])
                h[0] += v.get("n") or 0
                h[1] += v.get("ms") or 0
    if holders:
        print("\n等渲染锁时锁被谁拿着（合计）：\n\n| 谁拿着 | 次数 | 合计秒 |\n|---|---|---|")
        for who, (n, ms) in sorted(holders.items(), key=lambda x: -x[1][1]):
            name = f"{who}（{PREP_HOLDERS[who]}）" if who in PREP_HOLDERS else who
            print(f"| {name} | {n} | {ms / 1000:.2f} |")
        print("\n主线程和线程池里的线程互相等时，几个线程等的合计可以超过墙上时间。")

    print("\n### 按哪一家接的（准备一共多久，秒）\n\n| 哪一家 | 次数 | 中位 | 90 分位 | 最长 |\n|---|---|---|---|---|")
    for ai in sorted({str(r.get("ai") or "不知道") for r in rows}, key=lambda a: (a == "不知道", a)):
        print(_row(ai, [r.get("total_ms") for r in rows if str(r.get("ai") or "不知道") == ai]))

    # 平板：排着队的看 resp 那一行的 queued（blue 那一行不带）；中间进过后台的那一行不算（iPad 上后台时钟可能停走）
    queued = {i for i, ts in tablet.items() if any(t.get("queued") is True for t in ts)}
    hidden = sum(1 for t in trows if t.get("hidden") is True)
    keep = [t for t in trows if t.get("hidden") is not True]
    print("\n### 平板量的（用平板自己的钟，秒）\n\n| 量 | 次数 | 中位 | 90 分位 | 最长 |\n|---|---|---|---|---|")
    for pre, pick in (("", lambda t: t["id"] not in queued), ("排着队后来才发的：", lambda t: t["id"] in queued)):
        print(_row(f"{pre}点「AI」→ 拿到回话", [t.get("resp_ms") for t in keep if pick(t) and "resp_ms" in t]))
        print(_row(f"{pre}点「AI」→ 第一笔看得见的蓝字", [t.get("blue_ms") for t in keep if pick(t) and "blue_ms" in t]))
    by_ai = {}
    for t in keep:
        if "blue_ms" in t and t["id"] not in queued:
            by_ai.setdefault(str((server.get(t["id"]) or {}).get("ai") or "不知道"), []).append(t["blue_ms"])
    if by_ai:
        print("\n| 点「AI」→ 第一笔看得见的蓝字，按哪一家 | 次数 | 中位 | 90 分位 | 最长 |\n|---|---|---|---|---|")
        for ai in sorted(by_ai, key=lambda a: (a == "不知道", a)):
            print(_row(ai, by_ai[ai]))
    not_open = sum(1 for t in trows if t.get("blue") == "not_open")
    print(f"\n蓝字到时那一页没开着 {not_open} 次（没算时长）；中间进过后台的 {hidden} 行没算进上面；排着队的单列。")

    gaps = [shown[i] - r["t"] for i, r in server.items() if i in shown and isinstance(r.get("t"), (int, float))]
    print("\n| 服务记的 | 次数 | 中位 | 90 分位 | 最长 |\n|---|---|---|---|---|")
    print(_row("收到请求 → 第一次看得见的写回（服务的钟）", gaps))
    print("\n只出次数和秒数，不出投递编号、对话编号。")


def main_prep(a):
    loaded = load_prep(Path(a.data), a.since)
    if loaded is None:
        print("还没有 data/metrics/prep.jsonl：分段计时上线以后交过页才有。")
        return 0
    report_prep(loaded)
    return 0


def _day(s):
    try:
        return date.fromisoformat(s).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"日期要写成 2026-12-02 这样：{s}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", default=str(ROOT / "data"))
    ap.add_argument("--projects", nargs="*", default=[str(Path.home() / ".claude" / "projects")])
    ap.add_argument("--since", help="只算这一天之后的投递，如 2026-10-20")
    ap.add_argument("--csv", help="逐条结果写到这个 CSV（只有编号和数字）")
    ap.add_argument("--segments", action="store_true", help="分段：只读对话记录，拆成取图、想、写、落纸（不读 data/）")
    ap.add_argument("--until", type=_day, help="（分段用）只算到这一天，含当天")
    ap.add_argument("--project-glob", action="append", default=[],
                    help="（分段用）只算名字合这个式子的项目文件夹，可给几次；给了就不再默认排除实验沙盒")
    ap.add_argument("--exclude-project-glob", action="append", default=[],
                    help="（分段用）不算名字合这个式子的项目文件夹，可给几次")
    ap.add_argument("--turns", help="（分段用）逐轮写到这个文件：.json 写 JSON，别的写 CSV")
    ap.add_argument("--first-ok", action="store_true",
                    help="第一次写回成功（B-3）：只读对话记录，从进对话起算到第一次写回成功、第一次写回看得见的；"
                         "日期和项目文件夹的筛法同 --segments")
    ap.add_argument("--today", type=_day, help="（--first-ok 用）「最近 30 天」算到哪一天，缺省今天")
    ap.add_argument("--prep", action="store_true",
                    help="交页准备的分段计时（2026-12-15）：读 data/metrics/prep.jsonl，按段、等锁、哪一家、平板两段列中位和 90 分位；"
                         "可配 --data、--since")
    a = ap.parse_args(argv)
    if a.prep:
        if a.segments or a.first_ok or a.until or a.project_glob or a.exclude_project_glob or a.turns or a.today or a.csv:
            ap.error("--prep 只配 --data、--since")
        if a.since:
            try:
                a.since = _day(a.since)
            except argparse.ArgumentTypeError as e:
                ap.error(str(e))
        return main_prep(a)
    if a.segments and a.first_ok:
        ap.error("--segments 和 --first-ok 分开跑")
    if a.segments or a.first_ok:
        if a.since:
            try:
                a.since = _day(a.since)
            except argparse.ArgumentTypeError as e:
                ap.error(str(e))
        if a.first_ok:
            if a.turns:
                ap.error("--turns 只用在 --segments")
            return main_first_ok(a)
        if a.today:
            ap.error("--today 只用在 --first-ok")
        return main_segments(a)
    if a.until or a.project_glob or a.exclude_project_glob or a.turns or a.today:
        ap.error("--until、--project-glob、--exclude-project-glob、--turns 只用在 --segments（--today 只用在 --first-ok）")

    subs = load_submissions(Path(a.data))
    if a.since:
        t0 = datetime.fromisoformat(a.since).astimezone().astimezone(timezone.utc)
        subs = {k: v for k, v in subs.items() if v["sent"] >= t0}
    hits = {}
    for root in a.projects:
        for p in Path(root).glob("*/*.jsonl"):
            try:
                if "【草稿纸" not in p.read_text("utf-8", errors="ignore"):
                    continue
            except OSError:
                continue
            for sid, r in scan_transcript(p, subs).items():
                hits.setdefault(sid, r)

    rows = []
    for sid, s in sorted(subs.items()):
        h = hits.get(sid) or {}
        sec = lambda t: (t - s["sent"]).total_seconds() if t else None  # noqa: E731
        rows.append({"id": sid, "chars": s["chars"], "images": s["images"], "tokens": s["tokens"],
                     "to_conversation_s": sec(h.get("arrived")), "first_reply_s": sec(h.get("first_reply")),
                     "turn_s": sec(h.get("turn_end")), "transcript": h.get("file", "")})

    matched = [r for r in rows if r["first_reply_s"] is not None]
    print(f"投递 {len(rows)} 条；在对话记录里找到且有写回的 {len(matched)} 条。\n")
    print("| 指标 | 中位数 | 范围 | 平均 | 条数 |\n|---|---|---|---|---|")
    print(summary("发出 → 进入对话", [r["to_conversation_s"] for r in matched], "秒"))
    print(summary("发出 → 第一次写回", [r["first_reply_s"] for r in matched], "秒"))  # 第一次调 ink_reply；12-15 以前叫「第一笔蓝字」
    print(summary("发出 → 这一轮结束", [r["turn_s"] for r in matched], "秒"))
    pages = [r for r in rows if r["images"]]  # 带图的才是草稿纸投递（不含平板上回的纯文字）
    print(summary("每次投递 token（估计，带图的）", [r["tokens"] for r in pages], ""))
    print(summary("其中文字（字）", [r["chars"] for r in pages], ""))
    rounds = load_rounds(Path(a.data))
    if a.since:
        day = a.since.replace("-", "")
        rounds = {k: v for k, v in rounds.items() if k and k[:8] >= day}
    timed = [r for r in rounds.values() if "sent" in r]
    if timed:  # 服务自己记的时刻，比从对话记录里对更准；第 3 阶段之后的投递才有
        gap = lambda r, k: (r[k] - r["sent"]) / 1000 if k in r else None  # noqa: E731
        print(f"\n轮次日志（data/metrics/rounds.jsonl）：{len(timed)} 次投递。\n")
        print("| 指标 | 中位数 | 范围 | 平均 | 条数 |\n|---|---|---|---|---|")
        print(summary("发出 → 进入对话", [gap(r, "delivered") for r in timed], "秒"))
        print(summary("发出 → Claude 读图", [gap(r, "reading") for r in timed], "秒"))
        # replied 在写回成功时就记，只交读法也记，不一定是看得见的蓝字：12-15 起叫「第一次写回」（以前叫「第一笔蓝字」，量法没动）；
        # 看得见的那一刻见 --prep 的「第一次看得见的写回」、平板量的「第一笔看得见的蓝字」
        print(summary("发出 → 第一次写回", [gap(r, "replied") for r in timed], "秒"))
        print(summary("发出 → 这一轮结束", [gap(r, "done") for r in timed], "秒"))
        print(f"其中对话正忙、排了队的 {sum(1 for r in timed if 'queued' in r)} 次，改了文件的 {sum(1 for r in timed if 'working' in r)} 次。")
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["id"])
            w.writeheader()
            w.writerows(rows)
        print(f"\n逐条结果：{a.csv}")


if __name__ == "__main__":
    sys.exit(main())
