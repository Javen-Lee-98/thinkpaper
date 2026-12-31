// 离线时先排 A 整页、再排 B 只发圈中的，连回来以前文档在最前面加了一页（页的编号整个往后挪一个，A 的新编号正好是 B 的旧编号）：
// 连上后只交 A；B 不被当成整页带走，那一项也不被当成交过了拿掉，停着等人回原页核对。
// 只在 Chromium（Edge）上跑过，iPad 上的 Safari 没试。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --files rev_offline_sel.mjs；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'rev-offline-sel', https: true });
const js = T.evalJS;
const SRC = join(T.ROOT, 'src'), PDF = join(SRC, '例会.pdf');
mkdirSync(SRC, { recursive: true });
const TITLE = { A: 'Intro: weekend trip planner', B: 'Method: simple travel budget', C: 'Result: total cost 300 yuan', X: 'Agenda for today and tomorrow' };
const importPdf = async (letters) => {
  execFileSync(PY, ['-c', `import pymupdf as fitz,sys,json
doc=fitz.open()
for t in json.loads(sys.argv[2]):
    p=doc.new_page(width=1000,height=562.5); p.insert_text((60,120),t,fontsize=40)
doc.save(sys.argv[1])`, PDF, JSON.stringify(letters.split('').map((k) => TITLE[k]))]);
  return T.post('/bridge/import', { sid: 'S1', path: PDF });
};
const NB = 'book:例会.pdf';
const ops = () => js(`window.__ink.SENDQ.list.map((o) => ({ key: o.key, gen: o.gen, entry: o.entry, fail: o.fail || '', park: o.park || '' }))`);
const keysOf = (s) => { const m = T.metaOf(s); return m.kind === 'scan' ? Object.values(m.pages || {}).map((p) => p.key) : [m.page_key]; };
const subs = async () => { const out = []; for (;;) { const s = await T.poll('S1'); if (!s) return out; out.push(s); } };

let blocking = false, failB = 0;
T.onCdp('Fetch.requestPaused', (p) => {
  if (blocking) T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'ConnectionFailed' }).catch(() => {});
  else if (failB && /\/api\/notebook\?.*key=p0001&gen=0/.test(p.request.url)) { failB--; T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'ConnectionFailed' }).catch(() => {}); }
  else T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
T.ok('准备：导入成一本 3 页的书', (await importPdf('ABC')).pages === 3);
await T.waitFor('navigator.serviceWorker.controller', 15000);
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/*', requestStage: 'Request' }] });
await T.openNotebook(NB, 1);
if (await js('window.__ink.S.flow')) { await js('window.__ink.toggleFlow()'); await T.sleep(600); }
await T.openPage(0);
await T.waitFor(`!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size`, 30000);

blocking = true;
T.ok('（断开了）', await T.waitFor('!window.__ink.S.online', 40000));
await T.pen(T.line(200, 300, 260));
await T.tap('#check', 900);
await T.openPage(1);
await T.pen(T.line(200, 250, 260));
await T.pen(T.line(200, 450, 260));
await T.tool('lasso');
await T.pen([[180, 220], [490, 220], [490, 280], [180, 280], [180, 220]]);
T.ok('（B 上套索只圈中第一笔）', (await js('(window.__ink.S.sel?.ids || []).length')) === 1);
await T.tap('#check', 900);
await T.tool('pen');
let q = await ops();
T.ok('排着 A 整页、B 只发圈中的', q.length === 2 && q[0].key === 'p0000' && q[0].entry === 'page' && q[1].key === 'p0001' && q[1].entry === 'sel', q);
await T.openNotebook('scratch', 0); // 人在别的本子上：圈中的没法照套索发
const up = await importPdf('XABC');
T.ok('原地更新成 X A B C', up.ok && up.pages === 4, up);
failB = 1; // 问「B 现在是哪一页」头一下断了：这次先不交，不能把 B 漏进整页里
blocking = false;
T.ok('连上后 A 交出去了，只剩 B 那一项停着', await T.waitFor(`window.__ink.SENDQ.list.length === 1 && window.__ink.SENDQ.list[0].park`, 60000), await ops());
await T.sleep(7000); // 留够自动再试的时间
const got = await subs();
T.ok('只交了 A（新编号 p0001），没有把 B 整页带走', JSON.stringify(got.map(keysOf)) === '[["p0001"]]', got.map(keysOf));
q = await ops();
T.ok('B 那一项还在，还是只发圈中的，换成了新编号 p0002', q.length === 1 && q[0].entry === 'sel' && q[0].key === 'p0002' && q[0].park, q);
T.ok('（问 B 的那一下确实断过一次）', failB === 0, failB);
T.ok('页面没有报错', !T.errors.length, T.errors);
await T.finish();
