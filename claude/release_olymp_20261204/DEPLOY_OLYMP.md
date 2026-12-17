# Выкатка 17.12: раздел «Олимпиады», Django 5.2.20, тренажёр ВП спрятан

> **Владелец:** Claude Code · **Создан:** 16.12.2026 · **Обновлён:** 17.12.2026, ночь: добавлены Django 5.2.20 и скрытие тренажёра ВП · **Статус:** готов, ждёт зонда боя и «да» Макара

Выполняет Андрей со своего Windows (PowerShell + ssh на сервер). Порядок: **решение Макара → код → бэкап → пакет → сухой
прогон → запись → флаг → проверки.** Каждый шаг с ⛔ — стоп: если вывод не такой, как
написано, дальше не идти, прислать вывод в тред.

Что в выкатке:
- код раздела: ветка **`claude/project-thread-m6l084`**, SHA — последний коммит ветки, его присылает Claude в треде (код раздела — `91ab6436`, сверху только эта инструкция). На бою, судя по сайту,
  стоит боевой выпуск 06.11 `ebeaf630` (графики и ВП); относительно него ветка добавляет
  ТОЛЬКО раздел олимпиад и четыре его точки в общем коде (режим «Оспорить оценку» в чате,
  промпт проверки тура, флаг `OLYMPIAD_AI_CHECK` — выключен, учёт в тесте согласия).
  Из общего: **Django 5.2.17 → 5.2.20** (закрывает 9 уязвимостей; других пакетов и
  Dockerfile это не касается, образ просто пересобирается) и **флаг `VP_SECTION_PUBLIC`**:
  при `0` тренажёр ВП пропадает из меню, карты сайта и экрана входа, его страницы отдают
  404 (персоналу открыты; ссылки на уже пройденные результаты работают). Миграции `olympiads` 0008–0017 — только новые
  таблицы и поля, данные не меняют, накатываются сами при старте `web`;
- справочник раздела (описания, уровни 2026/27, сроки, Ломоносов снят) — командой
  `import_olympiads_data` из файлов `data/olympiads/out/` в коде;
- данные одной командой `olympiads_transfer_import` из пакета: комплекты, PDF, позиции,
  ~8 150 новых задач олимпиад. Все задачи — **скрытые черновики**: каталог не меняется
  (команда это проверяет и откатывает запись, если счётчик сдвинулся);
- включение раздела флагом `OLYMPIADS_PUBLIC=1` и скрытие ВП флагом `VP_SECTION_PUBLIC=0`
  (решение Макара 16.12). Проверка ИИ (`OLYMPIAD_AI_CHECK`) остаётся выключенной.
- Графики (редизайн calc2) уже на бою с выпуска 06.11 `ebeaf630`, отдельно не выкатываются.

Пакет: **`olymp_pkg_v9_20261218.tar`**, 1 273 654 784 байт,
sha256 `8fe3b1ab6f6fc7dc45a6efe34747dbd768593421d5ba4ab68117d15d99ad66c4` (база v9: 410 из 444 главных туров
решаемы, темы у 4 766 новых задач; все PDF на месте). Пакеты `20261216c`, `20261217` и `20261218` заменены,
их не выкатывать.
Числа ниже — с репетиции на PostgreSQL 17 (18.12, пакет v9; сухой прогон совпал с v8 строка в строку). Строки «источников задач найдено /
будет заведено» и «задачи банка с другим текстом» на бою могут отличаться: их уточнит зонд.

---

## 0. До начала

- [ ] Макар написал «да» на выкатку в треде.
- [ ] Зонд боя прогнан (только чтение, `prod_probe.py` версии 3) и Claude его разобрал: источники,
      флаги олимпиад, правки банка после ноября.
- [ ] Claude прислал: ветку и SHA, sha256 пакета, ожидаемые числа сухого прогона; файл пакета
      пришёл от Макара в Telegram.
- [ ] Свободно на диске сервера ≥ 4 ГБ: `df -h /` (пакет ~1,2 ГБ лежит дважды — на хосте и
      в контейнере, плюс ~0,8 ГБ PDF в томе `media`).

## 1. Код

```bash
cd /srv/weconomics/app
git status -sb                     # ⛔ пусто, кроме строки ветки
git rev-parse HEAD                 # ЗАПИСАТЬ — это точка отката кода
git fetch origin claude/project-thread-m6l084
git merge-base --is-ancestor HEAD FETCH_HEAD && echo ff-ok   # ⛔ обязано сказать ff-ok
git merge --ff-only FETCH_HEAD
git rev-parse HEAD                 # ⛔ = SHA из сообщения Claude
```

