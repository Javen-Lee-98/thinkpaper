// 用临时本子里已有的两张卡片起步。一张有交过的红字，一张没有问题。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'answer-full2', pages: 2, open: false });
const state = (expr) => T.evalJS(`(() => { const S = window.__ink.S; return ${expr}; })()`);
const wait = (expr) => T.waitFor(`(() => { const S = window.__ink.S; return ${expr}; })()`, 10000);
const post = (url, body) => T.apiJson(url, { method: 'POST', body: JSON.stringify(body) });
const pageUrl = (nb, i) => '/api/page?nb=' + encodeURIComponent(nb) + '&i=' + i;
const put = async (nb, i, data) => {
  const res = await T.api(pageUrl(nb, i), { method: 'PUT', body: JSON.stringify(data) });
  T.ok('存好测试页', res.ok);
};
const question = '这里为什么要先换算单位？'.repeat(15);
const author = { sid: 'S1', cwd: T.SP, label: 'idea' };
const orig = { id: 'fruit', type: 'write', seen: true, n: 1, at: [240, 340], q: question, author,
  text: ['先记下重量。', '统一单位。', '核对原数。', '两次结果相加。', '最后算一遍。', '$$\\frac{2+4}{2}=3$$', '后面还有一段。'].join('\n'),
  marks: [{ id: 'old-red', req: 'older-round', blk: 'a', t0: 100, w: 2, c: 'r', pts: [[30, 16, 0.5, 0], [60, 18, 0.5, 50]] }] };
const other = { id: 'other', type: 'write', seen: true, n: 2, at: [560, 340], q: '', author,
  text: '这是一段会自然折很多行的文字。'.repeat(30) };
await put('scratch', 0, { v: 1, strokes: [], reads: [], ai: [orig, other] });
const place = (id) => post('/api/answer/full', { nb: 'scratch', key: 'p0000', id });
const dest = await place(orig.id), spare = await place(other.id);
T.ok('两张卡片各放到同一本里的不同页', dest.nb === spare.nb && dest.key !== spare.key);
const full = "S.page.ai.find(a => a.full)";
const card = "S.page.ai.find(a => a.id === 'fruit')";
const tapBadge = async (a) => {
  await T.tapAt(...await T.screenOf(...a.at));
  T.ok('点到原圈号', await wait(`S.card?.id === ${JSON.stringify(a.id)}`));
};
const reply = async (sub, items) => {
  const res = await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items });
  T.ok('收下这一批回写', res.ok && res.count === items.length);
};

await T.go();
await tapBadge(orig);
T.ok('公式在摘要第六行，连同公式的底边完整可见', await T.evalJS(`(() => {
  const body = document.querySelector('#acBody'), rows = [...body.children].filter(e => e.getClientRects().length);
  const tex = rows.at(-1)?.querySelector('.katex');
  return rows.length === 6 && tex && tex.getBoundingClientRect().bottom <= body.getBoundingClientRect().bottom + 0.5
    && !body.textContent.includes('后面还有');
})()`));
await T.tap('#acFull');
T.ok('全文和题头都已画好', await wait(`S.nb.id === ${JSON.stringify(dest.nb)} && ${full}?.spread && document.querySelector('.full-question')`));
T.ok('问题用灰字，超过两行省略，与第一行蓝字有空隙', await T.evalJS(`(() => {
  const label = document.querySelector('#aiRoot .full-question'), rows = [...label.querySelectorAll('text')];
  const first = document.querySelector('#aiRoot .ai-open > text'), page = document.querySelector('#aiRoot').getBoundingClientRect();
  const said = rows.map(r => r.textContent).join('');
  return rows.length === 2 && said.startsWith(${JSON.stringify('问：' + question.slice(0, 24))}) && said.endsWith('…')
    && said.length < ${JSON.stringify(question)}.length && getComputedStyle(rows[0]).fill === 'rgb(138, 133, 123)'
    && !document.querySelector('#aiRoot foreignObject')
    && rows.every(r => r.getBoundingClientRect().right <= document.documentElement.clientWidth)
    && label.getBoundingClientRect().bottom < first.getBoundingClientRect().top;
})()`));
await T.shot('1-full-question.png');
const spread = await state(full + '.spread'), row = spread.rows[3];
await T.tool('red');
await T.pen(T.line(spread.x + 4, spread.y + row.y + 12, 40));
await T.tap('#check');
const review = await T.waitSub('S1');
T.ok('交稿仍引红笔压着的正文行', review?.text.includes('写在蓝字批注「' + row.t + '」上'));
const words = [{ type: 'write', anchor: 'g1', q: '哪一步？', text: '先称重。' },
  { type: 'note', anchor: 'g1', text: '再相加。' }, { type: 'read', anchor: 'g1', text: '然后呢？' }];
