// 「出门也能用」排着的页，交出去时只交用户要交的（2026-12-16，A：Codex 审查 A1–A3）。开着「出门也能用」、断开（浏览器拦下平板的请求）时排队。查：
// 1. 排着只发圈中的（套索圈着点的「AI」），连回时人在别的本子上：不改成交整本新写的页，那一条留着、写「回原页核对后再发」，
//    不挡后面排着的；同一本里别的页几页一起交时不带这一页（skip_keys）。回到那一页点「再发一次」：照套索只交圈中的。
// 2. 圈中的笔连回时已经擦光了（人就在那一页上）：不发、不改成整页发，留着写「回原页核对后再发」。
// 3. 同一本排着 X、Y，X「不发了」，连回时人在别的本子上：Y 交出去，X 不跟着交（「先不带的页」）。
// 4. 服务回话里只带了一部分页（拦下 /api/send-all 的回话、去掉一页的键）：只撤确实带了的那几条，没带上的留着。
// 5. 点「AI」那一刻选了「只这一次」发给另一个对话：连回后发给它，不发给这本平时发往的那个；它不在了，那一条停住、写原因，不改发给别人。
// 6. 同上，连回时人就在那一页上（走「排着的正是眼前这一页」那条路）：排好后翻走再翻回来（眼前已经没选「只这一次」），照样发给它；
//    一直在那一页上的，交出去后眼前那个「只这一次」算用掉了。
// 只在 Chromium（Edge）上跑过，iPad 上的 Safari 没试。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --files offline_scope.mjs；有一项不对退出码 1。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-scope', https: true, pages: 3, sessions: [{ sid: 'S1', label: 'idea' }, { sid: 'S2', label: 'paper' }] });
const js = T.evalJS;
const idle = () => T.waitFor(`!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size`, 30000);
const bar = () => js(`(() => { const b = document.querySelector('#sendQ'); return b.hidden ? '' : document.querySelector('#sendQMsg').textContent; })()`);
const queued = () => js(`window.__ink.SENDQ.list.map((o) => o.key)`);
const ai = async () => { await T.tap('#check', 900); };
const subs = async (sid = 'S1') => { const out = []; for (;;) { const s = await T.poll(sid); if (!s) return out; out.push(s); } };
const keysOf = (s) => { const m = T.metaOf(s); return m.kind === 'scan' ? Object.values(m.pages || {}).map((p) => p.key) : [m.page_key]; };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const PARK = '回原页核对后再发';

const other = (await T.apiJson('/api/notebook/new', { method: 'POST', body: JSON.stringify({ title: '另一本' }) })).id;
for (const nb of ['scratch', other]) await T.api('/api/notebook/target', { method: 'POST', body: JSON.stringify({ nb, sid: 'S1' }) });
T.ok('页面归离线副本管、带着草稿本', await T.waitFor('navigator.serviceWorker.controller', 15000) && await T.waitFor('window.__ink.CARRY.have.has("scratch")', 15000), null);
await T.openNotebook(other, 0);
await T.openNotebook('scratch', 0);
await idle();
const K = (await T.apiJson('/api/notebook?nb=scratch')).pageInfo.map((p) => String(p.key));

let blocking = false, trim = null; // trim：拦下 /api/send-all 的回话时从 keys 里去掉的那一页的键（第 4 项）
T.onCdp('Fetch.requestPaused', async (p) => {
  try {
    if (p.responseStatusCode !== undefined) { // 回话这一段：只有 /api/send-all 走到这里
      if (!trim) { await T.cdp('Fetch.continueRequest', { requestId: p.requestId }); return; }
      const raw = await T.cdp('Fetch.getResponseBody', { requestId: p.requestId });
      const res = JSON.parse(raw.base64Encoded ? Buffer.from(raw.body, 'base64').toString('utf8') : raw.body);
      res.keys = (res.keys || []).filter((k) => k !== trim);
      trim = null;
      await T.cdp('Fetch.fulfillRequest', { requestId: p.requestId, responseCode: p.responseStatusCode, responseHeaders: p.responseHeaders,
        body: Buffer.from(JSON.stringify(res), 'utf8').toString('base64') });
      return;
    }
    if (blocking) await T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'ConnectionFailed' });
    else await T.cdp('Fetch.continueRequest', { requestId: p.requestId });
  } catch (e) { /* 页面已经走了 */ }
});
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/*', requestStage: 'Request' }, { urlPattern: '*/api/send-all*', requestStage: 'Response' }] });
const offline = async (what) => { blocking = true; T.ok(`（断开了：${what}）`, await T.waitFor('!window.__ink.S.online', 40000), null); };
const online = () => { blocking = false; };
const lasso = async (pts) => { await T.tool('lasso'); await T.pen(pts); }; // 圈着点「AI」，点完再换回笔（换工具会把圈中的放掉）

