/* Новый стиль раздела «Олимпиады»: мелкое поведение без перезагрузки.
   Всё работает и без этого файла — формы и ссылки остаются обычными. */
(function () {
  'use strict';

  // Звезда «в мои олимпиады»: POST той же формы, ответ JSON (views.follow).
  document.addEventListener('submit', function (e) {
    var form = e.target.closest('[data-o2-follow]');
    if (!form || !window.fetch) return;
    e.preventDefault();
    var btn = form.querySelector('button');
    var on = btn.getAttribute('aria-pressed') === 'true';
    var data = new FormData(form);
    data.set('action', on ? 'remove' : 'add');
    btn.disabled = true;
    // Не form.action: у отмеченной звезды в форме есть поле name="action",
    // и form.action отдаёт это поле, а не адрес (запрос уходил на
    // /olympiads/[object HTMLInputElement] и падал в 404).
    fetch(form.getAttribute('action'), {method: 'POST', body: data, credentials: 'same-origin',
                        headers: {'X-Requested-With': 'fetch'}})
      .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
      .then(function (res) {
        var now = !!res.followed;
        btn.setAttribute('aria-pressed', now ? 'true' : 'false');
        btn.setAttribute('data-tip', btn.getAttribute(now ? 'data-tip-on' : 'data-tip-off') || '');
        var label = btn.getAttribute('aria-label') || '';
        var name = label.slice(label.indexOf(':') + 1).trim();
        btn.setAttribute('aria-label', (now ? 'Убрать из моих олимпиад: ' : 'Добавить в мои олимпиады: ') + name);
        var hidden = form.querySelector('input[name="action"]');
        if (now && !hidden) {
          hidden = document.createElement('input');
          hidden.type = 'hidden'; hidden.name = 'action'; hidden.value = 'remove';
          form.appendChild(hidden);
        } else if (!now && hidden) {
          hidden.remove();
        }
      })
      .catch(function () { form.submit(); })
      .then(function () { btn.disabled = false; });
  });

  // Выпадающий список, который сам уходит по адресу (сезон, регион).
  document.addEventListener('change', function (e) {
    var sel = e.target.closest('select[data-o2-go]');
    if (sel && sel.value) window.location.href = sel.value;
  });

  // Окно «Как будете решать?»: открыть у кнопки, закрыть по Esc и кликом вне.
  document.addEventListener('click', function (e) {
    var opener = e.target.closest('[data-o2-pop]');
    var openPop = document.querySelector('.o2-pop:not([hidden])');
    if (opener) {
      var pop = document.getElementById(opener.getAttribute('data-o2-pop'));
      if (!pop) return;
      e.preventDefault();
      var show = pop.hasAttribute('hidden');
      if (openPop && openPop !== pop) closePop(openPop);
      if (show) {
        pop.removeAttribute('hidden');
        opener.setAttribute('aria-expanded', 'true');
        var first = pop.querySelector('input:checked, input, button');
        if (first) first.focus();
      } else {
        closePop(pop);
      }
      return;
    }
    if (openPop && !e.target.closest('.o2-pop')) closePop(openPop);
  });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    var openPop = document.querySelector('.o2-pop:not([hidden])');
    if (openPop) { closePop(openPop); }
  });
  function closePop(pop) {
    pop.setAttribute('hidden', '');
    var opener = document.querySelector('[data-o2-pop="' + pop.id + '"]');
    if (opener) { opener.setAttribute('aria-expanded', 'false'); opener.focus(); }
  }

  // Переключатель «класс» у графиков: показывает одну панель из нескольких.
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-o2-seg]');
    if (!b) return;
    var group = b.getAttribute('data-o2-seg');
    document.querySelectorAll('[data-o2-seg="' + group + '"]').forEach(function (x) {
      x.setAttribute('aria-pressed', x === b ? 'true' : 'false');
    });
    document.querySelectorAll('[data-o2-pane="' + group + '"]').forEach(function (p) {
      p.hidden = p.getAttribute('data-key') !== b.getAttribute('data-key');
    });
  });
})();
