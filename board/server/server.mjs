// Сервер синхронизации доски Weconomics (прототип).
//
// Что делает:
//   * раздаёт клиент доски (папка public/) по адресу BASE/;
//   * держит WebSocket BASE/ws/<комната>: синхронизация документа Yjs,
//     присутствие (awareness), «живые» штрихи и пинг;
//   * сохраняет документ каждой комнаты на диск (DATA_DIR/<комната>.ybin).
//
// Почему отдельный сервис, а не Django Channels: доска шлёт в сотни раз больше
// сообщений, чем дуэль Rush, а channel layer по спецификации вправе молча
// терять групповые сообщения при переполнении. Подробности — docs/BOARD.md.
//
// Протокол поверх WebSocket (первый varUint сообщения — его вид):
//   0  синхронизация Yjs (y-protocols/sync), сохраняется;
//   1  присутствие (y-protocols/awareness), не сохраняется;
//   10 живой штрих: JSON-строка, пересылается остальным в комнате как есть,
//      НЕ сохраняется (в документ попадает только законченная линия);
//   11 пинг: сервер возвращает то же сообщение отправителю (замер задержки).
//
// HTTP, кроме раздачи клиента:
//   POST BASE/api/upload/<комната>  картинка (JPEG или PNG, до 8 МБ) — клиент уже
//                                   перекодировал её через canvas; сервер проверяет
//                                   сигнатуру и кладёт в DATA_DIR/assets/<sha256>.<ext>;
//   GET  BASE/assets/<имя>          отдаёт загруженную картинку.
//   POST BASE/api/rec/<комната>     запись урока одним файлом .wrec (до 64 МБ):
//                                   «WREC1», длина заголовка, заголовок JSON,
//                                   журнал правок Yjs по времени, звук;
//   GET  BASE/api/rec/<комната>     список записей комнаты (заголовки);
//   GET  BASE/rec/<комната>/<id>.wrec  сама запись.

import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { WebSocketServer } from 'ws';
import * as Y from 'yjs';
import * as syncProtocol from 'y-protocols/sync';
import * as awarenessProtocol from 'y-protocols/awareness';
import * as encoding from 'lib0/encoding';
import * as decoding from 'lib0/decoding';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PUBLIC_DIR = path.resolve(HERE, '..', 'public');

export const MSG_SYNC = 0;
export const MSG_AWARENESS = 1;
export const MSG_LIVE = 10;
export const MSG_PING = 11;

// Имя комнаты попадает в путь файла — поэтому только безопасные символы.
const ROOM_RE = /^[A-Za-z0-9_-]{6,64}$/;
// Одно сообщение больше этого — признак ошибки или злоупотребления.
// Доска, перенесённая из iDroo без связи, приходит одним сообщением: 30–40 МБ.
const MAX_MESSAGE_BYTES = 64 * 1024 * 1024;
// Живые штрихи, курсоры и пинг: не больше стольких в секунду с одного
// соединения (перо шлёт ~25), лишнее не страшно выбросить. Правки доски
// выбрасывать нельзя: после заминки сети их сразу приходят сотни, а без одной
// Yjs не применит и все следующие. Их слишком много — рвём связь, клиент
// вернётся и досинхронизируется одним сообщением.
const MAX_MESSAGES_PER_SECOND = 200;
const MAX_EDITS_PER_SECOND = 5000;
const SAVE_DEBOUNCE_MS = 1500;
const SAVE_RETRY_MS = 5000;
// Картинки: не больше 8 МБ за раз, не больше 120 загрузок за 10 минут с адреса
// и не больше ASSETS_LIMIT_MB на диске всего — чтобы ссылку на доску нельзя
// было превратить в бесплатный файлообменник и забить диск сервера.
const MAX_UPLOAD_BYTES = 8 * 1024 * 1024;
const UPLOADS_PER_WINDOW = 120;
const UPLOAD_WINDOW_MS = 10 * 60 * 1000;
const ASSET_RE = /^[a-f0-9]{40}\.(jpg|png)$/;
const MAX_REC_BYTES = 64 * 1024 * 1024; // час голоса в opus ~ 30 МБ, журнал правок — единицы МБ
const REC_ID_RE = /^[a-z0-9]{8,32}$/;
const REC_MAGIC = Buffer.from('WREC1');
const SIGNATURES = {
  'image/jpeg': { ext: 'jpg', magic: [0xff, 0xd8, 0xff] },
  'image/png': { ext: 'png', magic: [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a] },
};

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.jpg': 'image/jpeg',
  '.png': 'image/png',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.json': 'application/json; charset=utf-8',
  '.webmanifest': 'application/manifest+json',
};

