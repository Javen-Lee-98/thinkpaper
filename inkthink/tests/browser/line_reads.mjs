// 按行交的读法算数（M7，2026-12-02，见 docs/PRODUCT.md 第 2 节「已读段落表」「黑字也交读法」）。在真页面上：
//  ① 一组写两行 → 交：消息里写「分 2 行」，「还没有读法的组」里有 g1；
//  ② 回答只交了 g1:1 → 工具结果点名还缺 g1:2；补上 g1:2 以后不再点名；
//  ③ 平板存下的两条读法：笔只有那一行，版本是整组的；
//  ④ 再交：g1 不在「还没有读法的组」里；记录里是一行，两行的读法从上往下接，没核过所以不写进消息（〔2026-12-17-1〕）；
//  ⑤ 在第一行的灰字上点「读对了」→ 再交：整组照旧算没核过，没有 P 号（P 号只是那一行的），消息里也没有。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'line_reads' });
const sid = 'S1', label = '#aiRoot > .reads > .read';
const zig = (x, y) => [[x, y], [x + 30, y + 10], [x, y + 20], [x + 30, y + 30]]; // 「之」字形的一笔：像一个字
async function send(name) {
  T.ok(`存好了（${name}）`, await T.saved());
  await T.tap('#check');
  const sub = await T.waitSub(sid, 120);
  T.ok(`交上去了（${name}）`, Boolean(sub && sub.id));
  return sub;
}
// 记录里 g1 是没核过的一行、两行的读法从上往下接；消息里没有这条旧读法，也没有段落表
const unchecked = (sub) => {
  const rows = (T.metaOf(sub).paragraphs || []).filter((r) => r.group === 'g1');
  return rows.length === 1 && !rows[0].pid && rows[0].status === 'AI 读·未核' && rows[0].text === '甲乙丙\n丁'
    && !sub.text.includes('甲乙丙') && !sub.text.includes('已读段落表') && !/\[g1[:｜]/.test(sub.text);
};
const unreadLine = (text) => (text.split('\n').find((s) => s.startsWith('还没有读法的组')) || '');

if (await T.evalJS('window.__ink.S.flow')) await T.evalJS('window.__ink.toggleFlow()');
for (const x of [200, 250, 300]) await T.pen(zig(x, 200));   // 第一行三个字
await T.pen(zig(200, 250));                                    // 紧接着下一行一个字：和上一行同一组
const one = await send('第一次');
T.ok('第一次交：一组分 2 行，列在还没有读法的组里', one.text.includes('｜分 2 行（g1:1、g1:2）') && /g1[、。]/.test(unreadLine(one.text)),
  [one.text.split('\n').filter((s) => s.includes('分 2 行')), unreadLine(one.text)]);

const rep1 = await T.post('/bridge/reply', { sid, submission: one.id, items: [{ type: 'read', anchor: 'g1:1', text: '甲乙丙' }] });
T.ok('只交了第一行：工具结果点名还缺 g1:2', rep1.ok === true && (rep1.notes || []).some((n) => n.startsWith('还缺 g1:2 的读法')), rep1.notes);
const rep2 = await T.post('/bridge/reply', { sid, submission: one.id, items: [{ type: 'read', anchor: 'g1:2', text: '丁' }] });
T.ok('补上第二行以后不再点名', rep2.ok === true && !(rep2.notes || []).some((n) => n.startsWith('还缺')), rep2.notes);

T.ok('两条读法落到纸上', await T.waitFor('window.__ink.S.page.reads.length === 2', 10000),
  await T.evalJS('window.__ink.S.page.reads.map((r) => r.text)'));
const shape = await T.evalJS(`(() => { const p = window.__ink.S.page;
  return p.reads.map((r) => ({ anchor: r.anchor, ids: r.ids.length, version: (r.version || []).length })); })()`);
T.ok('存下的样子：笔只有那一行，版本是整组的', JSON.stringify(shape) === JSON.stringify([
  { anchor: 'g1:1', ids: 3, version: 4 }, { anchor: 'g1:2', ids: 1, version: 4 }]), shape);

await T.sleep(1000);
const two = await send('第二次');
T.ok('第二次交：g1 不再列在还没有读法的组里', !/g1[、。]/.test(unreadLine(two.text)), unreadLine(two.text));
T.ok('没核过的：记录里是一行，两行的读法从上往下接；消息里不写', unchecked(two),
  [T.metaOf(two).paragraphs, two.text.split('\n').filter((s) => s.includes('g1'))]);

await T.evalJS('window.__ink.setReads(true)');
await T.sleep(1150); // 笔刚用过的一秒内手指不算（手掌）
const findFirst = `[...document.querySelectorAll(${JSON.stringify(label)})].find((e) => e.textContent.trim().startsWith('甲乙丙'))`;
await T.waitFor(`Boolean(${findFirst})`, 10000); // 整套里三个一起跑时灰字可能画得慢
const first = await T.evalJS(`(() => { const e = ${findFirst}; if (!e) return null; const r = e.getBoundingClientRect();
  return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
T.ok('第一行的灰字在', Boolean(first), first);
if (first) {
  await T.fingerTapAt(...first);
  T.ok('更正卡片上有「读对了」', await T.waitFor(`(() => { const e = document.querySelector('#qcRight'); return Boolean(e && e.offsetParent); })()`, 8000)
    && await T.visible('#qcRight'));
  await T.tap('#qcRight');
  await T.saved();
}
const fixed = await T.evalJS(`(() => { const r = window.__ink.S.page.reads.find((r) => r.anchor === 'g1:1');
  return r && { pid: r.pid, live: (r.fix?.live || []).length, version: (r.fix?.version || []).length }; })()`);
T.ok('点了「读对了」：P 号记在那一行上，fix 只记那一行的笔', fixed && /^P\d+$/.test(fixed.pid) && fixed.live === 3 && fixed.version === 3, fixed);
await T.evalJS('window.__ink.setReads(false)');
const three = await send('第三次');
T.ok('第三次交：照旧算读过，不带 P 号，消息里不写', !/g1[、。]/.test(unreadLine(three.text))
  && unchecked(three) && !/P\d+ \[g1/.test(three.text),
  [T.metaOf(three).paragraphs, three.text.split('\n').filter((s) => s.includes('g1'))]);
await T.finish();
