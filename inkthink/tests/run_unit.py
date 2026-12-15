"""单元测试分几路同时跑。在 inkthink 里：

    python tests/run_unit.py [--jobs N] [--timeout 秒] [--times 文件] [测试文件名…]

不给文件名就跑 tests/test*.py 全部；给了只跑这几个（test_x.py、test_x 都认）。
先照 python -m unittest discover -s tests 的办法列出应跑的每一项；按文件分片，预计超过 30 秒的文件再按测试切开
（同一个类放在一起；类本身超过 30 秒、又没有 setUpClass/tearDownClass 的才把类切开）；
每片起一个子进程（本文件的「干活模式」），N 个子进程一片一片地取。子进程每项开始、结束各往结果文件写一行 JSON。
全部跑完后拿「应跑的」逐项对账：卡死被停掉的、进程崩掉没跑完的、没有跑到的，每项都记成出错，一项不漏。
最后照 unittest 的样子汇总（ERROR:/FAIL: 段落、Ran N tests in X.XXXs、OK 或 FAILED (...)），tools/checks.py 照旧能认。

同时跑几个：--jobs，或环境变量 INK_UNIT_JOBS；都没给时 min(6, max(1, 逻辑核数 // 3))。
整台电脑上同时在跑的单元测试共用一份名额（tests/slots.py 的 unit 池；INK_TEST_SLOTS 改大小、INK_TEST_SLOTS_DIR 改位置）：
每片拿到一个名额才起子进程，跑完放回；真正同时跑几个是 --jobs 和池子里还空着的名额里小的那个，拿不到就隔一会儿再试、一直等。
每片的超时：--timeout，缺省 600 秒；超时就停掉这一片的整棵进程树。
上次各项用时记在 --times 给的文件里，没给时在这个仓库的 git 目录里（inkpad-unit-times.json），用来估每片多久。
只用标准库，Python 3.10 起、Windows/Linux/macOS 都能跑。名字不以 test 开头：discover 不会把它当测试收进去。
"""
import argparse
import itertools
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUDGET = 30.0  # 一片预计最多跑多少秒
PER_TEST = BUDGET / 25  # 一项用时都没记录时，每项按这么多秒估：一片最多 25 项
TIMES_NAME = "inkpad-unit-times.json"
DEFAULT_TIMEOUT = 600.0
SEP1, SEP2 = "=" * 70, "-" * 70


# ---------- 子进程里用的：照 discover -s tests 摆好导入路径、逐项记结果 ----------

def use_paths(tests):
    """照 python -m unittest discover -s tests（在 tests 的上一层运行）：tests 在 sys.path 最前，当前目录第二。
    sys.path[0] 原来是本文件所在的文件夹，换掉（--dir 给了别的测试文件夹时，不该从这里导入）。"""
    top = tests.parent
    os.chdir(top)
    rest = [p for p in sys.path[1:] if p not in (str(tests), str(top))]
    sys.path[:] = [str(tests), str(top)] + rest


def describe(test):
    """和 unittest 的 TextTestResult.getDescription 一样（descriptions 开着）：str(test)，有文档串再接第一行。"""
    doc = test.shortDescription()
    return "\n".join((str(test), doc)) if doc else str(test)


