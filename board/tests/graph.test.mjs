// Живой график: равновесие считается верно, мусор в документе прижимается.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { computeGraph, paramsOf, defaults } from '../client/graph.js';

test('спрос и предложение: равновесие и налог', () => {
  const g = computeGraph({ tpl: 'sd', p: { a: 100, b: 1, c: 10, d: 1, t: 10 } });
  assert.equal(g.points[0].x, 45);
  assert.equal(g.points[0].y, 55);
  assert.equal(g.points[1].x, 40, 'налог 10 при наклонах 1 и 1 снижает Q на 5');
  assert.equal(g.lines.length, 3);
});

test('монополия: MR = MC', () => {
  const g = computeGraph({ tpl: 'mono', p: { a: 100, b: 1, c: 20, d: 0 } });
  assert.equal(g.points[0].x, 40);
  assert.equal(g.points[0].y, 60);
  assert.equal(g.points[1].x, 80, 'точка совершенной конкуренции P = MC');
});

test('КПВ: точка лежит на кривой', () => {
  const g = computeGraph({ tpl: 'ppf', p: { A: 100, B: 100, k: 2, x: 60 } });
  assert.ok(Math.abs(g.points[0].y - 80) < 1e-9);
});

test('чужие значения прижаты к пределам ползунков', () => {
  assert.deepEqual(paramsOf({ tpl: 'sd', p: { a: 1e9, b: 'x', t: -5 } }), { ...defaults('sd'), a: 200, t: 0 });
  assert.equal(computeGraph({ tpl: 'нет такого', p: {} }).xlab, 'Q');
});
