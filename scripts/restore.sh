#!/usr/bin/env sh
# Восстановление базы CRM ЖКУ из резервной копии.
#
#   ./scripts/restore.sh backups/crm_zkh_2026-08-27_03-00.sql.gz
#
# ВНИМАНИЕ: операция перезаписывает текущую базу. Приложение и фоновые
# задачи на время восстановления останавливаются, чтобы никто не писал
# в базу параллельно.
set -eu

if [ $# -ne 1 ]; then
    echo "Укажите файл копии: $0 backups/crm_zkh_ГГГГ-ММ-ДД_ЧЧ-ММ.sql.gz" >&2
    exit 1
fi

DUMP="$1"
[ -f "$DUMP" ] || { echo "Файл не найден: $DUMP" >&2; exit 1; }

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

# shellcheck disable=SC1091
[ -f .env ] && . ./.env
DB_NAME="${POSTGRES_DB:-crm_zkh}"
DB_USER="${POSTGRES_USER:-crm_zkh}"

printf 'Текущая база %s будет перезаписана из %s. Продолжить? [y/N] ' "$DB_NAME" "$DUMP"
read -r answer
case "$answer" in
    y|Y|yes|да) ;;
    *) echo "Отменено."; exit 0 ;;
esac

echo "Останавливаю приложение и фоновые задачи…"
docker compose stop web celery celery-beat

echo "Восстанавливаю…"
gunzip -c "$DUMP" | docker compose exec -T db psql -U "$DB_USER" -d "$DB_NAME" -v ON_ERROR_STOP=1

echo "Запускаю обратно…"
docker compose start web celery celery-beat

echo "Готово. Проверьте: docker compose exec web python manage.py recalc_balances"
