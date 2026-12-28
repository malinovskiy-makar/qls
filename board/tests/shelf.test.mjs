// «Мои доски»: список досок и папок и укладка задачи под последней записью — без браузера.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as Shelf from '../client/shelf.js';
import { placeBelowLast, PAGE_H } from '../client/model.js';

const memStore = () => {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), m };
};

test('пустое хранилище — пустая полка; запрет localStorage не роняет', () => {
  assert.deepEqual(Shelf.loadShelf(memStore()), { v: 1, last: null, folders: [], boards: [] });
  const broken = { getItem() { throw new Error('SecurityError'); }, setItem() { throw new Error('SecurityError'); } };
  assert.equal(Shelf.loadShelf(broken).boards.length, 0);
  assert.equal(Shelf.saveShelf(broken, Shelf.loadShelf(broken)), false);
});

test('чужая версия формата и мусор читаются как пустая полка', () => {
  const s = memStore();
  s.setItem(Shelf.SHELF_KEY, JSON.stringify({ v: 99, boards: [{ room: 'x' }] }));
  assert.equal(Shelf.loadShelf(s).boards.length, 0);
  s.setItem(Shelf.SHELF_KEY, '{не json');
  assert.equal(Shelf.loadShelf(s).boards.length, 0);
});

test('папка, две доски, переложить, переименовать — и всё переживает перезагрузку', () => {
  const s = memStore();
  const sh = Shelf.loadShelf(s);
  Shelf.touchBoard(sh, 'room-aaaaaa', 1000);
  Shelf.touchBoard(sh, 'room-bbbbbb', 2000);
  const f = Shelf.addFolder(sh, '  Уроки   с Андреем ', 'f1');
  assert.equal(f.name, 'Уроки с Андреем');
  Shelf.moveBoard(sh, 'room-aaaaaa', 'f1');
  Shelf.renameBoard(sh, 'room-bbbbbb', 'Монополия');
  Shelf.renameBoard(sh, 'room-bbbbbb', '   '); // пустое имя не принимаем
  Shelf.saveShelf(s, sh);
  const again = Shelf.loadShelf(s);
  assert.equal(again.last, 'room-bbbbbb');
  assert.deepEqual(Shelf.boardsIn(again, 'f1').map((b) => b.room), ['room-aaaaaa']);
  assert.deepEqual(Shelf.boardsIn(again, null).map((b) => b.name), ['Монополия']);
});

test('повторное открытие поднимает доску наверх и не плодит копий', () => {
  const sh = Shelf.loadShelf(memStore());
  Shelf.touchBoard(sh, 'room-aaaaaa', 1000);
  Shelf.touchBoard(sh, 'room-bbbbbb', 2000);
  Shelf.touchBoard(sh, 'room-aaaaaa', 3000);
  assert.equal(sh.boards.length, 2);
  assert.deepEqual(Shelf.boardsIn(sh, null).map((b) => b.room), ['room-aaaaaa', 'room-bbbbbb']);
});

test('убрать из списка и убрать папку не трогают остальное', () => {
  const sh = Shelf.loadShelf(memStore());
  Shelf.touchBoard(sh, 'room-aaaaaa', 1000);
  Shelf.touchBoard(sh, 'room-bbbbbb', 2000);
  Shelf.addFolder(sh, 'Папка', 'f1');
  Shelf.moveBoard(sh, 'room-aaaaaa', 'f1');
  Shelf.removeFolder(sh, 'f1');
  assert.equal(Shelf.findBoard(sh, 'room-aaaaaa').folder, null);
  Shelf.forgetBoard(sh, 'room-bbbbbb');
  assert.equal(sh.last, null);
  assert.deepEqual(sh.boards.map((b) => b.room), ['room-aaaaaa']);
  Shelf.moveBoard(sh, 'room-aaaaaa', 'нет-такой');
  assert.equal(Shelf.findBoard(sh, 'room-aaaaaa').folder, null);
});

test('подпись «когда открывал»', () => {
  const now = new Date(2026, 11, 28, 15, 0).getTime();
  assert.equal(Shelf.openedLabel(new Date(2026, 11, 28, 9, 5).getTime(), now), 'сегодня 09:05');
  assert.equal(Shelf.openedLabel(new Date(2026, 11, 27, 23, 0).getTime(), now), 'вчера 23:00');
  assert.equal(Shelf.openedLabel(new Date(2026, 11, 3).getTime(), now), '3 дек');
  assert.equal(Shelf.openedLabel(new Date(2025, 4, 1).getTime(), now), '1 мая 2025');
});

// Укладка задачи: страницы и рамки того, что на них лежит.
const place = (pages, h, metas = {}) => placeBelowLast(Object.keys(pages), (id) => metas[id] || {}, (id) => pages[id], h);

test('задача ложится под последней записью, а не поверх', () => {
  const spot = place({ p1: [{ x: 10, y: 40, w: 300, h: 100 }, { x: 0, y: 300, w: 50, h: 60 }] }, 200);
  assert.deepEqual(spot, { page: 'p1', y: 392 });
});

test('пустая доска — верх первой страницы', () => {
  assert.deepEqual(place({ p1: [], p2: [] }, 200), { page: 'p1', y: 32 });
});

test('не влезает — следующая пустая страница, а если её нет, новая', () => {
  const full = [{ x: 0, y: 0, w: 10, h: PAGE_H - 300 }];
  assert.deepEqual(place({ p1: full, p2: [] }, 400), { page: 'p2', y: 32 });
  assert.deepEqual(place({ p1: full }, 400), { page: null, y: 32 });
});

test('запись на дальней странице важнее пустых страниц перед ней', () => {
  assert.deepEqual(place({ p1: [], p2: [{ x: 0, y: 100, w: 10, h: 10 }] }, 100), { page: 'p2', y: 142 });
});

test('листы режима «Класс» пропускаются', () => {
  const spot = place({ p1: [{ x: 0, y: 0, w: 10, h: 50 }], k1: [{ x: 0, y: 0, w: 10, h: 900 }] }, 100, { k1: { owner: 'u1' } });
  assert.deepEqual(spot, { page: 'p1', y: 82 });
});

test('вторая доска за день получает своё название', () => {
  const shelf = Shelf.loadShelf(memStore());
  const day = new Date(2026, 11, 28, 12).getTime();
  Shelf.touchBoard(shelf, 'room-one', day);
  Shelf.touchBoard(shelf, 'room-two', day);
  assert.deepEqual(shelf.boards.map((b) => b.name), ['Доска от 28 дек', 'Доска от 28 дек, 2']);
  assert.equal(Shelf.freeName(shelf, day), 'Доска от 28 дек, 3');
});
