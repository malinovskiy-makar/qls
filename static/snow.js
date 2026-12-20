/* Снегопад по кнопке — новогодняя тема (19.12.2026).
 *
 * Кнопка `#snow-toggle` есть в шапке только в сезон (`newyear` из
 * config.context_processors). По умолчанию снегопад ВЫКЛЮЧЕН: это игрушка,
 * на которую человек соглашается сам; выбор помнится в localStorage.
 *
 * Бережём компьютер: один <canvas> и одна обводка на кадр, не больше 80
 * снежинок (от площади экрана), 30 кадров в секунду, плотность пикселей не
 * выше 1,5, пауза на скрытой вкладке. При «уменьшить движение» в системе не
 * запускается вовсе. Замер 19.12 (1920×1080, браузер без видеокарты, худший
 * случай): главный поток занят 8 %, при замедлении процессора в 4 раза — 33 %.
 */
(function () {
  var btn = document.getElementById('snow-toggle');
  if (!btn) return;
  var KEY = 'snow';
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)');
  var cv = null, ctx = null, flakes = [], W = 0, H = 0, raf = 0, last = 0, on = false, color = '';

  function readColor() {
    color = getComputedStyle(document.documentElement).getPropertyValue('--snow-flake').trim() || 'rgba(255,255,255,.85)';
  }
  function canvas() {
    if (cv) return;
    cv = document.createElement('canvas');
    cv.setAttribute('aria-hidden', 'true');
    cv.style.cssText = 'position:fixed;inset:0;width:100vw;height:100vh;pointer-events:none;z-index:9000';
    document.body.appendChild(cv);
    ctx = cv.getContext('2d');
  }
  function make(anywhere) {
    // 20.12.2026: снежинки, а не точки (решение владельца): шесть лучей с веточками.
    var r = 3 + Math.random() * 4;
    return { x: Math.random() * W, y: anywhere ? Math.random() * H : -10, r: r,
             vy: 10 + r * 6 + Math.random() * 10, ph: Math.random() * 6.28, amp: 8 + Math.random() * 18,
             a: Math.random() * 1.05, va: (Math.random() - 0.5) * 0.8 };
  }
  // Одна снежинка: шесть лучей, на каждом пара веточек. Всё в общий путь кадра,
  // поэтому обводка по-прежнему одна на кадр.
  function flake(x, y, r, a) {
    for (var k = 0; k < 6; k++) {
      var t = a + k * 1.0472, c = Math.cos(t), s = Math.sin(t);
      var ex = x + c * r, ey = y + s * r;
      ctx.moveTo(x, y); ctx.lineTo(ex, ey);
      var bx = x + c * r * 0.55, by = y + s * r * 0.55, b = r * 0.35;
      ctx.moveTo(bx, by); ctx.lineTo(bx + Math.cos(t + 0.7) * b, by + Math.sin(t + 0.7) * b);
      ctx.moveTo(bx, by); ctx.lineTo(bx + Math.cos(t - 0.7) * b, by + Math.sin(t - 0.7) * b);
    }
  }
  function size() {
    var dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    W = window.innerWidth; H = window.innerHeight;
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    var n = Math.min(80, Math.round(W * H / 20000));
    while (flakes.length < n) flakes.push(make(true));
    flakes.length = n;
  }
  function frame(t) {
    raf = requestAnimationFrame(frame);
    if (t - last < 31) return;
    var dt = Math.min((t - last) / 1000 || 0, 0.1);
    last = t;
    ctx.clearRect(0, 0, W, H);
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.1;
    ctx.lineCap = 'round';
    ctx.beginPath();
    for (var i = 0; i < flakes.length; i++) {
      var f = flakes[i];
      f.y += f.vy * dt; f.ph += dt * 0.8; f.a += f.va * dt;
      if (f.y > H + 10) flakes[i] = f = make(false);
      flake(f.x + Math.sin(f.ph) * f.amp, f.y, f.r, f.a);
    }
    ctx.stroke();
  }
  function start() {
    if (raf || reduce.matches || document.hidden) return;
    canvas(); cv.hidden = false; readColor(); size();
    last = performance.now();
    raf = requestAnimationFrame(frame);
  }
  function pause() { cancelAnimationFrame(raf); raf = 0; }
  function stop() { pause(); if (cv) { ctx.clearRect(0, 0, W, H); cv.hidden = true; } }
  function set(v) {
    on = v;
    btn.setAttribute('aria-pressed', v ? 'true' : 'false');
    btn.title = v ? 'Снегопад: выключить' : 'Снегопад: включить';
    try { localStorage.setItem(KEY, v ? 'on' : 'off'); } catch (e) {}
    if (v) start(); else stop();
  }

  btn.addEventListener('click', function () { set(!on); });
  window.addEventListener('resize', function () { if (raf) size(); });
  document.addEventListener('visibilitychange', function () { if (document.hidden) pause(); else if (on) start(); });
  reduce.addEventListener('change', function () { if (reduce.matches) stop(); else if (on) start(); });
  /* Тему меняет `_theme_toggle.html` атрибутом на <html> — цвет снежинок следом. */
  new MutationObserver(readColor).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

  if (reduce.matches) {
    btn.disabled = true;
    btn.title = 'Снегопад выключен: в системе включено «уменьшить движение»';
    return;
  }
  var saved = null;
  try { saved = localStorage.getItem(KEY); } catch (e) {}
  set(saved === 'on');
})();
