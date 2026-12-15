// 退路清掉带着走的本子（2026-12-13 第四步第一批阶段 2b）：服务那边的开关（/bridge/offline-reset）以后再打开，
// 带着的本子副本清掉（塞进去的记号没了），可离线时写的、没补存的字和离线加的、还没建到电脑上的页不清：连上后补存上、建上。
// 只在 Chromium（Edge）上跑过。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_carry_reset；有一项不对退出码 1。
import { existsSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-carry-reset', https: true });
const js = T.evalJS;
const nav = (url) => T.cdp('Page.navigate', { url: url || `${T.H}/?k=${T.code}&lang=zh` });
const conflicts = () => { const d = join(T.DATA, 'conflicts'); return existsSync(d) ? readdirSync(d) : []; };
const mark = (op) => js(`new Promise((res) => { const r = indexedDB.open('inkthink-offline'); r.onerror = () => res('no db');
  r.onsuccess = () => { const db = r.result, tx = db.transaction('nb', ${op === 'put' ? "'readwrite'" : "'readonly'"}), s = tx.objectStore('nb');
    const q = ${op === 'put' ? "s.put({ marker: true }, 'zz-测试记号')" : "s.get('zz-测试记号')"}; q.onsuccess = () => { db.close(); res(Boolean(q.result)); }; q.onerror = () => { db.close(); res('error'); }; }; })`);

T.ok('页面归离线副本管、带着草稿本', await T.waitFor('navigator.serviceWorker.controller', 15000) && await T.waitFor('window.__ink.CARRY.have.has("scratch")', 15000), null);
await T.pen(T.line(120, 300, 150));
T.ok('（连着时写了一笔、存上了）', await T.saved(), null);
await T.waitFor(`!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size`, 20000);
await mark('put');
T.ok('（往带着的副本里塞一个记号）', (await mark('get')) === true, null);

await T.stopServer();
await nav();
T.ok('服务停了：用带着的草稿本打开', await T.waitFor('window.__ink && window.__ink.S.offBoot && window.__ink.S.page', 25000), null);
await T.pen(T.line(120, 400, 150));
T.ok('离线写了一笔', (await T.strokes()) === 2, null);
await js(`window.__ink.addPageAfter('portrait')`);
T.ok('离线加了一页', await T.waitFor('window.__ink.S.idx === 1 && window.__ink.S.page', 5000), null);
await T.pen(T.line(120, 300, 150));
await sleep(2500);
await nav('about:blank'); // 先离开，免得起服务时它自己连上、补存掉

await T.startServer();
const rs = await T.post('/bridge/offline-reset', {});
T.ok('（二维码页上点了「让平板清掉离线副本」）', rs.reset === 1, rs);
await T.go();
T.ok('再打开：记下了新的数', (await js(`localStorage.getItem('inkthink.awayReset')`)) === '1', await js(`localStorage.getItem('inkthink.awayReset')`));
T.ok('带着的本子副本清掉了（记号没了）', (await mark('get')) === false, await mark('get'));
T.ok('补存上了、离线加的页建上了', await T.saved(15000) && await T.waitFor(`localStorage.getItem('inkthink.offOps') === 'false'`, 15000), await js(`localStorage.getItem('inkthink.offOps')`));
await sleep(1000);
const nb = await T.apiJson('/api/notebook?nb=scratch');
T.ok('电脑上草稿本两页', nb.pages === 2, nb.pages);
T.ok('离线写的那笔在第 1 页上（两笔）', (await T.apiJson('/api/page?nb=scratch&i=0')).strokes.length === 2, null);
T.ok('离线加的那页上的一笔在第 2 页上', (await T.apiJson('/api/page?nb=scratch&i=1')).strokes.length === 1, null);
T.ok('data/conflicts 是空的', conflicts().length === 0, conflicts());
T.ok('之后接着带着草稿本（重新存了一份）', await T.waitFor('window.__ink.CARRY.have.has("scratch")', 15000), null);
await T.finish();
