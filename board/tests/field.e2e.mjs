// Браузерная проверка поля без границ (новая доска). Старые доски из листов
// проверяет e2e.mjs. Запуск: npm run build && node tests/field.e2e.mjs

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
const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-field-'));
const board = createBoardServer({ port: 0, host: '127.0.0.1', dataDir });
const port = await board.listen();

const results = [];
const check = (name, ok, extra = '') => {
  results.push({ name, ok });
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${extra ? ` — ${extra}` : ''}`);
};

const browser = await playwright.chromium.launch();
const errors = [];
const labelCalls = [];
let labelAnswer = [{ labels: {} }];
let labelWait = 300;
const open = async (room, viewport = { width: 1280, height: 860 }) => {
  const ctx = await browser.newContext({ viewport });
  await ctx.route('**/catalog/**', (route) => {
    const u = new URL(route.request().url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
    if (u.pathname === '/catalog/api/board-search/') return json({ results: [{ id: 7, title: 'Налог на монополиста', snippet: 'Спрос', difficulty: 4, topics: [], is_test: false }] });
    if (u.pathname === '/catalog/api/board-labels/') {
      labelCalls.push(JSON.parse(route.request().postData()));
      const answer = labelAnswer;
      return new Promise((r) => setTimeout(r, labelWait)).then(() => json(...answer));
    }
    if (u.pathname === '/catalog/api/problem/7/') return json({ id: 7, title: 'Налог на монополиста', statement: 'Спрос $Q_d = 100 - P$, $TC = Q^2$. Найдите $P^*$.', statement_html: '', parts: [], difficulty: 4, is_test: false });
    return json({ error: 'nf' }, 404);
  });
  const p = await ctx.newPage();
  p.on('pageerror', (e) => errors.push(e.message));
  await p.goto(`http://127.0.0.1:${port}/board/?b=${room}`);
  await ready(p);
  return p;
};
const ready = (p) => p.waitForFunction(() => window.__board?.provider?.synced && window.__board.pageCount() >= 1);
const items = (p) => p.evaluate(() => Array.from(window.__board.doc.getMap('strokes').values()));
const count = (p, n) => p.waitForFunction((k) => window.__board.strokeCount() === k, n, { timeout: 10000 });
const drag = async (p, x0, y0, x1, y1) => {
  await p.mouse.move(x0, y0);
  await p.mouse.down();
  await p.mouse.move(x1, y1, { steps: 8 });
  await p.mouse.up();
};
const boxOf = (it) => {
  if (!it.pts) return { x: it.x ?? Math.min(it.x0, it.x1), y: it.y ?? Math.min(it.y0, it.y1), w: it.w || 0, h: it.h || 0 };
  const xs = it.pts.filter((_, i) => i % 3 === 0);
  const ys = it.pts.filter((_, i) => i % 3 === 1);
  return { x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys) };
};
const hit = (a, b) => a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
const overlaps = (list) => list.some((a, i) => list.some((b, j) => j > i && hit(a, b)));
const tool = (p) => p.evaluate(() => window.__board.settings.kind);
const fromMore = async (p, label) => {
  await p.click('#bar .morebtn');
  await p.click(`.popover button[aria-label="${label}"]`);
};
const nav = (p, text) => p.locator('.fieldnav button', { hasText: text });
const makePng = (p, w, h, color) => p.evaluate(async ([w0, h0, c0]) => {
  const c = document.createElement('canvas');
  c.width = w0;
  c.height = h0;
  const g = c.getContext('2d');
  g.fillStyle = c0;
  g.fillRect(0, 0, w0, h0);
  const b = await new Promise((r) => c.toBlob(r, 'image/png'));
  return Array.from(new Uint8Array(await b.arrayBuffer()));
}, [w, h, color]);
// Настоящие события браузера «вставить» и «бросить файл».
const paste = (p, png) => p.evaluate((bytes) => {
  const dt = new DataTransfer();
  dt.items.add(new File([new Uint8Array(bytes)], 'image.png', { type: 'image/png' }));
  document.body.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
}, png);
const drop = (p, png, x, y) => p.evaluate(([bytes, cx, cy]) => {
  const dt = new DataTransfer();
  dt.items.add(new File([new Uint8Array(bytes)], 'image.png', { type: 'image/png' }));
  document.getElementById('live').dispatchEvent(new DragEvent('drop', { dataTransfer: dt, clientX: cx, clientY: cy, bubbles: true, cancelable: true }));
}, [png, x, y]);

