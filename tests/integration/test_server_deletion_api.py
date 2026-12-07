from datetime import timedelta

import pytest
from sqlalchemy import event, select, text

from src.models import Ban, Base, Server, ServerLog, ServerSettings, Session as PlaySession


@pytest.fixture
def servers_with_dependents(gameplay_records, creation_sessions, started_at):
    with creation_sessions.begin() as db:
        db.get(Server, gameplay_records.server_id).status = "offline"
        for server_id in (gameplay_records.server_id, gameplay_records.other_server_id):
            db.add_all([
                ServerSettings(server_id=server_id, pvp_enabled=False),
                PlaySession(server_id=server_id, player_uuid=gameplay_records.player_uuid,
                            started_at=started_at, ended_at=started_at + timedelta(hours=1)),
                Ban(server_id=server_id, player_uuid=gameplay_records.other_player_uuid, reason="Existing ban"),
                ServerLog(server_id=server_id, event_type="server_created", message="Existing history"),
            ])
    return gameplay_records.server_id


def snapshot(creation_sessions):
    with creation_sessions.kw["bind"].connect() as reader:
        return {table.name: reader.execute(select(table).order_by(*table.primary_key.columns)).all()
                for table in Base.metadata.sorted_tables}


def test_delete_offline_server_without_children(gameplay_client, gameplay_records, creation_sessions):
    server_id = gameplay_records.server_id
    with creation_sessions.begin() as db:
        db.get(Server, server_id).status = "offline"
    path = f"/servers/{server_id}"
    result = gameplay_client.delete(path)
    assert result.status_code == 204 and result.content == b""
    assert gameplay_client.delete(path).status_code == 404
    with creation_sessions() as reader:
        assert reader.get(Server, server_id) is None


def test_delete_uses_database_cascade_and_preserves_other_rows(gameplay_client, servers_with_dependents, creation_sessions):
    server_id = servers_with_dependents
    before = snapshot(creation_sessions)
    selected = ("server_settings", "sessions", "bans", "server_logs")
    for table in selected:
        assert sum(row.server_id == server_id for row in before[table]) == 1

    engine = creation_sessions.kw["bind"]
    statements = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(" ".join(statement.split()))

    event.listen(engine, "before_cursor_execute", record)
    try:
        result = gameplay_client.delete(f"/servers/{server_id}")
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert result.status_code == 204 and result.content == b""
    assert len(statements) == 3
    assert "FROM servers" in statements[0] and statements[0].endswith("FOR UPDATE")
    assert statements[1].startswith("SELECT count(*)") and "sessions.ended_at IS NULL" in statements[1]
    assert statements[2].startswith("DELETE FROM servers WHERE servers.id =")

    expected = dict(before)
    expected["servers"] = [row for row in before["servers"] if row.id != server_id]
    for table in selected:
        expected[table] = [row for row in before[table] if row.server_id != server_id]
    assert snapshot(creation_sessions) == expected


@pytest.mark.parametrize("status", ["online", "maintenance"])
def test_delete_rejects_running_or_maintenance_server(gameplay_client, servers_with_dependents, creation_sessions, status):
    server_id = servers_with_dependents
    with creation_sessions.begin() as db:
        db.get(Server, server_id).status = status
    before = snapshot(creation_sessions)
    result = gameplay_client.delete(f"/servers/{server_id}")
    assert result.status_code == 409
    assert result.json() == {"detail": "Видалити можна лише сервер зі статусом offline."}
    assert snapshot(creation_sessions) == before


def test_delete_rejects_inconsistent_offline_server_with_active_session(
    gameplay_client, gameplay_records, servers_with_dependents, creation_sessions, started_at,
):
    server_id = servers_with_dependents
    with creation_sessions.begin() as db:
        db.add(PlaySession(server_id=server_id, player_uuid=gameplay_records.player_uuid, started_at=started_at))
    before = snapshot(creation_sessions)
    result = gameplay_client.delete(f"/servers/{server_id}")
    assert result.status_code == 409 and result.json() == {"detail": "Сервер має активні сесії."}
    assert snapshot(creation_sessions) == before


def test_delete_missing_server_returns_404(gameplay_client):
    result = gameplay_client.delete("/servers/999999")
    assert result.status_code == 404 and result.json() == {"detail": "Сервер не знайдено."}


@pytest.mark.parametrize("server_id", ["invalid", "0", "-1", str(2**63)])
def test_delete_validates_server_id(gameplay_client, server_id):
    assert gameplay_client.delete(f"/servers/{server_id}").status_code == 422


def test_deleted_server_disappears_and_address_can_be_reused(gameplay_client, gameplay_records):
    owner = gameplay_client.get(f"/servers/{gameplay_records.server_id}").json()["owner_id"]
    payload = {"owner_id": owner, "host": "reusable.example.test", "minecraft_version": "1.21.4", "max_players": 5}
    created = gameplay_client.post("/servers", json=payload)
    assert created.status_code == 201
    server_id = created.json()["id"]
    assert gameplay_client.get("/servers", params={"search": payload["host"]}).json()["items"][0]["id"] == server_id
    assert gameplay_client.delete(f"/servers/{server_id}").status_code == 204
    assert gameplay_client.get(f"/servers/{server_id}").status_code == 404
    listing = gameplay_client.get("/servers", params={"search": payload["host"]}).json()
    assert listing["items"] == [] and listing["total"] == 0
    recreated = gameplay_client.post("/servers", json=payload)
    assert recreated.status_code == 201 and recreated.json()["id"] != server_id


def test_delete_commit_failure_restores_server_and_all_cascades(gameplay_client, servers_with_dependents, creation_sessions):
    before = snapshot(creation_sessions)
    engine = creation_sessions.kw["bind"]
    with engine.begin() as db:
        db.execute(text("""
            CREATE FUNCTION reject_server_delete() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF EXISTS (SELECT FROM servers WHERE id = OLD.id)
                    OR EXISTS (SELECT FROM server_settings WHERE server_id = OLD.id)
                    OR EXISTS (SELECT FROM sessions WHERE server_id = OLD.id)
                    OR EXISTS (SELECT FROM bans WHERE server_id = OLD.id)
                    OR EXISTS (SELECT FROM server_logs WHERE server_id = OLD.id)
                THEN
                    RAISE EXCEPTION 'Expected cascade before deferred trigger';
                END IF;
                RAISE check_violation USING CONSTRAINT = 'test_reject_server_delete',
                    MESSAGE = 'Test rollback after cascade';
            END;
            $$
        """))
        db.execute(text("""
            CREATE CONSTRAINT TRIGGER test_reject_server_delete AFTER DELETE ON servers
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reject_server_delete()
        """))

    violations = []

    def record_error(context):
        error = context.original_exception
        violations.append((error.sqlstate, error.diag.constraint_name, context.statement))

    event.listen(engine, "handle_error", record_error)
    try:
        result = gameplay_client.delete(f"/servers/{servers_with_dependents}")
    finally:
        event.remove(engine, "handle_error", record_error)
    assert violations == [("23514", "test_reject_server_delete", None)]
    assert result.status_code == 500 and result.json() == {"detail": "Внутрішня помилка сервера."}
    assert snapshot(creation_sessions) == before

    with engine.begin() as db:
        db.execute(text("DROP TRIGGER test_reject_server_delete ON servers"))
        db.execute(text("DROP FUNCTION reject_server_delete()"))
    assert gameplay_client.delete(f"/servers/{servers_with_dependents}").status_code == 204
    assert gameplay_client.get(f"/servers/{servers_with_dependents}").status_code == 404
