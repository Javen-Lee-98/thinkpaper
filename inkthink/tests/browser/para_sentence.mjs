// 黑字一句话分几组写：连起来认、已读段落表合行按版面的行（2026-11-27 用户点头；2026-12-02 版面第二步改成按位置，
// 见 docs/PRODUCT.md 第 2 节「黑字一句话分几组写」「组只当地址」）。
// 在真页面上：
//  ① 同一行写四组（第二、三组之间停 12 秒），下面另一行先写一组、再在它左边补一组 → 交：用这一页存好的数据在电脑上拼
//     「连起来认」的串，第一行四组拼成一串；第二行回头补在左边的也和右边那组按位置拼成一串（M1 起不看写的先后）；
//  ② 回六组的读法 → 再交：都没核过，消息里不写（〔2026-12-17-1〕）；记录里一组一行，第一行四组、第二行两组（按位置从左到右）各记着合成一行；
//  ③ 「读对了」只点第一组 → 再交：两种混着不合，消息里只有核过的第一组；四组都点 → 再交：合成「P1、P2、P3、P4 …｜已确认」一行。
import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { APP, boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'para_sentence' });
const sid = 'S1', label = '#aiRoot > .reads > .read';
const zig = (x, y) => [[x, y], [x + 30, y + 10], [x, y + 20], [x + 30, y + 30]]; // 「之」字形：像一个字，高 30
async function send(name) {
  T.ok(`存好了（${name}）`, await T.saved());
  await T.tap('#check');
  const sub = await T.waitSub(sid, 120);
  T.ok(`交上去了（${name}）`, Boolean(sub && sub.id));
  return { sub, meta: sub && T.metaOf(sub) };
}
// 记录（meta.json 的 paragraphs）里记着的版面行：哪几组合成一行（重复的只算一次）
const lineRefs = (meta) => [...new Set((meta.paragraphs || []).flatMap((r) => (r.table_lines || []).map((l) => l.refs.join())))].join(' ');
const rowsOf = (text) => text.split('\n').filter((s) => /^(—|P\d)/.test(s) && s.includes('｜黑｜'));

if (await T.evalJS('window.__ink.S.flow')) await T.evalJS('window.__ink.toggleFlow()');
// ① 第一行：一个字宽的空隙（平板不并成一组，连起来认够得着）
await T.pen(zig(200, 300));
await T.sleep(2500);
await T.pen(zig(265, 300));
await T.sleep(12000);
await T.pen(zig(330, 300));
await T.sleep(2500);
await T.pen(zig(395, 300));
await T.sleep(2500);
// 第二行：先写右边的，再回头补左边的
await T.pen(zig(265, 600));
await T.sleep(2500);
await T.pen(zig(200, 600));
const one = await send('第一次');
T.ok('第一次交：六组', Boolean(one.meta) && one.meta.groups.length === 6, one.meta && one.meta.groups.map((g) => [g.id, g.bbox]));

const page = await T.apiJson('/api/page?nb=scratch&i=0');
const tmp = mkdtempSync(join(tmpdir(), 'ink-para-sentence-'));
try {
  writeFileSync(join(tmp, 'page.json'), JSON.stringify(page), 'utf8');
  writeFileSync(join(tmp, 'groups.json'), JSON.stringify(one.meta.groups), 'utf8');
  const out = execFileSync(PY, ['-c', `import json, sys
from pathlib import Path
import inksheet, pages, relations
page = json.loads(Path(sys.argv[1]).read_text('utf-8'))
groups = json.loads(Path(sys.argv[2]).read_text('utf-8'))
mine = pages.sent_groups(groups, page)
ranked = inksheet.priority(groups, mine, text_only=True)
print(json.dumps(sorted(ids for ids, _ in inksheet.join_chains(groups, ranked, layout=relations.page_layout(groups, mine)))))`, join(tmp, 'page.json'), join(tmp, 'groups.json')], { cwd: APP, encoding: 'utf8' }).trim();
  T.ok('连起来认：第一行四组拼成一串（中间停了 12 秒），第二行回头补在左边的按位置拼成一串', out === '[["g1", "g2", "g3", "g4"], ["g6", "g5"]]', out);
} finally {
  rmSync(tmp, { recursive: true, force: true });
}

// ② 回读法 → 再交
const texts = { g1: '边', g2: '界', g3: '条', g4: '件', g5: '右', g6: '左' };
const rep = await T.post('/bridge/reply', { sid, submission: one.sub.id,
  items: Object.entries(texts).map(([anchor, text]) => ({ type: 'read', anchor, text })) });
T.ok('读法落到纸上', rep.ok === true && await T.waitFor('window.__ink.S.page.reads.length === 6', 10000), rep);
await T.pen(zig(600, 900));                        // 补一笔别处的黑字，好再交
const two = await send('第二次');
T.ok('都没核过：消息里没有段落表；记录里第一行四组合成一行，第二行按位置从左到右合成一行',
  rowsOf(two.sub.text).length === 0 && !two.sub.text.includes('已读段落表') && lineRefs(two.meta) === 'g1,g2,g3,g4 g6,g5',
  [rowsOf(two.sub.text), lineRefs(two.meta)]);
T.ok('存着的段落表还是一组一行，每组是自己的读法、都没核过', Boolean(two.meta.paragraphs)
  && two.meta.paragraphs.map((r) => [r.group, r.text, r.pid || '', r.status].join('|')).join() === 'g1,g2,g3,g4,g5,g6'.split(',').map((g) => `${g}|${texts[g]}||AI 读·未核`).join(),
  two.meta.paragraphs && two.meta.paragraphs.map((r) => [r.group, r.text, r.pid, r.status, r.table_lines]));

// ③ 「读对了」
await T.evalJS('window.__ink.setReads(true)');
await T.sleep(1150);
async function confirm(text) {
  const c = await T.evalJS(`(() => { const e = [...document.querySelectorAll(${JSON.stringify(label)})].find((e) => e.textContent.trim().startsWith(${JSON.stringify(text)}));
    if (!e) return null; const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
  T.ok(`灰字「${text}」在纸上`, Boolean(c), c);
  if (!c) return;
  await T.fingerTapAt(c[0], c[1]);
  T.ok(`「读对了」出来了（${text}）`, await T.visible('#qcRight'));
  await T.tap('#qcRight');
  T.ok(`存好了（${text} 读对了）`, await T.saved());
}
await confirm('边');
const three = await send('第三次');
T.ok('只确认了第一组：两种混着不合，消息里只有核过的那一组',
  JSON.stringify(rowsOf(three.sub.text)) === JSON.stringify(['P1 [g1｜黑｜已确认] 边']),
  rowsOf(three.sub.text));
for (const t of ['界', '条', '件']) await confirm(t);
const four = await send('第四次');
T.ok('四组都确认：合成一行', rowsOf(four.sub.text)[0] === 'P1、P2、P3、P4 [g1、g2、g3、g4｜黑｜已确认] 边界条件', rowsOf(four.sub.text));
await T.finish();
