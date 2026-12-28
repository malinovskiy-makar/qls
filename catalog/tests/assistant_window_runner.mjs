/* Окно помощника: проверки поведения (22.12.2026). Сервер и движок настоящие, подменена только модель
   (сценарий в test_assistant_window_browser.py). Печатает `###WINDOW-JSON###{...}`. */
import { join } from 'node:path';
import { chromium } from 'playwright';

const { W_BASE: BASE, W_SESSION: SESSION, W_PROBLEM: PK, W_FILES: DIR, W_ONLY: ONLY } = process.env;
let browser;
try { browser = await chromium.launch(); } catch (e) { console.log('браузер не поднялся: ' + e.message); process.exit(3); }
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36';
const out = {};
const sleep = ms => new Promise(r => setTimeout(r, ms));
function must(ok, text) { if (!ok) throw new Error(text); }

async function check(name, fn, view = { width: 1440, height: 900 }) {
  if (ONLY && !ONLY.split(',').includes(name)) return;
  const row = out[name] = { errors: [] };
  const ctx = await browser.newContext({ viewport: view, userAgent: UA });
  await ctx.addCookies([{ name: 'sessionid', value: SESSION, domain: new URL(BASE).hostname, path: '/' }]);
  const p = await ctx.newPage();
  p.setDefaultTimeout(8000);
  p.on('pageerror', e => row.errors.push(e.message));
  const sent = [];
  p.on('request', r => { if (r.url().endsWith('/assistant/stream/')) sent.push(JSON.parse(r.postData())); });
  const t = {
    p, sent, ctx,
    open: (q = '') => p.goto(BASE + '/assistant/' + q, { waitUntil: 'load' }),
    ask: async text => { await p.fill('#aw-in', text); await p.press('#aw-in', 'Enter'); },
    has: text => p.waitForFunction(x => document.querySelector('#aw-log').innerText.includes(x), text),
    log: () => p.$eval('#aw-log', n => n.innerText),
    idle: () => p.waitForFunction(() => document.querySelector('#aw-stop').hidden && !document.querySelector('#aw-log .tk-status')),
    draft: () => p.inputValue('#aw-in'),
  };
  try { await fn(t); } catch (e) { row.fail = String((e && e.message) || e).slice(0, 600); }
  await ctx.close();
}
const slow = (p, url, ms) => p.route(url, async r => { await sleep(ms); await r.continue(); });
const thread = p => p.evaluate(() => new URLSearchParams(location.search).get('thread'));

