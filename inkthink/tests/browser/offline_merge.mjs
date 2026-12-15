// 两边各加了东西时合在一起存（2026-12-13 第四步第一批阶段 3）。两个页面（两个 X-Client）开同一页：
//   A：平板（页面地址 HTTPS，开着「出门也能用」）；B：另一台（http 端口打开，和 A 不同源，存储分开）。
// 1. A 写一笔、存上；B 打开同一页。
// 2. A 断开（它发出的 /api/ 请求一律失败，用浏览器的请求拦截做）：A 接着写一笔，存不上。
// 3. 这期间 B 点「AI」，对话回了一条短批注和读法，B 落下、存了（电脑上这一页的版本号变了、最后写它的是 B）。
// 4. A 连上：A 的补存发出去时先扣住，A 趁这时又写一笔（排着的那一份是合之前拼的）；放行后——
//    服务合在一起存了（data/conflicts 是空的），A 上显示的是合起来的样子（B 落下的蓝字在、A 的三笔都在），
//    电脑上的页也是：三笔加蓝字，后来那份存盘没把蓝字盖掉。
// 5. A 再写一笔、存上：蓝字还在。
// 只在 Chromium（Edge）上跑过，iPad 上的 Safari 没试。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_merge；有一项不对退出码 1。
import { existsSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-merge', https: true });
const js = T.evalJS;
const conflicts = () => { const d = join(T.DATA, 'conflicts'); return existsSync(d) ? readdirSync(d) : []; };
const disk = () => T.apiJson('/api/page?nb=scratch&i=0');
const BLUE = '蓝字回答一句';

// ---- 第二个页面（B）：自己连一条调试通道
async function second(url) {
  const { targetId } = await T.cdp('Target.createTarget', { url: 'about:blank' });
  const tab = (await (await fetch(`http://127.0.0.1:${T.DBG}/json/list`)).json()).find((t) => t.id === targetId);
  const ws = new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.addEventListener('open', r); ws.addEventListener('error', j); });
  let id = 0;
  const wait = new Map();
  ws.addEventListener('message', (m) => { const msg = JSON.parse(m.data); if (msg.id && wait.has(msg.id)) { wait.get(msg.id)(msg); wait.delete(msg.id); } });
  const cdp = (method, params) => new Promise((res, rej) => { const k = ++id; wait.set(k, (msg) => (msg.error ? rej(new Error(msg.error.message)) : res(msg.result)));
    ws.send(JSON.stringify({ id: k, method, params: params || {} })); });
  const ev = async (e) => { const r = await cdp('Runtime.evaluate', { expression: e, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error('B 页面里出错：' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text)); return r.result.value; };
  await cdp('Runtime.enable');
  await cdp('Page.enable');
  await cdp('Emulation.setDeviceMetricsOverride', { width: 834, height: 1194, deviceScaleFactor: 1, mobile: true });
  await cdp('Page.addScriptToEvaluateOnNewDocument', { source: "try { localStorage.setItem('inkthink.guideSeen', 'true'); } catch (e) {}" });
  await cdp('Page.navigate', { url });
  const until = async (e, ms = 15000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await ev(e).catch(() => false)) return true; await sleep(200); } return false; };
  return { cdp, ev, until, close: () => T.cdp('Target.closeTarget', { targetId }).catch(() => {}) };
}

