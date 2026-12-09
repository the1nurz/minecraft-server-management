# Запити до бази даних

SQL для створення, читання й зміни стану є параметризованими еквівалентами операцій SQLAlchemy. Скорочені проєкції показують поля, важливі для сценарію. Умовні переходи, межі транзакцій і формування відповідей контролює сервіс. Запит рейтингу збігається з текстом оператора в [аналітичному репозиторії](../src/repositories/analytics.py). Виконуйте приклади запису лише в ізольованій БД.

Числові ID в прикладах відповідей належать конкретному демонстраційному запуску. Для `server_id` використовуйте поле `id` із відповіді `POST /servers` або знайдіть збіг `host` і `port` у результатах `GET /servers`. Для `session_id` використовуйте поле `id` із відповіді `join`, а для `owner_id` — ідентифікатор наявного власника.

## Транзакційна реєстрація сервера

`POST /servers` реєструє адресу Minecraft Java Edition, параметри гри й подію створення. Сервіс читає `users` та `servers` і додає пов’язані рядки в `servers`, `server_settings` і `server_logs`.

1. Pydantic перевіряє JSON, нормалізує адресу й застосовує значення за замовчуванням.
2. Сервіс відкриває транзакцію до першого SQL-запиту, знаходить власника й перевіряє пару адреси та порту.
3. Перший `flush` надсилає `INSERT` сервера й отримує ID. Наступні два додають налаштування та подію з цим ID.
4. Сервіс копіює дані трьох записів у Pydantic-відповідь. Клієнт отримує її після `COMMIT`. При помилці контекст транзакції виконує `ROLLBACK`.

### Параметризовані SQL-еквіваленти

Параметри `:name` нижче відповідають зв’язаним параметрам SQLAlchemy. Дані беруться з перевіреного запиту, а текст `:message` генерує сервіс. Для двох залежних `INSERT` параметр `:server_id` береться з `RETURNING` першої вставки.

```sql
BEGIN;

SELECT id, username
FROM users
WHERE id = :owner_id;

SELECT id
FROM servers
WHERE host = :host AND port = :port;

INSERT INTO servers (owner_id, host, port, minecraft_version, max_players)
VALUES (:owner_id, :host, :port, :minecraft_version, :max_players)
RETURNING id, status;

INSERT INTO server_settings (server_id, game_mode, difficulty, pvp_enabled, whitelist_enabled)
VALUES (:server_id, :game_mode, :difficulty, :pvp_enabled, :whitelist_enabled);

INSERT INTO server_logs (server_id, event_type, message)
VALUES (:server_id, 'server_created', :message)
RETURNING id, occurred_at;

COMMIT;
```

`uq_servers_host_port` гарантує унікальність під час паралельних вставок. Помилка `23505` з цією назвою дає HTTP 409. Якщо власник зникає між пошуком і вставкою, `23503` від `servers_owner_id_fkey` дає HTTP 404. Інші порушення обмежень спричиняють відкат і загальну відповідь HTTP 500.

### Перевірка результату в PostgreSQL

Після ручного HTTP 201 перевірте, що сервер, налаштування й подія мають спільний ID сервера.

```sql
SELECT s.id, s.owner_id, s.status, cfg.game_mode, cfg.difficulty,
       log.id AS event_id, log.event_type, log.occurred_at
FROM servers AS s
JOIN server_settings AS cfg ON cfg.server_id = s.id
JOIN server_logs AS log ON log.server_id = s.id
WHERE s.host = 'new-survival.example.test'
  AND s.port = 25565
  AND log.event_type = 'server_created';
```

