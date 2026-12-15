// 带着走的本子（2026-12-13 第四步第一批阶段 2b）：开着「出门也能用」、页面从页面地址（HTTPS）打开、离线副本登记上了时。查：
// 1. 开过的本子进了平板上带着的那份（IndexedDB inkthink-offline）；「⋯」里有「带着走」，标了的也进；
//    第 6 本开过后，最早开过、又没标的那本删掉，标了的留着（最近开过的带 5 本）。
// 2. 停掉测试服务（按进程号）后重开页面：不等电脑，带着的本子打开了；能翻页，文档页的底图显示；没带的灰着，点了说「这一本没带着，连上电脑才能打开」。
// 3. 离线写几笔、擦一笔，重开页面还在；起服务后补存上了（服务那边的页里有这几笔），data/conflicts 是空的。
// 4. 离线点导入、复制这本：说「连上电脑才能用」，按钮还在。
// 5. 平板存储写入报错（测试里让 inkthink-offline 的写入抛 QuotaExceededError）：顶上说哪本没带全。
// 断网用的是停掉测试服务。只在 Chromium（Edge）上跑过，iPad 上的 Safari 没试。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_carry；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, sleep, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-carry', https: true, open: false });
const js = T.evalJS;

// ---- 准备：一份两页的文档（每页中间一条粗黑条，看得出底图画上了），五本自己建的本子
const SRC = join(T.ROOT, 'src'), PDF = join(SRC, '讲义.pdf');
mkdirSync(SRC, { recursive: true });
execFileSync(PY, ['-c', `import pymupdf as fitz,sys
doc=fitz.open()
for y in (100,300):
    p=doc.new_page(width=1000,height=1414); p.draw_rect(fitz.Rect(100,y,900,y+80),color=(0,0,0),fill=(0,0,0))
doc.save(sys.argv[1])`, PDF]);
const BOOK = (await T.post('/bridge/import', { sid: 'S1', path: PDF })).id;
const P = [];
for (let k = 1; k <= 5; k++) P.push((await T.apiJson('/api/notebook/new', { method: 'POST', body: JSON.stringify({ title: `本子${k}` }) })).id);
await T.go();

// ---- 小工具
const stored = () => js(`new Promise((res) => { const r = indexedDB.open('inkthink-offline'); r.onerror = () => res(null);
  r.onsuccess = () => { const db = r.result; if (!db.objectStoreNames.contains('nb')) { db.close(); res([]); return; }
    const q = db.transaction('nb').objectStore('nb').getAllKeys(); q.onsuccess = () => { db.close(); res(q.result.map((k) => k.split('\\n')[1]).sort()); }; }; })`);
const idle = () => T.waitFor(`!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size`, 30000);
const has = async (ids, not = []) => { await idle(); const s = await stored(); return ids.every((x) => s.includes(x)) && not.every((x) => !s.includes(x)); };
const until = async (fn, ms = 15000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await sleep(300); } return false; };
const drawer = async (open) => { if ((await T.visible('#drawer')) !== open) await T.tap('#nbChip', 500); };
const rowSel = (nb) => `#nbList .nb-item[data-nb=${JSON.stringify(nb)}]`;
const menuItems = () => js(`[...document.querySelectorAll('#nbMenu button')].map((b) => b.dataset.act + ':' + b.textContent)`);
const openMenu = async (nb) => { await drawer(true); await js(`document.querySelector(${JSON.stringify(rowSel(nb) + ' .nb-more')}).scrollIntoView({ block: 'nearest' })`); await T.tap(rowSel(nb) + ' .nb-more', 400); };
const toastHas = (s, ms = 6000) => T.waitFor(`!document.querySelector('#toast').hidden && document.querySelector('#toast').textContent.includes(${JSON.stringify(s)})`, ms);
const serverInk = async (nb) => (await T.apiJson(`/api/page?nb=${encodeURIComponent(nb)}&i=0`)).strokes;
const conflicts = () => { const d = join(T.DATA, 'conflicts'); return existsSync(d) ? readdirSync(d) : []; };
const nav = () => T.cdp('Page.navigate', { url: `${T.H}/?k=${T.code}&lang=zh` });

