// 黑字也交读法（2026-11-27 用户定，见 docs/PRODUCT.md 第 2 节同日那一条）。在真页面上：
//  ① 写两组黑字、一个红笔问题、一道长黑线 → 交：消息里列「还没有读法的组：g2、g1」（先列新写的；红笔、长线不列）；
//  ② 回答只交了红笔和 g1 的读法 → 工具结果点名还缺 g2；补上以后不再点名；
//  ③ 读法落到纸上，打开「AI 读到了什么」：黑字也有灰字；
//  ④ 再写一组黑字 → 交：只列新写的那一组（有读法的不再列）；有读法、用户没核过的只留在记录里，不写进消息（〔2026-12-17-1〕）。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'unread_reads' });
const sid = 'S1', label = '#aiRoot > .reads > .read';
const zig = (x, y) => [[x, y], [x + 30, y + 10], [x, y + 20], [x + 30, y + 30]]; // 「之」字形：像一个字
async function send(name) {
  T.ok(`存好了（${name}）`, await T.saved());
  await T.tap('#check');
  const sub = await T.waitSub(sid, 120);
  T.ok(`交上去了（${name}）`, Boolean(sub && sub.id));
  return sub;
}
const unreadLine = (text) => (text.split('\n').find((s) => s.startsWith('还没有读法的组')) || null);

if (await T.evalJS('window.__ink.S.flow')) await T.evalJS('window.__ink.toggleFlow()');
await T.pen(zig(200, 200));                          // g1 黑字
await T.sleep(2500);
await T.pen(zig(200, 400));                          // g2 黑字（另一处）
await T.sleep(2500);
await T.tool('red');
await T.pen(zig(200, 600));                          // g3 红笔问题
await T.sleep(2500);
await T.tool('pen');
await T.pen(T.line(200, 800, 150));                  // g4 一道长黑线：记号
const one = await send('第一次');
T.ok('第一次交：列出还没有读法的黑字组，先列新写的；红笔、长线不列', unreadLine(one.text) === '还没有读法的组：g2、g1。这次把它们的读法也各交一条 read（照写的原样转写）。',
  unreadLine(one.text));

const rep1 = await T.post('/bridge/reply', { sid, submission: one.id, items: [
  { type: 'note', anchor: 'g3', text: '看到了' }, { type: 'read', anchor: 'g3', text: '问' }, { type: 'read', anchor: 'g1', text: '甲' }] });
T.ok('只交了一组黑字的读法：工具结果点名还缺 g2', rep1.ok === true && (rep1.notes || []).some((n) => n.startsWith('还缺 g2 的读法')), rep1.notes);
const rep2 = await T.post('/bridge/reply', { sid, submission: one.id, items: [{ type: 'read', anchor: 'g2', text: '乙' }] });
T.ok('补上以后不再点名', rep2.ok === true && !(rep2.notes || []).some((n) => n.startsWith('还缺')), rep2.notes);

T.ok('三条读法落到纸上', await T.waitFor('window.__ink.S.page.reads.length === 3', 10000),
  await T.evalJS('window.__ink.S.page.reads.map((r) => r.text)'));
await T.evalJS('window.__ink.setReads(true)');
await T.sleep(1150);
const shown = await T.evalJS(`[...document.querySelectorAll(${JSON.stringify(label)})].map((e) => e.textContent.trim())`);
T.ok('打开「AI 读到了什么」：黑字也有灰字', ['甲', '乙', '问'].every((t) => shown.some((s) => s.startsWith(t))), shown);
await T.evalJS('window.__ink.setReads(false)');

await T.sleep(1000);
await T.pen(zig(500, 1000));                         // g5 新写的黑字
const two = await send('第二次');
T.ok('第二次交：只列新写的那一组', unreadLine(two.text) === '还没有读法的组：g5。这次把它们的读法也各交一条 read（照写的原样转写）。', unreadLine(two.text));
const rows = (T.metaOf(two).paragraphs || []).filter((r) => r.group === 'g1' || r.group === 'g2').map((r) => [r.group, r.pid || null, r.status, r.text].join('|')).sort();
T.ok('有读法、没核过的黑字：记录里有，消息里没有段落表', rows.join(' ') === 'g1||AI 读·未核|甲 g2||AI 读·未核|乙'
  && !two.text.includes('已读段落表') && !two.text.includes('AI 读·未核'),
  [rows, two.text.split('\n').filter((s) => s.includes('段落表') || s.includes('AI 读·未核'))]);
await T.finish();
