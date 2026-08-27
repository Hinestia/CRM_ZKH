# CRM учёта ЖКУ

Внутренняя система начисления и учёта жилищно-коммунальных услуг для
сотрудников предприятия. Наниматели доступа к системе не имеют.

## Стек

| Слой | Технология |
|------|------------|
| Backend | Django 5.2 + Django REST Framework |
| База данных | PostgreSQL 16 |
| Фоновые задачи | Celery + Celery Beat + Redis |
| Frontend | Django-шаблоны + HTMX (модальные окна без перезагрузки) |
| Документы | docxtpl (договоры .docx) + WeasyPrint (PDF квитанций и отчётов) |
| Развёртывание | Docker Compose: web, db, redis, celery, celery-beat, nginx |

## Структура приложений

```
config/      настройки, Celery, корневые URL и роутер DRF
users/       сотрудники (Employee), роли, права, экран входа
accounts/    лицевые счета, проживающие, договоры найма
billing/     услуги, история тарифов, начисления, платежи, задачи Celery
documents/   генерация договоров, квитанций и отчётов
templates/   шаблоны интерфейса и печатных форм
static/      дизайн-система Nocturne и клиентские скрипты
tests/       тесты критичной бизнес-логики
```

## Быстрый старт в Docker

```bash
cp .env.example .env          # при необходимости поправьте пароли и ACCRUAL_RUN_DAY
docker compose up --build -d
docker compose exec web python manage.py createsuperuser
```

Интерфейс — http://localhost:8080, админка Django — `/admin/`, API — `/api/`.

Контейнер `web` при старте сам применяет миграции, собирает статику,
создаёт группы прав, расписание автоначисления и шаблон договора.

Демонстрационные данные (8 счетов, 6 услуг, история за полгода):

```bash
docker compose exec web python manage.py seed_demo
# вход: i.petrova (администратор) или d.kovalev (сотрудник), пароль demo12345
```

## Локальный запуск без Docker

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate            # без POSTGRES_HOST используется SQLite
python manage.py bootstrap_roles
python manage.py make_contract_template
python manage.py seed_demo
python manage.py runserver
```

WeasyPrint требует системных библиотек Pango/Cairo. В Debian/Ubuntu:
`apt install libpango-1.0-0 libpangoft2-1.0-0 libcairo2 libgdk-pixbuf-2.0-0`.
Без них приложение работает, ошибка возникнет только при выгрузке PDF.

## Ключевая бизнес-логика

### Единый формат адреса

Адрес собирается только методом `Account.get_full_address()`:

```
{street}, д.{house_num} к.{house_lit}, кв.{flat_num}{flat_lit}
→ «проспект Ленина, д.65 к.а, кв.10»
```

Пустые компоненты пропускаются, поэтому метод корректен и для частного
дома без квартиры. Карточка, список, квитанции, договоры и отчёты
обращаются к нему же — формат меняется в одном месте.

### История тарифов

`AccountTariff.change(account, service, price, date_from)` закрывает
действующую запись днём, предшествующим `date_from`, и создаёт новую с
`date_to = NULL`. Прошлые начисления не пересчитываются. Уникальный
constraint `tariff_single_active_per_service` гарантирует, что активная
запись по паре «счёт + услуга» ровно одна.

### Баланс

`Account.balance` — хранимое поле. Сигналы `post_save`/`post_delete` на
`Accruals` и `Payments` сдвигают его `F`-выражением: начисление уменьшает,
платёж увеличивает. Отрицательный баланс — задолженность, положительный —
переплата. Пересчёта «на лету» нет; для сверки есть
`python manage.py recalc_balances`.

### Автоматическое начисление

Задача `billing.monthly_accrual` (Celery Beat) запускается ежемесячно
в число из `ACCRUAL_RUN_DAY` (1 или 2) в 00:05 — расписание создаёт
`python manage.py setup_beat_schedule`.

Идемпотентность двухуровневая: задача проверяет наличие начисления по
тройке `account + service + period_month` перед созданием, а уникальный
constraint `accrual_unique_per_period` перехватывает гонку двух воркеров.
Повторный запуск после сбоя сервера дозаполняет только недостающее.

Записи создаются открытыми (`is_closed=False`); период закрывает сотрудник.

### Закрытые периоды

При закрытии проставляются `is_closed=True` и `closed_at=now()`. Дальше
запись недоступна для изменения и удаления на трёх уровнях:

* модель — `Accruals.save()` и `delete()` бросают `ClosedPeriodError`;
* API — PATCH/PUT/DELETE возвращают **403** с указанием периода;
* интерфейс — форма правки отвечает 403 и объясняет, что делать вместо этого.

Открыть период обратно нельзя — предусмотрен перерасчёт в текущем периоде.

### Роли

Две группы Django: `admin` и `staff` (создаются `bootstrap_roles`).

| Раздел | admin | staff |
|--------|:-----:|:-----:|
| Лицевые счета, проживающие, договоры | ✔ | ✔ |
| Платежи, квитанции, отчёты | ✔ | ✔ |
| Начисления и закрытие периодов | ✔ | — |
| Справочник услуг и смена тарифов | ✔ | — |
| Сотрудники | ✔ | — |

Пункты меню скрываются в шаблоне (`nav_items` из контекст-процессора),
страницы защищены `AdminRoleRequiredMixin`, API — классами `IsAdminRole`
и `IsAdminOrReadOnly`.

## Документы

| Документ | Формат | Откуда |
|----------|--------|--------|
| Договор найма | .docx | карточка счёта → «Сформировать договор» |
| Квитанция за период | PDF | карточка счёта → «Квитанция» |
| Массовые квитанции | PDF | раздел «Квитанции» |
| 5 ведомостей и реестров | PDF | раздел «Отчёты» |

Шаблон договора — `documents/templates_docx/contract.docx`, обычный
документ Word с полями Jinja2 (`{{ address }}`, `{{ resident_name }}`).
Юрист правит его в Word; код менять не нужно. Стартовую версию создаёт
`python manage.py make_contract_template`.

## Тесты

```bash
python manage.py test tests --settings=config.settings_test
```

110 тестов покрывают формат адреса, баланс через сигналы, историю
тарифов, закрытие периодов (модель, API, формы), идемпотентность
автоначисления, ролевой доступ, модальные окна HTMX и генерацию
документов.

## Команды управления

| Команда | Назначение |
|---------|------------|
| `bootstrap_roles` | группы `admin`/`staff` и их права |
| `setup_beat_schedule` | расписание ежемесячного автоначисления |
| `make_contract_template` | стартовый шаблон договора Word |
| `seed_demo` | демонстрационные данные |
| `recalc_balances` | сверка хранимых балансов |

## Переменные окружения

Полный список — в `.env.example`. Существенные:

* `ACCRUAL_RUN_DAY` — число месяца для автоначисления (1 или 2);
* `ACCRUAL_RUN_HOUR` / `ACCRUAL_RUN_MINUTE` — время запуска (по умолчанию 00:05);
* `POSTGRES_*` — подключение к БД (без `POSTGRES_HOST` используется SQLite);
* `ORGANIZATION_NAME` / `ORGANIZATION_INN` / `ORGANIZATION_ADDRESS` —
  реквизиты предприятия в шапке печатных форм.

## Замечание о внешних ресурсах

Шрифт Inter и иконки Phosphor подключаются с CDN. В закрытом контуре
без интернета интерфейс остаётся работоспособным (шрифт подменяется
системным, иконки не отображаются) — при необходимости положите файлы
в `static/fonts/` и замените ссылки в `templates/base.html`.
