// 离线副本（2026-12-13 第四步第一批阶段 2a）：开着「出门也能用」、页面从页面地址（HTTPS）打开时。查：
// 1. 登记上了 Service Worker，页面归它管（controller 有值）；第一次见到服务那边的开关只记下；离线副本里有页面和 static 下的文件。
// 2. 添加到主屏幕的提示：不是从主屏幕图标打开的（无头浏览器里就是这样）出一次，点「不再提示」后再打开不出。
// 3. 停掉测试服务（按进程号）后重开页面：从离线副本打开、脚本走完启动（不白屏），顶上是「连不上电脑」；再起服务：接着打开、连上。
// 4. 服务那边的开关（/bridge/offline-reset）：页面开着时断了又连上读到的先不清；再打开时清掉离线副本（塞进去的记号没了）、重新登记上。
// 5. 退路：往离线副本里塞一份坏的 app.js，停服务后打开起不来；起服务后再打开回到网上那一版（能写字），离线副本清掉、
//    这一版记成起不来过、不再登记（同一版只试一次，不来回）。作废以后那一页还归旧的 Service Worker 管，它再取 /static/ 下的文件时
//    会建出一个同名的空缓存（2026-12-14 查清）：那一页上查离线副本缓存里一个文件都没有，再打开（不归它管了）时查缓存名一个都不剩。
// 断网用的是停掉测试服务（浏览器的离线模拟对 Service Worker 发的请求不可靠，2026-12-13 小试验）。只在 Chromium（Edge）上跑过，
// iPad 上的 Safari 没试。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_shell；有一项不对退出码 1。
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-shell', https: true });
const js = T.evalJS;
const BAD = '坏的离线副本（测试塞的）';

const regs = () => js('navigator.serviceWorker.getRegistrations().then((r) => r.length)');
const shellKeys = () => js(`caches.keys().then((k) => k.filter((x) => x.startsWith('ink-shell-') && x !== 'ink-shell-meta'))`);
// 每份离线副本缓存（ink-shell-meta 以外）里各有几个文件；只读，不新建缓存（caches.open 会建，这里先 has 再开）
const shellFiles = () => js(`caches.keys().then((k) => Promise.all(k.filter((x) => x.startsWith('ink-shell-') && x !== 'ink-shell-meta')
  .map((x) => caches.has(x).then((h) => h ? caches.open(x).then((c) => c.keys()).then((r) => [x, r.length]) : [x, 0]))))`);
const meta = () => js(`caches.open('ink-shell-meta').then((c) => c.match('/__ink_shell_meta')).then((r) => r ? r.json() : null)`);
const version = () => js(`fetch('/sw.js', { cache: 'no-store' }).then((r) => r.text()).then((t) => /const VERSION = "(\\w+)"/.exec(t)[1])`);
const nav = (url) => T.cdp('Page.navigate', { url: url || `${T.H}/?k=${T.code}&lang=zh` });

// ================= 1. 登记上
T.ok('页面从页面地址（https://localhost）打开', (await js('location.origin')) === T.H, await js('location.origin'));
T.ok('/api/config 回了 away', Boolean(await js('window.__ink.S.cfg.away && window.__ink.S.cfg.away.page')) , await js('window.__ink.S.cfg'));
T.ok('页面归离线副本管（controller 有值）', await T.waitFor('navigator.serviceWorker.controller', 15000), null);
T.ok('登记了一个，作用域是 /', (await js('navigator.serviceWorker.getRegistration().then((r) => r && r.scope)')) === `${T.H}/`, null);
const v0 = await version();
const keys = await shellKeys();
T.ok('离线副本的缓存按版本号起名', keys.length === 1 && keys[0] === `ink-shell-${v0}`, [keys, v0]);
const cached = await js(`caches.open(${JSON.stringify('ink-shell-' + v0)}).then((c) => c.keys()).then((k) => k.map((r) => new URL(r.url).pathname))`);
T.ok('缓存里有页面本身和 static 下的文件（字体、KaTeX 也在）', ['/', '/static/app.js', '/static/style.css', '/static/i18n.js', '/static/katex/katex.min.js',
  '/static/fonts/xiaolai-gb2312.woff2', '/static/katex/fonts/KaTeX_Main-Regular.woff2'].every((p) => cached.includes(p)) && !cached.includes('/static/sw.js'), cached);
T.ok('第一次见到服务那边的开关：只记下（0）', (await js(`localStorage.getItem('inkthink.awayReset')`)) === '0', await js(`localStorage.getItem('inkthink.awayReset')`));
T.ok('记下了 away（离线打开时用）', (await js(`JSON.parse(localStorage.getItem('inkthink.away')).page`)) === T.H, null);

