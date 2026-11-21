"""重启这个文件夹里的草稿纸服务：先把要停的进程列出来，带 --yes 才真的停掉再启动。

用法（在 inkthink 文件夹里）：
    .venv\\Scripts\\python.exe tools\\restart.py          只列出会停哪几个进程，什么都不动
    .venv\\Scripts\\python.exe tools\\restart.py --yes    停掉它们，用 launch.py 重新启动，确认服务回来了

只认「这个文件夹的 server.py，而且 --log 指着这个文件夹的 data\\server.log」的进程：别的文件夹里的副本、
测试起的临时服务、实验用的沙盒服务，哪怕用的是同一个 Python，都不碰。
（2026-11-21：以前是手工按「命令行里有 server.py 和 --log」挑进程，多停过别的服务，所以做成脚本。）
重启时平板会断开几秒，自己连回来；平板上要用到新的页面脚本时，还得在平板上重新加载页面。
"""
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # inkthink/
sys.path.insert(0, str(ROOT))

PS_LIST = ("Get-CimInstance Win32_Process -Filter \"Name='python.exe' OR Name='pythonw.exe'\" | "
           "Select-Object ProcessId, CommandLine, @{n='Started';e={$_.CreationDate.ToString('MM-dd HH:mm:ss')}} | ConvertTo-Json -Compress")


def norm(s):
    """比较路径用：去引号、斜杠统一、不分大小写。"""
    return str(s).replace('"', "").replace("/", "\\").lower()


def is_ours(cmdline, root=ROOT):
    """这条命令行是不是这个文件夹的正式服务：跑的是 root\\server.py，--log 后面紧跟 root\\data\\server.log。"""
    try:
        args = [norm(a) for a in shlex.split(str(cmdline), posix=False)]  # 带空格的路径在引号里，算一个参数
    except ValueError:
        return False
    server, log = norm(Path(root) / "server.py"), norm(Path(root) / "data" / "server.log")
    return server in args and any(a == "--log" and b == log for a, b in zip(args, args[1:]))


def list_python():
    """这台电脑上所有 python 进程：[{pid, cmd, started}]。只支持 Windows；别的系统返回空表。"""
    if sys.platform != "win32":
        return []
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_LIST], capture_output=True, timeout=60)
    text = r.stdout.decode("utf-8", "replace").strip()
    if not text:
        return []
    data = json.loads(text)
    rows = data if isinstance(data, list) else [data]
    return [{"pid": int(x["ProcessId"]), "cmd": x.get("CommandLine") or "", "started": x.get("Started") or ""} for x in rows]


def ours(procs, root=ROOT):
    return [p for p in procs if is_ours(p["cmd"], root)]


def stop(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)


def main(argv=None, list_procs=list_python, stop_proc=stop, start=None, alive=None, out=print):
    argv = sys.argv[1:] if argv is None else argv
    if sys.platform != "win32" and list_procs is list_python:
        out("这个脚本现在只支持 Windows。")
        return 2
    import launch  # noqa: PLC0415 - 和 /ink 用同一个启动办法、同一个端口
    alive = alive or (lambda: launch.alive(launch.port([])))
    start = start or (lambda: subprocess.run([sys.executable, str(ROOT / "launch.py")], cwd=ROOT).returncode)
    mine = ours(list_procs())
    out(f"这个文件夹的服务进程有 {len(mine)} 个（虚拟环境的 Python 会带一个启动它的壳，平时是 2 个）：")
    for p in mine:
        out(f"  进程 {p['pid']}，{p['started']} 起的")
    if "--yes" not in argv:
        out("只是列出来，什么都没动。确认要重启就加上 --yes（平板会断开几秒）。")
        return 0
    for p in mine:
        stop_proc(p["pid"])
    for _ in range(40):  # 等端口真的放开
        if not alive():
            break
        time.sleep(0.25)
    else:
        out("停了这几个进程，服务却还在应答：可能还有别的进程占着这个端口，没有再启动。")
        return 1
    code = start()
    if code != 0 or not alive():
        out(f"服务没能启动，看 {ROOT / 'data' / 'server.log'}")
        return 1
    out("服务重新起来了。平板上要用新的页面脚本，记得在平板上重新加载页面。")
    return 0


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.exit(main())
