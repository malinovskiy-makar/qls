# Зашитые цвета и шрифты вне токенов, 2026-12-19

Снято `scripts/redesign/hardcoded.py`. Только файлы, которые отдаются браузеру
(templates/ и static/ приложений), без комментариев, без файлов токенов.

| Корзина | Сколько | Что делать |
|---|---:|---|
| токен | 15 | заменяется автоматически: `hardcoded.py --fix --write` (из них 0 в CSS, остальные — в SVG-атрибутах/JS, руками) |
| похож | 24 | решить: взять токен или оставить |
| прочий | 91 | решить по снимкам |
| локальная | 102 | своя переменная файла: свести к общему токену |
| нейтральный | 152 | белый/чёрный/тени — не трогать |

Шрифтов мимо `--font-ui`: **32**.

## По файлам (без нейтральных)

| Файл | токен | похож | прочий | локальная |
|---|---:|---:|---:|---:|
| `calc2/static/calc2/calc2.css` | 0 | 0 | 4 | 86 |
| `calendar_stub/templates/calendar_stub/calendar.html` | 0 | 0 | 32 | 0 |
| `teacher/templates/teacher/assignment_print.html` | 0 | 14 | 5 | 0 |
| `game/static/game/figure.css` | 0 | 0 | 0 | 16 |
| `catalog/static/catalog/js/topic_map.js` | 4 | 2 | 8 | 0 |
| `templates/email/code.html` | 0 | 5 | 6 | 0 |
| `templates/_error_base.html` | 2 | 1 | 6 | 0 |
| `game/templates/game/game.html` | 1 | 0 | 6 | 0 |
| `problems/static/platform/stats.js` | 0 | 1 | 4 | 0 |
| `problems/templates/platform/profile.html` | 1 | 0 | 4 | 0 |
| `templates/_nav.html` | 2 | 0 | 3 | 0 |
| `vp/templates/vp/_styles.html` | 0 | 0 | 4 | 0 |
| `calc2/templates/calc2/calc2.html` | 0 | 0 | 2 | 0 |
| `catalog/static/catalog/js/topic_map_preview.js` | 1 | 1 | 0 | 0 |
| `olympiads/templates/olympiads/_logo.html` | 2 | 0 | 0 | 0 |
| `calc2/static/calc2/60-overlays.js` | 0 | 0 | 1 | 0 |
| `catalog/static/catalog/css/topic_map.css` | 0 | 0 | 1 | 0 |
| `catalog/templates/catalog/_catalog_filters_css.html` | 0 | 0 | 1 | 0 |
| `teacher/templates/teacher/work/compose.html` | 0 | 0 | 1 | 0 |
| `templates/_confirm.html` | 0 | 0 | 1 | 0 |
| `templates/_feedback.html` | 0 | 0 | 1 | 0 |
| `templates/_loader.html` | 1 | 0 | 0 | 0 |
| `templates/_wordmark.html` | 1 | 0 | 0 | 0 |
| `templates/social/_buttons.html` | 0 | 0 | 1 | 0 |

## Каждое место (без нейтральных)

