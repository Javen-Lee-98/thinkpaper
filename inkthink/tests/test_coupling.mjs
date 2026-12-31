// 只在内存里打开闭包，保留生产函数及其原有依赖。每次调用接收同一操作的一批输入。
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import turn from '../static/turn.js';

function source(file) {
  return readFileSync(new URL('../static/' + file, import.meta.url), 'utf8');
}

function replaceOnce(code, anchor, replacement) {
  if (code.split(anchor).length !== 2) throw new Error('找不到唯一的入口 ' + anchor);
  return code.replace(anchor, () => replacement);
}

function tablet() {
  let code = source('app.js');
  const declarations = ['unionBox', 'boxOf', 'moreOf', 'FOLLOW_TYPES', 'NOTE_PAD', 'paperScale',
    'SKETCH_FS', 'noHead', 'raisedOrLowered', 'noTail', 'wordChar', 'measure'];
  const init = declarations.map(name => {
    const matches = code.match(new RegExp('^  const ' + name + ' = .+$', 'gm'));
    if (matches?.length !== 1) throw new Error('找不到唯一的声明 ' + name);
    code = replaceOnce(code, matches[0], '');
    return matches[0];
  });
  const anchor = "  const stage = $('#stage')";
  const entry = `globalThis.app = {
    constants: () => ({ W, M, TW, SCRATCH_H, BADGE_R, BADGE_FS, NOTE_FS, NOTE_LH, CARD_W,
                         DOT_R, NOTE_PAD, SKETCH_FS, OPEN_SIDES, LINE_JOIN_MS, LINE_JOIN_DIST }),
    strokeBox, boxOf, inkStrokes, liveIds: p => [...liveIds(p)].sort(),
    strokeRows: ss => strokeRows(ss).map(row => row.map(s => s.id)),
    gone: (a, ids) => gone(a, new Set(ids)), paperScale,
    badge: a => isBadge(a) ? a.at : null, visibleBadge: a => isBadge(a) && !a.erasedAt,
    dot: a => isDot(a) ? a.dot.at : null, isOpen, badgeBox, dotBox, openBox, replyBadgeAt,
    noteTextBox, inkInBox, centerIn, wrapText,
    labelObstacles: page => labelObstacles(canvasAiItems(page)),
    groupOn: (box, h, bg) => { S.baseH = h; S.bgImg = bg; return groupOn({bbox: box}); },
    edgeSpot,
  }; return;`;
  const scope = {
    URLSearchParams, location: {search: ''}, ReadParagraphs: {},
    // 两端都用一码位一字号的确定性量尺，只隔离系统字体差异。
    document: {createElement: () => ({getContext: () => ({
      measureText(s) { return {width: Array.from(s).length * parseFloat(this.font)}; },
    })})},
  };
  runInNewContext(replaceOnce(code, anchor, init.join('\n') + '\n' + entry + '\n' + anchor),
                  scope, {filename: 'app.js'});
  return scope.app;
}

function roomInternals() {
  const scope = {module: {}};
  const code = replaceOnce(source('label_room.js'), 'return {layout};',
    'return {HEIGHT, pixels, inkMask, candidates, leader, crossingLength, layout};');
  runInNewContext(code, scope, {filename: 'label_room.js'});
  return scope.module.exports;
}

const app = tablet(), room = roomInternals();
const turnScope = {};
runInNewContext(replaceOnce(source('turn.js'), 'const api = ', 'globalThis.dimensions = {W, BADGE_R}; const api = '),
                turnScope, {filename: 'turn.js'});
const calls = {
  ...app, height: turn.heightAt, between: turn.between, box: turn.box,
  turnConstants: () => turnScope.dimensions, labelHeight: () => room.HEIGHT,
  pixels: room.pixels, mask: (strokes, crop) => Array.from(room.inkMask(strokes, crop)),
  candidates: (box, width, crop) => Array.from(room.candidates(box, width, crop)),
  leader: room.leader, crossing: room.crossingLength, layout: room.layout,
};
const [op, cases] = JSON.parse(readFileSync(0, 'utf8'));
console.log(JSON.stringify(cases.map(args => calls[op](...args))));
