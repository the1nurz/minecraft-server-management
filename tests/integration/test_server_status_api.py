from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select, text

from src.models import Ban, Server, ServerLog, ServerSettings, Session as PlaySession


@pytest.mark.parametrize(("previous", "target"), [
    ("offline", "online"), ("online", "offline"), ("online", "maintenance"),
    ("maintenance", "online"), ("offline", "maintenance"), ("maintenance", "offline"),
])
def test_status_transitions(gameplay_client, gameplay_records, creation_sessions, previous, target):
    server_id = gameplay_records.server_id
    with creation_sessions.begin() as db:
        db.get(Server, server_id).status = previous

    response = gameplay_client.patch(f"/servers/{server_id}/status", json={"status": target})
    assert response.status_code == 200
    assert response.json() == {
        "server_id": server_id, "previous_status": previous, "status": target, "closed_sessions": 0,
    }
    with creation_sessions() as reader:
        assert reader.get(Server, server_id).status == target
        log = reader.scalars(select(ServerLog)).one()
        assert log.server_id == server_id and log.event_type == "status_changed"
        assert log.message == f"Статус змінено з {previous} на {target}. Завершено сесій: 0."
    detail = gameplay_client.get(f"/servers/{server_id}", params={"event_type": "status_changed"}).json()
    assert detail["status"] == target and detail["logs"]["total"] == 1


@pytest.mark.parametrize("status", ["online", "offline", "maintenance"])
def test_same_status_skips_all_writes(gameplay_client, gameplay_records, creation_sessions, status):
    server_id = gameplay_records.server_id
    path = f"/servers/{server_id}/status"
    if status != "online":
        assert gameplay_client.patch(path, json={"status": status}).status_code == 200
    engine = creation_sessions.kw["bind"]
    statements = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = gameplay_client.patch(path, json={"status": status})
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert response.status_code == 200
    assert response.json() == {
        "server_id": server_id, "previous_status": status, "status": status, "closed_sessions": 0,
    }
    assert len(statements) == 1 and statements[0].rstrip().endswith("FOR UPDATE")
    with creation_sessions() as reader:
        expected_events = [] if status == "online" else ["status_changed"]
        assert reader.scalars(select(ServerLog.event_type)).all() == expected_events


@pytest.mark.parametrize("payload", [
    {}, {"status": "paused"}, {"status": "OFFLINE"}, {"status": " offline "}, {"status": None}, {"status": 3},
    {"status": "offline", "closed_sessions": 4},
])
def test_invalid_status_payload(gameplay_client, gameplay_records, payload):
    response = gameplay_client.patch(f"/servers/{gameplay_records.server_id}/status", json=payload)
    assert response.status_code == 422


@pytest.mark.parametrize("server_id", ["zero", "0", "-1", str(2**63)])
def test_invalid_server_id(gameplay_client, server_id):
    assert gameplay_client.patch(f"/servers/{server_id}/status", json={"status": "offline"}).status_code == 422


def test_status_missing_server(gameplay_client, creation_sessions):
    response = gameplay_client.patch("/servers/999999/status", json={"status": "offline"})
    assert response.status_code == 404 and response.json() == {"detail": "Сервер не знайдено."}
    with creation_sessions() as reader:
        assert reader.scalars(select(ServerLog)).all() == []


@pytest.mark.parametrize("target", ["offline", "maintenance"])
@pytest.mark.parametrize("active_count", [0, 1, 2])
def test_stop_closes_only_target_active_sessions_in_one_update(
    gameplay_client, gameplay_records, creation_sessions, target, active_count,
):
    server_id = gameplay_records.server_id
    other_server_id = gameplay_records.other_server_id
    player_ids = (gameplay_records.player_uuid, gameplay_records.other_player_uuid)
    started_at = datetime(2026, 1, 1, tzinfo=UTC)
    historical_end = started_at + timedelta(hours=1)
    with creation_sessions.begin() as db:
        db.get(Server, server_id).max_players = 2
        active = [PlaySession(server_id=server_id, player_uuid=key, started_at=started_at)
                  for key in player_ids[:active_count]]
        finished = PlaySession(server_id=server_id, player_uuid=player_ids[0], started_at=started_at,
                               ended_at=historical_end)
        other = PlaySession(server_id=other_server_id, player_uuid=player_ids[0], started_at=started_at)
        db.add_all([*active, finished, other, ServerSettings(server_id=server_id, pvp_enabled=False),
                    Ban(server_id=server_id, player_uuid=player_ids[0], reason="Existing ban")])
        db.flush()
        active_ids = [row.id for row in active]
        finished_id, other_id = finished.id, other.id
        settings_before = db.execute(select(ServerSettings.__table__)).one()
        ban_before = db.execute(select(Ban.__table__)).one()

    engine = creation_sessions.kw["bind"]
    session_updates = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        if "UPDATE sessions SET" in statement:
            session_updates.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = gameplay_client.patch(f"/servers/{server_id}/status", json={"status": target})
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == 200 and response.json()["closed_sessions"] == active_count
    assert len(session_updates) == 1
    assert "sessions.server_id" in session_updates[0] and "sessions.ended_at IS NULL" in session_updates[0]

    with creation_sessions() as reader:
        assert reader.get(Server, server_id).status == target
        assert reader.get(Server, other_server_id).status == "online"
        assert reader.get(PlaySession, other_id).ended_at is None
        assert reader.get(PlaySession, finished_id).ended_at == historical_end
        ended_at = {reader.get(PlaySession, session_id).ended_at for session_id in active_ids}
        if active_count:
            assert len(ended_at) == 1
            assert next(iter(ended_at)) >= started_at
        assert reader.execute(select(ServerSettings.__table__)).one() == settings_before
        assert reader.execute(select(Ban.__table__)).one() == ban_before
        log = reader.scalars(select(ServerLog)).one()
        assert log.event_type == "status_changed" and f"Завершено сесій: {active_count}." in log.message


