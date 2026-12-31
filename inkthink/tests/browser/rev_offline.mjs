// 离线时排着交给 AI 的页，连回来以前文档换了版（2026-12-20 C19）：排的时候记下这一页的键和 gen，重发时按它（不按重发那一刻手上的）找页：
//   1. B 上写字、断开时点「AI」：排着，记着 B 的键 p0001 和 gen 0
//   2. 连回来以前原文件在最前面加了一页（X A B C）：连上后平板跟着 B（第 3 页），排着的这一项按 p0001、gen 0 换成 B 的新键再交，交的是 B
//   3. 又断开、在 B 上点「AI」排着；连回来以前 B 在新版里没了（X A C）：这一项停住、说明为什么，不交别的页、不一直重试
// 只在 Chromium（Edge）上跑过，iPad 上的 Safari 没试。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --files rev_offline.mjs；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'rev-offline', https: true });
const js = T.evalJS;
const SRC = join(T.ROOT, 'src'), PDF = join(SRC, '例会.pdf');
mkdirSync(SRC, { recursive: true });
const TITLE = { A: 'Intro: weekend trip planner', B: 'Method: simple travel budget', C: 'Result: total cost 300 yuan', X: 'Agenda for today and tomorrow' };
const makePdf = (letters) => execFileSync(PY, ['-c', `import pymupdf as fitz,sys,json
doc=fitz.open()
for t in json.loads(sys.argv[2]):
    p=doc.new_page(width=1000,height=562.5); p.insert_text((60,120),t,fontsize=40)
doc.save(sys.argv[1])`, PDF, JSON.stringify(letters.split('').map((k) => TITLE[k]))]);
const NB = 'book:例会.pdf';
const importPdf = async (letters) => { makePdf(letters); return T.post('/bridge/import', { sid: 'S1', path: PDF }); };
const state = async () => { await T.waitFor(`window.__ink.S.page`); return js(`(() => { const S = window.__ink.S;
  return { idx: S.idx, pages: S.nb.pages, gen: S.nb.gen, online: S.online }; })()`); };
const ops = () => js(`window.__ink.SENDQ.list.map((o) => ({ key: o.key, gen: o.gen, fail: o.fail || '', park: o.park || '' }))`);
const bar = () => js(`(() => { const b = document.querySelector('#sendQ'); return b.hidden ? '' : document.querySelector('#sendQMsg').textContent; })()`);
const keysOf = (s) => { const m = T.metaOf(s); return m.kind === 'scan' ? Object.values(m.pages || {}).map((p) => p.key) : [m.page_key]; };

let blocking = false;
const sends = [], looks = [];
T.onCdp('Fetch.requestPaused', (p) => {
  const u = p.request.url;
  if (blocking) { T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'ConnectionFailed' }).catch(() => {}); return; }
  if (/\/api\/(send|send-all)\b/.test(u) && p.request.method === 'POST') sends.push(u);
  if (/\/api\/notebook\?/.test(u)) looks.push(u);
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});

T.ok('准备：导入成一本 3 页的书', (await importPdf('ABC')).pages === 3);
T.ok('页面归离线副本管', await T.waitFor('navigator.serviceWorker.controller', 15000));
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/*', requestStage: 'Request' }] });
await T.openNotebook(NB, 1);
if (await js('window.__ink.S.flow')) { await js('window.__ink.toggleFlow()'); await T.sleep(600); }
await T.pen(T.line(200, 300, 260));
T.ok('准备：B 上写的存好了', await T.saved(12000));

// ---- 1. 断开，B 上写字、点「AI」：排着
blocking = true;
T.ok('（断开了）', await T.waitFor('!window.__ink.S.online', 40000));
await T.pen(T.line(200, 380, 260));
await T.tap('#check', 900);
T.ok('排着 1 页', await T.waitFor(`window.__ink.SENDQ.list.length === 1`, 6000), await bar());
let q = await ops();
T.ok('排着的这一项记着 B 的键和 gen（p0001、0）', q.length === 1 && q[0].key === 'p0001' && q[0].gen === 0, q);

// ---- 2. 连回来以前换了版（X A B C）
const up1 = await importPdf('XABC');
T.ok('原地更新成 X A B C', up1.ok && up1.pages === 4, up1);
looks.length = 0;
blocking = false;
const sub1 = await (async () => { const t0 = Date.now(); while (Date.now() - t0 < 60000) { const s = await T.poll('S1'); if (s) return s; await T.sleep(400); } return null; })();
T.ok('连上后交了', Boolean(sub1), await bar());
T.ok('交的是 B（新版的键 p0002），没交 A（p0001）', Boolean(sub1) && keysOf(sub1).includes('p0002') && !keysOf(sub1).includes('p0001') && sub1.text.includes(TITLE.B), sub1 && keysOf(sub1));
T.ok('按排的时候记下的键和 gen 找 B 现在在哪（p0001、gen 0）', looks.some((u) => /[?&]key=p0001&gen=0\b/.test(u)), looks);
T.ok('排着的清空了', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 15000), await ops());
let s = await state();
T.ok('平板跟着 B（第 3 页）', s.gen === 1 && s.idx === 2, s);
await T.saved(12000);

// ---- 3. 又断开，在 B 上点「AI」；连回来以前 B 没了（X A C）
blocking = true;
T.ok('（又断开了）', await T.waitFor('!window.__ink.S.online', 40000));
await T.pen(T.line(200, 460, 260));
await T.tap('#check', 900);
q = await ops();
T.ok('排着 1 页，记着 B 的新键和 gen（p0002、1）', q.length === 1 && q[0].key === 'p0002' && q[0].gen === 1, q);
const up2 = await importPdf('XAC');
T.ok('原地更新成 X A C（B 没了）', up2.ok && up2.pages === 3, up2);
sends.length = 0;
blocking = false;
const GONE_Q = '这本已更新，这页已不在新版里';
T.ok('连上后这一项停住，说明 B 在新版里没有了', await T.waitFor(`document.querySelector('#sendQMsg').textContent.endsWith(${JSON.stringify('没发出去：' + GONE_Q)})`, 40000), await bar());
await T.sleep(9000); // 停住的那一项不自动重试（sendQueued 隔 5 秒再看一次）
q = await ops();
T.ok('那一项还在，没交任何页，没有一直重试', q.length === 1 && q[0].fail === GONE_Q && !sends.length && !(await T.poll('S1')), [q, sends]);
await T.shot('offline-3-gone.png');

T.ok('页面没有报错', !T.errors.length, T.errors);
await T.finish();
