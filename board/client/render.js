// Отрисовка элементов доски на canvas: линии пера, фигуры, текст, картинки,
// фон страницы. Координаты — страницы; преобразование ставит вызывающий.

import { paintGraphOn } from './graph.js';
import { FIGURE_SRC, FONT_FAMILY, layoutAi, layoutProblem } from './problem.js';
import { loadMath, mathPieces, mathReady, paintMath } from './math.js';
import { getStroke } from 'perfect-freehand';
import { PAGE_W, PAGE_H } from './model.js';
import { dropRepeats, kindOf, shapeSegments, shapeWidth, TEXT_LINE } from './geom.js';
import { fillRich, measureRich, paintArea, paintPoint, paintTable, richRuns } from './econ.js';

export function strokeOptions(s, last) {
  const marker = s.tool === 'marker';
  const pencil = s.tool === 'pencil';
  return {
    size: marker ? s.size * 3 : pencil ? s.size * 1.2 : s.size * 1.6,
    thinning: marker ? 0 : s.th,
    smoothing: 0.45,
    // Небольшое выравнивание: сильное скругляет углы графиков и портит
    // индексы, минусы и точки в формулах.
    streamline: s.th === 0 ? 0.15 : 0.25,
    simulatePressure: s.sim === 1,
    last,
  };
}

export function pointsOf(flat) {
  const out = new Array(flat.length / 3);
  for (let i = 0, j = 0; i < flat.length; i += 3, j++) out[j] = [flat[i], flat[i + 1], flat[i + 2]];
  return out;
}

export function outlinePath(outline) {
  const p = new Path2D();
  if (!outline.length) return p;
  p.moveTo(outline[0][0], outline[0][1]);
  for (let i = 1; i < outline.length - 1; i++) {
    const [x0, y0] = outline[i];
    const [x1, y1] = outline[i + 1];
    p.quadraticCurveTo(x0, y0, (x0 + x1) / 2, (y0 + y1) / 2);
  }
  p.closePath();
  return p;
}

// Сглаживание осевой линии. Три шага, той же логики, что в открытых движках
// (perfect-freehand, Google Ink Stroke Modeler), но своим кодом:
//  1. Между замерами пера ведём кривую, а не отрезок. На iPad браузер часто
//     отдаёт 60 замеров в секунду, при быстром письме между ними 10–20 пикселей,
//     и по отрезкам «е» и «о» выходили многоугольниками.
//  2. Точки ставим равномерно по длине (шаг ~1,2 пикселя экрана того масштаба,
//     на котором писали, — поле q у линии) и слегка сглаживаем.
//  3. Дрожь руки убираем широким окном, но только там, где оно почти не меняет
//     линию: ровный ход становится чистым, углы и мелкие буквы остаются.
// Концы линии остаются на месте.
export function smoothInk(pts, q = 1) {
  if (pts.length < 3) return pts;
  const out = resample(pts, Math.max(0.05, q * 1.2));
  if (out.length < 5) return out;
  const light = blur(blur(out, LIGHT), LIGHT);
  const wide = blur(blur(light, WIDE), WIDE);
  const calm = q * 0.45; // до такого отличия это дрожь
  const shape = q * 1.3; // от такого — уже форма буквы
  const mix = light.map((p, i) => {
    const d = Math.hypot(wide[i][0] - p[0], wide[i][1] - p[1]);
    return [0, 0, Math.max(0, Math.min(1, (shape - d) / (shape - calm)))];
  });
  const soft = blur(mix, WIDE); // переход без ступеньки
  return light.map((p, i) => {
    if (i === 0 || i === light.length - 1) return [out[i][0], out[i][1], wide[i][2]];
    const t = Math.min(mix[i][2], soft[i][2]);
    return [p[0] + (wide[i][0] - p[0]) * t, p[1] + (wide[i][1] - p[1]) * t, wide[i][2]];
  });
}

const LIGHT = [6 / 16, 4 / 16, 1 / 16];
const WIDE = [0.2, 0.18, 0.12, 0.07, 0.03]; // половина симметричного окна, сумма с зеркалом = 1

