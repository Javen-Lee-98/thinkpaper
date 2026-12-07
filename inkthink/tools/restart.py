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

PS_LIST = ("[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); $ErrorActionPreference = 'Stop'; "
           "Get-CimInstance Win32_Process -Filter \"Name='python.exe' OR Name='pythonw.exe'\" | "
           "Select-Object ProcessId, CommandLine, @{n='Started';e={$_.CreationDate.ToString('MM-dd HH:mm:ss')}} | ConvertTo-Json -Compress")


def norm(s):
    """比较路径用：去引号、斜杠统一、不分大小写。"""
    return str(s).replace('"', "").replace("/", "\\").lower()


def server_args(cmdline, root):
    """按 Windows 的引号规则取参数，保留路径中的空格、大小写和末尾的反斜杠。"""
    if not cmdline:
        return []
    if sys.platform == "win32":
        import ctypes
        count = ctypes.c_int()
        split = ctypes.windll.shell32.CommandLineToArgvW
        split.restype = ctypes.POINTER(ctypes.c_wchar_p)
        ptr = split(cmdline, ctypes.byref(count))
        if not ptr:
            raise ctypes.WinError()
        try:
            args = ptr[:count.value]
        finally:
            ctypes.windll.kernel32.LocalFree(ctypes.cast(ptr, ctypes.c_void_p))
    else:
        try:
            args = [arg.removeprefix('"').removesuffix('"') for arg in shlex.split(cmdline, posix=False)]
        except ValueError:
            return []
    server = norm(Path(root) / "server.py")
    for i, arg in enumerate(args):
        if norm(arg) == server:
            return args[i + 1:]
    return []


def is_ours(cmdline, root=ROOT):
    """只认这个文件夹的 server.py 和它自己的日志。"""
    args = server_args(cmdline, root)
    log = norm(Path(root) / "data" / "server.log")
    return any(a == "--log" and norm(b) == log for a, b in zip(args, args[1:]))


def extra_args(cmdline, root=ROOT):
    """launch.py 会自己加日志参数，其余的照原样交回去。"""
    args = iter(server_args(cmdline, root))
    extra = []
    for arg in args:
        if arg == "--log":
            next(args, None)
        else:
            extra.append(arg)
    return extra


def list_python():
    """这台电脑上所有 python 进程：[{pid, cmd, started}]。只支持 Windows；别的系统返回空表。"""
    if sys.platform != "win32":
        return []
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_LIST],
                       capture_output=True, timeout=60, check=True)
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
    try:
        mine = ours(list_procs())
    except (OSError, ValueError, subprocess.SubprocessError):
        out("没能列出服务进程，无法确认原来的参数。")
        return 1
    extra = extra_args(mine[0]["cmd"]) if mine else []
    alive = alive or launch.alive
    start = start or (lambda args: subprocess.run([sys.executable, str(ROOT / "launch.py"), *args], cwd=ROOT).returncode)
    out(f"这个文件夹的服务进程有 {len(mine)} 个（虚拟环境的 Python 会带一个启动它的壳，平时是 2 个）：")
    for p in mine:
        out(f"  进程 {p['pid']}，{p['started']} 起的")
    if extra:
        out("重启后照原来的参数起：" + subprocess.list2cmdline(extra))
    if "--yes" not in argv:
        out("只是列出来，什么都没动。确认要重启就加上 --yes（平板会断开几秒）。")
        return 0
    port = launch.port(extra)
    for p in mine:
        stop_proc(p["pid"])
    for _ in range(40):  # 等端口真的放开
        if not alive(port):
            break
        time.sleep(0.25)
    else:
        out("停了这几个进程，服务却还在应答：可能还有别的进程占着这个端口，没有再启动。")
        return 1
    code = start(extra)
    if code != 0 or not alive(port):
        out(f"服务没能启动，看 {ROOT / 'data' / 'server.log'}")
        return 1
    out("服务重新起来了。平板上要用新的页面脚本，记得在平板上重新加载页面。")
    return 0


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.exit(main())
