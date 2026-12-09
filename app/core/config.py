from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки из окружения/.env. Все значения имеют безопасные дефолты для docker compose."""

    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", case_sensitive=False, enable_decoding=False
    )

    app_name: str = "GeoRadar Eco Monitoring API"
    app_version: str = "1.0.0"
    environment: str = "production"
    debug: bool = False

    database_url: str = "postgresql+psycopg://eco:eco@db:5432/eco"
    redis_url: str = "redis://redis:6379/0"
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None

    log_level: str = "INFO"
    log_json: bool = True

    # HTTP-клиент источников.
    http_timeout_seconds: float = 90.0
    http_user_agent: str = (
        "GeoRadar/1.0 (+https://rad.org.by/monitoring/radiation.html; eco monitoring collector)"
    )
    # У orsha-ecokarta.gov.by просрочен сертификат (проверено 2026-12-09).
    # false — собирать данные, но логировать предупреждение. После починки сертификата
    # поставьте ORSHA_VERIFY_TLS=true.
    orsha_verify_tls: bool = False

    # Расписание Celery beat, минуты.
    rad_collect_interval_minutes: int = Field(default=60, ge=5, le=1440)
    orsha_collect_interval_minutes: int = Field(default=360, ge=15, le=10080)
    water_collect_interval_minutes: int = Field(default=1440, ge=60, le=43200)

    # Хранить gzip-снимки сырых ответов источников (полные данные на будущее).
    store_raw_snapshots: bool = True
    snapshot_retention_days: int = Field(default=365, ge=1, le=3650)

    max_upload_mb: int = Field(default=50, ge=1, le=500)
    export_max_rows: int = Field(default=1_000_000, ge=1000, le=10_000_000)

    # Необязательный ключ для POST-ручек (сбор, загрузка). Пусто = без авторизации.
    api_key: str | None = None
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value):
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def result_backend(self) -> str:
        return self.celery_result_backend or self.redis_url


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
