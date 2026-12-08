# Antigravity 桌面程序里的草稿纸

打 `/ink` 把这个对话接上 ThinkPaper。之后平板点「AI」交页，后台的桥替你取页，叫醒这个对话把回答写回纸上。

在仓库的 `inkthink` 文件夹里，用系统 Python 3.10 或更高版本运行：

```powershell
python tools\agy_plugin.py install
agy plugin enable inkpad
```

Mac 和 Linux 上常常只有 `python3`，请用仓库环境里的 Python（3.10 或更高）运行，插件会记下它的完整路径：

```sh
.venv/bin/python tools/agy_plugin.py install
agy plugin enable inkpad
```

重启 Antigravity 桌面程序。安装会更改用户主目录下的全局设置 `.gemini/config/config.json`，启用后台进程，并把插件放到同目录的 `plugins/inkpad`。已有设置和同名插件会先备份。只想生成文件时，运行 `python tools\agy_plugin.py <输出文件夹>`。生成件里的 `settings.json` 指回仓库，装好后请保留仓库的位置（Mac 和 Linux 上还要保留那个环境）。

`/ink here` 把开着的本子改发到这里，`/ink status` 看现状，`/ink off` 断开，`/ink stop` 停服务。卸载用 `python tools\agy_plugin.py uninstall`（Mac 和 Linux 上是 `.venv/bin/python tools/agy_plugin.py uninstall`），然后重启桌面程序；旧插件会改名保留。
