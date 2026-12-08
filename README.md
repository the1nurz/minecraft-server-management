# Розробка backend-системи управління ігровими серверами Minecraft

**Автор:** Школа Михайло Володимирович, ІМ-53.

Індивідуальна курсова робота з баз даних. Мета проєкту — створити backend-систему для управління ігровими серверами Minecraft, їхніми налаштуваннями та даними гравців.

FastAPI реєструє Minecraft-сервери, підтримує пошук, перегляд журналу, зміну статусу й видалення зупинених серверів. API також реєструє гравців, моделює підключення та відключення, керує блокуваннями й показує рейтинг ігрового часу окремо для кожного сервера. Початкова міграція Alembic створює таблиці серверів, налаштувань, користувачів, гравців, сесій, блокувань і журналу. [Схема бази даних](docs/schema.md)

## Технологічний стек

- Python 3.12 та FastAPI
- PostgreSQL 18 та Psycopg 3
- SQLAlchemy 2.0 для ORM-моделей та Alembic для міграцій схеми
- Pytest та HTTPX для тестування
- Uvicorn для запуску застосунку
- Docker Compose

## Запуск у Docker на Windows

Потрібні Git, Windows PowerShell та Docker Desktop із підтримкою Linux-контейнерів. Для запуску в Docker окремі інсталяції Python і PostgreSQL не потрібні.

