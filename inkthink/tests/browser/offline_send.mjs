// 离线时点「AI」先排着（2026-12-13 第四步第一批阶段 3）：开着「出门也能用」、页面从页面地址（HTTPS）打开、带着本子时。查：
// 1. 停掉测试服务后重开页面：草稿本第 1 页写字、点「AI」——不说连不上，说先排着；顶上那一条「排着 1 页，连上自动交给 AI」。
//    同一页再点一次：还是 1 页，说已经排着了。
// 2. 另一本上写字、点「AI」：排着 2 页；点「排着哪几页」列出两页，那一本那页点「不交了」：剩 1 页。
// 3. 草稿本离线加一页（临时键）、写字、点「AI」：排着 2 页。回到第 1 页又写一笔（排着以后写的）。重开页面（还连不上）：还排着 2 页。
// 4. 起服务后：先把加的那页建到电脑上、补存，再交——交到了对话那里，是一次交了两页（草稿本第 1 页和建好的那页，用真键），
//    第 1 页交的是排着以后又写的那个样子（两笔）；「不交了」的那一本没交；顶上那一条收起，队列清空。
// 5. 交出去失败：断开（浏览器拦下平板的请求）时在那一本的第 2 页上点「AI」、再到草稿本第 1 页写字点「AI」；电脑上删掉那一本的第 2 页；
//    连上后顶上说「《那一本》第 2 页没交成：这一页已经删了」，那一项还在，后面那页也没交；点那一项的「不交了」，接着把草稿本那页交了。
// 6. 排着的不是眼前这一页：不翻过去，由电脑画那一本里新写的页交出去。
// 7. 同一本里排着 X、Y，X「不交了」：Y 交出去时 X 也跟着交——现在的规矩，和在线点「AI」一样（带队暂定不改）。
// 只在 Chromium（Edge）上跑过，iPad 上的 Safari 没试。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_send；有一项不对退出码 1。
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-send', https: true });
const js = T.evalJS;
const idle = () => T.waitFor(`!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size`, 30000);
const nav = () => T.cdp('Page.navigate', { url: `${T.H}/?k=${T.code}&lang=zh` });
const toastHas = (s, ms = 6000) => T.waitFor(`!document.querySelector('#toast').hidden && document.querySelector('#toast').textContent.includes(${JSON.stringify(s)})`, ms);
const bar = () => js(`(() => { const b = document.querySelector('#sendQ'); return b.hidden ? '' : document.querySelector('#sendQMsg').textContent; })()`);
const rows = () => js(`[...document.querySelectorAll('#sendQList li')].filter((li) => li.getClientRects().length).map((li) => li.firstChild.textContent)`);
const queued = () => js(`window.__ink.SENDQ.list.length`);
const ai = async () => { await T.tap('#check', 900); };
const addPage = () => js(`(() => { const b = [...document.querySelectorAll('#barAdd, #chipAdd')].find((x) => !x.hidden && x.getClientRects().length); b.click(); return b.id; })()`);
const subs = async () => { const out = []; for (;;) { const s = await T.poll('S1'); if (!s) return out; out.push(s); } };

const other = (await T.apiJson('/api/notebook/new', { method: 'POST', body: JSON.stringify({ title: '另一本' }) })).id;
await T.api('/api/page/insert', { method: 'POST', body: JSON.stringify({ nb: other, after: 0 }) });
T.ok('页面归离线副本管、带着草稿本', await T.waitFor('navigator.serviceWorker.controller', 15000) && await T.waitFor('window.__ink.CARRY.have.has("scratch")', 15000), null);
await T.openNotebook(other, 0);
await T.openNotebook('scratch', 0);
await idle();
T.ok('（那一本也带着）', await js(`window.__ink.CARRY.have.has(${JSON.stringify(other)})`), null);

// ================= 1.
await T.stopServer();
await nav();
T.ok('服务停了：用带着的草稿本打开', await T.waitFor('window.__ink && window.__ink.S.offBoot && window.__ink.S.page', 25000), null);
await T.pen(T.line(120, 200, 200));
await ai();
T.ok('离线点「AI」：说已排队', await toastHas('已排队，'), await T.text('#toast'));
T.ok('顶上那一条：排着 1 页', await T.waitFor(`document.querySelector('#sendQMsg').textContent === '1 页在排队，连上电脑后自动发给 AI' && !document.querySelector('#sendQ').hidden`, 4000), await bar());
T.ok('顶上那一条在「连不上电脑」那一句下面、不压着它', await js(`(() => { const a = document.querySelector('#trouble').getBoundingClientRect(), b = document.querySelector('#sendQ').getBoundingClientRect();
  return document.querySelector('#trouble').hidden || b.top >= a.bottom; })()`), null);
