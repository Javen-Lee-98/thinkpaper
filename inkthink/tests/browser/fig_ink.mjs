// 图和图注分层后，分别量屏幕、再次交稿的裁图，以及原来是黑笔、后来被蓝线盖到的同一批像素。
// 跑法：node tests/run_browser.mjs <临时目录> --only fig_ink；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'fig-ink', width: 1400 });
const PNG = join(T.OUT, 'green.png');
execFileSync(PY, ['-c', `import sys, pymupdf as fitz
pm = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 600, 300), 0)
pm.set_rect(pm.irect, (170, 225, 170))
pm.save(sys.argv[1])`, PNG]);

function pixels(file, rect, before = '') {
  return JSON.parse(execFileSync(PY, ['-c', `import sys, json, math, pymupdf as fitz
pm = fitz.Pixmap(sys.argv[1])
old = fitz.Pixmap(sys.argv[3]) if sys.argv[3] else None
x0, y0, x1, y1 = json.loads(sys.argv[2])
assert 0 <= x0 < x1 <= pm.width and 0 <= y0 < y1 <= pm.height
dark = green = covered = total = 0
for y in range(math.ceil(y0), int(y1)):
    for x in range(math.ceil(x0), int(x1)):
        r, g, b = pm.pixel(x, y)[:3]
        total += 1
        dark += max(r, g, b) < 90
        green += abs(r-170) < 18 and abs(g-225) < 18 and abs(b-170) < 18
        if old and b > 125 and b-r > 65 and max(old.pixel(x, y)[:3]) < 55:
            covered += 1
print(json.dumps(dict(total=total, dark=dark, green=green, covered=covered)))`, file, JSON.stringify(rect), before], { encoding: 'utf8' }));
}

async function shot(name) {
  T.ok('截图前提示条已收起 ' + name, await T.waitFor("document.querySelector('#toast').hidden", 15000));
  // 刷新后的 SVG 节点可能先于图片出现，等同一资源解码和页面绘制完再取色。
  await T.evalJS(`(async () => {
    const im = new Image();
    im.src = document.querySelector('${image}').getAttribute('href');
    await im.decode();
    await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
    return true;
  })()`);
  return T.shot(name);
}

await T.tool('pen');
await T.pen(T.line(120, 420, 300));
await T.tap('#check');
const sub = await T.waitSub('S1');
const rep = await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items: [{ type: 'figure', anchor: 'g1', path: PNG, text: '图注' }] });
const image = '#aiUnderRoot > [data-id] > image.fig';
T.ok('图落到了笔迹下面那层', rep.ok === true && await T.waitFor(`document.querySelector('${image}')`, 15000));
await T.evalJS('window.__ink.S.aiQueue.then(() => true)');
const item = await T.evalJS('window.__ink.S.page.ai.find((a) => a.fig)');
const f = item.fig, midY = f.y + f.h / 2;
const band = [f.x + 0.25 * f.w, midY - 8, f.x + 0.75 * f.w, midY + 8];
const screenRect = async ([x0, y0, x1, y1]) => [...await T.screenOf(x0, y0), ...await T.screenOf(x1, y1)];
const hasInkOnGreen = (p) => p.total > 500 && p.green > 0.75 * p.total && p.dark > 25;

const before = pixels(await shot('1-figure.png'), await screenRect([f.x + 4, f.y + 4, f.x + f.w - 4, f.y + f.h - 4]));
T.ok('写之前图内全是浅绿色，没有深色像素', before.total > 1000 && before.green === before.total && before.dark === 0, before);
const n0 = await T.strokes();
// 略带斜度，使笔迹跨过几个像素行，抗锯齿时也能量到线芯。
await T.pen(T.line(f.x + 0.2 * f.w, midY, 0.6 * f.w).map(([x, y], i) => [x, y - 2 + 4 * i / 9]));
const stroke = await T.evalJS('window.__ink.S.page.strokes.at(-1)');
T.ok('黑笔记在图内', await T.strokes() === n0 + 1 && stroke.c !== 'r'
  && stroke.pts.every(([x, y]) => x > f.x && x < f.x + f.w && y > f.y && y < f.y + f.h));
