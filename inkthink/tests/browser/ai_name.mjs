// 交给哪个 AI，按钮和提示就写哪个 AI（2026-11-21 用户定：交给 Gemini 时不该写「Claude 在看」）。走真服务、真交页。
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'ai-name', open: false, sessions: [{ sid: 'C', label: 'plugin' }] });
// 经小程序、Antigravity 的桥接进来的对话会报自己是哪个 AI；Claude Code 插件的对话不报
for (const [sid, ai] of [['G', 'Gemini'], ['X', 'Codex']]) await T.post('/bridge/hello', { sid, label: ai.toLowerCase(), ai });
await T.go();
const js = T.evalJS;
const round = "window.__ink.S.rounds.get('scratch')";
const btn = (s) => T.waitFor(`document.querySelector('#check').textContent === ${JSON.stringify(s)}`, 8000);
const says = (s) => T.waitFor(`!document.querySelector('#toast').hidden && document.querySelector('#toast').textContent === ${JSON.stringify(s)}`, 6000);
const report = (sid, id, stage) => T.post('/bridge/progress', { sid, id, stage });
const answer = (sid, id, text) => T.post('/bridge/reply', { sid, submission: id, items: [{ type: 'write', fold: true, anchor: 'g1', q: '问题', text }] });
const pick = async (sid) => {
  await T.tap('#targetBtn');
  await T.tap(`button.tp-sess[data-sid=${sid}]`, 800);
  await sleep(300);
};
let y = 140;
const send = async () => {
  const old = await js(`${round}?.id || ''`);
  await T.pen(T.line(120, y, 260));
  y += 70;
  await T.tap('#check');
  T.ok('点 AI 后收到了新一笔的编号', await T.waitFor(`${round}?.id && ${round}.id !== ${JSON.stringify(old)}`));
  return js(`${round}.id`);
};

await pick('G');
let id = await send();
await report('G', id, 'reading');
T.ok('交给 Gemini：按钮写「Gemini 在看」', await btn('Gemini 在看'), await T.text('#check'));
await answer('G', id, 'Gemini 的回答');
T.ok('Gemini 写回：提示「Gemini 回了 1 条」', await says('Gemini 回了 1 条'), await T.text('#toast'));
await T.post('/bridge/bye', { sid: 'G' });
T.ok('那个对话不在列表里了', await T.waitFor(`!window.__ink.S.sessions.some((s) => s.sid === 'G')`, 8000));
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
