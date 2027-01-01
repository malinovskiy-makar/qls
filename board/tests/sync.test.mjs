// Проверки сервера синхронизации доски: то, что нельзя увидеть «двумя
// вкладками», — повтор, обрыв, перезапуск сервера, чужая отмена.
// Запуск: npm test (node --test).

import { after, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import net from 'node:net';
import WebSocket from 'ws';
import * as Yjs from 'yjs';
import { createBoardServer } from '../server/server.mjs';
import { BoardProvider } from '../client/provider.js';
import {
  addStroke, eraseStrokes, makeUndoManager, strokesOf, newStrokeId, ensureFirstPage, pageList,
} from '../client/model.js';

// Незакрытый документ держит таймер присутствия, и процесс не завершается.
const docs = [];
const Y = { ...Yjs, Doc: class extends Yjs.Doc { constructor(...a) { super(...a); docs.push(this); } } };
after(() => docs.forEach((d) => d.destroy()));

const ROOM = 'testroom1';

async function startServer(dataDir) {
  const board = createBoardServer({ port: 0, host: '127.0.0.1', dataDir });
  const port = await board.listen();
  return { board, url: `ws://127.0.0.1:${port}/board/ws/${ROOM}`, port };
}

function client(url) {
  const doc = new Y.Doc();
  const provider = new BoardProvider(url, doc, { WebSocketImpl: WebSocket });
  return { doc, provider };
}

async function waitFor(cond, ms = 3000) {
  const start = Date.now();
  while (!cond()) {
    if (Date.now() - start > ms) throw new Error('не дождались');
    await new Promise((r) => setTimeout(r, 10));
  }
}

const stroke = (doc, x = 10) => ({
  id: newStrokeId(doc), page: 'p1', tool: 'pen', color: '#000', size: 3, th: 0.6, sim: 0,
  pts: [x, 10, 0.5, x + 20, 30, 0.6],
});

const ids = (doc) => Array.from(strokesOf(doc).keys()).sort();

test('две доски приходят к одному состоянию', async () => {
  const { board, url } = await startServer(null);
  const a = client(url);
  const b = client(url);
  await waitFor(() => a.provider.synced && b.provider.synced);
  for (let i = 0; i < 20; i++) {
    addStroke(a.doc, stroke(a.doc, i), 'me');
    addStroke(b.doc, stroke(b.doc, i + 100), 'me');
  }
  await waitFor(() => strokesOf(a.doc).size === 40 && strokesOf(b.doc).size === 40);
  assert.deepEqual(ids(a.doc), ids(b.doc));
  a.provider.destroy();
  b.provider.destroy();
  await board.close();
});

test('повторная доставка того же изменения не дублирует линию', async () => {
  const doc = new Y.Doc();
  const other = new Y.Doc();
  const updates = [];
  doc.on('update', (u) => updates.push(u));
  addStroke(doc, stroke(doc), 'me');
  for (const u of updates) Y.applyUpdate(other, u);
  for (const u of updates) Y.applyUpdate(other, u); // ещё раз то же самое
  assert.equal(strokesOf(other).size, 1);
});

test('нарисованное без связи доходит после переподключения', async () => {
  const { board, url } = await startServer(null);
  const a = client(url);
  const b = client(url);
  await waitFor(() => a.provider.synced && b.provider.synced);
  a.provider.disconnect();
  await waitFor(() => !a.provider.connected);
  addStroke(a.doc, stroke(a.doc, 1), 'me');
  addStroke(a.doc, stroke(a.doc, 2), 'me');
  await new Promise((r) => setTimeout(r, 100));
  assert.equal(strokesOf(b.doc).size, 0, 'без связи до соседа ничего не дошло');
  await waitFor(() => strokesOf(b.doc).size === 2, 8000);
  assert.deepEqual(ids(a.doc), ids(b.doc));
  a.provider.destroy();
  b.provider.destroy();
  await board.close();
});

test('стёртая линия не воскресает после переподключения того, кто её видел', async () => {
  const { board, url } = await startServer(null);
  const a = client(url);
  const b = client(url);
  await waitFor(() => a.provider.synced && b.provider.synced);
  const s = addStroke(a.doc, stroke(a.doc), 'me');
  await waitFor(() => strokesOf(b.doc).has(s.id));
  b.provider.disconnect(); // b без связи и всё ещё «помнит» линию
  await waitFor(() => !b.provider.connected);
  eraseStrokes(a.doc, [s.id], 'me');
  await waitFor(() => b.provider.connected && b.provider.synced, 8000);
  await waitFor(() => !strokesOf(b.doc).has(s.id));
  await new Promise((r) => setTimeout(r, 100));
  assert.equal(strokesOf(a.doc).has(s.id), false);
  a.provider.destroy();
  b.provider.destroy();
  await board.close();
});

test('«отменить» убирает только свою линию, чужая остаётся', async () => {
  const { board, url } = await startServer(null);
  const a = client(url);
  const b = client(url);
  await waitFor(() => a.provider.synced && b.provider.synced);
  const LOCAL_A = { local: 'a' };
  const undoA = makeUndoManager(a.doc, LOCAL_A);
  const mine = addStroke(a.doc, stroke(a.doc, 1), LOCAL_A);
  await waitFor(() => strokesOf(b.doc).has(mine.id));
  const theirs = addStroke(b.doc, stroke(b.doc, 2), 'b');
  await waitFor(() => strokesOf(a.doc).has(theirs.id));
  undoA.undo(); // последняя линия на доске — чужая, но отменяется своя
  await waitFor(() => !strokesOf(b.doc).has(mine.id));
  assert.equal(strokesOf(a.doc).has(theirs.id), true);
  assert.equal(strokesOf(b.doc).has(theirs.id), true);
  a.provider.destroy();
  b.provider.destroy();
  await board.close();
});

test('доска переживает перезапуск сервера', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-'));
  let { board, url } = await startServer(dir);
  const a = client(url);
  await waitFor(() => a.provider.synced);
  ensureFirstPage(a.doc, 'me');
  addStroke(a.doc, stroke(a.doc, 1), 'me');
  addStroke(a.doc, stroke(a.doc, 2), 'me');
  await new Promise((r) => setTimeout(r, 100));
  a.provider.destroy();
  await board.close(); // сохраняет комнаты на диск

  ({ board, url } = await startServer(dir));
  const fresh = client(url);
  await waitFor(() => fresh.provider.synced);
  await waitFor(() => strokesOf(fresh.doc).size === 2);
  assert.deepEqual(pageList(fresh.doc), ['p1']);
  fresh.provider.destroy();
  await board.close();
  fs.rmSync(dir, { recursive: true, force: true });
});

