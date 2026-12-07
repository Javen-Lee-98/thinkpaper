import { boot } from '../browser_lib.mjs';
import { isDeepStrictEqual as equal } from 'node:util';

const T = await boot({ name: 'tier-note', pages: 2 });
const js = T.evalJS;
if (await js('window.__ink.S.flow')) await js('window.__ink.toggleFlow()');
const ai = 'window.__ink.S.page.ai';
let id;
const expr = () => ai + '.find(a => a.id === ' + JSON.stringify(id) + ')';
const item = () => js(expr());
const open = () => js('window.__ink.openCard(' + expr() + ')');
const close = () => js('window.__ink.closeCard()');
const click = (tier) => T.tap('#acTiers [data-want="' + tier + '"]');
const active = () => js('document.querySelector("#acTiers [aria-pressed=true]")?.dataset.want');
const group = (cls) => '#aiRoot > .' + cls + '[data-id="' + id + '"]';
const count = (cls) => T.count(group(cls));
const paper = (cls) => js('[...document.querySelectorAll(' + JSON.stringify(group(cls) + ' > text') + ')].map(e => e.textContent).join("")');
const reply = async (sub, items) => T.ok('服务接收模拟回写', Boolean(sub?.id)
  && (await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items })).ok === true);
const short = '先相加。', clear = '把两个数相加，再核对结果。', long = '核对每一步的计算。\n'.repeat(40).trim();
let requests = 0;
await T.cdp('Network.enable');
T.onCdp('Network.requestWillBeSent', ({ request }) => { if (new URL(request.url).pathname === '/api/redo') requests++; });

await T.tool('red');
await T.pen(T.line(120, 300, 180));
await T.tool('pen');
await T.tap('#check');
await reply(await T.waitSub('S1'), [{ type: 'read', anchor: 'g1', text: '怎么算' }, { type: 'note', text: short, anchor: 'g1' }]);
T.ok('收到短批注', await T.waitFor(ai + '.some(a => a.type === "note")'));
const original = await js(ai + '.find(a => a.type === "note")');
id = original.id;
T.ok('短批注有排版并指向刚交的笔迹', original.lay?.lines?.length && original.on?.length === 1 && !original.dot);
await T.pen([[original.lay.x + 6, original.lay.y + 12]]);
const cells = await js(`[...document.querySelectorAll('#acTiers button')].map(b => [b.textContent,b.dataset.available,
  b.getBoundingClientRect().width >= 44 && b.getBoundingClientRect().height >= 44])`);
T.ok('点纸上批注出现三格和收成蓝点', equal(cells, [['简短','true',true],['讲清楚','false',true],['展开讲','false',true]])
  && await active() === 'brief' && await T.text('#acSpread') === '收成蓝点');
await T.shot('1-note-card.png'); // 留图给人看：短批注的小卡片底下的三格（不参与判断）
await click('clear');
T.ok('待写期间纸上仍是原话', await T.text('#acClear') === '已发送' && await paper('ai-note') === short);
const sent = await T.waitSub('S1');
T.ok('消息带原文、读法、档名和写回类型', [short, '怎么算', '「讲清楚」', '一条 write'].every(s => sent?.text.includes(s)));
await reply(sent, [{ type: 'write', text: clear }]);
T.ok('有空的长档替换原文且保留唯一 id', await T.waitFor(expr() + '?.tier === "clear"')
  && await js(ai + '.length') === 1 && await count('ai-note') === 0 && await paper('ai-open') === clear
  && await active() === 'clear' && await js('document.querySelector("#acShorter").dataset.available') === 'true');
await T.shot('2-replaced.png'); // 留图给人看：短批注换成「讲清楚」以后纸上的样子
const first = await item();
T.ok('为新长档分号', Number.isInteger(first.n) && first.n > 0 && Boolean(first.spread?.lead));
await click('brief');
async function checkBrief(label) {
  const a = await item();
  T.ok(label, a.type === 'note' && a.tier === 'brief' && a.lay?.lines?.length > 0 && equal(a.lay, original.lay)
    && await paper('ai-note') === short && await count('ai-write') === 0 && await active() === 'brief' && requests === 1);
}
async function checkClear(label) {
  const a = await item();
  T.ok(label, a.n > 0 && a.n === first.n && a.tier === 'clear' && await paper('ai-open') === clear
    && await count('ai-note') === 0 && await active() === 'clear' && requests === 1);
}
await checkBrief('原位放回短批注，无新请求');
await click('clear');
await checkClear('立即换回原圈号，无新请求');
await T.tap('#toolsUndo'); await checkBrief('第一次撤销');
await T.tap('#toolsUndo'); await checkClear('第二次撤销');
await T.tap('#toolsRedo'); await checkBrief('第一次恢复');
await T.tap('#toolsRedo'); await checkClear('第二次恢复');

await close();
await T.tool('lasso');
await T.pen([[100,280],[320,280],[320,320],[100,320],[100,280]]);
T.ok('圈中了原来那一笔', await js('window.__ink.S.sel?.ids.length') === 1);
const prev = await item();
await T.pen([[180,300],[180,320],[180,350],[180,380],[180,400]]);
await T.tool('pen');
const moved = await item(), dy = moved.spread.y - prev.spread.y;
T.ok('长档和它指着的笔迹一起平移', dy > 90 && dy < 110 && await paper('ai-open') === clear
  && Math.abs(await js('window.__ink.S.page.strokes[0].pts[0][1]') - 300 - dy) < 1);
