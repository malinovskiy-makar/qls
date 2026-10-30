// У9: блок «С телефона» (QR) — виден на компьютере, скрыт на 390 и на сенсоре без мыши.
// node qr_check.mjs --login-file=<логин:пароль> <комплект>
import fs from 'node:fs';
import { chromium } from '../../../node_modules/playwright/index.mjs';
const BASE = process.env.PROBE_BASE || 'http://127.0.0.1:8097';
const login = (process.argv.find(a => a.startsWith('--login-file=')) || '').split('=')[1];
const kit = process.argv.filter(a => !a.startsWith('--')).slice(2)[0] || '562';
const [u, p] = fs.readFileSync(login, 'utf8').trim().split(':');
const browser = await chromium.launch();
let fails = 0, native = 0;
for (const [name, opts] of [['1280 мышь', { viewport: { width: 1280, height: 900 } }],
                            ['390 телефон', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }],
                            ['1024 планшет-сенсор', { viewport: { width: 1024, height: 1366 }, isMobile: true, hasTouch: true }]]) {
  const ctx = await browser.newContext(opts);
  await ctx.addCookies([{ name: 'weco_consent', value: 'necessary', url: BASE }]);
  const page = await ctx.newPage();
  page.on('dialog', d => { native += 1; d.dismiss(); });
  await page.goto(BASE + '/login/');
  await page.fill('input[name="username"]', u);
  await page.fill('input[name="password"]', p);
  await Promise.all([page.waitForLoadState('networkidle'), page.click('form [type="submit"]')]);
  await page.goto(`${BASE}/olympiads/vseros/variant/${kit}/?mode=free`, { waitUntil: 'networkidle' });
  const resume = page.getByRole('button', { name: 'Продолжить' });
  if (await resume.count()) await Promise.all([page.waitForURL('**/take/**'), resume.first().click()]);
  else await Promise.all([page.waitForURL('**/take/**'),
    page.locator('.om-mode', { hasText: 'Без времени' }).getByRole('button', { name: 'Начать' }).click()]);
  await page.goto(page.url().split('?')[0] + '?task=2', { waitUntil: 'networkidle' });
  const photo = page.locator('label:visible', { hasText: 'Фото' }).first();
  if (await photo.count()) await photo.click();
  const st = await page.evaluate(() => {
    const vis = el => el && getComputedStyle(el).display !== 'none' && el.offsetParent !== null;
    const qr = [...document.querySelectorAll('.om-qrway')].find(e => e.closest('[hidden]') === null && e.closest('.om-sol, .om-task, form') !== null) || document.querySelector('.om-qrway');
    const cam = [...document.querySelectorAll('.om-phone-only')].filter(vis).map(e => e.textContent.trim());
    return { qrExists: !!qr, qrVisible: vis(qr), phoneButtons: cam };
  });
  const wantQr = name.startsWith('1280');
  const ok = st.qrExists && st.qrVisible === wantQr && (wantQr || st.phoneButtons.length === 2);
  if (!ok) fails += 1;
  console.log((ok ? 'ок  ' : 'ПЛОХО ') + name, JSON.stringify(st));
  await ctx.close();
}
await browser.close();
console.log('нативных окон: ' + native);
console.log('ИТОГО: прогонов 3, провалов ' + (fails + native));
process.exit(fails + native ? 1 : 0);
