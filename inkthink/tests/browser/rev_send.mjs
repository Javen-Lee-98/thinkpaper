// 文档换版以后，平板交稿、快照、报位置、「再短点」、几页一起交都带上这一页是第几版时取的（gen）：服务据此把旧键换成新版的键，
// 交的是用户写字的那一页（B），不是新版里排在原来那个位置上的别的页（A）（2026-12-20 C19 / V2，《产品定义》176–177）。
// 这里让平板收不到「已更新」（把 /api/events 回话里的 updated 拿掉），平板手上还是旧版的键和 gen：
//   1. 准备：导入 A B C，B 上写红笔、交一次、AI 回一条长回答；C 上也写字
//   2. 原文件在最前面加一页 X（X A B C），平板不知道
//   3. 报位置（/api/where）带着 gen；AI 写到「平板当前那一页」落在 B（新版第 3 页），A 没有
//   4. AI 要快照：平板交的快照带 gen，AI 拿到的是 B 的原文
//   5. 平板交这一页（send）：请求带 gen，交给 AI 的是 B 的原文、交稿记录的键是 B 的新键
//   6. 再换一次版（Y X A B C）：卡片上点「简短」（redo）带 gen，服务找到 B 上那条回答
//   7. 再换一次版（Z Y X A B C）：几页一起交（send-all）带 gen，眼前这一页的键按它换
//   8. 空白本子（草稿本）交稿不带 gen
// 只在无头 Chrome / Edge 和合成输入上验过，没在 iPad 上试过。
// 跑法：node tests/run_browser.mjs <临时目录> --files rev_send.mjs；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'rev-send', open: false });
const js = T.evalJS;
const SRC = join(T.ROOT, 'src'), PDF = join(SRC, '例会.pdf');
mkdirSync(SRC, { recursive: true });
const TITLE = { A: 'Intro: weekend trip planner', B: 'Method: simple travel budget', C: 'Result: total cost 300 yuan',
  X: 'Agenda for today and tomorrow', Y: 'Questions from the last meeting', Z: 'Appendix with the extra tables' };
const makePdf = (letters) => execFileSync(PY, ['-c', `import pymupdf as fitz,sys,json
doc=fitz.open()
for t in json.loads(sys.argv[2]):
    p=doc.new_page(width=1000,height=562.5); p.insert_text((60,120),t,fontsize=40)
doc.save(sys.argv[1])`, PDF, JSON.stringify(letters.split('').map((k) => TITLE[k]))]);
const NB = 'book:例会.pdf';
const importPdf = async (letters) => { makePdf(letters); return T.post('/bridge/import', { sid: 'S1', path: PDF }); };
const sameText = (sub, k) => Boolean(sub) && sub.text.includes(TITLE[k]);

// 平板收不到「已更新」：/api/events 的回话里把 updated、undone 拿掉（别的事件照常到）
let dropUpdated = false;
T.onCdp('Fetch.requestPaused', async (p) => {
  const id = p.requestId;
  if (p.responseStatusCode !== undefined && /\/api\/events\?/.test(p.request.url) && dropUpdated) {
    try {
      const r = await T.cdp('Fetch.getResponseBody', { requestId: id });
      const d = JSON.parse(r.base64Encoded ? Buffer.from(r.body, 'base64').toString('utf8') : r.body);
      d.events = (d.events || []).filter((e) => e.type !== 'updated' && e.type !== 'undone');
      const headers = (p.responseHeaders || []).filter((h) => !/^content-length$/i.test(h.name));
      await T.cdp('Fetch.fulfillRequest', { requestId: id, responseCode: p.responseStatusCode, responseHeaders: headers,
        body: Buffer.from(JSON.stringify(d), 'utf8').toString('base64') });
    } catch (e) { T.cdp('Fetch.continueRequest', { requestId: id }).catch(() => {}); }
    return;
  }
  T.cdp('Fetch.continueRequest', { requestId: id }).catch(() => {});
});
// 页面里记下发往这几个接口的请求体里的 key、gen（交稿的请求体带图，只记这几项）
const LOG = `(() => { if (window.__reqs) return 1; window.__reqs = []; const f = window.fetch;
  window.fetch = (u, o) => { const s = String(u), m = /\\/api\\/(send-all|send|snapshot|redo|where)(?![\\w-])/.exec(s);
    if (m) { let b = null; try { b = o && typeof o.body === 'string' ? JSON.parse(o.body) : null; } catch (e) { /* 不是 JSON */ }
      window.__reqs.push({ p: m[1], nb: b && b.nb, key: b && b.key, gen: b && b.gen, has: Boolean(b) && Object.prototype.hasOwnProperty.call(b, 'gen'), skip: b && b.skip_keys }); }
    return f(u, o); }; return 1; })()`;
