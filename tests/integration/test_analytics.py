import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.orm import sessionmaker

from src.database import get_db_session
from src.main import app
from src.models import Ban, Player, Server, ServerLog, ServerSettings, Session, User


PATH = "/analytics/top-players"
START = datetime(2026, 11, 1, tzinfo=UTC)
PERIOD = {"date_from": "2026-11-01T00:00:00Z", "date_to": "2026-11-01T01:00:00Z"}
ALPHA, BETA, GAMMA, DELTA = (UUID(int=index) for index in range(1, 5))


@pytest.fixture(scope="module")
def analytics_servers(migrated_engine):
    with sessionmaker(bind=migrated_engine).begin() as db:
        alpha_owner, beta_owner = User(username="alpha_owner"), User(username="beta_owner")
        servers = [Server(owner=owner, host=f"{host}.example.test", port=port, minecraft_version="1.21.4", max_players=8)
                   for owner, host, port in ((alpha_owner, "alpha", 25565), (beta_owner, "beta", 25566),
                                              (alpha_owner, "empty", 25565))]
        name_pairs = ((ALPHA, "Builder"), (BETA, "Zulu"), (GAMMA, "Alpha"), (DELTA, "Miner"))
        db.add_all([*servers, *(Player(uuid=key, nickname=name) for key, name in name_pairs)])
        db.flush()
        first, second, empty = (server.id for server in servers)

        def play(server_id, player, start, end):
            db.add(Session(server_id=server_id, player_uuid=player, started_at=START + timedelta(seconds=start),
                           ended_at=None if end is None else START + timedelta(seconds=end)))

        # [0, 3600) yields 600 + 120 + 60 + 3600 + 0.000002 seconds.
        for begin, end in [(300, 900), (-120, 120), (3540, 3900), (-600, 4200), (800.000001, 800.000003)]:
            play(first, ALPHA, begin, end)
        play(first, BETA, 0, 1800)
        play(first, GAMMA, 120, 1920)
        # Touching the boundaries, outside, zero duration and active.
        for begin, end in [(-10, 0), (3600, 3610), (-200, -100), (3700, 3800), (100, 100), (500, None)]:
            play(first, DELTA, begin, end)
        play(first, ALPHA, 100, 100)
        play(second, BETA, 10, 130)
        play(second, BETA, 200, 380)
        play(second, ALPHA, 100, 1000)
        play(second, DELTA, 0, 1500)
        db.add_all([ServerSettings(server_id=first), Ban(server_id=first, player_uuid=ALPHA)])
        db.add_all(ServerLog(server_id=first, event_type="example", message=f"Log {index}") for index in range(3))
        return first, second, empty


@pytest.fixture
def analytics_client(migrated_engine, monkeypatch):
    sessions = sessionmaker(bind=migrated_engine)

    def connection():
        with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_session, connection)
    with TestClient(app) as client:
        yield client


def get_report(client, **overrides):
    response = client.get(PATH, params={**PERIOD, **overrides})
    assert response.status_code == 200, response.text
    return response.json()


def test_analytics_aggregates_clipped_sessions_and_ranks_per_server(analytics_client, analytics_servers):
    first, second, _ = analytics_servers
    result = get_report(analytics_client)
    assert {key: value for key, value in result.items() if key != "items"} == {
        **PERIOD, "top_n": 5, "min_sessions": 1,
    }
    assert result["items"][0] == {
        "server_id": first, "host": "alpha.example.test", "port": 25565, "owner_username": "alpha_owner",
        "player_uuid": str(ALPHA), "nickname": "Builder", "session_count": 5,
        "total_playtime_seconds": 4380.000002, "average_session_seconds": 876.0, "rank": 1,
    }
    columns = ("server_id", "rank", "player_uuid", "session_count", "total_playtime_seconds", "average_session_seconds")
    assert [tuple(item[key] for key in columns) for item in result["items"]] == [
        (first, 1, str(ALPHA), 5, 4380.000002, 876.0),
        (first, 2, str(BETA), 1, 1800.0, 1800.0),
        (first, 3, str(GAMMA), 1, 1800.0, 1800.0),
        (second, 1, str(DELTA), 1, 1500.0, 1500.0),
        (second, 2, str(ALPHA), 1, 900.0, 900.0),
        (second, 3, str(BETA), 2, 300.0, 150.0),
    ]
    assert all((row["owner_username"], row["port"]) == ("beta_owner", 25566) for row in result["items"][3:])
    assert get_report(analytics_client) == result


def test_top_n_is_applied_to_each_server(analytics_client, analytics_servers):
    first, second, _ = analytics_servers
    result = get_report(analytics_client, top_n=2)["items"]
    assert [(row["server_id"], row["rank"], row["player_uuid"]) for row in result] == [
        (first, 1, str(ALPHA)), (first, 2, str(BETA)), (second, 1, str(DELTA)), (second, 2, str(ALPHA)),
    ]


def test_having_filters_players_before_cutoff_and_rank(analytics_client, analytics_servers):
    first, second, _ = analytics_servers
    result = get_report(analytics_client, top_n=1, min_sessions=2)["items"]
    assert [(row["server_id"], row["rank"], row["player_uuid"]) for row in result] == [
        (first, 1, str(ALPHA)), (second, 1, str(BETA)),
    ]
    assert get_report(analytics_client, min_sessions=2**63 - 1)["items"] == []


