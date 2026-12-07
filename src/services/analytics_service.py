from sqlalchemy.orm import Session

from src.repositories.analytics import read_top_players
from src.schemas.analytics import TopPlayer, TopPlayersQuery, TopPlayersResponse
from src.services.server_service import ResourceNotFoundError


def get_top_players(db: Session, query: TopPlayersQuery) -> TopPlayersResponse:
    rows = read_top_players(db, query)
    if rows and rows[0]["server_id"] is None:
        raise ResourceNotFoundError("Сервер не знайдено.")

    return TopPlayersResponse(
        date_from=query.date_from,
        date_to=query.date_to,
        top_n=query.top_n,
        min_sessions=query.min_sessions,
        items=[TopPlayer.model_validate(row) for row in rows],
    )