// Окно, у концов отражённое: концы не съёживаются.
function blur(pts, half) {
  const n = pts.length;
  const at = (i, k) => {
    if (i < 0) return 2 * pts[0][k] - pts[Math.min(n - 1, -i)][k];
    if (i >= n) return 2 * pts[n - 1][k] - pts[Math.max(0, 2 * n - 2 - i)][k];
    return pts[i][k];
  };
  return pts.map((p, i) => {
    const r = [p[0] * half[0], p[1] * half[0], p[2] * half[0]];
    for (let j = 1; j < half.length; j++) for (let k = 0; k < 3; k++) r[k] += half[j] * (at(i - j, k) + at(i + j, k));
    return r;
  });
}

// Равномерные точки на кривой Катмулла — Рома (центростремительной: на резких
// углах она не даёт петель и выбросов).
function resample(pts, step) {
  const src = pts.filter((p, i) => !i || p[0] !== pts[i - 1][0] || p[1] !== pts[i - 1][1]);
  if (src.length < 2) return [pts[0]];
  const out = [src[0]];
  let carry = 0;
  let prev = src[0];
  const walk = (p) => {
    let seg = Math.hypot(p[0] - prev[0], p[1] - prev[1]);
    while (carry + seg >= step) {
      const t = (step - carry) / seg;
      prev = [prev[0] + (p[0] - prev[0]) * t, prev[1] + (p[1] - prev[1]) * t, prev[2] + (p[2] - prev[2]) * t];
      out.push(prev);
      seg = Math.hypot(p[0] - prev[0], p[1] - prev[1]);
      carry = 0;
    }
    carry += seg;
    prev = p;
  };
  const mirror = (a, b) => [2 * a[0] - b[0], 2 * a[1] - b[1], a[2]];
  for (let i = 0; i < src.length - 1; i++) {
    const p1 = src[i];
    const p2 = src[i + 1];
    const len = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
    if (len > step * 1.5) {
      const p0 = src[i - 1] || mirror(p1, p2);
      const p3 = src[i + 2] || mirror(p2, p1);
      const a = Math.sqrt(Math.hypot(p1[0] - p0[0], p1[1] - p0[1]));
      const b = Math.sqrt(len);
      const c = Math.sqrt(Math.hypot(p3[0] - p2[0], p3[1] - p2[1]));
      const tangent = (k, u, v, w, d1, d2) => ((v[k] - u[k]) / d1 - (w[k] - u[k]) / (d1 + d2) + (w[k] - v[k]) / d2) * b;
      const m1 = [0, 1].map((k) => tangent(k, p0, p1, p2, a, b));
      const m2 = [0, 1].map((k) => tangent(k, p1, p2, p3, b, c));
      const n = Math.ceil(len / step);
      for (let j = 1; j < n; j++) {
        const t = j / n;
        const t2 = t * t;
        const t3 = t2 * t;
        const at = (k) => (2 * t3 - 3 * t2 + 1) * p1[k] + (t3 - 2 * t2 + t) * m1[k] + (3 * t2 - 2 * t3) * p2[k] + (t3 - t2) * m2[k];
        walk([at(0), at(1), p1[2] + (p2[2] - p1[2]) * t]);
      }
    }
    walk(p2);
  }
  const last = src[src.length - 1];
  const tail = out[out.length - 1];
  if (tail[0] !== last[0] || tail[1] !== last[1]) out.push(last.slice());
  return out;
}

export function inkPath(s, last, extra) {
  const raw = pointsOf(dropRepeats(s.pts));
  if (extra && extra.length) raw.push(...extra);
  const pts = smoothInk(raw, s.q || 1);
  const opts = strokeOptions(s, last);
  // Ручка непрозрачная: рисуем её не контуром, а самой осевой линией с круглыми
  // концами и толщиной по нажиму. Контур perfect-freehand при сильном
  // приближении давал «бусины» и белые треугольнички на резком развороте пера.
  if (!s.tool || s.tool === 'pen') return penPath(pts, opts, s.q || 1);
  return outlinePath(getStroke(pts, opts));
}

// Толщина ручки при нажиме pr — одна и та же вблизи и издали.
const penWidth = ({ size, thinning }, pr) => (thinning ? size * (1 - thinning * (1 - 2 * pr)) : size);

// Средняя толщина линии: издали её рисуют одной ломаной, и если толщина будет
// другой, при отдалении линия вдруг похудеет.
export function meanPenWidth(s) {
  const o = strokeOptions(s, true);
  let sum = 0;
  for (let i = 2; i < s.pts.length; i += 3) sum += s.pts[i];
  return Math.max(0.6 * (s.q || 1), penWidth(o, o.simulatePressure ? 0.7 : sum / (s.pts.length / 3)));
}

