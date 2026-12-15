---
name: ink
description: 用户要为当前 Codex 对话启用 ThinkPaper 草稿纸、接收手写页时使用。Use when the user wants to connect this Codex conversation to ThinkPaper and receive handwritten pages.
---

调用当前对话里草稿纸那组 MCP 工具的 `ink_connect`（那一组带着 `ink_connect`、`ink_wait`、`ink_reply` 这些工具；登记名是用户装的时候定的，本说明末尾写了就用那一个，没写就看当前对话里有哪一组，不要猜某个固定的名字）。几组都像、分不出用哪一组时，请用户选一个。将这次对话的用途简短写进 `about`，供用户在草稿纸上辨认收件对话。

语言：用户用英文写、或要求用英文时，`ink_connect` 带 `language: "en"`；用户用中文写、或要求用中文时，带 `language: "zh"`；看不出来就不带（跟草稿纸那边的设置）。这个对话里以后交来的页、工具结果都用这种语言。

当前对话里找不到这组工具时，不要自行启动 MCP 子进程，也不要换用别的工具代替。可以用 `codex mcp get <登记名>` 核对有没有登记，只报告结果：已经登记的，请用户重开 Codex 后在原对话再发 `$ink`；没有登记的，告诉用户照使用手册「接别的 AI（试验）」里 Codex 的装法登记草稿纸，然后重开这个对话，再发 `$ink`。

根据工具结果简要告诉用户当前对话是否已启用、打开的本子是否发往这里。若结果提示有待取页，使用同一组工具的 `ink_wait` 取页，按页上的要求处理并用 `ink_reply` 写回。手边没有待取页时结束这一轮。

## English

Call `ink_connect` from this conversation's ThinkPaper MCP tool group (the group that has `ink_connect`, `ink_wait` and `ink_reply`; the user chose its registration name when installing it: if the end of this file names it, use that one; otherwise look at which group this conversation has, and do not guess a fixed name). If several groups look alike and you cannot tell which one to use, ask the user to choose. Put a short note on what this conversation is for in `about`, so the user can recognize it on the tablet.

Language: if the user writes in English or asks for English, pass `language: "en"` to `ink_connect`; if the user writes in Chinese or asks for Chinese, pass `language: "zh"`; if you cannot tell, leave it out (ThinkPaper's own setting is used). Pages and tool results for this conversation then come in that language.

If this conversation does not have that tool group, do not start an MCP subprocess yourself and do not use other tools instead. You may run `codex mcp get <registration name>` to check whether it is registered, and only report the result: if it is registered, ask the user to restart Codex and send `$ink` again in the same conversation; if it is not, tell the user to register ThinkPaper as the manual's "接别的 AI（试验）" section describes for Codex, then reopen this conversation and send `$ink` again.

From the tool result, tell the user briefly whether this conversation is connected and whether the open notebook is sent here. If the result says pages are waiting, take them with `ink_wait` from the same tool group, handle each page as it asks, and write back with `ink_reply`. When no pages are waiting, end this turn.