// ================= 2. 添加到主屏幕的提示
T.ok('不是从主屏幕图标打开：出了「添加到主屏幕」那句', await T.waitFor(`!document.querySelector('#awayTip').hidden && document.querySelector('#awayTip').dataset.kind === 'home'`, 15000),
  await T.text('#awayTip'));
T.ok('那句说的是添加到主屏幕、出门没网也能打开', /添加到主屏幕.*出门没网也能打开/.test(await T.text('#awayTipMsg')), await T.text('#awayTipMsg'));
const tipBg = await js(`getComputedStyle(document.querySelector('#awayTip')).backgroundColor`);
T.ok('提示条是暖灰底（和 --surface-soft 一样）', tipBg === 'rgb(245, 241, 232)', tipBg);
await T.tap('#awayTipClose');
T.ok('点「不再提示」收起', await T.waitFor(`document.querySelector('#awayTip').hidden`, 3000), null);
await T.go();
await sleep(2500);
T.ok('再打开不再出', await js(`document.querySelector('#awayTip').hidden`), await T.text('#awayTip'));
T.ok('再打开时页面仍归离线副本管', await js('Boolean(navigator.serviceWorker.controller)'), null);

// ================= 3. 连不上电脑时从离线副本打开
const n0 = await T.strokes();
await T.stopServer();
await nav();
// 阶段 2b 起：带着本子时不等电脑，用平板上的那份打开（offBoot）；没带的照旧在等电脑（bootWait）
const offlineUp = await T.waitFor(`window.__ink && (window.__ink.S.bootWait || window.__ink.S.offBoot) && !document.querySelector('#trouble').hidden`, 20000);
T.ok('服务停了：页面照样打开、脚本走完启动，在等电脑（或用带着的本子打开了）', offlineUp, await js('({ ink: Boolean(window.__ink), wait: window.__ink && window.__ink.S.bootWait })').catch((e) => String(e)));
T.ok('顶上是「连不上电脑」', (await T.text('#troubleMsg')) === '连不上电脑', await T.text('#troubleMsg'));
T.ok('不白屏：工具条在', await T.visible('#tools'), null);
// 走完启动是页面发话给离线副本、由它记进缓存（异步），机器忙时要过一会儿才记上：等到记上了（没有挂着的「在启动」）再读
await T.waitFor(`caches.open('ink-shell-meta').then((c) => c.match('/__ink_shell_meta')).then((r) => r ? r.json() : null).then((m) => m && !m.pending)`, 30000);
const pend = await meta();
T.ok('走完启动告诉了离线副本（没有挂着的「在启动」）', pend && !pend.pending, pend);
await T.shot('3-offline.png');
await T.startServer();
T.ok('再起服务：接着打开本子、连上了', await T.waitFor('window.__ink.S.online && window.__ink.S.page && !window.__ink.S.bootWait', 20000), null);
T.ok('「连不上电脑」收起', await T.waitFor(`document.querySelector('#trouble').hidden`, 5000), await T.text('#troubleMsg'));
await T.pen(T.line(120, 300, 120));
T.ok('能写、存得上', (await T.strokes()) === n0 + 1 && await T.saved(), null);

// ================= 4. 服务那边的开关
await js(`caches.open(${JSON.stringify('ink-shell-' + v0)}).then((c) => c.put('/static/__mark', new Response('x')))`);
T.ok('（塞进一个记号）', Boolean(await js(`caches.match('/static/__mark').then(Boolean)`)), null);
const rs = await T.post('/bridge/offline-reset', {});
T.ok('二维码页上点了「让平板清掉离线副本」（数加一）', rs.reset === 1, rs);
// 页面开着时断了又连上：这时读到开关变了不清（留到下次打开）
await T.stopServer();
T.ok('（断了：顶上「连不上电脑」）', await T.waitFor(`!window.__ink.S.online`, 30000), null);
await T.startServer();
T.ok('（又连上了）', await T.waitFor(`window.__ink.S.online`, 30000), null);
await sleep(2000);
T.ok('开着页面时连上读到开关变了：先不清（记号还在、记着的数没变、页面仍归离线副本管）',
  Boolean(await js(`caches.match('/static/__mark').then(Boolean)`)) && (await js(`localStorage.getItem('inkthink.awayReset')`)) === '0'
  && await js('Boolean(navigator.serviceWorker.controller)'), await js(`localStorage.getItem('inkthink.awayReset')`));
