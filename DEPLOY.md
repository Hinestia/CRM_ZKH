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

> **Если PostgreSQL у вас уже установлен нативно** — сначала прочитайте
> раздел 4. Команда ниже поднимет базу в контейнере, то есть вторую СУБД
> на сервере; вам нужен вариант с оверлеем `docker-compose.native-db.yml`.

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

## 4. Нативный PostgreSQL

Если на сервере уже стоит PostgreSQL из пакетов Ubuntu, поднимать второй
в контейнере незачем. Оверлей `docker-compose.native-db.yml` убирает
сервис `db`: приложение, Celery и Beat остаются в контейнерах и ходят
в базу хоста.

### 4.1. База и учётная запись

```bash
sudo -u postgres psql -c "CREATE USER crm_zkh WITH PASSWORD 'ваш_пароль';"
sudo -u postgres psql -c "CREATE DATABASE crm_zkh OWNER crm_zkh;"
sudo -u postgres psql -c "ALTER DATABASE crm_zkh SET timezone TO 'Europe/Moscow';"
```

### 4.2. Разрешить подключения из контейнеров

По умолчанию PostgreSQL слушает только localhost, а контейнеры приходят
с адреса docker-сети — без двух правок подключения не будет.

Версия кластера в путях ниже — своя у каждой установки, посмотрите её
командой `pg_lsclusters` (для Ubuntu 24.04 это обычно 16).

В `/etc/postgresql/16/main/postgresql.conf`:

```ini
# localhost — для локальных клиентов, 172.17.0.1 — адрес docker0,
# через который приходят контейнеры. Слушать '*' тоже можно,
# но тогда порт открыт всем интерфейсам сервера.
listen_addresses = 'localhost,172.17.0.1'
```

В `/etc/postgresql/16/main/pg_hba.conf` — строкой **выше** остальных
правил `host`:

```
# CRM ЖКУ: подключения из контейнеров docker
host    crm_zkh    crm_zkh    172.16.0.0/12    scram-sha-256
```

Диапазон `172.16.0.0/12` покрывает и сеть по умолчанию (172.17.x), и
сети, которые compose создаёт под проект (172.18.x и дальше).

```bash
sudo systemctl reload postgresql
```

Порт наружу закрыть, если firewall включён:

```bash
sudo ufw allow from 172.16.0.0/12 to any port 5432 proto tcp
sudo ufw deny 5432
```

### 4.3. Настройки в .env

```ini
POSTGRES_DB=crm_zkh
POSTGRES_USER=crm_zkh
POSTGRES_PASSWORD=ваш_пароль
# Так контейнеры видят хост. Docker подставляет сюда адрес шлюза
# docker-сети — прописывать конкретный IP не нужно.
POSTGRES_HOST=host.docker.internal
POSTGRES_PORT=5432

# А так база видна с самого сервера: скрипты копирования работают
# с хоста, и host.docker.internal там не разрешается.
BACKUP_DB_HOST=localhost
```

### 4.4. Запуск

```bash
docker compose -f docker-compose.yml -f docker-compose.native-db.yml up --build -d
docker compose -f docker-compose.yml -f docker-compose.native-db.yml ps
```

Дальше все команды требуют обоих файлов. Удобно завести алиас:

```bash
echo "alias zkh='docker compose -f /opt/crm_zkh/docker-compose.yml -f /opt/crm_zkh/docker-compose.native-db.yml'" >> ~/.bashrc
source ~/.bashrc
zkh ps
zkh exec web python manage.py createsuperuser
```

С HTTPS файлов будет три:

```bash
docker compose -f docker-compose.yml \
               -f docker-compose.native-db.yml \
               -f docker-compose.tls.yml up -d
```

### 4.5. Если подключения нет

```bash
# Слушает ли Postgres адрес docker0
sudo ss -lntp | grep 5432

# Видит ли контейнер хост
docker compose -f docker-compose.yml -f docker-compose.native-db.yml \
  exec web python -c "import socket; print(socket.gethostbyname('host.docker.internal'))"

# Что именно отвечает база
sudo tail -50 /var/log/postgresql/postgresql-16-main.log
```

Типичные причины: не перезагружен PostgreSQL после правки конфигов;
правило в `pg_hba.conf` стоит ниже более общего и не срабатывает;
в старых версиях Docker (до 20.10) нет `host-gateway` — тогда вместо
`host.docker.internal` укажите в `.env` адрес docker0, обычно
`POSTGRES_HOST=172.17.0.1`.

Резервное копирование при нативной базе работает тем же
`./scripts/backup.sh`: режим определяется автоматически по тому, поднят
ли контейнер `db`. Принудительно — `DB_MODE=native ./scripts/backup.sh`.

## 5. HTTPS (если система смотрит в интернет)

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

## 6. Резервное копирование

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

## 7. Обновление версии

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

## 8. Повседневная эксплуатация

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

## 9. Что стоит проверить перед вводом в эксплуатацию

