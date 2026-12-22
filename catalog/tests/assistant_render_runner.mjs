/* Ответы помощника на экране: окно, карточка, главная; из потока реплик и из истории (22.12.2026).

   Сервер настоящий, подменены только ответы модели: 30 текстов из data/assistant_answers.json
   приходят по адресам реплики и истории. Для каждого ответа считаем, что увидел бы ученик:
   остатки сырой разметки в видимом тексте, формулы, таблицы, ошибки KaTeX.
   Печатает `###RENDER-JSON###{...}`; решение — test_assistant_render_browser.py. */
import { readFileSync } from 'node:fs';
import { chromium } from 'playwright';

const { R_BASE: BASE, R_SESSION: SESSION, R_CARD: CARD, R_DATA: DATA } = process.env;
const answers = JSON.parse(readFileSync(DATA, 'utf-8'));
const THREAD = '11111111-1111-4111-8111-111111111111';
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36';

let browser;
try { browser = await chromium.launch(); } catch (e) { console.log('браузер не поднялся: ' + e.message); process.exit(3); }
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, userAgent: UA });
await ctx.addCookies([{ name: 'sessionid', value: SESSION, domain: new URL(BASE).hostname, path: '/' }]);

const json = (route, body) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
const quota = { day_left: 7, day_limit: 10, remaining_today: 7 };
let next = 0;
const answer = () => { const a = answers[next++ % answers.length];
  return { reply: a.text, mode: 'explain', actions: [], sources: [], notes: [], clarify: null, thread_id: THREAD, quota_state: quota, remaining: 7, delivery_status: 'new' }; };
await ctx.route('**/api/assistant/turn/', r => json(r, answer()));
await ctx.route('**/api/chat/', r => json(r, answer()));
let history = false;
await ctx.route('**/api/chat/history/**', r => json(r, { turns: history ? answers.map(a => ({ message: 'Вопрос ' + a.id, reply: a.text, mode: 'free', quote: '', thread: THREAD, actions: [], attachments: [] })) : [] }));
await ctx.route('**/api/assistant/threads/' + THREAD + '/', r => json(r, { id: THREAD, title: 'Старый разговор', turns: answers.map(a => ({ text: 'Вопрос ' + a.id, reply: a.text, mode: 'explain', envelope: {} })) }));

/* Что видно ученику в одном ответе. Формулы и код вычтены: сырой TeX внутри MathML законный. */
const look = (nodes) => nodes.map(n => {
  const c = n.cloneNode(true);
  const seen = { math: c.querySelectorAll('.katex').length, bad: c.querySelectorAll('.katex-error').length, tables: c.querySelectorAll('table').length,
    lists: c.querySelectorAll('ul,ol').length, quote: c.querySelectorAll('blockquote').length,
    links: Array.from(c.querySelectorAll('a')).map(a => a.getAttribute('href')), evil: c.querySelectorAll('img,script').length };
  c.querySelectorAll('.katex, code, pre').forEach(x => x.remove());
  c.querySelectorAll('br').forEach(b => b.replaceWith('\n'));
  c.querySelectorAll('p,li,tr,h1,h2,h3,h4,h5,h6,blockquote').forEach(b => b.append('\n'));
  seen.text = c.textContent;
  return seen;
});
const out = {};
async function surface(key, fn) {
  const page = await ctx.newPage();
  page.setDefaultTimeout(20000);
  const row = { errors: [] };
  page.on('pageerror', e => row.errors.push(e.message));
  page.on('dialog', d => { row.errors.push('dialog'); d.dismiss(); });
  try { row.answers = await fn(page); } catch (e) { row.fail = String((e && e.message) || e); }
  out[key] = row;
  await page.close();
}
async function talk(page, input, send, sel) {
  next = 0;
  for (let i = 0; i < answers.length; i++) {
    await page.fill(input, 'Вопрос ' + i);
    await page.click(send);
    await page.waitForFunction(([s, n]) => document.querySelectorAll(s).length === n, [sel, i + 1]);
  }
  return page.$$eval(sel, look);
}
const WIN = '.aw-m.bot:not(.wait) .body:not(:has(.tk-status))', HOME = '#asklog .msg.assistant:not(.wait)', AI = '#help-feed .ai-msg--ai:not(:has(.typing))';
await surface('window', async p => { await p.goto(BASE + '/assistant/', { waitUntil: 'load' }); return talk(p, '#aw-in', '#aw-send', WIN); });
await surface('window_history', async p => { await p.goto(BASE + '/assistant/?thread=' + THREAD, { waitUntil: 'load' });
  await p.waitForFunction(([s, n]) => document.querySelectorAll(s).length === n, [WIN, answers.length]); return p.$$eval(WIN, look); });
await surface('home', async p => { await p.goto(BASE + '/', { waitUntil: 'load' }); const seen = await talk(p, '#ask', '#askf [type=submit]', HOME);
  await p.reload({ waitUntil: 'load' }); await p.waitForSelector(HOME); out.home_history = { errors: [], answers: await p.$$eval(HOME, look) }; return seen; });
await surface('card', async p => { await p.goto(BASE + CARD, { waitUntil: 'load' });
  const step = await p.$('#help-ladder [data-step="ai"]'); if (step && await step.isVisible()) await step.click();
  return talk(p, '#ai-text', '#ai-send', AI); });
/* Поток: тот же рендерер получает текст растущими кусками. На каждом шаге нет сырой разметки,
   а блоки, которые уже дописаны, остаются теми же узлами (не мигают). */
await surface('stream', async p => { await p.goto(BASE + '/assistant/', { waitUntil: 'load' });
  return p.evaluate(([list, rawSrc]) => {
    const raw = new RegExp(rawSrc, 'm');
    return list.map(a => {
      const box = document.body.appendChild(document.createElement('div')), bad = []; let lost = 0, whole = null;
      for (let n = 1; n <= a.text.length; n++) {
        const before = Array.from(box.children).slice(0, -1);
        window.weco.md.render(box, a.text.slice(0, n), { streaming: true });
        lost += before.slice(0, -1).filter(x => !x.isConnected).length;
        const c = box.cloneNode(true);
        c.querySelectorAll('.katex, code, pre').forEach(x => x.remove());
        c.querySelectorAll('br').forEach(b => b.replaceWith('\n'));
        if (raw.test(c.textContent) || box.querySelector('.katex-error')) bad.push([n, c.textContent.slice(-60)]);
      }
      window.weco.md.render(box, a.text, {}); whole = box.innerHTML;
      const once = document.createElement('div'); window.weco.md.render(once, a.text, {});
      const same = once.innerHTML === whole; box.remove();
      return { id: a.id, bad: bad.slice(0, 3), lost, same };
    });
  }, [answers, process.env.R_RAW]); });
/* Копирование: кнопка отдаёт исходный Markdown, сноска ведёт на источник, лишняя убрана. */
await surface('cites', async p => { await p.goto(BASE + '/assistant/', { waitUntil: 'load' });
  return p.evaluate(() => { const box = document.createElement('div');
    window.weco.md.render(box, 'Ставка 16 % [1], прежняя [7].', { sources: [{ n: 1, title: 'ЦБ', url: 'https://cbr.ru/' }] });
    return { text: box.textContent, hrefs: Array.from(box.querySelectorAll('a')).map(a => a.href) }; }); });
history = true;
await surface('card_history', async p => { await p.goto(BASE + CARD, { waitUntil: 'load' });
  await p.waitForFunction(([s, n]) => document.querySelectorAll(s).length === n, [AI, answers.length]); return p.$$eval(AI, look); });
await browser.close();
console.log('###RENDER-JSON###' + JSON.stringify(out));
