#!/bin/sh
# 自动测试（.github/workflows/tests.yml）用：在临时文件夹里真跑一次根目录的 install.sh，查它做对了没有。
# 给 macOS、Linux 用，只用 POSIX sh。用法：sh .github/scripts/smoke-install.sh
#
# - 仓库的当前提交（git archive HEAD，没提交的改动不算）导出到带空格的临时路径，HOME 换成临时文件夹；
# - PATH 最前面放一个假的 claude：只记下收到的参数和 --values-stdin 读到的内容，不碰真的 Claude Code 设置；
# - 导出的 inkthink/config.json 写一个空着的端口、只让本机连（host 127.0.0.1）；BROWSER=true，不开浏览器；
# - 查：install.sh 退出码 0，结果里九步都有、没有失败和没做的；假 claude 收到了登记插件市场、装插件两条命令；
#   假 claude 收到的 server_command 按插件的拆法（install.py 的 split_command，
#   和 register.tsx 的 splitArgv 一样）拆回来正好是环境里的 python 和 launch.py 两段；服务在那个端口上答应 /bridge/ping；
#   查完停掉服务（进程号从服务日志里读），删掉临时文件夹。
# 要 PATH 上有 3.10 以上、带 venv 的 python3（install.sh 找的就是它；不走下载 uv 那一路），还要 git。
# 装依赖要联网（pip 从 PyPI 下载）。
set -u

say() { printf '%s\n' "$@"; }

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1
ROOT=$(git -C "$HERE" rev-parse --show-toplevel) || { say "FAIL: 找不到仓库（要 git）"; exit 1; }
BASE=$(mktemp -d "${TMPDIR:-/tmp}/thinkpaper-smoke.XXXXXX") || { say "FAIL: 建不了临时文件夹"; exit 1; }
# 写成不经过链接的路径（Mac 的临时文件夹 /var 是 /private/var 的链接）：install.py 填的路径是解析过链接的
BASE=$(cd "$BASE" && pwd -P) || exit 1
T="$BASE/install test"  # 带空格：启动命令里的路径要加引号
REPO="$T/repo"
INK="$REPO/inkthink"
LOG="$T/claude-calls.log"
SPID=     # 服务的进程号
STOPPED=  # 已经停掉了

service_pid() {
  sed -n 's/.*pid=\([0-9][0-9]*\).*/\1/p' "$INK/data/server.log" 2>/dev/null | tail -n 1
}

cleanup() {
  # 中途出错时服务可能还开着：按服务日志里的进程号停掉，不留在后台
  if [ -z "$STOPPED" ]; then
    [ -n "$SPID" ] || SPID=$(service_pid)
    if [ -n "$SPID" ] && kill -0 "$SPID" 2>/dev/null; then kill "$SPID" 2>/dev/null; fi
  fi
  rm -rf "$BASE"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

fail() {
  say "FAIL: $*" "" "--- install.sh 的输出：" >&2
  cat "$T/install.out" >&2 2>/dev/null
  say "--- 假 claude 收到的：" >&2
  cat "$LOG" >&2 2>/dev/null
  say "--- 服务日志最后 20 行：" >&2
  tail -n 20 "$INK/data/server.log" >&2 2>/dev/null
  exit 1
}

mkdir -p "$REPO" "$T/home" "$T/bin" || fail "建不了临时文件夹"
: > "$LOG"
git -C "$ROOT" archive --format=tar HEAD | tar -xf - -C "$REPO" || fail "导出仓库没成功"
[ -f "$REPO/install.sh" ] || fail "导出的仓库里没有 install.sh"

# 空着的端口：让系统挑一个，马上放掉（服务只在本机听，和别的程序撞上的机会很小）
PORT=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()') \
  || fail "PATH 上没有能用的 python3"
printf '{"port": %s, "host": "127.0.0.1"}\n' "$PORT" > "$INK/config.json"

# 假 claude：记下参数、当前文件夹和 --values-stdin 收到的内容；版本号要够新（2.1.285 起才有 plugin configure）
cat > "$T/bin/claude" <<EOF
#!/bin/sh
{ printf 'ARGS:'; for a in "\$@"; do printf ' [%s]' "\$a"; done; printf ' CWD=%s\n' "\$PWD"; } >> "$LOG"
case "\$*" in
  --version) echo "2.1.339 (Claude Code)" ;;
  "plugin marketplace list --json") echo "[]" ;;
  "plugin list --json") echo "[]" ;;
  *--values-stdin*) printf 'STDIN: ' >> "$LOG"; cat >> "$LOG"; echo >> "$LOG" ;;
  *" --json") echo "{}" ;;
  *) echo "ok" ;;
