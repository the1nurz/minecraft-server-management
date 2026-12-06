import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from src.database import get_db_session
from src.main import app
from src.models import Server, ServerLog, ServerSettings, User
from src.repositories import ServerLogRepository, ServerRepository
from src.schemas.server import ServerDetailResponse, ServerListResponse


@pytest.fixture
def read_client(test_session_factory, monkeypatch):
    def override_db():
        with test_session_factory() as db:
            yield db

    previous = app.dependency_overrides.copy()
    with monkeypatch.context() as patch:
        patch.setitem(app.dependency_overrides, get_db_session, override_db)
        with TestClient(app) as client:
            yield client
    assert app.dependency_overrides == previous


def test_get_servers_structure_and_defaults(read_client, read_dataset):
    servers, _ = read_dataset
    response = read_client.get("/servers")
    assert response.status_code == 200
    body = response.json()
    assert body == ServerListResponse.model_validate(body).model_dump(mode="json")
    assert (body["total"], body["page"], body["page_size"], body["total_pages"]) == (8, 1, 10, 1)
    assert [item["id"] for item in body["items"]] == [server["id"] for server in servers]
    first = body["items"][0]
    assert first["owner"] == {"id": servers[0]["owner_id"], "username": "read_owner"}
    assert first["settings"]["server_id"] == first["id"]
    assert body["items"][-1]["settings"] is None
    assert set(first) == {"id", "owner_id", "owner", "host", "port", "minecraft_version", "status",
                          "max_players", "settings"}


def test_get_servers_combines_every_query_parameter(read_client, read_dataset):
    servers, _ = read_dataset
    response = read_client.get("/servers", params={
        "status": "online", "owner_id": servers[0]["owner_id"], "minecraft_version": "1.21.1",
        "game_mode": "survival", "difficulty": "normal", "search": "  EXAMPLE.Test ", "min_players": 30,
        "sort_by": "host", "sort_order": "desc", "page": 2, "page_size": 1,
    })
    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["items"]] == [servers[0]["id"]]
    assert (body["total"], body["total_pages"], body["page"], body["page_size"]) == (2, 2, 2, 1)


@pytest.mark.parametrize("search", ["missing-host", "%", "_", "literal' WHERE host", "alpha/%"])
def test_get_servers_treats_search_as_literal_text(read_client, read_dataset, search):
    response = read_client.get("/servers", params={"search": search})
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "page": 1, "page_size": 10, "total_pages": 0}
    assert read_client.get("/servers").json()["total"] == 8


def test_get_server_returns_logs_and_filters_their_count(read_client, read_dataset):
    servers, logs = read_dataset
    path = f"/servers/{servers[0]['id']}"
    response = read_client.get(path)
    assert response.status_code == 200
    body = response.json()
    assert body == ServerDetailResponse.model_validate(body).model_dump(mode="json")
    assert body["host"] == servers[0]["host"]
    assert body["logs"]["total"] == 12
    assert [item["id"] for item in body["logs"]["items"]] == [id_ for id_, _ in logs[:10]]

    paged = read_client.get(path, params={"event_type": "status_changed", "logs_page": 2, "logs_page_size": 2})
    assert paged.status_code == 200
    log_page = paged.json()["logs"]
    assert (log_page["total"], log_page["total_pages"], log_page["page"], log_page["page_size"]) == (4, 2, 2, 2)
    assert [item["id"] for item in log_page["items"]] == [id_ for id_, kind in logs if kind == "status_changed"][2:]


def test_get_server_missing_server_and_empty_logs(read_client, read_dataset):
    servers, _ = read_dataset
    absent = read_client.get("/servers/999999")
    assert absent.status_code == 404
    assert absent.json() == {"detail": "Сервер не знайдено."}
    response = read_client.get(f"/servers/{servers[2]['id']}")
    assert response.status_code == 200
    assert response.json()["logs"] == {"items": [], "total": 0, "page": 1, "page_size": 10, "total_pages": 0}


