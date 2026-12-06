# Запити до бази даних

## Транзакційна реєстрація сервера

`POST /servers` реєструє адресу Minecraft Java Edition, параметри гри й подію створення. Сервіс читає `users` та `servers` і додає пов’язані рядки в `servers`, `server_settings` і `server_logs`.

1. Pydantic перевіряє JSON, нормалізує адресу й застосовує значення за замовчуванням.
2. Сервіс відкриває транзакцію до першого SQL-запиту, знаходить власника й перевіряє пару адреси та порту.
3. Перший `flush` надсилає `INSERT` сервера й отримує ID. Наступні два додають налаштування та подію з цим ID.
4. Сервіс копіює дані трьох записів у Pydantic-відповідь. Клієнт отримує її після `COMMIT`. При помилці контекст транзакції виконує `ROLLBACK`.

### Параметризовані SQL-еквіваленти

Параметри `:name` нижче відповідають зв’язаним параметрам SQLAlchemy. Для двох залежних `INSERT` параметр `:server_id` береться з `RETURNING` першої вставки.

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

Для цього прикладу очікується один рядок зі статусом `offline`, режимом `survival`, складністю `normal` та подією `server_created`. У тестовій БД сервер і подія отримали ID `1`. У підключеній БД значення ID й часу визначає PostgreSQL. [Повний приклад запиту й відповіді](../README.md#реєстрація-сервера)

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

Приклад відповідає `GET /servers/1?event_type=status_changed&logs_page=1&logs_page_size=1`. Параметри `server_id`, `event_type`, `limit` і `offset` дорівнюють `1`, `status_changed`, `1` і `0`. Без `event_type` обидва запити журналу використовують тільки умову за `server_id`.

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
