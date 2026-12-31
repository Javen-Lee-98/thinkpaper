// 没指明答哪道的回答不悄悄结掉红笔问题（2026-12-16，send-c）。这条回答答了哪道只由服务判（bridge_reply），平板照它记 on：
// ① 两道红笔问题都没答：没指明答哪道、又没带 fold 的长回答，服务退回、列出 g1、g2；带 fold 的照收，落下后 on 是空的（以前平板把
//    这一轮交上去的红笔全记成它答的）；再回一条短批注指着 g1。
// ② 下一轮交上去：g1 标「红笔（回答过）」，g2 仍是「红笔（问题）」。
// ③ 这一轮只剩 g2 没答：没落点的长回答服务算它答了 g2（回写条目上的 answersRed），落下后它的 on 只有 g2 的笔；
//    存进页面的没有 answersRed（只有 on）。再下一轮 g1、g2 都标回答过。
// 跑法：node tests/run_browser.mjs <临时目录> --files reply_answers.mjs；有一项不对退出码 1。
import { boot, sleep } from '../browser_lib.mjs';

const T = await boot({ name: 'reply-answers', pages: 1 });
const js = T.evalJS;
const S = (expr) => js(`(() => { const S = window.__ink.S; return ${expr}; })()`);
const seg = (pts, n = 6) => pts.slice(1).flatMap((b, k) => Array.from({ length: n }, (_, i) => [pts[k][0] + ((b[0] - pts[k][0]) * i) / n, pts[k][1] + ((b[1] - pts[k][1]) * i) / n])).concat([pts[pts.length - 1]]);
// 一道红笔问题：三笔「之」字形挨着写，像几个字（免得被当成一道线、一个勾、只是记号）
const question = async (y) => {
  await T.tool('red');
  for (const x of [120, 165, 210]) await T.pen(seg([[x, y], [x + 30, y + 10], [x, y + 20], [x + 30, y + 30]]), 150);
  await T.tool('pen');
};
const writes = () => js(`window.__ink.S.page.ai.filter((a) => a.type === 'write').map((a) => ({ text: a.text, on: (a.on || []).slice().sort() }))`);
const landed = (text) => T.waitFor(`window.__ink.S.page.ai.some((a) => a.text === ${JSON.stringify(text)})`, 10000);
const reply = (sub, items) => T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items });
const label = (sub, gid) => { const m = new RegExp(`(?:^|\\n)\\s*${gid}｜[^\\n]*?｜红笔（([^）]*)）`).exec(sub.text || ''); return m && m[1]; };
const savedPage = async () => { await T.saved(); return T.apiJson('/api/page?nb=scratch&i=0'); };

// ================= 1. 两道红笔问题，整页交上去
await question(150);
await question(450);
await T.tap('#check');
const sub1 = await T.waitSub('S1'), m1 = sub1 && T.metaOf(sub1);
const ids = (m, gid) => ((m && m.groups.find((g) => g.id === gid)) || {}).ids || [];
T.ok('（前提）交上去两组，都是红笔问题', Boolean(m1) && m1.groups.map((g) => (g.red ? 'r' : 'k')).join('') === 'rr'
  && label(sub1, 'g1') === '问题' && label(sub1, 'g2') === '问题', m1 && m1.groups.map((g) => [g.id, g.red]));
const refused = await reply(sub1, [{ type: 'write', text: '没指明答哪道的长回答' }]);
T.ok('没指明答哪道、两道都没答：服务退回，列出 g1、g2（服务数到了两道）', typeof refused.error === 'string' && refused.error.includes('g1、g2'), refused);
const kept = await reply(sub1, [{ type: 'write', fold: true, text: '放着的长回答' }]);
T.ok('带 fold 的照收', kept.count === 1, kept);
T.ok('落下了', await landed('放着的长回答'));
let W = await writes();
T.ok('没指明答哪道（服务没给答的哪一组）：on 是空的，不再把这一轮的红笔全记成它答的', W.length === 1 && W[0].on.length === 0, W);
await reply(sub1, [{ type: 'note', anchor: 'g1', text: '先答第一道' }]);
T.ok('指着 g1 的短批注落下了', await landed('先答第一道'));
const p1 = await savedPage();
T.ok('（前提）存好了：短批注的 on 是 g1 的笔', p1.ai.some((a) => a.text === '先答第一道' && (a.on || []).slice().sort().join() === ids(m1, 'g1').slice().sort().join()), p1.ai);

