from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _database_url(url: str) -> str:
    for scheme in ("postgresql://", "postgres://"):
        if url.startswith(scheme):
            return url.replace(scheme, "postgresql+psycopg://", 1)
    return url


def _engine_options(url: str) -> dict:
    if url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}}
    # Hosted poolers may switch connections between transactions, which breaks prepared statements.
    return {
        "pool_pre_ping": True,
        "pool_size": 10,
        "max_overflow": 5,
        "pool_timeout": 10,
        "pool_recycle": 300,  # Hosted databases drop idle connections.
        "connect_args": {"prepare_threshold": None, "connect_timeout": 10},
    }


DATABASE_URL = _database_url(get_settings().database_url)
# Parameters are hidden so that errors never write emails or addresses to the log.
engine = create_engine(DATABASE_URL, hide_parameters=True, **_engine_options(DATABASE_URL))
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def insert_if_missing(db: Session, model: type[Base], **values: object) -> None:
    """Create a row unless it exists. Two requests may do this at once without either failing."""
    dialect = sqlite if db.get_bind().dialect.name == "sqlite" else postgresql
    db.execute(dialect.insert(model).values(**values).on_conflict_do_nothing())


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
