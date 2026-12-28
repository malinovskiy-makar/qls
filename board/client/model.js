// Модель документа доски: что и как лежит в Y.Doc.
// Используется и интерфейсом, и тестами — поэтому без DOM.
//
//   pages    Y.Array<string>         идентификаторы страниц по порядку
//   pageMeta Y.Map<pageId, Meta>     фон страницы: { bg: 'grid'|'lines'|'dots'|'blank',
//                                    img?: { src, w, h } } — например, страница PDF;
//                                    field: true — поле без границ (см. field.js)
//   strokes  Y.Map<id, Item>         всё, что на листах: линии, фигуры, текст,
//                                    картинки (вид — поле kind, см. geom.js).
//                                    Элемент не правят по частям: правка = новый
//                                    объект под тем же id (сдвиг, перекраска).
//
// Линия (kind нет) = {
//   id, page,            // идентификатор и страница
//   author,              // clientID автора (для «отменить только своё»)
//   tool,                // 'pen' | 'pencil' | 'marker'
//   color, size, th,     // цвет, толщина, сужение от нажима (0 = ровная линия)
//   pts,                 // [x, y, нажим, x, y, нажим, …] в координатах страницы
//   t                    // порядок рисования (для того, кто сверху)
// }

import * as Y from 'yjs';
import { itemHit } from './geom.js';

export const PAGE_W = 1000;
export const PAGE_H = 1414;
export const PAGE_GAP = 40;
export const FIRST_PAGE = 'p1';

export const pagesOf = (doc) => doc.getArray('pages');
export const strokesOf = (doc) => doc.getMap('strokes');
export const pageMetaOf = (doc) => doc.getMap('pageMeta');
export const BACKGROUNDS = ['grid', 'lines', 'dots', 'blank'];

// Страницы без повторов: если два человека без связи одновременно создали
// первую страницу, в массиве будет два 'p1' — показываем один.
export function pageList(doc) {
  const seen = new Set();
  const out = [];
  for (const id of pagesOf(doc).toArray()) {
    if (!seen.has(id)) {
      seen.add(id);
      out.push(id);
    }
  }
  return out;
}

// field — новая доска: одно поле без границ вместо листа. Доска, у которой
// листы уже есть, не меняется.
export function ensureFirstPage(doc, origin, field = false) {
  if (pagesOf(doc).length === 0) {
    doc.transact(() => {
      pagesOf(doc).push([FIRST_PAGE]);
      if (field) pageMetaOf(doc).set(FIRST_PAGE, { bg: 'grid', field: true });
    }, origin);
  }
}

let pageCounter = 0;
export function addPage(doc, origin, meta = null, index = null) {
  pageCounter += 1;
  const id = `p${doc.clientID.toString(36)}${Date.now().toString(36)}${pageCounter}`;
  doc.transact(() => {
    const pages = pagesOf(doc);
    if (index == null || index >= pages.length) pages.push([id]);
    else pages.insert(index, [id]);
    if (meta) pageMetaOf(doc).set(id, meta);
  }, origin);
  return id;
}

export function pageMeta(doc, id) {
  return pageMetaOf(doc).get(id) || { bg: 'grid' };
}

export function setPageMeta(doc, id, patch, origin) {
  doc.transact(() => pageMetaOf(doc).set(id, { ...pageMeta(doc, id), ...patch }), origin);
}

let counter = 0;
export function newStrokeId(doc) {
  counter += 1;
  return `${doc.clientID.toString(36)}-${Date.now().toString(36)}-${counter}`;
}

const round = (v) => Math.round(v * 10) / 10;

// Время нового элемента: он всегда поверх того, что уже лежит. У соседа часы
// могут спешить, и тогда свежая линия по своим часам ложилась бы под старые.
const tops = new WeakMap();
export function nextT(doc) {
  let top = tops.get(doc);
  if (!top) {
    top = { t: 0 };
    tops.set(doc, top);
    const map = strokesOf(doc);
    const see = (it) => {
      if (it?.t > top.t) top.t = it.t;
    };
    map.forEach(see);
    map.observe((ev) => ev.keysChanged.forEach((id) => see(map.get(id))));
  }
  top.t = Math.max(Date.now(), top.t + 1);
  return top.t;
}

function normalize(doc, item) {
  const s = { ...item, author: item.author ?? doc.clientID, t: item.t ?? nextT(doc) };
  // Координаты — до десятой доли, нажим у линии пера (каждое третье число) —
  // до сотой: при шаге 0,1 толщина линии менялась ступеньками.
  if (s.pts) {
    const ink = (s.kind || 'ink') === 'ink';
    s.pts = s.pts.map((v, i) => (ink && i % 3 === 2 ? Math.round(v * 100) / 100 : round(v)));
  }
  return s;
}

