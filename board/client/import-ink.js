// Фигуры из PDF (pdf-ink.js) → линии нашей доски.
//
// Штрих в чужом PDF — это залитый контур: видно, какой он формы, но нет ни хода
// пера, ни толщины. Здесь контур превращается обратно в осевую линию с нажимом,
// поэтому перенесённый почерк — обычные линии доски: их стирают по кусочку,
// красят, выравнивают в график. Что на штрих не похоже (закрашенная фигура,
// буква шрифта), остаётся контуром и уходит в картинку — решает import-pdf.js.
//
// Без DOM: проверяется тестами в node.

import { boundsOf } from './pdf-ink.js';

const dist = (a, b, c, d) => Math.hypot(a - c, b - d);

function toSegment(x, y, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const l = dx * dx + dy * dy;
  const t = l ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / l)) : 0;
  return dist(x, y, ax + dx * t, ay + dy * t);
}

// Контур → n точек через равные промежутки (последняя не повторяет первую).
function even(s, n) {
  const len = [0];
  for (let i = 2; i < s.length; i += 2) len.push(len[len.length - 1] + dist(s[i], s[i + 1], s[i - 2], s[i - 1]));
  const open = dist(s[0], s[1], s[s.length - 2], s[s.length - 1]);
  const total = len[len.length - 1] + open;
  if (!(total > 0)) return null;
  const pts = [...s, s[0], s[1]];
  len.push(total);
  const out = new Float64Array(n * 2);
  let j = 1;
  for (let i = 0; i < n; i++) {
    const d = (total * i) / n;
    while (len[j] < d) j++;
    const seg = len[j] - len[j - 1] || 1;
    const t = (d - len[j - 1]) / seg;
    out[i * 2] = pts[j * 2 - 2] + (pts[j * 2] - pts[j * 2 - 2]) * t;
    out[i * 2 + 1] = pts[j * 2 - 1] + (pts[j * 2 + 1] - pts[j * 2 - 1]) * t;
  }
  return { p: out, total };
}

export function areaOf(s) {
  let a = 0;
  for (let i = 0; i < s.length; i += 2) {
    const j = (i + 2) % s.length;
    a += s[i] * s[j + 1] - s[j] * s[i + 1];
  }
  return a / 2;
}

