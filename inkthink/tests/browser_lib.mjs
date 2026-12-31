// 浏览器测试共用的一套：在临时目录里起一个测试服务、开一个无头浏览器，打开现在的页面，
// 提供点按、用笔写、读页面状态的小工具，以及「不对就报错」的 ok / finish。
//
// 用法（每个测试文件）：
//   import { boot } from '../browser_lib.mjs';
//   const T = await boot({ name: 'ink-basic' });
//   T.ok('写上了', (await T.strokes()) === 1, await T.strokes());
//   await T.finish();           // 有一项不对、或页面抛了没接住的错：退出码 1
//
// 临时目录取命令行第一个参数（node tests/browser/xxx.mjs <临时目录>），没给就在系统临时目录下新建一个只给这一次用的。
// 端口自己找空的，几个测试可以同时跑。真实数据（inkthink/data、inkthink/books）不会被碰到。
import { spawn, execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, existsSync, readFileSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

export const APP = join(dirname(fileURLToPath(import.meta.url)), '..');
const venv = [join(APP, '.venv', 'Scripts', 'python.exe'), join(APP, '.venv', 'bin', 'python')].find((p) => existsSync(p));
export const PY = process.env.INK_PYTHON || venv || 'python';
const BROWSERS = [process.env.INK_BROWSER, 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe', 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'];
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// 这一次的临时目录（各个测试在它下面按名字分开）：命令行第一个参数；没给就新建一个，每个进程各用各的，
// 几个直接跑的测试不会挤在同一个固定目录里（以前没给参数时都用系统临时目录下的 inkthink-browser-tests）
export const SP = process.argv[2] || mkdtempSync(join(tmpdir(), 'inkthink-browser-'));
if (!process.argv[2]) process.stderr.write(`  （没给临时目录，用 ${SP}）\n`);

// 系统给的空闲端口偶尔落在 fetch 和浏览器都不肯连的那几个上（6000、6665–6669 等，fetch 规范里的「坏端口」）：
// 服务起得来，但测试这头永远连不上，表现成「等不到 …/bridge/ping」（2026-11-15 碰到过一次 6000）。碰到就再要一个
const BAD_PORTS = new Set([1719, 1720, 1723, 2049, 3659, 4045, 4190, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080]);

function onePort() {
  return new Promise((res, rej) => {
    const s = createServer();
    s.on('error', rej);
    s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); });
  });
}

export async function freePort() {
  for (;;) {
    const p = await onePort();
    if (p >= 1024 && !BAD_PORTS.has(p)) return p;
  }
}

async function waitHttp(u, ms) {
  const t0 = Date.now();
  for (;;) {
    try { const r = await fetch(u); if (r.status < 500) return; } catch (e) { /* 还没起来 */ }
    if (Date.now() - t0 > ms) throw new Error('等不到 ' + u);
    await sleep(200);
  }
}

/**
 * 起服务和浏览器，打开现在的页面。opts：
 *   name      这个测试的名字（临时目录里用它分开）
 *   pages     草稿本一共几页（默认 1）
 *   sessions  连着的对话，默认 [{ sid: 'S1', label: 'idea' }]；cwd 不写就是临时目录；lang 写了就是这个对话明说要 AI 读的语言（hello 的 lang，2026-12-14）
 *   query     打开页面时地址后面再带的参数，比如 '&lang=en'；默认带 lang=zh
 *   width / height  屏幕大小，默认 834 × 1194（竖着的 iPad）
 *   open      false 时不打开页面（只要服务），之后自己调 T.go()
 *   config    测试服务的配置（会写成一个 config.json），比如 { zotero: 'http://127.0.0.1:端口' }
 *   guide     true 时第一次打开照常出新手引导（测引导用）；默认先在这台「设备」上记下「看过了」，免得引导挡着别的测试
 *   env       测试服务多带的环境变量（比如 { INK_TEST_STATIC: 拷出来的 static 文件夹 }）
 *   https     开「出门也能用」（2026-12-13 第四步第一批阶段 2a，测离线副本用）：现生成一张自签证书（localhost、127.0.0.1 两个名字），
 *             测试服务另开 HTTPS 端口，浏览器带上认这张证书的开关（--ignore-certificate-errors-spki-list），页面从页面地址打开。
 *             给 true 或 { page, alt, open }：page 是页面地址的主机名（默认 localhost）；alt 是出门地址（默认没有；写 true 是
 *             https://127.0.0.1:同一个端口，也可以写整个地址）；open: 'http' 时页面从 http 端口打开（默认从页面地址打开）。
 *             T.B 照旧是 http 端口（Node 自己的 fetch 不认自签证书），T.H 是 HTTPS 端口的页面地址，T.HPORT 是端口号。
 *             没装 cryptography 时整个测试跳过（打出跳过的原因，退出码 0）
 */
