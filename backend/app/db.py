from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


_ALEMBIC_DIR = Path(__file__).resolve().parent.parent


def _alembic_config():
    from alembic.config import Config

    cfg = Config(str(_ALEMBIC_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_ALEMBIC_DIR / "alembic"))
    cfg.attributes["configure_logger"] = False
    return cfg


def init_db() -> None:
    """Đưa lược đồ lên phiên bản mới nhất bằng Alembic."""
    from alembic import command

    command.upgrade(_alembic_config(), "head")


def reset_db() -> None:
    """Xóa toàn bộ bảng (kể cả bảng phiên bản của Alembic) rồi tạo lại theo migration."""
    from . import models  # noqa: F401

    with engine.begin() as conn:
        # Không chờ khóa vô hạn: nếu còn phiên khác giữ bảng, báo lỗi thay vì treo.
        conn.execute(text("SET LOCAL lock_timeout = '30s'"))
        Base.metadata.drop_all(conn)
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    init_db()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
