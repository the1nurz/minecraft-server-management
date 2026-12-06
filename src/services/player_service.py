from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.models import Ban, Player, Server, ServerLog
from src.repositories import BanRepository, PlayerRepository, ServerLogRepository, ServerRepository, SessionRepository
from src.schemas.player import BanCreate, BanResponse, LeaveRequest, PlayerCreate, PlayerResponse, SessionResponse


class ResourceNotFoundError(Exception):
    pass


class PlayerConflictError(Exception):
    pass


def _violates(error: IntegrityError, sqlstate: str, constraint: str) -> bool:
    original = error.orig
    return getattr(original, "sqlstate", None) == sqlstate and (
        getattr(getattr(original, "diag", None), "constraint_name", None) == constraint
    )


def register_player(db: Session, payload: PlayerCreate) -> PlayerResponse:
    try:
        with db.begin():
            player = PlayerRepository(db).add(Player(uuid=payload.uuid, nickname=payload.nickname))
            return PlayerResponse.model_validate(player)
    except IntegrityError as error:
        if _violates(error, "23505", "players_pkey"):
            raise PlayerConflictError("Гравець із цим UUID уже зареєстрований.") from error
        raise


@contextmanager
def _locked_server(db: Session, server_id: int) -> Iterator[Server]:
    with db.begin():
        server = ServerRepository(db).get_for_update(server_id)
        if server is None:
            raise ResourceNotFoundError("Сервер не знайдено.")
        yield server


def _require_player(db: Session, player_uuid: UUID) -> None:
    if PlayerRepository(db).get(player_uuid) is None:
        raise ResourceNotFoundError("Гравця не знайдено.")


def _log(db: Session, server_id: int, event_type: str, message: str) -> None:
    ServerLogRepository(db).add(ServerLog(server_id=server_id, event_type=event_type, message=message))


def join_server(db: Session, server_id: int, player_uuid: UUID) -> SessionResponse:
    sessions = SessionRepository(db)
    try:
        with _locked_server(db, server_id) as server:
            _require_player(db, player_uuid)
            if server.status != "online":
                raise PlayerConflictError("Сервер не приймає підключення.")
            if BanRepository(db).get((server_id, player_uuid)) is not None:
                raise PlayerConflictError("Гравця заблоковано на цьому сервері.")
            if sessions.get_active(server_id, player_uuid) is not None:
                raise PlayerConflictError("Гравець уже має активну сесію на цьому сервері.")
            if sessions.count_active(server_id) >= server.max_players:
                raise PlayerConflictError("На сервері немає вільних місць.")

            session = sessions.start(server_id, player_uuid)
            _log(db, server_id, "player_connected", f"Підключився гравець {player_uuid}, сесія {session.id}.")
            return SessionResponse.model_validate(session)
    except IntegrityError as error:
        if _violates(error, "23505", "uq_sessions_active_server_player"):
            raise PlayerConflictError("Гравець уже має активну сесію на цьому сервері.") from error
        if _violates(error, "23503", "sessions_player_uuid_fkey"):
            raise ResourceNotFoundError("Гравця не знайдено.") from error
        raise


def leave_server(db: Session, server_id: int, payload: LeaveRequest) -> SessionResponse:
    with _locked_server(db, server_id):
        session = SessionRepository(db).end_active(server_id, payload.player_uuid, payload.session_id)
        if session is None:
            raise ResourceNotFoundError("Активну сесію не знайдено.")
        _log(db, server_id, "player_disconnected", f"Відключився гравець {payload.player_uuid}, сесія {session.id}.")
        return SessionResponse.model_validate(session)


def ban_player(db: Session, server_id: int, payload: BanCreate) -> BanResponse:
    player_uuid = payload.player_uuid
    bans = BanRepository(db)
    try:
        with _locked_server(db, server_id):
            _require_player(db, player_uuid)
            if bans.get((server_id, player_uuid)) is not None:
                raise PlayerConflictError("Гравця вже заблоковано на цьому сервері.")
            ban = bans.add(Ban(server_id=server_id, player_uuid=player_uuid, reason=payload.reason))
            message = f"Заблоковано гравця {player_uuid}."
            if ban.reason is not None:
                message = f"{message} Причина — {ban.reason}"
            _log(db, server_id, "player_banned", message)
            return BanResponse.model_validate(ban)
    except IntegrityError as error:
        if _violates(error, "23505", "bans_pkey"):
            raise PlayerConflictError("Гравця вже заблоковано на цьому сервері.") from error
        if _violates(error, "23503", "bans_player_uuid_fkey"):
            raise ResourceNotFoundError("Гравця не знайдено.") from error
        raise


def unban_player(db: Session, server_id: int, player_uuid: UUID) -> None:
    with _locked_server(db, server_id):
        if not BanRepository(db).remove(server_id, player_uuid):
            raise ResourceNotFoundError("Блокування гравця на цьому сервері не знайдено.")
        _log(db, server_id, "player_unbanned", f"Розблоковано гравця {player_uuid}.")
