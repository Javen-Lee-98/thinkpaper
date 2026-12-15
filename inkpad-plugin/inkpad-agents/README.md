# Antigravity 桌面程序里的草稿纸（ThinkPaper）

打 `/ink` 把这个对话接上 ThinkPaper。之后平板点「AI」交页，后台的桥替你取页，叫醒这个对话把回答写回纸上。

## 一步安装（推荐）

在仓库根目录运行（自动建好 `.venv`、装依赖、安装并启用 Antigravity 插件与后台桥、查防火墙并启动服务）：

- Windows：`install.bat --agy`（演练加 `--dry-run`）
- macOS / Linux：`sh install.sh --agy`（演练加 `--dry-run`）

若同时使用 Claude Code 与 Antigravity，可运行 `install.bat --client all`（或 `sh install.sh --client all`）。

## 单独安装或更新插件

已建好仓库环境时，在仓库的 `inkthink` 文件夹里运行（会自动选用 `inkthink/.venv` 的 Python 绝对路径，并在 `config.json` 中启用 `inkpad` 插件和 `inkpad/bridge` 后台进程）：

```powershell
# Windows
.venv\Scripts\python.exe tools\agy_plugin.py install
```

```sh
# macOS / Linux
.venv/bin/python tools/agy_plugin.py install
```

安装完成后重启 Antigravity 桌面程序。常用参数：`--dry-run`（仅演练）、`--url http://127.0.0.1:8765`（自定义服务地址）、`--ai Gemini`（显式指定报给平板的 AI 名字，默认按当前模型自动识别）。若以前用 `agy mcp add inkpad` 单独登记过 MCP 服务器，请运行 `agy mcp remove inkpad` 以免重复取页。

## 常用命令

`/ink` 接上，`/ink here` 把平板开着的本子改发到这里，`/ink status` 看现状，`/ink off` 断开，`/ink stop` 停草稿纸服务。

## 卸载

```powershell
# Windows
.venv\Scripts\python.exe tools\agy_plugin.py uninstall
```

```sh
# macOS / Linux
.venv/bin/python tools/agy_plugin.py uninstall
```

卸载会彻底移除 `~/.gemini/config/plugins/inkpad`、`config.json` 中的 `inkpad` 与 `inkpad/bridge` 登记，以及旧版遗留在 `~/.gemini/config/` 中的草稿纸备份（卸载后 `~/.gemini` 中不留草稿纸相关文件；设置备份保留在状态目录 `%LOCALAPPDATA%\inkpad-agy\backups` 或 `~/.local/state/inkpad-agy/backups`，加 `--purge` 可连同状态目录一并删除），然后重启 Antigravity 桌面程序。
