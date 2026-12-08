"""Python 3.10 的 unittest 没有 TestCase.enterContext（3.11 才加）；最低支持的是 3.10，自动测试也在 3.10 上跑。
用到它的测试文件导入这里：3.10 上照 3.11 的做法补一个，3.11 起什么都不做。"""
import unittest

if not hasattr(unittest.TestCase, "enterContext"):
    def enterContext(self, cm):
        """进入 cm，测试结束时（addCleanup）退出；交回 __enter__ 的结果。和 3.11 的一样。"""
        cls = type(cm)
        try:
            enter, exit_ = cls.__enter__, cls.__exit__
        except AttributeError:
            raise TypeError(f"'{cls.__module__}.{cls.__qualname__}' object does not support the context manager "
                            "protocol") from None
        result = enter(cm)
        self.addCleanup(exit_, cm, None, None, None)
        return result

    unittest.TestCase.enterContext = enterContext
