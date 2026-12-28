// Ошибки, найденные аудитом доски 28.12.2026: личный слой, «Стереть всё»,
// замороженный лист, буфер, щипок любым инструментом, подсказки на телефоне.
// Каждая проверка на коде до правки падала.
// Запуск: npm run build && node tests/audit.e2e.mjs
// BOARD_ROOT — взять доску из другой папки (так проверяли, что тест ловит ошибку).

import { createRequire } from 'node:module';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const root = process.env.BOARD_ROOT || path.join(import.meta.dirname, '..');
const { createBoardServer } = await import(pathToFileURL(path.join(root, 'server/server.mjs')));
const require = createRequire(import.meta.url);
let playwright;
try {
  playwright = require('playwright');
} catch {
  playwright = createRequire('/usr/lib/node_modules/')('playwright');
}

const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-audit-'));
const board = createBoardServer({ port: 0, host: '127.0.0.1', dataDir });
const port = await board.listen();
const results = [];
const check = (name, ok, extra = '') => {
  results.push(!!ok);
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${extra ? ` — ${extra}` : ''}`);
};
// Проверка не дошла до конца — это тоже падение, а остальные идут дальше.
const part = async (name, fn) => {
  if (process.env.ONLY && !name.includes(process.env.ONLY)) return;
  try {
    await fn();
  } catch (err) {
    check(name, false, String(err.message).split('\n')[0]);
  }
};

const browser = await playwright.chromium.launch();
const errors = [];
const seen = { uploads: 0, ask: null, problemDelay: 0 };
let rooms = 0;
const newRoom = () => `audit${String(++rooms).padStart(4, '0')}`;
const open = async (room, opts = {}) => {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 860 }, permissions: ['clipboard-read', 'clipboard-write'], ...opts });
  ctx.setDefaultTimeout(6000);
  await ctx.route('**/api/upload/**', (route) => {
    seen.uploads++;
    return route.continue();
  });
  await ctx.route('**/catalog/**', async (route) => {
    const u = new URL(route.request().url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
    if (u.pathname === '/catalog/api/board-search/') return json({ results: [{ id: 7, title: 'Налог', snippet: 'Спрос', difficulty: 4, topics: [], is_test: false }] });
    if (u.pathname === '/catalog/api/problem/7/') {
      await new Promise((r) => setTimeout(r, seen.problemDelay));
      return json({ id: 7, title: 'Налог', statement: 'Спрос $Q = 100 - P$. Найдите $P$.', statement_html: '', parts: [], difficulty: 4, is_test: false });
    }
    if (u.pathname === '/catalog/api/board-ask/') {
      seen.ask = JSON.parse(route.request().postData());
      return route.fulfill({ status: 200, contentType: 'text/event-stream', body: `event: done\ndata: ${JSON.stringify({ reply: 'Верно.', sources: [], notes: [] })}\n\n` });
    }
    return json({ error: 'nf' }, 404);
  });
  const p = await ctx.newPage();
  p.on('pageerror', (e) => errors.push(e.message));
  await p.goto(`http://127.0.0.1:${port}/board/?b=${room}`);
  await p.waitForFunction(() => window.__board?.provider?.synced && window.__board.pageCount() >= 1);
  return p;
};
const line = async (p, x0, y0, x1, y1) => {
  await p.mouse.move(x0, y0);
  await p.mouse.down();
  await p.mouse.move((x0 + x1) / 2, (y0 + y1) / 2 + 9, { steps: 4 });
  await p.mouse.move(x1, y1, { steps: 4 });
  await p.mouse.up();
};
const counts = (p) => p.evaluate(() => ({ shared: window.__board.strokeCount(), mine: window.__board.privCount() }));
const same = async (name, p, shared, mine) => {
  await p.waitForFunction(([s, m]) => window.__board.strokeCount() === s && window.__board.privCount() === m, [shared, mine], { timeout: 4000 }).catch(() => {});
  const c = await counts(p);
  check(name, c.shared === shared && c.mine === mine, `общих ${c.shared}, личных ${c.mine}`);
};
const priv = (p, on) => p.evaluate((v) => window.__board.setPrivate(v), on);
const use = (p, kind) => p.evaluate((k) => window.__board.setTool(k), kind);
const pageMenu = async (p) => {
  await p.click('#bar .morebtn');
  await p.click('.popover button[aria-label="Фон доски, очистить"]');
};
const findProblem = async (p) => {
  await p.click('#bar .findbtn');
  await p.fill('.probsearch input', 'налог');
  await p.waitForSelector('.probrow');
};

