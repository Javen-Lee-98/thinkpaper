// 平板记的两段计时（2026-12-15，交页准备的分段计时第 2 段）：点「AI」到拿到服务的回话（resp_ms）、到第一笔蓝字落下（blue_ms），
// 或回答到的时候那一页没开着（blue: not_open），悄悄发给电脑，写进 data/metrics/prep.jsonl（src: tablet）。查：
// 1. 写一笔、点「AI」到「已发送」：有一行 id 是这一轮的编号、kind: send、resp_ms 是数，不带 queued。
// 2. 写回一条短批注：多一行同编号的 blue_ms，blue_ms ≥ resp_ms。
// 3. 已发送之后页面进过一次后台：这一轮 blue_ms 那一行带 hidden: true，resp_ms 那一行不带。
// 4. 新一轮只写回读法：2 秒内不出 blue_ms；关掉连续阅读、翻到第 2 页，再写回一条短批注：出 blue: not_open；
//    翻回第 1 页、那条批注落下了，也不再出 blue_ms（「没开着」记过就从表里删了）。
// 5. 两页都有新字、点「AI」（几页一起交）：那一行 kind: send_all。
// 6. 发计时那次请求挂住（超时调到 500 毫秒）：到点掐掉、只发一次、不提示，接着写字、存页照常；再换成直接报错的，同样。
// 7. 离线排着、连上后交的：那一行带 queued: true。
// 8. /api/send、/api/send-all 的请求体里没有 tap、prep、resp_ms、blue_ms、queued、hidden 这些键（整个测试里交的每一次都截下来看）。
// 开着「出门也能用」（第 7 项要离线排队，和 offline_send 一样），没装 cryptography 时整个跳过。只在 Chromium（Edge）上跑过，iPad 上的 Safari 没试。
// 跑法：node tests/run_browser.mjs <临时目录> --files prep_timing.mjs；有一项不对退出码 1。
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'prep-timing', pages: 2, https: true });
const js = T.evalJS;

// ---- 小工具
const PREP = join(T.DATA, 'metrics', 'prep.jsonl');
// prep.jsonl 里平板发来的那几行（服务自己记的 server、shown 两种不看）
const rows = () => (existsSync(PREP) ? readFileSync(PREP, 'utf8').split('\n').filter((l) => l.trim()) : [])
  .map((l) => { try { return JSON.parse(l); } catch (e) { return null; } }).filter((r) => r && r.src === 'tablet');
// 平板不等回话，这头轮询着等那一行出现；等不到返回 null
const rowOf = async (pred, ms = 8000) => {
  for (const t0 = Date.now(); ;) {
    const r = rows().find(pred);
    if (r || Date.now() - t0 > ms) return r || null;
    await sleep(200);
  }
};
const respOf = (id, ms) => rowOf((r) => r.id === id && 'resp_ms' in r, ms);
const blueOf = (id, ms) => rowOf((r) => r.id === id && 'blue_ms' in r, ms);
// 这本最近交的那一轮的编号
const roundId = () => js(`(() => { const S = window.__ink.S, r = S.rounds.get(S.nb.id); return r ? r.id : null; })()`);
let y = 140;
const write = async () => { await T.pen(T.line(120, y, 260)); y = y > 1100 ? 160 : y + 70; };
// 写一笔、点「AI」，等到这本换成新的一轮（交上去了），返回新一轮的编号
const checkNow = async () => {
  const before = await roundId();
  await write();
  await T.tap('#check');
  const ok = await T.waitFor(`(() => { const S = window.__ink.S, r = S.rounds.get(S.nb.id); return Boolean(r && r.id && r.id !== ${JSON.stringify(before)}); })()`, 15000);
  return ok ? roundId() : null;
};
// 插件那一侧写回：一条短批注、一条读法
const replyNote = (id, text = '短批注') => T.post('/bridge/reply', { sid: 'S1', submission: id, items: [{ type: 'note', anchor: 'g1', text }] });
const replyRead = (id, text) => T.post('/bridge/reply', { sid: 'S1', submission: id, items: [{ type: 'read', anchor: 'g1', text }] });
const isMs = (v) => typeof v === 'number' && Number.isFinite(v) && v >= 0;
// 屏幕上方出过的字：页面里盯着 #toast，每次显示出来的那句都记下（第 6 项看出没出别的提示）
const toastsFrom = () => js(`(() => { window.__toasts = []; const t = document.querySelector('#toast');
  if (!window.__toastSeen) { window.__toastSeen = new MutationObserver(() => { if (!t.hidden && t.textContent) window.__toasts.push(t.textContent); });
    window.__toastSeen.observe(t, { attributes: true, childList: true, characterData: true, subtree: true }); } return true; })()`);
