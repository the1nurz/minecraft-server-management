from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import event, select, text

from src.models import Ban, Player, Server, ServerLog, Session as PlaySession


def test_register_player_and_enforce_only_uuid_uniqueness(gameplay_client, creation_sessions):
    player_uuid = uuid4()
    payload = {"uuid": str(player_uuid), "nickname": "  Redstone_1  "}
    response = gameplay_client.post("/players", json=payload)
    assert response.status_code == 201
    assert response.json() == {**payload, "nickname": "Redstone_1"}

    for nickname in ("Redstone_1", "DifferentName"):
        response = gameplay_client.post("/players", json={**payload, "nickname": nickname})
        assert response.status_code == 409
    other_uuid = uuid4()
    assert gameplay_client.post("/players", json={**payload, "uuid": str(other_uuid)}).status_code == 201

    with creation_sessions() as reader:
        assert reader.get(Player, player_uuid).nickname == reader.get(Player, other_uuid).nickname == "Redstone_1"


@pytest.mark.parametrize("changes", [{"uuid": "invalid"}, {"nickname": " \t "}, {"nickname": "bad\0name"},
                                     {"nickname": 123}, {"unknown": "extra field"}])
def test_register_rejects_invalid_player(gameplay_client, creation_sessions, changes):
    response = gameplay_client.post("/players", json={"uuid": str(uuid4()), "nickname": "Redstone_1", **changes})
    assert response.status_code == 422
    with creation_sessions() as reader:
        assert reader.scalars(select(Player)).all() == []


@pytest.mark.parametrize(("route", "field", "value"), [
    ("join", "player_uuid", "invalid"), ("join", "started_at", "2026-01-01T00:00:00Z"),
    ("leave", "session_id", 0), ("leave", "session_id", "1"), ("leave", "session_id", 2**63),
    ("bans", "reason", " \t "), ("bans", "reason", "bad\0reason"), ("bans", "reason", 123),
])
def test_gameplay_rejects_invalid_payload(gameplay_client, gameplay_records, route, field, value):
    payload = {"player_uuid": str(gameplay_records.player_uuid)}
    if route == "leave":
        payload["session_id"] = 1
    response = gameplay_client.post(f"/servers/{gameplay_records.server_id}/{route}", json={**payload, field: value})
    assert response.status_code == 422


def test_unban_validates_uuid_and_server_id(gameplay_client, gameplay_records):
    assert gameplay_client.delete(f"/servers/{gameplay_records.server_id}/bans/invalid").status_code == 422
    assert gameplay_client.delete(f"/servers/{2**63}/bans/{gameplay_records.player_uuid}").status_code == 422


@pytest.mark.parametrize(("route", "method"), [("join", "POST"), ("leave", "POST"), ("bans", "POST"), ("bans", "DELETE")])
def test_gameplay_missing_server(gameplay_client, route, method):
    player_uuid = str(uuid4())
    path = f"/servers/999999/{route}"
    payload = {"player_uuid": player_uuid}
    if route == "leave":
        payload["session_id"] = 1
    response = (gameplay_client.delete(f"{path}/{player_uuid}") if method == "DELETE" else
                gameplay_client.post(path, json=payload))
    assert response.status_code == 404
    assert response.json()["detail"] == "Сервер не знайдено."


@pytest.mark.parametrize("route", ["join", "bans"])
def test_gameplay_missing_player(gameplay_client, gameplay_records, route):
    response = gameplay_client.post(f"/servers/{gameplay_records.server_id}/{route}", json={"player_uuid": str(uuid4())})
    assert response.status_code == 404
    assert response.json()["detail"] == "Гравця не знайдено."


@pytest.mark.parametrize("status", ["offline", "maintenance"])
def test_join_requires_online_server(gameplay_client, gameplay_records, creation_sessions, status):
    with creation_sessions.begin() as db:
        db.get(Server, gameplay_records.server_id).status = status
    response = gameplay_client.post(f"/servers/{gameplay_records.server_id}/join",
                                    json={"player_uuid": str(gameplay_records.player_uuid)})
    assert response.status_code == 409
    with creation_sessions() as reader:
        assert reader.scalars(select(PlaySession)).all() == reader.scalars(select(ServerLog)).all() == []


