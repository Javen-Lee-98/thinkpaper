// 用真实交稿和回写检查。第二页直接存旧格式，读取前后比较电脑上的文件。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'tier-switch', pages: 2 });
const js = T.evalJS;
if (await js('window.__ink.S.flow')) await js('window.__ink.toggleFlow()');
const a = 'window.__ink.S.page.ai.find(a => a.type === "write")';
const item = () => js(a);
const open = () => js('window.__ink.openCard(' + a + ')');
const close = () => js('window.__ink.closeCard()');
const click = (tier) => T.tap('#acTiers [data-want="' + tier + '"]');
const current = () => js('document.querySelector("#acTiers [aria-pressed=true]")?.dataset.want');
const paper = () => js('[...document.querySelectorAll("#aiRoot > .ai-open > text")].map(e => e.textContent).join("")');
const same = (x, y) => JSON.stringify(x) === JSON.stringify(y);
const clear = '先加两数。', full = '把两个数相加，再核对结果。', brief = '相加。';
const reply = (sub, text, extra = {}) => T.post('/bridge/reply', { sid: 'S1', submission: sub.id,
  items: [{ type: 'write', text, ...extra }] });
let requests = 0;
await T.cdp('Network.enable');
T.onCdp('Network.requestWillBeSent', ({ request }) => { if (new URL(request.url).pathname === '/api/redo') requests++; });

await T.tap('#sizeBtn');
await T.tap('#sizePick [data-size=clear]');
await T.tool('red');
await T.pen(T.line(120, 300, 180));
await T.tool('pen');
await T.tap('#check');
const sub = await T.waitSub('S1');
T.ok('交稿选讲清楚', Boolean(sub) && await js('window.__ink.S.size === "clear"'));
await reply(sub, clear, { q: '怎么算？', anchor: 'g1', fold: true });
T.ok('收到长回答', await T.waitFor(a));
await open();
const initial = await js(`[...document.querySelectorAll('#acTiers button')].map(b => [b.textContent,b.dataset.available,
  b.getBoundingClientRect().width >= 44 && b.getBoundingClientRect().height >= 44])`);
T.ok('三格、点按范围和初始状态', same(initial, [['简短','false',true],['讲清楚','true',true],['展开讲','false',true]])
  && await current() === 'clear' && !(await T.text('#acActs')).includes('再短点'), initial);
const wrapped = await js(`(() => {
  const card = document.querySelector('#answerCard'), width = card.style.width;
  card.style.width = '240px';
  const cells = [...document.querySelectorAll('#acTiers button')].map(b => b.getBoundingClientRect());
  const left = document.querySelector('#acFull').getBoundingClientRect();
  const ok = cells.every(r => r.top === cells[0].top && r.top >= left.bottom && r.width >= 44 && r.height >= 44);
  card.style.width = width;
  return ok;
})()`);
T.ok('窄卡片三格一起折行', wrapped);
await click('full');
T.ok('等待时正文照旧，另一缺档不可点', await T.text('#acLonger') === '已发送' && await T.text('#acBody') === clear
  && await js('document.querySelector("#acShorter").disabled'));
const rewrite = await T.waitSub('S1');
T.ok('展开讲投递带原问题和已有正文', rewrite?.text.includes('「展开讲」') && rewrite.text.includes(clear) && rewrite.text.includes('怎么算？'));
await reply(rewrite, full);
T.ok('回写换在正文里', await T.waitFor(a + '.tier === "full"') && await T.text('#acBody') === full
  && await current() === 'full' && await T.text('#acMore') === '');
await click('clear');
T.ok('已有讲清楚立即恢复', await T.text('#acBody') === clear && await current() === 'clear');
await click('full');
T.ok('已有展开讲立即恢复，两次切换仅一次生成请求', await T.text('#acBody') === full && requests === 1);
await T.tap('#acSpread');
const spread = (await item()).spread;
T.ok('展开讲摊在纸上', spread && await paper() === full);
await click('clear');
const switched = (await item()).spread;
T.ok('原处换字', switched?.x === spread.x && switched?.y === spread.y && await paper() === clear);
await T.tap('#toolsUndo');
T.ok('撤销同时还原纸面和卡片', same((await item()).spread, spread) && await paper() === full && await current() === 'full');
await T.tap('#toolsRedo');
T.ok('恢复同时还原纸面和卡片', same((await item()).spread, switched) && await paper() === clear && await current() === 'clear' && requests === 1);

await close();
await T.tool('red');
await T.pen(T.line(switched.x + 2, switched.y + 12, 35));
const strokeState = () => js('(() => { const {id, pts, c, w, erasedAt} = window.__ink.S.page.strokes.at(-1); return {id, pts, c, w, erasedAt}; })()');
const stroke = await strokeState();
await open();
await click('full');
T.ok('批过的蓝字和纸上红笔原位保留', stroke.c === 'r' && same(await strokeState(), stroke)
  && same((await item()).spread, switched) && await paper() === clear && await T.text('#acBody') === full
  && await T.text('#toast') === '纸上保留你批过的原文');

