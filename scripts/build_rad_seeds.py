"""Собирает координаты постов с карт-виджетов rad.org.by в app/sources/seed/*.json.

Запуск (нужен только stdlib):
    py scripts/build_rad_seeds.py

Скрипт не входит в Docker-образ; он нужен, чтобы обновить офлайн-справочник
координат, когда на сайте появятся новые посты.
"""
from __future__ import annotations

import json
import re
import ssl
import sys
import time
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "app" / "sources" / "seed"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def get(url: str, referer: str = "https://rad.org.by/monitoring/") -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    req.add_header("Referer", referer)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, timeout=90, context=ctx) as resp:
        return resp.read()


def decode(content: bytes) -> str:
    for enc in ("utf-8", "cp1251"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", "replace")


def fetch_var(url: str, name: str, tries: int = 12) -> list:
    last = ""
    for _ in range(tries):
        last = decode(get(url))
        match = re.search(rf"var\s+{name}\s*=\s*(\[.*?\]);", last, re.S)
        if match:
            data = json.loads(match.group(1))
            if data:
                return data
        time.sleep(1.5)
    print(f"WARN {url}: пустой/недоступный var {name}; seed не обновляю")
    return []


def rss_titles(url: str, tries: int = 12) -> list[str]:
    for _ in range(tries):
        text = decode(get(url, "https://rad.org.by/monitoring/"))
        titles = [
            re.sub(r"\s+", " ", value).strip()
            for value in re.findall(r"<item>.*?<title>(.*?)</title>.*?</item>", text, re.S)
        ]
        if titles:
            return titles
        time.sleep(1.5)
    print(f"WARN {url}: пустой RSS")
    return []


def best_title(name: str, address: str, titles: list[str]) -> str | None:
    """Подбирает заголовок RSS к посту карты (RSS-заголовок содержит адрес)."""
    target = " ".join(f"{name}, {address}".split()).lower()
    best, score = None, 0.0
    for title in titles:
        candidate = title.lower()
        ratio = SequenceMatcher(None, target, candidate).ratio()
        # Адрес из карты часто является подстрокой заголовка RSS.
        if address and address.lower() in candidate:
            ratio += 0.35
        if name.lower() in candidate:
            ratio += 0.15
        if ratio > score:
            best, score = title, ratio
    return best if score >= 0.55 else None


def write(name: str, data: list) -> None:
    if not data:
        print(f"WARN {name}: нет данных, существующий seed оставлен без изменений")
        return
    SEED.mkdir(parents=True, exist_ok=True)
    path = SEED / name
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{path.relative_to(ROOT)}: {len(data)} записей")


def clean(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def main() -> int:
    # Радиация: имена в RSS и на карте совпадают.
    rad_map = fetch_var("https://rad.org.by/function/rad-map?ln=ru", "posts", tries=20)
    write(
        "rad_radiation.json",
        [
            {
                "name": clean(p["name"]),
                "address": clean(p.get("address", "")),
                "lat": float(p["lat"]),
                "lon": float(p["lon"]),
            }
            for p in rad_map
        ],
    )

    # Воздух: RSS отдаёт полный адрес, карта — короткое имя + адрес.
    air_map = fetch_var("https://rad.org.by/function/air-map?ln=ru", "posts")
    air_titles = rss_titles("https://rad.org.by/rss-air-avto.xml")
    if air_map and air_titles:
        write(
            "rad_air.json",
            [
                {
                    "name": clean(p["name"]),
                    "address": clean(p.get("address", "")),
                    "city": clean(p.get("city", "")),
                    "lat": float(p["lat"]),
                    "lon": float(p["lon"]),
                    "rss_title": best_title(clean(p["name"]), clean(p.get("address", "")), air_titles),
                }
                for p in air_map
            ],
        )
    else:
        print("WARN rad_air.json: нет карты или RSS, seed не обновляю")

    # ИКАВ: та же схема, что у воздуха.
    ikv_map = fetch_var("https://rad.org.by/function/air-ikv", "posts")
    ikv_titles = rss_titles("https://rad.org.by/rss-air-ikv.xml")
    if ikv_map and ikv_titles:
        write(
            "rad_ikav.json",
            [
                {
                    "name": clean(p["name"]),
                    "address": clean(p.get("address", "")),
                    "lat": float(p["lat"]),
                    "lon": float(p["lon"]),
                    "rss_title": best_title(clean(p["name"]), clean(p.get("address", "")), ikv_titles),
                }
                for p in ikv_map
            ],
        )
    else:
        print("WARN rad_ikav.json: нет карты или RSS, seed не обновляю")

    # Вода: ключ — id_post (guid в RSS), поэтому RSS для seed не нужен.
    water = fetch_var("https://rad.org.by/function/water-data?view=min", "waterInfo")
    write(
        "rad_water.json",
        [
            {
                "id_post": int(p["id_post"]),
                "name": clean(p["name"]),
                "address": clean(p.get("address", "")),
                "lat": float(p["lat"]),
                "lon": float(p["lon"]),
                "bio": p.get("bio"),
                "chem": p.get("chem"),
                "year": p.get("bio_year") or p.get("date"),
            }
            for p in water
        ],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
