// Интерфейс доски: инструменты, страницы, масштаб, совместная работа.
// Версия для уроков: ручка, карандаш, маркер, ластик двух видов, лассо,
// фигуры, текст, картинки и PDF, выгрузка в PDF, «следовать за учителем».

import * as Y from 'yjs';
import { IndexeddbPersistence } from 'y-indexeddb';
import { Awareness } from 'y-protocols/awareness';
import { BoardProvider } from './provider.js';
import { RecStore } from './rec-store.js';
import {
  PAGE_W, PAGE_H, PAGE_GAP, FIRST_PAGE, pageList, ensureFirstPage, addPage, newStrokeId, addItem, eraseStrokes,
  replaceItems, makeUndoManager, sameStep, nextT, sortedStrokes, strokesOf, pagesOf, pageMetaOf, pageMeta, setPageMeta, clearPage,
  placeBelowLast,
} from './model.js';
import { kindOf, itemHit, itemBBox, inLasso, cutInk, dropRepeats, freshSamples, transformItem, unionBox, textBox, measureTextWith, TEXT_LINE } from './geom.js';
import {
  inkPath, paintInk, paintItem, paintField, paintPage, paintShape, imageFor, loadHandFont, HAND_FAMILY, problemLayout, smoothInk, textLineWidth,
  meanPenWidth,
} from './render.js';
import {
  SYMBOLS, axesAt, nextLabels, paintArea, paintPoint, snapLines, snapPoint,
} from './econ.js';
import { TEMPLATES, paramsOf } from './graph.js';
import { encodeRec, encodeLog, decodeRec, Replay } from './recording.js';
import { problemFromApi, figureUrls, optionLabels, texToText, texSource, cutOpenMath } from './problem.js';
import { fillText, loadMath } from './math.js';
import { applyEvent, dropRefs, readEvents } from './ask-stream.js';
import { decodeFile, encodeImage, storeImage, renderPdf, loadPdfjs, MAX_PDF_PAGES } from './assets.js';
import { importGaps, importPdf } from './import-pdf.js';
import { buildPdf } from './pdf-export.js';
import * as Shelf from './shelf.js';
import { neatGraph } from './neat.js';
import { findLabels, placeLabels } from './neat-labels.js';
import { readLabels } from './neat-read.js';
import {
  isField, findSpot, alignLeft, fieldTiles, axesTemplate, AXES_TEMPLATES, TEMPLATE_W, TEMPLATE_H, SOLVE_GAP,
} from './field.js';

// localStorage бывает запрещён (встроенные окна, приватный режим) — не падаем и
// держим значения в памяти: список досок и настройки живут, пока открыта вкладка.
const memory = new Map();
const store = {
  get(k) {
    if (memory.has(k)) return memory.get(k); // не влезло в localStorage — там старое
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  },
  set(k, v) {
    try {
      localStorage.setItem(k, v);
      memory.delete(k);
    } catch {
      memory.set(k, String(v));
    }
  },
};

measureTextWith(textLineWidth);

// ---------- Комната и соединение ----------

const params = new URLSearchParams(location.search);
// Встроена в страницу сайта (раздел «Встраивание в страницу сайта» ниже).
const EMBED = params.get('embed') === '1';
const ROOM_RE = /^[A-Za-z0-9_-]{6,64}$/;
// «Мои доски» (shelf.js): список хранится в этом браузере. Во встроенном режиме полки нет.
const shelfStore = { getItem: (k) => store.get(k), setItem: (k, v) => store.set(k, v) };
const shelf = EMBED ? null : Shelf.loadShelf(shelfStore);
let room = params.get('b');
// Без адреса комнаты открываем последнюю доску с полки: в файле без сервера
// адрес часто нельзя поменять, и каждая загрузка иначе давала бы новую доску.
if ((!room || !ROOM_RE.test(room)) && shelf && shelf.last && ROOM_RE.test(shelf.last)) room = shelf.last;
if (!room || !ROOM_RE.test(room)) room = randomId(10);
if (params.get('b') !== room) {
  params.set('b', room);
  try {
    history.replaceState(null, '', `${location.pathname}?${params}`);
  } catch {
    /* во встроенном окне адрес менять нельзя — не страшно */
  }
}
// Без сервера (например, проверка пера в отдельной странице) — только своё устройство.
const LOCAL_ONLY = params.get('local') === '1' || location.protocol === 'file:' || !!window.BOARD_LOCAL_ONLY;
// Список общий у всех вкладок: перечитать, поменять, сохранить. Иначе вкладка,
// открытая с утра, записала бы поверх свой старый список.
function changeShelf(fn) {
  Object.assign(shelf, Shelf.loadShelf(shelfStore));
  const out = fn();
  Shelf.saveShelf(shelfStore, shelf);
  return out;
}
if (shelf) changeShelf(() => Shelf.touchBoard(shelf, room));
const EMBED_PID = Number(params.get('problem')) || 0;
const EMBED_ASK = params.get('ask') === '1';
if (EMBED) document.body.classList.add('embed');

const FIRST = { first: true }; // первый лист появляется сам: отменять его нечего
const LOCAL = { local: true }; // origin своих правок — по нему работает «отменить»
let me = loadMe();

// Одна открытая доска: общий документ, личный слой, отмена, присутствие. Доски
// переключаются на месте, без перезагрузки страницы: во встроенном окне
// просмотра переход по адресу открывает пустую страницу. Открытые доски
// остаются в памяти — там, где IndexedDB запрещён, это единственная копия.
const openBoards = new Map(); // комната -> доска

// Пускает ли браузер в IndexedDB. Где запрещён, доска живёт в памяти: сама
// y-indexeddb в таком случае бросает ошибки, которые некому поймать.
const canStore = new Promise((ok) => {
  try {
    const q = indexedDB.open('weco-board-check');
    q.onsuccess = () => {
      q.result.close();
      ok(true);
    };
    q.onerror = () => ok(false);
  } catch {
    ok(false);
  }
});

function loadBoard(r) {
  const known = openBoards.get(r);
  if (known) return known;
  const d = new Y.Doc();
  // Личный слой: свои пометки ученика. Отдельный документ, живёт только в этом
  // браузере (IndexedDB) и на сервер не уходит никогда — учитель его не видит.
  const priv = new Y.Doc();
  const b = {
    room: r, doc: d, priv, awareness: new Awareness(d), stored: Promise.resolve(true), cam: null,
    page: FIRST_PAGE, fieldCam: null, touched: false, // поле: какой лист на экране, где стояли на общем, двигал ли человек экран
    sharedUndo: makeUndoManager(d, LOCAL), privUndo: makeUndoManager(priv, LOCAL),
  };
  // Своё присутствие появляется, только когда доска открыта (useBoard).
  b.awareness.setLocalState(null);
  // Прочитали ли мы, что сохранено: true — да (или хранилища нет вовсе),
  // false — хранилище молчит. Во втором случае пустую доску полем не делаем:
  // вдруг это старая доска из листов, которая ещё не прочиталась.
  b.stored = Promise.race([
    canStore.then((can) => {
      if (!can) return true;
      const idb = new IndexeddbPersistence(`weco-board-${r}`, d);
      new IndexeddbPersistence(`weco-board-private-${r}`, priv);
      return idb.whenSynced.then(() => true);
    }),
    new Promise((ok) => setTimeout(() => ok(false), 4000)),
  ]);
  watchBoard(b);
  openBoards.set(r, b);
  return b;
}

