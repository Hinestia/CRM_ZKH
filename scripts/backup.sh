#!/usr/bin/env sh
# Резервная копия базы CRM ЖКУ.
#
# Запуск с сервера, из каталога проекта:
#   ./scripts/backup.sh
#
# Копия кладётся в ./backups (каталог смонтирован в контейнер db).
# Хранятся последние KEEP_DAYS дней, остальное удаляется.
set -eu

KEEP_DAYS="${KEEP_DAYS:-30}"
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

# shellcheck disable=SC1091
[ -f .env ] && . ./.env

DB_NAME="${POSTGRES_DB:-crm_zkh}"
DB_USER="${POSTGRES_USER:-crm_zkh}"
STAMP="$(date +%Y-%m-%d_%H-%M)"
FILE="crm_zkh_${STAMP}.sql.gz"

echo "Создаю копию ${FILE}…"
# pg_dump пишет внутрь контейнера, в примонтированный ./backups —
# так дамп не проходит через stdout докера и не рискует испортиться.
docker compose exec -T db sh -c \
  "pg_dump -U '${DB_USER}' -d '${DB_NAME}' --clean --if-exists | gzip > '/backups/${FILE}'"

SIZE="$(du -h "backups/${FILE}" | cut -f1)"
echo "Готово: backups/${FILE} (${SIZE})"

echo "Удаляю копии старше ${KEEP_DAYS} дней…"
find backups -name 'crm_zkh_*.sql.gz' -type f -mtime "+${KEEP_DAYS}" -print -delete

echo "Сейчас копий: $(find backups -name 'crm_zkh_*.sql.gz' -type f | wc -l | tr -d ' ')"
