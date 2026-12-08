# Контракт валідації API

## Матриця маршрутів

Для кожного бізнес-маршруту помилки `422` мають масив `detail`, а `500` має рядок `detail`. Таблиця показує успіх і додаткові помилки конкретної операції. `400` на маршрутах із тілом означає, що FastAPI не зміг декодувати тіло. Типи успішних відповідей і формати помилок наведено в OpenAPI.

| Метод і шлях | Вхід, правила та типові значення | Успіх | Додаткові помилки | Основні інтеграційні перевірки |
| --- | --- | --- | --- | --- |
| `POST /servers` | JSON вимагає `owner_id`, `host`, `minecraft_version`, `max_players`. Типовий `port=25565`. Якщо `settings` пропущено, застосовуються типові налаштування. Адреса та версія нормалізуються. | `201`, сервер, налаштування й подія створення | `400`, `404` власник, `409` адреса з портом | `test_servers_api`, `test_server_service`, `test_validation_api` |
| `GET /servers` | Усі фільтри необов’язкові. Типові `sort_by=id`, `sort_order=asc`, `page=1`, `page_size=10`. | `200`, сторінка серверів і лічильники | — | `test_server_reads`, `test_servers_read_api` |
| `GET /servers/{server_id}` | Позитивний BIGINT у шляху. Необов’язкові `event_type`, `logs_page=1`, `logs_page_size=10`. | `200`, сервер із власником, налаштуваннями й сторінкою журналу | `404` сервер | `test_server_reads`, `test_servers_read_api` |
| `PATCH /servers/{server_id}/status` | Позитивний BIGINT у шляху. JSON вимагає `status` з дозволеного переліку. | `200`, попередній і новий статус та кількість завершених сесій | `400`, `404` сервер | `test_server_status_api`, `test_player_concurrency` |
| `DELETE /servers/{server_id}` | Позитивний BIGINT у шляху. Для видалення сервер має бути `offline` без активних сесій. | `204`, порожнє тіло | `404` сервер, `409` стан або активні сесії | `test_server_deletion_api`, `test_player_concurrency` |
| `POST /players` | JSON вимагає `uuid` і однорядковий `nickname`. UUID повертається в канонічній формі. | `201`, UUID і нікнейм | `400`, `409` UUID уже зареєстровано | `test_players_api`, `test_validation_api` |
| `POST /servers/{server_id}/join` | Позитивний BIGINT у шляху. JSON вимагає `player_uuid`. Сервер `online`, є місце й відсутні бан та активна сесія гравця. | `201`, створена сесія з відкритим `ended_at=null` | `400`, `404` сервер чи гравець, `409` конфлікт підключення | `test_players_api`, `test_player_concurrency`, `test_postgres_consistency` |
| `POST /servers/{server_id}/leave` | Позитивний BIGINT у шляху. JSON вимагає `player_uuid` і числовий `session_id` активної сесії. | `200`, завершена сесія | `400`, `404` сервер чи відповідна активна сесія | `test_players_api`, `test_player_concurrency`, `test_validation_api` |
| `POST /servers/{server_id}/bans` | Позитивний BIGINT у шляху. JSON вимагає `player_uuid`. `reason` можна пропустити або передати як `null`, інакше це однорядковий текст. | `201`, створене блокування | `400`, `404` сервер чи гравець, `409` повторний бан | `test_players_api`, `test_player_concurrency`, `test_postgres_consistency`, `test_validation_api` |
| `DELETE /servers/{server_id}/bans/{player_uuid}` | У шляху потрібні позитивний BIGINT і UUID. | `204`, порожнє тіло | `404` сервер чи блокування | `test_players_api`, `test_player_concurrency`, `test_validation_api` |
| `GET /analytics/top-players` | Потрібні `date_from` і `date_to` з часовим поясом. `server_id` необов’язковий, `top_n=5`, `min_sessions=1`. | `200`, період у UTC та рейтинг | `404` вказаний сервер | `test_analytics`, `test_postgres_consistency` |

Тести `test_validation` і `test_http_validation_contract` перевіряють відповідно схеми та HTTP-контракт без бази даних. Окремі інтеграційні тести перевіряють відкати, блокування, конкурентне підключення, каскадне видалення та узгодженість аналітичного знімка на PostgreSQL.

## Числа, текст, UUID і час