test('живой штрих доходит до соседа и не сохраняется', async () => {
  const { board, url } = await startServer(null);
  const a = client(url);
  const b = client(url);
  await waitFor(() => a.provider.synced && b.provider.synced);
  const got = [];
  b.provider.on('live', (m) => got.push(m));
  a.provider.sendLive({ k: 's', id: 'x1', page: 'p1', pts: [1, 2, 0.5] });
  a.provider.sendLive({ k: 'p', id: 'x1', pts: [3, 4, 0.5] });
  await waitFor(() => got.length === 2);
  assert.equal(got[0].k, 's');
  assert.deepEqual(got[1].pts, [3, 4, 0.5]);
  assert.equal(strokesOf(b.doc).size, 0);
  a.provider.destroy();
  b.provider.destroy();
  await board.close();
});

test('пинг возвращает задержку', async () => {
  const { board, url } = await startServer(null);
  const a = client(url);
  await waitFor(() => a.provider.synced);
  a.provider.ping();
  await waitFor(() => a.provider.rtt !== null);
  assert.ok(a.provider.rtt >= 0);
  a.provider.destroy();
  await board.close();
});

test('чужое имя комнаты с опасными символами не принимается', async () => {
  const { board, port } = await startServer(null);
  const ws = new WebSocket(`ws://127.0.0.1:${port}/board/ws/..%2F..%2Fetc`);
  const result = await new Promise((resolve) => {
    ws.on('open', () => resolve('open'));
    ws.on('error', () => resolve('error'));
    ws.on('unexpected-response', () => resolve('error'));
  });
  assert.equal(result, 'error');
  await board.close();
});

