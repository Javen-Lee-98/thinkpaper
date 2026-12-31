/**
 * inkpad：把平板上的「草稿纸」接进 Claude Code 对话。
 *
 * 平板浏览器里写写画画、点「AI」→ 本机的 InkThink 中转服务收下 → 本插件每 1.5 秒
 * 去取，取到就作为一条消息送进这个对话（$.prompt.submit）。Claude 用这里注册的工具
 * 把批注写回草稿纸、往平板推页面、整本检测、确认拿不准的字迹、在平板顶上发问话卡片、
 * 改已导入的文档之前问覆盖还是另存并先留底（ink_edit）；
 * 这一轮里新生成的图片/文档报给服务，由用户在平板上决定要不要加进草稿纸。
 */
import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { InkpadStatus } from '../types'
import TOOL_TEXT from './tool_text'
import TOOL_TEXT_EN from './tool_text.en'
import { routeGateway, toWindows, translateReply } from './wsl'

const PANE = 'inkpad'
const DEFAULT_URL = 'http://127.0.0.1:8765'
// 注册工具前问服务 AI 读的话用什么语言最多等多久（毫秒；等不到就用中文，暂定）
const PING_LANG_MS = 1500
type Lang = 'zh' | 'en'
const asLang = (v: unknown): Lang | '' => (v === 'zh' || v === 'en' ? v : '')

