import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'zoom_block' });
// 让全页典型字高超过拼接门槛，但远处新写的问题仍是小字，才能独立检验原有放大图。
for (let i = 0; i < 8; i++) {
  const x = 160 + i * 7;
  await T.pen([[x, 260], [x + 4, 290], [x + 1, 323], [x + 5, 342]], 100);
}
// 先手动缩放以退出适配宽度，让第二处落笔和纸长大后都还在视野里。
await T.cdp('Input.dispatchMouseEvent', {
  type: 'mouseWheel', x: 400, y: 400, deltaX: 0, deltaY: 60, modifiers: 2,
});
await T.sleep(500);
await T.evalJS(`(() => {
  const S = window.__ink.S;
  S.view = { s: S.fitS * 0.4, tx: 65, ty: 120 };
  window.dispatchEvent(new Event('resize'));
})()`);
await T.sleep(600);
await T.pen(T.line(2020, 2150, 90));
await T.saved();
await T.tap('#check');
const first = await T.waitSub('S1', 80);
const before = first && T.metaOf(first);
T.ok('两处黑笔把纸撑大，第一次交稿整页图已缩小', before?.groups.length === 2 && before.crop.scale < 0.75, before?.crop);

await T.tool('red');
// 在右下角的黑笔旁写「对吗」，每一笔都用页面坐标。
const question = [
  [[2020, 2200], [2037, 2200], [2021, 2222]], [[2021, 2207], [2037, 2220]],
  [[2039, 2204], [2058, 2204]], [[2052, 2195], [2052, 2223], [2047, 2221]],
  [[2040, 2208], [2045, 2214]], [[2065, 2200], [2065, 2217]],
  [[2065, 2200], [2076, 2200], [2076, 2217], [2065, 2217]],
  [[2081, 2196], [2099, 2196], [2096, 2209]], [[2083, 2201], [2081, 2211], [2100, 2211], [2097, 2223], [2092, 2221]],
  [[2080, 2218], [2091, 2218]],
];
for (const points of question) await T.pen(points);
await T.saved();
await T.tap('#check');
const second = await T.waitSub('S1', 80);
const meta = second && T.metaOf(second);
const zoom = meta?.zooms?.[0];
const red = meta?.groups.filter(g => g.red) || [];
T.ok('第二次单页投递只有一张放大图', !!second && second.id !== first?.id && meta.zooms?.length === 1 &&
  zoom.file === 'zoom.png', meta?.zooms);
T.ok('放大范围包住整句红笔', !!zoom && red.length > 0 && red.reduce((n, g) => n + g.n, 0) === question.length &&
  red.every(g => zoom.groups.includes(g.id) && zoom.clip[0] <= g.bbox[0] && zoom.clip[1] <= g.bbox[1] &&
    zoom.clip[2] >= g.bbox[2] && zoom.clip[3] >= g.bbox[3]), red);
const dir = second && join(T.DATA, 'submissions', second.id);
T.ok('投递目录里有 zoom.png', !!dir && existsSync(join(dir, 'zoom.png')));
// 只认「放大：」那一行里的文件名，不拿整条路径去比：整套测试的临时目录在系统临时文件夹里，
// 那里的路径有长短两种写法（Windows 的 8.3 短文件名和完整文件名），服务写的和测试拼的不一定是同一种（2026-11-25 整套测试里因此没过）。
const zoomLines = dir ? readFileSync(join(dir, 'message.txt'), 'utf8').split('\n').filter((line) => line.startsWith('- 放大：')) : [];
T.ok('消息单列放大图', zoomLines.length === 1 && /[\\/]zoom\.png（/.test(zoomLines[0]) && zoomLines[0].includes(second.id), zoomLines);
await T.finish();