| Файл:строка | Свойство | Значение | Корзина | Предложение |
|---|---|---|---|---|
| `calc2/static/calc2/60-overlays.js:3597` |  | `#888888` | прочий |  |
| `calc2/static/calc2/calc2.css:12` | --curve-d | `#2F6FED` | локальная | --curve-d |
| `calc2/static/calc2/calc2.css:13` | --curve-s | `#E0563B` | локальная | --curve-s |
| `calc2/static/calc2/calc2.css:14` | --curve-mr | `#8B3FE0` | локальная | --curve-mr |
| `calc2/static/calc2/calc2.css:15` | --curve-mc | `#119C8A` | локальная | --curve-mc |
| `calc2/static/calc2/calc2.css:16` | --curve-tax | `#2E9E44` | локальная | --curve-tax |
| `calc2/static/calc2/calc2.css:17` | --curve-dwl | `#8C8C84` | локальная | --curve-dwl |
| `calc2/static/calc2/calc2.css:18` | --curve-reg | `#B5791F` | локальная | --curve-reg |
| `calc2/static/calc2/calc2.css:19` | --curve-ghost | `#9AA0A6` | локальная | --curve-ghost |
| `calc2/static/calc2/calc2.css:20` | --c-warn | `#C2680F` | локальная | --c-warn |
| `calc2/static/calc2/calc2.css:21` | --c-bad | `#D23B3B` | локальная | --c-bad |
| `calc2/static/calc2/calc2.css:22` | --c-profit | `#2E9E44` | локальная | --c-profit |
| `calc2/static/calc2/calc2.css:29` | --c-price | `#B0338C` | локальная | --c-price |
| `calc2/static/calc2/calc2.css:34` | --sw-check | `#ffffff` | локальная | --sw-check |
| `calc2/static/calc2/calc2.css:83` | --sum-g1 | `#8B3FE0` | локальная | --sum-g1 |
| `calc2/static/calc2/calc2.css:84` | --sum-g2 | `#0F8C7C` | локальная | --sum-g2 |
| `calc2/static/calc2/calc2.css:85` | --sum-g3 | `#B5791F` | локальная | --sum-g3 |
| `calc2/static/calc2/calc2.css:86` | --sum-g4 | `#2A8F3E` | локальная | --sum-g4 |
| `calc2/static/calc2/calc2.css:87` | --sum-g5 | `#B0338C` | локальная | --sum-g5 |
| `calc2/static/calc2/calc2.css:88` | --sum-g6 | `#8A6FB0` | локальная | --sum-g6 |
| `calc2/static/calc2/calc2.css:89` | --sum-g7 | `#666C7E` | локальная | --sum-g7 |
| `calc2/static/calc2/calc2.css:90` | --sum-g8 | `#B06A6A` | локальная | --sum-g8 |
| `calc2/static/calc2/calc2.css:93` | --cost-mc | `#119C8A` | локальная | --cost-mc |
| `calc2/static/calc2/calc2.css:93` | --cost-atc | `#2F6FED` | локальная | --cost-atc |
| `calc2/static/calc2/calc2.css:93` | --cost-avc | `#B5791F` | локальная | --cost-avc |
| `calc2/static/calc2/calc2.css:94` | --cost-afc | `#8B3FE0` | локальная | --cost-afc |
| `calc2/static/calc2/calc2.css:94` | --cost-vc | `#5B6472` | локальная | --cost-vc |
| `calc2/static/calc2/calc2.css:97` | --cost-tc | `#2A3140` | локальная | --cost-tc |
| `calc2/static/calc2/calc2.css:97` | --cost-fc | `#96A0AF` | локальная | --cost-fc |
| `calc2/static/calc2/calc2.css:103` | --pal-1 | `#c74440` | локальная | --pal-1 |
| `calc2/static/calc2/calc2.css:104` | --pal-2 | `#2d70b3` | локальная | --pal-2 |
| `calc2/static/calc2/calc2.css:105` | --pal-3 | `#348543` | локальная | --pal-3 |
| `calc2/static/calc2/calc2.css:106` | --pal-4 | `#fa7e19` | локальная | --pal-4 |
| `calc2/static/calc2/calc2.css:107` | --pal-5 | `#6042a6` | локальная | --pal-5 |
| `calc2/static/calc2/calc2.css:108` | --pal-6 | `#000000` | локальная | --pal-6 |
| `calc2/static/calc2/calc2.css:111` | --ink | `#2a2f3a` | локальная | --ink |
| `calc2/static/calc2/calc2.css:112` | --ink-soft | `#5e6675` | локальная | --ink-soft |
| `calc2/static/calc2/calc2.css:113` | --grid | `#ebebef` | локальная | --grid |
| `calc2/static/calc2/calc2.css:114` | --halo | `#ffffff` | локальная | --halo |
| `calc2/static/calc2/calc2.css:115` | --canvas | `#ffffff` | локальная | --canvas |
| `calc2/static/calc2/calc2.css:127` | --bg | `#f4eed2` | локальная | --bg |
| `calc2/static/calc2/calc2.css:128` | --input-bg | `#ffffff` | локальная | --input-bg |
| `calc2/static/calc2/calc2.css:156` | --shadow-float | `rgba(15,18,28,.06)` | локальная | --shadow-float |
| `calc2/static/calc2/calc2.css:156` | --shadow-float | `rgba(15,18,28,.18)` | локальная | --shadow-float |
| `calc2/static/calc2/calc2.css:164` | --ink | `#d7dbe3` | локальная | --ink |
| `calc2/static/calc2/calc2.css:165` | --ink-soft | `#98a1b0` | локальная | --ink-soft |
| `calc2/static/calc2/calc2.css:166` | --grid | `rgba(255,255,255,.075)` | локальная | --grid |
| `calc2/static/calc2/calc2.css:167` | --halo | `#10141c` | локальная | --halo |
| `calc2/static/calc2/calc2.css:168` | --canvas | `#10141c` | локальная | --canvas |
| `calc2/static/calc2/calc2.css:177` | --bg | `#1d1a16` | локальная | --bg |
| `calc2/static/calc2/calc2.css:178` | --input-bg | `#232019` | локальная | --input-bg |
| `calc2/static/calc2/calc2.css:180` | --shadow-float | `rgba(255,255,255,.05)` | локальная | --shadow-float |
| `calc2/static/calc2/calc2.css:180` | --shadow-float | `rgba(0,0,0,.6)` | локальная | --shadow-float |
| `calc2/static/calc2/calc2.css:187` | --shadow-pop | `rgba(255,255,255,.07)` | локальная | --shadow-pop |
| `calc2/static/calc2/calc2.css:187` | --shadow-pop | `rgba(0,0,0,.14)` | локальная | --shadow-pop |
| `calc2/static/calc2/calc2.css:189` | --pal-1 | `#ff6b66` | локальная | --pal-1 |
| `calc2/static/calc2/calc2.css:190` | --pal-2 | `#5aa3e8` | локальная | --pal-2 |
| `calc2/static/calc2/calc2.css:191` | --pal-3 | `#4fbf6a` | локальная | --pal-3 |
| `calc2/static/calc2/calc2.css:192` | --pal-4 | `#ffa94d` | локальная | --pal-4 |
| `calc2/static/calc2/calc2.css:193` | --pal-5 | `#a78bfa` | локальная | --pal-5 |
| `calc2/static/calc2/calc2.css:194` | --pal-6 | `#ffffff` | локальная | --pal-6 |
| `calc2/static/calc2/calc2.css:1846` | border-bottom-color | `#d14343` | прочий |  |
| `calc2/static/calc2/calc2.css:2056` | border-bottom | `#ddd` | прочий |  |
| `calc2/static/calc2/calc2.css:2086` | background | `rgba(15, 18, 26, .42)` | прочий |  |
| `calc2/static/calc2/calc2.css:2196` | border-bottom-color | `#d14343` | прочий |  |
| `calc2/static/calc2/calc2.css:2497` | --border-strong | `rgba(45, 45, 45, .26)` | локальная | --border-strong |
| `calc2/static/calc2/calc2.css:2498` | --scrim | `rgba(29, 26, 22, .34)` | локальная | --scrim |
| `calc2/static/calc2/calc2.css:2501` | --border-strong | `rgba(255, 255, 255, .24)` | локальная | --border-strong |
| `calc2/static/calc2/calc2.css:2502` | --scrim | `rgba(0, 0, 0, .5)` | локальная | --scrim |
| `calc2/static/calc2/calc2.css:2960` | --ink | `#2d2d2d` | локальная | --ink |
| `calc2/static/calc2/calc2.css:2961` | --ink-soft | `#6b6457` | локальная | --ink-soft |
| `calc2/static/calc2/calc2.css:2962` | --grid | `rgba(92, 83, 70, .13)` | локальная | --grid |
| `calc2/static/calc2/calc2.css:2963` | --grid-strong | `rgba(92, 83, 70, .17)` | локальная | --grid-strong |
| `calc2/static/calc2/calc2.css:2964` | --curve-ghost | `#948C7E` | локальная | --curve-ghost |
| `calc2/static/calc2/calc2.css:2965` | --cost-fc | `#838C9C` | локальная | --cost-fc |
| `calc2/static/calc2/calc2.css:2970` | --ink | `#efe8d6` | локальная | --ink |
| `calc2/static/calc2/calc2.css:2971` | --ink-soft | `#b5ab99` | локальная | --ink-soft |
| `calc2/static/calc2/calc2.css:2972` | --grid | `rgba(242, 236, 217, .07)` | локальная | --grid |
| `calc2/static/calc2/calc2.css:2973` | --grid-strong | `rgba(242, 236, 217, .13)` | локальная | --grid-strong |
| `calc2/static/calc2/calc2.css:2974` | --cost-tc | `#e8e2d2` | локальная | --cost-tc |
| `calc2/static/calc2/calc2.css:2975` | --cost-vc | `#a8a295` | локальная | --cost-vc |
| `calc2/static/calc2/calc2.css:2976` | --sum-g1 | `#9048E1` | локальная | --sum-g1 |
| `calc2/static/calc2/calc2.css:2977` | --sum-g5 | `#C03899` | локальная | --sum-g5 |
| `calc2/static/calc2/calc2.css:2997` | --paper | `#ffffff` | локальная | --paper |
| `calc2/static/calc2/calc2.css:2997` | --paper-ink | `#2d2d2d` | локальная | --paper-ink |
| `calc2/static/calc2/calc2.css:2997` | --paper-ink-2 | `#6b6457` | локальная | --paper-ink-2 |
| `calc2/static/calc2/calc2.css:2997` | --paper-line | `rgba(45, 45, 45, .14)` | локальная | --paper-line |
| `calc2/static/calc2/calc2.css:3790` | --seg-on | `#fffef7` | локальная | --seg-on |
| `calc2/static/calc2/calc2.css:3790` | --track | `rgba(45, 45, 45, .16)` | локальная | --track |
| `calc2/static/calc2/calc2.css:3791` | --seg-on | `#3a3631` | локальная | --seg-on |
| `calc2/static/calc2/calc2.css:3791` | --track | `rgba(255, 255, 255, .17)` | локальная | --track |
| `calc2/templates/calc2/calc2.html:1075` | color | `#b45309` | прочий |  |
| `calc2/templates/calc2/calc2.html:1084` | color | `#b45309` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:215` | background | `#3b82f6` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:216` | background | `#f97316` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:217` | background | `#10b981` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:218` | background | `#6b7280` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:250` |  | `#3b82f6` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:253` |  | `#f97316` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:256` |  | `#10b981` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:259` |  | `#6b7280` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:349` |  | `#3b82f6` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:352` |  | `#3b82f6` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:352` | background | `#3b82f6` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:353` |  | `#f97316` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:353` | background | `#f97316` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:354` |  | `#10b981` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:354` | background | `#10b981` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:355` |  | `#8b5cf6` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:355` | background | `#8b5cf6` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:356` |  | `#ec4899` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:356` | background | `#ec4899` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:357` |  | `#6b7280` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:357` | background | `#6b7280` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:560` | lesson | `#3b82f6` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:560` | lesson | `#f97316` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:560` | lesson | `#10b981` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:560` | lesson | `#6b7280` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:568` |  | `#6b7280` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:690` | lesson | `#3b82f6` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:690` | lesson | `#f97316` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:691` | olympiad | `#10b981` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:691` | olympiad | `#6b7280` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:742` |  | `#6b7280` | прочий |  |
| `calendar_stub/templates/calendar_stub/calendar.html:829` |  | `#3b82f6` | прочий |  |
| `catalog/static/catalog/css/topic_map.css:637` | box-shadow | `rgba(8, 11, 18, .58)` | прочий |  |
| `catalog/static/catalog/js/topic_map.js:124` |  | `#10141c` | прочий |  |
| `catalog/static/catalog/js/topic_map.js:124` |  | `#f5f5f3` | похож | --on-accent (ΔE 3.7) |
| `catalog/static/catalog/js/topic_map.js:130` |  | `#e7e9ef` | прочий |  |
| `catalog/static/catalog/js/topic_map.js:130` |  | `#1a1a1a` | похож | --brand-amber-ink (ΔE 3.4) |
| `catalog/static/catalog/js/topic_map.js:131` |  | `#a7aebc` | прочий |  |
| `catalog/static/catalog/js/topic_map.js:131` |  | `#5b6472` | прочий |  |
| `catalog/static/catalog/js/topic_map.js:132` |  | `#FF4D94` | прочий |  |
| `catalog/static/catalog/js/topic_map.js:132` |  | `#BE185D` | прочий |  |
| `catalog/static/catalog/js/topic_map.js:137` |  | `#8e96a4` | прочий |  |
| `catalog/static/catalog/js/topic_map.js:137` |  | `#5a6472` | прочий |  |
| `catalog/static/catalog/js/topic_map.js:158` |  | `#C8CEDA` | токен | --map-node · не CSS, руками |
| `catalog/static/catalog/js/topic_map.js:158` |  | `#4A5260` | токен | --map-node · тёмная тема изменится · не CSS, руками |
| `catalog/static/catalog/js/topic_map.js:178` |  | `#6794C1` | токен | --map-region · не CSS, руками |
| `catalog/static/catalog/js/topic_map.js:178` |  | `#3E6C99` | токен | --map-region · тёмная тема изменится · не CSS, руками |
| `catalog/static/catalog/js/topic_map_preview.js:337` |  | `#4A5260` | токен | --map-node · тёмная тема изменится · не CSS, руками |
| `catalog/static/catalog/js/topic_map_preview.js:339` |  | `#222` | похож | --on-btn (ΔE 3.1) |
| `catalog/templates/catalog/_catalog_filters_css.html:74` | background | `rgba(20,18,14,.45)` | прочий |  |
| `game/static/game/figure.css:11` | --gfig-d | `#2F6FED` | локальная | --gfig-d |
| `game/static/game/figure.css:12` | --gfig-s | `#E0563B` | локальная | --gfig-s |
| `game/static/game/figure.css:13` | --gfig-mr | `#8B3FE0` | локальная | --gfig-mr |
| `game/static/game/figure.css:14` | --gfig-mc | `#119C8A` | локальная | --gfig-mc |
| `game/static/game/figure.css:15` | --gfig-tax | `#2E9E44` | локальная | --gfig-tax |
| `game/static/game/figure.css:16` | --gfig-dwl | `#8C8C84` | локальная | --gfig-dwl |
| `game/static/game/figure.css:17` | --gfig-reg | `#B5791F` | локальная | --gfig-reg |
| `game/static/game/figure.css:18` | --gfig-atc | `#B5791F` | локальная | --gfig-atc |
| `game/static/game/figure.css:19` | --gfig-zone | `#C42A6B` | локальная | --gfig-zone |
| `game/static/game/figure.css:20` | --gfig-ghost | `#9AA0A6` | локальная | --gfig-ghost |
| `game/static/game/figure.css:22` | --gfig-ink | `#2a2f3a` | локальная | --gfig-ink |
| `game/static/game/figure.css:23` | --gfig-soft | `#5e6675` | локальная | --gfig-soft |
| `game/static/game/figure.css:24` | --gfig-canvas | `#ffffff` | локальная | --gfig-canvas |
| `game/static/game/figure.css:32` | --gfig-ink | `#d7dbe3` | локальная | --gfig-ink |
| `game/static/game/figure.css:33` | --gfig-soft | `#98a1b0` | локальная | --gfig-soft |
| `game/static/game/figure.css:34` | --gfig-canvas | `#10141c` | локальная | --gfig-canvas |
| `game/templates/game/game.html:1539` | background | `rgba(29, 26, 22, .5)` | прочий |  |
| `game/templates/game/game.html:1838` | box-shadow | `rgba(192,57,43,.35)` | прочий |  |
| `game/templates/game/game.html:6852` |  | `#BE185D` | прочий |  |
| `game/templates/game/game.html:6852` |  | `#FF4D94` | прочий |  |
| `game/templates/game/game.html:6852` |  | `#f5a623` | прочий |  |
| `game/templates/game/game.html:6852` |  | `#3fc77f` | токен | --green · не CSS, руками |
| `game/templates/game/game.html:6852` |  | `#4f7cff` | прочий |  |
| `olympiads/templates/olympiads/_logo.html:3` |  | `#fffce6` | токен | --surface · не CSS, руками |
| `olympiads/templates/olympiads/_logo.html:4` |  | `#00797a` | токен | --accent · тёмная тема изменится · не CSS, руками |
| `problems/static/platform/stats.js:27` | accent | `#BE185D` | прочий |  |
| `problems/static/platform/stats.js:28` | green | `#1d7e45` | прочий |  |
| `problems/static/platform/stats.js:29` | amber | `#b26b00` | прочий |  |
| `problems/static/platform/stats.js:30` | error | `#c0392b` | похож | --error (ΔE 2.2) |
| `problems/static/platform/stats.js:31` | text | `#5b6472` | прочий |  |
| `problems/templates/platform/profile.html:152` | background | `rgba(29, 26, 22, .55)` | прочий |  |
| `problems/templates/platform/profile.html:187` | background | `rgba(29, 26, 22, .58)` | прочий |  |
| `problems/templates/platform/profile.html:330` | background | `rgba(29, 26, 22, .55)` | прочий |  |
| `problems/templates/platform/profile.html:337` | background | `#1d1a16` | токен | --bg · не CSS, руками |
| `problems/templates/platform/profile.html:344` | box-shadow | `rgba(20, 18, 15, .62)` | прочий |  |
| `teacher/templates/teacher/assignment_print.html:49` | background | `#f4f4f4` | похож | --on-accent (ΔE 3.8) |
| `teacher/templates/teacher/assignment_print.html:50` | border-bottom | `#ccc` | прочий |  |
| `teacher/templates/teacher/assignment_print.html:54` | border | `#333` | похож | --act-ink (ΔE 2.8) |
| `teacher/templates/teacher/assignment_print.html:54` | background | `#333` | похож | --act-ink (ΔE 2.8) |
| `teacher/templates/teacher/assignment_print.html:56` | color | `#333` | похож | --act-ink (ΔE 2.8) |
| `teacher/templates/teacher/assignment_print.html:57` | color | `#555` | прочий |  |
| `teacher/templates/teacher/assignment_print.html:60` | color | `#333` | похож | --act-ink (ΔE 2.8) |
| `teacher/templates/teacher/assignment_print.html:79` | color | `#444` | прочий |  |
| `teacher/templates/teacher/assignment_print.html:85` | border-bottom | `#999` | похож | --medal-silver (ΔE 5.6) |
| `teacher/templates/teacher/assignment_print.html:88` | color | `#222` | похож | --on-btn (ΔE 3.1) |
| `teacher/templates/teacher/assignment_print.html:89` | border-left | `#999` | похож | --medal-silver (ΔE 5.6) |
| `teacher/templates/teacher/assignment_print.html:94` | border | `#666` | прочий |  |
| `teacher/templates/teacher/assignment_print.html:95` | color | `#333` | похож | --act-ink (ΔE 2.8) |
| `teacher/templates/teacher/assignment_print.html:98` | color | `#333` | похож | --act-ink (ΔE 2.8) |
| `teacher/templates/teacher/assignment_print.html:117` | border-top | `#999` | похож | --medal-silver (ΔE 5.6) |
| `teacher/templates/teacher/assignment_print.html:118` | color | `#444` | прочий |  |
| `teacher/templates/teacher/assignment_print.html:120` | border | `#999` | похож | --medal-silver (ΔE 5.6) |
| `teacher/templates/teacher/assignment_print.html:127` | color | `#333` | похож | --act-ink (ΔE 2.8) |
| `teacher/templates/teacher/assignment_print.html:129` | border-top | `#999` | похож | --medal-silver (ΔE 5.6) |
| `teacher/templates/teacher/work/compose.html:93` | background | `rgba(15,23,42,.55)` | прочий |  |
| `templates/_confirm.html:27` | background | `rgba(8, 11, 18, .55)` | прочий |  |
| `templates/_error_base.html:47` | border | `#e5e7eb` | прочий |  |
| `templates/_error_base.html:73` | color | `#6b7280` | прочий |  |
| `templates/_error_base.html:85` | color | `#6b7280` | прочий |  |
| `templates/_error_base.html:95` | border | `#e5e7eb` | прочий |  |
| `templates/_error_base.html:101` | background | `#1f2937` | прочий |  |
| `templates/_error_base.html:102` | border-color | `#1f2937` | прочий |  |
| `templates/_error_base.html:111` |  | `#fffce6` | токен | --surface · не CSS, руками |
| `templates/_error_base.html:111` |  | `#333331` | похож | --act-ink (ΔE 3.0) |
| `templates/_error_base.html:111` |  | `#00797a` | токен | --accent · тёмная тема изменится · не CSS, руками |
| `templates/_feedback.html:23` | background | `rgba(8, 11, 18, .55)` | прочий |  |
| `templates/_loader.html:33` |  | `#00797a` | токен | --accent · тёмная тема изменится · не CSS, руками |
| `templates/_nav.html:41` | background | `#1a1f2e` | прочий |  |
| `templates/_nav.html:122` | background | `rgba(214, 165, 37, .35)` | прочий |  |
| `templates/_nav.html:261` | background | `#1a1f2e` | прочий |  |
| `templates/_nav.html:336` |  | `#fffce6` | токен | --surface · не CSS, руками |
| `templates/_nav.html:337` |  | `#00797a` | токен | --accent · тёмная тема изменится · не CSS, руками |
| `templates/_wordmark.html:11` |  | `#00797a` | токен | --accent · тёмная тема изменится · не CSS, руками |
| `templates/email/code.html:10` | background | `#f4f4f2` | похож | --on-accent (ΔE 4.0) |
| `templates/email/code.html:11` |  | `#f4f4f2` | похож | --on-accent (ΔE 4.0) |
| `templates/email/code.html:13` | border | `#e2e2de` | прочий |  |
| `templates/email/code.html:14` | color | `#1f1f1d` | похож | --on-btn (ΔE 2.1) |
| `templates/email/code.html:17` | color | `#1f1f1d` | похож | --on-btn (ΔE 2.1) |
| `templates/email/code.html:20` | color | `#55554f` | прочий |  |
| `templates/email/code.html:23` | color | `#55554f` | прочий |  |
| `templates/email/code.html:24` |  | `#2f5d50` | прочий |  |
| `templates/email/code.html:26` | border-top | `#e2e2de` | прочий |  |
| `templates/email/code.html:26` | color | `#7a7a73` | похож | --focus (ΔE 5.9) |
| `templates/email/code.html:28` |  | `#2f5d50` | прочий |  |
| `templates/social/_buttons.html:23` | background | `#0077ff` | прочий |  |
| `vp/templates/vp/_styles.html:344` | background | `rgba(8, 11, 18, .55)` | прочий |  |
| `vp/templates/vp/_styles.html:356` | background | `rgba(8, 11, 18, .6)` | прочий |  |
| `vp/templates/vp/_styles.html:767` | background | `rgba(29, 26, 22, .55)` | прочий |  |
| `vp/templates/vp/_styles.html:1039` | background | `rgba(29, 26, 22, .55)` | прочий |  |