// ================= 1. 排着只发圈中的，连回时人在别的本子上
await T.openNotebook('scratch', 0);
await offline('1');
await T.pen(T.line(120, 200, 200));
await T.pen(T.line(120, 700, 200));
const ids1 = await js('window.__ink.S.page.strokes.map((s) => s.id)');
await T.tool('lasso');
await T.pen([[100, 170], [340, 170], [340, 230], [100, 230], [100, 170]]);
T.ok('（套索只圈中第一笔）', await js(`window.__ink.S.sel?.ids.join() === ${JSON.stringify(ids1[0])}`), await js('window.__ink.S.sel?.ids'));
await ai();
await T.tool('pen');
await T.openPage(1);
await T.pen(T.line(120, 300, 200));
await ai();
await T.openNotebook(other, 0);
await T.pen(T.line(120, 300, 200));
await ai();
T.ok('排着 3 项：草稿本第 1 页（圈中的）、第 2 页、另一本第 1 页', await T.waitFor(`window.__ink.SENDQ.list.length === 3`, 4000)
  && (await js(`window.__ink.SENDQ.list[0].entry`)) === 'sel', await queued());
online();
T.ok('连上后：后面两项交出去了，圈中的那一项留着', await T.waitFor(`window.__ink.SENDQ.list.length === 1`, 40000) && same(await queued(), [K[0]]), await queued());
T.ok('顶上那一条写「回原页核对后再发」，有「再发一次」', await T.waitFor(`document.querySelector('#sendQMsg').textContent === '《草稿本》第 1 页没发出去：${PARK}'`, 4000)
  && await T.visible('#sendQRetry'), await bar());
const got1 = await subs();
T.ok('交了两次：草稿本只有第 2 页（第 1 页没被整页带走），另一本第 1 页', got1.length === 2
  && got1.some((s) => T.metaOf(s).nb === 'scratch' && same(keysOf(s), [K[1]])) && got1.some((s) => T.metaOf(s).nb === other),
  got1.map((s) => [T.metaOf(s).nb, keysOf(s)]));
// 回到那一页点「再发一次」：照套索只交圈中的
await T.openNotebook('scratch', 0);
await T.tap('#sendQRetry', 900);
T.ok('回原页点「再发一次」：交出去了，队列空了', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 30000), await bar());
const s1 = await T.waitSub('S1'), m1 = s1 && T.metaOf(s1);
T.ok('交的是只发选中的：这一页、只圈中第一笔那一组', Boolean(m1) && m1.only === true && m1.page_key === K[0]
  && same((m1.groups || []).filter((g) => g.inSel).map((g) => g.n), [1]), m1 && [m1.only, m1.page_key, (m1.groups || []).map((g) => [g.id, g.inSel])]);

// ================= 2. 圈中的笔连回时已经擦光了（人就在那一页上）
await offline('2');
await T.pen(T.line(120, 1000, 200));
await lasso([[100, 970], [340, 970], [340, 1030], [100, 1030], [100, 970]]);
await ai();
await T.tool('pen');
T.ok('排着 1 项（圈中的）', await T.waitFor(`window.__ink.SENDQ.list.length === 1 && window.__ink.SENDQ.list[0].entry === 'sel'`, 4000), await queued());
await T.tool('eraser');
await T.pen(T.line(110, 1000, 220));
await T.tool('pen');
T.ok('（圈中的那一笔擦掉了）', await js(`window.__ink.S.page.strokes.filter((s) => !s.erasedAt).length`) === 2, null);
online();
T.ok('连上后：不发，留着写「回原页核对后再发」', await T.waitFor(`document.querySelector('#sendQMsg').textContent === '《草稿本》第 1 页没发出去：${PARK}'`, 40000)
  && (await queued()).length === 1, await bar());
