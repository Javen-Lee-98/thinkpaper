"""换书写窗口时，在本机预认刚离开的一块；交稿时现认的也存下来。只保留认成功的候选。

Windows 手写识别只看那组笔迹本身（每笔的点、轻重、先后），什么时候认结果都一样，所以按笔迹内容存：
同样的笔才命中，补笔、擦笔、挪位置、改轻重都不命中。只在内存里，重启就没了；不写文件，笔迹不出这台电脑。
（2026-11-26 用户定「后台读窗口先只预备，点『AI』时一起读」；量到交稿准备里认字最慢。）"""
from collections import OrderedDict
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import json
import math
import threading

import inksheet
import pages
import recognize


def window(stroke):
    vw = stroke.get("vw")
    if isinstance(vw, dict) and isinstance(vw.get("clip"), list) and len(vw["clip"]) == 4:
        values = (*vw["clip"], vw.get("s"))
        if all(isinstance(v, (int, float)) and math.isfinite(v) for v in values) and values[4] > 0:
            return values


def same_window(a, b):
    # 平板把边界四舍五入到纸面整数。容许一格舍入差，比例只容许浮点运算的尾差。
    return (a is not None and b is not None and math.isclose(a[4], b[4], rel_tol=1e-9)
            and all(abs(x - y) <= 1 for x, y in zip(a[:4], b[:4])))


def stroke_key(strokes):
    # 分行还受笔宽、落笔顺序影响。保留原顺序和完整点列，不取整，也不采样。
    if not all(s.get("id") for s in strokes):
        return None
    ink = [(s["id"], s.get("t0"), s.get("w", 2.1), s["pts"]) for s in strokes]
    return sha256(json.dumps(ink, separators=(",", ":")).encode()).digest()


class PreparedRecognition:
    def __init__(self, capacity=4000):
        self.capacity = capacity
        self.cache = OrderedDict()
        self.condition = threading.Condition()
        self.pending = OrderedDict()
        self.active = None
        self.foregrounds = 0
        self.worker = None

    def saved(self, page_file, before, strokes):
        if not recognize.AVAILABLE:
            return
        try:
            old_ids = {s.get("id") for s in before}
            live = sorted((s for s in strokes if s.get("pts") and not s.get("erasedAt")), key=lambda s: s["t0"])
            found = set()
            # 这次存页新落的每一笔都和它前一笔（按落笔先后）比：换窗口后常常写了两三笔才存一次，
            # 只看最新两笔会漏掉。重存、擦除、套索平移不带新笔，不触发。
            for previous, newest in zip(live, live[1:]):
                if not newest.get("id") or newest["id"] in old_ids:
                    continue
                new, old = window(newest), window(previous)
                if new is not None and old is not None and not same_window(old, new):
                    found.add((old, new))
            if not found:
                return
            with self.condition:
                # 连续挪动大纸时，每页只留一份待处理笔迹，同时记住各次要预认的窗口。
                transitions = self.pending[page_file][1] if page_file in self.pending else set()
                transitions |= found
                self.pending[page_file] = (strokes, transitions)
                if self.worker is None:
                    worker = threading.Thread(target=self._work, name="prep-reco", daemon=True)
                    worker.start()
                    self.worker = worker
        except Exception:
            pass  # 存页已经成功；旧笔数据不全或后台起不来都不影响回话。

    @contextmanager
    def foreground(self, page_file):
        with self.condition:
            self.foregrounds += 1
            self.pending.pop(page_file, None)
            if self.active and self.active[0] == page_file:
                self.active[1].set()
        try:
            yield
        finally:
            with self.condition:
                self.foregrounds -= 1
                self.condition.notify_all()

    def _work(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: not self.foregrounds)
                if not self.pending:
                    self.worker = None
                    return
                page_file, (strokes, transitions) = self.pending.popitem(last=False)
                cancel = threading.Event()
                self.active = (page_file, cancel)
            try:
                self._prepare(strokes, transitions, cancel)
            except Exception:
                pass  # 这一份快照不能分组，下一次换窗口仍能继续。
            finally:
                with self.condition:
                    self.active = None

    def _prepare(self, strokes, transitions, cancel):
        groups, mine = [], {}
        # group_strokes 和 compute_groups 都从这一次分组取数据。大页只分一次，保留擦除前的编号和起笔时间。
        for number, group in enumerate(pages._cluster(strokes), 1):
            if cancel.is_set():
                return
            ss = [s for s in group["strokes"] if not s.get("erasedAt")]
            windows = {window(s) for s in ss}
            if any(any(same_window(v, old) for v in windows) and not any(same_window(v, new) for v in windows)
                   for old, new in transitions):
                gid = f"g{number}"
                groups.append({"id": gid, "t0": group["t0"], "red": group["c"] == "r"})
                mine[gid] = ss
        for gid, ss in inksheet.priority(groups, mine, text_only=True):
            key = stroke_key(ss)
            with self.condition:
                self.condition.wait_for(lambda: cancel.is_set() or not self.foregrounds)
                if cancel.is_set():
                    return
                if key is None or key in self.cache:
                    continue
            try:
                # 每次只让一组进 Windows 的锁；交稿最多等这组，不能等整页。
                result = recognize.recognize_lang([(gid, ss)], inksheet.reading_lines).get(gid)
            except Exception:
                continue
            if result:
                self._store(key, result)

    def _store(self, key, result):
        if key is None:
            return
        with self.condition:
            # 存一份副本：交稿后面的代码拿到的列表可能被改动，不能改到存着的读法。
            self.cache[key] = deepcopy(result)
            self.cache.move_to_end(key)
            while len(self.cache) > self.capacity:
                self.cache.popitem(last=False)

    def _lookup(self, key):
        if key is None:
            return None
        with self.condition:
            value = self.cache.get(key)
        return deepcopy(value) if value is not None else None

    def recognize(self, candidates, joined, stats):
        # Windows 的名额按有可读行的组计。命中的也占原名额，不能让末尾的组挤进来。
        found, missing, rows = {}, [], {}
        with self.condition:
            has_cache = bool(self.cache)
        for gid, ss in candidates:
            value = self._lookup(stroke_key(ss)) if has_cache else None
            if value is None:
                lines = list(inksheet.reading_lines(ss))
                if not lines:
                    continue
                rows[id(ss)] = lines
                missing.append((gid, ss))
            else:
                found[gid] = value
            if len(found) + len(missing) >= recognize.MAX_GROUPS:
                break
        # 合认的串也按整串笔迹存：同一页再交时，没改过的串不用再认。键前加「串」，和单组的键分开。
        chains = []
        for ids, ss in joined:
            key = stroke_key(ss)
            key = b"chain:" + key if key is not None else None
            value = self._lookup(key) if has_cache else None
            if value is None:
                chains.append((ids, ss, key))
            else:
                found[ids] = value
        if stats is not None:
            stats.update(prepared=list(g for g in found if isinstance(g, str)), live=len(missing))
        if missing or chains:
            got = recognize.recognize_lang(missing, lambda ss: rows[id(ss)], joined=[(ids, ss) for ids, ss, _ in chains])
            # 交稿时现认的也存下来（识别只看笔迹本身，什么时候认都一样）：同一页再交一次，没改过的组不用再认。
            for gid, ss in missing:
                if gid in got:
                    self._store(stroke_key(ss), got[gid])
            for ids, _, key in chains:
                if ids in got:
                    self._store(key, got[ids])
            found.update(got)
        return found
