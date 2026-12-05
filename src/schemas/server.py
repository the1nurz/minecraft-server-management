import re
from datetime import datetime
from ipaddress import IPv4Address, ip_address
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


GameMode = Literal["survival", "creative", "adventure", "spectator"]
Difficulty = Literal["peaceful", "easy", "normal", "hard"]
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class ServerSettingsCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    game_mode: GameMode = "survival"
    difficulty: Difficulty = "normal"
    pvp_enabled: bool = True
    whitelist_enabled: bool = False


class ServerCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        json_schema_extra={
            "examples": [{
                "owner_id": 1,
                "host": "new-survival.example.test",
                "port": 25565,
                "minecraft_version": "1.21.4",
                "max_players": 24,
                "settings": {
                    "game_mode": "survival",
                    "difficulty": "normal",
                    "pvp_enabled": True,
                    "whitelist_enabled": False,
                },
            }],
        },
    )

    owner_id: int = Field(gt=0, le=2**63 - 1)
    host: str = Field(min_length=1, description="IPv4, IPv6 або hostname")
    port: int = Field(default=25565, ge=1, le=65535)
    minecraft_version: str = Field(min_length=1)
    max_players: int = Field(gt=0, le=2**31 - 1)
    settings: ServerSettingsCreate = Field(default_factory=ServerSettingsCreate)

    @field_validator("host")
    @classmethod
    def normalize_host(cls, value: str) -> str:
        host = value.strip()
        if "%" in host:
            raise ValueError("Адреса не може містити ідентифікатор зони IPv6.")
        if host.startswith("[") and host.endswith("]") and ":" in host:
            host = host[1:-1]
        try:
            return ip_address(host).compressed
        except ValueError:
            pass

        try:
            hostname = host.encode("idna").decode("ascii").lower().removesuffix(".")
        except UnicodeError:
            raise ValueError("Некоректний hostname.") from None
        if len(hostname) > 253 or any(not DNS_LABEL.fullmatch(label) for label in hostname.split(".")):
            raise ValueError("Укажіть коректну IP-адресу або hostname без схеми, шляху й порту.")
        if "." in hostname and all(char in "0123456789." for char in hostname):
            try:
                return str(IPv4Address(hostname))
            except ValueError:
                raise ValueError("Некоректна IPv4-адреса.") from None
        return hostname

    @field_validator("minecraft_version")
    @classmethod
    def validate_version(cls, value: str) -> str:
        version = value.strip()
        if not version or "\0" in version:
            raise ValueError("Укажіть непорожню версію Minecraft без нульового символу.")
        return version


class ServerSettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    server_id: int
    game_mode: GameMode
    difficulty: Difficulty
    pvp_enabled: bool
    whitelist_enabled: bool


class ServerCreatedEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_type: Literal["server_created"]
    occurred_at: datetime
    message: str


class ServerResponse(BaseModel):
    id: int
    owner_id: int
    host: str
    port: int
    minecraft_version: str
    status: Literal["online", "offline", "maintenance"]
    max_players: int
    settings: ServerSettingsResponse
    creation_event: ServerCreatedEventResponse