// Осевая линия одного контура: [x, y, толщина, …] или null, если это не штрих.
//
// Контур штриха идёт от кончика по одной стороне и возвращается по другой.
// Кончик — точка, от которой две половины контура идут рядом: перебираем все и
// берём ту, где они ближе всего. Потом точки двух сторон сводим в пары
// (выравнивание с узким окном: на изгибе внешняя сторона длиннее внутренней).
export function centerline(s) {
  if (s.length < 6) return null;
  const rough = even(s, 16);
  if (!rough) return null;
  // Толщина тонкой полоски: площадь / половина периметра. По ней — шаг точек.
  const thick = Math.max(1e-3, (2 * Math.abs(areaOf(s))) / rough.total);
  let n = Math.ceil(rough.total / Math.max(thick * 0.45, rough.total / 480));
  n = Math.max(24, n + (n % 2));
  const { p, total } = even(s, n);
  const h = n / 2;
  let tip = 0;
  let best = Infinity;
  const step = Math.max(1, Math.floor(h / 40)); // дальние пары смотрим через одну
  for (let i = 0; i < h; i++) {
    let c = 0;
    for (let k = step; k < h; k += step) {
      const a = ((i + k) % n) * 2;
      const b = ((i - k + n) % n) * 2;
      c += dist(p[a], p[a + 1], p[b], p[b + 1]);
      if (c >= best) break;
    }
    if (c < best) {
      best = c;
      tip = i;
    }
  }
  const at = (k, side) => ((((tip + side * k) % n) + n) % n) * 2;
  // Выравнивание сторон. cost[i][j]: точка i левой стороны против j правой.
  const band = Math.max(3, Math.ceil(h * 0.12));
  const W = band * 2 + 1;
  const cost = new Float64Array((h + 1) * W).fill(Infinity);
  const from = new Uint8Array((h + 1) * W);
  for (let i = 0; i <= h; i++) {
    const a = at(i, 1);
    for (let j = Math.max(0, i - band); j <= Math.min(h, i + band); j++) {
      const b = at(j, -1);
      const d = dist(p[a], p[a + 1], p[b], p[b + 1]);
      const q = i * W + (j - i + band);
      if (!i && !j) {
        cost[q] = d;
        continue;
      }
      const diag = i && j ? cost[q - W] : Infinity;
      const up = i && j - i + band + 1 < W ? cost[q - W + 1] : Infinity; // i-1, j
      const left = j && j - i + band ? cost[q - 1] : Infinity; // i, j-1
      const m = Math.min(diag, up, left);
      cost[q] = m + d;
      from[q] = m === diag ? 0 : m === up ? 1 : 2;
    }
  }
  // Толщина в точке оси — вписанный круг: до ближайшей точки контура рядом с
  // парой. Простое расстояние между точками пары на концах и изломах больше.
  const near = (x, y, q) => {
    let d = Infinity;
    for (let k = -4; k <= 4; k++) {
      const a = (((q / 2 + k) % n) + n) % n;
      const b = (a + 1) % n;
      d = Math.min(d, toSegment(x, y, p[a * 2], p[a * 2 + 1], p[b * 2], p[b * 2 + 1]));
    }
    return d;
  };
  const mid = [];
  let i = h;
  let j = h;
  while (i >= 0 && j >= 0) {
    const a = at(i, 1);
    const b = at(j, -1);
    const x = (p[a] + p[b]) / 2;
    const y = (p[a + 1] + p[b + 1]) / 2;
    mid.push([x, y, 2 * Math.min(near(x, y, a), near(x, y, b)), dist(p[a], p[a + 1], p[b], p[b + 1])]);
    if (!i && !j) break;
    const f = from[i * W + (j - i + band)];
    if (f === 0) {
      i--;
      j--;
    } else if (f === 1) i--;
    else j--;
  }
  mid.reverse();
  // На изломе вписанный круг проваливается до внутреннего угла: берём середину
  // по соседям, но не шире самой пары.
  const round = mid.map((m) => m[2]);
  for (let q = 1; q < mid.length - 1; q++) {
    const r = Math.min(3, q, mid.length - 1 - q);
    const win = round.slice(q - r, q + r + 1).sort((u, v) => u - v);
    mid[q][2] = Math.max(round[q], Math.min(mid[q][3], win[r]));
  }
  // Концы круглые: ось начинается там, где круг уже достаёт до кончика.
  const cut = (list) => {
    let k = 0;
    while (k < list.length - 1 && dist(list[k][0], list[k][1], list[0][0], list[0][1]) < list[k][2] / 2) k++;
    return k;
  };
  const k0 = cut(mid);
  const k1 = cut([...mid].reverse());
  let axis = mid.slice(k0, mid.length - k1).map((m) => [m[0], m[1], Math.max(m[2], thick * 0.3)]);
  if (axis.length < 2) {
    // Точка: пятно почти круглое.
    const b = boundsOf([s]);
    const w = Math.sqrt((4 * Math.abs(areaOf(s))) / Math.PI);
    if (Math.max(b.x1 - b.x0, b.y1 - b.y0) > w * 1.8) return null;
    return [(b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2, w];
  }
  // Проверка: полоска вокруг оси должна занять ту же площадь, что и контур.
  let sum = 0;
  let long = 0;
  for (let q = 1; q < axis.length; q++) {
    const l = dist(axis[q][0], axis[q][1], axis[q - 1][0], axis[q - 1][1]);
    long += l;
    sum += (l * (axis[q][2] + axis[q - 1][2])) / 2;
  }
  const w0 = axis[0][2];
  const w1 = axis[axis.length - 1][2];
  sum += (Math.PI * (w0 * w0 + w1 * w1)) / 8;
  axis = axis.flat();
  axis.fit = sum / Math.max(1e-9, sweptArea(s, thick, total));
  axis.long = long;
  axis.thick = thick;
  return axis;
}

// Сколько места занимает штрих: у петли со знаком площадь считается неверно
// (восьмёрка даёт ноль), поэтому для длинных контуров берём полупериметр на
// толщину только как запасной путь.
function sweptArea(s, thick, total) {
  return Math.max(Math.abs(areaOf(s)), (thick * total) / 2);
}

// ---------- Фигуры страницы → элементы доски ----------

// Линия → короче: убираем точки, которые почти лежат на соседнем отрезке.
// Считаем и толщину: плавное утолщение должно остаться.
export function thin(axis, tol) {
  const n = axis.length / 3;
  if (n < 3) return axis;
  const keep = new Uint8Array(n);
  keep[0] = keep[n - 1] = 1;
  const stack = [[0, n - 1]];
  while (stack.length) {
    const [a, b] = stack.pop();
    let far = 0;
    let at = -1;
    const [ax, ay, aw] = [axis[a * 3], axis[a * 3 + 1], axis[a * 3 + 2]];
    const [bx, by, bw] = [axis[b * 3], axis[b * 3 + 1], axis[b * 3 + 2]];
    const l = (bx - ax) ** 2 + (by - ay) ** 2;
    for (let i = a + 1; i < b; i++) {
      const x = axis[i * 3];
      const y = axis[i * 3 + 1];
      const t = l ? Math.max(0, Math.min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / l)) : 0;
      const d = Math.max(dist(x, y, ax + (bx - ax) * t, ay + (by - ay) * t), Math.abs(axis[i * 3 + 2] - (aw + (bw - aw) * t)) * 0.35);
      if (d > far) {
        far = d;
        at = i;
      }
    }
    if (far > tol) {
      keep[at] = 1;
      stack.push([a, at], [at, b]);
    }
  }
  const out = [];
  for (let i = 0; i < n; i++) if (keep[i]) out.push(axis[i * 3], axis[i * 3 + 1], axis[i * 3 + 2]);
  return out;
}

