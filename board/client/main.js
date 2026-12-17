// Интерфейс доски: перо, страницы, масштаб, совместная работа.
// Прототип: проверяем качество пера и «живость» совместной работы.

import * as Y from 'yjs';
import { IndexeddbPersistence } from 'y-indexeddb';
import { Awareness } from 'y-protocols/awareness';
import { getStroke } from 'perfect-freehand';
import { BoardProvider } from './provider.js';
import {
  PAGE_W, PAGE_H, PAGE_GAP, pageList, ensureFirstPage, addPage, newStrokeId,
  addStroke, eraseStrokes, makeUndoManager, sortedStrokes, strokesOf, pagesOf, hitStroke,
} from './model.js';

// localStorage бывает запрещён (встроенные окна, приватный режим) — не падаем.
const store = {
  get(k) {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  },
  set(k, v) {
    try {
      localStorage.setItem(k, v);
    } catch {
      /* без сохранения настроек */
    }
  },
};

// ---------- Комната и соединение ----------

const params = new URLSearchParams(location.search);
let room = params.get('b');
if (!room || !/^[A-Za-z0-9_-]{6,64}$/.test(room)) {
  room = randomId(10);
  params.set('b', room);
  try {
    history.replaceState(null, '', `${location.pathname}?${params}`);
  } catch {
    /* во встроенном окне адрес менять нельзя — не страшно */
  }
}
// Без сервера (например, проверка пера в отдельной странице) — только своё устройство.
const LOCAL_ONLY = params.get('local') === '1' || location.protocol === 'file:' || !!window.BOARD_LOCAL_ONLY;

const LOCAL = { local: true }; // origin своих правок — по нему работает «отменить»
const doc = new Y.Doc();
const awareness = new Awareness(doc);

let me = loadMe();
awareness.setLocalState({ user: me, cursor: null });

let provider = null;
let idbReady = Promise.resolve();
try {
  const idb = new IndexeddbPersistence(`weco-board-${room}`, doc);
  idbReady = idb.whenSynced;
} catch {
  /* в некоторых встроенных окнах IndexedDB запрещён — работаем без него */
}

