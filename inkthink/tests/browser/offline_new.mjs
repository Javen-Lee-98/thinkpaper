// 离线新建页、新建本子（2026-12-13 第四步第一批阶段 2b）：开着「出门也能用」、页面从页面地址（HTTPS）打开、带着草稿本时。查：
// 1. 停掉测试服务后重开页面：在草稿本里加一页（临时键，不发给电脑），在新页上写一笔；新建一本横版的本子、写一笔，再在它里面加一页、写一笔。
// 2. 还连不上时重开页面：这几页、这本、几笔都还在。
// 3. 起服务后：电脑上草稿本多了那一页、多了那一本（两页、横版），字在对的页上；没有多建；data/conflicts 是空的；
//    平板上的临时键、临时本子 id 都换成了真的，操作队列清空；再打开一次也不再建。
// 插页接口被重放两次只建一次，在单元测试 tests/test_offline_ops.py 里直接调两次同一个 op。
// 只在 Chromium（Edge）上跑过，iPad 上的 Safari 没试。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_new；有一项不对退出码 1。
import { existsSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-new', https: true });
const js = T.evalJS;
const NAME = '离线建的';
const idle = () => T.waitFor(`!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size`, 30000);
const nav = () => T.cdp('Page.navigate', { url: `${T.H}/?k=${T.code}&lang=zh` });
const toastHas = (s, ms = 6000) => T.waitFor(`!document.querySelector('#toast').hidden && document.querySelector('#toast').textContent.includes(${JSON.stringify(s)})`, ms);
const drawer = async (open) => { if ((await T.visible('#drawer')) !== open) await T.tap('#nbChip', 500); };
const conflicts = () => { const d = join(T.DATA, 'conflicts'); return existsSync(d) ? readdirSync(d) : []; };
const pads = async () => (await T.apiJson('/api/notebooks')).filter((n) => n.title === NAME);
const curKey = () => js(`window.__ink.S.nb.pageInfo[window.__ink.S.idx].key`);
const addPage = () => js(`(() => { const b = [...document.querySelectorAll('#barAdd, #chipAdd')].find((x) => !x.hidden && x.getClientRects().length); b.click(); return b.id; })()`);

T.ok('页面归离线副本管、带着草稿本', await T.waitFor('navigator.serviceWorker.controller', 15000) && await T.waitFor('window.__ink.CARRY.have.has("scratch")', 15000), null);
await idle();
T.ok('（草稿本一开始一页）', (await T.apiJson('/api/notebook?nb=scratch')).pages === 1, null);

// ================= 1. 离线新建
await T.stopServer();
await nav();
T.ok('服务停了：用带着的草稿本打开', await T.waitFor('window.__ink && window.__ink.S.offBoot && window.__ink.S.page', 25000), null);
await addPage();
T.ok('离线加了一页：翻到第 2 页，说加了', await T.waitFor('window.__ink.S.idx === 1 && window.__ink.S.nb.pages === 2 && window.__ink.S.page', 5000)
  && await toastHas('已在第 1 页后加了一张空白页'), await js('[window.__ink.S.idx, window.__ink.S.nb.pages]'));
const k1 = await curKey();
T.ok('新页先用临时键（t 开头）', /^t[0-9a-f]+$/.test(k1), k1);
await T.pen(T.line(120, 300, 150));
T.ok('新页上写了一笔', (await T.strokes()) === 1, null);

await drawer(true);
await T.tap('#actNewNb', 400);
await js(`document.querySelector('#newNbTitle').value = ${JSON.stringify(NAME)}; document.querySelector('#newNbPaper').value = 'landscape';`);
await T.tap('#newNbOk', 1500);
T.ok('离线新建了一本：打开了，说新建了', await T.waitFor(`window.__ink.S.nb.title === ${JSON.stringify(NAME)} && window.__ink.S.nb.id.startsWith('tnb:') && window.__ink.S.page`, 6000)
  && await toastHas(`已新建「${NAME}」`), await js('window.__ink.S.nb.id'));
T.ok('是横版纸', (await js('window.__ink.S.nb.sizes[0].h')) < 1000, await js('window.__ink.S.nb.sizes'));
await T.pen(T.line(120, 200, 150));
await addPage();
T.ok('在新本子里再加一页', await T.waitFor('window.__ink.S.idx === 1 && window.__ink.S.nb.pages === 2 && window.__ink.S.page', 5000), null);
await T.pen(T.line(120, 250, 150));
await T.pen(T.line(120, 320, 150));
T.ok('第 2 页写了两笔', (await T.strokes()) === 2, null);
await drawer(true);
T.ok('侧边栏里有这本', await js(`[...document.querySelectorAll('#nbList .nb-item')].some((r) => r.textContent.includes(${JSON.stringify(NAME)}))`), null);
await drawer(false);
await sleep(2500);

// ================= 2. 还连不上时重开
await nav();
T.ok('重开（还连不上）：打开的是离线建的那本第 2 页，两笔还在', await T.waitFor(`window.__ink && window.__ink.S.offBoot && window.__ink.S.page && window.__ink.S.nb.title === ${JSON.stringify(NAME)}`, 25000)
  && (await js('window.__ink.S.idx')) === 1 && (await T.strokes()) === 2, await js('window.__ink.S.nb && [window.__ink.S.nb.id, window.__ink.S.idx]').catch(String));
await T.openPage(0);
T.ok('第 1 页那一笔也在', (await T.strokes()) === 1, null);
const tnb = await js('window.__ink.S.nb.id');
await T.openNotebook('scratch', 1);
T.ok('草稿本离线加的那一页和那一笔还在', (await js('window.__ink.S.nb.pages')) === 2 && (await T.strokes()) === 1 && (await curKey()) === k1, await js('window.__ink.S.nb.pages'));
// 连上的那一刻眼前是离线建的那本的第 2 页（本子 id、页键都要换）
await T.openNotebook(tnb, 1);
await T.pen(T.line(120, 380, 150));
T.ok('（回到离线建的那本第 2 页，又写一笔：三笔）', (await T.strokes()) === 3, null);

// ================= 3. 连上后建到电脑上
await T.startServer();
T.ok('起服务后连上、换完键', await T.waitFor('window.__ink.S.online && window.__ink.S.remapped > 0', 30000), null);
T.ok('补存上了', await T.saved(15000), null);
await sleep(1000);
const sk = await T.apiJson('/api/notebook?nb=scratch');
T.ok('电脑上草稿本多了一页（只多一页）', sk.pages === 2, sk.pages);
T.ok('字在新加的那一页上', (await T.apiJson('/api/page?nb=scratch&i=1')).strokes.length === 1 && (await T.apiJson('/api/page?nb=scratch&i=0')).strokes.length === 0, null);
const mine = await pads();
T.ok('电脑上多了那一本（只一本）', mine.length === 1, mine);
const nb = mine[0] ? await T.apiJson(`/api/notebook?nb=${encodeURIComponent(mine[0].id)}`) : {};
T.ok('那一本两页、横版', nb.pages === 2 && nb.paper === 'landscape', [nb.pages, nb.paper]);
const p0 = mine[0] ? await T.apiJson(`/api/page?nb=${encodeURIComponent(mine[0].id)}&i=0`) : {}, p1 = mine[0] ? await T.apiJson(`/api/page?nb=${encodeURIComponent(mine[0].id)}&i=1`) : {};
T.ok('字在对的页上（第 1 页一笔、第 2 页三笔）', (p0.strokes || []).length === 1 && (p1.strokes || []).length === 3, [(p0.strokes || []).length, (p1.strokes || []).length]);
T.ok('data/conflicts 是空的', conflicts().length === 0, conflicts());
T.ok('平板上眼前这本、这页换成了真的 id 和键，还在第 2 页', /^b[0-9a-f]{8}$|^p\d{4}$/.test(await curKey()) && (await js('window.__ink.S.nb.id')) === (mine[0] && mine[0].id)
  && (await js('window.__ink.S.idx')) === 1, [await curKey(), await js('window.__ink.S.nb.id')]);
await T.pen(T.line(120, 460, 150));
T.ok('连上后接着在这页写、存得上', await T.saved() && (await T.apiJson(`/api/page?nb=${encodeURIComponent(mine[0].id)}&i=1`)).strokes.length === 4, null);
T.ok('平板上那本也换成了真的 id', await js(`window.__ink.S.nbList.some((n) => n.id === ${JSON.stringify(mine[0] && mine[0].id)}) && !window.__ink.S.nbList.some((n) => n.id.startsWith('tnb:'))`), null);
T.ok('操作队列清空了', (await js(`localStorage.getItem('inkthink.offOps')`)) === 'false', await js(`localStorage.getItem('inkthink.offOps')`));
T.ok('平板上没有留着临时键的没补存的字', await js(`new Promise((res) => { const r = indexedDB.open('inkthink-unsaved', 1);
  r.onsuccess = () => { const db = r.result, q = db.transaction('pages').objectStore('pages').getAll(); q.onsuccess = () => { db.close(); res(q.result.length === 0); }; }; })`), null);
await T.openNotebook('scratch', 0);
await T.openNotebook(mine[0].id, 1);
T.ok('平板上重新打开那本：第 2 页四笔（从电脑取的）', (await T.strokes()) === 4 && (await js('window.__ink.S.nb.pages')) === 2, null);
await T.pen(T.line(120, 420, 150));
T.ok('接着写、存得上', await T.saved(), null);
await T.go();
await sleep(2000);
T.ok('再打开一次：不再建（还是一本、草稿本还是两页）', (await pads()).length === 1 && (await T.apiJson('/api/notebook?nb=scratch')).pages === 2, null);
T.ok('data/conflicts 还是空的', conflicts().length === 0, conflicts());
await T.finish();
