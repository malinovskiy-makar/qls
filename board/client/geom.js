// Геометрия элементов доски: попадание, рамка, ластик «часть линии», лассо,
// сдвиг и масштаб. Без DOM — проверяется тестами в node.
//
// Элемент (item) лежит в Y.Map 'strokes'. Вид — поле kind:
//   нет / 'ink'  линия пера: pts = [x, y, нажим, …]
//   'shape'      фигура: shape ('line'|'arrow'|'rect'|'ellipse'|'axes'),
//                x0, y0, x1, y1, dash (пунктир)
//   'text'       текст: x, y (левый верх), text, fs (кегль)
//   'image'      картинка: x, y, w, h, src
//   'graph'      живой график: x, y, w, h, tpl, p (client/graph.js)
//   'problem'    задача каталога: x, y, w, h, fs, pid, … (client/problem.js)
//   'pt', 'area', 'table' — инструменты экономиста (client/econ.js)
// Координаты — страницы (0…PAGE_W, 0…PAGE_H).

import { plainText } from './econ.js';

export const kindOf = (it) => it.kind || 'ink';

// Ширина линии фигуры в единицах страницы — на глаз как у ручки той же толщины.
export const shapeWidth = (it) => it.size * 1.1;
export const TEXT_LINE = 1.25;

// Ширина строки текста: в браузере её меряет canvas (main.js), в тестах — оценка.
let lineWidth = (line, it) => plainText(line).length * it.fs * 0.56;
export function measureTextWith(fn) {
  lineWidth = fn;
}

export function textBox(it) {
  const lines = String(it.text || '').split('\n');
  const w = Math.max(it.fs * 0.56, ...lines.map((l) => lineWidth(l, it)));
  return { x: it.x, y: it.y, w: it.w || w, h: lines.length * it.fs * TEXT_LINE };
}

export function itemBBox(it) {
  const k = kindOf(it);
  if (k === 'ink') {
    const p = it.pts;
    let x0 = Infinity;
    let y0 = Infinity;
    let x1 = -Infinity;
    let y1 = -Infinity;
    for (let i = 0; i < p.length; i += 3) {
      if (p[i] < x0) x0 = p[i];
      if (p[i] > x1) x1 = p[i];
      if (p[i + 1] < y0) y0 = p[i + 1];
      if (p[i + 1] > y1) y1 = p[i + 1];
    }
    const pad = it.tool === 'marker' ? it.size * 1.5 : it.size;
    return { x: x0 - pad, y: y0 - pad, w: x1 - x0 + pad * 2, h: y1 - y0 + pad * 2 };
  }
  if (k === 'shape') {
    const pad = shapeWidth(it) + (it.shape === 'arrow' || it.shape === 'axes' ? arrowHead(it) : 0);
    const x = Math.min(it.x0, it.x1);
    const y = Math.min(it.y0, it.y1);
    return { x: x - pad, y: y - pad, w: Math.abs(it.x1 - it.x0) + pad * 2, h: Math.abs(it.y1 - it.y0) + pad * 2 };
  }
  if (k === 'text') return textBox(it);
  if (k === 'pt') {
    // Рамка — сама точка с подписью; проекции до осей в неё не входят.
    const fs = it.fs || 18;
    return { x: it.x - fs * 0.5, y: it.y - fs * 1.4, w: fs * 2.6, h: fs * 1.9 };
  }
  if (k === 'area') return polyBBox(it.pts);
  return { x: it.x, y: it.y, w: it.w, h: it.h };
}

function polyBBox(p) {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (let i = 0; i < p.length; i += 2) {
    x0 = Math.min(x0, p[i]);
    x1 = Math.max(x1, p[i]);
    y0 = Math.min(y0, p[i + 1]);
    y1 = Math.max(y1, p[i + 1]);
  }
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}

export const arrowHead = (it) => Math.max(10, it.size * 4);