| Параметри | Діапазон або перелік |
| --- | --- |
| `server_id`, `owner_id`, `session_id`, `min_sessions` | Від `1` до `9223372036854775807` включно |
| `port` | Від `1` до `65535` включно |
| `max_players` | Від `1` до `2147483647` включно |
| `min_players` | Від `0` до `2147483647` включно |
| `page`, `logs_page` | Ціле від `1`. Сторінка за межами результату повертає `200` із порожнім переліком. Сервіс перевіряє лічильник перед передаванням OFFSET до PostgreSQL. |
| `page_size`, `logs_page_size`, `top_n` | Від `1` до `100` включно |
| `status` | `online`, `offline`, `maintenance` |
| `game_mode` | `survival`, `creative`, `adventure`, `spectator` |
| `difficulty` | `peaceful`, `easy`, `normal`, `hard` |
| `sort_by` | `id`, `host`, `port`, `status`, `max_players`, `minecraft_version` |
| `sort_order` | `asc` або `desc` |

JSON-поля з цілими значеннями приймають JSON-цілі. Числові рядки, дробові числа, `true`, `false` і `null` у цих полях дають `422`. Path і query передаються як текст, тому FastAPI приймає URL-значення, які може перетворити на ціле без втрат. Перевірялися межі `INTEGER` і `BIGINT`, а також значення, завеликі для парсера. OpenAPI публікує точну межу BIGINT для `owner_id` і `session_id` у JSON-схемах. JavaScript-клієнти мають враховувати точність цілих чисел за межами `Number.MAX_SAFE_INTEGER`.

У `settings` типові `game_mode=survival`, `difficulty=normal`, `pvp_enabled=true`, `whitelist_enabled=false`. Значення переліків чутливі до регістру. `host` нормалізує IP, а DNS-ім’я переводить у нижній регістр та IDNA, прибираючи кінцеву крапку. DNS-мітка має до 63 символів, ім’я після нормалізації — до 253. `minecraft_version`, `nickname`, `reason`, `search` і `event_type` обрізають зовнішні пробіли, вимагають непорожнього вмісту та відхиляють внутрішні C0/C1 і Unicode-роздільники рядків та абзаців. Український текст дозволений. Для PostgreSQL `TEXT` чинні схеми не вводять окремої межі довжини.

`GET /servers` підтримує `status`, `owner_id`, `minecraft_version`, `game_mode`, `difficulty`, `search` та `min_players`. Пошук за `host` нечутливий до регістру, а `%`, `_` та `/` обробляються як буквальні символи. Сортування вибирає ORM-колонку з дозволеного переліку. Значення фільтрів і параметри аналітики передаються SQLAlchemy окремо від SQL. Службові ідентифікатори для SQL походять із моделей або контрольованих фікстур.

UUID перевіряється як UUID з підтримкою різного регістру. Повторна реєстрація дає `409`, а коректний UUID відсутнього гравця в join або ban дає `404`. Дати аналітики мають ISO 8601 із часовим поясом. Межі нормалізуються до UTC, після чого початок має передувати кінцю. Інтервал залишається напіввідкритим `[date_from, date_to)`. PostgreSQL повертає `NUMERIC`, а API серіалізує `Decimal` у JSON-число зі збереженням мікросекунд.

## JSON і помилки

Маршрути з тілом приймають `application/json` та `application/*+json`. Порожнє або неправильне за структурою тіло, помилка синтаксису JSON, дубльований ключ на будь-якій глибині, `NaN` та `Infinity` дають `422`. Помилка декодування байтів або перевищення системної межі кількості цифр цілого в JSON дає `400`. Зайві поля заборонено у всіх схемах тіл, зокрема у `settings`. У запитах списку й журналу невідомі query-параметри ігноруються, а в аналітиці дають `422`.

Приклад фактичного HTTP 422 для `GET /servers?page=0`

```json
{"detail":[{"loc":["query","page"],"msg":"Input should be greater than or equal to 1","type":"greater_than_equal"}]}
```

Приклад фактичного HTTP 422 для `POST /players` з тілом `{"uuid":"invalid-validation-example","nickname":"Miner","nickname":"Builder"}`

```json
{"detail":[{"loc":["body",0],"msg":"JSON decode error","type":"json_invalid"}]}
```

Приклад фактичного HTTP 404 для `GET /servers/9223372036854775807`

```json
{"detail":"Сервер не знайдено."}
```

Помилки `422` містять `loc`, `msg`, `type` без копії вхідних значень. Для зайвих полів у `loc` повертається шлях до батьківського об’єкта. Непередбачена помилка сервісу повертає `500` із загальним повідомленням. Журнал застосунку фіксує операцію й тип винятку. `GET /health/db` повертає `503` із `{"detail":"Database unavailable"}`, коли перевірка підключення не проходить.

## Межі розгортання

Це навчальний локальний API без автентифікації. Docker публікує FastAPI лише на `127.0.0.1`. PostgreSQL доступний усередині мережі Compose, а процес застосунку працює від непривілейованого користувача. Локальні секрети задаються через `.env`, який ігнорується Git. Відкрите розгортання в інтернеті потребує окремих заходів безпеки.
