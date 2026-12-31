// 换版前后取、落 AI 的批注（2026-12-20 C19，复现文档「对话已收页、在批注返回前换版」那一行）：
//   1. B 上写红笔交给 AI；AI 还没回，文档换成 X A B C；平板收到「已更新」跟着 B（第 3 页）；AI 的批注落在 B 上，A 上没有
//   2. AI 回了、平板正在取待落下的批注（请求挂着）时又换了版（Y X A B C）：取回来的批注落在 B（第 4 页），不落到新版同一页码（第 3 页，A）上
//   3. 连续阅读（上下页接在一起）时也一样：取回来的批注不落到屏幕上相邻的 A 上
//   4. 取来了、还没落下时（取的时候翻走了）换版：翻到原来页码上的 A 不落，翻到 B 才落
//   5. 不换版、平常换本子：空白本子上正在取批注时换到别的本子，取回来的不丢，翻回来落下
// 只在无头 Chrome / Edge 和合成输入上验过，没在 iPad 上试过。
// 跑法：node tests/run_browser.mjs <临时目录> --files rev_land.mjs；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'rev-land', open: false });
const js = T.evalJS;
const SRC = join(T.ROOT, 'src'), PDF = join(SRC, '例会.pdf');
mkdirSync(SRC, { recursive: true });
const TITLE = { A: 'Intro: weekend trip planner', B: 'Method: simple travel budget', C: 'Result: total cost 300 yuan',
  X: 'Agenda for today and tomorrow', Y: 'Questions from the last meeting', Z: 'Appendix with the extra tables', W: 'Warm up before we start' };
const makePdf = (letters) => execFileSync(PY, ['-c', `import pymupdf as fitz,sys,json
doc=fitz.open()
for t in json.loads(sys.argv[2]):
    p=doc.new_page(width=1000,height=562.5); p.insert_text((60,120),t,fontsize=40)
doc.save(sys.argv[1])`, PDF, JSON.stringify(letters.split('').map((k) => TITLE[k]))]);
const NB = 'book:例会.pdf';
const importPdf = async (letters) => { makePdf(letters); return T.post('/bridge/import', { sid: 'S1', path: PDF }); };
const page = (i) => T.apiJson('/api/page?nb=' + encodeURIComponent(NB) + '&i=' + i);
const has = (p, text) => (p.ai || []).some((a) => a.text === text);
const onScreenPage = (text) => js(`window.__ink.S.page.ai.some((a) => a.text === ${JSON.stringify(text)})`);
const state = async () => { await T.waitFor(`window.__ink.S.page`); return js(`(() => { const S = window.__ink.S;
  return { idx: S.idx, pages: S.nb.pages, gen: S.nb.gen, flow: S.flow, ink: S.page ? S.page.strokes.filter((s) => !s.erasedAt).map((s) => s.id) : [] }; })()`); };
const flowNotes = () => js(`window.__ink.flowStrip().map((n) => [n.i, (n.ent.page.ai || []).map((a) => a.text)])`);

