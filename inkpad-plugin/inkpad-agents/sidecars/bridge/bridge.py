"""后台代码更新时在本进程重新载入，让正在进行的轮次继续保持忙。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from _run import run

if __name__ == "__main__":
    reloading = False
    while True:
        wait = 3  # 仓库更新时文件是一个个换的：等它换完再载入
        try:
            run("bridge", reloading)
            break
        except SystemExit as exc:
            if exc.code != 75:
                raise
            reloading = True  # 正常跑过一段：再起来时不清各个对话「正忙」的记号
        except Exception as exc:  # 载入到一半的新代码出错：不退出（平台不一定会再拉起来），过一会儿再试
            print(f"草稿纸的桥出错了，5 秒后重试：{type(exc).__name__}", file=sys.stderr)
            wait = 5
        for name in list(sys.modules):
            if name == "agybridge" or name.startswith("agybridge."):
                del sys.modules[name]
        time.sleep(wait)
