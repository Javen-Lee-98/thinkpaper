// 第一批界面修正。用临时服务实际交页、删页、还原；页码和文件大小的边界逐个报结果。
import { writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'review-r1', pages: 24, open: false });
const js = T.evalJS;
const S = 'window.__ink.S';
const q = (sel) => `document.querySelector(${JSON.stringify(sel)})`;
const shown = (sel) => T.waitFor(`!${q(sel)}.hidden`);
const notice = (msg) => T.waitFor(`!${q('#toast')}.hidden && ${q('#toast')}.textContent === ${JSON.stringify(msg)}`);
const post = (path, body) => T.apiJson(path, { method: 'POST', body: JSON.stringify(body) });
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const noSession = '还没有连上的对话：在电脑上的 Claude Code 对话里输入 /ink';
const hint = '回答通常要一两分钟，这期间可以接着写';
const enHint = 'Replies usually take a minute or two. You can keep writing.';
const labels = () => js(`['#pageNo', '#chipPage'].map(s => document.querySelector(s).getAttribute('aria-label'))`);

// C2、A4。用无效码走真实的配对入口，留两个测试值才能发现空提交偷偷清了其中一个。
await T.go('?k=expired&lang=zh', { raw: true, wait: false });
T.ok('访问码无效时停在输入页，尚未加载纸页', await shown('#locked') && !(await js(`${S}.page`)));
T.ok('未加载时两个页码均无标签', same(await labels(), [null, null]));
T.ok('说明指到本次服务的电脑配对页，也说清了访问码在链接哪里',
  (await T.text('#pairUrl')) === T.B + '/qr' && (await T.text('#locked p')).includes('k= 后面'));
await js(`localStorage.setItem('inkthink.device', '"old-device"'); window.accessPage = true; window.pairRequests = 0;
  const fetchBefore = window.fetch;
  window.fetch = (...args) => { window.pairRequests++; return fetchBefore(...args); };`);
for (const blank of ['', '   ']) {
  await js(`${q('#codeInput')}.value = ${JSON.stringify(blank)}`);
  await T.tap('#codeOk');
  T.ok('空访问码留在原页面，不发请求、不清本机记录 ' + JSON.stringify(blank),
    (await T.visible('#codeErr')) && (await T.text('#codeErr')) === '先输入访问码' &&
    await js(`window.accessPage === true && window.pairRequests === 0 &&
      localStorage.getItem('inkthink.device') === '"old-device"' && localStorage.getItem('inkthink.k') === '"expired"'`));
}
await js(`${q('#codeInput')}.focus(); ${q('#codeInput')}.select()`);
await T.cdp('Input.insertText', { text: T.code });
await T.tap('#codeOk');
await T.ready();
T.ok('填对访问码后进入纸页', !(await T.visible('#locked')) && (await js(`${S}.nb.pages`)) === 24);

// A1。总页数足够大，15 和 23 都是有效页，更容易发现误跳。
await T.tap('#chipPage');
for (const value of ['-3', '1.5', '2a3', '0', '99', '00003a']) {
  await js(`${q('#pjInput')}.focus(); ${q('#pjInput')}.select()`);
  await T.cdp('Input.insertText', { text: value });
  await T.tap('#pjGo', 100);
  T.ok(value + ' 留在原页，框内报出本子的范围',
    (await js(`${S}.idx`)) === 0 && await T.visible('#pjErr') && (await T.text('#pjErr')) === '输入 1 到 24 之间的页码');
}
for (const value of ['０３', '  ２  ']) {
  const page = value.includes('３') ? 3 : 2;
  if (!(await T.visible('#pageJump'))) await T.tap('#chipPage');
  await js(`${q('#pjInput')}.focus(); ${q('#pjInput')}.select()`);
  await T.cdp('Input.insertText', { text: value });
  await T.tap('#pjGo', 100);
  T.ok(value + ' 翻到第 ' + page + ' 页，两处页码标签同步',
    await T.waitFor(`${S}.page && ${S}.idx === ${page - 1}`) && !(await T.visible('#pageJump')) &&
    (await labels()).every(x => x === `第 ${page} 页，共 24 页`));
}

