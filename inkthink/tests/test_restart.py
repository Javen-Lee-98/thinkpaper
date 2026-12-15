"""tools/restart.py：重启服务时只认这个文件夹的正式服务进程；不带 --yes 什么都不动。
不真的列进程、停进程、起服务：这几样都换成假的。"""
import sys
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

INK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(INK / "tools"))

import restart  # noqa: E402
import launch

ROOT = Path(r"D:\work\paper\inkthink")
PY = r"D:\work\paper\inkthink\.venv\Scripts\python.exe"
OURS = rf"{PY} D:\work\paper\inkthink\server.py --log D:\work\paper\inkthink\data\server.log"


class TestWhichProcess(unittest.TestCase):
    def test_the_formal_service(self):
        self.assertTrue(restart.is_ours(OURS, ROOT))
        self.assertTrue(restart.is_ours(OURS + " --port 8766", ROOT))
        self.assertTrue(restart.is_ours(OURS.upper().replace("--LOG", "--log"), ROOT))       # 路径不分大小写
        self.assertTrue(restart.is_ours(OURS.replace("\\", "/"), ROOT))                      # 斜杠朝哪边都行

    def test_paths_with_spaces(self):
        root = Path(r"D:\my work\inkthink")
        line = rf'"D:\my work\inkthink\.venv\Scripts\python.exe" "D:\my work\inkthink\server.py" --log "D:\my work\inkthink\data\server.log"'
        self.assertTrue(restart.is_ours(line, root))
        self.assertFalse(restart.is_ours(line, ROOT))

    def test_others_are_left_alone(self):
        for line in (
            rf"{PY} D:\work\paper-dev\inkthink\server.py --log D:\work\paper-dev\inkthink\data\server.log",   # 另一个文件夹里的副本
            rf"{PY} D:\work\paper\inkthink\server.py --log D:\tmp\test-1\data\server.log",                    # 同一份代码、别处的数据（沙盒、测试）
            rf"{PY} D:\sandbox\server.py --log D:\work\paper\inkthink\data\server.log.bak",                   # 日志名只是开头一样
            rf"{PY} D:\work\paper\inkthink\server.py --port 9000",                                             # 没带 --log
            rf"{PY} -B D:\work\paper\inkthink\mcp_server.py --ai Codex --cwd D:\x",                            # 小程序，名字里也有 server.py
            rf"{PY} D:\work\paper\inkthink\launch.py",
            "", 'python "没配对的引号',
        ):
            with self.subTest(line=line):
                self.assertFalse(restart.is_ours(line, ROOT))


class TestRun(unittest.TestCase):
    def setUp(self):
        mine = str(INK / "server.py"), str(INK / "data" / "server.log")
        self.procs = [
            {"pid": 11, "cmd": f'python "{mine[0]}" --log "{mine[1]}"', "started": "11-21 06:14:00"},
            {"pid": 12, "cmd": f'python "{mine[0]}" --log "{mine[1]}"', "started": "11-21 06:14:01"},
            {"pid": 13, "cmd": f'python "{mine[0]}" --log "D:\\sandbox\\data\\server.log"', "started": "11-20 13:50:00"},
            {"pid": 14, "cmd": f'python -B "{INK / "mcp_server.py"}" --ai Codex', "started": "11-21 03:42:00"},
        ]
        self.stopped, self.started, self.said, self.up = [], 0, [], True
        self.extra, self.ports = None, []

    def run_it(self, *argv, start_code=0):
        def stop(pid):
            self.stopped.append(pid)
            if set(self.stopped) >= {11, 12}:
                self.up = False

        def start(extra):
            self.started += 1
            self.extra = extra
            self.up = start_code == 0
            return start_code

        def alive(port):
            self.ports.append(port)
            return self.up

        # 没有 --port 时也不读本机配置，不探测实际端口。
        port = launch.port
        with patch.object(launch, "port", side_effect=lambda extra: port(extra) if extra else 8791):
            return restart.main(list(argv), list_procs=lambda: self.procs, stop_proc=stop, start=start,
                                alive=alive, out=self.said.append)

    def test_preserves_first_process_arguments_and_port(self):
        extra = ["--data", r"D:\My Notes\More", "--books", r"D:\My Books", "--port", "8799"]
        cmd = ["python", str(INK / "server.py"), *extra[:2], "--log", str(INK / "data/server.log"), *extra[2:]]
        self.procs[0]["cmd"] = subprocess.list2cmdline(cmd)
        self.assertEqual(self.run_it("--yes"), 0)
        self.assertEqual(self.extra, extra)
        self.assertEqual(self.ports, [8799, 8799])
        self.assertIn("重启后照原来的参数起：" + subprocess.list2cmdline(extra), self.said)

    def test_no_process_starts_with_no_arguments(self):
        self.procs, self.up = [], False
        self.assertEqual(self.run_it("--yes"), 0)
        self.assertEqual(self.extra, [])
        self.assertEqual(self.stopped, [])

    def test_without_yes_nothing_happens(self):
        self.assertEqual(self.run_it(), 0)
        self.assertEqual((self.stopped, self.started), ([], 0))
        text = "\n".join(self.said)
        self.assertIn("有 2 个", text)
        self.assertIn("进程 11", text)
        self.assertNotIn("进程 13", text)
        self.assertIn("--yes", text)

    def test_yes_stops_only_ours_then_starts(self):
        self.assertEqual(self.run_it("--yes"), 0)
        self.assertEqual((self.stopped, self.started), ([11, 12], 1))
        self.assertIn("重新起来了", self.said[-1])

    def test_says_so_when_it_does_not_come_back(self):
        self.assertEqual(self.run_it("--yes", start_code=1), 1)
        self.assertIn("没能启动", self.said[-1])

    def test_does_not_start_when_port_still_answers(self):
        self.procs = self.procs[2:]  # 找不到我们的进程，服务却在应答（别的进程占着）
        # 等端口放开的那 40 次之间不真等（原来每次真睡 0.25 秒，这一项白等 10 秒）：查的照旧，另查它确实问满了 40 次才放弃
        with patch.object(restart.time, "sleep") as nap:
            self.assertEqual(self.run_it("--yes"), 1)
        self.assertEqual(len(self.ports), 40)
        self.assertEqual(nap.call_count, 40)
        self.assertEqual(self.started, 0)
        self.assertIn("没有再启动", self.said[-1])


if __name__ == "__main__":
    unittest.main()
