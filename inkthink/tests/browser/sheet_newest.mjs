import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'sheet_newest' });
await T.tool('red');
// 横线之间至少留 90 个纸面单位，换行时也隔开，免得相邻两笔并成一组。
for (let i = 0; i < 17; i++) {
  const x = 100 + (i % 4) * 200;
  const y = 100 + Math.floor(i / 4) * 95;
  await T.pen(T.line(x, y, 75));
}
// 连写「对吗」，和最后一条横线隔开，两个字的笔画彼此靠近。
const question = [
  [[330, 480], [344, 480], [329, 501]], [[331, 486], [344, 498]],
  [[344, 483], [361, 483]], [[355, 476], [355, 502], [350, 500]], [[345, 488], [350, 493]],
  [[368, 481], [368, 496]], [[368, 481], [380, 481], [380, 496]], [[368, 496], [380, 496]],
  [[383, 478], [398, 478], [395, 489]], [[385, 482], [383, 491], [400, 491], [397, 502], [392, 501]],
  [[382, 497], [394, 497]],
];
for (const points of question) await T.pen(points);
await T.saved();
await T.tap('#check');
const sub = await T.waitSub('S1', 80);
const meta = sub && T.metaOf(sub);
const groups = meta?.groups || [];
const last = groups.at(-1);
T.ok('17 组红色横线之后是新写的「对吗」', groups.length === 18 &&
  groups.slice(0, -1).every(g => g.red && g.n === 1) && last.red && last.n === question.length, groups.map(g => [g.id, g.n]));
T.ok('最后写的红字在第一张字帖上', !!last && meta.sheets?.[0]?.groups.includes(last.id), meta?.sheets);
T.ok('这次投递存下了第一张字帖', !!sub && existsSync(join(T.DATA, 'submissions', sub.id, 'sheet.png')));
await T.finish();
