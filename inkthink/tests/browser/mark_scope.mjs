// 红色记号指着哪（2026-11-29 用户定，见 docs/PRODUCT.md 第 2 节同日那一条）。在真页面上：
//  ① 写三行左边对齐的黑字，在最后一行下面划一道红色波浪线 → 交：书写过程里那道线写明画在哪一行下面、
//     那一行和上下几行左边对齐挨着；末尾带一句「只是红色记号、没有字：它指多大范围按内容定……说出你取的范围」；
//  ② 回答没交那道线的读法：工具结果不点名它（划线免交；长线不送去认字，以前会被点名）；黑字没交的照旧点名；
//  ③ 再写一行红字（有字）→ 交：那一行不算记号，不进那一句。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'mark_scope' });
const sid = 'S1';
const zig = (x, y) => [[x, y], [x + 30, y + 10], [x, y + 20], [x + 30, y + 30]]; // 「之」字形：像一个字
const wavy = (x0, x1, y) => { const p = []; for (let x = x0, k = 0; x <= x1; x += 15, k++) p.push([x, y + (k % 2 ? 4 : -4)]); return p; };
async function row(y) { for (const x of [200, 240, 280]) await T.pen(zig(x, y)); }
async function send(name) {
  T.ok(`存好了（${name}）`, await T.saved());
  await T.tap('#check');
  const sub = await T.waitSub(sid, 120);
  T.ok(`交上去了（${name}）`, Boolean(sub && sub.id));
  return sub;
}
const lineOf = (text, gid) => text.split('\n').find((s) => s.trim().startsWith(gid + '｜')) || '';
const hintOf = (text) => text.split('\n').find((s) => s.includes('只是红色记号、没有字')) || '';

if (await T.evalJS('window.__ink.S.flow')) await T.evalJS('window.__ink.toggleFlow()');
await row(200);                                      // g1
await T.sleep(2500);
await row(250);                                      // g2
await T.sleep(2500);
await row(300);                                      // g3
await T.sleep(2500);
await T.tool('red');
await T.pen(wavy(200, 320, 345));                    // g4 红色波浪线，划在第三行下面
const one = await send('第一次');
const g4 = lineOf(one.text, 'g4');
T.ok('那道线还是红笔问题', g4.includes('｜红笔（问题）'), g4);
T.ok('写明它画在哪一行下面', g4.includes('｜画在 g3 下方'), g4);
T.ok('写明那一行和上下几行左边对齐、挨着', g4.includes('这一行和上下共 3 行左边对齐、挨着，它是第 3 行：g1 / g2 / g3'), g4);
const hint = hintOf(one.text);
T.ok('末尾带一句：它指多大范围按内容定，说出取的范围', hint.startsWith('g4 只是红色记号、没有字：它指多大范围按内容定') && hint.includes('说出你取的范围'), hint);
T.ok('那一句里解释了「/」', hint.includes('「/」是换一行'), hint);

const rep1 = await T.post('/bridge/reply', { sid, submission: one.id, items: [{ type: 'note', anchor: 'g4', text: '我当成指这三行' }] });
const missing = (rep1.notes || []).find((n) => n.startsWith('还缺')) || '';
T.ok('没交波浪线的读法：不点名它；黑字没交的照旧点名', rep1.ok === true && missing.includes('g3') && !missing.includes('g4'), rep1.notes);
const rep2 = await T.post('/bridge/reply', { sid, submission: one.id, items: ['g1', 'g2', 'g3'].map((g) => ({ type: 'read', anchor: g, text: '字' })) });
T.ok('黑字的读法补上以后不再点名', rep2.ok === true && !(rep2.notes || []).some((n) => n.startsWith('还缺')), rep2.notes);
T.ok('批注落到纸上', await T.waitFor("window.__ink.S.page.ai.some((a) => a.type === 'note')", 10000));

await T.sleep(1000);
await T.pen(zig(500, 600));                          // g5 红字（有字）
const two = await send('第二次');
T.ok('有字的红笔不算记号', lineOf(two.text, 'g5').includes('｜红笔（问题）') && !hintOf(two.text).includes('g5'), [lineOf(two.text, 'g5'), hintOf(two.text)]);
T.ok('答过的那道线不再进那一句', !hintOf(two.text).includes('g4'), hintOf(two.text));
await T.finish();
