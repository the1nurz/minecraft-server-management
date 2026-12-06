# Розробка backend-системи управління ігровими серверами Minecraft

**Автор:** Школа Михайло Володимирович, ІМ-53.

Індивідуальна курсова робота з баз даних. Мета проєкту — створити backend-систему для управління ігровими серверами Minecraft, їхніми налаштуваннями та даними гравців.

FastAPI реєструє Minecraft-сервери через `POST /servers` і надає маршрути перевірки API та PostgreSQL. [Схема бази даних](docs/schema.md) описує сервери, їхні налаштування, користувачів, гравців, сесії, блокування та журнал подій. Початкова міграція Alembic створює ці таблиці.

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

## Інтеграційні тести

Тести схеми, репозиторіїв, наповнення та API працюють із PostgreSQL. Вони створюють окремі бази з унікальними іменами `minecraft_migration_test_*`, застосовують Alembic і закривають сесії та з’єднання перед видаленням цих баз. Перед видаленням звіряються ім’я й ідентифікатор бази. Fixtures репозиторіїв відкочують зміни кожного тесту. Тести, які виконують `commit`, отримують власні бази. Для запуску потрібне право `CREATEDB`, яке має стандартний користувач контейнера.

```powershell
docker compose up --build -d
docker compose cp tests/. app:/tmp/minecraft-tests
docker compose exec -e RUN_MIGRATION_TESTS=1 app python -m pytest -p no:cacheprovider -v /tmp/minecraft-tests
```

**Відома технічна примітка.** Starlette виводить `StarletteDeprecationWarning` для `httpx` у `TestClient` і пропонує перейти на `httpx2`. Інтеграційні тести проходять із поточними залежностями, а попередження видно у виводі pytest.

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
migrations/
    versions/
alembic.ini
Dockerfile
docker-compose.yml
.dockerignore
.env.example
requirements.txt
.gitignore
README.md
```

`src/main.py` містить маршрути FastAPI. `src/database.py` налаштовує підключення й сесії SQLAlchemy та виконує перевірку PostgreSQL. Файл `.env.example` задає шаблон локальної конфігурації. Файли `.gitkeep` зберігають порожні каталоги в Git.
