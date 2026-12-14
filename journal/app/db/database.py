from sqlalchemy import text
from sqlmodel import SQLModel, create_engine, Session
from app.config import settings

engine = create_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    connect_args={"check_same_thread": False, "timeout": 30} if "sqlite" in settings.DATABASE_URL else {},
)


def _run_lightweight_migrations(target_engine=engine):
    """Safely adds newly introduced columns to existing SQLite databases."""
    if "sqlite" not in str(target_engine.url):
        return
    with target_engine.begin() as conn:
        conn.execute(text("PRAGMA journal_mode=WAL"))
        conn.execute(text("PRAGMA busy_timeout=30000"))
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(entryentity)")).fetchall()}
        if cols and "review_pending" not in cols:
            conn.execute(text("ALTER TABLE entryentity ADD COLUMN review_pending BOOLEAN DEFAULT 0"))
        win_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(winentity)")).fetchall()}
        if win_cols and "board_x" not in win_cols:
            conn.execute(text("ALTER TABLE winentity ADD COLUMN board_x REAL"))
        if win_cols and "board_y" not in win_cols:
            conn.execute(text("ALTER TABLE winentity ADD COLUMN board_y REAL"))


def init_db():
    SQLModel.metadata.create_all(engine)
    _run_lightweight_migrations(engine)
    settings.media_path.mkdir(parents=True, exist_ok=True)
    (settings.media_path / "audio").mkdir(parents=True, exist_ok=True)
    (settings.media_path / "photos").mkdir(parents=True, exist_ok=True)


def get_session():
    with Session(engine) as session:
        yield session
