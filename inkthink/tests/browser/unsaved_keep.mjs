// 没存上的字在平板上留一份（《产品定义》第 8 节「离线也能用」的最小一步）。用临时服务和真的笔输入查。
// 「连不上电脑」是真的把测试服务停掉、之后原样起回来：拦请求的办法拦不住页面离开那一下发出的存盘（试过，它真的到了电脑上）。
// 只在无头 Edge 里测过；iPad 上系统回收页面、切到后台时的表现这里测不到。
// 跑法：node tests/run_browser.mjs <临时目录> --only unsaved_keep
import { existsSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'unsaved-keep', open: false });
const pageUrl = '/api/page?nb=scratch&i=0';
const offlineText = '连不上电脑：新写的字先留在这台平板上，连上后自动补存';
const savedText = '上次有 1 页的字没存上，已经补存了';
const foreignText = '这台平板上留着 1 页在另一份草稿纸数据上写的字';
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const serverPage = () => T.apiJson(pageUrl);
const paperInk = () => T.evalJS('window.__ink.S.page.strokes.map(s => s.id)');
const serverInk = async () => (await serverPage()).strokes.map(s => s.id);
// 上限 30 秒（原来缺省 8 秒）：重开后先补存、补存回来才出提示，12 路同时跑时 8 秒里还没出（2026-12-14）；只是最多等多久
const toastHas = (s) => T.waitFor(`!document.querySelector('#toast').hidden && document.querySelector('#toast').textContent.includes(${JSON.stringify(s)})`, 30000);
const draw = (y) => T.pen(T.line(120, y, 220));

// 出过哪些提示都记下（提示几秒就收起，事后查不到）
await T.cdp('Page.addScriptToEvaluateOnNewDocument', { source: `
  window.toastsSeen = [];
  new MutationObserver(() => {
    const t = document.querySelector('#toast');
    if (t && !t.hidden && t.textContent && window.toastsSeen[window.toastsSeen.length - 1] !== t.textContent) window.toastsSeen.push(t.textContent);
  }).observe(document, { subtree: true, childList: true, attributes: true, characterData: true });` });
const brief = (pg) => ({ rev: pg.rev, by: pg.by, strokes: pg.strokes.length });
const seen = async () => ({ toasts: await T.evalJS('window.toastsSeen'), server: brief(await serverPage()) });
// 在本页的来源下开库，等整个事务完成再返回；检查空库时也允许应用根本没有建过库。
const records = (foreign = false) => T.evalJS(`(async () => {
  if (!(await indexedDB.databases()).some(db => db.name === 'inkthink-unsaved')) return [];
  const db = await new Promise((ok, bad) => {
    const req = indexedDB.open('inkthink-unsaved');
    req.onsuccess = () => ok(req.result); req.onerror = () => bad(req.error);
  });
  try {
    return await new Promise((ok, bad) => {
      const tx = db.transaction(db.objectStoreNames[0], ${foreign ? "'readwrite'" : "'readonly'"});
      const store = tx.objectStore(db.objectStoreNames[0]), rows = [];
      const req = store.openCursor();
      req.onsuccess = () => {
        const c = req.result;
        if (!c) return;
        const row = c.value;
        if (${foreign}) { row.dataId = row.dataId === 'aaaaaaaaaaaaaaaa' ? 'bbbbbbbbbbbbbbbb' : 'aaaaaaaaaaaaaaaa'; c.update(row); }
        rows.push(row); c.continue();
      };
      tx.oncomplete = () => ok(rows); tx.onabort = tx.onerror = () => bad(tx.error);
    });
  } finally { db.close(); }
})()`);

async function waitRows(check) {
  const until = Date.now() + 8000;
  do {
    if (check(await records())) return true;
    await T.sleep(150);
  } while (Date.now() < until);
  return false;
}

let revAtStop = 0; // 停服务前电脑上这一页的版本号：起回来以后对一下，停着的时候确实什么都没收到
async function disconnect() {
  revAtStop = (await serverPage()).rev;
  await T.stopServer();
  T.ok('平板确实和电脑断开了', await T.waitFor('window.__ink.S.online === false', 30000));
}

async function leaveOffline() {
  await T.cdp('Page.navigate', { url: 'about:blank' });
  if (!await T.waitFor("location.href === 'about:blank' && !window.__ink")) throw new Error('没有离开断网的页面');
  await T.sleep(500); // 页面离开那一下发出的存盘这时已经失败了
  await T.startServer();
  const now = (await serverPage()).rev;
  T.ok('（前提）电脑停着的时候什么都没收到', now === revAtStop, { before: revAtStop, now });
}

async function writeOffline(y) {
  await disconnect();
  const before = await paperInk();
  await draw(y);
  await draw(y + 40);
  const ids = await paperInk();
  T.ok('断开后能再写两笔', ids.length === before.length + 2);
  T.ok('顶上说连回去会自动补存', await T.waitFor(`!document.querySelector('#trouble').hidden && document.querySelector('#troubleMsg').textContent === ${JSON.stringify(offlineText)}`));
  T.ok('平板只留一条，留的正是最新的几笔', await waitRows(rows => rows.length === 1 && same(JSON.parse(rows[0].body).strokes.map(s => s.id), ids)));
  return ids;
}

