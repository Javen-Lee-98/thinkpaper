import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import test from 'node:test';
import tiers from '../static/answer_tiers.js';

test('旧页只读算档，重写取最新，所有原段保留', () => {
  const a = { text: '原文', more: [{ redo: 'full', text: '旧展开' }, { redo: 'full', text: '新展开' },
    { q: '为什么', text: '追问回应' }, { redo: 'brief', text: '简短' }] };
  const copy = structuredClone(a);
  assert.deepEqual(tiers.answerTiers(a), { current: 'clear', text: '原文', bodies: { clear: '原文', full: '新展开', brief: '简短' } });
  assert.deepEqual(a, copy);
});
test('三档回写只存入对应正文，保留当前选择和红字追问', () => {
  for (const want of ['brief', 'clear', 'full']) {
    const initial = want === 'clear' ? 'full' : 'clear';
    const more = [{ text: '追问回应' }], card = { text: '交稿正文', initialTier: initial, more: structuredClone(more) };
    tiers.storeTier(card, want, '新正文');
    assert.equal(tiers.answerTiers(card).current, initial);
    assert.equal(tiers.answerTiers(card).text, '交稿正文');
    card.tier = want;
    assert.equal(tiers.answerTiers(card).text, '新正文');
    assert.deepEqual(card.more, more);
  }
});
test('无记录默认讲清楚，新格式优先', () => {
  assert.equal(tiers.answerTiers({ text: '原文' }).current, 'clear');
  assert.deepEqual(tiers.answerTiers({ text: '原文', more: [{ redo: 'brief', text: '旧' }],
    tier: 'brief', tiers: { brief: '新' } }), { current: 'brief', bodies: { clear: '原文', brief: '新' }, text: '新' });
});
test('三格和每句新提示都有英文，包括内嵌的档名', () => {
  const window = {};
  runInNewContext(readFileSync(new URL('../static/i18n.js', import.meta.url), 'utf8'),
    { window, document: { readyState: 'loading', addEventListener() {} }, location: { search: '?lang=en' }, URLSearchParams });
  const { t } = window.InkLang;
  for (const label of ['简短', '讲清楚', '展开讲']) {
    for (const phrase of [label, '「' + label + '」写好了', '连不上电脑，暂时写不了「' + label + '」；已有的档仍可切换']) {
      assert.doesNotMatch(t(phrase), /[\u3400-\u9fff]/);
      assert.ok(t(phrase).includes(t(label)));
    }
  }
  for (const phrase of ['纸上保留你批过的原文', '旁边放不下，收成了圈号 3，点圈号能看', '已请「test」把圈号 3 讲清楚', '已发送']) {
    assert.doesNotMatch(t(phrase), /[\u3400-\u9fff]/);
  }
});