def test_session_lifecycle_and_delayed_leave(gameplay_client, gameplay_records, creation_sessions):
    server = f"/servers/{gameplay_records.server_id}"
    player = {"player_uuid": str(gameplay_records.player_uuid)}
    assert gameplay_client.post(f"{server}/leave", json={**player, "session_id": 1}).status_code == 404

    joined = gameplay_client.post(f"{server}/join", json=player)
    assert joined.status_code == 201
    first = joined.json()
    assert first["server_id"] == gameplay_records.server_id and first["player_uuid"] == player["player_uuid"]
    assert first["ended_at"] is None and datetime.fromisoformat(first["started_at"]).tzinfo is not None

    duplicate = gameplay_client.post(f"{server}/join", json=player)
    assert duplicate.status_code == 409 and "активну сесію" in duplicate.json()["detail"]
    other = {"player_uuid": str(gameplay_records.other_player_uuid)}
    full = gameplay_client.post(f"{server}/join", json=other)
    assert full.status_code == 409 and "вільних місць" in full.json()["detail"]

    leave_payload = {**player, "session_id": first["id"]}
    assert gameplay_client.post(f"{server}/leave", json={**other, "session_id": first["id"]}).status_code == 404
    wrong_server = f"/servers/{gameplay_records.other_server_id}/leave"
    assert gameplay_client.post(wrong_server, json=leave_payload).status_code == 404
    closed = gameplay_client.post(f"{server}/leave", json=leave_payload)
    assert closed.status_code == 200
    closed_body = closed.json()
    ended_at = datetime.fromisoformat(closed_body.pop("ended_at"))
    assert closed_body == {key: value for key, value in first.items() if key != "ended_at"}
    assert ended_at >= datetime.fromisoformat(first["started_at"])
    assert gameplay_client.post(f"{server}/leave", json=leave_payload).status_code == 404

    second = gameplay_client.post(f"{server}/join", json=player)
    assert second.status_code == 201 and second.json()["id"] != first["id"]
    assert gameplay_client.post(f"{server}/leave", json=leave_payload).status_code == 404
    with creation_sessions() as reader:
        sessions = reader.scalars(select(PlaySession).order_by(PlaySession.id)).all()
        assert [(row.id, row.ended_at) for row in sessions] == [(first["id"], ended_at), (second.json()["id"], None)]
        logs = reader.scalars(select(ServerLog).order_by(ServerLog.id)).all()
        assert [row.event_type for row in logs] == ["player_connected", "player_disconnected", "player_connected"]
        for row, session_id in zip(logs, (first["id"], first["id"], second.json()["id"]), strict=True):
            assert row.server_id == gameplay_records.server_id
            assert str(gameplay_records.player_uuid) in row.message and f"сесія {session_id}." in row.message


def test_leave_preserves_interval_if_session_started_ahead_of_database_clock(
    gameplay_client, gameplay_records, creation_sessions,
):
    started_at = datetime.now(UTC) + timedelta(days=1)
    with creation_sessions.begin() as db:
        session = PlaySession(server_id=gameplay_records.server_id, player_uuid=gameplay_records.player_uuid,
                              started_at=started_at)
        db.add(session)
        db.flush()
        session_id = session.id
    response = gameplay_client.post(f"/servers/{gameplay_records.server_id}/leave",
                                    json={"player_uuid": str(gameplay_records.player_uuid), "session_id": session_id})
    assert response.status_code == 200
    assert datetime.fromisoformat(response.json()["ended_at"]) == started_at


