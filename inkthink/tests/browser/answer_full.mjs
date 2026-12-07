// 只用测试服务的本子和对话。实际点圈号、卡片按钮、返回和 AI，用笔写在全文的行上。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'answer-full' });
const state = (expr) => T.evalJS(`(() => { const S = window.__ink.S; return ${expr}; })()`);
const wait = (expr) => T.waitFor(`(() => { const S = window.__ink.S; return ${expr}; })()`, 10000);
const post = (path, body) => T.apiJson(path, { method: 'POST', body: JSON.stringify(body) });
const info = (nb) => T.apiJson('/api/notebook?nb=' + encodeURIComponent(nb));
const boards = async () => (await T.apiJson('/api/notebooks')).filter((b) => b.id.startsWith('board:'));
const full = () => state('S.page.ai.find(a => a.full)');
const shortLines = Array.from({ length: 54 }, (_, k) => `记录第 ${k + 1} 行`);
shortLines[2] = '$$y = kx$$';
const short = shortLines.join('\n'), long = Array.from({ length: 152 }, (_, k) => `长回答的第 ${k + 1} 行`).join('\n');
const question = '这个量怎么求？';
let requests = 0;
await T.cdp('Network.enable');
T.onCdp('Network.requestWillBeSent', (p) => {
  if (new URL(p.request.url).pathname === '/api/answer/full') requests++;
});

async function tapBadge(id) {
  const a = await state(`S.page.ai.find(a => a.id === ${JSON.stringify(id)})`);
  const [x, y] = await T.screenOf(...a.at);
  await T.tapAt(x, y);
  T.ok('点开原处的圈号', await wait(`S.card?.id === ${JSON.stringify(id)}`));
}
const back = async () => {
  const button = await T.visible('#chipBackFull') ? '#chipBackFull' : '#barBackFull';
  T.ok('返回按钮写明原本和原页', (await T.text(button)).includes('回到《草稿本》第 1 页'));
  await T.tap(button);
  T.ok('返回原来那一页', await wait("S.nb.id === 'scratch' && S.idx === 0 && S.page"));
};
const answer = async (sub, text, q) => {
  const res = await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items: [{ type: 'write', fold: true, anchor: 'g1', text, q }] });
  T.ok('服务收下回答', res.ok && res.count === 1, res.count);
};

await T.tool('red');
await T.pen(T.line(220, 350, 160));
await T.tap('#check');
const sub = await T.waitSub('S1');
await answer(sub, short, question);
T.ok('较短的回答落在原页', await wait('S.page.ai.some(a => a.type === "write")'));
await T.saved();
const a = await state("S.page.ai.find(a => a.type === 'write')");
T.ok('较短的不自动放', !a.moved && requests === 0 && (await boards()).length === 0);
await tapBadge(a.id);
T.ok('卡片有手动入口，点按范围至少 44', await T.visible('#acFull') && (await T.text('#acFull')) === '放到推送本子'
  && await T.evalJS("document.querySelector('#acFull').getBoundingClientRect().height >= 44"));
await T.tap('#acFull');
T.ok('点了翻到新页，蓝字落下', await wait("S.nb.kind === 'board' && S.page?.ai.some(a => a.full && a.spread)"));
const board = await state('S.nb.id'), item = await full(), spread = item.spread;
const book = await info(board), dest = { nb: board, key: book.pageInfo[0].key };
T.ok('进了写回答的对话所在的推送本子，只有一页', book.title === '推送 · idea' && book.pages === 1 && book.pageInfo[0].push.sid === 'S1');
// 只数正文的行（直接挂在这一条下面的）：顶上那句灰色的「问：……」在自己的一组里，不算蓝字（2026-11-19 第二步加的）
const textSel = `#aiRoot g.ai-open[data-id="${item.id}"] > text`;
const blue = await T.evalJS(`[...document.querySelectorAll(${JSON.stringify(textSel)})].map(e => [e.textContent, getComputedStyle(e).fill])`);
T.ok('蓝字显示到最后一行，公式在公式层', item.text === short && blue.length === shortLines.length - 1
  && blue.at(-1)[0] === shortLines.at(-1) && blue[0][1] === 'rgb(47, 95, 174)' && await T.count(`#tex .tx[data-id="${item.id}"] .katex`) === 1);
T.ok('纸加高后末行在页内', await state('S.page.h > S.baseH && S.page.h <= S.pageH')
  && spread.y + spread.rows.at(-1).y + spread.rows.at(-1).h <= await state('S.page.h'));
await T.shot('1-full-page.png');
await T.saved();
await T.reload();
T.ok('刷新保留全文和返回按钮', (await full()).id === item.id && await T.visible('#chipBackFull'));
await back();
await tapBadge(a.id);
T.ok('原卡片只有开头和全文入口，保留重写', (await T.text('#acBody')).includes(shortLines[0]) && !(await T.text('#acBody')).includes(shortLines[6])
  && (await T.text('#acFull')) === '去看全文' && !(await T.visible('#acSpread')) && await T.visible('#acShorter') && await T.visible('#acLonger'));
