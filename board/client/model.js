// Модель документа доски: что и как лежит в Y.Doc.
// Используется и интерфейсом, и тестами — поэтому без DOM.
//
//   pages   Y.Array<string>         идентификаторы страниц по порядку
//   strokes Y.Map<id, Stroke>       законченные линии; линия не меняется,
//                                   её можно только добавить или удалить
//
// Stroke = {
//   id, page,            // идентификатор и страница
//   author,              // clientID автора (для «отменить только своё»)
//   tool,                // 'pen' | 'marker'
//   color, size, th,     // цвет, толщина, сужение от нажима (0 = ровная линия)
//   pts,                 // [x, y, нажим, x, y, нажим, …] в координатах страницы
//   t                    // порядок рисования (для того, кто сверху)
// }

import * as Y from 'yjs';

export const PAGE_W = 1000;
export const PAGE_H = 1414;
export const PAGE_GAP = 40;
export const FIRST_PAGE = 'p1';

export const pagesOf = (doc) => doc.getArray('pages');
export const strokesOf = (doc) => doc.getMap('strokes');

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

export function ensureFirstPage(doc, origin) {
  if (pagesOf(doc).length === 0) {
    doc.transact(() => pagesOf(doc).push([FIRST_PAGE]), origin);
  }
}

export function addPage(doc, origin) {
  const id = `p${doc.clientID.toString(36)}${Date.now().toString(36)}`;
  doc.transact(() => pagesOf(doc).push([id]), origin);
  return id;
}

let counter = 0;
export function newStrokeId(doc) {
  counter += 1;
  return `${doc.clientID.toString(36)}-${Date.now().toString(36)}-${counter}`;
}

export function addStroke(doc, stroke, origin) {
  const s = { ...stroke, author: doc.clientID, t: stroke.t ?? Date.now() };
  s.pts = s.pts.map((v) => Math.round(v * 10) / 10);
  doc.transact(() => strokesOf(doc).set(s.id, s), origin);
  return s;
}

export function eraseStrokes(doc, ids, origin) {
  const map = strokesOf(doc);
  doc.transact(() => {
    for (const id of ids) if (map.has(id)) map.delete(id);
  }, origin);
}

// Отмена только своих действий: UndoManager следит лишь за транзакциями
// с нашим origin, чужие линии и стирания ему не видны.
export function makeUndoManager(doc, origin) {
  return new Y.UndoManager([strokesOf(doc), pagesOf(doc)], {
    trackedOrigins: new Set([origin]),
    // Всё, что сделано за один жест (например, стирание провёл по пяти линиям),
    // отменяется одним нажатием; границу жеста ставит stopCapturing().
    captureTimeout: 24 * 3600 * 1000,
  });
}

export function sortedStrokes(doc) {
  return Array.from(strokesOf(doc).values()).sort((a, b) => a.t - b.t || (a.id < b.id ? -1 : 1));
}

// Расстояние от точки до линии (для ластика). Координаты страницы.
export function hitStroke(stroke, x, y, radius) {
  const p = stroke.pts;
  const r = radius + (stroke.tool === 'marker' ? stroke.size * 1.5 : stroke.size / 2);
  const r2 = r * r;
  if (p.length === 3) return (p[0] - x) ** 2 + (p[1] - y) ** 2 <= r2;
  for (let i = 0; i + 5 < p.length; i += 3) {
    if (segDist2(x, y, p[i], p[i + 1], p[i + 3], p[i + 4]) <= r2) return true;
  }
  return false;
}

function segDist2(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  let t = len2 ? ((px - ax) * dx + (py - ay) * dy) / len2 : 0;
  t = Math.max(0, Math.min(1, t));
  const cx = ax + t * dx;
  const cy = ay + t * dy;
  return (px - cx) ** 2 + (py - cy) ** 2;
}
