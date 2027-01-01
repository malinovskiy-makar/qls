// Ошибки, найденные аудитом доски 28.12.2026: личный слой, «Стереть всё»,
// замороженный лист, буфер, щипок любым инструментом, подсказки на телефоне.
// Каждая проверка на коде до правки падала.
// Запуск: npm run build && node tests/audit.e2e.mjs
// BOARD_ROOT — взять доску из другой папки (так проверяли, что тест ловит ошибку).

import { createRequire } from 'node:module';
import fs from 'node:fs';
import os from 'node:os';
import net from 'node:net';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const root = process.env.BOARD_ROOT || path.join(import.meta.dirname, '..');
const { decodeRec, encodeRec, encodeLog } = await import(pathToFileURL(path.join(root, 'client/recording.js')));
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
    check(name, false, String(err.message).split('\n').slice(0, 4).join(' '));
  }
};

const browser = await playwright.chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
const errors = [];
const seen = { uploads: 0, ask: null, problemDelay: 0, uploadDelay: 0, search: null, askStatus: 200 };
let rooms = 0;
const newRoom = () => `audit${String(++rooms).padStart(4, '0')}`;
const open = async (room, opts = {}) => {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 860 }, permissions: ['clipboard-read', 'clipboard-write', 'microphone'], ...opts });
  ctx.setDefaultTimeout(6000);
  await ctx.route('**/api/upload/**', async (route) => {
    seen.uploads++;
    await new Promise((r) => setTimeout(r, seen.uploadDelay));
    return route.continue();
  });
  await ctx.route('**/catalog/**', async (route) => {
    const u = new URL(route.request().url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
    if (u.pathname === '/catalog/api/board-search/' && seen.search) {
      const { status = 200, body, delay = 0 } = seen.search(u.searchParams.get('q'));
      await new Promise((r) => setTimeout(r, delay));
      return json(body, status);
    }
    if (u.pathname === '/catalog/api/board-search/') return json({ results: [{ id: 7, title: 'Налог', snippet: 'Спрос', difficulty: 4, topics: [], is_test: false }] });
    if (u.pathname === '/catalog/api/problem/7/') {
      await new Promise((r) => setTimeout(r, seen.problemDelay));
      return json({ id: 7, title: 'Налог', statement: 'Спрос $Q = 100 - P$. Найдите $P$.', statement_html: '', parts: [], difficulty: 4, is_test: false });
    }
    if (u.pathname === '/catalog/api/board-ask/') {
      seen.ask = JSON.parse(route.request().postData());
      if (seen.askStatus !== 200) return json(seen.askData || {}, seen.askStatus);
      return route.fulfill({ status: 200, contentType: 'text/event-stream', body: seen.askBody || `event: done\ndata: ${JSON.stringify({ reply: 'Верно.', sources: [], notes: [] })}\n\n` });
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
    await p.evaluate(() => window.__board.doc.getMap('strokes').set('x', { kind: 'text', id: 'x', page: 'p1', x: 900, y: 900, text: 'сосед пишет', fs: 20, color: '#111827', t: 1 }));
    await p.waitForTimeout(100);
    check('сосед пишет — открытая карточка не закрывается', await p.locator('.probpanel').isVisible());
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

  // ---------- Запись урока ----------
  const recMenu = async (p, label) => {
    await p.click('#bar .morebtn');
    await p.click('.popover button[aria-label="Запись урока: старт или прошлые записи"]');
    if (label) await p.click(`.popover button[aria-label="${label}"]`);
  };
  const VOICE = 'Начать запись с голосом';
  const stopRec = (p) => p.click('button[aria-label="Остановить запись урока"]');
  const saved = (room) => {
    const dir = path.join(dataDir, 'rec', room);
    return fs.existsSync(dir) ? fs.readdirSync(dir).filter((f) => f.endsWith('.wrec')).map((f) => decodeRec(new Uint8Array(fs.readFileSync(path.join(dir, f))))) : [];
  };
  const waitSaved = async (p, room, n) => {
    for (let i = 0; i < 100 && saved(room).length < n; i++) await p.waitForTimeout(100);
    return saved(room);
  };

  await part('запись: сменили доску, пока спрашивали микрофон', async () => {
    const p = await open(newRoom());
    await p.evaluate(() => {
      const md = navigator.mediaDevices;
      const real = md.getUserMedia.bind(md);
      window.tracks = [];
      md.getUserMedia = async (o) => {
        await new Promise((ok) => { window.allowMic = ok; });
        const s = await real(o);
        window.tracks.push(...s.getTracks());
        return s;
      };
    });
    await recMenu(p, VOICE);
    await p.waitForFunction(() => window.allowMic);
    await p.click('#bar .shelfbtn');
    await p.locator('button', { hasText: 'Новая доска' }).first().click();
    const was = await p.evaluate(() => window.__board.room());
    await p.click('button:has-text("Создать и открыть")');
    await p.waitForFunction((r) => window.__board.room() !== r && window.__board.provider?.synced, was);
    await p.evaluate(() => window.allowMic());
    await p.waitForFunction(() => window.tracks.length > 0);
    await p.waitForTimeout(300);
    const st = await p.evaluate(() => ({ rec: window.__board.recording(), live: window.tracks.filter((t) => t.readyState === 'live').length }));
    check('сменили доску на вопросе о микрофоне — чужая доска не пишется, микрофон отпущен', !st.rec && st.live === 0, JSON.stringify(st));
    await p.context().close();
  });

  await part('запись: конец звука', async () => {
    const room = newRoom();
    const p = await open(room);
    await recMenu(p, VOICE);
    await p.waitForFunction(() => window.__board.recording());
    await p.waitForTimeout(700); // меньше секунды: весь звук приходит последним куском
    await stopRec(p);
    const [rec] = await waitSaved(p, room, 1);
    check('последний кусок звука не теряется', rec?.audio.length > 500, `звук ${rec?.audio.length} байт`);

    // Звук кончился раньше доски: просмотр идёт дальше по своим часам.
    const other = newRoom();
    const long = encodeRec({ title: 'Урок', startedAt: 1, dur: 60000, audioMime: rec.header.audioMime }, encodeLog(rec.log), rec.audio.length ? rec.audio : new Uint8Array([1]));
    await fetch(`http://127.0.0.1:${port}/board/api/rec/${other}`, { method: 'POST', body: long });
    const q = await open(other);
    await recMenu(q);
    await q.locator('.reclist button').first().click();
    await q.click('.player-play');
    await q.waitForTimeout(2600);
    const at = await q.evaluate(() => Number(document.querySelector('.player input[type=range]').value));
    check('звук кончился раньше — просмотр идёт дальше', at > 1800, `через 2,6 с просмотр на ${Math.round(at)} мс`);
    // А тут дорожка оборвана: звук замер и о конце не сообщил (так делает Safari).
    await q.evaluate(() => {
      const real = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'currentTime');
      const t0 = performance.now();
      Object.defineProperty(HTMLMediaElement.prototype, 'currentTime', { set: real.set, get: () => Math.min(0.5, (performance.now() - t0) / 1000) });
      HTMLMediaElement.prototype.play = async () => {};
    });
    await q.click('.player .classgrid-head .probgo');
    await recMenu(q);
    await q.locator('.reclist button').first().click();
    await q.click('.player-play');
    await q.waitForTimeout(3000);
    const at2 = await q.evaluate(() => Number(document.querySelector('.player input[type=range]').value));
    check('звук замер без сигнала о конце — просмотр идёт дальше', at2 > 1200, `через 3 с просмотр на ${Math.round(at2)} мс`);
    await q.context().close();
    await p.context().close();
  });

  await part('запись: нет сети', async () => {
    const room = newRoom();
    const p = await open(room);
    await use(p, 'pen');
    await recMenu(p, 'Начать запись без звука');
    await line(p, 300, 300, 500, 320);
    await p.context().route('**/api/rec/**', (route) => (route.request().method() === 'POST' ? route.abort() : route.continue()));
    await stopRec(p);
    await p.waitForTimeout(700);
    await p.reload();
    await p.waitForFunction(() => window.__board?.provider?.synced);
    await recMenu(p);
    await p.waitForSelector('.reclist button, .reclist .muted:not(:text("Загружаю"))');
    check('запись без сети видна в списке', /ждёт отправки/.test(await p.textContent('.reclist')), await p.textContent('.reclist'));
    await p.context().unroute('**/api/rec/**');
    await p.evaluate(() => window.dispatchEvent(new Event('online')));
    const list = await waitSaved(p, room, 1);
    check('сеть вернулась — запись ушла на сервер целиком', list.length === 1 && list[0].log.length > 1, `записей ${list.length}`);
    await p.context().close();
  });

  await part('запись: закрыли вкладку', async () => {
    const room = newRoom();
    const p = await open(room);
    await use(p, 'pen');
    await recMenu(p, 'Начать запись без звука');
    await line(p, 300, 300, 500, 320);
    await p.waitForTimeout(3400);
    const ctx = p.context();
    await p.close();
    const q = await ctx.newPage();
    await q.goto(`http://127.0.0.1:${port}/board/?b=${room}`);
    await q.waitForFunction(() => window.__board?.provider?.synced);
    // «Прошло три минуты»: запись больше никто не ведёт.
    await q.evaluate(() => new Promise((ok) => {
      const o = indexedDB.open('weco-board-rec');
      o.onsuccess = () => {
        if (!o.result.objectStoreNames.contains('recs')) return ok();
        const st = o.result.transaction('recs', 'readwrite').objectStore('recs');
        st.getAll().onsuccess = (ev) => { for (const r of ev.target.result) st.put({ ...r, beat: 0 }); ok(); };
      };
    }));
    await q.evaluate(() => window.dispatchEvent(new Event('online')));
    const list = await waitSaved(q, room, 1);
    check('вкладку закрыли посреди урока — записанное дошло', list.length === 1 && list[0].log.length > 1, `записей ${list.length}`);
    await ctx.close();
  });

  // ---------- Список досок ----------
  await part('полка: две вкладки', async () => {
    const p = await open(newRoom());
    const q = await p.context().newPage();
    await q.goto(`http://127.0.0.1:${port}/board/?b=${newRoom()}`);
    await q.waitForFunction(() => window.__board?.provider?.synced);
    const create = async (w, name) => {
      const was = await w.evaluate(() => window.__board.room());
      await w.locator('button', { hasText: 'Новая доска' }).first().click();
      await w.fill('.shelf-new .shelf-input', name);
      await w.click('button:has-text("Создать и открыть")');
      await w.waitForFunction((r) => window.__board.room() !== r && window.__board.provider?.synced, was);
    };
    await p.click('#bar .shelfbtn'); // список открыт в первой вкладке…
    await q.click('#bar .shelfbtn');
    await create(q, 'Из второй'); // …а доску создали во второй
    await create(p, 'Из первой');
    const names = await p.evaluate(() => JSON.parse(localStorage.getItem('weco-board-shelf')).boards.map((b) => b.name));
    check('доска, созданная в другой вкладке, не пропадает из списка', names.includes('Из второй') && names.includes('Из первой'), names.join(' | '));
    await p.context().close();
  });

  await part('полка: телефон', async () => {
    const p = await open(newRoom(), { viewport: { width: 390, height: 844 } });
    await p.evaluate(() => {
      const s = JSON.parse(localStorage.getItem('weco-board-shelf'));
      s.folders = [{ id: 'f1', name: 'Щ'.repeat(80) }, { id: 'f2', name: 'Вторая' }];
      localStorage.setItem('weco-board-shelf', JSON.stringify(s));
    });
    await p.click('#bar .shelfbtn');
    await p.locator('.shelf-card.board .shelf-more').first().click();
    const box = await p.evaluate(() => {
      const m = document.querySelector('.shelf-menu');
      const r = m.getBoundingClientRect();
      return { l: Math.round(r.left), r: Math.round(r.right), cut: [...m.querySelectorAll('button')].some((b) => b.scrollWidth > b.clientWidth + 1 || b.getBoundingClientRect().right > r.right + 1) };
    });
    check('меню доски на телефоне помещается на экран, длинное название целиком', box.l >= 0 && box.r <= 390 && !box.cut, JSON.stringify(box));
    await p.context().close();
  });

  // ---------- Урок вдвоём ----------
  const setMe = (p, name) => p.evaluate((n) => {
    localStorage.setItem('weco-board-me', JSON.stringify({ name: n, color: '#2563eb', id: `u-${n}` }));
  }, name).then(() => p.reload()).then(() => p.waitForFunction(() => window.__board?.provider?.synced));

  await part('урок: следование и свой лист', async () => {
    const room = newRoom();
    const t = await open(room);
    await setMe(t, 'teacher');
    const s = await open(room);
    await setMe(s, 'student');
    await t.waitForFunction(() => document.querySelectorAll('#people .person.other').length === 1);
    await use(t, 'pen');
    await line(t, 400, 300, 700, 330);
    await s.waitForFunction(() => window.__board.strokeCount() === 1);

    // «Все ко мне», учитель обновил страницу — ученик по-прежнему за ним.
    await t.click('#bar .morebtn');
    await t.click('.popover button[aria-label^="Позвать всех"]');
    await s.waitForFunction(() => window.__board.following() != null);
    await t.reload();
    await t.waitForFunction(() => window.__board?.provider?.synced);
    await s.waitForTimeout(500);
    await t.evaluate(() => window.__board.zoomTo(1.5, 3000, 2000));
    await s.waitForFunction(() => Math.abs(window.__board.cam().x + innerWidth / window.__board.cam().z / 2 - 3000) < 60, null, { timeout: 4000 }).catch(() => {});
    const cx = await s.evaluate(() => { const c = window.__board.cam(); return Math.round(c.x + innerWidth / c.z / 2); });
    check('учитель обновил страницу — ученик по-прежнему следует за ним', Math.abs(cx - 3000) < 60, `середина экрана ученика ${cx}`);

    // Раздали листы; учитель обновил страницу — «не начал», а не «пишет сейчас».
    await t.evaluate(() => window.__board.zoomTo(1, 500, 300));
    await t.waitForTimeout(300);
    await t.click('#bar .morebtn');
    await t.click('.popover button[aria-label="Режим класса: лист каждому ученику"]');
    await t.click('.popover button[aria-label="Раздать каждому копию этого листа"]');
    await s.waitForFunction(() => window.__board.currentMeta().owner === window.__board.me().id);
    await t.reload();
    await t.waitForFunction(() => window.__board?.provider?.synced);
    await t.click('#bar .morebtn');
    await t.click('.popover button[aria-label="Режим класса: лист каждому ученику"]');
    await t.click('.popover button[aria-label="Сетка класса"]');
    const st = await t.textContent('.classcard');
    check('учитель обновил страницу — ученик, который не писал, «не начал»', /не начал/.test(st), st);

    // Ученик обновил страницу — на свой лист есть дорога.
    await s.reload();
    await s.waitForFunction(() => window.__board?.provider?.synced);
    const back = s.locator('.fieldnav button', { hasText: 'Мой лист' });
    await back.click();
    check('ученик после обновления возвращается на свой лист', await s.evaluate(() => window.__board.currentMeta().owner === window.__board.me().id));
    await use(s, 'pen');
    await line(s, 400, 420, 600, 430);
    await t.waitForFunction(() => /пишет сейчас/.test(document.querySelector('.classcard').textContent), null, { timeout: 5000 }).catch(() => {});
    check('ученик пишет — учитель видит «пишет сейчас»', /пишет сейчас/.test(await t.textContent('.classcard')));
    await t.context().close();
    await s.context().close();
  });

  await part('перо: потерянный конец линии', async () => {
    const p = await open(newRoom());
    await use(p, 'pen');
    const pen = (type, id, x, y) => p.evaluate(([t, i, x0, y0]) => document.querySelector('#live').dispatchEvent(new PointerEvent(t, { pointerId: i, pointerType: 'pen', clientX: x0, clientY: y0, buttons: 1, pressure: 0.5, bubbles: true })), [type, id, x, y]);
    await pen('pointerdown', 11, 300, 300);
    for (let i = 1; i < 8; i++) await pen('pointermove', 11, 300 + i * 20, 300);
    // pointerup не пришёл: вмешался жест системы. Пишут дальше.
    await pen('pointerdown', 12, 300, 400);
    for (let i = 1; i < 8; i++) await pen('pointermove', 12, 300 + i * 20, 400);
    await pen('pointerup', 12, 440, 400);
    await same('линия, конец которой потерялся, сохранилась', p, 2, 0);
    await p.context().close();
  });

  await part('PDF: широкая надпись', async () => {
    const p = await open(newRoom());
    await p.evaluate(() => window.__board.doc.getMap('strokes').set('w', { kind: 'text', id: 'w', page: 'p1', x: 0, y: 0, text: 'Ш'.repeat(16), fs: 40, color: '#111827', t: 1 }));
    const r = await p.evaluate(async () => {
      const g = document.createElement('canvas').getContext('2d');
      const [s] = await window.__board.snapshot();
      const img = new Image();
      img.src = s.png;
      await img.decode();
      const c = document.createElement('canvas');
      c.width = img.width;
      c.height = img.height;
      const q = c.getContext('2d');
      q.drawImage(img, 0, 0);
      const d = q.getImageData(0, 0, c.width, c.height).data;
      let x1 = 0;
      let x0 = 1e9;
      for (let i = 0; i < d.length; i += 4) if (d[i] < 90) { const x = (i / 4) % c.width; x0 = Math.min(x0, x); x1 = Math.max(x1, x); }
      g.font = `40px ${getComputedStyle(document.body).fontFamily}`;
      return { drawn: x1 - x0, box: window.__board.textBox({ text: 'Ш'.repeat(16), fs: 40, x: 0, y: 0 }).w };
    });
    check('широкая надпись в PDF целиком', r.drawn > 16 * 40 * 0.62 && r.box >= r.drawn, JSON.stringify(r));
    await p.context().close();
  });

  // ---------- Второй проход аудита ----------
  const inks = (p) => p.evaluate(() => [...window.__board.doc.getMap('strokes').values()]);
  const all = async (p) => { await use(p, 'lasso'); await p.keyboard.press('Control+a'); await p.waitForSelector('.selmenu:not([hidden])'); };
  // Точка доски → точка экрана.
  const spot = (p, x, y) => p.evaluate(([px, py]) => {
    const c = window.__board.cam();
    const r = document.querySelector('#live').getBoundingClientRect();
    return { x: (px - c.x) * c.z + r.left, y: (py - c.y) * c.z + r.top };
  }, [x, y]);

  await part('выделение: меню на телефоне', async () => {
    const p = await open(newRoom(), { viewport: { width: 390, height: 844 } });
    await use(p, 'pen');
    await line(p, 45, 500, 45, 250);
    await line(p, 45, 500, 330, 500);
    await line(p, 83, 260, 312, 465);
    await all(p);
    const r = await p.evaluate(() => [...document.querySelectorAll('.selmenu button:not([hidden])')].map((b) => b.getBoundingClientRect()).every((b) => b.left >= 0 && b.right <= innerWidth && b.top >= 0 && b.bottom <= innerHeight));
    check('все кнопки меню выделенного на экране', r);
    await p.click('.selmenu button[aria-label="Удалить выделенное"]');
    await same('корзина на телефоне нажимается', p, 0, 0);
    await p.context().close();
  });

  await part('выделение: Shift внутри рамки', async () => {
    const p = await open(newRoom());
    await use(p, 'pen');
    await line(p, 300, 300, 700, 300);
    await line(p, 300, 500, 700, 500);
    await use(p, 'lasso');
    await p.mouse.click(300, 300);
    await p.keyboard.down('Shift');
    await p.mouse.click(300, 500);
    await p.mouse.click(300, 300);
    await p.keyboard.up('Shift');
    await p.keyboard.press('Delete');
    await same('Shift снимает выделение с одной линии, Delete стирает только вторую', p, 1, 0);
    const left = (await inks(p))[0];
    check('осталась первая линия', left && (await spot(p, left.pts[0], left.pts[1])).y < 350);
    await p.context().close();
  });

  await part('выделение: размер плоской линии', async () => {
    const p = await open(newRoom());
    await use(p, 'pen');
    await p.mouse.move(300, 400);
    await p.mouse.down();
    await p.mouse.move(700, 400, { steps: 8 });
    await p.mouse.up();
    await all(p);
    const len = async () => { const { pts } = (await inks(p))[0]; return Math.abs(pts.at(-3) - pts[0]); };
    const was = await len();
    const b = await p.evaluate(() => window.__board.selectionBox());
    const k = await spot(p, b.x + b.w, b.y + b.h);
    await p.mouse.move(k.x, k.y);
    await p.mouse.down();
    await p.mouse.move(k.x + 16, k.y + 14, { steps: 4 });
    await p.mouse.up();
    const now = await len();
    check('уголок на 16 точек меняет длину на чуть-чуть', now > was && now < was * 1.12, `${Math.round(was)} → ${Math.round(now)}`);
    await p.context().close();
  });

  await part('выделение: меню у верхнего края', async () => {
    const p = await open(newRoom());
    await use(p, 'pen');
    await line(p, 420, 170, 611, 180);
    await all(p);
    await p.mouse.move(500, 500);
    await p.mouse.wheel(0, 100);
    await p.waitForTimeout(300);
    const r = await p.evaluate(() => {
      const b = window.__board.selectionBox();
      const c = window.__board.cam();
      const top = document.querySelector('#live').getBoundingClientRect().top;
      const m = document.querySelector('.selmenu').getBoundingClientRect();
      const [y0, y1] = [(b.y - c.y) * c.z + top, (b.y + b.h - c.y) * c.z + top];
      return { apart: m.top >= y1 || m.bottom <= y0, m: [m.top, m.bottom], line: [y0, y1] };
    });
    check('меню не закрывает выделенное у верхнего края', r.apart, JSON.stringify(r));
    await p.context().close();
  });

  await part('точка на осях', async () => {
    const room = newRoom();
    const p = await open(room);
    const put = (list) => p.evaluate((items) => {
      const { doc } = window.__board;
      for (const it of items) doc.getMap('strokes').set(it.id, { page: doc.getArray('pages').get(0), t: 1, color: '#111', size: 2.5, ...it });
    }, list);
    const c = await p.evaluate(() => { const v = window.__board.cam(); return { x: v.x, y: v.y, z: v.z }; });
    const at = (x, y) => ({ x: c.x + x / c.z, y: c.y + y / c.z });
    const [o, e] = [at(200, 600), at(800, 200)];
    await put([{ id: 'ax', kind: 'shape', shape: 'axes', x0: o.x, y0: o.y, x1: e.x, y1: e.y }]);
    const q = at(400, 400);
    await put([{ id: 'pt', kind: 'pt', x: q.x, y: q.y, ox: o.x, oy: o.y, fs: 18, label: '' }]);
    const from = await spot(p, q.x, q.y);
    await use(p, 'lasso');
    await p.mouse.move(from.x, from.y);
    await p.mouse.down();
    await p.mouse.move(from.x + 150, from.y - 60, { steps: 5 });
    await p.mouse.up();
    const pt = () => p.evaluate(() => window.__board.doc.getMap('strokes').get('pt'));
    let v = await pt();
    check('перенесли точку мышкой — пунктиры идут к осям', Math.abs(v.x - q.x) > 100 && Math.abs(v.ox - o.x) < 0.1 && Math.abs(v.oy - o.y) < 0.1, `${v.ox - o.x}, ${v.oy - o.y}`);
    const f2 = await spot(p, v.x, v.y);
    await p.mouse.move(f2.x, f2.y);
    await p.mouse.down();
    await p.mouse.move(f2.x + 500, f2.y, { steps: 5 });
    await p.mouse.up();
    v = await pt();
    check('унесли точку от осей — пунктиров в пустоту нет', v.ox === undefined);

    await p.evaluate(() => { const m = window.__board.doc.getMap('strokes'); m.delete('ax'); m.delete('pt'); });
    await priv(p, true);
    await use(p, 'axes');
    const [a0, a1] = [await spot(p, o.x, o.y), await spot(p, e.x, e.y)];
    await p.mouse.move(a0.x, a0.y);
    await p.mouse.down();
    await p.mouse.move(a1.x, a1.y, { steps: 5 });
    await p.mouse.up();
    await same('личные оси нарисованы', p, 0, 1);
    await priv(p, false);
    await use(p, 'point');
    const s = await spot(p, q.x, q.y);
    await p.mouse.click(s.x, s.y);
    const shared = (await inks(p)).find((it) => it.kind === 'pt');
    check('общая точка не ссылается на личные оси', shared && shared.ox === undefined);
    await p.context().close();
  });

  await part('буфер: соседняя вкладка', async () => {
    const p = await open(newRoom());
    await use(p, 'pen');
    await line(p, 300, 300, 700, 330);
    await all(p);
    await p.keyboard.press('Control+c');
    const q = await p.context().newPage();
    await q.goto(`http://127.0.0.1:${port}/board/?b=${newRoom()}`);
    await q.waitForFunction(() => window.__board?.provider?.synced && window.__board.pageCount() >= 1);
    await q.keyboard.press('Control+v');
    await same('скопированное вставляется в доску в соседней вкладке', q, 1, 0);
    await q.evaluate(() => navigator.clipboard.writeText('чужой текст'));
    await q.reload();
    await q.waitForFunction(() => window.__board?.provider?.synced && window.__board.strokeCount() === 1);
    await q.keyboard.press('Control+v');
    await q.waitForTimeout(300);
    await same('скопировали другое — старые линии не вставляются', q, 1, 0);
    await p.context().close();
  });

  await part('клавиши и надпись', async () => {
    const room = newRoom();
    const p = await open(room);
    await use(p, 'pen');
    await p.evaluate(() => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'у', code: 'KeyE', bubbles: true })));
    check('клавиша E в русской раскладке берёт ластик', await p.evaluate(() => document.querySelector('#live').dataset.tool === 'eraser'));
    await use(p, 'text');
    await p.focus('#live');
    await p.keyboard.press('Enter');
    await p.keyboard.type('Спрос');
    await p.keyboard.press('Escape');
    await same('надпись ставится без мыши: T, Enter', p, 1, 0);
    const n = await open(room);
    await same('сосед видит надпись', n, 1, 0);
    const it = (await inks(p))[0];
    const s = await spot(p, it.x + 10, it.y + it.fs * 0.6);
    await p.mouse.click(s.x, s.y);
    await p.waitForSelector('.texteditor');
    await all(n);
    await n.keyboard.press('Delete');
    await same('сосед стёр надпись', p, 0, 0);
    await p.keyboard.press('Escape');
    await p.waitForTimeout(300);
    await same('Esc без правок стёртую надпись не возвращает', p, 0, 0);
    await n.context().close();
    await p.context().close();

    const m = await open(newRoom(), { viewport: { width: 390, height: 844 } });
    await use(m, 'text');
    await m.mouse.click(330, 500);
    await m.keyboard.type('Спрос и предложение = 200');
    const r = await m.evaluate(() => {
      const e = document.querySelector('.texteditor');
      const g = document.createElement('canvas').getContext('2d');
      g.font = getComputedStyle(e).font;
      const b = e.getBoundingClientRect();
      return { caret: b.left + g.measureText(e.value).width, scroll: document.querySelector('#stage').scrollLeft };
    });
    check('на телефоне конец надписи виден, пока её пишут', r.caret > 100 && r.caret < 390 && r.scroll === 0, JSON.stringify(r));
    await m.context().close();
  });

  await part('ответ помощника', async () => {
    const p = await open(newRoom());
    await use(p, 'pen');
    await line(p, 300, 300, 700, 330);
    const ask = async (body) => {
      seen.askBody = body;
      await use(p, 'ask');
      await p.mouse.move(250, 250);
      await p.mouse.down();
      for (const [x, y] of [[750, 250], [750, 380], [250, 380], [250, 255]]) await p.mouse.move(x, y, { steps: 4 });
      await p.mouse.up();
      await p.click('.probopts .probgo:has-text("Проверь решение")');
    };
    await ask(`event: delta\ndata: ${JSON.stringify({ text: 'Цена $P=\\frac{100-Q' })}\n\n`);
    await p.waitForSelector('.askerr');
    const cut = await p.evaluate(() => document.querySelector('.askturn').textContent);
    check('оборванный ответ не показывает сырую формулу', cut.includes('Цена') && !cut.includes('frac'), cut.slice(0, 80));
    await p.click('.side-head button');
    const long = `${'Подробный шаг решения. '.repeat(280)}Ответ: 2468.`;
    await ask(`event: done\ndata: ${JSON.stringify({ reply: long, sources: [], notes: [] })}\n\n`);
    await p.click('.askput');
    await p.waitForFunction(() => [...window.__board.doc.getMap('strokes').values()].some((x) => x.kind === 'ai'));
    const card = (await inks(p)).find((x) => x.kind === 'ai');
    check('длинный ответ на доске вместе с итогом', long.length > 6000 && card.text.endsWith('2468.'), `${long.length} знаков, на доске ${card.text.length}`);
    seen.askBody = null;
    await p.context().close();
  });

  await part('урок с обрывами связи', async () => {
    // Между браузерами и сервером — провод, который можно выдернуть.
    const socks = new Set();
    let cut = false;
    const wire = net.createServer((c) => {
      if (cut) return c.destroy();
      const up = net.connect(port, '127.0.0.1');
      for (const x of [c, up]) {
        socks.add(x);
        x.on('error', () => {});
        x.on('close', () => { socks.delete(x); c.destroy(); up.destroy(); });
      }
      c.pipe(up).pipe(c);
    });
    await new Promise((ok) => wire.listen(0, '127.0.0.1', ok));
    const room = newRoom();
    const people = [];
    for (let i = 0; i < 3; i++) {
      const p = await open(room);
      await p.goto(`http://127.0.0.1:${wire.address().port}/board/?b=${room}`);
      await p.waitForFunction(() => window.__board?.provider?.synced);
      await use(p, 'pen');
      people.push(p);
    }
    let seed = 7;
    const rnd = (n) => (seed = (seed * 48271) % 2147483647) % n;
    const act = async (p, who) => {
      for (let i = 0; i < 25; i++) {
        const what = rnd(10);
        const y = 200 + rnd(500);
        if (what < 6) await line(p, 150 + rnd(400), y, 600 + rnd(500), y + rnd(60));
        else if (what < 8) await p.keyboard.press('Control+z');
        else if (what === 8) await p.keyboard.press('Control+Shift+z');
        else {
          await use(p, 'eraser');
          await line(p, 500, y, 520, y + 40);
          await use(p, 'pen');
        }
        if (who === 2 && i === 12) {
          await priv(p, true);
          await line(p, 200, 300, 400, 300);
          await priv(p, false);
        }
      }
    };
    const breaks = (async () => {
      for (let i = 0; i < 4; i++) {
        await new Promise((ok) => setTimeout(ok, 700));
        cut = true;
        for (const x of [...socks]) x.destroy();
        await new Promise((ok) => setTimeout(ok, 500));
        cut = false;
      }
    })();
    await Promise.all([...people.map(act), breaks]);
    const dump = (p) => p.evaluate(() => JSON.stringify([...window.__board.doc.getMap('strokes').entries()].sort((x, y) => (x[0] < y[0] ? -1 : 1))));
    let all = [];
    for (let i = 0; i < 60; i++) {
      all = await Promise.all(people.map(dump));
      if (new Set(all).size === 1) break;
      await people[0].waitForTimeout(250);
    }
    const late = await open(room); // опоздавший видит то же, что и все
    all.push(await dump(late));
    check('трое пишут, связь рвётся четыре раза — у всех и у опоздавшего одна доска', new Set(all).size === 1 && JSON.parse(all[0]).length > 5, all.map((d) => JSON.parse(d).length).join(' / '));
    const mine = await people[2].evaluate(() => window.__board.privCount());
    check('личное осталось личным', mine === 1 && !(await people[0].evaluate(() => window.__board.privCount())));
    await people[1].reload();
    await people[1].waitForFunction(() => window.__board?.provider?.synced);
    check('после обновления страницы доска та же', (await dump(people[1])) === all[0]);
    for (const p of [...people, late]) await p.context().close();
    wire.close();
  });

  await part('встроенная доска: отмена', async () => {
    const p = await open(newRoom());
    seen.problemDelay = 1500;
    await p.goto(`http://127.0.0.1:${port}/board/?b=${newRoom()}&embed=1&problem=7`);
    await p.waitForFunction(() => window.__board?.provider?.synced && window.__board.pageCount() === 1);
    await line(p, 300, 450, 600, 470);
    await p.waitForSelector('.cardbtn');
    seen.problemDelay = 0;
    const clear = await p.evaluate(() => {
      const it = [...window.__board.doc.getMap('strokes').values()].find((v) => v.kind === 'problem');
      const c = window.__board.cam();
      const top = (it.y - c.y) * c.z + document.querySelector('#live').getBoundingClientRect().top;
      return top >= document.querySelector('#options').getBoundingClientRect().bottom;
    });
    check('встроенная доска: полоска цветов не закрывает условие', clear);
    await p.keyboard.press('Control+z');
    await same('встроенная доска: линию, начатую до условия, можно отменить', p, 1, 0);
    await p.keyboard.press('Control+z');
    await same('условие отменой не убирается', p, 1, 0);
    await p.context().close();
  });

  // ---------- Второй заход, 01.01.2027: что оставалось от двух таблиц аудита ----------
  const items = (p) => p.evaluate(() => [...window.__board.doc.getMap('strokes').values()]);
  const pasteFile = (p, kind, n = 1) => p.evaluate(async ([k, n]) => {
    let file;
    if (k === 'png') {
      const c = document.createElement('canvas');
      c.width = c.height = 300;
      c.getContext('2d').fillRect(20, 20, 200, 200);
      file = new File([await new Promise((ok) => c.toBlob(ok))], 'x.png', { type: 'image/png' });
    } else if (k === 'pdf') file = new File(['не документ'], 'домашка.pdf', { type: 'application/pdf' });
    const dt = new DataTransfer();
    for (let i = 0; i < n; i++) dt.items.add(new File([file], `${i}${file.name}`, { type: file.type }));
    document.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true }));
  }, [kind, n]);
  const freshBoard = async (p) => {
    const was = await p.evaluate(() => window.__board.room());
    await p.click('#bar .shelfbtn');
    await p.locator('button', { hasText: 'Новая доска' }).first().click();
    await p.click('button:has-text("Создать и открыть")');
    await p.waitForFunction((r) => window.__board.room() !== r && window.__board.provider?.synced, was);
  };
  const secondPage = (p) => p.evaluate(() => {
    const d = window.__board.doc;
    const first = window.__board.shownPage();
    d.transact(() => {
      d.getMap('pageMeta').set('second', { ...d.getMap('pageMeta').get(first) });
      d.getArray('pages').push(['second']);
    });
    return first;
  });
  const touch = (p, type, id, x, y, size = 20, kind = 'touch') => p.evaluate(([t, i, cx, cy, s, k]) => {
    document.querySelector('#live').dispatchEvent(new PointerEvent(t, { pointerId: i, pointerType: k, isPrimary: true, clientX: cx, clientY: cy, width: s, height: s, pressure: 0.5, buttons: t === 'pointerup' ? 0 : 1, bubbles: true, cancelable: true }));
  }, [type, id, x, y, size, kind]);

  await part('вставка: ушёл на другой лист', async () => {
    const p = await open(newRoom());
    const first = await secondPage(p);
    seen.uploadDelay = 700;
    await pasteFile(p, 'png');
    await p.waitForTimeout(200);
    await p.evaluate(() => window.__board.goPage(1));
    await p.waitForFunction(() => window.__board.strokeCount() === 1);
    seen.uploadDelay = 0;
    check('картинка легла на лист, где её вставили', (await items(p))[0].page === first && (await p.evaluate(() => window.__board.shownPage())) === 'second');
    await p.evaluate(() => window.__board.goPage(0));
    await findProblem(p);
    seen.problemDelay = 700;
    await p.locator('.probrow').first().click();
    await p.evaluate(() => window.__board.goPage(1));
    await p.waitForFunction(() => window.__board.strokeCount() === 2);
    seen.problemDelay = 0;
    check('задача легла на лист, где её вставили', (await items(p)).every((it) => it.page === first));
    await p.context().close();
  });

  await part('вставка: открыл другую доску', async () => {
    const p = await open(newRoom());
    seen.uploadDelay = 2500;
    seen.uploads = 0;
    await pasteFile(p, 'png', 2);
    await p.waitForTimeout(200);
    await freshBoard(p);
    await p.locator('.toast', { hasText: 'Вставка отменена' }).waitFor();
    seen.uploadDelay = 0;
    await p.waitForTimeout(800);
    check('две картинки: ни одна не попала на другую доску', (await counts(p)).shared === 0 && seen.uploads === 1, `загрузок ${seen.uploads}`);
    await p.context().close();
  });

  await part('вставка: рука и PDF из буфера', async () => {
    const p = await open(newRoom());
    await use(p, 'hand');
    await pasteFile(p, 'png');
    await p.waitForFunction(() => window.__board.strokeCount() === 1);
    await p.waitForTimeout(100);
    check('после вставки «Рука» остаётся в руке', await p.evaluate(() => window.__board.settings.kind) === 'hand');
    await pasteFile(p, 'pdf');
    const said = await p.locator('.toast', { hasText: 'домашка.pdf' }).textContent().catch(() => '');
    check('испорченный PDF из буфера: причина по-русски', /повреждён/.test(said) && !/Invalid/.test(said), said);
    await p.context().close();
  });

  await part('ответ помощника: два нажатия', async () => {
    const p = await open(newRoom());
    await use(p, 'pen');
    await line(p, 300, 300, 700, 330);
    const ask = async (w = p) => {
      await use(w, 'ask');
      await w.mouse.move(250, 250);
      await w.mouse.down();
      for (const [x, y] of [[750, 250], [750, 380], [250, 380], [250, 255]]) await w.mouse.move(x, y, { steps: 4 });
      await w.mouse.up();
      await w.click('.probopts .probgo:has-text("Проверь решение")');
    };
    seen.askBody = `event: done\ndata: ${JSON.stringify({ reply: 'Цена $P=\\frac{100-Q}{2}$.', sources: [], notes: [] })}\n\n`;
    await ask();
    await p.waitForSelector('.askput');
    await p.evaluate(() => { const b = document.querySelector('.askput'); b.click(); b.click(); });
    await p.waitForFunction(() => window.__board.strokeCount() >= 2);
    await p.waitForTimeout(700);
    const n = (await items(p)).filter((x) => x.kind === 'ai').length;
    check('два быстрых нажатия кладут ответ один раз', n === 1, `карточек ${n}`);
    // Формулы ещё грузятся, а открыта уже другая доска.
    const q = await open(newRoom());
    let allow;
    const held = new Promise((ok) => { allow = ok; });
    await q.context().route('**/math.js*', async (route) => { await held; await route.continue(); });
    await use(q, 'pen');
    await line(q, 300, 300, 700, 330);
    await ask(q);
    await q.click('.askput');
    await freshBoard(q);
    allow();
    await q.waitForTimeout(800);
    check('ответ не попал на другую доску', (await counts(q)).shared === 0);
    await q.context().close();
    await p.click('.side-head button');
    seen.askStatus = 403;
    seen.askData = { error: 'consent_required', accept_url: '/legal/accept/' };
    await ask();
    const docs = await p.locator('.askerr').textContent();
    check('документы не приняты — так и сказано', /документы/.test(docs) && !/помощника\. Откройте/.test(docs), docs);
    await p.click('.side-head button');
    Object.assign(seen, { askStatus: 502, askData: {} });
    await ask();
    const down = await p.locator('.askerr').textContent();
    check('сайт упал — без голых чисел', /не отвечает/.test(down) && !/502/.test(down), down);
    Object.assign(seen, { askStatus: 200, askData: null, askBody: null });
    await p.context().close();
  });

  await part('поиск: отказ и поздний ответ', async () => {
    const p = await open(newRoom());
    seen.search = () => ({ status: 403, body: { error: 'consent_required', accept_url: '/legal/accept/' } });
    await p.click('#bar .findbtn');
    await p.fill('.probsearch input', 'налог');
    const link = p.locator('.probsearch a', { hasText: 'Принять документы' });
    check('поиск: есть ссылка принять документы', await link.getAttribute('href').catch(() => '') === '/legal/accept/');
    const row = (id, title) => ({ body: { results: [{ id, title, snippet: '', difficulty: 1, topics: [], is_test: false }] } });
    seen.search = (q) => (q === 'медленный' ? { ...row(1, 'Старая'), delay: 1500 } : row(2, 'Новая'));
    await p.fill('.probsearch input', 'медленный');
    await p.waitForTimeout(600); // запрос ушёл
    await p.keyboard.press('Escape');
    await p.click('#bar .findbtn');
    await p.fill('.probsearch input', 'быстрый');
    await p.locator('.probrow', { hasText: 'Новая' }).waitFor();
    await p.waitForTimeout(1500);
    await p.keyboard.press('Escape');
    await p.click('#bar .findbtn');
    await p.waitForSelector('.probrow');
    const again = await p.evaluate(() => `${document.querySelector('.probsearch input').value}: ${document.querySelector('.probrow').textContent}`);
    check('поздний ответ закрытого поиска не подменяет новый', /быстрый.*Новая/.test(again), again);
    seen.search = null;
    await p.context().close();
  });

  await part('ладонь', async () => {
    const p = await open(newRoom(), { hasTouch: true });
    await use(p, 'pen');
    await touch(p, 'pointerdown', 21, 500, 500, 140);
    for (let i = 1; i < 8; i++) await touch(p, 'pointermove', 21, 500 + i * 8, 500, 140);
    await touch(p, 'pointerup', 21, 560, 500, 140);
    await same('ладонь до первого касания пера не рисует', p, 0, 0);
    await touch(p, 'pointerdown', 22, 500, 500, 30);
    for (let i = 1; i < 8; i++) await touch(p, 'pointermove', 22, 500 + i * 8, 500, 30 + i * 20);
    await touch(p, 'pointerup', 22, 560, 500, 170);
    await same('касание расплылось в ладонь — линии нет', p, 0, 0);
    await touch(p, 'pointerdown', 23, 300, 300, 20);
    for (let i = 1; i < 8; i++) await touch(p, 'pointermove', 23, 300 + i * 20, 300, 20);
    await touch(p, 'pointerup', 23, 440, 300, 20);
    await same('палец по-прежнему рисует', p, 1, 0);
    await touch(p, 'pointerdown', 24, 300, 400, 1, 'pen');
    for (let i = 1; i < 8; i++) await touch(p, 'pointermove', 24, 300 + i * 20, 400, 1, 'pen');
    await touch(p, 'pointerup', 24, 440, 400, 1, 'pen');
    await p.waitForTimeout(3200); // перо давно отложили
    for (const id of [25, 26]) {
      await touch(p, 'pointerdown', id, 700, 600, 140);
      await touch(p, 'pointerup', id, 700, 600, 140);
      await p.waitForTimeout(80);
    }
    check('ладонь дважды легла — ластик не включился', await p.evaluate(() => window.__board.settings.kind) === 'pen');
    for (const id of [27, 28]) {
      await touch(p, 'pointerdown', id, 700, 600, 20);
      await touch(p, 'pointerup', id, 700, 600, 20);
      await p.waitForTimeout(80);
    }
    check('двойное касание пальцем по-прежнему включает ластик', await p.evaluate(() => window.__board.settings.kind) === 'eraser');
    await p.context().close();
  });

  await part('запись: последняя линия видна целиком', async () => {
    const room = newRoom();
    const p = await open(room);
    await recMenu(p, 'Начать запись без звука');
    await p.waitForFunction(() => window.__board.recording());
    await use(p, 'pen');
    await line(p, 200, 400, 300, 405);
    await p.click('#options button[aria-label="Цвет #dc2626"]');
    await line(p, 560, 400, 1000, 405);
    await p.waitForTimeout(500);
    const want = (await items(p)).length;
    await stopRec(p);
    await waitSaved(p, room, 1);
    await recMenu(p);
    await p.locator('.reclist button').first().click();
    await p.waitForFunction(() => window.__board.player);
    const edge = await p.evaluate((n) => {
      // Сначала кадр с одной первой линией, потом конец: вторая видна с краю.
      const { player } = window.__board;
      for (let t = 0; t < 20000 && player.count() < 1; t += 20) player.seek(t);
      player.seek(1e9);
      const c = document.querySelector('.player canvas');
      const { data, width, height } = c.getContext('2d').getImageData(0, 0, c.width, c.height);
      let right = -1;
      for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
        const i = (y * width + x) * 4;
        if (data[i] > 200 && data[i + 1] < 90 && data[i + 2] < 90) right = Math.max(right, x);
      }
      return { right, width, n: window.__board.player.count() === n };
    }, want);
    check('просмотр показывает последнюю линию целиком', edge.n && edge.right > 0 && edge.right < edge.width - 4, JSON.stringify(edge));
    await p.context().close();
  });

  await part('выделение: меню и полоска настроек', async () => {
    const p = await open(newRoom(), { viewport: { width: 820, height: 1180 } });
    await use(p, 'pen');
    await findProblem(p);
    await p.locator('.probrow').first().click();
    await p.locator('.cardbtn').first().click();
    await p.waitForSelector('.selmenu:not([hidden])');
    await p.waitForTimeout(200);
    const hit = await p.evaluate(() => {
      const o = document.querySelector('#options').getBoundingClientRect();
      const m = document.querySelector('.selmenu').getBoundingClientRect();
      return { shown: o.height > 0, over: m.left < o.right && m.right > o.left && m.top < o.bottom && m.bottom > o.top, o: [o.top, o.bottom], m: [m.top, m.bottom] };
    });
    check('меню выделения не прячется под полоской настроек', hit.shown && !hit.over, JSON.stringify(hit));
    await p.context().close();
  });

  await part('класс: решение текстом', async () => {
    const room = newRoom();
    const t = await open(room);
    await setMe(t, 'Учитель');
    const s = await open(room);
    await setMe(s, 'Ученик');
    await t.waitForFunction(() => document.querySelectorAll('#people .person.other').length === 1);
    const classMenu = async (label) => {
      await t.click('#bar .morebtn');
      await t.click('.popover button[aria-label="Режим класса: лист каждому ученику"]');
      await t.click(`.popover button[aria-label="${label}"]`);
    };
    await use(t, 'pen');
    await line(t, 400, 300, 700, 330);
    await s.waitForFunction(() => window.__board.strokeCount() === 1);
    await classMenu('Раздать каждому копию этого листа');
    await s.waitForFunction(() => window.__board.currentMeta().owner === window.__board.me().id);
    await use(s, 'text');
    await s.mouse.click(500, 400);
    await s.keyboard.type('Ответ 42');
    await s.keyboard.press('Escape');
    await t.waitForFunction(() => [...window.__board.doc.getMap('strokes').values()].some((x) => x.text === 'Ответ 42'));
    if (!(await t.locator('.classcard').count())) await classMenu('Сетка класса'); // раздача открывает её сама
    await t.waitForTimeout(1200);
    const st = await t.textContent('.classcard');
    check('ученик решает текстом — это не «не начал»', !/не начал/.test(st), st);
    await t.context().close();
    await s.context().close();
  });

  await part('хранилище запрещено', async () => {
    const ctx = await browser.newContext();
    ctx.setDefaultTimeout(6000);
    await ctx.addInitScript(() => {
      window.lost = 0;
      addEventListener('unhandledrejection', () => { window.lost++; });
      IDBFactory.prototype.open = () => {
        const q = { error: new DOMException('нельзя', 'SecurityError') };
        setTimeout(() => q.onerror?.({ target: q }));
        return q;
      };
    });
    const p = await ctx.newPage();
    await p.goto(`http://127.0.0.1:${port}/board/?b=${newRoom()}`);
    await p.waitForFunction(() => window.__board?.provider?.synced && window.__board.pageCount() >= 1);
    await use(p, 'pen');
    await line(p, 300, 300, 600, 330);
    await p.waitForTimeout(300);
    const r = await p.evaluate(() => ({ lost: window.lost, n: window.__board.strokeCount() }));
    check('IndexedDB запрещён — доска работает и не сыплет ошибками', r.lost === 0 && r.n === 1, JSON.stringify(r));
    await ctx.close();
  });

  await part('полка: убранная доска и клавиатура', async () => {
    const p = await open(newRoom());
    const room = await p.evaluate(() => window.__board.room());
    const listed = () => p.evaluate((r) => JSON.parse(localStorage.getItem('weco-board-shelf')).boards.some((b) => b.room === r), room);
    await p.click('#bar .shelfbtn');
    check('полка забирает фокус себе', await p.evaluate(() => !!document.activeElement.closest('.shelf')));
    await p.keyboard.press('Escape');
    check('полка закрыта — фокус на её кнопке', await p.evaluate(() => document.activeElement.classList.contains('shelfbtn')));
    await p.click('#bar .shelfbtn');
    await p.locator('.shelf-card.board .shelf-more').first().click();
    await p.locator('.shelf-menu button', { hasText: /Убрать/ }).first().click();
    const sure = p.locator('.shelf-menu button', { hasText: /Убрать|Точно/ }).first();
    if (await listed()) await sure.click();
    const gone = !(await listed());
    await p.keyboard.press('Escape');
    await p.keyboard.press('Escape');
    await p.click('#bar .shelfbtn');
    check('убранная из списка доска не возвращается сама', gone && !(await listed()));
    await p.context().close();
  });

  await part('клавиша Esc', async () => {
    const p = await open(newRoom());
    await p.focus('#bar .morebtn');
    await p.keyboard.press('Enter');
    await p.waitForSelector('.popover');
    await p.locator('.popover button').first().focus();
    await p.keyboard.press('Escape');
    check('Esc закрыл меню — фокус на кнопке, что его открыла', await p.evaluate(() => !document.querySelector('.popover') && document.activeElement.classList.contains('morebtn')));
    await findProblem(p);
    await p.locator('.probrow').first().click();
    await p.locator('.cardbtn').first().click();
    await p.waitForSelector('.probpanel:not([hidden])');
    await p.locator('.probpanel button').first().focus();
    await p.keyboard.press('Escape');
    check('Esc закрывает карточку задачи', await p.locator('.probpanel').isHidden());
    await use(p, 'ask');
    await p.mouse.move(250, 250);
    await p.mouse.down();
    for (const [x, y] of [[750, 250], [750, 500], [250, 500], [250, 255]]) await p.mouse.move(x, y, { steps: 4 });
    await p.mouse.up();
    await p.click('.askpanel button:has-text("Свой вопрос")');
    const field = p.locator('.sidewin textarea, .sidewin input').first();
    await field.fill('Почему так?');
    await field.press('Escape');
    check('Esc не теряет начатый вопрос', await field.inputValue().catch(() => '') === 'Почему так?');
    await field.fill('');
    await field.press('Escape');
    check('Esc закрывает пустой «Свой вопрос»', await p.locator('.sidewin').isHidden());
    await p.context().close();
  });

  await part('пальцем по полоске настроек', async () => {
    for (const [w, h, bw, bh] of [[744, 1133, 34, 44], [1133, 744, 40, 40], [390, 844, 40, 40]]) {
      const p = await open(newRoom(), { viewport: { width: w, height: h }, hasTouch: true, isMobile: true });
      const bad = [];
      for (const kind of ['pen', 'marker', 'eraser', 'text', 'shape']) {
        await use(p, kind);
        bad.push(...await p.evaluate(([k, vw, mw, mh]) => [...document.querySelectorAll('#options button')].map((b) => [b, b.getBoundingClientRect()]).filter(([, r]) => r.width && (r.height < mh || r.width < mw || r.left < 0 || r.right > vw)).map(([b, r]) => `${k}: ${b.getAttribute('aria-label') || b.textContent} ${Math.round(r.width)}×${Math.round(r.height)}`), [kind, w, bw, bh]));
      }
      check(`кнопки настроек под палец, ${w}×${h}: от ${bw}×${bh}`, !bad.length, bad.slice(0, 4).join('; '));
      await p.context().close();
    }
  });

  await part('контраст кнопок', async () => {
    const p = await open(newRoom());
    await p.hover('#bar .findbtn');
    await p.waitForTimeout(200);
    const ratio = await p.evaluate(() => {
      const s = getComputedStyle(document.querySelector('#bar .findbtn'));
      const num = (c) => c.match(/[\d.]+/g).map(Number);
      const [r, g, b, a = 1] = num(s.backgroundColor);
      const bg = [r, g, b].map((v) => v * a + 255 * (1 - a));
      const lum = (c) => c.slice(0, 3).map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((t, v, i) => t + v * [0.2126, 0.7152, 0.0722][i], 0);
      const [x, y] = [lum(bg), lum(num(s.color))].sort((m, n) => n - m);
      return (x + 0.05) / (y + 0.05);
    });
    check('«Найти задачу» под курсором читается', ratio >= 4.5, ratio.toFixed(2));
    await p.context().close();
  });

  await part('одиночный файл', async () => {
    const html = fs.readFileSync(path.join(root, 'public/standalone.html'), 'utf8');
    check('одиночный файл не просит шрифты сайта', !html.includes('/static/fonts/'));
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
