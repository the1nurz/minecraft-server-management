# Система управління ігровими серверами Minecraft

**Автор** — Школа Михайло Володимирович, група ІМ-53.

Навчальний backend для реєстрації Minecraft-серверів, керування їхнім станом і обліку часу гри. Мета проєкту — показати, як PostgreSQL, транзакції та параметризовані запити забезпечують узгодженість цих операцій навіть за одночасних запитів.

- Реєстрація серверів із типовими налаштуваннями й журналом, пошук, фільтрація та пагінація.
- Зміна статусу із завершенням активних сесій і видалення зупинених серверів.
- Реєстрація гравців за Minecraft UUID, симуляція підключень і відключень, бан та розбан на окремому сервері.
- Рейтинг гравців за тривалістю завершених сесій за вибраний період, окремо для кожного сервера.

## Стек і архітектура

Python 3.12, FastAPI, Pydantic, Uvicorn, SQLAlchemy 2.0, Psycopg 3, PostgreSQL 18, Alembic, Docker Compose, pytest, HTTPX і coverage.py.

Клієнт або Swagger UI → FastAPI та Pydantic → сервіси → репозиторії → SQLAlchemy → PostgreSQL. Сервіси перевіряють бізнес-правила і керують транзакціями. Репозиторії виконують запити в переданій сесії. Alembic застосовує схему окремою командою. Докладніше про [шари, транзакції та блокування](docs/architecture.md).

## Швидкий запуск у PowerShell

Потрібні Git, Docker Desktop із рушієм WSL 2 і доступний порт 8000. Для першої збірки потрібен інтернет, щоб отримати образи та залежності. Застосунок і БД працюють у контейнерах, тому локальні Python та PostgreSQL для цього способу запуску не потрібні.

```powershell
git clone https://github.com/the1nurz/minecraft-server-management.git
Set-Location minecraft-server-management
Copy-Item .env.example .env
```

У новому `.env` задайте власний `POSTGRES_PASSWORD`. Git ігнорує цей файл. Інші змінні можна залишити типовими.

| Змінна | Типове значення | Призначення |
| --- | --- | --- |
| `POSTGRES_DB` | `minecraft_db` | Назва бази |
| `POSTGRES_USER` | `minecraft_user` | Користувач PostgreSQL |
| `POSTGRES_PASSWORD` | Порожнє в шаблоні | Обов’язковий пароль для ініціалізації PostgreSQL та підключення застосунку |
| `APP_PORT` | `8000` | Порт API на `127.0.0.1` |

Сервіс API підключається до `db:5432` у мережі Compose. PostgreSQL не публікує порт на хості. Початкові користувач, пароль і назва БД застосовуються під час ініціалізації порожнього volume.

```powershell
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps
docker compose exec app alembic upgrade head
docker compose exec app alembic current
docker compose exec app alembic check
docker compose exec app python -m src.seed
```

Поточна міграція — `0001 (head)`. Seed додає 313 демонстраційних записів до семи таблиць, зокрема 150 сесій. Повторний запуск із тим самим набором не створює дублікатів. Для перевірки відкату міграцій використовуйте окрему БД.

## API та приклади

