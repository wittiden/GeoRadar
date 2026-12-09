import json
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from app.sources.orsha import OrshaAdapter
from app.sources.rad import RadAirAdapter, RadRadiationAdapter, RadWaterAdapter


def _client(handler):
    return httpx.MockTransport(handler)


RAD_RSS = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel>
<item><title>Пост А</title><description>0.10 мкЗв/ч</description><guid></guid>
<pubDate>Wed, 09 Dec 2026 09:00:00 +0300</pubDate><rad>0.10</rad></item>
<item><title>Пост Б</title><description>0.20 мкЗв/ч</description><guid></guid>
<pubDate>Wed, 09 Dec 2026 09:00:00 +0300</pubDate><rad>0.20</rad></item>
</channel></rss>""".encode()


def test_rad_radiation_adapter(monkeypatch):
    posts = [
        {"name": "Пост А", "address": "", "lat": "53.9", "lon": "27.56", "value": 0.1, "date": "2026-12-09 09:00"},
        {"name": "Пост Б", "address": "", "lat": "54.5", "lon": "30.4", "value": 0.2, "date": "2026-12-09 09:00"},
    ]
    html = ("var posts = " + json.dumps(posts) + ";").encode()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("radiation.xml"):
            return httpx.Response(200, content=RAD_RSS)
        return httpx.Response(200, content=html)

    adapter = RadRadiationAdapter(transport=_client(handler))
    try:
        data = adapter.fetch()
    finally:
        adapter.close()
    assert len(data.stations) == 2
    assert len(data.measurements) == 2
    assert data.measurements[0].station.lat == 53.9
    assert data.measurements[0].unit == "uSv/h"
    assert data.measurements[0].parameter == "gamma_dose_rate"
    assert data.measurements[0].measured_at == datetime(2026, 12, 9, 6, 0, tzinfo=UTC)


def test_rad_air_map_pm_previous_day():
    posts = [
        {
            "name": "Пост А",
            "address": "ул. Тестовая, 1",
            "city": "Минск",
            "lat": "53.9",
            "lon": "27.56",
            "date": "2026-12-09 11:40:00",
            "subs": {
                "2": {"value": "0.03", "view": "0.03", "name": "Сера диоксид", "units": "ПДК"},
                "200": {"value": "0", "view": "<0.01", "name": "ТЧ-10", "units": "ПДК"},
            },
        }
    ]
    html = ("var posts = " + json.dumps(posts) + ";").encode()
    rss = """<?xml version="1.0" encoding="utf-8"?>
    <rss><channel><item><title>Пост А, ул. Тестовая, 1</title>
    <pubDate>Wed, 09 Dec 2026 11:40:00 +0300</pubDate>
    <ing2>0.03 ПДК</ing2><ing200>0 ПДК</ing200></item></channel></rss>""".encode()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("rss-air-avto.xml"):
            return httpx.Response(200, content=rss)
        return httpx.Response(200, content=html)

    adapter = RadAirAdapter(transport=_client(handler))
    try:
        data = adapter.fetch()
    finally:
        adapter.close()
    assert len(data.measurements) == 2
    by_param = {item.parameter: item for item in data.measurements}
    assert by_param["air_so2_pdk"].period_kind.value == "instant"
    pm = by_param["air_pm10_pdk"]
    assert pm.period_kind.value == "day"
    assert pm.value == Decimal("0.01")
    assert pm.value_qualifier.value == "lt"
    assert pm.measured_at == datetime(2026, 12, 7, 21, 0, tzinfo=UTC)


def _orsha_handler(request: httpx.Request) -> httpx.Response:
    endpoint = request.url.path.rsplit("/", 1)[-1]
    if endpoint == "monitoring_aa_orsha":
        return httpx.Response(
            200,
            json={
                "nodes": [
                    {
                        "node": {
                            "title": "№1",
                            "field_geolocation": "Широта: 54.5 Долгота: 30.4",
                            "field_point_id": "1",
                            "nothing": "ул. Тестовая",
                            "Nid": "1",
                        }
                    }
                ]
            },
        )
    if endpoint == "monitoring_aas_orsha":
        php = json.dumps(
            [
                {
                    "field_units_referencee": "мкг/м3",
                    "field_pdk": "5000",
                    "field_pollutant": "Углерод оксид",
                    "field_pollutant_id": "2",
                    "field_average_concentration": "1100",
                },
                {
                    "field_units_referencee": "мкг/м3",
                    "field_pdk": "250",
                    "field_pollutant": "Азота диоксид",
                    "field_pollutant_id": "12",
                    "field_average_concentration": "39",
                },
            ],
            ensure_ascii=False,
        )
        return httpx.Response(
            200,
            json={
                "nodes": [
                    {
                        "node": {
                            "Nid": "10",
                            "title": "1 октября 2026 г. №1",
                            "php": php,
                            "field_geo_point": "1",
                            "field_source": "77",
                            "field_period": "1 октября 2026 г.",
                            "title_1": "№1",
                            "title_2": "ул. Тестовая",
                        }
                    }
                ]
            },
        )
    if endpoint == "ac_air_place_substances":
        php = json.dumps(
            [
                {
                    "field_name_of_substance": "Азот (IV) оксид",
                    "field_name_of_substance_id": "84",
                    "field_units_referencee": "мг/дм3",
                    "field_actul_value": "422.16",
                    "field_pdk": "500",
                }
            ],
            ensure_ascii=False,
        )
        return httpx.Response(
            200,
            json={
                "nodes": [
                    {
                        "node": {
                            "Nid": "11",
                            "title": "Октябрь 2026",
                            "php": php,
                            "field_geo_point": "1",
                            "field_source": "77",
                            "field_period": "Сентябрь 2026",
                            "title_1": "№1",
                            "title_2": "источник № 1",
                        }
                    }
                ]
            },
        )
    return httpx.Response(200, json={"nodes": []})


def test_orsha_adapter():
    adapter = OrshaAdapter(transport=_client(_orsha_handler))
    try:
        data = adapter.fetch()
    finally:
        adapter.close()
    assert len(data.stations) == 1
    assert len(data.measurements) == 3
    air = [item for item in data.measurements if item.parameter.startswith("air_")]
    emis = [item for item in data.measurements if item.parameter.startswith("emis_")]
    assert len(air) == 2
    assert len(emis) == 1
    assert {item.parameter for item in air} == {"air_co", "air_no2"}
    assert air[0].period_kind.value == "day"
    assert air[0].station.lat == 54.5
    assert emis[0].sub_point == "77"
    assert emis[0].period_kind.value == "month"
    assert emis[0].measured_at == datetime(2026, 8, 31, 21, 0, tzinfo=UTC)


def test_rad_water_uses_rss_and_map_for_chem():
    posts = [
        {
            "id_post": 1,
            "name": "оз.Тест",
            "address": "н.п.Тест",
            "lat": "53.9",
            "lon": "27.56",
            "bio": 2,
            "chem": 3,
            "bio_year": 2025,
            "chem_year": 2025,
        }
    ]
    html = ("var waterInfo = " + json.dumps(posts) + ";").encode()
    rss = """<?xml version="1.0" encoding="utf-8"?>
    <rss><channel><item>
    <title>н.п.Тест, оз.Тест (бассейн р.Тест)</title>
    <description>Экологическое состояние (2025 год): &lt;u&gt;хорошее&lt;/u&gt;</description>
    <guid>1</guid><pubDate>Wed, 31 Dec 2025 00:00:00 +0300</pubDate>
    <bio>хорошее</bio>
    </item></channel></rss>""".encode()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("rss-water.xml"):
            return httpx.Response(200, content=rss)
        return httpx.Response(200, content=html)

    adapter = RadWaterAdapter(transport=_client(handler))
    try:
        data = adapter.fetch()
    finally:
        adapter.close()
    assert len(data.measurements) == 2
    by_param = {item.parameter: item for item in data.measurements}
    assert by_param["water_class_bio"].value == 2
    assert by_param["water_class_chem"].value == 3
    assert by_param["water_class_bio"].period_kind.value == "year"
    assert by_param["water_class_bio"].station.external_id == "1"


def test_orsha_emission_title_does_not_match_air_post():
    def handler(request: httpx.Request) -> httpx.Response:
        endpoint = request.url.path.rsplit("/", 1)[-1]
        if endpoint == "monitoring_aa_orsha":
            return httpx.Response(
                200,
                json={"nodes": [{"node": {"title": "№1", "field_geolocation": "Широта: 54.5 Долгота: 30.4", "Nid": "1"}}]},
            )
        if endpoint == "ala_place":
            return httpx.Response(
                200,
                json={"nodes": [{"node": {"title": "ОАО Тест", "field_geolocation": "Широта: 54.6 Долгота: 30.5", "Nid": "2"}}]},
            )
        if endpoint == "ac_air_place_substances":
            php = json.dumps(
                [{"field_name_of_substance": "Азот (IV) оксид", "field_name_of_substance_id": "84",
                  "field_units_referencee": "мг/дм3", "field_actul_value": "1"}],
                ensure_ascii=False,
            )

            def node(title: str, nid: str) -> dict:
                return {"node": {"Nid": nid, "title_1": title, "title_2": "источник",
                                 "php": php, "field_geo_point": "", "field_source": "77",
                                 "field_period": "Июнь 2026"}}

            return httpx.Response(200, json={"nodes": [
                node("ОАО Тест", "10"),
                node("Постороннее предприятие", "11"),
            ]})
        return httpx.Response(200, json={"nodes": []})

    adapter = OrshaAdapter(transport=_client(handler))
    try:
        data = adapter.fetch()
    finally:
        adapter.close()
    assert len(data.measurements) == 1
    assert data.measurements[0].station.external_id == "2"
    assert data.errors


def test_parse_rss_repairs_cp1251_declaration():
    text = """<?xml version="1.0" encoding="utf-8"?><rss><channel>
    <item><title>Брест</title><rad>0.1</rad></item></channel></rss>"""
    content = text.encode("cp1251")
    items = RadRadiationAdapter.parse_rss(content)
    assert items[0]["title"] == "Брест"


@pytest.mark.parametrize("source", ["rad_rss", "orsha_ecokarta"])
def test_adapters_have_metadata(source):
    from app.sources.registry import REGISTRY

    adapter = REGISTRY[source]
    assert adapter.code == source
    assert adapter.title
    assert adapter.url
    assert adapter.datasets