try {
  // ---------- Поле, место и второй участник ----------
  const a = await open('fieldroom1');
  const b = await open('fieldroom1');
  check('новая доска — поле без страниц', await a.evaluate(() => window.__board.field() && window.__board.pageCount() === 1));
  check('на пустом поле нет лишних кнопок в углу', !(await a.locator('.fieldnav').isVisible()));
  await a.evaluate(() => window.__board.setTool('pen'));
  const lb = await a.locator('#live').boundingBox();
  const cx = lb.x + lb.width / 2;
  const cy = lb.y + lb.height / 2;
  for (const [x, y] of [[0, 0], [-1500, 0], [1500, 0], [0, -1500], [0, 1500]]) {
    await a.evaluate(([px, py]) => window.__board.zoomTo(1, px, py), [x, y]);
    await drag(a, cx - 60, cy, cx + 60, cy + 20);
  }
  await count(b, 5);
  const five = (await items(b)).map(boxOf);
  check('писать можно влево, вправо, вверх и вниз, второй участник видит', Math.min(...five.map((q) => q.x)) < -1400 && Math.max(...five.map((q) => q.x)) > 1400
    && Math.min(...five.map((q) => q.y)) < -1400 && Math.max(...five.map((q) => q.y)) > 1400);

  // Уходим колесом, ждём сохранения места, перезагружаем.
  await a.evaluate(() => window.__board.zoomTo(0.8, -1500, 100));
  await a.mouse.move(cx, cy);
  await a.mouse.wheel(0, 60);
  await a.waitForTimeout(300);
  const before = await a.evaluate(() => window.__board.cam());
  await a.reload();
  await ready(a);
  await count(a, 5);
  await a.waitForFunction((c) => Math.abs(window.__board.cam().x - c.x) < 3 && Math.abs(window.__board.cam().y - c.y) < 3 && Math.abs(window.__board.cam().z - c.z) < 0.01, before, { timeout: 5000 }).then(
    () => check('после перезагрузки записи целы, доска открылась на том же месте', true),
    async () => check('после перезагрузки записи целы, доска открылась на том же месте', false, JSON.stringify([before, await a.evaluate(() => window.__board.cam())])),
  );
  const onScreen = async (p, q) => {
    const c = await p.evaluate(() => window.__board.cam());
    return hit(q, { x: c.x, y: c.y, w: lb.width / c.z, h: lb.height / c.z });
  };
  const c = await open('fieldroom1');
  await count(c, 5);
  await c.waitForTimeout(200);
  check('на новом устройстве доска открылась у последней записи', await onScreen(c, five[4]));
  await c.close();

  await nav(a, 'К последней записи').click();
  await a.waitForTimeout(100);
  check('«К последней записи» привела к ней и пропала', (await onScreen(a, five[4])) && (await nav(a, 'К последней записи').count()) === 0);
  await nav(a, 'Вся доска').click();
  await a.waitForTimeout(100);
  check('«Вся доска» показывает всё', (await Promise.all(five.map((q) => onScreen(a, q)))).every(Boolean));
  const far = await a.evaluate(() => window.__board.cam().z);
  await nav(a, 'Обратно').click();
  await a.waitForTimeout(100);
  check('«Обратно» вернула масштаб и место', (await a.evaluate(() => window.__board.cam().z)) > far && (await onScreen(a, five[4])));

  // «Следить»: сосед видит то же место.
  await b.evaluate(() => window.__board.zoomTo(1, 0, 1500));

  // ---------- Задачи и скриншоты ----------
  const s = await open('fieldroom2');
  await s.evaluate(() => window.__board.setTool('pen'));
  const insert = async () => {
    const n = (await items(s)).length;
    await s.click('button[aria-label="Найти задачу в каталоге и положить условие на лист"]');
    await s.fill('.probsearch input', 'налог');
    await s.waitForSelector('.probrow');
    await s.locator('.probrow').first().click();
    await count(s, n + 1);
  };
  // Линия под последним блоком: туда, где пишут решение.
  const solve = async () => {
    const last = boxOf((await items(s)).sort((p, q) => q.t - p.t)[0]);
    await s.evaluate(([x, y]) => window.__board.zoomTo(1, x, y), [last.x + 300, last.y + last.h + 80]);
    await drag(s, cx - 120, cy, cx + 160, cy + 30);
  };
  await insert();
  check('после вставки задачи в руке та же ручка', (await tool(s)) === 'pen');
  await solve();
  await insert();
  await solve();
  await insert();
  const png = await makePng(s, 700, 420, '#fde68a');
  await paste(s, png);
  await count(s, 6);
  check('после Ctrl+V в руке та же ручка', (await tool(s)) === 'pen');
  await solve();
  await count(s, 7);
  await paste(s, png);
  await count(s, 8);
  const all = await items(s);
  check('три задачи, два скриншота и решения: ничего не накрыто', !overlaps(all.map(boxOf)), JSON.stringify(all.map((i) => Object.values(boxOf(i)).map(Math.round))));
  const cards = all.filter((i) => i.kind === 'problem');
  check('задачи стоят одним столбцом', Math.max(...cards.map((i) => i.x)) - Math.min(...cards.map((i) => i.x)) < 1);
  const shot = all.filter((i) => i.kind === 'image')[0];
  check('скриншот читаемого размера', shot.w >= 500 && shot.w <= 960, `ширина ${Math.round(shot.w)}`);
  await s.waitForTimeout(150);
  check('новый скриншот на экране', await onScreen(s, boxOf(all.filter((i) => i.kind === 'image')[1])));
  // Перетаскивание: ложится там, где отпустили.
  await s.evaluate(() => window.__board.zoomTo(1, 3000, 0));
  await drop(s, png, lb.x + 100, lb.y + 120);
  await count(s, 9);
  const dropped = boxOf((await items(s)).sort((p, q) => q.t - p.t)[0]);
  check('брошенная картинка легла под курсор', Math.abs(dropped.x - (3000 - lb.width / 2 + 100)) < 3 && Math.abs(dropped.y - (120 - lb.height / 2)) < 3, JSON.stringify(dropped));
  await s.screenshot({ path: path.join(shotsDir, 'field-problems.png') });

  // ---------- Заготовки ----------
  const t = await open('fieldroom3');
  await t.click('button[aria-label="Фигуры"]');
  await t.click('#options button[aria-label="Оси с подписями"], button[aria-label^="Оси"]');
  const seen = [];
  for (const [label, n] of [['Оси P и Q', 3], ['Оси Y и X', 3], ['Оси, спрос и предложение', 7], ['Оси и кривые MC, AC, AVC, AFC', 11]]) {
    const was = (await items(t)).length;
    await t.evaluate(() => window.__board.setTool('axes'));
    await t.click(`#options button[aria-label="Положить на доску: ${label}"]`);
    await count(t, was + n);
    const now = await items(t);
    seen.push(unionOf(now.slice().sort((p, q) => q.t - p.t).slice(0, n).map(boxOf)));
    if (!(await t.evaluate((k) => window.__board.selectionSize() === k, n))) seen.push(seen[0]); // не выделилось — проверка ниже покраснеет
  }
  check('четыре заготовки легли, выделены и не накрыли друг друга', seen.length === 4 && !overlaps(seen), JSON.stringify(seen.map((q) => Object.values(q).map(Math.round))));
  await t.evaluate(() => window.__board.zoomTo(0.55, 300, 700));
  await t.screenshot({ path: path.join(shotsDir, 'field-templates.png') });
  await t.keyboard.press('Control+z');
  await count(t, 13);
  check('заготовка отменяется одним нажатием', true);
  const line = (await items(t)).find((i) => i.shape === 'line');
  await t.evaluate(() => window.__board.setTool('eraser'));
  await t.click('button[aria-label="Ластик стирает линию целиком"]');
  await t.evaluate(([x, y]) => window.__board.zoomTo(1, x, y), [line.x0 * 0.8 + line.x1 * 0.2, line.y0 * 0.8 + line.y1 * 0.2]);
  await drag(t, cx - 2, cy - 2, cx + 2, cy + 2);
  await t.waitForFunction((id) => !window.__board.doc.getMap('strokes').has(id), line.id, { timeout: 3000 }).then(
    () => check('линию заготовки можно стереть отдельно', true),
    () => check('линию заготовки можно стереть отдельно', false),
  );

  // ---------- Ровный график ----------
  const g = await open('fieldroom7');
  await g.evaluate(() => window.__board.setTool('pen'));
  const hand = async (points) => {
    await g.mouse.move(...points[0]);
    await g.mouse.down();
    for (let k = 1; k < points.length; k++) {
      const [x0, y0] = points[k - 1];
      const [x1, y1] = points[k];
      for (let i = 1; i <= 20; i++) await g.mouse.move(x0 + ((x1 - x0) * i) / 20 + 1.5 * Math.sin(i), y0 + ((y1 - y0) * i) / 20 + 1.5 * Math.cos(i * 1.3));
    }
    await g.mouse.up();
  };
  await hand([[400, 200], [404, 600]]);
  await hand([[400, 600], [850, 596]]);
  await hand([[430, 250], [780, 570]]);
  await hand([[430, 560], [790, 260]]);
  await count(g, 4);
  await g.screenshot({ path: path.join(shotsDir, 'field-hand.png') });
  await g.evaluate(() => window.__board.setTool('lasso'));
  await drag(g, 350, 150, 900, 660);
  await g.click('.selmenu button[aria-label="Ровный график"]');
  const neat = await items(g);
  check('ровный график: рисунок стал осями и прямыми', neat.length > 0 && neat.every((i) => i.kind === 'shape') && neat.some((i) => i.shape === 'axes'), neat.map((i) => i.shape || i.tool).join());
  await g.screenshot({ path: path.join(shotsDir, 'field-neat.png') });
  await g.keyboard.press('Control+z');
  const back = await items(g);
  check('ровный график: одно «Отменить» вернуло рисунок', back.length === 4 && back.every((i) => i.tool === 'pen'));

  // Точки: пустая в равновесии, закрашенная на пересечении со второй линией.
  await g.evaluate(() => window.__board.setTool('pen'));
  const ring = async (x, y, r, turns) => {
    await g.mouse.move(x + r, y);
    await g.mouse.down();
    for (let i = 1; i <= 16 * turns; i++) await g.mouse.move(x + r * Math.cos((i * Math.PI) / 8), y + r * Math.sin((i * Math.PI) / 8));
    await g.mouse.up();
  };
  await hand([[520, 210], [840, 502]]); // второй спрос, параллельно первому
  await ring(607, 412, 9, 1);
  await ring(684, 360, 6, 3);
  await count(g, 7);
  await g.screenshot({ path: path.join(shotsDir, 'field-points-hand.png') });
  await g.evaluate(() => window.__board.setTool('lasso'));
  await drag(g, 350, 150, 900, 660);
  await g.click('.selmenu button[aria-label="Ровный график"]');
  const pts = await items(g);
  check('ровный график: пустая и закрашенная точки встали на доску', pts.filter((i) => i.shape === 'ellipse').length === 1 && pts.filter((i) => i.kind === 'pt').length === 1 && !pts.some((i) => i.tool === 'pen' && i.kind !== 'shape' && i.kind !== 'pt'), pts.map((i) => i.shape || i.kind || i.tool).join());
  await g.keyboard.press('Escape');
  await g.screenshot({ path: path.join(shotsDir, 'field-points-neat.png') });

  // Подписи: буква у оси P и буква у линии. Сначала без входа, потом с ответом.
  const lab = await open('fieldroom10');
  const fontsDir = path.resolve(import.meta.dirname, '../../static/fonts');
  const gotFonts = [];
  await lab.route('**/static/fonts/**', (route) => {
    const name = path.basename(new URL(route.request().url()).pathname);
    gotFonts.push(name);
    return route.fulfill({ contentType: 'font/woff2', body: fs.readFileSync(path.join(fontsDir, name)) });
  });
  await lab.evaluate(() => window.__board.setTool('pen'));
  const pen = async (points) => {
    await lab.mouse.move(...points[0]);
    await lab.mouse.down();
    for (const [x, y] of points.slice(1)) await lab.mouse.move(x, y, { steps: 6 });
    await lab.mouse.up();
  };
  await pen([[400, 200], [402, 600]]);
  await pen([[400, 600], [850, 598]]);
  await pen([[430, 250], [780, 570]]);
  await pen([[430, 560], [790, 260]]);
  await pen([[352, 250], [353, 215], [368, 214], [372, 224], [366, 232], [353, 233]]); // P
  await pen([[822, 250], [806, 238], [820, 230], [826, 236]]); // S
  await count(lab, 6);
  const neaten = async () => {
    await lab.evaluate(() => window.__board.setTool('lasso'));
    await drag(lab, 330, 150, 900, 680);
    await lab.click('.selmenu button[aria-label="Ровный график"]');
  };
  const texts = async () => (await items(lab)).filter((i) => i.kind === 'text').map((i) => i.text).sort().join();
  labelAnswer = [{ error: 'login' }, 403];
  await neaten();
  await lab.waitForFunction(() => /войдите на сайте/.test(document.body.textContent), null, { timeout: 4000 }).catch(() => {});
  const plain = await items(lab);
  check('подписи без входа: линии ровные, буквы остались от руки', plain.filter((i) => i.tool === 'pen').length === 2 && plain.some((i) => i.shape === 'axes') && (await texts()) === '');
  await lab.keyboard.press('Control+z');
  await count(lab, 6);
  const sent = labelCalls.at(-1);
  labelAnswer = [{ labels: Object.fromEntries(Array.from({ length: sent.count }, (_, i) => [i + 1, ['P', 'S_1'][i]])) }];
  await neaten();
  await lab.waitForFunction(() => Array.from(window.__board.doc.getMap('strokes').values()).some((i) => i.kind === 'text'), null, { timeout: 4000 }).catch(() => {});
  check('подписи: рукописные буквы стали текстом', (await texts()) === 'P,S_1' && !(await items(lab)).some((i) => i.tool === 'pen'), `${await texts()}; рамок ${sent.count}`);
  check('подписи: на сервер ушли только две картинки, число и места подписей', Object.keys(sent).sort().join() === 'count,places,scene,tiles' && sent.scene.startsWith('data:image/png'));
  await lab.waitForFunction(() => document.fonts.check('20px "Shantell Sans"', 'P'), null, { timeout: 4000 }).catch(() => {});
  check('подписи: рукописный шрифт загружен', gotFonts.includes('shantell-lat.woff2') && (await items(lab)).filter((i) => i.kind === 'text').every((i) => i.font === 'hand'), gotFonts.join());
  await lab.keyboard.press('Control+d');
  check('подписи: у копии тот же шрифт', (await items(lab)).filter((i) => i.kind === 'text' && i.font === 'hand').length === 4);
  await lab.keyboard.press('Control+z');
  fs.writeFileSync(path.join(shotsDir, 'labels-scene.png'), Buffer.from(sent.scene.split(',')[1], 'base64'));
  fs.writeFileSync(path.join(shotsDir, 'labels-tiles.png'), Buffer.from(sent.tiles.split(',')[1], 'base64'));
  await lab.keyboard.press('Escape');
  await lab.screenshot({ path: path.join(shotsDir, 'field-labels.png') });
  await lab.keyboard.press('Control+z');
  check('подписи: одно «Отменить» вернуло и линии, и буквы', (await items(lab)).length === 6 && (await items(lab)).every((i) => i.tool === 'pen'));
  await neaten();
  await lab.keyboard.press('Control+z');
  await lab.waitForTimeout(600);
  check('подписи: отменил, пока читали, и ничего лишнего не появилось', (await items(lab)).length === 6 && (await items(lab)).every((i) => i.tool === 'pen'));
  labelWait = 1500;
  await lab.evaluate(() => window.__board.setTool('pen'));
  await pen(Array.from({ length: 12 }, (_, i) => [430 + i * 32, 600 - 9500 / (30 + i * 32)])); // кривая: при втором нажатии она чуть сдвигалась
  await count(lab, 7);
  await neaten();
  await lab.click('.selmenu button[aria-label="Ровный график"]'); // нажали ещё раз, пока подписи читаются
  await lab.waitForFunction(() => Array.from(window.__board.doc.getMap('strokes').values()).some((i) => i.kind === 'text'), null, { timeout: 5000 }).catch(() => {});
  check('подписи: второе нажатие, пока читаем, ответ не теряет', (await texts()) === 'P,S_1', await texts());
  await lab.keyboard.press('Control+z');
  check('подписи: и после второго нажатия хватает одного «Отменить»', (await items(lab)).length === 7 && (await items(lab)).every((i) => i.tool === 'pen'));
  await neaten();
  await lab.keyboard.press('Control+z');
  const asked = labelCalls.length;
  await neaten(); // отменил и нажал снова: это уже новый рисунок
  await lab.waitForTimeout(300);
  check('подписи: после «Отменить» кнопка снова работает', labelCalls.length === asked + 1 && (await items(lab)).some((i) => i.shape === 'axes'));
  labelWait = 300;

  // ---------- Штриховка ----------
  const hat = await open('fieldhatch');
  const hat2 = await open('fieldhatch');
  const putAreas = (list) => hat.evaluate((boxes) => {
    const m = window.__board.doc.getMap('strokes');
    window.__board.doc.transact(() => {
      for (const k of [...m.keys()]) m.delete(k);
      boxes.forEach(([x0, y0, x1, y1, hatch], i) => m.set(`h${i}`, { id: `h${i}`, kind: 'area', page: window.__board.shownPage(), pts: [x0, y0, x1, y0, x1, y1, x0, y1], color: '#dc2626', hatch, t: i + 1 }));
    });
  }, list);
  // Краснота квадрата листа: сколько точек закрашено и весь рисунок по строкам.
  const reds = (x0, y0, x1, y1, z = 1) => hat.evaluate(async ([ax, ay, bx, by, k]) => {
    window.__board.zoomTo(k, 500, 400);
    await new Promise((r) => setTimeout(r, 400));
    const c = document.querySelector('#stage canvas');
    const cm = window.__board.cam();
    const s = (c.width / c.clientWidth) * k;
    const d = c.getContext('2d').getImageData(Math.round((ax - cm.x) * s), Math.round((ay - cm.y) * s), Math.round((bx - ax) * s), Math.round((by - ay) * s)).data;
    const out = [];
    for (let i = 0; i < d.length; i += 4) out.push(d[i] - d[i + 2]);
    return out;
  }, [x0, y0, x1, y1, z]);
  await putAreas([[300, 300, 700, 500, 1]]);
  const whole = await reds(300, 300, 700, 500);
  const inked = whole.filter((v) => v > 60).length / whole.length;
  check('штриховка: линии с просветами, а не сплошная заливка', inked > 0.08 && inked < 0.35 && [...whole].sort((p, q) => p - q)[whole.length >> 1] > 5, `закрашено ${Math.round(inked * 100)} %`);
  await putAreas([[300, 300, 460, 500, 1], [460, 300, 700, 500, 1]]);
  const two = await reds(300, 300, 700, 500);
  check('штриховка: два соседних куска сливаются в один', two.filter((v, i) => Math.abs(v - whole[i]) > 12).length < 200, `отличий ${two.filter((v, i) => Math.abs(v - whole[i]) > 12).length}`);
  await putAreas([[300, 300, 700, 500, -1]]);
  const slant = await reds(300, 300, 700, 500);
  check('штриховка: второй наклон другой', slant.filter((v, i) => Math.abs(v - whole[i]) > 60).length > whole.length * 0.1);
  const distant = (await reds(300, 300, 700, 500, 0.3)).slice(200, -200);
  check('штриховка: издали ровный тон без ряби', Math.max(...distant) - Math.min(...distant) < 30, `${Math.min(...distant)}…${Math.max(...distant)}`);
  await hat.evaluate(() => { window.__board.zoomTo(1, 500, 400); window.__board.setTool('lasso'); });
  await hat.keyboard.press('Control+a');
  await hat.keyboard.press('Control+d');
  await count(hat, 2);
  await hat.click('.selmenu button[aria-label="Перекрасить в #2563eb"]');
  await hat.keyboard.press('ArrowRight');
  await hat2.waitForFunction(() => window.__board.strokeCount() === 2);
  await hat2.waitForTimeout(200);
  const kept = await items(hat2);
  check('штриховка остаётся у копии, после сдвига, перекраски и у соседа', kept.every((i) => i.hatch === -1) && kept.some((i) => i.color === '#2563eb'), JSON.stringify(kept.map((i) => [i.hatch, i.color, i.pts?.[0]])));
  await hat.keyboard.press('Delete');
  await count(hat, 1);
  await hat.keyboard.press('Control+z');
  await count(hat, 2);
  check('штриховка возвращается отменой', (await items(hat)).every((i) => i.hatch === -1));
  await putAreas([[300, 300, 700, 500, 1], [300, 520, 500, 700, -1]]);
  await hat.waitForTimeout(300);
  await hat.screenshot({ path: path.join(shotsDir, 'field-hatch.png') });
  await hat.context().close();
  await hat2.context().close();

  // ---------- Штриховка от руки → ровная область ----------
  const sh = await open('fieldneathatch');
  await sh.evaluate(() => window.__board.setTool('pen'));
  const scribble = async (x0, y0, x1, y1) => {
    await sh.mouse.move(x0, y0);
    await sh.mouse.down();
    for (let i = 1; i <= 16; i++) await sh.mouse.move(x0 + ((x1 - x0) * i) / 16 + Math.sin(i), y0 + ((y1 - y0) * i) / 16 + Math.cos(i * 1.3));
    await sh.mouse.up();
  };
  await scribble(400, 180, 403, 640);
  await scribble(380, 620, 860, 617);
  await scribble(401, 260, 800, 618);
  for (let i = 0; i < 9; i++) { // параллельные штрихи «/» под прямой, до границ не доведены
    const x = 418 + i * 38;
    const rise = Math.min(110, (800 - x) * 0.45) - (i % 2) * 8;
    await scribble(x, 606, x + rise * 0.8, 606 - rise);
  }
  await count(sh, 12);
  await sh.screenshot({ path: path.join(shotsDir, 'neat-hatch-hand.png') });
  await sh.evaluate(() => window.__board.setTool('lasso'));
  await drag(sh, 340, 140, 900, 680);
  const even = () => sh.click('.selmenu button[aria-label="Ровный график"]');
  await even();
  const ready1 = await items(sh);
  const filled = ready1.filter((i) => i.kind === 'area');
  const slope = ready1.find((i) => i.shape === 'line');
  const span = (v) => Math.max(...v) - Math.min(...v);
  const xs = filled.flatMap((i) => i.pts.filter((_, k) => k % 2 === 0)); // у области точки парами x, y
  const ys = filled.flatMap((i) => i.pts.filter((_, k) => k % 2 === 1));
  check('ровный график: штрихи от руки стали одной ровной областью', filled.length === 1 && Math.abs(filled[0].hatch) === 1 && !ready1.some((i) => i.tool === 'pen'), ready1.map((i) => i.kind + (i.shape ? `:${i.shape}` : '')).join());
  check('ровный график: область доходит до осей и прямой', !!slope && Math.abs(span(xs) - Math.abs(slope.x1 - slope.x0)) < 2 && Math.abs(span(ys) - Math.abs(slope.y1 - slope.y0)) < 2, `область ${Math.round(span(xs))}×${Math.round(span(ys))}`);
  await sh.screenshot({ path: path.join(shotsDir, 'neat-hatch.png') });
  check('ровный график: на ровном рисунке кнопки больше нет, второй раз не нажать', !(await sh.isVisible('.selmenu .neatbtn')) && (await sh.isVisible('.selmenu')));
  await sh.keyboard.press('Control+z');
  check('ровный график: одно «Отменить» вернуло штрихи', (await items(sh)).length === 12 && (await items(sh)).every((i) => i.tool === 'pen'));
  await sh.context().close();

  // ---------- Толщина издали ----------
  const thin = await open('fieldthin');
  const weight = (z) => thin.evaluate(async (k) => {
    window.__board.zoomTo(k, 500, 400);
    await new Promise((r) => setTimeout(r, 500));
    const c = document.querySelector('#stage canvas');
    const { data } = c.getContext('2d').getImageData(0, 0, c.width, c.height);
    let red = 0;
    for (let i = 0; i < data.length; i += 4) red += Math.max(0, data[i] - data[i + 2] - 20);
    return red / k / k;
  }, z);
  const jumps = [];
  for (const line of [{ th: 0, sim: 0 }, { th: 0.6, sim: 0 }, { th: 0.45, sim: 1 }]) {
    await thin.evaluate((l) => {
      const m = window.__board.doc.getMap('strokes');
      for (const k of [...m.keys()]) m.delete(k);
      const pts = [];
      for (let i = 0; i < 100; i++) pts.push(100 + i * 8, 400 + Math.round(90 * Math.sin(i / 16)), 0.3);
      m.set('w', { id: 'w', page: window.__board.shownPage(), tool: 'pen', color: '#dc2626', size: 2.5, q: 1, t: 1, pts, ...l });
    }, line);
    const [near, away] = [await weight(0.73), await weight(0.71)]; // граница упрощения: 1,8 / 2,5 = 0,72
    jumps.push(Math.round((away / near) * 100) / 100);
  }
  check('при отдалении толщина линий не скачет', jumps.every((k) => Math.abs(k - 1) < 0.1), jumps.join(', '));
  await thin.context().close();

  // ---------- PDF ----------
  const d = await open('fieldroom4');
  await d.evaluate(() => window.__board.setTool('pen'));
  for (const [x, y] of [[0, 0], [3000, 50], [0, 6000]]) {
    await d.evaluate(([px, py]) => window.__board.zoomTo(1, px, py), [x, y]);
    await drag(d, cx - 60, cy, cx + 60, cy + 20);
  }
  const [download] = await Promise.all([d.waitForEvent('download', { timeout: 20000 }), fromMore(d, 'Скачать всю доску в PDF')]);
  const out = fs.readFileSync(await download.path(), 'latin1');
  check('PDF из поля: три занятых места — три листа, пустых нет', out.startsWith('%PDF-') && out.includes('/Count 3'), (out.match(/\/Count \d+/) || [])[0]);
  const pdfPage = await d.context().newPage();
  await pdfPage.setContent('<h1>Задача 1</h1><p>Спрос Q = 100 - P</p><div style="page-break-after:always"></div><h1>Задача 2</h1>');
  const pdfBytes = await pdfPage.pdf({ format: 'A4' });
  await pdfPage.close();
  await d.setInputFiles('input[type=file]', { name: 'tasks.pdf', mimeType: 'application/pdf', buffer: pdfBytes });
  await count(d, 5);
  const pdf = (await items(d)).filter((i) => i.pdf).sort((p, q) => p.y - q.y);
  check('PDF на поле: страницы одна под другой и ничего не накрыли', pdf.length === 2 && pdf[0].x === pdf[1].x && pdf[1].y >= pdf[0].y + pdf[0].h && !overlaps((await items(d)).map(boxOf)));
  await d.evaluate(([x, y]) => { window.__board.zoomTo(1, x, y); window.__board.setTool('pen'); }, [pdf[0].x + 400, pdf[0].y + 500]);
  await drag(d, cx - 60, cy, cx + 60, cy);
  await count(d, 6);
  await d.evaluate(() => window.__board.setTool('eraser'));
  await d.click('button[aria-label="Ластик стирает линию целиком"]');
  await drag(d, cx - 30, cy - 10, cx + 30, cy + 10);
  await count(d, 5).then(() => check('поверх PDF можно писать, ластик стирает запись, а не страницу', true), () => check('поверх PDF можно писать, ластик стирает запись, а не страницу', false));
  check('ластик не тронул страницы PDF', (await items(d)).filter((i) => i.pdf).length === 2);

  // ---------- Чужая доска из PDF ----------
  const imp = await open('fieldroom8');
  const maker = await imp.context().newPage();
  const scrawl = Array.from({ length: 30 }, (_, k) => {
    const x = 60 + (k % 6) * 90;
    const y = 60 + Math.floor(k / 6) * 90;
    const wave = Array.from({ length: 24 }, (__, i) => `${x + i * 2.5},${(y + 14 * Math.sin(i / 3 + k)).toFixed(1)}`).join(' ');
    return `<polyline points="${wave}" fill="none" stroke="#1a56db" stroke-width="2" stroke-linecap="round"/>`;
  }).join('');
  await maker.setContent(`<body style="margin:0"><svg width="700" height="520">${scrawl}</svg></body>`);
  const board30 = await maker.pdf({ width: '700px', height: '540px' });
  await maker.setContent('<h1>Задача 1</h1><p>Спрос Q = 100 - P</p><table border="1"><tr><td>P</td><td>10</td></tr><tr><td>Q</td><td>90</td></tr></table><svg width="300" height="300"><path d="M20 10V280H290M20 20L280 270M20 270L280 20" fill="none" stroke="#000"/></svg>');
  const printed = await maker.pdf({ format: 'A4' });
  const sheet201 = '<svg style="display:block;break-after:page" width="600" height="700"><polyline points="60,60 90,90 120,60 150,90" fill="none" stroke="#1a56db" stroke-width="2"/></svg>';
  await maker.setContent(`<body style="margin:0">${sheet201.repeat(203)}</body>`);
  const thick = await maker.pdf({ width: '700px', height: '760px' });
  await maker.close();
  await imp.setInputFiles('input[type=file]', { name: 'idroo.pdf', mimeType: 'application/pdf', buffer: board30 });
  await count(imp, 30).catch(() => {});
  const moved = await items(imp);
  check('чужая доска из PDF: 30 штрихов стали 30 линиями', moved.length === 30 && moved.every((i) => i.tool === 'pen' && i.color === '#1a56db'), `${moved.length}: ${[...new Set(moved.map((i) => i.tool || i.kind))]}`);
  await imp.waitForTimeout(400);
  check('чужая доска из PDF: сразу видна на экране', await onScreen(imp, boxOf(moved[0])));
  await imp.screenshot({ path: path.join(shotsDir, 'field-import.png') });
  await imp.keyboard.press('Control+z');
  await count(imp, 0).then(() => check('чужая доска из PDF: одно «Отменить» убирает её целиком', true), () => check('чужая доска из PDF: одно «Отменить» убирает её целиком', false));
  await imp.setInputFiles('input[type=file]', { name: 'tasks.pdf', mimeType: 'application/pdf', buffer: printed });
  await count(imp, 1).catch(() => {});
  const sheet = await items(imp);
  check('печатный лист с таблицей и графиком остался картинкой', sheet.length === 1 && sheet[0].pdf === true, sheet.map((i) => i.tool || i.kind).join());

  // Больше 200 листов не берём, но молчать об этом нельзя.
  const long = await open('fieldroom11');
  await long.setInputFiles('input[type=file]', { name: 'long.pdf', mimeType: 'application/pdf', buffer: thick });
  const said = await long.waitForSelector('.notice', { timeout: 60000 }).then((n) => n.textContent(), () => '');
  check('PDF на 203 листа: перенеслись первые 200, и доска об этом говорит', /первые 200 страниц из \d+/.test(said) && (await items(long)).length === 200, `${(await items(long)).length}: ${said}`);
  await long.waitForTimeout(5000);
  check('предупреждение не исчезает само', await long.isVisible('.notice'));
  await long.screenshot({ path: path.join(shotsDir, 'field-import-notice.png') });
  await long.click('.notice button');
  check('предупреждение закрывается кнопкой', (await long.locator('.notice').count()) === 0);

  // Настоящая доска iDroo бывает 170 × 490 тысяч единиц: «Вся доска» показывает и её.
  const vast = await open('fieldroom9');
  await vast.evaluate(() => window.__board.setTool('pen'));
  await drag(vast, cx - 60, cy, cx + 60, cy + 20);
  await count(vast, 1);
  await vast.evaluate(() => {
    const map = window.__board.doc.getMap('strokes');
    const it = [...map.values()][0];
    map.set('far', { ...it, id: 'far', pts: it.pts.map((v, i) => v + [160000, 480000, 0][i % 3]) });
  });
  await count(vast, 2);
  await nav(vast, 'Вся доска').click();
  await vast.waitForTimeout(200);
  const ends = await items(vast);
  check('«Вся доска» помещает доску в полмиллиона единиц', (await Promise.all(ends.map((i) => onScreen(vast, boxOf(i))))).every(Boolean), await vast.textContent('.zoomctl'));

  // ---------- Класс на поле ----------
  const teacher = await open('fieldroom5');
  await teacher.evaluate(() => window.__board.setTool('pen'));
  await teacher.evaluate(() => window.__board.zoomTo(1, 5000, 5000));
  await drag(teacher, cx - 60, cy, cx + 60, cy);
  await teacher.evaluate(() => window.__board.zoomTo(1, 0, 0));
  await drag(teacher, cx - 60, cy, cx + 60, cy);
  const pupil = await open('fieldroom5');
  await count(pupil, 2);
  await teacher.waitForTimeout(300);
  await fromMore(teacher, 'Режим класса: лист каждому ученику');
  await teacher.locator('.popover button', { hasText: 'Раздать каждому то, что на экране' }).click();
  await pupil.waitForFunction(() => window.__board.currentMeta().owner === window.__board.me().id, null, { timeout: 8000 });
  check('класс: ученик на своём листе, розданы только видимые записи', (await items(pupil)).length === 3 && (await onScreen(pupil, boxOf((await items(pupil)).find((i) => i.page !== 'p1')))));
  await pupil.evaluate(() => window.__board.setTool('pen'));
  await drag(pupil, cx - 60, cy + 100, cx + 60, cy + 120);
  await count(teacher, 4);
  check('класс: ученик пишет на своём листе, а не на общем поле', (await items(teacher)).filter((i) => i.page !== 'p1').length === 2);
  await teacher.waitForSelector('.classcard');
  await teacher.waitForFunction(() => !/не начал/.test(document.querySelector('.classcard')?.textContent || 'не начал'), null, { timeout: 5000 }).then(
    () => check('класс: учитель видит, что ученик начал писать', true),
    () => check('класс: учитель видит, что ученик начал писать', false),
  );
  await teacher.screenshot({ path: path.join(shotsDir, 'field-class.png') });
  await nav(pupil, 'Общая доска').click();
  await pupil.waitForTimeout(100);
  check('класс: ученик вернулся на общую доску', await pupil.evaluate(() => window.__board.shownPage() === 'p1'));

  // ---------- Большая доска ----------
  const big = await open('fieldroom6');
  await big.evaluate(() => {
    const d0 = window.__board.doc;
    let seed = 5;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    d0.transact(() => {
      for (let i = 0; i < 5000; i++) {
        const x = rnd() * 4400;
        const y = rnd() * 15900;
        const pts = [];
        for (let k = 0; k < 20; k++) pts.push(Math.round(x + k * 4), Math.round(y + Math.sin(k) * 9), 0.5);
        d0.getMap('strokes').set(`b${i}`, { id: `b${i}`, page: 'p1', author: 1, tool: 'pen', color: '#1d1d1f', size: 2.5, th: 0.45, sim: 1, q: 1, pts, t: i });
      }
    }, 'e2e');
  });
  const move = await big.evaluate(async () => {
    window.__board.zoomTo(0.5, 2200, 3000);
    await new Promise((r) => setTimeout(r, 300));
    const live = document.getElementById('stage');
    const gaps = [];
    let last = performance.now();
    for (let i = 0; i < 60; i++) {
      live.dispatchEvent(new WheelEvent('wheel', { deltaY: 30, deltaX: 10, bubbles: true, cancelable: true }));
      await new Promise((r) => requestAnimationFrame(r));
      const now = performance.now();
      gaps.push(now - last);
      last = now;
    }
    gaps.sort((p, q) => p - q);
    // После сдвигов картинка обязана совпасть с отрисованной заново.
    const cv = document.getElementById('base');
    const grab = () => cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
    const moved = grab();
    window.__board.redraw();
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    const clean = grab();
    let diff = 0;
    for (let i = 0; i < clean.length; i += 4) if (Math.abs(clean[i] - moved[i]) > 90) diff++;
    return { median: gaps[30], diff: diff / (clean.length / 4) };
  });
  // Порог с большим запасом: на машине проверки нет видеокарты. Замеры — в docs/BOARD.md.
  check('5 000 линий: прокрутка без остановок', move.median < 60, `медиана кадра ${move.median.toFixed(1)} мс`);
  check('5 000 линий: сдвинутая картинка совпала с нарисованной заново', move.diff < 0.002, `разница ${(move.diff * 100).toFixed(3)} %`);

  check('ошибок JavaScript на страницах нет', errors.length === 0, errors.join('; '));
} finally {
  await browser.close();
  await board.close();
  fs.rmSync(dataDir, { recursive: true, force: true });
}

function unionOf(list) {
  const x = Math.min(...list.map((q) => q.x));
  const y = Math.min(...list.map((q) => q.y));
  return { x, y, w: Math.max(...list.map((q) => q.x + q.w)) - x, h: Math.max(...list.map((q) => q.y + q.h)) - y };
}

const failed = results.filter((r) => !r.ok).length;
console.log(`\nитог поля: ${results.length - failed} из ${results.length}`);
process.exit(failed ? 1 : 0);