Для цього прикладу очікується один рядок зі статусом `offline`, режимом `survival`, складністю `normal` та подією `server_created`. У тестовій БД сервер і подія отримали ID `1`. У підключеній БД значення ID й часу визначає PostgreSQL. [Відтворювані запити й відповіді](api-validation.md#відтворювані-приклади)

## Список Minecraft-серверів

`GET /servers` допомагає знайти сервери для перегляду. `INNER JOIN users` отримує обов’язкового власника. `LEFT JOIN server_settings` додає налаштування і зберігає в результаті сервер без відповідного запису. Первинний ключ `server_settings.server_id` гарантує, що рядок сервера не дублюється. `COUNT(*)` має ті самі `JOIN` і `WHERE`, що й список. Ліміт і зміщення застосовуються тільки до списку.

`settings: null` у списку та деталях дає змогу прочитати наявні неповні дані. `LEFT JOIN` використовується в запитах читання. `POST /servers` повертає HTTP 201 з об’єктом `settings` після фіксації сервера, налаштувань і події створення. Якщо запис налаштувань порушує обмеження PostgreSQL, відкочується вся транзакція створення.

Нижче еквівалент запитів для `status=online&search=EXAMPLE.TEST&min_players=25&sort_by=max_players&sort_order=desc&page=1&page_size=2`. Значення параметрів `status`, `escaped_search`, `min_players`, `limit` і `offset` відповідно дорівнюють `online`, `EXAMPLE.TEST`, `25`, `2` і `0`. У разі пошуку застосунок екранує `%`, `_` та сам символ екранування `/` до передавання параметра. Інші необов’язкові фільтри додають рівність за власником, версією, режимом гри або складністю.

```sql
SELECT count(*)
FROM servers AS s
JOIN users AS u ON u.id = s.owner_id
LEFT JOIN server_settings AS cfg ON cfg.server_id = s.id
WHERE s.status = :status
  AND s.host ILIKE '%' || :escaped_search || '%' ESCAPE '/'
  AND s.max_players >= :min_players;

SELECT s.id, s.owner_id, u.username, s.host, s.port, s.minecraft_version,
       s.status, s.max_players, cfg.server_id AS settings_server_id,
       cfg.game_mode, cfg.difficulty, cfg.pvp_enabled, cfg.whitelist_enabled
FROM servers AS s
JOIN users AS u ON u.id = s.owner_id
LEFT JOIN server_settings AS cfg ON cfg.server_id = s.id
WHERE s.status = :status
  AND s.host ILIKE '%' || :escaped_search || '%' ESCAPE '/'
  AND s.max_players >= :min_players
ORDER BY s.max_players DESC, s.id ASC
LIMIT :limit OFFSET :offset;
```

В ізольованій БД із демонстраційним набором SQL та API повернули `total = 3` і `total_pages = 2`. Першу сторінку склали `bedwars-arena.example.test` (ID 10, місткість 64) і `prison-network.example.test` (ID 7, місткість 50).

Порядок за замовчуванням — `id ASC`. Для кожного іншого поля використовується додатковий `id ASC`. Зміщення дорівнює `(page - 1) * page_size`. Якщо сторінка поза діапазоном, API повертає порожній список із метаданими, отриманими через `COUNT`. Додавання або видалення записів між запитами може зсунути межі сторінок навіть за стабільного порядку. [LIMIT і OFFSET у PostgreSQL](https://www.postgresql.org/docs/current/queries-limit.html)

Індекс `idx_servers_status_id` може допомогти для фільтра за статусом і порядку за ID. Ключі `users.id` і `server_settings.server_id` підтримують JOIN. Для пошуку підрядка з початковим `%` звичайний B-tree зазвичай не допомагає. На малому наборі PostgreSQL може обрати послідовне сканування.

## Детальна інформація про сервер

`GET /servers/{server_id}` повертає сервер із власником і налаштуваннями. Журнал читається окремо, щоб кілька подій не дублювали дані сервера. Відсутній сервер дає HTTP 404, а сервер без подій повертає порожню сторінку журналу.

Приклад відповідає `GET /servers/{server_id}?event_type=status_changed&logs_page=1&logs_page_size=1`. Для демонстрації знайдіть ID сервера `survival-world.example.test` на порту `25565`. Параметри `event_type`, `limit` і `offset` дорівнюють `status_changed`, `1` і `0`. Без `event_type` обидва запити журналу використовують тільки умову за `server_id`.

```sql
SELECT s.id, s.owner_id, u.username, s.host, s.port, s.minecraft_version,
       s.status, s.max_players, cfg.server_id AS settings_server_id,
       cfg.game_mode, cfg.difficulty, cfg.pvp_enabled, cfg.whitelist_enabled
FROM servers AS s
JOIN users AS u ON u.id = s.owner_id
LEFT JOIN server_settings AS cfg ON cfg.server_id = s.id
WHERE s.id = :server_id;

SELECT count(*)
FROM server_logs
WHERE server_id = :server_id AND event_type = :event_type;

SELECT id, event_type, occurred_at, message
FROM server_logs
WHERE server_id = :server_id AND event_type = :event_type
ORDER BY occurred_at DESC, id DESC
LIMIT :limit OFFSET :offset;
```

В ізольованій БД SQL та API повернули `survival-world.example.test`, власника `oak_mapper` і `logs.total = 2`. Першою була подія `status_changed` з ID 90 і часом `2026-11-30T18:00:00Z`.

Деталі можна знайти за PK `servers.id`. Індекс `idx_server_logs_server_occurred_id` підтримує відбір за ID сервера й потрібне сортування, а `event_type` перевіряється додатково. На малому наборі послідовне сканування теж може коштувати дешевше.

## Реєстрація гравця

`POST /players` вставляє UUID і перевірений нікнейм. Параметри `:player_uuid` і `:nickname` беруться з JSON `uuid` та `nickname`. Наприклад, для нового UUID і `DocsMiner` результат містить один рядок із канонічним UUID та нікнеймом. Первинний ключ `players_pkey` розв’язує також конкурентну реєстрацію того самого UUID. SQLSTATE `23505` для цього ключа відповідає HTTP 409.

```sql
INSERT INTO players (uuid, nickname)
VALUES (:player_uuid, :nickname)
RETURNING uuid, nickname;
```

## Підключення, відключення, бан і розбан

Кожна з чотирьох операцій відкриває транзакцію й першим запитом блокує рядок сервера. Подальші перевірки виконуються окремими SQL-запитами. За рівня ізоляції `READ COMMITTED` запит після очікування блокування бачить дані попередньої завершеної транзакції. Зміна статусу сервера має дотримуватися того самого порядку блокувань.

```sql
SELECT id, status, max_players
FROM servers
WHERE id = :server_id
FOR UPDATE;
```

### Підключення (`join`)

Сервіс перевіряє наявність гравця, статус `online` у заблокованому рядку, відсутність бану й активної сесії. Місткість порівнюється з фактичним числом активних підключень. Після цих перевірок PostgreSQL фіксує час початку через `clock_timestamp()`.

```sql
SELECT uuid FROM players WHERE uuid = :player_uuid;

SELECT server_id, player_uuid FROM bans
WHERE server_id = :server_id AND player_uuid = :player_uuid;

SELECT id FROM sessions
WHERE server_id = :server_id AND player_uuid = :player_uuid AND ended_at IS NULL;

SELECT count(*) FROM sessions
WHERE server_id = :server_id AND ended_at IS NULL;

INSERT INTO sessions (server_id, player_uuid, started_at)
VALUES (:server_id, :player_uuid, clock_timestamp())
RETURNING id, server_id, player_uuid, started_at, ended_at;
```

У `:server_id` передається ID сервера зі шляху, а в `:player_uuid` — UUID із JSON. Успішна вставка повертає один рядок із новим ID сесії й `ended_at=NULL`. Частковий унікальний індекс `uq_sessions_active_server_player` додатково захищає пару «сервер, гравець» від дублювання активних рядків. Якщо `COUNT(*)` досягнув `max_players`, сервіс повертає HTTP 409 до вставки.

### Відключення (`leave`)

`session_id` береться з відповіді на `join`. Умови `WHERE` захищають історію та інші сесії від випадкового оновлення. `GREATEST` гарантує `ended_at >= started_at` навіть після корекції годинника. Успішне оновлення повертає попередній ID та заповнений `ended_at`. Нуль оновлених рядків відповідає HTTP 404.

```sql
UPDATE sessions
SET ended_at = GREATEST(started_at, clock_timestamp())
WHERE id = :session_id AND server_id = :server_id
  AND player_uuid = :player_uuid AND ended_at IS NULL
RETURNING id, server_id, player_uuid, started_at, ended_at;
```

### Бан і розбан

Під час бану після блокування сервера повторно використовується перевірка гравця й бану з `join`. `:reason` береться з JSON або дорівнює `NULL`. Вставка повертає ключ, причину й час бану. Видалення повертає лише ID сервера для підтвердження операції, а HTTP 204 не має тіла. Чинний бан має ключ `(server_id, player_uuid)` і повертає HTTP 409 при повторній спробі. Сесія, відкрита до бану, завершується звичайним `leave`. Якщо бан зафіксовано першим, наступний `join` побачить блокування. `DELETE` знімає бан лише для вказаної пари та повертає HTTP 404, якщо рядка немає.

```sql
INSERT INTO bans (server_id, player_uuid, reason)
VALUES (:server_id, :player_uuid, :reason)
RETURNING server_id, player_uuid, banned_at, reason;

DELETE FROM bans
WHERE server_id = :server_id AND player_uuid = :player_uuid
RETURNING server_id;
```

### Журнал і rollback

Після успішної зміни сервіс додає `player_connected`, `player_disconnected`, `player_banned` або `player_unbanned` до журналу сервера в тій самій транзакції. Повідомлення містить UUID, для підключення й відключення також ID сесії, а для бану вказану причину. Сервіс повертає відповідь після `COMMIT`. Якщо PostgreSQL відхиляє подію журналу, `ROLLBACK` відкочує також вставку чи завершення сесії, накладення або видалення бану. Рядок сервера залишається заблокованим до завершення транзакції. Сервіс формує `:event_type` і `:message`, а PostgreSQL повертає ID і час події.

```sql
INSERT INTO server_logs (server_id, event_type, message)
VALUES (:server_id, :event_type, :message)
RETURNING id, occurred_at;
```

## Зміна статусу сервера

`PATCH /servers/{server_id}/status` змінює доступність сервера. Сервіс відкриває транзакцію й читає поточний стан під тим самим блокуванням, що й `join`, `leave`, бан та розбан. Відсутній рядок дає HTTP `404`. Рівність поточного й нового статусів дає HTTP `200` із `closed_sessions: 0` після одного `SELECT FOR UPDATE`. Для різних статусів дозволені всі переходи в межах `online`, `offline` і `maintenance`.

```sql
SELECT id, status FROM servers WHERE id = :server_id FOR UPDATE;

UPDATE servers SET status = :new_status WHERE id = :server_id;

WITH closure_time AS MATERIALIZED (SELECT clock_timestamp() AS at)
UPDATE sessions
SET ended_at = GREATEST(sessions.started_at, (SELECT at FROM closure_time))
WHERE sessions.server_id = :server_id AND sessions.ended_at IS NULL;

INSERT INTO server_logs (server_id, event_type, message)
VALUES (:server_id, 'status_changed', :message)
RETURNING id, occurred_at;
```

`UPDATE sessions` виконується лише при переході в `offline` або `maintenance`. PostgreSQL обчислює `clock_timestamp()` один раз для всього оновлення. `GREATEST` захищає обмеження `ended_at >= started_at`, якщо годинник змістився назад. `closed_sessions` дорівнює кількості рядків, змінених цим запитом. Завершені сесії й сесії інших серверів виключені умовою `WHERE`. При переході в `online` попередня історія лишається закритою.

Сервіс створює одну подію `status_changed` і підтверджує транзакцію лише після підготовки відповіді. Помилка журналювання викликає `ROLLBACK` статусу та всіх завершень сесій. Якщо першим зафіксовано `join`, зміна статусу закриває щойно створену сесію. Якщо першою зафіксовано зміну статусу в `offline` або `maintenance`, `join` бачить цей стан і повертає `409`. При повторному `PATCH` після очікування блокування застосунок порівнює ціль саме з останнім зафіксованим статусом.

Для сервера `1` із двома активними сесіями SQL і API повернули перехід `online` → `offline` та `closed_sessions = 2`. Повторний `PATCH` дав `previous_status = offline` і `closed_sessions = 0`. [Приклади зміни статусу](api-validation.md#відтворювані-приклади)

## Видалення сервера

`DELETE /servers/{server_id}` фізично видаляє зупинений сервер. Сервіс відкриває транзакцію і першим запитом блокує рядок сервера. Відсутній рядок дає `404`, статус `online` чи `maintenance` дає `409`. Лише після перевірки статусу `offline` сервіс підраховує активні сесії окремим запитом. Ненульовий результат дає `409` і зберігає суперечливий стан для діагностики.

```sql
SELECT id, status FROM servers WHERE id = :server_id FOR UPDATE;

SELECT count(*) FROM sessions
WHERE server_id = :server_id AND ended_at IS NULL;

DELETE FROM servers WHERE id = :server_id;
```

Для дозволеного видалення застосунок виконує один `DELETE` для `servers`. Чотири зовнішні ключі `ON DELETE CASCADE` видаляють `server_settings`, `sessions`, `bans` і `server_logs` у цій самій транзакції. Власник і гравці залишаються, бо сервер і залежні записи лише посилаються на них. `server_deleted` відсутня, оскільки журнал видаляється разом із сервером. Аналітика надалі працюватиме з історією серверів, що залишилися в БД.

HTTP `204` надходить після `COMMIT`. Якщо під час каскаду або фіксації виникає помилка, `ROLLBACK` відновлює сервер і залежні записи. Спільний порядок блокування узгоджує `DELETE` з `PATCH`, `join`, `leave`, баном і розбаном. Запит, який чекає на видалений рядок, після фіксації отримає `404`. Якщо першим зафіксовано `PATCH` зі статусом `online`, наступний `DELETE` поверне `409`.

Цей запит показує кількість рядків цільового сервера до видалення і після фіксації операції. Збережіть отриманий `server_id` до видалення й передайте те саме значення для обох перевірок.

```sql
SELECT
    (SELECT count(*) FROM servers WHERE id = :server_id) AS servers,
    (SELECT count(*) FROM server_settings WHERE server_id = :server_id) AS server_settings,
    (SELECT count(*) FROM sessions WHERE server_id = :server_id) AS sessions,
    (SELECT count(*) FROM bans WHERE server_id = :server_id) AS bans,
    (SELECT count(*) FROM server_logs WHERE server_id = :server_id) AS server_logs;
```

В ізольованій БД для сервера `11` перед успішним запитом було `1` налаштування, `1` завершена сесія, `1` бан і `5` подій журналу. Після `DELETE` всі п’ять лічильників, включно з самим сервером, дорівнювали нулю. `GET` деталей повернув `404`, а пошук за адресою повернув порожній список. [Приклад видалення](api-validation.md#відтворювані-приклади)

## Рейтинг активності гравців

Запит `GET /analytics/top-players` показує, хто провів найбільше часу в грі на кожному сервері протягом вибраного періоду. Параметри `:date_from`, `:date_to`, `:server_id`, `:top_n` і `:min_sessions` передаються в PostgreSQL як зв’язані значення. Дати в ISO 8601 перетворюються на UTC перед прив’язуванням. Для рейтингу всіх серверів `:server_id` дорівнює `NULL`. Типові `top_n=5` і `min_sessions=1`. Сума й середнє повертаються як PostgreSQL `NUMERIC`, зберігаються в Python як `Decimal` і записуються у JSON як числа без перетворення на двійковий `float`. Округлення середнього відбувається після агрегації. Фізичне видалення сервера вилучає його історичні сесії з рейтингу.

```sql
WITH clipped AS (
    SELECT s.server_id, s.player_uuid,
           EXTRACT(EPOCH FROM (
               LEAST(s.ended_at, CAST(:date_to AS timestamptz))
               - GREATEST(s.started_at, CAST(:date_from AS timestamptz))
           )) AS seconds
    FROM sessions AS s
    WHERE s.ended_at IS NOT NULL
      AND s.ended_at > s.started_at
      AND s.started_at < CAST(:date_to AS timestamptz)
      AND s.ended_at > CAST(:date_from AS timestamptz)
      AND (CAST(:server_id AS bigint) IS NULL OR s.server_id = CAST(:server_id AS bigint))
), totals AS (
    SELECT server_id, player_uuid, COUNT(*) AS session_count,
           SUM(seconds) AS total_playtime_seconds,
           ROUND(AVG(seconds), 6) AS average_session_seconds
    FROM clipped
    WHERE seconds > 0
    GROUP BY server_id, player_uuid
    HAVING COUNT(*) >= CAST(:min_sessions AS bigint)
), ranked AS (
    SELECT totals.*,
           ROW_NUMBER() OVER (
               PARTITION BY server_id ORDER BY total_playtime_seconds DESC, player_uuid ASC
           ) AS rank
    FROM totals
)
SELECT r.server_id, s.host, s.port, u.username AS owner_username,
       r.player_uuid, p.nickname, r.session_count, r.total_playtime_seconds, r.average_session_seconds, r.rank
FROM ranked AS r
JOIN players AS p ON p.uuid = r.player_uuid
JOIN servers AS s ON s.id = r.server_id
JOIN users AS u ON u.id = s.owner_id
WHERE r.rank <= CAST(:top_n AS bigint)
UNION ALL
SELECT NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL
WHERE CAST(:server_id AS bigint) IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM servers WHERE id = CAST(:server_id AS bigint))
ORDER BY server_id ASC, rank ASC;
```

| Частина | Що обчислює |
| --- | --- |
| `clipped` | Вибирає завершені сесії з позитивним перетином із напіввідкритим інтервалом `[date_from, date_to)`. Для кожної сесії `GREATEST` бере пізніший початок, `LEAST` бере раніше завершення, а `EXTRACT(EPOCH …)` повертає секунди з мікросекундною точністю. |
| `totals` | Групує за `server_id, player_uuid`. `COUNT(*)` рахує сесії з позитивним перетином, `SUM(seconds)` підсумовує час, `AVG(seconds)` обчислює середнє врахованих частин. `HAVING` відкидає групи, які не досягли `min_sessions`. Округлення до шести знаків застосовується до середнього після агрегації. |
| `ranked` | `ROW_NUMBER()` дає послідовні місця окремо в кожному `PARTITION BY server_id`. При однаковій сумі місце визначає UUID за зростанням. |
| `JOIN players` | Додає поточний нікнейм за унікальним UUID. |
| `JOIN servers` | Додає адресу, порт і посилання на власника за первинним ключем сервера. |
| `JOIN users` | Додає ім’я власника за його первинним ключем. |
| Фінальний відбір | Пропускає лише `rank <= top_n` із кожного сервера й повертає рядки за `server_id, rank`. |

Три JOIN використовують унікальні ключі й додають дані після агрегації. Коли передано невідомий `server_id`, `UNION ALL` додає один службовий рядок, який API перетворює на `404`. Існування сервера й рейтинг перевіряються одним SQL-оператором в одному знімку PostgreSQL. Наявний сервер без підхожих сесій дає `200` із порожнім списком.

Для листопада 2026 року сервер `survival-world.example.test:25565` очолив `LapisPilot` з однією сесією та `9480` секундами. Для ручної перевірки візьмімо вікно 10:00–11:00 UTC та дві сесії 09:50–10:20 і 10:50–11:10. До періоду потрапляють 20 та 10 хвилин. `SUM = 1800` секунд, `COUNT = 2`, `AVG = 900` секунд. Сесія, що закінчилася рівно о 10:00, дає нуль секунд і не входить до `COUNT`. [Приклад відповіді API](api-validation.md#відтворювані-приклади)

### План виконання PostgreSQL

Для повного SQL вище виконано `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` із `top_n = 5` і `min_sessions = 1`. Широке вікно — з 1 вересня до 1 грудня 2026 року, вузьке — з 30 до 31 жовтня, обидва від 00:00 UTC. Фільтр одного сервера використовував ID `survival-world.example.test:25565`. Великий набір мав 150 демонстраційних і 99 850 згенерованих сесій на тих самих 10 серверах із 30 гравцями. Згенеровані початки розподілено з кроком в одну хвилину від 1 вересня, тривалості — від 5 до 84 хвилин. Перед вимірюванням виконано `ANALYZE sessions, players, servers, users` в ізольованій БД.

Для кожного сценарію наведено медіани трьох прогонів. Лічильники відповідають прогону з медіанним часом виконання. Стовпець «пройшло / відкинуто» показує фактичні рядки вузла сканування `sessions` і відсів його фільтром. Індекс може відсіювати додаткові рядки до читання таблиці.

| Сесій | Сервери | Вікно | Сканування `sessions` | Пройшло / відкинуто | Рядків SQL | Планування, мс | Виконання, мс | Shared hit / read |
| ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 150 | Усі | Широке | Seq Scan | 136 / 14 | 50 | 0,290 | 0,248 | 203 / 0 |
| 150 | Один | Широке | Bitmap Heap Scan | 13 / 2 | 5 | 0,219 | 0,087 | 35 / 0 |
| 150 | Усі | Вузьке | Seq Scan | 1 / 149 | 1 | 0,228 | 0,067 | 8 / 0 |
| 150 | Один | Вузьке | Bitmap Heap Scan | 0 / 8 | 0 | 0,289 | 0,060 | 5 / 0 |
| 100 000 | Усі | Широке | Seq Scan | 99 986 / 14 | 50 | 0,303 | 32,997 | 938 / 0 |
| 100 000 | Один | Широке | Bitmap Heap Scan | 9 998 / 2 | 5 | 0,299 | 4,349 | 1 029 / 0 |
| 100 000 | Усі | Вузьке | Seq Scan | 1 485 / 98 515 | 50 | 0,270 | 4,537 | 938 / 0 |
| 100 000 | Один | Вузьке | Bitmap Heap Scan | 148 / 8 499 | 5 | 0,288 | 1,245 | 892 / 0 |

- Для всіх серверів планувальник обрав `Seq Scan`. На 100 000 сесіях широке вікно передало до агрегації 99 986 рядків, вузьке — 1 485. Вузьке вікно зменшило обсяг агрегації за того самого способу сканування.
- Для конкретного сервера `Bitmap Index Scan` за `idx_sessions_server_started_id` звузив вибірку за `server_id` та верхньою межею `started_at`. Перевірку `ended_at` виконав `Bitmap Heap Scan`. Індекс активних сесій не застосовується до цього рейтингу завершених сесій.
- На малому наборі використано первинні індекси в `Index Scan` і `Index Only Scan`, а для приєднання таблиць — `Nested Loop` та `Hash Join`. На великому наборі для трьох JOIN обрано `Hash Join`. Для групування плани використовували хеш-агрегацію або агрегацію після сортування. `WindowAgg` обчислив місця, а фінальне сортування впорядкувало відповідь. Тимчасових блоків сортування не було.
- Усі вісім вимірів виконано з даними у спільних буферах. Планувальник вибирав спосіб сканування самостійно. Наявних індексів достатньо для перевірених наборів, схема лишилася без змін.



### Повторний вимір на PostgreSQL 18.7

В ізольованому Compose-проєкті повторено той самий SQL, часові вікна й три прогони на сценарій. Для великої вибірки додано 99 850 завершених сесій у межах транзакції, яку потім відкочено. Генерація починалася з хвилини 0, а розподіл гравців був за відсортованими UUID. Початкові виміри збережено вище. Нижче наведено фактичні значення повторного запуску. Лічильники та буфери відповідають прогону з медіанним часом виконання.

| Сесій | Сервери | Вікно | Сканування сесій | Пройшло / відкинуто | Рядків SQL | Планування, мс | Виконання, мс | Shared hit / read |
| ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 150 | Усі | Широке | Seq Scan | 136 / 14 | 50 | 0,695 | 0,705 | 8 / 0 |
| 150 | Один | Широке | Bitmap Heap Scan | 13 / 2 | 5 | 0,576 | 0,232 | 15 / 0 |
| 150 | Усі | Вузьке | Seq Scan | 1 / 149 | 1 | 0,588 | 0,188 | 5 / 0 |
| 150 | Один | Вузьке | Bitmap Heap Scan | 0 / 8 | 0 | 0,438 | 0,093 | 5 / 0 |
| 100 000 | Усі | Широке | Seq Scan | 99 986 / 14 | 50 | 0,798 | 78,423 | 938 / 0 |
| 100 000 | Один | Широке | Bitmap Heap Scan | 9 998 / 2 | 5 | 0,599 | 10,489 | 1 029 / 0 |
| 100 000 | Усі | Вузьке | Seq Scan | 1 485 / 98 515 | 50 | 0,916 | 11,218 | 938 / 0 |
| 100 000 | Один | Вузьке | Bitmap Heap Scan | 148 / 8 500 | 5 | 0,578 | 3,129 | 892 / 0 |

`Seq Scan` читає таблицю і застосовує фільтри до її рядків. Для одного сервера `Bitmap Index Scan` знаходить кандидати через `idx_sessions_server_started_id`, а `Bitmap Heap Scan` читає відповідні сторінки таблиці та перевіряє решту умов. У великому наборі `Hash Join` використовує ключі для приєднання довідкових даних. У частині малих планів `Nested Loop` виконує внутрішній пошук для рядків зовнішнього вузла. `Aggregate` формує кількість, суму й середнє для кожної пари, `Sort` впорядковує рядки, а `WindowAgg` обчислює місце в межах сервера. Порядок вузлів і їхня наявність залежать від оцінок планувальника та фактичного обсягу даних.

Окремі `EXPLAIN (ANALYZE, BUFFERS)` на 10 серверах, 150 сесіях і 100 подіях для списку за статусом, підрахунку активних сесій і перегляду останньої події обрали `Seq Scan`. На цьому наборі використання `idx_servers_status_id`, `uq_sessions_active_server_player` та `idx_server_logs_server_occurred_id` для читання не зафіксовано. Унікальність активної сесії перевіряється через частковий індекс незалежно від плану SELECT.
