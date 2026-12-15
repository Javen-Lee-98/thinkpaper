// 用着用着连不上（2026-12-13 第四步第一批阶段 2b）：开着「出门也能用」、页面从页面地址（HTTPS）打开时，不重开页面。查：
// 1. 加页的请求到了电脑、电脑也加上了，回话在路上丢了（测试里用 CDP 的 Fetch 让这一次回话失败）：平板先当离线加的页，
//    接着在新页上写；再发的那一次先扣住，这时翻走再翻回，新页从平板上取（字还在）；放行后用的是同一个操作编号，
//    电脑上只多一页，字在那一页上，data/conflicts 是空的。
// 2. 用着时停掉测试服务（按进程号），页面不重开：等到平板知道连不上了，从侧边栏打开带着的文档，底图显示，翻页底图也在；
//    在第 2 页写一笔、在它后面加一页再写一笔；起服务后补存上、加的页建到电脑上（只一页），字在对的页上，conflicts 是空的。
// 3. 服务开着、平板当连不上时（等事件的请求一直失败）在第 1 页后加一页写一笔，电脑那边删掉第 1 页：又连上后加的页插到最后，
//    平板上的页序和电脑上的一样，眼前还是那一页。
// 只在 Chromium（Edge）上跑过，iPad 上的 Safari 没试。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_drop；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, sleep, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-drop', https: true, open: false });
const js = T.evalJS;

// ---- 准备：一份两页的文档（每页中间一条粗黑条）
const SRC = join(T.ROOT, 'src'), PDF = join(SRC, '讲义.pdf');
mkdirSync(SRC, { recursive: true });
execFileSync(PY, ['-c', `import pymupdf as fitz,sys
doc=fitz.open()
for y in (100,300):
    p=doc.new_page(width=1000,height=1414); p.draw_rect(fitz.Rect(100,y,900,y+80),color=(0,0,0),fill=(0,0,0))
doc.save(sys.argv[1])`, PDF]);
const BOOK = (await T.post('/bridge/import', { sid: 'S1', path: PDF })).id;
await T.go();

const idle = () => T.waitFor(`!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size`, 30000);
const until = async (fn, ms = 15000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await sleep(300); } return false; };
const bgCount = () => js(`new Promise((res) => { const r = indexedDB.open('inkthink-offline'); r.onerror = () => res(0);
  r.onsuccess = () => { const db = r.result; if (!db.objectStoreNames.contains('blob')) { db.close(); res(0); return; }
    const q = db.transaction('blob').objectStore('blob').getAllKeys(); q.onsuccess = () => { db.close(); res(q.result.filter((k) => k.includes('\\nbg\\n')).length); }; }; })`);
const drawer = async (open) => { if ((await T.visible('#drawer')) !== open) await T.tap('#nbChip', 500); };
const rowSel = (nb) => `#nbList .nb-item[data-nb=${JSON.stringify(nb)}]`;
const conflicts = () => { const d = join(T.DATA, 'conflicts'); return existsSync(d) ? readdirSync(d) : []; };
const curKey = () => js(`window.__ink.S.nb.pageInfo[window.__ink.S.idx].key`);
const addPage = () => js(`(() => { const b = [...document.querySelectorAll('#barAdd, #chipAdd')].find((x) => !x.hidden && x.getClientRects().length); b.click(); return b.id; })()`);
const inkAt = async (nb, i) => ((await T.apiJson(`/api/page?nb=${encodeURIComponent(nb)}&i=${i}`)).strokes || []).length;
const bgOk = () => js(`Boolean(window.__ink.S.bgImg && window.__ink.S.bgImg.naturalWidth > 0)`);

T.ok('页面归离线副本管', await T.waitFor('navigator.serviceWorker.controller', 15000) && await T.waitFor('window.__ink.carryOn()', 5000), null);
await T.openNotebook(BOOK, 0);
T.ok('（文档带着了：两页的底图都在平板上）', await until(async () => { await idle(); return (await bgCount()) === 2; }), await bgCount());
await T.openNotebook('scratch', 0);
await idle();

// ================= 1. 加页的回话丢了一次
// 第一次：回话丢掉；之后改成在请求发出前拦住，再发的那一次先扣着（扣着时翻页，查临时页从平板上取），查完再放行
let dropped = 0, held = null;
T.onCdp('Fetch.requestPaused', async (p) => {
  if (!p.request.url.includes('/api/page/insert')) return;
  if (!dropped) {
    dropped++;
    await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*api/page/insert*', requestStage: 'Request' }] }).catch(() => {});
    await T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'ConnectionReset' }).catch(() => {});
    return;
  }
  if (!held) { held = p.requestId; return; }
  await T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*api/page/insert*', requestStage: 'Response' }] });
