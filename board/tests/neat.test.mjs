// «Ровный график»: рисунок от руки → ровные оси, прямые, пунктиры, кривые.
// Рисунки здесь придуманы: линия с наклоном, дугой и дрожью, как от руки.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { neatGraph } from '../client/neat.js';

// ---------- Рука ----------

function rng(seed) {
  let s = seed;
  return () => {
    s = (s * 16807) % 2147483647;
    return s / 2147483647 - 0.5;
  };
}

// Линия пера через точки: шаг ~5, плавная дрожь wob, прогиб bow (доля длины).
function pen(id, points, { seed = 7, wob = 1.2, bow = 0, color = '#111111', ...rest } = {}) {
  const rnd = rng(seed * 7919 + 13);
  const ph = [rnd() * 6, rnd() * 6, rnd() * 6];
  const pts = [];
  let run = 0;
  for (let k = 0; k + 1 < points.length; k++) {
    const [a, b] = [points[k], points[k + 1]];
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    const n = Math.max(2, Math.round(len / 5));
    const [nx, ny] = [-(b[1] - a[1]) / len, (b[0] - a[0]) / len];
    for (let i = k ? 1 : 0; i <= n; i++) {
      const t = i / n;
      run += len / n;
      const d = wob * (Math.sin(run / 23 + ph[0]) + 0.5 * Math.sin(run / 9 + ph[1])) + bow * len * 4 * t * (1 - t);
      pts.push(a[0] + (b[0] - a[0]) * t + nx * d, a[1] + (b[1] - a[1]) * t + ny * d, 0.5);
    }
  }
  return { id, page: 'p1', t: 1, tool: 'pen', color, size: 2.5, th: 0.45, sim: 1, q: 1, pts, ...rest };
}

const arc = (f, a, b, n = 40) => Array.from({ length: n + 1 }, (_, i) => f(a + ((b - a) * i) / n));

