# Развёртывание на сервере

Инструкция для одного сервера с Docker. Система внутренняя, нагрузка —
десятки одновременных сотрудников, поэтому всё живёт в одном
`docker compose`: приложение, база, Redis, воркеры Celery и nginx.

## 1. Что нужно на сервере

* Linux с Docker Engine 24+ и плагином Compose v2
  (`docker --version`, `docker compose version`);
* 2 ядра, 4 ГБ ОЗУ, 20 ГБ диска — с запасом для базы и резервных копий;
* открытый порт: 8080 для внутренней сети или 80/443 для публикации наружу.

```bash
# Debian/Ubuntu, если Docker ещё не установлен
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker "$USER"   # перелогиньтесь после этого
```

## 2. Забрать код и подготовить настройки

```bash
sudo mkdir -p /opt/crm_zkh && sudo chown "$USER" /opt/crm_zkh
git clone https://github.com/Hinestia/CRM_ZKH.git /opt/crm_zkh
cd /opt/crm_zkh

cp .env.example .env
```

В `.env` обязательно поменять три вещи:

```bash
# Свой ключ подписи сессий — с ключом из примера система небезопасна
python3 -c "import secrets; print('DJANGO_SECRET_KEY=' + secrets.token_urlsafe(64))"

# Свой пароль к базе
python3 -c "import secrets; print('POSTGRES_PASSWORD=' + secrets.token_urlsafe(24))"
```

И указать, по какому имени к системе обращаются:

```ini
DJANGO_ALLOWED_HOSTS=zkh.example.ru,10.0.0.5,localhost,127.0.0.1,web,nginx
```

Django отклоняет запросы с чужим заголовком `Host`, поэтому имя или
IP-адрес сервера здесь должны быть перечислены — иначе на все страницы
придёт 400.

Остальные значения (`ACCRUAL_RUN_DAY`, `GUNICORN_WORKERS`) можно оставить
как есть и поправить позже.

## 3. Первый запуск

```bash
docker compose up --build -d
docker compose ps          # все сервисы должны быть Up, web — healthy
docker compose logs -f web # смотрим, как прошли миграции
```

Контейнер `web` при старте сам применяет миграции, собирает статику,
создаёт группы прав `admin`/`staff`, расписание автоначисления и шаблон
договора. Отдельно делать ничего не нужно.

Создайте первого администратора:

```bash
docker compose exec web python manage.py createsuperuser
```

Суперпользователь получает роль `admin` автоматически, так что все
разделы CRM ему доступны сразу. Остальных сотрудников заводите уже
из интерфейса — раздел «Сотрудники»: там выбирается роль
(`admin` или `staff`) и учётная запись попадает в нужную группу прав.

Проверка: `http://СЕРВЕР:8080/` — экран входа, `http://СЕРВЕР:8080/healthz`
отвечает `{"status": "ok"}`.

## 4. HTTPS (если система смотрит в интернет)

Во внутренней сети можно остаться на HTTP из шага 3. Для публикации
наружу нужен сертификат.

В `.env`:

```ini
DJANGO_USE_HTTPS=1
SERVER_NAME=zkh.example.ru
```

Сертификат выпускается до первого запуска nginx с TLS — иначе nginx не
стартует, не найдя файлов сертификата:

```bash
docker compose stop nginx

docker run --rm -p 80:80 \
  -v "$PWD/docker/certbot/conf:/etc/letsencrypt" \
  -v "$PWD/docker/certbot/www:/var/www/certbot" \
  certbot/certbot certonly --standalone \
  -d zkh.example.ru --agree-tos -m admin@example.ru --no-eff-email

docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d
```

Дальше сертификат продлевает контейнер `certbot` из оверлея: он
проверяет срок каждые 12 часов. Все последующие команды с TLS требуют
обоих файлов:

```bash
docker compose -f docker-compose.yml -f docker-compose.tls.yml <команда>
```

Чтобы не повторять это каждый раз, добавьте в `~/.bashrc`:

```bash
alias zkh='docker compose -f /opt/crm_zkh/docker-compose.yml -f /opt/crm_zkh/docker-compose.tls.yml'
```

`DJANGO_USE_HTTPS=1` включает secure-cookies, HSTS и редирект на HTTPS.
Не выставляйте его без работающего сертификата — система перестанет
открываться.

