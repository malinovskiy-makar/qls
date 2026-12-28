// Подписи «ровного графика»: node --test tests/neat-labels.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { findLabels, placeLabels } from '../client/neat-labels.js';

const ink = (id, P, extra) => ({ id, page: 'p', t: 1, tool: 'pen', color: '#111111', size: 2.5, th: 0, sim: 0, q: 1, pts: P.flatMap(([x, y]) => [x, y, 0.5]), ...extra });
// Цифра-заглушка: важны место и размер, а не форма.
const glyph = (id, x, y, w = 14, h = 26, extra) => ink(id, [[x, y + h], [x + w / 2, y], [x + w, y + h], [x, y + h / 2]], extra);
const line = (x0, y0, x1, y1, more) => ({ kind: 'shape', shape: 'line', dash: false, color: '#111111', size: 2.5, x0, y0, x1, y1, ...more });
const base = () => ({ ok: true, remove: ['ax'], add: [line(100, 500, 500, 100, { shape: 'axes' }), line(100, 300, 300, 300, { dash: true }), line(300, 300, 300, 500, { dash: true }), line(100, 200, 500, 460)], confidence: 1, reason: null });
const at = (labels, id) => labels.find((l) => l.ids.includes(id));

test('цифры одного числа — одна подпись, соседние числа — разные', () => {
  const items = [glyph('a1', 45, 290), glyph('a2', 63, 291), glyph('a3', 80, 289), glyph('b1', 280, 520), glyph('b2', 298, 521), glyph('c1', 400, 520)];
  const L = findLabels(items, base());
  assert.equal(L.length, 3);
  assert.deepEqual(at(L, 'a1').ids.sort(), ['a1', 'a2', 'a3']);
  assert.deepEqual(at(L, 'b1').ids.sort(), ['b1', 'b2']);
});

test('индекс и звёздочка идут вместе с буквой, строки друг под другом — врозь', () => {
  const items = [glyph('P', 40, 200, 18, 34), glyph('sub', 60, 226, 8, 12), glyph('star', 60, 196, 9, 9), glyph('low', 40, 250, 18, 32)];
  const L = findLabels(items, base());
  assert.deepEqual(at(L, 'P').ids.sort(), ['P', 'star', 'sub']);
  assert.deepEqual(at(L, 'low').ids, ['low']);
});

test('дробь — одна подпись', () => {
  const items = [glyph('n', 290, 515, 12, 20), ink('bar', [[284, 541], [310, 540]]), glyph('d', 290, 547, 12, 20)];
  assert.deepEqual(findLabels(items, base()).map((l) => l.ids.length), [3]);
});

test('засечки, линии графика, маркер и остаток наконечника — не подписи', () => {
  const items = [ink('tick', [[92, 300], [109, 301]]), ink('long', [[150, 200], [400, 210]]), glyph('m', 200, 200, 14, 26, { tool: 'marker' }), glyph('head', 92, 88, 14, 20)];
  assert.equal(findLabels(items, base()).length, 0);
});

test('прочитанное становится текстом того же цвета напротив своей линии, кегль у чисел один', () => {
  const items = [glyph('a1', 45, 296, 14, 24, { color: '#2563eb' }), glyph('a2', 63, 297, 14, 24, { color: '#2563eb' }), glyph('b1', 292, 520, 16, 34), glyph('b2', 311, 520, 16, 34), ink('tick', [[92, 306], [109, 307]])];
  const src = JSON.stringify(items);
  const res = base();
  const L = findLabels(items, res);
  const r = placeLabels(items, res, L, { [at(L, 'a1').n]: '30', [at(L, 'b1').n]: '40' });
  const T = r.add.filter((a) => a.kind === 'text');
  const [p, q] = [T.find((t) => t.text === '30'), T.find((t) => t.text === '40')];
  assert.equal(p.color, '#2563eb');
  assert.equal(p.fs, q.fs);
  assert.ok(T.every((t) => t.font === 'hand'), 'доска узнаёт шрифт графика');
  assert.ok(Math.abs(p.y + 0.51 * p.fs - 300) < 1, 'число напротив пунктира');
  assert.ok(p.x + 2 * 0.7 * p.fs < 100, 'слева от оси');
  assert.ok(Math.abs(q.x + 0.7 * q.fs - 300) < 1, 'число под пунктиром');
  for (const id of ['ax', 'a1', 'a2', 'b1', 'b2', 'tick']) assert.ok(r.remove.includes(id), id);
  assert.ok(r.add.some((a) => a.shape === 'line' && !a.dash && a.y0 === 300 && a.y1 === 300 && Math.abs(a.x1 - a.x0) < 20), 'ровная засечка');
  assert.ok(T.every((t) => !('id' in t) && !('page' in t)));
  assert.equal(JSON.stringify(items), src, 'вход не тронут');
  assert.equal(res.remove.length, 1, 'ответ neatGraph не тронут');
});