- [ ] `DJANGO_SECRET_KEY` и `POSTGRES_PASSWORD` изменены на свои
- [ ] `DJANGO_DEBUG=0` (значение по умолчанию)
- [ ] в `DJANGO_ALLOWED_HOSTS` указано имя сервера
- [ ] порт базы (5432) наружу не проброшен — в compose его нет; при
      нативной базе проверьте `listen_addresses` и firewall сервера
- [ ] `./scripts/backup.sh` отработал, и копия развернулась на тестовой машине
- [ ] cron с ежедневной копией добавлен и вывозит её за пределы сервера
- [ ] создан администратор и заведены учётные записи сотрудников
- [ ] заполнен справочник услуг и назначены тарифы — без них
      автоначисление пропустит счета
- [ ] шаблон договора `documents/templates_docx/contract.docx` заменён на
      согласованный юристом

## 10. Если что-то не работает

| Симптом | Причина | Что делать |
|---------|---------|------------|
| 400 Bad Request на всех страницах | имя сервера не указано | добавить его в `DJANGO_ALLOWED_HOSTS`, `docker compose restart web` |
| 500 на странице, в логах `Missing staticfiles manifest entry` | не отработал collectstatic | `docker compose exec web python manage.py collectstatic --noinput` |
| Страницы без стилей | nginx не видит том со статикой | `docker compose restart nginx` |
| PDF не формируется | не хватает библиотек WeasyPrint | пересобрать образ: `docker compose build --no-cache web` |
| Начисления не создаются | нет тарифов у счетов или беат не запущен | проверить `docker compose ps celery-beat` и тарифы в карточке счёта |
| `web` в статусе unhealthy | база не поднялась | `docker compose logs db`, проверить пароль в `.env` |
| `could not translate host name "db"` | забыт оверлей `native-db.yml` | добавить `-f docker-compose.native-db.yml` |
| `connection refused` к нативной базе | Postgres не слушает адрес docker0 | правка `listen_addresses`, см. раздел 4.2 |
| `no pg_hba.conf entry for host` | нет правила для сети докера | добавить строку с `172.16.0.0/12`, см. раздел 4.2 |
| Баланс разошёлся с начислениями | сбой при массовой правке в обход ORM | `docker compose exec web python manage.py recalc_balances` |
| 502 Bad Gateway от nginx | контейнер `web` лёг или недоступен | `docker compose logs web --tail=100`; в логе должно быть `Listening at: http://0.0.0.0:8000` |
| По локальному адресу открывается, по домену — нет | сеть, а не приложение | см. раздел 11 |

## 11. Внешний доступ не работает

Если по `http://IP-сервера:ПОРТ` система открывается, а по доменному
имени нет — приложение ни при чём: запрос до него не доходит. Разбор
идёт снаружи внутрь, каждый шаг отсекает половину вариантов.

**Шаг 1. Куда ведёт домен.**

```bash
getent hosts ВАШ.ДОМЕН          # адрес из DNS
curl -s https://api.ipify.org   # реальный внешний адрес сервера
```

Не совпали — запись DNS устарела, обновить у регистратора или в панели
динамического DNS. Совпали — идём дальше.

**Шаг 2. Сравнить два порта по одному маршруту.**

```bash
nc -zv ВАШ.ДОМЕН 22
nc -zv ВАШ.ДОМЕН 8080
```

Приём в том, что оба запроса идут одним путём и различаются только
номером порта, поэтому внешняя точка обзора (телефон, чужая сеть)
не нужна. Ответы читаются так:

| Ответ | Что означает |
|-------|--------------|
| `succeeded` | правило проброса есть и ведёт на живую службу |
| `Connection refused` | правило **есть**, но ведёт туда, где никто не слушает |
| таймаут, зависание | правила нет вовсе — пакеты отбрасываются |

Разница между отказом и таймаутом — ключевая: отказ означает активный
RST, то есть до какой-то машины пакет дошёл.

**Шаг 3. Посмотреть, что реально прилетает на сервер.**

```bash
sudo tcpdump -ni any tcp port 80 or tcp port 8080
```

и параллельно обратиться к домену. В выводе видно адрес назначения
и порт:

```
In   198.51.100.7.43052 > 192.168.10.199.80: Flags [S]     ← пришло на 80
Out  192.168.10.199.80  > 198.51.100.7.43052: Flags [R.]   ← сервер ответил RST
```

Здесь проброс ведёт на порт 80, а система опубликована на 8080 — мимо.
Лечится либо правкой правила на роутере, либо `HTTP_PORT=80` в `.env`
и пересозданием nginx: проще подстроиться под существующий проброс.

Если в дампе не появляется ничего — пакеты до машины не доходят,
и дело целиком в роутере.

**Про firewall.** Docker публикует порты в обход ufw: трафик идёт через
цепочки DNAT и FORWARD, а правила ufw живут в INPUT. Поэтому
опубликованный порт открыт, даже если в `ufw status` его нет, и добавлять
его туда бессмысленно. Ограничивать доступ к таким портам нужно в цепочке
`DOCKER-USER`.
