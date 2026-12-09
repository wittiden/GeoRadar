"""Адаптер orsha-ecokarta.gov.by (Drupal Views API).

Источник отдаёт:
* справочники станций: monitoring_aa_orsha, ala_place, lca_place,
  saemission-orsha, ac_air_place;
* суточные измерения воздуха: monitoring_aas_orsha;
* месячные/квартальные/годовые измерения выбросов: ac_air_place_substances;
* разрешённые валовые выбросы: orsha-ap-substances (сохраняем снимок, не
  разворачиваем в измерения, потому что у записей нет периода).

Координаты приходят в field_geolocation строкой «Широта: ... Долгота: ...».
"""
from __future__ import annotations

import json
import logging
from decimal import Decimal, InvalidOperation

from pydantic import ValidationError

from app.contract import (
    GeoQuality,
    MeasurementIn,
    StationIn,
    StationKind,
    normalize_unit,
    parse_ru_coords,
    parse_ru_period,
)
from app.core.config import settings
from app.sources.base import BaseAdapter, SourceData, SourceError, safe_measurement

logger = logging.getLogger(__name__)

API_BASE = "https://orsha-ecokarta.gov.by/api/"
PAGE_URL = "https://orsha-ecokarta.gov.by/monitoring-atmosfernogo-vozduha"

STATION_DATASETS: tuple[tuple[str, StationKind], ...] = (
    ("monitoring_aa_orsha", StationKind.air_post),
    ("ala_place", StationKind.industrial_site),
    ("lca_place", StationKind.industrial_site),
    ("saemission-orsha", StationKind.industrial_site),
    ("ac_air_place", StationKind.industrial_site),
)

AIR_PARAMS: dict[str, tuple[str, str]] = {
    "10": ("air_pm_total", "Твёрдые частицы (недифференцированная пыль/аэрозоль), воздух"),
    "2": ("air_co", "Углерод оксид, воздух"),
    "12": ("air_no2", "Азота диоксид, воздух"),
    "4": ("air_so2", "Серы диоксид, воздух"),
    "13": ("air_formaldehyde", "Формальдегид, воздух"),
}

EMIS_PARAMS: dict[str, tuple[str, str]] = {
    "10": ("emis_pm_total", "Твёрдые частицы, выброс"),
    "201": ("emis_co", "Углерод оксид, выброс"),
    "84": ("emis_no2", "Азот (IV) оксид, выброс"),
}


def _json_nodes(content: bytes) -> list[dict]:
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as exc:
        raise SourceError(f"источник отдал не JSON: {exc}") from exc
    nodes = payload.get("nodes") if isinstance(payload, dict) else None
    if not isinstance(nodes, list):
        raise SourceError("в ответе нет массива nodes")
    return nodes


def _node(row: dict) -> dict:
    return row.get("node", row)


def _decimal(value) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value).replace(",", ".").replace("\u00a0", "").strip())
    except (InvalidOperation, ValueError):
        return None