// Связь с сервером; в файле без сервера — null. fresh — доску только что создали,
// ждать сохранённое незачем.
function connectBoard(b, fresh = false) {
  if (LOCAL_ONLY) {
    if (fresh) ensureFirstPage(b.doc, FIRST, true);
    else b.stored.then((read) => {
      ensureFirstPage(b.doc, FIRST, read);
      openView(b);
    });
    return null;
  }
  const base = location.pathname.replace(/\/[^/]*$/, '');
  const p = new BoardProvider(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${base}/ws/${b.room}`, b.doc, { awareness: b.awareness });
  p.on('status', updateStatus);
  p.on('rtt', updateStatus);
  p.on('live', (msg) => provider === p && onRemoteLive(msg)); // с прежней доски живое уже не нужно
  b.stored.then(() => openView(b)); // до ответа сервера показываем то, что сохранено здесь
  p.on('synced', async () => {
    const read = await b.stored;
    ensureFirstPage(b.doc, FIRST, read && !EMBED);
    openView(b);
    embedPrefill().catch(() => toast('Условие не загрузилось — решайте на чистом листе', 4000));
  });
  return p;
}

let board;
let doc;
let privDoc;
let awareness;
let sharedUndo;
let privUndo;
let undo; // действует на тот слой, в котором сейчас пишем
let provider = null;
let privateMode = false;
let showPrivate = true;
const layer = () => (privateMode ? privDoc : doc);
const undoOf = (d) => (d === privDoc ? privUndo : sharedUndo);

// Куда ляжет то, что человек вставляет: доску, лист и слой запоминаем в начале
// действия. Пока файл или задача грузятся, он может вернуться на общий лист (и
// своё «для себя» увидели бы все), а учитель — увести его на лист одноклассника.
const target = () => ({ board, at: layer(), priv: privateMode, undo, page: currentPage(), view: viewRect() });

function useBoard(b, fresh) {
  board = b;
  room = b.room;
  ({ doc, priv: privDoc, awareness, sharedUndo, privUndo } = b);
  undo = sharedUndo;
  awareness.setLocalState({ user: me, cursor: null, view: null });
  provider = connectBoard(b, fresh);
}
useBoard(loadBoard(room));

// ---------- Инструменты и их настройки ----------

const INK = ['#1d1d1f', '#6b7280', '#2563eb', '#dc2626', '#16a34a', '#ea580c', '#7c3aed', '#0891b2'];
const HIGHLIGHT = ['#facc15', '#4ade80', '#f472b6', '#60a5fa', '#fb923c'];
const SIZES = {
  pen: [1.5, 2.5, 3.5, 5, 8],
  pencil: [1.5, 2.5, 3.5, 5, 8],
  marker: [2.5, 4, 6],
  shape: [1.5, 2.5, 4],
  axes: [1.5, 2.5, 4],
  text: [18, 26, 38, 56],
  eraser: [6, 14, 30], // радиус в пикселях экрана
};
const SHAPES = [
  ['line', 'Линия'],
  ['arrow', 'Стрелка'],
  ['rect', 'Прямоугольник'],
  ['ellipse', 'Эллипс'],
];
const ERASE_KINDS = [
  ['pen', 'Ручка'],
  ['pencil', 'Карандаш'],
  ['marker', 'Маркер'],
  ['shape', 'Фигуры и точки', 'Фигуры'],
  ['obj', 'Картинки, текст, задачи', 'Объекты'],
];

const DEFAULTS = {
  kind: 'pen',
  pen: { color: INK[0], size: 2.5, even: false },
  pencil: { color: INK[1], size: 2.5 },
  marker: { color: HIGHLIGHT[0], size: 4 },
  shape: { color: INK[0], size: 2.5, shape: 'line', dash: false },
  axes: { color: INK[0], size: 2.5 },
  text: { color: INK[0], size: 26 },
  ask: {},
  hand: {},
  point: { color: '#1d1d1f' },
  area: { color: '#16a34a' },
  laser: {},
  eraser: { mode: 'part', size: 14, filter: { pen: true, pencil: true, marker: true, shape: true, obj: true } },
};
const settings = loadSettings();
const tool = () => settings[settings.kind] || {};
const INK_TOOLS = new Set(['pen', 'pencil', 'marker']);

let stylusOnly = store.get('weco-board-stylus') === '1';
let stylusSeen = false;

const cam = { x: 0, y: 0, z: 1 };
let viewW = 0;
let viewH = 0;
let dpr = 1;

const stage = document.getElementById('stage');
const baseCanvas = document.getElementById('base');
const liveCanvas = document.getElementById('live');
const bctx = baseCanvas.getContext('2d');
// desynchronized снижает задержку пера в Chrome/Android; Safari флаг просто игнорирует.
const lctx = liveCanvas.getContext('2d', { desynchronized: true }) || liveCanvas.getContext('2d');

const pathCache = new Map(); // id линии -> Path2D в координатах страницы
const remoteLive = new Map(); // id -> живой чужой штрих или фигура
let current = null; // то, что я сейчас делаю пером: линия, фигура, ластик, лассо, сдвиг
let predicted = [];
let selection = null; // { page, ids: Set } — выделенное лассо
let editing = null; // { id, el } — текст, который сейчас набирают
let following = null; // clientID того, за кем следую
let baseDirty = true;
let camDirty = false; // сдвинулся только экран, доска та же
let liveDirty = true;
const redraw = () => {
  baseDirty = liveDirty = true;
};

// ---------- Геометрия ----------

// Доска-поле показывает одну страницу: общее поле или, в режиме «Класс», лист
// ученика (он тоже поле). Доска из листов — ленту страниц, как раньше.
const onField = () => isField(doc);

function shownPage() {
  const pages = pageList(doc);
  return pages.includes(board.page) ? board.page : pages[0] || null;
}

function pageTop(index) {
  return onField() ? 0 : index * (PAGE_H + PAGE_GAP);
}

let stageRect = { left: 0, top: 0 };
// Координаты события относительно листа. Не offsetX: у «склеенных» событий пера
// (getCoalescedEvents) в Safari и Chrome нет надёжной цели, offsetX бывает 0.
function local(e) {
  return [e.clientX - stageRect.left, e.clientY - stageRect.top];
}

function toWorld(sx, sy) {
  return { x: sx / cam.z + cam.x, y: sy / cam.z + cam.y };
}

function toScreen(page, x, y) {
  const idx = pageIndex(page);
  return { x: (x - cam.x) * cam.z, y: (pageTop(idx) + y - cam.y) * cam.z };
}

function locate(wx, wy) {
  const pages = pageList(doc);
  if (onField()) {
    const page = shownPage();
    return page ? { page, index: pages.indexOf(page), x: wx, y: wy } : null;
  }
  const index = Math.floor(wy / (PAGE_H + PAGE_GAP));
  if (index < 0 || index >= pages.length) return null;
  const ly = wy - pageTop(index);
  if (wx < 0 || wx > PAGE_W || ly < 0 || ly > PAGE_H) return null;
  return { page: pages[index], index, x: wx, y: ly };
}

// Точка на конкретной странице, даже если перо ушло за её край.
function onPage(page, e) {
  const w = toWorld(...local(e));
  return { x: w.x, y: w.y - pageTop(pageIndex(page)) };
}

// Номер страницы; −1 — её нет или, на доске-поле, она сейчас не на экране.
function pageIndex(pageId) {
  if (onField() && pageId !== shownPage()) return -1;
  return pageList(doc).indexOf(pageId);
}

// Страница, которая сейчас в середине экрана.
function currentPage() {
  const pages = pageList(doc);
  if (!pages.length) return null;
  if (onField()) return shownPage();
  const cy = cam.y + viewH / cam.z / 2;
  const idx = Math.max(0, Math.min(pages.length - 1, Math.floor(cy / (PAGE_H + PAGE_GAP))));
  return pages[idx];
}

function fitWidth() {
  const z = Math.min(2, (viewW - 24) / PAGE_W);
  cam.z = z;
  cam.x = -(viewW / z - PAGE_W) / 2;
  cam.y = -12 / z;
}

// Рамка элемента: элемент не правят по частям, поэтому рамку считаем один раз.
const boxes = new WeakMap();
function boxOf(it) {
  let b = boxes.get(it);
  if (!b) boxes.set(it, (b = itemBBox(it)));
  return b;
}

// Всё видимое в порядке рисования; пересобираем, только когда доска изменилась.
let drawList = { ver: -1 };
function paintOrder() {
  if (drawList.ver !== docVer || drawList.priv !== showPrivate || drawList.board !== board) {
    const items = showPrivate ? [...sortedStrokes(doc), ...sortedStrokes(privDoc)] : sortedStrokes(doc);
    drawList = { ver: docVer, priv: showPrivate, board, items, extents: new Map() };
  }
  return drawList.items;
}

// Что занято на странице: { box, last } — общая рамка и последняя запись.
function extentOf(page) {
  const items = paintOrder();
  let e = drawList.extents.get(page);
  if (!e) {
    e = { box: null, last: null };
    const own = items.filter((it) => it.page === page);
    if (own.length) {
      e.box = unionBox(own.map(boxOf));
      e.last = own.reduce((a, b) => ((b.t || 0) >= (a.t || 0) ? b : a));
    }
    drawList.extents.set(page, e);
  }
  return e;
}

function viewRect() {
  return { x: cam.x, y: cam.y, w: viewW / cam.z, h: viewH / cam.z };
}
const crosses = (a, b) => a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;

// ---------- Поле: не потеряться ----------

const CAM_KEY = 'weco-board-cam';
let camTimer = 0;

function savedCams() {
  try {
    return JSON.parse(store.get(CAM_KEY) || '{}') || {};
  } catch {
    return {};
  }
}

// Где стояли на этой доске — на этом устройстве. Храним середину экрана, чтобы
// место совпало и в окне другого размера.
function saveCam() {
  clearTimeout(camTimer);
  camTimer = 0;
  if (!onField() || !board.touched || shownPage() !== FIRST_PAGE || !viewW) return;
  const all = savedCams();
  const v = viewRect();
  all[room] = { cx: Math.round(v.x + v.w / 2), cy: Math.round(v.y + v.h / 2), z: Math.round(cam.z * 1000) / 1000, t: Date.now() };
  const keep = Object.entries(all).sort((a, b) => b[1].t - a[1].t).slice(0, 60);
  store.set(CAM_KEY, JSON.stringify(Object.fromEntries(keep)));
}
window.addEventListener('pagehide', saveCam);

function centerOn(cx, cy, z = cam.z) {
  cam.z = clampZoom(z);
  cam.x = cx - viewW / cam.z / 2;
  cam.y = cy - viewH / cam.z / 2;
}

// Первый показ доски: где закрыли, иначе у последней записи, иначе пустое поле.
// Пока человек сам не двигал экран и не писал.
function openView(b) {
  if (b !== board || b.touched || !viewW || !onField()) return;
  const at = savedCams()[room];
  if (at && Number.isFinite(at.cx) && Number.isFinite(at.cy) && at.z > 0) {
    centerOn(at.cx, at.cy, at.z);
    clampCam();
  } else if (extentOf(FIRST_PAGE).last) lookAtLast();
  else {
    cam.z = Math.max(0.5, Math.min(1.25, viewW / 1200));
    cam.x = cam.y = -40 / cam.z;
  }
  cameraMoved();
}

function lookAtLast() {
  const { last } = extentOf(shownPage());
  if (!last) return;
  const b = boxOf(last);
  const z = Math.max(0.5, Math.min(1.5, cam.z));
  // Большая карточка — с левого верхнего угла, строчка — чуть ниже середины.
  const v = { w: viewW / z, h: viewH / z };
  centerOn(b.w > v.w * 0.9 ? b.x + v.w / 2 - 24 / z : b.x + b.w / 2, b.h > v.h * 0.8 ? b.y + v.h / 2 - 24 / z : b.y + b.h / 2 - v.h * 0.1, z);
  clampCam();
}

function wholeZoom() {
  const { box } = extentOf(shownPage());
  const pad = 48;
  return box ? Math.min(1, (viewW - pad) / box.w, (viewH - pad) / box.h) : 1;
}

function overview() {
  const { box } = extentOf(shownPage());
  if (box) centerOn(box.x + box.w / 2, box.y + box.h / 2, wholeZoom());
}

// Кнопки в углу поля. На пустой доске их нет: появляются, когда есть куда вернуться.
const fieldNav = document.createElement('div');
fieldNav.className = 'fieldnav';
fieldNav.hidden = true;
stage.appendChild(fieldNav);
let navKey = '';
let backCam = null; // откуда ушли смотреть всю доску

// Мой лист из последней раздачи: после перезагрузки ученик снова на общей доске.
function mySheet() {
  let best = null;
  let at = -1;
  pageMetaOf(doc).forEach((m, id) => {
    if (m.owner === me.id && (m.roundAt || 0) > at && pageList(doc).includes(id)) [best, at] = [id, m.roundAt || 0];
  });
  return best;
}

function updateFieldNav() {
  const page = shownPage();
  const show = [];
  if (onField() && page) {
    const { box, last } = extentOf(page);
    const v = viewRect();
    if (page !== FIRST_PAGE) show.push('home');
    if (mySheet() && page !== mySheet()) show.push('mine');
    if (last && !crosses(boxOf(last), v)) show.push('last');
    if (backCam) show.push('back');
    else if (box && (box.x < v.x || box.y < v.y || box.x + box.w > v.x + v.w || box.y + box.h > v.y + v.h)) show.push('all');
  }
  const key = show.join();
  if (key === navKey) return;
  navKey = key;
  fieldNav.innerHTML = '';
  fieldNav.hidden = !show.length;
  const go = (text, title, fn) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = text;
    b.title = title;
    b.addEventListener('click', () => {
      backCam = null;
      fn();
      cameraMoved(true);
    });
    fieldNav.appendChild(b);
  };
  if (show.includes('home')) go('← Общая доска', 'Вернуться с отдельного листа на общую доску', () => showPage(FIRST_PAGE));
  if (show.includes('mine')) go('Мой лист', 'Вернуться на лист, который раздал учитель', () => showPage(mySheet()));
  if (show.includes('last')) go('К последней записи', 'Показать то, что написали последним', lookAtLast);
  if (show.includes('all')) {
    go('Вся доска', 'Показать всю доску целиком', () => {
      const from = { ...cam };
      overview();
      backCam = from;
    });
  }
  if (show.includes('back')) {
    const from = backCam;
    go('Обратно', 'Вернуться туда, где были', () => Object.assign(cam, from));
  }
}

// Доска-поле: сменить страницу на экране (общее поле ↔ лист ученика).
function showPage(id) {
  if (!pageList(doc).includes(id) || id === shownPage()) return;
  commitEditor();
  if (areaDraft) commitArea();
  closeAsk();
  clearSelection();
  if (shownPage() === FIRST_PAGE) {
    saveCam();
    board.fieldCam = { ...cam };
  }
  board.page = id;
  backCam = null;
  if (id === FIRST_PAGE && board.fieldCam) Object.assign(cam, board.fieldCam);
  else {
    const from = pageMeta(doc, id).from || extentOf(id).box;
    if (from) centerOn(from.x + from.w / 2, from.y + from.h / 2, Math.min(1.5, viewW / from.w, viewH / from.h));
  }
  renderToolbar();
}

function clampCam() {
  if (onField()) {
    // Писать можно в любую сторону, но уйти дальше экрана от записей нельзя:
    // иначе по пустому полю не найти дорогу назад.
    const b = extentOf(shownPage()).box || { x: 0, y: 0, w: 0, h: 0 };
    const v = viewRect();
    const px = v.w + 2000;
    const py = v.h + 2000;
    cam.x = Math.max(b.x - px, Math.min(b.x + b.w + px - v.w, cam.x));
    cam.y = Math.max(b.y - py, Math.min(b.y + b.h + py - v.h, cam.y));
    return;
  }
  const pages = Math.max(1, pageList(doc).length);
  const total = pageTop(pages) - PAGE_GAP;
  const minY = -viewH / cam.z + 80 / cam.z;
  const maxY = total - 80 / cam.z;
  cam.y = Math.max(minY, Math.min(maxY, cam.y));
  const minX = -viewW / cam.z + 80 / cam.z;
  const maxX = PAGE_W - 80 / cam.z;
  cam.x = Math.max(minX, Math.min(maxX, cam.x));
}

function scrollToPage(id) {
  if (onField()) {
    showPage(id);
    cameraMoved();
    return;
  }
  const idx = pageIndex(id);
  if (idx < 0) return;
  cam.y = pageTop(idx) - 12 / cam.z;
  clampCam();
  cameraMoved();
}

// ---------- Отрисовка ----------

function pathFor(s) {
  let p = pathCache.get(s.id);
  if (!p) {
    p = inkPath(s, true);
    pathCache.set(s.id, p);
  }
  return p;
}

function setWorldTransform(ctx, pageIdx) {
  ctx.setTransform(dpr * cam.z, 0, 0, dpr * cam.z, -cam.x * cam.z * dpr, (pageTop(pageIdx) - cam.y) * cam.z * dpr);
}

const onAssetLoad = () => redraw();

// Элементы, которые сейчас рисуются не на основном слое (их тащат или правят).
function hiddenOnBase(it) {
  if (editing && editing.id === it.id) return true;
  if (current && current.kind === 'ptdrag' && current.item.id === it.id) return true;
  return current && current.kind === 'move' && selection && selection.ids.has(it.id);
}

// ---------- Большое поле: двигаем готовую картинку, а не рисуем заново ----------
//
// На доске в тысячи линий полная отрисовка дольше кадра. Пока меняется только
// экран: при сдвиге картинку сдвигаем и дорисовываем открывшуюся полосу, при
// масштабе растягиваем последнюю чёткую и перерисовываем, когда жест замер.

let drawn = null; // { x, y, z, count, ms } — экран, для которого нарисован базовый слой
let crisp = null; // { canvas, x, y, z } — последняя чёткая картинка на время масштаба
let settleAt = 0;

const heavy = () => drawn && (drawn.count > 500 || drawn.ms > 8);

function moveBase() {
  if (!onField() || !heavy()) return void drawBase();
  const w = baseCanvas.width;
  const h = baseCanvas.height;
  if (cam.z === drawn.z && !crisp) {
    const s = cam.z * dpr;
    const dx = Math.round((cam.x - drawn.x) * s);
    const dy = Math.round((cam.y - drawn.y) * s);
    if (Math.abs(dx) >= w * 0.8 || Math.abs(dy) >= h * 0.8) return void drawBase();
    if (!dx && !dy) return;
    bctx.setTransform(1, 0, 0, 1, 0, 0);
    bctx.drawImage(baseCanvas, -dx, -dy);
    drawn.x += dx / s;
    drawn.y += dy / s;
    if (dy) paintPart(0, dy > 0 ? h - dy : 0, w, Math.abs(dy));
    if (dx) paintPart(dx > 0 ? w - dx : 0, 0, Math.abs(dx), h);
    return;
  }
  if (!crisp) {
    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    canvas.getContext('2d').drawImage(baseCanvas, 0, 0);
    crisp = { canvas, x: drawn.x, y: drawn.y, z: drawn.z };
  }
  const k = cam.z / crisp.z;
  // Отдалили или приблизили слишком сильно — картинка уже не похожа на доску.
  if (k < 0.55 || k > 3) return void drawBase();
  setWorldTransform(bctx, 0);
  paintField(bctx, pageMeta(doc, shownPage()), cam.z, viewRect());
  bctx.setTransform(1, 0, 0, 1, 0, 0);
  bctx.drawImage(crisp.canvas, (crisp.x - cam.x) * cam.z * dpr, (crisp.y - cam.y) * cam.z * dpr, w * k, h * k);
  settleAt = performance.now() + 140;
}

// Дорисовать на базовом слое один прямоугольник (в точках холста).
function paintPart(px, py, pw, ph) {
  const s = drawn.z * dpr;
  const page = shownPage();
  const rect = { x: drawn.x + px / s, y: drawn.y + py / s, w: pw / s, h: ph / s };
  bctx.save();
  bctx.setTransform(1, 0, 0, 1, 0, 0);
  bctx.beginPath();
  bctx.rect(px, py, pw, ph);
  bctx.clip();
  bctx.setTransform(s, 0, 0, s, -drawn.x * s, -drawn.y * s);
  paintField(bctx, pageMeta(doc, page), drawn.z, rect);
  for (const it of paintOrder()) {
    if (it.page !== page || hiddenOnBase(it) || !crosses(drawnBox(it, 0), rect)) continue;
    paintBaseItem(it);
  }
  bctx.restore();
}

// Издали перо тоньше точки экрана: вместо контура с нажимом хватает ломаной.
const thinCache = new Map();
function paintBaseItem(it) {
  // Один испорченный элемент (его мог прислать кто угодно по ссылке) не
  // должен гасить отрисовку всей доски.
  try {
    if (onField() && it.tool === 'pen' && it.pts && it.size * cam.z * dpr < 1.8) {
      let path = thinCache.get(it.id);
      if (!path || path.item !== it) {
        path = new Path2D();
        path.item = it;
        path.w = meanPenWidth(it);
        const p = it.pts;
        path.moveTo(p[0], p[1]);
        // Короткую линию не прореживаем: у перенесённых букв точек мало.
        const every = p.length > 120 ? 6 : 3;
        for (let i = every; i < p.length - 3; i += every) path.lineTo(p[i], p[i + 1]);
        path.lineTo(p[p.length - 3] + 0.01, p[p.length - 2]);
        thinCache.set(it.id, path);
      }
      bctx.strokeStyle = it.color;
      bctx.lineWidth = Math.max(path.w, 0.7 / (cam.z * dpr));
      bctx.stroke(path);
    } else paintItem(bctx, it, pathFor, onAssetLoad);
  } catch (err) {
    reportOnce(err);
  }
}

function drawBase() {
  const started = performance.now();
  let count = 0;
  crisp = null;
  settleAt = 0;
  bctx.setTransform(1, 0, 0, 1, 0, 0);
  bctx.fillStyle = '#eceef1';
  bctx.fillRect(0, 0, baseCanvas.width, baseCanvas.height);
  const pages = pageList(doc);
  const top = cam.y;
  const bottom = cam.y + viewH / cam.z;
  const visible = new Map();
  if (onField()) {
    const id = shownPage();
    visible.set(id, pages.indexOf(id));
    setWorldTransform(bctx, 0);
    paintField(bctx, pageMeta(doc, id), cam.z, viewRect());
  } else pages.forEach((id, i) => {
    const y0 = pageTop(i);
    if (y0 > bottom || y0 + PAGE_H < top) return;
    visible.set(id, i);
    setWorldTransform(bctx, i);
    paintPage(bctx, pageMeta(doc, id), cam.z, onAssetLoad);
  });
  const v = viewRect();
  for (const it of paintOrder()) {
    const idx = visible.get(it.page);
    if (idx === undefined || hiddenOnBase(it)) continue;
    if (!crosses(drawnBox(it, idx), v)) continue; // за краем экрана не рисуем
    setWorldTransform(bctx, idx);
    count++;
    paintBaseItem(it);
  }
  drawn = { x: cam.x, y: cam.y, z: cam.z, count, ms: performance.now() - started };
}

// Где элемент виден на экране: с запасом на толщину, подписи и проекции точки.
function drawnBox(it, idx) {
  const b = boxOf(it);
  const top = pageTop(idx);
  const pad = 60;
  let { x, y, w, h } = b;
  if (it.ox !== undefined) {
    x = Math.min(x, it.ox);
    w = Math.max(b.x + b.w, it.ox) - x;
    h = Math.max(b.y + b.h, it.oy) - y;
  }
  return { x: x - pad, y: y + top - pad, w: w + pad * 2, h: h + pad * 2 };
}

function drawLiveItem(it, extra) {
  const idx = pageIndex(it.page);
  if (idx < 0) return;
  setWorldTransform(lctx, idx);
  if (kindOf(it) === 'shape') {
    paintShape(lctx, it);
    return;
  }
  if (!it.pts || it.pts.length < 3) return;
  paintInk(lctx, it, inkPath(it, false, extra));
}

function drawSelection() {
  if (!selection) return;
  const idx = pageIndex(selection.page);
  if (idx < 0) return;
  const items = selectedItems();
  if (!items.length) {
    const card = openedCard();
    if (!card) return;
    selMenu.hidden = true;
    placeProblemPanel(boxOf(card));
    return;
  }
  const t = current && current.kind === 'move' ? current : null;
  if (t) {
    // Перетаскиваемое рисуем на живом слое со сдвигом и масштабом.
    setWorldTransform(lctx, idx);
    for (const it of items) paintItem(lctx, transformItem(it, t.dx, t.dy, t.k, t.ox, t.oy), (s) => inkPath(s, true), onAssetLoad);
  }
  let box = selectionBox(items);
  if (t) box = { x: t.ox + (box.x - t.ox) * t.k + t.dx, y: t.oy + (box.y - t.oy) * t.k + t.dy, w: box.w * t.k, h: box.h * t.k };
  setWorldTransform(lctx, idx);
  lctx.save();
  lctx.strokeStyle = '#2563eb';
  lctx.lineWidth = 1.5 / cam.z;
  lctx.setLineDash([6 / cam.z, 4 / cam.z]);
  lctx.strokeRect(box.x, box.y, box.w, box.h);
  lctx.setLineDash([]);
  lctx.fillStyle = '#fff';
  lctx.beginPath();
  lctx.arc(box.x + box.w, box.y + box.h, KNOB_PX / 2 / cam.z, 0, Math.PI * 2);
  lctx.fill();
  lctx.stroke();
  lctx.restore();
  placeSelectionMenu(box);
}

function drawLive() {
  lctx.setTransform(1, 0, 0, 1, 0, 0);
  lctx.clearRect(0, 0, liveCanvas.width, liveCanvas.height);
  for (const s of remoteLive.values()) drawLiveItem(s);
  if (current && (current.kind === 'ink' || current.kind === 'shape')) drawLiveItem(current.stroke, predicted);
  // Зелёные кольца — концы прямой, которые прилипли к соседней прямой.
  if (current && current.kind === 'ink' && current.snap && current.straight) {
    setWorldTransform(lctx, pageIndex(current.stroke.page));
    lctx.save();
    lctx.strokeStyle = '#16a34a';
    lctx.lineWidth = 2 / cam.z;
    const ring = (x, y) => {
      lctx.beginPath();
      lctx.arc(x, y, 7 / cam.z, 0, Math.PI * 2);
      lctx.stroke();
    };
    if (current.snap.x0) ring(current.straight.x0, current.straight.y0);
    if (current.snap.end) ring(...current.snap.end);
    lctx.restore();
  }
  if (current && current.kind === 'lasso' && current.marquee) {
    setWorldTransform(lctx, pageIndex(current.page));
    lctx.save();
    lctx.strokeStyle = '#2563eb';
    lctx.fillStyle = 'rgba(37,99,235,.07)';
    lctx.lineWidth = 1.5 / cam.z;
    lctx.setLineDash([5 / cam.z, 4 / cam.z]);
    const rx = Math.min(current.x0, current.x1);
    const ry = Math.min(current.y0, current.y1);
    lctx.fillRect(rx, ry, Math.abs(current.x1 - current.x0), Math.abs(current.y1 - current.y0));
    lctx.strokeRect(rx, ry, Math.abs(current.x1 - current.x0), Math.abs(current.y1 - current.y0));
    lctx.restore();
  } else if (current && current.kind === 'lasso' && current.poly.length >= 4) {
    setWorldTransform(lctx, pageIndex(current.page));
    lctx.save();
    lctx.strokeStyle = '#2563eb';
    lctx.lineWidth = (current.ask ? 3 : 1.5) / cam.z;
    lctx.setLineDash(current.ask ? [] : [5 / cam.z, 4 / cam.z]);
    if (current.ask) lctx.fillStyle = 'rgba(37,99,235,.06)';
    lctx.beginPath();
    lctx.moveTo(current.poly[0], current.poly[1]);
    for (let i = 2; i < current.poly.length; i += 2) lctx.lineTo(current.poly[i], current.poly[i + 1]);
    lctx.closePath();
    if (current.ask) lctx.fill();
    lctx.stroke();
    lctx.restore();
  }
  drawAskBox();
  placeCardButtons();
  drawEcon();
  drawSelection();
  if (!selection) hideSelectionMenu();
  // Объекты, которые сотрутся, когда отпустят ластик, — бледнеют.
  if (current && current.kind === 'erase' && current.objs?.size && !current.hitLine) {
    const map = strokesOf(layer());
    for (const id of current.objs) {
      const it = map.get(id);
      const idx = it ? pageIndex(it.page) : -1;
      if (idx < 0) continue;
      const b = itemBBox(it);
      setWorldTransform(lctx, idx);
      lctx.fillStyle = 'rgba(255,255,255,.72)';
      lctx.fillRect(b.x, b.y, b.w, b.h);
      lctx.strokeStyle = 'rgba(220,38,38,.6)';
      lctx.lineWidth = 1.5 / cam.z;
      lctx.strokeRect(b.x, b.y, b.w, b.h);
    }
  }
  // Круг ластика, пока им ведут.
  if (current && current.kind === 'erase' && current.cursor) {
    lctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    lctx.strokeStyle = 'rgba(0,0,0,.45)';
    lctx.lineWidth = 1;
    lctx.beginPath();
    lctx.arc(current.cursor[0], current.cursor[1], eraserRadiusPx(), 0, Math.PI * 2);
    lctx.stroke();
  }
  // Чужие курсоры.
  for (const [id, state] of awareness.getStates()) {
    if (id === doc.clientID || !state.cursor || !state.user) continue;
    const idx = pageIndex(state.cursor.page);
    if (idx < 0) continue;
    const sx = (state.cursor.x - cam.x) * cam.z;
    const sy = (pageTop(idx) + state.cursor.y - cam.y) * cam.z;
    lctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    lctx.fillStyle = state.user.color;
    lctx.beginPath();
    lctx.arc(sx, sy, 4, 0, Math.PI * 2);
    lctx.fill();
    lctx.font = '12px system-ui, sans-serif';
    lctx.fillText(state.user.name, sx + 8, sy - 6);
  }
}

let reported = false;
function reportOnce(err) {
  if (reported) return;
  reported = true;
  console.error('board:', err);
}

function frame() {
  try {
    drawFrame();
  } catch (err) {
    reportOnce(err);
  }
  requestAnimationFrame(frame);
}

function drawFrame() {
  if (settleAt && performance.now() > settleAt) baseDirty = true;
  if (baseDirty || camDirty) {
    if (baseDirty) drawBase();
    else moveBase();
    baseDirty = camDirty = false;
    updateFieldNav();
    updateZoom();
    if (editing) placeEditor();
  }
  if (laserTrails.size) liveDirty = true;
  if (liveDirty) {
    liveDirty = false;
    drawLive();
  }
}

function resize() {
  dpr = window.devicePixelRatio || 1;
  const rect = stage.getBoundingClientRect();
  stageRect = rect;
  viewW = rect.width;
  viewH = rect.height;
  for (const c of [baseCanvas, liveCanvas]) {
    c.width = Math.round(viewW * dpr);
    c.height = Math.round(viewH * dpr);
    c.style.width = `${viewW}px`;
    c.style.height = `${viewH}px`;
  }
  redraw();
}

// ---------- Ввод ----------

const touches = new Map(); // pointerId -> {x, y, big} для жестов пальцами
let gesture = null;
let liveSendTimer = 0;
let liveSentUpTo = 0;
let lastCursorSent = 0;
const HANDLE_PX = 22; // сколько вокруг угла ловит палец
const KNOB_PX = 12; // а рисуем вдвое меньше

function isEraserInput(e) {
  // Обратный конец стилуса Wacom/Surface — buttons & 32; боковая кнопка
  // пера графического планшета — buttons & 2: пока держат, перо стирает.
  return settings.kind === 'eraser' || (e.pointerType === 'pen' && ((e.buttons & 32) === 32 || (e.buttons & 2) === 2));
}

// ---------- Жесты пальцами ----------
//
// Двойной тап и сжатие Apple Pencil веб-странице недоступны (Safari их не
// передаёт), поэтому быстрые действия — касаниями пальцев, как в Procreate и
// GoodNotes: тап двумя пальцами — отменить, тремя — вернуть, двойной тап
// пальцем, пока рисуют стилусом, — ластик и обратно к прежнему инструменту.
const TAP_MS = 350;
const TAP_SLOP = 16;
const DOUBLE_MS = 450; // от конца первого тапа до конца второго
let taps = null; // { t0, max, moved, big, start: Map }
let tapPick = 0; // отложенное выделение карточки: вдруг это первый тап двойного
let lastTap = null; // { t, x, y } — для двойного тапа
let beforeEraser = null;

function tapDown(e) {
  if (!taps) taps = { t0: performance.now(), max: 0, moved: false, big: false, start: new Map() };
  taps.wide ||= isBig(e);
  taps.big ||= isBig(e) || justLifted();
  taps.start.set(e.pointerId, { x: e.clientX, y: e.clientY });
  taps.max = Math.max(taps.max, taps.start.size);
}

function tapMove(e) {
  const s0 = taps?.start.get(e.pointerId);
  if (!s0) return;
  if (isBig(e)) taps.wide = true;
  if (Math.hypot(e.clientX - s0.x, e.clientY - s0.y) > TAP_SLOP) taps.moved = true;
}

function tapUp(e) {
  if (!taps || touches.size) return;
  const t = taps;
  taps = null;
  if (t.moved || performance.now() - t.t0 > TAP_MS) return;
  // Ладонь — не палец: она ничего не нажимает, сколько бы после пера ни прошло.
  if (t.wide) return;
  // Рука, которую переставили сразу после письма, ложится и двумя пятнами.
  if (t.big && t.t0 - penAt < PALM_MS) return;
  if (t.max > 1 && (t.big || (stylusSeen && t.t0 - penAt < PALM_MS))) return;
  if (t.max === 2) {
    if (stepBack()) toast('Отменено', 1200);
  } else if (t.max === 3) {
    if (stepBack(true)) toast('Возвращено', 1200);
  } else if (t.max === 1 && (stylusOnly || stylusSeen) && settings.kind !== 'hand') {
    const now = performance.now();
    if (lastTap && now - lastTap.t < DOUBLE_MS && Math.hypot(e.clientX - lastTap.x, e.clientY - lastTap.y) < 60) {
      lastTap = null;
      toggleEraser();
      return;
    }
    lastTap = { t: now, x: e.clientX, y: e.clientY };
    const w = toWorld(...local(e));
    const at = locate(w.x, w.y);
    if (settings.kind === 'lasso') pickAt(at);
    else if (at && topItemAt(at)?.kind === 'problem') tapPick = setTimeout(() => pickAt(at), DOUBLE_MS);
    else if (selection) clearSelection();
  }
}

// Палец выделяет то, на что нажал, как перо «Выделением».
function pickAt(at) {
  const hit = at && !frozenForMe(at.page) ? topItemAt(at) : null;
  if (hit) selection = { page: at.page, ids: new Set([hit.id]) };
  else clearSelection();
  renderOptions();
  redraw();
}

function toggleEraser() {
  if (settings.kind === 'eraser') {
    setTool(beforeEraser && beforeEraser !== 'eraser' ? beforeEraser : 'pen');
    toast('Снова пишем', 1000);
  } else {
    beforeEraser = settings.kind;
    setTool('eraser');
    toast('Ластик', 1400);
  }
}

// Палец поставили, но линию ещё не повели.
const TINY_PX = 12;

function drawsWith(e) {
  if (settings.kind === 'hand') return false;
  if (e.pointerType === 'pen' || e.pointerType === 'mouse') return e.pointerType !== 'mouse' || e.button === 0;
  // Палец рисует, только если стилус не включён и стилуса ещё не было. Ладонь
  // не рисует никогда: её кладут и перед самым первым касанием пера.
  return !(stylusOnly || stylusSeen) && !isBig(e);
}

// ---------- Ладонь на экране ----------
//
// Пишут стилусом — рука лежит на стекле. Её касания не должны ни двигать лист,
// ни нажимать кнопки, ни выделять текст страницы (меню «Найти, Перевести»).
//
// Раньше рукой считалось любое касание в 400 мс после события пера и любое
// пятно от 80 px. Но карандаш, который держат над экраном, шлёт события
// постоянно, а большой палец в щипке даёт как раз такое пятно: один палец из
// двух пропадал, и лист ездил, а не масштабировался (28.12, отзыв Макара).
// Теперь касание отбрасывается, только пока перо НА экране и миг после, а
// крупное пятно учитывается, но само по себе лист не двигает.

const PALM_MS = 400; // столько после пера не срабатывают тапы двумя и тремя пальцами
const LIFT_MS = 150; // перо только что оторвали: рука ещё переставляется
const BIG_PX = 110; // пятно такого размера — скорее ладонь
let penAt = -1e9; // когда перо последний раз касалось экрана
let penOn = false;

const isBig = (e) => Math.max(e.width || 0, e.height || 0) > BIG_PX;
const justLifted = () => stylusSeen && performance.now() - penAt < LIFT_MS;
const isPalm = (e) => e.pointerType === 'touch' && stylusSeen && (penOn || justLifted());
const touchOf = (e) => ({ x: e.clientX, y: e.clientY, big: isBig(e), late: justLifted() });

// Перо коснулось листа: руку, которая легла чуть раньше, забываем, а сдвиг,
// который она успела сделать, возвращаем.
function penDown() {
  penAt = performance.now();
  penOn = true;
  if (gesture && penAt - gesture.t0 < 700) {
    Object.assign(cam, gesture.cam);
    cameraMoved();
  }
  touches.clear();
  gesture = taps = null;
  if (current?.byTouch) {
    current = null; // рука легла на выделенное раньше пера
    redraw();
  }
}

// Перо оторвали там, где лист об этом не узнал (над кнопкой, жестом системы).
for (const type of ['pointerup', 'pointercancel']) {
  document.addEventListener(type, (e) => {
    if (e.pointerType === 'pen') penOn = false;
  }, true);
}
// Пальцев на экране нет, а мы помним чей-то: событие о нём потерялось.
for (const type of ['touchend', 'touchcancel']) {
  document.addEventListener(type, (e) => {
    if (e.touches.length || !touches.size) return;
    touches.clear();
    gesture = taps = null;
  });
}

// Рука задела панель, пока пишут.
let palmTap = 0;
document.addEventListener('pointerdown', (e) => {
  palmTap = isPalm(e) && e.target !== liveCanvas ? performance.now() : 0;
}, true);
document.addEventListener('click', (e) => {
  if (palmTap && performance.now() - palmTap < 1000) {
    e.preventDefault();
    e.stopPropagation();
  }
}, true);

// Без этого iPad по долгому касанию выделяет страницу, а рукописный ввод
// (Scribble) забирает себе короткие штрихи. Кнопкам и полям не мешаем.
const INPUTS = 'input, textarea, select, [contenteditable]';
document.addEventListener('touchstart', (e) => {
  if (settings.kind !== 'text' && (e.target === document.body || e.target === stage || e.target.closest?.('#live, .toast, .zoomctl:not(button)') === e.target)) e.preventDefault();
}, { passive: false });
document.addEventListener('selectstart', (e) => {
  const t = e.target.nodeType === 1 ? e.target : e.target.parentElement;
  if (!t?.closest(INPUTS)) e.preventDefault();
});
document.addEventListener('selectionchange', () => {
  const sel = document.getSelection();
  if (sel && !sel.isCollapsed && !document.activeElement?.matches(INPUTS)) sel.removeAllRanges();
});
document.addEventListener('gesturestart', (e) => e.preventDefault());

// Правый клик и боковая кнопка пера (Windows шлёт её как правый клик) не
// открывают меню браузера поверх доски.
liveCanvas.addEventListener('contextmenu', (e) => e.preventDefault());

liveCanvas.addEventListener('pointerdown', (e) => {
  lastBatch = { id: null, list: [] };
  e.preventDefault();
  closePopover();
  clearTimeout(tapPick);
  if (e.pointerType === 'pen') {
    penDown();
    if (!stylusSeen) {
      stylusSeen = true;
      renderToolbar();
    }
  } else if (e.pointerType === 'touch' && stylusSeen && penOn) return;
  try {
    liveCanvas.setPointerCapture(e.pointerId);
  } catch {
    /* синтетические события в тестах */
  }

  // Прошлая линия не закончена, а перо пишет новую: событие о том, что его
  // оторвали, до нас не дошло. Сохраняем, что успели.
  // Начатое пальцем до пера — это легла рука.
  if (current && e.pointerType !== 'touch') current.touch ? dropCurrent() : finishLost();

  // Рисуют пальцем, и почти сразу коснулся второй палец — это не линия, а
  // жест (щипок, тап двумя пальцами): начатую линию бросаем.
  // Так с любым инструментом; только ластик, который уже стёр, не отменяем.
  if (current?.touch && e.pointerType === 'touch' && !current.cut && (current.kind === 'move' || !current.far || performance.now() - current.t0 < 250)) {
    const first = current;
    dropCurrent();
    hover = null;
    if (first.kind === 'move') redraw();
    touches.set(first.pointerId, first.touch);
    tapDown({ pointerId: first.pointerId, clientX: first.touch.x, clientY: first.touch.y });
    touches.set(e.pointerId, touchOf(e));
    tapDown(e);
    startGesture();
    liveDirty = true;
    return;
  }
  // Пока ведём линию стилусом, ладонь и пальцы ничего не делают.
  if (current && e.pointerType === 'touch') return;
  // Уже идёт жест пальцами — новый палец присоединяется к нему, а не рисует.
  if (e.pointerType === 'touch' && touches.size) {
    touches.set(e.pointerId, touchOf(e));
    tapDown(e);
    startGesture();
    return;
  }

  if (!drawsWith(e)) {
    // Правая кнопка с любым инструментом двигает лист: на тачпаде Mac это нажать
    // двумя пальцами и вести. Средняя кнопка мыши — так же.
    if (e.pointerType === 'touch' && selection && !isBig(e)) {
      // Выделенное тащат и пальцем; мимо него палец, как всегда, двигает лист.
      const w = toWorld(...local(e));
      const at = locate(w.x, w.y);
      if ((settings.kind === 'lasso' ? overSelection(at) : onKnob(at)) && !frozenForMe(at.page)) {
        undo.stopCapturing();
        startLassoOrMove(e, at);
        Object.assign(current, { byTouch: true, touch: { x: e.clientX, y: e.clientY }, t0: performance.now() });
        return;
      }
    }
    if (e.pointerType === 'touch' || settings.kind === 'hand' || e.button === 1 || e.button === 2) {
      if (e.pointerType !== 'touch') liveCanvas.classList.add('panning');
      touches.set(e.pointerId, e.pointerType === 'touch' ? touchOf(e) : { x: e.clientX, y: e.clientY });
      if (e.pointerType === 'touch') tapDown(e);
      startGesture();
    }
    return;
  }

  if (editing) commitEditor();
  board.touched = true;
  backCam = null;
  const w = toWorld(...local(e));
  const at = locate(w.x, w.y);
  undo.stopCapturing();
  if (!at || writable(at.page)) startTool(e, at);
  if (e.pointerType !== 'touch') return;
  tapDown(e);
  if (current) {
    Object.assign(current, { touch: { x: e.clientX, y: e.clientY }, t0: performance.now() });
  } else {
    // Пальцу нечего рисовать (лист заморожен, мимо листа): он двигает доску.
    touches.set(e.pointerId, touchOf(e));
    startGesture();
  }
});

function startTool(e, at) {
  const finger = e.pointerType === 'touch';
  if (isEraserInput(e)) {
    current = { kind: 'erase', pointerId: e.pointerId, cursor: local(e) };
    // Палец ждёт миг: вдруг это щипок и сейчас ляжет второй.
    if (finger) current.wait = at ? [at] : [];
    else if (at) eraseAt(at);
    liveDirty = true;
    return;
  }
  const k = settings.kind;
  // Задачу только что положили: она выделена, а в руке перо. Потянули за точку —
  // меняем размер, а не проводим чёрную линию.
  if (k === 'lasso' || onKnob(at)) {
    startLassoOrMove(e, at);
    return;
  }
  if (k === 'ask') {
    clearSelection();
    if (at) current = { kind: 'lasso', ask: true, pointerId: e.pointerId, page: at.page, poly: [at.x, at.y] };
    return;
  }
  if (selection) clearSelection();
  if (!at) return;
  if (k === 'text') {
    if (finger) current = { kind: 'tap', pointerId: e.pointerId, run: () => startText(at) };
    else startText(at);
    return;
  }
  if (k === 'point') {
    startPoint(e, at);
    return;
  }
  if (k === 'area') {
    startArea(e, at);
    return;
  }
  if (k === 'laser') {
    startLaser(e, at);
    return;
  }
  if (k === 'shape' || k === 'axes') {
    const t = settings[k];
    current = {
      kind: 'shape',
      pointerId: e.pointerId,
      stroke: {
        kind: 'shape', id: newStrokeId(doc), page: at.page, shape: k === 'axes' ? 'axes' : t.shape, dash: k === 'axes' ? false : t.dash,
        color: t.color, size: t.size, x0: at.x, y0: at.y, x1: at.x, y1: at.y, name: me.name,
      },
    };
    return;
  }
  if (!INK_TOOLS.has(k)) return;
  const t = tool();
  const pressureInput = e.pointerType === 'pen';
  const even = k === 'pen' && t.even;
  current = {
    kind: 'ink',
    pointerId: e.pointerId,
    stroke: {
      id: newStrokeId(doc),
      page: at.page,
      tool: k,
      color: t.color,
      size: t.size,
      th: even || k === 'marker' ? 0 : k === 'pencil' ? 0.35 : pressureInput ? 0.6 : 0.45,
      sim: pressureInput ? 0 : 1,
      // Масштаб, на котором писали: от него зависит сглаживание (render.js, smoothInk).
      q: Math.round(1000 / cam.z) / 1000,
      pts: [at.x, at.y, pressureOf(e)],
      name: me.name,
    },
    pr: pressureOf(e),
  };
  liveSentUpTo = 0;
  sendLiveStart();
  liveDirty = true;
}

liveCanvas.addEventListener('pointermove', (e) => {
  // Карандаш над экраном тоже шлёт движение, но кнопок у него тогда нет.
  if (e.pointerType === 'pen' && e.buttons) penAt = performance.now();
  if (e.pointerType === 'touch') tapMove(e);
  if (touches.has(e.pointerId)) {
    const was = touches.get(e.pointerId);
    touches.set(e.pointerId, { ...was, x: e.clientX, y: e.clientY, big: was.big || (e.pointerType === 'touch' && isBig(e)) });
    moveGesture();
    return;
  }
  // Ладонь ложится краем и расплывается уже на экране: начатое ею бросаем.
  if (current?.touch && current.pointerId === e.pointerId && !current.cut && e.pointerType === 'touch' && isBig(e)) {
    const at = current.touch;
    dropCurrent();
    hover = null;
    touches.set(e.pointerId, { ...at, x: e.clientX, y: e.clientY, big: true });
    startGesture();
    redraw();
    return;
  }
  const w = toWorld(...local(e));
  sendCursor(w);
  if (!current) updateHover(w);
  if (!current || current.pointerId !== e.pointerId) return;
  if (current.touch && Math.hypot(e.clientX - current.touch.x, e.clientY - current.touch.y) > TINY_PX) current.far = true;
  if (current.kind === 'tap') return;
  if (current.kind === 'ptdrag' || current.kind === 'area' || current.kind === 'laser') {
    moveEcon(e);
    return;
  }

  const list = newSamples(e);

  if (current.kind === 'erase') {
    for (const ev of list) {
      const p = toWorld(...local(ev));
      const at = locate(p.x, p.y);
      if (at && current.wait) current.wait.push(at);
      else if (at) eraseAt(at);
    }
    if (current.wait && performance.now() - current.t0 > ERASE_WAIT_MS) eraseWaited(current);
    current.cursor = local(e);
    liveDirty = true;
    return;
  }
  if (current.kind === 'lasso') {
    if (current.marquee) {
      const p = onPage(current.page, e);
      current.x1 = p.x;
      current.y1 = p.y;
      liveDirty = true;
      return;
    }
    for (const ev of list) {
      const p = onPage(current.page, ev);
      current.poly.push(p.x, p.y);
    }
    liveDirty = true;
    return;
  }
  if (current.kind === 'move') {
    moveSelection(e);
    return;
  }
  if (current.kind === 'shape') {
    const p = onPage(current.stroke.page, e);
    Object.assign(current.stroke, { x1: p.x, y1: p.y });
    current.resend = true;
    scheduleLiveSend();
    liveDirty = true;
    return;
  }

  const s = current.stroke;
  const top = pageTop(pageIndex(s.page));
  if (current.straight) {
    // Линия уже выпрямлена: перо двигает её конец, как в GoodNotes.
    const p = toWorld(...local(e));
    straightenTo(current, p.x, p.y - top);
    current.resend = true;
    scheduleLiveSend();
    liveDirty = true;
    return;
  }
  for (const ev of list) {
    const p = toWorld(...local(ev));
    addInkPoint(current, p.x, p.y - top, pressureOf(ev));
  }
  armHold(current, e);
  // Предсказанный хвост рисуем только у себя и не сохраняем.
  predicted = [];
  if (typeof e.getPredictedEvents === 'function') {
    for (const ev of e.getPredictedEvents().slice(0, 2)) { // дальше предсказание промахивается, кончик дрожит
      const p = toWorld(...local(ev));
      predicted.push([p.x, p.y - top, pressureOf(ev)]);
    }
  }
  scheduleLiveSend();
  liveDirty = true;
});

function finish(e, cancelled) {
  if (e.pointerType === 'pen') penAt = performance.now();
  if (touches.has(e.pointerId)) {
    touches.delete(e.pointerId);
    liveCanvas.classList.remove('panning');
    if (cancelled) taps = null;
    else tapUp(e);
    startGesture();
    return;
  }
  if (e.pointerType === 'touch' && taps) {
    taps.start.delete(e.pointerId);
    if (!taps.start.size) taps = null;
  }
  if (!current || current.pointerId !== e.pointerId) return;
  const done = current;
  clearTimeout(done.hold?.timer);
  if (done.kind === 'ink' || done.kind === 'shape') flushLive();
  current = null;
  predicted = [];
  if (done.kind === 'ink') {
    const s = done.stroke;
    // Отменённое касание пальцем — случайность; у стилуса сохраняем, что успели.
    const keep = !(cancelled && e.pointerType === 'touch');
    if (done.pending) s.pts.push(...done.pending);
    if (keep) {
      const { name, ...stroke } = s;
      addItem(layer(), stroke, LOCAL);
      noteInk();
    }
    if (!privateMode) provider?.sendLive({ k: 'e', id: s.id });
  } else if (done.kind === 'shape') {
    const { name, ...shape } = done.stroke;
    // Случайный тычок фигурой — не фигура.
    if (Math.hypot(shape.x1 - shape.x0, shape.y1 - shape.y0) * cam.z >= 6) addItem(layer(), shape, LOCAL);
    if (!privateMode) provider?.sendLive({ k: 'e', id: shape.id });
  } else if (done.kind === 'tap') {
    if (!cancelled) done.run();
  } else if (done.kind === 'erase') {
    if (done.wait && !cancelled) eraseWaited(done);
    finishErase(done, cancelled);
  } else if (done.kind === 'lasso' && done.ask) {
    finishAsk(done);
  } else if (done.kind === 'lasso') {
    finishLasso(done);
  } else if (done.kind === 'move') {
    if (!(cancelled && e.pointerType === 'touch')) finishMove(done); // система отняла касание — остаётся на месте
  } else if (done.kind === 'ptdrag' || done.kind === 'area' || done.kind === 'laser') {
    finishEcon(done, cancelled);
  }
  redraw();
}

// Конец линии потерялся (окно свернули, вмешался жест системы).
function finishLost() {
  if (current && !touches.has(current.pointerId)) finish({ pointerId: current.pointerId, pointerType: 'pen' }, false);
}
window.addEventListener('blur', finishLost);
document.addEventListener('visibilitychange', () => document.hidden && finishLost());

liveCanvas.addEventListener('pointerup', (e) => finish(e, false));
liveCanvas.addEventListener('pointercancel', (e) => finish(e, true));
liveCanvas.addEventListener('pointerleave', (e) => {
  if (e.pointerType !== 'touch') sendCursor(null);
});

let lastBatch = { id: null, list: [] };
// Замеры пера между двумя кадрами. Safari на iPad кладёт в пачку и прошлую — её
// начало отбрасываем, иначе каждый кусок линии записывается дважды.
function newSamples(e) {
  const got = typeof e.getCoalescedEvents === 'function' ? e.getCoalescedEvents() : [];
  const list = got.length ? got : [e];
  const fresh = lastBatch.id === e.pointerId ? freshSamples(lastBatch.list, list) : list;
  lastBatch = { id: e.pointerId, list };
  return fresh;
}

// Стилус (Apple Pencil — 240 раз в секунду) шлёт точки почти вплотную, а нажим
// у соседних точек скачет. С тонким пером perfect-freehand превращал это в
// зазубренный, «прерывистый» край. Поэтому нажим сглаживаем, а точки ближе
// пикселя экрана друг к другу не храним (последнюю дописываем в finish).
const MIN_STEP_PX = 1;
const PRESSURE_EASE = 0.3;

function addInkPoint(cur, x, y, raw) {
  const pts = cur.stroke.pts;
  const n = pts.length;
  cur.pr = cur.pr === undefined ? raw : cur.pr + (raw - cur.pr) * PRESSURE_EASE;
  const pr = Math.round(cur.pr * 100) / 100;
  if (n && Math.hypot(x - pts[n - 3], y - pts[n - 2]) < MIN_STEP_PX / cam.z) {
    cur.pending = [x, y, pr];
    return;
  }
  cur.pending = null;
  pts.push(x, y, pr);
}

// «Нарисуй и задержи»: провёл линию и не отрываешь перо полсекунды —
// линия становится прямой от начала до пера. Дальше конец можно двигать.
const HOLD_MS = 500;
const HOLD_SLOP_PX = 4;
const STRAIGHT_MIN_PX = 24;

function armHold(cur, e) {
  const h = cur.hold;
  if (h && Math.hypot(e.clientX - h.x, e.clientY - h.y) < HOLD_SLOP_PX) return;
  clearTimeout(h?.timer);
  cur.hold = {
    x: e.clientX,
    y: e.clientY,
    timer: setTimeout(() => {
      if (current !== cur || cur.straight) return;
      const pts = cur.stroke.pts;
      const end = cur.pending || pts.slice(-3);
      const len = Math.hypot(end[0] - pts[0], end[1] - pts[1]);
      if (len * cam.z < STRAIGHT_MIN_PX) return;
      // Выпрямляем всё, что похоже на линию, — до идеально прямой, как в
      // GoodNotes. Зигзаг (буква «М», «w») и петлю не трогаем: путь пера у них
      // намного длиннее хорды. Дальше перо двигает конец прямой.
      let arc = 0;
      for (let i = 3; i < pts.length; i += 3) arc += Math.hypot(pts[i] - pts[i - 3], pts[i + 1] - pts[i - 2]);
      if (maxDeviation(pts, end) > Math.max(14 / cam.z, len * 0.1) || arc > len * 1.25) return;
      let sum = 0;
      for (let i = 2; i < pts.length; i += 3) sum += pts[i];
      // Начало прилипает к концу соседней прямой, если перо поставили рядом.
      const ends = straightEnds(cur.stroke.page, cur.stroke.id);
      const s0 = nearestEnd(ends, pts[0], pts[1]);
      cur.straight = {
        x0: s0 ? s0.x : pts[0], y0: s0 ? s0.y : pts[1], pr: Math.round((sum / (pts.length / 3)) * 100) / 100,
        ends, dirs: s0 ? [s0.dir] : [], glued0: !!s0,
      };
      cur.stroke.sim = 0; // ширина ровная, без имитации нажима по скорости
      cur.stroke.st = 1; // идеально прямая: к её концам липнут другие прямые
      straightenTo(cur, end[0], end[1]);
      predicted = [];
      cur.resend = true;
      scheduleLiveSend();
      liveDirty = true;
    }, HOLD_MS),
  };
}

function maxDeviation(pts, end) {
  const [x0, y0] = pts;
  const dx = end[0] - x0;
  const dy = end[1] - y0;
  const len = Math.hypot(dx, dy) || 1;
  let max = 0;
  for (let i = 0; i < pts.length; i += 3) {
    max = Math.max(max, Math.abs((pts[i] - x0) * dy - (pts[i + 1] - y0) * dx) / len);
  }
  return max;
}

// Прямые магнитятся, как в GoodNotes: конец липнет к концу другой прямой
// (линии, стрелки, выпрямленной линии пера), а направление — к горизонтали,
// вертикали и к прямому углу с той прямой, от которой начали.
const GLUE_PX = 16;
const ANGLE_SNAP = (5 * Math.PI) / 180;

function straightEnds(page, skipId) {
  const out = [];
  const push = (x, y, ax, ay) => out.push({ x, y, dir: Math.atan2(ay - y, ax - x) });
  for (const it of strokesOf(layer()).values()) {
    if (it.page !== page || it.id === skipId) continue;
    const k = kindOf(it);
    if (k === 'ink' && it.st && it.pts.length >= 6) {
      const n = it.pts.length;
      push(it.pts[0], it.pts[1], it.pts[n - 3], it.pts[n - 2]);
      push(it.pts[n - 3], it.pts[n - 2], it.pts[0], it.pts[1]);
    } else if (k === 'shape' && (it.shape === 'line' || it.shape === 'arrow')) {
      push(it.x0, it.y0, it.x1, it.y1);
      push(it.x1, it.y1, it.x0, it.y0);
    }
  }
  return out;
}

function nearestEnd(ends, x, y) {
  let best = null;
  let bd = GLUE_PX / cam.z;
  for (const e of ends) {
    const d = Math.hypot(e.x - x, e.y - y);
    if (d <= bd) {
      bd = d;
      best = e;
    }
  }
  return best;
}

function snapStraightEnd(st, x, y) {
  const glued = nearestEnd(st.ends, x, y);
  if (glued && Math.hypot(glued.x - st.x0, glued.y - st.y0) > 1e-6) return { x: glued.x, y: glued.y, glued: true };
  const len = Math.hypot(x - st.x0, y - st.y0);
  if (len * cam.z < 12) return { x, y };
  const ang = Math.atan2(y - st.y0, x - st.x0);
  const cands = [0];
  for (const d of st.dirs) cands.push(d);
  let best = null;
  for (const base of cands) {
    for (let q = 0; q < 4; q++) {
      const c = base + (q * Math.PI) / 2;
      let diff = Math.abs(((ang - c + Math.PI * 3) % (Math.PI * 2)) - Math.PI);
      if (diff < ANGLE_SNAP && (!best || diff < best.diff)) best = { c, diff };
    }
  }
  if (!best) return { x, y };
  return { x: st.x0 + Math.cos(best.c) * len, y: st.y0 + Math.sin(best.c) * len, angle: true };
}

function straightenTo(cur, rx, ry) {
  const snap = snapStraightEnd(cur.straight, rx, ry);
  const x = snap.x;
  const y = snap.y;
  cur.snap = snap.glued || cur.straight.glued0 ? { x0: cur.straight.glued0, end: snap.glued ? [x, y] : null } : null;
  const { x0, y0, pr } = cur.straight;
  const n = Math.max(2, Math.ceil(Math.hypot(x - x0, y - y0) / 4));
  const pts = [];
  for (let i = 0; i <= n; i++) pts.push(x0 + ((x - x0) * i) / n, y0 + ((y - y0) * i) / n, pr);
  cur.stroke.pts = pts;
  cur.pending = null;
}

function pressureOf(e) {
  // У мыши и некоторых перьев нажима нет (0 или 0.5) — тогда середина.
  if (e.pointerType === 'pen' && e.pressure > 0) return Math.round(e.pressure * 100) / 100;
  return 0.5;
}

// ---------- Ластик ----------

function eraserRadiusPx() {
  return settings.eraser.size;
}

// Ластик стирает всё: линии, фигуры, точки, заливки, а ещё картинки, текст и
// карточки задач («объекты»). Объект стирается целиком, когда ластик отпустили,
// и только если этим движением не стёрлось ни одной линии: стирая пометки
// поверх фото, фото не потеряешь. Пока ластик идёт, такой объект бледнеет.
const LINE_KINDS = new Set(['ink', 'shape', 'pt', 'area']);

function erasable(it) {
  if (it.pdf) return false; // страница PDF на поле — как лист: пишем и стираем поверх
  const f = settings.eraser.filter;
  const k = kindOf(it);
  if (k === 'shape' || k === 'pt' || k === 'area') return f.shape !== false;
  if (k === 'ink') return f[it.tool || 'pen'] !== false;
  return f.obj !== false;
}

const nearBox = (it, at, r) => {
  const b = boxOf(it);
  return at.x > b.x - r && at.x < b.x + b.w + r && at.y > b.y - r && at.y < b.y + b.h + r;
};

function eraseAt(at, gesture = current) {
  const radius = eraserRadiusPx() / cam.z;
  const part = settings.eraser.mode === 'part';
  const remove = [];
  const add = [];
  let obj = null;
  for (const it of paintOrder()) {
    if (it.page !== at.page || !nearBox(it, at, radius + 20) || !strokesOf(layer()).has(it.id) || !erasable(it) || !itemHit(it, at.x, at.y, radius)) continue;
    if (!LINE_KINDS.has(kindOf(it))) {
      obj = it; // верхний объект под ластиком (список идёт снизу вверх)
      continue;
    }
    if (part && kindOf(it) === 'ink') {
      // Режем с запасом на толщину линии: иначе от толстой линии остаётся «край».
      const pad = it.tool === 'marker' ? it.size * 1.5 : it.size * 0.6;
      const pieces = cutInk(it.pts, at.x, at.y, radius + pad);
      if (!pieces) continue;
      remove.push(it.id);
      for (const pts of pieces) add.push({ ...it, id: newStrokeId(doc), pts });
    } else {
      remove.push(it.id);
    }
  }
  if (remove.length) {
    if (gesture) {
      gesture.hitLine = true;
      gesture.objs?.clear();
    }
    replaceItems(layer(), remove, add, LOCAL);
  } else if (obj && gesture && !gesture.hitLine) {
    (gesture.objs ||= new Set()).add(obj.id);
  }
}

// Палец ведёт ластик, второго нет: стираем всё, что он прошёл, пока ждали.
const ERASE_WAIT_MS = 120;
function eraseWaited(g) {
  const path = g.wait;
  g.wait = null;
  g.cut = true;
  for (const at of path) eraseAt(at, g);
}

function finishErase(g, cancelled) {
  if (cancelled || g.hitLine || !g.objs?.size) return;
  const ids = [...g.objs].filter((id) => strokesOf(layer()).has(id));
  if (ids.length) replaceItems(layer(), ids, [], LOCAL);
}

// ---------- Лассо и выделение ----------

function selectedItems() {
  if (!selection) return [];
  const map = strokesOf(layer());
  const out = [];
  for (const id of selection.ids) {
    const it = map.get(id);
    if (it) out.push(it);
  }
  return out;
}

function selectionBox(items) {
  return unionBox(items.map(itemBBox));
}

function startLassoOrMove(e, at) {
  // С Shift нажатие на объект добавляет его или убирает, даже внутри рамки.
  const hit = at ? topItemAt(at) : null;
  const toggle = e.shiftKey && hit && selection?.page === at.page;
  if (!toggle && selection && at && at.page === selection.page) {
    const items = selectedItems();
    const box = items.length ? selectionBox(items) : null;
    if (box) {
      const hs = HANDLE_PX / cam.z;
      const onHandle = Math.hypot(at.x - (box.x + box.w), at.y - (box.y + box.h)) <= hs;
      const inside = at.x >= box.x && at.x <= box.x + box.w && at.y >= box.y && at.y <= box.y + box.h;
      if (onHandle || inside) {
        current = {
          kind: 'move', pointerId: e.pointerId, scale: onHandle, start: at, box,
          dx: 0, dy: 0, k: 1, ox: box.x, oy: box.y,
        };
        redraw();
        return;
      }
    }
  }
  // Как «мышка» в iDroo: нажали на объект — он выделен целиком и сразу тащится;
  // с Shift — добавить к выделенному или убрать из него.
  if (hit) {
    if (toggle) {
      if (selection.ids.has(hit.id)) selection.ids.delete(hit.id);
      else selection.ids.add(hit.id);
      if (!selection.ids.size) clearSelection();
      renderOptions();
      redraw();
      return;
    }
    selection = { page: at.page, ids: new Set([hit.id]) };
    const box = selectionBox([hit]);
    current = {
      kind: 'move', pointerId: e.pointerId, scale: false, start: at, box,
      dx: 0, dy: 0, k: 1, ox: box.x, oy: box.y,
    };
    renderOptions();
    redraw();
    return;
  }
  clearSelection();
  if (!at) return;
  // По пустому месту — рамка выделения.
  current = { kind: 'lasso', marquee: true, pointerId: e.pointerId, page: at.page, poly: [at.x, at.y], x0: at.x, y0: at.y, x1: at.x, y1: at.y };
}

// Рамка выделенного, если точка на том же листе.
function selectedBoxAt(at) {
  if (!selection || !at || at.page !== selection.page) return null;
  const items = selectedItems();
  return items.length ? selectionBox(items) : null;
}
function onKnob(at) {
  const box = selectedBoxAt(at);
  return !!box && Math.hypot(at.x - (box.x + box.w), at.y - (box.y + box.h)) <= HANDLE_PX / cam.z;
}
function overSelection(at) {
  const box = selectedBoxAt(at);
  return !!box && (onKnob(at) || (at.x >= box.x && at.x <= box.x + box.w && at.y >= box.y && at.y <= box.y + box.h));
}

// Верхний объект под точкой: то, что нарисовано последним.
function topItemAt(at) {
  return sortedStrokes(layer())
    .reverse()
    .find((it) => it.page === at.page && !it.pdf && itemHit(it, at.x, at.y, 6 / cam.z));
}

function moveSelection(e) {
  if (!selection) return;
  const p = onPage(selection.page, e);
  const c = current;
  if (c.scale) {
    // Тянем правый нижний угол: масштаб от левого верхнего, пропорционально.
    // Считаем сдвиг вдоль диагонали: у плоской линии высота рамки почти ноль,
    // и доля по высоте раздувала бы её в разы от движения на пару точек.
    const { w, h } = c.box;
    const k = 1 + ((p.x - c.start.x) * w + (p.y - c.start.y) * h) / (w * w + h * h || 1);
    c.k = Math.max(0.1, Math.min(10, k));
  } else {
    c.dx = p.x - c.start.x;
    c.dy = p.y - c.start.y;
  }
  liveDirty = true;
}

function finishMove(c) {
  if (c.k === 1 && Math.abs(c.dx) < 0.5 && Math.abs(c.dy) < 0.5) return;
  if (!writable(selection?.page)) return; // заморозили, пока тащил
  const moved = rehang(selection.page, selectedItems().map((it) => transformItem(it, c.dx, c.dy, c.k, c.ox, c.oy)));
  for (const it of moved) pathCache.delete(it.id);
  replaceItems(layer(), [], moved, LOCAL);
}

// Точку унесли без осей — пунктиры идут к осям, внутри которых она теперь
// стоит; осей рядом нет — остаётся просто точкой.
function rehang(page, items) {
  if (!items.some((it) => kindOf(it) === 'pt')) return items;
  const ids = new Set(items.map((it) => it.id));
  const all = [...axisItems(page).filter((it) => !ids.has(it.id)), ...items];
  return items.map((it) => (kindOf(it) === 'pt' ? hang(it, axesAt(all, it.x, it.y)) : it));
}
function hang(pt, ax) {
  const { ox, oy, ...rest } = pt;
  return ax ? { ...rest, ox: ax.ox, oy: ax.oy } : rest;
}

function finishLasso(c) {
  if (c.marquee) {
    const x0 = Math.min(c.x0, c.x1);
    const x1 = Math.max(c.x0, c.x1);
    const y0 = Math.min(c.y0, c.y1);
    const y1 = Math.max(c.y0, c.y1);
    const ids = new Set();
    if ((x1 - x0) * cam.z >= 4 || (y1 - y0) * cam.z >= 4) {
      for (const it of strokesOf(layer()).values()) {
        if (it.page !== c.page || it.pdf) continue;
        const b = itemBBox(it);
        // Как в Excalidraw: рамка берёт то, что целиком внутри, — иначе
        // большие оси или фото цеплялись бы краем к любой рамке рядом.
        if (b.x >= x0 && b.x + b.w <= x1 && b.y >= y0 && b.y + b.h <= y1) ids.add(it.id);
      }
    }
    // Страницу PDF рамкой и перетаскиванием не цепляем: её выделяет нажатие.
    if (!ids.size && Math.hypot(x1 - x0, y1 - y0) * cam.z < 4) {
      const pdf = paintOrder().find((it) => it.page === c.page && it.pdf && strokesOf(layer()).has(it.id) && itemHit(it, x0, y0, 0));
      if (pdf) ids.add(pdf.id);
    }
    selection = ids.size ? { page: c.page, ids } : null;
    renderOptions();
    return;
  }
  const ids = new Set();
  for (const it of strokesOf(layer()).values()) {
    if (it.page === c.page && inLasso(it, c.poly)) ids.add(it.id);
  }
  // Тап лассо по картинке или тексту — выделить их.
  if (!ids.size && c.poly.length <= 8) {
    const [x, y] = c.poly;
    const hit = sortedStrokes(layer()).reverse().find((it) => it.page === c.page && itemHit(it, x, y, 4 / cam.z));
    if (hit) ids.add(hit.id);
  }
  selection = ids.size ? { page: c.page, ids } : null;
  renderOptions();
}

function clearSelection() {
  if (!selection) return;
  // Сбросили выделение посреди перетаскивания (Esc, клавиша инструмента) —
  // перетаскивание тоже заканчивается, ничего не сдвинув.
  if (current && current.kind === 'move') current = null;
  selection = null;
  hideSelectionMenu();
  renderOptions();
  redraw();
}

function deleteSelection() {
  const ids = [...(selection?.ids || [])];
  if (ids.length && !writable(selection.page)) return;
  if (ids.length) {
    undo.stopCapturing();
    eraseStrokes(layer(), ids, LOCAL);
  }
  clearSelection();
}

function duplicateSelection() {
  const items = selectedItems();
  if (!items.length || !writable(selection.page)) return;
  undo.stopCapturing();
  const t = nextT(layer());
  const copies = rehang(selection.page, items.map((it, i) => ({ ...transformItem(it, 24, 24), id: newStrokeId(doc), t: t + i, author: doc.clientID })));
  replaceItems(layer(), [], copies, LOCAL);
  selection = { page: selection.page, ids: new Set(copies.map((c) => c.id)) };
  redraw();
}

const RECOLOR = new Set(['ink', 'shape', 'text', 'pt', 'area']);
const recolorable = (it) => RECOLOR.has(kindOf(it));

// Буфер доски: Ctrl+C запоминает копии выделенного, Ctrl+V кладёт их на
// страницу, которая сейчас на экране (на ту же — со сдвигом, чтобы было видно).
// В общий буфер компьютера пишем пометку: сменилась — значит, после этого
// скопировали что-то другое, и старые линии (может, личные) вставлять нельзя.
// Копия лежит и в памяти браузера: доску часто открывают в соседней вкладке.
let clip = null; // { page, items, n, mark, at }
const CLIP_KEY = 'weco-board-clip';
const CLIP_MS = 3600000;

// Самая свежая копия: своя или из соседней вкладки.
function takeClip() {
  try {
    const c = JSON.parse(localStorage.getItem(CLIP_KEY) || 'null');
    if (c && Array.isArray(c.items) && c.at > (clip?.at || 0) && Date.now() - c.at < CLIP_MS) clip = { ...c, n: 0 };
  } catch {
    /* память браузера закрыта — остаётся копия этой вкладки */
  }
  return clip;
}

function shareClip(c) {
  try {
    localStorage.setItem(CLIP_KEY, JSON.stringify(c));
  } catch {
    dropSharedClip(); // не влезло: старая копия в соседней вкладке хуже, чем никакой
  }
}
function dropSharedClip() {
  try {
    localStorage.removeItem(CLIP_KEY);
  } catch {
    /* и не было */
  }
}

function copySelection() {
  const items = selectedItems();
  if (!items.length) return false;
  clip = { page: selection.page, items: items.map((it) => JSON.parse(JSON.stringify(it))), n: 0, at: Date.now() };
  const mark = items.map((it) => it.text).filter((t) => typeof t === 'string').join('\n').trim() || 'Фрагмент доски';
  const mine = clip;
  shareClip(mine);
  navigator.clipboard?.writeText(mark).then(() => {
    mine.mark = mark;
    if (clip === mine) shareClip(mine);
  }, () => {}); // не дали — вставим как раньше
  toast('Скопировано', 1200);
  return true;
}

function pasteClip() {
  if (!clip) return;
  const page = pageToWrite();
  if (!page) return;
  clip.n += 1;
  let dx = page === clip.page ? 24 * clip.n : 0;
  let dy = dx;
  const from = unionBox(clip.items.map(itemBBox));
  // На поле копия не должна лечь за экраном: если оригинал далеко, кладём в видимое место.
  if (onField() && !(page === clip.page && crosses(from, viewRect()))) {
    const to = freePlace(from.w, from.h);
    dx = to.x - from.x;
    dy = to.y - from.y;
  }
  const t = nextT(layer());
  const copies = rehang(page, clip.items.map((it, i) => ({
    ...transformItem(it, dx, dy), id: newStrokeId(doc), page, t: t + i, author: doc.clientID,
  })));
  undo.stopCapturing();
  replaceItems(layer(), [], copies, LOCAL);
  if (settings.kind !== 'lasso') setTool('lasso');
  selection = { page, ids: new Set(copies.map((c) => c.id)) };
  renderOptions();
  redraw();
}

function selectAll() {
  const page = selection?.page || currentPage();
  if (!page) return;
  const ids = new Set();
  for (const it of strokesOf(layer()).values()) if (it.page === page) ids.add(it.id);
  if (!ids.size) return;
  if (settings.kind !== 'lasso') setTool('lasso');
  selection = { page, ids };
  renderOptions();
  redraw();
}

// Стрелки двигают выделенное на 1 (с Shift — на 10) единиц листа.
let nudgeTimer = 0;
function nudgeSelection(dx, dy) {
  const items = selectedItems();
  if (!items.length || !writable(selection.page)) return;
  if (!nudgeTimer) undo.stopCapturing();
  clearTimeout(nudgeTimer);
  nudgeTimer = setTimeout(() => {
    nudgeTimer = 0;
  }, 600);
  const moved = rehang(selection.page, items.map((it) => transformItem(it, dx, dy)));
  for (const it of moved) pathCache.delete(it.id);
  replaceItems(layer(), [], moved, LOCAL);
}

function recolorSelection(color) {
  const items = selectedItems().filter(recolorable);
  if (!items.length || !writable(selection.page)) return;
  undo.stopCapturing();
  replaceItems(layer(), [], items.map((it) => ({ ...it, color })), LOCAL);
}

// Панель под карточкой задачи (ответ, проверка) — см. «Задача из каталога».
const probPanel = document.createElement('div');
probPanel.className = 'probpanel';
probPanel.hidden = true;
probPanel.addEventListener('pointerdown', (ev) => ev.stopPropagation());
probPanel.addEventListener('keydown', (ev) => {
  ev.stopPropagation();
  if (ev.key === 'Escape') clearSelection();
});
stage.appendChild(probPanel);

const selMenu = document.createElement('div');
selMenu.className = 'selmenu';
selMenu.hidden = true;
stage.appendChild(selMenu);

// «Ровный график»: рисунок от руки становится ровными осями, прямыми и кривыми.
// Одно «Отменить» возвращает рисунок целиком.
const drawnByHand = (it) => kindOf(it) === 'ink' && it.tool !== 'marker';

// Ровнять есть что, когда от руки проведена хоть одна линия и вместе с осями
// набирается три: оси могли поставить фигурой «Оси», линиями или стрелками.
function looksLikeGraph(items) {
  const hand = items.filter(drawnByHand).length;
  const straight = { axes: 2, line: 1, arrow: 1 };
  return hand > 0 && hand + items.reduce((n, it) => n + ((kindOf(it) === 'shape' && straight[it.shape]) || 0), 0) >= 3;
}

const NOT_NEAT = {
  'no-axes': 'Не вижу осей. Обведите график вместе с обеими осями',
  done: 'График уже ровный',
};
// Графики, подписи которых сейчас читаются. Второе нажатие изменило бы линии, и
// готовый ответ пришлось бы выбросить: подписи остались бы от руки.
// Дольше 30 с не держим: связь могла пропасть, а кнопка нужна.
const reading = new Map(); // ровная линия → когда спросили
const isRead = (it) => performance.now() - (reading.get(it.id) ?? -Infinity) < 30000;

function neatSelection() {
  const items = selectedItems();
  const page = selection?.page;
  if (!writable(page)) return;
  if (items.some(isRead)) {
    toast('Этот график уже ровняется: читаю подписи…', 25000);
    return;
  }
  const res = neatGraph(items);
  if (!res.ok) {
    toast(NOT_NEAT[res.reason] || 'Не получилось выровнять', 4000);
    return;
  }
  const t = nextT(layer());
  const add = res.add.map((it, i) => ({ ...it, id: newStrokeId(doc), page, t: t + i }));
  undo.stopCapturing();
  replaceItems(layer(), res.remove, add, LOCAL);
  undo.stopCapturing();
  const gone = new Set(res.remove);
  selection = { page, ids: new Set([...items.map((it) => it.id).filter((id) => !gone.has(id)), ...add.map((it) => it.id)]) };
  redraw();
  neatLabels(items, res, add, page);
}

// Рукописные подписи читает помощник на сайте, это несколько секунд, поэтому
// линии уже стоят. Не прочитал или нет входа — подписи остаются от руки.
async function neatLabels(items, res, lines, page) {
  const labels = findLabels(items, res);
  // Свои пометки на сервер не уходят: в личном слое подписи остаются от руки.
  if (!labels.length || LOCAL_ONLY || privateMode) return;
  const here = board;
  const at = layer();
  const step = undo.undoStack.at(-1);
  let texts;
  toast('Читаю подписи…', 25000);
  for (const it of lines) reading.set(it.id, performance.now());
  try {
    texts = await readLabels(items, labels, (c, it) => paintItem(c, it, pathFor, () => {}), async (body) => {
      const { status, data } = await catalogJson('board-labels/', body);
      if (status !== 200) throw new Error(refusal(status, data));
      return data;
    });
  } catch (err) {
    if (here === board) toast(`Подписи остались от руки: ${why(err)}`, 5000);
    return;
  } finally {
    for (const it of lines) reading.delete(it.id);
  }
  if (here !== board) return;
  toast('', 1);
  const now = strokesOf(at);
  // Перекрасили, пока читали, — подпись встаёт уже в новом цвете.
  for (const l of labels) l.color = now.get(l.ids[0])?.color || l.color;
  const full = placeLabels(items, res, labels, texts);
  const old = new Set(res.remove);
  const remove = full.remove.filter((id) => !old.has(id));
  // Пока читали, график могли отменить, сдвинуть или стереть: тогда не трогаем.
  const was = new Map([...items, ...lines].map((it) => [it.id, it]));
  const same = (id) => now.has(id) && boxKey(now.get(id)) === boxKey(was.get(id));
  if (!remove.length || frozenForMe(page) || at !== layer() || ![...remove, ...lines.map((it) => it.id)].every(same)) return;
  const t = nextT(at);
  const add = full.add.slice(res.add.length).map((it, i) => ({ ...it, id: newStrokeId(doc), page, t: t + i }));
  // Подписи — часть того же шага: одно «Отменить» вернёт весь рисунок. Если
  // человек успел сделать что-то ещё, это отдельный шаг.
  if (step && undo.undoStack.at(-1) === step) undo.lastChange = Date.now();
  else undo.stopCapturing();
  replaceItems(at, remove, add, LOCAL);
  undo.stopCapturing();
  if (selection?.page === page && lines.every((it) => selection.ids.has(it.id))) {
    for (const id of remove) selection.ids.delete(id);
    for (const it of add) selection.ids.add(it.id);
  }
  redraw();
}
const boxKey = (it) => Object.values(boxOf(it)).map((v) => Math.round(v * 10)).join();

function buildSelectionMenu() {
  selMenu.innerHTML = '';
  const b = (html, title, fn) => {
    const el = document.createElement('button');
    el.type = 'button';
    el.innerHTML = html;
    el.title = title;
    el.setAttribute('aria-label', title);
    el.addEventListener('pointerdown', (ev) => ev.stopPropagation());
    el.addEventListener('click', fn);
    selMenu.appendChild(el);
  };
  b(`${ICON.axes}<span class="txt2">Ровный график</span>`, 'Ровный график', neatSelection);
  selMenu.lastChild.classList.add('neatbtn');
  b(ICON.copy, 'Копировать выделенное', duplicateSelection);
  // Перекрасить можно только линии, фигуры, текст, точки и заливки — у фото и
  // карточек задач цвета нет, поэтому кнопки цвета над ними прячем.
  for (const c of INK.slice(0, 5)) {
    b(`<span class="chip" style="--c:${c}"></span>`, `Перекрасить в ${c}`, () => recolorSelection(c));
    selMenu.lastChild.classList.add('colorbtn');
  }
  b(ICON.trash, 'Удалить выделенное', deleteSelection);
}

function placeSelectionMenu(box) {
  if (current && current.kind === 'move') {
    selMenu.hidden = true;
    probPanel.hidden = true;
    return;
  }
  placeProblemPanel(box);
  const s = toScreen(selection.page, box.x + box.w / 2, box.y);
  if (!selMenu.firstChild) buildSelectionMenu();
  const paintable = selectedItems().some(recolorable);
  for (const btn of selMenu.querySelectorAll('.colorbtn')) btn.hidden = !paintable;
  selMenu.querySelector('.neatbtn').hidden = !looksLikeGraph(selectedItems());
  selMenu.hidden = false;
  selMenu.style.left = '0px'; // у края экрана меню мерилось бы сжатым
  const w = selMenu.offsetWidth || 260;
  const h = selMenu.offsetHeight || 46;
  // Над выделенным нет места — ставим под ним; нет и там — у верхнего края.
  // Полоска настроек лежит поверх листа: сверху, а на телефоне снизу.
  const strip = optionsBar.hidden ? null : { top: optionsBar.offsetTop, bottom: optionsBar.offsetTop + optionsBar.offsetHeight };
  const ceil = strip && strip.top < viewH / 2 ? strip.bottom + 4 : 4;
  const floor = (strip && strip.top >= viewH / 2 ? strip.top : viewH) - 4;
  const low = toScreen(selection.page, box.x, box.y + box.h).y + HANDLE_PX + 4;
  const top = s.y - h - 6 >= ceil || low + h > floor ? s.y - h - 6 : low;
  selMenu.style.left = `${Math.max(4, Math.min(viewW - w - 4, s.x - w / 2))}px`;
  selMenu.style.top = `${Math.max(ceil, Math.min(floor - h, top))}px`;
}

function hideSelectionMenu() {
  selMenu.hidden = true;
  probPanel.hidden = true;
  probPanel.dataset.id = '';
}

// ---------- Текст ----------

function startText(at) {
  const hit = sortedStrokes(layer())
    .reverse()
    .find((it) => it.page === at.page && kindOf(it) === 'text' && itemHit(it, at.x, at.y, 4 / cam.z));
  const t = settings.text;
  const item = hit || {
    kind: 'text', id: newStrokeId(doc), page: at.page, x: at.x, y: at.y - t.size * 0.6,
    text: '', fs: t.size, color: t.color,
  };
  openEditor(item);
}

function openEditor(item) {
  const el = document.createElement('textarea');
  el.className = 'texteditor';
  el.value = item.text;
  el.spellcheck = false;
  el.setAttribute('aria-label', 'Текст на доске');
  stage.appendChild(el);
  editing = { id: item.id, item, el, at: layer(), was: strokesOf(layer()).has(item.id) };
  el.addEventListener('pointerdown', (ev) => ev.stopPropagation());
  el.addEventListener('keydown', (ev) => {
    ev.stopPropagation();
    if (ev.key === 'Escape') commitEditor();
  });
  el.addEventListener('input', () => {
    placeEditor();
    showCaret();
  });
  el.addEventListener('blur', () => setTimeout(() => editing && editing.el === el && commitEditor(), 0));
  placeEditor();
  redraw();
  el.focus();
}

function placeEditor() {
  if (!editing) return;
  const { item, el } = editing;
  const s = toScreen(item.page, item.x, item.y);
  const fs = item.fs * cam.z;
  el.style.left = `${s.x}px`;
  el.style.top = `${s.y}px`;
  el.style.fontSize = `${fs}px`;
  el.style.lineHeight = String(TEXT_LINE);
  el.style.color = item.color;
  if (item.font === 'hand') el.style.fontFamily = HAND_FAMILY;
  const lines = el.value.split('\n');
  el.style.width = `${Math.max(4, ...lines.map((l) => l.length + 2)) * fs * 0.58}px`;
  el.style.height = `${lines.length * fs * TEXT_LINE + 8}px`;
}

// Дописали до края экрана — лист едет за курсором.
function showCaret() {
  const { item, el } = editing;
  const before = el.value.slice(0, el.selectionStart).split('\n');
  const s = toScreen(item.page, item.x, item.y);
  lctx.save();
  lctx.font = getComputedStyle(el).font;
  const x = s.x + lctx.measureText(before.at(-1)).width;
  lctx.restore();
  const y = s.y + before.length * item.fs * TEXT_LINE * cam.z;
  const dx = Math.max(0, x - viewW + 24) + Math.min(0, x - 4);
  const dy = Math.max(0, y - viewH + 24);
  if (!dx && !dy) return;
  cam.x += dx / cam.z;
  cam.y += dy / cam.z;
  clampCam();
  cameraMoved(true);
  placeEditor();
}

function commitEditor() {
  if (!editing) return;
  const { item, el, at, was } = editing;
  editing = null;
  const text = el.value.replace(/\s+$/, '');
  el.remove();
  // Пока правили, сосед мог надпись сдвинуть (берём свежую) или стереть: тогда
  // возвращаем её, только если в неё что-то дописали.
  const fresh = strokesOf(at).get(item.id);
  undoOf(at).stopCapturing();
  if (!text) {
    if (fresh) eraseStrokes(at, [item.id], LOCAL);
  } else if (text !== item.text || (!fresh && !was)) {
    const { name, ...rest } = fresh || item;
    replaceItems(at, [], [{ ...rest, text, w: undefined }], LOCAL);
  }
  redraw();
}

// ---------- Инструменты экономиста (геометрия — econ.js) ----------

const SNAP_PX = 14;
let hover = null; // { page, x, y, kind } — куда прилипнет точка, пока перо над листом
let areaDraft = null; // { page, pts: [x, y, …], lastTap } — заливка, которую набирают по углам
let lastPtId = null; // точка, подписи которой правятся в панели
const laserTrails = new Map(); // id -> { page, pts: [[x, y, t]], mine }
const LASER_MS = 1400;
let docVer = 0;
let snapCache = null;

function pageItems(page) {
  const out = [];
  for (const it of sortedStrokes(doc)) if (it.page === page) out.push(it);
  if (showPrivate) for (const it of sortedStrokes(privDoc)) if (it.page === page) out.push(it);
  return out;
}

// К каким осям можно вести пунктиры: общая точка — только к общим осям, иначе
// у соседей она показывала бы на личные оси, которых они не видят.
function axisItems(page) {
  return layer() === doc ? sortedStrokes(doc).filter((it) => it.page === page) : pageItems(page);
}

function snapAt(page, x, y, skipId) {
  if (!snapCache || snapCache.page !== page || snapCache.ver !== docVer || snapCache.skip !== skipId) {
    snapCache = { page, ver: docVer, skip: skipId, lines: snapLines(pageItems(page).filter((it) => it.id !== skipId)) };
  }
  return snapPoint(snapCache.lines, x, y, SNAP_PX / cam.z);
}

function updateHover(w) {
  const k = settings.kind;
  if (k !== 'point' && k !== 'area') {
    if (hover) {
      hover = null;
      liveDirty = true;
    }
    return;
  }
  const at = locate(w.x, w.y);
  hover = at ? { page: at.page, ...snapAt(at.page, at.x, at.y) } : null;
  liveDirty = true;
}

// Точка: нажали на пустое место — новая точка (с проекциями, если она внутри
// осей); нажали на точку — тащим её, она снова липнет к пересечениям.
function startPoint(e, at) {
  const hit = pageItems(at.page)
    .reverse()
    .find((it) => kindOf(it) === 'pt' && strokesOf(layer()).has(it.id) && itemHit(it, at.x, at.y, 6 / cam.z));
  if (hit) {
    lastPtId = hit.id;
    current = { kind: 'ptdrag', pointerId: e.pointerId, item: hit, x: hit.x, y: hit.y, moved: false, sx: at.x, sy: at.y };
    renderOptions();
    redraw();
    return;
  }
  if (e.pointerType === 'touch') current = { kind: 'tap', pointerId: e.pointerId, run: () => putPoint(at) };
  else putPoint(at);
}

function putPoint(at) {
  const s = snapAt(at.page, at.x, at.y);
  const items = axisItems(at.page);
  const ax = axesAt(items, s.x, s.y);
  const t = settings.point;
  const item = {
    kind: 'pt', id: newStrokeId(doc), page: at.page, x: s.x, y: s.y, color: t.color, fs: 18,
    ...(ax ? { ox: ax.ox, oy: ax.oy, ...nextLabels(items, ax.ox, ax.oy) } : { label: '' }),
  };
  undo.stopCapturing();
  addItem(layer(), item, LOCAL);
  lastPtId = item.id;
  renderOptions();
}

function startArea(e, at) {
  if (areaDraft && areaDraft.page !== at.page) commitArea();
  const s = snapAt(at.page, at.x, at.y);
  if (areaDraft && areaDraft.pts.length >= 6) {
    const [fx, fy] = areaDraft.pts;
    const [lx, ly] = areaDraft.pts.slice(-2);
    const closeFirst = Math.hypot(s.x - fx, s.y - fy) * cam.z < SNAP_PX;
    const dbl = Date.now() - areaDraft.lastTap < 400 && Math.hypot(s.x - lx, s.y - ly) * cam.z < SNAP_PX;
    if (closeFirst || dbl) {
      commitArea();
      return;
    }
  }
  current = { kind: 'area', pointerId: e.pointerId, page: at.page, start: s, sx: e.clientX, sy: e.clientY, free: null };
}

function startLaser(e, at) {
  const id = `${newStrokeId(doc)}-l`;
  current = { kind: 'laser', pointerId: e.pointerId, id, page: at.page };
  laserPoint(current, at.x, at.y);
}

// Точки указки уходят соседям пачкой раз в ~40 мс: по сообщению на точку
// (Apple Pencil — 240 в секунду) сервер упирался в предел и терял их — указка
// у соседа дёргалась.
const LASER_SEND_MS = 40;

function laserPoint(c, x, y, t) {
  laserAdd(c.id, c.page, [x, y], true, t);
  if (privateMode || !provider) return;
  (c.out ||= []).push(Math.round(x * 10) / 10, Math.round(y * 10) / 10);
  if (!c.timer) c.timer = setTimeout(() => flushLaser(c), LASER_SEND_MS);
}

function flushLaser(c) {
  clearTimeout(c.timer);
  c.timer = 0;
  if (!c.out?.length) return;
  provider?.sendLive({ k: 'l', id: c.id, page: c.page, pts: c.out });
  c.out = [];
}

// t — когда перо было в точке. Чужие точки приходят пачками: растягиваем пачку
// на время до следующей, иначе след у соседа идёт рывками.
function laserAdd(id, page, pts, mine, t) {
  if (typeof page !== 'string' || !Array.isArray(pts)) return;
  let tr = laserTrails.get(id);
  if (!tr) {
    if (laserTrails.size > 50) return;
    tr = { page, pts: [], mine };
    laserTrails.set(id, tr);
  }
  const now = performance.now();
  for (let i = 0; i + 1 < pts.length && tr.pts.length < 4000; i += 2) {
    if (Number.isFinite(pts[i]) && Number.isFinite(pts[i + 1])) tr.pts.push([pts[i], pts[i + 1], mine ? t || now : now + (LASER_SEND_MS * (i + 2)) / pts.length]);
  }
  liveDirty = true;
}

// Указка: сплошной хвост, который сужается к концу и сам догоняет точку.
// Один цвет без прозрачности, поэтому стыков и пятен на нём не видно.
function drawLasers() {
  const now = performance.now();
  for (const [id, tr] of laserTrails) {
    const held = tr.mine && !tr.ended;
    // Последнюю точку держим, пока указку не отпустили: она стоит на месте и светит.
    while (tr.pts.length > (held ? 1 : 0) && now - tr.pts[0][2] > LASER_MS) tr.pts.shift();
    if (!tr.pts.length) {
      laserTrails.delete(id);
      continue;
    }
    const idx = pageIndex(tr.page);
    const shown = tr.pts.filter((p) => p[2] <= now);
    if (idx < 0 || !shown.length) continue;
    const life = (t) => Math.max(0, 1 - (now - t) / LASER_MS);
    const W = 6 / cam.z;
    setWorldTransform(lctx, idx);
    lctx.save();
    lctx.lineCap = 'round';
    lctx.lineJoin = 'round';
    lctx.strokeStyle = lctx.fillStyle = '#ef4444';
    const line = smoothInk(shown, 1 / cam.z);
    const n = line.length;
    for (let i = 1; i < n - 1; i++) {
      const [ax, ay] = i === 1 ? line[0] : [(line[i - 1][0] + line[i][0]) / 2, (line[i - 1][1] + line[i][1]) / 2];
      const [bx, by] = i === n - 2 ? line[n - 1] : [(line[i][0] + line[i + 1][0]) / 2, (line[i][1] + line[i + 1][1]) / 2];
      // Тоньше и к старому концу, и со временем: хвост втягивается, а не рвётся.
      lctx.lineWidth = Math.max(0.2 / cam.z, W * Math.min(1, life(line[i][2]) * 1.4) * Math.sqrt(i / n));
      lctx.beginPath();
      lctx.moveTo(ax, ay);
      lctx.quadraticCurveTo(line[i][0], line[i][1], bx, by);
      lctx.stroke();
    }
    const head = line[n - 1];
    const k = held ? 1 : Math.min(1, life(head[2]) * 1.4);
    const glow = lctx.createRadialGradient(head[0], head[1], 0, head[0], head[1], (14 * k) / cam.z + 0.01);
    glow.addColorStop(0, 'rgba(239,68,68,.45)');
    glow.addColorStop(1, 'rgba(239,68,68,0)');
    lctx.fillStyle = glow;
    lctx.beginPath();
    lctx.arc(head[0], head[1], (14 * k) / cam.z, 0, Math.PI * 2);
    lctx.fill();
    lctx.fillStyle = '#ef4444';
    lctx.beginPath();
    lctx.arc(head[0], head[1], (4.5 * k) / cam.z, 0, Math.PI * 2);
    lctx.fill();
    lctx.restore();
  }
}

function moveEcon(e) {
  const c = current;
  if (c.kind === 'laser') {
    for (const ev of newSamples(e)) {
      const p = onPage(c.page, ev);
      const now = performance.now();
      laserPoint(c, p.x, p.y, ev.timeStamp > now - 200 && ev.timeStamp <= now ? ev.timeStamp : now);
    }
    return;
  }
  const p = onPage(c.kind === 'ptdrag' ? c.item.page : c.page, e);
  if (c.kind === 'ptdrag') {
    if (!c.moved && Math.hypot(p.x - c.sx, p.y - c.sy) * cam.z < 3) return;
    c.moved = true;
    const s = snapAt(c.item.page, p.x, p.y, c.item.id);
    c.x = s.x;
    c.y = s.y;
    hover = { page: c.item.page, ...s };
  } else if (c.kind === 'area') {
    if (!c.free && !areaDraft && Math.hypot(e.clientX - c.sx, e.clientY - c.sy) > 10) c.free = [c.start.x, c.start.y];
    if (c.free) c.free.push(p.x, p.y);
  }
  liveDirty = true;
}

function finishEcon(c, cancelled) {
  if (c.kind === 'laser') {
    flushLaser(c);
    const tr = laserTrails.get(c.id);
    if (tr) tr.ended = true;
    return;
  }
  if (cancelled) return;
  if (c.kind === 'ptdrag') {
    if (!c.moved) return;
    undo.stopCapturing();
    replaceItems(layer(), [], rehang(c.item.page, [{ ...c.item, x: c.x, y: c.y }]), LOCAL);
    return;
  }
  if (c.kind === 'area') {
    if (c.free && c.free.length >= 6) {
      // Обвели пальцем — берём контур, прореженный до шага ~4 единицы листа.
      const pts = [c.free[0], c.free[1]];
      for (let i = 2; i < c.free.length; i += 2) {
        const n = pts.length;
        if (Math.hypot(c.free[i] - pts[n - 2], c.free[i + 1] - pts[n - 1]) >= 4) pts.push(c.free[i], c.free[i + 1]);
      }
      if (pts.length >= 6) addArea(c.page, pts);
      return;
    }
    if (!areaDraft) areaDraft = { page: c.page, pts: [] };
    areaDraft.pts.push(c.start.x, c.start.y);
    areaDraft.lastTap = Date.now();
    renderOptions();
  }
}

function addArea(page, pts) {
  undo.stopCapturing();
  addItem(layer(), { kind: 'area', id: newStrokeId(doc), page, pts, color: settings.area.color }, LOCAL);
}

function commitArea() {
  const d = areaDraft;
  areaDraft = null;
  if (d && d.pts.length >= 6) addArea(d.page, d.pts);
  renderOptions();
  liveDirty = true;
}

function drawEcon() {
  // Черновик заливки: углы, стороны и «резинка» до пера.
  if (areaDraft && pageIndex(areaDraft.page) >= 0) {
    setWorldTransform(lctx, pageIndex(areaDraft.page));
    const pts = [...areaDraft.pts];
    if (hover && hover.page === areaDraft.page) pts.push(hover.x, hover.y);
    if (pts.length >= 6) paintArea(lctx, { pts, color: settings.area.color });
    lctx.save();
    lctx.strokeStyle = settings.area.color;
    lctx.lineWidth = 1.5 / cam.z;
    lctx.beginPath();
    lctx.moveTo(pts[0], pts[1]);
    for (let i = 2; i < pts.length; i += 2) lctx.lineTo(pts[i], pts[i + 1]);
    lctx.stroke();
    lctx.fillStyle = '#fff';
    for (let i = 0; i < areaDraft.pts.length; i += 2) {
      lctx.beginPath();
      lctx.arc(areaDraft.pts[i], areaDraft.pts[i + 1], (i === 0 ? 6 : 4) / cam.z, 0, Math.PI * 2);
      lctx.fill();
      lctx.stroke();
    }
    lctx.restore();
  }
  if (current && current.kind === 'area' && current.free && current.free.length >= 4) {
    setWorldTransform(lctx, pageIndex(current.page));
    paintArea(lctx, { pts: current.free, color: settings.area.color });
  }
  if (current && current.kind === 'ptdrag') {
    setWorldTransform(lctx, pageIndex(current.item.page));
    paintPoint(lctx, { ...current.item, x: current.x, y: current.y });
  }
  // Кольцо привязки: зелёное — пересечение, синее — на линии.
  if (hover && hover.kind !== 'free' && pageIndex(hover.page) >= 0) {
    setWorldTransform(lctx, pageIndex(hover.page));
    lctx.save();
    lctx.strokeStyle = hover.kind === 'cross' ? '#16a34a' : '#2563eb';
    lctx.lineWidth = 2 / cam.z;
    lctx.beginPath();
    lctx.arc(hover.x, hover.y, 7 / cam.z, 0, Math.PI * 2);
    lctx.stroke();
    lctx.restore();
  }
  drawLasers();
}

// Подписи выбранной точки — в панели инструмента.
function pointLabelsRow() {
  const it = lastPtId ? strokesOf(layer()).get(lastPtId) : null;
  if (!it) {
    return;
  }
  const g = group(optionsBar, 'labels');
  const field = (key, title, width) => {
    const inp = document.createElement('input');
    inp.type = 'text';
    inp.value = it[key] || '';
    inp.placeholder = title;
    inp.title = title;
    inp.setAttribute('aria-label', title);
    inp.style.width = width;
    inp.maxLength = 24;
    inp.addEventListener('keydown', (ev) => {
      ev.stopPropagation();
      if (ev.key === 'Enter') inp.blur();
    });
    inp.addEventListener('change', () => {
      const fresh = strokesOf(layer()).get(it.id);
      if (!fresh) return;
      undo.stopCapturing();
      replaceItems(layer(), [], [{ ...fresh, [key]: inp.value.trim() }], LOCAL);
    });
    g.appendChild(inp);
  };
  field('label', 'Подпись точки', '4.5em');
  if (it.ox !== undefined) {
    field('lx', 'Подпись на горизонтальной оси', '4.5em');
    field('ly', 'Подпись на вертикальной оси', '4.5em');
  }
}

const AREA_COLORS = [
  ['#16a34a', 'Излишек потребителя', 'CS'],
  ['#2563eb', 'Излишек производителя', 'PS'],
  ['#dc2626', 'Потери (DWL)', 'DWL'],
  ['#f59e0b', 'Налог, выручка', 'Налог'],
  ['#7c3aed', 'Другое', 'Другое'],
];

function areaOptions(t) {
  const colors = (box) => {
    const g = group(box, 'chips');
    for (const [c, title, short] of AREA_COLORS) {
      button(g, `<span class="chip" style="--c:${c}"></span><span class="txt2">${short}</span>`, title, t.color === c, () => setOpt({ color: c }), (b) => b.classList.add('chip-btn'));
    }
  };
  if (!folded(optionsBar, `<span class="chip" style="--c:${t.color}"></span>`, 'Что закрашиваем', colors)) colors(optionsBar);
  if (areaDraft) {
    const d = group(optionsBar);
    button(d, '<span class="txt2">Готово</span>', 'Закончить заливку (Enter)', true, commitArea);
    button(d, '<span class="txt2">Отменить</span>', 'Отменить заливку (Esc)', false, () => {
      areaDraft = null;
      renderOptions();
      liveDirty = true;
    });
  }
}

// Символы в текст — туда, где сейчас курсор.
function symbolsRow() {
  const hold = (b) => {
    b.addEventListener('pointerdown', (ev) => ev.preventDefault());
    b.addEventListener('mousedown', (ev) => ev.preventDefault());
  };
  button(group(optionsBar), '<span class="sym">Δπ</span>', 'Символы', false, (ev) => togglePopover(ev.currentTarget, symbolsMenu), hold);
}

function symbolsMenu(box) {
  const g = group(box, 'symbols');
  for (const sym of SYMBOLS) {
    button(g, `<span class="sym">${sym}</span>`, `Вставить ${sym}`, false, () => insertSymbol(sym), (b) => {
      // Не уводим фокус из поля ввода.
      b.addEventListener('pointerdown', (ev) => ev.preventDefault());
      b.addEventListener('mousedown', (ev) => ev.preventDefault());
    });
  }
}

function insertSymbol(sym) {
  const target = editing?.el;
  if (!target) {
    toast('Сначала нажмите на лист, чтобы писать', 2500);
    return;
  }
  const a = target.selectionStart ?? target.value.length;
  const b = target.selectionEnd ?? a;
  target.setRangeText(sym, a, b, 'end');
  target.dispatchEvent(new Event('input'));
  target.focus();
}

// ---------- Картинки и PDF ----------

const fileInput = document.createElement('input');
fileInput.type = 'file';
fileInput.accept = 'image/*,application/pdf';
fileInput.multiple = true;
fileInput.hidden = true;
document.body.appendChild(fileInput);
fileInput.addEventListener('change', () => {
  const files = [...fileInput.files];
  fileInput.value = '';
  insertFiles(files);
});

async function insertFiles(files, from = null) {
  const to = target(); // один на всю пачку: слой могли переключить на втором файле
  const gaps = []; // что перенеслось не целиком: показываем в конце, пока не закроют
  for (const f of files) {
    if (to.board !== board) break; // открыли другую доску: остальные файлы туда не везём
    try {
      if (f.type === 'application/pdf' || /\.pdf$/i.test(f.name)) {
        const gap = importGaps(await insertPdf(f, from, to));
        if (gap) gaps.push(files.length > 1 ? `«${f.name}»: ${gap}` : gap);
      }
      else if (f.type.startsWith('image/')) await insertImage(f, from, to);
      else toast(`«${f.name}»: можно вставить картинку или PDF`, 4000);
    } catch (err) {
      toast(`Не получилось вставить «${f.name}»: ${why(err)}`, 6000);
      if (err.partial) gaps.push(`«${f.name}» перенёсся не до конца: ${why(err)}. Часть уже лежит на доске: уберите её и вставьте файл ещё раз.`);
    }
  }
  if (gaps.length) notice(gaps.join('\n'));
}

// Пока файл или задача загружались, человек мог открыть другую доску: туда их не кладём.
function movedAway(to) {
  if (to.board === board) return false;
  toast('Вставка отменена: вы открыли другую доску', 3500);
  return true;
}

// Лист, на котором начали вставку, — если туда ещё можно положить.
function landing(to) {
  if (movedAway(to)) return null;
  if (!pageList(doc).includes(to.page)) {
    toast('Вставка отменена: этот лист удалили', 3500);
    return null;
  }
  return writable(to.page) ? to.page : null;
}

const TOP_PX = 72; // сверху поверх поля лежит полоска настроек инструмента

// Поле: видимое свободное место для блока, а если занято — ниже, до первого
// свободного. tail — оставлять под чужими задачами и скриншотами место на решение.
function freePlace(w, h, { from = null, tail = false, to = null } = {}) {
  const page = to?.page || shownPage();
  const v = page === shownPage() ? viewRect() : to.view; // с листа увели — кладём туда, где он был открыт
  const edge = 24 / cam.z;
  const own = paintOrder().filter((it) => it.page === page);
  const block = (it) => ['problem', 'image', 'ai'].includes(kindOf(it)) && !it.pdf;
  const x = from ? from.x : alignLeft(own.filter((it) => block(it) && crosses(boxOf(it), v)).map(boxOf), v.x + edge, v.w * 0.35);
  const taken = own.map((it) => ({ ...boxOf(it), tail: tail && block(it) ? SOLVE_GAP : 0 }));
  let y = from ? from.y : v.y + TOP_PX / cam.z;
  // В видимом столбце уже пишут — встаём под последней видимой записью, а не в
  // просвет над ней: решаешь подряд, и следующая задача идёт под предыдущей.
  if (!from) for (const b of taken) if (b.x < x + w && b.x + b.w > x && crosses(b, v)) y = Math.max(y, b.y + b.h);
  return findSpot(taken, { x, y, w, h });
}

// Показать новый блок, если он лёг за экраном или торчит из него.
function reveal(b, page = shownPage()) {
  if (page !== shownPage()) {
    toast('Готово: лежит на листе, где вы начали вставку', 4000);
    return;
  }
  const v = viewRect();
  const edge = 24 / cam.z;
  if (b.y < v.y || b.y + Math.min(b.h, v.h * 0.6) > v.y + v.h) cam.y = b.y - TOP_PX / cam.z;
  if (b.x < v.x || b.x + Math.min(b.w, v.w * 0.6) > v.x + v.w) cam.x = b.x - edge;
  clampCam();
  cameraMoved(true);
}

async function insertImage(file, from, to) {
  toast('Загружаю картинку…');
  // Личная картинка живёт в личном слое целиком и на сервер не уходит.
  const local = LOCAL_ONLY || to.priv;
  const img = await decodeFile(file);
  const enc = await encodeImage(img, img.naturalWidth, img.naturalHeight, { local, png: file.type === 'image/png' });
  const src = await storeImage(enc.blob, { local, room: to.board.room });
  const page = landing(to);
  if (!page) return;
  if (onField()) {
    // Читаемый размер на экране: снимок с экрана Retina вдвое плотнее, чем выглядел.
    const zoom = Math.max(0.5, Math.min(2, cam.z));
    const size = Math.min(img.naturalWidth / (window.devicePixelRatio >= 2 ? 2 : 1), 960, viewW * 0.92) / zoom;
    const iw = Math.max(Math.min(240 / zoom, img.naturalWidth), size);
    const ih = (iw * enc.h) / enc.w;
    const spot = freePlace(iw, ih, { from, tail: true, to });
    to.undo.stopCapturing();
    addItem(to.at, { kind: 'image', id: newStrokeId(doc), page, x: spot.x, y: spot.y, w: iw, h: ih, src }, LOCAL);
    toast('', 1);
    reveal({ ...spot, w: iw, h: ih }, page); // инструмент не трогаем
    return;
  }
  // Вписываем в видимую часть страницы, не больше 80 % ширины листа.
  const k = Math.min((PAGE_W * 0.8) / enc.w, (PAGE_H * 0.5) / enc.h, 1);
  const w = enc.w * k;
  const h = enc.h * k;
  const idx = pageIndex(page);
  const vy = Math.max(0, Math.min(PAGE_H - h, cam.y + viewH / cam.z / 2 - pageTop(idx) - h / 2));
  const item = { kind: 'image', id: newStrokeId(doc), page, x: (PAGE_W - w) / 2, y: vy, w, h, src };
  to.undo.stopCapturing();
  addItem(to.at, item, LOCAL);
  if (to.at === layer() && page === currentPage()) {
    setTool('lasso');
    selection = { page, ids: new Set([item.id]) };
  }
  toast('', 1);
  redraw();
}

async function insertPdf(file, from, to) {
  const local = LOCAL_ONLY || to.priv;
  if (!landing(to)) return;
  if (to.priv && !onField()) {
    toast('PDF ложится страницами на общую доску: сначала вернитесь на общий лист', 5000);
    return;
  }
  toast('Открываю PDF…');
  const after = pageIndex(to.page) + 1;
  const field = onField();
  const fieldPage = to.page;
  let next = from; // на поле страницы идут одна под другой
  let first = null;
  const put = (fn) => sameStep(to.undo, file, fn); // весь файл — один шаг отмены
  if (field) {
    // Доска из iDroo или GoodNotes: переносим линиями, их можно стирать и двигать.
    // null — линий в файле нет, тогда PDF ложится картинками, как обычно.
    const got = await importPdf(file, {
      lib: await loadPdfjs(),
      doc: to.at,
      origin: LOCAL,
      page: fieldPage,
      spot: (w, h) => freePlace(w, h, { from, to }),
      store: (blob) => storeImage(blob, { local, room: to.board.room }),
      step: (text) => toast(text, 60000),
      alive: () => to.board === board,
      put,
      local,
    });
    if (got) {
      reveal(got.box, fieldPage);
      toast(`Перенёс линий: ${got.inks}${got.ads ? '. Лист с рекламой iDroo пропустил' : ''}`, got.ads ? 8000 : 4000);
      return got;
    }
  }
  const got = await renderPdf(
    file,
    async (i, n, img, total) => {
      if (to.board !== board) throw new Error('вы открыли другую доску');
      toast(`PDF: страница ${i} из ${n}${total > n ? ` (больше ${MAX_PDF_PAGES} не берём)` : ''}`);
      const src = await storeImage(img.blob, { local, room: to.board.room });
      if (to.board !== board) throw new Error('вы открыли другую доску');
      if (field) {
        const box = { w: PAGE_W, h: Math.round((PAGE_W * img.h) / img.w) };
        const spot = freePlace(box.w, box.h, { from: next, to });
        next = { x: spot.x, y: spot.y + box.h + PAGE_GAP };
        put(() => addItem(to.at, { kind: 'image', pdf: true, id: newStrokeId(doc), page: fieldPage, ...spot, ...box, src }, LOCAL));
        if (!first) first = { ...spot, ...box };
        return;
      }
      put(() => {
        const id = addPage(doc, LOCAL, { bg: 'blank', img: { src, w: img.w, h: img.h } }, after + i - 1);
        first ||= id;
      });
    },
    { local },
  ).catch((err) => {
    err.partial = !!first;
    throw err;
  });
  toast('', 1);
  if (field && first) reveal(first, fieldPage);
  else if (first) scrollToPage(first);
  return got;
}

stage.addEventListener('dragover', (e) => e.preventDefault());
stage.addEventListener('drop', (e) => {
  e.preventDefault();
  const w = toWorld(...local(e));
  // На поле картинка ложится там, где её отпустили, а если занято — ниже.
  if (e.dataTransfer?.files?.length) insertFiles([...e.dataTransfer.files], onField() ? w : null);
});
document.addEventListener('paste', (e) => {
  if (editing || e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
  const files = [...(e.clipboardData?.files || [])].filter((f) => f.type.startsWith('image/') || f.type === 'application/pdf');
  if (files.length) {
    e.preventDefault();
    insertFiles(files);
  } else if (takeClip()) {
    e.preventDefault();
    const text = (e.clipboardData?.getData('text/plain') || '').replace(/\r/g, '').trim();
    if (clip.mark && text !== clip.mark) {
      clip = null;
      dropSharedClip();
      toast('После доски вы скопировали другое. Текст вставляется инструментом «Текст»', 4500);
    } else pasteClip();
  }
  clearTimeout(pasteTimer);
  pasteTimer = 0;
});
// Safari не всегда шлёт событие «вставить», когда фокус не в поле ввода:
// если оно не пришло сразу после Ctrl+V, вставляем буфер доски сами.
let pasteTimer = 0;


// ---------- Задача из каталога ----------
//
// Карточка — обычный элемент листа (kind 'problem'): двигается лассо, уходит в
// PDF, поверх неё пишут пером. Поиск и текст — те же публичные адреса каталога,
// что у сайта, и тот же шлюз видимости. Проверка теста — проверка каталога
// (`/catalog/api/test-check/`), ответ к открытой задаче — только вошедшему на
// сайте (`/catalog/api/solution/`), как на странице задачи.

const CATALOG = window.BOARD_CATALOG_BASE || '';

function csrfToken() {
  const m = /(?:^|;\s*)csrftoken=([^;]+)/.exec(document.cookie);
  return m ? decodeURIComponent(m[1]) : '';
}

// Почему сайт отказал — словами и с тем, что сделать.
function refusal(status, data = {}) {
  if (data.error === 'ai_consent_required') return 'нужно согласие на помощника. Откройте любую задачу на сайте и примите его, потом обновите доску';
  if (data.error === 'consent_required') return 'сначала нужно принять документы сайта, потом обновите доску';
  if (status === 403) return 'войдите на сайте и обновите доску';
  if (status === 429) return data.message || 'слишком много запросов подряд, подождите минуту';
  if (status >= 500) return 'сайт сейчас не отвечает, попробуйте через минуту';
  return data.message || `сайт ответил ${status}`;
}

// Ошибка библиотеки или браузера — тоже по-русски.
function why(err) {
  if (err?.name === 'PasswordException') return 'файл закрыт паролем. Снимите пароль и вставьте его ещё раз';
  if (err?.name === 'InvalidPDFException') return 'файл повреждён, или это не PDF';
  if (err?.name === 'TypeError' && /fetch|load failed|network/i.test(err.message)) return 'нет связи с сайтом. Проверьте интернет и попробуйте ещё раз';
  return err?.message || 'неизвестная ошибка';
}

async function catalogJson(path, body) {
  const opts = { credentials: 'same-origin', headers: { Accept: 'application/json' } };
  if (body !== undefined) {
    opts.method = 'POST';
    opts.headers['Content-Type'] = 'application/json';
    opts.headers['X-CSRFToken'] = csrfToken();
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(`${CATALOG}/catalog/api/${path}`, opts);
  let data = null;
  try {
    data = await r.json();
  } catch {
    data = null;
  }
  return { status: r.status, data: data || {} };
}

let searchNo = 0; // номер последнего запроса: опоздавший ответ прошлого окна не нужен
let lastSearch = { q: '', rows: null }; // окно открыли снова — выдача на месте

function problemSearch(box) {
  box.classList.add('probsearch');
  const search = el('div', 'probfind');
  const input = el('input');
  input.type = 'search';
  input.placeholder = 'Тема, слова из условия или номер';
  input.setAttribute('aria-label', 'Поиск задачи в каталоге');
  input.value = lastSearch.q;
  const list = el('div', 'probresults');
  list.setAttribute('role', 'list');
  search.append(input, list);
  const view = el('div', 'probview');
  view.hidden = true;
  box.append(search, view);
  const back = () => {
    view.hidden = true;
    search.hidden = false;
  };
  const show = (rows) => {
    list.textContent = '';
    if (!rows.length) list.appendChild(el('div', 'muted', 'Ничего не нашлось. Попробуйте другие слова или номер.'));
    for (const row of rows) list.appendChild(problemRow(row, () => {
      search.hidden = true;
      view.hidden = false;
      previewProblem(view, row.id, back);
    }));
  };
  if (lastSearch.rows) show(lastSearch.rows);
  let timer = 0;
  const run = async () => {
    const q = input.value.trim();
    const my = ++searchNo;
    if (!q) {
      list.textContent = '';
      lastSearch = { q: '', rows: null };
      return;
    }
    list.innerHTML = '<div class="muted">Ищу…</div>';
    try {
      const { status, data } = await catalogJson(`board-search/?q=${encodeURIComponent(q)}`);
      if (my !== searchNo) return;
      if (status !== 200) throw Object.assign(new Error(refusal(status, data)), { said: true, link: data.accept_url });
      lastSearch = { q, rows: data.results };
      show(data.results);
      list.scrollTop = 0;
    } catch (err) {
      if (my !== searchNo) return;
      list.textContent = '';
      const line = Object.assign(el('div', 'muted'), { textContent: `Поиск не сработал: ${why(err)}.${err.said ? '' : ' Доска должна быть открыта на сайте.'}` });
      if (typeof err.link === 'string' && /^\/[^/]/.test(err.link)) {
        line.append(' ', Object.assign(el('a', 'linkbtn', 'Принять документы ↗'), { href: err.link, target: '_blank', rel: 'noopener noreferrer' }));
      }
      list.appendChild(line);
    }
  };
  input.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(run, 350);
  });
  input.addEventListener('keydown', (ev) => {
    ev.stopPropagation();
    if (ev.key === 'Escape') closePopover(true);
    if (ev.key === 'Enter') {
      clearTimeout(timer);
      run();
    }
  });
  setTimeout(() => {
    input.focus();
    input.select();
  }, 0);
}

const stars = (n) => (n ? `${'★'.repeat(n)}${'☆'.repeat(5 - n)}` : '');

// Строка выдачи: нажать — задача на доске, глазик — сначала посмотреть.
function problemRow(row, onLook) {
  const wrap = el('div', 'probrow');
  wrap.setAttribute('role', 'listitem');
  const b = el('button', 'probrow-main');
  b.type = 'button';
  b.title = 'Вставить на доску';
  const head = el('div', 'probrow-head');
  fillText(head.appendChild(el('b')), row.title, { inline: true });
  const meta = el('div', 'probrow-meta');
  meta.textContent = [`№${row.id}`, stars(row.difficulty), ...(row.topics || []).slice(0, 2)].filter(Boolean).join('  ·  ');
  if (row.is_test) meta.appendChild(el('span', 'chip-test', 'тест'));
  const snip = el('div', 'probrow-snip');
  fillText(snip, texSource(cutOpenMath(row.snippet)), { inline: true });
  b.append(head, meta, snip);
  b.addEventListener('click', () => putProblem(row.id));
  const look = el('button', 'probrow-look', ICON.eye);
  look.type = 'button';
  look.title = 'Посмотреть условие';
  look.setAttribute('aria-label', `Посмотреть условие задачи №${row.id}`);
  look.addEventListener('click', onLook);
  wrap.append(b, look);
  return wrap;
}

function putProblem(pid) {
  closePopover();
  insertProblem(pid).catch((err) => toast(`Задача не встала: ${why(err)}`, 5000));
}

// Задача каталога, которую уже открывали: предпросмотр и вставка не просят её дважды.
const fetched = new Map();
async function fetchProblem(pid) {
  if (fetched.has(pid)) return fetched.get(pid);
  const { status, data } = await catalogJson(`problem/${Number(pid)}/`);
  if (status === 429) throw new Error('слишком много разных задач подряд, подождите немного');
  if (status !== 200) throw new Error(status === 404 ? 'её нет в открытом каталоге' : refusal(status, data));
  fetched.set(pid, data);
  return data;
}

async function previewProblem(view, pid, back) {
  view.textContent = '';
  const top = el('div', 'probview-top');
  const b = el('button', 'probback', `${ICON.back}<span>К списку</span>`);
  b.type = 'button';
  b.addEventListener('click', back);
  top.append(b);
  const body = el('div', 'probview-body', '<div class="muted">Открываю…</div>');
  view.append(top, body);
  let data;
  try {
    data = await fetchProblem(pid);
  } catch (err) {
    body.textContent = `Задача не открылась: ${why(err)}`;
    return;
  }
  if (!body.isConnected) return;
  body.textContent = '';
  const meta = el('div', 'probrow-meta');
  meta.textContent = [`№${data.id}`, stars(data.difficulty), ...(data.topics || []), ...(data.sources || []).slice(0, 1)].filter(Boolean).join('  ·  ');
  if (data.is_test) meta.appendChild(el('span', 'chip-test', 'тест'));
  body.append(meta);
  fillText(body.appendChild(el('h3')), data.title, { inline: true });
  fillText(body.appendChild(el('div', 'rich')), texSource(data.statement));
  for (const src of figureUrls(data.statement_html)) body.appendChild(Object.assign(el('img'), { src: `${CATALOG}${src}`, alt: 'Рисунок к задаче' }));
  for (const part of data.parts || []) {
    const row = el('div', 'probpart');
    row.append(Object.assign(el('b'), { textContent: part.label ? `${String(part.label).replace(/[).]+$/, '')})` : '•' }));
    fillText(row.appendChild(el('div', 'rich')), texSource(part.text));
    body.append(row);
  }
  const foot = el('div', 'probview-foot');
  const put = el('button', 'primary', 'Вставить на доску');
  put.type = 'button';
  put.addEventListener('click', () => putProblem(pid));
  foot.append(put, siteLink(pid));
  view.append(foot);
}

function siteLink(pid) {
  const a = el('a', 'linkbtn', 'На сайте ↗');
  a.href = `${CATALOG}/catalog/problem/${Number(pid)}/`;
  a.target = '_blank';
  a.rel = 'noopener noreferrer'; // адрес доски — ключ к ней, сайту он не нужен
  return a;
}

// Размер рисунка до вставки: вёрстке нужны пропорции, а грузится он не сразу.
function figureSize(src) {
  return new Promise((resolve) => {
    const done = () => {
      const r = imageFor(src, () => {});
      const w = r.ok ? r.img.naturalWidth || 400 : 0;
      const h = r.ok ? r.img.naturalHeight || 260 : 0;
      resolve(w && h ? { src, w, h } : null);
    };
    const rec = imageFor(src, () => {
      done();
      redraw();
    });
    if (rec.ok || rec.failed) done();
  });
}

function measureLayout(item) {
  return problemLayout(bctx, item).h;
}

async function insertProblem(pid) {
  toast('Беру задачу из каталога…');
  const to = target();
  const data = await fetchProblem(pid);
  await loadMath(); // высота карточки зависит от набранных формул
  const base = problemFromApi(data);
  base.figs = (await Promise.all(figureUrls(data.statement_html).map(figureSize))).filter(Boolean);
  const page = landing(to);
  if (!page) return;
  const item = { ...base, id: newStrokeId(doc), page, x: 32, y: 0, h: 0 };
  item.h = measureLayout(item);
  to.undo.stopCapturing();
  if (onField()) {
    Object.assign(item, freePlace(item.w, item.h, { tail: true, to }));
    addItem(to.at, item, LOCAL);
    // Инструмент прежний: сразу решают. Всё остальное — под кнопкой «⋯» карточки.
    clearSelection();
    if (page === shownPage()) placedProblem(item);
    reveal(boxOf(item), page);
    redraw();
    return;
  }
  if (pageMeta(doc, page).owner) {
    // Лист режима «Класс»: как раньше, туда, куда смотрит экран.
    item.y = Math.max(16, Math.min(PAGE_H - item.h - 16, cam.y + 24 / cam.z - pageTop(pageIndex(page))));
  } else {
    // Под последней записью: прокрутил вверх — видны прошлые решения.
    const visible = showPrivate ? [...sortedStrokes(doc), ...sortedStrokes(privDoc)] : sortedStrokes(doc);
    const spot = placeBelowLast(pageList(doc), (id) => pageMeta(doc, id), (id) => visible.filter((it) => it.page === id).map(itemBBox), item.h);
    item.page = spot.page || addPage(doc, LOCAL);
    item.y = spot.y;
    cam.y = pageTop(pageIndex(item.page)) + item.y - 24 / cam.z;
    clampCam();
    cameraMoved();
  }
  addItem(to.at, item, LOCAL);
  clearSelection();
  placedProblem(item);
  redraw();
}

// ---------- Кнопка «⋯» на карточке и подсказка про проверку ----------
//
// Нажать на карточку пером нельзя: перо пишет. Поэтому у каждой видимой карточки
// в углу своя кнопка — она работает с любым инструментом.
const cardButtons = el('div', 'cardbtns');
stage.appendChild(cardButtons);

function placeCardButtons() {
  const cards = [];
  for (const map of showPrivate ? [strokesOf(doc), strokesOf(privDoc)] : [strokesOf(doc)]) {
    map.forEach((it) => {
      if (it.kind === 'problem' && it.w * cam.z > 170 && pageIndex(it.page) >= 0) cards.push(it);
    });
  }
  const v = viewRect();
  const seen = new Set();
  for (const it of cards) {
    if (!crosses(boxOf(it), v) || (current?.kind === 'move' && selection?.ids.has(it.id))) continue;
    const s = toScreen(it.page, it.x + it.w, it.y);
    let b = cardButtons.querySelector(`[data-id="${CSS.escape(it.id)}"]`);
    if (!b) {
      b = el('button', 'cardbtn', ICON.more);
      b.type = 'button';
      b.dataset.id = it.id;
      b.title = 'Проверка решения, ответ, сайт';
      b.setAttribute('aria-label', `Задача №${it.pid}: проверить решение, открыть ответ или сайт`);
      b.addEventListener('click', () => openCard(it.id));
      cardButtons.appendChild(b);
    }
    // Верх карточки уехал за край — кнопка остаётся на видимой её части.
    const low = s.y + it.h * cam.z - 44;
    const x = Math.min(s.x - 44, viewW - 46);
    const y = Math.max(s.y + 4, Math.min(low, optionsBar.hidden || viewW < 701 ? 6 : 62));
    b.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    seen.add(it.id);
  }
  for (const b of [...cardButtons.children]) if (!seen.has(b.dataset.id)) b.remove();
}

function openCard(id) {
  const it = strokesOf(doc).get(id) || strokesOf(privDoc).get(id);
  if (!it) return;
  if (selection?.ids.has(id) && !probPanel.hidden) {
    clearSelection();
    return;
  }
  selection = { page: it.page, ids: new Set([id]) };
  renderOptions();
  redraw();
}

// Линии рядом с карточкой (всё, что выросло от неё цепочкой) — решение этой задачи.
const SOLUTION_GAP = 140;
function solutionOf(card) {
  const all = [...sortedStrokes(doc), ...(showPrivate ? sortedStrokes(privDoc) : [])].filter((it) => it.page === card.page);
  const cards = all.filter((it) => kindOf(it) === 'problem');
  const gapTo = (a, b) => Math.hypot(Math.max(0, a.x - b.x - b.w, b.x - a.x - a.w), Math.max(0, a.y - b.y - b.h, b.y - a.y - a.h));
  const home = boxOf(card);
  let left = all.filter((it) => !['problem', 'ai'].includes(kindOf(it)) && !it.pdf).map((it) => ({ it, b: boxOf(it) }));
  // Чужое решение не берём: запись — у той карточки, что над ней ближе всех.
  const owner = (b) => cards.map((c) => ({ c, d: gapTo(boxOf(c), b) + (boxOf(c).y > b.y + b.h ? 1e6 : 0) })).sort((p, q) => p.d - q.d)[0].c;
  left = left.filter(({ b }) => owner(b).id === card.id);
  const mine = [];
  const front = [home];
  while (front.length) {
    const from = front.pop();
    const rest = [];
    for (const x of left) {
      if (gapTo(from, x.b) <= SOLUTION_GAP) {
        mine.push(x);
        front.push(x.b);
      } else rest.push(x);
    }
    left = rest;
  }
  return mine;
}

function checkSolution(card) {
  const mine = solutionOf(card);
  if (!mine.length) {
    toast('Решения пока нет: напишите его под задачей или рядом с ней', 3500);
    return;
  }
  const pad = 14;
  const box = mine.reduce((a, { b }) => {
    const x = Math.min(a.x, b.x);
    const y = Math.min(a.y, b.y);
    return { x, y, w: Math.max(a.x + a.w, b.x + b.w) - x, h: Math.max(a.y + a.h, b.y + b.h) - y };
  }, mine[0].b);
  const [x0, y0, x1, y1] = [box.x - pad, box.y - pad, box.x + box.w + pad, box.y + box.h + pad];
  clearSelection();
  hideNudge();
  startAsk(card.page, [x0, y0, x1, y0, x1, y1, x0, y1], card.pid);
  runAsk('mistake');
}

// Задачу положили: один раз говорим, что дальше, а когда рядом появилось решение
// и рука остановилась, предлагаем проверку. Отказались дважды — больше не предлагаем.
let nudgeFor = null; // { id, from: сколько линий было, timer }
const nudgeEl = el('div', 'nudge');
nudgeEl.hidden = true;
nudgeEl.addEventListener('pointerdown', (ev) => ev.stopPropagation());
stage.appendChild(nudgeEl);

function placedProblem(item) {
  const shown = Number(store.get('board-card-hint') || 0);
  if (shown < 2) {
    store.set('board-card-hint', String(shown + 1));
    toast('Решайте прямо под задачей. Кнопка ⋯ на карточке: проверить решение, открыть ответ или сайт', 6000);
  } else toast('', 1);
  hideNudge();
  nudgeFor = ASK_HERE && !item.test && !LOCAL_ONLY && Number(store.get('board-nudge-no') || 0) < 2 ? { id: item.id, lines: 0, timer: 0 } : null;
}

function hideNudge() {
  nudgeEl.hidden = true;
  clearTimeout(nudgeFor?.timer);
  nudgeFor = null;
}

function noteInk() {
  if (!nudgeFor) return;
  nudgeFor.lines++;
  clearTimeout(nudgeFor.timer);
  if (nudgeEl.hidden && nudgeFor.lines >= 12) nudgeFor.timer = setTimeout(showNudge, 5000);
}

function showNudge() {
  const card = nudgeFor && (strokesOf(doc).get(nudgeFor.id) || strokesOf(privDoc).get(nudgeFor.id));
  if (!card || askBox || current || solutionOf(card).length < 8) return;
  nudgeEl.textContent = '';
  const yes = el('button', 'primary', 'Проверить');
  yes.type = 'button';
  yes.addEventListener('click', () => checkSolution(card));
  const no = el('button', null, ICON.close || '×');
  no.type = 'button';
  no.setAttribute('aria-label', 'Не предлагать для этой задачи');
  no.addEventListener('click', () => {
    store.set('board-nudge-no', String(Number(store.get('board-nudge-no') || 0) + 1));
    hideNudge();
  });
  nudgeEl.append(Object.assign(el('span'), { textContent: 'Решили? Помощник ИИ посмотрит решение' }), yes, no);
  nudgeEl.hidden = false;
}

function updateProblem(item, patch) {
  const next = { ...item, ...patch };
  for (const k of Object.keys(next)) if (next[k] === undefined) delete next[k];
  next.h = measureLayout(next);
  const at = strokesOf(privDoc).has(next.id) ? privDoc : doc;
  undoOf(at).stopCapturing();
  replaceItems(at, [], [next], LOCAL);
  redraw();
  return next;
}


// Карточку открыли кнопкой «⋯». Она может лежать в другом слое: смотреть и
// проверять можно, двигать и стирать — только вернувшись в её слой.
function openedCard() {
  if (selection?.ids.size !== 1) return null;
  const [id] = selection.ids;
  const it = strokesOf(doc).get(id) || strokesOf(privDoc).get(id);
  return kindOf(it || {}) === 'problem' ? it : null;
}

function selectedProblem() {
  const items = selectedItems();
  return items.length === 1 && kindOf(items[0]) === 'problem' ? items[0] : null;
}

function placeProblemPanel(box) {
  const items = selectedItems();
  const it = items.length === 1 && ['problem', 'graph'].includes(kindOf(items[0])) ? items[0] : openedCard();
  if (!it) {
    probPanel.hidden = true;
    probPanel.dataset.id = '';
    return;
  }
  // Панель строится один раз на карточку: иначе после проверки пропала бы подсказка.
  if (probPanel.dataset.id !== it.id) {
    if (kindOf(it) === 'graph') buildGraphPanel(it);
    else buildProblemPanel(it, it.id);
  }
  probPanel.hidden = false;
  const w = probPanel.offsetWidth || 320;
  const h = probPanel.offsetHeight || 80;
  let s;
  if (kindOf(it) === 'problem') {
    // Рядом с кнопкой «⋯»: справа от карточки, а нет места — поверх неё. Под
    // карточкой решают, туда панель не ставим.
    const r = toScreen(selection.page, box.x + box.w, box.y);
    const top = Math.max(r.y, optionsBar.hidden || viewW < 701 ? 6 : 62);
    s = r.x + 10 + w <= viewW - 4 ? { x: r.x + 10, y: top } : { x: r.x - w - 6, y: top + 46 };
  } else {
    s = toScreen(selection.page, box.x, box.y + box.h);
    s.y += 10;
  }
  probPanel.style.left = `${Math.max(4, Math.min(viewW - w - 4, s.x))}px`;
  probPanel.style.top = `${Math.max(4, Math.min(viewH - h - 4, s.y))}px`;
}

function buildProblemPanel(it, key) {
  probPanel.dataset.id = key;
  probPanel.innerHTML = '';
  const note = el('div', 'probnote');
  const say = (text, cls = '') => {
    note.className = `probnote ${cls}`;
    note.textContent = text;
  };
  if (it.test) {
    const labels = optionLabels(it);
    const picked = new Set();
    const row = el('div', 'probopts');
    for (const label of labels) {
      const b = el('button', 'probopt');
      b.type = 'button';
      b.textContent = label;
      b.setAttribute('aria-pressed', 'false');
      b.addEventListener('click', () => {
        if (picked.has(label)) picked.delete(label);
        else picked.add(label);
        b.setAttribute('aria-pressed', picked.has(label) ? 'true' : 'false');
        b.classList.toggle('on', picked.has(label));
      });
      row.appendChild(b);
    }
    const check = el('button', 'probgo', 'Проверить');
    check.type = 'button';
    check.addEventListener('click', async () => {
      if (!picked.size) return say('Отметьте вариант');
      say('Проверяю…');
      try {
        const { status, data } = await catalogJson(`test-check/${it.pid}/`, { labels: [...picked] });
        if (status === 403) return say('Сайт не принял запрос: обновите страницу доски', 'bad');
        if (status !== 200) return say(data.message || `Ответ ${status}`, 'bad');
        const fresh = strokesOf(doc).get(it.id) || strokesOf(privDoc).get(it.id);
        if (fresh) updateProblem(fresh, { res: { ok: !!data.correct, who: me.name } });
        say(data.correct ? 'Верно' : data.correct_count ? `Пока не то. Верных вариантов: ${data.correct_count}` : 'Пока не то', data.correct ? 'ok' : 'bad');
      } catch (err) {
        say(`Каталог не ответил: ${err.message}`, 'bad');
      }
    });
    row.appendChild(check);
    probPanel.appendChild(row);
  }
  const tools = el('div', 'probopts');
  if (ASK_HERE && !it.test) {
    const go = el('button', 'probgo', 'Проверить решение');
    go.type = 'button';
    go.title = 'Помощник ИИ посмотрит всё, что написано рядом с задачей';
    go.addEventListener('click', () => (LOCAL_ONLY ? toast('Помощник работает в доске на сайте', 2500) : checkSolution(it)));
    tools.append(go);
  }
  const reveal = el('button', null, it.test ? 'Показать ответ' : 'Ответ и решение');
  reveal.type = 'button';
  reveal.title = 'Видно только вам. Нужен вход на сайте';
  reveal.addEventListener('click', async () => {
    say('Открываю…');
    try {
      const { status, data } = it.test
        ? await catalogJson(`test-reveal/${it.pid}/`, {})
        : await catalogJson(`solution/${it.pid}/`, {});
      if (status === 403) return say('Ответ видит только вошедший на сайте: войдите на weconomics и обновите доску', 'bad');
      if (status === 404) return say('У этой задачи нет ответа в каталоге', 'bad');
      if (status !== 200) return say(`Ответ ${status}`, 'bad');
      if (it.test) return say(`Верно: ${(data.correct_labels || []).join(', ')} (видно только вам)`, 'ok');
      say('');
      clearSelection();
      openSolution(it, String(data.html || ''));
    } catch (err) {
      say(`Каталог не ответил: ${err.message}`, 'bad');
    }
  });
  tools.append(reveal, siteLink(it.pid));
  probPanel.append(tools, note);
}

// Ответ и решение — в том же окне сбоку, где отвечает помощник.
function openSolution(it, html) {
  closeAsk();
  const body = openSide(`Задача №${it.pid}`, 'Ответ и решение, видно только вам', closeSide, { page: it.page, box: boxOf(it) });
  const box = new DOMParser().parseFromString(html, 'text/html').body;
  // HTML отрисовал наш сервер, но в страницу он не попадает: берём текст и рисунки.
  for (const br of box.querySelectorAll('br')) br.replaceWith('\n');
  for (const li of box.querySelectorAll('li')) li.prepend('- ');
  for (const p of box.querySelectorAll('p, div, li, h1, h2, h3, h4, tr')) p.append('\n');
  for (const td of box.querySelectorAll('td, th')) td.append('  ');
  fillText(body.appendChild(el('div', 'rich')), texSource(box.textContent));
  for (const src of figureUrls(html)) body.appendChild(Object.assign(el('img'), { src: `${CATALOG}${src}`, alt: 'Рисунок к решению' }));
}


function problemSearchOffline(box) {
  box.appendChild(el('div', 'pop-title', 'Задачи из каталога'));
  box.appendChild(el('div', 'pop-note', 'Каталог открывается в доске на сайте'));
}

// ---------- Живой график (только показ старых графиков) ----------

function buildGraphPanel(it) {
  probPanel.dataset.id = it.id;
  probPanel.innerHTML = '';
  const t = TEMPLATES[it.tpl] || TEMPLATES.sd;
  probPanel.appendChild(Object.assign(el('div', 'pop-title'), { textContent: t.title }));
  const cur = paramsOf(it);
  let timer = 0;
  let pending = null;
  // Ползунок шлёт правку не чаще раза в 60 мс: иначе каждое движение — сообщение всем.
  const flush = () => {
    timer = 0;
    const fresh = strokesOf(doc).get(it.id);
    if (!fresh || !pending) return;
    replaceItems(doc, [], [{ ...fresh, p: { ...paramsOf(fresh), ...pending } }], LOCAL);
    pending = null;
  };
  for (const prm of t.params) {
    const row = el('div', 'graphrow');
    const id = `g-${it.id}-${prm.k}`;
    const lab = el('label');
    lab.htmlFor = id;
    const val = el('b');
    val.textContent = String(cur[prm.k]).replace('.', ',');
    lab.append(document.createTextNode(`${prm.label}: `), val);
    const input = el('input');
    input.type = 'range';
    input.id = id;
    input.min = prm.min;
    input.max = prm.max;
    input.step = prm.step;
    input.value = cur[prm.k];
    input.addEventListener('pointerdown', () => undo.stopCapturing());
    input.addEventListener('input', () => {
      val.textContent = input.value.replace('.', ',');
      pending = { ...(pending || {}), [prm.k]: Number(input.value) };
      if (!timer) timer = setTimeout(flush, 60);
    });
    row.append(lab, input);
    probPanel.appendChild(row);
  }
}


// ---------- Синий ящик ----------
//
// Обвёл кусок листа — выбрал «объясни», «найди ошибку» или «в конспект». В
// помощника уходит картинка ТОЛЬКО обведённого куска (и номер задачи, если её
// карточка попала в обвод). Сервер: `catalog/board_ask.py`, вход и согласие на
// помощника обязательны. Ответ видит только спросивший; на лист — по кнопке.

//
// Обвели — рядом короткая панель «что сделать». Ответ открывается большим окном
// сбоку: там он приходит по частям, формулы набраны, и можно спросить ещё.
let askBox = null; // { page, poly, box, image, pid, thread, turns, busy }
const quiet = (box) => {
  box.addEventListener('pointerdown', (ev) => ev.stopPropagation());
  box.addEventListener('keydown', (ev) => {
    ev.stopPropagation();
    if (ev.key === 'Escape') leaveAsk();
  });
  stage.appendChild(box);
  return box;
};
const askPanel = quiet(Object.assign(document.createElement('div'), { className: 'askpanel', hidden: true }));
const sideWin = quiet(Object.assign(document.createElement('section'), { className: 'sidewin', hidden: true }));
sideWin.setAttribute('role', 'dialog');
const ASK_MODES = [
  ['mistake', 'Проверь решение', 'Проверка решения'],
  ['explain', 'Объясни', 'Объяснение'],
  ['notes', 'В конспект', 'Конспект'],
];
const uuid = () => crypto.randomUUID?.() || '10000000-1000-4000-8000-100000000000'.replace(/[018]/g, (c) => (c ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (c / 4)))).toString(16));

function polyBox(poly) {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (let i = 0; i < poly.length; i += 2) {
    x0 = Math.min(x0, poly[i]);
    x1 = Math.max(x1, poly[i]);
    y0 = Math.min(y0, poly[i + 1]);
    y1 = Math.max(y1, poly[i + 1]);
  }
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}

// Картинка обведённого: только то, что внутри обвода, на белом.
function renderAskImage(page, poly, box) {
  const k = Math.min(2, 1600 / Math.max(box.w, box.h, 1));
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(box.w * k));
  c.height = Math.max(1, Math.round(box.h * k));
  const g = c.getContext('2d');
  g.fillStyle = '#ffffff';
  g.fillRect(0, 0, c.width, c.height);
  g.setTransform(k, 0, 0, k, -box.x * k, -box.y * k);
  g.beginPath();
  g.moveTo(poly[0], poly[1]);
  for (let i = 2; i < poly.length; i += 2) g.lineTo(poly[i], poly[i + 1]);
  g.closePath();
  g.clip();
  const meta = pageMeta(doc, page);
  if (meta.img) {
    const rec = imageFor(meta.img.src, () => {});
    if (rec.ok) g.drawImage(rec.img, 0, 0, PAGE_W, PAGE_H);
  }
  // Как на экране: и свои пометки, если они показаны, — спрашивают и про них.
  for (const d of showPrivate ? [doc, privDoc] : [doc]) for (const it of sortedStrokes(d)) if (it.page === page) paintItem(g, it, pathFor, () => {});
  return c.toDataURL('image/png');
}

function finishAsk(c) {
  const box = polyBox(c.poly);
  if (box.w * cam.z < 16 || box.h * cam.z < 16) {
    if (!askBox?.turns.length) closeAsk();
    return;
  }
  startAsk(c.page, c.poly, nearestCard(c.page, box)?.pid);
  buildAskPanel();
}

// Задача, про которую спрашивают: карточка в обводе, а нет — ближайшая на листе.
function nearestCard(page, box) {
  const far = (b) => Math.hypot(Math.max(0, b.x - box.x - box.w, box.x - b.x - b.w), Math.max(0, b.y - box.y - box.h, box.y - b.y - b.h));
  return [...sortedStrokes(doc), ...(showPrivate ? sortedStrokes(privDoc) : [])]
    .filter((it) => it.page === page && kindOf(it) === 'problem')
    .map((it) => ({ it, d: far(boxOf(it)) }))
    .filter((q) => q.d < 1500)
    .sort((p, q) => p.d - q.d)[0]?.it;
}

function startAsk(page, poly, pid) {
  closeAsk();
  const box = polyBox(poly);
  askBox = { page, poly, box, pid, image: renderAskImage(page, poly, box), thread: uuid(), turns: [], busy: null, sent: false };
  liveDirty = true;
}

function drawAskBox() {
  if (!askBox) {
    askPanel.hidden = true;
    return;
  }
  const idx = pageIndex(askBox.page);
  if (idx < 0) return;
  setWorldTransform(lctx, idx);
  lctx.save();
  lctx.strokeStyle = '#0078BF';
  lctx.lineWidth = 2.5 / cam.z;
  lctx.fillStyle = 'rgba(0,120,191,.05)';
  lctx.beginPath();
  lctx.moveTo(askBox.poly[0], askBox.poly[1]);
  for (let i = 2; i < askBox.poly.length; i += 2) lctx.lineTo(askBox.poly[i], askBox.poly[i + 1]);
  lctx.closePath();
  lctx.fill();
  lctx.stroke();
  lctx.restore();
  if (askBox.turns.length) return;
  const s = toScreen(askBox.page, askBox.box.x, askBox.box.y + askBox.box.h);
  askPanel.hidden = false;
  const w = askPanel.offsetWidth || 320;
  askPanel.style.left = `${Math.max(4, Math.min(viewW - w - 4, s.x))}px`;
  askPanel.style.top = `${Math.max(4, Math.min(viewH - (askPanel.offsetHeight || 60) - 4, s.y + 10))}px`;
}

function closeAsk() {
  stopAsk();
  if (askBox) closeSide();
  askBox = null;
  askPanel.hidden = true;
  liveDirty = true;
}

// Esc: пустое окно закрываем. Разговор или начатый вопрос не теряем, только
// возвращаем клавиатуру доске.
function leaveAsk() {
  if (askBox?.turns.length || sideWin.querySelector('textarea')?.value.trim()) document.activeElement?.blur();
  else if (askBox) closeAsk();
  else closeSide();
}

function stopAsk() {
  const t = askBox?.busy;
  if (!t) return;
  askBox.busy = null;
  t.done = true;
  t.stopped = true;
  t.abort.abort();
  catalogJson('assistant/stop/', { turn_uuid: t.uuid }).catch(() => {});
}

// Что сделать с обведённым.
function buildAskPanel() {
  askPanel.textContent = '';
  if (!askBox) return;
  const row = el('div', 'probopts');
  for (const [mode, title] of ASK_MODES) {
    const b = el('button', mode === 'mistake' ? 'probgo' : null, title);
    b.type = 'button';
    b.addEventListener('click', () => runAsk(mode));
    row.appendChild(b);
  }
  const own = el('button', null, 'Свой вопрос');
  own.type = 'button';
  own.addEventListener('click', () => {
    openAskWin();
    sideWin.querySelector('textarea').focus();
  });
  const x = el('button', 'x', ICON.close || '×');
  x.type = 'button';
  x.setAttribute('aria-label', 'Убрать обводку');
  x.addEventListener('click', closeAsk);
  row.append(own, x);
  askPanel.appendChild(row);
  liveDirty = true;
}

// Окно сбоку, на телефоне — снизу. keep — рамка на листе, которую окно не должно
// закрыть: лист сдвигается ровно настолько, чтобы её было видно.
function openSide(title, sub, onClose, keep = null) {
  sideWin.textContent = '';
  sideWin.setAttribute('aria-label', title);
  const head = el('div', 'side-head');
  const name = el('div');
  name.append(Object.assign(el('b'), { textContent: title }), Object.assign(el('span'), { textContent: sub }));
  const x = el('button', null, ICON.close || '×');
  x.type = 'button';
  x.setAttribute('aria-label', 'Закрыть окно');
  x.addEventListener('click', onClose);
  head.append(name, x);
  const body = el('div', 'side-body');
  sideWin.append(head, body);
  sideWin.hidden = false;
  if (keep) keepVisible(keep.page, keep.box);
  return body;
}
// Сдвинуть лист так, чтобы рамку не закрывало окно. Не помещается — false.
function keepVisible(page, box) {
  const a = toScreen(page, box.x, box.y);
  const b = toScreen(page, box.x + box.w, box.y + box.h);
  const side = sideWin.offsetWidth < viewW - 60;
  const [from, to, limit] = side ? [a.x, b.x, sideWin.offsetLeft - 16] : [a.y, b.y, sideWin.offsetTop - 16];
  const move = Math.max(0, Math.min(to - limit, from - 16));
  if (move) {
    if (side) cam.x += move / cam.z;
    else cam.y += move / cam.z;
    clampCam();
    cameraMoved(true);
  }
  return to - from <= limit - 16;
}
function closeSide() {
  sideWin.hidden = true;
  sideWin.textContent = '';
}

function openAskWin() {
  const a = askBox;
  askPanel.hidden = true;
  a.log = openSide('Помощник ИИ', a.pid ? `Задача №${a.pid}` : 'По обведённому куску', closeAsk, a);
  for (const type of ['wheel', 'touchmove', 'pointerdown']) a.log.addEventListener(type, () => { a.free = true; }, { passive: true });
  const form = el('form', 'side-ask');
  const input = el('textarea');
  input.rows = 1;
  input.maxLength = 1000;
  input.placeholder = 'Спросить ещё';
  input.setAttribute('aria-label', 'Вопрос помощнику');
  const send = el('button', 'primary', ICON.send);
  send.type = 'submit';
  a.send = send;
  const submit = () => {
    if (a.busy) {
      stopAsk();
      drawTurn(a, a.turns[a.turns.length - 1]);
      return;
    }
    const q = input.value.trim();
    if (!q) return;
    input.value = '';
    input.style.height = '';
    runAsk('ask', q);
  };
  form.addEventListener('submit', (ev) => {
    ev.preventDefault();
    submit();
  });
  input.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) {
      ev.preventDefault();
      if (!a.busy) submit();
    }
  });
  input.addEventListener('input', () => {
    input.style.height = 'auto';
    input.style.height = `${Math.min(140, input.scrollHeight + 2)}px`;
  });
  form.append(input, send);
  sideWin.appendChild(form);
  paintSend(a);
}

function paintSend(a) {
  a.send.innerHTML = a.busy ? ICON.stop : ICON.send;
  a.send.setAttribute('aria-label', a.busy ? 'Остановить ответ' : 'Спросить');
}

async function runAsk(mode, question = '') {
  const a = askBox;
  if (!a || a.busy) return;
  if (LOCAL_ONLY) {
    toast('Обводка работает, а отвечает помощник в доске на сайте', 3500);
    return;
  }
  if (sideWin.hidden || !a.log) openAskWin();
  askPanel.hidden = true;
  // Дальше человек читает и правит решение, а не обводит снова.
  if (settings.kind === 'ask') setTool(INK_TOOLS.has(beforeAsk) ? beforeAsk : 'pen');
  const t = {
    mode, question, uuid: uuid(), text: '', status: 'Смотрю на рисунок…', sources: [], notes: [], error: '', done: false, abort: new AbortController(),
    el: el('article', 'askturn'),
  };
  a.turns.push(t);
  a.busy = t;
  paintSend(a);
  a.log.appendChild(t.el);
  drawTurn(a, t);
  a.free = false;
  followTurn(a, t);
  let timer = 0;
  const later = () => {
    timer ||= setTimeout(() => {
      timer = 0;
      drawTurn(a, t);
    }, 90);
  };
  try {
    const r = await fetch(`${CATALOG}/catalog/api/board-ask/`, {
      method: 'POST', credentials: 'same-origin', signal: t.abort.signal,
      headers: { Accept: 'text/event-stream, application/json', 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
      body: JSON.stringify({
        turn_uuid: t.uuid, thread_id: a.thread, mode, stream: true, problem_id: a.pid || null,
        ...(question ? { question } : {}), ...(a.sent ? {} : { image: a.image }),
      }),
    });
    if ((r.headers.get('content-type') || '').includes('text/event-stream') && r.body) {
      await readEvents(r.body, (name, data) => {
        applyEvent(t, name, data);
        if (name === 'done') a.sent = true;
        later();
      });
      if (!t.done && !t.error) t.error = t.text ? 'Ответ оборвался. Спросите ещё раз.' : 'Помощник не ответил. Попробуйте ещё раз.';
    } else {
      const data = (await r.json().catch(() => null)) || {};
      if (r.status !== 200) t.error = `Помощник не ответил: ${refusal(r.status, data)}.`;
      else if (data.error) t.error = data.message || 'Помощник сейчас недоступен.';
      else {
        // Прежний помощник отвечает одним куском и разговора не помнит:
        // картинка нужна ему с каждым вопросом, поэтому a.sent не ставим.
        applyEvent(t, 'done', data);
      }
    }
  } catch (err) {
    if (!t.stopped) t.error = `Помощник не ответил: ${why(err)}.`;
  }
  clearTimeout(timer);
  t.done = true;
  if (a.busy === t) a.busy = null;
  if (askBox !== a) return;
  paintSend(a);
  drawTurn(a, t);
}

// Ответ ещё идёт, оборвался или его остановили — недописанную формулу не показываем.
const replyText = (t) => (t.done && !t.error && !t.stopped ? t.text : cutOpenMath(t.text));

const askTitle = (t) => t.question || ASK_MODES.find(([m]) => m === t.mode)[1];

function drawTurn(a, t) {
  if (!t) return;
  t.el.textContent = '';
  fillText(t.el.appendChild(el('div', 'askq')), askTitle(t), { inline: true });
  if (t.text) fillText(t.el.appendChild(el('div', 'rich')), texSource(replyText(t)), { sources: t.sources, onDraw: () => followTurn(a, t) });
  if (!t.done && !t.error) {
    const s = el('div', 'askstatus');
    s.append(el('i'), Object.assign(el('span'), { textContent: t.text ? 'Пишу…' : t.status }));
    t.el.appendChild(s);
  }
  if (t.stopped) t.el.appendChild(el('div', 'asknote', 'Ответ остановлен.'));
  for (const n of t.notes) t.el.appendChild(Object.assign(el('div', 'asknote'), { textContent: n }));
  if (t.error) {
    t.el.appendChild(Object.assign(el('div', 'askerr'), { textContent: t.error }));
    if (t.mode !== 'ask' || t.question) {
      const again = el('button', null, 'Повторить');
      again.type = 'button';
      again.addEventListener('click', () => {
        if (a.busy) return;
        a.turns.splice(a.turns.indexOf(t), 1);
        t.el.remove();
        runAsk(t.mode, t.question);
      });
      t.el.appendChild(again);
    }
  }
  if (t.sources.length) {
    const box = el('details', 'asksrc');
    box.appendChild(Object.assign(el('summary'), { textContent: `Источники: ${t.sources.length}` }));
    t.sources.forEach((src, i) => {
      const link = el('a');
      link.href = src.url;
      link.target = '_blank';
      link.rel = 'noopener nofollow';
      link.textContent = `${src.n || i + 1}. ${src.title || src.host || src.url}`;
      box.appendChild(link);
    });
    t.el.appendChild(box);
  }
  if (t.done && t.text && !t.error) {
    const put = el('button', 'askput', `${ICON.put}<span>${t.mode === 'notes' ? 'Конспект на доску' : 'На доску'}</span>`);
    put.type = 'button';
    put.title = 'Положить ответ карточкой рядом с решением: её увидят все';
    // Второе нажатие, пока грузятся формулы, положило бы ответ дважды.
    const placed = () => {
      put.disabled = !!t.put;
      if (t.put === 'done') put.querySelector('span').textContent = 'Уже на доске';
    };
    put.addEventListener('click', async () => {
      if (t.put) return;
      t.put = 'wait';
      placed();
      t.put = (await placeAskReply(a, t).catch((err) => toast(`Ответ не лёг на доску: ${why(err)}`, 5000))) ? 'done' : '';
      placed();
    });
    placed();
    t.el.appendChild(put);
  }
  followTurn(a, t);
}

// Окно едет за растущим ответом, пока его вопрос не дойдёт до верха: дальше
// человек читает сам. Прокрутил рукой — не мешаем до следующего вопроса.
function followTurn(a, t) {
  if (a.free || a.turns[a.turns.length - 1] !== t || !a.log) return;
  const log = a.log.getBoundingClientRect();
  const turn = t.el.getBoundingClientRect();
  const move = Math.min(turn.top - log.top - 14, turn.bottom - log.bottom + 18);
  if (move > 0) a.log.scrollTop += move;
}

// Ответ на лист — карточкой справа от обведённого, а если там занято или не
// влезает — под ним. Формулы набраны, источники остаются в окне.
const REPLY_W = 520;
const REPLY_MAX = 20000;
async function placeAskReply(a, t) {
  if (!writable(a.page)) return false;
  const to = target();
  await loadMath();
  if (movedAway(to)) return false;
  const w = onField() ? REPLY_W : Math.min(REPLY_W, PAGE_W - 48);
  const full = texSource(dropRefs(replyText(t)));
  const cut = full.length > REPLY_MAX;
  const item = {
    kind: 'ai', id: newStrokeId(doc), page: a.page, x: 0, y: 0, w, h: 0, fs: 16, tex: 1,
    head: t.question ? t.question.slice(0, 80) : ASK_MODES.find(([m]) => m === t.mode)[2],
    text: cut ? cutOpenMath(full.slice(0, REPLY_MAX)) : full,
    ...(t.mode === 'notes' ? { note: true } : {}),
  };
  item.h = measureLayout(item);
  const right = { x: a.box.x + a.box.w + 24, y: a.box.y };
  const under = { x: a.box.x, y: a.box.y + a.box.h + 20 };
  if (onField()) {
    const spot = freePlace(w, item.h, { from: right });
    Object.assign(item, spot.y - right.y < 200 ? spot : freePlace(w, item.h, { from: under }));
  } else {
    Object.assign(item, right.x + w < PAGE_W ? right : { x: Math.max(16, Math.min(under.x, PAGE_W - w - 16)), y: Math.min(under.y, PAGE_H - 40) });
  }
  to.undo.stopCapturing();
  addItem(to.at, item, LOCAL);
  if (onField()) reveal(boxOf(item));
  // Окно не должно прятать то, что из него положили: сдвигаем лист, а на узком экране закрываем окно.
  if (!sideWin.hidden && !keepVisible(item.page, boxOf(item))) closeAsk();
  if (cut) toast('Ответ очень длинный: на доску легло начало, целиком он в окне помощника', 6000);
  else toast('Ответ на доске', 1500);
  redraw();
  return true;
}

// ---------- Итог урока: конспект и домашка ----------
//
// Конспект — PDF всех листов и пометки «в конспект» синего ящика. Домашка —
// четыре места из каталога по задачам, что были на доске
// (`/catalog/api/board-homework/`); собрать и выдать её — обычная сборка
// работы на сайте (`/teacher/work/start/?ids=…`), там же выбирают учеников.

function boardProblems() {
  return sortedStrokes(doc).filter((it) => kindOf(it) === 'problem');
}

function openSummary() {
  closePopover();
  const shade = el('div', 'summary-shade');
  const box = el('div', 'summary');
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-label', 'Итог урока');
  shade.appendChild(box);
  const close = () => shade.remove();
  shade.addEventListener('pointerdown', (ev) => {
    if (ev.target === shade) close();
  });
  box.addEventListener('keydown', (ev) => {
    ev.stopPropagation();
    if (ev.key === 'Escape') close();
  });
  const head = el('div', 'summary-head');
  head.appendChild(el('h2', null, 'Итог урока'));
  const x = el('button', null, '×');
  x.type = 'button';
  x.setAttribute('aria-label', 'Закрыть итог урока');
  x.addEventListener('click', close);
  head.appendChild(x);
  box.appendChild(head);

  const cols = el('div', 'summary-cols');
  // Конспект.
  const notes = el('section');
  notes.appendChild(el('h3', null, 'Конспект'));
  notes.appendChild(el('p', 'muted', `Листов в PDF: ${printSheets(paintOrder()).length}. Уходит всё, что на доске.`));
  const marked = sortedStrokes(doc).filter((it) => ['text', 'ai'].includes(kindOf(it)) && it.note);
  if (marked.length) {
    const list = el('ul', 'summary-notes');
    for (const it of marked) {
      const li = el('li');
      const text = String(it.text).replace(/^Конспект:\n/, '');
      if (it.tex) fillText(li, cutOpenMath(text.slice(0, 220)), { inline: true });
      else li.textContent = text.replace(/\n/g, ' ').slice(0, 220);
      list.appendChild(li);
    }
    notes.appendChild(list);
  } else {
    notes.appendChild(el('p', 'muted', 'Пометок «в конспект» нет: обведите кусок кнопкой «Спросить ИИ» и выберите «В конспект».'));
  }
  const pdf = el('button', 'probgo', 'Скачать PDF урока');
  pdf.type = 'button';
  pdf.addEventListener('click', () => exportPdf().catch((err) => toast(`PDF не получился: ${err.message}`, 5000)));
  notes.appendChild(pdf);
  cols.appendChild(notes);

  // Домашка.
  const hw = el('section');
  hw.appendChild(el('h3', null, 'Домашка: четыре задачи'));
  const body = el('div', 'summary-hw');
  hw.appendChild(body);
  cols.appendChild(hw);
  box.appendChild(cols);
  document.body.appendChild(shade);
  x.focus();
  fillHomework(body);
}

async function fillHomework(body) {
  const cards = boardProblems();
  if (LOCAL_ONLY) {
    body.appendChild(el('p', 'muted', 'Домашка собирается из каталога — откройте доску на сайте.'));
    return;
  }
  if (!cards.length) {
    body.appendChild(el('p', 'muted', 'На доске нет задач из каталога. Положите хотя бы одну кнопкой «Найти задачу» — домашка соберётся по ней.'));
    return;
  }
  body.appendChild(el('p', 'muted', 'Подбираю…'));
  const ids = [...new Set(cards.map((it) => it.pid))].join(',');
  const wrong = [...new Set(cards.filter((it) => it.res && !it.res.ok).map((it) => it.pid))].join(',');
  let data;
  try {
    const r = await catalogJson(`board-homework/?ids=${ids}${wrong ? `&wrong=${wrong}` : ''}`);
    if (r.status !== 200) throw new Error(`ответ ${r.status}`);
    data = r.data;
  } catch (err) {
    body.textContent = '';
    body.appendChild(el('p', 'muted', `Каталог не ответил (${err.message}).`));
    return;
  }
  body.textContent = '';
  const picked = data.slots.map(() => 0);
  const list = el('div', 'summary-slots');
  body.appendChild(list);
  const go = el('button', 'probgo', 'Собрать работу на сайте ↗');
  go.type = 'button';
  const chosen = () => data.slots.map((slot, i) => slot.candidates[picked[i]]).filter(Boolean);
  const draw = () => {
    list.textContent = '';
    data.slots.forEach((slot, i) => {
      const row = el('div', 'summary-slot');
      row.appendChild(el('span', 'summary-kind', slot.label));
      const c = slot.candidates[picked[i]];
      const text = el('div', 'summary-text');
      if (c) {
        const b = el('b');
        b.textContent = `№${c.id} ${c.title}`;
        const snip = el('div', 'probrow-snip');
        fillText(snip, texSource(cutOpenMath(c.snippet)), { inline: true });
        text.append(b, snip);
      } else {
        text.appendChild(el('span', 'muted', 'Подходящей задачи в каталоге нет'));
      }
      row.appendChild(text);
      if (slot.candidates.length > 1) {
        const swap = el('button', null, 'Заменить');
        swap.type = 'button';
        swap.addEventListener('click', () => {
          picked[i] = (picked[i] + 1) % slot.candidates.length;
          draw();
        });
        row.appendChild(swap);
      }
      list.appendChild(row);
    });
    go.disabled = !chosen().length;
  };
  draw();
  go.addEventListener('click', () => {
    const keys = [...new Set(chosen().map((c) => c.id))].join(',');
    window.open(`${CATALOG}/teacher/work/start/?ids=${keys}`, '_blank', 'noopener');
  });
  body.appendChild(el('p', 'muted', 'На сайте откроется сборка работы с этими задачами: там выбирают учеников и срок.'));
  body.appendChild(go);
}


// ---------- Режим класса ----------
//
// Учитель раздаёт каждому ученику, который сейчас на доске, свой лист — копию
// текущего (задача, график, что уже нарисовано). Лист помечен в pageMeta:
// owner (постоянный номер человека, me.id), ownerName, round (раздача),
// teacher (кто раздал), locked (заморожено). Ученик сам переезжает на свой
// лист; учитель видит сетку живых листов и может вывести любой на общий экран.
// ⚠️ Это удобство, а не защита: все листы лежат в одном документе доски,
// и технически их видит каждый, у кого есть ссылка.

let seenRound = store.get('weco-board-round') || '';
let gridShade = null;
let gridTimer = 0;

function students() {
  const out = [];
  for (const [id, st] of awareness.getStates()) {
    if (id === doc.clientID || !st.user?.id) continue;
    if (!out.some((u) => u.id === st.user.id)) out.push(st.user);
  }
  return out;
}

function roundPages(round) {
  return pageList(doc).filter((id) => pageMeta(doc, id).round === round);
}

function latestRound() {
  let best = null;
  for (const id of pageList(doc)) {
    const m = pageMeta(doc, id);
    if (m.round && m.teacher === me.id && (!best || m.roundAt > best.at)) best = { id: m.round, at: m.roundAt || 0 };
  }
  return best?.id || '';
}

function frozenForMe(page) {
  const m = pageMeta(doc, page);
  return !!(m.locked && m.teacher !== me.id);
}

// Можно ли менять этот лист; нельзя — говорим почему.
function writable(page) {
  if (!page) return false;
  if (!frozenForMe(page)) return true;
  toast('Учитель заморозил листы: смотрим и обсуждаем', 2500);
  return false;
}
function pageToWrite() {
  const page = currentPage();
  return writable(page) ? page : null;
}

function stepBack(redo = false) {
  if (!pageToWrite()) return false;
  if (redo) undo.redo();
  else undo.undo();
  return true;
}

function classMenu(box) {
  const kids = students();
  const round = latestRound();
  box.appendChild(el('div', 'pop-title', `Режим класса, на доске ${kids.length} ${plural(kids.length, 'ученик', 'ученика', 'учеников')}`));
  const col = el('div', 'pop-col');
  const give = button(col, `<span class="txt2">${onField() ? 'Раздать каждому то, что на экране' : 'Раздать каждому копию этого листа'}</span>`, 'Раздать каждому копию этого листа', false, () => {
    closePopover();
    distributePages();
  });
  give.disabled = !kids.length;
  if (round) {
    const pages = roundPages(round);
    const locked = pages.length && pages.every((id) => pageMeta(doc, id).locked);
    button(col, `<span class="txt2">Сетка класса (${pages.length})</span>`, 'Сетка класса', false, () => {
      closePopover();
      openClassGrid();
    });
    button(col, `<span class="txt2">${locked ? 'Разморозить листы' : 'Заморозить листы'}</span>`, locked ? 'Разморозить листы' : 'Заморозить листы', false, () => {
      closePopover();
      sharedUndo.stopCapturing();
      doc.transact(() => {
        for (const id of pages) setPageMeta(doc, id, { locked: !locked }, LOCAL);
      }, LOCAL);
      toast(locked ? 'Листы снова можно править' : 'Листы заморожены: ученики только смотрят', 2500);
    });
  }
  if (!kids.length) box.appendChild(el('div', 'muted pop-note', 'Пока на доске нет учеников: отправьте им ссылку.'));
  box.appendChild(col);
}

function distributePages() {
  const src = currentPage();
  if (!src) return;
  const kids = students();
  if (!kids.length) return;
  const srcMeta = pageMeta(doc, src);
  const round = `r${Date.now().toString(36)}`;
  // С поля раздаём то, что видно на экране: лист ученика тоже поле, с теми же координатами.
  const v = onField() ? viewRect() : null;
  const items = sortedStrokes(doc).filter((it) => it.page === src && (!v || crosses(boxOf(it), v)));
  sharedUndo.stopCapturing();
  let at = pageList(doc).length;
  doc.transact(() => {
    for (const kid of kids) {
      const meta = { bg: srcMeta.bg || 'grid', owner: kid.id, ownerName: kid.name, round, roundAt: Date.now(), teacher: me.id };
      if (srcMeta.img) meta.img = srcMeta.img;
      if (v) Object.assign(meta, { field: true, from: { x: Math.round(v.x), y: Math.round(v.y), w: Math.round(v.w), h: Math.round(v.h) } });
      const page = addPage(doc, LOCAL, meta, at++);
      const t = nextT(doc);
      replaceItems(doc, [], items.map((it, i) => {
        const { res, ans, ...rest } = it;
        return { ...rest, id: newStrokeId(doc), page, t: t + i, author: doc.clientID, given: 1 };
      }), LOCAL);
    }
  }, LOCAL);
  awareness.setLocalStateField('classRound', { id: round, at: Date.now() });
  toast(`Листы у учеников: ${kids.length}`, 2000);
  openClassGrid();
}

// Ученик: учитель раздал листы — переехать на свой (один раз на раздачу).
function checkClassRound() {
  for (const [id, st] of awareness.getStates()) {
    if (id === doc.clientID || !st.classRound?.id || st.classRound.id === seenRound) continue;
    const mine = roundPages(st.classRound.id).find((p) => pageMeta(doc, p).owner === me.id);
    if (!mine) continue;
    seenRound = st.classRound.id;
    store.set('weco-board-round', seenRound);
    if (following != null) stopFollowing();
    scrollToPage(mine);
    toast('Учитель раздал листы: это ваш', 3000);
  }
}

const inkSeen = new Map(); // лист → когда на нём при нас появилась чужая линия

// Работа ученика — не только линии: решают и текстом, и фигурами.
const wrote = (it) => kindOf(it) !== 'problem' && !it.given;

function pageStatus(page) {
  const items = sortedStrokes(doc).filter((it) => it.page === page);
  const card = items.find((it) => kindOf(it) === 'problem' && it.res);
  if (card) return card.res.ok ? { text: '✓ тест верно', css: 'ok' } : { text: '✗ пока не то', css: 'bad' };
  const mine = items.filter((it) => wrote(it) && it.author !== doc.clientID);
  if (!mine.length) return { text: 'не начал', css: 'idle' };
  // «Сейчас» — по своим часам, когда линия пришла: часы ученика могут врать.
  const last = inkSeen.get(page) || Math.min(Date.now() - 20000, Math.max(...mine.map((it) => it.t || 0)));
  const ago = Math.round((Date.now() - last) / 1000);
  return ago < 20 ? { text: 'пишет сейчас', css: 'go' } : { text: `писал ${ago < 120 ? `${ago} с` : `${Math.round(ago / 60)} мин`} назад`, css: 'idle' };
}

function openClassGrid() {
  closeClassGrid();
  gridShade = el('div', 'classgrid');
  gridShade.setAttribute('role', 'dialog');
  gridShade.setAttribute('aria-label', 'Сетка класса');
  gridShade.addEventListener('keydown', (ev) => {
    ev.stopPropagation();
    if (ev.key === 'Escape') closeClassGrid();
  });
  document.body.appendChild(gridShade);
  drawClassGrid();
}

function closeClassGrid() {
  if (!gridShade) return;
  gridShade.remove();
  gridShade = null;
}

function drawClassGrid() {
  if (!gridShade) return;
  const round = latestRound();
  const pages = round ? roundPages(round) : [];
  gridShade.textContent = '';
  const head = el('div', 'classgrid-head');
  head.appendChild(Object.assign(el('b'), { textContent: `Режим класса, листов ${pages.length}` }));
  const back = el('button', 'probgo', 'Вернуться к доске');
  back.type = 'button';
  back.addEventListener('click', closeClassGrid);
  head.appendChild(back);
  gridShade.appendChild(head);
  const grid = el('div', 'classgrid-cards');
  for (const page of pages) {
    const m = pageMeta(doc, page);
    const st = pageStatus(page);
    const card = el('div', `classcard ${st.css}`);
    const top = el('div', 'classcard-top');
    top.appendChild(Object.assign(el('b'), { textContent: m.ownerName || 'Ученик' }));
    top.appendChild(Object.assign(el('span', 'muted'), { textContent: `${st.text}${m.locked ? ', заморожен' : ''}` }));
    card.appendChild(top);
    const c = document.createElement('canvas');
    const k = 0.42;
    c.width = Math.round(PAGE_W * k * 1.5);
    c.height = Math.round(PAGE_W * 0.75 * k * 1.5);
    const g = c.getContext('2d');
    g.setTransform(k * 1.5, 0, 0, k * 1.5, 0, 0);
    if (m.field) {
      // Поле целиком в рамку: и розданное, и то, что ученик дописал рядом.
      const box = unionBox([m.from, extentOf(page).box].filter(Boolean));
      const s = Math.min(c.width / box.w, c.height / box.h);
      g.setTransform(s, 0, 0, s, -box.x * s, -box.y * s);
      paintField(g, m, s, { x: box.x, y: box.y, w: c.width / s, h: c.height / s });
    } else paintPage(g, m, k, () => {}, false);
    for (const it of sortedStrokes(doc)) if (it.page === page) paintItem(g, it, pathFor, () => {});
    c.setAttribute('aria-hidden', 'true');
    card.appendChild(c);
    const acts = el('div', 'probopts');
    const open = el('button', null, 'Открыть');
    open.type = 'button';
    open.addEventListener('click', () => {
      closeClassGrid();
      scrollToPage(page);
    });
    const show = el('button', null, 'На общий экран');
    show.type = 'button';
    show.addEventListener('click', () => {
      closeClassGrid();
      scrollToPage(page);
      summonAll();
    });
    acts.append(open, show);
    card.appendChild(acts);
    grid.appendChild(card);
  }
  if (!pages.length) grid.appendChild(el('p', 'muted', 'Листов ещё нет: раздайте их: «Ещё» → «Лист каждому ученику».'));
  gridShade.appendChild(grid);
}

// Сетка живая: перерисовываем не чаще раза в 700 мс.
function scheduleGrid() {
  if (!gridShade || gridTimer) return;
  gridTimer = setTimeout(() => {
    gridTimer = 0;
    drawClassGrid();
  }, 700);
}


// ---------- Запись урока ----------
//
// Пишем журнал правок документа (Yjs) по времени и, если дали микрофон, голос.
// Просмотр проигрывает журнал от снимка начала: линии появляются как на уроке,
// стёртое — исчезает в свой момент. Файл .wrec хранит сервер доски
// (BOARD/api/rec/<доска>), формат — client/recording.js.

let recorder = null; // см. startRecording
const REC_MAX_MS = 2 * 60 * 60 * 1000;

function fmtTime(ms) {
  const s = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(s / 3600);
  const mm = String(Math.floor((s % 3600) / 60)).padStart(h ? 2 : 1, '0');
  return `${h ? `${h}:` : ''}${mm}:${String(s % 60).padStart(2, '0')}`;
}

// ---------- Личный слой ----------

function setPrivate(on) {
  // Начатое заканчиваем в том слое, где начали.
  commitEditor();
  if (areaDraft) commitArea();
  dropCurrent();
  clearSelection();
  lastPtId = null;
  privateMode = on;
  if (on) showPrivate = true;
  undo = on ? privUndo : sharedUndo;
  stage.classList.toggle('private', on);
  renderToolbar();
  redraw();
}

function privMenu(box) {
  box.appendChild(el('div', 'pop-title', 'Мои пометки'));
  box.appendChild(el('div', 'muted pop-note', 'Видны только вам, на этом устройстве. Учитель и класс их не видят.'));
  const col = el('div', 'pop-col');
  button(col, `<span class="txt2">${privateMode ? 'Писать на общий лист' : 'Писать для себя'}</span>`,
    privateMode ? 'Вернуться к общему листу' : 'Писать для себя', privateMode, () => {
      closePopover();
      setPrivate(!privateMode);
    });
  button(col, `<span class="txt2">${showPrivate ? 'Скрыть мои пометки' : 'Показать мои пометки'}</span>`,
    'Скрыть или показать мои пометки', false, () => {
      closePopover();
      if (showPrivate && privateMode) setPrivate(false);
      showPrivate = !showPrivate;
      renderToolbar();
      redraw();
    });
  const n = strokesOf(privDoc).size;
  const wipe = button(col, `<span class="txt2">Стереть все мои пометки</span><span class="muted">${n}</span>`,
    'Стереть все мои пометки', false, () => {
      if (!wipe.dataset.sure) {
        wipe.dataset.sure = '1';
        wipe.querySelector('.txt2').textContent = 'Точно стереть? Нажмите ещё раз';
        return;
      }
      closePopover();
      // Без источника LOCAL: стирание целиком не отменяется по Ctrl+Z, как и просили.
      privDoc.transact(() => {
        const map = strokesOf(privDoc);
        for (const id of [...map.keys()]) map.delete(id);
      });
      privUndo.clear();
      renderHistory();
      toast('Мои пометки стёрты', 2000);
    });
  wipe.disabled = n === 0;
  box.appendChild(col);
}

function recMenu(box) {
  box.appendChild(el('div', 'pop-title', 'Запись урока'));
  const col = el('div', 'pop-col');
  button(col, `${ICON.rec}<span class="txt2">Начать запись с голосом</span>`, 'Начать запись с голосом', false, () => {
    closePopover();
    startRecording(true);
  });
  button(col, `<span class="txt2">Начать запись без звука</span>`, 'Начать запись без звука', false, () => {
    closePopover();
    startRecording(false);
  });
  box.appendChild(col);
  box.appendChild(el('div', 'pop-title', 'Прошлые записи'));
  const list = el('div', 'pop-col reclist');
  list.appendChild(el('div', 'muted pop-note', 'Загружаю…'));
  box.appendChild(list);
  const note = (text) => list.appendChild(el('div', 'muted pop-note', text));
  const row = (r, tail) => {
    const b = button(list, '', `Смотреть запись ${r.title}`, false, () => {
      closePopover();
      openPlayer(r).catch((err) => toast(`Запись не открылась: ${err.message}`, 5000));
    });
    const t = el('span', 'txt2');
    t.textContent = `${r.title}${tail}`;
    b.appendChild(t);
  };
  const here = room;
  Promise.all([
    recStore.waiting().catch(() => []),
    fetch(`api/rec/${here}`).then((r) => r.json()).catch(() => null),
  ]).then(([local, data]) => {
    list.textContent = '';
    const mine = local.filter((r) => r.room === here);
    for (const r of mine) row(r, r.refused ? ', только на этом устройстве' : ', ждёт отправки');
    for (const r of data?.recs || []) row(r, `, ${fmtTime(r.dur)}${r.audio ? '' : ', без звука'}`);
    if (!data) note('Список записей не загрузился');
    else if (!mine.length && !data.recs?.length) note('Записей пока нет');
  });
}

const recStore = new RecStore();
const REC_SAVE_MS = 3000; // кусок записи ложится на диск раз в столько

async function startRecording(withVoice) {
  if (recorder) return;
  // Всё, что нужно записи, лежит в ней самой: пока спрашивают микрофон, доску
  // могли сменить, запись — отменить и начать другую.
  const r = { board, id: randomId(16).toLowerCase(), startedAt: 0, log: [], chunks: [], media: null, mime: '' };
  recorder = r;
  renderToolbar();
  let stream = null;
  if (withVoice && navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== 'undefined') {
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (recorder === r) {
        const mime = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/webm'].find((m) => MediaRecorder.isTypeSupported(m)) || '';
        r.media = new MediaRecorder(stream, { ...(mime ? { mimeType: mime } : {}), audioBitsPerSecond: 48000 });
        r.media.ondataavailable = (ev) => ev.data.size && r.chunks.push(ev.data);
        r.media.start(1000);
        r.mime = r.media.mimeType || mime;
      }
    } catch {
      r.media = null;
    }
    if (recorder !== r || !r.media) stream?.getTracks().forEach((t) => t.stop());
    if (recorder !== r) return;
    if (!r.media) toast('Микрофон не дали — пишу доску без звука', 3500);
  }
  r.startedAt = Date.now();
  const d = new Date(r.startedAt);
  r.title = `Урок ${d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' })}, ${d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })}`;
  r.log.push([0, Y.encodeStateAsUpdate(r.board.doc)]);
  r.onUpdate = (update) => r.log.push([Date.now() - r.startedAt, update]);
  r.board.doc.on('update', r.onUpdate);
  // Звонок или блокировка экрана забирают микрофон: доска пишется дальше.
  stream?.getTracks()[0]?.addEventListener('ended', () => {
    if (recorder === r) toast('Микрофон отключился. Доска пишется дальше, без звука', 6000);
  });
  r.timer = setInterval(() => {
    if (Date.now() - r.startedAt > REC_MAX_MS) stopRecording();
    else renderToolbar();
  }, 1000);
  r.saver = setInterval(() => saveRecPart(r), REC_SAVE_MS);
  saveRecPart(r);
  if (r.media || !withVoice) toast(r.media ? 'Идёт запись доски и голоса' : 'Идёт запись доски', 2500);
  renderToolbar();
}