const ink = pixels(await shot('2-ink.png'), await screenRect(band));
T.ok('笔画位置既有黑笔，也看得见大片浅绿底图', hasInkOnGreen(ink), ink);

T.ok('刷新前图和笔迹已保存', await T.saved());
await T.reload();
T.ok('刷新后有同一张图', await T.waitFor(`document.querySelector('${image}')?.parentNode.dataset.id === ${JSON.stringify(item.id)}`));
const refreshed = pixels(await shot('3-reloaded.png'), await screenRect(band));
T.ok('刷新后这笔仍然在图上可见', hasInkOnGreen(refreshed), refreshed);

const s0 = await T.evalJS('window.__ink.S.view.s'), [cx, cy] = await T.screenOf(f.x + f.w / 2, midY);
await T.cdp('Input.dispatchMouseEvent', { type: 'mouseWheel', x: cx, y: cy, deltaX: 0, deltaY: -70, modifiers: 2 });
T.ok('放大了纸面', await T.waitFor(`window.__ink.S.view.s > ${s0 * 1.5}`));
const bounds = await T.evalJS(`(() => { const r = document.querySelector('${image}').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })()`);
const expected = await screenRect([f.x, f.y, f.x + f.w, f.y + f.h]);
T.ok('缩放后图的四边和页面坐标对齐', bounds.every((n, i) => Math.abs(n - expected[i]) < 3), { bounds, expected });
const zoomInk = pixels(await shot('4-zoom.png'), await screenRect(band));
T.ok('缩放后黑笔仍在图上原来的位置', hasInkOnGreen(zoomInk), zoomInk);

await T.tap('#check');
const sub2 = await T.waitSub('S1'), meta = T.metaOf(sub2), k = meta.crop;
T.ok('又交了一次', sub2.id !== sub.id);
const cropRect = band.map((n, i) => (n - (i % 2 ? k.y0 : k.x0)) * k.scale);
const crop = pixels(join(T.DATA, 'submissions', sub2.id, 'crop.jpg'), cropRect);
T.ok('发给 Claude 的裁图在同一位置也有黑笔和浅绿底图', hasInkOnGreen(crop), crop);

// 删除线经过目标笔迹的中线；只数原来确实是黑色、现在变成蓝色的像素，旁边的蓝字不算。
const target = meta.groups.find((g) => g.ids.includes(stroke.id));
const refRect = await screenRect(band), ref = await shot('5-before-mark.png');
const mark = await T.post('/bridge/reply', { sid: 'S1', submission: sub2.id, items: [{ type: 'strike', anchor: target.id, text: '删去这笔' }] });
T.ok('Claude 的蓝线画在上层', mark.ok === true && await T.waitFor("document.querySelector('#aiRoot .ai-strike > path')"));
await T.evalJS('window.__ink.S.aiQueue.then(() => true)');
const caption = `#aiRoot > [data-id="${item.id}"] text`;
T.ok('这张图的图注仍在笔迹上层', await T.text(caption) === '图注');
const marked = await shot('6-mark.png');
T.ok('对照截图时纸面位置相同', JSON.stringify(refRect) === JSON.stringify(await screenRect(band)));
const blue = pixels(marked, refRect, ref);
T.ok('原来黑笔的线芯上能看见蓝线', blue.covered > 8, blue);

await T.tool('eraser');
await T.pen(T.line(f.x + 0.45 * f.w, midY + 0.22 * f.h, 10));
T.ok('擦图后上下两层都清掉了这一条，笔迹仍在', await T.evalJS(`Boolean(window.__ink.S.page.ai.find((a) => a.id === ${JSON.stringify(item.id)})?.erasedAt)`)
  && await T.count(image) === 0 && await T.count(caption) === 0 && await T.strokes() === n0 + 1);
await T.finish();