// 交页以后平常会出的那几句（交上去了、几页一起交了、上一次还没处理被这次换掉了），以外的都算「出了提示」
const usual = (s) => /^(已发给「|已把 \d+ 页发给「|上次发的还没处理)/.test(s);
const oddToasts = async () => [...new Set(await js('window.__toasts'))].filter((s) => !usual(s));
// 服务上这一页存着几笔、平板手上几笔
const strokesThere = async (i) => (await T.apiJson(`/api/page?nb=scratch&i=${i}`)).strokes.filter((s) => !s.erasedAt).length;

// 截下交页请求的请求体（第 8 项）：页面里的 fetch 包一层，路径是 /api/send、/api/send-all 的记下请求体，照常发出去
await js(`(() => { const real = window.fetch; window.__sendBodies = [];
  window.fetch = function (u, o) {
    if (/\\/api\\/send(-all)?$/.test(String(u))) window.__sendBodies.push(String((o && o.body) || ''));
    return real.call(window, u, o);
  };
  window.__fetchTap = window.fetch; return true; })()`);

// ================= 1. 点「AI」到「已发送」：resp_ms 那一行
const id1 = await checkNow();
T.ok('（点「AI」交上去了）', Boolean(id1), id1);
const r1 = await respOf(id1);
T.ok('1. prep.jsonl 里有这一轮的一行：src tablet、kind send、resp_ms 是数', Boolean(r1) && r1.kind === 'send' && isMs(r1.resp_ms), r1);
T.ok('1. 不是排着交的：没有 queued（或为 false），也没有 hidden', Boolean(r1) && !r1.queued && !r1.hidden, r1);

// ================= 2. 写回一条短批注：blue_ms 那一行
const rp2 = await replyNote(id1);
T.ok('（短批注写回去了、落到纸上）', rp2.ok === true && (await T.waitFor(`window.__ink.S.page.ai.some((a) => a.text === '短批注')`)), rp2);
const b1 = await blueOf(id1);
T.ok('2. 多一行同编号的 blue_ms，blue_ms ≥ resp_ms', Boolean(b1) && isMs(b1.blue_ms) && Boolean(r1) && b1.blue_ms >= r1.resp_ms, [r1, b1]);
T.ok('2. 一轮只出一行 blue_ms', rows().filter((r) => r.id === id1 && 'blue_ms' in r).length === 1, rows().filter((r) => r.id === id1));

// ================= 3. 已发送之后进过一次后台：blue_ms 那一行带 hidden
const id3 = await checkNow();
const r3 = await respOf(id3);
T.ok('3. （先有 resp_ms 那一行，不带 hidden）', Boolean(r3) && !r3.hidden, r3);
const back = await js(`(() => {
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
  document.dispatchEvent(new Event('visibilitychange'));
  delete document.hidden;
  document.dispatchEvent(new Event('visibilitychange'));
  return document.hidden; })()`);
T.ok('（假装进了一次后台、又回来了）', back === false, back);
await replyNote(id3, '回来以后');
const b3 = await blueOf(id3);
T.ok('3. 进过后台的这一轮：blue_ms 那一行带 hidden: true', Boolean(b3) && b3.hidden === true, b3);
T.ok('3. 同一轮的 resp_ms 那一行还是不带 hidden（那时还没进后台）', !rows().some((r) => r.id === id3 && 'resp_ms' in r && r.hidden), rows().filter((r) => r.id === id3));

