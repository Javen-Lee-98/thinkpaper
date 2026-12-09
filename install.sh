#!/bin/sh
# ThinkPaper 一步安装（macOS；Linux 也能跑）。在终端里进到这个文件夹，运行：sh install.sh
# 找 3.10 以上、带 venv 和 ensurepip 模块的 Python，用它运行 inkthink/tools/install.py，参数原样带过去
# （比如 sh install.sh --dry-run）。没有能用的 Python 时用 uv 装一个；连 uv 也没有，先问一句再下载 uv
# （演练时、不在终端里运行时不下载，只说明怎么装）。只用 POSIX sh。
#
# 下面几个环境变量只给测试和自动测试用，用户不用设：
#   THINKPAPER_PYTHONS       试过 PATH 上的 python3 以后再试的完整路径，用 : 隔开（缺省是 Homebrew 的两处）
#   THINKPAPER_APPLE_PYTHON  Mac 上没装命令行开发工具时一运行就弹安装窗口的那个 python3（缺省 /usr/bin/python3）
#   THINKPAPER_UV_INSTALLER  装 uv 的那条命令，用 sh -c 运行（缺省是 astral.sh 的官方命令；换了它就不查有没有 curl）
#   THINKPAPER_ASSUME_TTY=1  当作是在终端里运行（会问要不要下载 uv）

