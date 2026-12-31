// 取某一页的蓝字还在路上时，把那一页删掉：蓝字不落到顶上来的那一页上；点「还原」，那一页回来，蓝字也落在它上面。
//   1. 文档 A B C 停在 B，AI 写回 B，取蓝字的请求挂着；删掉 B，C 顶上来；请求回来了，切到后台再回来：C 上没有这条蓝字
//   2. 点提示里的「还原」：B 回来，蓝字在 B 上，存到了电脑上
//   3. 蓝字又在路上时删掉 A（B 往前挪一页），问「B 现在在第几页」时再删掉 B：蓝字也不落到顶上来的 C 上；还原 B，蓝字落在 B 上
//   4. 蓝字在路上时删掉 B、又去了别的本子：回来打开这一本，也不落到 C 上
// 只在无头 Chrome / Edge 和合成输入上验过，没在 iPad 上试过。
// 跑法：node tests/run_browser.mjs <临时目录> --files page_ops_pending.mjs；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'page-ops-pending', open: false });
const js = T.evalJS;
const SRC = join(T.ROOT, 'src'), PDF = join(SRC, '例会.pdf');
mkdirSync(SRC, { recursive: true });
execFileSync(PY, ['-c', `import pymupdf as fitz,sys
doc=fitz.open()
for t in ('Intro: weekend trip planner','Method: simple travel budget','Result: total cost 300 yuan'):
    p=doc.new_page(width=1000,height=562.5); p.insert_text((60,120),t,fontsize=40)
doc.save(sys.argv[1])`, PDF]);
const NB = 'book:例会.pdf', M = 'B 页的批注';
const onScreen = () => js(`window.__ink.S.page.ai.some((a) => a.text === ${JSON.stringify(M)})`);
const has = async (i) => ((await T.apiJson('/api/page?nb=' + encodeURIComponent(NB) + '&i=' + i)).ai || []).some((a) => a.text === M);
const key = () => js(`window.__ink.S.nb.pageInfo[window.__ink.S.idx].key`);

let hold = false, holdAt = false;
const held = [], heldAt = [];
T.onCdp('Fetch.requestPaused', (p) => {
  if (hold && /\/api\/pending\?/.test(p.request.url)) { held.push(p); return; }
  if (holdAt && /\/api\/notebook\?.*key=/.test(p.request.url)) { heldAt.push(p); return; }
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});

T.ok('准备：导入成一本 3 页的书', (await T.post('/bridge/import', { sid: 'S1', path: PDF })).pages === 3);
await T.go();
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/pending*', requestStage: 'Response' }, { urlPattern: '*/api/notebook*', requestStage: 'Response' }] }); // 服务已经取走，回话挂在路上
await T.openNotebook(NB, 1);
if (await js('window.__ink.S.flow')) { await js('window.__ink.toggleFlow()'); await T.sleep(600); }
await T.tool('red'); await T.pen(T.line(200, 300, 260)); await T.tool('pen');
await T.saved(12000);
await js('window.__ink.send()');
const sub = await T.waitSub('S1', 60);
const red = sub && T.metaOf(sub).groups.filter((g) => g.red).at(-1);
T.ok('交给 AI 的是 B', Boolean(red) && T.metaOf(sub).page_key === 'p0001');

// ---- 1. 取蓝字的回话还在路上，删掉 B
hold = true;
await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items: [{ type: 'note', anchor: red.id, text: M }] });
const t0 = Date.now(); while (!held.length && Date.now() - t0 < 8000) await T.sleep(100);
T.ok('（取 B 的蓝字，回话挂住了）', held.length > 0, held.length);
await T.tap('#nbChip', 800);
await js(`document.querySelector('#actDelPage').scrollIntoView({ block: 'center' })`);
await T.tap('#actDelPage', 900);
T.ok('删掉了 B，C 顶上来', await T.waitFor(`window.__ink.S.nb.pages === 2 && window.__ink.S.page`, 15000) && (await key()) === 'p0002', await key());
hold = false;
for (const p of held.splice(0)) await T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
await T.sleep(1200);
await js(`document.dispatchEvent(new Event('visibilitychange'))`); // 切出去再回来：会把手上没落下的再落一次
await js(`window.dispatchEvent(new Event('focus'))`);
await T.sleep(2000);
await T.saved(12000);
T.ok('B 的蓝字没有落在 C 上', !(await onScreen()) && !(await has(1)), [await onScreen(), await has(1)]);

