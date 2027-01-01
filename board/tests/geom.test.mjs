// Геометрия доски: ластик «часть линии», лассо, сдвиг и масштаб, PDF.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as Y from 'yjs';
import { cutInk, inLasso, itemHit, transformItem, itemBBox, shapeSegments } from '../client/geom.js';
import { buildPdf } from '../client/pdf-export.js';
import { replaceItems, addItem, strokesOf, makeUndoManager, sameStep, sortedStrokes, clearPage, addPage, pageList, pageMeta, setPageMeta } from '../client/model.js';

const line = (x0, x1, y = 100, step = 5) => {
  const pts = [];
  for (let x = x0; x <= x1; x += step) pts.push(x, y, 0.5);
  return pts;
};

test('ластик «часть линии» режет линию на два куска с краями ровно по кругу', () => {
  const pieces = cutInk(line(0, 200), 100, 100, 10);
  assert.equal(pieces.length, 2);
  const [a, b] = pieces;
  assert.equal(a[0], 0);
  assert.ok(Math.abs(a[a.length - 3] - 90) < 1e-9, `левый край ${a[a.length - 3]}`);
  assert.ok(Math.abs(b[0] - 110) < 1e-9, `правый край ${b[0]}`);
  assert.equal(b[b.length - 3], 200);
});

test('ластик мимо линии ничего не режет, по краю — оставляет один кусок', () => {
  assert.equal(cutInk(line(0, 200), 100, 150, 10), null);
  const pieces = cutInk(line(0, 200), 0, 100, 10);
  assert.equal(pieces.length, 1);
  assert.ok(Math.abs(pieces[0][0] - 10) < 1e-9);
});

test('редкие точки: круг между двумя точками всё равно разрезает отрезок', () => {
  const pieces = cutInk([0, 0, 0.5, 100, 0, 0.5], 50, 0, 5);
  assert.equal(pieces.length, 2);
  assert.ok(Math.abs(pieces[0][3] - 45) < 1e-9);
  assert.ok(Math.abs(pieces[1][0] - 55) < 1e-9);
});

test('ластик целиком внутри круга — линия исчезает', () => {
  assert.deepEqual(cutInk(line(95, 105, 100, 2), 100, 100, 20), []);
});

test('лассо берёт то, что обведено большей частью, и не берёт соседнее', () => {
  const poly = [0, 0, 300, 0, 300, 300, 0, 300];
  assert.ok(inLasso({ pts: line(10, 200) }, poly));
  assert.ok(!inLasso({ pts: line(250, 600) }, poly));
  assert.ok(inLasso({ kind: 'text', x: 20, y: 20, text: 'P = 10', fs: 20 }, poly));
  assert.ok(inLasso({ kind: 'shape', shape: 'rect', x0: 10, y0: 10, x1: 100, y1: 80, size: 2 }, poly));
});

test('сдвиг и масштаб меняют координаты и толщину, не трогая исходник', () => {
  const s = { id: 'a', pts: [10, 10, 0.5, 20, 20, 0.5], size: 2 };
  const moved = transformItem(s, 5, -5);
  assert.deepEqual(moved.pts, [15, 5, 0.5, 25, 15, 0.5]);
  assert.deepEqual(s.pts, [10, 10, 0.5, 20, 20, 0.5]);
  const scaled = transformItem({ kind: 'image', x: 10, y: 10, w: 100, h: 50, src: 'x' }, 0, 0, 2, 10, 10);
  assert.deepEqual([scaled.x, scaled.y, scaled.w, scaled.h], [10, 10, 200, 100]);
  assert.equal(transformItem(s, 0, 0, 3).size, 6);
});

test('попадание по фигурам и рамка осей с наконечниками', () => {
  const axes = { kind: 'shape', shape: 'axes', x0: 0, y0: 0, x1: 100, y1: 100, size: 2 };
  assert.ok(itemHit(axes, 0, 50, 1), 'вертикальная ось');
  assert.ok(itemHit(axes, 50, 100, 1), 'горизонтальная ось');
  assert.ok(!itemHit(axes, 50, 50, 1), 'внутри осей пусто');
  assert.equal(shapeSegments(axes).length, 4);
  const box = itemBBox(axes);
  assert.ok(box.x < 0 && box.w > 100);
});

test('правка лассо и разрез ластиком — одно «отменить»', () => {
  const doc = new Y.Doc();
  const LOCAL = { local: true };
  const undo = makeUndoManager(doc, LOCAL);
  addItem(doc, { id: 's1', page: 'p1', tool: 'pen', color: '#000', size: 2, th: 0.5, pts: line(0, 200) }, LOCAL);
  undo.stopCapturing();
  const orig = strokesOf(doc).get('s1');
  const pieces = cutInk(orig.pts, 100, 100, 10).map((pts, i) => ({ ...orig, id: `s1-${i}`, pts }));
  replaceItems(doc, ['s1'], pieces, LOCAL);
  assert.equal(strokesOf(doc).size, 2);
  assert.equal(strokesOf(doc).get('s1-0').t, orig.t, 'кусок остаётся на месте по слоям');
  undo.undo();
  assert.deepEqual([...strokesOf(doc).keys()], ['s1']);
});

