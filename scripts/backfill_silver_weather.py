"""One-shot backfill for Silver rows missing weather.

Iterates ``weather_fetch_step`` in chunks until no rows are updated. Safe to
re-run — the step only writes when ``origin_weather_fetched`` /
``dest_weather_fetched`` are False, so already-enriched rows are untouched.

Typical use: after expanding the weather pipeline coverage or recovering from
a backlog.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from adp.db.connector import get_session
from adp.features.pipeline import weather_fetch_step

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("adp.backfill")


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill Silver weather in chunks")
    parser.add_argument(
        "--airports",
        type=Path,
        default=Path("data/metadata/airports.json"),
        help="Airports file with lat/lon (default: data/metadata/airports.json)",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=5000,
        help="Silver rows to process per session (default: 5000)",
    )
    parser.add_argument(
        "--max-chunks",
        type=int,
        default=20,
        help="Hard cap on chunks to avoid runaway loops (default: 20)",
    )
    args = parser.parse_args()

    airports = json.loads(args.airports.read_text(encoding="utf-8"))
    logger.info("loaded %d airports for weather lookup", len(airports))

    total_updated = 0
    for i in range(1, args.max_chunks + 1):
        with get_session() as session:
            needing, updated = weather_fetch_step(session, airports, batch_size=args.chunk_size)
        logger.info("chunk %d: needing=%d updated=%d", i, needing, updated)
        total_updated += updated
        if updated == 0:
            logger.info("backfill complete: no more rows updated")
            break
    else:
        logger.warning(
            "hit max_chunks=%d with updates still happening — re-run if needed",
            args.max_chunks,
        )

    logger.info("backfill done: total_updated=%d across %d chunk(s)", total_updated, i)
    return 0


if __name__ == "__main__":
    sys.exit(main())