def test_ban_lifecycle_and_server_scope(gameplay_client, gameplay_records, creation_sessions):
    server_id = gameplay_records.server_id
    other_server = f"/servers/{gameplay_records.other_server_id}"
    server = f"/servers/{server_id}"
    player = {"player_uuid": str(gameplay_records.player_uuid)}
    ban_path = f"{server}/bans/{player['player_uuid']}"
    assert gameplay_client.delete(ban_path).status_code == 404

    opened = gameplay_client.post(f"{server}/join", json=player)
    assert opened.status_code == 201
    response = gameplay_client.post(f"{server}/bans", json={**player, "reason": "  Спам у чаті  "})
    assert response.status_code == 201
    ban = response.json()
    assert ban == {**player, "server_id": server_id, "banned_at": ban["banned_at"], "reason": "Спам у чаті"}
    assert datetime.fromisoformat(ban["banned_at"]).tzinfo is not None
    assert gameplay_client.post(f"{server}/bans", json={**player, "reason": "Інша причина"}).status_code == 409
    with creation_sessions() as reader:
        assert reader.get(PlaySession, opened.json()["id"]).ended_at is None
        assert reader.get(Ban, (server_id, gameplay_records.player_uuid)).reason == "Спам у чаті"

    assert gameplay_client.post(f"{other_server}/join", json=player).status_code == 201
    assert gameplay_client.post(f"{server}/leave", json={**player, "session_id": opened.json()["id"]}).status_code == 200
    blocked = gameplay_client.post(f"{server}/join", json=player)
    assert blocked.status_code == 409 and "заблоковано" in blocked.json()["detail"]
    other_ban = gameplay_client.post(f"{other_server}/bans", json=player)
    assert other_ban.status_code == 201 and other_ban.json()["reason"] is None

    unbanned = gameplay_client.delete(ban_path)
    assert unbanned.status_code == 204 and unbanned.content == b""
    assert gameplay_client.delete(ban_path).status_code == 404
    with creation_sessions() as reader:
        assert reader.get(Ban, (server_id, gameplay_records.player_uuid)) is None
        assert reader.get(Ban, (gameplay_records.other_server_id, gameplay_records.player_uuid)) is not None
        assert len(reader.scalars(select(PlaySession).where(PlaySession.server_id == server_id)).all()) == 1
    assert gameplay_client.post(f"{server}/join", json=player).status_code == 201
    history = gameplay_client.get(server, params={"event_type": "player_banned"}).json()["logs"]
    assert history["total"] == 1 and "Спам у чаті" in history["items"][0]["message"]
    history = gameplay_client.get(server, params={"event_type": "player_unbanned"}).json()["logs"]
    assert history["total"] == 1 and player["player_uuid"] in history["items"][0]["message"]


@pytest.mark.parametrize("operation", ["join", "leave", "ban", "unban"])
def test_log_constraint_rolls_back_entire_operation(gameplay_client, gameplay_records, creation_sessions, operation):
    server = f"/servers/{gameplay_records.server_id}"
    player = {"player_uuid": str(gameplay_records.player_uuid)}
    paths = {"join": "join", "leave": "leave", "ban": "bans", "unban": f"bans/{player['player_uuid']}"}
    if operation == "leave":
        created = gameplay_client.post(f"{server}/join", json=player)
        assert created.status_code == 201
        player["session_id"] = created.json()["id"]
    if operation == "unban":
        assert gameplay_client.post(f"{server}/bans", json=player).status_code == 201

    def write():
        path = f"{server}/{paths[operation]}"
        return gameplay_client.delete(path) if operation == "unban" else gameplay_client.post(path, json=player)

    def snapshot():
        with creation_sessions() as reader:
            tables = (PlaySession.__table__, Ban.__table__, ServerLog.__table__)
            return [reader.execute(select(table).order_by(*table.primary_key.columns)).all() for table in tables]

    engine = creation_sessions.kw["bind"]
    with engine.begin() as db:
        db.execute(text("ALTER TABLE server_logs ADD CONSTRAINT test_reject_new_log CHECK (false) NOT VALID"))
    before = snapshot()
    violations = []

    def record_error(context):
        error = context.original_exception
        violations.append((error.sqlstate, error.diag.constraint_name))

    event.listen(engine, "handle_error", record_error)
    try:
        response = write()
    finally:
        event.remove(engine, "handle_error", record_error)
    assert violations == [("23514", "test_reject_new_log")]
    assert response.status_code == 500 and response.json() == {"detail": "Внутрішня помилка сервера."}
    assert snapshot() == before

    with engine.begin() as db:
        db.execute(text("ALTER TABLE server_logs DROP CONSTRAINT test_reject_new_log"))
    assert write().status_code == {"join": 201, "leave": 200, "ban": 201, "unban": 204}[operation]