// ================= 1. 带着哪些本子
T.ok('页面归离线副本管', await T.waitFor('navigator.serviceWorker.controller', 15000), null);
T.ok('离线副本开着（carryOn）', await T.waitFor('window.__ink.carryOn()', 5000), null);
T.ok('打开着的草稿本进了带着的那份', await until(() => has(['scratch'])), await stored());
await T.openNotebook(BOOK, 0);
T.ok('开过的文档也进了（两页的底图都在）', await until(() => has(['scratch', BOOK])) && (await js(`new Promise((res) => { const r = indexedDB.open('inkthink-offline');
  r.onsuccess = () => { const db = r.result, q = db.transaction('blob').objectStore('blob').getAllKeys(); q.onsuccess = () => { db.close(); res(q.result.filter((k) => k.includes('\\nbg\\n')).length); }; }; })`)) === 2, await stored());
await openMenu(BOOK);
const items = await menuItems();
T.ok('「⋯」里有「带着走」，排在「存到平板…」后面', items.indexOf('carry:带着走') === items.indexOf('pad:存到平板…') + 1, items);
await T.tap('#nbMenu [data-act=carry]', 400);
T.ok('点了说带着走了', await toastHas('带着走了：连不上电脑也能打开'), await T.text('#toast'));
T.ok('标记记在这台平板上', await js(`Object.values(JSON.parse(localStorage.getItem('inkthink.carry')))[0].pin.includes(${JSON.stringify(BOOK)})`), null);
await openMenu(BOOK);
T.ok('标了以后那一项写「不再带着走」', (await menuItems()).includes('carry:不再带着走'), await menuItems());
await T.tap('#nbMenu [data-act=carry]', 300);
T.ok('点「不再带着走」取消', await toastHas('不再带着走'), await T.text('#toast'));
await openMenu(BOOK);
await T.tap('#nbMenu [data-act=carry]', 300); // 再标回来
await drawer(false);
for (const id of P.slice(0, 4)) await T.openNotebook(id, 0);
T.ok('开过的第 6 本以后：最早开过、没标的草稿本删掉了，最近开过的 5 本都在', await until(() => has([BOOK, ...P.slice(0, 4)], ['scratch'])), await stored());
await T.openNotebook(P[4], 0);
T.ok('再开一本：文档掉出了最近开过的 5 本，但标了带着走，留着', await until(() => has([BOOK, ...P], ['scratch'])), await stored());
// 本子1 的第一页写一笔（离线打开时看它在不在）
await T.openNotebook(P[0], 0);
await T.pen(T.line(120, 300, 160));
T.ok('（本子1 写了一笔、存上了）', await T.saved(), null);
T.ok('存上的那份也进了平板（带着新版本号）', await T.waitFor(`new Promise((res) => { const r = indexedDB.open('inkthink-offline');
  r.onsuccess = () => { const db = r.result, q = db.transaction('page').objectStore('page').getAll(); q.onsuccess = () => { db.close();
  res(q.result.some((p) => p.nb === ${JSON.stringify(P[0])} && JSON.parse(p.body).strokes.length === 1 && p.rev >= 1)); }; }; })`, 8000), null);

// ================= 2. 离线打开
await idle();
await T.stopServer();
await nav();
T.ok('服务停了：不等电脑，用带着的本子打开了', await T.waitFor(`window.__ink && window.__ink.S.offBoot && window.__ink.S.page && window.__ink.S.nb`, 25000),
  await js('({ wait: window.__ink && window.__ink.S.bootWait })').catch(String));
T.ok('打开的是上次看的那本（本子1），写的那一笔在', (await js('window.__ink.S.nb.id')) === P[0] && (await T.strokes()) === 1, await js('window.__ink.S.nb.id'));
T.ok('顶上是「连不上电脑」', (await T.text('#troubleMsg')).startsWith('连不上电脑'), await T.text('#troubleMsg'));
await T.shot('2-offline-open.png');
await drawer(true);
T.ok('没带着的草稿本灰着', await js(`document.querySelector(${JSON.stringify(rowSel('scratch'))}).classList.contains('nb-away')`), null);
T.ok('带着的不灰', !(await js(`document.querySelector(${JSON.stringify(rowSel(BOOK))}).classList.contains('nb-away')`)), null);
await T.shot('2-offline-drawer.png');
await T.tap(rowSel('scratch') + ' .nb-name', 300);
T.ok('点没带着的：说「这一本没带着走，连上电脑才能打开」，不换本子', await toastHas('这一本没带着走，连上电脑才能打开') && (await js('window.__ink.S.nb.id')) === P[0], await T.text('#toast'));
await T.tap(rowSel(BOOK) + ' .nb-name', 1500);
T.ok('点带着的文档：打开了', await T.waitFor(`window.__ink.S.nb.id === ${JSON.stringify(BOOK)} && window.__ink.S.page`, 8000), await js('window.__ink.S.nb.id'));
await drawer(false);
const bgOk = () => js(`Boolean(window.__ink.S.bgImg && window.__ink.S.bgImg.naturalWidth > 0)`);
T.ok('文档页的底图显示（第 1 页）', await T.waitFor(`window.__ink.S.bgImg && window.__ink.S.bgImg.naturalWidth > 0`, 5000), null);
await T.openPage(1);
T.ok('翻到第 2 页：底图也在', (await js('window.__ink.S.idx')) === 1 && await bgOk(), await js('window.__ink.S.idx'));

