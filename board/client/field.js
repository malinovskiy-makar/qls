// Поле без границ: одна страница с признаком field в pageMeta. Координаты на
// ней любые, в том числе отрицательные. Здесь геометрия поля без DOM: куда
// положить новый блок, как нарезать поле на листы для PDF, заготовки осей.
// Доски из листов этим файлом не пользуются (кроме заготовок).

import { FIRST_PAGE, pageMetaOf } from './model.js';

export const isField = (doc) => !!pageMetaOf(doc).get(FIRST_PAGE)?.field;

// Место под решение ниже карточки задачи или скриншота: следующую задачу
// вплотную не кладём.
export const SOLVE_GAP = 320;

// Первое свободное место для блока w × h, если идти вниз от (x, y) по одной
// левой границе. boxes — рамки того, что уже лежит; tail — запас под рамкой.
export function findSpot(boxes, { x, y, w, h, gap = 32 }) {
  const near = boxes
    .filter((b) => b.x < x + w + gap && b.x + b.w > x - gap)
    .sort((a, b) => a.y - b.y);
  let top = y;
  for (const b of near) {
    if (b.y >= top + h + gap) break;
    top = Math.max(top, b.y + b.h + Math.max(gap, b.tail || 0));
  }
  return { x, y: top };
}

// Левая граница нового блока: видимый край или край блока, который уже стоит
// почти на нём, чтобы задачи шли ровным столбцом.
export function alignLeft(blocks, x, near) {
  let best = x;
  let d = near;
  for (const b of blocks) {
    if (Math.abs(b.x - x) < d) {
      d = Math.abs(b.x - x);
      best = b.x;
    }
  }
  return best;
}

// Где резать полосу [from, from + size] вдоль оси: там, где разрежем меньше
// всего записей; при равенстве — как можно дальше, чтобы листов было меньше.
function bestCut(spans, from, size) {
  const limit = from + size;
  const rest = spans.filter((s) => s[1] > from);
  if (!rest.some((s) => s[1] > limit)) return limit;
  let cut = limit;
  let cost = Infinity;
  const tries = [limit, ...rest.map((s) => s[1]).filter((v) => v > from + size * 0.4 && v <= limit)];
  for (const t of tries) {
    const c = rest.filter((s) => s[0] < t && s[1] > t).length;
    if (c < cost || (c === cost && t > cut)) {
      cost = c;
      cut = t;
    }
  }
  return cut;
}

// Немного не влезло (подпись оси, стрелка) — не режем, а уменьшаем лист: иначе
// на второй лист уезжали одна стрелка и буква Q.
const FIT = 1.3;

function slices(spans, size) {
  const out = [];
  let from = Math.min(...spans.map((s) => s[0]));
  for (let guard = 0; guard < 5000; guard++) {
    const end = Math.max(...spans.map((s) => s[1]));
    const to = end - from <= size * FIT ? Math.max(end, from + size) : bestCut(spans, from, size);
    out.push([from, to]);
    const rest = spans.filter((s) => s[1] > to);
    if (!rest.length) break;
    // Пустое место между записями пропускаем: пустых листов не бывает.
    from = Math.max(to, Math.min(...rest.map((s) => s[0])));
  }
  return out;
}

// Поле → листы w × h: сверху вниз полосами, в полосе слева направо. Каждый
// лист — { x, y, w, h }: кусок поля, который на него попадает (без повторов).
export function fieldTiles(boxes, w, h) {
  if (!boxes.length) return [];
  const out = [];
  for (const [y0, y1] of slices(boxes.map((b) => [b.y, b.y + b.h]), h)) {
    const row = boxes.filter((b) => b.y < y1 && b.y + b.h > y0);
    for (const [x0, x1] of slices(row.map((b) => [b.x, b.x + b.w]), w)) {
      const own = row.filter((b) => b.x < x1 && b.x + b.w > x0);
      const right = Math.min(x1, Math.max(...own.map((b) => b.x + b.w)));
      const bottom = Math.min(y1, Math.max(...own.map((b) => b.y + b.h)));
      out.push({ x: x0, y: y0, w: right - x0, h: bottom - y0 });
    }
  }
  return out;
}

// ---------- Заготовки ----------
//
// Обычные элементы доски (оси, линии, текст), их стирают и двигают как любые
// другие. Координаты — от левого верхнего угла блока TEMPLATE_W × TEMPLATE_H.

export const TEMPLATE_W = 440;
export const TEMPLATE_H = 340;
export const AXES_TEMPLATES = [
  ['pq', 'P, Q', 'Оси P и Q'],
  ['yx', 'Y, X', 'Оси Y и X'],
  ['sd', 'D, S', 'Оси, спрос и предложение'],
  ['costs', 'MC, AC', 'Оси и кривые MC, AC, AVC, AFC'],
];

const OX = 40; // начало координат внутри блока
const OY = 300;
const AXIS_X = 400;
const AXIS_Y = 10;

export function axesTemplate(kind, { color = '#1d1d1f', size = 2.5 } = {}) {
  const [v, h] = kind === 'yx' ? ['Y', 'X'] : ['P', 'Q'];
  const text = (t, x, y, c = color) => ({ kind: 'text', text: t, x, y, fs: 22, color: c });
  const line = (x0, y0, x1, y1, c) => ({ kind: 'shape', shape: 'line', dash: false, color: c, size, x0, y0, x1, y1 });
  const out = [
    { kind: 'shape', shape: 'axes', dash: false, color, size, x0: OX, y0: OY, x1: AXIS_X, y1: AXIS_Y },
    text(v, 8, 4),
    text(h, AXIS_X + 2, OY + 6),
  ];
  if (kind === 'sd') {
    out.push(line(70, 50, 340, 270, '#2563eb'), text('D', 348, 254, '#2563eb'));
    out.push(line(70, 270, 340, 50, '#dc2626'), text('S', 348, 34, '#dc2626'));
  }
  if (kind === 'costs') {
    // Одна и та же функция издержек, поэтому MC проходит через минимумы AVC и AC:
    // TC = 12 + 6q − q² + 0,08q³.
    const curves = [
      ['MC', '#dc2626', (q) => 6 - 2 * q + 0.24 * q * q],
      ['AC', '#2563eb', (q) => 12 / q + 6 - q + 0.08 * q * q],
      ['AVC', '#16a34a', (q) => 6 - q + 0.08 * q * q],
      ['AFC', '#7c3aed', (q) => 12 / q],
    ];
    const sx = 30;
    const sy = 25;
    for (const [name, c, f] of curves) {
      const pts = [];
      for (let i = 4; i <= 100; i++) {
        const q = i / 10;
        if (f(q) <= 10.6) pts.push(OX + q * sx, OY - f(q) * sy, 0.5);
      }
      out.push({ tool: 'pen', color: c, size, th: 0, sim: 0, q: 1, pts });
      out.push(text(name, OX + 10 * sx + 6, OY - f(10) * sy - 14, c));
    }
  }
  return out;
}
