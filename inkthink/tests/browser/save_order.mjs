// 同一页两次存盘不能乱序（2026-12-14 修存盘丢字 F1）：前一份存盘没回话时不发下一份，回话后再发队里最新的那份；
// 页面要被切走时等不了，照发，后到的旧份由服务按存盘序号认出来、不写。
// 复现原脚本：任务文件夹 2026-12-13-astra-review\verify-A-scripts\f1.mjs（第 1 部分只打服务的那几项在 tests/test_save_order.py）。
// 用浏览器调试接口扣住存盘请求造出「在路上很久」；只在无头 Edge 里测过，现实网络多常见没测。
// 跑法：node tests/run_browser.mjs <临时目录> --only save_order
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'save-order', open: false });
const pageUrl = '/api/page?nb=scratch&i=0';
let hold = false, held = null, puts = [];
T.onCdp('Fetch.requestPaused', (p) => {
  if (p.request.method === 'PUT') {
    let n = '?';
    try { n = JSON.parse(p.request.postData || '{}').strokes.length; } catch (e) { /* 不是页面 */ }
    const seq = Number(new URL(p.request.url).searchParams.get('seq')) || 0;
    puts.push({ strokes: n, seq, id: p.requestId });
    if (hold && !held) { held = p.requestId; return; }
  }
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Network.enable');
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/page?*', requestStage: 'Request' }] });
await T.go();
const paperInk = () => T.evalJS('window.__ink.S.page.strokes.map(s => s.id)');
const serverInk = async () => (await T.apiJson(pageUrl)).strokes.map((s) => s.id);
const waitHeld = async () => { for (let k = 0; k < 100 && !held; k++) await T.sleep(100); return Boolean(held); };
const release = async () => { const id = held; hold = false; held = null; await T.cdp('Fetch.continueRequest', { requestId: id }); };
const has = (arr, ids) => ids.every((x) => arr.includes(x));
// 平板上留着的（没存上的那几页，IndexedDB inkthink-unsaved）：每行的笔迹
const keptRows = () => T.evalJS(`indexedDB.databases().then((dbs) => !dbs.some((d) => d.name === 'inkthink-unsaved') ? [] : new Promise((res) => {
  const r = indexedDB.open('inkthink-unsaved'); r.onerror = () => res([]);
  r.onsuccess = () => { const db = r.result; let tx; try { tx = db.transaction('pages', 'readonly'); } catch (e) { db.close(); res([]); return; }
    const q = tx.objectStore('pages').getAll(); q.onsuccess = () => { db.close(); res(q.result.map((row) => JSON.parse(row.body).strokes.map((s) => s.id))); };
    q.onerror = () => { db.close(); res([]); }; }; }))`);
const kept = async (ids) => { for (let t0 = Date.now(); Date.now() - t0 < 15000;) { if ((await keptRows()).some((r) => has(r, ids))) return true; await T.sleep(200); } return false; };

// ---- 第 1 轮：A 扣在路上时又写一笔，B 不发；放行 A 以后 B 接着发，两笔都存上，刷新也在
async function round(y, tag) {
  hold = true; held = null; puts = [];
  await T.pen(T.line(120, y, 200));
  T.ok(tag + '（前提）第一份存盘 A 发出、扣在路上', await waitHeld(), puts);
  await T.pen(T.line(120, y + 50, 200));
  const mine = (await paperInk()).slice(-2);
  // 第二份已经排进存盘队列（停笔 1.2 秒后排）：这时它要么已经发出（旧的做法），要么在等 A
  T.ok(tag + '（前提）第二份已经排进队', await T.waitFor('!window.__ink.S.dirty', 15000));
  await T.sleep(800);
  T.ok(tag + 'A 没回话时同一页不发第二份', puts.length === 1, puts);
  if (tag.includes('第1轮')) T.ok(tag + 'A 挂着时新写的两笔先留在平板上（存了两秒还没成就留）', await kept(mine), await keptRows());
  T.ok(tag + '存盘请求带着存盘序号', puts[0].seq > 0, puts);
  await release();
  T.ok(tag + '放行 A 以后存完、没有失败', await T.saved(15000), await T.evalJS('window.__ink.S.saveState'));
  T.ok(tag + 'A 回话后才发了第二份，序号更大、带着两笔', puts.length === 2 && puts[1].seq > puts[0].seq, puts);
  const server = await serverInk();
  T.ok(tag + '电脑上两笔都在', has(server, mine), { server, mine });
  T.ok(tag + '平板显示「已保存」', (await T.evalJS('window.__ink.S.saveState')) === '已保存');
  return mine;
}
const r1 = await round(250, '[第1轮] ');
await T.reload();
T.ok('[第1轮] 刷新后两笔都在', has(await paperInk(), r1), await paperInk());

// ---- 第 2 轮：同样一遍，之后再写一笔存好，四笔全在（原脚本第 2 轮的「再存一次就自愈」照样成立）
const r2 = await round(450, '[第2轮] ');
await T.pen(T.line(120, 600, 200));
await T.saved(10000);
const all = await serverInk();
T.ok('[第2轮] 再写一笔存好以后，前面几笔全在', has(all, r1.concat(r2)) && all.length === (await paperInk()).length, all);

// ---- 第 3 轮：A 扣在路上时页面要被切走（pagehide）：B 等不了，照发、先到；A 后到，服务认出它旧、不写
{
  hold = true; held = null; puts = [];
  await T.pen(T.line(120, 700, 200));
  T.ok('[切走]（前提）A 发出、扣在路上', await waitHeld(), puts);
  await T.pen(T.line(120, 750, 200), 100);
  const mine = (await paperInk()).slice(-2);
  await T.evalJS("window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }))");
  for (let k = 0; k < 50 && puts.length < 2; k++) await T.sleep(100);
  T.ok('[切走] 页面要被切走时 B 照发，不等 A', puts.length === 2 && puts[1].seq > puts[0].seq, puts);
  for (let k = 0; k < 50 && !has(await serverInk(), mine); k++) await T.sleep(100);
  T.ok('[切走] B 先到，电脑上两笔都在', has(await serverInk(), mine), await serverInk());
  await release();
  await T.sleep(1500);
  const server = await serverInk();
  T.ok('[切走] A 后到以后，电脑上两笔仍在（服务按序号认出旧份，没写）', has(server, mine), { server, mine });
  await T.reload();
  T.ok('[切走] 刷新后两笔都在', has(await paperInk(), mine), await paperInk());
}
await T.finish();
