import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, WithJsonSchema, field_validator, model_validator


JsonSeconds = Annotated[Decimal, Field(allow_inf_nan=False), WithJsonSchema({"type": "number"}, mode="serialization")]


class TopPlayersQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date_from: AwareDatetime = Field(description="Початок періоду включно, ISO 8601 із часовим поясом")
    date_to: AwareDatetime = Field(description="Кінець періоду невключно, ISO 8601 із часовим поясом")
    server_id: int | None = Field(default=None, gt=0, le=2**63 - 1, description="ID сервера")
    top_n: int = Field(default=5, ge=1, le=100, description="Максимум гравців на один сервер")
    min_sessions: int = Field(default=1, ge=1, le=2**63 - 1, description="Мінімум врахованих сесій гравця")

    @field_validator("date_from", "date_to", mode="before")
    @classmethod
    def require_iso_datetime(cls, value: object) -> object:
        if isinstance(value, str) and re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt]", value):
            return value
        if isinstance(value, datetime):
            return value
        raise ValueError("Укажіть дату й час у форматі ISO 8601 із часовим поясом.")

    @field_validator("date_from", "date_to")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        try:
            return value.astimezone(UTC)
        except OverflowError as error:
            raise ValueError("Дата виходить за допустимий діапазон UTC.") from error

    @model_validator(mode="after")
    def validate_period(self) -> Self:
        if self.date_from >= self.date_to:
            raise ValueError("date_from має бути раніше за date_to.")
        return self


class TopPlayer(BaseModel):
    server_id: int
    host: str
    port: int
    owner_username: str
    player_uuid: UUID
    nickname: str
    session_count: int
    total_playtime_seconds: JsonSeconds
    average_session_seconds: JsonSeconds
    rank: int


class TopPlayersResponse(BaseModel):
    date_from: datetime
    date_to: datetime
    top_n: int
    min_sessions: int
    items: list[TopPlayer]
