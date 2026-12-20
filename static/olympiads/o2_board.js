/* Холст для решения тура (базовый, 19.12.2026).
   Штрихи — векторы в координатах листа 1600×1000 (масштаб не зависит от
   экрана), хранятся в localStorage по ключу попытки и задания. Сглаживание
   ручки — середины соседних точек как опорные (квадратичные кривые), как в
   нашей доске. «Добавить как лист решения» рисует лист заново в PNG
   и шлёт его тем же адресом, что и фото листа. */
(function () {
  'use strict';
  var W = 1600, H = 1000;

  function css(el, name, fallback) {
    var v = getComputedStyle(el).getPropertyValue(name).trim();
    return v || fallback; // запасное значение: переменной нет — рисуем чёрным
  }

  function init(root) {
    var cv = root.querySelector('canvas');
    var ctx = cv.getContext('2d');
    var key = root.getAttribute('data-key');
    var state = root.querySelector('[data-board-state]');
    var strokes = [], redo = [], cur = null;
    var tool = 'pen', color = '--o2-ink-canvas';
    try { strokes = JSON.parse(localStorage.getItem(key) || '[]'); } catch (e) { strokes = []; }

    function scale() { return cv.width / W; }
    function resize() {
      var r = cv.getBoundingClientRect();
      if (!r.width) return;
      var dpr = window.devicePixelRatio || 1;
      cv.width = Math.round(r.width * dpr);
      cv.height = Math.round(r.width * H / W * dpr);
      draw(ctx, scale());
    }
    function save() {
      try { localStorage.setItem(key, JSON.stringify(strokes)); } catch (e) {}
      root.querySelector('[data-act="undo"]').disabled = !strokes.length;
      root.querySelector('[data-act="redo"]').disabled = !redo.length;
    }
    function ink(s) { return css(root, s.color, 'black'); }
    function paint(c, s, k) {
      var p = s.pts;
      if (!p.length) return;
      c.save();
      c.lineCap = 'round'; c.lineJoin = 'round';
      if (s.tool === 'eraser') { c.globalCompositeOperation = 'destination-out'; c.lineWidth = 36 * k; c.strokeStyle = 'black'; }
      else if (s.tool === 'marker') { c.globalAlpha = .32; c.lineWidth = 22 * k; c.strokeStyle = ink(s); }
      else { c.lineWidth = (s.tool === 'pen' ? 3.2 : 3) * k; c.strokeStyle = ink(s); c.fillStyle = ink(s); }
      c.beginPath();
      if (s.tool === 'line' || s.tool === 'axes') {
        var a = p[0], b = p[p.length - 1];
        if (s.tool === 'line') {
          c.moveTo(a[0] * k, a[1] * k); c.lineTo(b[0] * k, b[1] * k); c.stroke();
        } else {
          // Оси: начало — точка нажатия, концы — по рамке протяжки, со стрелками.
          var x0 = Math.min(a[0], b[0]), x1 = Math.max(a[0], b[0]);
          var y0 = Math.min(a[1], b[1]), y1 = Math.max(a[1], b[1]);
          c.moveTo(x0 * k, y0 * k); c.lineTo(x0 * k, y1 * k); c.lineTo(x1 * k, y1 * k); c.stroke();
          arrow(c, x0 * k, y0 * k, 0, -1, k); arrow(c, x1 * k, y1 * k, 1, 0, k);
          c.font = (28 * k) + 'px "Golos Text", sans-serif';
          c.fillText('Q', (x1 - 22) * k, (y1 + 34) * k);
          c.fillText('P', (x0 - 30) * k, (y0 + 26) * k);
        }
      } else if (p.length === 1) {
        c.arc(p[0][0] * k, p[0][1] * k, c.lineWidth / 2, 0, Math.PI * 2);
        c.fillStyle = c.strokeStyle; c.fill();
      } else {
        c.moveTo(p[0][0] * k, p[0][1] * k);
        for (var i = 1; i < p.length - 1; i++) {
          var mx = (p[i][0] + p[i + 1][0]) / 2, my = (p[i][1] + p[i + 1][1]) / 2;
          c.quadraticCurveTo(p[i][0] * k, p[i][1] * k, mx * k, my * k);
        }
        var l = p[p.length - 1];
        c.lineTo(l[0] * k, l[1] * k);
        c.stroke();
      }
      c.restore();
    }
    function arrow(c, x, y, dx, dy, k) {
      var s = 14 * k;
      c.beginPath();
      c.moveTo(x, y);
      c.lineTo(x - dx * s - dy * s * .6, y - dy * s - dx * s * .6);
      c.moveTo(x, y);
      c.lineTo(x - dx * s + dy * s * .6, y - dy * s + dx * s * .6);
      c.stroke();
    }
    function draw(c, k) {
      c.clearRect(0, 0, c.canvas.width, c.canvas.height);
      strokes.forEach(function (s) { paint(c, s, k); });
      if (cur) paint(c, cur, k);
    }
    function point(e) {
      var r = cv.getBoundingClientRect();
      return [Math.round((e.clientX - r.left) / r.width * W * 10) / 10,
              Math.round((e.clientY - r.top) / r.height * H * 10) / 10];
    }

    cv.addEventListener('pointerdown', function (e) {
      if (e.button !== 0 && e.pointerType === 'mouse') return;
      cv.setPointerCapture(e.pointerId);
      cur = {tool: tool, color: color, pts: [point(e)]};
      draw(ctx, scale());
      e.preventDefault();
    });
    cv.addEventListener('pointermove', function (e) {
      if (!cur) return;
      var pt = point(e);
      if (cur.tool === 'line' || cur.tool === 'axes') cur.pts[1] = pt;
      else cur.pts.push(pt);
      draw(ctx, scale());
    });
    function end() {
      if (!cur) return;
      strokes.push(cur); cur = null; redo = [];
      draw(ctx, scale()); save();
    }
    cv.addEventListener('pointerup', end);
    cv.addEventListener('pointercancel', end);

    root.addEventListener('click', function (e) {
      var t = e.target.closest('[data-tool]');
      if (t) {
        tool = t.getAttribute('data-tool');
        root.querySelectorAll('[data-tool]').forEach(function (b) { b.setAttribute('aria-pressed', b === t ? 'true' : 'false'); });
        return;
      }
      var c = e.target.closest('[data-color]');
      if (c) {
        color = c.getAttribute('data-color');
        root.querySelectorAll('[data-color]').forEach(function (b) { b.setAttribute('aria-pressed', b === c ? 'true' : 'false'); });
        if (tool === 'eraser') root.querySelector('[data-tool="pen"]').click();
        return;
      }
      var a = e.target.closest('[data-act]');
      if (!a) return;
      var act = a.getAttribute('data-act');
      if (act === 'undo' && strokes.length) { redo.push(strokes.pop()); }
      else if (act === 'redo' && redo.length) { strokes.push(redo.pop()); }
      else if (act === 'clear' && strokes.length) { redo = strokes.slice().reverse(); strokes = []; }
      else if (act === 'send') { send(a); return; }
      draw(ctx, scale()); save();
    });

    function send(btn) {
      if (!strokes.length) { state.textContent = 'Холст пустой: нарисуйте решение, потом добавьте лист.'; return; }
      var form = document.getElementById('up-' + root.getAttribute('data-item'));
      if (!form) return;
      var out = document.createElement('canvas');
      out.width = W; out.height = H;
      var o = out.getContext('2d');
      o.fillStyle = css(root, '--o2-paper', 'white'); // запасное значение: лист белый
      o.fillRect(0, 0, W, H);
      // Ластик стирает до прозрачности: рисуем штрихи на отдельном слое и кладём на белый.
      var layer = document.createElement('canvas');
      layer.width = W; layer.height = H;
      var lc = layer.getContext('2d');
      strokes.forEach(function (s) { paint(lc, s, 1); });
      o.drawImage(layer, 0, 0);
      btn.disabled = true;
      state.textContent = 'Добавляем лист…';
      out.toBlob(function (blob) {
        var data = new FormData();
        data.append('csrfmiddlewaretoken', (form.querySelector('[name=csrfmiddlewaretoken]') || {}).value || '');
        data.append('item_id', root.getAttribute('data-item'));
        data.append('file', blob, 'holst.png');
        var area = document.querySelector('#item-' + root.getAttribute('data-item') + ' textarea.answer-text');
        if (area) area.dispatchEvent(new Event('focusout', {bubbles: true}));
        fetch(form.action, {method: 'POST', body: data, credentials: 'same-origin',
                            headers: {'X-Requested-With': 'fetch'}})
          .then(function (r) { return r.json(); })
          .then(function (res) {
            if (res.error) { state.textContent = res.error; btn.disabled = false; return; }
            strokes = []; redo = []; save();
            window.location.reload();
          })
          .catch(function () { state.textContent = 'Не удалось добавить лист, попробуйте ещё раз.'; btn.disabled = false; });
      }, 'image/png');
    }

    if (window.ResizeObserver) new ResizeObserver(resize).observe(cv);
    resize(); save();
  }

  document.querySelectorAll('[data-o2-board]').forEach(init);
})();

// Счётчик «Отвечено N из M» в полосе тура нового стиля повторяет скрытый
// счётчик exam.js (#answered-count), который тот обновляет сам.
(function () {
  var src = document.getElementById('answered-count');
  var dst = document.querySelector('[data-o2-answered]');
  if (!src || !dst || !window.MutationObserver) return;
  new MutationObserver(function () { dst.textContent = src.textContent; })
    .observe(src, {childList: true, characterData: true, subtree: true});
})();