// Штрих на закрашенную фигуру не похож, если его толщина сравнима с длиной
// (кроме точки) или полоска вокруг оси не накрывает контур.
function isStroke(a) {
  if (!a) return false;
  if (a.length === 3 || a.fit === undefined) return true;
  if (a.fit < 0.7 || a.fit > 1.4) return false;
  return a.long > a.thick * 1.2;
}

// Одна «капсула»: точки пера внутри неё, [x, y, толщина, …]. Толщину и длину
// даёт пара «площадь и периметр», направление — главная ось контура.
function capsule(s) {
  const e = even(s, 32);
  if (!e) return null;
  const { p, total } = e;
  const area = Math.abs(areaOf(s));
  if (!(area > 0)) return null;
  const w = ((total / 2 - Math.sqrt(Math.max(0, (total * total) / 4 - Math.PI * area))) * 2) / Math.PI;
  const len = Math.max(0, (total - Math.PI * w) / 2);
  if (len > w * 3) {
    const a = centerline(s);
    if (a && a.length > 6) {
      // Полукруги на концах — не ход пера: срезаем по половине толщины.
      let i = 0;
      let j = a.length - 3;
      while (i < j && dist(a[i], a[i + 1], a[0], a[1]) < w / 2) i += 3;
      while (j > i && dist(a[j], a[j + 1], a[a.length - 3], a[a.length - 2]) < w / 2) j -= 3;
      if (j > i) return a.slice(i, j + 3);
    }
  }
  let cx = 0;
  let cy = 0;
  for (let i = 0; i < 64; i += 2) {
    cx += p[i] / 32;
    cy += p[i + 1] / 32;
  }
  if (len < w * 0.4) return [cx, cy, w];
  let xx = 0;
  let xy = 0;
  let yy = 0;
  for (let i = 0; i < 64; i += 2) {
    xx += (p[i] - cx) ** 2;
    xy += (p[i] - cx) * (p[i + 1] - cy);
    yy += (p[i + 1] - cy) ** 2;
  }
  const t = Math.atan2(2 * xy, xx - yy) / 2;
  const dx = (Math.cos(t) * len) / 2;
  const dy = (Math.sin(t) * len) / 2;
  return [cx - dx, cy - dy, w, cx + dx, cy + dy, w];
}

const flip = (a) => {
  const out = [];
  for (let i = a.length - 3; i >= 0; i -= 3) out.push(a[i], a[i + 1], a[i + 2]);
  return out;
};

const nearContour = (s, x, y) => {
  let d = Infinity;
  for (let i = 0; i < s.length - 2; i += 2) d = Math.min(d, toSegment(x, y, s[i], s[i + 1], s[i + 2], s[i + 3]));
  return d;
};

