from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic

import pytest
from sqlalchemy import event, select, text

from src.models import Ban, Server, ServerLog, ServerSettings, Session as PlaySession


@pytest.fixture
def observer(creation_sessions):
    with creation_sessions() as reader:
        reader.connection()
        yield reader


def race_server_writes(observer, first_request, second_request):
    engine = observer.get_bind()
    observer_pid = observer.scalar(text("SELECT pg_backend_pid()"))
    first_has_lock = Event()
    second_is_querying = Event()
    release_first = Event()
    pids = []

    def before_lock(connection, _cursor, statement, _params, _context, _many):
        if statement.endswith("FOR UPDATE"):
            connection.exec_driver_sql("SET LOCAL statement_timeout = '12s'")
            pids.append(connection.connection.driver_connection.info.backend_pid)
            if len(pids) == 2:
                second_is_querying.set()

    def after_lock(connection, _cursor, statement, _params, _context, _many):
        if statement.endswith("FOR UPDATE") and connection.connection.driver_connection.info.backend_pid == pids[0]:
            first_has_lock.set()
            assert release_first.wait(timeout=10), "The test did not release the first request"

    event.listen(engine, "before_cursor_execute", before_lock)
    event.listen(engine, "after_cursor_execute", after_lock)
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(first_request)
            try:
                assert first_has_lock.wait(timeout=5), "The first request did not lock the server"
                second = executor.submit(second_request)
                assert second_is_querying.wait(timeout=5), "The second request did not attempt to lock the server"
                assert len({*pids, observer_pid}) == 3
                deadline = monotonic() + 5
                while pids[0] not in observer.scalar(text("SELECT pg_blocking_pids(:pid)"), {"pid": pids[1]}):
                    assert monotonic() < deadline, "PostgreSQL did not block the second request"
                    release_first.wait(0.02)
                assert not second.done()
            finally:
                release_first.set()
            return first.result(timeout=10), second.result(timeout=10)
    finally:
        event.remove(engine, "before_cursor_execute", before_lock)
        event.remove(engine, "after_cursor_execute", after_lock)


@pytest.mark.parametrize("same_player", [False, True], ids=["last_place", "duplicate_join"])
def test_concurrent_joins(gameplay_client, gameplay_records, observer, same_player):
    server = f"/servers/{gameplay_records.server_id}"
    first_player = gameplay_records.player_uuid
    second_player = first_player if same_player else gameplay_records.other_player_uuid
    first, second = race_server_writes(
        observer,
        lambda: gameplay_client.post(f"{server}/join", json={"player_uuid": str(first_player)}),
        lambda: gameplay_client.post(f"{server}/join", json={"player_uuid": str(second_player)}),
    )
    assert (first.status_code, second.status_code) == (201, 409)
    assert ("активну сесію" if same_player else "вільних місць") in second.json()["detail"]
    sessions = observer.scalars(select(PlaySession)).all()
    assert [(row.id, row.player_uuid, row.ended_at) for row in sessions] == [(first.json()["id"], first_player, None)]
    assert observer.scalars(select(ServerLog.event_type)).all() == ["player_connected"]


def test_concurrent_bans(gameplay_client, gameplay_records, observer):
    server = f"/servers/{gameplay_records.server_id}"
    player = {"player_uuid": str(gameplay_records.player_uuid)}
    first, second = race_server_writes(
        observer,
        lambda: gameplay_client.post(f"{server}/bans", json={**player, "reason": "Перша причина"}),
        lambda: gameplay_client.post(f"{server}/bans", json={**player, "reason": "Друга причина"}),
    )
    assert (first.status_code, second.status_code) == (201, 409)
    bans = observer.scalars(select(Ban)).all()
    assert [(row.server_id, row.player_uuid, row.reason) for row in bans] == [
        (gameplay_records.server_id, gameplay_records.player_uuid, "Перша причина"),
    ]
    assert observer.scalars(select(ServerLog.event_type)).all() == ["player_banned"]


@pytest.mark.parametrize("ban_first", [True, False], ids=["ban_then_join", "join_then_ban"])
def test_concurrent_join_and_ban(gameplay_client, gameplay_records, observer, ban_first):
    server = f"/servers/{gameplay_records.server_id}"
    body = {"player_uuid": str(gameplay_records.player_uuid)}

    def join():
        return gameplay_client.post(f"{server}/join", json=body)

    def ban():
        return gameplay_client.post(f"{server}/bans", json=body)

    first, second = race_server_writes(observer, ban if ban_first else join, join if ban_first else ban)
    assert first.status_code == 201
    assert second.status_code == (409 if ban_first else 201)
    assert observer.get(Ban, (gameplay_records.server_id, gameplay_records.player_uuid)) is not None
    sessions = observer.scalars(select(PlaySession)).all()
    logs = observer.scalars(select(ServerLog.event_type).order_by(ServerLog.id)).all()
    if ban_first:
        assert "заблоковано" in second.json()["detail"]
        assert sessions == [] and logs == ["player_banned"]
    else:
        assert [(row.id, row.player_uuid, row.ended_at) for row in sessions] == [
            (first.json()["id"], gameplay_records.player_uuid, None),
        ]
        assert logs == ["player_connected", "player_banned"]
        assert join().status_code == 409


