"""Manual ETL entry point (invoked via ``make etl``).

Runs Silver transform (Bronze → Silver upsert) followed by the Open-Meteo
weather fetch step. Safe to re-run.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from adp.db.connector import get_session
from adp.features.pipeline import (
    gold_promote_step,
    silver_transform_step,
    weather_fetch_step,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("adp.etl")


def main() -> int:
    parser = argparse.ArgumentParser(description="Bronze → Silver + weather ETL")
    parser.add_argument(
        "--window-hours",
        type=int,
        default=5,
        help="Bronze lookback window for silver_transform (default: 5h)",
    )
    parser.add_argument(
        "--weather-batch",
        type=int,
        default=500,
        help="Max Silver rows to enrich with weather per run (default: 500)",
    )
    parser.add_argument(
        "--airports",
        type=Path,
        default=Path("data/metadata/airports.json"),
        help="Hub airports file (10 targets with lat/lon for weather)",
    )
    parser.add_argument(
        "--scrape-scope",
        type=Path,
        default=Path("data/metadata/scrape_scope.json"),
        help="All DHMI airports — used to derive route_type in Gold",
    )
    parser.add_argument(
        "--feature-version",
        default="v1",
        help="Gold feature schema version (default: v1)",
    )
    parser.add_argument("--skip-silver", action="store_true", help="Only run downstream steps")
    parser.add_argument("--skip-weather", action="store_true", help="Skip the weather step")
    parser.add_argument("--skip-gold", action="store_true", help="Skip the Gold promote step")
    args = parser.parse_args()

    airports = json.loads(args.airports.read_text(encoding="utf-8"))
    logger.info("loaded %d target hub airports", len(airports))

    scrape_scope = json.loads(args.scrape_scope.read_text(encoding="utf-8"))
    turkish_iatas = {entry["iata"] for entry in scrape_scope}
    logger.info("loaded %d Turkish IATAs from scrape_scope", len(turkish_iatas))

    with get_session() as session:
        if not args.skip_silver:
            attempted, upserted = silver_transform_step(
                session, airports, window_hours=args.window_hours
            )
            logger.info("silver_transform: considered=%d upserted=%d", attempted, upserted)
        if not args.skip_weather:
            needing, updated = weather_fetch_step(session, airports, batch_size=args.weather_batch)
            logger.info("weather_fetch: needing=%d updated=%d", needing, updated)
        if not args.skip_gold:
            eligible, inserted = gold_promote_step(
                session, turkish_iatas, feature_version=args.feature_version
            )
            logger.info("gold_promote: eligible=%d inserted=%d", eligible, inserted)
    return 0


if __name__ == "__main__":
    sys.exit(main())
