#!/bin/bash
# Банк площадки dev как на сайте: задачи, темы, теги, решения, рисунки, векторы.
#
#     /srv/weconomics/dev/app/deploy/dev_bank_sync.sh          # сверить, ничего не менять
#     /srv/weconomics/dev/app/deploy/dev_bank_sync.sh --yes    # записать на dev
#
# Каждую ночь после копии сайта его запускает weconomics-dev-bank-sync.timer.
#
# ⚠️ САЙТ НЕ ТРОГАЕТСЯ: источник — ночной файл копии, боевая база не читается.
# ⚠️ ЛЮДЕЙ ЗДЕСЬ НЕТ. Из копии достаются ТОЛЬКО таблицы банка (их называет
# `bank_mirror --tables`), во временную базу *_bank_dev, и она потом удаляется.
# Этим скрипт отличается от dev_refresh.sh: тот пересоздаёт базу целиком и
# стирает то, что живёт только на dev (олимпиады, доски, переписку помощника).
# Устройство и причины — docs/adr/0190-dev-bank-mirrors-prod-nightly.md.
set -euo pipefail

DEV_DIR=/srv/weconomics/dev
APP_DIR="${DEV_DIR}/app"
COMPOSE_FILE=deploy/docker-compose.dev-site.yml
PROD_COMPOSE_DIR=/srv/weconomics/app/deploy
PROD_ENV=/srv/weconomics/.env
BACKUP_DIR=/srv/weconomics/backups
DEV_BACKUP_DIR="${DEV_DIR}/backups"
KEEP=1
# Диск у площадки и сайта общий: меньше этого остатка скрипт не начинает.
MIN_FREE_GB=6

# ── Предохранитель: только база площадки (как в dev_refresh.sh) ──────────────
DEV_ENV="${DEV_DIR}/.env"
[ -f "$DEV_ENV" ] || { echo "Нет ${DEV_ENV} — это не сервер площадки." >&2; exit 1; }
DEV_DB=$(sed -n 's/^DATABASE_URL=//p' "$DEV_ENV" | head -1 | sed 's/?.*//; s#.*/##')
case "$DEV_DB" in
    *_dev) : ;;
    *) echo "ОТКАЗ: база в DATABASE_URL называется «${DEV_DB}», а не *_dev." >&2; exit 1 ;;
esac
BANK_DB="${DEV_DB%_dev}_bank_dev"

FREE_GB=$(df -BG --output=avail "$DEV_DIR" | tail -1 | tr -dc '0-9')
[ "$FREE_GB" -ge "$MIN_FREE_GB" ] || {
    echo "ОТКАЗ: на диске ${FREE_GB} ГБ, нужно не меньше ${MIN_FREE_GB}." >&2; exit 1; }

LAST=$(sudo sh -c "ls -1 ${BACKUP_DIR}/weconomics-2*.dump.gz | sort | tail -1")
[ -n "$LAST" ] || { echo "В ${BACKUP_DIR} нет ни одного дампа." >&2; exit 1; }
PGUSER=$(sudo sed -n 's/^POSTGRES_USER=//p' "$PROD_ENV" | head -1)
[ -n "$PGUSER" ] || { echo "Не прочитался POSTGRES_USER из ${PROD_ENV}." >&2; exit 1; }

# Имя проекта и файл описания берутся из каталога, поэтому cd, а не флаг.
pg() { (cd "$PROD_COMPOSE_DIR" && docker compose exec -T postgres "$@"); }
sql() { pg psql -v ON_ERROR_STOP=1 -q -U "$PGUSER" -d postgres -c "$1"; }
# Разовый контейнер площадки: те же код и пределы памяти, что у web-dev.
dev_sh() {
    docker compose -f "$COMPOSE_FILE" run --rm -T --no-deps --entrypoint sh web-dev -c "$1"
}

cd "$APP_DIR"
echo "Копия сайта: $LAST"
echo "Площадка:    ${DEV_DB}"