class Room {
  constructor(name, dataDir, log, onEmpty) {
    this.name = name;
    this.onEmpty = onEmpty;
    this.dataDir = dataDir;
    this.log = log;
    this.doc = new Y.Doc();
    this.awareness = new awarenessProtocol.Awareness(this.doc);
    this.awareness.setLocalState(null); // у сервера своего присутствия нет
    this.conns = new Map(); // ws -> Set(clientID присутствия)
    this.saveTimer = null;
    this.dirty = false;
    this.file = dataDir ? path.join(dataDir, `${name}.ybin`) : null;

    if (this.file && fs.existsSync(this.file)) {
      try {
        Y.applyUpdate(this.doc, fs.readFileSync(this.file), 'disk');
      } catch (err) {
        // Битый файл не роняет сервер: откладываем его в сторону и начинаем пустую доску.
        const aside = `${this.file}.broken-${Date.now()}`;
        fs.renameSync(this.file, aside);
        log(`room ${name}: не прочитался файл, отложен в ${aside}: ${err.message}`);
      }
    }

    this.doc.on('update', (update, origin) => {
      const msg = encoding.createEncoder();
      encoding.writeVarUint(msg, MSG_SYNC);
      syncProtocol.writeUpdate(msg, update);
      this.broadcast(encoding.toUint8Array(msg), origin);
      if (origin !== 'disk') this.scheduleSave();
    });

    this.awareness.on('update', ({ added, updated, removed }, origin) => {
      const changed = added.concat(updated, removed);
      if (origin && this.conns.has(origin)) {
        const ids = this.conns.get(origin);
        added.forEach((id) => ids.add(id));
        removed.forEach((id) => ids.delete(id));
      }
      const msg = encoding.createEncoder();
      encoding.writeVarUint(msg, MSG_AWARENESS);
      encoding.writeVarUint8Array(
        msg,
        awarenessProtocol.encodeAwarenessUpdate(this.awareness, changed),
      );
      this.broadcast(encoding.toUint8Array(msg), null);
    });
  }

  broadcast(data, except) {
    for (const ws of this.conns.keys()) {
      if (ws !== except) send(ws, data);
    }
  }

  scheduleSave(ms = SAVE_DEBOUNCE_MS) {
    this.dirty = true;
    if (!this.file || this.saveTimer) return;
    this.saveTimer = setTimeout(() => {
      this.saveTimer = null;
      this.save();
      this.closeIfEmpty();
    }, ms);
  }

  // Диск не принял (кончилось место) — доска остаётся в памяти, пробуем снова.
  save() {
    if (!this.file || !this.dirty) return;
    const tmp = `${this.file}.tmp`;
    try {
      // Пишем во временный файл и переименовываем: при падении посреди записи
      // на диске остаётся прежняя целая версия, а не обрезанная.
      fs.writeFileSync(tmp, Y.encodeStateAsUpdate(this.doc), { flush: true });
      fs.renameSync(tmp, this.file);
      this.dirty = false;
    } catch (err) {
      this.log(`room ${this.name}: не сохранилась, повторю: ${err.message}`);
      this.scheduleSave(SAVE_RETRY_MS);
    }
  }

  // Последний ушёл: сохранённую доску выгружаем, несохранённую держим.
  closeIfEmpty() {
    if (this.conns.size || (this.file && this.dirty)) return;
    this.awareness.destroy();
    this.doc.destroy();
    this.onEmpty();
  }

  flush() {
    if (this.saveTimer) {
      clearTimeout(this.saveTimer);
      this.saveTimer = null;
    }
    this.save();
  }
}