await T.go();
T.ok('再打开：记下了新的数', (await js(`localStorage.getItem('inkthink.awayReset')`)) === '1', await js(`localStorage.getItem('inkthink.awayReset')`));
T.ok('离线副本清掉了（记号没了）', !(await js(`caches.match('/static/__mark').then(Boolean)`)), null);
T.ok('重新登记上、页面归它管', await T.waitFor('navigator.serviceWorker.controller', 15000) && (await regs()) === 1, await regs());
T.ok('重新装好了这一版', await T.waitFor(`caches.keys().then((k) => k.includes(${JSON.stringify('ink-shell-' + v0)}))`, 30000), await shellKeys());

// ================= 5. 退路：离线副本里那一版起不来
await js(`caches.open(${JSON.stringify('ink-shell-' + v0)}).then((c) => c.put('/static/app.js',
  new Response('throw new Error(${JSON.stringify(BAD)});', { headers: { 'Content-Type': 'application/javascript' } })))`);
await T.stopServer();
await nav();
await sleep(1500);
T.ok('服务停了、离线副本里的 app.js 是坏的：页面起不来', await T.waitFor(`!window.__ink && document.querySelector('#loadTrouble')`, 20000),
  await js('Boolean(window.__ink)').catch((e) => String(e)));
// 起不来也是页面发话给离线副本、由它异步记下（12 路同时跑时读早了还是「在启动」，2026-12-14）：等记成这一版起不来了再读
await T.waitFor(`caches.open('ink-shell-meta').then((c) => c.match('/__ink_shell_meta')).then((r) => r ? r.json() : null)
  .then((m) => m && m.pending && m.pending.failed && m.pending.v === ${JSON.stringify(v0)})`, 30000);
const failed = await meta();
T.ok('起不来告诉了离线副本（这一版标着 failed）', failed && failed.pending && failed.pending.failed && failed.pending.v === v0, failed);
await T.startServer();
await T.go();
T.ok('起服务后再打开：回到网上那一版，本子打开了、连上了', Boolean(await js('window.__ink && window.__ink.S.online && window.__ink.S.page')), null);
T.ok('页面里跑的不是坏的那份', !(await js('Boolean(document.querySelector("#loadTrouble"))')), null);
const after = await meta();
T.ok('这一版记成起不来过', after && (after.bad || []).includes(v0) && !after.pending, after);
// 作废（sw.js 的 giveUp）注销了旧的 Service Worker，但它照样管着这一页，直到这一页关掉。这一页再取 /static/ 下的文件时
// （浏览器晚一点才取的 icon-180.png、manifest 这些，机器忙时排到 syncShell 删完以后），sw.js 的 asset() 里 caches.open
// 会建出一个同名的空缓存，这一页里没人再删它（2026-12-14 查清：整套同时跑时这里偶尔不过就是它）。页面和 sw.js 都不凭缓存名
// 认这一版能用：openPage 看缓存里有没有「/」，没登记也就没人接下一次打开。这里先照这个时机直接取一次，让每次都走到这条路上；
// 这一页上查的是哪份离线副本缓存里都没有文件（没有页面、没有 app.js），缓存名一个都不剩放到下面再打开时查
await js(`fetch('/static/style.css?after-give-up=' + Date.now()).then((r) => r.status)`);
T.ok('（作废以后这一页仍归旧的 Service Worker 管，登记数是 0）', (await js('Boolean(navigator.serviceWorker.controller)')) && (await regs()) === 0, await regs());
const files = await shellFiles();
T.ok('离线副本清掉了：哪份离线副本缓存里都没有文件', files.every(([, n]) => n === 0), files);
await sleep(3000);
T.ok('同一版不再登记（装不上，登记被浏览器去掉）', (await regs()) === 0, await regs());
const n1 = await T.strokes();
await T.pen(T.line(120, 380, 120));
T.ok('网上那一版能写、存得上', (await T.strokes()) === n1 + 1 && await T.saved(), null);
await T.go();
T.ok('再打开一次：照样是网上那一版，不来回', Boolean(await js('window.__ink && window.__ink.S.page')) && (await regs()) === 0, await regs());
// T.go 等到 S.online，那时 syncShell 已经删完；这一页不归谁管了，再取 /static/ 也不会再建出来
T.ok('再打开一次：页面不归 Service Worker 管了', !(await js('Boolean(navigator.serviceWorker.controller)')), null);
await js(`fetch('/static/style.css?reopened=' + Date.now()).then((r) => r.status)`);
T.ok('再打开一次：离线副本清掉了（缓存名一个都不剩）', (await shellKeys()).length === 0, await shellKeys());

// 塞进去的坏脚本在页面里报的错是这个测试故意造的；别的错照样算
await T.finish({ errors: T.errors.filter((e) => !String(e).includes(BAD)) });
