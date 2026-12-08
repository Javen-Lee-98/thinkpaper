// 示意图缩小后字不出框、标签不互相压（2026-12-07 S4）。服务那一半（sketchlay.py）：太宽就折行，框和间距按平板最后的字号留；
// 平板这一半（app.js 的 buildSketch）：框里的字量过放不下就缩小，连线上的字碰上框或别的字就换到线的另一边、沿线挪开，
// 竖着的线上的字写在线的右边；图在纸上占的地方（W0、H0）还是原来的算法。喂四张编的示意图，经页面画出来，查：
// 1. 服务排的 8 层长链（dir: "LR"）：折成几行，框里的字不用缩、不出框，连线上的字不压框、不互相叠。
// 2. 服务排的三层竖排带字：连线上的字不压框，写在竖线的右边（原来写在线的「上方」，竖线的上方就是上面那个框里）。
// 3. 旧写法（Claude 自己报坐标）照原来的排版画的 8 层一行（宽 1488，平板缩到 0.49 倍）：框里的字缩到放得下；
//    占的地方和原来的算法一样（W0 = 宽 × k，H0 = 高 × k + 图注 36）。
// 4. 旧写法里一个框正挡在连线上方：连线上的字换到线的下面，不压那个框。
// 改坏哪里，哪一条会报错：去掉 fitFs（框里的字照 fsOf 不缩）→「旧写法 8 层一行：框里的字不比框宽」；
// SKETCH_SPOTS 只留第一处 →「框挡在线上方：连线上的字让到别处，不压框」；edgeSpot 的法线改成一律朝上
// （let nx = 0, ny = -1，字还在线的中段、往上让）→「三层竖排：连线上的字写在竖线的右边」，只这一条
// （平板 k = 2 时两个框隔得远，字在线的中段碰不到上面那个框，「三层竖排：连线上的字不压框」查不出；2026-12-07 改坏跑过）；
// buildSketch 的 k、W0、H0 改了 →「四张图占的地方还是原来的算法」；
// 字号缩法改成别的（比如不按 √k）→「8 层长链：框里的字就用平板原来的字号」（服务按 √k 留的框）。
// 2026-12-07 带队的跑过，23 项都对；同一天按外部审查改完 sketchlay 以后帮手又跑了一次，也是 23 项都对；
// 看图检查那两处（分组框包住组里的字、折行的线进框前留够箭头）改完以后再跑，还是 23 项都对。
// 跑法：node tests/run_browser.mjs <临时目录> --only sketch_fit；有一项不对退出码 1。
import { spawnSync } from 'node:child_process';
import { boot, APP, PY } from '../browser_lib.mjs';

const T = await boot({ name: 'sketch-fit' });
const meets = (p, q) => p[0] < q[2] && p[2] > q[0] && p[1] < q[3] && p[3] > q[1];
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

const EIGHT = ['提出问题', '查阅文献', '建立模型', '推导公式', '数值仿真', '搭建实验', '对比结果', '写成论文'];
const chain = (names, labels, extra) => Object.assign({ type: 'sketch', nodes: names,
  edges: names.slice(1).map((b, i) => Object.assign({ from: names[i], to: b }, labels[i] ? { text: labels[i] } : {})) }, extra);
const LONG = chain(EIGHT, { 0: '调研', 3: '验证', 6: '整理' }, { dir: 'LR', text: '长链' });
const TALL = chain(['买菜', '洗菜', '切菜'], { 0: '回家以后', 1: '热油' }, { dir: 'TB', text: '竖排' });
// 照原来的排版（框宽 = 20 号字宽 + 30，层间 80）画的 8 层一行：宽 1488、高 101，Claude 自己报坐标的旧写法
const oldRow = () => {
  const shapes = [];
  EIGHT.forEach((t, i) => shapes.push({ type: 'rect', x: 24 + i * 190, y: 31, w: 110, h: 46, text: t }));
  for (let i = 0; i < 7; i++) {
    const s = { type: 'line', pts: [[24 + i * 190 + 114, 54], [24 + (i + 1) * 190 - 4, 54]], arrow: 'end' };
    if (i % 3 === 0) s.text = ['调研', '验证', '整理'][i / 3];
    shapes.push(s);
  }
  return { type: 'sketch', shapes, w: 1488, h: 101, text: '旧写法' };
};
// 旧写法：一个框正挡在「连起来」那条线的中段上方
const BLOCKED = { type: 'sketch', w: 600, h: 300, text: '挡着', shapes: [
  { type: 'rect', x: 40, y: 150, w: 160, h: 46, text: '左边' }, { type: 'rect', x: 400, y: 150, w: 160, h: 46, text: '右边' },
  { type: 'rect', x: 230, y: 104, w: 140, h: 46, text: '挡在上面' },
  { type: 'line', pts: [[204, 173], [396, 173]], arrow: 'end', text: '连起来' }] };
