// 一句红笔分几组写；单独的红色记号；图里楷体没有的字（2026-11-27 用户定，见 docs/PRODUCT.md 第 2 节同日那一条）。
// 在真页面上：
//  ① 红笔写一组（A）→ 交 → 回答还没到时紧挨着接着写一组（B）→ 回答（指着 A）落下：B 不在那一次交稿里，照旧是问题；
//  ② 红笔在同一行写两组挨着的字（C、D，一句话）、一短道红线、一道长红线（中间隔着黑字）→ 交：短线是记号，长线照旧是问题；
//     回答只指着 D → 再交：C 跟着 D 算回答过、不要读法（2026-12-03 起：照老规矩是一句，并且答它那一次交稿存下的证据里
//     C 和 D 同一行、C 的笔从那时起没变；这一条是新记录那一路在真页面上的正面对照）。
//  ③ 用这一页存好的数据在电脑上画图：有后备字体和去掉后备字体画出来的不一样（回答里的 ⁿ 不再是方框）。
import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { APP, boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'red_runs' });
const zig = (x, y) => [[x, y], [x + 30, y + 10], [x, y + 20], [x + 30, y + 30]]; // 「之」字形：像一个字
const labelOf = (text, gid) => {
  const line = text.split('\n').map((s) => s.trim()).find((s) => s.startsWith(gid + '｜')) || '';
  return line.split('｜').find((p) => p.startsWith('红笔')) || null;
};
const red = () => T.tap('#tools [data-tool=red]');
const black = () => T.tap('#tools [data-tool=pen]');
async function send(label) {
  T.ok(`存好了（${label}）`, await T.saved());
  await T.tap('#check');
  const sub = await T.waitSub('S1', 120);
  return { sub, meta: sub && T.metaOf(sub) };
}
async function answer(sub, items, n) {
  const rep = await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items });
  T.ok(`服务收下了回答（第 ${n} 条短批注）`, rep.ok === true, rep);
  T.ok(`第 ${n} 条短批注落到纸上`, await T.waitFor(`window.__ink.S.page.ai.filter((a) => a.type === 'note').length === ${n}`, 10000),
    await T.evalJS('window.__ink.S.page.ai.map((a) => [a.type, a.on])'));
  T.ok(`存好了（第 ${n} 条回答落下后）`, await T.saved());
}

// ① A → 交 → 接着写 B → 回答（指着 A）落下
await red();
await T.pen(zig(200, 200));
const one = await send('只有 A');
T.ok('第一次交：只有 A 一组', Boolean(one.meta) && one.meta.groups.length === 1 && one.meta.groups[0].red, one.meta && one.meta.groups.map((g) => g.id));
await T.sleep(2500);
await T.pen(zig(200, 250));                       // B：紧挨着 A、3 秒内接着写，但已经交过了
T.ok('存好了（B）', await T.saved());
await answer(one.sub, [{ type: 'read', anchor: 'g1', text: '不妥，' }, { type: 'note', anchor: 'g1', text: '对：W 在 [0,1]ⁿ 上凸' }], 1);

// ② C、D 一句（同一行）；隔着黑字一短道红线、一道长红线
await T.sleep(2500);
await T.pen(zig(200, 420));
await T.sleep(2500);
await T.pen(zig(265, 420));
await T.sleep(2500);
await black();
await T.pen(zig(200, 600));
await T.sleep(2500);
await red();
await T.pen(T.line(200, 700, 30, 5));             // 一短道（长 30）
await T.sleep(2500);
await black();
await T.pen(zig(200, 800));
await T.sleep(2500);
await red();
await T.pen(T.line(200, 900, 150));               // 一道长划线（长 150）
const two = await send('第二次');
const gOf = (m, id) => (m && m.groups.find((g) => g.id === id)) || {};
T.ok('第二次交：八组（A、B、C、D、黑、短线、黑、长线）', Boolean(two.meta) && two.meta.groups.length === 8, two.meta && two.meta.groups.map((g) => g.id));
T.ok('A 回答过', gOf(two.meta, 'g1').answered === true, gOf(two.meta, 'g1'));
T.ok('B 交了 A 以后才写：不跟着 A 算回答过', !gOf(two.meta, 'g2').answered && !gOf(two.meta, 'g2').run_of, gOf(two.meta, 'g2'));
T.ok('短线是记号', gOf(two.meta, 'g6').lone_mark === true, gOf(two.meta, 'g6'));
T.ok('长线不是记号', !gOf(two.meta, 'g8').lone_mark && !gOf(two.meta, 'g8').answered, gOf(two.meta, 'g8'));
T.ok('书写过程：B、C、D、长线「问题」，短线「记号，不用答」',
  two.sub && ['g2', 'g3', 'g4', 'g8'].every((g) => labelOf(two.sub.text, g) === '红笔（问题）') && labelOf(two.sub.text, 'g6') === '红笔（记号，不用答）',
  two.sub && ['g2', 'g3', 'g4', 'g6', 'g8'].map((g) => labelOf(two.sub.text, g)));