1. Підготуйте WSL 2. Якщо він ще не встановлений, виконайте `wsl --install` у PowerShell від імені адміністратора, а після перезапуску Windows виконайте `wsl --update`.
2. Встановіть Docker Desktop і запустіть його з рушієм WSL 2. Дочекайтеся готовності Docker Engine. [Інструкція Docker Desktop для Windows](https://docs.docker.com/desktop/setup/install/windows-install/)
3. Відкрийте PowerShell у корені репозиторію й перевірте, що `docker version` показує клієнт і сервер, а `docker compose version` — версію Compose.
4. Створіть `.env` командою нижче. Якщо файл уже існує, використайте його. Задайте власне значення `POSTGRES_PASSWORD` у `.env`.

```powershell
Copy-Item .env.example .env
```

`APP_PORT` задає порт API на localhost. Якщо порт `8000` зайнятий, виберіть інший вільний порт у `.env`. Обидва сервіси отримують ті самі `POSTGRES_DB`, `POSTGRES_USER` та `POSTGRES_PASSWORD`. Для `app` адреса БД у мережі Compose задана як `db:5432` через `DB_HOST` та `DB_PORT`. Порт PostgreSQL не публікується на Windows.

```powershell
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

Сервіс `db` використовує зафіксований образ `postgres:18.7-bookworm`. Він належить до тієї ж основної версії PostgreSQL 18, на якій перевіряли схему. `app` запускається після того, як TCP-перевірка `pg_isready` позначить `db` як готовий. [Офіційний образ PostgreSQL](https://hub.docker.com/_/postgres) · [Порядок запуску в Docker Compose](https://docs.docker.com/compose/how-tos/startup-order/)

## Міграції бази даних

SQLAlchemy описує таблиці й зв’язки між ними як Python-моделі. Alembic застосовує версійовані зміни до PostgreSQL і зберігає номер поточної ревізії в `alembic_version`. Міграції запускаються окремою командою після запуску контейнерів.

```powershell
docker compose exec app alembic upgrade head
docker compose exec app alembic current
docker compose exec app alembic history
docker compose exec db psql -U minecraft_user -d minecraft_db -c '\dt public.*'
```

Після початкової міграції `alembic current` показує `0001 (head)`, а `psql` виводить сім предметних таблиць і `alembic_version`. Якщо в `.env` задано інші імена користувача чи бази, підставте їх у команду `psql`.

**Увага.** `alembic downgrade base` видаляє предметні таблиці разом з усіма їхніми даними. Перевіряйте відкат в окремій тестовій базі.

## Репозиторії

`src/repositories/` містить доступ до семи ORM-моделей. Репозиторії приймають одну сесію SQLAlchemy, шукають записи й повертають списки у визначеному порядку. `add()` виконує `flush`, щоб ідентифікатори були доступні одразу. Межі транзакції, `commit` і `rollback` визначає код, який викликає репозиторії.

## Демонстраційні дані

Після застосування міграцій виконайте наповнення вручну.

```powershell
docker compose exec app python -m src.seed
```

| Таблиця | Записів |
| --- | ---: |
| `users` | 5 |
| `servers` | 10 |
| `server_settings` | 10 |
| `players` | 30 |
| `sessions` | 150 |
| `bans` | 8 |
| `server_logs` | 100 |

Набір відтворює стан вигаданих серверів Minecraft Java Edition на `2026-11-30 20:00 UTC`. Адреси належать до `example.test`, читабельні назви серверів є в подіях `server_created`, а UUID гравців, час і тривалості підключень відтворюються під час генерації. Із 150 сесій 14 активні й 136 завершені.

Порожня база наповнюється однією транзакцією. Якщо в ній уже є той самий набір, команда повідомляє про нуль нових записів. За наявності сторонніх або змінених записів команда завершується з поясненням. Помилка запису відкочує всю транзакцію.

## Тестування

Модульні тести в `tests/unit` перевіряють валідацію, пагінацію, формування параметризованого пошуку, серіалізацію та перетворення помилок у HTTP-відповіді. Для їх запуску достатньо образу застосунку. Інтеграційні тести в `tests/integration` виконують міграції та перевіряють CRUD, аналітику, транзакції, rollback, каскадне видалення і блокування на PostgreSQL.

Для інтеграційних тестів потрібні Docker Compose, локальний `.env` і право `CREATEDB`, яке має стандартний користувач контейнера. Тести створюють бази `minecraft_migration_test_*` з унікальними іменами. Тести з `commit` отримують власну базу, а fixtures репозиторіїв відкочують зміни між тестами. Після закриття сесій fixture звіряє ім’я й ідентифікатор кожної створеної бази та видаляє її. Основна `minecraft_db` використовується застосунком, який запущено через Compose.

Перед копіюванням тестів очистьте попередню копію в `/tmp/minecraft-tests` усередині контейнера `app`. Інакше повторне копіювання може залишити видалені або перейменовані тестові файли.

```powershell
docker compose up -d --build --wait
docker compose exec -T -u 0 app rm -rf -- /tmp/minecraft-tests
docker compose cp tests/. app:/tmp/minecraft-tests

# Лише модульні, лише інтеграційні, усі тести
docker compose exec -T app python -m pytest -q -ra -p no:cacheprovider /tmp/minecraft-tests/unit
docker compose exec -T -e RUN_MIGRATION_TESTS=1 app python -m pytest -q -ra -p no:cacheprovider /tmp/minecraft-tests/integration
docker compose exec -T -e RUN_MIGRATION_TESTS=1 app python -m pytest -q -ra -p no:cacheprovider /tmp/minecraft-tests

# Усі тести зі звітами та окрема перевірка порога сервісного шару
docker compose exec -T -e RUN_MIGRATION_TESTS=1 -e COVERAGE_FILE=/tmp/.coverage.minecraft app python -m pytest -q -ra -p no:cacheprovider --cov --cov-report=term-missing --cov-report=xml:/tmp/coverage.xml --cov-report=json:/tmp/coverage.json /tmp/minecraft-tests
docker compose exec -T -e COVERAGE_FILE=/tmp/.coverage.minecraft app python -m coverage report --include="src/services/*" --fail-under=70

# HTML та копіювання звітів на Windows
docker compose exec -T -e COVERAGE_FILE=/tmp/.coverage.minecraft app python -m coverage html -d /tmp/htmlcov
docker compose cp app:/tmp/htmlcov .
docker compose cp app:/tmp/coverage.xml ./coverage.xml
docker compose cp app:/tmp/coverage.json ./coverage.json
Start-Process .\htmlcov\index.html
```

Модульні тести також можна запустити в контейнері без мережі. Використайте образ сервісу `app` після збірки та запуску з попереднього блоку.

```powershell
$app = docker compose ps -q app
$image = docker inspect --format '{{.Config.Image}}' $app
$unitPath = (Resolve-Path -LiteralPath 'tests/unit').Path
docker run --rm --network none --mount "type=bind,source=$unitPath,target=/unit,readonly" $image python -m pytest -q -ra -p no:cacheprovider /unit
```

Пройшли 365 тестів (281 інтеграційний і 84 модульні). Покриття `src` становить 99,02% рядків, 95,90% гілок і 98,66% комбіновано. Комбіноване покриття сервісів становить 97,32% за порога 70%. [Методика, результати й непокриті гілки](docs/testing.md)

**Відома технічна примітка.** У виводі pytest видно попередження Starlette щодо `httpx` у `TestClient` і FastAPI щодо `opentelemetry._logs`.

## Валідація та помилки API

Бізнес-маршрути перевіряють типи, межі й структуру запиту перед записом у PostgreSQL. Помилки валідації повертають HTTP `422` із полями `loc`, `msg` і `type`. JSON із дубльованими ключами або `NaN` та `Infinity` теж дає `422`. Деталі обмежень, формати помилок і приклади наведено в [контракті API](docs/api-validation.md).

Застосунок є навчальним локальним API без автентифікації. Docker публікує FastAPI на `127.0.0.1`, а PostgreSQL залишається в мережі Compose. Відкрите розгортання в інтернеті потребує додаткових заходів безпеки.

## Реєстрація сервера

`POST /servers` створює сервер зі статусом `offline`, його налаштування й подію `server_created` однією транзакцією. Адреса нормалізується до стандартного запису IP або hostname в нижньому регістрі. Якщо `port` або `settings` опущено, застосовуються порт `25565` і налаштування `survival`, `normal`, PvP увімкнено, whitelist вимкнено. На момент успішної відповіді три записи вже збережено. [Запити й межі транзакції](docs/queries.md)

### Приклад запиту

У Swagger UI відкрийте `POST /servers`, натисніть **Try it out**, вставте JSON і натисніть **Execute**. Для прикладу потрібен наявний власник із `id = 1` та вільна пара адреси й порту. Запит записує дані до БД, підключеної до застосунку. [Swagger UI](http://127.0.0.1:8000/docs)

```json
{
  "owner_id": 1,
  "host": "new-survival.example.test",
  "port": 25565,
  "minecraft_version": "1.21.4",
  "max_players": 24,
  "settings": {
    "game_mode": "survival",
    "difficulty": "normal",
    "pvp_enabled": true,
    "whitelist_enabled": false
  }
}
```

### Приклад відповіді HTTP 201

Цю відповідь отримано в окремій тестовій БД. PostgreSQL призначає ID та час події під час створення.

```json
{
  "id": 1,
  "owner_id": 1,
  "host": "new-survival.example.test",
  "port": 25565,
  "minecraft_version": "1.21.4",
  "status": "offline",
  "max_players": 24,
  "settings": {
    "server_id": 1,
    "game_mode": "survival",
    "difficulty": "normal",
    "pvp_enabled": true,
    "whitelist_enabled": false
  },
  "creation_event": {
    "id": 1,
    "event_type": "server_created",
    "occurred_at": "2026-12-05T15:04:39.225747Z",
    "message": "Зареєстровано Minecraft-сервер."
  }
}
```

| HTTP | Результат |
| --- | --- |
| `201 Created` | Сервер, налаштування та подія збережені |
| `404 Not Found` | Власника не знайдено |
| `409 Conflict` | Нормалізована пара `host` і `port` уже зайнята |
| `422 Unprocessable Entity` | Дані запиту не відповідають схемі |
| `500 Internal Server Error` | Внутрішня помилка під час реєстрації |

Повторіть той самий запит, щоб отримати HTTP 409. Перевірити три пов’язані записи можна [запитом PostgreSQL](docs/queries.md#перевірка-результату-в-postgresql).

## Перегляд серверів

`GET /servers` повертає сервери з власниками та налаштуваннями. У відповіді є `items`, `total`, `page`, `page_size` і `total_pages`. `total` рахується після всіх фільтрів, а `total_pages` округлюється вгору. Порожній результат або сторінка поза діапазоном повертають HTTP 200 із порожнім `items`.

| Параметр | Значення |
| --- | --- |
| `status` | `online`, `offline` або `maintenance` |
| `owner_id` | Додатний ID власника |
| `minecraft_version` | Точна версія гри |
| `game_mode` | `survival`, `creative`, `adventure` або `spectator` |
| `difficulty` | `peaceful`, `easy`, `normal` або `hard` |
| `search` | Підрядок `host` без урахування регістру. `%`, `_` та `/` є звичайними символами |
| `min_players` | Мінімальне значення `max_players`, від нуля |
| `sort_by` | `id`, `host`, `port`, `status`, `max_players` або `minecraft_version`. Типово `id` |
| `sort_order` | `asc` або `desc`. Типово `asc` |
| `page`, `page_size` | Сторінка від 1, розмір від 1 до 100. Типово 1 і 10 |

Зовнішні пробіли текстових фільтрів обрізаються. Порожній текстовий параметр дає HTTP 422. Під час сортування за неунікальним полем однакові значення впорядковуються за `id ASC`. Межі OFFSET-сторінок можуть зсуватися, якщо між запитами додати або видалити записи.

`GET /servers/{server_id}` повертає сервер із власником, налаштуваннями й окремою сторінкою журналу в `logs`. `event_type` задає точний тип події. `logs_page` та `logs_page_size` мають ті самі межі й типові значення, що й пагінація списку. Події сортуються за `occurred_at DESC, id DESC`. Відсутність подій дає порожній `logs.items`.

`settings: null` у списку або деталях є захисною поведінкою читання для наявного сервера без рядка налаштувань. Успішний `POST /servers` повертає об’єкт `settings` після збереження сервера, налаштувань і події створення в одній транзакції.

| HTTP | Результат для GET |
| --- | --- |
| `200 OK` | Сторінка списку або деталі сервера зі сторінкою журналу |
| `404 Not Found` | Сервер із указаним ID відсутній |
| `422 Unprocessable Entity` | Некоректний шлях або параметри запиту |
| `500 Internal Server Error` | Внутрішня помилка читання |

- [Перші три сервери](http://127.0.0.1:8000/servers?page=1&page_size=3)
- [Пошук серверів за адресою](http://127.0.0.1:8000/servers?search=SURVIVAL)
- [Онлайн-сервери за місткістю](http://127.0.0.1:8000/servers?status=online&sort_by=max_players&sort_order=desc)
- [Сервер 1 і події зміни статусу](http://127.0.0.1:8000/servers/1?event_type=status_changed&logs_page_size=1)

Фактична відповідь на `GET /servers?search=survival-world.example.test&page_size=1` після завантаження демонстраційних даних.

```json
{
  "items": [{
    "id": 1,
    "owner_id": 1,
    "owner": {"id": 1, "username": "oak_mapper"},
    "host": "survival-world.example.test",
    "port": 25565,
    "minecraft_version": "1.21.1",
    "status": "online",
    "max_players": 24,
    "settings": {
      "server_id": 1, "game_mode": "survival", "difficulty": "normal",
      "pvp_enabled": true, "whitelist_enabled": false
    }
  }],
  "total": 1,
  "page": 1,
  "page_size": 1,
  "total_pages": 1
}
```

Фактична відповідь на `GET /servers/1?event_type=status_changed&logs_page_size=1`.

```json
{
  "id": 1,
  "owner_id": 1,
  "owner": {"id": 1, "username": "oak_mapper"},
  "host": "survival-world.example.test",
  "port": 25565,
  "minecraft_version": "1.21.1",
  "status": "online",
  "max_players": 24,
  "settings": {
    "server_id": 1, "game_mode": "survival", "difficulty": "normal",
    "pvp_enabled": true, "whitelist_enabled": false
  },
  "logs": {
    "items": [{
      "id": 90, "event_type": "status_changed", "occurred_at": "2026-11-30T18:00:00Z",
      "message": "Поточний статус: online"
    }],
    "total": 2,
    "page": 1,
    "page_size": 1,
    "total_pages": 2
  }
}
```

[Параметризовані SQL-запити для обох маршрутів](docs/queries.md#список-minecraft-серверів)

## Зміна статусу сервера

`PATCH /servers/{server_id}/status` дозволяє будь-який перехід між `online`, `offline` і `maintenance`. Перехід в `offline` або `maintenance` завершує всі активні сесії цього сервера й зберігає їх в історії. Перехід в `online` дозволяє нові `join` за звичайними правилами. Завершені сесії лишаються закритими.

Запит `PATCH /servers/1/status`.

```json
{"status": "offline"}
```

Відповідь HTTP `200` для сервера `online` із двома активними сесіями в ізольованій БД.

```json
{"server_id": 1, "previous_status": "online", "status": "offline", "closed_sessions": 2}
```

Повтор такого запиту повертає HTTP `200` і залишає журнал без змін.

```json
{"server_id": 1, "previous_status": "offline", "status": "offline", "closed_sessions": 0}
```

Відсутній сервер дає `404`, некоректний ID або статус дає `422`. При внутрішній помилці сервіс повертає `500` із загальним повідомленням. Зміна статусу, масове завершення сесій і подія `status_changed` належать одній транзакції. [SQL і перевірка конкурентних операцій](docs/queries.md#зміна-статусу-сервера)

### Демонстрація зміни статусу через Swagger

1. Запустіть окремий Compose-проєкт `minecraft-swagger` із власною БД. [Команди запуску й наповнення БД](#перевірка-через-swagger)
2. У Swagger відкрийте групу **Сервери**, розгорніть `PATCH /servers/{server_id}/status` і натисніть **Try it out**. На свіжому демонстраційному наборі передайте `server_id=1` та `{"status":"offline"}`. [Swagger ізольованого проєкту](http://127.0.0.1:8001/docs)
3. Повторіть запит і перевірте `closed_sessions: 0`. Через `GET /servers/{server_id}` з `event_type=status_changed` перегляньте єдину нову подію для цих двох запитів. Щоб знову дозволити підключення, надішліть `{"status":"online"}`.

## Видалення сервера

`DELETE /servers/{server_id}` дозволено для сервера зі статусом `offline` без активних сесій. Маршрут повертає `409` для `online`, `maintenance` або суперечливого стану `offline` з активними сесіями. Для зупинки сервера клієнт окремо викликає `PATCH /servers/{server_id}/status`.

Приклад успішного запиту та відповіді в ізольованій БД, де `POST /servers` повернув `id: 11`. У своєму запуску підставте отриманий `id`.

```http
DELETE /servers/11 HTTP/1.1
Host: 127.0.0.1:8001
```

```http
HTTP/1.1 204 No Content
```

Тіло відповіді порожнє. Для сервера `online` той самий маршрут повертає `409` із таким JSON.

```json
{"detail": "Видалити можна лише сервер зі статусом offline."}
```

Відсутній сервер і повторне видалення дають `404`, некоректний ID дає `422`, внутрішня помилка дає `500` із загальним повідомленням. PostgreSQL каскадно видаляє налаштування, сесії, бани й журнал лише вказаного сервера. Власник, гравці та решта серверів із їхніми даними зберігаються. Подія `server_deleted` відсутня, бо журнал належить серверу та видаляється разом із ним. Після видалення аналітика охоплюватиме історію серверів, які залишилися в БД. [SQL і межі транзакції](docs/queries.md#видалення-сервера)

### Демонстрація видалення через Swagger

1. Підніміть окремий Compose-проєкт `minecraft-swagger` із власною БД. У групі **Сервери** виконайте `GET /servers`. [Команди запуску](#перевірка-через-swagger) · [Swagger ізольованого проєкту](http://127.0.0.1:8001/docs)
2. Через `POST /servers` створіть сервер із `owner_id: 1`, адресою `remove-demo.example.test`, `minecraft_version: "1.21.4"` та `max_players: 8`. Скопіюйте `id` з відповіді `201`.
3. Виконайте `PATCH /servers/{server_id}/status` із `{"status":"online"}`, потім `DELETE /servers/{server_id}`. Очікувана відповідь — `409`. Змініть статус на `offline` і повторіть `DELETE`. Очікувана відповідь — `204`.
4. Перевірте `GET /servers/{server_id}` з відповіддю `404` і `GET /servers?search=remove-demo.example.test` з порожнім списком.

## Гравці, сесії та блокування

| Метод і шлях | Дані запиту | Успішна відповідь |
| --- | --- | --- |
| `POST /players` | `uuid`, `nickname` | `201` із зареєстрованим гравцем |
| `POST /servers/{server_id}/join` | `player_uuid` | `201` з активною сесією |
| `POST /servers/{server_id}/leave` | `player_uuid`, `session_id` | `200` із завершеною сесією |
| `POST /servers/{server_id}/bans` | `player_uuid`, необов’язкове `reason` | `201` зі створеним баном |
| `DELETE /servers/{server_id}/bans/{player_uuid}` | Параметри шляху | `204` із порожнім тілом |

Реєстрація використовує UUID як унікальний ключ. Різні UUID можуть мати однаковий нікнейм. Для `join` потрібні зареєстрований гравець, сервер `online`, вільне місце і відсутність чинного бану та активної сесії цієї пари. `leave` використовує ID з відповіді на `join` і зберігає історію сесій.

Бан діє до ручного розбану на вказаному сервері. Відкрита до бану сесія завершується звичайним `leave`. Після розбану гравець підключається окремим запитом `join`. Зміна сесії або бану та відповідна подія журналу зберігаються однією транзакцією. [SQL і порядок блокувань](docs/queries.md#підключення-відключення-бан-і-розбан)

HTTP `404` означає відсутній сервер, гравця, активну сесію або бан залежно від маршруту. HTTP `409` означає повторну реєстрацію чи бан або конфлікт підключення. Некоректні дані дають `422`, внутрішня помилка дає `500` із загальним повідомленням.

### Приклади запитів і відповідей

Приклади отримано в ізольованій БД. Значення `id` і часових міток визначає PostgreSQL.

`POST /players` приймає цей JSON і повертає його з HTTP `201`.

```json
{"uuid": "1dc09787-4cc7-4a06-89b6-292926cd748b", "nickname": "Redstone_1"}
```

`POST /servers/1/join` приймає UUID гравця.

```json
{"player_uuid": "1dc09787-4cc7-4a06-89b6-292926cd748b"}
```

Відповідь HTTP `201`.

```json
{
  "id": 3,
  "server_id": 1,
  "player_uuid": "1dc09787-4cc7-4a06-89b6-292926cd748b",
  "started_at": "2026-12-06T09:33:45.528743Z",
  "ended_at": null
}
```

`POST /servers/1/leave` приймає UUID та ID активної сесії.

```json
{"player_uuid": "1dc09787-4cc7-4a06-89b6-292926cd748b", "session_id": 3}
```

Відповідь HTTP `200`.

```json
{
  "id": 3,
  "server_id": 1,
  "player_uuid": "1dc09787-4cc7-4a06-89b6-292926cd748b",
  "started_at": "2026-12-06T09:33:45.528743Z",
  "ended_at": "2026-12-06T09:33:45.536761Z"
}
```

`POST /servers/1/bans` приймає UUID і необов’язкову причину.

```json
{"player_uuid": "1dc09787-4cc7-4a06-89b6-292926cd748b", "reason": "Спам у чаті"}
```

Відповідь HTTP `201`.

```json
{
  "server_id": 1,
  "player_uuid": "1dc09787-4cc7-4a06-89b6-292926cd748b",
  "banned_at": "2026-12-06T09:33:45.544887Z",
  "reason": "Спам у чаті"
}
```

Поки бан діє, `POST /servers/1/join` для цього UUID повертає HTTP `409`.

```json
{"detail": "Гравця заблоковано на цьому сервері."}
```

`DELETE /servers/1/bans/1dc09787-4cc7-4a06-89b6-292926cd748b` приймає параметри шляху й повертає HTTP `204` із порожнім тілом.

### Перевірка через Swagger

Для запитів із записом підніміть окремий Compose-проєкт із власним PostgreSQL volume. Наведений сценарій використовує сервер із демонстраційних даних у цій копії.

```powershell
$previousPort = $env:APP_PORT
try {
    $env:APP_PORT = '8001'
    docker compose -p minecraft-swagger up -d --build --wait
    docker compose -p minecraft-swagger exec app alembic upgrade head
    docker compose -p minecraft-swagger exec app python -m src.seed
} finally {
    $env:APP_PORT = $previousPort
}
```

1. Відкрийте групу **Гравці, сесії та блокування**, розгорніть `POST /players` і натисніть **Try it out**. Передайте UUID та нікнейм із прикладу або новий UUID для повторного сценарію. [Swagger ізольованого проєкту](http://127.0.0.1:8001/docs)
2. Виконайте `POST /servers/{server_id}/join` для сервера `1` і скопіюйте `id` з HTTP `201`. Виконайте `leave` з цим `session_id`.
3. Створіть бан для того самого UUID. Повторний `join` поверне HTTP `409`. Виконайте `DELETE` для цього бану. Після HTTP `204` повторіть `join` і за потреби закрийте нову сесію за її ID.
4. Відкрийте `GET /servers/{server_id}` і передайте `event_type=player_unbanned`, щоб побачити запис про розбан.

## Аналітика активності гравців

`GET /analytics/top-players` повертає рейтинг за ігровим часом окремо для кожного сервера. API враховує лише частини завершених сесій, що мають додатний перетин із `[date_from, date_to)`. Час приводиться до UTC. Сумарний час обчислюється з точних тривалостей у PostgreSQL, середнє округлюється до шести знаків після агрегації. Обидва значення повертаються як десяткові JSON-числа в секундах зі збереженням точності PostgreSQL `NUMERIC`.

| Параметр | Значення |
| --- | --- |
| `date_from` | Обов’язкова дата й час ISO 8601 із часовим поясом. Межа включна. |
| `date_to` | Обов’язкова дата й час ISO 8601 із часовим поясом. Межа невключна та пізніша за `date_from`. |
| `server_id` | Необов’язковий додатний ID у діапазоні `bigint`. Без нього повертаються всі сервери з результатами. |
| `top_n` | Від 1 до 100 гравців на сервер. Типово `5`. |
| `min_sessions` | Мінімум підхожих сесій гравця на сервері. Додатне значення в діапазоні `bigint`. Типово `1`. |

Гравці впорядковані за спаданням сумарного ігрового часу. За однакового часу вище місце отримує менший UUID. `min_sessions` застосовується до ранжування, а `top_n` — після нього. Порожні результати повертаються з `200`, невідомий `server_id` дає `404`, некоректні параметри — `422`.

Нижче фактична відповідь на `GET /analytics/top-players?date_from=2026-11-01T00:00:00Z&date_to=2026-12-01T00:00:00Z&server_id=1&top_n=1` на демонстраційних даних. У власній БД знайдіть потрібний `id` через `GET /servers`.

```json
{
  "date_from": "2026-11-01T00:00:00Z",
  "date_to": "2026-12-01T00:00:00Z",
  "top_n": 1,
  "min_sessions": 1,
  "items": [{
    "server_id": 1,
    "host": "survival-world.example.test",
    "port": 25565,
    "owner_username": "oak_mapper",
    "player_uuid": "a4e1450d-e2ce-5652-9552-768507b41eaf",
    "nickname": "LapisPilot",
    "session_count": 1,
    "total_playtime_seconds": 9480.0,
    "average_session_seconds": 9480.0,
    "rank": 1
  }]
}
```

У Swagger відкрийте **Аналітика**, оберіть `GET /analytics/top-players` і натисніть **Try it out**. Введіть `2026-11-01T00:00:00Z` та `2026-12-01T00:00:00Z` й натисніть **Execute**. Спробуйте `top_n=3`, `min_sessions=2` або `server_id` сервера з демонстраційного списку. Маршрут лише читає дані. [Swagger UI](http://127.0.0.1:8000/docs) · [SQL і плани PostgreSQL](docs/queries.md#рейтинг-активності-гравців)


## Перевірка API та бази даних

За стандартного `APP_PORT` API доступне на <http://127.0.0.1:8000/>, Swagger UI — на <http://127.0.0.1:8000/docs>. Якщо змінено порт, оновіть адреси та значення `$apiUrl` у прикладі.

```powershell
$apiUrl = 'http://127.0.0.1:8000'
Invoke-RestMethod -Uri "$apiUrl/"
Invoke-RestMethod -Uri "$apiUrl/health"
Invoke-RestMethod -Uri "$apiUrl/health/db"
docker compose exec db pg_isready -h 127.0.0.1 -p 5432 -U minecraft_user -d minecraft_db
```

Остання команда використовує стандартні назви користувача та БД. Якщо їх змінено в `.env`, підставте відповідні значення.

- `GET /` повертає назву проєкту та привітання.
- `GET /health` повертає `{"status":"ok"}`, якщо API відповідає.
- `GET /health/db` виконує `SELECT 1` із застосунку. Повертає HTTP 200 та `{"status":"ok"}` за успішного підключення або HTTP 503 за недоступності БД.

## Логи, зупинка та дані

```powershell
docker compose logs --tail 50 app db
docker compose stop
docker compose start
```

`docker compose down` видаляє контейнери та мережу цього проєкту зі збереженням іменованого volume `postgres_data`. Наступний `docker compose up -d` підключає той самий volume. Для PostgreSQL 18 його монтують у `/var/lib/postgresql`, де знаходиться каталог даних `/var/lib/postgresql/18/docker`. Змінні `POSTGRES_DB`, `POSTGRES_USER` і `POSTGRES_PASSWORD` ініціалізують БД при першому запуску з порожнім volume. У вже створеній БД облікові дані змінюють засобами PostgreSQL. [Каталог даних в офіційному образі PostgreSQL](https://hub.docker.com/_/postgres)

## Запуск FastAPI без Docker

Для локальної перевірки `/`, `/health` і Swagger UI можна запустити FastAPI окремо. Потрібен Python 3.12.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn src.main:app --reload
```

Для зупинки натисніть `Ctrl+C`. Маршрут `/health/db` підключається до PostgreSQL лише за наявності конфігурації підключення в середовищі процесу.

## Структура проєкту

```text
src/
    __init__.py
    main.py
    database.py
    seed.py
    models/
    repositories/
    services/
    api/
    schemas/
tests/
    integration/
    unit/
docs/
    schema.md
    queries.md
    testing.md
    api-validation.md
migrations/
    versions/
alembic.ini
Dockerfile
docker-compose.yml
.coveragerc
.dockerignore
.env.example
requirements.txt
.gitignore
README.md
```

`src/main.py` містить маршрути FastAPI. `src/database.py` налаштовує підключення й сесії SQLAlchemy та виконує перевірку PostgreSQL. Файл `.env.example` задає шаблон локальної конфігурації. Файли `.gitkeep` зберігають порожні каталоги в Git.
