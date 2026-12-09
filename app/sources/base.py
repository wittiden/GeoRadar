"""Базовый класс адаптеров источников.

Адаптер не знает про БД и планировщик: он скачивает данные, приводит их к
единому контракту и возвращает SourceData (станции + измерения). Сырые ответы
складываются через snapshot_sink.
"""
from __future__ import annotations

import json
import logging
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from lxml import etree
from pydantic import ValidationError
from rapidfuzz import fuzz, process

from app.contract import MeasurementIn, StationIn
from app.core.config import settings

logger = logging.getLogger(__name__)
SEED_DIR = Path(__file__).resolve().parent / "seed"

SnapshotSink = Callable[..., str]


class SourceError(RuntimeError):
    """Источник недоступен или отдал неожиданный формат."""


@dataclass
class SourceData:
    measurements: list[MeasurementIn] = field(default_factory=list)
    stations: list[StationIn] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def safe_measurement(errors: list[str], **kwargs) -> MeasurementIn | None:
    """Создаёт MeasurementIn; битую строку источника пропускает, а не роняет сбор."""
    try:
        return MeasurementIn(**kwargs)
    except (ValidationError, ValueError) as exc:
        if len(errors) < 100:
            station = kwargs.get("station")
            label = getattr(station, "name", "?")
            errors.append(f"{label} / {kwargs.get('parameter')}: {exc}")
        return None


class BaseAdapter(ABC):
    code: str
    title: str
    url: str
    description: str
    datasets: tuple[str, ...] = ()
    schedule_minutes: int = 60
    verify_tls: bool = True

    def __init__(
        self,
        snapshot_sink: SnapshotSink | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float | None = None,
    ) -> None:
        self.snapshot_sink = snapshot_sink
        self._client = httpx.Client(
            timeout=timeout or settings.http_timeout_seconds,
            follow_redirects=True,
            verify=self.verify_tls,
            transport=transport,
            headers={
                "User-Agent": settings.http_user_agent,
                "Accept": "*/*",
                "Accept-Language": "ru,en;q=0.8",
            },
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        self.close()

    # ------------------------------------------------------------------
    # HTTP + снимки
    # ------------------------------------------------------------------
    def get_bytes(
        self,
        url: str,
        dataset: str,
        *,
        referer: str | None = None,
        attempts: int = 4,
        non_empty: bool = True,
        item_count: int | None = None,
    ) -> bytes:
        headers = {"Referer": referer} if referer else None
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                response = self._client.get(url, headers=headers)
                response.raise_for_status()
                content = response.content
                if non_empty and not content.strip():
                    raise SourceError(f"{url}: пустой ответ")
                if self.snapshot_sink and content:
                    self.snapshot_sink(
                        source=self.code,
                        dataset=dataset,
                        url=url,
                        content=content,
                        item_count=item_count,
                    )
                return content
            except (httpx.HTTPError, SourceError) as exc:
                last_error = exc
                logger.warning(
                    "source request failed", extra={"source": self.code, "url": url, "attempt": attempt, "error": str(exc)}
                )
                if attempt < attempts:
                    time.sleep(min(2 ** (attempt - 1), 8))
        raise SourceError(f"{url}: {last_error}") from last_error

    # ------------------------------------------------------------------
    # Разбор ответов
    # ------------------------------------------------------------------
    @staticmethod
    def decode(content: bytes) -> str:
        for encoding in ("utf-8-sig", "utf-8", "cp1251"):
            try:
                return content.decode(encoding)
            except UnicodeDecodeError:
                continue
        return content.decode("utf-8", "replace")

    @classmethod
    def parse_xml(cls, content: bytes) -> etree._Element:
        text = cls.decode(content)
        # rad.org.by объявляет utf-8, но отдаёт cp1251. Декодировали выше,
        # теперь убираем исходный declaration и парсим уже корректный UTF-8.
        text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)
        try:
            return etree.fromstring(text.encode("utf-8"))
        except etree.XMLSyntaxError as exc:
            raise SourceError(f"некорректный XML: {exc}") from exc

    @classmethod
    def parse_rss(cls, content: bytes) -> list[dict[str, Any]]:
        root = cls.parse_xml(content)
        items: list[dict[str, Any]] = []
        for item in root.iter("item"):
            row: dict[str, Any] = {}
            for child in item:
                tag = etree.QName(child).localname
                row[tag] = (child.text or "").strip()
            items.append(row)
        return items

    @staticmethod
    def extract_js_array(html: str, variable: str) -> list:
        match = re.search(rf"var\s+{re.escape(variable)}\s*=\s*(\[.*?\])\s*;", html, re.S)
        if not match:
            return []
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise SourceError(f"не удалось разобрать var {variable}: {exc}") from exc

    @staticmethod
    def parse_local_datetime(value: str) -> datetime:
        from app.contract import parse_datetime

        return parse_datetime(value)

    @staticmethod
    def load_seed(name: str) -> list[dict]:
        path = SEED_DIR / name
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def fuzzy_match(
        target: str, candidates: dict[str, Any], threshold: float = 72
    ) -> tuple[str, Any] | tuple[None, None]:
        if not target or not candidates:
            return None, None
        match = process.extractOne(target, list(candidates), scorer=fuzz.token_set_ratio)
        if match and match[1] >= threshold:
            return match[0], candidates[match[0]]
        return None, None

    @abstractmethod
    def fetch(self) -> SourceData:
        raise NotImplementedError