await T.sleep(1500);
T.ok('没有交出去（也没改成整页交）', (await subs()).length === 0, null);
await T.tap('#sendQMore', 400);
await js(`document.querySelector('#sendQList li button').click()`);
T.ok('「不发了」：队列空了', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 4000), await queued());
await T.tap('#sendQMore', 300);

// ================= 3. 同一本排着 X、Y，X「不发了」，连回时人在别的本子上
await offline('3');
await T.openPage(2);
await T.pen(T.line(120, 400, 200));
await ai();
await T.openPage(1);
await T.pen(T.line(120, 500, 200));
await ai();
T.ok('排着第 3 页、第 2 页', await T.waitFor(`window.__ink.SENDQ.list.length === 2`, 4000), await queued());
await T.tap('#sendQMore', 400);
await js(`[...document.querySelectorAll('#sendQList li')].find((li) => li.textContent.includes('第 3 页')).querySelector('button').click()`);
T.ok('第 3 页「不发了」：剩第 2 页', await T.waitFor(`window.__ink.SENDQ.list.length === 1`, 4000) && same(await queued(), [K[1]]), await queued());
await T.tap('#sendQMore', 300);
await T.openNotebook(other, 0);
online();
T.ok('连上后第 2 页交出去了', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 40000), await bar());
const s3 = await T.waitSub('S1');
T.ok('只交了第 2 页，「不发了」的第 3 页没跟着交', Boolean(s3) && same(keysOf(s3), [K[1]]), s3 && keysOf(s3));
T.ok('第 3 页还算新写的', (await T.apiJson('/api/new-pages?nb=scratch')).keys.includes(K[2]), null);

// ================= 4. 服务回话里只带了一部分页：只撤确实带了的那几条
await T.openNotebook('scratch', 0);
await offline('4');
await T.pen(T.line(120, 1200, 200));
await ai();
await T.openPage(1);
await T.pen(T.line(120, 800, 200));
await ai();
T.ok('排着第 1 页、第 2 页', await T.waitFor(`window.__ink.SENDQ.list.length === 2`, 4000), await queued());
await T.openNotebook(other, 0);
trim = K[1];
online();
T.ok('连上后：回话里没有第 2 页的那一条留着，第 1 页的撤了', await T.waitFor(`window.__ink.SENDQ.list.length === 1 && window.__ink.SENDQ.list[0].key === ${JSON.stringify(K[1])}`, 40000)
  && await T.waitFor(`window.__ink.SENDQ.list[0].fail`, 20000), [await queued(), await bar()]);
await subs();
await T.tap('#sendQMore', 400);
await js(`document.querySelector('#sendQList li button').click()`);
await T.tap('#sendQMore', 300);
T.ok('（「不发了」清掉）', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 4000), await queued());

// ================= 5. 「只这一次」发给另一个对话
await T.openNotebook('scratch', 1);
await T.tap('#targetBtn');
await T.tap('.tp-pair[data-sid="S2"] .tp-once', 600);
T.ok('（这一页选了只这一次发给 paper）', await js(`(document.querySelector('#targetBtn').title || '').includes('paper')`), await js(`document.querySelector('#targetBtn').title`));
await offline('5');
await T.pen(T.line(120, 1100, 200));
await ai();
T.ok('排着第 2 页，记着只这一次发给 S2', await T.waitFor(`window.__ink.SENDQ.list.length === 1 && window.__ink.SENDQ.list[0].once?.sid === 'S2'`, 4000),
  await js('window.__ink.SENDQ.list[0]'));
await T.openNotebook(other, 0);
online();
T.ok('连上后交出去了', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 40000), await bar());
const s5 = await T.waitSub('S2');
T.ok('交给了 S2，S1 没收到，这本平时还是发往 S1', Boolean(s5) && keysOf(s5).includes(K[1]) && (await subs('S1')).length === 0
  && (await T.apiJson('/api/notebook?nb=scratch')).target?.sid === 'S1', s5 && keysOf(s5));
