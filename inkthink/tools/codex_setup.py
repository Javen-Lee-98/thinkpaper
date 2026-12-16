"""给本机 Codex 生成、追加或撤销草稿纸 MCP 登记和用户级技能 $ink。默认只预览。

缺省给这组工具写 default_tools_approval_mode = "approve"（被叫醒的那一轮不会停在确认上）；
加 --ask 不写。卸载要用和安装时同一组参数，才认得出自己加的那一段。
技能装到 CODEX_HOME 下的 skills/ink，任何项目文件夹里的 Codex 对话都认得；
那里已有不是这个脚本装的同名技能（或装后改过）时不覆盖，装的时候报出来、什么都不改，卸的时候只撤登记、留着它。
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile


SKILL = Path(__file__).resolve().parents[2] / ".agents" / "skills" / "ink"
FILES = ("SKILL.md", "agents/openai.yaml")
RECEIPT = ".thinkpaper-install.json"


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


def registration(name, port, approve):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or not 1 <= port <= 65535:
        raise ValueError("请检查登记名和端口。")
    server = Path(__file__).resolve().parents[1] / "mcp_server.py"
    args = [str(server), "--ai", "Codex", "--url", f"http://127.0.0.1:{port}"]
    quote = lambda value: json.dumps(value, ensure_ascii=False)
    lines = ["", f"# ThinkPaper begin {name}", f"[mcp_servers.{name}]",
             f"command = {quote(sys.executable)}", f"args = {quote(args)}",
             "tool_timeout_sec = 300"]
    if approve:
        lines.append('default_tools_approval_mode = "approve"')
    return "\n".join([*lines, f"# ThinkPaper end {name}", ""])


def change(path, block, install):
    # Python 3.10 obtains tomli from the same venv as the installer.
    try:
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib

    suffix = block.encode("utf-8")
    with path.open("r+b") as f:
        original = f.read()
        if not install and not original.endswith(suffix):
            raise ValueError("文件末尾与登记不完全相同，未改。请核对参数（装的时候加了 --ask、--name、--port 的，卸载也要加），"
                             "或手动只移除自己的登记。")
        candidate = original + suffix if install else original[:-len(suffix)]
        try:
            tomllib.loads(candidate.decode("utf-8-sig"))
        except ValueError:
            raise ValueError("登记重复或配置格式有误，未改。请检查 config.toml。") from None
        # 只触碰末尾，不重排设置、不另存含其他设置的备份。
        f.seek(0)
        if f.read() != original:
            raise ValueError("设置同时被修改，未执行，请重试。")
        if install:
            f.write(suffix)
        else:
            f.truncate(len(candidate))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", nargs="?", choices=["preview", "install", "remove"], default="preview")
    ap.add_argument("--name", default="thinkpaper")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--ask", action="store_true",
                    help="不写免确认那一行：每次调草稿纸的工具都要在 Codex 里点批准。装的时候加了，卸的时候也要加")
    opts = ap.parse_args(argv)
    try:
        block = registration(opts.name, opts.port, not opts.ask)
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        if opts.action == "preview":
            print(f"# 用户技能 {home / 'skills' / 'ink'}")
            print(block, end="")
            return
        print(setup(home, opts.name, block, opts.action == "install"))
    except (OSError, ValueError, ImportError) as exc:
        ap.error(str(exc))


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
