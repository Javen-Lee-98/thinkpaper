"""给本机 Codex 生成、追加或撤销草稿纸 MCP 登记和用户级技能 $ink。默认只预览。

缺省给这组工具写 default_tools_approval_mode = "approve"（被叫醒的那一轮不会停在确认上）；
加 --ask 不写。卸载要用和安装时同一组参数，才认得出自己加的那一段。
技能装到 CODEX_HOME 下的 skills/ink，任何项目文件夹里的 Codex 对话都认得；
那里已有不是这个脚本装的同名技能（或装后改过）时不覆盖，装的时候报出来、什么都不改，卸的时候只撤登记、留着它。
同一个登记名已经登记过、只是参数不同时，不替用户换：报出差在哪，给出撤掉旧的那条命令。
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time


SKILL = Path(__file__).resolve().parents[2] / ".agents" / "skills" / "ink"
FILES = ("SKILL.md", "agents/openai.yaml")
RECEIPT = ".thinkpaper-install.json"
ERROR = "codex_setup.py: error: "  # 报错从这里开始；install.py 靠它取全文
WINDOWS = sys.platform == "win32"


def quote_arg(arg, windows=WINDOWS):
    """命令里的一个参数，该加引号的加上。Windows 照 PowerShell 的写法（没有 $ 一类的字符时 cmd 里也对），别的系统照 sh 的。"""
    arg = str(arg)
    if not windows:
        return shlex.quote(arg)
    if re.fullmatch(r"[\w.:\\/=+-][\w.:\\/=+@-]*", arg):
        return arg
    if re.search("[$`\u201c-\u201e]", arg):  # 这些在双引号里会变样
        return "'" + re.sub("(['\u2018-\u201b])", r"\1\1", arg) + "'"
    return subprocess.list2cmdline([arg]) if re.search(r'[\s"]', arg) else f'"{arg}"'


def command_line(argv, windows=WINDOWS):
    """给人粘贴的一条命令。Windows 上程序的路径加了引号的，前面还要有 & 才跑得起来，那是 PowerShell 的写法；
    没加引号的，cmd 里也能用。install.py 也用它。"""
    line = " ".join(quote_arg(a, windows) for a in argv)
    return "& " + line if windows and line[0] in "\"'" else line


def skill_files(name):
    files = {rel: (SKILL / rel).read_text(encoding="utf-8").encode() for rel in FILES}
    files["SKILL.md"] += f"\n本机安装时指定的 MCP 登记是 `{name}`。\n".encode()
    return files


def receipt(name, files):
    return {"server": name, "sha256": {rel: hashlib.sha256(data).hexdigest()
                                       for rel, data in files.items()}}


def read_receipt(folder):
    try:
        data = json.loads((folder / RECEIPT).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def check_owned(folder, name):
    expected = {*FILES, "agents", RECEIPT}
    def linked(path):
        info = path.lstat()
        return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0)
                                                  & stat.FILE_ATTRIBUTE_REPARSE_POINT)

    if linked(folder) or not folder.is_dir():
        raise ValueError("技能目录是链接，请手动核对。")
    paths = list(folder.iterdir())
    agents = folder / "agents"
    if agents in paths and not linked(agents) and agents.is_dir():
        paths.extend(agents.iterdir())
    if ({p.relative_to(folder).as_posix() for p in paths} != expected
            or any(linked(p) for p in paths)):
        raise ValueError("已有同名技能或目录内容有变化，未修改。")
    files = {rel: (folder / rel).read_bytes() for rel in FILES}
    expected = receipt(name, files)
    if {k: read_receipt(folder).get(k) for k in expected} != expected:
        raise ValueError("已有同名技能、登记名不同或技能文件已编辑，未修改。")
    return files


def recheck_moved(moved, folder, home, name, owned):
    """挪到临时位置以后再核一遍：还是核对时那一份才放它被删；
    对不上（挪走前被人改了或加了文件）就放回原处，报错。原处又有了东西，就放到主目录下一个不会被自动删的文件夹里。"""
    try:
        if check_owned(moved, name) == owned:
            return
    except (OSError, ValueError):
        pass
    try:
        moved.rename(folder)
        where = folder
    except OSError:
        where = Path(tempfile.mkdtemp(dir=home, prefix="ink-kept-")) / "ink"
        moved.rename(where)
    raise ValueError(f"技能 ink 在装卸的同时被改过，没有删它，放在 {where}；登记没有改。请核对后重试。")


def registration(name, port, approve, command=None, server=None):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or not 1 <= port <= 65535:
        raise ValueError("请检查登记名和端口。")
    server = server or Path(__file__).resolve().parents[1] / "mcp_server.py"
    args = [str(server), "--ai", "Codex", "--url", f"http://127.0.0.1:{port}"]
    quote = lambda value: json.dumps(value, ensure_ascii=False)
    lines = ["", f"# ThinkPaper begin {name}", f"[mcp_servers.{name}]",
             f"command = {quote(command or sys.executable)}", f"args = {quote(args)}",
             "tool_timeout_sec = 300"]
    if approve:
        lines.append('default_tools_approval_mode = "approve"')
    return "\n".join([*lines, f"# ThinkPaper end {name}", ""])


def toml_loads(data):
    # Python 3.10 obtains tomli from the same venv as the installer.
    try:
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib
    return tomllib.loads(data.decode("utf-8-sig"))


def line_of(data, pattern):
    """某一行在文件里是第几行（从 1 数，取最后一处）；没有就是 0。"""
    found = [m.start() for m in re.finditer(rb"(?m)^" + pattern + rb"[ \t]*\r?$", data)]
    return data.count(b"\n", 0, found[-1]) + 1 if found else 0


def server_entry(data, name):
    """设置里这个名字的 MCP 登记；没有或写法特别就是 None。"""
    servers = toml_loads(data).get("mcp_servers")
    entry = servers.get(name) if isinstance(servers, dict) else None
    return entry if isinstance(entry, dict) else None


def rebuild(entry, name):
    """照一份现有登记里的值，重新拼出这个脚本会写的那一段；拼不出就是 None。"""
    command, args = entry.get("command"), entry.get("args")
    if not (isinstance(command, str) and command and isinstance(args, list) and args
            and all(isinstance(a, str) for a in args)):
        return None
    port = re.fullmatch(r"http://127\.0\.0\.1:(\d{1,5})", args[-1])
    if not port or not args[0]:
        return None
    info = {"command": command, "server": args[0], "port": int(port[1]),
            "approve": "default_tools_approval_mode" in entry}
    try:
        info["block"] = registration(name, info["port"], info["approve"], command, args[0])
    except ValueError:
        return None
    return info


def remove_command(path, name, old):
    """撤掉那份登记的命令：用登记里的那个 Python 和那个仓库的脚本，参数照登记的来。跑不起来就是空的。"""
    script = Path(old["server"]).parent / "tools" / "codex_setup.py"
    named = [f"--name={name}"] if name.startswith("-") else ["--name", name]
    argv = [old["command"], script, "remove", *named, "--port", old["port"]]
    if not old["approve"]:
        argv.append("--ask")
    home = str(path.parent.absolute())  # 不化掉 ..：前面那一层是链接时，化掉就指到别处了
    try:
        # 那个脚本按自己的位置认登记：位置对不上的，它撤不了
        if (not Path(old["command"]).is_file()
                or str(script.resolve().parents[1] / "mcp_server.py") != old["server"]):
            return ""
        source = script.read_bytes()
    except OSError:
        return ""
    default = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").absolute()
    if {os.path.normcase(p) for p in (default, Path.home() / ".codex")} != {os.path.normcase(home)}:
        if b'"--codex-home"' not in source:  # 别处的旧版脚本，不认这个参数
            return ""
        argv += ["--codex-home", home]
    return command_line(argv)


def why_not(path, original, name, block):
    """登记加不上去时，说清是哪种情况、下一步怎么办。只读。"""
    begin, end = (line_of(original, f"# ThinkPaper {w} {name}".encode()) for w in ("begin", "end"))
    if begin > end:
        return (f"{path} 第 {begin} 行起是没写完的草稿纸登记，未改。请手动删掉这半截"
                "（后面要是还有别的设置，留着），再装一次。")
    try:
        entry = server_entry(original, name)
    except ValueError as exc:
        where = re.search(r"at line (\d+)", str(exc))
        return (f"{path} 原来就有格式错误{f'（第 {where[1]} 行）' if where else ''}，未改。"
                "请先把它改对，再装一次。")
    if entry is None:
        return f"{path} 里 mcp_servers 现在的写法不能在文件末尾追加登记，未改。请照手册手动登记。"
    old, new = rebuild(entry, name), rebuild(server_entry(block.encode(), name), name)
    if old and original.endswith(old["block"].encode()):
        diff = [f"{label}：现在的是{show(old[key])}，这次要装的是{show(new[key])}" for key, label, show in (
            ("approve", "工具确认", lambda v: "免确认" if v else "每次都要你批准"),
            ("port", "端口", lambda v: f" {v}"),
            ("command", "Python", lambda v: f" {v}"),
            ("server", "草稿纸的位置", lambda v: f" {v}")) if old[key] != new[key]]
        said = f"「{name}」已经登记过，只是参数不同，设置未改。\n" + "\n".join(diff)
        command = remove_command(path, name, old)
        if command:
            return (f"{said}\n想留着现在这份，就不用再装。要换成这次的：先{'在 PowerShell 里' if WINDOWS else ''}"
                    "运行下面这条，撤掉现在这份，再装一次。\n"
                    "Already registered with different settings. To replace that entry, run this"
                    f"{' in PowerShell' if WINDOWS else ''}, then install again:\n  {command}")
        said += "\n装它的那个 Python 或草稿纸文件夹已经不在原处了（或是旧版），没有命令能撤。"
    elif old and old["block"].encode() in original:
        same = "，参数也和这次的一样" if old["block"] == block else ""
        said = f"「{name}」已经登记过{same}。它后面又有了别的设置，脚本只会撤文件末尾的，设置未改。"
    else:
        said = f"已经有一份「{name}」的登记，不是这个脚本装的，或者装好以后改过，设置未改。"
        old = None
    if old:  # 照对上的那一段数行，不照注释找：别处可能也有同样的注释
        block = old["block"].encode()
        begin = original.count(b"\n", 0, original.rindex(block)) + 2  # 段的开头是一个空行
        end = begin + block.count(b"\n") - 2
        spot = f"第 {begin} 行到第 {end} 行（# ThinkPaper begin 到 # ThinkPaper end）"
    else:
        head = line_of(original, rf"[ \t]*\[mcp_servers\.\"?{name}\"?\]".encode())
        spot = f"[mcp_servers.{name}] 那一段" + (f"（第 {head} 行起）" if head else "")
    return (f"{said}\n想留着现在这份，就不用再装登记。要换成这次的：打开 {path}，手动删掉{spot}，"
            "别的设置不要动，再装一次。")


def open_config(path):
    """不带缓冲地打开设置文件，能读、能写、能截断；是链接就打开它指的文件。

    Windows：不许别的程序同时以写、删、改名替换的方式打开它，所以到关上为止没有别人能改；
    已经有程序开着写时打不开，等一小会儿还不行就报错。
    Mac、Linux：系统只有「自愿遵守」的锁，别的程序不会理，所以不加锁，靠改之前再核对一遍（见 cut）。
    """
    if not WINDOWS:
        return os.fdopen(os.open(path, os.O_RDWR | os.O_APPEND | getattr(os, "O_BINARY", 0)), "r+b", buffering=0)
    import ctypes
    from ctypes import wintypes
    import msvcrt

    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    for wait in (0.1, 0.2, 0.3, 0.4, None):
        # GENERIC_READ | GENERIC_WRITE，FILE_SHARE_READ，OPEN_EXISTING，FILE_ATTRIBUTE_NORMAL
        handle = create(str(path), 0xC0000000, 1, None, 3, 0x80, None)
        if handle != wintypes.HANDLE(-1).value:
            return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY), "r+b", buffering=0)
        code = ctypes.get_last_error()
        if code != 32:  # ERROR_SHARING_VIOLATION
            raise ctypes.WinError(code)
        if wait is None:
            raise ValueError(f"别的程序正开着 {path} 在写，未改。请过一会儿重试。")
        time.sleep(wait)


def read_all(f):
    f.seek(0)
    return f.read()


def cut(f, expected, size):
    """核对文件还是 expected，再截到 size。Windows 上这时没有别人能写；
    Mac、Linux 上核对完到截断之间还有极短的一下，别的程序正好在那一下写进来的会被截掉，挡不住。"""
    if read_all(f) != expected or os.fstat(f.fileno()).st_size != len(expected):
        raise ValueError("设置同时被修改，未执行，请重试。")
    f.truncate(size)


def append(f, path, original, suffix):
    """把登记写到末尾。中途出错就退回：只截掉核对过确实是自己写的那一截，对不上就不截、照实说。"""
    start, done = len(original), 0
    try:
        while done < len(suffix):
            count = f.write(suffix[done:])
            if not count:
                raise OSError("没有写进去")
            if not done:
                start = f.tell() - count
            done += count
        os.fsync(f.fileno())
        # Mac、Linux 上别的程序可能同时改了前面的、抢先追加了，或者插在我们分几次写的中间：合起来的内容没核对过
        if start != len(original) or read_all(f)[:len(original) + done] != original + suffix:
            raise OSError("别的程序同时在写它")
        return
    except OSError as exc:
        failed = exc
    said = f"写 {path} 时出错（{failed}）。"
    if not done and not WINDOWS:  # 系统报的写了多少是准的
        raise ValueError(f"{said}登记没有写进去。请处理好以后再装一次。") from failed
    try:
        now = read_all(f)
        mine = now[start:]
        # Windows 上没有别人能写，比报的多出来的也只能是自己的
        if suffix.startswith(mine) and (len(mine) == done or WINDOWS):
            if mine:
                cut(f, now, start)
            why = ""
        else:
            why = "别的程序也写了这个文件，没有替你退回"
    except (OSError, ValueError) as exc:
        now, why = original, f"退回也没成功（{exc}）"
    if not why:
        raise ValueError(f"{said}已经退回，设置里没有留下东西。请处理好以后再装一次。") from failed
    line = now.count(b"\n", 0, start) + 2  # 登记的开头是一个空行
    raise ValueError(f"{said}{why}。文件里可能留着半截登记，大约从第 {line} 行起，以 # ThinkPaper begin 开头。"
                     "请打开它，手动删掉这半截，别的设置不要动；不删的话 Codex 可能读不了设置。") from failed


@contextlib.contextmanager
def no_interrupt():
    """改文件的那一下不理 Ctrl+C：不然写了多少可能没数上，说不准该不该退回。"""
    if threading.current_thread() is not threading.main_thread():  # 别的线程里收不到，也不许设
        yield
        return
    old = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, old)


def change(path, block, install):
    name = re.search(r"# ThinkPaper begin (\S+)", block)[1]
    suffix = block.encode("utf-8")
    with no_interrupt(), open_config(path) as f:
        original = read_all(f)
        if not install and not original.endswith(suffix):
            raise ValueError("文件末尾与登记不完全相同，未改。请核对参数（装的时候加了 --ask、--name、--port 的，卸载也要加），"
                             "或手动只移除自己的登记。")
        candidate = original + suffix if install else original[:-len(suffix)]
        try:
            toml_loads(candidate)
        except ValueError:
            raise ValueError(why_not(path, original, name, block) if install else
                             "撤掉登记以后设置的格式不对，未改。请检查 config.toml。") from None
        # 只触碰末尾，不重排设置、不另存含其他设置的备份。
        if install:
            if read_all(f) != original:
                raise ValueError("设置同时被修改，未执行，请重试。")
            append(f, path, original, suffix)
        else:
            cut(f, original, len(candidate))
        # Mac、Linux 上别的程序可能刚好用一份新文件换掉了它：那样改的是旧的那份
        if not WINDOWS and not os.path.samestat(os.fstat(f.fileno()), os.stat(path)):
            raise ValueError("设置文件同时被别的程序换成了新的一份，这次的改动没有生效，请重试。")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", nargs="?", choices=["preview", "install", "remove"], default="preview")
    ap.add_argument("--name", default="thinkpaper")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--ask", action="store_true",
                    help="不写免确认那一行：每次调草稿纸的工具都要在 Codex 里点批准。装的时候加了，卸的时候也要加")
    ap.add_argument("--codex-home", type=Path,
                    help="Codex 的设置文件夹。不写就用环境变量 CODEX_HOME，再没有就是 ~/.codex")
    opts = ap.parse_args(argv)
    try:
        block = registration(opts.name, opts.port, not opts.ask)
        home = Path(opts.codex_home or os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        if opts.action == "preview":
            print(f"# 用户技能 {home / 'skills' / 'ink'}")
            print(block, end="")
            return
        print(setup(home, opts.name, block, opts.action == "install"))
    except (OSError, ValueError, ImportError) as exc:
        sys.exit(f"{ERROR}{exc}")


def setup(home, name, block, install):
    """装：登记和技能都装上；卸：两样都撤。返回给用户看的一句话。

    技能只认这个脚本装的、装后没改过的（看回执）。装的时候遇到别的同名技能，什么都不改、报错；
    卸的时候遇到，只撤登记、不动它，在返回的话里说一句。
    """
    config = home / "config.toml"
    parent = home / "skills"
    folder = parent / "ink"
    existing = folder.exists() or folder.is_symlink()
    owned, foreign = None, ""
    if existing:
        try:
            owned = check_owned(folder, name)
        except (OSError, ValueError) as exc:
            foreign = str(exc)
    # 兼容旧版仅登记 MCP 的安装。精确匹配已有登记才复用，否则由 change 检查重复。
    try:
        registered = config.read_bytes().endswith(block.encode())
    except FileNotFoundError:
        if not install:
            raise
        registered = False
    if install:
        if foreign:
            raise ValueError(f"{folder} 里已有一个技能 ink，没有动它：{foreign}登记也没有装。"
                             "是以前用别的 --name 装的，先用当时的参数卸掉；别的情况请核对后自己挪开它，再装。")
        files = skill_files(name)
        home.mkdir(parents=True, exist_ok=True)
        # Create an empty file only when missing; never truncate another client's settings.
        try:
            with config.open("xb"):
                pass
        except FileExistsError:
            pass
        if owned == files:
            if not registered:
                change(config, block, True)
            return "已安装草稿纸登记与用户技能 $ink（技能原来就装着，没改）。"
        with tempfile.TemporaryDirectory(dir=home) as tmp:
            staged = Path(tmp) / "ink"
            (staged / "agents").mkdir(parents=True)
            for rel, data in files.items():
                (staged / rel).write_bytes(data)
            note = receipt(name, files)
            made_parent = not parent.exists()
            # 回执记下 skills 文件夹是不是这次建的：卸载时它空了才一起删
            note["parent"] = made_parent or bool(owned and read_receipt(folder).get("parent"))
            (staged / RECEIPT).write_text(json.dumps(note), encoding="utf-8")
            if not registered:  # 先登记：登记写不进去（比如已有同名登记）就什么都没动
                change(config, block, True)
            old = Path(tmp) / "old"
            try:
                parent.mkdir(exist_ok=True)
                if owned is not None:  # 这个脚本以前装的旧版本：整个换成新的
                    folder.rename(old)
                    recheck_moved(old, folder, home, name, owned)
                staged.rename(folder)
            except (OSError, ValueError):
                if old.exists() and not folder.exists():
                    old.rename(folder)
                if not registered:
                    change(config, block, False)
                if made_parent:
                    with contextlib.suppress(OSError):
                        parent.rmdir()
                raise
        return ("已安装草稿纸登记与用户技能 $ink（技能换成了新版本）。" if owned is not None
                else "已安装草稿纸登记与用户技能 $ink。")
    if owned is None:
        change(config, block, False)
        if foreign:
            return (f"已移除草稿纸登记。{folder} 里的同名技能不是这个脚本装的（或装后改过），没有动它；"
                    "不要了的话请自己删。")
        return "已移除草稿纸登记（没有找到这个脚本装的用户技能）。"
    drop_parent = bool(read_receipt(folder).get("parent"))
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        staged = Path(tmp) / "ink"
        folder.rename(staged)
        recheck_moved(staged, folder, home, name, owned)
        try:
            change(config, block, False)
        except (OSError, ValueError, ImportError):
            staged.rename(folder)
            raise
    if drop_parent:
        with contextlib.suppress(OSError):  # 不空（比如 Codex 自己放了东西）就留着
            parent.rmdir()
    return "已移除草稿纸登记与用户技能 $ink。"


if __name__ == "__main__":
    main()
