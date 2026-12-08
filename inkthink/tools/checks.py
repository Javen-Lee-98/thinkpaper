"""在 inkthink 里运行 tools/checks.py run，或用 show [提交] 查看已有的测试记录。"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SUITES = ("unit", "browser", "plugin")
LABEL = {"passed": "通过", "failed": "没过", "skipped": "跳过", "not_found": "没找到"}
# 改了也不用重测的：内部记录、说明里的图、给帮手看的规矩。别的 .md 不在内——两份说明、手册、插件里的技能文件都有测试在查
NO_TEST_PREFIXES = ("inkthink/docs/", "assets/")
NO_TEST_FILES = ("AGENTS.md",)
# 整套测试在跑的标记：放在这个工作目录自己的 git 目录（git rev-parse --absolute-git-dir）里，跑完就删。
# 守卫钩子 guard.py 读它（guard.json 的 suite_lock 写的就是这个名字）：见到它就拒绝改这个工作目录和提交（2026-12-07，规矩 23）
SUITE_MARKER = "inkpad-suite-running"


def git(repo, *args, env=None):
    return subprocess.run(["git", "--no-optional-locks", "-C", str(repo), *args], capture_output=True,
                          encoding="utf-8", errors="replace", check=True, env=env).stdout


def revision(repo, ref):
    return git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()


def common_dir(repo):
    return Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())


def suite_marker(repo):
    return Path(git(repo, "rev-parse", "--absolute-git-dir").strip()) / SUITE_MARKER


@contextmanager
def worktree_lock(repo):
    """同一个工作目录一次只让一个脚本动手。进程退出时系统会释放锁。"""
    folder = Path(git(repo, "rev-parse", "--absolute-git-dir").strip())
    with (folder / "inkpad-worktree.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("这个工作目录正由另一个脚本使用，稍后再试。") from exc
        yield


def changes(repo, *, untracked=False, ignored=False):
    """每条是 Git 的两列状态、空格和完整文件名；改名按删除加新增算。"""
    opts = ["--ignored=matching"] if ignored else []
    raw = git(repo, "status", "--porcelain=v1", "-z", "--no-renames", "--ignore-submodules=none",
              "--untracked-files=" + ("all" if untracked else "no"), *opts)
    return raw.rstrip("\0").split("\0") if raw else []


def changed_files(repo, old, new):
    raw = git(repo, "diff", "--name-only", "--no-renames", "-z", old, new, "--")
    return raw.rstrip("\0").split("\0") if raw else []


def _read_record(folder, commit):
    try:
        record = json.loads((folder / (commit + ".json")).read_text("utf-8"))
    except FileNotFoundError:
        return None
    if record["commit"] != commit:
        raise ValueError("测试记录里的提交号和文件名对不上。")
    return record


def record_for(repo, commit):
    return _read_record(common_dir(repo) / "inkpad-checks", revision(repo, commit))


def covered(repo, commit):
    folder = common_dir(repo) / "inkpad-checks"
    head = revision(repo, commit)
    for candidate in git(repo, "rev-list", "-n", "31", head).splitlines():
        record = _read_record(folder, candidate)
        if record and record["all_passed"] is True:
            files = changed_files(repo, candidate, head) if candidate != head else []
            if all(f.startswith(NO_TEST_PREFIXES) or f in NO_TEST_FILES for f in files):
                return record, candidate, files
            break
    return None


def capture(args, cwd):
    # Python 在 Windows 上写到管道时也用 UTF-8，浏览器和插件的输出本来就是 UTF-8。
    result = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding="utf-8", errors="replace",
                            env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1"))
    return result.returncode, result.stdout


def run_unit(repo):
    return capture([sys.executable, "-m", "unittest", "discover", "-s", "tests"], repo / "inkthink")


def failed_browser_logs(output, folder):
    """没过的浏览器测试各自的日志（run_browser.mjs 写在 <临时目录>/logs/<名字>.log，里面是那个测试脚本打出来的全部东西），
    接在汇总后面一起留下。2026-11-25 用户定的：有一次 zotero 那个测试 10 秒就中断、没打出结果，单独重跑又都过，
    那一遍的日志跟着临时目录删了，原因没法查。太长的只留末尾。"""
    plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)
    parts = []
    for name in dict.fromkeys(re.findall(r"(?m)^FAIL (\S+?)\.mjs", plain)):
        try:
            text = (Path(folder) / "logs" / (name + ".log")).read_text("utf-8", errors="replace")
        except OSError:
            text = "（没找到这个测试的日志）\n"
        if len(text) > 200_000:
            text = "（前面的省略了）\n" + text[-200_000:]
        parts.append(f"\n===== {name}.mjs 自己的日志 =====\n{text}")
    return "".join(parts)


def run_browser(repo):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        code, output = capture(["node", "tests/run_browser.mjs", folder], repo / "inkthink")
        return code, output + failed_browser_logs(output, folder)  # 趁临时目录还在，把没过的那几个的日志读出来


def claude_exe():
    override = os.environ.get("INKPAD_CLAUDE_EXE")
    if override:
        path = Path(override)
        return path.resolve() if path.is_file() else None
    extensions = Path.home() / ".vscode" / "extensions"
    candidates = []
    for path in extensions.glob("anthropic.claude-code-*/resources/native-binary/claude.exe"):
        version = re.match(r"anthropic\.claude-code-(\d+(?:\.\d+)*)", path.parents[2].name)
        if version and path.is_file():
            candidates.append((tuple(map(int, version[1].split("."))), path))
    return max(candidates)[1] if candidates else None


def run_plugin(repo):
    exe = claude_exe()
    if not exe:
        raise FileNotFoundError("没找到 claude.exe。")
    return capture([str(exe), "plugin", "test", "."], repo / "inkpad-plugin" / "inkpad")


def parse_suite(name, code, output):
    """解析测试自己的汇总。没打出完整汇总时不能记成通过。"""
    plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)
    counts = {}
    if name == "unit":
        match = re.search(r"(?m)^Ran (\d+) tests? in [\d.]+s\s*$", plain)
        if match:
            counts["tests"] = int(match[1])
        tail = plain[match.end():] if match else ""
        ok = match and re.search(r"(?m)^OK(?: \(.*\))?\s*$", tail) and "FAILED" not in tail
    elif name == "browser":
        match = re.search(r"(?m)^(\d+)/(\d+) 个测试通过，共检查 (\d+) 项", plain)
        if match:
            counts = dict(zip(("passed", "total", "checks"), map(int, match.groups())))
        ok = match and counts["passed"] == counts["total"]
    else:
        for field in ("pass", "fail"):
            match = re.search(rf"(?m)^[ \t]*(\d+) {field}[ \t]*$", plain)
            if match:
                counts[field] = int(match[1])
        ok = "pass" in counts and counts.get("fail") == 0
    return {"status": "passed" if code == 0 and ok else "failed", "counts": counts}


def summary(name, suite):
    counts = suite["counts"]
    if name == "unit" and "tests" in counts:
        detail = f"{counts['tests']} 项"
    elif name == "browser" and "total" in counts:
        detail = f"{counts['passed']}/{counts['total']} 个测试，共检查 {counts['checks']} 项"
    elif name == "plugin" and "pass" in counts and "fail" in counts:
        detail = f"{counts['pass']} 项通过，{counts['fail']} 项没过"
    else:
        detail = "没有完整计数"
    return f"{name} {LABEL[suite['status']]}（{detail}，{suite['seconds']:.2f} 秒）"


def run(repo, skip, runners, out):
    dirty = changes(repo)
    if dirty:
        out("跟踪的文件有未提交的改动，测试结果要对得上一个提交。请先提交。\n" + "\n".join(dirty))
        return 2
    head = revision(repo, "HEAD")
    marker = suite_marker(repo)
    # 一行 JSON。上次的没删掉（进程被强行结束）就直接覆盖；跑完不管过没过、出没出异常（包括 Ctrl+C）都删掉。
    started = datetime.now(timezone.utc).isoformat()
    marker.write_text(json.dumps(dict(pid=os.getpid(), started=started, head=head)) + "\n", encoding="utf-8")
    try:
        return run_suites(repo, head, skip, runners, out)
    finally:
        marker.unlink(missing_ok=True)


def run_suites(repo, head, skip, runners, out):
    branch = git(repo, "branch", "--show-current").strip()
    folder = common_dir(repo) / "inkpad-checks"
    folder.mkdir(exist_ok=True)
    suites = {}
    # 每次用各自的日志，写完三份日志再一次换上记录，别的工作目录随时可以读。
    with tempfile.NamedTemporaryFile(dir=folder, prefix=head + "-", suffix=".tmp", delete=False) as pending:
        tmp = Path(pending.name)
    try:
        for name in SUITES:
            started = time.monotonic()
            if name in skip:
                suite, output = {"status": "skipped", "counts": {}}, "按 --skip 跳过。"
            else:
                out(f"正在跑 {name}……")
                try:
                    code, output = runners[name](repo)
                    suite = parse_suite(name, code, output)
                except (OSError, subprocess.SubprocessError) as exc:
                    status = "not_found" if isinstance(exc, FileNotFoundError) else "failed"
                    suite, output = {"status": status, "counts": {}}, str(exc)
            log = folder / f"{tmp.stem}-{name}.log"
            # 过了的只留末尾 60 行；没过的整份留下——哪几项没过散在输出各处，浏览器那套自己的日志又在临时目录里、跑完就删了
            lines = output.splitlines()
            log.write_text("\n".join(lines[-60:] if suite["status"] == "passed" else lines) + "\n", encoding="utf-8")
            suites[name] = dict(suite, seconds=round(time.monotonic() - started, 3), log=log.name)
        if revision(repo, "HEAD") != head or changes(repo):
            out("跑测试期间提交或跟踪的文件变了，不能把这次结果记在原提交上。")
            return 2
        passed = all(s["status"] == "passed" for s in suites.values())
        record = dict(commit=head, branch=branch, when=datetime.now(timezone.utc).isoformat(),
                      suites=suites, all_passed=passed)
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(folder / (head + ".json"))
    finally:
        tmp.unlink(missing_ok=True)
    out("测试记录已写到提交 " + head)
    for name in SUITES:
        out(summary(name, suites[name]))
    return 0 if passed else 1


def main(argv=None, repo=REPO, unit=run_unit, browser=run_browser, plugin=run_plugin, out=print):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("run").add_argument("--skip", choices=SUITES, nargs="+", action="extend", default=[])
    sub.add_parser("show").add_argument("commit", nargs="?", default="HEAD")
    args = parser.parse_args(argv)
    try:
        if args.action == "run":
            return run(repo, args.skip, dict(unit=unit, browser=browser, plugin=plugin), out)
        record = record_for(repo, args.commit)
        if record is None:
            out(f"{args.commit} 没有测试记录。")
            return 1
        out(json.dumps(record, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        out(f"没能读写测试记录：{exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