// ---- A 的请求拦截：fail（一律失败，像断网）/ hold（存页的 PUT 扣住，别的放行）/ pass
let mode = 'pass';
const held = [];
T.onCdp('Fetch.requestPaused', (p) => {
  const put = p.request.method === 'PUT' && p.request.url.includes('/api/page');
  if (mode === 'fail') T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'ConnectionFailed' }).catch(() => {});
  else if (mode === 'hold' && put) held.push(p.requestId);
  else T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/*', requestStage: 'Request' }] });

// ================= 1.
await T.pen(T.line(120, 200, 200));
T.ok('A 写了一笔、存上了', await T.saved() && (await disk()).strokes.length === 1, null);
const B = await second(`${T.B}/?k=${T.code}&lang=zh`);
T.ok('B 打开了同一页，看得到那一笔', await B.until('window.__ink && window.__ink.S.page && window.__ink.S.online && window.__ink.S.page.strokes.length === 1', 30000), null);

// ================= 2.
mode = 'fail';
await T.cdp('Page.bringToFront');
await T.pen(T.line(120, 320, 200));
T.ok('A 断开时又写了一笔：存不上', await T.waitFor(`window.__ink.S.saveTryAt > 0 && !window.__ink.S.dirty`, 10000) && (await disk()).strokes.length === 1,
  await js('[window.__ink.S.saveState, window.__ink.S.online]'));

// ================= 3.
await B.cdp('Page.bringToFront');
await B.ev('window.__ink.check()');
const sub = await T.waitSub('S1');
T.ok('B 点「AI」交出去了', Boolean(sub), null);
if (sub) await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items: [{ type: 'note', anchor: 'g1', text: BLUE }, { type: 'read', anchor: 'g1', text: '一横' }] });
T.ok('B 落下了蓝字、存上了（电脑上：一笔、一条蓝字、一条读法）', await B.until(`window.__ink.S.page.ai.length >= 1 && !window.__ink.S.dirty && !window.__ink.S.saveTryAt`, 20000)
  && await (async () => { for (let k = 0; k < 30; k++) { const d = await disk(); if (d.ai.length >= 1 && (d.reads || []).length >= 1) return d.strokes.length === 1; await sleep(300); } return false; })(),
  await disk().then((d) => [d.strokes.length, d.ai.length, (d.reads || []).length, d.rev]));
const revB = (await disk()).rev;
T.ok('A 还没拿到蓝字', (await js('window.__ink.S.page.ai.length')) === 0, null);

// ================= 4.
mode = 'hold';
await T.cdp('Page.bringToFront');
T.ok('A 连上了、补存发出去了（先扣住）', await T.waitFor('window.__ink.S.online', 40000) && await (async () => { for (let k = 0; k < 100 && !held.length; k++) await sleep(200); return held.length > 0; })(), held.length);
await T.pen(T.line(120, 440, 200));
await sleep(2500); // 写完这一笔，排进存盘队列（多半也发出去了、也被扣住）
T.ok('（A 手上三笔）', (await T.strokes()) === 3, await T.strokes());
mode = 'pass';
const first = held.shift();
await T.cdp('Fetch.continueRequest', { requestId: first });
await sleep(800);
while (held.length) { await T.cdp('Fetch.continueRequest', { requestId: held.shift() }); await sleep(300); }
T.ok('A 上显示的是合起来的样子：B 落下的蓝字在、A 的三笔都在', await T.waitFor(`window.__ink.S.page.ai.some((a) => a.text === ${JSON.stringify(BLUE)})`, 15000)
  && (await T.strokes()) === 3 && await T.waitFor(`document.querySelector('#aiRoot').textContent.includes(${JSON.stringify(BLUE)})`, 8000),
  await js('[window.__ink.S.page.ai.length, window.__ink.S.page.strokes.length]'));
T.ok('A 都存上了', await T.saved(15000), await js('[window.__ink.S.saveState, window.__ink.S.dirty]'));
await sleep(1000);
let d = await disk();
T.ok('电脑上：三笔加蓝字、读法也在（后来那份存盘没把蓝字盖掉）', d.strokes.length === 3 && d.ai.some((a) => a.text === BLUE) && (d.reads || []).length >= 1,
  [d.strokes.length, d.ai.map((a) => a.text), (d.reads || []).length]);
T.ok('版本号往前走了', d.rev > revB, [revB, d.rev]);
T.ok('data/conflicts 是空的', conflicts().length === 0, conflicts());

// ================= 5.
await T.pen(T.line(120, 560, 200));
T.ok('A 再写一笔、存上', await T.saved(), null);
d = await disk();
T.ok('电脑上四笔、蓝字还在', d.strokes.length === 4 && d.ai.some((a) => a.text === BLUE), [d.strokes.length, d.ai.length]);
T.ok('data/conflicts 还是空的', conflicts().length === 0, conflicts());
await B.close();
await T.finish();
