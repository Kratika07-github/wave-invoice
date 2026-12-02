"""Database: MongoDB (MONGODB_URL in .env).

The models and queries keep their SQLAlchemy-style code; app/db/sa turns it
into MongoDB calls. The connection opens on first use."""
import threading
from collections.abc import Generator

from app.core.config import settings
from app.db.sa.orm import DeclarativeBase, sessionmaker

_client = None
_lock = threading.Lock()


def get_client():
    global _client
    if _client is None:
        with _lock:
            if _client is None:
                from pymongo import MongoClient

                _client = MongoClient(settings.mongodb_url, tz_aware=True, serverSelectionTimeoutMS=15000,
                                      appname="wave-invoice")
    return _client


def database_name() -> str:
    if settings.mongodb_db:
        return settings.mongodb_db
    db = get_client().get_default_database(default="invoice_app")
    return db.name


def get_database():
    return get_client()[database_name()]


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=get_database)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator:
    """FastAPI dependency that yields a DB session and always closes it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
