from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from src.database import get_db_session
from src.main import app
from src.models import Server, ServerLog, ServerSettings
from src.repositories import ServerLogRepository, ServerRepository
from src.schemas.server import ServerResponse


@pytest.fixture
def api_client(creation_sessions, monkeypatch):
    def override_db():
        with creation_sessions() as db:
            yield db

    previous = app.dependency_overrides.copy()
    with monkeypatch.context() as patch:
        patch.setitem(app.dependency_overrides, get_db_session, override_db)
        with TestClient(app) as client:
            yield client
    assert app.dependency_overrides == previous


@pytest.fixture
def request_data(committed_owner_id):
    return {
        "owner_id": committed_owner_id,
        "host": "api.example.test",
        "minecraft_version": "1.21.4",
        "max_players": 24,
    }


def test_post_servers_returns_complete_persisted_response(api_client, creation_sessions, request_data):
    request_data.update(
        host="  MÜNCHEN.Example.TEST.  ", port=25566,
        settings={"game_mode": "creative", "difficulty": "peaceful", "pvp_enabled": False, "whitelist_enabled": True},
    )
    response = api_client.post("/servers", json=request_data)
    assert response.status_code == 201
    data = response.json()
    created = ServerResponse.model_validate(data)
    assert data == created.model_dump(mode="json")
    assert created.host == "xn--mnchen-3ya.example.test"
    assert (created.port, created.status, created.owner_id) == (25566, "offline", request_data["owner_id"])
    assert created.settings.model_dump() == {"server_id": created.id, **request_data["settings"]}
    assert created.creation_event.event_type == "server_created"

    with creation_sessions() as reader:
        server = reader.get(Server, created.id)
        assert (server.host, server.minecraft_version, server.max_players) == (
            created.host, request_data["minecraft_version"], request_data["max_players"]
        )
        assert reader.get(ServerSettings, created.id).game_mode == "creative"
        log = reader.get(ServerLog, created.creation_event.id)
        assert log.server_id == created.id and log.occurred_at == created.creation_event.occurred_at


def test_post_servers_missing_owner_returns_404(api_client, request_data):
    request_data["owner_id"] += 1
    response = api_client.post("/servers", json=request_data)
    assert response.status_code == 404
    assert response.json() == {"detail": "Власника сервера не знайдено."}


def test_post_servers_duplicate_address_returns_409(api_client, request_data):
    assert api_client.post("/servers", json=request_data).status_code == 201
    response = api_client.post("/servers", json={**request_data, "host": "API.Example.TEST."})
    assert response.status_code == 409
    assert response.json() == {"detail": "Сервер із цією адресою та портом уже існує."}


@pytest.mark.parametrize(
    "changes",
    [
        {"port": 0}, {"port": 65536}, {"port": "25565"},
        {"max_players": 0}, {"max_players": -1}, {"max_players": 2**31},
        {"owner_id": True}, {"owner_id": 0}, {"owner_id": 2**63},
        {"host": "  "}, {"host": "https://api.example.test"}, {"host": "300.2.3.4"},
        {"host": "fe80::1%eth0"}, {"host": "a." * 127 + "b"},
        {"minecraft_version": "  "}, {"minecraft_version": "1.21\0"},
        {"settings": {"game_mode": "hardcore"}}, {"settings": {"difficulty": "extreme"}},
        {"settings": {"pvp_enabled": "yes"}}, {"settings": {"server_id": 42}},
        {"status": "online"}, {"id": 42},
    ],
)
def test_post_servers_rejects_invalid_fields(api_client, creation_sessions, request_data, changes):
    response = api_client.post("/servers", json=request_data | changes)
    assert response.status_code == 422
    assert response.json()["detail"]
    with creation_sessions() as reader:
        assert reader.scalars(select(Server.id)).all() == []


@pytest.mark.parametrize("field", ["owner_id", "host", "minecraft_version", "max_players"])
def test_post_servers_reports_missing_field_without_echoing_request(api_client, request_data, field):
    del request_data[field]
    response = api_client.post("/servers", json={**request_data, "private-input-key": "private-input-value"})
    assert response.status_code == 422
    assert any(detail["loc"] == ["body", field] for detail in response.json()["detail"])
    assert "private-input" not in response.text
    assert all(set(detail) == {"loc", "msg", "type"} for detail in response.json()["detail"])


def test_post_servers_internal_error_rolls_back_and_hides_details(api_client, creation_sessions, request_data, monkeypatch):
    def fail_insert(repo, record):
        assert repo.db.get(Server, record.server_id) is not None
        assert repo.db.get(ServerSettings, record.server_id) is not None
        record.message = ""
        return add(repo, record)

    add = ServerLogRepository.add
    with monkeypatch.context() as patch:
        patch.setattr(ServerLogRepository, "add", fail_insert)
        response = api_client.post("/servers", json=request_data)

    assert response.status_code == 500
    assert response.json() == {"detail": "Внутрішня помилка сервера."}
    with creation_sessions() as reader:
        for model in (Server, ServerSettings, ServerLog):
            assert reader.scalars(select(model)).all() == []

    succeeded = api_client.post("/servers", json=request_data)
    assert succeeded.status_code == 201


def test_concurrent_post_servers_returns_201_and_409(api_client, creation_sessions, request_data, monkeypatch):
    gate = Barrier(2, timeout=10)
    find = ServerRepository.get_by_address

    def wait_for_both_requests(repo, host, port):
        result = find(repo, host, port)
        assert result is None
        gate.wait()
        return result

    monkeypatch.setattr(ServerRepository, "get_by_address", wait_for_both_requests)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(api_client.post, "/servers", json=request_data) for _ in range(2)]
        responses = [job.result(timeout=15) for job in jobs]

    assert sorted(response.status_code for response in responses) == [201, 409]
    server_id = next(response.json()["id"] for response in responses if response.status_code == 201)
    with creation_sessions() as reader:
        assert reader.scalars(select(Server.id)).all() == [server_id]
        assert reader.scalars(select(ServerSettings.server_id)).all() == [server_id]
        assert reader.scalars(select(ServerLog.server_id)).all() == [server_id]