await T.evalJS(`(() => {
  const toast = document.querySelector('#toast');
  window.otherPageToasts = [];
  new MutationObserver(() => { if (!toast.hidden && toast.textContent.includes('别的页')) window.otherPageToasts.push(toast.textContent); })
    .observe(toast, { childList: true, subtree: true, characterData: true });
})()`);
await reply(review, words);
T.ok('全文页照常收到回答、短批注和读法', await wait(`S.page.ai.some(a => a.type === 'write' && a.text === '先称重。')
  && S.page.ai.some(a => a.type === 'note' && a.text === '再相加。') && S.page.reads.some(r => r.text === '然后呢？')`));
T.ok('抄件没在原本的页码记新回答', !(await T.apiJson('/api/notebook?nb=scratch')).pageInfo[0].newAns);
T.ok('留在全文页时也没有跳到别页的提示', await T.evalJS('window.otherPageToasts.length === 0'));
await T.openNotebook('scratch', 1);
T.ok('打开原本另一页，页码旁没有记号', !await T.visible('#chipNew') && !await T.visible('#barNew'));
await T.openPage(0);
T.ok('原回答添了两段，圈号重新实心', await wait(`${card}.more?.length === 2 && !${card}.seen
  && document.querySelector('#aiRoot .badge[data-id="fruit"]:not(.seen) circle')`));
await tapBadge(orig);
const segments = () => T.evalJS(`[...document.querySelectorAll('#acMore .ac-seg')].map(e =>
  [e.querySelector('.ac-mq').textContent, e.querySelector('.ac-mbody').textContent])`);
T.ok('两段各有出处、对应红字和原话', JSON.stringify(await segments()) === JSON.stringify([
  ['全文页上的红字：哪一步？', '先称重。'], ['全文页上的红字：然后呢？', '再相加。']]));
T.ok('交过的原卡片红字仍等着回复', await state(`${card}.marks[0].req === 'older-round' && ${card}.more.every(m => m.on.length === 0)`));
await T.shot('2-echo-card.png');
T.ok('卡片存好', await T.saved());
await T.reload();
T.ok('刷新还能找到两段及全文页的键', await state(`${card}.more.length === 2 && ${card}.more.every(m =>
  m.echo.nb === ${JSON.stringify(dest.nb)} && m.echo.key === ${JSON.stringify(dest.key)})`));

// 正开着原页时重发，另加一句新话作凭据：新话到了，这批抄件就取过了。
await reply(review, [words[1], words[0], words[2], { type: 'note', text: '没有对应红字。' }]);
T.ok('原页当场落下，新话只添一段，前两段仍各一份', await wait(`${card}.more.at(-1).text === '没有对应红字。'`)
  && await state(`${card}.more.length === 3 && !${card}.seen`));
await tapBadge(orig);
T.ok('没有读法时只写出处', (await segments()).at(-1)[0] === '在全文页上');
await T.tool('pen');
await T.pen(T.line(100, 820, 70));
await T.tap('#check');
const fromOrigin = await T.waitSub('S1'), meta = fromOrigin && T.metaOf(fromOrigin);
T.ok('原页再交时带着抄来的问答和仍待回应的原卡片红字', fromOrigin?.text.includes('先称重。')
  && fromOrigin.text.includes('然后呢？') && fromOrigin.text.includes('再相加。')
  && meta.cards?.some(c => c.id === orig.id && c.marks.includes('old-red')));