const ITEMS = [LONG, TALL, oldRow(), BLOCKED];

// 服务给结构的那两张会排成什么样：在电脑上用同一个 sketchlay 算一遍（和服务 clean_item 里一样，排版是确定的）
const lay = spawnSync(PY, ['-c', `import sys, json
sys.path.insert(0, sys.argv[1])
import sketchlay as L
print(json.dumps([L.layout(*L.clean(o)) for o in json.loads(sys.argv[2])]))`, APP, JSON.stringify([LONG, TALL])], { encoding: 'utf8' });
const [layLong, layTall] = JSON.parse(lay.stdout || '[{},{}]');
T.ok('电脑上算出了服务的排版', Array.isArray(layLong.shapes) && Array.isArray(layTall.shapes), lay.stderr.slice(-300));
const SHAPES = [layLong, layTall, ITEMS[2], ITEMS[3]];

// 1. 红笔问一句，点「AI」，Claude 回四张示意图（都不指着字：从上往下一张张放在页面内容下面）
await T.tap('#tools [data-tool=red]');
await T.pen(T.line(120, 120, 260));
await T.tap('#check');
const sub = await T.waitSub('S1');
T.ok('交上去了', Boolean(sub), sub);
const rep = await T.post('/bridge/reply', { sid: 'S1', submission: sub.id, items: ITEMS });
T.ok('服务收下了 4 条', rep.ok === true && rep.count === 4, rep);
await T.waitFor(`window.__ink.S.page && window.__ink.S.page.ai.filter((a) => a.type === 'sketch').length >= 4`, 15000);
await T.evalJS(`(() => { window.__written = false; window.__ink.S.aiQueue.then(() => { window.__written = true; }); })()`);
T.ok('四张都画完了', await T.waitFor('window.__written', 60000), null);
const got = await T.evalJS(`(() => { const S = window.__ink.S; return { W: S.W, ai: JSON.parse(JSON.stringify(S.page.ai.filter((a) => a.type === 'sketch'))) }; })()`);
const caps = ['长链', '竖排', '旧写法', '挡着'];
const sk = caps.map((c) => got.ai.find((a) => a.text === c));
T.ok('四张都在这一页上', sk.every(Boolean), got.ai.map((a) => a.text));

// 每张图：从 hit 反推出左上角和缩放（hit = [x0 − 8, y0 − 8, x0 + W0 + 8, y0 + H0 + 8]），把形状换成纸上的坐标
const view = sk.map((a, i) => {
  const s = SHAPES[i], x0 = a.hit[0] + 8, y0 = a.hit[1] + 8, W0 = a.hit[2] - a.hit[0] - 16, H0 = a.hit[3] - a.hit[1] - 16;
  const kOld = clamp(((got.W - 96) * 0.8) / s.w, 0.3, 2), k = W0 / s.w;
  const rect = (r) => r.type === 'ellipse' ? [x0 + (r.cx - r.rx) * k, y0 + (r.cy - r.ry) * k, x0 + (r.cx + r.rx) * k, y0 + (r.cy + r.ry) * k]
    : [x0 + r.x * k, y0 + r.y * k, x0 + (r.x + r.w) * k, y0 + (r.y + r.h) * k];
  const nodes = s.shapes.filter((r) => (r.type === 'rect' || r.type === 'ellipse') && r.text).map((r) => ({ text: r.text, box: rect(r) }));
  const edgeTexts = s.shapes.filter((r) => (r.type === 'line' || r.type === 'curve') && r.text).map((r) => r.text);
  const lb = (t) => a.labels.find((l) => l.text === t);
  const lbBox = (l) => [l.x, l.y, l.x + l.w, l.y + l.fs * 1.2];
  return { a, s, x0, y0, W0, H0, k, kOld, nodes, edgeTexts, lb, lbBox, area: [x0 - 1, y0 - 1, x0 + W0 + 1, y0 + s.h * k + 1] };
});

// 2. 占的地方还是原来的算法：W0 = 宽 × k，H0 = 高 × k + 图注 36，k = clamp(((S.W − 96) × 0.8) / 宽, 0.3, 2)（旧图重画时不会变大）
T.ok('四张图占的地方还是原来的算法（W0、H0）', view.every((v) => Math.abs(v.W0 - v.s.w * v.kOld) < 0.25 && Math.abs(v.H0 - (v.s.h * v.kOld + 36)) < 0.25),
  view.map((v) => [v.a.text, v.W0, v.s.w * v.kOld, v.H0, v.s.h * v.kOld + 36]));
