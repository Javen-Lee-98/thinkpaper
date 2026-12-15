// 存上以后写平板上的离线副本，不在一笔中间做（2026-12-14 修存盘丢字 F3，用户：「应该优先保证写字过程流畅」）：
// 一页 2000 笔时，存盘的回话到了以后写副本要整页解析、再拼一遍、写一次（这台电脑上约 30 毫秒，CPU 放慢 4 倍约 200 毫秒），
// 回话正好落在一笔中间，这一笔就卡一下（量的数在任务文件夹 2026-12-14-save-order-fix\measure）。现在放到笔抬起来时做，版本号从结尾直接换。
// 这里扣住一次存盘，在下一笔写到一半时放行，查写副本是在抬笔以后，副本里的版本号和电脑上的一样。只在无头 Edge 里测过。
// 跑法：node tests/run_browser.mjs <临时目录> --only save_maxwait_away
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'save-maxwait-away', https: true, open: false });
const js = T.evalJS;
let hold = false, held = null;
T.onCdp('Fetch.requestPaused', (p) => {
  if (p.request.method === 'PUT' && hold && !held) { held = p.requestId; return; }
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Network.enable');
await T.go();
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/page?*', requestStage: 'Request' }] });
const waitHeld = async (ms) => { for (let t0 = Date.now(); Date.now() - t0 < ms && !held;) await T.sleep(100); return Boolean(held); };
const idle = () => T.waitFor('!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size', 30000);
// 平板上那份离线副本里第 0 页：版本号和笔数
const mirror = () => js(`new Promise((res) => { const r = indexedDB.open('inkthink-offline'); r.onerror = () => res(null);
  r.onsuccess = () => { const db = r.result; if (!db.objectStoreNames.contains('page')) { db.close(); res(null); return; }
  const q = db.transaction('page').objectStore('page').getAll(); q.onsuccess = () => { db.close();
  const p = q.result.find((x) => x.nb === 'scratch' && x.key === String(window.__ink.S.nb.pageInfo[0].key));
  res(p ? { rev: p.rev, bodyRev: JSON.parse(p.body).rev, n: JSON.parse(p.body).strokes.length } : null); }; }; })`);

T.ok('（前提）离线副本开着', await T.waitFor('navigator.serviceWorker.controller', 15000) && await T.waitFor('window.__ink.carryOn()', 5000));
await js('(async () => { if (window.__ink.S.flow) await window.__ink.toggleFlow(); })()');
await T.sleep(500);
await idle();
// 写副本的那几下（离线副本库的 put）发生时笔是不是落着
await js(`(() => { window.__mirrorPut = []; const put0 = IDBObjectStore.prototype.put;
  IDBObjectStore.prototype.put = function (v) { if (this.name === 'page' && this.transaction.db.name === 'inkthink-offline') window.__mirrorPut.push(Boolean(window.__ink.S.cur));
    return put0.apply(this, arguments); }; })()`);

await T.pen(T.line(120, 200, 200)); await T.saved(10000);
await T.sleep(500);
hold = true;
await T.pen(T.line(120, 240, 200), 0);
T.ok('（前提）这一笔的存盘扣在路上了', await waitHeld(10000));
await js('window.__mirrorPut = []');
// 下一笔：落笔、挪一半时放行存盘，回话在笔落着时到；再挪一会儿才抬笔
const [sx, sy] = await T.screenOf(120, 280), sc = await js('window.__ink.S.view.s');
const base = { pointerType: 'pen', button: 'left' };
await T.cdp('Input.dispatchMouseEvent', Object.assign({ type: 'mousePressed', x: sx, y: sy, buttons: 1, clickCount: 1 }, base));
for (let k = 1; k <= 40; k++) {
  if (k === 10) { const id = held; hold = false; held = null; await T.cdp('Fetch.continueRequest', { requestId: id }); }
  await T.cdp('Input.dispatchMouseEvent', Object.assign({ type: 'mouseMoved', x: sx + k * 4 * sc, y: sy, buttons: 1 }, base));
  await T.sleep(40);
}
const during = await js('window.__mirrorPut.slice()');
await T.cdp('Input.dispatchMouseEvent', Object.assign({ type: 'mouseReleased', x: sx + 160 * sc, y: sy, buttons: 0, clickCount: 1 }, base));
T.ok('回话在一笔中间到了：这一笔写完之前没写副本', during.length === 0 || during.every((x) => !x), during);
await T.saved(10000);
await idle();
await T.sleep(500);
const all = await js('window.__mirrorPut');
T.ok('抬笔以后写了副本，没有一次是在笔落着的时候', all.length > 0 && all.every((x) => !x), all);
const m = await mirror(), srv = await T.apiJson('/api/page?nb=scratch&i=0');
T.ok('副本里是电脑上这一份：笔数、版本号一样（版本号从结尾直接换的）', m && m.n === srv.strokes.length && m.rev === srv.rev && m.bodyRev === srv.rev, [m, srv.strokes.length, srv.rev]);
await T.finish();