// Осевая линия ручки, разложенная на пачки одной толщины: каждая пачка — один
// Path2D из квадратичных кусков между серединами соседних точек.
function penPath(P, o, q) {
  const { thinning } = o;
  // Перо касается листа и набирает толщину за несколько пикселей: начало и конец
  // линии чуть тоньше, без «шляпки» на первой точке. Точки и короткие чёрточки не трогаем.
  const ramp = P.length > 40 && thinning ? 12 : 0;
  const widths = P.map((p, i) => {
    const w = penWidth(o, o.simulatePressure ? 0.7 : p[2]);
    const e = ramp ? Math.min(1, Math.min(i, P.length - 1 - i) / ramp) : 1;
    const edge = 0.8 + 0.2 * e * e * (3 - 2 * e);
    return Math.max(0.6 * q, w * edge);
  });
  const groups = new Map();
  const add = (w, fn) => {
    const key = Math.round(w * 20) / 20;
    let p = groups.get(key);
    if (!p) {
      p = new Path2D();
      groups.set(key, p);
    }
    fn(p);
  };
  if (P.length === 1) {
    add(widths[0], (p) => {
      p.moveTo(P[0][0], P[0][1]);
      p.lineTo(P[0][0] + 0.01, P[0][1]);
    });
  } else if (P.length === 2) {
    add((widths[0] + widths[1]) / 2, (p) => {
      p.moveTo(P[0][0], P[0][1]);
      p.lineTo(P[1][0], P[1][1]);
    });
  } else {
    // Кусок i: от середины (i-1,i) до середины (i,i+1) с вершиной в точке i;
    // первый и последний куски начинаются и кончаются в самих концах линии.
    for (let i = 1; i < P.length - 1; i++) {
      const a = i === 1 ? P[0] : [(P[i - 1][0] + P[i][0]) / 2, (P[i - 1][1] + P[i][1]) / 2];
      const b = i === P.length - 2 ? P[i + 1] : [(P[i][0] + P[i + 1][0]) / 2, (P[i][1] + P[i + 1][1]) / 2];
      add(widths[i], (p) => {
        p.moveTo(a[0], a[1]);
        p.quadraticCurveTo(P[i][0], P[i][1], b[0], b[1]);
      });
    }
  }
  const path = new Path2D();
  path.pen = [...groups.entries()];
  return path;
}

// Карандаш: тот же контур, но заливка «зерном» — шум с прозрачностью.
const grain = new Map();
function pencilFill(ctx, color) {
  let pat = grain.get(color);
  if (pat === undefined) {
    pat = null;
    try {
      const c = document.createElement('canvas');
      c.width = c.height = 64;
      const g = c.getContext('2d');
      const img = g.createImageData(64, 64);
      const [r, gg, b] = hexRgb(color);
      let seed = 7;
      for (let i = 0; i < img.data.length; i += 4) {
        seed = (seed * 16807) % 2147483647;
        img.data[i] = r;
        img.data[i + 1] = gg;
        img.data[i + 2] = b;
        img.data[i + 3] = 120 + (seed % 136);
      }
      g.putImageData(img, 0, 0);
      pat = ctx.createPattern(c, 'repeat');
    } catch {
      pat = null;
    }
    grain.set(color, pat);
  }
  return pat || color;
}

