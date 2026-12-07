import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from sqlalchemy.orm import Session

from src.database import get_db_session
from src.schemas.server import (
    ServerCreate, ServerDetailResponse, ServerListQuery, ServerListResponse, ServerLogQuery, ServerResponse,
    ServerStatusResponse, ServerStatusUpdate,
)
from src.services.server_read_service import ServerNotFoundError, get_server_details, list_servers
from src.services.server_service import (
    OwnerNotFoundError, ResourceNotFoundError, ServerAddressConflictError, ServerDeletionConflictError,
    create_server, delete_server, update_server_status,
)


router = APIRouter(tags=["Сервери"])
logger = logging.getLogger(__name__)


@router.post(
    "/servers",
    response_model=ServerResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Зареєструвати Minecraft-сервер",
    description="Зберігає сервер, його налаштування та подію створення однією транзакцією.",
    responses={
        404: {"description": "Власника не знайдено"},
        409: {"description": "Сервер із цією адресою та портом уже існує"},
        500: {"description": "Внутрішня помилка сервера"},
    },
)
def register_server(payload: ServerCreate, db: Annotated[Session, Depends(get_db_session)]) -> ServerResponse:
    try:
        return create_server(db, payload)
    except OwnerNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Власника сервера не знайдено.") from None
    except ServerAddressConflictError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Сервер із цією адресою та портом уже існує.") from None
    except Exception as error:
        logger.error("Server registration failed (%s)", type(error).__name__)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Внутрішня помилка сервера.") from None


@router.get(
    "/servers",
    response_model=ServerListResponse,
    summary="Отримати список Minecraft-серверів",
    description="Повертає одну сторінку серверів із власниками й налаштуваннями та кількість усіх збігів.",
    responses={500: {"description": "Внутрішня помилка сервера"}},
)
def read_servers(
    query: Annotated[ServerListQuery, Query()], db: Annotated[Session, Depends(get_db_session)]
) -> ServerListResponse:
    try:
        return list_servers(db, query)
    except Exception as error:
        logger.error("Server list failed (%s)", type(error).__name__)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Внутрішня помилка сервера.") from None


@router.get(
    "/servers/{server_id}",
    response_model=ServerDetailResponse,
    summary="Отримати подробиці Minecraft-сервера",
    description="Повертає сервер, власника, налаштування і сторінку подій журналу від найновіших до найстаріших.",
    responses={404: {"description": "Сервер не знайдено"}, 500: {"description": "Внутрішня помилка сервера"}},
)
def read_server_details(
    server_id: Annotated[int, Path(gt=0, le=2**63 - 1, description="ID сервера")],
    query: Annotated[ServerLogQuery, Query()], db: Annotated[Session, Depends(get_db_session)],
) -> ServerDetailResponse:
    try:
        return get_server_details(db, server_id, query)
    except ServerNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Сервер не знайдено.") from None
    except Exception as error:
        logger.error("Server details failed (%s)", type(error).__name__)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Внутрішня помилка сервера.") from None


@router.patch(
    "/servers/{server_id}/status",
    response_model=ServerStatusResponse,
    summary="Змінити статус Minecraft-сервера",
    description="При переході в offline або maintenance завершує активні сесії та записує зміну в журнал.",
    responses={404: {"description": "Сервер не знайдено"}, 500: {"description": "Внутрішня помилка сервера"}},
)
def patch_server_status(
    server_id: Annotated[int, Path(gt=0, le=2**63 - 1, description="ID сервера")],
    payload: ServerStatusUpdate,
    db: Annotated[Session, Depends(get_db_session)],
) -> ServerStatusResponse:
    try:
        return update_server_status(db, server_id, payload.status)
    except ResourceNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from None
    except Exception as error:
        logger.error("Server status update failed (%s)", type(error).__name__)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Внутрішня помилка сервера.") from None


@router.delete(
    "/servers/{server_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Видалити Minecraft-сервер",
    description="Видаляє сервер offline без активних сесій разом із його налаштуваннями, історією, банами та журналом.",
    responses={
        404: {"description": "Сервер не знайдено"},
        409: {"description": "Сервер має статус online або maintenance чи має активні сесії"},
        500: {"description": "Внутрішня помилка сервера"},
    },
)
def remove_server(
    server_id: Annotated[int, Path(gt=0, le=2**63 - 1, description="ID сервера")],
    db: Annotated[Session, Depends(get_db_session)],
) -> Response:
    try:
        delete_server(db, server_id)
    except ResourceNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from None
    except ServerDeletionConflictError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    except Exception as error:
        logger.error("Server deletion failed (%s)", type(error).__name__)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Внутрішня помилка сервера.") from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
