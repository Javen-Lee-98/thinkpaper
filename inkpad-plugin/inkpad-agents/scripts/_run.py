"""按插件设置找到仓库，转到仓库里的桥。"""
import json
import os
import runpy
import sys
from pathlib import Path


def nothing():
    """钩子「什么都不做」时回给平台的话。PreToolUse 必须带 decision：回空的 {} 会被平台当成拒绝，
    allow 是「放行到下一个钩子或平台默认的权限」。"""
    pre_tool = len(sys.argv) > 1 and sys.argv[1] == "PreToolUse"
    sys.stdout.buffer.write(b'{"decision": "allow"}\n' if pre_tool else b"{}\n")


_SETTINGS_ENV_MAP = (
    ("url", "INKPAD_URL"),
    ("ai", "INKPAD_AI"),
    ("data", "INKPAD_DATA"),
    ("books", "INKPAD_BOOKS"),
)


def run(name, reloading=False):
    settings_path = Path(__file__).resolve().parents[1] / "settings.json"
    try:
        config = json.loads(settings_path.read_text("utf-8"))
        root = Path(config["root"])
        if not root.is_absolute() or not (root / "agybridge" / "__init__.py").is_file():
            raise ValueError
        if "INKPAD_AGY_EXTERNAL_KEYS" not in os.environ:
            os.environ["INKPAD_AGY_EXTERNAL_KEYS"] = ",".join(
                env_key for _, env_key in _SETTINGS_ENV_MAP if env_key in os.environ
            )
        external = {k for k in os.environ.get("INKPAD_AGY_EXTERNAL_KEYS", "").split(",") if k}
        os.environ["INKPAD_AGY_SETTINGS"] = str(settings_path)
        for key, env_key in _SETTINGS_ENV_MAP:
            if env_key in external:
                continue
            if config.get(key):
                os.environ[env_key] = str(config[key])
            else:
                os.environ.pop(env_key, None)
    except (OSError, ValueError, KeyError, TypeError):
        if name == "hook":
            nothing()
            return
        print("找不到有效的插件设置或草稿纸桥，请从仓库重新生成插件。", file=sys.stderr)
        raise SystemExit(1)
    sys.path.insert(0, str(root))
    try:
        runpy.run_module("agybridge." + name, run_name="__main__", init_globals={"_RELOADING": reloading})
    except Exception:
        if name != "hook":
            raise
        # 钩子出任何错都照「什么都不做」回平台：不能卡住用户的对话（仓库里的钩子自己出错时已经输出过，这里管的是没载入成的）
        nothing()
    finally:
        sys.path.pop(0)
