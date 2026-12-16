# ThinkPaper 草稿纸

**中文** · [English](README.en.md)

**在 iPad 上手写，电脑上的 AI 读这一页，把回答写回同一张纸。**

[快速开始](#快速开始) · [支持范围](#支持范围) · [详细手册](inkthink/README.md)

<p align="center"><a href="assets/thinkpaper-codex.mp4"><img src="assets/thinkpaper-codex.gif" width="620" alt="iPad 上手写弹簧方程；电脑上的 Codex 找到漏写的负号，用蓝字写回原页。"></a></p>

[看 Codex 演示（25 秒）](assets/thinkpaper-codex.mp4) · [看 Antigravity 演示（1 分钟）](assets/demo.mp4) · [看真实使用截图](assets/demo.png)

用**黑笔**写自己的推导，用**红笔**圈出问题，点 **AI**。原来的 AI 会话带着项目上下文读这页，再用**蓝字**在原位置批注、排公式或画小图。长回复可以点编号展开，不用挤满纸面。适合公式推导、画草图，也可以导入 PDF、Word 或 PowerPoint 后直接在文档上写。

## 快速开始

需要一台电脑和一个已安装、已登录的 AI 客户端；平板和电脑用同一可信 Wi-Fi。没有平板也可以先用电脑浏览器和鼠标试用。先下载仓库并解压，或者用 Git：

```sh
git clone https://github.com/Javen-Lee-98/thinkpaper.git
cd thinkpaper
```

在仓库根目录运行对应命令。Windows 用 PowerShell，macOS / Linux 用终端。

| 你在用 | Windows | macOS / Linux | 新对话里输入 |
| --- | --- | --- | --- |
| **Claude Code** | `.\install.bat` | `sh install.sh` | `/ink` |
| **Antigravity 桌面版** | `.\install.bat --agy` | `sh install.sh --agy` | `/ink` |
| **Codex CLI** | `.\install.bat --client codex` | `sh install.sh --client codex` | `$ink` 或「接上草稿纸」 |

1. **配对。** 用平板扫服务页上的配对二维码。没自动打开时，按安装输出启动服务或打开配对页。
2. **选会话。** 安装后重开客户端，在项目里开一个会话，输入上表的命令。在平板上选中该会话。
3. **试一页。** 用红笔写个问题，点 **AI**。如果 Codex 没有自动取页，在 Codex 里说「看草稿纸」。看到蓝字回到原页，就跑通了。

## Codex

先按 [Codex CLI 官方说明](https://developers.openai.com/codex/cli) 安装和登录，再运行上面的 ThinkPaper 安装命令。安装会为 Codex 登记 ThinkPaper 的 MCP 工具；**不会替你登录，也不会关闭工具审批**。打开或重开对话后先接入一次。若 Codex 询问是否允许调用工具，查看请求后决定。

日常使用先以**手动取页**为准：平板点 **AI** → 在同一 Codex 会话说「看草稿纸」→ 看回答写回原页。自动唤醒取决于客户端和会话模式；不要把本机演示当作云端 ChatGPT Work 会话也能自动唤醒的保证。

安装登记引用当前仓库的绝对路径。要移动仓库，请先按[手册](inkthink/README.md)撤下旧登记，再从新路径安装。

## 支持范围

| 组合 | 已知状态 |
| --- | --- |
| **iPad Safari + Windows 11 + Claude Code** | 作者日常使用，接入最完整。 |
| **Antigravity 桌面版** | 已在 Windows 实际跑通；一分钟演示用的是 Antigravity 里的 Gemini。 |
| **Codex** | 有本机同页回写演示；CLI 可用 MCP 接入，建议先走手动取页。 |
| **macOS / Linux** | 有脚本和自动化测试；这不等于已在每个平台验证 iPad 配对和原生客户端操作。 |
| **Gemini CLI / 其他 MCP 客户端** | 实验性手动接入，见[详细手册](inkthink/README.md)。 |

## 数据、网络与反馈

笔记保存在运行 ThinkPaper 的电脑上。ThinkPaper 不直接调用模型 API；你提交的页面走所连接客户端的服务、账号和额度。默认是局域网 HTTP，只在可信网络使用，不要把端口直接暴露到公网。可选 HTTPS 与离线笔记请看[手册](inkthink/README.md)；离线时 AI 请求要等恢复连接后发送。Word / PowerPoint 导入需要 Microsoft Office 或 LibreOffice。

遇到问题，欢迎提 [Issue](https://github.com/Javen-Lee-98/thinkpaper/issues)：带上系统、AI 客户端和版本，以及卡在启动、配对、取页还是回写。不用贴私人笔记或密钥。

[实现设计](DESIGN.md) · [自动化测试](https://github.com/Javen-Lee-98/thinkpaper/actions) · [MIT 许可证](LICENSE)