esac
EOF
chmod +x "$T/bin/claude"

say "端口 ${PORT}；仓库导出在 $REPO"
# 从上一级文件夹用相对路径运行：顺带验 install.sh 自己换到它所在的文件夹
(cd "$T" && HOME="$T/home" PATH="$T/bin:$PATH" BROWSER=true sh "repo/install.sh" < /dev/null) > "$T/install.out" 2>&1
code=$?
[ "$code" = 0 ] || fail "install.sh 退出码是 ${code}，不是 0"
cat "$T/install.out"

# 九步都有结果，没有「失败」「没做」「演练」（install.py 只要没有一步失败就退出 0，光看退出码不够）
sed -n '/结果 \/ Summary/,$p' "$T/install.out" > "$T/summary.out"
n=$(grep -c '^  [1-9]\. ' "$T/summary.out")
[ "$n" = 9 ] || fail "结果里应该有九步，现在是 $n 步"
if grep -E '失败 FAIL|没做 NOT RUN|演练 DRY' "$T/summary.out" > /dev/null; then
  fail "结果里有没做成的步骤"
fi

V="$INK/.venv/bin/python"
[ -x "$V" ] || fail "没有建好环境：$V"

# 假 claude 收到的：第 5、6 步登记插件市场、装插件的两条命令（参数照仓库里的 marketplace.json 另算，不问 install.py）；
# 第 7 步最后一次 --values-stdin 收到的 JSON 里的 server_command，按插件的拆法拆
"$V" - "$LOG" "$INK" <<'PY' || fail "假 claude 收到的命令不对"
import json
import os
import sys

log, ink = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.join(ink, "tools"))
import install  # noqa: E402

plugins = os.path.join(os.path.dirname(ink), "inkpad-plugin")
market = json.load(open(os.path.join(plugins, ".claude-plugin", "marketplace.json"), encoding="utf-8-sig"))
calls = [line.split(" CWD=")[0] for line in open(log, encoding="utf-8") if line.startswith("ARGS:")]
for call in (f"ARGS: [plugin] [marketplace] [add] [{plugins}]",
             f"ARGS: [plugin] [install] [{market['plugins'][0]['name']}@{market['name']}] [--scope] [user]"):
    if call not in calls:
        sys.exit(f"假 claude 没收到这条：{call}")

lines = [line for line in open(log, encoding="utf-8") if line.startswith("STDIN: ")]
if not lines:
    sys.exit("假 claude 没收到 --values-stdin 的内容（第 7 步没填启动命令）")
cmd = json.loads(lines[-1][len("STDIN: "):])["server_command"]
parts = install.split_command(cmd)
want = [os.path.join(ink, ".venv", "bin", "python"), os.path.join(ink, "launch.py")]
print("server_command:", cmd)
print("拆开 / split:", parts)
if parts != want:
    sys.exit(f"拆开后应该是 {want}")
PY

# 服务：在那个端口上答应 /bridge/ping
"$V" - "$PORT" <<'PY' || fail "服务没在端口 $PORT 上答应 /bridge/ping"
import json
import sys
import urllib.request

with urllib.request.urlopen(f"http://127.0.0.1:{sys.argv[1]}/bridge/ping", timeout=5) as r:
    got = json.loads(r.read())
print("ping:", got)
sys.exit(0 if got.get("app") == "inkthink" else 1)
PY

# 停掉服务：进程号在服务日志启动那一行（pid=…）
SPID=$(service_pid)
[ -n "$SPID" ] || fail "服务日志里找不到进程号"
kill "$SPID" 2>/dev/null || fail "停不了服务（进程号 ${SPID}）"
n=0
while kill -0 "$SPID" 2>/dev/null; do
  n=$((n + 1))
  [ "$n" -le 15 ] || fail "服务 15 秒后还没停（进程号 ${SPID}）"
  sleep 1
done
STOPPED=1
say "OK：install.sh 装完了，启动命令拆得对，服务起来又停掉了（进程号 ${SPID}）。"