await sleep(3500);
await ai();
T.ok('同一页再点一次：还是 1 页，说已经排着了', await toastHas('已在排队') && (await queued()) === 1, await queued());

// ================= 2.
await T.openNotebook(other, 0);
await T.pen(T.line(120, 300, 200));
await ai();
T.ok('另一本上点「AI」：排着 2 页', await T.waitFor(`window.__ink.SENDQ.list.length === 2`, 4000) && (await bar()) === '2 页在排队，连上电脑后自动发给 AI', await bar());
await T.tap('#sendQMore', 400);
T.ok('点「排着哪几页」：列出两页', JSON.stringify(await rows()) === JSON.stringify(['《草稿本》第 1 页', '《另一本》第 1 页'])
  && (await js(`document.querySelector('#sendQMore').getAttribute('aria-expanded')`)) === 'true', await rows());
await js(`[...document.querySelectorAll('#sendQList li')].find((li) => li.textContent.includes('另一本')).querySelector('button').click()`);
T.ok('那一本那页「不交了」：剩 1 页', await T.waitFor(`window.__ink.SENDQ.list.length === 1`, 4000) && JSON.stringify(await rows()) === JSON.stringify(['《草稿本》第 1 页']), await rows());
await T.tap('#sendQMore', 300);

// ================= 3.
await T.openNotebook('scratch', 0);
await addPage();
T.ok('离线加了一页（临时键）', await T.waitFor('window.__ink.S.idx === 1 && window.__ink.S.page && /^t/.test(window.__ink.S.nb.pageInfo[1].key)', 5000), null);
await T.pen(T.line(120, 260, 200));
await ai();
T.ok('新页上点「AI」：排着 2 页', await T.waitFor(`window.__ink.SENDQ.list.length === 2`, 4000), await bar());
await T.openPage(0);
await T.pen(T.line(120, 700, 200));
T.ok('回到第 1 页又写一笔（排着以后写的）：两笔', (await T.strokes()) === 2, null);
await sleep(2500);
await nav();
T.ok('重开（还连不上）：还排着 2 页', await T.waitFor('window.__ink && window.__ink.S.offBoot && window.__ink.S.page', 25000)
  && await T.waitFor(`document.querySelector('#sendQMsg').textContent === '2 页在排队，连上电脑后自动发给 AI'`, 6000), await bar().catch(String));
await T.openNotebook('scratch', 0);

// ================= 4.
await T.startServer();
T.ok('起服务后连上、建好了加的那页', await T.waitFor('window.__ink.S.online && window.__ink.S.remapped > 0', 30000), null);
T.ok('排着的交出去了：队列空了、顶上那一条收起', await T.waitFor(`window.__ink.SENDQ.list.length === 0 && document.querySelector('#sendQ').hidden`, 30000), await bar());
const got = await subs();
const meta = got.map((s) => T.metaOf(s));
const sk = await T.apiJson('/api/notebook?nb=scratch'), realKey = String(sk.pageInfo[1].key);
T.ok('交到了对话那里：一次交了两页', got.length === 1 && Object.keys(meta[0].pages || {}).length === 2, meta.map((m) => Object.keys(m.pages || {})));
const keys = meta[0] ? Object.values(meta[0].pages || {}).map((p) => p.key) : [];
T.ok('是草稿本第 1 页和建好的那页（真键）', meta[0] && meta[0].nb === 'scratch' && keys.includes('p0000') && keys.includes(realKey) && /^(p\d{4}|b[0-9a-f]{8})$/.test(realKey), [keys, realKey]);
T.ok('交的是最新的样子：第 1 页两笔都在电脑上，交的那一刻就是两笔', (await T.apiJson('/api/page?nb=scratch&i=0')).strokes.length === 2
  && meta[0] && Object.values(meta[0].pages).some((p) => p.key === 'p0000' && (p.live || []).length === 2),
  meta[0] && Object.values(meta[0].pages).map((p) => [p.key, (p.live || []).length]));
T.ok('「不交了」的那一本没交', !got.some((s) => T.metaOf(s).nb === other), null);
T.ok('队列清空了', (await js(`localStorage.getItem('inkthink.offOps')`)) === 'false', await js(`localStorage.getItem('inkthink.offOps')`));

