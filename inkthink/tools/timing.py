"""阶段 0 的计时脚本：每次投递从「平板发出」到「第一笔蓝字写回」用了多久，一轮多长，投递有多胖。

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

只输出编号和数字，不输出投递内容。
"""
import argparse
import csv
import fnmatch
import functools
import json
import re
import statistics
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timezone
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


def cuts_turn(row):
    """截断上一轮的用户行：不是工具结果，也不是 Claude Code 自己插进来的提示（isMeta，比如一次读了几张图以后插的那一行）；
    插进来的那种只有以「【草稿纸】」开头时才算（2026-12-07 S1 实验里查出：读图后的 isMeta 行把一轮截断，调过 ink_reply 的轮记成没写回）。"""
    return is_plain_user(row) and (not row.get("isMeta") or first_text(row).lstrip().startswith(MARK))


def read_rows(path):
    """一份对话记录的行（dict），按文件里的先后；没有「【草稿纸】」的文件直接跳过。"""
    try:
        text = Path(path).read_text("utf-8", errors="replace")
    except OSError:
        return []
    if MARK not in text:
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
    return {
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


def split_turns(rows, tz=None):
    """对话记录的行 → 每一次以「【草稿纸】」开头的单页交稿一轮（包括没写回的，status 标出来）。
    跳过没有时刻的行和 isSidechain 的行；一轮到下一条不是工具结果的用户行为止（Claude Code 插进来的 isMeta 行不算，见 cuts_turn）。"""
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
        if not (is_plain_user(r) and first_text(r).lstrip().startswith(MARK)):
            i += 1
            continue
        j = i + 1
        while j < len(timed) and not cuts_turn(timed[j][0]):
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


def scan_projects(roots, include=(), exclude=(), since=None, until=None, tz=None):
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
                for t in split_turns(read_rows(f), tz):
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


def main_segments(a):
    scan = scan_projects(a.projects, a.project_glob, a.exclude_project_glob, a.since, a.until)
    report_segments(scan, a.since, a.until)
    if a.turns:
        write_turns(scan["turns"], a.turns)
        print(f"\n逐轮结果：{a.turns}")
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
    a = ap.parse_args(argv)
    if a.segments:
        if a.since:
            try:
                a.since = _day(a.since)
            except argparse.ArgumentTypeError as e:
                ap.error(str(e))
        return main_segments(a)
    if a.until or a.project_glob or a.exclude_project_glob or a.turns:
        ap.error("--until、--project-glob、--exclude-project-glob、--turns 只用在 --segments")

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
    print(summary("发出 → 第一笔蓝字", [r["first_reply_s"] for r in matched], "秒"))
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
        print(summary("发出 → 第一笔蓝字", [gap(r, "replied") for r in timed], "秒"))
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
