// Инструменты экономиста: привязка к пересечениям, оси, подписи, кривая,
// таблица, индексы — без браузера.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  axesAt, fitCurve, nextLabels, plainText, resizeTable, richRuns, snapLines, snapPoint, tableCell,
} from '../client/econ.js';
import { itemHit, itemBBox, transformItem } from '../client/geom.js';

const axes = { kind: 'shape', shape: 'axes', x0: 100, y0: 500, x1: 500, y1: 100, size: 2 };
const demand = { kind: 'shape', shape: 'line', x0: 120, y0: 120, x1: 480, y1: 480, size: 2 };
const supply = { kind: 'shape', shape: 'line', x0: 120, y0: 480, x1: 480, y1: 120, size: 2 };

test('точка липнет к пересечению спроса и предложения', () => {
  const s = snapPoint(snapLines([axes, demand, supply]), 306, 297, 14);
  assert.equal(s.kind, 'cross');
  assert.ok(Math.abs(s.x - 300) < 1e-6 && Math.abs(s.y - 300) < 1e-6);
});

test('вдали от пересечения — на линию, совсем вдали — свободно', () => {
  const lines = snapLines([demand]);
  const on = snapPoint(lines, 205, 200, 14);
  assert.equal(on.kind, 'on');
  assert.ok(Math.abs(on.x - on.y) < 1e-6);
  assert.equal(snapPoint(lines, 400, 150, 14).kind, 'free');
});

test('оси под точкой и подписи по порядку', () => {
  assert.deepEqual(axesAt([axes], 300, 300), { ox: 100, oy: 500 });
  assert.equal(axesAt([axes], 700, 300), null);
  assert.deepEqual(nextLabels([], 100, 500), { label: 'E', lx: 'Q*', ly: 'P*' });
  const first = { kind: 'pt', ox: 100, oy: 500 };
  assert.deepEqual(nextLabels([first], 100, 500), { label: 'E₁', lx: 'Q₁', ly: 'P₁' });
});

test('проекции точки — тоже линии для привязки углов заливки', () => {
  const pt = { kind: 'pt', x: 300, y: 300, ox: 100, oy: 500 };
  const s = snapPoint(snapLines([axes, pt]), 103, 296, 14);
  assert.equal(s.kind, 'cross');
  assert.deepEqual([s.x, s.y], [100, 300]);
});

test('точку ловит касание у самой точки, а не вся рамка до осей', () => {
  const pt = { kind: 'pt', x: 300, y: 300, ox: 100, oy: 500, fs: 18 };
  assert.ok(itemHit(pt, 304, 302, 2));
  assert.ok(!itemHit(pt, 150, 450, 2));
  const moved = transformItem(pt, 10, -5);
  assert.deepEqual([moved.x, moved.y, moved.ox, moved.oy], [310, 295, 110, 495]);
  assert.ok(itemBBox(pt).w < 100);
});

test('заливка: попадание внутрь, сдвиг всех углов', () => {
  const area = { kind: 'area', pts: [100, 100, 300, 100, 100, 300] };
  assert.ok(itemHit(area, 150, 150, 1));
  assert.ok(!itemHit(area, 290, 290, 1));
  assert.deepEqual(transformItem(area, 5, 5).pts, [105, 105, 305, 105, 105, 305]);
});

test('кривая: дрожащая дуга выравнивается, зигзаг — нет', () => {
  const arc = [];
  for (let i = 0; i <= 80; i++) {
    const t = i / 80;
    arc.push(300 * t, 200 * (1 - (2 * t - 1) ** 2) + Math.sin(i * 1.7) * 3, 0.5);
  }
  const fit = fitCurve(arc, 15);
  assert.ok(fit, 'дуга подогналась');
  assert.deepEqual(fit.pts.slice(0, 2), [0, 0]);
  assert.ok(Math.abs(fit.pts.at(-3) - 300) < 1e-6);
  const zig = [];
  for (let i = 0; i <= 40; i++) zig.push(i * 8, i % 2 ? 60 : 0, 0.5);
  assert.equal(fitCurve(zig, 15), null);
});

test('таблица: клетка по точке, строки и столбцы без потери набранного', () => {
  const t = { kind: 'table', x: 0, y: 0, w: 400, h: 200, rows: 5, cols: 4, cells: [['Q', 'P', 'TR', 'MR'], ['1', '90', '90', '90'], [], [], []] };
  assert.deepEqual(tableCell(t, 150, 50), { r: 1, c: 1 });
  assert.equal(tableCell(t, 450, 50), null);
  const bigger = resizeTable(t, 1, 1);
  assert.equal(bigger.rows, 6);
  assert.equal(bigger.cols, 5);
  assert.equal(bigger.cells[1][1], '90');
  assert.equal(bigger.w, 500);
  assert.equal(resizeTable({ ...t, rows: 1 }, -1, 0), null);
});

test('индексы и степени: Q_d, P^*, MC_{12}', () => {
  assert.deepEqual(richRuns('Q_d = P^*'), [
    { t: 'Q', v: 0 }, { t: 'd', v: -1 }, { t: ' = P', v: 0 }, { t: '*', v: 1 },
  ]);
  assert.deepEqual(richRuns('MC_{12}'), [{ t: 'MC', v: 0 }, { t: '12', v: -1 }]);
  assert.equal(plainText('a_ b'), 'a_ b', 'подчёркивание перед пробелом — просто знак');
  assert.equal(plainText('x^{2'), 'x^{2', 'незакрытая скобка не ломает строку');
});