test('страницы: вставка в середину, фон, очистка', () => {
  const doc = new Y.Doc();
  const LOCAL = { local: true };
  addPage(doc, LOCAL);
  const last = addPage(doc, LOCAL);
  const mid = addPage(doc, LOCAL, { bg: 'blank', img: { src: 'assets/x.jpg', w: 10, h: 14 } }, 1);
  assert.deepEqual(pageList(doc), [pageList(doc)[0], mid, last]);
  assert.equal(pageMeta(doc, mid).img.src, 'assets/x.jpg');
  assert.equal(pageMeta(doc, last).bg, 'grid', 'фон по умолчанию — клетка');
  setPageMeta(doc, last, { bg: 'dots' }, LOCAL);
  assert.equal(pageMeta(doc, last).bg, 'dots');
  addItem(doc, { id: 'a', page: mid, pts: line(0, 10) }, LOCAL);
  addItem(doc, { id: 'b', page: last, pts: line(0, 10) }, LOCAL);
  assert.equal(clearPage(doc, mid, LOCAL), 1);
  assert.deepEqual([...strokesOf(doc).keys()], ['b']);
});

test('PDF: заголовок, число страниц и таблица ссылок сходятся', () => {
  const jpeg = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3, 0xff, 0xd9]);
  const pdf = buildPdf([{ jpeg, w: 10, h: 14 }, { jpeg, w: 10, h: 14 }]);
  const text = Buffer.from(pdf).toString('latin1');
  assert.ok(text.startsWith('%PDF-1.4'));
  assert.ok(text.includes('/Count 2'));
  assert.ok(text.trimEnd().endsWith('%%EOF'));
  // Смещение xref указывает ровно на слово xref, а каждая запись — на «N 0 obj».
  const xref = Number(text.match(/startxref\n(\d+)/)[1]);
  assert.equal(text.slice(xref, xref + 4), 'xref');
  const entries = text.slice(xref).split('\n').slice(3, 3 + 8);
  entries.forEach((e, i) => {
    const off = Number(e.slice(0, 10));
    assert.equal(text.slice(off, off + `${i + 1} 0 obj`.length), `${i + 1} 0 obj`);
  });
});

test('чужие адреса картинок доска не загружает', async () => {
  const seen = [];
  globalThis.Image = class {
    set src(v) {
      seen.push(v);
    }
  };
  const { imageFor } = await import('../client/render.js');
  assert.equal(imageFor('https://evil.example/pixel.png', () => {}).failed, true);
  assert.equal(imageFor('javascript:alert(1)', () => {}).failed, true);
  assert.equal(imageFor(`assets/${'a'.repeat(40)}.png`, () => {}).failed, false);
  assert.equal(imageFor('data:image/png;base64,AAAA', () => {}).failed, false);
  assert.deepEqual(seen, [`assets/${'a'.repeat(40)}.png`, 'data:image/png;base64,AAAA']);
});

test('вставка файла кусками отменяется одним шагом, даже если между кусками писали', () => {
  const doc = new Y.Doc();
  const undo = makeUndoManager(doc, 'я');
  const add = (id) => addItem(doc, { kind: 'text', id, page: 'p', x: 0, y: 0, text: id }, 'я');
  const file = {};
  add('до');
  sameStep(undo, file, () => { add('стр1'); });
  add('линия');
  sameStep(undo, file, () => { add('стр2'); });
  sameStep(undo, file, () => { add('стр3'); });
  const ids = () => [...strokesOf(doc).keys()].sort();
  undo.undo();
  assert.deepEqual(ids(), ['до', 'стр1', 'стр2', 'стр3']);
  undo.undo();
  assert.deepEqual(ids(), ['до']);
  undo.redo();
  assert.deepEqual(ids(), ['до', 'стр1', 'стр2', 'стр3']);
  undo.undo();
  undo.undo();
  assert.deepEqual(ids(), []);
});

test('новая линия ложится поверх, даже если у соседа часы спешат', () => {
  const doc = new Y.Doc();
  addItem(doc, { kind: 'text', id: 'сосед', page: 'p', x: 0, y: 0, text: 'а', t: Date.now() + 86400000 }, 'он');
  for (const id of ['я1', 'я2']) addItem(doc, { kind: 'text', id, page: 'p', x: 0, y: 0, text: id }, 'я');
  assert.deepEqual(sortedStrokes(doc).map((it) => it.id), ['сосед', 'я1', 'я2']);
});
