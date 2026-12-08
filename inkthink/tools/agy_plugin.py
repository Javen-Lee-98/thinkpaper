"""生成、安装或卸载 Antigravity 桌面程序的草稿纸插件。"""
import argparse
import json
import os
import shlex
import shutil
import sys
import tempfile
import urllib.parse
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT.parent / "inkpad-plugin" / "inkpad-agents"
NAME = "inkpad"
SIDECAR = "inkpad/bridge"
DEFAULT_URL = "http://127.0.0.1:8765"


def clean_url(url):
    """只取主机和端口，丢掉路径、登录信息、访问码和片段。"""
    try:
        u = urllib.parse.urlsplit(url.strip())
        host = u.hostname
        if not host or u.scheme not in ("http", "https"):
            raise ValueError
        if ":" in host:
            host = "[" + host + "]"
        return f"{u.scheme}://{host}" + (f":{u.port}" if u.port is not None else "")
    except ValueError:
        raise ValueError("--url 要写成 http://主机:端口") from None


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", "utf-8", newline="\n")


def posix_python(python=None, version=None):
    """Mac、Linux 上写进插件的 Python：生成插件时用的那个（sys.executable），原样，不解析链接
    （解析了，环境里的 Python 会变成建环境用的那个，Homebrew 下还会指到带小版本号的路径）。"""
    python = sys.executable if python is None else python
    version = sys.version_info if version is None else version
    if not python:
        raise ValueError("找不到当前 Python 的路径（sys.executable 是空的），没有生成插件。")
    if tuple(version[:2]) < (3, 10):
        raise ValueError(f"生成插件要 Python 3.10 或更新的版本，现在用的是 {version[0]}.{version[1]}。"
                         "请在 inkthink 文件夹里改用仓库环境里的 Python 运行，例如 .venv/bin/python tools/agy_plugin.py install。")
    return python


def commands(node):
    """JSON 里所有带 command 的那一层（字典）。"""
    if isinstance(node, dict):
        if "command" in node:
            yield node
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from commands(child)


def use_python(folder, python):
    """把三份文件里启动 Python 的 python 换成 python 这个路径。钩子的 command 是交给 shell 的命令串
    （python scripts/hook.py <事件>），只换开头那个 python，路径照 shlex.quote 处理；
    另两份的 command 是程序路径本身，不加引号。模板变了、对不上就报错，不生成半改的。"""
    for name, count, hook in (("hooks.json", 4, True), ("mcp_config.json", 1, False),
                              ("sidecars/bridge/sidecar.json", 1, False)):
        path = folder / name
        obj = json.loads(path.read_text("utf-8"))
        found = list(commands(obj))
        if len(found) != count or not all(isinstance(c, str) and (c.startswith("python ") if hook else c == "python")
                                          for c in (d["command"] for d in found)):
            raise ValueError(f"插件模板里 {name} 启动 Python 的写法和预期的不一样，没有生成插件。")
        for d in found:
            d["command"] = shlex.quote(python) + d["command"][len("python"):] if hook else python
        write_json(path, obj)


