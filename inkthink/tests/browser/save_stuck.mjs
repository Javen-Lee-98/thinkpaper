// 存盘不能被卡死（2026-12-14 修存盘丢字的独立审查查到的两处）：
// 1. 一份存盘一直不回话（连接死了、请求挂住）：同一页的下一份等它最多 5 秒（暂定），过了照发（先后由服务按存盘序号认）；翻页也不被它一直挡住。
// 2. 一笔的抬笔事件丢了（iPad 上偶尔会，见 app.js 落笔那里的说明）：笔已经 2 秒没动，就不再当成「笔落着」，前面写完的照常存。
// 用浏览器调试接口把第一份存盘扣住不放、或只落笔不抬笔造出来。只在无头 Edge 里测过。
// 跑法：node tests/run_browser.mjs <临时目录> --only save_stuck
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'save-stuck', open: false, pages: 3 });
const js = T.evalJS;
const pageUrl = '/api/page?nb=scratch&i=0';
let hold = false, held = null, puts = [];
T.onCdp('Fetch.requestPaused', (p) => {
  if (p.request.method === 'PUT') {
    puts.push(Number(new URL(p.request.url).searchParams.get('seq')) || 0);
    if (hold && !held) { held = p.requestId; return; }
  }
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Network.enable');
await T.go();
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/page?*', requestStage: 'Request' }] });
await js('(async () => { if (window.__ink.S.flow) await window.__ink.toggleFlow(); })()');
await T.sleep(500);
const serverInk = async () => (await T.apiJson(pageUrl)).strokes.map((s) => s.id);
const paperInk = () => js('window.__ink.S.page.strokes.map((s) => s.id)');
const waitHeld = async () => { for (let k = 0; k < 100 && !held; k++) await T.sleep(100); return Boolean(held); };
const has = (list, ids) => ids.every((id) => list.includes(id));

// ---------- 1. 第一份存盘一直不回话
{
  hold = true; held = null; puts = [];
  await T.pen(T.line(120, 200, 200));
  T.ok('（前提）第一份存盘 A 扣住了，一直不放', await waitHeld(), puts);
  const a = held;
  await T.pen(T.line(120, 260, 200));
  const mine = (await paperInk()).slice(-1);
  // 停笔 1.2 秒排进队、等 A 最多 5 秒，之后照发：10 秒里该发出去、存上
  let t0 = Date.now();
  while (Date.now() - t0 < 10000 && !has(await serverInk(), mine)) await T.sleep(200);
  T.ok('A 一直不回话：第二份等了一阵照发，存上了', has(await serverInk(), mine) && puts.length >= 2, { puts, server: await serverInk() });
  t0 = Date.now();
  const opened = await js(`Promise.race([window.__ink.openPage(1).then(() => true), new Promise((r) => setTimeout(() => r(false), 9000))])`);
  T.ok('A 一直不回话：翻页也翻得过去（不一直等它）', opened === true && (await js('window.__ink.S.idx')) === 1, { opened, ms: Date.now() - t0 });
  // 放行 A：它是先发出的旧份，服务认出来不写；电脑上两笔都在
  hold = false; held = null;
  await T.cdp('Fetch.continueRequest', { requestId: a });
  await T.sleep(1500);
  const server = await serverInk();
  T.ok('最后放行 A：电脑上两笔都在，A 没把后写的那笔盖掉', has(server, mine) && server.length === 2, server);
  await T.openPage(0);
}

// ---------- 1b. 一份存盘挂住、队里没有新的：过了 5 秒不把同一份再发一遍（慢网时一份份叠着传，独立审查第二轮查到的）
{
  await T.pen(T.line(120, 330, 200)); await T.saved(10000);
  hold = true; held = null; puts = [];
  await T.pen(T.line(120, 360, 200));
  T.ok('（前提）这一份扣住了', await waitHeld(), puts);
  const a = held, seq = puts[0];
  await js('window.__ink.openPage(1)'); // 翻页：要先存手上的，队里还是扣住的那一份
  await T.sleep(7000);
  T.ok('同一份不再发第二遍', puts.filter((x) => x === seq).length === 1, puts);
  T.ok('翻页翻过去了', (await js('window.__ink.S.idx')) === 1);
  hold = false; held = null;
  await T.cdp('Fetch.continueRequest', { requestId: a });
  T.ok('放行以后存上了', await T.saved(10000) && (await serverInk()).length === 4, await serverInk());
  await T.openPage(0);
}

// ---------- 2. 抬笔事件丢了
{
  await T.pen(T.line(120, 400, 200), 0);
  const x = (await paperInk()).slice(-1);
  // 再落一笔，挪几下，不抬笔
  const [sx, sy] = await T.screenOf(120, 460), sc = await js('window.__ink.S.view.s');
  const base = { pointerType: 'pen', button: 'left' };
  await T.cdp('Input.dispatchMouseEvent', Object.assign({ type: 'mousePressed', x: sx, y: sy, buttons: 1, clickCount: 1 }, base));
  for (let k = 1; k <= 5; k++) await T.cdp('Input.dispatchMouseEvent', Object.assign({ type: 'mouseMoved', x: sx + k * 10 * sc, y: sy, buttons: 1 }, base));
  T.ok('（前提）这一笔落着没抬', await js('Boolean(window.__ink.S.cur)'));
  const t0 = Date.now();
  while (Date.now() - t0 < 8000 && !has(await serverInk(), x)) await T.sleep(200);
  T.ok('抬笔事件丢了：笔 2 秒没动以后，前面写完的那一笔照常存上', has(await serverInk(), x), { ms: Date.now() - t0, server: await serverInk() });
  await T.cdp('Input.dispatchMouseEvent', Object.assign({ type: 'mouseReleased', x: sx + 50 * sc, y: sy, buttons: 0, clickCount: 1 }, base));
  T.ok('之后抬笔：这一笔也存上了', await T.saved(10000) && (await serverInk()).length === (await paperInk()).length, [await serverInk(), await paperInk()]);
}

await T.finish();