// GoodNotes кладёт штрих цепочкой «капсул» между соседними точками пера: каждая
// следующая начинается на контуре предыдущей. iDroo — одним контуром.
// Возвращает оси штрихов или null — это не штрих.
export function inkOf(subs) {
  if (subs.length === 1) {
    const a = centerline(subs[0]);
    return isStroke(a) ? [[...a]] : null;
  }
  const out = [];
  let cur = null;
  let prev = null;
  let parts = 0;
  for (const s of subs) {
    let a = s.length >= 6 ? capsule(s) : null;
    if (!a) continue;
    if (cur && nearContour(prev, s[0], s[1]) < Math.max(a[2], cur[cur.length - 1]) * 0.6) {
      const n = cur.length;
      const d = (x, y) => dist(x, y, cur[n - 3], cur[n - 2]);
      const e = a.length;
      // Куда смотрела первая капсула, видно только по второй.
      if (parts === 1 && n > 3) {
        const head = Math.min(dist(cur[0], cur[1], a[0], a[1]), dist(cur[0], cur[1], a[e - 3], a[e - 2]));
        if (head < Math.min(d(a[0], a[1]), d(a[e - 3], a[e - 2]))) {
          cur = flip(cur);
          out[out.length - 1] = cur;
        }
      }
      if (d(a[e - 3], a[e - 2]) < d(a[0], a[1])) a = flip(a);
      // Общая точка двух капсул уже записана.
      const from = a.length > 3 && d(a[0], a[1]) < a[2] * 0.5 ? 3 : 0;
      for (let k = from; k < a.length; k++) cur.push(a[k]);
      parts++;
    } else {
      cur = a;
      out.push(cur);
      parts = 1;
    }
    prev = s;
  }
  return out.length ? out : null;
}

const median = (list) => {
  if (!list.length) return 0;
  const s = [...list].sort((a, b) => a - b);
  return s[s.length >> 1];
};

const light = (hex) => {
  const v = parseInt(hex.slice(1), 16);
  return Math.min(v >> 16, (v >> 8) & 255, v & 255) > 190;
};

// Подложка тетради: заливка во весь лист и линейка от края до края. У доски
// своя клетка, поэтому подложку не переносим.
function isPaper(b, W, H, sh) {
  const w = b.x1 - b.x0;
  const h = b.y1 - b.y0;
  if (w > W * 0.98 && h > H * 0.98) return light(sh.color);
  return light(sh.color) && ((w > W * 0.95 && h < 2) || (h > H * 0.95 && w < 2));
}

// Прямоугольник со сторонами вдоль листа (не вытянутый в линию).
function isBox(subs, b) {
  if (subs.length !== 1 || subs[0].length > 10) return false;
  const w = b.x1 - b.x0;
  const h = b.y1 - b.y0;
  return Math.max(w, h) < Math.min(w, h) * 12 && Math.abs(Math.abs(areaOf(subs[0])) - w * h) < w * h * 0.01;
}

// Рамка единичного квадрата после преобразования m — место картинки на листе.
export function cornersOf(m) {
  const xs = [m[4], m[4] + m[0], m[4] + m[2], m[4] + m[0] + m[2]];
  const ys = [m[5], m[5] + m[1], m[5] + m[3], m[5] + m[1] + m[3]];
  return { x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys) };
}

// Разобрать страницу: { inks, rest, images, texts }. rest — фигуры, которые
// линией не стали (их рисуют картинкой). order — порядок рисования. На доске в 70 тысяч линий это секунды: каждую
// тысячу фигур зовём pause, чтобы вкладка не замирала.
export async function parsePage(shapes, W, H, pause = null) {
  const page = { W, H, inks: [], rest: [], images: [], texts: [], skipped: 0 };
  for (let i = 0; i < shapes.length; i++) {
    if (pause && i % 1000 === 999) await pause(i / shapes.length);
    readOne(page, shapes[i], i);
  }
  // Закрашенное пятно во много раз толще почерка — рисунок, а не штрих.
  const usual = median(page.inks.filter((k) => k.alpha > 0.95).map((k) => k.w));
  const fat = new Map();
  page.inks = page.inks.filter((k) => {
    if (!k.blob || k.alpha < 0.95 || k.w <= usual * 12) return true;
    fat.set(k.blob, { ...k.blob, box: k.box, order: k.order });
    return false;
  });
  page.inks = page.inks.filter((k) => !fat.has(k.blob));
  page.rest.push(...fat.values());
  const covers = (x) => (x.x1 - x.x0) * (x.y1 - x.y0) > W * H * 0.8;
  const sheet = !isHuge(W, H);
  const full = page.rest.some((r) => covers(r.box)) || page.images.some((k) => covers(cornersOf(k.m)));
  // Писали поверх чужого листа (условия задач, слайд): лист — картинкой, а
  // линии сверху — линиями. Собирать его из букв и фигур — потерять вид.
  page.backdrop = sheet && (full || page.texts.length > 0 || page.rest.length > 20);
  // Черты дробей и рамки таблиц — часть листа, а не рукопись.
  if (page.backdrop) page.inks = page.inks.filter((k) => !ruled(k));
  // Обложка, скан, просто печатный лист: страница целиком уходит картинкой.
  page.asImage = page.backdrop && (page.inks.length < 12 || page.rest.length > page.inks.length);
  if (page.asImage) page.backdrop = false;
  else if (!page.backdrop) specks(page, usual);
  return page;
}

