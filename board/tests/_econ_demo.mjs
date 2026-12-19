import { createRequire } from 'node:module'; const playwright = createRequire(import.meta.url)('playwright');
const browser = await playwright.chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1200, height: 860 }, deviceScaleFactor: 1 });
const p = await ctx.newPage();
const errors = []; p.on('pageerror', (e) => errors.push(e.message));
await p.goto('file:///home/user/qls/board/public/standalone.html');
await p.waitForFunction(() => window.__board?.pageCount() === 1);
await p.evaluate(() => window.__board.zoomTo(1, 500, 380));
const box = await p.locator('#live').boundingBox();
const cam = await p.evaluate(() => window.__board.cam());
const S = (x, y) => [box.x + (x - cam.x) * cam.z, box.y + (y - cam.y) * cam.z];
const drag = async (a, b, steps = 12) => { await p.mouse.move(...S(...a)); await p.mouse.down(); await p.mouse.move(...S(...b), { steps }); await p.mouse.up(); };
const tap = async (a) => { await p.mouse.move(...S(...a)); await p.mouse.down(); await p.mouse.up(); };
// оси
await p.evaluate(() => { window.__board.setTool('shape'); window.__board.settings.shape.shape = 'axes'; });
await drag([200, 600], [700, 200]);
// спрос и предложение — линии
await p.evaluate(() => { window.__board.settings.shape.shape = 'line'; });
await drag([230, 260], [640, 560]);
await drag([230, 560], [640, 260]);
// точка у пересечения (435, 410)
await p.evaluate(() => window.__board.setTool('point'));
await tap([440, 405]);
// заливка: излишек потребителя — (200,260)->(200,410)->E
await p.evaluate(() => window.__board.setTool('area'));
await tap([203, 263]); await tap([202, 412]); await tap([438, 407]); await p.keyboard.press('Enter');
// таблица
await p.evaluate(() => window.__board.setTool('lasso'));
await p.click('button[aria-label="Таблица на лист"]');
await p.click('.popover button[aria-label="Таблица: Q, P, TR, MR"]');
await p.keyboard.type('1'); await p.keyboard.press('Tab'); await p.keyboard.type('90'); await p.keyboard.press('Tab'); await p.keyboard.type('90'); await p.keyboard.press('Escape');
// текст с индексом
await p.evaluate(() => window.__board.setTool('text'));
await tap([720, 300]);
await p.keyboard.type('Q_d = 100 − P^*');
await p.mouse.click(...S(900, 700));
await p.waitForTimeout(300);
const items = await p.evaluate(() => Array.from(window.__board.doc.getMap('strokes').values()).map((it) => ({ k: it.kind, x: it.x, y: it.y, ox: it.ox, label: it.label, lx: it.lx, pts: it.pts?.length, cells: it.cells?.[1] })));
console.log(JSON.stringify(items));
console.log('errors', errors);
await p.screenshot({ path: '/tmp/repro/econ.png' });
await browser.close();
