import json

import pytest
from fastapi.testclient import TestClient

from src.database import get_db_session
from src.main import app


UUID = "1dc09787-4cc7-4a06-89b6-292926cd748b"
SERVER_PAYLOAD = {"owner_id": 1, "host": "new.example.test", "minecraft_version": "1.21.4", "max_players": 8}


@pytest.fixture
def validation_client(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_db_session, lambda: None)
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize(("method", "path", "payload", "field"), [
    ("POST", "/servers", SERVER_PAYLOAD, "max_players"),
    ("POST", "/players", {"uuid": UUID, "nickname": "Miner"}, "nickname"),
    ("PATCH", "/servers/1/status", {"status": "offline"}, "status"),
    ("POST", "/servers/1/join", {"player_uuid": UUID}, "player_uuid"),
    ("POST", "/servers/1/leave", {"player_uuid": UUID, "session_id": 1}, "session_id"),
    ("POST", "/servers/1/bans", {"player_uuid": UUID, "reason": "Example"}, "reason"),
])
def test_body_routes_reject_duplicate_json_keys(validation_client, method, path, payload, field):
    body = json.dumps(payload)[:-1] + f", {json.dumps(field)}: {json.dumps(payload[field])}" + "}"
    response = validation_client.request(method, path, content=body, headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "json_invalid"


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_non_json_constants_are_rejected_by_the_decoder(validation_client, constant):
    body = f'{{"uuid":"{UUID}","nickname":{constant}}}'
    response = validation_client.post("/players", content=body, headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "json_invalid"


@pytest.mark.parametrize(("content", "content_type", "code"), [
    (b"", "application/json", 422),
    (b"{}", "application/json", 422),
    (b"{", "application/json", 422),
    (b"[]", "application/json", 422),
    (b"null", "application/json", 422),
    (b'"player"', "application/json", 422),
    (b"{}", "text/plain", 422),
    (b"{}", None, 422),
    (b'{"nickname":"\xff"}', "application/json", 400),
    (b'{"nickname":' + b"9" * 4400 + b"}", "application/json", 400),
])
def test_body_shape_and_decoding_failures_keep_the_documented_envelope(
    validation_client, content, content_type, code,
):
    headers = {"content-type": content_type} if content_type else {}
    response = validation_client.post("/players", content=content, headers=headers)
    assert response.status_code == code
    detail = response.json()["detail"]
    if code == 400:
        assert detail == "There was an error parsing the body"
    else:
        assert detail and all(set(issue) == {"loc", "msg", "type"} for issue in detail)


@pytest.mark.parametrize(("method", "path", "query", "payload", "field"), [
    ("POST", "/servers", {}, SERVER_PAYLOAD | {"minecraft_version": "1.21\n4"}, ("body", "minecraft_version")),
    ("POST", "/players", {}, {"uuid": UUID, "nickname": "Miner\tTwo"}, ("body", "nickname")),
    ("POST", "/servers/1/bans", {}, {"player_uuid": UUID, "reason": "One\u0085Two"}, ("body", "reason")),
    ("GET", "/servers", {"search": "one\r\ntwo"}, None, ("query", "search")),
    ("GET", "/servers", {"search": "one\u2028two"}, None, ("query", "search")),
    ("POST", "/players", {}, {"uuid": UUID, "nickname": "Miner\u2029Two"}, ("body", "nickname")),
    ("GET", "/servers", {"minecraft_version": "1.21\x7f4"}, None, ("query", "minecraft_version")),
    ("GET", "/servers/1", {"event_type": "event\tname"}, None, ("query", "event_type")),
])
def test_single_line_fields_reject_internal_controls(validation_client, method, path, query, payload, field):
    response = validation_client.request(method, path, params=query, json=payload)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == list(field)


BUSINESS_RESPONSES = {
    ("/servers", "get"): {200, 422, 500},
    ("/servers", "post"): {201, 400, 404, 409, 422, 500},
    ("/servers/{server_id}", "get"): {200, 404, 422, 500},
    ("/servers/{server_id}", "delete"): {204, 404, 409, 422, 500},
    ("/servers/{server_id}/status", "patch"): {200, 400, 404, 422, 500},
    ("/players", "post"): {201, 400, 409, 422, 500},
    ("/servers/{server_id}/join", "post"): {201, 400, 404, 409, 422, 500},
    ("/servers/{server_id}/leave", "post"): {200, 400, 404, 422, 500},
    ("/servers/{server_id}/bans", "post"): {201, 400, 404, 409, 422, 500},
    ("/servers/{server_id}/bans/{player_uuid}", "delete"): {204, 404, 422, 500},
    ("/analytics/top-players", "get"): {200, 404, 422, 500},
}


def test_openapi_contract_describes_actual_error_bodies_and_empty_deletes(validation_client):
    spec = validation_client.get("/openapi.json").json()
    paths = spec["paths"]
    checked = {(path, method) for path, methods in paths.items() if path not in {"/", "/health", "/health/db"}
               for method in methods}
    assert checked == set(BUSINESS_RESPONSES)
    assert len({paths[path][method]["operationId"] for path, method in checked}) == len(checked)

    for (path, method), codes in BUSINESS_RESPONSES.items():
        operation = paths[path][method]
        assert operation["summary"] and operation["description"] and operation["tags"]
        assert set(map(int, operation["responses"])) == codes
        for code in codes - {200, 201, 204}:
            response = operation["responses"][str(code)]
            schema = response["content"]["application/json"]["schema"]
            model = spec["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
            assert set(model["properties"]) == {"detail"}
            assert model["properties"]["detail"]["type"] == ("array" if code == 422 else "string")
        if 204 in codes:
            assert "content" not in operation["responses"]["204"]
        else:
            success = operation["responses"][str(min(codes))]
            assert success["content"]["application/json"]["schema"]
        if 400 in codes:
            assert operation["requestBody"]["required"]

    schemas = spec["components"]["schemas"]
    validation_issue = schemas["ValidationIssue"]
    assert set(validation_issue["required"]) == {"loc", "msg", "type"}
    settings = schemas["ServerCreate"]["properties"]["settings"]
    assert settings["default"] == {
        "game_mode": "survival", "difficulty": "normal", "pvp_enabled": True, "whitelist_enabled": False,
    }
    assert schemas["ServerCreate"]["properties"]["owner_id"]["maximum"] == 2**63 - 1
    assert schemas["LeaveRequest"]["properties"]["session_id"]["maximum"] == 2**63 - 1
    db_unavailable = paths["/health/db"]["get"]["responses"]["503"]
    assert db_unavailable["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
