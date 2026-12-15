"""整台电脑上同时在跑的测试共用一份「同时跑几个」的名额（tests/run_unit.py 用；tests/run_browser.mjs 里有一份做法一样的 Node 版）。

两个开发目录同时各跑一份整套时，各自按核数起满子进程，机器挤爆、计时类的测试成片不过；共用名额以后两份各分一些、都慢一些。

- 名额是一个文件夹里的几个文件 slot-0、slot-1……：要一个就「独占新建」一个空着的号（os.open 带 O_CREAT|O_EXCL），
  里面写一行 JSON（进程号 pid、什么时候拿的 at、这一池每项的超时 timeout、随机的 token）；用完只删内容是自己的那个。
- 文件夹：系统临时目录下 inkthink-test-slots/<池子>（unit、browser 两个池子）；环境变量 INK_TEST_SLOTS_DIR 指着别处时用
  <那里>/<池子>（给测试用，免得和真在跑的整套抢名额）。
- 每个池子多少个：环境变量 INK_TEST_SLOTS（整数），没给时 min(6, max(1, 逻辑核数 // 3))。同时跑的几份要设成一样：
  各自只看自己那么多个号，设得小的那份只看前几个号，空出来的总被设得大的那份先拿走，要等它差不多跑完（没改，写明）。
- 留下来没删的号（跑的进程被强行结束了）：号里的进程已经不在了，或者号比「它写的每项超时 + 120 秒」还旧，就当没人用、可以拿走。
  拿走时先把它改名成只有自己知道的名字，再看改过去的还是不是刚才看到的那份，是才删（两个进程同时来拿也只有一个拿到）。
  刚建、还没写进内容的号（读出来不是 JSON）：10 秒以内当有人用，再旧就当没人用。
- 放回：Windows 上别的进程正好在读这个号时删不掉（Python 打开文件不许别人删），隔一会儿再试；一直删不掉就记下，
  下一次拿名额、整个放回时再删（不然号里写着自己还活着的进程号，别人拿不走，自己也拿不回来）。
- 轮流：等名额的进程另放一个 wait-<进程号> 文件（每次重试刷新）。有别人在等时，手里已经有「池子大小 ÷ 在用和在等的进程数」
  （向上取整）个的进程不再拿新的，空出来的让给等的，两份同时跑时各分一半。
只用标准库，Python 3.10 起、Windows/Linux/macOS 都能跑。名字不以 test 开头：discover 不会把它当测试收进去。
"""
import json
import os
import secrets
import tempfile
import time
from pathlib import Path

ENV_DIR = "INK_TEST_SLOTS_DIR"
ENV_SIZE = "INK_TEST_SLOTS"
GRACE = 120.0  # 号比「每项超时 + 这么多秒」还旧：当没人用
HALF_WRITTEN = 10.0  # 读出来不是 JSON 的号（刚建还没写进去）：这么多秒以内当有人用
WAITER_FRESH = 5.0  # 等名额的进程每次重试刷新 wait 文件；这么多秒没刷新的当它不等了
DROP_TRIES, DROP_GAP = 50, 0.01  # 放回时删不掉（别人正在读）：隔这么多秒再试，最多这么多次


