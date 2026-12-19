import { createRequire } from 'node:module'; const playwright = createRequire(import.meta.url)('playwright');
const browser = await playwright.chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1100, height: 800 } });
const p = await ctx.newPage();
await p.goto('file:///home/user/qls/board/public/standalone.html');
await p.waitForFunction(() => window.__board?.pageCount() === 1);
await p.evaluate(() => { window.__board.zoomTo(1, 500, 380); window.__board.setTool('pen'); });
const box = await p.locator('#live').boundingBox();
const ox = box.x + 300, oy = box.y + 200;
// дрожащая U-образная кривая (AC)
await p.mouse.move(ox, oy); await p.mouse.down();
for (let i = 0; i <= 60; i++) { const t = i / 60; const x = ox + 300 * t; const y = oy + 240 * (1 - (2 * t - 1) ** 2) * 0.9 + Math.sin(i * 1.7) * 3; await p.mouse.move(x, y); }
await p.waitForTimeout(700);
await p.mouse.up();
// подпись "AC" рукой с паузой — не должна выровняться
await p.mouse.move(ox + 320, oy - 10); await p.mouse.down();
for (let i = 0; i <= 12; i++) await p.mouse.move(ox + 320 + i * 2, oy - 10 + (i % 2 ? 6 : -6));
await p.waitForTimeout(700); await p.mouse.up();
const r = await p.evaluate(() => Array.from(window.__board.doc.getMap('strokes').values()).map((it) => it.pts.length / 3));
console.log(r);
await p.screenshot({ path: '/tmp/repro/curve.png', clip: { x: box.x + 270, y: box.y + 170, width: 420, height: 300 } });
await browser.close();
