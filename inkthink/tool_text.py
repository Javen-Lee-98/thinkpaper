"""从 Claude 插件内的同一份工具说明展开各家的注册对象。"""
import json
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "inkpad-plugin/inkpad/hooks/tool_text.ts"
# 英文那一份（2026-12-13，AI 那一边的话加英文版）：同样的结构，说明换成英文；tools_for(host, "en") 读它
SOURCE_EN = SOURCE.with_name("tool_text.en.ts")
PREFIX = "export default "
_MISSING = object()


def _expand(node, host):
    if isinstance(node, list):
        return [value for item in node if (value := _expand(item, host)) is not _MISSING]
    if not isinstance(node, dict):
        return node
    if "@host" in node:
        for hosts, value in node["@host"].items():
            if host in hosts.split(","):
                return _expand(value, host)
        return _MISSING

    # 少数对象需要按这家旧回话的次序输出；以后新加的键照原次序接在后面。
    order = _expand(node["@order"], host) if "@order" in node else _MISSING
    keys = node if order is _MISSING else dict.fromkeys([*order, *node])
    return {k: value for k in keys if k in node and k != "@order"
            and (value := _expand(node[k], host)) is not _MISSING}


def tools_for(host, lang="zh"):
    """host 这一家的工具清单。lang 是 "en" 读英文那一份（SOURCE_EN），别的读中文那一份（SOURCE）。"""
    path = SOURCE_EN if lang == "en" else SOURCE
    source = path.read_text("utf-8")
    if not source.startswith(PREFIX):
        raise ValueError(f"{path} 应以 {PREFIX!r} 开头")
    catalog = _expand(json.loads(source[len(PREFIX):]), host)
    return [{"name": name, **tool} for name, tool in catalog.items()]
