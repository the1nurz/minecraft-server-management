import sys
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from random import Random
from uuid import NAMESPACE_DNS, uuid5

from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import SQLAlchemyError

from src.database import SessionFactory, get_engine
from src.models import Ban, Base, Player, Server, ServerLog, ServerSettings, User
from src.models import Session as PlaySession


DEMO_AT = datetime(2026, 11, 30, 20, tzinfo=UTC)
WORLD_SPECS = (
    ("Survival World", "survival-world", "1.21.1", "online", 24, "survival", "normal"),
    ("SkyBlock Network", "skyblock-network", "1.21.4", "online", 40, "survival", "easy"),
    ("Creative Realm", "creative-realm", "1.21.5", "maintenance", 16, "creative", "peaceful"),
    ("Hardcore SMP", "hardcore-smp", "1.21.1", "online", 12, "survival", "hard"),
    ("Vanilla Adventure", "vanilla-adventure", "1.20.6", "offline", 18, "adventure", "normal"),
    ("BedWars Arena", "bedwars-arena", "1.21.4", "online", 64, "adventure", "normal"),
    ("Medieval Kingdom", "medieval-kingdom", "1.20.1", "offline", 32, "survival", "normal"),
    ("Prison Network", "prison-network", "1.21.5", "online", 50, "adventure", "easy"),
    ("Modded Survival", "modded-survival", "1.20.1", "maintenance", 14, "survival", "hard"),
    ("Technical Minecraft", "technical-minecraft", "1.21.1", "offline", 8, "creative", "peaceful"),
)
NICKNAMES = (
    "RedstoneFox", "AxolotlCraft", "PixelOak", "MossyBuilder", "EnderLantern", "QuartzRunner",
    "RiverCrafter", "LapisPilot", "BeeKeeperMC", "FrostBirch", "IronSpruce", "NetherScout",
    "CloudMiner", "TorchKeeper", "BirchKnight", "HoneyGolem", "CobbleCat", "MesaRider",
    "SculkScribe", "CaveCompass", "CoralCrafter", "FarlandFrog", "AmethystOwl", "CactusRails",
    "CopperCliff", "LanternMoth", "ObsidianOtter", "FernSailor", "PrismarinePug", "DuneSlime",
)
BAN_REASONS = (
    "Руйнування чужої бази", "Реклама в чаті", "Використання X-ray", "Образи в чаті",
    "Крадіжка ресурсів зі сховища", "Використання автоклікера", "Навмисний саботаж матчу",
    "Повторний спам командами",
)


class SeedConflictError(RuntimeError):
    pass


def _server_logs(
    server: Server, title: str, history: list[PlaySession], ban: Ban | None, opened_at: datetime
) -> list[ServerLog]:
    events = [
        (opened_at - timedelta(hours=2), "server_created", f"Створено сервер {title}"),
        (opened_at - timedelta(hours=1), "settings_updated", "Застосовано налаштування світу"),
        (opened_at, "status_changed", "Сервер відкрито для підключень"),
        (DEMO_AT - timedelta(hours=2), "status_changed", f"Поточний статус: {server.status}"),
    ]
    for session in history[:3]:
        nickname = session.player.nickname
        events.append((session.started_at, "player_connected", f"Підключився {nickname}"))
        events.append((session.ended_at, "player_disconnected", f"Відключився {nickname}"))
    if ban is not None:
        events[-1] = (ban.banned_at, "player_banned", f"Заблоковано {ban.player.nickname}: {ban.reason}")
    return [
        ServerLog(server=server, occurred_at=at, event_type=kind, message=message)
        for at, kind, message in sorted(events)
    ]


