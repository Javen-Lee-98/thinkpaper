// 截住真正交给系统的链接。用测试服务的 Python 打开它指向的字节，连不上时也查同一条路。
import { execFileSync } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'save-to-pad', open: false });
const js = T.evalJS;
await T.cdp('Page.addScriptToEvaluateOnNewDocument', { source: `
  window.padDownloads = [];
  const original = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () {
    if (!this.hasAttribute('download')) return original.call(this);
    const item = { name: this.download };
    window.padDownloads.push(item);
    fetch(this.href).then(r => r.arrayBuffer()).then(bytes => { item.bytes = bytes; });
  };` });

const nb = (await T.apiJson('/api/notebook/new', { method: 'POST', body: JSON.stringify({ title: 'Meeting/Notes' }) })).id;
await T.apiJson('/api/page/insert', { method: 'POST', body: JSON.stringify({ nb, after: 0 }) });
await T.go();
const more = id => `#nbList .nb-item[data-nb="${id}"] .nb-more`;
async function drawer(show) {
  if (await T.visible('#drawer') !== show) await T.tap('#nbChip', 80);
}
async function menu(id) {
  await drawer(true);
  await js(`document.querySelector(${JSON.stringify(more(id))}).scrollIntoView({block:'nearest'})`);
  await T.tap(more(id), 80);
}
async function card(id) {
  await menu(id);
  await T.tap('#nbMenu [data-act=pad]', 100);
}
const labels = sel => js(`[...document.querySelectorAll(${JSON.stringify(sel)})].map(b => b.textContent)`);
const toastHas = msg => T.waitFor(`!document.querySelector('#toast').hidden && document.querySelector('#toast').textContent.includes(${JSON.stringify(msg)})`);

async function download(i, name, jpeg = false) {
  if (!await T.waitFor(`window.padDownloads[${i}]?.bytes`, 15000)) throw new Error('没有收到下载链接里的 PDF');
  const item = await js(`(async () => {
    const d = window.padDownloads[${i}], reader = new FileReader();
    const data = await new Promise((ok, bad) => {
      reader.onload = () => ok(reader.result.split(',')[1]); reader.onerror = bad;
      reader.readAsDataURL(new Blob([d.bytes]));
    });
    return { name: d.name, data };
  })()`);
  T.ok('下载链接上的文件名', item.name === name, item.name);
  const bytes = Buffer.from(item.data, 'base64');
  const file = join(T.OUT, `${i}-${name}`);
  writeFileSync(file, bytes);
  const pdf = JSON.parse(execFileSync(PY, ['-c', `import json, sys
import pymupdf as fitz
with fitz.open(sys.argv[1]) as doc:
    page = doc[0]
    pix = page.get_pixmap(matrix=fitz.Matrix(1000/page.rect.width, 1000/page.rect.width), colorspace=fitz.csGRAY)
    print(json.dumps(dict(pdf=doc.is_pdf, repaired=doc.is_repaired, pages=len(doc),
        dark=sum(v < 100 for v in pix.samples), images=[im[8] for im in page.get_images()])))`, file], { encoding: 'utf8' }));
  T.ok('PDF 完好，只有写过的那一页，纸上有深色笔迹', pdf.pdf && !pdf.repaired && pdf.pages === 1 && pdf.dark > 20, pdf);
  if (jpeg) T.ok('离线的一页是 JPEG', JSON.stringify(pdf.images) === '["DCTDecode"]', pdf);
  return bytes;
}

await menu('scratch');
T.ok('草稿本也能存到平板', await T.text('#actToPad') === '存到平板…');
await T.tap('#actToPad');
await T.tap('#padCancel');
await drawer(false);
await T.openNotebook(nb, 1);
await card(nb);
T.ok('卡片标题和两组选项', await T.text('#padAskTitle') === '把《Meeting/Notes》存到平板'
  && JSON.stringify(await labels('#padScope button')) === '["整本","这一页（第 2 页）"]'
  && JSON.stringify(await labels('#padMode .cp-l1')) === '["保留全部","不带 AI 的蓝字","只留黑笔"]');
T.ok('默认存整本，保留全部', await T.visible('#padScope [data-scope=nb][aria-checked=true]')
  && await T.visible('#padMode [data-mode=all][aria-checked=true]'));
await T.shot('1-card.png');
await T.tap('#padCancel');
await drawer(false);
await T.pen(T.line(150, 320, 200), 0);
await T.pen(T.line(150, 360, 200), 0);
// 在同一轮事件里走菜单和卡片的点击处理，避免测试工具每次点按后等候，把自动保存等完。
T.ok('点确认时自动保存还没开始', await js(`(() => {
  const dirty = window.__ink.S.dirty;
  for (const sel of ['#nbChip', ${JSON.stringify(more(nb))}, '#actToPad', '#padOk']) document.querySelector(sel).click();
  return dirty;
})()`));
const whole = await download(0, 'Meeting_Notes.pdf');
T.ok('交出后可再存一次', await toastHas('PDF 已交给平板') && await T.text('#toast button') === '再存一次');
await T.shot('2-handed.png');
await T.tap('#toast button', 50);
T.ok('再存一次交的是同一份字节', whole.equals(await download(1, 'Meeting_Notes.pdf')));
await card(nb);
await T.tap('#padScope [data-scope=page]');
await T.tap('#padOk');
await download(2, 'Meeting_Notes 第2页.pdf');
await card('scratch');
T.ok('别的本子只存整本', await T.visible('#padAsk') && !await T.visible('#padScope'));
await T.tap('#padOk');
T.ok('空本子给出原因，没有交出文件', await toastHas('这本还没有写过东西的页') && await js('padDownloads.length') === 3);