await addPage();
T.ok('回话丢了：平板先当离线加的页，翻到第 2 页', await T.waitFor('window.__ink.S.idx === 1 && window.__ink.S.nb.pages === 2 && window.__ink.S.page', 6000), [dropped, await js('[window.__ink.S.idx, window.__ink.S.nb.pages]')]);
T.ok('（回话真的丢了一次，电脑上其实已经加上了）', dropped === 1 && (await T.apiJson('/api/notebook?nb=scratch')).pages === 2, dropped);
await T.pen(T.line(120, 300, 150));
T.ok('在新页上写了一笔', (await T.strokes()) === 1, null);
const tk = await curKey();
T.ok('再发的那一次扣住了（还是临时键）', await until(async () => Boolean(held), 8000) && /^t[0-9a-f]+$/.test(tk), [held, tk]);
await T.openPage(0);
await T.openPage(1);
T.ok('扣着时翻走再翻回：新页从平板上取，那一笔还在、还是临时键', (await T.strokes()) === 1 && (await curKey()) === tk, [await T.strokes(), await curKey()]);
await T.cdp('Fetch.continueRequest', { requestId: held }).catch(() => {});
await T.cdp('Fetch.disable').catch(() => {});
T.ok('放行后：临时键换成了真的键', await T.waitFor(`window.__ink.S.remapped > 0 && /^(p\\d{4}|b[0-9a-f]{8})$/.test(window.__ink.S.nb.pageInfo[window.__ink.S.idx].key)`, 15000), await curKey());
T.ok('补存上了', await T.saved(15000), null);
await sleep(800);
T.ok('电脑上草稿本只多了一页（两页）', (await T.apiJson('/api/notebook?nb=scratch')).pages === 2, (await T.apiJson('/api/notebook?nb=scratch')).pages);
T.ok('字在新加的那一页上', (await inkAt('scratch', 1)) === 1 && (await inkAt('scratch', 0)) === 0, [await inkAt('scratch', 0), await inkAt('scratch', 1)]);
T.ok('data/conflicts 是空的', conflicts().length === 0, conflicts());
T.ok('操作队列清空了', (await js(`localStorage.getItem('inkthink.offOps')`)) === 'false', await js(`localStorage.getItem('inkthink.offOps')`));

// ================= 2. 用着时连不上（不重开页面）
await T.stopServer();
T.ok('停了服务：平板知道连不上了', await T.waitFor('!window.__ink.S.online', 30000), null);
await drawer(true);
T.ok('侧边栏里带着的文档不灰', await T.waitFor(`document.querySelector(${JSON.stringify(rowSel(BOOK))}) && !document.querySelector(${JSON.stringify(rowSel(BOOK))}).classList.contains('nb-away')`, 5000), null);
await T.tap(rowSel(BOOK) + ' .nb-name', 1500);
T.ok('点带着的文档：打开了', await T.waitFor(`window.__ink.S.nb.id === ${JSON.stringify(BOOK)} && window.__ink.S.page`, 8000), await js('window.__ink.S.nb.id'));
await drawer(false);
T.ok('第 1 页的底图显示', await T.waitFor(`window.__ink.S.bgImg && window.__ink.S.bgImg.naturalWidth > 0`, 6000), null);
await T.openPage(1);
T.ok('翻到第 2 页：底图也在', (await js('window.__ink.S.idx')) === 1 && await T.waitFor(`window.__ink.S.bgImg && window.__ink.S.bgImg.naturalWidth > 0`, 6000), await js('window.__ink.S.idx'));
const k1 = await curKey();
await T.pen(T.line(120, 500, 150));
T.ok('在第 2 页写了一笔', (await T.strokes()) === 1, null);
await addPage();
T.ok('在它后面加了一页（临时键）', await T.waitFor('window.__ink.S.idx === 2 && window.__ink.S.nb.pages === 3 && window.__ink.S.page', 6000)
  && /^t[0-9a-f]+$/.test(await curKey()), [await js('[window.__ink.S.idx, window.__ink.S.nb.pages]'), await curKey()]);