// ================= 2. 下一轮：g1 答过，g2 仍是问题
await T.pen(T.line(120, 750, 200));
await T.tap('#check');
const sub2 = await T.waitSub('S1'), m2 = sub2 && T.metaOf(sub2);
const g = (m, id) => (m && m.groups.find((x) => x.id === id)) || {};
T.ok('下一轮交上去：g1 回答过，g2 没有（平板交的 answered）', Boolean(m2) && g(m2, 'g1').answered === true && !g(m2, 'g2').answered,
  m2 && m2.groups.map((x) => [x.id, x.red, x.answered]));
T.ok('消息里 g1 是「红笔（回答过）」，g2 仍是「红笔（问题）」', label(sub2, 'g1') === '回答过' && label(sub2, 'g2') === '问题', [label(sub2, 'g1'), label(sub2, 'g2')]);

// ================= 3. 只剩 g2：没落点的长回答算答了 g2，on 只有 g2 的笔；页面里不存 answersRed
const one = await reply(sub2, [{ type: 'write', text: '答第二道' }]);
T.ok('只剩一道没答：照收，回话里说算它答了 g2', one.count === 1 && (one.notes || []).some((n) => n.includes('只剩 g2') && n.includes('算它答了 g2')), one);
T.ok('落下了', await landed('答第二道'));
W = await writes();
const w2 = W.find((w) => w.text === '答第二道');
T.ok('它的 on 只有 g2 的笔（不含 g1 的）', Boolean(w2) && w2.on.join() === ids(m2, 'g2').slice().sort().join(), [w2, ids(m2, 'g1'), ids(m2, 'g2')]);
const p2 = await savedPage();
T.ok('存进页面的蓝字里没有 answersRed 这个字段（只有 on）', !JSON.stringify(p2.ai).includes('answersRed') && p2.ai.some((a) => a.text === '答第二道' && Array.isArray(a.on)), p2.ai);
await T.pen(T.line(120, 850, 200));
await T.tap('#check');
const sub3 = await T.waitSub('S1'), m3 = sub3 && T.metaOf(sub3);
T.ok('再下一轮：g1、g2 都标回答过', Boolean(m3) && g(m3, 'g1').answered === true && g(m3, 'g2').answered === true
  && label(sub3, 'g1') === '回答过' && label(sub3, 'g2') === '回答过', m3 && m3.groups.map((x) => [x.id, x.answered]));

// ================= 4. 又写两道（上 A、下 B）。同一次回写：一条短批注指着 B，一条没落点的长回答 → 服务算长回答答了 A，
// 圈号放在 A 旁边（带队加的，2026-12-16）：以前圈号放在「这一轮最后一句还没答的」旁边，同一次先指着 B 的不算答过，会放到 B 旁边
await question(1000);
await question(1250);
await T.tap('#check');
const sub4 = await T.waitSub('S1'), m4 = sub4 && T.metaOf(sub4);
const open4 = (m4 ? m4.groups.filter((x) => x.red && !x.answered) : []).sort((a, b) => a.bbox[1] - b.bbox[1]);
T.ok('（前提）这一轮交上去两道还没答的红笔问题', open4.length === 2, m4 && m4.groups.map((x) => [x.id, x.red, x.answered, x.bbox]));
const [qa, qb] = open4.length === 2 ? open4 : [{ id: 'g?', bbox: [0, 0, 0, 0] }, { id: 'g?', bbox: [0, 0, 0, 0] }];
const four = await reply(sub4, [{ type: 'note', anchor: qb.id, text: '答下面那道' }, { type: 'write', text: '答上面那道' }]);
T.ok('同一次里另一条指着 B：长回答算答了 A', four.count === 2 && (four.notes || []).some((n) => n.includes(`只剩 ${qa.id}`)), four);
T.ok('落下了', await landed('答上面那道'));
const at4 = await js(`(window.__ink.S.page.ai.find((a) => a.text === '答上面那道') || {}).at || null`);
const mid4 = (g) => (g.bbox[1] + g.bbox[3]) / 2;
T.ok('圈号在 A 那一行（不在 B 旁边）', Array.isArray(at4) && Math.abs(at4[1] - mid4(qa)) < Math.abs(at4[1] - mid4(qb)), [at4, qa.bbox, qb.bbox]);
await sleep(200);
T.ok('页面没有报错', !T.errors.length, T.errors);
await T.finish();