def test_server_filter_scopes_report_and_keeps_empty_existing_server_distinct(analytics_client, analytics_servers):
    _, second, empty = analytics_servers
    result = get_report(analytics_client, server_id=second)["items"]
    assert [row["server_id"] for row in result] == [second, second, second]
    assert get_report(analytics_client, server_id=empty)["items"] == []
    assert get_report(analytics_client, server_id=second, min_sessions=10)["items"] == []
    response = analytics_client.get(PATH, params={**PERIOD, "server_id": 2**63 - 1})
    assert response.status_code == 404 and response.json() == {"detail": "Сервер не знайдено."}


def test_dates_are_normalized_before_comparison(analytics_client, analytics_servers):
    assert get_report(analytics_client, date_from="2026-11-01T03:00:00+03:00", date_to="2026-10-31T20:00:00-05:00") == (
        get_report(analytics_client)
    )


def test_missing_playtime_returns_success(analytics_client, analytics_servers):
    result = get_report(analytics_client, date_from="2050-01-01T00:00:00Z", date_to="2050-01-02T00:00:00Z")
    assert result["items"] == []


@pytest.mark.parametrize("bad_params", [
    {"server_id": 0}, {"server_id": -1}, {"server_id": "abc"}, {"server_id": 2**63},
    {"top_n": 0}, {"top_n": 101}, {"top_n": 2.5}, {"top_n": 2**63},
    {"min_sessions": 0}, {"min_sessions": -1}, {"min_sessions": 2**63},
    {"date_from": None}, {"date_to": None}, {"date_from": "bad"}, {"date_to": "2026-02-29T01:00:00Z"},
    {"date_from": "2026-11-01T00:00:00"}, {"date_to": "2026-11-01"}, {"date_from": "1793491200"},
    {"date_from": "2026-11-01T01:00:00Z"}, {"date_from": "2026-11-01T03:00:00+02:00"},
    {"date_from": "2026-11-02T00:00:00Z"}, {"date_from": "0001-01-01T00:00:00+01:00"},
    {"unexpected": "parameter"},
])
def test_analytics_rejects_invalid_parameters(analytics_client, bad_params):
    params = {key: value for key, value in {**PERIOD, **bad_params}.items() if value is not None}
    response = analytics_client.get(PATH, params=params)
    assert response.status_code == 422 and response.json()["detail"]


def test_report_uses_one_statement_even_for_empty_or_missing_server(analytics_client, analytics_servers, migrated_engine):
    first, _, empty = analytics_servers
    statements = []

    def capture(_connection, _cursor, statement, parameters, _context, _many):
        statements.append((statement, parameters))

    event.listen(migrated_engine, "before_cursor_execute", capture)
    try:
        for filters, code in [({}, 200), ({"server_id": first}, 200), ({"server_id": empty}, 200),
                              ({"server_id": 999999}, 404)]:
            statements.clear()
            assert analytics_client.get(PATH, params={**PERIOD, **filters}).status_code == code
            assert len(statements) == 1
            sql, bound = statements[0]
            assert sql.lstrip().startswith("WITH clipped") and "FOR UPDATE" not in sql
            assert bound["server_id"] == filters.get("server_id")
            assert bound["date_from"] == START
    finally:
        event.remove(migrated_engine, "before_cursor_execute", capture)


def test_deleted_server_is_removed_from_report(gameplay_client, gameplay_records, creation_sessions):
    server_id = gameplay_records.server_id
    long_start = datetime(1000, 1, 1, tzinfo=UTC)
    long_end = datetime(2000, 1, 1, 0, 0, 0, 1, tzinfo=UTC)
    with creation_sessions.begin() as db:
        db.get(Server, server_id).status = "offline"
        db.add_all([
            Session(server_id=server_id, player_uuid=gameplay_records.player_uuid, started_at=START,
                    ended_at=START + timedelta(minutes=5)),
            Session(server_id=server_id, player_uuid=gameplay_records.player_uuid, started_at=long_start,
                    ended_at=long_end),
        ])
    assert get_report(gameplay_client, server_id=server_id)["items"][0]["total_playtime_seconds"] == 300
    response = gameplay_client.get(PATH, params={
        "server_id": server_id, "date_from": long_start.isoformat(), "date_to": long_end.isoformat(),
    })
    assert response.status_code == 200
    seconds = json.loads(response.text, parse_float=Decimal)["items"][0]
    expected = Decimal((long_end - long_start).days * 86400) + Decimal("0.000001")
    assert seconds["total_playtime_seconds"] == seconds["average_session_seconds"] == expected
    assert gameplay_client.delete(f"/servers/{server_id}").status_code == 204
    assert get_report(gameplay_client)["items"] == []
    assert gameplay_client.get(PATH, params={**PERIOD, "server_id": server_id}).status_code == 404


def test_postgres_errors_return_generic_500(gameplay_client, creation_sessions):
    with creation_sessions.begin() as db:
        db.execute(text("ALTER TABLE sessions RENAME TO test_sessions_unavailable"))
    response = gameplay_client.get(PATH, params=PERIOD)
    assert response.status_code == 500 and response.json() == {"detail": "Внутрішня помилка сервера."}