const reqs = (p) => js(`window.__reqs.filter((r) => r.p === ${JSON.stringify(p)})`);
const lastReq = async (p) => (await reqs(p)).at(-1) || null;
const clearReqs = () => js(`(window.__reqs.length = 0, 1)`);
const genNow = () => js(`window.__ink.S.nb.gen`);

// ---- 1. 准备
const imp = await importPdf('ABC');
T.ok('准备：导入成一本 3 页的书', imp.ok && imp.id === NB && imp.pages === 3, imp);
await T.go();
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/events*', requestStage: 'Response' }] });
await js(LOG);
await T.openNotebook(NB, 2);
if (await js('window.__ink.S.flow')) { await js('window.__ink.toggleFlow()'); await T.sleep(600); } // 单页：只看眼前这一页
await T.pen(T.line(200, 420, 260)); // C 上写一笔（几页一起交时有它）
await T.openNotebook(NB, 1);
await T.tool('red');
await T.pen(T.line(200, 300, 260));
await T.tool('pen');
T.ok('准备：B、C 上的字都存好了', await T.saved(12000), await js('window.__ink.S.saveState'));
await js('window.__ink.send()');
const sub0 = await T.waitSub('S1', 60);
T.ok('准备：B 交了一次（没换版：交的是 B）', sameText(sub0, 'B') && T.metaOf(sub0).page_key === 'p0001', sub0 && T.metaOf(sub0).page_key);
const LONG = Array.from({ length: 12 }, (_, k) => `第 ${k + 1} 句：预算要分开记。`).join('\n');
await T.post('/bridge/reply', { sid: 'S1', submission: sub0.id, items: [{ type: 'write', anchor: 'g1', q: '预算怎么记？', text: LONG }] });
T.ok('准备：B 上落了一条长回答', await T.waitFor(`window.__ink.S.page.ai.some((a) => a.type === 'write')`, 15000));
const ansId = await js(`window.__ink.S.page.ai.find((a) => a.type === 'write').id`);
await T.tool('red');
await T.pen(T.line(200, 380, 260)); // B 上再写一笔：下面交这一页时有新的
await T.tool('pen');
T.ok('准备：都存好了', await T.saved(12000));
const sb = await lastReq('send');
T.ok('没换版时交稿也带 gen（这本还没更新过：0）和键', sb && sb.key === 'p0001' && sb.gen === 0, sb);

// ---- 2. 换版：X A B C，平板收不到「已更新」
dropUpdated = true;
await T.hello(); // 正挂着的那次取事件先回来，下一次的回话就会被拿掉 updated
await T.sleep(1500);
const up1 = await importPdf('XABC');
T.ok('原地更新成 X A B C', up1.ok && up1.pages === 4, up1);
await T.sleep(2500);
T.ok('平板不知道（还是 gen 0、3 页，停在第 2 页）', (await genNow()) === 0 && (await js('window.__ink.S.nb.pages')) === 3 && (await js('window.__ink.S.idx')) === 1);

// ---- 3. 报位置：打开 B 时平板报的位置带 gen；AI 写到「平板当前那一页」落在 B
// （不在这里翻页：单页翻页按页码从电脑取，取来的是新版的页，平板就知道换版了）
const wh = await lastReq('where');
T.ok('报位置带着键和 gen（旧版的：p0001、0）', wh && wh.key === 'p0001' && wh.gen === 0, wh);
const MARK = '写到平板当前那一页';
const rw = await T.post('/bridge/reply', { sid: 'S1', items: [{ type: 'note', box: [600, 300, 800, 340], text: MARK }] });
T.ok('AI 写到平板当前那一页：写上了', rw.ok, rw);
// 写回的先排在那一页待落下的队里（平板打开那一页时取）：按新版的键看 A（p0001）、B（p0002）的队
const queued = async (i, key) => (await T.apiJson(`/api/pending?nb=${encodeURIComponent(NB)}&i=${i}&key=${key}`)).some((e) => (e.items || []).some((it) => it.text === MARK));
const [qa, qb] = [await queued(1, 'p0001'), await queued(2, 'p0002')];
T.ok('落在 B（新版第 3 页），A（新版第 2 页）上没有', qb && !qa, [qa, qb]);

// ---- 4. 快照：AI 要平板当前这一页，平板交的快照带 gen，AI 拿到的是 B
await clearReqs();
const snap = await T.post('/bridge/snapshot', { sid: 'S1' });
const sr = await lastReq('snapshot');
T.ok('快照的请求带着键和 gen', sr && sr.key === 'p0001' && sr.gen === 0, sr);
T.ok('AI 拿到的快照是 B 的原文，不是 A 的', typeof snap.text === 'string' && snap.text.includes(TITLE.B) && !snap.text.includes(TITLE.A), (snap.text || snap.error || '').slice(0, 300));