function dashes(id, a, b, opts = {}) {
  const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
  const n = Math.round(len / 22);
  const at = (t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
  return Array.from({ length: n }, (_, i) => pen(`${id}${i}`, [at((i + 0.15) / n), at((i + 0.7) / n)], { seed: i + 3, wob: 0.6, ...opts }));
}

// Буквы: подпись P (палка и петля) и Q.
const letterP = (id, x, y, s = 22) => [
  pen(`${id}1`, [[x, y], [x + 1, y + s]], { wob: 0.4 }),
  pen(`${id}2`, arc((t) => [x + s * 0.5 * Math.sin(t), y + s * 0.28 - s * 0.28 * Math.cos(t)], 0, Math.PI, 12), { wob: 0.3 }),
];
const letterQ = (id, x, y, s = 22) => [
  pen(`${id}1`, arc((t) => [x + s * 0.5 * Math.cos(t), y + s * 0.5 * Math.sin(t)], 0, 6.2, 24), { wob: 0.3 }),
  pen(`${id}2`, [[x + 3, y + 3], [x + s * 0.7, y + s * 0.7]], { wob: 0.2 }),
];

const axesHand = (o = [100, 500], w = 400, h = 380, tilt = 0.05) => [
  pen('ay', [[o[0] + tilt * h, o[1] - h], o], { seed: 11, bow: 0.012 }),
  pen('ax', [[o[0] - 6, o[1] + 2], [o[0] + w, o[1] - tilt * w * 0.6]], { seed: 12, bow: -0.012 }),
  pen('hy', [[o[0] + tilt * h - 11, o[1] - h + 18], [o[0] + tilt * h, o[1] - h - 2], [o[0] + tilt * h + 12, o[1] - h + 17]], { wob: 0.3 }),
  pen('hx1', [[o[0] + w - 16, o[1] - tilt * w * 0.6 - 10], [o[0] + w, o[1] - tilt * w * 0.6]], { wob: 0.3 }),
  pen('hx2', [[o[0] + w, o[1] - tilt * w * 0.6], [o[0] + w - 17, o[1] - tilt * w * 0.6 + 11]], { wob: 0.3 }),
];

// ---------- Проверялки ----------

const of = (r, shape, dash = false) => r.add.filter((a) => a.shape === shape && !!a.dash === dash);
const slope = (l) => (l.y1 - l.y0) / (l.x1 - l.x0);
const near = (a, b, eps, msg) => assert.ok(Math.abs(a - b) <= eps, `${msg || ''}: ${a} и ${b}`);
const has = (l, x, y, eps = 0.35) => Math.min(Math.hypot(l.x0 - x, l.y0 - y), Math.hypot(l.x1 - x, l.y1 - y)) <= eps;
function meet(l, m) {
  const d = (l.x1 - l.x0) * (m.y1 - m.y0) - (l.y1 - l.y0) * (m.x1 - m.x0);
  const t = ((m.x0 - l.x0) * (m.y1 - m.y0) - (m.y0 - l.y0) * (m.x1 - m.x0)) / d;
  return [l.x0 + (l.x1 - l.x0) * t, l.y0 + (l.y1 - l.y0) * t];
}

// Где две линии пера пересеклись на самом деле, с учётом прогиба и дрожи.
function crossing(a, b) {
  for (let i = 0; i + 5 < a.pts.length; i += 3) {
    for (let j = 0; j + 5 < b.pts.length; j += 3) {
      const l = { x0: a.pts[i], y0: a.pts[i + 1], x1: a.pts[i + 3], y1: a.pts[i + 4] };
      const m = { x0: b.pts[j], y0: b.pts[j + 1], x1: b.pts[j + 3], y1: b.pts[j + 4] };
      const p = meet(l, m);
      const on = (q) => (p[0] - q.x0) * (p[0] - q.x1) <= 0 && (p[1] - q.y0) * (p[1] - q.y1) <= 0;
      if (on(l) && on(m)) return p;
    }
  }
  return null;
}

const D = pen('D', [[112, 170], [430, 470]], { seed: 21, bow: 0.03 });
const S = pen('S', [[108, 440], [440, 160]], { seed: 22, bow: 0.02 });
const E = crossing(D, S);
const market = () => [
  ...axesHand(), D, S,
  ...dashes('h', [112, E[1] - 6], [E[0], E[1] + 3]), ...dashes('v', [E[0] + 2, E[1]], [E[0] - 1, 486]),
  ...letterP('P', 70, 90), ...letterQ('Q', 520, 505),
];

// ---------- Проверки ----------

test('спрос и предложение: ровные оси, две прямые, проекции сходятся в равновесии', () => {
  const r = neatGraph(market());
  assert.equal(r.ok, true);
  assert.equal(r.reason, null);
  assert.ok(r.confidence > 0.8);
  const [ax] = of(r, 'axes');
  const lines = of(r, 'line');
  const dash = of(r, 'line', true);
  assert.equal(of(r, 'axes').length, 1);
  assert.equal(lines.length, 2);
  assert.equal(dash.length, 2);
  const e = meet(...lines);
  near(e[0], E[0], 6, 'равновесие по x осталось на месте');
  near(e[1], E[1], 6, 'равновесие по y осталось на месте');
  const h = dash.find((d) => d.y0 === d.y1);
  const v = dash.find((d) => d.x0 === d.x1);
  assert.ok(h && v, 'проекции строго по осям');
  assert.ok(has(h, ...e) && has(h, ax.x0, e[1]), 'горизонтальная: от равновесия до оси');
  assert.ok(has(v, ...e) && has(v, e[0], ax.y0), 'вертикальная: от равновесия до оси');
});

test('подписи остаются, линии и наконечники убираются', () => {
  const items = market();
  const r = neatGraph(items);
  const gone = new Set(r.remove);
  for (const id of ['P1', 'P2', 'Q1', 'Q2']) assert.ok(!gone.has(id), `подпись ${id} на месте`);
  for (const it of items) if (!/^[PQ]/.test(it.id)) assert.ok(gone.has(it.id), `${it.id} заменена`);
  assert.equal(gone.size, r.remove.length);
});

test('вход не меняется, у новых элементов нет id, page и t, цвет сохраняется', () => {
  const items = [...axesHand(), { ...D, color: '#dc2626' }];
  const copy = JSON.stringify(items);
  const r = neatGraph(items);
  assert.equal(JSON.stringify(items), copy);
  for (const a of r.add) assert.ok(!('id' in a) && !('page' in a) && !('t' in a));
  assert.equal(of(r, 'line')[0].color, '#dc2626');
  assert.equal(of(r, 'axes')[0].color, '#111111');
  assert.equal(of(r, 'line')[0].size, 2.5);
});

test('обе оси одним движением, буквой L', () => {
  const r = neatGraph([pen('L', [[118, 110], [100, 500], [500, 482]], { bow: 0.01 }), pen('D', [[112, 220], [400, 486]])]);
  assert.equal(r.ok, true);
  const [ax] = of(r, 'axes');
  const [d] = of(r, 'line');
  near(Math.min(d.x0, d.x1), ax.x0, 0.2, 'касание вертикальной оси');
  near(Math.max(d.y0, d.y1), ax.y0, 0.2, 'касание горизонтальной оси');
});

test('выравниваем, но не исправляем: наклон спроса вверх остаётся ошибкой ученика', () => {
  const r = neatGraph([...axesHand(), pen('a', [[150, 420], [420, 250]]), pen('b', [[150, 350], [420, 200]])]);
  const [a, b] = of(r, 'line').sort((p, q) => q.y0 - p.y0);
  near(slope(a), -170 / 270, 0.04, 'наклон первой');
  near(slope(b), -150 / 270, 0.04, 'наклон второй');
});

test('сдвиг кривой: почти параллельные прямые становятся параллельными', () => {
  const r = neatGraph([...axesHand(), pen('a', [[140, 440], [400, 220]]), pen('b', [[140, 360], [400, 148]])]);
  const [a, b] = of(r, 'line');
  near(slope(a), slope(b), 0.005, 'наклоны');
});

test('цена почти горизонтальна — становится горизонтальной и доходит до оси', () => {
  const r = neatGraph([...axesHand(), pen('p', [[110, 300], [430, 290]], { color: '#2563eb' })]);
  const [p] = of(r, 'line');
  assert.equal(p.y0, p.y1);
  assert.equal(Math.min(p.x0, p.x1), of(r, 'axes')[0].x0);
});

test('ломаная остаётся ломаной, звенья сходятся в вершине', () => {
  const r = neatGraph([...axesHand(), pen('k', [[113, 180], [230, 370], [440, 478]], { wob: 0.8 })]);
  const seg = of(r, 'line');
  assert.equal(seg.length, 2);
  const e = meet(...seg);
  near(e[0], 230, 6, 'вершина x');
  near(e[1], 370, 6, 'вершина y');
  assert.ok(has(seg[0], ...e) && has(seg[1], ...e));
});

test('парабола становится симметричной, вершина на месте', () => {
  const f = (x) => [x, 200 + ((x - 270) / 150) ** 2 * 270];
  const r = neatGraph([...axesHand(), pen('u', arc(f, 125, 415), { wob: 1.5 })]);
  const curve = r.add.find((a) => a.pts);
  assert.ok(curve, 'кривая распознана');
  assert.deepEqual([curve.tool, curve.th, curve.sim, curve.q], ['pen', 0, 0, 1]);
  let top = [0, Infinity];
  for (let i = 0; i < curve.pts.length; i += 3) if (curve.pts[i + 1] < top[1]) top = [curve.pts[i], curve.pts[i + 1]];
  near(top[0], 270, 8, 'вершина x');
  near(top[1], 200, 8, 'вершина y');
});

test('издержки: MC по-прежнему проходит через минимум AC', () => {
  const f = (x) => [x, 300 - ((x - 270) / 130) ** 2 * 90];
  const r = neatGraph([...axesHand(), pen('AC', arc(f, 150, 420), { wob: 1 }), pen('MC', arc((x) => [x, 400 - ((x - 170) / 100) ** 2 * 100], 130, 330), { wob: 1 })]);
  const curves = r.add.filter((a) => a.pts);
  assert.equal(curves.length, 2);
  for (const c of curves) {
    let d = Infinity;
    for (let i = 0; i < c.pts.length; i += 3) d = Math.min(d, Math.hypot(c.pts[i] - 270, c.pts[i + 1] - 300));
    assert.ok(d < 7, `кривая прошла в ${d} от минимума`);
  }
});

test('штриховка остаётся, маркер ложится на свою линию, стрелка сдвига становится ровной', () => {
  const hatch = Array.from({ length: 7 }, (_, i) => pen(`z${i}`, [[130 + i * 14, 300 + i * 13], [160 + i * 14, 240 + i * 13]], { seed: i + 1, wob: 0.5, color: '#2563eb' }));
  const marker = { ...pen('m', [[112, 180], [420, 470]]), tool: 'marker' };
  const shift = [pen('s1', [[300, 230], [370, 225]], { wob: 0.4 }), pen('s2', [[356, 215], [371, 225], [357, 236]], { wob: 0.2 })];
  const r = neatGraph([...axesHand(), D, ...hatch, marker, ...shift]);
  assert.equal(r.ok, true);
  for (const id of hatch.map((h) => h.id)) assert.ok(!r.remove.includes(id), id);
  for (const id of ['m', 's1', 's2']) assert.ok(r.remove.includes(id), id);
  const m = r.add.find((a) => a.tool === 'marker');
  assert.equal(m.color, marker.color);
  assert.ok(!('id' in m) && !('page' in m) && !('t' in m));
  const line = of(r, 'line')[0];
  for (let i = 0; i < m.pts.length; i += 3) {
    const f = (m.pts[i] - line.x0) / (line.x1 - line.x0);
    near(m.pts[i + 1], line.y0 + f * (line.y1 - line.y0), 1, 'маркер на прямой');
  }
  const [a] = of(r, 'arrow');
  near(a.y0, a.y1, 0.1, 'стрелка ровная');
  assert.ok(a.x1 > a.x0 && Math.abs(a.x1 - 371) < 8, 'остриё на месте');
});

test('буква у самого конца оси, скобка и знак «=» остаются, выноска становится ровной стрелкой', () => {
  const brace = pen('br', [[150, 440], [153, 452], [200, 455], [207, 466], [214, 455], [262, 452], [265, 440]], { wob: 0.3 });
  const same = [pen('e1', [[430, 210], [450, 209]], { wob: 0.2 }), pen('e2', [[430, 220], [450, 219]], { wob: 0.2 })];
  const note = [pen('n1', [[E[0] + 6, E[1] - 75], [E[0] + 2, E[1] - 14]], { wob: 0.3 }), pen('n2', [[E[0] - 6, E[1] - 26], [E[0] + 2, E[1] - 13], [E[0] + 11, E[1] - 25]], { wob: 0.2 })];
  const items = [...market().filter((it) => !/^Q/.test(it.id)), ...letterQ('Q', 514, 488), brace, ...same, ...note];
  const r = neatGraph(items);
  assert.equal(r.ok, true);
  for (const id of ['Q1', 'Q2', 'br', 'e1', 'e2']) assert.ok(!r.remove.includes(id), id);
  assert.equal(of(r, 'arrow').length, 1);
  assert.equal(of(r, 'line', true).length, 2);
});

test('нет осей или одни буквы — ничего не меняем', () => {
  const words = [];
  for (let i = 0; i < 12; i++) words.push(...letterP(`p${i}`, 100 + i * 34, 200 + (i % 3) * 3), ...letterQ(`q${i}`, 110 + i * 34, 260));
  const scribble = pen('s', arc((t) => [200 + 120 * Math.sin(t * 3.1), 200 + 90 * Math.cos(t * 4.3)], 0, 12, 300));
  for (const [items, reason] of [[[], 'empty'], [words, 'no-axes'], [[scribble], 'no-axes'], [[D, S], 'no-axes']]) {
    assert.deepEqual(neatGraph(items), { ok: false, remove: [], add: [], confidence: 0, reason });
  }
});

test('битые линии не роняют: одна точка, повторы, пустая, не числа', () => {
  const odd = [
    { id: 'a', tool: 'pen', color: '#000', size: 2, pts: [] },
    { id: 'b', tool: 'pen', color: '#000', size: 2, pts: [200, 300, 0.5] },
    { id: 'c', tool: 'pen', color: '#000', size: 2, pts: [200, 300, 0.5, 200, 300, 0.5, 200, 300, 0.5] },
    { id: 'd', tool: 'pen', color: '#000', size: 2, pts: [NaN, 1, 0.5, 5, 6, 0.5] },
    { id: 'e', kind: 'text', text: 'P', x: 1, y: 1, fs: 18, color: '#000' },
  ];
  assert.equal(neatGraph(odd).ok, false);
  const r = neatGraph([...odd, ...market()]);
  assert.equal(r.ok, true);
  assert.ok(!r.remove.some((id) => 'abcde'.includes(id)));
});

test('два графика рядом — у каждого свои оси', () => {
  const move = (it) => ({ ...it, id: `n${it.id}`, pts: it.pts.map((v, i) => (i % 3 === 0 ? v + 620 : v)) });
  const r = neatGraph([...market(), ...market().map(move)]);
  assert.equal(of(r, 'axes').length, 2);
  assert.equal(of(r, 'line').length, 4);
  assert.equal(of(r, 'line', true).length, 4);
});

test('оси поставлены инструментом: их не трогаем, линии от руки выравниваем по ним', () => {
  const ax = { id: 'A', kind: 'shape', shape: 'axes', x0: 100, y0: 500, x1: 500, y1: 120, color: '#111', size: 2.5 };
  const r = neatGraph([ax, D, S]);
  assert.equal(r.ok, true);
  assert.ok(!r.remove.includes('A'));
  assert.equal(of(r, 'axes').length, 0);
  assert.equal(of(r, 'line').length, 2);
});

test('график с отрицательной частью: две стрелки, хвосты осей целы', () => {
  const r = neatGraph([
    pen('y', [[300, 100], [296, 560]]), pen('x', [[80, 400], [560, 394]]),
    pen('u', arc((x) => [x, 480 - ((x - 330) / 100) ** 2 * 150], 180, 480), { wob: 1 }),
  ]);
  assert.equal(of(r, 'axes').length, 0);
  assert.equal(of(r, 'arrow').length, 2);
  near(Math.min(...of(r, 'arrow').map((a) => a.x0)), 80, 3, 'левый хвост');
});

test('место и масштаб не важны: отрицательные координаты, мелко и крупно', () => {
  for (const [k, dx, dy] of [[1, -3000, -5000], [0.4, 0, 0], [3, 100, -900]]) {
    const items = market().map((it) => ({ ...it, pts: it.pts.map((v, i) => (i % 3 === 0 ? v * k + dx : i % 3 === 1 ? v * k + dy : v)) }));
    const r = neatGraph(items);
    assert.equal(r.ok, true, `масштаб ${k}`);
    assert.deepEqual([of(r, 'axes').length, of(r, 'line').length, of(r, 'line', true).length], [1, 2, 2], `масштаб ${k}`);
  }
});

test('сто разных рук: оси, обе прямые и равновесие на месте', () => {
  let good = 0;
  for (let seed = 1; seed <= 100; seed++) {
    const rnd = rng(seed * 104729);
    const j = (v) => v + rnd() * 24;
    const o = [100, 500];
    const tilt = rnd() * 0.16;
    const items = axesHand(o, 400 + rnd() * 100, 380 + rnd() * 100, tilt);
    const a = [[j(125), j(190)], [j(420), j(450)]];
    const b = [[j(130), j(440)], [j(430), j(170)]];
    items.push(pen('a', a, { seed, bow: rnd() * 0.07, wob: 2 }), pen('b', b, { seed: seed + 500, bow: rnd() * 0.07, wob: 2 }));
    const want = crossing(items.at(-2), items.at(-1));
    const r = neatGraph(items);
    const lines = of(r, 'line');
    if (!r.ok || of(r, 'axes').length !== 1 || lines.length !== 2) continue;
    const e = meet(...lines);
    if (Math.hypot(e[0] - want[0], e[1] - want[1]) < 0.03 * 400) good++;
  }
  assert.ok(good >= 97, `ровно вышло ${good} из 100`);
});

test('скорость: 60 линий быстрее 100 мс', () => {
  const items = market();
  for (let i = 0; items.length < 60; i++) items.push(pen(`x${i}`, [[130 + i * 3, 200 + i * 9], [420 - i * 4, 260 + i * 6]], { seed: i + 40, color: i % 2 ? '#111111' : '#2563eb' }));
  neatGraph(items);
  const t = performance.now();
  neatGraph(items);
  assert.ok(performance.now() - t < 100, `${Math.round(performance.now() - t)} мс`);
});

test('линию прервали и продолжили: короткий кусок ушёл вбок, а выходит одна прямая', () => {
  const r = neatGraph([
    ...axesHand(),
    pen('d1', [[130, 192], [180, 234]], { wob: 0.8 }),
    pen('d2', [[180, 234], [206, 274], [300, 345], [400, 425]], { wob: 0.8 }),
    pen('price', [[108, 230], [480, 228]], { color: '#2563eb' }),
  ]);
  assert.equal(r.ok, true);
  const black = of(r, 'line').filter((l) => l.color === '#111111');
  assert.equal(black.length, 1);
  assert.ok(r.remove.includes('d1') && r.remove.includes('d2'));
});

test('настоящий излом из двух штрихов прямой не становится', () => {
  const r = neatGraph([
    ...axesHand(),
    pen('d1', [[130, 180], [230, 230]], { wob: 0.8 }),
    pen('d2', [[230, 230], [400, 440]], { wob: 0.8 }),
  ]);
  assert.equal(of(r, 'line').length, 2);
});

const circle = (id, x, y, r, turns = 1, opts = {}) => pen(id, arc((t) => [x + r * Math.cos(t), y + r * Math.sin(t)], 0, 6.28 * turns, 16 * turns), { wob: 0.3, ...opts });

test('выколотая точка: ровный кружок встаёт на пересечение, закрашенная — точкой', () => {
  const r = neatGraph([
    ...axesHand(),
    pen('s', [[130, 440], [400, 200]], { bow: 0.02 }),
    pen('d', [[130, 200], [400, 440]], { bow: 0.02 }),
    pen('d2', [[230, 160], [440, 347]], { bow: 0.01 }),
    circle('c1', 266, 322, 9),
    circle('c2', 336, 254, 6, 3),
  ]);
  const [s, d] = of(r, 'line');
  const [x, y] = meet(s, d);
  const [ring] = of(r, 'ellipse');
  near((ring.x0 + ring.x1) / 2, x, 1, 'центр кружка по x');
  near((ring.y0 + ring.y1) / 2, y, 1, 'центр кружка по y');
  near(ring.x1 - ring.x0, ring.y1 - ring.y0, 0.2, 'кружок ровный');
  const dot = r.add.find((a) => a.kind === 'pt');
  assert.ok(dot, 'закрашенная точка');
  assert.ok(r.remove.includes('c1') && r.remove.includes('c2'));
});

test('ноль и буква у оси точкой не становятся', () => {
  const r = neatGraph([...axesHand(), pen('d', [[130, 200], [400, 440]]), circle('zero', 80, 520, 9), circle('o', 420, 200, 10)]);
  assert.ok(!r.remove.includes('zero') && !r.remove.includes('o'));
  assert.equal(of(r, 'ellipse').length, 0);
});

test('хвостик за осью убирается, а подписанный остаётся', () => {
  const d = pen('d', [[130, 200], [440, 525]]);
  const bare = of(neatGraph([...axesHand(), d]), 'line')[0];
  const axes = (r) => of(r, 'axes')[0];
  const r1 = neatGraph([...axesHand(), d]);
  near(Math.max(bare.y0, bare.y1), Math.max(axes(r1).y0, axes(r1).y1), 0.3, 'конец на оси');
  const r2 = neatGraph([...axesHand(), d, ...letterP('mr', 455, 520)]);
  const kept = of(r2, 'line')[0];
  assert.ok(Math.max(kept.y0, kept.y1) > Math.max(axes(r2).y0, axes(r2).y1) + 8, 'подписанный хвост на месте');
});

test('пунктир доводится до оси и до пересечения', () => {
  const r = neatGraph([
    ...axesHand([100, 500], 400, 380, 0),
    pen('s', [[130, 440], [400, 200]]),
    pen('d', [[130, 200], [400, 440]]),
    ...dashes('v', [266, 360], [266, 420]),
    ...dashes('h', [170, 321], [230, 321]),
  ]);
  const [s, d] = of(r, 'line');
  const [x, y] = meet(s, d);
  const ax = of(r, 'axes')[0];
  const ds = of(r, 'line', true);
  assert.equal(ds.length, 2);
  for (const l of ds) assert.ok(has(l, x, y, 1), 'конец в равновесии');
  assert.ok(ds.some((l) => has(l, x, Math.max(ax.y0, ax.y1), 1)), 'до оси Q');
  assert.ok(ds.some((l) => has(l, Math.min(ax.x0, ax.x1), y, 1)), 'до оси P');
});

test('ось и линия с большим разрывом — одна ось и одна сплошная линия', () => {
  const r = neatGraph([
    pen('ay', [[100, 120], [102, 500]]),
    pen('ax1', [[98, 501], [270, 499]]),
    pen('ax2', [[330, 500], [500, 498]]),
    pen('d1', [[110, 180], [230, 300]], { wob: 0.6 }),
    pen('d2', [[270, 340], [400, 470]], { wob: 0.6 }),
  ]);
  const ax = of(r, 'axes')[0];
  assert.ok(Math.max(ax.x0, ax.x1) > 490, 'ось до конца');
  assert.equal(of(r, 'line').length, 1);
});

test('вторая половина линии с галочкой на конце — та же линия, пунктир идёт к своей точке', () => {
  const r = neatGraph([
    ...axesHand([100, 500], 400, 380, 0),
    pen('d1', [[120, 160], [262, 302]]),
    pen('d2', [[266, 306], [400, 440]]),
    pen('hook', [[380, 441], [401, 441], [401, 420]], { wob: 0.2 }),
    pen('s1', [[130, 440], [390, 180]], { color: '#2563eb' }),
    pen('s2', [[180, 440], [420, 200]]),
    ...dashes('p', [120, 330], [250, 330]),
  ]);
  const black = of(r, 'line').filter((l) => l.color !== '#2563eb');
  assert.equal(black.length, 2, 'спрос одной линией');
  const [x, y] = meet(...black);
  assert.ok(of(r, 'line', true).some((l) => has(l, x, y, 1)), 'пунктир до чёрного пересечения');
});

const poly = (r) => {
  const { pts } = r.add.find((a) => a.kind === 'area');
  return Array.from({ length: pts.length / 2 }, (_, i) => [pts[2 * i], pts[2 * i + 1]]);
};

test('закрашенная площадь остаётся закрашенной и встаёт углами в пересечения', () => {
  const area = { kind: 'area', id: 'cs', page: 'p', t: 1, color: '#facc15', pts: [106, 192, 258, 318, 104, 322] };
  const r = neatGraph([...axesHand([100, 500], 400, 380, 0), pen('d', [[100, 180], [420, 460]]), pen('p', [[100, 320], [420, 316]]), area]);
  assert.ok(r.remove.includes('cs'));
  const P = poly(r);
  const ax = of(r, 'axes')[0];
  const lines = of(r, 'line');
  const flat = lines.find((l) => l.y0 === l.y1);
  const d = lines.find((l) => l !== flat);
  assert.equal(P.length, 3);
  const o = Math.min(ax.x0, ax.x1);
  for (const [x, y] of [meet(d, flat), [o, flat.y0], [o, d.x0 < d.x1 ? d.y0 : d.y1]]) assert.ok(P.some((q) => Math.hypot(q[0] - x, q[1] - y) < 2.5), `угол ${x} ${y}`);
  assert.equal(r.add.find((a) => a.kind === 'area').color, '#facc15');
});

test('жирная точка-каракуля становится точкой, соседние линии целы', () => {
  const [x, y] = [270, 320];
  const blob = pen('b', arc((t) => [x + (12 - (t % 5)) * Math.cos(t), y + (12 - (t % 5)) * Math.sin(t)], 0, 31, 150).concat([[250, 335]]), { wob: 0.3 });
  const r = neatGraph([...axesHand([100, 500], 400, 380, 0), pen('s', [[120, 470], [420, 170]]), pen('d', [[120, 170], [420, 470]]), blob]);
  const lines = of(r, 'line');
  assert.equal(lines.length, 2);
  const dot = r.add.find((a) => a.kind === 'pt');
  const c = meet(...lines);
  near(dot.x, c[0], 1);
  near(dot.y, c[1], 1);
});

test('крутая парабола от руки: дрогнувшие места у осей её не ломают, вершина на месте', () => {
  // Левая ветвь круче правой, у оси рука споткнулась — так параболу и рисуют.
  const c = pen('c', [[100, 60], [112, 250], [136, 410], [148, 545], [156, 560], [176, 620], [200, 658], [222, 620], [230, 600], [254, 556], [290, 474], [302, 446], [336, 320], [400, 60]], { wob: 0.4 });
  const r = neatGraph([pen('ay', [[302, 50], [300, 660]]), pen('ax', [[-100, 552], [710, 548]]), c]);
  assert.equal(r.ok, true);
  const { pts: q } = r.add.find((a) => a.pts);
  let low = [0, 0];
  for (let i = 0; i < q.length; i += 3) if (q[i + 1] > low[1]) low = [q[i], q[i + 1]];
  near(low[0], 200, 6, 'вершина');
  near(low[1], 658, 8, 'вершина');
});

test('дрожащая ломаная с тупыми углами — прямые звенья, концы сходятся', () => {
  const r = neatGraph([
    ...axesHand([100, 500], 400, 380, 0),
    pen('k', [[100, 210], [190, 245], [330, 390], [385, 500]], { wob: 2.6, seed: 5 }),
  ]);
  const lines = of(r, 'line');
  assert.ok(r.remove.includes('k'));
  assert.equal(lines.length, 3);
  lines.sort((a, b) => Math.min(a.x0, a.x1) - Math.min(b.x0, b.x1));
  assert.ok(has(lines[1], lines[0].x1, lines[0].y1, 1) || has(lines[1], lines[0].x0, lines[0].y0, 1), 'звенья сходятся');
});

test('две дуги с впадиной (сложенная КПВ) — две кривые, а не одна сглаженная', () => {
  const r = neatGraph([
    ...axesHand([100, 500], 400, 380, 0),
    pen('kpv', [
      ...arc((t) => [100 + 110 * Math.sin(t), 330 - 120 * Math.cos(t)], 0, 1.25, 20),
      ...arc((t) => [204 + 110 * Math.sin(t), 500 - 200 * Math.cos(t)], 0.05, 1.57, 24),
    ], { wob: 0.4 }),
  ]);
  assert.ok(r.remove.includes('kpv'));
  assert.equal(r.add.filter((a) => a.tool === 'pen').length, 2);
});

test('редкий пунктир из длинных штрихов: до оси и до вершины, буквы у конца не мешают', () => {
  const r = neatGraph([
    ...axesHand([100, 500], 400, 380, 0),
    pen('a', [[100, 500], [400, 200]], { wob: 0.5 }),
    pen('b', [[100, 500], [290, 440], [400, 200]], { wob: 0.5 }),
    ...[[402, 210, 60], [400, 316, 26], [399, 382, 40], [398, 470, 30]].map(([x, y, l], i) => pen(`v${i}`, [[x, y], [x - 1, y + l]], { wob: 0.4 })),
    ...[[104, 14], [148, 14], [196, 16], [262, 54], [346, 52]].map(([x, l], i) => pen(`h${i}`, [[x, 200], [x + l, 201]], { wob: 0.4 })),
    pen('t1', [[414, 180], [410, 196]], { wob: 0.2 }),
    pen('t2', [[424, 178], [420, 198]], { wob: 0.2 }),
  ]);
  const ds = of(r, 'line', true);
  assert.equal(ds.length, 2);
  for (const l of ds) assert.ok(has(l, 400, 200, 14), 'до вершины');
  assert.ok(ds.some((l) => Math.abs(Math.min(l.x0, l.x1) - 100) < 3) && ds.some((l) => Math.abs(Math.max(l.y0, l.y1) - 500) < 3), 'до осей');
  assert.ok(!r.remove.includes('t1') && !r.remove.includes('t2'));
});

test('линия от оси с закорючкой на конце — линия, а не стрелка', () => {
  const r = neatGraph([
    ...axesHand([100, 500], 400, 380, 0),
    pen('l', [[100, 200], [270, 250]]),
    pen('c1', arc((t) => [276 + 8 * Math.cos(t), 252 + 8 * Math.sin(t)], 2.6, 5.4, 10), { wob: 0.1 }),
  ]);
  assert.equal(of(r, 'line').length, 1);
  assert.ok(!r.add.some((a) => a.shape === 'arrow'));
});

test('графики друг под другом: у каждого своя ось цены', () => {
  const one = (k, y) => [
    pen(`${k}y`, [[100, y], [101, y + 300]]),
    pen(`${k}x`, [[98, y + 300], [480, y + 301]], { seed: 4 }),
    pen(`${k}d`, [[110, y + 60], [340, y + 290]], { seed: 5 }),
  ];
  const r = neatGraph([...one('a', 40), ...one('b', 380)]);
  const axes = of(r, 'axes');
  assert.equal(axes.length, 2);
  for (const a of axes) assert.ok(Math.abs(a.y1 - a.y0) < 330, 'ось не длиннее своего графика');
  assert.equal(of(r, 'line').length, 2);
});

test('ось с наконечником одним росчерком — всё равно ось', () => {
  const r = neatGraph([
    pen('ay', [[100, 120], [102, 500]]),
    pen('ax', [[98, 500], [480, 503], [400, 488], [482, 503], [396, 516]], { wob: 0.6 }),
    pen('d', [[110, 180], [380, 450]]),
  ]);
  assert.equal(of(r, 'axes').length, 1);
  assert.ok(r.remove.includes('ax'));
});

test('постоянные издержки длиннее оси Q, но осью не становятся', () => {
  const r = neatGraph([
    pen('ay', [[100, 120], [102, 500]]),
    pen('ax', [[98, 500], [440, 501]]),
    pen('fc', [[101, 380], [560, 381]]),
    pen('tc', arc((x) => [x, 380 - (x - 100) * 0.35], 101, 520), { wob: 0.4 }),
  ]);
  const [ax] = of(r, 'axes');
  near(Math.max(ax.y0, ax.y1), 500, 6, 'ось внизу');
  assert.ok(of(r, 'line').some((l) => Math.abs(l.y0 - 380) < 6 && l.y0 === l.y1), 'FC осталась линией');
});

test('AFC: крутая ветвь, переходящая в пологую, сглаживается без лишних волн', () => {
  const r = neatGraph([
    ...axesHand([100, 500], 400, 380, 0),
    pen('afc', arc((t) => [112 + 370 * t, 490 - 26 / (t + 0.075)], 0, 1, 60), { wob: 1.6 }),
  ]);
  assert.ok(r.remove.includes('afc'));
  const c = r.add.find((a) => a.tool === 'pen');
  for (let i = 3; i < c.pts.length; i += 3) assert.ok(c.pts[i + 1] >= c.pts[i - 2] - 0.3, 'только вниз');
});

test('дроби и знаки «=» рядом с графиком пунктиром не становятся', () => {
  const zero = (id, x, y) => pen(id, arc((t) => [x + 8 * Math.cos(t), y + 9 * Math.sin(t)], 0, 6.2, 20), { wob: 0.2 });
  const bar = (id, x, y, l) => pen(id, [[x, y], [x + l, y + 1]], { wob: 0.2 });
  const text = [
    bar('e1', 330, 318, 14), bar('e2', 330, 326, 14),
    zero('z1', 368, 306), zero('z2', 386, 306), bar('f1', 358, 322, 40), zero('z3', 368, 338), zero('z4', 386, 338),
    bar('e3', 412, 318, 14), bar('e4', 412, 326, 14),
    zero('z5', 452, 306), zero('z6', 470, 306), bar('f2', 442, 322, 40), zero('z7', 452, 338), zero('z8', 470, 338),
  ];
  const r = neatGraph([
    ...axesHand([100, 500], 400, 380, 0),
    pen('s', [[104, 440], [330, 214]]), pen('d', [[104, 210], [380, 486]]),
    ...dashes('h', [108, 325], [212, 325]), ...text,
  ]);
  for (const t of text) assert.ok(!r.remove.includes(t.id), t.id);
  assert.equal(of(r, 'line', true).length, 1);
});


test('оси поставлены двумя линиями или стрелками: видны, сами не меняются', () => {
  for (const shape of ['line', 'arrow']) {
    const axis = (id, x0, y0, x1, y1) => ({ id, page: 'p1', kind: 'shape', shape, dash: false, color: '#111', size: 3, x0, y0, x1, y1 });
    const r = neatGraph([
      axis('v', 100, 500, 100, 120),
      axis('h', 500, 500, 100, 500),
      pen('d', [[130, 160], [440, 460]]),
      pen('s', [[130, 460], [440, 160]]),
    ]);
    assert.ok(r.ok, shape);
    assert.deepEqual([...r.remove].sort(), ['d', 's']);
    assert.equal(of(r, 'line').length, 2);
  }
});

test('прямой угол из линий вдали от рисунка осями не считается', () => {
  const line = (id, x0, y0, x1, y1) => ({ id, page: 'p1', kind: 'shape', shape: 'line', dash: false, color: '#111', size: 3, x0, y0, x1, y1 });
  const r = neatGraph([line('v', 100, 100, 100, 40), line('h', 100, 100, 160, 100), pen('d', [[600, 600], [900, 900]])]);
  assert.equal(r.ok, false);
});

// Живой рисунок с iPad 28.12: оси одной линией «Г», и каждая пачка пера повторяет
// прошлую. Путь вдвое длиннее рисунка, и осей было «не видно».
test('оси одной линией, записанные с повторами Safari, видны', () => {
  const twice = (it, size = 4) => {
    const p = [];
    for (let i = 0; i < it.pts.length; i += size * 3) p.push(...it.pts.slice(Math.max(0, i - size * 3), i + size * 3));
    return { ...it, pts: p.map((v, i) => (i % 3 === 2 ? v : Math.round(v * 10) / 10)) };
  };
  const res = neatGraph([
    twice(pen('ax', [[340, 95], [345, 215], [560, 225]], { seed: 3 })),
    twice(pen('d', [[365, 110], [520, 205]], { seed: 5 }), 3),
    twice(pen('s', [[365, 200], [515, 115]], { seed: 9 }), 5),
  ]);
  assert.equal(res.ok, true, res.reason);
  assert.equal(res.add.filter((it) => it.shape === 'line').length, 2);
});

// Оси одним росчерком, горизонталь у угла провисла, линии проведены из угла.
const oneMove = (extra = {}) => {
  const L = [[96, 130], [98, 300], [104, 480], [130, 488], [220, 506], [330, 508], [600, 500]];
  return [
    pen('L', extra.L ? extra.L(L) : L, { wob: 0.8 }),
    pen('d', [[92, 200], [250, 330], [420, 500]], { wob: 1 }),
    pen('s', [[106, 476], [330, 330], [560, 190]], { wob: 1 }),
  ];
};

test('оси одним росчерком: провисшая горизонталь, предложение выходит из начала координат', () => {
  const r = neatGraph(oneMove());
  const [a] = of(r, 'axes');
  assert.ok(a, r.reason);
  assert.equal(of(r, 'line').length, 2);
  assert.ok(of(r, 'line').some((l) => has(l, a.x0, a.y0)), 'линия из угла идёт из угла');
});

test('пачки точек, записанные дважды (Safari на iPad), осей не прячут', () => {
  const twice = (it) => {
    const pts = [];
    for (let i = 0; i < it.pts.length; i += 12) pts.push(...it.pts.slice(i, i + 12), ...it.pts.slice(i, i + 12));
    return { ...it, pts };
  };
  const r = neatGraph(oneMove().map(twice));
  assert.equal(of(r, 'axes').length, 1, r.reason);
  assert.equal(of(r, 'line').length, 2);
});

test('стрелка тем же движением, что и ось: крючком и с возвратом', () => {
  for (const [name, L] of [
    ['крючок', (P) => [[70, 160], ...P, [575, 530]]],
    ['с возвратом', (P) => [[70, 165], P[0], [122, 162], P[0], ...P.slice(1), [576, 476], [600, 500], [574, 528]]],
  ]) {
    const r = neatGraph(oneMove({ L }));
    const [a] = of(r, 'axes');
    assert.ok(a, `${name}: ${r.reason}`);
    near(a.x1, 600, 12, name);
    near(a.y1, 130, 12, name);
    assert.ok(r.remove.includes('L') && r.add.every((x) => x.shape), `${name}: крючок не остаётся`);
  }
});

test('ось и линия одним движением: линия не теряется', () => {
  const r = neatGraph([
    pen('all', [[100, 120], [100, 500], [330, 340], [560, 180]], { wob: 0.8 }),
    pen('x', [[98, 502], [600, 498]], { wob: 0.8 }),
    pen('d', [[100, 180], [420, 500]], { wob: 0.8 }),
  ]);
  assert.equal(of(r, 'axes').length, 1, r.reason);
  assert.equal(of(r, 'line').length, 2);
});

test('повёрнутый рисунок: наклон линий считается от осей', () => {
  const angles = (deg) => {
    const [c, n] = [Math.cos((deg * Math.PI) / 180), Math.sin((deg * Math.PI) / 180)];
    const spin = (it) => ({ ...it, pts: it.pts.map((v, i, p) => (i % 3 === 0 ? 300 + (v - 300) * c - (p[i + 1] - 300) * n : i % 3 === 1 ? 300 + (p[i - 1] - 300) * n + (v - 300) * c : v)) });
    const r = neatGraph([
      pen('v', [[100, 120], [100, 500]], { wob: 0.8 }), pen('h', [[100, 500], [520, 500]], { wob: 0.8 }),
      pen('d', [[100, 200], [480, 500]], { wob: 0.8 }), pen('s', [[108, 490], [470, 210]], { wob: 0.8 }),
    ].map(spin));
    assert.equal(of(r, 'line').length, 2, `${deg}: ${r.reason}`);
    return of(r, 'line').map(slope).sort((a, b) => a - b);
  };
  const flat = angles(0);
  for (const deg of [-12, 10]) angles(deg).forEach((k, i) => near(k, flat[i], 0.04, `поворот ${deg}`));
});

test('близкие параллельные линии не сливаются в одну через пунктир', () => {
  // Проекция равновесия проходит в нескольких единицах от второй точки.
  const [E1, x] = [[300, 300], [100, 500]];
  const r = neatGraph([
    pen('v', [[100, 60], [100, 500]], { wob: 0.6 }), pen('h', [[90, 500], [640, 500]], { wob: 0.6 }),
    pen('s', [[104, 398], [600, 150]], { wob: 0.6 }),
    pen('d', [[103, 142], [552, 500]], { wob: 0.6 }), pen('d2', [[104, 108], [592, 498]], { wob: 0.6 }),
    ...dashes('a', [x[0], E1[1]], E1), ...dashes('b', E1, [E1[0], x[1]]),
  ]);
  const down = of(r, 'line').filter((l) => slope(l) > 0).map((l) => l.y0 - slope(l) * (l.x0 - 100)).sort((a, b) => a - b);
  assert.equal(down.length, 2, r.reason);
  near(down[1] - down[0], 36, 12, 'сдвиг спроса на оси P');
});

test('ложная встреча не выбрасывает ровную линию', () => {
  // Третья линия проходит рядом с равновесием, но не через него.
  for (const off of [14, 20, 26]) {
    const r = neatGraph([
      pen('v', [[100, 60], [100, 500]], { wob: 0.4 }), pen('h', [[90, 500], [640, 500]], { wob: 0.4 }),
      pen('s', [[100, 440], [580, 120]], { wob: 0.4 }), pen('s2', [[100, 440 - off * 3], [560, 133 - off * 3]], { wob: 0.4 }),
      pen('d', [[100, 140], [600, 500]], { wob: 0.4 }), pen('p', [[100, 292 - off], [600, 292 - off]], { wob: 0.4 }),
      ...dashes('a', [100, 292], [316, 292]), ...dashes('b', [316, 296], [316, 500]),
    ]);
    for (const id of ['s', 's2', 'd', 'p']) assert.ok(r.remove.includes(id), `${off}: ${id} осталась от руки`);
    const steep = of(r, 'line').filter((l) => slope(l) < -0.2).map((l) => l.y0 - slope(l) * (l.x0 - 100)).sort((a, b) => a - b);
    near(steep[1] - steep[0], off * 3, 14, `${off}: расстояние между параллельными`);
  }
});

const frame = () => [pen('v', [[100, 60], [100, 500]], { wob: 0.6 }), pen('h', [[90, 500], [640, 500]], { wob: 0.6 })];

test('линия, обведённая туда-сюда одним росчерком, — одна прямая', () => {
  const r = neatGraph([...frame(), pen('d', [[262, 170], [246, 168], [321, 252], [383, 295], [398, 314], [371, 275], [320, 212], [302, 193], [275, 173], [437, 337]], { wob: 0.4 })]);
  const [l, ...more] = of(r, 'line');
  assert.ok(l && !more.length && r.remove.includes('d'), `линий: ${of(r, 'line').length}`);
  near(slope(l), 0.9, 0.12, 'наклон');
});

test('ломаная, обведённая туда-сюда, остаётся ломаной', () => {
  const [a, b, c] = [[104, 120], [240, 330], [560, 440]];
  const at = (p, q, t) => [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t];
  const aside = ([x, y], d) => [x + d, y - d];
  const back = (p, q) => [p, at(p, q, 0.4), aside(at(p, q, 0.15), 5), at(p, q, 0.65), aside(at(p, q, 0.35), 4), at(p, q, 0.95), aside(at(p, q, 0.6), 5), q];
  const r = neatGraph([...frame(), pen('k', [...back(a, b), ...back(b, c)], { wob: 0.8 })]);
  const L = of(r, 'line');
  assert.equal(L.length, 2);
  assert.ok(L.every((l) => has(l, ...b, 14)), 'звенья сходятся в изломе');
});

test('линии спроса от оси до оси — не штриховка', () => {
  const ids = ['a', 'b', 'c', 'd'];
  const r = neatGraph([...frame(), ...ids.map((id, i) => pen(id, [[102, 420 - 24 * i], [215 + 34 * i, 497]], { wob: 0.6 }))]);
  assert.deepEqual(ids.filter((id) => !r.remove.includes(id)), []);
  assert.equal(of(r, 'line').length, 4);
});

test('чёрточка у конца линии графика не делает её стрелкой', () => {
  const r = neatGraph([...frame(), pen('d', [[180, 330], [310, 512]], { wob: 0.6 }), pen('t', [[178, 316], [177, 324]], { wob: 0 })]);
  assert.ok(r.remove.includes('d'));
  assert.equal(of(r, 'line').length, 1);
});

test('кривая не улетает за рисунок', () => {
  const r = neatGraph([
    ...frame(), pen('d', [[230, 498], [610, 130]], { wob: 0.4 }), pen('s', [[102, 498], [520, 90]], { wob: 0.4 }),
    pen('red', [[108, 390], [104, 470], [112, 497], [190, 494], [232, 499], [250, 470], [330, 398], [430, 296], [424, 300]], { color: '#e02d15', wob: 1.2 }),
  ]);
  for (const a of r.add) if (a.pts) for (let i = 0; i < a.pts.length; i += 3) assert.ok(a.pts[i] > 80 && a.pts[i] < 460 && a.pts[i + 1] > 270 && a.pts[i + 1] < 525, `${a.pts[i]}, ${a.pts[i + 1]}`);
});

test('дуга от оси до оси сглаживается, хотя рядом с её концом другая линия', () => {
  const r = neatGraph([...frame(), pen('arc', arc((t) => [100 + 230 * Math.sin(t), 500 - 210 * Math.cos(t)], 0, 1.53)), pen('l', [[60, 236], [420, 610]], { color: '#e02d15', wob: 0.4 })]);
  assert.ok(r.remove.includes('arc') && r.add.some((a) => a.pts));
});

test('дуга, обведённая несколько раз, остаётся дугой', () => {
  const bow = (d) => arc((t) => [100 + (330 + d) * Math.sin(t), 500 - (300 + d) * Math.cos(t)], 0.55, 1.5, 24);
  const r = neatGraph([...frame(), pen('a', [...bow(0), ...bow(9).reverse(), ...bow(-6)], { wob: 0.4, color: '#3767eb' })]);
  assert.ok(r.remove.includes('a') && r.add.some((x) => x.pts), 'кривая, а не ломаная');
  assert.equal(of(r, 'line').length, 0);
});

test('маленькая закорючка на пересечении — точка, цифра у оси — нет', () => {
  const blob = (id, x, y) => pen(id, [[x - 4, y - 3], [x + 4, y - 2], [x - 3, y + 3], [x + 4, y + 4], [x - 2, y - 4]], { wob: 0, color: '#111111' });
  const cross2 = [pen('d', [[100, 140], [600, 500]], { wob: 0.4 }), pen('s', [[100, 440], [580, 120]], { wob: 0.4 })];
  const at = crossing(...cross2);
  const zero = pen('zero', arc((t) => [92 + 6 * Math.cos(t), 300 + 9 * Math.sin(t)], 0, 6.4, 16), { wob: 0 });
  const r = neatGraph([...frame(), ...cross2, blob('b', at[0], at[1]), pen('one', [[78, 291], [78, 309]], { wob: 0 }), zero]);
  assert.equal(r.add.filter((a) => a.kind === 'pt').length, 1, JSON.stringify([r.remove, r.add.map((a) => a.shape || a.kind || 'ink')]));
  assert.ok(r.remove.includes('b') && !r.remove.includes('zero') && !of(r, 'ellipse').length);
});

test('линию продолжили за осями отдельным штрихом — она одна', () => {
  const r = neatGraph([...frame(), pen('a', [[60, 560], [560, 110]], { wob: 0.4 }), pen('b', [[190, 443], [-90, 695]], { wob: 0.4 })]);
  assert.equal(of(r, 'line').length, 1);
  assert.ok(r.remove.includes('b') && has(of(r, 'line')[0], -90, 695, 14));
});

test('проекции двух соседних равновесий не смешиваются в одну', () => {
  const s = [[100, 460], [620, 200]];
  const [d, d2] = [[[100, 130], [600, 480]], [[100, 162], [560, 484]]].map((p, i) => pen(`d${i}`, p, { wob: 0.4 }));
  const up = pen('s', s, { wob: 0.4 });
  const [e, f] = [crossing(d, up), crossing(d2, up)];
  const r = neatGraph([...frame(), up, d, d2,
    ...[e, f].flatMap((p, i) => [...dashes(`h${i}`, [102, p[1]], p), ...dashes(`v${i}`, p, [p[0], 498])])]);
  const flat = of(r, 'line', true).filter((l) => Math.abs(l.y0 - l.y1) < 1).map((l) => l.y0).sort((a, b) => a - b);
  assert.equal(flat.length, 2);
  near(flat[1] - flat[0], Math.abs(e[1] - f[1]), 5, 'расстояние между ценами');
  assert.equal(of(r, 'line', true).length, 4);
});

test('волна штриховки вдоль линии остаётся штриховкой', () => {
  const wave = Array.from({ length: 22 }, (_, i) => [130 + 11 * i, 440 - 9 * i + (i % 2 ? -26 : 20)]);
  const r = neatGraph([...frame(), pen('w', wave, { wob: 0.3, color: '#5fb336' })]);
  assert.ok(!r.remove.includes('w'));
  assert.equal(of(r, 'line').length, 0);
});

test('стрелка одним росчерком становится стрелкой', () => {
  const r = neatGraph([...frame(), pen('a', [[180, 440], [320, 310], [286, 322], [320, 310], [308, 346]], { wob: 0.3 })]);
  assert.ok(r.remove.includes('a'));
  const [w] = r.add.filter((a) => a.shape === 'arrow');
  assert.ok(w && Math.hypot(w.x1 - 320, w.y1 - 310) < 10 && Math.hypot(w.x0 - 180, w.y0 - 440) < 10, JSON.stringify(w));
});

test('косо стоящие оси не поворачивают уровень, проведённый ровно', () => {
  const lean = (p) => { const a = 0.12; return [100 + (p[0] - 100) * Math.cos(a) - (p[1] - 500) * Math.sin(a), 500 + (p[0] - 100) * Math.sin(a) + (p[1] - 500) * Math.cos(a)]; };
  const r = neatGraph([pen('ay', [[100, 120], [100, 500]].map(lean), { wob: 0.6 }), pen('ax', [[100, 500], [500, 500]].map(lean), { wob: 0.6 }), pen('p', [[122, 330], [500, 330]], { wob: 0.5 })]);
  const [l] = of(r, 'line');
  assert.ok(r.ok && l);
  near(l.y0, l.y1, 0.5, 'уровень остался ровным');
});

test('пунктиры приходят в нарисованную точку, а не рядом с ней', () => {
  const [d, s] = [pen('d', [[104, 180], [560, 470]], { bow: -0.03, wob: 0.4 }), pen('s', [[104, 498], [420, 130]], { bow: 0.035, wob: 0.4 })];
  const at = crossing(d, s);
  const dot = pen('dot', [[at[0] - 5, at[1] - 4], [at[0] + 5, at[1] - 3], [at[0] - 4, at[1] + 4], [at[0] + 5, at[1] + 5], [at[0] - 3, at[1] - 5]], { wob: 0 });
  const r = neatGraph([...frame(), d, s, dot, ...dashes('h', [102, at[1] + 8], [at[0] - 6, at[1] + 7]), ...dashes('v', [at[0] + 13, at[1] + 8], [at[0] + 15, 498])]);
  const [p] = r.add.filter((a) => a.kind === 'pt');
  assert.ok(p, 'точка на месте');
  const D = of(r, 'line', true);
  assert.equal(D.length, 2);
  for (const l of D) assert.ok(has(l, p.x, p.y, 1), JSON.stringify([l, p]));
});

test('близкая параллельная копия линии — вторая линия, а не обводка', () => {
  const L = (id, dx, dy) => pen(id, [[130 + dx, 160 + dy], [330 + dx, 420 + dy]], { wob: 0.5, color: '#3767eb' });
  const two = neatGraph([...frame(), L('a', 0, 0), L('b', 22, 40)]);
  const [a, b] = of(two, 'line');
  assert.equal(of(two, 'line').length, 2);
  assert.ok(Math.abs(a.y0 + slope(a) * (300 - a.x0) - b.y0 - slope(b) * (300 - b.x0)) > 5, 'линии не легли одна на другую');
  const over = neatGraph([...frame(), L('a', 0, 0), L('b', 3, -3)]);
  assert.equal(of(over, 'line').length, 1);
});

test('маленький график сбоку получает свои оси', () => {
  const small = [pen('sv', [[470, 80], [470, 220]], { wob: 0.5 }), pen('sh', [[466, 220], [620, 220]], { wob: 0.5 }),
    pen('ha', [[459, 98], [470, 74], [482, 97]], { wob: 0.2 }), pen('hb', [[606, 209], [624, 220], [606, 231]], { wob: 0.2 }),
    pen('sd', [[474, 100], [590, 216]], { wob: 0.4 }), pen('ss', [[474, 214], [585, 95]], { wob: 0.4 })];
  const r = neatGraph([...frame(), pen('d', [[102, 180], [400, 498]], { wob: 0.4 }), pen('s', [[102, 470], [350, 230]], { wob: 0.4 }), ...small]);
  assert.equal(of(r, 'axes').length, 2);
  assert.ok(['sv', 'sh', 'sd', 'ss'].every((id) => r.remove.includes(id)));
});

test('точка-клякса на одной линии: пунктиры приходят точно в неё', () => {
  const blob = pen('dot', [[287, 288], [305, 292], [290, 301], [306, 284], [286, 296], [304, 300], [292, 284], [300, 303], [288, 290]], { wob: 0 });
  const r = neatGraph([...frame(), pen('d', [[102, 98], [500, 498]], { wob: 0.4 }), blob, ...dashes('h', [102, 301], [286, 303]), ...dashes('v', [306, 300], [308, 498])]);
  const [p] = r.add.filter((a) => a.kind === 'pt');
  assert.ok(p && r.remove.includes('dot'));
  const D = of(r, 'line', true);
  assert.equal(D.length, 2);
  for (const l of D) assert.ok(has(l, p.x, p.y, 1), JSON.stringify([l, p]));
});

test('цифры над пунктиром не мешают ему', () => {
  const d = pen('d', [[102, 98], [500, 498]], { wob: 0.4 });
  const five = (id, x) => pen(id, [[x + 12, 276], [x, 276], [x, 286], [x + 11, 289], [x + 9, 299], [x, 298]], { wob: 0.2 });
  const r = neatGraph([...frame(), d, five('n1', 160), five('n2', 215), pen('n3', [[262, 276], [262, 300]], { wob: 0.2 }), ...dashes('h', [104, 308], [308, 308])]);
  assert.equal(of(r, 'line', true).length, 1);
});

test('кривая, начатая у самого угла, выходит из начала координат', () => {
  const r = neatGraph([...frame(), pen('c', arc((t) => [112 + 400 * t, 500 - 300 * Math.sin(1.7 * t)], 0, 1))]);
  const c = r.add.find((a) => a.pts);
  const [o] = of(r, 'axes');
  assert.ok(c && Math.min(Math.hypot(c.pts[0] - o.x0, c.pts[1] - o.y0), Math.hypot(c.pts.at(-3) - o.x0, c.pts.at(-2) - o.y0)) < 1);
});

test('точка на самой оси держит начало крутой линии', () => {
  const ring = pen('o', arc((t) => [108 + 6 * Math.cos(t), 150 + 6 * Math.sin(t)], 0, 6.4, 24), { wob: 0 });
  const r = neatGraph([...frame(), ring, pen('mr', [[111, 157], [215, 498]], { wob: 0.4 }), pen('d', [[102, 240], [330, 498]], { wob: 0.4 })]);
  const [o] = of(r, 'axes');
  const steep = of(r, 'line').sort((a, b) => Math.abs(slope(b)) - Math.abs(slope(a)))[0];
  assert.ok(Math.abs(Math.min(steep.x0, steep.x1) - o.x0) < 1, JSON.stringify([steep, o]));
});

test('конец линии, дорисованный отдельным штрихом, доводит её до оси', () => {
  const r = neatGraph([...frame(), pen('d', [[102, 150], [408, 470]], { wob: 0.4 }), pen('e', [[408, 468], [421, 492], [416, 474], [430, 493]], { wob: 0.2 })]);
  const [d] = of(r, 'line');
  const [o] = of(r, 'axes');
  near(Math.max(d.y0, d.y1), o.y0, 1, 'линия дошла до оси');
});

test('вертикальный пунктир идёт к пересечению, где кончается горизонтальный', () => {
  const lines = [pen('a', [[108, 150], [215, 498]], { wob: 0.4 }), pen('b', [[102, 215], [290, 498]], { wob: 0.4 }), pen('c', [[102, 290], [290, 498]], { wob: 0.4 })];
  const at = crossing(lines[0], lines[2]);
  const r = neatGraph([...frame(), ...lines, ...dashes('h', [102, at[1] + 6], [at[0] - 14, at[1] + 7]), ...dashes('v', [at[0] - 10, at[1] + 14], [at[0] - 12, 498])]);
  const D = of(r, 'line', true);
  assert.equal(D.length, 2);
  const [h, v] = Math.abs(D[0].y1 - D[0].y0) < Math.abs(D[0].x1 - D[0].x0) ? D : [D[1], D[0]];
  near(Math.min(v.y0, v.y1), h.y0, 1, 'пунктиры сошлись углом');
});

test('крупная буква C на линии остаётся буквой', () => {
  const [d, s] = [pen('d', [[102, 120], [500, 498]], { wob: 0.4 }), pen('s', [[102, 460], [420, 130]], { wob: 0.4 })];
  const c = pen('c', arc((t) => [350 + 17 * Math.cos(t), 355 + 19 * Math.sin(t)], 0.45, 5.55, 20), { wob: 0 });
  const r = neatGraph([...frame(), d, s, c]);
  assert.ok(r.ok && !r.remove.includes('c'));
});

test('вторая проекция из двух коротких штрихов достраивается по первой', () => {
  const [d, s] = [pen('d', [[102, 180], [400, 498]], { wob: 0.4 }), pen('s', [[102, 330], [330, 100]], { wob: 0.4 })];
  const at = crossing(d, s);
  const r = neatGraph([...frame(), d, s, ...dashes('v', [at[0] + 1, at[1] + 8], [at[0] + 3, 498]), pen('q1', [[112, at[1] - 1], [126, at[1]]], { wob: 0.2 }), pen('q2', [[at[0] - 22, at[1]], [at[0] - 16, at[1] + 1]], { wob: 0.1 })]);
  assert.ok(r.remove.includes('q1') && r.remove.includes('q2'));
  assert.equal(of(r, 'line', true).length, 2);
});

test('две линии начаты из одного места у оси — на оси у них одна точка', () => {
  const r = neatGraph([pen('ay', [[150, 100], [100, 500]], { wob: 0.4 }), pen('ax', [[100, 500], [560, 500]], { wob: 0.4 }), pen('d', [[119, 302], [320, 498]], { wob: 0.4 }), pen('s', [[119, 300], [300, 60]], { wob: 0.4 })]);
  const L = of(r, 'line');
  assert.equal(L.length, 2);
  const start = (l) => (l.x0 < l.x1 ? l.y0 : l.y1);
  near(start(L[0]), start(L[1]), 1, 'общая точка на оси');
});

test('косой пунктир от излома к оси становится проекцией', () => {
  const r = neatGraph([...frame(), pen('d1', [[102, 160], [230, 330]], { wob: 0.4 }), pen('d2', [[232, 328], [500, 496]], { wob: 0.4 }), ...dashes('v', [234, 338], [272, 490])]);
  const D = of(r, 'line', true);
  assert.equal(D.length, 1);
  near(D[0].x0, D[0].x1, 0.5, 'пунктир вертикален');
  near((D[0].x0 + D[0].x1) / 2, 231, 16, 'и стоит под изломом');
});

test('пунктир, дорисованный почти чёрным пером, — один', () => {
  const [d, s] = [pen('d', [[102, 160], [480, 498]], { wob: 0.4 }), pen('s', [[102, 470], [400, 110]], { wob: 0.4 })];
  const at = crossing(d, s);
  const mid2 = (at[1] + 498) / 2;
  const r = neatGraph([...frame(), d, s, ...dashes('v', [at[0] + 6, at[1] + 6], [at[0] + 2, mid2]), ...dashes('w', [at[0] - 5, mid2 + 4], [at[0] - 4, 498], { color: '#2e2e2e' })]);
  assert.equal(of(r, 'line', true).length, 1);
});

test('короткая сплошная линия к оси пунктиром не становится', () => {
  const r = neatGraph([...frame(), pen('d', [[102, 130], [420, 498]], { wob: 0.4 }), pen('v', [[150, 187], [152, 498]], { wob: 0.3 }), pen('h', [[148, 186], [102, 187]], { wob: 0.2 }), pen('t', [[96, 160], [106, 160]], { wob: 0.1 }), pen('l', [[72, 166], [77, 161]], { wob: 0.1 })]);
  assert.equal(of(r, 'line', true).length, 0);
});

test('точка, обведённая дважды, — одна', () => {
  const blot = (id, dx, dy) => pen(id, [[-6, -4], [6, 0], [-5, 3], [5, -5], [-6, 5], [6, 4], [-4, -6], [5, 6], [-6, -1], [4, 1]].map(([x, y]) => [250 + x + dx, 293 + y + dy]), { wob: 0 });
  const r = neatGraph([...frame(), pen('d', [[102, 120], [420, 498]], { wob: 0.4 }), blot('p', 0, 0), blot('q', 7, 0), ...dashes('h', [104, 292], [240, 292])]);
  assert.equal(r.add.filter((a) => a.kind === 'pt').length, 1);
});

test('косые чёрточки вдали от осей остаются как есть', () => {
  const r = neatGraph([...frame(), pen('d', [[102, 160], [480, 498]], { wob: 0.4 }), pen('x1', [[300, 270], [306, 303]], { wob: 0.2 }), pen('x2', [[309, 318], [315, 352]], { wob: 0.2 }), pen('x3', [[318, 366], [323, 396]], { wob: 0.2 })]);
  assert.equal(of(r, 'line', true).length, 0);
});

test('пометка из штрихов внахлёст внутри области — не проекция', () => {
  const r = neatGraph([...frame(), pen('d', [[102, 160], [480, 498]], { wob: 0.4 }), pen('t', [[102, 160], [420, 158]], { wob: 0.4 }),
    pen('n1', [[300, 215], [304, 246]], { wob: 0.1 }), pen('n2', [[307, 224], [301, 248]], { wob: 0.1 }), pen('n3', [[302, 176], [303, 178]], { wob: 0 })]);
  assert.equal(of(r, 'line', true).length, 0);
});

// Спрос и предложение; области под спросом и над предложением — для штриховки.
const filled = (r) => r.add.filter((a) => a.kind === 'area' && a.hatch);
const sizeOf = (a) => { const P = []; for (let i = 0; i < a.pts.length; i += 2) P.push([a.pts[i], a.pts[i + 1]]); return Math.abs(P.reduce((m, p, i) => m + p[0] * P[(i + 1) % P.length][1] - P[(i + 1) % P.length][0] * p[1], 0)) / 2; };
const plain = () => [...frame(), pen('d', [[102, 130], [470, 498]], { wob: 0.4 }), pen('s', [[102, 470], [450, 122]], { wob: 0.4 })];
const kept = (r, list) => list.map((h) => h.id).filter((id) => r.remove.includes(id));

test('редкая штриховка не становится линиями: четыре чёрных штриха или три цветных', () => {
  const black = [0, 1, 2, 3].map((i) => pen(`h${i}`, [[118 + 38 * i, 162 + 38 * i], [122 + 38 * i, 295]], { seed: i + 1, wob: 0.4 }));
  const blue = [0, 1, 2].map((i) => pen(`b${i}`, [[106, 200 + 54 * i], [126 + 30 * i, 180 + 24 * i]], { seed: i + 1, wob: 0.4, color: '#2563eb' }));
  for (const h of [black, blue]) {
    const r = neatGraph([...plain(), ...h]);
    assert.deepEqual(kept(r, h), h.map((x) => x.id));
    assert.equal(of(r, 'line').length, 2);
    assert.ok(filled(r).length > 0);
  }
});

test('штриховка в клетку заменяется целиком', () => {
  const h = [0, 1, 2, 3].flatMap((i) => [
    pen(`u${i}`, [[106, 180 + 34 * i], [214 - 18 * i, 288 + 16 * i]], { seed: i + 1, wob: 0.4, color: '#2563eb' }),
    pen(`f${i}`, [[106, 220 + 40 * i], [126 + 20 * i, 200 + 20 * i]], { seed: i + 9, wob: 0.4, color: '#2563eb' }),
  ]);
  const r = neatGraph([...plain(), ...h]);
  assert.deepEqual(kept(r, h), h.map((x) => x.id));
  assert.equal(filled(r).length, 1);
});

test('ступеньки вдоль линии спроса — штриховка, а не обводка', () => {
  const steps = Array.from({ length: 24 }, (_, i) => [112 + 14 * Math.ceil(i / 2), 158 + 14 * Math.floor(i / 2)]);
  const r = neatGraph([...plain(), pen('w', steps, { wob: 0.2, color: '#2563eb' })]);
  assert.ok(!r.remove.includes('w'));
});

test('линия, набросанная туда-сюда одним росчерком, остаётся линией', () => {
  const go = [];
  for (let i = 0; i < 9; i++) go.push([120 + 36 * i, 150 + 30 * i], [180 + 36 * i, 203 + 30 * i]);
  const r = neatGraph([...frame(), pen('d', go, { wob: 0.4 })]);
  assert.ok(r.remove.includes('d'));
  assert.equal(of(r, 'line').length, 1);
});

test('закраска маркером туда-сюда закрашивает всю область', () => {
  const zig = Array.from({ length: 16 }, (_, i) => (i % 2 ? [250, 288 + 6 * i] : [112, 146 + 6 * i]));
  const m = { ...pen('m', zig, { wob: 0.4 }), tool: 'marker' };
  const r = neatGraph([...plain(), m]);
  assert.ok(r.remove.includes('m') && !r.add.some((a) => a.tool === 'marker'));
  assert.ok(filled(r).length);
});

test('засечки на оси не делают крутую линию штриховкой', () => {
  const r = neatGraph([...frame(), pen('d', [[96, 270], [162, 500]], { wob: 0.4 }), pen('s', [[102, 498], [420, 120]], { wob: 0.4 }),
    ...[164, 200, 236].map((x, i) => pen(`t${i}`, [[x - 4, 486], [x + 4, 514]], { wob: 0.1 }))]);
  assert.ok(r.remove.includes('d'));
  assert.equal(of(r, 'line').length, 2);
});

test('штрихи двух областей с одним наклоном не мешают друг другу', () => {
  // Нижняя полоса и треугольник выше: в проекции штрихи обеих областей чередуются.
  const low = [0, 1, 2, 3, 4, 5].map((i) => pen(`l${i}`, [[116 + 24 * i, 440 - 20 * i], [106 + 24 * i, 486 - 20 * i]], { seed: i + 1, wob: 0.3 }));
  const top = [0, 1, 2, 3, 4].map((i) => pen(`t${i}`, [[196 + 24 * i, 252 + 12 * i], [186 + 24 * i, 298 + 8 * i]], { seed: i + 9, wob: 0.3 }));
  const r = neatGraph([...plain(), ...low, ...top]);
  // Хвостик за границей можно отрезать, сам штрих остаётся.
  assert.equal(r.add.filter((it) => it.pts && it.th !== 0).length, kept(r, [...low, ...top]).length);
  assert.equal(of(r, 'line', true).length, 0);
});

// ---------- Проверка на доске 1 января ----------

const ptsOf = (it) => Array.from({ length: it.pts.length / 3 }, (_, i) => [it.pts[3 * i], it.pts[3 * i + 1]]);
const put = (items, r) => [...items.filter((it) => !r.remove.includes(it.id)), ...r.add.map((it, i) => ({ ...it, id: `new${i}`, page: 'p1', t: 900 + i }))];

test('убывающая кривая на конце не загибается вверх, а повторное нажатие ничего не меняет', () => {
  const items = [...axesHand(), pen('d', arc((t) => [106 + t, 480 - 9000 / (t + 24)], 2, 330, 60), { wob: 1.5, seed: 4 }), pen('s', [[104, 498], [420, 220]], { seed: 5 })];
  const r = neatGraph(items);
  const curve = ptsOf(r.add.find((it) => it.pts));
  let low = -Infinity;
  for (const [, y] of curve) {
    assert.ok(y > low - 0.3, `кривая пошла вверх: ${low} → ${y}`);
    low = Math.max(low, y);
  }
  const again = neatGraph(put(items, r));
  assert.equal(again.ok, false);
  assert.equal(again.reason, 'done');
});

test('линия, начатая чуть внутри угла, выходит из начала координат', () => {
  const r = neatGraph([...axesHand(), pen('s', [[122, 480], [430, 190]], { seed: 5 }), pen('d', [[112, 190], [430, 470]], { seed: 6 })]);
  const ax = of(r, 'axes')[0];
  assert.ok(of(r, 'line').some((l) => has(l, ax.x0, ax.y0)));
});

test('три редкие чёрточки от точки до оси — пунктир', () => {
  const lines = [pen('d', [[106, 180], [420, 494]], { seed: 6 }), pen('s', [[104, 496], [420, 180]], { seed: 5 })];
  const marks = [pen('h1', [[112, 339], [124, 336]], { wob: 0.2 }), pen('h2', [[176, 337], [186, 339]], { wob: 0.2 }), pen('h3', [[238, 338], [243, 339]], { wob: 0.1 })];
  const r = neatGraph([...axesHand(), ...lines, ...dashes('v', [262, 342], [262, 492]), ...marks]);
  assert.equal(of(r, 'line', true).length, 2);
  assert.ok(marks.every((m) => r.remove.includes(m.id)));
});

// Ломаный спрос: две точки и излом стоят почти вплотную, у каждой своя пара.
function tight() {
  const o = [100, 500];
  const at = (x, y) => [o[0] + x, o[1] - y];
  const d1 = (x) => 320 - 2.4 * x;
  const kink = 76;
  const d2 = (x) => d1(kink) - 0.55 * (x - kink);
  const spots = [[63, d1(63)], [kink, d1(kink)], [90, d2(90)]];
  const proj = spots.flatMap(([x, y], i) => [
    ...dashes(`v${i}-`, at(x, y - 8), at(x, 4), { seed: 20 + i }),
    pen(`h${i}a`, [at(4, y), at(18, y + 1)], { wob: 0.2 }), pen(`h${i}b`, [at(x - 24, y - 1), at(x - 14, y)], { wob: 0.2 }),
  ]);
  const items = [...axesHand(o, 400, 380, 0),
    pen('d1', [at(3, d1(0)), at(kink, d1(kink))], { seed: 3 }), pen('d2', [at(kink + 2, d2(kink)), at(360, d2(360))], { seed: 4 }),
    pen('mr', [at(2, 311), at(kink - 3, 90)], { seed: 5, bow: 0.02 }), pen('mc', [at(2, 2), at(300, 270)], { seed: 6 }), ...proj];
  return { items, proj, o, kink, spots };
}

test('тесные проекции не смешиваются: у каждой точки своя пара', () => {
  const { items, proj, o, spots } = tight();
  const r = neatGraph(items);
  const dash = of(r, 'line', true);
  const up = dash.filter((l) => Math.abs(l.x0 - l.x1) < 1).sort((a, b) => a.x0 - b.x0);
  const flat = dash.filter((l) => Math.abs(l.y0 - l.y1) < 1).sort((a, b) => a.y0 - b.y0);
  assert.equal(up.length, 3);
  assert.equal(flat.length, 3);
  spots.forEach(([x, y], i) => {
    near(up[i].x0, o[0] + x, 7, `отвесный ${i}`);
    near(flat[i].y0, o[1] - y, 9, `лежачий ${i}`);
    near(Math.min(up[i].y0, up[i].y1), flat[i].y0, 0.3, 'пара сходится в точке');
  });
  assert.deepEqual(proj.filter((it) => !r.remove.includes(it.id)).map((it) => it.id), []);
});

test('спрос и MR, начатые из одного места, выходят из одной точки, а MR кончается под изломом', () => {
  const r = neatGraph(tight().items);
  const ax = of(r, 'axes')[0];
  const starts = of(r, 'line').flatMap((l) => [[l.x0, l.y0], [l.x1, l.y1]]).filter(([x, y]) => Math.abs(x - ax.x0) < 0.3 && y < 300).map(([, y]) => y);
  assert.equal(starts.length, 2);
  near(starts[0], starts[1], 0.3, 'начало');
  const kinkX = of(r, 'line', true).filter((l) => Math.abs(l.x0 - l.x1) < 1).map((l) => l.x0).sort((a, b) => a - b)[1];
  const mr = of(r, 'line').find((l) => Math.min(l.y0, l.y1) < 300 && Math.max(l.y0, l.y1) > 380 && Math.max(l.x0, l.x1) < 250);
  near(Math.max(mr.x0, mr.x1), kinkX, 0.4, 'конец MR');
});

test('небрежная штриховка заменяется ровной на всю область между линиями и осью', () => {
  // Треугольник над ценой: штрихи не доходят до углов и вылезают за спрос.
  const hatch = Array.from({ length: 6 }, (_, i) => pen(`z${i}`, [[112 + 20 * i, 306], [140 + 22 * i, 205 + 15 * i]], { seed: 30 + i, wob: 0.5, color: '#2563eb' }));
  const items = [...plain(), ...hatch];
  const r = neatGraph(items);
  assert.deepEqual(kept(r, hatch), hatch.map((x) => x.id));
  const [a, ...more] = filled(r);
  assert.ok(a && !more.length);
  assert.equal(a.color, '#2563eb');
  // Вся область: треугольник от оси до пересечения.
  const ax = of(r, 'axes')[0];
  const [d, s] = of(r, 'line');
  const e = meet(d, s);
  const at = (l) => l.y0 + ((ax.x0 - l.x0) * (l.y1 - l.y0)) / (l.x1 - l.x0);
  near(sizeOf(a), (Math.abs(at(d) - at(s)) * (e[0] - ax.x0)) / 2, 60, 'площадь');
  // Второе нажатие её не трогает.
  assert.equal(neatGraph(put(items, r)).reason, 'done');
});

test('открытую область штриховка закрывает сама, а скобка «(1, 1)» рядом — не штриховка', () => {
  const open = Array.from({ length: 6 }, (_, i) => pen(`z${i}`, [[106 + 14 * i, 150 + 14 * i], [140 + 14 * i, 260]], { seed: 30 + i, wob: 0.5, color: '#2563eb' }));
  const r = neatGraph([...frame(), pen('d', [[102, 130], [470, 498]], { wob: 0.4 }), ...open]);
  assert.deepEqual(kept(r, open), open.map((x) => x.id));
  const [a] = filled(r);
  for (let i = 1; i < a.pts.length; i += 2) assert.ok(a.pts[i] < 275, `низ ${a.pts[i]}`);
  const word = [pen('w1', [[330, 200], [324, 214], [330, 228]], { wob: 0.1 }), ...[340, 352, 364].map((x) => pen(`w${x}`, [[x, 202], [x + 1, 226]], { wob: 0.1 }))];
  const q = neatGraph([...plain(), ...word]);
  assert.deepEqual(kept(q, word), []);
});

test('буква внутри заштрихованной области остаётся', () => {
  const hatch = Array.from({ length: 6 }, (_, i) => pen(`z${i}`, [[112 + 20 * i, 380 - 14 * i], [132 + 22 * i, 205 + 20 * i]], { seed: 30 + i, wob: 0.5, color: '#2563eb' }));
  const E = [pen('e1', [[170, 285], [170, 315]], { wob: 0.1, color: '#2563eb' }), ...[285, 300, 315].map((y) => pen(`e${y}`, [[170, y], [188, y]], { wob: 0.1, color: '#2563eb' }))];
  const r = neatGraph([...plain(), ...hatch, ...E]);
  assert.ok(filled(r).length);
  assert.deepEqual(kept(r, E), []);
});

// ---------- Рука прервалась, промахнулась, обвела ----------

const dot = (id, x, y, color = '#111111') => pen(id, [[x - 4, y - 4], [x + 5, y - 2], [x - 4, y + 3], [x + 5, y + 4], [x - 3, y - 4], [x + 4, y + 1], [x - 4, y + 1]], { wob: 0, color });
const inks = (r) => r.add.filter((a) => a.tool === 'pen');

test('кривую прервали и продолжили — она одна и без разрыва', () => {
  const ppf = (t) => [102 + 380 * Math.sin(t), 498 - 330 * Math.cos(t)];
  const parts = [pen('a', arc(ppf, 0, 0.7), { wob: 0.5 }), pen('b', arc(ppf, 0.76, Math.PI / 2), { wob: 0.5, seed: 9 })];
  const r = neatGraph([...frame(), ...parts]);
  assert.deepEqual(kept(r, parts), ['a', 'b']);
  assert.equal(inks(r).length, 1);
});

test('две кривые из соседних точек одной не становятся', () => {
  const r = neatGraph([...frame(), pen('a', arc((t) => [106 + 300 * t, 220 + 420 * (t - 0.45) ** 2 + 60], 0, 1), { wob: 0.4 }),
    pen('b', arc((t) => [106 + 340 * t, 200 + 260 * (t - 0.5) ** 2 + 95], 0, 1), { wob: 0.4, seed: 5 })]);
  assert.equal(inks(r).length, 2);
});

test('кривую и прямую обвели тем же пером второй раз — линия одна', () => {
  const ppf = (k) => (t) => [102 + 380 * Math.sin(t), 498 - 330 * Math.cos(t) + k * Math.sin(2 * t)];
  const r = neatGraph([...frame(), pen('a', arc(ppf(0), 0, Math.PI / 2), { wob: 0.4 }), pen('b', arc(ppf(9), 0, Math.PI / 2), { wob: 0.4, seed: 3 })]);
  assert.equal(inks(r).length, 1);
  assert.ok(r.remove.includes('a') && r.remove.includes('b'));
});

test('точка собирает линии, которые рука провела мимо неё', () => {
  const at = [330, 320];
  const r = neatGraph([...frame(), dot('e', ...at), pen('d', [[102, 150], [560, 480]], { wob: 0.4 }), pen('s', [[102, 460], [560, 165]], { wob: 0.4 }),
    pen('p', [[102, 332], [560, 333]], { wob: 0.4, color: '#dc2626' }), ...dashes('v', [343, 330], [343, 498])]);
  const [p] = r.add.filter((a) => a.kind === 'pt');
  assert.ok(p);
  const off = (l) => Math.abs((l.x1 - l.x0) * (p.y - l.y0) - (l.y1 - l.y0) * (p.x - l.x0)) / Math.hypot(l.x1 - l.x0, l.y1 - l.y0);
  assert.equal(of(r, 'line').length, 3);
  for (const l of of(r, 'line')) assert.ok(off(l) < 0.5, JSON.stringify([l, p]));
  assert.ok(has(of(r, 'line', true)[0], p.x, p.y, 0.5));
});

test('пустой кружок на конце линии к соседней линии не притягивается', () => {
  const ring = pen('o', arc((t) => [300 + 7 * Math.cos(t), 300 + 7 * Math.sin(t)], 0, 6.3, 20), { wob: 0 });
  const r = neatGraph([...frame(), pen('m', [[102, 180], [295, 296]], { wob: 0.4 }), ring, pen('c', [[102, 316], [520, 316]], { wob: 0.4, color: '#dc2626' })]);
  const [o] = of(r, 'ellipse');
  assert.ok(o && Math.abs((o.y0 + o.y1) / 2 - 300) < 8, JSON.stringify(r.add.map((a) => a.shape || a.kind)));
});

test('обводка другим цветом ложится ровно на линию и поверх неё', () => {
  const r = neatGraph([...frame(), pen('k', [[102, 150], [540, 498]], { wob: 0.4 }), pen('b', [[112, 153], [420, 407]], { wob: 1, bow: 0.012, color: '#2563eb', size: 4 })]);
  const L = of(r, 'line');
  const [k, b] = ['#111111', '#2563eb'].map((c) => L.find((l) => l.color === c));
  near(slope(b), slope(k), 1e-2, 'наклон');
  near(k.y0 + slope(k) * (b.x0 - k.x0), b.y0, 0.5, 'место');
  assert.ok(L.indexOf(b) > L.indexOf(k));
});

test('маленькая стрелка сдвига с подписью рядом становится ровной', () => {
  const arrow = [pen('sh', [[300, 330], [300, 290]], { wob: 0.2 }), pen('tick', [[294, 298], [300, 290], [306, 299]], { wob: 0.1 })];
  const r = neatGraph([...frame(), pen('a', [[102, 480], [540, 200]], { wob: 0.4 }), pen('b', [[102, 400], [540, 120]], { wob: 0.4, color: '#dc2626' }), ...arrow, ...letterP('t', 316, 300, 14)]);
  assert.equal(of(r, 'arrow').length, 1);
  assert.deepEqual(kept(r, arrow), ['sh', 'tick']);
});

test('закраска с перемычками и редкие длинные штрихи — тоже штриховка', () => {
  const zig = [];
  for (let i = 0; i < 6; i++) zig.push(...(i % 2 ? [[112 + 22 * i, 490], [112 + 22 * i, 175 + 20 * i]] : [[112 + 22 * i, 175 + 20 * i], [112 + 22 * i, 490]]));
  const d = pen('d', [[102, 150], [470, 498]], { wob: 0.4 });
  const one = pen('z', zig, { wob: 0.5, color: '#16a34a' });
  const r = neatGraph([...frame(), d, one]);
  assert.equal(filled(r).length, 1);
  assert.ok(r.remove.includes('z'));
  const long = Array.from({ length: 5 }, (_, i) => pen(`l${i}`, [[108 + 45 * i, 175 + 42 * i], [108 + 45 * i, 492]], { seed: 20 + i, wob: 0.5, color: '#f59e0b' }));
  const q = neatGraph([...frame(), d, ...long]);
  assert.equal(filled(q).length, 1);
  assert.deepEqual(kept(q, long), long.map((x) => x.id));
});

test('кривая касается прямой в отмеченной точке, а не пересекает её', () => {
  const f = (t) => [140 + 340 * t, 318 - 4 + 520 * (t - 0.45) ** 2];
  const r = neatGraph([...frame(), pen('p', [[102, 318], [540, 318]], { wob: 0.4, color: '#dc2626' }), pen('ac', arc(f, 0, 1), { wob: 0.4 }), dot('e', 293, 317)]);
  const [p] = of(r, 'line').filter((l) => l.color === '#dc2626');
  const Y = inks(r)[0].pts.filter((_, i) => i % 3 === 1);
  near(Math.min(...Y), p.y0, 1, 'вершина на прямой');
});

test('излом обводки стоит ровно на пересечении двух линий', () => {
  const r = neatGraph([...frame(), pen('m', [[102, 498], [480, 150]], { wob: 0.4 }), pen('c', [[102, 300], [560, 300]], { wob: 0.4 }),
    pen('g', [[104, 492], [306, 306], [556, 304]], { wob: 0.8, color: '#16a34a', size: 4 })]);
  const L = of(r, 'line');
  const g = L.filter((l) => l.color === '#16a34a');
  const [m, c] = ['m', 'c'].map((_, i) => L.filter((l) => l.color === '#111111')[i]);
  const q = meet(m, c);
  assert.equal(g.length, 2);
  for (const l of g) assert.ok(has(l, ...q, 1), JSON.stringify([g, q]));
});

test('чёрточки подписи за точкой в пунктир не попадают', () => {
  const label = [pen('e1', [[366, 318], [352, 320], [351, 342], [367, 342]], { wob: 0.2 }), pen('e2', [[351, 331], [365, 330]], { wob: 0.2 }),
    pen('q1', [[374, 328], [386, 328]], { wob: 0.2 }), pen('q2', [[374, 335], [386, 335]], { wob: 0.2 }), pen('n1', [[391, 331], [401, 331]], { wob: 0.2 }), pen('n2', [[406, 322], [406, 342]], { wob: 0.2 })];
  const r = neatGraph([...frame(), pen('d', [[102, 150], [540, 498]], { wob: 0.4 }), dot('e', 328, 330), ...dashes('h', [104, 332], [320, 331]), ...dashes('v', [329, 340], [329, 498]), ...label]);
  assert.deepEqual(kept(r, label), []);
  for (const l of of(r, 'line', true)) assert.ok(Math.max(l.x0, l.x1) < 335, JSON.stringify(l));
});

test('цветная штриховка вдоль линии из начала осей закрашивает весь клин', () => {
  const at = (k) => [[104, 496 - 42 * k], [104 + 300 - 75 * k, 496 - 42 * k - (300 - 75 * k) * 0.9]];
  const marks = [0.12, 1, 2, 3].map((k, i) => pen(`r${i}`, at(k), { seed: 30 + i, wob: 0.5, color: '#dc2626' }));
  const r = neatGraph([...frame(), pen('tr', [[102, 498], [500, 140]], { wob: 0.4 }), pen('tc', [[102, 330], [540, 190]], { wob: 0.4 }), ...marks]);
  assert.equal(filled(r).length, 1);
  assert.deepEqual(kept(r, marks), marks.map((x) => x.id));
});

test('углы проекций без точек стоят на линии, даже если рука вела её дугой', () => {
  const ink = (t) => [104 + 396 * t, 112 + 384 * t + 76 * t * (1 - t)];
  const corner = (k, t) => [...dashes(`h${k}`, [104, ink(t)[1]], ink(t)), ...dashes(`v${k}`, ink(t), [ink(t)[0], 498])];
  const r = neatGraph([...frame(), pen('d', arc(ink, 0, 1), { wob: 0.4 }), ...corner('a', 0.38), ...corner('b', 0.66)]);
  const [d] = of(r, 'line');
  const up = of(r, 'line', true).filter((l) => Math.abs(l.x1 - l.x0) < 1);
  assert.equal(up.length, 2);
  for (const v of up) near(d.y0 + slope(d) * (v.x0 - d.x0), Math.min(v.y0, v.y1), 1, 'верх проекции на линии');
});

test('низкая прямая через отмеченную точку с осью не сливается', () => {
  const d = (x) => 127 + (x - 100) * 0.786;
  const both = (k, x) => [dot(`p${k}`, x, d(x)), ...dashes(`h${k}`, [x - 4, d(x)], [104, d(x)]), ...dashes(`v${k}`, [x, d(x) + 6], [x - 1, 502])];
  const r = neatGraph([...frame(), pen('d', [[102, 130], [580, 502]], { wob: 0.4 }), pen('mr', [[102, 130], [380, 540]], { wob: 0.4 }),
    pen('mc', [[98, 458], [610, 459]], { wob: 0.4 }), pen('m2', [[102, 380], [610, 381]], { wob: 0.4, color: '#dc2626' }),
    ...both('a', 325), ...both('b', 272), dot('e1', 325, 458), dot('e2', 272, 380)]);
  const flat = of(r, 'line').filter((l) => Math.abs(l.y1 - l.y0) < 1 && l.color === '#111111');
  const { y0 } = r.add.find((a) => a.shape === 'axes');
  assert.ok(flat.some((l) => y0 - l.y0 > 30), JSON.stringify([y0, flat]));
});

test('толстый клин с густой штриховкой: клин ровный, область закрашена, буква рядом цела', () => {
  const R = { color: '#dc2626' };
  const marks = Array.from({ length: 9 }, (_, i) => {
    const x = 238 + 15 * i;
    return pen(`z${i}`, [[x, 262 + 12.3 * i], [x + 4, 398 - 5.5 * i]], { ...R, seed: 50 + i, wob: 0.4 });
  });
  const stem = pen('t1', [[212, 318], [213, 336]], { ...R, wob: 0.1 });
  const r = neatGraph([...frame(), pen('d', [[102, 150], [540, 498]], { wob: 0.4 }), pen('s', [[102, 458], [540, 290]], { wob: 0.4 }),
    pen('w', [[228, 252], [228, 408]], { ...R, size: 5, wob: 0.6 }), ...marks, stem, pen('t2', [[206, 323], [219, 322]], { ...R, wob: 0.1 })]);
  assert.equal(filled(r).length, 1);
  assert.equal(of(r, 'line').filter((l) => l.color === '#dc2626').length, 1);
  assert.deepEqual(kept(r, marks), marks.map((m) => m.id));
  assert.deepEqual(kept(r, [stem]), []);
});

test('паутина из звеньев под прямым углом остаётся линиями, а не штриховкой', () => {
  const R = { color: '#dc2626', wob: 0.4 };
  const way = [[200, 230], [450, 230], [450, 352], [290, 352], [290, 268], [400, 268], [400, 322]];
  const links = way.slice(1).map((p, i) => pen(`w${i}`, [way[i], p], { ...R, seed: 60 + i }));
  const r = neatGraph([...frame(), pen('d', [[102, 155], [560, 435]], { wob: 0.4 }), pen('s', [[102, 450], [560, 160]], { wob: 0.4 }), ...links]);
  assert.equal(filled(r).length, 0);
  assert.deepEqual(kept(r, links.slice(0, 4)), ['w0', 'w1', 'w2', 'w3']);
});

test('обводка идёт по чужой прямой, а потом уходит от неё: два звена с изломом', () => {
  const r = neatGraph([...frame(), pen('mpc', [[102, 440], [560, 280]], { wob: 0.4 }), pen('d', [[102, 150], [560, 480]], { wob: 0.4 }),
    pen('msc', [[104, 441], [250, 389], [520, 215]], { wob: 1, color: '#dc2626', size: 4 })]);
  const red = of(r, 'line').filter((l) => l.color === '#dc2626');
  const base = of(r, 'line').find((l) => l.color === '#111111' && slope(l) < 0);
  assert.equal(red.length, 2);
  assert.ok(red.some((l) => Math.abs(slope(l) - slope(base)) < 0.01), JSON.stringify(red));
});

test('проекция от уровня цены стоит под пересечением, а не рядом', () => {
  const r = neatGraph([...frame(), pen('p', [[102, 320], [560, 320]], { wob: 0.4 }), pen('s', [[102, 460], [560, 180]], { wob: 0.4 }), ...dashes('v', [300, 324], [300, 498])]);
  const [p, s] = [of(r, 'line').find((l) => Math.abs(slope(l)) < 1e-6), of(r, 'line').find((l) => Math.abs(slope(l)) > 0.1)];
  const [v] = of(r, 'line', true);
  near(v.x0, meet(p, s)[0], 1, 'под пересечением');
});

test('касательная проходит через отмеченную точку на кривой', () => {
  const ppf = (t) => [102 + 360 * Math.sin(t), 498 - 300 * Math.cos(t)];
  const [x, y] = ppf(0.8);
  const k = (300 * Math.sin(0.8)) / (360 * Math.cos(0.8));
  const r = neatGraph([...frame(), pen('c', arc(ppf, 0, Math.PI / 2), { wob: 0.4 }), dot('a', x, y), pen('t', [[x - 130, y - 130 * k - 14], [x + 130, y + 130 * k - 14]], { wob: 0.4, color: '#dc2626' })]);
  const [t] = of(r, 'line');
  const [p] = r.add.filter((a) => a.kind === 'pt');
  near(t.y0 + slope(t) * (p.x - t.x0), p.y, 2, 'точка на касательной');
});

test('буква в подписи у конца линии точкой не становится', () => {
  const m = pen('m', [[466, 210], [466, 196], [471, 208], [477, 195], [478, 209], [472, 200], [467, 207], [476, 203], [468, 198], [477, 209]], { wob: 0, color: '#2563eb' });
  const i = pen('i', [[484, 196], [484, 209]], { wob: 0.1, color: '#2563eb' });
  const c = pen('n', [[490, 209], [491, 197], [499, 198], [500, 210]], { wob: 0.1, color: '#2563eb' });
  const r = neatGraph([...frame(), pen('mc', [[102, 498], [464, 204]], { wob: 0.4, color: '#2563eb' }), pen('d', [[102, 150], [540, 498]], { wob: 0.4 }), m, i, c]);
  assert.deepEqual(kept(r, [m, i, c]), []);
  assert.equal(r.add.filter((a) => a.kind === 'pt').length, 0);
});

test('линия прошла сквозь закрашенное: угол за ней красится тоже, даже если там один штрих', () => {
  const G = { color: '#16a34a', wob: 0.3 };
  // Полоса между ценами 200 и 360 до спроса; пунктир объёма отрезает от неё угол.
  const row = [125, 149, 173, 197, 221, 240].map((x, i) => pen(`h${i}`, [[x - 18, 204], [x + 30, 356]], { ...G, seed: 30 + i }));
  const last = pen('h9', [[296, 232], [336, 352]], { ...G, seed: 40 });
  const r = neatGraph([...frame(), pen('d', [[102, 38], [520, 428]], { wob: 0.4 }), ...dashes('p', [104, 200], [275, 200]), ...dashes('q', [104, 360], [445, 360]), ...dashes('v', [275, 204], [275, 498]), ...row, last]);
  const size = filled(r).reduce((m, a) => {
    const P = a.pts.flatMap((v, i) => (i % 2 ? [] : [[v, a.pts[i + 1]]]));
    return m + Math.abs(P.reduce((t, p, i) => t + p[0] * P[(i + 1) % P.length][1] - P[(i + 1) % P.length][0] * p[1], 0)) / 2;
  }, 0);
  assert.ok(size > 40000, `закрашено ${Math.round(size)}`);
  assert.deepEqual(kept(r, [...row, last]), ['h0', 'h1', 'h2', 'h3', 'h4', 'h5', 'h9']);
});

test('первый штрих ряда у самой оси длиной с линию графика — тоже штриховка', () => {
  const o = { wob: 0, color: '#111111', size: 2 };
  const row = Array.from({ length: 9 }, (_, i) => 430 + 34 * i).map((x, i) => pen(`h${i}`, [[x - 18, 608], [x + 8, 290 + 0.9 * (x - 401) + (i % 2 ? 8 : 0)]], o));
  const r = neatGraph([pen('y', [[400, 180], [403, 640]], o), pen('x', [[380, 620], [860, 617]], o), pen('d', [[401, 260], [800, 618]], o), ...row]);
  assert.equal(of(r, 'line').length, 1);
  assert.equal(filled(r).length, 1);
  assert.ok(Math.min(...filled(r)[0].pts.filter((_, i) => i % 2 === 0)) < 403, 'закрашено от самой оси');
  assert.deepEqual(kept(r, row), row.map((h) => h.id));
});
