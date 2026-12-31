// 文档换版以后平板跟着原来那一页（2026-12-20 C19 第 ① 处，《产品定义》177「刚存过的那一页重新打开后还停在它上面」）：
//   1. 收到「已更新」：整本重新打开，停在 B 在新版里的位置（第 3 页），不是原来的页码（第 2 页，现在是 A）
//   2. 收到「已更新」、B 在新版里没了：屏幕上方说明，停在原来位置附近的那一页
//   3. 平板没收到「已更新」时交稿，那一页在新版里没了：服务回 410 bookChanged——不当成原对话断开、不弹「发往哪个对话」，
//      屏幕上方说明，整本重新打开成新版，不一直「正在发送」
//   4. 平板没收到「已更新」、存字或翻页时发现换了版（syncOrder）：重新打开，跟着眼前那一页（这一页没存过、手上还是旧版的键）
//   5. 别的设备上撤回了一次修改（「已撤回」事件，这里把「已更新」改成它送来）：同样跟着原来那一页
//   6. 平板上自己点「更新这本」：同样跟着原来那一页
//   7. 英文界面：新加的几句都有英文
// 只在无头 Chrome / Edge 和合成输入上验过，没在 iPad 上试过。
// 跑法：node tests/run_browser.mjs <临时目录> --files rev_follow.mjs；有一项不对退出码 1。
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'rev-follow', open: false });
const js = T.evalJS;
const SRC = join(T.ROOT, 'src'), PDF = join(SRC, '例会.pdf');
mkdirSync(SRC, { recursive: true });
const TITLE = { A: 'Intro: weekend trip planner', B: 'Method: simple travel budget', C: 'Result: total cost 300 yuan', D: 'Discussion of the open issues',
  X: 'Agenda for today and tomorrow', Y: 'Questions from the last meeting', Z: 'Appendix with the extra tables', W: 'Warm up before we start' };
const makePdf = (letters) => execFileSync(PY, ['-c', `import pymupdf as fitz,sys,json
doc=fitz.open()
for t in json.loads(sys.argv[2]):
    p=doc.new_page(width=1000,height=562.5); p.insert_text((60,120),t,fontsize=40)
doc.save(sys.argv[1])`, PDF, JSON.stringify(letters.split('').map((k) => TITLE[k]))]);
const NB = 'book:例会.pdf';
const importPdf = async (letters) => { makePdf(letters); return T.post('/bridge/import', { sid: 'S1', path: PDF }); };
const state = async () => { await T.waitFor(`window.__ink.S.page`); return js(`(() => { const S = window.__ink.S;
  return { idx: S.idx, pages: S.nb.pages, gen: S.nb.gen, ink: S.page ? S.page.strokes.filter((s) => !s.erasedAt).map((s) => s.id) : [] }; })()`); };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const watchToasts = () => js(`(() => { window.__toasts = []; if (window.__toastObs) return 1; window.__toastObs = new MutationObserver(() => {
  const t = document.querySelector('#toast'); if (!t.hidden && t.firstChild) window.__toasts.push(t.firstChild.textContent); });
  window.__toastObs.observe(document.querySelector('#toast'), { childList: true, characterData: true, subtree: true, attributes: true }); return 1; })()`);
const toasts = () => js(`window.__toasts.slice()`);
const write = async (y) => { await T.pen(T.line(200, y, 260)); return js(`window.__ink.S.page.strokes.at(-1).id`); };
const GONE = /刚才那页已不在新版里，已切到第 (\d+) 页/;

