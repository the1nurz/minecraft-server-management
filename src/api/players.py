import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from sqlalchemy.orm import Session

from src.api.contracts import BODY_DECODING_ERROR, COMMON_ERRORS, JsonBodyRoute, error_response
from src.database import get_db_session
from src.schemas.player import BanCreate, BanResponse, JoinRequest, LeaveRequest, PlayerCreate, PlayerResponse, SessionResponse
from src.services.player_service import (
    PlayerConflictError, ban_player, join_server, leave_server, register_player, unban_player,
)
from src.services.server_service import ResourceNotFoundError


router = APIRouter(tags=["Гравці, сесії та блокування"], route_class=JsonBodyRoute, responses=COMMON_ERRORS)
logger = logging.getLogger(__name__)
ServerId = Annotated[int, Path(gt=0, le=2**63 - 1, description="ID сервера")]
DbSession = Annotated[Session, Depends(get_db_session)]


@contextmanager
def _translate_errors(operation: str) -> Iterator[None]:
    try:
        yield
    except ResourceNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from None
    except PlayerConflictError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    except Exception as error:
        logger.error("Player operation %s failed (%s)", operation, type(error).__name__)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Внутрішня помилка сервера.") from None


@router.post(
    "/players", response_model=PlayerResponse, status_code=status.HTTP_201_CREATED,
    summary="Зареєструвати гравця",
    description="Зберігає UUID гравця та нікнейм із видаленими зовнішніми пробілами.",
    responses={400: BODY_DECODING_ERROR, 409: error_response("UUID уже зареєстровано")},
)
def create_player(payload: PlayerCreate, db: DbSession) -> PlayerResponse:
    with _translate_errors("register"):
        return register_player(db, payload)


@router.post(
    "/servers/{server_id}/join", response_model=SessionResponse, status_code=status.HTTP_201_CREATED,
    summary="Підключити гравця до сервера",
    description="Створює активну сесію на сервері online, якщо гравець не заблокований і є вільне місце.",
    responses={
        400: BODY_DECODING_ERROR,
        404: error_response("Сервер або гравця не знайдено"),
        409: error_response("Статус сервера, бан, активна сесія або відсутність вільних місць"),
    },
)
def join(server_id: ServerId, payload: JoinRequest, db: DbSession) -> SessionResponse:
    with _translate_errors("join"):
        return join_server(db, server_id, payload.player_uuid)


@router.post(
    "/servers/{server_id}/leave", response_model=SessionResponse,
    summary="Завершити ігрову сесію",
    description="Завершує активну сесію за її ID та UUID гравця й додає подію до журналу.",
    responses={400: BODY_DECODING_ERROR, 404: error_response("Сервер або активну сесію не знайдено")},
)
def leave(server_id: ServerId, payload: LeaveRequest, db: DbSession) -> SessionResponse:
    with _translate_errors("leave"):
        return leave_server(db, server_id, payload)


@router.post(
    "/servers/{server_id}/bans", response_model=BanResponse, status_code=status.HTTP_201_CREATED,
    summary="Заблокувати наступні підключення гравця",
    description="Створює блокування для вказаного сервера з необов’язковою причиною та зберігає активну сесію.",
    responses={
        400: BODY_DECODING_ERROR,
        404: error_response("Сервер або гравця не знайдено"),
        409: error_response("Гравця вже заблоковано на цьому сервері"),
    },
)
def create_ban(server_id: ServerId, payload: BanCreate, db: DbSession) -> BanResponse:
    with _translate_errors("ban"):
        return ban_player(db, server_id, payload)


@router.delete(
    "/servers/{server_id}/bans/{player_uuid}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response,
    summary="Зняти блокування гравця",
    description="Видаляє блокування за ID сервера й UUID гравця та додає подію до журналу.",
    responses={404: error_response("Сервер або блокування не знайдено")},
)
def remove_ban(server_id: ServerId, player_uuid: UUID, db: DbSession) -> Response:
    with _translate_errors("unban"):
        unban_player(db, server_id, player_uuid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