// ---- 2. 还原
T.ok('屏幕上方有「还原」', (await T.text('#toast button')) === '还原', await T.text('#toast'));
await T.tap('#toast button', 1200);
await T.waitFor(`window.__ink.S.nb.pages === 3 && window.__ink.S.page`, 15000);
T.ok('还原回来的是 B，平板停在它上面', (await key()) === 'p0001', await key());
T.ok('B 的蓝字落在 B 上', await T.waitFor(`window.__ink.S.page.ai.some((a) => a.text === ${JSON.stringify(M)})`, 10000), await onScreen());
await T.saved(12000);
T.ok('存到了电脑上，只在 B 上', (await has(1)) && !(await has(0)) && !(await has(2)), [await has(0), await has(1), await has(2)]);
await T.shot('restored.png');
// ---- 3、4 用的
const free = async (rows) => { for (const p of rows.splice(0)) await T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {}); };
const until = async (f, ms = 8000) => { const t = Date.now(); while (!f() && Date.now() - t < ms) await T.sleep(100); return f(); };
const del = async (left) => { if (!(await T.visible('#drawer'))) await T.tap('#nbChip', 800); await js(`document.querySelector('#actDelPage').scrollIntoView({ block: 'center' })`); await T.tap('#actDelPage', 900);
  return T.waitFor(`window.__ink.S.nb.pages === ${left} && window.__ink.S.page`, 15000); };
const shown = (text) => js(`window.__ink.S.page.ai.some((a) => a.text === ${JSON.stringify(text)})`);
const back = async () => { await js(`document.dispatchEvent(new Event('visibilitychange'))`); await T.sleep(2000); };

// ---- 3. 重新找页码的时候又删了一页
const M2 = 'B 页的第二条';
hold = true;
await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items: [{ type: 'note', anchor: red.id, text: M2 }] });
T.ok('（取第二条，回话挂住了）', await until(() => held.length > 0), held.length);
await T.openPage(0);
T.ok('删掉 A，眼前是 B', await del(2) && (await key()) === 'p0001', await key());
holdAt = true;
hold = false;
await free(held);
T.ok('（问 B 在第几页，回话挂住了）', await until(() => heldAt.length > 0), heldAt.length);
T.ok('又删掉 B，眼前是 C', await del(1) && (await key()) === 'p0002', await key());
holdAt = false;
await free(heldAt);
await T.sleep(1500);
await back();
T.ok('第二条没有落在 C 上', !(await shown(M2)), await key());
await T.tap('#toast button', 1200);
await T.waitFor(`window.__ink.S.nb.pages === 2 && window.__ink.S.page`, 15000);
T.ok('还原 B：第二条落在 B 上', (await key()) === 'p0001' && await T.waitFor(`window.__ink.S.page.ai.some((a) => a.text === ${JSON.stringify(M2)})`, 12000), await key());

// ---- 4. 删了以后去了别的本子
const M3 = 'B 页的第三条';
await T.saved(12000);
hold = true;
await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items: [{ type: 'note', anchor: red.id, text: M3 }] });
T.ok('（取第三条，回话挂住了）', await until(() => held.length > 0), held.length);
T.ok('删掉 B，眼前是 C', await del(1) && (await key()) === 'p0002', await key());
hold = false;
await T.openNotebook('scratch', 0);
await free(held);
await T.sleep(1200);
await T.openNotebook(NB, 0);
await back();
T.ok('回来打开这一本：第三条没有落在 C 上', (await key()) === 'p0002' && !(await shown(M3)), await key());

T.ok('页面没有报错', !T.errors.length, T.errors);
await T.finish();