await T.pen(T.line(120, 300, 150));
await T.pen(T.line(120, 360, 150));
T.ok('新页上写了两笔', (await T.strokes()) === 2, null);
await T.openPage(1);
T.ok('翻回第 2 页：那一笔还在、底图也在', (await T.strokes()) === 1 && (await curKey()) === k1 && await bgOk(), null);
await T.openPage(2);
await sleep(1500);

await T.startServer();
T.ok('起服务后连上、换完键', await T.waitFor('window.__ink.S.online && window.__ink.S.remapped > 1', 30000), await js('window.__ink.S.remapped'));
T.ok('补存上了', await T.saved(15000), null);
await sleep(1000);
const bk = await T.apiJson(`/api/notebook?nb=${encodeURIComponent(BOOK)}`);
T.ok('电脑上文档只多了一页（三页）', bk.pages === 3, bk.pages);
T.ok('字在对的页上（第 2 页一笔、第 3 页两笔、第 1 页没有）', (await inkAt(BOOK, 0)) === 0 && (await inkAt(BOOK, 1)) === 1 && (await inkAt(BOOK, 2)) === 2,
  [await inkAt(BOOK, 0), await inkAt(BOOK, 1), await inkAt(BOOK, 2)]);
T.ok('平板上眼前还在第 3 页、键换成了真的', (await js('window.__ink.S.idx')) === 2 && /^(p\d{4}|b[0-9a-f]{8})$/.test(await curKey()), await curKey());
T.ok('data/conflicts 还是空的', conflicts().length === 0, conflicts());
T.ok('操作队列清空了', (await js(`localStorage.getItem('inkthink.offOps')`)) === 'false', null);

// ================= 3. 连不上时加的页，插在后面的那一页在电脑上删掉了：插到这本最后，平板上的页序跟着换成电脑上的
// 服务开着，让平板等事件的请求一直失败（平板当连不上），这时电脑那边删掉第 1 页
await T.openPage(0);
const fail = async (p) => { if (failing) await T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'ConnectionRefused' }).catch(() => {}); else await T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {}); };
let failing = true;
T.onCdp('Fetch.requestPaused', (p) => { if (p.request.url.includes('/api/events')) fail(p); });
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*api/events*', requestStage: 'Request' }] });
T.ok('等事件的请求失败：平板当连不上', await T.waitFor('!window.__ink.S.online', 30000), null);
const k0 = await curKey();
await addPage();
T.ok('在第 1 页后加了一页（临时键）', await T.waitFor('window.__ink.S.idx === 1 && window.__ink.S.nb.pages === 4 && window.__ink.S.page', 6000) && /^t[0-9a-f]+$/.test(await curKey()), await curKey());
await T.pen(T.line(120, 420, 150));
await sleep(1500);
await T.apiJson('/api/page/delete', { method: 'POST', body: JSON.stringify({ nb: BOOK, i: 0, key: k0 }) });
T.ok('（电脑那边删掉了第 1 页：剩两页）', (await T.apiJson(`/api/notebook?nb=${encodeURIComponent(BOOK)}`)).pages === 2, null);
failing = false;
await T.cdp('Fetch.disable').catch(() => {});
T.ok('又连上了、换完键', await T.waitFor('window.__ink.S.online && window.__ink.S.remapped > 2', 30000), await js('window.__ink.S.remapped'));
T.ok('补存上了', await T.saved(15000), null);
await sleep(1500);
const b3 = await T.apiJson(`/api/notebook?nb=${encodeURIComponent(BOOK)}`);
T.ok('电脑上：加的页插到了最后（三页），字在最后一页', b3.pages === 3 && (await inkAt(BOOK, 2)) === 1, [b3.pages, await inkAt(BOOK, 2)]);
T.ok('平板上的页序和电脑上的一样', await T.waitFor(`JSON.stringify(window.__ink.S.nb.pageInfo.map((p) => p.key)) === ${JSON.stringify(JSON.stringify(b3.pageInfo.map((p) => p.key)))}`, 8000),
  await js('window.__ink.S.nb.pageInfo.map((p) => p.key)'));
T.ok('平板上眼前是那一页（最后一页，一笔）', (await js('window.__ink.S.idx')) === 2 && (await T.strokes()) === 1, [await js('window.__ink.S.idx'), await T.strokes()]);
T.ok('data/conflicts 还是空的', conflicts().length === 0, conflicts());
await T.finish();
