"""在 inkthink 里运行 tools/checks.py run（三部分同时跑，写测试记录），用 show [提交] 查看已有的测试记录，
或用 related [--run] [文件…] 挑出改了这几个文件（不给就是还没提交的改动）要跑的测试（--run 就去跑，不写记录）。"""
import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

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


def run_unit(repo, files=()):
    """tests/run_unit.py 把单元测试分几路同时跑，汇总的样子和 unittest 一样。files 给了就只跑这几个测试文件。"""
    return capture([sys.executable, "tests/run_unit.py", *files], repo / "inkthink")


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


def run_browser(repo, files=()):
    """files 给了就只跑 tests/browser 下这几个（文件名，按名字精确挑）。"""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        extra = ["--files", ",".join(files)] if files else []
        code, output = capture(["node", "tests/run_browser.mjs", folder, *extra], repo / "inkthink")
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
    # 同一个工作目录同时跑两次时，先跑完的那次会把「在跑」的标记删掉、另一次还在跑：一次只让一个跑。
    # 拿不到锁就抛 ValueError（main 印出来、返回 1），不跑、不放标记、不写记录
    with worktree_lock(repo):
        return run_locked(repo, skip, runners, out)


def run_locked(repo, skip, runners, out):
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


def run_together(repo, names, runners, out):
    """这几部分同时跑，每部分一个线程（各自起自己的子进程）；交回 {名字: (结果, 输出, 秒数)}，秒数是它自己从开始到结束。
    抛出 OSError/SubprocessError 的记成 not_found/failed；抛出别的（包括 KeyboardInterrupt）的，等别的部分都结束后
    在这里（主线程）照样抛出去。主线程等的时候隔一会儿醒一次，Ctrl+C 打得断。"""
    results, raised = {}, {}

    def work(name):
        started = time.monotonic()
        try:
            try:
                code, output = runners[name](repo)
                suite = parse_suite(name, code, output)
            except (OSError, subprocess.SubprocessError) as exc:
                status = "not_found" if isinstance(exc, FileNotFoundError) else "failed"
                suite, output = {"status": status, "counts": {}}, str(exc)
            results[name] = (suite, output, time.monotonic() - started)
        except BaseException as exc:  # noqa: B036 别的线程里的异常带回主线程再抛
            raised[name] = exc

    threads = []
    for name in names:
        out(f"正在跑 {name}……")
        thread = threading.Thread(target=work, args=(name,), name=f"checks-{name}", daemon=True)
        thread.start()
        threads.append(thread)
    for thread in threads:
        while thread.is_alive():
            thread.join(0.2)
    for name in names:
        if name in raised:
            raise raised[name]
    return results


def run_suites(repo, head, skip, runners, out):
    branch = git(repo, "branch", "--show-current").strip()
    folder = common_dir(repo) / "inkpad-checks"
    folder.mkdir(exist_ok=True)
    suites = {}
    # 每次用各自的日志，写完三份日志再一次换上记录，别的工作目录随时可以读。
    with tempfile.NamedTemporaryFile(dir=folder, prefix=head + "-", suffix=".tmp", delete=False) as pending:
        tmp = Path(pending.name)
    try:
        started_all = time.monotonic()
        done = run_together(repo, [name for name in SUITES if name not in skip], runners, out)
        total = time.monotonic() - started_all
        for name in SUITES:
            if name in skip:
                suite, output, seconds = {"status": "skipped", "counts": {}}, "按 --skip 跳过。", 0.0
            else:
                suite, output, seconds = done[name]
            log = folder / f"{tmp.stem}-{name}.log"
            # 过了的只留末尾 60 行；没过的整份留下——哪几项没过散在输出各处，浏览器那套自己的日志又在临时目录里、跑完就删了
            lines = output.splitlines()
            log.write_text("\n".join(lines[-60:] if suite["status"] == "passed" else lines) + "\n", encoding="utf-8")
            suites[name] = dict(suite, seconds=round(seconds, 3), log=log.name)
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
    out(f"整套用时 {total:.2f} 秒（三部分同时跑）")
    return 0 if passed else 1