// ---- 5. 交这一页
await clearReqs();
await js('window.__ink.send()');
const sub1 = await T.waitSub('S1', 60);
const s1 = await lastReq('send');
T.ok('交这一页的请求带着键和 gen（p0001、0）', s1 && s1.key === 'p0001' && s1.gen === 0, s1);
T.ok('交给 AI 的是 B 的原文，交稿记录的键是 B 的新键 p0002', sameText(sub1, 'B') && !sameText(sub1, 'A') && T.metaOf(sub1).page_key === 'p0002',
  sub1 && [T.metaOf(sub1).page_key, sub1.text.slice(0, 200)]);
// 交过以后平板存这一页，存页的回话里知道换了版，整本重新打开，还在 B 上
T.ok('交过以后平板知道了换版，整本重新打开，还在 B（第 3 页）', await T.waitFor(`window.__ink.S.nb.gen === 1 && window.__ink.S.idx === 2 && window.__ink.S.page`, 15000),
  await js(`[window.__ink.S.nb.gen, window.__ink.S.idx]`));

// ---- 6. 再换一次版：Y X A B C；卡片上点「简短」
const up2 = await importPdf('YXABC');
T.ok('原地更新成 Y X A B C', up2.ok && up2.pages === 5, up2);
await T.sleep(2500);
T.ok('平板不知道（还是 gen 1）', (await genNow()) === 1);
await clearReqs();
await js(`(window.__ink.openCard(window.__ink.S.page.ai.find((a) => a.id === ${JSON.stringify(ansId)})), 1)`);
await T.sleep(400);
const tapped = await T.tap('#acTiers [data-want="brief"]');
const sub2 = await T.waitSub('S1', 60);
const rr = await lastReq('redo');
T.ok('点「简短」的请求带着键和 gen（p0002、1）', tapped && rr && rr.key === 'p0002' && rr.gen === 1, rr);
T.ok('服务找到了 B 上那条回答，交了重写（记录的键是 B 在新版里的 p0003）', Boolean(sub2) && T.metaOf(sub2).kind === 'redo' && T.metaOf(sub2).page_key === 'p0003',
  sub2 && T.metaOf(sub2));
T.ok('平板知道了换版，整本重新打开，还在 B（第 4 页）', await T.waitFor(`window.__ink.S.nb.gen === 2 && window.__ink.S.idx === 3 && window.__ink.S.page`, 15000),
  await js(`[window.__ink.S.nb.gen, window.__ink.S.idx]`));
await js(`window.__ink.closeCard()`);

// ---- 7. 再换一次版：Z Y X A B C；几页一起交（C 上有新写的）
await T.sleep(800);
const up3 = await importPdf('ZYXABC');
T.ok('原地更新成 Z Y X A B C', up3.ok && up3.pages === 6, up3);
await T.sleep(2500);
T.ok('平板不知道（还是 gen 2）', (await genNow()) === 2);
await clearReqs();
await js('window.__ink.sendAll(true)');
const sub3 = await T.waitSub('S1', 60);
const sa = await lastReq('send-all');
T.ok('几页一起交的请求带着眼前这一页的键和 gen（p0003、2）', sa && sa.key === 'p0003' && sa.gen === 2, sa);
const m3 = sub3 && T.metaOf(sub3);
const keys3 = m3 ? Object.values(m3.pages || {}).map((p) => p.key) : [];
// 眼前这一页 B（新版的 p0004）不是空的，照 12-16 D 的规矩一定带上；C 有新写的；A（p0003）不带（独立审查第 5 条后收紧）
T.ok('几页一起交：交了眼前的 B（p0004）和 C（p0005），没交 A（p0003）', Boolean(m3) && m3.kind === 'scan' && keys3.join() === 'p0004,p0005', keys3);

// ---- 8. 空白本子：交稿不带 gen
await T.openNotebook('scratch', 0);
await T.pen(T.line(200, 300, 260));
await T.saved();
await clearReqs();
await js('window.__ink.send()');
const sub4 = await T.waitSub('S1', 60);
const s4 = await lastReq('send'), w4 = (await reqs('where')).at(-1);
T.ok('草稿本交稿：带键、不带 gen', Boolean(sub4) && s4 && s4.nb === 'scratch' && !s4.has, s4);
const w0 = (await js(`window.__reqs`)).length;
await js(`window.__ink.openPage(0)`);
await T.sleep(1000);
const w5 = (await reqs('where')).at(-1);
T.ok('草稿本报位置不带 gen', w5 && w5.nb === 'scratch' && !w5.has, [w0, w4, w5]);

T.ok('页面没有报错', !T.errors.length, T.errors);
await T.finish();
