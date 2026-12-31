// 文档在电脑上换了新版、平板没收到消息（还停在旧版）时，删页、还原、插页、挪页都办在眼前那一页上：
//   1. 旧版 A B C 停在 B，电脑上换成 X A B C，点「删除这一页」：删的是 B，A 还在；平板打开新版
//   2. 点提示里的「还原」：回来的是 B，B 上的字都在
//   3. 电脑上又换一版，点「加一张竖版空白页」：插在 B 后面
//   4. 眼前那一页在新版里没了，点「删除这一页」：什么都不删，说明原因，打开新版
//   5. 拖缩略图换页序时换了版：不挪，说明原因，打开新版
//   6. 刚挪完一页，电脑上换了版、平板也打开了新版，再点提示里的「撤销」：不挪别的页，说明原因
// 只在无头 Chrome / Edge 和合成输入上验过，没在 iPad 上试过。
// 跑法：node tests/run_browser.mjs <临时目录> --files rev_page_ops.mjs；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'rev-page-ops', open: false });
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
const NB = 'book:例会.pdf', Q = encodeURIComponent(NB);
const importPdf = async (letters) => { makePdf(letters); return T.post('/bridge/import', { sid: 'S1', path: PDF }); };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
// 电脑上现在每一页是什么：写过字的写那一笔的名字（A、B、C），空白纸 _，没写过的原文件页 .
const names = {};
const onPc = async () => {
  const info = await T.apiJson(`/api/notebook?nb=${Q}`), out = [];
  for (let i = 0; i < info.pages; i++) {
    const p = await T.apiJson(`/api/page?nb=${Q}&i=${i}`), st = (p.strokes || []).find((s) => names[s.id]);
    out.push(st ? names[st.id] : info.pageInfo[i].blank ? '_' : '.');
  }
  return out.join('');
};
const state = async () => { await T.waitFor(`window.__ink.S.page`); return js(`(() => { const S = window.__ink.S;
  return { idx: S.idx, pages: S.nb.pages, gen: S.nb.gen, ink: S.page.strokes.filter((s) => !s.erasedAt).map((s) => s.id) }; })()`); };
const here = async () => { const s = await state(); return s.ink.map((id) => names[id] || '?').join(''); };
const toastText = () => js(`(() => { const t = document.querySelector('#toast'); return t.hidden || !t.firstChild ? '' : t.firstChild.textContent; })()`);
const drawer = async (open) => { if ((await T.visible('#drawer')) !== open) { if (open) await T.tap('#nbChip', 800); else await T.fingerTapAt(700, 1000, 600); } };
const tapDrawer = async (sel) => { await drawer(true); await js(`document.querySelector(${JSON.stringify(sel)}).scrollIntoView({ block: 'center' })`); await T.tap(sel, 900); };
const genIs = (g) => T.waitFor(`window.__ink.S.nb.gen === ${g} && window.__ink.S.page`, 15000);

// 平板收不到「已更新」：换版的消息被网络拦下（真的情形是平板刚醒来、断过网，事件还没到）
let drop = false;
T.onCdp('Fetch.requestPaused', async (p) => {
  const id = p.requestId;
  if (drop && p.responseStatusCode !== undefined && /\/api\/events\?/.test(p.request.url)) {
    try {
      const r = await T.cdp('Fetch.getResponseBody', { requestId: id });
      const d = JSON.parse(r.base64Encoded ? Buffer.from(r.body, 'base64').toString('utf8') : r.body);
      d.events = (d.events || []).filter((e) => e.type !== 'updated');
      await T.cdp('Fetch.fulfillRequest', { requestId: id, responseCode: p.responseStatusCode,
        responseHeaders: (p.responseHeaders || []).filter((h) => !/^content-length$/i.test(h.name)), body: Buffer.from(JSON.stringify(d), 'utf8').toString('base64') });
      return;
    } catch (e) { /* 照常放行 */ }
  }
  T.cdp('Fetch.continueRequest', { requestId: id }).catch(() => {});
});
const setDrop = async (on) => { drop = on; await T.hello(); await T.sleep(1500); };
// 电脑上换版、平板不知道；返回平板手上还是第几版
const behind = async (letters) => {
  const g = (await state()).gen;
  await importPdf(letters);
  await T.sleep(1500);
  T.ok(`电脑上换成 ${letters.split('').join(' ')}，平板还停在旧版`, (await state()).gen === g, [await state(), g]);
  return g;
};

// ---- 准备：A B C 三页各写一笔，停在 B
await importPdf('ABC');
await T.go();
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/events*', requestStage: 'Response' }] });
for (const [i, k] of [[0, 'A'], [2, 'C'], [1, 'B']]) {
  await T.openNotebook(NB, i);
  await T.pen(T.line(200, 300 + 60 * i, 260));
  names[await js(`window.__ink.S.page.strokes.at(-1).id`)] = k;
  await T.saved(12000);
}
T.ok('准备：三页各有一笔，停在 B', (await onPc()) === 'ABC' && (await here()) === 'B', [await onPc(), await here()]);
await setDrop(true);