// ================= 4. 离线时做不了的
await T.tap('#actUpload', 300).catch(() => false);
const upVisible = await T.visible('#actUpload');
if (!upVisible) await js(`document.querySelector('#actUpload').click()`);
T.ok('点导入：说「连上电脑才能用」', await toastHas('连上电脑才能用'), await T.text('#toast'));
T.ok('导入那个按钮还在（没藏）', !(await js(`document.querySelector('#actUpload').hidden`)), null);
await openMenu(P[1]);
T.ok('「⋯」里「复制这本…」还在', (await menuItems()).includes('copy:复制这本…'), await menuItems());
await T.tap('#nbMenu [data-act=copy]', 300);
T.ok('点复制这本：说「连上电脑才能用」，不弹出复制的选项', await toastHas('连上电脑才能用') && (await js(`document.querySelector('#copyAsk').hidden`)), await T.text('#toast'));
await drawer(false);

// ================= 3. 离线写、擦
await T.openNotebook(P[0], 0);
await T.tool('pen');
await T.pen(T.line(120, 500, 160));
await T.pen(T.line(120, 600, 160));
T.ok('离线写了两笔', (await T.strokes()) === 3, await T.strokes());
await T.tool('eraser');
await T.pen([[150, 600], [210, 600], [260, 600]]);
await T.tool('pen');
T.ok('擦掉一笔', (await T.strokes()) === 2, await T.strokes());
await sleep(2500);
await nav();
T.ok('重开页面（还是连不上）：从平板上打开', await T.waitFor(`window.__ink && window.__ink.S.offBoot && window.__ink.S.page && window.__ink.S.nb.id === ${JSON.stringify(P[0])}`, 25000), null);
T.ok('刚写的两笔还在、擦掉的那笔没回来', (await T.strokes()) === 2 && (await js(`window.__ink.S.page.strokes.length`)) === 3, await js(`window.__ink.S.page.strokes.map((s) => Boolean(s.erasedAt))`));
await T.startServer();
T.ok('起服务后连上了', await T.waitFor('window.__ink.S.online && !window.__ink.S.offBoot', 30000), null);
T.ok('补存上了', await T.saved(15000), null);
const srv = await serverInk(P[0]);
T.ok('服务那边的页里有这几笔（三笔，擦掉的那笔记着擦了）', srv.length === 3 && srv.filter((s) => !s.erasedAt).length === 2, srv.map((s) => Boolean(s.erasedAt)));
T.ok('data/conflicts 是空的', conflicts().length === 0, conflicts());
T.ok('侧边栏不再灰', await T.waitFor(`!document.querySelector('#nbList .nb-item.nb-away')`, 5000), null);

// ================= 5. 存储写入报错
await idle();
await js(`(() => { const put = IDBObjectStore.prototype.put; window.__origPut = put;
  IDBObjectStore.prototype.put = function (...a) { if (this.transaction.db.name === 'inkthink-offline') throw new DOMException('测试：存储满了', 'QuotaExceededError'); return put.apply(this, a); }; })()`);
await T.openNotebook('scratch', 0);
T.ok('写不进平板：顶上说哪本没带全', await T.waitFor(`!document.querySelector('#awayTip').hidden && document.querySelector('#awayTip').dataset.kind === 'carry'`, 15000)
  && (await T.text('#awayTipMsg')) === '平板空间不够，《草稿本》没存全，离线时可能打不开其中几页', await T.text('#awayTip'));
T.ok('那一句旁边是「知道了」', (await T.text('#awayTipClose')) === '知道了', await T.text('#awayTipClose'));
await T.shot('5-short.png');
await js(`IDBObjectStore.prototype.put = window.__origPut`);
await T.tap('#awayTipClose', 300);
T.ok('点「知道了」收起', await js(`document.querySelector('#awayTip').hidden`), null);
T.ok('写不进平板时写字照常、存得上', await (async () => { await T.pen(T.line(120, 700, 100)); return T.saved(); })(), null);

await T.finish();