// Накопленное — на диск. По очереди: порядок кусков звука важен.
function saveRecPart(r, more = {}) {
  const log = r.log.splice(0);
  const chunks = r.chunks.splice(0);
  r.saving = (r.saving || Promise.resolve()).then(async () => {
    const audio = await Promise.all(chunks.map(async (b) => new Uint8Array(await b.arrayBuffer())));
    if (log.length || audio.length) await recStore.add(r.id, { log, audio });
    await recStore.save({ id: r.id, room: r.board.room, title: r.title, startedAt: r.startedAt, mime: r.mime, dur: 0, ended: false, ...more });
  });
  return r.saving;
}

async function stopRecording() {
  const r = recorder;
  if (!r) return;
  recorder = null;
  renderToolbar();
  if (!r.startedAt) return; // ещё спрашивали микрофон: записывать было нечего
  clearInterval(r.timer);
  clearInterval(r.saver);
  r.board.doc.off('update', r.onUpdate);
  const dur = Date.now() - r.startedAt;
  toast('Сохраняю запись…');
  if (r.media && r.media.state !== 'inactive') {
    // Последний кусок звука приходит уже после stop().
    await new Promise((resolve) => {
      r.media.onstop = resolve;
      r.media.stop();
    });
  }
  r.media?.stream.getTracks().forEach((t) => t.stop());
  await saveRecPart(r, { dur, ended: true });
  await sendRecs(r.id);
}

