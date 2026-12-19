/* Снегопад по кнопке — новогодняя тема (19.12.2026).
 *
 * Кнопка `#snow-toggle` есть в шапке только в сезон (`newyear` из
 * config.context_processors). По умолчанию снегопад ВЫКЛЮЧЕН: это игрушка,
 * на которую человек соглашается сам; выбор помнится в localStorage.
 *
 * Бережём компьютер: один <canvas> и одна заливка на кадр, не больше 80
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
    var r = 1 + Math.random() * 2.4;
    return { x: Math.random() * W, y: anywhere ? Math.random() * H : -5, r: r,
             vy: 12 + r * 14 + Math.random() * 10, ph: Math.random() * 6.28, amp: 8 + Math.random() * 18 };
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
    ctx.fillStyle = color;
    ctx.beginPath();
    for (var i = 0; i < flakes.length; i++) {
      var f = flakes[i];
      f.y += f.vy * dt; f.ph += dt * 0.8;
      if (f.y > H + 5) flakes[i] = f = make(false);
      var x = f.x + Math.sin(f.ph) * f.amp;
      ctx.moveTo(x + f.r, f.y);
      ctx.arc(x, f.y, f.r, 0, 6.283);
    }
    ctx.fill();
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