@pytest.mark.parametrize("params", [
    {"status": "unknown"}, {"sort_by": "unknown"}, {"sort_order": "up"},
    {"page": 0}, {"page": -1}, {"page_size": 0}, {"page_size": 101},
    {"owner_id": 0}, {"min_players": -1}, {"game_mode": "unknown"},
    {"difficulty": "unknown"}, {"minecraft_version": "   "}, {"search": "   "},
])
def test_get_servers_query_validation(read_client, params):
    response = read_client.get("/servers", params=params)
    assert response.status_code == 422
    assert all(set(item) == {"loc", "msg", "type"} for item in response.json()["detail"])


@pytest.mark.parametrize("server_id", ["0", "-1", "abc", str(2**63)])
def test_get_server_id_validation(read_client, server_id):
    assert read_client.get(f"/servers/{server_id}").status_code == 422


@pytest.mark.parametrize("params", [
    {"logs_page": 0}, {"logs_page": -1}, {"logs_page_size": 0}, {"logs_page_size": 101}, {"event_type": " "},
])
def test_get_server_log_query_validation(read_client, params):
    assert read_client.get("/servers/1", params=params).status_code == 422


@pytest.mark.parametrize(("repo", "method", "detail"), [
    (ServerRepository, "count_filtered", False), (ServerLogRepository, "count_filtered", True),
])
def test_get_hides_internal_failure(read_client, read_dataset, monkeypatch, repo, method, detail):
    def fail(*_args):
        raise RuntimeError("internal database diagnostic")

    monkeypatch.setattr(repo, method, fail)
    route = f"/servers/{read_dataset[0][0]['id']}" if detail else "/servers"
    response = read_client.get(route)
    assert response.status_code == 500
    assert response.json() == {"detail": "Внутрішня помилка сервера."}


def test_get_does_not_change_records_and_post_still_works(read_client, read_dataset, test_session_factory):
    servers, _ = read_dataset

    def snapshot():
        with test_session_factory() as db:
            tables = (User.__table__, Server.__table__, ServerSettings.__table__, ServerLog.__table__)
            return [db.execute(select(table).order_by(*table.primary_key.columns)).all() for table in tables]

    before = snapshot()
    assert read_client.get("/servers").status_code == 200
    assert read_client.get(f"/servers/{servers[0]['id']}").status_code == 200
    legacy_server = next(server for server in servers if server["host"].startswith("legacy."))
    legacy_response = read_client.get(f"/servers/{legacy_server['id']}")
    assert legacy_response.status_code == 200
    assert legacy_response.json()["settings"] is None
    assert snapshot() == before

    response = read_client.post("/servers", json={
        "owner_id": servers[0]["owner_id"], "host": "read-regression.example.test",
        "minecraft_version": "1.21.4", "max_players": 8,
    })
    assert response.status_code == 201
    created = response.json()
    server_id = created["id"]
    assert created["settings"]["server_id"] == server_id
    detail_response = read_client.get(f"/servers/{server_id}")
    assert detail_response.status_code == 200
    assert detail_response.json()["settings"] == created["settings"]
    assert detail_response.json()["logs"]["total"] == 1
    # Leave the module-scoped read data unchanged for subsequent tests.
    with test_session_factory.begin() as db:
        assert db.get(ServerSettings, server_id) is not None
        db.delete(db.get(Server, server_id))


def test_read_and_create_routes_are_in_openapi(read_client):
    paths = read_client.get("/openapi.json").json()["paths"]
    assert {"get", "post"} <= paths["/servers"].keys()
    listing = paths["/servers"]["get"]
    detail = paths["/servers/{server_id}"]["get"]
    assert {"200", "422", "500"} <= listing["responses"].keys()
    assert {"200", "404", "422", "500"} <= detail["responses"].keys()
    assert {param["name"] for param in listing["parameters"]} == {
        "status", "owner_id", "minecraft_version", "game_mode", "difficulty", "search",
        "min_players", "sort_by", "sort_order", "page", "page_size",
    }
    assert {param["name"] for param in detail["parameters"]} == {"server_id", "event_type", "logs_page", "logs_page_size"}