// ================= 4. 只写回读法不算；那一页没开着时记「没开着」
const id4 = await checkNow();
T.ok('4. （新一轮有 resp_ms 那一行）', Boolean(await respOf(id4)), id4);
await replyRead(id4, '一条横线');
T.ok('（读法落到这一页上了）', await T.waitFor(`(window.__ink.S.page.reads || []).some((r) => r && r.text === '一条横线')`), null);
await sleep(2000);
T.ok('4. 只写回读法：2 秒内不出 blue_ms 那一行', !rows().some((r) => r.id === id4 && 'blue_ms' in r), rows().filter((r) => r.id === id4));
if (await js('window.__ink.S.flow')) { await js('window.__ink.toggleFlow()'); await sleep(800); } // 连续阅读开着时第 1 页可能还在屏幕上
await T.openPage(1);
T.ok('（关了连续阅读、翻到了第 2 页）', (await js('window.__ink.S.flow')) === false && (await js('window.__ink.S.idx')) === 1, await js('[window.__ink.S.flow, window.__ink.S.idx]'));
await replyNote(id4, '翻走以后');
const n4 = await rowOf((r) => r.id === id4 && r.blue === 'not_open');
T.ok('4. 翻走以后写回短批注：出 blue: not_open 那一行', Boolean(n4) && !('blue_ms' in n4), n4);
await T.openPage(0);
T.ok('（翻回第 1 页，那条批注落下了）', await T.waitFor(`window.__ink.S.page.ai.some((a) => a.text === '翻走以后')`), null);
await sleep(1500);
T.ok('4. 记过「没开着」的这一轮，落下时不再出 blue_ms', !rows().some((r) => r.id === id4 && 'blue_ms' in r), rows().filter((r) => r.id === id4));

// ================= 5. 两页都有新字：几页一起交，kind: send_all
await T.openPage(1);
await write();
await T.saved();
await T.openPage(0);
const id5 = await checkNow();
const r5 = await respOf(id5);
T.ok('5. 两页都有新字、点「AI」：那一行 kind: send_all', Boolean(r5) && r5.kind === 'send_all' && isMs(r5.resp_ms), r5);
const m5 = id5 && existsSync(join(T.DATA, 'submissions', id5, 'meta.json')) ? T.metaOf({ id: id5 }) : null;
T.ok('（服务那边也是一次交了两页）', Boolean(m5) && Object.keys(m5.pages || {}).length === 2, m5 && Object.keys(m5.pages || {}));

// ================= 6. 发计时那次请求挂住、直接报错：不碍事
await js(`(() => { const S = window.__ink.S, real = window.__fetchTap; S.prepMs = 500;
  const h = window.__prepHang = { calls: 0, aborted: 0, at: 0, abortAt: 0 };
  window.fetch = function (u, o) {
    if (!String(u).includes('/api/prep-time')) return real.call(window, u, o);
    h.calls++; h.at = performance.now();
    return new Promise((res, rej) => { const s = o && o.signal; if (s) s.addEventListener('abort', () => { h.aborted++; h.abortAt = performance.now(); rej(new DOMException('aborted', 'AbortError')); }); });
  }; return true; })()`);
await toastsFrom();
const id6 = await checkNow();
T.ok('（挂住时照样交上去了）', Boolean(id6), id6);
// 等它被掐掉（机器忙时定时器会晚一点）；间隔不到缺省的 5 秒，说明用的是调短的那个值
const cut = await T.waitFor('window.__prepHang.aborted === 1', 8000);
let H = await js('window.__prepHang');
T.ok('6. 挂住：发计时只调了一次', H.calls === 1, H);
T.ok('6. 挂住：到 500 毫秒左右掐掉（超时有用，不是缺省的 5 秒）', cut && H.aborted === 1 && H.abortAt - H.at >= 400 && H.abortAt - H.at < 4000, H);
await write();
await write();
T.ok('6. 挂住以后接着写字、存页照常：服务上那一页有新写的笔', (await T.saved()) && (await strokesThere(0)) === (await T.strokes()), [await strokesThere(0), await T.strokes()]);
const odd6 = await oddToasts();
T.ok('6. 挂住：不出提示（屏幕上方只出过交页平常那句）、顶上没有「连不上电脑」', odd6.length === 0 && (await js(`document.querySelector('#trouble').hidden`)), [odd6, await js('window.__toasts')]);
H = await js('window.__prepHang');
T.ok('6. 挂住：不重发（存过页以后还是只调了一次）、还连着电脑', H.calls === 1 && (await js('window.__ink.S.online')), H);
T.ok('（挂住的这一轮没写进 prep.jsonl）', !rows().some((r) => r.id === id6), rows().filter((r) => r.id === id6));

