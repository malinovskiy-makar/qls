# Мини-апп `/play/`

**Обновлён:** 2026-12-18 · ветка `claude/project-thread-cnryc9` · [ADR 0181](adr/0181-telegram-miniapp-play-app.md)

Один набор экранов для сайта и для Telegram Mini App. Telegram — только
оболочка: человек открывает `https://weconomics.ai/play/` внутри Telegram,
видит те же страницы и входит тем же аккаунтом сайта.

## Экраны

| Адрес | Что | Данные |
|---|---|---|
| `/play/` | Главная: вызов дня с серией и плитки | — |
| `/play/challenge/<код результата>/` | «Побей мой результат»: набор Wecon Rush на те же вопросы | `GameSet(kind='custom')`, `filter_snapshot.challenge_of` |
| `/play/mistakes/` | «Мои ошибки»: неверные ответы за 7 дней — набором на сутки | `GameSet`, `filter_snapshot.mistakes_of` |
| `/play/cutoff/` | «Угадай проходной» (Москва, муниципальный → региональный, 2027) | `CutoffGuess`; конкурс — `play/cutoff.py::CONTESTS` |
| `/play/chances/` | «Оцени шансы»: свой балл против проходных пяти лет | константы в `play/cutoff.py` |
| `/play/shift/` | «Покажи сдвиг»: новость → какая кривая и куда | `play/shift.py::SCENARIOS` (бета, на вычитке) |
| `/play/foodcourt/`, `/play/foodcourt/c/<код>/` | «Фудкорт»: фестиваль дня, случайный, вызов друга | `FoodcourtResult` |
| `/play/foodcourt/save/` | POST JSON: решения → пересчёт на сервере | — |
| `/play/reminders/` | Напоминания ботом и привязка Telegram | `PlayReminder`, `vp.VPTelegramLink` |

## Telegram

- **Вход через Telegram запрещён** (ст. 13.55 КоАП, 149-ФЗ). `initData` не
  читается вовсе. Привязка Telegram для напоминаний — это НЕ вход: та же
  `vp.VPTelegramLink`, что у стены ВП, код привязки с меткой
  `play-reminders` (`vp/bot.py::PLAY_LINK_SLUG`, сторож — тест
  `test_bot_slug_in_sync`).
- Мост — `play/static/play/tg.js`, без SDK telegram.org (все библиотеки
  вложены, а telegram.org из России открывается не всегда). Подключён в
  `templates/_tokens.html`, то есть на всех страницах: внутри Telegram
  ссылки `https://t.me/...` открываются через `web_app_open_tg_link`, тема
  берётся из `tgWebAppThemeParams`, кнопка «Назад» Telegram видна везде,
  кроме `/play/`.
- Рамка: весь сайт под `X-Frame-Options: DENY`; экраны `/play/` помечены
  `play.framing.telegram_frame_ok` — `frame-ancestors 'self' https://web.telegram.org`.
  ⚠️ В веб-версии Telegram (iframe) Lax-cookie не уходят: человек там
  гость, и сохранение фестиваля падает на CSRF (игра идёт, результат не
  сохраняется). В приложениях Telegram (iOS, Android, Desktop) страница
  открыта в своём окне, и всё работает.
- Ссылки «позвать друга» (`play/links.py`): при `PLAY_TG_MINIAPP=1` и
  заданном `TELEGRAM_BOT_USERNAME` — `t.me/<бот>?startapp=<префикс>_<код>`,
  иначе — адрес сайта. Префиксы: `s` — набор Wecon Rush, `fc` — вызов в
  Фудкорте. Telegram превращает `startapp` в `/play/?tgWebAppStartParam=…`,
  главная сразу переводит на экран.
- Источник регистраций: адрес мини-аппа в BotFather —
  `https://weconomics.ai/play/?utm_source=telegram&utm_medium=miniapp`
  (метка ложится в `SignupSource` как у любой UTM).

### Настройка в BotFather (делает владелец бота)

1. `/mybots` → бот → **Bot Settings → Configure Mini App → Enable Mini App**.
2. URL: `https://weconomics.ai/play/?utm_source=telegram&utm_medium=miniapp`
   (для проверки на dev-боте — адрес площадки dev).
3. По желанию: **Menu Button** с тем же адресом и текстом «Играть».
4. На сервере в `/srv/weconomics/.env`: `PLAY_TG_MINIAPP=1` — тогда ссылки
   «позвать друга» поведут в Telegram. Без флага всё работает через сайт.

## Фудкорт

- Движок дважды: `play/foodcourt.py` (сервер) и начало
  `play/static/play/foodcourt.js` (браузер, ради анимации). Генератор
  mulberry32, порядок вызовов одинаковый. **Прибыль в таблицу считает только
  сервер** по решениям игрока; число из браузера не принимается.
- ⚠️ Правка правил — новый `ENGINE_VERSION` и правка ОБОИХ файлов. Эталон —
  `play/tests/foodcourt_reference.json`, посчитан браузерным движком
  (8 фестивалей); пересчитать: загрузить `foodcourt.js` в node с заглушками
  `window`/`document` и вызвать `window.wecoFoodcourt`.
- Фестиваль дня: `1000 + дни с 01.12.2026`. Случайные — 10000–99999.
- Гость тоже сохраняется (иначе не позвал бы друга), но не попадает в
  таблицу; потолок — 40 сохранений на сессию в сутки (`FC_GUEST_SAVES_PER_DAY`).

## Угадай проходной

- Конкурс — код в `play/cutoff.py`, а не строка в базе: итог вписывается
  коммитом после приказа ДОНМ, с источником (`actual`, `actual_source`).
- Приём до `deadline` (24.12.2026 23:59 МСК); прогноз можно менять.
- Наш прогноз (`our_forecast`) показывается по классу только тому, кто уже
  ответил по этому классу.
- Победитель — меньший промах, при равенстве — кто последний раз менял
  прогноз раньше.

## Напоминания

`manage.py play_reminders [--send]` — раз в день по таймеру (без `--send`
сухой прогон). Вызов дня — не чаще раза в сутки (`last_daily_sent`) и
только если сегодня ещё не играл; события «Моих олимпиад» — ровно за 7 и
за 1 день, только подтверждённые даты. Таймер на сервере пока НЕ заведён:
включается отдельным решением (по образцу `deploy/systemd/`).

## Дизайн

Только токены `templates/_tokens.html` (`play/static/play/play.css`). Бюджет
покупателя в Фудкорте — насыщенность акцента (`color-mix` с `--text3`),
фудтраки — `--accent` (ты), `--amber`, `--text2`. Плавающая кнопка отзыва
на экранах `/play/` скрыта: перекрывала кнопки игр на телефоне.