Відкрийте [Swagger UI](http://127.0.0.1:8000/docs) або [OpenAPI JSON](http://127.0.0.1:8000/openapi.json). Службові маршрути [`/health`](http://127.0.0.1:8000/health) й [`/health/db`](http://127.0.0.1:8000/health/db) перевіряють доступність API та підключення до БД.

| Метод | Шлях | Операція |
| --- | --- | --- |
| POST | `/servers` | Зареєструвати сервер із налаштуваннями та подією |
| GET | `/servers` | Переглянути список серверів із фільтрами |
| GET | `/servers/{server_id}` | Переглянути сервер і його журнал |
| PATCH | `/servers/{server_id}/status` | Змінити статус сервера |
| DELETE | `/servers/{server_id}` | Видалити зупинений сервер без активних сесій |
| POST | `/players` | Зареєструвати гравця |
| POST | `/servers/{server_id}/join` | Відкрити ігрову сесію |
| POST | `/servers/{server_id}/leave` | Завершити конкретну сесію |
| POST | `/servers/{server_id}/bans` | Заблокувати нові підключення гравця |
| DELETE | `/servers/{server_id}/bans/{player_uuid}` | Зняти блокування гравця |
| GET | `/analytics/top-players` | Отримати рейтинг ігрового часу |

```powershell
$api = 'http://127.0.0.1:8000'
$servers = Invoke-RestMethod "$api/servers?status=online&page_size=2"
$servers.items
Invoke-RestMethod "$api/analytics/top-players?date_from=2026-11-01T00:00:00Z&date_to=2026-12-01T00:00:00Z&top_n=1"
```

Для прикладів зі зміною даних запустіть окремий Compose-проєкт із власним volume на порту 8001. Послідовність команд, тіла запитів і відповіді для всіх маршрутів наведено в [контракті API](docs/api-validation.md#відтворювані-приклади).

## Тестування

Тести копіюються в контейнер окремо від образу. Після зміни тестів спочатку очистьте шлях попередньої копії, щоб не залишити файли, перейменовані на хості.

```powershell
docker compose exec -T -u 0 app rm -rf -- /tmp/minecraft-tests
docker compose cp tests/. app:/tmp/minecraft-tests

docker compose exec -T app python -m pytest -q -ra -p no:cacheprovider /tmp/minecraft-tests/unit
docker compose exec -T -e RUN_MIGRATION_TESTS=1 app python -m pytest -q -ra -p no:cacheprovider /tmp/minecraft-tests/integration
docker compose exec -T -e RUN_MIGRATION_TESTS=1 app python -m pytest -q -ra -p no:cacheprovider /tmp/minecraft-tests
docker compose exec -T -e RUN_MIGRATION_TESTS=1 app python -m pytest -q -ra -p no:cacheprovider /tmp/minecraft-tests/integration/test_analytics.py

docker compose exec -T -e RUN_MIGRATION_TESTS=1 -e COVERAGE_FILE=/tmp/.coverage.minecraft app python -m pytest -q -ra -p no:cacheprovider --cov --cov-report=term-missing --cov-report=xml:/tmp/coverage.xml --cov-report=json:/tmp/coverage.json /tmp/minecraft-tests
docker compose exec -T -e COVERAGE_FILE=/tmp/.coverage.minecraft app python -m coverage report '--include=src/services/*' --fail-under=70
```

Інтеграційні тести створюють тимчасові бази у PostgreSQL і очищають їх після завершення. Стандартний користувач БД у контейнері має потрібне право `CREATEDB`. Модульним тестам PostgreSQL не потрібен. [Результати, запуск без мережі та HTML-звіт](docs/testing.md).

## Зупинка

```powershell
docker compose stop
```

`docker compose down` видаляє контейнери та мережу проєкту і зберігає іменований volume. `docker compose down -v` також видаляє базу даних у volume відповідного Compose-проєкту.

## Структура й документація

- [Схема, ER-діаграма, ключі, індекси та нормалізація](docs/schema.md)
- [SQL-приклади, рейтинг і плани виконання](docs/queries.md)
- [Архітектура, транзакції та блокування](docs/architecture.md)
- [Контракт API та відтворювані HTTP-приклади](docs/api-validation.md)
- [Структура файлів, відповідність методичці й формат здачі](docs/compliance.md)
- [Тестування та покриття](docs/testing.md)

Код застосунку міститься в `src/`, тести — в `tests/unit/` і `tests/integration/`, міграції Alembic — у `migrations/`. Налаштування контейнерів, тестового покриття та шаблон середовища розміщено в корені репозиторію.

## Обмеження

Це локальний backend API. Події Minecraft моделюються HTTP-запитами. Інтеграції з реальним ігровим сервером, RCON, окремого frontend, автентифікації та авторизації немає. Налаштування `whitelist_enabled` зберігається як прапорець. Для публічного розгортання потрібні контроль доступу, TLS і захищене керування секретами.

Чинний бан блокує наступні підключення на відповідний сервер, а відкриту сесію можна завершити звичайним способом. Видалення сервера фізично видаляє його налаштування, сесії, бани та журнал. Історична аналітика охоплює сервери, які залишилися в базі.

Відомі попередження під час тестування стосуються Starlette та `httpx` у `TestClient`, а також FastAPI та `opentelemetry._logs`. [Результати перевірки Swagger і тестів](docs/testing.md).
