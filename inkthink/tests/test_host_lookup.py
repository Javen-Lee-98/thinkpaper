"""按本机名查局域网地址（server.lan_ips()）要马上答完。

/bridge/hello、/bridge/status 的回话里都要算平板地址（tablet_url → lan_ips），它一慢，连服务的测试就一个个等满超时。
2026-12-08 GitHub 的 Mac 机器上第一次跑，连服务的测试一个个等满超时，两格都跑满 60 分钟被掐。猜的原因（没在 Mac 上核过）
是那里按本机名查地址要等很久：在 WSL 里让这一步等 5 秒，复现出 test_agybridge 那 9 项失败；等 35 秒，复现出
test_answer_full 那样的一串出错。tests.yml 里在 Mac 上先把本机名写进 /etc/hosts，前后各量一次。
这一项把原因先单独报出来，省得只看到后面一串测试等超时。"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402


class HostLookupTest(unittest.TestCase):
    def test_lan_ips_answers_within_two_seconds(self):
        start = time.monotonic()
        server.lan_ips()
        took = time.monotonic() - start
        self.assertLess(took, 2, f"按本机名查局域网地址用了 {took:.1f} 秒：服务每次回 /bridge/hello、/bridge/status 都要等这么久，"
                                 "连服务的测试会一个个等满超时（这台电脑的本机名查不到？试试把它写进 /etc/hosts）")


if __name__ == "__main__":
    unittest.main()