await T.openPage(1);
await T.openPage(0);
await tapBadge(other);
T.ok('一段长文字自然折行时，摘要高度正好六整行', await T.evalJS(`(() => {
  const b = document.querySelector('#acBody'), line = b.firstElementChild;
  return Math.abs(b.offsetHeight - 6 * parseFloat(getComputedStyle(line).lineHeight)) <= 1;
})()`));
await T.tap('#acFull');
T.ok('空问题不画标题，正文仍从原高度起', await wait(`${full}?.origin.id === 'other' && ${full}.spread.y === 100`)
  && await T.count('.full-question') === 0);
await T.tool('red');
await T.pen(T.line(35, 112, 40));
await T.tap('#check');
const spareReview = await T.waitSub('S1');
await T.openNotebook('scratch', 0);
await T.tool('eraser');
await T.pen(T.line(orig.at[0] - 2, orig.at[1], 4, 3));
T.ok('原圈号确已擦掉', await wait(`${card}.erasedAt > 0`));
await T.openNotebook(dest.nb, 0);
await reply(review, [{ type: 'write', text: '擦掉以后才到。' }]);
T.ok('擦去原回答后全文页仍照收', await wait("S.page.ai.some(a => a.text === '擦掉以后才到。')") && await T.saved());
await reply(spareReview, [{ type: 'read', anchor: 'g1', text: '用什么单位？' }, { type: 'note', anchor: 'g1', text: '另一张卡片还在。' }]);
await T.openNotebook('scratch', 0);
T.ok('两份抄件都已取走，擦掉的回答没有新圈号，同页另一张卡片收到了', await wait(
  "S.page.ai.find(a => a.id === 'other').more?.some(m => m.text === '另一张卡片还在。')") &&
  await state(`S.page.ai.filter(a => a.type === 'write' && !a.erasedAt).length === 1 && ${card}.more.length === 3`));

// 原条目整个不在了，连圈号也被另一条用了。等同批取队列时的另一份抄件落下，再数这一页。
await T.openNotebook(dest.nb, 0);
const reused = await T.apiJson(pageUrl('scratch', 0));
reused.ai = reused.ai.filter(a => a.id === other.id);
reused.ai[0].n = orig.n;
await put('scratch', 0, reused);
await reply(review, [{ type: 'note', text: '圈号相同也不接。' }]);
await reply(spareReview, [{ type: 'note', text: '按回答编号仍能找到。' }]);
T.ok('原页暂时找不到回答，全文页照样收到', await wait("S.page.ai.some(a => a.text === '圈号相同也不接。')") && await T.saved());
await T.openNotebook('scratch', 0);
T.ok('只按原回答编号接，圈号相同的另一条不会错收', await wait("S.page.ai[0].more?.at(-1).text === '按回答编号仍能找到。'")
  && await state("S.page.ai.length === 1 && S.page.ai[0].more.length === 2"));

// 用已经排好的正文模拟旧页。打开前后核对磁盘里的页面（含版本号），不能因为显示题头而存一次。
const oldUrl = pageUrl(dest.nb, 0);
for (const [top, ink, show] of [[38, false, false], [100, true, false], [100, false, true]]) {
  const data = await T.apiJson(oldUrl);
  data.ai = data.ai.filter(a => a.full);
  data.strokes = ink ? [{ id: 'margin', t0: 100, w: 2, pts: [[40, 24, 0.5, 0], [40, 90, 0.5, 50]] }] : [];
  delete data.ai[0].spread.questionH;
  data.ai[0].spread.y = top;
  await put(dest.nb, 0, data);
  const before = await T.apiJson(oldUrl);
  await T.openNotebook(dest.nb, 0);
  T.ok('旧正文留在原位，题头只在放得下时出现', await wait(`${full}?.spread.y === ${top}`)
    && await T.visible('.full-question') === show);
  await T.openNotebook('scratch', 0);
  T.ok('打开旧页没有改存着的数据', JSON.stringify(before) === JSON.stringify(await T.apiJson(oldUrl)));
}
await T.go('&lang=en');
await T.openNotebook(dest.nb, 0);
T.ok('英文题头保留原问题', (await T.text('.full-question')).startsWith('Q: ' + question.slice(0, 24)));
await T.openNotebook('scratch', 0);
await T.tool('pen');
await tapBadge(other);
const english = await segments();
T.ok('英文卡片的两种抬头保留原话', english[0][0] === 'Your red note on the full page: 用什么单位？' && english[1][0] === 'On the full page');
await T.finish();
