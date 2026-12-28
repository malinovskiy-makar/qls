// «Мои доски»: список досок и папок. Пока живёт в браузере (localStorage),
// один ключ с номером версии формата. Чтение и запись — только здесь, чтобы
// потом перенести список в аккаунт сайта, не трогая полку и доску.
//
// Формат (v: 1):
// { v: 1, last: room|null,
//   folders: [{ id, name }],
//   boards:  [{ room, name, folder: id|null, opened: ms }] }
//
// Имя комнаты — ключ доступа к доске: на экран его не выводим.

export const SHELF_KEY = 'weco-board-shelf';
const VERSION = 1;

const empty = () => ({ v: VERSION, last: null, folders: [], boards: [] });

// storage — объект с getItem/setItem (localStorage). Safari в частном режиме
// может бросить исключение — тогда список просто пустой и не сохраняется.
export function loadShelf(storage) {
  try {
    const data = JSON.parse(storage.getItem(SHELF_KEY) || 'null');
    if (!data || data.v !== VERSION) return empty();
    return {
      v: VERSION,
      last: typeof data.last === 'string' ? data.last : null,
      folders: Array.isArray(data.folders) ? data.folders.filter((f) => f && f.id && typeof f.name === 'string') : [],
      boards: Array.isArray(data.boards) ? data.boards.filter((b) => b && typeof b.room === 'string') : [],
    };
  } catch {
    return empty();
  }
}

export function saveShelf(storage, shelf) {
  try {
    storage.setItem(SHELF_KEY, JSON.stringify(shelf));
    return true;
  } catch {
    return false;
  }
}

export function findBoard(shelf, room) {
  return shelf.boards.find((b) => b.room === room) || null;
}

export function defaultName(ms) {
  const d = new Date(ms);
  return `Доска от ${d.getDate()} ${MONTHS[d.getMonth()]}`;
}

// Свободное название для новой доски: вторая за день — «Доска от 28 дек, 2».
export function freeName(shelf, now = Date.now()) {
  const base = defaultName(now);
  const taken = new Set(shelf.boards.map((b) => b.name));
  let name = base;
  for (let n = 2; taken.has(name); n++) name = `${base}, ${n}`;
  return name;
}

// Доску открыли: попадает в список (или поднимается в нём) и становится последней.
export function touchBoard(shelf, room, now = Date.now()) {
  let b = findBoard(shelf, room);
  if (!b) {
    b = { room, name: freeName(shelf, now), folder: null, opened: now };
    shelf.boards.push(b);
  }
  b.opened = now;
  shelf.last = room;
  return b;
}

export function renameBoard(shelf, room, name) {
  const b = findBoard(shelf, room);
  const n = cleanName(name);
  if (b && n) b.name = n;
}

export function moveBoard(shelf, room, folderId) {
  const b = findBoard(shelf, room);
  if (!b) return;
  b.folder = folderId && shelf.folders.some((f) => f.id === folderId) ? folderId : null;
}

// Убрать из списка: сама доска (её записи в браузере и на сервере) остаётся.
export function forgetBoard(shelf, room) {
  shelf.boards = shelf.boards.filter((b) => b.room !== room);
  if (shelf.last === room) shelf.last = null;
}

export function addFolder(shelf, name, id) {
  const n = cleanName(name);
  if (!n) return null;
  const f = { id, name: n };
  shelf.folders.push(f);
  return f;
}

export function renameFolder(shelf, id, name) {
  const f = shelf.folders.find((x) => x.id === id);
  const n = cleanName(name);
  if (f && n) f.name = n;
}

// Папку убираем, доски из неё переезжают в «Все доски».
export function removeFolder(shelf, id) {
  shelf.folders = shelf.folders.filter((f) => f.id !== id);
  for (const b of shelf.boards) if (b.folder === id) b.folder = null;
}

// Доски папки (null — без папки), свежие сверху.
export function boardsIn(shelf, folderId) {
  return shelf.boards.filter((b) => (b.folder || null) === (folderId || null)).sort((a, b) => b.opened - a.opened);
}

function cleanName(name) {
  return String(name || '').replace(/\s+/g, ' ').trim().slice(0, 80);
}

const MONTHS = ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];

// «сегодня 14:05», «вчера 09:30», «3 дек»
export function openedLabel(ms, now = Date.now()) {
  const d = new Date(ms);
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(new Date(now)) - day(d)) / 86400000);
  const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  if (diff === 0) return `сегодня ${hm}`;
  if (diff === 1) return `вчера ${hm}`;
  return `${d.getDate()} ${MONTHS[d.getMonth()]}${d.getFullYear() !== new Date(now).getFullYear() ? ` ${d.getFullYear()}` : ''}`;
}
