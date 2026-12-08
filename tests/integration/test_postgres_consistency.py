import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, event, select

from src.models import Ban, Player, Server, ServerLog, Session


@pytest.mark.parametrize(("endpoint", "record", "constraint"), [
    ("join", Session, "sessions_player_uuid_fkey"),
    ("bans", Ban, "bans_player_uuid_fkey"),
])
def test_player_removed_before_write_maps_real_foreign_key_error(
    gameplay_client, gameplay_records, creation_sessions, endpoint, record, constraint,
):
    engine = creation_sessions.kw["bind"]
    player_uuid = gameplay_records.player_uuid
    server_id = gameplay_records.server_id
    database_errors = []

    def remove_player_before_insert(_connection, _cursor, statement, _params, _context, _many):
        if statement.lstrip().startswith(f"INSERT INTO {record.__tablename__} "):
            with engine.begin() as writer:
                writer.exec_driver_sql("SET LOCAL lock_timeout = '4s'")
                result = writer.execute(delete(Player).where(Player.uuid == player_uuid))
                assert result.rowcount == 1

    def capture_db_error(context):
        error = context.original_exception
        database_errors.append((error.sqlstate, error.diag.constraint_name))

    event.listen(engine, "before_cursor_execute", remove_player_before_insert)
    event.listen(engine, "handle_error", capture_db_error)
    try:
        response = gameplay_client.post(f"/servers/{server_id}/{endpoint}", json={"player_uuid": str(player_uuid)})
    finally:
        event.remove(engine, "before_cursor_execute", remove_player_before_insert)
        event.remove(engine, "handle_error", capture_db_error)

    assert database_errors == [("23503", constraint)]
    assert response.status_code == 404
    assert response.json() == {"detail": "Гравця не знайдено."}
    with creation_sessions() as db:
        assert db.get(Player, player_uuid) is None
        assert db.get(Server, server_id).status == "online"
        assert db.scalar(select(record).where(record.server_id == server_id)) is None
        assert db.scalar(select(ServerLog).where(ServerLog.server_id == server_id)) is None


def test_report_sees_committed_server_until_concurrent_cascade_delete_commits(
    gameplay_client, gameplay_records, creation_sessions,
):
    start = datetime(2026, 11, 1, tzinfo=UTC)
    end = start + timedelta(seconds=5, microseconds=1)
    server_id = gameplay_records.server_id
    player_uuid = gameplay_records.player_uuid
    with creation_sessions.begin() as db:
        db.add(Session(server_id=server_id, player_uuid=player_uuid, started_at=start, ended_at=end))

    engine = creation_sessions.kw["bind"]
    params = {"server_id": server_id, "date_from": start.isoformat(), "date_to": end.isoformat()}

    def bound_query_time(connection, _cursor, statement, _params, _context, _many):
        if statement.lstrip().startswith("WITH clipped"):
            connection.exec_driver_sql("SET LOCAL statement_timeout = '4s'")

    event.listen(engine, "before_cursor_execute", bound_query_time)
    try:
        with engine.begin() as writer:
            result = writer.execute(delete(Server).where(Server.id == server_id))
            assert result.rowcount == 1

            before_commit = gameplay_client.get("/analytics/top-players", params=params)
            assert before_commit.status_code == 200
            records = json.loads(before_commit.content, parse_float=Decimal)["items"]
            assert [(item["server_id"], item["player_uuid"], item["total_playtime_seconds"]) for item in records] == [
                (server_id, str(player_uuid), Decimal("5.000001"))
            ]

        after_commit = gameplay_client.get("/analytics/top-players", params=params)
        assert after_commit.status_code == 404
        assert after_commit.json() == {"detail": "Сервер не знайдено."}
    finally:
        event.remove(engine, "before_cursor_execute", bound_query_time)
