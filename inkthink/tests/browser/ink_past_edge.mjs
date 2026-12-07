import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'ink-past-edge', open: false });
const fixture = JSON.parse(readFileSync(new URL('../fixtures/ink_past_edge.json', import.meta.url), 'utf8'));
const text = '\u8bf7\u6ce8\u610f\u8fd9\u4e00\u6b65'.repeat(7);
const layout = (x, y, w, lines) => ({ x, y, w, lines, h: lines.length * 26 + 4, fs: 20, lh: 26 });
function insert(id, x, y, lay) {
  return { id, type: 'insert', box: [x - 50, y - 35, x, y], sym: [x - 10, y, x + 10, y + 16],
    text: lay.w < 160 ? text : lay.lines.join(''), paths: [{ d: `M${x - 8} ${y + 12} L${x} ${y} L${x + 8} ${y + 12}` }], lay };
}
const normal = insert('normal', 280, 900, layout(185, 810, 200, ['old first', 'old second']));
const note = { id: 'old-note', type: 'note', text: 'margin note', lay: layout(5400, 220, 220, ['margin note']) };
const ai = [insert('negative', 5220, 1020, layout(5260, 200, -41, Array.from(text))),
  insert('narrow', 4880, 420, layout(200, 100, 137, text.match(/.{1,11}/gu))),
  normal, note, { id: 'badge', type: 'write', n: 1, at: [-600, 720], text: 'answer' },
  { id: 'dot', type: 'note', text: 'aside', dot: { at: [280, -640] }, lay: layout(300, -640, 180, ['aside']) }];
const scratch = join(T.DATA, 'notebooks', 'scratch');
mkdirSync(scratch, { recursive: true });
writeFileSync(join(scratch, 'page-0000.json'), JSON.stringify({ ...fixture, ai }));
const pageUrl = (i) => '/api/page?nb=scratch&i=' + i;
const state = (expr) => T.evalJS(`(() => {const S = window.__ink.S; return ${expr};})()`);
const contains = (r, b) => r && b && r.x0 <= b[0] && r.y0 <= b[1] && r.x1 >= b[2] && r.y1 >= b[3];
const rect = (l) => [l.x, l.y, l.x + l.w, l.y + l.h];
const distance = (a, b) => Math.hypot(Math.max(0, a[0] - b[2], b[0] - a[2]), Math.max(0, a[1] - b[3], b[1] - a[3]));
const rows = (id) => T.evalJS(`Array.from(document.querySelectorAll('#aiRoot > g[data-id="${id}"] > text'), e => e.textContent)`);
async function verifyCaption(a, target) {
  assert.ok(a?.lay && a.lay.w >= 160);
  const drawn = await rows(a.id);
  assert.deepEqual(drawn, a.lay.lines);
  assert.equal(drawn.join(''), text);
  assert.ok(drawn.length > 1 && drawn.every(line => Array.from(line).length > 1));
  const d = distance(rect(a.lay), target);
  assert.ok(d > 0 && d < 350, `${a.id}: distance ${d}`);
}
function viewAt(x, y) {
  return T.evalJS(`(() => { const S = window.__ink.S; S.fitMode = null;
    S.view = { s: 1, tx: 380 - ${x}, ty: 400 - (${y}) }; window.dispatchEvent(new Event('resize')); })()`);
}
await T.go();
const paper = await state('({ x0:S.X0, y0:S.Y0, x1:S.TW, y1:S.pageH })');
for (const b of [[-422, -312, -190, -158], [4803, 688, 4967, 854]]) assert.ok(contains(paper, b));
assert.ok(paper.x1 < 9000);
const opened = await state('S.page.ai');
for (const id of ['negative', 'narrow']) {
  const a = opened.find(item => item.id === id);
  await verifyCaption(a, a.box);
  if (id === 'narrow') assert.equal(a.box[1] - (a.lay.y + a.lay.h), 6);
  assert.deepEqual(a.sym, ai.find(item => item.id === id).sym);
}
for (const item of [normal, note]) {
  assert.deepEqual(opened.find(a => a.id === item.id), item);
  assert.deepEqual(await rows(item.id), item.lay.lines);
}
await T.sleep(1600);
const disk = await T.apiJson(pageUrl(0));
assert.equal(disk.rev, fixture.rev);
assert.equal(disk.xw, 3000);
assert.deepEqual(disk.ai, ai);
T.ok('Opening repairs only the two narrow captions in memory', true);

