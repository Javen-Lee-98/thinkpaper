import { execFileSync } from 'node:child_process';
import { join } from 'node:path';
import { isDeepStrictEqual as equal } from 'node:util';
import { boot, PY, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'blue-scale', pages: 3, open: false });
const js = T.evalJS, ai = 'window.__ink.S.page.ai';
const pageUrl = i => '/api/page?nb=scratch&i=' + i;
const find = text => ai + '.find(a => a.text === ' + JSON.stringify(text) + ')';
const attr = (id, selector, name) => js('Number(document.querySelector('
  + JSON.stringify('#aiRoot > g[data-id="' + id + '"] ' + selector) + ')?.getAttribute(' + JSON.stringify(name) + '))');
const submit = async () => {
  await T.saved();
  await T.tap('#check');
  const sub = await T.waitSub('S1', 80);
  if (!sub?.id) throw new Error('没有收到这一页的投递');
  return sub;
};
async function reply(sub, items, page) {
  const response = await T.postRaw('/bridge/reply', { sid: 'S1', submission: sub.id, page, items });
  const body = await response.json().catch(() => null);
  if (!T.ok('服务接收写回', response.ok && body?.ok === true,
    { status: response.status, error: body?.error ?? null })) await T.finish();
}
async function group(x, y, h) {
  // 同一个字分三笔写。分组的 charH 取较高笔画的外框再乘 1.3。
  for (let i = 0; i < 3; i++) {
    const a = x + 10 * i;
    await T.pen([[a,y], [a+4,y+h/3], [a+2,y+2*h/3], [a+8,y+h]], 90);
  }
  await sleep(1850);
}

const old = [
  { id: 'old-note', type: 'note', text: '原来的换行', t: 1, paths: [], hit: [245,160,340,225],
    lay: { x: 250, y: 160, w: 90, h: 66, fs: 21, lh: 29, lines: ['原来的', '换行'] } },
  { id: 'old-badge', type: 'write', n: 3, text: '旧回答', t: 2, at: [120,320], seen: true }
];
const seed = await T.apiJson(pageUrl(0));
T.ok('写入两条旧格式', (await T.api(pageUrl(0), { method: 'PUT', body: JSON.stringify({ ...seed, ai: old }) })).ok);
const before = T.pageFile('scratch', 0);
await T.go();
if (await js('window.__ink.S.idx') !== 0) await T.openPage(0);
if (await js('window.__ink.S.flow')) await js('window.__ink.toggleFlow()');
await js('document.fonts.ready.then(() => window.__ink.renderAI())');
await T.saved();
const after = T.pageFile('scratch', 0);
T.ok('打开旧页没有改写排版或版本', Number.isInteger(before.rev) && before.rev === after.rev
  && equal(old, after.ai) && equal(old, await js(ai)));
const oldText = await js(`[...document.querySelectorAll('#aiRoot > g[data-id="old-note"] > text')].map(e =>
  [e.textContent, ...['x','y','font-size'].map(k => Number(e.getAttribute(k)))])`);
T.ok('旧批注两行字的落点、字号与原版相同', equal(oldText, [['原来的',250,181,21],['换行',250,210,21]]));
T.ok('旧圈号圆心、半径和字号与原版相同', equal(await Promise.all([
  attr('old-badge','circle','cx'), attr('old-badge','circle','cy'), attr('old-badge','circle','r'),
  attr('old-badge','.bdg text','font-size')]), [120,320,13,17]));