@pytest.mark.parametrize("second_status", ["maintenance", "offline"], ids=["different_statuses", "same_status"])
def test_concurrent_status_changes(gameplay_client, gameplay_records, observer, second_status):
    server_id = gameplay_records.server_id
    server = f"/servers/{server_id}"
    joined = gameplay_client.post(f"{server}/join", json={"player_uuid": str(gameplay_records.player_uuid)})
    assert joined.status_code == 201

    first, second = race_server_writes(
        observer,
        lambda: gameplay_client.patch(f"{server}/status", json={"status": "offline"}),
        lambda: gameplay_client.patch(f"{server}/status", json={"status": second_status}),
    )
    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json() == {"server_id": server_id, "previous_status": "online", "status": "offline", "closed_sessions": 1}
    assert second.json() == {
        "server_id": server_id, "previous_status": "offline", "status": second_status, "closed_sessions": 0,
    }
    assert observer.get(Server, server_id).status == second_status
    session = observer.scalars(select(PlaySession)).one()
    assert session.id == joined.json()["id"] and session.ended_at >= session.started_at
    messages = observer.scalars(select(ServerLog.message).where(ServerLog.event_type == "status_changed")
                                .order_by(ServerLog.id)).all()
    assert messages[0] == "Статус змінено з online на offline. Завершено сесій: 1."
    expected = [] if second_status == "offline" else ["Статус змінено з offline на maintenance. Завершено сесій: 0."]
    assert messages[1:] == expected


@pytest.mark.parametrize("target", ["offline", "maintenance"])
@pytest.mark.parametrize("join_first", [True, False], ids=["join_first", "status_first"])
def test_concurrent_status_change_and_join(gameplay_client, gameplay_records, observer, target, join_first):
    server_id = gameplay_records.server_id
    server = f"/servers/{server_id}"

    def join():
        return gameplay_client.post(f"{server}/join", json={"player_uuid": str(gameplay_records.player_uuid)})

    def stop():
        return gameplay_client.patch(f"{server}/status", json={"status": target})

    if join_first:
        joined, stopped = race_server_writes(observer, join, stop)
    else:
        stopped, joined = race_server_writes(observer, stop, join)

    assert stopped.status_code == 200
    assert stopped.json() == {
        "server_id": server_id, "previous_status": "online", "status": target, "closed_sessions": int(join_first),
    }
    assert observer.get(Server, server_id).status == target
    sessions = observer.scalars(select(PlaySession)).all()
    logs = observer.scalars(select(ServerLog.event_type).order_by(ServerLog.id)).all()
    if join_first:
        assert joined.status_code == 201
        assert len(sessions) == 1 and sessions[0].id == joined.json()["id"]
        assert sessions[0].ended_at >= sessions[0].started_at
        assert logs == ["player_connected", "status_changed"]
    else:
        assert joined.status_code == 409 and joined.json()["detail"] == "Сервер не приймає підключення."
        assert sessions == [] and logs == ["status_changed"]


@pytest.mark.parametrize("leave_first", [True, False], ids=["leave_first", "status_first"])
def test_concurrent_status_change_and_leave(gameplay_client, gameplay_records, observer, leave_first):
    server = f"/servers/{gameplay_records.server_id}"
    player = {"player_uuid": str(gameplay_records.player_uuid)}
    response = gameplay_client.post(f"{server}/join", json=player)
    assert response.status_code == 201
    session_id = response.json()["id"]

    def leave():
        return gameplay_client.post(f"{server}/leave", json={**player, "session_id": session_id})

    def stop():
        return gameplay_client.patch(f"{server}/status", json={"status": "offline"})

    if leave_first:
        left, stopped = race_server_writes(observer, leave, stop)
    else:
        stopped, left = race_server_writes(observer, stop, leave)

    assert stopped.status_code == 200 and stopped.json()["closed_sessions"] == int(not leave_first)
    assert observer.get(Server, gameplay_records.server_id).status == "offline"
    session = observer.scalars(select(PlaySession)).one()
    assert session.id == session_id and session.ended_at >= session.started_at
    logs = observer.scalars(select(ServerLog.event_type).order_by(ServerLog.id)).all()
    if leave_first:
        assert left.status_code == 200
        assert logs == ["player_connected", "player_disconnected", "status_changed"]
    else:
        assert left.status_code == 404 and left.json()["detail"] == "Активну сесію не знайдено."
        assert logs == ["player_connected", "status_changed"]


