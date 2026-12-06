import os
import re
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from src.database import get_database_url, get_db_session
from src.main import app
from src.models import Ban, Player, Server, ServerLog, ServerSettings, Session, User


TEST_DATABASE_NAME = re.compile(r"minecraft_migration_test_[0-9a-f]{32}")
DATABASE_OID = text("SELECT oid FROM pg_database WHERE datname = :name")


def _check_database_name(name: str, main_database: str) -> None:
    if not TEST_DATABASE_NAME.fullmatch(name) or name == main_database:
        raise RuntimeError("The database is not an isolated test database")


@pytest.fixture(scope="module")
def temporary_database():
    @contextmanager
    def create():
        if os.getenv("RUN_MIGRATION_TESTS") != "1":
            pytest.skip("Set RUN_MIGRATION_TESTS=1 to create isolated PostgreSQL test databases")

        url = get_database_url()
        name = f"minecraft_migration_test_{uuid4().hex}"
        _check_database_name(name, url.database)
        admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
        test_engine = create_engine(url.set(database=name))
        try:
            with admin_engine.connect() as admin:
                admin.exec_driver_sql(f'CREATE DATABASE "{name}" TEMPLATE template0')
                created_oid = admin.scalar(DATABASE_OID, {"name": name})
                try:
                    with test_engine.connect() as connection:
                        if connection.scalar(text("SELECT current_database()")) != name:
                            raise RuntimeError("Unexpected PostgreSQL connection target")
                    yield test_engine
                finally:
                    test_engine.dispose()
                    _check_database_name(name, url.database)
                    if created_oid is None or admin.scalar(DATABASE_OID, {"name": name}) != created_oid:
                        raise RuntimeError("The database was not created by this test fixture")
                    admin.exec_driver_sql(f'DROP DATABASE "{name}"')
        finally:
            admin_engine.dispose()

    return create


@pytest.fixture(scope="module")
def alembic():
    def run(engine, *args):
        name = engine.url.database
        _check_database_name(name, get_database_url().database)
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", str(Path("alembic.ini").resolve()), *args],
            env={**os.environ, "POSTGRES_DB": name}, capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, result.stderr.replace(os.environ["POSTGRES_PASSWORD"], "[redacted]")
        return result.stdout.strip()

    return run


@pytest.fixture(scope="module")
def migrated_engine(temporary_database, alembic):
    with temporary_database() as engine:
        alembic(engine, "upgrade", "head")
        yield engine


@pytest.fixture(scope="module")
def test_session_factory(migrated_engine):
    return sessionmaker(bind=migrated_engine)


@pytest.fixture
def db_session(test_session_factory):
    with test_session_factory() as db:
        try:
            yield db
        finally:
            db.rollback()


@pytest.fixture
def user(db_session):
    owner = User(username="test_owner")
    db_session.add(owner)
    db_session.flush()
    return owner


@pytest.fixture
def server(db_session, user):
    instance = Server(owner=user, host="play.example.test", minecraft_version="1.21", max_players=8)
    db_session.add(instance)
    db_session.flush()
    return instance


@pytest.fixture
def server_settings(db_session, server):
    settings = ServerSettings(server=server)
    db_session.add(settings)
    db_session.flush()
    return settings


@pytest.fixture
def player(db_session):
    instance = Player(uuid=uuid4(), nickname="TestPlayer")
    db_session.add(instance)
    db_session.flush()
    return instance


@pytest.fixture
def started_at():
    return datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def play_session(db_session, server, player, started_at):
    record = Session(server=server, player=player, started_at=started_at)
    db_session.add(record)
    db_session.flush()
    return record


@pytest.fixture
def ban(db_session, server, player):
    record = Ban(server=server, player=player)
    db_session.add(record)
    db_session.flush()
    return record


@pytest.fixture
def server_log(db_session, server):
    record = ServerLog(server=server, event_type="server_created", message="Test event")
    db_session.add(record)
    db_session.flush()
    return record


@pytest.fixture
def creation_sessions(temporary_database, alembic):
    # Creation commits, so each test gets a database it can safely discard.
    with temporary_database() as engine:
        alembic(engine, "upgrade", "head")
        yield sessionmaker(bind=engine)


@pytest.fixture
def committed_owner_id(creation_sessions):
    with creation_sessions.begin() as db:
        owner = User(username="creation_owner")
        db.add(owner)
        db.flush()
        return owner.id


@pytest.fixture(scope="module")
def read_dataset(test_session_factory):
    with test_session_factory.begin() as db:
        owners = [User(username="read_owner"), User(username="other_owner")]
        db.add_all(owners)
        db.flush()
        specs = [
            ("alpha",       0, 25565, "1.21.1", "online",      30, "survival", "normal"),
            ("beta",        1, 25565, "1.20.1", "offline",     10, "creative", "peaceful"),
            ("gamma",       0, 25566, "1.21.1", "online",      30, "creative", "hard"),
            ("delta",       1, 25565, "1.21.4", "maintenance", 20, "survival", "hard"),
            ("second-alpha-realm", 1, 25566, "1.21.4", "online", 30, "survival", "normal"),
            ("epsilon",     0, 25565, "1.20.1", "offline",     10, "adventure", "easy"),
            ("zeta",        0, 25566, "1.21.1", "online",      30, "survival", "normal"),
            ("legacy",      1, 25565, "1.21.4", "offline",      4, None, None),
        ]
        servers = []
        for host, owner, port, version, status, capacity, mode, difficulty in specs:
            server = Server(
                owner_id=owners[owner].id, host=f"{host}.example.test", port=port,
                minecraft_version=version, status=status, max_players=capacity,
            )
            db.add(server)
            if mode is not None:
                db.add(ServerSettings(server=server, game_mode=mode, difficulty=difficulty))
            db.flush()
            servers.append({
                "id": server.id, "host": server.host, "owner_id": server.owner_id,
                "port": port, "minecraft_version": version, "status": status, "max_players": capacity,
            })

        base = datetime(2026, 12, 1, tzinfo=UTC)
        logs = [
            ServerLog(server_id=servers[0]["id"], occurred_at=base + timedelta(minutes=index // 2),
                      event_type="status_changed" if index % 3 == 0 else "player_joined", message=f"Event {index}")
            for index in range(12)
        ]
        db.add_all(logs)
        db.add(ServerLog(server_id=servers[1]["id"], occurred_at=base, event_type="status_changed", message="Other"))
        db.flush()
        return servers, [(log.id, log.event_type) for log in reversed(logs)]


@dataclass(frozen=True)
class GameplayRecords:
    server_id: int
    other_server_id: int
    player_uuid: UUID
    other_player_uuid: UUID


@pytest.fixture
def gameplay_records(creation_sessions):
    with creation_sessions.begin() as db:
        owner = User(username="gameplay_owner")
        servers = [
            Server(owner=owner, host=f"{host}.example.test", minecraft_version="1.21.4", status="online", max_players=1)
            for host in ("gameplay", "other-gameplay")
        ]
        players = [Player(uuid=uuid4(), nickname=nickname) for nickname in ("Builder", "Miner")]
        db.add_all([*servers, *players])
        db.flush()
        return GameplayRecords(servers[0].id, servers[1].id, players[0].uuid, players[1].uuid)


@pytest.fixture
def gameplay_client(creation_sessions, monkeypatch):
    def override_db():
        with creation_sessions() as db:
            yield db

    with monkeypatch.context() as patch:
        patch.setitem(app.dependency_overrides, get_db_session, override_db)
        with TestClient(app) as client:
            yield client
