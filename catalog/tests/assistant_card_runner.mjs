/* Карточка задачи и главная: проверки поведения (22.12.2026). Сервер и движок настоящие, подменена
   только модель (сценарий в test_assistant_card_browser.py). Печатает `###CARD-JSON###{...}`. */
import { join } from 'node:path';
import { chromium } from 'playwright';

const { W_BASE: BASE, W_SESSION: SESSION, W_CARD: CARD, W_TALKED: TALKED, W_OLD: OLD, W_FILES: DIR, W_ONLY: ONLY } = process.env;
let browser;
try { browser = await chromium.launch(); } catch (e) { console.log('браузер не поднялся: ' + e.message); process.exit(3); }
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36';
const out = {};
const sleep = ms => new Promise(r => setTimeout(r, ms));
function must(ok, text) { if (!ok) throw new Error(text); }

async function check(name, fn) {
  if (ONLY && !ONLY.split(',').includes(name)) return;
  const row = out[name] = { errors: [] }, sent = [];
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, userAgent: UA });
  await ctx.addCookies([{ name: 'sessionid', value: SESSION, domain: new URL(BASE).hostname, path: '/' }]);
  ctx.setDefaultTimeout(8000);
  ctx.on('weberror', e => row.errors.push(e.error().message));
  ctx.on('request', r => { if (r.url().endsWith('/assistant/stream/')) sent.push(JSON.parse(r.postData())); });
  const page = async url => { const p = await ctx.newPage(); await p.goto(BASE + url, { waitUntil: 'load' }); return p; };
  try { await fn({ page, sent, ctx }); } catch (e) { row.fail = String((e && e.message) || e).slice(0, 600); }
  await ctx.close();
}
const has = (p, sel, text) => p.waitForFunction(([s, x]) => document.querySelector(s).innerText.includes(x), [sel, text]);
const ai = async p => { if (await p.isVisible('#seg-ai')) await p.click('#seg-ai'); };
const ask = async (p, text) => { await p.fill('#ai-text', text); await p.press('#ai-text', 'Enter'); };