@pytest.fixture
def deletion_server(gameplay_client, gameplay_records):
    owner_id = gameplay_client.get(f"/servers/{gameplay_records.server_id}").json()["owner_id"]
    created = gameplay_client.post("/servers", json={
        "owner_id": owner_id, "host": "race-delete.example.test", "minecraft_version": "1.21.4", "max_players": 2,
    })
    assert created.status_code == 201
    return created.json()["id"]


def assert_server_cascaded(observer, server_id):
    assert observer.get(Server, server_id) is None
    for model in (ServerSettings, PlaySession, Ban, ServerLog):
        assert observer.scalars(select(model).where(model.server_id == server_id)).all() == []


def test_concurrent_server_deletion_twice(gameplay_client, deletion_server, observer):
    path = f"/servers/{deletion_server}"
    first, second = race_server_writes(
        observer, lambda: gameplay_client.delete(path), lambda: gameplay_client.delete(path),
    )
    assert (first.status_code, second.status_code) == (204, 404)
    assert_server_cascaded(observer, deletion_server)


@pytest.mark.parametrize("delete_first", [True, False], ids=["delete_first", "online_patch_first"])
def test_concurrent_server_deletion_and_start(gameplay_client, deletion_server, observer, delete_first):
    path = f"/servers/{deletion_server}"

    def delete():
        return gameplay_client.delete(path)

    def start():
        return gameplay_client.patch(f"{path}/status", json={"status": "online"})

    if delete_first:
        deleted, started = race_server_writes(observer, delete, start)
        assert (deleted.status_code, started.status_code) == (204, 404)
        assert_server_cascaded(observer, deletion_server)
    else:
        started, deleted = race_server_writes(observer, start, delete)
        assert (started.status_code, deleted.status_code) == (200, 409)
        assert observer.get(Server, deletion_server).status == "online"
        assert observer.get(ServerSettings, deletion_server) is not None
        events = select(ServerLog.event_type).where(ServerLog.server_id == deletion_server).order_by(ServerLog.id)
        assert observer.scalars(events).all() == ["server_created", "status_changed"]


def test_concurrent_server_deletion_after_stop(gameplay_client, gameplay_records, deletion_server, observer):
    path = f"/servers/{deletion_server}"
    assert gameplay_client.patch(f"{path}/status", json={"status": "online"}).status_code == 200
    joined = gameplay_client.post(f"{path}/join", json={"player_uuid": str(gameplay_records.player_uuid)})
    assert joined.status_code == 201
    stopped, deleted = race_server_writes(
        observer,
        lambda: gameplay_client.patch(f"{path}/status", json={"status": "offline"}),
        lambda: gameplay_client.delete(path),
    )
    assert (stopped.status_code, deleted.status_code) == (200, 204)
    assert stopped.json()["closed_sessions"] == 1
    assert_server_cascaded(observer, deletion_server)


def test_concurrent_server_deletion_before_join(gameplay_client, gameplay_records, deletion_server, observer):
    path = f"/servers/{deletion_server}"
    deleted, joined = race_server_writes(
        observer,
        lambda: gameplay_client.delete(path),
        lambda: gameplay_client.post(f"{path}/join", json={"player_uuid": str(gameplay_records.player_uuid)}),
    )
    assert (deleted.status_code, joined.status_code) == (204, 404)
    assert_server_cascaded(observer, deletion_server)


@pytest.mark.parametrize("remove_ban", [False, True], ids=["ban", "unban"])
@pytest.mark.parametrize("delete_first", [True, False], ids=["delete_first", "moderation_first"])
def test_concurrent_server_deletion_and_ban_change(
    gameplay_client, gameplay_records, deletion_server, observer, remove_ban, delete_first,
):
    path = f"/servers/{deletion_server}"
    player = {"player_uuid": str(gameplay_records.player_uuid)}
    if remove_ban:
        assert gameplay_client.post(f"{path}/bans", json=player).status_code == 201

    def delete():
        return gameplay_client.delete(path)

    def moderate():
        if remove_ban:
            return gameplay_client.delete(f"{path}/bans/{player['player_uuid']}")
        return gameplay_client.post(f"{path}/bans", json=player)

    if delete_first:
        deleted, moderated = race_server_writes(observer, delete, moderate)
        assert moderated.status_code == 404 and moderated.json() == {"detail": "Сервер не знайдено."}
    else:
        moderated, deleted = race_server_writes(observer, moderate, delete)
        assert moderated.status_code == (204 if remove_ban else 201)
    assert deleted.status_code == 204
    assert_server_cascaded(observer, deletion_server)
