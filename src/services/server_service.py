from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.models import Server, ServerLog, ServerSettings
from src.repositories import ServerLogRepository, ServerRepository, ServerSettingsRepository, UserRepository
from src.schemas.server import ServerCreate, ServerCreatedEventResponse, ServerResponse, ServerSettingsResponse


class OwnerNotFoundError(Exception):
    pass


class ServerAddressConflictError(Exception):
    pass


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
