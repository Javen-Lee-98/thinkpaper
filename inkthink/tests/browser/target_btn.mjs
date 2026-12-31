// 通过工具栏选收件对话，再到服务上查实际投递和原来的绑定。
import { join } from 'node:path';
import { execFileSync } from 'node:child_process';
import { boot, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'target-btn', pages: 2, sessions: [{ sid: 'A', label: 'paper' }, { sid: 'B', label: 'notes' }] });
const js = T.evalJS;
const pad = await T.apiJson('/api/notebook/new', { method: 'POST', body: JSON.stringify({ title: '随笔' }) });
const info = (nb = 'scratch') => T.apiJson('/api/notebook?nb=' + encodeURIComponent(nb));
const label = () => js("document.querySelector('#targetBtn').title");
const onceRow = (sid) => `.tp-pair[data-sid="${sid}"] .tp-once`;
const once = async (sid) => { await T.tap('#targetBtn'); await T.tap(onceRow(sid)); };
let y = 160;
async function write() {
  await T.pen(T.line(120, y, 200));
  y += 25;
  await T.saved();
}
async function got(sid) {
  const sub = await T.waitSub(sid);
  T.ok('投给 ' + sid + '，另一个对话没有收到', Boolean(sub) && !(await T.poll(sid === 'A' ? 'B' : 'A')));
  return sub;
}
async function layout(name, bar = '#tools') {
  const result = await js(`(() => {
    const bar = document.querySelector('${bar}'), buttons = [...bar.querySelectorAll('button')].filter(b => b.getClientRects().length);
    const rect = e => e.getBoundingClientRect(), r = rect(bar), t = buttons.find(b => b.matches('.target-btn')), b = rect(t);
    return { onScreen: [bar, ...buttons].every(e => { const q = rect(e); return q.left >= 0 && q.right <= innerWidth && q.top >= 0 && q.bottom <= innerHeight; }),
      fits: buttons.every(e => { const q = rect(e); return q.top >= r.top && q.bottom <= r.bottom && q.left >= r.left && q.right <= r.right; }),
      order: t.previousElementSibling.matches('.size-btn') && t.nextElementSibling.matches('#check, #barCheck'),
      space: rect(t.previousElementSibling).right <= b.left && b.right <= rect(t.nextElementSibling).left,
      // 看上去和旁边的「讲清楚 ▾」一样高；能点到的范围至少 44 高、42 宽（从中心往四边半像素半像素地探，和 hit_targets.mjs 一个量法）
      sameHeight: Math.abs(b.height - rect(t.previousElementSibling).height) < 0.6,
      touch: (() => { const cx = b.left + b.width / 2, cy = b.top + b.height / 2;
        const hit = (x, y) => { const e = document.elementFromPoint(x, y); return Boolean(e) && (e === t || t.contains(e)); };
        const go = (dx, dy) => { let k = 0; while (k < 160 && hit(cx + dx * (k + 1) / 2, cy + dy * (k + 1) / 2)) k++; return k / 2; };
        return go(0, -1) + go(0, 1) >= 43.5 && go(-1, 0) + go(1, 0) >= 41.5; })() };
  })()`);
  T.ok(name, Object.values(result).every(Boolean), result);
  await T.shot(name + '.png');
}

await T.openNotebook('scratch');
T.ok('未选时写选对话', (await label()).includes('选对话'));
await write();
await T.tap('#check');
T.ok('第一次交先问', await T.visible('#targetPick'));
await T.tap(onceRow('B'));
await got('B');
T.ok('只交一次，草稿本仍未绑定', !(await info()).target);