const MAX_REST = 60; // столько фигур ещё не жалко положить отдельными картинками

// Точки, запятые и кляксы на штрих не похожи, но и картинка каждой ни к чему: на
// доске iDroo их сотни, а сервер берёт 120 картинок за десять минут. Ставим
// короткую линию той же площади. Если крупных фигур слишком много, картинками
// остаются самые большие.
function specks(page, usual) {
  const side = (r) => Math.max(r.box.x1 - r.box.x0, r.box.y1 - r.box.y0);
  const bySize = page.rest.map(side).sort((a, b) => b - a);
  const limit = Math.max(usual * 5, isHuge(page.W, page.H) ? bySize[MAX_REST] || 0 : 0);
  page.rest = page.rest.filter((r) => {
    if (r.alpha < 0.95 || side(r) > limit) return true;
    const dots = r.subs.map((s) => (s.length >= 6 ? capsule(s) : null)).filter(Boolean);
    for (const axis of dots) page.inks.push({ axis, w: axis[2], even: true, color: r.color, alpha: r.alpha, order: r.order, at: r.at });
    return !dots.length;
  });
  page.inks.sort((a, b) => a.order - b.order);
}

// Ровная линия вдоль края листа.
function ruled(k) {
  const b = boundsOf([k.axis.filter((_, i) => i % 3 < 2)]);
  return Math.min(b.x1 - b.x0, b.y1 - b.y0) < k.w * 0.5 && Math.max(b.x1 - b.x0, b.y1 - b.y0) > k.w * 3;
}

// Столько пунктов не бывает у листа, только у полотна iDroo: вся доска одним листом.
export const isHuge = (W, H) => Math.max(W, H) > 2500;

function readOne(page, sh, order) {
  const { W, H } = page;
  if (sh.t === 'skip') {
    page.skipped += 1;
    return;
  }
  if (sh.t === 'image') {
    page.images.push({ ...sh, order });
    return;
  }
  if (sh.t === 'text') {
    const last = page.texts[page.texts.length - 1];
    // Куски одной строки: та же базовая линия, следующий начинается у конца.
    const gap = last ? sh.x - last.x1 : 0;
    if (last && last.color === sh.color && Math.abs(last.y - sh.y) < sh.fs * 0.1 && Math.abs(last.fs - sh.fs) < sh.fs * 0.1 && gap > -sh.fs * 0.3 && gap < sh.fs * 0.8) {
      if (gap > sh.fs * 0.18 && !/\s$/.test(last.text)) last.text += ' ';
      last.text += sh.text;
      last.x1 = sh.x1;
    } else page.texts.push({ ...sh, order });
    return;
  }
  if (sh.alpha < 0.02) return;
  const b = boundsOf(sh.subs);
  if (b.x1 < 0 || b.y1 < 0 || b.x0 > W || b.y0 > H) return;
  if (sh.t === 'fill' && isPaper(b, W, H, sh)) return;
  if (sh.t === 'stroke') {
    for (const s of sh.subs) {
      const axis = [];
      for (let i = 0; i < s.length; i += 2) axis.push(s[i], s[i + 1], sh.w);
      if (axis.length) page.inks.push({ axis, w: sh.w, even: true, dash: sh.dash, color: sh.color, alpha: sh.alpha, order, at: sh.at });
    }
    return;
  }
  const got = isBox(sh.subs, b) ? null : inkOf(sh.subs);
  if (!got) {
    page.rest.push({ ...sh, box: b, order });
    return;
  }
  for (const axis of got) {
    const ws = [];
    for (let i = 2; i < axis.length; i += 3) ws.push(axis[i]);
    page.inks.push({ axis, w: median(ws), even: false, color: sh.color, alpha: sh.alpha, order, at: sh.at, blob: sh, box: b });
  }
}