function send(ws, data) {
  if (ws.readyState !== ws.OPEN) return;
  try {
    ws.send(data);
  } catch {
    ws.close();
  }
}

function sendFile(res, file) {
  fs.createReadStream(file).on('error', () => res.destroy()).pipe(res);
}

// new URL() молча меняет адрес: «\» становится «/», «..» и «%2e%2e» поднимают
// на папку выше. nginx считает иначе и решил бы про пароль по одному адресу, а
// мы отдали бы другой. Наш клиент таких адресов не шлёт, поэтому отказ.
function isPlainTarget(target) {
  const p = String(target).split(/[?#]/, 1)[0];
  return /^\/(?!\/)/.test(p) && !p.includes('\\') && !/(^|\/)(\.|%2e){1,2}(\/|$)/i.test(p);
}

// Секрет пропуска лежит рядом с досками, чтобы перезапуск не отключал открытые страницы.
function passSecret(dataDir) {
  if (!dataDir) return crypto.randomBytes(32);
  const file = path.join(dataDir, 'pass.key');
  if (!fs.existsSync(file)) fs.writeFileSync(file, crypto.randomBytes(32), { mode: 0o600 });
  return fs.readFileSync(file);
}

export function createBoardServer({
  port = 8090,
  host = '0.0.0.0',
  base = '/board',
  dataDir = null,
  log = () => {},
  assetsLimitMb = Number(process.env.BOARD_ASSETS_LIMIT_MB || 2048),
  heartbeatMs = 30000,
  pass = false,
} = {}) {
  base = base.replace(/\/+$/, '');
  if (dataDir) fs.mkdirSync(dataDir, { recursive: true });
  // Пропуск в обмен линиями (BOARD_PASS=1, площадка dev). Пароль площадки
  // проверяет nginx, но Safari не передаёт его в WebSocket (WebKit 80362),
  // поэтому /ws/ у nginx открыт. Страница доски, открытая под паролем, даёт
  // куку, и без неё сервер в комнату не пускает: иначе любой прохожий мог бы
  // заводить доски и забивать диск, общий с боевым сайтом.
  const passValue = pass ? crypto.createHmac('sha256', passSecret(dataDir)).update('board-ws').digest('hex') : null;
  const hasPass = (req) => {
    const m = /(?:^|;\s*)weco_board=([a-f0-9]{64})(?:;|$)/.exec(String(req.headers.cookie || ''));
    return Boolean(m) && crypto.timingSafeEqual(Buffer.from(m[1]), Buffer.from(passValue));
  };
  const rooms = new Map();
  const assetsDir = dataDir ? path.join(dataDir, 'assets') : null;
  if (assetsDir) fs.mkdirSync(assetsDir, { recursive: true });
  let assetsBytes = 0;
  if (assetsDir) for (const f of fs.readdirSync(assetsDir)) assetsBytes += fs.statSync(path.join(assetsDir, f)).size;
  // Записи уроков считаются в тот же предел места, что и картинки.
  const recRoot = dataDir ? path.join(dataDir, 'rec') : null;
  if (recRoot && fs.existsSync(recRoot)) {
    for (const r of fs.readdirSync(recRoot)) {
      const d = path.join(recRoot, r);
      if (fs.statSync(d).isDirectory()) for (const f of fs.readdirSync(d)) assetsBytes += fs.statSync(path.join(d, f)).size;
    }
  }
  const uploadsByIp = new Map(); // адрес -> [времена загрузок]

  const getRoom = (name) => {
    let room = rooms.get(name);
    if (!room) {
      room = new Room(name, dataDir, log, () => rooms.delete(name));
      rooms.set(name, room);
    }
    return room;
  };

  const server = http.createServer((req, res) => {
    // Адрес канала открыт без пароля, обычных ответов на нём не бывает.
    if (!isPlainTarget(req.url) || req.url.startsWith(`${base}/ws`)) {
      res.writeHead(404);
      res.end();
      return;
    }
    const url = new URL(req.url, 'http://x');
    let p = url.pathname;
    if (p === `${base}/healthz`) {
      res.writeHead(200, { 'content-type': 'text/plain' });
      res.end(`ok rooms=${rooms.size}`);
      return;
    }
    if (p.startsWith(`${base}/api/upload/`) && req.method === 'POST') {
      handleUpload(req, res, p.slice(`${base}/api/upload/`.length));
      return;
    }
    if (p.startsWith(`${base}/api/rec/`)) {
      const roomName = p.slice(`${base}/api/rec/`.length);
      if (req.method === 'POST') handleRecUpload(req, res, roomName);
      else listRecs(res, roomName);
      return;
    }
    if (p.startsWith(`${base}/rec/`)) {
      serveRec(res, p.slice(`${base}/rec/`.length));
      return;
    }
    if (p.startsWith(`${base}/assets/`)) {
      serveAsset(res, p.slice(`${base}/assets/`.length));
      return;
    }
    if (p === base) {
      res.writeHead(301, { location: `${base}/${url.search}` });
      res.end();
      return;
    }
    if (!p.startsWith(`${base}/`)) {
      res.writeHead(404);
      res.end();
      return;
    }
    p = p.slice(base.length + 1) || 'index.html';
    const file = path.resolve(PUBLIC_DIR, p);
    if (!file.startsWith(PUBLIC_DIR + path.sep) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
      res.writeHead(404);
      res.end();
      return;
    }
    res.writeHead(200, {
      'content-type': MIME[path.extname(file)] || 'application/octet-stream',
      'cache-control': p === 'index.html' ? 'no-cache' : 'public, max-age=300',
      // Встраивать доску можно только в страницы своего же сайта (страница задачи),
      // чужой сайт не обернёт её в рамку.
      'x-frame-options': 'SAMEORIGIN',
      'content-security-policy': "frame-ancestors 'self'",
      'x-content-type-options': 'nosniff',
      'referrer-policy': 'same-origin',
      ...(pass && p === 'index.html'
        ? { 'set-cookie': `weco_board=${passValue}; Path=${base}/; Max-Age=15552000; HttpOnly; Secure; SameSite=Lax` }
        : {}),
    });
    sendFile(res, file);
  });

  function reply(res, status, body) {
    res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
    res.end(JSON.stringify(body));
  }

  function clientIp(req) {
    // За nginx настоящий адрес — в X-Real-IP (nginx перезаписывает его сам).
    return String(req.headers['x-real-ip'] || req.socket.remoteAddress || '');
  }

  function handleUpload(req, res, roomName) {
    const sig = SIGNATURES[String(req.headers['content-type'] || '').split(';')[0].trim()];
    if (!assetsDir) return reply(res, 503, { error: 'хранилище не настроено' });
    if (!ROOM_RE.test(roomName)) return reply(res, 400, { error: 'неверная доска' });
    if (!sig) return reply(res, 415, { error: 'нужна картинка JPEG или PNG' });
    const declared = Number(req.headers['content-length'] || 0);
    if (declared > MAX_UPLOAD_BYTES) return reply(res, 413, { error: 'файл больше 8 МБ' });
    const ip = clientIp(req);
    const now = Date.now();
    const recent = (uploadsByIp.get(ip) || []).filter((t) => now - t < UPLOAD_WINDOW_MS);
    if (recent.length >= UPLOADS_PER_WINDOW) return reply(res, 429, { error: 'слишком много загрузок, подождите' });
    if (assetsBytes > assetsLimitMb * 1024 * 1024) return reply(res, 507, { error: 'место для картинок закончилось' });
    recent.push(now);
    uploadsByIp.set(ip, recent);

    const chunks = [];
    let size = 0;
    let aborted = false;
    req.on('data', (c) => {
      if (aborted) return;
      size += c.length;
      if (size > MAX_UPLOAD_BYTES) {
        aborted = true;
        reply(res, 413, { error: 'файл больше 8 МБ' });
        req.destroy();
        return;
      }
      chunks.push(c);
    });
    req.on('end', () => {
      if (aborted) return;
      const buf = Buffer.concat(chunks);
      if (buf.length < sig.magic.length || sig.magic.some((b, i) => buf[i] !== b)) {
        return reply(res, 415, { error: 'содержимое не похоже на картинку' });
      }
      const name = `${crypto.createHash('sha256').update(buf).digest('hex').slice(0, 40)}.${sig.ext}`;
      const file = path.join(assetsDir, name);
      if (!fs.existsSync(file) && !keepFile(assetsDir, file, buf)) return reply(res, 507, { error: 'сервер не смог сохранить файл' });
      reply(res, 200, { src: `assets/${name}` });
    });
    req.on('error', () => {
      aborted = true;
    });
  }

  function serveAsset(res, name) {
    const file = assetsDir && ASSET_RE.test(name) ? path.join(assetsDir, name) : null;
    if (!file || !fs.existsSync(file)) {
      res.writeHead(404);
      res.end();
      return;
    }
    res.writeHead(200, {
      'content-type': MIME[path.extname(file)],
      // Имя — хеш содержимого: файл по этому адресу никогда не меняется.
      'cache-control': 'public, max-age=31536000, immutable',
      'x-content-type-options': 'nosniff',
    });
    sendFile(res, file);
  }

  // Файл на диск целиком или никак. Диск полон — отвечаем ошибкой, а не падаем.
  function keepFile(dir, file, buf) {
    const tmp = `${file}.tmp-${process.pid}-${Date.now()}`;
    try {
      fs.mkdirSync(dir, { recursive: true });
      fs.writeFileSync(tmp, buf);
      fs.renameSync(tmp, file);
    } catch (err) {
      console.error(`доска: файл не записан: ${err.message}`);
      fs.rmSync(tmp, { force: true });
      return false;
    }
    assetsBytes += buf.length;
    return true;
  }

  // ---------- Записи уроков ----------

  const recDir = dataDir ? path.join(dataDir, 'rec') : null;

  // Заголовок записи: длина и JSON сразу после «WREC1». null — файл не наш.
  function recHeader(buf) {
    if (buf.length < 9 || !buf.subarray(0, 5).equals(REC_MAGIC)) return null;
    const len = buf.readUInt32LE(5);
    if (len > 64 * 1024 || 9 + len > buf.length) return null;
    try {
      const h = JSON.parse(buf.subarray(9, 9 + len).toString('utf8'));
      if (!h || typeof h !== 'object' || !Number.isFinite(h.logLen) || !Number.isFinite(h.audioLen)) return null;
      if (9 + len + h.logLen + h.audioLen !== buf.length) return null;
      return h;
    } catch {
      return null;
    }
  }

  function handleRecUpload(req, res, roomName) {
    if (!recDir) return reply(res, 503, { error: 'хранилище не настроено' });
    if (!ROOM_RE.test(roomName)) return reply(res, 400, { error: 'неверная доска' });
    if (Number(req.headers['content-length'] || 0) > MAX_REC_BYTES) return reply(res, 413, { error: 'запись больше 64 МБ' });
    const ip = clientIp(req);
    const now = Date.now();
    const recent = (uploadsByIp.get(ip) || []).filter((t) => now - t < UPLOAD_WINDOW_MS);
    if (recent.length >= UPLOADS_PER_WINDOW) return reply(res, 429, { error: 'слишком много загрузок, подождите' });
    if (assetsBytes > assetsLimitMb * 1024 * 1024) return reply(res, 507, { error: 'место на сервере доски закончилось' });
    recent.push(now);
    uploadsByIp.set(ip, recent);
    const chunks = [];
    let size = 0;
    let aborted = false;
    req.on('data', (c) => {
      if (aborted) return;
      size += c.length;
      if (size > MAX_REC_BYTES) {
        aborted = true;
        reply(res, 413, { error: 'запись больше 64 МБ' });
        req.destroy();
        return;
      }
      chunks.push(c);
    });
    req.on('end', () => {
      if (aborted) return;
      const buf = Buffer.concat(chunks);
      if (!recHeader(buf)) return reply(res, 415, { error: 'это не запись доски' });
      // Номер — хеш файла: повторная отправка (ответ потерялся в сети) не плодит копий.
      const id = crypto.createHash('sha256').update(buf).digest('hex').slice(0, 32);
      const dir = path.join(recDir, roomName);
      const file = path.join(dir, `${id}.wrec`);
      if (!fs.existsSync(file) && !keepFile(dir, file, buf)) return reply(res, 507, { error: 'сервер не смог сохранить файл' });
      reply(res, 200, { id });
    });
    req.on('error', () => {
      aborted = true;
    });
  }

  function listRecs(res, roomName) {
    if (!ROOM_RE.test(roomName)) return reply(res, 400, { error: 'неверная доска' });
    const dir = recDir && path.join(recDir, roomName);
    const out = [];
    if (dir && fs.existsSync(dir)) {
      for (const f of fs.readdirSync(dir)) {
        const id = f.replace(/\.wrec$/, '');
        if (!f.endsWith('.wrec') || !REC_ID_RE.test(id)) continue;
        // Заголовок — в первых килобайтах: файл целиком не читаем.
        const fd = fs.openSync(path.join(dir, f), 'r');
        const head = Buffer.alloc(70 * 1024);
        const n = fs.readSync(fd, head, 0, head.length, 0);
        fs.closeSync(fd);
        const len = n >= 9 && head.subarray(0, 5).equals(REC_MAGIC) ? head.readUInt32LE(5) : -1;
        if (len < 0 || 9 + len > n) continue;
        try {
          const h = JSON.parse(head.subarray(9, 9 + len).toString('utf8'));
          out.push({ id, title: String(h.title || '').slice(0, 120), startedAt: h.startedAt, dur: h.dur, audio: h.audioLen > 0 });
        } catch {
          /* битый заголовок — пропускаем */
        }
      }
    }
    out.sort((a, b) => (b.startedAt || 0) - (a.startedAt || 0));
    reply(res, 200, { recs: out });
  }

  function serveRec(res, rest) {
    const [roomName, file] = rest.split('/');
    const id = String(file || '').replace(/\.wrec$/, '');
    const full = recDir && ROOM_RE.test(roomName || '') && REC_ID_RE.test(id) && file === `${id}.wrec` ? path.join(recDir, roomName, file) : null;
    if (!full || !fs.existsSync(full)) {
      res.writeHead(404);
      res.end();
      return;
    }
    res.writeHead(200, {
      'content-type': 'application/octet-stream',
      'cache-control': 'private, max-age=31536000, immutable',
      'x-content-type-options': 'nosniff',
    });
    sendFile(res, full);
  }

  const wss = new WebSocketServer({ noServer: true, maxPayload: MAX_MESSAGE_BYTES });

  server.on('upgrade', (req, socket, head) => {
    socket.on('error', () => socket.destroy()); // ушёл, не дождавшись ответа
    const target = isPlainTarget(req.url) ? new URL(req.url, 'http://x').pathname : '';
    const prefix = `${base}/ws/`;
    const name = target.startsWith(prefix) ? target.slice(prefix.length) : '';
    if (!ROOM_RE.test(name)) {
      socket.write('HTTP/1.1 400 Bad Request\r\n\r\n');
      socket.destroy();
      return;
    }
    if (pass && !hasPass(req)) {
      socket.write('HTTP/1.1 403 Forbidden\r\n\r\n');
      socket.destroy();
      return;
    }
    wss.handleUpgrade(req, socket, head, (ws) => onConnection(ws, getRoom(name)));
  });

  // Обрыв без закрытия (телефон ушёл из сети, заснул ноутбук) сокет сам не
  // замечает, и комната висела бы в памяти вечно. Раз в HEARTBEAT_MS шлём ping
  // протокола WebSocket — браузер отвечает на него сам, даже из фоновой
  // вкладки; кто не ответил до следующего раза, того отключаем.
  const heartbeat = setInterval(() => {
    for (const ws of wss.clients) {
      if (ws.isAlive === false) {
        ws.terminate();
        continue;
      }
      ws.isAlive = false;
      try {
        ws.ping();
      } catch {
        ws.terminate();
      }
    }
  }, heartbeatMs);
  heartbeat.unref?.();

  function onConnection(ws, room) {
    ws.binaryType = 'arraybuffer';
    ws.isAlive = true;
    ws.on('pong', () => {
      ws.isAlive = true;
    });
    room.conns.set(ws, new Set());
    // Испорченный или слишком большой кадр: рвём только это соединение.
    ws.on('error', () => ws.terminate());
    let windowStart = Date.now();
    let count = 0;
    let edits = 0;

    ws.on('message', (raw) => {
      ws.isAlive = true;
      const now = Date.now();
      if (now - windowStart > 1000) {
        windowStart = now;
        count = edits = 0;
      }
      const data = new Uint8Array(raw);
      if (data[0] === MSG_SYNC) {
        if (++edits > MAX_EDITS_PER_SECOND) {
          ws.terminate();
          return;
        }
      } else if (++count > MAX_MESSAGES_PER_SECOND) return;
      try {
        handleMessage(ws, room, data);
      } catch (err) {
        log(`room ${room.name}: плохое сообщение: ${err.message}`);
      }
    });

    ws.on('close', () => closeConnection(ws, room));

    // Первый шаг синхронизации: сообщаем клиенту, что есть у сервера.
    const enc = encoding.createEncoder();
    encoding.writeVarUint(enc, MSG_SYNC);
    syncProtocol.writeSyncStep1(enc, room.doc);
    send(ws, encoding.toUint8Array(enc));

    const states = room.awareness.getStates();
    if (states.size > 0) {
      const a = encoding.createEncoder();
      encoding.writeVarUint(a, MSG_AWARENESS);
      encoding.writeVarUint8Array(
        a,
        awarenessProtocol.encodeAwarenessUpdate(room.awareness, Array.from(states.keys())),
      );
      send(ws, encoding.toUint8Array(a));
    }
  }

  function handleMessage(ws, room, data) {
    const dec = decoding.createDecoder(data);
    const type = decoding.readVarUint(dec);
    switch (type) {
      case MSG_SYNC: {
        const enc = encoding.createEncoder();
        encoding.writeVarUint(enc, MSG_SYNC);
        syncProtocol.readSyncMessage(dec, enc, room.doc, ws);
        if (encoding.length(enc) > 1) send(ws, encoding.toUint8Array(enc));
        break;
      }
      case MSG_AWARENESS:
        awarenessProtocol.applyAwarenessUpdate(room.awareness, decoding.readVarUint8Array(dec), ws);
        break;
      case MSG_LIVE:
        room.broadcast(data, ws);
        break;
      case MSG_PING:
        send(ws, data);
        break;
      default:
        break;
    }
  }

  function closeConnection(ws, room) {
    const ids = room.conns.get(ws);
    room.conns.delete(ws);
    if (ids && ids.size) awarenessProtocol.removeAwarenessStates(room.awareness, Array.from(ids), null);
    if (room.conns.size === 0) {
      room.flush();
      room.closeIfEmpty();
    }
  }

  return {
    server,
    rooms,
    listen() {
      return new Promise((resolve) => server.listen(port, host, () => resolve(server.address().port)));
    },
    async close() {
      clearInterval(heartbeat);
      for (const room of rooms.values()) room.flush();
      for (const room of rooms.values()) clearTimeout(room.saveTimer);
      for (const ws of wss.clients) ws.terminate();
      await new Promise((resolve) => server.close(resolve));
    },
  };
}

// Запуск как самостоятельный процесс: `node server/server.mjs`.
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const board = createBoardServer({
    port: Number(process.env.BOARD_PORT || 8090),
    base: process.env.BOARD_BASE || '/board',
    dataDir: process.env.BOARD_DATA_DIR || path.resolve(HERE, '..', 'data'),
    pass: process.env.BOARD_PASS === '1',
    log: (m) => console.log(new Date().toISOString(), m),
  });
  const actualPort = await board.listen();
  console.log(`board: слушаю :${actualPort}, база ${process.env.BOARD_BASE || '/board'}`);
  const stop = async () => {
    console.log('board: сохраняю комнаты и выхожу');
    await board.close();
    process.exit(0);
  };
  process.on('SIGTERM', stop);
  process.on('SIGINT', stop);
}
