// 连回电脑补存时也不能乱序（2026-12-14 修存盘丢字 D）：开着「出门也能用」，断网写了字，连回后的第一次补存扣在路上时又写一笔：
// 第二份等第一份回话再发；第一份回话后不拿它那份旧的去盖平板上的离线副本。另一条（E）：离线关掉重开以后的补存，照旧不乱序。
// 复现原脚本：任务文件夹 2026-12-13-astra-review\recheck-19d5e1b-scripts\fa.mjs 的 D、fe.mjs。
// 「断网」是真的把测试服务停掉、再在同一个端口起回来。只在无头 Edge 里测过。
// 跑法：node tests/run_browser.mjs <临时目录> --only save_order_away
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'save-order-away', https: true, open: false, pages: 3 });
const js = T.evalJS;
let hold = false, held = null, puts = [];
T.onCdp('Fetch.requestPaused', (p) => {
  if (p.request.method === 'PUT') {
    puts.push({ seq: Number(new URL(p.request.url).searchParams.get('seq')) || 0 });
    if (hold && !held) { held = p.requestId; return; }
  }
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Network.enable');
await T.go();
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/page?*', requestStage: 'Request' }] });
const paperIds = () => js('window.__ink.S.page ? window.__ink.S.page.strokes.map(s => s.id) : null');
const serverIds = async (i) => (await T.apiJson(`/api/page?nb=scratch&i=${i}`)).strokes.map((s) => s.id);
// 平板上那份离线副本里第 i 页的笔迹
const mirror = (i) => js(`new Promise((res) => { const r = indexedDB.open('inkthink-offline'); r.onerror = () => res(null);
  r.onsuccess = () => { const db = r.result; if (!db.objectStoreNames.contains('page')) { db.close(); res(null); return; }
  const q = db.transaction('page').objectStore('page').getAll(); q.onsuccess = () => { db.close();
  const p = q.result.find((x) => x.nb === 'scratch' && x.key === String(window.__ink.S.nb.pageInfo[${i}].key)); res(p ? JSON.parse(p.body).strokes.map(s => s.id) : null); }; }; })`);
const idle = () => T.waitFor('!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size', 30000);
const flowOff = async () => { await js('(async () => { if (window.__ink.S.flow) await window.__ink.toggleFlow(); })()'); await T.sleep(500); };
const waitHeld = async (ms) => { for (let t0 = Date.now(); Date.now() - t0 < ms && !held;) await T.sleep(100); return Boolean(held); };

T.ok('（前提）离线副本开着', await T.waitFor('navigator.serviceWorker.controller', 15000) && await T.waitFor('window.__ink.carryOn()', 5000));
await flowOff();
await T.openPage(1); await T.openPage(0);
await idle();

// ---------- D：离线期间没关过页面，连回后的补存扣在路上，又写一笔
{
  await T.openPage(1);
  await T.pen(T.line(120, 200, 200)); await T.saved(10000);
  await idle();
  await T.stopServer();
  T.ok('[D]（前提）断开了', await T.waitFor('window.__ink.S.online === false', 40000));
  await T.pen(T.line(120, 400, 200));
  const Y1 = (await paperIds()).at(-1);
  await T.sleep(1600);
  hold = true; held = null; puts = [];
  await T.startServer();
  T.ok('[D]（前提）连回后的补存 A 发出、扣在路上', await waitHeld(40000), puts);
  await T.pen(T.line(120, 460, 200));
  const Y2 = (await paperIds()).at(-1);
  T.ok('[D]（前提）第二份已经排进队', await T.waitFor('!window.__ink.S.dirty', 15000));
  await T.sleep(800);
  T.ok('[D] A 没回话时同一页不发第二份', puts.length === 1, puts);
  await T.cdp('Fetch.continueRequest', { requestId: held });
  hold = false;
  T.ok('[D] 放行 A 以后存完', await T.saved(20000), await js('window.__ink.S.saveState'));
  await T.sleep(2500); // 放行的 A 要是被别的存盘抢在前面，它这时才到电脑（原脚本照这样等）
  const server = await serverIds(1);
  T.ok('[D] 电脑上 Y1、Y2 都在', server.includes(Y1) && server.includes(Y2), { server, Y1, Y2 });
  let mir = null;
  for (let k = 0; k < 30; k++) { mir = await mirror(1); if (Array.isArray(mir) && mir.includes(Y2)) break; await T.sleep(200); }
  T.ok('[D] 平板离线副本里也有 Y2（A 回话后没拿旧的那份盖掉）', Array.isArray(mir) && mir.includes(Y1) && mir.includes(Y2), mir);
  await T.reload();
  await T.waitFor('window.__ink.S.page', 15000);
  if ((await js('window.__ink.S.idx')) !== 1) { await flowOff(); await T.openPage(1); }
  const re = await paperIds();
  T.ok('[D] 刷新后 Y1、Y2 都在', Array.isArray(re) && re.includes(Y1) && re.includes(Y2), re);
}

// ---------- E：离线写、离线关掉重开（留下的字成了补存任务）、翻走翻回、连回时补存扣在路上又写一笔
{
  await flowOff();
  await T.openPage(2); await T.openPage(1);
  await T.pen(T.line(120, 600, 200)); await T.saved(10000);
  await idle();
  await T.stopServer();
  T.ok('[E]（前提）断开了', await T.waitFor('window.__ink.S.online === false', 40000));
  await T.pen(T.line(120, 660, 200));
  const Y = (await paperIds()).at(-1);
  await T.sleep(2500);
  await T.cdp('Page.navigate', { url: `${T.H}/?k=${T.code}&lang=zh` });
  T.ok('[E]（前提）离线重开了', await T.waitFor('window.__ink && window.__ink.S.offBoot && window.__ink.S.page && window.__ink.S.nb', 25000));
  await T.sleep(1500);
  await flowOff();
  if ((await js('window.__ink.S.idx')) !== 1) await T.openPage(1);
  await T.openPage(2); await T.sleep(500); await T.openPage(1); await T.sleep(500);
  T.ok('[E] 离线重开后翻走翻回，Y 还在', ((await paperIds()) || []).includes(Y), await paperIds());
  hold = true; held = null; puts = [];
  await T.startServer();
  T.ok('[E]（前提）连回后的补存 A 发出、扣在路上', await waitHeld(40000), puts);
  await T.pen(T.line(120, 720, 200));
  const Y2 = (await paperIds()).at(-1);
  await T.sleep(4000);
  T.ok('[E] A 没回话时没发第二份', puts.length === 1, puts);
  await T.cdp('Fetch.continueRequest', { requestId: held });
  hold = false;
  T.ok('[E] 放行以后存完', await T.saved(20000), await js('window.__ink.S.saveState'));
  const fin = await serverIds(1);
  T.ok('[E] 电脑上 Y、Y2 都在', fin.includes(Y) && fin.includes(Y2), fin);
}
await T.finish({ ignoreErrors: true });