TABLES=$(dev_sh 'python manage.py bank_mirror --tables' | tr -d '\r' | grep -E '^problems_[a-z_]+$')
[ -n "$TABLES" ] || { echo "Не получен список таблиц банка." >&2; exit 1; }
ARGS=()
for TABLE in $TABLES; do ARGS+=(-t "$TABLE"); done

# Обрыв на любом шаге не оставляет на диске ни временной базы, ни недописанной копии.
trap 'sql "DROP DATABASE IF EXISTS ${BANK_DB};" || true; rm -f "$DEV_BACKUP_DIR"/*.part' EXIT
sql "DROP DATABASE IF EXISTS ${BANK_DB};"
sql "CREATE DATABASE ${BANK_DB} OWNER ${PGUSER};"
echo "── достаю таблицы банка ──"
# ⚠️ `cat` дочитывает хвост: pg_restore забирает нужные таблицы и закрывает вход
# раньше конца файла, gunzip получает SIGPIPE, и pipefail роняет скрипт (код 141).
sudo gunzip -c "$LAST" | {
    pg pg_restore -U "$PGUSER" -d "$BANK_DB" \
        --no-owner --no-privileges --exit-on-error "${ARGS[@]}"
    cat > /dev/null
}
# `pg_restore -t` индексов не везёт, а связи читаются по номеру задачи.
for TABLE in $TABLES; do
    pg psql -v ON_ERROR_STOP=1 -q -U "$PGUSER" -d "$BANK_DB" -c "
        DO \$\$ BEGIN
          IF EXISTS (SELECT 1 FROM information_schema.columns
                     WHERE table_name = '${TABLE}' AND column_name = 'problem_id')
          THEN CREATE INDEX ON ${TABLE} (problem_id);
          ELSE CREATE INDEX ON ${TABLE} (id); END IF; END \$\$;"
done

APPLY=""
if [ "${1:-}" = "--yes" ]; then
    APPLY="--apply --similar"
    echo "── копия базы площадки ──"
    mkdir -p "$DEV_BACKUP_DIR" && chmod 700 "$DEV_BACKUP_DIR"
    # Копия весит меньше самой базы, запись добавит примерно размер временной.
    NEED_GB=$(pg psql -tA -U "$PGUSER" -d postgres -c \
        "SELECT ceil((pg_database_size('${DEV_DB}') + pg_database_size('${BANK_DB}')) / 1e9)")
    FREE_GB=$(df -BG --output=avail "$DEV_DIR" | tail -1 | tr -dc '0-9')
    echo "Свободно ${FREE_GB} ГБ, нужно до ${NEED_GB} ГБ и запас ${MIN_FREE_GB} ГБ"
    [ "$((FREE_GB - NEED_GB))" -ge "$MIN_FREE_GB" ] || {
        echo "ОТКАЗ: после записи сайту останется меньше ${MIN_FREE_GB} ГБ." >&2; exit 1; }
    OUT="${DEV_BACKUP_DIR}/${DEV_DB}-$(date +%Y%m%d-%H%M%S).dump"
    pg pg_dump -Fc -U "$PGUSER" -d "$DEV_DB" > "${OUT}.part"
    pg pg_restore --list < "${OUT}.part" > /dev/null
    mv "${OUT}.part" "$OUT"
    echo "$OUT ($(du -h "$OUT" | cut -f1))"
    ls -1 "$DEV_BACKUP_DIR"/"${DEV_DB}"-*.dump | sort | head -n -"$KEEP" | xargs -r rm -f
fi

echo "── сверяю банк ──"
# Адрес временной базы собирается ВНУТРИ контейнера: пароль не попадает ни в
# аргументы команд, ни в журнал.
dev_sh "set -e
DATABASE_URL=\"\${DATABASE_URL%/*}/${BANK_DB}\" python manage.py bank_mirror --export /tmp/bank
python manage.py bank_mirror --package /tmp/bank ${APPLY}"

[ -n "$APPLY" ] || echo "Это СВЕРКА, на dev ничего не записано. Записать: $0 --yes"