const bytes = await js(`[0, 1, 1023, 1024, 1536, 1048576, 1.5 * 2**20, 10 * 2**20,
  2**30, 1.5 * 2**30, 12.4 * 2**30, -1, NaN, Infinity, '42', null].map(__ink.formatBytes)`);
T.ok('文件大小按 1024 进位，只给小于 10 的 MB、GB 一位小数，非法值留空',
  same(bytes, ['0 B','1 B','1023 B','1 KB','2 KB','1.0 MB','1.5 MB','10 MB','1.0 GB','1.5 GB','12 GB','','','','','']), bytes);
const ages = await js(`[0, 89, 90, 3590, 3600, 172799, 172800, -1, NaN, Infinity].map(__ink.ago)`);
T.ok('相对时间不提前进位，无效间隔留空', same(ages, ['刚刚','刚刚','1 分钟前','59 分钟前','1 小时前','47 小时前','2 天前','','','']), ages);
await T.cdp('Emulation.setTimezoneOverride', { timezoneId: 'America/New_York' });
const dates = () => js(`(() => {
  const now = new Date(2026, 10, 10, 12), nov = new Date(2026, 10, 5, 9, 10).getTime();
  const prior = new Date(2025, 10, 5, 9, 10).getTime();
  const when = (ms, day) => InkLang.t(__ink.whenText(ms, day));
  const opened = (ms) => InkLang.t(__ink.startText(ms, now) + ' 开的');
  return [when(nov, now), when(prior, now), opened(nov), opened(prior),
    when(new Date(2025, 2, 9, 10).getTime(), new Date(2025, 2, 10, 10)),
    when(new Date(2025, 10, 2, 10).getTime(), new Date(2025, 10, 3, 10)),
    when(new Date(2025, 11, 31, 12).getTime(), new Date(2026, 0, 1, 12)), when(NaN, now), when(-1, now)];
})()`);
const zhDates = await dates();
T.ok('中文日期、跨年和夏令时前后的昨天', same(zhDates, ['11月5日','2025年11月5日','11月5日 09:10 开的',
  '2025年11月5日 09:10 开的','昨天','昨天','2025年12月31日','','']), zhDates);

// C3。四次走同一台设备，中间换语言并刷新。收件对话逐次取走，让下一次独立发送。
async function submit(msg, linger = false) {
  await T.tap('#check', 50);
  T.ok('交页回执 ' + msg, await notice(msg), await T.text('#toast'));
  if (linger) {
    await T.sleep(2350);
    T.ok('头一次的回执超过原来 2.2 秒仍可见', await T.visible('#toast') && (await T.text('#toast')) === msg);
  }
  const sub = await T.waitSub('S1');
  T.ok('对话取到这次投递', Boolean(sub?.id));
  if (sub) await T.post('/bridge/ack', { sid: 'S1', id: sub.id });
  return sub;
}
await T.openPage(0);
await T.pen(T.line(140, 220, 120));
await T.tool('lasso');
await T.pen([[120,190],[280,190],[280,245],[120,245],[120,190]]);
T.ok('确实圈中一笔', await js(`${S}.sel?.ids.length === 1`));
await submit('已把选中的发给「Claude idea」。' + hint, true);
await T.tool('pen');
await T.pen(T.line(160, 370, 100));
await T.openPage(1);
await T.pen(T.line(160, 220, 110));
const multi = await submit('已把 2 页发给「Claude idea」。' + hint);
T.ok('两页一起交只产生一笔投递', multi && T.metaOf(multi).kind === 'scan');
await T.go('&lang=en');
T.ok('英文页码标签', (await labels()).every(x => x === 'Page 2 of 24'));
const enDates = await dates();
T.ok('英文日期不混淆月日，跨年保留年份', same(enDates, ['Nov 5','Nov 5, 2025','Opened Nov 5, 09:10',
  'Opened Nov 5, 2025, 09:10','Yesterday','Yesterday','Dec 31, 2025','','']), enDates);
await T.pen(T.line(140, 340, 130));
await submit('Sent to “Claude idea”. ' + enHint);
await T.pen(T.line(140, 460, 130));
await submit('Sent to “Claude idea”');
await T.go('&lang=zh');

