"""DAG 01 — Ingestion Pipeline.

Every 2 hours: scrape DHMI → Silver ETL → weather fetch → Gold promotion
→ data-quality check → Bronze retention cleanup. Each task is a thin
wrapper around the matching public callable in ``adp.*`` so the real
logic stays tested in unit land and the DAG is just orchestration.

Scrape interval is 2h (not 4h) so DHMI's pre-departure delay updates —
which cluster in the last hour before scheduled take-off — are captured
often enough for live prediction freshness, while staying well inside
the Open-Meteo free-tier budget (~192 calls/day).
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import timedelta
from pathlib import Path

import pendulum
from airflow.sdk import dag, task

logger = logging.getLogger(__name__)

AIRPORTS_PATH = Path("/opt/airflow/data/metadata/airports.json")

DEFAULT_ARGS = {
    "owner": "adp",
    "retries": 2,
    "retry_delay": timedelta(minutes=3),
    "depends_on_past": False,
}


@dag(
    dag_id="01_adp_ingestion_pipeline",
    description="DHMI scrape → Silver → weather → Gold → DQ → cleanup (every 2h)",
    start_date=pendulum.datetime(2026, 4, 19, tz="Europe/Istanbul"),
    schedule="0 */2 * * *",
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["adp", "ingestion", "medallion"],
)
def ingestion_pipeline():
    @task(retries=3, retry_delay=timedelta(minutes=5), execution_timeout=timedelta(minutes=90))
    def bronze_scrape() -> int:
        """Scrape every airport × direction × route combo, append to Bronze."""
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        from adp.data.dhmi_scraper import run_scrape
        from adp.db.connector import get_session
        from adp.db.schema import BronzeFlightScrape

        rows = asyncio.run(run_scrape())
        logger.info("bronze_scrape: scraped %d flight records", len(rows))
        if not rows:
            return 0
        with get_session() as session:
            stmt = (
                pg_insert(BronzeFlightScrape)
                .values(rows)
                .on_conflict_do_nothing(constraint="uq_bronze_flight_scrape")
            )
            result = session.execute(stmt)
            session.commit()
            inserted = int(result.rowcount)
        logger.info(
            "bronze_scrape: inserted=%d skipped_duplicates=%d",
            inserted,
            len(rows) - inserted,
        )
        return inserted

    @task
    def silver_transform() -> int:
        """Re-process Bronze rows from the last 5-hour window into Silver."""
        from adp.db.connector import get_session
        from adp.features.pipeline import silver_transform_step

        airports = json.loads(AIRPORTS_PATH.read_text(encoding="utf-8"))
        with get_session() as session:
            _, upserted = silver_transform_step(session, airports, window_hours=5)
        return upserted

    @task(retries=3, retry_delay=timedelta(minutes=5), execution_timeout=timedelta(minutes=30))
    def weather_fetch() -> int:
        """Fill Open-Meteo weather on Silver rows missing it (max 5000/run)."""
        from adp.db.connector import get_session
        from adp.features.pipeline import weather_fetch_step

        airports = json.loads(AIRPORTS_PATH.read_text(encoding="utf-8"))
        with get_session() as session:
            _, updated = weather_fetch_step(session, airports, batch_size=5000)
        return updated

    @task
    def gold_promote() -> int:
        """Promote newly-landed-with-weather Silver rows to gold_features.

        ``turkish_iatas`` decides Gold's ``route_type`` (domestic vs.
        international) and is derived from ``airports.json[country]==TR``,
        not from ``scrape_scope.json`` (which mixes scraped placeholder
        D-prefix entries with real IATAs and excludes non-hub Turkish
        airports we resolve via location_display).
        """
        from adp.db.connector import get_session
        from adp.features.pipeline import gold_promote_step

        airports = json.loads(AIRPORTS_PATH.read_text(encoding="utf-8"))
        turkish_iatas = {ap["iata"] for ap in airports if ap.get("country") == "TR"}
        with get_session() as session:
            _, inserted = gold_promote_step(session, turkish_iatas, feature_version="v1")
        return inserted

    @task(trigger_rule="all_done", retries=1)
    def data_quality_check() -> dict:
        """DQ + ground-truth backfill + live accuracy + drift trigger.

        All sub-steps are warn-only — the task always returns a summary
        dict, never raises, even if a sub-step crashed internally.
        """
        from adp.db.connector import get_session
        from adp.monitoring.performance_tracker import run_full_check

        with get_session() as session:
            return run_full_check(session)

    @task(trigger_rule="all_done")
    def bronze_cleanup() -> int:
        """Prune Bronze rows beyond configured retention (default 90 days)."""
        from adp.db.connector import get_session
        from adp.features.pipeline import bronze_cleanup_step
        from adp.utils.config_loader import load_section

        cfg = load_section("medallion") or {}
        retention_days = int(cfg.get("bronze_retention_days", 90))
        with get_session() as session:
            return bronze_cleanup_step(session, retention_days=retention_days)

    bronze = bronze_scrape()
    silver = silver_transform()
    weather = weather_fetch()
    gold = gold_promote()
    dq = data_quality_check()
    cleanup = bronze_cleanup()

    bronze >> silver >> weather >> gold >> dq >> cleanup


ingestion_pipeline()