// 挂住取待落下批注的请求（hold 时）
let hold = false;
const held = [];
T.onCdp('Fetch.requestPaused', (p) => {
  if (hold && /\/api\/pending\?/.test(p.request.url)) { held.push(p); return; }
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
// 先放最早挂住的那一次（换版以前发出的，带旧键旧 gen），等它回来再放别的：验的是它取回来的批注落在哪
const release = async () => { let first = true; for (const p of held.splice(0)) { await T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {}); if (first) await T.sleep(1500); first = false; } };
const redOnB = async (y) => { await T.tool('red'); await T.pen(T.line(200, y, 260)); await T.tool('pen'); return js(`window.__ink.S.page.strokes.at(-1).id`); };
const receipt = async () => {
  await js('window.__ink.send()');
  const sub = await T.waitSub('S1', 60);
  const meta = sub && T.metaOf(sub), red = meta && meta.groups.filter((g) => g.red).at(-1);
  return { sub, red, key: meta && meta.page_key, b: Boolean(sub) && sub.text.includes(TITLE.B) };
};
const answer = (r, text) => (!r.sub || !r.red ? Promise.resolve({ ok: false, why: '没交成' }) : T.post('/bridge/reply', { sid: 'S1', submission: r.sub.id, items: [{ type: 'note', anchor: r.red.id, text }] }));

// ---- 准备
T.ok('准备：导入成一本 3 页的书', (await importPdf('ABC')).pages === 3);
await T.go();
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/pending*', requestStage: 'Request' }] });
await T.openNotebook(NB, 1);
if (await js('window.__ink.S.flow')) { await js('window.__ink.toggleFlow()'); await T.sleep(600); } // 1、2 用单页
const b1 = await redOnB(300);
T.ok('准备：B 上的红笔存好了', await T.saved(12000));

// ---- 1. 交给 AI；AI 回之前换版
const r1 = await receipt();
T.ok('交给 AI 的是 B', r1.b && r1.key === 'p0001', r1.key);
await importPdf('XABC');
let ok = await T.waitFor(`window.__ink.S.nb.gen === 1 && window.__ink.S.page`, 15000);
await T.sleep(800);
let s = await state();
T.ok('收到「已更新」：停在 B（第 3 页）', ok && s.idx === 2 && s.ink.includes(b1), s);
const M1 = 'B 页预算 300 元';
const rep1 = await answer(r1, M1);
T.ok('AI 写回了', rep1.ok, rep1);
ok = await T.waitFor(`window.__ink.S.page.ai.some((a) => a.text === ${JSON.stringify(M1)})`, 12000);
T.ok('批注落在眼前的 B 上', ok && (await state()).idx === 2, await state());
T.ok('（存好了）', await T.saved(12000));
let [pa, pb] = [await page(1), await page(2)];
T.ok('电脑上：批注在 B（第 3 页），A（第 2 页）上没有', has(pb, M1) && !has(pa, M1), [has(pa, M1), has(pb, M1)]);
await T.shot('land-1-reply.png');

// ---- 2. 正在取批注（请求挂着）时又换了版
const r2 = await receipt();
T.ok('又交了一次 B', r2.b, r2.key);
hold = true;
const M2 = '第二条：住宿另算';
await answer(r2, M2);
ok = await (async () => { const t0 = Date.now(); while (Date.now() - t0 < 8000) { if (held.length) return true; await T.sleep(100); } return false; })();
T.ok('（平板去取批注的请求挂住了）', ok, held.length);
await importPdf('YXABC');
ok = await T.waitFor(`window.__ink.S.nb.gen === 2 && window.__ink.S.page`, 15000);
await T.sleep(800);
s = await state();
T.ok('收到「已更新」：停在 B（第 4 页）', ok && s.idx === 3 && s.ink.includes(b1), s);
hold = false;
await release();
await T.sleep(2500);
T.ok('取回来的批注落在 B 上（眼前这一页）', await onScreenPage(M2), await js(`window.__ink.S.page.ai.map((a) => a.text)`));
T.ok('（存好了）', await T.saved(12000));
[pa, pb] = [await page(2), await page(3)];
T.ok('电脑上：第二条在 B（第 4 页），A（第 3 页）上没有', has(pb, M2) && !has(pa, M2), [has(pa, M2), has(pb, M2)]);
await T.openNotebook(NB, 2);
T.ok('翻到 A（第 3 页）：上面没有这两条', !(await onScreenPage(M1)) && !(await onScreenPage(M2)), await js(`window.__ink.S.page.ai.map((a) => a.text)`));

// ---- 3. 连续阅读：A、B 接在一起，正在取批注时换版
await T.openNotebook(NB, 3);
await js('window.__ink.toggleFlow()');
await T.sleep(1500);
T.ok('（连续阅读开着）', (await state()).flow === true);
const r3 = await receipt();
hold = true;
const M3 = '第三条：交通费';
await answer(r3, M3);
ok = await (async () => { const t0 = Date.now(); while (Date.now() - t0 < 8000) { if (held.length) return true; await T.sleep(100); } return false; })();
T.ok('（平板去取批注的请求挂住了）', ok, held.length);
await importPdf('ZYXABC');
ok = await T.waitFor(`window.__ink.S.nb.gen === 3 && window.__ink.S.page`, 15000);
await T.sleep(1200);
s = await state();
T.ok('收到「已更新」：停在 B（第 5 页）', ok && s.idx === 4, s);
hold = false;
await release();
await T.sleep(3000);
const fl = await flowNotes();
T.ok('取回来的第三条落在 B 上，没落到屏幕上相邻的 A（第 4 页）上', (await onScreenPage(M3)) && !fl.some(([i, ts]) => i !== 4 && ts.includes(M3)), [await state(), fl]);
T.ok('（存好了）', await T.saved(12000));
[pa, pb] = [await page(3), await page(4)];
T.ok('电脑上：第三条在 B（第 5 页），A（第 4 页）上没有', has(pb, M3) && !has(pa, M3), [has(pa, M3), has(pb, M3)]);

// ---- 4. 取来了、还没落下（取的时候翻走了，单页时等翻回那一页才落）时换版：重开以后按那一页的键换到新版的页码，不落到原来页码上的 A
await js('window.__ink.toggleFlow()'); // 回到单页
await T.sleep(1500);
T.ok('（单页，在 B 第 5 页）', (await state()).flow === false && (await state()).idx === 4, await state());
const r4 = await receipt();
hold = true;
const M4 = '第四条：餐费';
await answer(r4, M4);
ok = await (async () => { const t0 = Date.now(); while (Date.now() - t0 < 8000) { if (held.length) return true; await T.sleep(100); } return false; })();
T.ok('（平板去取批注的请求挂住了）', ok, held.length);
await T.openPage(5); // 取的时候翻到了 C
hold = false;
await release();
await T.sleep(1500);
T.ok('（取回来了，眼前是 C，还没落下）', (await state()).idx === 5 && !(await onScreenPage(M4)), await state());
await importPdf('WZYXABC');
ok = await T.waitFor(`window.__ink.S.nb.gen === 4 && window.__ink.S.page`, 15000);
await T.sleep(1200);
T.ok('收到「已更新」：停在 C（第 7 页）', ok && (await state()).idx === 6, await state());
await T.openPage(4); // 原来 B 的页码，现在是 A
T.ok('翻到第 5 页（现在是 A）：第四条没落在 A 上', !(await onScreenPage(M4)), await js(`window.__ink.S.page.ai.map((a) => a.text)`));
await T.openPage(5); // B 现在在第 6 页
await T.sleep(1000);
T.ok('翻到 B（第 6 页）：第四条落在 B 上', await onScreenPage(M4), await js(`window.__ink.S.page.ai.map((a) => a.text)`));
T.ok('（存好了）', await T.saved(12000));
[pa, pb] = [await page(4), await page(5)];
T.ok('电脑上：第四条在 B（第 6 页），A（第 5 页）上没有', has(pb, M4) && !has(pa, M4), [has(pa, M4), has(pb, M4)]);

// ---- 5. 平常换本子（不换版）：空白本子上正在取批注时翻到别的本子，取回来的不丢，翻回来落下
await T.openNotebook('scratch', 0);
const r5ink = await redOnB(300);
T.ok('（草稿本上写了红笔，存好了）', Boolean(r5ink) && (await T.saved(12000)));
const r5 = await receipt();
T.ok('（交了草稿本这一页）', Boolean(r5.sub && r5.red), r5.key);
hold = true;
const M5 = '第五条：草稿本上的';
await answer(r5, M5);
ok = await (async () => { const t0 = Date.now(); while (Date.now() - t0 < 8000) { if (held.length) return true; await T.sleep(100); } return false; })();
T.ok('（平板去取批注的请求挂住了）', ok, held.length);
await T.openNotebook(NB, 0); // 取的时候换到了书
hold = false;
await release();
await T.sleep(1500);
await T.openNotebook('scratch', 0);
await T.sleep(1000);
T.ok('翻回草稿本：第五条落下了（换本子时取回来的没丢）', await onScreenPage(M5), await js(`window.__ink.S.page.ai.map((a) => a.text)`));

T.ok('页面没有报错', !T.errors.length, T.errors);
await T.finish();