export function addStroke(doc, stroke, origin) {
  const s = normalize(doc, stroke);
  doc.transact(() => strokesOf(doc).set(s.id, s), origin);
  return s;
}

export const addItem = addStroke;

// Одна правка — одно «отменить»: удалить одни элементы, положить другие
// (новые или изменённые под прежним id).
export function replaceItems(doc, removeIds, items, origin) {
  const map = strokesOf(doc);
  doc.transact(() => {
    for (const id of removeIds) if (map.has(id)) map.delete(id);
    for (const it of items) map.set(it.id, normalize(doc, it));
  }, origin);
}

export function clearPage(doc, page, origin) {
  const ids = [];
  for (const [id, it] of strokesOf(doc)) if (it.page === page) ids.push(id);
  if (ids.length) eraseStrokes(doc, ids, origin);
  return ids.length;
}

export function eraseStrokes(doc, ids, origin) {
  const map = strokesOf(doc);
  doc.transact(() => {
    for (const id of ids) if (map.has(id)) map.delete(id);
  }, origin);
}

// Долгая вставка кладёт на доску кусками, а человек в это время пишет. Куски с
// одной меткой складываем в один шаг отмены, его линии между ними — в свои.
export function sameStep(um, tag, fn) {
  um.stopCapturing();
  const top = um.undoStack.at(-1);
  fn();
  um.stopCapturing();
  const step = um.undoStack.at(-1);
  if (!step || step === top) return;
  const first = um.undoStack.find((s) => s.meta.get('step') === tag);
  if (!first) {
    step.meta.set('step', tag);
    return;
  }
  first.insertions = Y.mergeDeleteSets([first.insertions, step.insertions]);
  first.deletions = Y.mergeDeleteSets([first.deletions, step.deletions]);
  um.undoStack.pop();
}

// Отмена только своих действий: UndoManager следит лишь за транзакциями
// с нашим origin, чужие линии и стирания ему не видны.
export function makeUndoManager(doc, origin) {
  const um = new Y.UndoManager([strokesOf(doc), pagesOf(doc), pageMetaOf(doc)], {
    trackedOrigins: new Set([origin]),
    // Всё, что сделано за один жест (например, стирание провёл по пяти линиям),
    // отменяется одним нажатием; границу жеста ставит stopCapturing().
    captureTimeout: 24 * 3600 * 1000,
  });
  // Одно нажатие — ровно один шаг. Yjs сам по себе пропускает шаг, который уже
  // нечего отменять (мою линию сдвинул или стёр сосед), и молча отменяет
  // следующий, более старый: человек жмёт «Отменить» после линии, а пропадает
  // вставленное раньше фото. Поэтому даём Yjs стопку из одного верхнего шага.
  for (const [name, key] of [['undo', 'undoStack'], ['redo', 'redoStack']]) {
    const step = um[name].bind(um);
    um[name] = () => {
      const stack = um[key];
      if (!stack.length) return null;
      const top = stack.pop();
      um[key] = [top];
      try {
        return step();
      } finally {
        um[key] = stack.concat(um[key]);
      }
    };
  }
  return um;
}

// Заливки площадей — всегда под линиями: иначе полупрозрачный цвет ложится
// поверх кривых и подписей.
const under = (it) => (it.kind === 'area' ? 0 : 1);
export function sortedStrokes(doc) {
  return Array.from(strokesOf(doc).values()).sort((a, b) => under(a) - under(b) || a.t - b.t || (a.id < b.id ? -1 : 1));
}

// Касание ластиком (координаты страницы). Подробная геометрия — geom.js.
export const hitStroke = itemHit;

// Куда положить новый блок высотой h (карточку задачи): ниже последней записи
// на доске. Страницы режима «Класс» (у них есть owner) пропускаем. Не влезает
// на страницу — следующая пустая страница, а если её нет, новая в конце.
// boxesOn(id) — рамки того, что лежит на странице. Ответ: { page, y } или
// { page: null, y } — значит, нужна новая страница в конце.
export function placeBelowLast(pageIds, metaOf, boxesOn, h, gap = 32) {
  const top = 32;
  const free = pageIds.filter((id) => !metaOf(id).owner);
  let last = -1;
  let bottom = 0;
  free.forEach((id, i) => {
    const boxes = boxesOn(id);
    if (!boxes.length) return;
    last = i;
    bottom = Math.max(...boxes.map((b) => b.y + b.h));
  });
  if (last < 0) return { page: free[0] || null, y: top };
  const y = bottom + gap;
  if (y + h <= PAGE_H - 16) return { page: free[last], y };
  const next = free.slice(last + 1).find((id) => !boxesOn(id).length);
  return { page: next || null, y: top };
}