const pos = await js(`(() => { const r = document.querySelector('#acBody').getBoundingClientRect();
  return { x: r.left + 18, y: r.top + 8 }; })()`);
for (const [type, dx, buttons] of [['mousePressed',0,1],['mouseMoved',12,1],['mouseMoved',22,1],['mouseReleased',22,0]]) {
  await T.cdp('Input.dispatchMouseEvent', { type, x: pos.x + dx, y: pos.y, pointerType: 'pen', button: 'left', buttons, clickCount: 1 });
}
const mark = (await item()).marks.at(-1);
const path = '#acInk path[data-id="' + mark.id + '"]';
const before = await js('document.querySelector(' + JSON.stringify(path) + ').getAttribute("d")');
await click('clear');
T.ok('切走红笔隐藏、展开讲带红点', await T.count(path) === 0 && await T.count('#acLonger.marked') === 1);
await click('full');
T.ok('切回红字在同一位置', await js('document.querySelector(' + JSON.stringify(path) + ').getAttribute("d")') === before
  && await T.count('#acLonger.marked') === 0);
await click('clear');
await click('brief');
const shortRequest = await T.waitSub('S1');
await click('full');
await reply(shortRequest, brief);
T.ok('迟到的简短只入库', await T.waitFor(a + '.tiers.brief === ' + JSON.stringify(brief))
  && await current() === 'full' && await T.text('#acBody') === full && await T.text('#toast') === '「简短」写好了'
  && await js('document.querySelector("#acShorter").dataset.available === "true"') && requests === 2);
await T.saved();
await T.reload();
await open();
T.ok('刷新恢复当前档和三份正文', await current() === 'full' && await T.text('#acBody') === full);
await T.shot('card-three-tiers.png'); // 留一张图：卡片底下三格的样子（给人看的，不参与判断）
for (const [tier, body] of [['brief',brief],['clear',clear],['full',full]]) {
  await click(tier);
  T.ok('刷新后可读 ' + tier, await T.text('#acBody') === body && requests === 2);
}

await close();
await T.saved();
const url = '/api/page?nb=scratch&i=1', legacy = await T.apiJson(url);
legacy.strokes = [{ id: 'obstacle', pts: [[550,195,0.5,0],[600,195,0.5,40]], w: 2, t0: 1200 }];
const legacyFull = '旧展开的完整解答，需要写到旁边的位置。';
legacy.ai = [{ type: 'write', id: 'legacy', n: 1, at: [230,300], text: '旧回答', seen: true,
  spread: { x: 420, y: 180, w: 68, h: 37, by: 'auto', rows: [{y:0, h:29, w:63, t:'旧回答'}] },
  more: [{ id: 'rewrite', redo: 'full', text: legacyFull }, { id: 'follow', q: '为什么', text: '追问回应' }] }];
T.ok('临时页写入旧格式', (await T.api(url, { method: 'PUT', body: JSON.stringify(legacy) })).ok);
// 第 2 页的文件名跟着页的键走，不是 page-0001.json（T.pageFile 找不到会给 null，两个 null 一比就成了假通过）：
// 改成向服务要存着的这一页，并先确认要到的确实是刚写进去的旧格式。
const storedAi = async () => (await T.apiJson(url)).ai;
const stored = await storedAi();
T.ok('（前提）存着的是刚写进去的旧格式', stored.length === 1 && stored[0].id === 'legacy' && !stored[0].tiers && stored[0].more.length === 2, stored);
await T.openPage(1);
await open();
await T.saved();
T.ok('打开旧卡片只读算档，磁盘未改写', same(await storedAi(), stored) && await current() === 'clear'
  && await js('document.querySelector("#acLonger").dataset.available === "true"'));
await click('full');
T.ok('原处会压字时收回圈号并提示', !(await item()).spread && await T.text('#toast') === '旁边放不下，收成了圈号 1，点圈号能看');
await T.saved();
const migrated = (await storedAi())[0];
T.ok('首次切档才存，旧段和追问在', await T.text('#acBody') === legacyFull && (await T.text('#acMore')).includes('追问回应')
  && same(migrated.more, legacy.ai[0].more) && migrated.tier === 'full' && migrated.tiers.full === legacyFull && requests === 2);

await T.stopServer();
T.ok('临时服务断开', await T.waitFor('!window.__ink.S.online', 40000));
await click('brief');
T.ok('缺档不进等待', !(await item()).ask && await T.text('#toast') === '连不上电脑，暂时写不了「简短」；已有的档仍可切换');
await click('clear');
T.ok('离线已有档仍可读', await T.text('#acBody') === '旧回答' && requests === 2);
await T.finish();
