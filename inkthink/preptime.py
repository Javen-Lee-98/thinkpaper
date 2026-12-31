"""交页准备的分段计时（2026-12-15）：一次交页（单页交、几页一起交、快照）从服务收到请求到交出去，每一段各花了多久。

只加量数，不改行为：计时的东西只写进 data/metrics/prep.jsonl（App.record_prep），交给 AI 的消息、交稿记录、rounds.jsonl、
发给平板的事件都不动。计时代码自己出错一律吞掉、打印一行，不让交页失败，也不改原来报错的样子。

- 每个处理请求的线程各有一个「当前在计时的那一次交页」Prep（线程本地）：start 设上、stop 清掉（一定在 finally 里清，
  一条连接上接着来的请求用的是同一个线程）。
- lap(名字)：把这个线程「上一个 lap（或 start）到现在」记进 steps[名字]（同名的累加）。主线程顺序的几步首尾相接，
  加起来约等于 total_ms。起点按线程记，不放在 Prep 上。
- bind(函数, 名字)：交给线程池的活包一层，在工作线程里也算这一次交页（等渲染锁记得上），整个用时记进 pool[名字]——
  和主线程同时跑的，不和 steps 相加。
- TimedLock：包住 PyMuPDF 那把渲染锁（pages.FITZ_LOCK）。有人拿着时，记下这次交页等了多久、锁被谁拿着。
只用标准库。
"""
import functools
import math
import sys
import threading
import time

_local = threading.local()  # .prep：这个线程当前在计时的那一次交页；.mark：这个线程上一个 lap 的时刻（perf_counter）
_said = set()  # 已经打印过的出错处：锁上记账出错时每处只打印一次，不刷屏
HOLDER_DEPTH = 40  # 往上找「哪个请求拿着锁」最多找这么多层
THIS_PREP, OTHER_PREP, UNKNOWN = "本次交页", "别的交页", "不知道"


def _oops(where, e, once=False):
    """计时自己出错：打印一行，接着干原来的活。once：同一处只打印第一次。"""
    try:
        if once:
            if where in _said:
                return
            _said.add(where)
        print(f"[计时] {where}出错，这次不计：{type(e).__name__}: {e}")
    except Exception:  # noqa: BLE001 - 连打印都出错（控制台关了）也不能让交页失败
        pass


class Prep:
    """一次交页的计时。毫秒都是 float；record() 时保留一位小数。几个数由一把小锁护着（线程池里的线程也往里加）。"""

    def __init__(self, kind):
        self.kind = kind  # send 单页交、send_all 几页一起交、snapshot 快照
        self.t = int(time.time() * 1000)  # 收到请求的时刻（墙上时间，毫秒）
        self._t0 = time.perf_counter()
        self.steps = {}  # 主线程首尾相接的几段：名字 -> 毫秒
        self.pool = {}  # 线程池里和主线程同时跑的几段：名字 -> 毫秒
        self.fitz_wait_ms = 0.0
        self.fitz_waits = 0
        self.fitz_holders = {}  # 等渲染锁时锁被谁拿着：名字 -> {"n": 次数, "ms": 等了多少毫秒}
        self.id = self.sid = self.ai = None
        self.total_ms = None
        self.pages = 1
        self._lock = threading.Lock()

    def add_step(self, name, ms):
        with self._lock:
            self.steps[name] = self.steps.get(name, 0.0) + ms

    def add_pool(self, name, ms):
        with self._lock:
            self.pool[name] = self.pool.get(name, 0.0) + ms

    def add_wait(self, ms, holder):
        with self._lock:
            self.fitz_wait_ms += ms
            self.fitz_waits += 1
            h = self.fitz_holders.setdefault(holder, {"n": 0, "ms": 0.0})
            h["n"] += 1
            h["ms"] += ms

    def record(self):
        """写进 prep.jsonl 的那一行。send_lock_ms 就是 steps 里 send_lock 那一段（等 app.send_lock 的时长）。"""
        r1 = lambda v: round(float(v), 1)  # noqa: E731
        with self._lock:
            return {"id": self.id, "src": "server", "kind": self.kind, "t": self.t, "sid": self.sid, "ai": self.ai,
                    "total_ms": r1(self.total_ms or 0), "send_lock_ms": r1(self.steps.get("send_lock", 0)),
                    "fitz_wait_ms": r1(self.fitz_wait_ms), "fitz_waits": self.fitz_waits,
                    "fitz_holders": {k: {"n": v["n"], "ms": r1(v["ms"])} for k, v in self.fitz_holders.items()},
                    "steps": {k: r1(v) for k, v in self.steps.items()}, "pool": {k: r1(v) for k, v in self.pool.items()},
                    "pages": self.pages}


def current():
    return getattr(_local, "prep", None)