## Шрифты мимо `--font-ui`

| Файл:строка | Объявление |
|---|---|
| `calc2/static/calc2/70-scenes-math.js:806` | `font-family:' + family + '` |
| `calc2/static/calc2/70-scenes-math.js:814` | `font-family:' + family + '` |
| `calc2/static/calc2/calc2.css:233` | `font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif` |
| `calc2/static/calc2/calc2.css:630` | `font-family: ui-monospace, 'SF Mono', Menlo, monospace` |
| `calc2/static/calc2/calc2.css:895` | `font-family: ui-monospace, 'SF Mono', Menlo, monospace` |
| `calc2/static/calc2/calc2.css:1085` | `font-family: ui-monospace, 'SF Mono', Menlo, monospace` |
| `calc2/static/calc2/calc2.css:1090` | `font-family: ui-monospace, 'SF Mono', Menlo, monospace` |
| `calc2/static/calc2/calc2.css:1127` | `font-family: ui-monospace, 'SF Mono', Menlo, monospace` |
| `calc2/static/calc2/calc2.css:3897` | `font-family: ui-monospace, 'SF Mono', Menlo, Consolas, monospace` |
| `game/templates/game/game.html:899` | `font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` |
| `game/templates/game/set_missing.html:14` | `font-family: ui-monospace, SFMono-Regular, Menlo, monospace` |
| `game/templates/game/set_missing.html:19` | `font-family: ui-monospace, SFMono-Regular, Menlo, monospace` |
| `game/templates/game/set_page.html:45` | `font-family: ui-monospace, SFMono-Regular, Menlo, monospace` |
| `problems/static/platform/stats.js:42` | `font: { size: 11` |
| `problems/static/platform/stats.js:48` | `font: { size: 10` |
| `problems/static/platform/stats.js:50` | `font: { size: 10` |
| `problems/static/platform/stats.js:150` | `font: { size: 10` |
| `problems/static/platform/stats.js:287` | `font: { size: 9` |
| `teacher/templates/teacher/assignment_print.html:46` | `font: 12pt/1.5 Georgia, 'Times New Roman', serif` |
| `teacher/templates/teacher/assignment_print.html:51` | `font: 14px/1.4 system-ui, -apple-system, sans-serif` |
| `teacher/templates/teacher/game_set_detail.html:50` | `font-family: ui-monospace, SFMono-Regular, Menlo, monospace` |
| `teacher/templates/teacher/game_sets_list.html:43` | `font-family: ui-monospace, SFMono-Regular, Menlo, monospace` |
| `templates/_nav.html:466` | `font-family: ui-monospace, SFMono-Regular, Menlo, monospace` |
| `templates/email/code.html:14` | `font-family:Arial,Helvetica,sans-serif` |
| `templates/email/code.html:17` | `font-family:'Courier New',Courier,monospace` |
| `templates/email/code.html:20` | `font-family:Arial,Helvetica,sans-serif` |
| `templates/email/code.html:23` | `font-family:Arial,Helvetica,sans-serif` |
| `templates/email/code.html:26` | `font-family:Arial,Helvetica,sans-serif` |
| `templates/social/_buttons.html:16` | `font-family: -apple-system, system-ui,` |
| `vp/templates/vp/_styles.html:92` | `font-family: ui-monospace, 'SFMono-Regular', Menlo, monospace` |
| `vp/templates/vp/_styles.html:466` | `font-family: ui-monospace, 'SFMono-Regular', Menlo, monospace` |
| `vp/templates/vp/_styles.html:600` | `font-family: ui-monospace,` |
