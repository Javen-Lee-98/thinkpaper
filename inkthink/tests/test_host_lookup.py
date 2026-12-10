"""局域网地址（server.lan_ips()）：按本机名查地址限时，算出的结果记一会儿。

/bridge/hello、/bridge/status 的回话里都要算平板地址（tablet_url → lan_ips），它一慢，连服务的测试就一个个等满超时。
2026-12-08 GitHub 的 Mac 机器上按本机名查地址要等 35 秒（第二次跑的日志里量出 35.0 秒，往 /etc/hosts 写本机名也没用），
连服务的测试一串失败、跑满 30 分钟被掐。12-09 改成：查名字最多等 LAN_LOOKUP_TIMEOUT 秒，等不到只用出口网卡的地址；
算出的结果记 LAN_CACHE_SECONDS 秒。同日晚些又改成：连着没等到，服务日志只记第一次，等到过一次以后再没等到时再记。

这台 Windows 上按本机名查地址本来就快，拿真机测，去掉限时也照样过：所以这里把查名字、「往外连一下」都换成假的
（地址都是文档专用的段 192.0.2.x、198.51.100.x，不是谁的地址），不靠跑测试那台机器的网络。"""
import contextlib
import io
import socket as real_socket
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402

ROUTE_IP = "192.0.2.10"          # 假的出口网卡地址
FAKE_HOST = "fake-test-host"     # 假的本机名：不用真的电脑名


class FakeNet:
    """换掉 server 里的 socket：查名字、开 UDP 套接字各数一次。slow=True 时查名字卡住，直到 release 或 35 秒。"""

    def __init__(self, test, answer=(), slow=False):
        self.answer, self.slow = list(answer), slow
        self.lookups = self.opened = 0
        self.release = threading.Event()
        test.addCleanup(self.release.set)          # 卡住的假线程在测试结束时放开，进程退出不挂住
        net = self

        class Udp:
            def __init__(self, family, kind):
                net.opened += 1

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def connect(self, addr):
                pass

            def getsockname(self):
                return (ROUTE_IP, 54321)

        def getaddrinfo(host, port, family):
            net.lookups += 1
            if net.slow:
                net.release.wait(35)
            return [(family, real_socket.SOCK_STREAM, 0, "", (ip, 0)) for ip in net.answer]

        self.module = types.SimpleNamespace(AF_INET=real_socket.AF_INET, SOCK_DGRAM=real_socket.SOCK_DGRAM,
                                            gethostname=lambda: FAKE_HOST, getaddrinfo=getaddrinfo, socket=Udp)
        patcher = mock.patch.object(server, "socket", self.module)
        patcher.start()
        test.addCleanup(patcher.stop)


