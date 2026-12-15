import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { isDeepStrictEqual as equal } from 'node:util';
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'read-fix', pages: 2, query: '&lang=en',
  // 平板是英文界面，这个对话明说要中文（AI 读的语言第 1 级压过平板，2026-12-13 起）：下面查的消息照旧是中文
  sessions: [{ sid: 'S1', label: 'idea', lang: 'zh' }] });
const js = T.evalJS, ink = 'window.__ink';
const read = '#aiRoot > .reads > .read';
const card = '#qcard[data-kind="readFix"]';
const disk = async () => (await T.apiJson('/api/page?nb=scratch&i=1')).reads.find(r => r.anchor === 'g1');
const file = join(T.DATA, 'corrections.json');
const rows = () => existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : [];
const gray = () => T.text(read);
const tapGray = async () => { const point = await T.centerOf(read); await T.fingerTapAt(...point); };
const setReads = on => js(ink + '.setReads(' + on + ')');
const submit = async () => { await T.tap('#check'); return T.waitSub('S1'); };
const paper = async () => {
  const label = await js(ink + '.readLabels(' + ink + '.S.page)[0]');
  return [label.x + label.w / 2, label.y + label.h / 2];
};

if (await js(ink + '.S.flow')) await js(ink + '.toggleFlow()');
await T.openPage(1);
await T.pen(T.line(140, 330, 210));
await T.pen(T.line(140, 550, 210));
const sub = await submit(), meta = T.metaOf(sub);
T.ok('Page two reached the session with two groups', meta.page === 1 && meta.groups.length === 2);
Object.assign(meta.groups[0], { reco: ['liner', 'linear', '\u8d84\u8c2e', 'unit'], ocr: 'legacy' });
writeFileSync(join(T.DATA, 'submissions', sub.id, 'meta.json'), JSON.stringify(meta));
const reply = async items => T.ok('Reply accepted', (await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items })).ok === true);
await reply([{ type: 'read', anchor: 'g1', text: 'liner' }]);
T.ok('AI reading landed', await T.waitFor(ink + '.S.page.reads.some(r => r.text === "liner")'));
await T.sleep(1100);
const where = await paper();
await T.fingerTapAt(...await T.screenOf(...where));
T.ok('Overlay off ignores a tap at the reading', !(await js(ink + '.S.readsOn')) && !(await T.visible(card)) && !(await T.count(read)));
await setReads(true);
const [cx, cy] = await T.centerOf(read);
await T.cdp('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: cx, y: cy, radiusX: 75, radiusY: 75, id: 1 }] });
await T.cdp('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
await T.sleep(250);
T.ok('Palm contact on a visible reading is ignored', await gray() === 'liner' && !(await T.visible(card)));
await T.fingerTapAt(cx, cy + 21);
T.ok('The same top card shows the reading, group image and unique usable options',
  await T.waitFor('document.querySelectorAll("#qcBody .opts button").length === 2') && await T.visible(card)
  && await T.text('#qcBody .cq .q') === 'liner'
  && equal(await js('[...document.querySelectorAll("#qcBody .opts button")].map(b => b.textContent)'), ['linear', 'unit'])
  && await js('document.querySelector("#qcBody img").naturalWidth > 0 && document.querySelector("#qcard").getBoundingClientRect().top < innerHeight / 2'));
await T.tap('#qcNo');
for (const tool of ['pen', 'red']) {
  await T.tool(tool);
  const [x, y] = await paper(), n = await T.strokes();
  await T.pen([[x, y], [x + 14, y + 4], [x + 28, y + 8]]);
  T.ok(tool + ' writes on the reading', n >= 2 && await T.strokes() === n + 1 && !(await T.visible(card)));
  await tapGray();
  T.ok('Finger just after a pen stroke is ignored', !(await T.visible(card)));
  await T.tap('#toolsUndo');
}
await T.sleep(1100);
await tapGray();
await T.waitFor('document.querySelector("#qcBody .opts button")');
await T.fingerTapAt(...await T.centerOf('#qcBody .opts button'));
await T.saved();
const fixed = await disk(), learned = rows();
T.ok('Candidate immediately updates the label and the saved reading', (await gray()).includes('linear')
  && (await gray()).includes('Corrected') && fixed?.text === 'linear' && fixed.fix?.at > 0 && !!fixed.fix.id);
T.ok('One local example remembers the notebook and original recognition',
  learned.length === 1 && learned[0].guess === 'liner' && learned[0].text === 'linear' && learned[0].nb === 'scratch'
  && learned[0].recognition.includes('linear') && learned[0].t > 0);
await T.reload();
T.ok('Page two still shows the saved correction after reload', await js(ink + '.S.idx === 1')
  && (await gray()).includes('Corrected') && !!fixed?.fix?.id && (await disk())?.fix?.id === fixed.fix.id);
// 灰字关着时按撤销：不能改掉一条看不见的读法（撤销栈刷新后是空的）
await setReads(false);
await T.tap('#toolsUndo');
await T.sleep(400);
const hidden = await disk();
T.ok('Undo with the overlay off leaves the hidden correction alone',
  !!fixed?.fix?.id && hidden?.fix?.id === fixed.fix.id && hidden.text === 'linear'
  && await js(ink + '.S.page.reads.some(r => r.fix && r.text === "linear")'));
await setReads(true);
await T.tap('#toolsUndo');
await T.saved();
T.ok('Undo after reload restores the original reading', await gray() === 'liner' && (await disk())?.text === 'liner' && !(await disk()).fix);
await T.tap('#toolsRedo');
T.ok('Redo restores the correction', (await gray()).includes('Corrected'));
await reply([{ type: 'read', anchor: 'g1', text: 'later guess' }, { type: 'read', text: 'reply landed' }]);
T.ok('A later reply cannot overwrite the correction on unchanged strokes',
  await T.waitFor(ink + '.S.page.reads.some(r => r.text === "reply landed")')
  && (await gray()).includes('linear') && (await gray()).includes('Corrected'));
const first = await submit(), second = await submit();
const notice = 'g1\u300cliner\u300d\u2192\u300clinear\u300d';
T.ok('Only the first submission contains the group-specific correction',
  !!first?.text && !!second?.text && first.id !== second.id && first.text.includes(notice) && !second.text.includes(notice));
await tapGray();
const before = await disk(), oldRows = rows();
await T.tap('#qcBody .cq input');
await T.cdp('Input.insertText', { text: 'discard this' });
await T.tap('#qcNo');
T.ok('Keep as is closes the card without changing the reading or example',
  !(await T.visible(card)) && !!before?.fix?.id && equal(await disk(), before) && oldRows.length === 1 && equal(rows(), oldRows));

await tapGray();
await T.tap('#qcBody .cq input');
await T.cdp('Input.insertText', { text: 'slope' });
await T.tap('#confirmOk');
await T.saved();
const typed = await disk();
T.ok('Text supplied by the handwriting field is saved and learned', typed?.text === 'slope'
  && typed.fix?.guess === 'linear' && (await gray()).includes('Corrected')
  && rows().some(row => row.nb === 'scratch' && row.guess === 'linear' && row.text === 'slope'));

await reply([{ type: 'note', anchor: 'g2', text: 'note' }, { type: 'write', anchor: 'g1', fold: true, text: 'long answer' }]);
T.ok('Folded answer and note landed', await T.waitFor(ink + '.S.page.ai.length === 2'));
await js(ink + '.S.aiQueue');
const note = await js(ink + '.S.page.ai.find(a => a.type === "note")');
const badge = await js(ink + '.S.page.ai.find(a => a.type === "write")');
async function tapOverlap(point, id, kind) {
  // 把灰字的显示位置移到真实批注的点按范围，保证同一下确实能命中两者。
  const p = await T.screenOf(...point);
  const aligned = await js(`(() => { const label = document.querySelector(${JSON.stringify(read)});
    const b = label.getBBox();
    label.setAttribute('transform', 'translate(' + (${point[0]} - b.x - b.width / 2) + ' ' + (${point[1]} - b.y - b.height / 2) + ')');
    const r = label.getBoundingClientRect();
    return r.width > 0 && r.left <= ${p[0]} && r.right >= ${p[0]} && r.top <= ${p[1]} && r.bottom >= ${p[1]};
  })()`);
  await T.fingerTapAt(...p);
  T.ok(kind + ' takes priority over the reading', aligned && !!id && await T.visible('#answerCard')
    && await js(ink + '.S.card?.id') === id && !(await T.visible(card)));
}
await tapOverlap(badge.at, badge.id, 'Badge');
await js(ink + '.closeCard()');
await tapOverlap([note.lay.x + 6, note.lay.y + 12], note.id, 'Short note');
await T.tap('#acSpread');
const dot = await js(ink + '.S.page.ai.find(a => a.type === "note").dot');
await js(ink + '.closeCard()');
await tapOverlap(dot.at, note.id, 'Blue dot');
await T.finish();
