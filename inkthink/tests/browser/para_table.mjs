import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'para-table', pages: 2 });
const sid = 'S1', label = '#aiRoot > .reads > .read';
const page = () => T.apiJson('/api/page?nb=scratch&i=1');
const sheet = meta => meta.sheets.flatMap(s => s.groups);
async function send() {
  await T.saved();
  await T.tap('#check');
  const sub = await T.waitSub(sid, 80);
  if (!sub?.id) throw new Error('Missing submission');
  return [sub, T.metaOf(sub)];
}

if (await T.evalJS('window.__ink.S.flow')) await T.evalJS('window.__ink.toggleFlow()');
await T.openPage(1);
await T.pen([[150, 320], [155, 355], [150, 395]]);
await T.pen([[190, 320], [196, 356], [190, 395]]);
const [first, initial] = await send();
T.ok('Page two has one complete group on the sheet', initial.page === 1 && initial.groups.length === 1
  && initial.groups[0].ids.length === 2 && sheet(initial).includes('g1'));
const reply = await T.post('/bridge/reply', { sid, submission: first.id,
  items: [{ type: 'read', anchor: 'g1', text: '边界条件' }] });
T.ok('Reading landed', reply.ok && await T.waitFor('window.__ink.S.page.reads.some(r => r.text === "边界条件")'));
await T.evalJS('window.__ink.setReads(true)');
await T.sleep(1150);
await T.fingerTapAt(...await T.centerOf(label));
T.ok('Correct-reading action is beside the cancel action', await T.visible('#qcRight') && await T.text('#qcRight') === '读对了'
  && await T.evalJS('document.querySelector("#qcNo").nextElementSibling.id === "qcRight"'));
await T.tap('#qcRight');
await T.saved();
const r = (await page()).reads.find(r => r.anchor === 'g1');
T.ok('Label and saved confirmation agree', (await T.text(label)).includes('· 已确认') && r?.pid === 'P1'
  && r.fix?.confirmed && r.fix.at > 0 && r.fix.version.length === 2);
const [second, confirmed] = await send();
T.ok('Reviewed text replaces the sheet group', second.text.includes('P1 [g1｜黑｜已确认] 边界条件')
  && !sheet(confirmed).includes('g1'));
await T.tool('eraser');
await T.pen([[144, 353], [161, 353]]);
const [third, erased] = await send();
T.ok('Erasing one stroke puts the group back on the sheet', (await page()).strokes.filter(s => s.erasedAt).length === 1
  && !third.text.includes('P1 [') && sheet(erased).includes('g1'));
await T.tap('#toolsUndo');
await T.tap('#toolsUndo');
const [fourth, undone] = await send();
T.ok('Undo erasure and confirmation restores the unchecked reading', !(await page()).reads.find(r => r.anchor === 'g1').fix
  && !(await T.text(label)).includes('已确认') && !fourth.text.includes('P1 [')
  && !fourth.text.includes('边界条件') && sheet(undone).includes('g1')  // 没核过的不写进消息（〔2026-12-17-1〕），记录里还在
  && undone.paragraphs.some(r => r.group === 'g1' && !r.pid && r.status === 'AI 读·未核' && r.text === '边界条件'));
const card = await T.post('/bridge/confirm', { sid, submission: fourth.id,
  questions: [{ anchor: 'g1', guess: '边界条件', question: '是边界条件吗？' }] });
T.ok('Guess is offered on the confirmation card', await T.waitFor('window.__ink.S.qShown === ' + JSON.stringify(card.id))
  && await T.text('#qcBody .opts button') === '边界条件');
await T.tap('#qcBody .opts button');
await T.tap('#confirmOk');
T.ok('Choosing the guess confirms the same saved reading', await T.waitFor('window.__ink.S.page.reads.some(r => r.fix?.confirmed)')
  && await T.saved() && (await page()).reads.some(r => r.pid === 'P1' && r.fix?.confirmed && r.fix.version.length === 2));
await T.finish();
