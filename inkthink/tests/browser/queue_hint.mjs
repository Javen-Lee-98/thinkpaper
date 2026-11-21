// 排在不是 Claude 的对话上久了，屏幕上方提示一次去那个对话里说一句话（《产品定义》第 2 节「按钮上显示进度」下面，2026-11-20）。
// 起因：用户把草稿纸登记进 Antigravity 后交了三页，「AI」按钮一直写「排队中」，看不出要做什么——Codex、Gemini 这些经小程序接进来的，
// 页要等 AI 自己调 ink_wait 来取。Claude 的对话排队是对话正忙，会自己送进去，不提示。
// 这里查：发给 Gemini 的页排队满了时间出提示（带 AI 的名字）、按钮上的字不变；时间没到就进了对话的不提示；同一轮不提示第二次；
// 发给 Claude 的页排队不提示；英文界面的那句话。等的时间在测试里调短。
// 跑法：node tests/run_browser.mjs <临时目录> --only queue_hint；有一项不对退出码 1。
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'queue-hint', open: false, sessions: [{ sid: 'S1', label: 'idea' }, { sid: 'G', label: 'notes' }] });
await T.post('/bridge/hello', { sid: 'G', label: 'notes', cwd: T.SP, ai: 'Gemini' }); // 之后测试库替它重新登记时不带 ai，服务沿用这一次报的
await T.go();
const js = T.evalJS;
const HINT = 'Gemini 还没来取这一页。到那个对话里说一句「看草稿纸」';
const toastText = () => js(`document.querySelector('#toast').hidden ? '' : document.querySelector('#toast').textContent`);
const btn = () => js(`document.querySelector('#check').textContent`);
const waitBtn = (want, ms = 8000) => T.waitFor(`document.querySelector('#check').textContent === ${JSON.stringify(want)}`, ms);
const roundId = () => js(`(() => { const S = window.__ink.S, r = S.rounds.get(S.nb.id); return r ? r.id : null; })()`);
const report = (sid, id, stage) => T.post('/bridge/progress', { sid, id, stage });
let y = 140;
const write = async () => { await T.pen(T.line(120, y, 260)); y += 70; };
// 这本发往哪个对话：点「AI」旁边的小钮，在单子里选
const pick = async (sid) => { await T.tap('#targetBtn'); await T.tap(`button.tp-sess[data-sid=${sid}]`, 800); await sleep(300); };
// 写一笔、点「AI」，等按钮变「已发送」，返回这一轮的编号
const send = async () => { await write(); await T.tap('#check'); return (await waitBtn('已发送')) ? roundId() : null; };

T.ok('（前提）平时等 15 秒才提示', (await js(`window.__ink.S.queueHint`)) === 15000);
await js(`window.__ink.S.queueHint = 1500`);
T.ok('（前提）页面知道那个对话是 Gemini', await T.waitFor(`window.__ink.S.sessions.some((s) => s.sid === 'G' && s.ai === 'Gemini')`, 8000));

// ---- 1. 发给 Gemini 的页排队满了时间：出提示，按钮上的字不变
await pick('G');
const id1 = await send();
T.ok('（前提）交给了 Gemini 那个对话', Boolean(id1) && (await js(`window.__ink.S.rounds.get(window.__ink.S.nb.id).target`)) === 'G', id1);
await report('G', id1, 'queued');
T.ok('（前提）按钮写「排队中」', await waitBtn('排队中'), await btn());
const early = await toastText();
T.ok('刚开始排队时还不提示', early !== HINT, early);
T.ok('排队满了时间：屏幕上方提示去那个对话里说一句，带着 AI 的名字', await T.waitFor(`!document.querySelector('#toast').hidden && document.querySelector('#toast').textContent === ${JSON.stringify(HINT)}`, 5000), await toastText());
T.ok('提示出来以后按钮上还是「排队中」', (await btn()) === '排队中', await btn());
// 同一轮不提示第二次：把提示收起，再等过一个提示的时间
await js(`(document.querySelector('#toast').hidden = true, 1)`);
await sleep(2500);
const again = await toastText();
T.ok('同一轮不提示第二次', again === '', again);
await T.post('/bridge/ack', { sid: 'G', id: id1 });
await report('G', id1, 'done');
T.ok('（收尾）这一轮结束，按钮变回「AI」', await waitBtn('AI'), await btn());

// ---- 2. 时间没到就进了对话：不提示
const id2 = await send();
await report('G', id2, 'queued');
await waitBtn('排队中');
await sleep(400);
await T.get('/bridge/poll?sid=G&ack=1'); // 取走（带确认的取法），再确认收到：进了对话
await T.post('/bridge/ack', { sid: 'G', id: id2 });
T.ok('（前提）进了对话，按钮回到「已发送」', await waitBtn('已发送'), await btn());
await sleep(2500);
const t2 = await toastText();
T.ok('时间没到就进了对话的不提示', t2 !== HINT, t2);
await report('G', id2, 'done');
await waitBtn('AI');

// ---- 3. 发给 Claude 的页排队（对话正忙）：不提示
await pick('S1');
const id3 = await send();
T.ok('（前提）交给了 Claude 那个对话', Boolean(id3) && (await js(`window.__ink.S.rounds.get(window.__ink.S.nb.id).target`)) === 'S1', id3);
await report('S1', id3, 'queued');
T.ok('（前提）按钮写「排队中」', await waitBtn('排队中'), await btn());
await sleep(3000);
const t3 = await toastText();
T.ok('Claude 的对话排队不提示', !/还没来取/.test(t3), t3);
await report('S1', id3, 'done');
await waitBtn('AI');

// ---- 4. 英文界面的那句话
await T.go('&lang=en');
await js(`window.__ink.S.queueHint = 1500`);
await T.waitFor(`window.__ink.S.sessions.some((s) => s.sid === 'G' && s.ai === 'Gemini')`, 8000);
await pick('G');
await write();
await T.tap('#check');
const idE = (await waitBtn('Sent')) ? await roundId() : null;
await report('G', idE, 'queued');
await waitBtn('Queued');
const EN = /^Gemini hasn.t picked this page up yet\. In that conversation, say .check the scratchpad.$/;
const gotEn = await T.waitFor(`!document.querySelector('#toast').hidden && /^Gemini hasn.t picked this page up yet/.test(document.querySelector('#toast').textContent)`, 5000);
const en = await toastText();
T.ok('英文界面：那句提示是英文的', Boolean(idE) && gotEn && EN.test(en), en);
await T.finish();
