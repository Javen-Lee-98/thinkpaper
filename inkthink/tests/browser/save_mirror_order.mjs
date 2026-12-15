// 先发出的那份存盘，回话后到，不能拿它那份旧的去盖平板上的离线副本（2026-12-14 修存盘丢字的独立审查查到的）：
// 开着「出门也能用」；第一份存盘 A 到了电脑、存上了，回话却在路上；这时页面要被切走（iPad 上每次切 App 都会），第二份 B 照发、先存上、
// 写进了离线副本；A 的回话这才到。A 不能把副本换回它那份（少了 B 的字、版本号更旧）。
// 用浏览器调试接口在回话那一步扣住 A。只在无头 Edge 里测过。
// 跑法：node tests/run_browser.mjs <临时目录> --only save_mirror_order
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'save-mirror-order', https: true, open: false });
const js = T.evalJS;
let hold = false, held = null;
T.onCdp('Fetch.requestPaused', (p) => {
  // 回话那一步（有 responseStatusCode）：扣住第一份存盘的回话
  if (p.request.method === 'PUT' && p.responseStatusCode && hold && !held) { held = p.requestId; return; }
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Network.enable');
await T.go();
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/page?*', requestStage: 'Response' }] });
const waitHeld = async (ms) => { for (let t0 = Date.now(); Date.now() - t0 < ms && !held;) await T.sleep(100); return Boolean(held); };
const idle = () => T.waitFor('!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size', 30000);
const mirror = () => js(`new Promise((res) => { const r = indexedDB.open('inkthink-offline'); r.onerror = () => res(null);
  r.onsuccess = () => { const db = r.result; if (!db.objectStoreNames.contains('page')) { db.close(); res(null); return; }
  const q = db.transaction('page').objectStore('page').getAll(); q.onsuccess = () => { db.close();
  const p = q.result.find((x) => x.nb === 'scratch' && x.key === String(window.__ink.S.nb.pageInfo[0].key));
  res(p ? { rev: p.rev, ids: JSON.parse(p.body).strokes.map((s) => s.id) } : null); }; }; })`);
const paperInk = () => js('window.__ink.S.page.strokes.map((s) => s.id)');

T.ok('（前提）离线副本开着', await T.waitFor('navigator.serviceWorker.controller', 15000) && await T.waitFor('window.__ink.carryOn()', 5000));
await js('(async () => { if (window.__ink.S.flow) await window.__ink.toggleFlow(); })()');
await T.sleep(500);
await idle();
await T.pen(T.line(120, 200, 200)); await T.saved(10000);

hold = true; held = null;
await T.pen(T.line(120, 260, 200));
T.ok('（前提）A 存到了电脑上，回话扣在路上', await waitHeld(10000));
await T.pen(T.line(120, 320, 200), 0);
const b = (await paperInk()).slice(-1)[0];
await js(`window.dispatchEvent(new Event('pagehide'))`); // 页面要被切走：B 照发
const srv = async () => T.apiJson('/api/page?nb=scratch&i=0');
let t0 = Date.now();
while (Date.now() - t0 < 10000 && !(await srv()).strokes.some((s) => s.id === b)) await T.sleep(200);
const afterB = await srv();
T.ok('（前提）B 先存上了', afterB.strokes.some((s) => s.id === b), afterB.strokes.length);
t0 = Date.now();
let m;
while (Date.now() - t0 < 10000) { m = await mirror(); if (m && m.ids.includes(b)) break; await T.sleep(200); }
T.ok('（前提）B 写进了离线副本', m && m.ids.includes(b), m);
// A 的回话这才到
const a = held; hold = false; held = null;
await T.cdp('Fetch.continueRequest', { requestId: a });
await T.sleep(2000);
await idle();
m = await mirror();
const now = await srv();
T.ok('A 的回话后到：离线副本还是 B 那一份（有 B 的字、版本号和电脑上一样）', m && m.ids.includes(b) && m.rev === now.rev, { m, rev: now.rev });
await T.finish();
