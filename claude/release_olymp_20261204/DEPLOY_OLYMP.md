# Выкатка раздела «Олимпиады» на бой

> **Владелец:** Claude Code · **Создан:** 16.12.2026 · **Статус:** черновик, ждёт итогового пакета

Выполняет Андрей со своего Windows (PowerShell + ssh на сервер). Порядок: **решение Макара → код → бэкап → пакет → сухой
прогон → запись → флаг → проверки.** Каждый шаг с ⛔ — стоп: если вывод не такой, как
написано, дальше не идти, прислать вывод в тред.

Что в выкатке:
- код раздела (ветка ниже) и миграции `olympiads` 0008–0016 — только новые таблицы и
  поля, данные не меняют, накатываются сами при старте `web`;
- данные одной командой `olympiads_transfer_import` из пакета: комплекты, PDF, позиции,
  ~8 150 новых задач олимпиад. Все задачи — **скрытые черновики**: каталог не меняется
  (команда это проверяет и откатывает запись, если счётчик сдвинулся);
- включение раздела флагом `OLYMPIADS_PUBLIC=1`. Проверка ИИ (`OLYMPIAD_AI_CHECK`)
  остаётся выключенной.

Числа «ожидается» ниже допишет Claude, когда соберёт итоговый пакет после Кодекса.

---

## 0. До начала

- [ ] Макар написал «да» на выкатку в треде.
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
docker compose exec web python manage.py showmigrations olympiads | tail -10   # ⛔ все [X], последняя 0016
docker compose exec web python manage.py makemigrations --check --dry-run     # ⛔ No changes detected
curl -sI https://weconomics.site/olympiads/ | head -1             # раздел ещё за флагом — страница «скоро»
```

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

⛔ Первая строка «СУХОЙ ПРОГОН», ошибок нет, числа как в сообщении Claude. Особо:
`задач уже на бою (повтор)` — 0, `задачи банка с другим текстом на бою` — прислать как есть
(это не ошибка, Claude разберёт). Ошибка вида «Id новых задач уже заняты» или «На бою нет
олимпиад» — стоп, прислать вывод.

## 6. Запись

```bash
docker compose exec web python manage.py olympiads_transfer_import /tmp/olymp_pkg --apply --report /tmp/olymp_apply.json
docker compose cp web:/tmp/olymp_apply.json /srv/weconomics/olymp_transfer/olymp_apply.json
```

⛔ Первая строка «ЗАПИСЬ», ошибок нет. Ошибка = запись откатилась целиком, база как до шага;
прислать вывод. Скопированные PDF при откате остаются в `media`, на них ничего не ссылается.

Повтор для проверки (ничего не меняет по сути, переписывает то же):

```bash
docker compose exec web python manage.py olympiads_transfer_import /tmp/olymp_pkg --rerun
```

⛔ Сухой прогон с `--rerun` проходит без ошибок, `задач уже на бою (повтор)` = числу новых задач.

## 7. Включить раздел

```bash
sudo sh -c 'grep -q "^OLYMPIADS_PUBLIC=" /srv/weconomics/.env || echo "OLYMPIADS_PUBLIC=1" >> /srv/weconomics/.env'
sudo grep -n "OLYMPIADS_PUBLIC\|OLYMPIAD_AI_CHECK" /srv/weconomics/.env   # ⛔ OLYMPIADS_PUBLIC=1; AI_CHECK нет или 0
cd /srv/weconomics/app/deploy
docker compose up -d web          # пересоздать, чтобы прочитал .env
docker compose restart nginx
```

## 8. Проверки после выкатки

```bash
for u in /olympiads/ /olympiads/vseros/ /olympiads/calendar/; do
  echo "$u $(curl -s -o /dev/null -w '%{http_code}' https://weconomics.site$u)"; done   # ⛔ все 200
docker compose exec -T web python manage.py shell -v 0 < /tmp/prod_probe.py > /tmp/olymp_probe_after.json
```

`olymp_probe_after.json` прислать Claude. Дальше Claude проверяет глазами: главная раздела,
страница ВсОШ, один тур «На время» до результата, PDF открывается, каталог задач не изменился.

## Откат

- **Спрятать раздел** (данные остаются): убрать `OLYMPIADS_PUBLIC=1` из `.env`,
  `docker compose up -d web && docker compose restart nginx`.
- **Откатить данные и код целиком** (только вместе с Claude): база — из бэкапа шага 2 по
  `docs/SERVER.md`, раздел «Бэкапы»; код — `git reset --hard <SHA из шага 1>` в клоне
  сервера, затем шаг 3 (сборка, `up -d web ws`, `restart nginx`).
