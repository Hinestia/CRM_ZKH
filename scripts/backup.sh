#!/usr/bin/env sh
# Резервная копия базы CRM ЖКУ.
#
# Запуск с сервера, из каталога проекта:
#   ./scripts/backup.sh
#
# Работает и с базой в контейнере, и с нативным PostgreSQL: режим
# определяется автоматически по тому, поднят ли сервис db. Принудительно
# задаётся переменной DB_MODE=docker|native.
#
# Копия кладётся в ./backups, хранятся последние KEEP_DAYS дней.
set -eu

KEEP_DAYS="${KEEP_DAYS:-30}"
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

# shellcheck disable=SC1091
[ -f .env ] && . ./.env

DB_NAME="${POSTGRES_DB:-crm_zkh}"
DB_USER="${POSTGRES_USER:-crm_zkh}"
DB_PORT="${POSTGRES_PORT:-5432}"
# POSTGRES_HOST — адрес для контейнеров (host.docker.internal), с хоста
# он не разрешается, поэтому у скриптов свой адрес.
DB_HOST="${BACKUP_DB_HOST:-localhost}"

if [ -z "${DB_MODE:-}" ]; then
    if docker compose ps --services --status running 2>/dev/null | grep -qx db; then
        DB_MODE=docker
    else
        DB_MODE=native
    fi
fi

mkdir -p backups
STAMP="$(date +%Y-%m-%d_%H-%M)"
FILE="crm_zkh_${STAMP}.sql.gz"

echo "Создаю копию ${FILE} (режим: ${DB_MODE})…"

case "$DB_MODE" in
    docker)
        # pg_dump пишет внутрь контейнера, в примонтированный ./backups —
        # так дамп не проходит через stdout докера и не рискует испортиться.
        docker compose exec -T db sh -c \
            "pg_dump -U '${DB_USER}' -d '${DB_NAME}' --clean --if-exists | gzip > '/backups/${FILE}'"
        ;;
    native)
        command -v pg_dump >/dev/null 2>&1 || {
            echo "pg_dump не найден. Установите: sudo apt install postgresql-client" >&2
            exit 1
        }
        PGPASSWORD="${POSTGRES_PASSWORD:-}" pg_dump \
            -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" \
            --clean --if-exists | gzip > "backups/${FILE}"
        ;;
    *)
        echo "Неизвестный DB_MODE: ${DB_MODE} (ожидается docker или native)" >&2
        exit 1
        ;;
esac

# Пустой или обрезанный дамп хуже отсутствующего: его заметят только
# при восстановлении. Проверяем, что архив целый и не пустой.
gzip -t "backups/${FILE}" || { echo "Архив повреждён, копия негодна!" >&2; exit 1; }
if [ "$(gzip -dc "backups/${FILE}" | head -c 200 | wc -c)" -lt 100 ]; then
    echo "Дамп подозрительно мал — проверьте доступ к базе." >&2
    exit 1
fi

SIZE="$(du -h "backups/${FILE}" | cut -f1)"
echo "Готово: backups/${FILE} (${SIZE})"

echo "Удаляю копии старше ${KEEP_DAYS} дней…"
find backups -name 'crm_zkh_*.sql.gz' -type f -mtime "+${KEEP_DAYS}" -print -delete

echo "Сейчас копий: $(find backups -name 'crm_zkh_*.sql.gz' -type f | wc -l | tr -d ' ')"