export async function boot(opts = {}) {
  const name = opts.name || 'test';
  const ROOT = join(SP, name), DATA = join(ROOT, 'data'), BOOKS = join(ROOT, 'books'), PROFILE = join(ROOT, 'browser'), OUT = join(ROOT, 'out');
  if (existsSync(ROOT)) rmSync(ROOT, { recursive: true, force: true });
  for (const d of [DATA, BOOKS, PROFILE, OUT]) mkdirSync(d, { recursive: true });
  // run_browser.mjs 跑的：记下是哪一次跑的，它末尾只扫这一次的浏览器配置目录
  if (process.env.INK_BROWSER_RUN) writeFileSync(join(ROOT, '.run'), process.env.INK_BROWSER_RUN, 'utf8');
  // 出门也能用（opts.https）：证书写在这个测试的临时目录里，跑完随目录一起留着（测试证书，不是谁的私钥）
  let H = null, HPORT = 0, spki = '', ho = null;
  if (opts.https) {
    ho = opts.https === true ? {} : opts.https;
    let out;
    try { out = execFileSync(PY, [join(APP, 'tests', 'make_test_cert.py'), ROOT], { encoding: 'utf8' }); } catch (e) {
      if (e.status === 3) { // 没装 cryptography
        console.error('跳过：没装 cryptography，生成不了测试证书');
        console.log(JSON.stringify({ name, fail: [], known: [], passed: 0, skipped: '没装 cryptography' }, null, 1));
        process.exit(0);
      }
      throw e;
    }
    spki = JSON.parse(out).spki;
  }
  const procs = [];
  const run = (c, a, o) => { const p = spawn(c, a, Object.assign({ stdio: 'ignore' }, o)); procs.push(p); return p; };
  // venv 的 python.exe 会再起一个真正的解释器：停的时候连子进程一起停。
  // 已经退出的不按进程号去停：Windows 会把退掉的进程号分给别的程序，照旧号去停会误停别的测试、甚至用户开着的程序（2026-12-31）
  const killTree = (p) => { if (p.exitCode !== null || p.signalCode !== null) return; try { execFileSync('taskkill', ['/PID', String(p.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (e) { /* 已经没了 */ } };
  const killAll = () => procs.forEach((p) => { killTree(p); try { p.kill(); } catch (e) { /* */ } });
  // 浏览器的一次性配置目录跑完就删：留着不管的话每次几十 MB（浏览器自己往里下载组件），2026-11-13 查出两天攒了 801 个、约 30 GB。
  // 浏览器刚被停掉时文件可能还占着，所以重试几次；数据、截图（data、out）留着给人看
  const dropProfile = () => { try { rmSync(PROFILE, { recursive: true, force: true, maxRetries: 20, retryDelay: 150 }); } catch (e) { /* 删不掉：run_browser.mjs 末尾还会再扫一遍 */ } };
  process.on('exit', () => { killAll(); dropProfile(); });

  // 测试服务自己的配置：Zotero 默认指到一个不通的地址，免得哪个测试点了「Zotero」页签就去连电脑上真的 Zotero；
  // 要别的配置（比如假的 Zotero 接口、往来稿导出到哪）用 opts.config 给
  const CONFIG = join(ROOT, 'config.json');
  const SRV_OPTS = opts.env ? { cwd: APP, env: Object.assign({}, process.env, opts.env) } : { cwd: APP };
  // 确认端口上回话的是这个测试自己起的服务：/bridge/ping 通了，并且用自己数据目录里的访问码请求 /api/config 拿到 200
  // （几个测试同时跑时，空端口是先要来再给服务用的，中间可能被别的测试的服务占去：这时自己的服务起不来、退出，
  // 端口上回话的是别人的服务，访问码对不上）。开了 https 时还要 HTTPS 也开起来了（服务先占 http 端口、再开 HTTPS、才开始回话，
  // 所以回话时 HTTPS 开没开已经定了；HTTPS 端口被占时服务不退出，只是不开 HTTPS，/api/config 里就没有 away）。
  // 返回 { code }；不是自己的、或等了 ms 毫秒还没好，返回 { why }
  const serverUp = async (p, base, ms) => {
    let exited = p.exitCode !== null || p.signalCode !== null;
    const onExit = () => { exited = true; };
    p.once('exit', onExit);
    try {
      const t0 = Date.now();
      let why = `${Math.round(ms / 1000)} 秒没起来`;
      for (;;) {
        if (exited) return { why: '服务进程退出了（端口可能被别的程序占了）' };
        let up = false;
        try { up = (await fetch(`${base}/bridge/ping`, { signal: AbortSignal.timeout(5000) })).status < 500; } catch (e) { /* 还没起来 */ }
        const cf = join(DATA, 'access_code.txt'), c = up && existsSync(cf) ? readFileSync(cf, 'utf8').trim() : '';
        if (c) {
          try {
            const r = await fetch(`${base}/api/config`, { headers: { 'X-Access': c }, signal: AbortSignal.timeout(5000) });
            if (r.status !== 200) why = `端口上回话的不是自己的服务（自己的访问码请求 /api/config 回 ${r.status}）`;
            else if (ho && !(await r.json()).away) return { why: `HTTPS 端口 ${HPORT} 没开起来（可能被别的程序占了）` };
            else return { code: c };
          } catch (e) { /* 正好在起、在停 */ }
        }
        if (Date.now() - t0 > ms) return { why };
        await sleep(200);
      }
    } finally { p.off('exit', onExit); }
  };
  let PORT = 0, B = '', SRV_ARGS = null, srv = null, code = '';
  for (let k = 1; ; k++) {
    PORT = await freePort();
    B = `http://127.0.0.1:${PORT}`;
    const extra = {};
    if (ho) {
      HPORT = await freePort();
      H = `https://${ho.page || 'localhost'}:${HPORT}`;
      const alt = ho.alt === true ? `https://127.0.0.1:${HPORT}` : ho.alt || '';
      Object.assign(extra, { tls_cert: 'cert.pem', tls_key: 'cert.key', https_port: HPORT, page_url: H }, alt ? { away_url: alt } : {});
    }
    writeFileSync(CONFIG, JSON.stringify(Object.assign({ zotero: 'http://127.0.0.1:9' }, extra, opts.config || {})), 'utf8');
    SRV_ARGS = ['server.py', '--host', '127.0.0.1', '--port', String(PORT), '--data', DATA, '--books', BOOKS, '--config', CONFIG];
    srv = run(PY, SRV_ARGS, SRV_OPTS);
    const up = await serverUp(srv, B, 20000);
    if (up.code) { code = up.code; break; }
    killTree(srv);
    try { srv.kill(); } catch (e) { /* */ }
    if (k >= 5) throw new Error(`测试服务起了 ${k} 次都没起在自己的端口上：${up.why}`);
    process.stderr.write(`  （测试服务没起在端口 ${PORT} 上：${up.why}；换一个端口再起）\n`);
  }
  // 页面从哪个地址打开：平时是 http 端口；开了 https 时是页面地址（open: 'http' 时仍是 http 端口）
  const PAGE_BASE = H && !(opts.https && opts.https.open === 'http') ? H : B;
  const T = { SP, ROOT, DATA, BOOKS, OUT, B, PORT, H, HPORT, PAGE_BASE, CONFIG, code, sleep, srv, DBG: 0 }; // DBG：浏览器的调试端口（要开第二个页面的测试用，阶段 3），浏览器起来后填上
  // 真的连不上电脑：把测试服务停掉，之后原样起回来（同一个端口、同一份数据目录，访问码、配对过的设备、数据编号都不变）。
  // 不用拦请求的办法（Network.setBlockedURLs）：页面离开那一下发出的请求它拦不住，照样到得了服务
  T.stopServer = async () => {
    killTree(T.srv);
    for (let k = 0; k < 60; k++) { try { await fetch(`${B}/bridge/ping`); } catch (e) { return; } await sleep(100); }
    throw new Error('测试服务停不下来');
  };
  // 起回来也确认是自己的服务（不换端口：页面和数据都认着这个端口）
  // 刚停掉的服务的端口偶尔一时还绑不上（2026-12-14 两个目录同时跑整套时 offline_carry 碰到一次：新起的服务马上退出），
  // 起不来就隔一秒在同一个端口再起，最多 10 次；10 次都不行才算出错
  T.startServer = async () => {
    let up = null;
    for (let k = 1; k <= 10; k++) {
      T.srv = run(PY, SRV_ARGS, SRV_OPTS);
      up = await serverUp(T.srv, B, 20000);
      if (up.code) break;
      if (T.srv.exitCode === null && T.srv.signalCode === null) killTree(T.srv); // 已经退出的不再按进程号去停（号可能已给了别的进程）
      process.stderr.write(`  （测试服务第 ${k} 次没在原来的端口 ${PORT} 上起回来：${up.why}；一秒后再起）\n`);
      await sleep(1000);
    }
    if (!up.code) throw new Error(`测试服务起了 10 次都没在原来的端口 ${PORT} 上起回来：${up.why}`);
    await T.hello();
  };

  // ---- 和服务说话
  // 插件那一侧的接口（/bridge/...）：本机来的不用访问码
  T.post = async (path, body) => { const r = await fetch(B + path, { method: 'POST', body: JSON.stringify(body || {}), headers: { 'Content-Type': 'application/json' } }); return r.json(); };
  T.postRaw = (path, body) => fetch(B + path, { method: 'POST', body: JSON.stringify(body || {}), headers: { 'Content-Type': 'application/json' } });
  T.get = async (path) => (await fetch(B + path)).json();
  // 平板那一侧的接口（/api/...）：带访问码
  T.api = (path, o = {}) => fetch(B + path, Object.assign({}, o, { headers: Object.assign({ 'X-Access': code, 'Content-Type': 'application/json' }, o.headers || {}) }));
  T.apiJson = async (path, o) => (await T.api(path, o)).json();
  T.poll = async (sid) => (await T.get(`/bridge/poll?sid=${sid}`)).submission;
  T.waitSub = async (sid, tries = 40) => { for (let i = 0; i < tries; i++) { const s = await T.poll(sid); if (s) return s; await sleep(250); } return null; };
  T.metaOf = (sub) => JSON.parse(readFileSync(join(DATA, 'submissions', sub.id, 'meta.json'), 'utf8'));
  T.pageFile = (nbDir, i) => { const f = join(DATA, 'notebooks', nbDir, `page-${String(i).padStart(4, '0')}.json`); return existsSync(f) ? JSON.parse(readFileSync(f, 'utf8')) : null; };

  for (let k = 1; k < (opts.pages || 1); k++) await T.api('/api/notebook/addpage?nb=scratch', { method: 'POST', body: '' });
  const sessions = opts.sessions || [{ sid: 'S1', label: 'idea' }];
  T.hello = () => Promise.all(sessions.map((s) => T.post('/bridge/hello', { sid: s.sid, label: s.label, cwd: s.cwd || SP, ...(s.lang ? { lang: s.lang } : {}) })));
  await T.hello();
  const keepAlive = setInterval(() => T.hello().catch(() => {}), 5000);
  T.stopHello = () => clearInterval(keepAlive);

  // ---- 浏览器
  const exe = BROWSERS.find((p) => p && existsSync(p));
  if (!exe) throw new Error('找不到 Edge 或 Chrome；可以用环境变量 INK_BROWSER 指定');
  // 后三个开关：不让浏览器在后台联网、下载组件和自带的应用（配置目录就是被这些撑大的）；测试只连本机
  // 调试端口让浏览器自己挑（=0），挑好后它写在配置目录的 DevToolsActivePort 第一行：不再先要一个空端口、过一会儿才给浏览器用——
  // 几个测试同时跑时，中间那段这个端口可能被别的测试的浏览器占去，这个测试就会连到别人的浏览器上去点，不报错
  // Edge 在带 __COMPAT_LAYER 环境变量的窗口里会自己重开一份、原来的进程退出，killAll 按进程号就关不到它：2026-12-29 一次测试
  // 留下 232 个没退的 Edge，把整台电脑的内存耗光。这个开关让它不重开；别的浏览器不认，不碍事
  const startBrowser = () => run(exe, ['--headless=new', '--edge-skip-compat-layer-relaunch', '--remote-debugging-port=0', `--user-data-dir=${PROFILE}`, '--no-first-run', '--disable-sync', '--disable-extensions',
    '--disable-component-update', '--disable-background-networking', '--disable-default-apps',
    ...(spki ? [`--ignore-certificate-errors-spki-list=${spki}`] : []), 'about:blank']);
  const DTAP = join(PROFILE, 'DevToolsActivePort');
  // 浏览器自己挑的端口也会落在 BAD_PORTS 里（2026-12-31 一遍整套里碰到 6697 和 6566，两个测试报「等不到 …/json/version」）：
  // 停掉它、等它退干净，清空配置目录，再起一个（接着用原来的配置目录，新起的浏览器起不来，试出来的）
  for (let k = 1; ; k++) {
    const browser = startBrowser();
    T.DBG = 0;
    for (const t0 = Date.now(); ;) {
      try { T.DBG = Number(readFileSync(DTAP, 'utf8').split(/\r?\n/)[0]) || 0; } catch (e) { /* 还没写 */ }
      if (T.DBG > 0) break;
      if (Date.now() - t0 > 30000) throw new Error(`浏览器 30 秒没写出调试端口（${DTAP}）`);
      await sleep(100);
    }
    if (!BAD_PORTS.has(T.DBG)) break;
    if (k >= 5) throw new Error(`浏览器起了 ${k} 次，调试端口都在不许连的名单里（这次是 ${T.DBG}）`);
    process.stderr.write(`  （浏览器的调试端口 ${T.DBG} 不许连，重新起一个）\n`);
    killTree(browser);
    for (let n = 0; n < 100 && browser.exitCode === null && browser.signalCode === null; n++) await sleep(100);
    rmSync(PROFILE, { recursive: true, force: true, maxRetries: 20, retryDelay: 150 });
    mkdirSync(PROFILE, { recursive: true });
  }
  const DBG = T.DBG;
  await waitHttp(`http://127.0.0.1:${DBG}/json/version`, 30000);
  const tab = (await (await fetch(`http://127.0.0.1:${DBG}/json/list`)).json()).find((t) => t.type === 'page');
  const ws = new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.addEventListener('open', r); ws.addEventListener('error', j); });
  let mid = 0;
  const pending = new Map(), errors = [], listeners = [];
  T.errors = errors; // 页面里没接住的错
  // 听浏览器发来的事件（比如 Fetch.requestPaused：拦下某个请求、过一会儿再放行）：T.onCdp('Fetch.requestPaused', (params) => …)
  T.onCdp = (method, fn) => listeners.push([method, fn]);
  ws.addEventListener('message', (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); }
    if (msg.method === 'Runtime.exceptionThrown') errors.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text);
    if (msg.method) for (const [k, fn] of listeners) if (k === msg.method) fn(msg.params);
  });
  // 一般的调用 15 秒没回算出错。打开、刷新页面（Page.navigate、Page.reload）要等页面的第一个回话才回，几个测试同时跑、机器忙时
  // 会超过 15 秒（2026-12-14 8 路同时跑时一遍里 26 个测试卡在第一次打开），这两个放到 60 秒
  const cdpLimit = (method) => (method === 'Page.navigate' || method === 'Page.reload' ? 60000 : 15000);
  const cdp = (method, params) => new Promise((res, rej) => {
    const ms = cdpLimit(method);
    const id = ++mid, t = setTimeout(() => { pending.delete(id); rej(new Error(`CDP ${method} ${ms / 1000} 秒没回`)); }, ms);
    pending.set(id, (msg) => { clearTimeout(t); if (msg.error) rej(new Error(`CDP ${method}: ${msg.error.message}`)); else res(msg.result); });
    ws.send(JSON.stringify({ id, method, params: params || {} }));
  });
  T.cdp = cdp;
  // 在页面里算一个表达式（可以是 async 的立即执行函数），返回它的值；表达式自己抛错时这里也抛错
  T.evalJS = async (e) => {
    const r = await cdp('Runtime.evaluate', { expression: e, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error('页面里出错：' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    return r.result.value;
  };
  T.shot = async (file) => { const r = await cdp('Page.captureScreenshot', { format: 'png' }); writeFileSync(join(OUT, file), Buffer.from(r.data, 'base64')); return join(OUT, file); };
  await cdp('Runtime.enable');
  await cdp('Page.enable');
  await cdp('Emulation.setDeviceMetricsOverride', { width: opts.width || 834, height: opts.height || 1194, deviceScaleFactor: 1, mobile: true });
  await cdp('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 });
  // 新手引导第一次打开时出来、盖在纸上面：别的测试先记下「看过了」（和点过「知道了」一样存在这台设备上）。
  // 页面本身不看测试参数，真的第一次打开照样出引导；测引导的用 guide: true
  if (!opts.guide) await cdp('Page.addScriptToEvaluateOnNewDocument', { source: "try { localStorage.setItem('inkthink.guideSeen', 'true'); } catch (e) {}" });
  // 样式方案试看：环境变量 INK_RESTYLE 指着一个脚本文件，每次页面打开前注入（它在页面载入后改写样式表的规则），只为出对比截图；平时不设
  if (process.env.INK_RESTYLE) await cdp('Page.addScriptToEvaluateOnNewDocument', { source: readFileSync(process.env.INK_RESTYLE, 'utf8') });

  // 等页面开好：本子和这一页都载入了、连上了服务
  T.ready = async (ms = 30000) => {
    const t0 = Date.now();
    while (!(await T.evalJS(`Boolean(window.__ink && window.__ink.S.page && window.__ink.S.online)`).catch(() => false))) {
      if (Date.now() - t0 > ms) throw new Error(`页面 ${Math.round(ms / 1000)} 秒没打开`);
      await sleep(300);
    }
    await sleep(600);
  };
  // 打开（或重新打开）页面。query 是地址后面再带的参数；带 raw: true 时 query 就是整个查询串（不自动加访问码等）
  T.go = async (query = '', o = {}) => {
    // 页面取地址里第一个 lang：query 里自己带了 lang 就不再加 lang=zh
    const q = o.raw ? query : `?k=${code}${/(^|[?&])lang=/.test(query) ? '' : '&lang=zh'}${query}`;
    const url = `${PAGE_BASE}/${o.path || ''}${q}`;
    await cdp('Page.navigate', { url });
    // 不等页面开好的（比如故意用旧访问码打开、等着出「需要访问码」）：纸那一页至少等它的脚本跑起来（window.__ink 有了）。
    // 2026-11-14 整套跑时 devices 几次卡在这一步，单独跑都好；卡住那次查到：页面和各个文件都取到了，app.js 却没跑完
    // （没有 window.__ink、没发任何 /api 请求、也没报错）。原因没查清，先照下面开纸的办法：15 秒还没跑起来就重新打开一次。
    // 别的页（path 不空，比如 qr）没有 window.__ink，不等。
    if (o.wait === false) {
      await cdp('Page.bringToFront').catch(() => {});
      if (o.path) return;
      const ran = async (ms) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await T.evalJS('Boolean(window.__ink)').catch(() => false)) return true; await sleep(50); } return false; };
      if (!(await ran(15000))) {
        process.stderr.write('  （页面的脚本 15 秒没跑起来，重新打开一次）\n');
        await cdp('Page.navigate', { url });
        await cdp('Page.bringToFront').catch(() => {});
        await ran(30000);
      }
      return;
    }
    // 几个测试同时起浏览器时，偶尔这一页被挤到后台、迟迟开不好（2026-11-12 整套跑第 3 遍时碰到一次）：
    // 先把它拿到前台；15 秒还没好就重新打开一次再等
    await cdp('Page.bringToFront').catch(() => {});
    try { await T.ready(15000); } catch (e) {
      process.stderr.write('  （页面 15 秒没开好，重新打开一次）\n');
      await cdp('Page.navigate', { url });
      await cdp('Page.bringToFront').catch(() => {});
      await T.ready(30000);
    }
    await cdp('Page.bringToFront');
  };
  // 刷新也会碰到上面那种「被挤到后台、迟迟开不好」（2026-11-14 整套跑时 answer_card 碰到一次，单独跑三遍都好）：同样拿到前台、重试一次
  T.reload = async () => {
    await cdp('Page.reload');
    await cdp('Page.bringToFront').catch(() => {});
    try { await T.ready(15000); } catch (e) {
      process.stderr.write('  （刷新后 15 秒没开好，再刷新一次）\n');
      await cdp('Page.reload');
      await cdp('Page.bringToFront').catch(() => {});
      await T.ready(30000);
    }
  };

  // ---- 看页面
  T.visible = (sel) => T.evalJS(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return false; const cs = getComputedStyle(e);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && e.getClientRects().length > 0; })()`);
  T.text = (sel) => T.evalJS(`(document.querySelector(${JSON.stringify(sel)}) || {}).textContent || ''`);
  T.count = (sel) => T.evalJS(`document.querySelectorAll(${JSON.stringify(sel)}).length`);
  // 一直等到表达式为真（返回 true），等不到返回 false。表达式可以是一个 Promise（比如 caches.keys().then(…)）：等它有了结果再看真假。
  // 以前算的是 Boolean(表达式)，Promise 本身总是真的，这种条件一下就算等到了、其实没等（2026-12-14 查出：offline_update、offline_shell、
  // offline_carry 里等离线副本缓存、等平板上那份的几处都是这样）
  T.waitFor = async (expr, ms = 8000) => {
    const t0 = Date.now();
    for (;;) {
      if (await T.evalJS(`(async () => Boolean(await (${expr})))()`).catch(() => false)) return true;
      if (Date.now() - t0 > ms) return false;
      await sleep(200);
    }
  };
  // 页面坐标（纸上的 x、y）→ 屏幕坐标
  T.screenOf = (wx, wy) => T.evalJS(`(() => { const S = window.__ink.S, r = document.querySelector('#stage').getBoundingClientRect(), v = S.view;
    return [r.left + v.tx + ${wx} * v.s, r.top + v.ty + ${wy} * v.s]; })()`);
  T.centerOf = (sel) => T.evalJS(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return null; const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);

  // ---- 动手
  // 真的点一下屏幕上的一点（有 pointerdown / pointerup），算鼠标
  T.tapAt = async (x, y, wait = 400) => {
    await cdp('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', buttons: 1, clickCount: 1 });
    await cdp('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', buttons: 0, clickCount: 1 });
    await sleep(wait);
  };
  T.tap = async (sel, wait = 500) => { const c = await T.centerOf(sel); if (!c) return false; await T.tapAt(c[0], c[1], wait); return true; };
  // 手指点一下屏幕上的一点（触摸事件）
  T.fingerTapAt = async (x, y, wait = 400) => {
    await cdp('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y, id: 1 }] });
    await cdp('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await sleep(wait);
  };
  // 用笔画一笔：points 是页面坐标 [[x, y], …]
  T.pen = async (points, wait = 300) => {
    const base = { pointerType: 'pen', button: 'left' }, sp = [];
    for (const p of points) sp.push(await T.screenOf(p[0], p[1]));
    await cdp('Input.dispatchMouseEvent', Object.assign({ type: 'mousePressed', x: sp[0][0], y: sp[0][1], buttons: 1, clickCount: 1 }, base));
    for (const p of sp.slice(1)) await cdp('Input.dispatchMouseEvent', Object.assign({ type: 'mouseMoved', x: p[0], y: p[1], buttons: 1 }, base));
    const l = sp[sp.length - 1];
    await cdp('Input.dispatchMouseEvent', Object.assign({ type: 'mouseReleased', x: l[0], y: l[1], buttons: 0, clickCount: 1 }, base));
    await sleep(wait);
  };
  T.line = (x0, y, len, n = 10) => Array.from({ length: n }, (_, i) => [x0 + (i * len) / (n - 1), y]);
  T.tool = async (name) => { await T.evalJS(`(() => { const b = document.querySelector('#tools [data-tool=${name}]') || document.querySelector('#rail [data-tool=${name}]'); b.click(); })()`); await sleep(150); };
  T.strokes = () => T.evalJS(`window.__ink.S.page.strokes.filter((s) => !s.erasedAt).length`);
  T.openPage = async (i) => { await T.evalJS(`window.__ink.openPage(${i})`); await sleep(1200); };
  T.openNotebook = async (id, i = 0) => { await T.evalJS(`window.__ink.openNotebook(${JSON.stringify(id)}, ${i})`); await sleep(1200); };
  // 等这一页存到服务器上（写完字后要等一下才存）：没有待存的改动，也没有还在路上的存盘请求
  // （页面里 dirty 在排进队列时就清了，请求没回来之前 saveTryAt 一直不是 0）
  T.saved = (ms = 8000) => T.waitFor(`!window.__ink.S.dirty && !window.__ink.S.saveTryAt`, ms);

  // ---- 记结果
  const R = { name, fail: [], known: [], passed: 0 };
  T.R = R;
  T.ok = (label, cond, got) => {
    process.stderr.write((cond ? '  ok ' : 'FAIL ') + label + (cond ? '' : ' → ' + JSON.stringify(got)) + '\n');
    if (cond) R.passed++; else R.fail.push({ name: label, got });
    return Boolean(cond);
  };
  // 已知不过的一项（现在的页面上这个功能是坏的，等用户定怎么办）：不算失败，单独列出来；哪天它过了也会提醒
  T.known = (label, cond, why, got) => {
    process.stderr.write((cond ? ' !ok ' : 'KNOWN ') + label + (cond ? '（原来标着已知不过，现在过了：把 known 改回 ok）' : ' → ' + why) + '\n');
    R.known.push({ name: label, why, passedNow: Boolean(cond), got });
    return Boolean(cond);
  };
  // 收尾：打印结果，关掉服务和浏览器。有一项不对、或页面里有没接住的错（ignoreErrors 为 true 时不算），退出码 1
  T.finish = async (o = {}) => {
    clearInterval(keepAlive);
    const errs = o.ignoreErrors ? [] : (o.errors || errors);
    R.errors = errs;
    console.log(JSON.stringify(R, null, 1));
    try { ws.close(); } catch (e) { /* */ }
    killAll();
    process.exit(R.fail.length || errs.length ? 1 : 0);
  };
  process.on('uncaughtException', (e) => { console.error('测试脚本出错：', e); R.fail.push({ name: '脚本没跑完', got: String(e && e.stack || e) }); console.log(JSON.stringify(R, null, 1)); killAll(); process.exit(1); });
  process.on('unhandledRejection', (e) => { console.error('测试脚本出错：', e); R.fail.push({ name: '脚本没跑完', got: String(e && e.stack || e) }); console.log(JSON.stringify(R, null, 1)); killAll(); process.exit(1); });

  if (opts.open !== false) await T.go(opts.query || '');
  return T;
}
