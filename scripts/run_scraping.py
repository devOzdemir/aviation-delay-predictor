"""Manual DHMI scrape entrypoint (invoked via ``make scrape d=YYYY-MM-DD``).

Runs one full pass of the DHMI scraper and inserts every returned row into
``bronze_flight_scrapes``. The ``--date`` argument is audit-log metadata only —
DHMI exposes live data (today's flights), not historical.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from sqlalchemy.dialects.postgresql import insert as pg_insert

from adp.data.dhmi_scraper import run_scrape
from adp.db.connector import get_session
from adp.db.schema import BronzeFlightScrape

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("adp.scrape")


def main() -> int:
    parser = argparse.ArgumentParser(description="Manual DHMI scrape → Bronze write")
    parser.add_argument(
        "--date",
        help="YYYY-MM-DD (audit metadata only — DHMI does not accept a date param)",
    )
    args = parser.parse_args()
    logger.info("scrape requested for date=%s", args.date)

    rows = asyncio.run(run_scrape())
    logger.info("scraped %d flight records", len(rows))
    if not rows:
        logger.warning("no rows — not writing to Bronze")
        return 0

    with get_session() as session:
        stmt = (
            pg_insert(BronzeFlightScrape)
            .values(rows)
            .on_conflict_do_nothing(constraint="uq_bronze_flight_scrape")
        )
        result = session.execute(stmt)
        session.commit()
        inserted = result.rowcount
    logger.info("bronze insert complete: %d inserted (%d skipped)", inserted, len(rows) - inserted)
    return 0


if __name__ == "__main__":
    sys.exit(main())
