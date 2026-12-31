# ThinkPaper

[中文](README.md) · **English**

**Write on your iPad. Your AI reads the page from your computer and answers on the same sheet.**

**Latest demo: Codex (25 seconds)**

<p align="center"><a href="assets/thinkpaper-codex.mp4"><img src="assets/thinkpaper-codex.gif" width="620" alt="Codex marks a missing minus sign in blue on the original handwritten iPad page."></a></p>

[Play Codex demo](assets/thinkpaper-codex.mp4) · [Antigravity demo (1 minute)](assets/demo.mp4) · [Claude Code sample page](assets/demo.png)

[Quick start](#quick-start) · [Connecting your client](#connecting-your-client) · [Compatibility](#compatibility) · [Detailed manual (Chinese)](inkthink/README.md)

Write your own work in **black**, mark questions in **red**, and tap **AI**. The AI session you already use reads the page with its project context and writes back in **blue**. It can mark a step, typeset a formula, or sketch a small diagram. Longer replies open from a numbered badge. Use a blank notebook for derivations and sketches, or write directly on an imported PDF, Word document, or PowerPoint deck.

## Quick start

You need a computer and an AI client you're already signed in to. Put the tablet and computer on the same trusted Wi-Fi network. No tablet? Try a desktop browser and mouse first. Download and extract the repository, or use Git:

```sh
git clone https://github.com/Javen-Lee-98/thinkpaper.git
cd thinkpaper
```

From the repository root, run the command for your client in PowerShell on Windows or a terminal on macOS / Linux.

| Client | Windows | macOS / Linux | In a new AI session |
| --- | --- | --- | --- |
| **Claude Code** | `.\install.bat` | `sh install.sh` | `/ink` |
| **Antigravity desktop** | `.\install.bat --agy` | `sh install.sh --agy` | `/ink` |
| **Codex CLI** | `.\install.bat --client codex` | `sh install.sh --client codex` | `$ink` or “Connect to ThinkPaper” |

1. **Pair.** On your tablet, scan the pairing QR code shown by the service. If the pairing page does not open, follow the installer output to start the service or open the page.
2. **Connect.** Reopen your AI client after installation, open a session in your project, and enter the command from the table. Select that session on the tablet.
3. **Try one page.** Write a question in red and tap **AI**. If the page stays queued, check the instructions for your client below. Look for a blue reply on the original page.

## Connecting your client

- **Claude Code:** The installer registers and configures the ThinkPaper plugin. Run `/ink` in your project session; tapping **AI** on the tablet sends the page to that session. If `/ink` is missing, reopen Claude Code or run “Developer: Reload Window” in VS Code.
- **Antigravity desktop:** The installer enables the plugin and its background bridge. Reopen the app and run `/ink`; tapping **AI** starts a new turn. The **ThinkPaper** sidebar shows status and the pairing code. This workflow is not for the `agy` CLI.
- **Codex CLI:** The installer registers the ThinkPaper MCP tools and the `$ink` skill without bypassing tool approvals. Send `$ink` when you open or reopen a session. If tapping **AI** doesn't fetch the page, say “Read my ThinkPaper page” in that same session. The local auto-wake workflow does not apply to cloud-hosted ChatGPT Work sessions.

**Before moving the checkout**, remove the old integration as described in the [manual](inkthink/README.md), then install from the new location.

## Compatibility

| Setup | What has been tried |
| --- | --- |
| **iPad Safari + Windows 11 + Claude Code** | The author's daily setup and the most complete integration. |
| **Antigravity desktop** | Used on Windows. The one-minute video uses Gemini in Antigravity. |
| **Codex** | Local same-page writeback is shown in the demo. MCP is available in the CLI; start with manual retrieval. |
| **macOS / Linux** | Install scripts and automated checks are available. Those checks do not establish physical iPad pairing or native-client behavior on every platform. |
| **Gemini CLI / other MCP clients** | Experimental manual integrations; see the [manual](inkthink/README.md). |

## Data, network, and feedback

Notebooks are stored on the computer running ThinkPaper. ThinkPaper doesn't call a model API itself; submitted pages go through the service, sign-in, and quota of your connected AI client. The local default is plain HTTP. Use a trusted network and don't expose the port directly to the internet. The [manual](inkthink/README.md) covers optional HTTPS and offline notebooks. AI requests made offline wait for a connection. Word and PowerPoint imports require Microsoft Office or LibreOffice.

If something goes wrong, open an [issue](https://github.com/Javen-Lee-98/thinkpaper/issues) with your OS, client and version, and the first step that failed: startup, pairing, retrieval, or writeback. No private notes or credentials needed.

[Design notes](DESIGN.md) · [Automated checks](https://github.com/Javen-Lee-98/thinkpaper/actions) · [MIT license](LICENSE)

ThinkPaper is an independent personal project. It is not affiliated with or endorsed by any AI company. Product names and trademarks belong to their respective owners.
