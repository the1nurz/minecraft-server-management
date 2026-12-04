import os
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src import seed
from src.database import SessionFactory
from src.models import Ban, Base, Player, Server, ServerLog, ServerSettings, User
from src.models import Session as PlaySession


EXPECTED_COUNTS = {
    "users": 5, "servers": 10, "server_settings": 10, "players": 30,
    "sessions": 150, "bans": 8, "server_logs": 100,
}


@pytest.fixture
def seed_engine(temporary_database, alembic):
    with temporary_database() as engine:
        alembic(engine, "upgrade", "head")
        yield engine


def snapshot(engine):
    with engine.connect() as connection:
        return {
            table.name: connection.execute(select(table).order_by(*table.primary_key.columns)).all()
            for table in Base.metadata.sorted_tables
        }


def test_seed_counts_and_eligibility(seed_engine):
    assert seed.seed_database(seed_engine) == EXPECTED_COUNTS
    assert {table: len(rows) for table, rows in snapshot(seed_engine).items()} == EXPECTED_COUNTS

    with SessionFactory(bind=seed_engine) as db:
        owners = {owner.id for owner in db.scalars(select(User))}
        servers = {server.id: server for server in db.scalars(select(Server))}
        players = {player.uuid for player in db.scalars(select(Player))}
        sessions = db.scalars(select(PlaySession)).all()
        bans = db.scalars(select(Ban)).all()
        logs = db.scalars(select(ServerLog)).all()
        settings = db.scalars(select(ServerSettings)).all()

        assert {server.owner_id for server in servers.values()} == owners
        assert {server.status for server in servers.values()} == {"online", "offline", "maintenance"}
        assert len({(server.host, server.port) for server in servers.values()}) == len(servers)
        assert all(server.host.endswith(".example.test") for server in servers.values())
        assert len({server.minecraft_version for server in servers.values()}) > 1
        assert len({server.max_players for server in servers.values()}) > 1
        assert Counter(setting.server_id for setting in settings) == dict.fromkeys(servers, 1)

        assert all(ban.server_id in servers and ban.player_uuid in players for ban in bans)
        assert all(log.server_id in servers for log in logs)
        assert all(session.server_id in servers and session.player_uuid in players for session in sessions)
        banned_at = {(ban.server_id, ban.player_uuid): ban.banned_at for ban in bans}
        active = [session for session in sessions if session.ended_at is None]
        history = [session for session in sessions if session.ended_at is not None]
        assert active and history
        active_pairs = {(session.server_id, session.player_uuid) for session in active}
        assert len(active_pairs) == len(active) and active_pairs.isdisjoint(banned_at)
        for server_id, count in Counter(session.server_id for session in active).items():
            assert servers[server_id].status == "online"
            assert count <= servers[server_id].max_players

        assert all(session.ended_at >= session.started_at for session in history)
        assert all(session.started_at < banned_at.get((session.server_id, session.player_uuid), seed.DEMO_AT)
                   for session in history)
        assert len({session.ended_at - session.started_at for session in history}) > 10
        assert len({(session.started_at.year, session.started_at.month) for session in history}) >= 2
        timestamps = (
            [session.started_at for session in sessions] + [session.ended_at for session in history]
            + [ban.banned_at for ban in bans] + [log.occurred_at for log in logs]
        )
        assert all(at.utcoffset() == timedelta(0) and at <= seed.DEMO_AT for at in timestamps)
        assert len({log.event_type for log in logs}) >= 5


def test_seed_cli_repeat_does_not_change_records(seed_engine):
    for expected_counts in (EXPECTED_COUNTS, dict.fromkeys(EXPECTED_COUNTS, 0)):
        result = subprocess.run(
            [sys.executable, "-m", "src.seed"], env={**os.environ, "POSTGRES_DB": seed_engine.url.database},
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        assert result.returncode == 0, result.stderr
        report = dict(line.split(": ", 1) for line in result.stdout.splitlines() if ": " in line)
        assert report == {table: str(count) for table, count in expected_counts.items()}
        if expected_counts == EXPECTED_COUNTS:
            original = snapshot(seed_engine)
        else:
            assert snapshot(seed_engine) == original


def test_seed_rolls_back_on_database_constraint_failure(seed_engine, monkeypatch):
    demo = seed._build_demo()
    demo[ServerLog][0].message = ""
    monkeypatch.setattr(seed, "_build_demo", lambda: demo)
    with pytest.raises(IntegrityError) as error:
        seed.seed_database(seed_engine)
    assert error.value.orig.diag.constraint_name == "ck_server_logs_message"
    assert all(not rows for rows in snapshot(seed_engine).values())


def test_seed_refuses_foreign_data(seed_engine):
    with SessionFactory(bind=seed_engine) as db, db.begin():
        db.add(User(username="existing_owner"))
    original = snapshot(seed_engine)

    with pytest.raises(seed.SeedConflictError):
        seed.seed_database(seed_engine)
    assert snapshot(seed_engine) == original


def test_seed_refuses_modified_demo_with_matching_counts(seed_engine):
    seed.seed_database(seed_engine)
    with SessionFactory(bind=seed_engine) as db, db.begin():
        db.scalar(select(User).where(User.username == "oak_mapper")).username = "external_owner"
    original = snapshot(seed_engine)

    with pytest.raises(seed.SeedConflictError):
        seed.seed_database(seed_engine)
    assert snapshot(seed_engine) == original


def test_seed_is_reproducible(seed_engine, temporary_database, alembic):
    seed.seed_database(seed_engine)
    with temporary_database() as other_engine:
        alembic(other_engine, "upgrade", "head")
        assert seed.seed_database(other_engine) == EXPECTED_COUNTS
        assert snapshot(other_engine) == snapshot(seed_engine)


def test_simultaneous_seeds_create_only_one_dataset(seed_engine):
    with ThreadPoolExecutor(max_workers=2) as pool:
        runs = [pool.submit(seed.seed_database, seed_engine) for _ in range(2)]
        created = [run.result(timeout=15) for run in runs]
    assert EXPECTED_COUNTS in created and dict.fromkeys(EXPECTED_COUNTS, 0) in created
    assert {table: len(rows) for table, rows in snapshot(seed_engine).items()} == EXPECTED_COUNTS
