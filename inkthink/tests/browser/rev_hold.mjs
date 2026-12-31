// C19 独立审查第 1 条（2026-12-20，审查的复现 review\rev_review_hold.mjs 收进来）：取来了、还没落下的批注（B 的），
// 换版重开时问电脑「B 现在在第几页」那一下连不上：不按原来的页码记（新版里那个页码是 A），连上以后再问、落到 B 上。
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'rev-hold', open: false });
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
const page = (i) => T.apiJson('/api/page?nb=' + encodeURIComponent(NB) + '&i=' + i);
const has = (p, text) => (p.ai || []).some((a) => a.text === text);
const onScreen = (text) => js(`window.__ink.S.page.ai.some((a) => a.text === ${JSON.stringify(text)})`);
const state = async () => { await T.waitFor(`window.__ink.S.page`); return js(`(() => { const S = window.__ink.S; return { idx: S.idx, pages: S.nb.pages, gen: S.nb.gen }; })()`); };

let hold = false, failKey = false, failed = 0;
const held = [];
T.onCdp('Fetch.requestPaused', (p) => {
  if (hold && /\/api\/pending\?/.test(p.request.url)) { held.push(p); return; }
  if (failKey && /\/api\/notebook\?.*[?&]key=/.test(p.request.url)) { failed++; T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'ConnectionFailed' }).catch(() => {}); return; }
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});

T.ok('准备：导入成一本 3 页的书', (await importPdf('ABC')).pages === 3);
await T.go();
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/pending*', requestStage: 'Request' }, { urlPattern: '*/api/notebook*', requestStage: 'Request' }] });
await T.openNotebook(NB, 1);
if (await js('window.__ink.S.flow')) { await js('window.__ink.toggleFlow()'); await T.sleep(600); }
await T.tool('red'); await T.pen(T.line(200, 300, 260)); await T.tool('pen');
T.ok('准备：B 上的红笔存好了', await T.saved(12000));
await js('window.__ink.send()');
const sub = await T.waitSub('S1', 60);
const red = sub && T.metaOf(sub).groups.filter((g) => g.red).at(-1);
T.ok('交给 AI 的是 B（p0001）', Boolean(sub) && T.metaOf(sub).page_key === 'p0001' && sub.text.includes(TITLE.B));

// 取 B 的批注时翻到 C：取回来的记在「本子#1」，还没落下
hold = true;
const M = 'B 页的批注';
await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items: [{ type: 'note', anchor: red.id, text: M }] });
const t0 = Date.now(); while (!held.length && Date.now() - t0 < 8000) await T.sleep(100);
T.ok('（取 B 批注的请求挂住了）', held.length > 0, held.length);
await T.openPage(2);
hold = false;
for (const p of held.splice(0)) await T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
await T.sleep(1500);
T.ok('（取回来了，眼前是 C，还没落下）', (await state()).idx === 2 && !(await onScreen(M)), await state());

// 换版 X A B C；重开时「这一页现在在第几页」那几下连不上
failKey = true;
await importPdf('XABC');
const ok = await T.waitFor(`window.__ink.S.nb.gen === 1 && window.__ink.S.page`, 15000);
await T.sleep(2000);
failKey = false;
T.ok('（收到「已更新」，重开了；问位置那几下连不上）', ok && failed > 0, [await state(), failed]);
await T.openPage(1); // 新版第 2 页是 A
await T.sleep(1500);
const onA = await onScreen(M);
await T.openPage(2); // 新版第 3 页是 B
// 连不上时过一会儿（5 秒）再问：等它落下
let onB = false;
for (const t1 = Date.now(); !onB && Date.now() - t1 < 12000;) { await T.sleep(500); onB = await onScreen(M); }
await T.saved(12000);
const [pa, pb] = [await page(1), await page(2)];
T.ok('B 的批注没有落在 A（新版第 2 页）上', !onA && !has(pa, M), { onA, onB, serverA: has(pa, M), serverB: has(pb, M) });
T.ok('B 的批注落在 B（新版第 3 页）上', onB || has(pb, M), { onA, onB, serverA: has(pa, M), serverB: has(pb, M) });
await T.finish();
