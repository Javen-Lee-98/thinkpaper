// 开着「出门也能用」时，打开一页也以存盘队列里没存上的那份为准（2026-12-14 修存盘丢字 F4）：
// A 连着、只有存盘失败；B 真断网写了字翻走翻回；C 先存盘失败再断网。另一条（疑点）：断网翻回来以后连上，补存那一下服务把别处的蓝字
// 合了进来：蓝字和新的版本号要落在屏幕上显示的这一份上，不能落在看不见的旧对象上。
// 复现原脚本：任务文件夹 2026-12-13-astra-review\recheck-19d5e1b-scripts\fa.mjs 的 A、B、C；疑点是那份复查里只读代码的推断。
// 「断网」是真的把测试服务停掉、再在同一个端口起回来。只在无头 Edge 里测过。
// 跑法：node tests/run_browser.mjs <临时目录> --only save_reopen_away
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'save-reopen-away', https: true, open: false, pages: 4 });
const js = T.evalJS;
const pageUrl = (i) => `/api/page?nb=scratch&i=${i}`;
let failPut = false, hold = false, held = null;
T.onCdp('Fetch.requestPaused', (p) => {
  if (p.request.method === 'PUT') {
    if (failPut) { T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'Failed' }).catch(() => {}); return; }
    if (hold && !held) { held = p.requestId; return; }
  }
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Network.enable');
await T.go();
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/page?*', requestStage: 'Request' }] });
const paperIds = () => js('window.__ink.S.page ? window.__ink.S.page.strokes.map(s => s.id) : null');
const serverIds = async (i) => (await T.apiJson(pageUrl(i))).strokes.map((s) => s.id);
const idle = () => T.waitFor('!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size', 30000);
const settled = (ms = 30000) => T.waitFor('!window.__ink.S.dirty && !window.__ink.S.saveTryAt', ms);
const goOffline = async () => { await T.stopServer(); return T.waitFor('window.__ink.S.online === false', 40000); };
const goOnline = async () => { await T.startServer(); return T.waitFor('window.__ink.S.online === true', 40000); };

T.ok('（前提）离线副本开着', await T.waitFor('navigator.serviceWorker.controller', 15000) && await T.waitFor('window.__ink.carryOn()', 5000));
await js('(async () => { if (window.__ink.S.flow) await window.__ink.toggleFlow(); })()');
await T.sleep(500);
await T.openPage(1); await T.openPage(0);
await idle();

// ---------- A：连着，只有存盘失败
{
  await T.openPage(0);
  await T.pen(T.line(120, 200, 200)); await T.saved();
  failPut = true;
  await T.pen(T.line(120, 260, 200));
  const Y = (await paperIds()).at(-1);
  await T.sleep(1600);
  await T.openPage(1); await T.sleep(500); await T.openPage(0); await T.sleep(500);
  T.ok('[A 连着·只存盘失败] 翻回来纸上有 Y', (await paperIds()).includes(Y), await paperIds());
  await T.pen(T.line(120, 320, 200));
  await T.sleep(1600);
  failPut = false;
  T.ok('[A]（前提）恢复后存完', await settled());
  T.ok('[A] 电脑上有 Y', (await serverIds(0)).includes(Y), await serverIds(0));
}

// ---------- B：真断网时写 Y，翻走翻回
{
  await T.openPage(1);
  await T.pen(T.line(120, 200, 200)); await T.saved();
  await idle();
  T.ok('[B]（前提）断开了', await goOffline());
  await T.pen(T.line(120, 260, 200));
  const Y = (await paperIds()).at(-1);
  await T.sleep(1600);
  await T.openPage(2); await T.sleep(500); await T.openPage(1); await T.sleep(500);
  T.ok('[B 真断网] 翻回来纸上有 Y', ((await paperIds()) || []).includes(Y), await paperIds());
  await T.pen(T.line(120, 320, 200));
  await T.sleep(1600);
  T.ok('[B]（前提）连回来了', await goOnline());
  T.ok('[B]（前提）存完', await settled());
  T.ok('[B] 连回后 Y 在电脑上', (await serverIds(1)).includes(Y), await serverIds(1));
}

