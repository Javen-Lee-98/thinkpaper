// 没开离线副本时，带着走的本子一个字节都不往平板多存（2026-12-13 第四步第一批阶段 2b）：在 http://127.0.0.1 上打开（没开「出门也能用」），
// 开几本、写字、加页，平板上没有 inkthink-offline 这个库，也没有带着走用的 localStorage 键；「⋯」里没有「带着走」。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_carry_off；有一项不对退出码 1。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-carry-off' });
const js = T.evalJS;
const P1 = (await T.apiJson('/api/notebook/new', { method: 'POST', body: JSON.stringify({ title: '甲' }) })).id;
await T.go();
await T.pen(T.line(120, 300, 150));
T.ok('（草稿本写了一笔、存上了）', await T.saved(), null);
await T.openNotebook(P1, 0);
await T.pen(T.line(120, 300, 150));
T.ok('（另一本也写了、存上了）', await T.saved(), null);
await js(`document.querySelector('#barAdd').click()`);
T.ok('（加了一页）', await T.waitFor('window.__ink.S.nb.pages === 2', 5000), null);
T.ok('离线副本没开', !(await js('window.__ink.carryOn()')), null);
const dbs = await js(`indexedDB.databases().then((d) => d.map((x) => x.name))`);
T.ok('平板上没有 inkthink-offline 这个库', !dbs.includes('inkthink-offline'), dbs);
const keys = await js(`Object.keys(localStorage).filter((k) => /^inkthink\\.(carry|offCfg|offDb|offOps|offPersist)$/.test(k))`);
T.ok('没有带着走用的 localStorage 键', keys.length === 0, keys);
if ((await T.visible('#drawer')) !== true) await T.tap('#nbChip', 500);
await T.tap(`#nbList .nb-item[data-nb=${JSON.stringify(P1)}] .nb-more`, 400);
const items = await js(`[...document.querySelectorAll('#nbMenu button')].map((b) => b.dataset.act)`);
T.ok('「⋯」里没有「带着走」', items.includes('pad') && !items.includes('carry'), items);
await T.finish();
