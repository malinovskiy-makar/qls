// Подписи «ровного графика»: рукописные P, Q*, 120, MC₁ становятся текстом.
//
// Без DOM и без сети. Модуль делает две вещи: находит среди неузнанных штрихов
// группы, похожие на подписи (findLabels), и ставит на их место прочитанный
// текст (placeLabels). Кто читает — решает вызывающий: чтение приходит снаружи
// как { номер группы: строка }. Что не прочитано, остаётся рукописным.

import { plainText, richRuns } from './econ.js';
import { dropRepeats } from './geom.js';

const box = (it) => {
  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
  for (let i = 0; i + 1 < it.pts.length; i += 3) {
    x0 = Math.min(x0, it.pts[i]);
    x1 = Math.max(x1, it.pts[i]);
    y0 = Math.min(y0, it.pts[i + 1]);
    y1 = Math.max(y1, it.pts[i + 1]);
  }
  return { x0, y0, x1, y1 };
};
const join = (a, b) => ({ x0: Math.min(a.x0, b.x0), y0: Math.min(a.y0, b.y0), x1: Math.max(a.x1, b.x1), y1: Math.max(a.y1, b.y1) });
const ext = (b) => Math.max(b.x1 - b.x0, b.y1 - b.y0);

// Прямые отрезки осей из ответа neatGraph: [x0, y0, x1, y1].
function axesOf(add) {
  const out = [];
  for (const a of add) {
    if (a.kind !== 'shape') continue;
    if (a.shape === 'axes') out.push([a.x0, a.y0, a.x1, a.y0], [a.x0, a.y0, a.x0, a.y1]);
    else if (a.shape === 'arrow') out.push([a.x0, a.y0, a.x1, a.y1]);
  }
  return out;
}

const size = (b) => [b.x1 - b.x0, b.y1 - b.y0];

function frameOf(res) {
  const axes = axesOf(res.add);
  if (!axes.length) return null;
  return { axes, S: Math.sqrt(axes.slice(0, 2).reduce((m, a) => m * Math.hypot(a[2] - a[0], a[3] - a[1]), 1)) };
}

// Засечка на оси: короткая чёрточка поперёк оси.
function isTick({ b }, axes, S) {
  return axes.some(([x0, y0, x1, y1]) => {
    const flat = Math.abs(y1 - y0) < Math.abs(x1 - x0);
    const [w, h] = size(b);
    const [across, along] = flat ? [h, w] : [w, h];
    const d = flat ? [b.y0 - y0, b.y1 - y0] : [b.x0 - x0, b.x1 - x0];
    // За концом оси и у самого острия засечек нет: там буква или наконечник.
    const [lo, hi, mid] = flat ? [Math.min(x0, x1), Math.max(x0, x1) - 0.06 * S, (b.x0 + b.x1) / 2] : [Math.min(y0, y1) + 0.06 * S, Math.max(y0, y1), (b.y0 + b.y1) / 2];
    if (mid < lo || mid > hi) return false;
    // Висит с одной стороны оси — засечка, только если короткая: иначе это
    // бок буквы, написанной вплотную к оси (Q под ней, 1 слева).
    if ((d[0] > -0.015 * S || d[1] < 0.015 * S) && across > 0.04 * S) return false;
    return across < 0.11 * S && along < 0.025 * S && d[0] < 0.015 * S && d[1] > -0.015 * S;
  });
}

// Две части одной подписи: рядом по строке, индекс или степень сбоку, дробь.
function together(a, b, S) {
  const [ha, hb] = [a.y1 - a.y0, b.y1 - b.y0];
  const tall = Math.max(ha, hb);
  const low = Math.min(ha, hb);
  const dx = Math.max(a.x0, b.x0) - Math.min(a.x1, b.x1);
  const dy = Math.max(a.y0, b.y0) - Math.min(a.y1, b.y1);
  // Части одной буквы: пересекаются или почти касаются.
  if (dx < 0.006 * S && dy < 0.006 * S) return Math.max(ha, hb) < 1.9 * low || low < 0.7 * tall;
  // Знаки «=», «i», звёздочка над буквой: мелкое рядом с крупным.
  if (low < 0.55 * tall) return dx < Math.min(0.04 * S, 0.6 * tall) && dy < 0.02 * S;
  // Одна строка: больше половины высоты общая.
  return -dy > 0.5 * low && dx < Math.max(0.03 * S, Math.min(0.06 * S, 0.75 * low));
}

