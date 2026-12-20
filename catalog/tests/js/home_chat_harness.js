// Сторож чата главной (ревью 20.12.2026): блок «окно помощника» из static/home/home.js
// исполняется на крошечной подмене DOM и fetch, без браузера и сети. Печатает JSON итогов.
'use strict';
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a0 = src.indexOf('// ── окно помощника ──');
const a1 = src.indexOf('// ── рынок с налогом');
const block = src.slice(a0, a1);

class El {
  constructor(tag) { this.tagName = tag; this.children = []; this._t = ''; this.hidden = false;
    this.dataset = {}; this.ls = {}; this.value = ''; this.className = '';
    const cl = new Set(); this.classList = { add: c => cl.add(c), remove: c => cl.delete(c),
      contains: c => cl.has(c), toggle: c => (cl.has(c) ? cl.delete(c) : cl.add(c)) }; }
  get textContent() { return this._t + this.children.map(c => c.textContent).join(''); }
  set textContent(v) { this._t = String(v); this.children = []; }
  appendChild(c) { c.parent = this; this.children.push(c); return c; }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter(x => x !== this); }
  addEventListener(t, fn) { (this.ls[t] = this.ls[t] || []).push(fn); }
  fire(t) { (this.ls[t] || []).forEach(fn => fn({ preventDefault() {} })); }
  querySelector() { return null; }
  focus() { focused = this; }
  requestSubmit() { this.fire('submit'); }
  scrollIntoView() {}
}
let focused = null;
const els = { askf: new El('form'), ask: new El('textarea'), asklog: new El('div'), asknew: new El('button') };
els.askf.dataset.endpoint = '/assistant/turn/';
els.askf.dataset.who = '2';
// Разговор другого аккаунта в той же вкладке (выход и вход): не должен всплыть.
const store = { 'weco.ask.v1': JSON.stringify({ who: '1', thread: 'T-FOREIGN', ctx: 'C1',
  turns: [{ r: 'user', t: 'чужой вопрос' }] }) };
const reqs = [];
const g = {
  document: { getElementById: id => els[id], querySelectorAll: () => [],
    createElement: t => new El(t), createTextNode: t => { const e = new El('#text'); e._t = t; return e; } },
  fetch: (url, opts) => new Promise(resolve => reqs.push({ url, body: JSON.parse(opts.body), resolve })),
  sessionStorage: { getItem: k => store[k] || null, setItem: (k, v) => { store[k] = v; }, removeItem: k => { delete store[k]; } },
  location: { hash: '' }, window: {}, crypto: { randomUUID: () => 'u' + Math.random().toString(16).slice(2) },
};
new Function('document', 'fetch', 'sessionStorage', 'location', 'window', 'crypto', block)(
  g.document, g.fetch, g.sessionStorage, g.location, g.window, g.crypto);

const tick = () => new Promise(r => setTimeout(r, 0));
async function settle(n = 6) { for (let i = 0; i < n; i++) await tick(); }
function answer(req, d, ok = true) { req.resolve({ ok, json: () => Promise.resolve(d) }); }
function submit(text) { els.ask.value = text; els.askf.fire('submit'); }
function msgs() { return els.asklog.children.map(m => [m.className, m._t]); }
function turns() { return reqs.filter(r => r.url.endsWith('turn/')); }
function findBind(node) {
  for (const c of node.children) { if (c.tagName === 'button' && c._t === 'Разобрать здесь') return c;
    const x = findBind(c); if (x) return x; }
  return null;
}
function reset() { els.asknew.fire('click'); reqs.length = 0; }
const out = {};
out.foreign_restored = els.asklog.children.length;
out.foreign_kept = 'weco.ask.v1' in store;

(async () => {
  // TAB03–04: старый ответ после «Новый разговор» не попадает в ленту и не даёт ветку.
  submit('Что будет с налогом?');
  const r1 = turns()[0];
  els.asknew.fire('click');
  answer(r1, { reply: 'старый ответ', thread_id: 'T-OLD', delivery_status: 'new' });
  await settle();
  out.late_reply_msgs = msgs();
  submit('А что с ВВП?');
  out.next_thread = turns()[1].body.thread_id;
  answer(turns()[1], { reply: 'ok', thread_id: 'T-NEW', delivery_status: 'new' });
  await settle();
  reset();

  // Повтор in_progress после сброса не уходит.
  submit('Долгий вопрос');
  answer(turns()[0], { delivery_status: 'in_progress', retry_after: 0.01 });
  await settle();
  els.asknew.fire('click');
  await new Promise(r => setTimeout(r, 40));
  out.retry_after_reset = turns().length;
  out.retry_msgs = msgs();
  reset();

  // TAB05: вопрос ждёт привязку, два быстрых выбора — действует последний, вопрос ровно один.
  submit('Подбери задачу');
  answer(turns()[0], { reply: 'Вот две', thread_id: 'T1', delivery_status: 'new',
    actions: [{ label: 'Задача 1', href: '/catalog/problem/1/', problem_id: 1 }] });
  await settle();
  const btn = findBind(els.asklog);
  btn.fire('click');
  btn.fire('click');
  const ctxReqs = reqs.filter(r => r.url.endsWith('context/'));
  submit('С чего начать?');
  submit('С чего начать?');
  await settle();
  out.sent_before_bind = turns().length - 1;
  out.field_kept = els.ask.value;
  answer(ctxReqs[1], { context_token: 'TOKEN-B' });
  answer(ctxReqs[0], { context_token: 'TOKEN-A' });
  await settle();
  const after = turns().slice(1);
  out.after_bind = after.map(r => [r.body.text, r.body.context_token]);
  out.field_after = els.ask.value;
  reset();

  // Ошибка привязки: понятный повтор, текст в поле цел, вопрос не ушёл.
  submit('Подбери задачу');
  answer(turns()[0], { reply: 'Вот', thread_id: 'T2', delivery_status: 'new',
    actions: [{ label: 'Задача 2', href: '/catalog/problem/2/', problem_id: 2 }] });
  await settle();
  findBind(els.asklog).fire('click');
  submit('Мой ход: P = 40');
  answer(reqs.filter(r => r.url.endsWith('context/'))[0], { error: 'Задача недоступна.' }, false);
  await settle();
  out.err_turns = turns().length - 1;
  out.err_field = els.ask.value;
  out.err_last = msgs().slice(-1)[0];
  process.stdout.write(JSON.stringify(out));
})();
