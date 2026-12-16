import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL, Engine, create_engine
from sqlalchemy.orm import DeclarativeBase

from collections.abc import Iterator
from sqlalchemy.orm import DeclarativeBase, Session

class Base(DeclarativeBase):
    pass


@lru_cache
def get_engine() -> Engine:
    """Share one connection pool across requests in this process."""
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError("Set POSTGRES_PASSWORD in your environment or .env file.")

    url = URL.create(
        "postgresql+psycopg",
        username=os.getenv("POSTGRES_USER", "calendar"),
        password=password,
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        database=os.getenv("POSTGRES_DB", "calendar_sync"),
    )
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 5})

def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session