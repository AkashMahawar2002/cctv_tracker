"""
database.py — SQLite database setup with SQLAlchemy.
Uses WAL mode for better concurrent read performance.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, Float, Integer, String, Text,
    create_engine, text, event as sa_event
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./store_intelligence.db")


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------------------
# ORM Models
# ---------------------------------------------------------------------------
class EventRecord(Base):
    __tablename__ = "events"

    id          = Column(Integer, primary_key=True, autoincrement=True)
    event_id    = Column(String(36), unique=True, nullable=False, index=True)
    store_id    = Column(String(64), nullable=False, index=True)
    camera_id   = Column(String(32), nullable=False)
    visitor_id  = Column(String(32), nullable=False, index=True)
    event_type  = Column(String(32), nullable=False, index=True)
    timestamp   = Column(String(32), nullable=False, index=True)
    zone_id     = Column(String(64), nullable=True)
    dwell_ms    = Column(Integer, default=0)
    is_staff    = Column(Boolean, default=False)
    confidence  = Column(Float, default=1.0)
    queue_depth = Column(Integer, nullable=True)
    sku_zone    = Column(String(64), nullable=True)
    session_seq = Column(Integer, default=0)


# ---------------------------------------------------------------------------
# Engine + session factory
# ---------------------------------------------------------------------------
def _set_sqlite_pragma(dbapi_conn, connection_record):
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA cache_size=10000")
    cursor.close()


def create_db_engine():
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {},
        echo=False,
    )
    if "sqlite" in DATABASE_URL:
        sa_event.listen(engine, "connect", _set_sqlite_pragma)
    return engine


engine = create_db_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db():
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def is_db_healthy() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
