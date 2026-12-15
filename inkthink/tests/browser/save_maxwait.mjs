// 连着写不停笔时也要存（2026-12-14 修存盘丢字 F3，用户：「应该优先保证写字过程流畅」）：
// 连着网时离第一处没存的改动满 5 秒（暂定），就在下一次抬笔时存，不在一笔中间存；平板上照旧不留（《产品定义》〔431〕）。
// 断网时写的每一笔抬笔停一下（0.3 秒）就留到平板上，连着写不停时最多隔 2 秒留一次。
// 刚发现存不上（断网、平板被断开要访问码）时，手上还在等存的那一笔这就留到平板上（测试加速那一批查到的：发现之前约 1.2 秒内写的一笔，
// 接着离开这一页就丢了）。复现原脚本：任务文件夹 2026-12-13-astra-review\verify-A-scripts\f3.mjs。
// 「断网」是真的把测试服务停掉、再在同一个端口起回来。只在无头 Edge 里测过；iPad 上没试。
// 跑法：node tests/run_browser.mjs <临时目录> --only save_maxwait
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'save-maxwait', open: false });
const js = T.evalJS;
const pageUrl = '/api/page?nb=scratch&i=0';
let puts = 0;
T.onCdp('Fetch.requestPaused', (p) => {
  if (p.request.method === 'PUT') puts++;
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Network.enable');
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/page?*', requestStage: 'Request' }] });
await T.go();
await js('(async () => { if (window.__ink.S.flow) await window.__ink.toggleFlow(); })()');
await T.sleep(500);
// 每次发存盘时笔是不是落着（落着就是在一笔中间存了）
await js(`(() => { window.__putInk = []; const f0 = window.fetch; window.fetch = function (u, o) {
  if (o && o.method === 'PUT') { const S = window.__ink.S; window.__putInk.push(Boolean(S.cur || S.erasing)); }
  return f0.apply(this, arguments); }; })()`);
// 平板上留着的这一页（inkthink-unsaved 里）有几笔；没有库、没有这一页时 -1（库还没有时不去开：开一个没有的库会建出空库）
const kept = () => js(`(async () => {
  if (!(await indexedDB.databases()).some((d) => d.name === 'inkthink-unsaved')) return -1;
  const db = await new Promise((ok, bad) => { const r = indexedDB.open('inkthink-unsaved'); r.onsuccess = () => ok(r.result); r.onerror = () => bad(r.error); });
  try {
    let tx; try { tx = db.transaction('pages', 'readonly'); } catch (e) { return -1; }
    const rows = await new Promise((ok, bad) => { const q = tx.objectStore('pages').getAll(); q.onsuccess = () => ok(q.result); q.onerror = () => bad(q.error); });
    const n = rows.filter((r) => r.nb === 'scratch' && r.i === 0).map((r) => JSON.parse(r.body).strokes.filter((s) => !s.erasedAt).length);
    return n.length ? Math.max(...n) : -1;
  } finally { db.close(); }
})()`);
const serverN = async () => (await T.apiJson(pageUrl)).strokes.length;
let y = 120;
const next = () => { y = y > 1200 ? 120 : y + 12; return y; };

// ---------- 1. 连着网，每 0.8 秒一笔、写 12 秒（停笔从没满 1.2 秒）
{
  const t0 = Date.now(), samples = [];
  while (Date.now() - t0 < 12000) {
    const s = Date.now();
    await T.pen(T.line(100, next(), 300, 12), 0);
    samples.push({ t: Math.round((Date.now() - t0) / 100) / 10, paper: await T.strokes(), server: await serverN(), puts });
    const left = 800 - (Date.now() - s); if (left > 0) await T.sleep(left);
  }
  const mid = samples.filter((x) => x.t >= 7 && x.t <= 9);
  T.ok('[连着网] 写到 7～9 秒时电脑上已经有字了（最长等 5 秒）', mid.length > 0 && mid.every((x) => x.server > 0), mid);
  // 电脑上的最多落后 5 秒多一点写的：7 秒以后每次看，电脑上的都不比 6.5 秒之前纸上的少
  const lag = samples.filter((x) => x.t >= 7).filter((x) => { const old = samples.filter((z) => z.t <= x.t - 6.5).at(-1); return !old || x.server < old.paper; });
  T.ok('[连着网] 连着写时电脑上的跟得上（最多落后 5 秒多）', lag.length === 0, lag.slice(0, 3));
  T.ok('[连着网] 每次存盘都是在抬笔的时候发的，没有一次在一笔中间', (await js('window.__putInk')).every((x) => !x), await js('window.__putInk'));
  T.ok('[连着网] 平板上照旧不留（连着网、存得上时不往平板上写）', (await kept()) <= 0, await kept());
  const paper = await T.strokes();
  await T.sleep(2500);
  T.ok('[连着网] 停笔以后全存上了', (await serverN()) === paper, [await serverN(), paper]);
}

// ---------- 2. 一笔按住不抬、跨过了最长等待：这一笔写完之前不存，抬笔就存
{
  await js('window.__ink.S.saveMaxWait = 400; window.__putInk = [];');
  await T.pen(T.line(100, next(), 200, 8), 0);
  const before = puts;
  const sy = next(), [sx, sy0] = await T.screenOf(100, sy), sc = await js('window.__ink.S.view.s');
  const base = { pointerType: 'pen', button: 'left' };
  await T.cdp('Input.dispatchMouseEvent', Object.assign({ type: 'mousePressed', x: sx, y: sy0, buttons: 1, clickCount: 1 }, base));
  for (let k = 1; k <= 50; k++) { // 一笔写 2.5 秒：上一笔的 1.2 秒、最长等待 0.4 秒都在这一笔中间过去
    await T.cdp('Input.dispatchMouseEvent', Object.assign({ type: 'mouseMoved', x: sx + k * 4 * sc, y: sy0 + (k % 5), buttons: 1 }, base));
    await T.sleep(50);
  }
  const during = puts - before;
  await T.cdp('Input.dispatchMouseEvent', Object.assign({ type: 'mouseReleased', x: sx + 200 * sc, y: sy0, buttons: 0, clickCount: 1 }, base));
  T.ok('[一笔按住] 笔落着的 2.5 秒里一次存盘都没发', during === 0, during);
  T.ok('[一笔按住] 抬笔后很快就存（已经过了最长等待，不再等 1.2 秒）', await T.waitFor('window.__putInk.length > 0', 900), puts - before);
  await T.sleep(1500);
  T.ok('[一笔按住] 两笔都存上了', (await serverN()) === (await T.strokes()), [await serverN(), await T.strokes()]);
  await js('delete window.__ink.S.saveMaxWait');
}

// ---------- 2b. 满了最长等待、但笔一笔接一笔（抬笔不到 0.3 秒就落下一笔）：不在两笔之间的空当存，等停 0.3 秒才存
// （量到 CPU 放慢 4 倍时，抬笔那一下就存，30 毫秒后落下的下一笔要晚 50～78 毫秒才落上；任务文件夹 measure\m3-rate4.log）
{
  await js('window.__ink.S.saveMaxWait = 400; window.__putInk = [];');
  await T.pen(T.line(100, next(), 120, 6), 0);
  await T.sleep(600); // 离第一处没存的改动已经过了最长等待
  const before = puts, t0 = Date.now();
  while (Date.now() - t0 < 3000) await T.pen(T.line(100, next(), 120, 6), 120); // 一笔接一笔，抬笔后 0.12 秒就落下一笔
  const during = puts - before;
  T.ok('[一笔接一笔] 抬笔后不到 0.3 秒就落下一笔时，两笔之间不存（3 秒里没发存盘）', during === 0, during);
  T.ok('[一笔接一笔] 停下来就存', await T.waitFor('window.__putInk.length > 0', 1500), puts - before);
  await T.sleep(1500);
  T.ok('[一笔接一笔] 全存上了', (await serverN()) === (await T.strokes()), [await serverN(), await T.strokes()]);
  await js('delete window.__ink.S.saveMaxWait');
}

// ---------- 3. 第 6 件（断网）：一笔写完还在等存（1.2 秒没到），这时断了网：一发现断网就留到平板上，不等存盘失败
{
  const paper0 = await T.strokes();
  await T.pen(T.line(100, next(), 300, 12), 0);
  await js('clearTimeout(window.__ink.S.saveTimer)'); // 那一笔还在等存（定时器拿掉，只看「发现断网」这一下留没留）
  await T.stopServer();
  T.ok('（前提）发现断网了', await T.waitFor('window.__ink.S.online === false', 40000));
  const k3 = await (async () => { const t0 = Date.now(); let k; do { k = await kept(); if (k === paper0 + 1) break; await T.sleep(100); } while (Date.now() - t0 < 1000); return k; })();
  T.ok('[发现断网] 平板上留的这一页有那一笔（发现断网后 1 秒内）', k3 === paper0 + 1, [k3, paper0 + 1]);
}

// ---------- 4. 断网，每 0.8 秒一笔、写 8 秒：每笔停一下就留到平板上，不等停笔 1.2 秒
{
  const t1 = Date.now(), off = [];
  while (Date.now() - t1 < 8000) {
    const s = Date.now();
    await T.pen(T.line(100, next(), 300, 12), 0);
    await T.sleep(500); // 抬笔停 0.5 秒（还不到 1.2 秒）
    off.push({ t: Math.round((Date.now() - t1) / 100) / 10, paper: await T.strokes(), kept: await kept() });
    const left = 800 - (Date.now() - s); if (left > 0) await T.sleep(left);
  }
  T.ok('[断网] 连着写时每一笔停一下就留到平板上（每次看都和纸上一样多）', off.every((x) => x.kept === x.paper), off.filter((x) => x.kept !== x.paper));
}

// ---------- 5. 断网，连着写不停（每笔之间不到 0.3 秒）：最多隔 2 秒也留一次
{
  const t2 = Date.now(), fast = [];
  while (Date.now() - t2 < 5000) {
    await T.pen(T.line(100, next(), 120, 6), 100);
    fast.push({ t: Math.round((Date.now() - t2) / 100) / 10, paper: await T.strokes(), kept: await kept() });
  }
  const late = fast.filter((x) => x.t >= 3);
  // 留的那份最多落后 2 秒多一点写的几笔：3 秒以后每次看，平板上留的都比 2.6 秒之前纸上的多
  const behind = late.filter((x) => { const old = fast.filter((z) => z.t <= x.t - 2.6).at(-1); return !old || x.kept < old.paper; });
  T.ok('[断网、不停笔] 连着写不停时平板上留的也跟得上（最多落后 2 秒多）', late.length > 0 && behind.length === 0, behind.slice(0, 3));
  await T.sleep(800);
  T.ok('[断网、不停笔] 停笔一下，全留上了', (await kept()) === (await T.strokes()), [await kept(), await T.strokes()]);
}

await T.startServer();
T.ok('（前提）连回来了', await T.waitFor('window.__ink.S.online === true', 40000));
T.ok('连回来以后补存上了', await T.waitFor('!window.__ink.S.dirty && !window.__ink.S.saveTryAt', 30000) && (await serverN()) === (await T.strokes()), [await serverN(), await T.strokes()]);

// ---------- 6. 第 6 件（平板被断开）：一笔写完还在等存，这时别的请求先碰上「需要访问码」：一出输入页就留到平板上
{
  const paper0 = await T.strokes();
  const devs = (await T.get('/bridge/devices')).devices || [];
  const mine = devs.length ? devs[devs.length - 1].id : '';
  await T.pen(T.line(100, next(), 300, 12), 0);
  await js('clearTimeout(window.__ink.S.saveTimer)');
  const rv = await T.post('/bridge/devices/revoke', { id: mine });
  T.ok('（前提）电脑上断开了这台', rv.ok === true, rv);
  await js('window.__ink.loadNotebooks().catch(() => {})'); // 别的请求先碰上
  T.ok('（前提）出了输入访问码的页', await T.waitFor(`!document.querySelector('#locked').hidden`, 10000));
  const t0 = Date.now(); let k;
  do { k = await kept(); if (k === paper0 + 1) break; await T.sleep(100); } while (Date.now() - t0 < 1000);
  T.ok('[平板被断开] 还在等存的那一笔这就留到平板上了（出输入页后 1 秒内）', k === paper0 + 1, [k, paper0 + 1]);
}

await T.finish();
