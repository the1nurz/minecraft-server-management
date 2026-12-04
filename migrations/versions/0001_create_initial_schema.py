"""Create the initial PostgreSQL schema.

Revision ID: 0001
Revises: None
"""

from alembic import op
import sqlalchemy as sa


revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "players",
        sa.Column("uuid", sa.UUID(), nullable=False),
        sa.Column("nickname", sa.Text(), nullable=False),
        sa.CheckConstraint("btrim(nickname) <> ''", name="ck_players_nickname"),
        sa.PrimaryKeyConstraint("uuid"),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.CheckConstraint("username ~ '^[a-z0-9_]+$'", name="ck_users_username"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username", name="uq_users_username"),
    )
    op.create_table(
        "servers",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("host", sa.Text(), nullable=False),
        sa.Column("port", sa.Integer(), server_default=sa.text("25565"), nullable=False),
        sa.Column("minecraft_version", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="offline", nullable=False),
        sa.Column("max_players", sa.Integer(), nullable=False),
        sa.CheckConstraint("btrim(minecraft_version) <> ''", name="ck_servers_minecraft_version"),
        sa.CheckConstraint(
            "host <> '' AND host = lower(host) AND host !~ '[[:space:]]'", name="ck_servers_host"
        ),
        sa.CheckConstraint("status IN ('online', 'offline', 'maintenance')", name="ck_servers_status"),
        sa.CheckConstraint("max_players > 0", name="ck_servers_max_players"),
        sa.CheckConstraint("port BETWEEN 1 AND 65535", name="ck_servers_port"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], onupdate="RESTRICT", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("host", "port", name="uq_servers_host_port"),
    )
    op.create_index("idx_servers_status_id", "servers", ["status", "id"])
    op.create_table(
        "bans",
        sa.Column("server_id", sa.BigInteger(), nullable=False),
        sa.Column("player_uuid", sa.UUID(), nullable=False),
        sa.Column("banned_at", sa.DateTime(timezone=True), server_default=sa.text("clock_timestamp()"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.CheckConstraint("reason IS NULL OR btrim(reason) <> ''", name="ck_bans_reason"),
        sa.ForeignKeyConstraint(["player_uuid"], ["players.uuid"], onupdate="RESTRICT", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["server_id"], ["servers.id"], onupdate="RESTRICT", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("server_id", "player_uuid"),
    )
    op.create_table(
        "server_logs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("server_id", sa.BigInteger(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.text("clock_timestamp()"), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.CheckConstraint("btrim(event_type) <> ''", name="ck_server_logs_event_type"),
        sa.CheckConstraint("btrim(message) <> ''", name="ck_server_logs_message"),
        sa.ForeignKeyConstraint(["server_id"], ["servers.id"], onupdate="RESTRICT", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_server_logs_server_occurred_id",
        "server_logs",
        ["server_id", sa.literal_column("occurred_at DESC"), sa.literal_column("id DESC")],
    )
    op.create_table(
        "server_settings",
        sa.Column("server_id", sa.BigInteger(), nullable=False),
        sa.Column("game_mode", sa.Text(), server_default="survival", nullable=False),
        sa.Column("difficulty", sa.Text(), server_default="normal", nullable=False),
        sa.Column("pvp_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("whitelist_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.CheckConstraint("difficulty IN ('peaceful', 'easy', 'normal', 'hard')", name="ck_server_settings_difficulty"),
        sa.CheckConstraint(
            "game_mode IN ('survival', 'creative', 'adventure', 'spectator')", name="ck_server_settings_game_mode"
        ),
        sa.ForeignKeyConstraint(["server_id"], ["servers.id"], onupdate="RESTRICT", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("server_id"),
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("server_id", sa.BigInteger(), nullable=False),
        sa.Column("player_uuid", sa.UUID(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ck_sessions_interval"),
        sa.ForeignKeyConstraint(["player_uuid"], ["players.uuid"], onupdate="RESTRICT", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["server_id"], ["servers.id"], onupdate="RESTRICT", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_sessions_server_started_id",
        "sessions",
        ["server_id", sa.literal_column("started_at DESC"), sa.literal_column("id DESC")],
    )
    op.create_index(
        "uq_sessions_active_server_player",
        "sessions",
        ["server_id", "player_uuid"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_sessions_active_server_player", table_name="sessions")
    op.drop_index("idx_sessions_server_started_id", table_name="sessions")
    op.drop_table("sessions")
    op.drop_table("server_settings")
    op.drop_index("idx_server_logs_server_occurred_id", table_name="server_logs")
    op.drop_table("server_logs")
    op.drop_table("bans")
    op.drop_index("idx_servers_status_id", table_name="servers")
    op.drop_table("servers")
    op.drop_table("users")
    op.drop_table("players")