class LanIpsTest(unittest.TestCase):
    def setUp(self):
        server.lan_cache_clear()
        self.addCleanup(server.lan_cache_clear)    # 假地址不留给后面的测试

    def call(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ips = server.lan_ips()
        return ips, out.getvalue()

    def test_slow_host_lookup_is_cut_off(self):
        """查名字卡 35 秒：限时内回来，只有出口网卡的地址，日志记一行（不带地址和本机名）。
        去掉限时（直接调 getaddrinfo）会报错：要等 35 秒才回来；日志那一行不写或写进地址、本机名也会报错。"""
        net = FakeNet(self, answer=["198.51.100.7"], slow=True)
        start = time.monotonic()
        ips, log = self.call()
        took = time.monotonic() - start
        self.assertLess(took, server.LAN_LOOKUP_TIMEOUT + 3, f"查名字卡住时 lan_ips() 用了 {took:.1f} 秒")
        self.assertEqual(ips, [ROUTE_IP])
        self.assertEqual(net.lookups, 1)
        self.assertIn("按本机名查地址超过", log)
        for secret in (ROUTE_IP, FAKE_HOST):
            self.assertNotIn(secret, log)

    def test_second_call_uses_the_remembered_answer(self):
        """连着问两次：第二次不再查名字、不再开 UDP 套接字，回的一样。去掉记住结果会报错（查名字、开套接字各变成 2 次）。"""
        net = FakeNet(self, answer=["198.51.100.7"])
        first, _ = self.call()
        second, _ = self.call()
        self.assertEqual(first, [ROUTE_IP, "198.51.100.7"])
        self.assertEqual(second, first)
        self.assertEqual((net.lookups, net.opened), (1, 1))
        second.append("x")                         # 调用的那一边改了回的列表，记着的不跟着变
        self.assertEqual(self.call()[0], first)

    def test_remembered_answer_expires(self):
        """把时钟往后拨：没过 LAN_CACHE_SECONDS 秒还用记着的，过了就重查。
        记住的时间不看时钟（一直用记着的）或记得比约定的短，会报错。"""
        net = FakeNet(self, answer=["198.51.100.7"])
        now = [1000.0]
        with mock.patch.object(server, "_lan_now", lambda: now[0]):
            self.call()
            now[0] += server.LAN_CACHE_SECONDS - 1
            self.call()
            self.assertEqual((net.lookups, net.opened), (1, 1))
            now[0] += 2
            self.call()
            self.assertEqual((net.lookups, net.opened), (2, 2))

    def test_stuck_lookup_does_not_pile_up_threads(self):
        """上一次查名字还卡着、记着的又过期了：这次不再起新的查名字线程，直接只用出口网卡的地址，也不再等；
        这是连着第二次没等到，日志不再记（2026-12-09 起）。
        每次超时都再起一个线程（查名字次数变成 2）、又等满限时、或连着没等到每次都记，会报错。"""
        net = FakeNet(self, slow=True)
        now = [1000.0]
        with mock.patch.object(server, "_lan_now", lambda: now[0]):
            self.call()
            now[0] += server.LAN_CACHE_SECONDS + 1
            start = time.monotonic()
            ips, log = self.call()
            took = time.monotonic() - start
        self.assertEqual(net.lookups, 1)
        self.assertEqual(net.opened, 2)            # 出口网卡的地址照样重查
        self.assertEqual(ips, [ROUTE_IP])
        self.assertLess(took, server.LAN_LOOKUP_TIMEOUT / 2, f"上一次还卡着时又等了 {took:.1f} 秒")
        self.assertEqual(log, "")

    def test_miss_logged_once_until_an_answer_comes(self):
        """日志只记连着没等到的第一次（2026-12-09，暂定）：没等到（记）→ 又没等到（不记）→ 等到了（不记）
        → 再没等到（又记）。每次没等到都记、记过一次就再也不记、或等到了不清掉，会报错。"""
        net = FakeNet(self, answer=["198.51.100.7"], slow=True)
        now = [1000.0]
        logs = []
        with mock.patch.object(server, "_lan_now", lambda: now[0]):
            for step in ("miss", "miss again", "answer", "miss after answer"):
                if step == "answer":
                    net.release.set()                       # 卡着的那次放开，等它的线程结束，下一次查名字马上答
                    server._LAN_CACHE["lookup"].join(5)
                    net.slow = False
                elif step == "miss after answer":
                    net.slow = True
                    net.release.clear()
                now[0] += server.LAN_CACHE_SECONDS + 1     # 记着的过期，每一步都重算
                ips, log = self.call()
                logs.append((step, log.count("按本机名查地址超过")))
                if step == "answer":
                    self.assertEqual(ips, [ROUTE_IP, "198.51.100.7"])
        self.assertEqual(logs, [("miss", 1), ("miss again", 0), ("answer", 0), ("miss after answer", 1)])
        self.assertEqual(net.lookups, 3)                    # 第二次时第一次还卡着，不另起

    def test_quick_answer_is_merged_and_sorted_as_before(self):
        """查名字限时内答了：地址照旧并进来，过滤、排序和原来一样（出口网卡的在最前、.1 结尾的往后，
        127.、169.254.、198.18/15、0. 开头的去掉，重复的只留一个）。过滤或排序改了会报错。"""
        FakeNet(self, answer=["198.51.100.7", "192.0.2.20", "192.0.2.1", ROUTE_IP,
                              "127.0.0.1", "169.254.3.4", "198.18.0.5", "198.19.2.2", "0.0.0.0"])
        ips, log = self.call()
        self.assertEqual(ips, [ROUTE_IP, "192.0.2.20", "198.51.100.7", "192.0.2.1"])
        self.assertEqual(log, "")


class RealMachineSmokeTest(unittest.TestCase):
    """冒烟：不换假的，在跑测试的这台机器上真调一次（不印结果：里面是内网地址）。
    真机上查名字慢也只等限时；回的是一串字符串。实现里调错了函数、写错了参数（只在真的 socket 上才露出来）会报错。"""

    def setUp(self):
        server.lan_cache_clear()
        self.addCleanup(server.lan_cache_clear)

    def test_real_lan_ips(self):
        start = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()):
            ips = server.lan_ips()
        took = time.monotonic() - start
        self.assertLess(took, server.LAN_LOOKUP_TIMEOUT + 2, f"真机上 lan_ips() 用了 {took:.1f} 秒")
        self.assertIsInstance(ips, list)
        self.assertTrue(all(isinstance(ip, str) for ip in ips))


if __name__ == "__main__":
    unittest.main()
