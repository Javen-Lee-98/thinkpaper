// 点「AI」几页一起交时，一次最多 40 页（2026-12-16，D 第 2 条）：41 页都新写过，在第 41 页上点「AI」——
// 交出去的 40 页里有第 41 页（截掉的不是眼前这一页），平板上说「已把 40 页发给「…」，还有 1 页下次再发」，不只说发了 40 页；
// 没带上的那一页还算新写的，下次再点「AI」就交它。
// 只在无头 Edge 和合成输入上验过，没在 iPad 上试过。
// 跑法：node tests/run_browser.mjs <临时目录> --files send_cap.mjs；有一项不对退出码 1。
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { runInNewContext } from 'node:vm';
import { APP, boot } from '../browser_lib.mjs';

const N = 41;
const T = await boot({ name: 'send-cap', open: false, pages: N });
const js = T.evalJS;
for (let k = 0; k < N; k++) {
  const pts = Array.from({ length: 8 }, (_, j) => [120 + 40 * j, 260 + 20 * (k % 20), 0.5, 30 * j]);
  await T.api(`/api/page?nb=scratch&i=${k}`, { method: 'PUT', body: JSON.stringify({ v: 1, strokes: [{ id: 's' + k, t0: 1700000000000 + k, w: 3, pts }], ai: [], reads: [] }) });
}
const K = (await T.apiJson('/api/notebook?nb=scratch')).pageInfo.map((p) => String(p.key));
await T.go();
await T.openPage(N - 1);
T.ok('（在第 41 页上）', (await js('window.__ink.S.idx')) === N - 1, await js('window.__ink.S.idx'));

await T.tap('#check', 900);
const notice = '已把 40 页发给「Claude idea」，还有 1 页下次再发';
T.ok('平板上说发了 40 页、还有 1 页下次再发', await T.waitFor(`document.querySelector('#toast').textContent.includes(${JSON.stringify(notice)})`, 60000),
  await T.text('#toast'));
const sub = await T.waitSub('S1', 80), keys = sub ? Object.values(T.metaOf(sub).pages || {}).map((p) => p.key) : [];
T.ok('交出去的 40 页里有眼前的第 41 页，截掉的是第 40 页', keys.length === 40 && keys.includes(K[N - 1]) && !keys.includes(K[N - 2]),
  [keys.length, keys.includes(K[N - 1]), keys.includes(K[N - 2])]);
T.ok('给 AI 的话写明截掉的是第 40 页，不说「后面还有」', Boolean(sub) && sub.text.includes('页数太多，第 40 页没附上') && !sub.text.includes('后面还有'),
  sub && sub.text.slice(0, 400));
const left = await T.apiJson('/api/new-pages?nb=scratch');
T.ok('没带上的第 40 页还算新写的', JSON.stringify(left.keys) === JSON.stringify([K[N - 2]]), left.keys);
// 英文界面的那一句（static/i18n.js 的正则表）
const win = {};
runInNewContext(readFileSync(join(APP, 'static', 'i18n.js'), 'utf8'),
  { window: win, document: { readyState: 'loading', addEventListener() {} }, location: { search: '?lang=en' }, URLSearchParams });
const en = [win.InkLang.t(notice), win.InkLang.t('已把 40 页发给「Claude idea」，还有 3 页下次再发'), win.InkLang.t('已把 2 页发给「Claude idea」')];
T.ok('英文：还有 N 页下次再发（一页、几页）；没有截掉的照旧', JSON.stringify(en) === JSON.stringify([
  'Sent 40 pages to “Claude idea”; 1 more page will be sent next time', 'Sent 40 pages to “Claude idea”; 3 more pages will be sent next time',
  'Sent 2 pages to “Claude idea”']), en);
T.ok('页面里没有没接住的错', T.errors.length === 0, T.errors);
await T.finish();
