// 2026-12-14（「AI 那一边的话加英文版」审查 G、C）：
// 确认卡片上 AI 没写问题时服务给的缺省问话「这里写的是？」是界面的话：英文界面里换成英文；AI 写的问题照原文；中文界面照旧。
// 页面每次请求都带上这台平板选的语言（请求头 X-Lang）：另一台中文平板最后来等事件，英文这台交的页照样是英文。
// 跑法：node tests/browser/confirm_default_en.mjs [临时目录]；有一项不对退出码 1。
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'confirm-default-en', pages: 1, query: '&lang=en' });
const sid = 'S1';
const js = T.evalJS;
const round = "window.__ink.S.rounds.get('scratch')";
// 顶上卡片里还剩的中文（文字和 title / aria-label）；keep 里的是 AI 写的或用户起的名字，不算
const cardLeft = (keep) => js(`(() => { const CJK = /[\\u3400-\\u9fff]/, out = new Set(), card = document.querySelector('#qcard');
  const w = document.createTreeWalker(card, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    if (n.nodeType === 3) { if (CJK.test(n.nodeValue)) out.add(n.nodeValue.trim()); continue; }
    for (const a of ['title', 'aria-label', 'placeholder']) { const v = n.getAttribute(a); if (v && CJK.test(v)) out.add(a + '=' + v); }
  }
  return [...out]; })()`).then((xs) => xs.filter((x) => !keep.some((k) => x.includes(k))));

// 1. 英文这台交页；交之前另一台（中文）来等过事件：服务记着的「最近报来的」是中文
const sendHeaders = [];
await T.cdp('Network.enable');
T.onCdp('Network.requestWillBeSent', ({ request }) => { if (new URL(request.url).pathname === '/api/send') sendHeaders.push(request.headers); });
await T.pen(T.line(120, 260, 300));
await T.saved();
await T.apiJson('/api/events?since=0&wait=0&lang=zh');
await T.tap('#check');
T.ok('点 AI 交了一页', await T.waitFor(`Boolean(${round}?.id)`));
const sub = await T.waitSub(sid);
T.ok('英文这台交的页是英文（按交页的这台，不按最后来等事件的那台）', Boolean(sub) && sub.text.startsWith('[ThinkPaper]'), sub && sub.text.slice(0, 40));
const xl = sendHeaders.map((h) => h['X-Lang'] || h['x-lang']);
T.ok('交页的请求带着这台平板的语言（X-Lang: en）', xl.length > 0 && xl.every((v) => v === 'en'), sendHeaders);

// 2. 确认卡片：第一处 AI 没写问题（服务给缺省问话），第二处 AI 写了中文问题
const scan = await T.post('/bridge/scan', { sid, nb: 'scratch' });
const c1 = await T.post('/bridge/confirm', { sid, submission: scan.id, page: 1, questions: [{ anchor: 'g1' }, { anchor: 'g1', question: '这是几？' }] });
T.ok('问出去了', Boolean(c1.id), c1);
const asked = async () => {
  await T.waitFor(`window.__ink.S.qShown === ${JSON.stringify(c1.id)} && !document.querySelector('#qcard').hidden`);
  return js(`[...document.querySelectorAll('#qcBody .cq > .q')].map((e) => e.textContent)`);
};
let q = await asked();
T.ok('英文界面：缺省问话是英文，AI 写的问题照原文', JSON.stringify(q) === JSON.stringify(['1. What is written here?', '2. 这是几？']), q);
await T.shot('1-en-default-ask.png');
let left = await cardLeft(['这是几？']);
T.ok('英文界面：确认卡片上服务给的字（标题、页名、按钮）没有剩中文', left.length === 0, left);

// 3. 中文界面：照旧
await T.go('&lang=zh');
q = await asked();
T.ok('中文界面：缺省问话照旧是中文', JSON.stringify(q) === JSON.stringify(['1. 这里写的是？', '2. 这是几？']), q);
await T.tap('#confirmOk');
T.ok('答了确认卡片', await T.waitFor(`document.querySelector('#qcard').hidden`));

// 4. 英文界面里 ink_edit 问「覆盖还是另存」的卡片：服务给的字没有剩中文
await T.go('&lang=en');
const SRC = join(T.ROOT, 'docs'), MD = join(SRC, 'notes.md');
mkdirSync(SRC, { recursive: true });
writeFileSync(MD, '# Notes\n\n- one\n- two\n', 'utf8');
const imp = await T.post('/bridge/import', { sid, path: MD });
T.ok('导入了一份文档', Boolean(imp.ok), imp);
const ask = await T.post('/bridge/edit', { sid, path: MD });
T.ok('ink_edit 问出去了', Boolean(ask.ask), ask);
T.ok('平板顶上落下卡片', await T.waitFor(`window.__ink.S.qShown === ${JSON.stringify(ask.ask)} && !document.querySelector('#qcard').hidden`));
left = await cardLeft([]);
T.ok('英文界面：「覆盖还是另存」卡片上没有剩中文', left.length === 0, left);
await T.shot('2-en-edit-ask.png');

await T.finish();
