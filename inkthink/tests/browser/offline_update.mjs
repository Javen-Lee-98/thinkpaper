// 离线副本换新版（2026-12-13 第四步第一批阶段 2a）：static 下的文件一变，/sw.js 里的版本号跟着变；平板连得上电脑时，
// 最迟第二次打开用上新的（第一次打开还是离线副本里的旧版，同时装上新版、删掉旧版的缓存）。
// 为了不改仓库里的文件：把 static 拷一份到临时文件夹，测试服务用它（INK_TEST_STATIC），改的是拷出来的 app.js。
// 只在 Chromium 上跑过。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_update；有一项不对退出码 1。
import { cpSync, appendFileSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { boot, sleep, APP, SP } from '../browser_lib.mjs';

const STATIC = join(SP, 'offline-update-static');
rmSync(STATIC, { recursive: true, force: true });
cpSync(join(APP, 'static'), STATIC, { recursive: true });
const T = await boot({ name: 'offline-update', https: true, env: { INK_TEST_STATIC: STATIC } });
const js = T.evalJS;
const version = () => js(`fetch('/sw.js', { cache: 'no-store' }).then((r) => r.text()).then((t) => /const VERSION = "(\\w+)"/.exec(t)[1])`);
const shellKeys = () => js(`caches.keys().then((k) => k.filter((x) => x.startsWith('ink-shell-') && x !== 'ink-shell-meta'))`);

T.ok('登记上、页面归离线副本管', await T.waitFor('navigator.serviceWorker.controller', 15000), null);
const v0 = await version();
T.ok('离线副本是这一版', await T.waitFor(`caches.keys().then((k) => k.includes('ink-shell-${v0}'))`, 30000), await shellKeys());
await T.go();
T.ok('（改之前再打开：还是旧的那份 app.js）', !(await js('window.__shellMark')), null);

appendFileSync(join(STATIC, 'app.js'), "\nwindow.__shellMark = 'new';\n");
const v1 = await version();
T.ok('改了 static 下一个文件：/sw.js 里的版本号变了', v1 && v1 !== v0, [v0, v1]);

await T.go();
T.ok('第一次打开：还是离线副本里的旧版', !(await js('window.__shellMark')), null);
T.ok('同时装上了新版、删掉了旧版的缓存', await T.waitFor(`caches.keys().then((k) => k.includes('ink-shell-${v1}') && !k.includes('ink-shell-${v0}'))`, 30000), await shellKeys());
await T.go();
T.ok('第二次打开：用上新的', (await js('window.__shellMark')) === 'new', await js('window.__shellMark'));
T.ok('页面照样打开、连着', Boolean(await js('window.__ink.S.online && window.__ink.S.page')), null);

await T.stopServer();
await T.cdp('Page.navigate', { url: `${T.H}/?k=${T.code}&lang=zh` });
// 阶段 2b 起带着本子时用平板上的那份打开（offBoot），不再等电脑
T.ok('停了服务再打开：离线副本里也是新的', await T.waitFor(`window.__shellMark === 'new' && window.__ink && (window.__ink.S.bootWait || window.__ink.S.offBoot)`, 20000), await js('window.__shellMark').catch(String));
await T.startServer();
T.ok('再起服务：连上', await T.waitFor('window.__ink.S.online && window.__ink.S.page', 20000), null);
await T.finish();
