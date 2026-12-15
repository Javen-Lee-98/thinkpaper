"""生成、安装或卸载 Antigravity 桌面程序的草稿纸插件。"""
import argparse
import json
import os
import shlex
import shutil
import subprocess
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
WIN_QUOTE_CHARS = set(' \t&()[]{}^=;!+\',`~')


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


def _state_dir():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from agybridge.common import state_dir
    return state_dir()


def _probe_python_version(exe):
    try:
        r = subprocess.run(
            [str(exe), "-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}')"],
            capture_output=True, text=True, timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        if r.returncode != 0:
            return None
        parts = r.stdout.strip().splitlines()[-1].split(".")
        return int(parts[0]), int(parts[1])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def resolve_python(root=ROOT, *, system=None, python=None, version=None):
    """确定写进插件的 Python 绝对路径（Windows、Mac、Linux 统一使用明确路径，不依赖 PATH 里的 python）。

    规则：
    - 调用方显式传了 python 时原样采用（并校验版本 >= 3.10）；
    - 否则，若当前已在某个虚拟环境里（如 .venv 或 CI 临时环境），沿用 sys.executable（不解析链接）；
    - 否则（系统 Python 运行时），若仓库的 inkthink/.venv 可用且 >= 3.10，优先使用 .venv 里的 Python；
    - 最后回退到当前 sys.executable（要求 >= 3.10）。
    """
    windows = (os.name if system is None else system) == "nt"
    if python is None:
        in_venv = sys.prefix != sys.base_prefix
        if not in_venv:
            venv_py = Path(root) / ".venv" / ("Scripts" if windows else "bin") / ("python.exe" if windows else "python")
            if venv_py.is_file():
                probed = _probe_python_version(venv_py)
                if probed and probed >= (3, 10):
                    return str(venv_py)
        python = sys.executable
        if version is None:
            version = sys.version_info
    else:
        if version is None:
            probed = _probe_python_version(python) if python and Path(python).is_file() else None
            version = probed if probed is not None else sys.version_info
    if not python:
        raise ValueError("找不到当前 Python 的路径（sys.executable 是空的），没有生成插件。")
    if tuple(version[:2]) < (3, 10):
        hint = r".venv\Scripts\python.exe tools\agy_plugin.py install" if windows else ".venv/bin/python tools/agy_plugin.py install"
        raise ValueError(f"生成插件要 Python 3.10 或更新的版本，现在用的是 {version[0]}.{version[1]}。"
                         f"请在 inkthink 文件夹里改用仓库环境里的 Python 运行，例如 {hint}。")
    return str(python)


# 保留旧名字供兼容调用
posix_python = lambda python=None, version=None: resolve_python(ROOT, system="posix", python=python, version=version)


def quote_hook_python(python, windows):
    """为 hooks.json 的 command 给 Python 路径加引号：Unix 走 sh -c（shlex.quote），Windows 走 cmd /c（双引号）。"""
    if not windows:
        return shlex.quote(python)
    if '"' in python:
        raise ValueError("Windows 上的 Python 路径不能包含双引号。")
    return f'"{python}"' if any(c in WIN_QUOTE_CHARS for c in python) else python


def commands(node):
    """JSON 里所有带 command 的那一层（字典）。"""
    if isinstance(node, dict):
        if "command" in node:
            yield node
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from commands(child)


def use_python(folder, python, *, windows=False):
    """把三份文件里启动 Python 的 python 换成 python 这个路径。钩子的 command 是交给 shell 的命令串
    （python scripts/hook.py <事件>），只换开头那个 python；
    另两份的 command 是程序路径本身，不加引号。模板变了、对不上就报错，不生成半改的。"""
    quoted = quote_hook_python(python, windows)
    for name, count, hook in (("hooks.json", 4, True), ("mcp_config.json", 1, False),
                              ("sidecars/bridge/sidecar.json", 1, False)):
        path = folder / name
        obj = json.loads(path.read_text("utf-8"))
        found = list(commands(obj))
        if len(found) != count or not all(isinstance(c, str) and (c.startswith("python ") if hook else c == "python")
                                          for c in (d["command"] for d in found)):
            raise ValueError(f"插件模板里 {name} 启动 Python 的写法和预期的不一样，没有生成插件。")
        for d in found:
            d["command"] = quoted + d["command"][len("python"):] if hook else python
        write_json(path, obj)


def build(out, url=DEFAULT_URL, root=None, *, system=None, python=None, version=None,
          ai=None, data_dir=None, books_dir=None):
    """生成插件目录。所有系统都会把三份平台配置里的 python 替换为明确的 3.10+ Python 路径。"""
    windows = (os.name if system is None else system) == "nt"
    resolved_root = Path(root or ROOT).resolve()
    if not (resolved_root / "agybridge" / "__init__.py").is_file():
        raise ValueError("仓库里找不到 agybridge。")
    launcher = resolve_python(resolved_root, system=system, python=python, version=version)
    settings = {"root": str(resolved_root)}
    url = clean_url(url)
    if url != DEFAULT_URL:
        settings["url"] = url
    if ai:
        settings["ai"] = " ".join(str(ai).split())[:40]
    if data_dir:
        settings["data"] = str(Path(data_dir).resolve())
    if books_dir:
        settings["books"] = str(Path(books_dir).resolve())
    dest = Path(out) / NAME
    if dest.exists():
        raise FileExistsError("输出文件夹里已有 inkpad，请换一个文件夹。")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staging = Path(tmp) / NAME
        shutil.copytree(TEMPLATE, staging, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        use_python(staging, launcher, windows=windows)
        write_json(staging / "settings.json", settings)
        staging.rename(dest)
    return dest


def _has_standalone_mcp(folder):
    """检查 ~/.gemini/config/mcp_config.json 里有没有旧的单独登记的 inkpad MCP（只判有无，不读别的项）。"""
    path = folder / "mcp_config.json"
    try:
        if not path.is_file():
            return False
        obj = json.loads(path.read_text("utf-8-sig"))
        return isinstance(obj, dict) and isinstance(obj.get("mcpServers"), dict) and NAME in obj["mcpServers"]
    except (OSError, ValueError):
        return False


TRASH_PREFIX = f".{NAME}-removing-"


def _leftover_trash(folder):
    """卸载时整个挪开、但没删干净的插件文件夹（在 ~/.gemini/config/ 里，不在 plugins/ 里）。"""
    return sorted(p for p in folder.glob(TRASH_PREFIX + "*") if p.is_dir())


def _cleanup_legacy_gemini_backups(folder):
    """清理旧版留在 ~/.gemini/config/ 里的草稿纸备份，让卸载后 ~/.gemini 里不留草稿纸的东西。"""
    legacy_dir = folder / "inkpad-backups"
    if legacy_dir.exists():
        shutil.rmtree(legacy_dir, ignore_errors=True)
    for trash in _leftover_trash(folder):
        shutil.rmtree(trash, ignore_errors=True)
    for bak in folder.glob("config.json.bak-inkpad-*"):
        try:
            bak.unlink(missing_ok=True)
        except OSError:
            pass


def _safe_move_or_copy(src, dst):
    """将目录移到备份位置（支持跨盘符）。被占用时抛 PermissionError。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        src.rename(dst)
    except OSError as exc:
        if isinstance(exc, PermissionError):
            raise
        # 跨盘符移动：先完整复制再删除原目录
        shutil.copytree(src, dst)
        try:
            shutil.rmtree(src)
        except PermissionError:
            raise


def change_install(home, installing, url=DEFAULT_URL, *, dry_run=False, **build_options):
    """安装或卸载 Antigravity 插件。返回真假：插件文件夹被占用（Antigravity 开着）时为 True。

    - 安装：生成插件放到 ~/.gemini/config/plugins/inkpad，在 ~/.gemini/config/config.json 里
      同时启用插件（plugins.inkpad）和后台进程（sidecars["inkpad/bridge"]，保留已有字段如 projectId）。
      备份存到状态目录（state_dir()/backups/），不污染 ~/.gemini/config/。被占用时原地换文件。
    - 卸载：把插件目录整个挪开再删、撤下 config.json 里的两项登记，并清掉旧版留在 ~/.gemini/config/ 里的备份文件，
      保证卸载后 ~/.gemini 里不留草稿纸的东西。被占用时插件目录原封不动，只撤登记。
    """
    resolved_root = Path(build_options.get("root") or ROOT).resolve()
    if installing:
        # 先校验 Python 和仓库，不合格就不碰主目录
        if not (resolved_root / "agybridge" / "__init__.py").is_file():
            raise ValueError("仓库里找不到 agybridge。")
        resolve_python(
            resolved_root,
            system=build_options.get("system"),
            python=build_options.get("python"),
            version=build_options.get("version"),
        )
        clean_url(url)
    folder = Path(home).resolve() / ".gemini" / "config"
    config = folder / "config.json"
    plugin = folder / "plugins" / NAME
    original = config.read_bytes() if config.exists() else None
    obj = json.loads(original.decode("utf-8-sig")) if original is not None else {}
    if not isinstance(obj, dict) or any(not isinstance(obj[key], dict)
                                        for key in ("sidecars", "plugins") if key in obj):
        raise ValueError("全局设置的格式无法识别。")
    if installing:
        sc = obj.setdefault("sidecars", {}).get(SIDECAR)
        obj["sidecars"][SIDECAR] = dict(sc, enabled=True) if isinstance(sc, dict) else {"enabled": True}
        pl = obj.setdefault("plugins", {}).get(NAME)
        obj["plugins"][NAME] = dict(pl, enabled=True) if isinstance(pl, dict) else {"enabled": True}
    else:
        obj.get("sidecars", {}).pop(SIDECAR, None)
        obj.get("plugins", {}).pop(NAME, None)
        has_legacy = ((folder / "inkpad-backups").exists() or any(folder.glob("config.json.bak-inkpad-*"))
                      or bool(_leftover_trash(folder)))
        if original is None and not plugin.exists() and not has_legacy:
            return False
    if dry_run:
        return False

    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_root = _state_dir() / "backups"
    backup = backup_root / f"inkpad.{'bak' if installing else 'removed'}-{stamp}"

    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staging = Path(tmp)
        if installing:
            build(staging, url, **build_options)
            plugin.parent.mkdir(exist_ok=True)
        updated = staging / "config.json"
        write_json(updated, obj)
        if original is not None:
            backup_root.mkdir(parents=True, exist_ok=True)
            with (backup_root / f"config.json.bak-inkpad-{stamp}").open("xb") as stream:
                stream.write(original)
        had_plugin = plugin.exists()
        in_use = False
        moved_to_backup = False
        # 卸载时先把整个插件文件夹改名挪开（同一个盘、不在 plugins/ 里），挪成了再删；
        # 直接删的话，Antigravity 开着时会删掉一部分再报占用，留下半个插件。
        trash = folder / f"{TRASH_PREFIX}{stamp}"
        trashed = False
        if had_plugin:
            try:
                if installing:
                    _safe_move_or_copy(plugin, backup)
                    moved_to_backup = True
                else:
                    plugin.rename(trash)
                    trashed = True
            except PermissionError:
                # Antigravity 开着时可能占着插件文件夹：
                # 装的时候先抄一份到状态目录留底，再原地换里面的文件；卸的时候整个留在原处、一个文件都不动，只撤登记。
                in_use = True
                if installing and not backup.exists():
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(plugin, backup)
        placed = False
        try:
            if installing and in_use:
                fresh = staging / NAME
                keep = {p.relative_to(fresh) for p in fresh.rglob("*")}
                for old in sorted(plugin.rglob("*"), reverse=True):
                    if old.relative_to(plugin) not in keep:
                        try:
                            old.rmdir() if old.is_dir() else old.unlink()
                        except OSError:
                            pass
                shutil.copytree(fresh, plugin, dirs_exist_ok=True)
            elif installing:
                (staging / NAME).rename(plugin)
                placed = True
            if installing or original is not None:
                os.replace(updated, config)
            if not installing:
                _cleanup_legacy_gemini_backups(folder)
            else:
                for old in _leftover_trash(folder):  # 上次卸载没删干净、挪开了的那份
                    shutil.rmtree(old, ignore_errors=True)
        except OSError:
            if trashed:
                trash.rename(plugin)
            if placed:
                plugin.rename(staging / NAME)
            if had_plugin and moved_to_backup and not in_use:
                try:
                    _safe_move_or_copy(backup, plugin)
                except OSError:
                    pass
            raise
    return in_use


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", help="输出文件夹、install 或 uninstall")
    ap.add_argument("--home", type=Path, help="安装或卸载所用的用户主目录")
    ap.add_argument("--url", default=DEFAULT_URL, help="草稿纸服务地址")
    ap.add_argument("--python", help="写入插件的 Python 路径（默认自动选用 .venv 或当前 Python）")
    ap.add_argument("--ai", help="覆盖报给平板的 AI 名字（默认按当前模型自动识别，缺省 Gemini）")
    ap.add_argument("--data", dest="data_dir", help="自定义草稿纸数据目录（供 /ink 自动启动服务时传给 launch.py）")
    ap.add_argument("--books", dest="books_dir", help="自定义草稿纸书籍目录")
    ap.add_argument("--dry-run", action="store_true", help="只检查并说明将要做什么，不修改文件")
    ap.add_argument("--purge", action="store_true", help="卸载时同时删除状态与备份目录")
    args = ap.parse_args(argv)
    build_opts = {k: v for k, v in (
        ("python", args.python), ("ai", args.ai),
        ("data_dir", args.data_dir), ("books_dir", args.books_dir),
    ) if v is not None}
    try:
        if args.action in ("install", "uninstall"):
            installing = args.action == "install"
            home = args.home or Path.home()
            if args.dry_run:
                change_install(home, installing, args.url, dry_run=True, **build_opts)
                target = Path(home).resolve() / ".gemini" / "config" / "plugins" / NAME
                if installing:
                    py = resolve_python(ROOT, python=args.python)
                    print(f"演练：将把插件装到 {target}（使用 Python：{py}），并在 config.json 中启用 inkpad 与 inkpad/bridge。")
                else:
                    print(f"演练：将删除 {target}，撤下 config.json 中的 inkpad 与 inkpad/bridge，并清理遗留备份。")
                return 0
            in_use = change_install(home, installing, args.url, **build_opts)
            if installing:
                if in_use:
                    print("原来的插件文件夹正被占用（Antigravity 开着），改不了名：已另存备份到状态目录，并原地换成了新的文件。")
                if _has_standalone_mcp(Path(home).resolve() / ".gemini" / "config"):
                    print("注意：检测到 mcp_config.json 里仍有旧的单独 inkpad 登记，请运行 agy mcp remove inkpad 以免重复取页。")
                print("已装好并启用 inkpad 插件与后台桥（inkpad/bridge）。请重启 Antigravity 桌面程序（若刚更新已有插件，通常无需手动再跑 agy plugin enable inkpad）。")
            else:
                sd = _state_dir()
                leftover = _leftover_trash(Path(home).resolve() / ".gemini" / "config")
                if in_use:
                    print("插件文件夹正被占用（Antigravity 开着），没有动它，只撤下了登记：退出 Antigravity 后再运行一次 uninstall，"
                          "或手动删除 ~/.gemini/config/plugins/inkpad。")
                elif leftover:
                    print(f"插件已从 Antigravity 的插件文件夹挪走、登记已撤下，但有些文件删不掉，留在 {leftover[0]}："
                          "退出 Antigravity 后再运行一次 uninstall，或手动删除它。")
                else:
                    print("已卸干净：插件文件、全局登记和 ~/.gemini 里的草稿纸备份都已移除。")
                if args.purge and sd.exists():
                    shutil.rmtree(sd, ignore_errors=True)
                    print(f"已删除状态目录：{sd}")
                else:
                    print(f"请重启 Antigravity 桌面程序。状态与备份目录保留在：{sd}（加 --purge 可一并删除）")
        else:
            if args.dry_run:
                py = resolve_python(ROOT, python=args.python)
                print(f"演练：将在 {Path(args.action) / NAME} 生成插件（使用 Python：{py}）。")
                return 0
            dest = build(args.action, args.url, **build_opts)
            print(f"已生成 {dest}。要安装，请运行本脚本的 install 子命令。")
    except (OSError, ValueError) as exc:
        print(f"未完成：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
