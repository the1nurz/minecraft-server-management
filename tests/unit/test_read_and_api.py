import json
from decimal import Decimal
from unittest.mock import Mock
from uuid import UUID

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from src.api import analytics, servers
from src.models import Server, User
from src.repositories import ServerRepository
from src.schemas.analytics import TopPlayer, TopPlayersQuery, TopPlayersResponse
from src.schemas.server import ServerListQuery, ServerStatusUpdate
from src.services import server_read_service
from src.services.server_service import ResourceNotFoundError


@pytest.mark.parametrize(("total", "page", "expected_pages", "expected_offset"), [
    (0, 1, 0, None),
    (20, 2, 2, 10),
    (21, 3, 3, 20),
    (21, 4, 3, None),
])
def test_server_list_page_metadata_and_offsets(monkeypatch, total, page, expected_pages, expected_offset):
    repository = Mock(spec=ServerRepository)
    repository.count_filtered.return_value = total
    server = Server(id=1, owner_id=2, host="example.test", port=25565, minecraft_version="1.21.4",
                    status="online", max_players=24)
    repository.list_filtered.return_value = [(server, User(id=2, username="owner"), None)]
    monkeypatch.setattr(server_read_service, "ServerRepository", lambda db: repository)
    query = ServerListQuery(page=page, page_size=10)

    result = server_read_service.list_servers(Mock(spec=Session), query)

    repository.count_filtered.assert_called_once_with(query)
    assert (result.total, result.page, result.page_size, result.total_pages) == (total, page, 10, expected_pages)
    if expected_offset is None:
        repository.list_filtered.assert_not_called()
        assert result.items == []
    else:
        repository.list_filtered.assert_called_once_with(query, expected_offset)
        assert [(item.id, item.owner.username, item.settings) for item in result.items] == [(1, "owner", None)]


def test_search_escapes_pattern_as_bound_value_and_uses_stable_order():
    session = Mock(spec=Session)
    session.execute.return_value.tuples.return_value = ()
    query = ServerListQuery(search="%_/", sort_by="host", sort_order="desc", page_size=5)

    assert ServerRepository(session).list_filtered(query, offset=10) == []

    statement = session.execute.call_args.args[0].compile(dialect=postgresql.dialect())
    sql = str(statement)
    assert " ILIKE " in sql and "ESCAPE '/'" in sql
    assert "/%/_//" not in sql
    assert set(statement.params.values()) == {"/%/_//", 5, 10}
    assert "ORDER BY servers.host DESC, servers.id ASC" in sql


def test_analytics_route_serializes_decimal_exactly_and_escapes_text(monkeypatch):
    query = TopPlayersQuery(date_from="2026-11-01T00:00:00Z", date_to="2026-11-02T00:00:00Z")
    player = TopPlayer(
        server_id=1, host="example.test", port=25565, owner_username="owner", player_uuid=UUID(int=1),
        nickname='Miner "A" \\ cave\n', session_count=2, total_playtime_seconds=Decimal("31556908800.000001"),
        average_session_seconds=Decimal("0.000000000001"), rank=1,
    )
    report = TopPlayersResponse(**query.model_dump(exclude={"server_id"}), items=[player])
    service = Mock(return_value=report)
    monkeypatch.setattr(analytics, "get_top_players", service)
    db = Mock(spec=Session)

    response = analytics.top_players(query, db)

    service.assert_called_once_with(db, query)
    output = json.loads(response.body, parse_float=Decimal)
    assert response.media_type == "application/json"
    assert (output["date_from"], output["top_n"], output["min_sessions"]) == ("2026-11-01T00:00:00Z", 5, 1)
    assert output["items"] == [{**player.model_dump(), "player_uuid": str(player.player_uuid)}]
    assert isinstance(output["items"][0]["total_playtime_seconds"], Decimal)


@pytest.mark.parametrize(("exception", "code"), [
    (ResourceNotFoundError("Requested server missing."), 404),
    (RuntimeError("private service detail"), 500),
])
def test_status_route_maps_service_errors_without_leaking_internals(monkeypatch, exception, code):
    service = Mock(side_effect=exception)
    monkeypatch.setattr(servers, "update_server_status", service)
    db = Mock(spec=Session)
    payload = ServerStatusUpdate(status="offline")

    with pytest.raises(HTTPException) as error:
        servers.patch_server_status(1, payload, db)

    service.assert_called_once_with(db, 1, "offline")
    assert error.value.status_code == code
    if code == 404:
        assert error.value.detail == str(exception)
    else:
        assert error.value.detail and str(exception) not in error.value.detail