// ---- 1. 删页
let g = await behind('XABC');
await tapDrawer('#actDelPage');
await genIs(g + 1);
await T.waitFor(`/已删除/.test(document.querySelector('#toast').textContent)`);
T.ok('删的是眼前的 B：电脑上剩 X A C', (await onPc()) === '.AC', await onPc());
T.ok('平板打开了新版（3 页）', (await state()).pages === 3 && (await state()).gen === g + 1, await state());
await T.shot('1-deleted.png');

// ---- 2. 还原
T.ok('屏幕上方有「还原」', (await T.text('#toast button')) === '还原', await toastText());
await T.tap('#toast button', 1200);
await T.waitFor(`window.__ink.S.nb.pages === 4 && window.__ink.S.page`, 15000);
T.ok('还原回来的是 B，字都在，平板停在它上面', (await onPc()) === '.ABC' && (await here()) === 'B', [await onPc(), await here()]);

// ---- 3. 插页
g = await behind('YXABC');
await tapDrawer('#actAddPortrait');
await genIs(g + 1);
await T.waitFor(`/后加了一张空白页/.test(document.querySelector('#toast').textContent)`);
await T.sleep(500);
T.ok('空白页插在 B 后面', (await onPc()) === '..AB_C', await onPc());
T.ok('平板翻到了新加的那张空白页（第 5 页）', (await state()).idx === 4 && !(await here()), await state());

// ---- 4. 眼前那一页在新版里没了
await T.openPage(2);
T.ok('准备：翻到 A', (await here()) === 'A', await here());
g = await behind('YXBC');
const pc = await onPc();
await tapDrawer('#actDelPage');
const said = await toastText();
await genIs(g + 1);
T.ok('什么都没删', (await onPc()) === pc && /B/.test(pc), [pc, await onPc()]);
T.ok('说明了原因，不说「已删除」', /无法删除/.test(said) && /已不在新版里/.test(said), said);
T.ok('平板打开了新版', (await state()).gen === g + 1, await state());
await T.shot('4-refused.png');

// ---- 5. 挪页
const bAt = pc.indexOf('B');
await T.openPage(bAt);
g = await behind('ZYXBC');
const pc5 = await onPc();
await drawer(true);
const cen = (i) => js(`(() => { const r = document.querySelector('#thumbs .th:nth-child(${i + 1})').getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom]; })()`);
await js(`document.querySelector('#thumbs .th').scrollIntoView({ block: 'center' })`);
await T.waitFor(`[...document.querySelectorAll('#thumbs img')].every((i) => i.complete && i.naturalWidth > 0)`, 20000);
const touch = (type, x, y) => T.cdp('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y, id: 4, radiusX: 8, radiusY: 8, force: 0.5 }] });
const dragThumb = async (from, to) => { // 把第 from 张拖到第 to 张前面
  const a = await cen(from), b = await cen(to), x0 = (a[0] + a[1]) / 2, y0 = (a[2] + a[3]) / 2, x1 = b[0] - 2, y1 = (b[2] + b[3]) / 2;
  await touch('touchStart', x0, y0); await T.sleep(700);
  for (let k = 1; k <= 12; k++) { await touch('touchMove', x0 + ((x1 - x0) * k) / 12, y0 + ((y1 - y0) * k) / 12); await T.sleep(16); }
  await touch('touchEnd'); await T.sleep(900);
};
await dragThumb(bAt, 0);
const said5 = await toastText();
await genIs(g + 1);
T.ok('页序一点没动', (await onPc()) === pc5, [pc5, await onPc()]);
T.ok('说明了原因', /无法移动/.test(said5) && /刚更新/.test(said5), said5);
T.ok('平板打开了新版，还停在 B 上', (await state()).gen === g + 1 && (await here()) === 'B', [await state(), await here()]);

// ---- 6. 挪完以后换版，再点「撤销」
await setDrop(false);
await drawer(true);
await js(`document.querySelector('#thumbs .th').scrollIntoView({ block: 'center' })`);
await T.waitFor(`[...document.querySelectorAll('#thumbs img')].every((i) => i.complete && i.naturalWidth > 0)`, 20000);
await dragThumb((await state()).idx, 0);
await T.waitFor(`/已移到第/.test(document.querySelector('#toast').textContent)`);
const btn = await js(`(() => { window.__undoBtn = document.querySelector('#toast button'); return window.__undoBtn && window.__undoBtn.textContent; })()`);
T.ok('准备：B 挪到了最前面，提示带「撤销」', (await onPc()).startsWith('B') && btn === '撤销', [await onPc(), btn]);
g = (await state()).gen;
await importPdf('WZYXBC');
await genIs(g + 1);
await T.sleep(500);
const pc6 = await onPc();
await js(`window.__undoBtn.click()`); // 提示条可能已被「已更新」那句换下：点的是刚才那一个「撤销」
await T.sleep(1200);
T.ok('换版以后再撤销：页序没动，说了原因', (await onPc()) === pc6 && /无法移回/.test(await toastText()), [pc6, await onPc(), await toastText()]);

T.ok('页面没有报错', !T.errors.length, T.errors);
await T.go('&lang=en');
const eng = await js(`['无法删除：这本已更新，这页已不在新版里', '无法移动：这本刚更新，页面顺序已不同', '无法移回：这本已更新'].map((s) => window.InkLang.t(s))`);
T.ok('英文界面里这几句都换成了英文', eng.every((x) => !/[㐀-鿿]/.test(x)), eng);
await T.finish();