await T.openPage(1);
await T.tool('pen');
for (const [x,y] of [[100,180],[240,290],[380,400]]) await group(x, y, 75);
for (const y of [880,950,1020]) await group(680, y, 20);
const sub = await submit(), groups = T.metaOf(sub).groups;
T.ok('确实形成六个字高样本', groups.length === 6 && groups.every(g => g.n === 3));
const names = ['大字','小字'];
await reply(sub, names.flatMap((s, i) => [
  { type: 'note', anchor: groups[i * 3].id, text: s },
  { type: 'insert', anchor: groups[i * 3].id, text: s + '补一句' },
  { type: 'write', anchor: groups[i * 3].id, text: s + '回答', fold: true }
]));
T.ok('同轮两处的回答已经到纸上', await T.waitFor(find('小字回答'), 15000));
await js('window.__ink.S.aiQueue');
const notes = await Promise.all(names.map(s => js(find(s))));
for (let i = 0; i < 2; i++) {
  const a = notes[i], k = a.blueScale, l = a.lay;
  T.ok('纸上字号符合附近字高 ' + names[i], !a.dot && (i ? l.fs === 21 : l.fs >= 50 && l.fs <= 60)
    && l.fs === 21*k && l.lh === 29*k && await attr(a.id, 'text','font-size') === l.fs);
  T.ok('蓝字没有压到六组笔迹', groups.every(({bbox:b}) => l.x+l.w <= b[0] || l.x >= b[2] || l.y+l.h <= b[1] || l.y >= b[3]));
  const mark = await js(ai + '.find(a => a.type === "insert" && a.on.includes(' + JSON.stringify(a.on[0]) + '))');
  const caption = mark.lay ? mark : await js(ai + '.find(a => a.of === ' + JSON.stringify(mark.id) + ')');
  const badge = await js(find(names[i] + '回答'));
  T.ok('插入符旁的句子采用同一个倍率', caption.blueScale === k && caption.lay.fs === 20*k && caption.lay.lh === 26*k);
  T.ok('圈号的圆和数字采用同一个倍率', !badge.spread && badge.blueScale === k
    && await attr(badge.id,'.bdg circle','r') === 13*k && await attr(badge.id,'.bdg text','font-size') === 17*k);
}
await T.saved();
const disk = await T.apiJson(pageUrl(1));
T.ok('两条批注各自的倍率已经存盘', notes.every(n => disk.ai.find(a => a.id === n.id)?.blueScale === n.blueScale));
const big = notes[0], l = big.lay, current = ai + '.find(a => a.id === ' + JSON.stringify(big.id) + ')';
await T.pen(T.line(l.x + 3, l.y + l.fs * 0.65, Math.min(l.w-6, 65)));
T.ok('黑笔压字后自动收起，蓝点按倍率画', await T.waitFor(current + '.dot?.why === "ink"')
  && await attr(big.id, '.pt', 'r') === 7 * big.blueScale);
const dot = await js(current + '.dot.at');
await T.pen([dot]);
T.ok('点蓝点打开卡片', await T.visible('#answerCard') && await T.text('#acSpread') === '放回纸上');
const cardFont = await js(`(() => { const t=document.querySelector('#acBody .ac-note text'); return t.getScreenCTM().a * Number(t.getAttribute('font-size')); })()`);
T.ok('浮出的小卡片使用屏幕字号', cardFont > 0 && cardFont <= 23);
await T.tap('#acSpread');
T.ok('另找空白放回纸上后仍是原字号', await T.waitFor('!' + current + '.dot') && (await js(current)).lay.fs === l.fs);
await js('window.__ink.openCard(' + current + ')');
await T.tap('#acTiers [data-want="full"]');
await reply(await T.waitSub('S1'), [{type:'write', text:'分两步。'}]);
T.ok('切到展开讲仍用原倍率', await T.waitFor(current + '.tier === "full"') && (await js(current)).blueScale === big.blueScale);
const expanded = await js(current);
T.ok('长档在纸上的字或圈号用原倍率', expanded.spread ? expanded.spread.fs === l.fs
  : await attr(big.id, '.bdg circle','r') === 13 * big.blueScale);
await T.tap('#acTiers [data-want="brief"]');
T.ok('切回简短恢复原字号和折行', await T.waitFor(current + '.type === "note"')
  && (await js(current)).lay.fs === l.fs && equal((await js(current)).lay.lines, l.lines));
await js('window.__ink.closeCard()');