async function recFile(meta) {
  const { log, audio } = await recStore.read(meta.id);
  const sound = new Uint8Array(await new Blob(audio).arrayBuffer());
  const dur = meta.dur || log.at(-1)?.[0] || 0;
  return encodeRec({ title: meta.title, startedAt: meta.startedAt, dur, audioMime: sound.length ? meta.mime : '' }, encodeLog(log), sound);
}

// Отправить всё, что ждёт на устройстве. mine — запись, которую только что
// остановили: про неё говорим вслух, остальные уходят тихо.
let sendingRecs = Promise.resolve();
function sendRecs(mine = null) {
  if (LOCAL_ONLY) return sendingRecs;
  sendingRecs = sendingRecs.then(async () => {
    for (const meta of await recStore.waiting()) {
      if (meta.refused && meta.id !== mine) continue;
      try {
        const body = await recFile(meta);
        const res = await fetch(`api/rec/${meta.room}`, { method: 'POST', body });
        if (res.ok) {
          await recStore.remove(meta.id);
          toast(meta.id === mine ? `Запись «${meta.title}» сохранена` : `Запись «${meta.title}» отправлена`, 2500);
          continue;
        }
        const why = (await res.json().catch(() => ({}))).error || `ответ ${res.status}`;
        // Слишком большую сервер не примет и потом: оставляем на устройстве.
        if ([400, 413, 415].includes(res.status)) await recStore.save({ ...meta, ended: true, refused: why });
        if (meta.id === mine) toast(`Сервер не принял запись: ${why}. Она осталась на этом устройстве, в списке записей`, 9000);
      } catch {
        if (meta.id === mine) toast('Нет связи. Запись лежит на этом устройстве и отправится сама', 7000);
      }
    }
  }).catch(() => {});
  return sendingRecs;
}
window.addEventListener('online', () => sendRecs());
setInterval(() => sendRecs(), 60000);
sendRecs();

