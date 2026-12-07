from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from src.schemas.analytics import TopPlayersQuery


TOP_PLAYERS_SQL = """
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
ORDER BY server_id ASC, rank ASC
"""


def read_top_players(db: Session, query: TopPlayersQuery) -> Sequence[RowMapping]:
    return db.execute(text(TOP_PLAYERS_SQL), query.model_dump()).mappings().all()