await answer(two.sub, ['g2', 'g3', 'g4', 'g8'].map((g) => ({ type: 'read', anchor: g, text: '字' }))
  .concat([{ type: 'note', anchor: 'g4', text: '同一句' }]), 2);

// 再交一次（补一笔黑字）：C 跟着 D 算回答过；B 照旧是问题
await black();
await T.pen(zig(500, 1000));
const three = await send('第三次');
T.ok('C 跟着 D 算回答过（run_of）', gOf(three.meta, 'g3').answered === true && gOf(three.meta, 'g3').run_of === 'g4', gOf(three.meta, 'g3'));
T.ok('B 照旧是问题', !gOf(three.meta, 'g2').answered && labelOf(three.sub.text, 'g2') === '红笔（问题）', [gOf(three.meta, 'g2'), labelOf(three.sub.text, 'g2')]);
T.ok('书写过程：C「回答过」', labelOf(three.sub.text, 'g3') === '红笔（回答过）', labelOf(three.sub.text, 'g3'));
const rep3 = await T.post('/bridge/reply', { sid: 'S1', submission: three.sub.id, items: [{ type: 'read', anchor: 'g9', text: '黑字' }, { type: 'tick', anchor: 'g9' }] });
T.ok('只点名要 B 的读法（C 答过、短线是记号）', rep3.ok === true && JSON.stringify(rep3.notes || []).includes('g2') &&
  !/g3|g6/.test(JSON.stringify(rep3.notes || [])), rep3.notes);

// ③ 电脑上画这一页：有后备字体和没有的画出来不一样（楷体里没有 ⁿ）
const page = await T.apiJson('/api/page?nb=scratch&i=0');
const tmp = mkdtempSync(join(tmpdir(), 'ink-red-runs-'));
try {
  writeFileSync(join(tmp, 'page.json'), JSON.stringify(page), 'utf8');
  const out = execFileSync(PY, ['-c', `import json, sys
from pathlib import Path
import pages
page = json.loads(Path(sys.argv[1]).read_text('utf-8'))
if not pages.NOTE_FONT or not pages._fallbacks() or pages._font().has_glyph(ord('ⁿ')):
    print('skip'); sys.exit()
(x0, y0), (x1, y1) = pages.content_origin(page, blank=True), pages.content_extent(page, 1414, blank=True)
def draw(name):
    out = Path(sys.argv[2]) / name
    pages.render_page(page, str(out), 1414, None, [], 1.0, [x0, y0, x1, y1], blank=True)
    return out.read_bytes()
a = draw('a.png')
pages.FALLBACK_FONTS[:] = []
pages._FALLBACK_OBJ.clear()
print(int(a != draw('b.png')))`, join(tmp, 'page.json'), tmp], { cwd: APP, encoding: 'utf8' }).trim();
  if (out === 'skip') T.known('图里 ⁿ 用后备字体画', false, '这台电脑上没有楷体或后备字体，或楷体里就有 ⁿ');
  else T.ok('图里 ⁿ 用后备字体画（和没有后备字体时画的不一样）', out === '1', out);
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
await T.finish();