def start(kind):
    """这个线程开始给一次交页计时；交回 Prep（出错时交回 None，不计）。"""
    try:
        p = Prep(kind)
        _local.prep, _local.mark = p, p._t0
        return p
    except Exception as e:  # noqa: BLE001
        _oops("开始计时", e)
        return None


def stop():
    """清掉这个线程的计时（不管有没有）。"""
    try:
        _local.prep = _local.mark = None
    except Exception as e:  # noqa: BLE001
        _oops("结束计时", e)


def _lap(p, name, now):
    mark = getattr(_local, "mark", None)
    _local.mark = now
    if mark is None:
        return 0.0
    ms = (now - mark) * 1000
    p.add_step(name, ms)
    return ms


def lap(name):
    """这个线程有 Prep 时，把上一个 lap（或 start）到现在记进 steps[name]；交回记了多少毫秒。没有 Prep 什么都不做。"""
    try:
        p = current()
        return 0.0 if p is None else _lap(p, name, time.perf_counter())
    except Exception as e:  # noqa: BLE001
        _oops("分段", e, once=True)
        return 0.0


def sent(sub_id, sid, ai, pages=None, lap=None):
    """交出去了：记下投递编号、对话、哪一家、total_ms（收到请求到现在）。给了 lap，先用同一个时刻把最后一段记上
    （主线程各段加起来就正好是 total_ms）。没有 Prep 什么都不做。"""
    try:
        p = current()
        if p is None:
            return
        now = time.perf_counter()
        if lap:
            _lap(p, lap, now)
        p.id, p.sid, p.ai = sub_id, sid, ai
        p.total_ms = (now - p._t0) * 1000
        if pages is not None:
            p.pages = pages
    except Exception as e:  # noqa: BLE001
        _oops("记交出去", e)


def bind(fn, name):
    """交给线程池的活：在工作线程里把调用方的 Prep 设成当前的，整个调用的用时记进 pool[name]，用完（出错也一样）清掉。
    调用方没有 Prep 时原样交回 fn。fn 的异常照旧抛出。"""
    try:
        p = current()
    except Exception as e:  # noqa: BLE001
        _oops("线程池计时", e, once=True)
        p = None
    if p is None:
        return fn

    def run(*args, **kwargs):
        before = getattr(_local, "prep", None)
        _local.prep = p
        t = time.perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            _local.prep = before
            try:
                p.add_pool(name, (time.perf_counter() - t) * 1000)
            except Exception as e:  # noqa: BLE001
                _oops("线程池计时", e, once=True)
    return run


def timed(kind):
    """给 api_send、api_send_all 用的装饰器：进函数开始计时，出来（不管成没成）清掉；交出去了（sent 记了编号）的，
    在回给平板的话发出去之后写一行（h.app.record_prep）。"""
    def deco(fn):
        @functools.wraps(fn)
        def timed_call(h, q):
            p = start(kind)
            try:
                return fn(h, q)
            finally:
                stop()
                if p is not None and p.id:
                    try:
                        h.app.record_prep(p)
                    except Exception as e:  # noqa: BLE001
                        _oops("写计时", e)
        return timed_call
    return deco


TABLET_MAX_MS = 86_400_000  # 平板量的一段最长认一天；再长的是时钟出了错


def tablet_row(req, id_re, t):
    """平板悄悄发来的两段（POST /api/prep-time）：{id, resp_ms?, blue_ms?, blue?: "not_open", queued?, hidden?, kind?}。
    合规的交回要写的那一行 {id, src: "tablet", t: 服务收到的时刻, …}；别的键丢掉；不合规的抛 ValueError（回 400、不写）。
    毫秒要是有限的数、0 到一天（JSON 里的 NaN、Infinity、true 都不算数）。"""
    if not isinstance(req, dict):
        raise ValueError("要一个对象")
    sub = req.get("id")
    if not isinstance(sub, str) or not id_re.fullmatch(sub):
        raise ValueError("id 不是投递编号")
    row = {"id": sub, "src": "tablet", "t": t}
    for k in ("resp_ms", "blue_ms"):
        if k in req:
            v = req[k]
            # 先比大小再看是不是有限数：大到转不成浮点数的整数（10 的 400 次方）直接比大小不出错，math.isfinite 会抛 OverflowError
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= TABLET_MAX_MS or not math.isfinite(v):
                raise ValueError(f"{k} 要是 0 到 {TABLET_MAX_MS} 的毫秒数")
            row[k] = round(float(v), 1)
    if "blue" in req:
        if req["blue"] != "not_open":
            raise ValueError("blue 只认 not_open")
        row["blue"] = "not_open"
    for k in ("queued", "hidden"):
        if k in req:
            if not isinstance(req[k], bool):
                raise ValueError(f"{k} 要是 true 或 false")
            row[k] = req[k]
    if "kind" in req:
        if req["kind"] not in ("send", "send_all"):
            raise ValueError("kind 只认 send、send_all")
        row["kind"] = req["kind"]
    return row


