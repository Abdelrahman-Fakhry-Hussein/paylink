"""Database connection: one engine, one session factory, one Base for all tables."""

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


engine: Engine | None = None
SessionLocal = sessionmaker(expire_on_commit=False)


def init_db(url: str | None = None) -> None:
    """Create the engine once. Called by the API, the worker, the seed script and tests."""
    global engine
    url = url or settings.database_url
    if engine is not None and str(engine.url) == url:
        return
    kwargs: dict = {}
    if url.startswith("sqlite"):
        # timeout: wait for the write lock instead of failing (needed by the concurrency test)
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    else:
        # Each API process keeps at most pool_size + max_overflow connections.
        # 8 processes x 15 = 120 must stay below PostgreSQL's max_connections (set to 200 in compose).
        kwargs["pool_size"] = settings.db_pool_size
        kwargs["max_overflow"] = settings.db_pool_size
    engine = create_engine(url, pool_pre_ping=True, **kwargs)
    SessionLocal.configure(bind=engine)


def get_session():
    """FastAPI dependency: one session per HTTP request."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
