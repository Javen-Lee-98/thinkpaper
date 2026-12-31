// 撤回一次修改以后，那次修改去掉的页连同上面的字回到原来那一页（2026-12-30；《产品定义》第 4 节「撤回」），平板上看得见：
//   1. A B C 三页各写一笔、都交给过对话；AI 改文件去掉 B，平板停在 C 上点「撤回这次修改」：
//      提示说第 2 页和上面的手写都回来了，还停在 C；连续阅读里往上翻、直接翻到第 2 页都看得到 B 上的字，不用刷新
//   2. 第 2 页的提示条写「这一页是撤回后回来的」，不说新加的
//   3. 马上在 A 上写一笔点「AI」：只交这一页，B 上交过的旧字不再当成新写的
//   4. 原文件调换两页（B A C），平板停在第 1 页（新位置的 B，没有字）时撤回：停下的那一页是 A，字马上画出来
//   5. 英文界面：撤回后的提示、提示条都是英文
// 只在无头 Chrome / Edge 和合成输入上验过，没在 iPad 上试过。
// 跑法：node tests/run_browser.mjs <临时目录> --files undo_ink.mjs；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'undo-ink' });
const js = T.evalJS, sid = 'S1';
const SRC = join(T.ROOT, 'src'), PDF = join(SRC, '例会.pdf'), NB = 'book:例会.pdf';
mkdirSync(SRC, { recursive: true });
const TITLE = { A: 'Intro: weekend trip planner', B: 'Method: simple travel budget', C: 'Result: total cost 300 yuan' };
const makePdf = (letters) => execFileSync(PY, ['-c', `import pymupdf as fitz,sys,json
doc=fitz.open()
for t in json.loads(sys.argv[2]):
    p=doc.new_page(width=1000,height=562.5); p.insert_text((60,120),t,fontsize=40)
doc.save(sys.argv[1])`, PDF, JSON.stringify(letters.split('').map((k) => TITLE[k]))]);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const state = () => js(`(() => { const S = window.__ink.S; return { idx: S.idx, pages: S.nb.pages, ink: S.page ? S.page.strokes.filter((s) => !s.erasedAt).map((s) => s.id) : null }; })()`);
const settled = (idx) => T.waitFor(`window.__ink.S.idx === ${idx} && window.__ink.S.page && window.__ink.S.bgImg && !document.querySelector('#stage').hidden`, 10000);
const write = async (y) => { await T.pen(T.line(200, y, 260)); const id = await js(`window.__ink.S.page.strokes.at(-1).id`); await T.saved(); return id; };
const toastText = () => js(`document.querySelector('#toast').hidden ? '' : document.querySelector('#toast').textContent`);
const waitToast = async (re, ms = 30000) => { const t0 = Date.now(); for (;;) { const t = await toastText(); if (re.test(t) || Date.now() - t0 > ms) return t; await T.sleep(150); } };
const edit = async (letters) => { await T.post('/bridge/edit', { sid, path: PDF, mode: 'overwrite' }); makePdf(letters); return T.post('/bridge/import', { sid, path: PDF }); };
const goPage = async (i) => { await T.openNotebook(NB, i); await settled(i); };
const undo = async () => { if (!(await T.visible('#drawer'))) await T.tap('#nbChip'); await T.waitFor(`document.querySelector('#actUndoEdit')`, 8000); await T.tap('#actUndoEdit', 800); await T.tap('#qcYes'); };
// 纸上这一笔的地方真的画出了黑色（不只是数据里有）
const drawn = () => js(`(() => { let n = 0; for (const c of document.querySelectorAll('#stage canvas')) { if (!c.width || !c.height) continue;
  const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; for (let i = 3; i < d.length; i += 4) if (d[i] > 120) n++; } return n; })()`);

makePdf('ABC');
await T.post('/bridge/import', { sid, path: PDF });
const ink = {};
for (const [i, k] of ['A', 'B', 'C'].entries()) { await goPage(i); ink[k] = await write(260 + 60 * i); }
await T.tap('#check');
const first = await T.waitSub(sid);
T.ok('（准备）三页写的字都交给过对话', Boolean(first), first && first.text.slice(0, 200));

