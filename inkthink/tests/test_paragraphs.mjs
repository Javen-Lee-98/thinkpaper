import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import test from 'node:test';
import paragraphs from '../static/paragraphs.js';

test('笔迹版本与服务端夹具相同，平移不影响，挪一笔即改变', () => {
  const stroke = { id: 'c', c: 'r', w: 2.1, pts: Array.from({ length: 8 }, (_, i) => [200 + 8*i, 300 + i%2, .5, 30*i]) };
  assert.deepEqual(paragraphs.readVersion([stroke]), [['c', 'r', 2.1, 8, 2428020773]]);
  const strokes = [stroke, { ...structuredClone(stroke), id: 'd' }];
  const version = paragraphs.readVersion(strokes);
  const move = s => s.pts.forEach(p => { p[0] -= 24.7; p[1] += 10.1; });
  move(strokes[0]);
  assert.notDeepEqual(paragraphs.readVersion(strokes), version);
  move(strokes[1]);
  assert.deepEqual(paragraphs.readVersion(strokes.reverse()), version);
});

test('按首次核对编号，撤销后旧号仍被占用', () => {
  const page = { reads: [{ fix: { at: 19 } }, { fix: { at: 20, previous: { at: 15 } } }] };
  assert.equal(paragraphs.numberReviewed(page), 2);
  assert.deepEqual(page.reads.map(r => r.pid), ['P2', 'P1']);
  delete page.reads[0].fix;
  page.reads.push({ fix: { at: 21 } });
  assert.equal(paragraphs.numberReviewed(page), 1);
  assert.deepEqual(page.reads.map(r => r.pid), ['P2', 'P1', 'P3']);
});

test('卡片按钮和灰字状态都有英文', () => {
  const window = {};
  runInNewContext(readFileSync(new URL('../static/i18n.js', import.meta.url), 'utf8'),
    { window, document: { readyState: 'loading', addEventListener() {} }, location: { search: '?lang=en' }, URLSearchParams });
  assert.equal(window.InkLang.t('读对了'), 'Read correctly');
  assert.equal(window.InkLang.t('已确认'), 'Confirmed');
});
