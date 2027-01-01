// Штриховка «ровного графика». Штрихи от руки значат «закрась эту область»:
// находим, в какой области между линиями они лежат, и отдаём её целиком, от
// границы до границы. Как она закрашена, решает рисование (econ.js, paintArea).
// Без DOM.
//
// walls   — границы: ровные линии, кривые, пунктиры и оси ([[x, y], …]);
// strokes — штрихи: { P, color, len }, уже переехавшие вместе с линиями;
// S       — размер графика.

const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const r1 = (v) => Math.round(v * 10) / 10;

// Место точки p на отрезке: доля длины и расстояние.
function onto(a, b, p) {
  const [ux, uy] = [b[0] - a[0], b[1] - a[1]];
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * ux + (p[1] - a[1]) * uy) / (ux * ux + uy * uy || 1)));
  const q = [a[0] + ux * t, a[1] + uy * t];
  return { t, q, d: dist(p, q) };
}

function closest(L, p) {
  // Сначала только ищем звено: место на нём считаем один раз, в конце.
  let [k, best] = [-1, Infinity];
  for (let i = 0; i + 1 < L.length; i++) {
    const [ax, ay, bx, by] = [L[i][0], L[i][1], L[i + 1][0], L[i + 1][1]];
    const [ux, uy] = [bx - ax, by - ay];
    const t = Math.max(0, Math.min(1, ((p[0] - ax) * ux + (p[1] - ay) * uy) / (ux * ux + uy * uy || 1)));
    const [dx, dy] = [p[0] - ax - ux * t, p[1] - ay - uy * t];
    const d = dx * dx + dy * dy;
    if (d < best) [k, best] = [i, d];
  }
  return k < 0 ? { d: Infinity } : onto(L[k], L[k + 1], p);
}