const conflictFiles = () => (existsSync(join(T.DATA, 'conflicts')) ? readdirSync(join(T.DATA, 'conflicts')).length : 0);
const noToast = async (s, ms = 2500) => { // 这段时间里一直没出现这句提示
  const until = Date.now() + ms;
  do {
    if (await T.evalJS(`!document.querySelector('#toast').hidden && document.querySelector('#toast').textContent.includes(${JSON.stringify(s)})`)) return false;
    await T.sleep(150);
  } while (Date.now() < until);
  return true;
};
await T.cdp('Page.addScriptToEvaluateOnNewDocument', { source: `
  window.localPageWrites = 0;
  for (const name of ['add', 'put', 'delete', 'clear']) {
    const orig = IDBObjectStore.prototype[name];
    IDBObjectStore.prototype[name] = function (...args) {
      if (this.transaction.db.name === 'inkthink-unsaved') window.localPageWrites++;
      return orig.apply(this, args);
    };
  }` });
await T.go();

// 1. 存得上：确实没有写过平板（单看最后为空，查不出写完又删）。
await draw(250);
await draw(290);
T.ok('正常写的两笔在电脑上存好了', await T.saved() && (await serverInk()).length === 2);
T.ok('正常存盘没有往平板写过，库里没有记录', await T.evalJS('localPageWrites === 0') && (await records()).length === 0);

// 2. 同一份数据：离开后重开，核对电脑上的每一笔，再查平板已删。
const restored = await writeOffline(350);
await leaveOffline();
await T.go();
T.ok('打开时提示补存了一页', await toastHas(savedText), await seen());
T.ok('电脑上的笔迹和离开前完全一致，平板上的已删', same(await serverInk(), restored) && await waitRows(rows => !rows.length));

// 2b. 上次其实存上了：离开时发出的存盘到了电脑，平板没等到回话，留的那份没来得及删。重开后不算冲突、不再写一遍、不说「补存了」。
const landed = await writeOffline(400);
await leaveOffline();
await T.cdp('Page.navigate', { url: T.B + '/static/app.js' });
if (!await T.waitFor("location.pathname === '/static/app.js' && !window.__ink")) throw new Error('没有打开同地址的静态文件');
const left = await records();
const late = await T.api(pageUrl, { method: 'PUT', headers: { 'X-Client': 'page-that-left' }, body: left[0].body });
T.ok('（前提）离开时的那次存盘到了电脑', left.length === 1 && late.ok && same(await serverInk(), landed));
const afterLate = await serverPage(), conflictsBefore = conflictFiles();
await T.go();
T.ok('重开后平板上留的那份删了，纸上是那几笔', await waitRows(rows => !rows.length) && same(await paperInk(), landed));
T.ok('电脑上的页没有再写一遍，也没有另存成冲突', same(await serverPage(), afterLate) && conflictFiles() === conflictsBefore);
T.ok('不说换成了那边的版本，也不说补存了', await noToast('已换成那边的版本') && await noToast(savedText, 300));

// 3. 另一份数据：旧页面完全离开后，在同来源的静态文件上改编号，免得旧页退出时又留一次。
const original = await serverPage();
await writeOffline(450);
await leaveOffline();
await T.cdp('Page.navigate', { url: T.B + '/static/app.js' });
if (!await T.waitFor("location.pathname === '/static/app.js' && !window.__ink")) throw new Error('没有打开同地址的静态文件');
const changed = await records(true);
await T.go();
T.ok('另一份数据只提示，不补存', changed.length === 1 && await toastHas(foreignText) && same(await serverPage(), original),
  { rows: changed.length, original: brief(original), ...(await seen()) });
async function askDiscard() {
  T.ok('提示旁有「丢掉」', await T.visible('#toast button') && await T.text('#toast button') === '丢掉');
  await T.tap('#toast button');
  T.ok('卡片问清楚丢掉找不回来，两个按钮都有', await T.visible('#qcard') && (await T.text('#qcBody')).includes('丢掉这 1 页没存上的字？丢掉后找不回来。')
    && await T.text('#qcNo') === '留着' && await T.text('#qcYes') === '丢掉');
}
await askDiscard();
await T.tap('#qcNo');
T.ok('选留着以后整条还在', same(await records(), changed));
await T.reload();
T.ok('重开后仍能再选', await toastHas(foreignText));
await askDiscard();
await T.tap('#qcYes');
T.ok('确认才删，电脑上的页仍然没变', await waitRows(rows => !rows.length) && same(await serverPage(), original),
  { rows: (await records()).length, original: brief(original), ...(await seen()) });

// 4. 另一台先改：原页是另一台的版本，这台走原有的冲突提示。
await writeOffline(550);
await leaveOffline();
const other = await serverPage();
other.strokes.push({ ...other.strokes[0], id: 'other-tablet' });
const put = await T.api(pageUrl, { method: 'PUT', headers: { 'X-Client': 'other-tablet' }, body: JSON.stringify(other) });
T.ok('另一台设备改好了这一页', put.ok);
const otherVersion = await serverPage();
await T.go();
T.ok('补存冲突时显示原有提示', await toastHas('已换成那边的版本'));
T.ok('电脑保留另一台的版本，平板上的冲突记录已删', same(await serverPage(), otherVersion) && await waitRows(rows => !rows.length));

// 5. 无法打开库也还能写、还能正常重试，页面没有没接住的错。
await T.cdp('Page.addScriptToEvaluateOnNewDocument', { source: "indexedDB.open = () => { throw new Error('storage unavailable'); };" });
await T.reload();
await disconnect();
const before = await T.strokes();
await draw(680);
T.ok('存储不可用时还写得上', await T.strokes() === before + 1);
T.ok('顶上仍提醒先别刷新', await T.waitFor("!document.querySelector('#trouble').hidden && document.querySelector('#trouble').textContent.includes('先别刷新这一页')"));
await T.startServer();
T.ok('电脑连回来后原来的存盘也还管用', await T.saved(12000) && (await serverInk()).length === before + 1);
await T.finish();
