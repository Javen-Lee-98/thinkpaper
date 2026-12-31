import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'stitch', pages: 2 });
const pageUrl = i => '/api/page?nb=scratch&i=' + i;
const question = [
  [[0, 4], [15, 4], [2, 24]], [[3, 10], [17, 23]],
  [[17, 8], [36, 8]], [[30, 0], [30, 27], [25, 24]], [[18, 13], [23, 18]],
  [[44, 6], [44, 23]], [[44, 6], [53, 6], [53, 23], [44, 23]],
  [[58, 2], [74, 2], [72, 15]], [[59, 7], [57, 16], [76, 16], [73, 27], [68, 24]],
  [[57, 22], [69, 22]],
];
async function writeLines(x, y, ask) {
  for (let row = 0; row < 3; row++) {
    if (ask && row === 2) await T.tool('red');
    for (const path of question) {
      await T.pen(path.map(([dx, dy]) => [x + dx, y + row * 52 + dy]), 75);
    }
  }
}
async function send() {
  assert.ok(await T.saved());
  await T.tap('#check');
  const sub = await T.waitSub('S1', 100);
  assert.ok(sub?.id);
  const dir = join(T.DATA, 'submissions', sub.id);
  return { meta: T.metaOf(sub), dir, text: readFileSync(join(dir, 'message.txt'), 'utf8'), files: readdirSync(dir) };
}
function pngSize(dir, file) {
  const bytes = readFileSync(join(dir, file));
  assert.equal(bytes.toString('ascii', 1, 4), 'PNG');
  const size = [bytes.readUInt32BE(16), bytes.readUInt32BE(20)];
  assert.ok(size.every(n => n > 0));
  return size;
}

if (await T.evalJS('window.__ink.S.flow')) await T.evalJS('window.__ink.toggleFlow()');
await T.cdp('Input.dispatchMouseEvent', { type: 'mouseWheel', x: 400, y: 400, deltaX: 0, deltaY: 60, modifiers: 2 });
await T.sleep(500);
await T.evalJS('window.__ink.S.view = {s: window.__ink.S.fitS * 0.4, tx: 65, ty: 120}');
await writeLines(160, 250, false);
await T.tool('red');
await T.pen(Array.from({ length: 15 }, (_, i) => [300 + i * 75, 1200 + 8 * (i % 2)]));
const baseline = await send();
await T.tool('pen');
await writeLines(1050, 2070, true);
await T.tool('pen');
await writeLines(2010, 450, false);
const large = await send();
assert.notEqual(large.meta.id, baseline.meta.id);
const p = large.meta.stitch;
assert.equal(p.regions.length, 4);
assert.ok(p.tiles.length >= 1 && p.tiles.length <= 4);
assert.deepEqual(pngSize(large.dir, 'overview.png'), [large.meta.crop.w, large.meta.crop.h]);
assert.ok(large.text.includes('box 的像素坐标按总览图算'));
assert.ok(!large.files.some(f => /^zoom.*\.png$/.test(f)));
assert.ok(large.files.filter(f => /^sheet.*\.png$/.test(f)).length <= 1);
T.ok('Large page delivers the overview and at most four local images', true);

const groups = large.meta.groups;
const owner = g => p.regions.find(r => r.groups.includes(g.id));
const inLocal = g => p.tiles.some(t => t.groups.includes(g.id) && t.regions.includes(owner(g)?.id));
const questions = groups.filter(g => g.red && !g.answered && g.bbox[1] > 1900);
assert.equal(questions.reduce((sum, g) => sum + g.n, 0), question.length);
assert.ok(questions.every(inLocal));
T.ok('Handwritten red question appears in a local image', true);

const wave = groups.find(g => g.red && g.n === 1 && g.bbox[2] - g.bbox[0] > 900);
assert.ok(wave);
assert.deepEqual(owner(wave).groups, [wave.id]);
// 窗口内的线也会画出来，但分隔线本身不能占用一张局部图。
// 整页交按写字窗口挑局部图（W，2026-12-16）：分隔线和别的字写在同一个窗口里时，那张图的片名、「写 … 时」会带上它；
// 只是不能有一张图只为它而挑（它是旧的红笔、不是这次要盖的组）。
assert.ok(p.tiles.filter(t => t.file !== 'window.png').every(t => (t.written || t.groups).some(id => id !== wave.id)));
T.ok('Isolated red divider does not claim a local image', true);

const latest = groups.reduce((a, b) => a.t1 > b.t1 ? a : b);
assert.ok(!latest.red && latest.bbox[0] > 1900 && inLocal(latest));
T.ok('Newest black writing appears in a local image', true);

for (const t of p.tiles) {
  const size = pngSize(large.dir, t.file);
  const line = large.text.split('\n').find(l => l.startsWith('- ') && l.includes(t.file));
  const title = t.file === 'window.png' ? '- 窗口（点「AI」时屏幕上的范围）：'
    : '- 局部 ' + t.regions.join('、') + (t.written ? '（写 ' : '：');
  assert.ok(line?.startsWith(title));
  const match = line.match(/页面坐标 x (-?\d+)–(-?\d+)，y (-?\d+)–(-?\d+)；比例 (\d+\.\d+)/);
  assert.ok(match, line);
  const [x0, x1, y0, y1, scale] = match.slice(1).map(Number);
  assert.ok(scale > 0);
  for (const [axis, length] of [x1 - x0, y1 - y0].entries()) {
    // 坐标各取整、比例保留三位，PNG 像素边界也会取整。
    const tolerance = scale + length * 0.0005 + 1;
    assert.ok(Math.abs(size[axis] - length * scale) <= tolerance, line + ' / ' + size);
  }
}
T.ok('Every local PNG matches the coordinates and scale printed in the message', true);

await T.openPage(1);
await T.tool('pen');
for (const path of question) await T.pen(path.map(([dx, dy]) => [200 + dx, 260 + 2 * dy]));
assert.ok(await T.saved());
const secondPage = await T.apiJson(pageUrl(1));
assert.equal(secondPage.strokes.filter(s => !s.erasedAt).length, question.length);
const small = await send();
assert.equal(small.meta.page, 1);
assert.ok(!small.meta.stitch);
assert.deepEqual(small.files.filter(f => /\.(png|jpg)$/.test(f)).sort(), ['crop.jpg', 'sheet.png']);
assert.ok(small.text.includes('crop.jpg') && !small.text.includes('overview.png'));
T.ok('Small page retains its original image lines and files', true);
await T.finish();