// ================= 5. 交出去失败
let blocking = false;
T.onCdp('Fetch.requestPaused', (p) => {
  if (blocking) T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'ConnectionFailed' }).catch(() => {});
  else T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/*', requestStage: 'Request' }] });
await T.openNotebook(other, 1);
blocking = true;
T.ok('（断开了）', await T.waitFor('!window.__ink.S.online', 40000), null);
await T.pen(T.line(120, 400, 200));
await ai();
await T.openNotebook('scratch', 0);
await T.pen(T.line(120, 900, 200));
await ai();
T.ok('断开时排了两页', await T.waitFor(`window.__ink.SENDQ.list.length === 2`, 4000), await bar());
const del = await T.api('/api/page/delete', { method: 'POST', body: JSON.stringify({ nb: other, i: 1 }) });
T.ok('（电脑上删掉了那一本的第 2 页）', del.ok, del.status);
blocking = false;
T.ok('连上后顶上说哪一页没交成、为什么', await T.waitFor(`document.querySelector('#sendQMsg').textContent === '《另一本》第 2 页没发出去：这一页已经删了'`, 40000), await bar());
T.ok('那一项还在、后面那页也没交，有「再交一次」', (await queued()) === 2 && !(await T.poll('S1')) && await T.visible('#sendQRetry'), [await queued()]);
await T.tap('#sendQMore', 400);
await js(`[...document.querySelectorAll('#sendQList li')].find((li) => li.textContent.includes('另一本')).querySelector('button').click()`);
T.ok('那一项「不交了」：接着把草稿本那页交了', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 30000) && Boolean(await T.waitSub('S1')), await bar());
// ================= 6. 排着的不是眼前这一页：不翻过去，由电脑画那一本里新写的页交出去
await T.openNotebook(other, 0);
blocking = true;
T.ok('（又断开了）', await T.waitFor('!window.__ink.S.online', 40000), null);
await T.pen(T.line(120, 500, 200));
await ai();
await T.openNotebook('scratch', 0);
blocking = false;
T.ok('连上后交了那一本，眼前还是草稿本第 1 页', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 40000) && (await js('window.__ink.S.nb.id')) === 'scratch' && (await js('window.__ink.S.idx')) === 0, await bar());
const s6 = await T.waitSub('S1'), m6 = s6 && T.metaOf(s6);
T.ok('交到了：是那一本的第 1 页，交的是新写的那两笔', Boolean(m6) && m6.nb === other && Object.values(m6.pages || {}).some((p) => p.key === 'p0000' && (p.live || []).length === 2),
  m6 && [m6.nb, Object.values(m6.pages || {}).map((p) => [p.key, (p.live || []).length])]);
// ================= 7. 同一本里排着 X、Y，X 点了「不交了」：Y 交出去时 X 也跟着交了。
// 这是现在的规矩（带队 2026-12-13 暂定不改）：交排着的页走的是点「AI」那条路，和在线时一样，把这本里新写的页一起交；
// 「不交了」只是不再单独为它交一次
await T.openNotebook('scratch', 0);
blocking = true;
T.ok('（再断开）', await T.waitFor('!window.__ink.S.online', 40000), null);
await T.pen(T.line(120, 1000, 200));
await ai();
const xKey = await js('String(window.__ink.S.nb.pageInfo[0].key)');
await T.openPage(1);
const yKey = await js('String(window.__ink.S.nb.pageInfo[1].key)');
await T.pen(T.line(120, 500, 200));
await ai();
T.ok('排着 X、Y 两页', await T.waitFor(`window.__ink.SENDQ.list.length === 2`, 4000), await bar());
await T.tap('#sendQMore', 400);
await js(`[...document.querySelectorAll('#sendQList li')].find((li) => li.textContent.includes('第 1 页')).querySelector('button').click()`);
T.ok('X「不交了」：剩 Y', await T.waitFor(`window.__ink.SENDQ.list.length === 1 && window.__ink.SENDQ.list[0].key === ${JSON.stringify(yKey)}`, 4000), await rows());
blocking = false;
T.ok('连上后 Y 交出去了', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 40000), await bar());
const s7 = await T.waitSub('S1'), k7 = s7 ? Object.values(T.metaOf(s7).pages || {}).map((p) => p.key) : [];
T.ok('现在的规矩：X 也跟着交了（这本里新写的页一起交，和在线点「AI」一样）', k7.includes(yKey) && k7.includes(xKey), [k7, xKey, yKey]);
T.ok('页面里没有没接住的错', T.errors.length === 0, T.errors);
await T.finish();
