// 打开页面的那一两秒里才连上来的对话，也要出现在「发往谁」的列表里。
// 起因（2026-11-19 用户）：服务刚重启后重新加载平板，「AI」旁边的对话列表里缺对话，再重新加载一次才好。
// 原因：对话列表是页面一打开取的，之后载本子、载页，再第一次取事件；这当中连上来的对话发的「对话变了」的事件在第一批里，
// 而第一批事件不处理（那是打开页面之前的事）。这里把第一次取事件卡住，在它之前让一个新对话连上来，再放行。
// 跑法：node tests/run_browser.mjs <临时目录> --only sessions_race；有一项不对退出码 1。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'sessions-race', open: false, sessions: [{ sid: 'A', label: 'paper' }] });
const js = T.evalJS;
// 测试库每 5 秒替各个对话重新登记一次，每次都会发「对话变了」的事件，会把这个毛病盖住（真的插件只在连上时登记一次，
// 之后只是轮询，不发事件）：这里停掉，改成像插件那样轮询来保持对话在线（20 秒没来取就算不在了）
T.stopHello();
const alive = ['A'];
const keep = setInterval(() => { for (const sid of alive) T.poll(sid).catch(() => {}); }, 3000);
// 页面的第一次 /api/events 请求先不发，等测试放行；别的请求照常
await T.cdp('Page.addScriptToEvaluateOnNewDocument', { source: `(() => {
  const real = window.fetch.bind(window);
  let held = false;
  window.__evGate = new Promise((ok) => { window.__evRelease = ok; });
  window.fetch = (url, opts) => {
    if (!held && String(url).includes('/api/events')) { held = true; window.__evHeld = true; return window.__evGate.then(() => real(url, opts)); }
    return real(url, opts);
  };
})()` });
await T.go('', { wait: false });
T.ok('（前提）页面开了，这一页载入了，第一次取事件被卡住', await T.waitFor(`Boolean(window.__ink && window.__ink.S.page && window.__evHeld)`, 20000));
const before = await js(`window.__ink.S.sessions.map((s) => s.sid).sort().join()`);
T.ok('（前提）这时列表里只有一开始就连着的那个对话', before === 'A', before);
// 这时又连上来一个对话（服务重启后陆续连回来的那种）
await T.post('/bridge/hello', { sid: 'B', label: 'notes', cwd: T.SP });
alive.push('B');
await js(`window.__evRelease()`);
T.ok('放行后：刚连上来的对话进了列表', await T.waitFor(`window.__ink.S.sessions.some((s) => s.sid === 'B')`, 8000),
  await js(`window.__ink.S.sessions.map((s) => s.sid).sort().join()`));
// 在界面上也看得到：点「AI」旁边的「发往谁」，单子里有它
await T.tap('#targetBtn');
T.ok('「发往」的单子里有刚连上来的那个对话', await T.visible('button.tp-sess[data-sid=B]') && await T.visible('button.tp-sess[data-sid=A]'));
await T.tap('#targetPickCancel');
clearInterval(keep);
await T.finish();
