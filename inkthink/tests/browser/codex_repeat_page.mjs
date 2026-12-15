// 同一页连续交三次：核对重载后的页面、交给 AI 的文本、裁图和作者。
import { execFileSync } from 'node:child_process';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const sid = 'codex-repeat';
const T = await boot({ name: 'codex-repeat', sessions: [], open: false });
const hello = () => T.post('/bridge/hello', { sid, ai: 'Codex', label: 'paper', cwd: T.ROOT });
await hello();
await T.apiJson('/api/notebook/target', { method: 'POST', body: JSON.stringify({ nb: 'scratch', sid }) });
await T.go();
const previous = [];
// 逐条在其排版框内找蓝色像素。这里固定不旋转，无需转换页朝向。
const pixels = `
import json, sys
from PIL import Image
from pathlib import Path
d = Path(sys.argv[1])
m = json.loads((d / 'meta.json').read_text('utf8'))
c = m['crop']
with Image.open(d / 'crop.jpg') as im:
    result = []
    for a in m['reader_context']['ai']:
        l = a['lay']
        x, y = (l['x']-c['x0'])*c['scale'], (l['y']-c['y0'])*c['scale']
        tile = im.crop((round(x),round(y),round(x+l['w']*c['scale']),round(y+l['h']*c['scale'])))
        result.append(any(b-r>40 and b-g>15 for r,g,b in (tile.getpixel((x,y)) for y in range(tile.height) for x in range(tile.width))))
print(json.dumps(result))
`;
for (let round = 1; round <= 3; round++) {
  await hello();
  await T.tool('red');
  await T.pen(T.line(150, 100 + round * 140, 95));
  await T.tap('#check');
  const sub = await T.waitSub(sid, 60);
  if (!sub) throw new Error('第 ' + round + ' 轮未到达');
  const meta = T.metaOf(sub);
  const prior = meta.reader_context.ai;
  T.ok('第 ' + round + ' 轮消息逐条引用已保存的批注',
    prior.length === previous.length && meta.prev_ids.length === previous.length &&
    previous.every((a, i) => meta.prev_ids[i] === a.id && sub.text.includes(a.text) &&
      prior[i].id === a.id && prior[i].author?.sid === sid && prior[i].author.ai === 'Codex'));
  const shown = JSON.parse(execFileSync(PY, ['-c', pixels, join(T.DATA, 'submissions', sub.id)], { encoding: 'utf8' }));
  T.ok('第 ' + round + ' 轮裁图里有每条已展开的蓝字', shown.length === previous.length && shown.every(Boolean));
  const text = 'Round ' + round;
  const reply = await T.post('/bridge/reply', { sid, submission: sub.id, items: [
    { type: 'note', anchor: meta.groups.at(-1).id, text },
  ] });
  T.ok('第 ' + round + ' 次回写进入该页', reply.ok && await T.waitFor('window.__ink.S.page.ai.length === ' + round));
  await T.evalJS('window.__ink.S.aiQueue.then(() => true)');
  await T.saved();
  const disk = T.pageFile('scratch', 0).ai;
  T.ok('第 ' + round + ' 次落盘保留本次投递、文本和作者',
    disk.length === round && disk.at(-1).req === sub.id && disk.at(-1).text === text &&
    disk.at(-1).author?.sid === sid && disk.at(-1).author.ai === 'Codex');
  previous.push(disk.at(-1));
  await T.reload();
  const live = await T.evalJS('window.__ink.S.page.ai.map(a => [a.id, a.text, a.author])');
  T.ok('第 ' + round + ' 次刷新后各条批注及作者一致', live.length === round &&
    previous.every((a,i) => live[i][0] === a.id && live[i][1] === a.text && live[i][2]?.sid === sid && live[i][2].ai === 'Codex'));
}
// 一台浏览器刚把批注排到纸上，还未 PUT，另一页签先成功存页。
// 复现「回写成功」但下一轮主页面缺一条的路径。
await hello();
let held = null;
T.onCdp('Fetch.requestPaused', p => {
  if (p.request.method === 'PUT' && !held) held = p.requestId;
  else T.cdp('Fetch.continueRequest', {requestId: p.requestId}).catch(() => {});
});
await T.cdp('Fetch.enable', {patterns: [{urlPattern: '*/api/page?*', requestStage: 'Request'}]});
const conflictText = 'Conflict note';
await T.post('/bridge/reply', {sid, submission: previous.at(-1).req, items: [
  {type: 'note', text: conflictText, anchor: 'g1'},
]});
for (let i = 0; i < 100 && !held; i++) await T.sleep(100);
if (!held) throw new Error('未截获带新批注的存盘请求');
const newer = T.pageFile('scratch', 0);
const saved = await T.api('/api/page?nb=scratch&i=0', {
  method: 'PUT', headers: {'X-Client': 'another-tab'}, body: JSON.stringify(newer),
});
T.ok('另一客户端先成功保存新版本', saved.ok);
await T.cdp('Fetch.continueRequest', {requestId: held});
await T.cdp('Fetch.disable');
const conflicts = join(T.DATA, 'conflicts');
for (let i = 0; i < 100 && !(existsSync(conflicts) && readdirSync(conflicts).length); i++) await T.sleep(100);
const copies = existsSync(conflicts) ? readdirSync(conflicts).map(f => JSON.parse(readFileSync(join(conflicts,f),'utf8'))) : [];
T.ok('冲突副本保留了刚落下的蓝字及其 Codex 作者', copies.some(p =>
  p.ai.some(a => a.text === conflictText && a.author?.sid === sid && a.author.ai === 'Codex')));
T.ok('主页面保留先存成功的三条', T.pageFile('scratch',0).ai.length === 3);
await T.reload();
await hello();
await T.tool('red');
await T.pen(T.line(240, 120, 95));
await T.tap('#check');
const after = await T.waitSub(sid, 60);
T.ok('重载再交页只带主页面的三条', !!after && T.metaOf(after).prev_ids.length === 3 &&
  previous.every(a => after.text.includes(a.text)) && !after.text.includes(conflictText));
await T.finish();
