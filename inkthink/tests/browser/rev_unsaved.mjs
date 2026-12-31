// 存不上时翻走再翻回，看得到没存上的字（2026-12-20 C19 第 ③ 处）：
//   1. 没换版：B 上写的存不上（拦下存页请求，像网断了），翻到 C 再翻回 B：刚写的那一笔还在屏幕上（2026-12-14 修存盘丢字 F4 起就是这样，这里留作回归）
//   2. 换了版：B 上写的存不上，这时原文件在最前面加了一页（X A B C），平板收到「已更新」跟着 B（第 3 页）：刚写的那一笔还在；
//      翻到 C 再翻回 B：还在（以前存盘队列按旧版的键排着，翻回来按新版的键找不到，从电脑上取了没有这一笔的那份）
//   3. 连续阅读（上下页接在一起）时一样：翻走、换回来，那一笔还在
//   4. 能存了：补存到 B 上，A 一个字没动
// 只在无头 Chrome / Edge 和合成输入上验过，没在 iPad 上试过。
// 跑法：node tests/run_browser.mjs <临时目录> --files rev_unsaved.mjs；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'rev-unsaved', open: false });
const js = T.evalJS;
const SRC = join(T.ROOT, 'src'), PDF = join(SRC, '例会.pdf');
mkdirSync(SRC, { recursive: true });
const TITLE = { A: 'Intro: weekend trip planner', B: 'Method: simple travel budget', C: 'Result: total cost 300 yuan',
  X: 'Agenda for today and tomorrow', Y: 'Questions from the last meeting' };
const makePdf = (letters) => execFileSync(PY, ['-c', `import pymupdf as fitz,sys,json
doc=fitz.open()
for t in json.loads(sys.argv[2]):
    p=doc.new_page(width=1000,height=562.5); p.insert_text((60,120),t,fontsize=40)
doc.save(sys.argv[1])`, PDF, JSON.stringify(letters.split('').map((k) => TITLE[k]))]);
const NB = 'book:例会.pdf';
const DIR = join(T.DATA, 'notebooks', 'book-' + createHash('sha1').update('例会.pdf').digest('hex').slice(0, 12));
const inkOf = (key) => { const f = join(DIR, 'page-' + key.slice(1) + '.json'); return existsSync(f) ? JSON.parse(readFileSync(f, 'utf8')).strokes.filter((s) => !s.erasedAt).map((s) => s.id) : []; };
const importPdf = async (letters) => { makePdf(letters); return T.post('/bridge/import', { sid: 'S1', path: PDF }); };
const state = async () => { await T.waitFor(`window.__ink.S.page`); return js(`(() => { const S = window.__ink.S;
  return { idx: S.idx, pages: S.nb.pages, gen: S.nb.gen, ink: S.page ? S.page.strokes.filter((s) => !s.erasedAt).map((s) => s.id) : [] }; })()`); };
const write = async (y) => { await T.pen(T.line(200, y, 260)); return js(`window.__ink.S.page.strokes.at(-1).id`); };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

let failPut = false;
const putUrls = [];
T.onCdp('Fetch.requestPaused', (p) => {
  if (p.request.method === 'PUT' && /\/api\/page\?/.test(p.request.url)) putUrls.push(p.request.url);
  if (failPut && p.request.method === 'PUT' && /\/api\/page\?/.test(p.request.url)) {
    T.cdp('Fetch.failRequest', { requestId: p.requestId, errorReason: 'ConnectionRefused' }).catch(() => {});
    return;
  }
  T.cdp('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
});

T.ok('准备：导入成一本 3 页的书', (await importPdf('ABC')).pages === 3);
await T.go();
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/page*', requestStage: 'Request' }] });
await T.openNotebook(NB, 0);
if (await js('window.__ink.S.flow')) { await js('window.__ink.toggleFlow()'); await T.sleep(600); } // 1、2 用单页
const a1 = await write(400);
await T.openNotebook(NB, 1);
const b1 = await write(400);
T.ok('准备：A、B 上各一笔，存好了', await T.saved(12000) && same(inkOf('p0000'), [a1]) && same(inkOf('p0001'), [b1]));

// ---- 1. 没换版：存不上，翻走再翻回
failPut = true;
const b2 = await write(470);
await T.sleep(1500);
await T.openPage(2);
await T.openPage(1);
let s = await state();
T.ok('没换版：翻到 C 再翻回 B，没存上的那一笔还在', s.idx === 1 && same(s.ink, [b1, b2]), s);

// ---- 2. 换了版：存不上，平板收到「已更新」
const up1 = await importPdf('XABC');
T.ok('原地更新成 X A B C', up1.ok && up1.pages === 4, up1);
let ok = await T.waitFor(`window.__ink.S.nb.gen === 1 && window.__ink.S.page`, 15000);
await T.sleep(800);
s = await state();
T.ok('收到「已更新」：停在 B（第 3 页），没存上的那一笔还在', ok && s.idx === 2 && same(s.ink, [b1, b2]), s);
await T.shot('unsaved-2-after-update.png');
await T.openPage(3);
await T.openPage(2);
s = await state();
T.ok('换了版：翻到 C 再翻回 B，没存上的那一笔还在', s.idx === 2 && same(s.ink, [b1, b2]), s);
await T.shot('unsaved-2-back.png');
const mark = putUrls.length;
const b3 = await write(540);
s = await state();
T.ok('接着写：两笔都在、新写的接在后面', same(s.ink, [b1, b2, b3]), s);
await T.sleep(2500);
const tried = putUrls.slice(mark);
T.ok('接着写的按新版的键和 gen 存（p0002、1），不按旧版的', tried.length > 0 && /&key=p0002&gen=1(&seq=\d+)?$/.test(tried.at(-1)), tried);

// ---- 3. 连续阅读：再换一次版（Y X A B C），存不上，翻走、换回来
await js('window.__ink.toggleFlow()');
await T.sleep(1500);
const up2 = await importPdf('YXABC');
T.ok('原地更新成 Y X A B C', up2.ok && up2.pages === 5, up2);
ok = await T.waitFor(`window.__ink.S.nb.gen === 2 && window.__ink.S.page`, 15000);
await T.sleep(1200);
s = await state();
T.ok('连续阅读：收到「已更新」后停在 B（第 4 页），那几笔都在', ok && s.idx === 3 && same(s.ink, [b1, b2, b3]), s);
await T.openPage(1);
await T.openPage(3);
s = await state();
T.ok('连续阅读：翻走再翻回 B，那几笔都在', s.idx === 3 && same(s.ink, [b1, b2, b3]), s);

// ---- 4. 能存了
failPut = false;
ok = await T.saved(15000);
T.ok('能存了：补存到 B（新键 p0003）上，A（p0002）一个字没动', ok && same(inkOf('p0003'), [b1, b2, b3]) && same(inkOf('p0002'), [a1]), [inkOf('p0002'), inkOf('p0003')]);

T.ok('页面没有报错', !T.errors.length, T.errors);
await T.finish();