await T.tap('#targetBtn');
await T.shot('pick-list.png'); // 单子的样子：每行右边一个「只这一次」
await T.tap('button.tp-sess[data-sid=B]', 600);
T.ok('点整行记住 notes', (await info()).target.sid === 'B');
await T.tap('#targetBtn');
await T.tap('button.tp-sess[data-sid=A]', 600);
T.ok('平时发给 paper，两个入口一致（钮上不标 Claude，抽屉那一行标）', (await T.text('#targetBtn .target-name')) === 'paper' && (await label()).includes('paper') && (await T.text('#actTarget')) === '这本发往：Claude paper ▾');
await write();
await T.tap('#check');
const a = await got('A');
await once('B');
T.ok('临时选 notes，平时仍是 paper', (await label()).includes('这一次 notes') && (await info()).target.sid === 'A');
// 先在已有回答上点重写，临时选择应一直等到下一次交纸。
await T.post('/bridge/reply', { sid: 'A', submission: a.id, items: [{ type: 'write', anchor: 'g1', q: '怎么写？', text: '纸上原来的回答' }] });
T.ok('蓝字已经写回', await T.waitFor("window.__ink.S.page.ai.some(a => a.type === 'write')"));
await js('window.__ink.S.aiQueue.then(() => true)');
await js("window.__ink.openCard(window.__ink.S.page.ai.find(a => a.type === 'write'))");
await T.saved();
await T.tap('#acTiers [data-want="brief"]');
await got('A');
T.ok('重写后这一次还在', (await label()).includes('这一次 notes'));
await js('window.__ink.closeCard()');
await write();
await T.tap('#check');
const b = await got('B');
T.ok('回执写这次真正交给的对话', (await T.text('#toast')).includes('已发给「Claude notes」'));
T.ok('实际收件对话收到作者说明', b.text.includes('不是这个对话写的'));
T.ok('交完恢复', !(await label()).includes('这一次') && (await label()).includes('paper') && (await info()).target.sid === 'A');
await write();
await T.tap('#check');
await got('A');

for (const action of ['取消', '点已选行取消', '翻页', '换本', '刷新']) {
  await once('B');
  if (action === '取消') { await T.tap('#targetBtn'); await T.tap('#cancelOnce'); }
  if (action === '点已选行取消') {
    await T.tap('#targetBtn');
    T.ok('选过的一行写取消这一次', (await T.text(onceRow('B'))) === '取消这一次');
    await T.tap(onceRow('B'));
  }
  if (action === '翻页') { await T.openPage(1); await T.openPage(0); }
  if (action === '换本') { await T.openNotebook(pad.id); await T.openNotebook('scratch'); }
  if (action === '刷新') await T.reload();
  T.ok(action + '后恢复平时的对话', !(await label()).includes('这一次') && (await label()).includes('paper'));
  await write();
  await T.tap('#check');
  await got('A');
}

await T.tap('#targetBtn');
await T.tap('#tpLocal', 600);
await T.tap('#targetBtn');
T.ok('本地本子只显示本地状态，列表里没有临时发送', (await label()).includes('只在本地') && (await T.count('.tp-once')) === 0);
await T.tap('button.tp-sess[data-sid=A]', 600);

// 两页都写过再选一次，两页要进同一份投递。
await T.openPage(1);
await write();
await T.openPage(0);
await write();
await once('B');
await T.tap('#check');
const batch = await got('B');
T.ok('两页一起交给 notes，平时的去向保留', (await T.text('#toast')).includes('已把 2 页发给「Claude notes」')
  && (await info()).target.sid === 'A' && !(await label()).includes('这一次') && Boolean(batch));

const img = join(T.ROOT, 'push.png');
execFileSync(PY, ['-c', 'import pymupdf as f,sys; f.Pixmap(f.csRGB,f.IRect(0,0,400,300),0).save(sys.argv[1])', img]);
const pushed = await T.post('/bridge/show', { sid: 'B', path: img });
await T.openNotebook(pushed.nb);
const before = (await info(pushed.nb)).pageInfo[0];
T.ok('推送页显示推它的对话', (await label()).includes('notes') && (await T.text('#actTarget')).startsWith('这一页发往'));
await once('A');
await write();
await T.tap('#check');
await got('A');
const after = (await info(pushed.nb)).pageInfo[0];
T.ok('推送页的去向和作者保留', JSON.stringify([before.push, before.to]) === JSON.stringify([after.push, after.to]) && (await label()).includes('notes'));

