import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from src.api.contracts import COMMON_ERRORS, error_response
from src.database import get_db_session
from src.schemas.analytics import TopPlayersQuery, TopPlayersResponse
from src.services.analytics_service import get_top_players
from src.services.server_service import ResourceNotFoundError


router = APIRouter(tags=["Аналітика"], responses=COMMON_ERRORS)
logger = logging.getLogger(__name__)


def _report_json(report: TopPlayersResponse) -> str:
    seconds_fields = {"total_playtime_seconds", "average_session_seconds"}
    items = []
    for item in report.items:
        details = item.model_dump_json(exclude=seconds_fields)
        items.append(
            f'{details[:-1]},"total_playtime_seconds":{item.total_playtime_seconds:f},'
            f'"average_session_seconds":{item.average_session_seconds:f}}}'
        )
    metadata = report.model_dump_json(exclude={"items"})
    return f'{metadata[:-1]},"items":[{",".join(items)}]}}'


@router.get(
    "/analytics/top-players",
    response_model=TopPlayersResponse,
    summary="Рейтинг найактивніших гравців на кожному сервері",
    description="Рахує ігровий час за частинами завершених сесій у вибраному періоді.",
    responses={404: error_response("Сервер не знайдено")},
)
def top_players(
    query: Annotated[TopPlayersQuery, Query()], db: Annotated[Session, Depends(get_db_session)],
) -> Response:
    try:
        report = get_top_players(db, query)
        return Response(content=_report_json(report), media_type="application/json")
    except ResourceNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from None
    except Exception as error:
        logger.error("Top players query failed (%s)", type(error).__name__)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Внутрішня помилка сервера.") from None
