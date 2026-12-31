"""timing.py 的分段（--segments）：全用编的对话记录，不读真实的。

每项的说明里写了：改坏哪里，这一项会报错。
"""
import csv
import io
import json
import os
import shutil
import subprocess
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
import statistics
import tempfile
import unittest
from unittest import mock

from tools import timing

T0 = datetime(2026, 12, 7, 8, 25, 35, tzinfo=timezone.utc)
CST = timezone(timedelta(hours=8))
SID = "20261207-162535-ab12"
# 编的布局，和这台电脑上的样子一致：主仓库 X:\code\notes，实验沙盒在旁边的 X:\code\notes-work\tmp 下面。
# 平常的项目文件夹名是沙盒那个的前缀、大小写不同（盘符小写），按前缀比或分大小写都会出错。
SANDBOX_GLOB = "X--code-notes-work-tmp-*"
SANDBOX = "X--code-notes-work-tmp-step1-exp-run1-work"
NORMAL = "x--code-notes"


def at(sec, base=T0):
    return (base + timedelta(seconds=sec)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def prompt(sec, text=None, as_str=False, base=T0, **kw):
    """交稿那一行（或他打的字）：内容是字符串（无头）或块的列表（平时）。"""
    text = text if text is not None else f'【草稿纸】编的一页 submission="{SID}"'
    content = text if as_str else [{"type": "text", "text": text}]
    return {"type": "user", "timestamp": at(sec, base), "message": {"role": "user", "content": content}, **kw}


def asst(sec, *blocks, mid="msg_1", base=T0, **kw):
    return {"type": "assistant", "timestamp": at(sec, base), "message": {"id": mid, "role": "assistant", "content": list(blocks)}, **kw}


def think():
    return {"type": "thinking", "thinking": "…"}


def text():
    return {"type": "text", "text": "…"}


def tool(name, tid, path=None):
    return {"type": "tool_use", "id": tid, "name": name, "input": {"file_path": path} if path else {"command": "…"}}


def result(sec, tid, base=T0):
    return {"type": "user", "timestamp": at(sec, base),
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": "ok"}]}}


def req(sec, base=T0):
    return {"type": "api-request", "timestamp": at(sec, base), "id": "r"}


def plain_reply(base=T0, sid=SID):
    """最简单的一轮：交稿 0 → 请求 1 → 想完 4 → ink_reply 5 → 回执 5.1。"""
    return [prompt(0, f'【草稿纸】编的 submission="{sid}"', base=base), req(1, base), asst(4, think(), base=base),
            asst(5, tool("mcp__inkpad__ink_reply", "r1"), base=base), result(5.1, "r1", base)]


def probe_rows():
    """照 2026-12-07 无头 claude 探针那一次的行的先后（内容是编的）；时刻编成整数好算。"""
    return [
        {"type": "queue-operation", "timestamp": at(-1.7), "operation": "enqueue"},
        {"type": "queue-operation", "timestamp": at(-1.7), "operation": "dequeue"},
        prompt(0, as_str=True),
        {"type": "attachment", "timestamp": at(0)},
        {"type": "attachment", "timestamp": at(0)},
        {"type": "atis-latch", "atis": {}},
        {"type": "attachment", "timestamp": at(0.04)},
        {"type": "attachment", "timestamp": at(0.04)},
        {"type": "attachment", "timestamp": at(0.05)},
        {"type": "api-request-shape", "timestamp": at(0.3)},
        # 没有时刻的行：内容里也有块（真的记录里就是这样），不能算进来
        {"type": "api-request-blob", "message": {"content": [text(), {"type": "text", "text": "【草稿纸】"}]}},
        {"type": "api-request-blob", "message": {"content": [text()]}},
        req(0.3),
        {"type": "last-prompt", "lastPrompt": "…"},
        {"type": "atis-latch", "atis": {}},
        {"type": "tools-used", "tools": []},
        asst(3.0, think()),
        asst(3.2, tool("Read", "t1", "E:/sandbox/page.png")),
        result(3.25, "t1"),
        {"type": "attachment", "timestamp": at(3.26)},
        {"type": "api-request-blob", "message": {"content": [think(), tool("Read", "t1", "E:/sandbox/page.png")]}},
        req(4.0),
        {"type": "last-prompt", "lastPrompt": "…"},
        {"type": "atis-latch", "atis": {}},
        {"type": "tools-used", "tools": []},
        asst(19.0, think()),
        asst(22.5, tool("mcp__inkpad__ink_reply", "r1")),
        result(22.55, "r1"),
        {"type": "api-request-blob", "message": {"content": [think(), tool("mcp__inkpad__ink_reply", "r1")]}},
        req(22.6),
        asst(24.0, text(), mid="msg_2"),
        {"type": "last-prompt", "lastPrompt": "…"},
        {"type": "cost-state", "totalCostUSD": 0},
    ]


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8", newline="\n")


def ok(turns):
    return [t for t in turns if t["status"] == "ok"]


class Segments(unittest.TestCase):
    def test_probe_order_gives_exact_segments(self):
        """探针那一串行：四段、总、全部写完都精确等于编的秒数。
        把 prep 的起点换成第一行输出、把 think 的终点错算成请求开始、把「最后一次请求」取成第一次或 ink_reply 之后那次、
        land 不按回执算、全部写完停在 ink_reply、没时刻的行没跳过而报错，这项都会失败。"""
        turns = timing.split_turns(probe_rows())
        self.assertEqual(len(turns), 1)
        t = turns[0]
        self.assertEqual(t["status"], "ok")
        self.assertEqual((t["prep"], t["think"], t["write"], t["land"]), (4.0, 15.0, 3.5, 0.05))
        self.assertEqual((t["total"], t["all_done"]), (22.5, 24.0))
        self.assertEqual((t["images"], t["other"], t["group"], t["requests"]), (1, {}, "plain", 2))
        self.assertEqual(t["submission"], SID)
        self.assertEqual(t["arrived"], "2026-12-07T08:25:35.000Z")

    def test_no_think_block_in_final_message(self):
        """最后那条消息只有 tool_use：想、写记「无」，取图、总、落纸照算，不报错。
        把「每次请求清空想完那一刻」去掉（会拿上一条消息里的 thinking 算出负的想），这项会失败。"""
        rows = [prompt(0), req(0.5), asst(2.0, think()), asst(2.1, tool("Read", "a", "x/page.png")), result(2.2, "a"),
                req(3.0), asst(9.0, tool("mcp__inkpad__ink_reply", "r1"), mid="m2"), result(9.1, "r1")]
        t = timing.split_turns(rows)[0]
        self.assertEqual(t["status"], "ok")
        self.assertEqual((t["prep"], t["think"], t["write"], t["land"], t["total"]), (3.0, None, None, 0.1, 9.0))
        self.assertEqual(t["kind"], "none")
        n, sh = timing.shares([t])
        self.assertEqual((n, sh), (0, {}))

    def test_several_image_reads_stay_plain(self):
        """读了三张图（扩展名大小写不一）：读图 3 张、别的 0 件、分到只读图。
        读图的扩展名比较不转小写、或把读图也算成别的，这项会失败。"""
        rows = [prompt(0), req(0.4), asst(2.0, think()),
                asst(2.1, tool("Read", "a", "E:/s/crop.png")), asst(2.2, tool("Read", "b", "E:/s/SHEET.JPG")),
                asst(2.3, tool("Read", "c", "E:/s/overview.jpeg")),
                result(2.4, "a"), result(2.5, "b"), result(2.6, "c"),
                req(3.0), asst(10.0, think()), asst(12.0, tool("mcp__inkpad__ink_reply", "r1")), result(12.1, "r1")]
        t = timing.split_turns(rows)[0]
        self.assertEqual((t["images"], t["other"], t["group"]), (3, {}, "plain"))
        self.assertEqual((t["prep"], t["think"], t["write"]), (3.0, 7.0, 2.0))

    def test_other_tools_before_reply_counted_by_name(self):
        """回答前读了 .md、跑了 Bash、写了文件：分到「先做了别的」，按工具名各 1 次；
        ink_reply 那一行里排在它后面的块、ink_reply 之后的工具都不算。
        把 Read .md 当成读图、把 ink_reply 之后的工具也数进去，这项会失败。"""
        rows = [prompt(0), req(0.5), asst(2.0, think()), asst(2.5, tool("Read", "m", "C:/memory/MEMORY.md")),
                result(2.6, "m"), req(3.0), asst(4.0, tool("Bash", "b")), result(9.0, "b"),
                req(9.5), asst(11.0, tool("Write", "w", "E:/s/out.txt")), result(11.2, "w"),
                req(12.0), asst(13.0, tool("Read", "p", "E:/s/page.png")), result(13.1, "p"),
                req(14.0), asst(30.0, think()),
                asst(33.0, tool("mcp__inkpad__ink_reply", "r1"), tool("Edit", "e", "E:/s/x.py")),
                result(33.05, "r1"), result(33.5, "e"), req(34.0), asst(35.0, tool("Bash", "b2")), result(36.0, "b2")]
        t = timing.split_turns(rows)[0]
        self.assertEqual(t["other"], {"Read": 1, "Bash": 1, "Write": 1})
        self.assertEqual((t["images"], t["group"], t["requests"]), (1, "extra", 5))
        self.assertEqual((t["prep"], t["think"], t["write"], t["land"], t["total"], t["all_done"]),
                         (14.0, 16.0, 3.0, 0.05, 33.0, 35.0))

    def test_land_uses_the_reply_own_result(self):
        """同一条消息里先 Read 再 ink_reply，回执按 tool_use_id 对上 ink_reply 自己的那一行。
        改回「ink_reply 之后第一行工具结果」，落纸会取成 Read 的 0.5 秒，这项会失败。"""
        rows = [prompt(0), req(1), asst(8.0, think()), asst(9.0, tool("Read", "x", "a/p.png")),
                asst(10.0, tool("mcp__inkpad__ink_reply", "r1")), result(10.5, "x"), result(10.7, "r1")]
        t = timing.split_turns(rows)[0]
        self.assertAlmostEqual(t["land"], 0.7, places=6)
        self.assertEqual(t["images"], 1)

    def test_sidechain_rows_ignored(self):
        """isSidechain 的行不算：子代理的用户行不截断这一轮，子代理的 ink_reply 不当成第一次写回。
        去掉 isSidechain 的过滤，这一轮要么被截断（0 轮）、要么总用时变成 3 秒，这项会失败。"""
        rows = [prompt(0), req(1),
                prompt(2, "子代理收到的话", isSidechain=True),
                asst(3, tool("mcp__inkpad__ink_reply", "s1"), isSidechain=True),
                asst(5, think()), asst(6, tool("mcp__inkpad__ink_reply", "r1")), result(6.1, "r1")]
        turns = timing.split_turns(rows)
        self.assertEqual(len(turns), 1)
        self.assertEqual((turns[0]["status"], turns[0]["total"], turns[0]["prep"]), ("ok", 6.0, 1.0))

    def test_turn_without_reply_not_counted(self):
        """一轮里没有 ink_reply：记成 no_reply，不进统计；下一次交稿照算。
        把没写回的也算进统计（或因为它报错），这项会失败。"""
        rows = [prompt(0), req(1), asst(5, text()),
                prompt(100), req(101), asst(110, think()), asst(112, tool("mcp__inkpad__ink_reply", "r1")), result(112.1, "r1")]
        turns = timing.split_turns(rows)
        self.assertEqual([t["status"] for t in turns], ["no_reply", "ok"])
        self.assertEqual(turns[0]["total"], None)
        self.assertEqual(ok(turns)[0]["total"], 12.0)
        n, _ = timing.shares(turns)
        self.assertEqual(n, 1)

    def test_next_user_row_cuts_turn(self):
        """下一条用户行（他打的字、「【草稿纸·整本】」）截断这一轮：后面的 ink_reply 不算这次交稿的，
        全部写完也停在截断之前。不截断的话，第一轮会算出 15 秒的写回、全部写完 30 秒，这项会失败。"""
        rows = [prompt(0), req(1), asst(3, text()),
                prompt(10, "他打的一句话"), req(11), asst(15, tool("mcp__inkpad__ink_reply", "r0")), result(15.1, "r0"),
                prompt(100), req(101), asst(104, think()), asst(105, tool("mcp__inkpad__ink_reply", "r1")), result(105.1, "r1"),
                req(105.2), asst(108, text()),
                prompt(120, "【草稿纸·整本】不是单页交稿"), asst(130, text())]
        turns = timing.split_turns(rows)
        self.assertEqual([t["status"] for t in turns], ["no_reply", "ok"])
        self.assertEqual((turns[1]["total"], turns[1]["all_done"]), (5.0, 8.0))

    def test_meta_user_row_does_not_cut_turn(self):
        """读了几张图以后 Claude Code 插进来一行 isMeta 的用户行（2026-12-07 S1 实验的真样子，内容是编的）：不截断这一轮；
        isMeta 而以「【草稿纸】」开头的照样算新的一轮。把 cuts_turn 换回 is_plain_user，第一轮会记成没写回，这项会失败；
        把 isMeta 的行一律不算，第二次交稿会并进第一轮，这项也会失败。"""
        rows = [prompt(0), req(0.3), asst(2.0, think()), asst(2.1, tool("Read", "a", "E:/s/page.jpg")), result(2.2, "a"),
                prompt(2.25, "图很大，已经缩小", as_str=True, isMeta=True),
                req(2.3), asst(50.0, think()), asst(52.0, tool("mcp__inkpad__ink_reply", "r1")), result(52.1, "r1"),
                prompt(80, as_str=True, isMeta=True), req(80.5), asst(90, tool("mcp__inkpad__ink_reply", "r2")), result(90.1, "r2")]
        turns = timing.split_turns(rows)
        self.assertEqual([t["status"] for t in turns], ["ok", "ok"])
        self.assertEqual((turns[0]["total"], turns[0]["prep"], turns[0]["images"]), (52.0, 2.3, 1))
        self.assertEqual(turns[1]["total"], 10.0)

    def test_quantiles(self):
        """中位、四分位、p90 用线性插值（和初量脚本、numpy 默认一样）。
        换成「取最近的那个数」或分母用 n 而不是 n-1，这项会失败。"""
        vals = [3, 1, 4, 1, 5, 9, 2, 6]
        self.assertAlmostEqual(timing.quantile(vals, .5), 3.5)
        self.assertAlmostEqual(timing.quantile(vals, .25), 1.75)
        self.assertAlmostEqual(timing.quantile(vals, .75), 5.25)
        self.assertAlmostEqual(timing.quantile(vals, .9), 6.9)
        self.assertEqual(statistics.quantiles(vals, n=4, method="inclusive"), [1.75, 3.5, 5.25])
        d = timing.describe(list(range(1, 14)) + [None])
        self.assertEqual((d["n"], d["median"], d["p25"], d["p75"]), (13, 7, 4, 10))
        self.assertAlmostEqual(d["p90"], 11.8)
        self.assertIsNone(timing.quantile([], .5))

    def test_shares_of_summed_seconds(self):
        """四段占比：只用四段都有的轮，分母是这些轮四段秒数的和，四个比例加起来是 1。
        分母改成总用时（不含落纸）或把没有「想」的轮也算进分母，这项会失败。"""
        mk = lambda p, th, w, la: {"prep": p, "think": th, "write": w, "land": la}  # noqa: E731
        n, sh = timing.shares([mk(2, 6, 2, 1), mk(1, 2, 1, 0), mk(5, None, None, 0)])
        self.assertEqual(n, 2)
        self.assertAlmostEqual(sh["prep"], 3 / 15)
        self.assertAlmostEqual(sh["think"], 8 / 15)
        self.assertAlmostEqual(sh["write"], 3 / 15)
        self.assertAlmostEqual(sh["land"], 1 / 15)


class Projects(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write_jsonl(self.root / SANDBOX / "11111111-aaaa.jsonl", probe_rows())
        write_jsonl(self.root / NORMAL / "22222222-bbbb.jsonl", plain_reply(base=T0 - timedelta(days=1)))
        write_jsonl(self.root / "e--other" / "33333333-cccc.jsonl", [prompt(0, "别的项目的话"), asst(1, text())])
        (self.root / "e--empty" / "memory").mkdir(parents=True)
        # 沙盒的式子平时按仓库所在的位置现算；这里钉成编的那个，测试不随仓库放在哪台电脑、哪个文件夹变
        patcher = mock.patch.object(timing, "sandbox_globs", return_value=(SANDBOX_GLOB,))
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sandbox_excluded_by_default(self):
        """默认不算实验沙盒（项目文件夹名合 sandbox_globs() 的式子），并记下排除了哪个、其中几轮。
        把排除的前缀改掉或不再默认排除，这项会失败。"""
        scan = timing.scan_projects([self.root])
        self.assertEqual([(t["project"], t["session"]) for t in scan["turns"]], [(NORMAL, "22222222-bbbb")])
        self.assertEqual(scan["skipped"], {SANDBOX: 1})
        self.assertEqual(scan["folders"], 3)

    def test_project_glob_includes_sandbox(self):
        """给了 --project-glob 就只算合它的，不再默认排除沙盒；--exclude-project-glob 总是排除。
        给了 include 还照旧排除沙盒、或 include 没生效，这项会失败。"""
        scan = timing.scan_projects([self.root], include=[SANDBOX_GLOB])
        self.assertEqual([t["project"] for t in scan["turns"]], [SANDBOX])
        self.assertEqual(scan["turns"][0]["prep"], 4.0)
        scan = timing.scan_projects([self.root], include=["*"], exclude=[NORMAL])
        self.assertEqual([t["project"] for t in scan["turns"]], [SANDBOX])

    def test_cli_report_and_turns_csv(self):
        """命令行：报出排除了几个文件夹、几轮；--turns 写的 CSV 第一格就是 project（不带 BOM），列和数对。
        CSV 写成 utf-8-sig、会话号不是文件名、交稿编号没取到，这项会失败。"""
        out = self.root / "turns.csv"
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = timing.main(["--segments", "--projects", str(self.root), "--data", str(self.root / "nope"),
                                "--project-glob", "*", "--exclude-project-glob", NORMAL, "--turns", str(out)])
        self.assertEqual(code, 0)
        raw = out.read_bytes()
        self.assertTrue(raw.startswith(b"project,"))
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
        self.assertEqual(list(rows[0].keys()), list(timing.TURN_FIELDS))
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["project"], r["session"], r["submission"], r["status"]), (SANDBOX, "11111111-aaaa", SID, "ok"))
        self.assertEqual((r["prep_s"], r["think_s"], r["write_s"], r["land_s"], r["total_s"], r["all_done_s"]),
                         ("4.0", "15.0", "3.5", "0.05", "22.5", "24.0"))
        self.assertEqual((r["images"], r["other_tools"], r["date"]), ("1", "", T0.astimezone().date().isoformat()))
        self.assertIn("没算的 1 个（其中有写回的 1 轮）", buf.getvalue())

        buf = io.StringIO()
        with redirect_stdout(buf):
            timing.main(["--segments", "--projects", str(self.root), "--turns", str(self.root / "t.json")])
        self.assertIn("没算的 1 个（其中有写回的 1 轮）：" + SANDBOX, buf.getvalue())
        recs = json.loads((self.root / "t.json").read_text("utf-8"))
        self.assertEqual([(x["project"], x["other_tools"], x["total_s"]) for x in recs], [(NORMAL, {}, 5.0)])

    def test_other_tools_column_and_odd_submission(self):
        """别的工具写成「名:次数;名:次数」；submission 不像编号的不取（不把消息里的别的字带出去）。
        改成把引号里随便什么都取出来，这项会失败。"""
        rows = [prompt(0, '【草稿纸】 submission="有 空格 <x>"'), req(1), asst(2, tool("Bash", "b")), result(3, "b"),
                asst(4, tool("Bash", "b2")), result(5, "b2"), asst(6, tool("Grep", "g")), result(7, "g"),
                req(8), asst(9, tool("mcp__inkpad__ink_reply", "r1")), result(9.1, "r1")]
        write_jsonl(self.root / NORMAL / "44444444-dddd.jsonl", rows)
        out = self.root / "t.csv"
        with redirect_stdout(io.StringIO()):
            timing.main(["--segments", "--projects", str(self.root), "--turns", str(out)])
        got = {r["session"]: r for r in csv.DictReader(io.StringIO(out.read_text("utf-8")))}
        self.assertEqual((got["44444444-dddd"]["other_tools"], got["44444444-dddd"]["submission"]), ("Bash:2;Grep:1", ""))

    def test_old_mode_rejects_segment_only_flags(self):
        """--until 这些只用在 --segments；不带 --segments 给了要报错，不悄悄忽略。
        去掉这道检查（它们在旧的输出里被悄悄忽略），这项会失败（--data 指向空的临时文件夹，不会去读真的 data/）。"""
        (self.root / "data" / "submissions").mkdir(parents=True)
        for flags in (["--until", "2026-12-02"], ["--turns", str(self.root / "x.csv")], ["--project-glob", "*"]):
            with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
                timing.main(flags + ["--data", str(self.root / "data"), "--projects", str(self.root)])

    def test_report_groups_and_shares(self):
        """报告里「只读图」「先做了别的」各报各的：轮数、取图那一行、四段占比、工具表对得上编的数。
        把两组对调、占比按错的分母算、或「先做了别的」的工具表数错，这项会失败。"""
        base = T0 + timedelta(days=2)
        rows = plain_reply(base=base) + [
            prompt(100, base=base), req(101, base), asst(102, tool("Bash", "b"), base=base), result(110, "b", base),
            req(111, base), asst(120, think(), base=base), asst(125, tool("mcp__inkpad__ink_reply", "r2"), base=base),
            result(125.5, "r2", base)]
        write_jsonl(self.root / NORMAL / "55555555-eeee.jsonl", rows)
        buf = io.StringIO()
        with redirect_stdout(buf):
            timing.main(["--segments", "--projects", str(self.root), "--project-glob", NORMAL])
        out = buf.getvalue()
        plain = out.split("== 只读图就回答：")[1].split("==")[0]
        extra = out.split("== 回答前先做了别的：")[1]
        # 只读图两轮（两份记录里的 plain_reply）：取图 1、想 3、写 1、落纸 0.1
        self.assertTrue(plain.startswith("2 轮"))
        self.assertIn("| 取图 prep | 2 | 1.0 | 1.0 | 1.0 | 1.0 |", plain)
        self.assertIn("四段各占加总秒数（四段都有的 2 轮）：取图 19.6%，想 58.8%，写 19.6%，落纸 2.0%", plain)
        # 先做了别的一轮：取图 11、想 9、写 5、落纸 0.5
        self.assertTrue(extra.startswith("1 轮"))
        self.assertIn("| 取图 prep | 1 | 11.0 | 11.0 | 11.0 | 11.0 |", extra)
        self.assertIn("四段各占加总秒数（四段都有的 1 轮）：取图 43.1%，想 35.3%，写 19.6%，落纸 2.0%", extra)
        self.assertIn("用到的工具（用了的轮数／次数）：Bash 1/1", extra)

    def test_reply_without_request_row_not_split(self):
        """有 ink_reply、但记录里没有 api-request 行（拆不了）：记成 no_request，总和落纸照算，四段不算、不进占比。
        把它当成能拆的（取图从 None 算起会报错或算出别的数），这项会失败。"""
        rows = [prompt(0), asst(3, think()), asst(4, tool("mcp__inkpad__ink_reply", "r1")), result(4.2, "r1")]
        t = timing.split_turns(rows)[0]
        self.assertEqual((t["status"], t["prep"], t["think"], t["write"]), ("no_request", None, None, None))
        self.assertEqual(t["total"], 4.0)
        self.assertAlmostEqual(t["land"], 0.2, places=6)
        self.assertEqual(timing.shares([t]), (0, {}))


class Days(unittest.TestCase):
    def test_since_until_inclusive_local_days(self):
        """--since、--until 按本机时区的日子、含头含尾：11-27 零点和 12-02 23:59:59 在里面，前后各一秒不在。
        --until 写成小于（不含当天）、或拿 UTC 的日子比，这项会失败。"""
        local = lambda s: datetime.fromisoformat(s).replace(tzinfo=CST)  # noqa: E731
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for i, s in enumerate(["2026-11-26T23:59:59", "2026-11-27T00:00:00", "2026-12-02T23:59:59", "2026-12-03T00:00:00"]):
            write_jsonl(root / NORMAL / f"s{i}.jsonl", plain_reply(base=local(s)))
        scan = timing.scan_projects([root], since="2026-11-27", until="2026-12-02", tz=CST)
        self.assertEqual(sorted(t["session"] for t in scan["turns"]), ["s1", "s2"])
        self.assertEqual(sorted(t["date"] for t in scan["turns"]), ["2026-11-27", "2026-12-02"])


class SandboxPlace(unittest.TestCase):
    """实验沙盒的式子在运行时由仓库的位置算出来，不写死本机路径（2026-12-08，暂定）。
    在这台电脑上算出来的和原来写死的一样，是交付时在本机另跑脚本核的（本机的文件夹名不能写进公开的测试）；
    这里用编的路径钉住同一个样子：主仓库 X:\\code\\notes → 沙盒 X:\\code\\notes-work\\tmp → 式子 X--code-notes-work-tmp-*。"""

    def test_folder_name_and_sandbox_shape(self):
        """路径里字母数字以外的字（冒号、反斜杠、斜杠、连字号）都换成 -；沙盒是主仓库旁边「<名字>-work」里的 tmp。
        只换反斜杠、漏了 -work、tmp 放错一层，这项会失败。"""
        self.assertEqual(timing.claude_project_name(PureWindowsPath(r"X:\code\notes-work\tmp")), "X--code-notes-work-tmp")
        self.assertEqual(timing.claude_project_name(PurePosixPath("/home/u/notes.x/tmp")), "-home-u-notes-x-tmp")
        self.assertEqual(timing.sandbox_dir(PureWindowsPath(r"X:\code\notes")), PureWindowsPath(r"X:\code\notes-work\tmp"))
        self.assertEqual(timing.sandbox_dir(PurePosixPath("/home/u/notes")), PurePosixPath("/home/u/notes-work/tmp"))

    def test_globs_wired_from_main_checkout(self):
        """sandbox_globs() 把主仓库 → 沙盒 → 文件夹名 → 加 -* 接起来：合沙盒下面的文件夹，不合主仓库自己和沙盒本身。
        漏了 -*、不经 main_checkout、拿 inkthink 文件夹当仓库，这项会失败。"""
        seen = []

        def fake_main(repo):
            seen.append(Path(repo))
            return PureWindowsPath(r"X:\code\notes")

        with mock.patch.object(timing, "main_checkout", side_effect=fake_main):
            globs = timing.sandbox_globs.__wrapped__()
        self.assertEqual(globs, (SANDBOX_GLOB,))
        self.assertEqual(seen, [timing.ROOT.parent])
        self.assertTrue(timing._matches(SANDBOX, globs))
        self.assertFalse(timing._matches(NORMAL, globs))
        self.assertFalse(timing._matches("X--code-notes-work-tmp", globs))
        self.assertFalse(timing._matches("x--code-notes-work-dev", globs))


@unittest.skipUnless(shutil.which("git"), "没有 git")
class MainCheckout(unittest.TestCase):
    """main_checkout 在主工作目录、它的子文件夹、开发用的工作目录（git worktree）里算出来的都是主仓库。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()  # 临时目录可能是短文件名；git 回的是长路径
        env = mock.patch.dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
                              GIT_CEILING_DIRECTORIES=str(self.base))
        env.start()
        self.addCleanup(env.stop)
        for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"):
            os.environ.pop(k, None)

    def git(self, cwd, *args):
        subprocess.run(["git", "-C", str(cwd), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

    def test_main_sub_and_worktree_agree(self):
        """三处都回到主仓库，沙盒都是 notes-work\\tmp。在主工作目录里 git 回的是相对的 .git：拿当前目录去补
        （跑测试时当前目录不在临时仓库里），或者开发目录不往回算到主仓库，这项会失败。"""
        main = self.base / "code" / "notes"
        (main / "sub").mkdir(parents=True)
        self.git(main, "init", "-q")
        self.git(main, "commit", "-q", "--allow-empty", "-m", "start")
        dev = self.base / "code" / "notes-work" / "dev"
        self.git(main, "worktree", "add", "-q", "-b", "dev", str(dev))
        for repo in (main, main / "sub", dev):
            with self.subTest(repo=repo.name):
                self.assertEqual(timing.main_checkout(repo), main)
                self.assertEqual(timing.sandbox_dir(timing.main_checkout(repo)), self.base / "code" / "notes-work" / "tmp")

    def test_falls_back_without_repo_or_git(self):
        """不在仓库里、git 跑不起来时返回原路径，不报错（公开副本可能是下载的压缩包）。
        把出错的情况往外抛、或回 None，这项会失败。"""
        plain = self.base / "plain"
        plain.mkdir()
        self.assertEqual(timing.main_checkout(plain), plain)
        with mock.patch.object(timing.subprocess, "run", side_effect=OSError("no git")):
            self.assertEqual(timing.main_checkout(plain), plain)
        with mock.patch.object(timing.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 20)):
            self.assertEqual(timing.main_checkout(plain), plain)


# ---------- --first-ok（B-3） ----------
R_READ = [{"type": "read", "anchor": "g1", "text": "…"}]
R_NOTE = [{"type": "note", "anchor": "g1", "text": "…"}]
R_OK = "已写到草稿纸：草稿本第 1 页，共 1 条"


def reply_use(sec, tid, items, base=T0, name="mcp__inkpad__ink_reply"):
    return asst(sec, {"type": "tool_use", "id": tid, "name": name, "input": {"submission": SID, "items": items}}, base=base)


def reply_res(sec, tid, text, err=False, base=T0):
    b = {"type": "tool_result", "tool_use_id": tid, "content": [{"type": "text", "text": text}]}
    if err:
        b["is_error"] = True
    return {"type": "user", "timestamp": at(sec, base), "message": {"role": "user", "content": [b]}}


def first_ok_rows(base=T0, sid=SID, mark="【草稿纸】"):
    """读法先成了（6 秒）→ 失败（服务器出错）→ 成了但 note 被退回（12 秒）→ 看得见的（15 秒）。"""
    return [prompt(0, f'{mark}编的 submission="{sid}"', base=base), req(1, base),
            reply_use(5, "a", R_READ, base), reply_res(6, "a", R_OK, base=base),
            reply_use(8, "b", R_NOTE + R_READ, base),
            reply_res(9, "b", "<tool_use_error>没写成：服务器出错：x</tool_use_error>", True, base),
            reply_use(10, "c", R_NOTE + R_READ, base), reply_res(12, "c", R_OK + "\n第 1 条 note 没写上：缺少 text。", base=base),
            reply_use(14, "d", R_NOTE, base), reply_res(15, "d", R_OK, base=base)]


def failed_first_rows(base=T0, sid=SID):
    """第一次出错 → 没标出错但开头是失败的话 → 认不出的一句（不算成）→ 成了、看得见（11 秒）。"""
    return [prompt(0, f'【草稿纸】编的 submission="{sid}"', base=base), req(1, base),
            reply_use(3, "a", R_NOTE, base), reply_res(4, "a", "<tool_use_error>没写成：服务器出错：x</tool_use_error>", True, base),
            reply_use(5, "b", R_NOTE, base), reply_res(7, "b", "没写成：连不上草稿纸服务（h）：x", base=base),
            reply_use(8, "c", R_NOTE, base), reply_res(9, "c", "认不出的一句", base=base),
            reply_use(10, "d", R_NOTE, base), reply_res(11, "d", R_OK, base=base)]


class FirstOk(unittest.TestCase):
    def test_first_ok_and_first_visible(self):
        """第一次写回成功 6 秒（只交了读法那次也算成功），第一次看得见 15 秒。
        把只交读法的也算看得见（会得 6）、把出错的当成功（会得 9）、不减退回的那条（会得 12），这项都会失败。"""
        t = timing.split_turns(first_ok_rows(), marks=timing.FIRST_OK_MARKS)[0]
        self.assertEqual((t["total"], t["to_ok"], t["to_visible"]), (5.0, 6.0, 15.0))
        self.assertEqual((t["first_read_only"], t["first_failed"]), (True, False))

    def test_first_call_failed(self):
        """第一次就失败；没标出错、但以失败的话开头的也算失败；认不出的结果不算成功。
        只看 is_error、或者把认不出的算成功，这项会失败。"""
        t = timing.split_turns(failed_first_rows())[0]
        self.assertEqual((t["first_failed"], t["first_read_only"], t["to_ok"], t["to_visible"]), (True, False, 11.0, 11.0))

    def test_english_mark_only_with_first_ok_marks(self):
        """英文「[ThinkPaper]」开头的交稿：--first-ok 的标记认，缺省（--segments）照旧不认，它的输出不变。"""
        rows = first_ok_rows(mark="[ThinkPaper] ")
        self.assertEqual(timing.split_turns(rows), [])
        self.assertEqual(len(timing.split_turns(rows, marks=timing.FIRST_OK_MARKS)), 1)

    def test_items_as_json_string_and_rejected_index(self):
        """items 写成 JSON 字符串也认；退回的第 k 条从 1 数、对着 items（英文的也认）。"""
        items = R_READ + R_NOTE
        self.assertEqual(timing.reply_items(json.dumps(items)), items)
        self.assertIsNone(timing.reply_items("不是 JSON"))
        self.assertTrue(timing.reply_visible(items, R_OK))
        self.assertFalse(timing.reply_visible(items, R_OK + "\n第 2 条 note 没写上：x。"))
        self.assertTrue(timing.reply_visible(items, R_OK + "\n第 1 条 read 没写上：x。"))
        self.assertFalse(timing.reply_visible(items, "Written to ThinkPaper: p, 2 items\nItem 2 note was not written: x."))
        self.assertFalse(timing.reply_visible(R_READ, R_OK))

    def test_rank_quantile_and_spread(self):
        """90 分位取最近秩（不插值）；中位是平常的中位数。"""
        self.assertEqual(timing.rank_quantile(range(1, 11), .9), 9)
        self.assertEqual(timing.rank_quantile([3, 1, 2], .9), 3)
        self.assertEqual(timing.spread([4, 1, 3, 2]), (4, 2.5, 4, 4))
        self.assertEqual(timing.spread([None]), (0, None, None, None))
        self.assertEqual(timing.window("2026-12-07"), ("2026-11-08", "2026-12-07"))

    def test_cli_first_ok(self):
        """命令行 --first-ok：三轮（一轮在 30 天前），表里的数对；不出项目文件夹名、交稿编号。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        base = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        folder = "x--SNTLFOLDERQ"
        old_sid, failed_sid = "20261028-120000-ab12", "20261207-130000-cd34"
        write_jsonl(root / folder / "s1.jsonl", first_ok_rows(base=base))
        write_jsonl(root / folder / "s2.jsonl", first_ok_rows(base=base - timedelta(days=40), sid=old_sid))
        write_jsonl(root / folder / "s3.jsonl", failed_first_rows(base=base + timedelta(hours=1), sid=failed_sid))
        with mock.patch.object(timing, "sandbox_globs", return_value=(SANDBOX_GLOB,)):
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = timing.main(["--first-ok", "--projects", str(root), "--today", "2026-12-07"])
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("| 进对话 → 第一次写回成功（秒） | 3 | 6.0 | 11.0 | 11.0 | 2 | 8.5 | 11.0 | 11.0 |", out)
        self.assertIn("| 进对话 → 第一次写回了看得见的（秒） | 3 | 15.0 | 15.0 | 15.0 | 2 | 13.0 | 15.0 | 15.0 |", out)
        self.assertIn("| 其中第一次只交了读法（items 全是 read） | 2 | 1 |", out)
        self.assertIn("| 其中第一次失败了 | 1 | 1 |", out)
        for s in (folder, "SNTLFOLDERQ", SID, old_sid, failed_sid, str(root)):
            self.assertNotIn(s, out)

    def test_cli_first_ok_flags(self):
        """--first-ok 不和 --segments、--turns 一起用；--today 只给 --first-ok。"""
        for argv in (["--first-ok", "--segments"], ["--first-ok", "--turns", "x.csv"], ["--segments", "--today", "2026-12-07"],
                     ["--today", "2026-12-07"]):
            with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
                timing.main(argv)


def prep_row(sub, kind="send", ai="Claude", total=1000.0, steps=None, pool=None, fitz=0.0, holders=None, t=1_765_800_000_000):
    """服务记的一行（server.py 的 record_prep 写的样子）。"""
    steps = steps or {"body": 10.0, "load": total - 10.0}
    return {"id": sub, "src": "server", "kind": kind, "t": t, "sid": "S", "ai": ai, "total_ms": total,
            "send_lock_ms": steps.get("send_lock", 0.0), "fitz_wait_ms": fitz, "fitz_waits": len(holders or {}),
            "fitz_holders": holders or {}, "steps": steps, "pool": pool or {}, "pages": 1}


class PrepReportTest(unittest.TestCase):
    """--prep：读 data/metrics/prep.jsonl（2026-12-15 分段计时）。编的几行，数对得上；不出投递编号、对话编号。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"
        (self.data / "metrics").mkdir(parents=True)

    def run_prep(self, rows, *extra):
        write_jsonl(self.data / "metrics" / "prep.jsonl", rows)
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = timing.main(["--prep", "--data", str(self.data), *extra])
        self.assertEqual(code, 0)
        return buf.getvalue()

    def test_steps_locks_and_three_ais(self):
        """主线程各段按中位、90 分位、最长列，「合计占比」按加总；池里的另列、不和主线程相加；等锁按谁拿着合计；按哪一家分。
        改坏：把池里的加进「一共多久」、九成位取错、按 ai 分错，这里的数就对不上。"""
        a, b, c, d = "20261215-100000-aaaa", "20261215-100100-bbbb", "20261215-100200-cccc", "20261215-100300-dddd"
        rows = [
            prep_row(a, total=4000.0, steps={"body": 1000.0, "load": 3000.0}, pool={"reco": 9000.0},
                     fitz=2500.0, holders={"api_thumb": {"n": 2, "ms": 2000.0}, "本次交页": {"n": 1, "ms": 500.0}}),
            prep_row(b, ai="Codex", total=2000.0, steps={"body": 500.0, "load": 1500.0}),
            prep_row(c, ai="不知道", total=6000.0, steps={"body": 2000.0, "load": 4000.0},
                     fitz=1000.0, holders={"api_thumb": {"n": 1, "ms": 1000.0}}),
            prep_row(d, kind="send_all", ai="Gemini", total=50000.0, steps={"body": 0.0, "page_image": 50000.0}),
            {"id": a, "src": "tablet", "t": 1, "resp_ms": 4500.0, "kind": "send"},
            {"id": a, "src": "tablet", "t": 2, "blue_ms": 20000.0},
            {"id": b, "src": "tablet", "t": 3, "resp_ms": 2500.0, "kind": "send", "queued": True},
            {"id": b, "src": "tablet", "t": 4, "blue": "not_open"},
            {"id": c, "src": "tablet", "t": 5, "resp_ms": 6500.0, "kind": "send", "hidden": True},
            {"id": a, "src": "shown", "t": 1_765_800_010_000, "sid": "S"},
            {"id": a, "src": "shown", "t": 1_765_800_020_000, "sid": "S"},  # 服务重启后又记了一行：取最早的
            "坏的一行",
        ]
        out = self.run_prep(rows)
        self.assertIn("服务记的 4 次（单页交 3、几页一起交 1、快照 0）", out)
        self.assertIn("| 单页交 | 3 | 4.00 | 6.00 | 6.00 |", out)
        self.assertIn("| 几页一起交 | 1 | 50.00 | 50.00 | 50.00 |", out)
        self.assertIn("| body 收请求体 | 4 | 0.75 | 2.00 | 2.00 | 5.6% |", out)
        self.assertIn("| load 读页、存截图 | 3 | 3.00 | 4.00 | 4.00 | 13.7% |", out)
        self.assertIn("| reco Windows 识别 | 1 | 9.00 | 9.00 | 9.00 |", out)
        self.assertIn("| 等渲染锁（FITZ_LOCK，几个线程合计） | 2 | 1.75 | 2.50 | 2.50 |", out)
        self.assertIn("| api_thumb（缩略图） | 3 | 3.00 |", out)
        self.assertIn("| 本次交页（这次交页自己的另一个线程） | 1 | 0.50 |", out)
        for ai, line in (("Claude", "| Claude | 1 | 4.00 | 4.00 | 4.00 |"), ("Codex", "| Codex | 1 | 2.00 | 2.00 | 2.00 |"),
                         ("Gemini", "| Gemini | 1 | 50.00 | 50.00 | 50.00 |"), ("不知道", "| 不知道 | 1 | 6.00 | 6.00 | 6.00 |")):
            self.assertIn(line, out, ai)
        # 平板：排着队的单列；中间进过后台的不算进去，只数个数；没开着的数个数
        self.assertIn("| 点「AI」→ 拿到回话 | 1 | 4.50 | 4.50 | 4.50 |", out)
        self.assertIn("| 点「AI」→ 第一笔看得见的蓝字 | 1 | 20.00 | 20.00 | 20.00 |", out)
        self.assertIn("| 排着队后来才发的：点「AI」→ 拿到回话 | 1 | 2.50 | 2.50 | 2.50 |", out)
        self.assertIn("蓝字到时那一页没开着 1 次", out)
        self.assertIn("中间进过后台的 1 行没算进上面", out)
        self.assertIn("| 收到请求 → 第一次看得见的写回（服务的钟） | 1 | 10.00 | 10.00 | 10.00 |", out)
        self.assertIn("认不出的行 1 行", out)
        for s in (a, b, c, d, "| S |"):
            self.assertNotIn(s, out)

    def test_since_and_empty(self):
        """--since 按投递编号的日子筛（含当天）；没有 prep.jsonl 时说一句，不出错。"""
        rows = [prep_row("20261214-100000-aaaa", total=1000.0), prep_row("20261215-100000-bbbb", total=3000.0)]
        out = self.run_prep(rows, "--since", "2026-12-15")
        self.assertIn("服务记的 1 次", out)
        self.assertIn("| 单页交 | 1 | 3.00 | 3.00 | 3.00 |", out)
        (self.data / "metrics" / "prep.jsonl").unlink()
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(timing.main(["--prep", "--data", str(self.data)]), 0)
        self.assertIn("还没有 data/metrics/prep.jsonl", buf.getvalue())

    def test_prep_flag_conflicts(self):
        for argv in (["--prep", "--segments"], ["--prep", "--first-ok"], ["--prep", "--turns", "x.csv"]):
            with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
                timing.main(argv)


class DefaultReportNameTest(unittest.TestCase):
    def test_replied_is_called_first_write_back(self):
        """缺省输出里服务记的 replied 叫「第一次写回」（只交读法也记，不一定看得见；12-15 以前叫「第一笔蓝字」）。量法不动。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name) / "data"
        (data / "submissions").mkdir(parents=True)
        (data / "metrics").mkdir()
        sub = "20261215-100000-aaaa"
        write_jsonl(data / "metrics" / "rounds.jsonl", [{"id": sub, "stage": "sent", "t": 1000, "sid": "S"},
                                                        {"id": sub, "stage": "replied", "t": 7000, "sid": "S"}])
        buf = io.StringIO()
        with redirect_stdout(buf):
            timing.main(["--data", str(data), "--projects", str(Path(tmp.name) / "none")])
        out = buf.getvalue()
        self.assertIn("| 发出 → 第一次写回 | 6 秒 | 6–6 秒 | 6 秒 | 1 |", out)
        self.assertNotIn("第一笔蓝字", out)


if __name__ == "__main__":
    unittest.main()
