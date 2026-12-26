/* «Стол»: всё, что живёт внутри открытой задачи (README §3–§5).
 *
 * Центр: сохранить, скопировать ссылку, «Как прошло?», «спросить ИИ про этот
 * пункт», «Обсудить с ИИ» по выделению условия и «Ответить» по фрагменту ответа ИИ, тест как игра.
 * Помощь: лестница, одна лента по времени (подсказки, реплики, проверка
 * решения, подтверждение и решение, ответ по пункту), поле для разговора и
 * проверки решения с файлами, строка «что уже использовано».
 *
 * ⚠️ `weco.stolTask.init(root)` ЗОВЁТСЯ ЗАНОВО ПОСЛЕ КАЖДОЙ ПОДМЕНЫ ЗАДАЧИ
 * (ответ `?pane=1`, `stol.js`). Слушатели вешаются только на узлы внутри
 * `root` — они уходят вместе с подменённой разметкой; общие для документа
 * (клавиши теста, делегирование кликов, выделение текста) зарегистрированы
 * один раз и обращаются к текущей задаче через `cur`. Повторный `init` на тех
 * же узлах ничего не удваивает: узел помечается `data-bound`.
 *
 * Разметку карточек дают шаблоны `<template>` панели помощи и сервер
 * (`_attempt_result.html`); данные кладутся через textContent — сырое в
 * innerHTML не идёт. Ответ ИИ — лёгкая разметка из узлов (абзацы, списки,
 * жирный) и формулы общим конвейером `renderMathIn`.
 * ⚠️ Наружу уходит текст решения, реплика и цитата условия — ничего из профиля.
 * ⚠️ В модель уходят последние шесть реплик (ADR 0080).
 */
