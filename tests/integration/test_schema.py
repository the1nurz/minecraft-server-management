import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint, create_engine, delete, inspect, select, text
from sqlalchemy.exc import IntegrityError

from src.database import SessionFactory, get_database_url
from src.models import Ban, Base, Player, Server, ServerLog, ServerSettings, Session, User


TABLES = {"users", "servers", "server_settings", "players", "sessions", "bans", "server_logs"}
STARTED_AT = datetime(2026, 1, 1, tzinfo=UTC)


@contextmanager
def temporary_database():
    if os.getenv("RUN_MIGRATION_TESTS") != "1":
        pytest.skip("Set RUN_MIGRATION_TESTS=1 to create an isolated PostgreSQL database")

    url = get_database_url()
    name = f"minecraft_migration_test_{uuid4().hex}"
    admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    test_engine = create_engine(url.set(database=name))
    try:
        with admin_engine.connect() as admin:
            admin.exec_driver_sql(f'CREATE DATABASE "{name}"')
            try:
                yield test_engine
            finally:
                test_engine.dispose()
                admin.exec_driver_sql(f'DROP DATABASE "{name}"')
    finally:
        admin_engine.dispose()


def alembic(engine, *args):
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(Path("alembic.ini").resolve()), *args],
        env={**os.environ, "POSTGRES_DB": engine.url.database},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr.replace(os.environ["POSTGRES_PASSWORD"], "[redacted]")
    return result.stdout.strip()


