/* Мост к Telegram Mini Apps без чужого кода.
 *
 * Официальная библиотека telegram-web-app.js грузится с telegram.org, а все
 * библиотеки сайта живут у нас (решение 04.09.2026: сайт должен открываться
 * из России без чужих адресов). Нам из неё нужно пять вещей, и протокол у них
 * простой: событие уходит клиенту Telegram, ответ приходит вызовом
 * window.Telegram.WebView.receiveEvent или сообщением окна.
 *
 *   ready / expand            — показать страницу и развернуть окно;
 *   кнопка «Назад»            — системная стрелка вместо нашей;
 *   вибрация                  — на верный и неверный ответ;
 *   тема                      — тёмная, если у человека тёмный Telegram.
 *
 * ⚠️ ДАННЫЕ ЧЕЛОВЕКА ИЗ TELEGRAM (initData) НЕ ЧИТАЕМ И НА СЕРВЕР НЕ ШЛЁМ:
 * вход через Telegram запрещён (ст. 13.55 КоАП), а для чего-то ещё они нам
 * не нужны. Вне Telegram файл ничего не делает.
 */
(function () {
  var KEY = 'weco_tg';
  var hash = location.hash || '';
  var fromHash = /tgWebAppPlatform=/.test(hash);
  var inTg = fromHash;
  try {
    if (fromHash) sessionStorage.setItem(KEY, '1');
    else inTg = sessionStorage.getItem(KEY) === '1';
  } catch (e) {}
  var api = { inTelegram: inTg, haptic: function () {} };
  window.wecoTg = api;
  if (!inTg) return;

  function post(type, data) {
    var body = JSON.stringify(data || {});
    try {
      if (window.TelegramWebviewProxy && window.TelegramWebviewProxy.postEvent) {
        window.TelegramWebviewProxy.postEvent(type, body);              // iOS, Android
      } else if (window.external && 'notify' in window.external) {
        window.external.notify(JSON.stringify({ eventType: type, eventData: data || {} })); // Desktop
      } else if (window.parent !== window) {
        window.parent.postMessage(JSON.stringify({ eventType: type, eventData: data || {} }),
          'https://web.telegram.org');                                   // Telegram Web
      }
    } catch (e) {}
  }

  var handlers = {};
  function receive(type, data) { (handlers[type] || []).forEach(function (f) { f(data); }); }
  window.Telegram = window.Telegram || {};
  window.Telegram.WebView = window.Telegram.WebView || {};
  window.Telegram.WebView.receiveEvent = receive;
  window.addEventListener('message', function (e) {
    if (e.origin !== 'https://web.telegram.org') return;
    try { var m = JSON.parse(e.data); if (m && m.eventType) receive(m.eventType, m.eventData); } catch (x) {}
  });

  document.documentElement.classList.add('in-tg');

  // Внутри Telegram страницы сайта (Wecon Rush, вход, олимпиады) — часть
  // мини-аппа: шапку сайта и кружки в углу прячем, у Telegram своя шапка
  // и своя стрелка «Назад». Стиль ставится в <head> до отрисовки, без мигания.
  var st = document.createElement('style');
  st.textContent = '.in-tg .site-nav,.in-tg .tg-fab{display:none!important}';
  document.head.appendChild(st);

  // Тема: Telegram кладёт цвета в адрес при первом открытии. Берём только
  // «светлый или тёмный», свои цвета сайт рисует своими токенами.
  try {
    var m = /tgWebAppThemeParams=([^&]+)/.exec(hash);
    if (m) {
      var bg = (JSON.parse(decodeURIComponent(m[1])).bg_color || '').replace('#', '');
      if (bg.length === 6) {
        var lum = 0.299 * parseInt(bg.slice(0, 2), 16) + 0.587 * parseInt(bg.slice(2, 4), 16)
          + 0.114 * parseInt(bg.slice(4, 6), 16);
        var dark = lum < 128;
        try { localStorage.setItem('theme', dark ? 'dark' : 'light'); } catch (e) {}
        if (dark) document.documentElement.setAttribute('data-theme', 'dark');
        else document.documentElement.removeAttribute('data-theme');
      }
    }
  } catch (e) {}

  post('web_app_ready');
  post('web_app_expand');

  // «Назад»: на главной мини-аппа стрелки нет, на остальных — шаг назад.
  var home = location.pathname === '/play/';
  post('web_app_setup_back_button', { is_visible: !home });
  handlers.back_button_pressed = [function () {
    if (history.length > 1) history.back(); else location.href = '/play/';
  }];

  // Ссылки на t.me внутри мини-аппа Telegram открывает сам, не уходя в
  // браузер (иначе «Поделиться» выкинуло бы человека из Telegram).
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[href^="https://t.me/"]');
    if (!a) return;
    e.preventDefault();
    var u = new URL(a.href);
    post('web_app_open_tg_link', { path_full: u.pathname + u.search });
  });

  api.haptic = function (kind) {
    if (kind === 'success' || kind === 'error' || kind === 'warning') {
      post('web_app_trigger_haptic_feedback', { type: 'notification', notification_type: kind });
    } else {
      post('web_app_trigger_haptic_feedback', { type: 'impact', impact_style: kind || 'light' });
    }
  };
})();