// B2。只在切换按钮处理点击的这一刻设为待存，替身记录原生弹窗，旧实现也能正常结束用例。
await T.tap('#chipName');
await js(`(() => {
  const s = __ink.S, dirty = s.dirty, alertBefore = window.alert;
  window.nativeAlerts = 0;
  try {
    window.alert = () => window.nativeAlerts++;
    s.dirty = true;
    document.querySelector('#langRow [data-lang=en]').click();
  } finally { s.dirty = dirty; window.alert = alertBefore; }
})()`);
T.ok('有字待存时显示原文提示，保留中文和当前页面', await notice('还有字没存上，等存好了再换语言。') &&
  await js("window.nativeAlerts === 0 && InkLang.lang === 'zh'"));
await T.tap('#chipName');

// B1。留一条批注和真实笔迹；清除后续写一笔，提示条仍只找回批注。
await T.tap('#toolsBars');
await js(`__ink.S.page.ai.push({ id: 'r1-note', type: 'note', text: '测试批注', t: Date.now(),
  lay: { x: 120, y: 540, w: 180, h: 30, lines: ['测试批注'], fs: 21, lh: 29 }, hit: [114, 536, 300, 574] });
  __ink.renderAI()`);
const inkBefore = await T.strokes();
await T.tap('#menuBtn');
await T.tap('#actClearAi');
T.ok('清除批注直接生效，顶部提供撤销', !(await T.visible('#qcard')) && await T.visible('#toast button') &&
  (await T.text('#toast button')) === '撤销' && await js(`${S}.page.ai.find(a => a.id === 'r1-note').erasedAt > 0`));
await T.pen(T.line(180, 670, 110));
await T.tap('#toast button');
T.ok('撤销清除后批注回来，其后新写的一笔也还在', await js(`!${S}.page.ai.find(a => a.id === 'r1-note').erasedAt`) &&
  (await T.strokes()) === inkBefore + 1);
const pageKey = await js(`${S}.nb.pageInfo[${S}.idx].key`);
const strokes = () => js(`${S}.page.strokes.map(s => s.id)`);
const before = await strokes();
await T.tap('#drawerBtn');
await js(`${q('#actDelPage')}.scrollIntoView({ block: 'nearest' })`);
await T.tap('#actDelPage');
T.ok('有笔迹的第 2 页直接删除，顶部提供还原', await notice('已删除第 2 页还原') && await T.visible('#toast button') &&
  !(await T.visible('#qcard')) && (await js(`${S}.nb.pages`)) === 23);
await T.tap('#toast button');
T.ok('按还原回到同一页，笔迹的编号和顺序都还在', await T.waitFor(`${S}.nb.pages === 24 && ${S}.page &&
  ${S}.idx === 1 && ${S}.nb.pageInfo[1].key === ${JSON.stringify(pageKey)}`) && same(await strokes(), before));

const nb = await post('/api/notebook/new', { title: '随笔' });
const empty = await post('/api/folders/new', { name: '空夹' });
const full = await post('/api/folders/new', { name: '有本子', nb: nb.id });
await js('__ink.loadNotebooks()');
const row = id => `.nf-item[data-fid="${id}"]`;
const click = sel => js(`${q(sel)}.click()`);
T.ok('缩略图页码和文件夹本数都用等宽数字', await js(`['.th span', '.nf-count'].every(sel => {
  const el = document.querySelector(sel);
  return el && getComputedStyle(el).fontVariantNumeric.includes('tabular-nums');
})`));
await click(row(empty.id) + ' [data-icon=trash]');
T.ok('空夹直接删，提示名称，不弹确认框', await notice('已删除文件夹「空夹」') && !(await T.visible('#qcard')) &&
  !(await T.count(row(empty.id))));