try {
  // ---------- Личный слой не утекает на общий лист ----------
  await part('личный слой: картинка', async () => {
    const p = await open(newRoom());
    await priv(p, true);
    seen.uploads = 0;
    await p.evaluate(async () => {
      const c = document.createElement('canvas');
      c.width = c.height = 300;
      c.getContext('2d').fillRect(20, 20, 200, 200);
      const blob = await new Promise((ok) => c.toBlob(ok));
      const dt = new DataTransfer();
      dt.items.add(new File([blob], 'x.png', { type: 'image/png' }));
      document.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true }));
      window.__board.setPrivate(false); // вернулся на общий лист, пока картинка грузится
    });
    await same('картинка, вставленная «для себя», осталась в личном слое', p, 0, 1);
    check('личная картинка не ушла на сервер', seen.uploads === 0, `загрузок ${seen.uploads}`);
    await p.context().close();
  });

  await part('личный слой: задача', async () => {
    const p = await open(newRoom());
    await priv(p, true);
    await findProblem(p);
    seen.problemDelay = 400;
    await p.locator('.probrow').first().click();
    await priv(p, false);
    await same('задача, вставленная «для себя», осталась в личном слое', p, 0, 1);
    seen.problemDelay = 0;
    // «⋯» на личной карточке работает и с общего листа.
    await p.locator('.cardbtn').first().click();
    check('карточка из личного слоя открывается с общего листа', await p.locator('.probpanel:not([hidden])').waitFor().then(() => true, () => false));
    await p.context().close();
  });

  await part('личный слой: фигура по точкам и текст', async () => {
    const p = await open(newRoom());
    await priv(p, true);
    await use(p, 'area');
    for (const [x, y] of [[400, 300], [600, 300], [500, 450]]) {
      await p.mouse.click(x, y);
      await p.waitForTimeout(450);
    }
    await priv(p, false);
    await p.keyboard.press('Enter');
    await same('заливка, начатая «для себя», осталась в личном слое', p, 0, 1);
    await p.context().close();
  });

  await part('буфер: старое личное', async () => {
    const p = await open(newRoom());
    await priv(p, true);
    await line(p, 400, 300, 600, 320);
    await use(p, 'lasso');
    await p.keyboard.press('Control+a');
    await p.keyboard.press('Control+c');
    await p.waitForTimeout(150);
    await priv(p, false);
    await p.evaluate(() => navigator.clipboard.writeText('условие из чата'));
    await p.keyboard.press('Control+v');
    await p.waitForTimeout(300);
    await same('после копирования другого текста старые личные линии не вставляются', p, 0, 1);
    await priv(p, true);
    await p.keyboard.press('Control+a');
    await p.keyboard.press('Control+c');
    await p.waitForTimeout(150);
    await p.keyboard.press('Control+v');
    await same('обычное «копировать — вставить» работает', p, 0, 2);
    await p.context().close();
  });

  await part('картинка для помощника', async () => {
    const p = await open(newRoom());
    await findProblem(p);
    await p.locator('.probrow').first().click();
    await p.waitForSelector('.cardbtn');
    await priv(p, true);
    const b = await p.evaluate(() => {
      const it = [...window.__board.doc.getMap('strokes').values()][0];
      const c = window.__board.cam();
      const r = document.querySelector('#live').getBoundingClientRect();
      return { x: (it.x - c.x) * c.z + r.x, y: (it.y + it.h - c.y) * c.z + r.y };
    });
    await use(p, 'pen');
    for (let i = 0; i < 3; i++) await line(p, b.x + 30, b.y + 30 + i * 20, b.x + 260, b.y + 34 + i * 20);
    await priv(p, false);
    await p.locator('.cardbtn').first().click();
    seen.ask = null;
    await p.click('.probpanel button:has-text("Проверить решение")');
    for (let i = 0; i < 40 && !seen.ask; i++) await p.waitForTimeout(50);
    const dark = await p.evaluate(async (src) => {
      const img = new Image();
      img.src = src;
      await img.decode();
      const c = document.createElement('canvas');
      c.width = img.width;
      c.height = img.height;
      const g = c.getContext('2d');
      g.drawImage(img, 0, 0);
      const d = g.getImageData(0, 0, c.width, c.height).data;
      let n = 0;
      for (let i = 0; i < d.length; i += 4) if (d[i] < 120) n++;
      return n;
    }, seen.ask.image);
    check('«Проверить решение»: на картинке для помощника есть решение', dark > 300, `тёмных точек ${dark}`);
    await p.context().close();
  });

  // ---------- «Стереть всё» и замороженный лист ----------
  await part('стереть «для себя»', async () => {
    const p = await open(newRoom());
    await use(p, 'pen');
    await line(p, 300, 300, 500, 320);
    await line(p, 300, 360, 500, 380);
    await priv(p, true);
    await line(p, 300, 420, 500, 440);
    await pageMenu(p);
    await p.click('.popover button[aria-label="Очистить страницу"]');
    await same('«Стереть» в режиме «для себя» стирает только своё', p, 2, 0);
    await p.keyboard.press('Control+z');
    await same('и отменяется целиком', p, 2, 1);
    await priv(p, false);
    await pageMenu(p);
    await p.click('.popover button[aria-label="Очистить страницу"]');
    await same('на общем листе стирает общее', p, 0, 1);
    await line(p, 300, 500, 500, 520);
    await p.keyboard.press('Control+z');
    await same('новая линия отменяется отдельно от «Стереть»', p, 0, 1);
    await p.keyboard.press('Control+z');
    await same('«Стереть всё» отменяется целиком', p, 2, 1);
    await p.context().close();
  });

  await part('замороженный лист', async () => {
    const p = await open(newRoom());
    await use(p, 'pen');
    await line(p, 300, 300, 500, 320);
    await line(p, 300, 360, 500, 380);
    await use(p, 'lasso');
    await p.keyboard.press('Control+a');
    await p.keyboard.press('Control+c');
    await p.evaluate(() => {
      const m = window.__board.doc.getMap('pageMeta');
      const id = window.__board.doc.getArray('pages').get(0);
      const key = typeof id === 'string' ? id : id.id;
      m.set(key, { ...(m.get(key) || {}), locked: true, teacher: 'someone-else' });
    });
    check('лист заморожен', await p.evaluate(() => window.__board.currentMeta().locked === true));
    for (const [name, keys] of [['Delete', ['Delete']], ['выделить всё и Delete', ['Control+a', 'Delete']], ['Ctrl+Z', ['Control+z']], ['Ctrl+V', ['Control+v']], ['Ctrl+D', ['Control+a', 'Control+d']], ['стрелки', ['Control+a', 'ArrowRight']]]) {
      const was = await p.evaluate(() => JSON.stringify([...window.__board.doc.getMap('strokes').values()]));
      for (const k of keys) await p.keyboard.press(k);
      await p.waitForTimeout(200);
      const now = await p.evaluate(() => JSON.stringify([...window.__board.doc.getMap('strokes').values()]));
      check(`замороженный лист: ${name} ничего не меняет`, was === now);
    }
    await pageMenu(p);
    check('замороженный лист: «Стереть всё» недоступно', await p.locator('.popover button[aria-label="Очистить страницу"]').isDisabled());
    await p.context().close();
  });

  await part('надпись', async () => {
    const room = newRoom();
    const p = await open(room);
    const q = await open(room);
    await use(p, 'text');
    await p.mouse.click(500, 400);
    await p.keyboard.type('Спрос');
    await p.keyboard.press('Escape');
    await q.waitForFunction(() => window.__board.strokeCount() === 1);
    await p.mouse.click(520, 400);
    await p.waitForSelector('.texteditor');
    await q.evaluate(() => { const m = window.__board.doc.getMap('strokes'); m.delete([...m.keys()][0]); });
    await p.waitForFunction(() => window.__board.strokeCount() === 0);
    await p.keyboard.press('Escape');
    await p.waitForTimeout(200);
    await same('сосед стёр надпись — закрытый без правок редактор её не воскрешает', p, 0, 0);
    await p.context().close();
    await q.context().close();
  });

  // ---------- Щипок любым инструментом, телефон ----------
  await part('щипок', async () => {
    const p = await open(newRoom(), { viewport: { width: 1180, height: 760 }, hasTouch: true });
    const cdp = await p.context().newCDPSession(p);
    const touch = (type, pts) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: pts.map(([x, y], id) => ({ x, y, radiusX: 20, radiusY: 20, id })) });
    await use(p, 'pen');
    await line(p, 380, 400, 640, 400); // мышь, чтобы стилуса доска ещё не видела
    for (const kind of ['pen', 'pencil', 'marker', 'eraser', 'lasso', 'shape', 'axes', 'text', 'point', 'area', 'laser', 'ask', 'hand']) {
      await use(p, kind);
      await p.evaluate(() => window.__board.zoomTo(1, 0, 0));
      const was = await p.evaluate(() => JSON.stringify([...window.__board.doc.getMap('strokes').keys()]));
      await touch('touchStart', [[500, 400]]);
      await p.waitForTimeout(40);
      await touch('touchStart', [[500, 400], [600, 400]]);
      for (let i = 1; i <= 8; i++) {
        await touch('touchMove', [[500 - 12 * i, 400], [600 + 12 * i, 400]]);
        await p.waitForTimeout(16);
      }
      await touch('touchEnd', []);
      await p.waitForTimeout(60);
      const z = (await p.evaluate(() => window.__board.cam())).z;
      const now = await p.evaluate(() => JSON.stringify([...window.__board.doc.getMap('strokes').keys()]));
      const clean = was === now && !(await p.locator('.texteditor').count());
      check(`щипок с инструментом «${kind}» приближает и ничего не меняет`, z > 2.5 && z < 3.2 && clean, `масштаб ${z.toFixed(2)}${clean ? '' : ', доска изменилась'}`);
    }
    // Один палец по-прежнему работает: ставит точку, стирает, открывает текст.
    await p.evaluate(() => window.__board.zoomTo(1, 0, 0));
    const tap = async (x, y) => {
      await touch('touchStart', [[x, y]]);
      await p.waitForTimeout(40);
      await touch('touchEnd', []);
      await p.waitForTimeout(80);
    };
    await use(p, 'point');
    await tap(800, 200);
    await same('палец ставит точку', p, 2, 0);
    await use(p, 'eraser');
    await tap(800, 200);
    await same('палец стирает точку', p, 1, 0);
    await use(p, 'text');
    await tap(700, 250);
    check('палец открывает надпись, поле в фокусе', await p.evaluate(() => document.activeElement?.className === 'texteditor'));
    await p.context().close();
  });

  await part('телефон', async () => {
    const p = await open(newRoom(), { viewport: { width: 390, height: 844 }, hasTouch: true });
    await findProblem(p);
    await p.locator('.probrow').first().click();
    await p.waitForSelector('.cardbtn');
    const over = await p.evaluate(() => {
      const t = document.querySelector('.toast');
      const a = t.getBoundingClientRect();
      const hit = (sel) => [...document.querySelectorAll(sel)].some((e) => {
        const b = e.getBoundingClientRect();
        return b.width && a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
      });
      return { shown: !t.hidden && t.textContent.length > 10, tools: hit('#tools button'), options: hit('#options button') };
    });
    check('телефон: подсказка не закрывает инструменты', over.shown && !over.tools && !over.options, JSON.stringify(over));
    await p.context().close();
  });

  check('ошибок JavaScript нет', errors.length === 0, errors.join('; '));
} finally {
  await browser.close();
  await board.close();
  fs.rmSync(dataDir, { recursive: true, force: true });
}
const failed = results.filter((ok) => !ok).length;
console.log(`\nитог аудита: ${results.length - failed} из ${results.length}`);
process.exit(failed ? 1 : 0);