T.ok('旧写法 8 层一行：平板缩到 0.49 倍左右（S.W = 1000）', got.W === 1000 && Math.abs(view[2].kOld - 723.2 / 1488) < 1e-6, [got.W, view[2].kOld]);

// 3. 框里的字：不比框宽（左右都在框里），字号不小于缩字的下限 12
const inBox = (v) => v.nodes.map((n) => { const l = v.lb(n.text); return [n.text, Boolean(l) && l.x >= n.box[0] - 0.5 && l.x + l.w <= n.box[2] + 0.5 && l.fs >= 12, l, n.box]; });
for (const [i, name] of [[0, '8 层长链'], [1, '三层竖排'], [2, '旧写法 8 层一行'], [3, '框挡在线上方']]) {
  const r = inBox(view[i]);
  T.ok(`${name}：框里的字不比框宽`, r.every((x) => x[1]), r.filter((x) => !x[1]));
}
const fs0 = clamp(20 * Math.sqrt(view[0].kOld), 14, 34);
T.ok('8 层长链：框里的字就用平板原来的字号（服务按这个字号留够了框，不用缩）', view[0].nodes.every((n) => Math.abs(view[0].lb(n.text).fs - fs0) < 0.11),
  [fs0, view[0].nodes.map((n) => view[0].lb(n.text).fs)]);
T.ok('8 层长链：折成了几行（框不都在一行）', new Set(view[0].nodes.map((n) => Math.round(n.box[1]))).size >= 2, view[0].nodes.map((n) => n.box));
T.ok('8 层长链：缩放不小于 0.6（太宽就折行）', view[0].kOld >= 0.6 - 1e-9, view[0].kOld);
T.ok('旧写法 8 层一行：原来的字号放不下，缩小了', view[2].nodes.some((n) => view[2].lb(n.text).fs < clamp(20 * Math.sqrt(view[2].kOld), 14, 34) - 0.1),
  view[2].nodes.map((n) => view[2].lb(n.text).fs));

// 4. 连线上的字：不压节点的框，和别的字（框里的字、连线上的字）不叠，都在图占的那块里
const edgeOk = (v) => v.edgeTexts.map((t) => {
  const l = v.lb(t), b = l && v.lbBox(l);
  const others = v.a.labels.filter((x) => x !== l && x.text !== v.a.text).map(v.lbBox);
  return [t, Boolean(l) && !v.nodes.some((n) => meets(b, n.box)) && !others.some((o) => meets(b, o))
    && b[0] >= v.area[0] && b[1] >= v.area[1] && b[2] <= v.area[2] && b[3] <= v.area[3], b];
});
for (const [i, name] of [[0, '8 层长链'], [1, '三层竖排'], [2, '旧写法 8 层一行']]) {
  const r = edgeOk(view[i]);
  T.ok(`${name}：连线上的字不压框、不和别的字叠`, r.length > 0 && r.every((x) => x[1]), r);
}
const blocked = edgeOk(view[3]);
T.ok('框挡在线上方：连线上的字让到别处，不压框', blocked.length === 1 && blocked[0][1], [blocked, view[3].nodes]);
const lb3 = view[3].lb('连起来'), lineY = view[3].y0 + 173 * view[3].k;
T.ok('框挡在线上方：字换到了线的下面', Boolean(lb3) && lb3.y > lineY, [lb3, lineY]);
const tall = view[1].lb('回家以后'), top = view[1].nodes.find((n) => n.text === '买菜');
T.ok('三层竖排：连线上的字写在竖线的右边', Boolean(tall && top) && tall.x > (top.box[0] + top.box[2]) / 2, [tall, top]);

// 5. 存下来的就是画出来的；刷新后照原样（已经画在纸上的不重排，占的地方不变）
T.ok('自己存上了', await T.saved(), null);
await T.reload();
await T.waitFor(`window.__ink.S.page && window.__ink.S.page.ai.filter((a) => a.type === 'sketch').length >= 4`, 15000);
const again = await T.evalJS(`JSON.parse(JSON.stringify(window.__ink.S.page.ai.filter((a) => a.type === 'sketch')))`);
T.ok('刷新后四张图的位置、字都和刚画的一样', caps.every((c, i) => { const b = again.find((a) => a.text === c); return b && JSON.stringify(b.hit) === JSON.stringify(sk[i].hit) && JSON.stringify(b.labels) === JSON.stringify(sk[i].labels); }),
  again.map((a) => [a.text, a.hit]));

await T.finish();