function crossing(a, b, c, d) {
  const [rx, ry, sx, sy] = [b[0] - a[0], b[1] - a[1], d[0] - c[0], d[1] - c[1]];
  const den = rx * sy - ry * sx;
  if (Math.abs(den) < 1e-9) return null;
  const t = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / den;
  const u = ((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / den;
  return t < 0 || t > 1 || u < 0 || u > 1 ? null : [a[0] + rx * t, a[1] + ry * t];
}

const areaOf = (P) => P.reduce((m, p, i) => {
  const q = P[(i + 1) % P.length];
  return m + p[0] * q[1] - q[0] * p[1];
}, 0) / 2;

export function within(P, [x, y]) {
  let odd = false;
  for (let i = 0, j = P.length - 1; i < P.length; j = i++) {
    const [[ax, ay], [bx, by]] = [P[i], P[j]];
    if (ay > y !== by > y && x < ((bx - ax) * (y - ay)) / (by - ay) + ax) odd = !odd;
  }
  return odd;
}

// Области, на которые линии делят рисунок.
export function faces(walls, S) {
  const near = 0.004 * S;
  const segs = walls.flatMap((L) => L.slice(1).map((p, i) => [L[i], p])).filter(([a, b]) => dist(a, b) > 1e-6);
  // Линия не дошла до соседней на волосок: область всё равно замкнута.
  for (const L of walls) {
    for (const e of [L[0], L[L.length - 1]]) {
      const gap = walls.filter((M) => M !== L).map((M) => closest(M, e)).sort((p, q) => p.d - q.d)[0];
      if (gap && gap.d > near && gap.d < 0.045 * S) segs.push([e, gap.q]);
    }
  }
  const nodes = [];
  const put = (p) => {
    let k = nodes.findIndex((q) => dist(p, q) < near);
    if (k < 0) k = nodes.push(p) - 1;
    return k;
  };
  for (const [a, b] of segs) {
    put(a);
    put(b);
  }
  for (let i = 0; i < segs.length; i++) {
    for (let j = i + 1; j < segs.length; j++) {
      const c = crossing(...segs[i], ...segs[j]);
      if (c) put(c);
    }
  }
  const next = nodes.map(() => new Set());
  for (const [a, b] of segs) {
    const on = nodes.map((p, k) => ({ k, ...onto(a, b, p) })).filter((o) => o.d < near).sort((p, q) => p.t - q.t);
    for (let i = 0; i + 1 < on.length; i++) {
      next[on[i].k].add(on[i + 1].k);
      next[on[i + 1].k].add(on[i].k);
    }
  }
  // Хвосты линий области не ограничивают.
  const tips = nodes.map((_, k) => k).filter((k) => next[k].size === 1);
  while (tips.length) {
    const k = tips.pop();
    for (const m of next[k]) {
      next[m].delete(k);
      if (next[m].size === 1) tips.push(m);
    }
    next[k].clear();
  }
  const turn = (k, m) => Math.atan2(nodes[m][1] - nodes[k][1], nodes[m][0] - nodes[k][0]);
  const round = next.map((to, k) => [...to].sort((p, q) => turn(k, p) - turn(k, q)));
  const seen = new Set();
  const out = [];
  round.forEach((to, k0) => {
    for (const m0 of to) {
      if (seen.has(`${k0} ${m0}`)) continue;
      const P = [];
      let [k, m] = [k0, m0];
      while (!seen.has(`${k} ${m}`)) {
        seen.add(`${k} ${m}`);
        P.push(nodes[k]);
        const at = round[m].indexOf(k);
        [k, m] = [m, round[m][(at + round[m].length - 1) % round[m].length]];
      }
      if (areaOf(P) > 0.0004 * S * S) out.push(P);
    }
  });
  return out;
}

const COVER = 0.42; // такую долю области штрихи занимают, если закрашивали её

const median = (a) => a.slice().sort((p, q) => p - q)[a.length >> 1];

// Прямая по точкам: середина, направление и самый большой отход.
function lineOf(P) {
  const c = [0, 1].map((k) => P.reduce((m, p) => m + p[k], 0) / P.length);
  let [xx, xy, yy] = [0, 0, 0];
  for (const [x, y] of P) {
    xx += (x - c[0]) ** 2;
    xy += (x - c[0]) * (y - c[1]);
    yy += (y - c[1]) ** 2;
  }
  const a = Math.atan2(2 * xy, xx - yy) / 2;
  const u = [Math.cos(a), Math.sin(a)];
  const t = P.map((p) => (p[0] - c[0]) * u[0] + (p[1] - c[1]) * u[1]);
  const off = P.map((p) => Math.abs((p[1] - c[1]) * u[0] - (p[0] - c[0]) * u[1]));
  const at = (v) => [c[0] + u[0] * v, c[1] + u[1] * v];
  return { u, off: Math.max(...off), a: at(Math.min(...t)), b: at(Math.max(...t)) };
}

// Отрезок тянем в обе стороны, пока не упрётся в границу.
function reachOut({ a, b, u }, walls, far) {
  const go = (p, k) => {
    const q = [p[0] + k * u[0] * far, p[1] + k * u[1] * far];
    let hit = null;
    for (const L of walls) {
      for (let i = 0; i + 1 < L.length; i++) {
        const c = crossing(p, q, L[i], L[i + 1]);
        if (c && (!hit || dist(p, c) < dist(p, hit))) hit = c;
      }
    }
    return hit || p;
  };
  return [go(a, -1), a, b, go(b, 1)];
}

// Какую долю области занимают штрихи.
function cover(f, ink, reach) {
  const [xs, ys] = [0, 1].map((i) => f.map((p) => p[i]));
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const step = Math.sqrt(areaOf(f) / 250);
  let [all, hit] = [0, 0];
  for (let x = x0 + step / 2; x < x1; x += step) {
    for (let y = y0 + step / 2; y < y1; y += step) {
      if (!within(f, [x, y])) continue;
      all++;
      if (ink.some((P) => (P.length > 1 ? closest(P, [x, y]).d : dist(P[0], [x, y])) < reach)) hit++;
    }
  }
  return all ? hit / all : 0;
}

// Закрашенные области и штрихи, которые в них ушли.
function choose(F, mine, reach, S) {
  // Хвостик за границей области — рука проскочила, соседнюю он не красит.
  const ink = F.map(() => []);
  const tails = F.map(() => 0);
  for (const s of mine) {
    if (s.along) continue;
    const at = s.P.map((p) => F.findIndex((f) => within(f, p)));
    const runs = [];
    s.P.forEach((p, i) => {
      if (i && at[i] === at[i - 1]) runs[runs.length - 1].P.push(p);
      else runs.push({ f: at[i], P: [p] });
    });
    const step = s.len / (s.P.length - 1);
    runs.forEach((r, i) => {
      if (r.f >= 0 && ((i && i < runs.length - 1) || r.P.length * step > Math.min(0.055 * S, 0.5 * s.len))) {
        ink[r.f].push(r.P);
        if (r.P.length < 0.5 * s.P.length) tails[r.f]++;
      }
    });
  }
  const full = F.filter((f, k) => ink[k].length && cover(f, ink[k], reach) >= (ink[k].length === tails[k] && ink[k].length < 3 ? 0.75 : COVER));
  return full;
}

// strokes — штрихи { P, color, size, len, of }: росчерк туда-сюда уже разбит на
// махи, of у них общий. rest — остальное нарисованное: { P, color, len, of }.
export function fillHatch(walls, strokes, rest, S) {
  const F = faces(walls, S);
  const out = { areas: [], used: new Set() };
  const taken = [];
  const put = (f, color) => {
    const c = [0, 1].map((k) => f.reduce((m, p) => m + p[k], 0) / f.length);
    // Вторым цветом поверх — с другим наклоном, иначе первого не видно.
    const twin = taken.some((t) => t.color !== color && (t.f === f || within(t.f, c)));
    taken.push({ f, color });
    out.areas.push({ kind: 'area', pts: f.flatMap((p) => p.map(r1)), color, hatch: twin ? -1 : 1 });
  };
  for (const color of new Set(strokes.map((s) => s.color))) {
    let mine = strokes.filter((s) => s.color === color);
    // Мелкая волна вдоль одной линии — её выделили, а не закрасили область.
    for (const of of new Set(mine.map((s) => s.of))) {
      const own = mine.filter((s) => s.of === of);
      if (own.length < 6 || dist(own[0].P[0], own[own.length - 1].P[0]) < 4 * median(own.map((s) => s.len))) continue;
      if (own.filter((s) => walls.some((L) => [s.P[0], s.P[s.P.length - 1]].every((p) => closest(L, p).d < 0.035 * S))).length > 0.7 * own.length) mine = mine.filter((s) => s.of !== of);
    }
    // Обводка границы область не красит.
    // Штрих в ряду таких же, даже если область узкая и он идёт вдоль её края, — штриховка.
    const beside = (s) => {
      const L = lineOf(s.P);
      const row = mine.filter((t) => t !== s && t.len > 0.4 * s.len && t.len < 2.5 * s.len && Math.abs(lineOf(t.P).u[0] * L.u[0] + lineOf(t.P).u[1] * L.u[1]) > 0.94)
        .map((t) => closest(t.P, s.P[s.P.length >> 1]).d);
      return row.filter((d) => d < 0.07 * S).length > 1 && row.every((d) => d > 0.008 * S);
    };
    for (const s of mine) s.along = walls.some((L) => s.P.every((p) => closest(L, p).d < 0.03 * S)) && !beside(s);
    if (mine.every((s) => s.along)) continue;
    const mids = mine.map((s) => s.P[s.P.length >> 1]);
    const gaps = mine.map((s, i) => Math.min(...mine.map((t, j) => (i === j ? Infinity : closest(t.P, mids[i]).d)))).filter((d) => d < 0.2 * S);
    const gap = gaps.length ? median(gaps) : 0.04 * S;
    const reach = Math.max(0.02 * S, Math.min(0.06 * S, 0.8 * gap)) + median(mine.map((s) => s.size)) / 2;
    // Доля границы области, которая идёт по настоящим линиям.
    const firm = (f) => {
      let [all, on] = [0, 0];
      f.forEach((p, i) => {
        const q = f[(i + 1) % f.length];
        const d = dist(p, q);
        all += d;
        for (const k of [0.1, 0.3, 0.5, 0.7, 0.9]) if (walls.some((L) => closest(L, [p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k]).d < 0.01 * S)) on += d / 5;
      });
      return on / all;
    };
    const share = (fs, P) => P.filter((p) => fs.some((f) => within(f, p) || closest([...f, f[0]], p).d < 0.05 * S)).length / P.length;
    const all = mine;
    const done = [];
    const home = (P) => share(done, P);
    const settle = (full) => {
      done.push(...full);
      for (const of of new Set(mine.map((s) => s.of))) {
        const own = all.filter((s) => s.of === of);
        // Палочка буквы стоит рядом с областью, но не в ней.
        if (own.length === 1 && own[0].len < 0.08 * S && !own[0].P.some((p) => done.some((f) => within(f, p)))) continue;
        if (own.reduce((m, s) => m + home(s.P) * s.len, 0) >= 0.6 * own.reduce((m, s) => m + s.len, 0)) out.used.add(of);
      }
      // Штрих того же ряда, который не узнали раньше: в области ему не место.
      for (const s of rest) {
        if (s.color !== color || out.used.has(s.of) || home(s.P) < 0.9) continue;
        // Буква рядом с областью или в ней: её чёрточки касаются друг друга.
        if (rest.some((r) => r !== s && r.color === color && r.len < 0.3 * S && home(r.P) > 0.9 && Math.min(...s.P.map((p) => closest(r.P, p).d)) < 0.012 * S && Math.abs(lineOf(r.P).u[0] * lineOf(s.P).u[0] + lineOf(r.P).u[1] * lineOf(s.P).u[1]) < 0.88)) continue;
        const near = mine.filter((t) => out.used.has(t.of) && closest(t.P, s.P[s.P.length >> 1]).d < 2.5 * reach);
        const L = lineOf(s.P);
        // Короткий огрызок в самом углу области: наклон у него случайный. Слово
        // внутри области стоит не у края и не в одиночку.
        if (near.length && s.len < 0.07 * S && L.off < 0.012 * S && done.some((f) => s.P.every((p) => closest([...f, f[0]], p).d < 0.05 * S))
          && !rest.some((r) => r !== s && !out.used.has(r.of) && r.len < 0.3 * S && Math.min(...r.P.map((p) => closest(s.P, p).d)) < 0.04 * S)) out.used.add(s.of);
        if (near.some((t) => s.len < 2.5 * t.len && s.len > 0.25 * t.len && Math.abs(lineOf(t.P).u[0] * L.u[0] + lineOf(t.P).u[1] * L.u[1]) > 0.88)) out.used.add(s.of);
      }
      mine = mine.filter((s) => home(s.P) < 0.6);
    };
    settle(choose(F, mine, reach, S));
    // Линия прошла сквозь закрашенное, и последнему штриху ряда достался угол за
    // ней: штрих там стоит, значит, красили и угол.
    const size = (fs) => fs.reduce((m, f) => m + areaOf(f), 0);
    const alike = (s, t) => Math.abs(lineOf(t.P).u[0] * lineOf(s.P).u[0] + lineOf(t.P).u[1] * lineOf(s.P).u[1]) > 0.88;
    const late = mine.concat(rest.filter((s) => s.color === color && lineOf(s.P).off < 0.012 * S && all.some((t) => alike(s, t) && closest(t.P, s.P[s.P.length >> 1]).d < 3 * reach)
      && !rest.some((r) => r !== s && r.color === color && Math.min(...s.P.map((p) => closest(r.P, p).d)) < 0.03 * S)));
    const corner = done.length ? F.filter((f) => !done.includes(f) && areaOf(f) < 0.7 * size(done)
      && f.some((p, i) => done.some((g) => closest([...g, g[0]], [0, 1].map((k) => (p[k] + f[(i + 1) % f.length][k]) / 2)).d < 0.005 * S))
      && late.some((s) => s.P.filter((p) => within(f, p)).length > 0.4 * s.P.length && all.some((t) => t !== s && t.len > 0.5 * s.len && alike(s, t)))
      && cover(f, late.map((s) => s.P.filter((p) => within(f, p))).filter((P) => P.length), 1.3 * reach) > 0.3) : [];
    if (corner.length) settle(corner);
    // Область открыта: с этой стороны линии нет. Границей служит сам край
    // штриховки — ровная прямая по концам штрихов или крайний штрих.
    while (mine.length > 2) {
      const group = [mine[0]];
      for (const s of group) for (const t of mine) if (!group.includes(t) && Math.min(closest(s.P, t.P[t.P.length >> 1]).d, closest(t.P, s.P[s.P.length >> 1]).d) < Math.max(2.2 * gap, 0.04 * S)) group.push(t);
      const long = group.reduce((m, s) => (s.len > m.len ? s : m));
      const u = lineOf(long.P).u;
      const t = (p) => p[0] * u[0] + p[1] * u[1];
      const d = (p) => p[1] * u[0] - p[0] * u[1];
      const ends = group.map((s) => (t(s.P[0]) < t(s.P[s.P.length - 1]) ? [s.P[0], s.P[s.P.length - 1]] : [s.P[s.P.length - 1], s.P[0]]));
      const row = group.slice().sort((p, q) => d(p.P[p.P.length >> 1]) - d(q.P[q.P.length >> 1]));
      const edge = (sets, far) => sets.flatMap((P) => {
        if (walls.some((L) => far(P.map((p) => closest(L, p).d)) < 0.04 * S)) return [];
        const L = lineOf(P);
        return L.off < 0.05 * S && dist(L.a, L.b) > 0.02 * S ? [reachOut(L, walls, 0.15 * S).filter((p, i, Q) => !i || dist(p, Q[i - 1]) > 1e-6)] : [];
      });
      const tips = edge([ends.map((e) => e[0]), ends.map((e) => e[1])], median);
      const sides = edge([row[0].P, row[row.length - 1].P], (d) => Math.max(...d));
      for (const more of [tips, tips.concat(sides)]) {
        if (group.length < 4 || !more.length || median(group.map((s) => s.len)) < 0.1 * S) continue; // «(1, 1)» — тоже четыре штриха рядом
        const full = choose(faces([...walls, ...more], S), group, reach, S);
        // Без настоящих линий вокруг это не область, а росчерк или слово.
        const held = full.every((f) => firm(f) > 0.45);
        const ok = full.length && held && group.reduce((m, s) => m + share(full, s.P), 0) > 0.7 * group.length;
        if (!ok) continue;
        settle(full);
        break;
      }
      mine = mine.filter((s) => !group.includes(s));
    }
    // Штрихи области остались на листе — второй штриховки поверх не кладём.
    for (const f of done) if (all.some((s) => out.used.has(s.of) && share([f], s.P) > 0.3)) put(f, color);
  }
  return out;
}