// Отрезки фигуры (ломаные) — для отрисовки стрелок, попадания и лассо.
export function shapeSegments(it) {
  const { x0, y0, x1, y1 } = it;
  switch (it.shape) {
    case 'line':
      return [[x0, y0, x1, y1]];
    case 'arrow':
      return [[x0, y0, x1, y1], ...arrowTips(x0, y0, x1, y1, arrowHead(it))];
    case 'rect':
      return [[x0, y0, x1, y0, x1, y1, x0, y1, x0, y0]];
    case 'ellipse': {
      const cx = (x0 + x1) / 2;
      const cy = (y0 + y1) / 2;
      const rx = Math.abs(x1 - x0) / 2;
      const ry = Math.abs(y1 - y0) / 2;
      const pts = [];
      for (let i = 0; i <= 48; i++) {
        const a = (i / 48) * Math.PI * 2;
        pts.push(cx + rx * Math.cos(a), cy + ry * Math.sin(a));
      }
      return [pts];
    }
    case 'axes': {
      // Оси для графика: начало в левом нижнем углу рамки, стрелки вправо и вверх.
      const ox = Math.min(x0, x1);
      const oy = Math.max(y0, y1);
      const ex = Math.max(x0, x1);
      const ey = Math.min(y0, y1);
      const h = arrowHead(it);
      return [[ox, oy, ex, oy], [ox, oy, ox, ey], ...arrowTips(ox, oy, ex, oy, h), ...arrowTips(ox, oy, ox, ey, h)];
    }
    default:
      return [];
  }
}

function arrowTips(x0, y0, x1, y1, h) {
  const a = Math.atan2(y1 - y0, x1 - x0);
  const s = 0.45;
  return [[
    x1 - h * Math.cos(a - s), y1 - h * Math.sin(a - s),
    x1, y1,
    x1 - h * Math.cos(a + s), y1 - h * Math.sin(a + s),
  ]];
}

// Точки элемента для лассо (выборка по контуру или углам).
function samplePoints(it) {
  const k = kindOf(it);
  if (k === 'ink') {
    const out = [];
    const step = Math.max(1, Math.floor(it.pts.length / 3 / 40));
    for (let i = 0; i < it.pts.length; i += 3 * step) out.push([it.pts[i], it.pts[i + 1]]);
    return out;
  }
  if (k === 'shape') {
    const out = [];
    for (const seg of shapeSegments(it)) for (let i = 0; i < seg.length; i += 2) out.push([seg[i], seg[i + 1]]);
    return out;
  }
  if (k === 'pt') return [[it.x, it.y]];
  if (k === 'area') {
    const out = [];
    for (let i = 0; i < it.pts.length; i += 2) out.push([it.pts[i], it.pts[i + 1]]);
    return out;
  }
  const b = itemBBox(it);
  return [[b.x, b.y], [b.x + b.w, b.y], [b.x, b.y + b.h], [b.x + b.w, b.y + b.h], [b.x + b.w / 2, b.y + b.h / 2]];
}