/* Шаг авторского решения уходит в разговор цитатой, ответ помощника без рамки. */
await check('step', async ({ page, sent }) => {
  const p = await page(CARD);
  await p.click('#solbtn'); await p.click('#sol-feed [data-confirm="yes"]');
  await p.hover('#sol-feed .sol-step:has-text("Приравниваем")');
  await p.click('#sol-feed .sol-step:has-text("Приравниваем") .sol-ask');
  must((await p.innerText('#ai-quote')).includes('Приравниваем'), 'цитаты шага нет');
  must(!(await p.innerText('#ai-quote')).includes('Предельная выручка'), 'в цитату попал чужой шаг');
  await ask(p, 'почему так'); await has(p, '#help-feed', 'Ответ на реплику: почему так.');
  must(sent[0].quote.includes('Приравниваем') && sent[0].quote_source === 'solution', 'цитата ушла не как шаг решения');
  const look = await p.$eval('#help-feed .ai-msg--ai', n => { const s = getComputedStyle(n); return [s.backgroundColor, s.borderTopWidth]; });
  must(look[0] === 'rgba(0, 0, 0, 0)' && look[1] === '0px', 'ответ в рамке: ' + look);
});
/* Планшет: низ панели с полем и остатком запросов виден целиком. */
await check('tablet', async ({ page }) => {
  const p = await page(CARD);
  await p.setViewportSize({ width: 820, height: 1180 });
  if (!(await p.isVisible('#seg-ai'))) await p.click('[data-help-open="ai"]');
  await ai(p);
  const low = await p.$eval('.help-panel', n => n.getBoundingClientRect().bottom);
  must(low <= 1180, 'низ панели за краем экрана: ' + low);
});
/* Страницы работы прямо из карточки: порядок, показ прочитанного, исправление, первая ошибка. */
await check('pages', async ({ page, sent }) => {
  const p = await page(CARD); await ai(p);
  await p.setInputFiles('#ai-file', [join(DIR, 'лист1.jpg'), join(DIR, 'лист2.jpg')]);
  await p.waitForFunction(() => document.querySelectorAll('#ai-att .ai-chip').length === 2);
  await p.click('#ai-att [aria-label="Поставить страницу 2 раньше"]');
  must((await p.innerText('#ai-att')).indexOf('лист2') < (await p.innerText('#ai-att')).indexOf('лист1'), 'порядок не сменился');
  await ask(p, 'проверь решение');
  await p.waitForSelector('#help-feed .rd-cut img');
  must(sent[0].attachment_refs.length === 2, 'страницы не ушли');
  await p.click('.rd-fix'); await p.fill('.rd-e', 'Q = 20'); await p.click('.rd-ok');
  await has(p, '#help-feed', 'Первая ошибка на странице 1.');
  must(sent[1].reading === 'Q = 20', 'исправленное чтение не ушло');
  await p.reload({ waitUntil: 'load' }); await ai(p);
  await p.waitForSelector('#help-feed .rd-cut img');
  must((await p.$$('#help-feed .ai-msg--me .ai-thumb')).length === 2, 'после перезагрузки страниц у реплики нет');
});
/* Вопрос раньше истории: он остаётся в прежнем разговоре и стоит после старых реплик. */
await check('history_late', async ({ page, sent, ctx }) => {
  await ctx.route('**/chat-history/**', async r => { await sleep(1200); await r.continue(); });
  await ctx.route('**/chat/history/**', async r => { await sleep(1200); await r.continue(); });
  const p = await page(TALKED); await ai(p);
  await ask(p, 'новый вопрос'); await has(p, '#help-feed', 'Ответ на реплику: новый вопрос.');
  must(sent[0].thread_id === OLD, 'вопрос ушёл в другой разговор');
  const log = await p.innerText('#help-feed');
  must(log.includes('давний ответ') && log.indexOf('давний ответ') < log.indexOf('новый вопрос'), 'старые реплики встали ниже новой');
});
/* Главная: «Новый разговор» во время ответа. Старый ответ не приходит, следующий вопрос в новой ветке. */
await check('home_new', async ({ page, sent }) => {
  const p = await page('/');
  await p.fill('#ask', 'долгий ответ'); await p.click('#askf [type=submit]'); await has(p, '#asklog', 'Начало долгого.');
  await p.click('#asknew'); await sleep(2000);
  must(!(await p.innerText('#asklog').catch(() => '')).includes('долгого'), 'старый ответ пришёл в новый разговор');
  await p.fill('#ask', 'другой вопрос'); await p.click('#askf [type=submit]'); await has(p, '#asklog', 'Ответ на реплику: другой вопрос.');
  must(sent[1].thread_id !== sent[0].thread_id || !sent[1].thread_id, 'вопрос ушёл в прежнюю ветку');
  await p.reload({ waitUntil: 'load' });
  must(!(await p.innerText('#asklog')).includes('долгий'), 'после обновления вернулся старый разговор');
});
/* Главная в двух вкладках: у каждой свой разговор; копия вкладки не пишет в разговор оригинала. */
await check('home_tabs', async ({ page, sent, ctx }) => {
  const a = await page('/');
  await a.fill('#ask', 'первая вкладка'); await a.click('#askf [type=submit]'); await has(a, '#asklog', 'Ответ на реплику: первая вкладка.');
  const b = await page('/');
  must(!(await b.innerText('#asklog').catch(() => '')).includes('первая'), 'разговор виден в чужой вкладке');
  await b.fill('#ask', 'вторая вкладка'); await b.click('#askf [type=submit]'); await has(b, '#asklog', 'Ответ на реплику: вторая вкладка.');
  await a.fill('#ask', 'снова первая'); await a.click('#askf [type=submit]'); await has(a, '#asklog', 'Ответ на реплику: снова первая.');
  must(sent[2].thread_id && sent[2].thread_id !== sent[1].thread_id, 'вкладки пишут в один разговор');
  // «Дублировать вкладку» копирует sessionStorage: то же делает window.open.
  const [c] = await Promise.all([ctx.waitForEvent('page'), a.evaluate(() => { window.open(location.href); })]);
  await c.waitForLoadState('load'); await has(c, '#asklog', 'снова первая');
  await c.fill('#ask', 'копия вкладки'); await c.click('#askf [type=submit]'); await has(c, '#asklog', 'Ответ на реплику: копия вкладки.');
  must(sent[3].thread_id !== sent[2].thread_id, 'копия вкладки пишет в разговор оригинала');
});
await browser.close();
console.log('###CARD-JSON###' + JSON.stringify(out));