# ---------- related：改了这几个文件，要跑哪些测试（挑不准时宁多不少） ----------
TESTS_DIR = "inkthink/tests/"
BROWSER_DIR = "inkthink/tests/browser/"
STATIC_DIR = "inkthink/static/"
PLUGIN_DIR = "inkpad-plugin/"
# 扫整个仓库的测试：改了什么都跑（查换行编码的、查公开副本里的词的）
ALWAYS_UNIT = ("test_repo_hygiene.py", "test_make_release.py")
# 按后缀把仓库里一类文件全扫一遍的测试：改了这类文件就跑（test_install_sh 查仓库根和 .github/scripts 下所有 .sh）
SUFFIX_SCANNERS = {".sh": "test_install_sh.py"}
# 子代理的定义文件（.claude/agents/*.md）：名字没有哪个 .py 提到，只有管子代理的这份测试查它们（2026-12-22）
AGENTS_DIR = ".claude/agents/"
AGENTS_TEST = "test_guard.py"
# 浏览器测试起的 Python：这几个和它们直接间接导入的模块改了，浏览器测试全跑
BROWSER_ROOTS = ("inkthink/server.py", "inkthink/tests/make_test_cert.py")
BROWSER_ALL = ("inkthink/tests/browser_lib.mjs", "inkthink/tests/run_browser.mjs")
PY_NAME = re.compile(r"[\w.-]+\.py\b")
STATIC_WORD = re.compile(r"static(?!method)", re.IGNORECASE)  # static/、STATIC、check_static 都算，staticmethod 不算


def repo_path(repo, name):
    """命令行给的文件名变成仓库里的相对路径（用 /）：绝对路径、相对当前目录找得到的、相对仓库根找得到的都认；
    都找不到（比如删掉了的）就当成相对仓库根。"""
    root = Path(repo).resolve()
    path = Path(name)
    for candidate in ([path] if path.is_absolute() else [Path.cwd() / path, root / path]):
        if candidate.exists() or path.is_absolute():
            try:
                return candidate.resolve().relative_to(root).as_posix()
            except ValueError:
                pass
    name = name.replace("\\", "/")
    while name.startswith("./"):
        name = name[2:]
    return name


def worktree_changes(repo):
    """还没提交的改动：和 HEAD 比改了的（含暂存的、删掉的），加上没跟踪的新文件。"""
    raw = git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD", "--")
    raw += "\0" + git(repo, "ls-files", "--others", "--exclude-standard", "-z")
    return sorted({f for f in raw.split("\0") if f})


def is_unit_test(f):
    rest = f[len(TESTS_DIR):]
    return f.startswith(TESTS_DIR) and "/" not in rest and rest.startswith("test") and rest.endswith(".py")


def is_node_test(f):
    """tests/ 下（不在 browser/ 里）给 node 跑的测试脚本，比如 test_props_tablet.mjs。"""
    rest = f[len(TESTS_DIR):]
    return f.startswith(TESTS_DIR) and "/" not in rest and rest.endswith(".mjs")


def is_browser_test(f):
    rest = f[len(BROWSER_DIR):]
    return f.startswith(BROWSER_DIR) and "/" not in rest and rest.endswith(".mjs")


def dotted(f):
    parts = list(PurePosixPath(f).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def imported_names(f, text):
    """这个 Python 文件导入的名字（函数里的、相对导入、importlib.import_module("x") 都算）。"""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return set()
    package = dotted(f).split(".")
    if not f.endswith("__init__.py"):
        package = package[:-1]
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = ".".join(package[:max(len(package) - (node.level - 1), 0)])
                module = ".".join(x for x in (base, node.module) if x)
            else:
                module = node.module or ""
            if module:
                names.add(module)
            names.update(f"{module}.{a.name}" if module else a.name for a in node.names if a.name != "*")
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str):
            func = node.func
            if (func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")) in ("import_module",
                                                                                                "__import__"):
                names.add(node.args[0].value)
    return names