async function openPlayer(meta) {
  toast('Открываю запись…');
  let bytes;
  if (meta.room) bytes = await recFile(meta); // ещё не ушла: берём с этого устройства
  else {
    const res = await fetch(`rec/${room}/${meta.id}.wrec`);
    if (!res.ok) throw new Error(`ответ ${res.status}`);
    bytes = new Uint8Array(await res.arrayBuffer());
  }
  const rec = decodeRec(bytes);
  const replay = new Replay(rec.log);
  const dur = rec.header.dur || rec.log.at(-1)?.[0] || 0;
  const shade = el('div', 'player');
  shade.setAttribute('role', 'dialog');
  shade.setAttribute('aria-label', `Запись: ${rec.header.title}`);
  const head = el('div', 'classgrid-head');
  head.appendChild(Object.assign(el('b'), { textContent: rec.header.title || 'Запись урока' }));
  const close = el('button', 'probgo', 'Закрыть');
  close.type = 'button';
  head.appendChild(close);
  const stageBox = el('div', 'player-stage');
  const canvas = document.createElement('canvas');
  canvas.setAttribute('aria-hidden', 'true');
  stageBox.appendChild(canvas);
  const barEl = el('div', 'player-bar');
  const play = el('button', 'player-play', ICON.play);
  play.type = 'button';
  play.setAttribute('aria-label', 'Смотреть');
  const time = el('span', 'player-time');
  const range = el('input');
  range.type = 'range';
  range.min = 0;
  range.max = dur;
  range.value = 0;
  range.setAttribute('aria-label', 'Время записи');
  const speed = el('button', null, '1×');
  speed.type = 'button';
  speed.setAttribute('aria-label', 'Скорость');
  barEl.append(play, time, range, speed);
  shade.append(head, stageBox, barEl);
  document.body.appendChild(shade);
  shade.tabIndex = -1;
  shade.focus();

  let audio = null;
  let audioUrl = '';
  if (rec.audio.length) {
    audioUrl = URL.createObjectURL(new Blob([rec.audio], { type: rec.header.audioMime || 'audio/webm' }));
    audio = new Audio(audioUrl);
  }
  // Часы просмотра: пока звук идёт — его время, а кончился раньше доски
  // (микрофон отключился) или не играет — свои.
  let sound = !!audio;
  let soundEnd = Infinity;
  let heard = -1; // где звук был на прошлом кадре и с какого момента там стоит
  let heardAt = 0;
  const mute = () => { sound = false; };
  audio?.addEventListener('ended', () => {
    soundEnd = audio.currentTime * 1000;
    mute();
  });
  audio?.addEventListener('error', mute);
  let from = 0; // откуда звук запустили и пошёл ли он с этого места
  let moving = false;
  const seekSound = () => {
    if (!audio) return;
    from = pos;
    moving = false;
    heard = -1;
    sound = pos < soundEnd && !audio.error;
    if (sound) audio.currentTime = pos / 1000;
    if (sound && playing) audio.play().catch(mute);
    else audio.pause();
  };
  let pos = 0;
  let playing = false;
  let rate = 1;
  let lastTick = 0;
  let raf = 0;
  let look = null; // запись поля: какой кусок на экране
  const draw = () => {
    const d = replay.seek(pos);
    const pages = pageList(d);
    const page = (replay.lastPage && pages.includes(replay.lastPage) ? replay.lastPage : pages[0]) || null;
    const w = stageBox.clientWidth;
    const h = stageBox.clientHeight;
    const ratio = window.devicePixelRatio || 1;
    const meta = page ? d.getMap('pageMeta').get(page) || { bg: 'grid' } : null;
    if (meta?.field) {
      // Поле не помещается на экран целиком: кадр идёт за последней записью.
      const items = [...d.getMap('strokes').values()].filter((s) => s.page === page).sort((a, b) => (a.t || 0) - (b.t || 0));
      const k = w / 1200;
      const size = { w: 1200, h: h / k };
      const last = items.length ? boxOf(items[items.length - 1]) : { x: 0, y: 0, w: 0, h: 0 };
      if (!look || look.page !== page || !crosses(last, { ...look, ...size })) {
        look = { page, x: last.x + last.w / 2 - size.w / 2, y: last.y + last.h / 2 - size.h / 2 };
      } else if (items.length) {
        // Запись видна не целиком — сдвигаем кадр ровно настолько, чтобы влезла.
        const slide = (at, from, len, room) => {
          const pad = Math.min(24, Math.max(0, (room - len) / 2));
          return len > room ? at : Math.min(from - pad, Math.max(at, from + len + pad - room));
        };
        look = { page, x: slide(look.x, last.x, last.w, size.w), y: slide(look.y, last.y, last.h, size.h) };
      }
      canvas.width = Math.round(w * ratio);
      canvas.height = Math.round(h * ratio);
      canvas.style.width = `${w}px`;
      canvas.style.height = `${h}px`;
      const g = canvas.getContext('2d');
      g.setTransform(k * ratio, 0, 0, k * ratio, -look.x * k * ratio, -look.y * k * ratio);
      paintField(g, meta, k, { ...look, ...size });
      for (const it of items) if (crosses(boxOf(it), { ...look, ...size })) paintItem(g, it, (s) => inkPath(s, true), () => {});
      time.textContent = `${fmtTime(pos)} / ${fmtTime(dur)}`;
      range.value = pos;
      return;
    }
    const k = Math.min(w / PAGE_W, h / PAGE_H);
    canvas.width = Math.round(PAGE_W * k * ratio);
    canvas.height = Math.round(PAGE_H * k * ratio);
    canvas.style.width = `${PAGE_W * k}px`;
    canvas.style.height = `${PAGE_H * k}px`;
    const g = canvas.getContext('2d');
    g.setTransform(k * ratio, 0, 0, k * ratio, 0, 0);
    if (page) {
      paintPage(g, d.getMap('pageMeta').get(page) || { bg: 'grid' }, k, draw, false);
      for (const it of [...d.getMap('strokes').values()].filter((s) => s.page === page).sort((a, b) => (a.t || 0) - (b.t || 0))) {
        paintItem(g, it, (s) => inkPath(s, true), () => {});
      }
    }
    time.textContent = `${fmtTime(pos)} / ${fmtTime(dur)}`;
    range.value = pos;
  };
  // Звук встал и не сообщил о конце (оборванная дорожка) — доска идёт дальше сама.
  const tick = (now) => {
    if (!playing) return;
    if (sound && audio.currentTime !== heard) {
      heard = audio.currentTime;
      heardAt = now;
    } else if (sound && now - heardAt > (moving ? 600 : 4000)) {
      soundEnd = heard * 1000;
      mute();
      audio.pause();
    }
    if (sound) moving ||= audio.currentTime * 1000 > from + 50;
    if (sound) pos = audio.currentTime * 1000;
    else pos += (now - lastTick) * rate;
    lastTick = now;
    if (pos >= dur) {
      pos = dur;
      setPlaying(false);
    }
    draw();
    raf = requestAnimationFrame(tick);
  };
  const setPlaying = (on) => {
    playing = on;
    play.innerHTML = on ? ICON.pause : ICON.play;
    play.setAttribute('aria-label', on ? 'Пауза' : 'Смотреть');
    if (on && pos >= dur) pos = 0;
    seekSound();
    if (on) {
      lastTick = performance.now();
      raf = requestAnimationFrame(tick);
    } else cancelAnimationFrame(raf);
  };
  play.addEventListener('click', () => setPlaying(!playing));
  range.addEventListener('input', () => {
    pos = Number(range.value);
    seekSound();
    draw();
  });
  speed.addEventListener('click', () => {
    rate = rate === 1 ? 1.5 : rate === 1.5 ? 2 : 1;
    speed.textContent = `${rate}×`.replace('.', ',');
    if (audio) audio.playbackRate = rate;
  });
  const shut = () => {
    setPlaying(false);
    if (audioUrl) URL.revokeObjectURL(audioUrl);
    shade.remove();
  };
  close.addEventListener('click', shut);
  shade.addEventListener('keydown', (ev) => {
    ev.stopPropagation();
    if (ev.key === 'Escape') shut();
    if (ev.key === ' ' && ev.target === shade) {
      ev.preventDefault();
      setPlaying(!playing);
    }
  });
  draw();
  toast('', 1);
  window.__board.player = { seek: (ms) => { pos = Math.min(dur, Math.max(0, ms)); seekSound(); draw(); }, pos: () => pos, count: () => replay.doc.getMap('strokes').size };
}