// Штрих почти прямой: путь не длиннее хорды больше чем на десятую.
function straight(p) {
  let len = 0;
  for (let i = 3; i + 1 < p.length; i += 3) len += Math.hypot(p[i] - p[i - 3], p[i + 1] - p[i - 2]);
  const n = p.length - (p.length % 3) - 3;
  return len < 1.1 * Math.hypot(p[n] - p[0], p[n + 1] - p[1]);
}

function outside(b, axes) {
  const [cx, cy] = [(b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2];
  const all = axes.flat();
  const xs = all.filter((_, i) => i % 2 === 0);
  const ys = all.filter((_, i) => i % 2 === 1);
  return cx < Math.min(...xs) || cx > Math.max(...xs) || cy < Math.min(...ys) || cy > Math.max(...ys);
}

// Знак «=»: две лежачие чёрточки одна над другой.
function equals(p, S) {
  if (p.items.length !== 2) return false;
  const [a, b] = p.items.map(box);
  const flat = [a, b].every((c) => c.x1 - c.x0 > 0.015 * S && c.x1 - c.x0 < 0.12 * S && c.y1 - c.y0 < 0.6 * (c.x1 - c.x0));
  const over = Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0);
  return flat && over > 0.5 * Math.min(a.x1 - a.x0, b.x1 - b.x0) && Math.abs(a.y0 + a.y1 - b.y0 - b.y1) > 0.012 * S;
}

// «P = 40» — одна надпись: к знаку равенства берём соседей слева и справа.
function besideEquals(p, q, S) {
  const [e, o] = p.eq ? [p.eq, q.box] : [q.eq, p.box];
  if (!e || (p.eq && q.eq)) return false;
  const y = (e.y0 + e.y1) / 2;
  const h = o.y1 - o.y0;
  const gap = Math.max(o.x0 - e.x1, e.x0 - o.x1);
  return y > o.y0 && y < o.y1 && h > 0.02 * S && gap < Math.max(0.05 * S, 1.2 * h) && gap > -0.02 * S;
}

// Дробь: число, черта, число — одно под другим.
function fraction(p, q, S) {
  const [a, b] = p.box.y0 < q.box.y0 ? [p, q] : [q, p];
  const over = Math.min(a.box.x1, b.box.x1) - Math.max(a.box.x0, b.box.x0);
  if (over < 0.5 * Math.min(a.box.x1 - a.box.x0, b.box.x1 - b.box.x0) || b.box.y0 - a.box.y1 > 0.03 * S) return false;
  return [...p.items, ...q.items].some((it) => {
    const c = box(it);
    const [w, h] = size(c);
    const y = (c.y0 + c.y1) / 2;
    return w > 0.03 * S && h < 0.35 * w && y > a.box.y0 + 0.02 * S && y < b.box.y1 - 0.02 * S && y > a.box.y1 - 0.02 * S && y < b.box.y0 + 0.02 * S;
  });
}

