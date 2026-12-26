/* Съёмка решения с телефона: выбрать страницы, убрать лишнюю, отправить одним запросом. */
(function () {
  'use strict';
  var MAX = 10, pages = [];
  var $ = function (id) { return document.getElementById(id); };
  var form = $('ph-form'), send = $('ph-send'), err = $('ph-err');
  function say(text) { err.textContent = text || ''; err.hidden = !text; }
  function draw() {
    $('ph-list').textContent = '';
    pages.forEach(function (p, i) {
      var li = document.createElement('li'), img = document.createElement('img'), name = document.createElement('span'), x = document.createElement('button');
      img.src = p.url; img.alt = ''; name.textContent = 'Страница ' + (i + 1);
      x.type = 'button'; x.textContent = '×'; x.setAttribute('aria-label', 'Убрать страницу ' + (i + 1));
      x.addEventListener('click', function () { URL.revokeObjectURL(p.url); pages.splice(i, 1); draw(); });
      li.appendChild(img); li.appendChild(name); li.appendChild(x); $('ph-list').appendChild(li);
    });
    send.disabled = !pages.length;
    $('ph-add').hidden = pages.length >= MAX;
  }
  $('ph-file').addEventListener('change', function () {
    say('');
    Array.prototype.forEach.call(this.files, function (f) { if (pages.length < MAX) pages.push({file: f, url: URL.createObjectURL(f)}); });
    this.value = ''; draw();
  });
  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var body = new FormData();
    pages.forEach(function (p) { body.append('file', p.file); });
    send.disabled = true; send.textContent = 'Отправляю'; say('');
    fetch(location.pathname, {method: 'POST', body: body, credentials: 'same-origin',
                              headers: {'X-CSRFToken': form.querySelector('[name=csrfmiddlewaretoken]').value}})
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { return {ok: r.ok, d: d}; }); })
      .then(function (x) {
        if (x.ok) { form.hidden = true; $('ph-done').hidden = false; return; }
        say(x.d.error || 'Не получилось отправить. Открой новый код в помощнике.');
      }, function () { say('Нет связи. Проверь интернет и нажми ещё раз.'); })
      .then(function () { send.textContent = 'Отправить'; send.disabled = !pages.length; });
  });
})();
