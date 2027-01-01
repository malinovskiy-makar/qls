// Поле без границ: куда ложится новый блок, как поле режется на листы, заготовки.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as Y from 'yjs';
import { ensureFirstPage, FIRST_PAGE, pageMetaOf, pageList } from '../client/model.js';
import { findSpot, alignLeft, fieldTiles, axesTemplate, isField, AXES_TEMPLATES, TEMPLATE_W, TEMPLATE_H } from '../client/field.js';

const hit = (a, b) => a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;

test('новая доска — поле, доска с листами остаётся листами', () => {
  const fresh = new Y.Doc();
  ensureFirstPage(fresh, null, true);
  assert.ok(isField(fresh));
  const old = new Y.Doc();
  ensureFirstPage(old);
  ensureFirstPage(old, null, true);
  assert.equal(isField(old), false);
  assert.equal(pageMetaOf(old).size, 0);
  assert.deepEqual(pageList(old), [FIRST_PAGE]);
});

test('место: свободно — на месте, занято — ниже по той же границе', () => {
  assert.deepEqual(findSpot([], { x: 5, y: 7, w: 100, h: 50 }), { x: 5, y: 7 });
  const boxes = [{ x: 0, y: 0, w: 100, h: 100 }, { x: 50, y: 150, w: 100, h: 40 }, { x: 900, y: 0, w: 50, h: 9000 }];
  const s = findSpot(boxes, { x: 0, y: 10, w: 200, h: 80 });
  assert.equal(s.x, 0);
  assert.ok(s.y >= 190 && s.y < 260, `y = ${s.y}`);
  assert.ok(!boxes.some((b) => hit(b, { ...s, w: 200, h: 80 })));
});

test('место: просвет подходящей высоты используется, запас под карточкой уважается', () => {
  const boxes = [{ x: 0, y: 0, w: 100, h: 100 }, { x: 0, y: 400, w: 100, h: 100 }];
  assert.equal(findSpot(boxes, { x: 0, y: 0, w: 100, h: 100 }).y, 132);
  boxes[0].tail = 320;
  assert.equal(findSpot(boxes, { x: 0, y: 0, w: 100, h: 100 }).y, 532);
});

test('место: сто случайных досок — ни одного наложения', () => {
  let seed = 7;
  const rnd = (n) => ((seed = (seed * 16807) % 2147483647) % n);
  for (let k = 0; k < 100; k++) {
    const boxes = Array.from({ length: 40 }, () => ({ x: rnd(2000) - 1000, y: rnd(3000) - 1000, w: rnd(400), h: rnd(300) }));
    const want = { x: rnd(1500) - 1000, y: rnd(1000) - 500, w: 300, h: 200 };
    const s = findSpot(boxes, want);
    assert.equal(s.x, want.x);
    assert.ok(s.y >= want.y);
    assert.ok(!boxes.some((b) => hit(b, { ...s, w: 300, h: 200 })));
  }
});

test('левая граница прилипает к соседнему блоку только вблизи', () => {
  assert.equal(alignLeft([{ x: 40 }, { x: 300 }], 55, 60), 40);
  assert.equal(alignLeft([{ x: 300 }], 55, 60), 55);
});

test('PDF: листы по занятым местам, пустых нет, порядок сверху вниз и слева направо', () => {
  const boxes = [
    { id: 'c', x: 0, y: 6000, w: 300, h: 300 },
    { id: 'b', x: 3000, y: 10, w: 300, h: 300 },
    { id: 'a', x: -500, y: 0, w: 300, h: 300 },
  ];
  const tiles = fieldTiles(boxes, 1000, 1414);
  assert.equal(tiles.length, 3);
  assert.deepEqual(tiles.map((t) => boxes.find((b) => hit(b, t)).id), ['a', 'b', 'c']);
  assert.deepEqual(fieldTiles([], 1000, 1414), []);
});

test('PDF: каждая запись попала на листы целиком, кусок больше страницы не более чем в 1,3 раза (его уменьшат)', () => {
  let seed = 11;
  const rnd = (n) => ((seed = (seed * 16807) % 2147483647) % n);
  const boxes = Array.from({ length: 300 }, () => ({ x: rnd(4500), y: rnd(16000), w: 5 + rnd(500), h: 5 + rnd(300) }));
  const tiles = fieldTiles(boxes, 1000, 1414);
  for (const t of tiles) {
    assert.ok(t.w <= 1300.01 && t.h <= 1838.21 && t.w > 0 && t.h > 0);
    assert.ok(boxes.some((b) => hit(b, t)));
  }
  for (const b of boxes) {
    const covered = tiles.filter((t) => hit(b, t)).reduce((s, t) =>
      s + (Math.min(b.x + b.w, t.x + t.w) - Math.max(b.x, t.x)) * (Math.min(b.y + b.h, t.y + t.h) - Math.max(b.y, t.y)), 0);
    assert.ok(Math.abs(covered - b.w * b.h) < 0.5, `${covered} из ${b.w * b.h}`);
  }
});

test('PDF: разрез идёт по просвету, а не по строке', () => {
  const rows = Array.from({ length: 40 }, (_, i) => ({ x: 0, y: i * 100, w: 600, h: 70 }));
  for (const t of fieldTiles(rows, 1000, 1414)) {
    assert.ok(!rows.some((r) => r.y < t.y - 0.01 && r.y + r.h > t.y + 0.01), 'строка разрезана');
  }
});

test('заготовки: обычные элементы внутри своего блока, MC проходит через минимумы AVC и AC', () => {
  for (const [id] of AXES_TEMPLATES) {
    const items = axesTemplate(id);
    assert.equal(items.filter((it) => it.shape === 'axes').length, 1);
    for (const it of items) {
      const xs = it.pts ? it.pts.filter((_, i) => i % 3 === 0) : [it.x ?? it.x0, it.x1 ?? it.x];
      const ys = it.pts ? it.pts.filter((_, i) => i % 3 === 1) : [it.y ?? it.y0, it.y1 ?? it.y];
      for (const x of xs) assert.ok(x >= 0 && x <= TEMPLATE_W);
      for (const y of ys) assert.ok(y >= 0 && y <= TEMPLATE_H);
    }
  }
  const [mc, ac, avc] = axesTemplate('costs').filter((it) => it.pts).map((it) => it.pts);
  const yAt = (pts, x) => pts[pts.findIndex((v, i) => i % 3 === 0 && Math.abs(v - x) < 0.01) + 1];
  for (const curve of [ac, avc]) {
    let low = 0; // на экране минимум издержек — самая большая y
    for (let i = 0; i < curve.length; i += 3) if (curve[i + 1] > curve[low + 1]) low = i;
    assert.ok(Math.abs(yAt(mc, curve[low]) - curve[low + 1]) < 4, 'MC не в минимуме');
  }
});

test('график чуть шире листа не режется: стрелка и буква Q остаются с ним', () => {
  // Оси шириной с лист и подпись оси справа, как на доске из аудита (А01).
  const boxes = [{ x: 0, y: 0, w: 980, h: 700 }, { x: 960, y: 660, w: 40, h: 40 }, { x: 1010, y: 650, w: 60, h: 50 }];
  assert.equal(fieldTiles(boxes, 1000, 1414).length, 1);
  // А две полные ширины — по-прежнему два листа.
  assert.equal(fieldTiles([...boxes, { x: 1500, y: 0, w: 500, h: 500 }], 1000, 1414).length, 2);
});