/* Отправка во время привязки задачи: вопрос не пропадает и уходит уже с задачей. */
await check('send_while_binding', async ({ p, sent, open, ask, has }) => {
  await slow(p, '**/api/assistant/context/', 1200);
  await open('?problem=' + PK);
  await ask('с чего начать');
  await has('Ответ на реплику: с чего начать.');
  must(sent.length === 1 && sent[0].context_token, 'реплика ушла без задачи');
});
/* Задача не прикрепилась: вопрос вернулся в поле, модель не вызвана. */
await check('binding_failed', async ({ p, sent, open, ask, draft }) => {
  await p.route('**/api/assistant/context/', async r => { await sleep(500); await r.fulfill({ status: 404, contentType: 'application/json', body: '{"error": "Этой задачи сейчас нет в каталоге."}' }); });
  await open('?problem=' + PK);
  await ask('не потеряйся');
  await p.waitForFunction(() => document.querySelector('#aw-in').value === 'не потеряйся');
  must(!sent.length, 'модель вызвана без задачи');
  must((await p.innerText('#aw-ferr')).includes('нет в каталоге'), 'причина не показана');
});
/* Черновик и страницы остаются в своём разговоре, в чужой не уезжают. */
await check('draft_stays', async ({ p, open, ask, has, idle, draft }) => {
  await open();
  await ask('разговор первый'); await has('Ответ на реплику: разговор первый.'); await idle();
  const a = await thread(p);
  await p.click('#aw-new'); await ask('разговор второй'); await has('Ответ на реплику: разговор второй.'); await idle();
  await p.click(`.aw-it[data-id="${a}"] a`); await has('разговор первый');
  await p.fill('#aw-in', 'черновик первого');
  await slow(p, '**/api/assistant/files/', 700);
  await p.setInputFiles('#aw-file', join(DIR, 'лист1.jpg'));
  await p.click('.aw-it:has-text("разговор второй") a'); await has('разговор второй');
  await sleep(1200);
  must(await draft() === '', 'черновик уехал в другой разговор');
  must(await p.$$eval('.aw-fchip', x => x.length) === 0, 'страница уехала в другой разговор');
  await p.click(`.aw-it[data-id="${a}"] a`); await has('разговор первый');
  await p.waitForSelector('.aw-fchip img');
  must(await draft() === 'черновик первого', 'черновик потерян');
});
/* Своя последняя реплика меняется: ход заново, прежний пропал из ленты и после перезагрузки. */
await check('edit_last', async ({ p, sent, open, ask, has, idle, log }) => {
  await open();
  await ask('первый вариант'); await has('Ответ на реплику: первый вариант.'); await idle();
  await p.click('.aw-mine'); await p.fill('.aw-edit textarea', 'второй вариант'); await p.click('.aw-edit [type=submit]');
  await has('Ответ на реплику: второй вариант.'); await idle();
  must(sent[1].replaces === sent[0].turn_uuid, 'не сказано, что заменяем');
  await p.reload({ waitUntil: 'load' }); await has('Ответ на реплику: второй вариант.');
  must(!(await log()).includes('первый вариант'), 'прежний ход виден');
  must(await p.$$eval('.aw-mine', x => x.length) === 1, 'правится не только последняя реплика');
});
/* Страницы: порядок, показ прочитанного, исправление, затем первая ошибка. Задача не нужна. */
await check('pages', async ({ p, sent, open, ask, has, idle }) => {
  await open();
  await p.click('#aw-clip'); must(await p.isVisible('#aw-drop'), 'нет места для файлов');
  await p.setInputFiles('#aw-file', [join(DIR, 'лист1.jpg'), join(DIR, 'лист2.jpg')]);
  await p.waitForFunction(() => document.querySelectorAll('.aw-fchip img').length === 2);
  await p.click('.aw-fchip:nth-child(2) [aria-label*="раньше"]');
  await ask('проверь решение');
  await p.waitForSelector('.rd-cut img');
  must((await p.$$eval('.rd-t .katex', x => x.length)) === 2, 'формулы прочитанного не нарисованы');
  must(sent[0].attachment_refs.length === 2, 'страницы не ушли');
  await p.click('.rd-fix'); await p.fill('.rd-e', 'Q = 3000 - 140P, P <= 10'); await p.click('.rd-ok');
  await has('Первая ошибка на странице 1'); await idle();
  must(sent[1].reading === 'Q = 3000 - 140P, P <= 10', 'исправленное чтение не ушло: ' + sent[1].reading);
  must(await p.isVisible('#aw-mat'), 'материалов нет на полке');
  must(!(await p.$('.rd-act')), 'кнопки прошлого шага ещё активны');
});
/* Съёмка с телефона: код, страница без входа, лист появился в разговоре, ссылка одноразовая. */
await check('phone', async ({ p, open }) => {
  await open();
  await p.click('#aw-clip');
  const [r] = await Promise.all([p.waitForResponse('**/files/link/'), p.click('#aw-qr-b')]);
  const { url } = await r.json();
  await p.waitForSelector('.aw-qr img');
  const guest = await browser.newContext({ viewport: { width: 390, height: 844 }, userAgent: UA }), m = await guest.newPage();
  m.setDefaultTimeout(8000);
  await m.goto(url); await m.setInputFiles('#ph-file', join(DIR, 'лист1.jpg')); await m.click('#ph-send'); await m.waitForSelector('#ph-done:not([hidden])');
  must((await m.goto(url)).status() === 404, 'ссылка сработала второй раз');
  await guest.close();
  await p.waitForSelector('.aw-fchip img');
  must(await p.isHidden('#aw-drop'), 'код не закрылся');
});
/* Меню разговора: закрепить, переименовать, удалить с подтверждением; клавиатура закрывает меню. */
await check('menu', async ({ p, open, ask, has, idle }) => {
  await open();
  await ask('для меню'); await has('Ответ на реплику: для меню.'); await idle();
  const row = '.aw-it:has(a[aria-current])';
  await p.hover(row); await p.click(row + ' .aw-more-b'); await p.keyboard.press('Escape');
  must(!(await p.$('.aw-it .aw-menu')), 'Esc не закрыл меню');
  await p.click(row + ' .aw-more-b'); await p.click('.aw-menu >> text=Закрепить'); await p.waitForSelector(row + ' .pin');
  await p.click(row + ' .aw-more-b'); await p.click('.aw-menu >> text=Переименовать'); await p.fill('.aw-it .aw-ren input', 'Моё название'); await p.keyboard.press('Enter');
  await p.waitForFunction(() => document.querySelector('#aw-title').textContent === 'Моё название');
  await p.click('#aw-new'); await ask('лишний разговор'); await has('Ответ на реплику: лишний разговор.'); await idle();
  await p.waitForSelector(row + ':has-text("лишний")');
  await p.click(row + ' .aw-more-b'); await p.click('.aw-menu >> text=Удалить'); await p.click('.aw-del .yes');
  await p.waitForSelector('#aw-empty:not([hidden])');
  await p.waitForFunction(() => !document.querySelector('#aw-list').innerText.match(/лишний|Удалить/));
});
/* Телефон: задачу можно посмотреть и убрать, поле и кнопки видны, цели от 44 px, вбок не едет. */
await check('narrow', async ({ p, sent, open, ask, has, idle }) => {
  await open('?problem=' + PK);
  await p.waitForSelector('#aw-strip-t:visible');
  await p.click('#aw-strip-t'); must((await p.innerText('#aw-cond')).includes('Монополист'), 'условия нет');
  await p.click('#aw-cond [data-unbind]'); must(await p.isHidden('#aw-strip'), 'задача не убралась');
  await ask('без задачи'); await has('Ответ на реплику: без задачи.'); await idle();
  must(!sent[0].context_token, 'задача ушла после отвязки');
  await p.click('#aw-burger'); await p.waitForSelector('#aw-new:visible'); await sleep(300);
  await p.keyboard.press('Escape'); await p.waitForFunction(() => getComputedStyle(document.querySelector('#aw-side')).visibility === 'hidden');
  const bad = await p.evaluate(() => Array.from(document.querySelectorAll('.aw button,.aw a')).filter(n => n.checkVisibility({ visibilityProperty: true }) && !n.closest('.aw-m .md')).map(n => { const r = n.getBoundingClientRect(); return [n.id || n.className, Math.round(r.width), Math.round(r.height)]; }).filter(x => x[1] < 44 || x[2] < 44));
  must(!bad.length, 'мелкие цели: ' + JSON.stringify(bad));
  must(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'страница едет вбок');
  must(await p.isHidden('.tg-fab'), 'кружок Telegram поверх поля');
}, { width: 390, height: 844 });
/* Лимит: вместо поля карточка, разговор на месте. */
await check('limit', async ({ p, open, ask, has }) => {
  await p.route('**/api/assistant/stream/', r => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ reply: 'На сегодня вопросы закончились.', error: 'limit', quota_state: { day_left: 0, day_limit: 10 } }) }));
  await p.route('**/api/assistant/threads/?**', r => r.fulfill({ status: 200, contentType: 'application/json', body: '{"threads": []}' }));
  await open();
  await ask('ещё один'); await has('На сегодня вопросы закончились.');
  must((await p.innerText('#aw-limit')).includes('10 из 10 вопросов на сегодня'), 'карточки лимита нет');
  must(await p.isHidden('#aw-form'), 'поле ещё открыто');
});
/* Оценка со словами: комментарий остаётся под ответом и после перезагрузки. */
await check('rating_comment', async ({ p, open, ask, has, idle }) => {
  await open();
  await ask('оценю этот ответ'); await has('Ответ на реплику: оценю этот ответ.'); await idle();
  await p.click('.aw-tools [aria-label="Не помогло"]');
  await p.fill('.aw-say input', 'Не проверил край');
  await p.press('.aw-say input', 'Enter');
  await p.waitForSelector('.aw-said'); must(!(await p.$('.aw-say')), 'форма осталась');
  await p.reload(); await p.waitForSelector('.aw-said');
  must((await p.innerText('.aw-said')).includes('Не проверил край'), 'комментарий не сохранился');
  must(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'страница едет вбок');
}, { width: 390, height: 844 });
/* Память: список заметок открывается из истории, одна стирается, потом все; на телефоне помещается. */
await check('memory', async ({ p, open }) => {
  await open();
  await p.click('#aw-burger'); await p.click('#aw-mem-b');
  await p.waitForFunction(() => document.querySelectorAll('#aw-mem-l li').length === 3);
  must(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'страница едет вбок');
  must(await p.evaluate(() => [...document.querySelectorAll('#aw-mem button')].every(n => n.getBoundingClientRect().height >= 44)), 'мелкие цели');
  await p.click('#aw-mem-l li:first-child button');
  await p.waitForFunction(() => document.querySelectorAll('#aw-mem-l li').length === 2);
  must(!(await p.innerText('#aw-mem-l')).includes('10 класс'), 'стёрлась не та заметка');
  await p.click('#aw-mem-all');
  await p.waitForFunction(() => !document.querySelectorAll('#aw-mem-l li').length && document.querySelector('#aw-mem-n').textContent.startsWith('Пока ничего'));
  await p.click('#aw-mem-x'); must(await p.isHidden('#aw-mem'), 'окно не закрылось');
}, { width: 390, height: 844 });
await browser.close();
console.log('###WINDOW-JSON###' + JSON.stringify(out));