⛔ Ожидается, что записанный выше HEAD — `ebeaf630…` или его потомок. Если `ff-ok` не напечаталось —
стоп, прислать `git log --oneline -3`: тогда на бою не то, что мы думаем, и перемотка унесла бы чужое.
Если Макар решит вливать через `main` — вместо `fetch`/`merge` обычный `git pull --ff-only`
после слияния PR, остальное так же.

## 2. Бэкап (база и том media)

```bash
sudo /srv/weconomics/app/deploy/backup.sh
sudo ls -la /srv/weconomics/backups/ | tail -3     # ⛔ два свежих файла: .dump.gz и media .tar.gz
```

## 3. Пересборка и миграции

```bash
cd /srv/weconomics/app/deploy
docker compose build web
docker compose up -d web ws
docker compose restart nginx
docker compose ps -a                                              # ⛔ web healthy, ws Up
docker compose exec web python manage.py showmigrations olympiads | tail -10   # ⛔ все [X], последняя 0017_variant_item_excluded_reason_500
docker compose exec web python manage.py makemigrations --check --dry-run     # ⛔ No changes detected
curl -sI https://weconomics.site/olympiads/ | head -1             # раздел ещё за флагом — страница «скоро»
```

## 3б. Справочник раздела

```bash
docker compose exec web python manage.py import_olympiads_data          # план, в базу не пишет
docker compose exec web python manage.py import_olympiads_data --yes
```

⛔ План: источники 68, олимпиады 17, уровни 58, этапы 32, даты 66, проходные баллы 9,
программы вузов 7, льготы 88, региональные организаторы 89, комплекты 12. После `--yes` —
«Залито.»; строка «ПРОПУЩЕНО: льгота finat…» ожидаема (олимпиады finat в справочнике нет).
Команда только добавляет и обновляет, ничего не удаляет.

## 4. Пакет: Mac → Telegram → Windows Андрея → сервер → контейнер

**На Mac (Макар, вместе с Claude)** — после приёмки работы Кодекса Claude собирает пакет и
кладёт рядом один файл `olymp_pkg_ГГГГММДД.tar` (~1,3 ГБ) и его sha256. Макар отправляет
файл Андрею в Telegram **как файл** (скрепка → «Файл», не «Фото или видео»: так Telegram
не пережимает и не режет; предел — 2 ГБ на файл). В пакете нет данных учеников — только
комплекты, PDF и задачи.

**На Windows Андрея (PowerShell):**

```powershell
cd $HOME\Downloads
Get-FileHash .\olymp_pkg_*.tar -Algorithm SHA256      # ⛔ = sha256 из сообщения Claude
scp .\olymp_pkg_*.tar <адрес из docs/SERVER.md «Как подключиться»>:/tmp/
```

`scp` в Windows 10/11 встроен. Обрыв — просто запустить `scp` ещё раз.

**На сервере:**

```bash
sudo mkdir -p /srv/weconomics/olymp_transfer && sudo mv /tmp/olymp_pkg_*.tar /srv/weconomics/olymp_transfer/
cd /srv/weconomics/olymp_transfer
sha256sum olymp_pkg_*.tar         # ⛔ = тот же sha256
sudo tar -xf olymp_pkg_*.tar      # появится папка olymp_pkg_ГГГГММДД
cd /srv/weconomics/app/deploy
docker compose cp /srv/weconomics/olymp_transfer/olymp_pkg_ГГГГММДД web:/tmp/olymp_pkg
```

## 5. Сухой прогон (в базу не пишет)

```bash
docker compose exec web python manage.py olympiads_transfer_import /tmp/olymp_pkg --report /tmp/olymp_dry.json
```

Ожидается (репетиция):

```
Перенос олимпиад — СУХОЙ ПРОГОН (в базу не писалось)
  задач новых в пакете: 8146
  задач уже на бою (повтор): 0
  задач банка по ссылке: 462
  источников задач найдено на бою: 2        ← на бою может быть до 5
  источников задач будет заведено: 3        ← вместе с предыдущей строкой всегда 5
  комплектов в пакете: 734
  позиций в пакете: 9727
  PDF в пакете: 1580
  рисунков в пакете: 2381
  задачи банка с другим текстом на бою: 330 ← на бою своё число, прислать как есть
```