await click(row(full.id) + ' [data-icon=trash]');
T.ok('非空夹先问清成员数', await shown('#qcard') && (await T.text('#qcBody')).includes('里面的 1 本回到外面'));
await T.tap('#qcNo');
T.ok('取消后文件夹和成员都在', (await T.apiJson('/api/folders')).folders.find(f => f.id === full.id)?.items.includes(nb.id));
await click(row(full.id) + ' [data-icon=trash]');
await T.tap('#qcYes');
T.ok('确认后本子回到外面', await notice('已删除文件夹「有本子」') && !(await T.count(row(full.id))) &&
  await js(`!!document.querySelector('.nb-item[data-nb="${nb.id}"]:not(.nested)')`));

// A2、D2。通过服务报一个真实的空文件，再看抽屉里实际使用的大小和截断样式。
const file = join(T.ROOT, '空文件.txt');
writeFileSync(file, '');
await T.post('/bridge/offer', { sid: 'S1', files: [{ path: file }] });
T.ok('新文件的详情实际显示 0 B', await T.waitFor("document.querySelector('.of-meta')?.textContent.endsWith('0 B')"));
const clipped = await js(`(() => {
  const meta = document.querySelector('.of-meta');
  meta.style.width = '40px';
  const css = getComputedStyle(meta);
  return meta.scrollWidth > meta.clientWidth && css.textOverflow === 'ellipsis' && css.whiteSpace === 'nowrap';
})()`);
T.ok('窄到放不下的文件详情使用省略号', clipped);
await post('/api/offer-dismiss', { all: true });

// D3。用很窄的窗口同时覆盖原 340px 和 200px 两个溢出点。打开实际菜单后量边框。
await T.tap('#drawerBtn');
await T.tap('#fsBtn');
// 320 宽：iPad 上「侧拉」小窗的宽度，比两个单子原来的定宽都窄
await T.cdp('Emulation.setDeviceMetricsOverride', { width: 320, height: 900, deviceScaleFactor: 1, mobile: true });
await T.sleep(400);
await click('#nbChip');
await T.sleep(600);
async function fits(sel) {
  return js(`(() => { const e = ${q(sel)}, r = e.getBoundingClientRect();
    return !e.hidden && r.width > 0 && r.left >= 7.5 && r.right <= document.documentElement.clientWidth - 7.5 &&
      r.top >= 0 && r.bottom <= innerHeight; })()`);
}
T.ok('抽屉在窄屏上打开', await T.visible('#drawer'));
await click('#actTarget');
T.ok('窄屏对话单四边在屏幕内', await fits('#targetPick'));
await click(`.nb-item[data-nb="${nb.id}"] .nb-more`);
T.ok('窄屏本子菜单四边在屏幕内', await fits('#nbMenu'));
await T.cdp('Emulation.setDeviceMetricsOverride', { width: 834, height: 1194, deviceScaleFactor: 1, mobile: true });
await T.go();

// D1。让服务送来一张字迹确认卡片，动态生成的输入框和页面上常驻的框一起量。
await T.post('/bridge/confirm', { sid: 'S1', questions: [{ box: [100,240,440,280], question: '这里写的什么？' }] });
T.ok('字迹确认输入框已生成', await T.waitFor("document.querySelector('#qcBody .cq input')"));
const fonts = await js(`[...document.querySelectorAll('input:not([type=checkbox]):not([type=file]), textarea, select')]
  .map(e => [e.id || e.placeholder, parseFloat(getComputedStyle(e).fontSize)])`);
T.ok('每个可输入的框和选择框至少 16px', fonts.length >= 8 && fonts.every(([, size]) => size >= 16), fonts);
await click('#confirmOk');

// C1。让真实对话离线，再从中英文界面的 AI 按钮取提示。
T.stopHello();
await T.post('/bridge/bye', { sid: 'S1' });
T.ok('对话已离线', await T.waitFor(`${S}.sessions.length === 0`));
await click('#check');
T.ok('无对话时点 AI 明确提示在电脑输入 /ink', await notice(noSession));
await click('#targetBtn');
T.ok('选对话的空列表给出相同的下一步', (await T.text('#targetPickList .small')) === noSession);
await T.go('&lang=en');
await click('#check');
T.ok('英文空对话提示也指向电脑上的 /ink', await notice('No conversation connected yet. Type /ink in a Claude Code conversation on your computer.'));
await T.finish();