// ---------- Выгрузка в PDF ----------

// Дождаться картинок листов, иначе в PDF и снимок уйдут серые прямоугольники.
async function waitImages(pages, items) {
  if (items.some((it) => it.font === 'hand')) await loadHandFont();
  const srcs = new Set();
  for (const id of pages) if (pageMeta(doc, id).img) srcs.add(pageMeta(doc, id).img.src);
  for (const it of items) if (kindOf(it) === 'image') srcs.add(it.src);
  for (const it of items) if (kindOf(it) === 'problem') for (const f of it.figs || []) srcs.add(f.src);
  await Promise.all(
    [...srcs].map(
      (src) =>
        new Promise((resolve) => {
          const rec = imageFor(src, () => {
            resolve();
            redraw();
          });
          if (rec.ok || rec.failed) resolve();
        }),
    ),
  );
}

// Листы для печати и снимков. Доска из листов — её листы; поле режется по
// занятым местам. clip — какой кусок поля попадает на лист, ox и oy — отступ,
// чтобы запись не липла к краю.
function printSheets(items) {
  const out = [];
  for (const page of pageList(doc)) {
    const own = items.filter((it) => it.page === page);
    if (!pageMeta(doc, page).field) {
      out.push({ page, items: own });
      continue;
    }
    for (const t of fieldTiles(own.map(boxOf), PAGE_W, PAGE_H)) {
      const k = Math.min(1, PAGE_W / t.w, PAGE_H / t.h);
      out.push({
        page, clip: t, items: own.filter((it) => crosses(boxOf(it), t)),
        k, ox: Math.min(32, (PAGE_W - t.w * k) / 2), oy: Math.min(32, (PAGE_H - t.h * k) / 2),
      });
    }
  }
  // Пустая доска — один пустой лист, а не файл без страниц.
  return out.length ? out : [{ page: pageList(doc)[0], items: [] }];
}

function paintSheet(g, sheet, scale) {
  const meta = pageMeta(doc, sheet.page);
  g.setTransform(scale, 0, 0, scale, 0, 0);
  if (!sheet.clip) {
    paintPage(g, meta, scale, () => {}, false);
    for (const it of sheet.items) paintItem(g, it, pathFor, () => {});
    return;
  }
  const { clip, ox, oy, k } = sheet;
  g.translate(ox, oy);
  g.scale(k, k);
  g.translate(-clip.x, -clip.y);
  paintField(g, meta, scale * k, { x: clip.x - ox / k, y: clip.y - oy / k, w: PAGE_W / k, h: PAGE_H / k });
  g.save();
  g.beginPath();
  g.rect(clip.x - 1, clip.y - 1, clip.w + 2, clip.h + 2);
  g.clip();
  for (const it of sheet.items) paintItem(g, it, pathFor, () => {});
  g.restore();
}

async function exportPdf() {
  const pages = pageList(doc);
  const scale = 1.5;
  const items = showPrivate ? [...sortedStrokes(doc), ...sortedStrokes(privDoc)] : sortedStrokes(doc);
  toast('Готовлю PDF…');
  await waitImages(pages, items);
  const sheets = printSheets(items);
  const out = [];
  const c = document.createElement('canvas');
  c.width = Math.round(PAGE_W * scale);
  c.height = Math.round(PAGE_H * scale);
  const g = c.getContext('2d');
  for (let i = 0; i < sheets.length; i++) {
    toast(`Готовлю PDF: страница ${i + 1} из ${sheets.length}`);
    paintSheet(g, sheets[i], scale);
    const blob = await new Promise((r) => c.toBlob(r, 'image/jpeg', 0.9));
    out.push({ jpeg: new Uint8Array(await blob.arrayBuffer()), w: c.width, h: c.height });
  }
  const pdf = new Blob([buildPdf(out)], { type: 'application/pdf' });
  const filename = `doska-${new Date().toISOString().slice(0, 10)}.pdf`;
  // Внутри страницы claude.ai обычная ссылка на скачивание не работает —
  // там файл отдаётся через её собственное сохранение.
  if (typeof window.claude?.use === 'function') {
    const downloads = await window.claude.use('downloads').catch(() => null);
    if (downloads) {
      try {
        await downloads.save({ filename, data: pdf });
        toast(`PDF готов: ${sheets.length} стр.`, 3000);
      } catch (err) {
        toast(err?.code === 'declined' ? 'Сохранение отменено' : `PDF не сохранился: ${err?.message || err}`, 4000);
      }
      return;
    }
  }
  const url = URL.createObjectURL(pdf);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
  toast(`PDF готов: ${sheets.length} стр.`, 3000);
}

// ---------- Встраивание в страницу сайта ----------
//
// /board/?b=<комната>&embed=1[&problem=<номер>] — доска внутри страницы задачи:
// без режима класса, записи, «Все ко мне» и ссылки; problem= кладёт условие
// карточкой на первый лист (если его там ещё нет). Страница-хозяин (тот же
// адрес сайта) общается с доской сообщениями postMessage:
//   доска → сайт  { type: 'weco-board:ready', room }
//                 { type: 'weco-board:changed', items }  — после правок, не чаще раза в 0,5 с
//   сайт → доска  { type: 'weco-board:snapshot', reqId } →
//                 { type: 'weco-board:snapshot', reqId, pages: [{ index, png, w, h }] }
//                 — листы с решением картинками PNG, для проверки решения.


function toHost(msg) {
  if (!EMBED || window.parent === window) return;
  try {
    window.parent.postMessage(msg, location.origin);
  } catch {
    /* хозяин на другом адресе — молчим */
  }
}

let changedTimer = 0;
function announceChange() {
  if (!EMBED || changedTimer) return;
  changedTimer = setTimeout(() => {
    changedTimer = 0;
    toHost({ type: 'weco-board:changed', items: strokesOf(doc).size });
  }, 500);
}

// Снимок листов, на которых что-то есть: обрезан по содержимому с полями,
// длинная сторона не больше 1600 px.
async function snapshotPages() {
  const pages = pageList(doc);
  const items = sortedStrokes(doc);
  await waitImages(pages, items);
  const out = [];
  if (onField()) {
    for (const sheet of printSheets(items)) {
      if (!sheet.clip) continue;
      const c = document.createElement('canvas');
      c.width = PAGE_W;
      c.height = PAGE_H;
      paintSheet(c.getContext('2d'), sheet, 1);
      out.push({ index: out.length, png: c.toDataURL('image/png'), w: c.width, h: c.height });
    }
    return out;
  }
  for (let i = 0; i < pages.length; i++) {
    const own = items.filter((it) => it.page === pages[i]);
    const meta = pageMeta(doc, pages[i]);
    if (!own.length && !meta.img) continue;
    const b = meta.img ? { x: 0, y: 0, w: PAGE_W, h: PAGE_H } : unionBox(own.map(itemBBox));
    const pad = 24;
    const x0 = Math.max(0, b.x - pad);
    const y0 = Math.max(0, b.y - pad);
    const x1 = Math.min(PAGE_W, b.x + b.w + pad);
    const y1 = Math.min(PAGE_H, b.y + b.h + pad);
    const scale = Math.min(2, 1600 / Math.max(x1 - x0, y1 - y0));
    const c = document.createElement('canvas');
    c.width = Math.max(1, Math.round((x1 - x0) * scale));
    c.height = Math.max(1, Math.round((y1 - y0) * scale));
    const g = c.getContext('2d');
    g.setTransform(scale, 0, 0, scale, -x0 * scale, -y0 * scale);
    paintPage(g, meta, scale, () => {}, false);
    for (const it of own) paintItem(g, it, pathFor, () => {});
    out.push({ index: i, png: c.toDataURL('image/png'), w: c.width, h: c.height });
  }
  return out;
}

window.addEventListener('message', async (e) => {
  if (e.origin !== location.origin || e.source !== window.parent || window.parent === window) return;
  const msg = e.data;
  if (!msg || msg.type !== 'weco-board:snapshot') return;
  const reqId = typeof msg.reqId === 'string' || typeof msg.reqId === 'number' ? msg.reqId : null;
  try {
    toHost({ type: 'weco-board:snapshot', reqId, pages: await snapshotPages() });
  } catch (err) {
    toHost({ type: 'weco-board:snapshot', reqId, error: String(err?.message || err) });
  }
});

// Условие задачи — карточкой наверх первого листа, один раз на доску.
let embedPrefilled = false;
async function embedPrefill() {
  if (embedPrefilled || !EMBED_PID || LOCAL_ONLY) return;
  embedPrefilled = true;
  const has = sortedStrokes(doc).some((it) => kindOf(it) === 'problem' && it.pid === EMBED_PID);
  if (has) return;
  const { status, data } = await catalogJson(`problem/${EMBED_PID}/`);
  if (status !== 200) {
    toast(status === 404 ? 'Задачи нет в открытом каталоге' : 'Условие не загрузилось — решайте на чистом листе', 4000);
    return;
  }
  // Пока ждали ответа, карточку мог положить кто-то ещё (вторая вкладка).
  if (sortedStrokes(doc).some((it) => kindOf(it) === 'problem' && it.pid === EMBED_PID)) return;
  const page = pageList(doc)[0];
  if (!page) return;
  const base = problemFromApi(data);
  base.figs = (await Promise.all(figureUrls(data.statement_html).map(figureSize))).filter(Boolean);
  // Ниже полоски цветов: она лежит поверх листа и закрывала начало условия.
  const item = { ...base, id: newStrokeId(doc), page, x: 32, y: NARROW.matches ? 16 : 64, h: 0 };
  item.h = measureLayout(item);
  // Карточка встаёт над тем, что уже написано: сдвигать чужое не будем,
  // поэтому кладём её, только если верх листа свободен.
  const busy = sortedStrokes(doc).some((it) => it.page === page && itemBBox(it).y < item.y + item.h);
  if (busy) return;
  addItem(doc, item, FIRST); // условие отменять нечего, а линии ученика — можно
  redraw();
}

// ---------- Жесты пальцами ----------

// Один палец — двигать, два — двигать и масштабировать.
function startGesture() {
  const pts = Array.from(touches.values());
  if (!pts.length) {
    gesture = null;
    return;
  }
  gesture = { cam: { ...cam }, pts: pts.map((p) => ({ ...p })), t0: performance.now() };
}

