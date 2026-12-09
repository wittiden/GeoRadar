"""Адаптеры rad.org.by: радиация, воздух, ИКАВ, поверхностные воды.

Координаты постов берутся с карт-виджетов того же сайта:
  /function/rad-map?ln=ru, /function/air-map?ln=ru,
  /function/air-ikv, /function/water-data?view=min

Виджеты иногда отдают пустой ответ (балансировщик/кэш). Поэтому:
1) до 6 попыток получить непустой массив;
2) если не вышло — офлайн-справочник app/sources/seed/*.json;
3) если и там нет поста — строка отклоняется с ошибкой, а не получает
   выдуманные координаты.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta
from decimal import Decimal
from email.utils import parsedate_to_datetime

from app.contract import (
    MINSK,
    GeoQuality,
    MeasurementIn,
    PeriodKind,
    StationIn,
    StationKind,
    ValueQualifier,
    normalize_unit,
    parse_ru_class,
    split_value_unit,
    to_minsk,
    year_start,
)
from app.core.config import settings
from app.sources.base import BaseAdapter, SourceData, SourceError, safe_measurement

logger = logging.getLogger(__name__)

RAD_PAGE = "https://rad.org.by/monitoring/radiation.html"
AIR_PAGE = "https://rad.org.by/monitoring/air.html"
WATER_PAGE = "https://rad.org.by/monitoring/aqua.html"

AIR_PARAMS: dict[str, tuple[str, str]] = {
    "2": ("air_so2_pdk", "Серы диоксид, воздух, доли ПДК"),
    "4": ("air_co_pdk", "Углерод оксид, воздух, доли ПДК"),
    "5": ("air_no2_pdk", "Азота диоксид, воздух, доли ПДК"),
    "6": ("air_no_pdk", "Азота оксид, воздух, доли ПДК"),
    "7": ("air_o3_pdk", "Приземный озон, воздух, доли ПДК"),
    "46": ("air_o_xylene", "О-Ксилол, воздух"),
    "200": ("air_pm10_pdk", "ТЧ-10, воздух, доли ПДК (за предыдущие сутки)"),
    "203": ("air_pm25_pdk", "ТЧ-2,5, воздух, доли ПДК (за предыдущие сутки)"),
}
PM_IDS = {"200", "203"}

IKAV_PARAMS: dict[str, str] = {
    "NO2": "ikav_no2",
    "CO": "ikav_co",
    "SO2": "ikav_so2",
    "O3": "ikav_o3",
}

WATER_PARAMS: dict[str, str] = {
    "bio": "water_class_bio",
    "chem": "water_class_chem",
}


def _clean(value: str) -> str:
    return " ".join((value or "").split()).strip()


def _pub_datetime(value: str) -> datetime:
    dt = parsedate_to_datetime(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=MINSK)
    return dt


def _previous_day_start(value: datetime) -> datetime:
    local = to_minsk(value)
    start = datetime(local.year, local.month, local.day, tzinfo=MINSK) - timedelta(days=1)
    return start


def _as_class(value) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, int):
        return value if 1 <= value <= 5 else None
    text = str(value).strip()
    if text.isdigit():
        return int(text)
    try:
        return parse_ru_class(text)
    except ValueError:
        return None


class _RadMapMixin(BaseAdapter):
    """Общие методы для карт-виджетов rad.org.by."""

    map_url: str
    map_var: str = "posts"
    page_url: str

    def map_posts(self, dataset: str) -> list[dict]:
        for attempt in range(6):
            try:
                content = self.get_bytes(self.map_url, dataset, referer=self.page_url, attempts=1)
                posts = self.extract_js_array(self.decode(content), self.map_var)
                if posts:
                    return posts
            except SourceError:
                pass
            if attempt < 5:
                time.sleep(1.0)
        return []

    def rss_items(self, url: str, dataset: str) -> list[dict]:
        for attempt in range(6):
            try:
                content = self.get_bytes(url, dataset, referer=self.page_url, attempts=1)
                items = self.parse_rss(content)
                if items:
                    return items
            except SourceError:
                pass
            if attempt < 5:
                time.sleep(1.0)
        return []


class RadRadiationAdapter(_RadMapMixin):
    code = "rad_rss"
    title = "rad.org.by — мощность дозы гамма-излучения"
    url = RAD_PAGE
    description = "42–43 поста радиационного мониторинга, значение и координаты с карты сайта."
    datasets = ("radiation.xml", "rad-map")
    schedule_minutes = settings.rad_collect_interval_minutes
    map_url = "https://rad.org.by/function/rad-map?ln=ru"
    page_url = RAD_PAGE

    def fetch(self) -> SourceData:
        items = self.rss_items("https://rad.org.by/radiation.xml", "radiation.xml")
        posts = self.map_posts("rad-map")
        seed = self.load_seed("rad_radiation.json")
        source_posts = posts or seed
        coords: dict[str, dict] = {_clean(post.get("name", "")): post for post in source_posts}

        stations: list[StationIn] = []
        for name, post in coords.items():
            if not name:
                continue
            stations.append(
                StationIn(
                    source=self.code,
                    external_id=name,
                    name=name,
                    kind=StationKind.radiation_post,
                    address=_clean(post.get("address", "")) or None,
                    lat=float(post["lat"]),
                    lon=float(post["lon"]),
                    geo_quality=GeoQuality.source,
                )
            )

        measurements: list[MeasurementIn] = []
        errors: list[str] = []

        if items:
            for item in items:
                name = _clean(item.get("title", ""))
                post = coords.get(name)
                if post is None:
                    _, post = self.fuzzy_match(name, coords)
                if post is None:
                    errors.append(f"нет координат для поста {name!r}")
                    continue
                try:
                    measured_at = _pub_datetime(item.get("pubDate", ""))
                except (TypeError, ValueError):
                    errors.append(f"{name}: не разобрана дата {item.get('pubDate')!r}")
                    continue
                try:
                    if item.get("rad"):
                        value = Decimal(str(item["rad"]).replace(",", "."))
                        qualifier = ValueQualifier.eq
                    else:
                        value, _, qualifier = split_value_unit(item.get("description", ""))
                except (ValueError, ArithmeticError):
                    errors.append(f"{name}: не разобрано значение {item.get('rad')!r}")
                    continue
                measurement = safe_measurement(
                    errors,
                    station=StationIn(
                        source=self.code,
                        external_id=name,
                        name=name,
                        kind=StationKind.radiation_post,
                        address=_clean(post.get("address", "")) or None,
                        lat=float(post["lat"]),
                        lon=float(post["lon"]),
                        geo_quality=GeoQuality.source,
                    ),
                    parameter="gamma_dose_rate",
                    parameter_name="Мощность дозы гамма-излучения",
                    value=value,
                    unit="uSv/h",
                    measured_at=measured_at,
                    period_kind=PeriodKind.instant,
                    value_qualifier=qualifier,
                    source_url=RAD_PAGE,
                    raw={"rss": item, "map": post},
                )
                if measurement is not None:
                    measurements.append(measurement)
        elif posts:
            # RSS недоступен, но карта содержит те же значения — не теряем срез.
            for post in posts:
                try:
                    value = Decimal(str(post["value"]).replace(",", "."))
                    measured_at = self.parse_local_datetime(post["date"])
                except (KeyError, ValueError, ArithmeticError):
                    continue
                name = _clean(post.get("name", ""))
                measurement = safe_measurement(
                    errors,
                    station=StationIn(
                        source=self.code,
                        external_id=name,
                        name=name,
                        kind=StationKind.radiation_post,
                        lat=float(post["lat"]),
                        lon=float(post["lon"]),
                        geo_quality=GeoQuality.source,
                    ),
                    parameter="gamma_dose_rate",
                    parameter_name="Мощность дозы гамма-излучения",
                    value=value,
                    unit="uSv/h",
                    measured_at=measured_at,
                    source_url=RAD_PAGE,
                    raw={"map": post},
                )
                if measurement is not None:
                    measurements.append(measurement)
        else:
            errors.append("radiation.xml и rad-map пусты")

        return SourceData(measurements=measurements, stations=stations, errors=errors)


class RadAirAdapter(_RadMapMixin):
    code = "rad_air_rss"
    title = "rad.org.by — загрязнение атмосферного воздуха"
    url = AIR_PAGE
    description = "19 постов, концентрации в долях ПДК; координаты — с карты сайта."
    datasets = ("rss-air-avto.xml", "air-map")
    schedule_minutes = settings.rad_collect_interval_minutes
    map_url = "https://rad.org.by/function/air-map?ln=ru"
    page_url = AIR_PAGE

    def _station(self, name: str, post: dict) -> StationIn:
        return StationIn(
            source=self.code,
            external_id=name,
            name=name,
            kind=StationKind.air_post,
            address=_clean(post.get("address", "")) or None,
            lat=float(post["lat"]),
            lon=float(post["lon"]),
            geo_quality=GeoQuality.source,
        )

    def _from_posts(self, posts: list[dict], errors: list[str]) -> list[MeasurementIn]:
        result: list[MeasurementIn] = []
        for post in posts:
            name = _clean(post.get("name", ""))
            try:
                measured_at = self.parse_local_datetime(post["date"])
            except (KeyError, ValueError):
                continue
            for pollutant_id, sub in (post.get("subs") or {}).items():
                pollutant_id = str(pollutant_id)
                value_raw = str(sub.get("value", "")).strip()
                if not value_raw:
                    continue
                view = str(sub.get("view", "")).strip()
                try:
                    value, unit, qualifier = split_value_unit(f"{value_raw} {sub.get('units', '')}")
                except ValueError:
                    continue
                # «view» — человекочитаемое значение; для <0.01 в numeric-поле
                # часто лежит 0. Берём границу из view, чтобы не потерять смысл.
                try:
                    view_value, view_unit, view_qualifier = split_value_unit(view)
                    if view_qualifier != ValueQualifier.eq:
                        value = view_value
                        qualifier = view_qualifier
                        if view_unit:
                            unit = view_unit
                except ValueError:
                    pass
                code, param_name = AIR_PARAMS.get(
                    pollutant_id, (f"rad_air_ing{pollutant_id}", _clean(sub.get("name", "")) or f"Вещество {pollutant_id}")
                )
                when = _previous_day_start(measured_at) if pollutant_id in PM_IDS else measured_at
                measurement = safe_measurement(
                    errors,
                    station=self._station(name, post),
                    parameter=code,
                    parameter_name=param_name,
                    value=value,
                    unit=normalize_unit(unit),
                    measured_at=when,
                    period_kind=PeriodKind.day if pollutant_id in PM_IDS else PeriodKind.instant,
                    value_qualifier=qualifier,
                    source_url=AIR_PAGE,
                    raw={"map": post, "sub": sub},
                )
                if measurement is not None:
                    result.append(measurement)
        return result

    def _from_rss(self, items: list[dict], coords: dict[str, dict]) -> tuple[list[MeasurementIn], list[str]]:
        result: list[MeasurementIn] = []
        errors: list[str] = []
        for item in items:
            title = _clean(item.get("title", ""))
            post = coords.get(title)
            if post is None:
                _, post = self.fuzzy_match(title, coords)
            if post is None:
                errors.append(f"нет координат для поста {title!r}")
                continue
            station_name = _clean(post.get("name", "")) or title
            try:
                pub = _pub_datetime(item.get("pubDate", ""))
            except (TypeError, ValueError):
                errors.append(f"{title}: не разобрана дата")
                continue
            for key, raw_value in item.items():
                if not key.startswith("ing") or not key[3:].isdigit():
                    continue
                pollutant_id = key[3:]
                try:
                    value, unit, qualifier = split_value_unit(raw_value)
                except ValueError:
                    errors.append(f"{title}: не разобрано {key}={raw_value!r}")
                    continue
                # В теге <0.01 превращается в 0; если карта рядом сохранила
                # «<0.01» во view, восстанавливаем и границу, и квалификатор.
                map_sub = (post.get("subs") or {}).get(pollutant_id)
                if map_sub:
                    try:
                        view_value, view_unit, view_qualifier = split_value_unit(
                            str(map_sub.get("view", "")).strip()
                        )
                        if view_qualifier != ValueQualifier.eq:
                            value = view_value
                            qualifier = view_qualifier
                            if view_unit:
                                unit = view_unit
                    except ValueError:
                        pass
                code, param_name = AIR_PARAMS.get(
                    pollutant_id, (f"rad_air_ing{pollutant_id}", f"Вещество {pollutant_id}")
                )
                when = _previous_day_start(pub) if pollutant_id in PM_IDS else pub
                measurement = safe_measurement(
                    errors,
                    station=self._station(station_name, post),
                    parameter=code,
                    parameter_name=param_name,
                    value=value,
                    unit=normalize_unit(unit),
                    measured_at=when,
                    period_kind=PeriodKind.day if pollutant_id in PM_IDS else PeriodKind.instant,
                    value_qualifier=qualifier,
                    source_url=AIR_PAGE,
                    raw={"rss": item},
                )
                if measurement is not None:
                    result.append(measurement)
        return result, errors

    def fetch(self) -> SourceData:
        items = self.rss_items("https://rad.org.by/rss-air-avto.xml", "rss-air-avto.xml")
        posts = self.map_posts("air-map")
        seed = self.load_seed("rad_air.json")
        station_source = posts or seed
        stations = [
            self._station(_clean(post["name"]), post)
            for post in station_source
            if _clean(post.get("name", ""))
        ]
        errors: list[str] = []
        if items:
            # Официальный RSS — основной источник значений; карта/seed — координаты.
            coords: dict[str, dict] = {}
            for post in seed:
                if post.get("rss_title"):
                    coords[_clean(post["rss_title"])] = post
            for post in posts:
                name = _clean(post.get("name", ""))
                address = _clean(post.get("address", ""))
                coords.setdefault(_clean(f"{name}, {address}" if address else name), post)
            measurements, errors = self._from_rss(items, coords)
        elif posts:
            measurements = self._from_posts(posts, errors)
        else:
            measurements = []
            errors.append("rss-air-avto.xml и air-map пусты")
        return SourceData(measurements=measurements, stations=stations, errors=errors)


class RadIkavAdapter(_RadMapMixin):
    code = "rad_ikav_rss"
    title = "rad.org.by — индекс качества атмосферного воздуха (ИКАВ)"
    url = AIR_PAGE
    description = "15 постов, классы качества по NO2, CO, SO2, O3; координаты — с карты сайта."
    datasets = ("rss-air-ikv.xml", "air-ikv")
    schedule_minutes = settings.rad_collect_interval_minutes
    map_url = "https://rad.org.by/function/air-ikv"
    page_url = AIR_PAGE

    def _station(self, name: str, post: dict) -> StationIn:
        return StationIn(
            source=self.code,
            external_id=name,
            name=name,
            kind=StationKind.air_post,
            address=_clean(post.get("address", "")) or None,
            lat=float(post["lat"]),
            lon=float(post["lon"]),
            geo_quality=GeoQuality.source,
        )

    def fetch(self) -> SourceData:
        posts = self.map_posts("air-ikv")
        items = self.rss_items("https://rad.org.by/rss-air-ikv.xml", "rss-air-ikv.xml")
        seed = self.load_seed("rad_ikav.json")
        station_source = posts or seed
        stations = [
            self._station(_clean(post["name"]), post)
            for post in station_source
            if _clean(post.get("name", ""))
        ]

        measurements: list[MeasurementIn] = []
        errors: list[str] = []
        coords: dict[str, dict] = {}
        for post in seed:
            if post.get("rss_title"):
                coords[_clean(post["rss_title"])] = post
        for post in posts:
            name = _clean(post.get("name", ""))
            address = _clean(post.get("address", ""))
            coords.setdefault(_clean(f"{name}, {address}" if address else name), post)

        if items:
            # Официальный RSS — значения; карта/seed — координаты.
            for item in items:
                title = _clean(item.get("title", ""))
                post = coords.get(title)
                if post is None:
                    _, post = self.fuzzy_match(title, coords)
                if post is None:
                    errors.append(f"нет координат для поста {title!r}")
                    continue
                name = _clean(post.get("name", "")) or title
                try:
                    pub = _pub_datetime(item.get("pubDate", ""))
                except (TypeError, ValueError):
                    errors.append(f"{title}: не разобрана дата")
                    continue
                for key, code in IKAV_PARAMS.items():
                    value = _as_class(item.get(key))
                    if value is None:
                        continue
                    measurement = safe_measurement(
                        errors,
                        station=self._station(name, post),
                        parameter=code,
                        parameter_name=f"ИКАВ по {key}",
                        value=Decimal(value),
                        unit="class",
                        measured_at=pub,
                        period_kind=PeriodKind.instant,
                        source_url=AIR_PAGE,
                        raw={"rss": item},
                    )
                    if measurement is not None:
                        measurements.append(measurement)
        elif posts:
            for post in posts:
                name = _clean(post.get("name", ""))
                try:
                    measured_at = self.parse_local_datetime(post["date"])
                except (KeyError, ValueError):
                    continue
                for key, code in IKAV_PARAMS.items():
                    value = _as_class(post.get(key))
                    if value is None:
                        continue
                    measurement = safe_measurement(
                        errors,
                        station=self._station(name, post),
                        parameter=code,
                        parameter_name=f"ИКАВ по {key}",
                        value=Decimal(value),
                        unit="class",
                        measured_at=measured_at,
                        period_kind=PeriodKind.instant,
                        source_url=AIR_PAGE,
                        raw={"map": post},
                    )
                    if measurement is not None:
                        measurements.append(measurement)
        else:
            errors.append("rss-air-ikv.xml и air-ikv пусты")

        return SourceData(measurements=measurements, stations=stations, errors=errors)


class RadWaterAdapter(_RadMapMixin):
    code = "rad_water_rss"
    title = "rad.org.by — классы качества поверхностных вод"
    url = WATER_PAGE
    description = "197 пунктов наблюдений, классы по гидробиологическим и гидрохимическим показателям."
    datasets = ("rss-water.xml", "water-data")
    schedule_minutes = settings.water_collect_interval_minutes
    map_url = "https://rad.org.by/function/water-data?view=min"
    map_var = "waterInfo"
    page_url = WATER_PAGE

    def _station(self, post: dict) -> StationIn:
        post_id = str(post["id_post"])
        address = _clean(post.get("address", ""))
        name = _clean(post.get("name", ""))
        full_name = f"{address}, {name}" if address and address not in name else name
        return StationIn(
            source=self.code,
            external_id=post_id,
            name=full_name,
            kind=StationKind.water_post,
            address=address or None,
            lat=float(post["lat"]),
            lon=float(post["lon"]),
            geo_quality=GeoQuality.source,
        )

    def _from_posts(self, posts: list[dict], errors: list[str]) -> list[MeasurementIn]:
        result: list[MeasurementIn] = []
        for post in posts:
            try:
                station = self._station(post)
            except (KeyError, ValueError):
                continue
            for key, code in WATER_PARAMS.items():
                value = _as_class(post.get(key))
                if value is None:
                    continue
                year = post.get(f"{key}_year") or post.get("year") or post.get("date")
                if not year:
                    continue
                measurement = safe_measurement(
                    errors,
                    station=station,
                    parameter=code,
                    parameter_name="Класс качества воды по гидробиологическим показателям"
                    if key == "bio"
                    else "Класс качества воды по гидрохимическим показателям",
                    value=Decimal(value),
                    unit="class",
                    measured_at=year_start(int(year)),
                    period_kind=PeriodKind.year,
                    source_url=WATER_PAGE,
                    raw={"map": post},
                )
                if measurement is not None:
                    result.append(measurement)
        return result

    def _from_rss(
        self,
        items: list[dict],
        coords_posts: list[dict],
        map_by_id: dict[int, dict],
        errors: list[str],
    ) -> list[MeasurementIn]:
        result: list[MeasurementIn] = []
        by_id = {int(post["id_post"]): post for post in coords_posts if post.get("id_post")}
        for item in items:
            try:
                post_id = int(item.get("guid", ""))
            except ValueError:
                errors.append(f"некорректный guid {item.get('guid')!r}")
                continue
            coord_post = by_id.get(post_id)
            if coord_post is None:
                errors.append(f"нет координат для пункта guid={post_id}")
                continue
            map_post = map_by_id.get(post_id)
            try:
                station = self._station(coord_post)
            except (KeyError, ValueError) as exc:
                errors.append(f"guid={post_id}: {exc}")
                continue
            year_match = re.search(r"\((\d{4})\s+год\)", item.get("description", ""))
            if year_match:
                year = int(year_match.group(1))
            elif map_post:
                year = map_post.get("bio_year") or map_post.get("chem_year") or map_post.get("year")
            else:
                year = None
            if not year:
                try:
                    year = _pub_datetime(item.get("pubDate", "")).year
                except (TypeError, ValueError):
                    errors.append(f"guid={post_id}: не разобран год")
                    continue
            for key, code in WATER_PARAMS.items():
                value = _as_class(item.get(key))
                if value is None and map_post:
                    value = _as_class(map_post.get(key))
                if value is None:
                    continue
                measurement = safe_measurement(
                    errors,
                    station=station,
                    parameter=code,
                    parameter_name="Класс качества воды по гидробиологическим показателям"
                    if key == "bio"
                    else "Класс качества воды по гидрохимическим показателям",
                    value=Decimal(value),
                    unit="class",
                    measured_at=year_start(int(year)),
                    period_kind=PeriodKind.year,
                    source_url=WATER_PAGE,
                    raw={"rss": item, "map": map_post or coord_post},
                )
                if measurement is not None:
                    result.append(measurement)
        return result

    def fetch(self) -> SourceData:
        posts = self.map_posts("water-data")
        items = self.rss_items("https://rad.org.by/rss-water.xml", "rss-water.xml")
        seed = self.load_seed("rad_water.json")
        # Координаты: живая карта, иначе офлайн-seed. Seed НЕ используется как
        # источник значений — только как справочник координат.
        coords_posts = posts or seed
        stations = []
        for post in coords_posts:
            try:
                stations.append(self._station(post))
            except (KeyError, ValueError):
                continue

        errors: list[str] = []
        if items:
            map_by_id = {int(post["id_post"]): post for post in posts if post.get("id_post")}
            measurements = self._from_rss(items, coords_posts, map_by_id, errors)
        elif posts:
            # RSS пуст, но виджет отдаёт свежие значения — используем их и
            # помечаем запуск partial.
            measurements = self._from_posts(posts, errors)
            errors.append("rss-water.xml пуст, использована карта water-data")
        else:
            measurements = []
            errors.append("rss-water.xml и water-data пусты; seed используется только для координат")

        return SourceData(measurements=measurements, stations=stations, errors=errors)
