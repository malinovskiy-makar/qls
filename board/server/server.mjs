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

import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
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
const MAX_MESSAGE_BYTES = 512 * 1024;
// Не больше стольких сообщений в секунду с одного соединения (перо шлёт ~25).
const MAX_MESSAGES_PER_SECOND = 200;
const SAVE_DEBOUNCE_MS = 1500;

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.json': 'application/json; charset=utf-8',
  '.webmanifest': 'application/manifest+json',
};

class Room {
  constructor(name, dataDir, log) {
    this.name = name;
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

  scheduleSave() {
    this.dirty = true;
    if (!this.file || this.saveTimer) return;
    this.saveTimer = setTimeout(() => {
      this.saveTimer = null;
      this.save();
    }, SAVE_DEBOUNCE_MS);
  }

  save() {
    if (!this.file || !this.dirty) return;
    this.dirty = false;
    const tmp = `${this.file}.tmp`;
    // Пишем во временный файл и переименовываем: при падении посреди записи
    // на диске остаётся прежняя целая версия, а не обрезанная.
    fs.writeFileSync(tmp, Y.encodeStateAsUpdate(this.doc));
    fs.renameSync(tmp, this.file);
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

export function createBoardServer({
  port = 8090,
  host = '0.0.0.0',
  base = '/board',
  dataDir = null,
  log = () => {},
} = {}) {
  base = base.replace(/\/+$/, '');
  if (dataDir) fs.mkdirSync(dataDir, { recursive: true });
  const rooms = new Map();

  const getRoom = (name) => {
    let room = rooms.get(name);
    if (!room) {
      room = new Room(name, dataDir, log);
      rooms.set(name, room);
    }
    return room;
  };

  const server = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://x');
    let p = url.pathname;
    if (p === `${base}/healthz`) {
      res.writeHead(200, { 'content-type': 'text/plain' });
      res.end(`ok rooms=${rooms.size}`);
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
    });
    fs.createReadStream(file).pipe(res);
  });

  const wss = new WebSocketServer({ noServer: true, maxPayload: MAX_MESSAGE_BYTES });

  server.on('upgrade', (req, socket, head) => {
    const url = new URL(req.url, 'http://x');
    const prefix = `${base}/ws/`;
    const name = url.pathname.startsWith(prefix) ? url.pathname.slice(prefix.length) : '';
    if (!ROOM_RE.test(name)) {
      socket.write('HTTP/1.1 400 Bad Request\r\n\r\n');
      socket.destroy();
      return;
    }
    wss.handleUpgrade(req, socket, head, (ws) => onConnection(ws, getRoom(name)));
  });

  function onConnection(ws, room) {
    ws.binaryType = 'arraybuffer';
    room.conns.set(ws, new Set());
    let windowStart = Date.now();
    let count = 0;

    ws.on('message', (raw) => {
      const now = Date.now();
      if (now - windowStart > 1000) {
        windowStart = now;
        count = 0;
      }
      if (++count > MAX_MESSAGES_PER_SECOND) return; // лишнее молча отбрасываем
      try {
        handleMessage(ws, room, new Uint8Array(raw));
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
      room.awareness.destroy();
      room.doc.destroy();
      rooms.delete(room.name);
    }
  }

  return {
    server,
    rooms,
    listen() {
      return new Promise((resolve) => server.listen(port, host, () => resolve(server.address().port)));
    },
    async close() {
      for (const room of rooms.values()) room.flush();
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