// 插件发给 AI 的话（2026-12-13 加英文）：工具结果、deny 的理由、等不到回答时的话、连不上时的报错、/ink 的输出、
// WSL 环境在系统提示里追加的三句。中英两份同样的键、同样的占位符 {name}；中文的值逐字节照抄以前写在各处的字。
// 只给人看的（右边面板、toast、日志、/ink 命令列表里的说明）不在这里，照旧只有中文
const TEXT_ZH = {
  callWsl: '连不上 Windows 上的草稿纸服务，请检查服务地址和本机令牌文件。',
  // 这一批（2026-12-15「工具回话说清楚」）新写和改过的：和 mcp_server.py、agybridge 同一个意思、同样的字（tests/test_tool_feedback_clients.py 守着）。
  // xDeny：服务回了整句报错、没带 unsure（服务保证这次什么都没动）；xUnsure + xCheck：带了 unsure，或回话不对；超时：timeout + xCheck（见 failSay）
  callFail: '连不上草稿纸服务，它可能没有在运行：这次什么都没办成。请用户在这个对话里输入 /ink 启动它，启动以后再调一次。',
  timeout: '草稿纸服务在运行，但等了 {n} 秒还没回话：这次可能还在做，也可能已经做完了。',
  badReply: '草稿纸服务的回话不完整或看不懂。',
  waitLost: '和草稿纸服务的连接断了，它可能停了、正在重启，或者太忙没回话',
  noDistro: '读不到 WSL 发行版名称',
  noToken: '读不到有效的本机令牌',
  confirmFail: '没等到回答：{error}。有要紧读法分歧的地方等回答再答。其余地方先按你的理解继续，并在回复里标明哪处是推测的。',
  confirmLate:
    '等了约 45 秒，用户暂时没有回答（确认卡片还留在平板上，回答后会作为一条新消息【草稿纸·确认】发来）。有要紧读法分歧的地方等回答再答。其余地方先按你的理解继续，并在回复里标明哪处是推测的。',
  askPending:
    '用户还没答（卡片留在平板上）。这一轮就停在这里等着：不要替用户选，也不要按哪个选项先做下去；用户答了，答案会作为一条新消息（【草稿纸·回答】）送来。',
  askFail: '没等到回答（{error}）。{pending}',
  editPending:
    '用户还没选（卡片留在平板顶上）。这一轮就停在这里等着：不要替用户选，也不要先动这个文件；用户选了，会作为一条新消息（【草稿纸·回答】）送来，到时按消息里说的带上 mode 再调一次 ink_edit。',
  editFail: '没等到用户选（{error}）。{pending}',
  pluginError: 'inkpad 插件出错，没有完成这次操作',
  replyDeny: '没写成，这次的东西都没写到纸上：{error}改好出错的地方再写一次；写不成就把回答写在对话里。',
  replyUnsure: '这次写回做到哪一步说不准：{error}',
  replyCheck: '先用 ink_snapshot 或 ink_scan 看纸上写上了没有，确认没写上再写，别原样重发。',
  replyLater: '（平板现在没打开草稿纸，下次打开那一页时会出现）',
  replyDone: '已写到草稿纸：{page}，共 {count} 条{later}{notes}',
  noPath: '缺少 path',
  showDeny: '没推送成，平板上没有多出这一页：{error}改好再推一次；推不成就在对话里告诉用户。',
  showUnsure: '这次推送做到哪一步说不准：{error}',
  showCheck: '先问用户平板上推送的那本里有没有多出这一页，没有再推，别原样重发。',
  showDefaultBook: '推送',
  tabletPrompt: '平板上会弹出提示',
  showLaterOffline: '平板现在没打开草稿纸，打开后在「{book}」那本里',
  showDone: '已推到平板：「{title}」（「{book}」第 {page} 页），{later}。用户圈画后会以【草稿纸】消息发回。',
  importDeny: '没导入成，平板上的本子没有变：{error}改好再导入一次；导入不成就在对话里告诉用户。',
  importUnsure: '这次导入做到哪一步说不准：{error}',
  importCheck: '先问用户平板左上角的本子列表里有没有这本、是不是新的版本，再决定要不要重新导入，别原样重发。',
  importLaterOffline: '平板现在没打开草稿纸，打开后在左上角的本子列表里',
  importUpdated: '已原地更新《{title}》（共 {pages} 页，用户的手写保留）：{updated}。平板上改过的页会标出改动处，可对比旧版。{remind}',
  importDone: '已导入：《{title}》，共 {pages} 页，{later}。',
  fetchDeny: '没取到：{error}可以过一会儿再取一次；取不到就在对话里告诉用户没看到。',
  fetchUnsure: '没取到，这次做到哪一步说不准：{error}',
  // 整本检测做完时把页记成看过了（server.py App.scan 末尾的 mark_seen）：回话丢了再带 only_new 取，会把这些页漏掉
  fetchCheck: '取页不改纸上的东西，可以过一会儿再取一次（整本检测这次可能已经把页记成看过了，再取时别带 only_new）；取不到就在对话里告诉用户没看到。',
  noQuestions: '缺少 questions',
  confirmDeny: '没问成，确认卡片没有发出去：{error}可以改用笔迹编号 anchor 再问，或者直接在对话里问用户。',
  confirmUnsure: '确认卡片发没发出去说不准：{error}',
  confirmCheck: '先在对话里问用户平板上有没有出现这张卡片：出现了就等他在卡片上答，没出现再问，别原样重发。',
  confirmOffline:
    '平板现在没打开草稿纸：确认卡片已经留在那一页，用户打开后回答会作为新消息发来。有要紧读法分歧的地方等回答再答。其余地方先按你的理解继续，并在回复里标明哪处是推测的。',
  askNeedOne: '要给 question（要用户回答的一句话）或 result（纸上放不下的结果）',
  askOnlyOne: 'question 和 result 只给一个：问问题和给结果分两张卡片',
  askTooMany: 'options 最多 4 个',
  askDeny: '没发成，卡片没有发出去：{error}改在对话里问用户；要给的是结果，就直接写在对话里。',
  askUnsure: '卡片发没发出去说不准：{error}',
  askCheck: '先在对话里问用户平板上有没有出现这张卡片：出现了就等他在卡片上答，没出现再改在对话里问，别原样重发。',
  askOfflineQuestion: '平板现在没打开草稿纸，卡片没发出去：改在对话里问用户。',
  askOfflineResult: '平板现在没打开草稿纸，卡片没发出去：把结果直接写在对话里。',
  askResultShown: '结果卡片已经显示在平板顶上，用户看完点「知道了」它就消失；不用等。',
  editNoPath: '缺少 path（要改的那个原文件）',
  editBadMode: 'mode 只能是 overwrite（覆盖原文件）或 saveas（另存一份）；不知道用户要哪种就不填，在平板上问',
  editDeny: '没办成，原文件没动：{error}先别改这个文件；能改正的改了再调一次 ink_edit，不然告诉用户没办成。',
  editUnsure: '这次做到哪一步说不准（可能已经留了底，或另存了一份）：{error}',
  editCheck: '先别改这个文件，也别原样再调一次 ink_edit；把这件事告诉用户，问他怎么办。',
  inkStopped: '草稿纸服务已停止。要再用，输入 /ink。',
  inkNotRunning: '草稿纸服务本来就没在运行。',
  inkWslDown: '没有连上草稿纸。请先在 Windows 上启动服务，并检查插件里的本机令牌文件路径。',
  inkDown:
    '草稿纸服务没有运行，也没能自动启动。检查 inkpad 插件的 server_command 设置，或手动运行 inkthink 文件夹里的 start.bat（Mac、Linux 上在 inkthink 文件夹里运行 .venv/bin/python launch.py）。',
  nbName: '《{name}》',
  thisOpenBook: '开着的这一本',
  thisBook: '这本',
  noLabel: '（无）',
  whereLocal: '平板上开着的这一本设成了「只在本地」，不发给 Claude；要发到对话，在平板侧边栏里点「这本发往」选一个对话。',
  whereTarget: '平板上{book}发送的内容会进入这个对话。',
  whereTargetAny: '平板上发送的内容会进入这个对话。',
  whereUnset: '平板上{book}还没选发往哪个对话：第一次点「AI」时在平板上选，或用 /ink here 定到这个对话。',
  whereOther: '平板上{book}发往「{label}」，用 /ink here 改到这个对话（每本记住自己的对话）。',
  stable: '；换了网络 IP 会变，也可以用固定地址 {url}（有的网络不支持）',
  howAway: '（在家和出门都用这个地址）',
  howLan: '（和电脑连同一个 Wi-Fi{stable}）',
  inkOpen: '草稿纸：平板浏览器打开 {url}{how}。{where}',
  wsl:
    '\n这个对话在 WSL 里，草稿纸服务在 Windows 上。' +
    '\n消息里仍用 Windows 写法的路径，读之前把 X:\\… 换成 /mnt/x/…，把 \\\\wsl.localhost\\{distro}\\… 换成 /…。' +
    '\n交给 ink_ 工具的路径照 WSL 里平常的写法给就行。',
}
type TextKey = keyof typeof TEXT_ZH
const TEXT_EN: Record<TextKey, string> = {
  callWsl: 'Cannot connect to the ThinkPaper server on Windows. Check the server address and the local token file.',
  callFail:
    'Cannot connect to the ThinkPaper server; it may not be running, so nothing was done this time. Ask the user to type /ink in this session to start it, then call again once it is up.',
  timeout:
    'The ThinkPaper server is running but has not answered after {n} seconds: this call may still be in progress, or may already be done.',
  badReply: 'The reply from the ThinkPaper server was incomplete or unreadable.',
  waitLost: 'the connection to the ThinkPaper server was lost; it may have stopped, be restarting, or be too busy to answer',
  noDistro: 'Cannot read the WSL distribution name',
  noToken: 'Cannot read a valid local token',
  confirmFail:
    'No answer received: {error}. Where an important reading is in dispute, wait for the answer before answering. Elsewhere, go on with your own understanding, and mark in your reply which parts are guesses.',
  confirmLate:
    'Waited about 45 seconds and the user has not answered yet (the confirmation card stays on the tablet, and the answer will arrive as a new [ThinkPaper: confirmed] message). Where an important reading is in dispute, wait for the answer before answering. Elsewhere, go on with your own understanding, and mark in your reply which parts are guesses.',
  askPending:
    'The user has not answered yet (the card stays on the tablet). Stop this turn here and wait: do not choose for the user, and do not go ahead with any of the options; when the user answers, the answer arrives as a new message ([ThinkPaper: answer]).',
  askFail: 'No answer received ({error}). {pending}',
  editPending:
    'The user has not chosen yet (the card stays at the top of the tablet). Stop this turn here and wait: do not choose for the user, and do not touch this file yet; when the user chooses, it arrives as a new message ([ThinkPaper: answer]), and then call ink_edit again with mode as the message says.',
  editFail: 'No choice received from the user ({error}). {pending}',
  pluginError: 'The inkpad plugin hit an error and did not finish this operation',
  replyDeny:
    'Not written; nothing from this call went onto the page: {error} Fix what went wrong and write again; if that does not work, put the answer in the session.',
  replyUnsure: 'Not sure how far this write-back got: {error}',
  replyCheck:
    'First use ink_snapshot or ink_scan to see whether it is on the page, and write again only if it is not; do not just resend the same call.',
  replyLater: ' (ThinkPaper is not open on the tablet now; this will appear the next time that page is opened)',
  replyDone: 'Written to ThinkPaper: {page}, {count} item(s){later}{notes}',
  noPath: 'path is missing',
  showDeny:
    'Not pushed; no page was added on the tablet: {error} Fix it and push again; if that does not work, tell the user in the session.',
  showUnsure: 'Not sure how far this push got: {error}',
  showCheck:
    'First ask the user whether the page showed up in the pushed notebook on the tablet, and push again only if it did not; do not just resend the same call.',
  showDefaultBook: 'Pushed',
  tabletPrompt: 'a notice will pop up on the tablet',
  showLaterOffline: 'ThinkPaper is not open on the tablet now; once it is opened, the page is in the "{book}" notebook',
  showDone: 'Pushed to the tablet: "{title}" ("{book}", page {page}); {later}. After the user marks it up, it comes back as a [ThinkPaper] message.',
  importDeny:
    'Not imported; the notebooks on the tablet did not change: {error} Fix it and import again; if that does not work, tell the user in the session.',
  importUnsure: 'Not sure how far this import got: {error}',
  importCheck:
    'First ask the user whether the notebook list at the top left of the tablet has this notebook in its new version, then decide whether to import again; do not just resend the same call.',
  importLaterOffline: 'ThinkPaper is not open on the tablet now; once it is opened, the notebook is in the notebook list at the top left',
  importUpdated:
    'Updated "{title}" in place ({pages} pages; the user\'s handwriting is kept): {updated}. On the tablet, changed pages show where the changes are, and can be compared with the old version.{remind}',
  importDone: 'Imported: "{title}", {pages} pages; {later}.',
  fetchDeny:
    'Could not get it: {error} You can try again in a moment; if that does not work, tell the user in the session that you could not see it.',
  fetchUnsure: 'Could not get it, and not sure how far it got: {error}',
  fetchCheck:
    'Getting pages changes nothing on the page, so you can try again in a moment (ink_scan may already have marked the pages as seen, so leave out only_new next time); if that does not work, tell the user in the session that you could not see it.',
  noQuestions: 'questions is missing',
  confirmDeny:
    'Could not ask; the confirmation card was not sent: {error} You can ask again with a group number as anchor, or just ask the user in the session.',
  confirmUnsure: 'Not sure whether the confirmation card was sent: {error}',
  confirmCheck:
    'First ask the user in the session whether this card showed up on the tablet: if it did, wait for the answer on the card; if not, ask again; do not just resend the same call.',
  confirmOffline:
    'ThinkPaper is not open on the tablet now: the confirmation card stays on that page, and the answer will arrive as a new message after the user opens it. Where an important reading is in dispute, wait for the answer before answering. Elsewhere, go on with your own understanding, and mark in your reply which parts are guesses.',
  askNeedOne: 'Give question (one sentence for the user to answer) or result (a result that does not fit on the page)',
  askOnlyOne: 'Give only one of question and result: a question and a result go on two separate cards',
  askTooMany: 'options can have at most 4 items',
  askDeny:
    'Not sent; the card did not go out: {error} Ask the user in the session instead; if it was a result, write it directly in the session.',
  askUnsure: 'Not sure whether the card was sent: {error}',
  askCheck:
    'First ask the user in the session whether this card showed up on the tablet: if it did, wait for the answer on the card; if not, ask in the session instead; do not just resend the same call.',
  askOfflineQuestion: 'ThinkPaper is not open on the tablet now, so the card was not sent: ask the user in the session instead.',
  askOfflineResult: 'ThinkPaper is not open on the tablet now, so the card was not sent: write the result directly in the session.',
  askResultShown: 'The result card is showing at the top of the tablet, and it disappears when the user taps Got it after reading. No need to wait.',
  editNoPath: 'path is missing (the original file to edit)',
  editBadMode:
    'mode can only be overwrite (overwrite the original file) or saveas (save a copy); if you do not know which one the user wants, leave it out and ask on the tablet',
  editDeny:
    'Not done; the original file was not touched: {error} Do not change this file yet; if you can fix the problem, call ink_edit again, otherwise tell the user it was not done.',
  editUnsure: 'Not sure how far this got (a backup may already have been made, or a copy saved): {error}',
  editCheck:
    'Do not change this file yet, and do not just call ink_edit again the same way; tell the user what happened and ask what to do.',
  inkStopped: 'The ThinkPaper server has stopped. To use it again, type /ink.',
  inkNotRunning: 'The ThinkPaper server was not running in the first place.',
  inkWslDown: 'Not connected to ThinkPaper. Start the server on Windows first, and check the local token file path in the plugin.',
  inkDown:
    "The ThinkPaper server is not running and could not be started automatically. Check the inkpad plugin's server_command setting, or run start.bat in the inkthink folder manually (on a Mac or Linux, run .venv/bin/python launch.py in the inkthink folder).",
  nbName: 'notebook "{name}"',
  thisOpenBook: 'the open notebook',
  thisBook: 'this notebook',
  noLabel: '(none)',
  whereLocal:
    "The notebook open on the tablet is set to Local only and is not sent to Claude. To send it to a session, tap Send to in the tablet's sidebar and choose a session.",
  whereTarget: 'On the tablet, pages sent from {book} go to this session.',
  whereTargetAny: 'Pages sent from the tablet go to this session.',
  whereUnset:
    'On the tablet, {book} has no session chosen yet: choose one on the tablet the first time you tap AI, or use /ink here to send it to this session.',
  whereOther: 'On the tablet, {book} sends to "{label}". Use /ink here to send it to this session instead (each notebook remembers its own session).',
  stable: '; the IP address changes when you switch networks, so you can also use the fixed address {url} (some networks do not support it)',
  howAway: ' (use this address both at home and away)',
  howLan: ' (on the same Wi-Fi as the computer{stable})',
  inkOpen: 'ThinkPaper: open {url} in the tablet browser{how}. {where}',
  wsl:
    '\nThis session runs in WSL, and the ThinkPaper server runs on Windows.' +
    '\nPaths in messages are still written the Windows way: before reading, change X:\\… to /mnt/x/…, and \\\\wsl.localhost\\{distro}\\… to /….' +
    '\nGive paths to the ink_ tools the usual WSL way.',
}
export const PLUGIN_TEXT: Record<Lang, Record<TextKey, string>> = { zh: TEXT_ZH, en: TEXT_EN }