function hexRgb(hex) {
  const h = hex.replace('#', '');
  const n = parseInt(h.length === 3 ? h.replace(/./g, '$&$&') : h, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export function paintInk(ctx, s, path) {
  ctx.globalAlpha = s.tool === 'marker' ? 0.35 : 1;
  ctx.fillStyle = s.tool === 'pencil' ? pencilFill(ctx, s.color) : s.color;
  if (path.pen) {
    ctx.save();
    ctx.strokeStyle = s.color;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    for (const [w, p] of path.pen) {
      ctx.lineWidth = w;
      ctx.stroke(p);
    }
    ctx.restore();
  } else {
    ctx.fill(path);
  }
  ctx.globalAlpha = 1;
}

export function paintShape(ctx, it) {
  ctx.save();
  ctx.strokeStyle = it.color;
  ctx.lineWidth = shapeWidth(it);
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  const segs = shapeSegments(it);
  if (it.fill && it.shape === 'ellipse') {
    // Выколотая точка: линии графика под ней не видны.
    ctx.fillStyle = it.fill;
    ctx.beginPath();
    for (let j = 0; j < segs[0].length; j += 2) ctx.lineTo(segs[0][j], segs[0][j + 1]);
    ctx.fill();
  }
  segs.forEach((seg, i) => {
    // Пунктир — только у основной линии, наконечники стрелок сплошные.
    ctx.setLineDash(it.dash && (i === 0 || (it.shape === 'axes' && i < 2)) ? [it.size * 4, it.size * 3] : []);
    ctx.beginPath();
    ctx.moveTo(seg[0], seg[1]);
    for (let j = 2; j < seg.length; j += 2) ctx.lineTo(seg[j], seg[j + 1]);
    ctx.stroke();
  });
  ctx.restore();
}

// Подписи «Ровного графика» (font: 'hand') — ровным рукописным шрифтом. Холст сам
// шрифт не ждёт: первая такая подпись начинает загрузку, потом лист рисуется заново.
export const HAND_FAMILY = '"Shantell Sans", system-ui, sans-serif';
let handLoad = null;
const handWaiting = new Set();
let handReady = false;
export function loadHandFont() {
  // По знаку из каждого файла: латиница, кириллица, индексы.
  handLoad ||= Promise.resolve(globalThis.document?.fonts?.load('20px "Shantell Sans"', 'PЦ₁')).catch(() => {}).then(() => {
    handReady = true;
    for (const fn of handWaiting) fn();
    handWaiting.clear();
  });
  return handLoad;
}

// Ширина строки надписи — тем же шрифтом, которым её рисуем.
let ruler = null;
const widths = new Map();
export function textLineWidth(line, it) {
  const hand = it.font === 'hand';
  const key = `${hand ? (handReady ? 2 : 1) : 0}|${it.fs}|${line}`;
  let w = widths.get(key);
  if (w === undefined) {
    ruler ||= document.createElement('canvas').getContext('2d');
    w = measureRich(ruler, richRuns(line), it.fs, hand ? HAND_FAMILY : FONT_FAMILY);
    if (widths.size > 5000) widths.clear();
    widths.set(key, w);
  }
  return w;
}

export function paintText(ctx, it, onLoad) {
  const hand = it.font === 'hand';
  if (hand && !handReady) {
    if (onLoad) handWaiting.add(onLoad);
    loadHandFont();
  }
  ctx.save();
  ctx.fillStyle = it.color;
  ctx.textBaseline = 'top';
  // Q_d и P^* — индекс и степень (econ.js, richRuns).
  String(it.text || '').split('\n').forEach((line, i) => {
    fillRich(ctx, richRuns(line), it.x, it.y + i * it.fs * TEXT_LINE + it.fs * 0.1, it.fs, hand ? HAND_FAMILY : FONT_FAMILY);
  });
  ctx.restore();
}

// Картинки грузятся асинхронно; когда загрузится — onLoad перерисует лист.
const images = new Map();
export function imageFor(src, onLoad) {
  let rec = images.get(src);
  if (!rec) {
    // Только свои картинки: загруженные на сервер доски или встроенные в документ.
    // Чужой адрес в документе (его может положить любой участник) не грузим —
    // иначе по нему можно было бы узнавать адреса всех, кто открыл доску.
    // Рисунки задач каталога — только по точному адресу `/catalog/figure/<n>.svg`.
    if (!/^(assets\/[a-f0-9]{40}\.(jpg|png)|data:image\/(jpeg|png);base64,)/.test(String(src)) && !FIGURE_SRC.test(String(src))) {
      rec = { img: null, ok: false, failed: true };
      images.set(src, rec);
      return rec;
    }
    const img = new Image();
    rec = { img, ok: false, failed: false };
    img.onload = () => {
      rec.ok = true;
      onLoad();
    };
    img.onerror = () => {
      rec.failed = true;
      onLoad();
    };
    img.src = src;
    images.set(src, rec);
  }
  return rec;
}

export function paintImage(ctx, it, onLoad) {
  const rec = imageFor(it.src, onLoad);
  if (rec.ok) {
    ctx.drawImage(rec.img, it.x, it.y, it.w, it.h);
  } else {
    ctx.save();
    ctx.fillStyle = rec.failed ? '#fdecec' : '#f2f4f7';
    ctx.fillRect(it.x, it.y, it.w, it.h);
    ctx.restore();
  }
}

// Карточка задачи каталога. Вёрстка кэшируется по содержимому: её считают
// measureText на каждое слово, а лист перерисовывается на каждый штрих.
const layouts = new Map();
export function problemLayout(ctx, it) {
  // Формулы могли не успеть загрузиться: тогда вёрстку повторим с ними.
  const key = JSON.stringify([it.w, it.fs, it.title, it.text, it.parts, it.figs, it.ans, it.res, it.diff, it.test, it.head, !!it.tex && mathReady()]);
  const hit = layouts.get(it.id);
  if (hit && hit.key === key) return hit.layout;
  ctx.save();
  const layout = (it.kind === 'ai' ? layoutAi : layoutProblem)(it, (text, font) => {
    ctx.font = font;
    return ctx.measureText(text).width;
  }, mathPieces);
  ctx.restore();
  layouts.set(it.id, { key, layout });
  if (layouts.size > 500) layouts.delete(layouts.keys().next().value);
  return layout;
}

export function paintProblem(ctx, it, onLoad) {
  if (it.tex && !mathReady()) loadMath().then((ok) => ok && onLoad());
  const { ops, h } = problemLayout(ctx, it);
  const ai = it.kind === 'ai';
  const fs = it.fs || 15;
  ctx.save();
  ctx.beginPath();
  if (ctx.roundRect) ctx.roundRect(it.x, it.y, it.w, h, fs * 0.6);
  else ctx.rect(it.x, it.y, it.w, h);
  ctx.fillStyle = ai ? '#F2F8FC' : '#ffffff';
  ctx.fill();
  ctx.lineWidth = Math.max(1, fs * 0.08);
  ctx.strokeStyle = it.res ? (it.res.ok ? '#16a34a' : '#dc2626') : ai ? '#A6CFE8' : '#cbd5e1';
  ctx.stroke();
  // Полоска слева — карточка задачи отличается от вставленной картинки.
  ctx.fillStyle = '#0078BF';
  if (!ai) ctx.fillRect(it.x, it.y + fs * 0.6, fs * 0.22, h - fs * 1.2);
  ctx.textBaseline = 'top';
  for (const op of ops) {
    if (op.t === 'text') {
      ctx.font = op.font;
      ctx.fillStyle = op.color;
      // В условии после перевода из LaTeX остаются Q_d и P^* — рисуем индексом и степенью.
      if (/[_^]/.test(op.text) && op.font.startsWith('400 ')) {
        const px = parseFloat(/([\d.]+)px/.exec(op.font)?.[1] || fs);
        fillRich(ctx, richRuns(op.text), it.x + op.x, it.y + op.y, px, FONT_FAMILY);
      } else {
        ctx.fillText(op.text, it.x + op.x, it.y + op.y);
      }
    } else if (op.t === 'run') {
      ctx.font = op.font;
      ctx.fillStyle = op.color;
      ctx.textBaseline = 'alphabetic';
      ctx.fillText(op.text, it.x + op.x, it.y + op.y);
      ctx.textBaseline = 'top';
    } else if (op.t === 'math') {
      paintMath(ctx, op.piece, it.x + op.x, it.y + op.y, op.fs, op.color);
    } else if (op.t === 'rule') {
      ctx.fillStyle = op.color;
      ctx.fillRect(it.x + op.x, it.y + op.y, op.w, op.h);
    } else if (op.t === 'fig') {
      const rec = imageFor(op.src, onLoad);
      if (rec.ok) ctx.drawImage(rec.img, it.x + op.x, it.y + op.y, op.w, op.h);
      else {
        ctx.fillStyle = '#f2f4f7';
        ctx.fillRect(it.x + op.x, it.y + op.y, op.w, op.h);
      }
    } else if (op.t === 'rule') {
      ctx.fillStyle = '#e5e7eb';
      ctx.fillRect(it.x + fs, it.y + op.y, it.w - fs * 2, Math.max(1, fs * 0.06));
    }
  }
  ctx.restore();
}

// Нарисовать элемент. pathFor — кэш контуров линий (по id).
export function paintItem(ctx, it, pathFor, onLoad) {
  switch (kindOf(it)) {
    case 'ink':
      paintInk(ctx, it, pathFor(it));
      break;
    case 'shape':
      paintShape(ctx, it);
      break;
    case 'text':
      paintText(ctx, it, onLoad);
      break;
    case 'image':
      paintImage(ctx, it, onLoad);
      break;
    case 'problem':
    case 'ai':
      paintProblem(ctx, it, onLoad);
      break;
    case 'graph':
      paintGraphOn(ctx, it);
      break;
    case 'pt':
      paintPoint(ctx, it);
      break;
    case 'area':
      paintArea(ctx, it);
      break;
    case 'table':
      paintTable(ctx, it);
      break;
    default:
  }
}

// Фон поля без границ: видимый кусок rect разлинован от общего начала координат.
export function paintField(ctx, meta, z, rect) {
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(rect.x, rect.y, rect.w, rect.h);
  const bg = meta.bg || 'grid';
  if (bg === 'blank') return;
  let step = bg === 'lines' ? 40 : 25;
  while (step * z < 9) step *= 4; // издали клетка крупнее, иначе сплошная серая рябь
  const x0 = Math.ceil(rect.x / step) * step;
  const y0 = Math.ceil(rect.y / step) * step;
  const right = rect.x + rect.w;
  const bottom = rect.y + rect.h;
  ctx.beginPath();
  if (bg === 'dots') {
    const r = Math.max(1, 1.4 / z) / 2 + 0.6;
    ctx.fillStyle = '#cfd6df';
    for (let x = x0; x < right; x += step) for (let y = y0; y < bottom; y += step) ctx.rect(x - r, y - r, r * 2, r * 2);
    ctx.fill();
    return;
  }
  ctx.strokeStyle = '#e3e8ef';
  ctx.lineWidth = 1 / z;
  if (bg === 'grid') {
    for (let x = x0; x < right; x += step) {
      ctx.moveTo(x, rect.y);
      ctx.lineTo(x, bottom);
    }
  }
  for (let y = y0; y < bottom; y += step) {
    ctx.moveTo(rect.x, y);
    ctx.lineTo(right, y);
  }
  ctx.stroke();
}

// Фон страницы: белый лист, разлиновка, картинка (страница PDF).
export function paintPage(ctx, meta, z, onLoad, shadow = true) {
  ctx.fillStyle = '#ffffff';
  if (shadow) {
    ctx.shadowColor = 'rgba(0,0,0,0.08)';
    ctx.shadowBlur = 8;
  }
  ctx.fillRect(0, 0, PAGE_W, PAGE_H);
  ctx.shadowBlur = 0;
  if (meta.img) {
    const rec = imageFor(meta.img.src, onLoad);
    if (rec.ok) {
      // Вписываем по ширине листа, по центру по высоте.
      const k = Math.min(PAGE_W / meta.img.w, PAGE_H / meta.img.h);
      const w = meta.img.w * k;
      const h = meta.img.h * k;
      ctx.drawImage(rec.img, (PAGE_W - w) / 2, (PAGE_H - h) / 2, w, h);
    }
    return;
  }
  const bg = meta.bg || 'grid';
  if (bg === 'blank') return;
  ctx.strokeStyle = '#e3e8ef';
  ctx.fillStyle = '#cfd6df';
  ctx.lineWidth = 1 / z;
  ctx.beginPath();
  if (bg === 'grid') {
    for (let x = 25; x < PAGE_W; x += 25) {
      ctx.moveTo(x, 0);
      ctx.lineTo(x, PAGE_H);
    }
  }
  if (bg === 'grid' || bg === 'lines') {
    const step = bg === 'lines' ? 40 : 25;
    for (let y = bg === 'lines' ? 80 : 25; y < PAGE_H; y += step) {
      ctx.moveTo(0, y);
      ctx.lineTo(PAGE_W, y);
    }
    ctx.stroke();
  }
  if (bg === 'dots') {
    const r = Math.max(1, 1.4 / z) / 2 + 0.6;
    for (let x = 25; x < PAGE_W; x += 25) {
      for (let y = 25; y < PAGE_H; y += 25) {
        ctx.moveTo(x + r, y);
        ctx.arc(x, y, r, 0, Math.PI * 2);
      }
    }
    ctx.fill();
  }
}
