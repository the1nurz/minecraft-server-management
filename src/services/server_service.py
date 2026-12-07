from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.models import Server, ServerLog, ServerSettings
from src.repositories import ServerLogRepository, ServerRepository, ServerSettingsRepository, SessionRepository, UserRepository
from src.schemas.server import (
    ServerCreate, ServerCreatedEventResponse, ServerResponse, ServerSettingsResponse, ServerStatus, ServerStatusResponse,
)


class OwnerNotFoundError(Exception):
    pass


class ServerAddressConflictError(Exception):
    pass


class ServerDeletionConflictError(Exception):
    pass


class ResourceNotFoundError(Exception):
    pass


@contextmanager
def locked_server(db: Session, server_id: int) -> Iterator[Server]:
    with db.begin():
        server = ServerRepository(db).get_for_update(server_id)
        if server is None:
            raise ResourceNotFoundError("Сервер не знайдено.")
        yield server


def create_server(db: Session, payload: ServerCreate) -> ServerResponse:
    """Register a server using a fresh session whose transaction we own."""
    servers = ServerRepository(db)
    try:
        with db.begin():
            if UserRepository(db).get(payload.owner_id) is None:
                raise OwnerNotFoundError
            if servers.get_by_address(payload.host, payload.port) is not None:
                raise ServerAddressConflictError

            server = servers.add(Server(
                owner_id=payload.owner_id,
                host=payload.host,
                port=payload.port,
                minecraft_version=payload.minecraft_version,
                max_players=payload.max_players,
            ))
            settings = ServerSettingsRepository(db).add(ServerSettings(
                server_id=server.id,
                **payload.settings.model_dump(),
            ))
            event = ServerLogRepository(db).add(ServerLog(
                server_id=server.id,
                event_type="server_created",
                message="Зареєстровано Minecraft-сервер.",
            ))
            response = ServerResponse(
                id=server.id,
                owner_id=server.owner_id,
                host=server.host,
                port=server.port,
                minecraft_version=server.minecraft_version,
                status=server.status,
                max_players=server.max_players,
                settings=ServerSettingsResponse.model_validate(settings),
                creation_event=ServerCreatedEventResponse.model_validate(event),
            )
    except IntegrityError as error:
        sqlstate = getattr(error.orig, "sqlstate", None)
        constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        if sqlstate == "23505" and constraint == "uq_servers_host_port":
            raise ServerAddressConflictError from error
        if sqlstate == "23503" and constraint == "servers_owner_id_fkey":
            raise OwnerNotFoundError from error
        raise

    return response


def update_server_status(db: Session, server_id: int, status: ServerStatus) -> ServerStatusResponse:
    with locked_server(db, server_id) as server:
        previous_status = server.status
        closed_sessions = 0
        if previous_status != status:
            server.status = status
            db.flush()
            if status in ("offline", "maintenance"):
                closed_sessions = SessionRepository(db).end_all_active(server_id)
            ServerLogRepository(db).add(ServerLog(
                server_id=server_id,
                event_type="status_changed",
                message=f"Статус змінено з {previous_status} на {status}. Завершено сесій: {closed_sessions}.",
            ))
        return ServerStatusResponse(
            server_id=server_id, previous_status=previous_status, status=status, closed_sessions=closed_sessions,
        )


def delete_server(db: Session, server_id: int) -> None:
    with locked_server(db, server_id) as server:
        if server.status != "offline":
            raise ServerDeletionConflictError("Видалити можна лише сервер зі статусом offline.")
        if SessionRepository(db).count_active(server_id) > 0:
            raise ServerDeletionConflictError("Сервер має активні сесії.")
        ServerRepository(db).delete(server_id)
