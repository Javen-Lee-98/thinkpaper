// 出门地址（2026-12-13 第四步第一批阶段 2a）：平板总是从页面地址打开；页面地址连不上时，接口自己改走出门地址，用户不用换地址。
// 测试服务的页面地址是 https://localhost:端口，出门地址是 https://127.0.0.1:同一个端口（同一个 HTTPS 服务，证书两个名字都有）。
// 「页面地址连不上」用浏览器的拦截（CDP Fetch.failRequest）造：发往 https://localhost:端口/api/ 的请求一律连不上，页面本身照样
// 从离线副本打开。查：接口换到出门地址（跨源，服务回跨源的头）；能写、存得上（存到了电脑上）；能交给 AI、AI 放的图显示得出来、
// 再交一次时把图画进发给 AI 的图里不出错（跨源的图按 crossOrigin 取，画布没被「污染」）；抽屉里的缩略图显示得出；
// 页面地址又通了：隔一阵自己换回页面地址；两个地址都不通才算「连不上电脑」。只在 Chromium 上跑过。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_away；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { join } from 'node:path';
import { boot, sleep, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-away', https: { alt: true } });
const js = T.evalJS;
const ALT = `https://127.0.0.1:${T.HPORT}`;
const PNG = join(T.OUT, 'green.png');
execFileSync(PY, ['-c', `import sys, pymupdf as fitz
pm = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 300, 150), 0)
pm.set_rect(pm.irect, (170, 225, 170))
pm.save(sys.argv[1])`, PNG]);

let blockHome = false, blocked = 0, hang = false, hangAlt = false;
T.onCdp('Fetch.requestPaused', (p) => {
  if (p.request.url.startsWith(`${ALT}/api/`) && hangAlt) return; // 出门地址挂着不回（在家、Tailscale 没开时多半这样）
  const home = p.request.url.startsWith(`${T.H}/api/`);
  if (home && blockHome) blocked++;
  if (home && blockHome && hang) return; // 一直挂着不回（页面地址在外面的网络上可能这样）
  T.cdp(home && blockHome ? 'Fetch.failRequest' : 'Fetch.continueRequest',
    home && blockHome ? { requestId: p.requestId, errorReason: 'ConnectionRefused' } : { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: `${T.H}/api/*`, requestStage: 'Request' }, { urlPattern: `${ALT}/api/*`, requestStage: 'Request' }] });

T.ok('登记上、页面归离线副本管', await T.waitFor('navigator.serviceWorker.controller', 15000), null);
T.ok('在家：接口和页面同一个地址（没有前缀）', (await js('window.__ink.apiBase()')) === '', await js('window.__ink.apiBase()'));
T.ok('away 里有出门地址', (await js('window.__ink.S.cfg.away.alt')) === ALT, await js('window.__ink.S.cfg.away'));

// 在家、出门地址挂着不回：打开时页面地址一通就定，不等出门地址
hangAlt = true;
const tHome = Date.now();
await T.go();
const homeMs = Date.now() - tHome;
T.ok('出门地址挂着不回：打开没被拖慢（不到 3.5 秒，探一个地址最多等 4 秒）', homeMs < 3500, homeMs);
T.ok('接口仍在页面地址上', (await js('window.__ink.apiBase()')) === '', await js('window.__ink.apiBase()'));
hangAlt = false;

// ================= 页面地址连不上
blockHome = true;
await T.go();
T.ok('页面地址连不上：页面照样打开（从离线副本）、连上了', Boolean(await js('window.__ink.S.online && window.__ink.S.page')), null);
T.ok('接口换到了出门地址', (await js('window.__ink.apiBase()')) === ALT, await js('window.__ink.apiBase()'));
T.ok('（确实拦下了发往页面地址的接口请求）', blocked > 0, blocked);
T.ok('顶上没有「连不上电脑」', await js(`document.querySelector('#trouble').hidden`), await T.text('#troubleMsg'));
const apiHosts = await js(`[...new Set(performance.getEntriesByType('resource').filter((e) => e.name.includes('/api/') && e.responseStatus === 200).map((e) => new URL(e.name).origin))]`);
T.ok('取到的接口回话都来自出门地址', apiHosts.length >= 1 && apiHosts.every((o) => o === ALT), apiHosts);

const n0 = await T.strokes();
await T.tool('pen');
await T.pen(T.line(120, 420, 300));
T.ok('能写、存得上', (await T.strokes()) === n0 + 1 && await T.saved(), null);
const onDisk = T.pageFile('scratch', 0) || (() => { const fs = JSON.parse(execFileSync(PY, ['-c', `import json,glob,sys
print(json.dumps([json.load(open(f, encoding='utf-8')) for f in glob.glob(sys.argv[1] + '/notebooks/*/page-0000.json')]))`, T.DATA], { encoding: 'utf8' })); return fs[0]; })();
T.ok('存到了电脑上（数据目录里那一页有这一笔）', onDisk && onDisk.strokes && onDisk.strokes.length === n0 + 1, onDisk && onDisk.strokes && onDisk.strokes.length);

// 交给 AI，AI 放一张图回来
await T.tap('#check');
const sub = await T.waitSub('S1');
T.ok('经出门地址交给了 AI', Boolean(sub), sub);
const rep = await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items: [{ type: 'figure', anchor: 'g1', path: PNG, text: '图注' }] });
const image = '#aiUnderRoot > [data-id] > image.fig';
T.ok('AI 放的图到了（事件也经出门地址收到）', rep.ok === true && await T.waitFor(`document.querySelector('${image}')`, 15000), rep);
const href = await js(`document.querySelector('${image}').getAttribute('href')`);
T.ok('图的地址带着出门地址的前缀', href.startsWith(`${ALT}/api/figure?`), href);
const fig = await js(`(async () => { const im = new Image(); im.src = document.querySelector('${image}').getAttribute('href'); await im.decode(); return im.naturalWidth; })()`);
T.ok('图显示得出（取得到、解得开）', fig === 300, fig);
const clean = await js(`(async () => { const name = window.__ink.S.page.ai.find((a) => a.fig).img, im = window.__ink.figImage(name);
  if (!im.complete) await new Promise((r) => { im.onload = im.onerror = r; });
  const c = document.createElement('canvas'); c.width = 20; c.height = 20; c.getContext('2d').drawImage(im, 0, 0, 20, 20);
  try { c.toDataURL(); return { ok: true, cors: im.crossOrigin }; } catch (e) { return { ok: false, err: String(e), cors: im.crossOrigin }; } })()`);
