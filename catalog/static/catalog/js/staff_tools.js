/* Режимы только для сотрудников (R8/R9, 20.12.2026): «Проверить по источнику» и
   «Показать фрагмент». Разметка — catalog/stol/_staff_tools.html, права, флаги и тур
   проверяет сервер. Делегирование на document: работает и после подмены задачи. */
(function () {
  'use strict';
  var csrf = function () { return (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || ''; };
  var STATUS = { found: 'найдено в документе', clarify: 'нужно уточнение', other_year: 'другой сезон',
    conflict: 'документ изменился, ответ закрыт', offline: 'документ не открылся', unknown: 'не подтверждено',
    archive: 'архивная запись' };

  function show(box, parts, isError) {
    box.textContent = '';
    box.hidden = false;
    box.classList.toggle('is-error', !!isError);
    parts.forEach(function (p) { if (p) box.appendChild(p); });
  }
  function el(tag, text, attrs) {
    var n = document.createElement(tag);
    if (text) n.textContent = text;
    Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    return n;
  }
  function post(url, body, isForm) {
    var headers = { 'X-CSRFToken': csrf(), 'X-Requested-With': 'XMLHttpRequest' };
    if (!isForm) headers['Content-Type'] = 'application/json';
    return fetch(url, { method: 'POST', credentials: 'same-origin', headers: headers,
                        body: isForm ? body : JSON.stringify(body) })
      .then(function (r) { return r.json().then(function (j) { j._status = r.status; return j; }); });
  }

  function source(root) {
    var out = root.querySelector('[data-src-out]');
    var q = root.querySelector('[data-src-q]').value;
    show(out, [el('span', 'Открываю документ…')]);
    var box = root.closest('[data-staff-tools]');
    post('/catalog/api/assistant/source-check/', { q: q, problem_id: box ? box.getAttribute('data-problem') : '' }).then(function (j) {
      if (j.error) return show(out, [el('span', j.error)], true);
      var parts = [el('p', j.note || '')];
      if (j.url && /^https:\/\//.test(j.url)) {
        parts.push(el('a', j.evidence || j.url, { href: j.url, target: '_blank', rel: 'noopener noreferrer' }));
      }
      (j.links || []).forEach(function (l) {
        if (l && /^https:\/\//.test(l.url || '')) {
          parts.push(el('br'));
          parts.push(el('a', l.title || l.url, { href: l.url, target: '_blank', rel: 'noopener noreferrer' }));
        }
      });
      var meta = 'Статус: ' + (STATUS[j.status] || j.status);
      if (j.season) meta += ' · сезон ' + j.season;
      if (j.checked_at) meta += ' · проверено ' + new Date(j.checked_at).toLocaleString('ru-RU');
      parts.push(el('small', meta));
      show(out, parts);
    }).catch(function () { show(out, [el('span', 'Не удалось проверить. Попробуй позже.')], true); });
  }

  var tokens = new WeakMap();
  function fragRead(root) {
    var file = root.querySelector('[data-frag-file]').files[0];
    var out = root.querySelector('[data-frag-out]');
    var seen = root.querySelector('[data-frag-seen]');
    if (!file) return show(out, [el('span', 'Выбери картинку с фрагментом.')], true);
    var form = new FormData();
    form.append('problem_id', root.closest('[data-staff-tools]').getAttribute('data-problem'));
    form.append('kind', 'line');
    form.append('image', file);
    show(out, [el('span', 'Читаю фрагмент…')]);
    post('/catalog/api/assistant/fragment/read/', form, true).then(function (j) {
      if (j.error) return show(out, [el('span', j.error)], true);
      tokens.set(root, { token: j.token, fixed: false });
      var input = root.querySelector('[data-frag-text]');
      input.value = j.text || '';
      input.readOnly = !!j.text;
      seen.hidden = false;
      show(out, [el('span', j.text ? 'Сверь запись с листом. Если цифры другие, нажми «Исправить».'
                                   : 'Не прочитал уверенно. Нажми «Исправить» и впиши число сам.'),
                 el('small', 'Распознавание: ' + j.provider + ', ' + j.ms + ' мс, ' + j.rub + ' ₽')]);
    }).catch(function () { show(out, [el('span', 'Не удалось прочитать фрагмент.')], true); });
  }
  function fragFix(root) {
    var input = root.querySelector('[data-frag-text]');
    var st = tokens.get(root);
    if (!st) return;
    st.fixed = true;
    input.readOnly = false;
    input.value = '';
    input.focus();
  }
  function fragCheck(root) {
    var st = tokens.get(root);
    var out = root.querySelector('[data-frag-out]');
    if (!st) return show(out, [el('span', 'Сначала покажи фрагмент.')], true);
    var branch = root.querySelector('[data-frag-branch]');
    var body = { token: st.token, verdict: st.fixed ? 'fix' : 'ok',
                 text: root.querySelector('[data-frag-text]').value };
    if (branch) body.branch = branch.value;
    tokens.delete(root);
    show(out, [el('span', 'Проверяю шаг…')]);
    post('/catalog/api/assistant/fragment/check/', body).then(function (j) {
      if (j.error) return show(out, [el('span', j.error)], true);
      show(out, [el('p', j.reply || ''), el('small', 'Проверено: «' + j.fragment.line + '»' +
               (j.fragment.branch ? ', участок ' + (branch.options[branch.selectedIndex] || {}).text : '') +
               '. Чтобы проверить ещё раз, покажи фрагмент заново.')]);
    }).catch(function () { show(out, [el('span', 'Не удалось проверить шаг.')], true); });
  }

  document.addEventListener('click', function (ev) {
    var t = ev.target.closest('[data-src-go],[data-frag-read],[data-frag-ok],[data-frag-fix]');
    if (!t) return;
    var src = t.closest('[data-staff-source]');
    var frag = t.closest('[data-staff-fragment]');
    if (t.hasAttribute('data-src-go') && src) source(src);
    else if (t.hasAttribute('data-frag-read') && frag) fragRead(frag);
    else if (t.hasAttribute('data-frag-fix') && frag) fragFix(frag);
    else if (t.hasAttribute('data-frag-ok') && frag) fragCheck(frag);
  });
})();