## 5. Резервное копирование

Это система начислений: потеря базы означает потерю расчётов с
нанимателями. Копии обязательны с первого дня.

```bash
./scripts/backup.sh                   # копия в ./backups, ротация 30 дней
./scripts/restore.sh backups/crm_zkh_2026-08-27_03-00.sql.gz
```

Ежедневный запуск в 3 ночи:

```bash
crontab -e
```

```cron
0 3 * * * cd /opt/crm_zkh && ./scripts/backup.sh >> /var/log/zkh-backup.log 2>&1
```

Каталог `./backups` смонтирован в контейнер базы, поэтому дамп пишется
напрямую, минуя вывод докера.

**Копии на том же сервере от отказа диска не спасают.** Настройте вывоз
на другую машину, например:

```cron
30 3 * * * rsync -a /opt/crm_zkh/backups/ backup@nas:/srv/zkh/
```

Раз в квартал проверяйте, что копия действительно разворачивается:
восстановите её на тестовой машине и сверьте балансы командой
`python manage.py recalc_balances` — она должна сообщить «исправлено: 0».

## 6. Обновление версии

```bash
cd /opt/crm_zkh
./scripts/backup.sh              # сначала копия, всегда
git pull
docker compose up --build -d     # миграции применятся при старте web
docker compose ps
```

Простой на время пересборки — около минуты. Если что-то пошло не так:

```bash
git checkout <предыдущий-коммит>
docker compose up --build -d
./scripts/restore.sh backups/<копия перед обновлением>
```

Откат базы нужен, только если обновление успело применить миграции,
меняющие схему.

## 7. Повседневная эксплуатация

```bash
docker compose ps                        # статусы, healthcheck
docker compose logs -f web               # журнал приложения
docker compose logs -f celery            # журнал начислений
docker compose restart web               # перезапуск без пересборки
docker compose exec web python manage.py <команда>
```

Журналы ограничены: 5 файлов по 10 МБ на сервис, ротацию делает Docker.

Что проверять после первого числа месяца — автоначисление отработало:

```bash
docker compose logs celery-beat | grep monthly_accrual
docker compose exec web python manage.py shell -c \
  "from billing.models import Accruals, month_start; \
   print(Accruals.objects.filter(period_month=month_start()).count())"
```

Если начисление почему-то не прошло, его можно запустить вручную из
раздела «Начисления» — операция идемпотентна и дублей не создаст.

## 8. Что стоит проверить перед вводом в эксплуатацию

- [ ] `DJANGO_SECRET_KEY` и `POSTGRES_PASSWORD` изменены на свои
- [ ] `DJANGO_DEBUG=0` (значение по умолчанию)
- [ ] в `DJANGO_ALLOWED_HOSTS` указано имя сервера
- [ ] порт базы (5432) наружу не проброшен — в compose его нет, проверьте
      firewall сервера
- [ ] `./scripts/backup.sh` отработал, и копия развернулась на тестовой машине
- [ ] cron с ежедневной копией добавлен и вывозит её за пределы сервера
- [ ] создан администратор и заведены учётные записи сотрудников
- [ ] заполнен справочник услуг и назначены тарифы — без них
      автоначисление пропустит счета
- [ ] шаблон договора `documents/templates_docx/contract.docx` заменён на
      согласованный юристом

## 9. Если что-то не работает

| Симптом | Причина | Что делать |
|---------|---------|------------|
| 400 Bad Request на всех страницах | имя сервера не указано | добавить его в `DJANGO_ALLOWED_HOSTS`, `docker compose restart web` |
| 500 на странице, в логах `Missing staticfiles manifest entry` | не отработал collectstatic | `docker compose exec web python manage.py collectstatic --noinput` |
| Страницы без стилей | nginx не видит том со статикой | `docker compose restart nginx` |
| PDF не формируется | не хватает библиотек WeasyPrint | пересобрать образ: `docker compose build --no-cache web` |
| Начисления не создаются | нет тарифов у счетов или беат не запущен | проверить `docker compose ps celery-beat` и тарифы в карточке счёта |
| `web` в статусе unhealthy | база не поднялась | `docker compose logs db`, проверить пароль в `.env` |
| Баланс разошёлся с начислениями | сбой при массовой правке в обход ORM | `docker compose exec web python manage.py recalc_balances` |
