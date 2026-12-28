# `static/vendor/` — библиотеки браузера, вложенные в репозиторий

**Внешних CDN у сайта нет с 04.09.2026.** Решение владельца: платформа должна
открываться из России целиком, а не «страница есть, а формулы, калькулятор,
статистика и календарь мёртвые». Когда `cdn.jsdelivr.net` и
`cdnjs.cloudflare.com` режут или тормозят, сайт со стороны выглядит рабочим —
и это худший вид отказа. Обоснование целиком — [ADR 0070](../../docs/adr/0070-vendor-browser-libraries.md).

## ⚠️ Правило версий

**Версию библиотеки меняют только вместе с этим файлом.** Обновили файлы —
поправьте строку в таблице: номер версии, дату и откуда взято. Иначе через
полгода никто не скажет, что именно тут лежит.

Файлы взяты из npm-пакетов тех же версий командой `npm pack <пакет>@<версия>`,
без пересборки. Правка ровно одна и описана ниже — хвостовые ссылки на карты
исходников.

### Единственная правка: убраны ссылки на карты исходников

У двух бандлов последняя строка ссылалась на файл карты:

```
//# sourceMappingURL=chart.umd.js.map   (chart.umd.min.js, 38 байт)
//# sourceMappingURL=math.js.map        (math.min.js, 33 байта)
```

Строки удалены. Причина: `ManifestStaticFilesStorage` разбирает такие ссылки и
**роняет `collectstatic`**, если файла карты нет, а сами карты весят
**4,4 МБ** (`math.js.map` 3,4 МБ + `chart.umd.js.map` 953 КБ) — вдвое больше
всей остальной папки. Карты нужны, только чтобы отлаживать ЧУЖОЙ код в
инструментах браузера; в этом проекте внутренности Chart.js и Math.js никто не
отлаживает. На поведение библиотек хвостовой комментарий не влияет никак.

Воспроизвести после обновления версии: удалить из бандла строку
`//# sourceMappingURL=…` (только её, последнюю).

## Что лежит

| Папка | Пакет npm | Версия | Лицензия | Файлы |
|---|---|---|---|---|
| `katex-0.16.9/` | `katex` | 0.16.9 | MIT | `katex.min.css`, `katex.min.js`, `contrib/auto-render.min.js`, `fonts/` (60 файлов) |
| `mathlive-0.110.0/` | `mathlive` | 0.110.0 | MIT | `mathlive.min.js`, `mathlive-fonts.css`, `mathlive-static.css`, `fonts/` (20), `sounds/` (5), `LICENSE.txt` |
| `d3-7.9.0/` | `d3` | 7.9.0 | **ISC** | `d3.min.js` |
| `mathjs-12.4.3/` | `mathjs` | 12.4.3 | **Apache-2.0** | `math.min.js`, `math.js.LICENSE.txt` |
| `chartjs-4.4.1/` | `chart.js` | 4.4.1 | MIT | `chart.umd.min.js` |
| `fullcalendar-6.1.11/` | `fullcalendar` + `@fullcalendar/core` | 6.1.11 | MIT | `index.global.min.js`, `locales/ru.global.js`, `LICENSE.md` |
| `html2canvas-1.4.1/` | `html2canvas` | 1.4.1 | MIT | `html2canvas.min.js` |

Шрифт подписей на ровных графиках доски лежит не здесь, а рядом с остальными
шрифтами: `static/fonts/shantell-{lat,cyr,extra}.woff2` — пакет
`@fontsource/shantell-sans` 6.0.1, начертание 400, лицензия **OFL 1.1**
(`static/fonts/shantell-LICENSE.txt`, удалять нельзя). Ширины букв из него
записаны в `board/client/neat-labels.js`: сменили файл — пересчитайте их.

⚠️ **Лицензии не у всех MIT.** D3 — ISC, Math.js — **Apache-2.0**. Apache-2.0
требует сохранять уведомления: поэтому рядом с `math.min.js` лежит
`math.js.LICENSE.txt` — на него прямо ссылается первая строка самого бандла
(`/*! For license information please see math.js.LICENSE.txt */`). Удалять его
нельзя.

## Три места, где имена файлов отличаются от прежних ссылок

1. **`mathlive-static.css`, а не `mathlive-static.min.css`.** Файла
   `mathlive-static.min.css` в пакете `mathlive@0.110.0` **нет вовсе** — прежняя
   ссылка в `_mathfield.html` молча отдавала 404.
2. **Локаль календаря — из пакета `@fullcalendar/core`**, файл
   `locales/ru.global.js`. В пакете `fullcalendar` локалей нет: прежняя ссылка
   на `fullcalendar@6.1.11/locales/ru.global.min.js` тоже отдавала 404, и
   календарь показывал английские названия дней и месяцев.
3. **У FullCalendar 6 нет отдельного CSS**: стили встроены в JS. Ссылка на
   `fullcalendar@6.1.11/index.global.min.css` отдавала 404 и удалена.

Ещё два файла в пакетах не минифицированы «по имени», но минифицированы по
сути, и положены под привычными именами: `mathjs` отдаёт бандл как
`lib/browser/math.js` (738 КБ в две строки), `chart.js` — как
`dist/chart.umd.js` (205 КБ в 14 строк). Это те же файлы, что раздают CDN под
именами `math.min.js` и `chart.umd.min.js`.

## Шрифты MathLive: почему адрес приходит из шаблона

`MathfieldElement.fontsDirectory` нельзя задать строкой `/static/...`: на бою
`ManifestStaticFilesStorage` добавляет к имени каждого файла хеш. Шаблон
вычисляет адрес из реального файла и кладёт в `window.MATHLIVE_DIR`:

```html
window.MATHLIVE_DIR =
  "{% static 'vendor/mathlive-0.110.0/mathlive.min.js' %}".replace(/\/[^/]*$/, '');
```

Через `{% static %}` нельзя сослаться на ПАПКУ — в манифесте лежат файлы,
и попытка получить каталог роняет сборку. Поэтому берётся адрес файла и
отрезается имя; папка `fonts/` — его сосед, и хеш имени на это не влияет.

## Почему `fonts/` копируются целиком

`katex.min.css` ссылается на все три формата (woff2, woff, ttf), а
`ManifestStaticFilesStorage` при `collectstatic` разбирает CSS и **падает**,
если хоть один упомянутый файл отсутствует. Отсюда 60 файлов у KaTeX и 20 у
MathLive: это не «на всякий случай», а условие того, что боевой образ вообще
соберётся.
