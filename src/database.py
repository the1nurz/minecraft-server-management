import os
from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import URL, Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker


SessionFactory = sessionmaker()


def get_database_url() -> URL:
    return URL.create(
        "postgresql+psycopg",
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        host=os.getenv("DB_HOST", "db"),
        port=int(os.getenv("DB_PORT", "5432")),
        database=os.environ["POSTGRES_DB"],
    )


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return create_engine(
        get_database_url(),
        connect_args={"connect_timeout": 3},
        pool_pre_ping=True,
    )


def get_db_session() -> Iterator[Session]:
    with SessionFactory(bind=get_engine()) as session:
        yield session


def is_database_available() -> bool:
    try:
        with get_engine().connect() as connection:
            return connection.scalar(text("SELECT 1")) == 1
    except (KeyError, ValueError, SQLAlchemyError):
        return False