T.ok('跨源的图画进画布后导得出（没被污染）', clean.ok && clean.cors === 'anonymous', clean);
await T.evalJS('window.__ink.S.aiQueue.then(() => true)');
await sleep(1500);
await T.pen(T.line(120, 560, 200));
await T.tap('#check');
let sub2 = null;
for (let i = 0; i < 40 && !sub2; i++) { const s = await T.poll('S1'); if (s && s.id !== sub.id) sub2 = s; else await sleep(250); }
T.ok('再交一次（发给 AI 的图里画着那张图）：交出去了', Boolean(sub2), sub2);

// 抽屉里的缩略图
await T.tap('#chipRow #nbChip');
await sleep(800);
const th = await js(`(async () => { const im = document.querySelector('#thumbs img, .th img'); if (!im) return null;
  if (!im.complete) await new Promise((r) => { im.onload = im.onerror = r; setTimeout(r, 5000); }); return { src: im.getAttribute('src'), w: im.naturalWidth }; })()`);
T.ok('缩略图经出门地址取到、显示得出', th && th.src.startsWith(`${ALT}/api/thumb?`) && th.w > 0, th);
await T.evalJS(`document.querySelector('#drawer').hidden || document.querySelector('#drawerBtn').click()`).catch(() => {});

// ================= 回到家：页面地址又通了，自己换回去
blockHome = false;
await js('window.__ink.S.homeTry = 0');
T.ok('页面地址又通了：自己换回页面地址', await T.waitFor(`window.__ink.apiBase() === ''`, 15000), await js('window.__ink.apiBase()'));
const n1 = await T.strokes();
await T.pen(T.line(120, 660, 200));
T.ok('换回来以后照样存得上', (await T.strokes()) === n1 + 1 && await T.saved(), null);

// ================= 页面地址一直挂着不回（不是马上连不上）：几秒后照样换到出门地址
blockHome = true; hang = true;
const t0 = Date.now();
await T.go();
T.ok('页面地址挂着不回：页面照样打开、接口换到了出门地址', (await js('window.__ink.apiBase()')) === ALT && Boolean(await js('window.__ink.S.online && window.__ink.S.page')), await js('window.__ink.apiBase()'));
T.ok('没等太久（不到 15 秒）', Date.now() - t0 < 15000, Date.now() - t0);
blockHome = false; hang = false;
await js('window.__ink.S.homeTry = 0');
T.ok('又通了：换回页面地址', await T.waitFor(`window.__ink.apiBase() === ''`, 15000), await js('window.__ink.apiBase()'));

// ================= 两个地址都不通才算连不上
await T.stopServer();
T.ok('服务停了（两个地址都不通）：顶上「连不上电脑」', await T.waitFor(`!document.querySelector('#trouble').hidden && !window.__ink.S.online`, 40000), await T.text('#troubleMsg'));
await T.startServer();
T.ok('再起服务：连上', await T.waitFor(`window.__ink.S.online && document.querySelector('#trouble').hidden`, 30000), await T.text('#troubleMsg'));
await T.finish();