// 按名字取字、填占位符（只扫模板一遍，填进去的值里的 {…} 不再换）。lang 缺省是这一刻发给这个对话的语言；
// 英文缺了哪条就退回中文
function say(key: TextKey, vars: Record<string, unknown> = {}, lang: Lang = ctx.lang || ctx.aiLang): string {
  const tpl = (PLUGIN_TEXT[lang] as Partial<Record<TextKey, string>>)[key] ?? TEXT_ZH[key]
  return tpl.replace(/\{(\w+)\}/g, (m, k: string) => (k in vars ? String(vars[k]) : m))
}

// 英文里数目是 1 时的写法（「1 page」不是「1 pages」，2026-12-14 审查 E）；中文不分
const EN_ONE: Partial<Record<TextKey, string>> = {
  importUpdated:
    'Updated "{title}" in place ({pages} page; the user\'s handwriting is kept): {updated}. On the tablet, changed pages show where the changes are, and can be compared with the old version.{remind}',
  importDone: 'Imported: "{title}", {pages} page; {later}.',
}
function sayN(key: TextKey, n: unknown, vars: Record<string, unknown> = {}, lang: Lang = ctx.lang || ctx.aiLang): string {
  const one = lang === 'en' && Number(n) === 1 ? EN_ONE[key] : undefined
  return one ? one.replace(/\{(\w+)\}/g, (m, k: string) => (k in vars ? String(vars[k]) : m)) : say(key, vars, lang)
}

const status = atom({ plugin: 'inkpad', key: 'status' } as const, { online: false } as InkpadStatus)

const TOOL_REPLY = 'mcp__inkpad__ink_reply'
const TOOL_SHOW = 'mcp__inkpad__ink_show'
const TOOL_SNAPSHOT = 'mcp__inkpad__ink_snapshot'
const TOOL_IMPORT = 'mcp__inkpad__ink_import'
const TOOL_SCAN = 'mcp__inkpad__ink_scan'
const TOOL_CONFIRM = 'mcp__inkpad__ink_confirm'
const TOOL_ASK = 'mcp__inkpad__ink_ask'
const TOOL_EDIT = 'mcp__inkpad__ink_edit'

// 报给平板的新文件：图片、PDF、Office 文档（改过也报），Markdown（只报新建的）
const OFFER_EXT = /\.(png|jpe?g|svg|gif|webp|bmp|tiff?|pdf|pptx?|docx?|odp|odt|rtf|epub|md)$/i
const PAGE_EXT = /\.(png|jpe?g|svg|gif|webp|bmp|tiff?|pdf|pptx?|docx?|odp|odt|rtf|epub)$/i
const DOC_EXT = /\.(pdf|pptx?|docx?|odp|odt|rtf|epub)$/i
// Office 打开文档时的锁文件（~$开头）和临时文件
const TEMP_NAME = /^(~\$|\.~|~WRL)|\.(tmp|crdownload|part)$/i
const IMAGE_EXT = /\.(png|jpe?g|svg|gif|webp|bmp|tiff?)$/i
const SKIP_DIR = /^(\..*|node_modules|__pycache__|venv|env|site-packages|\$RECYCLE\.BIN|System Volume Information)$/i
const SCAN_DEPTH = 4
const SCAN_MAX_DIRS = 400

type Engine = EngineInterface
// 没成时（2026-12-15「工具回话说清楚」）：kind 'down' 请求没发出去（连不上，服务也 ping 不通）；'timeout' 发出去了、等到限时还没回话
// （服务可能还在做，也可能做完了；不算服务没运行）；'odd' 回话不是 JSON、HTTP 报错里没有 error、或连接断了而服务还在；
// 没有 kind：服务回了整句报错，unsure 是服务说不准这次做到哪一步。waited：超时时的限时（毫秒）。error 是给 AI 的一句，不带宿主的原文
type Fail = { ok: false; error: string; kind?: 'down' | 'timeout' | 'odd'; unsure?: boolean; waited?: number }
type Reply = { ok: true; data: Record<string, unknown> } | Fail
// $.http.fetch 不给 timeoutMs 时的限时（毫秒）
const FETCH_LIMIT_MS = 30000

// 本会话的连接状态（模块重载时清空，session.start 会重新填）
const ctx = {
  base: DEFAULT_URL,
  tokenFile: '',
  wslReady: null as Promise<void> | null,
  token: '',
  distro: '',
  autoGateway: false,
  windowsDataDir: '',
  serverCommand: '',
  // 草稿纸的固定说明：服务给的（InkThink 的 prompt.py 里的 protocol()，hello 和状态里带着），放进系统提示，
  // 每个对话一次；投递里只放这一页的内容
  protocol: '',
  // AI 读的话用什么语言（2026-12-13）：lang 是这个对话明说的（/ink en、/ink zh；没说是空的），hello 里带给服务；
  // aiLang、rulesLang 是服务回话里的（此刻发给这个对话的话用的语言、固定规则钉住的语言），给以后要按语言出字的地方读
  lang: '' as Lang | '',
  aiLang: 'zh' as Lang,
  rulesLang: 'zh' as Lang,
  // 服务说 rulesLang 已经钉住了（rulesPinned）：hello 时带回去，服务重启后照它钉回去，系统提示里的规则不跟着平板换（2026-12-14）
  rulesPinned: false,
  sid: '',
  label: '',
  cwd: '',
  submissionsDir: '',
  busy: false,
  busySince: 0,
  ticks: 0,
  failures: 0,
  spawning: false,
  started: false,
  serverWanted: false, // 这个对话里执行过 /ink：服务意外停了就自动重新拉起
  offerFiles: true,
  skipDirs: [] as string[],
  known: null as Map<string, number> | null, // 项目里图片/文档的修改时间，用来找出这一轮新生成的
  scanning: false,
  written: new Set<string>(), // 这一轮 Write 写过的文件（可能在项目文件夹之外）
  delivered: new Set<string>(), // 已经交进对话（或正在交）的投递编号：服务没收到确认、再给一次时不重复交
  entered: new Set<string>(), // 其中真的进了对话的（正忙、还排着的不算）：服务再给一次时补一句「收到」
  turnActive: false, // 主对话这一轮还没结束（投递要排队）
  current: '', // 这一轮是在回哪次投递（turn.start 的文字里带着 submission 编号）
  reported: new Set<string>(), // 这一轮已经报过的进展
}

function basename(p: string): string {
  const parts = p.replace(/[\\/]+$/, '').split(/[\\/]/)
  return parts[parts.length - 1] || p
}

function splitArgv(cmd: string): string[] {
  const out: string[] = []
  const re = /"([^"]*)"|(\S+)/g
  let m: RegExpExecArray | null
  while ((m = re.exec(cmd))) out.push(m[1] ?? m[2] ?? '')
  return out
}

