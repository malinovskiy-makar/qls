> **Владелец:** Claude Code
> **Обновлён:** 2026-12-20 (R8, два режима для сотрудников)
> **Статус:** актуален, оба режима выключены

# Помощник: два режима только для сотрудников

Оба режима независимы от показа помощника и друг от друга. Выключенный флаг,
гость или ученик получают 404 по прямому вызову. Баллов нет ни в одном.
Разметку и прототипы экрана готовит Codex по контракту ниже; сервер проверяет
всё сам и экрану не доверяет.

## 1. «Проверить по источнику» (`ASSISTANT_SOURCE_CHECK=1`)

`POST /catalog/api/assistant/source-check/`, JSON:
`{"source_id": "l:B1"}` (карточка справочника) или `{"url", "claim", "season"}`.

Ответ: `url`, `season`, `claim`, `checked_at` (UTC, ISO), `card_checked`,
`status`, `text` (готовая фраза для экрана), `missing`, `other_dates`, `quotes`.

| status | смысл |
|---|---|
| confirmed | все даты и числа утверждения есть на странице, сезон совпал |
| partial | части дат или чисел нет (`missing`) |
| conflict | другая дата того же месяца (`other_dates`): не угадываем |
| season_mismatch | страница о другом годе |
| not_found / manual / unavailable / refused | не нашли / PDF, сверить руками / не открылась / адрес не разрешён (400) |

Сеть: живой GET только по https и только к доменам организаторов
(`source_check.DEFAULT_HOSTS` или `ASSISTANT_SOURCE_HOSTS`), редирект на чужой
домен обрывается, таймаут 8 с, не больше 1,5 МБ. Модель не вызывается.

## 2. «Показать фрагмент» (`ASSISTANT_FRAGMENT=1`)

Нужен ещё включённый помощник (`WECO_ASSISTANT`) и согласие на помощника.
На туре или контрольной со сроком оба шага отвечают 423 с текстом тура.

1. `POST /catalog/api/assistant/fragment/read/`, multipart: `problem_id`,
   `kind` (`line` | `axes`), `image` (PNG, JPEG, WEBP до 5 МБ). Картинка
   пересобирается в PNG без EXIF и геометки. Ответ: `text`, `kind`,
   `confidence`, `provider`, `ms`, `rub`, `token` (живёт 30 минут, только
   для этого человека). Экран показывает `text` и две кнопки: «Верно» и
   «Исправить» (поле с этим текстом).
2. `POST /catalog/api/assistant/fragment/check/`, JSON: `token`, `verdict`
   (`ok` | `fix`), `text` (при `fix`), `thread_id`. Строка уходит в обычный
   сервис помощника режимом проверки с ходом ученика; ответ как у
   `assistant/turn` плюс `fragment: {line, verdict, provider}`.

Поставщики (`ASSISTANT_VISION_PROVIDER`): `mock` без сети; `glm` и `yandex`
написаны, но не проверены вживую и отказывают, пока не включён
`ASSISTANT_FRAGMENT_LIVE=1`. Реальные работы учеников им не отправляются.

## Замер поставщиков

`manage.py assistant_vision_bench --out DIR [--provider mock] [--cases F.jsonl]`
рисует 8 синтетических строк и осей (или берёт свои), пишет `bench.jsonl` и
`summary.json`: точные совпадения, средняя доля ошибочных символов, сбои,
время (медиана и максимум), цена. Живой поставщик без `ASSISTANT_FRAGMENT_LIVE`
команда не вызывает.