await open(); await click('brief');
T.ok('恢复的短批注也在新位置', Math.abs((await item()).lay.y - original.lay.y - dy) < 1
  && await paper('ai-note') === short && requests === 1);
await click('full');
await reply(await T.waitSub('S1'), [{ type: 'write', text: long }]);
T.ok('太长的只画圈号', await T.waitFor(expr() + '?.tier === "full"') && await count('ai-open') === 0
  && await count('ai-write') === 1 && await count('ai-note') === 0 && (await item()).n === first.n);
await T.saved(); await T.reload(); await open();
T.ok('刷新保留圈号、当前档及三份正文', await active() === 'full' && await count('ai-write') === 1
  && await count('ai-open') === 0 && equal((await item()).tiers, { brief: short, clear, full: long }));
await click('brief');
T.ok('切回简短，长文圈号消失', await count('ai-write') === 0 && await paper('ai-note') === short && requests === 2);
const oldLay = (await item()).lay;
await click('full'); await close();
await T.pen(T.line(oldLay.x + 2, oldLay.y + 12, 45));
await open(); await click('brief');
const relocated = await item();
T.ok('原位置写了黑字，简短档另找空白', await paper('ai-note') === short && !relocated.dot
  && (relocated.lay.x !== oldLay.x || relocated.lay.y !== oldLay.y) && await count('ai-write') === 0 && requests === 2);

// 第二页直接写入旧格式，再从服务取回核对，避免两个空值比成相等。
await close(); await T.saved();
const url = '/api/page?nb=scratch&i=1', page = await T.apiJson(url);
function oldNote(key, type, y) {
  return { id: key, type, text: '检查单位', t: 1, req: 'old', box: [120,y,160,y+20], paths: [],
    hit: [244,y-4,350,y+40], lay: { x: 250, y, w: 94, h: 36, fs: 21, lh: 28, lines: ['检查单位'] } };
}
const dot = oldNote('blue', 'note', 190), red = oldNote('red', 'question', 360), legacy = oldNote('legacy', 'note', 520);
page.ai = [dot, red, legacy];
T.ok('写入旧格式成功', (await T.api(url, { method: 'PUT', body: JSON.stringify(page) })).ok);
const stored = async () => (await T.apiJson(url)).ai.find(a => a.id === legacy.id);
T.ok('存下的是完整旧批注', equal(await stored(), legacy));
await T.openPage(1); id = legacy.id; await open(); await close(); await T.saved();
T.ok('打开过但未切档，旧字段逐项相同', equal(await stored(), legacy));
id = dot.id; await open(); await T.tap('#acSpread');
T.ok('收成小蓝点仍可切档', await count('ai-dot') === 1 && await active() === 'brief' && await T.text('#acSpread') === '放回纸上');
const dotAt = (await item()).dot.at;
await click('full'); await reply(await T.waitSub('S1'), [{ type: 'write', text: clear }]);
T.ok('从蓝点收到短得能摊开的长档仍只画圈号', await T.waitFor(expr() + '?.tier === "full"')
  && await count('ai-write') === 1 && await count('ai-open') === 0 && await count('ai-dot') === 0);
await click('brief');
T.ok('切回原蓝点', dotAt?.length === 2 && equal((await item()).dot?.at, dotAt) && await count('ai-dot') === 1 && await count('ai-write') === 0);
await click('clear');
const late = await T.waitSub('S1');
await click('brief');
await reply(late, [{ type: 'write', text: '先看量纲。' }]);
T.ok('等待时重选简短，迟到的讲清楚只存正文', await T.waitFor(expr() + '?.tiers.clear === "先看量纲。"')
  && await active() === 'brief' && await count('ai-dot') === 1 && await T.text('#toast') === '「讲清楚」写好了');
await close(); id = red.id;
const noteSvg = () => js('document.querySelector(' + JSON.stringify(group('ai-question')) + ')?.innerHTML');
const ink = () => js('window.__ink.S.page.strokes.filter(s=>s.c==="r").map(({id,c,w,pts})=>({id,c,w,pts}))');
await T.tool('red'); await T.pen(T.line(red.lay.x + 2, red.lay.y + 12, 35));
const before = await noteSvg(), strokes = await ink();
T.ok('红笔确实落在原文上', before?.includes(red.text) && strokes.length === 1 && strokes[0].pts.length > 1);
await open(); await click('clear'); await reply(await T.waitSub('S1'), [{ type: 'write', text: clear }]);
T.ok('批过的原文和笔迹原位，圈号卡片展示新档', await T.waitFor(expr() + '?.tier === "clear"')
  && before?.includes(red.text) && await noteSvg() === before && strokes.length > 0 && equal(await ink(), strokes)
  && await count('ai-write') === 1 && await count('ai-open') === 0 && await T.text('#acBody') === clear
  && await T.text('#toast') === '纸上保留你批过的原文');
await T.saved(); await T.reload(); await T.openPage(1); await open();
T.ok('刷新后的红笔和原文仍在，未切档批注仍原样', await active() === 'clear' && await T.text('#acBody') === clear
  && before?.includes(red.text) && await noteSvg() === before && strokes.length > 0 && equal(await ink(), strokes)
  && equal(await stored(), legacy) && requests === 5);
await T.finish();