await drawer(false);
// 先缩窗口再翻页：连续翻页时窗口一变，眼前是哪一页会跟着重算；翻到第 1 页并确认之后才断开，后面的文件名才是确定的
await T.cdp('Emulation.setDeviceMetricsOverride', { width: 375, height: 812, deviceScaleFactor: 1, mobile: true });
await T.sleep(600);
await T.openPage(0); // 空页，之后图上量到的深色只能来自断开后写的字
T.ok('眼前是第 1 页', await T.waitFor('window.__ink.S.idx === 0 && !!window.__ink.S.page', 8000));
await T.stopServer();
T.ok('页面发现电脑断开', await T.waitFor('!window.__ink.S.online', 30000));
await T.waitFor("document.querySelector('#toast').hidden", 8000);
await T.pen(T.line(140, 900, 240), 0);
await T.pen(T.line(140, 960, 240), 0);
T.ok('断开时有救急按钮', await T.visible('#troublePad') && await T.text('#troublePad') === '把这一页存到平板');
T.ok('375 宽时整个按钮都在屏幕里，够高', await js(`(() => {
  const r = document.querySelector('#troublePad').getBoundingClientRect();
  return innerWidth === 375 && r.left >= 0 && r.right <= innerWidth && r.height >= 36;
})()`));
await T.shot('3-offline-375.png');
T.ok('写完字眼前还是第 1 页', await js('window.__ink.S.idx') === 0);
await T.tap('#troublePad', 30);
await download(3, 'Meeting_Notes 第1页.pdf', true);
T.ok('离线交出后也有重存按钮', await toastHas('PDF 已交给平板') && await T.text('#toast button') === '再存一次');
const apart = await js(`(() => { const a = document.querySelector('#trouble').getBoundingClientRect(), b = document.querySelector('#toast').getBoundingClientRect();
  return { troubleBottom: Math.round(a.bottom), toastTop: Math.round(b.top), toastBottom: Math.round(b.bottom), vh: innerHeight }; })()`);
T.ok('提示排在「连不上电脑」那一条下面，不盖住救急按钮', apart.toastTop >= apart.troubleBottom && apart.toastBottom <= apart.vh, apart);
await T.shot('3-offline-375-toast.png');
await card(nb);
T.ok('断开时卡片只剩这一页，并写清限制', !await T.visible('#padScope [data-scope=nb]')
  && await T.visible('#padScope [data-scope=page][aria-checked=true]') && !await T.visible('#padMode')
  && await T.text('#padAskHint') === '连不上电脑：只能由平板把眼前这一页存成 PDF，只有纸和你写的字，不含 AI 的蓝字。');
await T.shot('4-offline-card-375.png');
await T.tap('#padOk');
await download(4, 'Meeting_Notes 第1页.pdf', true);
await card('scratch');
T.ok('离线点别的本子只出提示', !await T.visible('#padAsk') && await toastHas('连不上电脑，现在存不了这一本'));
await drawer(false);
await T.cdp('Emulation.setDeviceMetricsOverride', { width: 834, height: 1194, deviceScaleFactor: 1, mobile: true });
await T.waitFor("document.querySelector('#toast').hidden", 8000);
await T.shot('3-offline-834.png');
await T.startServer();
T.ok('重新连上后救急按钮消失', await T.waitFor("window.__ink.S.online && document.querySelector('#troublePad').hidden", 30000));
T.ok('离线新字补存好了', await T.saved(15000));

await T.go('&lang=en');
await T.openNotebook('scratch');
await menu('scratch');
T.ok('英文菜单', await T.text('#actToPad') === 'Save to tablet…');
await T.tap('#actToPad');
T.ok('英文卡片和草稿本名', await T.text('#padAskTitle') === 'Save “Scratchpad” to tablet'
  && await T.text('#padScope [data-scope=page]') === 'This page (page 1)'
  && !/[\u3400-\u9fff]/.test(await T.text('#padAsk'))
  && JSON.stringify(await js("[...document.querySelectorAll('#padAsk [aria-label]')].map(e => e.getAttribute('aria-label'))"))
     === '["Pages to save","What to include"]');
await T.tap('#padOk');
T.ok('英文错误提示', await toastHas('Couldn’t save to tablet: No pages with writing in this notebook yet'));
await drawer(false);
await T.pen(T.line(120, 480, 220), 0);
await card('scratch');
await T.tap('#padScope [data-scope=page]');
await T.tap('#padOk');
await download(0, 'Scratchpad p1.pdf');
T.ok('英文交付提示', await toastHas('PDF sent to the tablet') && await T.text('#toast button') === 'Save again');
await T.finish();
