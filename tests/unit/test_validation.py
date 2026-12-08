from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

import pytest
from pydantic import ValidationError

from src.schemas.analytics import TopPlayersQuery
from src.schemas.player import BanCreate, LeaveRequest, PlayerCreate
from src.schemas.server import ServerCreate, ServerListQuery, ServerLogQuery, ServerStatusUpdate


SERVER = {
    "owner_id": 1,
    "host": "example.test",
    "minecraft_version": " 1.21.4 ",
    "max_players": 24,
}
PLAYER = UUID("63444056-ce6f-4469-9e68-c1ee5e05dc84")
PERIOD = {"date_from": "2026-11-01T03:00:00+03:00", "date_to": "2026-11-01T01:00:00Z"}


@pytest.mark.parametrize(("host", "expected"), [
    ("  PLAY.Example.TEST.  ", "play.example.test"),
    ("BÜCHER.example", "xn--bcher-kva.example"),
    ("[2001:0DB8:0:0:0:0:0:1]", "2001:db8::1"),
    ("192.0.2.7.", "192.0.2.7"),
])
def test_server_address_and_version_are_normalized(host, expected):
    payload = ServerCreate.model_validate({**SERVER, "host": host})
    assert payload.host == expected
    assert payload.minecraft_version == "1.21.4"


@pytest.mark.parametrize("host", [
    "999.0.2.7", "x" * 64 + ".example", "fe80::1%eth0", "   ",
])
def test_invalid_server_addresses_are_rejected(host):
    with pytest.raises(ValidationError) as error:
        ServerCreate.model_validate({**SERVER, "host": host})
    assert error.value.errors()[0]["loc"] == ("host",)


@pytest.mark.parametrize(("port", "capacity", "mode", "difficulty"), [
    (1, 1, "survival", "peaceful"),
    (65535, 2**31 - 1, "creative", "easy"),
    (25565, 4, "adventure", "normal"),
    (25566, 8, "spectator", "hard"),
])
def test_server_settings_accept_supported_options_and_boundaries(port, capacity, mode, difficulty):
    payload = ServerCreate.model_validate({
        **SERVER, "port": port, "max_players": capacity,
        "settings": {"game_mode": mode, "difficulty": difficulty},
    })
    assert (payload.port, payload.max_players) == (port, capacity)
    assert (payload.settings.game_mode, payload.settings.difficulty) == (mode, difficulty)


@pytest.mark.parametrize(("fields", "location"), [
    ({"port": 0}, ("port",)),
    ({"port": 65536}, ("port",)),
    ({"port": "25565"}, ("port",)),
    ({"max_players": 0}, ("max_players",)),
    ({"max_players": 2**31}, ("max_players",)),
    ({"minecraft_version": "1.21\x00"}, ("minecraft_version",)),
    ({"settings": {"game_mode": "hardcore"}}, ("settings", "game_mode")),
    ({"settings": {"difficulty": "legendary"}}, ("settings", "difficulty")),
])
def test_invalid_server_fields_report_the_field(fields, location):
    with pytest.raises(ValidationError) as error:
        ServerCreate.model_validate({**SERVER, **fields})
    assert error.value.errors()[0]["loc"] == location


@pytest.mark.parametrize("status", ["online", "offline", "maintenance"])
def test_status_update_accepts_supported_status(status):
    assert ServerStatusUpdate(status=status).model_dump() == {"status": status}


def test_status_update_requires_an_exact_status():
    with pytest.raises(ValidationError) as error:
        ServerStatusUpdate(status=" Online ")
    assert error.value.errors()[0]["type"] == "literal_error"


def test_list_query_retains_sort_and_trims_filters():
    query = ServerListQuery(
        page=2, page_size=100, sort_by="host", sort_order="desc",
        search="  %_ /  ", minecraft_version=" 1.21.4 ",
    )
    assert (query.page, query.page_size, query.sort_by, query.sort_order) == (2, 100, "host", "desc")
    assert (query.search, query.minecraft_version) == ("%_ /", "1.21.4")
    assert ServerLogQuery(event_type="  server_created ").event_type == "server_created"


@pytest.mark.parametrize(("field", "value"), [
    ("page", 0), ("page_size", 101), ("sort_by", "owner_username"),
    ("sort_order", "DESC"), ("search", "x\x00y"), ("min_players", 2**31),
])
def test_invalid_list_filters_report_the_field(field, value):
    with pytest.raises(ValidationError) as error:
        ServerListQuery.model_validate({field: value})
    assert error.value.errors()[0]["loc"] == (field,)


def test_player_fields_trim_text_and_preserve_uuid():
    player = PlayerCreate(uuid=str(PLAYER).upper(), nickname="  The Miner  ")
    assert player.model_dump() == {"uuid": PLAYER, "nickname": "The Miner"}
    assert BanCreate(player_uuid=PLAYER, reason="  Griefing ").reason == "Griefing"
    leave = LeaveRequest(player_uuid=PLAYER, session_id=2**63 - 1)
    assert (leave.player_uuid, leave.session_id) == (PLAYER, 2**63 - 1)


@pytest.mark.parametrize(("schema", "fields", "field"), [
    (PlayerCreate, {"uuid": "invalid", "nickname": "Miner"}, "uuid"),
    (PlayerCreate, {"uuid": PLAYER, "nickname": "  "}, "nickname"),
    (PlayerCreate, {"uuid": PLAYER, "nickname": "Miner\x00"}, "nickname"),
    (BanCreate, {"player_uuid": PLAYER, "reason": "  "}, "reason"),
    (LeaveRequest, {"player_uuid": PLAYER, "session_id": "1"}, "session_id"),
    (LeaveRequest, {"player_uuid": PLAYER, "session_id": 2**63}, "session_id"),
])
def test_invalid_player_fields_report_the_field(schema, fields, field):
    with pytest.raises(ValidationError) as error:
        schema.model_validate(fields)
    assert error.value.errors()[0]["loc"] == (field,)


def test_analytics_query_accepts_aware_python_datetime_and_preserves_numeric_bounds():
    end = datetime(2026, 10, 31, 20, tzinfo=timezone(timedelta(hours=-5)))
    query = TopPlayersQuery(
        date_from=PERIOD["date_from"], date_to=end,
        top_n=100, min_sessions=2**63 - 1, server_id=2**63 - 1,
    )
    assert query.date_from == datetime(2026, 11, 1, tzinfo=UTC)
    assert query.date_to == datetime(2026, 11, 1, 1, tzinfo=UTC)
    assert query.date_from.tzinfo is query.date_to.tzinfo is UTC
    assert (query.top_n, query.min_sessions, query.server_id) == (100, 2**63 - 1, 2**63 - 1)


@pytest.mark.parametrize(("fields", "location"), [
    ({"date_from": "2026-11-01T00:00:00"}, ("date_from",)),
    ({"date_from": "2026-11-01T03:00:00+02:00"}, ()),
    ({"top_n": 101}, ("top_n",)),
    ({"min_sessions": 0}, ("min_sessions",)),
    ({"min_sessions": 2**63}, ("min_sessions",)),
])
def test_analytics_rejects_invalid_period_or_numeric_limit(fields, location):
    with pytest.raises(ValidationError) as error:
        TopPlayersQuery.model_validate({**PERIOD, **fields})
    assert error.value.errors()[0]["loc"] == location