// /api/events 的回话：mode 'drop' 把「已更新」「已撤回」拿掉（平板收不到）；'undone' 把「已更新」改成「已撤回」送来
let mode = '';
T.onCdp('Fetch.requestPaused', async (p) => {
  const id = p.requestId;
  if (p.responseStatusCode !== undefined && /\/api\/events\?/.test(p.request.url) && mode) {
    try {
      const r = await T.cdp('Fetch.getResponseBody', { requestId: id });
      const d = JSON.parse(r.base64Encoded ? Buffer.from(r.body, 'base64').toString('utf8') : r.body);
      d.events = (d.events || []).flatMap((e) => (e.type !== 'updated' && e.type !== 'undone' ? [e] : mode === 'drop' ? []
        : [{ type: 'undone', nb: e.nb, old: e.old, seq: e.seq }]));
      const headers = (p.responseHeaders || []).filter((h) => !/^content-length$/i.test(h.name));
      await T.cdp('Fetch.fulfillRequest', { requestId: id, responseCode: p.responseStatusCode, responseHeaders: headers,
        body: Buffer.from(JSON.stringify(d), 'utf8').toString('base64') });
    } catch (e) { T.cdp('Fetch.continueRequest', { requestId: id }).catch(() => {}); }
    return;
  }
  T.cdp('Fetch.continueRequest', { requestId: id }).catch(() => {});
});
const setMode = async (m) => { mode = m; await T.hello(); await T.sleep(1500); }; // 正挂着的那次取事件先回来，下一次起照新的办

// ---- 准备：A B C，B 上写一笔
T.ok('准备：导入成一本 3 页的书', (await importPdf('ABC')).pages === 3);
await T.go();
await T.cdp('Fetch.enable', { patterns: [{ urlPattern: '*/api/events*', requestStage: 'Response' }] });
await watchToasts();
await T.openNotebook(NB, 1);
const b1 = await write(400);
T.ok('准备：B 上那一笔存好了', await T.saved(12000));
await T.shot('follow-0-before.png');

// ---- 1. 收到「已更新」：跟着 B
await js(`window.__toasts.length = 0`);
const up1 = await importPdf('XABC');
T.ok('原地更新成 X A B C', up1.ok && up1.pages === 4, up1);
let ok = await T.waitFor(`window.__ink.S.nb.gen === 1 && window.__ink.S.page`, 15000);
await T.sleep(800);
let s = await state();
T.ok('收到「已更新」：重新打开，停在 B 在新版里的位置（第 3 页），B 的字都在', ok && s.idx === 2 && s.pages === 4 && same(s.ink, [b1]), s);
T.ok('屏幕上方说了更新了什么', (await toasts()).some((t) => /《例会》已更新：新增第 1 页/.test(t)), await toasts());
await T.shot('follow-1-updated.png');

// ---- 2. 收到「已更新」、B 在新版里没了：说明，停在附近
await js(`window.__toasts.length = 0`);
const up2 = await importPdf('XAC');
T.ok('原地更新成 X A C（B 没了）', up2.ok && up2.pages === 3, up2);
ok = await T.waitFor(`window.__ink.S.nb.gen === 2 && window.__ink.S.page`, 15000);
await T.sleep(800);
s = await state();
const t2 = await toasts();
T.ok('B 没了：停在原来位置附近的那一页（第 3 页，现在是 C）', ok && s.idx === 2 && s.pages === 3, s);
T.ok('屏幕上方说明那一页在新版里没有了、现在停在第几页', t2.some((t) => GONE.test(t) && t.match(GONE)[1] === '3' && t.includes('已更新')), t2);
await T.shot('follow-2-gone.png');

// ---- 3. 平板没收到「已更新」时交稿，那一页（C）在新版里没了
const c1 = await write(420);
T.ok('准备：C 上写的存好了', await T.saved(12000));
await setMode('drop');
await js(`window.__toasts.length = 0`);
const up3 = await importPdf('XA');
T.ok('原地更新成 X A（C 没了）', up3.ok && up3.pages === 2, up3);
await T.sleep(1500);
T.ok('平板不知道（还是 gen 2）', (await state()).gen === 2);
await js('window.__ink.send()');
ok = await T.waitFor(`window.__ink.S.nb.gen === 3 && window.__ink.S.page && !window.__ink.S.sending`, 15000);
await T.sleep(800);
s = await state();
const t3 = await toasts();
T.ok('交稿碰上 bookChanged：不弹「发往哪个对话」', !(await T.visible('#targetPick')), await T.text('#targetPickHead'));
T.ok('整本重新打开成新版，停在附近一页（第 2 页），按钮不再是「正在发送」', ok && s.pages === 2 && s.idx === 1, s);
T.ok('屏幕上方说明这次没交出去、那一页在新版里没有了', t3.some((t) => t.includes('这次没发出去') && GONE.test(t)), t3);
T.ok('什么都没交给 AI', !(await T.poll('S1')));
T.ok('不说「原对话已断开」', !t3.some((t) => /断开/.test(t)), t3);
await T.shot('follow-3-send-gone.png');
void c1;

