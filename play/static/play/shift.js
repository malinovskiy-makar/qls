/* «Покажи сдвиг»: новость → сдвинь кривую. Проверка в браузере: здесь
   нет зачёта и таблиц, только тренировка. Цвета — токены (DESIGN.md). */
(function () {
  'use strict';
  var data = JSON.parse(document.getElementById('sh-data').textContent);
  var $ = function (id) { return document.getElementById(id); };
  var svg = $('sh-svg'), curvesG = $('sh-curves'), ghostG = $('sh-ghost');
  var STEP = 40, NS = 'http://www.w3.org/2000/svg';
  // D: из (50,30) в (270,200); S: из (50,200) в (270,30). Сдвиг — по оси Q.
  var BASE = {D: [50, 30, 270, 200], S: [50, 200, 270, 30]};
  var COLOR = {D: 'var(--accent)', S: 'var(--text)'};
  var order = data.map(function (_, i) { return i; });
  for (var i = order.length - 1; i > 0; i--) {
    var j = Math.floor(Math.random() * (i + 1)); var t = order[i]; order[i] = order[j]; order[j] = t;
  }
  var pos = 0, cur, off, pick, done, right = 0, total = 0;

  function line(g, k, dx, w) {
    var b = BASE[k], l = document.createElementNS(NS, 'line');
    l.setAttribute('x1', b[0] + dx); l.setAttribute('y1', b[1]);
    l.setAttribute('x2', b[2] + dx); l.setAttribute('y2', b[3]);
    l.setAttribute('stroke', COLOR[k]); l.setAttribute('stroke-width', w);
    l.setAttribute('stroke-linecap', 'round'); l.dataset.k = k;
    var tx = document.createElementNS(NS, 'text');
    tx.setAttribute('x', Math.min(286, b[2] + dx + 4)); tx.setAttribute('y', b[3] + (k === 'D' ? 0 : 10));
    tx.setAttribute('font-size', '13'); tx.setAttribute('font-weight', '700');
    tx.setAttribute('fill', COLOR[k]); tx.textContent = k;
    g.appendChild(l); if (g !== ghostG) g.appendChild(tx);
    return l;
  }
  function eq() {
    // Пересечение прямых: 30 + k(x-50-dD) = 200 - k(x-50-dS), k = 170/220.
    var x = 160 + (off.D + off.S) / 2;
    return [x, 30 + (x - 50 - off.D) * 170 / 220];
  }
  function draw() {
    curvesG.textContent = ''; ghostG.textContent = '';
    ['D', 'S'].forEach(function (k) {
      if (off[k]) line(ghostG, k, 0, 2);
      var l = line(curvesG, k, off[k], pick === k ? 5 : 3);
      l.style.cursor = 'grab';
    });
    var e = eq(); $('sh-eq').setAttribute('cx', e[0]); $('sh-eq').setAttribute('cy', e[1]);
    document.querySelectorAll('[data-pick]').forEach(function (b) {
      b.setAttribute('aria-pressed', b.dataset.pick === pick ? 'true' : 'false');
      b.classList.toggle('ghost', b.dataset.pick !== pick);
    });
    $('sh-check').disabled = done || !(off.D || off.S);
  }
  function load() {
    cur = data[order[pos % order.length]];
    off = {D: 0, S: 0}; pick = null; done = false;
    $('sh-market').textContent = cur.market;
    $('sh-news').textContent = cur.news;
    $('sh-out').hidden = true;
    draw();
  }
  function move(dir) {
    if (done) return;
    if (!pick) pick = 'D';
    var other = pick === 'D' ? 'S' : 'D';
    off[other] = 0;
    off[pick] = Math.max(-STEP, Math.min(STEP, off[pick] + dir * STEP));
    draw();
  }
  document.querySelectorAll('[data-pick]').forEach(function (b) {
    b.addEventListener('click', function () { if (!done) { pick = b.dataset.pick; draw(); } });
  });
  document.querySelectorAll('[data-move]').forEach(function (b) {
    b.addEventListener('click', function () { move(+b.dataset.move); });
  });
  // Перетаскивание: тянем выбранную (или ближайшую) кривую по горизонтали.
  var drag = null;
  svg.addEventListener('pointerdown', function (ev) {
    if (done) return;
    var k = ev.target.dataset && ev.target.dataset.k;
    if (k) pick = k;
    if (!pick) return;
    drag = {x: ev.clientX, start: off[pick]};
    svg.setPointerCapture(ev.pointerId); draw();
  });
  svg.addEventListener('pointermove', function (ev) {
    if (!drag) return;
    var scale = 300 / svg.getBoundingClientRect().width;
    var dx = Math.max(-STEP, Math.min(STEP, drag.start + (ev.clientX - drag.x) * scale));
    off[pick === 'D' ? 'S' : 'D'] = 0; off[pick] = dx; draw();
  });
  svg.addEventListener('pointerup', function () {
    if (!drag) return; drag = null;
    if (Math.abs(off[pick]) < STEP / 3) off[pick] = 0;
    else off[pick] = off[pick] > 0 ? STEP : -STEP;
    draw();
  });
  $('sh-check').addEventListener('click', function () {
    var k = off.D ? 'D' : 'S', dir = off[k] > 0 ? 1 : -1;
    var ok = k === cur.curve && dir === cur.dir;
    done = true; total++; if (ok) right++;
    if (window.wecoTg) window.wecoTg.haptic(ok ? 'success' : 'error');
    var name = {D: 'спрос', S: 'предложение'}[cur.curve], where = cur.dir > 0 ? 'вправо' : 'влево';
    $('sh-verdict').textContent = ok ? 'Верно!' : 'Не так: здесь ' + name + ' ' + where + '.';
    $('sh-verdict').className = ok ? 'pl-ok' : 'pl-bad';
    $('sh-why').textContent = cur.why;
    if (!ok) { off = {D: 0, S: 0}; off[cur.curve] = cur.dir * STEP; pick = cur.curve; }
    $('sh-out').hidden = false;
    $('sh-score').textContent = 'Верно ' + right + ' из ' + total;
    draw();
  });
  $('sh-next').addEventListener('click', function () { pos++; load(); });
  load();
})();