export const PAGE_WIDTH = 1000; // ширина листа доски (PAGE_W в model.js)
const PEN = 3.6; // толщина обычной ручки доски, единиц

// Во сколько раз увеличить. Обычный лист — до ширины листа доски. Огромное
// полотно (iDroo ужимает всю доску в один лист, у каждой доски свой масштаб) —
// так, чтобы почерк стал толщиной с нашу ручку.
export function scaleFor(page) {
  if (!isHuge(page.W, page.H)) return PAGE_WIDTH / page.W;
  const w = median(page.inks.filter((k) => k.alpha > 0.95).map((k) => k.w));
  return w > 0 ? PEN / w : PAGE_WIDTH / page.W;
}

const q4 = (v) => Math.round(v * 4) / 4; // четверти: в файле доски такое число вдвое короче

// Нажим из отношения толщины к средней.
const press = (r) => Math.max(0.0625, Math.min(1, Math.round(r * 16) / 32));

// Линия страницы → элемент доски (без id, page и t — их ставит import-pdf.js).
export function inkItem(k, z, dx, dy) {
  const marker = k.alpha < 0.95;
  const w = k.w * z;
  const at = (i) => [q4(k.axis[i] * z + dx), q4(k.axis[i + 1] * z + dy)];
  const n = k.axis.length;
  if (k.dash && !marker) {
    // Пунктир есть только у прямых фигур. Кривой пунктир станет сплошным.
    const [x0, y0] = at(0);
    const [x1, y1] = at(n - 3);
    const len = Math.hypot(x1 - x0, y1 - y0);
    let off = 0;
    for (let i = 3; i < n; i += 3) {
      const [x, y] = at(i);
      off = Math.max(off, Math.abs((x - x0) * (y1 - y0) - (y - y0) * (x1 - x0)) / (len || 1));
    }
    if (len > w && off < w) return { kind: 'shape', shape: 'line', dash: true, color: k.color, size: Math.round((w / 1.1) * 100) / 100, x0, y0, x1, y1 };
  }
  const line = thin(k.axis, k.w * 0.11);
  const size = Math.max(0.05, Math.round((w / (marker ? 3 : 1.6)) * 100) / 100);
  const pts = [];
  for (let i = 0; i < line.length; i += 3) {
    // Доска ведёт через точки плавную кривую, и у длинного прямого отрезка
    // (рамка, ось) она выгнулась бы дугой. Держим её точками у концов отрезка.
    if (i) {
      const [ax, ay, aw, bx, by, bw] = line.slice(i - 3, i + 3);
      const l = dist(ax, ay, bx, by);
      if (l > k.w * 5) {
        const pr = (u) => (k.even || marker ? 0.5 : press((aw + (bw - aw) * u) / k.w));
        for (const u of [(k.w * 1.5) / l, 1 - (k.w * 1.5) / l]) pts.push(q4((ax + (bx - ax) * u) * z + dx), q4((ay + (by - ay) * u) * z + dy), pr(u));
      }
    }
    // У ручки с th = 1 толщина = size · 1,6 · 2 · нажим.
    const pr = k.even || marker ? 0.5 : press(line[i + 2] / k.w);
    pts.push(q4(line[i] * z + dx), q4(line[i + 1] * z + dy), pr);
  }
  return {
    tool: marker ? 'marker' : 'pen',
    color: k.color,
    size,
    th: k.even || marker ? 0 : 1,
    // Шаг сглаживания: заметно меньше толщины, иначе скруглятся углы букв.
    q: Math.max(0.1, Math.round(w * 25) / 100),
    pts,
  };
}

export function textItem(t, z, dx, dy) {
  const fs = Math.round(t.fs * z * 10) / 10;
  return { kind: 'text', x: q4(t.x * z + dx), y: q4((t.y - t.fs * 0.98) * z + dy), text: t.text.trim(), fs, color: t.color };
}