def holder_name():
    """拿锁的是哪个请求：往上找调用栈里第一个名字以 api_ 或 bridge_ 开头的函数（api_thumb、bridge_scan……），
    找不到就用拿锁那一处的函数名。这个文件里的几层不算。"""
    f = sys._getframe(1)
    site = None
    for _ in range(HOLDER_DEPTH):
        if f is None:
            break
        code = f.f_code
        if code.co_filename != _HERE:
            name = code.co_name
            if name.startswith(("api_", "bridge_")):
                return name
            if site is None:
                site = name
        f = f.f_back
    return site or UNKNOWN


_HERE = holder_name.__code__.co_filename


class TimedLock:
    """包一把 threading.RLock，用法和它一样（with、acquire、release）。拿锁、放锁无条件成对；中间的记账全包在 try 里，
    记账出错也照样拿、照样放。
    - 最外层那次拿到锁（深度 0→1）时记下「谁拿着」：(拿锁线程的 Prep, None)，没有 Prep 的记 (None, holder_name())。
    - 一下子拿不到时：先记下此刻是谁拿着，再阻塞等；等到了，这个线程有 Prep 的，把等的时长和那个人记进 Prep：
      是同一次交页（比如自己放进线程池的活）记「本次交页」，别的交页记「别的交页」，不是交页的记请求名。
    _depth、_owner、_holder 只由拿着锁的线程改。"""

    def __init__(self, lock=None):
        self._lock = lock if lock is not None else threading.RLock()
        self._depth = 0
        self._owner = None
        self._holder = None

    def acquire(self, blocking=True, timeout=-1):
        if not blocking and timeout != -1:
            raise ValueError("can't specify a timeout for a non-blocking call")
        if blocking and timeout != -1 and timeout < 0:
            raise ValueError("timeout value must be a non-negative number")  # 和 RLock 一样：没人拿着时也报
        holder = waited = None
        if not self._lock.acquire(False):
            if not blocking:
                return False
            holder, t = self._holder, time.perf_counter()
            if not self._lock.acquire(True, timeout):
                return False
            waited = time.perf_counter() - t
        # 拿到了。从这里到记好深度、谁拿着之前，只改几个数、只调 C 写的函数，不调 Python 函数：调用栈快满时调 Python 函数
        # 会抛「递归太深」，那时锁已经在手里、with 又没进去，就再也放不掉了（独立审查 12-16 查出）
        me = threading.get_ident()
        if self._owner == me:  # 自己拿着又拿一次（可重入）：一下子就拿到了，没等过，不用记谁拿着
            self._depth += 1
            return True
        self._owner, self._depth, self._holder = me, 1, None
        try:
            self._note(holder, waited)
        except Exception:  # noqa: BLE001 - 记账出什么错（连调用栈满了）都不管，锁照样算拿到了；能打印的 _note 自己打印过
            pass
        return True

    def _note(self, holder, waited):
        """最外层拿到锁以后记账：谁拿着；等过的（waited 秒），这个线程有 Prep 时把等的时长和当时谁拿着记进 Prep。"""
        try:
            p = current()
            self._holder = (p, None) if p is not None else (None, holder_name())
        except Exception as e:  # noqa: BLE001
            self._holder = None
            _oops("记谁拿着锁", e, once=True)
            return
        if waited is None or p is None:
            return
        try:
            if holder is None:
                who = UNKNOWN
            elif holder[0] is not None:
                who = THIS_PREP if holder[0] is p else OTHER_PREP
            else:
                who = holder[1]
            p.add_wait(waited * 1000, who)
        except Exception as e:  # noqa: BLE001
            _oops("记等锁", e, once=True)

    def release(self):
        if self._owner != threading.get_ident():
            self._lock.release()  # 不是这个线程拿着的：照 RLock 的样子报错，不动记着的数
            return
        try:
            self._depth -= 1
            if self._depth <= 0:
                self._depth = 0
                self._owner = self._holder = None
        finally:
            self._lock.release()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, exc_type, exc, tb):
        # 和 release 一字不差，只是写在这里、不再调一层 release：调用栈快满时，with 出来那一下调 __exit__ 比进去时调 __enter__
        # 多占一层，再调 release 就抛「递归太深」、锁放不掉（独立审查 12-16 之后带队试出来的）。这里只改几个数、只调 C 写的函数
        if self._owner != threading.get_ident():
            self._lock.release()
            return False
        try:
            self._depth -= 1
            if self._depth <= 0:
                self._depth = 0
                self._owner = self._holder = None
        finally:
            self._lock.release()
        return False