class Graph:
    """仓库里每个 Python 文件导入了谁、文本里提到了哪个 .py（起子进程跑脚本的靠这个连上）。"""

    def __init__(self, repo, extra=()):
        self.repo = repo
        files = set(git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0"))
        self.texts = {}
        for f in sorted(files):
            if not f:
                continue
            try:
                self.texts[f] = (repo / f).read_text("utf-8", errors="replace")
            except OSError:
                pass  # 删了还没提交的
        self.py = sorted({f for f in self.texts if f.endswith(".py")} | {f for f in extra if f.endswith(".py")})
        by_last, by_base = {}, {}
        for f in self.py:
            by_last.setdefault(dotted(f).rsplit(".", 1)[-1], []).append(f)
            by_base.setdefault(PurePosixPath(f).name, []).append(f)
        self.edges = {}
        for f in self.py:
            text = self.texts.get(f, "")
            out = set()
            for name in imported_names(f, text):
                for g in by_last.get(name.rsplit(".", 1)[-1], []):
                    full = dotted(g)
                    if full == name or full.endswith("." + name):
                        out.add(g)
            for base in set(PY_NAME.findall(text)):
                out.update(by_base.get(base, []))
            out.discard(f)
            self.edges[f] = out
        self.back = {}
        for f, targets in self.edges.items():
            for g in targets:
                self.back.setdefault(g, set()).add(f)

    def mentioning(self, word, only=None):
        """文本里提到 word（前后不连着别的名字字符）的文件。"""
        pattern = re.compile(rf"(?<![\w-]){re.escape(word)}(?![\w-])")
        return {f for f, text in self.texts.items() if (only is None or only(f)) and pattern.search(text)}

    def mentioning_any(self, words, only=None):
        """文本里提到 words 里任何一个（前后不连着别的名字字符）的文件。"""
        if not words:
            return set()
        alternatives = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
        pattern = re.compile(rf"(?<![\w-])(?:{alternatives})(?![\w-])")
        return {f for f, text in self.texts.items() if (only is None or only(f)) and pattern.search(text)}

    def node_tests(self, scripts):
        """跑这几个 node 测试脚本的单元测试：同名的 test_x.py（用 with_suffix(".mjs") 起它），加上提到脚本名字的。"""
        found = set()
        for script in scripts:
            found.add(script[:-len(".mjs")] + ".py")
            found |= self.mentioning(PurePosixPath(script).name, only=is_unit_test)
        return found

    def users(self, seeds):
        """直接间接导入（或提到）seeds 里任何一个的 Python 文件，连 seeds 自己。"""
        seen, todo = set(seeds), list(seeds)
        while todo:
            for g in self.back.get(todo.pop(), ()):
                if g not in seen:
                    seen.add(g)
                    todo.append(g)
        return seen

    def needs(self, roots):
        """roots 直接间接导入（或提到）的 Python 文件，连 roots 自己。"""
        seen, todo = set(roots), list(roots)
        while todo:
            for g in self.edges.get(todo.pop(), ()):
                if g not in seen:
                    seen.add(g)
                    todo.append(g)
        return seen


def pick(repo, files):
    """改了 files（仓库里的相对路径，用 /）要跑什么。unit、browser 是文件名的集合，或 "all"。"""
    graph = Graph(repo, extra=files)
    browser_py = graph.needs([f for f in BROWSER_ROOTS if f in graph.edges])
    unit, browser, plugin, unknown, quiet = set(), set(), False, [], []
    for f in files:
        if f.startswith(NO_TEST_PREFIXES) or f in NO_TEST_FILES:
            quiet.append(f)
            continue
        name = PurePosixPath(f).name
        hit = False
        if is_unit_test(f) and (repo / f).is_file():
            unit.add(name)
            hit = True
        # Python 文件：直接间接导入了它的、提到它的。static/ 下的：文本里提到它名字或 static 的测试本身
        # （服务按目录发这些文件；模块里提到它的那条不走：server.py 提到好几个页面文件，走了就差不多是全部）。
        # 别的文件（测试的样例、说明、配置样板……）：提到它名字的 Python 文件，再加上直接间接导入了这些的
        if f.endswith(".py"):
            reach = graph.users({f})
        elif f.startswith(STATIC_DIR):
            reach = graph.mentioning(name, only=is_unit_test) | {
                g for g, text in graph.texts.items() if is_unit_test(g) and STATIC_WORD.search(text)}
            # tests/ 下 node 跑的 test_x.mjs 读 static 里的文件，由同名的 test_x.py 起（with_suffix(".mjs")，不写名字）
            reach |= graph.node_tests({g for g, text in graph.texts.items() if is_node_test(g)
                                       and (STATIC_WORD.search(text) or name in text)})
        else:
            reach = graph.users(graph.mentioning(name, only=lambda g: g.endswith(".py")))
            if is_node_test(f):
                reach |= graph.node_tests({f})
        scanner = SUFFIX_SCANNERS.get(PurePosixPath(f).suffix.lower())
        if scanner:
            reach.add(TESTS_DIR + scanner)
        if f.startswith(AGENTS_DIR) and f.endswith(".md"):
            reach.add(TESTS_DIR + AGENTS_TEST)
        found = {PurePosixPath(g).name for g in reach if is_unit_test(g) and (repo / g).is_file()}
        if found:
            unit |= found
            hit = True
        if f.startswith(STATIC_DIR) or f in BROWSER_ALL or f in browser_py:
            browser = "all"
            hit = True
        elif f.startswith(BROWSER_DIR) and f.endswith(".mjs") and (repo / f).is_file():
            if browser != "all":
                browser.add(name)
            hit = True
        # 浏览器测试直接用到的文件（tools/board_page.py 由 board_page.mjs 起、fixtures/grouping.json 由 grouping.mjs 读）：
        # tests/browser/*.mjs 的文本里提到它的文件名的，挑上；Python 文件再加上提到「直接间接导入了它的 Python 文件」的（宁多不少）
        words = {name} | ({PurePosixPath(g).name for g in reach if g.endswith(".py")} if f.endswith(".py") else set())
        using = {PurePosixPath(g).name for g in graph.mentioning_any(words, only=is_browser_test)}
        if using:
            if browser != "all":
                browser |= using
            hit = True
        if f.startswith(PLUGIN_DIR):
            plugin = True
            unit |= {PurePosixPath(g).name for g in graph.mentioning("inkpad-plugin", only=is_unit_test)}
            hit = True
        if not hit:
            unknown.append(f)
    if unknown:
        unit, browser, plugin = "all", "all", True
    elif unit or browser or plugin:
        unit |= {n for n in ALWAYS_UNIT if (repo / TESTS_DIR / n).is_file()}
    return dict(unit=unit, browser=browser, plugin=plugin, unknown=unknown, quiet=quiet)


def describe_pick(files, picked, out):
    out(f"改了的文件（{len(files)} 个）：")
    for f in files:
        out("  " + f)
    for f in picked["unknown"]:
        out(f"认不出 {f} 该跑哪些测试，所以全部跑。")
    if picked["quiet"]:
        out("不用测的（内部记录、说明里的图、给帮手看的规矩）：" + "、".join(picked["quiet"]))
    for key, label in (("unit", "单元测试"), ("browser", "浏览器测试")):
        chosen = picked[key]
        if chosen == "all":
            out(f"{label}：全部")
        elif chosen:
            out(f"{label}（{len(chosen)} 个）：" + " ".join(sorted(chosen)))
        else:
            out(f"{label}：不用跑")
    out("插件测试：" + ("要跑" if picked["plugin"] else "不用跑"))


def related(repo, files, run_them, runners, out):
    if not files:
        files = worktree_changes(repo)
    if not files:
        out("没有改动的文件，不用跑测试。")
        return 0
    picked = pick(repo, files)
    describe_pick(files, picked, out)
    if not run_them:
        return 0
    chosen = {}
    if picked["unit"]:
        names = () if picked["unit"] == "all" else tuple(sorted(picked["unit"]))
        chosen["unit"] = lambda r, n=names: runners["unit"](r, n)
    if picked["browser"]:
        names = () if picked["browser"] == "all" else tuple(sorted(picked["browser"]))
        chosen["browser"] = lambda r, n=names: runners["browser"](r, n)
    if picked["plugin"]:
        chosen["plugin"] = runners["plugin"]
    if not chosen:
        out("没有要跑的测试。")
        return 0
    started = time.monotonic()
    done = run_together(repo, [n for n in SUITES if n in chosen], chosen, out)
    passed = True
    for name in SUITES:
        if name not in done:
            continue
        suite, output, seconds = done[name]
        if suite["status"] != "passed":
            passed = False
            out(f"===== {name} 的输出 =====\n{output.rstrip()}")
        out(summary(name, dict(suite, seconds=seconds)))
    out(f"共用时 {time.monotonic() - started:.2f} 秒（没有写测试记录：记录只由 run 写）")
    return 0 if passed else 1


def main(argv=None, repo=REPO, unit=run_unit, browser=run_browser, plugin=run_plugin, out=print):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("run").add_argument("--skip", choices=SUITES, nargs="+", action="extend", default=[])
    sub.add_parser("show").add_argument("commit", nargs="?", default="HEAD")
    rel = sub.add_parser("related")
    rel.add_argument("--run", action="store_true")
    rel.add_argument("files", nargs="*")
    args = parser.parse_args(argv)
    try:
        if args.action == "run":
            return run(repo, args.skip, dict(unit=unit, browser=browser, plugin=plugin), out)
        if args.action == "related":
            files = [repo_path(repo, f) for f in args.files]
            return related(repo, files, args.run, dict(unit=unit, browser=browser, plugin=plugin), out)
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
