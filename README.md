# Розробка backend-системи управління ігровими серверами Minecraft

**Автор:** Школа Михайло Володимирович, ІМ-53.

Індивідуальна курсова робота з баз даних. Мета проєкту — створити backend-систему для управління ігровими серверами Minecraft, їхніми налаштуваннями та даними гравців.

FastAPI надає базові маршрути та перевірку підключення до PostgreSQL. [Схема бази даних](docs/schema.md) описує сервери, їхні налаштування, користувачів, гравців, сесії, блокування та журнал подій. Початкова міграція Alembic створює ці таблиці.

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

Тести схеми, репозиторіїв і наповнення працюють із PostgreSQL. Вони створюють окремі бази з унікальними іменами `minecraft_migration_test_*`, застосовують Alembic і закривають сесії та з’єднання перед видаленням цих баз. Перед видаленням звіряються ім’я й ідентифікатор бази. Fixtures репозиторіїв відкочують зміни кожного тесту, а тести наповнення використовують власні бази. Для запуску потрібне право `CREATEDB`, яке має стандартний користувач контейнера.

```powershell
docker compose cp tests/. app:/tmp/minecraft-tests
docker compose exec -e RUN_MIGRATION_TESTS=1 app python -m pytest -p no:cacheprovider -v /tmp/minecraft-tests
```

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
tests/
    integration/
    unit/
docs/
    schema.md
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
