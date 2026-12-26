/* Поток ответа в трёх местах: окно, главная, карточка (22.12.2026). Сервер и движок настоящие,
   подменён только поставщик (сценарий в test_assistant_stream_browser.py).
   Печатает `###STREAM-JSON###{...}`. */
import { chromium } from 'playwright';

const { S_BASE: BASE, S_SESSION: SESSION, S_CARD: CARD } = process.env;
let browser;
try { browser = await chromium.launch(); } catch (e) { console.log('браузер не поднялся: ' + e.message); process.exit(3); }
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 },
  userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36' });
await ctx.addCookies([{ name: 'sessionid', value: SESSION, domain: new URL(BASE).hostname, path: '/' }]);

const out = {};
const PLACES = {
  window: { url: '/assistant/', input: '#aw-in', send: '#aw-send', stop: '#aw-stop', log: '#aw-log' },
  home: { url: '/', input: '#ask', send: '#askf [type=submit]', stop: '#askf [type=submit]', log: '#asklog' },
  card: { url: CARD, input: '#ai-text', send: '#ai-send', stop: '#ai-send', log: '#help-feed' },
};
for (const [key, s] of Object.entries(PLACES)) {
  const page = await ctx.newPage(), row = out[key] = { errors: [], keys: [] };
  page.setDefaultTimeout(15000);
  page.on('pageerror', e => row.errors.push(e.message));
  page.on('request', r => { if (r.url().endsWith('/assistant/stream/')) row.keys.push(JSON.parse(r.postData()).turn_uuid); });
  const text = () => page.$eval(s.log, n => n.innerText);
  const has = t => page.waitForFunction(([sel, x]) => document.querySelector(sel).innerText.includes(x), [s.log, t]);
  const idle = () => page.waitForFunction(sel => !document.querySelector(sel + ' .tk-status'), s.log);
  const ask = async q => { await page.fill(s.input, q); await page.click(s.send); };
  try {
    await page.goto(BASE + s.url, { waitUntil: 'load' });
    if (key === 'card') { const step = await page.$('#help-ladder [data-step="ai"]'); if (step && await step.isVisible()) await step.click(); }
    // 1. Подборка: статус инструмента, текст до конца ответа, карточки, варианты.
    // Наблюдатель помнит всё, что мелькнуло: статус живёт доли секунды, опрос его пропускает.
    await page.$eval(s.log, n => { window.seen = []; new MutationObserver(() => window.seen.push(n.textContent)).observe(n, { childList: true, subtree: true, characterData: true }); });
    await ask('подбери задачу');
    await has('Конец ответа.');
    await idle();
    await has('Разминка на MR = MC');
    row.seen = await page.evaluate(() => window.seen);
    row.cards = await page.$$eval(s.log + ' .tk-task', l => l.map(n => ({ text: n.innerText, href: n.querySelector('.tk-go').getAttribute('href') })));
    // 2. «Остановить» посреди ответа.
    await ask('длинный ответ');
    await has('Первая фраза.');
    await page.click(s.stop);
    await idle();
    row.stopped = await text();
    // 3. Варианты уточнения уходят репликой.
    await ask('уточни');
    await page.click(s.log + ' .tk-choice:text("ВсОШ")');
    await has('Ответ про ВсОШ.');
    await idle();
    // 4. Обрыв связи: показанное остаётся, «Повторить» берёт готовый ответ по тому же ключу.
    await page.route('**/api/assistant/stream/', r => r.fulfill({ status: 200, contentType: 'text/event-stream; charset=utf-8',
      body: 'event: delta\ndata: {"text": "Успело прийти. "}\n\n' }), { times: 1 });
    await ask('обрыв');
    await has('Связь оборвалась');
    row.cut = await text();
    await page.click(s.log + ' button:text("Повторить")');
    await has('Ответ после обрыва.');
    await idle();
    row.final = await text();
  } catch (e) { row.fail = String((e && e.message) || e); row.log = await text().catch(() => ''); }
  await page.close();
}
await browser.close();
console.log('###STREAM-JSON###' + JSON.stringify(out));
