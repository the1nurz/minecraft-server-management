from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError

from src.models import Server, ServerLog, ServerSettings, User
from src.repositories import ServerLogRepository, ServerRepository, ServerSettingsRepository, UserRepository
from src.schemas.server import ServerCreate
from src.services.server_service import OwnerNotFoundError, ServerAddressConflictError, create_server


def payload(owner_id, host="service.example.test"):
    return ServerCreate(owner_id=owner_id, host=host, minecraft_version="1.21.4", max_players=24)


def assert_no_creation(sessions):
    with sessions() as reader:
        for model in (Server, ServerSettings, ServerLog):
            assert reader.scalars(select(model)).all() == []


def test_server_creation_commits_all_records_and_returns_detached_response(creation_sessions, committed_owner_id):
    with creation_sessions() as db:
        result = create_server(db, payload(committed_owner_id, "  PLAY.Example.TEST.  "))
        assert not db.in_transaction()

    assert result.model_dump(mode="json")["host"] == "play.example.test"
    assert (result.owner_id, result.port, result.minecraft_version, result.max_players, result.status) == (
        committed_owner_id, 25565, "1.21.4", 24, "offline"
    )
    assert result.settings.model_dump() == {
        "server_id": result.id, "game_mode": "survival", "difficulty": "normal",
        "pvp_enabled": True, "whitelist_enabled": False,
    }
    assert result.creation_event.event_type == "server_created"
    assert result.creation_event.occurred_at.utcoffset() is not None
    with creation_sessions() as reader:
        row = reader.get(Server, result.id)
        assert row.owner.id == committed_owner_id
        assert row.settings.server_id == result.id
        assert len(row.logs) == 1
        log = row.logs[0]
        assert (log.server_id, log.id, log.event_type, log.occurred_at, log.message) == (
            result.id, result.creation_event.id, "server_created", result.creation_event.occurred_at,
            result.creation_event.message,
        )


def test_missing_owner_rolls_back(creation_sessions):
    with creation_sessions() as db:
        with pytest.raises(OwnerNotFoundError):
            create_server(db, payload(999))
        assert not db.in_transaction()
    assert_no_creation(creation_sessions)


def test_duplicate_normalized_address_is_rejected(creation_sessions, committed_owner_id):
    with creation_sessions() as db:
        result = create_server(db, payload(committed_owner_id, "[2001:0db8:0:0::1]"))
        assert result.host == "2001:db8::1"
        with pytest.raises(ServerAddressConflictError):
            create_server(db, payload(committed_owner_id, "2001:db8::1"))

    with creation_sessions() as reader:
        assert reader.scalars(select(Server.id)).all() == [result.id]
        assert reader.scalars(select(ServerSettings.server_id)).all() == [result.id]
        assert reader.scalars(select(ServerLog.server_id)).all() == [result.id]


@pytest.mark.parametrize("part", ["settings", "log"])
def test_real_constraint_failure_rolls_back_and_allows_retry(creation_sessions, committed_owner_id, monkeypatch, part):
    repo_class = ServerSettingsRepository if part == "settings" else ServerLogRepository
    expected_constraint = "ck_server_settings_game_mode" if part == "settings" else "ck_server_logs_message"
    original_add = repo_class.add

    def reject_record(repository, record):
        assert repository.db.get(Server, record.server_id) is not None
        if part == "settings":
            record.game_mode = "invalid"
        else:
            assert repository.db.get(ServerSettings, record.server_id) is not None
            record.message = ""
        return original_add(repository, record)

    with creation_sessions() as db:
        with monkeypatch.context() as patch:
            patch.setattr(repo_class, "add", reject_record)
            with pytest.raises(IntegrityError) as failure:
                create_server(db, payload(committed_owner_id))
            assert failure.value.orig.sqlstate == "23514"
            assert failure.value.orig.diag.constraint_name == expected_constraint

        assert not db.in_transaction()
        assert_no_creation(creation_sessions)
        result = create_server(db, payload(committed_owner_id))
    with creation_sessions() as reader:
        assert reader.get(Server, result.id).logs[0].id == result.creation_event.id


def test_exception_at_commit_does_not_publish_a_response(creation_sessions, committed_owner_id):
    def reject_commit(db):
        assert db.scalar(select(Server.id)) is not None
        assert db.scalar(select(ServerSettings.server_id)) is not None
        assert db.scalar(select(ServerLog.id)) is not None
        raise RuntimeError("controlled commit failure")

    with creation_sessions() as db:
        event.listen(db, "before_commit", reject_commit, once=True)
        with pytest.raises(RuntimeError, match="controlled commit failure"):
            create_server(db, payload(committed_owner_id))
    assert_no_creation(creation_sessions)


def test_concurrent_creations_resolve_the_actual_unique_violation(creation_sessions, committed_owner_id, monkeypatch):
    gate = Barrier(2, timeout=10)
    find = ServerRepository.get_by_address

    def both_see_free_address(repo, host, port):
        result = find(repo, host, port)
        assert result is None
        gate.wait()
        return result

    monkeypatch.setattr(ServerRepository, "get_by_address", both_see_free_address)

    def register():
        with creation_sessions() as db:
            try:
                return create_server(db, payload(committed_owner_id)).id
            except ServerAddressConflictError as error:
                assert error.__cause__.orig.sqlstate == "23505"
                assert error.__cause__.orig.diag.constraint_name == "uq_servers_host_port"
                assert not db.in_transaction()
                return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        jobs = [executor.submit(register) for _ in range(2)]
        results = [job.result(timeout=15) for job in jobs]
    assert results.count(None) == 1
    created_id = next(result for result in results if result is not None)
    with creation_sessions() as reader:
        assert reader.scalars(select(Server.id)).all() == [created_id]
        assert reader.scalars(select(ServerSettings.server_id)).all() == [created_id]
        assert reader.scalars(select(ServerLog.server_id)).all() == [created_id]


def test_owner_deleted_after_lookup_is_reported_as_missing(creation_sessions, committed_owner_id, monkeypatch):
    find = UserRepository.get

    def delete_before_insert(repo, key):
        found = find(repo, key)
        assert found is not None
        with creation_sessions.begin() as writer:
            writer.delete(writer.get(User, key))
        return found

    monkeypatch.setattr(UserRepository, "get", delete_before_insert)
    with creation_sessions() as db:
        with pytest.raises(OwnerNotFoundError) as error:
            create_server(db, payload(committed_owner_id))
        assert error.value.__cause__.orig.sqlstate == "23503"
        assert error.value.__cause__.orig.diag.constraint_name == "servers_owner_id_fkey"
        assert not db.in_transaction()
    assert_no_creation(creation_sessions)
