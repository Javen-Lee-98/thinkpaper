/* 截图像素坐标，框含两端。与 label_room.py 共用放置结果夹具。 */
const LabelRoom = (() => {
  const HEIGHT = 16;
  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
  const pixels = (box, crop) => box.map((v, i) => (v - (i % 2 ? crop.y0 : crop.x0)) * crop.scale);

  function fill(mask, crop, left, top, right, bottom) {
    left = Math.max(0, Math.floor(left));
    right = Math.min(crop.w - 1, Math.ceil(right));
    if (left > right) return;
    const last = Math.min(crop.h - 1, Math.ceil(bottom));
    for (let y = Math.max(0, Math.floor(top)); y <= last; y++) {
      mask.fill(1, y * crop.w + left, y * crop.w + right + 1);
    }
  }

  function inkMask(strokes, crop) {
    const mask = new Uint8Array(crop.w * crop.h);
    for (const st of strokes) {
      if (st.erasedAt || !st.pts?.length) continue;
      let pressure = 0, left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
      const points = st.pts.map(([x, y, p]) => {
        pressure = Math.max(pressure, p || .5);
        x = (x - crop.x0) * crop.scale;
        y = (y - crop.y0) * crop.scale;
        left = Math.min(x, left);
        right = Math.max(x, right);
        top = Math.min(y, top);
        bottom = Math.max(y, bottom);
        return [x, y];
      });
      // 平板和服务端的线宽都要罩住，单点的服务端画法半径是 0.6 倍笔宽。
      const halfWidth = Math.max(points.length === 1 ? .6 : 0, (.45 + .9 * pressure) / 2);
      const radius = 1 + crop.scale * (st.w ?? 2.1) * halfWidth;
      if (right + radius < 0 || bottom + radius < 0 || left - radius >= crop.w || top - radius >= crop.h) continue;
      if (Math.min(right - left, bottom - top) <= 2) {
        fill(mask, crop, left - radius, top - radius, right + radius, bottom + radius);
        continue;
      }
      for (let i = 1; i < points.length; i++) {
        let [ax, ay] = points[i - 1], [bx, by] = points[i];
        if (ay > by) {
          [ax, bx] = [bx, ax];
          [ay, by] = [by, ay];
        }
        if (by - ay <= 2 || Math.abs(ax - bx) <= 2) {
          fill(mask, crop, Math.min(ax, bx) - radius, ay - radius, Math.max(ax, bx) + radius, by + radius);
          continue;
        }
        const slope = (bx - ax) / (by - ay);
        const last = Math.min(crop.h - 1, Math.ceil(by + radius));
        for (let y = Math.max(0, Math.floor(ay - radius)); y <= last; y++) {
          const a = ax + clamp(y - 1 - radius - ay, 0, by - ay) * slope;
          const b = ax + clamp(y + 1 + radius - ay, 0, by - ay) * slope;
          fill(mask, crop, Math.min(a, b) - radius, y, Math.max(a, b) + radius, y);
        }
      }
    }
    return mask;
  }

  function* candidates([l, t, r, b], width, crop) {
    // 沿边试两端和中点；长线可能只有中段在局部图内。
    const xs = [l, Math.floor((l + r - width) / 2), r - width + 1].map(x => clamp(x, 0, crop.w - width));
    const ys = [t, Math.floor((t + b - HEIGHT) / 2), b - HEIGHT + 1].map(y => clamp(y, 0, crop.h - HEIGHT));
    for (const gap of [2, 8, 16, 24, 32, 40, 48]) {
      const diagonal = Math.floor(gap / Math.sqrt(2));
      yield [l - width + 1 - diagonal, t - HEIGHT + 1 - diagonal];
      for (const y of ys) yield [l - width + 1 - gap, y];
      for (const x of xs) yield [x, t - HEIGHT + 1 - gap];
      for (const y of ys) yield [r + gap, y];
      for (const x of xs) yield [x, b + gap];
    }
  }

  function leader([l, t, r, b], [x0, y0, x1, y1]) {
    let nearest = Infinity, line = null;
    for (const [bx, by] of [[x0, y0], [x1, y0], [x0, y1], [x1, y1]]) {
      const ax = clamp(bx, l, r), ay = clamp(by, t, b);
      const distance = (ax - bx) ** 2 + (ay - by) ** 2;
      if (distance < nearest) {
        nearest = distance;
        line = [ax, ay, bx, by];
      }
    }
    return line;
  }

  function crossingLength([ax, ay, bx, by], ink, crop) {
    const dx = bx - ax, dy = by - ay, n = Math.max(Math.abs(dx), Math.abs(dy));
    let hits = 0;
    for (let i = 1; i <= n; i++) {
      const x = Math.round(ax + dx * i / n), y = Math.round(ay + dy * i / n);
      if (x < 0 || y < 0 || x >= crop.w || y >= crop.h) break;
      hits += ink[y * crop.w + x];
    }
    return Math.round(hits * Math.hypot(dx, dy) * 1024 / n);
  }

  function layout(groups, strokes, blue, crop) {
    if (!groups.length) return [];
    const ink = inkMask(strokes, crop), occupied = ink.slice(), placed = [];
    for (const b of blue) fill(occupied, crop, ...pixels(b, crop));
    for (const g of groups) {
      const width = 8 * g.id.length + 4, box = pixels(g.bbox, crop).map(Math.round);
      const seen = new Set();
      let best = null, bestCost = Infinity;
      for (const [x, y] of candidates(box, width, crop)) {
        const r = x + width - 1, b = y + HEIGHT - 1, key = y * crop.w + x;
        if (x < 0 || y < 0 || r >= crop.w || b >= crop.h || seen.has(key)) continue;
        seen.add(key);
        let busy = false;
        for (let row = y; row <= b && !busy; row++) {
          busy = occupied.subarray(row * crop.w + x, row * crop.w + r + 1).includes(1);
        }
        if (busy) continue;
        const distance = Math.hypot(Math.max(box[0] - r, x - box[2], 0), Math.max(box[1] - b, y - box[3], 0));
        if (distance > 3 * HEIGHT) continue;
        const rect = [x, y, r, b], line = distance > 4 ? leader(rect, box) : null;
        const cost = line ? crossingLength(line, ink, crop) : 0;
        if (cost < bestCost) {
          bestCost = cost;
          best = {id: g.id, box: rect, line};
        }
        if (cost === 0) break;
      }
      if (best) {
        placed.push(best);
        fill(occupied, crop, ...best.box);
      }
    }
    return placed;
  }
  return {layout};
})();
if (typeof window !== 'undefined') window.LabelRoom = LabelRoom;
if (typeof module !== 'undefined') module.exports = LabelRoom;
