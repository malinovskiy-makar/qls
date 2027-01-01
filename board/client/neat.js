// «Ровный график»: рисунок от руки → ровные оси, прямые, пунктиры и кривые.
//
// Без DOM и сети. На входе элементы листа (формат — model.js и
// geom.js), на выходе — что убрать и что положить. Документ модуль не меняет:
// замену делает вызывающий, одной правкой (replaceItems).
//
//   neatGraph(items) → {
//     ok,          // false — не уверены, на листе ничего менять не надо
//     remove,      // id распознанных линий
//     add,         // новые элементы без id, page и t
//     confidence,  // 0…1
//     reason,      // почему нет: 'empty' | 'no-axes' | 'unsure' | 'done' — уже ровный (при ok — null)
//   }
//
// Правило: выравниваем, но не исправляем. Подписи и всё неузнанное остаются как
// нарисованы, маркер и заливка едут за линиями. Штриховку заменяет своя, на всю
// область (neat-hatch.js). Что с чем пересекалось или чего касалось, то и дальше
// пересекается и касается, и почти на том же месте.
//
// Ход: 1) оси; 2) пунктиры, прямые, ломаные, кривые; 3) узлы — места, где
// линии встречаются; 4) одна общая подгонка: каждая прямая проходит как можно
// ближе к своему рисунку и точно через свои узлы; 5) кривые — через те же узлы.
//
// Размеры в долях S — среднего размера осей, поэтому масштаб рисунка не важен.

import { dropRepeats } from './geom.js';
import { moveColour, shifter } from './neat-colour.js';
import { fillHatch } from './neat-hatch.js';

const DEG = Math.PI / 180;

const T = {
  axisTilt: 16 * DEG, // насколько ось от руки может быть наклонена
  axisBow: 0.09, // и выгнута (доля длины)
  looseTilt: 20 * DEG, // то же, когда ось вынимаем из штриха с крюком или кривой
  looseBow: 0.13,
  lineBow: 0.07, // прямая: больший прогиб — уже кривая
  flat: 5.5 * DEG, // почти горизонтальная или вертикальная — ровно по оси
  flatDash: 12 * DEG, // пунктир чаще всего проекция, у него запас больше
  parallel: 3.5 * DEG,
  minLine: 0.16, // короче — подпись или штрих
  loneLine: 0.35, // короче и ни с чем не встречается — подчёркивание, дробь
  touch: 0.045, // конец линии ближе этого к другой линии — касается
  node: 0.03, // встречи ближе этого — одна точка
  turned: 3.5 * DEG, // обе оси повёрнуты заодно на столько — повёрнут весь рисунок
  minConfidence: 0.5,
  spare: 0.3, // если больше на листе ничего нет
};

// ---------- Мелочи ----------

const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

// Угол между направлениями без учёта стороны: 0…90°.
function angleBetween(a, b) {
  const d = Math.abs(a - b) % Math.PI;
  return Math.min(d, Math.PI - d);
}

function pathLength(P) {
  let s = 0;
  for (let i = 1; i < P.length; i++) s += dist(P[i - 1], P[i]);
  return s;
}

function boxOf(P) {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const [x, y] of P) {
    x0 = Math.min(x0, x);
    x1 = Math.max(x1, x);
    y0 = Math.min(y0, y);
    y1 = Math.max(y1, y);
  }
  return { x0, y0, x1, y1, cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, ext: Math.max(x1 - x0, y1 - y0) };
}

// Точки через равный шаг по длине: дальше веса не зависят от скорости пера.
function resample(P, n) {
  const total = pathLength(P);
  if (P.length < 2 || !total) return [P[0].slice(), P[P.length - 1].slice()];
  const out = [P[0].slice()];
  let k = 1;
  let acc = 0;
  for (let i = 1; i < P.length; i++) {
    const d = dist(P[i - 1], P[i]);
    while (k < n - 1 && acc + d >= (total * k) / (n - 1)) {
      const t = ((total * k) / (n - 1) - acc) / d;
      out.push([P[i - 1][0] + (P[i][0] - P[i - 1][0]) * t, P[i - 1][1] + (P[i][1] - P[i - 1][1]) * t]);
      k++;
    }
    acc += d;
  }
  out.push(P[P.length - 1].slice());
  return out;
}

// Прямая по точкам (кратчайшие расстояния): центр, направление, концы и прогиб.
function fitLine(P) {
  let cx = 0;
  let cy = 0;
  for (const p of P) {
    cx += p[0] / P.length;
    cy += p[1] / P.length;
  }
  let xx = 0;
  let xy = 0;
  let yy = 0;
  for (const p of P) {
    const x = p[0] - cx;
    const y = p[1] - cy;
    xx += x * x;
    xy += x * y;
    yy += y * y;
  }
  const ang = Math.atan2(2 * xy, xx - yy) / 2;
  let ux = Math.cos(ang);
  let uy = Math.sin(ang);
  const first = P[0];
  const last = P[P.length - 1];
  if ((last[0] - first[0]) * ux + (last[1] - first[1]) * uy < 0) {
    ux = -ux;
    uy = -uy;
  }
  let t0 = Infinity;
  let t1 = -Infinity;
  let d0 = Infinity;
  let d1 = -Infinity;
  for (const p of P) {
    const x = p[0] - cx;
    const y = p[1] - cy;
    const t = x * ux + y * uy;
    const d = y * ux - x * uy;
    t0 = Math.min(t0, t);
    t1 = Math.max(t1, t);
    d0 = Math.min(d0, d);
    d1 = Math.max(d1, d);
  }
  return {
    c: [cx, cy], u: [ux, uy], ang, len: t1 - t0, spread: d1 - d0,
    a: [cx + ux * t0, cy + uy * t0], b: [cx + ux * t1, cy + uy * t1],
  };
}

const offLine = (L, p) => (p[1] - L.c[1]) * L.u[0] - (p[0] - L.c[0]) * L.u[1];
const along = (L, p) => (p[0] - L.c[0]) * L.u[0] + (p[1] - L.c[1]) * L.u[1];

// Углы ломаной (Рамер — Дуглас — Пекер): номера вершин.
function corners(P, tol) {
  const keep = [0, P.length - 1];
  const stack = [[0, P.length - 1]];
  while (stack.length) {
    const [i, j] = stack.pop();
    let best = tol;
    let at = -1;
    const [ax, ay] = P[i];
    const dx = P[j][0] - ax;
    const dy = P[j][1] - ay;
    const l = Math.hypot(dx, dy);
    for (let k = i + 1; k < j; k++) {
      const d = l > 1e-9 ? Math.abs((P[k][1] - ay) * dx - (P[k][0] - ax) * dy) / l : dist(P[k], P[i]);
      if (d > best) {
        best = d;
        at = k;
      }
    }
    if (at > 0) {
      keep.push(at);
      stack.push([i, at], [at, j]);
    }
  }
  return keep.sort((a, b) => a - b);
}

// Прямой ли штрих. Крючки на концах (перо дрогнуло при отрыве) отбрасываем.
function straightPart(P, bow) {
  const whole = fitLine(P);
  const total = pathLength(P);
  if (whole.len > 0 && whole.spread <= bow * whole.len && total <= whole.len * 1.25) return { P, L: whole };
  const ks = corners(P, 0.04 * total);
  let i = 0;
  for (let k = 1; k + 1 < ks.length; k++) if (ks[k + 1] - ks[k] > ks[i + 1] - ks[i]) i = k;
  const part = P.slice(ks[i], ks[i + 1] + 1);
  const n = P.length - 1;
  if (part.length < 3 || ks[i + 1] - ks[i] < 0.88 * n || ks[i] > 0.07 * n || n - ks[i + 1] > 0.07 * n) return null;
  const L = fitLine(part);
  return L.spread <= bow * L.len ? { P: part, L } : null;
}

