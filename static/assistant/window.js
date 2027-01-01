/* Окно помощника /assistant/ (прототип Win.dc.html, 22.12.2026).
 *
 * Договор с сервером: реплика POST api/assistant/stream/ (поток, talk.js; у прежнего движка turn/)
 * {text, turn_uuid, thread_id, context_token, attachment_refs, reading, replaces, web}; история
 * GET threads/?q=&sort=, разговор GET threads/<id>/, правка POST threads/<id>/ {action};
 * привязка задачи POST context/ {problem_id}; страницы files/, files/<id>/delete/, files/link/;
 * оценка rate/ {turn_uuid, rating, comment}.
 *
 * Безопасность: всё от сервера и модели выводится узлами и textContent; ссылки действий только свои
 * (с одного «/»), источники только http(s).
 *
 * Поколение беседы gen: «Новый разговор» и открытие другого разговора его меняют, и всё начатое
 * раньше (ответ, привязка, загрузка, таймер) уже не трогает экран. Черновик, выбранные страницы и
 * задача живут вместе со своим разговором (drafts) и в другой не уезжают.
 */
(function () {
  'use strict';
  var cfg = JSON.parse(document.getElementById('aw-cfg').textContent);
  var API = cfg.api;
  var $ = function (id) { return document.getElementById(id); };
  var root = $('aw'), log = $('aw-log'), empty = $('aw-empty'), scroller = $('aw-scroll');
  var input = $('aw-in'), form = $('aw-form'), sendB = $('aw-send'), stopB = $('aw-stop');
  var list = $('aw-list'), listEmpty = $('aw-list-empty'), q = $('aw-q'), sortB = $('aw-sort');
  var titleEl = $('aw-title'), clip = $('aw-clip'), webB = $('aw-web');
  var narrow = window.matchMedia('(max-width:900px)');
  var tok = (document.querySelector('[name=csrfmiddlewaretoken]') || {}).value || '';
  var weco = window.weco;
  var PAGES_MAX = 10;

  var state = {thread: '', title: '', kind: '', ctx: '', task: null, gen: 0, busy: false, run: null, binding: null,
               files: [], loading: 0, sent: [], last: null, sort: 'recent', threads: [], quota: null};
  var drafts = {};

  function uid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function (c) {
      var r = Math.random() * 16 | 0; return (c === 'x' ? r : (r & 3 | 8)).toString(16);
    });
  }
  function req(url, opts) {
    opts = opts || {};
    var init = {method: opts.method || 'GET', credentials: 'same-origin', headers: {'X-CSRFToken': tok}};
    if (opts.json) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.json); }
    if (opts.form) init.body = opts.form;
    return fetch(url, init).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) { return {ok: r.ok, status: r.status, d: d}; });
    });
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function button(cls, text, fn) { var b = el('button', cls, text); b.type = 'button'; if (fn) b.addEventListener('click', fn); return b; }
  function icon(path) {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true');
    var p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    p.setAttribute('d', path); s.appendChild(p); return s;
  }
  var ICON = {
    pin: 'M9 4h6l-1 6 3 3H7l3-3zM12 13v7',
    more: 'M5 12h.01M12 12h.01M19 12h.01',
    edit: 'M4 20h4L19 9l-4-4L4 16z',
    copy: 'M8 8h12v12H8zM16 8V4H4v12h4',
    done: 'M5 12l5 5 9-10',
    retry: 'M20 12a8 8 0 1 1-2.4-5.7M20 4v5h-5',
    up: 'M7 11v9H4v-9zM7 11l4-7c1.5 0 2.5 1 2 3l-1 3h6a2 2 0 0 1 2 2.3l-1.2 6A2 2 0 0 1 16.8 20H7',
    down: 'M17 13V4h3v9zM17 13l-4 7c-1.5 0-2.5-1-2-3l1-3H6a2 2 0 0 1-2-2.3l1.2-6A2 2 0 0 1 7.2 4H17',
    left: 'M15 6l-6 6 6 6'
  };
  function own(href) { return typeof href === 'string' && /^\/(?!\/)/.test(href); }
  function math(node) { if (typeof window.renderMathIn === 'function') { try { window.renderMathIn(node); } catch (e) { /* формула останется текстом */ } } }
  function many(n, a, b, c) { var d = n % 10, h = n % 100; return n + ' ' + (d === 1 && h !== 11 ? a : d > 1 && d < 5 && (h < 12 || h > 14) ? b : c); }
  function setText(node, text) { node.textContent = text || ''; math(node); }

  // Лента едет вниз сама, только пока человек и так внизу: перечитывать выше не мешаем.
  var follow = true;
  scroller.addEventListener('scroll', function () { follow = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80; }, {passive: true});
  function down(force) { if (!empty.hidden) return; if (force) follow = true; if (follow) scroller.scrollTop = scroller.scrollHeight; }

  // ── Реплика ученика ─────────────────────────────────────────────────────
  // Кнопки прежнего ответа (варианты, «Верно») относятся к прошлому шагу: с новой репликой гаснут.
  function retire() {
    Array.prototype.forEach.call(log.querySelectorAll('.tk-choice'), function (b) { b.disabled = true; });
    Array.prototype.forEach.call(log.querySelectorAll('.rd-act,.aw-redo,.aw-mine'), function (b) { b.remove(); });
  }
  function userMsg(t) {
    empty.hidden = true; root.classList.add('has-log');
    retire();
    var m = el('div', 'aw-m user');
    if ((t.files || []).length) {
      var row = el('div', 'aw-pages');
      t.files.forEach(function (f, i) { row.appendChild(page(f, i + 1)); });
      m.appendChild(row);
    }
    var b = el('div', 'b');
    if (t.quote) b.appendChild(el('span', 'q', t.quote));
    var said = el('span', 't', t.text); b.appendChild(said); math(said);
    m.appendChild(b);
    log.appendChild(m); down(true);
    return m;
  }
  function page(f, n) {
    var a = el('a', 'aw-page'), im = el('img');
    if (own(f.url)) { a.href = f.url; a.target = '_blank'; im.src = f.url; }
    a.setAttribute('aria-label', 'Страница ' + n + ', открыть'); im.alt = ''; im.loading = 'lazy';
    a.appendChild(im); a.appendChild(el('span', 'n', String(n)));
    return a;
  }

  // ── Ответ помощника ─────────────────────────────────────────────────────
  var NOTE = {hint: 'намёк', explain: 'объяснение', solve: 'полный разбор', check: 'проверка по шагам',
              dispute: 'разбор возражения', theory: 'теория', lore: 'справка', source: 'по документу',
              web: 'по источникам', find: 'подборка из каталога', site: 'о сайте', olympiad: 'олимпиады'};
  function shell(note, cls) {
    empty.hidden = true; root.classList.add('has-log');
    var m = el('div', 'aw-m bot' + (cls ? ' ' + cls : '')), who = el('div', 'who');
    who.appendChild(el('i')); who.appendChild(el('span', '', 'Помощник'));
    var n = el('span', 'note', note || ''); who.appendChild(n);
    m.appendChild(who);
    var body = el('div', 'body'); m.appendChild(body);
    log.appendChild(m); down();
    return {m: m, body: body, note: n};
  }
  function noteOf(d) {
    var src = (d.sources || []).length;
    if (d.reading) return 'прочитал ' + (state.sent.length ? many(state.lastPages || 1, 'страницу', 'страницы', 'страниц') : 'страницу');
    if (src) return 'проверил ' + many(src, 'источник', 'источника', 'источников');
    if ((d.tasks || []).length) return NOTE.find;
    return NOTE[d.mode] || '';
  }
  function botMsg(d, live) {
    var kind = d.error_kind === 'limit' ? 'limit' : (d.error_kind ? 'err' : '');
    var b = shell(kind ? '' : noteOf(d), kind);
    // Прежний движок присылал задачи действиями: показываем их теми же карточками.
    var acts = (d.actions || []).filter(function (x) { return own(x.href); });
    var tasks = (d.tasks || []).concat(acts.filter(function (x) { return x.problem_id; }).map(function (x) {
      return {problem_id: x.problem_id, title: x.label, href: x.href};
    }));
    weco.talk.view(b.body, viewOpts()).done({reply: d.reply || '', tasks: tasks, choices: d.choices, reading: d.reading,
      notes: d.notes, sources: d.sources, stopped: d.stopped});
    acts = acts.filter(function (x) { return !x.problem_id; });
    if (acts.length) {
      var row = el('div', 'aw-row');
      acts.forEach(function (x) { var a = el('a', 'aw-chip', x.label || 'Открыть'); a.href = x.href; row.appendChild(a); });
      b.body.appendChild(row);
    }
    if (d.clarify) b.body.appendChild(el('p', 'aw-clar', typeof d.clarify === 'string' ? d.clarify : (d.clarify.text || '')));
    if (d.diagnostic) b.body.appendChild(el('div', 'aw-diag', 'Для сотрудника: ' + d.diagnostic));
    if (d.reply && !kind && d.turn_uuid) { b.m.appendChild(tools(d, live)); if (d.rating_text) b.m.appendChild(el('p', 'aw-said', 'Твой комментарий: ' + d.rating_text)); }
    down();
    return b;
  }
  function tool(label, path, fn, cls) {
    var b = button(cls || '', null, fn); b.setAttribute('aria-label', label); b.title = label; b.appendChild(icon(path));
    return b;
  }
  function tools(d) {
    var row = el('div', 'aw-tools');
    var copy = tool('Копировать ответ', ICON.copy, function () {
      if (!navigator.clipboard) return;
      navigator.clipboard.writeText(d.reply).then(function () {
        copy.replaceChild(icon(ICON.done), copy.firstChild);
        setTimeout(function () { copy.replaceChild(icon(ICON.copy), copy.firstChild); }, 1500);
      });
    });
    row.appendChild(copy);
    if (API.stream) {
      row.appendChild(tool('Ответить ещё раз', ICON.retry, function () { again(state.last && state.last.text); }, 'aw-redo'));
      var up, dn, now = d.rating || '';
      var rate = function (value) {
        now = now === value ? '' : value;
        up.setAttribute('aria-pressed', String(now === 'up')); dn.setAttribute('aria-pressed', String(now === 'down'));
        req(API.rate, {method: 'POST', json: {turn_uuid: d.turn_uuid, rating: now}}).catch(function () { /* оценка не важнее разговора */ });
        comment();
      };
      // Слова к оценке: форма под ответом, снял оценку — исчезает вместе с комментарием.
      var comment = function () {
        var box = row.parentNode, old = box.querySelector('.aw-say'), was = box.querySelector('.aw-said');
        if (old) old.remove();
        if (!now) { if (was) was.remove(); return; }
        var f = el('form', 'aw-say'), t = el('input'), ok = el('button', 'aw-chip', 'Отправить');
        t.type = 'text'; t.maxLength = 500; t.placeholder = now === 'up' ? 'Что понравилось?' : 'Что не так?'; t.setAttribute('aria-label', t.placeholder);
        ok.type = 'submit'; f.appendChild(t); f.appendChild(ok);
        f.addEventListener('submit', function (e) {
          e.preventDefault();
          var text = t.value.trim();
          if (!text) { f.remove(); return; }
          ok.disabled = true;
          req(API.rate, {method: 'POST', json: {turn_uuid: d.turn_uuid, rating: now, comment: text}}).then(function (x) {
            if (!x.ok) throw 0;
            if (was) was.remove();
            f.replaceWith(el('p', 'aw-said', 'Твой комментарий: ' + text));
          }).catch(function () { ok.disabled = false; ok.textContent = 'Не ушло, ещё раз'; });
        });
        row.after(f); t.focus({preventScroll: true});
      };
      up = tool('Полезно', ICON.up, function () { rate('up'); }); dn = tool('Не помогло', ICON.down, function () { rate('down'); });
      up.setAttribute('aria-pressed', String(now === 'up')); dn.setAttribute('aria-pressed', String(now === 'down'));
      row.appendChild(up); row.appendChild(dn);
    }
    if (d.mode === 'hint') row.appendChild(el('span', '', 'Это намёк. Полный разбор только по твоей просьбе.'));
    return row;
  }

  // Свою последнюю реплику можно изменить: ход создаётся заново, прежний сервер помечает заменённым.
  function mine(m) {
    if (!API.stream) return;
    var b = tool('Изменить вопрос', ICON.edit, function () { editMsg(m); }, 'aw-mine');
    m.insertBefore(b, m.lastChild);
  }
  function editMsg(m) {
    if (state.busy) return;
    var bubble = m.lastChild, pen = m.querySelector('.aw-mine');
    var f = el('form', 'aw-edit'), t = el('textarea'), row = el('div', 'aw-row');
    t.value = state.last.text; t.maxLength = input.maxLength; t.setAttribute('aria-label', 'Изменить вопрос');
    var ok = el('button', 'aw-dark', 'Отправить'); ok.type = 'submit';
    function close() { f.remove(); bubble.hidden = false; if (pen) pen.hidden = false; }
    row.appendChild(ok); row.appendChild(button('aw-chip', 'Отмена', close));
    f.appendChild(t); f.appendChild(row);
    f.addEventListener('submit', function (e) { e.preventDefault(); var v = t.value.trim(); if (v) again(v); });
    t.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
    bubble.hidden = true; if (pen) pen.hidden = true;
    m.appendChild(f); t.style.height = t.scrollHeight + 'px'; t.focus();
  }
  function again(text) {
    var was = state.last;
    if (!was || !text || state.busy) return;
    var users = log.querySelectorAll('.aw-m.user'), from = users[users.length - 1];
    while (from && from.nextSibling) from.nextSibling.remove();
    if (from) from.remove();
    ask({text: text, key: uid(), files: was.files, reading: was.reading, web: was.web, replaces: was.replaces || was.key});
  }

  // ── Остаток, задача, полка ──────────────────────────────────────────────
  function setQuota(qs) {
    var on = !!qs && qs.day_left != null;
    state.quota = on ? qs : null;
    $('aw-meter').hidden = !on;
    if (!on) { $('aw-quota').textContent = ''; showLimit(); return; }
    $('aw-meter-n').textContent = qs.day_left + ' из ' + qs.day_limit;
    $('aw-meter-i').style.width = (qs.day_limit ? Math.min(100, 100 * qs.day_left / qs.day_limit) : 0) + '%';
    $('aw-meter').classList.toggle('is-low', qs.day_left <= 1);
    $('aw-quota').textContent = 'Осталось запросов: ' + qs.day_left + ' из ' + qs.day_limit;
    showLimit();
  }
  function showLimit() {
    var out = !!state.quota && state.quota.day_left <= 0;
    $('aw-limit').hidden = !out; form.hidden = out;
    if (!out) return;
    toggleDrop(false);
    var n = state.quota.day_limit;
    $('aw-limit-t').textContent = n + ' из ' + many(n, 'вопроса', 'вопросов', 'вопросов') + ' на сегодня';
    $('aw-limit-go').textContent = state.task ? 'К подсказкам задачи' : 'В каталог';
    $('aw-limit-go').href = state.task ? withThread(state.task.url) : '/catalog/';
  }
  function withThread(href) { return state.thread ? href + (href.indexOf('?') < 0 ? '?' : '&') + 'thread=' + state.thread : href; }

  function setTask(t) {
    state.task = t || null;
    drawShelf(); showLimit();
  }
  function stars(n) {
    var s = el('span', 'tk-stars'); s.setAttribute('role', 'img'); s.setAttribute('aria-label', 'Сложность ' + n + ' из 5');
    s.appendChild(document.createTextNode('★★★★★'.slice(0, n))); s.appendChild(el('span', 'off', '☆☆☆☆☆'.slice(0, 5 - n)));
    return s;
  }
  function drawShelf() {
    var t = state.task, pages = state.sent.length;
    $('aw-shelf').hidden = !t && !pages;
    $('aw-strip').hidden = !t && !pages;
    $('aw-shelf-card').hidden = !t; $('aw-tchip').hidden = !t; $('aw-strip-t').hidden = !t;
    if (t) {
      var no = '№ ' + t.id;
      setText($('aw-shelf-k'), [no, t.source].filter(Boolean).join(', '));
      ['aw-shelf-t', 'aw-tchip-t', 'aw-strip-name'].forEach(function (id) { setText($(id), t.title); });
      $('aw-tchip-n').textContent = no; $('aw-strip-n').textContent = no;
      var s = $('aw-shelf-s'); s.textContent = t.topic ? t.topic + ' ' : '';
      if (t.difficulty >= 1 && t.difficulty <= 5) s.appendChild(stars(t.difficulty));
      setText($('aw-shelf-c'), t.intro); setText($('aw-cond-t'), t.intro);
      ['aw-shelf-go', 'aw-cond-go'].forEach(function (id) { $(id).href = withThread(t.url); });
    } else openCond(false);
    var more = $('aw-more-l'); more.textContent = '';
    ((t && t.more) || []).forEach(function (x) {
      if (!own(x.href)) return;
      var a = el('a', '', x.label + ' →'); a.href = x.href; more.appendChild(a);
    });
    $('aw-more').hidden = !more.childNodes.length;
    var mat = $('aw-mat-l'); mat.textContent = ''; $('aw-mat').hidden = !pages;
    state.sent.forEach(function (f, i) {
      var li = el('li'), a = page(f, i + 1); li.appendChild(a);
      li.appendChild(el('span', 't', f.name || 'Страница ' + (i + 1)));
      var x = button('aw-x', '×', function () { removePage(f); }); x.setAttribute('aria-label', 'Удалить ' + (f.name || 'страницу')); li.appendChild(x);
      mat.appendChild(li);
    });
    $('aw-strip-f').hidden = !pages;
    $('aw-strip-f').lastElementChild.textContent = many(pages, 'страница', 'страницы', 'страниц');
    drawTop(); drawFiles();
  }
  function openCond(on) { $('aw-cond').hidden = !on; $('aw-strip-t').setAttribute('aria-expanded', String(on)); }
  $('aw-strip-t').addEventListener('click', function () { openCond($('aw-cond').hidden); });

  var KIND = {work: 'Проверка работы', tasks: 'Подборка', olymp: 'Олимпиады', theory: 'Теория'};
  function drawTop() {
    var on = !!state.title;
    input.placeholder = root.classList.contains('has-log') ? (narrow.matches ? 'Спроси дальше' : 'Ответь или спроси дальше')
      : narrow.matches ? 'Твой вопрос' : 'Спроси о\u00a0задаче, теории или олимпиаде';
    grow();
    titleEl.textContent = state.title || 'Помощник';
    $('aw-pen').hidden = !on; root.classList.toggle('has-title', on);
    $('aw-subt').textContent = state.task ? 'по задаче № ' + state.task.id : on && KIND[state.kind] ? KIND[state.kind].toLowerCase() : '';
  }
  $('aw-pen').addEventListener('click', function () {
    var f = renameForm(state.title, function (v) { if (v) edit(state.thread, {action: 'rename', title: v}); done(); }), id = state.thread;
    function done() { f.remove(); if (id === state.thread) { titleEl.hidden = false; $('aw-pen').hidden = !state.title; } }
    titleEl.hidden = true; $('aw-pen').hidden = true;
    titleEl.parentNode.insertBefore(f, titleEl); f.firstChild.focus(); f.firstChild.select();
  });
  function renameForm(value, end) {
    var f = el('form', 'aw-ren'), i = el('input');
    i.value = value || ''; i.maxLength = 120; i.setAttribute('aria-label', 'Новое название разговора');
    var ok = el('button', 'aw-chip', 'Сохранить'); ok.type = 'submit';
    f.appendChild(i); f.appendChild(ok);
    f.addEventListener('submit', function (e) { e.preventDefault(); end(i.value.trim()); });
    i.addEventListener('keydown', function (e) { if (e.key === 'Escape') { e.stopPropagation(); end(''); } });
    return f;
  }

  // ── Смена разговора ─────────────────────────────────────────────────────
  function idle() { state.busy = false; sendB.hidden = false; stopB.hidden = true; }
  function leave() {
    if (state.thread || input.value.trim()) {
      drafts[state.thread] = {text: input.value, order: state.files.map(function (f) { return f.id; })};
    }
    state.gen++;
    if (state.run) state.run.abort();
    state.run = null; idle();
    var ren = $('aw-top').querySelector('.aw-ren'); if (ren) { ren.remove(); titleEl.hidden = false; }
    state.thread = ''; state.title = ''; state.kind = ''; state.ctx = ''; state.binding = null; state.last = null;
    state.files = []; state.loading = 0; state.sent = []; fileError(''); toggleDrop(false);
    if (webB) webB.setAttribute('aria-pressed', 'false');
    input.value = ''; grow();
    log.textContent = ''; follow = true;
    setTask(null);
  }
  function reset() {
    leave();
    empty.hidden = false; root.classList.remove('has-log'); drawTop();
    history.replaceState(null, '', location.pathname);
    markCurrent();
  }
  function restore(id) { var d = drafts[id]; if (d) { input.value = d.text; grow(); } return d; }

  function openThread(id) {
    leave();
    var g = state.gen;
    empty.hidden = true; root.classList.add('has-log');
    return req(API.threads + id + '/').then(function (x) {
      if (g !== state.gen) return;
      if (!x.ok) { reset(); botMsg({reply: 'Этот разговор не открылся: его удалили или он принадлежит другому аккаунту.', error_kind: 'missing'}); return; }
      var d = x.d, draft = restore(d.id), order = (draft && draft.order) || [];
      state.thread = d.id; state.title = d.title; state.kind = d.kind; state.ctx = d.context_token || '';
      state.sent = d.files || [];
      state.files = (d.unsent || []).slice().sort(function (a, b) {
        var i = order.indexOf(a.id), j = order.indexOf(b.id);
        return (i < 0 ? 99 : i) - (j < 0 ? 99 : j);
      });
      (d.turns || []).forEach(showTurn);
      setTask(d.task);
      history.replaceState(null, '', '?thread=' + d.id);
      markCurrent(); down(true); focusInput();
    }).catch(function () { if (g === state.gen) botMsg({reply: 'Нет связи с сервером. Проверь интернет и открой разговор ещё раз.', error_kind: 'net'}); });
  }
  function showTurn(t, i, all) {
    var env = t.envelope || {}, last = i === all.length - 1;
    state.lastPages = (t.files || []).length;
    var m = userMsg({text: t.text, quote: t.quote, files: t.files});
    if (last && t.turn_uuid) { state.last = {text: t.text, key: t.turn_uuid, files: t.files || []}; mine(m); }
    if (t.failed && !t.reply) {
      if (last && t.turn_uuid) failed('Ответ на этот вопрос не пришёл.', {text: t.text, key: t.turn_uuid, files: t.files || []});
      else botMsg({reply: 'Ответ на этот вопрос не пришёл.', error_kind: 'failed'});
      return;
    }
    botMsg({reply: t.reply, mode: t.mode, error_kind: t.failed ? 'failed' : '', turn_uuid: t.turn_uuid, rating: t.rating, rating_text: t.rating_text,
            actions: env.actions, sources: env.sources, clarify: env.clarify, diagnostic: env.diagnostic, tasks: env.tasks,
            choices: env.choices, reading: env.reading, notes: env.engine ? env.notes : []});
  }

  // ── История ─────────────────────────────────────────────────────────────
  var listTimer = 0, listN = 0;
  function loadList() {
    var word = q.value.trim(), n = ++listN;
    return req(API.threads + '?sort=' + state.sort + (word ? '&q=' + encodeURIComponent(word) : '')).then(function (x) {
      if (!x.ok || n !== listN) return;  // ответ на прошлый поиск пришёл позже нового
      state.threads = x.d.threads || [];
      if (x.d.quota) setQuota(x.d.quota);
      state.threads.forEach(function (t) { if (t.id === state.thread) { state.title = t.title; state.kind = t.kind; drawTop(); } });
      drawList();
      if (!word) drawLast();
    }).catch(function () { /* список вернётся при следующем обновлении */ });
  }
  function drawLast() {
    var t = state.threads.slice().sort(function (a, b) { return a.updated_at < b.updated_at ? 1 : -1; })[0], a = $('aw-last');
    a.hidden = !t;
    if (!t) return;
    a.href = '?thread=' + t.id; a.dataset.id = t.id; $('aw-last-t').textContent = t.title || 'Без названия';
  }
  $('aw-last').addEventListener('click', function (e) { e.preventDefault(); openThread(this.dataset.id); });
  function drawList() {
    list.textContent = '';
    listEmpty.hidden = state.threads.length > 0;
    listEmpty.textContent = q.value.trim() ? 'Ничего не нашлось.' : 'Разговоров пока нет.';
    state.threads.forEach(function (t) { list.appendChild(item(t)); });
    markCurrent();
  }
  function markCurrent() {
    Array.prototype.forEach.call(list.children, function (li) {
      var a = li.querySelector('a');
      if (a) { if (li.dataset.id === state.thread) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); }
    });
  }
  function subtitle(t) {
    if (t.problem_id) return 'Задача № ' + t.problem_id + (t.kind === 'work' ? ', фото' : '');
    if (KIND[t.kind]) return KIND[t.kind];
    var d = new Date(state.sort === 'created' ? t.created_at : t.updated_at);
    return isNaN(d) ? '' : d.toLocaleDateString('ru-RU', {day: 'numeric', month: 'long'});
  }
  function item(t) {
    var li = el('li', 'aw-it'); li.dataset.id = t.id;
    var a = el('a'); a.href = '?thread=' + t.id;
    a.appendChild(el('span', 't', t.title || 'Без названия'));
    a.appendChild(el('span', 's', subtitle(t)));
    a.addEventListener('click', function (e) { if (e.ctrlKey || e.metaKey) return; e.preventDefault(); openThread(t.id); closeSide(); });
    li.appendChild(a);
    if (t.pinned) { var pin = el('span', 'pin'); pin.appendChild(icon(ICON.pin)); pin.setAttribute('role', 'img'); pin.setAttribute('aria-label', 'Закреплён'); li.appendChild(pin); }
    var more = tool('Действия с разговором', ICON.more, function () { if (menu && menu.owner === more) closeMenu(); else showMenu(li, t, more); }, 'aw-more-b');
    more.setAttribute('aria-haspopup', 'menu'); more.setAttribute('aria-expanded', 'false');
    li.appendChild(more);
    return li;
  }
  // Меню: одно на экран. Закрывают Esc, щелчок мимо и выбор; стрелки ходят по пунктам.
  var menu = null;
  function openMenu(box, owner, remove) {
    closeMenu();
    menu = {box: box, owner: owner, remove: remove};
    box.hidden = false; owner.setAttribute('aria-expanded', 'true');
    box.querySelector('button,a').focus();
  }
  function closeMenu(back) {
    if (!menu) return;
    var m = menu; menu = null;
    m.owner.setAttribute('aria-expanded', 'false');
    if (m.remove) m.box.remove(); else m.box.hidden = true;
    if (back) m.owner.focus();
  }
  document.addEventListener('click', function (e) { if (menu && !menu.box.contains(e.target) && !menu.owner.contains(e.target)) closeMenu(); });
  document.addEventListener('keydown', function (e) {
    if (!menu || !/^(Escape|ArrowDown|ArrowUp)$/.test(e.key)) return;
    e.preventDefault(); e.stopPropagation();
    if (e.key === 'Escape') { closeMenu(true); return; }
    var all = Array.prototype.slice.call(menu.box.querySelectorAll('button,a')), i = all.indexOf(document.activeElement);
    all[(i + (e.key === 'ArrowDown' ? 1 : all.length - 1)) % all.length].focus();
  }, true);
  function showMenu(li, t, owner) {
    var box = el('div', 'aw-menu'); box.setAttribute('role', 'menu');
    function add(node) { node.setAttribute('role', 'menuitem'); box.appendChild(node); }
    add(button('', t.pinned ? 'Открепить' : 'Закрепить', function () { closeMenu(); edit(t.id, {action: t.pinned ? 'unpin' : 'pin'}); }));
    add(button('', 'Переименовать', function () {
      closeMenu(); li.textContent = '';
      var f = renameForm(t.title, function (v) { if (v && v !== t.title) edit(t.id, {action: 'rename', title: v}); else drawList(); });
      li.appendChild(f); f.firstChild.focus(); f.firstChild.select();
    }));
    if (t.problem_title) { var a = el('a', '', 'Открыть задачу № ' + t.problem_id); a.href = '/catalog/problem/' + t.problem_id + '/?thread=' + t.id; add(a); }
    box.appendChild(el('hr'));
    add(button('del', 'Удалить', function () {
      closeMenu(); li.textContent = '';
      var ask1 = el('div', 'aw-del'); ask1.appendChild(el('span', '', 'Удалить разговор?'));
      ask1.appendChild(button('yes', 'Удалить', function () { edit(t.id, {action: 'delete'}); }));
      var no = button('', 'Отмена', drawList); ask1.appendChild(no); li.appendChild(ask1); no.focus();
    }));
    li.appendChild(box); openMenu(box, owner, true);
    // У нижних строк списка меню не помещается вниз: раскрываем вверх.
    if (box.getBoundingClientRect().bottom > $('aw-side').getBoundingClientRect().bottom - 8) box.classList.add('up');
  }
  function edit(id, body) {
    return req(API.threads + id + '/', {method: 'POST', json: body}).then(function (x) {
      if (!x.ok) { drawList(); return; }
      if (body.action === 'delete') { if (id === state.thread) reset(); delete drafts[id]; }
      if (body.action === 'rename' && id === state.thread) { state.title = x.d.thread.title; drawTop(); }
      loadList();
    }).catch(drawList);
  }
  sortB.addEventListener('click', function () { if (menu && menu.owner === sortB) closeMenu(); else openMenu($('aw-sort-menu'), sortB); });
  Array.prototype.forEach.call($('aw-sort-menu').querySelectorAll('[data-sort]'), function (b) {
    b.addEventListener('click', function () {
      state.sort = b.dataset.sort;
      Array.prototype.forEach.call($('aw-sort-menu').querySelectorAll('[data-sort]'), function (x) { x.setAttribute('aria-checked', String(x === b)); });
      $('aw-sort-l').textContent = state.sort === 'recent' ? 'Недавние' : 'Новые';
      closeMenu(true); loadList();
    });
  });

  // ── Привязка к задаче ───────────────────────────────────────────────────
  // Пока сервер не подтвердил задачу, реплика ждёт его ответа, а не пропадает (submit ниже).
  function bind(id) {
    var g = state.gen, before = {task: state.task, ctx: state.ctx};
    var p = req(API.context, {method: 'POST', json: {problem_id: id}}).then(function (x) {
      if (!x.ok || !x.d.context_token) throw new Error(x.d.error || '');
      return x.d;
    }).then(function (d) {
      if (g !== state.gen || state.binding !== p) return false;
      state.binding = null; state.ctx = d.context_token; setTask(d.task); return true;
    }, function (e) {
      if (g !== state.gen || state.binding !== p) return false;
      state.binding = null; state.ctx = before.ctx; setTask(before.task);
      fileError(e.message && !/fetch/i.test(e.message) ? e.message : 'Задача не прикрепилась: нет связи. Выбери её ещё раз.');
      return false;
    });
    state.binding = p;
    return p;
  }
  function unbind() { state.binding = null; state.ctx = ''; setTask(null); input.focus(); }

  var dlg = $('aw-dlg'), dq = $('aw-dlg-q'), found = $('aw-found'), dn = $('aw-dlg-n'), dTimer = 0, dN = 0;
  function pickTask() { closeSide(); found.textContent = ''; dq.value = ''; dn.textContent = ''; dlg.showModal(); dq.focus(); }
  dq.addEventListener('input', function () {
    clearTimeout(dTimer);
    dTimer = setTimeout(function () {
      var word = dq.value.trim(), n = ++dN;
      if (!word) { found.textContent = ''; dn.textContent = ''; return; }
      dn.textContent = 'Ищу';
      req(API.search + '?q=' + encodeURIComponent(word)).then(function (x) {
        if (n !== dN) return;
        var rows = x.d.results || [];
        found.textContent = ''; dn.textContent = !x.ok ? 'Поиск не ответил. Попробуй ещё раз.' : rows.length ? '' : 'Ничего не нашлось.';
        rows.forEach(function (r) {
          var li = el('li'), b = button('', null, function () { dlg.close(); bind(r.id); input.focus(); });
          b.appendChild(el('span', 'k', '№ ' + r.id + (r.topics && r.topics[0] ? ', ' + r.topics[0] : '')));
          b.appendChild(el('span', 't', r.title)); b.appendChild(el('span', 's', r.snippet));
          li.appendChild(b); found.appendChild(li); math(b);
        });
      }).catch(function () { if (n === dN) dn.textContent = 'Нет связи. Попробуй ещё раз.'; });
    }, 250);
  });
  $('aw-dlg-x').addEventListener('click', function () { dlg.close(); });
  dlg.addEventListener('click', function (e) { if (e.target === dlg) dlg.close(); });
  Array.prototype.forEach.call(document.querySelectorAll('[data-pick]'), function (b) { b.addEventListener('click', pickTask); });
  Array.prototype.forEach.call(document.querySelectorAll('[data-unbind]'), function (b) { b.addEventListener('click', unbind); });

  // Память помощника: список заметок об ученике, стереть одну или все (ADR 0185).
  var mem = $('aw-mem');
  if (mem) {
    var memL = $('aw-mem-l'), memN = $('aw-mem-n'), memAll = $('aw-mem-all');
    var drawMem = function (rows) {
      memL.textContent = ''; memAll.hidden = rows.length < 2;
      memN.textContent = rows.length ? '' : 'Пока ничего. Расскажи в разговоре, в каком ты классе и к чему готовишься.';
      rows.forEach(function (r) {
        var li = el('li'), t = el('span', 't', r.note), x = button('aw-link', 'Стереть', function () { wipe({id: r.id}); });
        x.setAttribute('aria-label', 'Стереть: ' + r.note);
        t.appendChild(el('span', 's', r.since)); li.appendChild(t); li.appendChild(x); memL.appendChild(li);
      });
    };
    var memCall = function (opts) {
      return req(API.memory, opts).then(function (x) {
        if (x.ok) drawMem(x.d.notes || []); else memN.textContent = 'Не получилось. Попробуй ещё раз.';
      }).catch(function () { memN.textContent = 'Нет связи. Попробуй ещё раз.'; });
    };
    var wipe = function (what) { memCall({method: 'POST', json: what}).then(function () { $('aw-mem-x').focus(); }); };
    $('aw-mem-b').addEventListener('click', function () {
      closeSide(); memL.textContent = ''; memAll.hidden = true; memN.textContent = 'Загружаю'; mem.showModal(); memCall();
    });
    $('aw-mem-x').addEventListener('click', function () { mem.close(); });
    memAll.addEventListener('click', function () { wipe({all: true}); });
    mem.addEventListener('click', function (e) { if (e.target === mem) mem.close(); });
  }

  // ── Реплика ─────────────────────────────────────────────────────────────
  function viewOpts() {
    return {
      link: withThread,
      pick: function (text) { if (state.busy) return false; ask({text: text, key: uid(), files: []}); },
      read: function (text, fixed) {
        if (state.busy) return false;
        ask({text: fixed ? 'Исправил, теперь ищи ошибку' : 'Верно, ищи ошибку', key: uid(), files: [], reading: text});
      },
      moved: down
    };
  }
  // t: {text, key, files, reading, web, replaces, shown}. Реплика и ключ не меняются при «Повторить».
  function ask(t) {
    var g = state.gen;
    if (!state.thread) state.thread = uid();
    if (!t.shown) {
      state.lastPages = t.files.length;
      var m = userMsg({text: t.text, files: t.files}); t.shown = true;
      state.last = t; mine(m);
    } else retire();
    var b = shell(''), live = weco.talk.view(b.body, viewOpts());
    b.m.classList.add('live');
    state.busy = true; sendB.hidden = true; stopB.hidden = false;
    var from = Date.now(), clock = setInterval(function () {
      var s = Math.round((Date.now() - from) / 1000);
      if (s >= 20) b.note.textContent = 'отвечает дольше обычного, ' + s + ' с';
    }, 1000);
    function end() { clearInterval(clock); }
    Promise.resolve(state.binding).then(function (ok) {
      if (g !== state.gen) { end(); return; }
      if (ok === false) {  // задача так и не прикрепилась: вопрос возвращаем в поле, а не теряем
        end(); idle(); b.m.remove(); state.last = null;
        var users = log.querySelectorAll('.aw-m.user'); if (users.length) users[users.length - 1].remove();
        if (!log.childNodes.length) { empty.hidden = false; root.classList.remove('has-log'); }
        if (!input.value.trim()) { input.value = t.text; grow(); }
        state.files = t.files.concat(state.files); drawFiles();
        return;
      }
      var run = state.run = weco.talk.run({
        url: API.stream || API.turn, stopUrl: API.stop, token: tok, view: live,
        body: {text: t.text, message: t.text, turn_uuid: t.key, thread_id: state.thread, context_token: state.ctx,
               explicit_action: '', attachment_refs: t.files.map(function (f) { return f.id; }),
               reading: t.reading || '', replaces: t.replaces || '', web: !!t.web}});
      run.done.then(function (x) {
        end();
        if (g !== state.gen) return;
        state.run = null; idle(); b.m.remove();
        if (x.d.quota_state) setQuota(x.d.quota_state);
        if (x.ok && (x.d.reply || x.d.stopped)) {
          if (x.d.error_kind && x.d.error_kind !== 'limit') { t.key = uid(); failed(x.d.reply, t); return; }
          x.d.turn_uuid = x.d.turn_uuid || t.key; t.replaces = '';
          if (x.d.thread_id) state.thread = x.d.thread_id;
          state.sent = state.sent.concat(t.files.filter(function (f) { return !state.sent.some(function (y) { return y.id === f.id; }); }));
          botMsg(x.d);
          history.replaceState(null, '', '?thread=' + state.thread);
          drawShelf(); loadList();
        } else {
          // Этот ход закончился отказом: прежний ключ вернул бы тот же отказ. При обрыве связи ключ прежний.
          if (x.d.delivery_status === 'failed') t.key = uid();
          failed(x.d.message || x.d.error || (x.status === 403 ? 'Нужно согласие на работу с ИИ или вход в аккаунт. Обнови страницу.' : 'Помощник сейчас не ответил.'), t);
        }
        focusInput();
      }).catch(function () {
        end();
        if (g !== state.gen) return;
        state.run = null; idle();
        if (live.cut()) b.m.classList.remove('live'); else b.m.remove();
        failed('Вопрос сохранён, повтор не тратит новый запрос.', t, 'Связь оборвалась');
      });
    });
  }
  function failed(text, t, head) {
    var m = shell('').m, box = el('div', 'aw-fail'), say = el('div');
    box.setAttribute('role', 'alert');
    say.appendChild(el('b', '', head || 'Ответ не пришёл')); say.appendChild(el('span', '', text));
    box.appendChild(say);
    box.appendChild(button('aw-dark', 'Повторить', function () { if (state.busy) return; m.remove(); t.shown = true; ask(t); }));
    m.replaceChild(box, m.lastChild); m.classList.add('fail'); down();
  }

  // ── Страницы решения ────────────────────────────────────────────────────
  function fileError(text) { $('aw-ferr').textContent = text; $('aw-ferr').hidden = !text; chips(); }
  function chips() { $('aw-chips').hidden = $('aw-tchip').hidden && !state.files.length && !state.loading && $('aw-ferr').hidden; }
  function drawFiles() {
    var ol = $('aw-files'); ol.textContent = '';
    state.files.forEach(function (f, i) {
      var li = el('li', 'aw-fchip'); li.appendChild(page(f, i + 1));
      var t = el('span', 't'); t.appendChild(el('b', '', f.name || 'Страница ' + (i + 1))); t.appendChild(el('span', '', 'страница ' + (i + 1))); li.appendChild(t);
      if (i) li.appendChild(tool('Поставить страницу ' + (i + 1) + ' раньше', ICON.left, function () {
        state.files.splice(i - 1, 0, state.files.splice(i, 1)[0]); drawFiles();
        var b = ol.children[i - 1].querySelector('button'); if (b) b.focus();
      }, 'aw-x'));
      var x = button('aw-x', '×', function () { removePage(f); }); x.setAttribute('aria-label', 'Убрать страницу ' + (i + 1)); li.appendChild(x);
      ol.appendChild(li);
    });
    if (state.loading) ol.appendChild(el('li', 'aw-fchip is-load', 'Загружаю'));
    chips();
  }
  // Сервер отдаёт все неотправленные страницы разговора: новые встают в конец, порядок ученика цел.
  function merge(rows) {
    var by = {}; rows.forEach(function (f) { by[f.id] = f; });
    var fresh = rows.filter(function (f) { return !state.files.some(function (y) { return y.id === f.id; }); });
    var kept = state.files.filter(function (f) { return by[f.id] || state.sent.some(function (y) { return y.id === f.id; }); });
    state.files = kept.concat(fresh); drawFiles();
    return fresh.length;
  }
  function upload(picked) {
    picked = Array.prototype.slice.call(picked || []);
    if (!API.files || !picked.length || form.hidden) return;
    if (picked.length + state.files.length > PAGES_MAX) { fileError('За раз можно до 10 страниц.'); return; }
    if (!state.thread) state.thread = uid();
    var g = state.gen, fd = new FormData();
    fd.append('thread_id', state.thread);
    picked.forEach(function (f) { fd.append('file', f); });
    fileError(''); state.loading++; drawFiles(); toggleDrop(false);
    req(API.files, {method: 'POST', form: fd}).then(function (x) {
      if (g !== state.gen) return;
      state.loading--;
      if (x.ok) merge(x.d.files || []); else { drawFiles(); fileError(x.d.error || (x.status === 413 ? 'Файл слишком большой.' : 'Файл не загрузился. Попробуй ещё раз.')); }
      focusInput();
    }).catch(function () { if (g !== state.gen) return; state.loading--; drawFiles(); fileError('Нет связи, файл не загрузился. Попробуй ещё раз.'); });
  }
  function removePage(f) {
    var g = state.gen, not = function (x) { return x.id !== f.id; };
    req(API.files + f.id + '/delete/', {method: 'POST', json: {}}).then(function (x) {
      if (g !== state.gen) return;
      if (!x.ok && x.status !== 404) { fileError('Страница не удалилась. Попробуй ещё раз.'); return; }
      state.files = state.files.filter(not); state.sent = state.sent.filter(not);
      if (state.last) state.last.files = state.last.files.filter(not);
      drawShelf();
    }).catch(function () { if (g === state.gen) fileError('Нет связи, страница не удалилась.'); });
  }

  var poll = 0;
  function toggleDrop(on) {
    var box = $('aw-drop');
    if (box.hidden === !on) return;
    box.hidden = !on;
    if (clip) clip.setAttribute('aria-expanded', String(!!on));
    clearInterval(poll);
    if (!on) { var qr = $('aw-qr'); while (qr.children.length > 1) qr.lastChild.remove(); $('aw-qr-b').hidden = false; }
  }
  function phone() {
    if (!state.thread) state.thread = uid();
    var g = state.gen, box = $('aw-qr');
    $('aw-qr-b').hidden = true;
    req(API.link, {method: 'POST', json: {thread_id: state.thread}}).then(function (x) {
      if (g !== state.gen || $('aw-drop').hidden) return;
      if (!x.ok) { $('aw-qr-b').hidden = false; fileError(x.d.error || 'Код не получился. Попробуй ещё раз.'); return; }
      // Код рисует наш сервер (qr.svg), но в страницу он попадает картинкой, а не разметкой.
      var im = el('img'); im.alt = 'QR-код страницы для съёмки'; im.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(x.d.qr);
      box.appendChild(im); box.appendChild(el('span', '', 'Наведи камеру телефона. Код действует 10 минут, один раз.'));
      var until = Date.now() + x.d.seconds * 1000;
      clearInterval(poll);
      poll = setInterval(function () {
        if (g !== state.gen || Date.now() > until) { clearInterval(poll); if (g === state.gen) toggleDrop(false); return; }
        req(API.files + '?thread_id=' + state.thread).then(function (y) {
          if (g === state.gen && y.ok && merge(y.d.files || [])) { toggleDrop(false); focusInput(); }
        }).catch(function () { /* спросим ещё раз через три секунды */ });
      }, 3000);
    }).catch(function () { if (g === state.gen) { $('aw-qr-b').hidden = false; fileError('Нет связи. Попробуй ещё раз.'); } });
  }
  if (clip) {
    var fileIn = $('aw-file'), drag = 0;
    // На телефоне камера и так под рукой: сразу системный выбор, без панели и кода.
    clip.addEventListener('click', function () { if (narrow.matches) fileIn.click(); else toggleDrop($('aw-drop').hidden); });
    $('aw-drop-a').addEventListener('click', function () { fileIn.click(); });
    $('aw-drop-x').addEventListener('click', function () { toggleDrop(false); clip.focus(); });
    $('aw-qr-b').addEventListener('click', phone);
    fileIn.addEventListener('change', function () { upload(this.files); this.value = ''; });
    var center = $('aw-center'), hasFiles = function (e) { return e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types, 'Files') >= 0; };
    center.addEventListener('dragenter', function (e) { if (!hasFiles(e) || form.hidden) return; e.preventDefault(); drag++; toggleDrop(true); $('aw-drop').classList.add('is-over'); });
    center.addEventListener('dragover', function (e) { if (hasFiles(e)) e.preventDefault(); });
    center.addEventListener('dragleave', function (e) { if (hasFiles(e) && --drag <= 0) { drag = 0; $('aw-drop').classList.remove('is-over'); toggleDrop(false); } });
    center.addEventListener('drop', function (e) { if (!hasFiles(e)) return; e.preventDefault(); drag = 0; $('aw-drop').classList.remove('is-over'); toggleDrop(false); upload(e.dataTransfer.files); });
    input.addEventListener('paste', function (e) {
      var got = (e.clipboardData && e.clipboardData.files) || [];
      if (got.length) { e.preventDefault(); upload(got); }
    });
  }

  // ── Поле ввода ──────────────────────────────────────────────────────────
  function grow() { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 200) + 'px'; }
  // На телефоне фокус открывает клавиатуру поверх ответа: ставим его только там, где есть мышь.
  function focusInput() { if (window.matchMedia('(pointer:fine)').matches && !dlg.open) input.focus(); }
  function submit() {
    if (state.busy || form.hidden) return;
    if (state.loading) { fileError('Страницы ещё загружаются. Отправь через пару секунд.'); return; }
    var text = input.value.trim(), files = state.files;
    if (!text && files.length) text = 'Посмотри моё решение и найди первую ошибку';
    if (!text) return;
    input.value = ''; grow(); state.files = []; fileError(''); toggleDrop(false); drawFiles();
    ask({text: text, key: uid(), files: files, web: !!webB && webB.getAttribute('aria-pressed') === 'true'});
  }
  form.addEventListener('submit', function (e) { e.preventDefault(); submit(); });
  input.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); } });
  input.addEventListener('input', grow);
  if (webB) webB.addEventListener('click', function () { webB.setAttribute('aria-pressed', String(webB.getAttribute('aria-pressed') !== 'true')); });
  stopB.addEventListener('click', function () { if (state.run) state.run.stop(); });
  document.querySelectorAll('.aw-q').forEach(function (b) { b.addEventListener('click', function () { if (state.busy) return; input.value = b.dataset.q; submit(); }); });
  $('aw-new').addEventListener('click', function () { reset(); closeSide(); restore(''); input.focus(); });
  $('aw-top-new').addEventListener('click', function () { reset(); restore(''); input.focus(); });
  q.addEventListener('input', function () { clearTimeout(listTimer); listTimer = setTimeout(loadList, 250); });

  // Планшет и телефон: история шторкой; пока закрыта, с клавиатуры в неё не попасть.
  var burger = $('aw-burger'), side = $('aw-side');
  function sideState() { side.inert = narrow.matches && root.dataset.side !== 'open'; }
  function closeSide() {
    if (root.dataset.side !== 'open') return;
    root.dataset.side = 'closed'; burger.setAttribute('aria-expanded', 'false'); $('aw-scrim').hidden = true; sideState(); burger.focus();
  }
  burger.addEventListener('click', function () {
    root.dataset.side = 'open'; burger.setAttribute('aria-expanded', 'true'); $('aw-scrim').hidden = false; sideState(); $('aw-new').focus();
  });
  $('aw-scrim').addEventListener('click', closeSide);
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeSide(); });
  narrow.addEventListener('change', function () { sideState(); drawTop(); }); sideState();

  // Клавиатура телефона сжимает видимую часть, а не страницу: окно держим ровно по ней.
  var vv = window.visualViewport;
  function fit() {
    if (!vv || !narrow.matches) { root.style.height = ''; return; }
    var top = root.getBoundingClientRect().top + window.scrollY;
    // Клавиатуры нет — высоту держит CSS (он знает и про плашку cookie).
    root.style.height = vv.scale > 1.05 || window.innerHeight - vv.height < 80 ? '' : Math.round(vv.height - top) + 'px';
    if (vv.scale <= 1.05 && window.scrollY) window.scrollTo(0, 0);
    down();
  }
  if (vv) { vv.addEventListener('resize', fit); narrow.addEventListener('change', fit); fit(); }

  // ── Старт ───────────────────────────────────────────────────────────────
  setQuota(cfg.quota);
  loadList();
  function startTask() { if (cfg.problem && !state.ctx) bind(cfg.problem.id); }
  if (cfg.thread) openThread(cfg.thread).then(startTask);
  else { setTask(cfg.problem); startTask(); }
  focusInput();
})();