⛔ Первая строка «СУХОЙ ПРОГОН», ошибок нет, числа как выше. Ошибка «Поля длиннее
предела базы» — стоп, прислать вывод. Особо:
`задач уже на бою (повтор)` — 0, `задачи банка с другим текстом на бою` — прислать как есть
(это не ошибка, Claude разберёт). Ошибка вида «Id новых задач уже заняты» или «На бою нет
олимпиад» — стоп, прислать вывод.

## 6. Запись

```bash
docker compose exec web python manage.py olympiads_transfer_import /tmp/olymp_pkg --apply --report /tmp/olymp_apply.json
docker compose cp web:/tmp/olymp_apply.json /srv/weconomics/olymp_transfer/olymp_apply.json
```

Ожидается (репетиция, ~35 с): `задач записано: 8146`, `пунктов записано: 23274`,
`ссылок на источник записано: 618`, `рисунков записано: 2381`, `позиций записано: 9727`,
`комплектов заведено: 734`, `PDF записей: 1580`, `PDF скопировано: 1437` (одинаковые файлы
кладутся один раз), `этапов заведено: 6`, `источников фактов заведено: 661`. Строки
«тем и меток без пары на бою» быть не должно.

⛔ Первая строка «ЗАПИСЬ», ошибок нет. Ошибка = запись откатилась целиком, база как до шага;
прислать вывод. Скопированные PDF при откате остаются в `media`, на них ничего не ссылается.

Повтор для проверки (ничего не меняет по сути, переписывает то же):

```bash
docker compose exec web python manage.py olympiads_transfer_import /tmp/olymp_pkg --rerun
```

⛔ Сухой прогон с `--rerun` проходит без ошибок, `задач уже на бою (повтор): 8146`,
`источников задач будет заведено: 0`.

## 7. Включить олимпиады, спрятать ВП

```bash
sudo sh -c 'grep -q "^OLYMPIADS_PUBLIC=" /srv/weconomics/.env || echo "OLYMPIADS_PUBLIC=1" >> /srv/weconomics/.env'
sudo sh -c 'grep -q "^VP_SECTION_PUBLIC=" /srv/weconomics/.env || echo "VP_SECTION_PUBLIC=0" >> /srv/weconomics/.env'
sudo grep -n "OLYMPIADS_PUBLIC\|OLYMPIAD_AI_CHECK\|VP_SECTION_PUBLIC" /srv/weconomics/.env
# ⛔ OLYMPIADS_PUBLIC=1; VP_SECTION_PUBLIC=0; AI_CHECK нет или 0
cd /srv/weconomics/app/deploy
docker compose up -d web          # пересоздать, чтобы прочитал .env
docker compose restart nginx
```

## 8. Проверки после выкатки

```bash
for u in /olympiads/ /olympiads/vseros/ /olympiads/calendar/; do
  echo "$u $(curl -s -o /dev/null -w '%{http_code}' https://weconomics.site$u)"; done   # ⛔ все 200
for u in /vp/ /vp/variants/; do
  echo "$u $(curl -s -o /dev/null -w '%{http_code}' https://weconomics.site$u)"; done   # ⛔ оба 404
curl -s https://weconomics.site/catalog/ | grep -c "Тренажёр ВП"                       # ⛔ 0
curl -s https://weconomics.site/sitemap.xml | grep -c "/vp/"                          # ⛔ 0
docker compose exec -T web python -c "import django; print(django.get_version())"    # ⛔ 5.2.20
docker compose exec -T web python manage.py shell -v 0 < /tmp/prod_probe.py > /tmp/olymp_probe_after.json
```

`olymp_probe_after.json` прислать Claude. Дальше Claude проверяет глазами: главная раздела,
страница ВсОШ, один тур «На время» до результата, PDF открывается, каталог задач не изменился.

## Откат

- **Вернуть тренажёр ВП:** убрать строку `VP_SECTION_PUBLIC=0` из `.env`,
  `docker compose up -d web && docker compose restart nginx`.
- **Спрятать раздел** (данные остаются): убрать `OLYMPIADS_PUBLIC=1` из `.env`,
  `docker compose up -d web && docker compose restart nginx`.
- **Откатить данные и код целиком** (только вместе с Claude): база — из бэкапа шага 2 по
  `docs/SERVER.md`, раздел «Бэкапы»; код — `git reset --hard <SHA из шага 1>` в клоне
  сервера, затем шаг 3 (сборка, `up -d web ws`, `restart nginx`).
