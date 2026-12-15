---
name: ink
description: >-
  用户打 /ink（含 /ink here、/ink status、/ink off、/ink stop）或说「接上草稿纸」「连上草稿纸」「看草稿纸」「断开草稿纸」，
  or when the user asks to connect/link/check/disconnect ThinkPaper, scratchpad, or handwriting tablet,
  connect this conversation to ThinkPaper so submitted tablet pages arrive automatically.
---

# 手写草稿纸 / ThinkPaper

## 入口命令 / Commands

- `/ink` 接上这个对话（connect this conversation）。系统消息已经给出现状时，转告用户即可；否则调 `ink_connect`。
- `/ink here` 把平板上开着的本子改发到这个对话（route the active notebook here）。
- `/ink off` 断开这个对话，从平板列表撤下（disconnect this conversation）。
- `/ink status` 看平板和这个对话的连接现状（check connection status）。
- `/ink stop` 停止草稿纸服务（stop the ThinkPaper service）。

后四种命令的子命令名就是 `action` 的值（`here` / `off` / `status` / `stop`）。接上后结束这一轮，不要挂着等（do not wait or poll after connecting）。
后台桥运行时，也可以在回复中给出 `[草稿纸 ThinkPaper](sidecar://inkpad/bridge/)`，让用户一键打开侧边栏控制面板（查看状态、扫码配对或按钮切换，免记命令）。

## 跨工具协作提示 / Cross-Tool Collaboration

- **画图贴回纸上**：红笔要求绘制数据图、函数曲线、结构配图或概念插图时，可用本地脚本（如 matplotlib）或图片生成工具产出 PNG/SVG 后，通过 `ink_reply` 的 `figure` 项直接贴回纸上（简单框图/流程优先用 `sketch`）。
- **资料与网页推上纸面**：红笔或对话要求把本地文件、代码片段、或抓取整理后的网页/报告放到平板上圈画时，单页推图/文档页用 `ink_show`，整份文档用 `ink_import`。
- **快照与整本查看**：`ink_snapshot` 和 `ink_scan` 会在体积上限内直接附带纸面图片，无需额外 `read_file`；超出上限未附带的图再按返回的路径用 `read_file` 读取。

## 可用工具 / Tools

- `ink_connect` 接上、改发、断开、查状态或停止服务（connect, route here, disconnect, status, or stop）。
- `ink_reply` 把回答、批注和手写读法写回纸上（write answers, notes, and handwriting transcriptions back to the page）。
- `ink_show` 把一个文件推成平板上的一页（push a file as a page to the tablet）。
- `ink_import` 把整份文档导为本子，再次导入可保留手写（import a document as a notebook; re-importing preserves ink）。
- `ink_snapshot` 取平板当前页的快照（capture the active tablet page）。
- `ink_scan` 看整本写过字的页（render and inspect all annotated pages of a notebook）。
- `ink_confirm` 图里本身读不准、又关系到意思时才在平板上问；图里清晰可辨时直接以图为准（ask the user on the tablet only when handwriting is genuinely ambiguous）。
- `ink_ask` 在平板上发问题或结果卡片（show a question or result card on the tablet）。
- `ink_edit` 修改已导入的原文档前，问用户覆盖还是另存并备份（ask overwrite vs. save-as and back up before editing an imported file）。

## 收到【草稿纸】投递时 / Handling Submitted Pages ([ThinkPaper])

用 `read_file` 看系统消息里列的图，照规则理解红笔问题和黑笔手写（inspect the listed images with `read_file`, follow the protocol for red-ink questions and black-ink notes）。
用 `ink_reply` 带上这页的 `submission`，把回答和每组的读法写回纸上；对话里只用半句话说写了什么（keep the chat reply to one brief sentence）。
如果没有这页的系统消息，或消息说这一页已被收回，直接结束本轮（if no page context is present or it was withdrawn, end the turn without calling tools）。

### `ink_reply` 常用格式 / Common Payload

单页投递用消息里的编号替换 `<id>`，用纸上的红笔组号替换 `g1`。

```json
{"submission": "<id>", "items": [
  {"type": "read", "anchor": "g1", "text": "为什么要除以时间？"},
  {"type": "note", "anchor": "g1", "text": "因为这里求的是每单位时间的变化量。"}
]}
```

长回答把上面的 `note` 换成 `{"type": "write", "anchor": "g1", "q": "问题原文", "text": "..."}`。消息注明「点一下」时简短直答，不必长思考。