function isUnder(path: string, dir: string): boolean {
  // WSL 的真实路径区分大小写，大小写不同的同名文件夹不能放行。
  if (ctx.distro) return path === dir || path.startsWith(dir.replace(/\/+$/, '') + '/')
  const norm = (s: string) => s.replace(/\//g, '\\').replace(/\\+$/, '').toLowerCase()
  const p = norm(path)
  const d = norm(dir)
  return p === d || p.startsWith(d + '\\')
}

async function refreshGateway($: Engine) {
  const table = await $.fs.read('/proc/net/route').catch(() => '')
  let gateway = routeGateway(table)
  if (!gateway) {
    const run = await $.process.run(['ip', '-4', 'route', 'show', 'default'], { timeoutMs: 3000 }).catch(() => null)
    const ip = /^default via ([\d.]+)(?:\s|$)/m.exec(run?.stdout || '')?.[1]
    if (ip && ip.split('.').length === 4 && ip.split('.').every(n => /^\d{1,3}$/.test(n) && Number(n) <= 255)) gateway = ip
  }
  ctx.base = gateway ? 'http://' + gateway + ':8765' : DEFAULT_URL
}

async function configureWsl($: Engine) {
  let release = await $.fs.read('/proc/sys/kernel/osrelease').catch(() => '')
  if (release && !/microsoft/i.test(release)) return
  const distro = await $.env.get('WSL_DISTRO_NAME').catch(() => undefined)
  // 有些宿主按文件大小读 /proc，看到的是空串。有发行版名时再向内核确认。
  if (!release && distro) {
    const run = await $.process.run(['uname', '-r'], { timeoutMs: 3000 }).catch(() => null)
    release = run?.stdout ?? ''
  }
  if (!/microsoft/i.test(release)) return
  if (!distro || /[\\/\r\n]/.test(distro)) throw new Error(say('noDistro'))
  ctx.distro = distro
  ctx.autoGateway = ctx.base === DEFAULT_URL
  if (ctx.autoGateway) await refreshGateway($)
}

function prepareWsl($: Engine) {
  // /ink stop 可以早于 session.start；同时进来的工具也要等地址和发行版确定。
  return ctx.wslReady ??= configureWsl($).catch(err => {
    ctx.wslReady = null
    throw err
  })
}

async function readToken($: Engine) {
  ctx.token = (await $.fs.read(ctx.tokenFile).catch(() => '')).trim()
  if (!/^[0-9a-f]{32}$/i.test(ctx.token)) {
    ctx.token = ''
    throw new Error(say('noToken'))
  }
}

// 插件自己量时间（超时按量出来的时长认，不看宿主报错的字：宿主超时报什么没有写明）
async function nowMs($: Engine): Promise<number> {
  try {
    return await $.clock.now()
  } catch {
    return Date.now()
  }
}

// 原文（宿主的异常、看不懂的回话）只进调试日志，不给 AI；WSL 时不记（宿主的异常可能带着请求头里的令牌）
function logRaw($: Engine, path: string, what: string) {
  if (ctx.distro) return
  try {
    $.ui.log(`inkpad：${path} 没成：${what.slice(0, 300)}`, { to: 'debug' })
  } catch {
    // 记不了就算了
  }
}

// POST 的请求被拒了、又没到限时：服务还 ping 得通，就不是「没在运行」，这次做到哪一步说不准
async function stillUp($: Engine): Promise<boolean> {
  try {
    const headers: Record<string, string> = ctx.distro ? { 'X-Bridge-Token': ctx.token } : {}
    const r = await $.http.fetch(ctx.base + '/bridge/ping', { method: 'GET', headers, timeoutMs: 2000 })
    return r.ok && (JSON.parse(r.text || '{}') as Record<string, unknown>).app === 'inkthink'
  } catch {
    return false
  }
}

async function call($: Engine, method: 'GET' | 'POST', path: string, body?: unknown, timeoutMs?: number): Promise<Reply> {
  const headers: Record<string, string> = body === undefined ? {} : { 'Content-Type': 'application/json' }
  const limit = timeoutMs ?? FETCH_LIMIT_MS
  let sentAt = -1
  const send = async () => {
    if (ctx.distro) headers['X-Bridge-Token'] = ctx.token
    sentAt = await nowMs($)
    return $.http.fetch(ctx.base + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), ...(timeoutMs ? { timeoutMs } : {}) })
  }
  try {
    if (ctx.tokenFile) await prepareWsl($)
    if (ctx.distro && !ctx.token) await readToken($)
    let r = await send().catch(async err => {
      if (!ctx.autoGateway) throw err
      const previous = ctx.base
      await refreshGateway($)
      // POST 的回话丢了时，服务可能已经办过这件事，不能再推一页或再写一次。
      if (method !== 'GET' || ctx.base === previous) throw err
      return send()
    })
    if (ctx.distro && r.status === 403) {
      await readToken($)
      r = await send()
    }
    let data: Record<string, unknown> = {}
    let parsed = true
    try {
      const v: unknown = r.text ? JSON.parse(r.text) : {}
      if (v && typeof v === 'object' && !Array.isArray(v)) data = v as Record<string, unknown>
      else parsed = false
    } catch {
      parsed = false
    }
    if (ctx.distro) {
      if (typeof data.submissionsDir === 'string') ctx.windowsDataDir = data.submissionsDir.replace(/[\\/]submissions[\\/]*$/i, '')
      data = translateReply(data, ctx.windowsDataDir, ctx.distro) as Record<string, unknown>
    }
    if (r.ok && parsed) return { ok: true, data }
    if (!r.ok && typeof data.error === 'string' && data.error.trim()) return { ok: false, error: data.error, unsure: data.unsure === true }
    // 回的不是 JSON、HTTP 报错里没有 error：原文只进日志
    logRaw($, path, `HTTP ${r.status}：${r.text ?? ''}`)
    return { ok: false, error: say('badReply'), kind: 'odd' }
  } catch (err) {
    // 宿主的异常可能带着请求头：原文不给 AI（WSL 时也不记日志）
    const waited = sentAt < 0 ? 0 : (await nowMs($)) - sentAt
    if (sentAt >= 0 && waited >= limit - Math.min(1000, limit / 10)) {
      // WSL：Windows 防火墙挡住网关时也是等满限时才报错；这时服务 ping 不通，照旧说连不上 Windows 上的服务
      if (ctx.distro && !(await stillUp($))) return { ok: false, error: say('callWsl'), kind: 'down' }
      logRaw($, path, `等了 ${waited} 毫秒：${String(err)}`)
      return { ok: false, error: say('timeout', { n: Math.max(1, Math.round(limit / 1000)) }), kind: 'timeout', waited: limit }
    }
    if (sentAt >= 0 && method === 'POST' && (await stillUp($))) {
      logRaw($, path, String(err))
      return { ok: false, error: say('badReply'), kind: 'odd' }
    }
    // WSL 连接错误只报告配置位置
    return { ok: false, error: ctx.distro ? say('callWsl') : say('callFail'), kind: 'down' }
  }
}

// 服务那句报错句末没有标点时补一个（中文「。」、英文「.」），后面好接下一步（同 mcp_server.full_stop）
function fullStop(text: string, lang: Lang): string {
  const t = text.trimEnd()
  return !t || '。！？.!?'.includes(t.slice(-1)) ? t : t + (lang === 'en' ? '.' : '。')
}

// 这次没办成时给 AI 的那句（2026-12-15；同 mcp_server.Tools.failed、agybridge mcp.failed）：服务的整句、没带 unsure：xDeny；
// 带 unsure、回话不对：xUnsure + xCheck；超时：timeout + xCheck；连不上：callFail（WSL 是 callWsl）
type FailTool = 'reply' | 'show' | 'import' | 'fetch' | 'confirm' | 'ask' | 'edit'
function failSay(r: Fail, tool: FailTool): string {
  const lang = ctx.lang || ctx.aiLang
  const both = (a: string, b: string) => (lang === 'en' ? `${a} ${b}` : a + b)
  const check = say(`${tool}Check` as TextKey, {}, lang)
  if (r.kind === 'down') return r.error
  if (r.kind === 'timeout') return both(say('timeout', { n: Math.max(1, Math.round((r.waited ?? FETCH_LIMIT_MS) / 1000)) }, lang), check)
  if (r.kind === 'odd' || r.unsure) {
    const why = r.kind === 'odd' ? say('badReply', {}, lang) : fullStop(r.error, lang)
    return both(say(`${tool}Unsure` as TextKey, { error: why }, lang), check)
  }
  return say(`${tool}Deny` as TextKey, { error: fullStop(r.error, lang) }, lang)
}

// 等卡片回答的那几次没成：服务的整句照给（去掉句末的标点，confirmFail 这几句自己接「。」）；连不上、超时、回话不对的只说连接断了（不给原文）
function waitError(r: Fail): string {
  return r.kind ? say('waitLost') : r.error.trimEnd().replace(/[。！？.!?]$/, '')
}

async function setStatus($: Engine, patch: Partial<InkpadStatus>) {
  const now = await read($, status)
  const next = { ...now, ...patch }
  const changed = (Object.keys(patch) as (keyof InkpadStatus)[]).some(k => now[k] !== next[k])
  if (changed) await update($, status, () => next)
}

async function applyStatus($: Engine, d: Record<string, unknown>) {
  if (typeof d.submissionsDir === 'string') ctx.submissionsDir = d.submissionsDir
  if (typeof d.protocol === 'string') ctx.protocol = d.protocol
  if (asLang(d.aiLang)) ctx.aiLang = asLang(d.aiLang) as Lang
  // 服务不认得这个对话（known 为 false：刚重启、还没重新登记）时回的规则是它先给的，不拿它盖掉手里钉住的（2026-12-14）
  const fresh = d.known !== false
  if (fresh && asLang(d.rulesLang)) ctx.rulesLang = asLang(d.rulesLang) as Lang
  if (fresh && typeof d.rulesPinned === 'boolean' && typeof d.protocol === 'string') ctx.rulesPinned = d.rulesPinned
  if (Array.isArray(d.skipDirs)) ctx.skipDirs = d.skipDirs.filter((x): x is string => typeof x === 'string')
  await setStatus($, {
    online: true,
    url: typeof d.url === 'string' ? d.url : undefined,
    qr: typeof d.qr === 'string' ? d.qr : undefined,
    tabletOnline: Boolean(d.tabletOnline),
    isTarget: Boolean(d.isTarget),
    targetLabel: typeof d.targetLabel === 'string' ? d.targetLabel : '',
    targetNb: typeof d.targetNb === 'string' ? d.targetNb : '',
    targetLocal: Boolean(d.targetLocal),
    targetUnset: Boolean(d.targetUnset),
    stableUrl: typeof d.stableUrl === 'string' ? d.stableUrl : undefined,
    sessions: typeof d.sessions === 'number' ? d.sessions : 0,
  })
}