class OrshaAdapter(BaseAdapter):
    code = "orsha_ecokarta"
    title = "orsha-ecokarta.gov.by — воздух и выбросы, г. Орша"
    url = PAGE_URL
    description = (
        "Посты наблюдения за воздухом, предприятия, суточные концентрации и выбросы; "
        "координаты приходят из API (field_geolocation)."
    )
    datasets = (
        "monitoring_aa_orsha",
        "ala_place",
        "lca_place",
        "saemission-orsha",
        "ac_air_place",
        "monitoring_aas_orsha",
        "ac_air_place_substances",
        "orsha-ap-substances",
    )
    schedule_minutes = settings.orsha_collect_interval_minutes
    verify_tls = settings.orsha_verify_tls

    # ------------------------------------------------------------------
    def _get_json(self, endpoint: str) -> list[dict]:
        content = self.get_bytes(
            API_BASE + endpoint,
            endpoint,
            referer=PAGE_URL,
            attempts=2,
            non_empty=False,
        )
        return _json_nodes(content)

    def _station(self, node: dict, kind: StationKind) -> StationIn | None:
        try:
            lat, lon = parse_ru_coords(node.get("field_geolocation", ""))
        except ValueError:
            return None
        return StationIn(
            source=self.code,
            external_id=str(node["Nid"]),
            name=node.get("title") or f"Станция {node['Nid']}",
            kind=kind,
            address=node.get("nothing") or None,
            lat=lat,
            lon=lon,
            geo_quality=GeoQuality.source,
        )

    def _load_stations(self, errors: list[str]) -> dict[str, StationIn]:
        stations: dict[str, StationIn] = {}
        for endpoint, kind in STATION_DATASETS:
            try:
                nodes = self._get_json(endpoint)
            except Exception as exc:
                errors.append(f"{endpoint}: {type(exc).__name__}: {exc}")
                continue
            for row in nodes:
                node = _node(row)
                try:
                    station = self._station(node, kind)
                except (KeyError, ValueError, ValidationError) as exc:
                    errors.append(f"{endpoint}: Nid={node.get('Nid')}: {exc}")
                    continue
                if station is None:
                    errors.append(f"{endpoint}: Nid={node.get('Nid')} без координат")
                    continue
                stations[station.external_id] = station
        return stations

    # ------------------------------------------------------------------
    def _air_measurements(
        self, stations: dict[str, StationIn], errors: list[str]
    ) -> list[MeasurementIn]:
        try:
            nodes = self._get_json("monitoring_aas_orsha")
        except Exception as exc:
            errors.append(f"monitoring_aas_orsha: {type(exc).__name__}: {exc}")
            return []

        result: list[MeasurementIn] = []
        for row in nodes:
            node = _node(row)
            record_nid = node.get("Nid")
            station = stations.get(str(node.get("field_geo_point")))
            if station is None:
                errors.append(f"air Nid={record_nid}: неизвестная станция {node.get('field_geo_point')!r}")
                continue
            try:
                measured_at, period_kind = parse_ru_period(node.get("field_period", ""))
            except ValueError as exc:
                errors.append(f"air Nid={record_nid}: {exc}")
                continue
            try:
                substances = json.loads(node["php"]) if isinstance(node.get("php"), str) else node.get("php")
            except (json.JSONDecodeError, TypeError, KeyError) as exc:
                errors.append(f"air Nid={record_nid}: битый php: {exc}")
                continue
            for sub in substances or []:
                value = _decimal(sub.get("field_average_concentration"))
                if value is None:
                    continue
                pollutant_id = str(sub.get("field_pollutant_id"))
                code, name = AIR_PARAMS.get(
                    pollutant_id,
                    (f"air_p{pollutant_id}", sub.get("field_pollutant") or f"Вещество {pollutant_id}"),
                )
                unit = normalize_unit(sub.get("field_units_referencee", ""))
                measurement = safe_measurement(
                    errors,
                    station=station,
                    parameter=code,
                    parameter_name=name,
                    value=value,
                    unit=unit,
                    measured_at=measured_at,
                    period_kind=period_kind,
                    pdk=_decimal(sub.get("field_pdk")),
                    source_url=PAGE_URL,
                    raw={
                        "record_nid": record_nid,
                        "field_period": node.get("field_period"),
                        "field_source": node.get("field_source"),
                        "pollutant": sub,
                    },
                )
                if measurement is not None:
                    result.append(measurement)
        return result

    # ------------------------------------------------------------------
    def _emission_measurements(
        self, stations: dict[str, StationIn], errors: list[str]
    ) -> list[MeasurementIn]:
        try:
            nodes = self._get_json("ac_air_place_substances")
        except Exception as exc:
            errors.append(f"ac_air_place_substances: {type(exc).__name__}: {exc}")
            return []

        # У старых записей (2020–2021) field_geo_point пуст. Привязываем их к
        # предприятию по title_1, но только среди промышленных площадок и только
        # при уверенном совпадении названия. Иначе длинное название предприятия
        # может «совпасть» с постом воздуха «№1» по общему токену.
        by_title = {
            station.name: station
            for station in stations.values()
            if station.kind == StationKind.industrial_site
        }
        unmatched = 0
        result: list[MeasurementIn] = []
        for row in nodes:
            node = _node(row)
            record_nid = node.get("Nid")
            geo_point = str(node.get("field_geo_point") or "")
            station = stations.get(geo_point) if geo_point else None
            matched_by = "geo_point"
            if station is None:
                title = " ".join(str(node.get("title_1") or "").split())
                if len(title) >= 8:
                    _, station = self.fuzzy_match(title, by_title, threshold=90)
                matched_by = "title"
            if station is None:
                unmatched += 1
                if unmatched <= 10:
                    errors.append(f"emission Nid={record_nid}: нет станции (geo_point={geo_point!r}, title={node.get('title_1')!r})")
                continue
            try:
                measured_at, period_kind = parse_ru_period(node.get("field_period", ""))
            except ValueError as exc:
                errors.append(f"emission Nid={record_nid}: {exc}")
                continue
            try:
                substances = json.loads(node["php"]) if isinstance(node.get("php"), str) else node.get("php")
            except (json.JSONDecodeError, TypeError, KeyError) as exc:
                errors.append(f"emission Nid={record_nid}: битый php: {exc}")
                continue
            sub_point = str(node.get("field_source") or "")
            sub_point_name = node.get("title_2")
            for sub in substances or []:
                value = _decimal(sub.get("field_actul_value"))
                if value is None:
                    continue
                substance_id = str(sub.get("field_name_of_substance_id"))
                code, name = EMIS_PARAMS.get(
                    substance_id,
                    (f"emis_p{substance_id}", sub.get("field_name_of_substance") or f"Вещество {substance_id}"),
                )
                unit = normalize_unit(sub.get("field_units_referencee", ""))
                measurement = safe_measurement(
                    errors,
                    station=station,
                    parameter=code,
                    parameter_name=name,
                    value=value,
                    unit=unit,
                    measured_at=measured_at,
                    period_kind=period_kind,
                    pdk=_decimal(sub.get("field_pdk")),
                    sub_point=sub_point,
                    sub_point_name=sub_point_name,
                    source_url=PAGE_URL,
                    raw={
                        "record_nid": record_nid,
                        "title_1": node.get("title_1"),
                        "title_2": node.get("title_2"),
                        "field_period": node.get("field_period"),
                        "field_source": node.get("field_source"),
                        "matched_by": matched_by,
                        "substance": sub,
                    },
                )
                if measurement is not None:
                    result.append(measurement)
        if unmatched > 10:
            errors.append(f"emission: ещё {unmatched - 10} записей без привязки к станции")
        return result

    # ------------------------------------------------------------------
    def fetch(self) -> SourceData:
        errors: list[str] = []
        stations = self._load_stations(errors)

        # Справочные/неиспользуемые наборы тоже сохраняем снимками.
        try:
            self._get_json("orsha-ap-substances")
        except Exception as exc:
            errors.append(f"orsha-ap-substances: {type(exc).__name__}: {exc}")

        measurements = [
            *self._air_measurements(stations, errors),
            *self._emission_measurements(stations, errors),
        ]
        logger.info(
            "orsha parsed",
            extra={
                "source": self.code,
                "stations": len(stations),
                "measurements": len(measurements),
                "errors": len(errors),
            },
        )
        return SourceData(measurements=measurements, stations=list(stations.values()), errors=errors)