// ---- 4. 没收到「已更新」，存字或翻页时发现换了版（syncOrder）：跟着眼前这一页（没存过，手上是旧版的键）
const a1 = await write(440); // 现在是 A（第 2 页）
T.ok('准备：A 上写的存好了', await T.saved(12000));
await js(`window.__toasts.length = 0`);
const up4 = await importPdf('YXA');
T.ok('原地更新成 Y X A', up4.ok && up4.pages === 3, up4);
await T.sleep(1500);
T.ok('平板不知道（还是 gen 3）', (await state()).gen === 3);
await js(`(window.__ink.syncOrder || (() => {}))(window.__ink.S.nb.id), 1`);
ok = await T.waitFor(`window.__ink.S.nb.gen === 4 && window.__ink.S.page`, 15000);
await T.sleep(800);
s = await state();
T.ok('发现换了版：重新打开，停在 A 在新版里的位置（第 3 页）', ok && s.idx === 2 && s.ink.includes(a1), s);
T.ok('屏幕上方说了一句', (await toasts()).includes('这本在别处更新成了新版：已重新打开'), await toasts());

// ---- 5. 别的设备上撤回了一次修改：跟着原来那一页
await setMode('undone');
const up5 = await importPdf('WYXA');
T.ok('（换成 W Y X A，平板收到的是「已撤回」）', up5.ok && up5.pages === 4, up5);
ok = await T.waitFor(`window.__ink.S.nb.gen === 5 && window.__ink.S.page`, 15000);
await T.sleep(800);
s = await state();
T.ok('收到「已撤回」：重新打开，停在 A 在新版里的位置（第 4 页）', ok && s.idx === 3 && s.ink.includes(a1), s);
await setMode('');

// ---- 6. 平板上自己点「更新这本」
await T.sleep(1200);
makePdf('ZWYXA'); // 原文件改了，没人导入
await T.reload();
await watchToasts();
await T.openNotebook(NB, 3);
T.ok('准备：在 A（第 4 页）上，右上角是「更新这本」', (await state()).idx === 3 && (await T.text('#verAct')) === '更新这本', [await state(), await T.text('#verAct')]);
await T.tap('#verAct');
ok = await T.waitFor(`window.__ink.S.nb.gen === 6 && window.__ink.S.page`, 15000);
await T.sleep(800);
s = await state();
T.ok('自己点「更新这本」：停在 A 在新版里的位置（第 5 页）', ok && s.idx === 4 && s.ink.includes(a1), s);

T.ok('页面没有报错', !T.errors.length, T.errors);

// ---- 7. 英文界面
await T.go('&lang=en');
// 书名不翻译：第一句用英文书名
const zh = ['《Plan》已更新：新增第 1 页。刚才那页已不在新版里，已切到第 3 页', '刚才那页已不在新版里，已切到第 2 页',
  '这本已更新，这次没发出去。刚才那页已不在新版里，已切到第 2 页',
  '这本刚更新，这次没发出去。已切到新版这一页，请再发一次',
  '这本在别处更新成了新版：已重新打开。刚才那页已不在新版里，已切到第 1 页',
  '这本已更新，你手上的这页已不在新版里，这次没发出去。请重新打开这本查看新版',
  '发送时这本刚更新，这次没发出去。请重新打开这页再发',
  '《Plan》第 3 页没发出去：这本已更新，这页已不在新版里']; // 最后一句是离线排着的那一项停住时顶上那一条
const en = await js(`${JSON.stringify(zh)}.map((s) => window.InkLang.t(s))`);
T.ok('英文界面里这几句都换成了英文', en.every((x) => !/[㐀-鿿]/.test(x)), en);
T.ok('页面没有报错（英文界面）', !T.errors.length, T.errors);
await T.finish();
