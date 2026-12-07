(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.ReadParagraphs = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  function readVersion(strokes) {
    // 所有点相对同一个原笔起点取值。套索整组平移时，版本和交稿时的相同。
    const live = strokes.filter(s => !s.erasedAt && s.pts.length).sort((a, b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
    if (!live.length) return [];
    const [x, y] = live[0].pts[0];
    return live.map(s => {
      let sum = 2166136261;
      for (const pt of s.pts) {
        for (const v of [(pt[0] - x) * 10, (pt[1] - y) * 10, (pt[2] ?? .5) * 1000]) {
          sum = Math.imul(sum ^ Math.round(v), 16777619) >>> 0;
        }
      }
      return [s.id, s.c || '', s.w ?? 2.1, s.pts.length, sum];
    });
  }

  function numberReviewed(page) {
    // 已撤销的条目也保留原号。旧页只在用户交稿或核对时补号，不在载入时写盘。
    let last = 0;
    const missing = [];
    for (const r of page.reads) {
      if (/^P[1-9]\d*$/.test(r?.pid)) last = Math.max(last, Number(r.pid.slice(1)));
      else if (r?.fix) {
        let first = r.fix;
        while (first.previous) first = first.previous;
        missing.push([first.at, r]);
      }
    }
    for (const [, r] of missing.sort((a, b) => a[0] - b[0])) r.pid = 'P' + ++last;
    return missing.length;
  }

  return { readVersion, numberReviewed };
});
