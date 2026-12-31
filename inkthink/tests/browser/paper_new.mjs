// 按纸记新笔迹：先把第 1 页交给 A，换到 B 时只交第 2 页；两页各添一笔后再一起交。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'paper-new', sessions: [{ sid: 'A', label: 'notes' }, { sid: 'B', label: 'paper' }] });

async function target(sid) {
  await T.tap('#nbChip');
  await T.tap('#actTarget');
  await T.tap(`#targetPickList button[data-sid="${sid}"]`, 800);
  if (await T.visible('#drawer')) await T.tap('#nbChip');
  T.ok(`这本已发往 ${sid}`, await T.waitFor(`window.__ink.S.nb.target?.sid === ${JSON.stringify(sid)}`));
}

async function write(y) {
  const before = await T.evalJS('window.__ink.S.page.strokes.length');
  await T.pen(T.line(120, y, 240));
  T.ok('本页添了一笔并已保存', await T.waitFor(`window.__ink.S.page.strokes.length === ${before + 1}`) && await T.saved());
}

async function send(sid, notice) {
  await T.tap('#check');
  T.ok(notice, await T.waitFor(`!document.querySelector('#toast').hidden &&
    document.querySelector('#toast').textContent === ${JSON.stringify(notice + '。回答通常要一两分钟，这期间可以接着写')}`), await T.text('#toast'));
  // 对话真实取走这一笔。之后切换发往时，服务队列里没有待改发的旧页。
  const sub = await T.waitSub(sid);
  T.ok(`${sid} 收到这次投递`, Boolean(sub));
  return sub && T.metaOf(sub);
}

await target('A');
await write(180);
const first = await send('A', '已发给「Claude notes」');
T.ok('A 收到草稿本第 1 页', first?.nb === 'scratch' && first.page === 0 && first.kind !== 'scan', first?.page);

await T.tap(await T.visible('#chipAdd') ? '#chipAdd' : '#barAdd');
T.ok('加一页后已翻到第 2 页', await T.waitFor('window.__ink.S.nb.pages === 2 && window.__ink.S.idx === 1 && window.__ink.S.page'));
await write(200);
await target('B');
const single = await send('B', '已发给「Claude paper」');
T.ok('B 的投递只含草稿本第 2 页', single?.nb === 'scratch' && single.page === 1 && single.kind !== 'scan', single?.kind);

await T.openPage(0);
await write(360);
await T.openPage(1);
await write(380);
const both = await send('B', '已把 2 页发给「Claude paper」');
T.ok('B 的整本投递含第 1、2 页', both?.kind === 'scan' && Object.keys(both.pages).join(',') === '1,2', both?.kind);
await T.finish();
