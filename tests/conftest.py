import os
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.models import Base


def _test_url() -> str | None:
    return os.getenv("TEST_DATABASE_URL")


@pytest.fixture(scope="session")
def pg_engine():
    url = _test_url()
    if not url:
        pytest.skip("TEST_DATABASE_URL не задан")
    parsed = make_url(url)
    if not parsed.database or not parsed.database.endswith("_test"):
        pytest.skip("TEST_DATABASE_URL должен указывать на отдельную БД, оканчивающуюся на _test")
    admin = create_engine(parsed.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": parsed.database}
        ).scalar()
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{parsed.database}"'))
    admin.dispose()

    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            Base.metadata.drop_all(conn)
            Base.metadata.create_all(conn)
    except Exception as exc:  # pragma: no cover
        # Если TEST_DATABASE_URL задан явно (CI), это ошибка, а не повод skip.
        raise RuntimeError(f"не удалось подготовить тестовую БД: {exc}") from exc
    yield engine
    engine.dispose()


@pytest.fixture()
def db(pg_engine) -> Iterator[Session]:
    SessionTest = sessionmaker(pg_engine, expire_on_commit=False)
    with SessionTest() as session:
        for table in reversed(Base.metadata.sorted_tables):
            session.execute(text(f'TRUNCATE TABLE "{table.name}" RESTART IDENTITY CASCADE'))
        session.commit()
        yield session