async function ping($: Engine): Promise<boolean> {
  const r = await call($, 'GET', '/bridge/ping')
  return r.ok && r.data.app === 'inkthink'
}

// 服务没在运行就用 server_command 在后台启动它（launch.py 让它脱离本会话、一直运行到关机）。
// 只在用户执行 /ink 时调用：开新对话不会自动把服务开到局域网上。
// auto：服务意外停了、插件自动重启时为 true，带上 --auto：用户自己停的（/ink stop 或二维码页上的「停止服务」）就不重启
async function ensureServer($: Engine, auto = false): Promise<boolean> {
  if (await ping($)) return true
  if (ctx.distro || !ctx.serverCommand || ctx.spawning) return false
  ctx.spawning = true
  try {
    const run = await $.process.run(splitArgv(ctx.serverCommand).concat(auto ? ['--auto'] : []), { timeoutMs: 20000 })
    if (run.exitCode !== 0) $.ui.log(`inkpad：启动草稿纸服务失败：${run.stderr.trim()}`, { to: 'debug' })
  } catch (err) {
    $.ui.log(`inkpad：启动草稿纸服务失败：${String(err)}`, { to: 'debug' })
  } finally {
    ctx.spawning = false
  }
  return ping($)
}

// 登记（或重新登记）这个对话。顺带报平板「这本发往」的列表上认对话用的几样（拿不到的不报，服务也不另编）：
// 对话什么时候开的（$.session.usage() 的 startedAt）、对话记录里最后一句用户打的话、这个对话里执行过 /ink 没有
async function hello($: Engine) {
  // lang：这个对话明说过语言（/ink en、/ink zh）才带，每次都带（服务重启后不记得）
  // rulesLang：从服务拿到过钉住的规则以后才带（服务重启后照它钉回去，见 server.py Bridge.hello）
  const r = await call($, 'POST', '/bridge/hello', {
    sid: ctx.sid, label: ctx.label, cwd: toWindows(ctx.cwd, ctx.distro), ...(await sessionFacts($)), ...(ctx.lang ? { lang: ctx.lang } : {}),
    ...(ctx.rulesPinned && ctx.protocol ? { rulesLang: ctx.rulesLang } : {}),
  })
  if (r.ok) await applyStatus($, r.data)
}

async function sessionFacts($: Engine): Promise<{ started?: number; hint?: string; ink?: true }> {
  const out: { started?: number; hint?: string; ink?: true } = {}
  const u = await $.session.usage().catch(() => null)
  if (u && typeof u.startedAt === 'number' && u.startedAt > 0) out.started = Math.round(u.startedAt)
  const msgs = await $.session.messages().catch(() => null)
  if (Array.isArray(msgs)) {
    for (let i = msgs.length - 1; i >= 0; i--) {
      const m = msgs[i]
      const h = m && m.role === 'user' ? hintOf(m.text ?? '') : undefined
      if (h) {
        out.hint = h
        break
      }
    }
  }
  if (ctx.serverWanted) out.ink = true
  return out
}

// 一句用户打的话的开头（第一行，最多 40 个字）：引擎附在消息里的标签块（<…>…</…>）先去掉；
// 斜杠命令、草稿纸的投递（【草稿纸…】开头，英文的是 [ThinkPaper…] 开头）不算
function hintOf(text: string): string | undefined {
  const plain = text.replace(/<([A-Za-z][\w-]*)[^>]*>[\s\S]*?<\/\1>/g, '').trim()
  const line = (plain.split('\n')[0] ?? '').trim()
  if (!line || line.startsWith('/') || line.startsWith('<') || line.startsWith('【草稿纸') || line.startsWith('[ThinkPaper')) return undefined
  return line.slice(0, 40)
}

async function refresh($: Engine) {
  const r = await call($, 'GET', `/bridge/status?sid=${encodeURIComponent(ctx.sid)}`)
  if (r.ok) await applyStatus($, r.data)
}

// 这一轮到哪一步了（排队、Claude 在看、在改文件、结束）：服务转给平板显示，并记下时刻
async function progress($: Engine, id: string, stage: string) {
  if (!id || ctx.reported.has(`${id}:${stage}`)) return
  ctx.reported.add(`${id}:${stage}`)
  await call($, 'POST', '/bridge/progress', { sid: ctx.sid, id, stage })
}

const SUB_IN_TEXT = /submission="(\d{8}-\d{6}-[0-9a-f]{4})"/
// 改文件、跑命令的工具：这一轮在做重活
const WORK_TOOLS = new Set(['Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Bash', 'PowerShell', TOOL_IMPORT, TOOL_EDIT])

// 开新对话时：服务在运行就登记上，不在就安静地等（轮询会每半分钟再试一次）
async function connect($: Engine) {
  if (await ping($)) await hello($)
  else await setStatus($, { online: false })
}

async function claim($: Engine) {
  await call($, 'POST', '/bridge/claim', { sid: ctx.sid })
  await refresh($)
}

async function tick($: Engine) {
  // 一次轮询超过 15 秒还没回来（服务在请求中途被重启时，请求可能一直挂着）：当作卡住，放行下一次
  if (ctx.busy && Date.now() - ctx.busySince < 15000) return
  if (!ctx.sid) return
  ctx.busy = true
  ctx.busySince = Date.now()
  try {
    const r = await call($, 'GET', `/bridge/poll?sid=${encodeURIComponent(ctx.sid)}&ack=1`)
    if (!r.ok) {
      ctx.failures++
      if (ctx.failures === 1) await setStatus($, { online: false, tabletOnline: false })
      if (ctx.failures % 20 === 0) {
        // 每 30 秒试一次：服务还在就重新登记；不在了、而这个对话执行过 /ink，就把它重新拉起来
        if (await ping($)) await hello($)
        else if (ctx.serverWanted && (await ensureServer($, true))) await hello($)
      }
      return
    }
    ctx.failures = 0
    if (r.data.unknown) {
      await hello($) // 服务重启过，重新登记
      return
    }
    const sub = r.data.submission as { id: string; text: string } | undefined
    if (sub && ctx.entered.has(sub.id)) {
      // 早已交进对话、服务又给一次：上次那句「收到」丢了。只补一次，不再交一遍（不补的话平板上一直写着「已发送」）
      await call($, 'POST', '/bridge/ack', { sid: ctx.sid, id: sub.id })
    } else if (sub && !ctx.delivered.has(sub.id)) {
      ctx.delivered.add(sub.id)
      await setStatus($, { lastSubmission: Date.now() })
      $.ui.toast('收到草稿纸上的输入')
      // 不等它：对话正忙时要排到这一轮结束，期间轮询照常进行
      void deliver($, sub)
    }
    ctx.ticks++
    if (ctx.ticks % 4 === 0) await refresh($)
  } finally {
    ctx.busy = false
  }
}

function joinPath(dir: string, name: string): string {
  const sep = dir.includes('\\') || /^[a-zA-Z]:/.test(dir) ? '\\' : '/'
  return dir.replace(/[\\/]+$/, '') + sep + name
}

function localPath(p: string): string {
  return /^([a-zA-Z]:[\\/]|[\\/]{2}|\/)/.test(p) ? p : joinPath(ctx.cwd, p)
}

function absPath(p: string): string {
  return toWindows(localPath(p), ctx.distro)
}

// 列出项目文件夹里的图片和文档（深度和目录数有上限，跳过隐藏目录、依赖目录和草稿纸自己的数据）
async function listOfferable($: Engine, dir: string, depth: number, out: Map<string, number>, budget: { dirs: number }) {
  if (budget.dirs <= 0 || ctx.skipDirs.some(d => isUnder(dir, d))) return
  budget.dirs--
  const entries = await $.fs.list(dir).catch(() => [])
  for (const e of entries) {
    const full = joinPath(dir, e.name)
    if (e.kind === 'file' && OFFER_EXT.test(e.name) && !TEMP_NAME.test(e.name)) out.set(full, e.mtimeMs)
    else if (e.kind === 'dir' && depth < SCAN_DEPTH && !SKIP_DIR.test(e.name)) await listOfferable($, full, depth + 1, out, budget)
  }
}

async function snapshotFiles($: Engine): Promise<Map<string, number>> {
  const out = new Map<string, number>()
  if (ctx.cwd) await listOfferable($, ctx.cwd, 0, out, { dirs: SCAN_MAX_DIRS })
  return out
}

