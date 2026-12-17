// Отрисовка элементов доски на canvas: линии пера, фигуры, текст, картинки,
// фон страницы. Координаты — страницы; преобразование ставит вызывающий.

import { paintGraphOn } from './graph.js';
import { FIGURE_SRC, layoutProblem } from './problem.js';
import { getStroke, getStrokePoints } from 'perfect-freehand';
import { PAGE_W, PAGE_H } from './model.js';
import { kindOf, shapeSegments, shapeWidth, TEXT_LINE } from './geom.js';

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

export function inkPath(s, last, extra) {
  const pts = pointsOf(s.pts);
  if (extra && extra.length) pts.push(...extra);
  const opts = strokeOptions(s, last);
  const path = outlinePath(getStroke(pts, opts));
  // Контур perfect-freehand на резком развороте пера (Apple Pencil шлёт точки
  // почти вплотную) заходит сам на себя, и при заливке там остаются белые
  // треугольнички — на экране и в PDF они выглядят как «прерывистая» линия.
  // Закрываем их второй заливкой: кружки по осевой линии чуть меньше её толщины.
  // Только у ручки: у маркера (полупрозрачный) и карандаша («зерно») вторая
  // заливка дала бы тёмные пятна.
  if (!s.tool || s.tool === 'pen') path.stamps = stampsPath(pts, opts);
  return path;
}

// Радиус в точке осевой линии — как его считает perfect-freehand (без концов).
function stampsPath(pts, o) {
  const spine = getStrokePoints(pts, o);
  const p = new Path2D();
  const { size, thinning } = o;
  let prev = spine.length ? spine[0].pressure : 0.5;
  for (const sp of spine) {
    let pr = sp.pressure;
    if (o.simulatePressure) {
      const sp2 = Math.min(1, sp.distance / size);
      pr = Math.min(1, prev + (Math.min(1, 1 - sp2) - prev) * (sp2 * 0.275));
    }
    prev = pr;
    const r = (thinning ? size * (0.5 - thinning * (0.5 - pr)) : size / 2) * 0.9;
    if (r <= 0) continue;
    p.moveTo(sp.point[0] + r, sp.point[1]);
    p.arc(sp.point[0], sp.point[1], r, 0, Math.PI * 2);
  }
  return p;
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
  ctx.fill(path);
  if (path.stamps) ctx.fill(path.stamps);
  ctx.globalAlpha = 1;
}

export function paintShape(ctx, it) {
  ctx.save();
  ctx.strokeStyle = it.color;
  ctx.lineWidth = shapeWidth(it);
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  const segs = shapeSegments(it);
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

export function paintText(ctx, it) {
  ctx.save();
  ctx.fillStyle = it.color;
  ctx.font = `${it.fs}px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;
  ctx.textBaseline = 'top';
  String(it.text || '').split('\n').forEach((line, i) => {
    ctx.fillText(line, it.x, it.y + i * it.fs * TEXT_LINE + it.fs * 0.1);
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
  const key = JSON.stringify([it.w, it.fs, it.title, it.text, it.parts, it.figs, it.ans, it.res, it.diff, it.test]);
  const hit = layouts.get(it.id);
  if (hit && hit.key === key) return hit.layout;
  ctx.save();
  const layout = layoutProblem(it, (text, font) => {
    ctx.font = font;
    return ctx.measureText(text).width;
  });
  ctx.restore();
  layouts.set(it.id, { key, layout });
  if (layouts.size > 500) layouts.delete(layouts.keys().next().value);
  return layout;
}

export function paintProblem(ctx, it, onLoad) {
  const { ops, h } = problemLayout(ctx, it);
  const fs = it.fs || 15;
  ctx.save();
  ctx.beginPath();
  if (ctx.roundRect) ctx.roundRect(it.x, it.y, it.w, h, fs * 0.6);
  else ctx.rect(it.x, it.y, it.w, h);
  ctx.fillStyle = '#ffffff';
  ctx.fill();
  ctx.lineWidth = Math.max(1, fs * 0.08);
  ctx.strokeStyle = it.res ? (it.res.ok ? '#16a34a' : '#dc2626') : '#cbd5e1';
  ctx.stroke();
  // Полоска слева — карточка задачи отличается от вставленной картинки.
  ctx.fillStyle = '#2563eb';
  ctx.fillRect(it.x, it.y + fs * 0.6, fs * 0.22, h - fs * 1.2);
  ctx.textBaseline = 'top';
  for (const op of ops) {
    if (op.t === 'text') {
      ctx.font = op.font;
      ctx.fillStyle = op.color;
      ctx.fillText(op.text, it.x + op.x, it.y + op.y);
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
      paintText(ctx, it);
      break;
    case 'image':
      paintImage(ctx, it, onLoad);
      break;
    case 'problem':
      paintProblem(ctx, it, onLoad);
      break;
    case 'graph':
      paintGraphOn(ctx, it);
      break;
    default:
  }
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
