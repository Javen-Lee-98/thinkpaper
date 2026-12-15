// 交给哪个 AI，按钮和提示就写哪个 AI（2026-11-21 用户定：交给 Gemini 时不该写「Claude 在看」）。走真服务、真交页。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'ai-name', open: false, sessions: [{ sid: 'C', label: 'plugin' }] });
// 经小程序、Antigravity 的桥接进来的对话会报自己是哪个 AI；Claude Code 插件的对话不报
for (const [sid, ai] of [['G', 'Gemini'], ['X', 'Codex']]) await T.post('/bridge/hello', { sid, label: ai.toLowerCase(), ai });
// 真的桥接隔一会儿就来报一次到；服务 20 秒没见到就当对话关了（SESSION_ALIVE_S）。只在开头报一次的话，机器忙、跑到交给 Codex
// 那一段时已过了 20 秒，Codex 那个对话已不在列表里，选不上它（2026-12-14 查的：在选 Codex 前多等 21 秒，就是满载时那两项不过）。
// 所以这两个对话也像测试工具给 C 做的那样，每 5 秒报一次到；Gemini 那个在它说「走了」之前停（等在路上的那次报完）
const keep = {};
for (const [sid, ai] of [['G', 'Gemini'], ['X', 'Codex']]) {
  keep[sid] = { last: Promise.resolve() };
  keep[sid].timer = setInterval(() => { keep[sid].last = T.post('/bridge/hello', { sid, label: ai.toLowerCase(), ai }).catch(() => {}); }, 5000);
}
const stopKeep = async (sid) => { clearInterval(keep[sid].timer); await keep[sid].last; };
await T.go();
const js = T.evalJS;
const round = "window.__ink.S.rounds.get('scratch')";
// 上限 30 秒（原来 8 秒、6 秒）：机器忙时页面收到服务的事件、改按钮要好几秒；只是最多等多久，等的条件不变
const btn = (s) => T.waitFor(`document.querySelector('#check').textContent === ${JSON.stringify(s)}`, 30000);
const says = (s) => T.waitFor(`!document.querySelector('#toast').hidden && document.querySelector('#toast').textContent === ${JSON.stringify(s)}`, 30000);
const report = (sid, id, stage) => T.post('/bridge/progress', { sid, id, stage });
const answer = (sid, id, text) => T.post('/bridge/reply', { sid, submission: id, items: [{ type: 'write', fold: true, anchor: 'g1', q: '问题', text }] });
// 选发往哪个对话：等列表里有了它再点，点完等这本真的记成发往它（要问一次电脑，机器忙时要一会儿）再往下
const pick = async (sid) => {
  await T.tap('#targetBtn');
  await T.waitFor(`document.querySelector('button.tp-sess[data-sid=${sid}]')`, 30000);
  await T.tap(`button.tp-sess[data-sid=${sid}]`, 800);
  await T.waitFor(`window.__ink.S.nb.target && window.__ink.S.nb.target.sid === ${JSON.stringify(sid)}`, 30000);
};
let y = 140;
const send = async () => {
  const old = await js(`${round}?.id || ''`);
  await T.pen(T.line(120, y, 260));
  y += 70;
  await T.tap('#check');
  T.ok('点 AI 后收到了新一笔的编号', await T.waitFor(`${round}?.id && ${round}.id !== ${JSON.stringify(old)}`, 30000));
  return js(`${round}.id`);
};

await pick('G');
let id = await send();
await report('G', id, 'reading');
T.ok('交给 Gemini：按钮写「Gemini 在看」', await btn('Gemini 在看'), await T.text('#check'));
await answer('G', id, 'Gemini 的回答');
T.ok('Gemini 写回：提示「Gemini 回了 1 条」', await says('Gemini 回了 1 条'), await T.text('#toast'));
await stopKeep('G');
await T.post('/bridge/bye', { sid: 'G' });
// 停了报到以后，就算不说「走了」，服务 20 秒后也会当它关了，下面等页面的那一项（最多 30 秒）就查不出「走了」管不管用（独立审查 12-14 用
// 一个什么都不做的 bye 证实过）。所以先查服务那头：说完「走了」马上就没有这个对话了（离最后一次报到不到 20 秒，不会是过期去掉的）
T.ok('说了「走了」，服务那头马上就没有这个对话了', !(await T.apiJson('/api/sessions')).sessions.some((s) => s.sid === 'G'));
T.ok('那个对话不在列表里了', await T.waitFor(`!window.__ink.S.sessions.some((s) => s.sid === 'G')`, 30000));
T.ok('对话走了，按钮上还是记着的「Gemini 在看」', (await T.text('#check')) === 'Gemini 在看', await T.text('#check'));
await T.reload();
T.ok('刷新以后也还是「Gemini 在看」', await btn('Gemini 在看'), await T.text('#check'));
await report('G', id, 'done');
T.ok('这一轮结束变回「AI」', await btn('AI'));

await pick('X');
id = await send();
await report('X', id, 'reading');
T.ok('交给 Codex：按钮写「Codex 在看」', await btn('Codex 在看'), await T.text('#check'));
await report('X', id, 'done');
await btn('AI');

await pick('C');
id = await send();
await report('C', id, 'reading');
T.ok('交给 Claude Code 插件的对话（没报是哪个 AI）：照旧「Claude 在看」', await btn('Claude 在看'), await T.text('#check'));
await answer('C', id, 'Claude 的回答');
T.ok('它写回：照旧「Claude 回了 1 条」', await says('Claude 回了 1 条'), await T.text('#toast'));
await report('C', id, 'done');
await btn('AI');

// 认不出交给了谁（列表里没有它、这一轮上也没记过）：写「AI 在看」
id = await send();
await js(`(() => { const r = ${round}; r.target = 'nobody'; delete r.ai; return 1; })()`);
await report('C', id, 'reading');
T.ok('认不出是哪个 AI：按钮写「AI 在看」', await btn('AI 在看'), await T.text('#check'));

// 几种字按钮一样宽
const width = () => js("Math.round(document.querySelector('#check').getBoundingClientRect().width)");
const wUnknown = await width();
await report('C', id, 'done');
await btn('AI');
T.ok('「AI 在看」和平时的「AI」按钮一样宽', Math.abs(wUnknown - await width()) <= 1, [wUnknown, await width()]);

await T.go('&lang=en');
for (const [zh, en] of [
  ['Gemini 在看', 'Reading'], ['Codex 在看', 'Reading'], ['Claude 在看', 'Reading'], ['AI 在看', 'Reading'],
  ['Gemini 回了 1 条', '1 new answer from Gemini'], ['Codex 回了 3 条', '3 new answers from Codex'],
  ['Claude 回了 2 条', '2 new answers from Claude'],
]) {
  const got = await js(`window.InkLang.t(${JSON.stringify(zh)})`);
  T.ok(`英文：${zh}`, got === en, got);
}
await T.finish();