// 1、2
await edit('AC');
T.ok('（准备）AI 去掉了第 2 页：平板跟着 C 到第 2 页', await T.waitFor(`window.__ink.S.nb.pages === 2 && window.__ink.S.idx === 1`, 20000), await state());
await T.sleep(800);

await undo();
let t = await waitToast(/已撤回|无法撤回/);
T.ok('撤回了：提示说第 2 页和上面的手写都回来了，不说新增', /已撤回：《例会\.pdf》回到了修改之前（已无更早备份）。第 2 页和上面的手写都回来了$/.test(t) && !/新增/.test(t), t);
await settled(2);
let s = await state();
T.ok('还停在 C 上（现在第 3 页），C 上的字在', s.pages === 3 && s.idx === 2 && same(s.ink, [ink.C]), s);
await T.shot('undo-ink-stay.png');
await goPage(1);
s = await state();
T.ok('翻到第 2 页：B 上的字马上看得到', same(s.ink, [ink.B]) && (await drawn()) > 50, [s, await drawn()]);
T.ok('第 2 页的提示条写「这一页是撤回后回来的」', await T.waitFor(`!document.querySelector('#verchip').hidden && document.querySelector('#verText').textContent === '这一页是撤回后回来的'`, 5000), await T.text('#verchip'));
await T.shot('undo-ink-back.png');

// 3
await goPage(0);
await write(420);
const told = await T.waitSub(sid);
T.ok('（对照）对话先收到撤回那条', Boolean(told) && told.text.startsWith('【草稿纸·撤回】'), told && told.text.slice(0, 80));
await T.tap('#check');
const next = await T.waitSub(sid), meta = next && T.metaOf(next);
T.ok('在第 1 页写了一笔点「AI」：只交第 1 页，回来的第 2 页上交过的旧字不再交', Boolean(meta) && meta.kind !== 'scan' && meta.page === 0, meta && [meta.kind, meta.page, Object.keys(meta.pages || {})]);

// 4
await edit('BAC');
await T.waitFor(`window.__ink.S.nb.gen === 3`, 20000);
await goPage(0);
s = await state();
T.ok('（准备）调换了两页：第 1 页是新位置的 B，没有字', same(s.ink, []), s);
await undo();
t = await waitToast(/已撤回|无法撤回/);
T.ok('撤回：第 2 页和上面的手写都回来了', /第 2 页和上面的手写都回来了/.test(t), t);
await settled(0);
s = await state();
T.ok('停下的第 1 页是 A，字马上画出来了', s.ink.includes(ink.A) && s.ink.length === 2 && (await drawn()) > 50, [s, await drawn()]);

// 5
await T.go('&lang=en');
await T.openNotebook(NB, 0);
await edit('AC');
await T.waitFor(`window.__ink.S.nb.pages === 2`, 20000);
await undo();
t = await waitToast(/Reverted|Couldn/);
T.ok('英文：撤回后的提示', /^Reverted: “例会\.pdf” is back to how it was before the edit \(no older backups\)\. Page 2 and the handwriting on it are back$/.test(t), t);
await goPage(1);
T.ok('英文：提示条', await T.waitFor(`document.querySelector('#verText').textContent === 'This page came back when the edit was reverted'`, 5000), await T.text('#verchip'));
const en = await js(`['第 2、3 页回来了', '第 2 页以前另存的手写没有放回，还留在电脑上；旧版第 1、2 页另存的手写没有放回，还留在电脑上；撤掉的那一版里第 2 页上的手写另存在电脑上',
  '已撤回另存：这本换回了《a.pdf》，《a (2).pdf》留在电脑上。第 2 页和上面的手写都回来了。刚才那页已不在新版里，已切到第 1 页', '这本刚在别处更新过，请再试一次'].map((x) => window.InkLang.t(x))`);
T.ok('英文：别的几句', en.every((x) => !/[\u3400-\u9fff]/.test(x)) && /^Pages 2, 3 are back$/.test(en[0]), en);

await T.finish();
