import os

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, declarative_base

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./recon_jobs.db")


def get_connect_args(database_url: str):
    if database_url.startswith("sqlite"):
        return {"check_same_thread": False}
    return {}


def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()


def register_sqlite_foreign_key_pragma(sqlalchemy_engine) -> None:
    if sqlalchemy_engine.url.get_backend_name() == "sqlite":
        event.listen(
            sqlalchemy_engine,
            "connect",
            _enable_sqlite_foreign_keys,
        )


engine = create_engine(
    DATABASE_URL,
    connect_args=get_connect_args(DATABASE_URL)
)

register_sqlite_foreign_key_pragma(engine)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
