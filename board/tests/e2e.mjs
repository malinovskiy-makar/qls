// Браузерная проверка доски: два окна одной комнаты.
// Запуск: npm run build && npm run e2e (нужен установленный playwright).
// Проверяет то, что видит человек: линия появляется у соседа ещё во время
// рисования, остаётся после перезагрузки, нарисованное без сети доезжает.

import { createRequire } from 'node:module';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createBoardServer } from '../server/server.mjs';

const require = createRequire(import.meta.url);
let playwright;
try {
  playwright = require('playwright');
} catch {
  playwright = createRequire('/usr/lib/node_modules/')('playwright');
}

const shotsDir = process.env.BOARD_SHOTS || path.join(os.tmpdir(), 'board-shots');
fs.mkdirSync(shotsDir, { recursive: true });
const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-e2e-'));
const board = createBoardServer({ port: 0, host: '127.0.0.1', dataDir });
const port = await board.listen();
const url = `http://127.0.0.1:${port}/board/?b=e2eroom01`;

const results = [];
const check = (name, ok, extra = '') => {
  results.push({ name, ok });
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${extra ? ` — ${extra}` : ''}`);
};

const browser = await playwright.chromium.launch();
try {
  const ctxA = await browser.newContext({ viewport: { width: 1100, height: 800 } });
  const ctxB = await browser.newContext({ viewport: { width: 1100, height: 800 } });
  const a = await ctxA.newPage();
  const b = await ctxB.newPage();
  const errors = [];
  for (const p of [a, b]) p.on('pageerror', (e) => errors.push(e.message));
  await a.goto(url);
  await b.goto(url);
  const online = (p) => p.waitForFunction(() => window.__board.provider?.synced && window.__board.pageCount() === 1);
  await online(a);
  await online(b);
  check('обе доски подключились, одна страница', true);

  const box = await a.locator('#live').boundingBox();
  const at = (fx, fy) => [box.x + box.width * fx, box.y + 60 + 300 * fy];

  // Рисуем медленно и в середине проверяем, что сосед видит живой штрих.
  let [x, y] = at(0.3, 0.2);
  await a.mouse.move(x, y);
  await a.mouse.down();
  for (let i = 1; i <= 15; i++) await a.mouse.move(x + i * 12, y + Math.sin(i / 2) * 20, { steps: 2 });
  await b.waitForFunction(() => window.__board.remoteLiveCount() > 0, null, { timeout: 2000 }).then(
    () => check('сосед видит линию ещё до того, как её закончили', true),
    () => check('сосед видит линию ещё до того, как её закончили', false),
  );
  await a.mouse.up();
  await b.waitForFunction(() => window.__board.strokeCount() === 1);
  check('законченная линия есть у обоих', true);

  // Второй рисует свою линию.
  [x, y] = at(0.3, 0.6);
  await b.mouse.move(x, y);
  await b.mouse.down();
  await b.mouse.move(x + 200, y + 40, { steps: 10 });
  await b.mouse.up();
  await a.waitForFunction(() => window.__board.strokeCount() === 2);
  check('линии двух людей сходятся', true);

  // Отмена у A убирает только его линию.
  await a.keyboard.press('Control+z');
  await b.waitForFunction(() => window.__board.strokeCount() === 1);
  const leftAuthor = await b.evaluate(() => {
    const [s] = Array.from(window.__board.doc.getMap('strokes').values());
    return s.author === window.__board.doc.clientID;
  });
  check('«Отменить» у первого убрало только его линию', leftAuthor);
  await a.keyboard.press('Control+Shift+z');
  await b.waitForFunction(() => window.__board.strokeCount() === 2);

  // Без сети: A рисует, потом сеть возвращается.
  await ctxA.setOffline(true);
  await a.evaluate(() => window.__board.provider.disconnect());
  await a.waitForFunction(() => !window.__board.provider.connected);
  [x, y] = at(0.5, 0.4);
  await a.mouse.move(x, y);
  await a.mouse.down();
  await a.mouse.move(x + 150, y + 10, { steps: 8 });
  await a.mouse.up();
  const offlineStatus = await a.locator('#status').textContent();
  check('без сети видно предупреждение', /Нет связи/.test(offlineStatus), offlineStatus);
  await ctxA.setOffline(false);
  await b.waitForFunction(() => window.__board.strokeCount() === 3, null, { timeout: 10000 }).then(
    () => check('нарисованное без сети доехало после возвращения связи', true),
    () => check('нарисованное без сети доехало после возвращения связи', false),
  );

  // Перезагрузка страницы: всё на месте.
  await b.reload();
  await online(b);
  await b.waitForFunction(() => window.__board.strokeCount() === 3);
  check('после перезагрузки все три линии на месте', true);

  // Ластик.
  await a.click('button[aria-label^="Ластик"]');
  [x, y] = at(0.5, 0.4);
  await a.mouse.move(x + 75, y - 30);
  await a.mouse.down();
  await a.mouse.move(x + 75, y + 40, { steps: 10 });
  await a.mouse.up();
  await b.waitForFunction(() => window.__board.strokeCount() === 2);
  check('ластик стёр линию у обоих', true);

  // Новая страница.
  await a.click('button[aria-label="Добавить страницу в конец"]');
  await b.waitForFunction(() => window.__board.pageCount() === 2);
  check('новая страница появилась у обоих', true);

  await a.screenshot({ path: path.join(shotsDir, 'board-a.png') });
  check('ошибок JavaScript на страницах нет', errors.length === 0, errors.join('; '));
} finally {
  await browser.close();
  await board.close();
  fs.rmSync(dataDir, { recursive: true, force: true });
}

const failed = results.filter((r) => !r.ok).length;
console.log(`\nитог: ${results.length - failed} из ${results.length}`);
process.exit(failed ? 1 : 0);
