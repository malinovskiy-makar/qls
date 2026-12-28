// Пальцы и карандаш настоящими событиями браузера (через CDP): щипок, двойной
// тап, кнопки, выделение и перенос пальцем. Синтетические PointerEvent из
// e2e.mjs не ловили отзыв от 28.12: палец в щипке терялся, пока карандаш над
// экраном. Запуск: npm run build && node tests/touch.e2e.mjs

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

const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'board-touch-'));
const board = createBoardServer({ port: 0, host: '127.0.0.1', dataDir });
const port = await board.listen();
const results = [];
const check = (name, ok, extra = '') => {
  results.push(ok);
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${extra ? ` — ${extra}` : ''}`);
};

const browser = await playwright.chromium.launch();
try {
  const ctx = await browser.newContext({ viewport: { width: 1180, height: 760 }, hasTouch: true });
  const p = await ctx.newPage();
  const errors = [];
  p.on('pageerror', (e) => errors.push(e.message));
  await p.goto(`http://127.0.0.1:${port}/board/?b=touchroom1`);
  await p.waitForFunction(() => window.__board?.provider?.synced);
  const cdp = await ctx.newCDPSession(p);
  const sleep = (ms) => p.waitForTimeout(ms);
  const pen = (type, x, y, buttons = 0) => cdp.send('Input.dispatchMouseEvent', {
    type, x, y, button: type === 'mouseMoved' && !buttons ? 'none' : 'left', buttons, pointerType: 'pen', force: 0.5, clickCount: 1,
  });
  const penLine = async (x0, y0, x1, y1) => {
    await pen('mouseMoved', x0, y0);
    await pen('mousePressed', x0, y0, 1);
    for (let i = 1; i <= 8; i++) await pen('mouseMoved', x0 + ((x1 - x0) * i) / 8, y0 + ((y1 - y0) * i) / 8, 1);
    await pen('mouseReleased', x1, y1);
  };
  // Палец: [x, y, радиус пятна].
  const touch = (type, pts) => cdp.send('Input.dispatchTouchEvent', {
    type, touchPoints: pts.map(([x, y, r = 20], id) => ({ x, y, radiusX: r, radiusY: r, id })),
  });
  const state = () => p.evaluate(() => ({ ...window.__board.cam(), kind: window.__board.settings.kind, lines: window.__board.strokeCount(), sel: window.__board.selectionSize() }));
  const pinch = async (r0, r1, hover) => {
    await p.evaluate(() => window.__board.zoomTo(1, 0, 0));
    if (hover) await pen('mouseMoved', 900, 600);
    await touch('touchStart', [[500, 400, r0]]);
    await touch('touchStart', [[500, 400, r0], [600, 400, r1]]);
    for (let i = 1; i <= 8; i++) {
      if (hover) await pen('mouseMoved', 900 + i, 600);
      await touch('touchMove', [[500 - 12 * i, 400, r0], [600 + 12 * i, 400, r1]]);
      await sleep(16);
    }
    await touch('touchEnd', []);
    return (await state()).z;
  };
  const doubleTap = async (hover, r) => {
    await p.evaluate(() => window.__board.setTool('pen'));
    for (let k = 0; k < 2; k++) {
      if (hover) await pen('mouseMoved', 900 + k, 600);
      await touch('touchStart', [[500, 400, r]]);
      await sleep(60);
      await touch('touchEnd', []);
      await sleep(120);
    }
    return (await state()).kind;
  };
  const near = (z) => z > 2.5 && z < 3.2; // пальцы разошлись в 2,92 раза

  await penLine(300, 300, 500, 420);
  await sleep(600);
  for (const [name, r0, r1, hover] of [
    ['щипок', 20, 20], ['щипок, второй палец — большой', 20, 45], ['щипок, большой палец первым', 45, 20],
    ['щипок, пока карандаш над экраном', 20, 20, true],
  ]) {
    const z = await pinch(r0, r1, hover);
    check(`${name} приближает`, near(z), `масштаб ${z.toFixed(2)}`);
    await sleep(500);
  }
  await penLine(300, 340, 500, 460);
  const zAfter = await pinch(20, 20);
  check('щипок сразу после линии приближает', near(zAfter), `масштаб ${zAfter.toFixed(2)}`);
  await sleep(500);
  for (const [name, hover, r] of [['двойной тап', false, 20], ['двойной тап, карандаш над экраном', true, 20], ['двойной тап большим пальцем', false, 45]]) {
    const kind = await doubleTap(hover, r);
    check(`${name} включает ластик`, kind === 'eraser', kind);
    await sleep(500);
  }
  await p.evaluate(() => window.__board.setTool('pen'));
  await pen('mouseMoved', 900, 600);
  const bb = await p.locator('button[aria-label^="Ластик"]').first().boundingBox();
  await touch('touchStart', [[bb.x + 10, bb.y + 10]]);
  await touch('touchEnd', []);
  await sleep(150);
  check('кнопка нажимается пальцем, пока карандаш над экраном', (await state()).kind === 'eraser');

  // Рука лежит двумя пятнами и ползёт, но не раздвигается: лист стоит.
  await p.evaluate(() => window.__board.setTool('pen'));
  const still = await state();
  await touch('touchStart', [[500, 500, 70], [600, 560, 70]]);
  for (let i = 1; i <= 6; i++) await touch('touchMove', [[500 + 4 * i, 500 + 3 * i, 70], [600 + 4 * i, 560 + 3 * i, 70]]);
  await touch('touchEnd', []);
  const after = await state();
  check('рука, которая ползёт по экрану, лист не двигает', after.x === still.x && after.y === still.y && after.z === still.z && after.lines === still.lines);
  await sleep(500);

  // «Выделение»: палец выбирает и тащит, мимо — двигает лист.
  await p.evaluate(() => {
    const m = window.__board.doc.getMap('strokes');
    m.set('txt', { kind: 'text', id: 'txt', page: 'p1', x: 0, y: 0, text: 'Монополия', fs: 40, color: '#111827', t: 1 });
    window.__board.zoomTo(1, 100, 24);
    window.__board.setTool('lasso');
  });
  await sleep(100);
  const box = await p.locator('#live').boundingBox();
  const cx = box.x + box.width / 2;
  const cy = box.y + box.height / 2;
  const where = () => p.evaluate(() => { const t = window.__board.doc.getMap('strokes').get('txt'); return { x: t.x, y: t.y, fs: t.fs }; });
  await touch('touchStart', [[cx, cy]]);
  await touch('touchEnd', []);
  await sleep(100);
  check('«Выделение»: палец выбирает', (await state()).sel === 1);
  await touch('touchStart', [[cx, cy]]);
  for (let i = 1; i <= 5; i++) await touch('touchMove', [[cx + 20 * i, cy + 10 * i]]);
  await touch('touchEnd', []);
  const moved = await where();
  check('«Выделение»: палец тащит выделенное', Math.abs(moved.x - 100) < 3 && Math.abs(moved.y - 50) < 3, JSON.stringify(moved));

  // Точка размера работает и с пером в руке: раньше из неё выходила чёрная линия.
  const knob = await p.evaluate(() => {
    const B = window.__board;
    const t = B.doc.getMap('strokes').get('txt');
    const c = B.cam();
    const b = B.selectionBox();
    return { x: (b.x + b.w - c.x) * c.z, y: (b.y + b.h - c.y) * c.z, fs: t.fs };
  });
  await p.evaluate(() => {
    window.__board.settings.kind = 'pen'; // как после вставки задачи: перо в руке, карточка выделена
  });
  const before = (await state()).lines;
  await penLine(box.x + knob.x, box.y + knob.y, box.x + knob.x + 120, box.y + knob.y + 60);
  const grown = await where();
  check('точка размера с пером в руке меняет размер, а не рисует линию', grown.fs > knob.fs * 1.2 && (await state()).lines === before, `кегль ${knob.fs} → ${grown.fs}`);

  // Safari на iPad кладёт в пачку замеров и прошлую пачку. Подделываем это:
  // линия должна записаться один раз, туда-обратно перо не ходило.
  await p.evaluate(() => {
    let past = [];
    PointerEvent.prototype.getCoalescedEvents = function repeats() {
      const now = [this];
      const list = [...past, ...now];
      past = list.slice(-3);
      return list;
    };
    window.__board.setTool('pen');
    window.__board.clearSelection?.();
    window.__board.zoomTo(1, 0, 0);
  });
  const known = await p.evaluate(() => [...window.__board.doc.getMap('strokes').keys()]);
  await penLine(200, 300, 520, 420);
  const drawn = await p.evaluate((ids) => {
    const it = [...window.__board.doc.getMap('strokes').values()].find((v) => !ids.includes(v.id) && v.pts);
    const xs = it ? it.pts.filter((_, i) => i % 3 === 0) : [];
    return { n: xs.length, back: xs.filter((x, i) => i && x < xs[i - 1]).length };
  }, known);
  check('повторы замеров Safari не попадают в линию', drawn.n >= 8 && drawn.back === 0, JSON.stringify(drawn));

  check('ошибок JavaScript нет', errors.length === 0, errors.join('; '));
} finally {
  await browser.close();
  await board.close();
  fs.rmSync(dataDir, { recursive: true, force: true });
}
const failed = results.filter((ok) => !ok).length;
console.log(`\nитог касаний: ${results.length - failed} из ${results.length}`);
process.exit(failed ? 1 : 0);
