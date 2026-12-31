// 离线时排着发给 AI 的页，连上以后（开着「出门也能用」、页面从页面地址打开、带着本子时）：
//   1. 断网时在草稿本第 1 页写了字、点「AI」；这期间另一台设备也改了这一页。连上后这一页换成了那边的版本：不把换掉的这一页发出去，
//      顶上说明原因；人看过、点「再发一次」才发
//   2. 排着的一页正在发、还没等到回话时网断了，人又在那一页写了字、再点「AI」：前一次的回话到了，新排的这一次还在，连上后照发，新写的字在里面
//   3. 排着两页，第二页撞上了别的设备的改动：第一页照发，不把第二页一起带走；第二页停着，点「再发一次」才发
//   4. 交出去了，平板上拿掉这一项时存储出错：不再交第二遍，存储好了以后拿掉
// 只在 Chromium（Edge）上跑过，iPad 上的 Safari 没试。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --files offline_clash.mjs；有一项不对退出码 1。
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-clash', https: true });
const js = T.evalJS;
const bar = () => js(`(() => { const b = document.querySelector('#sendQ'); return b.hidden ? '' : document.querySelector('#sendQMsg').textContent; })()`);
const queued = () => js(`window.__ink.SENDQ.list.length`);
const ai = async () => { await T.tap('#check', 900); };
const subs = async () => { const out = []; for (;;) { const s = await T.poll('S1'); if (!s) return out; out.push(s); } };
const idle = () => T.waitFor(`!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size`, 30000);
const strokesOn = async (nb, i) => (await T.apiJson(`/api/page?nb=${encodeURIComponent(nb)}&i=${i}`)).strokes.map((s) => s.id);
const last = () => js('window.__ink.S.page.strokes.at(-1).id');

const other = (await T.apiJson('/api/notebook/new', { method: 'POST', body: JSON.stringify({ title: '另一本' }) })).id;
await T.waitFor('navigator.serviceWorker.controller', 15000);
await T.openNotebook(other, 0);
await T.openNotebook('scratch', 0);
await T.pen(T.line(120, 200, 200));
await T.saved(12000);
await idle();
T.ok('（两本都带着）', await js(`window.__ink.CARRY.have.has('scratch') && window.__ink.CARRY.have.has(${JSON.stringify(other)})`), null);

let blocking = false, holdSend = false;
const heldSends = [];
T.onCdp('Fetch.requestPaused', (p) => {
  const id = p.requestId, sending = /\/api\/send-all/.test(p.request.url);
  if (p.responseStatusCode !== undefined) { // 服务已经收下、回话在路上
    if (holdSend && sending) heldSends.push(id); else T.cdp('Fetch.continueRequest', { requestId: id }).catch(() => {});
  } else if (blocking) T.cdp('Fetch.failRequest', { requestId: id, errorReason: 'ConnectionFailed' }).catch(() => {});
  else T.cdp('Fetch.continueRequest', { requestId: id }).catch(() => {});
});
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/*', requestStage: 'Request' }, { urlPattern: '*/api/send-all*', requestStage: 'Response' }] });
const offline = async () => { blocking = true; T.ok('（断开了）', await T.waitFor('!window.__ink.S.online', 40000), null); };

// ================= 1. 排着的页撞上了别的设备的改动
await offline();
await T.pen(T.line(120, 420, 200));
const mine = await last();
await ai();
T.ok('断网时排上了 1 页', await T.waitFor('window.__ink.SENDQ.list.length === 1', 4000), await bar());
const pc = await T.apiJson('/api/page?nb=scratch&i=0');
pc.strokes.push({ id: 'elsewhere', t0: Date.now(), w: 3, pts: Array.from({ length: 8 }, (_, j) => [120 + 30 * j, 700, 0.5, 30 * j]) });
const put = await T.api('/api/page?nb=scratch&i=0', { method: 'PUT', body: JSON.stringify(pc), headers: { 'X-Client': 'other-tablet' } });
T.ok('（另一台设备也在这一页上写了一笔）', put.ok, put.status);
blocking = false;
const said = await T.waitFor(`document.querySelector('#sendQMsg').textContent.includes('已换成别的设备上的版本')`, 40000);
await sleep(7000); // 留够自动再试的时间
const early = await subs();
T.ok('不把换掉的这一页发出去', early.length === 0, early.map((s) => T.metaOf(s).page_key));
T.ok('顶上说明原因，这一项还排着', said && (await queued()) === 1, await bar());
T.ok('（屏幕上是那边的版本，这边那一笔另存了）', JSON.stringify(await strokesOn('scratch', 0)).includes('elsewhere') && !(await strokesOn('scratch', 0)).includes(mine), await strokesOn('scratch', 0));
await T.shot('1-clash.png');
await T.tap('#sendQRetry', 600);
T.ok('看过以后点「再发一次」：发出去了', Boolean(await T.waitSub('S1', 80)) && await T.waitFor('window.__ink.SENDQ.list.length === 0', 15000), await bar());

