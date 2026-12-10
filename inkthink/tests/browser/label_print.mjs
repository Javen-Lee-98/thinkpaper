// 文档页上的组号由服务画、让开印刷字（2026-12-10 乙的第 1、2 条；文档页上谁画号、10 像素是暂定）：
// 书页上印着几道黑条当印刷字，写三组——g1 离印刷字远，g2 是紧贴着第一行下面的一道线（贴着印刷字），g3 夹在两行之间
// （不算贴着，但号放上面会压字）——点「AI」：平板不放号（LabelRoom.layout 没被调用），交的图不带号、带 unlabeled；
// 服务在 crop.jpg 上画了号；拿平板交出去的那张（没画号的）图查服务记下的每个 g 号框里没有深色像素。
// 「贴着印刷字就不标」（pages.SET_ASIDE_TOUCHING）默认关，等用户定（2026-12-10）：服务是另起的进程，这里改不了开关，
// 所以按关着时的样子断言——label_aside 是空的，贴着印刷字的 g2 也照常标上号。开着时的样子在 tests/test_label_print.py 里测。
import { execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'label_print' });
const SRC = join(T.ROOT, 'src'), PDF = join(SRC, 'printed.pdf');
mkdirSync(SRC, { recursive: true });
execFileSync(PY, ['-c', `import pymupdf as fitz,sys
doc=fitz.open()
p=doc.new_page(width=1000,height=1300)
for y in (140,210,280):
    p.draw_rect(fitz.Rect(60,y,900,y+20),color=None,fill=(0,0,0))
doc.save(sys.argv[1])`, PDF]);
const imp = await T.post('/bridge/import', { sid: 'S1', path: PDF });
await T.openNotebook(imp.id, 0);
if (await T.evalJS('window.__ink.S.flow')) await T.evalJS('window.__ink.toggleFlow()');
T.ok('（前提）打开了导入的书页', (await T.evalJS('window.__ink.S.nb.kind')) === 'book', await T.evalJS('window.__ink.S.nb.kind'));

await T.evalJS(`(() => {
  window.layoutCalls = 0;
  const layout = LabelRoom.layout;
  LabelRoom.layout = (...args) => { window.layoutCalls++; return layout(...args); };
  window.sentBodies = [];
  const f = window.fetch;
  window.fetch = function (url, o) {
    if (String(url).includes('/api/send') && o && o.body) window.sentBodies.push(JSON.parse(o.body));
    return f.apply(this, arguments);
  };
})()`);

await T.tool('pen');
await T.pen([[300, 700], [310, 690], [320, 710], [330, 690], [340, 710], [350, 700]]); // g1：远离印刷字
await T.pen(T.line(100, 166, 200, 10));                                                // g2：第一行（140–160）下面 6
await T.pen([[400, 178], [405, 175], [410, 181], [415, 175], [420, 178]]);              // g3：两行之间，离第一行约 13
const groups = await T.evalJS(`window.__ink.computeGroups(window.__ink.inkStrokes()).map((g) => g.id)`);
T.ok('（前提）三组', JSON.stringify(groups) === '["g1","g2","g3"]', groups);
T.ok('（前提）存好了', await T.saved());

await T.tap('#check');
const sub = await T.waitSub('S1', 200);
T.ok('（前提）交上去了', Boolean(sub?.id), sub);
const body = (await T.evalJS('window.sentBodies'))[0] || {};
T.ok('平板在文档页上不放号（LabelRoom.layout 没被调用）', (await T.evalJS('window.layoutCalls')) === 0, await T.evalJS('window.layoutCalls'));
T.ok('平板交的图带 unlabeled，不交 base、不交 label_missing', body.unlabeled === true && !body.images?.base && body.label_missing === undefined,
  { unlabeled: body.unlabeled, base: Boolean(body.images?.base), missing: body.label_missing });
const meta = sub?.id ? T.metaOf(sub) : {};
const dir = sub?.id ? join(T.DATA, 'submissions', sub.id) : '';
T.ok('开关默认关：label_aside、label_missing 都是空的', JSON.stringify(meta.label_aside) === '[]' && JSON.stringify(meta.label_missing) === '[]',
  [meta.label_aside, meta.label_missing]);
const boxes = meta.label_boxes || [];
T.ok('服务画上了 g1、g2、g3 的号（贴着印刷字的 g2 也照常标）', JSON.stringify(boxes.map((b) => b[0]).sort()) === '["g1","g2","g3"]', boxes);
const saved = dir ? 'data:image/jpeg;base64,' + readFileSync(join(dir, 'crop.jpg')).toString('base64') : '';
T.ok('存下的 crop.jpg 不是平板交的那张（画了号）', Boolean(saved) && saved !== body.images?.crop);
// 只记下来不判：平板（浏览器）压的 JPEG 和服务画号后再存一次的大小（第二次 JPEG 压缩）、色度采样（Y 分量的 H×V，1×1 即 4:4:4）
const jpeg = (url) => Buffer.from(url.slice(url.indexOf(',') + 1), 'base64');
const sampling = (b) => { for (let k = 0; k + 11 < b.length; k++) if (b[k] === 0xff && (b[k + 1] === 0xc0 || b[k + 1] === 0xc2)) return `${b[k + 11] >> 4}×${b[k + 11] & 15}`; return '?'; };
if (saved) {
  const a = jpeg(body.images.crop), b = jpeg(saved);
  console.error(`  JPEG：平板交的 ${a.length} 字节（Y 采样 ${sampling(a)}），服务画号后存的 ${b.length} 字节（Y 采样 ${sampling(b)}）`);
}
// 拿平板交出去的那张图（没画号的）查：服务记下的每个 g 号框里没有深色像素（灰度 < 235，和服务的判法一样）；服务存的图上那里画了号
const px = await T.evalJS(`(async () => {
  async function gray(url) {
    const img = new Image(); img.src = url; await img.decode();
    const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
    const ctx = c.getContext('2d'); ctx.drawImage(img, 0, 0);
    const d = ctx.getImageData(0, 0, c.width, c.height).data, w = c.width;
    return (x, y) => { const k = 4 * (y * w + x); return 0.299 * d[k] + 0.587 * d[k + 1] + 0.114 * d[k + 2]; };
  }
  const before = await gray(${JSON.stringify(body.images?.crop || '')}), after = await gray(${JSON.stringify(saved)});
  return ${JSON.stringify(boxes)}.map(([id, l, t, r, b]) => {
    let lo = 255, drawn = 255;
    for (let y = t; y <= b; y++) for (let x = l; x <= r; x++) { lo = Math.min(lo, before(x, y)); drawn = Math.min(drawn, after(x, y)); }
    return { id, lo: Math.round(lo), drawn: Math.round(drawn) };
  });
})()`);
T.ok('平板那张图上，每个 g 号框里没有深色像素', px.length === 3 && px.every((p) => p.lo >= 235), px);
T.ok('服务存的图上，每个 g 号框里画了号', px.length === 3 && px.every((p) => p.drawn < 160), px);
const message = dir ? readFileSync(join(dir, 'message.txt'), 'utf8') : '';
T.ok('消息里没有「没标编号的组」', Boolean(message) && !message.includes('没标编号'), message.split('\n').filter((l) => l.includes('没标编号')));
T.ok('页面没有报错', !T.errors.length, T.errors);
await T.finish();
