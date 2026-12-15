// 连回电脑时把眼前这本的页序换成电脑上的（2026-12-13 第四步第一批阶段 2b 的 carrySyncCurrent，阶段 3 补的测试）：
// 断开期间别处在这本里插了一页，而「页序变了」的事件平板补不上（插页以后电脑上的服务重启过，以前的事件没了）。
// 平板连上后什么都不写：眼前这本的页数、页序也换成了电脑上的，人还留在原来那一页上。
// 只在 Chromium（Edge）上跑过，iPad 上的 Safari 没试。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_resync；有一项不对退出码 1。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-resync', https: true, pages: 2 });
const js = T.evalJS;
const keysHere = () => js(`window.__ink.S.nb.pageInfo.map((p) => String(p.key)).join()`);
const keysThere = async () => (await T.apiJson('/api/notebook?nb=scratch')).pageInfo.map((p) => String(p.key)).join();

T.ok('页面归离线副本管、带着草稿本', await T.waitFor('navigator.serviceWorker.controller', 15000) && await T.waitFor('window.__ink.CARRY.have.has("scratch")', 15000), null);
await T.openPage(1);
const here = await js('String(window.__ink.S.nb.pageInfo[1].key)');
let blocking = true;
T.onCdp('Fetch.requestPaused', (p) => {
  if (blocking) T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'ConnectionFailed' }).catch(() => {});
  else T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/*', requestStage: 'Request' }] });
T.ok('（断开了）', await T.waitFor('!window.__ink.S.online', 40000), null);
await T.api('/api/page/insert', { method: 'POST', body: JSON.stringify({ nb: 'scratch', after: -1 }) });
await T.stopServer();
await T.startServer();
T.ok('（电脑上草稿本现在三页，平板手上还是两页）', (await keysThere()).split(',').length === 3 && (await js('window.__ink.S.nb.pages')) === 2, await keysThere());
blocking = false;
T.ok('连上后什么都不写：页序换成了电脑上的', await T.waitFor('window.__ink.S.online', 40000)
  && await (async () => { for (let k = 0; k < 40; k++) { if ((await keysHere()) === (await keysThere())) return true; await T.sleep(250); } return false; })(),
  [await keysHere(), await keysThere()]);
T.ok('人还在原来那一页上（现在是第 3 页）', (await js('String(window.__ink.S.nb.pageInfo[window.__ink.S.idx].key)')) === here && (await js('window.__ink.S.idx')) === 2,
  await js('window.__ink.S.idx'));
T.ok('页面里没有没接住的错', T.errors.length === 0, T.errors);
await T.finish();
