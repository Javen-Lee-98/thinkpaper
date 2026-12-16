# ThinkPaper

[中文](README.md) · **English**

**Write on your iPad. Your AI reads the page from your computer and answers on the same sheet.**

[Quick start](#quick-start) · [Compatibility](#compatibility) · [Detailed manual (Chinese)](inkthink/README.md)

<p align="center"><a href="assets/thinkpaper-codex.mp4"><img src="assets/thinkpaper-codex.gif" width="620" alt="Codex spots a missing minus sign in an equation handwritten on an iPad and writes the correction in blue on the same page."></a></p>

[Codex demo (25 seconds)](assets/thinkpaper-codex.mp4) · [Antigravity demo (1 minute)](assets/demo.mp4) · [Sample notebook page](assets/demo.png)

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
3. **Try one page.** Write a question in red and tap **AI**. If Codex doesn't fetch the page on its own, say “Read my ThinkPaper page” in the Codex session. Look for a blue reply on the original page.

## Codex

Install and sign in to the [Codex CLI](https://developers.openai.com/codex/cli) first, then run the ThinkPaper installer above. It registers the ThinkPaper MCP tools; **it does not sign you in or disable tool approvals**. Connect once each time you open or reopen a session. If Codex asks to run a tool, review the request before approving it.

Start with **manual retrieval**: tap **AI** on the tablet, ask Codex to read the pending ThinkPaper page, and look for the reply on that page. Automatic wake depends on the client and session mode. The local demonstration isn't a guarantee that a cloud-hosted ChatGPT Work session can be woken automatically.

The MCP entry points to this checkout. Before moving it, remove the old entry as described in the [manual](inkthink/README.md), then install from its new location.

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
