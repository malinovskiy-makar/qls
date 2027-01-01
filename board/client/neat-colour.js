// Цвет «ровного графика»: маркер и закрашенные площади переезжают вместе с
// линиями. Обводка ложится точно на выпрямленную линию, площадь — углами в
// пересечения. Без DOM.
//
// lines — выпрямленные линии одного графика: from — как было нарисовано,
// to — как стало (обе — ломаные [[x, y], …]); S — размер графика.

const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const r1 = (v) => Math.round(v * 10) / 10;

// Ближайшая точка ломаной.
function nearest(L, p) {
  let best = { d: Infinity, q: p };
  for (let i = 0; i + 1 < L.length; i++) {
    const [a, b] = [L[i], L[i + 1]];
    const [ux, uy] = [b[0] - a[0], b[1] - a[1]];
    const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * ux + (p[1] - a[1]) * uy) / (ux * ux + uy * uy || 1)));
    const q = [a[0] + ux * t, a[1] + uy * t];
    const d = dist(p, q);
    if (d < best.d) best = { d, q };
  }
  return best;
}

// Где две выпрямленные линии пересекаются рядом с точкой p.
function meet(A, B, p, reach) {
  let best = null;
  for (let i = 0; i + 1 < A.length; i++) {
    for (let j = 0; j + 1 < B.length; j++) {
      const [a, b, c, d] = [A[i], A[i + 1], B[j], B[j + 1]];
      const [rx, ry, sx, sy] = [b[0] - a[0], b[1] - a[1], d[0] - c[0], d[1] - c[1]];
      const den = rx * sy - ry * sx;
      if (Math.abs(den) < 1e-9) continue;
      const t = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / den;
      const u = ((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / den;
      const e = 0.02;
      if (t < -e || t > 1 + e || u < -e || u > 1 + e) continue;
      const q = [a[0] + rx * t, a[1] + ry * t];
      if (dist(p, q) < reach && (!best || dist(p, q) < dist(p, best))) best = q;
    }
  }
  return best;
}

function dense(P, step) {
  const out = [P[0]];
  for (let i = 1; i < P.length; i++) {
    const n = Math.ceil(dist(P[i - 1], P[i]) / step) || 1;
    for (let k = 1; k <= n; k++) out.push([P[i - 1][0] + ((P[i][0] - P[i - 1][0]) * k) / n, P[i - 1][1] + ((P[i][1] - P[i - 1][1]) * k) / n]);
  }
  return out;
}

// Куда уехал лист вокруг точки: среднее смещение соседних линий.
export function shifter(lines) {
  const moved = [];
  for (const l of lines) for (const p of dense(l.from, 12)) moved.push([p, nearest(l.to, p).q]);
  return (p) => {
    let [x, y, w] = [0, 0, 0];
    for (const [a, b] of moved) {
      const k = 1 / (dist(a, p) ** 2 + 60) ** 2;
      x += k * (b[0] - a[0]);
      y += k * (b[1] - a[1]);
      w += k;
    }
    return w ? [p[0] + x / w, p[1] + y / w] : p;
  };
}

// Вершины ломаной: рисунок от руки, упрощённый с допуском tol (Дуглас — Пекер).
function vertices(P, tol) {
  const keep = [0, P.length - 1];
  const split = (a, b) => {
    let [far, k] = [tol, -1];
    for (let i = a + 1; i < b; i++) {
      const { d } = nearest([P[a], P[b]], P[i]);
      if (d > far) [far, k] = [d, i];
    }
    if (k < 0) return;
    keep.push(k);
    split(a, k);
    split(k, b);
  };
  split(0, P.length - 1);
  return keep.sort((a, b) => a - b);
}

// По какой линии идёт кусок: рядом по всей середине и в ту же сторону.
function under(part, lines, S) {
  const len = dist(part[0], part[part.length - 1]);
  if (len < 0.06 * S) return -1;
  const mid = part.slice(Math.floor(part.length * 0.2), Math.ceil(part.length * 0.8));
  let best = null;
  lines.forEach((l, i) => {
    const near = mid.map((p) => nearest(l.from, p));
    const d = near.reduce((m, n) => m + n.d, 0) / near.length;
    if (Math.max(...near.map((n) => n.d)) > 0.05 * S || (best && d >= best.d)) return;
    const [a, b] = [near[0].q, near[near.length - 1].q];
    const w = [mid[mid.length - 1][0] - mid[0][0], mid[mid.length - 1][1] - mid[0][1]];
    const cos = Math.abs((b[0] - a[0]) * w[0] + (b[1] - a[1]) * w[1]) / (dist(a, b) * Math.hypot(...w) || 1);
    // Поперёк линии кусок не идёт: его тень на ней была бы короткой.
    if (cos > 0.96 && dist(a, b) > 0.7 * Math.hypot(...w)) best = { i, d };
  });
  return best ? best.i : -1;
}

// Путь вдоль линий: куски, идущие по линии, ложатся на неё, на переходе с линии
// на линию ставим их пересечение. null — путь линий не держится.
function follow(P, lines, S, closed) {
  let pts = dense(P, 0.012 * S);
  if (closed) {
    // Обход начинаем с угла, самого дальнего от середины, иначе он потерялся бы.
    const c = [0, 1].map((k) => pts.reduce((m, p) => m + p[k], 0) / pts.length);
    const k = pts.reduce((m, p, i) => (dist(p, c) > dist(pts[m], c) ? i : m), 0);
    pts = pts.slice(k, -1).concat(pts.slice(0, k + 1));
  }
  const vs = vertices(pts, 0.025 * S);
  const runs = [];
  for (let i = 0; i + 1 < vs.length; i++) {
    const part = pts.slice(vs[i], vs[i + 1] + 1);
    const on = under(part, lines, S);
    const last = runs[runs.length - 1];
    if (last && last.on === on) last.part.push(...part.slice(1));
    else runs.push({ on, part });
    if (on < 0) runs[runs.length - 1].bends = (runs[runs.length - 1].bends || 0) + 1;
  }
  // Коротышка между двумя кусками на линиях — скруглённый угол.
  const short = (r) => r.on < 0 && dist(r.part[0], r.part[r.part.length - 1]) < 0.1 * S;
  for (let i = runs.length - 1; i >= 0; i--) {
    const [a, b] = closed ? [runs.at(i - 1), runs[(i + 1) % runs.length]] : [runs[i - 1], runs[i + 1]];
    if (runs.length > 2 && short(runs[i]) && a && b && a.on >= 0 && b.on >= 0) runs.splice(i, 1);
  }
  if (closed && runs.length > 1 && runs[0].on >= 0 && runs[0].on === runs[runs.length - 1].on) runs[0].part = runs.pop().part.concat(runs[0].part);
  if (!runs.some((r) => r.on >= 0)) return null;
  const shift = shifter(lines);
  // Стык двух кусков.
  const corner = (r, q) => {
    const at = r.part[r.part.length - 1];
    if (r.on >= 0 && q.on >= 0) return r.on === q.on ? null : meet(lines[r.on].to, lines[q.on].to, at, 0.2 * S);
    const on = Math.max(r.on, q.on);
    if (on < 0) return null;
    const { q: p } = nearest(lines[on].to, r.on >= 0 ? at : q.part[0]);
    let best = null;
    lines.forEach((l, i) => {
      const x = i === on ? null : meet(lines[on].to, l.to, p, 0.05 * S);
      if (x && (!best || dist(x, p) < dist(best, p))) best = x;
    });
    return best || p;
  };
  const out = [];
  runs.forEach((r, i) => {
    const prev = runs[i - 1] || (closed && runs.length > 1 ? runs[runs.length - 1] : null);
    const next = runs[i + 1] || (closed && runs.length > 1 ? runs[0] : null);
    const [a, b] = [prev && corner(prev, r), next && corner(r, next)];
    const ends = [r.part[0], r.part[r.part.length - 1]];
    let body;
    if (r.on < 0) body = (r.bends < 2 ? ends : r.part).map(shift);
    else {
      const { to } = lines[r.on];
      body = (to.length === 2 ? ends : r.part).map((p) => nearest(to, p).q);
    }
    if (a) body[0] = a;
    if (b) body[body.length - 1] = b;
    out.push(...body);
  });
  if (closed && out.length > 1 && dist(out[0], out[out.length - 1]) < 0.01 * S) out.pop();
  return clean(out, S);
}

// Закрасили область, водя маркером туда-сюда: у такого следа много разворотов.
// Он не держится линий, его только сдвигают вместе с рисунком.
function scribble(P, S) {
  const V = vertices(P, 0.02 * S).map((i) => P[i]);
  let turns = 0;
  for (let i = 1; i + 1 < V.length; i++) {
    const [ax, ay, bx, by] = [V[i][0] - V[i - 1][0], V[i][1] - V[i - 1][1], V[i + 1][0] - V[i][0], V[i + 1][1] - V[i][1]];
    if (ax * bx + ay * by < -0.5 * Math.hypot(ax, ay) * Math.hypot(bx, by)) turns++;
  }
  return turns > 4;
}

// Убираем повторы и точки, лежащие на прямой между соседями.
function clean(P, S) {
  const out = [];
  for (const p of P) if (!out.length || dist(out[out.length - 1], p) > 0.004 * S) out.push(p);
  for (let i = 1; i + 1 < out.length;) {
    const [a, b, c] = [out[i - 1], out[i], out[i + 1]];
    if (nearest([a, c], b).d < 0.003 * S) out.splice(i, 1);
    else i++;
  }
  return out;
}

export function moveColour(items, lines, S) {
  const remove = [];
  const add = [];
  if (!lines.length) return { remove, add };
  for (const it of items) {
    const marker = (it.kind || 'ink') === 'ink' && it.tool === 'marker';
    if (!marker && it.kind !== 'area') continue;
    const n = marker ? 3 : 2;
    if (!it.pts || it.pts.length < 2 * n) continue;
    const P = [];
    for (let i = 0; i + 1 < it.pts.length; i += n) P.push([it.pts[i], it.pts[i + 1]]);
    if (!P.flat().every(Number.isFinite)) continue;
    const path = marker && scribble(P, S) ? null : follow(marker ? P : P.concat([P[0]]), lines, S, !marker);
    const Q = path && path.length > (marker ? 1 : 2) ? path : P.map(shifter(lines));
    const { id, page, t, ...rest } = it;
    add.push({ ...rest, pts: Q.flatMap(([x, y]) => (marker ? [r1(x), r1(y), 0.5] : [r1(x), r1(y)])) });
    remove.push(id);
  }
  return { remove, add };
}
