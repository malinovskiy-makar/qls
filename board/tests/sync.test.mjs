// Проверки сервера синхронизации доски: то, что нельзя увидеть «двумя
// вкладками», — повтор, обрыв, перезапуск сервера, чужая отмена.
// Запуск: npm test (node --test).

import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import WebSocket from 'ws';
import * as Y from 'yjs';
import { createBoardServer } from '../server/server.mjs';
import { BoardProvider } from '../client/provider.js';
import {
  addStroke, eraseStrokes, makeUndoManager, strokesOf, newStrokeId, ensureFirstPage, pageList,
} from '../client/model.js';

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