def build(out, url=DEFAULT_URL, root=None, *, system=None, python=None, version=None):
    """system、python、version 只给测试用，缺省分别取 os.name、sys.executable、sys.version_info。
    Windows 上照模板原样生成；Mac、Linux 上三份文件里启动 Python 的 python 换成生成插件时用的那个 Python 的路径。"""
    windows = (os.name if system is None else system) == "nt"
    launcher = None if windows else posix_python(python, version)
    settings = {"root": str(Path(root or ROOT).resolve())}
    if not (Path(settings["root"]) / "agybridge" / "__init__.py").is_file():
        raise ValueError("仓库里找不到 agybridge。")
    url = clean_url(url)
    if url != DEFAULT_URL:
        settings["url"] = url
    dest = Path(out) / NAME
    if dest.exists():
        raise FileExistsError("输出文件夹里已有 inkpad，请换一个文件夹。")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staging = Path(tmp) / NAME
        shutil.copytree(TEMPLATE, staging, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        if launcher is not None:
            use_python(staging, launcher)
        write_json(staging / "settings.json", settings)
        staging.rename(dest)
    return dest


def change_install(home, installing, url=DEFAULT_URL, **build_options):
    """build_options（system、python、version）只给测试用，原样交给 build()。"""
    system = build_options.get("system")
    if installing and (os.name if system is None else system) != "nt":  # 和 build() 同一个判断
        posix_python(build_options.get("python"), build_options.get("version"))  # 先查，不合格就不碰主目录
    folder = Path(home).resolve() / ".gemini" / "config"
    config = folder / "config.json"
    plugin = folder / "plugins" / NAME
    original = config.read_bytes() if config.exists() else None
    obj = json.loads(original.decode("utf-8-sig")) if original is not None else {}
    if not isinstance(obj, dict) or any(not isinstance(obj[key], dict)
                                        for key in ("sidecars", "plugins") if key in obj):
        raise ValueError("全局设置的格式无法识别。")
    if installing:
        obj.setdefault("sidecars", {})[SIDECAR] = {"enabled": True}
    else:
        obj.get("sidecars", {}).pop(SIDECAR, None)
        obj.get("plugins", {}).pop(NAME, None)
        if original is None and not plugin.exists():
            return False
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    # 留底不放在 plugins 里面：那里的每个文件夹平台都会当成一个插件来读（里面的清单还叫 inkpad）
    backup = folder / "inkpad-backups" / f"inkpad.{'bak' if installing else 'removed'}-{stamp}"
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staging = Path(tmp)
        if installing:
            build(staging, url, **build_options)
            plugin.parent.mkdir(exist_ok=True)
        updated = staging / "config.json"
        write_json(updated, obj)
        if original is not None:
            with config.with_name(f"config.json.bak-inkpad-{stamp}").open("xb") as stream:
                stream.write(original)
        had_plugin = plugin.exists()
        in_use = False
        if had_plugin:
            backup.parent.mkdir(exist_ok=True)
            try:
                plugin.rename(backup)
            except PermissionError:
                # Antigravity 开着时占着这个文件夹，改不了名（2026-11-21 在用户电脑上遇到）：
                # 装的时候先抄一份留底，再原地换里面的文件；卸的时候文件夹留在原处，只撤登记。
                in_use = True
                if installing:
                    shutil.copytree(plugin, backup)
        placed = False
        try:
            if installing and in_use:
                fresh = staging / NAME
                keep = {p.relative_to(fresh) for p in fresh.rglob("*")}
                for old in sorted(plugin.rglob("*"), reverse=True):  # 新插件里没有的旧文件删掉（已经留了底）
                    if old.relative_to(plugin) not in keep:
                        try:
                            old.rmdir() if old.is_dir() else old.unlink()
                        except OSError:
                            pass  # 删不掉的旧文件留着：新插件不认它
                shutil.copytree(fresh, plugin, dirs_exist_ok=True)
            elif installing:
                (staging / NAME).rename(plugin)
                placed = True
            if installing or original is not None:
                os.replace(updated, config)
        except OSError:
            if placed:
                plugin.rename(staging / NAME)
            if had_plugin and not in_use:
                backup.rename(plugin)
            raise
    return in_use


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", help="输出文件夹、install 或 uninstall")
    ap.add_argument("--home", type=Path, help="安装或卸载所用的用户主目录")
    ap.add_argument("--url", default=DEFAULT_URL, help="草稿纸服务地址")
    args = ap.parse_args(argv)
    try:
        if args.action in ("install", "uninstall"):
            installing = args.action == "install"
            in_use = change_install(args.home or Path.home(), installing, args.url)
            if installing:
                if in_use:
                    print("原来的插件文件夹正被占用（Antigravity 开着），改不了名：已另存一份备份，并原地换成了新的文件。")
                print("请运行 agy plugin enable inkpad，然后重启 Antigravity 桌面程序。")
            else:
                sys.path.insert(0, str(ROOT))
                from agybridge.common import state_dir
                if in_use:
                    print("插件文件夹正被占用（Antigravity 开着），留在了原处，只撤了登记：退出 Antigravity 后可以手动删掉它。")
                print(f"请重启 Antigravity 桌面程序。状态目录可手动删除：{state_dir()}")
        else:
            dest = build(args.action, args.url)
            print(f"已生成 {dest}。要安装，请运行本脚本的 install 子命令。")
    except (OSError, ValueError) as exc:
        print(f"未完成：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