// ================= 2. 正在发、没等到回话时又断了网，人又写了字、再点「AI」
await T.openNotebook(other, 0);
await T.pen(T.line(120, 300, 200));
await T.saved(12000);
await idle();
await offline();
await T.pen(T.line(120, 420, 200));
await ai();
await T.openNotebook('scratch', 0);
holdSend = true;
blocking = false;
const t0 = Date.now(); while (!heldSends.length && Date.now() - t0 < 60000) await sleep(200);
T.ok('（连上后正在发另一本那一页，服务收下了，回话还在路上）', heldSends.length === 1, heldSends.length);
await offline();
await T.openNotebook(other, 0);
await T.pen(T.line(120, 560, 200));
const newer = await last();
await ai();
T.ok('又排了一次（还是同一页）', (await queued()) === 1, await bar());
holdSend = false;
for (const id of heldSends.splice(0)) await T.cdp('Fetch.continueRequest', { requestId: id }).catch(() => {});
await sleep(1500);
T.ok('前一次的回话到了：新排的这一次还在', (await queued()) === 1, await queued());
await subs();
blocking = false;
const again = await T.waitSub('S1', 200);
T.ok('连上后新的这一次发出去了，队列空了', Boolean(again) && await T.waitFor('window.__ink.SENDQ.list.length === 0', 15000), await bar());
T.ok('新写的那一笔在电脑上', (await strokesOn(other, 0)).includes(newer), await strokesOn(other, 0));

// ================= 3. 同一本里排着两页，后一页撞上了别处的改动
const K2 = (await T.apiJson('/api/notebook/addpage?nb=scratch', { method: 'POST' })) && (await T.apiJson('/api/notebook?nb=scratch')).pageInfo.map((p) => String(p.key));
await T.openNotebook('scratch', 1);
await T.pen(T.line(120, 200, 200));
await T.saved(12000);
await idle();
await subs();
await offline();
await T.openPage(0);
await T.pen(T.line(120, 560, 200));
await ai();
await T.openPage(1);
await T.pen(T.line(120, 300, 200));
await ai();
T.ok('排着草稿本第 1、2 页', (await queued()) === 2, await queued());
await T.openNotebook(other, 0);
const p2 = await T.apiJson('/api/page?nb=scratch&i=1');
p2.strokes.push({ id: 'elsewhere2', t0: Date.now(), w: 3, pts: Array.from({ length: 8 }, (_, j) => [120 + 30 * j, 700, 0.5, 30 * j]) });
T.ok('（另一台设备也在第 2 页上写了一笔）', (await T.api('/api/page?nb=scratch&i=1', { method: 'PUT', body: JSON.stringify(p2), headers: { 'X-Client': 'other-tablet' } })).ok, null);
blocking = false;
const keysOf = (s) => { const m = T.metaOf(s); return m.kind === 'scan' ? Object.values(m.pages || {}).map((p) => String(p.key)) : [String(m.page_key)]; };
T.ok('第 1 页交出去了，第 2 页停着', await T.waitFor(`window.__ink.SENDQ.list.length === 1 && /已换成别的设备上的版本/.test(window.__ink.SENDQ.list[0].park || '')`, 60000), await bar());
await sleep(7000);
const only1 = (await subs()).map(keysOf);
T.ok('只交了第 1 页，没把第 2 页一起带走', JSON.stringify(only1) === JSON.stringify([[K2[0]]]), only1);
await T.openNotebook('scratch', 1);
await T.tap('#sendQRetry', 600);
const s2 = await T.waitSub('S1', 80);
T.ok('看过第 2 页、点「再发一次」：交的是第 2 页', Boolean(s2) && keysOf(s2).includes(K2[1]) && await T.waitFor('window.__ink.SENDQ.list.length === 0', 15000), s2 && keysOf(s2));

// ================= 4. 交出去了、本地拿掉那一项时存储出错
await offline();
await T.pen(T.line(120, 640, 200));
await ai();
await js(`(() => { const p = IDBObjectStore.prototype; window.__del = p.delete; p.delete = function (k) { if (this.name === 'ops') { this.transaction.abort(); throw new DOMException('x', 'AbortError'); } return window.__del.call(this, k); }; })()`);
await subs();
blocking = false;
const first = await T.waitSub('S1', 200);
await sleep(13000); // 自动再试是隔 5 秒一次
const more = await subs();
T.ok('只交了一次', Boolean(first) && more.length === 0, [Boolean(first), more.length]);
await js(`IDBObjectStore.prototype.delete = window.__del`);
await js(`window.__ink.S.online && document.querySelector('#sendQ').hidden ? 0 : document.dispatchEvent(new Event('visibilitychange'))`);

T.ok('页面没有报错', !T.errors.length, T.errors);
await T.finish();
