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
import { routeGateway, toWindows, translateReply } from './wsl'

const PANE = 'inkpad'
const DEFAULT_URL = 'http://127.0.0.1:8765'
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
type Reply = { ok: true; data: Record<string, unknown> } | { ok: false; error: string }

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
  if (!distro || /[\\/\r\n]/.test(distro)) throw new Error('读不到 WSL 发行版名称')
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
    throw new Error('读不到有效的本机令牌')
  }
}

async function call($: Engine, method: 'GET' | 'POST', path: string, body?: unknown): Promise<Reply> {
  const headers: Record<string, string> = body === undefined ? {} : { 'Content-Type': 'application/json' }
  const send = () => {
    if (ctx.distro) headers['X-Bridge-Token'] = ctx.token
    return $.http.fetch(ctx.base + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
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
    try {
      data = r.text ? (JSON.parse(r.text) as Record<string, unknown>) : {}
    } catch {
      data = {}
    }
    if (ctx.distro) {
      if (typeof data.submissionsDir === 'string') ctx.windowsDataDir = data.submissionsDir.replace(/[\\/]submissions[\\/]*$/i, '')
      data = translateReply(data, ctx.windowsDataDir, ctx.distro) as Record<string, unknown>
    }
    if (r.ok) return { ok: true, data }
    return { ok: false, error: String(data.error ?? `HTTP ${r.status}`) }
  } catch (err) {
    // 宿主的异常可能带着请求头；WSL 连接错误只报告配置位置。
    if (ctx.distro) return { ok: false, error: '连不上 Windows 上的草稿纸服务，请检查服务地址和本机令牌文件。' }
    return { ok: false, error: `连不上草稿纸服务（${ctx.base}）：${String(err)}` }
  }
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
  const r = await call($, 'POST', '/bridge/hello', { sid: ctx.sid, label: ctx.label, cwd: toWindows(ctx.cwd, ctx.distro), ...(await sessionFacts($)) })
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
// 斜杠命令、草稿纸的投递（【草稿纸…】开头）不算
function hintOf(text: string): string | undefined {
  const plain = text.replace(/<([A-Za-z][\w-]*)[^>]*>[\s\S]*?<\/\1>/g, '').trim()
  const line = (plain.split('\n')[0] ?? '').trim()
  if (!line || line.startsWith('/') || line.startsWith('<') || line.startsWith('【草稿纸')) return undefined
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
    if (sub && !ctx.delivered.has(sub.id)) {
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
    .then(() => call($, 'POST', '/bridge/ack', { sid: ctx.sid, id: sub.id }))
    .catch(() => ctx.delivered.delete(sub.id))
}

// 确认卡片等不到回答时告诉 Claude 的话：等了多久、接下来怎么办（2026-11-16 规则瘦身：这几句从固定说明挪到这里，只在用到时出现）
const CONFIRM_LATE =
  '等了约 45 秒，用户暂时没有回答（确认卡片还留在平板上，回答后会作为一条新消息【草稿纸·确认】发来）。有要紧读法分歧的地方等回答再答。其余地方先按你的理解继续，并在回复里标明哪处是推测的。'

async function waitConfirm($: Engine, id: string): Promise<string> {
  // 共等约 45 秒（25 + 20）：这一轮不久卡着；最后一次还没答，之后的回答作为新消息送进对话
  for (let k = 0; k < 2; k++) {
    const r = await call($, 'POST', '/bridge/confirm-wait', { id, wait: k ? 20 : 25, last: k === 1 })
    if (!r.ok) return `没等到回答：${r.error}。有要紧读法分歧的地方等回答再答。其余地方先按你的理解继续，并在回复里标明哪处是推测的。`
    if (typeof r.data.text === 'string') return r.data.text
  }
  return CONFIRM_LATE
}

// 问话卡片（ink_ask）：一次最多挂 25 秒，连着等几次，共约一分半；最后一次还没答，之后的回答作为新消息送进对话
const ASK_WAITS = [25, 25, 25, 15]
const ASK_PENDING =
  '用户还没答（卡片留在平板上）。这一轮就停在这里等着：不要替用户选，也不要按哪个选项先做下去；用户答了，答案会作为一条新消息（【草稿纸·回答】）送来。'

async function waitAsk($: Engine, id: string): Promise<string> {
  for (let k = 0; k < ASK_WAITS.length; k++) {
    const last = k === ASK_WAITS.length - 1
    const r = await call($, 'POST', '/bridge/ask-wait', { id, wait: ASK_WAITS[k], last })
    if (!r.ok) {
      // 中途出错：记一下「不等了」，用户之后的回答照样作为新消息送来（服务也连不上时，卡片记在服务的文件里，重启后同样送来）
      const again = last ? null : await call($, 'POST', '/bridge/ask-wait', { id, wait: 0, last: true })
      if (again?.ok && typeof again.data.text === 'string') return again.data.text
      return `没等到回答（${r.error}）。${ASK_PENDING}`
    }
    if (typeof r.data.text === 'string') return r.data.text
  }
  return ASK_PENDING
}

// 改文件前问「覆盖还是另存」（ink_edit 没带 mode）：和问话卡片一样连着等约一分半；用户选了，服务当场留底或另存，返回该改哪个文件。
// 最后一次还没选：服务记下「不等了」，之后的选择作为一条新消息送来（让 Claude 带上 mode 再调一次）
const EDIT_PENDING =
  '用户还没选（卡片留在平板顶上）。这一轮就停在这里等着：不要替用户选，也不要先动这个文件；用户选了，会作为一条新消息（【草稿纸·回答】）送来，到时按消息里说的带上 mode 再调一次 ink_edit。'

async function waitEdit($: Engine, id: string): Promise<string> {
  let pending = ''
  for (let k = 0; k < ASK_WAITS.length; k++) {
    const last = k === ASK_WAITS.length - 1
    const r = await call($, 'POST', '/bridge/edit-wait', { id, wait: ASK_WAITS[k], last })
    if (!r.ok) {
      const again = last ? null : await call($, 'POST', '/bridge/edit-wait', { id, wait: 0, last: true })
      if (again?.ok && typeof again.data.text === 'string') return again.data.text
      return `没等到用户选（${r.error}）。${EDIT_PENDING}`
    }
    if (typeof r.data.text !== 'string') continue
    if (!r.data.pending) return r.data.text // 选了（已备份或另存好）、忽略了、或卡片撤下了
    pending = r.data.text
  }
  return pending || EDIT_PENDING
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

async function registerTools($: Engine) {
  const tools = forClaude(TOOL_TEXT) as Record<string, Omit<Tool, 'name'>>
  for (const [name, tool] of Object.entries(tools)) {
    await $.tool.register({ name, ...tool })
  }
  await $.command.register({
    name: 'ink',
    description: '手写草稿纸：显示平板二维码和连接状态；/ink here 让平板上开着的那本发到这个对话；/ink stop 停止服务',
    argumentHint: '[here|stop]',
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
    await registerTools($)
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
    const text = ctx.distro ? ctx.protocol + '\n这个对话在 WSL 里，草稿纸服务在 Windows 上。' +
      '\n消息里仍用 Windows 写法的路径，读之前把 X:\\… 换成 /mnt/x/…，把 \\\\wsl.localhost\\' + ctx.distro + '\\… 换成 /…。' +
      '\n交给 ink_ 工具的路径照 WSL 里平常的写法给就行。' : ctx.protocol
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
    if (!r.ok) return { deny: `没写成：${r.error}` }
    const later = r.data.tabletOnline ? '' : '（平板现在没打开草稿纸，下次打开那一页时会出现）'
    // 服务把关时查出来的（短批注写长了收成圈号、缺理由的批改符号退回、还缺哪几组的读法……）：原样接在后面，一条一行
    const notes = Array.isArray(r.data.notes) ? r.data.notes.filter((s): s is string => typeof s === 'string' && s !== '') : []
    return { result: `已写到草稿纸：${String(r.data.page ?? '')}，共 ${String(r.data.count)} 条${later}${notes.map(s => `\n${s}`).join('')}` }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: 'inkpad 插件出错，没有完成这次操作' }))

  on('tool.call', { tool: TOOL_SHOW }, async ($, e) => {
    await ensureStarted($).catch(() => undefined)
    const args = e as unknown as { path?: unknown; page?: unknown; title?: unknown }
    if (typeof args.path !== 'string' || !args.path) return { deny: '缺少 path' }
    const r = await call($, 'POST', '/bridge/show', {
      sid: ctx.sid,
      path: absPath(args.path),
      page: typeof args.page === 'number' ? args.page : undefined,
      title: typeof args.title === 'string' ? args.title : undefined,
    })
    if (!r.ok) return { deny: `没推送成：${r.error}` }
    // 推到这个对话所在项目文件夹自己的那本（服务回本子名 nbTitle；2026-11-17 起不再是一本公用的）
    const book = typeof r.data.nbTitle === 'string' && r.data.nbTitle ? r.data.nbTitle : '推送'
    const later = r.data.tabletOnline ? '平板上会弹出提示' : `平板现在没打开草稿纸，打开后在「${book}」那本里`
    return {
      result: `已推到平板：「${String(r.data.title)}」（「${book}」第 ${Number(r.data.page) + 1} 页），${later}。用户圈画后会以【草稿纸】消息发回。`,
    }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: 'inkpad 插件出错，没有完成这次操作' }))

  on('tool.call', { tool: TOOL_IMPORT }, async ($, e) => {
    await ensureStarted($).catch(() => undefined)
    const args = e as unknown as { path?: unknown; title?: unknown; replace?: unknown; as_new?: unknown }
    if (typeof args.path !== 'string' || !args.path) return { deny: '缺少 path' }
    const r = await call($, 'POST', '/bridge/import', {
      sid: ctx.sid,
      path: absPath(args.path),
      title: typeof args.title === 'string' ? args.title : undefined,
      replace: typeof args.replace === 'string' && args.replace ? args.replace : undefined,
      as_new: args.as_new === true,
    })
    if (!r.ok) return { deny: `没导入成：${r.error}` }
    const later = r.data.tabletOnline ? '平板上会弹出提示' : '平板现在没打开草稿纸，打开后在左上角的本子列表里'
    if (typeof r.data.updated === 'string') {
      // 原文件在上次导入之后改过、留底里却没有记录（多半是没先调 ink_edit）：服务给一句提醒，接在后面（不拦）
      const remind = typeof r.data.remind === 'string' && r.data.remind ? `\n${r.data.remind}` : ''
      return { result: `已原地更新《${String(r.data.title)}》（共 ${String(r.data.pages)} 页，用户的手写保留）：${r.data.updated}。平板上改过的页会标出改动处，可对比旧版。${remind}` }
    }
    return { result: `已导入：《${String(r.data.title)}》，共 ${String(r.data.pages)} 页，${later}。` }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: 'inkpad 插件出错，没有完成这次操作' }))

  on('tool.call', { tool: TOOL_SNAPSHOT }, async $ => {
    await ensureStarted($).catch(() => undefined)
    const r = await call($, 'POST', '/bridge/snapshot', { sid: ctx.sid, wait: 15 })
    if (!r.ok) return { deny: `没取到：${r.error}` }
    return { result: String(r.data.text) }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: 'inkpad 插件出错，没有完成这次操作' }))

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
    if (!r.ok) return { deny: `没取到：${r.error}` }
    return { result: String(r.data.text) }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: 'inkpad 插件出错，没有完成这次操作' }))

  on('tool.call', { tool: TOOL_CONFIRM }, async ($, e) => {
    await ensureStarted($).catch(() => undefined)
    const args = e as unknown as { submission?: unknown; page?: unknown; questions?: unknown }
    if (!Array.isArray(args.questions) || !args.questions.length) return { deny: '缺少 questions' }
    const r = await call($, 'POST', '/bridge/confirm', {
      sid: ctx.sid,
      submission: typeof args.submission === 'string' && args.submission ? args.submission : undefined,
      page: typeof args.page === 'number' ? args.page : undefined,
      questions: args.questions,
    })
    if (!r.ok) return { deny: `没问成：${r.error}` }
    const id = String(r.data.id)
    if (!r.data.tabletOnline) {
      await call($, 'POST', '/bridge/confirm-wait', { id, wait: 0, last: true })
      return { result: '平板现在没打开草稿纸：确认卡片已经留在那一页，用户打开后回答会作为新消息发来。有要紧读法分歧的地方等回答再答。其余地方先按你的理解继续，并在回复里标明哪处是推测的。' }
    }
    $.ui.toast('在平板上确认字迹')
    return { result: await waitConfirm($, id) }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: 'inkpad 插件出错，没有完成这次操作' }))

  // 问话卡片：问题等约一分半（没答就停手等着，之后的回答作为新消息送来）；结果发出去就返回；平板不在线马上改在对话里
  on('tool.call', { tool: TOOL_ASK }, async ($, e) => {
    await ensureStarted($).catch(() => undefined)
    const args = e as unknown as { question?: unknown; options?: unknown; handwrite?: unknown; result?: unknown }
    const question = typeof args.question === 'string' ? args.question.trim() : ''
    const result = typeof args.result === 'string' ? args.result.trim() : ''
    if (!question && !result) return { deny: '要给 question（要用户回答的一句话）或 result（纸上放不下的结果）' }
    if (question && result) return { deny: 'question 和 result 只给一个：问问题和给结果分两张卡片' }
    const options = Array.isArray(args.options) ? args.options.filter((o): o is string => typeof o === 'string' && o.trim() !== '') : []
    if (options.length > 4) return { deny: 'options 最多 4 个' }
    const r = await call($, 'POST', '/bridge/ask', {
      sid: ctx.sid,
      ...(question ? { question, options, handwrite: args.handwrite !== false } : { result }),
    })
    if (!r.ok) return { deny: `没发成：${r.error}` }
    if (r.data.offline) {
      return { result: question ? '平板现在没打开草稿纸，卡片没发出去：改在对话里问用户。' : '平板现在没打开草稿纸，卡片没发出去：把结果直接写在对话里。' }
    }
    if (result) return { result: '结果卡片已经显示在平板顶上，用户看完点「知道了」它就消失；不用等。' }
    $.ui.toast('在平板上回答 Claude 的问题')
    return { result: await waitAsk($, String(r.data.id)) }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: 'inkpad 插件出错，没有完成这次操作' }))

  // 改文件之前（ink_edit）：带 mode 直接办（覆盖前留底 / 另存一份）；没带就在平板顶上问覆盖还是另存，等约一分半；
  // 平板不在线马上告诉 Claude 改在对话里问。留底没做成等出错：deny，Claude 不要动文件
  on('tool.call', { tool: TOOL_EDIT }, async ($, e) => {
    await ensureStarted($).catch(() => undefined)
    const args = e as unknown as { path?: unknown; mode?: unknown }
    if (typeof args.path !== 'string' || !args.path) return { deny: '缺少 path（要改的那个原文件）' }
    const mode = args.mode === 'overwrite' || args.mode === 'saveas' ? args.mode : undefined
    if (args.mode !== undefined && args.mode !== null && args.mode !== '' && !mode) {
      return { deny: 'mode 只能是 overwrite（覆盖原文件）或 saveas（另存一份）；不知道用户要哪种就不填，在平板上问' }
    }
    const r = await call($, 'POST', '/bridge/edit', { sid: ctx.sid, path: absPath(args.path), ...(mode ? { mode } : {}) })
    if (!r.ok) return { deny: `没办成：${r.error}` }
    if (typeof r.data.ask === 'string' && r.data.ask) {
      $.ui.toast('在平板上选覆盖还是另存')
      return { result: await waitEdit($, r.data.ask) }
    }
    return { result: String(r.data.text ?? '') }
  }).catch(($, e, next) => (next.called ? next(e) : { deny: 'inkpad 插件出错，没有完成这次操作' }))

  on('command.run', { command: 'ink' }, async ($, e) => {
    if (e.args.trim() === 'stop') { // 停止服务：平板连不上，插件也不自动重启，直到下次 /ink
      ctx.serverWanted = false
      const r = await call($, 'POST', '/bridge/stop', {})
      await setStatus($, { online: false, tabletOnline: false })
      return { text: r.ok ? '草稿纸服务已停止。要再用，输入 /ink。' : '草稿纸服务本来就没在运行。' }
    }
    await ensureStarted($).catch(() => undefined)
    if (e.args.trim() === 'here' && ctx.sid) await call($, 'POST', '/bridge/claim', { sid: ctx.sid })
    if (!(await ensureServer($))) {
      await setStatus($, { online: false })
      if (ctx.distro) return { text: '没有连上草稿纸。请先在 Windows 上启动服务，并检查插件里的本机令牌文件路径。' }
      return { text: '草稿纸服务没有运行，也没能自动启动。检查 inkpad 插件的 server_command 设置，或手动运行 inkthink 文件夹里的 start.bat（Mac、Linux 上在 inkthink 文件夹里运行 .venv/bin/python launch.py）。' }
    }
    ctx.serverWanted = true
    await hello($)
    await $.ui.open({ id: PANE, title: '手写草稿纸' })
    const st = await read($, status)
    const nb = st.targetNb ? `《${st.targetNb}》` : ''
    // 平板上开着的是「只在本地」的本子：这句话进的是对话，不带它的名字（2026-11-17 用户定）
    const where = st.targetLocal
      ? '平板上开着的这一本设成了「只在本地」，不发给 Claude；要发到对话，在平板侧边栏里点「这本发往」选一个对话。'
      : st.isTarget
      ? `平板上${nb}发送的内容会进入这个对话。`
      : st.targetUnset
      ? // 没选过对话的本子、连着不止一个对话：不替用户定发给谁（2026-11-17 用户定）
        `平板上${nb || '开着的这一本'}还没选发往哪个对话：第一次点「AI」时在平板上选，或用 /ink here 定到这个对话。`
      : `平板上${nb || '这本'}发往「${st.targetLabel || '（无）'}」，用 /ink here 改到这个对话（每本记住自己的对话）。`
    const stable = st.stableUrl ? `；换了网络 IP 会变，也可以用固定地址 ${st.stableUrl}（有的网络不支持）` : ''
    return { text: `草稿纸：平板浏览器打开 ${st.url ?? ''}（和电脑连同一个 Wi-Fi${stable}）。${where}` }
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
