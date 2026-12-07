from uuid import UUID

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.orm import Session

from src.models import Ban, Base, Player, Server, ServerLog, ServerSettings, User
from src.models import Session as PlaySession
from src.schemas.server import ServerListQuery


type ServerWithDetails = tuple[Server, User, ServerSettings | None]
SERVER_SORT_COLUMNS = {
    "id": Server.id,
    "host": Server.host,
    "port": Server.port,
    "status": Server.status,
    "max_players": Server.max_players,
    "minecraft_version": Server.minecraft_version,
}


class _Repository[Record: Base, Key]:
    model: type[Record]

    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, key: Key) -> Record | None:
        return self.db.get(self.model, key)

    def list(self) -> list[Record]:
        statement = select(self.model).order_by(*self.model.__table__.primary_key.columns)
        return list(self.db.scalars(statement))

    def add(self, record: Record) -> Record:
        self.db.add(record)
        self.db.flush()
        return record


class UserRepository(_Repository[User, int]):
    model = User

    def get_by_username(self, username: str) -> User | None:
        return self.db.scalar(select(User).where(User.username == username))


class ServerRepository(_Repository[Server, int]):
    model = Server

    def get_for_update(self, server_id: int) -> Server | None:
        statement = select(Server).where(Server.id == server_id).with_for_update()
        return self.db.scalar(statement.execution_options(populate_existing=True))

    def delete(self, server_id: int) -> None:
        self.db.execute(delete(Server.__table__).where(Server.id == server_id))

    def get_by_address(self, host: str, port: int) -> Server | None:
        return self.db.scalar(select(Server).where(Server.host == host, Server.port == port))

    def list_by_owner(self, owner_id: int) -> list[Server]:
        statement = select(Server).where(Server.owner_id == owner_id).order_by(Server.id)
        return list(self.db.scalars(statement))

    @staticmethod
    def _details_query():
        return (
            select(Server, User, ServerSettings)
            .select_from(Server)
            .join(User, Server.owner_id == User.id)
            .outerjoin(ServerSettings, Server.id == ServerSettings.server_id)
        )

    def _filtered_query(self, query: ServerListQuery):
        statement = self._details_query()
        if query.status is not None:
            statement = statement.where(Server.status == query.status)
        if query.owner_id is not None:
            statement = statement.where(Server.owner_id == query.owner_id)
        if query.minecraft_version is not None:
            statement = statement.where(Server.minecraft_version == query.minecraft_version)
        if query.game_mode is not None:
            statement = statement.where(ServerSettings.game_mode == query.game_mode)
        if query.difficulty is not None:
            statement = statement.where(ServerSettings.difficulty == query.difficulty)
        if query.search is not None:
            statement = statement.where(Server.host.icontains(query.search, autoescape=True))
        if query.min_players is not None:
            statement = statement.where(Server.max_players >= query.min_players)
        return statement

    def list_filtered(self, query: ServerListQuery, offset: int) -> list[ServerWithDetails]:
        column = SERVER_SORT_COLUMNS[query.sort_by]
        order = column.desc() if query.sort_order == "desc" else column.asc()
        statement = self._filtered_query(query).order_by(order)
        if query.sort_by != "id":
            statement = statement.order_by(Server.id.asc())
        statement = statement.limit(query.page_size).offset(offset)
        return list(self.db.execute(statement).tuples())

    def count_filtered(self, query: ServerListQuery) -> int:
        return self.db.scalar(self._filtered_query(query).with_only_columns(func.count())) or 0

    def get_details(self, server_id: int) -> ServerWithDetails | None:
        return self.db.execute(self._details_query().where(Server.id == server_id)).tuples().one_or_none()


class ServerSettingsRepository(_Repository[ServerSettings, int]):
    model = ServerSettings


class PlayerRepository(_Repository[Player, UUID]):
    model = Player


class SessionRepository(_Repository[PlaySession, int]):
    model = PlaySession

    def get_active(self, server_id: int, player_uuid: UUID) -> PlaySession | None:
        statement = select(PlaySession).where(
            PlaySession.server_id == server_id,
            PlaySession.player_uuid == player_uuid,
            PlaySession.ended_at.is_(None),
        )
        return self.db.scalar(statement)

    def count_active(self, server_id: int) -> int:
        statement = select(func.count()).select_from(PlaySession).where(
            PlaySession.server_id == server_id, PlaySession.ended_at.is_(None),
        )
        return self.db.scalars(statement).one()

    def start(self, server_id: int, player_uuid: UUID) -> PlaySession:
        statement = insert(PlaySession).values(
            server_id=server_id, player_uuid=player_uuid, started_at=func.clock_timestamp(),
        ).returning(PlaySession)
        return self.db.scalars(statement).one()

    def end_active(self, server_id: int, player_uuid: UUID, session_id: int) -> PlaySession | None:
        statement = update(PlaySession).where(
            PlaySession.id == session_id, PlaySession.server_id == server_id,
            PlaySession.player_uuid == player_uuid, PlaySession.ended_at.is_(None),
        ).values(ended_at=func.greatest(PlaySession.started_at, func.clock_timestamp())).returning(PlaySession)
        return self.db.scalar(statement)

    def end_all_active(self, server_id: int) -> int:
        closure_time = select(func.clock_timestamp().label("at")).cte("closure_time").prefix_with("MATERIALIZED")
        ended_at = select(closure_time.c.at).scalar_subquery()
        statement = update(PlaySession.__table__).where(
            PlaySession.server_id == server_id, PlaySession.ended_at.is_(None),
        ).values(ended_at=func.greatest(PlaySession.started_at, ended_at))
        return self.db.execute(statement).rowcount

    def list_by_server(self, server_id: int) -> list[PlaySession]:
        statement = select(PlaySession).where(PlaySession.server_id == server_id)
        return list(self.db.scalars(statement.order_by(PlaySession.started_at.desc(), PlaySession.id.desc())))


class BanRepository(_Repository[Ban, tuple[int, UUID]]):
    model = Ban

    def remove(self, server_id: int, player_uuid: UUID) -> bool:
        statement = delete(Ban).where(
            Ban.server_id == server_id, Ban.player_uuid == player_uuid,
        ).returning(Ban.server_id)
        return self.db.scalar(statement) is not None

    def list_by_server(self, server_id: int) -> list[Ban]:
        statement = select(Ban).where(Ban.server_id == server_id).order_by(Ban.player_uuid)
        return list(self.db.scalars(statement))


class ServerLogRepository(_Repository[ServerLog, int]):
    model = ServerLog

    def list_by_server(self, server_id: int) -> list[ServerLog]:
        statement = select(ServerLog).where(ServerLog.server_id == server_id)
        return list(self.db.scalars(statement.order_by(ServerLog.occurred_at.desc(), ServerLog.id.desc())))

    @staticmethod
    def _filtered_query(server_id: int, event_type: str | None):
        statement = select(ServerLog).select_from(ServerLog).where(ServerLog.server_id == server_id)
        if event_type is not None:
            statement = statement.where(ServerLog.event_type == event_type)
        return statement

    def list_page(self, server_id: int, event_type: str | None, limit: int, offset: int) -> list[ServerLog]:
        statement = self._filtered_query(server_id, event_type)
        statement = statement.order_by(ServerLog.occurred_at.desc(), ServerLog.id.desc()).limit(limit).offset(offset)
        return list(self.db.scalars(statement))

    def count_filtered(self, server_id: int, event_type: str | None) -> int:
        return self.db.scalar(self._filtered_query(server_id, event_type).with_only_columns(func.count())) or 0