// 一轮结束：和上一轮末的清单比，新出现的（图片/文档改过的也算）报给服务，平板上弹出「加到草稿纸 / 忽略」
async function offerNewFiles($: Engine) {
  if (!ctx.offerFiles || ctx.scanning || !ctx.cwd) return
  ctx.scanning = true
  try {
    const now = await snapshotFiles($)
    const before = ctx.known
    ctx.known = now
    const files: { path: string; mtimeMs: number }[] = []
    if (before) {
      for (const [path, mtime] of now) {
        const old = before.get(path)
        if (old === undefined || (old !== mtime && PAGE_EXT.test(path))) files.push({ path, mtimeMs: mtime })
      }
    }
    for (const path of ctx.written) {
      if (!now.has(path)) files.push({ path, mtimeMs: 0 })
    }
    ctx.written.clear()
    let fresh = files.filter(f => !(ctx.submissionsDir && isUnder(f.path, ctx.submissionsDir)) && !ctx.skipDirs.some(d => isUnder(f.path, d)))
    // 这一轮生成了 PPT/Word/PDF 时，同一轮的图片多半是文档里用的素材：只报文档
    if (fresh.some(f => DOC_EXT.test(f.path))) fresh = fresh.filter(f => !IMAGE_EXT.test(f.path))
    if (fresh.length) await call($, 'POST', '/bridge/offer', {
      sid: ctx.sid, files: fresh.slice(0, 20).map(f => ({ ...f, path: toWindows(f.path, ctx.distro) })),
    })
  } finally {
    ctx.scanning = false
  }
}

// 连上服务时先记下现有文件（只做一次），之前就有的不会被当成新的
async function baselineFiles($: Engine) {
  if (!ctx.offerFiles || ctx.known || ctx.scanning) return
  ctx.scanning = true
  try {
    ctx.known = await snapshotFiles($)
  } finally {
    ctx.scanning = false
  }
}

// 一条投递交进对话。交进去后告诉服务收到了，服务才删；交不进去就放掉这个编号，服务过一会儿再给
async function deliver($: Engine, sub: { id: string; text: string }) {
  if (ctx.turnActive) void progress($, sub.id, 'queued') // 对话正忙：排到这一轮结束
  await $.prompt
    .submit({ text: sub.text, asUser: true })
    .then(() => { ctx.entered.add(sub.id) })
    .then(() => call($, 'POST', '/bridge/ack', { sid: ctx.sid, id: sub.id }))
    .catch(() => ctx.delivered.delete(sub.id))
}

// 确认卡片等不到回答时告诉 Claude 的话（表里的 confirmLate）：等了多久、接下来怎么办（2026-11-16 规则瘦身：这几句从固定说明挪到这里，只在用到时出现）
async function waitConfirm($: Engine, id: string): Promise<string> {
  // 共等约 45 秒（25 + 20）：这一轮不久卡着；最后一次还没答，之后的回答作为新消息送进对话
  for (let k = 0; k < 2; k++) {
    const r = await call($, 'POST', '/bridge/confirm-wait', { id, wait: k ? 20 : 25, last: k === 1 })
    if (!r.ok) {
      // 这一次断了：补问一次、记下「不等了」。这中间用户答了就当场拿到；之后答的照样作为新消息送来（以前哪儿都不去）
      const again = await call($, 'POST', '/bridge/confirm-wait', { id, wait: 0, last: true, recover: true })
      if (again.ok && typeof again.data.text === 'string') return again.data.text
      return say('confirmFail', { error: waitError(r) })
    }
    if (typeof r.data.text === 'string') return r.data.text
  }
  return say('confirmLate')
}

// 问话卡片（ink_ask）：一次最多挂 25 秒，连着等几次，共约一分半；最后一次还没答，之后的回答作为新消息送进对话（表里的 askPending）
const ASK_WAITS = [25, 25, 25, 15]

async function waitAsk($: Engine, id: string): Promise<string> {
  for (let k = 0; k < ASK_WAITS.length; k++) {
    const last = k === ASK_WAITS.length - 1
    const r = await call($, 'POST', '/bridge/ask-wait', { id, wait: ASK_WAITS[k], last })
    if (!r.ok) {
      // 中途出错：记一下「不等了」，用户之后的回答照样作为新消息送来（服务也连不上时，卡片记在服务的文件里，重启后同样送来）
      const again = await call($, 'POST', '/bridge/ask-wait', { id, wait: 0, last: true, recover: true })
      if (again.ok && typeof again.data.text === 'string') return again.data.text
      return say('askFail', { error: waitError(r), pending: say('askPending') })
    }
    if (typeof r.data.text === 'string') return r.data.text
  }
  return say('askPending')
}

// 改文件前问「覆盖还是另存」（ink_edit 没带 mode）：和问话卡片一样连着等约一分半；用户选了，服务当场留底或另存，返回该改哪个文件。
// 最后一次还没选：服务记下「不等了」，之后的选择作为一条新消息送来（让 Claude 带上 mode 再调一次；表里的 editPending）
async function waitEdit($: Engine, id: string): Promise<string> {
  let pending = ''
  for (let k = 0; k < ASK_WAITS.length; k++) {
    const last = k === ASK_WAITS.length - 1
    const r = await call($, 'POST', '/bridge/edit-wait', { id, wait: ASK_WAITS[k], last })
    if (!r.ok) {
      const again = last ? null : await call($, 'POST', '/bridge/edit-wait', { id, wait: 0, last: true })
      if (again?.ok && typeof again.data.text === 'string') return again.data.text
      return say('editFail', { error: waitError(r), pending: say('editPending') })
    }
    if (typeof r.data.text !== 'string') continue
    if (!r.data.pending) return r.data.text // 选了（已备份或另存好）、忽略了、或卡片撤下了
    pending = r.data.text
  }
  return pending || say('editPending')
}

type Json = null | boolean | number | string | Json[] | { [key: string]: Json }
type Tool = Parameters<Engine['tool']['register']>[0]

// 与 tool_text.py 一致：缺了这家的分支就略过，@order 只调整列出的键的次序。
function forClaude(node: Json): Json | undefined {
  if (Array.isArray(node)) return node.map(forClaude).filter(value => value !== undefined)
  if (node === null || typeof node !== 'object') return node
  if ('@host' in node) {
    const choices = node['@host'] as Record<string, Json>
    for (const [hosts, value] of Object.entries(choices)) {
      if (hosts.split(',').includes('claude')) return forClaude(value)
    }
    return undefined
  }
  const order = '@order' in node ? forClaude(node['@order']) as string[] | undefined : undefined
  const result: Record<string, Json> = {}
  for (const key of new Set([...(order ?? []), ...Object.keys(node)])) {
    if (key === '@order') continue
    const value = forClaude(node[key])
    if (value !== undefined) result[key] = value
  }
  return result
}

// 注册工具时用哪种语言的说明：这个对话明说过的 → 服务 /bridge/ping 的 aiLang（等得很短）→ 中文。
// 工具只在启动时注册一次，之后改语言（/ink en、平板换语言）也改不到已经注册的说明
async function startupLang($: Engine): Promise<Lang> {
  if (ctx.lang) return ctx.lang
  const r = await call($, 'GET', '/bridge/ping', undefined, PING_LANG_MS)
  const lang = r.ok ? asLang(r.data.aiLang) : ''
  if (lang) ctx.aiLang = lang
  return lang || 'zh'
}

async function registerTools($: Engine, lang: Lang) {
  const tools = forClaude(lang === 'en' ? TOOL_TEXT_EN : TOOL_TEXT) as Record<string, Omit<Tool, 'name'>>
  for (const [name, tool] of Object.entries(tools)) {
    await $.tool.register({ name, ...tool })
  }
  await $.command.register({
    name: 'ink',
    description: '手写草稿纸：显示平板二维码和连接状态；/ink here 让平板上开着的那本发到这个对话；/ink stop 停止服务；/ink en、/ink zh 让 AI 读的话用英文或中文',
    argumentHint: '[here|stop|en|zh]',
  })
}

// 启动：取会话 ID、注册工具、连服务、开始轮询。会话开始时调用；插件在会话中途被重新加载时
// 不会再有「会话开始」，所以用户输入、一轮开始/结束、调用工具或 /ink 时也都补一次。
async function ensureStarted($: Engine, cwd?: string) {
  if (ctx.tokenFile) await prepareWsl($)
  if (ctx.started) return
  ctx.started = true
  try {
    ctx.sid = await $.session.id()
    // 项目根目录：在对话里 cd 到别处不会变（session.cwd 会跟着变，平板上的名字就成了别的文件夹）
    ctx.cwd = cwd ?? ((await $.session.root().catch(() => '')) || (await $.session.cwd()))
    ctx.label = basename(ctx.cwd)
    await registerTools($, await startupLang($))
    void connect($)
      .then(() => baselineFiles($))
      .catch(() => undefined)
    $.clock.every(1500, () => {
      void tick($)
    })
  } catch (err) {
    ctx.started = false
    throw err
  }
}