// Это пальцы, а не рука, которая лежит или переставляется? Рука ползёт, но не
// раздвигается: два пятна, которые явно разошлись, — всегда щипок.
function fingersMoved(pts, from) {
  if (pts.length > 1) {
    const spread = Math.abs(dist(pts[0], pts[1]) - dist(from[0], from[1]));
    if (pts.every((p) => p.big || p.late)) return spread >= 30;
    return pts.some((p, i) => dist(p, from[i]) >= 6);
  }
  return !pts[0].big && dist(pts[0], from[0]) >= (pts[0].late ? 40 : 12);
}

function moveGesture() {
  if (!gesture) return;
  backCam = null;
  const pts = Array.from(touches.values());
  const rect = liveCanvas.getBoundingClientRect();
  // Со стилусом лист сдвигается только от явного движения пальцем: рука, которая
  // просто лежит, всё время чуть ползёт.
  if (stylusSeen && !gesture.go) {
    if (!fingersMoved(pts, gesture.pts)) return;
    gesture.go = true;
    // Щипок считаем от начала касания: 6 пикселей глазу не видны, а потерянный
    // ход пальцев заметен.
    if (pts.length === 1) gesture.pts = pts.map((p) => ({ ...p }));
  }
  if (pts.length >= 2 && gesture.pts.length >= 2) {
    const d0 = dist(gesture.pts[0], gesture.pts[1]);
    const d1 = dist(pts[0], pts[1]);
    const m0 = mid(gesture.pts[0], gesture.pts[1]);
    const m1 = mid(pts[0], pts[1]);
    const z = clampZoom(gesture.cam.z * (d1 / Math.max(1, d0)));
    const wx = (m0.x - rect.left) / gesture.cam.z + gesture.cam.x;
    const wy = (m0.y - rect.top) / gesture.cam.z + gesture.cam.y;
    cam.z = z;
    cam.x = wx - (m1.x - rect.left) / z;
    cam.y = wy - (m1.y - rect.top) / z;
  } else if (pts.length === 1) {
    cam.x = gesture.cam.x - (pts[0].x - gesture.pts[0].x) / gesture.cam.z;
    cam.y = gesture.cam.y - (pts[0].y - gesture.pts[0].y) / gesture.cam.z;
  }
  clampCam();
  cameraMoved(true);
}

stage.addEventListener(
  'wheel',
  (e) => {
    e.preventDefault();
    backCam = null;
    if (e.ctrlKey || e.metaKey) {
      // Щипок на тачпаде Mac приходит как wheel с ctrlKey.
      const [lx, ly] = local(e);
      const w = toWorld(lx, ly);
      // Щипок тачпада шлёт малые шаги, колесо мыши — по 100 за щелчок:
      // ограничиваем шаг, иначе один щелчок колеса приближал почти втрое.
      const d = Math.max(-20, Math.min(20, e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY));
      cam.z = clampZoom(cam.z * Math.exp(-d * 0.01));
      cam.x = w.x - lx / cam.z;
      cam.y = w.y - ly / cam.z;
    } else {
      cam.x += e.deltaX / cam.z;
      cam.y += e.deltaY / cam.z;
    }
    clampCam();
    cameraMoved(true);
  },
  { passive: false },
);

const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
// Обычно меньше 3 % не нужно, но перенесённая доска бывает во много раз больше:
// тогда уменьшать можно, пока она не поместится целиком.
const clampZoom = (z) => Math.max(onField() ? Math.min(0.03, wholeZoom()) : 0.2, Math.min(6, z));

// ---------- Камера: «следовать за» ----------

let viewSendTimer = 0;
function cameraMoved(byUser = false) {
  if (byUser && following != null) stopFollowing();
  if (byUser) {
    board.touched = true;
    if (!camTimer) camTimer = setTimeout(saveCam, 600);
  }
  camDirty = liveDirty = true;
  if (viewSendTimer) return;
  viewSendTimer = setTimeout(() => {
    viewSendTimer = 0;
    awareness.setLocalStateField('view', {
      cx: Math.round(cam.x + viewW / cam.z / 2),
      cy: Math.round(cam.y + viewH / cam.z / 2),
      w: Math.round(viewW / cam.z),
      ...(onField() ? { page: shownPage() } : {}),
    });
  }, 150);
}

function follow(id) {
  following = id;
  followUser = awareness.getStates().get(id)?.user?.id || null;
  applyFollow();
  renderPeople();
  const st = awareness.getStates().get(id);
  toast(`Следую за: ${st?.user?.name || 'участник'}`, 2000);
}

const FOLLOW_WAIT_MS = 30000;
let followUser = null;
let followLost = 0;
function checkFollowLost() {
  followLost = 0;
  if (following == null || awareness.getStates().has(following)) return;
  if (provider && !provider.synced) followLost = setTimeout(checkFollowLost, FOLLOW_WAIT_MS);
  else stopFollowing();
}

function stopFollowing() {
  following = null;
  renderPeople();
}

function applyFollow() {
  if (following == null) return;
  let st = awareness.getStates().get(following);
  if (!st) {
    // У него или у нас моргнула сеть, или он обновил страницу: ждём и находим
    // того же человека под новым номером.
    const again = followUser && [...awareness.getStates()].find(([id, s]) => id !== doc.clientID && s.user?.id === followUser);
    if (!again) {
      followLost ||= setTimeout(checkFollowLost, FOLLOW_WAIT_MS);
      return;
    }
    [following, st] = again;
    renderPeople();
  }
  clearTimeout(followLost);
  followLost = 0;
  if (!st.view) return;
  if (onField() && st.view.page) showPage(st.view.page);
  cam.z = clampZoom(viewW / st.view.w);
  cam.x = st.view.cx - viewW / cam.z / 2;
  cam.y = st.view.cy - viewH / cam.z / 2;
  if (!onField()) clampCam();
  redraw();
}

// «Все ко мне»: учитель зовёт, у остальных включается следование за ним.
let lastSummon = new Map();
function summonAll() {
  awareness.setLocalStateField('summon', Date.now());
  toast('Позвали всех к вашему листу', 2500);
}

// ---------- Живые штрихи и курсоры ----------

function sendLiveStart() {
  if (privateMode || !provider || !current) return;
  const s = current.stroke;
  const { name, ...rest } = s;
  provider.sendLive({ k: 's', ...rest, name, pts: s.pts ? s.pts.slice() : undefined });
  liveSentUpTo = s.pts ? s.pts.length : 0;
}

function scheduleLiveSend() {
  if (liveSendTimer) return;
  // Пачка точек раз в ~30 мс: глазу это «вживую», а сообщений в разы меньше.
  liveSendTimer = setTimeout(flushLive, 30);
}

function flushLive() {
  clearTimeout(liveSendTimer);
  liveSendTimer = 0;
  if (privateMode || !provider || !current || (current.kind !== 'ink' && current.kind !== 'shape')) return;
  const s = current.stroke;
  if (current.resend) {
    // Выпрямленную линию и фигуру отправляем целиком заново: у соседей она заменит прежнюю.
    current.resend = false;
    sendLiveStart();
    return;
  }
  if (s.pts && s.pts.length > liveSentUpTo) {
    provider.sendLive({ k: 'p', id: s.id, pts: s.pts.slice(liveSentUpTo) });
    liveSentUpTo = s.pts.length;
  }
}

function onRemoteLive(msg) {
  if (msg.k === 'l') {
    laserAdd(msg.id, msg.page, msg.pts, false);
    return;
  }
  if (msg.k === 's') {
    remoteLive.set(msg.id, { ...msg, seen: Date.now() });
  } else if (msg.k === 'p') {
    const s = remoteLive.get(msg.id);
    if (s && s.pts) {
      s.pts.push(...msg.pts);
      s.seen = Date.now();
    }
  } else if (msg.k === 'e') {
    // Не убираем сразу: законченная линия придёт через документ и заменит живую.
    const s = remoteLive.get(msg.id);
    if (s) s.ended = Date.now();
  }
  liveDirty = true;
}

setInterval(() => {
  const now = Date.now();
  for (const [id, s] of remoteLive) {
    if (now - s.seen > 10000 || (s.ended && now - s.ended > 3000)) remoteLive.delete(id);
  }
}, 1000);

function sendCursor(w) {
  const now = performance.now();
  if (w && now - lastCursorSent < 80) return;
  lastCursorSent = now;
  const at = w ? locate(w.x, w.y) : null;
  awareness.setLocalStateField('cursor', at ? { page: at.page, x: Math.round(at.x), y: Math.round(at.y) } : null);
}

// ---------- Реакция на изменения документа ----------

// Точка помнит начало своих осей (ox, oy). Сдвинули, растянули или стёрли оси —
// точки на них тут же перепривязываются к осям, внутри которых теперь стоят,
// или теряют проекции, если осей под ними больше нет. Правка идёт тем же
// «отменить», что и сдвиг осей.
function relinkPoints(d, ev, tr) {
  if (tr.origin !== LOCAL) return;
  const map = strokesOf(d);
  const old = [];
  for (const [, change] of ev.changes.keys) {
    const o = change.oldValue;
    if ((change.action === 'update' || change.action === 'delete') && o && o.kind === 'shape' && o.shape === 'axes') {
      old.push({ page: o.page, ox: Math.min(o.x0, o.x1), oy: Math.max(o.y0, o.y1) });
    }
  }
  if (!old.length) return;
  const fixed = [];
  for (const it of map.values()) {
    if (kindOf(it) !== 'pt' || it.ox === undefined) continue;
    if (!old.some((o) => o.page === it.page && Math.abs(o.ox - it.ox) < 0.05 && Math.abs(o.oy - it.oy) < 0.05)) continue;
    const ax = axesAt([...map.values()].filter((x) => x.page === it.page), it.x, it.y);
    if (ax && ax.ox === it.ox && ax.oy === it.oy) continue;
    fixed.push(hang(it, ax));
  }
  if (fixed.length) replaceItems(d, [], fixed, LOCAL);
}

// Подписки доски. Открытых досок в памяти бывает несколько, рисует только текущая.
function watchBoard(b) {
  const strokes = (d) => (ev, tr) => {
    relinkPoints(d, ev, tr);
    if (b !== board) return;
    docVer++;
    for (const [id, change] of ev.changes.keys) {
      if (change.action !== 'add') pathCache.delete(id);
      else remoteLive.delete(id);
      if (d === b.doc && !tr.local && change.action === 'add' && provider?.synced) {
        const it = strokesOf(d).get(id);
        if (wrote(it)) inkSeen.set(it.page, Date.now());
      }
    }
    if (d === b.doc) {
      announceChange();
      scheduleGrid();
    }
    if (selection) {
      // Открытая карточка может лежать и в другом слое.
      for (const id of [...selection.ids]) if (!strokesOf(doc).has(id) && !strokesOf(privDoc).has(id)) selection.ids.delete(id);
      if (!selection.ids.size) clearSelection();
    }
    redraw();
  };
  strokesOf(b.doc).observe(strokes(b.doc));
  strokesOf(b.priv).observe(strokes(b.priv));
  pagesOf(b.doc).observe(() => {
    if (b !== board) return;
    redraw();
    renderToolbar();
  });
  pageMetaOf(b.doc).observe(() => {
    if (b !== board) return;
    redraw();
    scheduleGrid();
    checkClassRound();
  });
  b.awareness.on('change', () => b === board && peopleChanged());
  for (const u of [b.sharedUndo, b.privUndo]) {
    u.on('stack-item-added', renderHistory);
    u.on('stack-item-popped', renderHistory);
  }
}

function peopleChanged() {
  liveDirty = true;
  // Кто-то позвал всех к себе — начинаем следовать (кроме самого зовущего).
  for (const [id, st] of awareness.getStates()) {
    if (id === doc.clientID || !st.summon) continue;
    if (lastSummon.get(id) !== st.summon) {
      const firstSeen = !lastSummon.has(id);
      lastSummon.set(id, st.summon);
      if (!firstSeen || Date.now() - st.summon < 15000) follow(id);
    }
  }
  if (following != null) applyFollow();
  checkClassRound();
  renderPeople();
}

// ---------- Панель инструментов ----------

const bar = document.getElementById('bar');
const optionsBar = document.getElementById('options');
// Телефон и узкое окно: инструменты уезжают вниз отдельной строкой.
const toolbox = document.getElementById('tools');
const flags = document.getElementById('flags');
const NARROW = window.matchMedia('(max-width: 700px)');
NARROW.addEventListener('change', () => { closePopover(); renderToolbar(); });
let popover = null;

function el(tag, cls, html) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html != null) e.innerHTML = html;
  return e;
}

function button(parent, label, title, active, onClick, extra) {
  const b = el('button', null, label);
  b.type = 'button';
  b.title = title.split(/[:;—]/)[0]; // подсказка при наведении короткая, полное имя — для чтения вслух
  b.setAttribute('aria-label', title);
  if (active) b.classList.add('on');
  b.setAttribute('aria-pressed', active ? 'true' : 'false');
  if (extra) extra(b);
  b.addEventListener('click', onClick);
  parent.appendChild(b);
  return b;
}

function group(parent, cls) {
  const g = el('div', `group ${cls || ''}`);
  parent.appendChild(g);
  return g;
}

const ASK_HERE = !EMBED || EMBED_ASK;
// Инструмент: полное название, клавиша, короткая подпись.
const TOOLS = {
  pen: ['Ручка', 'P', 'Ручка'],
  pencil: ['Карандаш', 'N', 'Карандаш'],
  marker: ['Маркер', 'M', 'Маркер'],
  eraser: ['Ластик', 'E', 'Ластик'],
  lasso: ['Выделение: нажать на объект или обвести рамкой; тащить, копировать', 'V', 'Выделение'],
  shape: ['Фигуры', 'S', 'Фигуры'],
  axes: ['Оси координат: тяните от начала координат', 'A', 'Оси'],
  point: ['Точка на графике: проекции на оси, липнет к пересечениям', 'O', 'Точка'],
  area: ['Заливка площади: излишки, потери', 'F', 'Площадь'],
  text: ['Текст', 'T', 'Текст'],
  hand: ['Двигать лист', 'H', 'Рука'],
  laser: ['Лазерная указка', 'K', 'Указка'],
};
// Инструменты графика (оси, точка, площадь) живут за одной кнопкой, выбор между
// ними — первым в строке настроек. Кнопка показывает последний выбранный.
// Порядок как в iDroo: выделение, рука, ластик, перо, фигуры, текст, график.
const FAMILIES = [['lasso'], ['hand'], ['eraser'], ['pen'], ['pencil'], ['marker'], ['shape'], ['text'], ['axes', 'point', 'area'], ['laser']];
const familyLast = new Map(FAMILIES.map((f) => [f[0], f[0]]));
const familyOf = (kind) => FAMILIES.find((f) => f.includes(kind));

function toolButton(parent, kind, label) {
  const [title, key] = TOOLS[kind];
  return button(parent, label, `${title} (${key})`, settings.kind === kind, () => setTool(kind), (b) => {
    b.title = `${TOOLS[kind][2]} (${key})`;
    b.setAttribute('aria-label', title);
  });
}

function familyRow(kind) {
  const fam = familyOf(kind);
  if (!fam || fam.length < 2) return;
  const g = group(optionsBar, 'seg');
  for (const k of fam) toolButton(g, k, `${ICON[k]}<span class="txt2">${TOOLS[k][2]}</span>`);
}

const ASK_TITLE = 'Синий ящик: обвести и спросить помощника';
const MORE_TITLE = 'Ещё: картинки, страницы, PDF, урок';
const ONLINE_LESSON = !LOCAL_ONLY && !EMBED;

// «Ещё»: всё, что нужно не каждую минуту. Пункт со своим меню открывает его на
// том же месте.
function moreMenu(box) {
  const item = (col, icon, text, title, onClick, note = '') => button(col, `${ICON[icon]}<span class="txt2">${text}</span>${note ? `<span class="muted">${note}</span>` : ''}`, title, false, () => {
    closePopover();
    onClick();
  });
  const submenu = (fill) => () => togglePopover(bar.querySelector('.morebtn'), fill);
  const sheet = el('div', 'pop-col');
  if (ONLINE_LESSON && NARROW.matches) item(sheet, 'link', 'Поделиться доской', 'Скопировать ссылку на эту доску', shareBoard);
  item(sheet, 'image', 'Картинка или PDF', 'Вставить картинку или PDF', () => fileInput.click());
  if (onField()) item(sheet, 'page', 'Фон доски…', 'Фон доски, очистить', submenu(pageMenu));
  else {
    item(sheet, 'plus', 'Новая страница', 'Новая страница', () => newPageAfter(currentPage()));
    item(sheet, 'page', 'Фон и страница…', 'Страница: фон, добавить, очистить', submenu(pageMenu), `${pageList(doc).length}`);
  }
  item(sheet, 'download', 'Скачать доску в PDF', 'Скачать всю доску в PDF', () => {
    exportPdf().catch((err) => toast(`PDF не получился: ${err.message}`, 5000));
  });
  const stylus = stylusOnly || stylusSeen;
  item(sheet, stylus ? 'finger' : 'stylus', stylus ? 'Рисовать и пальцем' : 'Рисовать только стилусом',
    'Переключить: рисует ли палец. Со стилусом палец двигает лист', () => {
      stylusOnly = !stylus;
      stylusSeen = false;
      store.set('weco-board-stylus', stylusOnly ? '1' : '0');
      toast(stylusOnly ? 'Рисует только стилус' : 'Рисует и палец', 1500);
    });
  box.appendChild(sheet);
  if (EMBED) return;
  box.appendChild(el('div', 'pop-title', 'Урок'));
  const lesson = el('div', 'pop-col');
  item(lesson, 'flag', 'Итог урока', 'Итог урока: конспект и домашка', openSummary);
  if (ONLINE_LESSON) {
    item(lesson, 'eyeoff', 'Мои пометки…', 'Мои пометки: видны только мне', submenu(privMenu));
    if (!recorder) item(lesson, 'rec', 'Запись урока…', 'Запись урока: старт или прошлые записи', submenu(recMenu));
    item(lesson, 'grid', 'Лист каждому ученику…', 'Режим класса: лист каждому ученику', submenu(classMenu));
    item(lesson, 'summon', 'Позвать всех ко мне', 'Позвать всех к своему листу: их экран будет следовать за вашим', summonAll);
  }
  box.appendChild(lesson);
}

// Шапка. Правило: её состав не зависит от того, что происходит на доске, поэтому
// она не едет и не листается. «Отменить» всегда первая слева. Идущая запись, личный
// слой и потерянная связь показываются на поле (#flags), а не в шапке.
function renderToolbar() {
  bar.innerHTML = '';
  toolbox.innerHTML = '';
  group(bar, 'hist').id = 'hist';
  renderHistory();
  if (shelf) {
    // «Мои доски»: название текущей доски, открывает полку.
    const b = button(group(bar, 'shelfg'), `${ICON.shelf}<span class="bname"></span>`, 'Мои доски: папки и доски', false, openShelf);
    b.classList.add('shelfbtn');
    b.querySelector('.bname').textContent = Shelf.findBoard(shelf, room)?.name || 'Мои доски';
  }
  const tools = group(NARROW.matches ? toolbox : bar, 'tools');
  for (const fam of FAMILIES) {
    if (fam.includes(settings.kind)) familyLast.set(fam[0], settings.kind);
    const k = familyLast.get(fam[0]);
    toolButton(tools, k, ICON[k]);
  }

  const insert = group(bar, 'insert');
  // Задачи каталога ищутся на сайте; в одиночном файле до каталога не
  // достучаться — кнопка есть, но объясняет, где поиск работает.
  const findBtn = button(insert, `${ICON.find}<span class="txt">Найти задачу</span><span class="txts">Задача</span>`, 'Найти задачу в каталоге и положить условие на лист', false, (ev) => {
    togglePopover(ev.currentTarget, LOCAL_ONLY ? problemSearchOffline : problemSearch);
  });
  findBtn.classList.add('findbtn');
  if (ASK_HERE) {
    const ask = button(insert, `${ICON.ask}<span class="txt">Спросить ИИ</span><span class="txts">ИИ</span>`, 'Синий ящик: обвести и спросить помощника (B)', settings.kind === 'ask', () => (LOCAL_ONLY ? toast('Помощник работает в доске на сайте', 2500) : setTool('ask')), (b) => {
      b.setAttribute('aria-label', ASK_TITLE);
    });
    ask.classList.add('askbtn');
  }

  const right = group(bar, 'right');
  if (ONLINE_LESSON && !NARROW.matches) button(right, ICON.link, 'Скопировать ссылку на эту доску', false, shareBoard).classList.add('sharebtn');
  right.appendChild(Object.assign(el('span'), { id: 'people' }));
  button(right, ICON.more, MORE_TITLE, false, (ev) => togglePopover(ev.currentTarget, moreMenu)).classList.add('morebtn');

  renderFlags();
  renderPeople();
  renderOptions();
}

async function shareBoard() {
  try {
    await navigator.clipboard.writeText(location.href);
    toast('Ссылка скопирована', 2000);
  } catch {
    prompt('Ссылка на доску:', location.href);
  }
}

// То, что идёт прямо сейчас, видно всегда: иначе о записи или личном слое забудут.
function renderFlags() {
  flags.innerHTML = '';
  if (recorder) {
    button(flags, `${ICON.rec}<span class="rectime">${fmtTime(recorder.startedAt ? Date.now() - recorder.startedAt : 0)}</span>`, 'Остановить запись урока', true, () => stopRecording()).classList.add('recbtn');
  }
  if (privateMode || !showPrivate) {
    const priv = button(flags, `${ICON.eyeoff}<span>${privateMode ? 'Пишу для себя' : 'Пометки скрыты'}</span>`,
      'Мои пометки: видны только мне', privateMode, (ev) => togglePopover(ev.currentTarget, privMenu));
    priv.classList.add('privbtn');
    if (!showPrivate) priv.classList.add('off');
  }
  flags.appendChild(Object.assign(el('span'), { id: 'status' }));
  updateStatus();
}

function renderHistory() {
  const hist = document.getElementById('hist');
  if (!hist) return;
  hist.innerHTML = '';
  const u = button(hist, ICON.undo, 'Отменить своё (Ctrl+Z)', false, () => stepBack());
  u.disabled = undo.undoStack.length === 0;
  const r = button(hist, ICON.redo, 'Вернуть (Ctrl+Shift+Z)', false, () => stepBack(true));
  r.disabled = undo.redoStack.length === 0;
}

// На телефоне набор (цвета, толщины, заготовки) сворачивается в одну кнопку с
// текущим значением: строка настроек остаётся одной строкой.
function folded(parent, label, title, fill, { many = false } = {}) {
  if (!NARROW.matches || parent !== optionsBar) return false;
  button(group(parent, 'fold'), `${label}<i class="caret"></i>`, title, false, (ev) => togglePopover(ev.currentTarget, (box) => {
    fill(box);
    // Выбрал — меню закрылось. Где отмечают несколько пунктов (many), остаётся.
    if (many) box.addEventListener('click', (e) => e.target.closest('button')?.classList.toggle('on'));
    else box.addEventListener('click', (e) => { if (e.target.closest('button')) closePopover(); });
  }));
  return true;
}

function colorRow(parent, palette, t) {
  if (folded(parent, `<span class="cdot" style="--c:${t.color}"></span>`, 'Цвет', (box) => colorRow(box, palette, t))) return;
  const g = group(parent);
  for (const c of palette) {
    button(g, '', `Цвет ${c}`, t.color === c, () => setOpt({ color: c }), (b) => {
      b.classList.add('swatch');
      b.style.setProperty('--c', c);
    });
  }
  // Свой цвет.
  const custom = !palette.includes(t.color);
  const lab = el('label', `swatch custom${custom ? ' on' : ''}`);
  lab.title = 'Свой цвет';
  lab.style.setProperty('--c', custom ? t.color : 'conic-gradient(red, yellow, lime, aqua, blue, magenta, red)');
  const inp = el('input');
  inp.type = 'color';
  inp.value = /^#[0-9a-f]{6}$/i.test(t.color) ? t.color : '#000000';
  inp.setAttribute('aria-label', 'Свой цвет');
  inp.addEventListener('change', () => setOpt({ color: inp.value }));
  lab.appendChild(inp);
  g.appendChild(lab);
}

function sizeRow(parent, sizes, t, label = 'Толщина') {
  const now = Math.max(0, sizes.indexOf(t.size));
  if (folded(parent, `<span class="dot" style="--s:${Math.round(4 + (now * 16) / Math.max(1, sizes.length - 1))}px"></span>`, label, (box) => sizeRow(box, sizes, t, label))) return;
  const g = group(parent);
  sizes.forEach((sz, i) => {
    const px = Math.round(4 + (i * 16) / Math.max(1, sizes.length - 1));
    button(g, `<span class="dot" style="--s:${px}px"></span>`, `${label} ${i + 1}`, t.size === sz, () => setOpt({ size: sz }));
  });
}

function renderOptions() {
  optionsBar.innerHTML = '';
  queueMicrotask(() => { optionsBar.hidden = !optionsBar.firstChild; });
  const k = settings.kind;
  const t = tool();
  familyRow(k);
  if (k === 'pen' || k === 'pencil') {
    colorRow(optionsBar, INK, t);
    sizeRow(optionsBar, SIZES[k], t);
    if (k === 'pen') {
      const g = group(optionsBar);
      button(g, `${ICON.even}<span class="txt">Ровная</span>`, 'Ровная линия без нажима — для формул', t.even, () => setOpt({ even: !t.even }));
    }
  } else if (k === 'marker') {
    colorRow(optionsBar, HIGHLIGHT, t);
    sizeRow(optionsBar, SIZES.marker, t);
  } else if (k === 'eraser') {
    const m = group(optionsBar, 'seg');
    button(m, '<span class="txt2">Часть</span>', 'Ластик стирает только то, по чему прошёл', t.mode === 'part', () => setOpt({ mode: 'part' }));
    button(m, '<span class="txt2">Целиком</span>', 'Ластик стирает линию целиком', t.mode === 'stroke', () => setOpt({ mode: 'stroke' }));
    const sizes = group(optionsBar);
    SIZES.eraser.forEach((sz, i) => {
      button(sizes, `<span class="ring" style="--s:${8 + i * 7}px"></span>`, `Размер ластика ${i + 1}`, t.size === sz, () => setOpt({ size: sz }));
    });
    const kinds = (box) => {
      const f = group(box, 'chips');
      for (const [key, title, short = title] of ERASE_KINDS) {
        button(f, `<span class="txt2">${short}</span>`, `Ластик стирает: ${title}`, t.filter[key], () => {
          setOpt({ filter: { ...t.filter, [key]: !t.filter[key] } });
        }, (b) => b.classList.add('chip-btn'));
      }
    };
    if (!folded(optionsBar, '<span class="txt2">Что стирать</span>', 'Что стирает ластик', kinds, { many: true })) kinds(optionsBar);
  } else if (k === 'shape') {
    const shapes = (box) => {
      const g = group(box);
      for (const [s, title] of SHAPES) button(g, ICON[`sh_${s}`], title, t.shape === s, () => setOpt({ shape: s }));
    };
    if (!folded(optionsBar, ICON[`sh_${t.shape}`], 'Фигура', shapes)) shapes(optionsBar);
    const d = group(optionsBar);
    button(d, `${ICON.dash}<span class="txt">Пунктир</span>`, 'Пунктирная линия', t.dash, () => setOpt({ dash: !t.dash }));
    colorRow(optionsBar, INK, t);
    sizeRow(optionsBar, SIZES.shape, t);
  } else if (k === 'axes') {
    const templates = (box) => {
      const g = group(box, 'chips');
      for (const [id, text, title] of AXES_TEMPLATES) {
        button(g, `<span class="txt2">${text}</span>`, `Положить на доску: ${title}`, false, () => insertTemplate(id), (b) => b.classList.add('chip-btn'));
      }
    };
    if (!folded(optionsBar, '<span class="txt2">Готовые</span>', 'Готовые оси', templates)) templates(optionsBar);
    colorRow(optionsBar, INK, t);
    sizeRow(optionsBar, SIZES.axes, t);
    optionsBar.lastChild.classList.add('wide-only');
  } else if (k === 'text') {
    colorRow(optionsBar, INK, t);
    sizeRow(optionsBar, SIZES.text, t, 'Размер текста');
    symbolsRow();
  } else if (k === 'point') {
    colorRow(optionsBar, INK, t);
    pointLabelsRow();
  } else if (k === 'area') {
    areaOptions(t);
  }
}

// Заготовка — обычные линии и подписи. Ложится выделенной: её сразу двигают и
// растягивают за угол.
function insertTemplate(id) {
  const page = pageToWrite();
  if (!page) return;
  const v = viewRect();
  let at;
  if (onField()) at = freePlace(TEMPLATE_W, TEMPLATE_H);
  else {
    const own = paintOrder().filter((it) => it.page === page).map(boxOf);
    const y = Math.max(16, v.y + 24 / cam.z - pageTop(pageIndex(page)));
    at = findSpot(own, { x: 48, y, w: TEMPLATE_W, h: TEMPLATE_H });
    if (at.y + TEMPLATE_H > PAGE_H) at.y = Math.min(y, PAGE_H - TEMPLATE_H);
  }
  const t = nextT(layer());
  const items = axesTemplate(id, settings.axes).map((it, i) => ({ ...transformItem(it, at.x, at.y), id: newStrokeId(doc), page, t: t + i }));
  undo.stopCapturing();
  replaceItems(layer(), [], items, LOCAL);
  setTool('lasso');
  selection = { page, ids: new Set(items.map((it) => it.id)) };
  if (onField()) reveal({ ...at, w: TEMPLATE_W, h: TEMPLATE_H });
  renderOptions();
  redraw();
}

function newPageAfter(page) {
  if (!page) return;
  const meta = pageMeta(doc, page);
  sharedUndo.stopCapturing();
  scrollToPage(addPage(doc, LOCAL, { bg: meta.img ? 'grid' : meta.bg || 'grid' }, pageIndex(page) + 1));
}

function pageMenu(box) {
  const page = currentPage();
  if (!page) return;
  const meta = pageMeta(doc, page);
  const field = onField();
  const mainField = field && page === FIRST_PAGE;
  box.appendChild(Object.assign(el('div', 'pop-title'), {
    textContent: mainField ? 'Фон доски' : field ? `Лист: ${meta.ownerName || 'ученик'}` : `Страница ${pageIndex(page) + 1} из ${pageList(doc).length}`,
  }));
  if (!meta.img) {
    const bgs = el('div', 'pop-row');
    for (const [bg, title] of [['grid', 'Клетка'], ['lines', 'Линейка'], ['dots', 'Точки'], ['blank', 'Чистый']]) {
      button(bgs, `<span class="txt2">${title}</span>`, `Фон: ${title}`, (meta.bg || 'grid') === bg, () => {
        closePopover();
        if (!writable(page)) return;
        sharedUndo.stopCapturing();
        setPageMeta(doc, page, { bg }, LOCAL);
      });
    }
    box.appendChild(bgs);
  }
  const acts = el('div', 'pop-col');
  const frozen = frozenForMe(page);
  if (!field) button(acts, `${ICON.plus}<span class="txt2">Новая страница после этой</span>`, 'Новая страница после этой', false, () => {
    closePopover();
    newPageAfter(page);
  });
  // «Для себя» стирает только своё: общий лист отсюда не трогаем.
  const wipe = button(acts, `${ICON.eraser}<span class="txt2">${privateMode ? 'Стереть мои пометки здесь' : mainField ? 'Стереть всё с доски' : 'Очистить страницу'}</span>`, 'Очистить страницу', false, () => {
    closePopover();
    if (!writable(page)) return;
    undo.stopCapturing();
    clearPage(layer(), page, LOCAL);
    undo.stopCapturing();
    toast(privateMode ? 'Мои пометки здесь стёрты' : mainField ? 'Доска очищена' : 'Страница очищена', 2000);
  });
  wipe.disabled = frozen;
  if (mainField) {
    box.appendChild(acts);
    return;
  }
  const del = button(acts, `${ICON.trash}<span class="txt2">Удалить страницу</span>`, 'Удалить страницу', false, () => {
    closePopover();
    if (!writable(page)) return;
    sharedUndo.stopCapturing();
    deletePage(page);
    toast('Страница удалена', 2000);
  });
  del.disabled = pageList(doc).length <= 1 || privateMode || frozen;
  box.appendChild(acts);
}

function deletePage(page) {
  const ids = [];
  for (const [id, it] of strokesOf(doc)) if (it.page === page) ids.push(id);
  doc.transact(() => {
    const arr = pagesOf(doc);
    for (let i = arr.length - 1; i >= 0; i--) if (arr.get(i) === page) arr.delete(i, 1);
    const map = strokesOf(doc);
    for (const id of ids) map.delete(id);
  }, LOCAL);
  clampCam();
  redraw();
}

// ---------- «Мои доски»: полка с папками ----------
// Полка поверх доски: папки и доски карточками. Список — в shelf.js (пока в
// браузере). Имя комнаты — ключ доступа: на экран его не выводим.

let shelfEl = null;
let shelfFolder = null; // открытая папка; null — «Все доски»
let shelfMenu = ''; // какая карточка показывает меню: 'b:<комната>' или 'f:<папка>'
let shelfEdit = ''; // какое название сейчас правится

// Другая вкладка поменяла список.
window.addEventListener('storage', (e) => {
  if (!shelf || e.key !== Shelf.SHELF_KEY) return;
  Object.assign(shelf, Shelf.loadShelf(shelfStore));
  if (shelfEl && !shelfEl.hidden && !shelfEdit) renderShelf();
  renderToolbar();
});

let forgotten = null; // текущую доску убрали из списка: до нового захода не возвращаем
function openShelf() {
  changeShelf(() => room === forgotten || Shelf.touchBoard(shelf, room));
  shelfFolder = Shelf.findBoard(shelf, room)?.folder || null;
  shelfMenu = shelfEdit = '';
  if (!shelfEl) {
    shelfEl = el('div', 'shelf');
    shelfEl.setAttribute('role', 'dialog');
    shelfEl.setAttribute('aria-modal', 'true');
    shelfEl.setAttribute('aria-label', 'Мои доски');
    // Буквы в полях названий не должны переключать инструменты доски.
    shelfEl.addEventListener('keydown', (ev) => {
      ev.stopPropagation();
      if (ev.key === 'Escape') {
        if (shelfEdit || shelfMenu) {
          shelfEdit = shelfMenu = '';
          renderShelf();
        } else closeShelf(true);
      }
    });
    shelfEl.tabIndex = -1;
    // Меню «⋯» закрывается (а правка названия сохраняется) нажатием мимо. Это же
    // нажатие больше ничего не делает на карточках и на фоне: иначе, закрывая
    // меню, человек открыл бы чужую доску.
    let swallow = false;
    shelfEl.addEventListener('pointerdown', (ev) => {
      const aside = ev.target === shelfEl || !!ev.target.closest('.shelf-card');
      swallow = false;
      if (ev.target.closest('.shelf-menu, .shelf-more, .shelf-input')) return;
      if (shelfMenu) {
        shelfMenu = '';
        shelfEl.querySelector('.shelf-menu')?.remove();
        shelfEl.querySelector('.shelf-more[aria-expanded="true"]')?.setAttribute('aria-expanded', 'false');
        swallow = aside;
      } else if (/^[bf]:/.test(shelfEdit)) swallow = aside;
      else if (ev.target === shelfEl) closeShelf();
    });
    shelfEl.addEventListener('click', (ev) => {
      if (!swallow) return;
      swallow = false;
      ev.stopPropagation();
    }, true);
    document.body.appendChild(shelfEl);
  }
  shelfEl.hidden = false;
  behindShelf(true);
  renderShelf();
  shelfEl.focus(); // Tab идёт по кнопкам полки, а не по доске под ней
}