export function pointInPolygon(x, y, poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 2; i < poly.length; j = i, i += 2) {
    const xi = poly[i];
    const yi = poly[i + 1];
    const xj = poly[j];
    const yj = poly[j + 1];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

// В лассо попадает элемент, большая часть точек которого внутри контура.
export function inLasso(it, poly) {
  if (poly.length < 6) return false;
  const pts = samplePoints(it);
  let n = 0;
  for (const [x, y] of pts) if (pointInPolygon(x, y, poly)) n++;
  return n / pts.length >= 0.6;
}

export function segDist2(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  let t = len2 ? ((px - ax) * dx + (py - ay) * dy) / len2 : 0;
  t = Math.max(0, Math.min(1, t));
  return (px - (ax + t * dx)) ** 2 + (py - (ay + t * dy)) ** 2;
}

function polyHit(seg, x, y, r2) {
  if (seg.length === 2) return (seg[0] - x) ** 2 + (seg[1] - y) ** 2 <= r2;
  for (let i = 0; i + 3 < seg.length; i += 2) {
    if (segDist2(x, y, seg[i], seg[i + 1], seg[i + 2], seg[i + 3]) <= r2) return true;
  }
  return false;
}

// Касается ли круг (x, y, radius) элемента.
export function itemHit(it, x, y, radius) {
  const k = kindOf(it);
  if (k === 'ink') {
    const p = it.pts;
    const r = radius + (it.tool === 'marker' ? it.size * 1.5 : it.size / 2);
    const r2 = r * r;
    if (p.length === 3) return (p[0] - x) ** 2 + (p[1] - y) ** 2 <= r2;
    for (let i = 0; i + 5 < p.length; i += 3) {
      if (segDist2(x, y, p[i], p[i + 1], p[i + 3], p[i + 4]) <= r2) return true;
    }
    return false;
  }
  if (k === 'shape') {
    const r = radius + shapeWidth(it) / 2;
    return shapeSegments(it).some((seg) => polyHit(seg, x, y, r * r));
  }
  if (k === 'pt') {
    const fs = it.fs || 18;
    return Math.hypot(x - it.x, y - it.y) <= radius + fs * 0.6;
  }
  if (k === 'area') return pointInPolygon(x, y, it.pts) || polyHit([...it.pts, it.pts[0], it.pts[1]], x, y, radius * radius);
  const b = itemBBox(it);
  return x >= b.x - radius && x <= b.x + b.w + radius && y >= b.y - radius && y <= b.y + b.h + radius;
}

// Ластик «часть линии»: вырезает из линии всё, что внутри круга.
// Возвращает null, если круг линию не задел, иначе массив кусков (массивы
// pts), каждый не короче двух точек. На границе круга ставится точка среза,
// чтобы край куска был ровно по ластику, а не по ближайшей точке пера.
export function cutInk(pts, cx, cy, r) {
  const n = pts.length / 3;
  const r2 = r * r;
  const inside = new Array(n);
  let any = false;
  for (let i = 0; i < n; i++) {
    inside[i] = (pts[i * 3] - cx) ** 2 + (pts[i * 3 + 1] - cy) ** 2 <= r2;
    if (inside[i]) any = true;
  }
  // Отрезок может пройти сквозь круг, когда обе точки снаружи.
  const crosses = (i) =>
    segDist2(cx, cy, pts[i * 3], pts[i * 3 + 1], pts[i * 3 + 3], pts[i * 3 + 4]) < r2;
  if (!any) {
    let through = false;
    for (let i = 0; i + 1 < n; i++) if (crosses(i)) through = true;
    if (!through) return null;
  }
  const pieces = [];
  let cur = [];
  const flush = () => {
    if (cur.length >= 6) pieces.push(cur);
    cur = [];
  };
  for (let i = 0; i < n; i++) {
    const x = pts[i * 3];
    const y = pts[i * 3 + 1];
    const p = pts[i * 3 + 2];
    if (!inside[i]) cur.push(x, y, p);
    if (i + 1 >= n) break;
    const nx = pts[i * 3 + 3];
    const ny = pts[i * 3 + 4];
    const hits = circleSegment(x, y, nx, ny, cx, cy, r);
    if (!inside[i] && inside[i + 1]) {
      // Выходим за край куска.
      if (hits.length) cur.push(lerp(x, nx, hits[0]), lerp(y, ny, hits[0]), p);
      flush();
    } else if (inside[i] && !inside[i + 1]) {
      // Начинаем новый кусок на границе.
      const t = hits.length ? hits[hits.length - 1] : 1;
      cur.push(lerp(x, nx, t), lerp(y, ny, t), p);
    } else if (!inside[i] && !inside[i + 1] && hits.length === 2) {
      // Отрезок прошёл насквозь.
      cur.push(lerp(x, nx, hits[0]), lerp(y, ny, hits[0]), p);
      flush();
      cur.push(lerp(x, nx, hits[1]), lerp(y, ny, hits[1]), p);
    }
  }
  flush();
  return pieces;
}

const lerp = (a, b, t) => a + (b - a) * t;

// Параметры t∈[0,1] пересечения отрезка с окружностью, по возрастанию.
function circleSegment(ax, ay, bx, by, cx, cy, r) {
  const dx = bx - ax;
  const dy = by - ay;
  const fx = ax - cx;
  const fy = ay - cy;
  const a = dx * dx + dy * dy;
  if (!a) return [];
  const b = 2 * (fx * dx + fy * dy);
  const c = fx * fx + fy * fy - r * r;
  const disc = b * b - 4 * a * c;
  if (disc < 0) return [];
  const s = Math.sqrt(disc);
  return [(-b - s) / (2 * a), (-b + s) / (2 * a)].filter((t) => t >= 0 && t <= 1);
}

// Сдвиг и масштаб элемента относительно точки (ox, oy): k — коэффициент.
export function transformItem(it, dx, dy, k = 1, ox = 0, oy = 0) {
  const X = (x) => ox + (x - ox) * k + dx;
  const Y = (y) => oy + (y - oy) * k + dy;
  const out = { ...it };
  const kind = kindOf(it);
  if (kind === 'ink') {
    const p = it.pts.slice();
    for (let i = 0; i < p.length; i += 3) {
      p[i] = X(p[i]);
      p[i + 1] = Y(p[i + 1]);
    }
    out.pts = p;
    if (k !== 1) out.size = it.size * k;
  } else if (kind === 'shape') {
    out.x0 = X(it.x0);
    out.y0 = Y(it.y0);
    out.x1 = X(it.x1);
    out.y1 = Y(it.y1);
    if (k !== 1) out.size = it.size * k;
  } else if (kind === 'pt') {
    out.x = X(it.x);
    out.y = Y(it.y);
    if (it.ox !== undefined) {
      out.ox = X(it.ox);
      out.oy = Y(it.oy);
    }
    if (k !== 1) out.fs = (it.fs || 18) * k;
  } else if (kind === 'area') {
    const p = it.pts.slice();
    for (let i = 0; i < p.length; i += 2) {
      p[i] = X(p[i]);
      p[i + 1] = Y(p[i + 1]);
    }
    out.pts = p;
  } else if (kind === 'text') {
    out.x = X(it.x);
    out.y = Y(it.y);
    if (k !== 1) out.fs = it.fs * k;
    if (it.w) out.w = it.w * k;
  } else {
    out.x = X(it.x);
    out.y = Y(it.y);
    out.w = it.w * k;
    out.h = it.h * k;
    if (it.fs) out.fs = it.fs * k; // карточка задачи: текст растёт вместе с рамкой
  }
  return out;
}

export function unionBox(boxes) {
  if (!boxes.length) return null;
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const b of boxes) {
    x0 = Math.min(x0, b.x);
    y0 = Math.min(y0, b.y);
    x1 = Math.max(x1, b.x + b.w);
    y1 = Math.max(y1, b.y + b.h);
  }
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}

