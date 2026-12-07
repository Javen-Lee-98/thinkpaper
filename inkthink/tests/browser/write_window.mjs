import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'write_window', pages: 2 });
await T.openPage(1);
const savedPage = () => T.apiJson('/api/page?nb=scratch&i=1');
const view = () => T.evalJS(`(() => {
  const S = window.__ink.S, stage = document.querySelector('#stage'), {s, tx, ty} = S.view;
  const w = stage.clientWidth, h = stage.clientHeight;
  return { s, w, h, clip: [Math.max(S.X0, -tx/s), Math.max(S.Y0, -ty/s),
    Math.min(S.TW, (w-tx)/s), Math.min(S.pageH, (h-ty)/s)] };
})()`);
const full = () => T.evalJS("document.querySelector('#segFit [data-v=page]').click()");
async function enlarge() {
  const [x, y] = await T.screenOf(450, 700);
  await T.cdp('Input.dispatchMouseEvent', { type: 'mouseWheel', x, y, modifiers: 2, deltaX: 0, deltaY: -135 });
  await T.sleep(250);
}
async function send() {
  assert.ok(await T.saved());
  assert.ok(await T.tap('#check'));
  const sub = await T.waitSub('S1', 100);
  assert.ok(sub?.id);
  return { dir: join(T.DATA, 'submissions', sub.id), meta: T.metaOf(sub) };
}

await full();
await enlarge();
await T.tool('pen');
const expected = [];
for (const y of [665, 700, 735]) {
  for (const x of [420, 445]) {
    const { s, clip } = await view();
    expected.push({ s, clip: clip.map(Math.round) });
    await T.pen([[x, y], [x + 5, y - 5], [x + 10, y + 3]]);
  }
}
assert.ok(await T.saved());
const strokes = (await savedPage()).strokes;
assert.deepEqual(strokes.map(st => st.vw), expected);
T.ok('每一笔存下落笔时视图的比例和本页范围', true);

await full();
const wide = await send();
assert.equal(wide.meta.page, 1);
assert.ok(!existsSync(join(wide.dir, 'window.png')));
assert.ok(!wide.meta.window);
await enlarge();
const before = await view();
// 查其他页时把视图切回全页，才能查出晚到发请求时才取窗口的错误。
await T.evalJS(`(() => {
  const fetch0 = window.fetch;
  window.fetch = function(path, opts) {
    if (String(path).startsWith('/api/new-pages?')) document.querySelector('#segFit [data-v=page]').click();
    if (path === '/api/send') {
      window.testSentWindow = JSON.parse(opts.body).viewport;
      window.fetch = fetch0;
    }
    return fetch0.call(this, path, opts);
  };
})()`);
const zoomed = await send();
assert.notEqual(wide.meta.id, zoomed.meta.id);
const request = await T.evalJS('window.testSentWindow');
assert.deepEqual([request.w, request.h], [before.w, before.h]);
assert.ok((await view()).s < before.s);
const tile = zoomed.meta.window || zoomed.meta.stitch?.tiles[0];
assert.equal(tile.file, 'window.png');
assert.equal(tile.scale, before.s);
tile.clip.forEach((n, i) => assert.ok(Math.abs(n - before.clip[i]) < 1e-7));
const png = readFileSync(join(zoomed.dir, tile.file));
for (const i of [0, 1]) {
  assert.ok(Math.abs(png.readUInt32BE(16 + 4*i) - (tile.clip[i+2] - tile.clip[i]) * before.s) <= 1);
}
T.ok('看全页和放大看同一页分别交出应有的图，窗口像素与视图一致', true);

await enlarge();
await T.tool('lasso');
await T.pen([[410, 648], [468, 648], [468, 750], [410, 750], [410, 648]]);
assert.equal(await T.evalJS('window.__ink.S.sel?.ids.length'), strokes.length);
await T.pen([[430, 700], [442, 708], [450, 715]]);
assert.ok(await T.saved());
const moved = (await savedPage()).strokes;
assert.deepEqual(moved.map(st => st.id), strokes.map(st => st.id));
for (const [i, st] of moved.entries()) {
  const old = strokes[i], dx = st.pts[0][0] - old.pts[0][0], dy = st.pts[0][1] - old.pts[0][1];
  assert.ok(Math.abs(dx - 20) < 1 && Math.abs(dy - 15) < 1);
  assert.equal(st.vw.s, old.vw.s);
  st.vw.clip.forEach((v, j) => assert.ok(Math.abs(v - old.vw.clip[j] - (j % 2 ? dy : dx)) < 0.051));
}
await T.reload();
await T.openPage(1);
assert.deepEqual(await T.evalJS('window.__ink.S.page.strokes.map(st => st.vw)'), moved.map(st => st.vw));
assert.deepEqual((await savedPage()).strokes, moved);
T.ok('套索挪动六笔后，窗口随笔平移，刷新仍能读回', true);

// 让前一页的页尾和当前页同时出现，屏幕上方那部分像素不能算进第二页。
if (!await T.evalJS('window.__ink.S.flow')) await T.evalJS('window.__ink.toggleFlow()');
await full();
assert.ok(await T.waitFor('window.__ink.flowStrip().some(p => p.i === 0)'));
await T.cdp('Input.dispatchMouseEvent', { type: 'mouseWheel', x: 400, y: 400, deltaX: 0, deltaY: -180 });
await T.sleep(250);
assert.ok(await T.evalJS('window.__ink.S.idx === 1 && window.__ink.S.view.ty > 100'));
await T.tool('pen');
const seam = await view();
await T.pen([[430, 140], [435, 150], [445, 143]]);
assert.ok(await T.saved());
assert.deepEqual((await savedPage()).strokes.at(-1).vw, { clip: seam.clip.map(Math.round), s: seam.s });
assert.equal(seam.clip[1], 0);
T.ok('连续阅读时在第二页写字，书写窗口在本页上沿截断', true);
await T.finish();
