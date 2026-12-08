import json
from uuid import UUID

from sqlalchemy import select

from src.models import Base


def snapshot(creation_sessions):
    with creation_sessions() as db:
        return {
            table.name: db.execute(select(table).order_by(*table.primary_key.columns)).all()
            for table in Base.metadata.sorted_tables
        }


def test_rejected_mutations_leave_all_tables_unchanged(gameplay_client, gameplay_records, creation_sessions):
    player_uuid = str(gameplay_records.player_uuid)
    server = f"/servers/{gameplay_records.server_id}"
    before = snapshot(creation_sessions)
    owner_id = before["users"][0].id
    create = {"owner_id": owner_id, "host": "new.example.test", "minecraft_version": "1.21.4", "max_players": 8}
    nested_duplicate = json.dumps(create)[:-1] + ', "settings":{"pvp_enabled":false,"pvp_enabled":true}}'
    response = gameplay_client.post("/servers", content=nested_duplicate, headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "json_invalid"

    invalid_requests = [
        ("POST", "/players", {"uuid": str(UUID(int=123)), "nickname": "Miner\nBuilder"}),
        ("POST", f"{server}/bans", {"player_uuid": player_uuid, "reason": "One\tTwo"}),
        ("POST", f"{server}/leave", {"player_uuid": player_uuid, "session_id": str(2**63 - 1)}),
        ("PATCH", f"{server}/status", {"status": "OFFLINE"}),
    ]
    for method, path, body in invalid_requests:
        response = gameplay_client.request(method, path, json=body)
        assert response.status_code == 422, (path, response.status_code)
    assert snapshot(creation_sessions) == before


def test_player_and_ban_accept_ukrainian_text_and_unban_returns_empty_body(gameplay_client, gameplay_records):
    uuid = str(UUID(int=42))
    response = gameplay_client.post("/players", json={"uuid": uuid.upper(), "nickname": "  Ґравець Єва’Ї  "})
    assert response.status_code == 201
    assert response.json() == {"uuid": uuid, "nickname": "Ґравець Єва’Ї"}

    path = f"/servers/{gameplay_records.server_id}/bans"
    response = gameplay_client.post(path, json={"player_uuid": uuid, "reason": "  Порушення правил З’єднання  "})
    assert response.status_code == 201
    assert response.json()["reason"] == "Порушення правил З’єднання"
    response = gameplay_client.delete(f"{path}/{uuid}")
    assert response.status_code == 204
    assert response.content == b""
