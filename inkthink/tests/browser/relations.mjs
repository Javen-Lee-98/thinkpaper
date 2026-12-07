// 用真实落笔时间交一次；按笔画 id 找到组，再逐行核对关系两端，避免别组的同一句话蒙混过关。
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'relations' });
if (await T.evalJS('window.__ink.S.flow')) {
  await T.evalJS('window.__ink.toggleFlow()');
  await sleep(800);
}
await T.tool('pen');

async function draw(points) {
  await T.pen(points, 80);
  return T.evalJS('window.__ink.S.page.strokes.at(-1).id');
}

async function word(x, y) {
  // 手写 how，三个字母各一笔。
  const letters = [
    [[0, 0], [0, 18], [1, 10], [5, 8], [7, 10], [7, 18]],
    [[18, 9], [14, 8], [12, 13], [14, 17], [18, 16], [19, 11], [17, 9]],
    [[23, 8], [25, 18], [29, 11], [32, 18], [36, 8]],
  ];
  const ids = [];
  for (const path of letters) ids.push(await draw(path.map(([u, v]) => [x + u, y + v])));
  return ids;
}

const first = await word(100, 100);
const circled = await word(300, 100);
const underlined = await word(100, 250);
const asked = await word(300, 250);
await sleep(31000);
const extra = [await draw([[149, 100], [149, 118], [150, 110], [155, 108], [157, 118]])];
const circle = [await draw([[283, 82], [352, 82], [352, 137], [283, 137], [283, 82]])];
const line = [await draw(T.line(90, 277, 68))];
await T.tool('red');
const question = await word(300, 279);
question.push(await draw([[340, 284], [343, 280], [348, 281], [349, 285], [344, 289], [344, 292]]));
question.push(await draw([[344, 296], [345, 297]]));
await T.saved();
await T.tap('#check');
const sub = await T.waitSub('S1', 80);
const groups = sub ? T.metaOf(sub).groups : [];
function group(ids) {
  return groups.find((g) => g.ids.length === ids.length && ids.every((id) => g.ids.includes(id)))?.id;
}
function check(label, ids, target, sentence) {
  const self = group(ids), other = group(target);
  const row = sub?.text.split('\n').find((s) => s.startsWith(self + '｜'));
  T.ok(label, Boolean(self && other && row?.endsWith('｜' + sentence(other))), { self, other, row });
}
check('补字在第一行右侧', extra, first, (g) => `回头补写，写在 ${g} 右侧`);
check('圈住另一组', circle, circled, (g) => `圈住 ${g}`);
check('下划线贴着字底', line, underlined, (g) => `画在 ${g} 下方`);
check('红笔问题在所问行的正下方', question, asked, (g) => `在 ${g} 正下方`);
await T.finish();
