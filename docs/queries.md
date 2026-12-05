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
