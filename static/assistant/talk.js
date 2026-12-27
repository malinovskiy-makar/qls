/* Разговор с помощником потоком: окно /assistant/, карточка задачи, главная (22.12.2026).
 *
 * weco.talk.run({url, stopUrl, token, body, view}) шлёт реплику и отдаёт {done, stop, abort}:
 *   done   — Promise с {ok, status, d}: тот же конверт, что у обычного JSON-ответа;
 *   stop   — «Остановить»: сервер прекращает работу и присылает то, что успел;
 *   abort  — разговор сменился: соединение рвём, done не завершится, экран не трогаем.
 * weco.talk.view(node, opts) рисует живой ответ: статус, текст, карточки задач, варианты, источники.
 *
 * Сервер ещё готовит прошлый ответ с тем же ключом (delivery_status in_progress) — ждём и
 * спрашиваем снова: второго платного хода по тому же ключу не бывает.
 * Всё от сервера выводится узлами и textContent; ссылки только свои (с одного «/»).
 */
(function () {
  'use strict';
  var weco = window.weco = window.weco || {};
  var STOP_WAIT = 5000;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function own(href) { return typeof href === 'string' && /^\/(?!\/)/.test(href); }

  // ── Чтение потока ───────────────────────────────────────────────────────
  // Разбор SSE: события отделены пустой строкой, строки с «:» — сердцебиение.
  function parser(emit) {
    var buf = '';
    return function (chunk) {
      buf += chunk;
      var parts = buf.split('\n\n');
      buf = parts.pop();
      parts.forEach(function (block) {
        var name = '', data = '';
        block.split('\n').forEach(function (line) {
          if (line.indexOf('event: ') === 0) name = line.slice(7);
          else if (line.indexOf('data: ') === 0) data += line.slice(6);
        });
        if (name) emit(name, JSON.parse(data || '{}'));
      });
    };
  }

  function run(o) {
    var ctrl = window.AbortController ? new AbortController() : null;
    var dead = false, timer = 0, stopTimer = 0, finish, fail;
    var done = new Promise(function (res, rej) { finish = res; fail = rej; });
    var view = o.view || {};

    function headers() { return {'Content-Type': 'application/json', 'X-CSRFToken': o.token || ''}; }
    function settle(ok, status, d) {
      if (dead) return;
      if (ok && d.delivery_status === 'in_progress') {
        timer = setTimeout(go, (d.retry_after || 3) * 1000);
        return;
      }
      dead = true; clearTimeout(stopTimer);
      if (ok && d.error) { d.error_kind = d.error; delete d.error; }
      finish({ok: ok, status: status, d: d});
    }
    function broken(e) { if (!dead) { dead = true; clearTimeout(stopTimer); fail(e || new Error('net')); } }

    function go() {
      if (dead) return;
      fetch(o.url, {method: 'POST', credentials: 'same-origin', headers: headers(),
                    body: JSON.stringify(o.body), signal: ctrl ? ctrl.signal : undefined}).then(function (r) {
        var type = (r.headers && r.headers.get && r.headers.get('content-type')) || '';
        if (type.indexOf('text/event-stream') !== 0) {
          return r.json().catch(function () { return {}; }).then(function (d) { settle(r.ok, r.status, d); });
        }
        var last = null, reader = r.body.getReader(), text = new TextDecoder();
        var feed = parser(function (name, d) {
          if (dead) return;
          if (name === 'done' || name === 'error') last = d;
          else if (view[name]) view[name](d);
        });
        return (function next() {
          return reader.read().then(function (x) {
            if (x.value) feed(text.decode(x.value, {stream: true}));
            if (last) { settle(true, r.status, last); return; }
            if (x.done) throw new Error('cut');
            return next();
          });
        })();
      }).catch(broken);
    }
    go();
    return {
      done: done,
      stop: function () {
        if (dead || stopTimer) return;
        if (o.stopUrl) {
          fetch(o.stopUrl, {method: 'POST', credentials: 'same-origin', headers: headers(),
                            body: JSON.stringify({turn_uuid: o.body.turn_uuid})}).catch(function () { /* ниже есть срок */ });
        }
        // Сервер молчит: рвём соединение сами, полученное остаётся на экране.
        stopTimer = setTimeout(function () { if (ctrl) ctrl.abort(); broken(new Error('stopped')); }, o.stopUrl ? STOP_WAIT : 0);
      },
      abort: function () { dead = true; clearTimeout(timer); clearTimeout(stopTimer); if (ctrl) ctrl.abort(); }
    };
  }

  // ── Карточки задач и варианты ───────────────────────────────────────────
  function stars(n) {
    var s = el('span', 'tk-stars', '★★★★★'.slice(0, n)); s.appendChild(el('span', 'off', '☆☆☆☆☆'.slice(0, 5 - n)));
    s.setAttribute('role', 'img'); s.setAttribute('aria-label', 'Сложность ' + n + ' из 5');
    return s;
  }
  function tasks(list, opts) {
    var box = el('ol', 'tk-tasks');
    (list || []).forEach(function (x, i) {
      var li = el('li', 'tk-task'), main = el('div', 'tk-main');
      li.appendChild(el('span', 'tk-n', String(i + 1)));
      main.appendChild(el('span', 'tk-from', ['№ ' + x.problem_id, x.source].filter(Boolean).join(', ')));
      var title = el('span', 'tk-title', x.title || 'Задача');
      main.appendChild(title);
      if (x.why) main.appendChild(el('span', 'tk-why', x.why));
      li.appendChild(main);
      var side = el('div', 'tk-side');
      if (x.difficulty >= 1 && x.difficulty <= 5) side.appendChild(stars(x.difficulty));
      if (own(x.href)) {
        var a = el('a', 'tk-go', 'Решать'); a.href = x.href;
        a.setAttribute('aria-label', 'Решать: ' + (x.title || 'задача ' + x.problem_id));
        if (opts.link) a.addEventListener('click', function () { a.href = opts.link(x.href); });
        side.appendChild(a);
      }
      if (opts.bind) {
        var b = el('button', 'tk-here', 'Разобрать здесь'); b.type = 'button';
        b.addEventListener('click', function () { opts.bind(x); });
        side.appendChild(b);
      }
      li.appendChild(side); box.appendChild(li);
      if (typeof window.renderMathIn === 'function') { try { window.renderMathIn(main); } catch (e) { /* останется текстом */ } }
    });
    return box;
  }
  function choices(c, opts) {
    var box = el('div', 'tk-choices');
    c.options.forEach(function (text) {
      var b = el('button', 'tk-choice', text); b.type = 'button';
      b.addEventListener('click', function () {
        if (!opts.pick || opts.pick(text) === false) return;
        Array.prototype.forEach.call(box.children, function (x) { x.disabled = true; });
      });
      box.appendChild(b);
    });
    return box;
  }

  // Как помощник прочитал лист: вырезка страницы, строки и «Верно» или «Исправить».
  // opts.read(текст, исправлено) → false, если сейчас нельзя.
  function reading(d, opts) {
    var box = el('div', 'rd'), file = d.file || {}, right = el('div', 'rd-b'), text = el('div', 'rd-t', d.text);
    if (own(file.url)) {
      var cut = el('a', 'rd-cut'), im = el('img'), part = Math.max(5, d.bottom - d.top) / 100;
      cut.href = file.url; cut.target = '_blank'; im.alt = 'Место на странице ' + d.page + ' твоего решения';
      im.addEventListener('load', function () {
        cut.style.aspectRatio = im.naturalWidth + ' / ' + im.naturalHeight * part;
        im.style.top = -d.top / part + '%';
        if (opts.moved) opts.moved();
      });
      im.src = file.url;
      cut.appendChild(im); cut.appendChild(el('span', '', 'стр. ' + d.page)); box.appendChild(cut);
    }
    right.appendChild(el('span', 'rd-k', 'Распознано')); right.appendChild(text);
    if (typeof window.renderMathIn === 'function') { try { window.renderMathIn(text); } catch (e) { /* останется текстом */ } }
    if (d.look && opts.read) {
      var look = el('p', 'rd-look', 'Сверь внимательнее строку $' + String(d.look).replace(/\$/g, '') + '$: её я мог прочитать неточно.');
      if (typeof window.renderMathIn === 'function') { try { window.renderMathIn(look); } catch (e) { /* останется текстом */ } }
      right.appendChild(look);
    }
    if (opts.read) {
      var row = el('div', 'rd-act'), ok = el('button', 'rd-ok', 'Верно, ищи ошибку'), fix = el('button', 'rd-fix', 'Исправить'), area = null;
      ok.type = fix.type = 'button';
      ok.addEventListener('click', function () { opts.read(area ? area.value.trim() || d.text : d.text, !!area); });
      fix.addEventListener('click', function () {
        area = el('textarea', 'rd-e'); area.value = d.text.replace(/\$/g, ''); area.rows = d.text.split('\n').length + 1; area.maxLength = 1200;
        area.setAttribute('aria-label', 'Исправить распознанное');
        right.replaceChild(area, text); fix.remove(); ok.textContent = 'Проверить исправленное'; area.focus();
      });
      row.appendChild(ok); row.appendChild(fix); right.appendChild(row);
    }
    box.appendChild(right);
    return box;
  }

  // ── Живой ответ ─────────────────────────────────────────────────────────
  // opts: bind(задача), link(href) → href, pick(вариант) → false, если сейчас нельзя; moved() — выросло.
  function view(node, opts) {
    opts = opts || {};
    var wait = el('div', 'tk-status'), waitText = el('span', '', 'Думаю');
    var dots = el('span', 'tk-dots'); for (var i = 0; i < 3; i++) dots.appendChild(el('i'));
    wait.appendChild(waitText); wait.appendChild(dots); wait.setAttribute('role', 'status');
    var body = el('div'), extra = el('div'), text = '', src = [], frame = 0, over = false;
    var steps = el('ul', 'tk-steps'), now = '';
    node.appendChild(steps); node.appendChild(body); node.appendChild(extra); node.appendChild(wait);
    function moved() { if (opts.moved) opts.moved(); }
    function paint() { frame = 0; if (!over) { weco.md.render(body, text, {streaming: true, sources: src}); moved(); } }
    var cards = null;
    function showTasks(list) {
      var fresh = tasks(list, opts);
      if (cards) extra.replaceChild(fresh, cards); else extra.insertBefore(fresh, extra.firstChild);
      cards = fresh;
    }
    var api = {
      // Сделанное остаётся строками с галочкой, пока не пошёл текст ответа.
      status: function (d) {
        var next = d.text || 'Думаю';
        if (now && now !== next && !text) steps.appendChild(el('li', '', now));
        now = next; waitText.textContent = next; moved();
      },
      delta: function (d) {
        text += d.text || ''; steps.remove();
        if (!frame) frame = (window.requestAnimationFrame || setTimeout)(paint);
      },
      // Сказанное перед инструментом («сейчас поищу») сервер забирает обратно.
      retract: function (d) {
        text = d.text || ''; if (!text) node.insertBefore(steps, body);
        if (!frame) frame = (window.requestAnimationFrame || setTimeout)(paint);
      },
      tasks: function (d) { showTasks(d.tasks); moved(); },
      sources: function (d) { src = d.sources || []; },
      reading: function () { steps.remove(); },
      text: function () { return text; },
      // Итог: текст, карточки и источники из конверта. Он главнее того, что пришло кусками.
      done: function (d) {
        over = true; wait.remove(); steps.remove(); src = d.sources || [];
        weco.md.render(body, d.reply || text, {sources: src});
        if ((d.tasks || []).length) showTasks(d.tasks); else if (cards) { cards.remove(); cards = null; }
        if (d.reading) extra.appendChild(reading(d.reading, opts));
        if (d.choices) extra.appendChild(choices(d.choices, opts));
        (d.notes || []).forEach(function (n) { extra.appendChild(el('p', 'tk-note', n)); });
        if (d.stopped) extra.appendChild(el('p', 'tk-note', 'Ответ остановлен.'));
        var box = weco.md.sources(src);
        if (box) extra.appendChild(box);
        moved();
      },
      // Связь пропала: показанное остаётся, хвост дорисовываем.
      cut: function () { over = true; wait.remove(); steps.remove(); if (text) weco.md.render(body, text, {sources: src}); return !!text; }
    };
    return api;
  }

  weco.talk = {run: run, view: view, parser: parser};
})();
