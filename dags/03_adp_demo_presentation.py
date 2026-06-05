"""DAG 03 — Demo Presentation (manual only).

Convenience tasks for demos, ad-hoc diagnostics and live prediction
smoke tests. Each task is independent — trigger
whichever one you need from the Airflow UI.

No schedule, so it never runs on its own.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import timedelta
from pathlib import Path

import pendulum
from airflow.sdk import dag, task

logger = logging.getLogger(__name__)

AIRPORTS_PATH = Path("/opt/airflow/data/metadata/airports.json")
SCRAPE_SCOPE_PATH = Path("/opt/airflow/data/metadata/scrape_scope.json")


@dag(
    dag_id="03_adp_demo_presentation",
    description="Manual-only convenience tasks for demos & diagnostics",
    start_date=pendulum.datetime(2026, 4, 19, tz="Europe/Istanbul"),
    schedule=None,
    catchup=False,
    default_args={
        "owner": "adp",
        "retries": 0,
        "retry_delay": timedelta(minutes=3),
    },
    tags=["adp", "demo"],
)
def demo_presentation():
    @task
    def show_gold_stats() -> dict:
        """Row counts + delay ratio across the medallion + latest Gold timestamp."""
        from sqlalchemy import func, select

        from adp.db.connector import get_session
        from adp.db.schema import BronzeFlightScrape, GoldFeature, SilverFlight

        with get_session() as session:
            bronze = session.execute(
                select(func.count()).select_from(BronzeFlightScrape)
            ).scalar_one()
            silver = session.execute(select(func.count()).select_from(SilverFlight)).scalar_one()
            gold = session.execute(select(func.count()).select_from(GoldFeature)).scalar_one()
            delayed = session.execute(
                select(func.count()).where(GoldFeature.is_delayed.is_(True))
            ).scalar_one()
            latest = session.execute(select(func.max(GoldFeature.created_at))).scalar_one()
        stats = {
            "bronze_rows": int(bronze),
            "silver_rows": int(silver),
            "gold_rows": int(gold),
            "gold_delayed": int(delayed),
            "gold_delayed_ratio": round(delayed / gold, 4) if gold else 0.0,
            "latest_gold_at": latest.isoformat() if latest else None,
        }
        logger.info("show_gold_stats: %s", stats)
        return stats

    @task
    def run_single_scrape(airport_iata: str = "IST") -> dict:
        """Scrape one airport (all 4 combos) — 1-2s per combo, ~5-10s total."""
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        from adp.data.dhmi_scraper import DHMIScraper
        from adp.db.connector import get_session
        from adp.db.schema import BronzeFlightScrape

        scope = json.loads(SCRAPE_SCOPE_PATH.read_text(encoding="utf-8"))
        filtered = [a for a in scope if a["iata"] == airport_iata]
        if not filtered:
            raise ValueError(f"airport_iata={airport_iata!r} not in scrape_scope.json")

        scraper = DHMIScraper(filtered)
        rows = asyncio.run(scraper.scrape_all())
        if not rows:
            return {"airport": airport_iata, "rows_scraped": 0, "rows_inserted": 0}
        with get_session() as session:
            stmt = (
                pg_insert(BronzeFlightScrape)
                .values(rows)
                .on_conflict_do_nothing(constraint="uq_bronze_flight_scrape")
            )
            result = session.execute(stmt)
            session.commit()
            inserted = int(result.rowcount or 0)
        logger.info(
            "run_single_scrape %s: %d scraped, %d inserted",
            airport_iata,
            len(rows),
            inserted,
        )
        return {
            "airport": airport_iata,
            "rows_scraped": len(rows),
            "rows_inserted": inserted,
        }

    @task
    def force_retrain() -> dict:
        """Fire DAG 02 via the Airflow REST API."""
        from adp.monitoring.trigger import airflow_client_from_env

        client = airflow_client_from_env()
        run_id = client.trigger_dag(
            "02_adp_training_pipeline",
            conf={"reason": "demo_force_retrain"},
        )
        logger.info("force_retrain triggered: %s", run_id)
        return {"dag_id": "02_adp_training_pipeline", "run_id": run_id}

    @task
    def smoke_predict() -> dict:
        """POST a canned request to /predict/live and return the response body."""
        import httpx

        api_base = os.environ.get("API_BASE_URL", "http://api:8000")
        payload = {
            "flight_number": "SMOKE01",
            "scheduled_departure": "2026-04-20T14:30:00Z",
            "departure_hour": 14,
            "departure_day_of_week": 0,
            "departure_month": 4,
            "departure_season": 1,
            "is_weekend": False,
            "is_night_flight": False,
            "origin_iata": "IST",
            "destination_iata": "AYT",
            "airline_name": "Turkish Airlines",
            "route_key": "IST_AYT",
            "direction": "departure",
            "route_type": "domestic",
            "origin_temperature_c": 18.5,
            "origin_wind_speed_kmh": 12.0,
            "origin_wind_direction": 270,
            "origin_precipitation_mm": 0.0,
            "origin_cloud_cover_pct": 40,
            "origin_visibility_m": 10000,
            "origin_weather_category": "cloudy",
            "dest_temperature_c": 22.0,
            "dest_wind_speed_kmh": 8.0,
            "dest_wind_direction": 180,
            "dest_precipitation_mm": 0.0,
            "dest_cloud_cover_pct": 10,
            "dest_visibility_m": 15000,
            "dest_weather_category": "clear",
        }
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(f"{api_base}/predict/live", json=payload)
        ok = resp.status_code == 200
        result = {
            "status_code": resp.status_code,
            "ok": ok,
            "body": resp.json() if ok else resp.text[:300],
        }
        logger.info("smoke_predict: %s", result)
        return result

    # No dependencies — each runnable independently via Airflow UI.
    show_gold_stats()
    run_single_scrape()
    force_retrain()
    smoke_predict()


demo_presentation()