test('непрочитанное и одинокая палочка внутри графика остаются от руки', () => {
  const items = [glyph('x', 45, 290), ink('stick', [[250, 230], [251, 260]])];
  const res = base();
  const L = findLabels(items, res);
  const texts = { [at(L, 'x').n]: null };
  if (at(L, 'stick')) texts[at(L, 'stick').n] = '1';
  const r = placeLabels(items, res, L, texts);
  assert.ok(!r.remove.includes('x') && !r.remove.includes('stick'));
  assert.equal(r.add.filter((a) => a.kind === 'text').length, 0);
});

test('битые линии и график без осей не роняют', () => {
  const bad = [ink('e', []), ink('n', [[NaN, 1], [2, 3]]), { id: 'z', page: 'p' }, glyph('ok', 45, 290)];
  assert.equal(findLabels(bad, base()).length, 1);
  assert.deepEqual(findLabels(bad, { remove: [], add: [] }), []);
});

test('близкие числа под осью раздвигаются, а не налезают', () => {
  const items = [glyph('a1', 284, 520), glyph('a2', 300, 520), glyph('b1', 322, 520), glyph('b2', 338, 520)];
  const res = base();
  const L = [{ n: 1, ids: ['a1', 'a2'], color: '#111111', box: { x0: 284, y0: 520, x1: 314, y1: 546 } }, { n: 2, ids: ['b1', 'b2'], color: '#111111', box: { x0: 322, y0: 520, x1: 352, y1: 546 } }];
  const [p, q] = placeLabels(items, res, L, { 1: '300', 2: '400' }).add.filter((a) => a.kind === 'text').sort((a, b) => a.x - b.x);
  assert.equal(p.text, '300');
  assert.ok(p.x + 3 * 0.58 * p.fs < q.x, `${p.x} ${q.x} ${p.fs}`);
});

test('чёрточка наконечника рядом с остриём оси — не буква', () => {
  assert.equal(findLabels([ink('barb', [[72, 128], [80, 114], [88, 100]])], base()).length, 0);
});

test('буква вплотную под осью и у её конца — подпись, а не засечка и не наконечник', () => {
  const Q = ink('Qside', [[296, 503], [301, 515], [302, 533]]);
  const L = findLabels([Q, glyph('Qtail', 284, 505, 12, 30), glyph('Qaxis', 490, 508, 26, 34)], base());
  assert.deepEqual(at(L, 'Qtail').ids.sort(), ['Qside', 'Qtail']);
  assert.equal(at(L, 'Qtail').role, 'below');
  assert.equal(at(L, 'Qaxis').role, 'right');
  const r = placeLabels([Q], base(), [], {});
  assert.ok(!r.remove.includes('Qside'));
});

test('«P = 40» — одна надпись, а место у каждой подписи своё', () => {
  const items = [glyph('P', 380, 180, 18, 30), ink('e1', [[410, 192], [430, 191]]), ink('e2', [[410, 201], [430, 200]]), glyph('n4', 442, 182), glyph('n0', 460, 182), glyph('y', 60, 95), glyph('t', 60, 290)];
  const L = findLabels(items, base());
  assert.deepEqual(at(L, 'P').ids.sort(), ['P', 'e1', 'e2', 'n0', 'n4']);
  assert.deepEqual([at(L, 'P').role, at(L, 'y').role, at(L, 't').role], ['inside', 'up', 'left']);
});

test('текст не крупнее рукописного', () => {
  const items = [glyph('a', 60, 292, 12, 18), glyph('b', 292, 516, 12, 18)];
  const res = base();
  const L = findLabels(items, res);
  const T = placeLabels(items, res, L, { 1: '3', 2: '4' }).add.filter((a) => a.kind === 'text');
  assert.equal(T.length, 2);
  for (const t of T) assert.ok(0.72 * t.fs <= 18, `${t.fs}`);
});