def _build_demo() -> dict[type[Base], Sequence[Base]]:
    random = Random(42)
    owners = [User(username=name) for name in ("oak_mapper", "quartz_smith", "brick_keeper", "moss_farmer", "river_scout")]
    players = [
        Player(uuid=uuid5(NAMESPACE_DNS, f"minecraft-demo.example.test/{nickname}"), nickname=nickname)
        for nickname in NICKNAMES
    ]
    servers: list[Server] = []
    settings: list[ServerSettings] = []
    sessions: list[PlaySession] = []
    bans: list[Ban] = []
    logs: list[ServerLog] = []
    opened_at = DEMO_AT - timedelta(days=65)

    for index, (title, slug, version, status, capacity, mode, difficulty) in enumerate(WORLD_SPECS):
        server = Server(
            owner=owners[index % len(owners)], host=f"{slug}.example.test", port=25565 + index % 3,
            minecraft_version=version, status=status, max_players=capacity,
        )
        servers.append(server)
        settings.append(ServerSettings(
            server=server, game_mode=mode, difficulty=difficulty,
            pvp_enabled=mode != "creative", whitelist_enabled=slug in {"hardcore-smp", "technical-minecraft"},
        ))
        ban = None
        blocked_player = None
        if index < len(BAN_REASONS):
            blocked_player = players[(index * 3 + 5) % len(players)]
            ban = Ban(
                server=server, player=blocked_player, reason=BAN_REASONS[index],
                banned_at=DEMO_AT - timedelta(hours=12) + timedelta(minutes=index * 15),
            )
            bans.append(ban)

        active_count = min(capacity, 2 + index % 2) if status == "online" else 0
        roster = [players[(index * 3 + offset) % len(players)] for offset in range(12)]
        history = []
        for number in range(15 - active_count):
            start = opened_at + timedelta(days=2 + number * 4 + index % 3, minutes=random.randrange(1440))
            history.append(PlaySession(
                server=server, player=random.choice(roster), started_at=start,
                ended_at=start + timedelta(minutes=random.randint(8, 180)),
            ))
        sessions.extend(history)
        available = [player for player in roster if player is not blocked_player]
        for position, player in enumerate(random.sample(available, active_count)):
            sessions.append(PlaySession(
                server=server, player=player, started_at=DEMO_AT - timedelta(minutes=12 + position * 17),
                ended_at=None,
            ))
        logs.extend(_server_logs(server, title, history, ban, opened_at))

    return {
        User: owners, Server: servers, ServerSettings: settings, Player: players,
        PlaySession: sessions, Ban: bans, ServerLog: logs,
    }


def _record_data(row: Base) -> tuple[object, ...]:
    # Natural keys keep the comparison independent of PostgreSQL identity sequences.
    values = [
        getattr(row, column.key) for column in row.__table__.columns
        if column.identity is None and not column.foreign_keys
    ]
    if isinstance(row, Server):
        values.append(row.owner.username)
    if isinstance(row, (ServerSettings, PlaySession, Ban, ServerLog)):
        values.extend((row.server.host, row.server.port))
    if isinstance(row, (PlaySession, Ban)):
        values.append(row.player.uuid)
    return tuple(values)


def seed_database(engine: Engine) -> dict[str, int]:
    demo = _build_demo()
    with SessionFactory(bind=engine) as db, db.begin():
        # Serialize seeds and prevent concurrent writes between the check and insert.
        tables = ", ".join(model.__tablename__ for model in demo)
        db.execute(text(f"LOCK TABLE {tables} IN SHARE ROW EXCLUSIVE MODE"))
        counts = {model: db.scalar(select(func.count()).select_from(model)) for model in demo}
        if not any(counts.values()):
            db.add_all(row for rows in demo.values() for row in rows)
            return {model.__tablename__: len(rows) for model, rows in demo.items()}

        if all(counts[model] == len(rows) for model, rows in demo.items()) and all(
            Counter(map(_record_data, db.scalars(select(model)))) == Counter(map(_record_data, rows))
            for model, rows in demo.items()
        ):
            return dict.fromkeys((model.__tablename__ for model in demo), 0)

        raise SeedConflictError("База містить сторонні або змінені дані. Наповнення скасовано.")


def main() -> int:
    try:
        created = seed_database(get_engine())
    except SeedConflictError as error:
        print(error, file=sys.stderr)
        return 1
    except (KeyError, ValueError, SQLAlchemyError):
        print("Не вдалося наповнити базу. Перевірте підключення та міграції Alembic.", file=sys.stderr)
        return 1

    if not any(created.values()):
        print("Демонстраційний набір уже існує. Змін немає.")
    for table, count in created.items():
        print(f"{table}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
