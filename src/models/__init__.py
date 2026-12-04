from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("username", name="uq_users_username"),
        CheckConstraint("username ~ '^[a-z0-9_]+$'", name="ck_users_username"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    username: Mapped[str] = mapped_column(Text)

    servers: Mapped[list[Server]] = relationship(back_populates="owner", passive_deletes="all")


class Server(Base):
    __tablename__ = "servers"
    __table_args__ = (
        UniqueConstraint("host", "port", name="uq_servers_host_port"),
        CheckConstraint(
            "host <> '' AND host = lower(host) AND host !~ '[[:space:]]'",
            name="ck_servers_host",
        ),
        CheckConstraint("port BETWEEN 1 AND 65535", name="ck_servers_port"),
        CheckConstraint("btrim(minecraft_version) <> ''", name="ck_servers_minecraft_version"),
        CheckConstraint("status IN ('online', 'offline', 'maintenance')", name="ck_servers_status"),
        CheckConstraint("max_players > 0", name="ck_servers_max_players"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"))
    host: Mapped[str] = mapped_column(Text)
    port: Mapped[int] = mapped_column(Integer, server_default=text("25565"))
    minecraft_version: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="offline")
    max_players: Mapped[int] = mapped_column(Integer)

    owner: Mapped[User] = relationship(back_populates="servers")
    settings: Mapped[ServerSettings | None] = relationship(
        back_populates="server", cascade="all, delete", passive_deletes=True
    )
    sessions: Mapped[list[Session]] = relationship(
        back_populates="server", cascade="all, delete", passive_deletes=True
    )
    bans: Mapped[list[Ban]] = relationship(
        back_populates="server", cascade="all, delete", passive_deletes=True
    )
    logs: Mapped[list[ServerLog]] = relationship(
        back_populates="server", cascade="all, delete", passive_deletes=True
    )


class ServerSettings(Base):
    __tablename__ = "server_settings"
    __table_args__ = (
        CheckConstraint(
            "game_mode IN ('survival', 'creative', 'adventure', 'spectator')",
            name="ck_server_settings_game_mode",
        ),
        CheckConstraint(
            "difficulty IN ('peaceful', 'easy', 'normal', 'hard')",
            name="ck_server_settings_difficulty",
        ),
    )

    server_id: Mapped[int] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE", onupdate="RESTRICT"), primary_key=True
    )
    game_mode: Mapped[str] = mapped_column(Text, server_default="survival")
    difficulty: Mapped[str] = mapped_column(Text, server_default="normal")
    pvp_enabled: Mapped[bool] = mapped_column(Boolean, server_default=true())
    whitelist_enabled: Mapped[bool] = mapped_column(Boolean, server_default=false())

    server: Mapped[Server] = relationship(back_populates="settings")


class Player(Base):
    __tablename__ = "players"
    __table_args__ = (CheckConstraint("btrim(nickname) <> ''", name="ck_players_nickname"),)

    uuid: Mapped[UUID] = mapped_column(PGUUID, primary_key=True)
    nickname: Mapped[str] = mapped_column(Text)

    sessions: Mapped[list[Session]] = relationship(back_populates="player", passive_deletes="all")
    bans: Mapped[list[Ban]] = relationship(back_populates="player", passive_deletes="all")


class Session(Base):
    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ck_sessions_interval"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    server_id: Mapped[int] = mapped_column(ForeignKey("servers.id", ondelete="CASCADE", onupdate="RESTRICT"))
    player_uuid: Mapped[UUID] = mapped_column(ForeignKey("players.uuid", ondelete="RESTRICT", onupdate="RESTRICT"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    server: Mapped[Server] = relationship(back_populates="sessions")
    player: Mapped[Player] = relationship(back_populates="sessions")


class Ban(Base):
    __tablename__ = "bans"
    __table_args__ = (CheckConstraint("reason IS NULL OR btrim(reason) <> ''", name="ck_bans_reason"),)

    server_id: Mapped[int] = mapped_column(
        ForeignKey("servers.id", ondelete="CASCADE", onupdate="RESTRICT"), primary_key=True
    )
    player_uuid: Mapped[UUID] = mapped_column(
        ForeignKey("players.uuid", ondelete="RESTRICT", onupdate="RESTRICT"), primary_key=True
    )
    banned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
    reason: Mapped[str | None] = mapped_column(Text)

    server: Mapped[Server] = relationship(back_populates="bans")
    player: Mapped[Player] = relationship(back_populates="bans")


class ServerLog(Base):
    __tablename__ = "server_logs"
    __table_args__ = (
        CheckConstraint("btrim(event_type) <> ''", name="ck_server_logs_event_type"),
        CheckConstraint("btrim(message) <> ''", name="ck_server_logs_message"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    server_id: Mapped[int] = mapped_column(ForeignKey("servers.id", ondelete="CASCADE", onupdate="RESTRICT"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
    event_type: Mapped[str] = mapped_column(Text)
    message: Mapped[str] = mapped_column(Text)

    server: Mapped[Server] = relationship(back_populates="logs")


Index("idx_servers_status_id", Server.status, Server.id)
Index("idx_sessions_server_started_id", Session.server_id, Session.started_at.desc(), Session.id.desc())
Index(
    "uq_sessions_active_server_player",
    Session.server_id,
    Session.player_uuid,
    unique=True,
    postgresql_where=Session.ended_at.is_(None),
)
Index("idx_server_logs_server_occurred_id", ServerLog.server_id, ServerLog.occurred_at.desc(), ServerLog.id.desc())
