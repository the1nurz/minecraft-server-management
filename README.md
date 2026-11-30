# Розробка backend-системи управління ігровими серверами Minecraft

**Автор:** Школа Михайло Володимирович, ІМ-53.

Індивідуальна курсова робота з баз даних. Мета проєкту — створити backend-систему для управління ігровими серверами Minecraft, їхніми налаштуваннями та даними гравців.

## Поточний етап

День 1 із 15: ініціалізація проєкту. Створено структуру каталогів і мінімальний FastAPI-додаток із привітанням та перевіркою працездатності. Підключення до бази даних, ORM-моделі, міграції, Docker і бізнес-логіку буде реалізовано на наступних етапах.

Заплановані таблиці: `users`, `servers`, `server_settings`, `players`, `sessions`, `bans`, `server_logs`.

## Технологічний стек

- Python 3.12 та FastAPI;
- PostgreSQL, SQLAlchemy 2.0, Alembic і драйвер Psycopg 3;
- Pytest та HTTPX для тестування;
- Uvicorn для запуску застосунку;
- Docker Compose;
- Git та GitHub.

PostgreSQL і Docker не потрібні для запуску поточної версії.

## Запуск у Windows PowerShell

Відкрийте термінал у кореневій папці цього проєкту. Перевірте, що команда `python --version` показує Python 3.12, і виконайте:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn src.main:app --reload
```

Якщо `.venv` вже створено, першу команду можна пропустити. Активація середовища не обов'язкова: команди вище безпосередньо використовують його Python.

Застосунок доступний за адресою <http://127.0.0.1:8000>. Для зупинки натисніть `Ctrl+C`.

## Перевірка endpoints

В іншому вікні PowerShell виконайте:

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8000/
Invoke-RestMethod -Uri http://127.0.0.1:8000/health
```

`GET /` повертає назву проєкту та привітання:

```json
{
  "project": "Minecraft Server Management Backend",
  "message": "Вітаємо в backend-системі управління ігровими серверами Minecraft!"
}
```

`GET /health` повертає:

```json
{"status": "ok"}
```

Ця перевірка підтверджує, що застосунок відповідає на HTTP-запити; базу даних вона поки що не перевіряє. Інтерактивна документація API: <http://127.0.0.1:8000/docs>.

## Структура проєкту

```text
src/
    __init__.py
    main.py
    models/
    repositories/
    services/
    api/
tests/
    integration/
    unit/
docs/
migrations/
requirements.txt
.gitignore
README.md
```

Файли `.gitkeep` зберігають порожні каталоги в Git. Каталоги моделей, репозиторіїв, сервісів, API, тестів, документації та міграцій підготовлено для подальшої роботи.