await T.openNotebook('scratch');
// 小钮的宽度是定死的：字从对话名换成「这一次 对话名」再换回来，右下角那一条的左端（笔、橡皮）不跟着挪
const toolsLeft = () => js("document.querySelector('#tools').getBoundingClientRect().left");
const left0 = await toolsLeft(), name0 = await label();
await once('B');
const left1 = await toolsLeft(), name1 = await label();
await T.tap('#targetBtn');
await T.tap('#cancelOnce');
const left2 = await toolsLeft();
T.ok('小钮上的字变了，右下角那一条的左端没挪', name0 !== name1 && name1.includes('这一次') && Math.abs(left0 - left1) < 0.6 && Math.abs(left0 - left2) < 0.6, [name0, name1, left0, left1, left2]);
for (const [name, width, height, en] of [['landscape', 1194, 834], ['portrait', 834, 1194], ['narrow', 744, 1133], ['english', 744, 1133, true], ['english-portrait', 834, 1194, true]]) {
  await T.cdp('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: true });
  if (en) {
    await T.go('&lang=en');
    await once('B');
    T.ok('英文临时选择', (await label()).includes('Once notes'));
    await T.tap('#targetBtn');
    T.ok('英文取消和只这一次', await T.text('#cancelOnce') === 'Cancel just once' && await T.text(onceRow('A')) === 'Just once');
    await T.tap('#cancelOnce');
  }
  await T.sleep(500);
  await layout(name);
  // 钮上的对话名整个放得下，不被省略号吃掉（2026-12-15 起 Claude 的对话在单子里、抽屉那一行、提示里标「Claude」，钮上照旧不标：
  // 钮是定宽的，加了「Claude 」竖屏就只剩「Claude …」，看不到是哪个文件夹）。窄屏钮上只有箭头，不查
  if (width > 760) {
    const fit = await js(`(() => { const e = document.querySelector('#tools .target-name'); return { text: e.textContent, whole: e.scrollWidth <= e.clientWidth + 1 }; })()`);
    T.ok(name + '：钮上的对话名 paper 整个放得下', fit.text === 'paper' && fit.whole, fit);
  }
  await T.tap('#toolsBars', 700);
  await layout(name + '-bar', '#bar');
  await T.tap('#barTarget');
  T.ok('顶栏也打开同一张列表', await T.visible('#targetPick') && await T.visible(onceRow('B')));
  await T.tap('#targetPickCancel');
  await T.tap('#fsBtn', 700);
  await layout(name + '-reopened');
}
// 长名在钮上截短，读屏和长按时还能看到全名。
const longName = 'conference-notes-and-handwritten-derivations';
await T.post('/bridge/hello', { sid: 'L', label: longName, cwd: T.ROOT });
T.ok('新连上的对话已经出现在平板上', await T.waitFor("window.__ink.S.sessions.some(s => s.sid === 'L')"));
await once('L');
T.ok('长名有省略号，说明里有全名', (await T.text('#targetBtn .target-name')).endsWith('…') && (await label()).includes(longName)
  && (await js("document.querySelector('#targetBtn').getAttribute('aria-label')")).includes(longName));
await T.tap('#targetBtn');
await T.tap('#cancelOnce');
await T.post('/bridge/bye', { sid: 'L' });
T.stopHello();
await once('B');
await T.post('/bridge/bye', { sid: 'B' });
await write();
await T.tap('#check');
T.ok('临时对话断开：提示、取消，平时的对话没收到', await T.waitFor("document.querySelector('#toast').textContent.includes('override was cleared')") && !(await T.poll('A')) && !(await label()).includes('Once'));
await T.post('/bridge/bye', { sid: 'A' });
T.ok('已绑定的对话断开时写明', await T.waitFor("document.querySelector('#targetBtn').title.includes('(disconnected)')"));
await T.openNotebook(pad.id);
T.ok('没有连接也能打开空列表', (await label()).includes('No conversation connected'));
await T.tap('#targetBtn');
T.ok('空列表可打开', await T.visible('#targetPick') && !(await T.count('.tp-sess')));
await T.finish();
