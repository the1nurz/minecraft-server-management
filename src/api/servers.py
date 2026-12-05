import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from src.database import get_db_session
from src.schemas.server import ServerCreate, ServerResponse
from src.services.server_service import OwnerNotFoundError, ServerAddressConflictError, create_server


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
