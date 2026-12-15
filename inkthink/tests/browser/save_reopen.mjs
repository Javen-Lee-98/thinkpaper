// 存不上时翻走再翻回来，没存上的字不能被电脑上的旧页换掉（2026-12-14 修存盘丢字 F4）：打开一页（单页翻页、连续阅读跳到远处、
// 换本子再回来）时，这一页在存盘队列里有没存上的，就以队里那份为准；存上以后的版本号也回到屏幕上这份上，之后再写不会拿旧底子盖掉。
// 复现原脚本：任务文件夹 2026-12-13-astra-review\verify-A-scripts\f4.mjs。用浏览器调试接口只让存盘失败、取页照常。
// 只在无头 Edge 里测过。跑法：node tests/run_browser.mjs <临时目录> --only save_reopen
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'save-reopen', open: false, pages: 7 });
const pageUrl = (i) => `/api/page?nb=scratch&i=${i}`;
let failPut = false;
T.onCdp('Fetch.requestPaused', (p) => {
  if (p.request.method === 'PUT' && failPut) { T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'Failed' }).catch(() => {}); return; }
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Network.enable');
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/page?*', requestStage: 'Request' }] });
await T.go();
const js = T.evalJS;
const paperIds = () => js('window.__ink.S.page.strokes.map(s => s.id)');
const serverIds = async (i) => (await T.apiJson(pageUrl(i))).strokes.map((s) => s.id);
const settled = () => T.waitFor('!window.__ink.S.dirty && !window.__ink.S.saveTryAt', 30000);
const setFlow = (on) => js(`(async () => { if (window.__ink.S.flow !== ${on}) await window.__ink.toggleFlow(); })()`).then(() => T.sleep(600));

async function scenario(tag, page, away, back) {
  await T.openPage(page);
  await T.pen(T.line(120, 200 + Math.random() * 300, 200));
  await T.saved();
  const X = await serverIds(page);
  failPut = true;
  await T.pen(T.line(120, 650, 200)); // Y：存不上
  const Y = (await paperIds()).at(-1);
  await T.sleep(1600);
  await away();
  await T.sleep(800);
  await back();
  await T.sleep(800);
  const shown = await paperIds();
  T.ok(tag + ' 翻回来纸上有没存上的 Y', shown.includes(Y), { shown, Y });
  await T.pen(T.line(120, 700, 200)); // Z
  const Z = (await paperIds()).at(-1);
  await T.sleep(1600);
  failPut = false;
  T.ok(tag + '（前提）网络恢复后存完', await settled());
  const fin = await serverIds(page);
  T.ok(tag + ' 电脑上 X、Y、Z 都在', X.every((x) => fin.includes(x)) && fin.includes(Y) && fin.includes(Z), { fin, X, Y, Z });
}

// A. 单页：0 → 1 → 0
await setFlow(false);
await scenario('[单页]', 0, () => T.openPage(1), () => T.openPage(0));
// B. 连续阅读：跳到 4 页以外（缓存被清掉）再跳回
await setFlow(true);
await scenario('[连续阅读·跳页]', 0, async () => { await T.openPage(6); await T.sleep(1500); }, () => T.openPage(0));
// C. 换本子再回来（换本子时相邻页的缓存清掉）
await setFlow(false);
const pad = await T.apiJson('/api/notebook/new', { method: 'POST', body: JSON.stringify({ title: '别的本子' }) });
await js('window.__ink.loadNotebooks()');
await scenario('[换本子]', 1, () => T.openNotebook(pad.id), () => T.openNotebook('scratch', 1));

// D. 不接着写那条路：Y 存不上 → 翻走翻回 → 网络恢复、重试把 Y 存上 → 再写一笔 W，Y 不能被同一台的旧底子盖掉
{
  await T.openPage(2);
  await T.pen(T.line(120, 200, 200));
  await T.saved();
  failPut = true;
  await T.pen(T.line(120, 300, 200));
  const Y = (await paperIds()).at(-1);
  await T.sleep(1600);
  await T.openPage(3);
  await T.openPage(2);
  failPut = false;
  for (let k = 0; k < 60; k++) { if ((await serverIds(2)).includes(Y)) break; await T.sleep(200); }
  T.ok('[不写也丢]（前提）重试把 Y 存上了', (await serverIds(2)).includes(Y));
  T.ok('[不写也丢] 纸上也有 Y，版本号跟上了电脑上的', (await paperIds()).includes(Y)
    && (await js('window.__ink.S.page.rev')) === (await T.apiJson(pageUrl(2))).rev, { rev: await js('window.__ink.S.page.rev') });
  await T.pen(T.line(120, 400, 200));
  await T.saved();
  const end = await serverIds(2);
  T.ok('[不写也丢] 再写一笔存好以后，Y 还在', end.includes(Y), end);
}
await T.finish();
