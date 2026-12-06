from sqlalchemy.orm import Session

from src.repositories import ServerLogRepository, ServerRepository, ServerWithDetails
from src.schemas.server import (
    ServerDetailResponse,
    ServerListItem,
    ServerListQuery,
    ServerListResponse,
    ServerLogItem,
    ServerLogPage,
    ServerLogQuery,
    ServerOwnerResponse,
    ServerSettingsResponse,
)


class ServerNotFoundError(Exception):
    pass


def _server_item(row: ServerWithDetails) -> ServerListItem:
    server, owner, settings = row
    return ServerListItem(
        id=server.id, owner_id=server.owner_id,
        owner=ServerOwnerResponse(id=owner.id, username=owner.username),
        host=server.host, port=server.port, minecraft_version=server.minecraft_version,
        status=server.status, max_players=server.max_players,
        settings=ServerSettingsResponse.model_validate(settings) if settings is not None else None,
    )


def list_servers(db: Session, query: ServerListQuery) -> ServerListResponse:
    servers = ServerRepository(db)
    total = servers.count_filtered(query)
    offset = (query.page - 1) * query.page_size
    rows = servers.list_filtered(query, offset) if offset < total else []
    return ServerListResponse(
        items=[_server_item(row) for row in rows], total=total,
        page=query.page, page_size=query.page_size, total_pages=(total + query.page_size - 1) // query.page_size,
    )


def get_server_details(db: Session, server_id: int, query: ServerLogQuery) -> ServerDetailResponse:
    row = ServerRepository(db).get_details(server_id)
    if row is None:
        raise ServerNotFoundError

    logs = ServerLogRepository(db)
    total = logs.count_filtered(server_id, query.event_type)
    page, size = query.logs_page, query.logs_page_size
    offset = (page - 1) * size
    events = logs.list_page(server_id, query.event_type, size, offset) if offset < total else []
    return ServerDetailResponse(
        **_server_item(row).model_dump(),
        logs=ServerLogPage(
            items=[ServerLogItem.model_validate(event) for event in events],
            total=total, page=page, page_size=size, total_pages=(total + size - 1) // size,
        ),
    )