(function () {
  'use strict';
  window.weco = window.weco || {};
  var csrf = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
  var HISTORY_LIMIT = 6;
  var FILES_PER_TURN = 3;
  var QUOTE_MAX = 300;
  var cur = null;          /* текущая задача: { cfg, root, ... } */

  function post(url, payload) {
    return fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf, 'X-Requested-With': 'XMLHttpRequest' },
      body: JSON.stringify(payload)
    }).then(function (r) { return r.json().then(function (d) { d._status = r.status; return d; }); });
  }
  function upload(url, form) {
    return fetch(url, { method: 'POST', credentials: 'same-origin', body: form,
                        headers: { 'X-CSRFToken': csrf, 'X-Requested-With': 'XMLHttpRequest' } })
      .then(function (r) { return r.json(); });
  }
  function math(el) { if (el && typeof window.renderMathIn === 'function') window.renderMathIn(el); }
  function once(el) {
    if (!el || el.hasAttribute('data-bound')) return false;
    el.setAttribute('data-bound', '');
    return true;
  }
  function plural(n, forms) {
    var a = n % 10, b = n % 100;
    return forms[(a === 1 && b !== 11) ? 0 : (a >= 2 && a <= 4 && (b < 10 || b >= 20)) ? 1 : 2];
  }
  function tpl(root, id) {
    var t = root.querySelector('#' + id);
    return t ? t.content.firstElementChild.cloneNode(true) : null;
  }
  /* ⚠️ ТЕКСТ БЕЗ ЗАДВОЕННЫХ ФОРМУЛ (24.09.2026). KaTeX рисует каждую формулу
     дважды: невидимую копию MathML для чтецов экрана и видимую HTML. У
     `innerText`/`textContent` и у выделения обе копии, и в цитату чата
     уходило «x↵x и↵y↵y». Здесь копия MathML срезается. */
  function plainText(node) {
    if (!node) return '';
    var copy = node.cloneNode(true);
    Array.prototype.forEach.call(copy.querySelectorAll('.katex-mathml'), function (m) { m.remove(); });
    return copy.textContent.replace(/\s+/g, ' ').trim();
  }
  window.weco.plainText = plainText;
  /* Карточка из разметки СЕРВЕРА (решение, ответ к пункту — ADR 0129): её
     рисуют наши партиалы с экранированием, как при загрузке страницы. */
  function fromHtml(html) {
    var box = document.createElement('template');
    box.innerHTML = String(html || '').trim();
    return box.content.firstElementChild;
  }

  /* ── Ответ ИИ ──────────────────────────────────────────────────────────
     Рисует общий рендерер `static/assistant/render.js` (окно, карточка, главная):
     Markdown и LaTeX узлами, без innerHTML. Длина не режется. */
  function rich(el, text, sources) {
    el.textContent = '';
    window.weco.md.render(el.appendChild(document.createElement('div')), text, { sources: sources });
  }

  /* ── Сохранить и скопировать ссылку ─────────────────────────────────── */
  function bindBar(t) {
    var save = t.$('save-btn');
    if (once(save)) {
      save.addEventListener('click', function () {
        save.disabled = true;
        post(save.dataset.url, { catalog_problem_id: save.dataset.problem })
          .then(function (d) {
            save.classList.toggle('is-on', !!d.saved);
            save.setAttribute('aria-pressed', d.saved ? 'true' : 'false');
            save.setAttribute('aria-label', d.saved ? 'Сохранено' : 'Сохранить');
            save.title = d.saved ? 'Сохранено' : 'Сохранить';
          })
          .catch(function () { save.title = 'Не получилось'; })
          .then(function () { save.disabled = false; });
      });
    }
    /* Телефон: меню задачи «≡» (лента, ссылка, «Ошибка в задаче?») зовёт те же кнопки. */
    var menuBtn = t.$('tb-menu-btn'), menuPop = t.$('tb-menu-pop');
    if (menuBtn && once(menuBtn)) {
      menuBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        var open = menuPop.hidden;
        menuPop.hidden = !open;
        menuBtn.setAttribute('aria-expanded', String(open));
      });
      menuPop.addEventListener('click', function (e) {
        var item = e.target.closest('button');
        if (!item) return;
        menuPop.hidden = true;
        menuBtn.setAttribute('aria-expanded', 'false');
        var proxy = item.getAttribute('data-proxy');
        if (proxy) { var target = t.root.querySelector(proxy); if (target) target.click(); }
      });
    }
    var copy = t.$('copy-btn');
    if (once(copy)) {
      copy.addEventListener('click', function () {
        var done = function () {
          copy.classList.add('tb-btn--copied');
          copy.title = 'Ссылка скопирована';
          setTimeout(function () { copy.classList.remove('tb-btn--copied'); copy.title = 'Скопировать ссылку'; }, 1600);
        };
        if (window.weco.track) weco.track('copy_link', { from: 'problem' });
        if (navigator.clipboard) { navigator.clipboard.writeText(location.href).then(done, done); } else { done(); }
      });
    }
  }

  /* ── «Как прошло?» и следы помощи в прогрессе (ADR 0119) ──────────────── */
  function progress(t, payload) {
    if (!t.cfg.progressUrl) return Promise.resolve(null);
    return post(t.cfg.progressUrl, payload);
  }
  function bindHow(t) {
    var how = t.$('how');
    if (!once(how)) return;
    var next = t.$('how-next');
    how.addEventListener('click', function (e) {
      var btn = e.target.closest('[data-how]');
      if (!btn || btn.disabled) return;
      var again = btn.getAttribute('aria-pressed') === 'true';
      progress(t, { status: again ? null : btn.getAttribute('data-how') }).then(function (d) {
        if (!d || d.error) return;
        how.querySelectorAll('[data-how]').forEach(function (b) {
          b.setAttribute('aria-pressed', !again && b === btn ? 'true' : 'false');
        });
        /* После отметки справа «Дальше ›» (README §3) — если есть куда. */
        if (next) next.hidden = again || !next.getAttribute('href');
        document.dispatchEvent(new CustomEvent('weco:progress', { detail: d }));
      });
    });
  }

  /* ── Карточка помощника (MVP 20.12.2026): вкладки и ширина панели ────────
     Только при `policy.enabled` (сервер рисует разметку лишь тогда). */
  /* Вкладки «Подсказки | Спросить ИИ»: лента одна, вкладка только прячет чужие
     карточки через `data-tab` у панели (stol.css). Поле ввода не пересоздаётся. */
  function bindSeg(t) {
    var panel = t.root.querySelector('.help-panel[data-tab]');
    var tabs = panel ? Array.prototype.slice.call(panel.querySelectorAll('[role="tab"][data-tab-to]')) : [];
    if (!panel || !tabs.length) return;
    t.tab = function (name) {
      if (name !== 'hints' && name !== 'ai') return;
      panel.setAttribute('data-tab', name);
      /* Вкладка подсказок без единой подсказки показывает лестницу: иначе она пустая. */
      var ladder = t.$('help-ladder'), feed = t.$('help-feed');
      if (name === 'hints' && ladder && feed && !feed.querySelector('.feed-hint')) ladder.hidden = !ladder.querySelector('.step:not([data-step="ai"])');
      var body = t.$('help-body');
      if (body && body.getAttribute('role') === 'tabpanel') body.setAttribute('aria-labelledby', 'seg-' + name);
      tabs.forEach(function (b) {
        var on = b.getAttribute('data-tab-to') === name;
        b.classList.toggle('on', on);
        b.setAttribute('aria-selected', on ? 'true' : 'false');
        b.tabIndex = on ? 0 : -1;
      });
    };
    t.tab(panel.getAttribute('data-tab'));
    tabs.forEach(function (b, i) {
      if (!once(b)) return;
      b.addEventListener('click', function () { t.tab(b.getAttribute('data-tab-to')); });
      b.addEventListener('keydown', function (e) {
        if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
        e.preventDefault();
        var next = tabs[(i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length];
        t.tab(next.getAttribute('data-tab-to'));
        next.focus();
      });
    });
  }

  /* Ручка ширины панели помощи: 340–560 px, по умолчанию 392; двойной щелчок
     возвращает 392, стрелки двигают по 24 px. Ширина — переменная `--help-w`
     у корня документа (переживает подмену задачи) и запоминается в браузере. */
  var HELP_W_KEY = 'weco_help_w', HELP_W = 392, HELP_MIN = 340, HELP_MAX = 560;
  function clampW(w) { return Math.max(HELP_MIN, Math.min(HELP_MAX, Math.round(w))); }
  function bindGrip(t) {
    var grip = t.$('help-grip');
    if (!grip || !once(grip)) return;
    function apply(w, keep) {
      w = clampW(w);
      /* На корне документа: её читают и `.desk`, и кнопки угла (Telegram), что вне стола. */
      document.documentElement.style.setProperty('--help-w', w + 'px');
      grip.setAttribute('aria-valuenow', String(w));
      if (keep) { try { localStorage.setItem(HELP_W_KEY, String(w)); } catch (e) { /* приватное окно */ } }
      return w;
    }
    var saved = HELP_W;
    try { saved = Number(localStorage.getItem(HELP_W_KEY)) || HELP_W; } catch (e) { /* приватное окно */ }
    var width = apply(saved, false);
    var drag = null;
    grip.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) return;
      e.preventDefault();
      drag = { right: grip.closest('.help-panel').getBoundingClientRect().right };
      grip.setPointerCapture(e.pointerId);
      grip.classList.add('on');
      document.body.classList.add('stol-resizing');
    });
    grip.addEventListener('pointermove', function (e) {
      if (drag) width = apply(drag.right - e.clientX, false);
    });
    function stop() {
      if (!drag) return;
      drag = null;
      grip.classList.remove('on');
      document.body.classList.remove('stol-resizing');
      width = apply(width, true);
    }
    grip.addEventListener('pointerup', stop);
    grip.addEventListener('pointercancel', stop);
    grip.addEventListener('dblclick', function () { width = apply(HELP_W, true); });
    grip.addEventListener('keydown', function (e) {
      var d = e.key === 'ArrowLeft' ? 24 : e.key === 'ArrowRight' ? -24 : 0;
      if (e.key === 'Home') d = HELP_MAX - width;
      if (e.key === 'End') d = HELP_MIN - width;
      if (!d) return;
      e.preventDefault();
      width = apply(width + d, true);
    });
  }

  /* ── Помощь: лестница, лента, «что уже использовано» ─────────────────── */
  function bindHelp(t) {
    var feed = t.$('help-feed'), ladder = t.$('help-ladder'), used = t.$('help-used');
    var hintBtn = t.$('hint-btn');
    if (!feed || !once(feed)) return;
    t.hintsOpened = feed.querySelectorAll('.feed-hint').length;
    /* Карточка помощника (MVP 20.12.2026): решение живёт под условием, в `#sol-feed`. */
    var solFeed = t.$('sol-feed'), solBtn = t.$('solbtn');
    t.solZone = !!solFeed;
    t.solutionShown = !!(solFeed || feed).querySelector('.feed-sol');
    /* Прокрутка — только внутри ленты: `scrollIntoView` двигал бы и страницу. */
    var body = t.$('help-body');
    t.reveal = function (card) {
      if (!body || !card) return;
      var r = card.getBoundingClientRect(), b = body.getBoundingClientRect();
      if (r.bottom > b.bottom) body.scrollTop += Math.min(r.bottom - b.bottom + 8, r.top - b.top);
    };
    t.feed = function (card) {
      if (ladder) ladder.hidden = true;
      feed.appendChild(card);
      t.reveal(card);
      return card;
    };
    function paintUsed() {
      if (!used) return;
      var total = Number(used.getAttribute('data-total')) || 0, parts = [];
      if (t.hintsOpened) parts.push('подсказок ' + t.hintsOpened + ' из ' + total);
      if (t.solutionShown) parts.push('решение');
      var segN = t.$('seg-hints-n');
      if (segN && total) segN.textContent = t.hintsOpened + '/' + total;
      /* С заглавной (24.09.2026): «Подсказок 4 из 4 · решение», «Решение». */
      var line = parts.length ? parts.join(', ') : 'пока ничем не пользовались';
      used.textContent = line.charAt(0).toUpperCase() + line.slice(1);
    }
    t.paintUsed = paintUsed;

    /* Подсказки по одной; сервер пишет `hints_opened` (перезагрузка покажет их же). */
    var busy = false;
    t.askHint = function () {
      var total = t.cfg.hintTotal || 0;
      if (busy || !t.cfg.hintUrl || t.hintsOpened >= total) return;
      busy = true;
      fetch(t.cfg.hintUrl + (t.hintsOpened + 1) + '/', { credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' } })
        .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
        .then(function (d) {
          t.hintsOpened = d.n;
          var card = tpl(t.root, 'help-hint-tpl');
          card.querySelector('.feed-k-l').textContent = 'Подсказка ' + d.n + ' из ' + d.total + (d.part ? ', пункт ' + d.part + ')' : '');
          card.querySelector('.feed-t').textContent = d.text;
          card.querySelector('.feed-note').hidden = !(d.ai && !d.reviewed);
          math(t.feed(card));
          var left = d.total - d.n;
          var badge = document.getElementById('strip-hints');
          if (badge) { badge.textContent = String(left); badge.parentNode.hidden = !left; }
          var phone = document.getElementById('phone-hints');
          if (phone) { phone.textContent = String(left); phone.hidden = !left; }
          if (hintBtn) {
            hintBtn.hidden = !left;
            var n = hintBtn.querySelector('.n'); if (n) n.textContent = (d.n + 1) + ' из ' + d.total;
          }
          paintUsed();
        })
        .catch(function () { t.say('Не удалось получить подсказку, попробуйте ещё раз.'); })
        .then(function () { busy = false; });
    };
    if (hintBtn && once(hintBtn)) hintBtn.addEventListener('click', t.askHint);

    /* Гостю вместо решения и ответов — приглашение к регистрации (ADR 0129). */
    t.invite = function () {
      var shown = feed.querySelector('.feed-invite');
      if (shown) { t.reveal(shown); return; }
      var card = tpl(t.root, 'help-invite-tpl');
      if (card) t.feed(card);
    };

    /* Решение: сначала подтверждение карточкой, потом само решение (README §4).
       Решения в разметке нет: оно приходит запросом после «Открыть». */
    t.askSolution = function () {
      if (t.cfg.guest) { t.invite(); return; }
      if (solFeed) { askSolutionHere(); return; }
      if (t.solutionShown) { var s = feed.querySelector('.feed-sol'); t.reveal(s); return; }
      if (feed.querySelector('.feed-confirm')) return;
      var box = tpl(t.root, 'help-confirm-tpl');
      if (!box) return;
      t.feed(box);
      box.querySelector('[data-confirm="yes"]').addEventListener('click', function () {
        box.remove();
        post(t.cfg.solutionUrl, {}).then(function (d) {
          var sol = d && d.html ? fromHtml(d.html) : null;
          if (!sol) { t.say('Не удалось открыть решение, попробуйте ещё раз.'); return; }
          shownSolution(sol);
        }).catch(function () { t.say('Не удалось открыть решение, попробуйте ещё раз.'); });
      });
      box.querySelector('[data-confirm="no"]').addEventListener('click', function () { box.remove(); });
    };
    /* Карточка помощника: подтверждение и решение — под условием, на месте
       кнопки. Запрос и учёт просмотра те же, что у ступени в панели. */
    function askSolutionHere() {
      var shown = solFeed.querySelector('.feed-sol');
      if (shown) { shown.scrollIntoView({ block: 'start', behavior: 'smooth' }); return; }
      if (solFeed.querySelector('.feed-confirm')) return;
      var box = tpl(t.root, 'help-confirm-tpl');
      if (!box) return;
      solFeed.appendChild(box);
      if (solBtn) solBtn.hidden = true;
      box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      var yes = box.querySelector('[data-confirm="yes"]');
      yes.focus({ preventScroll: true });
      yes.addEventListener('click', function () {
        box.remove();
        post(t.cfg.solutionUrl, {}).then(function (d) {
          var sol = d && d.html ? fromHtml(d.html) : null;
          if (!sol) { if (solBtn) solBtn.hidden = false; t.say('Не удалось открыть решение, попробуйте ещё раз.'); return; }
          shownSolution(sol);
        }).catch(function () { if (solBtn) solBtn.hidden = false; t.say('Не удалось открыть решение, попробуйте ещё раз.'); });
      });
      box.querySelector('[data-confirm="no"]').addEventListener('click', function () {
        box.remove();
        if (solBtn) { solBtn.hidden = false; solBtn.focus({ preventScroll: true }); }
      });
    }
    function shownSolution(sol) {
      if (solFeed) { solFeed.appendChild(sol); stepify(t); math(sol); if (solBtn) solBtn.hidden = true; }
      else math(t.feed(sol));
      t.solutionShown = true;
      t.solutionViewedBefore = !t.submitted;
      var solBtn = t.$('sol-btn'); if (solBtn) solBtn.hidden = true;
      progress(t, { solution_viewed: true });
      var self = t.$('how') && t.$('how').querySelector('[data-how="self"]');
      if (self) { self.disabled = true; self.title = 'Решение уже открыто'; }
      paintUsed();
    }

    /* Ответ по одному пункту — только при ответах в данных (решение 17.09).
       Ответ приходит запросом, гостю — приглашение (ADR 0129). */
    t.askPart = function () {
      if (t.cfg.guest) { t.invite(); return; }
      if (feed.querySelector('.feed-parts')) return;
      var box = tpl(t.root, 'help-parts-tpl');
      if (!box) return;
      t.feed(box);
      box.addEventListener('click', function (e) {
        var b = e.target.closest('[data-part]');
        if (!b) return;
        box.remove();
        post(t.cfg.solutionUrl, { part: Number(b.getAttribute('data-part')) }).then(function (d) {
          var card = d && d.html ? fromHtml(d.html) : null;
          if (card) math(t.feed(card)); else t.say('Не удалось открыть ответ, попробуйте ещё раз.');
        }).catch(function () { t.say('Не удалось открыть ответ, попробуйте ещё раз.'); });
      });
    };

    t.root.querySelectorAll('[data-step]').forEach(function (b) {
      if (!once(b)) return;
      b.addEventListener('click', function () { t.step(b.getAttribute('data-step')); });
    });

    /* «Решить заново» (решение владельца 24.09.2026, ADR 0130): подтверждение
       карточкой в ленте, затем экран — как у новой задачи. Сервер чистит
       только экран ученика; статистика репетитора и переписка в базе те же. */
    var resetBtn = t.$('help-reset');
    if (resetBtn && once(resetBtn) && t.cfg.resetUrl) resetBtn.addEventListener('click', function () {
      if (window.weco.stol && weco.stol.openPanel) weco.stol.openPanel('help');
      var shown = feed.querySelector('.feed-reset');
      if (shown) { t.reveal(shown); return; }
      var box = tpl(t.root, 'help-reset-tpl');
      if (!box) return;
      t.feed(box);
      box.querySelector('[data-confirm="no"]').addEventListener('click', function () { box.remove(); });
      box.querySelector('[data-confirm="yes"]').addEventListener('click', function () {
        post(t.cfg.resetUrl, {}).then(function (d) {
          if (d && d.error) { box.remove(); t.say('Не получилось начать заново, попробуйте ещё раз.'); return; }
          if (window.weco.track) weco.track('help_reset', { problem_id: t.cfg.problemId });
          location.reload();
        }).catch(function () { box.remove(); t.say('Не получилось начать заново, попробуйте ещё раз.'); });
      });
    });
  }
  function step(t, what) {
    /* Решение в карточке помощника — под условием: панель помощи не открываем. */
    if (what === 'sol' && t.solZone) { if (t.askSolution) t.askSolution(); return; }
    if (window.weco.stol && weco.stol.openPanel) weco.stol.openPanel('help');
    if (t.tab) t.tab(what === 'ai' ? 'ai' : (what === 'hint' || what === 'part') ? 'hints' : null);
    if (what === 'hint' && t.askHint) t.askHint();
    else if (what === 'sol' && t.askSolution) t.askSolution();
    else if (what === 'part' && t.askPart) t.askPart();
    else if (what === 'reveal' && t.test) t.test.reveal();
    else if (what === 'ai') {
      /* Без согласия на помощника вместо поля стоит его запрос: показываем его. */
      if (t.consent && t.consent.needed()) t.consent.show();
      else if (t.chat) t.chat.focus();
    }
  }

  /* ── Согласие на помощника (Правовой контур) ────────────────────────────
     Помощник работает на зарубежной модели, поэтому без отдельного согласия
     вместо поля ввода стоит блок `#ai-consent`. Согласие даёт ТОЛЬКО «Да,
     согласен»: она пишет его на сервере (`cfg.aiConsentUrl`), и панель
     становится рабочей без перезагрузки.
     «Нет, не согласен» (`decline`) и «Включить помощника» (`reopen`) меняют
     только вид блока и отметку в браузере – на сервер не ходят вовсе: отказ
     нигде не хранится. Свёрнутость помнит localStorage (`DECLINED_KEY`), чтобы
     строка не разворачивалась на каждой задаче.
     Сервер отказывает и без нажатия (403, `ai_consent_required`): если
     согласие отозвали в другой вкладке, блок возвращается сам. */
  var DECLINED_KEY = 'weco_ai_declined';
  function rememberDeclined(on) {
    try {
      if (on) window.localStorage.setItem(DECLINED_KEY, '1');
      else window.localStorage.removeItem(DECLINED_KEY);
    } catch (e) { /* хранилище закрыто: блок просто откроется полным */ }
  }
  function wasDeclined() {
    try { return window.localStorage.getItem(DECLINED_KEY) === '1'; } catch (e) { return false; }
  }
  function bindConsent(t) {
    var box = t.$('ai-consent'), live = t.$('ai-live');
    if (!box || !live || !once(box)) return;
    var full = t.$('ai-consent-full'), off = t.$('ai-consent-off');
    var yes = t.$('ai-consent-yes'), no = t.$('ai-consent-no'), on = t.$('ai-consent-on');
    var err = t.$('ai-consent-err');
    function collapse() { if (full) full.hidden = true; if (off) off.hidden = false; }
    function expand() { if (off) off.hidden = true; if (full) full.hidden = false; }
    /* Отказ: строка вместо блока. Запроса к серверу нет и быть не должно. */
    function decline() { rememberDeclined(true); collapse(); if (on) on.focus({ preventScroll: true }); }
    /* «Включить помощника»: снова полный блок. Согласия это НЕ даёт. */
    function reopen() { rememberDeclined(false); expand(); if (yes) yes.focus({ preventScroll: true }); }
    /* Любой вход в помощника без согласия: блок полным и внимание на него. */
    function show() {
      live.hidden = true; box.hidden = false;
      rememberDeclined(false); expand();
      box.scrollIntoView({ block: 'nearest' });
      if (yes) yes.focus({ preventScroll: true });
    }
    t.consent = {
      needed: function () { return live.hidden; },
      show: show
    };
    if (!box.hidden && wasDeclined()) collapse();
    if (no) no.addEventListener('click', decline);
    if (on) on.addEventListener('click', reopen);
    if (!yes) return;
    yes.addEventListener('click', function () {
      if (!t.cfg.aiConsentUrl) return;
      yes.disabled = true;
      if (err) err.hidden = true;
      post(t.cfg.aiConsentUrl, {}).then(function (d) {
        if (d && d.ok) {
          rememberDeclined(false);
          box.hidden = true; live.hidden = false;
          if (window.weco.track) weco.track('ai_consent_given', { problem_id: t.cfg.problemId });
          if (t.chat) t.chat.focus();
          return;
        }
        throw new Error('no');
      }).catch(function () {
        yes.disabled = false;
        if (err) { err.textContent = 'Не получилось сохранить согласие, попробуйте ещё раз.'; err.hidden = false; }
      });
    });
  }

  /* ── Поле помощи: разговор с ИИ и проверка решения ─────────────────────
     Режимы «Теория / Как решать / Проверь решение» — свойство реплики
     (решение 15.09.2026). «Проверь решение» при доступной модели проверки —
     попытка (`/catalog/api/attempt/`, балл и шаги карточкой), иначе реплика
     чата в режиме проверки. Файлы держатся в браузере и уходят при отправке —
     туда, куда уходит реплика: к чату или к попытке. */
  function bindComposer(t) {
    var aiIn = t.$('ai-in'), aiText = t.$('ai-text'), aiSend = t.$('ai-send');
    if (!aiIn || !once(aiIn) || !aiText || !aiSend) return;
    var history = [];
    function uid() {
      return (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
        : 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function (c) {
          var r = Math.random() * 16 | 0;
          return (c === 'x' ? r : (r & 3 | 8)).toString(16);
        });
    }
    /* Беседа: из адреса (?thread= — переход с главной), иначе последняя ветка
       этой задачи из журнала (ниже), иначе новая (ADR 0182). */
    var urlThread = (location.search.match(/[?&]thread=([0-9a-f-]{36})/i) || [])[1];
    var thread = urlThread || uid();
    /* «Открыть в окне помощника» (карточка помощника): тот же разговор в окне.
       Номер беседы — только настоящий: из адреса, журнала или ответа сервера. */
    var threadReal = !!urlThread;
    function paintWin() {
      var win = t.$('win-link');
      if (!win) return;
      var base = t.cfg.assistantWindowUrl || '/assistant/';
      win.href = base + '?problem=' + encodeURIComponent(t.cfg.problemId)
        + (threadReal ? '&thread=' + encodeURIComponent(thread) : '');
    }
    paintWin();
    if (urlThread && t.tab) t.tab('ai');
    /* Пришли из разговора на главной: ссылка обратно, разговор там восстановит sessionStorage. */
    var usedEl = document.getElementById('help-used');
    if (urlThread && usedEl && !document.getElementById('help-back')) {
      var back = document.createElement('a');
      back.id = 'help-back'; back.className = 'help-back'; back.href = '/#ask';
      back.textContent = '← Назад к разговору на главной';
      usedEl.parentNode.appendChild(back);
    }
    /* Ссылки действий помощника: только свои адреса, текстом. */
    function actionLinks(box, actions) {
      (actions || []).forEach(function (a) {
        if (!a || !a.href || !/^\/(?!\/)/.test(a.href)) return;
        var l = document.createElement('a');
        l.className = 'ai-msg-act'; l.href = a.href; l.textContent = a.label || a.href;
        box.appendChild(document.createElement('br')); box.appendChild(l);
      });
    }
    /* Уточняющий вопрос и источники под ответом (22.12.2026): раньше карточка их не
       показывала, и сноски [1] висели без адреса. */
    function extras(box, d) {
      if (d.clarify) {
        var ask = document.createElement('div');
        ask.className = 'md-ask'; ask.textContent = d.clarify;
        box.appendChild(ask);
      }
      var src = window.weco.md.sources(d.sources);
      if (src) box.appendChild(src);
      actionLinks(box, d.actions);
    }
    var files = [];                          /* [{file, name}] — ещё не загружены */
    var quote = '', quoteSource = 'statement';  /* statement | reply («Ответить») | solution (шаг решения) */
    var clip = t.$('ai-clip'), fileIn = t.$('ai-file'), att = t.$('ai-att'), attStatus = t.$('ai-att-status');
    var quoteBox = t.$('ai-quote');

    /* Страницы работы (движок agent): уходят на сервер сразу, как в окне, и живут в разговоре.
       Тогда `files` — строки сервера {id, name, url}; иначе файлы ждут отправки в браузере. */
    var PAGES = t.cfg.filesUrl || '', loading = 0;
    var FILES_MAX = PAGES ? 10 : FILES_PER_TURN;
    function addPages(picked) {
      picked = Array.prototype.slice.call(picked || []);
      if (!picked.length) return;
      if (picked.length + files.length > FILES_MAX) { showFiles('За раз можно до 10 страниц.'); return; }
      loading++; showFiles('Загружаю');
      ready.then(function () {
        var form = new FormData();
        form.append('thread_id', thread);
        picked.forEach(function (f) { form.append('file', f); });
        return upload(PAGES, form);
      }).then(function (d) {
        loading--;
        if (d.error === 'ai_consent_required' && t.consent) t.consent.show();
        if (d.error) { showFiles(d.message || d.error); return; }
        d.files.forEach(function (f) { if (!files.some(function (x) { return x.id === f.id; })) files.push(f); });
        showFiles();
      }).catch(function () { loading--; showFiles('Файл не загрузился. Попробуй ещё раз.'); });
    }
    function dropFile(i) {
      var f = files.splice(i, 1)[0];
      showFiles();
      if (PAGES) post(PAGES + f.id + '/delete/', {}).catch(function () { /* останется неотправленной */ });
    }
    function showFiles(label) {
      if (!att) return;
      att.querySelectorAll('.ai-chip').forEach(function (c) { c.remove(); });
      files.forEach(function (f, i) {
        var chip = document.createElement('span');
        chip.className = 'ai-chip';
        var name = document.createElement('span'); name.className = 'ai-chip-name'; name.textContent = f.name;
        var x = document.createElement('button');
        x.type = 'button'; x.className = 'ai-chip-x'; x.setAttribute('aria-label', 'Убрать файл'); x.textContent = '×';
        x.addEventListener('click', function () { dropFile(i); });
        chip.appendChild(name);
        if (PAGES && i) {
          var up = document.createElement('button');
          up.type = 'button'; up.className = 'ai-chip-x'; up.textContent = '‹';
          up.setAttribute('aria-label', 'Поставить страницу ' + (i + 1) + ' раньше');
          up.addEventListener('click', function () { files.splice(i - 1, 0, files.splice(i, 1)[0]); showFiles(); });
          chip.appendChild(up);
        }
        chip.appendChild(x);
        att.appendChild(chip);
      });
      if (attStatus) { attStatus.textContent = label || ''; attStatus.hidden = !label; }
      att.hidden = !(files.length || label);
      if (clip) clip.disabled = files.length >= FILES_MAX;
    }
    function setQuote(text, source) {
      quote = String(text || '').replace(/\s+/g, ' ').trim().slice(0, QUOTE_MAX);
      quoteSource = source === 'reply' || source === 'solution' ? source : 'statement';
      if (!quoteBox) return;
      quoteBox.querySelector('.ai-quote-t').textContent = quote ? '«' + quote + '»' : '';
      quoteBox.hidden = !quote;
    }
    if (quoteBox) quoteBox.querySelector('button').addEventListener('click', function () { setQuote(''); });

    function fileLinks(list) {
      var box = document.createElement('div');
      box.className = 'ai-files';
      list.forEach(function (file) {
        var a = document.createElement('a');
        a.href = file.url; a.target = '_blank'; a.rel = 'noopener';
        if (PAGES || /^image\//.test(file.mime || '')) {
          var img = document.createElement('img');
          img.className = 'ai-thumb'; img.src = file.url; img.alt = file.name;
          a.appendChild(img);
        } else {
          a.textContent = file.name;
        }
        box.appendChild(a);
      });
      return box;
    }
    function bubble(mine, text, extra) {
      var el = document.createElement('div');
      el.className = 'ai-msg ' + (mine ? 'ai-msg--me' : 'ai-msg--ai');
      if (mine) {
        if (extra && extra.quote) {
          var q = document.createElement('div'); q.className = 'ai-msg-quote'; q.textContent = '«' + extra.quote + '»';
          el.appendChild(q);
        }
        var body = document.createElement('div'); body.textContent = text; el.appendChild(body);
        if (extra && extra.files && extra.files.length) el.appendChild(fileLinks(extra.files));
      } else if (text) {
        rich(el, text, extra && extra.sources);
      }
      return t.feed(el);
    }
    function typing() {
      var el = bubble(false, '');
      var dots = document.createElement('span');
      dots.className = 'typing';
      for (var i = 0; i < 3; i++) dots.appendChild(document.createElement('i'));
      el.appendChild(dots);
      return el;
    }
    function sync() {
      aiIn.classList.toggle('has-text', aiText.value.trim().length > 0);
      aiText.style.height = 'auto';
      /* ⚠️ Скрытая панель даёт scrollHeight = 0: высота прижималась к 24 px, и
         одна строка переполняла поле — вылезала толстая системная полоса
         (24.09.2026). Меряем только видимое поле; полоса — только когда
         текст выше потолка 120 px. */
      if (!aiText.scrollHeight) { aiText.style.height = ''; return; }
      aiText.style.height = Math.min(120, aiText.scrollHeight) + 'px';
      aiText.style.overflowY = aiText.scrollHeight > 120 ? 'auto' : 'hidden';
    }
    /* Загрузить выбранные файлы туда, куда уходит реплика; ответ — [{id,…}]. */
    function sendFiles(url, extra) {
      var done = [];
      return files.reduce(function (chain, f) {
        return chain.then(function () {
          var form = new FormData();
          form.append('file', f.file);
          if (extra) Object.keys(extra).forEach(function (k) { form.append(k, extra[k](done)); });
          return upload(url, form).then(function (d) {
            if (d.error === 'ai_consent_required' && t.consent) t.consent.show();
            if (d.error) throw new Error(d.message || 'Файл не принят.');
            done.push(d);
          });
        });
      }, Promise.resolve()).then(function () { return done; });
    }

    /* Ответ потоком (static/assistant/talk.js, движок agent). Пока он идёт, кнопка
       отправки останавливает его, а новая реплика ждёт: сервер отвечает по одной. */
    var live = null, firstNew = null;
    /* Разговор этой задачи известен, только когда пришла история: до этого реплика ждёт. */
    var ready = Promise.resolve();
    /* Чтение листа подтверждают один раз, у последнего ответа. */
    function viewOpts() {
      return {
        pick: function (x) { if (live) return false; streamed(x, 'free'); },
        read: function (text, fixed) {
          if (live) return false;
          streamed(fixed ? 'Исправил, теперь ищи ошибку' : 'Верно, ищи ошибку', 'free', null, text);
        }
      };
    }
    function sendButton(stop) {
      aiSend.classList.toggle('is-stop', stop);
      aiSend.setAttribute('aria-label', stop ? 'Остановить ответ' : 'Отправить');
    }
    function streamed(text, mode, again, reading) {
      if (live) return;
      if (loading) { showFiles('Страницы ещё загружаются. Отправь через пару секунд.'); return; }
      var q = again ? again.quote : quote, qs = again ? again.quote_source : quoteSource, own = again || reading ? [] : files.slice();
      t.root.querySelectorAll('#help-feed .rd-act').forEach(function (n) { n.remove(); });
      if (!again) {
        var mine = bubble(true, text, { quote: q, files: own });
        firstNew = firstNew || mine;
        setQuote('');
        if (!reading) { files = []; showFiles(); aiText.value = ''; sync(); }
      }
      var body = again || { problem_id: t.cfg.problemId, text: text, mode: mode, turn_uuid: uid(), quote: q, quote_source: qs,
                            reading: reading || '', attachment_refs: own.map(function (f) { return f.id; }) };
      var box = bubble(false, ''), view = window.weco.talk.view(box, viewOpts()), stopped = false;
      if (window.weco.track && !again) weco.track('chat_send', { problem_id: t.cfg.problemId, mode: mode, has_file: own.length > 0, files: own.length, quote: !!q });
      live = { stop: function () { stopped = true; } };
      sendButton(true);
      ready.then(function () {
        body.thread_id = body.thread_id || thread;
        live = window.weco.talk.run({ url: t.cfg.chatStreamUrl, stopUrl: t.cfg.chatStopUrl, token: csrf, body: body, view: view });
        if (stopped) live.stop();
        answered();
      });
      function over() { live = null; sendButton(false); }
      function retry(message) {
        var line = document.createElement('p'), b = document.createElement('button');
        line.className = 'tk-note'; line.textContent = message;
        b.type = 'button'; b.className = 'tk-choice'; b.textContent = 'Повторить';
        b.addEventListener('click', function () { if (live) return; box.remove(); streamed(text, mode, body); });
        box.appendChild(line); box.appendChild(b);
      }
      function answered() { live.done.then(function (x) {
        over();
        if (cur !== t) return;
        var d = x.d;
        if (d.error === 'ai_consent_required' && t.consent) { box.remove(); t.consent.show(); return; }
        if (d.quota_state) t.limit(d.quota_state.day_left);
        if (!x.ok) { view.cut(); retry(d.message || d.error || 'Помощник сейчас не ответил.'); return; }
        view.done(d);
        actionLinks(box, d.actions);
        if (d.thread_id) { thread = d.thread_id; threadReal = true; paintWin(); }
        t.reveal(box);
      }).catch(function () {
        over();
        if (cur !== t) return;
        view.cut();
        retry('Связь оборвалась. «Повторить» вернёт готовый ответ без новой траты.');
      }); }
    }

    function chat(text, mode) {
      if (!t.cfg.chatUrl) return;
      if (t.cfg.chatStreamUrl && window.weco.talk) { streamed(text, mode); return; }
      var own = files.slice(), q = quote, qs = quoteSource;
      showFiles(own.length ? 'Загружаем файл…' : '');
      var upl = own.length && t.cfg.chatUploadUrl
        ? sendFiles(t.cfg.chatUploadUrl, { problem_id: function () { return t.cfg.problemId; } })
        : Promise.resolve([]);
      files = []; setQuote(''); aiText.value = ''; sync();
      upl.then(function (uploaded) {
        showFiles();
        var shown = uploaded.map(function (d) { return { url: d.url, mime: d.mime, name: d.name || 'файл' }; });
        bubble(true, text, { quote: q, files: shown });
        var payload = { problem_id: t.cfg.problemId, message: text, mode: mode, thread: thread,
                        turn_uuid: uid(), history: history.slice(-HISTORY_LIMIT) };
        if (q) { payload.quote = q; payload.quote_source = qs; }
        if (uploaded.length) payload.attachment_ids = uploaded.map(function (d) { return d.id; });
        if (window.weco.track) weco.track('chat_send', { problem_id: t.cfg.problemId, mode: mode, has_file: uploaded.length > 0, files: uploaded.length, quote: !!q });
        var wait = typing();
        return post(t.cfg.chatUrl, payload).then(function (d) {
          if (d.error === 'ai_consent_required' && t.consent) { wait.remove(); t.consent.show(); return; }
          t.limit(d.error === 'limit' ? 0 : d.remaining);
          var reply = d.reply || d.message || 'Не получилось ответить, попробуйте ещё раз.';
          rich(wait, reply, d.sources);
          extras(wait, d);
          if (d.thread_id) thread = d.thread_id;
          threadReal = true;
          paintWin();
          t.reveal(wait);
          if (d.note) {
            var line = document.createElement('div');
            line.className = 'ai-msg-note';
            line.textContent = d.note;
            wait.appendChild(line);
          }
          history.push({ role: 'me', text: text }, { role: 'ai', text: reply });
          history = history.slice(-HISTORY_LIMIT);
        }).catch(function () { wait.textContent = 'Не получилось ответить, попробуйте ещё раз.'; });
      }).catch(function (err) { showFiles(); bubble(false, err.message || 'Не удалось загрузить файл, попробуйте ещё раз.'); });
    }

    function attempt(text) {
      var own = files.slice();
      if (!text && !own.length) { bubble(false, t.cfg.chatCheckEmpty || 'Напишите решение или приложите фото.'); return; }
      var busyCard = tpl(t.root, 'help-busy-tpl');
      files = []; setQuote(''); aiText.value = ''; sync(); showFiles();
      bubble(true, text || 'Решение на фото', {});
      if (busyCard) t.feed(busyCard);
      var upl = own.length && t.cfg.fileUrl
        ? sendFiles(t.cfg.fileUrl, { pending: function (done) { return done.map(function (d) { return d.id; }).join(','); } })
        : Promise.resolve([]);
      upl.then(function (uploaded) {
        return post(t.cfg.attemptUrl, { problem_id: t.cfg.problemId, text: text,
                                        file_ids: uploaded.map(function (d) { return d.id; }),
                                        solution_viewed_before: !!t.solutionViewedBefore });
      }).then(function (d) {
        if (busyCard) busyCard.remove();
        if (d.error === 'limit') t.limit(0);
        if (d.error === 'ai_consent_required' && t.consent) t.consent.show();
        if (d.error) { bubble(false, d.message || 'Проверка не удалась, попробуйте ещё раз.'); return; }
        var old = t.$('chk-holder'); if (old) old.removeAttribute('id');
        var card = document.createElement('div');
        card.className = 'feed-card feed-chk';
        card.id = 'chk-holder';
        /* Разметку результата рисует сервер тем же партиалом, что при открытии. */
        card.innerHTML = d.html;
        math(t.feed(card));
        t.submitted = true;
        t.limit(d.remaining);
      }).catch(function (err) {
        if (busyCard) busyCard.remove();
        bubble(false, (err && err.message) || 'Не удалось отправить решение, попробуйте ещё раз.');
      });
    }

    function send(mode, fallback) {
      var text = aiText.value.trim();
      if (mode === 'check' && t.cfg.attemptUrl && !PAGES) { attempt(text); return; }
      if (mode === 'check' && !text && !files.length) { bubble(false, t.cfg.chatCheckEmpty); return; }
      text = text || fallback || (PAGES && files.length ? 'Посмотри моё решение и найди первую ошибку' : '');
      if (!text) return;
      chat(text, mode);
    }
    /* Без согласия на помощника любой вход в него (плитка «Спросить ИИ», «про
       этот пункт», «почему так», «Обсудить с ИИ») только показывает блок
       согласия: поле ввода не открывается и запрос не уходит.
       Каждый вход сначала открывает вкладку ИИ (карточка помощника): и поле,
       и блок согласия живут в ней. */
    function blocked() {
      if (t.tab) t.tab('ai');
      if (t.consent && t.consent.needed()) { t.consent.show(); return true; }
      return false;
    }
    t.chat = {
      send: function (text) { if (blocked()) return; aiText.value = text; send('free'); },
      focus: function () { if (blocked()) return; aiText.focus({ preventScroll: true }); },
      prefill: function (prefix, q, source) {
        if (blocked()) return;
        if (q !== undefined) setQuote(q, source);
        if (prefix && aiText.value.indexOf(prefix) !== 0) aiText.value = prefix + aiText.value;
        sync();
        aiText.focus({ preventScroll: true });
        aiText.setSelectionRange(aiText.value.length, aiText.value.length);
      },
      quote: setQuote
    };
    /* Разговор переживает перезагрузку и смену задачи: свои реплики по этой
       задаче из журнала `ChatTurn` — в ленту до новых карточек. */
    if (t.cfg.chatHistoryUrl) {
      ready = fetch(t.cfg.chatHistoryUrl, { credentials: 'same-origin' })
        .then(function (r) { return r.ok ? r.json() : { turns: [] }; })
        .then(function (d) {
          if (cur !== t || !(d.turns || []).length) return;
          (d.turns || []).forEach(function (turn, i) {
            var asked = bubble(true, turn.message, { files: turn.attachments, quote: turn.quote });
            var old = bubble(false, turn.reply, { sources: turn.sources });
            /* Спросили раньше, чем пришла история: старые реплики встают выше новой. */
            if (firstNew) [asked, old].forEach(function (n) { if (n) firstNew.parentNode.insertBefore(n, firstNew); });
            if (old) {
              if ((turn.tasks || []).length || turn.choices || turn.reading) {
                old.textContent = '';
                window.weco.talk.view(old, i === d.turns.length - 1 && !firstNew ? viewOpts() : {}).done(turn);
                actionLinks(old, turn.actions);
              } else extras(old, turn);
            }
            if (turn.thread && !urlThread) { thread = turn.thread; threadReal = true; }
            history.push({ role: 'me', text: turn.message }, { role: 'ai', text: turn.reply });
          });
          history = history.slice(-HISTORY_LIMIT);
          paintWin();
        })
        .catch(function () { /* без истории поле работает как раньше */ });
    }
    aiText.addEventListener('input', sync);
    aiText.addEventListener('focus', sync);
    aiText.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send('free'); } });
    aiSend.addEventListener('click', function () { if (live) live.stop(); else send('free'); });
    var sug = t.$('ai-sug');
    if (sug) sug.querySelectorAll('[data-mode]').forEach(function (b) {
      b.addEventListener('click', function () { send(b.getAttribute('data-mode'), b.getAttribute('data-prompt')); });
    });
    if (clip && fileIn) {
      clip.addEventListener('click', function () { fileIn.click(); });
      fileIn.addEventListener('change', function () {
        var picked = Array.prototype.slice.call(fileIn.files || []);
        fileIn.value = '';
        if (PAGES) { addPages(picked); return; }
        var room = FILES_PER_TURN - files.length;
        if (picked.length > room) {
          bubble(false, 'Не больше трёх файлов к одной реплике.');
          picked = picked.slice(0, Math.max(0, room));
        }
        picked.forEach(function (f) { files.push({ file: f, name: f.name }); });
        showFiles();
      });
    }
    if (PAGES) {
      var panel = t.root.querySelector('.help-panel');
      aiText.addEventListener('paste', function (e) {
        var got = (e.clipboardData && e.clipboardData.files) || [];
        if (got.length) { e.preventDefault(); addPages(got); }
      });
      if (once(panel)) {
        panel.addEventListener('dragover', function (e) { if (e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types, 'Files') >= 0) e.preventDefault(); });
        panel.addEventListener('drop', function (e) {
          if (!e.dataTransfer || !e.dataTransfer.files.length) return;
          e.preventDefault();
          if (blocked()) return;
          addPages(e.dataTransfer.files);
        });
      }
    }
    stepify(t);
    sync();
  }

  /* «Спросить ИИ про этот шаг» (22.12.2026): решение в карточке помощника делится на шаги.
     Шаг — абзац, пункт списка или кусок между пустыми строками; в банке отдельных шагов нет.
     Кнопка ставит текст шага цитатой в поле, вопрос пишет ученик. */
  var STEP_MIN = 25;
  function stepify(t) {
    var zone = t.$('sol-feed');
    if (!zone || !t.chat) return;
    zone.querySelectorAll('.sol-body .math-content').forEach(function (box) {
      if (!once(box)) return;
      var blank = box.querySelector('br + br') !== null, groups = [], run = [];
      function flush() { if (run.length) groups.push(run); run = []; }
      function walk(parent) {
        Array.prototype.slice.call(parent.childNodes).forEach(function (n, i, all) {
          if (n.nodeType === 1 && /^(OL|UL)$/.test(n.tagName)) { flush(); Array.prototype.forEach.call(n.children, function (li) { groups.push(li); }); return; }
          if (n.nodeType === 1 && /^(P|DIV|TABLE|FIGURE|BLOCKQUOTE|PRE|H[1-6])$/.test(n.tagName)) { flush(); groups.push(n); return; }
          if (n.nodeName === 'BR') {
            var next = all.slice(i + 1).filter(function (x) { return x.nodeType !== 3 || x.data.trim(); })[0];
            if (!blank || (next && next.nodeName === 'BR')) { flush(); return; }
            if (!run.length) return;
          }
          run.push(n);
        });
      }
      walk(box); flush();
      groups.forEach(function (g) {
        var node = g;
        if (Array.isArray(g)) {
          node = document.createElement('div');
          g[0].parentNode.insertBefore(node, g[0]);
          g.forEach(function (n) { node.appendChild(n); });
        }
        if (plainText(node).length < STEP_MIN || node.tagName === 'TABLE' || node.tagName === 'FIGURE') return;
        node.classList.add('sol-step');
        var b = document.createElement('button');
        b.type = 'button'; b.className = 'sol-ask'; b.textContent = 'Спросить ИИ про этот шаг';
        b.addEventListener('click', function (e) {
          e.stopPropagation();
          var copy = node.cloneNode(true); copy.querySelector('.sol-ask').remove();
          if (window.weco.stol && weco.stol.openPanel) weco.stol.openPanel('help');
          t.chat.prefill('', plainText(copy), 'solution');
        });
        node.appendChild(b);
        /* Без мыши кнопка появляется по нажатию на шаг. */
        node.addEventListener('click', function () {
          zone.querySelectorAll('.sol-step.is-on').forEach(function (x) { if (x !== node) x.classList.remove('is-on'); });
          node.classList.toggle('is-on');
        });
      });
      /* Пустые строки между шагами заменяет отступ. */
      if (blank) Array.prototype.forEach.call(box.querySelectorAll('br'), function (br) { if (br.parentNode === box) br.remove(); });
    });
  }

  /* ── Тест как игра (этап 7, README §5): выбор, всё-или-ничего, разбор ─── */
  function bindTest(t) {
    var tq = t.$('tq'), tcfg = t.cfg.test;
    if (!once(tq) || !tcfg || !tcfg.checkUrl) return;
    var opts = Array.prototype.slice.call(tq.querySelectorAll('.opt'));
    var sel = [], tried = [], mode = 'play', attempt = 1, correct = null, count = null, busy = false;
    var msgWrong = t.$('msg-wrong'), msgOk = t.$('msg-ok'), msgShow = t.$('msg-show'), cnt = t.$('msg-cnt');
    var rowPlay = t.$('row-play'), rowDone = t.$('row-done'), expl = t.$('expl'), tryEl = t.$('tq-try');
    var checkBtn = t.$('check-btn'), why = t.$('check-why'), revealBtn = t.$('reveal-btn');
    var againBtn = t.$('again-btn'), askWhy = t.$('ask-why'), okSub = t.$('ok-sub'), showLabels = t.$('show-labels');
    function nth(n) { return (n === 2 ? 'со ' : 'с ') + n + '-й попытки'; }
    function isDone() { return mode === 'solved' || mode === 'revealed'; }
    function render() {
      var done = isDone();
      opts.forEach(function (o) {
        var l = o.getAttribute('data-l'), on = sel.indexOf(l) >= 0, was = tried.indexOf(l) >= 0;
        o.setAttribute('aria-pressed', on ? 'true' : 'false');
        o.classList.remove('is-hit', 'is-wrong', 'is-missed', 'is-skip', 'is-tried');
        /* Ошибочный вариант одиночного теста второй раз не выбирается (README §5). */
        o.disabled = done || was;
        var note = o.querySelector('.opt-note');
        note.textContent = '';
        if (done && correct) {
          var right = correct.indexOf(l) >= 0;
          if (right && (on || mode === 'revealed')) { o.classList.add('is-hit'); note.textContent = 'верно'; }
          else if (on || was) { o.classList.add('is-wrong'); note.textContent = 'вы выбирали'; }
          else if (right) { o.classList.add('is-missed'); note.textContent = 'надо было выбрать'; }
          else { o.classList.add('is-skip'); }
        } else if (was) {
          o.classList.add('is-tried'); note.textContent = 'не то';
        }
      });
      msgWrong.classList.toggle('is-on', mode === 'wrong');
      msgOk.classList.toggle('is-on', mode === 'solved');
      msgShow.classList.toggle('is-on', mode === 'revealed');
      rowPlay.hidden = done;
      rowDone.hidden = !done;
      if (expl) { expl.classList.toggle('is-on', done); if (done) math(expl); }
      checkBtn.disabled = !sel.length || busy;
      tryEl.textContent = 'попытка ' + attempt;
      if (mode === 'solved') okSub.textContent = 'Верно ' + nth(attempt);
      cnt.hidden = !(mode === 'wrong' && count !== null);
      if (!cnt.hidden) cnt.textContent = 'верных вариантов: ' + count;
      if (askWhy) askWhy.setAttribute('data-ask', correct ? 'Объясни, почему в этом тесте верно именно: ' + correct.join(', ') : '');
    }
    function fail(text) { why.textContent = text; why.hidden = false; }
    function toggle(l) {
      if (isDone() || busy || tried.indexOf(l) >= 0) return;
      var i = sel.indexOf(l);
      if (!tcfg.multi) { sel = i >= 0 ? [] : [l]; }
      else if (i >= 0) { sel.splice(i, 1); }
      else { sel.push(l); }
      if (mode === 'wrong') mode = 'play';
      why.hidden = true;
      render();
    }
    function shake() { tq.classList.remove('is-shake'); void tq.offsetWidth; tq.classList.add('is-shake'); }
    function check() {
      if (!sel.length || isDone() || busy) return;
      busy = true;
      render();
      post(tcfg.checkUrl, { labels: sel.slice() })
        .then(function (d) {
          if (d.error) { fail(d.message || 'Не удалось проверить, попробуйте ещё раз.'); return; }
          attempt = d.attempt;
          if (window.weco.track) weco.track('test_answer', { problem_id: t.cfg.problemId, correct: !!d.correct, attempt: d.attempt });
          if (d.correct) {
            mode = 'solved';
            correct = sel.slice();
          } else {
            mode = 'wrong';
            if (!tcfg.multi) tried.push(sel[0]);
            sel = [];
            attempt = d.attempt + 1;
            count = (d.correct_count === undefined || d.correct_count === null) ? null : d.correct_count;
            shake();
          }
          document.dispatchEvent(new CustomEvent('weco:progress', { detail: d }));
        })
        .catch(function () { fail('Не удалось проверить, попробуйте ещё раз.'); })
        .then(function () { busy = false; render(); });
    }
    function reveal() {
      if (isDone() || busy) return;
      /* Верный вариант — это ответ: гостю приглашение (ADR 0129). */
      if (t.cfg.guest) {
        if (window.weco.stol && weco.stol.openPanel) weco.stol.openPanel('help');
        if (t.invite) t.invite();
        return;
      }
      busy = true;
      post(tcfg.revealUrl, {})
        .then(function (d) {
          if (!d.correct_labels) return;
          correct = d.correct_labels.slice();
          mode = 'revealed';
          showLabels.textContent = correct.join(', ');
          /* Ничего не отмечали — нечего «видеть ниже» (аудит 19.12). */
          var tail = t.$('show-tail');
          if (tail) tail.hidden = !(sel.length || tried.length);
          document.dispatchEvent(new CustomEvent('weco:progress', { detail: d }));
        })
        .catch(function () {})
        .then(function () { busy = false; render(); });
    }
    function again() {
      sel = []; tried = []; attempt = 1; mode = 'play'; correct = null; count = null;
      why.hidden = true;
      render();
    }
    opts.forEach(function (o) { o.addEventListener('click', function () { toggle(o.getAttribute('data-l')); }); });
    checkBtn.addEventListener('click', check);
    revealBtn.addEventListener('click', reveal);
    againBtn.addEventListener('click', again);
    t.test = {
      reveal: reveal,
      key: function (e) {
        var key = (e.key || '').toLowerCase();
        var idx = /^[1-9]$/.test(key) ? parseInt(key, 10) - 1 : tcfg.labels.indexOf(key);
        if (idx >= 0 && idx < opts.length) { toggle(opts[idx].getAttribute('data-l')); return true; }
        if (e.key === 'Enter' && !rowPlay.hidden) { check(); return true; }
        return false;
      }
    };
    render();
  }

  /* «Теги · N»: список раскрывается строкой ниже, кнопка стоит на месте,
     меняется только стрелка (24.09.2026). */
  function bindTags(t) {
    var btn = t.root.querySelector('.pp-tags-btn'), list = t.$('pp-tags-list');
    if (!btn || !list || !once(btn)) return;
    btn.addEventListener('click', function () {
      var open = btn.getAttribute('aria-expanded') !== 'true';
      btn.setAttribute('aria-expanded', open ? 'true' : 'false');
      list.hidden = !open;
    });
  }

  /* ── Совет помощи один раз, дальше ⓘ у слова «Помощь» ──────────────────
     Решение владельца 24.09.2026. Сервер рисует и карточку, и ⓘ скрытыми —
     без мигания; здесь открывается одно из двух. Прочтением считается только
     «Понятно»: взял подсказку сразу — карточка уходит вместе с лестницей и
     покажется на следующей задаче. Помнит браузер ученика (`localStorage`),
     в приватном окне хранилища может не быть — тогда совет просто
     показывается снова. */
  var TIP_KEY = 'weco_help_tip_seen';
  function tipSeen() {
    try { return !!window.localStorage.getItem(TIP_KEY); } catch (e) { return false; }
  }
  var tipPop = null;       /* открытая всплывающая подсказка ⓘ: { btn, pop, via } */
  function closeTipPop() {
    if (!tipPop) return;
    tipPop.pop.hidden = true;
    tipPop.btn.setAttribute('aria-expanded', 'false');
    tipPop = null;
  }
  function openTipPop(btn, pop, via) {
    if (tipPop && tipPop.pop !== pop) closeTipPop();
    pop.hidden = false;
    btn.setAttribute('aria-expanded', 'true');
    tipPop = { btn: btn, pop: pop, via: via };
  }
  function bindTip(t) {
    closeTipPop();         /* задачу подменили — подсказка прежней ушла с разметкой */
    var card = t.$('help-tipcard'), info = t.$('help-info'), pop = t.$('help-info-pop');
    var seen = tipSeen();
    if (card) card.hidden = seen;
    if (info) info.hidden = !seen;
    var ok = t.$('help-tip-ok');
    if (ok && once(ok)) ok.addEventListener('click', function () {
      try { window.localStorage.setItem(TIP_KEY, '1'); } catch (e) { /* приватное окно */ }
      if (card) card.hidden = true;
      if (info) info.hidden = false;
    });
    if (!info || !pop || !once(info)) return;
    info.addEventListener('pointerenter', function (e) {
      if (e.pointerType === 'mouse' && !tipPop) openTipPop(info, pop, 'hover');
    });
    info.addEventListener('pointerleave', function (e) {
      if (e.pointerType === 'mouse' && tipPop && tipPop.pop === pop) closeTipPop();
    });
    /* Палец и клавиатура: нажатие открывает и закрывает. Мышь уже открыла
       наведением — нажатие подсказку не гасит. */
    info.addEventListener('click', function () {
      if (tipPop && tipPop.pop === pop) {
        if (tipPop.via === 'hover') { tipPop.via = 'click'; return; }
        closeTipPop();
      } else openTipPop(info, pop, 'click');
    });
  }
  /* Esc и клик мимо закрывают подсказку ⓘ. Перехват на `window` до слушателей
     «Стола»: первый Esc гасит подсказку, а не выходит из фокуса. */
  window.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && tipPop) { closeTipPop(); e.stopPropagation(); }
  }, true);
  document.addEventListener('click', function (e) {
    if (tipPop && !tipPop.btn.contains(e.target)) closeTipPop();
  });

  /* ── Вход: одна задача на экране, узлы ищутся внутри неё ─────────────── */
  function init(root) {
    root = root || document;
    var cfgEl = root.querySelector('.stol-cfg');
    if (!cfgEl) { cur = null; return null; }
    var t = { root: root, cfg: JSON.parse(cfgEl.textContent), submitted: false, solutionViewedBefore: false };
    t.$ = function (id) { return root.querySelector('#' + id); };
    t.say = function (text) { if (text && t.feed) { var p = document.createElement('p'); p.className = 'feed-card feed-err'; p.textContent = text; t.feed(p); } };
    t.step = function (what) { step(t, what); };
    /* Строка лимита ИИ (решение владельца 24.09.2026): счётчик общий на чат и
       проверку; видна, когда осталось не больше `limitWarnAt`. */
    t.limit = function (n) {
      var line = t.$('sv-limit'), num = t.$('sv-remaining');
      if (!line || !num || n === undefined || n === null) return;
      num.textContent = n;
      line.hidden = n > t.cfg.limitWarnAt && !t.cfg.assistantCard;
    };
    cur = t;
    bindBar(t);
    bindTags(t);
    bindHow(t);
    bindSeg(t);
    bindGrip(t);
    bindHelp(t);
    bindTip(t);
    bindConsent(t);
    bindComposer(t);
    bindTest(t);
    return t;
  }

  /* ── Общие для документа слушатели — один раз на страницу ─────────────── */
  /* Меню задачи на телефоне закрывается тапом мимо. */
  document.addEventListener('click', function (e) {
    if (e.target.closest('.tb-menu')) return;
    Array.prototype.forEach.call(document.querySelectorAll('.tb-menu-pop'), function (p) { p.hidden = true; });
  });
  document.addEventListener('click', function (e) {
    if (!cur) return;
    var ask = e.target.closest('[data-ask]');
    if (ask && cur.chat && ask.dataset.ask) { if (weco.stol && weco.stol.openPanel) weco.stol.openPanel('help'); cur.chat.send(ask.dataset.ask); return; }
    /* «Спросить ИИ про этот пункт»: цитата пункта и «Пункт б): » в поле. */
    var part = e.target.closest('[data-ask-part]');
    if (part && cur.chat) {
      var li = part.closest('.part');
      if (weco.stol && weco.stol.openPanel) weco.stol.openPanel('help');
      cur.chat.prefill('Пункт ' + li.getAttribute('data-part-label') + ': ', plainText(li.querySelector('.math-content')));
      return;
    }
    /* Телефон и полоска помощи зовут те же ступени, что и лестница. */
    var btn = e.target.closest('[data-phone], [data-help-open]');
    if (btn) cur.step(btn.getAttribute('data-phone') || btn.getAttribute('data-help-open'));
  });
  /* Клавиатура теста: 1–9 и буквы меток выбирают, Enter проверяет; в полях молчим. */
  document.addEventListener('keydown', function (e) {
    if (!cur || !cur.test) return;
    var el = e.target;
    if (el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT' || el.isContentEditable)) return;
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    if (cur.test.key(e)) e.preventDefault();
  });

  /* «Обсудить с ИИ»: выделил фрагмент условия — тёмная кнопка у выделения,
     цитата до 300 знаков уходит в реплику (README §3). «Ответить» (24.09.2026,
     как в ChatGPT и Claude): то же на фрагменте ответа помощника — цитата
     уходит с пометкой «ответ помощника» (`quote_source: reply`). */
  var pop = null;
  function hidePop() { if (pop) pop.hidden = true; }
  function selectionHit() {
    var s = window.getSelection();
    if (!s || s.isCollapsed || !s.rangeCount) return null;
    var node = s.anchorNode && (s.anchorNode.nodeType === 1 ? s.anchorNode : s.anchorNode.parentElement);
    if (!node || !node.closest) return null;
    var source = node.closest('#stol-center .stm') ? 'statement'
      : node.closest('#help-feed .ai-msg--ai') ? 'reply' : '';
    if (!source) return null;
    var box = document.createElement('div');
    box.appendChild(s.getRangeAt(0).cloneContents());
    var text = plainText(box);
    return text.length >= 2 ? { text: text, source: source, rect: s.getRangeAt(0).getBoundingClientRect() } : null;
  }
  document.addEventListener('mouseup', function () {
    setTimeout(function () {
      var hit = cur && cur.chat ? selectionHit() : null;
      if (!hit) { hidePop(); return; }
      if (!pop) {
        pop = document.createElement('button');
        pop.type = 'button';
        pop.className = 'ask-pop';
        pop.addEventListener('mousedown', function (e) { e.preventDefault(); });
        pop.addEventListener('click', function () {
          var h = selectionHit();
          hidePop();
          if (!h || !cur || !cur.chat) return;
          if (weco.stol && weco.stol.openPanel) weco.stol.openPanel('help');
          cur.chat.prefill('', h.text, h.source);
        });
        document.body.appendChild(pop);
      }
      pop.textContent = hit.source === 'reply' ? 'Ответить' : 'Обсудить с ИИ';
      pop.hidden = false;
      pop.style.left = Math.max(8, hit.rect.left + hit.rect.width / 2 - 70 + window.scrollX) + 'px';
      pop.style.top = (hit.rect.top + window.scrollY - 44) + 'px';
    }, 0);
  });
  document.addEventListener('mousedown', function (e) { if (pop && e.target !== pop) hidePop(); });

  weco.stolTask = { init: init, current: function () { return cur; } };
})();