// 选的那个对话不在了：停住、写原因，不改发给 S1
await T.openNotebook('scratch', 1);
await T.tap('#targetBtn');
await T.tap('.tp-pair[data-sid="S2"] .tp-once', 600);
await offline('5b');
await T.pen(T.line(120, 1300, 200));
await ai();
T.ok('又排着第 2 页（只这一次发给 S2）', await T.waitFor(`window.__ink.SENDQ.list.length === 1 && window.__ink.SENDQ.list[0].once?.sid === 'S2'`, 4000), null);
T.stopHello();
const keep = setInterval(() => T.post('/bridge/hello', { sid: 'S1', label: 'idea', cwd: T.SP }).catch(() => {}), 3000);
await T.post('/bridge/bye', { sid: 'S2' });
await T.openNotebook(other, 0);
online();
T.ok('连上后：停在那一项，写选的对话断开了', await T.waitFor(`document.querySelector('#sendQMsg').textContent === '《草稿本》第 2 页没发出去：「只这一次」选的对话已断开：打开这一页再点「AI」另选一个'`, 40000),
  await bar());
await T.sleep(1500);
T.ok('没有改发给 S1', (await subs('S1')).length === 0 && (await queued()).length === 1, await queued());
clearInterval(keep);

// ================= 6. 排着的正是眼前这一页、记着「只这一次」发给 S2（连回时人就在那一页上）
await T.tap('#sendQMore', 400);
await js(`document.querySelector('#sendQList li button').click()`);
await T.tap('#sendQMore', 300);
T.ok('（5b 停住的那一项「不发了」）', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 4000), await queued());
await T.hello();
const keep2 = setInterval(() => T.hello().catch(() => {}), 3000);
T.ok('（S2 又连上了）', await T.waitFor(`window.__ink.S.sessions.some((s) => s.sid === 'S2')`, 20000), null);
const onceTitle = () => js(`document.querySelector('#targetBtn').title || ''`);
const pickOnce = async () => { await T.tap('#targetBtn'); await T.tap('.tp-pair[data-sid="S2"] .tp-once', 600); return (await onceTitle()).includes('paper'); };
// 6a. 排好以后翻走再翻回来：眼前已经没选「只这一次」，连回后照样发给 S2
await T.openNotebook('scratch', 1);
T.ok('（这一页选了只这一次发给 paper）', await pickOnce(), await onceTitle());
await offline('6a');
await T.pen(T.line(120, 1400, 200));
await ai();
T.ok('排着第 2 页，记着只这一次发给 S2', await T.waitFor(`window.__ink.SENDQ.list.length === 1 && window.__ink.SENDQ.list[0].once?.sid === 'S2'`, 4000),
  await js('window.__ink.SENDQ.list[0]'));
await T.openPage(2);
await T.openPage(1);
T.ok('（翻回来：眼前没选只这一次）', !(await onceTitle()).includes('paper'), await onceTitle());
online();
T.ok('连上后交出去了（6a）', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 40000), await bar());
const s6 = await T.waitSub('S2');
T.ok('人在那一页上：照样交给 S2（点「AI」那一刻选的），S1 没收到', Boolean(s6) && keysOf(s6).includes(K[1]) && (await subs('S1')).length === 0,
  s6 && keysOf(s6));
await subs('S2');
// 6b. 排好以后一直在那一页上（眼前还选着只这一次）：交给 S2，交出去后这个选择算用掉了
T.ok('（又选了只这一次发给 paper）', await pickOnce(), await onceTitle());
await offline('6b');
await T.pen(T.line(120, 1500, 200));
await ai();
T.ok('排着第 2 页（只这一次发给 S2）', await T.waitFor(`window.__ink.SENDQ.list.length === 1 && window.__ink.SENDQ.list[0].once?.sid === 'S2'`, 4000), null);
online();
T.ok('连上后交出去了（6b）', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 40000), await bar());
const s6b = await T.waitSub('S2');
T.ok('交给了 S2，S1 没收到（6b）', Boolean(s6b) && keysOf(s6b).includes(K[1]) && (await subs('S1')).length === 0, s6b && keysOf(s6b));
T.ok('交出去后眼前不再选着只这一次', await T.waitFor(`!(document.querySelector('#targetBtn').title || '').includes('paper')`, 4000), await onceTitle());
clearInterval(keep2);
T.ok('页面里没有没接住的错', T.errors.length === 0, T.errors);
await T.finish();