if (!LOCAL_ONLY) {
  const base = location.pathname.replace(/\/[^/]*$/, '');
  const wsUrl = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${base}/ws/${room}`;
  provider = new BoardProvider(wsUrl, doc, { awareness });
  provider.on('status', updateStatus);
  provider.on('rtt', updateStatus);
  provider.on('live', onRemoteLive);
  provider.on('synced', () => ensureFirstPage(doc, LOCAL));
} else {
  // Если IndexedDB недоступен (встроенное окно), whenSynced может не наступить.
  Promise.race([idbReady, new Promise((r) => setTimeout(r, 800))]).then(() => ensureFirstPage(doc, LOCAL));
}

const undo = makeUndoManager(doc, LOCAL);

// ---------- Состояние интерфейса ----------

const INK = ['#1d1d1f', '#2563eb', '#dc2626', '#16a34a'];
const SIZES = [2, 3.5, 6];
const tool = { kind: 'pen', color: INK[0], size: SIZES[1], even: false };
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
const remoteLive = new Map(); // id -> живой чужой штрих
let current = null; // штрих, который рисую я
let predicted = [];
let baseDirty = true;
let liveDirty = true;

// ---------- Геометрия ----------

function pageTop(index) {
  return index * (PAGE_H + PAGE_GAP);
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

function locate(wx, wy) {
  const pages = pageList(doc);
  const index = Math.floor(wy / (PAGE_H + PAGE_GAP));
  if (index < 0 || index >= pages.length) return null;
  const ly = wy - pageTop(index);
  if (wx < 0 || wx > PAGE_W || ly < 0 || ly > PAGE_H) return null;
  return { page: pages[index], index, x: wx, y: ly };
}

function pageIndex(pageId) {
  return pageList(doc).indexOf(pageId);
}

function fitWidth() {
  const z = Math.min(2, (viewW - 24) / PAGE_W);
  cam.z = z;
  cam.x = -(viewW / z - PAGE_W) / 2;
  cam.y = -12 / z;
}

function clampCam() {
  const pages = Math.max(1, pageList(doc).length);
  const total = pageTop(pages) - PAGE_GAP;
  const minY = -viewH / cam.z + 80 / cam.z;
  const maxY = total - 80 / cam.z;
  cam.y = Math.max(minY, Math.min(maxY, cam.y));
  const minX = -viewW / cam.z + 80 / cam.z;
  const maxX = PAGE_W - 80 / cam.z;
  cam.x = Math.max(minX, Math.min(maxX, cam.x));
}

// ---------- Отрисовка ----------

function strokeOptions(s, last) {
  const marker = s.tool === 'marker';
  return {
    size: marker ? s.size * 3 : s.size * 1.6,
    thinning: marker ? 0 : s.th,
    smoothing: 0.45,
    // Небольшое выравнивание: сильное скругляет углы графиков и портит
    // индексы, минусы и точки в формулах.
    streamline: s.th === 0 ? 0.15 : 0.25,
    simulatePressure: s.sim === 1,
    last,
  };
}

function pointsOf(flat) {
  const out = new Array(flat.length / 3);
  for (let i = 0, j = 0; i < flat.length; i += 3, j++) out[j] = [flat[i], flat[i + 1], flat[i + 2]];
  return out;
}

function outlinePath(outline) {
  const p = new Path2D();
  if (!outline.length) return p;
  p.moveTo(outline[0][0], outline[0][1]);
  for (let i = 1; i < outline.length - 1; i++) {
    const [x0, y0] = outline[i];
    const [x1, y1] = outline[i + 1];
    p.quadraticCurveTo(x0, y0, (x0 + x1) / 2, (y0 + y1) / 2);
  }
  p.closePath();
  return p;
}

function pathFor(s) {
  let p = pathCache.get(s.id);
  if (!p) {
    p = outlinePath(getStroke(pointsOf(s.pts), strokeOptions(s, true)));
    pathCache.set(s.id, p);
  }
  return p;
}

function paintStroke(ctx, s, path) {
  ctx.globalAlpha = s.tool === 'marker' ? 0.35 : 1;
  ctx.fillStyle = s.color;
  ctx.fill(path);
  ctx.globalAlpha = 1;
}

function setWorldTransform(ctx, pageIdx) {
  ctx.setTransform(dpr * cam.z, 0, 0, dpr * cam.z, -cam.x * cam.z * dpr, (pageTop(pageIdx) - cam.y) * cam.z * dpr);
}

function drawBase() {
  bctx.setTransform(1, 0, 0, 1, 0, 0);
  bctx.fillStyle = '#eceef1';
  bctx.fillRect(0, 0, baseCanvas.width, baseCanvas.height);
  const pages = pageList(doc);
  const top = cam.y;
  const bottom = cam.y + viewH / cam.z;
  const visible = new Set();
  pages.forEach((id, i) => {
    const y0 = pageTop(i);
    if (y0 > bottom || y0 + PAGE_H < top) return;
    visible.add(id);
    setWorldTransform(bctx, i);
    bctx.fillStyle = '#ffffff';
    bctx.shadowColor = 'rgba(0,0,0,0.08)';
    bctx.shadowBlur = 8;
    bctx.fillRect(0, 0, PAGE_W, PAGE_H);
    bctx.shadowBlur = 0;
    // Клетка, как в тетради по математике.
    bctx.strokeStyle = '#e3e8ef';
    bctx.lineWidth = 1 / cam.z;
    bctx.beginPath();
    for (let x = 25; x < PAGE_W; x += 25) {
      bctx.moveTo(x, 0);
      bctx.lineTo(x, PAGE_H);
    }
    for (let y = 25; y < PAGE_H; y += 25) {
      bctx.moveTo(0, y);
      bctx.lineTo(PAGE_W, y);
    }
    bctx.stroke();
  });
  for (const s of sortedStrokes(doc)) {
    if (!visible.has(s.page)) continue;
    if (s.hidden) continue;
    setWorldTransform(bctx, pageIndex(s.page));
    paintStroke(bctx, s, pathFor(s));
  }
}

function drawLiveStroke(s, extra) {
  const idx = pageIndex(s.page);
  if (idx < 0 || s.pts.length < 3) return;
  const pts = pointsOf(s.pts);
  if (extra && extra.length) pts.push(...extra);
  setWorldTransform(lctx, idx);
  paintStroke(lctx, s, outlinePath(getStroke(pts, strokeOptions(s, false))));
}

function drawLive() {
  lctx.setTransform(1, 0, 0, 1, 0, 0);
  lctx.clearRect(0, 0, liveCanvas.width, liveCanvas.height);
  for (const s of remoteLive.values()) drawLiveStroke(s);
  if (current && current.kind === 'ink') drawLiveStroke(current.stroke, predicted);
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

function frame() {
  if (baseDirty) {
    baseDirty = false;
    drawBase();
  }
  if (liveDirty) {
    liveDirty = false;
    drawLive();
  }
  requestAnimationFrame(frame);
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
  baseDirty = liveDirty = true;
}

// ---------- Ввод ----------

const touches = new Map(); // pointerId -> {x, y} для жестов пальцами
let gesture = null;
let liveSendTimer = 0;
let liveSentUpTo = 0;
let lastCursorSent = 0;

function isEraserInput(e) {
  // Кнопка-ластик на стилусе Wacom/Surface: buttons & 32.
  return tool.kind === 'eraser' || (e.pointerType === 'pen' && (e.buttons & 32) === 32);
}

function drawsWith(e) {
  if (tool.kind === 'hand') return false;
  if (e.pointerType === 'pen' || e.pointerType === 'mouse') return e.pointerType !== 'mouse' || e.button === 0;
  // Палец рисует, только если стилус не включён и стилуса ещё не было.
  return !(stylusOnly || stylusSeen);
}

liveCanvas.addEventListener('pointerdown', (e) => {
  e.preventDefault();
  if (e.pointerType === 'pen' && !stylusSeen) {
    stylusSeen = true;
    renderToolbar();
  }
  liveCanvas.setPointerCapture(e.pointerId);

  // Пока ведём линию стилусом, ладонь и пальцы ничего не делают.
  if (current && e.pointerType === 'touch') return;

  if (!drawsWith(e)) {
    if (e.pointerType === 'touch' || tool.kind === 'hand' || e.button === 1) {
      touches.set(e.pointerId, { x: e.clientX, y: e.clientY });
      startGesture();
    }
    return;
  }

  const w = toWorld(...local(e));
  const at = locate(w.x, w.y);
  if (!at) return;
  undo.stopCapturing();

  if (isEraserInput(e)) {
    current = { kind: 'erase', pointerId: e.pointerId };
    eraseAt(at);
    return;
  }
  const pressureInput = e.pointerType === 'pen';
  current = {
    kind: 'ink',
    pointerId: e.pointerId,
    stroke: {
      id: newStrokeId(doc),
      page: at.page,
      tool: tool.kind === 'marker' ? 'marker' : 'pen',
      color: tool.color,
      size: tool.size,
      th: tool.even ? 0 : pressureInput ? 0.6 : 0.45,
      sim: pressureInput ? 0 : 1,
      pts: [at.x, at.y, pressureOf(e)],
      name: me.name,
    },
    pr: pressureOf(e),
  };
  liveSentUpTo = 0;
  sendLiveStart();
  liveDirty = true;
});

liveCanvas.addEventListener('pointermove', (e) => {
  if (touches.has(e.pointerId)) {
    touches.set(e.pointerId, { x: e.clientX, y: e.clientY });
    moveGesture();
    return;
  }
  const w = toWorld(...local(e));
  sendCursor(w);
  if (!current || current.pointerId !== e.pointerId) return;

  const events = typeof e.getCoalescedEvents === 'function' ? e.getCoalescedEvents() : [];
  const list = events.length ? events : [e];

  if (current.kind === 'erase') {
    for (const ev of list) {
      const p = toWorld(...local(ev));
      const at = locate(p.x, p.y);
      if (at) eraseAt(at);
    }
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
    for (const ev of e.getPredictedEvents()) {
      const p = toWorld(...local(ev));
      predicted.push([p.x, p.y - top, pressureOf(ev)]);
    }
  }
  scheduleLiveSend();
  liveDirty = true;
});

function finish(e, cancelled) {
  if (touches.has(e.pointerId)) {
    touches.delete(e.pointerId);
    startGesture();
    return;
  }
  if (!current || current.pointerId !== e.pointerId) return;
  const done = current;
  clearTimeout(done.hold?.timer);
  if (done.kind === 'ink') flushLive();
  current = null;
  predicted = [];
  if (done.kind === 'ink') {
    const s = done.stroke;
    // Отменённое касание пальцем — случайность; у стилуса сохраняем, что успели.
    const keep = !(cancelled && e.pointerType === 'touch');
    if (done.pending) s.pts.push(...done.pending);
    flushLive();
    if (keep) {
      const { name, ...stroke } = s;
      addStroke(doc, stroke, LOCAL);
    }
    provider?.sendLive({ k: 'e', id: s.id });
  }
  liveDirty = true;
}

liveCanvas.addEventListener('pointerup', (e) => finish(e, false));
liveCanvas.addEventListener('pointercancel', (e) => finish(e, true));
liveCanvas.addEventListener('pointerleave', (e) => {
  if (e.pointerType !== 'touch') sendCursor(null);
});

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
      // Выпрямляем только почти прямое: кривую спроса или параболу, на конце
      // которой задумался, не трогаем.
      if (maxDeviation(pts, end) > Math.max(14 / cam.z, len * 0.12)) return;
      let sum = 0;
      for (let i = 2; i < pts.length; i += 3) sum += pts[i];
      cur.straight = { x0: pts[0], y0: pts[1], pr: Math.round((sum / (pts.length / 3)) * 100) / 100 };
      cur.stroke.sim = 0; // ширина ровная, без имитации нажима по скорости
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

function straightenTo(cur, x, y) {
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

function eraseAt(at) {
  const radius = 6 / cam.z;
  const hit = [];
  for (const s of strokesOf(doc).values()) {
    if (s.page === at.page && hitStroke(s, at.x, at.y, radius)) hit.push(s.id);
  }
  if (hit.length) eraseStrokes(doc, hit, LOCAL);
}

// Жесты пальцами: один палец — двигать, два — двигать и масштабировать.
function startGesture() {
  const pts = Array.from(touches.values());
  if (!pts.length) {
    gesture = null;
    return;
  }
  gesture = { cam: { ...cam }, pts: pts.map((p) => ({ ...p })) };
}

function moveGesture() {
  if (!gesture) return;
  const pts = Array.from(touches.values());
  const rect = liveCanvas.getBoundingClientRect();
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
  baseDirty = liveDirty = true;
}

stage.addEventListener(
  'wheel',
  (e) => {
    e.preventDefault();
    if (e.ctrlKey || e.metaKey) {
      // Щипок на тачпаде Mac приходит как wheel с ctrlKey.
      const [lx, ly] = local(e);
      const w = toWorld(lx, ly);
      cam.z = clampZoom(cam.z * Math.exp(-e.deltaY * 0.01));
      cam.x = w.x - lx / cam.z;
      cam.y = w.y - ly / cam.z;
    } else {
      cam.x += e.deltaX / cam.z;
      cam.y += e.deltaY / cam.z;
    }
    clampCam();
    baseDirty = liveDirty = true;
  },
  { passive: false },
);

const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
const clampZoom = (z) => Math.max(0.2, Math.min(6, z));

// ---------- Живые штрихи и курсоры ----------

function sendLiveStart() {
  if (!provider || !current) return;
  const s = current.stroke;
  provider.sendLive({
    k: 's', id: s.id, page: s.page, tool: s.tool, color: s.color, size: s.size, th: s.th, sim: s.sim,
    name: s.name, pts: s.pts.slice(),
  });
  liveSentUpTo = s.pts.length;
}

function scheduleLiveSend() {
  if (liveSendTimer) return;
  // Пачка точек раз в ~30 мс: глазу это «вживую», а сообщений в разы меньше.
  liveSendTimer = setTimeout(flushLive, 30);
}

function flushLive() {
  clearTimeout(liveSendTimer);
  liveSendTimer = 0;
  if (!provider || !current || current.kind !== 'ink') return;
  const s = current.stroke;
  if (current.resend) {
    // Выпрямленную линию отправляем целиком заново: у соседей она заменит кривую.
    current.resend = false;
    sendLiveStart();
    return;
  }
  if (s.pts.length > liveSentUpTo) {
    provider.sendLive({ k: 'p', id: s.id, pts: s.pts.slice(liveSentUpTo) });
    liveSentUpTo = s.pts.length;
  }
}

function onRemoteLive(msg) {
  if (msg.k === 's') {
    remoteLive.set(msg.id, { ...msg, seen: Date.now() });
  } else if (msg.k === 'p') {
    const s = remoteLive.get(msg.id);
    if (s) {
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

strokesOf(doc).observe((ev) => {
  for (const [id, change] of ev.changes.keys) {
    if (change.action === 'delete' || change.action === 'update') pathCache.delete(id);
    if (change.action === 'add') remoteLive.delete(id);
  }
  baseDirty = liveDirty = true;
});
pagesOf(doc).observe(() => {
  baseDirty = true;
  renderToolbar();
});
awareness.on('change', () => {
  liveDirty = true;
  renderPeople();
});
undo.on('stack-item-added', renderToolbar);
undo.on('stack-item-popped', renderToolbar);

// ---------- Панель инструментов ----------

const bar = document.getElementById('bar');

function renderToolbar() {
  const pages = pageList(doc).length;
  bar.innerHTML = '';
  const group = (cls) => {
    const g = document.createElement('div');
    g.className = `group ${cls || ''}`;
    bar.appendChild(g);
    return g;
  };
  const btn = (g, label, title, active, onClick, extra) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.title = title;
    b.setAttribute('aria-label', title);
    b.innerHTML = label;
    if (active) b.classList.add('on');
    if (extra) extra(b);
    b.addEventListener('click', onClick);
    g.appendChild(b);
    return b;
  };

  const tools = group();
  btn(tools, ICON.pen, 'Ручка', tool.kind === 'pen' && !tool.even, () => setTool({ kind: 'pen', even: false }));
  btn(tools, ICON.even, 'Ровная линия для формул', tool.kind === 'pen' && tool.even, () => setTool({ kind: 'pen', even: true }));
  btn(tools, ICON.marker, 'Маркер', tool.kind === 'marker', () => setTool({ kind: 'marker' }));
  btn(tools, ICON.eraser, 'Ластик (стирает линию целиком)', tool.kind === 'eraser', () => setTool({ kind: 'eraser' }));
  btn(tools, ICON.hand, 'Двигать лист', tool.kind === 'hand', () => setTool({ kind: 'hand' }));

  const colors = group();
  for (const c of INK) {
    btn(colors, '', `Цвет ${c}`, tool.color === c, () => setTool({ color: c }), (b) => {
      b.classList.add('swatch');
      b.style.setProperty('--c', c);
    });
  }
  const sizes = group();
  SIZES.forEach((sz, i) => {
    btn(sizes, `<span class="dot" style="--s:${4 + i * 4}px"></span>`, `Толщина ${i + 1}`, tool.size === sz, () => setTool({ size: sz }));
  });

  const hist = group();
  const u = btn(hist, ICON.undo, 'Отменить своё (Ctrl+Z)', false, () => undo.undo());
  u.disabled = undo.undoStack.length === 0;
  const r = btn(hist, ICON.redo, 'Вернуть (Ctrl+Shift+Z)', false, () => undo.redo());
  r.disabled = undo.redoStack.length === 0;

  const page = group();
  btn(page, `${ICON.plus}<span class="txt">Страница</span>`, 'Добавить страницу в конец', false, () => {
    undo.stopCapturing();
    addPage(doc, LOCAL);
    const n = pageList(doc).length;
    cam.y = pageTop(n - 1) - 12 / cam.z;
    clampCam();
    baseDirty = liveDirty = true;
  });
  const info = document.createElement('span');
  info.className = 'muted';
  info.textContent = `${pages} стр.`;
  page.appendChild(info);

  const right = group('right');
  btn(right, `<span class="txt">${stylusOnly || stylusSeen ? 'Только стилус' : 'Палец рисует'}</span>`,
    'Переключить: рисует ли палец. Со стилусом палец двигает лист', stylusOnly || stylusSeen, () => {
      if (stylusOnly || stylusSeen) {
        stylusOnly = false;
        stylusSeen = false;
      } else {
        stylusOnly = true;
      }
      store.set('weco-board-stylus', stylusOnly ? '1' : '0');
      renderToolbar();
    });
  if (!LOCAL_ONLY) {
    btn(right, `${ICON.link}<span class="txt">Ссылка</span>`, 'Скопировать ссылку на эту доску', false, async (ev) => {
      const b = ev.currentTarget;
      try {
        await navigator.clipboard.writeText(location.href);
        b.querySelector('.txt').textContent = 'Скопировано';
      } catch {
        prompt('Ссылка на доску:', location.href);
      }
    });
  }
  const status = document.createElement('span');
  status.id = 'status';
  right.appendChild(status);
  const people = document.createElement('span');
  people.id = 'people';
  right.appendChild(people);
  updateStatus();
  renderPeople();
}

function setTool(patch) {
  Object.assign(tool, patch);
  if (patch.kind && patch.kind !== 'pen' && !('even' in patch)) tool.even = false;
  liveCanvas.dataset.tool = tool.kind;
  renderToolbar();
}

function updateStatus() {
  const el = document.getElementById('status');
  if (!el) return;
  if (LOCAL_ONLY) {
    el.className = 'status local';
    el.textContent = 'Только это устройство';
    return;
  }
  if (provider?.connected) {
    el.className = 'status on';
    el.textContent = provider.rtt == null ? 'В сети' : `В сети · ${provider.rtt} мс`;
  } else {
    el.className = 'status off';
    el.textContent = 'Нет связи — всё сохранится';
  }
}

function renderPeople() {
  const el = document.getElementById('people');
  if (!el) return;
  el.innerHTML = '';
  for (const [id, state] of awareness.getStates()) {
    if (!state.user) continue;
    const s = document.createElement('span');
    s.className = 'person';
    s.style.setProperty('--c', state.user.color);
    s.title = id === doc.clientID ? `${state.user.name} (вы)` : state.user.name;
    s.textContent = (state.user.name || '?').slice(0, 1).toUpperCase();
    if (id === doc.clientID) {
      s.classList.add('me');
      s.addEventListener('click', () => {
        const name = prompt('Как вас подписать на доске?', me.name);
        if (name && name.trim()) {
          me = { ...me, name: name.trim().slice(0, 30) };
          store.set('weco-board-me', JSON.stringify(me));
          awareness.setLocalStateField('user', me);
        }
      });
    }
    el.appendChild(s);
  }
}

document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
    e.preventDefault();
    if (e.shiftKey) undo.redo();
    else undo.undo();
  } else if (e.key === 'e' && !e.ctrlKey && !e.metaKey) {
    setTool({ kind: 'eraser' });
  } else if (e.key === 'p' && !e.ctrlKey && !e.metaKey) {
    setTool({ kind: 'pen', even: false });
  }
});

// ---------- Вспомогательное ----------

function randomId(n) {
  const a = 'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  const bytes = crypto.getRandomValues(new Uint8Array(n));
  return Array.from(bytes, (b) => a[b % a.length]).join('');
}

function loadMe() {
  try {
    const saved = JSON.parse(store.get('weco-board-me') || 'null');
    if (saved && saved.name && saved.color) return saved;
  } catch {
    /* ничего */
  }
  const colors = ['#2563eb', '#db2777', '#059669', '#d97706', '#7c3aed', '#0891b2'];
  const fresh = { name: `Гость ${Math.floor(Math.random() * 90 + 10)}`, color: colors[Math.floor(Math.random() * colors.length)] };
  store.set('weco-board-me', JSON.stringify(fresh));
  return fresh;
}

const ICON = {
  pen: '<svg viewBox="0 0 24 24"><path d="M4 20l4-1 11-11-3-3L5 16l-1 4z"/></svg>',
  even: '<svg viewBox="0 0 24 24"><path d="M4 17h16M4 12h10"/></svg>',
  marker: '<svg viewBox="0 0 24 24"><path d="M5 19h14M8 15l7-9 3 2-7 9H8z"/></svg>',
  eraser: '<svg viewBox="0 0 24 24"><path d="M9 19h10M5 15l8-9 6 5-7 8H8z"/></svg>',
  hand: '<svg viewBox="0 0 24 24"><path d="M8 12V6a1.5 1.5 0 013 0v5V4.5a1.5 1.5 0 013 0V11V6a1.5 1.5 0 013 0v8a6 6 0 01-6 6h-1a6 6 0 01-5-3l-2.5-4a1.5 1.5 0 012.5-1.5L8 13"/></svg>',
  undo: '<svg viewBox="0 0 24 24"><path d="M9 7L4 12l5 5M4 12h11a5 5 0 010 10h-2"/></svg>',
  redo: '<svg viewBox="0 0 24 24"><path d="M15 7l5 5-5 5M20 12H9a5 5 0 000 10h2"/></svg>',
  plus: '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
  link: '<svg viewBox="0 0 24 24"><path d="M10 14a4 4 0 006 0l3-3a4 4 0 00-6-6l-1 1M14 10a4 4 0 00-6 0l-3 3a4 4 0 006 6l1-1"/></svg>',
};

// ---------- Старт ----------

new ResizeObserver(() => {
  resize();
  clampCam();
}).observe(stage);
resize();
fitWidth();
renderToolbar();
liveCanvas.dataset.tool = tool.kind;
requestAnimationFrame(frame);

// Крючок для автотестов в браузере.
window.__board = {
  doc,
  provider,
  strokeCount: () => strokesOf(doc).size,
  pageCount: () => pageList(doc).length,
  remoteLiveCount: () => remoteLive.size,
  undo: () => undo.undo(),
};
