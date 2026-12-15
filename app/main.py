import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.middleware import RequestLoggingMiddleware
from app.api.routers import api_router, health
from app.core.config import settings
from app.core.logging import setup_logging

setup_logging(settings.log_level, settings.log_json)
logger = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info(
        "app started",
        extra={
            "app": settings.app_name,
            "version": settings.app_version,
            "environment": settings.environment,
            "log_json": settings.log_json,
        },
    )
    if settings.environment.lower() == "production" and not settings.api_key:
        logger.warning(
            "API_KEY is empty in production: write endpoints are open. "
            "Set API_KEY and restrict CORS_ORIGINS before exposing the API."
        )
    if settings.environment.lower() == "production" and "*" in settings.cors_origins:
        logger.warning("CORS_ORIGINS=* in production: restrict it to trusted origins.")
    yield
    logger.info("app stopped")


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Сбор и хранение данных радиационного и экологического мониторинга "
        "(rad.org.by, orsha-ecokarta.gov.by), геопривязка, CSV-загрузка и выгрузка."
    ),
    lifespan=lifespan,
    openapi_tags=[
        {"name": "meta", "description": "Самоописание API и статистика"},
        {"name": "catalog", "description": "Источники, параметры, запуск сбора"},
        {"name": "runs", "description": "История запусков сбора"},
        {"name": "stations", "description": "Станции и GeoJSON для карты"},
        {"name": "measurements", "description": "Измерения и CSV-выгрузка"},
        {"name": "exports", "description": "Алиасы выгрузки"},
        {"name": "uploads", "description": "Загрузка новых CSV"},
        {"name": "snapshots", "description": "Сырые снимки ответов источников"},
        {"name": "health", "description": "Liveness/readiness"},
    ],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count", "X-Row-Count", "X-Truncated", "X-Request-ID"],
)
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(RequestLoggingMiddleware)

app.include_router(health.router)
app.include_router(api_router, prefix="/api/v1")
app.mount("/monitor", StaticFiles(directory=Path(__file__).with_name("frontend"), html=True), name="monitor")


@app.get("/", include_in_schema=False)
def root() -> dict:
    return {
        "app": settings.app_name,
        "version": settings.app_version,
        "docs": "/docs",
        "monitor": "/monitor/",
        "openapi": "/openapi.json",
        "api": "/api/v1",
        "health": "/health",
        "metrics": "/metrics",
    }