await js(`(() => { const real = window.__fetchTap, h = window.__prepHang = { calls: 0 };
  window.fetch = function (u, o) {
    if (!String(u).includes('/api/prep-time')) return real.call(window, u, o);
    h.calls++;
    return Promise.reject(new TypeError('Failed to fetch'));
  }; return true; })()`);
await toastsFrom();
const id6b = await checkNow();
T.ok('（直接报错时照样交上去了）', Boolean(id6b), id6b);
await sleep(1200);
H = await js('window.__prepHang');
T.ok('6. 直接报错：发计时只调了一次', H.calls === 1, H);
await write();
T.ok('6. 直接报错以后接着写字、存页照常', (await T.saved()) && (await strokesThere(0)) === (await T.strokes()), [await strokesThere(0), await T.strokes()]);
const odd6b = await oddToasts();
T.ok('6. 直接报错：不出提示、顶上没有「连不上电脑」', odd6b.length === 0 && (await js(`document.querySelector('#trouble').hidden`)), [odd6b, await js('window.__toasts')]);
H = await js('window.__prepHang');
T.ok('6. 直接报错：不重发、还连着电脑', H.calls === 1 && (await js('window.__ink.S.online')), H);
await js(`(() => { window.fetch = window.__fetchTap; window.__ink.S.prepMs = 5000; return true; })()`);

// ================= 7. 离线排着、连上后交的：queued: true
// 照 offline_send：页面归离线副本管、带着草稿本时，断开后点「AI」先排着；连上后交的是眼前这一页（走 send），不是 sendElsewhere
T.ok('（页面归离线副本管、带着草稿本）', await T.waitFor('navigator.serviceWorker.controller', 15000) && await T.waitFor('window.__ink.CARRY.have.has("scratch")', 15000), null);
await T.waitFor(`!window.__ink.CARRY.busy && !window.__ink.CARRY.queue.size`, 30000);
let blocking = false;
T.onCdp('Fetch.requestPaused', (p) => {
  if (blocking) T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'ConnectionFailed' }).catch(() => {});
  else T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/*', requestStage: 'Request' }] });
blocking = true;
T.ok('（断开了）', await T.waitFor('!window.__ink.S.online', 40000), null);
const before7 = await roundId();
await write();
await T.tap('#check', 900);
T.ok('（离线点「AI」：排着 1 页）', await T.waitFor('window.__ink.SENDQ.list.length === 1', 4000), await js('window.__ink.SENDQ.list.length'));
blocking = false;
T.ok('（连上后排着的交出去了）', await T.waitFor(`window.__ink.SENDQ.list.length === 0`, 40000)
  && await T.waitFor(`(() => { const S = window.__ink.S, r = S.rounds.get(S.nb.id); return Boolean(r && r.id && r.id !== ${JSON.stringify(before7)}); })()`, 10000), null);
const id7 = await roundId();
const r7 = await respOf(id7);
T.ok('7. 排着、连上后交的：那一行带 queued: true', Boolean(r7) && r7.queued === true && r7.kind === 'send' && isMs(r7.resp_ms), r7);

// ================= 8. 交页请求的请求体一个字都没加
const bodies = await js('window.__sendBodies');
const BAD = ['tap', 'prep', 'resp_ms', 'blue_ms', 'queued', 'hidden'];
const keysOf = (v, out = []) => {
  if (v && typeof v === 'object') for (const [k, x] of Object.entries(v)) { out.push(k); keysOf(x, out); }
  return out;
};
const badKeys = bodies.flatMap((b) => { try { return keysOf(JSON.parse(b)).filter((k) => BAD.includes(k)); } catch (e) { return ['（不是 JSON）']; } });
T.ok('8. 截到了这个测试里交的每一次（至少 7 次）', bodies.length >= 7, bodies.length);
T.ok('8. /api/send、/api/send-all 的请求体里没有 tap、prep、resp_ms、blue_ms、queued、hidden', badKeys.length === 0, badKeys);

T.ok('页面里没有没接住的错', T.errors.length === 0, T.errors);
await T.finish();
