// Браузерная проверка доски: два окна одной комнаты.
// Запуск: npm run build && npm run e2e (нужен установленный playwright).
// Проверяет то, что видит человек: линия появляется у соседа ещё во время
// рисования, остаётся после перезагрузки, нарисованное без сети доезжает.

import { createRequire } from 'node:module';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { WebSocket } from 'ws';
import * as Y from 'yjs';
import { BoardProvider } from '../client/provider.js';
import { ensureFirstPage } from '../client/model.js';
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

// Доска из листов, как до шага 2: страница без признака поля. Такие доски
// должны работать по-прежнему, поэтому старые проверки идут на них.
async function seedSheets(room) {
  const d = new Y.Doc();
  const p = new BoardProvider(`ws://127.0.0.1:${port}/board/ws/${room}`, d, { WebSocketImpl: WebSocket });
  await new Promise((ok) => p.on('synced', ok));
  ensureFirstPage(d, 'seed');
  await new Promise((ok) => setTimeout(ok, 150));
  p.destroy();
  d.destroy();
}

const results = [];
const check = (name, ok, extra = '') => {
  results.push({ name, ok });
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${extra ? ` — ${extra}` : ''}`);
};

const browser = await playwright.chromium.launch();
try {
  await seedSheets('e2eroom01');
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

  // Редкие действия живут в меню «Ещё».
  const fromMore = async (p, label) => {
    await p.click('#bar .morebtn');
    await p.click(`.popover button[aria-label="${label}"]`);
  };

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
  await a.click('button[aria-label="Ластик стирает линию целиком"]');
  [x, y] = at(0.5, 0.4);
  await a.mouse.move(x + 75, y - 30);
  await a.mouse.down();
  await a.mouse.move(x + 75, y + 40, { steps: 10 });
  await a.mouse.up();
  await b.waitForFunction(() => window.__board.strokeCount() === 2);
  check('ластик стёр линию у обоих', true);

  // Новая страница — через меню страницы.
  await fromMore(a, 'Страница: фон, добавить, очистить');
  await a.click('button[aria-label="Новая страница после этой"]');
  await b.waitForFunction(() => window.__board.pageCount() === 2);
  check('новая страница появилась у обоих', true);
  // Возвращаемся к первой странице.
  await a.evaluate(() => window.__board.goPage(0));

  // «Нарисуй и задержи»: дрожащая почти прямая линия с паузой в конце
  // становится ровной; кривая с такой же паузой остаётся кривой.
  await a.click('button[aria-label="Ручка"]');
  const lastStroke = (p) =>
    p.evaluate(() => {
      const all = Array.from(window.__board.doc.getMap('strokes').values());
      const s = all.sort((u, v) => u.t - v.t).at(-1);
      const [x0, y0] = s.pts;
      const [x1, y1] = s.pts.slice(-3);
      const len = Math.hypot(x1 - x0, y1 - y0) || 1;
      let dev = 0;
      for (let i = 0; i < s.pts.length; i += 3) {
        dev = Math.max(dev, Math.abs((s.pts[i] - x0) * (y1 - y0) - (s.pts[i + 1] - y0) * (x1 - x0)) / len);
      }
      return { dev, id: s.id };
    });
  const drawAndHold = async (fy, wobble) => {
    const before = await a.evaluate(() => window.__board.strokeCount());
    const [sx, sy] = at(0.2, fy);
    await a.mouse.move(sx, sy);
    await a.mouse.down();
    for (let i = 1; i <= 20; i++) await a.mouse.move(sx + i * 15, sy + wobble(i), { steps: 2 });
    await a.waitForTimeout(800);
    await a.mouse.up();
    await a.waitForFunction((n) => window.__board.strokeCount() === n + 1, before);
    return lastStroke(a);
  };
  const flat = await drawAndHold(0.85, (i) => (i % 2 ? 3 : -3));
  check('почти прямая с паузой стала ровной', flat.dev < 0.5, `отклонение ${flat.dev.toFixed(2)}`);
  await b.waitForFunction((id) => {
    const s = window.__board.doc.getMap('strokes').get(id);
    return s && s.pts.length >= 6;
  }, flat.id);
  check('ровная линия доехала до соседа', true);
  const curve = await drawAndHold(0.95, (i) => -Math.sin((i / 20) * Math.PI) * 60);
  check('кривая с паузой осталась кривой', curve.dev > 30, `отклонение ${curve.dev.toFixed(2)}`);


  // ---------- Версия для уроков ----------
  const count = (p) => p.evaluate(() => window.__board.strokeCount());
  const items = (p) => p.evaluate(() => Array.from(window.__board.doc.getMap('strokes').values()));
  const stroke = async (p, x0, y0, x1, y1, steps = 12) => {
    await p.mouse.move(x0, y0);
    await p.mouse.down();
    await p.mouse.move(x1, y1, { steps });
    await p.mouse.up();
  };

  // Карандаш и маркер — свои инструменты.
  await a.click('button[aria-label="Карандаш"]');
  [x, y] = at(0.15, 0.05);
  await stroke(a, x, y, x + 150, y + 10);
  await a.click('button[aria-label="Маркер"]');
  [x, y] = at(0.15, 0.12);
  await stroke(a, x, y, x + 150, y);
  await b.waitForFunction(() => {
    const all = Array.from(window.__board.doc.getMap('strokes').values());
    return all.some((s) => s.tool === 'pencil') && all.some((s) => s.tool === 'marker');
  });
  check('карандаш и маркер сохраняются своими инструментами', true);

  // Ластик «часть линии»: из одной линии получаются два куска.
  await a.click('#bar button[aria-label="Карандаш"]');
  await a.click('#bar button[aria-label="Ручка"]');
  [x, y] = at(0.5, 0.12);
  await stroke(a, x, y, x + 300, y, 20);
  await a.waitForTimeout(100);
  const before = await count(a);
  await a.click('button[aria-label="Ластик"]');
  await a.click('button[aria-label="Ластик стирает только то, по чему прошёл"]');
  await stroke(a, x + 150, y - 30, x + 150, y + 30, 8);
  await b.waitForFunction((n) => window.__board.strokeCount() === n + 1, before).then(
    () => check('ластик «часть линии» разрезал линию на два куска у обоих', true),
    async () => { check('ластик «часть линии» разрезал линию на два куска у обоих', false, `было ${before}, стало ${await count(b)}`); },
  );

  // Фильтр ластика: снимаем «Маркер» — линия маркера не стирается.
  await a.click('button[aria-label="Ластик стирает: Маркер"]');
  const beforeMarker = await count(a);
  [x, y] = at(0.15, 0.12);
  await stroke(a, x + 75, y + 30, x + 75, y + 4, 8);
  await a.waitForTimeout(200);
  const markerLeft = (await items(a)).filter((s) => s.tool === 'marker').length;
  check('ластик с выключенным «Маркер» не трогает маркер', markerLeft === 1 && (await count(a)) === beforeMarker);
  await a.click('button[aria-label="Ластик стирает: Маркер"]');

  // Оси — своя кнопка; стрелка — в фигурах.
  await a.click('button[aria-label="Оси координат: тяните от начала координат"]');
  [x, y] = at(0.1, 0.25);
  await stroke(a, x, y, x + 200, y + 150);
  await a.click('button[aria-label="Фигуры"]');
  await a.click('button[aria-label="Стрелка"]');
  await a.click('button[aria-label="Пунктирная линия"]');
  [x, y] = at(0.5, 0.3);
  await stroke(a, x, y, x + 120, y + 40);
  await b.waitForFunction(() => {
    const all = Array.from(window.__board.doc.getMap('strokes').values());
    return all.some((s) => s.shape === 'axes') && all.some((s) => s.shape === 'arrow' && s.dash);
  });
  check('оси и пунктирная стрелка доехали до соседа', true);

  // Текст.
  await a.click('button[aria-label="Текст"]');
  [x, y] = at(0.55, 0.55);
  await a.mouse.click(x, y);
  await a.keyboard.type('P = 100 - Q');
  await a.keyboard.press('Escape');
  await b.waitForFunction(() =>
    Array.from(window.__board.doc.getMap('strokes').values()).some((s) => s.kind === 'text' && s.text === 'P = 100 - Q'),
  );
  check('текст появился у соседа', true);

  // Выделение как в iDroo: рамкой по пустому месту, тап по объекту, тащим, удаляем клавишей.
  await a.click('button[aria-label="Выделение: нажать на объект или обвести рамкой; тащить, копировать"]');
  const textItem = (await items(a)).find((s) => s.kind === 'text');
  await a.mouse.move(x - 30, y - 25);
  await a.mouse.down();
  await a.mouse.move(x + 260, y + 40, { steps: 6 });
  await a.mouse.up();
  const selSize = await a.evaluate(() => window.__board.selectionSize());
  check('рамка выделила текст', selSize === 1, `выделено ${selSize}`);
  await a.keyboard.press('Escape');
  await a.mouse.click(x + 20, y - 5);
  check('один тап по тексту выделил его целиком', (await a.evaluate(() => window.__board.selectionSize())) === 1);
  await stroke(a, x + 30, y, x + 30, y + 100, 6);
  await b.waitForFunction((y0) => {
    const t = Array.from(window.__board.doc.getMap('strokes').values()).find((s) => s.kind === 'text');
    return t && t.y > y0 + 50;
  }, textItem.y);
  check('сдвиг лассо доехал до соседа', true);
  await a.keyboard.press('Delete');
  await b.waitForFunction(() => !Array.from(window.__board.doc.getMap('strokes').values()).some((s) => s.kind === 'text'));
  check('Delete удалил выделенное у обоих', true);

  // Картинка: загружается на сервер, у соседа тот же адрес.
  const png = await a.evaluate(async () => {
    const c = document.createElement('canvas');
    c.width = 300;
    c.height = 200;
    const g = c.getContext('2d');
    g.fillStyle = '#2563eb';
    g.fillRect(0, 0, 300, 200);
    const b = await new Promise((r) => c.toBlob(r, 'image/png'));
    return Array.from(new Uint8Array(await b.arrayBuffer()));
  });
  await a.setInputFiles('input[type=file]', { name: 'graph.png', mimeType: 'image/png', buffer: Buffer.from(png) });
  await b.waitForFunction(() => Array.from(window.__board.doc.getMap('strokes').values()).some((s) => s.kind === 'image'), null, { timeout: 10000 });
  const img = (await items(b)).find((s) => s.kind === 'image');
  const imgRes = await fetch(new URL(img.src, url));
  check('картинка загрузилась на сервер и есть у соседа', imgRes.ok && /^assets\//.test(img.src), `${img.src} → ${imgRes.status}`);

  // PDF: две страницы — два новых листа с фоном.
  const pdfPage = await ctxA.newPage();
  await pdfPage.setContent('<h1>Задача 1</h1><p>Спрос Q = 100 - P</p><div style="page-break-after:always"></div><h1>Задача 2</h1>');
  const pdfBytes = await pdfPage.pdf({ format: 'A4' });
  await pdfPage.close();
  const pagesBefore = await a.evaluate(() => window.__board.pageCount());
  await a.setInputFiles('input[type=file]', { name: 'tasks.pdf', mimeType: 'application/pdf', buffer: pdfBytes });
  await b.waitForFunction((n) => window.__board.pageCount() === n + 2, pagesBefore, { timeout: 20000 }).then(
    () => check('PDF из двух страниц лёг двумя листами у обоих', true),
    async () => check('PDF из двух страниц лёг двумя листами у обоих', false, `было ${pagesBefore}, стало ${await b.evaluate(() => window.__board.pageCount())}`),
  );
  const withBg = await b.evaluate(() => Array.from(window.__board.doc.getMap('pageMeta').values()).filter((m) => m.img).length);
  check('у листов PDF есть картинка-фон', withBg === 2, `листов с фоном: ${withBg}`);

  // Фон страницы.
  await a.evaluate(() => window.__board.goPage(0));
  await fromMore(a, 'Страница: фон, добавить, очистить');
  const bgBtn = a.locator('button[aria-label="Фон: Линейка"]');
  if (await bgBtn.count()) {
    await bgBtn.click();
    await b.waitForFunction(() => Array.from(window.__board.doc.getMap('pageMeta').values()).some((m) => m.bg === 'lines'));
    check('фон «линейка» виден соседу', true);
  } else {
    await a.keyboard.press('Escape');
    check('фон «линейка» виден соседу', false, 'текущая страница — PDF, меню фона скрыто');
  }

  // Выгрузка в PDF.
  const [download] = await Promise.all([a.waitForEvent('download', { timeout: 20000 }), fromMore(a, 'Скачать всю доску в PDF')]);
  const pdfFile = await download.path();
  const head = fs.readFileSync(pdfFile).subarray(0, 5).toString();
  const pageCountNow = await a.evaluate(() => window.__board.pageCount());
  const pdfText = fs.readFileSync(pdfFile, 'latin1');
  check('доска выгрузилась в PDF', head === '%PDF-' && pdfText.includes(`/Count ${pageCountNow}`), `${head}, страниц ${pageCountNow}`);

  // «Следовать»: B нажимает на A — экран B идёт за A.
  const aId = await a.evaluate(() => window.__board.doc.clientID);
  const peopleItem = async (label) => { await b.click('#people'); await b.click(`.popover button[aria-label="${label}"]`); };
  await peopleItem('Следовать за экраном');
  check('второй следует за первым', (await b.evaluate(() => window.__board.following())) === aId);
  await peopleItem('Перестать следовать');
  check('повторное нажатие выключает следование', (await b.evaluate(() => window.__board.following())) === null);
  await fromMore(a, 'Позвать всех к своему листу: их экран будет следовать за вашим');
  await b.waitForFunction((id) => window.__board.following() === id, aId).then(
    () => check('«Все ко мне» включило следование у второго', true),
    () => check('«Все ко мне» включило следование у второго', false),
  );


  // Задача из каталога. Каталог — Django, здесь его подменяют ответы-заглушки
  // той же формы, что у catalog/views.py (сторожит catalog/tests/test_board_api.py).
  const seen = { csrf: '', labels: null };
  await ctxA.addCookies([{ name: 'csrftoken', value: 'tok123', url: `http://127.0.0.1:${port}` }]);
  await ctxA.route('**/catalog/**', async (route) => {
    const req = route.request();
    const u = new URL(req.url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
    if (u.pathname === '/catalog/api/board-search/') {
      return json({ results: [
        { id: 42, title: 'Монополист и тест', snippet: 'Выберите: $MR = MC$', difficulty: 3, topics: [], is_test: true },
        { id: 7, title: 'Налог на монополиста', snippet: 'Спрос $Q_d = 100 - P$', difficulty: 4, topics: [], is_test: false },
      ] });
    }
    if (u.pathname === '/catalog/api/problem/42/') {
      return json({ id: 42, title: 'Монополист и тест', statement: 'Монополист выбирает выпуск, где $MR = MC$. Верно ли?',
        statement_html: '<p>…</p><img src="/catalog/figure/5.svg">', parts: [{ label: 'а)', text: 'да' }, { label: 'б)', text: 'нет' }],
        difficulty: 3, is_test: true });
    }
    if (u.pathname === '/catalog/api/problem/7/') {
      return json({ id: 7, title: 'Налог на монополиста', statement: 'Спрос $Q_d = 100 - P$, $TC = Q^2$. Найдите $\\frac{P}{Q}$.',
        statement_html: '', parts: [], difficulty: 4, is_test: false });
    }
    if (u.pathname === '/catalog/figure/5.svg') {
      return route.fulfill({ status: 200, contentType: 'image/svg+xml',
        body: '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="150"><rect width="300" height="150" fill="#dbeafe"/><line x1="0" y1="150" x2="300" y2="0" stroke="#1d4ed8" stroke-width="4"/></svg>' });
    }
    if (u.pathname === '/catalog/api/test-check/42/') {
      seen.csrf = req.headers()['x-csrftoken'] || '';
      seen.labels = JSON.parse(req.postData() || '{}').labels;
      return json({ correct: JSON.stringify(seen.labels) === '["б"]', attempt: 1 });
    }
    if (u.pathname === '/catalog/api/board-homework/') {
      seen.hw = Object.fromEntries(u.searchParams);
      const row = (id, title) => ({ id, title, snippet: 'Условие $Q$', difficulty: 3, topics: [], is_test: false });
      return json({ slots: [
        { kind: 'mistake', label: 'на ошибку', candidates: [row(101, 'Похожая'), row(102, 'Ещё похожая')] },
        { kind: 'transfer', label: 'перенос', candidates: [row(103, 'Из другой темы')] },
        { kind: 'harder', label: 'сложнее', candidates: [row(104, 'Сложнее')] },
        { kind: 'repeat', label: 'повторение', candidates: [] },
      ] });
    }
    if (u.pathname === '/catalog/api/board-ask/') {
      const body = JSON.parse(req.postData() || '{}');
      seen.ask = { mode: body.mode, png: String(body.image).startsWith('data:image/png;base64,'), pid: body.problem_id, csrf: req.headers()['x-csrftoken'], stream: body.stream, question: body.question, thread: body.thread_id, turn: body.turn_uuid };
      const ev = (name, data) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;
      return route.fulfill({ status: 200, contentType: 'text/event-stream', body: ev('status', { text: 'Читаю…' }) + ev('delta', { text: 'Во второй' })
        + ev('done', { reply: 'Во второй строке MR записан неверно: $MR = 100 - 2Q$ [1].', sources: [{ n: 1, url: 'https://example.org/mr', title: 'Учебник' }], notes: ['Проверил формулы.'] }) });
    }
    if (u.pathname === '/catalog/api/solution/7/') return json({ html: '<div><b>Ответ:</b> $Q = 25$</div>' });
    return json({ error: 'nf' }, 404);
  });
  await a.reload();
  await online(a).catch(() => a.waitForFunction(() => window.__board.provider?.synced));
  const problemsOf = (p) => p.evaluate(() => Array.from(window.__board.doc.getMap('strokes').values()).filter((it) => it.kind === 'problem'));
  await a.click('button[aria-label="Найти задачу в каталоге и положить условие на лист"]');
  await a.fill('.probsearch input', 'монополист');
  await a.waitForSelector('.probrow');
  check('поиск задачи показал строки каталога', (await a.locator('.probrow').count()) === 2);
  await a.locator('.probrow').first().click();
  await b.waitForFunction(() => Array.from(window.__board.doc.getMap('strokes').values()).some((it) => it.kind === 'problem')).then(
    () => check('карточка задачи доехала до соседа', true),
    () => check('карточка задачи доехала до соседа', false),
  );
  const card = (await problemsOf(b))[0] || {};
  check('у карточки есть текст, рисунок и высота', card.text === 'Монополист выбирает выпуск, где $MR = MC$. Верно ли?' && card.tex === 1 && card.figs?.length === 1 && card.h > 150,
    `${card.text} · рисунков ${card.figs?.length} · h ${card.h}`);
  check('после вставки панель карточки не лезет сама', !(await a.locator('.probpanel:not([hidden])').count()));
  await a.locator('.cardbtn').first().click();
  await a.waitForSelector('.probpanel:not([hidden]) .probopt');
  await a.locator('.probopt', { hasText: 'б' }).click();
  await a.click('.probpanel .probgo');
  await b.waitForFunction(() => Array.from(window.__board.doc.getMap('strokes').values()).some((it) => it.kind === 'problem' && it.res?.ok)).then(
    () => check('проверка теста: «верно» видно соседу', true),
    () => check('проверка теста: «верно» видно соседу', false),
  );
  check('проверка ушла с токеном CSRF и меткой', seen.csrf === 'tok123' && JSON.stringify(seen.labels) === '["б"]', `${seen.csrf} ${JSON.stringify(seen.labels)}`);
  await a.screenshot({ path: path.join(shotsDir, 'board-problem-test.png') });

  await a.click('button[aria-label="Найти задачу в каталоге и положить условие на лист"]');
  await a.fill('.probsearch input', 'налог');
  await a.waitForSelector('.probrow');
  // Глазик: условие с набранными формулами, задача ещё не на доске.
  const cardsBefore = (await problemsOf(a)).length;
  await a.locator('.probrow-look').nth(1).click();
  await a.waitForSelector('.probview:not([hidden]) .katex');
  check('глазик показывает условие, задача на доску не встала', /Найдите/.test(await a.textContent('.probview-body')) && (await problemsOf(a)).length === cardsBefore);
  check('в предпросмотре есть ссылка на сайт', /\/catalog\/problem\/7\/$/.test(await a.getAttribute('.probview .linkbtn', 'href')));
  await a.click('.probview button:has-text("Вставить на доску")');
  await b.waitForFunction(() => Array.from(window.__board.doc.getMap('strokes').values()).some((it) => it.kind === 'problem' && it.pid === 7));
  const open = (await problemsOf(b)).find((it) => it.pid === 7) || {};
  check('формулы карточки хранятся формулами', open.text === 'Спрос $Q_d = 100 - P$, $TC = Q^2$. Найдите $\\frac{P}{Q}$.', open.text);
  await a.locator(`.cardbtn[data-id="${open.id}"]`).click();
  await a.waitForSelector('.probpanel:not([hidden])');
  check('у карточки нет поля ответа и кнопки «На карточку», есть ссылка на сайт', !(await a.locator('.probpanel input, .probpanel button:has-text("На карточку")').count()) && (await a.locator('.probpanel a[href$="/catalog/problem/7/"]').count()) === 1);
  await a.click('.probpanel button:has-text("Проверить решение")');
  check('проверять нечего — подсказка, помощник не вызван', !seen.ask && /Решения пока нет/.test(await a.textContent('.toast')));
  await a.click('.probpanel button:has-text("Ответ и решение")');
  await a.waitForSelector('.sidewin:not([hidden]) .katex');
  const note = await a.textContent('.side-body');
  check('ответ из каталога открыт окном, формула набрана, соседу не видно', /Ответ:/.test(note) && !(await b.locator('.sidewin:not([hidden])').count()), note);
  await a.click('.side-head button');
  await a.screenshot({ path: path.join(shotsDir, 'board-problem-open.png') });


  // Графики сайта и таблицы с доски убраны (решение владельца 19.12).
  check('нет кнопок «График» и «Таблица»', (await a.locator('button[aria-label="Живой график на лист"], button[aria-label="Таблица на лист"]').count()) === 0);


  // Обвести кусок с карточкой задачи → «Проверь решение» → спросить ещё → на лист.
  await a.evaluate(() => window.__board.setTool('ask'));
  const askArea = await a.locator("#live").boundingBox();
  await a.mouse.move(askArea.x + 20, askArea.y + 20);
  await a.mouse.down();
  for (const [dx, dy] of [[700, 20], [700, 500], [20, 500], [20, 22]]) await a.mouse.move(askArea.x + dx, askArea.y + dy, { steps: 6 });
  await a.mouse.up();
  await a.waitForSelector('.askpanel:not([hidden]) button:has-text("Проверь решение")');
  await a.click('.askpanel button:has-text("Проверь решение")');
  await a.waitForSelector('.sidewin .askput');
  const reply = a.locator('.sidewin .askturn').first();
  check('помощник: ответ пришёл по частям, формулы набраны', /MR записан неверно/.test(await reply.textContent()) && (await reply.locator('.katex').count()) === 1);
  check('помощник: источник сноской, примечание видно', (await reply.locator('a.ref').getAttribute('href')) === 'https://example.org/mr' && /Проверил формулы/.test(await reply.textContent()));
  check('помощник: ушли картинка PNG, режим, номер задачи и CSRF', seen.ask?.png && seen.ask.mode === 'mistake' && seen.ask.pid > 0 && seen.ask.csrf === 'tok123' && seen.ask.stream === true, JSON.stringify(seen.ask));
  check('помощник: у соседа ответа нет, пока не положили', (await b.locator('.sidewin:not([hidden])').count()) === 0);
  check('помощник: после вопроса в руке снова перо', (await a.evaluate(() => window.__board.settings.kind)) !== 'ask');
  const win = await a.locator('.sidewin').boundingBox();
  check('помощник: окно крупное', win.width >= 380 && win.height >= 400, JSON.stringify(win));
  const firstAsk = seen.ask;
  await a.fill('.side-ask textarea', 'Почему?');
  await a.keyboard.press('Enter');
  await a.waitForFunction(() => document.querySelectorAll('.sidewin .askput').length === 2);
  check('помощник: «спросить ещё» — тот же разговор, картинка второй раз не ушла', seen.ask.mode === 'ask' && seen.ask.question === 'Почему?' && !seen.ask.png && seen.ask.thread === firstAsk.thread && seen.ask.turn !== firstAsk.turn, JSON.stringify(seen.ask));
  await a.locator('.sidewin .askput').first().click();
  await b.waitForFunction(() => Array.from(window.__board.doc.getMap('strokes').values()).some((it) => it.kind === 'ai')).then(
    () => check('помощник: ответ карточкой на листе у соседа', true),
    () => check('помощник: ответ карточкой на листе у соседа', false),
  );
  const aiCard = await b.evaluate(() => Array.from(window.__board.doc.getMap('strokes').values()).find((it) => it.kind === 'ai'));
  check('помощник: на листе формула цела, сносок нет', /\$MR = 100 - 2Q\$/.test(aiCard.text) && !/\[1\]/.test(aiCard.text) && aiCard.h > 60, aiCard.text);
  await a.screenshot({ path: path.join(shotsDir, 'board-ask.png') });


  // Итог урока: конспект и домашка по задачам с доски.
  await fromMore(a, 'Итог урока: конспект и домашка');
  await a.waitForSelector('.summary-slot');
  check('итог урока: четыре места домашки', (await a.locator('.summary-slot').count()) === 4);
  check('итог урока: запрос знает задачи доски', /42/.test(seen.hw?.ids || '') && /7/.test(seen.hw?.ids || ''), JSON.stringify(seen.hw));
  await a.click('.summary-slot button:has-text("Заменить")');
  check('итог урока: «Заменить» листает кандидатов', /№102/.test(await a.textContent('.summary-slots')));
  const [popup] = await Promise.all([ctxA.waitForEvent('page'), a.click('.summary button:has-text("Собрать работу на сайте")')]);
  check('итог урока: сборка работы открылась с задачами', /\/teacher\/work\/start\/\?ids=102,103,104$/.test(popup.url()), popup.url());
  await popup.close();
  await a.screenshot({ path: path.join(shotsDir, 'board-summary.png') });
  await a.keyboard.press('Escape');


  // Режим класса: учитель (A) раздаёт листы, ученик (B) переезжает на свой.
  await a.evaluate(() => window.__board.goPage(0));
  await fromMore(a, 'Режим класса: лист каждому ученику');
  const pagesBeforeClass = await a.evaluate(() => window.__board.pageCount());
  await a.click('.popover button[aria-label="Раздать каждому копию этого листа"]');
  await b.waitForFunction(() => window.__board.currentMeta().owner === window.__board.me().id, null, { timeout: 8000 }).then(
    () => check('режим класса: ученик сам переехал на свой лист', true),
    async () => check('режим класса: ученик сам переехал на свой лист', false, JSON.stringify(await b.evaluate(() => window.__board.currentMeta()))),
  );
  check('режим класса: листов стало на один больше', (await a.evaluate(() => window.__board.pageCount())) === pagesBeforeClass + 1);
  await a.waitForSelector('.classcard');
  check('режим класса: в сетке карточка ученика', (await a.locator('.classcard').count()) === 1);
  // Ученик пишет на своём листе — карточка у учителя оживает.
  const bArea = await b.locator('#live').boundingBox();
  await stroke(b, bArea.x + 300, bArea.y + 400, bArea.x + 500, bArea.y + 420, 10);
  await a.waitForFunction(() => /пишет сейчас/.test(document.querySelector('.classcard')?.textContent || ''), null, { timeout: 5000 }).then(
    () => check('режим класса: учитель видит, что ученик пишет', true),
    () => check('режим класса: учитель видит, что ученик пишет', false),
  );
  await a.screenshot({ path: path.join(shotsDir, 'board-class.png') });
  await a.click('.classgrid button:has-text("Вернуться к доске")');
  // Заморозка: ученик больше не может писать.
  await fromMore(a, 'Режим класса: лист каждому ученику');
  await a.click('.popover button[aria-label="Заморозить листы"]');
  await b.waitForFunction(() => window.__board.currentMeta().locked === true);
  const frozenBefore = await count(b);
  await stroke(b, bArea.x + 300, bArea.y + 480, bArea.x + 500, bArea.y + 490, 10);
  await b.waitForTimeout(300);
  check('режим класса: замороженный лист не правится', (await count(b)) === frozenBefore);


  // Запись урока: записать без звука, нарисовать, остановить, пересмотреть.
  await a.evaluate(() => window.__board.goPage(0));
  await fromMore(a, 'Запись урока: старт или прошлые записи');
  await a.click('.popover button[aria-label="Начать запись без звука"]');
  check('запись урока: идёт', await a.evaluate(() => window.__board.recording()));
  await a.evaluate(() => window.__board.setTool('pen'));
  const recArea = await a.locator('#live').boundingBox();
  await stroke(a, recArea.x + 200, recArea.y + 300, recArea.x + 400, recArea.y + 320, 10);
  await a.waitForTimeout(400);
  await stroke(a, recArea.x + 200, recArea.y + 360, recArea.x + 400, recArea.y + 380, 10);
  await a.waitForTimeout(300);
  await a.click('button[aria-label="Остановить запись урока"]');
  await a.waitForFunction(() => /сохранена/.test(document.querySelector('.toast')?.textContent || ''), null, { timeout: 10000 }).then(
    () => check('запись урока: сохранилась на сервере доски', true),
    async () => check('запись урока: сохранилась на сервере доски', false, await a.textContent('.toast')),
  );
  await fromMore(a, 'Запись урока: старт или прошлые записи');
  await a.waitForSelector('.reclist button');
  await a.locator('.reclist button').first().click();
  await a.waitForSelector('.player');
  const startCount = await a.evaluate(() => { window.__board.player.seek(0); return window.__board.player.count(); });
  const endCount = await a.evaluate(() => { window.__board.player.seek(1e9); return window.__board.player.count(); });
  check('запись урока: перемотка показывает доску до и после', endCount === startCount + 2, `${startCount} → ${endCount}`);
  await a.screenshot({ path: path.join(shotsDir, 'board-player.png') });
  await a.click('.player button:has-text("Закрыть")');

  // Личный слой: пометки «для себя» не уходят ни на сервер, ни соседу.
  await a.evaluate(() => window.__board.setTool('pen'));
  await fromMore(a, 'Мои пометки: видны только мне');
  await a.click('.popover button[aria-label="Писать для себя"]');
  check('личный слой: включён, лист в рамке', await a.evaluate(() => window.__board.privateMode() && document.getElementById('stage').classList.contains('private')));
  const sharedA = await count(a);
  const sharedB = await count(b);
  const privArea = await a.locator('#live').boundingBox();
  await stroke(a, privArea.x + 220, privArea.y + 420, privArea.x + 420, privArea.y + 440, 10);
  await a.waitForTimeout(700);
  check('личный слой: пометка легла в свой слой', (await a.evaluate(() => window.__board.privCount())) === 1);
  check('личный слой: общий документ не изменился', (await count(a)) === sharedA && (await count(b)) === sharedB, `${await count(a)}/${sharedA} ${await count(b)}/${sharedB}`);
  check('личный слой: соседу не пришло даже живой линии', (await b.evaluate(() => window.__board.remoteLiveCount())) === 0);
  await a.screenshot({ path: path.join(shotsDir, 'board-private.png') });
  await a.click('button[aria-label="Мои пометки: видны только мне"]');
  await a.click('.popover button[aria-label="Вернуться к общему листу"]');
  check('личный слой: вернулись к общему листу', !(await a.evaluate(() => window.__board.privateMode())));
  await fromMore(a, 'Мои пометки: видны только мне');
  await a.click('.popover button[aria-label="Скрыть или показать мои пометки"]');
  check('личный слой: пометки скрыты', !(await a.evaluate(() => window.__board.showPrivate())));
  await a.click('button[aria-label="Мои пометки: видны только мне"]');
  await a.click('.popover button[aria-label="Стереть все мои пометки"]');
  await a.click('.popover button[aria-label="Стереть все мои пометки"]');
  check('личный слой: стёрто одной кнопкой', (await a.evaluate(() => window.__board.privCount())) === 0);

  // Инструменты экономиста — на отдельной доске, двое участников.
  const econUrl = `http://127.0.0.1:${port}/board/?b=e2eecon01`;
  const ctxE = await browser.newContext({ viewport: { width: 1200, height: 860 } });
  const e1 = await ctxE.newPage();
  const e2 = await (await browser.newContext({ viewport: { width: 1200, height: 860 } })).newPage();
  for (const p of [e1, e2]) p.on('pageerror', (err) => errors.push(err.message));
  await e1.goto(econUrl);
  await e2.goto(econUrl);
  await online(e1);
  await online(e2);
  await e1.evaluate(() => window.__board.zoomTo(1, 500, 380));
  const eBox = await e1.locator('#live').boundingBox();
  const eCam = await e1.evaluate(() => window.__board.cam());
  const S = (x, y) => [eBox.x + (x - eCam.x) * eCam.z, eBox.y + (y - eCam.y) * eCam.z];
  const dragOn = async (p0, p1) => { await e1.mouse.move(...S(...p0)); await e1.mouse.down(); await e1.mouse.move(...S(...p1), { steps: 10 }); await e1.mouse.up(); };
  const tapAt = async (p0) => { await e1.mouse.move(...S(...p0)); await e1.mouse.down(); await e1.mouse.up(); };
  const itemsOf = (p, kind) => p.evaluate((k) => Array.from(window.__board.doc.getMap('strokes').values()).filter((it) => it.kind === k), kind);
  const order = await e1.evaluate(() => Array.from(document.querySelectorAll('#bar .group.tools button')).map((b) => b.getAttribute('aria-label')));
  const axesIdx = order.findIndex((t) => t.startsWith('Оси координат'));
  check('панель: десять инструментов, оси среди них', order.length === 10 && axesIdx >= 0, order.join(' | '));
  await e1.click('button[aria-label="Оси координат: тяните от начала координат"]');
  check('точка и площадь — рядом с осями, в строке настроек', JSON.stringify(await e1.locator('#options .group:first-child button').allTextContents()) === '["Оси","Точка","Площадь"]');
  await dragOn([200, 600], [700, 200]);
  await e1.evaluate(() => { window.__board.setTool('shape'); window.__board.settings.shape.shape = 'line'; });
  await dragOn([230, 260], [640, 560]);
  await dragOn([230, 560], [640, 260]);
  // Точка: нажали рядом с пересечением — встала ровно в него, проекции на оси.
  await e1.evaluate(() => window.__board.setTool('point'));
  await tapAt([441, 404]);
  const [ptA] = await itemsOf(e1, 'pt');
  const crossX = 230 + (410 * 150) / 300; // пересечение прямых: x = 435, y = 410
  check('точка прилипла к пересечению', ptA && Math.abs(ptA.x - crossX) < 1 && Math.abs(ptA.y - 410) < 1, JSON.stringify(ptA));
  check('точка опустила проекции на оси: Q*, P*, саму точку не подписываем', ptA?.ox === 200 && ptA?.oy === 600 && !ptA.label && ptA.lx === 'Q*' && ptA.ly === 'P*');
  await e2.waitForFunction(() => Array.from(window.__board.doc.getMap('strokes').values()).some((it) => it.kind === 'pt')).then(
    () => check('точка видна соседу', true),
    () => check('точка видна соседу', false),
  );
  // Подпись правится в панели.
  await e1.fill('input[aria-label="Подпись на горизонтальной оси"]', 'Q_1');
  await e1.press('input[aria-label="Подпись на горизонтальной оси"]', 'Enter');
  check('подпись точки правится', (await itemsOf(e1, 'pt'))[0]?.lx === 'Q_1');
  // Тащим точку вдоль — она снова липнет (к линии предложения), проекции остаются.
  await dragOn([435, 410], [522, 350]);
  const [ptB] = await itemsOf(e1, 'pt');
  check('точку можно перетащить, она осталась на осях', ptB && ptB.x > 500 && ptB.ox === 200, JSON.stringify(ptB));
  // Заливка: при первом выборе — объяснение справа сверху; три угла с привязкой, Enter.
  await e1.click('button[aria-label="Заливка площади: излишки, потери"]');
  await tapAt([203, 260]);
  await tapAt([201, 350]);
  await tapAt([ptB.x + 3, ptB.y - 2]);
  await e1.keyboard.press('Enter');
  const [areaItem] = await itemsOf(e1, 'area');
  check('заливка площади легла треугольником, угол на точке', areaItem?.pts.length === 6 && Math.abs(areaItem.pts[4] - ptB.x) < 1, JSON.stringify(areaItem?.pts));
  // Картинка на листе: над ней нет кнопок цвета; ластик стирает и её, но не
  // тогда, когда этим же движением стёр пометку поверх неё.
  const pngE = await e1.evaluate(async () => {
    const c = document.createElement('canvas');
    c.width = 200;
    c.height = 120;
    c.getContext('2d').fillRect(0, 0, 200, 120);
    const b = await new Promise((r) => c.toBlob(r, 'image/png'));
    return Array.from(new Uint8Array(await b.arrayBuffer()));
  });
  await e1.setInputFiles('input[type=file]', { name: 'photo.png', mimeType: 'image/png', buffer: Buffer.from(pngE) });
  await e1.waitForFunction(() => Array.from(window.__board.doc.getMap('strokes').values()).some((it) => it.kind === 'image'), null, { timeout: 10000 });
  // Ставим фото на свободное место листа, подальше от осей.
  await e1.evaluate(() => {
    const m = window.__board.doc.getMap('strokes');
    const it = Array.from(m.values()).find((x) => x.kind === 'image');
    m.set(it.id, { ...it, x: 740, y: 180, w: 200, h: 120 });
  });
  const [imgE] = await itemsOf(e1, 'image');
  await e1.evaluate(() => window.__board.setTool('lasso'));
  await tapAt([imgE.x + imgE.w / 2, imgE.y + imgE.h / 2]);
  check('тап выделил картинку', (await e1.evaluate(() => window.__board.selectionSize())) === 1);
  check('над картинкой нет кнопок цвета', (await e1.locator('.selmenu button[aria-label^="Перекрасить"]:visible').count()) === 0);
  // Ctrl+C, Ctrl+V — копия рядом.
  await e1.keyboard.press('Control+c');
  await e1.keyboard.press('Control+v');
  await e1.waitForFunction(() => Array.from(window.__board.doc.getMap('strokes').values()).filter((it) => it.kind === 'image').length === 2, null, { timeout: 3000 }).then(
    () => check('Ctrl+C, Ctrl+V скопировали картинку', true),
    () => check('Ctrl+C, Ctrl+V скопировали картинку', false),
  );
  await e1.keyboard.press('Delete');
  await e1.keyboard.press('Escape');
  // Пометка поверх фото и ластик по ней — фото остаётся.
  await e1.evaluate(() => window.__board.setTool('pen'));
  const midY = imgE.y + imgE.h / 2;
  await dragOn([imgE.x + 30, midY], [imgE.x + imgE.w - 30, midY]);
  await e1.evaluate(() => window.__board.setTool('eraser'));
  await dragOn([imgE.x + 20, midY], [imgE.x + imgE.w - 20, midY]);
  check('ластик стёр пометку, а фото под ней осталось', (await itemsOf(e1, 'image')).length === 1
    && !(await itemsOf(e1, undefined)).some((it) => !it.kind && it.pts[1] > imgE.y && it.pts[1] < imgE.y + imgE.h));
  await dragOn([imgE.x + 20, imgE.y + 20], [imgE.x + 60, imgE.y + 40]);
  check('ластик отдельным движением стёр фото', (await itemsOf(e1, 'image')).length === 0);
  // Текст тоже стирается ластиком.
  await e1.evaluate(() => window.__board.setTool('text'));
  await tapAt([760, 60]);
  await e1.keyboard.type('лишнее');
  await e1.keyboard.press('Escape');
  const [junk] = await itemsOf(e1, 'text');
  await e1.evaluate(() => window.__board.setTool('eraser'));
  await dragOn([junk.x + 5, junk.y + 10], [junk.x + 40, junk.y + 12]);
  check('ластик стирает текст', (await itemsOf(e1, 'text')).length === 0);
  // Текст с индексом и символ из панели.
  await e1.evaluate(() => window.__board.setTool('text'));
  await tapAt([760, 120]);
  await e1.keyboard.type('Q_d ');
  await e1.click('#options button[aria-label="Символы"]');
  await e1.click('.popover button[aria-label="Вставить Δ"]');
  await e1.keyboard.type('P');
  await e1.keyboard.press('Escape');
  const textItems = await itemsOf(e1, 'text');
  check('символ из панели вставился в текст', textItems.some((t) => t.text === 'Q_d ΔP'), JSON.stringify(textItems.map((t) => t.text)));
  // Лазерная указка: видна соседу, на листе ничего не остаётся.
  const laserBefore = await e1.evaluate(() => window.__board.strokeCount());
  await e1.evaluate(() => window.__board.setTool('laser'));
  await e1.mouse.move(...S(300, 700));
  await e1.mouse.down();
  for (let i = 1; i <= 10; i++) await e1.mouse.move(...S(300 + i * 20, 700 + (i % 2) * 10));
  await e2.waitForFunction(() => window.__board.laserCount() > 0, null, { timeout: 3000 }).then(
    () => check('лазерная указка видна соседу', true),
    () => check('лазерная указка видна соседу', false),
  );
  await e1.mouse.up();
  await e1.waitForTimeout(300);
  check('указка ничего не оставила на листе', (await e1.evaluate(() => window.__board.strokeCount())) === laserBefore);
  // Прямые как в GoodNotes: задержал перо — линия идеально прямая и дальше
  // тянется; вторая прямая от конца первой прилипает к нему и встаёт под прямым углом.
  await e1.evaluate(() => window.__board.setTool('pen'));
  const holdLine = async (p0, mid, p1) => {
    await e1.mouse.move(...S(...p0));
    await e1.mouse.down();
    for (let i = 1; i <= 12; i++) await e1.mouse.move(...S(p0[0] + ((mid[0] - p0[0]) * i) / 12, p0[1] + ((mid[1] - p0[1]) * i) / 12 + (i % 2 ? 2 : -2)));
    await e1.waitForTimeout(700);
    await e1.mouse.move(...S(...p1), { steps: 6 });
    await e1.mouse.up();
  };
  const lastInk = () => e1.evaluate(() => Array.from(window.__board.doc.getMap('strokes').values()).filter((it) => !it.kind).sort((u, v) => u.t - v.t).at(-1));
  await holdLine([720, 650], [820, 650], [900, 652]);
  const l1 = await lastInk();
  const n1 = l1.pts.length;
  check('прямая: после задержки идеально ровная и дотянута дальше', l1.st === 1 && l1.pts[1] === l1.pts[n1 - 2] && l1.pts[n1 - 3] > 890,
    JSON.stringify([l1.pts.slice(0, 2), l1.pts.slice(-3)]));
  await holdLine([906, 646], [904, 580], [908, 500]);
  const l2 = await lastInk();
  const n2 = l2.pts.length;
  check('вторая прямая прилипла к концу первой', Math.abs(l2.pts[0] - l1.pts[n1 - 3]) < 0.2 && Math.abs(l2.pts[1] - l1.pts[n1 - 2]) < 0.2,
    JSON.stringify(l2.pts.slice(0, 2)));
  check('и встала под прямым углом', Math.abs(l2.pts[n2 - 3] - l2.pts[0]) < 0.2, JSON.stringify(l2.pts.slice(-3)));
  // Сдвинули оси — точка перепривязалась к ним (проекции едут с осями).
  await e1.evaluate(() => window.__board.setTool('lasso'));
  await dragOn([200, 450], [240, 470]);
  const [ptMoved] = await itemsOf(e1, 'pt');
  check('сдвинули оси — проекции точки поехали за ними', ptMoved?.ox === 240 && ptMoved?.oy === 620, JSON.stringify(ptMoved && [ptMoved.ox, ptMoved.oy]));
  // Esc посреди перетаскивания — без ошибок, ничего не сдвинулось.
  const beforeEsc = (await itemsOf(e1, 'pt'))[0];
  await e1.mouse.move(...S(beforeEsc.x, beforeEsc.y));
  await e1.mouse.down();
  await e1.mouse.move(...S(beforeEsc.x + 30, beforeEsc.y + 30), { steps: 3 });
  await e1.keyboard.press('Escape');
  await e1.mouse.move(...S(beforeEsc.x + 60, beforeEsc.y + 60), { steps: 3 });
  await e1.mouse.up();
  check('Esc посреди перетаскивания: ничего не сдвинулось', (await itemsOf(e1, 'pt'))[0].x === beforeEsc.x);
  // «Отменить» — ровно один шаг: мою последнюю линию сдвинул сосед, моё более
  // старое действие от этого не отменяется.
  await e1.evaluate(() => { window.__board.setTool('shape'); window.__board.settings.shape.shape = 'rect'; });
  await dragOn([760, 380], [840, 430]);
  await e1.evaluate(() => window.__board.setTool('pen'));
  await dragOn([760, 460], [840, 470]);
  const mine = await lastInk();
  await e2.waitForFunction((id) => window.__board.doc.getMap('strokes').has(id), mine.id);
  await e2.evaluate((id) => {
    const m = window.__board.doc.getMap('strokes');
    const it = m.get(id);
    m.set(id, { ...it, pts: it.pts.map((v, i) => (i % 3 === 1 ? v + 20 : v)) });
  }, mine.id);
  await e1.waitForFunction((id) => window.__board.doc.getMap('strokes').get(id).pts[1] > 470, mine.id);
  await e1.keyboard.press('Control+z');
  check('«Отменить» не задело моё прежнее действие (прямоугольник на месте)',
    (await e1.evaluate(() => Array.from(window.__board.doc.getMap('strokes').values()).some((it) => it.shape === 'rect'))));
  // Режим «для себя»: вставленная картинка — только в моих пометках.
  await e1.evaluate(() => window.__board.setPrivate(true));
  const sharedBefore = await e1.evaluate(() => window.__board.strokeCount());
  await e1.setInputFiles('input[type=file]', { name: 'mine.png', mimeType: 'image/png', buffer: Buffer.from(pngE) });
  await e1.waitForFunction(() => window.__board.privCount() > 0, null, { timeout: 8000 }).catch(() => {});
  check('«для себя»: картинка легла в мои пометки, а не на общий лист',
    (await e1.evaluate(() => window.__board.privCount())) === 1 && (await e1.evaluate(() => window.__board.strokeCount())) === sharedBefore);
  await e1.evaluate(() => window.__board.setPrivate(false));
  await e1.screenshot({ path: path.join(shotsDir, 'board-econ.png') });

  // «Мои доски» (28.12): папки и доски хранятся в браузере, задача ложится под последней записью.
  const ctxS = await browser.newContext({ viewport: { width: 1280, height: 860 } });
  await ctxS.route('**/catalog/**', (route) => {
    const u = new URL(route.request().url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
    if (u.pathname === '/catalog/api/board-search/') return json({ results: [{ id: 7, title: 'Налог на монополиста', snippet: 'Спрос', difficulty: 4, topics: [], is_test: false }] });
    if (u.pathname === '/catalog/api/problem/7/') return json({ id: 7, title: 'Налог на монополиста', statement: 'Спрос $Q_d = 100 - P$, $TC = Q^2$. Найдите $P^*$.', statement_html: '', parts: [], difficulty: 4, is_test: false });
    return json({ error: 'nf' }, 404);
  });
  let s = await ctxS.newPage();
  s.on('pageerror', (err) => errors.push(err.message));
  await s.goto(`http://127.0.0.1:${port}/board/`);
  await s.waitForFunction(() => window.__board.provider?.synced && window.__board.pageCount() === 1);
  // Шапка и нижняя строка телефона помещаются целиком: листать вбок нечего.
  const wide = [];
  for (const w of [1180, 1024, 820, 744, 507, 390, 360]) {
    await s.setViewportSize({ width: w, height: 800 });
    await s.waitForTimeout(60);
    if (await s.evaluate(() => [...document.querySelectorAll('#bar, #tools')].some((x) => x.scrollWidth > x.clientWidth) || [...document.querySelectorAll('#bar button, #tools button')].some((x) => x.getBoundingClientRect().right > innerWidth + 0.5))) wide.push(w);
  }
  await s.setViewportSize({ width: 1100, height: 800 });
  check('шапка помещается без прокрутки от iPad до телефона', wide.length === 0, wide.join(', '));
  const room1 = new URL(s.url()).searchParams.get('b') || '';
  check('полка: доска без адреса получила свою комнату', /^[A-Za-z0-9_-]{6,64}$/.test(room1), room1.length);
  check('шапка: первая слева «Отменить», за ней «Вернуть» и название доски', JSON.stringify(await s.evaluate(() => [...document.querySelectorAll('#bar button')].slice(0, 3).map((b) => b.className || b.title))) === '["Отменить своё (Ctrl+Z)","Вернуть (Ctrl+Shift+Z)","shelfbtn"]');

  const sCards = () => s.evaluate(() => Array.from(window.__board.doc.getMap('strokes').values()).filter((it) => it.kind === 'problem').sort((p, q) => p.t - q.t));
  const sInsert = async () => {
    const n = (await sCards()).length;
    await s.click('button[aria-label="Найти задачу в каталоге и положить условие на лист"]');
    await s.fill('.probsearch input', 'налог');
    await s.waitForSelector('.probrow');
    await s.locator('.probrow').first().click();
    await s.waitForFunction((k) => Array.from(window.__board.doc.getMap('strokes').values()).filter((it) => it.kind === 'problem').length > k, n);
  };
  await sInsert();
  // Решение под первой задачей — настоящим пером.
  const [c1] = await sCards();
  await s.evaluate((y) => { window.__board.setTool('pen'); window.__board.zoomTo(1, 500, y); }, c1.y + c1.h + 60);
  const sBox = await s.locator('#live').boundingBox();
  const mid = [sBox.x + sBox.width / 2, sBox.y + sBox.height / 2];
  await s.mouse.move(mid[0] - 150, mid[1]);
  await s.mouse.down();
  await s.mouse.move(mid[0] + 150, mid[1] + 30, { steps: 12 });
  await s.mouse.up();
  await s.waitForFunction(() => Array.from(window.__board.doc.getMap('strokes').values()).some((it) => it.kind === 'ink' || (!it.kind && it.pts)));
  await sInsert();
  const [k1, k2] = await sCards();
  const ink = await s.evaluate(() => {
    const it = Array.from(window.__board.doc.getMap('strokes').values()).find((x) => x.pts && x.tool);
    const ys = it.pts.filter((_, i) => i % 3 === 1);
    return { page: it.page, top: Math.min(...ys), bottom: Math.max(...ys) };
  });
  check('две задачи легли одна под другой и не накрыли запись между ними',
    k1.page === ink.page && k2.page === ink.page && k1.y + k1.h < ink.top && k2.y > ink.bottom,
    `1: ${Math.round(k1.y)}–${Math.round(k1.y + k1.h)}, линия ${Math.round(ink.top)}–${Math.round(ink.bottom)}, 2: ${Math.round(k2.y)}`);
  const sCam = await s.evaluate(() => window.__board.cam());
  check('новая задача на экране', k2.y >= sCam.y && k2.y + k2.h <= sCam.y + sBox.height / sCam.z, `${Math.round(sCam.y)} против ${Math.round(k2.y)}`);
  await s.keyboard.press('Escape');

  // Полка: папка, переименовать, переложить, новая доска.
  await s.click('#bar .shelfbtn');
  await s.waitForSelector('.shelf:not([hidden]) .shelf-panel');
  check('полка открылась и честно говорит, где хранится список', /на этом устройстве/.test(await s.textContent('.shelf-note')));
  await s.click('.shelf-secondary');
  await s.fill('.shelf-card.folder .shelf-input', 'Уроки');
  await s.press('.shelf-card.folder .shelf-input', 'Enter');
  await s.click('.shelf-card.board.current .shelf-more');
  await s.click('.shelf-menu button:has-text("Переименовать")');
  await s.fill('.shelf-card.board .shelf-input', 'Монополия');
  await s.press('.shelf-card.board .shelf-input', 'Enter');
  await s.click('.shelf-card.board.current .shelf-more');
  check('в меню доски написано, что «убрать» не удаляет доску', /не удаляется/.test(await s.textContent('.shelf-menu')));
  await s.click('.shelf-menu button.sub:has-text("Уроки")');
  check('доска переехала в папку', (await s.locator('.shelf-card.board').count()) === 0 && /досок: 1/.test(await s.textContent('.shelf-card.folder')));
  check('имя комнаты на полке не показано', !(await s.textContent('.shelf')).includes(room1));
  await s.screenshot({ path: path.join(shotsDir, 'board-shelf.png') });
  // Меню «⋯» закрывается нажатием мимо; это нажатие не открывает чужую доску и не закрывает полку.
  await s.click('.shelf-card.folder .shelf-more');
  check('меню «⋯» открылось', (await s.locator('.shelf-menu').count()) === 1);
  await s.click('.shelf-title');
  check('меню «⋯» закрылось нажатием мимо', (await s.locator('.shelf-menu').count()) === 0);
  await s.click('.shelf-card.folder .shelf-more');
  await s.click('.shelf-card.folder', { position: { x: 12, y: 12 } });
  check('нажатие, которое закрыло меню, больше ничего не сделало',
    (await s.locator('.shelf-menu').count()) === 0 && (await s.textContent('.shelf-title')) === 'Мои доски');
  await s.click('.shelf-card.folder .shelf-more');
  await s.click('.shelf-card.folder .shelf-more');
  check('повторное нажатие на «⋯» тоже закрывает', (await s.locator('.shelf-menu').count()) === 0);

  // Новая доска: сначала название, открывается на месте, без перезагрузки страницы.
  await s.evaluate(() => { window.sameTab = true; });
  await s.click('.shelf-primary');
  await s.screenshot({ path: path.join(shotsDir, 'board-new.png') });
  await s.fill('.shelf-new input', 'Олигополия');
  await Promise.all([s.waitForURL((u) => u.searchParams.get('b') !== room1), s.press('.shelf-new input', 'Enter')]);
  await s.waitForFunction(() => window.__board.provider?.synced && window.__board.pageCount() === 1);
  check('новая доска создана под своим именем, и это видно',
    (await s.textContent('#bar .shelfbtn')).includes('Олигополия') && /«Олигополия» создана/.test(await s.textContent('.toast')) && (await s.locator('.shelf:not([hidden])').count()) === 0);
  check('доска сменилась без перезагрузки страницы', await s.evaluate(() => window.sameTab === true));
  check('на новой доске отменять нечего', await s.locator('#hist button').first().isDisabled());
  const room2 = new URL(s.url()).searchParams.get('b');
  check('«Новая доска» открыла чистую доску', room2 !== room1 && (await s.evaluate(() => window.__board.strokeCount())) === 0);

  // Правая кнопка (на Mac — нажать тачпад двумя пальцами и вести) двигает лист и ничего не рисует.
  await s.evaluate(() => window.__board.setTool('pen'));
  const cam0 = await s.evaluate(() => window.__board.cam());
  await s.mouse.move(mid[0], mid[1]);
  await s.mouse.down({ button: 'right' });
  await s.mouse.move(mid[0] - 40, mid[1] - 120, { steps: 6 });
  await s.mouse.up({ button: 'right' });
  const cam1 = await s.evaluate(() => window.__board.cam());
  check('правая кнопка двигает лист и не рисует', Math.abs((cam1.y - cam0.y) * cam0.z - 120) < 2 && (await s.evaluate(() => window.__board.strokeCount())) === 0,
    `${Math.round((cam1.y - cam0.y) * cam0.z)} px`);

  // Линия на новой доске остаётся на ней; «назад» возвращает прежнюю доску с её записями.
  await s.mouse.down();
  await s.mouse.move(mid[0] + 100, mid[1] + 20, { steps: 8 });
  await s.mouse.up();
  await s.waitForFunction(() => window.__board.strokeCount() === 1);
  await s.goBack();
  await s.waitForFunction((r) => window.__board.room() === r && window.__board.provider?.synced && window.__board.strokeCount() === 3, room1);
  check('кнопка «назад» вернула прежнюю доску с её записями', (await s.textContent('#bar .shelfbtn')).includes('Монополия'));
  // Сосед на прежней доске видит вернувшегося: присутствие ожило после переключения.
  const s2 = await ctxS.newPage();
  await s2.goto(`http://127.0.0.1:${port}/board/?b=${room1}`);
  await s2.waitForSelector('.person.other');
  check('после переключений сосед видит меня на доске', true);
  await s2.close();
  await s.goForward();
  await s.waitForFunction((r) => window.__board.room() === r && window.__board.strokeCount() === 1, room2);
  check('«вперёд» — снова новая доска со своей линией', true);

  // «Закрыл браузер»: новая вкладка без адреса открывает последнюю доску, полка на месте.
  await s.close();
  s = await ctxS.newPage();
  s.on('pageerror', (err) => errors.push(err.message));
  await s.goto(`http://127.0.0.1:${port}/board/`);
  await s.waitForFunction(() => window.__board.provider?.synced);
  check('без адреса открылась последняя доска', new URL(s.url()).searchParams.get('b') === room2);
  await s.click('#bar .shelfbtn');
  await s.click('.shelf-card.folder');
  check('после перезагрузки папка и доска на месте', (await s.textContent('.shelf-card.board')).includes('Монополия'));
  await Promise.all([s.waitForURL((u) => u.searchParams.get('b') === room1), s.click('.shelf-card.board:has-text("Монополия")')]);
  await s.waitForFunction(() => window.__board.provider?.synced && window.__board.strokeCount() === 3);
  check('доска из папки открылась со своими записями', (await s.textContent('#bar .shelfbtn')).includes('Монополия'));

  // Встроенная доска: страница сайта с доской под задачей.
  const hostPage = await ctxE.newPage();
  hostPage.on('pageerror', (err) => errors.push(err.message));
  await ctxE.route('**/catalog/api/problem/42/', (route) => route.fulfill({ status: 200, contentType: 'application/json',
    body: JSON.stringify({ id: 42, title: 'Монополист', statement: 'Спрос $Q_d = 100 - P$. Найдите $P^*$.', statement_html: '', parts: [], difficulty: 3, is_test: false }) }));
  await ctxE.route('**/task-host.html', (route) => route.fulfill({ status: 200, contentType: 'text/html',
    body: `<!doctype html><meta charset="utf-8"><body><script>window.msgs=[];addEventListener('message',(e)=>{if(e.origin===location.origin)window.msgs.push(e.data)});</script>
      <iframe id="b" src="/board/?b=e2eembed01&embed=1&problem=42" style="width:1000px;height:700px;border:0"></iframe></body>` }));
  await hostPage.goto(`http://127.0.0.1:${port}/task-host.html`);
  await hostPage.waitForFunction(() => window.msgs.some((m) => m.type === 'weco-board:ready'), null, { timeout: 8000 }).then(
    () => check('встроенная доска сообщила сайту, что готова', true),
    () => check('встроенная доска сообщила сайту, что готова', false),
  );
  const embFrame = hostPage.frameLocator('#b');
  const embFr = hostPage.frames().find((f) => f.url().includes('embed=1'));
  await embFr.waitForFunction(() => Array.from(window.__board.doc.getMap('strokes').values()).some((it) => it.kind === 'problem' && it.pid === 42), null, { timeout: 8000 }).then(
    () => check('встроенная доска: условие задачи на листе', true),
    () => check('встроенная доска: условие задачи на листе', false),
  );
  check('встроенная доска: нет режима класса, записи, ссылки и полки',
    (await embFrame.locator('button[aria-label="Режим класса: лист каждому ученику"]').count()) === 0
    && (await embFrame.locator('.shelfbtn').count()) === 0
    && (await embFrame.locator('button[aria-label="Скопировать ссылку на эту доску"]').count()) === 0);
  await embFrame.locator('#bar .morebtn').click();
  check('встроенная доска: в «Ещё» только лист, без раздела «Урок»', !/Урок|Запись|ученику/.test(await embFrame.locator('.popover').textContent()));
  await embFrame.locator('#bar .morebtn').click();
  check('меню «Ещё» закрывается своей же кнопкой', (await embFrame.locator('.popover').count()) === 0);
  const embBox = await embFrame.locator('#live').boundingBox();
  await embFr.evaluate(() => window.__board.setTool('pen'));
  await hostPage.mouse.move(embBox.x + 200, embBox.y + 450);
  await hostPage.mouse.down();
  await hostPage.mouse.move(embBox.x + 400, embBox.y + 480, { steps: 8 });
  await hostPage.mouse.up();
  await hostPage.waitForFunction(() => window.msgs.some((m) => m.type === 'weco-board:changed' && m.items >= 2), null, { timeout: 4000 }).then(
    () => check('встроенная доска сообщает сайту о правках', true),
    () => check('встроенная доска сообщает сайту о правках', false),
  );
  await hostPage.evaluate(() => document.getElementById('b').contentWindow.postMessage({ type: 'weco-board:snapshot', reqId: 'r1' }, location.origin));
  const embSnap = await hostPage.waitForFunction(() => window.msgs.find((m) => m.type === 'weco-board:snapshot' && m.reqId === 'r1'), null, { timeout: 8000 }).then((h) => h.jsonValue(), () => null);
  check('снимок решения для проверки: PNG листа', embSnap?.pages?.length === 1 && embSnap.pages[0].png.startsWith('data:image/png;base64,') && embSnap.pages[0].w > 100, JSON.stringify(embSnap && { n: embSnap.pages?.length, err: embSnap.error }));
  await hostPage.screenshot({ path: path.join(shotsDir, 'board-embed.png') });

  // Файл standalone.html во встроенном просмотрщике: адрес менять нельзя, хранилища нет,
  // формы и окна браузера запрещены. Доски всё равно создаются и переключаются.
  const fileHtml = fs.readFileSync(new URL('../public/standalone.html', import.meta.url), 'utf8');
  const v = await ctxE.newPage();
  await ctxE.route('**/viewer.html', (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<!doctype html><iframe id="f" sandbox="allow-scripts" style="width:1100px;height:760px;border:0"></iframe>' }));
  await v.goto(`http://127.0.0.1:${port}/viewer.html`);
  await v.evaluate((html) => { document.getElementById('f').src = URL.createObjectURL(new Blob([html], { type: 'text/html' })); }, fileHtml);
  await v.waitForSelector('#f');
  const vf = v.frameLocator('#f');
  await vf.locator('#bar .shelfbtn').waitFor();
  const vFrame = v.frames().find((f) => f !== v.mainFrame());
  await vFrame.waitForFunction(() => window.__board?.pageCount() === 1);
  await vFrame.evaluate(() => window.__board.setTool('pen'));
  const vLine = async (dy) => {
    const vb = await vf.locator('#live').boundingBox();
    await v.mouse.move(vb.x + 300, vb.y + dy);
    await v.mouse.down();
    await v.mouse.move(vb.x + 480, vb.y + dy + 20, { steps: 6 });
    await v.mouse.up();
  };
  await vLine(200);
  await vf.locator('#bar .shelfbtn').click();
  await vf.locator('.shelf-primary').click();
  await vf.locator('.shelf-new input').fill('Вторая');
  await vf.locator('.shelf-new .shelf-primary').click();
  await vFrame.waitForFunction(() => window.__board.pageCount() === 1 && window.__board.strokeCount() === 0);
  await vLine(260);
  await vLine(320);
  check('файл в просмотрщике: новая доска открылась, на ней можно писать',
    (await vf.locator('#bar .bname').textContent()) === 'Вторая' && (await vFrame.evaluate(() => window.__board.strokeCount())) === 2);
  await vf.locator('#bar .shelfbtn').click();
  await vf.locator('.shelf-card.board:not(.current)').click();
  check('файл в просмотрщике: прежняя доска на месте со своей линией', (await vFrame.evaluate(() => window.__board.strokeCount())) === 1);
  await vf.locator('#bar .askbtn').click();
  check('файл: «Спросить ИИ» говорит, что помощник работает на сайте', /на сайте/.test(await vf.locator('.toast').textContent()));
  await v.close();

  // Правки 28.12: масштаб, полоска настроек, ладонь.
  const z = await browser.newPage({ viewport: { width: 744, height: 1100 }, hasTouch: true });
  z.on('pageerror', (err) => errors.push(err.message));
  await z.goto(`http://127.0.0.1:${port}/board/?b=e2ezoom01`);
  await online(z);
  const zoomText = () => z.locator('.zoomctl button').nth(1).textContent();
  await z.click('.zoomctl button[aria-label="Приблизить"]');
  await z.waitForTimeout(80);
  const up = await zoomText();
  await z.click('.zoomctl button[aria-label="Приблизить"]');
  await z.click('.zoomctl button[aria-label="Масштаб 100 %"]');
  await z.waitForTimeout(80);
  check('масштаб: плюс меняет, касание процентов возвращает 100 %', up === '75%' && (await zoomText()) === '100%' && (await z.evaluate(() => window.__board.cam().z)) === 1, `${up} → ${await zoomText()}`);
  const rows = await z.evaluate(async () => {
    const out = {};
    for (const k of ['pen', 'pencil', 'marker', 'eraser', 'shape', 'axes', 'point', 'area', 'text', 'lasso', 'hand', 'laser']) {
      window.__board.setTool(k);
      await new Promise((ok) => setTimeout(ok));
      const o = document.getElementById('options');
      out[k] = o.hidden ? 0 : o.offsetHeight;
    }
    const b = document.getElementById('bar');
    return { out, bar: b.scrollWidth <= b.clientWidth, stage: document.getElementById('stage').offsetTop };
  });
  check('iPad стоя: панель целиком, настройки в одну строку, у руки, указки и выделения их нет',
    rows.bar && Object.values(rows.out).every((h) => h < 60) && !rows.out.hand && !rows.out.laser && !rows.out.lasso, JSON.stringify(rows));
  // Ладонь легла до пера, поползла, пока пишут, и задела кнопку панели.
  const palm = await z.evaluate(async () => {
    const live = document.getElementById('live');
    const pen = [...document.querySelectorAll('#bar button')].find((q) => q.getAttribute('aria-label') === 'Ластик');
    window.__board.setTool('pen');
    const ev = (el, type, pointerType, pointerId, x, y, extra = {}) => el.dispatchEvent(new PointerEvent(type, { pointerType, pointerId, clientX: x, clientY: y, pressure: 0.5, bubbles: true, cancelable: true, width: 30, height: 30, ...extra }));
    const cam = () => JSON.stringify(window.__board.cam());
    // Первое касание пером включает режим стилуса.
    ev(live, 'pointerdown', 'pen', 5, 300, 400);
    ev(live, 'pointermove', 'pen', 5, 340, 420);
    ev(live, 'pointerup', 'pen', 5, 340, 420);
    await new Promise((ok) => setTimeout(ok, 500));
    const start = cam();
    ev(live, 'pointerdown', 'touch', 7, 500, 700);
    ev(live, 'pointermove', 'touch', 7, 520, 760);
    ev(live, 'pointerdown', 'pen', 6, 300, 500);
    ev(live, 'pointermove', 'touch', 7, 560, 860);
    ev(live, 'pointermove', 'pen', 6, 380, 520);
    const during = cam();
    ev(document.querySelector('#bar .morebtn'), 'pointerdown', 'touch', 8, 600, 30);
    document.querySelector('#bar .morebtn').click();
    ev(live, 'pointerup', 'pen', 6, 380, 520);
    ev(live, 'pointermove', 'touch', 7, 600, 900);
    ev(live, 'pointerup', 'touch', 7, 600, 900);
    const canceled = !live.dispatchEvent(new Event('touchstart', { bubbles: true, cancelable: true }));
    return { still: start === during && start === cam(), menu: !!document.querySelector('.popover'), lines: window.__board.strokeCount(), canceled, eraser: !!pen };
  });
  check('ладонь на экране не двигает лист, не открывает меню и не мешает линии', palm.still && !palm.menu && palm.lines === 2 && palm.canceled, JSON.stringify(palm));
  check('подписи на доске нельзя выделить', await z.evaluate(() => {
    document.getSelection().selectAllChildren(document.body);
    return getComputedStyle(document.querySelector('.zoomctl button')).userSelect === 'none';
  }) && await z.evaluate(async () => { await new Promise((ok) => setTimeout(ok, 50)); return document.getSelection().isCollapsed; }));
  await z.close();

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
