// unittest 逐行送入合成样本。app.js 的计算在原来的闭包里运行，连同所有同名函数声明一起保留。
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { runInNewContext } from 'node:vm';

const require = createRequire(import.meta.url);
let app;
function calculations() {
  const file = resolve('static/app.js');
  const source = readFileSync(file, 'utf8');
  const union = source.match(/^  const unionBox = .*;$/m)?.[0];
  const startUI = '  const stage = ';
  if (!union || !source.includes(startUI)) throw new Error('找不到分组助手或页面初始化入口');
  // 提前初始化原有的分组助手、视口尺寸和挪纸常量，在第一次访问 DOM 前交出计算入口。
  const viewportDeclarations = source.match(/^  (?:let DPR =|const (?:paperW|BLANK_KEEP) =).*$/gm) || [];
  const init = [union, ...viewportDeclarations];
  const code = init.reduce((s, line) => s.replace(line, ''), source).replace(startUI, () => [
    ...init, '  globalThis.calculations = { computeGroups, wholePageSel, elapsed: s => ago(s), state: S,',
    '    started: (year, month, day) => startText(new Date(year, month-1, day, 12).getTime(), new Date(year+1, 6, 15)),',
    '    pan: (width, height, view) => { VW = width; VH = height; return clampView(view); } };',
    '  return;', startUI,
  ].join('\n'));
  const scope = { URLSearchParams, location: { search: '' }, ReadParagraphs: {} };
  runInNewContext(code, scope, { filename: file });
  return scope.calculations;
}

function evaluate([op, input]) {
  if (op === 'groups' || op === 'clip' || op === 'elapsed' || op === 'pan' || op === 'started') {
    app ??= calculations();
    if (op === 'elapsed') return app.elapsed(input);
    if (op === 'started') return app.started(...input);
    if (op === 'pan') {
      const [state, width, height, view] = input;
      Object.assign(app.state, state);
      return app.pan(width, height, view);
    }
    if (op === 'groups') return app.computeGroups(input).map(g => g.strokes.map(s => s.id));
    Object.assign(app.state, input);
    return app.wholePageSel();
  }
  if (op === 'follow') {
    const lasso = require(resolve('static/lasso.js'));
    const [item, picked, live, pickedEnds] = input;
    const args = [item, new Set(picked), new Set(live)];
    if (pickedEnds) args.push(([x, y]) => pickedEnds.some(([a, b]) => a === x && b === y));
    if (lasso.followMode) return lasso.followMode(...args);
    // 修复前的同一决定只有整条跟随和不跟随两个结果。
    return lasso.follows(...args) ? 'go' : '';
  }
  if (op === 'turn') {
    const turn = require(resolve('static/turn.js'));
    const [page, height, directions] = input;
    for (const dir of directions) turn.turnPage(page, dir, { h0: height, mainW: 1000 });
    return page.strokes[0];
  }
  throw new Error('未知测试操作 ' + op);
}

for await (const line of createInterface({ input: process.stdin })) {
  try {
    console.log(JSON.stringify({ result: evaluate(JSON.parse(line)) }));
  } catch (e) {
    console.log(JSON.stringify({ error: String(e.stack) }));
  }
}