// Где стоит подпись. По этому чтение узнаёт, чего ждать: у концов осей P и Q,
// у засечек числа, у линий D, S, MC. up/right — имя оси, left/below — засечки.
function roleOf(b, axes, S) {
  const [cx, cy] = [(b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2];
  let role = null;
  for (const [x0, y0, x1, y1] of axes) {
    if (Math.abs(y1 - y0) < Math.abs(x1 - x0)) {
      const [lo, hi] = [Math.min(x0, x1), Math.max(x0, x1)];
      if (cx > hi - 0.1 * S && cx < hi + 0.3 * S && Math.abs(cy - y0) < 0.25 * S) return 'right';
      if (b.y0 > y0 - 0.03 * S && cy < y0 + 0.25 * S && cx > lo - 0.05 * S) role ||= 'below';
    } else {
      const [top, low] = [Math.min(y0, y1), Math.max(y0, y1)];
      if (cy < top + 0.06 * S && cy > top - 0.3 * S && Math.abs(cx - x0) < 0.25 * S) return 'up';
      if (b.x1 < x0 + 0.03 * S && cx > x0 - 0.3 * S && cy < low + 0.05 * S) role ||= 'left';
    }
  }
  return role || 'inside';
}

export function findLabels(items, res) {
  const frame = frameOf(res);
  if (!frame) return [];
  const { axes, S } = frame;
  const gone = new Set(res.remove);
  const parts = [];
  for (const it of items) {
    if ((it.kind || 'ink') !== 'ink' || it.tool === 'marker' || gone.has(it.id) || !it.pts || it.pts.length < 3) continue;
    const b = box(it);
    // Крупная буква бывает только снаружи осей, внутри такой штрих — часть рисунка.
    if (!Number.isFinite(ext(b)) || ext(b) > (outside(b, axes) ? 0.27 : 0.17) * S || isTick({ b }, axes, S)) continue;
    parts.push({ box: b, items: [it] });
  }
  for (let changed = true; changed;) {
    changed = false;
    for (let i = 0; i < parts.length; i++) {
      for (let j = i + 1; j < parts.length; j++) {
        if (parts[i].items[0].color !== parts[j].items[0].color || !(together(parts[i].box, parts[j].box, S) || fraction(parts[i], parts[j], S) || besideEquals(parts[i], parts[j], S) || equals({ items: [...parts[i].items, ...parts[j].items] }, S))) continue;
        const one = { box: join(parts[i].box, parts[j].box), items: parts[i].items.concat(parts[j].items), eq: parts[i].eq || parts[j].eq };
        if (equals(one, S)) one.eq = one.box;
        parts[i] = one;
        parts.splice(j--, 1);
        changed = true;
      }
    }
  }
  // Остатки наконечника у конца оси — не буква: они сидят на самой оси,
  // касаются её острия или это одна прямая чёрточка рядом с ним.
  const tips = axes.flatMap((a) => (Math.abs(a[3] - a[1]) < Math.abs(a[2] - a[0]) ? [[Math.max(a[0], a[2]), a[1], true]] : [[a[0], Math.min(a[1], a[3]), false]]));
  const head = ({ box: b, items: its }) => tips.some(([x, y, flat]) => {
    const [dx, dy] = [Math.abs((b.x0 + b.x1) / 2 - x), Math.abs((b.y0 + b.y1) / 2 - y)];
    if (flat ? dx < 0.05 * S && dy < 0.035 * S : dx < 0.035 * S && dy < 0.09 * S) return true;
    if (flat ? dy < 0.03 * S && b.x0 < x && b.x1 > x : dx < 0.03 * S && b.y0 < y && b.y1 > y) return true;
    return its.length === 1 && Math.hypot(dx, dy) < 0.12 * S && straight(dropRepeats(its[0].pts));
  });
  return parts
    .filter((g) => {
      if (head(g)) return false;
      const [w, h] = size(g.box);
      return h > 0.025 * S && h < (outside(g.box, axes) ? 0.28 : 0.2) * S && w < 0.6 * S;
    })
    .map((g, i) => ({ n: i + 1, ids: g.items.map((it) => it.id), color: g.items[0].color, box: g.box, role: roleOf(g.box, axes, S) }));
}

// Соседи по ряду не налезают друг на друга: раздвигаем поровну.
// row: [{ c — середина, half — половина размера }], меняет c на месте.
function spread(row, gap) {
  row.sort((a, b) => a.c - b.c);
  for (let pass = 0; pass < 8; pass++) {
    for (let i = 1; i < row.length; i++) {
      const over = row[i - 1].c + row[i - 1].half + gap - (row[i].c - row[i].half);
      if (over <= 0) continue;
      row[i - 1].c -= over / 2;
      row[i].c += over / 2;
    }
  }
}

const r1 = (v) => Math.round(v * 10) / 10;

// Кегль по высоте рукописной подписи: индекс и степень добавляют высоты, а
// одинокая строчная x ниже заглавной.
const tallOf = (text) => (/^[^/]+\/[^/]+$/.test(text) && !/[_^]/.test(text) ? 1.7
  : /^[acemnorsuvwxz]+$/.test(text) ? 0.5
    : /^[ygpq]$/.test(text) ? 0.66
      : 0.74 + (/_/.test(text) ? 0.25 : 0) + (/\^/.test(text) ? 0.12 : 0));
const fontOf = (text, h) => h / tallOf(text);
const isNumber = (text) => /^[-−(]?\d/.test(text);
// Подписи на ровном графике пишутся шрифтом Shantell Sans (static/fonts/):
// доска узнаёт их по полю font: 'hand'. Ширины букв, в сотых кегля, сняты с
// самого файла шрифта; чего в списке нет — как средняя буква.
const WIDE = new Map(Object.entries({
  27: "jil.,;:!·'′", 36: 'f/ ', 42: '1t()г', 48: 'crs?[]-*зсть', 54: 'FILSepvx{}Гвеёклрхчэя',
  66: 'DKRUVXdБКЛПХЭдий', 70: '02346789AHOQ<>=+−–×АИЙНОЦЪжыπ≤≥₽≈→', 78: 'GNДмф', 84: 'mwЫю', 93: '%∞ЖФшщMWМШЮЩ',
}).flatMap(([w, chars]) => [...chars].map((c) => [c, w / 100])));
const widthOf = (text, fs) => richRuns(text).reduce((w, r) => w + [...r.t].reduce((n, c) => n + (WIDE.get(c) ?? 0.6), 0) * (r.v ? 0.68 : 1), 0) * fs;
// Середина заглавной буквы от верха текста, в кеглях (paintText в render.js).
const CAP = 0.51;

// Прочитанные подписи — текстом, засечки — ровными. Меняет ответ neatGraph.
// texts: { номер группы: строка }; чего нет или null — остаётся от руки.
export function placeLabels(items, res, labels, texts) {
  const frame = frameOf(res);
  if (!frame) return res;
  const { axes, S } = frame;
  const remove = [...res.remove];
  const add = [...res.add];
  // Где линии и пунктиры упираются в ось: число ставим ровно напротив.
  const stops = axes.map(([x0, y0, x1, y1]) => {
    const flat = Math.abs(y1 - y0) < Math.abs(x1 - x0);
    const out = [];
    for (const a of res.add) {
      if (a.kind !== 'shape' || a.shape !== 'line') continue;
      for (const [x, y] of [[a.x0, a.y0], [a.x1, a.y1]]) if (Math.abs(flat ? y - y0 : x - x0) < 0.01 * S) out.push(flat ? x : y);
    }
    return { flat, at: flat ? y0 : x0, out };
  });
  const nearest = (list, v, reach) => list.reduce((m, z) => (Math.abs(z - v) < reach && (m === null || Math.abs(z - v) < Math.abs(m - v)) ? z : m), null);
  const gone = new Set(remove);
  for (const it of items) {
    if ((it.kind || 'ink') !== 'ink' || it.tool === 'marker' || gone.has(it.id) || !it.pts || it.pts.length < 3) continue;
    const b = box(it);
    const k = axes.findIndex((a) => isTick({ b }, [a], S));
    if (k < 0) continue;
    const { flat, at, out } = stops[k];
    const [w, h] = size(b);
    if ((flat ? h : w) < 0.02 * S) continue;
    const v = flat ? (b.x0 + b.x1) / 2 : (b.y0 + b.y1) / 2;
    const p = nearest(out, v, 0.035 * S) ?? v;
    if (!out.includes(p)) out.push(p);
    const d = 0.018 * S;
    const seg = flat ? [p, at - d, p, at + d] : [at - d, p, at + d, p];
    add.push({ kind: 'shape', shape: 'line', dash: false, color: it.color, size: it.size, x0: r1(seg[0]), y0: r1(seg[1]), x1: r1(seg[2]), y1: r1(seg[3]) });
    remove.push(it.id);
  }
  // Одинокая палочка внутри графика — скорее кусок рисунка, чем единица.
  const read = labels.filter((l) => typeof texts[l.n] === 'string' && plainText(texts[l.n]).trim()
    && (!/^[1lI|-]$/.test(texts[l.n].trim()) || outside(l.box, axes)));
  if (!read.length) return { ...res, remove, add };
  // Числа на графике одного кегля, буквы тоже: от этого он и выглядит ровным.
  // Кегль — средний из того, как писал сам человек, и чуть меньше.
  const own = (l) => 0.92 * fontOf(texts[l.n].trim(), l.box.y1 - l.box.y0);
  const middle = (list, spare) => {
    const all = list.map(own).sort((a, b) => a - b);
    return all.length ? Math.max(0.05 * S, Math.min(0.085 * S, all[(all.length - 1) >> 1])) : spare;
  };
  const nums = middle(read.filter((l) => isNumber(texts[l.n].trim())), 0.06 * S);
  const words = Math.max(nums, middle(read.filter((l) => !isNumber(texts[l.n].trim())), nums));
  const v = stops.find((s) => !s.flat);
  const h = stops.find((s) => s.flat);
  const put = [];
  for (const l of read) {
    const text = texts[l.n].trim();
    const common = isNumber(text) ? nums : words;
    // Мелкая пометка внутри рисунка остаётся мелкой.
    const fs = l.role === 'inside' && own(l) < 0.8 * common ? Math.max(0.035 * S, own(l)) : common;
    const w = widthOf(text, fs);
    let [cx, cy] = [(l.box.x0 + l.box.x1) / 2, (l.box.y0 + l.box.y1) / 2];
    let row = null;
    if (v && l.box.x1 < v.at + 0.03 * S && l.box.x1 > v.at - 0.25 * S) {
      // Слева от вертикальной оси: по правому краю и напротив своей засечки.
      cx = Math.min(l.box.x1, v.at - 0.03 * S) - w / 2;
      cy = nearest(v.out, cy, 0.07 * S) ?? cy;
      row = 'v';
    } else if (h && l.box.y0 > h.at - 0.03 * S && l.box.y0 < h.at + 0.2 * S) {
      cx = nearest(h.out, cx, 0.07 * S) ?? cx;
      cy = Math.max(cy, h.at + 0.03 * S + 0.4 * fs);
      row = 'h';
    }
    put.push({ l, text, fs, w, cx, cy, row });
    remove.push(...l.ids);
  }
  for (const side of ['v', 'h']) {
    const row = put.filter((t) => t.row === side).map((t) => ({ t, c: side === 'v' ? t.cy : t.cx, half: side === 'v' ? 0.42 * t.fs : t.w / 2 }));
    // Числа, записанные в две строки под осью, друг другу не мешают.
    const rows = side === 'v' ? [row] : [row.filter(({ t }) => t.cy < h.at + 0.1 * S), row.filter(({ t }) => t.cy >= h.at + 0.1 * S)];
    for (const r of rows) {
      spread(r, side === 'v' ? 0.12 * nums : 0.35 * nums);
      for (const { t, c } of r) t[side === 'v' ? 'cy' : 'cx'] = c;
    }
  }
  for (const t of put) add.push({ kind: 'text', text: t.text, x: r1(t.cx - t.w / 2), y: r1(t.cy - CAP * t.fs), fs: r1(t.fs), color: t.l.color, font: 'hand' });
  return { ...res, remove, add };
}
