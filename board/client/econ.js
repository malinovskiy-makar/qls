// Инструменты экономиста: точка с проекциями на оси, заливка площадей,
// плавная кривая, таблица, индексы и степени в тексте, привязка к
// пересечениям линий. Без DOM — проверяется тестами в node.
//
// Новые элементы в Y.Map 'strokes' (см. шапку geom.js):
//   'pt'     точка: x, y, label, lx, ly, color, fs; ox, oy — начало осей,
//            к которым она опущена (нет — точка без проекций)
//   'area'   заливка площади: pts = [x, y, …] (многоугольник), color;
//            hatch: 1 или -1 — штриховка «ровного графика» вместо сплошной
//   'table'  таблица: x, y, w, h, rows, cols, cells[r][c], fs, color

// ---------- Индексы и степени: Q_d, P^*, MC_{1}, x^{2} ----------

// Строка → куски: v = 0 обычный, -1 нижний индекс, 1 верхний.
export function richRuns(line) {
  const out = [];
  let buf = '';
  const flush = () => {
    if (buf) out.push({ t: buf, v: 0 });
    buf = '';
  };
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if ((ch === '_' || ch === '^') && i + 1 < line.length && line[i + 1] !== ' ') {
      let t;
      if (line[i + 1] === '{') {
        const end = line.indexOf('}', i + 2);
        if (end < 0) {
          buf += ch;
          continue;
        }
        t = line.slice(i + 2, end);
        i = end;
      } else {
        t = line[i + 1];
        i += 1;
      }
      flush();
      if (t) out.push({ t, v: ch === '_' ? -1 : 1 });
    } else {
      buf += ch;
    }
  }
  flush();
  return out;
}

// Текст без разметки — для оценки ширины без canvas.
export const plainText = (line) => richRuns(line).map((r) => r.t).join('');

const SMALL = 0.68;

export function measureRich(ctx, runs, fs, family) {
  let w = 0;
  for (const r of runs) {
    ctx.font = `${r.v ? fs * SMALL : fs}px ${family}`;
    w += ctx.measureText(r.t).width;
  }
  return w;
}

// Рисует строку с левого верхнего угла (textBaseline = 'top').
export function fillRich(ctx, runs, x, y, fs, family) {
  let cx = x;
  for (const r of runs) {
    const size = r.v ? fs * SMALL : fs;
    ctx.font = `${size}px ${family}`;
    const dy = r.v === 1 ? -fs * 0.08 : r.v === -1 ? fs * 0.42 : 0;
    ctx.fillText(r.t, cx, y + dy);
    cx += ctx.measureText(r.t).width;
  }
  return cx - x;
}

// Символы для панели текста: то, что экономист пишет чаще всего.
export const SYMBOLS = ['Δ', 'ε', 'π', 'α', 'β', 'λ', '≤', '≥', '≠', '≈', '→', '⇒', '↑', '↓', '·', '×', '√', '∑', '∞', '%', '₽'];

// ---------- Привязка к линиям и пересечениям ----------

// Линии листа, к которым можно привязать точку: ломаные [x0, y0, x1, y1, …].
export function snapLines(items) {
  const out = [];
  for (const it of items) {
    const k = it.kind || 'ink';
    if (k === 'ink') {
      const p = it.pts;
      if (!p || p.length < 6) continue;
      const line = [];
      for (let i = 0; i < p.length; i += 3) line.push(p[i], p[i + 1]);
      out.push(line);
    } else if (k === 'shape') {
      const { x0, y0, x1, y1 } = it;
      if (it.shape === 'line' || it.shape === 'arrow') out.push([x0, y0, x1, y1]);
      else if (it.shape === 'axes') {
        const ox = Math.min(x0, x1);
        const oy = Math.max(y0, y1);
        out.push([ox, oy, Math.max(x0, x1), oy], [ox, oy, ox, Math.min(y0, y1)]);
      } else if (it.shape === 'rect') out.push([x0, y0, x1, y0, x1, y1, x0, y1, x0, y0]);
    } else if (k === 'pt' && it.ox !== undefined) {
      // Проекции точки — тоже линии: к ним привязываются углы заливки.
      out.push([it.x, it.y, it.x, it.oy], [it.x, it.y, it.ox, it.y]);
    } else if (k === 'area' && it.pts.length >= 6) {
      out.push([...it.pts, it.pts[0], it.pts[1]]);
    }
  }
  return out;
}

