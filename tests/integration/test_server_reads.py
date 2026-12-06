import pytest
from sqlalchemy import event

from src.repositories import ServerLogRepository, ServerRepository
from src.schemas.server import ServerListQuery, ServerLogQuery
from src.services.server_read_service import ServerNotFoundError, get_server_details, list_servers


@pytest.mark.parametrize(("params", "positions"), [
    ({}, [0, 1, 2, 3, 4, 5, 6, 7]),
    ({"status": "online"}, [0, 2, 4, 6]),
    ({"minecraft_version": "1.21.4"}, [3, 4, 7]),
    ({"game_mode": "creative"}, [1, 2]),
    ({"difficulty": "hard"}, [2, 3]),
    ({"min_players": 20}, [0, 2, 3, 4, 6]),
    ({"search": "  ALPHA  "}, [0, 4]),
    ({"search": "ALPHA.EXAMPLE.TEST"}, [0]),
    ({"search": "%"}, []), ({"search": "_"}, []), ({"search": "alpha/%"}, []),
    ({"status": "online", "game_mode": "survival", "difficulty": "normal", "search": "ALPHA",
      "min_players": 30, "minecraft_version": "1.21.4"}, [4]),
])
def test_repository_reuses_filters_for_rows_and_count(db_session, read_dataset, params, positions):
    servers, _ = read_dataset
    repo = ServerRepository(db_session)
    query = ServerListQuery(**params)

    assert repo.count_filtered(query) == len(positions)
    rows = repo.list_filtered(query, 0)
    assert [row[0].id for row in rows] == [servers[index]["id"] for index in positions]
    for server, owner, settings in rows:
        assert owner.id == server.owner_id
        assert owner.username in {"read_owner", "other_owner"}
        if server.host == "legacy.example.test":
            assert settings is None
        else:
            assert settings.server_id == server.id


def test_owner_filter_and_detail_join(db_session, read_dataset):
    servers, _ = read_dataset
    repo = ServerRepository(db_session)
    query = ServerListQuery(owner_id=servers[0]["owner_id"])
    assert repo.count_filtered(query) == 4
    assert [row[0].id for row in repo.list_filtered(query, 0)] == [servers[i]["id"] for i in (0, 2, 5, 6)]

    server, owner, settings = repo.get_details(servers[0]["id"])
    assert (server.id, owner.username, settings.game_mode) == (servers[0]["id"], "read_owner", "survival")
    assert repo.get_details(999999) is None


@pytest.mark.parametrize("sort_by", ["id", "host", "port", "status", "max_players", "minecraft_version"])
@pytest.mark.parametrize("sort_order", ["asc", "desc"])
def test_all_sort_orders_and_ties(db_session, read_dataset, sort_by, sort_order):
    servers, _ = read_dataset
    query = ServerListQuery(sort_by=sort_by, sort_order=sort_order, page_size=3)
    repo = ServerRepository(db_session)
    expected = sorted(servers, key=lambda row: row[sort_by], reverse=sort_order == "desc")
    actual = [row[0].id for offset in (0, 3, 6) for row in repo.list_filtered(query, offset)]
    assert actual == [server["id"] for server in expected]
    assert len(set(actual)) == len(servers)
    assert repo.count_filtered(query) == len(servers)


@pytest.mark.parametrize(("page", "positions"), [(1, [0, 2]), (2, [4, 6]), (3, [])])
def test_service_paginates_filtered_results(db_session, read_dataset, page, positions):
    servers, _ = read_dataset
    response = list_servers(db_session, ServerListQuery(status="online", page=page, page_size=2))
    assert [item.id for item in response.items] == [servers[index]["id"] for index in positions]
    assert (response.total, response.total_pages, response.page, response.page_size) == (4, 2, page, 2)


def test_service_partial_last_page_empty_search_and_large_page(db_session, read_dataset):
    servers, _ = read_dataset
    last = list_servers(db_session, ServerListQuery(page=3, page_size=3))
    assert [item.id for item in last.items] == [servers[6]["id"], servers[7]["id"]]
    assert (last.total, last.total_pages) == (8, 3)
    empty = list_servers(db_session, ServerListQuery(search="no-match"))
    assert empty.model_dump() == {"items": [], "total": 0, "page": 1, "page_size": 10, "total_pages": 0}
    far = list_servers(db_session, ServerListQuery(page=10**25))
    assert far.items == [] and far.total == 8


def test_log_repository_filters_and_paginates(db_session, read_dataset):
    servers, logs = read_dataset
    server_id = servers[0]["id"]
    repo = ServerLogRepository(db_session)
    assert repo.count_filtered(server_id, None) == 12
    assert [event.id for event in repo.list_page(server_id, None, 3, 3)] == [id_ for id_, _ in logs[3:6]]
    expected = [id_ for id_, kind in logs if kind == "status_changed"]
    assert repo.count_filtered(server_id, "status_changed") == len(expected)
    assert [event.id for event in repo.list_page(server_id, "status_changed", 2, 2)] == expected[2:]


def test_detail_uses_bounded_log_page_and_handles_missing_data(db_session, read_dataset):
    servers, logs = read_dataset
    detail = get_server_details(db_session, servers[0]["id"], ServerLogQuery(logs_page=2))
    assert [event.id for event in detail.logs.items] == [id_ for id_, _ in logs[10:]]
    assert (detail.logs.total, detail.logs.total_pages, detail.logs.page_size) == (12, 2, 10)
    assert all(event.occurred_at.utcoffset() is not None for event in detail.logs.items)
    beyond = get_server_details(db_session, servers[0]["id"], ServerLogQuery(logs_page=3))
    assert beyond.logs.items == [] and beyond.logs.total == 12
    legacy = get_server_details(db_session, servers[7]["id"], ServerLogQuery())
    assert legacy.settings is None and legacy.logs.items == [] and legacy.logs.total_pages == 0
    with pytest.raises(ServerNotFoundError):
        get_server_details(db_session, 999999, ServerLogQuery())


def test_read_services_have_constant_query_counts(db_session, read_dataset, migrated_engine):
    statements = []

    def record(_connection, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(migrated_engine, "before_cursor_execute", record)
    try:
        for size in (1, 8):
            statements.clear()
            assert len(list_servers(db_session, ServerListQuery(page_size=size)).model_dump()["items"]) == size
            assert len(statements) == 2
            assert all(statement.startswith("SELECT") for statement in statements)
            assert "count(" in statements[0].lower() and "LIMIT" not in statements[0]
            assert "LIMIT" in statements[1] and "OFFSET" in statements[1]

        statements.clear()
        get_server_details(db_session, read_dataset[0][0]["id"], ServerLogQuery()).model_dump(mode="json")
        assert len(statements) == 3
        assert all(statement.startswith("SELECT") for statement in statements)
    finally:
        event.remove(migrated_engine, "before_cursor_execute", record)
