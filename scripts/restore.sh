#!/usr/bin/env sh
# Восстановление базы CRM ЖКУ из резервной копии.
#
#   ./scripts/restore.sh backups/crm_zkh_2026-08-27_03-00.sql.gz
#
# Как и backup.sh, работает с базой в контейнере и с нативной;
# режим задаётся переменной DB_MODE=docker|native или определяется сам.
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
DB_PORT="${POSTGRES_PORT:-5432}"
DB_HOST="${BACKUP_DB_HOST:-localhost}"

if [ -z "${DB_MODE:-}" ]; then
    if docker compose ps --services --status running 2>/dev/null | grep -qx db; then
        DB_MODE=docker
    else
        DB_MODE=native
    fi
fi

printf 'Текущая база %s будет перезаписана из %s. Продолжить? [y/N] ' "$DB_NAME" "$DUMP"
read -r answer
case "$answer" in
    y|Y|yes|да) ;;
    *) echo "Отменено."; exit 0 ;;
esac

# Остановка не критична: стек может быть уже погашен или разворачиваться
# на ещё пустом сервере. Предупреждаем, но восстановление не срываем.
echo "Останавливаю приложение и фоновые задачи…"
docker compose stop web celery celery-beat 2>/dev/null || {
    echo "  не удалось остановить контейнеры — продолжаю."
    echo "  убедитесь, что в базу сейчас никто не пишет."
}

echo "Восстанавливаю (режим: ${DB_MODE})…"
case "$DB_MODE" in
    docker)
        gunzip -c "$DUMP" | docker compose exec -T db \
            psql -U "$DB_USER" -d "$DB_NAME" -v ON_ERROR_STOP=1
        ;;
    native)
        gunzip -c "$DUMP" | PGPASSWORD="${POSTGRES_PASSWORD:-}" psql \
            -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -v ON_ERROR_STOP=1
        ;;
    *)
        echo "Неизвестный DB_MODE: ${DB_MODE}" >&2
        docker compose start web celery celery-beat 2>/dev/null || true
        exit 1
        ;;
esac

echo "Запускаю обратно…"
docker compose start web celery celery-beat 2>/dev/null \
    || echo "  контейнеры не запущены — поднимите стек вручную."

echo "Готово. Проверьте: docker compose exec web python manage.py recalc_balances"