// ---------- Картинки ----------

const PNG = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1, 2, 3, 4]);

async function upload(port, body, type, room = ROOM) {
  const res = await fetch(`http://127.0.0.1:${port}/board/api/upload/${room}`, {
    method: 'POST',
    headers: { 'content-type': type },
    body,
  });
  return { status: res.status, json: await res.json().catch(() => null) };
}

test('картинка загружается, лежит под хешем и отдаётся навсегда кэшируемой', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-up-'));
  const { board, port } = await startServer(dir);
  try {
    const up = await upload(port, PNG, 'image/png');
    assert.equal(up.status, 200);
    assert.match(up.json.src, /^assets\/[a-f0-9]{40}\.png$/);
    const again = await upload(port, PNG, 'image/png');
    assert.equal(again.json.src, up.json.src, 'тот же файл — тот же адрес, второй копии нет');
    assert.equal(fs.readdirSync(path.join(dir, 'assets')).length, 1);
    const res = await fetch(`http://127.0.0.1:${port}/board/${up.json.src}`);
    assert.equal(res.status, 200);
    assert.equal(res.headers.get('content-type'), 'image/png');
    assert.match(res.headers.get('cache-control'), /immutable/);
  } finally {
    await board.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('загрузка отклоняет не-картинки, чужие типы, большие файлы и плохие имена', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-up-'));
  const { board, port } = await startServer(dir);
  try {
    assert.equal((await upload(port, Buffer.from('<svg onload=alert(1)>'), 'image/svg+xml')).status, 415);
    assert.equal((await upload(port, Buffer.from('<html>не png</html>'), 'image/png')).status, 415, 'сигнатура не PNG');
    assert.equal((await upload(port, Buffer.alloc(9 * 1024 * 1024, 0xff), 'image/jpeg')).status, 413);
    assert.equal((await upload(port, PNG, 'image/png', 'ab')).status, 400, 'короткое имя доски');
    assert.equal((await upload(port, PNG, 'image/png', 'room%2F..%2Fx')).status, 400, 'слэш в имени доски');
    for (const bad of ['assets/../testroom1.ybin', 'assets/x.png', 'assets/%2e%2e%2fpackage.json']) {
      const res = await fetch(`http://127.0.0.1:${port}/board/${bad}`);
      assert.equal(res.status, 404, bad);
    }
    assert.equal(fs.readdirSync(path.join(dir, 'assets')).length, 0);
  } finally {
    await board.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('место под картинки ограничено', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-up-'));
  const board = createBoardServer({ port: 0, host: '127.0.0.1', dataDir: dir, assetsLimitMb: 0 });
  const port = await board.listen();
  try {
    assert.equal((await upload(port, PNG, 'image/png')).status, 200, 'первая влезает: лимит проверяется до записи');
    const png2 = Buffer.concat([PNG, Buffer.from([9])]);
    assert.equal((await upload(port, png2, 'image/png')).status, 507);
  } finally {
    await board.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('запись урока: загрузка, список, отдача; чужой файл отклоняется', async () => {
  const { encodeRec, encodeLog } = await import('../client/recording.js');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-rec-'));
  const { board, port } = await startServer(dir);
  try {
    const rec = encodeRec({ title: 'Урок 17.12', startedAt: 1, dur: 2000, audioMime: '' }, encodeLog([[0, new Uint8Array([0, 0])]]), new Uint8Array([7, 7]));
    const post = (body, room = ROOM) => fetch(`http://127.0.0.1:${port}/board/api/rec/${room}`, { method: 'POST', body });
    const up = await post(rec);
    assert.equal(up.status, 200);
    const { id } = await up.json();
    assert.match(id, /^[a-f0-9]{16}$/);
    assert.equal((await (await post(rec)).json()).id, id, 'та же запись второй раз — без копии');
    const list = await (await fetch(`http://127.0.0.1:${port}/board/api/rec/${ROOM}`)).json();
    assert.deepEqual(list.recs.map((r) => [r.id, r.title, r.audio]), [[id, 'Урок 17.12', true]]);
    const got = new Uint8Array(await (await fetch(`http://127.0.0.1:${port}/board/rec/${ROOM}/${id}.wrec`)).arrayBuffer());
    assert.deepEqual([...got], [...rec]);
    assert.equal((await post(Buffer.from('не запись'))).status, 415);
    assert.equal((await post(rec, 'ab')).status, 400);
    assert.equal((await fetch(`http://127.0.0.1:${port}/board/rec/${ROOM}/..%2F..%2Fx.wrec`)).status, 404);
  } finally {
    await board.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('молча умершая связь: клиент сам переподключается', async () => {
  // Сервер-«чёрная дыра»: принимает соединение и ничего не отвечает.
  const { WebSocketServer } = await import('ws');
  const wss = new WebSocketServer({ port: 0, host: '127.0.0.1' });
  await new Promise((r) => wss.on('listening', r));
  let connections = 0;
  wss.on('connection', () => connections++);
  const doc = new Y.Doc();
  const provider = new BoardProvider(`ws://127.0.0.1:${wss.address().port}/board/ws/${ROOM}`, doc, {
    WebSocketImpl: WebSocket, pingMs: 50, staleMs: 200,
  });
  try {
    await waitFor(() => connections >= 2, 3000);
    assert.ok(connections >= 2, 'после тишины клиент открыл новое соединение');
  } finally {
    provider.destroy();
    for (const c of wss.clients) c.terminate();
    await new Promise((r) => wss.close(r));
  }
});

test('сервер отключает соединение, которое не отвечает на ping, и выгружает комнату', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-hb-'));
  const board = createBoardServer({ port: 0, host: '127.0.0.1', dataDir: dir, heartbeatMs: 80 });
  const port = await board.listen();
  // autoPong: false — клиент «завис» и на ping протокола не отвечает.
  const ws = new WebSocket(`ws://127.0.0.1:${port}/board/ws/${ROOM}hb`, { autoPong: false });
  await new Promise((r) => ws.on('open', r));
  await waitFor(() => board.rooms.size === 1);
  try {
    await waitFor(() => board.rooms.size === 0, 2000);
    assert.equal(board.rooms.size, 0);
  } finally {
    ws.terminate();
    await board.close();
  }
});

test('страницу доски нельзя встроить в чужой сайт', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-hdr-'));
  const { board, url } = await startServer(dir);
  try {
    const res = await fetch(url.replace(/^ws/, 'http').replace(/\/ws\/.*$/, '/'));
    assert.equal(res.status, 200);
    assert.equal(res.headers.get('x-frame-options'), 'SAMEORIGIN');
    assert.match(res.headers.get('content-security-policy') || '', /frame-ancestors 'self'/);
  } finally {
    await board.close();
  }
});

test('с BOARD_PASS в комнату пускает только кука, выданная страницей', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-pass-'));
  let board = createBoardServer({ port: 0, host: '127.0.0.1', dataDir: dir, pass: true });
  let port = await board.listen();
  const attempt = (headers) => new Promise((resolve) => {
    const ws = new WebSocket(`ws://127.0.0.1:${port}/board/ws/passroom1`, { headers });
    ws.on('open', () => { ws.close(); resolve('open'); });
    ws.on('unexpected-response', (req, res) => { req.destroy(); resolve(res.statusCode); });
    ws.on('error', () => {});
  });
  assert.equal(await attempt({}), 403);
  assert.equal(await attempt({ cookie: `weco_board=${'0'.repeat(64)}` }), 403);
  assert.equal(board.rooms.size, 0, 'отказ не должен заводить комнату');

  const page = await fetch(`http://127.0.0.1:${port}/board/`);
  const setCookie = page.headers.get('set-cookie');
  assert.match(setCookie, /HttpOnly; Secure; SameSite=Lax/);
  const cookie = `a=1; ${setCookie.split(';')[0]}; b=2`;
  assert.equal(await attempt({ cookie }), 'open');
  // Секрета и куки нет среди того, что сервер раздаёт без страницы.
  const health = await fetch(`http://127.0.0.1:${port}/board/healthz`);
  assert.equal(health.headers.get('set-cookie'), null);
  await board.close();

  // Перезапуск сервера не отключает уже открытые доски.
  board = createBoardServer({ port: 0, host: '127.0.0.1', dataDir: dir, pass: true });
  port = await board.listen();
  assert.equal(await attempt({ cookie }), 'open');
  await board.close();
});

// Канал /ws/ открыт в nginx без пароля. Всё, что начинается с него, обязано
// остаться каналом: new URL() превращает «ws/..\\» в «/board/», и страница
// вместе с кукой уходила бы любому.
test('через адрес канала не достать страницу, записи и куку', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-esc-'));
  const board = createBoardServer({ port: 0, host: '127.0.0.1', dataDir: dir, pass: true });
  t.after(() => board.close());
  const port = await board.listen();
  const raw = (p, headers = {}) => new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, path: p, headers, agent: false }, (res) => {
      res.resume();
      res.on('end', () => resolve({ status: res.statusCode, cookie: res.headers['set-cookie'] }));
    });
    req.on('error', reject);
    req.end();
  });
  const bad = [
    '/board/ws/..\\', '/board/ws/..\\index.html', '/board/ws/..\\api/rec/passroom1', '/board/ws/../',
    '/board/ws/%2e%2e/', '/board/ws/.%2e/', '/board/ws/.%2E/index.html', '/board/ws/passroom1', '/board/ws/',
    '/board/x/..\\', '/board/ws/x\\..\\..\\', 'http://h/board/ws/..\\', '/board/x/../ws/../', '//',
  ];
  for (const p of bad) {
    const r = await raw(p);
    assert.equal(r.status, 404, p);
    assert.equal(r.cookie, undefined, p);
  }
  const up = { connection: 'Upgrade', upgrade: 'websocket', 'sec-websocket-version': '13', 'sec-websocket-key': 'dGhlIHNhbXBsZSBub25jZQ==' };
  for (const p of ['/board/ws/..\\ws/passroom1', '/board/ws/../ws/passroom1']) assert.equal((await raw(p, up)).status, 400, p);
  assert.equal(board.rooms.size, 0);
  assert.equal((await raw('/board/')).status, 200);
});

test('перенесённая без связи доска в 10+ МБ уходит на сервер одним сообщением', async () => {
  const { board, url } = await startServer(null);
  const a = client(url);
  await waitFor(() => a.provider.synced);
  const big = stroke(a.doc);
  big.pts = Array.from({ length: 1500000 }, (_, i) => (i % 3 === 2 ? 0.5 : i / 7));
  addStroke(a.doc, big, 'me');
  const b = client(url);
  await waitFor(() => strokesOf(b.doc).size === 1, 10000);
  assert.ok(Y.encodeStateAsUpdate(b.doc).length > 9e6);
  a.provider.destroy();
  b.provider.destroy();
  await board.close();
});

// ---------- Урок при плохой сети (ночная проверка 28.12) ----------

test('пачка правок после заминки сети доходит целиком', async (t) => {
  const { board, url } = await startServer(null);
  const [a, b] = [client(url), client(url)];
  t.after(async () => {
    a.provider.destroy();
    b.provider.destroy();
    await board.close();
  });
  await waitFor(() => a.provider.synced && b.provider.synced);
  // Связь замерла и отпустила: всё, что накопилось, приходит за один миг.
  for (let i = 0; i < 700; i++) {
    a.provider.sendLive({ k: 'p', id: 'x', pts: [i, 1, 0.5] });
    if (i % 2) addStroke(a.doc, stroke(a.doc, i), 'me');
  }
  await waitFor(() => strokesOf(b.doc).size === 350, 4000);
  assert.deepEqual(ids(a.doc), ids(b.doc));
});

test('испорченное сообщение и оборванный вход сервер не роняют', async (t) => {
  const { board, port, url } = await startServer(null);
  t.after(() => board.close());
  const upgrade = (room) => `GET /board/ws/${room} HTTP/1.1\r\nHost: x\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n`
    + 'Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n';
  const raw = (head, then) => new Promise((resolve) => {
    const s = net.connect(port, '127.0.0.1', () => s.write(head));
    s.on('error', () => {});
    s.on('close', resolve);
    if (then) s.once('data', () => s.write(then));
    else s.resetAndDestroy();
    setTimeout(() => s.destroy(), 300);
  });
  await raw(upgrade(ROOM), Buffer.from([0xf7, 0x80, 1, 2, 3, 4])); // такого вида кадра не бывает
  await raw(upgrade(ROOM), Buffer.from([0x82, 0xff, 0, 0, 0, 0, 0x7f, 0, 0, 0, 1, 2, 3, 4])); // «сообщение» на 2 ГБ
  for (let i = 0; i < 20; i++) await raw(upgrade('нет'));
  const a = client(url);
  await waitFor(() => a.provider.synced);
  a.provider.destroy();
});

test('диск не принял доску: сервер живёт, доска в памяти, запись повторяется', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-full-'));
  const { board, url } = await startServer(dir);
  t.after(async () => {
    await board.close();
    fs.rmSync(dir, { recursive: true, force: true });
  });
  const block = path.join(dir, `${ROOM}.ybin.tmp`);
  fs.mkdirSync(block); // запись во временный файл не получится
  const a = client(url);
  await waitFor(() => a.provider.synced);
  addStroke(a.doc, stroke(a.doc), 'me');
  await new Promise((r) => setTimeout(r, 1700));
  a.provider.destroy(); // последний ушёл, пока диск не пишет
  await new Promise((r) => setTimeout(r, 200));
  const b = client(url);
  await waitFor(() => b.provider.synced);
  assert.equal(strokesOf(b.doc).size, 1, 'линия осталась на сервере');
  fs.rmdirSync(block);
  await waitFor(() => fs.existsSync(path.join(dir, `${ROOM}.ybin`)), 6000);
  b.provider.destroy();
});

test('после обрыва люди снова видят друг друга сразу', async (t) => {
  const { board, url } = await startServer(null);
  const [a, b] = [client(url), client(url)];
  t.after(async () => {
    a.provider.destroy();
    b.provider.destroy();
    await board.close();
  });
  a.provider.awareness.setLocalState({ user: { name: 'Учитель' } });
  b.provider.awareness.setLocalState({ user: { name: 'Ученик' } });
  const sees = (x, y) => x.provider.awareness.getStates().get(y.doc.clientID)?.user;
  await waitFor(() => sees(a, b) && sees(b, a));
  b.provider.disconnect();
  await waitFor(() => !sees(a, b) && !sees(b, a));
  await waitFor(() => b.provider.synced);
  await waitFor(() => sees(a, b) && sees(b, a), 500);
});