def default_size():
    return min(6, max(1, (os.cpu_count() or 1) // 3))


def pool_dir(kind, env=None):
    env = os.environ if env is None else env
    base = env.get(ENV_DIR, "").strip()
    return (Path(base) if base else Path(tempfile.gettempdir()) / "inkthink-test-slots") / kind


def pool_size(env=None):
    """INK_TEST_SLOTS 给的个数，没给时按核数。给的不是正整数时抛 ValueError。"""
    env = os.environ if env is None else env
    raw = env.get(ENV_SIZE, "").strip()
    if not raw:
        return default_size()
    try:
        size = int(raw)
    except ValueError:
        size = 0
    if size < 1:
        raise ValueError(f"环境变量 {ENV_SIZE} 要是正整数，给的是：{raw!r}")
    return size


def pid_alive(pid):
    """这个进程号的进程还在不在。Windows 上不能用 os.kill(pid, 0)：那会把它结束掉。"""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = k32.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED：进程在，只是查不了
        try:
            code = ctypes.c_uint32()
            return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def read(path):
    try:
        return Path(path).read_text("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def holder(text):
    """号里写的 {pid, at, timeout…}；不是那个样子的交回 None。"""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    pid, at = data.get("pid"), data.get("at")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0 or not isinstance(at, (int, float)):
        return None
    return data


def age(path):
    try:
        return time.time() - Path(path).stat().st_mtime
    except OSError:
        return 0.0


class Pool:
    """一个池子。timeout 是这一池每项的超时（秒）：写进自己拿的号，别人判断它旧不旧时用。"""

    def __init__(self, folder, size, timeout):
        self.folder = Path(folder)
        self.size = size
        self.timeout = float(timeout)
        self.mine = {}  # 路径 → 写进去的内容
        self.leftover = {}  # 放回了、当时没删掉的号：路径 → 内容
        self.waiting = None  # 上次刷新 wait 文件的时间；不在等时是 None
        self.full_by_others = False  # 上一次没拿到时：池子全满，里面有别人的号

    def slot(self, k):
        return self.folder / f"slot-{k}"

    @property
    def wait_file(self):
        return self.folder / f"wait-{os.getpid()}"

    def stale(self, path, text):
        data = holder(text)
        if data is None:
            return age(path) > HALF_WRITTEN
        limit = data.get("timeout")
        limit = float(limit) if isinstance(limit, (int, float)) and not isinstance(limit, bool) else self.timeout
        return not pid_alive(data["pid"]) or time.time() - float(data["at"]) > limit + GRACE

    def create(self, path):
        text = json.dumps(dict(pid=os.getpid(), at=time.time(), timeout=self.timeout,
                               token=secrets.token_hex(8))) + "\n"
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0))
        except OSError:  # 已经有了（Windows 上正被删的文件也会报 PermissionError）
            return False
        try:
            os.write(fd, text.encode("utf-8"))
        finally:
            os.close(fd)
        self.mine[path] = text
        return True

    def clear(self, path, text):
        """拿走一个没人用的号：改名到只有自己知道的名字，确认还是刚才看到的那份才删；不是就放回去。"""
        aside = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(4)}.old")
        try:
            os.rename(path, aside)
        except OSError:
            return False
        if read(aside) == text:
            try:
                os.unlink(aside)
            except OSError:
                pass
            return True
        try:  # 拿到的是别人刚建的新号：放回去（那里又有了就算了，它的主人用完时认出不是自己的、不会删错）
            os.link(aside, path)
        except OSError:
            pass
        try:
            os.unlink(aside)
        except OSError:
            pass
        return False

    def other_waiters(self):
        found = set()
        try:
            names = os.listdir(self.folder)
        except OSError:
            return found
        for name in names:
            if not name.startswith("wait-") or not name[5:].isdigit():
                continue
            pid = int(name[5:])
            if pid != os.getpid() and age(self.folder / name) <= WAITER_FRESH and pid_alive(pid):
                found.add(pid)
        return found

    def try_acquire(self):
        """拿一个名额，交回号的路径；拿不到交回 None（不等）。"""
        self.folder.mkdir(parents=True, exist_ok=True)
        for path, text in list(self.leftover.items()):
            self.drop(path, text, 1)
        free, stale, others = [], [], set()
        for k in range(self.size):
            path = self.slot(k)
            text = read(path)
            if text is None:
                free.append(path)
            elif path in self.mine or path in self.leftover:
                continue
            elif self.stale(path, text):
                stale.append((path, text))
            else:
                data = holder(text)
                if data and data["pid"] != os.getpid():
                    others.add(data["pid"])
        waiters = self.other_waiters()
        self.full_by_others = not free and not stale and bool(others)
        if waiters:  # 有别人在等：手里已经够一份的，不再拿
            share = -(-self.size // (1 + len(others | waiters)))
            if len(self.mine) >= share:
                return None
        for path in free:
            if self.create(path):
                return path
        for path, text in stale:
            if self.clear(path, text) and self.create(path):
                return path
        return None

    def release(self, path):
        text = self.mine.pop(path, None)
        if text is not None:
            self.drop(path, text, DROP_TRIES)

    def drop(self, path, text, tries):
        """删掉自己放回的号（只删内容还是自己的那个）；删不掉隔一会儿再试，试完还不行就记进 leftover。"""
        for k in range(tries):
            if read(path) != text:
                break
            try:
                os.unlink(path)
                break
            except FileNotFoundError:
                break
            except OSError:  # Windows 上别的进程正开着它
                if k + 1 < tries:
                    time.sleep(DROP_GAP)
        else:
            self.leftover[path] = text
            return
        self.leftover.pop(path, None)

    def set_waiting(self, waiting):
        """在等名额时每次重试叫一次 set_waiting(True)（一秒最多刷新一次 wait 文件），不等了叫 set_waiting(False)。"""
        now = time.monotonic()
        if waiting:
            if self.waiting is None or now - self.waiting >= 1.0:
                try:
                    self.folder.mkdir(parents=True, exist_ok=True)
                    self.wait_file.write_text(json.dumps(dict(pid=os.getpid(), at=time.time())) + "\n", "utf-8")
                except OSError:
                    pass
                self.waiting = now
        elif self.waiting is not None:
            self.waiting = None
            try:
                self.wait_file.unlink()
            except OSError:
                pass

    def release_all(self):
        for path in list(self.mine):
            self.release(path)
        for path, text in list(self.leftover.items()):
            self.drop(path, text, DROP_TRIES)
        self.set_waiting(False)

    def note(self):
        return f"电脑上别的测试占着名额（{self.size} 个都在用），等一会儿"
