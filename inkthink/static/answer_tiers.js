// 和 pages.answer_tiers 用同一套读法。查看旧卡片时只产生视图，直到切档或收到正文才落盘。
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.AnswerTiers = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  const names = ['brief', 'clear', 'full'];
  function initialTier(a) {
    if (a.type === 'note' || a.type === 'question' || a.initialTier === 'brief') return 'brief';
    return a.initialTier === 'full' ? 'full' : 'clear';
  }
  function answerTiers(a) {
    const initial = initialTier(a), bodies = { [initial]: a.text || '' };
    for (const m of Array.isArray(a.more) ? a.more : []) {
      if ((m?.redo === 'brief' || m?.redo === 'full') && typeof m.text === 'string' && m.text.trim()) bodies[m.redo] = m.text;
    }
    for (const [name, body] of Object.entries(a.tiers || {})) {
      if (names.includes(name) && typeof body === 'string' && body.trim()) bodies[name] = body;
    }
    const current = names.includes(a.tier) && bodies[a.tier] ? a.tier : initial;
    return { current, bodies, text: bodies[current] };
  }
  function storeTier(a, want, text) {
    a.tiers = answerTiers(a).bodies;
    a.tiers[want] = text.trim();
  }
  return { initialTier, answerTiers, storeTier };
});