// ---------- C：连着时存盘失败（Y 只在存盘队列里），再断网，翻走翻回
{
  await T.openPage(2);
  await T.pen(T.line(120, 200, 200)); await T.saved();
  await idle();
  failPut = true;
  await T.pen(T.line(120, 260, 200));
  const Y = (await paperIds()).at(-1);
  await T.sleep(1600);
  T.ok('[C]（前提）断开了', await goOffline());
  failPut = false;
  await T.openPage(0); await T.sleep(500); await T.openPage(2); await T.sleep(500);
  T.ok('[C 先失败再断网] 翻回来纸上有 Y', ((await paperIds()) || []).includes(Y), await paperIds());
  await T.pen(T.line(120, 320, 200));
  await T.sleep(1600);
  T.ok('[C]（前提）连回来了', await goOnline());
  T.ok('[C]（前提）存完', await settled());
  T.ok('[C] 连回后 Y 在电脑上', (await serverIds(2)).includes(Y), await serverIds(2));
}

// ---------- 疑点：断网翻回来，连上时补存被服务和别处的蓝字合在一起
{
  await T.openPage(3);
  await T.pen(T.line(120, 200, 200)); await T.saved();
  await idle();
  T.ok('[合并]（前提）断开了', await goOffline());
  await T.pen(T.line(120, 260, 200));
  const Y = (await paperIds()).at(-1);
  await T.sleep(1600);
  await T.openPage(0); await T.sleep(500); await T.openPage(3); await T.sleep(500);
  T.ok('[合并]（前提）翻回来纸上有 Y', ((await paperIds()) || []).includes(Y), await paperIds());
  hold = true; held = null;
  await T.startServer();
  for (let t0 = Date.now(); Date.now() - t0 < 40000 && !held;) await T.sleep(100);
  T.ok('[合并]（前提）连回后的补存扣在路上', Boolean(held));
  // 这时别处（另一台）在电脑那份上落下一条蓝字
  const g = await T.api(pageUrl(3)), key = g.headers.get('X-Page-Key'), cur = await g.json();
  cur.ai = (cur.ai || []).concat([{ id: 'blue-elsewhere', type: 'note', text: '别处的蓝字', x: 400, y: 120 }]);
  const r = await T.api(`${pageUrl(3)}&key=${encodeURIComponent(key)}`, { method: 'PUT', headers: { 'X-Client': 'otherPad' }, body: JSON.stringify(cur) });
  T.ok('[合并]（前提）另一台存上了蓝字', r.status === 200, r.status);
  await T.cdp('Fetch.continueRequest', { requestId: held });
  hold = false;
  T.ok('[合并]（前提）存完', await settled());
  await T.sleep(800);
  const srv = await T.apiJson(pageUrl(3));
  T.ok('[合并] 电脑上 Y 和蓝字都在', srv.strokes.some((s) => s.id === Y) && srv.ai.some((a) => a.id === 'blue-elsewhere'), srv);
  T.ok('[合并] 屏幕上这一页有合进来的蓝字', await js("window.__ink.S.page.ai.some((a) => a.id === 'blue-elsewhere')"));
  T.ok('[合并] 屏幕上这一页的版本号跟上了电脑上的', (await js('window.__ink.S.page.rev')) === srv.rev, { paper: await js('window.__ink.S.page.rev'), server: srv.rev });
  await T.pen(T.line(120, 330, 200));
  T.ok('[合并]（前提）再写一笔存完', await settled());
  const end = await T.apiJson(pageUrl(3));
  T.ok('[合并] 再写一笔以后蓝字还在、Y 还在', end.ai.some((a) => a.id === 'blue-elsewhere') && end.strokes.some((s) => s.id === Y), end.ai);
}
await T.finish({ ignoreErrors: true });