// Первая встреча двух отрезков: доля по первому, доля по второму.
function cross(a, b, c, d) {
  const rx = b[0] - a[0];
  const ry = b[1] - a[1];
  const sx = d[0] - c[0];
  const sy = d[1] - c[1];
  const den = rx * sy - ry * sx;
  if (Math.abs(den) < 1e-9) return null;
  const t = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / den;
  const u = ((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / den;
  return [t, u];
}

// ---------- Чтение листа ----------

const EVEN = 73; // точек в готовой кривой

function readStroke(it, index) {
  const raw = [];
  const pts = dropRepeats(it.pts); // линии с iPad, записанные до 28.12
  for (let i = 0; i + 1 < pts.length; i += 3) {
    const p = [pts[i], pts[i + 1]];
    if (!Number.isFinite(p[0]) || !Number.isFinite(p[1])) return null;
    if (!raw.length || dist(raw[raw.length - 1], p) > 1e-6) raw.push(p);
  }
  if (!raw.length) return null;
  const len = pathLength(raw);
  const P = raw.length > 1 ? resample(raw, clamp(Math.round(len / 4), 8, 160)) : [raw[0], raw[0]];
  // Видимая толщина: у пера с нажимом она примерно 1,1·size, у «Ровной» ручки
  // 1,6·size (render.js). Фигуры рисуются толщиной 1,1·size.
  const size = ((it.size || 2) * (it.th === 0 ? 1.6 : 1.1)) / 1.1;
  // Ровная кривая с прошлого нажатия: второй раз её не подгоняем, иначе она
  // каждый раз чуть сползает.
  const even = it.th === 0 && it.sim === 0 && pts.length === 3 * EVEN && pts.every((v, i) => i % 3 < 2 || v === 0.5);
  return { id: it.id, index, color: it.color, size, len, P, box: boxOf(P), used: false, even: even ? raw : null };
}

// Линию прервали и продолжили с того же места: конец одного штриха у начала
// другого, а вместе они прямые. Короткий кусок от руки легко уходит вбок на
// несколько градусов, и по одному отклонению его не узнать.
function continues(A, B, gap) {
  const ends = Math.min(...[A.L.a, A.L.b].flatMap((p) => [dist(p, B.L.a), dist(p, B.L.b)]));
  if (ends > 0.65 * gap) return false;
  const both = fitLine(A.P.concat(B.P));
  // Хвостик дрожит сильнее длинной линии: угол ему прощаем, а прогиб — меньше.
  const turned = angleBetween(A.L.ang, B.L.ang) > 7 * DEG;
  return both.spread <= (turned ? 0.03 : 0.04) * both.len && both.len > 0.9 * (A.L.len + B.L.len);
}

// Штрихи, лежащие на одной прямой, — одна линия: перо отрывали или обводили.
// gap — разрыв, side — отклонение вбок, в единицах листа.
// Та же линия, сдвинутая целиком: оба конца ушли в одну сторону, след нигде не
// пересёк. Обводка начинается и кончается там же, где сама линия.
function shifted(A, B, S) {
  const [da, db] = [offLine(A, B.a), offLine(A, B.b)];
  const [a0, a1] = [along(A, A.a), along(A, A.b)];
  const [b0, b1] = [along(A, B.a), along(A, B.b)].sort((x, y) => x - y);
  return B.len > 0.2 * S && da * db > 0 && Math.min(Math.abs(da), Math.abs(db)) > 0.01 * S
    && (b0 - a0) * (b1 - a1) > 0 && Math.min(Math.abs(b0 - a0), Math.abs(b1 - a1)) > 0.05 * S
    && Math.min(a1, b1) - Math.max(a0, b0) > 0.5 * B.len;
}

// Чёрный и почти чёрный: пунктир дорисовали другим пером.
function alike(a, b) {
  const rgb = (c) => [1, 3, 5].map((i) => parseInt(String(c).slice(i, i + 2), 16));
  const [p, q] = [rgb(a), rgb(b)];
  return a === b || p.every((v, i) => Math.abs(v - q[i]) < 60);
}

function joinCollinear(segs, gap, side, maxAngle, S = 0) {
  const list = segs.slice().sort((a, b) => b.L.len - a.L.len);
  for (let changed = true; changed;) {
    changed = false;
    for (let i = 0; i < list.length; i++) {
      for (let j = i + 1; j < list.length; j++) {
        const A = list[i];
        const B = list[j];
        if ((A.kind === 'dash' ? !alike(A.color, B.color) : A.color !== B.color) || A.noJoin || B.noJoin) continue;
        const turn = angleBetween(A.L.ang, B.L.ang);
        const tail = B.L.len < 0.3 * A.L.len && turn < 12 * DEG && continues(A, B, gap);
        if (turn > maxAngle && !tail) continue;
        // Продолжение за концом линии может чуть уйти вбок: рука ведёт дугой.
        const off = (p) => Math.abs(offLine(A.L, p)) - side - 0.06 * Math.max(0, Math.abs(along(A.L, p)) - A.L.len / 2);
        // Обвели второй раз: начало и конец там же, а посередине рука ушла.
        const twin = S && Math.abs(offLine(A.L, B.L.a)) + Math.abs(offLine(A.L, B.L.b)) < 0.05 * S && Math.min(Math.abs(offLine(A.L, B.L.a)), Math.abs(offLine(A.L, B.L.b))) < 0.012 * S && [[B.L.a, B.L.b], [B.L.b, B.L.a]].some(([p, q]) => {
          const [d, e] = [dist(A.L.a, p), dist(A.L.b, q)];
          return Math.max(d, e) < 0.05 * S || (Math.min(d, e) < 0.03 * S && Math.max(d, e) < 0.08 * S);
        });
        if ((off(B.L.a) > 0 || off(B.L.b) > 0) && !twin && !continues(A, B, gap)) continue;
        const [a0, a1] = [along(A.L, A.L.a), along(A.L, A.L.b)];
        const [b0, b1] = [along(A.L, B.L.a), along(A.L, B.L.b)].sort((x, y) => x - y);
        if (Math.max(a0, b0) - Math.min(a1, b1) > gap) continue;
        // Два пунктира бок о бок — проекции двух соседних точек, а не один.
        if (A.kind === 'dash' && Math.min(a1, b1) - Math.max(a0, b0) > 0.5 * (b1 - b0) && Math.abs(offLine(A.L, B.L.c)) > 0.3 * side) continue;
        if (S && !twin && shifted(A.L, B.L, S)) continue;
        // Прямая чуть выше оси и вдоль всей неё — низкая цена или MC, а не вторая обводка.
        const [da, db] = [offLine(A.L, B.L.a), offLine(A.L, B.L.b)];
        if (!S && A.kind !== 'dash' && da * db > 0 && Math.min(Math.abs(da), Math.abs(db)) > 0.03 * A.L.len && B.L.len > 0.5 * A.L.len && Math.min(a1, b1) - Math.max(a0, b0) > 0.7 * B.L.len) continue;
        const P = A.P.concat(B.P).sort((p, q) => along(A.L, p) - along(A.L, q));
        const strokes = [...new Set([...A.strokes, ...B.strokes])];
        list[i] = { ...A, P, L: fitLine(P), strokes, size: Math.max(A.size, B.size), parts: [...(A.parts || []), ...(B.parts || [])], cover: [...(A.cover || []), ...(B.cover || [])] };
        list.splice(j, 1);
        changed = true;
        j--;
      }
    }
  }
  return list;
}

// ---------- 1. Оси ----------

// Прямые куски, из которых могут состоять оси. Обе оси часто рисуют одним
// движением, буквой L, поэтому штрих режем по углам.
function axisSegments(strokes, minLen, loose) {
  const [tilt, bow] = loose ? [T.looseTilt, T.looseBow] : [T.axisTilt, T.axisBow];
  const up = [];
  const flat = [];
  for (const s of strokes) {
    if (s.used || s.len < 0.4 * minLen) continue;
    const parts = [];
    const whole = loose ? { P: s.P, L: fitLine(s.P) } : straightPart(s.P, bow);
    if (whole) parts.push(whole);
    else {
      const ks = corners(s.P, 0.045 * s.len);
      if (ks.length > 7) continue;
      for (let k = 0; k + 1 < ks.length; k++) {
        const P = s.P.slice(ks[k], ks[k + 1] + 1);
        if (P.length < 4) continue;
        const L = fitLine(P);
        if (L.len >= 0.2 * s.len && L.spread <= bow * L.len) parts.push({ P, L });
      }
    }
    for (const { P, L } of parts) {
      if (L.len < 0.4 * minLen) continue;
      const seg = { P, L, strokes: [s], color: s.color, size: s.size, cover: [[s, L.len]] };
      if (angleBetween(L.ang, Math.PI / 2) <= tilt) up.push(seg);
      else if (angleBetween(L.ang, 0) <= tilt) flat.push(seg);
    }
  }
  return [up, flat];
}

const orderUp = (L) => (L.a[1] > L.b[1] ? [L.a, L.b] : [L.b, L.a]); // низ, верх
const orderFlat = (L) => (L.a[0] < L.b[0] ? [L.a, L.b] : [L.b, L.a]); // лево, право

function findAxes(strokes, minLen, loose = false) {
  let [up, flat] = axisSegments(strokes, minLen, loose);
  if (!up.length || !flat.length) return null;
  const long = (g) => g.L.len >= minLen;
  // Наконечник, дорисованный тем же росчерком, лежит вдоль оси — он не в счёт.
  const beside = (G, p) => Math.abs(offLine(G.L, p)) < 0.045 * G.L.len && Math.abs(along(G.L, p)) < 0.68 * G.L.len;
  const whole = (V, H) => {
    const sum = new Map();
    for (const [s, len] of [...V.cover, ...H.cover]) sum.set(s, (sum.get(s) || 0) + len);
    return [...sum].every(([s, len]) => len > 0.7 * s.len
      || (len > 0.45 * s.len && s.P.filter((p) => beside(V, p) || beside(H, p)).length > 0.93 * s.P.length));
  };
  // Оси соседних графиков часто стоят одна под другой. Кусок с разрывом, в
  // котором начинается или кончается чужая ось, — это две оси, а не одна.
  const apart = (G, k, others) => {
    const runs = G.strokes.map((s) => (k ? [s.box.y0, s.box.y1] : [s.box.x0, s.box.x1])).sort((a, b) => a[0] - b[0]);
    let end = runs[0][1];
    for (const [a, b] of runs.slice(1)) {
      if (a - end > 0.03 * G.L.len && others.some((F) => F.L.len > 0.35 * G.L.len && !F.strokes.some((s) => G.strokes.includes(s) && F.strokes.length === 1 && s.box.ext < 0.2 * G.L.len)
        && F.L.c[k] > end - 0.06 * G.L.len && F.L.c[k] < a + 0.03 * G.L.len && [F.L.a, F.L.b].some((e) => Math.abs(offLine(G.L, e)) < 0.08 * G.L.len))) return true;
      end = Math.max(end, b);
    }
    return false;
  };
  // Провисшую ось провели в два приёма: половины смотрят чуть в разные стороны,
  // но вторая начинается там, где кончилась первая.
  const relay = (list) => list.flatMap((A, i) => list.slice(i + 1).map((B) => {
    if (A.color !== B.color || A.strokes.some((s) => B.strokes.includes(s)) || angleBetween(A.L.ang, B.L.ang) > 20 * DEG) return null;
    const P = A.P.concat(B.P);
    const L = fitLine(P);
    const near = Math.min(...[A.L.a, A.L.b].flatMap((p) => [dist(p, B.L.a), dist(p, B.L.b)]));
    if (near > 0.06 * L.len || L.len < 0.9 * (A.L.len + B.L.len) || L.spread > T.axisBow * L.len) return null;
    return { ...A, P: P.sort((p, q) => along(L, p) - along(L, q)), L, strokes: [...A.strokes, ...B.strokes], size: Math.max(A.size, B.size), cover: [...A.cover, ...B.cover] };
  }).filter(Boolean));
  const joined = (list) => {
    const one = joinCollinear(list, minLen * 1.2, minLen * 0.12, 8 * DEG);
    return [...new Set([...one, ...relay(one), ...list])].filter(long);
  };
  const [up1, flat1] = [up, flat];
  up = joined(up).filter((g) => !apart(g, 1, flat1));
  flat = joined(flat).filter((g) => !apart(g, 0, up1));
  let best = null;
  for (const V of up) {
    const [vb, vt] = orderUp(V.L);
    for (const H of flat) {
      const ratio = V.L.len / H.L.len;
      if (ratio < 0.22 || ratio > 4.5) continue;
      const [hl, hr] = orderFlat(H.L);
      const k = cross(vb, vt, hl, hr);
      // Ветвь кривой бывает прямой и отвесной, но осью становится штрих целиком.
      if (!k || (!loose && !whole(V, H))) continue;
      const [fv, fh] = k; // доля оси ниже и левее начала координат
      if (fv < -0.16 || fh < -0.16 || fv > 0.7 || fh > 0.7) continue;
      const tilt = Math.max(angleBetween(V.L.ang, Math.PI / 2), angleBetween(H.L.ang, 0));
      const score = Math.sqrt(V.L.len * H.L.len)
        * (1 - 0.9 * Math.max(0, fv)) * (1 - 0.9 * Math.max(0, fh))
        * (1 - 2 * Math.max(0, -fv)) * (1 - 2 * Math.max(0, -fh))
        * (1 - tilt / (2 * T.axisTilt)) * (V.color === H.color ? 1 : 0.8)
        // Ниже есть ещё одна длинная линия от конца оси — ось она, а не эта.
        * (fv > 0.1 && flat.some((F) => F !== H && F.L.len > 0.45 * H.L.len && Math.abs(orderFlat(F.L)[0][1] - vb[1]) < 0.09 * V.L.len
          && Math.abs(orderFlat(F.L)[0][0] - vb[0]) < 0.12 * V.L.len) ? 0.6 : 1);
      if (!best || score > best.score) {
        best = {
          score, V, H, fv, fh, tilt,
          o: [vb[0] + (vt[0] - vb[0]) * fv, vb[1] + (vt[1] - vb[1]) * fv],
          bottom: vb, top: vt, left: hl, right: hr,
          S: Math.sqrt(V.L.len * H.L.len),
        };
      }
    }
  }
  return best;
}

// Самый длинный почти прямой и почти отвесный (или лежачий) кусок штриха:
// номера точек от и до. Крюк стрелки длины не добавляет, а в сторону уводит,
// поэтому сам остаётся снаружи; провисшая середина оси — внутри.
function axisRun(P, dir) {
  // Ищем по редким точкам: на длинном штрихе перебор всех пар долог.
  const step = Math.max(1, Math.floor((P.length - 1) / 40));
  const Q = P.filter((_, i) => i % step === 0);
  // Накопленные суммы дают наклон куска сразу, полный расчёт нужен не всем.
  const [ox, oy] = Q[0];
  const M = [[0, 0, 0, 0, 0]];
  for (const q of Q) {
    const [x, y, m] = [q[0] - ox, q[1] - oy, M[M.length - 1]];
    M.push([m[0] + x, m[1] + y, m[2] + x * x, m[3] + x * y, m[4] + y * y]);
  }
  const tilt = (i, j) => {
    const [a, b, n] = [M[i], M[j + 1], j + 1 - i];
    const [x, y] = [b[0] - a[0], b[1] - a[1]];
    return Math.atan2(2 * (b[3] - a[3] - (x * y) / n), b[2] - a[2] - (x * x) / n - (b[4] - a[4] - (y * y) / n)) / 2;
  };
  let best = null;
  for (let i = 0; i < Q.length; i++) {
    for (let j = Q.length - 1; j - i >= 3; j--) {
      if (best && dist(Q[i], Q[j]) < 0.5 * best.score) continue;
      if (angleBetween(tilt(i, j), dir) > T.looseTilt + 1e-6) continue;
      const L = fitLine(Q.slice(i, j + 1));
      const score = L.len - 3 * L.spread;
      if ((!best || score > best.score) && L.spread <= T.looseBow * L.len && angleBetween(L.ang, dir) <= T.looseTilt) best = { i: i * step, j: j === Q.length - 1 ? P.length - 1 : j * step, score, L };
    }
  }
  return best;
}

// Оси, которые не нашлись целыми штрихами. Живая рука не отрывает перо: стрелка,
// вторая ось, обводка и даже спрос идут одним движением с осью. Поэтому вынимаем
// из каждого штриха прямые куски и ищем оси среди них. Остаток штриха у конца или
// вдоль оси — её наконечник, остальное — отдельная линия с того же листа.
function looseAxes(strokes, minLen) {
  const cut = new Map();
  const pieces = [];
  const piece = (s, i, j) => {
    const P = s.P.slice(i, j + 1);
    return { ...s, P: resample(P, Math.max(8, P.length - 1)), len: pathLength(P), box: boxOf(P), of: s, from: i, to: j };
  };
  for (const s of strokes) {
    if (s.used || s.len < 0.4 * minLen) continue;
    const runs = [axisRun(s.P, Math.PI / 2), axisRun(s.P, 0)].filter((r) => r && r.L.len >= 0.4 * minLen && r.L.len > 0.2 * s.box.ext).sort((p, q) => p.i - q.i);
    if (runs.length > 1 && runs[0].j > runs[1].i) {
      const k = Math.round((runs[0].j + runs[1].i) / 2);
      runs[0].j = k;
      runs[1].i = k;
    }
    const own = runs.filter((r) => r.j - r.i > 2).map((r) => piece(s, r.i, r.j));
    if (own.length) cut.set(s, own);
    pieces.push(...own);
  }
  const ax = findAxes(pieces, minLen, true);
  if (!ax) return null;
  const { S } = ax;
  const taken = new Set([...ax.V.strokes, ...ax.H.strokes]);
  const beside = (p) => [ax.V.L, ax.H.L].some((L) => Math.abs(offLine(L, p)) < 0.05 * S && Math.abs(along(L, p)) < L.len / 2 + 0.05 * S);
  const spots = [ax.top, ax.right, ax.o];
  const rest = [];
  for (const [s, own] of cut) {
    const mine = own.filter((q) => taken.has(q));
    if (!mine.length) continue;
    let at = 0;
    for (const q of [...mine, { from: s.P.length - 1, to: s.P.length - 1 }]) {
      let [i, j] = [at, q.from];
      at = q.to;
      while (i < j && beside(s.P[i])) i++;
      while (j > i && beside(s.P[j])) j--;
      if (j - i < 2) continue;
      const r = piece(s, i, j);
      const hook = r.box.ext < 0.3 * S && spots.some((t) => r.P.every((p) => dist(p, t) < 0.32 * S));
      if (hook) ax.V.strokes.push(r);
      else rest.push(r);
    }
  }
  const owners = new Set([...taken].map((q) => q.of));
  return { ax, owners, rest };
}

// Стрелка сдвига: стержень заметной длины, на конце — небольшой росчерк или два
// по обе стороны от него, а букв рядом нет (иначе это подпись у конца линии).
function shiftHead(strokes, shaft, from, to, S) {
  const len = dist(from, to);
  if (len < 0.065 * S) return null;
  const u = [(to[0] - from[0]) / len, (to[1] - from[1]) / len];
  let small = strokes.filter((s) => s !== shaft && !s.used && s.box.ext < 0.3 * S && s.P.some((p) => dist(p, to) < 0.06 * S));
  // «Галочка» вершиной точно на конце стержня: подпись рядом ей не мешает.
  const tick = small.filter((s) => {
    const side = [s.P[0], s.P[s.P.length - 1]].map((p) => [(p[0] - to[0]) * u[0] + (p[1] - to[1]) * u[1], (p[1] - to[1]) * u[0] - (p[0] - to[0]) * u[1]]);
    return s.box.ext < 0.1 * S && s.P.some((p) => dist(p, to) < 0.012 * S) && Math.max(side[0][0], side[1][0]) < -0.008 * S && side[0][1] * side[1][1] < 0;
  });
  if (tick.length === 1) small = tick;
  else if (len < 0.13 * S) return null; // коротко: может быть буква
  if (!small.length || small.length > 2) return null;
  let [left, right, back, fwd] = [0, 0, Infinity, -Infinity];
  for (const s of small) {
    if (s.color !== shaft.color || s.box.ext > 0.75 * len) return null;
    for (const p of s.P) {
      const [x, y] = [p[0] - to[0], p[1] - to[1]];
      const w = y * u[0] - x * u[1];
      left = Math.min(left, w);
      right = Math.max(right, w);
      back = Math.min(back, x * u[0] + y * u[1]);
      fwd = Math.max(fwd, x * u[0] + y * u[1]);
      // Впереди конца наконечник узкий, а буква (выноска ведёт к ней) — широкая.
      if (x * u[0] + y * u[1] > 0.12 * len && Math.abs(w) > 0.24 * len) return null;
    }
  }
  const wing = Math.min((tick.length === 1 ? 0.03 : 0.1) * len, 0.03 * S);
  return -left > wing && right > wing && back < -(tick.length === 1 ? 0.02 : 0.08) * len && fwd < 0.4 * len ? small : null;
}

// Размашистый наконечник оси: «>» одним росчерком, который начали заметно раньше
// конца оси или закончили заметно дальше него.
function wideHeadAt(strokes, tip, u, S) {
  return strokes.filter((s) => {
    if (s.used || s.box.ext > 0.42 * S || s.box.ext < 0.1 * S) return false;
    const Q = resample(s.P, 40).map((p) => [
      (p[0] - tip[0]) * u[0] + (p[1] - tip[1]) * u[1], (p[1] - tip[1]) * u[0] - (p[0] - tip[0]) * u[1]]);
    let k = 0;
    for (let i = 1; i < Q.length; i++) if (Q[i][0] > Q[k][0]) k = i;
    const [a, b] = [Q[0], Q[Q.length - 1]];
    const deep = Q[k][0] - Math.max(a[0], b[0]);
    return k > 8 && k < 32 && Q[k][0] > -0.03 * S && Q[k][0] < 0.3 * S && Math.abs(Q[k][1]) < 0.1 * S
      && deep > 0.07 * S && a[1] * b[1] < 0 && Math.min(a[0], b[0]) > -0.3 * S
      && Math.max(...Q.map((q) => Math.abs(q[1]))) < 0.22 * S
      // Оба уса прямые: буква на конце оси выгнута.
      && fitLine(s.P.slice(0, Math.floor((s.P.length * k) / 40))).spread < 0.12 * s.len && fitLine(s.P.slice(Math.ceil((s.P.length * k) / 40))).spread < 0.12 * s.len;
  });
}

// Наконечник у точки tip (направление стрелки u): «галочка» одним штрихом или
// два коротких штриха по разные стороны. Возвращает штрихи.
function arrowHeadAt(strokes, tip, u, S) {
  const sides = { 1: null, '-1': null };
  const out = [];
  // Петля — это буква (Q, O, P у конца оси), а не ус.
  const loop = (s) => dist(s.P[0], s.P[s.P.length - 1]) < 0.35 * s.len && s.len > 0.06 * S;
  for (const s of strokes) {
    if (s.used || s.box.ext > 0.26 * S || s.len < 0.015 * S || loop(s)) continue;
    let near = Infinity;
    let fwd = -Infinity;
    let back = Infinity;
    let left = 0;
    let right = 0;
    let apex = null;
    for (const p of s.P) {
      const dx = p[0] - tip[0];
      const dy = p[1] - tip[1];
      const f = dx * u[0] + dy * u[1];
      const w = dy * u[0] - dx * u[1];
      near = Math.min(near, Math.hypot(dx, dy));
      if (f > fwd) {
        fwd = f;
        apex = w;
      }
      back = Math.min(back, f);
      left = Math.min(left, w);
      right = Math.max(right, w);
    }
    if (near > 0.06 * S || fwd > 0.2 * S) continue;
    const deep = fwd - back;
    const wide = Math.max(-left, right);
    // Завитушка на самом конце оси — недорисованный наконечник.
    if (near < 0.015 * S && fwd < 0.06 * S && back > -0.09 * S && wide < 0.07 * S) {
      out.push(s);
      continue;
    }
    if (Math.abs(apex) > 0.06 * S || wide > 0.17 * S || deep > 0.24 * S || deep < 0.008 * S) continue;
    // «Галочка»: вершина впереди, оба уса сзади и по разные стороны. У буквы
    // «y» над осью усы впереди, у Q начало и конец с одной стороны.
    const [p, q] = [s.P[0], s.P[s.P.length - 1]].map((e) => [
      (e[0] - tip[0]) * u[0] + (e[1] - tip[1]) * u[1], (e[1] - tip[1]) * u[0] - (e[0] - tip[0]) * u[1]]);
    // Мелкую «галочку» поставили чуть сбоку от конца оси.
    const [e, f] = [p[1] - apex, q[1] - apex];
    if (near < 0.04 * S && fwd < 0.04 * S && Math.abs(apex) < 0.05 * S && s.box.ext < 0.08 * S && s.len < 1.2 * (Math.hypot(p[0] - fwd, e) + Math.hypot(q[0] - fwd, f))
      && e * f < 0 && Math.min(Math.abs(e), Math.abs(f)) > 0.45 * Math.max(Math.abs(e), Math.abs(f)) && Math.max(p[0], q[0]) < fwd - 0.4 * deep && deep > 0.01 * S) {
      out.push(s);
      continue;
    }
    if (p[1] * q[1] < 0 && Math.max(p[0], q[0]) < fwd - 0.3 * deep) {
      if (Math.min(Math.abs(p[1]), Math.abs(q[1])) > 0.15 * wide) out.push(s);
      continue;
    }
    if (fwd > 0.11 * S) continue;
    const L = fitLine(s.P);
    const a = angleBetween(L.ang, Math.atan2(u[1], u[0]));
    if (L.spread > 0.3 * L.len || a < 10 * DEG || a > 75 * DEG) continue;
    sides[right > -left ? 1 : -1] = s;
    if (near < 0.02 * S && a > 15 * DEG && a < 60 * DEG && Math.abs(apex) < 0.02 * S) out.push(s);
  }
  if (sides[1] && sides[-1]) out.push(sides[1], sides[-1]);
  // Второй ус почти вдоль оси и мелкие хвостики — тоже от этого наконечника.
  if (out.length) {
    const hull = boxOf(out.flatMap((s) => s.P).concat([tip]));
    const pad = 0.015 * S;
    for (const s of strokes) {
      if (s.used || s.color !== out[0].color || s.box.ext > 0.2 * S || loop(s)) continue;
      const back = Math.min(...s.P.map((p) => (p[0] - tip[0]) * u[0] + (p[1] - tip[1]) * u[1]));
      const inHull = s.box.ext < 0.08 * S && s.box.x0 > hull.x0 - pad && s.box.x1 < hull.x1 + pad && s.box.y0 > hull.y0 - pad && s.box.y1 < hull.y1 + pad;
      const ends = Math.min(dist(s.P[0], tip), dist(s.P[s.P.length - 1], tip)) < 0.03 * S;
      if (inHull || (ends && back < -0.04 * S && s.P.every((p) => (p[0] - tip[0]) * u[0] + (p[1] - tip[1]) * u[1] < 0.03 * S))) out.push(s);
    }
  }
  return [...new Set(out)];
}

// ---------- 2. Что нарисовано внутри осей ----------

// Штриховка одним росчерком: перо всё время ходит туда-сюда короткими махами и
// понемногу идёт вперёд. Обведённая линия возвращается по всей своей длине.
function waves(P, S) {
  const Q = corners(P, 0.009 * S).map((i) => (Array.isArray(i) ? i : P[i]));
  const turns = [];
  for (let i = 1; i + 1 < Q.length; i++) {
    const [u, v] = [[Q[i][0] - Q[i - 1][0], Q[i][1] - Q[i - 1][1]], [Q[i + 1][0] - Q[i][0], Q[i + 1][1] - Q[i][1]]];
    if (u[0] * v[0] + u[1] * v[1] < 0.6 * Math.hypot(...u) * Math.hypot(...v)) turns.push(Q[i]);
  }
  const swing = Q.slice(1).map((q, i) => dist(q, Q[i])).sort((a, b) => a - b);
  if (turns.length < 8 || swing[swing.length >> 1] > 0.4 * boxOf(P).ext) return false;
  // Линию набросали туда-сюда: махи идут вдоль неё, а не поперёк.
  const high = Q.slice(1, -1).map((q, i) => {
    const [a, b] = [Q[i], Q[i + 2]];
    return dist(a, b) < 1e-6 ? dist(a, q) : Math.abs((q[0] - a[0]) * (b[1] - a[1]) - (q[1] - a[1]) * (b[0] - a[0])) / dist(a, b);
  });
  if (median(high) < 0.3 * median(swing)) return false;
  // Клякса на конце линии даёт столько же углов, но все в одном месте.
  const L = fitLine(P);
  const t = turns.map((q) => along(L, q)).sort((a, b) => a - b);
  return t[Math.floor(0.9 * t.length)] - t[Math.floor(0.1 * t.length)] > 0.4 * L.len;
}

// Широкий росчерк туда-сюда: длинные махи почти в одну сторону, каждый следующий
// идёт обратно и чуть сдвинут. Возвращает сами махи или null.
function swings(P, S) {
  const Q = corners(P, 0.012 * S).map((i) => (Array.isArray(i) ? i : P[i]));
  const go = Q.slice(1).map((q, i) => ({ a: Q[i], b: q, len: dist(q, Q[i]) })).filter((g) => g.len > 0.03 * S);
  const long = go.filter((g) => g.len > 0.35 * Math.max(...go.map((h) => h.len)));
  if (long.length < 5) return null;
  const back = long.slice(1).filter((g, i) => {
    const h = long[i];
    return ((g.b[0] - g.a[0]) * (h.b[0] - h.a[0]) + (g.b[1] - g.a[1]) * (h.b[1] - h.a[1])) / (g.len * h.len) < -0.7;
  }).length;
  if (back < 0.8 * (long.length - 1) || long.reduce((m, g) => m + g.len, 0) < 0.7 * pathLength(P)) return null;
  const k = long.reduce((m, g) => (g.len > m.len ? g : m));
  const off = long.map((g) => offLine(fitLine([k.a, k.b]), mid(g.a, g.b)));
  const steps = off.slice(1).map((v, i) => v - off[i]);
  const one = Math.max(steps.filter((v) => v > 0).length, steps.filter((v) => v < 0).length);
  return one >= 0.75 * steps.length && Math.abs(off[off.length - 1] - off[0]) > 0.04 * S ? long.map((g) => [g.a, g.b]) : null;
}

// Росчерк туда-сюда с перемычками по краю области: махи одного наклона, каждый
// следующий идёт обратно и сдвинут в ту же сторону. Годится и для маленькой
// области. Возвращает махи или null.
function combs(P, S) {
  const Q = corners(P, 0.008 * S).map((i) => (Array.isArray(i) ? i : P[i]));
  const go = Q.slice(1).map((q, i) => ({ a: Q[i], b: q, len: dist(q, Q[i]) })).filter((g) => g.len > 0.008 * S);
  if (go.length < 5) return null;
  // Наклон махов — тот, на который приходится больше всего длины.
  const ang = (g) => Math.atan2(g.b[1] - g.a[1], g.b[0] - g.a[0]);
  const alongSide = (g) => go.filter((h) => angleBetween(ang(h), ang(g)) < 16 * DEG);
  const sum = (list) => list.reduce((m, g) => m + g.len, 0);
  const arms = go.map(alongSide).sort((p, q) => sum(q) - sum(p))[0];
  const k = arms.reduce((m, g) => (g.len > m.len ? g : m));
  const u = [Math.cos(ang(k)), Math.sin(ang(k))];
  const list = arms.filter((g) => g.len > 0.015 * S);
  if (list.length < 4 || sum(list) < 0.5 * pathLength(P)) return null;
  const sign = list.map((g) => Math.sign((g.b[0] - g.a[0]) * u[0] + (g.b[1] - g.a[1]) * u[1]));
  const flips = sign.slice(1).filter((v, i) => v !== sign[i]).length;
  const off = list.map((g) => (mid(g.a, g.b)[1] - k.a[1]) * u[0] - (mid(g.a, g.b)[0] - k.a[0]) * u[1]);
  const steps = off.slice(1).map((v, i) => v - off[i]);
  const way = Math.sign(off[off.length - 1] - off[0]);
  const fair = steps.filter((v) => v * way > 0.006 * S).length;
  return flips >= 0.8 * steps.length && fair >= 0.8 * steps.length ? list.map((g) => [g.a, g.b]) : null;
}

// Штрих до разворота: перо дошло до края области и вернулось назад.
function oneWay(P) {
  const far = P.reduce((m, p, i) => (dist(p, P[0]) > dist(P[m], P[0]) ? i : m), 0);
  return far > 2 && pathLength(P.slice(far)) < 0.8 * pathLength(P.slice(0, far + 1)) ? P.slice(0, far + 1) : P;
}

// Штриховка области: короткие штрихи стоят бок о бок, через похожие
// промежутки. Помечаем до поиска пунктиров и линий, чтобы те её не разобрали.
// Штрихи пунктира, наоборот, идут друг за другом: у них есть продолжение.
function findHatch(strokes, ax) {
  const { S } = ax;
  const cand = [];
  const odd = (s) => [ax.V, ax.H].every((A) => A.strokes?.length && A.color !== s.color);
  // Рядом в строке стоят знаки того же роста и цвета: это слово.
  const worded = (s) => strokes.some((t) => t !== s && t.color === s.color && t.box.ext > 0.4 * s.box.ext && t.box.ext < 2 * s.box.ext
    && Math.abs(t.box.cy - s.box.cy) < 0.5 * s.box.ext && Math.abs(t.box.cx - s.box.cx) < s.box.ext && !combs(t.P, S));
  for (const s of strokes) {
    if (!s.used && s.box.ext > 0.05 * S && ax.inside(s.box.cx, s.box.cy, 0) && ((s.box.ext > 0.12 * S && waves(s.P, S)) || (s.box.ext > 0.14 * S && swings(s.P, S)) || (combs(s.P, S) && (s.box.ext > 0.14 * S || [ax.V, ax.H].every((A) => A.color !== s.color)) && !worded(s)))) {
      s.hatch = true;
      continue;
    }
    if (s.used || s.even || s.len > (odd(s) ? 1.2 : 0.85) * S || s.box.ext < 0.025 * S || !ax.inside(s.box.cx, s.box.cy, 0)) continue;
    // Перо часто цепляет крючок в начале или в конце штриха, а то и возвращается.
    const P = unhook(oneWay(s.P)) || oneWay(s.P);
    const L = fitLine(P);
    if (L.spread > 0.12 * L.len || pathLength(P) > 1.2 * L.len) continue;
    cand.push({ s, L });
  }
  const meets = (L, A) => angleBetween(A.ang, L.ang) > 20 * DEG && [L.a, L.b].some((e) => Math.abs(offLine(A, e)) < 0.03 * S && Math.abs(along(A, e)) < A.len / 2);
  // Из скольких штрихов друг за другом сложена прямая: у пунктира их много.
  const pieces = (g) => 1 + cand.filter((h) => h !== g && h.s.color === g.s.color && angleBetween(h.L.ang, g.L.ang) < 14 * DEG
    && Math.abs(offLine(g.L, h.L.c)) < 0.015 * S && Math.abs(Math.abs(along(g.L, h.L.c)) - (g.L.len + h.L.len) / 2 - 0.05 * S) < 0.07 * S).length;
  const follows = (g) => pieces(g) > (g.L.len < 0.08 * S ? 1 : 2);
  // Линия графика идёт от оси до оси; остальное может быть штриховкой.
  // Паутина: звено под прямым углом продолжается с обоих концов — это путь.
  const chained = (g) => g.L.len > 0.05 * S && Math.min(angleBetween(g.L.ang, 0), angleBetween(g.L.ang, Math.PI / 2)) < 9 * DEG && [g.L.a, g.L.b].every((e) => cand.some((h) => h !== g && h.s.color === g.s.color && h.L.len > 0.3 * g.L.len
    && angleBetween(h.L.ang, g.L.ang) > 70 * DEG && Math.min(dist(h.L.a, e), dist(h.L.b, e)) < 0.035 * S));
  const free = cand.filter((g) => !chained(g) && g.s.len < (odd(g.s) ? 1.2 : 0.6) * S && (odd(g.s) || !(meets(g.L, ax.V.L) && meets(g.L, ax.H.L) && g.L.len > 0.2 * S)));
  // Длинный штрих или штрих от оси до оси — штриховка, только если он не похож
  // на линии графика: другого цвета или толщины.
  const apart = (g) => [ax.V, ax.H].every((A) => A.strokes?.length && (A.color !== g.s.color || g.s.size < 0.75 * A.size || g.s.size > 1.4 * A.size));
  // Буква «E» или «F»: короткий стержень держит концы перекладин.
  const bars = (g, from = cand) => (g.L.len > 0.2 * S ? [] : from.filter((h) => h !== g && !h.s.hatch && h.s.color === g.s.color && h.L.len < 0.12 * S
    && angleBetween(h.L.ang, g.L.ang) > 45 * DEG && g.s.P.some((z) => Math.min(dist(z, h.L.a), dist(z, h.L.b)) < 0.015 * S)));
  for (const few of [false, true]) for (const g of free) {
    const pal = free.filter((h) => h.s.color === g.s.color && h.s.size < 1.6 * g.s.size && g.s.size < 1.6 * h.s.size && angleBetween(h.L.ang, g.L.ang) < 13 * DEG)
      .map((h) => ({ h, d: offLine(g.L, h.L.c), t: along(g.L, h.L.c), half: h.L.len / 2 })).sort((p, q) => p.d - q.d);
    // Соседи по ряду стоят бок о бок и схожи по длине: засечка на оси линии не пара.
    const beside = (p, q) => {
      const lap = Math.min(p.t + p.half, q.t + q.half) - Math.max(p.t - p.half, q.t - q.half);
      return Math.abs(q.d - p.d) < 0.15 * S && lap > 0.3 * Math.min(2 * p.half, 2 * q.half) && Math.min(p.half, q.half) > 0.25 * Math.max(p.half, q.half);
    };
    // Штрихи другой области с тем же наклоном ряд не рвут: их пропускаем.
    const at = pal.findIndex((p) => p.h === g);
    const run = [pal[at]];
    for (const p of pal.slice(0, at).reverse()) if (beside(run[0], p)) run.unshift(p);
    for (const p of pal.slice(at + 1)) if (beside(run[run.length - 1], p)) run.push(p);
    // Одну линию обвели несколько раз — это ещё не штриховка.
    // Трёх штрихов хватает, если они явно не из линий графика и коротки.
    const least = few && apart(g) && run.every((p) => p.half < 0.2 * S) ? 3 : 4;
    if (run.length < least || run[run.length - 1].d - run[0].d < (apart(g) ? 0.03 : 0.05) * S) continue;
    const gaps = run.slice(1).map((p, k) => p.d - run[k].d).sort((p, q) => p - q);
    if (run.length < 6 && gaps[gaps.length - 1] > 2.6 * gaps[gaps.length >> 1]) continue;
    const long = run.map((p) => p.half).sort((p, q) => p - q)[run.length >> 1] > 0.035 * S;
    if (run.filter((p) => pieces(p.h) > (long ? 2 : 1)).length > 0.4 * run.length) continue;
    // Линию набросали короткими штрихами внахлёст: ряд идёт вдоль самих штрихов.
    const row = [run[run.length - 1].t - run[0].t, run[run.length - 1].d - run[0].d];
    if (Math.abs(row[1]) < 0.35 * Math.abs(row[0])) continue;
    if (run.length < 5 && run.every((p) => p.half < 0.06 * S) && cand.some((h) => bars(h, run.map((p) => p.h)).length > 1)) continue;
    for (const p of run) if (bars(p.h).length < 2) p.h.s.hatch = true;
  }
  // Вторая сторона штриховки в клетку: рядом стоят два штриха и больше, и
  // каждый пересекает уже найденные.
  const crosses = (g) => free.filter((h) => h.s.hatch && h.s.color === g.s.color && angleBetween(h.L.ang, g.L.ang) > 30 * DEG
    && cross(g.L.a, g.L.b, h.L.a, h.L.b)?.every((k) => k > 0 && k < 1)).length > 1;
  const grid = free.filter((g) => !g.s.hatch && !follows(g) && crosses(g));
  for (const g of grid) if (grid.some((h) => h !== g && angleBetween(h.L.ang, g.L.ang) < 16 * DEG && Math.abs(offLine(g.L, h.L.c)) < 0.2 * S)) g.s.hatch = true;
  // Первый штрих ряда стоит вплотную к оси и длиной с линию графика. Но между
  // рядом и осью линии взяться неоткуда: промежуток там не шире, чем в ряду.
  for (const g of cand) {
    if (g.s.hatch || free.includes(g) || (meets(g.L, ax.V.L) && meets(g.L, ax.H.L))) continue;
    const row = cand.filter((h) => h.s.hatch && h.s.color === g.s.color && g.s.size < 1.6 * h.s.size && h.s.size < 1.6 * g.s.size && angleBetween(h.L.ang, g.L.ang) < 10 * DEG)
      .map((h) => ({ h, d: Math.abs(offLine(g.L, h.L.c)) })).sort((p, q) => p.d - q.d);
    if (row.length < 3 || g.L.len > 1.3 * row[0].h.L.len) continue;
    const gap = 1.5 * Math.max(row[1].d - row[0].d, row[2].d - row[1].d);
    if (row[0].d < gap && [ax.V.L, ax.H.L].some((A) => angleBetween(A.ang, g.L.ang) < 12 * DEG && Math.abs(offLine(A, g.L.c)) < gap && Math.abs(offLine(A, g.L.c)) < Math.abs(offLine(A, row[0].h.L.c)))) g.s.hatch = true;
  }
  // Крайние штрихи в углу области короче и кривее, но стоят в том же ряду.
  for (let more = true; more;) {
    more = false;
    for (const g of cand) {
      if (g.s.hatch || follows(g) || bars(g).length > 1 || (!free.includes(g) && !apart(g))) continue;
      if (!cand.some((h) => h.s.hatch && h.s.color === g.s.color && g.s.size < 1.6 * h.s.size && g.L.len < 1.3 * h.L.len && angleBetween(h.L.ang, g.L.ang) < 18 * DEG
        && Math.abs(offLine(h.L, g.L.c)) < 0.12 * S && Math.abs(along(h.L, g.L.c)) < 0.5 * h.L.len + 0.02 * S)) continue;
      g.s.hatch = true;
      more = true;
    }
  }
}

// Две-три проекции стоят почти вплотную (точки у излома): по одной цепочка
// перескакивает с одной на другую, поэтому делим чёрточки на столбцы (или
// строки) сразу все. Дальше друг от друга пунктиры разберёт findDashes.
function closeRows(cand, ax) {
  const { S } = ax;
  const out = [];
  for (const [k, ang] of [[0, Math.PI / 2], [1, 0]]) {
    const bits = cand.filter((d) => (d.dot && d.len < 0.009 * S) || angleBetween(d.L.ang, ang) < (d.len < 0.04 * S ? 40 : 20) * DEG).sort((p, q) => p.c[k] - q.c[k]);
    const rows = [];
    for (const d of bits) {
      const last = rows[rows.length - 1];
      if (last && d.c[k] - last[last.length - 1].c[k] < 0.014 * S && d.s.color === last[0].s.color) last.push(d);
      else rows.push([d]);
    }
    const fine = (row) => {
      row.sort((p, q) => p.c[1 - k] - q.c[1 - k]);
      const ends = row.map((d) => (k ? [d.s.box.x0, d.s.box.x1] : [d.s.box.y0, d.s.box.y1]));
      const span = ends[ends.length - 1][1] - ends[0][0];
      const ink = row.reduce((v, d) => v + Math.max(d.len, 0.004 * S), 0);
      const gaps = ends.slice(1).map((e, i) => e[0] - ends[i][1]);
      return row.length > 3 && span > 0.15 * S && ink > 0.2 * span && ink < 0.93 * span && Math.min(...gaps) > -0.02 * S && Math.max(...gaps) < 0.13 * S
        && Math.max(...row.map((d) => d.c[k])) - Math.min(...row.map((d) => d.c[k])) < 0.035 * S
        // Одним концом столбец стоит на своей оси.
        && (k ? ends[0][0] - ax.o[0] : ax.o[1] - ends[ends.length - 1][1]) < 0.08 * S;
    };
    const good = rows.filter(fine);
    const mean = (row) => row.reduce((v, d) => v + d.c[k], 0) / row.length;
    out.push(...good.filter((r) => good.some((q) => q !== r && Math.abs(mean(q) - mean(r)) < 0.06 * S)));
  }
  return out;
}

// Пунктир — цепочка коротких штрихов или точек вдоль одной прямой.
function findDashes(strokes, ax, points = []) {
  const { S } = ax;
  const cand = [];
  for (const s of strokes) {
    if (s.used || s.hatch || s.len > 0.24 * S || !ax.inside(s.box.cx, s.box.cy, 0.015 * S)) continue;
    const L = fitLine(s.P);
    const dot = s.box.ext < 0.018 * S;
    if (!dot && (L.spread > Math.max((L.len > 0.07 * S ? 0.32 : 0.22) * L.len, 0.012 * S) || s.len > 1.4 * L.len)) continue;
    // Крупный штрих — пунктир, только если проведён ровно по оси: иначе это линия.
    if (s.len > 0.2 * S && (L.spread > 0.06 * L.len || Math.min(angleBetween(L.ang, 0), angleBetween(L.ang, Math.PI / 2)) > 6 * DEG)) continue;
    cand.push({ s, L, dot, c: [s.box.cx, s.box.cy], len: s.box.ext });
  }
  // Штрих внутри записи: буквы или цифры по обе стороны от него либо и сверху,
  // и снизу (черта дроби). Такой штрих пунктиром не бывает. Прямые соседи не
  // в счёт: это штриховка и другие пунктиры.
  const small = strokes.filter((s) => s.box.ext > 0.02 * S && s.box.ext < 0.16 * S && fitLine(s.P).spread > 0.14 * s.box.ext);
  const inText = (d, chain) => {
    const b = d.s.box;
    let [left, right, over, under] = [0, 0, 0, 0];
    for (const s of small) {
      // Кружок на самом пунктире — точка графика, а не цифра.
      if (chain.some((e) => e.s === s) || (s.used && Math.abs(s.box.cy - b.cy) < 0.035 * S)) continue;
      const q = s.box;
      if (q.y0 < b.cy + 0.005 * S && q.y1 > b.cy - 0.005 * S) {
        if (q.cx < b.cx && q.x1 > b.x0 - 0.05 * S) left = 1;
        if (q.cx > b.cx && q.x0 < b.x1 + 0.05 * S) right = 1;
      }
      if (q.x0 < b.x1 && q.x1 > b.x0) {
        if (q.cy < b.y0 && q.y1 > b.y0 - 0.05 * S) over = 1;
        if (q.cy > b.y1 && q.y0 < b.y1 + 0.05 * S) under = 1;
      }
    }
    return (left && right) || (over && under);
  };
  const out = [];
  const taken = new Set();
  const asDash = (row, more) => {
    const P = row.flatMap((d) => d.s.P);
    for (const d of row) taken.add(d);
    return { kind: 'dash', P, L: fitLine(P), strokes: row.map((d) => d.s), color: row[0].s.color, size: median(row.map((d) => d.s.size)), ...more };
  };
  // Проекции рисуют парой: от точки к обеим осям. Одна найдена — у её конца
  // на пути ко второй оси хватает и двух коротких штрихов.
  const pairs = (from, all) => {
    const got = [];
    const legs = from.map((g) => {
      const down = angleBetween(g.L.ang, Math.PI / 2) < 30 * DEG;
      if (!down && angleBetween(g.L.ang, 0) > 30 * DEG) return null;
      const [own, other, ang] = down ? [ax.H, ax.V, 0] : [ax.V, ax.H, Math.PI / 2];
      const e = Math.abs(offLine(own.L, g.L.a)) > Math.abs(offLine(own.L, g.L.b)) ? g.L.a : g.L.b;
      const f = footOn(other.L, e);
      return { g, ang, e, f, span: dist(e, f) };
    }).filter(Boolean);
    const off = (leg, p) => Math.abs(offLine({ c: leg.e, u: [(leg.f[0] - leg.e[0]) / leg.span, (leg.f[1] - leg.e[1]) / leg.span] }, p));
    // Тесные пары: чёрточки сначала делим на ряды, ряды раздаём точкам по
    // порядку. Ближайший ряд может быть чужим: отвесный пунктир часто
    // начинают чуть ниже точки.
    const given = new Map();
    for (const ang of [0, Math.PI / 2]) {
      const k = ang ? 0 : 1;
      const mine = legs.filter((l) => l.g.close && l.ang === ang).sort((p, q) => p.e[k] - q.e[k]);
      if (mine.length < 2) continue;
      const [lo, hi] = [mine[0].e[k] - 0.05 * S, mine[mine.length - 1].e[k] + 0.03 * S];
      const bits = cand.filter((d) => !taken.has(d) && d.s.color === mine[0].g.color && (d.dot || angleBetween(d.L.ang, ang) < 32 * DEG)
        && d.c[k] > lo && d.c[k] < hi && mine.some((l) => between(d.c, l.e, l.f))).sort((p, q) => p.c[k] - q.c[k]);
      const rows = [];
      for (const d of bits) {
        const last = rows[rows.length - 1];
        if (last && d.c[k] - last[last.length - 1].c[k] < 0.012 * S) last.push(d);
        else rows.push([d]);
      }
      const full = rows.filter((r) => r.length > 1);
      if (full.length === mine.length) mine.forEach((l, i) => given.set(l, full[i]));
    }
    for (const leg of legs) {
      const { g, ang, e, f, span } = leg;
      if (span < 0.08 * S) continue;
      // Проекции стоят тесно — чужая пара рядом своей не мешает.
      const busy = (h) => (g.close ? Math.abs(offLine(h.L, e)) < 0.018 * S
        : Math.min(dist(h.L.a, e), dist(h.L.b, e), Math.abs(offLine(h.L, e)) + 0.03 * S) < 0.07 * S);
      if (!given.has(leg) && all.concat(got).some((h) => h !== g && angleBetween(h.L.ang, ang) < 30 * DEG && busy(h))) continue;
      const row = given.get(leg) || cand.filter((d) => !taken.has(d) && d.s.color === g.color && (d.dot || angleBetween(d.L.ang, ang) < (g.close && d.len < 0.03 * S ? 50 : 32) * DEG)
        && off(leg, d.c) < 0.035 * S && between(d.c, e, f)
        && (!g.close || legs.every((o) => o === leg || o.ang !== ang || off(o, d.c) >= off(leg, d.c))));
      // Там уже проведена сплошная линия — пунктира рядом с ней нет.
      if (strokes.some((s) => s.box.ext > 0.6 * span && s.P.filter((p) => between(p, e, f) && Math.abs(offLine(fitLine([e, f]), p)) < 0.025 * S).length > 0.7 * s.P.length)) continue;
      const ink = row.reduce((v, d) => v + d.len, 0);
      // Редкие чёрточки: три и больше, от самой оси до самой точки.
      const t = row.map((d) => dist(d.c, f)).sort((p, q) => p - q);
      const sparse = row.length > (g.close ? 1 : 2) && t[0] < 0.06 * S && span - t[t.length - 1] < 0.1 * S && t.slice(1).every((v, i) => v - t[i] < 0.2 * S);
      if (row.length < 2 || (row.length < 3 && row.every((d) => d.dot)) || ink < (sparse ? 0.12 : 0.25) * span || ink > 0.93 * span || row.some((d) => inText(d, row))) continue;
      got.push(asDash(row, { pairOnly: true, close: g.close, mate: g.close ? g : null }));
    }
    return got;
  };
  const near = closeRows(cand, ax).map((row) => asDash(row, { close: true }));
  near.push(...pairs(near, near));
  const seeds = cand.filter((d) => !d.dot).sort((a, b) => b.len - a.len).concat(dotSeeds(cand, S));
  for (const seed of seeds) {
    if ((seed.s && taken.has(seed)) || (seed.pair && seed.pair.some((d) => taken.has(d)))) continue;
    let axis = seed.L;
    let chain = [];
    for (let pass = 0; pass < 3; pass++) {
      const row = cand.filter((d) => {
        if (taken.has(d) || d.s.color !== seed.color && d.s.color !== seed.s?.color) return false;
        const off = Math.abs(offLine(axis, d.c));
        const far = Math.abs(along(axis, d.c));
        if (off > 0.024 * S + far * (pass ? 0.02 : 0.12)) return false;
        return d.dot || angleBetween(d.L.ang, axis.ang) < (d.len < 0.04 * S ? 40 : 24) * DEG;
      }).sort((p, q) => along(axis, p.c) - along(axis, q.c));
      // Рядом идёт второй пунктир: из двух штрихов бок о бок берём тот, что
      // ближе к нашей прямой, иначе два ряда смешаются в один.
      const own = (d) => (seed.s ? d === seed : seed.pair.includes(d));
      for (let i = 0; i + 1 < row.length; i++) {
        const [p, q] = [row[i], row[i + 1]];
        if (p.dot && q.dot) continue;
        if (Math.abs(along(axis, q.c) - along(axis, p.c)) > 0.35 * (p.len + q.len) || Math.abs(offLine(axis, p.c) - offLine(axis, q.c)) < 0.012 * S) continue;
        const worse = own(p) ? q : own(q) || Math.abs(offLine(axis, p.c)) > Math.abs(offLine(axis, q.c)) ? p : q;
        row.splice(row.indexOf(worse), 1);
        i = Math.max(-1, i - 2);
      }
      const at = seed.s ? row.indexOf(seed) : row.indexOf(seed.pair[0]);
      if (at < 0) break;
      const lens = row.map((d) => d.len).sort((p, q) => p - q);
      const gap = Math.max(0.11 * S, Math.min(0.2 * S, 2.4 * lens[lens.length >> 1]));
      const space = (p, q) => Math.abs(along(axis, q.c) - along(axis, p.c)) - (p.len + q.len) / 2;
      let i = at;
      let j = at;
      // Длинные штрихи и ставят реже: разрыв сравниваем с соседями.
      const near = (p, q) => space(p, q) <= Math.max(gap, Math.min(0.2 * S, 1.2 * (p.len + q.len)));
      while (i > 0 && near(row[i - 1], row[i])) i--;
      while (j + 1 < row.length && near(row[j], row[j + 1])) j++;
      chain = row.slice(i, j + 1);
      // Длинный штрих с краю — не пунктир, а выноска или чужая прямая.
      const usual = median(chain.map((d) => d.len));
      // Буквы рядом с концом пунктира стоят сбоку от него или внахлёст.
      const letter = (d, next, rest) => !d.dot && (space(d, next) < -0.25 * Math.min(d.len, next.len)
        || Math.abs(offLine(fitLine(rest.flatMap((e) => [e.s.P[0], e.c, e.s.P[e.s.P.length - 1]])), d.c)) > (d.len < 0.6 * next.len ? 0.015 : 0.03) * S + 0.1 * space(d, next));
      while (chain.length > 3 && letter(chain[0], chain[1], chain.slice(1))) chain.shift();
      while (chain.length > 3 && letter(chain[chain.length - 1], chain[chain.length - 2], chain.slice(0, -1))) chain.pop();
      // Крайняя точка чужого пунктира, который идёт поперёк.
      const stray = (d, rest) => d.dot && usual > 0.022 * S
        && Math.abs(offLine(fitLine(rest.flatMap((e) => [e.s.P[0], e.c, e.s.P[e.s.P.length - 1]])), d.c)) > 0.012 * S;
      while (chain.length > 3 && stray(chain[0], chain.slice(1))) chain.shift();
      while (chain.length > 3 && stray(chain[chain.length - 1], chain.slice(0, -1))) chain.pop();
      const alien = (d, next) => d.len > 2.8 * usual && d.len > 1.8 * next.len;
      while (chain.length > 3 && alien(chain[0], chain[1])) chain.shift();
      while (chain.length > 3 && alien(chain[chain.length - 1], chain[chain.length - 2])) chain.pop();
      // Над самой чёрточкой или под ней стоит такая же: это «=» или буква «E»,
      // а не следующий штрих пунктира.
      const doubled = (d) => !d.dot && cand.some((h) => h !== d && !chain.includes(h) && !h.dot && angleBetween(h.L.ang, d.L.ang) < 25 * DEG
        && h.len > 0.5 * d.len && h.len < 2 * d.len && Math.abs(offLine(axis, h.c) - offLine(axis, d.c)) < 0.06 * S && Math.abs(along(axis, h.c) - along(axis, d.c)) < 0.4 * d.len
        && cand.filter((e) => e !== h && !chain.includes(e) && Math.abs(offLine(h.L, e.c)) < 0.015 * S && dist(h.c, e.c) < 0.15 * S).length < 3);
      // Ряд дошёл до самой оси: это проекция, а буква рядом ни при чём.
      const grounded = (d) => [ax.V.L, ax.H.L].some((A) => angleBetween(A.ang, axis.ang) > 45 * DEG && Math.abs(offLine(A, d.c)) < 0.07 * S);
      if (chain.filter(doubled).length < 0.4 * chain.length) {
        for (const k of [1, 2, 3]) if (chain.length > k + 2 && doubled(chain[k - 1]) && !grounded(chain[0])) chain = chain.slice(k);
        for (const k of [1, 2, 3]) if (chain.length > k + 2 && doubled(chain[chain.length - k]) && !grounded(chain[chain.length - 1])) chain = chain.slice(0, -k);
      }
      // Чёрточка-другая за отмеченной точкой — начало подписи, а не пунктир.
      for (const q of points) {
        if (!q.full || Math.abs(offLine(axis, q.c)) > 0.03 * S) continue;
        const t = along(axis, q.c);
        const [less, more] = [-1, 1].map((w) => chain.filter((d) => w * (along(axis, d.c) - t) > 0));
        const [few, many] = less.length < more.length ? [less, more] : [more, less];
        // Чёрточка касается другого штриха буквы.
        const glued = (d) => small.concat(cand.map((h) => h.s)).some((h) => h !== d.s && !h.used && h.color === d.s.color && h.box.ext < 0.12 * S && (fitLine(h.P).spread > 0.14 * h.box.ext || Math.abs(45 * DEG - angleBetween(fitLine(h.P).ang, axis.ang)) < 30 * DEG) && !chain.some((e) => e.s === h) && d.s.P.some((z) => h.P.some((y) => dist(z, y) < 0.015 * S)));
        if (few.length && few.length < 3 && many.length > 3 && few.every((d) => dist(d.c, q.c) < 0.12 * S)
          && few.some(glued)) {
          chain = many;
          for (const d of few) if (glued(d)) taken.add(d);
        }
      }
      if (!chain.includes(seed.s ? seed : seed.pair[0])) chain = [];
      if (chain.length < 2) break;
      axis = fitLine(chain.flatMap((d) => [d.s.P[0], d.c, d.s.P[d.s.P.length - 1]]));
      axis = { ...axis, c: axis.c };
    }
    // Горизонтальный пунктир кончается там, где справа начинается запись.
    if (chain.length > 1 && angleBetween(axis.ang, 0) < 45 * DEG) {
      const row = chain.slice().sort((p, q) => p.c[0] - q.c[0]);
      const stop = row.findIndex((d, i) => (i > 1 || d.c[0] > ax.o[0] + 0.3 * S) && inText(d, chain));
      if (stop >= 0) {
        chain = row.slice(0, stop);
        if (chain.length > 1) axis = fitLine(chain.flatMap((d) => [d.s.P[0], d.c, d.s.P[d.s.P.length - 1]]));
      }
    }
    const ink = chain.reduce((v, d) => v + Math.max(d.len, 0.004 * S), 0);
    const rooted = [axis.a, axis.b].some((e) => Math.min(Math.abs(offLine(ax.V.L, e)), Math.abs(offLine(ax.H.L, e))) < 0.05 * S);
    if (chain.length < 2 || axis.len < (rooted && chain.length > 2 ? 0.075 : 0.1) * S || ink > 0.93 * axis.len) continue;
    const onlyDots = chain.every((d) => d.dot);
    if (onlyDots && chain.length < 5) continue;
    if (!onlyDots && chain.length < 3 && chain.some((d) => d.len < (rooted && axis.len > 0.15 * S ? 0.02 : 0.03) * S)) continue;
    if (axis.spread > 0.045 * S) continue;
    // Наискосок пунктир рисуют редко, а цепочка из букв и стрелок там бывает.
    const straight = Math.min(angleBetween(axis.ang, 0), angleBetween(axis.ang, Math.PI / 2)) < T.flatDash + ax.tilt;
    if (!straight && chain.length < 5) continue;
    // Две-три косые чёрточки вдали от осей — стрелка или буква, а не проекция.
    if (!rooted && chain.length < 4 && Math.min(angleBetween(axis.ang, 0), angleBetween(axis.ang, Math.PI / 2)) > 9 * DEG + ax.tilt) continue;
    for (const d of chain) taken.add(d);
    const P = chain.flatMap((d) => d.s.P).sort((p, q) => along(axis, p) - along(axis, q));
    out.push({
      kind: 'dash', P, L: fitLine(P), strokes: chain.map((d) => d.s), color: chain[0].s.color,
      size: median(chain.map((d) => d.s.size)), pairOnly: chain.length < 3,
    });
  }
  // Штрихи одного пунктира идут друг за другом; внахлёст — буква или стрелка.
  const note = (g) => g.strokes.length < 4 && g.strokes.some((s, i) => g.strokes.some((t, j) => {
    if (j <= i) return false;
    const [p, q] = [s, t].map((e) => e.P.map((v) => along(g.L, v)));
    const [a0, a1, b0, b1] = [Math.min(...p), Math.max(...p), Math.min(...q), Math.max(...q)];
    return Math.min(a1, b1) - Math.max(a0, b0) > 0.5 * Math.min(a1 - a0, b1 - b0) && Math.min(a1 - a0, b1 - b0) > 0.018 * S;
  }));
  // Звёздочка или буква у конца пунктира: её чёрточки касаются друг друга.
  for (const g of out) {
    const knot = (s) => strokes.some((t) => t !== s && !t.used && !t.hatch && !out.some((h) => h !== g && h.strokes.includes(t)) && t.color === s.color && t.box.ext < 0.12 * S && angleBetween(fitLine(t.P).ang, fitLine(s.P).ang) > 25 * DEG
      && Math.min(...s.P.map((p) => Math.min(...t.P.map((q) => dist(p, q))))) < 0.006 * S);
    const row = g.strokes.slice().sort((p, q) => along(g.L, [p.box.cx, p.box.cy]) - along(g.L, [q.box.cx, q.box.cy]));
    const size = median(row.map((s) => s.len));
    const sign = (s) => s.len < 1.3 * size && knot(s);
    while (row.length > 3 && sign(row[0])) row.shift();
    while (row.length > 3 && sign(row[row.length - 1])) row.pop();
    // Цифра вплотную к середине пунктира: её чёрточки стоят сбоку от ряда.
    for (const s of row.filter(sign)) {
      const rest = row.filter((t) => t !== s && !sign(t));
      if (rest.length > 3 && Math.abs(offLine(fitLine(rest.flatMap((t) => t.P)), [s.box.cx, s.box.cy])) > 0.015 * S) row.splice(row.indexOf(s), 1);
    }
    if (row.length === g.strokes.length) continue;
    g.strokes = row;
    g.P = row.flatMap((s) => s.P).sort((p, q) => along(g.L, p) - along(g.L, q));
    g.L = fitLine(g.P);
  }
  const all = joinCollinear(out, 0.3 * S, 0.03 * S, 14 * DEG).filter((g) => !note(g)).map((g) => ({ ...g, pairOnly: g.strokes.length < 3 }));
  all.push(...near);
  all.push(...pairs(all, all));
  return all;
}

// Лежит ли точка между a и b, если смотреть вдоль отрезка.
function between(p, a, b) {
  const t = (p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1]);
  return t > 0 && t < dist(a, b) ** 2;
}

// Основание перпендикуляра из точки на прямую.
function footOn(L, p) {
  const t = along(L, p);
  return [L.c[0] + L.u[0] * t, L.c[1] + L.u[1] * t];
}

// Пунктир из одних точек: направление задаёт пара соседних точек.
function dotSeeds(cand, S) {
  const dots = cand.filter((d) => d.dot);
  const out = [];
  for (const d of dots) {
    for (const [x, y] of [[1, 0], [0, 1]]) {
      let best = null;
      for (const e of dots) {
        const dx = (e.c[0] - d.c[0]) * x + (e.c[1] - d.c[1]) * y;
        const off = Math.abs((e.c[0] - d.c[0]) * y) + Math.abs((e.c[1] - d.c[1]) * x);
        if (dx > 0 && dx < 0.06 * S && off < 0.006 * S && e.s.color === d.s.color && (!best || dx < best.dx)) best = { e, dx };
      }
      if (best) out.push({ pair: [d, best.e], color: d.s.color, L: { ...fitLine([d.c, best.e.c]), ang: x ? 0 : Math.PI / 2, u: [x, y] } });
    }
  }
  return out;
}

const median = (a) => a.slice().sort((x, y) => x - y)[a.length >> 1];

// Конец линии чуть зашёл за нарисованную ось: ось его пересекает.
function ownSide(L, A, e, S) {
  const other = dist(L.a, e) < dist(L.b, e) ? L.b : L.a;
  for (let i = 1; i < A.P.length; i++) {
    const k = cross(e, other, A.P[i - 1], A.P[i]);
    if (k && k[0] >= 0 && k[1] >= 0 && k[1] <= 1 && k[0] * dist(e, other) < 0.06 * S) return true;
  }
  return false;
}

// Один штрих с острыми углами (ломаная, кривая с изломом) — несколько кусков.
// У плавной кривой поворот размазан по длине, у излома собран в вершине.
function splitAtCorners(s, S) {
  const { P } = s;
  const n = P.length - 1;
  const w = Math.max(2, Math.round((0.045 * S * n) / s.len));
  const turnAt = (i) => {
    const p = P.slice(Math.max(0, i - 2 * w), i - Math.ceil(w / 2) + 1);
    const q = P.slice(i + Math.ceil(w / 2), Math.min(n, i + 2 * w) + 1);
    if (p.length < 2 || q.length < 2) return 0;
    const [a, b] = [fitLine(p).u, fitLine(q).u];
    return Math.acos(clamp(a[0] * b[0] + a[1] * b[1], -1, 1));
  };
  const cuts = [0];
  const at = corners(P, Math.max(0.02 * S, 0.02 * s.len)).slice(1, -1);
  for (const c of at) {
    // Вершина после упрощения сдвинута: ищем рядом самый резкий поворот.
    let best = c;
    for (let i = Math.max(1, c - w); i <= Math.min(n - 1, c + w); i++) if (turnAt(i) > turnAt(best)) best = i;
    if (turnAt(best) > 38 * DEG && best - cuts[cuts.length - 1] > 2) cuts.push(best);
  }
  cuts.push(n);
  if (cuts.length > 6) return null;
  const parts = [];
  for (let k = 0; k + 1 < cuts.length; k++) {
    const Q = P.slice(cuts[k], cuts[k + 1] + 1);
    if (Q.length < 4 || pathLength(Q) < 0.1 * S) return null;
    parts.push(...pieces(Q, S) || [null]);
  }
  return parts.includes(null) ? null : parts;
}

// Штрих целиком — одна плавная кривая. Проверяем до разрезания: у параболы от
// руки вершина часто острая, но это всё равно парабола, а не «галочка».
function wholeCurve(P, S) {
  const curve = [{ kind: 'curve', P, L: fitLine(P) }];
  if (parabola(resample(P, 64), [], -1, 1, S)) return curve;
  const two = humps(P, S);
  if (two) return two;
  const parts = pieces(P, S);
  const many = parts && parts.length > 1 ? parts : null;
  // Ветви туда и обратно, заметно выгнутые — неровная парабола, а не излом.
  const back = many && many.some((g) => g.L.spread > 0.015 * g.L.len) && many.slice(1).some((g, k) => g.L.u[0] * many[k].L.u[0] + g.L.u[1] * many[k].L.u[1] < -0.2);
  if (many && !back) return many;
  return looksLikeCurve(P, S, (back ? 150 : 120) * DEG) && polynomial(resample(P, 64), [], -1, 1, S, back ? 0.035 : 0.02) ? curve : many;
}

// Две дуги в одну сторону с впадиной между ними (сложенная КПВ) — две кривые:
// одна плавная сгладила бы излом. Дрожь руки впадиной не считаем.
function humps(P, S) {
  const n = 40;
  const Q = resample(P, n);
  const turn = Q.map((q, i) => {
    if (i < 2 || i > n - 2) return 0;
    const d = Math.atan2(Q[i + 2]?.[1] - q[1], Q[i + 2]?.[0] - q[0]) - Math.atan2(q[1] - Q[i - 2][1], q[0] - Q[i - 2][0]);
    return Number.isFinite(d) ? Math.atan2(Math.sin(d), Math.cos(d)) / 2 : 0;
  });
  const all = turn.reduce((a, b) => a + b, 0);
  const sign = Math.sign(all);
  let at = -1;
  for (let i = 6; i <= n - 6; i++) if (turn[i] * sign < 0 && (at < 0 || turn[i] * sign < turn[at] * sign)) at = i;
  if (at < 0) return null;
  let [i, j] = [at, at];
  while (i > 0 && turn[i - 1] * sign < 0) i--;
  while (j < n && turn[j + 1] * sign < 0) j++;
  const sum = (a, b) => turn.slice(a, b).reduce((v, d) => v + d * sign, 0);
  if (j - i > 8 || sum(i, j + 1) > -22 * DEG || sum(0, i) < 25 * DEG || sum(j + 1, n + 1) < 25 * DEG) return null;
  const c = P.reduce((m, p, k) => (dist(p, Q[at]) < dist(P[m], Q[at]) ? k : m), 0);
  const parts = [P.slice(0, c + 1), P.slice(c)];
  if (!parts.every((A) => A.length > 5 && looksLikeCurve(A, S) && polynomial(resample(A, 64), [], -1, 1, S, 0.02))) return null;
  return parts.map((A) => ({ kind: 'curve', P: A, L: fitLine(A) }));
}

// Дрожащая ломаная: углы тупые, звенья чуть волнистые, а плавной кривой
// через них нет. Берём самое простое число звеньев, при котором рисунок
// остаётся рядом с ними.
function brokenLine(P, S) {
  if (boxOf(P).ext < 0.35 * S) return null; // мельче бывают буквы
  for (const tol of [0.035, 0.028, 0.022]) {
    const ks = corners(P, tol * S);
    // Лишний угол от дрожи: без него два звена всё ещё одна прямая.
    for (let k = 1; k + 1 < ks.length; k++) {
      const both = fitLine(P.slice(ks[k - 1], ks[k + 1] + 1));
      if (both.spread < Math.min(0.06 * both.len, 0.024 * S)) ks.splice(k--, 1);
    }
    if (ks.length < 3 || ks.length > 6) continue;
    const segs = ks.slice(1).map((k, i) => ({ kind: 'line', P: P.slice(ks[i], k + 1) }));
    if (segs.some((g) => g.P.length < 4)) continue;
    for (const g of segs) g.L = fitLine(g.P);
    const flat = (g) => g.L.len > 0.12 * S && g.L.spread < Math.min(0.07 * g.L.len, 0.022 * S) && pathLength(g.P) < 1.12 * g.L.len;
    const bend = (k) => {
      const [u, v] = [segs[k - 1].L.u, segs[k].L.u];
      return Math.acos(clamp(u[0] * v[0] + u[1] * v[1], -1, 1));
    };
    if (segs.every(flat) && segs.slice(1).every((_, k) => bend(k + 1) > 8 * DEG && bend(k + 1) < 120 * DEG)) return segs;
  }
  return null;
}

// Кусок без острых углов: прямая, тупая ломаная из прямых звеньев или кривая.
function pieces(Q, S) {
  const len = pathLength(Q);
  const st = straightPart(Q, T.lineBow);
  if (st) return [{ kind: 'line', ...st }];
  const ks = corners(Q, Math.max(0.025 * S, 0.03 * len));
  if (ks.length > 2 && ks.length < 6) {
    const segs = ks.slice(1).map((k, i) => ({ kind: 'line', P: Q.slice(ks[i], k + 1) }));
    if (segs.every((g) => g.P.length > 3)) {
      for (const g of segs) g.L = fitLine(g.P);
      const kink = (k) => {
        const g = segs[k - 1];
        const h = segs[k];
        // Половины звеньев у самой вершины: у дуги их угол заметно меньше.
        const near = angleBetween(fitLine(g.P.slice(g.P.length >> 1)).ang, fitLine(h.P.slice(0, (h.P.length >> 1) + 1)).ang);
        const turn = angleBetween(g.L.ang, h.L.ang);
        return turn > 12 * DEG && near > 0.85 * turn;
      };
      if (segs.every((g) => g.L.len > 0.12 * S && g.L.spread < 0.03 * g.L.len) && segs.slice(1).every((g, k) => kink(k + 1))) return segs;
    }
  }
  return looksLikeCurve(Q, S) ? [{ kind: 'curve', P: Q, L: fitLine(Q) }] : null;
}

// Похоже ли на кривую графика: крупная, плавная, без петель и росчерков.
function looksLikeCurve(P, S, sharp = 75 * DEG) {
  if (boxOf(P).ext < 0.18 * S || dist(P[0], P[P.length - 1]) < 0.15 * S) return false;
  const Q = resample(P, 13);
  let turn = 0;
  let flips = 0;
  let sign = 0;
  for (let i = 1; i + 1 < Q.length; i++) {
    let d = Math.atan2(Q[i + 1][1] - Q[i][1], Q[i + 1][0] - Q[i][0]) - Math.atan2(Q[i][1] - Q[i - 1][1], Q[i][0] - Q[i - 1][0]);
    d = Math.atan2(Math.sin(d), Math.cos(d));
    if (Math.abs(d) > sharp) return false;
    turn += Math.abs(d);
    if (Math.abs(d) > 7 * DEG) {
      if (sign && Math.sign(d) !== sign) flips++;
      sign = Math.sign(d);
    }
  }
  return turn < 230 * DEG && flips <= 2;
}

// Стрелка одним росчерком: ровный стержень, а у дальнего конца — усы по обе
// стороны от него.
function wholeArrow(s, S) {
  const { P } = s;
  if (P.length < 6 || s.box.ext < 0.05 * S) return null;
  // Рисуя усы, перо возвращается к острию: берём первый приход туда.
  const most = Math.max(...P.map((p) => dist(p, P[0])));
  let far = P.findIndex((p) => dist(p, P[0]) > 0.94 * most);
  while (far + 1 < P.length && dist(P[far + 1], P[0]) > dist(P[far], P[0])) far++;
  const len = dist(P[0], P[far]);
  if (len < 0.1 * S || len > 0.7 * S || P.length - far < 4) return null;
  const shaft = fitLine(P.slice(0, far + 1));
  if (shaft.spread > 0.06 * len || pathLength(P.slice(0, far + 1)) > 1.15 * len) return null;
  const u = [(P[far][0] - P[0][0]) / len, (P[far][1] - P[0][1]) / len];
  const head = P.slice(far).map((p) => [(p[0] - P[far][0]) * u[0] + (p[1] - P[far][1]) * u[1], (p[1] - P[far][1]) * u[0] - (p[0] - P[far][0]) * u[1]]);
  const side = head.map((q) => q[1]);
  const [lo, hi] = [Math.min(...side), Math.max(...side)];
  const deep = -Math.min(...head.map((q) => q[0]));
  if (Math.min(-lo, hi) < Math.max(0.01 * S, 0.04 * len) || hi - lo > 0.7 * len || deep < 0.03 * len || deep > 0.5 * len) return null;
  return { from: P[0], to: P[far] };
}

// Росчерк без крючков на концах: перо дрогнуло, когда вставало или отрывалось.
function unhook(P) {
  const n = P.length - 1;
  const w = Math.max(2, Math.round(0.07 * n));
  const cut = (A) => {
    const u = fitLine(A.slice(w, 3 * w)).u;
    let i = w;
    while (i > 0) {
      const v = [A[i - 1][0] - A[i][0], A[i - 1][1] - A[i][1]];
      if (Math.abs(v[0] * u[0] + v[1] * u[1]) < 0.64 * Math.hypot(...v)) break;
      i--;
    }
    return A.slice(i);
  };
  const head = cut(P);
  const out = cut(head.slice().reverse()).reverse();
  // Заметно загнуты оба конца — это скобка под осью, а не дрожь.
  if (Math.min(P.length - head.length, head.length - out.length) > 0.04 * n) return null;
  return out.length <= n && out.length > 7 ? out : null;
}

// Настоящий излом: у самой вершины линии повёрнуты почти так же, как в целом.
// У дуги, разбитой на звенья, угол возле вершины заметно меньше.
function sharp(parts) {
  const bent = (g, h) => angleBetween(fitLine(g.P.slice(g.P.length >> 1)).ang, fitLine(h.P.slice(0, (h.P.length >> 1) + 1)).ang) > 0.7 * angleBetween(g.L.ang, h.L.ang);
  return parts && parts.slice(1).every((h, k) => bent(parts[k], h)) ? parts : null;
}

// Линию обвели туда-сюда одним росчерком. Если след узкий, берём его середину.
function spine(P, S) {
  const L = fitLine(P);
  if (L.len < 0.2 * S || pathLength(P) < 1.5 * L.len) return null;
  const n = 16;
  const rows = Array.from({ length: n }, () => []);
  const Q = resample(P, 400).map((p) => [along(L, p), offLine(L, p)]);
  const from = Math.min(...Q.map((q) => q[0]));
  const step = (Math.max(...Q.map((q) => q[0])) - from) / n;
  for (const [t, d] of Q) rows[Math.min(n - 1, Math.floor((t - from) / step))].push([t, d]);
  if (rows.some((r) => !r.length)) return null;
  // Обводят линию туда и обратно; волна штриховки всё время идёт вперёд и
  // возвращается лишь понемногу.
  let [back, ahead, fall, rise, top, low] = [0, 0, 0, 0, -Infinity, Infinity];
  P.map((p) => along(L, p)).forEach((t, i, way) => {
    if (i) [back, ahead] = [back + Math.max(0, way[i - 1] - t), ahead + Math.max(0, t - way[i - 1])];
    [top, low] = [Math.max(top, t), Math.min(low, t)];
    [fall, rise] = [Math.max(fall, top - t), Math.max(rise, t - low)];
  });
  if (Math.min(fall, rise) < 0.55 * L.len && Math.min(back, ahead) < 0.9 * L.len) return null;
  const middle = [];
  const width = [];
  for (const row of rows) {
    // Наклон самой линии внутри полосы шириной следа не считаем.
    const c = row.map((q) => q[1]).sort((a, b) => a - b);
    width.push(c[Math.floor(0.9 * (c.length - 1))] - c[Math.floor(0.1 * (c.length - 1))]);
    if (width[width.length - 1] > 0.06 * S + 0.5 * step) return null;
    middle.push([row.reduce((v, q) => v + q[0], 0) / row.length, median(c)]);
  }
  middle[0][0] = from;
  middle[n - 1][0] = from + n * step;
  const out = resample(middle.map(([t, d]) => [L.c[0] + L.u[0] * t - L.u[1] * d, L.c[1] + L.u[1] * t + L.u[0] * d]), 64);
  out.width = median(width); // чем шире след, тем менее заметен настоящий изгиб
  return out;
}

// Два росчерка, встретившиеся концами, — одна цепочка точек.
function endToEnd(P, Q, gap) {
  const rev = (A) => A.slice().reverse();
  const ways = [[P, Q], [P, rev(Q)], [rev(P), Q], [rev(P), rev(Q)]];
  const [A, B] = ways.reduce((m, w) => (dist(w[0][w[0].length - 1], w[1][0]) < dist(m[0][m[0].length - 1], m[1][0]) ? w : m));
  return dist(A[A.length - 1], B[0]) <= gap ? A.concat(B) : null;
}

// Кривую прервали и повели дальше с того же места: два росчерка — одна линия.
// Возвращает список, где такие пары уже склеены (real — из чего склеено).
function resumed(strokes, ax) {
  const { S } = ax;
  const list = strokes.slice();
  const tail = (P) => { // последний кусок длиной около 0,1 S
    let [i, d] = [P.length - 1, 0];
    while (i > 0 && d < 0.1 * S) d += dist(P[i], P[--i]);
    return P.slice(Math.min(i, P.length - 3));
  };
  const way = (Q) => { // направление пера на этом куске
    const { u } = fitLine(Q);
    const end = Q[Q.length - 1];
    return u[0] * (end[0] - Q[0][0]) + u[1] * (end[1] - Q[0][1]) > 0 ? u : [-u[0], -u[1]];
  };
  const turn = (u, v) => Math.acos(clamp(u[0] * v[0] + u[1] * v[1], -1, 1));
  const fits = (s) => !s.used && !s.hatch && !s.even && s.box.ext > 0.1 * S && s.P.length > 7 && ax.inside(s.box.cx, s.box.cy, 0);
  const join = (s, t) => {
    let best = null;
    for (const A of [s.P, s.P.slice().reverse()]) {
      for (const B of [t.P, t.P.slice().reverse()]) {
        const [e, b] = [A[A.length - 1], B[0]];
        if (dist(e, b) > 0.1 * S) continue;
        const [u, v] = [way(tail(A)), way(tail(B.slice().reverse()).reverse())];
        const gap = [b[0] - e[0], b[1] - e[1]];
        const d = Math.hypot(...gap);
        // Вперёд по ходу разрыв бывает заметным, вбок — только от дрожи.
        const side = Math.abs(gap[1] * u[0] - gap[0] * u[1]);
        // Чем длиннее разрыв, тем больше успела повернуть сама кривая.
        if (turn(u, v) > 26 * DEG + Math.min(0.2, (1.5 * d) / S) || side > 0.03 * S + 0.15 * d) continue;
        if (!best || d < best.d) best = { d, P: [A, B], back: gap[0] * u[0] + gap[1] * u[1] };
      }
    }
    return best;
  };
  for (let more = true; more;) {
    more = false;
    const pool = list.filter(fits);
    const pairs = [];
    pool.forEach((s, i) => pool.slice(i + 1).forEach((t) => {
      if (s.color !== t.color || Math.max(s.size, t.size) > 1.5 * Math.min(s.size, t.size)) return;
      const both = [s, t].every((z) => straightPart(z.P, T.lineBow));
      const j = both ? null : join(s, t);
      if (j) pairs.push({ s, t, ...j });
    }));
    const one = pairs.sort((p, q) => p.d - q.d)[0];
    if (!one) break;
    let [A, B] = one.P;
    // Начали чуть раньше конца: лишний кусок внахлёст не нужен.
    if (one.back < 0) B = B.slice(Math.min(B.length - 4, B.findIndex((p) => dist(p, B[0]) >= -one.back)));
    // У самого стыка перо дрожит: там ведём ровно от куска к куску.
    const trim = (Q) => Q.slice(0, Math.max(4, Q.findLastIndex((p) => dist(p, Q[Q.length - 1]) > 0.02 * S) + 1));
    const raw = trim(A).concat(trim(B.slice().reverse()).reverse());
    const len = pathLength(raw);
    const P = resample(raw, clamp(Math.round(len / 4), 8, 160));
    const s = { ...one.s, len, P, box: boxOf(P), real: [one.s, one.t].flatMap((z) => z.real || [z]), joints: [one.s, one.t].flatMap((z) => z.joints || []).concat([mid(A[A.length - 1], B[0])]) };
    list.splice(list.indexOf(one.s), 1, s);
    list.splice(list.indexOf(one.t), 1);
    more = true;
  }
  return list;
}

// Прямая, которую вела дрожащая рука: ход то по одну, то по другую сторону от
// прямой между концами, и ни в одну сторону кривая заметно не выгнута.
function shaky(P, S) {
  const L = fitLine([P[0], P[P.length - 1]]);
  if (L.len < 0.16 * S || pathLength(P) > 1.4 * L.len) return false;
  const off = resample(P, 60).slice(4, -4).map((p) => offLine(L, p));
  const [lo, hi] = [Math.min(...off), Math.max(...off)];
  const near = 0.15 * (hi - lo);
  const signs = off.filter((v) => Math.abs(v) > near).map(Math.sign);
  const flips = signs.slice(1).filter((v, i) => v !== signs[i]).length;
  const turns = off.slice(2).filter((v, i) => (off[i + 1] - off[i]) * (v - off[i + 1]) < 0).length;
  return flips >= 2 && turns >= 3 && Math.max(-lo, hi) < 0.1 * L.len && Math.max(-lo, hi) < 0.045 * S;
}

// Обвели другим цветом начало чужой прямой, а дальше ушли своей дорогой (сумма
// предложений, огибающая): одно звено лежит на той прямой, второе — само по себе.
function alongThen(s, bases, S) {
  let best = null;
  const P = resample(s.P, 64);
  const whole = Math.max(...P.map((p) => Math.abs(offLine(fitLine(P), p))));
  for (const B of bases) {
    for (const Q of [P, P.slice().reverse()]) {
      const on = Q.map((p) => Math.abs(offLine(B, p)) < 0.022 * S && Math.abs(along(B, p)) < B.len / 2 + 0.03 * S);
      const k = on.findIndex((v, i) => !v && !on[i + 1] && !on[i + 2]);
      if (k < 7 || k > 54 || on.slice(k + 2).some(Boolean)) continue;
      const far = fitLine(Q.slice(k));
      const turn = angleBetween(far.ang, B.ang);
      if (turn < 9 * DEG || turn > 80 * DEG) continue;
      const d = cross(far.a, far.b, B.a, B.b);
      if (!d) continue;
      const c = [far.a[0] + (far.b[0] - far.a[0]) * d[0], far.a[1] + (far.b[1] - far.a[1]) * d[0]];
      const i = Q.reduce((m, p, j) => (dist(p, c) < dist(Q[m], c) ? j : m), 0);
      if (dist(Q[i], c) > 0.03 * S || i < 6 || i > 56) continue;
      const [one, two] = [Q.slice(0, i + 1), Q.slice(i)];
      const L = fitLine(two);
      const off = Math.max(...one.map((p) => Math.abs(offLine(B, p))), ...two.map((p) => Math.abs(offLine(L, p))));
      if (pathLength(one) < 0.12 * S || L.len < 0.2 * S || off > 0.03 * S || off > 0.7 * whole) continue;
      if (!best || off < best.off) best = { off, parts: [{ kind: 'line', P: one, L: fitLine(one) }, { kind: 'line', P: two, L }] };
    }
  }
  return best?.parts;
}

function findShapes(given, ax, points = []) {
  const { S } = ax;
  const strokes = resumed(given, ax);
  const real = (g) => ({ ...g, strokes: g.strokes.flatMap((s) => s.real || [s]) });
  let segs = [];
  const bent = [];
  for (const s of strokes) {
    if (s.used || s.hatch || s.even || s.len < 0.05 * S) continue;
    const split = s.len > 0.35 * S && alongThen(s, strokes.filter((t) => t.color !== s.color && !t.used && !t.hatch && t.len > 0.3 * S).map((t) => straightPart(t.P, T.lineBow)?.L).filter(Boolean), S);
    if (split) {
      s.parts = split.length;
      split.forEach((g, k) => segs.push({ ...g, a: g.L.a, b: g.L.b, strokes: [s], color: s.color, size: s.size, parts: [[s, k]] }));
      continue;
    }
    const st = straightPart(s.P, T.lineBow) || straightPart(unhook(s.P) || s.P, T.lineBow);
    if (st) {
      if (st.L.len >= 0.05 * S) segs.push({ kind: 'line', ...st, strokes: [s], color: s.color, size: s.size, parts: [] });
    } else if (shaky(s.P, S)) {
      const P = [s.P[0], s.P[s.P.length - 1]];
      segs.push({ kind: 'line', P: s.P, L: fitLine(P), a: P[0], b: P[1], strokes: [s], color: s.color, size: s.size, parts: [] });
    } else if (s.len > 0.24 * S && ax.inside(s.box.cx, s.box.cy, 0.1 * S)) bent.push(s);
    else if (s.len > 0.14 * S && ax.inside(s.box.cx, s.box.cy, 0)) {
      // Короткое дрожащее звено ломаной: один его конец стоит на конце соседнего.
      const L = fitLine(s.P);
      const next = strokes.some((t) => t !== s && !t.used && t.color === s.color && t.len > 0.3 * S && [t.P[0], t.P[t.P.length - 1]].some((e) => Math.min(dist(e, s.P[0]), dist(e, s.P[s.P.length - 1])) < 0.03 * S));
      if (next && pathLength(s.P) < 1.2 * L.len && s.P.every((p) => Math.abs(offLine(L, p)) < 0.08 * L.len)) segs.push({ kind: 'line', P: s.P, L, a: L.a, b: L.b, strokes: [s], color: s.color, size: s.size, parts: [] });
    }
  }
  const hatched = new Set(strokes.filter((s) => s.hatch));
  // Стрелки сдвига — не линии графика: они ни с чем не сходятся.
  // Длинная линия от самой оси — тоже: это линия графика, на конце которой точка.
  const onAxis = (L, e) => [ax.V.L, ax.H.L].some((A) => angleBetween(A.ang, L.ang) > 20 * DEG && Math.abs(offLine(A, e)) < 0.02 * S && Math.abs(along(A, e)) < A.len / 2)
    || [ax.V, ax.H].some((A) => angleBetween(A.L.ang, L.ang) > 20 * DEG && ownSide(L, A, e, S));
  // Конец у точки или у конца другой линии — излом графика.
  const jointAt = (L, e) => points.some((q) => dist(q.c, e) < q.r + 0.025 * S)
    || strokes.some((o) => !o.used && o.box.ext > 0.2 * S && [o.P[0], o.P[o.P.length - 1]].some((z) => dist(z, e) < 0.025 * S && dist(o.box.ext > 0 ? mid(o.P[0], o.P[o.P.length - 1]) : z, L.c) > 0.05 * S));
  const rooted = (L) => {
    if (!ax.inside(L.c[0], L.c[1], 0) || L.len < 0.12 * S) return false;
    const n = [L.a, L.b].filter((e) => onAxis(L, e)).length;
    const m = [L.a, L.b].filter((e) => jointAt(L, e)).length;
    return (n > 0 && (m > 0 || L.len > 0.2 * S)) || (m > 0 && L.len > 0.25 * S);
  };
  const arrows = [];
  for (const s of strokes) {
    const L = fitLine(s.P);
    if (s.even) continue;
    const drawn = !s.used && !hatched.has(s) && ax.inside(s.box.cx, s.box.cy, 0) && wholeArrow(s, S);
    if (drawn && !rooted(fitLine([drawn.from, drawn.to]))) {
      arrows.push({ ...drawn, shaft: s, heads: [], color: s.color, size: s.size });
      continue;
    }
    if (hatched.has(s) || rooted(L)) continue;
    if (s.used || L.len > 0.6 * S || L.spread > 0.13 * L.len || s.len > 1.15 * L.len || !ax.inside(s.box.cx, s.box.cy, 0)) continue;
    const [a, b] = [s.P[0], s.P[s.P.length - 1]];
    // Продолжает другую линию — это её кусок, а не стрелка.
    if (strokes.some((o) => o !== s && !o.used && o.color === s.color && o.box.ext > 0.15 * S && [a, b].some((e) => [o.P, o.P.slice().reverse()].some((Q) => {
      const near = Q.slice(0, Math.max(2, Q.length >> 1));
      return dist(Q[0], e) < 0.07 * S && angleBetween(fitLine(near).ang, L.ang) < 14 * DEG;
    })))) continue;
    const [atA, atB] = [shiftHead(strokes, s, b, a, S), shiftHead(strokes, s, a, b, S)];
    if (!atA === !atB) continue;
    arrows.push({ from: atB ? a : b, to: atB ? b : a, shaft: s, heads: atB || atA, color: s.color, size: s.size });
  }
  const inArrow = new Set(arrows.flatMap((a) => [a.shaft, ...a.heads]));
  segs = segs.filter((g) => !inArrow.has(g.strokes[0]));
  // Кусок, который продолжает другую прямую, — линия графика, а не стрелка.
  segs = segs.filter((g, _, all) => {
    if (g.L.len > 0.6 * S || rooted(g.L)) return true;
    if (g.L.len > 0.15 * S && all.some((h) => h !== g && h.color === g.color && h.L.len > 0.15 * S && angleBetween(h.L.ang, g.L.ang) < 7 * DEG && continues(h, g, 0.07 * S))) return true;
    const own = strokes.filter((s) => s !== g.strokes[0] && s.color === g.color);
    return !arrowHeadAt(own, g.L.b, g.L.u, S).length && !arrowHeadAt(own, g.L.a, [-g.L.u[0], -g.L.u[1]], S).length;
  });
  segs = joinCollinear(segs, 0.07 * S, 0.02 * S, 7 * DEG, S)
    .filter((g) => (g.parts.length || g.L.len >= T.minLine * S) && [g.L.c, ...g.strokes.map((s) => [s.box.cx, s.box.cy])].some((c) => ax.inside(c[0], c[1], 0.02 * S)));
  const curves = [];
  // Парабола двумя росчерками от вершины: порознь это две дуги, вместе — одна кривая.
  for (let i = 0; i < bent.length; i++) {
    for (let j = i + 1; j < bent.length; j++) {
      const [s, t] = [bent[i], bent[j]];
      if (s.color !== t.color) continue;
      const P = endToEnd(s.P, t.P, 0.04 * S);
      if (!P || parabola(resample(s.P, 64), [], -1, 1, S) || !parabola(resample(P, 64), [], -1, 1, S)) continue;
      s.parts = t.parts = 1;
      curves.push({ kind: 'curve', P, L: fitLine(P), strokes: [s, t], color: s.color, size: Math.max(s.size, t.size), parts: [[s, 0], [t, 0]] });
      bent.splice(j, 1);
      bent.splice(i--, 1);
      break;
    }
  }
  for (const s of strokes) if (s.even && !s.used) curves.push({ kind: 'curve', P: s.P, L: fitLine(s.P), strokes: [s], color: s.color, size: s.size, parts: [] });
  for (const s of bent) {
    if (inArrow.has(s)) continue;
    const mean = spine(s.P, S);
    const one = mean && straightPart(mean, clamp(mean.width / fitLine(mean).len, 0.7 * T.lineBow, 1.5 * T.lineBow));
    const parts = (one && [{ kind: 'line', ...one }]) || (mean && sharp(brokenLine(mean, S)))
      || [mean || s.P, unhook(s.P)].reduce((got, P) => got || (P && (wholeCurve(P, S) || splitAtCorners({ P, len: pathLength(P) }, S) || brokenLine(P, S))), null);
    // Четыре звена и больше, и все гнутся в одну сторону: это плавная кривая
    // дрожащей рукой, а не ломаная.
    if (parts?.length > 3 && parts.every((g) => g.kind === 'line')) {
      const turns = parts.slice(1).map((g, i) => parts[i].L.u[0] * g.L.u[1] - parts[i].L.u[1] * g.L.u[0]);
      const ahead = parts.every((g) => (g.P[g.P.length - 1][0] - g.P[0][0]) * g.L.u[0] + (g.P[g.P.length - 1][1] - g.P[0][1]) * g.L.u[1] > 0);
      if (ahead && turns.every((v) => v * turns[0] > 0) && polynomial(resample(s.P, 64), [], -1, 1, S, 0.02)) parts.splice(0, parts.length, { kind: 'curve', P: s.P, L: fitLine(s.P) });
    }
    if (!parts) {
      // Ничего ровного не подошло, но росчерк идёт почти прямо: это линия.
      const P = unhook(s.P) || s.P;
      const L = fitLine(P);
      if (L.len < 0.25 * S || pathLength(P) > 1.4 * L.len || P.some((p) => Math.abs(offLine(L, p)) > Math.min(0.05 * S, 0.09 * L.len))) continue;
      s.parts = 1;
      segs.push({ kind: 'line', P, L, a: L.a, b: L.b, strokes: [s], color: s.color, size: s.size, parts: [[s, 0]] });
      continue;
    }
    // Кривую собрали из кусков: излом на самом стыке — дрожь начала, а не угол.
    if (parts.some((g) => g.kind === 'curve') && parts.length > 1 && s.joints?.some((q) => parts.slice(1).some((g) => dist(g.P[0], q) < 0.06 * S))) parts.splice(0, parts.length, { kind: 'curve', P: s.P, L: fitLine(s.P) });
    // Обведённая от руки область — не линии графика: её оставляем как есть.
    if (!mean && dist(s.P[0], s.P[s.P.length - 1]) < 0.12 * s.len && 2 * parts.filter((g) => g.kind === 'curve').length >= parts.length) continue;
    // Звенья легли вдоль уже найденной дуги: это её же обводка, а не излом.
    if (mean && parts.length > 1 && curves.some((g) => mean.every((p) => resample(g.P, 40).some((q) => dist(p, q) < 0.05 * S)))) parts.splice(0, parts.length, { kind: 'curve', P: mean, L: fitLine(mean) });
    // Штрих заменяем только целиком: пропал один кусок — остаётся весь рисунок.
    s.parts = parts.length;
    const own = parts.map((g, k) => ({ ...g, strokes: [s], color: s.color, size: s.size, parts: [[s, k]] }));
    for (const g of own) (g.kind === 'curve' ? curves : segs).push(g);
  }
  // Кривую обвели тем же цветом второй раз: остаётся одна.
  curves.sort((g, h) => h.L.len - g.L.len);
  for (let i = 0; i < curves.length; i++) {
    for (let j = curves.length - 1; j > i; j--) {
      const [g, h] = [curves[i], curves[j]];
      if (g.color !== h.color || [g, h].some((k) => k.strokes.some((z) => z.even || z.parts > 1)) || h.L.len < 0.25 * S || pathLength(h.P) < 0.6 * pathLength(g.P)) continue;
      const Q = resample(g.P, 80);
      const off = resample(h.P, 30).map((p) => Math.min(...Q.map((q) => dist(p, q))));
      const ends = Math.min(...[[0, 1], [1, 0]].map(([a, b]) => dist(h.P[0], a ? g.P[g.P.length - 1] : g.P[0]) + dist(h.P[h.P.length - 1], b ? g.P[g.P.length - 1] : g.P[0])));
      if (Math.max(...off) > 0.05 * S || off.reduce((m, v) => m + v, 0) / off.length > 0.022 * S || ends > 0.1 * S) continue;
      for (const z of h.strokes) z.parts = 0;
      g.strokes = g.strokes.concat(h.strokes);
      g.parts = (g.parts || []).concat(h.strokes.map((z) => [z, 0]));
      for (const z of h.strokes) z.parts = 1;
      curves.splice(j, 1);
    }
  }
  // Чуть выгнутый штрих — прямая, если он продолжает прямую или идёт
  // параллельно ей: так рисуют кусок той же линии и её сдвиг.
  for (let k = curves.length - 1; k >= 0; k--) {
    const g = curves[k];
    if (g.strokes[0].parts === 1 && !g.strokes[0].even && g.L.len < 0.3 * S && g.L.spread < 0.1 * g.L.len) {
      segs.push({ ...curves.splice(k, 1)[0], kind: 'line' });
      continue;
    }
    if (g.strokes[0].parts > 1 || g.L.spread > 0.09 * g.L.len) continue;
    const like = segs.some((h) => h.color === g.color && (
      (angleBetween(h.L.ang, g.L.ang) < 7 * DEG && continues(h, g, 0.07 * S))
      || (angleBetween(h.L.ang, g.L.ang) < T.parallel && h.L.len > 0.6 * g.L.len && g.L.len > 0.4 * S)));
    if (like) segs.push({ ...curves.splice(k, 1)[0], kind: 'line' });
  }
  // Звено ломаной тоже может продолжать соседнюю прямую.
  segs = joinCollinear(segs, 0.07 * S, 0.02 * S, 7 * DEG, S);
  // Большой разрыв прощаем только двум заметным кускам строго на одной прямой:
  // линия графика сплошная, пунктир к этому времени уже отобран.
  const long = joinCollinear(segs.filter((g) => g.L.len > 0.15 * S), 0.16 * S, 0.012 * S, 4 * DEG, S);
  const shapes = long.concat(segs.filter((g) => g.L.len <= 0.15 * S), curves).map(real);
  shapes.arrows = arrows;
  return shapes;
}

// ---------- 3. Узлы ----------

// Точка на графике — маленький кружок одним росчерком: пустой (выколотая) или
// закрашенный каракулями. Где она стоит, станет ясно после подгонки линий.
function findPoints(strokes, ax) {
  const { S } = ax;
  const out = [];
  for (const s of strokes) {
    const w = s.box.x1 - s.box.x0;
    const h = s.box.y1 - s.box.y0;
    const d = Math.max(w, h);
    // Маленькая закорючка в несколько оборотов: точка, если стоит на линии.
    const soft = (s.len > 3 * d && d < 0.032 * S) || (s.len > 4 * d && d < 0.08 * S);
    if (s.used || d < (s.len > 5 * d ? 0.01 : 0.015) * S || d > 0.1 * S || Math.min(w, h) < (s.len > 4 * d ? 0.35 : 0.5) * d || !ax.inside(s.box.cx, s.box.cy, 0.05 * S)) continue;
    // Росчерк у конца оси — наконечник.
    if (dist([s.box.cx, s.box.cy], ax.top) < 0.09 * S || dist([s.box.cx, s.box.cy], ax.right) < 0.09 * S) continue;
    // Каракули на одном месте — закрашенная точка, где бы росчерк ни кончился.
    const blot = s.len > 5 * d;
    const ring = s.len >= 2.2 * d && dist(s.P[0], s.P[s.P.length - 1]) <= (d > 0.045 * S ? 0.5 : 0.6) * d && Math.min(w, h) >= 0.5 * d && fitLine(s.P).spread > 0.22 * fitLine(s.P).len;
    if (!blot && !ring && !soft) continue;
    const flat = resample(s.P, 60);
    const c = blot ? [median(flat.map((p) => p[0])), median(flat.map((p) => p[1]))] : [s.box.cx, s.box.cy];
    // Обход вокруг центра: у буквы или галочки полного круга нет.
    const Q = resample(s.P, 24);
    let round = 0;
    for (let i = 1; i < Q.length; i++) round += Math.sin(Math.atan2(Q[i][1] - c[1], Q[i][0] - c[0]) - Math.atan2(Q[i - 1][1] - c[1], Q[i - 1][0] - c[0]));
    // Ровно один оборот без росчерков внутри.
    const loop = s.len < 1.25 * Math.PI * ((w + h) / 2) && Math.abs(round) > 4.6;
    const sure = blot || (ring && Math.abs(round) >= 4.6);
    if (!sure && !soft) continue;
    // Сразу за закорючкой в той же строке стоит знак того же роста: это буква.
    if (strokes.filter((t) => t !== s && !t.used && t.color === s.color && t.box.y1 - t.box.y0 > 0.5 * h && t.box.ext < 2 * d
      && Math.min(t.box.x1 - s.box.x1, s.box.x0 - t.box.x0) < 0.05 * S && (t.box.x0 > s.box.cx ? t.box.x0 - s.box.x1 : s.box.x0 - t.box.x1) < 0.03 * S && (t.box.x0 > s.box.cx + 0.25 * w || t.box.x1 < s.box.cx - 0.25 * w)
      && Math.min(t.box.y1, s.box.y1) - Math.max(t.box.y0, s.box.y0) > 0.6 * h).length > (sure ? 1 : 0)) continue;
    // Крупная закорючка в один оборот — буква («D» у конца линии), а не точка.
    if (!sure && d > 0.05 * S && Math.abs(round) < 9) continue;
    const r = blot ? median(flat.map((p) => dist(p, c))) * 1.2 : (w + h) / 4;
    out.push({ s, c, r, blot, full: !ring || blot || d < (loop ? RING : 4) * s.size || s.len > 1.5 * Math.PI * ((w + h) / 2), soft: !sure });
  }
  return out;
}

const RING = 2.6; // у кружка мельче просвета внутри не видно

// Продолжить линию за концы на e: недотянутый конец всё равно касается.
function extended(P, e, e2 = e) {
  const n = P.length;
  const k = Math.min(n - 1, Math.max(1, Math.round(n * 0.12)));
  const out = P.slice();
  const add = (p, q, r) => {
    const d = dist(p, q) || 1;
    return [p[0] + ((p[0] - q[0]) / d) * r, p[1] + ((p[1] - q[1]) / d) * r];
  };
  out.unshift(add(P[0], P[k], e));
  out.push(add(P[n - 1], P[n - 1 - k], e2));
  return out;
}

function meetings(g, h, S) {
  const out = [];
  const A = g.ext;
  const B = h.ext;
  for (let i = 0; i + 1 < A.length; i++) {
    for (let j = 0; j + 1 < B.length; j++) {
      const k = cross(A[i], A[i + 1], B[j], B[j + 1]);
      if (!k || k[0] < 0 || k[0] > 1 || k[1] < 0 || k[1] > 1) continue;
      const p = [A[i][0] + (A[i + 1][0] - A[i][0]) * k[0], A[i][1] + (A[i + 1][1] - A[i][1]) * k[0]];
      if (!out.some((q) => dist(p, q) < 0.05 * S)) out.push(p);
    }
  }
  return out;
}

// Какому концу линии принадлежит встреча: 'a', 'b' или null (середина).
function endAt(g, p, r) {
  const a = dist(p, g.a);
  const b = dist(p, g.b);
  if (Math.min(a, b) > r) return null;
  return a < b ? 'a' : 'b';
}

const dirAt = (g, p) => {
  if (g.kind !== 'curve') return g.L.ang;
  let best = 0;
  for (let i = 1; i < g.P.length; i++) if (dist(g.P[i], p) < dist(g.P[best], p)) best = i;
  const a = g.P[Math.max(0, best - 3)];
  const b = g.P[Math.min(g.P.length - 1, best + 3)];
  return Math.atan2(b[1] - a[1], b[0] - a[0]);
};

function buildNodes(geos, S, points = []) {
  // Линию из начала координат часто начинают, чуть не дойдя до угла.
  const [V, H] = geos;
  const o = cross(V.a, V.b, H.a, H.b);
  const zero = o && [V.a[0] + (V.b[0] - V.a[0]) * o[0], V.a[1] + (V.b[1] - V.a[1]) * o[0]];
  // Перо встало в самое начало координат, а потом линия чуть выгнулась.
  const begun = (g) => zero && g.kind === 'line' && !g.axis && !g.fixed && [g.P, g.P.slice().reverse()].some((P) => P.some((p, i) => i < 6 && dist(p, P[0]) < 0.06 * S && dist(p, zero) < 0.045 * S));
  const fromZero = (g) => zero && g.kind === 'line' && !g.axis && ((Math.min(dist(g.a, zero), dist(g.b, zero)) < 0.09 * S && Math.abs(offLine(g.L, zero)) < 0.02 * S) || begun(g));
  // У провисшей оси ровное начало координат ниже нарисованного угла: линия,
  // начатая из самого угла, всё равно идёт из начала координат.
  const [low, left] = [V.P.reduce((m, p) => (p[1] > m[1] ? p : m)), H.P.reduce((m, p) => (p[0] < m[0] ? p : m))];
  const corner = zero && dist(low, left) < 0.1 * S && dist(mid(low, left), zero) < 0.12 * S ? mid(low, left) : null;
  const fromCorner = (g) => corner && g.kind === 'line' && !g.axis && !g.fixed && (Math.min(dist(g.a, corner), dist(g.b, corner)) < T.touch * S || Math.min(dist(g.P[0], corner), dist(g.P[g.P.length - 1], corner)) < 0.032 * S);
  // Начали внутри угла, не дойдя до осей, но линия смотрит в самый угол.
  const atZero = (g) => zero && g.kind === 'line' && !g.axis && !g.fixed && [g.a, g.b].some((p) => dist(p, zero) < 0.085 * S
    && Math.min(Math.abs(offLine(V.L, p)), Math.abs(offLine(H.L, p))) > 0.025 * S) && Math.abs(offLine(g.L, zero)) < 0.032 * S;
  const reach = (g) => (g.axis ? 0.06 : g.kind === 'dash' ? 0.11 : fromZero(g) || fromCorner(g) || atZero(g) ? 0.1 : T.touch) * S;
  // Конец, дорисованный отдельным штрихом, тянется дальше — но только он.
  const tail = (g, end) => {
    const far = dist(g.a, end) < dist(g.b, end) ? g.trail?.a : g.trail?.b;
    return far ? Math.min(0.05 * S, far + 0.015 * S) : 0;
  };
  for (const g of geos) {
    const P = g.kind === 'curve' ? resample(g.P, 40) : g.kind === 'dash' || g.axis || g.fixed ? [g.a, g.b] : resample(g.P, 9);
    g.ext = extended(P, reach(g) + tail(g, P[0]), reach(g) + tail(g, P[P.length - 1]));
  }
  // Почти параллельные прямые через одну точку не проводим: они бы слиплись.
  // Наклонённая рукой ось станет ровной, поэтому угол к ней меряем и так, и так.
  const flat = { v: Math.PI / 2, h: 0 };
  const apart = (g, h, p) => {
    const [a, b] = [dirAt(g, p), dirAt(h, p)];
    return Math.max(angleBetween(a, b), angleBetween(flat[g.axis] ?? a, flat[h.axis] ?? b)) > 9 * DEG;
  };
  const found = [];
  for (let i = 0; i < geos.length; i++) {
    for (let j = i + 1; j < geos.length; j++) {
      const g = geos[i];
      const h = geos[j];
      if (g.par === h.par && g.kind !== 'curve') continue;
      // Тесные проекции друг с другом не сводим: пара встречается в своей точке.
      if ((g.close && h.kind === 'dash') || (h.close && g.kind === 'dash') || (g.mate && !h.axis) || (h.mate && !g.axis)) continue;
      for (const p of meetings(g, h, S)) {
        if (!apart(g, h, p)) continue;
        const rank = (g.axis ? 0 : 2) + (h.axis ? 0 : 2) + (g.kind === 'dash' ? 3 : 0) + (h.kind === 'dash' ? 3 : 0);
        found.push({ p, g, h, rank });
      }
    }
  }
  const arcBegun = (g) => zero && g.kind === 'curve' && Math.min(dist(g.P[0], zero), dist(g.P[g.P.length - 1], zero)) < 0.035 * S;
  for (const g of geos.filter((g) => fromCorner(g) || begun(g) || atZero(g) || arcBegun(g))) {
    if (!apart(g, V, zero) || !apart(g, H, zero)) continue;
    for (let i = found.length - 1; i >= 0; i--) {
      const f = found[i];
      if ((f.g === g || f.h === g) && (f.g.axis || f.h.axis) && dist(f.p, zero) < 0.15 * S) found.splice(i, 1);
    }
    found.push({ p: zero, g: V, h: H, rank: 0 }, { p: zero, g: V, h: g, rank: 2 }, { p: zero, g: H, h: g, rank: 2 });
  }
  // Точка нарисована на самой оси, и линия выходит из неё: у крутой линии
  // пересечение с осью ушло бы далеко вверх.
  for (const q of points) {
    for (const A of [V, H]) {
      if (Math.abs(offLine(A.L, q.c)) > q.r + 0.01 * S || Math.abs(along(A.L, q.c)) > A.L.len / 2) continue;
      for (const g of geos) {
        if (g.axis || g.fixed || g.kind !== 'line' || !endAt(g, q.c, q.r + 0.02 * S) || found.some((f) => (f.g === g || f.h === g) && (f.g === A || f.h === A))) continue;
        const t = along(A.L, q.c);
        const p = [A.L.c[0] + A.L.u[0] * t, A.L.c[1] + A.L.u[1] * t];
        if (apart(A, g, p)) found.push({ p, g: A, h: g, rank: 2 });
      }
    }
  }
  // Линия начинается в точке, и пунктир подходит к той же точке сбоку.
  for (const q of points.filter((c) => c.full)) {
    for (const g of geos) {
      if (g.kind !== 'dash' || !endAt(g, q.c, q.r + 0.04 * S) || Math.abs(offLine(g.L, q.c)) > q.r + 0.03 * S) continue;
      // У пунктира уже есть своё пересечение у этого конца.
      if (found.some((f) => (f.g === g || f.h === g) && [f.g, f.h].some((m) => !m.axis && m.kind !== 'dash') && dist(f.p, q.c) < 0.12 * S)) continue;
      for (const h of geos) {
        if (h.kind !== 'line' || h.axis || h.fixed || !endAt(h, q.c, q.r + 0.02 * S) || found.some((f) => (f.g === g || f.h === g) && (f.g === h || f.h === h))) continue;
        if (apart(g, h, q.c)) found.push({ p: endAt(h, q.c, Infinity) === 'a' ? h.a : h.b, g, h, rank: 5 });
      }
    }
  }
  // Линия начата на самой оси, а выгнулась так, что ровная её не достаёт.
  for (const g of geos) {
    if (g.kind !== 'line' || g.axis || g.fixed) continue;
    for (const A of [V, H]) {
      if (found.some((f) => (f.g === g || f.h === g) && (f.g === A || f.h === A))) continue;
      const e = [g.P[0], g.P[g.P.length - 1]].find((p) => Math.abs(offLine(A.L, p)) < 0.02 * S && Math.abs(along(A.L, p)) < A.L.len / 2);
      if (e && apart(A, g, e)) found.push({ p: footOn(A.L, e), g: A, h: g, rank: 2 });
    }
  }
  found.sort((x, y) => x.rank - y.rank);
  const nodes = [];
  // Две прямые встречаются один раз. Без этого проекция, задевшая две соседние
  // точки, стягивала их в одну, и две параллельные линии сливались.
  const straightIn = (n, q) => [...n.members].some((m) => m.par === q && m.kind !== 'curve');
  const again = (n, m, g) => m.kind !== 'curve' && g.kind !== 'curve' && m.par !== g.par
    && nodes.some((o) => o !== n && straightIn(o, m.par) && straightIn(o, g.par));
  // MR и спрос выходят из одной точки под малым углом: начало у них общее.
  const fits = (n, g, joint) => n.members.has(g) || [...n.members].every((m) => m.par === g.par || ((apart(m, g, n.p) || (joint && angleBetween(m.L.ang, g.L.ang) > 4 * DEG)) && !again(n, m, g)));
  // Точка у конца пунктира и пересечение линий, на котором она стоит.
  const marked = (g, p) => {
    const e = dist(g.a, p) < dist(g.b, p) ? g.a : g.b;
    const near = points.filter((q) => !q.soft || q.full).map((q) => ({ q, d: dist(q.c, e) })).sort((x, y) => x.d - y.d)[0];
    if (!near || near.d > near.q.r + 0.04 * S) {
      const at = nodes.filter((n) => [...n.members].filter((m) => !m.axis && m.kind !== 'dash').length > 1 && dist(n.p, e) < 0.05 * S && Math.abs(offLine(g.L, n.p)) < 0.03 * S)
        .sort((x, y) => dist(x.p, e) - dist(y.p, e))[0];
      return at && apartAll(at, g) ? at : null;
    }
    const on = nodes.filter((n) => [...n.members].filter((m) => !m.axis && m.kind !== 'dash').length > 1 && dist(n.p, near.q.c) < near.q.r + 0.03 * S)
      .sort((x, y) => dist(x.p, near.q.c) - dist(y.p, near.q.c))[0];
    return on && apartAll(on, g) ? on : null;
  };
  // Точка стоит на одной линии, без пересечения: проекция идёт к ней же.
  const lone = (g, h, p) => {
    if (h.kind !== 'line') return null;
    const e = dist(g.a, p) < dist(g.b, p) ? g.a : g.b;
    const q = points.filter((c) => c.full && !c.soft && dist(c.c, e) < c.r + 0.04 * S && Math.abs(offLine(h.L, c.c)) < c.r + 0.015 * S)[0];
    if (!q || dist(q.c, p) > 0.06 * S || nodes.some((n) => n.members.has(h) && dist(n.p, q.c) < 0.04 * S && [...n.members].some((m) => m !== h && m.kind !== 'dash'))) return null;
    const t = along(h.L, q.c);
    return [h.L.c[0] + h.L.u[0] * t, h.L.c[1] + h.L.u[1] * t];
  };
  // Две линии начаты из одного места у оси: на оси у них одна точка.
  const together = (n, f) => {
    const [A, g] = f.g.axis ? [f.g, f.h] : [f.h, f.g];
    if (!A.axis || g.kind !== 'line' || g.axis || !n.members.has(A)) return false;
    const near = (h, p) => (dist(h.a, p) < dist(h.b, p) ? h.a : h.b);
    const e = near(g, f.p);
    const pen = (h, p) => [h.P[0], h.P[h.P.length - 1]].reduce((m, q) => (dist(q, p) < dist(m, p) ? q : m)); // где встало перо
    return dist(e, f.p) < 0.1 * S && [...n.members].some((h) => h !== g && h.kind === 'line' && !h.axis
      && Math.min(dist(near(h, n.p), e), dist(pen(h, n.p), pen(g, f.p))) < 0.035 * S);
  };
  // Проекции стоят тесно: к пересечению линий идёт ближайшая из них.
  const nearest = (g, n) => [...n.members].filter((m) => !m.axis && m.kind !== 'dash').length < 2
    || !geos.some((h) => h !== g && h.close && angleBetween(h.L.ang, g.L.ang) < 30 * DEG && Math.abs(along(h.L, n.p)) < 0.55 * h.L.len
      && Math.abs(offLine(h.L, n.p)) < Math.abs(offLine(g.L, n.p)));
  const apartAll = (n, g) => [...n.members].every((m) => m === g || m.par === g.par || apart(m, g, n.p));
  for (const f of found) {
    // Кривая и прямая уже сошлись в общей точке рядом: второй раз не считаем.
    if (nodes.some((n) => n.members.has(f.g) && n.members.has(f.h) && dist(n.p, f.p) < 0.05 * S)) continue;
    // Те же две прямые в обводке другим штрихом: точка у них та же.
    const twin = f.g.kind !== 'curve' && f.h.kind !== 'curve' && nodes.find((n) => straightIn(n, f.g.par) && straightIn(n, f.h.par) && dist(n.p, f.p) < 0.08 * S);
    if (twin) {
      twin.members.add(f.g).add(f.h);
      continue;
    }
    // Проекция идёт к нарисованной точке: ведём её туда, где точка и стоит.
    const dashed = f.g.kind === 'dash' ? f.g : f.h.kind === 'dash' ? f.h : null;
    const other = dashed === f.g ? f.h : f.g;
    if (dashed && !other.axis && other.kind !== 'dash') {
      const goal = marked(dashed, f.p);
      if (goal && dist(goal.p, f.p) < 0.08 * S) {
        goal.members.add(dashed);
        dashed.aimed = true; // место точки важнее, чем ровность штрихов
        continue;
      }
      const spot = !goal && lone(dashed, other, f.p);
      if (spot) {
        const at = nodes.find((n) => n.members.has(other) && dist(n.p, spot) < 0.02 * S && [...n.members].every((m) => m === other || m.kind === 'dash'));
        if (at) at.members.add(dashed);
        else nodes.push({ p: spot, members: new Set([dashed, other]), ends: new Map() });
        dashed.aimed = true;
        continue;
      }
    }
    // Пунктир кончается у точки приблизительно: его концу запас больше.
    const dash = [f.g, f.h].some((g) => g.kind === 'dash' && endAt(g, f.p, 0.08 * S));
    // Концы двух звеньев сошлись — излом: он стоит в точке, а не рядом.
    const kink = [f.g, f.h].every((g) => g.kind === 'line' && !g.axis && endAt(g, f.p, 0.05 * S));
    let best = null;
    for (const n of nodes) {
      const d = dist(n.p, f.p);
      if (dashed?.close && !nearest(dashed, n)) continue;
      const joint = together(n, f);
      if (d <= (dash ? 0.055 : kink ? 0.045 : joint ? 0.09 : T.node) * S && (!best || d < best.d) && fits(n, f.g, joint) && fits(n, f.h, joint)) best = { n, d, joint };
    }
    const n = best ? best.n : { p: f.p, members: new Set(), ends: new Map() };
    if (!best) nodes.push(n);
    n.members.add(f.g);
    n.members.add(f.h);
    if (best?.joint) (n.start ||= new Set()).add(f.g.axis ? f.h : f.g);
  }
  // Вторая проекция пары кончается там же, где первая.
  for (const g of geos) {
    if (!g.mate || !geos.includes(g.mate)) continue;
    const far = (p) => Math.min(dist(p, g.a), dist(p, g.b));
    const at = nodes.filter((n) => n.members.has(g.mate) && [...n.members].some((m) => !m.axis && m.kind !== 'dash') && Math.abs(offLine(g.L, n.p)) < 0.05 * S)
      .sort((p, q) => far(p.p) - far(q.p))[0];
    if (at && apartAll(at, g)) at.members.add(g);
  }
  gather(nodes, points, geos, S, apart);
  // Излом: в этой точке начинается следующее звено.
  const turn = (n, g) => g.kind === 'line' && !g.axis && [...n.members].some((m) => m !== g && m.kind === 'line' && !m.axis && endAt(m, n.p, 0.03 * S));
  for (const n of nodes) {
    n.axis = [...n.members].some((g) => g.axis);
    for (const g of n.members) {
      // Лишний хвостик за осью обрезаем, за другой линией — только совсем малый.
      const over = [...n.members].some((m) => m !== g && m.axis) ? T.touch : g.kind === 'dash' ? 0.05 : turn(n, g) ? 0.045 : 0.022;
      // Крутой хвостик длинный, но за ось выходит чуть-чуть.
      const A = [...n.members].find((m) => m !== g && m.axis);
      const past = (q) => A && g.kind === 'line' && dist(q, n.p) < 0.1 * S && Math.abs(offLine(A.L, q)) < 0.05 * S && (A.axis === 'v' ? q[0] < n.p[0] : q[1] > n.p[1]) && Math.abs(offLine(A.L, q)) < (A.axis === 'v' ? 0.05 : 0.03) * S;
      const e = endAt(g, n.p, 1);
      const end = endAt(g, n.p, Infinity);
      const q = end === 'a' ? g.a : g.b;
      const other = end === 'a' ? g.b : g.a;
      const outside = dist(n.p, other) > dist(q, other);
      if (e || n.start?.has(g) || dist(n.p, q) <= (outside ? 1.35 * (reach(g) + tail(g, end === 'a' ? g.a : g.b)) : over * S) || past(q)) n.ends.set(g, end);
    }
  }
  return nodes;
}

// Человек поставил точку — значит, линии рядом сходятся именно в ней, даже если
// рука провела их чуть мимо: собираем в один узел и линии, и пунктиры.
function gather(nodes, points, geos, S, apart) {
  const toPath = (P, p) => Math.min(...P.slice(1).map((q, i) => {
    const a = P[i];
    const L = [q[0] - a[0], q[1] - a[1]];
    const t = clamp(((p[0] - a[0]) * L[0] + (p[1] - a[1]) * L[1]) / (L[0] ** 2 + L[1] ** 2 || 1), 0, 1);
    return dist(p, [a[0] + L[0] * t, a[1] + L[1] * t]);
  }));
  // Рука вела линию дугой: ровная прошла мимо точки, а сам рисунок — через неё.
  const gapTo = (g, p) => {
    const d = toPath([g.ext[0], ...resample(g.ext, 60)], p);
    return g.kind === 'line' && d < 0.1 * S ? Math.min(d, toPath(g.P, p) + 0.01 * S) : d;
  };
  const offAxis = (q) => !geos.some((g) => g.axis && Math.abs(offLine(g.L, q.c)) < q.r + 0.03 * S);
  const sure = points.filter((q) => !q.soft && offAxis(q));
  // Излом обводки, к которому приходит проекция, — такая же точка.
  const lines = geos.filter((g) => g.kind === 'line' && !g.axis && !g.fixed);
  lines.forEach((g, i) => lines.slice(i + 1).forEach((h) => {
    if (h.color !== g.color || (!g.onto && !h.onto) || angleBetween(g.L.ang, h.L.ang) < 12 * DEG) return;
    const [e, f] = [g.a, g.b].flatMap((p) => [h.a, h.b].map((z) => [p, z])).sort((p, q) => dist(...p) - dist(...q))[0];
    const q = { c: mid(e, f), r: 0.008 * S, full: true };
    if (dist(e, f) < 0.03 * S && offAxis(q) && !points.some((p) => dist(p.c, q.c) < 0.1 * S) && geos.some((d) => d.kind === 'dash' && endAt(d, q.c, 0.05 * S))) sure.push(q);
  }));
  // Угол двух проекций без точки: там её и не отметили.
  const legs = geos.filter((g) => g.kind === 'dash' && !g.close && !g.mate);
  const level = (g) => (angleBetween(g.L.ang, 0) < 12 * DEG ? 'h' : angleBetween(g.L.ang, Math.PI / 2) < 12 * DEG ? 'v' : null);
  const [V, H] = geos;
  for (const g of legs.filter((d) => level(d) === 'h')) {
    for (const h of legs.filter((d) => level(d) === 'v' && d.color === g.color)) {
      const e = Math.abs(offLine(V.L, g.a)) > Math.abs(offLine(V.L, g.b)) ? g.a : g.b;
      const f = Math.abs(offLine(H.L, h.a)) > Math.abs(offLine(H.L, h.b)) ? h.a : h.b;
      const q = { c: [f[0], e[1]], r: 0.008 * S, full: true, corner: [g, h] };
      if (dist(e, f) < 0.07 * S && offAxis(q) && !points.concat(sure).some((p) => dist(p.c, q.c) < 0.1 * S)) sure.push(q);
    }
  }
  // Рядом с углом пересеклись две линии, и своей проекции у них нет: угол
  // стоит на этом пересечении.
  const corners = sure.filter((q) => q.corner);
  for (const q of corners) {
    const n = nodes.filter((m) => dist(m.p, q.c) < CORNER * S && offAxis({ c: m.p, r: 0 }) && [...m.members].filter((g) => !g.axis && g.kind !== 'dash').length > 1)
      .sort((x, y) => dist(x.p, q.c) - dist(y.p, q.c))[0];
    if (n && !points.some((p) => dist(p.c, n.p) < 0.05 * S) && corners.every((o) => o === q || dist(o.c, n.p) > dist(q.c, n.p) + 0.03 * S)) q.at = n;
  }
  for (const q of corners) if (q.at) q.c = q.at.p.slice();
  // Проекция упёрлась в прямую, идущую вдоль другой оси (уровень цены): на ней
  // отмечают только пересечение, значит, она от ближайшего.
  const rails = geos.filter((g) => g.kind === 'line' && !g.axis && level(g));
  for (const g of legs.filter(level)) {
    if (corners.some((q) => q.corner.includes(g))) continue;
    const A = level(g) === 'v' ? H : V;
    const e = Math.abs(offLine(A.L, g.a)) > Math.abs(offLine(A.L, g.b)) ? g.a : g.b;
    if (!offAxis({ c: e, r: 0 }) || points.some((p) => dist(p.c, e) < 0.1 * S)) continue;
    const rail = rails.find((h) => level(h) !== level(g) && endAt(h, e, Infinity) && Math.abs(offLine(h.L, e)) < 0.035 * S && Math.abs(along(h.L, e)) < h.L.len / 2);
    if (!rail) continue;
    const at = nodes.filter((m) => m.members.has(rail) && [...m.members].some((h) => h !== rail && !h.axis && h.kind !== 'dash') && dist(m.p, e) < 0.1 * S).sort((x, y) => dist(x.p, e) - dist(y.p, e))[0];
    if (!at || dist(at.p, e) < 0.02 * S || points.concat(sure).some((p) => dist(p.c, at.p) < 0.03 * S)
      || legs.some((h) => h !== g && level(h) === level(g) && Math.abs(offLine(h.L, at.p)) < Math.abs(offLine(g.L, at.p)))) continue;
    sure.push({ c: at.p.slice(), r: 0.008 * S, full: true, corner: [g], sure: true });
  }
  const both = (n, g, h) => n.members.has(g) && n.members.has(h);
  const straight = (g, h) => h.kind !== 'curve' && g.kind !== 'curve';
  // Угол меряем по всей линии: у самой точки рука могла вильнуть.
  const aside = (g, h, c) => apart(g, h, c) || (straight(g, h) && angleBetween(g.L.ang, h.L.ang) > 6 * DEG);
  const spots = sure.map((q) => {
    const alone = Math.min(...sure.filter((o) => o !== q && o.full).map((o) => dist(o.c, q.c)), Infinity);
    // Две точки почти рядом: что к какой относится, решают сами пересечения.
    const close = Math.min(...sure.filter((o) => o !== q).map((o) => dist(o.c, q.c)), Infinity);
    return { q, c: q.c, close, lim: q.sure ? 0.02 * S : q.full && alone < 0.1 * S ? 0 : Math.min(q.r + GATHER * S, 0.42 * alone), team: [] };
  });
  // Сначала те, кто прошёл ближе всего к своей точке.
  const near = spots.flatMap((t) => geos.filter((g) => !g.axis && g.kind !== 'dash').map((g) => ({ t, g, d: gapTo(g, t.c) }))).filter((o) => o.d < o.t.lim)
    // При касании точка стоит на прямой, а кривая подойдёт к ней потом.
    .sort((a, b) => a.d + (a.g.kind === 'curve' ? 0.02 * S : 0) - b.d - (b.g.kind === 'curve' ? 0.02 * S : 0));
  for (const { t, g, d } of near) {
    // Пустой кружок — конец линии: соседние линии к нему не относятся.
    if (!t.q.full && !endAt(g, t.c, t.lim)) continue;
    // Две линии уже держат точку: третья должна пройти совсем рядом.
    if (t.team.length > 1 && d > 0.028 * S) continue;
    const ok = t.team.every((h) => {
      if (h.par && h.par === g.par && straight(g, h)) return true;
      if (!aside(g, h, t.c)) return !straight(g, h) && t.q.full; // касание: точка общая, а наклон один
      // Эти две уже сошлись в другом месте: вторая общая точка их сольёт.
      if (spots.some((o) => o !== t && o.team.includes(g) && o.team.includes(h))) return !straight(g, h) && d < 0.012 * S;
      return !straight(g, h) || !nodes.some((n) => both(n, g, h) && dist(n.p, t.c) > t.lim + 0.05 * S
        && ([...n.members].some((m) => m !== g && m !== h && m.kind !== 'dash') || dist(n.p, t.c) > 0.25 * S));
    });
    if (ok) t.team.push(g);
  }
  for (const { q, c, close, lim, team } of spots) {
    if (!team.length) continue;
    const dashes = geos.filter((g) => g.kind === 'dash' && !g.mate && !g.close && (q.corner?.includes(g) || endAt(g, c, Math.min(q.r + 0.055 * S, 0.45 * close))) && team.every((h) => apart(g, h, c)));
    if (team.length + dashes.length < 2) continue;
    const all = new Set([...team, ...dashes]);
    for (let i = nodes.length - 1; i >= 0; i--) {
      const n = nodes[i];
      if ([...n.members].some((m) => m.axis)) continue;
      const pair = [...n.members].every((m) => team.includes(m) && m.kind !== 'curve');
      if (!pair && dist(n.p, c) > lim + 0.06 * S) continue;
      const mine = [...n.members].filter((m) => all.has(m));
      if (mine.length < 2) continue;
      // Кто пришёл в эту встречу ещё, остаётся при ближайшей из линий.
      const rest = [...n.members].filter((m) => !all.has(m));
      if (rest.length && dist(n.p, c) < 0.02 * S) rest.forEach((m) => all.add(m));
      else if (rest.length) {
        mine.slice(1).forEach((m) => n.members.delete(m));
        continue;
      }
      nodes.splice(i, 1);
    }
    // Линия и её проекция сошлись в точке: у оси они уже порознь, иначе вторая
    // общая точка прижала бы к оси всё, что проходит через первую.
    for (const n of nodes.slice()) {
      const A = [...n.members].find((m) => m.axis);
      if (!A || !dashes.some((d) => n.members.has(d))) continue;
      for (const g of team) {
        if (g.kind !== 'line' || !n.members.has(g)) continue;
        n.members.delete(g);
        const t = cross(g.L.a, g.L.b, A.a, A.b);
        nodes.push({ p: t ? [A.a[0] + (A.b[0] - A.a[0]) * t[1], A.a[1] + (A.b[1] - A.a[1]) * t[1]] : n.p.slice(), members: new Set([A, g]), ends: new Map() });
      }
    }
    for (const g of dashes) g.aimed = true;
    nodes.push({ p: c, members: all, ends: new Map() });
  }
}
const CORNER = 0.11;
const GATHER = 0.045; // дальше от точки линия к ней уже не относится

// ---------- 4. Общая подгонка прямых ----------

// Прямая: y = m·(x − r) + c (полога́я) или x = m·(y − r) + c (крутая).
// Ровные по осям и чужие (fixed) прямые наклон не меняют.
function makePar(g, snap) {
  const steep = Math.abs(g.L.u[1]) > Math.abs(g.L.u[0]);
  const [i, j] = steep ? [1, 0] : [0, 1];
  const m = snap ? 0 : g.L.u[j] / g.L.u[i];
  return { steep, i, j, m, m0: m, c: g.L.c[j], c0: g.L.c[j], r: g.L.c[i], cos: 1 / Math.hypot(1, m), freeM: !snap && !g.fixed, freeC: !g.fixed, L: g.L };
}

const parPoint = (q, v) => (q.steep ? [q.m * (v - q.r) + q.c, v] : [v, q.m * (v - q.r) + q.c]);

// Проекция точки на прямую.
function project(q, p) {
  const v = (p[q.i] - q.r + q.m * (p[q.j] - q.c)) / (1 + q.m * q.m) + q.r;
  return parPoint(q, v);
}

const W_NODE = 40; // точность прохождения через узел
const W_STAY = 0.6; // узел держится своего места на рисунке

function solve(pars, nodes, pairs) {
  let n = 0;
  for (const q of pars) {
    q.km = q.freeM ? n++ : -1;
    q.kc = q.freeC ? n++ : -1;
  }
  for (const nd of nodes) nd.q = nd.p.slice();
  for (let iter = 0; iter < 7; iter++) {
    const A = Array.from({ length: n }, () => new Float64Array(n));
    const b = new Float64Array(n);
    const push = (terms, r, w) => {
      for (const [k, d] of terms) {
        b[k] -= w * w * d * r;
        for (const [l, e] of terms) A[k][l] += w * w * d * e;
      }
    };
    const terms = (q, x) => {
      const t = [];
      if (q.km >= 0) t.push([q.km, -(x - q.r)]);
      if (q.kc >= 0) t.push([q.kc, -1]);
      return t;
    };
    for (const q of pars) {
      for (const { P, w } of q.data) {
        const ww = (w * q.cos) / Math.sqrt(P.length);
        for (const p of P) push(terms(q, p[q.i]), p[q.j] - q.m * (p[q.i] - q.r) - q.c, ww);
      }
    }
    for (const [q, h, len] of pairs) push([[q.km, len], [h.km, -len]], (q.m - h.m) * len, W_NODE);
    // Узлы друг от друга не зависят: исключаем каждый и решаем только прямые.
    for (const nd of nodes) {
      const C = [W_STAY ** 2, 0, W_STAY ** 2];
      const e = [W_STAY ** 2 * (nd.p[0] - nd.q[0]), W_STAY ** 2 * (nd.p[1] - nd.q[1])];
      const rows = new Map();
      for (const q of nd.pars) {
        const r = nd.q[q.j] - q.m * (nd.q[q.i] - q.r) - q.c;
        const w = W_NODE * q.cos;
        const d = [0, 0];
        d[q.j] = 1;
        d[q.i] = -q.m;
        const t = terms(q, nd.q[q.i]);
        push(t, r, w);
        C[0] += w * w * d[0] * d[0];
        C[1] += w * w * d[0] * d[1];
        C[2] += w * w * d[1] * d[1];
        e[0] -= w * w * d[0] * r;
        e[1] -= w * w * d[1] * r;
        for (const [k, g] of t) rows.set(k, [w * w * g * d[0], w * w * g * d[1]]);
      }
      const det = C[0] * C[2] - C[1] * C[1];
      const inv = [C[2] / det, -C[1] / det, C[0] / det];
      nd.back = { inv, e, rows };
      for (const [k, u] of rows) {
        const x = u[0] * inv[0] + u[1] * inv[1];
        const y = u[0] * inv[1] + u[1] * inv[2];
        b[k] -= x * e[0] + y * e[1];
        for (const [l, v] of rows) A[k][l] -= x * v[0] + y * v[1];
      }
    }
    const step = gauss(A, b);
    if (!step) return false;
    let move = 0;
    for (const nd of nodes) {
      const { inv, e, rows } = nd.back;
      let [x, y] = e;
      for (const [k, u] of rows) {
        x -= u[0] * step[k];
        y -= u[1] * step[k];
      }
      const dx = inv[0] * x + inv[1] * y;
      const dy = inv[1] * x + inv[2] * y;
      nd.q[0] += dx;
      nd.q[1] += dy;
      move = Math.max(move, Math.abs(dx), Math.abs(dy));
    }
    for (const q of pars) {
      if (q.km >= 0) q.m += step[q.km];
      if (q.kc >= 0) q.c += step[q.kc];
      q.cos = 1 / Math.hypot(1, q.m);
    }
    if (!Number.isFinite(move)) return false;
    if (move < 0.005) break;
  }
  return true;
}

function gauss(A, b) {
  const n = b.length;
  for (let k = 0; k < n; k++) A[k][k] += 1e-9;
  for (let k = 0; k < n; k++) {
    let p = k;
    for (let i = k + 1; i < n; i++) if (Math.abs(A[i][k]) > Math.abs(A[p][k])) p = i;
    if (Math.abs(A[p][k]) < 1e-14) return null;
    [A[k], A[p]] = [A[p], A[k]];
    [b[k], b[p]] = [b[p], b[k]];
    for (let i = k + 1; i < n; i++) {
      const f = A[i][k] / A[k][k];
      if (!f) continue;
      for (let j = k; j < n; j++) A[i][j] -= f * A[k][j];
      b[i] -= f * b[k];
    }
  }
  const x = new Float64Array(n);
  for (let k = n - 1; k >= 0; k--) {
    let v = b[k];
    for (let j = k + 1; j < n; j++) v -= A[k][j] * x[j];
    x[k] = v / A[k][k];
  }
  return x;
}

// Линия g на самом деле не проходит через общую точку в p: у неё там своя
// встреча — с осью или с одной из линий, а не со всеми сразу.
function release(nodes, { g, p }, S) {
  const nd = nodes.find((n) => n.members.has(g) && n.members.size > 2 && dist(n.p, p) < 0.03 * S);
  if (!nd) return;
  const rest = [...nd.members].filter((m) => m !== g && m.par !== g.par);
  const other = rest.find((m) => m.axis) || rest.find((m) => m.kind === 'line') || rest[0];
  const end = nd.ends.get(g);
  nd.members.delete(g);
  nd.ends.delete(g);
  const t = along(g.L, nd.p);
  const own = { p: [g.L.c[0] + g.L.u[0] * t, g.L.c[1] + g.L.u[1] * t], members: new Set([g, other]), ends: new Map(), axis: !!other.axis };
  if (end) own.ends.set(g, end);
  if (nd.ends.has(other)) own.ends.set(other, nd.ends.get(other));
  nodes.push(own);
}

// Ложная встреча трёх линий тянет хорошую прямую прочь от рисунка. Ищем, какую
// линию из какой точки отпустить, чтобы все остались на месте. Что не помогло,
// отпускать незачем: такую линию вызвавший уберёт сам.
function relax(lines, pars, nodes, pairs, strain, freed, S) {
  const start = pars.map((q) => [q.m0, q.c0]);
  const copy = () => nodes.map((n) => ({ ...n, members: new Set(n.members), ends: new Map(n.ends) }));
  const attempt = (free) => {
    const all = copy();
    release(all, free, S);
    for (const n of all) n.pars = [...new Set([...n.members].filter((g) => g.par).map((g) => g.par))];
    pars.forEach((q, i) => {
      [q.m, q.c] = start[i];
      q.cos = 1 / Math.hypot(1, q.m);
    });
    return solve(pars, all, pairs) ? all : null;
  };
  const cost = () => lines.reduce((v, g) => v + Math.max(0, strain(g) - 0.7) ** 2, 0);
  for (let step = 0; step < 4; step++) {
    const off = new Set(lines.filter((g) => strain(g) > 1).map((g) => g.par));
    if (!off.size) return nodes;
    const now = cost();
    let best = null;
    for (const nd of nodes) {
      if (nd.pars.length < 3) continue;
      for (const g of nd.members) {
        if (g.axis || g.fixed || g.kind === 'curve' || !g.par) continue;
        const all = attempt({ g, p: nd.p });
        const c = all && cost();
        if (all && (!best || c < best.c)) best = { c, free: { g, p: nd.p } };
      }
    }
    const good = best && best.c < 0.5 * now;
    const all = good ? attempt(best.free) : null;
    if (!all) {
      pars.forEach((q, i) => {
        [q.m, q.c] = start[i];
        q.cos = 1 / Math.hypot(1, q.m);
      });
      return solve(pars, nodes, pairs) ? nodes : null;
    }
    freed.push(best.free);
    nodes = all;
  }
  return nodes;
}

// ---------- 5. Кривые ----------

// Гладкая кривая рядом с рисунком и точно через узлы. Сначала пробуем
// параболу, потом многочлен по длине — самой низкой степени, какой хватает.
function smoothCurve(g, nodes, S) {
  // Где кривая просто пересекает ось, точного места нет: дрогнувшая рука не
  // должна ломать параболу. Конец кривой и точка с линией место держат.
  const free = nodes.filter((nd) => nd.members.has(g) && !nd.ends.get(g) && [...nd.members].every((m) => m === g || m.axis));
  const Q = resample(g.P, 60);
  const close = (out) => (out && out.every((p) => Q.some((q) => dist(p, q) < 0.1 * S)) ? out : null);
  // Много встреч подряд гнут кривую волной: тогда держим только её концы.
  const ends = nodes.filter((nd) => nd.members.has(g) && nd.ends.get(g));
  return close(fitCurve(g, nodes, S)) || (free.length ? close(fitCurve(g, nodes.filter((nd) => !free.includes(nd)), S)) : null) || (ends.length > 1 ? close(fitCurve(g, ends, S)) : null);
}

function fitCurve(g, nodes, S) {
  const P = resample(g.P, 64);
  let pins = [];
  let t0 = -1;
  let t1 = 1;
  for (const nd of nodes) {
    if (!nd.members.has(g)) continue;
    const end = nd.ends.get(g);
    let k = 0;
    for (let i = 1; i < P.length; i++) if (dist(P[i], nd.p) < dist(P[k], nd.p)) k = i;
    const t = (2 * k) / (P.length - 1) - 1;
    pins.push({ t, p: nd.q, axis: nd.axis });
    if (end === 'a') t0 = t;
    if (end === 'b') t1 = t;
  }
  // На одном конце две встречи рядом (ось и чужая прямая): держимся за ось.
  for (const t of [t0, t1]) {
    const here = pins.filter((q) => q.t === t);
    const keep = here.find((q) => q.axis) || here[0];
    pins = pins.filter((q) => q.t !== t || q === keep);
  }
  // Узлы чуть сдвинулись вместе с осями и прямыми: ведём за ними весь рисунок
  // плавно, иначе у каждого узла получилась бы волна.
  pins.sort((a, b) => a.t - b.t);
  const at = (t) => P[Math.round(((t + 1) / 2) * (P.length - 1))];
  const shift = pins.map((q) => [q.p[0] - at(q.t)[0], q.p[1] - at(q.t)[1]]);
  const Q = P.map((p, i) => {
    if (!pins.length) return p;
    const t = (2 * i) / (P.length - 1) - 1;
    let k = 0;
    while (k < pins.length && pins[k].t < t) k++;
    const a = shift[Math.max(0, k - 1)];
    const b = shift[Math.min(pins.length - 1, k)];
    const span = k > 0 && k < pins.length ? pins[k].t - pins[k - 1].t : 0;
    const f = span ? (t - pins[k - 1].t) / span : 0;
    return [p[0] + a[0] + (b[0] - a[0]) * f, p[1] + a[1] + (b[1] - a[1]) * f];
  });
  // Лишний перегиб хуже, чем рисунок от руки. Убывающая кривая и ровной только
  // убывает: многочлен любит загнуть её конец обратно.
  const fits = (out) => (out && bends(out) <= bends(P) && [0, 1].every((k) => turnsBack(out, k) < Math.max(0.003 * S, 1.2 * turnsBack(P, k))) ? out : null);
  return fits(parabola(Q, pins, t0, t1, S)) || fits(hyperbola(Q, pins, t0, t1, S)) || fits(polynomial(Q, pins, t0, t1, S, 0.035)) || fits(softened(Q, t0, t1, S));
}

// Касание рука рисует то просветом, то двумя пересечениями рядом. Если кривая
// всё время по одну сторону от прямой и лишь задевает её, подводим её так,
// чтобы она коснулась прямой: в отмеченной точке или в самом близком месте.
function touchLines(g, live, nodes, points, S) {
  for (const h of live) {
    if (h.kind !== 'line' || h.axis || !h.par || h.onto) continue;
    const [A, B] = [project(h.par, h.a), project(h.par, h.b)];
    const len = dist(A, B);
    if (len < 0.25 * S) continue;
    const u = [(B[0] - A[0]) / len, (B[1] - A[1]) / len];
    const Q = resample(g.smooth, 160);
    const T2 = Q.map((p) => {
      const [x, y] = [p[0] - A[0], p[1] - A[1]];
      return [x * u[0] + y * u[1], y * u[0] - x * u[1]];
    });
    const far = T2.reduce((m, q) => (Math.abs(q[1]) > Math.abs(m[1]) ? q : m));
    const side = Math.sign(far[1]);
    // Самое близкое (или самое заступившее) место, считая от своей стороны.
    let k = 0;
    T2.forEach((q, i) => { if (side * q[1] < side * T2[k][1]) k = i; });
    const mark = points.filter((q) => !q.soft && q.full).map((q) => {
      const [x, y] = [q.c[0] - A[0], q.c[1] - A[1]];
      return { t: x * u[0] + y * u[1], off: Math.abs(y * u[0] - x * u[1]), d: Math.min(...Q.map((p) => dist(p, q.c))) };
    }).filter((q) => q.off < 0.05 * S && q.d < 0.06 * S && Math.abs(q.t - T2[k][0]) < 0.2 * S).sort((p, q) => Math.abs(p.t - T2[k][0]) - Math.abs(q.t - T2[k][0]))[0];
    const deep = side * T2[k][1];
    if (deep > (mark ? 0.045 : 0.012) * S || deep < (mark ? -0.045 : -0.02) * S) continue;
    const t0 = mark ? mark.t : T2[k][0];
    if (t0 < -0.02 * S || t0 > len + 0.02 * S) continue;
    let c = 0;
    T2.forEach((q, i) => { if (Math.abs(q[0] - t0) < Math.abs(T2[c][0] - t0)) c = i; });
    // Кривая идёт вдоль прямой вперёд и в обе стороны от места касания отходит.
    const room = (d) => {
      let i = c;
      while (i + d >= 0 && i + d < T2.length && (T2[i + d][0] - T2[i][0]) * d * Math.sign(T2[T2.length - 1][0] - T2[0][0]) > 0) i += d;
      return i;
    };
    const [lo, hi] = [room(-1), room(1)];
    if (c - lo < 12 || hi - c < 12 || Math.min(side * T2[lo][1], side * T2[hi][1]) < 0.04 * S) continue;
    // Другие узлы кривой должны остаться на месте.
    const pins = nodes.filter((nd) => nd.members.has(g) && !nd.members.has(h)).map((nd) => (nd.q[0] - A[0]) * u[0] + (nd.q[1] - A[1]) * u[1]);
    const reach = (i, d) => Math.min(Math.abs(T2[i][0] - t0), 0.4 * S, ...pins.filter((t) => (t - t0) * Math.sign(T2[i][0] - t0) > (mark ? 0.06 : 0.02) * S).map((t) => Math.abs(t - t0)));
    const [wl, wh] = [reach(lo), reach(hi)];
    if (Math.min(wl, wh) < 0.06 * S) continue;
    const sgn = Math.sign(T2[hi][0] - T2[lo][0]);
    const [p, q] = [T2[Math.max(lo, c - 3)], T2[Math.min(hi, c + 3)]];
    const b = (q[1] - p[1]) / (q[0] - p[0]);
    const a = T2[c][1];
    const out = T2.map((z, i) => {
      if (i < lo || i > hi) return Q[i];
      const x = z[0] - t0;
      const w = x * sgn < 0 ? wl : wh;
      if (Math.abs(x) >= w) return Q[i];
      const f = (1 - (x / w) ** 2) ** 2;
      // Заступить за прямую кривая не должна и рядом с касанием.
      const y = side * Math.max(0, side * (z[1] - (a + b * x) * f));
      return [A[0] + u[0] * z[0] - u[1] * y, A[1] + u[1] * z[0] + u[0] * y];
    });
    if (bends(out) > bends(Q) + 1) continue;
    g.smooth = resample(out, EVEN);
  }
}

// Крутая ветвь, переходящая в пологую (AFC, AVC), многочлену не даётся: просто
// снимаем дрожь, концы и общий ход остаются.
function softened(P, t0, t1, S) {
  const n = P.length - 1;
  let Q = P.map((p) => p.slice());
  for (let pass = 0; pass < 14; pass++) {
    const R = Q;
    Q = R.map((p, i) => (i && i < n ? [(R[i - 1][0] + 2 * p[0] + R[i + 1][0]) / 4, (R[i - 1][1] + 2 * p[1] + R[i + 1][1]) / 4] : p));
  }
  if (Q.some((q, i) => dist(q, P[i]) > 0.03 * S)) return null;
  const [i, j] = [t0, t1].map((t) => Math.round(((t + 1) / 2) * n));
  return j - i > 5 ? resample(Q.slice(i, j + 1), 73) : null;
}

// Насколько кривая возвращается назад по x (k = 0) или по y (k = 1).
function turnsBack(P, k) {
  const way = Math.sign(P[P.length - 1][k] - P[0][k]) || 1;
  let far = -Infinity;
  let back = 0;
  for (const p of P) {
    far = Math.max(far, p[k] * way);
    back = Math.max(back, far - p[k] * way);
  }
  return back;
}

// Круто вниз, потом полого (спрос с постоянной эластичностью, AFC, кривая
// безразличия): y = a + b / (x − x₀). Загнуться обратно она не может.
function hyperbola(P, pins, t0, t1, S) {
  if (Math.max(turnsBack(P, 0), turnsBack(P, 1)) > 0.012 * S) return null;
  const [x0, x1] = [P[0][0], P[P.length - 1][0]];
  const w = Math.abs(x1 - x0);
  const h = Math.abs(P[P.length - 1][1] - P[0][1]);
  if (Math.min(w, h) < 0.15 * S) return null;
  let best = null;
  for (const side of [-1, 1]) {
    for (const k of [0.01, 0.02, 0.035, 0.055, 0.08, 0.12, 0.17, 0.24, 0.34, 0.5, 0.75, 1.1]) {
      const pole = (side < 0 ? Math.min(x0, x1) : Math.max(x0, x1)) + side * k * w;
      const basis = (p) => [1, w / (p[0] - pole)];
      // Вес — по ширине кривой поперёк её хода: у крутой части малый сдвиг
      // вбок даёт большую ошибку по высоте.
      let b = null;
      let tilt = P.map(() => 1);
      for (let pass = 0; pass < 4; pass++) {
        const A = [new Float64Array(2), new Float64Array(2)];
        const r = new Float64Array(2);
        const add = (p, ww) => basis(p).forEach((v, i, all) => {
          r[i] += ww * v * p[1];
          all.forEach((u, j) => { A[i][j] += ww * v * u; });
        });
        P.forEach((p, i) => add(p, tilt[i]));
        for (const pin of pins) add(pin.p, 400);
        b = gauss(A, r);
        if (!b) break;
        tilt = P.map((p) => 1 / (1 + ((b[1] * w) / (p[0] - pole) ** 2) ** 2));
      }
      if (!b) continue;
      const f = (x) => b[0] + (b[1] * w) / (x - pole);
      const far = Math.max(...P.map((p, i) => Math.abs(f(p[0]) - p[1]) * Math.sqrt(tilt[i])));
      if (pins.some((q) => Math.abs(f(q.p[0]) - q.p[1]) * Math.sqrt(1 / (1 + ((b[1] * w) / (q.p[0] - pole) ** 2) ** 2)) > 0.006 * S)) continue;
      if (!best || far < best.far) best = { far, f, b, pole };
    }
  }
  if (!best || best.far > 0.018 * S) return null;
  // Свободный крутой конец держит высоту, а не x: иначе он уехал бы вверх.
  const end = (t, p) => {
    const pin = pins.find((q) => q.t === t);
    if (pin) return pin.p[0];
    const x = best.pole + (best.b[1] * w) / (p[1] - best.b[0]);
    return Math.abs(x - p[0]) < 0.03 * S && (x - best.pole) * (p[0] - best.pole) > 0 ? x : p[0];
  };
  const at = (t) => P[Math.round(((t + 1) / 2) * (P.length - 1))];
  const [xa, xb] = [end(t0, at(t0)), end(t1, at(t1))];
  const fine = Array.from({ length: 481 }, (_, i) => {
    const x = xa + ((xb - xa) * i) / 480;
    return [x, best.f(x)];
  });
  return resample(fine, 73);
}

// Сколько раз кривая меняет сторону изгиба.
function bends(P) {
  const Q = resample(P, 13);
  let n = 0;
  let sign = 0;
  for (let i = 1; i + 1 < Q.length; i++) {
    let d = Math.atan2(Q[i + 1][1] - Q[i][1], Q[i + 1][0] - Q[i][0]) - Math.atan2(Q[i][1] - Q[i - 1][1], Q[i][0] - Q[i - 1][0]);
    d = Math.atan2(Math.sin(d), Math.cos(d));
    if (Math.abs(d) < 5 * DEG) continue;
    if (sign && Math.sign(d) !== sign) n++;
    sign = Math.sign(d);
  }
  return n;
}

// Многочлен по длине кривой; limit — наибольший отход от рисунка.
function polynomial(P, pins, t0, t1, S, limit) {
  for (let deg = 3; deg <= 8; deg++) {
    const n = deg + 1;
    const basis = (t) => {
      const v = [1, t];
      for (let k = 2; k < n; k++) v.push(((2 * k - 1) * t * v[k - 1] - (k - 1) * v[k - 2]) / k);
      return v;
    };
    const X = leastSquares(P, pins, n, basis, 0);
    const Y = leastSquares(P, pins, n, basis, 1);
    if (!X || !Y) continue;
    const at = (t) => {
      const v = basis(t);
      let x = 0;
      let y = 0;
      for (let k = 0; k < n; k++) {
        x += X[k] * v[k];
        y += Y[k] * v[k];
      }
      return [x, y];
    };
    const Q = P.map((p, i) => at((2 * i) / (P.length - 1) - 1));
    let worst = 0;
    for (const p of P) worst = Math.max(worst, Math.min(...Q.map((q) => dist(p, q))));
    // У мелкой закорючки отход меряем её же размером: скобка «{» — не кривая.
    if (worst > Math.min((deg < 7 ? Math.min(limit, 0.018) : limit) * S, 0.07 * boxOf(P).ext)) continue;
    const m = 72;
    return Array.from({ length: m + 1 }, (_, i) => at(t0 + ((t1 - t0) * i) / m));
  }
  return null;
}

function leastSquares(P, pins, n, basis, axis) {
  const A = Array.from({ length: n }, () => new Float64Array(n));
  const b = new Float64Array(n);
  const add = (v, y, w) => {
    for (let k = 0; k < n; k++) {
      b[k] += w * v[k] * y;
      for (let l = 0; l < n; l++) A[k][l] += w * v[k] * v[l];
    }
  };
  P.forEach((p, i) => add(basis((2 * i) / (P.length - 1) - 1), p[axis], 1));
  for (const pin of pins) add(basis(pin.t), pin.p[axis], 4000);
  return gauss(A, b);
}

// Вершину человек ставит нарочно, ветви ведёт на глаз: сначала пробуем
// параболу с вершиной ровно там, где она нарисована.
function parabola(P, pins, t0, t1, S) {
  const free = fitParabola(P, pins, t0, t1, S, false);
  return fitParabola(P, pins, t0, t1, S, true, !!free) || free;
}

function fitParabola(P, pins, t0, t1, S, hold, sure) {
  const box = boxOf(P);
  const first = P[0];
  const last = P[P.length - 1];
  // Обе ветви должны быть видны, и кривая не возвращается назад по x.
  const dir = Math.sign(last[0] - first[0]);
  for (let i = 1; i < P.length; i++) if ((P[i][0] - P[i - 1][0]) * dir < -0.004 * S) return null;
  const h = box.y1 - box.y0;
  const armsUp = box.y1 - Math.max(first[1], last[1]) > 0.25 * h;
  const armsDown = Math.min(first[1], last[1]) - box.y0 > 0.25 * h;
  if (!armsUp && !armsDown) return null;
  const top = P.reduce((m, p) => ((armsUp ? p[1] > m[1] : p[1] < m[1]) ? p : m));
  const cx = hold ? top[0] : box.cx;
  const half = (box.x1 - box.x0) / 2 || 1;
  let w = P.map(() => 1);
  let k = null;
  for (let pass = 0; pass < 4; pass++) {
    const A = Array.from({ length: 3 }, () => new Float64Array(3));
    const b = new Float64Array(3);
    const add = (p, ww) => {
      const x = (p[0] - cx) / half;
      const v = [1, x, x * x];
      for (let i = 0; i < 3; i++) {
        b[i] += ww * v[i] * p[1];
        for (let j = 0; j < 3; j++) A[i][j] += ww * v[i] * v[j];
      }
    };
    P.forEach((p, i) => add(p, w[i]));
    for (const pin of pins) add(pin.p, 4000);
    if (hold) {
      // Вершина на месте: высота и нулевой наклон в ней почти жёсткие.
      add(top, 400);
      A[1][1] += 400;
    }
    k = gauss(A, b);
    if (!k) return null;
    w = P.map((p) => 1 / (1 + ((k[1] + (2 * k[2] * (p[0] - cx)) / half) / half) ** 2));
  }
  const f = (x) => k[0] + (k[1] * (x - cx)) / half + k[2] * ((x - cx) / half) ** 2;
  const far = Math.max(...P.map((p, i) => Math.abs(f(p[0]) - p[1]) * Math.sqrt(w[i])));
  // Что это парабола, уже видно без вершины — тогда ветвям прощаем больше.
  if (far > (sure ? 0.12 * h : Math.max(Math.min(0.022 * S, 0.12 * h), Math.min(0.065 * S, 0.075 * h)))) return null;
  for (const pin of pins) if (Math.abs(f(pin.p[0]) - pin.p[1]) > 0.004 * S) return null;
  const endX = (t, p) => {
    const pin = pins.find((q) => q.t === t);
    return pin ? pin.p[0] : p[0];
  };
  // Свободный конец ветви остаётся на своей высоте, а не на своём x: у крутой
  // ветви малый сдвиг вбок удлинил бы её вдвое.
  const mid = cx - (k[1] * half) / (2 * k[2] || 1e-9);
  const free = (p) => {
    const d = (p[1] - f(mid)) / k[2];
    return d > 0 ? mid + Math.sign(p[0] - mid) * half * Math.sqrt(d) : p[0];
  };
  const xa = t0 > -1 ? endX(t0, first) : endX(-1, [free(first)]);
  const xb = t1 < 1 ? endX(t1, last) : endX(1, [free(last)]);
  // Точки чаще там, где круче: шаг ровный по длине дуги.
  const fine = Array.from({ length: 241 }, (_, i) => {
    const x = xa + ((xb - xa) * i) / 240;
    return [x, f(x)];
  });
  return resample(fine, 73);
}

// ---------- Один график ----------

function neatOne(ax, strokes, fixed, paint) {
  const { S } = ax;
  const geos = [];
  const own = (g) => {
    if (!g.a) [g.a, g.b] = [g.L.a, g.L.b];
    geos.push(g);
    return g;
  };
  const V = own({ kind: 'line', axis: 'v', ...ax.V, a: ax.bottom, b: ax.top, fixed: ax.fixed });
  const H = own({ kind: 'line', axis: 'h', ...ax.H, a: ax.left, b: ax.right, fixed: ax.fixed });
  V.par = makePar(V, true);
  H.par = makePar(H, true);
  V.par.data = [{ P: resample(V.P, 24), w: 1 }];
  H.par.data = [{ P: resample(H.P, 24), w: 1 }];
  for (const s of new Set([...V.strokes, ...H.strokes])) s.used = true;

  const heads = [];
  // Остриё — там, где перо кончило ось: у выгнутой оси прямая проходит мимо.
  const penTip = (A, e, k) => {
    const p = A.P.reduce((m, q) => ((q[1] - m[1]) * k[1] + (q[0] - m[0]) * k[0] > 0 ? q : m));
    return dist(p, e) < 0.06 * S ? p : e;
  };
  const [top, right] = [penTip(ax.V, ax.top, [0, -1]), penTip(ax.H, ax.right, [1, 0])];
  if (!ax.fixed) {
    heads.push(...arrowHeadAt(strokes, top, [0, -1], S), ...arrowHeadAt(strokes, right, [1, 0], S));
    for (const s of heads) s.used = true;
    for (const [tip, u] of [[top, [0, -1]], [right, [1, 0]]]) {
      for (const s of wideHeadAt(strokes, tip, u, S)) {
        heads.push(s);
        s.used = true;
      }
    }
  }

  // Наконечник отдельным росчерком с петлёй: накрывает самый конец оси.
  if (!ax.fixed && !heads.length) {
    for (const [tip, k] of [[top, 0], [right, 1]]) {
      const [lo, hi] = k ? ['y0', 'y1'] : ['x0', 'x1'];
      const cap = strokes.find((s) => !s.used && s.box.ext < 0.14 * S && s.box.ext > 0.03 * S && s.len < 6 * s.box.ext
        && s.box[lo] < tip[k] - 0.008 * S && s.box[hi] > tip[k] + 0.008 * S
        && (k ? s.box.x1 > tip[0] - 0.01 * S && s.box.x0 < tip[0] + 0.02 * S && s.box.x1 < tip[0] + 0.09 * S : s.box.y0 < tip[1] + 0.01 * S && s.box.y1 > tip[1] - 0.02 * S && s.box.y0 > tip[1] - 0.09 * S));
      if (cap) {
        heads.push(cap);
        cap.used = true;
      }
    }
  }

  const points = findPoints(strokes, ax);
  for (const c of points) c.s.used = true;
  findHatch(strokes, ax);
  const shapes = findDashes(strokes, ax, points);
  for (const g of shapes) for (const s of g.strokes) s.used = true;
  const found = findShapes(strokes, ax, points);
  for (const g of shapes) for (const s of g.strokes) s.used = false;
  for (const f of fixed) if (ax.inside(...mid([f.x0, f.y0], [f.x1, f.y1]), 0.1 * S)) {
    const P = [[f.x0, f.y0], [f.x1, f.y1]];
    own({ kind: 'line', fixed: true, P, L: fitLine(P), strokes: [], color: f.color, size: f.size });
  }
  shapes.push(...found);

  const pars = [V.par, H.par];
  for (const g of geos) if (!g.par) pars.push((g.par = Object.assign(makePar(g, false), { data: [] })));
  const absorbed = [];
  // Линию обвели другим цветом: обводка ложится ровно на неё.
  const traces = (g, h, far = 0.035) => {
    if (h === g || h.kind === 'dash' || h.color === g.color || h.L.len < 0.9 * g.L.len) return false;
    // Обводят от того же начала: к концу рука уходит дальше.
    if (g.kind === 'line' && h.kind === 'line' && angleBetween(g.L.ang, h.L.ang) < (g.L.len < 0.2 * S ? 12 : 8) * DEG) {
      const off = [g.L.a, g.L.b].map((e) => Math.abs(offLine(h.L, e))).sort((p, q) => p - q);
      const on = [g.L.a, g.L.b].every((e) => Math.abs(along(h.L, e)) < h.L.len / 2 + 0.04 * S);
      if (on && off[0] < 0.026 * S && off[1] < 0.05 * S) return true;
    }
    const Q = resample(h.P, 80);
    const off = resample(g.P, 30).map((p) => Math.min(...Q.slice(1).map((q, i) => { const L = fitLine([Q[i], q]); const t = clamp(along(L, p), -L.len / 2, L.len / 2); return dist(p, [L.c[0] + L.u[0] * t, L.c[1] + L.u[1] * t]); })));
    return Math.max(...off) < far * S && off.reduce((m, v) => m + v, 0) / off.length < 0.02 * S;
  };
  for (const g of shapes) {
    const under = g.kind !== 'dash' && geos.concat(shapes.filter((h) => !geos.includes(h))).find((h) => h.kind === 'line' && traces(g, h));
    if (under && !under.onto && (under.axis ? g.color !== under.color : true)) {
      g.kind = 'line';
      g.onto = under;
    }
  }
  // Сначала сами линии, потом их обводка.
  shapes.sort((g, h) => !!g.onto - !!h.onto);
  for (const g of shapes) {
    if (g.onto?.par) {
      own(g).par = g.onto.par;
      continue;
    }
    if (g.kind === 'curve') {
      g.a = g.P[0];
      g.b = g.P[g.P.length - 1];
      own(g);
      continue;
    }
    // Обводка поверх уже найденной прямой: та же прямая со своими концами.
    const base = geos.find((h) => h.kind !== 'curve' && angleBetween(h.L.ang, g.L.ang) < 7 * DEG
      && Math.max(Math.abs(offLine(h.L, g.L.a)), Math.abs(offLine(h.L, g.L.b))) < 0.022 * S
      && along(h.L, g.L.c) > along(h.L, h.L.a) && along(h.L, g.L.c) < along(h.L, h.L.b)
      && (h.axis || h.color !== g.color || !shifted(h.L, g.L, S)));
    if (base && g.kind === 'line') {
      if (base.axis && !base.fixed && g.color === base.color) {
        absorbed.push(...g.strokes);
        continue;
      }
      own(g).par = base.par;
      continue;
    }
    own(g);
    // Сильно увело вбок: верх должен стоять на линии графика, и другой
    // проекции, проведённой ровнее, из той же точки быть не должно.
    const topOf = (h) => (h.L.a[1] < h.L.b[1] ? h.L.a : h.L.b);
    const leads = (d) => shapes.some((h) => h.kind !== 'dash' && !h.axis && resample(h.P, 40).some((p) => dist(p, topOf(d)) < 0.07 * S))
      && !shapes.some((h) => h !== d && h.kind === 'dash' && dist(topOf(h), topOf(d)) < 0.1 * S && angleBetween(h.L.ang, Math.PI / 2) < Math.min(20 * DEG, angleBetween(d.L.ang, Math.PI / 2)));
    const lim = g.kind === 'dash' ? T.flatDash : g.L.len < 0.25 * S ? 1.6 * T.flat : T.flat; // у короткого звена наклон случаен
    const tiltH = Math.min(angleBetween(g.L.ang, 0), angleBetween(g.L.ang, H.L.ang));
    const tiltV = Math.min(angleBetween(g.L.ang, Math.PI / 2), angleBetween(g.L.ang, V.L.ang));
    // Из самого угла идёт крутой луч, а не вторая ось поверх первой.
    const ray = g.kind === 'line' && Math.min(tiltH, tiltV) > 2.5 * DEG && Math.min(dist(g.a, [V.par.c, H.par.c]), dist(g.b, [V.par.c, H.par.c])) < 0.06 * S;
    // Пунктир, который кончается у оси Q, — проекция, даже если рука его увела.
    const foot = g.kind === 'dash' && tiltV < 20 * DEG && Math.min(Math.abs(offLine(H.L, g.L.a)), Math.abs(offLine(H.L, g.L.b))) < 0.08 * S
      && Math.min(Math.abs(offLine(V.L, g.L.a)), Math.abs(offLine(V.L, g.L.b))) > 0.1 * S && (tiltV < T.flatDash || leads(g));
    if (foot && leads(g)) g.lean = Math.sin(tiltV) * g.L.len; // насколько пунктир увело вбок
    // Короткую проекцию к оси P легко увести: пара штрихов ниже — и она косая.
    const side = g.kind === 'dash' && g.L.len < 0.15 * S && tiltH < 30 * DEG
      && Math.min(Math.abs(offLine(V.L, g.L.a)), Math.abs(offLine(V.L, g.L.b))) < 0.05 * S;
    g.par = makePar(g, side || foot || (!ray && Math.min(tiltH, tiltV) < lim));
    g.par.data = [{ P: resample(g.P, 24), w: g.kind !== 'dash' ? 1 : g.lean && tiltV > 6 * DEG ? 0.08 : g.close ? 0.7 : 0.35 }];
    pars.push(g.par);
  }
  for (const s of absorbed) s.used = true;

  // Подгоняем; прямую, которая при этом ушла далеко от рисунка, считаем
  // неузнанной, убираем и подгоняем остальное заново.
  let live = geos;
  // Пунктир из двух штрихов ровно вдоль оси: одним концом он уже у линии, а
  // другим смотрит на ось или на пересечение неподалёку.
  const reaches = (g) => {
    const up = angleBetween(g.L.ang, Math.PI / 2) < 8 * DEG;
    if (!up && angleBetween(g.L.ang, 0) > 8 * DEG) return false;
    if (g.L.len < 0.12 * S) return false;
    const k = up ? 1 : 0;
    const [lo, hi] = [Math.min(g.a[k], g.b[k]), Math.max(g.a[k], g.b[k])];
    const base = up ? H.L.c[1] - hi : lo - V.L.c[0];
    return base > -0.05 * S && base < 0.22 * S;
  };
  // Конец линии дорисовали отдельными штрихами до самой оси.
  const loose = strokes.filter((s) => !s.used && s.box.ext < 0.2 * S && !geos.some((g) => (g.strokes || []).includes(s)));
  for (const g of geos) {
    if (g.kind !== 'line' || g.axis || g.fixed || g.L.len < 0.2 * S) continue;
    for (const s of loose) {
      if (s.P.some((p) => Math.abs(offLine(g.L, p)) > 0.035 * S)) continue;
      const far = Math.max(...s.P.map((p) => Math.abs(along(g.L, p)))) - g.L.len / 2;
      const tip = s.P.reduce((m, p) => (Math.abs(along(g.L, p)) > Math.abs(along(g.L, m)) ? p : m));
      if (Math.min(Math.abs(offLine(V.L, tip)), Math.abs(offLine(H.L, tip))) > 0.05 * S) continue;
      if (far > 0.012 * S && far < 0.12 * S && s.P.some((p) => Math.min(dist(p, g.a), dist(p, g.b)) < 0.05 * S)) {
        const end = along(g.L, tip) * along(g.L, g.a) > 0 ? 'a' : 'b';
        g.trail = { ...g.trail, [end]: Math.max(g.trail?.[end] || 0, far) };
      }
    }
  }
  let nodes = [];
  // Насколько ровная линия ушла от рисунка, в долях допустимого.
  const firm = (g) => (g.kind === 'line' ? clamp(0.45 + g.L.spread / (0.015 * g.L.len), 0.45, 1) : 1); // ровно проведённую линию двигаем меньше
  const strain = (g) => Math.max(...resample(g.P, 12).map((p) => dist(p, project(g.par, p)))) / (0.05 * g.L.len + (g.kind !== 'dash' ? 0.025 : g.aimed ? 0.055 : 0.035) * S + 0.7 * (g.lean || 0)) / firm(g);
  const freed = [];
  for (let round = 0; round < 6; round++) {
    nodes = buildNodes(live, S, points);
    for (const free of freed) release(nodes, free, S);
    for (const nd of nodes) nd.pars = [...new Set([...nd.members].filter((g) => g.par).map((g) => g.par))];
    const met = (g) => nodes.filter((nd) => nd.members.has(g));
    const drop = new Set(live.filter((g) => {
      if (g.axis || g.fixed) return false;
      const n = met(g).length;
      if (g.kind === 'dash') {
        // Знаки «=» и «−» в записи рядом встречаются только друг с другом.
        const firm = nodes.filter((nd) => nd.members.has(g) && [...nd.members].some((m) => m.kind !== 'dash')).length;
        return firm < (g.pairOnly && !reaches(g) ? 2 : 1);
      }
      // Отрезок между точками ни с чем не пересекается, но это линия графика.
      return !n && g.L.len < T.loneLine * S && !points.some((q) => Math.min(dist(q.c, g.a), dist(q.c, g.b)) < q.r + 0.03 * S);
    }));
    const alive = new Map();
    for (const g of live) if (!drop.has(g)) for (const [s, k] of g.parts || []) alive.set(s, (alive.get(s) || new Set()).add(k));
    for (const g of live) if ((g.parts || []).some(([s]) => alive.get(s)?.size !== s.parts)) drop.add(g);
    if (!drop.size) {
      const used = [...new Set(live.filter((g) => g.par).map((g) => g.par))];
      const pairs = [];
      for (let i = 2; i < used.length; i++) {
        for (let j = i + 1; j < used.length; j++) {
          const [q, h] = [used[i], used[j]];
          if (!q.freeM || !h.freeM || q.steep !== h.steep || angleBetween(q.L.ang, h.L.ang) > T.parallel) continue;
          if (nodes.some((nd) => nd.pars.includes(q) && nd.pars.includes(h))) continue;
          pairs.push([q, h, Math.min(q.L.len, h.L.len) / 2]);
        }
      }
      if (!solve(used, nodes, pairs)) return null;
      nodes = relax(live.filter((g) => !g.axis && !g.fixed && g.kind !== 'curve'), used, nodes, pairs, strain, freed, S);
      if (!nodes) return null;
      for (const g of live) {
        if (g.axis || g.fixed) continue;
        if (g.kind === 'curve') {
          g.smooth = g.strokes[0].even || smoothCurve(g, nodes, S);
          if (!g.smooth) drop.add(g);
          continue;
        }
        if (strain(g) > 1) drop.add(g);
      }
    }
    if (!drop.size) break;
    live = live.filter((g) => !drop.has(g));
  }

  for (const g of live) if (g.kind === 'curve' && g.smooth && !g.strokes[0].even) touchLines(g, live, nodes, points, S);

  // Обводка кривой: тот же ход, только своим цветом.
  for (const g of live) {
    if (g.axis || g.fixed || g.kind === 'dash' || g.onto || g.strokes[0]?.even) continue;
    const h = live.find((k) => k.kind === 'curve' && k.smooth && !k.strokes[0].even && !k.over && traces(g, k));
    if (!h) continue;
    const Q = resample(h.smooth, 200);
    const at = (p) => Q.reduce((m, q, i) => (dist(q, p) < dist(Q[m], p) ? i : m), 0);
    const [i, j] = [at(g.a), at(g.b)];
    if (Math.abs(i - j) < 8) continue;
    g.over = h;
    g.kind = 'curve';
    g.smooth = resample(Q.slice(Math.min(i, j), Math.max(i, j) + 1), EVEN);
  }

  // Соседние звенья ломаной сходятся в изломе, даже если одно из них легло на
  // чужую прямую.
  const links = live.filter((g) => g.kind === 'line' && !g.axis && !g.fixed);
  const kinks = new Map();
  for (const g of links) {
    for (const h of links) {
      if (!g.onto || h === g || h.par === g.par || h.color !== g.color || (h.onto && links.indexOf(h) < links.indexOf(g))) continue;
      const [[k, e], [m, f]] = ['a', 'b'].flatMap((x) => ['a', 'b'].map((y) => [[x, g[x]], [y, h[y]]])).sort((p, q) => dist(p[0][1], p[1][1]) - dist(q[0][1], q[1][1]))[0];
      const c = cross(...[g, h].flatMap((z) => [project(z.par, z.a), project(z.par, z.b)]));
      if (!c || dist(e, f) > 0.05 * S) continue;
      const [a, b] = [project(g.par, g.a), project(g.par, g.b)];
      const q = [a[0] + (b[0] - a[0]) * c[0], a[1] + (b[1] - a[1]) * c[0]];
      if (dist(q, mid(e, f)) > 0.12 * S) continue;
      kinks.set(g, { ...kinks.get(g), [k]: q });
      kinks.set(h, { ...kinks.get(h), [m]: q });
    }
  }

  // Готовые элементы.
  const add = [];
  const r1 = (v) => Math.round(v * 10) / 10;
  const line = (g, a, b, extra) => add.push({
    kind: 'shape', shape: 'line', dash: false, color: g.color, size: r1(g.size),
    x0: r1(a[0]), y0: r1(a[1]), x1: r1(b[0]), y1: r1(b[1]), ...extra,
  });
  const endOf = (g, side) => {
    if (kinks.get(g)?.[side]) return kinks.get(g)[side];
    let best = null;
    const from = side === 'a' ? g.a : g.b;
    for (const nd of nodes) {
      if (nd.ends.get(g) !== side) continue;
      // Ось важнее всего; пунктир тянем к пересечению, а не к первой линии.
      const joint = g.kind === 'dash' && nd.pars.filter((q) => q !== g.par).length > 1;
      const d = dist(nd.p, from) - (nd.axis ? S : joint ? 0.08 * S : 0);
      if (!best || d < best.d) best = { nd, d };
    }
    // Линия начата у одной из тесных проекций: мимо соседней она проходит.
    if (g.kind === 'line' && best && !best.nd.axis) {
      const t = (p) => Math.abs(along(g.L, p));
      const out = nodes.filter((nd) => nd.ends.get(g) === side && t(nd.p) > t(best.nd.p) && [...nd.members].some((m) => m.close)).sort((p, q) => t(q.p) - t(p.p))[0];
      if (out) best = { nd: out };
    }
    if (g.kind === 'dash') return dashEnd(g, side, best ? project(g.par, best.nd.q) : project(g.par, from), best);
    return project(g.par, best ? best.nd.q : from);
  };
  const [ox, oy] = [V.par.c, H.par.c];
  // Проекция всегда идёт до конца: одним концом в ось, другим — в точку.
  const dashEnd = (g, side, p, best) => {
    const up = angleBetween(g.L.ang, Math.PI / 2) < T.flatDash || (g.par.steep && !g.par.freeM);
    if (!up && angleBetween(g.L.ang, 0) > T.flatDash) return p;
    const k = up ? 1 : 0;
    const other = side === 'a' ? g.b : g.a;
    const sign = Math.sign(p[k] - other[k]) || 1;
    const ahead = (q) => (q[k] - p[k]) * sign;
    const axis = up ? [p[0], oy] : [ox, p[1]];
    if (sign === (up ? 1 : -1)) return ahead(axis) > 0 && ahead(axis) < 0.35 * S ? axis : p;
    if (best && [...best.nd.members].filter((m) => m !== g && m.kind !== 'dash').length > 1) return p;
    let to = null; // ближайшая линия
    let point = null; // пересечение линий: проекция почти всегда идёт к нему
    for (const h of live) {
      if (h === g || h.axis || h.kind === 'dash') continue;
      const Q = h.kind === 'curve' ? h.smooth : [project(h.par, h.a), project(h.par, h.b)];
      const far = up ? [p[0], p[1] + sign * S] : [p[0] + sign * S, p[1]];
      for (let i = 0; i + 1 < Q.length; i++) {
        const c = cross(p, far, Q[i], Q[i + 1]);
        if (!c || c[0] < 0 || c[1] < 0 || c[1] > 1) continue;
        // До самой точки пересечения линий тянем издалека, до одной линии — вблизи.
        const q = [p[0] + (far[0] - p[0]) * c[0], p[1] + (far[1] - p[1]) * c[0]];
        const joint = nodes.some((nd) => dist(nd.q, q) < 0.03 * S && nd.members.has(h) && [...nd.members].some((m) => m !== g && m !== h && (m.kind !== 'dash' || angleBetween(m.L.ang, g.L.ang) > 30 * DEG)));
        if (joint && c[0] < (best ? 0.15 : 0.45) && (!point || ahead(q) < ahead(point))) point = q;
        if (c[0] < 0.15 && (!to || ahead(q) < ahead(to))) to = q;
      }
    }
    // Вершина излома лежит на концах обеих линий: луч проходит мимо неё.
    for (const nd of nodes) {
      const q = up ? [p[0], nd.q[1]] : [nd.q[0], p[1]];
      if (dist(q, nd.q) > 0.025 * S || ahead(q) < 0.02 * S || ahead(q) > (best ? 0.15 : 0.3) * S || (point && ahead(q) >= ahead(point))) continue;
      if ([...nd.members].filter((m) => m !== g && !m.axis && m.kind !== 'dash').length > 1) point = q;
    }
    return point || (best ? p : to) || p;
  };
  // Рука проскочила за ось — хвостик убираем. Подписанный хвост (MR ниже оси,
  // отрицательный отрезок) нарисован нарочно.
  const trim = (g, a, b) => {
    if (ax.fv * V.L.len >= 0.09 * S || ax.fh * H.L.len >= 0.09 * S) return [a, b];
    const cut = (p, q) => {
      for (const [k, c, s] of [[1, oy, 1], [0, ox, -1]]) {
        if ((p[k] - c) * s <= 0.5 || (q[k] - c) * s >= 0) continue;
        const e = p.slice();
        const f = (c - p[k]) / (q[k] - p[k]);
        const at = [p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f];
        const named = strokes.some((t) => !drawn.has(t) && t.box.ext < 0.25 * S && t.P.some((z) => dist(z, e) < 0.12 * S));
        if (dist(at, p) <= 0.2 * S && !named) p = at;
      }
      return p;
    };
    return [cut(a, b), cut(b, a)];
  };
  const drawn = new Set([...heads, ...absorbed, ...V.strokes, ...H.strokes, ...points.map((c) => c.s), ...live.flatMap((g) => g.strokes)]);
  const consumed = new Set([...heads, ...absorbed]);
  if (!ax.fixed) {
    for (const s of [...V.strokes, ...H.strokes]) consumed.add(s);
    const tips = [ax.top, ax.right];
    for (const s of heads) for (const p of s.P) {
      if (p[1] < tips[0][1] && Math.abs(p[0] - ax.top[0]) < 0.05 * S) tips[0] = p;
      if (p[0] > tips[1][0] && Math.abs(p[1] - ax.right[1]) < 0.05 * S) tips[1] = p;
    }
    const o = [V.par.c, H.par.c];
    const color = V.L.len > H.L.len ? V.color : H.color;
    const size = Math.max(V.size, H.size);
    const style = { color, size };
    if (ax.fv * V.L.len < 0.09 * S && ax.fh * H.L.len < 0.09 * S) {
      line(style, o, [tips[1][0], tips[0][1]], { shape: 'axes' });
    } else {
      // Начало координат посередине: две стрелки, хвосты остаются.
      line(style, [Math.min(ax.left[0], o[0]), o[1]], [tips[1][0], o[1]], { shape: 'arrow' });
      line(style, [o[0], Math.max(ax.bottom[1], o[1])], [o[0], tips[0][1]], { shape: 'arrow' });
    }
  }
  // Как линия была нарисована и какой стала: за ней поедет цвет (neat-colour.js).
  const moved = [];
  for (const g of [V, H]) moved.push({ from: resample(g.P, 24), to: [project(g.par, g.a), project(g.par, g.b)] });
  // Обводка ложится поверх своей линии.
  const last = (g) => Math.max(-1, ...(g.strokes || []).map((s) => s.index ?? -1));
  for (const g of [...live].sort((p, q) => !!(p.over || p.onto) - !!(q.over || q.onto) || last(p) - last(q))) {
    if (g.axis || g.fixed) continue;
    if (g.kind === 'curve') {
      if (g.strokes[0].even) continue;
      moved.push({ from: resample(g.P, 48), to: g.smooth });
      add.push({ tool: 'pen', color: g.color, size: r1((g.size * 1.1) / 1.6), th: 0, sim: 0, q: 1, pts: g.smooth.flatMap(([x, y]) => [r1(x), r1(y), 0.5]) });
    } else {
      const [a, b] = g.kind === 'dash' ? [endOf(g, 'a'), endOf(g, 'b')] : trim(g, endOf(g, 'a'), endOf(g, 'b'));
      moved.push({ from: resample(g.P, 24), to: [a, b] });
      line(g, a, b, g.kind === 'dash' ? { dash: true } : null);
    }
    for (const s of g.strokes) consumed.add(s);
  }
  const marks = [];
  for (const { s, c, r, full, soft, blot } of points) {
    // Точка встаёт на пересечение или на линию, у которой нарисована.
    let to = null;
    for (const nd of nodes) if (dist(nd.p, c) < 0.9 * r + 0.015 * S && (!to || dist(nd.p, c) < to.d) && (full || dist(nd.p, c) < 0.6 * r + 0.01 * S)) to = { q: nd.q, d: dist(nd.p, c), firm: [...nd.members].filter((m) => !m.axis && m.kind !== 'dash').length > 1 };
    // Проекции ведут к точке: она стоит там, где они кончаются.
    if (full && !to?.firm) {
      const led = nodes.filter((nd) => [...nd.members].some((m) => m.kind === 'dash') && [...nd.members].some((m) => !m.axis && m.kind !== 'dash') && dist(nd.p, c) < r + 0.025 * S)
        .sort((p, q) => dist(p.p, c) - dist(q.p, c))[0];
      if (led) to = { q: led.q, d: 0, firm: true };
    }
    if (!to) {
      for (const g of live) {
        // Буква или цифра у оси — подпись, а не точка.
        if (soft && (g.axis || g.kind === 'dash')) continue;
        const Q = g.kind === 'curve' ? resample(g.P, 60) : [g.a, g.b];
        for (let i = 0; i + 1 < Q.length; i++) {
          const L = fitLine([Q[i], Q[i + 1]]);
          const t = clamp(along(L, c), -L.len / 2, L.len / 2);
          const p = [L.c[0] + L.u[0] * t, L.c[1] + L.u[1] * t];
          const d = dist(p, c);
          if (d > (blot && g.kind !== 'dash' && !g.axis && !points.some((q) => q.s !== s && dist(q.c, c) < 0.1 * S) ? r + 0.03 * S : 0.5 * r + 0.01 * S) || (to && d >= to.d)) continue;
          to = { d, q: g.kind === 'curve' ? g.smooth.reduce((m, z) => (dist(z, c) < dist(m, c) ? z : m)) : project(g.par, p) };
        }
      }
    }
    if (!to) continue;
    // Кружок в строке с другими знаками — ноль или буква «о».
    const beside = (t, room = 1.3) => t !== s && !drawn.has(t) && t.box.ext > 0.8 * r && t.box.ext < 5 * r && Math.abs(t.box.cy - c[1]) < (room > 2 ? 1.5 : 1) * r
      && Math.max(t.box.x0 - s.box.x1, s.box.x0 - t.box.x1) < room * r;
    const tip = live.some((g) => !g.axis && g.kind !== 'dash' && Math.min(dist(g.a, c), dist(g.b, c)) < r + 0.02 * S);
    // Кружок вплотную к оси в ряду с цифрами — конец числа «120».
    const edge = Math.min(Math.abs(offLine(V.L, c)), Math.abs(offLine(H.L, c))) < 2.5 * r + 0.01 * S;
    if (!blot && edge && strokes.some((t) => beside(t, 2.2))) continue;
    if (!full && !to.firm && !tip && strokes.some((t) => beside(t))) continue;
    // Совсем маленький кружок рядом с другими знаками — петля цифры.
    const mark = (t) => t !== s && !drawn.has(t) && t.box.ext > r && t.box.ext < 0.12 * S
      && Math.max(t.box.x0 - s.box.x1, s.box.x0 - t.box.x1, t.box.y0 - s.box.y1, s.box.y0 - t.box.y1) < 1.6 * r;
    if (!full && !to.firm && r < 0.013 * S && strokes.some(mark)) continue;
    // Точку обвели ещё раз — она всё равно одна.
    const same = marks.find((m) => m.full === full && (dist(m.q, to.q) < 0.006 * S || dist(m.c, c) < 1.2 * Math.max(m.r, r)));
    if (same) {
      consumed.add(s);
      continue;
    }
    marks.push({ q: to.q, full, c, r });
    const [x, y] = to.q.map(r1);
    if (full) add.push({ kind: 'pt', x, y, label: '', lx: '', ly: '', color: s.color, fs: r1(Math.max(r, 3.5) / 0.22) });
    else add.push({ kind: 'shape', shape: 'ellipse', dash: false, fill: '#ffffff', color: s.color, size: r1(s.size), x0: r1(x - r), y0: r1(y - r), x1: r1(x + r), y1: r1(y + r) });
    consumed.add(s);
  }
  // Косой пунктир от пересечения к оси: рука увела его вбок, но на пути от
  // точки до оси других штрихов нет — это проекция.
  const seen = live.filter((g) => g.kind === 'dash').flatMap((g) => [g.a, g.b].map((p) => ({ p, up: angleBetween(g.L.ang, Math.PI / 2) < 30 * DEG })));
  const bits = strokes.filter((s) => !consumed.has(s) && !drawn.has(s) && s.box.ext > 0.004 * S && s.box.ext < 0.12 * S && s.len < 1.5 * s.box.ext)
    .map((s) => ({ s, L: fitLine(s.P), c: [s.box.cx, s.box.cy], len: s.box.ext }));
  for (const nd of nodes) {
    if ([...nd.members].filter((m) => !m.axis && m.kind !== 'dash').length < 2 || nd.axis) continue;
    for (const up of [true, false]) {
      if (seen.some((e) => e.up === up && dist(e.p, nd.p) < 0.08 * S)) continue;
      const A = up ? H : V;
      const base = up ? Math.PI / 2 : 0;
      let best = null;
      for (const last of bits) {
        const len = dist(last.c, nd.p);
        if (len < 0.12 * S || Math.abs(offLine(A.L, last.c)) > 0.13 * S || consumed.has(last.s)) continue;
        if ((up ? last.c[1] - nd.p[1] : nd.p[0] - last.c[0]) <= 0 || (up ? last.c[1] - A.L.c[1] : A.L.c[0] - last.c[0]) > 0.06 * S) continue;
        const L = fitLine([nd.p, last.c]);
        if (angleBetween(L.ang, base) > 30 * DEG) continue;
        const row = bits.filter((d) => !consumed.has(d.s) && d.s.color === last.s.color && Math.abs(offLine(L, d.c)) < 0.03 * S && Math.abs(along(L, d.c)) <= len / 2 + 1
          && (d.len < 0.018 * S || angleBetween(d.L.ang, L.ang) < 32 * DEG)).sort((p, q) => dist(p.c, nd.p) - dist(q.c, nd.p));
        const ink = row.reduce((v, d) => v + d.len, 0);
        const holes = row.map((d, i) => dist(d.c, i ? row[i - 1].c : nd.p) - (d.len + (i ? row[i - 1].len : 0)) / 2);
        if (row.length < 3 || row.some((d) => d.len > 0.4 * len) || ink < 0.2 * len || ink > 0.93 * len || holes[0] > 0.06 * S || Math.max(...holes) > 0.16 * S) continue;
        if (!best || row.length > best.length) best = row;
      }
      if (!best) continue;
      const g = { color: best[0].s.color, size: median(best.map((d) => d.s.size)) };
      line(g, nd.q, up ? [nd.q[0], oy] : [ox, nd.q[1]], { dash: true });
      for (const d of best) consumed.add(d.s);
    }
  }
  // Стрелка сдвига: ровный стержень и ровный наконечник, на том же месте.
  const shift = shifter(moved);
  for (const { from, to, shaft, heads: hs, color, size } of found.arrows) {
    if ([shaft, ...hs].some((s) => consumed.has(s))) continue;
    const u = [(to[0] - from[0]) / dist(from, to), (to[1] - from[1]) / dist(from, to)];
    const tip = hs.flatMap((s) => s.P).reduce((m, p) => Math.max(m, (p[0] - from[0]) * u[0] + (p[1] - from[1]) * u[1]), dist(from, to));
    const [a, b] = [shift(from), shift([from[0] + u[0] * tip, from[1] + u[1] * tip])];
    const [dx, dy] = [to[0] - from[0], to[1] - from[1]].map(Math.abs);
    if (Math.min(Math.abs(b[1] - a[1]) / Math.abs(b[0] - a[0] || 1), dy / (dx || 1)) < 0.16) a[1] = b[1] = (a[1] + b[1]) / 2;
    if (Math.min(Math.abs(b[0] - a[0]) / Math.abs(b[1] - a[1] || 1), dx / (dy || 1)) < 0.16) a[0] = b[0] = (a[0] + b[0]) / 2;
    line({ color, size }, a, b, { shape: 'arrow' });
    for (const s of [shaft, ...hs]) consumed.add(s);
  }
  for (const s of strokes) s.used = consumed.has(s);

  // Штриховка значит «закрась эту область»: вместо штрихов кладём её целиком.
  const walls = moved.map((m) => m.to);
  for (const g of live) if (g.fixed && !g.axis) walls.push([g.a, g.b]); else if (g.kind === 'curve' && g.strokes[0].even) walls.push(g.P);
  const hatch = [];
  const rest = [];
  for (const s of paint) s.hatch = true;
  for (const s of [...strokes, ...paint]) {
    if (consumed.has(s)) continue;
    const put = (P) => (s.hatch ? hatch : rest).push({ P: resample(P, 24).map(shift), color: s.color, size: s.size, len: pathLength(P), of: s });
    // Росчерк туда-сюда делим на махи.
    const turns = s.hatch && (combs(s.P, S) || swings(s.P, S) || (waves(s.P, S) && corners(s.P, 0.009 * S).map((i) => (Array.isArray(i) ? i : s.P[i])).map((q, i, Q) => [Q[i - 1], q]).slice(1)));
    if (turns) turns.forEach(put);
    else put(s.P);
  }
  const filled = fillHatch(walls, hatch, rest, S);
  add.unshift(...filled.areas);
  for (const s of filled.used) consumed.add(s);

  // Границ не нашлось — штрихи остаются от руки, но хвостик, который вылез за
  // ровную линию, отрезаем.
  const edges = add.flatMap((it) => {
    if (it.shape === 'axes') return [[[it.x0, it.y0], [it.x1, it.y0]], [[it.x0, it.y0], [it.x0, it.y1]]];
    if (it.shape === 'line') return [[[it.x0, it.y0], [it.x1, it.y1]]];
    const Q = (it.pts || []).flatMap((v, i) => (i % 3 ? [] : [[v, it.pts[i + 1]]]));
    return Q.slice(1).map((q, i) => [Q[i], q]);
  });
  const clips = [];
  for (const s of strokes) {
    if (!s.hatch || consumed.has(s) || waves(s.P, S) || swings(s.P, S) || combs(s.P, S)) continue;
    const n = s.P.length - 1;
    const step = s.len / n;
    // Сколько шагов от конца штриха до самой дальней границы в его хвосте.
    const tail = (P) => {
      let cut = 0;
      for (let i = 0; i < n && i * step < Math.min(0.05 * S, 0.55 * s.len); i++) {
        for (const [a, b] of edges) {
          const k = cross(P[i], P[i + 1], a, b);
          if (k && k.every((v) => v >= 0 && v <= 1)) cut = Math.max(cut, i + k[0]);
        }
      }
      return cut * step > 0.006 * S && cut * step < Math.min(0.05 * S, 0.55 * s.len) ? cut : 0;
    };
    let [from, over] = [tail(s.P), tail(s.P.slice().reverse())];
    // Короткий штрих пересёк границу посередине: остаётся половина у соседей.
    if (from + over > 0.8 * n) {
      const pal = strokes.filter((t) => t !== s && t.hatch && dist([t.box.cx, t.box.cy], [s.box.cx, s.box.cy]) < 0.2 * S);
      const c = [0, 1].map((k) => pal.reduce((v, t) => v + (k ? t.box.cy : t.box.cx), 0) / (pal.length || 1));
      if (dist(s.P[0], c) < dist(s.P[n], c)) from = 0;
      else over = 0;
    }
    if (from || over) clips.push({ index: s.index, id: s.id, of: s, from, to: n - over });
  }

  // Уверенность: насколько похожи на оси и много ли крупного не узнали.
  let known = 0;
  let unknown = 0;
  for (const s of strokes) {
    if (V.strokes.includes(s) || H.strokes.includes(s) || heads.includes(s)) continue;
    if (consumed.has(s)) known += s.box.ext;
    else if (s.box.ext > 0.3 * S && ax.inside(s.box.cx, s.box.cy, 0)) unknown += s.box.ext;
  }
  const gap = Math.max(0, -ax.fv, -ax.fh);
  const shape = ax.fixed ? 1 : clamp(1.12 - ax.tilt / (40 * DEG) - 1.5 * gap - 0.3 * Math.max(0, ax.fv + ax.fh - 0.6), 0, 1);
  const share = known + unknown ? known / (known + unknown) : ax.fixed ? 0 : 0.6;
  return { add, consumed, clips, moved, S, confidence: shape * (0.4 + 0.6 * share), changed: consumed.size + clips.length > 0 };
}

// ---------- Вход ----------

// Лист или рука были повёрнуты: обе оси ушли в одну сторону на один угол. Тогда
// и линии повёрнуты вместе с ними, и наклон у них надо считать от осей.
// Поворачиваем рисунок вокруг начала координат; ответ — как вернуть точку назад.
function upright(ax, strokes) {
  const lean = (p, q, dir) => {
    const a = Math.atan2(q[1] - p[1], q[0] - p[0]) - dir;
    return Math.atan2(Math.sin(a), Math.cos(a));
  };
  const v = lean(ax.bottom, ax.top, -Math.PI / 2);
  const h = lean(ax.left, ax.right, 0);
  // Выгнутая ось уходит в сторону сама по себе, это ещё не поворот.
  const bent = [ax.V.L, ax.H.L].some((L) => L.spread > 0.045 * L.len);
  if (bent || v * h <= 0 || Math.min(Math.abs(v), Math.abs(h)) < T.turned || Math.abs(v - h) > 5 * DEG) return null;
  const by = (v + h) / 2;
  // Длинная линия проведена ровно по листу — значит, лист не повёрнут.
  const level = (s) => {
    const L = fitLine(s.P);
    const off = Math.min(angleBetween(L.ang, 0), angleBetween(L.ang, Math.PI / 2));
    return L.len > 0.4 * ax.S && L.spread < 0.03 * L.len && off < 0.4 * Math.abs(by);
  };
  if (strokes.some((s) => !ax.V.strokes.includes(s) && !ax.H.strokes.includes(s) && level(s))) return null;
  const o = mid(ax.top, ax.right);
  const spin = (a) => {
    const [c, n] = [Math.cos(a), Math.sin(a)];
    return ([x, y]) => [o[0] + (x - o[0]) * c - (y - o[1]) * n, o[1] + (x - o[0]) * n + (y - o[1]) * c];
  };
  const turn = spin(-by);
  for (const s of strokes) {
    s.P = s.P.map(turn);
    s.box = boxOf(s.P);
  }
  for (const k of ['V', 'H']) {
    const P = ax[k].P.map(turn);
    ax[k] = { ...ax[k], P, L: fitLine(P) };
  }
  for (const k of ['bottom', 'top', 'left', 'right']) ax[k] = turn(ax[k]);
  ax.tilt = Math.max(angleBetween(ax.V.L.ang, Math.PI / 2), angleBetween(ax.H.L.ang, 0));
  frame(ax);
  return spin(by);
}

function frame(ax) {
  const { S } = ax;
  const x0 = Math.min(ax.left[0], ax.o[0]);
  const y1 = Math.max(ax.bottom[1], ax.o[1]);
  const x1 = ax.right[0];
  const y0 = ax.top[1];
  ax.inside = (x, y, pad) => x > x0 - pad && x < x1 + Math.max(pad, 0.25 * S) && y < y1 + pad && y > y0 - Math.max(pad, 0.25 * S);
  return ax;
}

// Оси, поставленные инструментом доски: уже ровные, их не трогаем.
function givenAxes(it) {
  const o = [Math.min(it.x0, it.x1), Math.max(it.y0, it.y1)];
  const right = [Math.max(it.x0, it.x1), o[1]];
  const top = [o[0], Math.min(it.y0, it.y1)];
  const seg = (a, b) => ({ P: [a, b], L: fitLine([a, b]), strokes: [], color: it.color, size: it.size });
  const S = Math.sqrt(dist(o, right) * dist(o, top));
  if (!(S > 0)) return null;
  return frame({ fixed: true, V: seg(o, top), H: seg(o, right), fv: 0, fh: 0, tilt: 0, o, bottom: o, top, left: o, right, S });
}

// Оси, собранные из двух отдельных линий или стрелок инструмента «Фигуры»:
// отвесная и лежачая, которые сходятся. Они тоже уже ровные.
function drawnAxes(lines) {
  const up = [];
  const flat = [];
  for (const it of lines) {
    const dx = Math.abs(it.x1 - it.x0);
    const dy = Math.abs(it.y1 - it.y0);
    if (dx < 0.07 * dy) up.push(it);
    else if (dy < 0.07 * dx) flat.push(it);
  }
  let best = null;
  for (const v of up) {
    const [b, t] = v.y0 > v.y1 ? [[v.x0, v.y0], [v.x1, v.y1]] : [[v.x1, v.y1], [v.x0, v.y0]];
    for (const h of flat) {
      const [l, r] = h.x0 < h.x1 ? [[h.x0, h.y0], [h.x1, h.y1]] : [[h.x1, h.y1], [h.x0, h.y0]];
      const k = cross(b, t, l, r);
      if (!k) continue;
      const [fv, fh] = k;
      const ratio = dist(b, t) / dist(l, r);
      if (ratio < 0.22 || ratio > 4.5 || fv < -0.1 || fh < -0.1 || fv > 0.7 || fh > 0.7) continue;
      const S = Math.sqrt(dist(b, t) * dist(l, r));
      const score = S * (1 - 0.9 * Math.max(0, fv)) * (1 - 0.9 * Math.max(0, fh));
      if (!best || score > best.score) best = { score, S, v, h, b, t, l, r, fv, fh };
    }
  }
  if (!best) return null;
  const { S, v, h, b, t, l, r, fv, fh } = best;
  const seg = (p, q, it) => ({ P: [p, q], L: fitLine([p, q]), strokes: [], color: it.color, size: it.size });
  const o = [b[0] + (t[0] - b[0]) * fv, b[1] + (t[1] - b[1]) * fv];
  return { used: [v, h], ax: frame({ fixed: true, V: seg(b, t, v), H: seg(l, r, h), fv, fh, tilt: 0, o, bottom: b, top: t, left: l, right: r, S }) };
}

// Кусок штриха как отдельный рукописный штрих, с тем же нажимом.
function pieceInk(s, items) {
  const { id, page, t, name, ...ink } = items[s.index];
  const n = s.of.P.length - 1;
  const raw = [];
  for (let i = 0; i + 2 < ink.pts.length; i += 3) raw.push(ink.pts.slice(i, i + 3));
  const total = pathLength(raw);
  const [from, to] = [s.from, s.to].map((k) => (k / n) * total);
  const pts = [];
  let at = 0;
  raw.forEach((p, i) => {
    const d = i ? dist(raw[i - 1], p) : 0;
    // Концы куска ставим точно: у быстрого штриха точки редкие.
    for (const z of [from, to]) if (z > at && z < at + d) pts.push(...p.map((v, k) => raw[i - 1][k] + ((v - raw[i - 1][k]) * (z - at)) / d));
    at += d;
    if (at >= from && at <= to) pts.push(...p);
  });
  return { ...ink, pts };
}

export function neatGraph(items) {
  const no = (reason, confidence = 0) => ({ ok: false, remove: [], add: [], confidence, reason });
  const strokes = [];
  const fixed = [];
  const given = [];
  const straight = [];
  items.forEach((it, i) => {
    const kind = it.kind || 'ink';
    if (kind === 'ink' && it.tool !== 'marker' && it.pts && it.pts.length >= 3) {
      const s = readStroke(it, i);
      if (s) strokes.push(s);
    } else if (kind === 'shape' && (it.shape === 'line' || it.shape === 'arrow')) {
      straight.push(it);
      if (it.shape === 'line') fixed.push(it);
    } else if (kind === 'shape' && it.shape === 'axes') given.push(it);
  });
  if (!strokes.length) return given.length ? no('done', 1) : no('empty');

  const remove = [];
  const add = [];
  let confidence = 1;
  let unsure = 0;
  let left = strokes;
  let colour = items.filter((it) => it.kind === 'area' || ((it.kind || 'ink') === 'ink' && it.tool === 'marker'));
  // Цвет этого графика — тот, чья середина внутри осей.
  const coloured = (it, ax) => {
    const n = it.kind === 'area' ? 2 : 3;
    const P = [];
    for (let i = 0; it.pts && i + 1 < it.pts.length; i += n) P.push([it.pts[i], it.pts[i + 1]]);
    const b = P.length && P.flat().every(Number.isFinite) ? boxOf(P) : null;
    return !!b && ax.inside(b.cx, b.cy, 0.1 * ax.S);
  };
  const cut = []; // куски штрихов, из которых вынули оси (looseAxes)
  const done = new Set();
  let spare = null;
  // Маленький график сбоку, внутри поля большого: свои оси, обе со стрелками.
  const inset = (big) => {
    const near = left.filter((s) => !big.V.strokes.includes(s) && !big.H.strokes.includes(s) && s.box.ext < 0.6 * big.S
      && s.box.x0 > big.o[0] + 0.45 * big.S && big.inside(s.box.cx, s.box.cy, 0.2 * big.S));
    if (near.length < 5) return null;
    const own = findAxes(near, 0.2 * big.S);
    const loose = own ? null : looseAxes(near, 0.2 * big.S);
    if (!own && !loose) return null;
    const ax = frame(own || loose.ax);
    const free = near.filter((s) => !ax.V.strokes.includes(s) && !ax.H.strokes.includes(s));
    const headed = (tip) => free.some((s) => s.box.ext < 0.35 * ax.S && s.P.some((p) => dist(p, tip) < 0.1 * ax.S));
    if (!headed(ax.top) || !headed(ax.right)) return null;
    // Линия большого графика проходит здесь же — значит, это одна картинка.
    if (left.some((s) => !near.includes(s) && s.P.some((p) => ax.inside(p[0], p[1], 0)))) return null;
    const area = near.filter((s) => ax.inside(s.box.cx, s.box.cy, 0.2 * ax.S));
    return { ax, loose, area: new Set(area) };
  };
  const run = (ax, apart = null) => {
    // Нарисованное рядом с этими осями: соседний график разберём отдельно.
    // Длинный штрих целиком выше оси — уже оттуда: чаще всего его ось.
    const above = (s) => s.box.ext > 0.3 * ax.S && s.box.y1 < ax.top[1] - 0.01 * ax.S;
    const mine = left.filter((s) => ax.V.strokes.includes(s) || ax.H.strokes.includes(s) || (ax.inside(s.box.cx, s.box.cy, 0.2 * ax.S) && !above(s) && !apart?.has(s)));
    // Линию продолжили за осями отдельным штрихом — это та же линия.
    for (const s of left) {
      if (mine.includes(s) || s.len < 0.15 * ax.S) continue;
      const st = straightPart(s.P, T.lineBow);
      if (st && mine.some((m) => {
        if (m.color !== s.color || m.len < 0.3 * ax.S || ax.V.strokes.includes(m) || ax.H.strokes.includes(m)) return false;
        const L = fitLine(m.P);
        if (L.spread > T.lineBow * L.len || angleBetween(L.ang, st.L.ang) > 5 * DEG) return false;
        const t = [st.L.a, st.L.b].map((p) => along(L, p));
        return Math.abs(offLine(L, st.L.a)) < 0.06 * ax.S && Math.abs(offLine(L, st.L.b)) < 0.06 * ax.S
          && Math.min(...[st.L.a, st.L.b].map((p) => Math.abs(offLine(L, p)))) < 0.02 * ax.S
          && Math.min(...t) < L.len / 2 + 0.05 * ax.S && Math.max(...t) > -L.len / 2 - 0.05 * ax.S;
      })) mine.push(s);
    }
    const back = ax.fixed || fixed.length ? null : upright(ax, mine);
    // Маркером тоже закрашивают: росчерк туда-сюда внутри осей.
    const paint = back ? [] : colour.filter((it) => it.tool === 'marker' && coloured(it, ax)).map((it) => readStroke(it, items.indexOf(it))).filter((s) => s && (swings(s.P, ax.S) || combs(s.P, ax.S) || s.len > 2.3 * s.box.ext));
    const res = neatOne(ax, mine, fixed, paint);
    if (res && back) for (const m of res.moved) m.from = m.from.map(back);
    left = left.filter((s) => !mine.includes(s));
    if (!res || !res.changed) return;
    if (res.confidence >= T.minConfidence) take(res, ax);
    else if (res.confidence > unsure) {
      unsure = res.confidence;
      spare = [res, ax];
    }
  };
  const take = (res, ax) => {
    confidence = Math.min(confidence, res.confidence);
    for (const s of res.consumed) remove.push(s.id);
    for (const s of res.consumed) done.add(s);
    for (const c of res.clips) {
      remove.push(c.id);
      add.push(pieceInk(c, items));
    }
    const tinted = colour.filter((it) => coloured(it, ax) && !remove.includes(it.id));
    colour = colour.filter((it) => !tinted.includes(it));
    const tint = moveColour(tinted, res.moved, res.S);
    remove.push(...tint.remove);
    // Цвет лежит под линиями.
    add.push(...tint.add, ...res.add);
  };
  for (const it of given) {
    const ax = givenAxes(it);
    if (ax) run(ax);
  }
  let first = 0;
  // Оси уже стоят линиями или стрелками: кривую от руки на оси не режем.
  const placed = drawnAxes(straight);
  for (let k = 0; k < 6; k++) {
    const longest = Math.max(0, ...left.map((s) => s.box.ext));
    // Буквы «L» и «+» — тоже два отрезка: от мелкого рядом с графиком их
    // отличает размер.
    const minLen = Math.max(0.22 * longest, 0.35 * first, 24);
    let ax = findAxes(left, minLen);
    if (!add.length && !given.length && !placed) {
      const loose = looseAxes(left, minLen);
      // Целым штрихом нашлась только часть оси, а из кусков она вышла длиннее.
      if (loose && (!ax || loose.ax.score > 1.25 * ax.score)) {
        ax = loose.ax;
        left = left.filter((s) => !loose.owners.has(s)).concat(ax.V.strokes, ax.H.strokes, loose.rest);
        cut.push(...ax.V.strokes, ...ax.H.strokes, ...loose.rest);
      }
    }
    if (!ax) break;
    first = Math.max(first, ax.S);
    const big = frame(ax);
    const small = given.length || placed ? null : inset(big);
    run(big, small?.area);
    if (!small) continue;
    if (small.loose) {
      const { owners, rest } = small.loose;
      left = left.filter((s) => !owners.has(s)).concat(small.ax.V.strokes, small.ax.H.strokes, rest);
      cut.push(...small.ax.V.strokes, ...small.ax.H.strokes, ...rest);
    }
    run(small.ax);
  }
  // Рукой осей нет — может быть, их поставили линиями или стрелками. Кривые,
  // которые findAxes принял бы за оси, сюда не доходят: он идёт первым.
  if (!add.length && !given.length && left.length) {
    const found = placed;
    if (found) {
      given.push(found);
      for (const it of found.used) if (fixed.includes(it)) fixed.splice(fixed.indexOf(it), 1);
      run(found.ax);
    }
  }
  // Ничего увереннее на листе нет: лучше ровный график, чем отказ.
  if (!add.length && unsure >= T.spare) take(...spare);
  // Неузнанный остаток штриха, из которого взяли ось, остаётся от руки.
  for (const s of new Set(cut)) if (s.of && !done.has(s) && remove.includes(s.id)) add.push(pieceInk(s, items));
  // Оси ровные, и ровнять рядом с ними нечего: график уже выровнен.
  if (!add.length && !unsure && given.length) return no('done', 1);
  if (!add.length) return unsure || given.length ? no('unsure', unsure) : no('no-axes');
  return { ok: true, remove: [...new Set(remove)], add, confidence: Math.round(confidence * 100) / 100, reason: null };
}