await T.shot('2-origin-card.png');
await T.tap('#acTiers [data-want="brief"]');
const rewrite = await T.waitSub('S1');
T.ok('摘要上的简短发回作者', rewrite?.text.includes('简短'));
await T.post('/bridge/reply', { sid: 'S1', submission: rewrite.id, items: [{ type: 'write', text: '只保留结论。' }] });
T.ok('重写接到原卡片，圈号仍在', await wait(`S.page.ai.find(a => a.id === ${JSON.stringify(a.id)})?.tiers?.brief === '只保留结论。'`)
  && (await T.text('#acBody')) === '只保留结论。' && !(await T.text('#acMore')).includes('只保留结论。') && !await T.visible('#acSpread'));
await T.tap('#acFull');
T.ok('去看全文仍是同一页', await wait(`S.nb.id === ${JSON.stringify(board)} && S.page?.ai.some(a => a.id === ${JSON.stringify(item.id)})`));
const repeat = await post('/api/answer/full', { nb: 'scratch', key: 'p0000', id: a.id });
T.ok('重复请求不加第二页', repeat.key === dest.key && repeat.nb === board && (await info(board)).pages === 1);

const row = spread.rows[5], x = spread.x + 4, y = spread.y + row.y + 12;
await T.tool('pen');
await T.pen(T.line(x, y, 35));
T.ok('黑笔写到蓝字上，全文仍摊着', Boolean((await full()).spread) && await T.strokes() === 1 && !await T.visible('#answerCard'));
await T.tool('red');
await T.pen(T.line(x, y + 4, 40));
await T.shot('3-red-on-full.png');
await T.post('/bridge/hello', { sid: '另一对话', cwd: T.ROOT, label: '其他' });
await T.tap('#check');
const review = await T.waitSub('S1');
T.ok('点 AI 发回作者，说明原本、页、问题和批注', Boolean(review) && review.text.includes(`你自己对《草稿本》第 1 页「${question}」的回答全文，我在上面批注`));
T.ok('书写过程记着红笔压到哪行', Boolean(review) && review.text.includes(`写在蓝字批注「${row.t}」上`));
await back();
await answer(sub, long, '把各步列出来');
T.ok('长回答自动放过去，用户仍在原处', await wait(`S.nb.id === 'scratch' && S.page.ai.some(a => a.q === '把各步列出来' && a.moved?.nb === ${JSON.stringify(board)})`));
T.ok('自动和手动各一页，抽屉里也有这本', (await info(board)).pages === 2 && await wait(`S.nbList.some(n => n.id === ${JSON.stringify(board)})`));
await T.saved();
await T.reload();
await tapBadge(a.id);
await T.tap('#acClear');
await post('/api/page/delete', { nb: board, key: dest.key, i: 0 });
await T.tap('#acFull');
T.ok('删了全文页后，原卡片恢复全部文字', await wait(`!S.page.ai.find(a => a.id === ${JSON.stringify(a.id)}).moved`)
  && (await T.text('#acBody')).includes(shortLines.at(-1)) && await state(`S.page.ai.find(a => a.id === ${JSON.stringify(a.id)}).text === ${JSON.stringify(short)}`));
T.ok('找不到时说明原因', (await T.text('#toast')).includes('找不到全文页'));
await T.saved();
await T.openNotebook(board, 0);
await answer(sub, long, '本地的回答');
await post('/api/notebook/setting', { nb: 'scratch', key: 'local', value: true });
const count = requests;
await T.openNotebook('scratch', 0);
T.ok('本地本子取到设置前排队的长回答', await wait("S.page.ai.some(a => a.q === '本地的回答')"));
const local = await state("S.page.ai.find(a => a.q === '本地的回答')");
await tapBadge(local.id);
T.ok('本地卡片没有入口，也没请求自动建页', !(await T.visible('#acFull')) && !local.moved && requests === count && (await info(board)).pages === 1);
// 原页也能删。全文保留，返回只提示原因，仍停在全文页。
await T.openNotebook(board, 0);
await post('/api/notebook/addpage?nb=scratch', {});
await T.tap('#acClear');
await post('/api/page/delete', { nb: 'scratch', key: 'p0000', i: 0 });
await T.tap('#chipBackFull');
T.ok('原页删了，返回时有说明，仍能看全文', await T.waitFor("document.querySelector('#toast').textContent.includes('找不到原来那一页')")
  && await state('S.nb.kind === "board" && S.page.ai.some(a => a.full)'));
await T.go('&lang=en');
await T.openNotebook(board, 0);
T.ok('英文返回钮写明原本和原页', (await T.text('#chipBackFull')) === 'Back to “Scratchpad”, page 1');
await T.tap('#chipBackFull');
T.ok('英文界面说明原页不在了', await T.waitFor("document.querySelector('#toast').textContent.includes('Original page not found')"));
await T.finish();