def assert_schema(engine):
    inspector = inspect(engine)
    assert set(inspector.get_table_names()) == TABLES | {"alembic_version"}
    for table in Base.metadata.sorted_tables:
        columns = {column["name"]: column for column in inspector.get_columns(table.name)}
        assert list(columns) == table.columns.keys()
        for expected in table.columns:
            actual = columns[expected.name]
            assert actual["nullable"] == expected.nullable
            assert actual["type"].compile(dialect=engine.dialect) == expected.type.compile(dialect=engine.dialect)
            if expected.identity is not None:
                assert actual["identity"]["always"] is True
            else:
                assert "identity" not in actual
        assert inspector.get_pk_constraint(table.name)["constrained_columns"] == list(table.primary_key.columns.keys())

        foreign_keys = {
            (fk["constrained_columns"][0], fk["referred_table"], fk["referred_columns"][0],
             fk["options"].get("ondelete"), fk["options"].get("onupdate"))
            for fk in inspector.get_foreign_keys(table.name)
        }
        assert foreign_keys == {
            (fk.parent.name, fk.column.table.name, fk.column.name, fk.ondelete, fk.onupdate)
            for fk in table.foreign_keys
        }
        assert {tuple(uq["column_names"]) for uq in inspector.get_unique_constraints(table.name)} == {
            tuple(constraint.columns.keys())
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        assert {check["name"] for check in inspector.get_check_constraints(table.name)} == {
            constraint.name for constraint in table.constraints if isinstance(constraint, CheckConstraint)
        }

    extra_indexes = {
        index["name"] for table in TABLES for index in inspector.get_indexes(table)
        if not index.get("duplicates_constraint")
    }
    expected_indexes = {
        "idx_servers_status_id": "USING btree (status, id)",
        "idx_sessions_server_started_id": "USING btree (server_id, started_at DESC, id DESC)",
        "idx_server_logs_server_occurred_id": "USING btree (server_id, occurred_at DESC, id DESC)",
        "uq_sessions_active_server_player": "USING btree (server_id, player_uuid) WHERE (ended_at IS NULL)",
    }
    assert extra_indexes == expected_indexes.keys()
    with engine.connect() as connection:
        definitions = dict(connection.execute(text(
            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'"
        )).tuples().all())
    for name, definition in expected_indexes.items():
        assert definition in definitions[name]
    assert definitions["uq_sessions_active_server_player"].startswith("CREATE UNIQUE INDEX ")


def test_alembic_upgrade_downgrade_and_repeat():
    with temporary_database() as engine:
        assert inspect(engine).get_table_names() == []
        alembic(engine, "upgrade", "head")
        assert_schema(engine)
        assert "0001 (head)" in alembic(engine, "current")
        assert "No new upgrade operations detected" in alembic(engine, "check")

        alembic(engine, "downgrade", "base")
        assert set(inspect(engine).get_table_names()) == {"alembic_version"}
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM alembic_version")) == 0

        alembic(engine, "upgrade", "head")
        assert_schema(engine)
        assert "No new upgrade operations detected" in alembic(engine, "check")

        with engine.begin() as connection:
            owner_id = connection.scalar(User.__table__.insert().values(username="migration_probe").returning(User.id))
        alembic(engine, "upgrade", "head")
        with engine.connect() as connection:
            assert connection.execute(select(User.id, User.username)).all() == [(owner_id, "migration_probe")]
            assert connection.scalars(text("SELECT version_num FROM alembic_version")).all() == ["0001"]


@pytest.fixture(scope="module")
def migrated_engine():
    with temporary_database() as engine:
        alembic(engine, "upgrade", "head")
        yield engine


@pytest.fixture
def records(migrated_engine):
    with SessionFactory(bind=migrated_engine) as db:
        owner = User(username="test_owner")
        server = Server(owner=owner, host="play.example.test", minecraft_version="1.21", max_players=8)
        player = Player(uuid=uuid4(), nickname="TestPlayer")
        db.add_all([
            ServerSettings(server=server),
            Session(server=server, player=player, started_at=STARTED_AT),
            Ban(server=server, player=player),
            ServerLog(server=server, event_type="server_created", message="Test event"),
        ])
        db.flush()
        yield db, server, player


def test_orm_relationships_and_defaults(records):
    db, server, player = records
    db.expire_all()

    assert server.owner.servers == [server]
    assert server.port == 25565 and server.status == "offline"
    assert server.settings is not None
    assert server.settings.server_id == server.id and server.settings.server is server
    assert server.settings.game_mode == "survival" and server.settings.difficulty == "normal"
    assert server.settings.pvp_enabled is True and server.settings.whitelist_enabled is False
    active = server.sessions[0]
    assert active.server is server and active.player is player and player.sessions == [active]
    assert active.started_at == STARTED_AT and active.ended_at is None
    ban = db.get(Ban, (server.id, player.uuid))
    assert server.bans == player.bans == [ban]
    assert ban.server is server and ban.player is player
    assert ban.reason is None and ban.banned_at.utcoffset() is not None
    assert server.logs[0].server is server and server.logs[0].occurred_at.utcoffset() is not None


def test_partial_index_allows_finished_sessions(records):
    db, server, player = records
    db.add_all([
        Session(server=server, player=player, started_at=STARTED_AT, ended_at=STARTED_AT),
        Session(server=server, player=player, started_at=STARTED_AT, ended_at=STARTED_AT + timedelta(minutes=1)),
    ])
    db.flush()
    assert len(server.sessions) == 3


@pytest.mark.parametrize(
    ("table", "changes", "constraint"),
    [
        ("players", {}, "players_pkey"),
        ("users", {}, "uq_users_username"),
        ("servers", {}, "uq_servers_host_port"),
        ("servers", {"port": 0}, "ck_servers_port"),
        ("servers", {"port": 65536}, "ck_servers_port"),
        ("servers", {"status": "starting"}, "ck_servers_status"),
        ("servers", {"max_players": 0}, "ck_servers_max_players"),
        ("sessions", {"ended_at": STARTED_AT - timedelta(seconds=1)}, "ck_sessions_interval"),
        ("sessions", {}, "uq_sessions_active_server_player"),
        ("servers", {"owner_id": -1, "host": "other.example.test"}, "servers_owner_id_fkey"),
        ("sessions", {"server_id": -1}, "sessions_server_id_fkey"),
        ("bans", {"player_uuid": uuid4()}, "bans_player_uuid_fkey"),
        ("bans", {}, "bans_pkey"),
        ("server_settings", {}, "server_settings_pkey"),
        ("users", {"username": "Uppercase"}, "ck_users_username"),
        ("servers", {"host": "bad host"}, "ck_servers_host"),
        ("servers", {"minecraft_version": " "}, "ck_servers_minecraft_version"),
        ("server_settings", {"game_mode": "invalid"}, "ck_server_settings_game_mode"),
        ("server_settings", {"difficulty": "invalid"}, "ck_server_settings_difficulty"),
        ("players", {"uuid": uuid4(), "nickname": " "}, "ck_players_nickname"),
        ("bans", {"reason": " "}, "ck_bans_reason"),
        ("server_logs", {"event_type": " "}, "ck_server_logs_event_type"),
        ("server_logs", {"message": " "}, "ck_server_logs_message"),
    ],
    ids=[
        "duplicate-uuid", "duplicate-username", "duplicate-host-port", "port-too-low", "port-too-high",
        "invalid-status", "invalid-capacity", "invalid-session-interval", "duplicate-active-session",
        "missing-owner", "missing-server", "missing-player", "duplicate-ban", "duplicate-server-settings",
        "invalid-username", "invalid-host", "empty-version", "invalid-mode", "invalid-difficulty",
        "empty-nickname", "empty-ban-reason", "empty-log-type", "empty-log-message",
    ],
)
def test_rejects_invalid_records(records, table, changes, constraint):
    db, server, player = records
    values = {
        "users": {"username": server.owner.username},
        "players": {"uuid": player.uuid, "nickname": player.nickname},
        "servers": {"owner_id": server.owner_id, "host": server.host, "minecraft_version": "1.21", "max_players": 8},
        "sessions": {"server_id": server.id, "player_uuid": player.uuid, "started_at": STARTED_AT},
        "bans": {"server_id": server.id, "player_uuid": player.uuid},
        "server_settings": {"server_id": server.id},
        "server_logs": {"server_id": server.id, "event_type": "server_created", "message": "Test event"},
    }[table]
    with pytest.raises(IntegrityError) as error:
        db.execute(Base.metadata.tables[table].insert().values(values | changes))
    assert error.value.orig.diag.constraint_name == constraint


@pytest.mark.parametrize("using_orm", [False, True], ids=["postgresql", "orm"])
def test_server_delete_cascades(records, using_orm):
    db, server, player = records
    server_id, owner_id, player_id = server.id, server.owner_id, player.uuid
    if using_orm:
        assert server.settings and server.sessions and server.bans and server.logs
        db.delete(server)
        db.flush()
    else:
        db.execute(delete(Server).where(Server.id == server_id))

    for model in (ServerSettings, Session, Ban, ServerLog):
        assert db.scalar(select(model).where(model.server_id == server_id)) is None
    assert db.scalar(select(User.id).where(User.id == owner_id)) == owner_id
    assert db.scalar(select(Player.uuid).where(Player.uuid == player_id)) == player_id