case $0 in */*) CDPATH= cd -- "${0%/*}" || exit 1 ;; esac  # CDPATH 置空：不让 cd 跑到别处的同名文件夹

UV_PY=3.12  # 没有能用的 Python 时让 uv 装的版本
UV_INSTALLER='curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh'  # 不改用户的 shell 配置

say() { printf '%s\n' "$@"; }

dry=0
for arg in "$@"; do
  case $arg in
    # install.py 用 argparse：--dry-run 的前缀它都认（--d 到 --dry-run），这里也都当演练
    --d|--dr|--dry|--dry-|--dry-r|--dry-ru|--dry-run) dry=1 ;;
  esac
done

os=$(uname -s 2>/dev/null)
apple_python=${THINKPAPER_APPLE_PYTHON:-/usr/bin/python3}
clt=  # Mac 上装没装命令行开发工具：还没查是空的，查过是 yes 或 no

# 能不能用：3.10 以上，venv、ensurepip 都在（Ubuntu、Debian 上没装 python3-venv 的系统 python3 没有 ensurepip）
usable() {
  if [ "$os" = Darwin ] && { [ "$1" = "$apple_python" ] || [ "$1" -ef "$apple_python" ]; }; then
    # 没装命令行开发工具时，Mac 的 /usr/bin/python3 一运行就弹「安装命令行开发者工具」的窗口：不去碰它。
    # Apple 没有写明这一点，用 xcode-select -p 判断装没装，没在 Mac 上验过。
    # -ef 比的是不是同一个文件：PATH 里写成 /usr/bin/ 或 /usr/bin//python3、或者链接到它，字符串对不上也认得出
    if [ -z "$clt" ]; then
      if xcode-select -p >/dev/null 2>&1; then clt=yes; else clt=no; fi
    fi
    [ "$clt" = yes ] || return 1
  fi
  "$1" -I -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1
}

two_ways() {
  say "可以任选一种，装好后再运行 sh install.sh：" \
      "  Install either one, then run sh install.sh again:" \
      "  1. 到 https://www.python.org/downloads/ 装 Python 3.10 或更新的版本" \
      "     Install Python 3.10 or newer from https://www.python.org/downloads/" \
      "  2. 装 uv（它能自己下载装好 Python，不要管理员）：curl -LsSf https://astral.sh/uv/install.sh | sh" \
      "     Install uv (it downloads and sets up Python by itself, no administrator needed):" \
      "     curl -LsSf https://astral.sh/uv/install.sh | sh"
  if [ "$os" = Linux ]; then
    say "  Ubuntu、Debian 上系统自带的 python3 缺 venv 模块时，装上 python3-venv 也行。" \
        "     On Ubuntu and Debian, installing python3-venv for the system python3 also works."
  fi
}

find_uv() {
  UV=$(command -v uv 2>/dev/null)
  [ -n "$UV" ] && return 0
  for path in "${XDG_BIN_HOME:+$XDG_BIN_HOME/uv}" "${HOME:+$HOME/.local/bin/uv}"; do
    if [ -n "$path" ] && [ -x "$path" ]; then UV=$path; return 0; fi
  done
  return 1
}

# 用 uv 装一个 Python，再用它运行一步安装。环境照旧由 install.py 用标准库的 venv 建（带 pip），不用 uv venv。
use_uv() {
  if [ "$dry" = 1 ]; then
    say "演练：会用 uv（${UV}）装一个 Python ${UV_PY}（装在你的用户目录，不要管理员），再用它运行一步安装。" \
        "演练不装，所以到这里就结束了。" \
        "  Dry run: would install Python $UV_PY with uv ($UV) into your user folder (no administrator needed)" \
        "  and run the installer with it. Nothing is installed in a dry run, so it stops here."
    exit 0
  fi
  say "正在用 uv 装 Python ${UV_PY}（装在你的用户目录，不要管理员）……" \
      "  Installing Python $UV_PY with uv (into your user folder; no administrator needed) ..."
  if ! "$UV" python install "$UV_PY"; then
    say "uv 没能装好 Python（上面是出错信息）。" "  uv could not install Python (see above)."
    two_ways
    exit 1
  fi
  PY=$("$UV" python find "$UV_PY" 2>/dev/null)
  if [ -z "$PY" ] || ! usable "$PY"; then
    say "uv 装完了，但找不到能用的 Python ${UV_PY}。" "  uv finished, but no usable Python $UV_PY was found."
    two_ways
    exit 1
  fi
  exec "$PY" inkthink/tools/install.py "$@"
}

PY=
for name in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
  path=$(command -v "$name" 2>/dev/null) || continue
  if usable "$path"; then PY=$path; break; fi
done
if [ -z "$PY" ]; then
  # Homebrew 的两处（Apple Silicon、Intel），见 https://docs.brew.sh/FAQ
  candidates=${THINKPAPER_PYTHONS-/opt/homebrew/bin/python3:/usr/local/bin/python3}
  old_ifs=$IFS
  IFS=:
  for path in $candidates; do
    if [ -x "$path" ] && usable "$path"; then PY=$path; break; fi
  done
  IFS=$old_ifs
fi
if [ -n "$PY" ]; then
  exec "$PY" inkthink/tools/install.py "$@"
fi

say "没找到能用的 Python（要 3.10 或更新的，带 venv 和 ensurepip 模块）。" \
    "  No usable Python was found (3.10 or newer, with the venv and ensurepip modules)."
if find_uv; then
  use_uv "$@"
fi
if [ "$dry" = 1 ]; then
  say "演练：不下载任何东西。" "  Dry run: nothing is downloaded."
  two_ways
  exit 1
fi
if [ ! -t 0 ] && [ "${THINKPAPER_ASSUME_TTY:-}" != 1 ]; then
  say "不是在终端里运行的，不下载 uv。" "  Not running in a terminal, so uv is not downloaded."
  two_ways
  exit 1
fi
if [ -z "${THINKPAPER_UV_INSTALLER:-}" ] && ! command -v curl >/dev/null 2>&1; then
  say "没找到 curl 命令，下载不了 uv（下面第 2 种也要先装上 curl）。" \
      "  The curl command was not found, so uv cannot be downloaded (option 2 below also needs curl)."
  two_ways
  exit 1
fi
say "要下载安装 uv 吗？会从 astral.sh 下载官方安装脚本，装到你的用户目录，不要管理员。" \
    "  Download and install uv? Its official install script comes from astral.sh; uv goes into your user folder," \
    "  no administrator needed."
printf '%s' "[y/N] "
answer=
read -r answer
case $answer in
  y|Y|yes|Yes|YES) ;;
  *)
    say "没有下载。" "  Nothing was downloaded."
    two_ways
    exit 1
    ;;
esac
if ! sh -c "${THINKPAPER_UV_INSTALLER:-$UV_INSTALLER}"; then
  say "装 uv 没成功（上面是出错信息）。" "  Installing uv failed (see above)."
  two_ways
  exit 1
fi
if ! find_uv; then
  # 官方命令是 curl … | sh：curl 下载失败时 sh 读到的是空的、照样退出 0，所以到这里不能说「装好了」
  say "没找到装好的 uv（上面如有出错信息，就是没装成）。" \
      "  No installed uv was found (if there are errors above, the install did not succeed)."
  two_ways
  exit 1
fi
use_uv "$@"
