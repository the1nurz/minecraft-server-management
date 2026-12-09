# Відповідність методичці та структура репозиторію

Індивідуальна курсова робота Школи Михайла Володимировича, ІМ-53. Матриця спирається на [методичні рекомендації викладача](https://github.com/ZheniaTrochun/db-intro-course/blob/master/course-work/course_work.md). Статус «Виконано» означає, що вимога має реалізацію та вказаний спосіб перевірки.

## Обов’язкові вимоги

| Вимога | Реалізація | Файл або місце | Доказ виконання | Статус |
| --- | --- | --- | --- | --- |
| Окрема предметна область і backend для роботи з БД | Управління Minecraft-серверами, конфігурацією, гравцями, сесіями та банами. Один автор. | [README](../README.md), [маршрути](../src/api) | Одинадцять бізнес-операцій у [OpenAPI](http://127.0.0.1:8000/openapi.json) та відповідні [інтеграційні тести](../tests/integration) | Виконано |
| PostgreSQL та ORM або SQL Builder | PostgreSQL 18, SQLAlchemy 2.0 для моделей, ORM-операцій і параметризованого SQL | [Compose](../docker-compose.yml), [підключення](../src/database.py), [моделі](../src/models/__init__.py), [репозиторії](../src/repositories) | [Тести схеми](../tests/integration/test_schema.py) і [репозиторіїв](../tests/integration/test_repositories.py) виконуються на PostgreSQL | Виконано |
| Щонайменше 5–7 пов’язаних таблиць | Сім предметних таблиць | [ER-діаграма](schema.md#er-діаграма), [міграція 0001](../migrations/versions/0001_create_initial_schema.py) | Повторний `upgrade head` в ізольованій БД, зіставлення метаданих з ORM та [тест міграції](../tests/integration/test_schema.py#L68) | Виконано |
| Нормалізація до 3НФ | Кандидатні ключі та функціональні залежності за правилами предметної області | [Нормалізація](schema.md#нормалізація-до-3нф) | Аналіз 1НФ–3НФ для кожної таблиці. [Тести схеми](../tests/integration/test_schema.py) підтверджують обмеження, на які спирається аналіз | Виконано |
| Типи, PK, FK, UNIQUE та CHECK | PK у кожній таблиці, складений PK у `bans`, спільний PK/FK у `server_settings`, сім зовнішніх ключів, два UNIQUE та відповідні CHECK | [Таблиці](schema.md#таблиці-та-обмеження), [дії FK](schema.md#дії-зовнішніх-ключів), [моделі](../src/models/__init__.py) | Перевірка каталогів PostgreSQL, [перевірки недопустимих записів](../tests/integration/test_schema.py#L163) і каскаду | Виконано |
| Щонайменше 2–3 індекси | Три звичайні додаткові B-tree й один частковий унікальний B-tree | [Індексування](schema.md#індексування), [міграція](../migrations/versions/0001_create_initial_schema.py) | `pg_indexes`, [частковий індекс у тестах](../tests/integration/test_schema.py#L118), [EXPLAIN ANALYZE](queries.md#план-виконання-postgresql) | Виконано |
| Один комплексний сценарій створення | Реєстрація сервера, його налаштувань і першої події одним COMMIT. Валідація та обробка FK і UNIQUE. | [Сервіс](../src/services/server_service.py#L39), [HTTP-контракт](api-validation.md) | [Сервіс і rollback](../tests/integration/test_server_service.py), [HTTP 201, 404, 409, 422, 500](../tests/integration/test_servers_api.py) та [контракт HTTP, включно з 400](../tests/unit/test_http_validation_contract.py) | Виконано |
| Один сценарій UPDATE за поточним станом із блокуванням | Зміна статусу під `FOR UPDATE`, завершення сесій одним UPDATE, журнал і атомарний rollback | [Сервіс](../src/services/server_service.py#L88), [блокування](architecture.md#песимістичне-блокування) | [Статуси](../tests/integration/test_server_status_api.py), [конкурентні сценарії](../tests/integration/test_player_concurrency.py) з `pg_blocking_pids` | Виконано |
| Один сценарій видалення | Фізичне видалення `offline`-сервера без активних сесій. Каскад забезпечує PostgreSQL. | [Сервіс](../src/services/server_service.py#L107), [DELETE SQL](queries.md#видалення-сервера) | [Каскад, відкат на COMMIT і HTTP 204](../tests/integration/test_server_deletion_api.py), [конкурентні сценарії](../tests/integration/test_player_concurrency.py) | Виконано |
| Два прості SELECT | Список із фільтрами, JOIN, сортуванням, COUNT і LIMIT/OFFSET. Деталі з власником, налаштуваннями та сторінкою журналу. | [Читання](../src/services/server_read_service.py), [репозиторії](../src/repositories/__init__.py) | [SQL-запити читання](../tests/integration/test_server_reads.py), [HTTP-читання](../tests/integration/test_servers_read_api.py) | Виконано |
| Один складний аналітичний сценарій | Топ гравців за часом, три CTE, GROUP BY/HAVING, COUNT/SUM/AVG, JOIN, ROW_NUMBER | [SQL у репозиторії](../src/repositories/analytics.py), [пояснення й результат](queries.md#рейтинг-активності-гравців) | [Результати і точність](../tests/integration/test_analytics.py), [знімок під час видалення](../tests/integration/test_postgres_consistency.py#L52), EXPLAIN | Виконано |
| Транзакції, помилки й захист від SQL-ін’єкцій | Репозиторії отримують сесію від сервісу, користувацькі значення передаються параметрами; сортування вибирає колонку з переліку | [Транзакції](architecture.md#межі-запису), [правила API](api-validation.md) | [Репозиторії](../tests/integration/test_repositories.py), [пошук](../tests/integration/test_server_reads.py), [реальні FK-збої](../tests/integration/test_postgres_consistency.py) | Виконано |
| Інтеграційні тести CRUD, аналітики, транзакцій та збоїв і допоміжні модульні тести | 281 інтеграційний і 84 модульні тести | [Результати та організація](testing.md), [тести](../tests) | 365 успішних тестів, 0 FAIL, 0 SKIP і 0 XFAIL; окремий модульний запуск доступний без мережі | Виконано |
| Покриття бізнес-логіки від 70% | Автоматичний поріг до комбінованого результату сервісів | [Конфігурація](../.coveragerc), [команди](../README.md#тестування), [розрахунок](testing.md#вимірювання) | Комбіноване покриття сервісів 97,32%, перевірка порога повертає 0 | Виконано |
| Docker Compose, змінні середовища, volume та міграції | API і PostgreSQL, готовність БД, іменований volume, окремий Alembic CLI | [Compose](../docker-compose.yml), [Dockerfile](../Dockerfile), [шаблон](../.env.example), [міграції](../migrations) | Чистий клон, новий volume та повторний `upgrade → downgrade → upgrade`, [тест міграції](../tests/integration/test_schema.py#L68) | Виконано |
| README, схема з ERD, документація SQL | Інструкція запуску, тести і HTTP-приклади. Схема описує колонки, ключі, зв’язки, компроміси та індекси. SQL-документація пояснює бізнес-питання, запити й результати. | [README](../README.md), [схема](schema.md), [запити](queries.md) | Чистий запуск, виконання SQL і HTTP-прикладів у відокремленому середовищі, рендеринг ERD | Виконано |
| Репозиторій і готовність до здачі | GitHub містить код, міграції, тести, Dockerfile і Compose | [Репозиторій](https://github.com/the1nurz/minecraft-server-management) | Збірка з чистого клону. Перелік документації й файлів проєкту наведено в розділі нижче | Виконано |
| Подання й індивідуальний захист | Форма, запис на короткий дзвінок, демонстрація та пояснення власного внеску | [Формат здачі](#формат-здачі) | Дії автора при поданні | Очікується на фінальному етапі |

## Рекомендації та умовні вимоги

| Вимога | Реалізація | Файл або місце | Доказ виконання | Статус |
| --- | --- | --- | --- | --- |
| Ізолювати БД тестів і чистити дані між сценаріями | Тимчасові бази для транзакцій із COMMIT. Для репозиторіїв використовуються відкат і збережені точки. | [Fixtures](../tests/integration/conftest.py) | Бази з префіксом `minecraft_migration_test_` прибираються після тестів | Виконано |
| Відтворювані демонстраційні дані | Python seed генерує і вставляє дані в PostgreSQL, перевіряє повторний запуск | [Генератор](../src/seed.py), [інструкція](../README.md#швидкий-запуск-у-powershell) | [Тести seed](../tests/integration/test_seed.py), 313 записів після генерації й нуль доданих повторно | Виконано |
| Послідовна структура каталогу та окрема архітектура | Шари API, схем, сервісів, репозиторіїв і моделей з окремими тестами | [Архітектура](architecture.md), [дерево](#структура-файлів) | Структура адаптована до Python. CRUD, валідація та сервіси мають окремі сценарії тестування | Виконано |
| Спільні гілки, PR, склад команди й CONTRIBUTIONS.md для групи | Робота індивідуальна, автор і група зазначені в README | [README](../README.md) | Один учасник | Для групової роботи |

Кардинальність і зовнішні ключі звірено з матеріалами про ER та DDL. Пояснення нормалізації, блокувань та індексів спираються на відповідні лекції, а аналітика використовує конструкції з лекцій про агрегати, вікна й CTE. [Матеріали курсу](https://github.com/ZheniaTrochun/db-intro-course/tree/master/lectures) · [Лабораторні матеріали](https://github.com/ZheniaTrochun/db-intro-course/tree/master/labs)

## Формат здачі

1. Підготувати GitHub або GitLab із усім кодом, міграціями, тестами, Dockerfile, Compose, README та документацією схеми й запитів. Для групового проєкту додати `CONTRIBUTIONS.md`.
2. Заповнити форму з посиланням на репозиторій і складом команди. Якщо посилання на форму відсутнє, методичка пропонує звернутися до лектора в Telegram.
3. Записатися на співбесіду тривалістю приблизно 10–15 хвилин, продемонструвати застосунок і пояснити особистий внесок. Автор має бути готовий пояснити весь код.
4. Подати роботу до кінця залікового тижня. Перед поданням перевірити опубліковану версію, запуск Compose, успішні тести й повноту документації.

Методичка передбачає документацію в репозиторії. Окремих вимог до DOCX, PDF, слайдів або відео в розділі здачі немає. Демонстраційні дані рекомендовані. [Розділ про подання й захист](https://github.com/ZheniaTrochun/db-intro-course/blob/master/course-work/course_work.md#L634-L671)

## Структура файлів

До дерева входять файли проєкту та його документації.

```text
.
├── .coveragerc
├── .dockerignore
├── .env.example
├── .gitignore
├── Dockerfile
├── README.md
├── alembic.ini
├── docker-compose.yml
├── docs/
│   ├── .gitkeep
│   ├── api-validation.md
│   ├── architecture.md
│   ├── compliance.md
│   ├── queries.md
│   ├── schema-er.svg
│   ├── schema.md
│   └── testing.md
├── migrations/
│   ├── .gitkeep
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
│       └── 0001_create_initial_schema.py
├── requirements.txt
├── src/
│   ├── __init__.py
│   ├── api/
│   │   ├── .gitkeep
│   │   ├── analytics.py
│   │   ├── contracts.py
│   │   ├── players.py
│   │   └── servers.py
│   ├── database.py
│   ├── main.py
│   ├── models/
│   │   ├── .gitkeep
│   │   └── __init__.py
│   ├── repositories/
│   │   ├── .gitkeep
│   │   ├── __init__.py
│   │   └── analytics.py
│   ├── schemas/
│   │   ├── analytics.py
│   │   ├── common.py
│   │   ├── player.py
│   │   └── server.py
│   ├── seed.py
│   └── services/
│       ├── .gitkeep
│       ├── analytics_service.py
│       ├── player_service.py
│       ├── server_read_service.py
│       └── server_service.py
└── tests/
    ├── integration/
    │   ├── .gitkeep
    │   ├── conftest.py
    │   ├── test_analytics.py
    │   ├── test_player_concurrency.py
    │   ├── test_players_api.py
    │   ├── test_postgres_consistency.py
    │   ├── test_repositories.py
    │   ├── test_schema.py
    │   ├── test_seed.py
    │   ├── test_server_deletion_api.py
    │   ├── test_server_reads.py
    │   ├── test_server_service.py
    │   ├── test_server_status_api.py
    │   ├── test_servers_api.py
    │   ├── test_servers_read_api.py
    │   └── test_validation_api.py
    └── unit/
        ├── .gitkeep
        ├── test_http_validation_contract.py
        ├── test_operational_errors.py
        ├── test_read_and_api.py
        └── test_validation.py
```
