from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


NonBlankText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\x00]+$")]


class PlayerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uuid: UUID
    nickname: NonBlankText


class PlayerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: UUID
    nickname: str


class JoinRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    player_uuid: UUID


class LeaveRequest(JoinRequest):
    session_id: int = Field(strict=True, gt=0, le=2**63 - 1, description="ID сесії з відповіді на join")


class BanCreate(JoinRequest):
    reason: NonBlankText | None = None


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    server_id: int
    player_uuid: UUID
    started_at: datetime
    ended_at: datetime | None


class BanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    server_id: int
    player_uuid: UUID
    banned_at: datetime
    reason: str | None
