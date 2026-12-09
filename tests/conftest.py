import contextlib
import os
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from testcontainers.community.postgres import PostgresContainer

from app.models import Base

POSTGRES_IMAGE = "postgres:16-alpine"


@pytest.fixture(scope="session")
def postgres_container():
    """PostgreSQL для интеграционных тестов поднимается Testcontainers."""
    container = None
    try:
        container = PostgresContainer(
            POSTGRES_IMAGE,
            username="eco",
            password="eco",
            dbname="eco_test",
            driver="psycopg",
        )
        container.start()
    except Exception as exc:  # pragma: no cover - зависит от окружения
        if container is not None:
            with contextlib.suppress(Exception):
                container.stop()
        # В CI отсутствие Docker/Testcontainers — ошибка, локально — skip.
        if os.getenv("CI"):
            raise
        pytest.skip(f"Testcontainers/Docker недоступен: {type(exc).__name__}: {exc}")
    try:
        yield container
    finally:
        container.stop()


@pytest.fixture(scope="session")
def pg_engine(postgres_container):
    host = postgres_container.get_container_host_ip()
    port = postgres_container.get_exposed_port(5432)
    url = f"postgresql+psycopg://eco:eco@{host}:{port}/eco_test"
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            Base.metadata.drop_all(conn)
            Base.metadata.create_all(conn)
    except Exception:
        engine.dispose()
        raise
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
