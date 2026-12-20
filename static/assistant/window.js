/* Окно помощника /assistant/ (макет А, 20.12.2026).
 *
 * Договор с сервером: реплика POST api/assistant/turn/ {text, turn_uuid, thread_id, context_token,
 * explicit_action}; история GET api/assistant/threads/?q=&sort=, разговор GET .../threads/<id>/,
 * правка POST .../threads/<id>/ {action: rename|pin|unpin|delete}; привязка задачи
 * POST api/assistant/context/ {problem_id}; фото строки: fragment/read (форма) и fragment/check.
 *
 * Безопасность: всё, что пришло от сервера или модели, выводится ТЕКСТОМ (textContent), разметка
 * не исполняется; формулы рисует общий renderMathIn (KaTeX, trust: false). Ссылки действий только
 * свои (начинаются с одного «/»), источники только http(s) и открываются с rel="noopener nofollow".
 *
 * Поколение беседы gen: «Новый разговор», открытие другого разговора и «Остановить» его меняют,
 * и всё, что начато раньше (ответ, повтор in_progress, таймер), уже не трогает ленту и привязку.
 */
(function () {
  'use strict';
  var cfg = JSON.parse(document.getElementById('aw-cfg').textContent);
  var API = cfg.api;
  var $ = function (id) { return document.getElementById(id); };
  var root = $('aw'), log = $('aw-log'), empty = $('aw-empty'), scroller = $('aw-scroll');
  var input = $('aw-in'), form = $('aw-form'), sendB = $('aw-send'), stopB = $('aw-stop');
  var list = $('aw-list'), listEmpty = $('aw-list-empty'), q = $('aw-q'), sortB = $('aw-sort');
  var shelf = $('aw-shelf'), quotaEl = $('aw-quota'), titleEl = $('aw-title');
  var tok = (document.querySelector('[name=csrfmiddlewaretoken]') || {}).value || '';

  var state = {thread: '', ctx: '', problem: null, gen: 0, busy: false, ctrl: null, timer: 0,
               img: null, sort: 'recent', threads: []};

  function uid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function (c) {
      var r = Math.random() * 16 | 0; return (c === 'x' ? r : (r & 3 | 8)).toString(16);
    });
  }
  function req(url, opts) {
    opts = opts || {};
    var init = {method: opts.method || 'GET', credentials: 'same-origin', headers: {'X-CSRFToken': tok},
                signal: opts.signal};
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
  function icon(path) {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true');
    var p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    p.setAttribute('d', path); s.appendChild(p); return s;
  }
  var ICON = {
    pin: 'M9 4h6l-1 6 3 3H7l3-3zM12 13v7',
    edit: 'M4 20h4L19 9l-4-4L4 16zM14 6l4 4',
    del: 'M5 7h14M10 7V5h4v2M7 7l1 13h8l1-13',
    copy: 'M9 9h10v10H9zM5 15V5h10',
    retry: 'M4 12a8 8 0 1 0 2.3-5.6M4 4v4h4'
  };
  function own(href) { return typeof href === 'string' && /^\/(?!\/)/.test(href); }
  function web(url) { return typeof url === 'string' && /^https?:\/\//.test(url); }
  function math(node) { if (typeof window.renderMathIn === 'function') { try { window.renderMathIn(node); } catch (e) { /* формула останется текстом */ } } }
  function down() { scroller.scrollTop = scroller.scrollHeight; }
  function showLog() { empty.hidden = true; }

  // Текст ответа: абзацы по пустой строке, строки «- …» списком, остальное как есть.
  function paint(node, text) {
    String(text || '').split(/\n{2,}/).forEach(function (block) {
      var lines = block.split('\n');
      if (lines.every(function (l) { return /^\s*([-•*]|\d+[.)])\s+/.test(l); })) {
        var ul = el('ul');
        lines.forEach(function (l) { ul.appendChild(el('li', '', l.replace(/^\s*([-•*]|\d+[.)])\s+/, ''))); });
        node.appendChild(ul);
        return;
      }
      var p = el('p');
      lines.forEach(function (l, i) { if (i) p.appendChild(document.createElement('br')); p.appendChild(document.createTextNode(l)); });
      node.appendChild(p);
    });
    math(node);
  }

  function userMsg(text, quote, img) {
    showLog();
    var m = el('div', 'aw-m user');
    if (quote) m.appendChild(el('span', 'q', quote));
    if (img) { var im = el('img'); im.src = img; im.alt = 'Фрагмент решения'; im.style.maxWidth = '200px'; im.style.borderRadius = '8px'; im.style.display = 'block'; im.style.marginBottom = '6px'; m.appendChild(im); }
    m.appendChild(document.createTextNode(text));
    log.appendChild(m); down(); return m;
  }
  function botShell(note, cls) {
    showLog();
    var m = el('div', 'aw-m bot' + (cls ? ' ' + cls : ''));
    var who = el('div', 'who'); who.appendChild(el('i')); who.appendChild(document.createTextNode('Помощник'));
    if (note) who.appendChild(el('span', '', note));
    m.appendChild(who);
    var body = el('div', 'body'); m.appendChild(body);
    log.appendChild(m); down();
    return {m: m, body: body};
  }
  var MODE_NOTE = {hint: 'намёк', explain: 'объяснение', solve: 'полный разбор', check: 'проверка',
                   dispute: 'разбор возражения', theory: 'теория', lore: 'справка', source: 'по документу',
                   web: 'по источникам', find: 'подборка из каталога', site: 'о сайте', olympiad: 'олимпиады'};

  function botMsg(d) {
    var kind = d.error_kind === 'limit' ? 'limit' : (d.error_kind ? 'err' : '');
    var srcs = (d.sources || []).filter(function (s) { return web(s.url); });
    var note = MODE_NOTE[d.mode] || '';
    if (srcs.length && (d.mode === 'web' || d.mode === 'source')) note = 'проверил ' + srcs.length + ' ' + (srcs.length === 1 ? 'источник' : srcs.length < 5 ? 'источника' : 'источников');
    var b = botShell(note, kind);
    paint(b.body, d.reply || '');
    var acts = (d.actions || []).filter(function (x) { return own(x.href) || x.problem_id; });
    if (acts.length) {
      var wrap = el('div');
      acts.forEach(function (x, i) {
        var row = el('div', 'aw-task');
        row.appendChild(el('span', 'n', String(i + 1)));
        row.appendChild(el('span', 't', x.label || 'Задача'));
        var bs = el('span', 'b');
        if (own(x.href)) {
          var a = el('a', 'aw-chip go', x.problem_id ? 'Решать' : 'Открыть');
          a.href = x.href;
          a.addEventListener('click', function () { if (state.thread && x.problem_id) a.href = x.href + (x.href.indexOf('?') < 0 ? '?' : '&') + 'thread=' + state.thread; });
          bs.appendChild(a);
        }
        if (x.problem_id) {
          var h = el('button', 'aw-chip', 'Разобрать здесь'); h.type = 'button';
          h.addEventListener('click', function () { bind({id: x.problem_id, title: x.label || 'Задача', url: own(x.href) ? x.href : ''}, true); });
          bs.appendChild(h);
        }
        row.appendChild(bs); wrap.appendChild(row); math(row);
      });
      b.body.appendChild(wrap);
    }
    if (d.clarify) b.body.appendChild(el('div', 'aw-clar', typeof d.clarify === 'string' ? d.clarify : (d.clarify.text || '')));
    if (d.diagnostic) b.body.appendChild(el('div', 'aw-diag', 'Для сотрудника: ' + d.diagnostic));
    if (srcs.length) {
      var btn = el('button', 'aw-srcb'); btn.type = 'button'; btn.setAttribute('aria-expanded', 'false');
      var dots = el('span');
      srcs.slice(0, 3).forEach(function (s, i) { dots.appendChild(el('i', '', String(s.n || i + 1))); });
      btn.appendChild(dots); btn.appendChild(document.createTextNode('Источники ' + srcs.length));
      var ul = el('ul', 'aw-srcs'); ul.hidden = true;
      srcs.forEach(function (s, i) {
        var li = el('li'), a = el('a');
        a.href = s.url; a.target = '_blank'; a.rel = 'noopener nofollow';
        a.appendChild(el('span', 'k', String(s.n || i + 1)));
        var t = el('span'); t.appendChild(document.createTextNode(s.title || s.host || s.url));
        var meta = [s.host || '', s.official ? 'официальный сайт' : '', s.checked_at ? 'проверено ' + String(s.checked_at).slice(0, 10).split('-').reverse().join('.') : '', s.status || ''].filter(Boolean).join(', ');
        if (meta) t.appendChild(el('span', 'h', meta));
        a.appendChild(t); li.appendChild(a); ul.appendChild(li);
      });
      btn.addEventListener('click', function () { ul.hidden = !ul.hidden; btn.setAttribute('aria-expanded', String(!ul.hidden)); });
      b.body.appendChild(btn); b.body.appendChild(ul);
    }
    if (d.reply && !kind && d.mode) {
      var tools = el('div', 'aw-tools');
      var c = el('button'); c.type = 'button'; c.setAttribute('aria-label', 'Копировать ответ'); c.appendChild(icon(ICON.copy));
      c.addEventListener('click', function () { if (navigator.clipboard) navigator.clipboard.writeText(d.reply); });
      tools.appendChild(c);
      if (d.mode === 'hint') tools.appendChild(el('span', '', 'Это намёк. Полный разбор только по твоей просьбе.'));
      b.m.appendChild(tools);
    }
    down();
    return b;
  }

  function setQuota(qs) {
    if (!qs || qs.day_left == null) { quotaEl.textContent = ''; return; }
    quotaEl.textContent = 'Осталось запросов: ' + qs.day_left + ' из ' + qs.day_limit + ' сегодня';
  }

  function setProblem(p) {
    state.problem = p;
    shelf.hidden = !p; $('aw-taskbar').hidden = !p;
    if (!p) return;
    var href = (p.url || ('/catalog/problem/' + p.id + '/')) + (state.thread ? '?thread=' + state.thread : '');
    $('aw-shelf-t').textContent = p.title || 'Задача';
    $('aw-taskbar-t').textContent = p.title || 'Задача';
    $('aw-shelf-go').href = href; $('aw-taskbar-go').href = href;
    math($('aw-shelf-t')); math($('aw-taskbar-t'));
  }

  function setTitle(t) { titleEl.textContent = t || 'Помощник'; }

  function stopWaiting() {
    state.busy = false; sendB.hidden = false; stopB.hidden = true;
    if (state.ctrl) { try { state.ctrl.abort(); } catch (e) { /* уже закрыт */ } }
    state.ctrl = null; clearTimeout(state.timer);
  }

  function reset() {
    state.gen++; stopWaiting();
    state.thread = ''; state.ctx = ''; setProblem(null); setTitle('');
    log.textContent = ''; empty.hidden = false; clearImg();
    history.replaceState(null, '', location.pathname);
    markCurrent();
  }

  // ── История ─────────────────────────────────────────────────────────────
  var listTimer = 0;
  function loadList() {
    var url = API.threads + '?sort=' + state.sort + (q.value.trim() ? '&q=' + encodeURIComponent(q.value.trim()) : '');
    return req(url).then(function (x) {
      if (!x.ok) return;
      state.threads = x.d.threads || [];
      if (x.d.quota) setQuota(x.d.quota);
      drawList();
    }).catch(function () { /* список вернётся при следующем обновлении */ });
  }
  function drawList() {
    list.textContent = '';
    listEmpty.hidden = state.threads.length > 0;
    listEmpty.textContent = q.value.trim() ? 'Ничего не нашлось.' : 'Разговоров пока нет.';
    state.threads.forEach(function (t) { list.appendChild(item(t)); });
    markCurrent();
  }
  function markCurrent() {
    Array.prototype.forEach.call(list.children, function (li) { li.setAttribute('aria-current', String(li.dataset.id === state.thread)); });
  }
  function when(iso) {
    var d = new Date(iso); if (isNaN(d)) return '';
    var now = new Date();
    if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString('ru-RU', {hour: '2-digit', minute: '2-digit'});
    return d.toLocaleDateString('ru-RU', {day: 'numeric', month: 'short'});
  }
  function item(t) {
    var li = el('li', 'aw-it'); li.dataset.id = t.id;
    var a = el('a'); a.href = '?thread=' + t.id;
    var tt = el('span', 't');
    if (t.pinned) { var pn = el('span', 'pin'); pn.appendChild(icon(ICON.pin)); pn.firstChild.style.width = '12px'; pn.firstChild.style.height = '12px'; tt.appendChild(pn); }
    tt.appendChild(document.createTextNode(t.title || 'Без названия'));
    a.appendChild(tt);
    a.appendChild(el('span', 's', [t.problem_title, when(state.sort === 'created' ? t.created_at : t.updated_at)].filter(Boolean).join(', ')));
    a.addEventListener('click', function (e) { e.preventDefault(); openThread(t.id); closeSide(); });
    li.appendChild(a);
    var acts = el('div', 'aw-acts');
    function act(label, path, fn) { var b = el('button'); b.type = 'button'; b.setAttribute('aria-label', label); b.title = label; b.appendChild(icon(path)); b.addEventListener('click', fn); acts.appendChild(b); }
    act(t.pinned ? 'Открепить' : 'Закрепить', ICON.pin, function () { edit(t.id, {action: t.pinned ? 'unpin' : 'pin'}); });
    act('Переименовать', ICON.edit, function () { rename(li, t); });
    act('Удалить', ICON.del, function () { askDelete(li, t); });
    li.appendChild(acts);
    return li;
  }
  function edit(id, body) {
    return req(API.threads + id + '/', {method: 'POST', json: body}).then(function (x) {
      if (!x.ok) return;
      if (body.action === 'delete' && id === state.thread) reset();
      if (body.action === 'rename' && id === state.thread) setTitle(x.d.thread && x.d.thread.title);
      loadList();
    });
  }
  function rename(li, t) {
    li.textContent = '';
    var f = el('form', 'aw-ren'), i = el('input');
    i.value = t.title || ''; i.maxLength = 120; i.setAttribute('aria-label', 'Новое название разговора');
    var ok = el('button', 'aw-chip', 'Сохранить'); ok.type = 'submit';
    f.appendChild(i); f.appendChild(ok); li.appendChild(f);
    f.addEventListener('submit', function (e) { e.preventDefault(); var v = i.value.trim(); if (v) edit(t.id, {action: 'rename', title: v}); else drawList(); });
    i.addEventListener('keydown', function (e) { if (e.key === 'Escape') drawList(); });
    i.focus(); i.select();
  }
  function askDelete(li, t) {
    li.textContent = '';
    var box = el('div', 'aw-del');
    box.appendChild(el('span', '', 'Удалить разговор?'));
    var y = el('button', 'yes', 'Удалить'); y.type = 'button';
    var n = el('button', '', 'Отмена'); n.type = 'button';
    y.addEventListener('click', function () { edit(t.id, {action: 'delete'}); });
    n.addEventListener('click', drawList);
    box.appendChild(y); box.appendChild(n); li.appendChild(box); n.focus();
  }

  function openThread(id) {
    state.gen++; stopWaiting();
    var g = state.gen;
    return req(API.threads + id + '/').then(function (x) {
      if (g !== state.gen) return;
      if (!x.ok) { reset(); botMsg({reply: 'Этот разговор не открылся: его удалили или он принадлежит другому аккаунту.', error_kind: 'missing'}); return; }
      var d = x.d;
      log.textContent = ''; empty.hidden = true;
      state.thread = d.id; state.ctx = d.context_token || '';
      setTitle(d.title);
      setProblem(d.problem_id && d.problem_title ? {id: d.problem_id, title: d.problem_title} : null);
      (d.turns || []).forEach(function (t) {
        userMsg(t.text, t.quote);
        var env = t.envelope || {};
        botMsg({reply: t.reply || (t.failed ? 'Ответ на этот вопрос не пришёл.' : ''), mode: t.mode,
                error_kind: t.failed ? 'failed' : '', actions: env.actions, sources: env.sources,
                clarify: env.clarify, diagnostic: env.diagnostic});
      });
      history.replaceState(null, '', '?thread=' + d.id);
      markCurrent(); down(); input.focus();
    }).catch(function () { if (g === state.gen) botMsg({reply: 'Нет связи с сервером. Проверь интернет и открой разговор ещё раз.', error_kind: 'net'}); });
  }

  // ── Привязка к задаче ───────────────────────────────────────────────────
  function bind(p, announce) {
    var g = state.gen;
    state.binding = true;
    return req(API.context, {method: 'POST', json: {problem_id: p.id}}).then(function (x) {
      if (g !== state.gen) return;
      state.binding = false;
      if (!x.ok || !x.d.context_token) { botMsg({reply: x.d.error || 'Не удалось открыть задачу. Попробуй ещё раз.', error_kind: 'bind'}); return; }
      state.ctx = x.d.context_token;
      if (announce || !state.thread) state.thread = uid();
      setProblem(p);
      if (announce) botMsg({reply: 'Работаем с задачей «' + (p.title || 'Задача') + '». Покажи свой ход или спроси, с чего начать.'});
    }).catch(function () { state.binding = false; if (g === state.gen) botMsg({reply: 'Нет связи с помощником. Нажми «Разобрать здесь» ещё раз.', error_kind: 'net'}); });
  }

  // ── Реплика ─────────────────────────────────────────────────────────────
  function waiting() {
    var b = botShell('', 'wait');
    b.body.appendChild(document.createTextNode('Думаю'));
    var dots = el('span', 'aw-dots'); dots.appendChild(el('i')); dots.appendChild(el('i')); dots.appendChild(el('i'));
    b.body.appendChild(dots);
    state.busy = true; sendB.hidden = true; stopB.hidden = false;
    return b.m;
  }
  function ask(text, key, action) {
    var g = state.gen;
    if (!state.thread) state.thread = uid();
    var wait = waiting();
    state.ctrl = window.AbortController ? new AbortController() : null;
    req(API.turn, {method: 'POST', signal: state.ctrl && state.ctrl.signal,
                   json: {text: text, message: text, turn_uuid: key, thread_id: state.thread,
                          context_token: state.ctx, explicit_action: action || ''}})
      .then(function (x) {
        if (g !== state.gen) return;
        if (x.ok && x.d.delivery_status === 'in_progress') {
          wait.remove();
          state.timer = setTimeout(function () { if (g === state.gen) ask(text, key, action); }, (x.d.retry_after || 3) * 1000);
          return;
        }
        wait.remove(); stopWaiting();
        if (x.d.quota_state) setQuota(x.d.quota_state);
        if (x.ok && x.d.reply) {
          if (x.d.thread_id) state.thread = x.d.thread_id;
          botMsg(x.d);
          history.replaceState(null, '', '?thread=' + state.thread);
          if (state.problem) setProblem(state.problem);
          loadList();
        } else {
          failed(x.d.error || (x.status === 403 ? 'Нужно согласие на работу с ИИ или вход в аккаунт. Обнови страницу.' : 'Помощник сейчас не ответил.'), text, key, action);
        }
        input.focus();
      })
      .catch(function (e) {
        if (g !== state.gen) return;
        wait.remove(); stopWaiting();
        if (e && e.name === 'AbortError') return;
        failed('Нет связи с помощником. Проверь интернет.', text, key, action);
      });
  }
  function failed(msg, text, key, action) {
    var b = botMsg({reply: msg, error_kind: 'err'});
    var r = el('div', 'aw-row'), btn = el('button', 'aw-chip', 'Повторить'); btn.type = 'button';
    btn.addEventListener('click', function () { b.m.remove(); if (!state.busy) ask(text, key, action); });
    r.appendChild(btn); b.body.appendChild(r);
  }

  // ── Фото строки решения ────────────────────────────────────────────────
  function clearImg() { state.img = null; $('aw-attach').hidden = true; $('aw-file').value = ''; }
  function setImg(file) {
    if (!file || !/^image\/(png|jpeg|webp)$/.test(file.type)) { botMsg({reply: 'Подойдёт фото или скриншот в PNG, JPEG или WEBP.', error_kind: 'err'}); return; }
    if (file.size > 5 * 1024 * 1024) { botMsg({reply: 'Картинка больше 5 МБ. Сними строку крупнее и без лишнего.', error_kind: 'err'}); return; }
    state.img = file; $('aw-attach-img').src = URL.createObjectURL(file); $('aw-attach').hidden = false; input.focus();
  }
  function sendImg(text) {
    var file = state.img, url = URL.createObjectURL(file);
    clearImg();
    userMsg(text || 'Проверь эту строку решения', '', url);
    if (!state.problem) { botMsg({reply: 'Чтобы проверить строку с фото, привяжи разговор к задаче: открой его из задачи или нажми «Разобрать здесь» у задачи в ответе.', error_kind: 'err'}); return; }
    var g = state.gen, wait = waiting(), fd = new FormData();
    fd.append('problem_id', state.problem.id); fd.append('image', file, 'fragment'); fd.append('kind', 'line');
    req(API.read, {method: 'POST', form: fd}).then(function (x) {
      if (g !== state.gen) return;
      wait.remove(); stopWaiting();
      if (x.status === 404) { botMsg({reply: 'Распознавание фото пока выключено. Перепиши спорную строку текстом.', error_kind: 'err'}); return; }
      if (!x.ok) { botMsg({reply: x.d.error || 'Не получилось прочитать картинку.', error_kind: x.status === 429 ? 'limit' : 'err'}); return; }
      verify(x.d, url);
    }).catch(function () { if (g !== state.gen) return; wait.remove(); stopWaiting(); botMsg({reply: 'Нет связи с помощником.', error_kind: 'net'}); });
  }
  function verify(d, url) {
    var b = botShell('прочитал строку');
    b.body.appendChild(el('p', '', 'Прежде чем проверять, сверь, правильно ли я прочитал строку:'));
    var box = el('div', 'aw-frag'), im = el('img'); im.src = url; im.alt = 'Твой фрагмент';
    var right = el('div'), r = el('div', 'r', d.text || '');
    right.appendChild(r);
    var row = el('div', 'aw-row');
    var ok = el('button', 'aw-chip go', 'Верно, проверяй'); ok.type = 'button';
    var fix = el('button', 'aw-chip', 'Исправить'); fix.type = 'button';
    var inp = null;
    fix.addEventListener('click', function () {
      if (inp) return;
      inp = el('input'); inp.value = d.text || ''; inp.setAttribute('aria-label', 'Исправить распознанную строку');
      right.replaceChild(inp, r); ok.textContent = 'Проверить исправленное'; fix.hidden = true; inp.focus();
    });
    ok.addEventListener('click', function () {
      row.remove();
      var g = state.gen, wait = waiting();
      req(API.check, {method: 'POST', json: {token: d.token, verdict: inp ? 'fix' : 'ok', text: inp ? inp.value : '', thread_id: state.thread}})
        .then(function (x) {
          if (g !== state.gen) return;
          wait.remove(); stopWaiting();
          if (x.d.quota_state) setQuota(x.d.quota_state);
          if (x.ok && x.d.reply) { if (x.d.thread_id) state.thread = x.d.thread_id; botMsg(x.d); loadList(); }
          else botMsg({reply: x.d.error || 'Проверка не удалась.', error_kind: 'err'});
        }).catch(function () { if (g !== state.gen) return; wait.remove(); stopWaiting(); botMsg({reply: 'Нет связи с помощником.', error_kind: 'net'}); });
    });
    row.appendChild(ok); row.appendChild(fix); right.appendChild(row);
    box.appendChild(im); box.appendChild(right); b.body.appendChild(box); math(r); down();
  }

  // ── Поле ввода ──────────────────────────────────────────────────────────
  function grow() { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 200) + 'px'; }
  function submit() {
    if (state.busy || state.binding) return;
    var text = input.value.trim();
    if (state.img) { input.value = ''; grow(); sendImg(text); return; }
    if (!text) return;
    input.value = ''; grow();
    userMsg(text);
    ask(text, uid(), '');
  }
  form.addEventListener('submit', function (e) { e.preventDefault(); submit(); });
  input.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); } });
  input.addEventListener('input', grow);
  input.addEventListener('paste', function (e) {
    var items = (e.clipboardData && e.clipboardData.items) || [];
    for (var i = 0; i < items.length; i++) { if (items[i].kind === 'file' && /^image\//.test(items[i].type)) { setImg(items[i].getAsFile()); e.preventDefault(); return; } }
  });
  $('aw-file').addEventListener('change', function () { if (this.files[0]) setImg(this.files[0]); });
  $('aw-attach-x').addEventListener('click', clearImg);
  stopB.addEventListener('click', function () {
    state.gen++; stopWaiting();
    Array.prototype.forEach.call(log.querySelectorAll('.aw-m.wait'), function (w) { w.remove(); });
    botMsg({reply: 'Ответ остановлен. Можно спросить иначе.', error_kind: 'stop'});
  });
  document.querySelectorAll('.aw-q').forEach(function (b) { b.addEventListener('click', function () { input.value = b.dataset.q; grow(); submit(); }); });
  $('aw-new').addEventListener('click', function () { reset(); closeSide(); input.focus(); });
  $('aw-top-new').addEventListener('click', function () { reset(); input.focus(); });
  $('aw-shelf-x').addEventListener('click', function () { state.ctx = ''; setProblem(null); });
  q.addEventListener('input', function () { clearTimeout(listTimer); listTimer = setTimeout(loadList, 250); });
  sortB.addEventListener('click', function () {
    state.sort = state.sort === 'recent' ? 'created' : 'recent';
    $('aw-sort-l').textContent = state.sort === 'recent' ? 'Недавние' : 'Новые';
    sortB.setAttribute('aria-label', state.sort === 'recent' ? 'Сортировка: по последней активности' : 'Сортировка: по дате создания');
    loadList();
  });
  // Телефон и планшет: история шторкой.
  function closeSide() { root.dataset.side = 'closed'; $('aw-burger').setAttribute('aria-expanded', 'false'); $('aw-scrim').hidden = true; }
  $('aw-burger').addEventListener('click', function () {
    var open = root.dataset.side !== 'open';
    root.dataset.side = open ? 'open' : 'closed'; this.setAttribute('aria-expanded', String(open)); $('aw-scrim').hidden = !open;
  });
  $('aw-scrim').addEventListener('click', closeSide);
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && root.dataset.side === 'open') closeSide(); });

  // ── Старт ───────────────────────────────────────────────────────────────
  setQuota(cfg.quota);
  loadList();
  if (cfg.thread) openThread(cfg.thread).then(function () { if (cfg.problem && !state.ctx) bind(cfg.problem, false); });
  else if (cfg.problem) bind(cfg.problem, false);
  input.focus();
})();
