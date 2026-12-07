import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { APP, boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'prep_reco' });
// 独立查测试服务所用解释器的本机识别包，不能用「没有命中」来判定本机不支持。
const available = execFileSync(PY, ['-c', `import recognize as r
recs = list(r.InkRecognizerContainer().get_recognizers()) if r.AVAILABLE else []
print(int(any(r._find(recs, lang) is not None for lang in r.NAMES)))`],
  { cwd: APP, encoding: 'utf8' }).trim() === '1';
function checkReco(label, passed) {
  if (available) T.ok(label, passed);
  else T.known(label, false, '测试解释器没有可用的 Windows 中英文手写识别器');
}
async function wheel(deltaY, modifiers = 0) {
  const { x, y } = await T.evalJS(`(() => {
    const r = document.querySelector('#stage').getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  })()`);
  await T.cdp('Input.dispatchMouseEvent', { type: 'mouseWheel', x, y, deltaX: 0, deltaY, modifiers });
  await T.sleep(250);
}
function position(fraction) {
  return T.evalJS(`(() => {
    const stage = document.querySelector('#stage'), v = window.__ink.S.view;
    return [(stage.clientWidth * 0.45 - v.tx) / v.s, (stage.clientHeight * ${fraction} - v.ty) / v.s];
  })()`);
}
async function writeWord([x, y]) {
  // 三笔写一个 H，回头补在字里的短笔能并回原来的组。
  await T.pen([[x, y], [x, y + 28]]);
  await T.pen([[x + 22, y], [x + 22, y + 28]]);
  await T.pen([[x, y + 14], [x + 22, y + 14]]);
}
async function send() {
  assert.ok(await T.saved());
  assert.ok(await T.tap('#check'));
  const sub = await T.waitSub('S1', 120);
  assert.ok(sub?.id);
  return T.metaOf(sub);
}

await T.evalJS("document.querySelector('#segFit [data-v=page]').click()");
await wheel(-75, 2);
await T.tool('pen');
const first = await position(0.34), second = await position(0.62);
await writeWord(first);
await writeWord(second);
assert.ok(await T.saved());
await wheel(320);
const [nx, ny] = await position(0.76);
await T.pen([[nx, ny], [nx + 10, ny - 12], [nx + 20, ny + 5]]);
assert.ok(await T.saved());
const { strokes } = await T.apiJson('/api/page?nb=scratch&i=0');
assert.equal(strokes.length, 7);
assert.ok(strokes.slice(0, 6).every(s => s.vw && JSON.stringify(s.vw) === JSON.stringify(strokes[0].vw)));
assert.notDeepEqual(strokes[6].vw.clip, strokes[0].vw.clip);
await T.sleep(4000);
assert.ok(!(await T.poll('S1')));
const original = await send();
assert.deepEqual(original.groups.map(g => g.ids.length), [3, 3, 1]);
assert.ok(Array.isArray(original.reco_prepared));
checkReco('换窗口后第一、二组都用了先认的候选',
  original.reco_prepared.slice().sort().join() === 'g1,g2' &&
  original.groups.slice(0, 2).every(g => g.reco?.length && g.reco_lang));

await wheel(-320);
await T.pen([[first[0] + 5, first[1] + 14], [first[0] + 10, first[1] + 17]]);
const edited = await send();
assert.notEqual(edited.id, original.id);
const changed = edited.groups.find(g => g.ids?.includes(strokes[0].id));
assert.ok(changed?.inSel && changed.ids.length === 4);
checkReco('原处补了一笔的组在第二次交稿时重新认字',
  !edited.reco_prepared.includes(changed.id) && changed.reco?.length && changed.reco_lang);
await T.finish();