async function checkImage(sub, { only = false, snapshot = false } = {}) {
  assert.ok(sub?.id);
  const meta = T.metaOf(sub), { crop, sel } = meta;
  assert.equal(meta.snapshot, snapshot);
  assert.equal(Boolean(meta.only), only);
  const live = meta.groups.filter(g => g.n > g.erased);
  assert.equal(live.length, 3);
  const right = live.find(g => g.ids.includes('right-b'));
  assert.deepEqual(right.bbox, [4863, 748, 4907, 794]);
  for (const g of live) assert.equal(g.inSel, !only || g.id === right.id);
  for (const b of [...live.map(g => g.bbox), rect(note.lay), [-610, 710, -590, 730], [276, -644, 284, -636]]) {
    assert.ok(contains(crop, b) && contains(sel, b));
  }
  const jpg = readFileSync(join(T.DATA, 'submissions', sub.id, 'crop.jpg')).toString('base64');
  const px = await T.evalJS(`(async () => { const im = new Image(); im.src = 'data:image/jpeg;base64,${jpg}'; await im.decode();
    return [im.naturalWidth, im.naturalHeight]; })()`);
  assert.ok(Number.isFinite(crop.scale) && crop.scale > 0 && px.every(n => n > 0));
  assert.deepEqual(px, [crop.w, crop.h]);
  assert.ok(Math.abs(px[0] - (crop.x1 - crop.x0) * crop.scale) <= 1);
  assert.ok(Math.abs(px[1] - (crop.y1 - crop.y0) * crop.scale) <= 1);
  return right;
}
await T.tap('#check');
const sub = await T.waitSub('S1', 100), right = await checkImage(sub);
const reply = await T.post('/bridge/reply', { sid: 'S1', submission: sub.id,
  items: [{ type: 'insert', anchor: right.id, text }, { type: 'note', anchor: right.id, text: 'Edge note' }] });
assert.equal(reply.count, 2);
assert.ok(await T.waitFor("window.__ink.S.page.ai.some(a => a.text === 'Edge note')"));
await state('S.aiQueue.then(() => true)');
const landed = await state('S.page.ai');
const mark = landed.find(a => a.type === 'insert' && !ai.some(old => old.id === a.id));
assert.ok(mark);
assert.deepEqual(mark.box, right.bbox);
const caption = mark.lay ? mark : landed.find(a => a.of === mark.id);
await verifyCaption(caption, right.bbox);
assert.equal(right.bbox[1] - (caption.lay.y + caption.lay.h), 6);
const short = landed.find(a => a.text === 'Edge note');
assert.ok(short.lay && !short.dot && distance(rect(short.lay), right.bbox) < 350);
await checkImage(await T.post('/bridge/snapshot', { sid: 'S1', wait: 15 }), { snapshot: true });
T.ok('Delivery, anchored replies and snapshot include the edge', true);

