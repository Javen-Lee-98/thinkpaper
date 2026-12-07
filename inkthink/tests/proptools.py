"""固定种子的 unittest 小工具。INK_PROP_CASES 增加次数，INK_PROP_SEED 单独重放一个输入。"""
from functools import wraps
import os
import random


def integers(*bounds):
    """生成一小组整数参数。用这些参数还原整张纸，报错时不用打印几百个采样点。"""
    def draw(rng):
        return tuple(rng.randint(lo, hi) for lo, hi in bounds)
    return draw


def towards(*minimum):
    """保持生成器的下界，尝试逐个参数降到最小，再折半逼近。"""
    def candidates(case):
        for i, (value, low) in enumerate(zip(case, minimum, strict=True)):
            if value > low:
                for smaller in dict.fromkeys((low, (low + value) // 2, value - 1)):
                    yield case[:i] + (smaller,) + case[i + 1:]
    return candidates


def property_test(seed, draw, *, shrink=None):
    """每轮只由该轮的 seed 决定。断言失败时重放同一规矩，保留能重现同一处断言的缩小输入。"""
    def decorate(check):
        @wraps(check)
        def run(test):
            count = int(os.environ.get("INK_PROP_CASES", "200"))
            if count < 1:
                raise ValueError("INK_PROP_CASES must be positive")
            replay = os.environ.get("INK_PROP_SEED")
            seeds = (int(replay),) if replay is not None else range(seed, seed + count)
            for case_seed in seeds:
                case = draw(random.Random(case_seed))
                try:
                    check(test, *case)
                except Exception as original:
                    small, last = case, original

                    def site(exc):
                        tb = exc.__traceback__
                        while tb and tb.tb_frame.f_code is not check.__code__:
                            tb = tb.tb_next
                        return type(exc), tb.tb_lineno if tb else None

                    if shrink and isinstance(original, AssertionError):
                        for _ in range(100):
                            for candidate in shrink(small):
                                try:
                                    check(test, *candidate)
                                except Exception as exc:
                                    if site(exc) == site(original):
                                        small, last = candidate, exc
                                        break
                            else:
                                break
                    raise AssertionError(
                        f"{check.__name__} seed={case_seed} input={case!r} reduced={small!r}\n{last}"
                    ) from original
        return run
    return decorate


def stroke(sid, xys, *, t=1000, red=False, width=1, pressure=.5):
    return dict(id=sid, t0=t, w=width, c="r" if red else "",
                pts=[[x, y, pressure, k * 5] for k, (x, y) in enumerate(xys)])


def word(prefix, x, y, count, height, *, t=1000, red=False):
    """紧接着写的一行字，每个字一笔折线，坐标是合成的。"""
    result = []
    for i in range(count):
        left = x + i * height * .62
        path = [(left, y), (left, y + height * .6),
                (left + height * .35, y + height * .5), (left + height * .38, y + height)]
        result.append(stroke(f"{prefix}{i}", path, t=t + i * 50, red=red))
    return result
