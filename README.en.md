# ThinkPaper

[中文](README.md) | **English**

A tablet scratchpad for handwriting, wired to the AI coding session already running on your computer: write on the page, ask on the page, and get the answer on the page.

**A tablet and stylus, used like pen and paper, instead of keyboard and mouse for an agent harness.** The model, the tools and the project files all come from the session you already use; ThinkPaper replaces the input and output layer. [Claude Code](https://claude.com/claude-code) has the most complete integration. Gemini in the Antigravity desktop app, Codex and Gemini CLI can be connected too; those are experimental, and [What it runs on](#what-it-runs-on) lists what has been tried with each.

Write in black for your own work, and switch to red when you want the AI's help. Tap **AI** to send the page to the session you chose for that notebook. The AI reads the ink directly and answers on the page in blue: correction marks on your strokes, short notes beside your writing, typeset formulas, and small sketches. Longer answers stay off the page: a numbered badge appears next to your question in red, and tapping it opens the answer on a card floating over the page. On your computer, the session only gets a one-line note.

### One Codex conversation, two screens

[**Watch the 25-second demo**](assets/thinkpaper-codex.mp4) · [Download the MP4](https://raw.githubusercontent.com/Javen-Lee-98/thinkpaper/main/assets/thinkpaper-codex.mp4)

<p align="center"><a href="assets/thinkpaper-codex.mp4"><img src="assets/thinkpaper-codex.gif" width="440" alt="Watch ThinkPaper and Codex together. Codex spots a missing minus sign and writes the correction in blue beside the handwritten equations."></a></p>

Write a spring equation on the iPad and tap **AI**. Codex marks the missing minus sign. Ask for a picture in red, and the same session sketches the motion on the page. Both screens run continuously at 7.5× speed, with a magnified detail below and a brief hold at the end. This recording used a local English demo setup.

[Watch the one-minute Gemini demo in Antigravity (Chinese captions)](assets/demo.mp4)

![A handwritten page: notes in black, questions in red, and Claude's blue notes written beside them](assets/demo.png)

*The top half of a page from real use, written in Chinese. Black is my notes on the project; red is what I wrote to Claude, both questions and replies; blue is what Claude wrote back on the page. The circled ① beside a red question opens a longer answer.*

> **Status: work in progress.** The project started in late October 2026, and both the interface and this README will keep changing. Only one combination is in daily use: a Windows 11 computer, an iPad with a third-party stylus, and Claude Code. See [What it runs on](#what-it-runs-on) for what has been tried with other combinations, and read [Limitations](#limitations) before you spend time on it.

## Why a pen

Working with an AI usually starts with typing. ThinkPaper drops the text box, for the kinds of work that suit a pen better than a keyboard:

- **Derivations and formulas.** Write the steps as you would on paper. The AI marks the step that is wrong and explains why.
- **Diagrams and half-formed ideas.** Draw them, and circle the part you are unsure of in red.
- **Notes while reading a document.** Import a PDF, Word file or PowerPoint deck, write on its pages, and ask questions in red.

The AI receives more than a screenshot of your notes:

- **The page image**, with the region you are asking about enlarged;
- **The writing process**: which strokes came first, where you paused, and what you erased and rewrote;
- **What each colour means**: black is your work, red is addressed to the AI, and blue is what the AI wrote earlier;
- **The project context**: the page arrives as a message in your session, so the AI has the conversation so far and can check your page against the files in your project.

ThinkPaper is meant to help you think with a pen. Blank pages and imported documents work the same way: a PDF, a Word file or a PowerPoint deck becomes a notebook you can write on, and you take notes, work things through and ask questions as you would on a blank page. When an imported document needs to be edited, the AI first asks on the tablet whether to overwrite the original or save a copy, and it keeps a backup so that you can revert the change from the tablet. So far this has only been used in practice with Claude Code.

## How it works

```mermaid
flowchart LR
    T["Tablet browser<br>pen, red pen, eraser, AI"] -- "strokes over Wi-Fi" --> S["Local server<br>inkthink/server.py"]
    S -- "page image + writing process" --> B["Connector<br>a plugin, or the MCP server"]
    B --> C["Your AI session<br>with your project files"]
    C -- "marks, notes, formulas" --> B
    B --> S
    S -- "blue ink on the page" --> T
```

- `inkthink/` is a small local web server and the web page the tablet opens. It stores notebooks on your machine and relays data between the tablet and your sessions.
- Three connectors link the server to a session; pick the one for your assistant:
  - `inkpad-plugin/inkpad` is a Claude Code plugin. It delivers each submitted page to the session as a message, gives Claude the tools to write back onto the page, and adds the `/ink` command.
  - `inkpad-plugin/inkpad-agents` is a plugin for the Antigravity desktop app that does the same job.
  - `inkthink/mcp_server.py` is a small MCP server for command-line agents such as Codex and Gemini CLI. It exposes the same set of tools as the Claude Code plugin, plus two more: one to connect a session and one to fetch pages.

ThinkPaper makes no model API calls of its own and needs no API key from you. Every page goes through the session you connected, using your existing login and quota for that assistant.

The folder names, the plugin marketplace name, and a few identifiers still use the project's working name, InkThink (the plugin itself is called `inkpad`).

## What it runs on

A ThinkPaper setup has three parts: the device you write on, the computer that runs the server, and the assistant you connect.

### The device you write on

| Device | Where it stands |
|---|---|
| iPad + stylus + Safari | In daily use by the author. The interface was tuned for it. The author's pen is a third-party stylus, not an Apple Pencil, and it does not report pressure. |
| Apple Pencil | Not tried. |
| A desktop browser with a mouse | Works, and is fine for a first look. The automated tests also run in Edge or Chrome on a computer, but they simulate an iPad in portrait with a pen, not a mouse. |
| iPhone, Android tablets, other browsers | Not tried. The page has no layout for a phone-sized screen. |

On an iPad, a resting palm does not draw, and two-finger zoom and one-finger panning are handled by the page instead of triggering Safari's own page zoom. You can also add the page to the Home Screen and open it full screen like an app (see [Pair the tablet](#pair-the-tablet)). If the pen reports pressure, pressure sets the stroke width; the author's pen does not, so this has only run in the automated tests. Still missing are the Apple Pencil extras: double-tap to switch tools, hover preview and tilt. Opening the page offline has a first, optional version. By default the page is served from your computer, so it only opens while the computer is reachable (if the network drops while a page is open, new strokes stay on the tablet and are saved once it reconnects at the same address). Once you set up an HTTPS address, the tablet keeps the five most recently opened notebooks, plus any you mark "Keep offline", so it can open them, write and add pages without a network; tapping AI queues the page, and it is sent once the tablet reconnects to the computer. This has only been tested automatically in Chromium on a computer, not yet in Safari on an iPad. Setup is in the 出门也能用（可选） ("away access, optional") section of the [manual](inkthink/README.md#出门也能用可选), which is in Chinese.

### The computer that runs the server

| System | Where it stands |
|---|---|
| Windows 11 | In daily use by the author. Local handwriting recognition and the firewall script exist for Windows only. |
| macOS | Supported. The author has no Mac and relies on GitHub's macOS runner (Apple Silicon): the unit tests, a real run of the one-step `install.sh`, generating the Antigravity plugin and running its hooks, and the Claude Code plugin's tests. The first run, in December 2026, did not fully pass; the causes found have been fixed, and the latest results are on the repository's Actions page. Pairing an iPad, both plugins in a real window, and the firewall prompt have not been tried on a Mac by anyone; please report problems. |
| Linux | Works, but is not officially supported. On Ubuntu 24.04 under WSL (Python 3.11), `install.sh` ran for real once, with a fake `claude` command that only records its arguments for the Claude Code steps: all nine steps ran and the server started. The MCP server answers and lists its tools. Of the 1363 unit tests run, none fail: 9 skips are for things that machine or the public repository lacks, such as Windows handwriting recognition or a Kaiti font, and 18 tests are marked as known failures, the same ones as on Windows. No tablet and no real session were connected. |

On a Mac and on Linux, three things differ from Windows: there is no local handwriting recognition (it is only a hint for the AI, which reads the image directly without it); importing Word and PowerPoint files needs LibreOffice (on a Mac it is found in Applications; on Linux make sure `soffice` is on your PATH); and the installer does not change firewall settings: if the firewall is on, macOS asks the first time the server starts whether to allow incoming connections, and you need to click Allow. Also, the Claude Code plugin compares folder paths without regard to letter case, which matches a Mac's default disk format; on a case-sensitive disk, two folders whose names differ only in case are treated as the same folder.

### The assistant you connect

| Assistant | Connector | After you tap AI | How far it has been tried |
|---|---|---|---|
| Claude Code (CLI or VS Code extension) | The `inkpad` plugin | The page is delivered to the session automatically | In daily use by the author. Claude Code under WSL can be connected too. |
| Antigravity desktop app (Gemini) | The `inkpad-agents` plugin | The session starts a new turn on its own | Used in the actual desktop app on the author's two Windows computers (2026-11-21). The Chinese-captioned demo uses this integration. |
| Codex (CLI, or the desktop app in local mode) | The MCP server | An idle session is nudged to fetch the page; if the nudge does not get through, type `ink` in the session | The simplest case ran end to end once with the real Codex CLI (0.161.0, 2026-11-17), in a non-interactive run. The English demo shows automatic notifications in a local desktop session with an iPad (2026-12-13). |
| Gemini CLI, the Antigravity CLI `agy` | The MCP server | Type `ink` in the session, or tell it beforehand to wait for a page | The simplest case ran end to end once with each (Gemini CLI 0.68.0 on 2026-11-17, `agy` 1.5.12 on 2026-11-19), in non-interactive runs only. |
| Other MCP clients | | | Not tried. |

The assistants that go through the MCP server are not solid yet; for now they are for trying things out and finding problems, not for daily work. There is one thing to remember with them: type `ink` each time you open or reopen a session. The MCP server cannot tell which session it belongs to, and cannot nudge it, until the AI has called a ThinkPaper tool once; pages submitted before that stay at "Queued" and are all delivered as soon as the AI calls a tool.

Compared with the Claude Code plugin, the assistants that go through the MCP server lack a few things: there is no panel on the computer and no "new file" notice (pictures and documents the AI creates do not show up at the top of the tablet on their own); you start the server yourself, and you type `ink` each time you open a session. The things that need your answer on the tablet (the card that confirms a reading, the overwrite-or-copy question, changing files) have not been tried with them. With the Antigravity plugin, what has been used for real is the main path: writing, asking and reading answers. Whichever assistant you use, its client has to run on the same computer as the server (the one exception is Claude Code under WSL, which can connect to the server on the Windows side). Details are in the 接别的 AI ("connecting other assistants") section of the [manual](inkthink/README.md), which is in Chinese.

## Install

Have these ready:

- A computer with Python 3.10 or later. The author uses Windows 11; for other systems see [What it runs on](#what-it-runs-on).
- One of the assistants in the table above, signed in and working.
- A tablet with a pen and a browser, on the same Wi-Fi network as the computer. To use it away from home as well, see the 出门也能用（可选） ("away access, optional") section of the [manual](inkthink/README.md#出门也能用可选).

Optional:

- The Windows handwriting pack for your language: gives the AI a local recognition result as a hint when you submit a page.
- Microsoft Office or LibreOffice: needed only for importing Word and PowerPoint files.
- Zotero: for importing PDFs straight from your library.

There are two things to install: the server on your computer (needed whichever assistant you use) and the connector that links it to a session (which one depends on your assistant). For Claude Code, a one-step installer does both.

### Claude Code

**One-step install (Windows, macOS):** clone this repository. On Windows, double-click `install.bat` in its root folder; on a Mac, open a terminal in the repository folder and run `sh install.sh`. It finds Python, creates a virtual environment and installs the dependencies, installs and configures the plugin, checks the firewall (on Windows it asks once for approval if a rule is needed; on a Mac it only tells you whether the firewall is on), then starts the server and opens the pairing QR page. Each step reports its result, and steps already done are skipped when you run it again; to see what it would do without changing anything, run `.\install.bat --dry-run` from a terminal in the repository folder (on a Mac, `sh install.sh --dry-run`). If a Mac has no Python 3.10 or later, `install.sh` installs one with uv; if uv is not there yet, it asks before downloading it. When it is done, restart Claude Code, open a session in your project, run `/ink`, and go on to [Pair the tablet](#pair-the-tablet). Details are in the Install (安装) section of the [manual](inkthink/README.md), which is in Chinese.

**Manual install:**

1. Clone this repository and start the server once from a terminal. This creates a virtual environment, installs the Python packages, and opens the pairing page:

   ```
   cd inkthink
   start.bat
   ```

2. Add the plugin to Claude Code:

   ```
   claude plugin marketplace add <path-to-this-repo>\inkpad-plugin
   claude plugin install inkpad@inkthink-local
   ```

3. Optional: to let `/ink` start the server in the background for you, run `/plugin configure inkpad@inkthink-local` in Claude Code and set **server_command** to:

   ```
   <path-to-this-repo>\inkthink\.venv\Scripts\python.exe <path-to-this-repo>\inkthink\launch.py
   ```

   Put a path that contains spaces in double quotes. If you leave this empty, start the server yourself with `start.bat`.

4. Restart Claude Code, open a session in the project you want to work on, and run `/ink`.

Claude Code under WSL can be connected as well; see 在 WSL 里用 ("using it under WSL") in the [plugin's README](inkpad-plugin/inkpad/README.md), in Chinese.

### Other assistants: start the server first

Clone this repository and double-click `inkthink\start.bat`. On its first run it creates a virtual environment and installs the dependencies; then it runs the server in a window and opens the pairing QR page in your computer's browser. Closing that window stops the server. On a Mac or on Linux, start the server with the manual lines in "macOS and Linux" below. Run without options, the `install.bat` and `install.sh` in the root folder are made for Claude Code; do not run them that way if you do not have Claude Code. If you only use the Antigravity desktop app, use the one-step install in the next section.

Once the server is running, go to the section for your assistant: the Antigravity desktop app gets a plugin, while Codex, Gemini CLI and `agy` connect through the MCP server, `inkthink\mcp_server.py`. In their settings, replace `<path-to-this-repo>` with the full path of the repository folder. If you already use the Claude Code plugin, do not add this MCP server to Claude Code as well, or the two sets of tool names will clash.

### Antigravity desktop app

On Windows, run `install.bat --agy` in the repository's root folder (on a Mac, `sh install.sh --agy`). It creates the environment, installs the dependencies, installs and enables the plugin and its background process, then starts the server and opens the pairing QR page. If you use both Claude Code and Antigravity, use `--client all` to set up both. If the environment already exists and you only want to install or update the plugin, run this in the repository's `inkthink` folder:

```
.venv\Scripts\python.exe tools\agy_plugin.py install
```

Then restart Antigravity and type `/ink` in a session in your project; that session is now connected, and if the server is not running, `/ink` starts it. From then on, tapping **AI** on the tablet starts a new turn in the session on its own, and the answer is written back onto the page. `/ink here` switches the notebook open on the tablet to the current session, `/ink status` shows the current status, `/ink off` removes this session from the tablet's list, and `/ink stop` stops the server. The ThinkPaper panel in Antigravity's right sidebar shows the same status and has the same buttons and the pairing QR code.

The installer changes global settings under `.gemini/config/` in your home folder and puts the plugin there; the previous plugin and settings are first backed up to ThinkPaper's own state folder (`%LOCALAPPDATA%\inkpad-agy` on Windows). The plugin uses the files in this repository and the Python in its environment, so do not move the repository afterwards. On the tablet the session is labelled after the model Antigravity is using at the time (Gemini, Claude and so on), or Gemini if it cannot tell; to always show one name, install with the `agy_plugin.py install` line above and add `--ai <name>`. To uninstall, run `.venv\Scripts\python.exe tools\agy_plugin.py uninstall` and restart Antigravity: the plugin folder is deleted and no ThinkPaper plugin files or registrations are left under `.gemini`; add `--purge` to delete the state folder too. While Antigravity is running, the plugin folder cannot be deleted, so the uninstaller only removes the registration; quit Antigravity and run it again to finish. On a Mac or Linux, replace `.venv\Scripts\python.exe` with `.venv/bin/python`, and see "macOS and Linux" below.

### Codex

For English, ask Codex **“Connect to ThinkPaper in English.”** For Chinese, say **“用中文连接草稿纸”**. Codex can set `language` to `en` or `zh` on `ink_connect`. From then on, the pages, tool results and automatic reminders this session receives are in that language. English mode also asks Codex to reply in English. Omit the option to keep this connection's last choice; if it has never been chosen, the language follows `ai_language` in `config.json`, then the language chosen on the tablet, then Chinese (see "Language" below). After restarting the MCP process, choose again. Codex loads the tool descriptions before `ink_connect` is called, so for them only `ai_language`, the tablet's language and the Chinese default apply. The tablet has its own language switch.

Add this to `%USERPROFILE%\.codex\config.toml`:

```toml
[mcp_servers.inkpad]
command = '<path-to-this-repo>\inkthink\.venv\Scripts\python.exe'
args = ['<path-to-this-repo>\inkthink\mcp_server.py', '--ai', 'Codex']
tool_timeout_sec = 300
```

On Windows you can instead run `.venv\Scripts\python.exe tools\codex_setup.py install` in the repository's `inkthink` folder. It adds this block in one go (with the auto-approve line described below) and installs an `$ink` skill, so a Codex session in any project folder can send `$ink` to connect; to undo both, run the same line with `remove` instead of `install`. Details are in the Codex 快速装卸 ("Codex quick install") part of the [manual](inkthink/README.md), which is in Chinese.

Reopen Codex, start a session in your project folder, and type `ink` first (or send `$ink` if you installed the skill); you need to do this each time you open or reopen a session. A session labelled `Codex` appears in the tablet's list. Select it, write, and tap **AI**.

- When the session is idle, Codex is meant to receive a short reminder that starts with `[ThinkPaper]` (【草稿纸】 in Chinese) and fetch the page on its own. This requires Codex 0.149.0 or later, and in the Codex desktop app it requires a session opened in local mode; a session in "ChatGPT Work" mode cannot be nudged. The nudge has only been tried once, in the desktop app's local mode, so when the tablet says the assistant has not picked up the page yet, type `ink` in the session. (The tablet's hint suggests saying "check ThinkPaper"; typing `ink` also works.)
- By default Codex asks for approval every time it calls one of these tools. To skip those prompts, add the line `default_tools_approval_mode = "approve"` to the block above. That approves the whole set, including importing documents and the step before a file is changed, so think it over before you turn it on.

### Gemini CLI and the Antigravity CLI

Gemini CLI: add this to `%USERPROFILE%\.gemini\settings.json`:

```json
{
  "mcpServers": {
    "inkpad": {
      "command": "<path-to-this-repo>\\inkthink\\.venv\\Scripts\\python.exe",
      "args": ["<path-to-this-repo>\\inkthink\\mcp_server.py", "--ai", "Gemini"],
      "timeout": 300000,
      "trust": false
    }
  }
}
```

The Antigravity CLI, `agy`: run this once.

```
agy mcp add inkpad -- "<path-to-this-repo>\inkthink\.venv\Scripts\python.exe" "<path-to-this-repo>\inkthink\mcp_server.py" --ai Gemini
```

Neither of these is nudged automatically. Type `ink` after opening a session; after you tap **AI** on the tablet, type `ink` in the session again, or tell it beforehand to wait for your next page. With `"trust": false` as in the settings above, Gemini CLI asks before each call to these tools. If you installed the plugin for the Antigravity desktop app, do not add this `agy` entry too, or the two will compete for the same page.

### Pair the tablet

1. Put the tablet and the computer on the same Wi-Fi network (to use it away from home, see the 出门也能用（可选） section of the [manual](inkthink/README.md#出门也能用可选)).
2. Find the pairing QR code: open `http://127.0.0.1:8765/qr` in a browser on the computer (it only opens on that computer). With Claude Code in VS Code, the panel that `/ink` opens shows it directly; so does the ThinkPaper panel in Antigravity's right sidebar.
3. Scan the code with the tablet's camera and open the page in the browser. A full screen of white paper with **Scratchpad** at the top left means you are connected.
   - If Windows asks about the firewall, allow access. If the tablet cannot connect, run `powershell -ExecutionPolicy Bypass -File "<path-to-this-repo>\inkthink\open-firewall.ps1"` in an administrator PowerShell. This opens port 8765 to your local subnet only.
   - On an iPad, use Share → Add to Home Screen in Safari. Opening the page from the home-screen icon makes it full screen, with no address bar.
4. Write a few strokes and tap **AI**. With one connected session open, the page goes straight to it; with more than one, the tablet first asks where this notebook should go, and after you choose once it keeps sending pages there.

### macOS and Linux

On a Mac, use the one-step `sh install.sh` above. The same script also runs on Linux; on Ubuntu and Debian the system `python3` often lacks the venv module, so install `python3-venv` first, or let the script get a Python with uv. Without the one-step installer, set things up by hand:

```
cd inkthink
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python launch.py
```

The server runs in the background. Open `http://127.0.0.1:8765/qr` in a browser on that computer for the pairing QR page, and stop the server with the button on that page. The system firewall has to let devices on your local network reach port 8765.

No real session has been connected outside Windows; what follows is inferred from the code. The setup is the same as in the sections above, except that the paths become `<path-to-this-repo>/inkthink/.venv/bin/python` and `<path-to-this-repo>/inkthink/mcp_server.py`, the settings files are `~/.codex/config.toml` and `~/.gemini/settings.json`, and the Claude Code plugin's **server_command** is `<path-to-this-repo>/inkthink/.venv/bin/python <path-to-this-repo>/inkthink/launch.py`. Install the Antigravity plugin from the `inkthink` folder with the environment's Python: `.venv/bin/python tools/agy_plugin.py install`. The plugin records the full path of that Python (3.10 or later is required), and `/ink` uses `.venv/bin/python` when it starts the server for you; do not move the repository or the environment after installing.

## Using it

What follows describes ThinkPaper connected to Claude Code. With another assistant, writing, asking and reading answers on the page work the same way; what has not been tried is listed in [What it runs on](#what-it-runs-on).

| On the page | What it does |
|---|---|
| Pen | Writes in black |
| Red pen | Writes in red: a question or request for the AI |
| Eraser | Erases your strokes, and the AI's blue ink too |
| One finger | Moves the paper. Resting your palm on the screen will not draw, and a hand that touches the screen within a second of the pen will not move the paper |
| Two fingers | Zooms in and out |
| Writing past the paper | In a blank notebook the paper grows by itself: downwards as you near the bottom, and towards wherever you write once you have moved the paper aside |
| Grip at the left end of the toolbar | Hold and drag the bottom-right bar to wherever is handy; the position is remembered |
| **AI** | Sends this page, along with any other pages you have written on since the AI last looked. After that, the button's label shows its progress (Sent, Queued, Not delivered, Reading, Working…) and turns back into **AI** when it is done |
| ☰ and the notebook name, top left | Opens the sidebar: switch notebooks, create notebooks and folders (notebooks can be sorted into folders), import documents, manage pages, and choose which session this notebook is sent to (or keep it local, not sent to the AI) |
| ‹ ›, the single-page / continuous icons and the add-page icon, right of the notebook name | Turn pages; switch between single-page view and continuous scrolling (a one-page notebook does not show these first two); add a blank page of the same orientation after this one |
| Two switches at the top of the sidebar | **Continuous / Single page** (pages joined and scrolled, or turned one at a time) and **Fit width / Fit page** |
| **Exit full screen**, bottom right | Shows a top bar and a left toolbar; **Full screen** at the bottom of the left toolbar goes back to the paper alone |
| A blue numbered badge on the page | Opens one of the AI's longer answers on a card floating over the page; you can write on the card in red to comment or ask a follow-up |

The page opens in full screen: only the paper, the bar at the top left (notebook name, page number and shortcut icons) and a small toolbar at the bottom right. After you exit full screen, the page-turn buttons, **AI** and the pens move to the top bar and the left toolbar. Each notebook remembers whether it is continuous or single-page; each device remembers whether it is in full screen.

The AI answers in two layers:

1. **What you asked in red** is handled item by item.
2. **Beyond the red ink**, it reads the whole page and points out only real errors and omissions. If there are none, it writes nothing. At most it adds a one-line hint where it helps, and it will not finish your work for you.

Short responses appear in blue on the page (short notes, correction marks, formulas, sketches); a longer answer stays off the page, behind a numbered badge next to your question in red, and opens in full when you tap the badge. Erase what you do not want, draw a star next to what you want to keep, and write your reply in red, on the page or on the card. All of this goes along the next time you tap **AI**.

When the AI needs an answer from you before it can go on, a question card drops down from the top of the tablet: tap one of the options, or write your answer with the pen in the small patch of paper on the card. If you would rather not answer, tap **Ignore**.

Each notebook remembers which session it is sent to. To use ThinkPaper on a project, open a session in that project's folder, connect it (run `/ink` in Claude Code and Antigravity, type `ink` in Codex and Gemini CLI), and select that session once in the sidebar.

### Language

The tablet page and the pairing page follow the browser's language: Chinese if the browser is set to Chinese, and English otherwise. To switch languages, tap **中文 / English** at the bottom of the sidebar, or add `?lang=en` or `?lang=zh` to the URL. That device will remember your choice. The AI writes on the page in whichever language you use.

What the AI reads (the rules, tool descriptions, the pages you send and tool results) also comes in English and Chinese. The first of these that is set decides: what the session itself asked for (`/ink en` or `/ink zh` in Claude Code; for Codex, see above); `"ai_language": "en"` or `"zh"` in `inkthink/config.json`; the language chosen on the tablet; otherwise Chinese. Each page is sent in the language in effect at that moment. The rules are fixed when a session first connects, and the tool descriptions when the AI starts, so they do not follow later changes on the tablet; a new session picks them up. English messages start with `[ThinkPaper]`. A short note in English can be about 80 characters; past 120 characters it is folded into a numbered card. The manual's "设置和语言" ("Settings and language") section has the details, in Chinese.

## Security

Read this before turning the server on.

- By default the server listens on your local network over plain HTTP. Anyone on the same Wi-Fi network who can capture traffic can see your handwriting. Optionally, once you add a certificate, it opens a separate HTTPS port and works away from home too; see the 出门也能用（可选） section of the [manual](inkthink/README.md#出门也能用可选). Do not expose the server directly to the internet, and do not put a forwarding program such as nginx in front of it.
- Access is gated by an access code in the pairing link. The tablet exchanges this code for a device token on first use.
- **Treat the access code like a password, and keep it out of screenshots and screen recordings.** Anyone with the code can read your notebooks, browse the folders of connected sessions, and send messages to the AI session you connected, and that session can edit files and run commands.
- Use this only on networks you trust, and stop the server when you are done: use the stop button on the QR page, or run `/ink stop` in a Claude Code or Antigravity session. To restrict access to the host computer only, set `"host": "127.0.0.1"` in `inkthink/config.json` (copy from `config.example.json`).
- Paired devices are listed at `http://127.0.0.1:8765/qr` on your computer. From there, you can disconnect a device or change the access code.

Your notebooks stay on your machine: the ink under `inkthink/data/`, imported documents under `inkthink/books/`. Page images are sent only as part of your own conversation, to the provider of the assistant you connected: Anthropic for Claude Code, OpenAI for Codex, Google for Antigravity and Gemini CLI.

ThinkPaper has no analytics or telemetry. The page loads nothing from the internet, and the server talks only to your tablet and to programs on the same machine (the client of the assistant you connected, and Zotero if you use it).

## Limitations

- **Partly Chinese.** The tablet page and the pairing page are available in English. Several parts remain Chinese only: the plugin's own messages in the session (the `/ink` output and its panel), the text added to your session with each submission, the rules given to the AI, and the manual.
- **Handwriting recognition is not reliable, and has not been measured on ordinary writing.** The only measurement so far uses 43 verified samples of real handwriting (228 Chinese characters) that are skewed towards hard cases: 27 of them were chosen because Claude had been unsure and had asked about them. On that set, the character error rate was 0.44 when Claude read the image alone, and 0.30 when aided by two local recognisers (measured 2026-11-02). One of those two recognisers was later dropped from submissions because it was too slow, so a page now carries only the Windows handwriting recognition result; that configuration has not been re-measured, and no other assistant's accuracy has been measured at all. The error rate on ordinary writing is probably lower, but it has not been measured. Formulas and subscripts are the weakest points. The AI is told to trust the image when the handwriting is clear and to ask only when an unclear word affects the meaning, and a card on the tablet lets you correct misreadings, though mistakes still happen.
- **It is not fast.** Each tap on **AI** runs a full turn in your session. In November 2026, 85 of the author's submissions got a write-back (all connected assistants counted together): the median time from a page entering the queue to the server receiving the first write-back was about 36 seconds, and the slowest tenth took more than 2 minutes 20 seconds. Submissions that never got a write-back are not among the 85. When the session is busy, the page waits behind the turn in progress.
- **Limited real-device testing.** Most features are tested automatically in a headless browser. Far less manual testing has been done on a physical tablet, and the automated tests run in Edge and Chrome, not in Safari.
- **Only one combination is in daily use.** See [What it runs on](#what-it-runs-on) for what has been tried beyond Windows, the iPad and Claude Code; anything not listed there has not been tried.
- **It depends on client interfaces that are still changing.** The Claude Code plugin relies on an early plugin interface, and the Antigravity plugin and the Codex nudge likewise rely on how those clients work today. A client update may require changes here.

## What is next

- Folding the three connectors into one, keeping a single description of the tools given to the AI, and making the assistants other than Claude Code reliable.
- Changing what is sent to the AI along with a page, following a controlled experiment on real pages (first run in December 2026): only what the evidence shows to be useless is dropped.
- Shortening the wait between tapping **AI** and the first blue stroke. An initial measurement puts most of the delay in the model reading the images and thinking, not in transport.
- Using it with only the tablet, away from home: a first version of optional HTTPS and offline opening is done (see the 出门也能用（可选） section of the [manual](inkthink/README.md#出门也能用可选)). Still to do: one set of code for handling the page, shared by the tablet and the computer; showing on the tablet which step is stuck when something goes wrong on the computer at home; and the part that needs a change to the storage format.

## Tests

From the `inkthink` folder (on a Mac or on Linux, replace `.venv\Scripts\python.exe` with `.venv/bin/python`):

```
.venv\Scripts\python.exe -m unittest discover -s tests
node --test tests/test_answer_tiers.mjs tests/test_brush.mjs tests/test_gesture.mjs tests/test_lasso.mjs tests/test_paragraphs.mjs tests/test_straight.mjs tests/test_turn.mjs
node tests/run_browser.mjs <an-empty-temp-folder>
claude plugin test ..\inkpad-plugin\inkpad
```

The browser tests live in `tests/browser/`. Each script starts its own server on a separate port with a temporary data folder and drives headless Microsoft Edge (Chrome if Edge is not found; set the `INK_BROWSER` environment variable to use another browser). A script exits with code 1 if any of its checks fails, and `run_browser.mjs`, which runs them all, exits with code 1 if any script fails. Checks marked as known failures are listed separately and do not count as failures. To run only the scripts whose names contain a given word, add `--only <word>`.

Once pushed to GitHub, `.github/workflows/tests.yml` runs the unit tests on Windows, macOS and Linux, and on macOS and Linux also runs `install.sh` for real, generates the Antigravity plugin and runs its hooks, and runs the Claude Code plugin's tests. The browser tests are not part of it.

## Feedback

Questions and bug reports are welcome as GitHub issues. Results from a Mac, an Apple Pencil, an Android tablet or an assistant not listed above are especially useful, whether it worked or not.

## More documentation

[`README.md`](README.md) is this page in Chinese. A detailed manual, in Chinese, is at [`inkthink/README.md`](inkthink/README.md).

## License

MIT. See [LICENSE](LICENSE).

Bundled third-party files keep their own licenses: [KaTeX](inkthink/static/katex/LICENSE) (MIT) and the Xiaolai handwriting font (SIL Open Font License 1.1, see [`inkthink/static/fonts/OFL.txt`](inkthink/static/fonts/OFL.txt)).

The PyMuPDF dependency is dual-licensed under the GNU AGPL 3.0 or an Artifex commercial license; it is downloaded from PyPI at install time and not bundled with this repository.

ThinkPaper is an independent project. It is not affiliated with or endorsed by Anthropic. Claude and Claude Code are trademarks of Anthropic.