// Safari на iPad в каждой пачке замеров повторяет предыдущую, и доска до 28.12
// записывала каждый кусок линии дважды: перо «возвращалось» и шло снова по тем же
// точкам. Повтор — это путь, который попал точь-в-точь в недавнюю точку и дошёл по
// записанным точкам до самого конца. Рукой так провести нельзя, поэтому такие
// куски выбрасываем; точка, пропущенная прореживанием, повтору не мешает.
const REPEAT_WINDOW = 12; // пачка пера — 3–5 точек; больше значит, что точку обвели кругом ещё раз
export function dropRepeats(pts) {
  const n = pts.length / 3;
  const out = [];
  const same = (i, j) => pts[i * 3] === out[j * 3] && pts[i * 3 + 1] === out[j * 3 + 1];
  let i = 0;
  while (i < n) {
    const m = out.length / 3;
    let skip = 0;
    for (let j = m - 1; j >= Math.max(0, m - REPEAT_WINDOW) && !skip; j--) {
      if (!same(i, j)) continue;
      let at = j; // докуда повтор дошёл по записанному
      let k = i;
      while (at < m - 1 && k + 1 < n) {
        const hit = [[1, 1], [1, 2], [2, 1], [2, 2], [1, 3], [3, 1]].find(([a, b]) => k + a < n && at + b < m && same(k + a, at + b));
        if (!hit) break;
        k += hit[0];
        at += hit[1];
      }
      // Одна общая точка — это перекрестье, а не повтор.
      if (at === m - 1 && (k > i || j === m - 1)) skip = k - i + 1;
    }
    if (skip) i += skip;
    else {
      out.push(pts[i * 3], pts[i * 3 + 1], pts[i * 3 + 2]);
      i++;
    }
  }
  if (out.length === pts.length) return pts;
  // Первую точку повтора прореживание могло когда-то выбросить, и осталась
  // зазубрина: шаг-два назад и снова в ту же точку. Убираем и её.
  const clean = [];
  for (let k = 0; k < out.length; k += 3) {
    let back = 0;
    for (let b = 6; b <= 12 && b <= clean.length && !back; b += 3) {
      const at = clean.length - b;
      if (clean[at] === out[k] && clean[at + 1] === out[k + 1]
        && Math.hypot(clean[at + 3] - out[k], clean[at + 4] - out[k + 1]) < 8) back = b - 3;
    }
    if (back) clean.length -= back;
    else clean.push(out[k], out[k + 1], out[k + 2]);
  }
  return clean;
}

// Новые замеры пачки: начало, совпавшее с концом прошлой пачки, уже записано.
// prev и list — массивы { clientX, clientY }.
export function freshSamples(prev, list) {
  const eq = (a, b) => a.clientX === b.clientX && a.clientY === b.clientY;
  for (let k = Math.min(prev.length, list.length); k > 0; k--) {
    let ok = true;
    for (let i = 0; i < k && ok; i++) ok = eq(prev[prev.length - k + i], list[i]);
    if (ok) return list.slice(k);
  }
  return list;
}