def flatten(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test


def is_failed_load(test):
    """discover 导入不了的文件变成的那一项（unittest.loader._FailedTest）。"""
    return type(test).__name__ == "_FailedTest" and type(test).__module__ == "unittest.loader"


class EventResult(unittest.TestResult):
    """照 unittest.TestResult 记（traceback 的样子、算法都是它的），每件事另往结果文件写一行。
    i 是这一项在本片里的位置；类、模块一级的 setUpClass/setUpModule 出的事（_ErrorHolder）没有位置。"""

    def __init__(self, write, index):
        super().__init__()
        self.write = write
        self.index = index
        self.clock = {}
        self.kinds = {}
        self.holders = []

    def _i(self, test):
        return self.index.get(id(getattr(test, "test_case", test)))  # 子测试（subTest）算在它的那一项上

    def startTest(self, test):
        super().startTest(test)
        self.clock[id(test)] = time.perf_counter()
        self.kinds[id(test)] = []
        self.write(e="start", i=self._i(test), id=test.id(), desc=describe(test))

    def stopTest(self, test):
        super().stopTest(test)
        seconds = time.perf_counter() - self.clock.pop(id(test), time.perf_counter())
        kinds = self.kinds.pop(id(test), [])
        self.write(e="stop", i=self._i(test), id=test.id(), result=",".join(kinds) or "pass", seconds=round(seconds, 4))

    def _outcome(self, kind, test, text=None):
        i = self._i(test)
        desc = describe(test)
        if i is None:
            self.holders.append(desc)
        owner = id(getattr(test, "test_case", test))
        if owner in self.kinds:
            self.kinds[owner].append(kind)
        self.write(e="outcome", i=i, kind=kind, desc=desc, text=text)

    def addError(self, test, err):
        super().addError(test, err)
        self._outcome("error", test, self.errors[-1][1])

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._outcome("fail", test, self.failures[-1][1])

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            fail = issubclass(err[0], test.failureException)
            self._outcome("fail" if fail else "error", subtest, (self.failures if fail else self.errors)[-1][1])

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._outcome("skip", test, reason)

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._outcome("xfail", test)

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._outcome("xpass", test)


def open_writer(path):
    out = open(path, "a", encoding="utf-8")

    def write(**fields):
        out.write(json.dumps(fields, ensure_ascii=False) + "\n")
        out.flush()  # 每行马上交给系统：进程被停掉、崩掉，写过的行都还在
    return out, write


def run_tests(pairs, write):
    """在这个进程里跑这几项（pairs 是 [(本片里的位置, 测试)]），照 TextTestRunner 的样子开关警告、调 startTestRun。
    跑完后，被 setUpClass/setUpModule 挡掉、一直没开始的项各写一行 blocked：unittest 不把它们算进 Ran。"""
    index = {id(t): i for i, t in pairs}
    seen = set()

    def write_seen(**fields):
        if fields.get("e") == "start" and fields.get("i") is not None:
            seen.add(fields["i"])
        write(**fields)

    result = EventResult(write_seen, index)
    with warnings.catch_warnings():
        if not sys.warnoptions:  # unittest.main 的缺省（python -m unittest 也是）
            warnings.simplefilter("default")
            warnings.filterwarnings("module", category=DeprecationWarning, message=r"Please use assert\w+ instead.")
        result.startTestRun()
        try:
            unittest.TestSuite([t for _, t in pairs])(result)
        finally:
            result.stopTestRun()
    failed_modules = {d[len("setUpModule ("):-1] for d in result.holders if d.startswith("setUpModule (")}
    for i, test in pairs:
        if i in seen:
            continue
        cls = type(test)
        if getattr(cls, "_classSetupFailed", False):
            write(e="blocked", i=i, id=test.id(), why=f"setUpClass ({unittest.util.strclass(cls)})")
        elif cls.__module__ in failed_modules:
            write(e="blocked", i=i, id=test.id(), why=f"setUpModule ({cls.__module__})")


def worker(tests, job_file):
    use_paths(tests)
    job = json.loads(Path(job_file).read_text("utf-8"))
    out, write = open_writer(job["result"])
    with out:
        loader = unittest.TestLoader()
        pairs = []
        for i, name in enumerate(job["ids"]):  # 照理每个 id 正好载入一项；载入不了的 unittest 给一项出错的
            pairs += [(i, t) for t in flatten(loader.loadTestsFromNames([name]))]
        run_tests(pairs, write)
        write(e="done")
    return 0


def own_fixture(cls, name):
    mine = getattr(getattr(cls, name, None), "__func__", None)
    return mine is not getattr(unittest.TestCase, name).__func__


def lister(tests, out_file, patterns):
    """列出应跑的每一项（和 discover 一样的找法、一样的顺序）。导入不了的文件变成的那一项，就在这里照 unittest 跑掉
    （它一跑就报导入时的错），事件写进 out_file 旁边的 .jsonl，汇总时和别的片一样算。"""
    use_paths(tests)
    loader = unittest.TestLoader()
    entries, failed = [], []
    for pattern in patterns:
        for test in flatten(loader.discover(start_dir=str(tests), pattern=pattern, top_level_dir=str(tests))):
            if is_failed_load(test):
                failed.append(test)
                entries.append(dict(id=test.id(), module=None, cls=None, desc=describe(test),
                                    split_class=False, split_module=False))
                continue
            cls = type(test)
            module = sys.modules.get(cls.__module__)
            entries.append(dict(
                id=test.id(), module=cls.__module__, cls=unittest.util.strclass(cls), desc=describe(test),
                split_class=not (own_fixture(cls, "setUpClass") or own_fixture(cls, "tearDownClass")),
                split_module=not (hasattr(module, "setUpModule") or hasattr(module, "tearDownModule"))))
    out, write = open_writer(Path(out_file).with_suffix(".jsonl"))
    with out:
        run_tests(list(enumerate(failed)), write)
        write(e="done")
    Path(out_file).write_text(json.dumps(entries, ensure_ascii=False), "utf-8")
    return 0


# ---------- 主进程：分片、派活、对账、汇总 ----------

class Shard:
    def __init__(self, name, entries, estimate):
        self.name = name
        self.entries = entries  # 每项是 (在全部里的位置, 列出来的那一条)
        self.estimate = estimate
        self.state = "pending"  # pending / ok / timeout / crash
        self.code = None
        self.seconds = 0.0
        self.events = []
        self.output = ""


def default_jobs():
    return min(6, max(1, (os.cpu_count() or 1) // 3))


def git_dir(folder):
    try:
        done = subprocess.run(["git", "-C", str(folder), "rev-parse", "--absolute-git-dir"], capture_output=True,
                              encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    except OSError:
        return None
    path = done.stdout.strip()
    return Path(path) if done.returncode == 0 and path else None


def read_times(path):
    """上次各项用时 {id: 秒}。文件没有、坏了、格式不对都当没有记录。"""
    if path is None:
        return {}
    try:
        data = json.loads(Path(path).read_text("utf-8"))
        seconds = data["seconds"]
        return {k: float(v) for k, v in seconds.items() if isinstance(k, str) and isinstance(v, (int, float))
                and v >= 0}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def write_times(path, old, new):
    if path is None or not new:
        return
    merged = dict(old)
    merged.update(new)  # 只跑了几个文件时只更新这几个的，别的保留
    path = Path(path)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps({"version": 1, "seconds": merged}, ensure_ascii=False, indent=0) + "\n", "utf-8")
        tmp.replace(path)
    except OSError as exc:
        print(f"没能写用时记录 {path}：{exc}")
        try:
            tmp.unlink()
        except OSError:
            pass


def chop(items, estimate, budget):
    """按顺序切成几段，每段预计不超过 budget（一项本身超过的单独一段）。items 里每个是一串项。"""
    pieces, current, total = [], [], 0.0
    for unit in items:
        cost = sum(estimate(e) for e in unit)
        if current and total + cost > budget:
            pieces.append(current)
            current, total = [], 0.0
        current = current + unit
        total += cost
    if current:
        pieces.append(current)
    return pieces


def plan(entries, times):
    """按文件分片。entries 是 [(位置, 条目)]，导入不了的那几项不在里面。"""
    values = list(times.values())
    guess = sum(values) / len(values) if values else PER_TEST

    def estimate(item):
        return times.get(item[1]["id"], guess) if values else PER_TEST

    shards = []
    for module, group in itertools.groupby(entries, key=lambda item: item[1]["module"]):
        group = list(group)
        total = sum(estimate(e) for e in group)
        if total <= BUDGET or not group[0][1]["split_module"]:
            pieces = [group]
        else:
            units = []
            for _, members in itertools.groupby(group, key=lambda item: item[1]["cls"]):
                members = list(members)
                if members[0][1]["split_class"] and sum(estimate(e) for e in members) > BUDGET:
                    units += [[m] for m in members]  # 类本身太长、又没有类一级的准备：按项切
                else:
                    units.append(members)
            pieces = chop(units, estimate, BUDGET)
        for k, piece in enumerate(pieces, 1):
            name = module if len(pieces) == 1 else f"{module} 第 {k}/{len(pieces)} 片"
            shards.append(Shard(name, piece, sum(estimate(e) for e in piece)))
    return shards


def kill_tree(proc):
    """停掉这个子进程和它起的所有进程。"""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # 起子进程时 start_new_session=True：进程组号就是它的进程号
        except OSError:
            pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        pass


def spawn(args, cwd, out_path):
    out = open(out_path, "wb")
    extra = {} if os.name == "nt" else {"start_new_session": True}
    try:
        proc = subprocess.Popen(args, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1"), **extra)
    except BaseException:
        out.close()
        raise
    return proc, out


def read_events(path):
    events = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    events.append(json.loads(line))
                except ValueError:
                    pass  # 进程被停掉时可能只写了半行
    except OSError:
        pass
    return events


def read_text(path):
    try:
        return Path(path).read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return ""


def run_shards(shards, tests, jobs, timeout, work, say, pool):
    """pool 是 tests/slots.py 的名额池：每片拿到一个名额才起，跑完放回；超时从拿到名额、起了子进程开始算。"""
    queue = sorted(shards, key=lambda s: -s.estimate)  # 预计最长的先跑
    running = []
    finished = 0
    next_try = 0.0  # 上次没拿到名额：到这个时候再试（隔 0.5–1 秒，不跟着下面每 0.05 秒的轮询一起试）
    noted = None  # 上次打「等一会儿」的时候：一分钟最多打一次
    try:
        while queue or running:
            while queue and len(running) < jobs:
                if time.monotonic() < next_try:
                    break
                slot = pool.try_acquire()
                if slot is None:
                    next_try = time.monotonic() + 0.5 + random.random() * 0.5
                    if pool.full_by_others and (noted is None or time.monotonic() - noted >= 60):
                        say(pool.note())
                        noted = time.monotonic()
                    break
                shard = queue.pop(0)
                k = shards.index(shard)
                job = work / f"job-{k}.json"
                shard.result_path = work / f"result-{k}.jsonl"
                job.write_text(json.dumps(dict(ids=[e[1]["id"] for e in shard.entries],
                                               result=str(shard.result_path)), ensure_ascii=False), "utf-8")
                shard.out_path = work / f"out-{k}.txt"
                args = [sys.executable, str(Path(__file__).resolve()), "--dir", str(tests), "--worker", str(job)]
                try:
                    proc, out = spawn(args, tests.parent, shard.out_path)
                except BaseException:
                    pool.release(slot)
                    raise
                running.append((shard, proc, out, time.monotonic(), slot))
            pool.set_waiting(bool(queue) and len(running) < jobs)
            time.sleep(0.05)
            for item in list(running):
                shard, proc, out, started, slot = item
                code = proc.poll()
                if code is None:
                    if time.monotonic() - started <= timeout:
                        continue
                    kill_tree(proc)
                    shard.state, shard.code = "timeout", proc.returncode
                else:
                    shard.code = code
                    shard.state = "pending"  # 下面看结果文件再定
                out.close()
                running.remove(item)
                pool.release(slot)
                shard.seconds = time.monotonic() - started
                shard.events = read_events(shard.result_path)
                shard.output = read_text(shard.out_path)
                done = any(e.get("e") == "done" for e in shard.events)
                if shard.state != "timeout":
                    shard.state = "ok" if code == 0 and done else "crash"
                finished += 1
                say(f"[{finished}/{len(shards)}] {shard.name}（{len(shard.entries)} 项）{shard.seconds:.1f} 秒"
                    + {"ok": "", "timeout": f"，超过 {timeout:g} 秒，已停掉",
                       "crash": f"，进程退出码 {shard.code}，没跑完"}[shard.state])
    finally:
        for shard, proc, out, _, _ in running:  # 被打断（Ctrl+C 等）时：还在跑的整棵停掉
            kill_tree(proc)
            out.close()
        pool.release_all()  # 拿着的名额、等名额的记号都删掉


class Tally:
    def __init__(self):
        self.ran = 0
        self.problems = []  # (排序用的位置, "ERROR"/"FAIL", 名字, 内容)
        self.counts = dict(fail=0, error=0, skip=0, xfail=0, xpass=0)
        self.unexpected = []  # (位置, 名字)
        self.times = {}
        self.slowest = []  # (秒, id)

    def outcome(self, order, event):
        kind = event.get("kind")
        if kind not in self.counts:
            return
        self.counts[kind] += 1
        if kind in ("fail", "error"):
            self.problems.append((order, "FAIL" if kind == "fail" else "ERROR", event.get("desc") or "?",
                                  event.get("text") or ""))
        elif kind == "xpass":
            self.unexpected.append((order, event.get("desc") or "?"))

    def error(self, order, desc, text):
        self.counts["error"] += 1
        self.problems.append((order, "ERROR", desc, text + "\n"))


def reconcile(shard, tally, timeout):
    """对账：这一片应跑的每一项都要有个交代。开始了没结束的、没开始又不是被 setUpClass/setUpModule 挡掉的，
    都在这里记成出错（超时、崩掉的原因也只在这里写），一项不漏。"""
    entries = shard.entries
    first = entries[0][0] if entries else 0
    started, stopped, blocked = {}, set(), set()
    done = any(e.get("e") == "done" for e in shard.events)
    for event in shard.events:
        kind, i = event.get("e"), event.get("i")
        valid = isinstance(i, int) and 0 <= i < len(entries)
        order = entries[i][0] if valid else first
        if kind == "start":
            tally.ran += 1
            if valid:
                started[i] = event
        elif kind == "stop":
            if valid:
                stopped.add(i)
                seconds = float(event.get("seconds") or 0)
                tally.times[entries[i][1]["id"]] = seconds
                tally.slowest.append((seconds, entries[i][1]["id"]))
        elif kind == "outcome":
            tally.outcome(order, event)
        elif kind == "blocked" and valid:
            blocked.add(i)
    if shard.state == "timeout":
        cut, missed = f"超过 {timeout:g} 秒没跑完，已停掉", f"没有跑到：这一片超过 {timeout:g} 秒，已停掉"
    elif shard.state == "crash" and shard.code == 0:  # 以 0 退出却没写 done：比如 tearDownModule 里 os._exit(0)
        cut = "进程退出了（退出码 0），但没有报「跑完了」"
        missed = f"没有跑到：这一片的{cut}"
    elif shard.state == "crash":
        cut, missed = f"进程退出码 {shard.code}，没跑完", f"没有跑到：这一片的进程退出码 {shard.code}，没跑完"
    else:
        cut, missed = "开始了，但没有报结束", "没有跑到"
    noted = 0
    for i, (order, entry) in enumerate(entries):
        if i in started and i not in stopped:
            tally.error(order, entry["desc"], f"{entry['id']}：{cut}（{shard.name}）")
            noted += 1
        elif i not in started and not (shard.state == "ok" and i in blocked):
            tally.ran += 1  # unittest 会跑它：算进 Ran，记成出错
            tally.error(order, entry["desc"], f"{entry['id']}：{missed}（{shard.name}）")
            noted += 1
    # 进程自己没正常结束（超时、崩掉、没写 done、退出码不是 0），上面又没有哪一项把原因记下来
    # （每项都报了结果，进程在最后一项之后的 tearDownClass/tearDownModule 里退出、崩掉或卡死）：记一条这一片的出错
    if shard.state != "ok" and not noted:
        tally.error(first, f"{shard.name}（这一片的进程）", f"每项都报了结果，但{cut}")


def report(say, tally, shards, jobs, wall):
    bad = [s for s in shards if s.state != "ok" or any(
        e.get("e") == "outcome" and e.get("kind") in ("fail", "error", "xpass") for e in s.events)]
    for shard in bad:
        text = shard.output.rstrip()
        if text:
            say(f"===== {shard.name} 这一片自己打的输出 =====")
            say("\n".join("| " + line for line in text.splitlines()))
    real = [s for s in shards if s.name != "(导入出错)"]
    say(f"同时跑 {jobs} 个子进程，分了 {len(real)} 片。")
    say("最慢的 25 项（秒）：")
    for seconds, tid in sorted(tally.slowest, reverse=True)[:25]:
        say(f"  {seconds:8.2f}  {tid}")
    say("最慢的 10 片（秒）：")
    for shard in sorted(real, key=lambda s: -s.seconds)[:10]:
        say(f"  {shard.seconds:8.2f}  {shard.name}（{len(shard.entries)} 项）")
    problems = sorted(tally.problems, key=lambda p: p[0])
    lines = []
    for flavour in ("ERROR", "FAIL"):  # 和 unittest 一样：先出错的，再不对的
        for _, kind, desc, text in problems:
            if kind == flavour:
                lines += [SEP1, f"{flavour}: {desc}", SEP2, text]
    if tally.unexpected:
        lines.append(SEP1)
        lines += [f"UNEXPECTED SUCCESS: {desc}" for _, desc in sorted(tally.unexpected, key=lambda u: u[0])]
    if lines:
        say("")
        say("\n".join(lines))
    c = tally.counts
    failed = bool(c["fail"] or c["error"] or c["xpass"])
    infos = []
    if failed:
        infos += [f"failures={c['fail']}"] if c["fail"] else []
        infos += [f"errors={c['error']}"] if c["error"] else []
    infos += [f"skipped={c['skip']}"] if c["skip"] else []
    infos += [f"expected failures={c['xfail']}"] if c["xfail"] else []
    infos += [f"unexpected successes={c['xpass']}"] if c["xpass"] else []
    say(SEP2)
    say(f"Ran {tally.ran} test{'' if tally.ran == 1 else 's'} in {wall:.3f}s")
    say("")
    say(("FAILED" if failed else "OK") + (f" ({', '.join(infos)})" if infos else ""))
    return 1 if failed else 0


def file_patterns(tests, names):
    """命令行给的文件名变成 discover 的 pattern；找不到的列出来。"""
    patterns, missing = [], []
    for name in names:
        name = Path(name).name
        if not name.endswith(".py"):
            name += ".py"
        if not (tests / name).is_file():
            missing.append(name)
        elif name not in patterns:
            patterns.append(name)
    return patterns, missing


def run_all(args, say):
    tests = Path(args.dir).resolve() if args.dir else HERE
    jobs = args.jobs
    if jobs is None:
        env = os.environ.get("INK_UNIT_JOBS", "").strip()
        try:
            jobs = int(env) if env else default_jobs()
        except ValueError:
            say(f"INK_UNIT_JOBS 不是整数：{env!r}")
            return 2
    if jobs < 1:
        say("同时跑的个数至少是 1。")
        return 2
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import slots  # 这里才导入：干活模式的子进程换了导入路径，不该先占着 slots 这个名字
    try:
        size = slots.pool_size()
    except ValueError as exc:
        say(str(exc))
        return 2
    pool = slots.Pool(slots.pool_dir("unit"), size, args.timeout)
    if args.files:
        patterns, missing = file_patterns(tests, args.files)
        if missing:
            say(f"{tests} 里没有这些测试文件：{', '.join(missing)}")
            return 2
    else:
        patterns = ["test*.py"]
    if args.times:
        times_path = Path(args.times)
    else:
        gd = git_dir(tests)
        times_path = gd / TIMES_NAME if gd else None
    work = Path(tempfile.mkdtemp(prefix="run_unit-"))
    t0 = time.monotonic()
    try:
        listing = work / "list.json"
        proc, out = spawn([sys.executable, str(Path(__file__).resolve()), "--dir", str(tests), "--list", str(listing),
                           *patterns], tests.parent, work / "list-out.txt")
        try:
            proc.wait(timeout=max(args.timeout, 120))  # 列的这一步只是导入，机器忙时也给够时间
        except subprocess.TimeoutExpired:
            kill_tree(proc)
        except BaseException:  # Ctrl+C 等：连它起的进程一起停掉再抛出去
            kill_tree(proc)
            raise
        finally:
            out.close()
        if proc.returncode != 0 or not listing.is_file():
            say(read_text(work / "list-out.txt"))
            say(f"没能列出要跑的测试（进程退出码 {proc.returncode}）。")
            return 1
        entries = list(enumerate(json.loads(listing.read_text("utf-8"))))
        old = read_times(times_path)
        failed_loads = [e for e in entries if e[1]["module"] is None]
        shards = plan([e for e in entries if e[1]["module"] is not None], old)
        pre = None
        if failed_loads:  # 导入不了的文件：列的时候已经照 unittest 跑过了，当成已经跑完的一片
            pre = Shard("(导入出错)", failed_loads, 0.0)
            pre.events = read_events(listing.with_suffix(".jsonl"))
            pre.state = "ok" if any(e.get("e") == "done" for e in pre.events) else "crash"
        assigned = sorted(order for shard in ([pre] if pre else []) + shards for order, _ in shard.entries)
        if assigned != list(range(len(entries))):  # 分片时漏了、重了：不往下跑，免得汇总看着都对
            say(f"分片出错：列出 {len(entries)} 项，分到各片的是 {len(assigned)} 项。")
            return 1
        say(f"共 {len(entries)} 项，分 {len(shards)} 片，同时跑 {jobs} 个（整台电脑共用的名额池在 {pool.folder}，共 {size} 个）。")
        run_shards(shards, tests, jobs, args.timeout, work, say, pool)
        tally = Tally()
        everything = ([pre] if pre else []) + shards
        for shard in everything:
            reconcile(shard, tally, args.timeout)
        code = report(say, tally, everything, jobs, time.monotonic() - t0)
        write_times(times_path, old, tally.times)
        return code
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="单元测试分几路同时跑（用法见文件开头）。")
    parser.add_argument("files", nargs="*", help="只跑这几个测试文件（test_x.py 或 test_x）")
    parser.add_argument("--jobs", type=int, help="同时跑几个子进程")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="每片最多跑多少秒（缺省 600）")
    parser.add_argument("--times", help="上次各项用时的记录文件")
    parser.add_argument("--dir", help=argparse.SUPPRESS)  # 只给 run_unit 自己的测试用：换一个测试文件夹
    parser.add_argument("--worker", help=argparse.SUPPRESS)  # 干活模式：跑一片
    parser.add_argument("--list", help=argparse.SUPPRESS)  # 列出应跑的
    args = parser.parse_args(argv)
    tests = Path(args.dir).resolve() if args.dir else HERE
    if args.worker:
        return worker(tests, args.worker)
    if args.list:
        return lister(tests, args.list, args.files)
    return run_all(args, lambda text: print(text, flush=True))


if __name__ == "__main__":
    sys.exit(main())
