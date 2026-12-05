from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def migrate() -> None:
    if not settings.database_url.startswith("sqlite"):
        return
    with engine.begin() as conn:
        def cols(table: str) -> set[str]:
            return {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}

        users = cols("users")
        if users and "banned" not in users:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN banned BOOLEAN DEFAULT 0")
        if users and "pending_start" not in users:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN pending_start TEXT DEFAULT ''")
        if users and "gate_ok" not in users:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN gate_ok BOOLEAN DEFAULT 0")
        raffles = cols("raffles")
        if raffles and "channels_json" not in raffles:
            conn.exec_driver_sql("ALTER TABLE raffles ADD COLUMN channels_json TEXT DEFAULT '[]'")
        if raffles and "nft_url" not in raffles:
            conn.exec_driver_sql("ALTER TABLE raffles ADD COLUMN nft_url TEXT DEFAULT ''")
        entries = cols("entries")
        if entries and "bonus_refs" not in entries:
            conn.exec_driver_sql("ALTER TABLE entries ADD COLUMN bonus_refs INTEGER DEFAULT 0")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
