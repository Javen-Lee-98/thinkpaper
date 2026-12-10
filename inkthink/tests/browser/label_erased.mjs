// 整组擦光的组不画号（2026-12-10 乙的第 6 条，暂定）：空白本子上写五组，擦光两组（一组在交上去的那块图里，一组在它外面、
// 标的话放不下），另一组只擦一笔，点「AI」：平板放号时不排擦光的组，交上去的 label_missing 里没有它们；只擦了一笔的照旧标；
// 组号不变，书写过程里照旧有它们。
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {boot} from '../browser_lib.mjs';

const T = await boot({name:'label_erased'});
if (await T.evalJS('window.__ink.S.flow')) await T.evalJS('window.__ink.toggleFlow()');

// 记下平板放号时排了哪些组、放上了哪些，和交上去的请求（label_missing 是平板自己算的，服务还会再滤一遍）
await T.evalJS(`(() => {
  window.layoutCalls = [];
  const layout = LabelRoom.layout;
  LabelRoom.layout = (...args) => {
    const placed = layout(...args);
    window.layoutCalls.push({ groups: args[0].map((g) => g.id), placed: placed.map((p) => p.id) });
    return placed;
  };
  window.sentBodies = [];
  const f = window.fetch;
  window.fetch = function (url, o) {
    if (String(url).includes('/api/send') && o && o.body) window.sentBodies.push(JSON.parse(o.body));
    return f.apply(this, arguments);
  };
})()`);

const mark = (x, y) => [[x, y], [x + 3, y + 7], [x + 6, y + 2]];
// 黑、红交替，各组隔开 100 以上，分得开
await T.tool('pen'); await T.pen(mark(180, 230));            // g1：留着
await T.tool('red'); await T.pen(mark(460, 330));            // g2：擦光，在图里
await T.tool('pen'); await T.pen(mark(180, 430)); await T.pen(mark(230, 430)); // g3：两笔，擦掉右边那笔
await T.tool('red'); await T.pen(mark(460, 530));            // g4：留着
await T.tool('pen'); await T.pen(mark(180, 720));            // g5：擦光，在交上去的那块外面（那块只包住还在的笔）
await T.tool('eraser');
await T.pen([[463, 322], [463, 342]]);
await T.pen([[233, 422], [233, 442]]);
await T.pen([[183, 712], [183, 732]]);
await T.tool('pen');

const groups = await T.evalJS(`window.__ink.computeGroups(window.__ink.inkStrokes()).map((g) => ({ id: g.id, n: g.n, erased: g.erased }))`);
T.ok('（前提）五组，g2、g5 擦光，g3 只擦了一笔，别的没擦',
  JSON.stringify(groups) === JSON.stringify([{ id: 'g1', n: 1, erased: 0 }, { id: 'g2', n: 1, erased: 1 }, { id: 'g3', n: 2, erased: 1 },
    { id: 'g4', n: 1, erased: 0 }, { id: 'g5', n: 1, erased: 1 }]), groups);
T.ok('（前提）存好了', await T.saved());

await T.evalJS('window.layoutCalls = []; window.sentBodies = []');
await T.tap('#check');
const sub = await T.waitSub('S1', 100);
T.ok('（前提）交上去了', Boolean(sub?.id), sub);
const calls = await T.evalJS('window.layoutCalls'), bodies = await T.evalJS('window.sentBodies');
T.ok('（前提）这次交稿放了一次号', calls.length === 1, calls);
const call = calls[0] || { groups: [], placed: [] };
T.ok('平板放号时不排擦光的组 g2、g5，只擦了一笔的 g3 照旧排', JSON.stringify(call.groups) === '["g1","g3","g4"]', call);
T.ok('g1、g3、g4 都标上了', JSON.stringify(call.placed) === '["g1","g3","g4"]', call);
const body = bodies[0] || {};
T.ok('平板交的 label_missing 里没有擦光的组（g5 在图外，以前会报成没标上）', JSON.stringify(body.label_missing) === '[]', body.label_missing);
const meta = sub?.id ? T.metaOf(sub) : { groups: [] };
T.ok('服务存下的 label_missing 是空的', JSON.stringify(meta.label_missing) === '[]', meta.label_missing);
T.ok('组号不变：交上去的还是 g1–g5，g2、g5 记着擦光', JSON.stringify(meta.groups.map((g) => [g.id, g.n, g.erased])) ===
  '[["g1",1,0],["g2",1,1],["g3",2,1],["g4",1,0],["g5",1,1]]', meta.groups.map((g) => [g.id, g.n, g.erased]));
const message = sub?.id ? readFileSync(join(T.DATA, 'submissions', sub.id, 'message.txt'), 'utf8') : '';
T.ok('消息里没有「没标编号的组」', Boolean(message) && !message.includes('没标编号的组'), message.split('\n').filter((l) => l.includes('没标编号')));
T.ok('书写过程里照旧有 g2、g5', /\bg2\b/.test(message) && /\bg5\b/.test(message));
await T.finish();
