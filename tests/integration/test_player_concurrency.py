from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic

import pytest
from sqlalchemy import event, select, text

from src.models import Ban, ServerLog, Session as PlaySession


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
