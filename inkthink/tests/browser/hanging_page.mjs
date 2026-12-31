// 交出去没人接的页。用真发送回话和服务事件，看「AI」按钮上的字、上方提示和换本子的情况。
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'hanging-page', open: false, sessions: [{ sid: 'A', label: 'notes' }, { sid: 'B', label: 'paper' }] });
const tabletPost = (path, body) => T.apiJson(path, { method: 'POST', body: JSON.stringify(body) });
const pad = await tabletPost('/api/notebook/new', { title: '另一本' });
await T.go();
const js = T.evalJS;
const round = "window.__ink.S.rounds.get('scratch')";
const btn = (s) => T.waitFor(`document.querySelector('#check').textContent === ${JSON.stringify(s)}`, 8000);
const toast = "(!document.querySelector('#toast').hidden && document.querySelector('#toast').textContent)";
const says = (s) => T.waitFor(`${toast} === ${JSON.stringify(s)}`, 5000);
const hide = () => js("(document.querySelector('#toast').hidden = true, 1)");
const unreachable = (name) => `${name} 收不到这一页。点「AI」左边的发往按钮切换对话，或在那个对话里发条消息`;
const timeout = '上一页还在排队。换个对话，或再点「AI」重发';
const replaced = '上次发的还没处理，已替换为本次内容';
const moved = '还没人接的 1 页改发到「Claude paper」了';
const report = (sid, id, stage) => T.post('/bridge/progress', { sid, id, stage });
const bind = (sid) => tabletPost('/api/notebook/target', { nb: 'scratch', sid });
const ack = (sid, id) => T.post('/bridge/ack', { sid, id });
let y = 140;
const write = async () => { await T.pen(T.line(120, y, 260)); y += 70; };
const send = async () => {
  const old = await js(`${round}?.id || ''`);
  await write();
  await T.tap('#check');
  T.ok('点 AI 后收到了新一笔的编号', await T.waitFor(`${round}?.id && ${round}.id !== ${JSON.stringify(old)}`));
  return js(`${round}.id`);
};

await T.tap('#targetBtn');
await T.tap('button.tp-sess[data-sid=A]', 800);
await sleep(300);
const first = await send();
await report('A', first, 'unreachable');
T.ok('叫不到时按钮和提示都说清楚', await btn('未送达') && await says(unreachable('Claude notes')));
await T.reload();
T.ok('刷新保留未送达和收件人，提示不重复', await btn('未送达') && await js(`${round}.target === 'A'`)
  && (await js(toast)) !== unreachable('Claude notes'));
await report('A', first, 'queued');
T.ok('后来报排队，按钮写排队中', await btn('排队中'));
await ack('A', first);
T.ok('确认收到，按钮回到已发送', await btn('已发送'));
await report('A', first, 'reading');
T.ok('读图后显示在看', await btn('Claude 在看'));

await js('window.__ink.S.roundWait = 1600');
await send();
T.ok('还停在已发送时到点，按钮变回 AI 并提醒页还排着', await btn('AI') && await says(timeout));
const retry = await send();
T.ok('重交同一页，显示服务回话里的替换结果', await says('已发给「Claude notes」。回答通常要一两分钟，这期间可以接着写。' + replaced));
await ack('A', retry);
await report('A', retry, 'reading');
T.ok('已进对话的页显示在看', await btn('Claude 在看'));
await hide();
T.ok('在看到时悄悄变回 AI', await btn('AI') && (await js(toast)) !== timeout);

const waiting = await send();
await report('A', waiting, 'unreachable');
T.ok('改发前叫不到原对话', await btn('未送达') && await says(unreachable('Claude notes')));
T.ok('原来的等待已经超时', await btn('AI'));
await T.reload();
T.ok('超时后刷新仍显示 AI，保留待改发的编号', await btn('AI') && await js(`${round}?.id === ${JSON.stringify(waiting)}`));
await bind('B');
T.ok('带过去的是同一轮，超时后重新显示已发送', await btn('已发送') && await says(moved)
  && await js(`${round}.target === 'B' && ${round}.id === ${JSON.stringify(waiting)}`));
await report('B', waiting, 'unreachable');
T.ok('新对话也能报一次未送达，提示用新名字', await btn('未送达') && await says(unreachable('Claude paper')));
await ack('B', waiting);
await hide();
await bind('A');
T.ok('换了发往，没带页时没有改发提示', await T.waitFor("window.__ink.S.nb.target?.sid === 'A'") && !String(await js(toast)).includes('改发到'));

// 交同一页两次。把第二次真实回话留到翻本之后再交给页面，看提示确实按本子显示。
await send();
await write();
await js(`(() => {
  const fetchPage = window.fetch;
  window.fetch = async (...args) => {
    const response = await fetchPage(...args);
    if (args[0] === '/api/send') {
      window.fetch = fetchPage;
      window.hangingReplaced = (await response.clone().json()).replaced;
      await new Promise((resolve) => { window.releaseHangingSend = resolve; });
    }
    return response;
  };
})()`);
const previous = await js(`${round}.id`);
await T.tap('#check');
T.ok('服务确认替换一笔，先停在平板处理回话之前', await T.waitFor('Boolean(window.releaseHangingSend)') && await js('window.hangingReplaced') === 1);
await T.openNotebook(pad.id);
await hide();
await js('window.releaseHangingSend()');
T.ok('换本后收到重交回话，当前本子不提示替换', await T.waitFor(`${round}.id !== ${JSON.stringify(previous)}`) && await js(toast) !== replaced);
const away = await js(`${round}.id`);
await js('window.__ink.S.roundWait = 1800');
await report('A', away, 'unreachable');
T.ok('另一本的未送达只更新那一轮', await T.waitFor(`${round}.stage === 'unreachable'`) && await js(toast) !== unreachable('Claude notes'));
T.ok('另一本到时不提示', await T.waitFor(`${round}.end === 'timeout'`) && await js(toast) !== timeout);
await bind('B');
T.ok('另一本改发，记录更新，眼前仍是 AI 且不提示', await T.waitFor(`${round}.target === 'B' && ${round}.stage === 'sent'`)
  && await btn('AI') && await js(toast) !== moved);
// 英文界面用同一份词表量按钮宽度、翻译提示；通称、页数和对话名也要翻对。
await T.go('&lang=en');
for (const [zh, en] of [
  ['未送达', 'Not delivered'],
  [unreachable('那个对话'), 'That conversation can’t receive this page. Tap the button left of AI to switch conversations, or send a message there.'],
  [timeout, 'The previous page is still waiting. Choose another conversation or tap AI again to resend.'],
  [replaced, 'Replaced the earlier waiting send of this page.'],
  [moved, '1 waiting page was redirected to “Claude paper”.'],
  ['还没人接的 2 页改发到「paper」了', '2 waiting pages were redirected to “paper”.'],
]) {
  const got = await js(`window.InkLang.t(${JSON.stringify(zh)})`);
  T.ok(`英文提示：${zh}`, got === en, got);
}
await T.finish();