function segIntersect(ax, ay, bx, by, cx, cy, dx, dy) {
  const rx = bx - ax;
  const ry = by - ay;
  const sx = dx - cx;
  const sy = dy - cy;
  const den = rx * sy - ry * sx;
  if (Math.abs(den) < 1e-9) return null;
  const t = ((cx - ax) * sy - (cy - ay) * sx) / den;
  const u = ((cx - ax) * ry - (cy - ay) * rx) / den;
  if (t < -1e-9 || t > 1 + 1e-9 || u < -1e-9 || u > 1 + 1e-9) return null;
  return [ax + t * rx, ay + t * ry];
}

function nearestOnSeg(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  let t = len2 ? ((px - ax) * dx + (py - ay) * dy) / len2 : 0;
  t = Math.max(0, Math.min(1, t));
  return [ax + t * dx, ay + t * dy];
}

// Куда притянуть точку (x, y): к пересечению двух линий в радиусе r, иначе на
// ближайшую линию (радиус r·0,6), иначе оставить. kind: 'cross' | 'on' | 'free'.
export function snapPoint(lines, x, y, r) {
  const near = [];
  const r2 = (r * 2) ** 2;
  lines.forEach((line, li) => {
    for (let i = 0; i + 3 < line.length; i += 2) {
      const [nx, ny] = nearestOnSeg(x, y, line[i], line[i + 1], line[i + 2], line[i + 3]);
      if ((nx - x) ** 2 + (ny - y) ** 2 <= r2) near.push([li, line[i], line[i + 1], line[i + 2], line[i + 3], nx, ny]);
    }
  });
  let best = null;
  let bestD = r * r;
  for (let a = 0; a < near.length; a++) {
    for (let b = a + 1; b < near.length; b++) {
      if (near[a][0] === near[b][0]) continue;
      const p = segIntersect(...near[a].slice(1, 5), ...near[b].slice(1, 5));
      if (!p) continue;
      const d = (p[0] - x) ** 2 + (p[1] - y) ** 2;
      if (d <= bestD) {
        bestD = d;
        best = { x: p[0], y: p[1], kind: 'cross' };
      }
    }
  }
  if (best) return best;
  bestD = (r * 0.6) ** 2;
  for (const n of near) {
    const d = (n[5] - x) ** 2 + (n[6] - y) ** 2;
    if (d <= bestD) {
      bestD = d;
      best = { x: n[5], y: n[6], kind: 'on' };
    }
  }
  return best || { x, y, kind: 'free' };
}

// Оси, внутри которых стоит точка: начало координат. Берём самые маленькие.
export function axesAt(items, x, y, pad = 12) {
  let best = null;
  let area = Infinity;
  for (const it of items) {
    if ((it.kind || 'ink') !== 'shape' || it.shape !== 'axes') continue;
    const ox = Math.min(it.x0, it.x1);
    const oy = Math.max(it.y0, it.y1);
    const ex = Math.max(it.x0, it.x1);
    const ey = Math.min(it.y0, it.y1);
    if (x < ox - pad || x > ex + pad || y < ey - pad || y > oy + pad) continue;
    const a = (ex - ox) * (oy - ey);
    if (a < area) {
      area = a;
      best = { ox, oy };
    }
  }
  return best;
}

// Подписи следующей точки на тех же осях: E, Q*, P*, потом E₁, Q₁, P₁ …
const SUB = '₀₁₂₃₄₅₆₇₈₉';
const subNum = (n) => String(n).split('').map((d) => SUB[+d]).join('');
export function nextLabels(items, ox, oy) {
  let n = 0;
  for (const it of items) if ((it.kind || 'ink') === 'pt' && it.ox === ox && it.oy === oy) n++;
  // Саму точку не подписываем (подпись можно дописать в панели), только проекции.
  if (n === 0) return { label: '', lx: 'Q*', ly: 'P*' };
  return { label: '', lx: `Q${subNum(n)}`, ly: `P${subNum(n)}` };
}

// ---------- Плавная кривая: одна кубическая Безье по точкам пера ----------

function bez(p0, p1, p2, p3, t) {
  const u = 1 - t;
  const a = u * u * u;
  const b = 3 * u * u * t;
  const c = 3 * u * t * t;
  const d = t * t * t;
  return [a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]];
}