def test_stop_clamps_end_time_to_start_after_clock_correction(gameplay_client, gameplay_records, creation_sessions):
    server_id = gameplay_records.server_id
    started_at = datetime.now(UTC) + timedelta(days=1)
    with creation_sessions.begin() as db:
        session = PlaySession(server_id=server_id, player_uuid=gameplay_records.player_uuid, started_at=started_at)
        db.add(session)
        db.flush()
        session_id = session.id
    response = gameplay_client.patch(f"/servers/{server_id}/status", json={"status": "offline"})
    assert response.status_code == 200 and response.json()["closed_sessions"] == 1
    with creation_sessions() as reader:
        assert reader.get(PlaySession, session_id).ended_at == started_at


def test_restart_allows_new_join_and_keeps_old_sessions_closed(gameplay_client, gameplay_records, creation_sessions):
    server = f"/servers/{gameplay_records.server_id}"
    player = {"player_uuid": str(gameplay_records.player_uuid)}
    opened = gameplay_client.post(f"{server}/join", json=player)
    assert opened.status_code == 201
    stopped = gameplay_client.patch(f"{server}/status", json={"status": "offline"})
    assert stopped.status_code == 200 and stopped.json()["closed_sessions"] == 1
    assert gameplay_client.post(f"{server}/join", json=player).status_code == 409
    restarted = gameplay_client.patch(f"{server}/status", json={"status": "online"})
    assert restarted.status_code == 200 and restarted.json()["closed_sessions"] == 0
    rejoined = gameplay_client.post(f"{server}/join", json=player)
    assert rejoined.status_code == 201 and rejoined.json()["id"] != opened.json()["id"]
    with creation_sessions() as reader:
        assert reader.get(PlaySession, opened.json()["id"]).ended_at is not None
        assert reader.get(PlaySession, rejoined.json()["id"]).ended_at is None


def test_status_log_check_failure_rolls_back_server_and_sessions(gameplay_client, gameplay_records, creation_sessions):
    server_id = gameplay_records.server_id
    with creation_sessions.begin() as db:
        db.get(Server, server_id).max_players = 2
    for player_uuid in (gameplay_records.player_uuid, gameplay_records.other_player_uuid):
        assert gameplay_client.post(f"/servers/{server_id}/join", json={"player_uuid": str(player_uuid)}).status_code == 201
    engine = creation_sessions.kw["bind"]

    def snapshot():
        with engine.connect() as reader:
            tables = (Server.__table__, PlaySession.__table__, ServerLog.__table__)
            return [reader.execute(select(table).order_by(table.c.id)).all() for table in tables]

    before = snapshot()
    with engine.begin() as db:
        db.execute(text("ALTER TABLE server_logs ADD CONSTRAINT test_reject_status_log CHECK (event_type <> 'status_changed')"))
    violations = []

    def record_error(context):
        error = context.original_exception
        violations.append((error.sqlstate, error.diag.constraint_name))

    event.listen(engine, "handle_error", record_error)
    try:
        response = gameplay_client.patch(f"/servers/{server_id}/status", json={"status": "offline"})
    finally:
        event.remove(engine, "handle_error", record_error)
    assert violations == [("23514", "test_reject_status_log")]
    assert response.status_code == 500 and response.json() == {"detail": "Внутрішня помилка сервера."}
    assert snapshot() == before

    with engine.begin() as db:
        db.execute(text("ALTER TABLE server_logs DROP CONSTRAINT test_reject_status_log"))
    retry = gameplay_client.patch(f"/servers/{server_id}/status", json={"status": "offline"})
    assert retry.status_code == 200 and retry.json()["closed_sessions"] == 2
