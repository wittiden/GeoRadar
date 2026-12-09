import argparse
import json
import sys
from datetime import UTC, datetime

from sqlalchemy import func, select

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.logging import setup_logging
from app.models import CollectionRun, Measurement, SourceSnapshot, Station
from app.services.collections import collect_all, run_collection
from app.services.snapshots import prune_snapshots
from app.sources.registry import AUTO_COLLECT, REGISTRY


def _print(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("sources", help="список зарегистрированных адаптеров")
    sub.add_parser("stats", help="краткая статистика по БД")
    sub.add_parser("check", help="проверить конфигурацию и доступ к БД")
    sub.add_parser("bootstrap", help="собрать источники, по которым ещё нет измерений")

    collect_parser = sub.add_parser("collect", help="собрать источник (или all)")
    collect_parser.add_argument("code", help=f"код источника, all; доступны: {', '.join(sorted(REGISTRY))}")
    collect_parser.add_argument("--force", action="store_true", help="игнорировать уже идущий сбор")
    collect_parser.add_argument("--trigger", default="cli")

    prune = sub.add_parser("prune-snapshots", help="удалить старые снимки источников")
    prune.add_argument("--days", type=int, default=None)

    args = parser.parse_args(argv)
    setup_logging(settings.log_level, settings.log_json)

    if args.cmd == "sources":
        _print({"registered": sorted(REGISTRY), "auto_collect": AUTO_COLLECT})
        return 0

    if args.cmd == "check":
        try:
            with SessionLocal() as db:
                db.execute(select(1))
        except Exception as exc:
            print(f"БД недоступна: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 2
        _print(
            {
                "database": "ok",
                "app": settings.app_name,
                "version": settings.app_version,
                "environment": settings.environment,
                "broker": settings.broker_url,
                "sources": sorted(REGISTRY),
            }
        )
        return 0

    if args.cmd == "bootstrap":
        with SessionLocal() as db:
            existing = set(
                db.scalars(
                    select(Station.source)
                    .join(Measurement, Measurement.station_id == Station.id)
                    .group_by(Station.source)
                    .having(func.count(Measurement.id) > 0)
                )
            )
            missing = [code for code in AUTO_COLLECT if code not in existing]
            if not missing:
                _print({"status": "skipped", "reason": "по всем источникам уже есть данные", "sources": sorted(existing)})
                return 0
            outcomes, failures = collect_all(db, trigger="bootstrap", sources=missing)
        _print({"missing": missing, "outcomes": [item.model_dump(mode="json") for item in outcomes], "failures": failures})
        # Bootstrap — best-effort: недоступность внешнего источника не должна
        # делать контейнер «упавшим». Ошибки видны в failures и в логах.
        return 0

    if args.cmd == "stats":
        with SessionLocal() as db:
            _print(
                {
                    "stations": db.scalar(select(func.count(Station.id))) or 0,
                    "measurements": db.scalar(select(func.count(Measurement.id))) or 0,
                    "runs": db.scalar(select(func.count(CollectionRun.id))) or 0,
                    "snapshots": db.scalar(select(func.count(SourceSnapshot.id))) or 0,
                    "generated_at": datetime.now(UTC).isoformat(),
                }
            )
        return 0

    if args.cmd == "prune-snapshots":
        with SessionLocal() as db:
            deleted = prune_snapshots(db, args.days)
        _print({"deleted": deleted})
        return 0

    if args.cmd == "collect":
        with SessionLocal() as db:
            if args.code == "all":
                outcomes, failures = collect_all(db, trigger=args.trigger, force=args.force)
                _print(
                    {
                        "outcomes": [item.model_dump(mode="json") for item in outcomes],
                        "failures": failures,
                    }
                )
                return 0 if not failures else 1
            if args.code not in REGISTRY:
                print(
                    f"неизвестный источник {args.code!r}; доступны: all, {', '.join(sorted(REGISTRY))}",
                    file=sys.stderr,
                )
                return 2
            outcome = run_collection(db, args.code, trigger=args.trigger, force=args.force)
        _print(outcome.model_dump(mode="json"))
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
