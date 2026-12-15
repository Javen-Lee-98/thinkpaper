// 换地址那一次（2026-12-13 第四步第一批阶段 2a）：开了「出门也能用」（HTTPS），平板却还从旧的局域网 http 地址打开。查：
// 不登记 Service Worker；顶上提示一次有新地址、换之前先等没存上的字补存完，给一个能点的新地址（页面地址加 /，不带访问码）；
// 这台平板上还留着没补存的页时说出几页；点「不再提示」后再打开不出。
// 测试里页面地址是 https://localhost:端口，页面从 http://127.0.0.1:端口 打开：电脑本机（127.0.0.1、localhost）平时不提示，
// 页面地址本身就是本机名时（只有测试里这样）照样提示。只在 Chromium 上跑过。没装 cryptography 时跳过。
// 跑法：node tests/run_browser.mjs <临时目录> --only offline_lan；有一项不对退出码 1。
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'offline-lan', https: { open: 'http' } });
const js = T.evalJS;
T.ok('页面从 http 端口打开', (await js('location.origin')) === T.B, await js('location.origin'));
T.ok('/api/config 回了 away（页面地址是 https://localhost）', (await js('window.__ink.S.cfg.away && window.__ink.S.cfg.away.page')) === T.H, await js('window.__ink.S.cfg'));
T.ok('顶上提示有新地址', await T.waitFor(`!document.querySelector('#awayTip').hidden && document.querySelector('#awayTip').dataset.kind === 'move'`, 8000), await T.text('#awayTip'));
const msg = await T.text('#awayTipMsg');
T.ok('说了换之前先等没存上的字存完、新地址要重新配对', /新地址/.test(msg) && /存完再换过去/.test(msg) && /配对/.test(msg), msg);
const link = await js(`(() => { const a = document.querySelector('#awayTipLink'); return { href: a.getAttribute('href'), text: a.textContent, hidden: a.hidden }; })()`);
T.ok('给了能点的新地址：页面地址加 /，不带访问码', !link.hidden && link.href === `${T.H}/` && link.text === `${T.H}/` && !/k=/.test(link.href), link);
await sleep(1500);
T.ok('没有登记 Service Worker', (await js('navigator.serviceWorker.getRegistrations().then((r) => r.length)')) === 0, null);
T.ok('没有离线副本的缓存', (await js(`caches.keys().then((k) => k.filter((x) => x.startsWith('ink-shell')).length)`)) === 0, null);
await T.shot('1-move-tip.png');

// 这台平板上留着两页没补存的字（另一份数据上写的：打开时不会补存掉）
await js(`new Promise((resolve, reject) => { const r = indexedDB.open('inkthink-unsaved', 1);
  r.onsuccess = () => { const tx = r.result.transaction('pages', 'readwrite'), st = tx.objectStore('pages');
    for (const n of [1, 2]) st.put({ dataId: 'other-data', nb: 'scratch', i: n, key: 'k' + n, body: '{}', at: Date.now() }, 'other-data\\0x' + n);
    tx.oncomplete = () => { r.result.close(); resolve(true); }; tx.onerror = reject; }; r.onerror = reject; })`);
await T.go();
T.ok('还留着没补存的：说出几页', await T.waitFor(`/没存上的 2 页存完/.test(document.querySelector('#awayTipMsg').textContent)`, 8000), await T.text('#awayTipMsg'));
await T.go('&lang=en');
T.ok('英文界面：这句是英文', await T.waitFor(`/Wait for the 2 unsaved pages on this tablet to finish saving/.test(document.querySelector('#awayTipMsg').textContent)`, 8000), await T.text('#awayTipMsg'));
T.ok('英文界面：按钮是英文', (await T.text('#awayTipClose')) === 'Don’t show again', await T.text('#awayTipClose'));
await T.tap('#awayTipClose');
T.ok('点「不再提示」收起', await T.waitFor(`document.querySelector('#awayTip').hidden`, 3000), null);
await T.go('&lang=zh');
await sleep(2500);
T.ok('再打开不再出', await js(`document.querySelector('#awayTip').hidden`), await T.text('#awayTip'));
await T.finish();