function bezD(p0, p1, p2, p3, t) {
  const u = 1 - t;
  return [
    3 * u * u * (p1[0] - p0[0]) + 6 * u * t * (p2[0] - p1[0]) + 3 * t * t * (p3[0] - p2[0]),
    3 * u * u * (p1[1] - p0[1]) + 6 * u * t * (p2[1] - p1[1]) + 3 * t * t * (p3[1] - p2[1]),
  ];
}

// Метод Шнайдера: концы закреплены, касательные — по 10 % длины от концов,
// длины ручек — наименьшими квадратами; параметры уточняем Ньютоном.
// Возвращает { pts (как у пера, по 3 числа), err } или null.
export function fitCurve(flat, maxErr) {
  const P = [];
  for (let i = 0; i < flat.length; i += 3) {
    const q = [flat[i], flat[i + 1]];
    const last = P[P.length - 1];
    if (!last || Math.hypot(q[0] - last[0], q[1] - last[1]) > 0.5) P.push(q);
  }
  if (P.length < 6) return null;
  const n = P.length;
  const len = [0];
  for (let i = 1; i < n; i++) len.push(len[i - 1] + Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1]));
  const total = len[n - 1];
  if (total < 1) return null;
  let u = len.map((l) => l / total);
  const p0 = P[0];
  const p3 = P[n - 1];
  const at = (frac) => P[len.findIndex((l) => l >= total * frac)] || p3;
  const unit = (v) => {
    const l = Math.hypot(v[0], v[1]) || 1;
    return [v[0] / l, v[1] / l];
  };
  const t1 = unit([at(0.1)[0] - p0[0], at(0.1)[1] - p0[1]]);
  const a2 = P[len.findIndex((l) => l >= total * 0.9)] || p3;
  const t2 = unit([a2[0] - p3[0], a2[1] - p3[1]]);
  let ctrl = null;
  let err = Infinity;
  for (let iter = 0; iter < 6; iter++) {
    let c00 = 0;
    let c01 = 0;
    let c11 = 0;
    let x0 = 0;
    let x1 = 0;
    for (let i = 0; i < n; i++) {
      const t = u[i];
      const s = 1 - t;
      const b0 = s * s * s;
      const b1 = 3 * s * s * t;
      const b2 = 3 * s * t * t;
      const b3 = t * t * t;
      const A1 = [t1[0] * b1, t1[1] * b1];
      const A2 = [t2[0] * b2, t2[1] * b2];
      c00 += A1[0] * A1[0] + A1[1] * A1[1];
      c01 += A1[0] * A2[0] + A1[1] * A2[1];
      c11 += A2[0] * A2[0] + A2[1] * A2[1];
      const tmp = [P[i][0] - (p0[0] * (b0 + b1) + p3[0] * (b2 + b3)), P[i][1] - (p0[1] * (b0 + b1) + p3[1] * (b2 + b3))];
      x0 += A1[0] * tmp[0] + A1[1] * tmp[1];
      x1 += A2[0] * tmp[0] + A2[1] * tmp[1];
    }
    const det = c00 * c11 - c01 * c01;
    const chord = Math.hypot(p3[0] - p0[0], p3[1] - p0[1]);
    let al1 = Math.abs(det) > 1e-12 ? (x0 * c11 - x1 * c01) / det : chord / 3;
    let al2 = Math.abs(det) > 1e-12 ? (c00 * x1 - c01 * x0) / det : chord / 3;
    if (!(al1 > 1e-6) || !(al2 > 1e-6) || al1 > total * 2 || al2 > total * 2) {
      al1 = total / 3;
      al2 = total / 3;
    }
    const p1 = [p0[0] + t1[0] * al1, p0[1] + t1[1] * al1];
    const p2 = [p3[0] + t2[0] * al2, p3[1] + t2[1] * al2];
    ctrl = [p0, p1, p2, p3];
    err = 0;
    for (let i = 0; i < n; i++) {
      const q = bez(...ctrl, u[i]);
      err = Math.max(err, Math.hypot(q[0] - P[i][0], q[1] - P[i][1]));
    }
    // Ньютон: двигаем параметр каждой точки к ближайшему месту кривой.
    u = u.map((t, i) => {
      const q = bez(...ctrl, t);
      const d = bezD(...ctrl, t);
      const dd = d[0] * d[0] + d[1] * d[1];
      if (!dd) return t;
      const nt = t - ((q[0] - P[i][0]) * d[0] + (q[1] - P[i][1]) * d[1]) / dd;
      return Math.max(0, Math.min(1, nt));
    });
  }
  if (!ctrl || err > maxErr) return null;
  let pr = 0;
  for (let i = 2; i < flat.length; i += 3) pr += flat[i];
  pr = Math.round((pr / (flat.length / 3)) * 100) / 100;
  const steps = Math.max(16, Math.min(160, Math.ceil(total / 4)));
  const pts = [];
  for (let i = 0; i <= steps; i++) {
    const q = bez(...ctrl, i / steps);
    pts.push(q[0], q[1], pr);
  }
  return { pts, err };
}

