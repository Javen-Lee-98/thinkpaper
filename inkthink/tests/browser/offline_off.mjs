// 离线副本只在「出门也能用」开着、页面从页面地址或出门地址打开时才登记（2026-12-13 第四步第一批阶段 2a）。这一个查没开的时候：
// 在 http://127.0.0.1 上打开（现有的浏览器测试都是这样），没有登记 Service Worker、没有离线副本的缓存、/sw.js 是 404、
// 顶上没有「出门也能用」的提示，/api/config 里没有 away。开了 HTTPS、从 http 端口打开的那一种见 offline_lan.mjs。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_off；有一项不对退出码 1。
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-off' });
const js = T.evalJS;
await sleep(2000);
T.ok('页面在 http://127.0.0.1 上', (await js('location.origin')) === T.B, await js('location.origin'));
T.ok('没有 away', !(await js('"away" in window.__ink.S.cfg')), await js('window.__ink.S.cfg'));
T.ok('没有登记 Service Worker', (await js('navigator.serviceWorker.getRegistrations().then((r) => r.length)')) === 0, null);
T.ok('页面不归谁管', !(await js('Boolean(navigator.serviceWorker.controller)')), null);
T.ok('没有离线副本的缓存', (await js(`caches.keys().then((k) => k.filter((x) => x.startsWith('ink-shell')).length)`)) === 0, null);
T.ok('/sw.js 是 404', (await js(`fetch('/sw.js').then((r) => r.status)`)) === 404, null);
T.ok('顶上没有「出门也能用」的提示', await js(`document.querySelector('#awayTip').hidden`), await T.text('#awayTip'));
T.ok('接口照旧同源（没有前缀）', (await js(`performance.getEntriesByType('resource').filter((e) => e.name.includes('/api/')).every((e) => e.name.startsWith(location.origin))`)), null);
await T.go();
await sleep(1500);
T.ok('再打开一次：照样没有登记', (await js('navigator.serviceWorker.getRegistrations().then((r) => r.length)')) === 0, null);
// 没开时平板上不多存东西（独立审查查出过多存了一个 inkthink.away=null）：离线那一套的本机存储一样都没有
T.ok('本机存储里没有离线那一套的键', (await js(`Object.keys(localStorage).filter((k) => /^inkthink\\.(away|awayReset|tipMoveOff|tipHomeOff|offOps|carry)/.test(k))`)).length === 0,
  await js('Object.keys(localStorage)'));
T.ok('没有 inkthink-offline 这个库', !(await js(`indexedDB.databases ? indexedDB.databases().then((d) => d.some((x) => x.name === 'inkthink-offline')) : false`)), null);
await T.finish();