for (const source of ['W 在 [0,1]ⁿ 上凸，灰度不会高于弦（文中叫 endpoint-chord property）','先前那条“确实重合”答偏了','〈e\u0301ₐₓ²〉']) {
  for (const w of [1,33,56,91,137,210]) {
    const lines = await js('window.__ink.wrapText(' + JSON.stringify(source) + ',' + w + ',21)');
    T.ok('折行保留原文与不可拆字符 ' + w, lines.join('') === source
      && lines.every(s => !/^[ⁿ”）〉\u0301ₐₓ²]|[“（〈]$/u.test(s)));
  }
}

// 用单独的页验整页图，避免邻近的蓝字混进框外像素。黑线把裁图范围撑到公式两侧。
await T.openPage(2);
await T.pen(T.line(45,180,900));
const tex = 'y=' + String.raw`\frac{1}{\frac{1}{`.repeat(12) + 'x' + '}}'.repeat(12);
// 第 2 页压住蓝字的黑笔还没交，切档只交文字；两页一起交时，写回用从 1 数的页码。
const formulaSub = await submit();
await reply(formulaSub, [{type:'formula', tex}], 3);
const formulaOnPage = ai + '.find(a => a.type === "formula" && a.req === ' + JSON.stringify(formulaSub.id) + ')';
await T.waitFor(formulaOnPage + '?.lay', 15000);
const formula = await js(formulaOnPage);
if (!T.ok('长公式实际落在第 3 页', await js('window.__ink.S.idx') === 2
  && formula?.lay && formula.tex === tex && tex.length > 220)) await T.finish();
const box = formula.lay;
await T.pen(T.line(75,120,110));
const imageSub = await submit();
const { nb, page, crop } = T.metaOf(imageSub);
if (!T.ok('取图用的是草稿本第 3 页的单页投递', nb === 'scratch' && page === 2 && crop?.scale > 0)) await T.finish();
const px = [(box.x-crop.x0)*crop.scale, (box.y-crop.y0)*crop.scale,
  (box.x+box.w-crop.x0)*crop.scale, (box.y+box.h-crop.y0)*crop.scale];
const counts = JSON.parse(execFileSync(PY, ['-c', `import json, sys
from PIL import Image
im = Image.open(sys.argv[1]).convert('RGB')
x0,y0,x1,y1 = json.loads(sys.argv[2])
inside = outside = 0
for y in range(im.height):
    for x in range(im.width):
        r,g,b = im.getpixel((x,y))
        if b-r<45 or b-g<18: continue
        if x0-2 <= x <= x1+2 and y0-2 <= y <= y1+2: inside += 1
        else: outside += 1
print(json.dumps([inside, outside, im.width]))`, join(T.DATA,'submissions',imageSub.id,'crop.jpg'), JSON.stringify(px)], {encoding:'utf8'}));
T.ok('实际投递的图中公式有蓝字且没有拖出框', counts[0] > 8 && counts[1] === 0 && counts[2] - px[2] > 12, counts);
T.ok('同一份消息包含公式全文', imageSub.text.includes(tex));
T.ok('出图没有修改公式排版', equal(await js(formulaOnPage + '?.lay'), box));
await reply(imageSub, [{ type: 'note', anchor: 'g1', text: '已核对' }]);
T.ok('这一轮已结束，可以换本子', await T.waitFor(find('已核对')));

const pdf = join(T.ROOT, 'blue-scale.pdf');
execFileSync(PY, ['-c', 'import pymupdf as f,sys; d=f.open(); d.new_page(width=1000,height=1400); d.save(sys.argv[1])', pdf]);
const book = await T.post('/bridge/import', {sid:'S1', path:pdf});
if (!T.ok('导入了一页 PDF', book.ok && book.pages === 1 && book.id, book.error)) await T.finish();
await T.openNotebook(book.id);
await group(110,200,75);
await reply(await submit(), [{type:'note', text:'页边', anchor:'g1'}]);
T.ok('书页大字旁仍然是页边批注', await T.waitFor(find('页边')) && await js(find('页边') + '.lay.x >= window.__ink.S.W')
  && (await js(find('页边'))).lay.fs === 21);
await T.finish();