export const register: Register = (on, options) => {
  ctx.base = String(options.server_url || DEFAULT_URL).replace(/\/+$/, '')
  ctx.tokenFile = String(options.token_file || '').trim()
  ctx.serverCommand = String(options.server_command || '').trim()
  ctx.offerFiles = String(options.offer_new_files ?? 'true') !== 'false'

  on('session.start', async ($, e, next) => {
    const started = await next(e)
    // 不按 surface/isInteractive 过滤：VS Code 扩展是程序宿主，会话开始时报的是「无界面、非交互」，和 claude -p 一样
    await ensureStarted($, e.cwd)
    return started
  })

  on('turn.start', async ($, e, next) => {
    await ensureStarted($).catch(() => undefined)
    if (!e.agentId) {
      ctx.turnActive = true
      ctx.current = SUB_IN_TEXT.exec(e.text ?? '')?.[1] ?? '' // 这一轮是在回哪次投递
    }
    return next(e)
  })

  // 这一轮在回投递时：读了投递的图＝Claude 在看；改文件、跑命令＝在做重活
  on('tool.call', async ($, e, next) => {
    if (ctx.current) {
      const input = e as unknown as { tool?: string; file_path?: unknown }
      if (input.tool === 'Read' && typeof input.file_path === 'string' && ctx.submissionsDir && isUnder(input.file_path, ctx.submissionsDir)) {
        void progress($, ctx.current, 'reading')
      } else if (input.tool && WORK_TOOLS.has(input.tool)) {
        void progress($, ctx.current, 'working')
      }
    }
    return next(e)
  })

  on('session.end', async ($, e, next) => {
    if (ctx.sid) await call($, 'POST', '/bridge/bye', { sid: ctx.sid })
    return next(e)
  })

  // 用户在这个对话里打字（终端是 composer，VS Code 等宿主是 sdk）：平板默认就发到这里
  on('prompt.submit', async ($, e, next) => {
    await ensureStarted($).catch(() => undefined)
    const typed = e.origin.kind === 'composer' || e.origin.kind === 'sdk' || e.origin.kind === 'bridge'
    // 顺带报这句话的开头：平板上同一个文件夹开着几个对话时靠它认（斜杠命令不算）
    const hint = hintOf(e.text ?? '')
    if (ctx.sid && typed && (await read($, status)).online) await call($, 'POST', '/bridge/active', { sid: ctx.sid, hint })
    return next(e)
  })

  // 每轮结束：报这一轮结束了，并把这一轮新生成的图片/文档报给平板（子代理的一轮不算）
  on('turn.complete', async ($, e, next) => {
    const done = await next(e)
    await ensureStarted($).catch(() => undefined)
    if (e.agentId) return done
    ctx.turnActive = false
    if (ctx.current) void progress($, ctx.current, 'done')
    ctx.current = ''
    if (ctx.sid && (await read($, status)).online) void offerNewFiles($).catch(() => undefined) // 不让找文件拖住这一轮的结束
    return done
  })

  on('tool.call', { tool: 'Write' }, async ($, e, next) => {
    const done = await next(e)
    const path = (e as unknown as { file_path?: unknown }).file_path
    if (ctx.offerFiles && typeof path === 'string' && OFFER_EXT.test(path)) ctx.written.add(localPath(path))
    return done
  })

  // 服务连得上时，在系统提示词末尾加上草稿纸的固定说明（服务给的；没给就什么也不加）
  on('prompt.compose', async ($, e, next) => {
    const composed = await next(e)
    const st = await read($, status)
    if (!st.online || !ctx.protocol) return composed
    // WSL 环境追加的三句跟固定规则一样按这个对话钉住的语言（rulesLang），不跟每页的语言走
    const text = ctx.distro ? ctx.protocol + say('wsl', { distro: ctx.distro }, ctx.rulesLang) : ctx.protocol
    return { sections: [...composed.sections, { id: 'inkpad:protocol', text, scope: 'session' as const }] }
  })

  // 读取草稿纸投递的图片不必每次问
  on('tool.check', { tool: 'Read' }, async ($, e, next) => {
    const input = e.input as { file_path?: unknown } | null
    if (ctx.submissionsDir && input && typeof input.file_path === 'string') {
      const st = await $.fs.stat(input.file_path, { resolve: true }).catch(() => null)
      if (st?.realPath && isUnder(st.realPath, ctx.submissionsDir)) {
        return { decision: 'allow' as const, reason: 'inkpad：读取草稿纸投递的图片' }
      }
    }
    return next(e)
  })

  on('tool.call', { tool: TOOL_REPLY }, async ($, e) => {
    await ensureStarted($).catch(() => undefined)
    const args = e as unknown as { submission?: unknown; page?: unknown; items?: unknown }
    const r = await call($, 'POST', '/bridge/reply', {
      sid: ctx.sid,
      submission: typeof args.submission === 'string' && args.submission ? args.submission : undefined,
      page: typeof args.page === 'number' ? args.page : undefined,
      items: Array.isArray(args.items)
        ? args.items.map((it: any) => (it && it.type === 'figure' && typeof it.path === 'string' ? { ...it, path: absPath(it.path) } : it))
        : [],
    })
    if (!r.ok) return { deny: failSay(r, 'reply') }
    const later = r.data.tabletOnline ? '' : say('replyLater')
    // 服务把关时查出来的（短批注写长了收成圈号、缺理由的批改符号退回、还缺哪几组的读法……）：原样接在后面，一条一行
    const notes = Array.isArray(r.data.notes) ? r.data.notes.filter((s): s is string => typeof s === 'string' && s !== '') : []
    return { result: say('replyDone', { page: String(r.data.page ?? ''), count: String(r.data.count), later, notes: notes.map(s => `\n${s}`).join('') }) }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: say('pluginError') }))

  on('tool.call', { tool: TOOL_SHOW }, async ($, e) => {
    await ensureStarted($).catch(() => undefined)
    const args = e as unknown as { path?: unknown; page?: unknown; title?: unknown }
    if (typeof args.path !== 'string' || !args.path) return { deny: say('noPath') }
    const r = await call($, 'POST', '/bridge/show', {
      sid: ctx.sid,
      path: absPath(args.path),
      page: typeof args.page === 'number' ? args.page : undefined,
      title: typeof args.title === 'string' ? args.title : undefined,
    })
    if (!r.ok) return { deny: failSay(r, 'show') }
    // 推到这个对话所在项目文件夹自己的那本（服务回本子名 nbTitle；2026-11-17 起不再是一本公用的）
    const book = typeof r.data.nbTitle === 'string' && r.data.nbTitle ? r.data.nbTitle : say('showDefaultBook')
    const later = r.data.tabletOnline ? say('tabletPrompt') : say('showLaterOffline', { book })
    return {
      result: say('showDone', { title: String(r.data.title), book, page: Number(r.data.page) + 1, later }),
    }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: say('pluginError') }))

  on('tool.call', { tool: TOOL_IMPORT }, async ($, e) => {
    await ensureStarted($).catch(() => undefined)
    const args = e as unknown as { path?: unknown; title?: unknown; replace?: unknown; as_new?: unknown }
    if (typeof args.path !== 'string' || !args.path) return { deny: say('noPath') }
    const r = await call($, 'POST', '/bridge/import', {
      sid: ctx.sid,
      path: absPath(args.path),
      title: typeof args.title === 'string' ? args.title : undefined,
      replace: typeof args.replace === 'string' && args.replace ? args.replace : undefined,
      as_new: args.as_new === true,
    })
    if (!r.ok) return { deny: failSay(r, 'import') }
    const later = r.data.tabletOnline ? say('tabletPrompt') : say('importLaterOffline')
    if (typeof r.data.updated === 'string') {
      // 原文件在上次导入之后改过、留底里却没有记录（多半是没先调 ink_edit）：服务给一句提醒，接在后面（不拦）
      const remind = typeof r.data.remind === 'string' && r.data.remind ? `\n${r.data.remind}` : ''
      return { result: sayN('importUpdated', r.data.pages, { title: String(r.data.title), pages: String(r.data.pages), updated: r.data.updated, remind }) }
    }
    return { result: sayN('importDone', r.data.pages, { title: String(r.data.title), pages: String(r.data.pages), later }) }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: say('pluginError') }))

  on('tool.call', { tool: TOOL_SNAPSHOT }, async $ => {
    await ensureStarted($).catch(() => undefined)
    const r = await call($, 'POST', '/bridge/snapshot', { sid: ctx.sid, wait: 15 })
    if (!r.ok) return { deny: failSay(r, 'fetch') }
    return { result: String(r.data.text) }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: say('pluginError') }))

  on('tool.call', { tool: TOOL_SCAN }, async ($, e) => {
    await ensureStarted($).catch(() => undefined)
    const args = e as unknown as { nb?: unknown; pages?: unknown; only_new?: unknown; region?: unknown }
    const r = await call($, 'POST', '/bridge/scan', {
      sid: ctx.sid,
      nb: typeof args.nb === 'string' && args.nb ? args.nb : undefined,
      pages: Array.isArray(args.pages) ? args.pages.filter(p => typeof p === 'number') : undefined,
      only_new: args.only_new === true,
      region: Array.isArray(args.region) && args.region.length === 2 ? args.region : undefined,
    })
    if (!r.ok) return { deny: failSay(r, 'fetch') }
    return { result: String(r.data.text) }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: say('pluginError') }))

  on('tool.call', { tool: TOOL_CONFIRM }, async ($, e) => {
    await ensureStarted($).catch(() => undefined)
    const args = e as unknown as { submission?: unknown; page?: unknown; questions?: unknown }
    if (!Array.isArray(args.questions) || !args.questions.length) return { deny: say('noQuestions') }
    const r = await call($, 'POST', '/bridge/confirm', {
      sid: ctx.sid,
      submission: typeof args.submission === 'string' && args.submission ? args.submission : undefined,
      page: typeof args.page === 'number' ? args.page : undefined,
      questions: args.questions,
    })
    if (!r.ok) return { deny: failSay(r, 'confirm') }
    const id = String(r.data.id)
    // 服务的 note（哪几处没放上卡片、哪几处的框裁过、回答怎么对题；已按对话语言）：不管下面走哪条路，都放在最前面（2026-12-15）
    const note = typeof r.data.note === 'string' ? r.data.note.trim() : ''
    const noted = (text: string) => (note ? `${note}\n${text}` : text)
    if (!r.data.tabletOnline) {
      const w = await call($, 'POST', '/bridge/confirm-wait', { id, wait: 0, last: true }) // 只记一下「不等了」，没成也不改口
      if (w.ok && typeof w.data.text === 'string') return { result: noted(w.data.text) } // 用户恰好这时答了：回答只在这句回话里
      return { result: noted(say('confirmOffline')) }
    }
    $.ui.toast('在平板上确认字迹')
    return { result: noted(await waitConfirm($, id)) }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: say('pluginError') }))

  // 问话卡片：问题等约一分半（没答就停手等着，之后的回答作为新消息送来）；结果发出去就返回；平板不在线马上改在对话里
  on('tool.call', { tool: TOOL_ASK }, async ($, e) => {
    await ensureStarted($).catch(() => undefined)
    const args = e as unknown as { question?: unknown; options?: unknown; handwrite?: unknown; result?: unknown }
    const question = typeof args.question === 'string' ? args.question.trim() : ''
    const result = typeof args.result === 'string' ? args.result.trim() : ''
    if (!question && !result) return { deny: say('askNeedOne') }
    if (question && result) return { deny: say('askOnlyOne') }
    const options = Array.isArray(args.options) ? args.options.filter((o): o is string => typeof o === 'string' && o.trim() !== '') : []
    if (options.length > 4) return { deny: say('askTooMany') }
    const r = await call($, 'POST', '/bridge/ask', {
      sid: ctx.sid,
      ...(question ? { question, options, handwrite: args.handwrite !== false } : { result }),
    })
    if (!r.ok) return { deny: failSay(r, 'ask') }
    if (r.data.offline) {
      return { result: question ? say('askOfflineQuestion') : say('askOfflineResult') }
    }
    if (result) return { result: say('askResultShown') }
    $.ui.toast('在平板上回答 Claude 的问题')
    return { result: await waitAsk($, String(r.data.id)) }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: say('pluginError') }))

  // 改文件之前（ink_edit）：带 mode 直接办（覆盖前留底 / 另存一份）；没带就在平板顶上问覆盖还是另存，等约一分半；
  // 平板不在线马上告诉 Claude 改在对话里问。留底没做成等出错：deny，Claude 不要动文件
  on('tool.call', { tool: TOOL_EDIT }, async ($, e) => {
    await ensureStarted($).catch(() => undefined)
    const args = e as unknown as { path?: unknown; mode?: unknown }
    if (typeof args.path !== 'string' || !args.path) return { deny: say('editNoPath') }
    const mode = args.mode === 'overwrite' || args.mode === 'saveas' ? args.mode : undefined
    if (args.mode !== undefined && args.mode !== null && args.mode !== '' && !mode) {
      return { deny: say('editBadMode') }
    }
    const r = await call($, 'POST', '/bridge/edit', { sid: ctx.sid, path: absPath(args.path), ...(mode ? { mode } : {}) })
    if (!r.ok) return { deny: failSay(r, 'edit') }
    if (typeof r.data.ask === 'string' && r.data.ask) {
      $.ui.toast('在平板上选覆盖还是另存')
      return { result: await waitEdit($, r.data.ask) }
    }
    return { result: String(r.data.text ?? '') }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: say('pluginError') }))

  on('command.run', { command: 'ink' }, async ($, e) => {
    if (e.args.trim() === 'stop') { // 停止服务：平板连不上，插件也不自动重启，直到下次 /ink
      ctx.serverWanted = false
      const r = await call($, 'POST', '/bridge/stop', {})
      await setStatus($, { online: false, tabletOnline: false })
      return { text: r.ok ? say('inkStopped') : say('inkNotRunning') }
    }
    // /ink en、/ink zh：这个对话明说 AI 读的话用哪种语言（下面 hello 带给服务；之后每次登记都带）。
    // 先记下再补启动：插件这时才启动的（会话中途重新加载），注册工具也按它
    const said = asLang(e.args.trim())
    if (said) ctx.lang = said
    await ensureStarted($).catch(() => undefined)
    if (e.args.trim() === 'here' && ctx.sid) await call($, 'POST', '/bridge/claim', { sid: ctx.sid })
    if (!(await ensureServer($))) {
      await setStatus($, { online: false })
      if (ctx.distro) return { text: say('inkWslDown') }
      return { text: say('inkDown') }
    }
    ctx.serverWanted = true
    await hello($)
    await $.ui.open({ id: PANE, title: '手写草稿纸' })
    const st = await read($, status)
    const nb = st.targetNb ? say('nbName', { name: st.targetNb }) : ''
    // 平板上开着的是「只在本地」的本子：这句话进的是对话，不带它的名字（2026-11-17 用户定）
    const where = st.targetLocal
      ? say('whereLocal')
      : st.isTarget
      ? (nb ? say('whereTarget', { book: nb }) : say('whereTargetAny'))
      : st.targetUnset
      ? // 没选过对话的本子、连着不止一个对话：不替用户定发给谁（2026-11-17 用户定）
        say('whereUnset', { book: nb || say('thisOpenBook') })
      : say('whereOther', { book: nb || say('thisBook'), label: st.targetLabel || say('noLabel') })
    const stable = st.stableUrl ? say('stable', { url: st.stableUrl }) : ''
    // 「出门也能用」开着时服务给的是 https 的页面地址（2026-12-13）：在家、出门都用它，不说「同一个 Wi-Fi」
    const away = String(st.url ?? '').startsWith('https://')
    const how = away ? say('howAway') : say('howLan', { stable })
    return { text: say('inkOpen', { url: st.url ?? '', how, where }) }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const st = await read($, status)
    const lines = [
      st.online ? '服务已连接' : '服务未连接',
      st.tabletOnline ? '平板在线' : '平板未打开',
      st.targetLocal
        ? '平板上开着的这一本只在本地，不发给 Claude'
        : st.isTarget
        ? `平板${st.targetNb ? `上《${st.targetNb}》` : ''}发送的内容会进入这个对话`
        : st.targetUnset
        ? `平板上${st.targetNb ? `《${st.targetNb}》` : '这本'}还没选发往哪个对话（点「AI」时在平板上选）`
        : `平板上${st.targetNb ? `《${st.targetNb}》` : '这本'}发往：${st.targetLabel || '（无）'}`,
    ]
    if (e.surface === 'terminal') {
      const { Box, Text, Button } = $.ui.resolve(e)
      return (
        <Box flexDirection="column">
          <Text bold>手写草稿纸</Text>
          {lines.map(t => (
            <Text>{t}</Text>
          ))}
          {st.url ? <Text>平板打开：{st.url}</Text> : null}
          {st.stableUrl ? <Text>固定地址（IP 变了也能用）：{st.stableUrl}</Text> : null}
          {st.online && !st.isTarget && !st.targetLocal ? <Button key="claim" label="这本改发到这个对话" onPress={() => claim($)} /> : null}
        </Box>
      )
    }
    const { Box, Text, Button, Svg } = $.ui.resolve(e)
    return (
      <Box flexDirection="column">
        <Text bold>手写草稿纸</Text>
        {lines.map(t => (
          <Text dimColor>{t}</Text>
        ))}
        {st.qr ? <Svg source={st.qr} alt={`扫码打开草稿纸：${st.url ?? ''}`} width={180} height={180} /> : null}
        {st.url ? <Text>{st.url}</Text> : null}
        {st.stableUrl ? <Text dimColor>固定地址（IP 变了也能用）：{st.stableUrl}</Text> : null}
        {st.online && !st.isTarget && !st.targetLocal ? <Button key="claim" label="这本改发到这个对话" onPress={() => claim($)} /> : null}
      </Box>
    )
  })
}