await viewAt(4885, 771);
await T.tool('lasso');
await T.pen([[4840, 730], [4930, 730], [4930, 812], [4840, 812], [4840, 730]]);
assert.ok(await state("S.sel?.ids.includes('right-b')"));
await T.tap('#check');
await checkImage(await T.waitSub('S1', 100), { only: true });
await T.tool('pen');
await T.pen(T.line(4915, 905, 65));
assert.ok(await T.saved());
const edited = await T.apiJson(pageUrl(0));
assert.ok(edited.xw > 3000 && edited.rev > fixture.rev);
assert.equal(edited.strokes.length, fixture.strokes.length + 1);
assert.deepEqual(edited.strokes.slice(0, fixture.strokes.length), fixture.strokes);
for (const id of ['negative', 'narrow']) assert.deepEqual(edited.ai.find(a => a.id === id).lay, opened.find(a => a.id === id).lay);
T.ok('Lasso delivers the selected group and editing saves the repaired page', true);

assert.ok((await T.api('/api/notebook/addpage?nb=scratch', { method: 'POST', body: '' })).ok);
const x = 32400, y = -31100;
const neighbor = { id: 'outside-limit', c: 'r', w: 5, t0: 100, pts: [[x, y, .5, 0], [x + 90, y, .5, 100]] };
assert.ok((await T.api(pageUrl(1), { method: 'PUT', body: JSON.stringify({ xw: 3000, strokes: [neighbor], ai: [] }) })).ok);
await T.openNotebook('scratch', 0);
assert.ok(await T.waitFor('window.__ink.flowStrip().some(n => n.i === 1)'));
const n = await state('window.__ink.flowStrip().map(n => ({i:n.i, D:n.D, G:n.G})).find(n => n.i === 1)');
assert.ok(n.G.TW >= x + 95 && n.G.Y0 <= y - 5);
await viewAt(x + 45, n.D + y);
assert.equal(await state('S.idx'), 0);
const redPixels = await T.evalJS(`(() => { const c = document.querySelector('#bg'), k = c.width / c.clientWidth;
  const d = c.getContext('2d').getImageData(Math.round(365*k), Math.round(396*k), Math.ceil(30*k), Math.ceil(8*k)).data;
  let count = 0; for (let i = 0; i < d.length; i += 4) if (d[i] - d[i + 1] > 50) count++; return count; })()`);
assert.ok(redPixels > 0);
await T.pen(T.line(x, n.D + y + 32, 60));
assert.equal(await state('S.idx'), 1);
assert.ok(await T.saved());
const second = await T.apiJson(pageUrl(1));
assert.equal(second.strokes.length, 2);
assert.ok(Math.abs(second.strokes[1].pts[0][0] - x) < 2 && Math.abs(second.strokes[1].pts[0][1] - y - 32) < 2);
assert.equal(second.xw, 30000);
assert.equal(second.oy, 30000);
T.ok('Neighbor ink beyond the new limit is visible and accepts a pen stroke', true);

const png = join(T.ROOT, 'background.png');
execFileSync(PY, ['-c', "from PIL import Image; import sys; Image.new('RGB',(800,1000),'white').save(sys.argv[1])", png]);
const board = await T.post('/bridge/show', { sid: 'S1', path: png, title: 'Edge' });
assert.ok(board.nb);
const boardUrl = '/api/page?nb=' + encodeURIComponent(board.nb) + '&i=0';
const boardPage = await T.apiJson(boardUrl);
assert.ok((await T.api(boardUrl, { method: 'PUT', body: JSON.stringify({ ...boardPage, mg: true }) })).ok);
await T.openNotebook(board.nb, 0);
assert.ok(await state("S.nb.kind === 'board' && !!S.bgImg"));
const geometry = () => state('[S.X0,S.Y0,S.W,S.TW,S.storedH]');
const fixed = await geometry();
await viewAt(fixed[3], 500);
await T.pen(T.line(fixed[3] - 40, 500, 90));
assert.ok(await T.saved());
assert.equal(await T.strokes(), 1);
assert.ok((await T.apiJson(boardUrl)).strokes[0].pts.at(-1)[0] > fixed[3]);
await T.reload();
assert.equal(await state('S.nb.id'), board.nb);
assert.deepEqual(await geometry(), fixed);
T.ok('Background page retains its file geometry after edge writing', true);
await T.finish();