// ---------- Таблица ----------

export function tableCell(it, x, y) {
  if (x < it.x || y < it.y || x > it.x + it.w || y > it.y + it.h) return null;
  const c = Math.min(it.cols - 1, Math.floor(((x - it.x) / it.w) * it.cols));
  const r = Math.min(it.rows - 1, Math.floor(((y - it.y) / it.h) * it.rows));
  return { r, c };
}

export function cellBox(it, r, c) {
  const cw = it.w / it.cols;
  const rh = it.h / it.rows;
  return { x: it.x + c * cw, y: it.y + r * rh, w: cw, h: rh };
}

export function newTable(rows, cols, head) {
  const cells = [];
  for (let r = 0; r < rows; r++) {
    const row = [];
    for (let c = 0; c < cols; c++) row.push(r === 0 && head ? head[c] || '' : '');
    cells.push(row);
  }
  return cells;
}

// Добавить или убрать строку и столбец, не теряя набранного.
export function resizeTable(it, dr, dc) {
  const rows = Math.max(1, Math.min(30, it.rows + dr));
  const cols = Math.max(1, Math.min(12, it.cols + dc));
  if (rows === it.rows && cols === it.cols) return null;
  const cells = [];
  for (let r = 0; r < rows; r++) {
    const row = [];
    for (let c = 0; c < cols; c++) row.push(it.cells?.[r]?.[c] ?? '');
    cells.push(row);
  }
  const rh = it.h / it.rows;
  const cw = it.w / it.cols;
  return { ...it, rows, cols, cells, h: rh * rows, w: cw * cols };
}

// ---------- Отрисовка ----------

const FAMILY = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';

export function paintPoint(ctx, it) {
  const fs = it.fs || 18;
  const r = Math.max(3.5, fs * 0.22);
  ctx.save();
  ctx.strokeStyle = it.color;
  ctx.fillStyle = it.color;
  if (it.ox !== undefined) {
    ctx.globalAlpha = 0.75;
    ctx.lineWidth = Math.max(1.2, fs * 0.07);
    ctx.setLineDash([fs * 0.4, fs * 0.3]);
    ctx.beginPath();
    ctx.moveTo(it.x, it.y);
    ctx.lineTo(it.x, it.oy);
    ctx.moveTo(it.x, it.y);
    ctx.lineTo(it.ox, it.y);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
  }
  ctx.beginPath();
  ctx.arc(it.x, it.y, r, 0, Math.PI * 2);
  ctx.fill();
  ctx.textBaseline = 'top';
  if (it.label) fillRich(ctx, richRuns(it.label), it.x + r + 3, it.y - fs - r, fs, FAMILY);
  if (it.ox !== undefined) {
    if (it.lx) {
      const runs = richRuns(it.lx);
      const w = measureRich(ctx, runs, fs * 0.9, FAMILY);
      fillRich(ctx, runs, it.x - w / 2, it.oy + fs * 0.35, fs * 0.9, FAMILY);
    }
    if (it.ly) {
      const runs = richRuns(it.ly);
      const w = measureRich(ctx, runs, fs * 0.9, FAMILY);
      fillRich(ctx, runs, it.ox - w - fs * 0.4, it.y - fs * 0.5, fs * 0.9, FAMILY);
    }
  }
  ctx.restore();
}

// Штриховка: 1 — «/», -1 — «\\». Линии отсчитываем от начала листа, а не от
// области, тогда соседние куски сливаются в одну. Контура нет: его дают линии
// графика.
const HATCH = { step: 10, width: 1.6, alpha: 0.6, fill: 0.08 };
const MAX_HATCH = 4000; // площадь мог прислать кто угодно: рисовать миллион линий не станем

