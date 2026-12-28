// Запись урока на этом устройстве, пока она не ушла на сервер. Пишется кусками
// каждые несколько секунд: закрылась вкладка, сел iPad, пропала сеть — урок цел
// и отправится, когда доску снова откроют.
//
// Без IndexedDB (частный режим) то же самое живёт в памяти вкладки.

const DB = 'weco-board-rec';
const LIVE_MS = 180000; // столько молчит запись, которую больше никто не ведёт

const done = (req) => new Promise((ok, fail) => {
  req.onsuccess = () => ok(req.result);
  req.onerror = () => fail(req.error);
});

function storage() {
  try {
    return globalThis.indexedDB;
  } catch {
    return null; // встроенная доска в песочнице
  }
}

function openDb(idb) {
  return new Promise((ok, fail) => {
    const req = idb.open(DB, 1);
    req.onupgradeneeded = () => {
      req.result.createObjectStore('recs', { keyPath: 'id' });
      req.result.createObjectStore('parts', { autoIncrement: true }).createIndex('rec', 'rec');
    };
    req.onsuccess = () => ok(req.result);
    req.onerror = () => fail(req.error);
  });
}

export class RecStore {
  constructor(idb = storage()) {
    this.mem = new Map(); // id → { meta, parts } — всё, чего нет в базе
    this.ready = idb ? openDb(idb).catch(() => null) : Promise.resolve(null);
  }

  // meta: { id, room, title, startedAt, mime, dur, ended }
  async save(meta) {
    const rec = { ...meta, beat: Date.now() };
    const db = await this.ready;
    if (!db || this.mem.has(meta.id)) return this.keep(rec, []);
    try {
      await done(db.transaction('recs', 'readwrite').objectStore('recs').put(rec));
    } catch {
      this.keep(rec, []); // место на устройстве кончилось
    }
  }

  // part: { log: [[мс, обновление]], audio: [Uint8Array] }
  async add(id, part) {
    const db = await this.ready;
    const row = { rec: id, ...part };
    if (!db || this.mem.has(id)) return this.keep({ id }, [row]);
    try {
      await done(db.transaction('parts', 'readwrite').objectStore('parts').add(row));
    } catch {
      this.keep({ id }, [row]);
    }
  }

  keep(meta, parts) {
    const old = this.mem.get(meta.id);
    this.mem.set(meta.id, { meta: { ...old?.meta, ...meta }, parts: [...(old?.parts || []), ...parts] });
  }

  // Записи, которые ждут отправки: остановленные и брошенные на середине.
  async waiting(now = Date.now()) {
    const db = await this.ready;
    const all = new Map((db ? await done(db.transaction('recs').objectStore('recs').getAll()) : []).map((m) => [m.id, m]));
    for (const [id, { meta }] of this.mem) all.set(id, { ...all.get(id), ...meta });
    return [...all.values()].filter((m) => m.room && (m.ended || now - m.beat > LIVE_MS)).sort((a, b) => b.startedAt - a.startedAt);
  }

  async read(id) {
    const db = await this.ready;
    const rows = db ? await done(db.transaction('parts').objectStore('parts').index('rec').getAll(id)) : [];
    rows.push(...(this.mem.get(id)?.parts || []));
    return { log: rows.flatMap((r) => r.log || []), audio: rows.flatMap((r) => r.audio || []) };
  }

  async remove(id) {
    this.mem.delete(id);
    const db = await this.ready;
    if (!db) return;
    const t = db.transaction(['recs', 'parts'], 'readwrite');
    t.objectStore('recs').delete(id);
    const parts = t.objectStore('parts');
    parts.index('rec').getAllKeys(id).onsuccess = (ev) => {
      for (const key of ev.target.result) parts.delete(key);
    };
    await new Promise((ok) => {
      t.oncomplete = t.onerror = t.onabort = ok;
    });
  }
}