// Пока полка открыта, доска под ней недоступна и с клавиатуры.
function behindShelf(on) {
  for (const node of document.body.children) if (node !== shelfEl && node !== toastEl) node.inert = on;
}

function closeShelf(back = false) {
  if (shelfEl && !shelfEl.hidden) {
    shelfEl.hidden = true;
    behindShelf(false);
  }
  renderToolbar();
  if (back === true) bar.querySelector('.shelfbtn')?.focus();
}

function openBoard(r) {
  if (r === room) {
    closeShelf();
    return;
  }
  switchBoard(r);
  toast(`Открыта доска «${Shelf.findBoard(shelf, r).name}»`, 2000);
}

// Бросить начатое пером, ничего не записав.
function dropCurrent() {
  if (!current) return;
  clearTimeout(current.hold?.timer);
  if (current.kind === 'laser') finishEcon(current, true);
  if (current.stroke && !privateMode) provider?.sendLive({ k: 'e', id: current.stroke.id });
  current = null;
  predicted = [];
}

// Переключить доску на месте. push — добавить шаг в историю браузера («назад»
// вернёт прежнюю доску), fresh — доску только что создали.
function switchBoard(r, { push = true, fresh = false } = {}) {
  // Незаконченное на прежней доске: дописать или бросить.
  commitEditor();
  if (areaDraft) commitArea();
  if (recorder) stopRecording();
  dropCurrent();
  closeAsk();
  clearSelection();
  closePopover();
  closeClassGrid();
  if (privateMode) setPrivate(false);
  predicted = [];
  touches.clear();
  liveCanvas.classList.remove('panning');
  gesture = taps = hover = lastPtId = snapCache = following = null;
  pathCache.clear();
  thinCache.clear();
  drawn = null;
  remoteLive.clear();
  laserTrails.clear();
  lastSummon = new Map();
  docVer++;

  saveCam();
  board.cam = { ...cam };
  backCam = null;
  awareness.setLocalState(null); // остальные видят, что мы ушли
  provider?.destroy();
  useBoard(loadBoard(r), fresh);

  changeShelf(() => Shelf.touchBoard(shelf, r));
  // Остальное в адресе (задача, встраивание) к другой доске не относится.
  const next = new URLSearchParams();
  if (params.get('local') === '1') next.set('local', '1');
  next.set('b', r);
  try {
    if (push) history.pushState(null, '', `${location.pathname}?${next}`);
  } catch {
    /* адрес менять нельзя (файл, встроенное окно) — доска всё равно открыта */
  }
  if (board.cam) Object.assign(cam, board.cam);
  else {
    fitWidth();
    openView(board);
  }
  cameraMoved();
  closeShelf();
}
if (shelf) {
  window.addEventListener('popstate', () => {
    const r = new URLSearchParams(location.search).get('b');
    if (r && ROOM_RE.test(r) && r !== room) switchBoard(r, { push: false });
  });
}

function createBoard(name) {
  const r = randomId(10);
  const b = changeShelf(() => {
    Shelf.touchBoard(shelf, r);
    Shelf.renameBoard(shelf, r, name);
    Shelf.moveBoard(shelf, r, shelfFolder);
    return Shelf.findBoard(shelf, r);
  });
  switchBoard(r, { fresh: true });
  toast(`Доска «${b.name}» создана`, 2000);
}

// Новая доска начинается с названия: видно, что именно создаёшь и куда.
function newBoardForm(parent, folder) {
  // Не <form>: встроенные окна просмотра отправку форм запрещают.
  const form = el('div', 'shelf-new');
  form.setAttribute('role', 'group');
  form.setAttribute('aria-label', 'Новая доска');
  const label = el('label');
  label.textContent = folder ? `Название новой доски в папке «${folder.name}»` : 'Название новой доски';
  const inp = el('input', 'shelf-input');
  inp.maxLength = 80;
  inp.value = Shelf.freeName(shelf);
  label.appendChild(inp);
  form.appendChild(label);
  shelfButton(form, 'shelf-primary', 'Создать и открыть', '', () => createBoard(inp.value));
  shelfButton(form, 'shelf-secondary', 'Отмена', '', () => {
    shelfEdit = '';
    renderShelf();
  });
  inp.addEventListener('keydown', (ev) => ev.key === 'Enter' && createBoard(inp.value));
  parent.appendChild(form);
  setTimeout(() => {
    inp.focus();
    inp.select();
  }, 0);
}

function newFolder() {
  const f = changeShelf(() => {
    const n = shelf.folders.length + 1;
    return Shelf.addFolder(shelf, n === 1 ? 'Новая папка' : `Новая папка ${n}`, `f${randomId(8)}`);
  });
  shelfEdit = `f:${f.id}`;
  renderShelf();
}

function shelfButton(parent, cls, text, title, onClick) {
  const b = el('button', cls);
  b.type = 'button';
  b.textContent = text;
  if (title) b.title = title;
  b.addEventListener('click', (ev) => {
    ev.stopPropagation();
    onClick(ev);
  });
  parent.appendChild(b);
  return b;
}

// Название карточки: текст или поле правки.
function shelfName(card, key, current, save) {
  const name = current();
  if (shelfEdit !== key) {
    card.appendChild(Object.assign(el('div', 'shelf-name'), { textContent: name }));
    return;
  }
  const inp = el('input', 'shelf-input');
  inp.value = name;
  inp.maxLength = 80;
  inp.setAttribute('aria-label', 'Название');
  let done = false;
  const commit = () => {
    if (done) return;
    done = true;
    changeShelf(() => save(inp.value));
    if (shelfEdit === key) shelfEdit = '';
    // Поле меняем на текст на месте: перерисовка всей полки посреди нажатия
    // съела бы нажатие на соседнюю кнопку.
    inp.replaceWith(Object.assign(el('div', 'shelf-name'), { textContent: current() }));
  };
  inp.addEventListener('keydown', (ev) => ev.key === 'Enter' && commit());
  inp.addEventListener('blur', commit);
  inp.addEventListener('click', (ev) => ev.stopPropagation());
  card.appendChild(inp);
  setTimeout(() => {
    inp.focus();
    inp.select();
  }, 0);
}

function shelfMenuBox(card, key, fill) {
  shelfButton(card, 'shelf-more', '⋯', 'Действия', () => {
    shelfMenu = shelfMenu === key ? '' : key;
    renderShelf();
  }).setAttribute('aria-expanded', shelfMenu === key ? 'true' : 'false');
  if (shelfMenu !== key) return;
  const m = el('div', 'shelf-menu');
  m.addEventListener('click', (ev) => ev.stopPropagation());
  fill(m);
  card.appendChild(m);
}

function renderShelf() {
  shelfEl.innerHTML = '';
  const panel = el('div', 'shelf-panel');
  shelfEl.appendChild(panel);
  const folder = shelf.folders.find((f) => f.id === shelfFolder) || null;
  if (!folder) shelfFolder = null;

  const head = el('div', 'shelf-head');
  if (folder) shelfButton(head, 'shelf-back', '← Все доски', '', () => {
    shelfFolder = null;
    shelfMenu = shelfEdit = '';
    renderShelf();
  });
  head.appendChild(Object.assign(el('h2', 'shelf-title'), { textContent: folder ? folder.name : 'Мои доски' }));
  shelfButton(head, 'shelf-close', '×', 'Закрыть', closeShelf).setAttribute('aria-label', 'Закрыть');
  panel.appendChild(head);

  const acts = el('div', 'shelf-acts');
  if (shelfEdit === 'new') newBoardForm(acts, folder);
  else {
    shelfButton(acts, 'shelf-primary', '+ Новая доска', folder ? `Новая доска в папке «${folder.name}»` : 'Новая доска', () => {
      shelfEdit = 'new';
      shelfMenu = '';
      renderShelf();
    });
    if (!folder) shelfButton(acts, 'shelf-secondary', '+ Новая папка', '', newFolder);
  }
  panel.appendChild(acts);
  panel.appendChild(Object.assign(el('p', 'shelf-note'), {
    textContent: 'Список хранится на этом устройстве. На другом устройстве доску откроет ссылка на неё.',
  }));

  const grid = el('div', 'shelf-grid');
  panel.appendChild(grid);
  if (!folder) {
    for (const f of shelf.folders) {
      const card = el('div', 'shelf-card folder');
      card.tabIndex = 0;
      card.setAttribute('role', 'button');
      const enter = () => {
        if (shelfEdit) return;
        shelfFolder = f.id;
        shelfMenu = '';
        renderShelf();
      };
      card.addEventListener('click', enter);
      card.addEventListener('keydown', (ev) => ev.target === card && ev.key === 'Enter' && enter());
      card.appendChild(el('div', 'shelf-ic', ICON.shelf));
      shelfName(card, `f:${f.id}`, () => shelf.folders.find((x) => x.id === f.id)?.name || f.name, (v) => Shelf.renameFolder(shelf, f.id, v));
      const n = Shelf.boardsIn(shelf, f.id).length;
      card.appendChild(Object.assign(el('div', 'shelf-meta'), { textContent: n ? `досок: ${n}` : 'пусто' }));
      shelfMenuBox(card, `f:${f.id}`, (m) => {
        shelfButton(m, '', 'Переименовать', '', () => {
          shelfEdit = `f:${f.id}`;
          shelfMenu = '';
          renderShelf();
        });
        shelfButton(m, 'warn', 'Убрать папку', 'Доски из неё останутся в «Все доски»', () => {
          changeShelf(() => Shelf.removeFolder(shelf, f.id));
          shelfMenu = '';
          renderShelf();
        });
        m.appendChild(Object.assign(el('div', 'shelf-hint'), { textContent: 'Доски из папки останутся в списке.' }));
      });
      grid.appendChild(card);
    }
  }
  const boards = Shelf.boardsIn(shelf, shelfFolder);
  for (const b of boards) {
    const card = el('div', `shelf-card board${b.room === room ? ' current' : ''}`);
    card.tabIndex = 0;
    card.setAttribute('role', 'button');
    const go = () => !shelfEdit && openBoard(b.room);
    card.addEventListener('click', go);
    card.addEventListener('keydown', (ev) => ev.target === card && ev.key === 'Enter' && go());
    shelfName(card, `b:${b.room}`, () => Shelf.findBoard(shelf, b.room)?.name || b.name, (v) => Shelf.renameBoard(shelf, b.room, v));
    card.appendChild(Object.assign(el('div', 'shelf-meta'), {
      textContent: b.room === room ? 'открыта сейчас' : `открывал ${Shelf.openedLabel(b.opened)}`,
    }));
    shelfMenuBox(card, `b:${b.room}`, (m) => {
      shelfButton(m, '', 'Переименовать', '', () => {
        shelfEdit = `b:${b.room}`;
        shelfMenu = '';
        renderShelf();
      });
      if (shelf.folders.length || b.folder) {
        m.appendChild(Object.assign(el('div', 'shelf-hint'), { textContent: 'Переложить в папку:' }));
        const targets = [...shelf.folders.map((f) => [f.id, f.name]), [null, 'Без папки']];
        for (const [id, name] of targets) {
          if ((b.folder || null) === id) continue;
          shelfButton(m, 'sub', name, '', () => {
            changeShelf(() => Shelf.moveBoard(shelf, b.room, id));
            shelfMenu = '';
            renderShelf();
          });
        }
      }
      shelfButton(m, 'warn', 'Убрать из списка', '', () => {
        changeShelf(() => Shelf.forgetBoard(shelf, b.room));
        if (b.room === room) forgotten = room;
        shelfMenu = '';
        renderShelf();
      });
      m.appendChild(Object.assign(el('div', 'shelf-hint'), { textContent: 'Сама доска не удаляется: по ссылке она откроется снова.' }));
    });
    grid.appendChild(card);
  }
  if (!grid.children.length) {
    grid.appendChild(Object.assign(el('p', 'shelf-empty'), { textContent: folder ? 'В папке пока нет досок.' : 'Досок пока нет.' }));
  }
  // Меню шире карточки: на телефоне у левого столбца оно уходило за край.
  const m = grid.querySelector('.shelf-menu');
  if (m) {
    const over = 8 - m.getBoundingClientRect().left;
    if (over > 0) m.style.right = `${6 - over}px`;
    m.scrollIntoView({ block: 'nearest' });
  }
}

function togglePopover(anchor, fill) {
  if (popover) {
    const same = popover.fill === fill && ownsPopover(anchor);
    closePopover();
    if (same) return;
  }
  const box = el('div', 'popover');
  fill(box);
  document.body.appendChild(box);
  const r = anchor.getBoundingClientRect();
  box.style.left = `${Math.max(4, Math.min(window.innerWidth - box.offsetWidth - 4, r.left))}px`;
  // Кнопка в нижней половине экрана (телефон): меню открывается вверх.
  if (r.top > window.innerHeight / 2) box.style.bottom = `${window.innerHeight - r.top + 6}px`;
  else box.style.top = `${r.bottom + 6}px`;
  popover = { box, fill, label: anchor.getAttribute('aria-label') };
}

// Панель перерисовывается целиком, поэтому кнопку меню узнаём по названию.
function ownsPopover(target) {
  return !!popover && target.closest?.('button, [role="button"]')?.getAttribute('aria-label') === popover.label;
}

// back — закрыли клавишей Esc: клавиатура возвращается на кнопку, что открыла меню.
function closePopover(back = false) {
  if (!popover) return;
  const { box, label } = popover;
  box.remove();
  popover = null;
  if (back === true) [...document.querySelectorAll('#bar button, #options button, #tools button')].find((b) => b.getAttribute('aria-label') === label)?.focus();
}
document.addEventListener('pointerdown', (e) => {
  if (popover && !popover.box.contains(e.target) && !ownsPopover(e.target)) closePopover();
});

// ---------- Масштаб: минус, проценты, плюс ----------

const ZOOMS = [0.05, 0.1, 0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4, 6];

// Меняем масштаб, середина экрана остаётся на месте.
function zoomCenter(z) {
  const cx = cam.x + viewW / cam.z / 2;
  const cy = cam.y + viewH / cam.z / 2;
  cam.z = clampZoom(z);
  cam.x = cx - viewW / cam.z / 2;
  cam.y = cy - viewH / cam.z / 2;
  clampCam();
  cameraMoved(true);
}

const zoomBox = el('div', 'zoomctl');
button(zoomBox, '−', 'Отдалить', false, () => zoomCenter([...ZOOMS].reverse().find((z) => z < cam.z - 0.005) || ZOOMS[0]));
const zoomNow = button(zoomBox, '100%', 'Масштаб 100 %', false, () => zoomCenter(1));
button(zoomBox, '+', 'Приблизить', false, () => zoomCenter(ZOOMS.find((z) => z > cam.z + 0.005) || ZOOMS.at(-1)));
stage.appendChild(zoomBox);

function updateZoom() {
  const text = cam.z < 0.01 ? '<1%' : `${Math.round(cam.z * 100)}%`;
  if (zoomNow.textContent !== text) zoomNow.textContent = text;
}

let beforeAsk = 'pen';
function setTool(kind) {
  if (editing) commitEditor();
  if (kind !== 'area' && areaDraft) commitArea();
  if (kind !== 'ask' && askBox && sideWin.hidden) closeAsk(); // обвели, но не спросили
  if (kind === 'ask' && settings.kind !== 'ask') beforeAsk = settings.kind;
  if (kind !== 'lasso') clearSelection();
  settings.kind = kind;
  saveSettings();
  liveCanvas.dataset.tool = kind;
  renderToolbar();
}

function setOpt(patch) {
  Object.assign(settings[settings.kind], patch);
  saveSettings();
  renderOptions();
}

function updateStatus() {
  const s = document.getElementById('status');
  if (!s) return;
  let cls;
  let text;
  if (LOCAL_ONLY) {
    cls = 'local';
    text = 'Только это устройство';
  } else if (provider?.connected) {
    cls = 'on';
    text = provider.rtt == null ? 'В сети' : `В сети, ${provider.rtt} мс`;
  } else {
    cls = 'off';
    text = 'Нет связи — всё сохранится';
  }
  // На узком экране остаётся только цветная точка, текст — в подсказке.
  s.className = `status ${cls}`;
  s.title = text;
  s.innerHTML = '<i class="sdot"></i><span class="stxt"></span>';
  s.querySelector('.stxt').textContent = text;
}

function renderPeople() {
  const box = document.getElementById('people');
  if (!box) return;
  box.innerHTML = '';
  for (const [id, state] of awareness.getStates()) {
    if (!state.user) continue;
    const mine = id === doc.clientID;
    const s = el('span', `person ${mine ? 'me' : 'other'}${following === id ? ' following' : ''}`);
    s.style.setProperty('--c', state.user.color);
    s.textContent = (state.user.name || '?').slice(0, 1).toUpperCase();
    s.title = mine ? `${state.user.name} (вы)` : state.user.name;
    if (mine) box.prepend(s);
    else box.appendChild(s);
  }
  // На планшете стоя и на телефоне виден один кружок с числом, список — по нажатию.
  box.dataset.count = box.children.length;
  box.classList.toggle('many', box.children.length > 1);
  if (box.onclick) return;
  box.setAttribute('role', 'button');
  box.setAttribute('aria-label', 'Кто на доске');
  box.tabIndex = 0;
  box.onclick = () => togglePopover(box, peopleMenu);
  box.onkeydown = (ev) => { if (ev.key === 'Enter') box.onclick(); };
}

function peopleMenu(box) {
  box.appendChild(el('div', 'pop-title', 'Кто на доске'));
  const list = el('div', 'pop-col');
  for (const [id, state] of awareness.getStates()) {
    if (!state.user) continue;
    const mine = id === doc.clientID;
    const on = following === id;
    const b = button(list, '<span class="person"></span><span class="txt2"></span><span class="muted"></span>',
      mine ? 'Подписать себя' : on ? 'Перестать следовать' : 'Следовать за экраном', on, () => {
        closePopover();
        if (!mine) return on ? stopFollowing() : follow(id);
        const name = prompt('Как вас подписать на доске?', me.name);
        if (!name?.trim()) return;
        me = { ...me, name: name.trim().slice(0, 30) };
        store.set('weco-board-me', JSON.stringify(me));
        awareness.setLocalStateField('user', me);
      });
    const [dot, name, note] = b.children;
    dot.style.setProperty('--c', state.user.color);
    dot.textContent = (state.user.name || '?').slice(0, 1).toUpperCase();
    name.textContent = state.user.name;
    note.textContent = mine ? 'это вы, подписать иначе' : on ? 'перестать следовать' : 'следовать за экраном';
  }
  box.appendChild(list);
}

let toastTimer = 0;
// Важное, что нельзя пропустить: висит, пока человек не нажмёт «Понятно».
let noticeEl = null;
function notice(text) {
  noticeEl?.remove();
  noticeEl = el('div', 'notice');
  noticeEl.setAttribute('role', 'alert');
  const p = el('p');
  p.textContent = text;
  const ok = el('button');
  ok.type = 'button';
  ok.textContent = 'Понятно';
  ok.addEventListener('click', () => {
    noticeEl?.remove();
    noticeEl = null;
  });
  noticeEl.append(p, ok);
  document.body.appendChild(noticeEl);
}

const toastEl = el('div', 'toast');
toastEl.setAttribute('role', 'status');
toastEl.hidden = true;
document.body.appendChild(toastEl);
function toast(text, ms = 0) {
  toastEl.textContent = text;
  toastEl.hidden = false;
  clearTimeout(toastTimer);
  if (ms) toastTimer = setTimeout(() => (toastEl.hidden = true), ms);
}

const KEYS = {
  ...(ASK_HERE ? { b: 'ask' } : {}),
  p: 'pen', n: 'pencil', m: 'marker', e: 'eraser', l: 'lasso', v: 'lasso', a: 'axes', s: 'shape', t: 'text', h: 'hand', o: 'point', f: 'area', k: 'laser',
};
document.addEventListener('keydown', (e) => {
  if (editing || e.target instanceof HTMLInputElement) return;
  if (shelfEl && !shelfEl.hidden) {
    if (e.key === 'Escape') closeShelf(true);
    return; // полка открыта — клавиши доски молчат
  }
  // В русской раскладке клавиша та же, а буква другая: берём место на клавиатуре.
  const typed = e.key.toLowerCase();
  const key = !/^[a-z]$/.test(typed) && /^Key[A-Z]$/.test(e.code) ? e.code.slice(3).toLowerCase() : typed;
  if ((e.ctrlKey || e.metaKey) && (key === 'z' || key === 'я')) {
    e.preventDefault();
    stepBack(e.shiftKey);
  } else if ((e.ctrlKey || e.metaKey) && (key === 'c' || key === 'с') && selection) {
    if (copySelection()) e.preventDefault();
  } else if ((e.ctrlKey || e.metaKey) && (key === 'v' || key === 'м') && takeClip()) {
    clearTimeout(pasteTimer);
    pasteTimer = setTimeout(() => {
      pasteTimer = 0;
      pasteClip();
    }, 80);
  } else if ((e.ctrlKey || e.metaKey) && (key === 'x' || key === 'ч') && selection) {
    if (copySelection()) {
      e.preventDefault();
      deleteSelection();
    }
  } else if ((e.ctrlKey || e.metaKey) && (key === 'd' || key === 'в') && selection) {
    e.preventDefault();
    duplicateSelection();
  } else if ((e.ctrlKey || e.metaKey) && (key === 'a' || key === 'ф')) {
    e.preventDefault();
    selectAll();
  } else if (selection && e.key.startsWith('Arrow')) {
    e.preventDefault();
    const st = e.shiftKey ? 10 : 1;
    const d = { ArrowLeft: [-st, 0], ArrowRight: [st, 0], ArrowUp: [0, -st], ArrowDown: [0, st] }[e.key];
    if (d) nudgeSelection(...d);
  } else if ((e.key === 'Delete' || e.key === 'Backspace') && selection) {
    e.preventDefault();
    deleteSelection();
  } else if (e.key === 'Enter' && areaDraft) {
    e.preventDefault();
    commitArea();
  } else if (e.key === 'Enter' && e.target === liveCanvas && settings.kind === 'text') {
    // Надпись без мыши: ставим в середину экрана.
    e.preventDefault();
    const mid = toWorld(viewW / 2, viewH / 2);
    const at = locate(mid.x, mid.y);
    if (at && writable(at.page)) startText(at);
  } else if (e.key === 'Escape') {
    if (areaDraft) {
      areaDraft = null;
      renderOptions();
      liveDirty = true;
    }
    clearSelection();
    closePopover(true);
  } else if (!e.ctrlKey && !e.metaKey && !e.altKey && KEYS[key]) {
    setTool(KEYS[key], true);
  }
});

// ---------- Вспомогательное ----------

function plural(n, one, few, many) {
  const a = n % 10;
  const b = n % 100;
  if (a === 1 && b !== 11) return one;
  return a >= 2 && a <= 4 && (b < 12 || b > 14) ? few : many;
}

function randomId(n) {
  const a = 'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  const bytes = crypto.getRandomValues(new Uint8Array(n));
  return Array.from(bytes, (b) => a[b % a.length]).join('');
}

function newMeId() {
  return `u${Math.random().toString(36).slice(2, 10)}${Date.now().toString(36).slice(-4)}`;
}

function loadMe() {
  try {
    const saved = JSON.parse(store.get('weco-board-me') || 'null');
    if (saved && saved.name && saved.color) {
      // Постоянный номер человека на этом устройстве — им подписан «свой лист» в режиме класса.
      if (!saved.id) {
        saved.id = newMeId();
        store.set('weco-board-me', JSON.stringify(saved));
      }
      return saved;
    }
  } catch {
    /* ничего */
  }
  const colors = ['#2563eb', '#db2777', '#059669', '#d97706', '#7c3aed', '#0891b2'];
  const fresh = { name: `Гость ${Math.floor(Math.random() * 90 + 10)}`, color: colors[Math.floor(Math.random() * colors.length)], id: newMeId() };
  store.set('weco-board-me', JSON.stringify(fresh));
  return fresh;
}

function loadSettings() {
  const out = JSON.parse(JSON.stringify(DEFAULTS));
  try {
    const saved = JSON.parse(store.get('weco-board-tools') || 'null');
    if (saved && typeof saved === 'object') {
      if (typeof saved.kind === 'string' && saved.kind in DEFAULTS) out.kind = saved.kind;
      for (const k of Object.keys(DEFAULTS)) {
        if (k !== 'kind' && saved[k] && typeof saved[k] === 'object') Object.assign(out[k], saved[k]);
      }
      if (out.shape.shape === 'axes') out.shape.shape = 'line';
    }
  } catch {
    /* настройки по умолчанию */
  }
  return out;
}

function saveSettings() {
  store.set('weco-board-tools', JSON.stringify(settings));
}

const ICON = {
  pen: '<svg viewBox="0 0 24 24"><path d="M4 20l4-1 11-11-3-3L5 16l-1 4z"/></svg>',
  pencil: '<svg viewBox="0 0 24 24"><path d="M4 20l1.5-5L16 4.5l3.5 3.5L9 18.5 4 20zM14 6.5l3.5 3.5"/></svg>',
  marker: '<svg viewBox="0 0 24 24"><path d="M5 19h14M8 15l7-9 3 2-7 9H8z"/></svg>',
  eraser: '<svg viewBox="0 0 24 24"><path d="M9 19h10M5 15l8-9 6 5-7 8H8z"/></svg>',
  close: '<svg viewBox="0 0 24 24"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/></svg>',
  eye: '<svg viewBox="0 0 24 24"><path d="M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12s-3.5 6.5-9.5 6.5S2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/></svg>',
  back: '<svg viewBox="0 0 24 24"><path d="M14.5 6 8.5 12l6 6"/></svg>',
  send: '<svg viewBox="0 0 24 24"><path d="M12 19V5.5M6.5 11 12 5.5 17.5 11"/></svg>',
  stop: '<svg viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor"/></svg>',
  put: '<svg viewBox="0 0 24 24"><rect x="4" y="4.5" width="16" height="15" rx="3"/><path d="M12 8.5v7M8.5 12h7"/></svg>',
  ask: '<svg viewBox="0 0 24 24"><rect x="3.5" y="5.5" width="17" height="13" rx="4"/><path d="M10 10.2a2 2 0 1 1 2.6 1.9c-.5.2-.6.6-.6 1.1M12 15.6v.1"/></svg>',
  find: '<svg viewBox="0 0 24 24"><circle cx="10.5" cy="10.5" r="6"/><path d="M15 15l5 5"/></svg>',
  more: '<svg viewBox="0 0 24 24"><g fill="currentColor" stroke="none"><circle cx="5.5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="18.5" cy="12" r="1.8"/></g></svg>',
  lasso: '<svg viewBox="0 0 24 24"><path d="M5 3l13 7.5-5.6 1.4L10 17.5z" fill="currentColor" fill-opacity=".15" stroke-linejoin="round"/><path d="M12.4 11.9l4.6 6.6"/></svg>',
  axes: '<svg viewBox="0 0 24 24"><path d="M5 3v16h16M3 5l2-2 2 2M19 17l2 2-2 2"/></svg>',
  shape: '<svg viewBox="0 0 24 24"><rect x="3.5" y="11" width="9" height="9" rx="1"/><circle cx="16" cy="8" r="4.5"/></svg>',
  text: '<svg viewBox="0 0 24 24"><path d="M5 6V4h14v2M12 4v16M9 20h6"/></svg>',
  hand: '<svg viewBox="0 0 24 24"><path d="M8 12V6a1.5 1.5 0 013 0v5V4.5a1.5 1.5 0 013 0V11V6a1.5 1.5 0 013 0v8a6 6 0 01-6 6h-1a6 6 0 01-5-3l-2.5-4a1.5 1.5 0 012.5-1.5L8 13"/></svg>',
  even: '<svg viewBox="0 0 24 24"><path d="M4 17h16M4 12h10"/></svg>',
  undo: '<svg viewBox="0 0 24 24"><path d="M9 7L4 12l5 5M4 12h11a5 5 0 010 10h-2"/></svg>',
  redo: '<svg viewBox="0 0 24 24"><path d="M15 7l5 5-5 5M20 12H9a5 5 0 000 10h2"/></svg>',
  plus: '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
  link: '<svg viewBox="0 0 24 24"><path d="M10 14a4 4 0 006 0l3-3a4 4 0 00-6-6l-1 1M14 10a4 4 0 00-6 0l-3 3a4 4 0 006 6l1-1"/></svg>',
  graph: '<svg viewBox="0 0 24 24"><path d="M4 3.5v16.5h16.5"/><path d="M7 7l11 10M7 17L18 7"/></svg>',
  grid: '<svg viewBox="0 0 24 24"><rect x="3.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.5"/></svg>',
  rec: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3.5" fill="#dc2626" stroke="#dc2626"/></svg>',
  play: '<svg viewBox="0 0 24 24"><path d="M8 5l11 7-11 7z"/></svg>',
  pause: '<svg viewBox="0 0 24 24"><path d="M8 5v14M16 5v14"/></svg>',
  eyeoff: '<svg viewBox="0 0 24 24"><path d="M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12s-3.5 6.5-9.5 6.5S2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/><path d="M4 20 20 4"/></svg>',
  flag: '<svg viewBox="0 0 24 24"><path d="M5 21V4M5 4h11l-2 4 2 4H5"/></svg>',
  shelf: '<svg viewBox="0 0 24 24"><path d="M3.5 7V18a1.5 1.5 0 0 0 1.5 1.5h14a1.5 1.5 0 0 0 1.5-1.5V9a1.5 1.5 0 0 0-1.5-1.5h-7l-2-2.5H5A1.5 1.5 0 0 0 3.5 7z"/></svg>',
  problem: '<svg viewBox="0 0 24 24"><rect x="4.5" y="3.5" width="15" height="17" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/></svg>',
  image: '<svg viewBox="0 0 24 24"><rect x="3.5" y="4.5" width="17" height="15" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="M4 17l5-4 4 3 3-2 4 3"/></svg>',
  page: '<svg viewBox="0 0 24 24"><path d="M7 3.5h7l4 4v13H7z"/><path d="M14 3.5v4h4"/></svg>',
  download: '<svg viewBox="0 0 24 24"><path d="M12 4v11M7 10l5 5 5-5M5 20h14"/></svg>',
  summon: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="3"/><path d="M6 20c0-3.5 2.5-6 6-6s6 2.5 6 6M3 9l2 2-2 2M21 9l-2 2 2 2"/></svg>',
  copy: '<svg viewBox="0 0 24 24"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 00-1-1H5a1 1 0 00-1 1v10a1 1 0 001 1h3"/></svg>',
  trash: '<svg viewBox="0 0 24 24"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/></svg>',
  stylus: '<svg viewBox="0 0 24 24"><path d="M14 4l6 6-9 9H5v-6z"/><path d="M12 6l6 6"/></svg>',
  finger: '<svg viewBox="0 0 24 24"><path d="M9 11V5a1.5 1.5 0 013 0v6l4 .8a2 2 0 011.6 2.3L17 18a3 3 0 01-3 2.5h-2.5a3 3 0 01-2.4-1.2L6 15.5a1.4 1.4 0 012-2l1 1"/></svg>',
  dash: '<svg viewBox="0 0 24 24"><path d="M3 12h3M10 12h4M18 12h3"/></svg>',
  sh_line: '<svg viewBox="0 0 24 24"><path d="M5 19L19 5"/></svg>',
  sh_arrow: '<svg viewBox="0 0 24 24"><path d="M5 19L19 5M11 5h8v8"/></svg>',
  sh_rect: '<svg viewBox="0 0 24 24"><rect x="4" y="6" width="16" height="12" rx="1"/></svg>',
  sh_ellipse: '<svg viewBox="0 0 24 24"><ellipse cx="12" cy="12" rx="8.5" ry="6"/></svg>',
  point: '<svg viewBox="0 0 24 24"><path d="M4 3v17h17" /><path d="M14 8v12M4 8h10" stroke-dasharray="2 2.2"/><circle cx="14" cy="8" r="2.4" fill="currentColor"/></svg>',
  area: '<svg viewBox="0 0 24 24"><path d="M4 3v17h17"/><path d="M4 6l11 8H4z" fill="currentColor" fill-opacity=".3"/></svg>',
  laser: '<svg viewBox="0 0 24 24"><path d="M4 20l9-9"/><circle cx="16" cy="8" r="3" fill="currentColor" fill-opacity=".35"/><path d="M16 2v2M22 8h-2M20.2 3.8l-1.4 1.4"/></svg>',
  table: '<svg viewBox="0 0 24 24"><rect x="3.5" y="4.5" width="17" height="15" rx="1.5"/><path d="M3.5 9.5h17M3.5 14.5h17M9.5 4.5v15M15 4.5v15"/></svg>',
  sh_axes: '<svg viewBox="0 0 24 24"><path d="M5 3v16h16M3 5l2-2 2 2M19 17l2 2-2 2"/></svg>',
};

// ---------- Старт ----------

new ResizeObserver(() => {
  resize();
  clampCam();
  if (following != null) applyFollow();
}).observe(stage);
resize();
fitWidth();
cameraMoved();
// Сохранённый инструмент может быть недоступен здесь (синий ящик во встроенной доске).
if (!TOOLS[settings.kind] && !(settings.kind === 'ask' && ASK_HERE)) settings.kind = 'pen';
renderToolbar();
toHost({ type: 'weco-board:ready', room });
liveCanvas.dataset.tool = settings.kind;
requestAnimationFrame(frame);

// Крючок для автотестов в браузере.
window.__board = {
  get doc() {
    return doc;
  },
  get provider() {
    return provider;
  },
  room: () => room,
  field: () => onField(),
  shownPage,
  redraw,
  strokeCount: () => strokesOf(doc).size,
  pageCount: () => pageList(doc).length,
  camY: () => cam.y,
  remoteLiveCount: () => remoteLive.size,
  undo: () => undo.undo(),
  selectionSize: () => selection?.ids.size || 0,
  selectionBox: () => (selection ? selectionBox(selectedItems()) : null),
  following: () => following,
  setTool,
  settings,
  goPage: (i) => scrollToPage(pageList(doc)[i]),
  currentMeta: () => pageMeta(doc, currentPage()),
  me: () => me,
  recording: () => !!recorder,
  stopRecording,
  textBox,
  privCount: () => strokesOf(privDoc).size,
  snapshot: snapshotPages,
  laserCount: () => laserTrails.size,
  lastPoint: () => (lastPtId ? strokesOf(layer()).get(lastPtId) : null),
  // Для проверок: приблизить так, чтобы точка листа (x, y) первой страницы встала в центр.
  zoomTo: (z, x, y) => {
    cam.z = clampZoom(z);
    cam.x = x - viewW / cam.z / 2;
    cam.y = y - viewH / cam.z / 2;
    clampCam();
    cameraMoved();
  },
  cam: () => ({ ...cam }),
  privateMode: () => privateMode,
  showPrivate: () => showPrivate,
  setPrivate,
};