export function hatchLines(pts, dir, step = HATCH.step) {
  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
  for (let i = 0; i + 1 < pts.length; i += 2) {
    x0 = Math.min(x0, pts[i]);
    x1 = Math.max(x1, pts[i]);
    y0 = Math.min(y0, pts[i + 1]);
    y1 = Math.max(y1, pts[i + 1]);
  }
  // Линия — это x + dir·y = c; между соседними по нормали ровно step.
  const gap = step * Math.SQRT2;
  const ends = [x0 + dir * y0, x0 + dir * y1, x1 + dir * y0, x1 + dir * y1];
  const from = Math.ceil(Math.min(...ends) / gap);
  const to = Math.floor(Math.max(...ends) / gap);
  if (!(to - from < MAX_HATCH)) return [];
  const out = [];
  for (let n = from; n <= to; n++) out.push([n * gap - dir * y0, y0, n * gap - dir * y1, y1]);
  return out;
}

function paintHatch(ctx, it) {
  ctx.fillStyle = it.color;
  // Издали линии слились бы в рябь: вместо них ровная заливка той же густоты.
  const t = ctx.getTransform();
  const fine = HATCH.step * Math.hypot(t.a, t.b) < 4;
  const lines = fine ? [] : hatchLines(it.pts, it.hatch < 0 ? -1 : 1);
  ctx.globalAlpha = lines.length ? HATCH.fill : HATCH.fill + (HATCH.alpha * HATCH.width) / HATCH.step;
  ctx.fill();
  if (!lines.length) return;
  ctx.clip();
  ctx.beginPath();
  for (const [ax, ay, bx, by] of lines) {
    ctx.moveTo(ax, ay);
    ctx.lineTo(bx, by);
  }
  ctx.globalAlpha = HATCH.alpha;
  ctx.strokeStyle = it.color;
  ctx.lineWidth = HATCH.width;
  ctx.stroke();
}

export function paintArea(ctx, it) {
  const p = it.pts;
  if (!p || p.length < 6) return;
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(p[0], p[1]);
  for (let i = 2; i < p.length; i += 2) ctx.lineTo(p[i], p[i + 1]);
  ctx.closePath();
  if (it.hatch) {
    paintHatch(ctx, it);
    ctx.restore();
    return;
  }
  ctx.globalAlpha = 0.28;
  ctx.fillStyle = it.color;
  ctx.fill();
  ctx.globalAlpha = 0.6;
  ctx.strokeStyle = it.color;
  ctx.lineWidth = 1.2;
  ctx.lineJoin = 'round';
  ctx.stroke();
  ctx.restore();
}

export function paintTable(ctx, it0) {
  // Таблицу мог положить любой участник: размеры прижимаем, чтобы чужой
  // «миллион строк» не повесил отрисовку.
  const it = { ...it0, rows: Math.max(1, Math.min(30, it0.rows | 0)), cols: Math.max(1, Math.min(12, it0.cols | 0)) };
  const fs = it.fs || 18;
  ctx.save();
  ctx.fillStyle = 'rgba(255,255,255,0.92)';
  ctx.fillRect(it.x, it.y, it.w, it.h);
  const rh = it.h / it.rows;
  const cw = it.w / it.cols;
  ctx.fillStyle = 'rgba(37,99,235,0.07)';
  ctx.fillRect(it.x, it.y, it.w, rh);
  ctx.strokeStyle = '#94a3b8';
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let r = 0; r <= it.rows; r++) {
    ctx.moveTo(it.x, it.y + r * rh);
    ctx.lineTo(it.x + it.w, it.y + r * rh);
  }
  for (let c = 0; c <= it.cols; c++) {
    ctx.moveTo(it.x + c * cw, it.y);
    ctx.lineTo(it.x + c * cw, it.y + it.h);
  }
  ctx.stroke();
  ctx.fillStyle = it.color || '#1d1d1f';
  ctx.textBaseline = 'top';
  for (let r = 0; r < it.rows; r++) {
    for (let c = 0; c < it.cols; c++) {
      const text = String(it.cells?.[r]?.[c] ?? '');
      if (!text) continue;
      const runs = richRuns(text);
      let size = fs;
      // Длинное содержимое ужимаем, чтобы не вылезало из клетки.
      const w = measureRich(ctx, runs, size, FAMILY);
      if (w > cw - 8) size = Math.max(8, (size * (cw - 8)) / w);
      const tw = measureRich(ctx, runs, size, FAMILY);
      fillRich(ctx, runs, it.x + c * cw + (cw - tw) / 2, it.y + r * rh + (rh - size) / 2 - size * 0.05, size, FAMILY);
    }
  }
  ctx.restore();
}
