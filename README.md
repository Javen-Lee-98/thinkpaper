# ThinkPaper 草稿纸

**中文** | [English](README.en.md) | [iPad 与 Codex 双屏演示（英文，25 秒）](assets/thinkpaper-codex.mp4)

平板上的手写草稿纸，接在你电脑上正在进行的 AI 编程对话里：在纸上写，在纸上问，回答也写回这张纸。

**用平板和电子手写笔（像纸笔那样写）代替键盘和鼠标来使用 agent harness。** 模型、工具和项目文件都来自你本来就在用的那个对话；ThinkPaper 换掉的是输入和输出这一层。接得最完整的是 [Claude Code](https://claude.com/claude-code)；Antigravity 桌面程序里的 Gemini、Codex 和 Gemini CLI 也能接，还在试验阶段，各自试到了哪一步写在[支持范围](#支持范围)里。

平时用黑笔写推导、记笔记，要问 AI 时换红笔。点一下「AI」，当前页就会发往你为这个本子选好的对话。AI 直接看你的笔迹，用蓝字把回答写回纸上：在笔迹上打批改符号、在旁边写简短批注，还会附上排好版的公式和小示意图；较长的回答不占纸面，只在红笔问题旁标一个圈号，点开是一张浮在纸上的卡片。电脑上的对话窗口里只留一句简短记录。

<p align="center"><img src="assets/demo.gif" width="440" alt="一分钟演示：在平板上手写提问，回答用蓝字写回纸上"></p>

*一分钟演示（[视频文件](assets/demo.mp4)）。视频里接的是 Antigravity 桌面程序里的 Gemini；换成 Claude Code 或别的 AI，在纸上写、问、看回答的方式不变。*

![一页手写草稿：黑字笔记、红笔提问，旁边是 Claude 写回的蓝字](assets/demo.png)

*实际使用的一页（上半部分）：黑字是我关于这个项目的思考笔记，红字是写给 Claude 的提问和回应，蓝字是 Claude 写回纸上的批注；红笔问题旁的圈号 ① 点开是一段较长的回答。*

> **现状：仍在开发中。** 项目从 2026 年 10 月下旬开始；页面和这份说明还会继续变动。作者日常用的搭配只有一种：Windows 11 电脑、iPad 配一支第三方手写笔、Claude Code。别的搭配试到了哪一步，见[支持范围](#支持范围)；决定花时间试用前，也请先读[局限](#局限)。

## 为什么用笔

平时用 AI 通常从打字开始。ThinkPaper 把输入框省掉，专门留给那些用笔比敲键盘更顺手的事：

- **推导和公式。** 像在真纸上一样一步步写，让 AI 标出哪一步出了错，并说明原因。
- **示意图和没想清楚的想法。** 直接画出来，拿不准的地方用红笔圈起来。
- **读文档时的笔记。** 导入 PDF、Word 或 PowerPoint，直接在页面上写画，用红笔提问。

AI 收到的不只是一张截图，而是四样东西：

- **页面图像与局部放大**：整页图像，以及你提问区域的局部放大图；
- **书写过程**：先写了哪几笔、在哪里停顿、擦掉又重写了什么；
- **颜色分工**：黑色是你的推导与笔记，红色是写给 AI 的话，蓝色是 AI 之前写下的内容；
- **项目上下文**：这一页是当作一条消息发进对话的，所以 AI 记得前面聊过的内容，也能直接对照项目里的文件来核对这一页。

ThinkPaper 想做的是用手写笔帮你思考。空白纸和导入的文档用起来是一样的：PDF、Word、PowerPoint 导入后都变成可以手写的本子，记笔记、推导、提问的方式不变。需要修改你导入的文档时，AI 会先在平板顶部问你是覆盖原文件还是另存一份；修改前会自动备份，改得不满意可以在平板上撤回（这一条目前只在接 Claude Code 时实际用过）。

## 它是怎么工作的

```mermaid
flowchart LR
    T["平板浏览器<br>黑笔、红笔、橡皮、AI"] -- "笔迹（Wi-Fi）" --> S["本机服务<br>inkthink/server.py"]
    S -- "页面图 + 书写过程" --> B["接口<br>插件，或 MCP 服务器"]
    B --> C["你的 AI 对话<br>带着项目文件"]
    C -- "标记、批注、公式" --> B
    B --> S
    S -- "纸上的蓝字" --> T
```

- `inkthink/` 是跑在本机上的轻量网页服务，平板打开的页面由它提供。本子保存在你自己的电脑上，服务负责在平板和各个对话之间转发数据。
- 把服务接进对话的接口有三种，按你用的 AI 选一种：
  - `inkpad-plugin/inkpad` 是 Claude Code 插件。它把每次提交的页面作为消息发进对话，给 Claude 提供写回纸面的工具，并注册 `/ink` 命令。
  - `inkpad-plugin/inkpad-agents` 是 Antigravity 桌面程序的插件，做的是同样的事。
  - `inkthink/mcp_server.py` 是一个 MCP 服务器（MCP 是各家 AI 客户端接外部工具用的通用协议），给 Codex、Gemini CLI 这类命令行 AI 用。它提供和 Claude Code 插件同名的一组工具，另外多两个：一个用来接上对话，一个用来取页。

ThinkPaper 本身不调用任何模型接口，也不用你另配密钥：每一页都走你接上的那个对话，用的是你在那个 AI 里的登录和额度。

文件夹名、插件市场名和少数内部名称仍保留着项目原来的名字 InkThink（插件本身叫 `inkpad`）。

## 支持范围

用草稿纸要有三样东西：写字的设备、跑服务的电脑、接上的 AI。

### 写字的设备

| 设备 | 现状 |
|---|---|
| iPad + 手写笔 + Safari | 作者天天在用，页面就是照着它调的。作者的笔是一支第三方手写笔，不是 Apple Pencil，它不上报压感。 |
| Apple Pencil | 没试过。 |
| 电脑浏览器 + 鼠标 | 能用，适合先看看是什么样。自动测试也在电脑上的 Edge、Chrome 里跑，不过模拟的是 iPad 竖屏和笔，不是鼠标。 |
| iPhone、安卓平板、别的浏览器 | 没试过。页面没有为手机的窄屏排过版。 |

在 iPad 上，手掌搭在屏幕上不会落墨，双指缩放和单指拖动由页面自己处理，不会触发 Safari 的整页缩放；还可以把页面添加到主屏幕，之后像应用一样全屏打开（做法见[连上平板](#连上平板)）。手写笔如果上报压感，下笔的轻重会体现在笔画粗细上；作者的笔不报压感，这一条只在自动测试里跑过。还没做的是 Apple Pencil 的双击切换工具、悬停预览和倾斜。离线打开做了第一批，是可选的：默认页面由电脑上的服务提供，要连着电脑才打得开（已经打开的页面断了网，新写的字会先留在平板上，连回同一个地址后补存）；配好一个 HTTPS 地址以后，平板带着最近开过的 5 本和标了「带着走」的本子，没网也能打开、写、新建页，点「AI」先排队，连上电脑后自动发出去。这一套只在电脑上的 Chromium 里自动测过，iPad 上的 Safari 还没试过；配法见使用手册[「出门也能用（可选）」](inkthink/README.md#出门也能用可选)。

### 跑服务的电脑

| 系统 | 现状 |
|---|---|
| Windows 11 | 作者天天在用。本机手写识别和防火墙脚本只有 Windows 版。 |
| macOS | 支持。作者手边没有 Mac，靠 GitHub 上的 macOS 自动测试（Apple Silicon）：单元测试、真跑一次一步安装 `install.sh`、生成 Antigravity 插件并执行它的钩子、Claude Code 插件的测试。2026 年 12 月第一次跑没有全过，查出的原因已经修了，最新结果看仓库的 Actions 页。iPad 配对、两个插件在真窗口里的样子、防火墙弹窗，还没有人在 Mac 上试过，有问题请报。 |
| Linux | 能用，但不算正式支持。在 WSL 里的 Ubuntu 24.04（Python 3.11）上真跑过一次 `install.sh`，Claude Code 插件那几步用的是一个只记下参数的假 `claude` 命令：九步都走完了，服务能启动。MCP 服务器能应答并列出工具。单元测试跑了 1363 项，没有失败的：跳过 9 处，要的是那台电脑上或公开仓库里没有的东西（比如 Windows 的手写识别、楷体字体）；另有 18 项标着「已知不过」，Windows 上也是这些。没有接过平板和真实的对话。 |

Mac 和 Linux 上和 Windows 不一样的有三处：没有本机手写识别（它只是给 AI 做参考的，没有它 AI 照样直接读图）；导入 Word、PowerPoint 要装 LibreOffice（Mac 上装在「应用程序」里就找得到，Linux 上要让 `soffice` 命令能在终端里直接运行）；安装程序不改防火墙设置，Mac 上开着防火墙时，第一次启动服务系统会问是否允许传入连接，要点「允许」。另外，Claude Code 插件比较文件夹路径时不分大小写，和 Mac 磁盘的默认设置一致；在分大小写的磁盘上，只差大小写的两个文件夹会被当成同一个。

### 接上的 AI

| AI | 用什么接 | 点「AI」之后 | 试到哪一步 |
|---|---|---|---|
| Claude Code（命令行或 VS Code 扩展） | 插件 `inkpad` | 这一页自动进对话 | 作者天天在用。WSL 里的 Claude Code 也能接。 |
| Antigravity 桌面程序（Gemini） | 插件 `inkpad-agents` | 对话自己开始新的一轮 | 在作者两台 Windows 电脑的真实窗口里用过（2026-11-21）；演示视频录的就是它。 |
| Codex（命令行，或桌面程序的「本机 Codex」模式） | MCP 服务器 | 对话空着时会被提醒来取页；没被叫醒时，到对话里说一句「看草稿纸」 | 用真的 Codex 命令行（0.161.0）把最简单的流程跑通过一次（2026-11-17），是在非交互模式下试的。英文视频展示了 iPad 与桌面程序本机模式的自动提醒（2026-12-13，录制时使用本地英文演示设置）。 |
| Gemini CLI、Antigravity 命令行 `agy` | MCP 服务器 | 到对话里说一句「看草稿纸」，或者事先让它等着 | 各把最简单的流程跑通过一次（Gemini CLI 0.68.0，2026-11-17；`agy` 1.5.12，2026-11-19），都是在非交互模式下试的。 |
| 别的支持 MCP 的客户端 | | | 没试过。 |

走 MCP 服务器的这几家还不稳，现在适合尝鲜和帮忙找问题，不适合当主力。用它们要记住一件事：每次打开或重开对话，先说一句「接上草稿纸」。MCP 服务器要等 AI 调过一次草稿纸的工具，才认得出自己在哪个对话里，也才叫得醒它；在那之前交的页会一直显示「排队中」，AI 一调工具才一起送到。

和 Claude Code 插件相比，走 MCP 服务器的几家还少几样：没有电脑上的面板，也没有「新文件」提示（AI 新生成的图和文档不会自动出现在平板上方）；服务要你自己先开，每次打开对话还要先说一句「接上草稿纸」。需要你在平板上回答的那几样（确认字迹的卡片、「覆盖还是另存」、改文件），在这几家上还没试过。Antigravity 插件实际用过的是写、问、看回答这条主路。不管接哪一家，AI 的客户端都要和服务跑在同一台电脑上（WSL 里的 Claude Code 可以接 Windows 上的服务，是唯一的例外）。细节见[详细手册](inkthink/README.md)的「接别的 AI」一节。

## 安装

先准备好：

- 一台电脑，装好 Python 3.10 或更高版本。作者用的是 Windows 11，别的系统见上面的[支持范围](#支持范围)。
- 上表里的一种 AI 客户端，已经登录、能正常用。
- 一台配手写笔、带浏览器的平板，与电脑连在同一个 Wi-Fi 下。出门也能用，见使用手册[「出门也能用（可选）」](inkthink/README.md#出门也能用可选)。

用得上再装的：

- Windows 对应语言的手写包：提交页面时，把本机手写识别的结果一并给 AI 作参考
- Microsoft Office 或 LibreOffice：导入 Word、PowerPoint 时才需要
- Zotero：想从文献库直接导入 PDF 时用

要装的东西有两样：电脑上的服务（接哪家 AI 都要），和把服务接进对话的接口（按你用的 AI 选）。用 Claude Code 的话有一步安装，两样一起装好。

### Claude Code

**一步安装（Windows、macOS）**：克隆本仓库后，Windows 上双击仓库根目录的 `install.bat`；Mac 上在终端里进到仓库文件夹，运行 `sh install.sh`。它会找到 Python、建虚拟环境并安装依赖、安装并配置插件、检查防火墙（Windows 上需要放行时会请你确认一次，Mac 上只告诉你防火墙开没开），最后启动服务并打开配对二维码页。每一步都会显示结果，已经做过的步骤重跑时会自动跳过；只想先看它会做什么、不做实际改动的话，在仓库文件夹里打开命令行，运行 `.\install.bat --dry-run`（Mac 上是 `sh install.sh --dry-run`）。Mac 上没有 3.10 或更新的 Python 时，`install.sh` 用 uv 装一个；电脑上还没有 uv 的话，先问你要不要下载。装好后重开 Claude Code，在你的项目里开一个对话，输入 `/ink`，再去[连上平板](#连上平板)。各步的细节见[详细手册](inkthink/README.md)的「安装」一节。

**手动安装**：

1. 克隆本仓库，在终端里启动一次服务。脚本会自动创建虚拟环境、安装 Python 依赖包，并打开配对二维码页面：

   ```
   cd inkthink
   start.bat
   ```

2. 把插件加进 Claude Code：

   ```
   claude plugin marketplace add <仓库所在路径>\inkpad-plugin
   claude plugin install inkpad@inkthink-local
   ```

3. （可选）让 `/ink` 自动在后台启动服务：在 Claude Code 里输入 `/plugin configure inkpad@inkthink-local`，将 **server_command** 填为

   ```
   <仓库所在路径>\inkthink\.venv\Scripts\python.exe <仓库所在路径>\inkthink\launch.py
   ```

   路径里有空格时请用双引号括起来。如果留空，每次手动运行 `start.bat` 启动即可。

4. 重开 Claude Code，在你的项目里开一个对话，输入 `/ink`。

在 WSL 里的 Claude Code 也能接，装法见[插件说明](inkpad-plugin/inkpad/README.md)的「在 WSL 里用」。

### 别的 AI：先把服务跑起来

克隆本仓库，双击 `inkthink\start.bat`。第一次运行时它会建虚拟环境、安装依赖，然后在一个窗口里运行服务，并在电脑浏览器里打开配对二维码页；关掉这个窗口，服务就停了。Mac、Linux 上照下面「macOS 和 Linux」一节手动的那几行启动服务。根目录的 `install.bat`、`install.sh` 不带参数时是为 Claude Code 准备的，没装 Claude Code 时不要这样用；只用 Antigravity 桌面程序的，可以用下面那一节的一步安装。

服务跑起来以后，照你用的那一家往下做：Antigravity 桌面程序装插件；Codex、Gemini CLI 和 `agy` 接的是 MCP 服务器 `inkthink\mcp_server.py`，配置里的 `<仓库所在路径>` 都要换成仓库文件夹的完整路径。已经装了 Claude Code 插件的，不要把这个 MCP 服务器也加进 Claude Code，两边的工具会重名。

### Antigravity 桌面程序

Windows 上在仓库根目录运行 `install.bat --agy`（Mac 上是 `sh install.sh --agy`）。它会建环境、装依赖，装好并启用插件和它的后台进程，再启动服务、打开配对二维码页。Claude Code 和 Antigravity 都用的，改成 `--client all`，两家一起装。环境已经建好、只想装或更新插件的，在仓库的 `inkthink` 文件夹里运行：

```
.venv\Scripts\python.exe tools\agy_plugin.py install
```

然后重启 Antigravity，在项目的对话里输入 `/ink`，这个对话就接上了；这时服务没开的话，它会替你启动。之后在平板上点「AI」，对话会自己开始新的一轮，把回答写回纸上。`/ink here` 把平板上开着的本子改发到当前对话，`/ink status` 查看现状，`/ink off` 把这个对话从平板的列表里撤下，`/ink stop` 停掉服务。Antigravity 右侧栏里的「草稿纸 ThinkPaper」面板能看到这些状态，也有这几个按钮和配对二维码。

这一步会改你主目录下 `.gemini/config/` 里的全局设置，并把插件放进去；原来的插件和设置先备份到草稿纸自己的状态文件夹（Windows 上是 `%LOCALAPPDATA%\inkpad-agy`）。插件用的是这个仓库里的文件和环境里的 Python，装好以后不要挪动仓库。平板上这个对话标的 AI 名字按 Antigravity 当时用的模型来，认不出的写 Gemini；想固定成一个名字，用上面那行 `agy_plugin.py install` 装，加 `--ai 名字`。卸载时运行 `.venv\Scripts\python.exe tools\agy_plugin.py uninstall`，再重启 Antigravity：插件文件夹删掉，`.gemini` 里不留草稿纸的插件文件和登记，加 `--purge` 连状态文件夹一起删。Antigravity 开着时插件文件夹删不掉，卸载只撤下登记，退出 Antigravity 后再运行一次就删干净了。Mac 和 Linux 上把 `.venv\Scripts\python.exe` 换成 `.venv/bin/python`，另见下面的「macOS 和 Linux」。

### Codex

可以说「用中文连接草稿纸」或 “Connect to ThinkPaper in English.”。Codex 调用 `ink_connect` 时可将 `language` 设为 `zh` 或 `en`，这个对话之后收到的页、工具回话和自动唤醒消息就用这种语言；英文模式还会提示 Codex 用英文回复。省略参数时沿用这个连接上次的选择；从没选过时，按 `config.json` 的 `ai_language`、平板上选的语言、中文的次序定（见下面「语言」）。重启 MCP 进程后需要重新选择。工具说明在 `ink_connect` 之前就装进 Codex 了，只按后面这个次序定。平板界面语言单独设置。

在 `%USERPROFILE%\.codex\config.toml` 里加上：

```toml
[mcp_servers.inkpad]
command = '<仓库所在路径>\inkthink\.venv\Scripts\python.exe'
args = ['<仓库所在路径>\inkthink\mcp_server.py', '--ai', 'Codex']
tool_timeout_sec = 300
```

Windows 上也可以在仓库的 `inkthink` 文件夹里运行 `.venv\Scripts\python.exe tools\codex_setup.py install`，一次加好这段登记（带下面说的免确认那一行），再装一个 `$ink` 技能，之后任何项目文件夹里的 Codex 对话都能发 `$ink` 接上；卸载用同一行把 `install` 换成 `remove`。细节见[详细手册](inkthink/README.md)的「Codex 快速装卸」。

重新打开 Codex，在项目文件夹里开一个对话，先说一句「接上草稿纸」（只输入 `ink` 也行，装了 `$ink` 的发 `$ink`）；每次打开或重开对话都要说一次。平板上选对话的列表里会多出一个标着 `Codex` 的对话，选它，写完点「AI」。

- 按设计，对话空着时 Codex 会收到一句以【草稿纸】开头的提醒，自己来取这一页。这需要 Codex 0.149.0 或更高版本；在 Codex 桌面程序里，要用「本机 Codex」模式开的对话，「ChatGPT Work」模式的对话叫不醒。这个提醒只在桌面程序的本机模式里试过一次，所以平板上方提示它还没来取这一页时，就到对话里说一句「看草稿纸」（或输入 `ink`）。
- Codex 默认每调一次草稿纸的工具都要你点批准。不想每次都点，可以在上面那一段里加一行 `default_tools_approval_mode = "approve"`。加了以后这一组工具都不再问，其中包括导入文档和改文件前的那一步，请想清楚再加。

### Gemini CLI 和 Antigravity 命令行

Gemini CLI：在 `%USERPROFILE%\.gemini\settings.json` 里加上：

```json
{
  "mcpServers": {
    "inkpad": {
      "command": "<仓库所在路径>\\inkthink\\.venv\\Scripts\\python.exe",
      "args": ["<仓库所在路径>\\inkthink\\mcp_server.py", "--ai", "Gemini"],
      "timeout": 300000,
      "trust": false
    }
  }
}
```

Antigravity 命令行 `agy`：运行一次

```
agy mcp add inkpad -- "<仓库所在路径>\inkthink\.venv\Scripts\python.exe" "<仓库所在路径>\inkthink\mcp_server.py" --ai Gemini
```

这两家没有自动提醒。开对话后先说「接上草稿纸」（只输入 `ink` 也行）；在平板上点了「AI」以后，再到对话里说一句「看草稿纸」，或者事先说「等我在草稿纸上写的」让它等着。上面 Gemini CLI 的设置里 `trust` 写的是 `false`，它每调一次草稿纸的工具都会先问你。已经给 Antigravity 桌面程序装了插件的，就不要再加 `agy` 这一条，免得两边抢同一页。

### 连上平板

1. 让平板和电脑连同一个 Wi-Fi（出门也能用，见使用手册[「出门也能用（可选）」](inkthink/README.md#出门也能用可选)）。
2. 找到配对二维码：在电脑浏览器里打开 `http://127.0.0.1:8765/qr`（只能在这台电脑上打开）。在 VS Code 里用 Claude Code 时，`/ink` 打开的面板上直接就有；Antigravity 右侧栏的「草稿纸 ThinkPaper」面板上也有。
3. 用平板的相机扫码，在浏览器里打开。看到一整屏白纸、左上角写着「草稿本」，就连上了。
   - Windows 弹出防火墙提示时请点允许。如果平板连不上，请在管理员 PowerShell 中运行 `powershell -ExecutionPolicy Bypass -File "<仓库所在路径>\inkthink\open-firewall.ps1"`（仅对本地子网开放 8765 端口）。
   - 在 iPad 上可以用 Safari 的「分享 → 添加到主屏幕」，之后从主屏幕图标打开，没有地址栏，整屏都是纸。
4. 写几笔，点「AI」。只接着一个对话时，这一页直接发给它；接着不止一个，平板会先问你这本发往哪个，选一次以后就一直发给它。

### macOS 和 Linux

Mac 上用上面的一步安装 `sh install.sh`。Linux 上也能用同一个脚本；Ubuntu、Debian 上系统自带的 `python3` 常常缺 venv 模块，要先装 `python3-venv`，或者让脚本用 uv 装一个 Python。不用一步安装的话，照下面手动做：

```
cd inkthink
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python launch.py
```

服务会在后台运行；在这台电脑的浏览器里打开 `http://127.0.0.1:8765/qr` 就是配对二维码页，停掉服务用页面上的「停止服务」。系统防火墙要允许局域网里的设备连 8765 端口。

接 AI 这一步在 Windows 以外还没有接过真的对话，下面是照代码推出来的写法：和上面各节相同，只是路径换成 `<仓库所在路径>/inkthink/.venv/bin/python` 和 `<仓库所在路径>/inkthink/mcp_server.py`，设置文件在 `~/.codex/config.toml`、`~/.gemini/settings.json`，Claude Code 插件的 **server_command** 填 `<仓库所在路径>/inkthink/.venv/bin/python <仓库所在路径>/inkthink/launch.py`。Antigravity 插件在 `inkthink` 文件夹里用环境里的 Python 安装：`.venv/bin/python tools/agy_plugin.py install`。插件会记下这个 Python 的完整路径（要 3.10 或更高），`/ink` 替你启动服务时用的是 `.venv/bin/python`；装好以后不要挪动仓库和环境。

## 怎么用

下面照接 Claude Code 时的样子写。接别家时，纸上的写法、问法和看回答的方式相同；还没试过的地方见[支持范围](#支持范围)。

| 页面元素与手势 | 作用 |
|---|---|
| 笔 | 写黑字（日常推导与笔记） |
| 红笔 | 写红字（留给 AI 的问题或要求） |
| 橡皮 | 擦除你的笔迹，也能擦掉 AI 的蓝字 |
| 单指拖动 | 移动纸面。支持防误触：手掌搭在屏幕上不会落墨；停笔后一秒内碰到屏幕的手也不会挪动纸面 |
| 双指捏合 | 缩放页面 |
| 写到纸面边缘 | 空白本子的纸会自动延展：快写到页底时自动往下长；把纸挪开后写在边界外，纸面就会向落笔方向扩展 |
| 工具条左端的把手 | 按住可将右下角的悬浮工具条拖到顺手的位置，位置会自动记住 |
| **AI** | 发送当前页（自 AI 上次查看后动过笔的其他页也会一并发送）。发送后按钮上的字会随进度变化（已发送、排队中、Claude 在看、处理中……；接的是别家，「在看」前面就是那一家的名字），结束后变回「AI」 |
| 左上角的 ☰ 和本子名 | 打开侧边栏：切换本子、新建本子和文件夹、导入文档、管理页面，以及选择当前本子发往哪个对话（也可设为仅保存在本地、不发给 AI） |
| 本子名右边的 ‹ ›、单页/连续图标、加页图标 | 翻页；切换「单页翻页」或「上下连页滚动」（只有一页的本子不显示前两项）；在当前页后插入一张同方向的空白页 |
| 侧边栏最上面的两组开关 | 切换 **连续 / 单页**（上下连页滚动或逐页翻阅）与 **适配宽度 / 整页** 视图 |
| 右下角的「退出全屏」 | 展开顶栏和左侧工具栏；之后点左侧最下方的「全屏」可回到纯纸面模式 |
| 纸上的蓝色圈号 | 点开是 AI 的长回答卡片（浮在纸面上）；可以直接用红笔在卡片上批注、追问 |

页面默认以全屏模式打开：只保留纸面、左上角状态栏（本子名、页码和快捷图标）以及右下角的悬浮工具条。退出全屏后，翻页、「AI」和画笔工具会分布在顶栏和左侧工具栏上。「连续 / 单页」模式由每个本子各自记住；是否全屏则记在当前设备上。

AI 的回应分两层：

1. **红笔写的内容**：逐条处理。
2. **红笔之外的部分**：通读整页，只指出真正的错误和遗漏（没有问题就一条也不写）。它最多在合适的位置补一句点拨，不会替你把内容写完。

简短的回应用蓝字直接写在纸上（短批注、批改符号、公式、示意图）；长回答不上纸，收在红笔问题旁的蓝色圈号里，点开才显示全文。不需要的批注可以用橡皮擦掉，打算采纳的可以在旁边画个星号，想继续追问就用红笔写在纸上或卡片上。这些反馈都会在下一次点「AI」时一并带给 AI。

AI 需要你确认信息才能继续时，平板顶部会落下一张提问卡片：可以直接点选选项，或者用笔写在卡片自带的小纸条上；不想回答就点「忽略」。

每个本子都会记住自己发往哪个对话。想在某个项目里用，就在那个项目的文件夹里开一个对话、接上草稿纸（Claude Code 和 Antigravity 里输入 `/ink`，Codex 和 Gemini CLI 里说「接上草稿纸」），然后在侧边栏里选一次这个对话就行。

### 语言

平板页面和配对页默认跟随浏览器语言：浏览器是中文就显示中文，否则显示英文。想手动切换的话，点侧边栏最下方的「中文 / English」，或者在网址末尾加上 `?lang=zh`、`?lang=en`，当前设备会记住你的选择。你用什么语言写，AI 就用什么语言回在纸上。

送给 AI 读的话（规则、工具说明、交上去的页、工具回话）也有中文和英文两套，按这个次序定，前面的说了算：这个对话自己说了的（Claude Code 里 `/ink en`、`/ink zh`；Codex 见上面）；`inkthink/config.json` 里的 `"ai_language": "en"` 或 `"zh"`；平板上选的语言；都没有就用中文。每页的消息按交上去那一刻的语言；规则在对话第一次接上时定下，工具说明在 AI 启动时定下，之后平板换语言它们不跟着变，开一个新对话就跟上。详见[使用手册](inkthink/README.md)的「设置和语言」。

## 安全

使用前请先读完这一节。

- 默认服务在局域网内监听，走的是明文 HTTP。同一个 Wi-Fi 下如果有别人抓包，能看到你的笔迹。可选：配上证书后另开一个 HTTPS 端口，出门也能用，见使用手册[「出门也能用（可选）」](inkthink/README.md#出门也能用可选)。不要把服务直接挂到公网上，也不要在电脑上套 nginx 这类转发程序。
- 身份验证靠配对链接里的访问码。平板首次打开链接时，会用访问码换取一个仅限该设备使用的令牌。
- **请把访问码当成密码保管，截图和录屏时注意避开。** 别人一旦拿到访问码，就能查看你的本子、浏览已连接对话所在的文件夹，还能往你接上的 AI 对话里发消息，而那个对话有权限改文件、跑命令。
- 请只在受信任的网络中使用，不用时停掉服务：在二维码页上点「停止服务」，或者在 Claude Code、Antigravity 的对话里输入 `/ink stop`。如果只想在电脑本机访问，可以在 `inkthink/config.json` 里加上 `"host": "127.0.0.1"`（可从 `config.example.json` 复制一份修改）。
- 已配对的设备列在电脑端的 `http://127.0.0.1:8765/qr` 页面上，在那里可以随时断开某台设备或重置访问码。

所有本子都保存在你自己的电脑上：笔迹在 `inkthink/data/`，导入的文档在 `inkthink/books/`。页面图像只会作为你自己那个对话的内容，发给那个 AI 的提供方：接 Claude Code 是 Anthropic，接 Codex 是 OpenAI，接 Antigravity 或 Gemini CLI 是 Google。

ThinkPaper 不做任何统计和上报。前端页面不从互联网加载任何内容；本地服务只与你的平板、以及同一台电脑上的程序（你接上的 AI 客户端，用到的话还有 Zotero）通信。

## 局限

- **部分界面只有中文。** 平板页面和配对页支持中英文。目前还只有中文的地方包括：插件在对话里的提示（`/ink` 的输出和面板）、每次提交时放进对话的那段文字、给 AI 的规则说明，以及详细手册。
- **手写识别还不可靠，而且还没在日常字迹上测过。** 现有的唯一一次测试用的是 43 组人工核对过的真实手写样本（共 228 个汉字）。这批样本偏难，其中 27 组是 Claude 当时拿不准、弹卡片问过的。在这批样本上，Claude 单独认字的字符错误率是 0.44，加上两种本地识别做参考后降到 0.30（2026-11-02 测试）。其中一种本地识别后来因为太慢，不再随页面一起发，现在只附 Windows 手写识别的结果；这个配置没有重测，别家 AI 认字的准确率也没有测过。日常字迹上的错误率应该更低，但还没有正式测过。目前公式和下标的识别最弱。虽然规则要求 AI 在图里看得清时以图为准，只在字迹本身认不准、又影响意思时才问，平板上也有卡片让你改正认错的字，但认错字的情况还是会有。
- **响应不快。** 每次点「AI」，背后都要在对话里跑完一整轮。2026 年 11 月作者自己发出去并收到写回的有 85 次（接的几家 AI 混在一起算）：从页面排进队列到服务收到第一次写回，中位数约 36 秒，最慢的十分之一超过 2 分 20 秒；没收到写回的不在这 85 次里。对话正忙时，这一页要排在当前这一轮后面。
- **真机测试较少。** 大部分功能靠无头浏览器跑自动测试，在真实平板上手动测过的场景少得多；这些测试用的是 Edge 和 Chrome，不是 Safari。
- **日常用过的搭配只有一种。** Windows 以外的系统、iPad 以外的写字设备、Claude Code 以外的 AI，试到了哪一步都写在[支持范围](#支持范围)里，没写的就是没试过。
- **依赖各家客户端还在变的接口。** Claude Code 插件用的是它早期的插件接口；Antigravity 的插件和 Codex 的自动提醒，靠的也是这两个客户端现在的做法。客户端更新后，这边都可能要跟着改。

## 接下来

- 把接 AI 的三种接口收成一套，给 AI 的工具说明只留一份，把 Claude Code 以外的几家做稳。
- 按真实页面对照实验（2026 年 12 月做了第一次）的结论，改随页面交给 AI 的内容：有依据没用的才拿掉。
- 缩短从点「AI」到第一笔蓝字的等待。初步测下来，大头在模型读图和思考，不在传输。
- 只带平板出门也能用：可选的 HTTPS 和离线打开做了第一批（见使用手册[「出门也能用（可选）」](inkthink/README.md#出门也能用可选)）。还没做的：平板和电脑共用一套处理纸面的代码；家里电脑那头出了问题时，平板上看得出卡在哪一步；要改存盘格式的那部分。

## 测试

进入 `inkthink` 文件夹执行（Mac、Linux 上把 `.venv\Scripts\python.exe` 换成 `.venv/bin/python`）：

```
.venv\Scripts\python.exe -m unittest discover -s tests
node --test tests/test_answer_tiers.mjs tests/test_brush.mjs tests/test_gesture.mjs tests/test_lasso.mjs tests/test_paragraphs.mjs tests/test_straight.mjs tests/test_turn.mjs
node tests/run_browser.mjs <一个空的临时文件夹>
claude plugin test ..\inkpad-plugin\inkpad
```

单元测试也可以分几路同时跑：`.venv\Scripts\python.exe tests/run_unit.py`。结果和上面第一条一样（同样的项数，最后一行同样是 `OK` 或 `FAILED`），快得多；默认按电脑的核数同时跑几个（最多 6 个），想改就加 `--jobs <个数>`；只跑某几个测试文件就把文件名写在后面（比如 `tests/run_unit.py test_server test_pages`）。卡住的测试超过 600 秒会被停掉、记成出错，要改就加 `--timeout <秒数>`。同一台电脑上同时在跑的单元测试、浏览器测试（比如两个文件夹各跑一份）共用一份「同时跑几个」的名额（默认也是按核数、最多 6 个，环境变量 `INK_TEST_SLOTS` 可以改；同时跑的几份要设成一样，设得小的那份会一直抢不到名额，要等设得大的那份差不多跑完），名额满了就等别人空出来，不会把电脑挤爆。

浏览器测试都在 `tests/browser/` 里。每个脚本各自在独立端口上用临时数据目录启动服务，用无头模式的 Microsoft Edge 来跑（找不到就用 Chrome，也可以用环境变量 `INK_BROWSER` 指定）；只要有一项检查没过，这个脚本就以 `1` 退出。`run_browser.mjs` 会把它们全跑一遍，有一个没过，整次运行也以 `1` 退出；标着「已知不过」的项会单独列出，不算失败。只想跑名字里带某个词的测试，就在命令后面加 `--only <词>`。它默认按电脑的核数同时跑几个（最多 6 个），想改就加 `--jobs <个数>`；只跑某几个文件就加 `--files a.mjs,b.mjs`；每个测试最多跑 300 秒，超时的连同它起的服务和浏览器一起停掉、记成没过，要改就加 `--timeout <秒数>`。

推到 GitHub 上以后，`.github/workflows/tests.yml` 会在 Windows、macOS、Linux 上各跑一遍单元测试，并在 macOS、Linux 上真跑一次 `install.sh`、生成 Antigravity 插件并执行它的钩子、跑 Claude Code 插件的测试。浏览器测试不在里面。

## 反馈

问题和建议请在 GitHub 上提 issue。用 Mac、Apple Pencil、安卓平板，或者上面没列出的 AI 客户端试过的结果，不管成没成，都特别有用。

## 更多说明

详细手册见 [`inkthink/README.md`](inkthink/README.md)。

## 许可证

MIT，详见 [LICENSE](LICENSE)。

随仓库附带的第三方文件保留各自的许可证：[KaTeX](inkthink/static/katex/LICENSE)（MIT）和小赖手写字体（SIL Open Font License 1.1，见 [`inkthink/static/fonts/OFL.txt`](inkthink/static/fonts/OFL.txt)）。

依赖的 PyMuPDF 采用 GNU AGPL 3.0 或 Artifex 商业许可（二选一），由安装时从 PyPI 下载，不随本仓库附带。

ThinkPaper 是独立的个人项目，与 Anthropic 没有任何关联，也未获得其官方认可。Claude 和 Claude Code 是 Anthropic 的商标。
