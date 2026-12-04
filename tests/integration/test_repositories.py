from datetime import timedelta
from uuid import UUID

from src.models import Ban, Player, Server, ServerLog, ServerSettings, User
from src.models import Session as PlaySession
from src.repositories import (
    BanRepository,
    PlayerRepository,
    ServerLogRepository,
    ServerRepository,
    ServerSettingsRepository,
    SessionRepository,
    UserRepository,
)


def test_user_repository(db_session):
    users = UserRepository(db_session)
    first = users.add(User(username="alpha_owner"))
    second = users.add(User(username="beta_owner"))

    assert first.id < second.id
    assert users.get(first.id) is first
    assert users.get(-1) is None
    assert users.list() == [first, second]
    assert users.get_by_username("beta_owner") is second
    assert users.get_by_username("missing_owner") is None


def test_server_repository(db_session, user, server):
    servers = ServerRepository(db_session)
    second = servers.add(Server(
        owner=user, host=server.host, port=25566, minecraft_version="1.21.4", max_players=24,
    ))
    other_owner = UserRepository(db_session).add(User(username="other_owner"))
    third = servers.add(Server(
        owner=other_owner, host="other.example.test", minecraft_version="1.21.4", max_players=12,
    ))

    assert servers.get(second.id) is second
    assert servers.get(-1) is None
    assert servers.list() == [server, second, third]
    assert servers.get_by_address(server.host, 25565) is server
    assert servers.get_by_address(server.host, 25566) is second
    assert servers.get_by_address(server.host, 25567) is None
    assert servers.list_by_owner(user.id) == [server, second]
    assert servers.list_by_owner(-1) == []


def test_server_settings_repository(db_session, server):
    settings = ServerSettingsRepository(db_session)
    option = settings.add(ServerSettings(server=server, game_mode="creative"))

    assert option.server_id == server.id
    assert settings.get(server.id) is option
    assert settings.get(-1) is None
    assert settings.list() == [option]


def test_player_repository(db_session):
    players = PlayerRepository(db_session)
    second = players.add(Player(uuid=UUID(int=2), nickname="OtherPlayer"))
    first = players.add(Player(uuid=UUID(int=1), nickname="FirstPlayer"))

    assert players.get(first.uuid) is first
    assert players.get(UUID(int=3)) is None
    assert players.list() == [first, second]


def test_session_repository(db_session, server, player, started_at):
    server.status = "online"
    sessions = SessionRepository(db_session)
    first = sessions.add(PlaySession(
        server=server, player=player, started_at=started_at, ended_at=started_at + timedelta(minutes=15),
    ))
    assert sessions.get_active(server.id, player.uuid) is None
    active = sessions.add(PlaySession(server=server, player=player, started_at=started_at + timedelta(hours=1)))
    second = sessions.add(PlaySession(
        server=server, player=player, started_at=started_at, ended_at=started_at + timedelta(minutes=20),
    ))

    assert sessions.get(active.id) is active
    assert sessions.get(-1) is None
    assert sessions.list() == [first, active, second]
    assert sessions.get_active(server.id, player.uuid) is active
    assert sessions.get_active(-1, player.uuid) is None
    assert sessions.list_by_server(server.id) == [active, second, first]
    assert sessions.list_by_server(-1) == []


def test_ban_repository(db_session, server):
    players = PlayerRepository(db_session)
    other_player = players.add(Player(uuid=UUID(int=2), nickname="OtherPlayer"))
    first_player = players.add(Player(uuid=UUID(int=1), nickname="FirstPlayer"))
    bans = BanRepository(db_session)
    other_ban = bans.add(Ban(server=server, player=other_player, reason="Repeated spam"))
    first_ban = bans.add(Ban(server=server, player=first_player, reason="Griefing"))

    assert bans.get((server.id, first_player.uuid)) is first_ban
    assert bans.get((-1, first_player.uuid)) is None
    assert bans.get((server.id, UUID(int=3))) is None
    assert bans.list() == [first_ban, other_ban]
    assert bans.list_by_server(server.id) == [first_ban, other_ban]
    assert bans.list_by_server(-1) == []


def test_server_log_repository(db_session, server, started_at):
    logs = ServerLogRepository(db_session)
    first = logs.add(ServerLog(server=server, occurred_at=started_at, event_type="server_started", message="Started"))
    second = logs.add(ServerLog(server=server, occurred_at=started_at, event_type="player_joined", message="Joined"))

    assert logs.get(first.id) is first
    assert logs.get(-1) is None
    assert logs.list() == [first, second]
    assert logs.list_by_server(server.id) == [second, first]
    assert logs.list_by_server(-1) == []


def test_shared_transaction_rolls_back_every_repository(db_session, test_session_factory, started_at):
    owner = UserRepository(db_session).add(User(username="transaction_owner"))
    server = ServerRepository(db_session).add(Server(
        owner=owner, host="transaction.example.test", minecraft_version="1.21", max_players=8,
    ))
    ServerSettingsRepository(db_session).add(ServerSettings(server=server))
    player = PlayerRepository(db_session).add(Player(uuid=UUID(int=1), nickname="TestPlayer"))
    SessionRepository(db_session).add(PlaySession(
        server=server, player=player, started_at=started_at, ended_at=started_at + timedelta(minutes=10),
    ))
    BanRepository(db_session).add(Ban(server=server, player=player))
    ServerLogRepository(db_session).add(ServerLog(server=server, event_type="server_created", message="Test event"))

    repositories = (
        UserRepository, ServerRepository, ServerSettingsRepository, PlayerRepository,
        SessionRepository, BanRepository, ServerLogRepository,
    )
    assert all(len(repository(db_session).list()) == 1 for repository in repositories)
    with test_session_factory() as independent_session:
        assert all(repository(independent_session).list() == [] for repository in repositories)
    db_session.rollback()
    assert all(repository(db_session).list() == [] for repository in repositories)


def test_sessions_are_isolated_between_tests(db_session):
    assert UserRepository(db_session).list() == []
    assert ServerRepository(db_session).list() == []
