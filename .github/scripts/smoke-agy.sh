#!/bin/sh
# 自动测试（.github/workflows/tests.yml）用：生成 Antigravity 插件，照平台的做法逐条执行四条钩子命令
# （命令串交给 sh -c，当前目录是插件文件夹），查退出码和输出。给 macOS、Linux 用，只用 POSIX sh。
# 用法：sh .github/scripts/smoke-agy.sh [python]   （缺省用 PATH 上的 python3，要 3.10 以上）
#
# - 用那个 Python 在带空格的临时路径建一个不带 pip 的环境（钩子只用标准库），用它生成插件：
#   插件里的钩子命令写的就是这个带空格的路径，要加了引号才跑得起来；
# - 服务地址是一个空着的端口（没有服务在听）：/ink status 应回一句「现在连不上」的现状（injectSteps），
#   PreToolUse 回 {"decision": "allow"}，PostToolUse、Stop 回 {}；
# - 钩子载入失败时也会照「什么都不做」回 {}、退出码 0，所以光看退出码不够：要查 /ink status 真回了现状句，
#   状态文件夹里没有 hook_errors.log。
# HOME、插件的状态文件夹都在临时文件夹里，用完删掉。
set -u

say() { printf '%s\n' "$@"; }

PY=${1:-python3}
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1
INK=$(CDPATH= cd -- "$HERE/../../inkthink" && pwd) || { say "FAIL: 找不到 inkthink 文件夹"; exit 1; }
BASE=$(mktemp -d "${TMPDIR:-/tmp}/thinkpaper-agy.XXXXXX") || { say "FAIL: 建不了临时文件夹"; exit 1; }
BASE=$(cd "$BASE" && pwd -P) || exit 1
T="$BASE/agy test"  # 带空格
trap 'rm -rf "$BASE"' EXIT
trap 'exit 1' HUP INT TERM

fail() {
  say "FAIL: $*" >&2
  for f in "$T"/hook-*.err; do
    [ -s "$f" ] && { say "--- ${f}：" >&2; cat "$f" >&2; }
  done
  [ -f "$T/state/hook_errors.log" ] && { say "--- hook_errors.log：" >&2; cat "$T/state/hook_errors.log" >&2; }
  exit 1
}

mkdir -p "$T/home" "$T/state" "$T/gen" "$T/proj" || fail "建不了临时文件夹"
"$PY" -m venv --without-pip "$T/venv dir" || fail "$PY 建不了环境"
V="$T/venv dir/bin/python"
PORT=$("$V" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()') \
  || fail "环境里的 python 跑不起来"

export HOME="$T/home" INKPAD_AGY_STATE="$T/state"
unset INKPAD_URL

# 1. 生成插件
"$V" "$INK/tools/agy_plugin.py" "$T/gen" --url "http://127.0.0.1:$PORT" || fail "生成插件没成功"
P="$T/gen/inkpad"
[ -f "$P/hooks.json" ] || fail "生成的插件里没有 hooks.json"

# 某个事件的钩子命令串（hooks.json 里那一条）
hook_command() {
  "$V" - "$P/hooks.json" "$1" <<'PY'
import json
import sys

entry = json.load(open(sys.argv[1], encoding="utf-8"))["inkpad-lifecycle"][sys.argv[2]][0]
print((entry["hooks"][0] if "hooks" in entry else entry)["command"])
PY
}

# 2. 逐条执行：命令串交给 sh -c，当前目录是插件文件夹（Antigravity 的文档：钩子的当前目录是插件根目录）
# 参数：事件、载荷、要的输出（python 表达式，out 是解析好的 JSON）
run_hook() {
  cmd=$(hook_command "$1") || fail "hooks.json 里没有 $1"
  # 原样比，不解析链接：环境里的 bin/python 是指向底层 Python 的链接，解析了两边总相等，插件写错了也查不出
  "$V" - "$cmd" "$V" <<'PY' || fail "$1 的钩子命令不是用环境里的 python（${V}）运行的：$cmd"
import shlex
import sys

cmd, python = sys.argv[1], sys.argv[2]
sys.exit(0 if shlex.split(cmd)[0] == python else 1)
PY
  out=$(printf '%s' "$2" | (cd "$P" && sh -c "$cmd") 2> "$T/hook-$1.err")
  code=$?
  say "$1 => exit $code: $out"
  [ "$code" = 0 ] || fail "$1 的钩子退出码是 $code"
  "$V" - "$out" "$3" <<'PY' || fail "$1 的钩子输出不对：$out"
import json
import sys

out = json.loads(sys.argv[1])
sys.exit(0 if eval(sys.argv[2], {"out": out}) else 1)
PY
}

WS="$T/proj"
run_hook PreInvocation \
  "{\"conversationId\":\"ci-1\",\"lastUserInput\":\"/ink status\",\"workspacePaths\":[\"$WS\"],\"invocationNum\":1}" \
  'bool(out.get("injectSteps")) and bool(out["injectSteps"][0]["systemMessage"]["systemMessage"].strip())'
run_hook PreToolUse '{"conversationId":"ci-1","toolCall":{"name":"read_file","args":{"path":"/tmp/x.txt"}}}' \
  'out == {"decision": "allow"}'
run_hook PostToolUse '{"conversationId":"ci-1","toolCall":{"name":"write_file","args":{"path":"/tmp/x.txt"}}}' \
  'out == {}'
run_hook Stop '{"conversationId":"ci-1"}' 'out == {}'
[ -f "$T/state/hook_errors.log" ] && fail "钩子出过错（hook_errors.log）"
say "OK：生成了插件，四条钩子都正常回话。"
