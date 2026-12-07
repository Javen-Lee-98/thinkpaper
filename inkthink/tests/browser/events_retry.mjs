// 等事件的请求被掐掉一次，页面不该以为连不上电脑；真连不上之后，一通就要马上恢复。
// 起因（2026-11-25 用户）：「存到平板」存过一次之后，再存就只剩「这一页」、没有带什么可选，存下来的没有 AI 的蓝字。
// 原因：把文件交给系统那一下，平板的浏览器会掐掉正等着的 /api/events；页面把这一次没通当成连不上电脑，
// 而恢复要等下一次长轮询回话（最多二十多秒），这当中「存到平板」走的是连不上时的那条路。
// 这里在页面里包一层 fetch：能掐掉正等着的那一次、能让接下来的几次直接失败，并记下每次带的 wait。
// 跑法：node tests/run_browser.mjs <临时目录> --only events_retry；有一项不对退出码 1。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'events-retry', open: false });
const js = T.evalJS;
T.stopHello(); // 测试库每 5 秒发一次「对话变了」的事件，会让长轮询提前回话、把「恢复得慢」盖住
await T.cdp('Page.addScriptToEvaluateOnNewDocument', { source: `(() => {
  const real = window.fetch.bind(window);
  window.__ev = { waits: [], failNext: 0, abort: null, offlineSeen: false };
  window.fetch = (url, opts) => {
    if (!String(url).includes('/api/events')) return real(url, opts);
    window.__ev.waits.push(Number(new URL(url, location.href).searchParams.get('wait')));
    if (window.__ev.failNext > 0) { window.__ev.failNext--; return Promise.reject(new TypeError('Load failed')); }
    const ctrl = new AbortController();
    window.__ev.abort = () => ctrl.abort();
    return real(url, Object.assign({}, opts, { signal: ctrl.signal }));
  };
  setInterval(() => { if (window.__ink && window.__ink.S.cfg && !window.__ink.S.online) window.__ev.offlineSeen = true; }, 20);
})()` });
await T.go();
T.ok('（前提）页面开了、连着、正等着事件（wait=20）', await T.waitFor(`Boolean(window.__ink && window.__ink.S.page && window.__ink.S.online && window.__ev.abort && window.__ev.waits.at(-1) === 20)`, 20000),
  await js('window.__ev.waits'));

// 1. 正等着的那一次被掐掉（像把文件交给系统时那样），别的都好着
let n0 = await js('window.__ev.waits.length');
await js('window.__ev.offlineSeen = false; window.__ev.abort()');
T.ok('被掐掉之后马上又问了一次，这一次不等待（wait=0）', await T.waitFor(`window.__ev.waits.length > ${n0}`, 3000) && await js(`window.__ev.waits[${n0}]`) === 0,
  await js('window.__ev.waits'));
T.ok('问通了，接着回到平常的长轮询（wait=20）', await T.waitFor(`window.__ev.waits.length > ${n0 + 1} && window.__ev.waits.at(-1) === 20`, 5000), await js('window.__ev.waits'));
await T.sleep(1500);
T.ok('这当中页面一直认为连着，顶上没有出「连不上电脑」', await js('!window.__ev.offlineSeen && window.__ink.S.online') && !await T.visible('#trouble'),
  await js('({ seen: window.__ev.offlineSeen, online: window.__ink.S.online })'));

// 2. 这时点「存到平板」：还是连着时的那张卡片（整本 / 这一页，带什么三档）
await T.pen(T.line(150, 320, 200), 0);
await T.tap('#nbChip', 80);
await T.tap('#nbList .nb-item[data-nb="scratch"] .nb-more', 80);
await T.tap('#nbMenu [data-act=pad]', 100);
T.ok('存到平板的卡片两组选项都在', await T.visible('#padScope [data-scope=nb]') && await T.visible('#padScope [data-scope=page]')
  && await T.visible('#padMode [data-mode=all]') && (await T.text('#padAskHint')).startsWith('存成一份 PDF'), await T.text('#padAskHint'));
await T.tap('#padCancel');
await T.tap('#nbChip', 80);

// 3. 连着两次没通：才算连不上
await js('window.__ev.offlineSeen = false; window.__ev.failNext = 1; window.__ev.abort()');
T.ok('连着两次没通：页面认为连不上，顶上出那一句', await T.waitFor('!window.__ink.S.online', 3000) && await T.waitFor("!document.querySelector('#trouble').hidden", 2000));
// 4. 之后请求通了：不用等满一次长轮询，几秒内就恢复（这当中没有任何事件来把长轮询提前叫回）
const t0 = Date.now();
T.ok('再通时用的是不等待的请求，一通就恢复', await T.waitFor('window.__ink.S.online', 10000) && Date.now() - t0 < 8000 && await js('window.__ev.waits.at(-1) === 0 || window.__ev.waits.at(-2) === 0'),
  { ms: Date.now() - t0, waits: await js('window.__ev.waits') });
T.ok('恢复后顶上那一句收起，又回到长轮询', await T.waitFor("document.querySelector('#trouble').hidden && window.__ev.waits.at(-1) === 20", 5000), await js('window.__ev.waits'));
await T.finish();
